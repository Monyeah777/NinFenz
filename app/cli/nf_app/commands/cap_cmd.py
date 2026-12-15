"""cap：能力注册表与授权判定（D3 的命令面）。

只做两件不产生副作用的事：
- `nf cap list`：把注册表（op → 能力）吐出来，便于对账；
- `nf cap check --grant <file> --capability <name>`：判定一个会话能不能用某能力。

为什么不在这里"记住授权"：授权是会话级事实，落盘位置属于端壳（App/MCP）的职责；
在 CLI 里藏一份默认授权，等于给"未授权"开了一个隐身后门。
"""

from __future__ import annotations

import json
from pathlib import Path

from .. import core
from ..errors import AppError
from ..io_utils import read_text
from .common import Outcome, format_human


def _load_grant(path: str) -> dict:
    raw = read_text(Path(path))
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError(
            "NF-E-002",
            message=f"授权文件不是合法 JSON：{exc}",
            fix="按 app/schema/nf-capability-grant.schema.json 写",
        )
    if not isinstance(doc, dict):
        raise AppError("NF-E-002", message="授权文件顶层必须是对象", fix="按 schema 修正")
    return doc


def cmd_list(args) -> Outcome:
    result = core.call_ok("capability-list", {})
    from ..capability_contract import load_registry

    registry = load_registry()
    if registry.get("registry_digest") != result.get("registry_digest"):
        raise AppError(
            "NF-E-005",
            message="核心 capability-list 的 registry_digest 与本机 registry 不一致",
            fix="重建 nf-app-core 或运行 python scripts/nf_capabilities.py --write",
        )
    entries = registry.get("entries") or []
    read_ops = sorted(e["name"] for e in entries if (e.get("annotations") or {}).get("readOnlyHint"))
    write_ops = sorted(e["name"] for e in entries if not (e.get("annotations") or {}).get("readOnlyHint"))
    result = dict(result)
    result["entries"] = [
        {"name": e.get("name"), "title": e.get("title"),
         "side_effect": e.get("side_effect"), "capability": e.get("capability"),
         "consent_required": e.get("consent_required"),
         "read_only": bool((e.get("annotations") or {}).get("readOnlyHint")),
         "deprecated": e.get("deprecated"), "replaced_by": e.get("replaced_by")}
        for e in entries
    ]
    result["risk_views"] = {
        "read": read_ops,
        "write": write_ops,
        "authorization_required": sorted(
            {e["name"] for e in entries if e.get("capability") or e.get("side_effect") == "fs_write"}),
        "consent_required": sorted(e["name"] for e in entries if e.get("consent_required")),
    }
    caps = result.get("capabilities") or []
    rows = [
        ("version", result.get("version")),
        ("digest", str(result.get("digest"))[:16] + "…"),
        ("registry", "%s · %s" % (result.get("registry_version"),
                                   str(result.get("registry_digest"))[:16] + "…")),
        ("风险", "读 %d · 写 %d · 需 capability 授权 %d · 需 consent %d"
         % (len(read_ops), len(write_ops), len(result["risk_views"]["authorization_required"]),
            len(result["risk_views"]["consent_required"]))),
        ("能力", ", ".join(caps)),
        ("op 数", len(result.get("ops") or [])),
    ]
    return Outcome(result=result, human=format_human("能力注册表", rows))


def cmd_check(args) -> Outcome:
    grant = _load_grant(args.grant)
    envelope = core.call("cap-check", {"grant": grant, "capability": args.capability})
    err = core.envelope_from_core(envelope)
    if err is not None:
        # 未授权是**判定结果**，不是崩溃：保留 exit/code，让调用方按契约处理。
        raise err
    result = envelope.get("result") or {}
    rows = [
        ("能力", result.get("capability")),
        ("会话", result.get("session")),
        ("主体", json.dumps(result.get("actor"), ensure_ascii=False, sort_keys=True)),
        ("理由", result.get("reason")),
        ("注册表", result.get("registry_version")),
    ]
    return Outcome(result=result, human=format_human("授权通过", rows))

def cmd_show(args) -> Outcome:
    """V6-04：单条能力卡（title/风险/参数/面/例子/弃用），来自 nf-capability-registry/1。"""
    result = core.call_ok("capability-get", {"name": args.name})
    e = result.get("entry") or {}
    ann = e.get("annotations") or {}
    surf = e.get("surfaces") or {}
    lines = [
        f"能力 {e.get('name')} · {e.get('title')}",
        f"侧效 {e.get('side_effect')} · capability {e.get('capability')} · consent_required {e.get('consent_required')}",
        f"readOnly {ann.get('readOnlyHint')} · destructive {ann.get('destructiveHint')} · idempotent {ann.get('idempotentHint')} · openWorld {ann.get('openWorldHint')}",
        f"status {e.get('status')} · deprecated {e.get('deprecated')} · replaced_by {e.get('replaced_by')}",
        "surfaces " + ", ".join(k for k in ("cli", "mcp", "ui", "tui") if surf.get(k)) + f" · nf_tools {surf.get('nf_tools')}",
        "input fields: " + ", ".join((e.get("input_schema") or {}).get("properties", {}).keys()),
        "required: " + ", ".join((e.get("input_schema") or {}).get("required") or []),
        f"registry_digest {result.get('registry_digest')}",
    ]
    if e.get("examples"):
        lines.append(f"examples: {len(e.get('examples') or [])}（见 --json）")
    return Outcome(result=result, human="\n".join(lines))
