"""Execute a reachable closure plan across capability buckets and installed plugins."""

from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
from typing import Any

from . import core
from .canonical import canonical_bytes
from .capability_contract import find_entry, format_issues, load_registry, validate_request
from .errors import AppError, envelope_from_core

PLAN_SCHEMA = "nf-port-closure-plan/1"
EXEC_SCHEMA = "nf-port-plan-exec/1"
PLUGIN_PREFIX = "plugin:"
WRITE_BUCKETS = frozenset({"edit", "run", "export", "audit", "pack", "import", "evidence", "ccos", "trust"})


def _app_error(code: str, message: str, fix: str | None = None) -> AppError:
    return AppError(code, message=message, fix=fix)


def _refuse(code: str, message: str, fix: str | None = None) -> None:
    raise _app_error(code, message, fix)


def _data_root(root: str | None) -> Path:
    """Same defaulting as plugin-lifecycle: explicit root, NFSTUDIO_HOME, LOCALAPPDATA, home."""
    if root:
        return Path(root).expanduser().resolve()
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


def parse_step_map(items: Any, label: str) -> dict[str, str]:
    """Parse repeated STEP=VALUE CLI flags into a mapping."""
    out: dict[str, str] = {}
    for item in items or []:
        if not isinstance(item, str) or "=" not in item:
            _refuse("NF-E-003", "%s expects STEP=VALUE, got %r" % (label, item))
        key, value = item.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key or not value:
            _refuse("NF-E-003", "%s expects STEP=VALUE, got %r" % (label, item))
        out[key] = value
    return out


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


def _prepare_plugins(steps: list, root: str | None, bundles: Any,
                     granted_permissions: Any) -> tuple[dict[str, dict], Path | None]:
    """Discover installed plugin providers for every plugin step; refuse if missing."""
    from . import plugin_port_provider as ppp
    data_root = _data_root(root)
    listing = ppp.installed_providers(data_root, bundles=bundles, granted_permissions=granted_permissions)
    by_id = {p.get("id"): p for p in listing.get("providers", []) if isinstance(p, dict)}
    found: dict[str, dict] = {}
    for step in steps:
        sid = step.get("step")
        pid = step.get("provider_id") or ""
        if not isinstance(pid, str) or not pid.startswith(PLUGIN_PREFIX):
            _refuse("NF-PTR-022", "plugin step %s has invalid provider id %r" % (sid, pid))
        prov = by_id.get(pid)
        if prov is None:
            _refuse("NF-PTR-022", "plugin provider %s is not installed/enabled with ports (step %s)" % (pid, sid),
                    "安装并启用后重试：nf plugin-lifecycle providers")
        if prov.get("kind") != "plugin":
            _refuse("NF-PTR-022", "provider %s is not a plugin provider (step %s)" % (pid, sid))
        if prov.get("availability") != "available":
            _refuse("NF-PTR-021", "plugin provider %s is unavailable (step %s)" % (pid, sid),
                    "检查插件启用状态与 --granted-permissions")
        if prov.get("version") != step.get("version") or prov.get("digest") != step.get("digest"):
            _refuse("NF-PTR-022", "plugin provider %s binding differs from the installed descriptor; plan is stale (step %s)" % (pid, sid),
                    "用当前 provider 重新规划（port-plan-stale 的 refreshed_plan）再执行")
        found[pid] = prov
    return found, data_root


