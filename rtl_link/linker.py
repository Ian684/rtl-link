"""Cross-module Verilog linker, width checker, and hierarchy tree builder."""

from __future__ import annotations

from dataclasses import dataclass

from .expr import eval_expr_width, eval_range_width, is_constant_expr
from .parser import ModuleDef, PortDef, resolve_module_params, resolve_signal_widths


@dataclass(frozen=True)
class LinkFinding:
    rule: str
    severity: str  # "ERROR" | "WARNING"
    file: str
    line: int
    parent_module: str
    instance: str
    message: str


@dataclass(frozen=True)
class TreeNode:
    module_name: str
    instance_name: str
    params: dict[str, int]
    blackbox: bool
    children: tuple["TreeNode", ...]


@dataclass(frozen=True)
class LinkReport:
    top_module: str
    modules: dict[str, ModuleDef]
    tree: TreeNode
    findings: tuple[LinkFinding, ...]


def infer_top_module(modules: dict[str, ModuleDef]) -> str:
    """Pick top module (not instantiated by any other module), or first module."""
    if not modules:
        raise ValueError("No Verilog modules found in input files")
    instantiated = {
        inst.module_name
        for mod in modules.values()
        for inst in mod.instances
        if inst.module_name != mod.name
    }
    roots = [name for name in modules if name not in instantiated]
    return roots[0] if roots else next(iter(modules))


def build_hierarchy_tree(
    modules: dict[str, ModuleDef],
    top_name: str,
    allow_blackbox: bool = False,
) -> tuple[TreeNode, list[LinkFinding]]:
    """Build resolved hierarchy tree and detect cycles / missing modules."""
    findings: list[LinkFinding] = []
    seen_cycles: set[tuple[str, str]] = set()
    seen_missing: set[tuple[str, int]] = set()

    def _walk(
        mod_name: str,
        inst_name: str,
        params: dict[str, int],
        stack: set[str],
    ) -> TreeNode:
        mod = modules.get(mod_name)
        if mod is None:
            return TreeNode(mod_name, inst_name, params, True, ())

        children: list[TreeNode] = []
        for inst in mod.instances:
            child_mod = modules.get(inst.module_name)
            if child_mod is None:
                key = (mod.file, inst.line)
                if key not in seen_missing:
                    seen_missing.add(key)
                    findings.append(
                        LinkFinding(
                            rule="LINK_UNKNOWN_MODULE",
                            severity="WARNING" if allow_blackbox else "ERROR",
                            file=mod.file,
                            line=inst.line,
                            parent_module=mod.name,
                            instance=inst.inst_name,
                            message=f"Instance '{inst.inst_name}' references undefined module '{inst.module_name}'",
                        )
                    )
                children.append(TreeNode(inst.module_name, inst.inst_name, {}, True, ()))
                continue

            if inst.module_name in stack:
                ckey = (mod.name, inst.module_name)
                if ckey not in seen_cycles:
                    seen_cycles.add(ckey)
                    findings.append(
                        LinkFinding(
                            rule="LINK_CYCLE",
                            severity="ERROR",
                            file=mod.file,
                            line=inst.line,
                            parent_module=mod.name,
                            instance=inst.inst_name,
                            message=f"Cyclic instantiation: '{mod.name}' -> '{inst.module_name}'",
                        )
                    )
                continue

            child_params = resolve_module_params(child_mod, inst.param_overrides, params)
            children.append(
                _walk(inst.module_name, inst.inst_name, child_params, stack | {inst.module_name})
            )

        return TreeNode(mod_name, inst_name, params, False, tuple(children))

    top_mod = modules.get(top_name)
    if top_mod is None:
        raise ValueError(f"Top module {top_name!r} not found in parsed modules: {sorted(modules)}")
    top_params = resolve_module_params(top_mod)
    tree = _walk(top_name, top_name, top_params, {top_name})
    return tree, findings


