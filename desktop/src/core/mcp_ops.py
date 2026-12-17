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
import os
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Sequence

from core import trust_boundary
from core._mcp._tool_defs import TOOL_DEFS
from core._mcp._uris import _sources_of, _texts_of, _trust_note
from core.mcp_runtime import McpRuntime

OPS_SURFACE = "nf-mcp-ops/1"
FREE_TEXT_FIELDS = frozenset({("nf_assemble_plan", "requirement"),
                              ("nf_assemble_build", "requirement")})
MAX_FREE_TEXT = 500
#: 样张 markdown 文本（V6-06）：允许换行，长度上限单独放宽。
LARGE_TEXT_FIELDS = frozenset({("nf_order", "sample")})
#: V6-10 只读复现包校验的目录参数：可为绝对路径（只读 core walker；不写盘、不执行包内命令）。
#: 仅此一个字段豁免相对路径词法，其余参数仍由 trust_boundary 兜底。
READONLY_PATH_FIELDS = frozenset({("nf_repro_verify", "dir")})
MAX_SAMPLE_CHARS = 300000
#: `nf_op` 的 payload 是结构化对象（上游 core op 的请求），单独一档校验。
STRUCTURED_FIELDS = frozenset({("nf_op", "payload"), ("nf_order", "plan"), ("nf_order", "inventory"),
                                ("nf_order", "spec"), ("nf_order", "length"),
                                ("nf_order_from_proposal", "proposal"), ("nf_order_from_proposal", "spec"),
                                ("nf_recipe_card", "recipe"), ("nf_recipe_card", "spec"),
                                ("nf_recipe_card", "graph"), ("nf_recipe_card", "example"),
                                ("nf_recipe_card", "owner"), ("nf_param_table", "recipe")})
STRUCTURED_LIST_FIELDS = frozenset({("nf_recipe_card", "runs"), ("nf_recipe_card", "example_results"),
                                       ("nf_order", "candidates")})
MAX_OP_PAYLOAD = 262144
#: 工具名 → 副作用等级（ingress 同意闸按此判；none 免同意）。
SIDE_EFFECTS = {"nf_assemble_build": "fs_write", "nf_order_from_proposal": "fs_write"}


def _repo_root() -> Path:
    """仓库根 = 本文件（desktop/src/core/）向上三级。"""
    return Path(__file__).resolve().parents[3]


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # 清单/计划件缺件或坏件 ⇒ 按缺失计（调用方报错）
        return {}
    return doc if isinstance(doc, dict) else {}


