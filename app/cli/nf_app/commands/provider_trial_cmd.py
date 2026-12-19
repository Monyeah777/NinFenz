"""V7-59 多 provider 对照试跑 CLI：nf provider-trial record|show|list|compare|choose|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import provider_trial as pt
from ..canonical import CanonicalError, JsonParseError, loads_strict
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


def _out(res: dict) -> Outcome:
    return Outcome(result=res, human=res.get("human", ""))


def _read_draft(path_text) -> object:
    p = Path(str(path_text)).expanduser()
    if p.is_symlink() or not p.is_file():
        raise AppError("NF-PTV-002", message="record 草稿文件不存在或不是普通文件：%s（零写）" % str(p), fix=pt._FIX["NF-PTV-002"], path=str(path_text))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise AppError("NF-PTV-002", message="record 草稿不可读：%s（零写）" % str(exc)[:160], fix=pt._FIX["NF-PTV-002"], path=str(path_text)) from exc
    try:
        return loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        raise AppError("NF-PTV-002", message="record 草稿不是合法严格 JSON（禁浮点/重复键/BOM）：%s（零写）" % str(exc)[:200], fix=pt._FIX["NF-PTV-002"], path=str(path_text)) from exc


def cmd_record(args) -> Outcome:
    return _out(pt.record(_root(args), _read_draft(args.draft)))


def cmd_show(args) -> Outcome:
    res = pt.show(_root(args), args.record)
    if res.get("state") == "invalid":
        issues = res.get("issues") or []
        first = issues[0] if issues else {"code": "invalid", "path": "$", "reason": "完整性失败"}
        raise AppError("NF-PTV-003", message="provider-trial 记录完整性校验失败（invalid）：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), fix=pt._FIX["NF-PTV-003"], result=res)
    return _out(res)


def cmd_list(args) -> Outcome:
    res = pt.list_records(_root(args))
    return Outcome(result=res, human=pt.render_list(res))


def cmd_compare(args) -> Outcome:
    res = pt.compare(_root(args), args.record, expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=res, human=pt.render_compare(res))


def cmd_choose(args) -> Outcome:
    res = pt.choose(
        _root(args), args.record, args.trial, set_id=getattr(args, "set_id", None),
        confirm=bool(getattr(args, "confirm", False)), reason=getattr(args, "reason", None), by=getattr(args, "by", None),
        at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None),
        expect_set_digest=getattr(args, "expect_set_digest", None),
    )
    return _out(res)


def cmd_verify(args) -> Outcome:
    res = pt.verify(_root(args), args.record, expect_digest=getattr(args, "expect_digest", None))
    state = res.get("state")
    issues = res.get("issues") or []
    first = issues[0] if issues else {"code": "invalid", "path": "$", "reason": "完整性失败"}
    if state == "invalid":
        raise AppError("NF-PTV-003", message="provider-trial 校验未通过（invalid）：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), fix=pt._FIX["NF-PTV-003"], result=res)
    if state == "stale":
        raise AppError("NF-PTV-004", message="provider-trial 已 stale：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), fix=pt._FIX["NF-PTV-004"], result=res)
    s = res.get("summary") or {}
    tot = s.get("total") or {}
    return Outcome(result=res, human="verify valid：%s trial_digest=%s state=valid trials=%s (done=%s failed=%s) tokens total=%s priced=%s unpriced=%s history=%s" % (
        res.get("id"), res.get("trial_digest"), s.get("trial_count"), s.get("done_count"), s.get("failed_count"),
        tot.get("total_tokens"), tot.get("priced_trials"), tot.get("unpriced_trials"), sum(1 for x in (res.get("candidate_links") or []))))
