"""V6-24 静态契约：schema/错误码/工具面/CLI/Studio/夹具/文档/方案 §10。"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = ["nf-data-stale", "nf-data-stale-preflight", "nf-data-stale-operation"]
READ_OPS = ["stale-check", "stale-preflight", "stale-show"]
WRITE_OPS = ["stale-recompute", "stale-ignore"]
CODES = ["NF-STALE-001", "NF-STALE-002", "NF-STALE-003", "NF-STALE-005", "NF-STALE-006",
         "NF-STALE-007", "NF-STALE-008", "NF-STALE-009", "NF-STALE-010", "NF-STALE-011",
         "NF-STALE-012", "NF-STALE-014"]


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
    rep = _load("nf-data-stale")
    assert rep["properties"]["schema"]["const"] == "nf-data-stale/1"
    req = set(rep["required"])
    for f in ("schema", "id", "state", "generated_at", "target", "datasets", "items", "stale_items",
              "unknown_items", "summary", "preflight", "acks", "report_digest"):
        assert f in req, f
    assert set(rep["properties"]["state"]["enum"]) == {"fresh", "stale", "mixed", "unknown"}
    item = rep["$defs"]["item"]
    ireq = set(item["required"])
    for f in ("kind", "id", "path", "state", "stale", "reason", "recorded_digest", "current_digest",
              "recorded_dataset_digest", "current_dataset_digest", "value_digest", "slot", "node_id",
              "recorded_value", "recorded_display", "source_kind", "document_id", "target_ref"):
        assert f in ireq, f
    assert set(item["properties"]["kind"]["enum"]) == {"computed_number", "table", "card", "paragraph", "document"}
    assert set(item["properties"]["state"]["enum"]) == {"fresh", "stale", "unknown"}
    sm = rep["$defs"]["summary"]
    assert set(sm["required"]) == {"stale", "fresh", "unknown", "stale_outputs"}
    pf = rep["$defs"]["preflight"]
    assert set(pf["required"]) == {"counted", "blocking", "can_deliver"}
    assert pf["properties"]["counted"]["const"] is True
    assert rep["properties"]["id"]["pattern"] == "^dst_[0-9a-f]{16}$"
    assert rep["properties"]["report_digest"]["pattern"] == "^[0-9a-f]{64}$"
    # 所有 *_digest 字段都是 64hex（可 null）
    for name in NAMES:
        s = _load(name)
        for d in _walk(s):
            props = d.get("properties")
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
    pfs = _load("nf-data-stale-preflight")
    assert set(pfs["required"]) == {"schema", "ok", "can_deliver", "state", "summary", "report_digest",
                                    "blockers", "warnings", "report"}
    assert pfs["properties"]["schema"]["const"] == "nf-data-stale-preflight/1"
    op = _load("nf-data-stale-operation")
    assert set(op["properties"]["action"]["enum"]) == {"recompute", "ignore"}
    for f in ("report_before_digest", "report_after_digest", "changed", "failed", "issues", "acks", "report", "path"):
        assert f in set(op["required"]), f
    assert op["properties"]["id"]["pattern"] == "^stl_[0-9a-f]{16}$"
    failed_item = op["properties"]["failed"]["items"]
    assert set(failed_item["required"]) == {"kind", "id", "path", "code", "message", "fix"}


def test_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    for code in CODES:
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip(), code
    assert by["NF-STALE-003"]["exit"] == 2 and by["NF-STALE-007"]["exit"] == 2
    assert by["NF-STALE-008"]["exit"] == 3 and by["NF-STALE-005"]["exit"] == 1
    src = _src("app/core/src/data_stale.rs") + _src("app/cli/nf_app/commands/stale_cmd.py")
    used = set(re.findall(r"NF-STALE-\d{3}", src))
    registered = {c for c in by if c.startswith("NF-STALE-")}
    assert used <= set(by), sorted(used - set(by))
    assert used == registered, (sorted(registered - used), sorted(used - registered))
    assert "pub const ERROR_CODES" in _src("app/core/src/data_stale.rs")
    for code in CODES:
        assert code in _src("app/core/src/data_stale.rs"), code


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
    assert entries["stale-recompute"]["input_schema"]["required"] == ["root", "confirm"]
    assert set(entries["stale-ignore"]["input_schema"]["required"]) == {"root", "confirm", "by"}
    assert entries["stale-check"]["input_schema"]["required"] == ["root"]
    ocb = entries["order-can-build"]["input_schema"]["properties"]
    assert "stale" in ocb and "datasets" in ocb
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
    fx = REPO / "app" / "fixtures" / "data-stale"
    for sample in ("report_fresh.json", "report_stale.json", "report_mixed.json", "report_unknown.json",
                   "preflight_blocked.json", "operation_recompute.json"):
        assert (fx / sample).is_file(), sample
    rep = json.loads((fx / "report_stale.json").read_text(encoding="utf-8"))
    assert rep["state"] == "stale" and rep["stale_items"] and rep["summary"]["stale"] == len(rep["stale_items"])
    assert re.fullmatch(r"[0-9a-f]{64}", rep["report_digest"]) is not None
    assert rep["stale_items"][0]["path"] and rep["stale_items"][0]["recorded_value"]


def test_docs_contract_and_cli_registered():
    contract = _src("app/docs/CONTRACT.md")
    assert "### 5.35 V6-24 数据陈旧标记" in contract
    for token in ("nf-data-stale/1", "nf-data-stale-preflight/1", "nf-data-stale-operation/1",
                  "stale_items", "unknown_items", "report_digest", "recorded_digest", "current_digest",
                  "recorded_dataset_digest", "current_dataset_digest", "can_deliver", "blocking",
                  "NF-STALE-001", "NF-STALE-003", "NF-STALE-005", "NF-STALE-006", "NF-STALE-007",
                  "NF-STALE-008", "NF-STALE-009", "NF-STALE-010", "NF-STALE-011", "NF-STALE-012",
                  "NF-STALE-014", "consent_required", "DataStaleService", "StalePage", "stale-check",
                  "stale-preflight", "stale-show", "stale-recompute", "stale-ignore", "recompute", "ignore",
                  "unknown 不等于 fresh", "旧稿", "V6-22", "V6-23", "V6-16", "V6-10", "V6-19",
                  "number-render", "manifest", "回滚", "no-op", "重渲染"):
        assert token in contract, token
    for formula in (
        "report_digest = sha256(canonical(report 去掉 id/generated_at/report_digest/acks))",
        'id = "dst_" + report_digest[:16]',
        'schema:"nf-data-stale-document-digest/1"',
        'schema:"nf-data-stale-doc-id/1"',
    ):
        assert formula in contract, formula
    cli = _src("app/docs/CLI.md")
    assert "## 20." in cli and "nf stale" in cli and "V6-24 数据陈旧标记" in cli
    for needle in ("nf stale check", "nf stale preflight", "nf stale show", "nf stale recompute",
                   "nf stale ignore", "--confirm", "--by", "stale-check", "stale-preflight", "stale-show",
                   "stale-recompute", "stale-ignore", "nf-data-stale/1", "report_digest", "recorded_digest",
                   "current_digest", "stale_items", "unknown_items", "can_deliver", "blocking",
                   "NF-STALE-003", "NF-STALE-007", "NF-STALE-010", "--stale", "旧稿", "unknown 不等于 fresh"):
        assert needle in cli, needle
    rs = _src("app/core/src/data_stale.rs")
    for fn in ("pub fn stale_check_op", "pub fn stale_preflight_op", "pub fn stale_show_op",
               "pub fn stale_recompute_op", "pub fn stale_ignore_op", "pub const ERROR_CODES",
               "fn build_report", "fn compute_report_digest", "fn preflight_from_report",
               "fn load_nodes_map", "fn load_ignores", "pub(crate) fn register_render_head",
               "pub(crate) fn register_slot_output_head", "struct Txn"):
        assert fn in rs, fn
    assert "Command::new" not in rs and "std::process::Command" not in rs
    assert "pub mod data_stale;" in _src("app/core/src/lib.rs")
    csrc = _src("app/cli/nf_app/cli.py")
    ccmd = _src("app/cli/nf_app/commands/stale_cmd.py")
    assert "stale_cmd" in csrc and "stale_cmd.cmd_check" in csrc and "stale_cmd.cmd_recompute" in csrc
    for fn in ("def cmd_check", "def cmd_preflight", "def cmd_show", "def cmd_recompute", "def cmd_ignore"):
        assert fn in ccmd, fn
    for verb in ("check", "preflight", "show", "recompute", "ignore"):
        assert '"' + verb + '"' in csrc, verb
    assert "--stale" in csrc
    cn = _src("app/core/src/computed_number.rs")
    assert "pub(crate) fn evaluate_node_for_ctx" in cn
    assert "register_render_head" in cn and '"markdown": markdown' in cn
    ds = _src("app/core/src/dataset.rs")
    assert "register_slot_output_head" in ds and "pub(crate) fn reassemble_value" in ds
    cb = _src("app/core/src/can_build.rs")
    assert "stale: Option<&Value>" in cb and "data_stale_unknown" in cb and "req:stale:data" in cb
    assert "build_can_build(order, plan, inventory, max_nodes, datasets_owned.as_deref(), stale_owned.as_ref())" in cb
    oc = _src("app/cli/nf_app/commands/order_cmd.py")
    assert "stale: Any = None" in oc and '"stale"' in oc and "stale-check" in oc
    ms = _src("desktop/src/core/mcp_ops.py")
    assert "stale_flag" in ms and 'can_build_for_payload(ns, plan, inventory, max_nodes, stale_flag)' in ms
    cs = _load("nf-can-build")
    assert "stale" in cs["properties"] and "stale_summary" in cs["$defs"]
    rschema = _load("nf-computed-number-render")
    assert "markdown" in rschema["properties"]


def test_studio_stale_ui_static_accessibility_and_links():
    app = REPO / "app" / "windows" / "src"
    xaml_path = app / "NFStudio.App" / "Pages" / "StalePage.xaml"
    xaml = xaml_path.read_text(encoding="utf-8")
    cs = (app / "NFStudio.App" / "Pages" / "StalePage.xaml.cs").read_text(encoding="utf-8")
    svc = (app / "NFStudio.App.Core" / "DataStaleService.cs").read_text(encoding="utf-8")
    apps = "\n".join((app / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    main = (app / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    maincs = (app / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    ET.parse(xaml_path)
    ET.parse(app / "NFStudio.App" / "MainWindow.xaml")
    for needle in ("BackButton", "RootText", "HintText", "LinksText", "ConfirmCheck", "StatusText", "ErrorText",
                   "SummaryText", "PreflightText", "StaleList", "DetailText", "DigestText", "OldDraftText",
                   "BlockerList", "CheckButton", "PreflightButton", "ShowReportsButton", "RecomputeButton",
                   "IgnoreButton", "ViewOldButton", "ByBox", "NoteBox", "ResultText",
                   "AutomationProperties.LiveSetting", "KeyDown=", "（需确认）", "旧稿",
                   "数据已更新，本内容基于旧数据", "不只颜色", "读屏", "unknown 不等于 fresh"):
        assert needle in xaml, needle
    assert xaml.count("AutomationProperties.Name=") >= 25
    assert xaml.count("AutomationProperties.LiveSetting=") >= 5
    for handler in ("OnBack", "OnCheck", "OnPreflight", "OnShowReports", "OnStaleSelected", "OnStaleKeyDown",
                    "OnRecompute", "OnIgnore", "OnViewOld", "FillReport", "ShowDetail",
                    "AutomationProperties", "LiveSetting", "report_digest", "stale_items", "unknown_items",
                    "recorded_digest", "current_digest", "recorded_dataset_digest", "current_dataset_digest",
                    "can_deliver", "旧稿", "不只颜色", "读屏", "回滚", "ignore", "recompute"):
        assert handler in cs or handler in xaml, handler
    for m in ("Check", "Preflight", "Show", "Recompute", "Ignore"):
        assert "public CoreResponse " + m + "(" in svc, m
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '"' in svc, op
    assert "DataStaleService? Stale" in apps and "new DataStaleService(_client, home)" in apps
    assert "_next.Stale = new DataStaleService(_client, home);" in apps
    assert "StaleNav" in main and "OnStale" in main and "StalePage" in maincs
    assert "OnStale" in maincs and "typeof(StalePage)" in maincs


def test_plan_progress_done_and_14_checks():
    plan = _src(".nf-logs/plans/2026-12-15_V6-24_DATA_STALE_MARKER_TOP_BENCHMARK.md")
    plan10 = plan.split("## 10. 实施进度", 1)[1]
    assert "| S0 | done" in plan10
    for i in range(1, 6):
        m = re.search(r"^\| S%d \| ([^|]+) \|" % i, plan10, re.M)
        assert m, "缺 S%d 行" % i
        assert "todo" not in m.group(1) and "done" in m.group(1), (i, m.group(1))
    assert "14 道" in plan or "十四道" in plan
    for needle in ("nf-data-stale/1", "NF-STALE-001", "NF-STALE-003", "NF-STALE-005", "NF-STALE-007",
                   "NF-STALE-010", "stale_items", "report_digest", "recorded_digest", "current_digest",
                   "DataStaleService", "StalePage", "stale-check", "stale-recompute", "stale-ignore",
                   "UI smoke", "未跑", "WinUI", "偏差", "遗留", "测试命令", "V6-22", "V6-23", "V6-16",
                   "V6-10", "V6-19", "1000", "100 个", "p95", "回退", "unknown", "旧稿", "重算", "ignore"):
        assert needle in plan10, needle
