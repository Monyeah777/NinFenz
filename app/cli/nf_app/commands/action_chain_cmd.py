"""V7-55 任务链（多步）CLI：nf action-chain create|show|list|step|fail|rollback|resume|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import action_chain as ac
from ..canonical import JsonParseError, loads_strict
from ..errors import AppError
from .common import Outcome

NL = chr(10)


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = (os.environ.get("NFSTUDIO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        return (Path(local) / "NFStudio").resolve()
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _finish(res: dict, *, verify: bool = False) -> Outcome:
    state = res.get("state")
    issues = res.get("issues") or []
    first = issues[0] if issues else {"code": "invalid", "path": "$", "reason": "完整性失败"}
    if state == "invalid":
        code = "NF-ACL-003"
        raise AppError(code, message="任务链校验未通过（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    if state == "stale" and verify:
        code = "NF-ACL-004"
        raise AppError(code, message="任务链已 stale（--expect-digest 与当前存储 chain_digest 不一致）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    human = res.get("human")
    if not isinstance(human, str):
        human = ac.render_verify(res) if "checks" in res else str(res)
    return Outcome(result=res, human=human)


def _parse_input(args):
    raw = getattr(args, "input_json", None)
    path = getattr(args, "input_file", None)
    if raw is not None and path is not None:
        raise AppError("NF-ACL-001", message="--input 与 --input-file 只能给一个", path="$.input")
    if raw is None and path is None:
        raise AppError("NF-ACL-001", message="create 必须给初始输入：--input JSON 或 --input-file FILE（可为 null）", path="$.input")
    if raw is not None:
        try:
            return loads_strict(raw)
        except JsonParseError as exc:
            raise AppError("NF-ACL-001", message="--input 不是合法严格 JSON（禁浮点/重复键/BOM）：" + str(exc)[:240], path="$.input") from exc
    p = Path(str(path)).expanduser()
    try:
        data = p.read_bytes()
    except OSError as exc:
        raise AppError("NF-ACL-001", message="--input-file 不可读：" + str(p) + ": " + str(exc)[:160], path="$.input") from exc
    try:
        return loads_strict(data)
    except JsonParseError as exc:
        raise AppError("NF-ACL-001", message="--input-file 不是合法严格 JSON（禁浮点/重复键/BOM）：" + str(exc)[:240], path="$.input") from exc


def cmd_create(args) -> Outcome:
    value = _parse_input(args)
    res = ac.create(_root(args), args.title, list(getattr(args, "step", None) or []), value, task_ref=getattr(args, "task_ref", None), at=getattr(args, "at", None))
    return Outcome(result=res, human=res["human"])


def cmd_show(args) -> Outcome:
    res = ac.show(_root(args), args.chain)
    return _finish(res)


def cmd_list(args) -> Outcome:
    res = ac.list_chains(_root(args))
    return Outcome(result=res, human=ac.render_list(res))


def cmd_step(args) -> Outcome:
    res = ac.step(_root(args), args.chain, step_ref=getattr(args, "step", None), at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=res, human=res["human"])


def cmd_resume(args) -> Outcome:
    res = ac.resume(_root(args), args.chain, step_ref=getattr(args, "step", None), at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=res, human=res["human"])


def cmd_fail(args) -> Outcome:
    res = ac.fail(_root(args), args.chain, reason=args.reason, step_ref=getattr(args, "step", None), at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=res, human=res["human"])


def cmd_rollback(args) -> Outcome:
    res = ac.rollback(_root(args), args.chain, step_ref=getattr(args, "step", None), at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=res, human=res["human"])


def cmd_verify(args) -> Outcome:
    res = ac.verify(_root(args), args.chain, expect_digest=getattr(args, "expect_digest", None))
    return _finish(res, verify=True)

