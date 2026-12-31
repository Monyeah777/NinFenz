#!/usr/bin/env python
"""Structural conformance report for the NF Port Graph contract layer.

This verifies coverage and schema consistency only. It is NOT a claim that the
full product acceptance gates (actual execution, reentry loop, UI wiring) pass.

Usage: python scripts/nf_port_conformance.py --write|--check
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))
from core import atomic_write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "app" / "cli", ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

try:
    from nf_app.canonical import canonical_bytes  # noqa: E402
except ImportError:
    print("✗ 缺 app/cli/nf_app（修复指引：恢复 app/cli 控制面或检查 PYTHONPATH 后重跑）", file=sys.stderr)
    raise SystemExit(2)
import nf_port_catalog  # noqa: E402

try:
    from jsonschema import Draft202012Validator  # noqa: E402
except ImportError:
    print("✗ 缺 jsonschema（修复指引：pip install -r .github/requirements-ci.txt 后重跑）", file=sys.stderr)
    raise SystemExit(2)

OUT = ROOT / "app" / "port-conformance-report.json"
SCHEMA = "nf-port-conformance-report/1"


def sha(v):
    return hashlib.sha256(canonical_bytes(v)).hexdigest()


def build():
    reg = json.loads((ROOT / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    cat = json.loads((ROOT / "app" / "port-capability-catalog.json").read_text(encoding="utf-8"))
    checks = []

    def add(cid, ok, detail, required=True):
        checks.append({"id": cid, "ok": bool(ok), "required": required, "detail": detail})

    body = {k: v for k, v in reg.items() if k != "registry_digest"}
    add("registry-digest", hashlib.sha256(canonical_bytes(body)).hexdigest() == reg.get("registry_digest"), "registry_digest recomputed from registry body")
    fresh = nf_port_catalog.build()
    add("catalog-current", fresh == cat, "generated catalog equals nf_port_catalog.build()")
    names = {e["name"] for e in reg["entries"]}
    prov = cat["providers"]
    cts = cat["contracts"]
    ids = {c["id"] for c in cts}
    add("all-capabilities-have-provider", len(prov) == len(names) and {p["adapter"]["registry_name"] for p in prov} == names, "%d capabilities ↔ %d providers" % (len(names), len(prov)))
    add("all-providers-have-in-out", all(len(p.get("provides", [])) >= 1 and len(p.get("requires", [])) >= 1 for p in prov), "each provider declares provides and requires")
    expected_cts = 2 * len(names) + len(nf_port_catalog.LEGACY_ASSET_CONTRACTS) + len(nf_port_catalog.SEMANTIC_BASE_CONTRACTS)
    add("contract-counts-match-registry", len(prov) == len(names) and len(cts) == expected_cts, "%d op contracts + 10 legacy asset contracts + 17 semantic base contracts" % (2 * len(names)))
    dangles = [(p["id"], x["contract"]) for p in prov for x in p.get("provides", []) + p.get("requires", []) if x.get("contract") not in ids]
    add("all-provider-contract-refs-resolve", not dangles, "unresolved refs=%d" % len(dangles))
    vc = Draft202012Validator(json.loads((ROOT / "app" / "schema" / "port" / "nf-port-contract.schema.json").read_text(encoding="utf-8")))
    vp = Draft202012Validator(json.loads((ROOT / "app" / "schema" / "port" / "nf-port-provider.schema.json").read_text(encoding="utf-8")))
    badc = sum(1 for c in cts if any(True for _ in vc.iter_errors(c)))
    badp = sum(1 for p in prov if any(True for _ in vp.iter_errors(p)))
    add("contracts-validate-against-port-contract-schema", badc == 0, "invalid contracts=%d" % badc)
    add("providers-validate-against-provider-schema", badp == 0, "invalid providers=%d" % badp)
    legacy = {"nf.asset.legacy.text@1", "nf.asset.legacy.file@1", "nf.asset.legacy.image@1", "nf.asset.legacy.fragment@1", "nf.asset.legacy.quote@1", "nf.asset.legacy.iade-report@1", "nf.asset.legacy.iade-pack@1", "nf.asset.legacy.iade-pipeline@1", "nf.asset.legacy.iade-template@1", "nf.asset.legacy.iade-evidence-set@1"}
    add("legacy-asset-contracts-present", legacy <= ids, "legacy asset contracts present=%d/10" % len(legacy & ids))
    dep = [p for p in prov if p.get("availability") == "unavailable"]
    add("deprecated-capability-is-not-available", len(dep) == 1, "unavailable providers=%d" % len(dep))

    tpl = json.loads((ROOT / "app" / "schema" / "production-template" / "nf-production-template.schema.json").read_text(encoding="utf-8"))
    add("production-template-slot-contract-supported", "contract" in tpl.get("$defs", {}).get("slot", {}).get("properties", {}), "slot.contract exists; legacy type retained")
    pb = json.loads((ROOT / "app" / "schema" / "plugin_lifecycle" / "nf-plugin-bundle.schema.json").read_text(encoding="utf-8"))
    add("plugin-bundle-ports-supported", "ports" in pb.get("properties", {}), "optional plugin ports declared")
    gv = json.loads((ROOT / "app" / "schema" / "nf-pipeline-graph-v2.schema.json").read_text(encoding="utf-8"))
    gn = gv.get("$defs", {}).get("node", {}).get("properties", {})
    add("graph-v2-port-overlay-supported", "provider_ref" in gn and "port_contracts" in gn, "optional provider_ref + port_contracts on existing nf-pipeline-graph/2")
    for op in ("port-route", "port-plan", "port-graph-check", "port-stale-diff", "template-port-requirements", "template-port-plan", "order-port-plan", "order-batch-port-plan", "port-plan-stale", "port-call", "port-plan-call", "asset-ledger-list", "asset-ledger-verify", "asset-ledger-propose", "asset-ledger-import", "asset-ledger-reenter", "asset-ledger-review", "asset-ledger-promote", "asset-ledger-deprecate", "asset-ledger-mark-stale", "asset-ledger-refresh", "port-invoke", "port-run", "port-export", "port-audit", "port-pack", "port-import", "port-evidence", "port-ccos", "port-trust"):
        add("registered-op-" + op, op in names, "present in capability registry")
    cli_src = (ROOT / "app" / "cli" / "nf_app" / "cli.py").read_text(encoding="utf-8")
    order_src = (ROOT / "app" / "cli" / "nf_app" / "commands" / "order_cmd.py").read_text(encoding="utf-8")
    add("post-run-reentry-opt-in-wired", "--reenter-asset" in cli_src and "reenter_contract" in order_src and "asset-ledger-reenter" in order_src, "order run exposes explicit --reenter-asset and creates a candidate after a recorded run")
    tpl_src = (ROOT / "app" / "cli" / "nf_app" / "production_template.py").read_text(encoding="utf-8")
    add("template-capture-preserves-slot-contract", 'row["contract"] = inp["contract"]' in tpl_src, "save_template copies an explicitly declared input contract into the template slot")
    add("order-reenter-from-order-wired", "--reenter-from-order" in cli_src and "reenter_from_order" in order_src, "order run can derive the unique input contract from the order itself")
    sandbox_src = (ROOT / "app" / "cli" / "nf_app" / "plugin_sandbox.py").read_text(encoding="utf-8")
    plugin_runtime_ok = all(x in sandbox_src for x in ("contract_gate", "--route-plan", "--reenter-asset")) and (ROOT / "app" / "cli" / "nf_app" / "plugin_port_invoke.py").is_file() and (ROOT / "app" / "cli" / "nf_app" / "plugin_port_asset.py").is_file()
    add("plugin-port-runtime-gated", plugin_runtime_ok, "sandbox requires a declared/chosen contract gate and can opt-in reenter plugin results as candidates")
    expected_buckets = {"port-invoke": "edit", "port-run": "run", "port-export": "export", "port-audit": "audit", "port-pack": "pack", "port-import": "import", "port-evidence": "evidence", "port-ccos": "ccos", "port-trust": "trust"}
    protocol = json.loads((ROOT / "protocol" / "capabilities.json").read_text(encoding="utf-8"))
    buckets = protocol.get("capabilities", {})
    entry_by_name = {e["name"]: e for e in reg.get("entries", [])}
    read_hint = (entry_by_name.get("port-call", {}).get("annotations") or {}).get("readOnlyHint") is True
    write_hints = all((entry_by_name.get(n, {}).get("annotations") or {}).get("readOnlyHint") is False for n in expected_buckets)
    bucket_ok = read_hint and write_hints and all(buckets.get(op) == bucket and op in names for op, bucket in expected_buckets.items())
    add("port-execution-bucket-boundaries", bucket_ok, "port-call read-only; port-invoke/run/export/audit/pack/import/evidence/ccos/trust each map to their own capability bucket")
    wrapper_plan_ok = all("plan" in ((entry_by_name.get(n, {}).get("input_schema") or {}).get("properties") or {}) and "requests" in ((entry_by_name.get(n, {}).get("input_schema") or {}).get("properties") or {}) for n in expected_buckets)
    port_ops_src = (ROOT / "app" / "core" / "src" / "port_ops.rs").read_text(encoding="utf-8")
    add("write-plan-mode-wired", wrapper_plan_ok and "fn invoke_plan_in_bucket" in port_ops_src, "all 9 write port wrappers accept same-bucket plan+requests mode")
    stale_schema_src = (ROOT / "app" / "schema" / "port" / "nf-port-plan-stale-diff.schema.json").read_text(encoding="utf-8")
    add("plan-stale-emits-refreshed-plan", '"refreshed_plan"' in port_ops_src and '"refreshed_plan"' in stale_schema_src, "port-plan-stale returns the recomputed same-identity plan so callers can re-dispatch without recomputing")
    dev_cmd_src = (ROOT / "app" / "cli" / "nf_app" / "commands" / "dev_cmd.py").read_text(encoding="utf-8")
    plan_exec_src = (ROOT / "app" / "cli" / "nf_app" / "port_plan_exec.py").read_text(encoding="utf-8")
    add("mixed-bucket-plan-exec-wired", "def cmd_plan_exec" in dev_cmd_src and '"plan-exec"' in cli_src and "--allow-bucket" in cli_src and "def execute" in plan_exec_src and "port-plan-stale" in plan_exec_src and "cap-check" in plan_exec_src, "nf dev plan-exec runs closure plans step by step; write steps need per-bucket --allow-bucket, --approve and a capability grant; stale/plugin/skill steps are refused")
    add("closure-plugin-step-exec-wired", "plugin_sandbox.run_plugin" in plan_exec_src and "installed_providers" in plan_exec_src and "contract_gate" in plan_exec_src and "--plugin-dir" in cli_src, "nf dev plan-exec executes closure-plan plugin steps in the real sandbox after installed-provider, manifest-identity, contract-gate and --approve checks")
    sweep_src = (ROOT / "app" / "cli" / "nf_app" / "port_plan_sweep.py").read_text(encoding="utf-8")
    add("plan-sweep-wired", "def cmd_plan_sweep" in dev_cmd_src and '"plan-sweep"' in cli_src and "def sweep" in sweep_src and "port-plan-stale" in sweep_src and "PLAN_INPUT_KEYS" in sweep_src and '"--inputs"' in cli_src and "template" in sweep_src and "order" in sweep_src and "batch" in sweep_src and "sweep_repeat" in sweep_src and "nf-port-plan-sweep-batch/1" in sweep_src and '"--repeat"' in cli_src and "interrupted" in sweep_src, "nf dev plan-sweep scans saved closure plans read-only and reports stale plans with refreshed_plan (one-shot scheduler pass, no daemon)")
    add("plan-refresh-wired", "def refresh(" in sweep_src and "nf-port-plan-refresh/1" in sweep_src and "def cmd_plan_refresh" in dev_cmd_src and '"plan-refresh"' in cli_src and '"--approve"' in cli_src and '"--out"' in cli_src, "nf dev plan-refresh materializes refreshed_plan files for stale entries with explicit --approve and refuses to overwrite existing files")
    add("plan-stale-cache-wired", "nf-port-plan-stale-cache/1" in sweep_src and "--cache" in cli_src and "runtime_fingerprint" in sweep_src and "load_cache" in sweep_src and "save_cache" in sweep_src, "nf dev plan-sweep/plan-refresh take an opt-in --cache FILE keyed by probe+runtime (core binary + accepted/canonical ledger) so repeated or polling sweeps reuse stale diffs and recompute when runtime state changes")
    watch_path = ROOT / "app" / "cli" / "nf_app" / "port_plan_watch.py"
    watch_src = watch_path.read_text(encoding="utf-8") if watch_path.is_file() else ""
    add("plan-watch-daemon-wired", "nf-port-plan-watch/1" in watch_src and "DETACHED_PROCESS" in watch_src and "def run_worker" in watch_src and "def status" in watch_src and "def stop" in watch_src and '"plan-watch"' in cli_src and "cmd_plan_watch_start" in dev_cmd_src and "skip_existing" in sweep_src, "nf dev plan-watch start launches a detached background watcher with interval/cycles, state/log/cache under --state and flag-based stop; --approve+--out materializes refreshed plans without overwriting existing files")
    add("plan-watch-execute-runtime-config-wired", "def _runtime_args" in watch_src and "skill_commands" in watch_src and "plugin_dirs" in watch_src and "granted_permissions" in watch_src and "runtime.json" in watch_src, "plan-watch --execute reads an optional per-plan <stem>.runtime.json (plugin dirs/contracts, skill command mappings, bundles, granted permissions) and feeds it to port_plan_exec with the same --approve/bucket/grant gates; the runtime config is part of the execution dedup digest")
    add("plan-watch-reenter-wired", "reenter_steps" in watch_src and '"reenter"' in watch_src, "plan-watch runtime.json can list reenter step ids; the watcher passes them to port_plan_exec so plugin results become candidate assets only with --allow-bucket edit and the start process capability grant")
    add("plan-watch-retry-wired", "retry_failed" in watch_src and "resume_from" in watch_src and "executions" in watch_src and "retry_failed must be a non-negative integer" in watch_src, "plan-watch runtime.json retry_failed gives a failed execution extra attempts; the watcher resumes from the saved nf-port-plan-exec result so completed steps are skipped, and stops retrying once the budget is spent or no result was saved")
    add("plan-watch-task-wired", "def task_descriptor" in watch_src and "def write_launcher" in watch_src and "def apply_task" in watch_src and "schtasks" in watch_src and "crontab" in watch_src and '"cmd.exe"' in watch_src and "--once" in cli_src and "--write" in cli_src and "--apply" in cli_src, "nf dev plan-watch task builds an OS scheduled-task descriptor (launcher script + schtasks on Windows / crontab on POSIX; --apply registers it) whose trigger runs plan-watch run --state DIR --once and preserves execution dedup memory across triggers")
    add("plan-watch-task-remove-wired", "def remove_task" in watch_src and "def load_task_descriptor" in watch_src and "--remove" in cli_src and "platform = platform or" in watch_src, "plan-watch task --remove deletes the saved OS task via schtasks /Delete or removes the crontab marker block, reports already_absent for missing tasks, and the platform override lets the POSIX cron descriptor/merge logic be tested on Windows")
    add("plan-watch-autostart-wired", "ONLOGON" in watch_src and "@reboot" in watch_src and "startup-folder" in watch_src and "--forever" in cli_src and "forever: bool = False" in watch_src, "plan-watch task --unit logon (Windows ONLOGON) / startup (Windows Startup folder script, no elevation) / boot (POSIX @reboot) runs plan-watch run --forever as a user-level autostart worker; periodic triggers still run --once")
    add("plan-watch-execute-wired", "--execute" in cli_src and "--requests-dir" in cli_src and "execution_keys" in watch_src and "def _execute_stale_entries" in watch_src and "requests_dir" in watch_src and "cmd_plan_watch_start" in dev_cmd_src, "nf dev plan-watch start --execute refreshes stale plans and executes each refreshed plan at most once per (refreshed plan + requests) digest with per-bucket --allow-bucket and capability grant consent, recording results/errors under <state>/executions for manual --resume-from retry")
    plan_exec_schema_src = (ROOT / "app" / "schema" / "port" / "nf-port-plan-exec.schema.json").read_text(encoding="utf-8")
    add("plan-exec-plugin-reentry-wired", "candidate_from_record" in plan_exec_src and "asset-ledger-propose" in plan_exec_src and "reentries" in plan_exec_schema_src and "--reenter-asset" in cli_src, "nf dev plan-exec --reenter-asset STEP turns ok plugin records into candidate assets under edit bucket consent")
    add("plan-exec-resume-wired", "--resume-from" in cli_src and "requests_digest" in plan_exec_src and "def _resume_completed" in plan_exec_src and "completed" in plan_exec_schema_src, "nf dev plan-exec --resume-from RESULT skips already-ok steps only when the saved plan_digest and requests digest match, so a stopped plan can be retried without re-running completed steps")
    add("plan-exec-skill-runtime-wired", "external_command" in plan_exec_src and "skill_commands" in plan_exec_src and "run_command" in plan_exec_src and "--skill-command" in cli_src and "needs --skill-command" in plan_exec_src, "nf dev plan-exec executes a skill step only via --skill-command STEP=COMMAND_ID mapping to a declared, enabled nf-external-command/1 manifest; stdin/stdout schema, timeout and run records come from that bridge and --approve is still required")
    asset_src = (ROOT / "app" / "core" / "src" / "asset_ledger.rs").read_text(encoding="utf-8")
    add("legacy-asset-ledger-adapters", all(t in asset_src for t in ("import_iade_home", "import_reflow_export", "import_desktop_ledger")) and '"desktop" =>' in port_ops_src, "legacy iade/reflow/desktop asset stores migrate into candidate records without auto-accept")
    provider_src = (ROOT / "app" / "cli" / "nf_app" / "plugin_port_provider.py").read_text(encoding="utf-8")
    add("installed-plugin-provider-discovery", "def installed_providers" in provider_src, "installed plugin store can be projected read-only into nf-port-provider/1 descriptors")
    plugin_cmd_src = (ROOT / "app" / "cli" / "nf_app" / "commands" / "plugin_lifecycle_cmd.py").read_text(encoding="utf-8")
    add("plugin-port-exec-wired", "plugin_lifecycle_cmd.cmd_port_exec" in cli_src and "def cmd_port_exec" in plugin_cmd_src and "plugin_sandbox.run_plugin" in plugin_cmd_src, "plugin-lifecycle port-exec routes installed providers, runs the sandbox and can opt into candidate reentry")
    meta_cmd_src = (ROOT / "app" / "cli" / "nf_app" / "commands" / "meta_cmd.py").read_text(encoding="utf-8")
    add("skill-pack-port-route-wired", "def cmd_skill_port_route" in meta_cmd_src and "skill-port-route" in cli_src, "exported skill packs expose nf-provider.json contracts+provider to core port-route")
    studio_page = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "PortGraphPage.xaml.cs"
    studio_page_src = studio_page.read_text(encoding="utf-8") if studio_page.is_file() else ""
    actions_path = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "PortGraphUiActions.cs"
    ui_actions_src = actions_path.read_text(encoding="utf-8") if actions_path.is_file() else ""
    studio_ui_src = studio_page_src + "\n" + ui_actions_src
    studio_nav_src = (ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "AppNavigation.cs").read_text(encoding="utf-8")
    add("studio-port-page-wired", "LedgerReview" in studio_ui_src and "LedgerVerify" in studio_ui_src and "PortGraphPage" in studio_nav_src, "Studio has a navigable Port Graph page over the shared read-only/confirmed-write service")
    add("studio-ui-json-free", all(tok not in studio_page_src for tok in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue")) and "PortGraphUiActions" in ui_actions_src, "the App-layer page keeps System.Text.Json out; file/JSON handling lives in NFStudio.App.Core.PortGraphUiActions")
    core_ops_src = (ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "CoreOps.g.cs").read_text(encoding="utf-8")
    service_src = (ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "PortGraphService.cs").read_text(encoding="utf-8")
    page_xaml_src = (ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "PortGraphPage.xaml").read_text(encoding="utf-8")
    wrapper_ops = ("invoke", "run", "export", "audit", "pack", "import", "evidence", "ccos", "trust")
    wrapper_methods = ("PortInvoke", "PortRun", "PortExport", "PortAudit", "PortPack", "PortImport", "PortEvidence", "PortCcos", "PortTrust")
    wrappers_ok = (all('op_port_%s = "port-%s"' % (n, n) in core_ops_src for n in wrapper_ops)
                   and all("CoreOps.op_port_%s" % n in service_src for n in wrapper_ops)
                   and all("%s(JsonObject request" % m in service_src for m in wrapper_methods)
                   and "ConfirmRequired()" in service_src and 'x:Name="ExecButton"' in page_xaml_src
                   and 'x:Name="BucketBox"' in page_xaml_src and "WritePlan" in ui_actions_src
                   and "ExecConfirmCheck.IsChecked == true" in studio_page_src)
    add("studio-port-write-wrappers-wired", wrappers_ok, "Studio exposes all 9 same-bucket write wrappers behind confirm and has a plan-execution UI with an explicit confirm checkbox")
    lifecycle_ok = (all(m in ui_actions_src for m in ("LedgerPromote", "LedgerDeprecate", "LedgerMarkStale", "LedgerRefresh"))
                    and "OnLifecycleClick" in studio_page_src and "LifecycleActionBox" in studio_page_src
                    and 'x:Name="LifecycleButton"' in page_xaml_src and 'x:Name="AssetIdBox"' in page_xaml_src
                    and "ConfirmCheck.IsChecked == true" in studio_page_src)
    add("studio-port-lifecycle-ui-wired", lifecycle_ok, "Studio exposes asset lifecycle actions (promote/deprecate/mark-stale/refresh) through the shared ledger ops behind the confirm checkbox")
    import_ok = ("LedgerImport" in ui_actions_src and "OnImportClick" in studio_page_src and "ImportSourceBox" in studio_page_src
                 and 'x:Name="ImportButton"' in page_xaml_src and 'x:Name="ImportRootBox"' in page_xaml_src
                 and "ConfirmCheck.IsChecked == true" in studio_page_src)
    add("studio-port-asset-import-ui-wired", import_ok, "Studio can import legacy iade/reflow/desktop asset ledgers through the shared asset-ledger-import op behind the confirm checkbox")
    reenter_ok = ("OnReenterClick" in studio_page_src and "LedgerReenter" in ui_actions_src and "ProvenancePathBox" in studio_page_src
                  and "ContentLenBox" in studio_page_src and 'x:Name="ReenterButton"' in page_xaml_src and 'x:Name="ReenterText"' in page_xaml_src
                  and "ConfirmCheck.IsChecked == true" in studio_page_src)
    add("studio-port-reenter-ui-wired", reenter_ok, "Studio reenters an nf-provenance/1 artifact as a candidate asset through the shared asset-ledger-reenter op behind the confirm checkbox")
    add("studio-port-ledger-browser-ui-wired", "AssetFilterBox" in studio_page_src and "AssetList" in studio_page_src and "RefreshAssets" in studio_page_src and "OnAssetSelected" in studio_page_src and 'x:Name="AssetFilterBox"' in page_xaml_src and 'x:Name="AssetList"' in page_xaml_src, "Studio browses ledger partitions (accepted/canonical/candidate/deprecated/rejected) and selecting a record fills the lifecycle asset id")
    add("studio-port-route-query-ui-wired", "OnRouteClick" in studio_page_src and "_vm.Route" in ui_actions_src and "RouteContractBox" in studio_page_src and "RouteAvailableBox" in studio_page_src and 'x:Name="RouteButton"' in page_xaml_src and 'x:Name="RouteWriteCheck"' in page_xaml_src, "Studio queries contract routability through the shared port-route op and shows routable/requirements/chosen/digest")
    add("studio-port-template-route-ui-wired", "OnTemplateClick" in studio_page_src and "_vm.TemplatePlan" in ui_actions_src and "TemplatePathBox" in studio_page_src and 'x:Name="TemplateButton"' in page_xaml_src and 'x:Name="TemplateText"' in page_xaml_src, "Studio routes a template file through the shared template-port-plan op and shows routable/legacy/plans/digest")
    add("studio-port-batch-route-ui-wired", "OnBatchClick" in studio_page_src and "_vm.OrderBatchPlan" in ui_actions_src and "BatchPathBox" in studio_page_src and "OrdersDirBox" in studio_page_src and 'x:Name="BatchButton"' in page_xaml_src and 'x:Name="BatchText"' in page_xaml_src, "Studio routes a batch plus its order JSON directory through the shared order-batch-port-plan op and shows routable/planned/legacy_orders/digest")
    add("studio-port-readonly-plan-exec-ui-wired", "OnReadPlanClick" in studio_page_src and "PlanCall" in ui_actions_src and 'x:Name="ReadPlanButton"' in page_xaml_src and 'x:Name="ReadPlanText"' in page_xaml_src, "Studio can execute a read-only closure plan through the shared port-plan-call op using the plan/requests path inputs")
    add("studio-port-stale-plan-ui-wired", "OnStalePlanClick" in studio_page_src and "PlanStale" in ui_actions_src and 'x:Name="StalePlanButton"' in page_xaml_src and 'x:Name="StalePlanText"' in page_xaml_src, "Studio can recompute a closure plan's staleness through the shared port-plan-stale op and show refreshed_plan digest")
    ui_actions_test_src = (ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests" / "AiControlPlaneContractsTests.cs").read_text(encoding="utf-8")
    add("studio-port-ui-actions-tested", "PortGraphUiActionsTests" in ui_actions_test_src and "new PortGraphUiActions(" in ui_actions_test_src, "Core behavior tests cover PortGraphUiActions confirm gating, plan execution, route parsing, failure and ledger/import formatting")
    add("studio-port-watch-status-ui-wired", "OnWatchStatusClick" in studio_page_src and "WatchStatus(" in ui_actions_src and 'x:Name="WatchStateBox"' in page_xaml_src and 'x:Name="WatchStatusButton"' in page_xaml_src and 'x:Name="WatchText"' in page_xaml_src, "Studio reads a plan-watch state directory (state.json) and shows watch status, pid, cycle counts, last stale/fresh and exec ok/failed")
    add("studio-port-closure-plan-ui-wired", "OnClosurePlanClick" in studio_page_src and "ClosurePlan(" in ui_actions_src and 'x:Name="GoalBox"' in page_xaml_src and 'x:Name="SeedsBox"' in page_xaml_src and 'x:Name="ClosurePlanButton"' in page_xaml_src and 'x:Name="ClosurePlanText"' in page_xaml_src, "Studio queries a closure plan from goal+seeds through the shared port-plan op and shows reachable/steps/missing/digest")
    add("studio-port-graph-check-ui-wired", "OnGraphCheckClick" in studio_page_src and "GraphCheck(" in ui_actions_src and 'x:Name="GraphPathBox"' in page_xaml_src and 'x:Name="GraphCheckButton"' in page_xaml_src and 'x:Name="GraphCheckText"' in page_xaml_src, "Studio runs port-graph-check over a graph JSON file and shows typed/routable/bindings/edges/issues/digest")
    add("studio-port-stale-diff-ui-wired", "OnStaleDiffClick" in studio_page_src and "StaleDiff(" in ui_actions_src and 'x:Name="PreviousCheckBox"' in page_xaml_src and 'x:Name="CurrentCheckBox"' in page_xaml_src and 'x:Name="StaleDiffButton"' in page_xaml_src and 'x:Name="StaleDiffText"' in page_xaml_src, "Studio diffs two graph-check reports through port-stale-diff and shows stale node ids")
    evidence_path = ROOT / "results" / "app" / "portgraph-ui-acceptance-2026-12-30.json"
    ui_evidence = {}
    if evidence_path.is_file():
        try:
            ui_evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        except ValueError:
            ui_evidence = {}
    add("studio-port-page-real-ui-evidence", ui_evidence.get("schema") == "nf-portgraph-ui-acceptance/1" and ui_evidence.get("navigation", {}).get("observed_page") == "Port Graph" and ui_evidence.get("observed", {}).get("ledger_verify_ok") is True and ui_evidence.get("observed", {}).get("read_only_plan_exec_ok") is True and ui_evidence.get("observed", {}).get("stale_plan_check_ok") is True and ui_evidence.get("observed", {}).get("ledger_browser_ok") is True and ui_evidence.get("observed", {}).get("route_query_ok") is True and ui_evidence.get("observed", {}).get("template_route_query_ok") is True and ui_evidence.get("observed", {}).get("reenter_ok") is True and ui_evidence.get("observed", {}).get("batch_route_query_ok") is True and ui_evidence.get("packaging", {}).get("msix_unsigned") is True, "recorded real WinUI session reached Port Graph with ledger status, a read-only plan-call execution and confirm gates; an unsigned MSIX was packaged from the Release x64 build")
    add(
        "studio-port-readonly-queries-real-ui-evidence",
        ui_evidence.get("observed", {}).get("closure_plan_query_ok") is True
        and ui_evidence.get("observed", {}).get("graph_check_query_ok") is True
        and ui_evidence.get("observed", {}).get("stale_diff_query_ok") is True
        and ui_evidence.get("observed", {}).get("watch_status_query_ok") is True,
        "recorded real WinUI session queried a closure plan, ran graph-check on a graph file and diffed two graph-check reports",
    )
    add("plan-watch-status-liveness-wired", "effective_status" in watch_src and "GetProcessById" in ui_actions_src and "alive=" in ui_actions_src, "plan-watch status and the Studio Port Graph page detect a dead worker (state says running/starting but the pid is gone) and report alive plus effective_status=dead instead of trusting state.json alone")
    add("watch-liveness-probe-fail-safe", "GetProcessById" in ui_actions_src and "catch (Exception) { alive = false; }" in ui_actions_src, "the Studio Port Graph watcher status read treats any PID lookup or exit-check exception as not alive (fail-safe), so a recycled or protected PID cannot break the watcher status read")
    ui_smoke_script = ROOT / "scripts" / "winui_portgraph_ui_smoke.ps1"
    ui_smoke_test = ROOT / "app" / "tests" / "test_windows_portgraph_ui_automation.py"
    ui_smoke_src = ui_smoke_script.read_text(encoding="utf-8") if ui_smoke_script.is_file() else ""
    ui_smoke_test_src = ui_smoke_test.read_text(encoding="utf-8") if ui_smoke_test.is_file() else ""
    add("windows-ui-automation-smoke-wired", bool(ui_smoke_src) and "UIAutomationClient" in ui_smoke_src and "ClosurePlanButton" in ui_smoke_src and "WatchStateBox" in ui_smoke_src and "StatusText" in ui_smoke_src and "StaleDiffButton" in ui_smoke_src and "RouteButton" in ui_smoke_src and "OrderIdBox" in ui_smoke_src and "TemplatePathBox" in ui_smoke_src and "ReadPlanButton" in ui_smoke_src and "BatchPathBox" in ui_smoke_src and "CandidatesHeader" in ui_smoke_src and "ImportRootBox" in ui_smoke_src and "import done:" in ui_smoke_src and "ReviewerBox" in ui_smoke_src and "AcceptButton" in ui_smoke_src and "review done: accept " in ui_smoke_src and "AssetIdBox" in ui_smoke_src and "ProvenancePathBox" in ui_smoke_src and "lifecycle done: promote " in ui_smoke_src and "reenter done: id=" in ui_smoke_src and "ExecConfirmCheck" in ui_smoke_src and "write plan: ok=true " in ui_smoke_src and "StalePlanButton" in ui_smoke_src and "plan stale check:" in ui_smoke_src and "RejectButton" in ui_smoke_src and "review done: reject " in ui_smoke_src and "ClosureWriteCheck" in ui_smoke_src and "RouteWriteCheck" in ui_smoke_src and "chosen=core_op:quantity-render" in ui_smoke_src and "AssetList" in ui_smoke_src and "LifecycleActionBox" in ui_smoke_src and "AssetFilterBox" in ui_smoke_src and "lifecycle done: deprecate " in ui_smoke_src and "assets (canonical): 1" in ui_smoke_src and "assets (deprecated): 1" in ui_smoke_src and "assets (candidate): 2" in ui_smoke_src and "assets (rejected): 1" in ui_smoke_src and "ImportSourceBox" in ui_smoke_src and "import done: source=reflow " in ui_smoke_src and "import done: source=desktop " in ui_smoke_src and "BucketBox" in ui_smoke_src and (("run plan did not execute after confirm retries" in ui_smoke_src) or ("Assert-ConfirmationCleared" in ui_smoke_src)) and "watch_live_status" in ui_smoke_src and "WatchStateDead" in ui_smoke_src and "watch_dead_status" in ui_smoke_src and "WatchStateReal" in ui_smoke_src and "watch_real_status" in ui_smoke_src and "lifecycle done: mark-stale " in ui_smoke_src and "lifecycle done: refresh " in ui_smoke_src and "write plan requires the confirm checkbox" in ui_smoke_src and "goal contract is required" in ui_smoke_src and "previous and current graph-check paths are required" in ui_smoke_src and "watch state directory is required" in ui_smoke_src and "select a candidate asset first" in ui_smoke_src and "graph file missing" in ui_smoke_src and "plan or requests file missing" in ui_smoke_src and "order file missing: " in ui_smoke_src and "Port Graph" in ui_smoke_src and "test_portgraph_page_real_winui_smoke" in ui_smoke_test_src, "an automated repository UI smoke launches the built Release WinUI app with a temp workspace data root and drives System.Windows.Automation through global search -> Port Graph, ledger status, closure-plan query, graph-check, stale-diff, contract/order/template/batch routing queries, read-only closure-plan execution, ledger list headers, an IADE legacy import real write after checking the confirm box (candidate list becomes 1) a candidate acceptance write after confirming (candidate list returns to 0, accepted list becomes 1), a lifecycle promote write (accepted list becomes 0) a provenance reentry write (candidate list becomes 1) a confirmed same-bucket write-plan execution (the edit-bucket quantity-render step executes and renders files to disk), a plan-stale check, a candidate rejection write (candidate list returns to 0), a write-enabled closure-plan query whose digest matches the write plan, a write-enabled route selecting quantity-render asset-list selection feeding the lifecycle promote, asset-partition browsing through the filter combo box (all five statuses, including candidate and rejected counts), a lifecycle deprecate write (canonical becomes 0, deprecated becomes 1), reflow/desktop legacy imports through the source combo box (re-importing reflow is skipped), a run-bucket write-plan execution (workbench-assemble-v2), a running-watcher status with a live PID (alive/effective), mark-stale and refresh lifecycle writes (freshness ends fresh) a running watcher with a dead PID (alive=false, effective=dead) and a real one-cycle plan-watch worker state read by the Studio watcher status (finished/pid/cycles/stale/fresh), plan-watch status, empty-input/missing-file error paths for the reader actions and confirm-gate refusals for write plan/lifecycle/import/reentry (skips when the Release exe, PowerShell or an interactive desktop is unavailable)")
    page_xaml = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "PortGraphPage.xaml"
    page_xaml_src = page_xaml.read_text(encoding="utf-8") if page_xaml.is_file() else ""
    page_control_ids = re.findall(r'<(?:Button|HyperlinkButton|CheckBox|ComboBox|TextBox|ListView)[^>]*x:Name="([A-Za-z0-9_]+)"', page_xaml_src)
    missing_controls = [cid for cid in page_control_ids if ('"%s"' % cid) not in ui_smoke_src]
    add("windows-ui-smoke-interactive-control-coverage", bool(page_control_ids) and not missing_controls, "every interactive control declared in PortGraphPage.xaml (Button/HyperlinkButton/CheckBox/ComboBox/TextBox/ListView x:Name) is referenced by the automated WinUI UIA smoke script; declared=%d missing=%s" % (len(page_control_ids), ",".join(missing_controls) or "-"))
    sem = int(cat.get("counts", {}).get("semantic", 0))
    add("semantic-bindings-present", sem > 0, "semantic contract count=%d" % sem, required=False)
    bindings_path = ROOT / "app" / "port-semantic-bindings.json"
    overlay_ok = True
    declared_bindings: dict = {}
    if bindings_path.is_file():
        try:
            bdoc = json.loads(bindings_path.read_text(encoding="utf-8"))
            if not isinstance(bdoc, dict) or bdoc.get("schema") != "nf-port-semantic-bindings/1" or not isinstance(bdoc.get("bindings"), dict):
                overlay_ok = False
            else:
                declared_bindings = bdoc["bindings"]
        except ValueError:
            overlay_ok = False
    else:
        overlay_ok = False
    _op_cts_for_bindings = [c for c in cts if str(c.get("id", "")).startswith("nf.op.")]
    op_typed = {c["id"]: c.get("implements") for c in _op_cts_for_bindings if c.get("implements")}
    add("semantic-binding-overlay-applied", overlay_ok and cat.get("semantic_bindings", {}).get("declared") == len(declared_bindings) and op_typed == {k: list(v) for k, v in declared_bindings.items()}, "explicit semantic binding overlay app/port-semantic-bindings.json declares %d op contract bindings and the catalog applies exactly those implements (no schema-similarity guesses)" % len(declared_bindings))
    op_contracts = [c for c in cts if str(c.get("id", "")).startswith("nf.op.")]
    typed_op_contracts = [c for c in op_contracts if c.get("implements")]
    add("all-capabilities-typed-in-semantic-domain", len(typed_op_contracts) == len(op_contracts), "op contracts with explicit semantic implements %d/%d; semantic base contracts=%d" % (len(typed_op_contracts), len(op_contracts), sem), required=False)

    req_checks = [c for c in checks if c["required"]]
    adv_checks = [c for c in checks if not c["required"]]
    doc = {
        "schema": SCHEMA,
        "scope": "structural port-contract coverage only; not full product acceptance",
        "registry_digest": reg.get("registry_digest"),
        "catalog_digest": cat.get("catalog_digest"),
        "counts": {"registry_entries": len(names), "providers": len(prov), "contracts": len(cts), "semantic_contracts": sem},
        "checks": checks,
        "summary": {"required_passed": sum(1 for c in req_checks if c["ok"]), "required_failed": sum(1 for c in req_checks if not c["ok"]), "advisory_open": [c["id"] for c in adv_checks if not c["ok"]]},
        "limitations": ["semantic typed coverage is partial: 17 base contracts + legacy implements/module labels; an explicit overlay app/port-semantic-bindings.json is validated and applied by catalog generation (currently declared=0), most core op contracts remain opaque", "core_op execution is available: port-call for read-only single steps, port-plan-call for read-only closure plans, and same-bucket port-* for edit/run/export/audit/pack/import/evidence/ccos/trust writes (single step or same-bucket closure plan); mixed-bucket write plans run only through the explicit nf dev plan-exec orchestrator with per-bucket --allow-bucket + --approve + capability grant; closure-plan plugin steps run only through the explicit nf dev plan-exec orchestrator with --plugin-dir STEP=DIR + --approve after installed-provider, sandbox manifest identity and contract-gate checks; installed plugin providers can be executed via nf plugin-lifecycle port-exec with explicit consent, exported skill packs are routable read-only via nf meta skill-port-route, and nf dev plan-exec executes a skill step only by mapping it to a declared, enabled nf-external-command/1 manifest (--skill-command STEP=COMMAND_ID) whose stdin/stdout schema, timeout and run record come from that bridge (no LLM-backed skill runtime and no automatic skill execution from the watcher); post-run reentry is an explicit opt-in (order run --reenter-asset and nf dev plan-exec --reenter-asset STEP for plugin steps, requiring edit bucket consent) producing candidate assets only, with no background listener; nf dev plan-exec --resume-from RESULT skips steps already ok=true only when the saved plan_digest and requests_digest match, so a stopped plan can be retried without re-running completed steps (no automatic retry daemon)", "asset freshness/deprecation changes require explicit port-plan-stale recomputation or a one-shot nf dev plan-sweep pass (read-only: closure plans directly, template/order/batch plans with --inputs; reports stale plans and refreshed_plan; nf dev plan-refresh --dir --out --approve materializes stale refreshed_plan files without overwriting existing files); --repeat N --interval S gives bounded foreground polling and --repeat 0 runs a continuous foreground watch loop until Ctrl+C (still no writes), an optional --cache FILE reuses stale diffs keyed by plan/inputs plus core binary and accepted/canonical ledger fingerprints (runtime changes recompute; without --cache sweeps stay read-only), an explicit nf dev plan-watch start launches a detached background watcher (periodic resweep, state/log/cache under --state, flag-based stop; --approve + --out materializes refreshed plans without overwriting existing files; an explicit --execute with --requests-dir, per-bucket --allow-bucket and the start process capability grant executes each refreshed stale plan at most once per (refreshed plan + requests) digest and records results/errors under <state>/executions for manual --resume-from retry), an explicit nf dev plan-watch task builds an OS scheduled-task descriptor (launcher script + schtasks on Windows / crontab on POSIX; --apply registers it; the Windows /TR runs the launcher via cmd.exe /c) whose trigger runs plan-watch run --state DIR --once per trigger, or with --unit logon (Windows ONLOGON) / startup (Windows Startup folder script, no elevation) / boot (POSIX @reboot) runs plan-watch run --forever as a user-level autostart worker, preserving execution dedup memory; the Startup folder script was created and removed on this machine, ONLOGON registration returned Access is denied without elevation (surfaced as NF-E-003, no task created), and the actual logon trigger is not exercised; no OS scheduled task is registered in CI (automated tests use an injected runner), while a one-minute Windows schtasks probe with a unique name was created, triggered the launcher, and was deleted and verified gone; plan-watch task --remove deletes the saved task (Windows CLI removal was verified against a unique registered task; crontab removal logic is covered with an injected runner); crontab registration is not exercised here and there is still no service registration; a per-plan <stem>.runtime.json can supply plugin dirs/contracts, skill command mappings, bundles, granted permissions, a reenter step list and a retry_failed budget so plugin/skill steps run, plugin results can be reentered as candidate assets through the same --approve/bucket/grant gates, and failed runs with a saved nf-port-plan-exec result retry via resume_from (skipping completed steps); the watcher does not execute fresh plans", "Studio UI has a read-only Port Graph page with contract, template and batch routing queries, closure planning (port-plan), graph-check (port-graph-check) and graph stale-diff (port-stale-diff) queries, a background plan-watch status query (reads <state>/state.json and additionally checks pid liveness: status/pid/alive/effective_status/cycles/last stale+fresh/exec counts), a ledger partition browser (accepted/canonical/candidate/deprecated/rejected), candidate-review UI, asset lifecycle actions (promote/deprecate/mark-stale/refresh), provenance reentry (asset-ledger-reenter), legacy asset import (iade/reflow/desktop), read-only closure-plan execution (port-plan-call), stale-plan recomputation (port-plan-stale) and same-bucket write-plan execution wired to shared core ops; the App-layer page keeps System.Text.Json out (file/JSON handling lives in NFStudio.App.Core.PortGraphUiActions), static labels use zh/en resources and inputs carry AutomationProperties names; an observed real WinUI session reached the page and read ledger status (manual CUA accessibility check), package_winui_msix.py produced an unsigned MSIX from the Release x64 build, and app/tests/test_windows_portgraph_ui_automation.py + scripts/winui_portgraph_ui_smoke.ps1 provide an automated System.Windows.Automation smoke (launch built Release app with a temp workspace data root, global search -> Port Graph, ledger status, closure-plan query, graph-check, stale-diff, contract/order/template/batch routing queries, read-only closure-plan execution, ledger list headers, an IADE legacy import real write after confirming (candidate list becomes 1), plan-watch status and the write-plan/lifecycle/import/reentry confirm-gate refusals; skips if Release exe/PowerShell/interactive desktop missing), but there is no signed-install acceptance and the smoke still needs a built desktop session in CI"],
    }
    doc["report_digest"] = sha(doc)
    return doc


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    a = ap.parse_args()
    doc = build()
    if a.check:
        if not OUT.is_file():
            print("port conformance report missing; run --write", file=sys.stderr); return 1
        if json.loads(OUT.read_text(encoding="utf-8")) != doc:
            print("port conformance report stale; run --write", file=sys.stderr); return 1
    else:
        atomic_write.write_text(OUT, json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    s = doc["summary"]
    print("port conformance: required %d passed / %d failed; advisory open=%s" % (s["required_passed"], s["required_failed"], ",".join(s["advisory_open"]) or "none"))
    return 0 if s["required_failed"] == 0 else 1


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
