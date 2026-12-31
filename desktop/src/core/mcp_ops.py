"""MCP ops 工具面（opt-in）：把「状态 / 门禁 / 装配」做成 agent 可直接调的工具。

为什么要有这一面（2026-11-29 作者口径，落成代码）：功能节点到位之后，agent 的工作面
应当收敛到 MCP——工具面即运行态。只读检索面解决「读什么」（12 工具，见
`protocol/mcp_package.json`），本面解决「做什么」：查状态、跑门禁、出装配计划、落完整版。
否则每次会话都要先读一遍文档重建范式，读到一半就开始复读，正是「开发突然乱起来」的点。

与发布面的关系（红线不变）：
- 本面**不并入** `TOOL_DEFS`：默认 `nf serve` 仍是 12 只读工具，`protocol/mcp_package.json`
  的 tools_hash 与 red_lines 不受影响；只有显式 `nf serve --ops` 才挂载本面。
- 写工具（`nf_assemble_build`）声明 `side_effect=fs_write`：ingress 必须
  `require_consent_for_effects`，且调用方 `params._meta.consent=true` 才放行。
- 落点只收**仓库相对路径**（`trust_boundary` 词法面已拒绝对路径/盘符），并由
  `assemble_build.check_dest` 拦受护真源面；MCP 面**不提供** `--allow-protected-dest`
  这类旁路参数（闸门在面外，面内不给开关）。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Sequence

from core import py_ops
from core._mcp._tool_defs import TOOL_DEFS
from core.mcp_ops_common import (  # noqa: F401 - 拆出公共子层，保持既有调用面
    FREE_TEXT_FIELDS,
    LARGE_TEXT_FIELDS,
    MAX_FREE_TEXT,
    MAX_OP_PAYLOAD,
    MAX_SAMPLE_CHARS,
    READONLY_PATH_FIELDS,
    STRUCTURED_FIELDS,
    STRUCTURED_LIST_FIELDS,
    _call_arguments,
    _capability_entry,
    _capability_side_effects,
    _check_ops_arguments,
    _check_registered_args,
    _cli_version,
    _core_binary,
    _git_state,
    _load_capability_grant,
    _manifest_ops,
    _raise_cap_check_error,
    _read_json,
    _repo_root,
    _run_core,
    _tool_assemble_build,
    _tool_assemble_plan,
    _tool_payload,
    _tool_verify,
    _validate_capability_args,
)
from core.mcp_ops_defs import OPS_TOOL_DEFS
from core.mcp_ops_extras import (
    _tool_address_resolve,
    _tool_order_from_proposal,
    _tool_param_table,
    _tool_recipe_card,
    _tool_repro_verify,
)
from core.mcp_runtime import McpRuntime

OPS_SURFACE = "nf-mcp-ops/1"
#: 工具名 → 副作用等级（ingress 同意闸按此判；none 免同意）。
SIDE_EFFECTS = {"nf_assemble_build": "fs_write", "nf_order_from_proposal": "fs_write"}


# ---- 工具实现 ----------------------------------------------------------------


@lru_cache(maxsize=8)
def _capability_tools_cached(root_s: str, mtime_ns: int, registry_mtime_ns: int) -> tuple[dict, ...]:
    root = Path(root_s)
    tools_doc = _read_json(root / "app" / "mcp-capability-tools.json")
    registry = _read_json(root / "app" / "capability-registry.json")
    if tools_doc.get("schema") != "nf-mcp-capability-tools/1":
        return ()
    digest = registry.get("registry_digest")
    if not digest or tools_doc.get("registry_digest") != digest:
        return ()
    out = []
    for tool in tools_doc.get("tools") or []:
        if not isinstance(tool, dict) or not tool.get("name"):
            continue
        if tool.get("registry_digest") != digest:
            continue
        out.append(tool)
    return tuple(out)


def _capability_tools(root: Path | None = None) -> List[Dict[str, Any]]:
    """registry 导出的 MCP 工具（与 app/capability-registry.json 同 digest）。"""
    root = root or _repo_root()
    path = root / "app" / "mcp-capability-tools.json"
    registry_path = root / "app" / "capability-registry.json"
    try:
        stamp = path.stat().st_mtime_ns
        reg_stamp = registry_path.stat().st_mtime_ns
    except OSError:  # 静默理由：不可读/解析失败 → 返回空值（调用方按缺失如实呈现）
        return []
    return list(_capability_tools_cached(str(root), stamp, reg_stamp))


def _require_capability_authorization(entry: Dict[str, Any]) -> None:
    """写工具执行前走核心 `cap-check`（会话 grant 由 NF_CAPABILITY_GRANT 指定）。

    与 CLI `dev run` 共用核心授权判定，不在 MCP 里另写一套布尔判断。
    """
    name = str(entry.get("name") or "")
    cap = entry.get("capability")
    if not isinstance(cap, str) or not cap:
        raise ValueError("NF-AUTH-001 写能力 %s 缺 capability 桶（修复指引：登记 nf-capability-registry）" % name)
    grant = _load_capability_grant(cap)
    binary = _core_binary(_repo_root())
    if binary is None:
        raise ValueError("找不到核心二进制 nf-app-core（修复指引：cd app/core && cargo build "
                         "--release，或设 NF_APP_CORE）")
    _raise_cap_check_error(_run_core(binary, "cap-check", {"grant": grant, "capability": cap}))


def _tool_py_op(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """Python 面 op（combo-workbench-* / domain-pack-*）：与 CLI dev run 共用 core.py_ops。"""
    try:
        return py_ops.run(name, args)
    except py_ops.PyOpError as exc:
        raise ValueError("%s %s（%s）" % (exc.code, exc.message, exc.fix or "按错误码修复")) from exc


def _tool_capability_op(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """执行 registry 发布的 MCP 工具（tool name = op name；写闸在调用方已判）。"""
    root = _repo_root()
    if _manifest_ops(root).get(name) not in ("none", "fs_write"):
        raise ValueError("工具 %s 不在 registry/nf-tools 生成面（修复指引：先登记能力）" % name)
    if py_ops.is_python_op(name):
        return _tool_py_op(name, args)
    binary = _core_binary(root)
    if binary is None:
        raise ValueError("找不到核心二进制 nf-app-core（修复指引：cd app/core && cargo build "
                         "--release，或设 NF_APP_CORE）")
    env = _run_core(binary, name, args)
    if not env.get("ok"):
        err = env.get("error") or {}
        raise ValueError("core op %s 失败：%s %s（%s）" % (
            name, err.get("code") or "core-error", err.get("message") or "",
            err.get("fix") or "按核心错误码修复"))
    result = env.get("result")
    if not isinstance(result, dict):
        return {"value": result}
    return result


def _tool_op(args: Dict[str, Any]) -> Dict[str, Any]:
    root = _repo_root()
    name = str(args.get("op") or "").strip()
    payload = args.get("payload")
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise ValueError("payload 须为对象（修复指引：传 core op 的请求体，如 {\"value\": {...}}）")
    size = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    if size > MAX_OP_PAYLOAD:
        raise ValueError("payload 超过 %d 字节（当前 %d）（修复指引：缩载荷或走文件路径类 op）"
                         % (MAX_OP_PAYLOAD, size))
    ops = _manifest_ops(root)
    if name not in ops:
        raise ValueError("op 不在工具清单：%s（修复指引：真源 app/nf-tools.json；共 %d 个 op）"
                         % (name, len(ops)))
    effect = ops[name]
    if effect != "none":
        raise ValueError("nf_op 只放行 side_effect=none 的只读 op：%s 是 %s"
                         "（修复指引：写 op 用专门工具并带 consent；清单见 app/nf-tools.json）"
                         % (name, effect))
    # 兼容面与 registry 生成工具共用同一 input_schema（同一能力同参数判定）。
    _validate_capability_args(name, payload)
    if py_ops.is_python_op(name):
        return {"ok": True, "exit": 0, "result": _tool_py_op(name, payload), "error": None}
    binary = _core_binary(root)
    if binary is None:
        raise ValueError("找不到核心二进制 nf-app-core（修复指引：cd app/core && cargo build "
                         "--release，或设 NF_APP_CORE）")
    return _run_core(binary, name, payload)


def _tool_status(args: Dict[str, Any]) -> Dict[str, Any]:
    root = _repo_root()
    conf = _read_json(root / "protocol" / "conformance_report.json")
    return {
        "version": _cli_version(root),
        "root": str(root),
        "git": _git_state(root),
        "conformance": {"schema": conf.get("schema"), "verdict": conf.get("verdict"),
                        "passed": conf.get("passed"), "total": conf.get("total")},
        "mcp": {"published_tools": len(TOOL_DEFS), "ops_tools": len(OPS_TOOL_DEFS),
                "capability_tools": len(_capability_tools(root)),
                "ops_surface": OPS_SURFACE,
                "registry_digest": _read_json(root / "app" / "capability-registry.json").get("registry_digest")},
    }


_ORDER_ACTIONS = ("list", "show", "dry_run", "explain", "can_build", "from_goal")


def _order_ns(**kw: Any) -> Any:
    """order_cmd 的只读命名空间：root 固定 None（数据根走 NFSTUDIO_HOME/平台默认）。"""
    from types import SimpleNamespace

    return SimpleNamespace(root=None, **kw)


def _order_action_list(args: Dict[str, Any], order_cmd: Any) -> Dict[str, Any]:
    return dict(order_cmd.cmd_list(_order_ns(state=args.get("state"))).result)


def _order_action_from_goal(args: Dict[str, Any], order_cmd: Any) -> Dict[str, Any]:
    sample = args.get("sample")
    if sample is not None and not isinstance(sample, str):
        raise ValueError("nf_order from_goal 的 sample 须为 markdown 文本")
    spec = args.get("spec")
    if spec is not None and not isinstance(spec, dict):
        raise ValueError("nf_order from_goal 的 spec 须为 nf-md-spec/1 对象")
    candidates = args.get("candidates")
    if candidates is not None and not isinstance(candidates, list):
        raise ValueError("nf_order from_goal 的 candidates 须为数组")
    return dict(order_cmd.from_goal_for_payload(
        sample=sample, spec=spec,
        sample_name=str(args.get("sample_name") or "sample.md"),
        form=args.get("form"), format=args.get("format"), profile=args.get("profile"),
        candidates=candidates, title=args.get("title")))


def _order_action_dry_run(args: Dict[str, Any], oid: str, order_cmd: Any) -> Dict[str, Any]:
    plan = args.get("plan")
    if not isinstance(plan, dict):
        raise ValueError("nf_order dry_run 需要 plan 对象（nf-assembly-plan/2）")
    return dict(order_cmd.dry_run_for_payload(_order_ns(order_id=oid), plan))


def _order_can_build_args(args: Dict[str, Any]) -> tuple:
    """can_build 可选参数校验 → (inventory, max_nodes, stale_flag, length_payload)。"""
    inventory = args.get("inventory")
    if inventory is not None and not isinstance(inventory, dict):
        raise ValueError("nf_order can_build 的 inventory 须为 nf-can-build-inventory/1 对象")
    max_nodes = args.get("max_nodes")
    if max_nodes is not None and (not isinstance(max_nodes, int) or isinstance(max_nodes, bool)):
        raise ValueError("nf_order can_build 的 max_nodes 须为整数")
    stale_flag = args.get("stale")
    if stale_flag is not None and not isinstance(stale_flag, bool):
        raise ValueError("nf_order can_build 的 stale 须为布尔（V6-24：true = 从数据根计算 nf-data-stale/1 并计入预检）")
    length_payload = args.get("length")
    if length_payload is not None and not isinstance(length_payload, dict):
        raise ValueError("nf_order can_build 的 length 须为对象（V6-25：nf-length-check/1 或 nf-length-verify/1；violations/unknown/stale → blockers）")
    return inventory, max_nodes, stale_flag, length_payload


def _order_action_can_build(args: Dict[str, Any], oid: str, order_cmd: Any) -> Dict[str, Any]:
    plan = args.get("plan")
    if not isinstance(plan, dict):
        raise ValueError("nf_order can_build 需要 plan 对象（nf-assembly-plan/2）")
    inventory, max_nodes, stale_flag, length_payload = _order_can_build_args(args)
    ns = _order_ns(order_id=oid)
    if length_payload is not None:
        ns._length_payload = length_payload
    return dict(order_cmd.can_build_for_payload(ns, plan, inventory, max_nodes, stale_flag))


def _order_action_explain(args: Dict[str, Any], oid: str, order_cmd: Any) -> Dict[str, Any]:
    ns = _order_ns(order_id=oid, run=(args.get("run_id") or "latest"),
                   fragment=args.get("fragment_id"), list=bool(args.get("list")),
                   state=bool(args.get("state")))
    if args.get("explain_check"):
        return dict(order_cmd.cmd_explain_check(ns).result)
    return dict(order_cmd.cmd_explain(ns).result)


def _order_action_show(args: Dict[str, Any], oid: str, order_cmd: Any) -> Dict[str, Any]:
    ns = _order_ns(order_id=oid, revision=args.get("revision"))
    return dict(order_cmd.cmd_show(ns).result)


def _order_dispatch(action: str, args: Dict[str, Any], order_cmd: Any) -> Dict[str, Any]:
    if action == "list":
        return _order_action_list(args, order_cmd)
    if action == "from_goal":
        return _order_action_from_goal(args, order_cmd)
    oid = str(args.get("order_id") or "")
    if not oid:
        raise ValueError("nf_order %s 需要 order_id" % action)
    if action == "dry_run":
        return _order_action_dry_run(args, oid, order_cmd)
    if action == "can_build":
        return _order_action_can_build(args, oid, order_cmd)
    if action == "explain":
        return _order_action_explain(args, oid, order_cmd)
    return _order_action_show(args, oid, order_cmd)


def _tool_order(args: Dict[str, Any]) -> Dict[str, Any]:
    """V6-01 生产单只读 MCP 面：list/show（与 CLI 共用 order_cmd；同一 order-check 内核）。

    数据根沿用 NFSTUDIO_HOME / 平台默认（不接受绝对 root 参数）。写操作不经 MCP，
    避免绕过 order_cmd 的锁/if-match 与同意闸；只读面的 canonical_digest 可和 CLI 对照。
    """
    import sys as _sys

    action = str(args.get("action") or "")
    if action not in _ORDER_ACTIONS:
        raise ValueError("nf_order action 只支持 list/show/dry_run/explain/can_build/from_goal"
                         "（修复指引：action 传 list/show/dry_run/explain/can_build/from_goal 之一）")
    root = _repo_root()
    cli_dir = str(root / "app" / "cli")
    if cli_dir not in _sys.path:
        _sys.path.insert(0, cli_dir)
    try:
        from nf_app.commands import order_cmd
        from nf_app.errors import AppError
    except Exception as exc:  # noqa: BLE001 - 控制面不可用要转成 MCP 参数错误，不伪造成功
        raise ValueError("nf_app.order 不可用：%s" % exc) from exc
    try:
        return _order_dispatch(action, args, order_cmd)
    except AppError as exc:
        raise ValueError(
            ("%s: %s（%s）" % (exc.code, exc.message, exc.fix or ""))
            + _RAISE_GUIDE
        ) from exc


OPS_TOOL_HANDLERS = {
    "nf_op": _tool_op,
    "nf_recipe_card": _tool_recipe_card,
    "nf_param_table": _tool_param_table,
    "nf_repro_verify": _tool_repro_verify,
    "nf_order": _tool_order,
    "nf_order_from_proposal": _tool_order_from_proposal,
    "nf_address_resolve": _tool_address_resolve,
    "nf_status": _tool_status,
    "nf_verify": _tool_verify,
    "nf_assemble_plan": _tool_assemble_plan,
    "nf_assemble_build": _tool_assemble_build,
}


def _require_consent_text(name: str, params: dict) -> None:
    meta = params.get("_meta") if isinstance(params, dict) else None
    meta = meta if isinstance(meta, dict) else {}
    if meta.get("consent") is not True:
        raise ValueError(
            "写能力 %s 需 params._meta.consent = true（修复指引：显式同意后重试）" % name)


def _precall_generated(name: str, params: dict, args: Dict[str, Any]) -> None:
    entry = _capability_entry(name)
    if entry is None:
        raise ValueError("未知能力：%s（修复指引：按 capability-registry 的 entries）" % name)
    if not (entry.get("annotations") or {}).get("readOnlyHint"):
        _require_consent_text(name, params)
        _require_capability_authorization(entry)
    _validate_capability_args(name, args)


class OpsRuntime(McpRuntime):

    """`nf serve --ops` 运行时：只读发布面 + ops 工具面（默认面一位不改）。"""

    def _dispatch(self, method: str, params: dict) -> Any:
        if method == "tools/list":
            return self._cacheable({"tools": list(TOOL_DEFS) + list(OPS_TOOL_DEFS)
                                            + _capability_tools()})
        if method == "tools/call":
            name = params.get("name") if isinstance(params, dict) else None
            if isinstance(name, str) and (
                    name in OPS_TOOL_HANDLERS
                    or any(t.get("name") == name for t in _capability_tools())):
                return self._call_ops_tool(params)
            return super()._dispatch(method, params)
        return super()._dispatch(method, params)

    def _call_ops_tool(self, params: dict) -> dict:
        name = params["name"]
        args = _call_arguments(params)
        if self._ingress is not None:
            self._ingress.check_call(name, args, params)
        if name in OPS_TOOL_HANDLERS:
            _check_registered_args(name, args, self._schema_check)
            result = OPS_TOOL_HANDLERS[name](args)
        else:
            _precall_generated(name, params, args)
            result = _tool_capability_op(name, args)
        if self._ingress is not None:
            self._ingress.record_call(name, args, result)
        return _tool_payload(result)


def ops_tool_names() -> Sequence[str]:
    """对外面：本面发布的工具名（用于启动自检与测试）。"""
    return tuple(OPS_TOOL_HANDLERS)


# ops 面的写工具现在也由 registry 生成；ingress 启动前把它们的副作用并入表，
# 否则 require_consent_for_effects 会因查不到副作用而误放行（fail-open）。
SIDE_EFFECTS.update(_capability_side_effects())

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
