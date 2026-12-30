"""Execute a reachable closure plan across capability buckets with explicit consent."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import core
from .capability_contract import find_entry, format_issues, load_registry, validate_request
from .errors import AppError, envelope_from_core

PLAN_SCHEMA = "nf-port-closure-plan/1"
EXEC_SCHEMA = "nf-port-plan-exec/1"
WRITE_BUCKETS = frozenset({"edit", "run", "export", "audit", "pack", "import", "evidence", "ccos", "trust"})


def _app_error(code: str, message: str, fix: str | None = None) -> AppError:
    return AppError(code, message=message, fix=fix)


def _refuse(code: str, message: str, fix: str | None = None) -> None:
    raise _app_error(code, message, fix)


def _load_grant(grant_path: str | None, bucket: str) -> Any:
    if not grant_path:
        _refuse("NF-AUTH-001", "未授权能力 %s：写步骤需要 nf-capability-grant/1" % bucket,
                "设置 NF_CAPABILITY_GRANT=<grant.json>，或在 grant 中授予该桶")
    try:
        return json.loads(Path(grant_path).read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - 无效授权转为 CLI 错误，不静默降级
        raise _app_error("NF-AUTH-001", "授权文件不可读或非 JSON：%s" % exc,
                         "按 app/schema/nf-capability-grant.schema.json 写") from exc


def _classify(entry: dict) -> tuple[str, str | None] | None:
    """Return ("read", None) or ("write", bucket); None when unsupported."""
    ann = entry.get("annotations") or {}
    side = entry.get("side_effect")
    cap = entry.get("capability")
    consent = bool(entry.get("consent_required"))
    if ann.get("readOnlyHint") is True and side == "none" and not consent and not cap:
        return ("read", None)
    if side == "fs_write" and consent and cap in WRITE_BUCKETS:
        return ("write", cap)
    return None


def execute(plan: Any, requests: Any, *, root: str | None = None, providers: Any = None,
            contracts: Any = None, allow_buckets: tuple[str, ...] | list[str] = (),
            approved: bool = False, grant_path: str | None = None) -> dict:
    """Run every step of a fresh closure plan in order; stop at the first failure.

    The plan is first diffed against the current runtime with core port-plan-stale.
    A stale plan is refused so callers re-dispatch with refreshed_plan instead.
    Only core_op providers are executable here: port-* ops, plugin and skill steps
    are refused before any op runs. Read steps need no consent. Write steps need
    their capability bucket listed in allow_buckets, explicit approve=True and a
    capability grant accepted by core cap-check.
    """
    if not isinstance(plan, dict) or plan.get("schema") != PLAN_SCHEMA:
        _refuse("NF-PTR-020", "plan must be nf-port-closure-plan/1", "给 core port-plan 的输出")
    if plan.get("reachable") is not True:
        _refuse("NF-PTR-021", "closure plan is not reachable; refusing execution", "先补齐缺失合同/provider")
    steps = plan.get("steps")
    if not isinstance(steps, list) or not steps:
        _refuse("NF-PTR-020", "plan.steps must be a non-empty array")
    if not isinstance(requests, dict):
        _refuse("NF-PTR-020", "requests must be an object keyed by step id")
    step_ids: list[str] = []
    for step in steps:
        if not isinstance(step, dict):
            _refuse("NF-PTR-020", "every step must be an object")
        sid = step.get("step")
        if not isinstance(sid, str) or not sid:
            _refuse("NF-PTR-020", "every step needs a step id")
        step_ids.append(sid)
    if len(set(step_ids)) != len(step_ids):
        _refuse("NF-PTR-020", "plan step ids must be unique")
    if set(requests.keys()) != set(step_ids):
        _refuse("NF-PTR-020", "requests keys must exactly match plan step ids: expected %s, got %s"
                % (sorted(step_ids), sorted(requests.keys())))

    probe: dict[str, Any] = {"previous": plan}
    if root:
        probe["root"] = root
    if providers is not None:
        probe["providers"] = providers
    if contracts is not None:
        probe["contracts"] = contracts
    diff_env = core.call("port-plan-stale", probe)
    err = envelope_from_core(diff_env)
    if err is not None:
        raise err
    diff = diff_env.get("result") or {}
    if diff.get("stale") is not False:
        refreshed = (diff.get("refreshed_plan") or {}).get("plan_digest")
        _refuse("NF-PTR-022", "closure plan is stale against the current runtime; refusing to execute",
                "按当前 provider/台账重新规划（port-plan-stale 的 refreshed_plan，digest=%s）再执行" % refreshed)
    refreshed = diff.get("refreshed_plan")
    if not isinstance(refreshed, dict) or refreshed.get("reachable") is not True:
        _refuse("NF-PTR-022", "refreshed closure plan is missing or not reachable; refusing to execute")

    registry = load_registry()
    prepared: list[tuple[str, str, str, str, str | None, dict]] = []
    for step in steps:
        sid = step["step"]
        pid = step.get("provider_id") or ""
        if step.get("kind") != "core_op" or not isinstance(pid, str) or not pid.startswith("core_op:"):
            _refuse("NF-PTR-022", "plan-exec only executes core_op steps; step %s provider %s refused" % (sid, pid),
                    "plugin/skill 步骤需走各自的显式执行入口（如 plugin-lifecycle port-exec）")
        op = pid[len("core_op:"):]
        if not op or op.startswith("port-"):
            _refuse("NF-PTR-022", "plan-exec cannot execute port op %s (step %s)" % (op, sid))
        entry = find_entry(registry, op)
        if entry is None:
            _refuse("NF-PTR-022", "unknown core op %s (step %s)" % (op, sid))
        cls = _classify(entry)
        if cls is None:
            _refuse("NF-PTR-022", "op %s has unsupported side-effect classification (step %s)" % (op, sid))
        kind, bucket = cls
        request = requests.get(sid)
        if not isinstance(request, dict):
            _refuse("NF-PTR-020", "request for %s must be an object" % sid)
        issues = validate_request(registry, op, request)
        if issues:
            _refuse("NF-E-003", format_issues(op, issues))
        prepared.append((sid, pid, op, kind, bucket, request))

    allowed = set(allow_buckets or ())
    unknown = sorted(allowed - WRITE_BUCKETS)
    if unknown:
        _refuse("NF-E-003", "unknown capability bucket(s): %s" % ", ".join(unknown),
                "可写桶：%s" % ", ".join(sorted(WRITE_BUCKETS)))
    needed = sorted({b for (_, _, _, kind, b, _) in prepared if kind == "write" and b})
    missing = [b for b in needed if b not in allowed]
    if missing:
        _refuse("NF-E-003", "plan has write steps in bucket(s) %s; pass %s"
                % (", ".join(missing), " ".join("--allow-bucket " + b for b in missing)),
                "每个写桶需单独显式授权，不能一次放开多个桶")
    if needed and not approved:
        _refuse("NF-E-003", "plan write steps need explicit --approve (buckets: %s)" % ", ".join(needed),
                "确认步骤与落点后加 --approve")
    grants: dict[str, Any] = {}
    for bucket in needed:
        grant = _load_grant(grant_path, bucket)
        auth_env = core.call("cap-check", {"grant": grant, "capability": bucket})
        auth_err = envelope_from_core(auth_env)
        if auth_err is not None:
            raise auth_err
        grants[bucket] = grant

    results: list[dict] = []
    remaining: list[str] = []
    stopped_at: str | None = None
    ok_all = True
    for sid, pid, op, _kind, _bucket, request in prepared:
        if not ok_all:
            remaining.append(sid)
            continue
        env = core.call(op, request)
        ok = bool(env.get("ok"))
        results.append({"step": sid, "provider_id": pid, "op": op, "ok": ok,
                        "result": env.get("result"),
                        "error": None if ok else env.get("error")})
        if not ok:
            ok_all = False
            stopped_at = sid
    return {"schema": EXEC_SCHEMA, "ok": ok_all,
            "goal": plan.get("goal") if isinstance(plan.get("goal"), str) else None,
            "plan_digest": plan.get("plan_digest") if isinstance(plan.get("plan_digest"), str) else None,
            "executed": len(results), "results": results, "remaining": remaining,
            "stopped_at": stopped_at}
