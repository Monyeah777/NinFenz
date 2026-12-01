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
    caps = result.get("capabilities") or []
    rows = [
        ("version", result.get("version")),
        ("digest", str(result.get("digest"))[:16] + "…"),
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
