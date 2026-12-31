"""V7 写能力垂直切片（Phase2）：4 个真实写 op 的 Python 路由。

与 v7_readonly_ops 同构：每个 op 直调 app/cli/nf_app 的既有写引擎（不复制业务规则、
不伪造结果）；consent/capability 闸不在本模块，由 CLI dev run 与 MCP OpsRuntime
在执行前用同一 registry/cap-check 判定（本模块不绕过入口直调）。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict

_REPO = Path(__file__).resolve().parents[3]

#: op 名 → side_effect（Phase2 写切片，一律 fs_write）。
PY_OPS: Dict[str, str] = {
    "saved-view-create": "fs_write",
    "saved-view-pin": "fs_write",
    "cost-limit-raise": "fs_write",
    "watch-add": "fs_write",
}


def _ensure_nf_app() -> None:
    cli = str(_REPO / "app" / "cli")
    if cli not in sys.path:
        sys.path.insert(0, cli)


def _root(req: Dict[str, Any]) -> Path:
    return Path(str(req.get("root"))).expanduser()


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    """执行一个 V7 写 op；业务错误保留 nf_app AppError 的 code/message/fix 由 core.py_ops 转 PyOpError。"""
    if name not in PY_OPS:
        raise ValueError(("未知 V7 写 op：%r" % (name,)) + _RAISE_GUIDE)
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise ValueError("op 请求体必须是 JSON object")
    _ensure_nf_app()
    try:
        if name == "saved-view-create":
            from nf_app import saved_view as sv
            return sv.create(
                root=_root(req), name=req.get("name"), query=req.get("query"),
                description=req.get("description"), confirm=req.get("confirm", False),
                by=req.get("by"), at=req.get("at"),
            )
        if name == "saved-view-pin":
            from nf_app import saved_view as sv
            return sv.pin(
                root=_root(req), target=req.get("target"), confirm=req.get("confirm", False),
                expect_sidebar_digest=req.get("expect_sidebar_digest"),
            )
        if name == "cost-limit-raise":
            from nf_app import cost_limit as cl
            return cl.raise_limits(
                root=_root(req), ref=req.get("ref"), order_tokens=req.get("order_tokens"),
                confirm=req.get("confirm", False), by=req.get("by"), reason=req.get("reason"),
                at=req.get("at"),
            )
        if name == "watch-add":
            from nf_app import watch as w
            return w.add_watch(
                root=_root(req), name=req.get("name"), action=req.get("action"),
                watches=req.get("watches"), watch_id=req.get("watch_id"),
                by=req.get("by"), at=req.get("at"), confirm=req.get("confirm", False),
            )
    except ImportError as exc:
        raise ValueError("缺少 nf_app 写引擎（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
    raise ValueError(("未知 V7 写 op：%r" % (name,)) + _RAISE_GUIDE)


__all__ = ["PY_OPS", "run_op"]

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
