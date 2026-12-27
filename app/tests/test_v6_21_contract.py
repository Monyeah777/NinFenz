"""V6-21 静态契约：schema/错误码/公式/工具面/CLI/Studio/夹具/§10。"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = [
    "nf-object-type", "nf-object-instance", "nf-object-type-check", "nf-object-type-list",
    "nf-object-type-show", "nf-object-check", "nf-object-instance-list", "nf-object-instance-show",
    "nf-object-search", "nf-object-revalidate", "nf-object-export", "nf-object-operation",
]
READ_OPS = [
    "object-type-list", "object-type-show", "object-type-validate", "object-instance-list",
    "object-instance-show", "object-instance-validate", "object-instance-search",
    "object-instance-revalidate", "object-export-verify",
]
WRITE_OPS = [
    "object-type-register", "object-instance-save", "object-instance-export", "object-instance-delete",
]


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
        assert s["required"]
        for node in _walk(s):
            if isinstance(node.get("$ref"), str):
                assert node["$ref"].startswith("#/"), node["$ref"]
                _resolve(s, node["$ref"])
    t = _load("nf-object-type")
    assert t["properties"]["schema"]["const"] == "nf-object-type/1"
    assert set(t["required"]) == {"schema", "id", "title", "version", "fields", "source", "type_digest"}
    f = t["$defs"]["field"]
    assert set(f["required"]) == {"name", "label", "type"}
    assert set(f["properties"]["type"]["enum"]) == {"string", "number", "integer", "boolean", "enum", "ref"}
    assert set(f["$defs"]["ref"]["properties"]["kind"]["enum"]) if "$defs" in f else True
    r = t["$defs"]["ref"]
    assert set(r["properties"]["kind"]["enum"]) == {"object", "order", "document", "module", "asset", "any"}
    assert set(r["properties"]["scope"]["enum"]) == {"local", "store", "any"}
    src = t["$defs"]["source"]
    assert set(src["properties"]["kind"]["enum"]) == {"local", "domain-pack", "offline-package", "imported"}
    assert src["required"] == ["kind", "id", "path", "digest"]

    inst = _load("nf-object-instance")
    assert inst["properties"]["schema"]["const"] == "nf-object-instance/1"
    assert set(inst["required"]) == {"schema", "id", "type", "type_version", "type_digest", "fields",
                                     "defaulted", "derived_from", "instance_digest"}
    df = inst["properties"]["derived_from"]
    assert set(df["required"]) == {"type", "type_version", "type_digest", "schema_digest"}

    chk = _load("nf-object-type-check")
    assert chk["properties"]["schema"]["const"] == "nf-object-type-check/1"
    assert set(chk["required"]) == {"schema", "valid", "type_id", "type_version", "type_digest",
                                    "schema_digest", "compiled", "form", "type", "issues"}
    ck = _load("nf-object-check")
    assert ck["properties"]["schema"]["const"] == "nf-object-check/1"
    assert ck["$defs"]["issue"]["required"] == ["code", "path", "field", "message", "fix"]

    inp = _load("nf-object-instance")
    assert inp["properties"]["id"]["pattern"] == "^obj_[a-z0-9_]{3,64}$"
    assert inp["properties"]["type_version"]["pattern"] == "^[0-9]+\\.[0-9]+\\.[0-9]+$"

    exp = _load("nf-object-export")
    assert exp["properties"]["schema"]["const"] == "nf-object-export/1"
    assert exp["properties"]["ok"]["const"] is True and exp["properties"]["schema_valid"]["const"] is True
    assert "export" in exp["required"]

    op = _load("nf-object-operation")
    assert set(op["properties"]["action"]["enum"]) == {"register-type", "save-instance", "delete-instance"}

    rst = _load("nf-object-revalidate")
    assert rst["$defs"]["issue"]["properties"]["code"]["pattern"] == "^NF-OBJ-[0-9]{3}$"
    assert _load("nf-object-search")["properties"]["query"]["minLength"] == 1

    for name in NAMES:
        s = _load(name)
        for node in _walk(s):
            props = node.get("properties")
            if not isinstance(props, dict):
                continue
            for field, sub in props.items():
                if field.endswith("_digest") and sub.get("type") != "boolean":
                    sub = _resolve(s, sub["$ref"]) if "$ref" in sub else sub
                    if "oneOf" in sub:
                        alts = [a for a in sub["oneOf"] if a.get("type") == "string"]
                        assert len(alts) == 1 and alts[0].get("pattern") == "^[0-9a-f]{64}$", (name, field, sub)
                    else:
                        assert sub.get("pattern") == "^[0-9a-f]{64}$", (name, field, sub)


def test_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    codes = ["NF-OBJ-%03d" % i for i in list(range(1, 14)) + list(range(20, 41))]
    for code in codes:
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip(), code
    assert by["NF-OBJ-036"]["exit"] == 2 and by["NF-OBJ-037"]["exit"] == 2 and by["NF-OBJ-039"]["exit"] == 3
    src = _src("app/core/src/object_type.rs") + _src("app/cli/nf_app/commands/object_cmd.py")
    used = set(re.findall(r"NF-OBJ-\d{3}", src))
    assert used <= set(by), sorted(used - set(by))
    for code in codes:
        assert code in used, code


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
    for name in WRITE_OPS:
        assert ops[name]["side_effect"] == "fs_write", name
        e = entries[name]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
        assert caps[name] == "edit" and e["annotations"]["readOnlyHint"] is False
        assert mtools[name]["annotations"]["readOnlyHint"] is False
        assert e["examples"] and any("output" in ex for ex in e["examples"]), name
        assert e["input_schema"]["additionalProperties"] is False
    fx = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    blob = json.dumps(fx, ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData", "mon_7"):
        assert leaked not in blob, leaked
    for name in WRITE_OPS:
        assert name in fx["examples"], name
        assert fx["examples"][name][0]["input"]["root"] == "$TMP/root"
    # 输入 schema 必填/类型
    for name in ("object-type-list", "object-instance-list", "object-instance-revalidate"):
        assert entries[name]["input_schema"]["required"] == ["root"]
    assert entries["object-type-validate"]["input_schema"]["required"] == ["type"]
    assert set(entries["object-type-register"]["input_schema"]["required"]) == {"root", "type", "confirm"}
    assert set(entries["object-instance-save"]["input_schema"]["required"]) == {"root", "type_id", "fields", "confirm"}
    assert set(entries["object-instance-export"]["input_schema"]["required"]) == {"root", "id", "out", "confirm"}
    assert set(entries["object-instance-delete"]["input_schema"]["required"]) == {"root", "id", "confirm"}
    assert entries["object-instance-save"]["input_schema"]["properties"]["upgrade"]["type"] == "boolean"
    assert set(entries["object-instance-validate"]["input_schema"]["required"]) == {"fields"}
    assert entries["object-instance-search"]["input_schema"]["required"] == ["root", "query"]
    assert entries["object-export-verify"]["input_schema"]["required"] == ["export"]
    # 旧 op 保留
    for old in ("reference-impact", "package-install", "param-validate", "address-resolve"):
        assert old in entries, old
    msrc = _src("desktop/src/core/mcp_ops.py")
    assert "params._meta.consent = true" in msrc and "cap-check" in msrc


def test_fixtures_for_new_schemas_and_samples():
    valid = REPO / "app" / "fixtures" / "schema" / "valid"
    invalid = REPO / "app" / "fixtures" / "schema" / "invalid"
    exp = json.loads((invalid / "EXPECTED.json").read_text(encoding="utf-8"))["fixtures"]
    import jsonschema
    for n in NAMES:
        vdocs = list((valid / n).glob("*.json"))
        assert vdocs, n
        assert len(list((invalid / n).glob("*.json"))) >= 2, n
        rows = [k for k in exp if k.startswith("invalid/" + n + "/")]
        assert len(rows) >= 2, n
        assert all(exp[k]["schema"] == n and exp[k]["codes"] for k in rows)
        schema = _load(n)
        for f in vdocs:
            jsonschema.Draft202012Validator(schema).validate(json.loads(f.read_text(encoding="utf-8")))
    # sample type fixture: valid + digest computed by real core (round-trip via schema)
    sample = json.loads((REPO / "app" / "fixtures" / "object-type" / "research_finding.json").read_text(encoding="utf-8"))
    assert sample["schema"] == "nf-object-type/1" and sample["id"] == "research_finding"
    jsonschema.Draft202012Validator(_load("nf-object-type")).validate(sample)
    fields = json.loads((REPO / "app" / "fixtures" / "object-type" / "research_finding.fields.json").read_text(encoding="utf-8"))
    assert fields["title"] == "A finding" and "source" in fields


def test_docs_formula_contract_and_cli_registered():
    contract = _src("app/docs/CONTRACT.md")
    assert "### 5.32 V6-21 对象类型可视化建模器" in contract
    for t in ("nf-object-type/1", "nf-object-instance/1", "nf-object-type-check/1", "nf-object-check/1",
              "nf-object-export/1", "nf-object-operation/1", "nf-object-search/1", "nf-object-revalidate/1",
              "nf-object-form/1"):
        assert t in contract, t
    for formula in ("type_digest = sha256(nf-obj-canonical(type 去掉 type_digest 与 source))",
                    "schema_digest = sha256(nf-obj-canonical(compiled))",
                    "instance_digest = sha256(nf-obj-canonical(instance 去掉 instance_digest))",
                    "export_digest = instance_digest"):
        assert formula in contract, formula
    for needle in ("NF-OBJ-001", "NF-OBJ-006", "NF-OBJ-010", "NF-OBJ-021", "NF-OBJ-025", "NF-OBJ-028",
                   "NF-OBJ-036", "NF-OBJ-039", "object-type-register", "object-instance-save",
                   "object-instance-export", "object-instance-search", "object-export-verify",
                   "ObjectModelerPage", "ObjectTypeService", "V6-07", "V6-17", "V6-19", "V6-20",
                   "consent_required", "maxLength", "defaulted", "nf-address"):
        assert needle in contract, needle
    cli = _src("app/docs/CLI.md")
    assert "## 17. `nf object-type` / `nf object` 子命令（V6-21 对象类型可视化建模器）" in cli
    for needle in ("nf object-type list", "nf object-type show", "nf object-type validate", "nf object-type register",
                   "nf object list", "nf object show", "nf object validate", "nf object save", "nf object search",
                   "nf object revalidate", "nf object export", "nf object delete", "nf object verify-export",
                   "--confirm", "`object-type-register`", "`object-instance-save`", "`object-instance-export`",
                   "NF-OBJ-036", "旧实例", "defer_refs", "schema_digest"):
        assert needle in cli, needle
    rs = _src("app/core/src/object_type.rs")
    for fn in ("pub fn object_type_validate_op", "pub fn object_type_list_op", "pub fn object_type_show_op",
               "pub fn object_type_register_op", "pub fn object_instance_validate_op", "pub fn object_instance_list_op",
               "pub fn object_instance_show_op", "pub fn object_instance_save_op", "pub fn object_instance_export_op",
               "pub fn object_instance_delete_op", "pub fn object_instance_search_op",
               "pub fn object_instance_revalidate_op", "pub fn object_export_verify_op",
               "fn compile_type_schema", "fn compile_form", "fn analyze_type", "fn validate_fields",
               "fn apply_defaults", "fn check_ref_value", "fn build_type_index", "fn build_address_store",
               "pub const ERROR_CODES"):
        assert fn in rs, fn
    mod = _src("app/core/src/ops/mod.rs")
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '" => crate::object_type::' in mod, op
    assert "pub mod object_type;" in _src("app/core/src/lib.rs")
    csrc = _src("app/cli/nf_app/cli.py")
    assert "object_cmd" in csrc and "cmd_type_list" in csrc and "cmd_save" in csrc and "cmd_search" in csrc
    for verb in ("list", "show", "validate", "register", "save", "search", "revalidate", "export", "delete", "verify-export"):
        assert '"' + verb + '"' in csrc, verb
    ft = _src("scripts/nf_tools.py")
    for op in READ_OPS:
        assert '"' + op + '"' in ft, op
    for op in WRITE_OPS:
        assert '"' + op + '"' in ft and '"' + op + '"' in _src("protocol/capabilities.json"), op
    # V6-19 互引：target kind 与扫描桶
    ri = _src("app/core/src/reference_impact.rs")
    assert '"object_type", "object_instance"' in ri and '"object_types", "object_instances"' in ri
    assert "visit_object_instance" in ri and "nf_address_ref" in ri
    rschema = _src("app/schema/nf-reference-impact.schema.json")
    assert "object_type" in rschema and "object_instance" in rschema


def test_studio_modeler_ui_static_accessibility_and_links():
    app = REPO / "app" / "windows" / "src"
    xaml = (app / "NFStudio.App" / "Pages" / "ObjectModelerPage.xaml").read_text(encoding="utf-8")
    cs = (app / "NFStudio.App" / "Pages" / "ObjectModelerPage.xaml.cs").read_text(encoding="utf-8")
    svc = (app / "NFStudio.App.Core" / "ObjectTypeService.cs").read_text(encoding="utf-8")
    # UX P0-1/P1-4：旧中文/证据锚点迁入 zh-CN resw；OnBack 收口到共享 partial；op 走 CoreOps 生成常量。
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(app / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot().findall("data")}
    ux_ref = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
    copy = "\n".join(zh.get(k, "") for k in ux_ref.findall(cs))
    page_back = (app / "NFStudio.App" / "Pages" / "PageBack.g.cs").read_text(encoding="utf-8")
    coreops = (app / "NFStudio.App.Core" / "CoreOps.g.cs").read_text(encoding="utf-8")
    apps = "\n".join((app / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    main = (app / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    maincs = (app / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    for needle in ("TypeList", "NewTypeButton", "RefreshTypesButton", "TypeIdBox", "TypeTitleBox", "TypeVersionBox",
                   "FieldList", "FieldNameBox", "FieldLabelBox", "FieldTypeBox", "FieldRequiredCheck", "FieldDefaultBox",
                   "FieldEnumBox", "FieldMinLengthBox", "FieldMaxLengthBox", "FieldMinimumBox", "FieldMaximumBox",
                   "FieldPatternBox", "FieldRefKindBox", "FieldRefTypeBox", "FieldRefScopeBox",
                   "AddFieldButton", "UpdateFieldButton", "RemoveFieldButton", "MoveUpButton", "MoveDownButton",
                   "SchemaPreviewText", "SchemaDigestText", "TypeSourceText", "TypeIssueList", "TypeSaveButton",
                   "PreviewTypeButton", "InstanceTypeBox", "InstanceIdBox", "NewInstanceButton", "FormPanel",
                   "ValidateButton", "SaveInstanceButton", "RevalidateButton", "InstanceIssueList", "InstanceList",
                   "StaleText", "ExportOutBox", "ExportButton", "VerifyExportButton", "ExportResultText",
                   "SearchBox", "SearchBox".replace("SearchBox", "SearchFieldBox"), "SearchButton", "SearchResultList",
                   "DeleteInstanceButton", "ConfirmCheck", "StatusText", "ErrorText",
                   "AutomationProperties.LiveSetting", "KeyDown=", "（需确认）", "必填"):
        assert needle in xaml, needle
    assert xaml.count("AutomationProperties.Name=") >= 45
    assert "读屏" in cs and "不只颜色" in cs
    for needle in ("OnRefreshTypes", "OnNewType", "OnPreviewType", "OnTypeSelected", "OnTypeSave", "LoadType",
                   "OnFieldSelected", "OnAddField", "OnUpdateField", "OnRemoveField", "OnMoveUp", "OnMoveDown",
                   "FieldFromEditors", "OnFieldTypeChanged", "BuildForm", "CollectForm", "FillForm", "ShowIssues",
                   "OnNewInstance", "OnValidateInstance", "OnSaveInstance", "LoadInstance", "OnRevalidate",
                   "OnExport", "OnVerifyExport", "OnDeleteInstance", "OnSearch", "OnSearchSelected",
                   "OnTypeKeyDown", "OnFieldKeyDown", "OnInstanceKeyDown", "OnSearchKeyDown", "OnBack",
                   "TextBox", "CheckBox", "ComboBox", "NumberBox", "AutomationProperties.SetName",
                   "object-type-list", "object-type-register", "object-instance-validate", "object-instance-save",
                   "object-instance-export", "object-instance-search", "object-instance-revalidate", "object-export-verify",
                   "stale", "defaulted", "schema_valid", "可独立过该版本 schema"):
        if needle.startswith("object-"):
            cname = "op_" + needle.replace("-", "_")
            assert (needle in svc or needle in cs or
                    (("CoreOps." + cname) in svc and ('public const string ' + cname + ' = "' + needle + '";') in coreops)), needle
        else:
            assert needle in cs or needle in page_back or needle in copy, needle
    for name in ("TypeList", "TypeShow", "TypeValidate", "TypeRegister", "InstanceList", "InstanceShow",
                 "InstanceValidate", "InstanceSave", "InstanceSearch", "InstanceRevalidate", "InstanceExport",
                 "InstanceDelete", "ExportVerify"):
        assert "public CoreResponse " + name + "(" in svc, name
    for op in ("object-type-list", "object-type-show", "object-type-validate", "object-type-register",
               "object-instance-list", "object-instance-show", "object-instance-validate", "object-instance-save",
               "object-instance-search", "object-instance-revalidate", "object-instance-export",
               "object-instance-delete", "object-export-verify"):
        assert op in svc, op
    assert "ObjectTypeService? ObjectTypes" in apps and "new ObjectTypeService(_client, home)" in apps
    assert "_next.ObjectTypes = new ObjectTypeService(_client, home);" in apps
    assert "ModelerNav" in main and "OnModeler" in main and "ObjectModelerPage" in maincs


def test_plan_progress_no_todo_rows_and_14_checks():
    plan = _src(".nf-logs/plans/2026-12-15_V6-21_OBJECT_TYPE_MODELER_TOP_BENCHMARK.md")
    plan10 = plan.split("## 10. 实施进度", 1)[1]
    assert "| S0 | done" in plan10
    for i in range(1, 6):
        m = re.search(r"^\| S%d \| ([^|]+) \|" % i, plan10, re.M)
        assert m, "缺 S%d 行" % i
        assert "todo" not in m.group(1) and "done" in m.group(1), (i, m.group(1))
    assert "14 道" in plan or "十四道" in plan
    for needle in ("nf-object-type/1", "nf-object-instance/1", "NF-OBJ-006", "NF-OBJ-028", "NF-OBJ-036",
                   "schema_digest", "instance_digest", "1000", "50", "20", "200", "100", "UI smoke", "未跑",
                   "WinUI", "偏差", "defaulted", "stale", "V6-19", "V6-20"):
        assert needle in plan10, needle
    for needle in ("七面镜子", "五条保证", "14 道内部检验题", "反模式", "实施进度"):
        assert needle in plan, needle
