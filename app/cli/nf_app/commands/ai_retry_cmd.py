"""V7-56 重试与反馈 CLI：nf ai-retry start|submit|run|show|list|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .. import ai_retry as ar
from ..canonical import JsonParseError, loads_strict
from ..errors import AppError
from .common import Outcome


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


def _read_json_file(path: Any, flag: str) -> Any:
    p = Path(str(path)).expanduser()
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise AppError("NF-RTY-001", message=flag + " 不可读：" + str(p) + ": " + str(exc)[:160], path="$.input") from exc
    try:
        return loads_strict(raw)
    except JsonParseError as exc:
        raise AppError("NF-RTY-001", message=flag + " 不是合法严格 JSON（禁浮点/重复键/BOM）：" + str(exc)[:240], path="$.input") from exc


def _finish_verify(res: dict) -> Outcome:
    state = res.get("state")
    issues = res.get("issues") or []
    first = issues[0] if issues else {"code": "invalid", "path": "$", "reason": "完整性失败"}
    if state == "invalid":
        raise AppError("NF-RTY-003", message="重试运行校验未通过（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    if state == "stale":
        raise AppError("NF-RTY-004", message="重试运行已 stale（--expect-digest 与当前存储 run_digest 不一致）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    human = res.get("human")
    if not isinstance(human, str):
        human = ar.render_verify(res)
    return Outcome(result=res, human=human)


def cmd_start(args) -> Outcome:
    schema = _read_json_file(args.schema, "--schema")
    constraints = None
    if getattr(args, "constraints", None) is not None:
        constraints = _read_json_file(args.constraints, "--constraints")
    schema_id = getattr(args, "schema_id", None)
    if schema_id is None:
        schema_id = Path(str(args.schema)).stem
    res = ar.start(_root(args), schema_id, schema, constraints, task_ref=getattr(args, "task_ref", None),
                   max_attempts=getattr(args, "max_attempts", ar.DEFAULT_ATTEMPTS), at=getattr(args, "at", None))
    return Outcome(result=res, human=res["human"])


def _candidate_arg(args) -> Any:
    raw = getattr(args, "candidate_json", None)
    path = getattr(args, "candidate_file", None)
    if raw is not None and path is not None:
        raise AppError("NF-RTY-001", message="--candidate 与 --candidate-file 只能给一个", path="$.candidate")
    if raw is None and path is None:
        raise AppError("NF-RTY-001", message="submit 必须给候选：--candidate JSON 或 --candidate-file FILE", path="$.candidate")
    if raw is not None:
        try:
            return loads_strict(raw)
        except JsonParseError as exc:
            raise AppError("NF-RTY-001", message="--candidate 不是合法严格 JSON（禁浮点/重复键/BOM）：" + str(exc)[:240], path="$.candidate") from exc
    return _read_json_file(path, "--candidate-file")


def cmd_submit(args) -> Outcome:
    candidate = _candidate_arg(args)
    res = ar.submit(_root(args), args.run, candidate, at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=res, human=res["human"])


def cmd_run(args) -> Outcome:
    candidates: list[Any] = []
    for f in getattr(args, "candidates", None) or []:
        candidates.append(_read_json_file(f, "--candidates"))
    for f in getattr(args, "candidates_file", None) or []:
        seq = _read_json_file(f, "--candidates-file")
        if not isinstance(seq, list):
            raise AppError("NF-RTY-001", message="--candidates-file 内容必须是候选 JSON 数组（每项一个候选）", path="$.candidates")
        candidates.extend(seq)
    if not candidates:
        raise AppError("NF-RTY-001", message="run 必须给候选序列：--candidates FILE [FILE ...] 或 --candidates-file SEQ", path="$.candidates")
    res = ar.run(_root(args), args.run, candidates, at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=res, human=res["human"])


def cmd_show(args) -> Outcome:
    res = ar.show(_root(args), args.run)
    if res.get("state") == "invalid":
        issues = res.get("issues") or []
        first = issues[0] if issues else {"code": "invalid", "path": "$", "reason": "完整性失败"}
        raise AppError("NF-RTY-003", message="重试运行完整性校验失败（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason")), result=res)
    return Outcome(result=res, human=res["human"])


def cmd_list(args) -> Outcome:
    res = ar.list_runs(_root(args))
    return Outcome(result=res, human=ar.render_list(res))


def cmd_verify(args) -> Outcome:
    res = ar.verify(_root(args), args.run, expect_digest=getattr(args, "expect_digest", None))
    return _finish_verify(res)