def audit_design(
    modules: dict[str, ModuleDef],
    top_module: str | None = None,
    allow_blackbox: bool = False,
) -> LinkReport:
    """Perform cross-module port, width, direction, and multi-driver checks."""
    top_name = top_module or infer_top_module(modules)
    tree, findings = build_hierarchy_tree(modules, top_name, allow_blackbox=allow_blackbox)

    # Audit every resolved module in the design
    for parent in modules.values():
        parent_params = resolve_module_params(parent)
        parent_widths = resolve_signal_widths(parent, parent_params)
        wire_drivers: dict[str, list[tuple[str, int]]] = {}
        for drv in parent.assign_drivers:
            wire_drivers.setdefault(drv, []).append(("assign", parent.line))

        for inst in parent.instances:
            child = modules.get(inst.module_name)
            if child is None:
                continue
            child_params = resolve_module_params(child, inst.param_overrides, parent_params)
            child_port_map: dict[str, PortDef] = {p.name: p for p in child.ports}
            connected_ports: set[str] = set()

            for idx, conn in enumerate(inst.connections):
                if conn.port_name is None:
                    if idx >= len(child.ports):
                        findings.append(
                            LinkFinding(
                                "LINK_UNKNOWN_PORT",
                                "ERROR",
                                parent.file,
                                conn.line,
                                parent.name,
                                inst.inst_name,
                                f"Too many positional connections on '{inst.inst_name}' ({child.name} has {len(child.ports)} ports)",
                            )
                        )
                        continue
                    port = child.ports[idx]
                else:
                    if conn.port_name not in child_port_map:
                        findings.append(
                            LinkFinding(
                                "LINK_UNKNOWN_PORT",
                                "ERROR",
                                parent.file,
                                conn.line,
                                parent.name,
                                inst.inst_name,
                                f"Port '.{conn.port_name}' does not exist on module '{child.name}'",
                            )
                        )
                        continue
                    port = child_port_map[conn.port_name]

                connected_ports.add(port.name)
                if not conn.expr:
                    if port.direction == "input":
                        findings.append(
                            LinkFinding(
                                "LINK_UNCONNECTED_INPUT",
                                "ERROR",
                                parent.file,
                                conn.line,
                                parent.name,
                                inst.inst_name,
                                f"Input port '.{port.name}()' of '{inst.inst_name}' ({child.name}) is left empty",
                            )
                        )
                    continue

                if port.direction in ("output", "inout") and is_constant_expr(conn.expr, parent_params):
                    findings.append(
                        LinkFinding(
                            "LINK_CONST_TO_OUTPUT",
                            "ERROR",
                            parent.file,
                            conn.line,
                            parent.name,
                            inst.inst_name,
                            f"{port.direction} port '.{port.name}({conn.expr})' cannot be tied to a constant",
                        )
                    )

                if port.direction == "output":
                    # Track plain signal drivers for multi-driver detection
                    sig = conn.expr.strip()
                    if sig.isidentifier():
                        wire_drivers.setdefault(sig, []).append((f"{inst.inst_name}.{port.name}", conn.line))

                child_w = eval_range_width(port.range_expr, child_params)
                parent_w = eval_expr_width(conn.expr, parent_widths, parent_params)
                if child_w is not None and parent_w is not None and child_w != parent_w:
                    findings.append(
                        LinkFinding(
                            "LINK_WIDTH_MISMATCH",
                            "ERROR",
                            parent.file,
                            conn.line,
                            parent.name,
                            inst.inst_name,
                            f"Width mismatch on '{inst.inst_name}.{port.name}': "
                            f"child port is {child_w}-bit, connected '{conn.expr}' is {parent_w}-bit",
                        )
                    )

            for port in child.ports:
                if port.direction == "input" and port.name not in connected_ports:
                    findings.append(
                        LinkFinding(
                            "LINK_UNCONNECTED_INPUT",
                            "ERROR",
                            parent.file,
                            inst.line,
                            parent.name,
                            inst.inst_name,
                            f"Required input port '{port.name}' of '{inst.inst_name}' ({child.name}) is unconnected",
                        )
                    )

        for sig, drvs in wire_drivers.items():
            if len(drvs) > 1:
                # Multiple output drivers on same net
                names = ", ".join(d[0] for d in drvs)
                findings.append(
                    LinkFinding(
                        "LINK_MULTI_DRIVER",
                        "ERROR",
                        parent.file,
                        drvs[1][1],
                        parent.name,
                        sig,
                        f"Net '{sig}' in '{parent.name}' has multiple drivers: {names}",
                    )
                )

    findings.sort(key=lambda f: (f.file, f.line, f.rule, f.instance))
    return LinkReport(
        top_module=top_name,
        modules=modules,
        tree=tree,
        findings=tuple(findings),
    )
