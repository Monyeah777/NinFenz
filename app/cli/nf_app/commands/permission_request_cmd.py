"""V7-62 权限升级请求 CLI：nf permission request|show|list|approve|deny|revoke|execute|audit|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import permission_request as pr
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


def _out(res: dict) -> Outcome:
    return Outcome(result=res, human=res.get("human", ""))


def _parse_value(text):
    if text is None:
        raise AppError("NF-PRM-001", message="execute 必须 --value <严格 JSON>（受保护写入的 payload）", fix=pr._FIX["NF-PRM-001"])
    try:
        return loads_strict(text)
    except JsonParseError as exc:
        raise AppError("NF-PRM-001", message="--value 不是严格 JSON（禁 BOM/重复键/浮点）：%s" % exc, fix=pr._FIX["NF-PRM-001"]) from exc


def cmd_request(args) -> Outcome:
    res = pr.request(
        _root(args), agent=getattr(args, "agent", None), op=getattr(args, "op", "write"),
        action_class=getattr(args, "action_class", None), targets=getattr(args, "targets", None),
        reason=getattr(args, "reason", None), scope=getattr(args, "scope", None),
        payload_digest=getattr(args, "payload_digest", None), at=getattr(args, "at", None),
    )
    return _out(res)


def cmd_show(args) -> Outcome:
    res = pr.show(_root(args), args.request, at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None))
    return _out(res)


def cmd_list(args) -> Outcome:
    res = pr.list_requests(_root(args), at=getattr(args, "at", None))
    return _out(res)


def cmd_approve(args) -> Outcome:
    res = pr.approve(
        _root(args), args.request, confirm=bool(getattr(args, "confirm", False)),
        by=getattr(args, "by", None), reason=getattr(args, "reason", None),
        scope=getattr(args, "scope", None), allowed_class=getattr(args, "allowed_class", None),
        allowed_targets=getattr(args, "allow_targets", None), expires_at=getattr(args, "expires_at", None),
        at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res)


def cmd_deny(args) -> Outcome:
    res = pr.deny(
        _root(args), args.request, confirm=bool(getattr(args, "confirm", False)),
        by=getattr(args, "by", None), reason=getattr(args, "reason", None),
        at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res)


def cmd_revoke(args) -> Outcome:
    res = pr.revoke(
        _root(args), args.request, by=getattr(args, "by", None), reason=getattr(args, "reason", None),
        at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res)


def cmd_execute(args) -> Outcome:
    res = pr.execute(
        _root(args), args.request, target=args.target, value=_parse_value(getattr(args, "value", None)),
        by=getattr(args, "by", None), action_class=getattr(args, "action_class", None),
        at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None),
    )
    return _out(res)


def cmd_audit(args) -> Outcome:
    res = pr.audit_log(_root(args), request_id=getattr(args, "request_id", None))
    return _out(res)


def cmd_verify(args) -> Outcome:
    res = pr.verify(_root(args), getattr(args, "target", None), expect_digest=getattr(args, "expect_digest", None))
    state = res.get("state")
    first = (res.get("issues") or [{}])[0]
    if state == "invalid":
        raise AppError("NF-PRM-003", message="permission 校验未通过（invalid）：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), fix=pr._FIX["NF-PRM-003"], result=res)
    if state == "stale":
        raise AppError("NF-PRM-004", message="permission 已 stale：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), fix=pr._FIX["NF-PRM-004"], result=res)
    human = "permission verify target=%s state=%s issues=%d requests=%d grants=%d resources=%d audit_entries=%d" % (
        res.get("target") or "all", state, len(res.get("issues") or []), res["checks"]["requests"], res["checks"]["grants"],
        res["checks"]["resources"], res["checks"]["audit_entries"])
    return Outcome(result=res, human=human)
