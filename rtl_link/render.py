"""Output formatters (text, json, md, mermaid, dot) for rtl-link."""

from __future__ import annotations

import json

from .linker import LinkReport, TreeNode


def _tree_lines(node: TreeNode, prefix: str = "", is_last: bool = True, is_root: bool = True) -> list[str]:
    p_str = ""
    if node.params:
        shown = ", ".join(f"{k}={v}" for k, v in list(node.params.items())[:4])
        p_str = f" #({shown})"
    bb = " [blackbox]" if node.blackbox else ""
    label = (
        f"{node.module_name}{p_str}"
        if is_root
        else f"{node.instance_name} : {node.module_name}{p_str}{bb}"
    )

    if is_root:
        lines = [label]
        child_prefix = ""
    else:
        branch = "`-- " if is_last else "|-- "
        lines = [f"{prefix}{branch}{label}"]
        child_prefix = prefix + ("    " if is_last else "|   ")

    for idx, child in enumerate(node.children):
        lines.extend(
            _tree_lines(child, child_prefix, idx == len(node.children) - 1, is_root=False)
        )
    return lines


def render_mermaid(report: LinkReport) -> str:
    lines = ["flowchart TD"]
    seen_edges: set[tuple[str, str, str]] = set()

    def _walk(node: TreeNode) -> None:
        for ch in node.children:
            edge = (node.module_name, ch.module_name, ch.instance_name)
            if edge not in seen_edges:
                seen_edges.add(edge)
                arrow = "-.->" if ch.blackbox else "-->"
                lines.append(f"    {node.module_name} {arrow}|{ch.instance_name}| {ch.module_name}")
            if not ch.blackbox:
                _walk(ch)

    _walk(report.tree)
    if len(lines) == 1:
        lines.append(f"    {report.top_module}")
    return "\n".join(lines)


def render_dot(report: LinkReport) -> str:
    lines = [f'digraph "{report.top_module}" {{', "  rankdir=TB;"]
    seen_edges: set[tuple[str, str, str]] = set()

    def _walk(node: TreeNode) -> None:
        for ch in node.children:
            edge = (node.module_name, ch.module_name, ch.instance_name)
            if edge not in seen_edges:
                seen_edges.add(edge)
                style = ' style=dashed' if ch.blackbox else ""
                lines.append(f'  "{node.module_name}" -> "{ch.module_name}" [label="{ch.instance_name}"{style}];')
            if not ch.blackbox:
                _walk(ch)

    _walk(report.tree)
    lines.append("}")
    return "\n".join(lines)


def render_tree(report: LinkReport, fmt: str = "text") -> str:
    if fmt == "mermaid":
        return render_mermaid(report)
    if fmt == "dot":
        return render_dot(report)
    if fmt == "json":
        def _node_dict(n: TreeNode) -> dict:
            return {
                "module": n.module_name,
                "instance": n.instance_name,
                "params": n.params,
                "blackbox": n.blackbox,
                "children": [_node_dict(c) for c in n.children],
            }
        return json.dumps({"top": report.top_module, "tree": _node_dict(report.tree)}, indent=2)
    return "\n".join(_tree_lines(report.tree))


def render_audit(report: LinkReport, fmt: str = "text") -> str:
    if fmt == "json":
        return json.dumps(
            {
                "top_module": report.top_module,
                "module_count": len(report.modules),
                "finding_count": len(report.findings),
                "findings": [
                    {
                        "rule": f.rule,
                        "severity": f.severity,
                        "file": f.file,
                        "line": f.line,
                        "parent_module": f.parent_module,
                        "instance": f.instance,
                        "message": f.message,
                    }
                    for f in report.findings
                ],
            },
            indent=2,
        )

    if fmt == "md":
        lines = [
            f"# RTL Link Audit (`{report.top_module}`)",
            "",
            f"- **Modules Parsed**: {len(report.modules)}",
            f"- **Findings**: {len(report.findings)}",
            "",
            "```mermaid",
            render_mermaid(report),
            "```",
            "",
        ]
        if report.findings:
            lines.extend(["| Severity | Rule | Location | Message |", "| --- | --- | --- | --- |"])
            for f in report.findings:
                lines.append(f"| `{f.severity}` | `{f.rule}` | `{f.parent_module}:{f.line}` | {f.message} |")
        else:
            lines.append("All module ports, widths, and drivers linked cleanly.")
        return "\n".join(lines)

    err_cnt = sum(1 for f in report.findings if f.severity == "ERROR")
    warn_cnt = sum(1 for f in report.findings if f.severity == "WARNING")
    status = "CLEAN" if not report.findings else f"{err_cnt} ERROR(S), {warn_cnt} WARNING(S)"

    lines = [
        f"RTL Link [{report.top_module}] — Status: {status}",
        f"Modules: {len(report.modules)} parsed | Findings: {len(report.findings)}",
        "",
        "Hierarchy:",
    ]
    lines.extend(f"  {ln}" for ln in _tree_lines(report.tree))
    if report.findings:
        lines.append("")
        for f in report.findings:
            lines.append(f"  [{f.severity:<7}] {f.parent_module}:L{f.line:<3} {f.rule:<22} {f.message}")
    return "\n".join(lines)
