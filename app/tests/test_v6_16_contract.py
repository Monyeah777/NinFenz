"""V6-16 能力快照/依赖锁契约静态核对：schema/公式/错误码/工具面/CLI/Studio/夹具/§10。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = ["nf-run-lock", "nf-run-lock-verify", "nf-run-lock-upgrades", "nf-run-lock-change", "nf-run-lock-catalog"]
READ_OPS = ["run-lock-build", "run-lock-verify", "run-lock-upgrades", "run-lock-apply-upgrades"]
WRITE_OPS = ["run-lock-change"]


def _load(name: str) -> dict:
    return json.loads((SCHEMA / (name + ".schema.json")).read_text(encoding="utf-8"))


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _resolve(root, ref):
    cur = root
    for part in ref[2:].split("/"):
        cur = cur[part]
    return cur


def _src(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


def test_lock_schema_model_required_fields_and_closed_objects():
    ids = set()
    for n in NAMES:
        s = _load(n)
        assert s["$schema"] == DRAFT and s["$id"] == "https://ninfenz.dev/app/schema/" + n + ".schema.json"
        assert s["$id"] not in ids
        ids.add(s["$id"])
        assert s["additionalProperties"] is False
        for node in _walk(s):
            if isinstance(node.get("$ref"), str):
                assert node["$ref"].startswith("#/"), node["$ref"]
                _resolve(s, node["$ref"])
    s = _load("nf-run-lock")
    props = s["properties"]
    assert set(s["required"]) == {"schema", "lock_digest", "packages", "capabilities", "tool", "sources"}
    assert props["schema"]["const"] == "nf-run-lock/1"
    pkg = s["$defs"]["package"]
    assert set(pkg["required"]) == {"kind", "id", "version", "digest"}
    assert set(pkg["properties"]["kind"]["enum"]) == {"pack", "module", "asset", "protocol"}
    assert pkg["properties"]["digest"]["$ref"] == "#/$defs/digest"
    caps = props["capabilities"]
    assert set(caps["required"]) == {"registry_digest", "used"}
    assert set(caps["properties"]["used"]["items"]["required"]) == {"name", "contract_digest"}
    tool = props["tool"]
    assert set(tool["required"]) == {"nf_app_core", "schema_set_digest"}
    # pack_set_lock 内嵌的是真实 nf-pack-set-lock/1（兼容视图，不是另起一套 schema）
    psl = s["$defs"]["pack_set_lock"]
    assert psl["properties"]["schema"]["const"] == "nf-pack-set-lock/1"
    assert {"root", "packs", "set_digest"} <= set(psl["required"])
    # 旧对象可选加法：run-state/order run_ref/repro bundel/recipe-card
    assert "lock_digest" in _load("nf-run-state")["properties"]["lock_digest"]["$ref"] or \
        _load("nf-run-state")["properties"]["lock_digest"]["$ref"] == "#/$defs/digest"
    order = _load("nf-production-order")
    assert "lock_digest" in order["$defs"]["run_ref"]["properties"]
    assert "lock_digest" not in order["$defs"]["run_ref"]["required"]
    bundle = _load("nf-repro-bundle")
    for k in ("lock_digest", "lock_ref"):
        assert k in bundle["properties"] and k not in bundle["required"]
    assert "lock_digest" in bundle["properties"]["run_ref"]["properties"]
    assert "lock_digest" in _load("nf-repro-rebuild")["properties"]
    assert "lock_digest" in _load("nf-recipe-card")["properties"]
    # 只读视图约束
    up = _load("nf-run-lock-upgrades")["properties"]
    assert up["advisory"]["const"] is True and up["changes_lock"]["const"] is False
    item = _load("nf-run-lock-upgrades")["properties"]["available_upgrades"]["items"]
    for k in ("kind", "id", "locked_version", "current_version", "current_digest", "semver_relation", "incompatible"):
        assert k in item["required"], k
    assert set(item["properties"]["semver_relation"]["enum"]) == {"major", "minor", "patch", "same", "unknown"}
    ch = _load("nf-run-lock-change")
    assert ch["properties"]["confirm"]["const"] is True
    assert ch["properties"]["change_revision"]["minimum"] == 2
    assert set(ch["properties"]["diff"]["required"]) == {"added", "removed", "changed", "capabilities_changed", "tool_changed"}


def test_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    expected = ["NF-LOCK-%03d" % i for i in list(range(1, 17)) + list(range(20, 29))]
    for code in expected:
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip()
    src = _src("app/core/src/run_lock.rs")
    used = set(re.findall(r"NF-LOCK-\d{3}", src))
    assert used <= set(by), sorted(used - set(by))
    for code in ("NF-LOCK-001", "NF-LOCK-002", "NF-LOCK-003", "NF-LOCK-004", "NF-LOCK-005", "NF-LOCK-006",
                 "NF-LOCK-007", "NF-LOCK-008", "NF-LOCK-009", "NF-LOCK-010", "NF-LOCK-011", "NF-LOCK-012",
                 "NF-LOCK-013", "NF-LOCK-014", "NF-LOCK-015", "NF-LOCK-016", "NF-LOCK-020", "NF-LOCK-021",
                 "NF-LOCK-022", "NF-LOCK-023", "NF-LOCK-024", "NF-LOCK-025", "NF-LOCK-026", "NF-LOCK-027", "NF-LOCK-028"):
        assert code in used, code
    assert "NF-LOCK-020" in _src("app/cli/nf_app/commands/lock_cmd.py")


def test_manifest_registry_mcp_agree_for_lock_ops():
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = {e["name"]: e for e in reg["entries"]}
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    mtools = {t["name"]: t for t in mcp["tools"]}
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert mcp["registry_digest"] == reg["registry_digest"] == tools["registry_digest"]
    for name in READ_OPS:
        assert ops[name]["side_effect"] == "none" and name not in caps
        e = entries[name]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True and mtools[name]["annotations"]["readOnlyHint"] is True
        assert e["surfaces"]["mcp"]["tool"] == name
    for name in WRITE_OPS:
        assert ops[name]["side_effect"] == "fs_write"
        e = entries[name]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
        assert caps[name] == "edit" and e["annotations"]["readOnlyHint"] is False
        assert mtools[name]["annotations"]["readOnlyHint"] is False
        # 写 op 的输入 schema 必须把 new_lock 标为 object（不能被文档推断成 string）
        assert e["input_schema"]["properties"]["new_lock"]["type"] == "object"
        assert "confirm" in e["input_schema"]["required"] and "reason" in e["input_schema"]["required"]
    build = entries["run-lock-build"]["input_schema"]["properties"]
    assert build["order"]["type"] == "object" and build["plan"]["type"] == "object"
    # MCP 写闸在 OpsRuntime：consent + capability 授权由 registry 驱动
    msrc = _src("desktop/src/core/mcp_ops.py")
    assert "params._meta.consent = true" in msrc and "cap-check" in msrc
    # 写 golden 真跑捕获（不是 input-shape 骨架）
    fx = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    ex = fx["examples"]["run-lock-change"]
    assert ex and "output" in ex[0] and not ex[0]["name"].endswith("-input-shape")


def test_fixtures_for_new_schemas():
    for n in NAMES:
        assert list((REPO / "app" / "fixtures" / "schema" / "valid" / n).glob("*.json")), n
        assert len(list((REPO / "app" / "fixtures" / "schema" / "invalid" / n).glob("*.json"))) >= 2, n
    exp = json.loads((REPO / "app" / "fixtures" / "schema" / "invalid" / "EXPECTED.json").read_text(encoding="utf-8"))["fixtures"]
    for n in NAMES:
        rows = [k for k in exp if k.startswith("invalid/" + n + "/")]
        assert len(rows) >= 2, n


def test_docs_formula_contract_and_cli_help_registered():
    contract = _src("app/docs/CONTRACT.md")
    assert "### 5.27 V6-16 能力快照 / 依赖锁（`nf-run-lock/1`）" in contract
    assert "lock_digest = sha256(canonical(lock 去掉 lock_digest 与 created_at 后的规范化视图))" in contract
    for needle in ("order_ref.canonical_digest", "run 前 order 快照", "NF-LOCK-010", "NF-LOCK-004",
                   "run-lock-change", "confirm=true", "pack-set-lock/1", "nf-run-lock-catalog/1",
                   "bundle rebuild", "preflight"):
        assert needle in contract, needle
    cli = _src("app/docs/CLI.md")
    assert "## 12. `nf lock` 子命令（V6-16 能力快照 / 依赖锁）" in cli
    for verb in ("show", "verify", "upgrades", "change"):
        assert "`nf lock " + verb in cli, verb
    for op in READ_OPS + WRITE_OPS:
        assert "`" + op + "`" in cli, op
    # 核心模块/控制面真实入口
    rs = _src("app/core/src/run_lock.rs")
    for fn in ("run_lock_build_op", "run_lock_verify_op", "run_lock_upgrades_op",
               "run_lock_apply_upgrades_op", "run_lock_change_op", "normalize_lock", "compute_lock_digest"):
        assert "pub fn " + fn in rs, fn
    assert "run_lock::run_lock_change_op" in _src("app/core/src/ops/mod.rs")
    assert "build_lock_for_run" in _src("app/cli/nf_app/commands/order_cmd.py")
    assert "lock_cmd.cmd_change" in _src("app/cli/nf_app/cli.py")
    # 运行/恢复/复现互引
    run_rs = _src("app/core/src/ops/run.rs")
    assert "lock.json" in run_rs and "lock_digest" in run_rs
    for f in ("app/core/src/repro/export.rs", "app/core/src/repro/verify.rs", "app/core/src/repro/rebuild.rs"):
        s = _src(f)
        assert "lock_digest" in s and "lock.json" in s, f
    assert "require_valid_lock(&lock, true)" in run_rs
    assert "lock.release" not in _src("app/core/src/run_lock.rs")


def test_studio_lock_block_static_accessibility_and_no_fake_green():
    app = REPO / "app" / "windows" / "src"
    xaml = (app / "NFStudio.App" / "Pages" / "OrderDetailPage.xaml").read_text(encoding="utf-8")
    cs = (app / "NFStudio.App" / "Pages" / "OrderDetailPage.xaml.cs").read_text(encoding="utf-8")
    svc = (app / "NFStudio.App.Core" / "ProductionOrderService.cs").read_text(encoding="utf-8")
    for needle in ("LockShowButton", "LockUpgradesButton", "LockVerifyButton", "LockDigestText", "LockStatusText",
                   "LockPackagesList", "LockUpgradesList", "LockIssuesList", "LockReasonBox", "LockConfirmCheck",
                   "LockChangeLatestButton", "运行锁", "仅提示", "不相容", "同版本异内容", "确认显式换锁"):
        assert needle in xaml, needle
    assert xaml.count("AutomationProperties.Name=") >= 40
    for needle in ("OnLockShow", "OnLockUpgrades", "OnLockVerify", "OnLockChangeLatest", "ClearLock",
                   "FillLockPackages", "FillLockUpgrades", "FillLockIssues", "lock_digest", "semver_relation",
                   "incompatible", "old_lock_digest", "new_lock_digest", "reason", "只读", "重新 preflight"):
        assert needle in cs, needle
    for needle in ("LockShow", "LockUpgrades", "LockVerify", "LockChangeLatest", "LockChangeToLock",
                   '"run-lock-verify"', '"run-lock-upgrades"', '"run-lock-apply-upgrades"',
                   '"run-lock-change"', '"NF-LOCK-020"', '"NF-LOCK-021"'):
        assert needle in svc, needle
    plan = _src(".nf-logs/plans/2026-12-15_V6-16_RUN_LOCK_TOP_BENCHMARK.md")
    assert "UI smoke" in plan and "未跑" in plan
    assert "WinUI" in plan


def test_plan_progress_no_todo_rows():
    plan = _src(".nf-logs/plans/2026-12-15_V6-16_RUN_LOCK_TOP_BENCHMARK.md")
    plan10 = plan.split("## 10. 实施进度", 1)[1]
    assert "| S0 | done" in plan10
    for i in range(1, 6):
        m = re.search(r"^\| S%d \| ([^|]+) \|" % i, plan10, re.M)
        assert m, "缺 S%d 行" % i
        assert "todo" not in m.group(1) and "done" in m.group(1), (i, m.group(1))
    assert "14 道" in plan or "十四道" in plan
    for needle in ("nf-run-lock/1", "lock_digest", "NF-LOCK-010", "NF-LOCK-011", "NF-LOCK-020", "旧锁",
                   "显式换锁", "missing", "capability", "V6-16"):
        assert needle in plan, needle
