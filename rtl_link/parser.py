"""Multi-file Verilog RTL module, parameter, port, and instance parser."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .expr import _split_top_level, eval_const_int, eval_range_width

_MOD_RE = re.compile(r"\bmodule\s+([A-Za-z_][A-Za-z0-9_]*)\b(.*?)\bendmodule\b", re.DOTALL)
_PARAM_LINE_RE = re.compile(
    r"\b(parameter|localparam)\b(?:\s+(?:integer|int|signed|logic|reg|bit))?(?:\s*\[[^\]]+\])?\s*([^;]+);"
)
_PARAM_KV_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([^,;)]+)")
_ANSI_PORT_RE = re.compile(
    r"^(input|output|inout)\s+(?:(?:wire|reg|logic)\s+)?(?:signed\s+)?(\[[^\]]+\])?\s*(.+)$",
    re.DOTALL,
)
_BODY_PORT_RE = re.compile(
    r"\b(input|output|inout)\s+(?:(?:wire|reg|logic)\s+)?(?:signed\s+)?(\[[^\]]+\])?\s*([^;]+);"
)
_SIG_DECL_RE = re.compile(
    r"\b(wire|reg|logic)\s+(?:signed\s+)?(\[[^\]]+\])?\s*([^;]+);"
)
_ASSIGN_RE = re.compile(r"\bassign\s+([A-Za-z_][A-Za-z0-9_]*)(?:\s*\[[^\]]+\])?\s*=")
_INST_RE = re.compile(
    r"(?:^|\n|;)\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:#\s*(\((?:[^()]+|\([^()]*\))*\))\s*)?"
    r"([A-Za-z_][A-Za-z0-9_]*)\s*\(",
    re.MULTILINE,
)

_NON_INST_KEYWORDS = frozenset(
    {
        "module",
        "endmodule",
        "if",
        "else",
        "for",
        "while",
        "case",
        "casez",
        "casex",
        "always",
        "always_ff",
        "always_comb",
        "initial",
        "function",
        "task",
        "generate",
        "begin",
        "end",
        "assign",
        "wire",
        "reg",
        "logic",
        "input",
        "output",
        "inout",
        "parameter",
        "localparam",
    }
)


@dataclass(frozen=True)
class PortDef:
    name: str
    direction: str  # "input" | "output" | "inout"
    range_expr: str | None


@dataclass(frozen=True)
class PortConn:
    port_name: str | None  # None when positional
    expr: str
    line: int


@dataclass(frozen=True)
class InstanceRef:
    module_name: str
    inst_name: str
    param_overrides: dict[str, str]
    connections: tuple[PortConn, ...]
    line: int


@dataclass(frozen=True)
class ModuleDef:
    name: str
    file: str
    line: int
    params: tuple[tuple[str, str], ...]
    localparams: tuple[tuple[str, str], ...]
    ports: tuple[PortDef, ...]
    signal_ranges: dict[str, str | None]
    assign_drivers: tuple[str, ...]
    instances: tuple[InstanceRef, ...]


def strip_comments_and_strings(source: str) -> str:
    out: list[str] = []
    i = 0
    n = len(source)
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            out.append("  ")
            i += 2
            while i < n and source[i] != "\n":
                out.append(" ")
                i += 1
        elif ch == "/" and nxt == "*":
            out.append("  ")
            i += 2
            while i < n and not (source[i] == "*" and i + 1 < n and source[i + 1] == "/"):
                out.append("\n" if source[i] == "\n" else " ")
                i += 1
            if i + 1 < n:
                out.append("  ")
                i += 2
        elif ch == '"':
            out.append(" ")
            i += 1
            while i < n and source[i] != '"':
                if source[i] == "\\" and i + 1 < n:
                    out.append("  ")
                    i += 2
                else:
                    out.append("\n" if source[i] == "\n" else " ")
                    i += 1
            if i < n:
                out.append(" ")
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _line_at(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _extract_balanced_parens(text: str, open_idx: int) -> tuple[str, int]:
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[open_idx + 1 : i], i + 1
        i += 1
    return text[open_idx + 1 :], n


def _parse_module_header(mod_rest: str) -> tuple[list[tuple[str, str]], list[PortDef], str]:
    """Parse optional `#(...)` parameter header and `(...)` port header, returning (params, ports, body)."""
    pos = 0
    n = len(mod_rest)
    params: list[tuple[str, str]] = []
    ports: list[PortDef] = []

    while pos < n and mod_rest[pos].isspace():
        pos += 1

    if pos < n and mod_rest[pos] == "#":
        pos += 1
        while pos < n and mod_rest[pos].isspace():
            pos += 1
        if pos < n and mod_rest[pos] == "(":
            p_inner, pos = _extract_balanced_parens(mod_rest, pos)
            for item in _split_top_level(p_inner, ","):
                m_kv = _PARAM_KV_RE.search(item)
                if m_kv:
                    params.append((m_kv.group(1), m_kv.group(2).strip()))

    while pos < n and mod_rest[pos].isspace():
        pos += 1

    if pos < n and mod_rest[pos] == "(":
        port_inner, pos = _extract_balanced_parens(mod_rest, pos)
        last_dir = ""
        last_rng: str | None = None
        for raw_entry in _split_top_level(port_inner, ","):
            entry = " ".join(raw_entry.split())
            m_ansi = _ANSI_PORT_RE.match(entry)
            if m_ansi:
                last_dir = m_ansi.group(1)
                last_rng = m_ansi.group(2)
                for p_name in m_ansi.group(3).split(","):
                    pn = p_name.strip()
                    if pn:
                        ports.append(PortDef(pn, last_dir, last_rng))
            elif last_dir:
                # Continuation like `input wire [7:0] a, b`
                pn = entry.strip()
                if pn:
                    ports.append(PortDef(pn, last_dir, last_rng))

    semi = mod_rest.find(";", pos)
    body = mod_rest[semi + 1 :] if semi != -1 else mod_rest[pos:]
    return params, ports, body


def _parse_instances(body: str, base_line: int) -> list[InstanceRef]:
    instances: list[InstanceRef] = []
    pos = 0
    while True:
        m = _INST_RE.search(body, pos)
        if not m:
            break
        mod_name = m.group(1)
        param_blk = m.group(2)
        inst_name = m.group(3)
        if mod_name in _NON_INST_KEYWORDS or inst_name in _NON_INST_KEYWORDS:
            pos = m.end()
            continue

        open_paren = m.end() - 1
        conn_inner, after_paren = _extract_balanced_parens(body, open_paren)
        # Ensure followed by ';'
        after_ws = after_paren
        while after_ws < len(body) and body[after_ws].isspace():
            after_ws += 1
        if after_ws >= len(body) or body[after_ws] != ";":
            pos = m.end()
            continue

        overrides: dict[str, str] = {}
        if param_blk:
            inner_p = param_blk.strip()[1:-1]
            for item in _split_top_level(inner_p, ","):
                m_named = re.match(r"^\.\s*([A-Za-z_][A-Za-z0-9_]*)\s*\((.+)\)$", item.strip(), re.DOTALL)
                if m_named:
                    overrides[m_named.group(1)] = m_named.group(2).strip()

        inst_line = base_line + _line_at(body, m.start(1)) - 1
        conns: list[PortConn] = []
        conn_base_line = base_line + _line_at(body, open_paren) - 1
        for item in _split_top_level(conn_inner, ","):
            stripped = item.strip()
            if not stripped:
                continue
            m_named = re.match(r"^\.\s*([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\)$", stripped, re.DOTALL)
            if m_named:
                conns.append(
                    PortConn(
                        port_name=m_named.group(1),
                        expr=m_named.group(2).strip(),
                        line=conn_base_line,
                    )
                )
            else:
                conns.append(PortConn(port_name=None, expr=stripped, line=conn_base_line))

        instances.append(
            InstanceRef(
                module_name=mod_name,
                inst_name=inst_name,
                param_overrides=overrides,
                connections=tuple(conns),
                line=inst_line,
            )
        )
        pos = after_ws + 1
    return instances


def parse_verilog_modules(source: str, filename: str = "<input>") -> list[ModuleDef]:
    """Parse all module definitions in a Verilog source string."""
    clean = strip_comments_and_strings(source)
    modules: list[ModuleDef] = []

    for m in _MOD_RE.finditer(clean):
        mod_name = m.group(1)
        mod_line = _line_at(clean, m.start(1))
        rest = m.group(2)
        hdr_params, hdr_ports, body = _parse_module_header(rest)
        body_offset = m.start(2) + (len(rest) - len(body))
        body_base_line = _line_at(clean, body_offset)

        body_params: list[tuple[str, str]] = list(hdr_params)
        localparams: list[tuple[str, str]] = []
        for pm in _PARAM_LINE_RE.finditer(body):
            kind = pm.group(1)
            for kv in _PARAM_KV_RE.finditer(pm.group(2)):
                pair = (kv.group(1), kv.group(2).strip())
                if kind == "parameter":
                    body_params.append(pair)
                else:
                    localparams.append(pair)

        ports = list(hdr_ports)
        if not ports:
            for bpm in _BODY_PORT_RE.finditer(body):
                pdir, prng, pnames = bpm.group(1), bpm.group(2), bpm.group(3)
                for pn in pnames.split(","):
                    clean_pn = pn.strip()
                    if clean_pn:
                        ports.append(PortDef(clean_pn, pdir, prng))

        signal_ranges: dict[str, str | None] = {p.name: p.range_expr for p in ports}
        for sm in _SIG_DECL_RE.finditer(body):
            srng, snames = sm.group(2), sm.group(3)
            for sn in snames.split(","):
                clean_sn = sn.split("=", 1)[0].strip()
                if clean_sn and clean_sn not in signal_ranges:
                    signal_ranges[clean_sn] = srng

        assign_drivers = tuple(am.group(1) for am in _ASSIGN_RE.finditer(body))
        instances = tuple(_parse_instances(body, body_base_line))

        modules.append(
            ModuleDef(
                name=mod_name,
                file=filename,
                line=mod_line,
                params=tuple(body_params),
                localparams=tuple(localparams),
                ports=tuple(ports),
                signal_ranges=signal_ranges,
                assign_drivers=assign_drivers,
                instances=instances,
            )
        )
    return modules


def collect_rtl_files(inputs: list[Path]) -> list[Path]:
    """Expand .v/.sv files, directories (recursive), and -f filelists."""
    files: list[Path] = []
    seen: set[Path] = set()

    def _add(p: Path) -> None:
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            files.append(p)

    for inp in inputs:
        if not inp.exists():
            raise FileNotFoundError(f"RTL path not found: {inp}")
        if inp.is_dir():
            for child in sorted(inp.rglob("*")):
                if child.is_file() and child.suffix.lower() in (".v", ".sv"):
                    _add(child)
        elif inp.suffix.lower() == ".f":
            base = inp.parent
            for raw in inp.read_text(encoding="utf-8").splitlines():
                line = raw.split("#", 1)[0].split("//", 1)[0].strip()
                if not line or line.startswith("-"):
                    continue
                target = Path(line) if Path(line).is_absolute() else (base / line)
                if not target.exists():
                    raise FileNotFoundError(f"Filelist entry not found: {target}")
                _add(target)
        else:
            _add(inp)
    return files


def resolve_module_params(mod: ModuleDef, overrides: dict[str, str] | None = None, parent_params: dict[str, int] | None = None) -> dict[str, int]:
    """Resolve parameter and localparam integer values for a module instance."""
    resolved: dict[str, int] = {}
    for pname, default_expr in mod.params:
        if overrides and pname in overrides:
            val = eval_const_int(overrides[pname], parent_params or {})
            if val is not None:
                resolved[pname] = val
                continue
        val = eval_const_int(default_expr, resolved)
        if val is not None:
            resolved[pname] = val

    for lname, lexpr in mod.localparams:
        val = eval_const_int(lexpr, resolved)
        if val is not None:
            resolved[lname] = val
    return resolved


def resolve_signal_widths(mod: ModuleDef, params: dict[str, int]) -> dict[str, int]:
    widths: dict[str, int] = {}
    for sig, rng in mod.signal_ranges.items():
        w = eval_range_width(rng, params)
        if w is not None:
            widths[sig] = w
    return widths
