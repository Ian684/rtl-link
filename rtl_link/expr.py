"""Safe Verilog constant expression evaluator and signal-expression width resolver."""

from __future__ import annotations

import ast
import math
import operator
import re

_V_LITERAL_RE = re.compile(r"\b(\d+)?'([sS]?[bBoOdDhH])([0-9a-fA-FxXzZ_]+)\b")
_SLICE_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\[\s*([^:\]]+)\s*:\s*([^\]]+)\s*\]\s*$")
_BIT_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\[\s*([^:\]]+)\s*\]\s*$")
_IDENT_ONLY_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*$")
_REPL_RE = re.compile(r"^\s*\{\s*([^{}]+?)\s*\{(.+)\}\s*\}\s*$")

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.LShift: operator.lshift,
    ast.RShift: operator.rshift,
    ast.BitAnd: operator.and_,
    ast.BitOr: operator.or_,
    ast.BitXor: operator.xor,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Invert: operator.invert,
}


def _clog2(n: int) -> int:
    if n <= 1:
        return 0
    return math.ceil(math.log2(n))


def _replace_v_literals(expr: str) -> str:
    def _sub(m: re.Match[str]) -> str:
        base_ch = m.group(2)[-1].lower()
        digits = m.group(3).replace("_", "")
        if any(c in digits.lower() for c in ("x", "z", "?")):
            return "0"
        base = {"b": 2, "o": 8, "d": 10, "h": 16}[base_ch]
        return str(int(digits, base))

    return _V_LITERAL_RE.sub(_sub, expr)


def _split_top_level(text: str, sep: str = ",") -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    depth_p = 0
    depth_b = 0
    depth_c = 0
    for ch in text:
        if ch == "(":
            depth_p += 1
        elif ch == ")":
            depth_p = max(0, depth_p - 1)
        elif ch == "[":
            depth_b += 1
        elif ch == "]":
            depth_b = max(0, depth_b - 1)
        elif ch == "{":
            depth_c += 1
        elif ch == "}":
            depth_c = max(0, depth_c - 1)
        if ch == sep and depth_p == 0 and depth_b == 0 and depth_c == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def eval_const_int(expr: str, params: dict[str, int]) -> int | None:
    """Safely evaluate a Verilog constant integer expression with $clog2 and params."""
    txt = expr.strip()
    if not txt:
        return None
    txt = txt.replace("$clog2", "__clog2__")
    txt = _replace_v_literals(txt)
    txt = txt.replace("/", "//")
    # Convert simple single-level ternary `c ? a : b` if present
    if "?" in txt and ":" in txt:
        q_idx = txt.find("?")
        c_idx = txt.find(":", q_idx)
        cond_s = txt[:q_idx].strip()
        t_s = txt[q_idx + 1 : c_idx].strip()
        f_s = txt[c_idx + 1 :].strip()
        c_val = eval_const_int(cond_s, params)
        if c_val is None:
            return None
        return eval_const_int(t_s if c_val else f_s, params)

    try:
        tree = ast.parse(txt, mode="eval")
    except SyntaxError:
        return None

    def _eval(node: ast.AST) -> int:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return int(node.value)
        if isinstance(node, ast.Name):
            if node.id in params:
                return int(params[node.id])
            raise ValueError(f"Unknown param {node.id}")
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            return int(_BIN_OPS[type(node.op)](_eval(node.left), _eval(node.right)))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return int(_UNARY_OPS[type(node.op)](_eval(node.operand)))
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "__clog2__"
            and len(node.args) == 1
        ):
            return _clog2(_eval(node.args[0]))
        raise ValueError("Unsupported AST node")

    try:
        return _eval(tree)
    except (ValueError, ZeroDivisionError):
        return None


def eval_range_width(range_expr: str | None, params: dict[str, int]) -> int | None:
    """Evaluate a `[msb:lsb]` declaration range into bit-width."""
    if not range_expr:
        return 1
    inner = range_expr.strip()
    if inner.startswith("[") and inner.endswith("]"):
        inner = inner[1:-1].strip()
    if ":" not in inner:
        return None
    msb_s, lsb_s = inner.split(":", 1)
    msb = eval_const_int(msb_s, params)
    lsb = eval_const_int(lsb_s, params)
    if msb is None or lsb is None:
        return None
    return abs(msb - lsb) + 1


def is_constant_expr(expr: str, params: dict[str, int]) -> bool:
    """Return True if expr evaluates purely from literals/params (no net/reg signals)."""
    stripped = expr.strip()
    if not stripped:
        return False
    if _V_LITERAL_RE.fullmatch(stripped):
        return True
    return eval_const_int(stripped, params) is not None


def eval_expr_width(
    expr: str,
    signal_widths: dict[str, int],
    params: dict[str, int],
) -> int | None:
    """Determine bit-width of a parent port connection expression."""
    txt = expr.strip()
    if not txt:
        return None

    # Sized Verilog literal e.g. 8'hFF, 1'b0
    m_lit = _V_LITERAL_RE.fullmatch(txt)
    if m_lit:
        if m_lit.group(1):
            return int(m_lit.group(1))
        return 32

    # Plain decimal integer e.g. 0, 1 (unsized in Verilog = 32, wait: common 1'b0 vs 0)
    if re.fullmatch(r"\d+", txt):
        return 32

    # Replication {N{inner}}
    m_rep = _REPL_RE.match(txt)
    if m_rep:
        count = eval_const_int(m_rep.group(1), params)
        inner_w = eval_expr_width(m_rep.group(2), signal_widths, params)
        if count is not None and count > 0 and inner_w is not None:
            return count * inner_w
        return None

    # Concatenation {a, b, c}
    if txt.startswith("{") and txt.endswith("}"):
        items = _split_top_level(txt[1:-1], ",")
        total = 0
        for item in items:
            w = eval_expr_width(item, signal_widths, params)
            if w is None:
                return None
            total += w
        return total

    # Slice sig[msb:lsb]
    m_slc = _SLICE_RE.match(txt)
    if m_slc:
        return eval_range_width(f"[{m_slc.group(2)}:{m_slc.group(3)}]", params)

    # Single bit index sig[idx]
    m_bit = _BIT_RE.match(txt)
    if m_bit:
        return 1

    # Identifier
    m_id = _IDENT_ONLY_RE.match(txt)
    if m_id:
        return signal_widths.get(m_id.group(1))

    return None
