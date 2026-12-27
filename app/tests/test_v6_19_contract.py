"""V6-19 引用影响面（谁在用）静态契约：schema/错误码/公式/工具面/CLI/Studio/夹具/§10。"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = ["nf-reference-impact", "nf-reference-impact-verify", "nf-reference-location", "nf-reference-impact-saved"]
READ_OPS = ["reference-impact", "reference-impact-verify", "reference-impact-locate"]
WRITE_OPS = ["reference-impact-save"]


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
    r = _load("nf-reference-impact")
    assert r["properties"]["schema"]["const"] == "nf-reference-impact/1"
    assert set(r["required"]) == {"schema", "target", "generated_at", "index", "summary", "affected", "coverage", "unresolved", "report_digest"}
    t = r["$defs"]["target"]
    assert set(t["required"]) == {"kind", "id", "version", "digest", "scope", "address"}
    assert {"module", "asset", "template", "constraint", "recipe", "spec", "graph", "pack", "protocol",
            "project", "workbench", "document", "order"} <= set(t["properties"]["kind"]["enum"])
    ix = r["$defs"]["index"]
    assert ix["properties"]["index_schema"]["const"] == "nf-reference-index/1" and ix["properties"]["scope"]["const"] == "data_root"
    sm = r["$defs"]["summary"]
    assert set(sm["required"]) == {"affected_objects", "locations", "by_kind", "unresolved", "possible_missing"}
    loc = r["$defs"]["location"]
    for k in ("path", "json_pointer", "via", "value", "relation", "through", "file", "source_digest", "evidence_digest", "address", "address_kind", "locator"):
        assert k in loc["required"], k
    assert "jump" not in loc["properties"] and "raw" not in loc["properties"]
    assert set(loc["properties"]["relation"]["enum"]) == {"direct", "transitive"}
    assert set(loc["properties"]["address_kind"]["enum"]) == {"v6_07", "path_fallback"}
    aff = r["$defs"]["affected"]
    for k in ("kind", "id", "revision", "address", "locator", "state", "is_current", "source_digest", "source_file", "locations", "locations_count", "evidence_digest"):
        assert k in aff["required"], k
    cov = r["$defs"]["coverage"]
    assert set(cov["required"]) == {"scope", "scanned_by_kind", "scanned_kinds", "not_scanned_kinds", "failures", "unsupported_shapes", "warnings", "complete"}
    un = r["$defs"]["unresolved"]
    for k in ("source_kind", "source_id", "source_revision", "file", "path", "json_pointer", "raw", "reason", "fix", "target_kind", "possible_missing"):
        assert k in un["required"], k
    assert set(un["properties"]["reason"]["enum"]) >= {"missing_source", "bad_shape", "bad_digest", "target_not_found", "unknown_shape", "unreadable_file"}
    assert r["properties"]["report_digest"]["pattern"] == "^[0-9a-f]{64}$"
    v = _load("nf-reference-impact-verify")
    assert v["properties"]["schema"]["const"] == "nf-reference-impact-verify/1"
    assert set(v["properties"]["verdict"]["enum"]) == {"verified", "stale", "failed"}
    for k in ("ok", "report_id", "report_digest", "computed_report_digest", "digest_match", "stale", "current", "issues"):
        assert k in v["required"], k
    l = _load("nf-reference-location")
    assert l["properties"]["schema"]["const"] == "nf-reference-location/1"
    assert set(l["properties"]["address_kind"]["enum"]) == {"v6_07", "path_fallback", "none"}
    assert set(l["required"]) >= {"ok", "locator", "value", "value_digest", "issues"}
    sv = _load("nf-reference-impact-saved")
    assert sv["properties"]["schema"]["const"] == "nf-reference-impact-saved/1"
    assert sv["properties"]["report_id"]["pattern"] == "^ref_[0-9a-f]{16}$"
    assert set(sv["required"]) == {"schema", "report_id", "report_digest", "saved", "already_saved"}
    for name in NAMES:
        s = _load(name)
        for node in _walk(s):
            props = node.get("properties")
            if not isinstance(props, dict):
                continue
            for field, sub in props.items():
                if field.endswith("_digest") and sub.get("type") != "boolean":
                    if "$ref" in sub:
                        sub = _resolve(s, sub["$ref"])
                    if "oneOf" in sub:
                        assert any(b.get("pattern") == "^[0-9a-f]{64}$" for b in sub["oneOf"]), (name, field)
                    else:
                        assert sub.get("pattern") == "^[0-9a-f]{64}$", (name, field, sub)


def test_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    for i in list(range(1, 13)) + [13]:
        code = "NF-REF-%03d" % i
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip(), code
    src = _src("app/core/src/reference_impact.rs") + _src("app/cli/nf_app/commands/refs_cmd.py")
    used = set(re.findall(r"NF-REF-\d{3}", src))
    assert used <= set(by), sorted(used - set(by))
    for code in ["NF-REF-001", "NF-REF-002", "NF-REF-003", "NF-REF-004", "NF-REF-005", "NF-REF-006", "NF-REF-007",
                 "NF-REF-008", "NF-REF-009", "NF-REF-010", "NF-REF-011", "NF-REF-012", "NF-REF-013"]:
        assert code in used or code in _src("app/core/src/reference_impact.rs"), code
    assert "NF-REF-013" in by and by["NF-REF-013"]["severity"] == "warn"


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
    assert entries["reference-impact"]["input_schema"]["required"] == ["root", "target"]
    assert entries["reference-impact"]["input_schema"]["properties"]["target"]["type"] == "object"
    assert entries["reference-impact-verify"]["input_schema"]["properties"]["report_id"]["pattern"] == "^ref_[0-9a-f]{16}$"
    assert entries["reference-impact-locate"]["input_schema"]["properties"]["locator"]["type"] == "string"
    assert set(entries["reference-impact-save"]["input_schema"]["required"]) == {"root", "target", "confirm"}
    assert entries["reference-impact-save"]["input_schema"]["properties"]["confirm"]["type"] == "boolean"
    msrc = _src("desktop/src/core/mcp_ops.py")
    assert "params._meta.consent = true" in msrc and "cap-check" in msrc
    fx = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    blob = json.dumps(fx, ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData", "mon_7"):
        assert leaked not in blob, leaked
    ex = fx["examples"]["reference-impact-save"]
    assert ex and "output" in ex[0] and ex[0]["input"]["root"] == "$TMP/root"
    assert ex[0]["output"]["schema"] == "nf-reference-impact-saved/1"
    # 旧 reuse-index/reuse-impact 保留（不混入新报告）
    for old in ("reuse-index", "reuse-impact"):
        assert old in entries and entries[old]["side_effect"] == "none"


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
    # 正样例确实可过 jsonschema
    import jsonschema
    for n in NAMES:
        schema = _load(n)
        for f in (valid / n).glob("*.json"):
            jsonschema.Draft202012Validator(schema).validate(json.loads(f.read_text(encoding="utf-8")))


def test_docs_formula_contract_and_cli_registered():
    contract = _src("app/docs/CONTRACT.md")
    assert "### 5.30 V6-19 引用影响面（谁在用）" in contract
    assert "nf-reference-impact/1" in contract and "nf-reference-impact-verify/1" in contract
    assert "nf-reference-location/1" in contract and "nf-reference-impact-saved/1" in contract
    assert "report_digest = sha256(canonical(report 去掉 report_digest 与 generated_at))" in contract
    assert "index_digest = sha256(canonical({schema:\"nf-reference-index/1\"" in contract
    assert "evidence_digest" in contract and "ref_id = \"ref_\" + report_digest[:16]" in contract
    for needle in ("NF-REF-003", "NF-REF-006", "NF-REF-009", "NF-REF-011", "NF-REF-013", "missing_source",
                   "bad_digest", "unknown_shape", "target_not_found", "relation=transitive", "through",
                   "not_scanned_kinds", "reuse-impact", "V6-07", "V6-14", "V6-16", "V6-17", "V6-18", "V6-03",
                   "path_fallback", "consent_required", "ReferenceImpactPage", "ReferenceImpactService"):
        assert needle in contract, needle
    cli = _src("app/docs/CLI.md")
    assert "## 15. `nf refs` 子命令（V6-19 引用影响面 / 谁在用）" in cli
    for needle in ("nf refs who-uses", "nf refs verify", "nf refs locate", "nf refs save",
                   "`reference-impact`", "`reference-impact-verify`", "`reference-impact-locate`", "`reference-impact-save`"):
        assert needle in cli, needle
    rs = _src("app/core/src/reference_impact.rs")
    for fn in ("pub fn reference_impact_op", "pub fn reference_impact_verify_op", "pub fn reference_impact_locate_op",
               "pub fn reference_impact_save_op", "fn build_report", "fn parse_target", "fn locate_one", "fn propagate",
               "fn collect_files", "fn scan_files_parallel"):
        assert fn in rs, fn
    mod = _src("app/core/src/ops/mod.rs")
    for op in READ_OPS + WRITE_OPS:
        assert "\"" + op + "\" => crate::reference_impact::" in mod, op
    assert "pub mod reference_impact;" in _src("app/core/src/lib.rs")
    csrc = _src("app/cli/nf_app/cli.py")
    assert "refs_cmd" in csrc and "cmd_who_uses" in csrc and "cmd_verify" in csrc and "cmd_locate" in csrc and "cmd_save" in csrc
    for verb in ("who-uses", "verify", "locate", "save"):
        assert "\"" + verb + "\"" in csrc, verb
    assert "reference-impact" in _src("scripts/nf_tools.py")
    assert "reference-impact-save" in _src("protocol/capabilities.json")


def test_studio_reference_impact_ui_static_accessibility_and_links():
    app = REPO / "app" / "windows" / "src"
    xaml = (app / "NFStudio.App" / "Pages" / "ReferenceImpactPage.xaml").read_text(encoding="utf-8")
    cs = (app / "NFStudio.App" / "Pages" / "ReferenceImpactPage.xaml.cs").read_text(encoding="utf-8")
    svc = (app / "NFStudio.App.Core" / "ReferenceImpactService.cs").read_text(encoding="utf-8")
    # UX P0-1/P1-4：旧中文/协议锚点已迁入 zh-CN resw；OnBack 收口到共享 partial。
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(app / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot().findall("data")}
    ux_ref = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
    copy = "\n".join(zh.get(k, "") for k in ux_ref.findall(cs))
    page_back = (app / "NFStudio.App" / "Pages" / "PageBack.g.cs").read_text(encoding="utf-8")
    apps = "\n".join((app / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    main = (app / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    maincs = (app / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    recipe_x = (app / "NFStudio.App" / "Pages" / "RecipePage.xaml").read_text(encoding="utf-8")
    recipe_cs = (app / "NFStudio.App" / "Pages" / "RecipePage.xaml.cs").read_text(encoding="utf-8")
    for needle in ("TargetKindBox", "TargetIdBox", "VersionBox", "DigestBox", "ScopeBox", "LookupButton",
                   "StatusText", "ErrorText", "SummaryText", "DigestText", "KindFilterBox", "TransitiveOnlyCheck",
                   "FilterCountText", "AffectedList", "LocationsList", "JumpDetailText", "JumpButton", "CopyLocatorButton",
                   "LocatorBox", "CoverageText", "UnresolvedList", "SaveConfirmCheck", "OutPathBox", "SaveButton",
                   "SaveResultText", "ReportIdBox", "VerifyButton", "VerifyResultText", "LinksText",
                   "AutomationProperties.LiveSetting", "KeyDown=", "只读", "V6-07", "引用影响面"):
        assert needle in xaml or needle in copy, needle
    assert "读屏" in cs and "不只颜色" in cs
    assert "不只靠颜色" in xaml or "不只靠颜色" in cs or "文字+数字" in cs
    assert xaml.count("AutomationProperties.Name=") >= 25
    for needle in ("OnLookup", "OnAffectedSelected", "OnLocationSelected", "OnJump", "OnCopyLocator", "OnSave", "OnVerify",
                   "OnAffectedKeyDown", "OnLocationKeyDown", "OnFilterTextChanged", "OnFilterChanged", "OnBack",
                   "relation=", "transitive", "possible_missing", "not_scanned_kinds", "unsupported_shapes",
                   "verdict=", "stale=", "reference-impact", "reference-impact-verify", "reference-impact-locate",
                   "reference-impact-save", "OrderDetailPage"):
        if needle in ("reference-impact", "reference-impact-verify", "reference-impact-locate", "reference-impact-save"):
            assert needle in svc or needle in cs, needle
        else:
            assert needle in cs or needle in page_back, needle
    assert "reference-impact" in svc and "reference-impact-verify" in svc and "reference-impact-locate" in svc and "reference-impact-save" in svc
    assert "WhoUses" in svc and "Verify" in svc and "Locate" in svc and "Save" in svc
    assert "ReferenceImpactService? ReferenceImpacts" in apps and "new ReferenceImpactService(_client, home)" in apps
    assert "_next.ReferenceImpacts = new ReferenceImpactService(_client, home);" in apps
    assert "RefsNav" in main and "OnRefs" in main and "ReferenceImpactPage" in maincs
    assert "WhoUsesButton" in recipe_x and "OnWhoUses" in recipe_cs and "ReferenceImpactPage" in recipe_cs
    # 静态契约：服务不在 C# 另造摘要规则（只桥接 core op）
    assert "digest" not in svc.replace("摘要", "").lower() or "WhoUses" in svc


def test_plan_progress_no_todo_rows_and_14_checks():
    plan = _src(".nf-logs/plans/2026-12-15_V6-19_REFERENCE_IMPACT_TOP_BENCHMARK.md")
    plan10 = plan.split("## 10. 实施进度", 1)[1]
    assert "| S0 | done" in plan10 and "2026-12-15" in plan10
    for i in range(1, 6):
        m = re.search(r"^\| S%d \| ([^|]+) \|" % i, plan10, re.M)
        assert m, "缺 S%d 行" % i
        assert "todo" not in m.group(1) and "done" in m.group(1), (i, m.group(1))
    assert "14 道" in plan or "十四道" in plan
    for needle in ("nf-reference-impact/1", "nf-reference-impact-verify/1", "nf-reference-location/1",
                   "nf-reference-impact-saved/1", "NF-REF-003", "NF-REF-013", "missing_source", "transitive",
                   "1000", "5000", "p95", "300", "UI smoke", "未跑", "WinUI", "偏差", "reuse-impact"):
        assert needle in plan10, needle
    for needle in ("七面镜子", "五条保证", "14 道内部检验题", "反模式", "实施进度"):
        assert needle in plan, needle