def _cli_version(root: Path) -> str:
    try:
        head = (root / "scripts" / "nf.py").read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in head.splitlines():
        if line.startswith("NF_CLI_VERSION"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _git_state(root: Path) -> Dict[str, Any]:
    """HEAD + 工作区未提交文件数（读不到就如实报空，不编造绿）。"""
    out: Dict[str, Any] = {"head": "", "dirty_files": None}
    for key, argv in (("head", ["rev-parse", "--short", "HEAD"]),
                      ("dirty", ["status", "--porcelain", "-uno"])):
        try:
            proc = subprocess.run(["git", "-C", str(root)] + argv, capture_output=True,
                                  text=True, timeout=10, check=False)
        except (OSError, subprocess.SubprocessError):  # git 不可用/超时 ⇒ 该路径取不到（按空处理）
            continue
        if proc.returncode != 0:
            continue
        if key == "head":
            out["head"] = (proc.stdout or "").strip()
        else:
            out["dirty_files"] = len([ln for ln in (proc.stdout or "").splitlines() if ln])
    return out


# ---- 工具实现 ----------------------------------------------------------------

def _manifest_ops(root: Path) -> Dict[str, str]:
    """`app/nf-tools.json` 的 op → side_effect（W1 生成物，单一真源）。"""
    doc = _read_json(root / "app" / "nf-tools.json")
    out: Dict[str, str] = {}
    for item in doc.get("ops") or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            out[item["name"]] = str(item.get("side_effect") or "unknown")
    return out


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
    except OSError:
        return []
    return list(_capability_tools_cached(str(root), stamp, reg_stamp))


def _capability_entry(name: str) -> Dict[str, Any] | None:
    reg = _read_json(_repo_root() / "app" / "capability-registry.json")
    for entry in reg.get("entries") or []:
        if isinstance(entry, dict) and entry.get("name") == name:
            return entry
    return None


def _capability_side_effects() -> Dict[str, str]:
    """registry 里生成 MCP 工具的写能力 → ingress 的副作用表（启动时并入 Ops 面）。"""
    reg = _read_json(_repo_root() / "app" / "capability-registry.json")
    out: Dict[str, str] = {}
    for e in reg.get("entries") or []:
        if not isinstance(e, dict) or not e.get("name"):
            continue
        surf = e.get("surfaces") or {}
        mcp = surf.get("mcp")
        if isinstance(mcp, dict) and mcp.get("tool") == e.get("name") and e.get("side_effect") != "none":
            out[str(e["name"])] = str(e.get("side_effect") or "fs_write")
    return out


def _require_capability_authorization(entry: Dict[str, Any]) -> None:
    """写工具执行前走核心 `cap-check`（会话 grant 由 NF_CAPABILITY_GRANT 指定）。

    与 CLI `dev run` 共用核心授权判定，不在 MCP 里另写一套布尔判断。
    """
    name = str(entry.get("name") or "")
    cap = entry.get("capability")
    if not isinstance(cap, str) or not cap:
        raise ValueError("NF-AUTH-001 写能力 %s 缺 capability 桶（修复指引：登记 nf-capability-registry）" % name)
    grant_path = str(os.environ.get("NF_CAPABILITY_GRANT") or "").strip()
    if not grant_path:
        raise ValueError(
            "NF-AUTH-001 未授权能力 %s（修复指引：设置 NF_CAPABILITY_GRANT 指向 "
            "nf-capability-grant/1 JSON；写能力还需 params._meta.consent=true）" % cap)
    try:
        grant = json.loads(Path(grant_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("NF-AUTH-001 授权文件不可读或非 JSON：%s（修复指引：按 "
                         "app/schema/nf-capability-grant.schema.json 写）" % exc) from exc
    binary = _core_binary(_repo_root())
    if binary is None:
        raise ValueError("找不到核心二进制 nf-app-core（修复指引：cd app/core && cargo build "
                         "--release，或设 NF_APP_CORE）")
    env = _run_core(binary, "cap-check", {"grant": grant, "capability": cap})
    if not env.get("ok"):
        err = env.get("error") or {}
        raise ValueError("%s %s（%s）" % (
            err.get("code") or "NF-AUTH-001", err.get("message") or "cap-check 未通过",
            err.get("fix") or "按 capability grant 授权"))


def _validate_capability_args(name: str, args: Dict[str, Any]) -> None:
    """执行前按 registry input_schema 校验（与 CLI dev run 共用同一实现）。"""
    app_cli = str(_repo_root() / "app" / "cli")
    import sys as _sys
    if app_cli not in _sys.path:
        _sys.path.insert(0, app_cli)
    try:
        from nf_app.capability_contract import (  # noqa: PLC0415
            format_issues,
            load_registry,
            validate_request,
        )
    except ImportError as exc:
        raise ValueError("nf_app 控制面不可用：%s（修复指引：确认 app/cli 在场并可用）" % exc)
    issues = validate_request(load_registry(), name, args)
    if issues:
        raise ValueError(format_issues(name, issues, source="input_schema"))


def _combo_op_names() -> set:
    """V6-14 Python 面 op（combo-workbench-*）：与 registry/MCP 同一 input_schema，执行走 Python 核心。"""
    try:
        from core import combo_workbench as cw
        return set(cw.PY_OPS)
    except Exception:  # noqa: BLE001 - 缺件由调用方的清单检查报告
        return set()


def _tool_py_combo_op(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    from core import combo_workbench as cw
    try:
        return cw.run_op(name, args)
    except cw.WorkbenchError as exc:
        raise ValueError("%s %s（%s）" % (exc.code, exc.message, exc.fix or "按错误码修复")) from exc


def _domain_pack_op_names() -> set:
    """V6-17 Python 面 op（domain-pack-*）：与 registry/MCP 同一 input_schema，执行走 Python 核心。"""
    try:
        from core import domain_pack_wizard as dpw
        return set(dpw.PY_OPS)
    except Exception:  # noqa: BLE001 - 缺件由调用方的清单检查报告
        return set()


def _tool_py_domain_pack_op(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    from core import domain_pack_wizard as dpw
    try:
        return dpw.run_op(name, args)
    except dpw.WizardError as exc:
        raise ValueError("%s %s（%s）" % (exc.code, exc.message, exc.fix or "按错误码修复")) from exc


def _tool_capability_op(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """执行 registry 发布的 MCP 工具（tool name = op name；写闸在调用方已判）。"""
    root = _repo_root()
    if _manifest_ops(root).get(name) not in ("none", "fs_write"):
        raise ValueError("工具 %s 不在 registry/nf-tools 生成面（修复指引：先登记能力）" % name)
    if name in _combo_op_names():
        return _tool_py_combo_op(name, args)
    if name in _domain_pack_op_names():
        return _tool_py_domain_pack_op(name, args)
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


def _core_binary(root: Path) -> Path | None:
    """核心二进制：`NF_APP_CORE` 优先，其次 target/{release,debug}。"""
    import os

    declared = os.environ.get("NF_APP_CORE")
    names = ("nf-app-core.exe", "nf-app-core")
    if declared:
        cand = Path(declared)
        if cand.is_file():
            return cand
        return None
    for profile in ("release", "debug"):
        for name in names:
            cand = root / "app" / "core" / "target" / profile / name
            if cand.is_file():
                return cand
    return None


def _run_core(binary: Path, op: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    try:
        proc = subprocess.run([str(binary), op, "--in", "-"], input=raw,
                              capture_output=True, timeout=120, check=False)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("core op %s 超时（120s）（修复指引：缩小 payload 或换只读子集）"
                         % op) from exc
    out = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
    if not out:
        raise ValueError("core op %s 无输出（exit=%d；stderr=%s）（修复指引：确认核心二进制与 "
                         "op 版本匹配）" % (op, proc.returncode,
                                          (proc.stderr or b"")[:200].decode("utf-8", "replace")))
    try:
        env = json.loads(out)
    except ValueError as exc:
        raise ValueError("core op %s 输出不是单行 JSON（修复指引：检查核心实现）" % op) from exc
    if not isinstance(env, dict) or "ok" not in env:
        raise ValueError("core op %s 输出不是 nf-app-core 信封" % op)
    return env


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
    if name in _combo_op_names():
        return {"ok": True, "exit": 0, "result": _tool_py_combo_op(name, payload), "error": None}
    if name in _domain_pack_op_names():
        return {"ok": True, "exit": 0, "result": _tool_py_domain_pack_op(name, payload), "error": None}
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


def _tool_verify(args: Dict[str, Any]) -> Dict[str, Any]:
    from core import gate_engine as ge
    from core import repo_trust

    root = _repo_root()
    trusted, why = repo_trust.trust_status(str(root))
    if not trusted:
        raise ValueError("门禁拒绝执行：仓库不可信（%s）（修复指引：门禁只在本仓安装根内跑；"
                         "外来仓库需显式 --trust-repo）" % why)
    ge.build_registry()
    raw_only = str(args.get("only") or "").strip()
    pending = sorted(int(n) for n in ge.PENDING)
    nums: List[int] = []
    if raw_only:
        try:
            nums = sorted({int(x) for x in raw_only.split(",") if x.strip()})
        except ValueError as exc:
            raise ValueError("only 须为逗号分隔的 check 号（如 \"1,3,23\"）（修复指引：%s）"
                             % exc) from exc
        unknown = sorted(set(nums) - set(ge.REGISTRY))
        if unknown:
            raise ValueError("未知 check 号：%s（修复指引：nf_verify 不带 only 会列出全部已迁入"
                             " check；本仓 check1–check57）" % unknown)
    else:
        nums = sorted(ge.REGISTRY)
    verdicts = ge.run_checks(root, nums, use_cache=bool(args.get("use_cache", False)))
    rows = []
    for n, v in zip(nums, verdicts):
        rows.append({"check": n, "name": v.name, "status": v.status,
                     "seconds": round(float(getattr(v, "seconds", 0.0) or 0.0), 3),
                     "note": v.note})
    fails = [r["check"] for r in rows if r["status"] == "FAIL"]
    warns = [r["check"] for r in rows if r["status"] == "WARN"]
    return {"ok": not fails, "ran": len(rows), "fail": len(fails), "warn": len(warns),
            "failed_checks": fails, "warned_checks": warns, "pending": pending,
            "complete": not pending, "gate_of_record": "bash verify.sh", "checks": rows}


def _tool_assemble_plan(args: Dict[str, Any]) -> Dict[str, Any]:
    from core import assemble_plan as ap

    req = str(args.get("requirement") or "").strip()
    if not req:
        raise ValueError("requirement 不能为空（修复指引：写一句可编排的需求，如 "
                         "\"帮我组装一个旧样本生存世界的完整版\"）")
    return ap.plan(req)


def _tool_assemble_build(args: Dict[str, Any]) -> Dict[str, Any]:
    from core import assemble_build as ab
    from core import assemble_plan as ap
    from core import atomic_write

    req = str(args.get("requirement") or "").strip()
    if not req:
        raise ValueError("requirement 不能为空（修复指引：同 nf_assemble_plan）")
    dest = str(args.get("dest") or "").strip() or "out"
    if Path(dest).is_absolute() or ":" in dest[:2]:
        raise ValueError("dest 须为**仓库相对路径**（如 \"out\"）；本面不接收绝对路径"
                         "（修复指引：换相对目录，产物落在仓库内、且不得进入受护真源面）")
    root = _repo_root()
    guard = ab.check_dest(root, dest)
    if guard:
        raise ValueError(guard + "（修复指引：换一个输出目录，如 \"out\"；MCP 面不提供 "
                                 "--allow-protected-dest）")
    target_dir = root / dest
    if target_dir.exists() and not target_dir.is_dir():
        raise ValueError("dest 落点是文件：%s（修复指引：dest 给目录，产物名为 "
                         "`完整版_<包>.md`）" % dest)
    plan = ap.plan(req)
    text, stats = ab.build(root, req, plan)
    target_dir.mkdir(parents=True, exist_ok=True)
    out = target_dir / ("完整版_%s.md" % (plan.get("package") or "自定义世界"))
    atomic_write.write_text(out, text)
    issues, _ = ap.check(text, plan)
    return {"ok": not issues, "path": out.relative_to(root).as_posix(),
            "bytes": len(text.encode("utf-8")), "modules": stats.get("modules"),
            "segments": stats.get("segments"), "issues": list(issues)[:10]}


def _tool_order(args: Dict[str, Any]) -> Dict[str, Any]:
    """V6-01 生产单只读 MCP 面：list/show（与 CLI 共用 order_cmd；同一 order-check 内核）。

    数据根沿用 NFSTUDIO_HOME / 平台默认（不接受绝对 root 参数）。写操作不经 MCP，
    避免绕过 order_cmd 的锁/if-match 与同意闸；只读面的 canonical_digest 可和 CLI 对照。
    """
    import sys as _sys
    from types import SimpleNamespace

    action = str(args.get("action") or "")
    if action not in ("list", "show", "dry_run", "explain", "can_build", "from_goal"):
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
        if action == "list":
            ns = SimpleNamespace(root=None, state=args.get("state"))
            return dict(order_cmd.cmd_list(ns).result)
        if action == "from_goal":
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
        oid = str(args.get("order_id") or "")
        if not oid:
            raise ValueError("nf_order %s 需要 order_id" % action)
        if action == "dry_run":
            plan = args.get("plan")
            if not isinstance(plan, dict):
                raise ValueError("nf_order dry_run 需要 plan 对象（nf-assembly-plan/2）")
            ns = SimpleNamespace(root=None, order_id=oid)
            return dict(order_cmd.dry_run_for_payload(ns, plan))
        if action == "can_build":
            plan = args.get("plan")
            if not isinstance(plan, dict):
                raise ValueError("nf_order can_build 需要 plan 对象（nf-assembly-plan/2）")
            inventory = args.get("inventory")
            if inventory is not None and not isinstance(inventory, dict):
                raise ValueError("nf_order can_build 的 inventory 须为 nf-can-build-inventory/1 对象")
            max_nodes = args.get("max_nodes")
            if max_nodes is not None and (not isinstance(max_nodes, int) or isinstance(max_nodes, bool)):
                raise ValueError("nf_order can_build 的 max_nodes 须为整数")
            stale_flag = args.get("stale")
            if stale_flag is not None and not isinstance(stale_flag, bool):
                raise ValueError("nf_order can_build 的 stale 须为布尔（V6-24：true = 从数据根计算 nf-data-stale/1 并计入预检）")
            ns = SimpleNamespace(root=None, order_id=oid)
            length_payload = args.get("length")
            if length_payload is not None and not isinstance(length_payload, dict):
                raise ValueError("nf_order can_build 的 length 须为对象（V6-25：nf-length-check/1 或 nf-length-verify/1；violations/unknown/stale → blockers）")
            if length_payload is not None:
                ns._length_payload = length_payload
            return dict(order_cmd.can_build_for_payload(ns, plan, inventory, max_nodes, stale_flag))
        if action == "explain":
            ns = SimpleNamespace(root=None, order_id=oid, run=(args.get("run_id") or "latest"),
                                 fragment=args.get("fragment_id"), list=bool(args.get("list")),
                                 state=bool(args.get("state")))
            if args.get("explain_check"):
                return dict(order_cmd.cmd_explain_check(ns).result)
            return dict(order_cmd.cmd_explain(ns).result)
        ns = SimpleNamespace(root=None, order_id=oid, revision=args.get("revision"))
        return dict(order_cmd.cmd_show(ns).result)
    except AppError as exc:
        raise ValueError("%s: %s（%s）" % (exc.code, exc.message, exc.fix or "")) from exc


def _tool_order_from_proposal(args: Dict[str, Any]) -> Dict[str, Any]:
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
        raise ValueError("%s: %s（%s）" % (exc.code, exc.message, exc.fix or "")) from exc
    return dict(out)


def _tool_address_resolve(args: Dict[str, Any]) -> Dict[str, Any]:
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
        raise ValueError("%s: %s（%s）" % (exc.code, exc.message, exc.fix or "")) from exc


def _tool_recipe_card(args: Dict[str, Any]) -> Dict[str, Any]:
    """V6-08 只读做法卡：与 CLI recipe card 同一 core recipe-card 派生（不写 store，不跑）。"""
    import sys as _sys

    root = _repo_root()
    cli_dir = str(root / "app" / "cli")
    if cli_dir not in _sys.path:
        _sys.path.insert(0, cli_dir)
    from nf_app import core
    from nf_app.errors import AppError

    recipe = args.get("recipe")
    if not isinstance(recipe, dict):
        raise ValueError("nf_recipe_card 需要 recipe 对象（nf-recipe/1）")
    req: Dict[str, Any] = {"recipe": recipe}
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
        raise ValueError("%s: %s（%s）" % (exc.code, exc.message, exc.fix or "")) from exc


def _tool_param_table(args: Dict[str, Any]) -> Dict[str, Any]:
    """V6-09 只读参数表：recipe.parameter_schema → nf-param-table/1（同一 core op）。"""
    import sys as _sys

    root = _repo_root()
    cli_dir = str(root / "app" / "cli")
    if cli_dir not in _sys.path:
        _sys.path.insert(0, cli_dir)
    from nf_app import core
    from nf_app.errors import AppError

    recipe = args.get("recipe")
    if not isinstance(recipe, dict):
        raise ValueError("nf_param_table 需要 recipe 对象（nf-recipe/1，含 parameter_schema）")
    try:
        return dict(core.call_ok("param-table", {"recipe": recipe}))
    except AppError as exc:
        raise ValueError("%s: %s（%s）" % (exc.code, exc.message, exc.fix or "")) from exc

def _tool_repro_verify(args: Dict[str, Any]) -> Dict[str, Any]:
    """V6-10 只读复现包校验：与 CLI bundle verify / core repro-verify 同一 nf-repro-verify/1 报告。"""
    import sys as _sys

    root = _repo_root()
    cli_dir = str(root / "app" / "cli")
    if cli_dir not in _sys.path:
        _sys.path.insert(0, cli_dir)
    from nf_app import core
    from nf_app.errors import AppError, envelope_from_core

    dir_ = args.get("dir")
    if not isinstance(dir_, str) or not dir_:
        raise ValueError("nf_repro_verify 需要 dir 字符串（复现包目录）")
    try:
        env = core.call("repro-verify", {"dir": dir_})
    except AppError as exc:
        raise ValueError("%s: %s（%s）" % (exc.code, exc.message, exc.fix or "")) from exc
    err = envelope_from_core(env)
    if err is not None:
        raise ValueError("%s: %s（%s）" % (err.code, err.message, err.fix or ""))
    result = env.get("result")
    if not isinstance(result, dict):
        raise ValueError("repro-verify 未返回对象结果")
    # ok=false 是校验结果（exit 0 的 report），不是协议错误：原样返回给 agent 读 missing/fix。
    return dict(result)

# ---- 工具声明（inputSchema 与处理器一一对应）-----------------------------------

OPS_TOOL_DEFS: List[Dict[str, Any]] = [
    {
        "name": "nf_op",
        "title": "Run a read-only core op",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Run one op from app/nf-tools.json through the local nf-app-core binary and "
            "return its envelope ({ok, exit, result, error}). Only ops whose side_effect is "
            "'none' are allowed: the allowlist is the generated manifest, so a write op "
            "(assemble-run/export/import/…) is rejected here and must go through a dedicated "
            "consented tool. Use it for canonical, *-validate, graph-compile, prompt-compile, "
            "plan-solve and the rest of the pure toolchain; do not use it to write files. "
            "payload is the op's request body (same shape as app/docs/CLI.md §3)."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "op": {"type": "string", "minLength": 1,
                       "description": "Op name from app/nf-tools.json."},
                "payload": {"type": "object", "additionalProperties": True,
                            "description": "Request body for the op (default {})."},
            },
            "required": ["op"]},
        "outputSchema": {
            "type": "object",
            "properties": {"ok": {"type": "boolean"}, "exit": {"type": "integer"},
                           "result": {}, "error": {}},
            "required": ["ok", "exit"],
            "additionalProperties": False},
    },
    {
        "name": "nf_status",
        "title": "Repository status",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Read the repository's own state: CLI version, git HEAD and uncommitted file "
            "count, the committed conformance verdict, and how many tools each MCP surface "
            "publishes. Use it as the first call of a session to confirm which tree you are "
            "editing; it does not run gates and does not write. Errors are reported as "
            "values (empty head, null dirty count), never as a fabricated green."),
        "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
        "outputSchema": {
            "type": "object",
            "properties": {
                "version": {"type": "string"},
                "root": {"type": "string"},
                "git": {"type": "object"},
                "conformance": {"type": "object"},
                "mcp": {"type": "object"}},
            "required": ["version", "git", "conformance", "mcp"],
            "additionalProperties": False},
    },
    {
        "name": "nf_verify",
        "title": "Run repository gates",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Run the repository's migrated gate checks through the single-process engine "
            "(same judgments as bash verify.sh, no rewritten criteria) and return a "
            "structured verdict: ok/fail/warn counts, failed check numbers, per-check status, "
            "and the checks that are still pending (not migrated into the engine). pending is "
            "reported, never dropped: complete=false means this result is NOT the full gate "
            "— the gate of record remains bash verify.sh. Pass only=\"1,3,23\" to run a "
            "subset. Read-only: no file is written."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "only": {"type": "string",
                         "description": ("Comma-separated migrated check numbers, e.g. \"1,3,23\"; "
                                         "omit to run every migrated check.")},
                "use_cache": {"type": "boolean",
                              "description": "Reuse the cross-process sub-check cache."},
            }},
        "outputSchema": {
            "type": "object",
            "properties": {"ok": {"type": "boolean"}, "ran": {"type": "integer"},
                           "fail": {"type": "integer"}, "warn": {"type": "integer"},
                           "failed_checks": {"type": "array", "items": {"type": "integer"}},
                           "warned_checks": {"type": "array", "items": {"type": "integer"}},
                           "pending": {"type": "array", "items": {"type": "integer"}},
                           "complete": {"type": "boolean"},
                           "gate_of_record": {"type": "string"},
                           "checks": {"type": "array", "items": {"type": "object"}}},
            "required": ["ok", "ran", "fail", "warn", "pending", "complete", "checks"],
            "additionalProperties": False},
    },
    {
        "name": "nf_assemble_plan",
        "title": "Plan a world assembly",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Turn one sentence of requirement into an assembly plan: matched preset "
            "package/pipeline, fetch list, allowed module ids and status (preset|custom). "
            "Use it before nf_assemble_build to see what the requirement resolves to; it "
            "writes nothing. Unknown requirements fall back to custom mode with the full "
            "registered module set — that is reported as status=custom, not as an error."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "properties": {"requirement": {"type": "string",
                                           "description": "One-line assembly requirement."}},
            "required": ["requirement"]},
        "outputSchema": {"type": "object", "properties": {
            "requirement": {"type": "string"}, "matched": {"type": "boolean"},
            "package": {"type": ["string", "null"]},
            "pipeline": {"type": ["string", "null"]},
            "status": {"type": "string"}},
            "required": ["requirement", "matched", "status"],
            "additionalProperties": False},
    },
    {
        "name": "nf_assemble_build",
        "title": "Build the complete edition",
        "annotations": {"readOnlyHint": False, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Build the reference-style complete edition (eight-section skeleton + contract "
            "and source list) and write it to a repository-relative directory as "
            "完整版_<package>.md. Write tool: requires params._meta.consent=true and an "
            "ingress policy with require_consent_for_effects, otherwise denied. dest must be "
            "relative (absolute paths rejected) and must not fall inside a protected source "
            "tier (protocol/, 03_管线库/, 04_模块库/, 05_资产库/, community/, library/ …); "
            "there is no allow-protected-dest bypass on this surface. Same input yields the "
            "same bytes (no date stamped). Returns the self-check result (ok/issues) along "
            "with the written path."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "requirement": {"type": "string",
                                "description": "One-line assembly requirement."},
                "dest": {"type": "string",
                         "description": "Repository-relative output directory (default out)."}},
            "required": ["requirement"]},
        "outputSchema": {"type": "object", "properties": {
            "ok": {"type": "boolean"}, "path": {"type": "string"},
            "bytes": {"type": "integer"}, "modules": {"type": "integer"},
            "segments": {"type": "integer"},
            "issues": {"type": "array", "items": {"type": "string"}}},
            "required": ["ok", "path"], "additionalProperties": False},
    },
    {
        "name": "nf_order",
        "title": "Read production orders (V6-01)",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Read the local production-order store (nf-production-order/1) through the same "
            "order_cmd + order-check path as the CLI: action=list returns summaries "
            "(with invalid files reported, never silently skipped); action=show returns "
            "one order with next_action, latest_run, canonical_digest and frozen_digest. "
            "action=dry_run takes order_id + plan (nf-assembly-plan/2 object) and returns the "
            "nf-dry-run/1 forecast from the same core op as `nf_app order dry-run` (no writes, "
            "no lock, no run created; order_ref/plan_digest/dry_run_digest identical to CLI). "
            "action=explain reads the run provenance via order_cmd.cmd_explain and returns the same "
            "nf-source-card/1 / nf-explain-coverage/1 (same provenance_digest as the CLI); "
            "run_id/fragment_id/list/state/explain_check map to the CLI order explain flags. "
            "Read-only; no write/run actions here (write tools still need the consent gate). "
            "Data root comes from NFSTUDIO_HOME / platform default, not an argument."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "action": {"enum": ["list", "show", "dry_run", "explain", "can_build", "from_goal"]},
                "order_id": {"type": "string",
                              "pattern": "^po_[a-z0-9][a-z0-9-]{1,62}$"},
                "revision": {"type": "integer", "minimum": 1},
                "state": {"enum": ["draft", "released", "closed", "archived"]},
                "plan": {"type": "object", "additionalProperties": True,
                          "description": "nf-assembly-plan/2 object (required for action=dry_run)."},
                "run_id": {"type": "string", "description": "run_id or latest (action=explain)."},
                "fragment_id": {"type": "string", "description": "fragment id for a source card (action=explain)."},
                "list": {"type": "boolean", "description": "coverage list for action=explain."},
                "state": {"type": "boolean", "description": "gate/failed state explanation for action=explain."},
                "explain_check": {"type": "boolean", "description": "independent explain-check for action=explain."},
                "inventory": {"type": "object", "additionalProperties": True,
                              "description": "nf-can-build-inventory/1 snapshot for action=can_build; omit → verdict=unknown."},
                "max_nodes": {"type": "integer", "minimum": 1,
                              "description": "search node limit for action=can_build (default 200000; hit → verdict=unknown)."},
                "stale": {"type": "boolean",
                          "description": "V6-24: for action=can_build, compute nf-data-stale/1 from the data root and count stale/unknown as blockers (same report_digest as nf stale check / nf order can-build --stale)."},
                "length": {"type": "object", "additionalProperties": True,
                           "description": "V6-25: for action=can_build, nf-length-check/1 or nf-length-verify/1 object (same check_digest as `nf length check` / `nf length verify`). violations/unknown/stale/invalid → length blockers (cannot_build); state=na (no budget) does not block."},
                "sample": {"type": "string",
                           "description": "markdown sample text for action=from_goal (V6-06)."},
                "sample_name": {"type": "string"},
                "spec": {"type": "object", "additionalProperties": True,
                          "description": "nf-md-spec/1 delivery spec for action=from_goal."},
                "candidates": {"type": "array", "items": {"type": "object"}},
                "form": {"enum": ["longform", "cards", "qa", "custom"]},
                "format": {"type": "string"},
                "profile": {"type": "string"},
                "title": {"type": "string"},
            },
            "required": ["action"]},
        "outputSchema": {"type": "object"},
    },
    {
        "name": "nf_order_from_proposal",
        "title": "Create a draft production order from a confirmed goal proposal (V6-06)",
        "annotations": {"readOnlyHint": False, "destructiveHint": False,
                        "idempotentHint": False, "openWorldHint": False},
        "description": (
            "V6-06 write tool: create ONE nf-production-order/1 DRAFT in the local order store "
            "from a confirmed nf-order-proposal/1 (same order-from-proposal core op + store write "
            "as `nf_app order from-proposal`). Only builds a draft: never releases, never runs. "
            "Requires ingress consent (side_effect=fs_write) and explicit consent; the ingress "
            "policy must allow the call. Returns {order, view, canonical_digest, frozen_digest, "
            "proposal_digest, path} identical to the CLI result. Data root comes from NFSTUDIO_HOME."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "required": ["proposal"],
            "properties": {
                "proposal": {"type": "object", "additionalProperties": True},
                "order_id": {"type": "string", "pattern": "^po_[a-z0-9][a-z0-9-]{1,62}$"},
                "title": {"type": "string"},
                "at": {"type": "string"},
                "actor": {"type": "string"},
                "sample": {"type": "string"},
                "spec": {"type": "object", "additionalProperties": True},
            },
        },
        "outputSchema": {"type": "object"},
    },
    {
        "name": "nf_address_resolve",
        "title": "Resolve an nf:// object address (V6-07)",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "V6-07 read-only address resolver: nf://order/<id>[@rev][/slot/<s>|/run/<key>], "
            "nf://document/<id>[/block/<b>], nf://module/<id>[@ver], nf://asset/<id>. "
            "Returns nf-address-result/1 (state resolved|moved|missing|retired|forbidden|invalid, "
            "object, successor, message, fix, code) from the same core op as `nf_app address resolve`. "
            "Never falls back from a missing pin to head; alias returns moved + successor."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "required": ["address"],
            "properties": {"address": {"type": "string", "minLength": 1}},
        },
        "outputSchema": {"type": "object"},
    },
    {
        "name": "nf_recipe_card",
        "title": "Derive an nf-recipe-card/1 view (V6-08)",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "V6-08 read-only recipe card: nf-recipe/1 + resolved refs (spec/graph) -> nf-recipe-card/1 "
            "with source_digest/card_digest, inputs/outputs/constraints/gates, example status, "
            "signals (or no_data) and gaps. Same core op and same result as `nf_app recipe card`; "
            "does not write store, does not run. A blocked/stale card is never runnable."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "required": ["recipe"],
            "properties": {
                "recipe": {"type": "object"},
                "spec": {"type": "object"}, "graph": {"type": "object"},
                "runs": {"type": "array"}, "example": {"type": "object"},
                "example_results": {"type": "array"}, "owner": {"type": "object"},
                "now": {"type": "string"}, "expected_source_digest": {"type": "string"},
            },
        },
        "outputSchema": {"type": "object"},
    },
    {
        "name": "nf_param_table",
        "title": "Derive an nf-param-table/1 from a recipe parameter_schema (V6-09)",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": ("V6-09 read-only parameter table: recipe.parameter_schema -> nf-param-table/1 "
            "(schema_digest, rows with type/required/default/enum/constraints/title/description). "
            "Same core op as `nf-app-core param-table`; does not write state. Use param-validate via nf_op for values."),
        "inputSchema": {"type": "object", "additionalProperties": False, "required": ["recipe"],
            "properties": {"recipe": {"type": "object"}}},
        "outputSchema": {"type": "object"},
    },
    {
        "name": "nf_repro_verify",
        "title": "Verify an nf-repro-bundle/1 bag (V6-10, read-only)",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": ("V6-10 read-only repro-bundle verification: BagIt manifests/tagmanifest/bag-info + "
            "RO-Crate metadata closure + nf-repro.json digests/references -> nf-repro-verify/1 "
            "{ok, verdict, bag_valid, crate_valid, bundle_valid, bundle_id, repro_digest, state, "
            "missing[], outputs[], divergences[]}. Same core op and same report as nf_app bundle verify; "
            "ok=false is returned as a result (never a fake pass). Does not write, import, or rebuild; "
            "write/rebuild stay behind the consent-gated repro-export/import/rebuild tools."),
        "inputSchema": {"type": "object", "additionalProperties": False, "required": ["dir"],
            "properties": {"dir": {"type": "string", "minLength": 1,
                "description": "Repro bundle directory (validated by the read-only core walker)."}}},
        "outputSchema": {"type": "object"},
    },
]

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


