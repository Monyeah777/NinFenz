"""dev：Pro 开发者面（Op Explorer / run_op）。不是 Daily 用户路径。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .. import core
from ..agent_policy import ALLOW, ASK, DENY, evaluate
from ..errors import AppError
from ..io_utils import read_json, read_text
from ..paths import app_dir, repo_root
from .common import Outcome, format_human

SCOPES = ("draft", "project", "library", "export", "pack", "module", "network")


def _python_op_router():
    """共享 Python 面 op 路由：与 mcp_ops 同一实现（desktop/src/core/py_ops.py）。"""
    src = str(repo_root() / "desktop" / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from core import py_ops  # noqa: PLC0415 - 延迟到真正执行 op 时才挂 desktop/src
    return py_ops


def _ops() -> dict:
    return json.loads((app_dir() / "nf-tools.json").read_text(encoding="utf-8"))


def cmd_ops(args) -> Outcome:
    payload = _ops()
    rows = payload.get("ops", [])
    if args.side_effect:
        rows = [o for o in rows if o.get("side_effect") == args.side_effect]
    if args.grep:
        rows = [o for o in rows if args.grep in o.get("name", "")]
    result = {
        "schema": "nf-dev-ops/1",
        "count": len(rows),
        "side_effects": payload.get("side_effects"),
        "ops": [
            {"name": o.get("name"), "side_effect": o.get("side_effect"), "documented": o.get("documented")}
            for o in rows
        ],
    }
    human = format_human("Op Explorer", [("count", len(rows)), ("filter", args.grep or args.side_effect or "-")])
    return Outcome(result=result, human=human)


def cmd_run(args) -> Outcome:
    decision = evaluate(args.op, "pro", SCOPES, approved=args.approve)
    if decision == DENY:
        raise AppError("NF-E-003", message=f"op 不允许：{args.op}", fix="检查 op 名/权限；Daily 请用生产工具")
    if decision == ASK and not args.approve:
        raise AppError("NF-E-003", message=f"op 需要审批：{args.op}（R3/R4）", fix="加 --approve 表示本次批准")
    raw = args.input
    if args.input_file:
        raw = read_text(Path(args.input_file))
    if not raw:
        raise AppError("NF-E-003", message="需要 --input JSON 或 --input-file", fix="给请求体")
    try:
        req = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-E-003", message=f"--input 不是合法 JSON: {exc}", fix="给 JSON object") from exc
    if not isinstance(req, dict):
        raise AppError("NF-E-003", message="请求体必须是 JSON object", fix="按 op 的字段给 object")
    # V6-04：CLI 直调 op 也在执行前用 registry 的 input_schema 校验；与 MCP 同源。
    from ..capability_contract import find_entry, format_issues, load_registry, validate_request

    registry = load_registry()
    issues = validate_request(registry, args.op, req)
    if issues:
        raise AppError("NF-E-003", message=format_issues(args.op, issues),
                       fix="按 nf-app cap show %s --json 的 input_schema 传参" % args.op)
    entry = find_entry(registry, args.op)
    if entry is not None and not (entry.get("annotations") or {}).get("readOnlyHint"):
        # 写能力：显式同意 + 核心 cap-check 授权（与 MCP 生成写工具同一判定）。
        if not args.approve:
            raise AppError(
                "NF-E-003",
                message="写能力 %s 需要显式同意：加 --approve（capability=%s）"
                        % (args.op, entry.get("capability") or "?"),
                fix="确认落点与影响后加 --approve，并设置 NF_CAPABILITY_GRANT 指向 nf-capability-grant/1 文件",
            )
        cap = entry.get("capability")
        if not cap:
            raise AppError("NF-AUTH-001",
                           message="写能力 %s 缺 capability 桶" % args.op,
                           fix="在 protocol/capabilities.json 登记后再调用")
        grant_path = str(os.environ.get("NF_CAPABILITY_GRANT") or "").strip()
        if not grant_path:
            raise AppError(
                "NF-AUTH-001",
                message="未授权能力 %s：写能力需要 nf-capability-grant/1" % cap,
                fix="设置 NF_CAPABILITY_GRANT=<grant.json>（或按 cap check 先生成会话授权）",
            )
        try:
            grant = read_json(Path(grant_path))
        except Exception as exc:  # noqa: BLE001 - 无效授权转成 CLI 错误，不静默降级
            raise AppError(
                "NF-AUTH-001",
                message="授权文件不可读或非 JSON：%s" % exc,
                fix="按 app/schema/nf-capability-grant.schema.json 写",
            ) from exc
        auth_env = core.call("cap-check", {"grant": grant, "capability": cap})
        err = core.envelope_from_core(auth_env)
        if err is not None:
            raise err
    router = _python_op_router()
    if router.is_python_op(args.op):
        # 22 条 Python 面 op（combo-workbench-* / domain-pack-*）不经 Rust dispatch；
        # 与 MCP 生成工具同一路由，consent/capability 闸门已在上面判过。
        try:
            result = router.run(args.op, req)
        except router.PyOpError as exc:
            raise AppError(code=exc.code, message=exc.message, fix=exc.fix or None,
                           path=exc.path or None, exit=exc.exit_code,
                           result=exc.result) from exc
    else:
        result = core.call_ok(args.op, req)
    human = format_human("Op 执行完成", [("op", args.op), ("keys", ",".join(sorted(result)[:8]))])
    return Outcome(result=result, human=human)


def cmd_tool_validate(args) -> Outcome:
    from pathlib import Path

    from ..io_utils import read_json
    from ..tool_spec import validate_tool_spec

    spec = read_json(Path(args.spec))
    result = validate_tool_spec(spec)
    human = format_human("工具声明校验", [("ops", ",".join(result.get("ops") or []))])
    return Outcome(result=result, human=human)


def cmd_block_validate(args) -> Outcome:
    from pathlib import Path

    from ..block_spec import validate_block_spec
    from ..io_utils import read_json

    spec = read_json(Path(args.spec))
    result = validate_block_spec(spec)
    human = format_human("块声明校验", [("type", result.get("type"))])
    return Outcome(result=result, human=human)


def cmd_transform_validate(args) -> Outcome:
    from pathlib import Path

    from ..io_utils import read_json
    from ..transform_spec import validate_transform

    spec = read_json(Path(args.spec))
    result = validate_transform(spec)
    human = format_human("变换声明校验", [("kind", result.get("kind"))])
    return Outcome(result=result, human=human)


def cmd_policy_validate(args) -> Outcome:
    from pathlib import Path

    from ..io_utils import read_json
    from ..policy_spec import validate_policy

    spec = read_json(Path(args.spec))
    result = validate_policy(spec)
    human = format_human("策略声明校验", [("rules", result.get("rules"))])
    return Outcome(result=result, human=human)


def cmd_layout_validate(args) -> Outcome:
    from pathlib import Path

    from ..io_utils import read_json
    from ..layout_spec import validate_layout

    result = validate_layout(read_json(Path(args.spec)))
    return Outcome(result=result, human=format_human("布局声明校验", [("ok", result.get("ok"))]))


def cmd_eval_validate(args) -> Outcome:
    from pathlib import Path

    from ..eval_spec import validate_eval
    from ..io_utils import read_json

    result = validate_eval(read_json(Path(args.spec)))
    return Outcome(result=result, human=format_human("评估集校验", [("tasks", result.get("tasks"))]))


AUDIT_PREFIXES = ("audit-", "evidence-", "claim-", "trust-root-", "contract-", "ccos-")


def cmd_audit_ops(args) -> Outcome:
    rows = [o for o in _ops().get("ops", []) if any(o.get("name", "").startswith(p) for p in AUDIT_PREFIXES)]
    result = {"schema": "nf-dev-audit/1", "count": len(rows), "ops": [o.get("name") for o in rows]}
    return Outcome(result=result, human=format_human("Audit Console", [("count", len(rows))]))


def cmd_audit_run(args) -> Outcome:
    if not any(args.op.startswith(p) for p in AUDIT_PREFIXES):
        raise AppError("NF-E-003", message=f"不是审计 op：{args.op}", fix="用 dev audit list 查看")
    return cmd_run(args)


def cmd_schema_list(args) -> Outcome:
    from ..schemas import schema_names

    names = list(schema_names())
    return Outcome(result={"schema": "nf-dev-schemas/1", "count": len(names), "names": names},
                   human=format_human("Schema 列表", [("count", len(names))]))


def cmd_schema_show(args) -> Outcome:
    from ..schemas import load_schema

    doc = load_schema(args.name)
    return Outcome(result=doc, human=format_human("Schema", [("name", args.name)]))


def cmd_tool_run(args) -> Outcome:
    import json as _json
    from pathlib import Path

    from ..io_utils import read_json
    from ..tool_spec import validate_tool_spec

    spec = read_json(Path(args.spec))
    validate_tool_spec(spec)
    if spec.get("risk") not in ("R0", "R1") and not args.approve:
        raise AppError("NF-E-003", message=f"工具 {spec.get('id')} 风险 {spec.get('risk')}，需要 --approve", fix="确认后加 --approve")
    try:
        req = _json.loads(args.input or "{}")
    except _json.JSONDecodeError as exc:
        raise AppError("NF-E-003", message=f"--input 不是合法 JSON: {exc}", fix="给 JSON object") from exc
    if not isinstance(req, dict):
        raise AppError("NF-E-003", message="--input 必须是 JSON object", fix="按 op 字段给 object")
    rows = []
    for op in spec.get("ops") or []:
        rows.append({"op": op, "result": core.call_ok(op, req)})
    result = {"schema": "nf-tool-run/1", "tool": spec.get("id"), "ok": True, "steps": rows}
    human = format_human("工具执行完成", [("tool", spec.get("id")), ("ops", len(rows))])
    return Outcome(result=result, human=human)


def cmd_plan_exec(args) -> Outcome:
    """Execute a reachable closure plan step by step with per-bucket write consent."""
    from .. import port_plan_exec
    plan = read_json(Path(args.plan))
    requests = read_json(Path(args.requests))
    resume_from = read_json(Path(args.resume_from)) if getattr(args, "resume_from", None) else None
    providers = read_json(Path(args.providers)) if args.providers else None
    contracts = read_json(Path(args.contracts)) if args.contracts else None
    plugin_dirs = port_plan_exec.parse_step_map(getattr(args, "plugin_dir", None), "--plugin-dir")
    plugin_contracts = port_plan_exec.parse_step_map(getattr(args, "plugin_contract", None), "--plugin-contract")
    skill_commands = port_plan_exec.parse_step_map(getattr(args, "skill_command", None), "--skill-command")
    raw_granted = getattr(args, "granted_permissions", None)
    granted = None if raw_granted is None else [x.strip() for x in raw_granted.split(",") if x.strip()]
    result = port_plan_exec.execute(
        plan, requests, root=args.root, providers=providers, contracts=contracts,
        allow_buckets=args.allow_bucket or [], approved=bool(args.approve),
        grant_path=os.environ.get("NF_CAPABILITY_GRANT"),
        bundles=getattr(args, "bundles", None), plugin_dirs=plugin_dirs,
        plugin_contracts=plugin_contracts, skill_commands=skill_commands,
        granted_permissions=granted,
        reenter_steps=getattr(args, "reenter_asset", None) or [],
        resume_from=resume_from,
    )
    lines = ["closure plan 执行: ok=%s executed=%d" % ("true" if result["ok"] else "false", result["executed"])]
    for row in result["results"]:
        lines.append("  %s %s op=%s ok=%s" % (row["step"], row["provider_id"], row["op"], "true" if row["ok"] else "false"))
    if result.get("resumed"):
        lines.append("  resumed=true skipped=%d" % len(result.get("skipped") or []))
    if result["stopped_at"]:
        lines.append("  stopped_at=%s remaining=%s" % (result["stopped_at"], ",".join(result["remaining"])))
    return Outcome(result=result, human="\n".join(lines))


def cmd_plan_sweep(args) -> Outcome:
    """One-shot read-only stale sweep over saved closure plans in a directory."""
    from .. import port_plan_sweep
    providers = read_json(Path(args.providers)) if getattr(args, "providers", None) else None
    contracts = read_json(Path(args.contracts)) if getattr(args, "contracts", None) else None
    inputs = read_json(Path(args.inputs)) if getattr(args, "inputs", None) else None
    cache_path = getattr(args, "cache", None)
    cache = port_plan_sweep.load_cache(cache_path) if cache_path else None
    repeat = int(getattr(args, "repeat", 1))
    interval = float(getattr(args, "interval", 0.0))
    if repeat < 0 or interval < 0:
        raise AppError("NF-E-003", message="--repeat 必须 >= 0（0 = 直到 Ctrl+C）且 --interval >= 0",
                       fix="给 --repeat 非负整数与 --interval 非负数")
    if repeat != 1:
        batch = port_plan_sweep.sweep_repeat(args.dir, repeat=repeat, interval=interval,
                                              root=getattr(args, "root", None), providers=providers,
                                              contracts=contracts, inputs=inputs, cache=cache)
        blines = ["plan sweep batch: repeat=%d cycles=%d interrupted=%s stale_seen=%d fresh_seen=%d"
                  % (batch["repeat"], batch["cycles_completed"], "true" if batch["interrupted"] else "false",
                     len(batch["stale_seen"]), len(batch["fresh_seen"]))]
        if cache_path:
            port_plan_sweep.save_cache(cache_path, cache)
        return Outcome(result=batch, human="\n".join(blines))
    report = port_plan_sweep.sweep(args.dir, root=getattr(args, "root", None), providers=providers,
                                   contracts=contracts, inputs=inputs, cache=cache)
    lines = ["plan sweep: scanned=%d evaluated=%d stale=%d fresh=%d ignored=%d errors=%d"
             % (report["scanned"], report["evaluated"], len(report["stale"]), len(report["fresh"]),
                len(report["ignored"]), len(report["errors"]))]
    for name in report["stale"]:
        lines.append("  stale: " + name)
    if cache_path:
        port_plan_sweep.save_cache(cache_path, cache)
        lines.append("  cache: hits=%d misses=%d" % (report["cache"]["hits"], report["cache"]["misses"]))
    return Outcome(result=report, human="\n".join(lines))


def cmd_plan_refresh(args) -> Outcome:
    """Write refreshed_plan files for stale route plans in a directory (explicit opt-in)."""
    from .. import port_plan_sweep
    providers = read_json(Path(args.providers)) if getattr(args, "providers", None) else None
    contracts = read_json(Path(args.contracts)) if getattr(args, "contracts", None) else None
    inputs = read_json(Path(args.inputs)) if getattr(args, "inputs", None) else None
    cache_path = getattr(args, "cache", None)
    cache = port_plan_sweep.load_cache(cache_path) if cache_path else None
    result = port_plan_sweep.refresh(args.dir, args.out, approved=bool(args.approve),
                                     root=getattr(args, "root", None), providers=providers,
                                     contracts=contracts, inputs=inputs, cache=cache)
    lines = ["plan refresh: stale=%d written=%d errors=%d" % (len(result["stale"]), len(result["written"]), len(result["errors"]))]
    for row in result["written"]:
        lines.append("  wrote " + str(row["out"]) + " digest=" + str(row["plan_digest"]))
    if cache_path:
        port_plan_sweep.save_cache(cache_path, cache)
    return Outcome(result=result, human="\n".join(lines))


def _plan_watch_mod():
    from .. import port_plan_watch
    return port_plan_watch


def _watch_json(value):
    if value is None:
        return None
    from ..io_utils import read_json
    return read_json(Path(value))


def cmd_plan_watch_start(args) -> Outcome:
    """Start a detached watcher over a plan directory."""
    mod = _plan_watch_mod()
    result = mod.start(
        args.dir, args.state, out_dir=getattr(args, "out", None), approve=bool(args.approve),
        interval=float(getattr(args, "interval", 1.0)), cycles=int(getattr(args, "cycles", 0)),
        root=getattr(args, "root", None), providers=_watch_json(getattr(args, "providers", None)),
        contracts=_watch_json(getattr(args, "contracts", None)), inputs=_watch_json(getattr(args, "inputs", None)),
        execute=bool(getattr(args, "execute", False)), requests_dir=getattr(args, "requests_dir", None),
        allow_buckets=getattr(args, "allow_bucket", None) or [])
    human = "plan watch started: pid=%s state=%s execute=%s" % (result.get("pid"), result.get("state_dir"), "true" if (result.get("state") or {}).get("execute") else "false")
    return Outcome(result=result, human=human)


def cmd_plan_watch_status(args) -> Outcome:
    mod = _plan_watch_mod()
    result = mod.status(args.state)
    st = result.get("state") or {}
    human = "plan watch: status=%s alive=%s cycles=%s" % (st.get("status"), "true" if result.get("alive") else "false", st.get("cycles_completed"))
    return Outcome(result=result, human=human)


def cmd_plan_watch_stop(args) -> Outcome:
    mod = _plan_watch_mod()
    result = mod.stop(args.state, timeout=float(getattr(args, "timeout", 5.0)))
    human = "plan watch stop: was_alive=%s forced=%s status=%s" % ("true" if result.get("was_alive") else "false", "true" if result.get("forced") else "false", (result.get("state") or {}).get("status"))
    return Outcome(result=result, human=human)


def cmd_plan_watch_run(args) -> Outcome:
    mod = _plan_watch_mod()
    result = mod.run_worker(args.state, once=bool(getattr(args, "once", False)),
                            forever=bool(getattr(args, "forever", False)))
    return Outcome(result=result, human="plan watch worker done: status=%s cycles=%s" % (result.get("status"), result.get("cycles_completed")))


def cmd_plan_watch_task(args) -> Outcome:
    mod = _plan_watch_mod()
    if getattr(args, "remove", False):
        desc = mod.remove_task(mod.load_task_descriptor(args.state))
        mod.save_task_descriptor(args.state, desc)
        human = "plan watch task removed: name=%s already_absent=%s" % (desc.get("name"), "true" if desc.get("already_absent") else "false")
        return Outcome(result=desc, human=human)
    desc = mod.task_descriptor(args.state, every=int(getattr(args, "every", 10)),
                               unit=getattr(args, "unit", "minute"), name=getattr(args, "name", None))
    if getattr(args, "write", False) or getattr(args, "apply", False):
        desc = mod.write_launcher(desc)
    if getattr(args, "apply", False):
        desc = mod.apply_task(desc)
    if getattr(args, "write", False) or getattr(args, "apply", False):
        mod.save_task_descriptor(args.state, desc)
    human = "plan watch task: platform=%s name=%s every=%s %s written=%s registered=%s" % (
        desc.get("platform"), desc.get("name"), desc.get("every"), desc.get("unit"),
        "true" if desc.get("written") else "false", "true" if desc.get("registered") else "false")
    return Outcome(result=desc, human=human)
