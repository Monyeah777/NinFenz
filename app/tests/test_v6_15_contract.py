"""V6-15 组合相容性报告契约静态核对：schema/摘要公式/错误码/工具面/CLI/Studio 链接/fixtures/§10。"""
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
NAMES = ["nf-combo-compat", "nf-combo-compat-list"]
PY_OPS = {
    "combo-workbench-compat": "none",
    "combo-workbench-compat-list": "none",
    "combo-workbench-compat-show": "none",
    "combo-workbench-compat-save": "fs_write",
    "combo-workbench-compat-ack": "fs_write",
}
COMPAT_READ = ["combo-workbench-compat", "combo-workbench-compat-list", "combo-workbench-compat-show"]
COMPAT_WRITE = ["combo-workbench-compat-save", "combo-workbench-compat-ack"]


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
    s = _load("nf-combo-compat")
    props = s["properties"]
    assert set(s["required"]) == {"schema", "id", "report_digest", "state", "workbench_ref", "generated_from",
                                  "findings", "delivery_coverage", "summary", "acks", "disclaimer"}
    assert props["schema"]["const"] == "nf-combo-compat/1"
    assert props["id"]["pattern"] == "^ccp_[0-9a-f]{16}$"
    assert set(props["state"]["enum"]) == {"blocked", "warn", "ok", "stale"}
    assert set(s["$defs"]["finding"]["properties"]["category"]["enum"]) == {
        "id_conflict", "slot_conflict", "dependency", "license", "delivery"}
    assert set(s["$defs"]["finding"]["properties"]["severity"]["enum"]) == {"hard", "soft", "info"}
    assert set(s["$defs"]["coverage"]["properties"]["status"]["enum"]) == {"covered", "partial", "uncovered"}
    assert set(s["$defs"]["evidence"]["properties"]["kind"]["enum"]) == {
        "source_pack", "module", "asset", "certificate", "output", "outputs_index", "protocol"}
    # 每条 finding 必填字段 + 无空 fix/空证据
    req = set(s["$defs"]["finding"]["required"])
    assert {"category", "severity", "code", "message", "fix", "path", "target", "evidence"} <= req
    assert s["$defs"]["finding"]["properties"]["fix"]["minLength"] == 1
    assert s["$defs"]["finding"]["properties"]["message"]["minLength"] == 1
    assert s["$defs"]["finding"]["properties"]["path"]["minLength"] == 1
    assert s["$defs"]["finding"]["properties"]["evidence"]["minItems"] == 1
    assert s["$defs"]["finding"]["properties"]["code"]["pattern"] == "^NF-CC-[0-9]{3}$"
    # workbench_ref 四件套 + generated_from 摘要字段
    wb = s["properties"]["workbench_ref"]
    assert set(wb["required"]) == {"workbench_id", "workbench_revision", "selection_digest", "combo_digest"}
    gf = s["properties"]["generated_from"]
    assert set(gf["required"]) == {"certificate_digest", "engine_certificate_digest", "source_digests", "metadata_digest"}
    assert set(s["properties"]["summary"]["required"]) >= {"hard", "soft", "info", "can_materialize", "can_create_order"}
    acks = s["$defs"]["ack"]
    assert set(acks["required"]) == {"finding_id", "report_digest", "at", "by"} and acks["additionalProperties"] is False
    # 报告与同步冲突 nf-conflict 无关（不复用其 schema/字段）
    conflict = _load("nf-conflict")
    assert conflict["title"] != s["title"] and "local_digest" not in props and "remote_digest" not in props
    assert "nf-conflict" not in _family_src("combo_compat")


