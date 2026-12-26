"""V6-25 静态契约：schema/错误码/工具面/CLI/Studio/夹具/文档/方案 §10。"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = ["nf-length-budget", "nf-length-check", "nf-length-verify", "nf-length-operation"]
READ_OPS = ["length-budget-build", "length-check", "length-verify"]
WRITE_OPS = ["length-budget-save", "length-spec-budget-set"]
CODES = ["NF-LEN-001", "NF-LEN-002", "NF-LEN-003", "NF-LEN-004", "NF-LEN-005", "NF-LEN-006",
         "NF-LEN-007", "NF-LEN-008", "NF-LEN-009", "NF-LEN-010", "NF-LEN-011", "NF-LEN-012",
         "NF-LEN-013", "NF-LEN-014"]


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
        cur = cur[part.replace("~1", "/").replace("~0", "~")]
    return cur


def _src(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


def test_schema_ids_closed_required_states_digests_and_items():
    ids = set()
    for n in NAMES:
        s = _load(n)
        assert s["$schema"] == DRAFT and s["$id"] == "https://ninfenz.dev/app/schema/" + n + ".schema.json"
        assert s["$id"] not in ids
        ids.add(s["$id"])
        assert s["type"] == "object" and s["additionalProperties"] is False
        assert s["required"]
        for node in _walk(s):
            if isinstance(node.get("$ref"), str):
                assert node["$ref"].startswith("#/"), node["$ref"]
                _resolve(s, node["$ref"])
    b = _load("nf-length-budget")
    assert b["properties"]["schema"]["const"] == "nf-length-budget/1"
    assert set(b["required"]) == {"schema", "id", "budget_digest", "units", "slots", "sections", "totals"}
    u = b["properties"]["units"]["properties"]
    assert u["chars"]["const"] == "unicode_scalar_lf"
    assert u["words"]["const"] == "whitespace_tokens"
    assert u["tokens"]["const"] == "ascii_runs_cjk_v1"
    assert set(b["$defs"]["slot_budget"]["required"]) == {"slot_id", "unit"}
    assert set(b["$defs"]["slot_budget"]["properties"]["unit"]["enum"]) == {"chars", "words", "tokens"}
    assert b["properties"]["id"]["pattern"] == "^lb_[0-9a-f]{16}$"
    c = _load("nf-length-check")
    assert c["properties"]["schema"]["const"] == "nf-length-check/1"
    req = set(c["required"])
    for f in ("schema", "id", "version", "state", "applicable", "target", "budget_id", "budget_digest",
              "units", "items", "summary", "issues", "check_digest"):
        assert f in req, f
    assert set(c["properties"]["state"]["enum"]) == {"ok", "violations", "unknown", "na"}
    assert c["properties"]["version"]["const"] == "length-rules-2026-12-17"
    it = c["$defs"]["item"]
    for f in ("kind", "id", "slot_id", "section_id", "name", "path", "unit", "used", "min", "max",
              "remaining", "over_by", "under_by", "status", "fix"):
        assert f in set(it["required"]), f
    assert set(it["properties"]["kind"]["enum"]) == {"slot", "section", "total"}
    assert set(it["properties"]["status"]["enum"]) == {"ok", "over", "under", "unknown"}
    assert set(c["$defs"]["summary"]["required"]) == {"ok", "over", "under", "unknown", "total", "violations", "applicable"}
    assert c["$defs"]["issue"]["properties"]["code"]["pattern"] == "^NF-LEN-[0-9]{3}$"
    v = _load("nf-length-verify")
    assert v["properties"]["schema"]["const"] == "nf-length-verify/1"
    assert set(v["properties"]["state"]["enum"]) == {"fresh", "stale", "invalid"}
    for f in ("schema", "id", "state", "applicable", "reasons", "recorded", "current", "report", "issues", "verify_digest"):
        assert f in set(v["required"]), f
    assert v["properties"]["id"]["pattern"] == "^lv_[0-9a-f]{16}$"
    o = _load("nf-length-operation")
    assert o["properties"]["schema"]["const"] == "nf-length-operation/1"
    assert set(o["properties"]["action"]["enum"]) == {"budget-save", "spec-budget-set"}
    assert o["properties"]["ok"] == {"const": True}
    assert o["properties"]["id"]["pattern"] == "^lbo_[0-9a-f]{16}$"
    for f in ("schema", "id", "action", "ok", "at", "by", "path", "budget_id", "budget_digest",
              "before_digest", "after_digest", "changed_slots", "template_path", "already"):
        assert f in set(o["required"]), f
    # md-spec extension: old max_chars/max_tokens kept; min/words added; budget optional; section/top-level extended
    m = _load("nf-md-spec")
    slot = m["$defs"]["slot"]
    assert "budget" not in slot["required"]
    sb = slot["properties"]["budget"]["properties"]
    assert {"min_chars", "max_chars", "min_words", "max_words", "min_tokens", "max_tokens"} <= set(sb)
    assert "budget" in m["$defs"]["section"]["properties"]
    tb = m["properties"]["budget"]["properties"]
    assert {"min_total_chars", "max_total_chars", "min_total_words", "max_total_words",
            "min_total_tokens", "max_total_tokens"} <= set(tb)
    # can-build extension
    cb = _load("nf-can-build")
    assert "length" in cb["properties"] and "length_summary" in cb["$defs"]
    assert "length" in cb["$defs"]["requirement"]["properties"]["kind"]["enum"]
    assert "length" in cb["$defs"]["blocker"]["properties"]["kind"]["enum"]
    # 资源预算不被复用
    assert "nf-length" not in _src("app/core/src/budget.rs")


def test_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    for code in CODES:
        assert code in by, code
        assert by[code]["severity"] == "error" and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip(), code
    assert by["NF-LEN-001"]["exit"] == 2 and by["NF-LEN-009"]["exit"] == 3
    assert by["NF-LEN-011"]["exit"] == 2 and by["NF-LEN-012"]["exit"] == 2
    assert by["NF-LEN-013"]["exit"] == 2 and by["NF-LEN-014"]["exit"] == 3
    for issue_code in ("NF-LEN-002", "NF-LEN-003", "NF-LEN-004", "NF-LEN-005", "NF-LEN-006", "NF-LEN-007", "NF-LEN-008"):
        assert by[issue_code]["exit"] == 1
    src = _src("app/core/src/length_budget.rs") + _src("app/cli/nf_app/commands/length_cmd.py")
    used = set(re.findall(r"NF-LEN-\d{3}", src))
    registered = {c for c in by if c.startswith("NF-LEN-")}
    assert used <= set(by), sorted(used - set(by))
    assert used == registered, (sorted(registered - used), sorted(used - registered))
    assert "pub const ERROR_CODES" in _src("app/core/src/length_budget.rs")
    for code in CODES:
        assert code in _src("app/core/src/length_budget.rs"), code


def test_manifest_registry_mcp_agree_and_consent():
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = {e["name"]: e for e in reg["entries"]}
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    mtools = {t["name"]: t for t in mcp["tools"]}
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert mcp["registry_digest"] == reg["registry_digest"] == tools["registry_digest"]
    for name in READ_OPS:
        assert ops[name]["side_effect"] == "none" and name not in caps, name
        e = entries[name]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True and mtools[name]["annotations"]["readOnlyHint"] is True
        assert e["surfaces"]["mcp"]["tool"] == name
        assert e["input_schema"]["additionalProperties"] is False, name
        assert e["input_schema"].get("x-schema-source") == "core-handler", name
        assert e["input_schema"]["properties"], name
    for name in WRITE_OPS:
        assert ops[name]["side_effect"] == "fs_write", name
        e = entries[name]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
        assert caps[name] == "edit" and e["annotations"]["readOnlyHint"] is False
        assert mtools[name]["annotations"]["readOnlyHint"] is False
        assert e["examples"] and any("output" in ex for ex in e["examples"]), name
        assert not any(ex["name"].endswith("-input-shape") for ex in e["examples"]), name
        assert e["input_schema"]["additionalProperties"] is False
        assert e["input_schema"].get("x-schema-source") == "core-handler", name
    assert entries["length-budget-save"]["input_schema"]["required"] == ["root", "confirm"]
    assert set(entries["length-spec-budget-set"]["input_schema"]["required"]) == {"root", "spec_path", "patch", "confirm"}
    assert entries["length-verify"]["input_schema"]["required"] == ["report"]
    ocb = entries["order-can-build"]["input_schema"]["properties"]
    assert "length" in ocb and "stale" in ocb
    fx = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    blob = json.dumps(fx, ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData", "mon_7"):
        assert leaked not in blob, leaked
    for name in WRITE_OPS:
        assert name in fx["examples"], name
        assert fx["examples"][name][0]["input"]["root"] == "$TMP/root"
        assert "output" in fx["examples"][name][0]
    msrc = _src("desktop/src/core/mcp_ops.py")
    assert "params._meta.consent = true" in msrc and "cap-check" in msrc
    assert "_length_payload" in msrc and "length_payload" in msrc
    ft = _src("scripts/nf_tools.py")
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '"' in ft, op
        assert '"' + op + '"' in _src("app/core/src/ops/mod.rs"), op
    for op in WRITE_OPS:
        assert '"' + op + '"' in _src("protocol/capabilities.json"), op


def test_fixtures_for_new_schemas_and_samples():
    valid = REPO / "app" / "fixtures" / "schema" / "valid"
    invalid = REPO / "app" / "fixtures" / "schema" / "invalid"
    exp = json.loads((invalid / "EXPECTED.json").read_text(encoding="utf-8"))["fixtures"]
    import jsonschema
    for n in NAMES:
        vdocs = list((valid / n).glob("*.json"))
        assert len(vdocs) >= 2, n
        assert len(list((invalid / n).glob("*.json"))) >= 2, n
        rows = [k for k in exp if k.startswith("invalid/" + n + "/")]
        assert len(rows) >= 2, n
        assert all(exp[k]["schema"] == n and exp[k]["codes"] for k in rows)
        schema = _load(n)
        for f in vdocs:
            jsonschema.Draft202012Validator(schema).validate(json.loads(f.read_text(encoding="utf-8")))
        for f in (invalid / n).glob("*.json"):
            doc = json.loads(f.read_text(encoding="utf-8"))
            assert list(jsonschema.Draft202012Validator(schema).iter_errors(doc)), f
    fx = REPO / "app" / "fixtures" / "length-budget"
    for sample in ("spec.json", "contents.json", "contents_over.json", "budget.json"):
        assert (fx / sample).is_file(), sample
    spec = json.loads((fx / "spec.json").read_text(encoding="utf-8"))
    assert any("min_chars" in s.get("budget", {}) for s in spec["slots"])
    assert any("max_words" in s.get("budget", {}) for s in spec["slots"])
    b = json.loads((fx / "budget.json").read_text(encoding="utf-8"))
    assert b["schema"] == "nf-length-budget/1" and re.fullmatch(r"[0-9a-f]{64}", b["budget_digest"])
    assert b["id"] == "lb_" + b["budget_digest"][:16]


def test_docs_contract_and_cli_registered():
    contract = _src("app/docs/CONTRACT.md")
    assert "### 5.36 V6-25 长度预算槽位" in contract
    for token in ("nf-length-budget/1", "nf-length-check/1", "nf-length-verify/1", "nf-length-operation/1",
                  "over_by", "under_by", "remaining", "check_digest", "budget_digest", "content_digest",
                  "NF-LEN-001", "NF-LEN-009", "NF-LEN-010", "NF-LEN-011", "NF-LEN-012", "NF-LEN-013",
                  "NF-LEN-014", "consent_required", "LengthService", "LengthPage", "length-check",
                  "length-verify", "length-budget-build", "length-budget-save", "length-spec-budget-set",
                  "V6-24", "V6-22", "V6-23", "V6-05", "不误拦", "can-build", "budget-check", "不混",
                  "unicode_scalar_lf", "whitespace_tokens", "ascii_runs_cjk_v1", "不自动截断", "不改内容",
                  "不冒充通过", "na", "fresh", "stale", "invalid", "fs_write",
                  "capability", "consent", "min<=max", "stale", "不改写"):
        assert token in contract, token
    for formula in (
        "budget_digest = sha256(canonical(budget 去掉 id/budget_digest))",
        'id("lb_"+budget_digest[:16])',
        'check_digest = sha256(canonical({schema:"nf-length-check-digest/1",target:{content_digest},budget_digest,units,applicable,version,items,issues,summary,state}))',
        "over_by=max(0,used-max)",
        "under_by=max(0,min-used)",
        "remaining=max?max-used:null",
    ):
        assert formula.replace(" ", "") in contract.replace(" ", ""), formula
    cli = _src("app/docs/CLI.md")
    assert "## 21." in cli and "nf length" in cli and "V6-25 长度预算槽位" in cli
    for needle in ("nf length budget show", "nf length budget validate", "nf length budget save",
                   "nf length budget set", "nf length check", "nf length verify", "--confirm",
                   "--contents", "--text", "--length", "--length-check", "--length-spec",
                   "--length-budget", "length-budget-build", "length-check", "length-verify",
                   "length-budget-save", "length-spec-budget-set", "nf-length-budget/1",
                   "nf-length-check/1", "nf-length-verify/1", "check_digest", "budget_digest",
                   "over_by", "under_by", "remaining", "NF-LEN-001", "NF-LEN-002", "NF-LEN-003",
                   "NF-LEN-009", "NF-LEN-010", "NF-LEN-011", "NF-LEN-012", "NF-LEN-013",
                   "na", "无预算", "不冒充通过", "不自动截断", "blockers"):
        assert needle in cli, needle
    rs = _src("app/core/src/length_budget.rs")
    for fn in ("pub fn length_budget_build_op", "pub fn length_check_op", "pub fn length_verify_op",
               "pub fn length_budget_save_op", "pub fn length_spec_budget_set_op",
               "pub(crate) fn apply_to_can_build", "pub const ERROR_CODES", "pub fn count_unit",
               "fn budget_from_spec", "fn compute_check", "fn recompute_check_digest",
               "fn fast_encode", "fn template_tree", "fn validate_rel_spec_path"):
        assert fn in rs, fn
    assert "Command::new" not in rs and "std::process::Command" not in rs
    assert "pub mod length_budget;" in _src("app/core/src/lib.rs")
    assert '"nf-length-budget"' in _src("app/core/src/schema.rs")
    csrc = _src("app/cli/nf_app/cli.py")
    ccmd = _src("app/cli/nf_app/commands/length_cmd.py")
    assert "length_cmd" in csrc and "length_cmd.cmd_check" in csrc and "length_cmd.cmd_budget_set" in csrc
    for fn in ("def cmd_budget_show", "def cmd_budget_validate", "def cmd_check", "def cmd_verify",
               "def cmd_budget_save", "def cmd_budget_set", "def check_from_args", "def verify_from_args"):
        assert fn in ccmd, fn
    for verb in ("budget", "show", "validate", "save", "set", "check", "verify"):
        assert '"' + verb + '"' in csrc, verb
    assert "--length-spec" in csrc and "--length-budget" in csrc and "--length-check" in csrc
    oc = _src("app/cli/nf_app/commands/order_cmd.py")
    assert "length_check" in oc and "_length_payload" in oc and "check_from_args" in oc and "verify_from_args" in oc
    cb = _src("app/core/src/can_build.rs")
    assert "apply_to_can_build(&mut report, lv)" in cb
    assert "build_can_build(order, plan, inventory, max_nodes, datasets_owned.as_deref(), stale_owned.as_ref())" in cb
    assert "pub(crate) fn apply_to_can_build" in rs


def test_studio_length_ui_static_accessibility_and_links():
    app = REPO / "app" / "windows" / "src"
    xaml_path = app / "NFStudio.App" / "Pages" / "LengthPage.xaml"
    xaml = xaml_path.read_text(encoding="utf-8")
    cs = (app / "NFStudio.App" / "Pages" / "LengthPage.xaml.cs").read_text(encoding="utf-8")
    _zh = ET.parse(app / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot()
    _length_zh = "\n".join(d.findtext("value") or "" for d in _zh.findall("data") if d.attrib["name"].startswith("UxCode_Length_"))
    cs_view = cs + "\n" + _length_zh
    svc = (app / "NFStudio.App.Core" / "LengthService.cs").read_text(encoding="utf-8")
    apps = "\n".join((app / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    main = (app / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    maincs = (app / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    ET.parse(xaml_path)
    ET.parse(app / "NFStudio.App" / "MainWindow.xaml")
    for needle in ("BackButton", "RootText", "HintText", "LinksText", "StatusText", "ErrorText",
                   "SpecPathBox", "LoadButton", "BudgetText", "SlotsPanel", "SummaryText", "UsageText",
                   "OverText", "ItemsList", "DetailText", "JumpButton", "PreflightText", "PreflightButton",
                   "CheckButton", "SlotIdBox", "UnitBox", "MinBox", "MaxBox", "ConfirmCheck", "ClearCheck",
                   "SaveBudgetButton", "SavePresetButton", "ResultText",
                   "AutomationProperties.LiveSetting", "KeyDown=", "（需确认）", "超",
                   "还差", "slot_id", "path", "fix", "无预算", "n/a", "不只颜色", "读屏",
                   "不自动截断", "不修改正文", "重新检查"):
        assert needle in xaml, needle
    assert xaml.count("AutomationProperties.Name=") >= 25
    assert xaml.count("AutomationProperties.LiveSetting=") >= 5
    for handler in ("OnBack", "OnLoadSpec", "OnCheck", "OnSlotTextChanged", "OnItemSelected",
                    "OnItemKeyDown", "OnJumpToSlot", "OnPreflight", "OnSaveBudget", "OnSavePreset",
                    "RunCheck", "FillReport", "FillBudget", "JumpToSelected", "RebuildSlotBoxes",
                    "TextChanged", "LiveSetting", "AutomationProperties", "check_digest", "over_by",
                    "under_by", "remaining", "slot_id", "不自动截断", "不只颜色", "读屏", "无预算",
                    "n/a", "需确认", "Focus("):
        assert handler in cs_view or handler in xaml, handler
    for m in ("BuildBudget", "Check", "Verify", "SaveBudget", "SetSpecBudget"):
        assert "public CoreResponse " + m + "(" in svc, m
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '"' in svc, op
    assert "LengthService? Length" in apps and "new LengthService(_client, home)" in apps
    assert "_next.Length = new LengthService(_client, home);" in apps
    assert "LengthNav" in main and "OnLength" in main and "LengthPage" in maincs
    assert "OnLength" in maincs and "typeof(LengthPage)" in maincs


def test_plan_progress_done_and_14_checks():
    plan = _src(".nf-logs/plans/2026-12-15_V6-25_LENGTH_BUDGET_SLOT_TOP_BENCHMARK.md")
    plan10 = plan.split("## 10. 实施进度", 1)[1]
    assert "| S0 | done" in plan10
    for i in range(1, 6):
        m = re.search(r"^\| S%d \| ([^|]+) \|" % i, plan10, re.M)
        assert m, "缺 S%d 行" % i
        assert "todo" not in m.group(1) and "done" in m.group(1), (i, m.group(1))
    assert "14 道" in plan or "十四道" in plan
    for needle in ("nf-length-budget/1", "nf-length-check/1", "nf-length-verify/1", "NF-LEN-001",
                   "NF-LEN-002", "NF-LEN-003", "NF-LEN-009", "NF-LEN-010", "NF-LEN-011", "NF-LEN-012",
                   "over_by", "under_by", "remaining", "LengthPage", "LengthService", "length-check",
                   "length-verify", "length-budget-save", "length-spec-budget-set", "UI smoke",
                   "未跑", "WinUI", "偏差", "遗留", "测试命令", "V6-24", "V6-22", "V6-23", "V6-05",
                   "1000", "p95", "10000", "stale", "不改内容", "不自动截断", "14 道"):
        assert needle in plan10, needle