def _check_ops_arguments(name: str, args: Dict[str, Any]) -> None:
    """ops 面参数准入：路径类字段沿用 `trust_boundary` 词法面，自由文本另走一档。

    为什么分开：`requirement` 是一句自然语言（可能带 `+`、`/`、书名号），套用路径词法
    会把正常需求判成越权；而它不参与寻址，`assemble_plan` 只做关键词匹配。自由文本这一档
    只拦控制字符与超长，其余字段仍由 `trust_boundary` 兜底（fail-closed）。
    """
    for key, val in args.items():
        if (name, key) in READONLY_PATH_FIELDS:
            if not isinstance(val, str) or not val:
                raise ValueError("工具 %s 参数 %s 须为非空字符串路径" % (name, key))
            if any(ord(ch) < 0x20 for ch in val):
                raise ValueError("工具 %s 参数 %s 含控制字符（修复指引：去掉不可见字符）" % (name, key))
            continue
        if (name, key) in STRUCTURED_LIST_FIELDS:
            if not isinstance(val, list):
                raise ValueError("工具 %s 参数 %s 须为数组" % (name, key))
            continue
        if (name, key) in STRUCTURED_FIELDS:
            if not isinstance(val, dict):
                raise ValueError("工具 %s 参数 %s 须为对象" % (name, key))
            continue
        if (name, key) in LARGE_TEXT_FIELDS and isinstance(val, str):
            if len(val) > MAX_SAMPLE_CHARS:
                raise ValueError("工具 %s 参数 %s 超长（%d > %d）（修复指引：样张太大，截断或换文件路径面）"
                                 % (name, key, len(val), MAX_SAMPLE_CHARS))
            continue
        if (name, key) in FREE_TEXT_FIELDS and isinstance(val, str):
            if len(val) > MAX_FREE_TEXT:
                raise ValueError("工具 %s 参数 %s 超长（%d > %d）（修复指引：需求写一句话）"
                                 % (name, key, len(val), MAX_FREE_TEXT))
            if any(ord(ch) < 0x20 and ch not in "\t" for ch in val):
                raise ValueError("工具 %s 参数 %s 含控制字符（修复指引：去掉不可见字符）"
                                 % (name, key))
            continue
        trust_boundary.check_arguments(name, {key: val})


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
        raw_args = params.get("arguments")
        if raw_args is None:
            args: Dict[str, Any] = {}
        elif isinstance(raw_args, dict):
            args = raw_args
        else:
            raise ValueError("arguments 须为对象（收到 %s；修复指引：按 inputSchema 用 "
                             "{name: value} 形式）" % type(raw_args).__name__)
        generated = name not in OPS_TOOL_HANDLERS
        if self._ingress is not None:
            self._ingress.check_call(name, args, params)
        if generated:
            # registry 生成的工具：参数由同一份 input_schema 校验（不套路径词法）。
            entry = _capability_entry(name)
            if entry is None:
                raise ValueError("未知能力：%s（修复指引：按 capability-registry 的 entries）" % name)
            if not (entry.get("annotations") or {}).get("readOnlyHint"):
                meta = params.get("_meta") if isinstance(params, dict) else None
                meta = meta if isinstance(meta, dict) else {}
                if meta.get("consent") is not True:
                    raise ValueError(
                        "写能力 %s 需 params._meta.consent = true（修复指引：显式同意后重试）" % name)
                _require_capability_authorization(entry)
            _validate_capability_args(name, args)
            result = _tool_capability_op(name, args)
        else:
            _check_ops_arguments(name, args)
            schema = next((t["inputSchema"] for t in OPS_TOOL_DEFS if t["name"] == name), None)
            if isinstance(schema, dict) and self._schema_check is not None:
                unsup: List[str] = []
                errs = self._schema_check(args, schema, unsupported=unsup)
                if errs or unsup:
                    raise ValueError(
                        "工具 %s 参数不合 inputSchema：%s（修复指引：按 tools/list 的 inputSchema "
                        "传参——键名/类型须一致，勿夹带多余键）" % (name, "；".join((errs + unsup)[:4])))
            result = OPS_TOOL_HANDLERS[name](args)
        if self._ingress is not None:
            self._ingress.record_call(name, args, result)
        structured = result if isinstance(result, dict) else {"items": result}
        payload: Dict[str, Any] = {
            "content": [{"type": "text",
                         "text": json.dumps(result, ensure_ascii=False, indent=2,
                                            sort_keys=True)}],
            "structuredContent": structured,
        }
        srcs: List[str] = []
        bodies: List[str] = []
        _sources_of(result, srcs)
        _texts_of(result, bodies)
        note = _trust_note(srcs, bodies)
        if note:
            payload.setdefault("_meta", {}).update(note)
        return payload


def ops_tool_names() -> Sequence[str]:
    """对外面：本面发布的工具名（用于启动自检与测试）。"""
    return tuple(OPS_TOOL_HANDLERS)


# ops 面的写工具现在也由 registry 生成；ingress 启动前把它们的副作用并入表，
# 否则 require_consent_for_effects 会因查不到副作用而误放行（fail-open）。
SIDE_EFFECTS.update(_capability_side_effects())
