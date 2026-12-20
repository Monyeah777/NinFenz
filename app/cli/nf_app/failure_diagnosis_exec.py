"""V7-21 failure-diagnosis execute/retry：在诊断仍有效的前提下，把用户显式给出的 --slot/--params 交给 V7-14 debug_session.edit_session 真实执行重走，或调用 step_session 真实重试；旧诊断随之 stale，失败零写/写序由 debug_session 状态机保证。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import debug_session as dbg
from . import failure_diagnosis as fd
from .errors import AppError

EXEC_SCHEMA = "nf-failure-diagnosis-execute-result/1"
RETRY_SCHEMA = "nf-failure-diagnosis-retry-result/1"


def _gate(confirm: bool, action: str) -> None:
    if not confirm:
        raise AppError("NF-FD-001", message=f"failure-diagnose {action} 会改写调试会话并真实执行步骤，必须显式 --confirm（缺省零写）",
                       fix=f"确认 diagnosis 仍有效且修正值正确后加 --confirm；失败零写", path="$.confirm")


def execute_fix(root: Any, fd_id: Any, *, params: Any = None, slots: Any = None, confirm: bool = False) -> dict:
    _gate(confirm, "execute")
    if params is None and not slots:
        raise AppError("NF-FD-001", message="execute 至少需要 --slot NAME=JSON 或 --params JSON（由你提供真实修正值，诊断不编造值）",
                       fix="按 suggestions 的占位命令填入真实值后重试；失败零写", path="$")
    rootp = Path(root)
    rec, _ver = fd._check_diagnosis(rootp, fd_id)
    cls = rec["failure"]["class"]
    missing = set(rec["failure"]["missing"])
    available = {s["kind"] for s in rec["suggestions"] if s["available"] and s["kind"] in ("provide_slot", "fix_schema", "fix_input", "reduce_scope")}
    if not available:
        raise AppError("NF-FD-001", message="该诊断没有可执行的修复建议（failure.class=" + cls + "，suggestions 均不可用或仅 inspect/retry）",
                       fix="先人工查看 copy_text/原始会话；若 retry.available=true 可用 failure-diagnose retry；失败零写", path="$")
    if cls == "missing_input":
        if params is not None:
            raise AppError("NF-FD-001", message="missing_input 诊断只能用 --slot 绑定缺失槽位，不接受 --params",
                           fix="用 --slot SLT-xx=<JSON 值> 提供诊断列出的缺失槽位", path="$")
        extra = sorted(set(slots or {}) - missing)
        if extra:
            raise AppError("NF-FD-001", message="--slot 只能提供该诊断列出的缺失槽位：" + ",".join(sorted(missing)) + "；多余：" + ",".join(extra),
                           fix="只给 failure.missing 中的槽位提供真实值", path="$")
        if not slots:
            raise AppError("NF-FD-001", message="missing_input 诊断需要 --slot 提供至少一个缺失槽位的真实值；失败零写",
                           fix="例：--slot " + (sorted(missing)[0] if missing else "SLT-xx") + "=<JSON 值>", path="$")
    return dbg.edit_session(rootp, rec["source"]["id"], at=rec["failed_step"]["id"], params=params,
                            slots=slots or {}, confirm=True)


def retry_step(root: Any, fd_id: Any, *, confirm: bool = False) -> dict:
    _gate(confirm, "retry")
    rootp = Path(root)
    rec, _ver = fd._check_diagnosis(rootp, fd_id)
    if not rec["retry"]["available"]:
        raise AppError("NF-FD-002", message="该诊断当前不可重试：" + rec["retry"]["reason"],
                       fix="确定性失败（missing_input/invalid_schema/invalid_input）先按 suggestions 用 execute 修正；aborted/非失败 cursor 不可重试", path="$")
    return dbg.step_session(rootp, rec["source"]["id"], confirm=True)
