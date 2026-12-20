"""V7 只读纯 Python op 的注册 + 执行（Phase1 垂直切片）。

每个 op 都对应 V7 CLI 中已确认只读的子命令，直接调用 app/cli/nf_app 的既有引擎
（不复制业务规则、不 echo、不写盘）；`PY_OPS` 的副作用全部 none。由 core.py_ops
统一并入 Python 面路由：nf dev run / MCP generated tool / nf_op 走同一实现。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict

_REPO = Path(__file__).resolve().parents[3]

#: op 名 → side_effect（只读切片，一律 none；写能力后续分批另立闸）。
PY_OPS: Dict[str, str] = {
    "production-template-list": "none",
    "production-series-list": "none",
    "order-batch-list": "none",
    "order-branch-list": "none",
    "delivery-receipt-list": "none",
    "delivery-spec-list": "none",
    "plugin-debug-capabilities": "none",
    "plugin-debug-sessions": "none",
}


def _ensure_nf_app() -> None:
    cli = str(_REPO / "app" / "cli")
    if cli not in sys.path:
        sys.path.insert(0, cli)


def _root(req: Dict[str, Any]) -> Path:
    return Path(str(req.get("root"))).expanduser()


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    """执行一个 V7 只读 op；业务错误保留 nf_app 的 code/message/fix，由 core.py_ops 转 PyOpError。"""
    if name not in PY_OPS:
        raise ValueError("未知 V7 只读 op：%r" % (name,))
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise ValueError("op 请求体必须是 JSON object")
    _ensure_nf_app()
    if name == "production-template-list":
        try:
            from nf_app import production_template as pt
        except ImportError as exc:
            raise ValueError("缺少 nf_app.production_template（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return pt.list_templates(_root(req), status=req.get("status"), name=req.get("name"))
    if name == "production-series-list":
        try:
            from nf_app import production_series as ps
        except ImportError as exc:
            raise ValueError("缺少 nf_app.production_series（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return ps.list_series(_root(req), name=req.get("name"))
    if name == "order-batch-list":
        try:
            from nf_app import order_batch as ob
        except ImportError as exc:
            raise ValueError("缺少 nf_app.order_batch（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return ob.list_batches(_root(req))
    if name == "order-branch-list":
        try:
            from nf_app import order_branch as ob
        except ImportError as exc:
            raise ValueError("缺少 nf_app.order_branch（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return ob.list_branches(_root(req), main=req.get("main"), state=req.get("state"))
    if name == "delivery-receipt-list":
        try:
            from nf_app import delivery_receipt as dr
        except ImportError as exc:
            raise ValueError("缺少 nf_app.delivery_receipt（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return dr.list_receipts(_root(req), order_id=req.get("order"))
    if name == "delivery-spec-list":
        try:
            from nf_app import delivery_spec as ds
        except ImportError as exc:
            raise ValueError("缺少 nf_app.delivery_spec（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return ds.list_specs(_root(req))
    if name == "plugin-debug-capabilities":
        try:
            from nf_app import plugin_debug as pd
        except ImportError as exc:
            raise ValueError("缺少 nf_app.plugin_debug（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return pd.list_capabilities()
    if name == "plugin-debug-sessions":
        try:
            from nf_app import plugin_debug as pd
        except ImportError as exc:
            raise ValueError("缺少 nf_app.plugin_debug（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return pd.sessions_list(_root(req))
    raise ValueError("未知 V7 只读 op：%r" % (name,))


__all__ = ["PY_OPS", "run_op"]
