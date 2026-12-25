"""V6-14 组合工作台契约静态核对：schema digest/错误码/来源链/工具面/Studio 链接/fixtures。"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from conftest import REPO


def _family_src(stem: str) -> str:
    """读取 facade 及其拆分出的同族子模块源码（静态实现断言合并检查，不降低断言强度）。"""
    root = REPO / "desktop" / "src" / "core"
    return chr(10).join(p.read_text(encoding="utf-8") for p in sorted(root.glob(stem + "*.py")))


SCHEMA = REPO / "app" / "schema"
HEX = "^[0-9a-f]{64}$"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = ["nf-combo-workbench", "nf-combo-workbench-solve", "nf-combo-workbench-list",
         "nf-combo-workbench-catalog"]
PY_OPS = {"combo-workbench-catalog": "none", "combo-workbench-list": "none",
          "combo-workbench-show": "none", "combo-workbench-solve": "none",
          "combo-workbench-materialize-preview": "none", "combo-workbench-save": "fs_write",
          "combo-workbench-materialize": "fs_write", "combo-workbench-create-order": "fs_write",
          # V6-15 组合相容性报告（同一 PY_OPS 面：只读生成/list/show；写 save/ack）
          "combo-workbench-compat": "none", "combo-workbench-compat-list": "none",
          "combo-workbench-compat-show": "none", "combo-workbench-compat-save": "fs_write",
          "combo-workbench-compat-ack": "fs_write"}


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


def test_schema_ids_refs_and_closed_objects():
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
    order = _load("nf-production-order")
    cw = order["properties"]["combo_workbench"]
    assert cw["type"] == ["object", "null"] and cw["additionalProperties"] is False
    assert {"workbench_id", "workbench_revision", "selection_digest", "combo_digest",
            "certificate_digest", "source_packs", "extra_modules", "extra_assets"} <= set(cw["required"])
    assert "combo_workbench" not in order["required"], "可选加法：旧生产单仍合法"


def test_digest_named_fields_are_64_lower_hex():
    seen = set()
    for n in NAMES:
        s = _load(n)
        for node in _walk(s):
            props = node.get("properties")
            if not isinstance(props, dict):
                continue
            for field, sub in props.items():
                if not (field == "digest" or field.endswith("_digest")):
                    continue
                if isinstance(sub, dict) and "$ref" in sub:
                    sub = _resolve(s, sub["$ref"])
                if field == "engine_certificate_digest":
                    continue  # 引擎 nf-combo/1 证书自身 digest 是 32hex；另在下方断言
                if not isinstance(sub, dict) or sub.get("type") not in ("string", ["string", "null"]):
                    continue
                assert sub.get("pattern") == HEX, (n, field, sub)
                seen.add(field)
    assert {"selection_digest", "combo_digest", "certificate_digest", "stored_combo_digest",
            "current_combo_digest"} <= seen
    # 证书自身的 32hex engine digest 原样嵌在 result.certificate（不受本地 digest 字段约束）
    s = _load("nf-combo-workbench")
    defs = s["$defs"]
    eng = defs["result"]["properties"]["engine_certificate_digest"]
    eng = _resolve(s, eng["$ref"]) if "$ref" in eng else eng
    assert eng["pattern"] == "^[0-9a-f]{32}$"
    assert defs["result"]["properties"]["combo_digest"]["$ref"] == "#/$defs/hex64"
    assert defs["derived_from"]["properties"]["certificate_digest"]["$ref"] == "#/$defs/hex64"
    assert defs["derived_from"]["properties"]["engine"]["const"] == "pack_combo.combine"
    assert defs["derived_from"]["properties"]["certificate_schema"]["const"] == "nf-combo/1"
    assert set(defs["result"]["required"]) >= {"legal", "engine_legal", "combo_digest", "union", "dedupe",
                                               "usage", "layer_stacks", "gaps", "certificate"}
    gap_kinds = set(defs["gap"]["properties"]["kind"]["enum"])
    assert {"unknown_pack", "unknown_module", "module_ambiguous", "module_source_conflict",
            "module_missing_contract", "dependency_dangling", "event_unbridged",
            "event_unpublished", "reference_unresolved", "asset_unresolved"} == gap_kinds
    assert set(defs["gap"]["required"]) == {"kind", "target", "detail", "fix"}


def test_digest_formulas_match_code_and_contract_docs():
    src = _family_src("combo_workbench")
    assert 'SELECTION_SCHEMA = "nf-combo-selection/1"' in src
    assert "def selection_digest(" in src and "canonical_digest({\"schema\": SELECTION_SCHEMA, **sel})" in src
    assert "def _combo_digest_of(" in src and "return canonical_digest(cert)" in src
    assert "from core import pack_combo as pc" in src and "pc.combine(" in src
    assert "pc.materialize(" in src and "pc.combo_register(" in src
    contract = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "### 5.24 V6-14 组合工作台" in contract
    assert "selection_digest = sha256(canonical({schema:\"nf-combo-selection/1\",packs,modules,assets}))" in contract
    assert "combo_digest = sha256(canonical(result.certificate))" in contract
    assert "NF-CWB-002" in contract and "NF-CWB-005" in contract
    cli = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 11. `nf combine workbench` 子命令（V6-14 组合工作台）" in cli
    for verb in ("new", "edit", "save", "solve", "materialize", "create-order", "list", "show", "catalog"):
        assert "`" + verb in cli
    combos = (REPO / "docs" / "combos.md").read_text(encoding="utf-8")
    assert "## 组合工作台（V6-14）" in combos and "selection_digest" in combos


def test_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    for i in range(1, 13):
        code = "NF-CWB-%03d" % i
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip()
    used = set()
    for rel in ("desktop/src/core/combo_workbench.py", "scripts/nf_commands/combine.py"):
        text = _family_src("combo_workbench") if rel.endswith("combo_workbench.py") else (REPO / rel).read_text(encoding="utf-8")
        used |= set(re.findall(r"NF-CWB-\d{3}", text))
    assert used and used <= set(by), sorted(used - set(by))
    for code in ("NF-CWB-002", "NF-CWB-004", "NF-CWB-005", "NF-CWB-006", "NF-CWB-007", "NF-CWB-012"):
        assert code in used, code


def test_manifest_registry_mcp_capabilities_agree():
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = {e["name"]: e for e in reg["entries"]}
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    mtools = {t["name"]: t for t in mcp["tools"]}
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert mcp["registry_digest"] == reg["registry_digest"] == tools["registry_digest"]
    assert ops["combo-workbench-list"]["side_effect"] == "none"
    for name, effect in PY_OPS.items():
        assert name in ops and ops[name]["side_effect"] == effect, name
        e = entries[name]
        assert e["surfaces"]["mcp"]["tool"] == name and name in mtools
        if effect == "none":
            assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
            assert e["annotations"]["readOnlyHint"] is True and mtools[name]["annotations"]["readOnlyHint"] is True
        else:
            assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
            assert caps[name] == "edit" and e["annotations"]["readOnlyHint"] is False
            assert mtools[name]["annotations"]["readOnlyHint"] is False
    sys.path.insert(0, str(REPO / "desktop" / "src"))
    from core import combo_workbench
    assert set(PY_OPS) == set(combo_workbench.PY_OPS)
    # nf_op 只放行只读面：写能力不得从 nf_op 绕过
    opsrc = (REPO / "desktop" / "src" / "core" / "mcp_ops.py").read_text(encoding="utf-8")
    assert "py_ops.is_python_op(name)" in opsrc and "py_ops.run(name, args)" in opsrc
    assert "def _tool_py_op" in opsrc
    py_src = (REPO / "desktop" / "src" / "core" / "py_ops.py").read_text(encoding="utf-8")
    assert "combo-workbench-" in py_src and "from core import combo_workbench as cw" in py_src


def test_order_schema_and_rust_editable_fields():
    src = (REPO / "app" / "core" / "src" / "production_order.rs").read_text(encoding="utf-8")
    m = re.search(r"pub const EDITABLE_FIELDS: &\[&str\] = &\[(.*?)\];", src, re.S)
    assert m and '"combo_workbench"' in m.group(1)
    frozen = re.search(r"fn frozen_content\(order: &Value\) -> Value \{(.*?)\n\}", src, re.S)
    assert frozen and "combo_workbench" not in frozen.group(1), "来源链不进 frozen_digest（保持既有 release digest 口径）"


def test_schema_fixtures_cover_new_schemas():
    for n in NAMES:
        assert list((REPO / "app" / "fixtures" / "schema" / "valid" / n).glob("*.json")), n
        assert len(list((REPO / "app" / "fixtures" / "schema" / "invalid" / n).glob("*.json"))) >= 2, n
    assert (REPO / "app" / "fixtures" / "schema" / "valid" / "nf-production-order" / "with-combo-workbench.json").is_file()


def test_cli_parser_exposes_workbench_verbs():
    nf = (REPO / "scripts" / "nf.py").read_text(encoding="utf-8")
    assert 'cbsub.add_parser("workbench"' in nf
    section = nf.split('cb_wb = cbsub.add_parser("workbench"', 1)[1].split('dc = sub.add_parser("decide"', 1)[0]
    for verb in ("catalog", "list", "show", "new", "edit", "save", "solve", "materialize", "create-order"):
        assert '"%s"' % verb in section, verb
    combine = (REPO / "scripts" / "nf_commands" / "combine.py").read_text(encoding="utf-8")
    assert 'if sub == "workbench":' in combine and "def _run_workbench" in combine
    assert "confirm=bool(getattr(args, \"confirm\", False))" in combine


def test_studio_page_links_and_accessibility_static():
    app = REPO / "app" / "windows" / "src"
    xaml = (app / "NFStudio.App" / "Pages" / "ComboWorkbenchPage.xaml").read_text(encoding="utf-8")
    cs = (app / "NFStudio.App" / "Pages" / "ComboWorkbenchPage.xaml.cs").read_text(encoding="utf-8")

    import xml.etree.ElementTree as _ET
    _rw = _ET.parse(app / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot()
    _rtext = "\n".join((v.text or "").replace("\r", "").replace("\n", "\\n") for d in _rw.findall("data") for v in [d.find("value")] if v is not None)
    cs = cs + "\n" + _rtext
    svc = (app / "NFStudio.App.Core" / "ComboWorkbenchService.cs").read_text(encoding="utf-8")
    services = "\n".join((app / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    main_xaml = (app / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    main_cs = (app / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    for needle in ("PacksList", "ModulesList", "AssetsList", "SearchBox", "UnionText", "DedupeText",
                   "UsageText", "GapsList", "NewButton", "SaveButton", "PreviewButton",
                   "MaterializeButton", "CreateOrderButton", "ConfirmWriteCheck", "ConfirmOrderCheck",
                   "RevisionBox", "ShowRevisionButton", "OpenOrderButton", "AutomationProperties.Name",
                   'SelectionMode="Multiple"'):
        assert needle in xaml, needle
    assert xaml.count("AutomationProperties.Name=") >= 20
    for needle in ("_selPacks", "_selModules", "_selAssets", "OnPreview", "OnMaterialize",
                   "OnCreateOrder", "OnSave", "OnShowRevision", "nf://order/", "recipe card",
                   "expected_revision"):
        assert needle in cs, needle
    assert 'ArgumentList.Add("combine")' in svc and 'ArgumentList.Add("workbench")' in svc
    assert 'ArgumentList.Add("--json")' in svc and '"--confirm"' in svc
    assert "ProcessRunner.Run" in svc and 'Path.Combine(repo, "scripts", "nf.py")' in svc, "Studio 服务只桥接同一 CLI/核心，不另造求解规则"
    assert "--confirm" in svc
    assert "ComboWorkbenchService? ComboWorkbenches" in services and "new ComboWorkbenchService(" in services
    assert "ComboNav" in main_xaml and "OnCombo" in main_xaml and "typeof(ComboWorkbenchPage)" in main_cs
    # 服务不另造求解规则：桥接同一 CLI/核心；找不到时 fail-closed
    assert "NF-E-005" in svc and "NF_REPO_ROOT" in svc


def test_repo_core_imports_workbench_py_ops_in_manifest():
    sys.path.insert(0, str(REPO / "scripts"))
    sys.path.insert(0, str(REPO / "desktop" / "src"))
    import nf_tools
    from core import combo_workbench
    _combo_face = {k: v for k, v in nf_tools.PY_OPS.items() if k.startswith("combo-workbench-")}
    assert _combo_face == combo_workbench.PY_OPS == PY_OPS
    assert "combo-workbench-list" in nf_tools.parse_doc(REPO)
