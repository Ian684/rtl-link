"""Unit tests for rtl-link."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from rtl_link.cli import main
from rtl_link.expr import eval_const_int, eval_expr_width
from rtl_link.linker import audit_design
from rtl_link.parser import collect_rtl_files, parse_verilog_modules
from rtl_link.render import render_audit, render_tree
from rtl_link.stitch import stitch_modules

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
CLEAN_SOC = EXAMPLES / "clean_soc"
BROKEN_TOP = EXAMPLES / "broken_soc" / "broken_top.v"


class ExprAndParserTests(unittest.TestCase):
    def test_eval_const_int_with_clog2_and_literals(self) -> None:
        params = {"DEPTH": 16, "DATA_W": 32}
        self.assertEqual(eval_const_int("$clog2(DEPTH) - 1", params), 3)
        self.assertEqual(eval_const_int("DATA_W / 8", params), 4)
        self.assertEqual(eval_const_int("8'hFF", params), 255)

    def test_eval_expr_width_concat_slice_and_repl(self) -> None:
        sigs = {"a": 8, "b": 4, "bus": 32}
        params = {"W": 4}
        self.assertEqual(eval_expr_width("{a, b}", sigs, params), 12)
        self.assertEqual(eval_expr_width("{4{b}}", sigs, params), 16)
        self.assertEqual(eval_expr_width("bus[15:8]", sigs, params), 8)
        self.assertEqual(eval_expr_width("bus[3]", sigs, params), 1)
        self.assertEqual(eval_expr_width("12'h000", sigs, params), 12)


class LinkerAndStitchTests(unittest.TestCase):
    def test_clean_soc_links_with_zero_findings(self) -> None:
        files = collect_rtl_files([CLEAN_SOC])
        mod_map = {}
        for f in files:
            for mod in parse_verilog_modules(f.read_text(encoding="utf-8"), str(f)):
                mod_map[mod.name] = mod

        rep = audit_design(mod_map)
        self.assertEqual(rep.top_module, "soc_top")
        self.assertEqual(rep.findings, ())
        self.assertIn("u_alu : alu_core #(DATA_W=32, DEPTH=16)", render_tree(rep))
        self.assertIn("flowchart TD", render_tree(rep, fmt="mermaid"))
        self.assertIn("digraph", render_tree(rep, fmt="dot"))

    def test_broken_soc_catches_all_cross_module_bugs(self) -> None:
        files = collect_rtl_files([CLEAN_SOC / "alu_core.v", CLEAN_SOC / "uart_csr.v", BROKEN_TOP])
        mod_map = {}
        for f in files:
            for mod in parse_verilog_modules(f.read_text(encoding="utf-8"), str(f)):
                mod_map[mod.name] = mod

        rep = audit_design(mod_map, top_module="broken_top")
        rules = {f.rule for f in rep.findings}
        self.assertEqual(
            rules,
            {
                "LINK_WIDTH_MISMATCH",
                "LINK_UNKNOWN_PORT",
                "LINK_UNCONNECTED_INPUT",
                "LINK_CONST_TO_OUTPUT",
                "LINK_MULTI_DRIVER",
                "LINK_UNKNOWN_MODULE",
            },
        )

    def test_cycle_detection(self) -> None:
        src = """
module a(input clk); b u_b(.clk(clk)); endmodule
module b(input clk); a u_a(.clk(clk)); endmodule
"""
        mods = {m.name: m for m in parse_verilog_modules(src)}
        rep = audit_design(mods, top_module="a")
        self.assertIn("LINK_CYCLE", {f.rule for f in rep.findings})

    def test_stitch_auto_wires_matching_ports(self) -> None:
        src = """
module prod(input clk, output [7:0] tx_byte, output valid); endmodule
module cons(input clk, input [7:0] tx_byte, input valid, output done); endmodule
"""
        mods = parse_verilog_modules(src)
        top_v = stitch_modules(mods, top_name="auto_top")
        self.assertIn("module auto_top (", top_v)
        self.assertIn("wire [7:0] tx_byte;", top_v)
        self.assertIn("wire valid;", top_v)
        self.assertIn("prod u_prod (", top_v)
        self.assertIn("cons u_cons (", top_v)

        # Verify stitched wrapper + children audit cleanly!
        all_mods = {m.name: m for m in mods + parse_verilog_modules(top_v)}
        rep = audit_design(all_mods, top_module="auto_top")
        self.assertEqual(rep.findings, ())


class CliTests(unittest.TestCase):
    def test_cli_audit_tree_and_stitch(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc_ok = main(["audit", str(CLEAN_SOC), "--strict"])
            rc_tree = main(["tree", str(CLEAN_SOC), "--format", "json"])
            rc_bad = main(
                [
                    "audit",
                    str(CLEAN_SOC / "alu_core.v"),
                    str(CLEAN_SOC / "uart_csr.v"),
                    str(BROKEN_TOP),
                    "--top",
                    "broken_top",
                    "--strict",
                ]
            )
        self.assertEqual(rc_ok, 0)
        self.assertEqual(rc_tree, 0)
        self.assertEqual(rc_bad, 1)

        md = render_audit(
            audit_design({m.name: m for m in parse_verilog_modules((CLEAN_SOC / "soc_top.v").read_text())}, allow_blackbox=True),
            fmt="md",
        )
        self.assertIn("# RTL Link Audit", md)

        with tempfile.TemporaryDirectory() as tmp:
            out_v = Path(tmp) / "stitched.v"
            rc_st = main(
                ["stitch", str(CLEAN_SOC / "alu_core.v"), str(CLEAN_SOC / "uart_csr.v"), "--top-name", "my_top", "-o", str(out_v)]
            )
            self.assertEqual(rc_st, 0)
            self.assertIn("module my_top (", out_v.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
