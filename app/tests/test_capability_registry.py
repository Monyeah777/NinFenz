"""V6-04：统一能力注册表（nf-capability-registry/1）schema/digest/闭包/风险不变量。"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import jsonschema

from conftest import REPO, run_cli, run_core_raw

if str(REPO / "app" / "cli") not in sys.path:
    sys.path.insert(0, str(REPO / "app" / "cli"))
from nf_app.canonical import canonical_bytes  # noqa: E402

REG_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-capability-registry.schema.json").read_text(encoding="utf-8"))


def _call(core, op, req=None):
    code, out, err = run_core_raw(core, op, req or {})
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (env, code, err[:300])
    return env


def test_registry_digest_covers_dispatch_and_risk_invariants(core):
    env = _call(core, "capability-registry")
    assert env["exit"] == 0
    reg = env["result"]
    jsonschema.Draft202012Validator(REG_SCHEMA).validate(reg)
    body = {k: v for k, v in reg.items() if k != "registry_digest"}
    assert hashlib.sha256(canonical_bytes(body)).hexdigest() == reg["registry_digest"]
    ops = [o["name"] for o in json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))["ops"]]
    names = [e["name"] for e in reg["entries"]]
    assert len(names) == len(set(names))
    assert set(names) == set(ops), "dispatch ↔ registry 必须 1:1"
    by_name = {e["name"]: e for e in reg["entries"]}
    for e in reg["entries"]:
        if e["capability"] or e["side_effect"] == "fs_write":
            assert e["capability"] or e["side_effect"] != "fs_write", e["name"]
            assert e["annotations"]["readOnlyHint"] is False, e["name"]
            assert e["consent_required"] is True, e["name"]
        else:
            assert e["annotations"]["readOnlyHint"] is True, e["name"]
            assert e["consent_required"] is False, e["name"]
    assert by_name["assemble-run"]["capability"] == "run"
    assert by_name["assemble-run"]["side_effect"] == "fs_write"
    assert by_name["assemble-run"]["surfaces"]["cli"]


def test_capability_get_and_cli_cap_show_same_digest(core):
    env = _call(core, "capability-get", {"name": "assemble-run"})
    card = env["result"]
    assert card["schema"] == "nf-capability-card/1"
    assert card["entry"]["name"] == "assemble-run"
    assert card["entry"]["annotations"]["readOnlyHint"] is False
    assert card["entry"]["capability"] == "run"
    assert card["entry"]["side_effect"] == "fs_write"
    assert card["entry"]["consent_required"] is True
    # CLI cap show 与 --json 同一个 registry_digest
    cli = run_cli("cap", "show", "assemble-run", "--json").envelope()
    assert cli["ok"] and cli["result"]["registry_digest"] == card["registry_digest"]
    # cap list 旧薄视图也带 registry_digest
    lst = run_cli("cap", "list", "--json").envelope()["result"]
    assert lst["registry_digest"] == card["registry_digest"]
    assert lst["registry_version"] == card["registry_version"]


def test_cli_core_and_mcp_expose_same_params_risk_and_digest(core):
    disk = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in disk["entries"]}
    env = _call(core, "capability-registry")
    assert env["result"]["registry_digest"] == disk["registry_digest"]
    cli = run_cli("cap", "show", "canonical", "--json").envelope()["result"]
    card = _call(core, "capability-get", {"name": "canonical"})["result"]
    assert cli["entry"]["input_schema"] == by["canonical"]["input_schema"]
    assert card["entry"]["input_schema"] == by["canonical"]["input_schema"]
    assert cli["registry_digest"] == card["registry_digest"] == disk["registry_digest"]
    assert card["entry"]["annotations"] == by["canonical"]["annotations"]
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    tool = next(t for t in mcp["tools"] if t["name"] == "canonical")
    assert tool["inputSchema"] == by["canonical"]["input_schema"]
    assert tool["annotations"] == by["canonical"]["annotations"]
    assert mcp["registry_digest"] == disk["registry_digest"]
    human = run_cli("cap", "show", "capability-get").stdout
    assert "侧效 none" in human and "consent_required False" in human
    assert "required: name" in human and "examples:" in human


def test_registry_generator_check_is_clean():
    p = subprocess.run([sys.executable, str(REPO / "scripts" / "nf_capabilities.py"), "--check"],
                       cwd=str(REPO), capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr


def test_registry_schema_negative_and_manifest_link():
    assert (REPO / "app" / "capability-registry.json").is_file()
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    assert reg["schema"] == "nf-capability-registry/1"
    assert reg["entries"], "entries 不能为空"
    # 读 op 出现在 MCP nf_op 白名单里；annotations 是机器可读的四个 bool
    for e in reg["entries"][:5]:
        assert set(e["annotations"]) == {"readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"}

def test_drift_catches_view_mutation():
    if str(REPO / "scripts") not in sys.path:
        sys.path.insert(0, str(REPO / "scripts"))
    import nf_capabilities  # noqa: E402
    doc = nf_capabilities.build()
    assert nf_capabilities.drift(doc) == []
    bad = json.loads(json.dumps(doc))
    bad["entries"][0]["input_schema"]["properties"]["zzz"] = {}
    assert nf_capabilities.drift(bad)


def _redigest(doc: dict) -> dict:
    body = {k: v for k, v in doc.items() if k != "registry_digest"}
    doc["registry_digest"] = hashlib.sha256(canonical_bytes(body)).hexdigest()
    return doc


def test_registry_self_schema_and_all_subschemas_are_valid_2020_12():
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(REG_SCHEMA).validate(reg)
    for e in reg["entries"]:
        jsonschema.Draft202012Validator.check_schema(e["input_schema"])
        jsonschema.Draft202012Validator.check_schema(e["output_schema"])
    sys.path.insert(0, str(REPO / "scripts"))
    import nf_capabilities  # noqa: PLC0415
    assert nf_capabilities.validate(reg) == []
    assert nf_capabilities.validate(nf_capabilities.build()) == []
    # 例子必须同时过 input_schema / output_schema（若给了 output）
    for e in reg["entries"]:
        for ex in e["examples"]:
            jsonschema.Draft202012Validator(e["input_schema"]).validate(ex["input"])
            if "output" in ex:
                jsonschema.Draft202012Validator(e["output_schema"]).validate(ex["output"])


def test_registry_input_schemas_are_typed_and_closed_on_documented_ops():
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    typed = 0
    total = 0
    core_handler = 0
    for e in reg["entries"]:
        inp = e["input_schema"]
        assert inp.get("additionalProperties") is False, e["name"]
        if inp.get("x-schema-source") == "core-handler":
            core_handler += 1
            assert inp.get("properties"), "core-handler 补录也必须有字段：%s" % e["name"]
        for name, prop in (inp.get("properties") or {}).items():
            total += 1
            if prop.get("type") or prop.get("enum") or prop.get("$ref"):
                typed += 1
            else:
                # 唯一允许的任意 JSON 字段（canonical.value）：必须有说明，不是静默欠账。
                assert name == "value" and prop.get("description"), (e["name"], name)
        for field in inp.get("required") or []:
            assert field in inp["properties"], (e["name"], field)
    assert total >= 400 and typed >= total - 3, (typed, total)
    assert core_handler == 379, "CLI.md 未登记的 op 必须由 core handler 字段补录（+V6-28 8: 5 读 + 3 写；+V6-27 6: 5 读 + 1 写；+V6-26 8: 4 读 + 4 写；+V6-25 5: 3 读 + 2 写；+V6-24 5: 3 读 + 2 写；+V6-23 7: 5 读 + 2 写；+V6-22 23: 17 读 + 6 写；+V6-21 13: 9 读 + 4 写）"
    by = {e["name"]: e for e in reg["entries"]}
    assert by["capability-get"]["input_schema"]["required"] == ["name"]
    assert by["iade-search"]["input_schema"]["properties"]["field"]["enum"] == [
        "all", "title", "text"]
    assert by["assemble-run"]["input_schema"]["properties"]["mode"]["enum"] == [
        "step", "until", "all"]


def test_cli_help_is_generated_from_registry_and_has_deprecation():
    sys.path.insert(0, str(REPO / "app" / "cli"))
    from nf_app import capability_help_generated as h  # noqa: PLC0415
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    assert h.REGISTRY_DIGEST == reg["registry_digest"]
    assert h.REGISTRY_VERSION == reg["version"]
    for e in reg["entries"]:
        assert e["name"] in h.TEXT
    assert "deprecated→workbench-graph" in h.TEXT
    p = subprocess.run([sys.executable, "-m", "nf_app", "cap", "--help"],
                       cwd=str(REPO), env={**__import__("os").environ,
                                           "PYTHONPATH": str(REPO / "app" / "cli")},
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert p.returncode == 0
    assert reg["registry_digest"][:16] in p.stdout
    assert "能力目录（CLI help 由 registry 生成" in p.stdout
    assert "agent-plan-check" in p.stdout


def test_mcp_capability_tools_are_registry_projection_with_same_schemas():
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    tools = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    assert tools["schema"] == "nf-mcp-capability-tools/1"
    assert tools["registry_digest"] == reg["registry_digest"]
    by = {t["name"]: t for t in tools["tools"]}
    assert set(by) == {e["name"] for e in reg["entries"]}
    for e in reg["entries"]:
        tool = by[e["name"]]
        assert tool["inputSchema"] == e["input_schema"]
        assert tool["outputSchema"] == e["output_schema"]
        assert tool["annotations"] == e["annotations"]
        assert tool["registry_digest"] == reg["registry_digest"]
        assert tool["description"].startswith(e["summary"])
        if e["annotations"]["readOnlyHint"]:
            assert tool["description"] == e["summary"] or "deprecated" in tool["description"]
        else:
            assert "写能力" in tool["description"] and "consent" in tool["description"]
        assert e["surfaces"]["mcp"] == {"tool": e["name"]}


def test_surface_declarations_are_true_and_tui_catalog_has_same_digest():
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    nft = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    nft_doc = {o["name"]: bool(o.get("documented")) for o in nft["ops"]}
    names = {t["name"] for t in mcp["tools"]}
    for e in reg["entries"]:
        surf = e["surfaces"]
        assert surf["nf_tools"] is True
        assert bool(surf["cli"]) == nft_doc[e["name"]]
        assert bool(surf["mcp"]) == (e["name"] in names)
        assert surf["ui"] and surf["tui"], e["name"]
    p = subprocess.run([sys.executable, "tui/nf.py", "--capabilities", "--json"],
                       cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stderr
    tui = json.loads(p.stdout)
    assert tui["kind"] == "nf-tui-capabilities"
    assert tui["registry_digest"] == reg["registry_digest"]
    assert tui["count"] == len(reg["entries"])
    assert any(x["name"] == "iade-workbench-graph" and x["deprecated"] for x in tui["entries"])


def test_deprecation_is_transmitted_to_cli_mcp_tui_and_capability_get():
    sys.path.insert(0, str(REPO / "app" / "cli"))
    from nf_app import capability_help_generated as h  # noqa: PLC0415
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    e = next(x for x in reg["entries"] if x["name"] == "iade-workbench-graph")
    assert e["status"] == "deprecated" and e["deprecated"] is True
    assert e["replaced_by"] == "workbench-graph"
    assert "workbench-graph" in h.TEXT
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    t = next(x for x in mcp["tools"] if x["name"] == "iade-workbench-graph")
    assert "deprecated" in t["description"] and "workbench-graph" in t["description"]
    env = run_cli("cap", "show", "iade-workbench-graph", "--json").envelope()
    assert env["ok"] and env["result"]["entry"]["replaced_by"] == "workbench-graph"
    human = run_cli("cap", "show", "iade-workbench-graph")
    assert "replaced_by workbench-graph" in human.stdout
    tui = subprocess.run([sys.executable, "tui/nf.py", "--capabilities", "iade-workbench-graph"],
                         cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
    assert tui.returncode == 0, tui.stderr
    assert "deprecated True" in tui.stdout and "replaced_by workbench-graph" in tui.stdout


def test_examples_are_executable_golden_for_canonical_and_capability_get(core):
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    ex = by["canonical"]["examples"][0]
    env = _call(core, "canonical", ex["input"])
    assert env["result"] == ex["output"]
    ex2 = by["capability-get"]["examples"][0]
    env2 = _call(core, "capability-get", ex2["input"])
    assert env2["result"]["entry"]["name"] == "assemble-run"
    # 无可执行例子的条目必须显式计欠账，不静默通过
    sys.path.insert(0, str(REPO / "scripts"))
    import nf_capabilities  # noqa: PLC0415
    warns = nf_capabilities.warnings(reg)
    missing = sum(1 for e in reg["entries"] if not e["examples"])
    shape_only = sum(1 for e in reg["entries"] if e["examples"]
                     and all(x["name"].endswith("-input-shape") for x in e["examples"]))
    assert len(warns) == missing + shape_only
    assert shape_only == 0, "写能力已实跑捕获，不应再有 shape-only examples"
    assert not any("input-shape" in w for w in warns)
    assert any("agent-plan-check：无 examples" in w for w in warns)


def test_every_write_capability_has_a_schema_valid_example_contract():
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    writes = [e for e in reg["entries"] if not e["annotations"]["readOnlyHint"]]
    assert len(writes) == 235  # + V6-58 task-center-submit/run/cancel/retry (4)  # + V6-55 evidence-gap-link (1)  # + V6-49 constraint-pack-save/constraint-attach (2)  # + V6-48 context-assemble (1)  # + V6-47 action-preview/apply/undo/redo/reject/session-undo (6)  # + V6-46 candidate submit/accept/reject/revise/discard (5)  # + V6-44 var-freeze/var-refresh (2)  # + V6-42 regression-suite-save/regression-report-save (2) + V6-41 environment-save (1) + V6-40 impact-report-save/impact-apply (2) + V6-39 rebuild-report-save (1) + + V6-36 start-new/start-choose/start-back/start-start (4)  # + V6-35 projection-spec-apply (1)  # + V6-34 form-template-start/form-sample-open/form-sample-export (3)  # + V6-33 consistency-policy-save/consistency-report-save (2)  # + V6-32 qa-rule-save/generate/confirm/edit/delete/reproject (6)  # + V6-31 card-rule-save/project/reproject/tweak/reset (5)  # + V6-28 mapping-save/apply/archive (3) + V6-27 quantity-render (1) + V6-25 length-budget-save/length-spec-budget-set (2) + V6-24 stale-recompute/stale-ignore (2) + V6-23 number-save/number-render (2) + V6-22 dataset slot (6) + V6-21 object type modeler (4: register/save/export/delete) + V6-20 package install/upgrade/uninstall (3) + V6-19 reference-impact-save (1) + V6-18 migrate/stay/rollback (3) + V6-17 (5) + V6-16 (1) + V6-15 (2) + V6-14 (3)
    for e in writes:
        assert e["examples"], e["name"]
        assert any("output" in ex for ex in e["examples"]), "写能力必须有实跑输出：" + e["name"]
        for ex in e["examples"]:
            jsonschema.Draft202012Validator(e["input_schema"]).validate(ex["input"])
            if "output" in ex:
                jsonschema.Draft202012Validator(e["output_schema"]).validate(ex["output"])
            if ex["name"].endswith("-input-shape"):
                assert "output" not in ex, "shape 例不得伪造成功回执"
        assert not any(x["name"].endswith("-input-shape") for x in e["examples"]), e["name"]
    sys.path.insert(0, str(REPO / "scripts"))
    import nf_capabilities  # noqa: PLC0415
    bad = json.loads(json.dumps(reg))
    w = next(x for x in bad["entries"] if not x["annotations"]["readOnlyHint"])
    w["examples"] = []
    _redigest(bad)
    errs = nf_capabilities.validate(bad)
    assert any("写能力必须至少有 1 个 example" in x for x in errs)


def test_captured_write_goldens_are_sanitized_and_cover_every_write_op():
    fixture = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    assert fixture["schema"] == "nf-capability-golden/1"
    exs = fixture["examples"]
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    writes = {e["name"] for e in reg["entries"] if not e["annotations"]["readOnlyHint"]}
    # export 由既有 golden 夹具覆盖；其余 71 个写能力由捕获文件覆盖至少一次实跑。
    assert writes - set(exs) == {"export"}, sorted(writes - set(exs))
    blob = json.dumps(fixture, ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData", "mon_7"):
        assert leaked not in blob, leaked
    for op, rows in exs.items():
        entry = next(e for e in reg["entries"] if e["name"] == op)
        for ex in rows:
            assert "output" in ex
            jsonschema.Draft202012Validator(entry["input_schema"]).validate(ex["input"])
            jsonschema.Draft202012Validator(entry["output_schema"]).validate(ex["output"])


def test_drift_catches_each_generated_face_mutation(monkeypatch, tmp_path):
    sys.path.insert(0, str(REPO / "scripts"))
    import nf_capabilities  # noqa: PLC0415
    doc = nf_capabilities.build()
    assert nf_capabilities.drift(doc) == []
    for attr, expected in (("MCP_OUT", nf_capabilities.mcp_text(doc)),
                           ("HELP_OUT", nf_capabilities.help_module_text(doc)),
                           ("TUI_OUT", nf_capabilities.tui_catalog_text(doc))):
        bad = tmp_path / (attr.lower() + ".txt")
        bad.write_text(expected.replace("canonical", "canonical-x", 1), encoding="utf-8")
        monkeypatch.setattr(nf_capabilities, attr, bad)
        assert nf_capabilities.drift(doc), attr


def test_validate_rejects_ghost_entry_without_handler():
    sys.path.insert(0, str(REPO / "scripts"))
    import nf_capabilities  # noqa: PLC0415
    doc = nf_capabilities.build()
    ghost = json.loads(json.dumps(doc["entries"][0]))
    ghost["name"] = "ghost-op"
    ghost["surfaces"]["cli"] = None
    ghost["surfaces"]["mcp"] = None
    doc["entries"].append(ghost)
    _redigest(doc)
    errs = nf_capabilities.validate(doc)
    assert any("无 dispatch handler" in x and "ghost-op" in x for x in errs)


def test_new_registry_entry_propagates_to_all_generated_views_without_second_list():
    sys.path.insert(0, str(REPO / "scripts"))
    import nf_capabilities  # noqa: PLC0415
    doc = nf_capabilities.build()
    demo = json.loads(json.dumps(doc["entries"][0]))
    demo["name"] = "demo-op"
    demo["title"] = "Demo Op"
    demo["input_schema"] = {
        "type": "object", "properties": {"x": {"type": "string"}},
        "required": ["x"], "additionalProperties": False,
    }
    demo["surfaces"] = {
        "cli": {"command": "demo-op"},
        "mcp": {"tool": "demo-op"},
        "ui": {"catalog": "demo"},
        "tui": {"catalog": "demo"},
        "nf_tools": True,
    }
    doc["entries"].append(demo)
    _redigest(doc)
    assert "demo-op" in nf_capabilities.help_module_text(doc)
    assert any(t["name"] == "demo-op" for t in nf_capabilities.mcp_tool_defs(doc))
    assert "demo-op" in nf_capabilities.tui_catalog_text(doc)


def test_studio_consumes_registry_with_digest_and_keyboard_catalog():
    csproj = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "NFStudio.App.csproj").read_text(encoding="utf-8")
    assert "capability-registry.json" in csproj
    assert "CopyToOutputDirectory" in csproj
    xaml = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "CommandPalettePage.xaml").read_text(encoding="utf-8")
    assert "CapabilityQueryBox" in xaml and "CapabilityList" in xaml
    assert 'AutomationProperties.Name="搜索能力目录"' in xaml
    assert 'AutomationProperties.Name="能力目录"' in xaml
    assert "CapabilityDetailBox" in xaml and "TextWrapping" in xaml
    code = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "CommandPalettePage.xaml.cs").read_text(encoding="utf-8")
    assert "CapabilityCatalog.LoadDefault()" in code
    assert "Describe()" in code
    assert "RegistryDigest" in code
    catalog = (REPO / "app" / "windows" / "src" / "NFStudio.App.Core" / "CapabilityCatalog.cs").read_text(encoding="utf-8")
    assert "CanonicalDigest" in catalog
    # 旧中文锚点现在由 zh-CN resw 拥有：源码必须走资源键，值仍是旧文案。
    import xml.etree.ElementTree as ET
    zh_resw = {
        d.attrib["name"]: (d.findtext("value") or "")
        for d in ET.parse(REPO / "app" / "windows" / "src" / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot().findall("data")
    }
    assert 'CoreUxText.Get("UxCode_CoreA_Capability_013")' in catalog
    assert "digest 校验失败" in zh_resw["UxCode_CoreA_Capability_013"]
    assert "Search(string? query)" in catalog


def test_shared_request_validator_reports_pointer_for_enum_and_bounds():
    sys.path.insert(0, str(REPO / "app" / "cli"))
    from nf_app.capability_contract import validate_request  # noqa: PLC0415
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    issues = validate_request(reg, "iade-search", {
        "home": ".", "query": "x", "field": "bogus", "limit": 1001,
    })
    by = {x["path"]: x for x in issues}
    assert "/field" in by and "enum" in by["/field"]["fix"]
    assert "/limit" in by and "maximum" in by["/limit"]["fix"]
    # CLI.md 未登记的 op 也从 core handler 字段补录，不再 open object 静默放过。
    for op, expected in (("build-why", "/old_graph"), ("source-add", "/text"),
                         ("agent-report-v2", "/draft"), ("iade-claim-create", "/home")):
        got = {x["path"] for x in validate_request(reg, op, {})}
        assert expected in got, (op, got)
