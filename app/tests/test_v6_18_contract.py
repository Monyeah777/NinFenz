"""V6-18 做法升级与迁移静态契约：schema/公式/错误码/工具面/CLI/Studio/夹具/§10。"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = ["nf-recipe-diff", "nf-recipe-upgrades", "nf-recipe-migration"]
READ_OPS = ["recipe-diff", "recipe-upgrades", "recipe-migration-preview", "recipe-migration-list",
            "recipe-migration-show", "recipe-migration-verify"]
WRITE_OPS = ["recipe-migration-migrate", "recipe-migration-stay", "recipe-migration-rollback"]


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


def test_schema_ids_closed_objects_required_fields_and_enums():
    ids = set()
    for n in NAMES:
        s = _load(n)
        assert s["$schema"] == DRAFT and s["$id"] == "https://ninfenz.dev/app/schema/" + n + ".schema.json"
        assert s["$id"] not in ids
        ids.add(s["$id"])
        assert s["type"] == "object" and s["additionalProperties"] is False
        for node in _walk(s):
            if isinstance(node.get("$ref"), str):
                assert node["$ref"].startswith("#/"), node["$ref"]
                _resolve(s, node["$ref"])
    d = _load("nf-recipe-diff")
    assert set(d["required"]) == {"schema", "from", "to", "same", "same_version_diff_digest", "changes", "severity", "diff_digest"}
    assert d["properties"]["schema"]["const"] == "nf-recipe-diff/1"
    assert set(d["$defs"]["change"]["required"]) == {"path", "kind", "old", "new", "breaking"}
    assert set(d["$defs"]["change"]["properties"]["kind"]["enum"]) == {"added", "removed", "changed"}
    assert d["$defs"]["change"]["properties"]["breaking"]["type"] == "boolean"
    assert d["$defs"]["recipe_ref"]["required"] == ["recipe_id", "version", "digest"]
    assert set(d["$defs"]["severity"]["required"]) == {"breaking", "compatible", "reasons"}

    u = _load("nf-recipe-upgrades")
    assert u["properties"]["schema"]["const"] == "nf-recipe-upgrades/1"
    assert set(u["required"]) == {"schema", "total", "scanned_recipes", "scanned_order_revisions", "items"}
    item = u["$defs"]["item"]
    for k in ("recipe_id", "from", "to", "semver_relation", "newer", "same_version_diff_digest",
              "old_recipe_present", "diff_digest", "breaking", "reasons", "affected_count", "affected"):
        assert k in item["required"], k
    assert set(item["properties"]["semver_relation"]["enum"]) == {"major", "minor", "patch", "same", "unknown"}
    aff = u["$defs"]["affected"]
    assert {"order_id", "revision", "state", "is_current", "ref_digest_match", "canonical_digest"} <= set(aff["required"])

    m = _load("nf-recipe-migration")
    assert m["properties"]["schema"]["const"] == "nf-recipe-migration/1"
    for k in ("schema", "id", "state", "order_ref", "from", "to", "diff", "diff_digest", "preview",
              "decision", "applied", "rollback_of", "rolled_back_by", "derived_from", "created_at", "migration_digest"):
        assert k in m["required"], k
    assert set(m["properties"]["state"]["enum"]) == {"preview", "approved", "applied", "rejected", "stale", "rolled_back"}
    assert m["properties"]["id"]["pattern"] == "^rmg_[0-9a-f]{16}$"
    pv = m["$defs"]["preview"]
    for k in ("impact", "param_issues", "blockers", "can_build", "would_plan_digest", "dry_run_verdict", "parameters_source"):
        assert k in pv["required"], k
    assert set(pv["properties"]["impact"]["enum"]) == {"compatible", "needs_changes", "blocked"}
    assert set(pv["properties"]["can_build"]["enum"]) == {"unknown", "yes", "no"}
    assert set(pv["properties"]["parameters_source"]["enum"]) == {"order", "request", "baseline"}
    for k in ("code", "path", "message", "fix"):
        assert k in m["$defs"]["issue"]["required"], k
    assert m["$defs"]["applied"]["required"].count("new_order_ref") == 1
    assert set(_resolve(m, m["$defs"]["applied"]["properties"]["verification"]["$ref"])["required"]) == {
        "param_ok", "can_build", "can_build_digest", "dry_run_verdict", "dry_run_digest"}
    for name in NAMES:
        s = _load(name)
        for node in _walk(s):
            props = node.get("properties")
            if not isinstance(props, dict):
                continue
            for field, sub in props.items():
                if (field == "digest" or field.endswith("_digest")) and sub.get("type") != "boolean":
                    if "$ref" in sub:
                        sub = _resolve(s, sub["$ref"])
                    assert sub.get("pattern") == "^[0-9a-f]{64}$", (name, field, sub)
                    assert sub.get("type") in ("string", ["string", "null"]), (name, field, sub.get("type"))


def test_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    for i in range(1, 28):
        code = "NF-MIG-%03d" % i
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip(), code
    src = _src("app/core/src/recipe_upgrade.rs") + _src("app/cli/nf_app/commands/recipe_upgrade_cmd.py")
    used = set(re.findall(r"NF-MIG-\d{3}", src))
    assert used <= set(by), sorted(used - set(by))
    for code in ["NF-MIG-002", "NF-MIG-003", "NF-MIG-004", "NF-MIG-005", "NF-MIG-006", "NF-MIG-007", "NF-MIG-008",
                 "NF-MIG-009", "NF-MIG-011", "NF-MIG-012", "NF-MIG-013", "NF-MIG-014", "NF-MIG-015", "NF-MIG-016",
                 "NF-MIG-017", "NF-MIG-018", "NF-MIG-019", "NF-MIG-020", "NF-MIG-021", "NF-MIG-022", "NF-MIG-023",
                 "NF-MIG-024", "NF-MIG-025", "NF-MIG-026", "NF-MIG-027"]:
        assert code in used, code
    rs = _src("app/core/src/recipe_upgrade.rs")
    assert "NF-MIG-020" in rs and "NF-MIG-014" in rs


def test_manifest_registry_mcp_agree_for_upgrade_ops():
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
        assert e["examples"] and any("output" in ex for ex in e["examples"]), name
        assert not any(x["name"].endswith("-input-shape") for x in e["examples"]), name
    for name in ("recipe-migration-migrate", "recipe-migration-stay"):
        req = entries[name]["input_schema"]["required"]
        assert {"root", "order_id", "new_recipe", "expected_preview_digest", "confirm", "reason", "at"} <= set(req)
        props = entries[name]["input_schema"]["properties"]
        assert props["new_recipe"]["type"] == "object" and props["confirm"]["type"] == "boolean"
        assert props["parameters"]["type"] == "object" and props["plan"]["type"] == "object"
    rb = entries["recipe-migration-rollback"]["input_schema"]
    assert {"root", "migration_id", "confirm", "reason", "at"} <= set(rb["required"])
    assert rb["properties"]["migration_id"]["pattern"] == "^rmg_[0-9a-f]{16}$"
    assert entries["recipe-migration-preview"]["input_schema"]["properties"]["new_recipe"]["type"] == "object"
    assert entries["recipe-upgrades"]["input_schema"]["required"] == ["root"]
    msrc = _src("desktop/src/core/mcp_ops.py")
    assert "params._meta.consent = true" in msrc and "cap-check" in msrc
    fx = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    blob = json.dumps(fx, ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData", "mon_7"):
        assert leaked not in blob, leaked
    for name in WRITE_OPS:
        ex = fx["examples"].get(name)
        assert ex and "output" in ex[0] and not ex[0]["name"].endswith("-input-shape"), name
        assert ex[0]["input"]["root"] == "$TMP/root"
        assert ex[0]["output"]["schema"] == "nf-recipe-migration/1"


def test_fixtures_for_new_schemas_and_goldens():
    valid = REPO / "app" / "fixtures" / "schema" / "valid"
    invalid = REPO / "app" / "fixtures" / "schema" / "invalid"
    exp = json.loads((invalid / "EXPECTED.json").read_text(encoding="utf-8"))["fixtures"]
    for n in NAMES:
        assert list((valid / n).glob("*.json")), n
        assert len(list((invalid / n).glob("*.json"))) >= 2, n
        rows = [k for k in exp if k.startswith("invalid/" + n + "/")]
        assert len(rows) >= 2, n
        assert all(exp[k]["schema"] == n and exp[k]["codes"] for k in rows)
    from nf_app.canonical import digest
    fx = REPO / "app" / "fixtures" / "v6_18"
    v1 = json.loads((fx / "recipe_v1.json").read_text(encoding="utf-8"))
    v2 = json.loads((fx / "recipe_v2.json").read_text(encoding="utf-8"))
    d = json.loads((fx / "expected_diff.json").read_text(encoding="utf-8"))
    assert d["from"]["digest"] == digest(v1) and d["to"]["digest"] == digest(v2)
    assert digest({k: v for k, v in d.items() if k != "diff_digest"}) == d["diff_digest"]
    order = json.loads((fx / "order_v1_released.json").read_text(encoding="utf-8"))
    assert order["state"] == "released" and order["recipe"]["digest"] == digest(v1)
    assert order["release_digest"] == digest({k: order[k] for k in ("inputs", "recipe", "parameters", "targets", "gates")})
    pv = json.loads((fx / "expected_preview.json").read_text(encoding="utf-8"))
    assert pv["schema"] == "nf-recipe-migration/1" and pv["state"] == "preview"
    assert pv["order_ref"]["canonical_digest"] == digest(order)
    assert pv["preview"]["impact"] == "compatible" and pv["to"]["digest"] == digest(v2)
    pvn = json.loads((fx / "expected_preview_needs_changes.json").read_text(encoding="utf-8"))
    assert pvn["preview"]["impact"] == "needs_changes" and pvn["preview"]["param_issues"][0]["code"] == "NF-PARAM-002"


def test_docs_formula_contract_and_cli_registered():
    contract = _src("app/docs/CONTRACT.md")
    assert "### 5.29 V6-18 做法升级与迁移" in contract
    assert "diff_digest = sha256(canonical(diff 去掉 diff_digest))" in contract
    assert "migration_digest = sha256(canonical({schema,order_ref,from,to,diff,diff_digest,preview,decision:{kind,by,reason},applied,rollback_of,derived_from}))" in contract
    assert 'id = "rmg_" + migration_digest[:16]' in contract
    for needle in ("nf-recipe-diff/1", "nf-recipe-upgrades/1", "nf-recipe-migration/1", "NF-MIG-003", "NF-MIG-007",
                   "NF-MIG-012", "NF-MIG-013", "NF-MIG-014", "NF-MIG-018", "NF-MIG-019", "NF-MIG-023", "NF-MIG-024",
                   "same_version_diff_digest", "old_order_ref", "rolled_back_by", "rollback_of", "recipe-migrations",
                   "can_build=unknown", "expected_preview_digest", "V6-16", "V6-07", "V6-08"):
        assert needle in contract, needle
    cli = _src("app/docs/CLI.md")
    assert "## 14. `nf recipe diff / upgrades / migrate` 子命令（V6-18 做法升级与迁移）" in cli
    for needle in ("nf recipe diff", "nf recipe upgrades", "nf recipe migrate preview", "nf recipe migrate apply",
                   "nf recipe migrate stay", "nf recipe migrate rollback", "nf recipe migrate rollback-preview",
                   "nf recipe migrate list", "nf recipe migrate show", "nf recipe migrate verify"):
        assert needle in cli, needle
    for op in READ_OPS + WRITE_OPS:
        assert "`" + op + "`" in cli, op
    rs = _src("app/core/src/recipe_upgrade.rs")
    for fn in ("pub fn diff_recipes", "pub fn recipe_diff_op", "pub fn recipe_upgrades_op", "pub fn recipe_migration_preview_op",
               "pub fn recipe_migration_migrate_op", "pub fn recipe_migration_stay_op", "pub fn recipe_migration_rollback_op",
               "pub fn recipe_migration_list_op", "pub fn recipe_migration_show_op", "pub fn recipe_migration_verify_op",
               "fn migration_digest", "fn build_preview", "fn restore_order_from_baseline"):
        assert fn in rs, fn
    mod = _src("app/core/src/ops/mod.rs")
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '" => crate::recipe_upgrade::' in mod, op
    assert "pub mod recipe_upgrade;" in _src("app/core/src/lib.rs")
    csrc = _src("app/cli/nf_app/cli.py")
    for fn in ("cmd_recipe_diff", "cmd_recipe_upgrades", "cmd_migrate_preview", "cmd_migrate_apply",
               "cmd_migrate_stay", "cmd_migrate_rollback", "cmd_migrate_rollback_preview", "cmd_migrate_list",
               "cmd_migrate_show", "cmd_migrate_verify"):
        assert fn in csrc, fn
    for verb in ("preview", "apply", "stay", "rollback-preview", "rollback", "list", "show", "verify"):
        assert '"' + verb + '"' in csrc, verb
    assert "recipe_upgrade_cmd" in csrc


def test_studio_upgrade_ui_static_accessibility_and_links():
    app = REPO / "app" / "windows" / "src"
    xaml = (app / "NFStudio.App" / "Pages" / "RecipePage.xaml").read_text(encoding="utf-8")
    cs = (app / "NFStudio.App" / "Pages" / "RecipePage.xaml.cs").read_text(encoding="utf-8")
    svc = (app / "NFStudio.App.Core" / "RecipeUpgradeService.cs").read_text(encoding="utf-8")
    # UX P0-1/P1-4：旧中文/协议锚点已迁入 zh-CN resw，经页面引用的 UxText key 读回真实文案。
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(app / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot().findall("data")}
    ux_ref = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
    copy = "\n".join(zh.get(k, "") for k in ux_ref.findall(cs))
    apps = "\n".join((app / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    for needle in ("UpgradeRefreshButton", "UpgradeDiffButton", "UpgradeStatusText", "UpgradeList",
                   "UpgradeDiffSummaryText", "UpgradeDiffList", "AffectedOrdersList", "UpgradeOrderIdBox",
                   "UpgradeRevisionBox", "UpgradeParametersBox", "UpgradePlanPathBox", "UpgradeInventoryPathBox",
                   "UpgradePreviewButton", "UpgradePreviewStatusText", "UpgradePreviewDigestText",
                   "UpgradePreviewIssuesList", "UpgradeExpectedDigestBox", "UpgradeReasonBox", "UpgradeConfirmCheck",
                   "UpgradeApplyButton", "UpgradeStayButton", "UpgradeRollbackPreviewButton", "UpgradeRollbackButton",
                   "UpgradeVerifyButton", "UpgradeListButton", "UpgradeResultText", "UpgradeMigrationList",
                   "UpgradeVerifyText", "UpgradeLinksText", "AutomationProperties.LiveSetting", "KeyDown=",
                   "不只靠颜色", "读屏", "V6-07", "V6-08", "V6-16"):
        assert needle in xaml or needle in copy, needle
    assert xaml.count("AutomationProperties.Name=") >= 30
    for needle in ("OnUpgradeRefresh", "OnUpgradeDiff", "OnUpgradePreview", "OnUpgradeApply", "OnUpgradeStay",
                   "OnUpgradeRollbackPreview", "OnUpgradeRollback", "OnUpgradeVerify", "OnUpgradeList",
                   "OnUpgradeSelected", "OnAffectedOrderSelected", "OnUpgradeMigrationSelected",
                   "OnUpgradeListKeyDown", "OnUpgradeMigrationListKeyDown", "impact=", "can_build=",
                   "expected_preview_digest", "old_lock_digest", "new_lock_digest", "can_build=unknown"):
        assert needle in cs or needle in copy, needle
    for needle in ("recipe-diff", "recipe-upgrades", "recipe-migration-preview", "recipe-migration-migrate",
                   "recipe-migration-stay", "recipe-migration-rollback", "recipe-migration-list",
                   "recipe-migration-show", "recipe-migration-verify", "expected_preview_digest", "confirm",
                   "RecipeByDigest", "RollbackPreview", "Verify"):
        assert needle in svc, needle
    assert "RecipeUpgradeService? RecipeUpgrades" in apps and "new RecipeUpgradeService(_client, home)" in apps
    assert "_next.RecipeUpgrades = new RecipeUpgradeService(_client, home);" in apps


def test_plan_progress_no_todo_rows_and_14_checks():
    plan = _src(".nf-logs/plans/2026-12-15_V6-18_RECIPE_UPGRADE_MIGRATION_TOP_BENCHMARK.md")
    plan10 = plan.split("## 10. 实施进度", 1)[1]
    assert "| S0 | done" in plan10 and "2026-12-15" in plan10
    for i in range(1, 6):
        m = re.search(r"^\| S%d \| ([^|]+) \|" % i, plan10, re.M)
        assert m, "缺 S%d 行" % i
        assert "todo" not in m.group(1) and "done" in m.group(1), (i, m.group(1))
    assert "14 道" in plan or "十四道" in plan
    for needle in ("nf-recipe-diff/1", "nf-recipe-migration/1", "same_version_diff_digest", "NF-MIG-013",
                   "回滚", "UI smoke", "未跑", "WinUI", "58.4", "24.7", "25.9", "偏差"):
        assert needle in plan10, needle
    for needle in ("七面镜子", "五条保证", "14 道内部检验题", "反模式", "实施进度"):
        assert needle in plan, needle