def _prepare_plugin_step(step: dict, prov: dict, plugin_dirs: dict[str, str],
                         plugin_contracts: dict[str, str], bundles: Any) -> dict:
    """Validate one plugin step: sandbox dir identity, unique contract, bundle contract gate."""
    from . import plugin_lifecycle as pl
    from . import plugin_port_provider as ppp
    from . import plugin_sandbox
    sid = step.get("step")
    pid = step.get("provider_id")
    plugin_dir = plugin_dirs.get(sid)
    if not plugin_dir:
        _refuse("NF-PTR-022", "plugin step %s needs --plugin-dir %s=DIR" % (sid, sid),
                "指向含 manifest.json + entry 代码的插件沙箱目录")
    adapter = prov.get("adapter") or {}
    plugin_id = adapter.get("plugin_id")
    version = prov.get("version")
    if not isinstance(plugin_id, str) or not plugin_id:
        _refuse("NF-PTR-022", "plugin provider %s has no adapter.plugin_id" % pid)
    bundles_root = pl.resolve_bundles(bundles)
    manifest_path = pl.bundle_file(bundles_root, plugin_id, version)
    try:
        manifest = pl.loads_strict(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise _app_error("NF-PTR-022", "plugin bundle manifest 不可读: %s" % exc) from exc
    declared = [p.get("contract") for p in prov.get("provides", []) if isinstance(p, dict)]
    step_provides = [c for c in (step.get("provides") or []) if isinstance(c, str)]
    requested = plugin_contracts.get(sid)
    if requested:
        if requested not in declared:
            _refuse("NF-PTR-022", "plugin step %s does not provide contract %s" % (sid, requested))
        contract = requested
    else:
        options = sorted(set(step_provides) & set(declared))
        if len(options) != 1:
            _refuse("NF-PTR-022", "plugin step %s cannot pick a unique provided contract (options=%s)" % (sid, options),
                    "显式指定 --plugin-contract %s=CONTRACT" % sid)
        contract = options[0]
    gate = ppp.contract_gate(manifest, contract)
    if not gate.get("ok"):
        _refuse("NF-PTR-022", "plugin step %s contract gate failed: %s" % (sid, gate.get("message")))
    try:
        sandbox_doc, issues = plugin_sandbox._read_manifest(Path(plugin_dir))
    except OSError as exc:
        raise _app_error("NF-PTR-022", "plugin dir manifest 不可读: %s" % exc) from exc
    if issues or not isinstance(sandbox_doc, dict):
        _refuse("NF-PTR-022", "plugin dir manifest invalid for step %s: %s" % (sid, "; ".join(issues[:3])))
    if sandbox_doc.get("id") != plugin_id or sandbox_doc.get("version") != version:
        _refuse("NF-PTR-022", "plugin dir manifest %s@%s does not match installed bundle %s@%s (step %s)"
                % (sandbox_doc.get("id"), sandbox_doc.get("version"), plugin_id, version, sid))
    return {"plugin_dir": plugin_dir, "plugin_id": plugin_id, "contract": contract, "manifest": manifest}


def execute(plan: Any, requests: Any, *, root: str | None = None, providers: Any = None,
            contracts: Any = None, allow_buckets: tuple[str, ...] | list[str] = (),
            approved: bool = False, grant_path: str | None = None, bundles: Any = None,
            plugin_dirs: dict[str, str] | None = None, plugin_contracts: dict[str, str] | None = None,
            skill_commands: dict[str, str] | None = None,
            granted_permissions: Any = None, reenter_steps: Any = None,
            resume_from: Any = None) -> dict:
    """Run every step of a fresh closure plan in order; stop at the first failure.

    The plan is first diffed against the current runtime with core port-plan-stale.
    A stale plan is refused so callers re-dispatch with refreshed_plan instead.
    core_op steps run directly (read) or with per-bucket consent (write: bucket in
    allow_buckets + approve=True + capability grant accepted by core cap-check).
    Plugin steps are resolved against the installed provider store, checked against
    the sandbox manifest identity and bundle contract gate, and executed in the real
    plugin sandbox only when approve=True. Skill steps run only through a declared,
    enabled nf-external-command/1 manifest mapped by skill_commands (STEP -> command id),
    with approve=True, stdin/stdout schema checks and an external-command run record.
    resume_from may be a saved nf-port-plan-exec/1 result (or its JSON envelope): when its
    plan_digest and requests_digest match, steps already recorded ok=true are skipped and
    the failed/remaining steps run; otherwise the resume is refused without executing.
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
    plugin_dirs = plugin_dirs or {}
    plugin_contracts = plugin_contracts or {}
    skill_commands = skill_commands or {}
    unknown_steps = sorted((set(plugin_dirs) | set(plugin_contracts)) - set(step_ids))
    if unknown_steps:
        _refuse("NF-E-003", "plugin mapping references unknown step id(s): %s" % ", ".join(unknown_steps))
    bad_skill_steps = sorted(set(skill_commands) - set(step_ids))
    if bad_skill_steps:
        _refuse("NF-E-003", "--skill-command references unknown step id(s): %s" % ", ".join(bad_skill_steps))
    requests_digest = hashlib.sha256(canonical_bytes(requests)).hexdigest()
    completed: set[str] = set()
    if resume_from is not None:
        completed = _resume_completed(resume_from, plan, steps, requests_digest)

    plugin_steps = [s for s in steps if s.get("kind") == "plugin" or str(s.get("provider_id") or "").startswith(PLUGIN_PREFIX)]
    skill_steps = [s for s in steps if s.get("kind") == "skill" or str(s.get("provider_id") or "").startswith("skill:")]
    plugin_providers: dict[str, dict] = {}
    data_root: Path | None = None
    if plugin_steps:
        plugin_providers, data_root = _prepare_plugins(plugin_steps, root, bundles, granted_permissions)
    if skill_steps and data_root is None:
        data_root = _data_root(root)

    probe: dict[str, Any] = {"previous": plan}
    if root:
        probe["root"] = root
    probe_providers: Any = providers
    if plugin_providers:
        base = list(providers) if isinstance(providers, list) else []
        ids = set(plugin_providers)
        base = [p for p in base if not (isinstance(p, dict) and p.get("id") in ids)]
        probe_providers = base + [plugin_providers[k] for k in sorted(plugin_providers)]
    if probe_providers is not None:
        probe["providers"] = probe_providers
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
    prepared: list[dict] = []
    for step in steps:
        sid = step["step"]
        pid = step.get("provider_id") or ""
        kind = step.get("kind")
        if kind == "skill" or (isinstance(pid, str) and pid.startswith("skill:")):
            cid = skill_commands.get(sid)
            if not cid:
                _refuse("NF-PTR-022", "skill step %s needs --skill-command %s=COMMAND_ID (declared nf-external-command manifest under the data root)" % (sid, sid),
                        "在数据根声明并 enable 外部命令后，用 --skill-command 映射该步骤")
            from . import external_command as extc
            root_res = data_root or _data_root(root)
            try:
                norm, _mpath = extc.load_manifest(root_res, cid)
                eff = extc.effective_state(root_res, norm)
            except Exception as exc:  # noqa: BLE001 - invalid manifest is a plan-exec refusal
                _refuse("NF-PTR-022", "skill step %s command %s is not usable: %s" % (sid, cid, exc),
                        "声明合法的 nf-external-command/1 清单并 enable")
            if not eff.get("enabled"):
                _refuse("NF-PTR-022", "skill step %s external command %s is not enabled (enable_status=%s)" % (sid, cid, eff.get("enable_status")),
                        "nf external-command enable --id %s --by <who> --reason <why> --confirm" % cid)
            request = requests.get(sid)
            stdin_errs = extc._schema_errors(norm["stdin_schema"], request)
            if stdin_errs:
                _refuse("NF-PTR-022", "skill step %s request does not match command stdin_schema: %s" % (sid, stdin_errs[0]["message"]))
            prepared.append({"sid": sid, "pid": pid, "kind": "skill", "op": None, "bucket": None,
                             "request": request, "skill": {"command_id": cid, "root": root_res}})
            continue
        if kind == "plugin" or (isinstance(pid, str) and pid.startswith(PLUGIN_PREFIX)):
            prov = plugin_providers.get(pid)
            if prov is None:
                _refuse("NF-PTR-022", "plugin provider %s missing for step %s" % (pid, sid))
            meta = _prepare_plugin_step(step, prov, plugin_dirs, plugin_contracts, bundles)
            meta["sandbox_root"] = data_root
            prepared.append({"sid": sid, "pid": pid, "kind": "plugin", "op": None, "bucket": None,
                             "request": requests.get(sid), "plugin": meta})
            continue
        if kind != "core_op" or not isinstance(pid, str) or not pid.startswith("core_op:"):
            _refuse("NF-PTR-022", "plan-exec only executes core_op, plugin and skill steps; step %s provider %s refused" % (sid, pid),
                    "未知 provider kind；见 limitations")
        op = pid[len("core_op:"):]
        if not op or op.startswith("port-"):
            _refuse("NF-PTR-022", "plan-exec cannot execute port op %s (step %s)" % (op, sid))
        entry = find_entry(registry, op)
        if entry is None:
            _refuse("NF-PTR-022", "unknown core op %s (step %s)" % (op, sid))
        cls = _classify(entry)
        if cls is None:
            _refuse("NF-PTR-022", "op %s has unsupported side-effect classification (step %s)" % (op, sid))
        ckind, bucket = cls
        request = requests.get(sid)
        if not isinstance(request, dict):
            _refuse("NF-PTR-020", "request for %s must be an object" % sid)
        issues = validate_request(registry, op, request)
        if issues:
            _refuse("NF-E-003", format_issues(op, issues))
        prepared.append({"sid": sid, "pid": pid, "kind": "core", "op": op, "bucket": bucket,
                         "request": request, "write": ckind == "write"})

    plugin_sids = [p["sid"] for p in prepared if p["kind"] == "plugin"]
    reenter: list[str] = []
    for raw in reenter_steps or []:
        if not isinstance(raw, str) or not raw:
            _refuse("NF-E-003", "--reenter-asset expects a step id")
        if raw not in reenter:
            reenter.append(raw)
    bad_reenter = [sid for sid in reenter if sid not in plugin_sids]
    if bad_reenter:
        _refuse("NF-E-003", "--reenter-asset only accepts plugin step ids; got %s (plugin steps: %s)"
                % (", ".join(bad_reenter), ", ".join(plugin_sids) or "none"))
    pending = [p for p in prepared if p["sid"] not in completed]
    plugin_pending = [p["sid"] for p in pending if p["kind"] == "plugin"]
    if plugin_pending and not approved:
        _refuse("NF-E-003", "plan has plugin steps (%s) that execute plugin code; pass --approve" % ", ".join(plugin_pending),
                "确认步骤与插件目录后加 --approve 表示本次同意在沙箱执行")
    skill_pending = [p["sid"] for p in pending if p["kind"] == "skill"]
    if skill_pending and not approved:
        _refuse("NF-E-003", "plan has skill steps (%s) that run declared external commands; pass --approve" % ", ".join(skill_pending),
                "确认 skill 命令与输入后加 --approve 表示本次同意执行")
    allowed = set(allow_buckets or ())
    unknown = sorted(allowed - WRITE_BUCKETS)
    if unknown:
        _refuse("NF-E-003", "unknown capability bucket(s): %s" % ", ".join(unknown),
                "可写桶：%s" % ", ".join(sorted(WRITE_BUCKETS)))
    reenter_pending = any(sid not in completed for sid in reenter)
    needed = sorted({p["bucket"] for p in pending if p["kind"] == "core" and p.get("write") and p["bucket"]}
                    | ({"edit"} if reenter_pending else set()))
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
    reentries: list[dict] = []
    skipped: list[str] = []
    stopped_at: str | None = None
    ok_all = True
    for item in prepared:
        sid = item["sid"]
        if sid in completed:
            skipped.append(sid)
            continue
        if not ok_all:
            remaining.append(sid)
            continue
        if item["kind"] == "skill":
            from . import external_command as extc
            meta = item["skill"]
            try:
                record = extc.run_command(meta["root"], meta["command_id"], stdin_value=item["request"],
                                          path_args=[], confirm=True, reason="plan-exec skill step " + sid,
                                          by="nf-plan-exec")
                ok = record.get("ok") is True and record.get("status") == "succeeded"
                error = None if ok else {"code": "skill_failed", "message": "external command status=%s" % record.get("status")}
                row = {"step": sid, "provider_id": item["pid"], "op": "skill:" + meta["command_id"],
                       "ok": ok, "result": record, "error": error}
            except Exception as exc:  # noqa: BLE001 - recorded per step, execution stops
                rec = getattr(exc, "result", None)
                ok = False
                error = {"code": str(getattr(exc, "code", None) or type(exc).__name__), "message": str(exc)}
                row = {"step": sid, "provider_id": item["pid"], "op": "skill:" + meta["command_id"],
                       "ok": False, "result": rec if isinstance(rec, dict) else None, "error": error}
            results.append(row)
            if not ok:
                ok_all = False
                stopped_at = sid
            continue
        if item["kind"] == "plugin":
            from . import plugin_sandbox
            meta = item["plugin"]
            record = plugin_sandbox.run_plugin(meta["plugin_dir"], item["request"], consent=True,
                                               root=str(meta["sandbox_root"]) if meta["sandbox_root"] else None)
            ok = record.get("status") == "ok"
            error = None
            if not ok:
                rec_err = record.get("error")
                error = rec_err if isinstance(rec_err, dict) else {"code": "plugin_failed", "phase": "run",
                                                                  "message": str(record.get("status"))}
            if ok and sid in reenter:
                from . import plugin_port_asset
                try:
                    asset = plugin_port_asset.candidate_from_record(meta["manifest"], record, meta["contract"])
                    prop = core.call("asset-ledger-propose", {"root": str(meta["sandbox_root"]), "asset": asset})
                    prop_ok = bool(prop.get("ok"))
                    reentries.append({"step": sid, "ok": prop_ok, "asset_id": asset.get("id"),
                                      "result": prop.get("result"),
                                      "error": None if prop_ok else prop.get("error")})
                    if not prop_ok:
                        ok = False
                        error = prop.get("error")
                except Exception as exc:  # noqa: BLE001 - candidate build failure is recorded, not hidden
                    reentries.append({"step": sid, "ok": False, "asset_id": None, "result": None,
                                      "error": {"code": "candidate_failed", "message": str(exc)}})
                    ok = False
                    error = {"code": "candidate_failed", "message": str(exc)}
            row = {"step": sid, "provider_id": item["pid"], "op": "plugin:" + meta["plugin_id"],
                   "ok": ok, "result": record, "error": error}
        else:
            env = core.call(item["op"], item["request"])
            ok = bool(env.get("ok"))
            row = {"step": sid, "provider_id": item["pid"], "op": item["op"], "ok": ok,
                   "result": env.get("result"), "error": None if ok else env.get("error")}
        results.append(row)
        if not ok:
            ok_all = False
            stopped_at = sid
    done_ids = set(completed)
    for row in results:
        if row.get("ok") is True:
            done_ids.add(row["step"])
    completed_out = [sid for sid in step_ids if sid in done_ids]
    return {"schema": EXEC_SCHEMA, "ok": ok_all,
            "goal": plan.get("goal") if isinstance(plan.get("goal"), str) else None,
            "plan_digest": plan.get("plan_digest") if isinstance(plan.get("plan_digest"), str) else None,
            "executed": len(results), "results": results, "remaining": remaining,
            "stopped_at": stopped_at, "reentries": reentries,
            "resumed": resume_from is not None, "skipped": skipped, "requests_digest": requests_digest,
            "completed": completed_out}


def _resume_completed(doc: Any, plan: dict, steps: list, requests_digest: str) -> set[str]:
    """Validate a saved plan-exec result for --resume-from and return the ok=true step ids."""
    if isinstance(doc, dict) and doc.get("schema") != EXEC_SCHEMA and isinstance(doc.get("result"), dict):
        doc = doc["result"]
    if not isinstance(doc, dict) or doc.get("schema") != EXEC_SCHEMA:
        _refuse("NF-PTR-020", "--resume-from needs a saved nf-port-plan-exec/1 result (or its JSON envelope)")
    plan_digest = plan.get("plan_digest")
    if not isinstance(plan_digest, str) or doc.get("plan_digest") != plan_digest:
        _refuse("NF-PTR-022", "--resume-from result plan_digest does not match this plan; refusing to resume",
                "用同一份 plan 的 plan-exec 结果续跑；计划变化后请重新规划")
    prev_digest = doc.get("requests_digest")
    if not isinstance(prev_digest, str) or prev_digest != requests_digest:
        _refuse("NF-PTR-022", "--resume-from result requests digest does not match the current requests (or is missing)",
                "请求变化后不能跳过旧步骤；用相同请求重跑，或去掉 --resume-from 重新执行")
    rows = doc.get("results")
    if not isinstance(rows, list):
        _refuse("NF-PTR-020", "--resume-from result has no results array")
    by_step = {s["step"]: s for s in steps}
    completed: set[str] = set()
    recorded = doc.get("completed")
    if recorded is not None:
        if not isinstance(recorded, list):
            _refuse("NF-PTR-020", "--resume-from completed must be an array of step ids")
        for sid in recorded:
            if not isinstance(sid, str) or sid not in by_step:
                _refuse("NF-PTR-022", "--resume-from completed references unknown plan step %r" % (sid,))
            completed.add(sid)
    for row in rows:
        if not isinstance(row, dict):
            _refuse("NF-PTR-020", "--resume-from results rows must be objects")
        sid = row.get("step")
        if sid not in by_step:
            _refuse("NF-PTR-022", "--resume-from references unknown plan step %r" % (sid,))
        if row.get("ok") is True:
            if row.get("provider_id") != by_step[sid].get("provider_id"):
                _refuse("NF-PTR-022", "--resume-from step %s provider_id differs from this plan's step" % sid)
            completed.add(sid)
    return completed
