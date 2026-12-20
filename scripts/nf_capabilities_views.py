"""能力注册表的派生视图渲染：CLI help 文本、MCP tool 定义/payload、TUI 能力目录。"""
from __future__ import annotations

import json
import pprint


def _help_lines(doc: dict) -> list[str]:
    lines = []
    for e in doc["entries"]:
        risk = "读" if e["annotations"]["readOnlyHint"] else "写"
        bits = [risk]
        if e["capability"]:
            bits.append(e["capability"])
        if e["deprecated"]:
            bits.append("deprecated%s" % ("→" + str(e["replaced_by"]) if e["replaced_by"] else ""))
        lines.append("  %-28s %s" % (e["name"], "[" + "/".join(bits) + "] " + e["summary"][:92]))
    return lines


def help_module_text(doc: dict) -> str:
    lines = _help_lines(doc)
    payload = "\n".join(lines)
    return (
        '"""生成物 · 请勿手改；生成：python scripts/nf_capabilities.py --write。\n'
        'CLI help 的注册表视图（registry_digest 与 app/capability-registry.json 同源）。"""\n'
        "REGISTRY_SCHEMA = %r\n" % doc["schema"]
        + "REGISTRY_VERSION = %r\n" % doc["version"]
        + "REGISTRY_DIGEST = %r\n" % doc["registry_digest"]
        + "TEXT = %r\n" % payload
    )


def mcp_tool_defs(doc: dict) -> list[dict]:
    tools = []
    for e in doc["entries"]:
        surf = e.get("surfaces") or {}
        mcp = surf.get("mcp")
        if not isinstance(mcp, dict) or not mcp.get("tool"):
            continue
        desc = e["summary"]
        if not e["annotations"]["readOnlyHint"]:
            desc += " [写能力：需 params._meta.consent=true + 会话 capability 授权]"
        if e.get("deprecated"):
            desc += " [deprecated%s]" % ("，替代：" + str(e["replaced_by"]) if e.get("replaced_by") else "")
        tools.append({
            "name": e["name"],
            "title": e["title"],
            "description": desc,
            "inputSchema": e["input_schema"],
            "outputSchema": e["output_schema"],
            "annotations": e["annotations"],
            "registry_digest": doc["registry_digest"],
        })
    return tools


def mcp_payload(doc: dict) -> dict:
    return {
        "schema": "nf-mcp-capability-tools/1",
        "registry_schema": doc["schema"],
        "registry_version": doc["version"],
        "registry_digest": doc["registry_digest"],
        "tools": mcp_tool_defs(doc),
    }


def mcp_text(doc: dict) -> str:
    return json.dumps(mcp_payload(doc), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def tui_catalog_text(doc: dict) -> str:
    keep = []
    for e in doc["entries"]:
        surf = e.get("surfaces") or {}
        tui = surf.get("tui")
        if not isinstance(tui, dict):
            continue
        keep.append({
            "name": e["name"], "title": e["title"], "summary": e["summary"],
            "risk": "read" if e["annotations"]["readOnlyHint"] else "write",
            "side_effect": e["side_effect"], "capability": e["capability"],
            "read_only": e["annotations"]["readOnlyHint"],
            "consent_required": e["consent_required"], "status": e["status"],
            "deprecated": e["deprecated"], "replaced_by": e["replaced_by"],
            "required": list((e["input_schema"] or {}).get("required") or []),
            "input_fields": sorted((e["input_schema"] or {}).get("properties") or {}),
            "output_fields": sorted((e["output_schema"] or {}).get("properties") or {}),
            "input_schema": e["input_schema"],
            "output_schema": e["output_schema"],
            "surfaces": surf,
            "examples": len(e.get("examples") or []),
            "errors": list(e.get("errors") or []),
        })
    return (
        '"""生成物 · 请勿手改；生成：python scripts/nf_capabilities.py --write。"""\n'
        "REGISTRY_VERSION = %r\n" % doc["version"]
        + "REGISTRY_DIGEST = %r\n" % doc["registry_digest"]
        + "CAPABILITIES = " + pprint.pformat(keep, width=96, sort_dicts=False) + "\n"
    )