def test_digest_fields_are_64_lower_hex():
    s = _load("nf-combo-compat")
    seen = set()

    def kind(node, name):
        if "$ref" in node:
            node = _resolve(s, node["$ref"])
        if name == "engine_certificate_digest":
            return node.get("pattern")
        return node.get("pattern")

    for node in _walk(s):
        props = node.get("properties")
        if not isinstance(props, dict):
            continue
        for field, sub in props.items():
            if not (field == "digest" or field.endswith("_digest") or field == "digest"):
                continue
            if field == "engine_certificate_digest":
                continue
            pat = kind(sub, field)
            if pat is None and isinstance(sub, dict) and "$ref" in sub:
                pat = _resolve(s, sub["$ref"]).get("pattern")
            if pat is not None:
                assert pat == HEX, (field, sub)
                seen.add(field)
    for f in ("report_digest", "selection_digest", "combo_digest", "certificate_digest", "metadata_digest"):
        assert f in seen, f
    assert s["properties"]["generated_from"]["properties"]["engine_certificate_digest"]["pattern"] == "^[0-9a-f]{32}$"
    src = _family_src("combo_compat")
    assert "def report_digest_of(" in src
    assert '"schema": doc.get("schema")' in src and '"disclaimer": doc.get("disclaimer")' in src
    assert '"acks"' not in src.split("def report_digest_of", 1)[1].split("return cw.canonical_digest", 1)[0], \
        "report_digest 不得包含 acks"
    assert '"state"' not in src.split("def report_digest_of", 1)[1].split("return cw.canonical_digest", 1)[0]
    contract = _src("app/docs/CONTRACT.md")
    assert "### 5.26 V6-15 组合相容性报告（`nf-combo-compat/1`）" in contract
    assert "report_digest = sha256(canonical({schema:\"nf-combo-compat/1\",workbench_ref,generated_from,findings,delivery_coverage,disclaimer}))" in contract
    assert 'id = "ccp_" + report_digest[:16]' in contract
    assert "acks/state/summary/fresh/时间不进 digest" in contract
    assert "NF-CC-004" in contract and "NF-CC-005" in contract and "NF-CC-006" in contract
    combos = _src("docs/combos.md")
    assert "## 组合相容性报告（V6-15）" in combos and "report_digest" in combos and "NF-CC-004" in combos


def test_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    for i in range(1, 13):
        code = "NF-CC-%03d" % i
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip()
    compat_src = _family_src("combo_compat")
    combine_src = _src("scripts/nf_commands/combine.py")
    used = set(re.findall(r"NF-CC-\d{3}", compat_src)) | set(re.findall(r"NF-CC-\d{3}", combine_src))
    error_codes_used = {c for c in used if c.startswith("NF-CC-0")}
    assert error_codes_used and error_codes_used <= set(by), sorted(error_codes_used - set(by))
    for code in ("NF-CC-003", "NF-CC-004", "NF-CC-005", "NF-CC-006", "NF-CC-007", "NF-CC-008", "NF-CC-009", "NF-CC-010", "NF-CC-011", "NF-CC-012"):
        assert code in used, code
    # finding 码（1xx）也必须在实现里真实出现（分类规则全覆盖）
    for code in ("NF-CC-101", "NF-CC-102", "NF-CC-103", "NF-CC-110", "NF-CC-111", "NF-CC-112", "NF-CC-113",
                 "NF-CC-114", "NF-CC-116", "NF-CC-117", "NF-CC-120", "NF-CC-121", "NF-CC-122",
                 "NF-CC-130", "NF-CC-131", "NF-CC-132", "NF-CC-140", "NF-CC-141", "NF-CC-142"):
        assert code in compat_src, code


def test_manifest_registry_mcp_capabilities_agree():
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = {e["name"]: e for e in reg["entries"]}
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    mtools = {t["name"]: t for t in mcp["tools"]}
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert mcp["registry_digest"] == reg["registry_digest"] == tools["registry_digest"]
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
    assert set(ops) >= set(PY_OPS)
    sys.path.insert(0, str(REPO / "scripts"))
    sys.path.insert(0, str(REPO / "desktop" / "src"))
    import nf_tools
    from core import combo_compat, combo_workbench
    _combo_face = {k: v for k, v in nf_tools.PY_OPS.items() if k.startswith("combo-workbench-")}
    assert _combo_face == combo_workbench.PY_OPS
    assert combo_compat.PY_OPS == PY_OPS
    # materialize/create-order 的 input_schema 增可选 report_id（V6-15 门显式报告）
    for name in ("combo-workbench-materialize", "combo-workbench-create-order"):
        props = entries[name]["input_schema"]["properties"]
        assert "report_id" in props and "report_id" not in entries[name]["input_schema"].get("required", [])
    # 写样例实跑捕获覆盖（不是 input-shape）
    fx = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    for name in COMPAT_WRITE:
        assert fx["examples"][name] and "output" in fx["examples"][name][0]
        assert not fx["examples"][name][0]["name"].endswith("-input-shape")
    # nf_op 只放行只读面；写 compat 不得从 nf_op 绕过（mcp_ops 对 PY_OPS 的同一路由）
    opsrc = _src("desktop/src/core/mcp_ops.py")
    assert "py_ops.is_python_op(name)" in opsrc and "py_ops.run(name, args)" in opsrc
    assert "def _tool_py_op" in opsrc


