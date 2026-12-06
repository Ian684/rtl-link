"""Command-line interface for rtl-link."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from .linker import audit_design
from .parser import ModuleDef, collect_rtl_files, parse_verilog_modules
from .render import render_audit, render_tree
from .stitch import stitch_modules


def _load_modules(paths: list[Path]) -> tuple[dict[str, ModuleDef], list[ModuleDef]]:
    files = collect_rtl_files(paths)
    if not files:
        raise ValueError("No .v or .sv files found in provided paths")
    mod_map: dict[str, ModuleDef] = {}
    ordered: list[ModuleDef] = []
    for fpath in files:
        text = fpath.read_text(encoding="utf-8")
        for mod in parse_verilog_modules(text, filename=str(fpath)):
            mod_map[mod.name] = mod
            ordered.append(mod)
    return mod_map, ordered


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rtl-link",
        description="Multi-file Verilog hierarchy linker, parameterized port-width auditor, and auto-wrapper generator.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_aud = sub.add_parser("audit", help="Audit cross-module links, port widths, and drivers")
    p_aud.add_argument("paths", nargs="+", type=Path, help="Verilog files, directories, or .f filelists")
    p_aud.add_argument("--top", default=None, help="Explicit top module name")
    p_aud.add_argument("--allow-blackbox", action="store_true", help="Downgrade missing modules to WARNING")
    p_aud.add_argument("--format", dest="fmt", choices=("text", "json", "md"), default="text")
    p_aud.add_argument("--strict", action="store_true", help="Exit 1 on ERROR findings")

    p_tree = sub.add_parser("tree", help="Print resolved module hierarchy tree or graph")
    p_tree.add_argument("paths", nargs="+", type=Path, help="Verilog files, directories, or .f filelists")
    p_tree.add_argument("--top", default=None, help="Explicit top module name")
    p_tree.add_argument("--allow-blackbox", action="store_true")
    p_tree.add_argument("--format", dest="fmt", choices=("text", "mermaid", "dot", "json"), default="text")

    p_sti = sub.add_parser("stitch", help="Auto-stitch modules into a Verilog-2001 top wrapper")
    p_sti.add_argument("paths", nargs="+", type=Path, help="Child Verilog module files or directories")
    p_sti.add_argument("--top-name", default="soc_top", help="Generated top module name (default: soc_top)")
    p_sti.add_argument("-o", "--output", type=Path, default=None, help="Write wrapper to file (default: stdout)")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        mod_map, ordered = _load_modules(args.paths)

        if args.command == "audit":
            rep = audit_design(mod_map, top_module=args.top, allow_blackbox=args.allow_blackbox)
            print(render_audit(rep, fmt=args.fmt))
            if args.strict and any(f.severity == "ERROR" for f in rep.findings):
                return 1
            return 0

        if args.command == "tree":
            rep = audit_design(mod_map, top_module=args.top, allow_blackbox=args.allow_blackbox)
            print(render_tree(rep, fmt=args.fmt))
            return 0

        if args.command == "stitch":
            verilog_out = stitch_modules(ordered, top_name=args.top_name)
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(verilog_out, encoding="utf-8")
                print(f"Generated: {args.output}")
            else:
                print(verilog_out, end="")
            return 0
    except (FileNotFoundError, ValueError, OSError, UnicodeDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return 0
