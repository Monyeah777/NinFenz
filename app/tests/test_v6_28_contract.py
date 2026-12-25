"""V6-28 静态契约：nf-input-mapping/1 schema / 错误码 / core+CLI 接线 / registry+MCP consent / 文档 / §10 / Studio 静态。

14 道检验题映射（实现与证据在 test_v6_28_e2e.py）：
1 schema → test_schema_validate_mapping_and_rejections / test_fixtures
2 contract 绑定 → test_schema_validate_mapping_and_rejections / test_save...
3 错列可见 → test_wrong_columns_have_location_fix_suggestion_and_no_dataset
4 应用正确/V6-22 digest → test_preview_and_apply_reuse_across_files_and_reorder
5 同名换数据只选预设/重排 → test_preview_and_apply_reuse_across_files_and_reorder
6 错列拒绝不落盘 → test_wrong_columns_have_location_fix_suggestion_and_no_dataset
7 可见可改/版本 → test_save_idempotent_versioning_editable_and_visible
8 模板默认可覆盖 → test_template_recipe_default_mapping_visible_overridable
9 生产单留档/旧单不变 → test_order_archive_snapshot_immutability_and_legacy
10 版本/stale → test_save_idempotent... / test_order_archive...
11 值类型定位 source+target → test_wrong_columns... / test_json_source_keys_mapping
12 extra/边界 → test_csv_edge_cases... / test_json... / test_wrong_columns...
13 权限/三面 → test_three_surfaces_same_digest_consent_and_path_safety / test_registry...
14 UI/无障碍 → 本文件 test_studio_static_mapping_service_and_page；UI 实跑未验（S4 partial，§10 如实登记）
"""

from __future__ import annotations

import json
import re

from conftest import FIXTURES, REPO

SCHEMA = REPO / "app" / "schema"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
READ_OPS = ["mapping-validate", "mapping-list", "mapping-show", "mapping-preview", "mapping-order-view"]
WRITE_OPS = ["mapping-save", "mapping-apply", "mapping-archive"]
ALL_OPS = READ_OPS + WRITE_OPS
USED_CODES = ["NF-MAP-101", "NF-MAP-102", "NF-MAP-103", "NF-MAP-104", "NF-MAP-105", "NF-MAP-106", "NF-MAP-107",
              "NF-MAP-108", "NF-MAP-109", "NF-MAP-110", "NF-MAP-111", "NF-MAP-113", "NF-MAP-114", "NF-MAP-115",
              "NF-MAP-117", "NF-MAP-119", "NF-MAP-120", "NF-MAP-122"]
REGISTERED_CODES = ["NF-MAP-%03d" % i for i in range(101, 126)]


def _load(name: str) -> dict:
    return json.loads((SCHEMA / f"{name}.schema.json").read_text(encoding="utf-8"))