def test_order_and_workbench_schema_compat_is_optional_additive():
    order = _load("nf-production-order")
    cw = order["properties"]["combo_workbench"]
    assert cw["type"] == ["object", "null"] and cw["additionalProperties"] is False
    assert "compat" in cw["properties"] and "compat" not in cw["required"], "兼容性来源链是可选加法"
    comp = cw["properties"]["compat"]
    assert set(comp["required"]) == {"report_id", "report_digest", "state", "acks"}
    assert comp["properties"]["report_id"]["pattern"] == "^ccp_[0-9a-f]{16}$"
    wb = _load("nf-combo-workbench")
    for key in ("materialized", "order_ref"):
        d = wb["$defs"][key]
        assert "compat" in d["properties"] and "compat" not in d["required"], key
        assert d["properties"]["compat"]["$ref"] == "#/$defs/compat_provenance"
    assert "compat_provenance" in wb["$defs"]
    # V6-14 同 id 冲突在 project() 里按内容摘要区分（同内容不报 gap）
    src = _family_src("combo_workbench")
    assert "_module_doc_digest" in src and "同 id 冲突按**内容**判定" in src
    assert "len(set(digs)) > 1" in src
    # Rust 可用字段：combo_workbench 仍进 EDITABLE_FIELDS 且不进 frozen_content
    rs = _src("app/core/src/production_order.rs")
    m = re.search(r"pub const EDITABLE_FIELDS: &\[&str\] = &\[(.*?)\];", rs, re.S)
    assert m and '"combo_workbench"' in m.group(1)
    frozen = re.search(r"fn frozen_content\(order: &Value\) -> Value \{(.*?)\n\}", rs, re.S)
    assert frozen and "combo_workbench" not in frozen.group(1)


def test_fixtures_cover_new_schemas():
    for n in NAMES:
        assert list((REPO / "app" / "fixtures" / "schema" / "valid" / n).glob("*.json")), n
        assert len(list((REPO / "app" / "fixtures" / "schema" / "invalid" / n).glob("*.json"))) >= 2, n
    expected = json.loads((REPO / "app" / "fixtures" / "schema" / "invalid" / "EXPECTED.json").read_text(encoding="utf-8"))["fixtures"]
    for rel in ("invalid/nf-combo-compat/inv-bad-severity.json", "invalid/nf-combo-compat/inv-empty-fix.json",
                "invalid/nf-combo-compat/inv-empty-evidence.json", "invalid/nf-combo-compat-list/inv-bad-schema.json"):
        assert rel in expected and expected[rel]["codes"] == ["NF-CC-001"]


def test_cli_parser_exposes_compat_verbs_and_report_flag():
    nf = _src("scripts/nf.py")
    section = 'p = _cwb("compat",' + nf.split('p = _cwb("compat",', 1)[1].split('dc = sub.add_parser("decide"', 1)[0]
    for verb in ("compat", "compat-list", "compat-show", "compat-check", "compat-save", "compat-ack"):
        assert '("%s"' % verb in section or '_cwb("%s"' % verb in section, verb
    assert nf.count('"--report"') >= 2, "materialize/create-order 均有 --report"
    assert '"--finding"' in section and '"--by"' in section and '"--confirm"' in section
    combine = _src("scripts/nf_commands/combine.py")
    assert "def _run_compat(" in combine and "if verb in (\"compat\", \"compat-list\"" in combine
    assert "report_id=getattr(args, \"report\", None)" in combine
    cli_doc = _src("app/docs/CLI.md")
    assert "### 11.1 相容性报告（V6-15）" in cli_doc
    for verb in ("compat", "compat-list", "compat-show", "compat-check", "compat-save", "compat-ack"):
        assert "`" + verb in cli_doc, verb


