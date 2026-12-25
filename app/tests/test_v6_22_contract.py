"""V6-22 静态契约：schema/错误码/公式/工具面/CLI/Studio/夹具/§10。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = [
    "nf-dataset-contract", "nf-dataset", "nf-dataset-slot", "nf-dataset-binding",
    "nf-dataset-contract-check", "nf-dataset-check", "nf-dataset-verify",
    "nf-dataset-binding-check", "nf-dataset-swap", "nf-dataset-reassemble",
    "nf-dataset-manifest", "nf-dataset-operation",
]
READ_OPS = [
    "dataset-contract-validate", "dataset-contract-list", "dataset-contract-show",
    "dataset-validate", "dataset-show", "dataset-list", "dataset-verify",
    "dataset-slot-list", "dataset-slot-show", "dataset-binding-validate",
    "dataset-binding-list", "dataset-binding-show", "dataset-swap-preview",
    "dataset-reassemble", "dataset-manifest", "dataset-order-view", "dataset-output-show",
]
WRITE_OPS = [
    "dataset-contract-register", "dataset-import", "dataset-slot-save",
    "dataset-binding-save", "dataset-swap", "dataset-output-save",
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
        cur = cur[part.replace("~1", "/").replace("~0", "~")]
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
    c = _load("nf-dataset-contract")
    assert c["properties"]["schema"]["const"] == "nf-dataset-contract/1"
    assert set(c["required"]) == {"schema", "id", "title", "version", "columns", "contract_digest"}
    col = c["$defs"]["column"]
    assert set(col["properties"]["type"]["enum"]) == {"string", "integer", "number", "boolean", "date", "enum"}
    assert set(col["required"]) == {"name", "type"}
    for key in ("required", "enum", "minimum", "maximum", "min_length", "max_length", "pattern", "unique"):
        assert key in col["properties"], key
    ds = _load("nf-dataset")
    assert set(ds["required"]) == {"schema", "id", "slot", "contract_id", "contract_version", "contract_digest",
                                   "schema_digest", "format", "source_digest", "source_name", "columns",
                                   "row_count", "rows_digest", "dataset_digest", "defaulted", "issues", "rows"}
    assert ds["properties"]["id"]["pattern"] == "^ds_[a-z0-9]{16}$"
    assert set(ds["properties"]["format"]["enum"]) == {"csv", "json"}
    assert ds["properties"]["row_count"]["minimum"] == 1
    assert ds["$defs"]["issue"]["required"] == ["code", "path", "message", "fix", "severity"]
    assert ds["$defs"]["issue"]["properties"]["code"]["pattern"] == "^NF-DS-[0-9]{3}$"
    slot = _load("nf-dataset-slot")
    assert slot["properties"]["schema"]["const"] == "nf-dataset-slot/1"
    assert "oneOf" in slot["properties"]["dataset_id"]
    b = _load("nf-dataset-binding")
    assert set(b["properties"]["target"]["properties"]["kind"]["enum"]) == {"text", "table", "chart"}
    assert set(b["properties"]["scope"]["required"]) == {"columns", "rows"}
    assert "oneOf" in b["$defs"]["rows"]
    op = _load("nf-dataset-operation")
    assert set(op["properties"]["action"]["enum"]) == {"register-contract", "import-dataset", "save-slot",
                                                       "save-binding", "swap", "save-output"}
    assert op["properties"]["ok"]["const"] is True
    for n in ("nf-dataset-check", "nf-dataset-swap", "nf-dataset-verify", "nf-dataset-binding-check"):
        assert "valid" in _load(n)["properties"] or "can_swap" in _load(n)["properties"] or "verdict" in _load(n)["properties"]
    # every *_digest property is 64hex (directly or via null oneOf)
    for name in NAMES:
        s = _load(name)
        for node in _walk(s):
            props = node.get("properties")
            if not isinstance(props, dict):
                continue
            for field, sub in props.items():
                if not field.endswith("_digest") or sub.get("type") == "boolean":
                    continue
                cands = sub.get("oneOf") or [sub]
                ok = False
                for cand in cands:
                    if cand.get("type") == "null":
                        continue
                    if cand.get("$ref"):
                        cand = _resolve(s, cand["$ref"])
                    if cand.get("pattern") == "^[0-9a-f]{64}$":
                        ok = True
                assert ok, (name, field, sub)


def test_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    codes = ["NF-DS-%03d" % i for i in range(1, 30)] + ["NF-DS-%03d" % i for i in range(101, 122)]
    for code in codes:
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip(), code
    assert by["NF-DS-012"]["exit"] == 2 and by["NF-DS-013"]["exit"] == 3 and by["NF-DS-014"]["exit"] == 3
    assert by["NF-DS-021"]["exit"] == 3 and by["NF-DS-105"]["exit"] == 1 and by["NF-DS-115"]["exit"] == 1
    assert by["NF-DS-120"]["exit"] == 1
    assert by["NF-DS-121"]["severity"] == "warn" and by["NF-DS-121"]["exit"] == 0
    src = _src("app/core/src/dataset.rs") + _src("app/cli/nf_app/commands/dataset_cmd.py")
    used = set(re.findall(r"NF-DS-\d{3}", src))
    assert used <= set(by), sorted(used - set(by))
    for code in codes:
        assert code in used, code
    assert "pub const ERROR_CODES" in _src("app/core/src/dataset.rs")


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
        assert e["input_schema"].get("x-schema-source") == "core-handler", name
    fx = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    blob = json.dumps(fx, ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData", "mon_7"):
        assert leaked not in blob, leaked
    for name in WRITE_OPS:
        assert name in fx["examples"], name
        assert fx["examples"][name][0]["input"]["root"] == "$TMP/root"
        assert not fx["examples"][name][0]["name"].endswith("-input-shape")
    for name in ("dataset-contract-list", "dataset-manifest", "dataset-order-view"):
        assert entries[name]["input_schema"]["required"][0] == "root"
    assert entries["dataset-import"]["input_schema"]["required"] == ["confirm", "contract_id", "root", "slot", "text"] or set(entries["dataset-import"]["input_schema"]["required"]) == {"root", "contract_id", "text", "slot", "confirm"}
    assert set(entries["dataset-swap"]["input_schema"]["required"]) == {"root", "slot", "dataset_id", "confirm"}
    assert entries["dataset-reassemble"]["input_schema"]["properties"]["binding_ids"]["type"] == "array"
    assert entries["dataset-validate"]["input_schema"]["properties"]["format"]["enum"] == ["csv", "json"]
    # V6-05 / V6-16 可选 datasets[] 互引
    assert entries["order-can-build"]["input_schema"]["properties"]["datasets"]["type"] == "array"
    assert entries["run-lock-build"]["input_schema"]["properties"]["datasets"]["type"] == "array"
    assert "datasets" in json.loads((SCHEMA / "nf-run-lock.schema.json").read_text(encoding="utf-8"))["properties"]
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
    for sample in ("sales_contract.json", "sales.csv", "sales_v2.csv", "sales.json",
                   "sales_bad_amount.csv", "sales_bad_missing_col.csv", "sales_bad_dup_header.csv",
                   "binding_text.json", "binding_table.json", "binding_chart.json"):
        assert (REPO / "app" / "fixtures" / "dataset" / sample).is_file(), sample


def test_docs_formula_contract_and_cli_registered():
    contract = _src("app/docs/CONTRACT.md")
    assert "### 5.33 V6-22 数据槽位（Dataset Slot）" in contract
    for t in ("nf-dataset-contract/1", "nf-dataset/1", "nf-dataset-slot/1", "nf-dataset-binding/1",
              "nf-dataset-check/1", "nf-dataset-swap/1", "nf-dataset-reassemble/1", "nf-dataset-manifest/1",
              "nf-dataset-operation/1", "nf-run-lock/1"):
        assert t in contract, t
    for formula in (
        'contract_digest = sha256(canonical(contract 去掉 contract_digest))',
        'schema_digest = sha256(canonical({schema:"nf-dataset-schema/1",contract_id,contract_version,columns,primary_key}))',
        'row_digest = sha256(canonical({schema:"nf-dataset-row/1",columns,values}))',
        'rows_digest = sha256(canonical({schema:"nf-dataset-rows/1",row_count,row_digests[]}))',
        'dataset_digest = sha256(canonical({schema:"nf-dataset-digest/1",schema_digest,contract_digest,format,source_digest,columns,row_count,rows_digest}))',
        'binding_digest = sha256(canonical(binding 去掉 binding_digest 与 sample_rendering))',
    ):
        assert formula in contract, formula
    for needle in ("NF-DS-001", "NF-DS-005", "NF-DS-012", "NF-DS-013", "NF-DS-014", "NF-DS-105", "NF-DS-115",
                   "NF-DS-120", "NF-DS-121", "dataset-import", "dataset-swap", "dataset-reassemble",
                   "DatasetPage", "DatasetService", "V6-21", "V6-19", "V6-16", "V6-10", "V6-05",
                   "consent_required", "order-can-build", "run-lock-build", "datasets[]", "output_digest",
                   "binding_digest", "dataset_digest", "rows_digest", "schema_digest", "formula_safe"):
        assert needle in contract, needle
    cli = _src("app/docs/CLI.md")
    assert "## 18. `nf dataset` 子命令（V6-22 数据槽位 Dataset Slot）" in cli
    for needle in ("nf dataset contract validate", "nf dataset contract save", "nf dataset validate",
                   "nf dataset import", "nf dataset show", "nf dataset verify", "nf dataset slot save",
                   "nf dataset bind validate", "nf dataset bind save", "nf dataset swap preview",
                   "nf dataset swap apply", "nf dataset reassemble", "nf dataset output save",
                   "nf dataset manifest", "nf dataset order-view", "--confirm",
                   "dataset-import", "dataset-swap", "NF-DS-012", "NF-DS-105", "NF-DS-120",
                   "schema_digest", "output_digest"):
        assert needle in cli, needle
    rs = _src("app/core/src/dataset.rs")
    for fn in ("pub fn dataset_contract_validate_op", "pub fn dataset_contract_register_op",
               "pub fn dataset_validate_op", "pub fn dataset_import_op", "pub fn dataset_show_op",
               "pub fn dataset_list_op", "pub fn dataset_verify_op", "pub fn dataset_slot_save_op",
               "pub fn dataset_binding_validate_op", "pub fn dataset_binding_save_op",
               "pub fn dataset_swap_preview_op", "pub fn dataset_swap_op", "pub fn dataset_reassemble_op",
               "pub fn dataset_output_save_op", "pub fn dataset_output_show_op",
               "pub fn dataset_manifest_op", "pub fn dataset_order_view_op",
               "fn analyze_contract", "fn parse_csv_records", "fn validate_data", "fn analyze_binding",
               "fn resolve_binding_value", "fn reassemble_value", "fn swap_value", "fn verify_dataset_value",
               "pub fn dataset_integrity_problem", "pub const ERROR_CODES"):
        assert fn in rs, fn
    mod = _src("app/core/src/ops/mod.rs")
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '" => crate::dataset::' in mod, op
    assert "pub mod dataset;" in _src("app/core/src/lib.rs")
    csrc = _src("app/cli/nf_app/cli.py")
    ccmd = _src("app/cli/nf_app/commands/dataset_cmd.py")
    assert "dataset_cmd" in csrc and "dataset_cmd.cmd_contract_validate" in csrc and "dataset_cmd.cmd_import" in csrc
    assert "def cmd_contract_validate" in ccmd and "def cmd_import" in ccmd and "def cmd_bind_save" in ccmd and "def cmd_swap_apply" in ccmd
    for verb in ("contract", "validate", "import", "show", "list", "verify", "slot", "bind", "swap",
                 "reassemble", "output", "manifest", "order-view"):
        assert '"' + verb + '"' in csrc, verb
    ft = _src("scripts/nf_tools.py")
    for op in READ_OPS:
        assert '"' + op + '"' in ft, op
    for op in WRITE_OPS:
        assert '"' + op + '"' in ft and '"' + op + '"' in _src("protocol/capabilities.json"), op
    # can-build / run-lock 集成
    cb = _src("app/core/src/can_build.rs")
    assert "dataset_integrity_problem" in cb and "dataset_missing" in cb and "dataset_invalid" in cb
    assert "datasets: Option<&[Value]>" in cb
    rl = _src("app/core/src/run_lock.rs")
    assert "build_lock_value_with_datasets" in rl and "NF-LOCK-017" in rl and '"datasets"' in rl


def test_studio_dataset_ui_static_accessibility_and_links():
    app = REPO / "app" / "windows" / "src"
    xaml = (app / "NFStudio.App" / "Pages" / "DatasetPage.xaml").read_text(encoding="utf-8")
    cs = (app / "NFStudio.App" / "Pages" / "DatasetPage.xaml.cs").read_text(encoding="utf-8")
    svc = (app / "NFStudio.App.Core" / "DatasetService.cs").read_text(encoding="utf-8")
    apps = "\n".join((app / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    main = (app / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    maincs = (app / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    for needle in ("ContractList", "ContractColumnsBox", "ContractPrimaryKeyBox", "ContractDigestText",
                   "ContractIssueList", "RefreshContractsButton", "NewContractButton", "ValidateContractButton",
                   "SaveContractButton", "DataTextBox", "DataFileBox", "DataFormatBox", "DataSlotBox",
                   "ValidateDataButton", "ImportButton", "DatasetList", "RefreshDatasetsButton",
                   "DatasetDigestText", "DatasetIssueList", "VerifyDatasetButton", "SlotList", "SlotShowText",
                   "SlotSaveButton", "SlotDatasetBox", "BindingList", "BindingIdBox", "BindingKindBox",
                   "BindingRefBox", "BindingColumnsBox", "BindingRowsModeBox", "BindingRowsValueBox",
                   "BindingTemplateBox", "BindingXBox", "BindingYBox", "BindingSeriesBox", "BindingLabelBox",
                   "ValidateBindingButton", "SaveBindingButton", "BindingDigestText", "BindingPreviewText",
                   "BindingIssueList", "SwapDatasetBox", "SwapPreviewButton", "SwapApplyButton",
                   "SwapResultText", "SwapIssueList", "ReassembleButton", "CompareOldBox", "ReassembleText",
                   "OutputDigestText", "SaveOutputButton", "OutputOutBox", "OutputResultText",
                   "ManifestButton", "ManifestText", "ConfirmCheck", "StatusText", "ErrorText",
                   "AutomationProperties.LiveSetting", "KeyDown=", "（需确认）", "必填"):
        assert needle in xaml, needle
    assert xaml.count("AutomationProperties.Name=") >= 45
    assert "读屏" in cs and "不只颜色" in cs
    for needle in ("OnBack", "OnRefreshContracts", "OnContractSelected", "OnContractKeyDown", "OnNewContract",
                   "OnValidateContract", "OnSaveContract", "OnBrowseData", "OnValidateData", "OnImport",
                   "OnRefreshDatasets", "OnDatasetSelected", "OnDatasetKeyDown", "OnVerifyDataset",
                   "OnRefreshSlots", "OnSlotSelected", "OnSlotKeyDown", "OnSlotSave", "OnRefreshBindings",
                   "OnBindingSelected", "OnBindingKeyDown", "OnNewBinding", "OnValidateBinding", "OnSaveBinding",
                   "OnSwapPreview", "OnSwapApply", "OnReassemble", "OnSaveOutput", "OnManifest",
                   "BuildContractDraft", "BuildBindingDraft", "ShowIssues", "ResolvedText", "ConfirmCheck",
                   "AutomationProperties", "LiveSetting", "dataset_digest", "rows_digest", "schema_digest",
                   "output_digest", "binding_digest", "swap", "n/a"):
        assert needle in cs or needle in svc or needle in xaml, needle
    methods = ("ContractList", "ContractShow", "ContractValidate", "ContractRegister", "ValidateData",
               "ValidateDataWithContract", "Import", "DatasetShow", "DatasetList", "DatasetVerify",
               "SlotList", "SlotShow", "SlotSave", "BindingValidate", "BindingSave", "BindingList",
               "BindingShow", "SwapPreview", "SwapApply", "Reassemble", "OutputSave", "OutputShow",
               "Manifest", "OrderView")
    for m in methods:
        assert "public CoreResponse " + m + "(" in svc, m
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '"' in svc, op
    assert "DatasetService? Datasets" in apps and "new DatasetService(_client, home)" in apps
    assert "_next.Datasets = new DatasetService(_client, home);" in apps
    assert "DatasetNav" in main and "OnDataset" in main and "DatasetPage" in maincs


def test_plan_progress_no_todo_rows_and_14_checks():
    plan = _src(".nf-logs/plans/2026-12-15_V6-22_DATASET_SLOT_TOP_BENCHMARK.md")
    plan10 = plan.split("## 10. 实施进度", 1)[1]
    assert "| S0 | done" in plan10
    for i in range(1, 6):
        m = re.search(r"^\| S%d \| ([^|]+) \|" % i, plan10, re.M)
        assert m, "缺 S%d 行" % i
        assert "todo" not in m.group(1) and "done" in m.group(1), (i, m.group(1))
    assert "14 道" in plan or "十四道" in plan
    for needle in ("nf-dataset-contract/1", "nf-dataset/1", "nf-dataset-binding/1", "NF-DS-005", "NF-DS-012",
                   "NF-DS-105", "NF-DS-115", "NF-DS-120", "NF-DS-121", "dataset_digest", "rows_digest",
                   "schema_digest", "output_digest", "binding_digest", "swap", "same_as_previous", "can_swap",
                   "UI smoke", "未跑", "WinUI", "偏差", "遗留", "V6-21", "V6-19", "V6-16", "V6-10", "V6-05",
                   "0.115", "0.083", "0.020", "0.131", "XamlCompiler", "NFStudio.App.Core", "测试命令"):
        assert needle in plan10, needle
    for needle in ("七面镜子", "五条保证", "14 道内部检验题", "反模式", "实施进度"):
        assert needle in plan, needle