def _src(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


def test_mapping_schema_closed_required_fields_and_policies():
    s = _load("nf-input-mapping")
    assert s["$schema"] == DRAFT
    assert s["$id"] == "https://ninfenz.dev/app/schema/nf-input-mapping.schema.json"
    assert s["type"] == "object" and s["additionalProperties"] is False
    assert set(s["required"]) == {
        "schema", "id", "name", "version", "contract_id", "contract_version", "contract_digest",
        "format", "columns", "extra_columns", "mapping_digest", "created_at", "updated_at",
    }
    p = s["properties"]
    assert p["schema"]["const"] == "nf-input-mapping/1"
    assert p["version"]["type"] == "integer" and p["version"]["minimum"] == 1
    assert p["extra_columns"]["enum"] == ["error", "ignore"]
    assert p["format"]["enum"] == ["csv", "json"]
    assert p["mapping_digest"]["pattern"] == "^[0-9a-f]{64}$"
    assert p["contract_digest"]["pattern"] == "^[0-9a-f]{64}$"
    cols = p["columns"]
    assert cols["minItems"] == 1 and cols["maxItems"] == 512
    assert cols["items"]["additionalProperties"] is False
    assert set(cols["items"]["required"]) == {"source", "target"}
    op = _load("nf-input-mapping-operation")
    assert op["required"] == ["schema", "action", "ok"]
    assert op["properties"]["schema"]["const"] == "nf-input-mapping-operation/1"
    assert set(op["properties"]["action"]["enum"]) == {"validate", "save", "list", "show", "preview", "apply", "archive", "order-view"}
    # 新旧 schema 兼容：dataset input_mapping / order input_mappings / recipe-template default_mapping 都是可选
    ds = _load("nf-dataset")
    assert "input_mapping" in ds["properties"] and "input_mapping" not in ds["required"]
    po = _load("nf-production-order")
    assert "input_mappings" in po["properties"] and "input_mappings" not in po["required"]
    for stem in ("nf-recipe", "nf-template"):
        sc = _load(stem)
        assert "default_mapping" in sc["properties"] and "default_mapping" not in sc["required"]
        dm = sc["properties"]["default_mapping"]
        assert dm["additionalProperties"] is False and dm["required"] == ["id"]
        assert dm["properties"]["version"]["type"] == "integer" and dm["properties"]["version"]["minimum"] == 1
    # fixtures：valid 存在、invalid ≥2
    assert (FIXTURES / "schema" / "valid" / "nf-input-mapping" / "minimal.json").is_file()
    assert (FIXTURES / "schema" / "valid" / "nf-input-mapping-operation" / "minimal.json").is_file()
    for stem in ("nf-input-mapping", "nf-input-mapping-operation"):
        assert len(list((FIXTURES / "schema" / "invalid" / stem).glob("*.json"))) >= 2


def test_error_codes_registered_used_and_fixtures_cover():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    for code in REGISTERED_CODES:
        assert code in by, code
        assert by[code]["severity"] == "error" and by[code]["exit"] == 1
        assert by[code]["message"].strip() and by[code]["fix"].strip()
        assert by[code]["code"].startswith("NF-MAP-1"), code
    core = _src("app/core/src/input_mapping.rs")
    cli = _src("app/cli/nf_app/commands/mapping_cmd.py")
    assert "pub const ERROR_CODES" in core and "NF-MAP-125" in core
    used = set(re.findall(r"NF-MAP-\d{3}", core + cli))
    # 103/104/105/106/107/108/110 在 dataset.rs 的映射校验里，也一起扫
    used |= set(re.findall(r"NF-MAP-\d{3}", _src("app/core/src/dataset.rs")))
    assert used <= set(by), sorted(used - set(by))
    for code in USED_CODES:
        assert code in used, code
    exp = json.loads((FIXTURES / "schema" / "invalid" / "EXPECTED.json").read_text(encoding="utf-8"))["fixtures"]
    for rel in ("invalid/nf-input-mapping/inv-missing-required.json", "invalid/nf-input-mapping/inv-bad-extra-policy.json",
                "invalid/nf-input-mapping/inv-empty-columns.json", "invalid/nf-input-mapping-operation/inv-bad-action.json",
                "invalid/nf-input-mapping-operation/inv-missing-required.json", "invalid/nf-input-mapping-operation/inv-ok-type.json"):
        assert rel in exp and exp[rel]["codes"] and set(exp[rel]["codes"]) <= set(by), rel


def test_core_cli_and_schema_wiring():
    assert "pub mod input_mapping;" in _src("app/core/src/lib.rs")
    ops = _src("app/core/src/ops/mod.rs")
    for op in ALL_OPS:
        assert '"%s" => crate::input_mapping::' % op in ops, op
    schema_rs = _src("app/core/src/schema.rs")
    assert '"nf-input-mapping"' in schema_rs and '"nf-input-mapping-operation"' in schema_rs
    assert "nf-input-mapping.schema.json" in schema_rs and "nf-input-mapping-operation.schema.json" in schema_rs
    cli = _src("app/cli/nf_app/cli.py")
    assert "mapping_cmd" in cli and 'add_parser("mapping"' in cli
    for sub in ("validate", "save", "list", "show", "preview", "apply", "archive", "order-view"):
        assert 'leaf(mpsub, "%s"' % sub in cli or 'leaf(mpsub, "%s"' % sub in cli, sub
    core = _src("app/core/src/input_mapping.rs")
    # 无脚本/eval/子进程/网络；不另造 coercion
    for forbidden in ("std::process", "Command::new", "std::net", "reqwest", "eval(", "thread::spawn"):
        assert forbidden not in core, forbidden
    # 写面必须 require_confirm + 走 dataset_import_impl（复用 V6-22）
    assert "dataset_import_impl" in core and "validate_data_mapped" in core
    for fn in ("pub fn mapping_save_op", "pub fn mapping_apply_op", "pub fn mapping_archive_op"):
        seg = core[core.index(fn):]
        nxt = seg.find("\npub fn ", 10)
        body = seg if nxt < 0 else seg[:nxt]
        assert "require_confirm(req)" in body, fn
    # 不另造 dataset digest 公式：只调用 mapped_digests（dataset.rs）
    assert "mapped_digests(" in core and "sha256_hex(" not in core
    # docs
    cli_doc = _src("app/docs/CLI.md")
    con = _src("app/docs/CONTRACT.md")
    assert "nf mapping" in cli_doc and "mapping-apply" in cli_doc and "NF-MAP-110" in cli_doc
    assert "nf-input-mapping/1" in con and "5.39 V6-28" in con and "NF-MAP-101..125" in con


def test_plan_progress_honest():
    plan = _src(".nf-logs/plans/2026-12-15_V6-28_INPUT_MAPPING_TOP_BENCHMARK.md")
    for s in ("S1", "S2", "S3", "S4", "S5"):
        assert re.search(r"\| %s \| (done|partial|todo)" % s, plan), s
    assert "| S1 | done" in plan and "| S2 | done" in plan and "| S3 | done" in plan and "| S5 | done" in plan
    sec10 = plan[plan.index("## 10."):]
    s4 = [ln for ln in sec10.splitlines() if ln.startswith("| S4 |")][0]
    assert "partial" in s4 and "Studio" in s4 and "XamlCompiler" in s4 and "未实跑" in s4 and "consent" in s4 and "partial" in s4
    assert "test_v6_28_e2e.py" in plan and "test_v6_28_contract.py" in plan
    s2 = [ln for ln in sec10.splitlines() if ln.startswith("| S2 |")][0]
    assert "validate_data_mapped" in s2 and "V6-22" in s2 and "NF-MAP-110" in s2
    s3 = [ln for ln in sec10.splitlines() if ln.startswith("| S3 |")][0]
    assert "default_mapping" in s3 and "input_mappings" in s3 and "dataset-verify" in s3


def test_registry_mcp_nf_tools_mapping_ops_and_consent():
    app = REPO / "app"
    tools = json.loads((app / "nf-tools.json").read_text(encoding="utf-8"))
    reg = json.loads((app / "capability-registry.json").read_text(encoding="utf-8"))
    mcp = json.loads((app / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    entries = {e["name"]: e for e in reg["entries"]}
    mtools = {t["name"]: t for t in mcp["tools"]}
    assert mcp["registry_digest"] == reg["registry_digest"] == tools["registry_digest"]
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    for name in READ_OPS:
        assert ops[name]["side_effect"] == "none", name
        e = entries[name]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False, name
        assert e["annotations"]["readOnlyHint"] is True and mtools[name]["annotations"]["readOnlyHint"] is True, name
        assert e["surfaces"]["mcp"]["tool"] == name, name
        assert e["input_schema"]["additionalProperties"] is False, name
        assert name not in caps, name
    for name in WRITE_OPS:
        assert ops[name]["side_effect"] == "fs_write", name
        e = entries[name]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True, name
        assert e["annotations"]["readOnlyHint"] is False and mtools[name]["annotations"]["readOnlyHint"] is False, name
        assert e["input_schema"]["additionalProperties"] is False, name
        assert "confirm" in e["input_schema"]["properties"], name
        assert e["surfaces"]["mcp"]["tool"] == name, name
        assert caps[name] == "edit", name
    assert {"root", "text", "slot", "confirm"} <= set(entries["mapping-apply"]["input_schema"]["properties"])
    assert {"root", "mapping", "confirm"} <= set(entries["mapping-save"]["input_schema"]["properties"])
    assert {"root", "order", "mapping_id", "confirm"} <= set(entries["mapping-archive"]["input_schema"]["properties"])
    assert "mapping-apply" in _src("scripts/nf_capabilities.py") and "mapping-archive" in _src("scripts/nf_capabilities.py")


def test_studio_static_mapping_service_and_page():
    svc = _src("app/windows/src/NFStudio.App.Core/MappingService.cs")
    for op in ALL_OPS:
        assert '"%s"' % op in svc, op
    assert "public CoreResponse Preview(" in svc and "public CoreResponse Apply(" in svc and "public CoreResponse Archive(" in svc
    page_xaml = _src("app/windows/src/NFStudio.App/Pages/MappingPage.xaml")
    page_cs = _src("app/windows/src/NFStudio.App/Pages/MappingPage.xaml.cs")
    for token in ("MappingList", "MappingJsonBox", "DataTextBox", "IssueList", "OrderText", "ConfirmCheck", "DefaultMappingIdBox"):
        assert token in page_xaml and token in page_cs, token
    assert page_xaml.count("AutomationProperties.Name=") >= 12
    assert "LiveSetting=\"Polite\"" in page_xaml and "LiveSetting=\"Assertive\"" in page_xaml
    assert "KeyDown=\"OnMappingKeyDown\"" in page_xaml and "VirtualKey.Enter" in page_cs
    assert "AppServices.Mappings" in page_cs
    app_services = "\n".join(_src(f"app/windows/src/NFStudio.App/{n}") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "MappingService? Mappings" in app_services and "new MappingService(_client, home)" in app_services
    assert "OnMapping" in _src("app/windows/src/NFStudio.App/MainWindow.xaml") and "typeof(MappingPage)" in _src("app/windows/src/NFStudio.App/MainWindow.xaml.cs")
    # 错列提示显示 source/target/fix/suggestion，不只颜色
    assert "source_column" in page_cs and "target_column" in page_cs and "suggestion" in page_cs and "fix" in page_cs
    # 页面不另造 schema/digest 规则
    for forbidden in ("sha256", "Sha256", "NF-MAP-", "InputMappingDigest"):
        assert forbidden not in page_cs, forbidden
    # S4 如实：不能把未跑的 UI 写成实测通过
    plan = _src(".nf-logs/plans/2026-12-15_V6-28_INPUT_MAPPING_TOP_BENCHMARK.md")
    sec10 = plan[plan.index("## 10."):]
    s4 = [ln for ln in sec10.splitlines() if ln.startswith("| S4 |")][0]
    assert "partial" in s4 and "WinUI 全量构建被环境 XamlCompiler.exe 阻塞" in s4 and "UI 未实跑" in s4 and "未做读屏实测" in s4