def test_studio_compat_block_static_accessibility():
    app = REPO / "app" / "windows" / "src"
    xaml = (app / "NFStudio.App" / "Pages" / "ComboWorkbenchPage.xaml").read_text(encoding="utf-8")
    cs = (app / "NFStudio.App" / "Pages" / "ComboWorkbenchPage.xaml.cs").read_text(encoding="utf-8")

    import xml.etree.ElementTree as _ET
    _rw = _ET.parse(app / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot()
    _rtext = "\n".join((v.text or "").replace("\r", "").replace("\n", "\\n") for d in _rw.findall("data") for v in [d.find("value")] if v is not None)
    cs = cs + "\n" + _rtext
    svc = (app / "NFStudio.App.Core" / "ComboWorkbenchService.cs").read_text(encoding="utf-8")
    for needle in ("CompatSummaryText", "CompatIdText", "CompatRegenButton", "CompatSaveButton", "CompatListButton",
                   "CompatFilterAll", "CompatFilterId", "CompatFilterSlot", "CompatFilterDep", "CompatFilterLic",
                   "CompatFilterDel", "CompatFindingsList", "CompatFindingDetailText", "CompatAckCheck",
                   "CompatAckButton", "CompatLocateButton", "CompatStatusText", "CompatCoverageText",
                   "CompatCoverageList", "CompatReportIdBox", "CompatOpenButton", "CompatReportList",
                   "相容性报告", "hard", "soft", "info", "covered", "uncovered"):
        assert needle in xaml, needle
    assert xaml.count("AutomationProperties.Name=") >= 40
    for needle in ("OnCompatRegen", "OnCompatSave", "OnCompatList", "OnCompatOpen", "OnCompatAck",
                   "OnCompatLocate", "OnCompatFilter", "OnCompatFindingSelected", "OnCompatReportSelected",
                   "MaterializeButton.IsEnabled", "CreateOrderButton.IsEnabled", "ResetCompat", "RenderCompat",
                   "can_materialize", "can_create_order", "只有 soft finding 可 ack", "stale",
                   "severity", "evidence", "fix", "_compat?[\"id\"]"):
        assert needle in cs, needle
    # 服务只桥接同一 CLI（读/写 compat-save/ack 带 --confirm；materialize/create-order 带 --report）
    for needle in ("CompatSave", "CompatAck", "CompatShow", "CompatList", "CompatCheck", '"compat-save"',
                   '"compat-ack"', '"compat-show"', '"--report"', '"--confirm"'):
        assert needle in svc, needle
    assert 'ArgumentList.Add("combine")' in svc and 'ArgumentList.Add("workbench")' in svc
    assert "ProcessRunner.Run" in svc and 'Path.Combine(repo, "scripts", "nf.py")' in svc
    # 没有 WinUI 构建/UI smoke/读屏实跑：方案 §10 必须如实登记
    plan = _src(".nf-logs/plans/2026-12-15_V6-15_COMBO_COMPATIBILITY_TOP_BENCHMARK.md")
    assert "UI smoke" in plan and "未跑" in plan


def test_plan_progress_and_no_todo_rows():
    plan = _src(".nf-logs/plans/2026-12-15_V6-15_COMBO_COMPATIBILITY_TOP_BENCHMARK.md")
    plan10 = plan.split("## 10. 实施进度", 1)[1]
    assert "| S0 | done" in plan10
    for i in range(1, 6):
        m = re.search(r"^\| S%d \| ([^|]+) \|" % i, plan10, re.M)
        assert m, "缺 S%d 行" % i
        assert "todo" not in m.group(1) and "done" in m.group(1), (i, m.group(1))
    assert "14 道" in plan or "十四道" in plan
    for needle in ("NF-CC-004", "NF-CC-005", "NF-CC-006", "NF-CC-130", "NF-CC-131", "covered", "partial",
                   "uncovered", "report_digest", "compat-save", "compat-ack", "同 id 同内容"):
        assert needle in plan, needle
