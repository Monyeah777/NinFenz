"""V6-65 `nf capability-index show/search/verify`（只读；生成走 scripts/nf_capability_index.py --write）。"""
from __future__ import annotations

from pathlib import Path

from .. import capability_index as ci
from ..errors import AppError
from .common import Outcome


def _repo(args) -> Path:
    explicit = getattr(args, "repo", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    cwd = Path.cwd().resolve()
    if (cwd / ci.REGISTRY_REL).is_file():
        return cwd
    return ci.DEFAULT_REPO


def _fail(exc: ci.CapIndexError) -> AppError:
    code = "NF-CIDX-003" if exc.code.startswith(("CI-OP", "CI-QUERY", "CI-LIMIT")) else "NF-CIDX-002"
    return AppError(code, message="[%s] %s" % (exc.code, exc.message), fix=exc.fix or "见 error.message", path=exc.path)


def cmd_show(args) -> Outcome:
    try:
        body = ci.show(_repo(args), op=getattr(args, "op", None), domain=getattr(args, "domain", None),
                       full=not getattr(args, "summary", False))
    except ci.CapIndexError as exc:
        raise _fail(exc) from exc
    return Outcome(result=body, human=ci.human_show(body))


def cmd_search(args) -> Outcome:
    try:
        body = ci.search(_repo(args), args.query, int(getattr(args, "limit", 20)))
    except ci.CapIndexError as exc:
        raise _fail(exc) from exc
    return Outcome(result=body, human=ci.human_search(body))


def cmd_verify(args) -> Outcome:
    report = ci.verify(_repo(args))
    if not report.get("ok"):
        issues = report.get("issues") or []
        first = issues[0] if issues else {}
        bad_input = any(str(i.get("code", "")).startswith(("CI-REG-", "CI-REPO-")) or i.get("code") in ("CI-INDEX-MISSING", "CI-INDEX-INVALID") for i in issues)
        code = "NF-CIDX-002" if bad_input else "NF-CIDX-001"
        raise AppError(code,
                       message="能力索引校验失败（%d 项）：[%s] %s" % (
                           len(issues), first.get("code", "CI-STALE"), first.get("message", "索引与当前 registry 不一致")),
                       fix=("按 error.message/path 修复输入（registry/index）后重跑 --write" if bad_input else
                            "运行 python scripts/nf_capability_index.py --write 重生成后重跑 verify；勿手改生成物"),
                       path=first.get("path"), result=report)
    return Outcome(result=report, human=ci.human_issues(report))
