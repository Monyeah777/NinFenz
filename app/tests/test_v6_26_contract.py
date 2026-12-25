"""V6-26 静态契约：schema/错误码/工具面/CLI/Studio/夹具/文档/方案 §10。"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = ["nf-point-unit", "nf-point-view", "nf-point-usage"]
READ_OPS = ["point-list", "point-show", "point-usage", "point-view-show"]
WRITE_OPS = ["point-create", "point-edit", "point-view-create", "point-render"]
CODES = ["NF-PT-%03d" % i for i in range(1, 15)]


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


def _src(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


def test_schema_ids_closed_required_and_source_views():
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
    unit = _load("nf-point-unit")
    assert unit["properties"]["schema"]["const"] == "nf-point-unit/1"
    req = set(unit["required"])
    for f in ("schema", "id", "version", "title", "statement", "labels", "source", "derived_from",
              "created_at", "updated_at", "by", "point_digest"):
        assert f in req, f
    assert unit["properties"]["id"]["pattern"] == "^pt_[0-9a-f]{16}$"
    assert unit["properties"]["point_digest"]["pattern"] == "^[0-9a-f]{64}$"
    src = unit["$defs"]["source"]
    assert src["additionalProperties"] is False
    assert "anyOf" in src and len(src["anyOf"]) == 2
    cr = unit["$defs"]["claim_ref"]
    for f in ("ledger_id", "claim_id", "evidence_sha256", "ledger_sha256"):
        assert f in cr["required"], f
    assert set(unit["$defs"]["input_ref"]["properties"]["kind"]["enum"]) == {"file", "dataset", "artifact"}
    view = _load("nf-point-view")
    assert view["properties"]["schema"]["const"] == "nf-point-view/1"
    assert set(view["properties"]["form"]["enum"]) == {"longform", "card", "qa"}
    assert set(view["properties"]["view_template"]["properties"]["wraps"]["enum"]) == {"paragraph", "one_line", "qa_answer"}
    for f in ("schema", "id", "form", "point_id", "point_version", "point_digest", "view_template",
              "bind", "render_digest", "created_at", "rendered_at"):
        assert f in view["required"], f
    # view 只引用，不复制正文：schema 不接受 rendered_text / statement
    assert "rendered_text" not in view["properties"] and "statement" not in view["properties"]
    usage = _load("nf-point-usage")
    assert usage["properties"]["schema"]["const"] == "nf-point-usage/1"
    for f in ("schema", "point_id", "point_version", "point_digest", "point_state", "issues", "by_form",
              "used_by", "summary", "scope", "invalid", "usage_digest"):
        assert f in usage["required"], f
    assert set(usage["properties"]["by_form"]["required"]) == {"longform", "card", "qa"}
    u = usage["$defs"]["use"]
    for f in ("form", "view_id", "id", "doc", "path", "state", "stale", "point_version", "point_digest",
              "render_digest", "locator", "address"):
        assert f in u["required"], f
    for name in NAMES:
        s = _load(name)
        for node in _walk(s):
            props = node.get("properties")
            if not isinstance(props, dict):
                continue
            for field, sub in props.items():
                if field.endswith("_digest") and isinstance(sub, dict) and sub.get("type") != "boolean":
                    try:
                        assert sub.get("pattern") == "^[0-9a-f]{64}$", (name, field, sub)
                    except AssertionError:
                        assert sub.get("oneOf") or sub.get("$ref"), (name, field, sub)


def test_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    for code in CODES:
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip(), code
    assert by["NF-PT-006"]["exit"] == 2
    assert by["NF-PT-010"]["exit"] == 3 and by["NF-PT-007"]["exit"] == 3
    src = _src("app/core/src/point_unit.rs") + _src("app/cli/nf_app/commands/pt_cmd.py")
    used = set(re.findall(r"NF-PT-\d{3}", src))
    registered = {c for c in by if c.startswith("NF-PT-")}
    assert used <= set(by), sorted(used - set(by))
    assert used == registered, (sorted(registered - used), sorted(used - registered))
    assert "pub const ERROR_CODES" in _src("app/core/src/point_unit.rs")
    for code in CODES:
        assert code in _src("app/core/src/point_unit.rs"), code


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
        assert mtools[name]["inputSchema"] == e["input_schema"]
    for name in WRITE_OPS:
        assert ops[name]["side_effect"] == "fs_write", name
        e = entries[name]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
        assert caps[name] == "edit" and e["annotations"]["readOnlyHint"] is False
        assert mtools[name]["annotations"]["readOnlyHint"] is False
        assert e["examples"] and any("output" in ex for ex in e["examples"]), name
        assert e["input_schema"]["additionalProperties"] is False
        assert e["input_schema"].get("x-schema-source") == "core-handler", name
        assert mtools[name]["inputSchema"] == e["input_schema"]
    assert entries["point-create"]["input_schema"]["required"] == ["root", "title", "statement", "source", "confirm"]
    assert "if_match_digest" in entries["point-edit"]["input_schema"]["required"]
    assert entries["point-edit"]["input_schema"]["required"].count("confirm") == 1
    assert entries["point-render"]["input_schema"]["required"] == ["root", "confirm"]
    assert entries["point-usage"]["input_schema"]["required"] == ["root", "id"]
    fx = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    blob = json.dumps(fx, ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData", "mon_7"):
        assert leaked not in blob, leaked
    import jsonschema
    for name in WRITE_OPS:
        assert name in fx["examples"], name
        for ex in fx["examples"][name]:
            assert ex["input"]["root"] == "$TMP/root"
            assert "output" in ex
            jsonschema.Draft202012Validator(entries[name]["input_schema"]).validate(ex["input"])
    # src 路由与脚本登记
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '"' in _src("app/core/src/ops/mod.rs"), op
        assert '"' + op + '"' in _src("scripts/nf_tools.py"), op
    for op in WRITE_OPS:
        assert '"' + op + '"' in _src("protocol/capabilities.json"), op
    msrc = _src("desktop/src/core/mcp_ops.py")
    assert "params._meta.consent = true" in msrc and "cap-check" in msrc
    scr = _src("scripts/nf_capabilities.py")
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '"' in scr, op


def test_generators_are_in_sync():
    for script, flag in (("nf_tools.py", "--check"), ("nf_capabilities.py", "--check")):
        p = subprocess.run([sys.executable, str(REPO / "scripts" / script), flag], cwd=str(REPO),
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, script + "\n" + p.stdout[-2000:] + p.stderr[-2000:]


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
            assert list(jsonschema.Draft202012Validator(schema).iter_errors(json.loads(f.read_text(encoding="utf-8")))), f.name
    # 反向夹具覆盖 view 复制正文被拒
    copy_fx = json.loads((invalid / "nf-point-view" / "inv-copy-body.json").read_text(encoding="utf-8"))
    assert "rendered_text" in copy_fx


def test_cli_studio_docs_and_plan_progress():
    cli = _src("app/docs/CLI.md")
    assert "## 22. `nf point`" in cli
    for cmd in ("point list", "point show", "point usage", "point create", "point edit", "point view-show", "point view-create", "point render"):
        assert cmd in cli or cmd.split(" ", 1)[1] in cli, cmd
    con = _src("app/docs/CONTRACT.md")
    assert "### 5.37 V6-26" in con
    page = _src("app/windows/src/NFStudio.App/Pages/PointPage.xaml")
    pagecs = _src("app/windows/src/NFStudio.App/Pages/PointPage.xaml.cs")
    svc = _src("app/windows/src/NFStudio.App.Core/PointService.cs")
    for token in ("要点库", "longform", "card", "qa", "usage", "stale", "AutomationProperties.Name", "LiveSetting", "KeyDown"):
        assert token in page + pagecs or token in pagecs, token
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '"' in svc, op
    assert "PointNav" in _src("app/windows/src/NFStudio.App/MainWindow.xaml")
    assert "OnPoint" in _src("app/windows/src/NFStudio.App/MainWindow.xaml.cs")
    assert "PointService? Points" in (_src("app/windows/src/NFStudio.App/AppServices.cs") + _src("app/windows/src/NFStudio.App/ServiceGraphBuilder.cs") + _src("app/windows/src/NFStudio.App/ServiceCatalog.cs"))
    assert "_next.Points = new PointService(_client, home);" in (_src("app/windows/src/NFStudio.App/AppServices.cs") + _src("app/windows/src/NFStudio.App/ServiceGraphBuilder.cs") + _src("app/windows/src/NFStudio.App/ServiceCatalog.cs"))
    plan = _src(".nf-logs/plans/2026-12-15_V6-26_POINT_UNIT_TOP_BENCHMARK.md")
    for s in ("S1", "S2", "S3", "S4", "S5"):
        row = next(l for l in plan.splitlines() if l.startswith("| " + s + " |"))
        assert "todo" not in row, row
    assert "UI smoke" in plan.replace("UI smoke/WinUI", "UI smoke") or "WinUI" in plan
