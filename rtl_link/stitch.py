"""Automatic Verilog-2001 top-level wrapper stitcher."""

from __future__ import annotations

from .expr import eval_range_width
from .parser import ModuleDef, PortDef, resolve_module_params


def stitch_modules(modules: list[ModuleDef], top_name: str = "soc_top") -> str:
    """Stitch multiple Verilog modules into a clean top-level wrapper."""
    if not modules:
        raise ValueError("No modules provided to stitch")

    # Collect port occurrences across modules to detect internal point-to-point nets
    by_name: dict[str, list[tuple[ModuleDef, PortDef, int]]] = {}
    for mod in modules:
        params = resolve_module_params(mod)
        for port in mod.ports:
            w = eval_range_width(port.range_expr, params) or 1
            by_name.setdefault(port.name, []).append((mod, port, w))

    internal_wires: dict[str, int] = {}
    top_ports: list[tuple[str, str, int]] = []  # (dir, name, width)
    seen_top: set[str] = set()

    for pname, occs in by_name.items():
        dirs = {p.direction for _, p, _ in occs}
        widths = {w for _, _, w in occs}
        # Stitch internally if exactly one output drives >=1 inputs with matching width
        out_cnt = sum(1 for _, p, _ in occs if p.direction == "output")
        if out_cnt == 1 and "input" in dirs and len(widths) == 1:
            internal_wires[pname] = next(iter(widths))
            continue

        # Otherwise lift to top-level port (disambiguate if conflicting directions/widths)
        if len(dirs) == 1 and len(widths) == 1:
            if pname not in seen_top:
                seen_top.add(pname)
                top_ports.append((next(iter(dirs)), pname, next(iter(widths))))
        else:
            for mod, p, w in occs:
                ext_name = f"{mod.name.lower()}_{p.name}"
                if ext_name not in seen_top:
                    seen_top.add(ext_name)
                    top_ports.append((p.direction, ext_name, w))

    lines = [
        "// Auto-generated top-level wrapper by rtl-link.",
        f"module {top_name} (",
    ]
    for idx, (pdir, pname, width) in enumerate(top_ports):
        rng = f"[{width - 1}:0] " if width > 1 else ""
        comma = "," if idx < len(top_ports) - 1 else ""
        kw = "wire"
        lines.append(f"    {pdir:<6} {kw} {rng}{pname}{comma}")
    lines.extend([");", ""])

    if internal_wires:
        for wname, width in sorted(internal_wires.items()):
            rng = f"[{width - 1}:0] " if width > 1 else ""
            lines.append(f"    wire {rng}{wname};")
        lines.append("")

    for mod in modules:
        inst_name = f"u_{mod.name.lower()}"
        lines.append(f"    {mod.name} {inst_name} (")
        params = resolve_module_params(mod)
        for pidx, port in enumerate(mod.ports):
            w = eval_range_width(port.range_expr, params) or 1
            if port.name in internal_wires or port.name in seen_top:
                sig = port.name
            else:
                sig = f"{mod.name.lower()}_{port.name}"
            comma = "," if pidx < len(mod.ports) - 1 else ""
            lines.append(f"        .{port.name}({sig}){comma}")
        lines.extend(["    );", ""])

    lines.extend(["endmodule", ""])
    return "\n".join(lines)
