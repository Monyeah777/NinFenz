"""MCP ops 的只读/写工具处理器（控制面桥接）：`core.mcp_ops` 的内聚子域。

从 `core.mcp_ops` 拆出：order-from-proposal / address-resolve / recipe-card / param-table /
repro-verify 五个处理器只做参数检查 + 调 nf_app/core 既有能力，不直接依赖 mcp_ops 的运行时；
`mcp_ops` 原样重导出它们，处理表与既有调用面不变。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any


def _repo_root() -> Path:
    """仓库根 = 本文件（desktop/src/core/）向上三级。"""
    return Path(__file__).resolve().parents[3]


def _tool_order_from_proposal(args: dict[str, Any]) -> dict[str, Any]:
    """V6-06 写工具：已确认 nf-order-proposal/1 → 本地 order store 的 draft（只建 draft，不 release/run）。"""
    import sys as _sys
    from types import SimpleNamespace

    root = _repo_root()
    cli_dir = str(root / "app" / "cli")
    if cli_dir not in _sys.path:
        _sys.path.insert(0, cli_dir)
    try:
        from nf_app.commands import order_cmd
        from nf_app.errors import AppError
    except Exception as exc:  # noqa: BLE001
        raise ValueError("nf_app.order 不可用：%s" % exc) from exc
    proposal = args.get("proposal")
    if not isinstance(proposal, dict):
        raise ValueError("nf_order_from_proposal 需要 proposal 对象（nf-order-proposal/1）")
    spec = args.get("spec")
    if spec is not None and not isinstance(spec, dict):
        raise ValueError("nf_order_from_proposal 的 spec 须为 nf-md-spec/1 对象")
    try:
        out = order_cmd.create_draft_from_proposal(
            order_cmd._root(SimpleNamespace(root=None)), proposal,
            order_id=args.get("order_id"), title=args.get("title"),
            at=args.get("at"), actor=args.get("actor") or "user",
            sample=args.get("sample"), spec=spec,
        )
    except AppError as exc:
        raise ValueError(
            ("%s: %s（%s）" % (exc.code, exc.message, exc.fix or ""))
            + _RAISE_GUIDE
        ) from exc
    return dict(out)


def _tool_address_resolve(args: dict[str, Any]) -> dict[str, Any]:
    """V6-07 只读地址解析：nf:// 地址 + 数据根 store → nf-address-result/1（六态，同一 resolver）。"""
    import sys as _sys
    from types import SimpleNamespace

    root = _repo_root()
    cli_dir = str(root / "app" / "cli")
    if cli_dir not in _sys.path:
        _sys.path.insert(0, cli_dir)
    try:
        from nf_app.commands import address_cmd
        from nf_app.errors import AppError
    except Exception as exc:  # noqa: BLE001
        raise ValueError("nf_app.address 不可用：%s" % exc) from exc
    address = args.get("address")
    if not isinstance(address, str) or not address:
        raise ValueError("nf_address_resolve 需要 address 字符串（nf://…）")
    try:
        store_root = address_cmd._root(SimpleNamespace(root=None))
        return dict(address_cmd.resolve_for_store(store_root, address))
    except AppError as exc:
        raise ValueError(
            ("%s: %s（%s）" % (exc.code, exc.message, exc.fix or ""))
            + _RAISE_GUIDE
        ) from exc


def _tool_recipe_card(args: dict[str, Any]) -> dict[str, Any]:
    """V6-08 只读做法卡：与 CLI recipe card 同一 core recipe-card 派生（不写 store，不跑）。"""
    import sys as _sys

    root = _repo_root()
    cli_dir = str(root / "app" / "cli")
    if cli_dir not in _sys.path:
        _sys.path.insert(0, cli_dir)
    try:
        from nf_app import core
        from nf_app.errors import AppError
    except ImportError as exc:
        raise RuntimeError("缺少 nf_app（app/cli 控制面）；请确认 app/cli/nf_app 在场并可通过 PYTHONPATH 导入后重试") from exc

    recipe = args.get("recipe")
    if not isinstance(recipe, dict):
        raise ValueError("nf_recipe_card 需要 recipe 对象（nf-recipe/1）")
    req: dict[str, Any] = {"recipe": recipe}
    for _k in ("spec", "graph", "runs", "example", "example_results", "owner"):
        if args.get(_k) is not None:
            req[_k] = args[_k]
    if args.get("now"):
        req["now"] = args["now"]
    if args.get("expected_source_digest"):
        req["expected_source_digest"] = args["expected_source_digest"]
    try:
        return dict(core.call_ok("recipe-card", req))
    except AppError as exc:
        raise ValueError(
            ("%s: %s（%s）" % (exc.code, exc.message, exc.fix or ""))
            + _RAISE_GUIDE
        ) from exc


def _tool_param_table(args: dict[str, Any]) -> dict[str, Any]:
    """V6-09 只读参数表：recipe.parameter_schema → nf-param-table/1（同一 core op）。"""
    import sys as _sys

    root = _repo_root()
    cli_dir = str(root / "app" / "cli")
    if cli_dir not in _sys.path:
        _sys.path.insert(0, cli_dir)
    try:
        from nf_app import core
        from nf_app.errors import AppError
    except ImportError as exc:
        raise RuntimeError("缺少 nf_app（app/cli 控制面）；请确认 app/cli/nf_app 在场并可通过 PYTHONPATH 导入后重试") from exc

    recipe = args.get("recipe")
    if not isinstance(recipe, dict):
        raise ValueError("nf_param_table 需要 recipe 对象（nf-recipe/1，含 parameter_schema）")
    try:
        return dict(core.call_ok("param-table", {"recipe": recipe}))
    except AppError as exc:
        raise ValueError(
            ("%s: %s（%s）" % (exc.code, exc.message, exc.fix or ""))
            + _RAISE_GUIDE
        ) from exc

def _tool_repro_verify(args: dict[str, Any]) -> dict[str, Any]:
    """V6-10 只读复现包校验：与 CLI bundle verify / core repro-verify 同一 nf-repro-verify/1 报告。"""
    import sys as _sys

    root = _repo_root()
    cli_dir = str(root / "app" / "cli")
    if cli_dir not in _sys.path:
        _sys.path.insert(0, cli_dir)
    try:
        from nf_app import core
        from nf_app.errors import AppError, envelope_from_core
    except ImportError as exc:
        raise RuntimeError("缺少 nf_app（app/cli 控制面）；请确认 app/cli/nf_app 在场并可通过 PYTHONPATH 导入后重试") from exc

    dir_ = args.get("dir")
    if not isinstance(dir_, str) or not dir_:
        raise ValueError("nf_repro_verify 需要 dir 字符串（复现包目录）")
    try:
        env = core.call("repro-verify", {"dir": dir_})
    except AppError as exc:
        raise ValueError(
            ("%s: %s（%s）" % (exc.code, exc.message, exc.fix or ""))
            + _RAISE_GUIDE
        ) from exc
    err = envelope_from_core(env)
    if err is not None:
        raise ValueError(("%s: %s（%s）" % (err.code, err.message, err.fix or "")) + _RAISE_GUIDE)
    result = env.get("result")
    if not isinstance(result, dict):
        raise ValueError("repro-verify 未返回对象结果；请核对 core 版本与输入后重试")
    # ok=false 是校验结果（exit 0 的 report），不是协议错误：原样返回给 agent 读 missing/fix。
    return dict(result)

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
