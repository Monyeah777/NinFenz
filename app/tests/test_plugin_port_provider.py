"""Plugin manifest -> nf-port-provider/1 projection and permission eligibility."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from nf_app.plugin_port_provider import contract_gate, installed_providers, provider_descriptor
from nf_app.plugin_port_invoke import selected_plugin_contract
from nf_app import plugin_lifecycle as pl

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "app/fixtures/plugin_lifecycle/bundles/com.nf.export-assistant/1.2.0/plugin.json"


def _manifest():
    m = json.loads(BASE.read_text(encoding="utf-8"))
    m["ports"] = {"provides":[{"port":"out","contract":"nf.test.export@1"}],
                  "requires":[{"port":"in","contract":"nf.test.doc@1"}]}
    return m


def test_ports_declaring_plugin_projects_to_same_provider_vocabulary():
    d = provider_descriptor(_manifest())
    assert d["schema"] == "nf-port-provider/1" and d["kind"] == "plugin"
    assert d["id"] == "plugin:com.nf.export-assistant@1.2.0"
    assert len(d["digest"]) == 64
    assert d["provides"][0]["contract"] == "nf.test.export@1"
    assert d["adapter"]["kind"] == "plugin_bundle"


def test_legacy_capabilities_only_plugin_is_unported_not_invented():
    m = json.loads(BASE.read_text(encoding="utf-8"))
    assert provider_descriptor(m) is None


def test_permission_and_installation_gate_availability_with_explanation():
    m = _manifest()
    d = provider_descriptor(m, granted_permissions=[])
    assert d["availability"] == "unavailable"
    assert d["adapter"]["missing_permissions"] == sorted(m["permissions"])
    ok = provider_descriptor(m, granted_permissions=m["permissions"])
    assert ok["availability"] == "available" and ok["adapter"]["missing_permissions"] == []
    assert provider_descriptor(m, installed=False)["availability"] == "unavailable"


def test_write_and_network_permissions_are_visible_as_effect():
    for perms, effect in [([], "read"), (["workspace.write"], "local_write"), (["network.fetch"], "external"), (["network.fetch","workspace.write"], "mixed")]:
        m = _manifest(); m["permissions"] = perms
        assert provider_descriptor(m)["side_effect"] == effect
        assert provider_descriptor(m)["consent_required"] == (effect != "read")


def test_invalid_manifest_is_not_projected():
    m = _manifest(); m["ports"]["provides"] = []
    try:
        provider_descriptor(m)
    except ValueError as exc:
        assert "invalid plugin bundle manifest" in str(exc)
    else:
        raise AssertionError("invalid manifest must be rejected")


def test_plugin_provider_can_be_selected_by_registered_route(core):
    from nf_app import core as core_bridge
    m = _manifest()
    # A real contract already present in the bundled catalog lets this smoke focus on
    # the plugin->descriptor->router path without inventing catalog semantics.
    m["ports"]["provides"][0]["contract"] = "nf.asset.legacy.text@1"
    m["ports"]["requires"] = []
    d = provider_descriptor(m, granted_permissions=m["permissions"])
    env = core_bridge.call("port-route", {"requirements": [{"contract": "nf.asset.legacy.text@1", "allow_write": True}], "providers": [d]}, explicit=str(core))
    assert env["ok"] is True, env
    plan = env["result"]
    assert plan["routable"] is True
    assert plan["requirements"][0]["chosen"]["provider_id"] == d["id"]
    assert plan["requirements"][0]["chosen"]["kind"] == "plugin"


def test_plugin_without_granted_permission_is_not_routed(core):
    from nf_app import core as core_bridge
    m = _manifest()
    m["ports"]["provides"][0]["contract"] = "nf.asset.legacy.text@1"
    m["ports"]["requires"] = []
    d = provider_descriptor(m, granted_permissions=[])
    assert d["availability"] == "unavailable"
    env = core_bridge.call("port-route", {"requirements": [{"contract":"nf.asset.legacy.text@1","allow_write":True}], "providers": [d]}, explicit=str(core))
    assert env["ok"] is True, env
    plan = env["result"]
    assert plan["routable"] is False
    cand = next(c for c in plan["requirements"][0]["candidates"] if c["provider_id"] == d["id"])
    assert cand["eligible"] is False and "provider_unavailable" in cand["reasons"]


def test_contract_gate_requires_explicit_provides():
    m = _manifest()
    assert contract_gate(m, "nf.test.export@1")["ok"] is True
    bad = contract_gate(m, "nf.test.other@1")
    assert bad["ok"] is False and bad["code"] == "port_contract_not_provided"
    raw = json.loads(BASE.read_text(encoding="utf-8"))
    no_ports = contract_gate(raw, "nf.test.export@1")
    assert no_ports["ok"] is False and no_ports["code"] == "plugin_has_no_ports"


def _sandbox_run(plugin_dir: Path, bundle: Path | None, contract: str | None, root: Path, extra=()):
    cmd = [sys.executable, "-m", "nf_app.plugin_sandbox", "run", "--plugin", str(plugin_dir),
           "--request", json.dumps({"text": "a b"}), "--consent", "--root", str(root), "--json"]
    if bundle is not None:
        cmd += ["--bundle-manifest", str(bundle)]
    if contract is not None:
        cmd += ["--contract", contract]
    cmd += list(extra)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "app" / "cli") + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)


def test_sandbox_port_contract_gate_runs_declared_plugin_and_blocks_mismatch(tmp_path):
    plugin_dir = tmp_path / "word_count"
    shutil.copytree(ROOT / "app/fixtures/plugin_sandbox/word_count", plugin_dir)
    bundle_doc = _manifest()
    bundle_doc["ports"]["provides"][0]["contract"] = "nf.asset.legacy.text@1"
    bundle_doc["ports"]["requires"] = []
    bundle = tmp_path / "plugin.json"
    bundle.write_text(json.dumps(bundle_doc, ensure_ascii=False), encoding="utf-8")
    root_ok = tmp_path / "root-ok"
    ok = _sandbox_run(plugin_dir, bundle, "nf.asset.legacy.text@1", root_ok)
    assert ok.returncode == 0, ok.stderr
    rec = json.loads(ok.stdout.strip().splitlines()[-1])
    assert rec["schema"] == "nf-plugin-sandbox-run/1" and rec["status"] == "ok"
    assert rec["result"]["words"] == 2
    assert (root_ok / "plugin-sandbox" / "audit.jsonl").is_file()
    root_bad = tmp_path / "root-bad"
    bad = _sandbox_run(plugin_dir, bundle, "nf.asset.image@1", root_bad)
    assert bad.returncode == 2
    err = json.loads(bad.stdout.strip().splitlines()[-1])
    assert err["ok"] is False and err["error"]["code"] == "port_contract_not_provided"
    assert not (root_bad / "plugin-sandbox").exists()
    incomplete = _sandbox_run(plugin_dir, bundle, None, tmp_path / "root-inc")
    assert incomplete.returncode == 2
    assert json.loads(incomplete.stdout.strip().splitlines()[-1])["error"]["code"] == "port_arguments_incomplete"
    legacy = tmp_path / "legacy.json"
    legacy.write_text(BASE.read_text(encoding="utf-8"), encoding="utf-8")
    nop = _sandbox_run(plugin_dir, legacy, "nf.test.export@1", tmp_path / "root-nop")
    assert nop.returncode == 2
    assert json.loads(nop.stdout.strip().splitlines()[-1])["error"]["code"] == "plugin_has_no_ports"


def test_sandbox_reenter_asset_opt_in_proposes_candidate_only(tmp_path, core):
    from nf_app import core as core_bridge
    from nf_app.plugin_sandbox import verify_record
    plugin_dir = tmp_path / "word_count"
    shutil.copytree(ROOT / "app/fixtures/plugin_sandbox/word_count", plugin_dir)
    bundle_doc = _manifest()
    bundle_doc["ports"]["provides"][0]["contract"] = "nf.asset.legacy.text@1"
    bundle_doc["ports"]["requires"] = []
    bundle = tmp_path / "plugin.json"
    bundle.write_text(json.dumps(bundle_doc, ensure_ascii=False), encoding="utf-8")
    root = tmp_path / "root"
    p = _sandbox_run(plugin_dir, bundle, "nf.asset.legacy.text@1", root, extra=("--reenter-asset",))
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["schema"] == "nf-plugin-sandbox-port-run/1"
    rec = out["record"]
    assert rec["status"] == "ok" and verify_record(rec)["ok"] is True
    reentry = out["reentry"]
    assert reentry["schema"] == "nf-asset-ledger-entry/1" and reentry["status"] == "candidate"
    aid = reentry["id"]
    assert aid.startswith("a_plug-")
    cand = json.loads((root / "asset-ledger" / "candidate" / f"{aid}.json").read_text(encoding="utf-8"))
    assert cand["status"] == "candidate"
    assert cand["interfaces"]["provides"][0]["contract"] == "nf.asset.legacy.text@1"
    assert cand["digest"] == rec["result_digest"]
    assert cand["provenance"]["derived_from"]["sandbox_record_digest"] == rec["record_digest"]
    assert cand["provenance"]["derived_from"]["run_id"] == rec["run_id"]
    assert not (root / "asset-ledger" / "accepted").exists()
    env = core_bridge.call("port-route", {"root": str(root), "requirements": [{"contract": "nf.asset.legacy.text@1"}]}, explicit=str(core))
    assert env["ok"] is True and env["result"]["routable"] is False
    root2 = tmp_path / "root2"
    bad = _sandbox_run(plugin_dir, None, None, root2, extra=("--reenter-asset",))
    assert bad.returncode == 2
    assert json.loads(bad.stdout.strip().splitlines()[-1])["error"]["code"] == "reenter_requires_port_contract"
    assert not (root2 / "plugin-sandbox").exists()


def test_selected_plugin_contract_refuses_ambiguous_or_unselected():
    m = _manifest()
    pid = "plugin:com.nf.export-assistant@1.2.0"
    def plan(reqs):
        return {"schema": "nf-port-route-plan/1", "routable": True, "requirements": reqs}
    ok = selected_plugin_contract(plan([{"contract": "nf.test.export@1", "chosen": {"provider_id": pid, "kind": "plugin", "matched_contract": "nf.test.export@1"}}]), m)
    assert ok["ok"] is True and ok["contract"] == "nf.test.export@1"
    unselected = selected_plugin_contract(plan([{"contract": "x", "chosen": {"provider_id": "core_op:a", "kind": "core_op"}}]), m)
    assert unselected["ok"] is False and unselected["code"] == "provider_not_chosen"
    ambiguous = selected_plugin_contract(plan([
        {"contract": "nf.test.export@1", "chosen": {"provider_id": pid, "kind": "plugin", "matched_contract": "nf.test.export@1"}},
        {"contract": "nf.test.other@1", "chosen": {"provider_id": pid, "kind": "plugin", "matched_contract": "nf.test.other@1"}},
    ]), m)
    assert ambiguous["ok"] is False and ambiguous["code"] == "ambiguous_chosen_contract"


def test_sandbox_route_plan_must_choose_bundle_provider(tmp_path, core):
    from nf_app import core as core_bridge
    plugin_dir = tmp_path / "word_count"
    shutil.copytree(ROOT / "app/fixtures/plugin_sandbox/word_count", plugin_dir)
    bundle_doc = _manifest()
    bundle_doc["ports"]["provides"][0]["contract"] = "nf.asset.legacy.text@1"
    bundle_doc["ports"]["requires"] = []
    bundle = tmp_path / "plugin.json"
    bundle.write_text(json.dumps(bundle_doc, ensure_ascii=False), encoding="utf-8")
    provider = provider_descriptor(bundle_doc, granted_permissions=bundle_doc["permissions"])
    env = core_bridge.call("port-route", {"requirements": [{"contract": "nf.asset.legacy.text@1", "allow_write": True}], "providers": [provider]}, explicit=str(core))
    assert env["ok"] is True and env["result"]["routable"] is True
    plan_path = tmp_path / "route-plan.json"
    plan_path.write_text(json.dumps(env["result"], ensure_ascii=False), encoding="utf-8")
    root = tmp_path / "root-route"
    p = _sandbox_run(plugin_dir, bundle, None, root, extra=("--route-plan", str(plan_path)))
    assert p.returncode == 0, p.stderr
    rec = json.loads(p.stdout.strip().splitlines()[-1])
    assert rec["schema"] == "nf-plugin-sandbox-run/1" and rec["status"] == "ok"
    assert (root / "plugin-sandbox" / "audit.jsonl").is_file()
    env2 = core_bridge.call("port-route", {"requirements": [{"contract": "nf.op.assemble.out@1", "allow_write": True, "available": ["nf.op.assemble.in@1"]}]}, explicit=str(core))
    assert env2["ok"] is True and env2["result"]["routable"] is True
    plan2 = tmp_path / "route-plan2.json"
    plan2.write_text(json.dumps(env2["result"], ensure_ascii=False), encoding="utf-8")
    root_bad = tmp_path / "root-route-bad"
    bad = _sandbox_run(plugin_dir, bundle, None, root_bad, extra=("--route-plan", str(plan2)))
    assert bad.returncode == 2
    assert json.loads(bad.stdout.strip().splitlines()[-1])["error"]["code"] == "provider_not_chosen"
    assert not (root_bad / "plugin-sandbox").exists()
    conflict = _sandbox_run(plugin_dir, bundle, "nf.asset.legacy.text@1", tmp_path / "root-c", extra=("--route-plan", str(plan_path)))
    assert json.loads(conflict.stdout.strip().splitlines()[-1])["error"]["code"] == "route_plan_conflicts_with_contract"
    root_re = tmp_path / "root-route-reentry"
    re_p = _sandbox_run(plugin_dir, bundle, None, root_re, extra=("--route-plan", str(plan_path), "--reenter-asset"))
    assert re_p.returncode == 0, re_p.stderr
    out = json.loads(re_p.stdout.strip().splitlines()[-1])
    assert out["schema"] == "nf-plugin-sandbox-port-run/1"
    assert out["reentry"]["status"] == "candidate"
    cand = json.loads((root_re / "asset-ledger" / "candidate" / f"{out['reentry']['id']}.json").read_text(encoding="utf-8"))
    assert cand["interfaces"]["provides"][0]["contract"] == "nf.asset.legacy.text@1"


def test_selected_plugin_contract_accepts_slot_route_documents():
    m = _manifest()
    pid = "plugin:com.nf.export-assistant@1.2.0"
    def slot_doc(schema):
        return {"schema": schema, "routable": True, "plans": [{"slot": "brief", "contract": "nf.test.export@1", "plan": {"steps": [{"provider_id": pid, "kind": "plugin"}]}}]}
    for schema in ("nf-template-route-plan/1", "nf-order-route-plan/1"):
        sel = selected_plugin_contract(slot_doc(schema), m)
        assert sel["ok"] is True and sel["contract"] == "nf.test.export@1"
    batch = {"schema": "nf-order-batch-route-plan/1", "routable": True, "rows": [{"row": 1, "route_plan": slot_doc("nf-order-route-plan/1")}]}
    sel = selected_plugin_contract(batch, m)
    assert sel["ok"] is True and sel["contract"] == "nf.test.export@1"
    unselected = slot_doc("nf-order-route-plan/1")
    unselected["plans"][0]["plan"]["steps"][0]["provider_id"] = "core_op:assemble"
    assert selected_plugin_contract(unselected, m)["code"] == "provider_not_chosen"
    unselected["routable"] = False
    assert selected_plugin_contract(unselected, m)["code"] == "route_not_routable"


def test_sandbox_route_plan_order_plan_chooses_plugin_contract(tmp_path, core):
    from nf_app import core as core_bridge
    plugin_dir = tmp_path / "word_count"
    shutil.copytree(ROOT / "app/fixtures/plugin_sandbox/word_count", plugin_dir)
    bundle_doc = _manifest()
    bundle_doc["ports"]["provides"][0]["contract"] = "nf.asset.legacy.text@1"
    bundle_doc["ports"]["requires"] = []
    bundle = tmp_path / "plugin.json"
    bundle.write_text(json.dumps(bundle_doc, ensure_ascii=False), encoding="utf-8")
    provider = provider_descriptor(bundle_doc, granted_permissions=bundle_doc["permissions"])
    order = json.loads((ROOT / "app/fixtures/schema/valid/nf-production-order/basic.json").read_text(encoding="utf-8"))
    order["inputs"][0]["contract"] = "nf.asset.legacy.text@1"
    env = core_bridge.call("order-port-plan", {"order": order, "providers": [provider], "allow_write": True}, explicit=str(core))
    assert env["ok"] is True and env["result"]["schema"] == "nf-order-route-plan/1"
    assert env["result"]["routable"] is True
    assert env["result"]["plans"][0]["plan"]["steps"][0]["provider_id"] == provider["id"]
    plan_path = tmp_path / "order-plan.json"
    plan_path.write_text(json.dumps(env["result"], ensure_ascii=False), encoding="utf-8")
    root = tmp_path / "root-order"
    p = _sandbox_run(plugin_dir, bundle, None, root, extra=("--route-plan", str(plan_path), "--reenter-asset"))
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["schema"] == "nf-plugin-sandbox-port-run/1"
    rec = out["record"]
    assert rec["status"] == "ok" and rec["result"]["words"] == 2
    reentry = out["reentry"]
    assert reentry["status"] == "candidate"
    cand = json.loads((root / "asset-ledger" / "candidate" / f"{reentry['id']}.json").read_text(encoding="utf-8"))
    assert cand["interfaces"]["provides"][0]["contract"] == "nf.asset.legacy.text@1"


def test_installed_plugin_providers_follow_lifecycle_state(tmp_path):
    from nf_app import plugin_lifecycle as pl
    bundles = tmp_path / "bundles"
    src = ROOT / "app/fixtures/plugin_lifecycle/bundles/com.nf.word-count/1.1.0/plugin.json"
    dst = bundles / "com.nf.word-count" / "1.1.0" / "plugin.json"
    dst.parent.mkdir(parents=True)
    doc = json.loads(src.read_text(encoding="utf-8"))
    doc["ports"] = {"provides": [{"port": "out", "contract": "nf.asset.legacy.text@1"}], "requires": []}
    dst.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    second = bundles / "com.nf.export-assistant" / "1.2.0" / "plugin.json"
    second.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / "app/fixtures/plugin_lifecycle/bundles/com.nf.export-assistant/1.2.0/plugin.json", second)
    root = tmp_path / "root"
    pl.install(root, "com.nf.word-count", version="1.1.0", bundles=bundles)
    got = installed_providers(root, bundles=bundles, granted_permissions=doc["permissions"])
    assert got["schema"] == "nf-plugin-provider-list/1"
    assert len(got["providers"]) == 1
    provider = got["providers"][0]
    assert provider["id"] == "plugin:com.nf.word-count@1.1.0"
    assert provider["kind"] == "plugin" and provider["availability"] == "available"
    pl.disable(root, "com.nf.word-count", bundles=bundles, reason="test disable")
    disabled = installed_providers(root, bundles=bundles, granted_permissions=doc["permissions"])
    assert disabled["providers"][0]["availability"] == "unavailable"
    pl.enable(root, "com.nf.word-count", bundles=bundles, reason="test enable")
    enabled = installed_providers(root, bundles=bundles, granted_permissions=doc["permissions"])
    assert enabled["providers"][0]["availability"] == "available"
    without_grant = installed_providers(root, bundles=bundles, granted_permissions=[])
    assert without_grant["providers"][0]["availability"] == "unavailable"
    assert without_grant["providers"][0]["adapter"]["missing_permissions"] == sorted(doc["permissions"])
    pl.install(root, "com.nf.export-assistant", version="1.2.0", bundles=bundles)
    pl.enable(root, "com.nf.export-assistant", bundles=bundles)
    mixed = installed_providers(root, bundles=bundles, granted_permissions=["workspace.read"])
    assert "com.nf.export-assistant" in mixed["unported"]
    assert {p["id"] for p in mixed["providers"]} == {"plugin:com.nf.word-count@1.1.0"}


def test_installed_provider_routes_and_executes_via_route_plan(tmp_path, core):
    from nf_app import core as core_bridge
    from nf_app import plugin_lifecycle as pl
    bundles = tmp_path / "bundles"
    src = ROOT / "app/fixtures/plugin_lifecycle/bundles/com.nf.word-count/1.1.0/plugin.json"
    dst = bundles / "com.nf.word-count" / "1.1.0" / "plugin.json"
    dst.parent.mkdir(parents=True)
    doc = json.loads(src.read_text(encoding="utf-8"))
    doc["ports"] = {"provides": [{"port": "out", "contract": "nf.asset.legacy.text@1"}], "requires": []}
    dst.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    lifecycle_root = tmp_path / "lifecycle"
    pl.install(lifecycle_root, "com.nf.word-count", version="1.1.0", bundles=bundles)
    found = installed_providers(lifecycle_root, bundles=bundles, granted_permissions=doc["permissions"])
    assert len(found["providers"]) == 1
    env = core_bridge.call("port-route", {"requirements": [{"contract": "nf.asset.legacy.text@1", "allow_write": True}],
                                          "providers": found["providers"]}, explicit=str(core))
    assert env["ok"] is True and env["result"]["routable"] is True
    chosen = env["result"]["requirements"][0]["chosen"]
    assert chosen["provider_id"] == "plugin:com.nf.word-count@1.1.0" and chosen["kind"] == "plugin"
    plan_path = tmp_path / "installed-route-plan.json"
    plan_path.write_text(json.dumps(env["result"], ensure_ascii=False), encoding="utf-8")
    plugin_dir = tmp_path / "word_count"
    shutil.copytree(ROOT / "app/fixtures/plugin_sandbox/word_count", plugin_dir)
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    root = tmp_path / "e2e-root"
    p = _sandbox_run(plugin_dir, bundle_path, None, root, extra=("--route-plan", str(plan_path), "--reenter-asset"))
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["schema"] == "nf-plugin-sandbox-port-run/1"
    assert out["record"]["status"] == "ok" and out["record"]["result"]["words"] == 2
    assert out["reentry"]["status"] == "candidate"
    cand = json.loads((root / "asset-ledger" / "candidate" / f"{out['reentry']['id']}.json").read_text(encoding="utf-8"))
    assert cand["status"] == "candidate"
    assert cand["interfaces"]["provides"][0]["contract"] == "nf.asset.legacy.text@1"
    assert not (root / "asset-ledger" / "accepted").exists()


def test_plugin_lifecycle_providers_cli(tmp_path):
    from nf_app import plugin_lifecycle as pl
    bundles = tmp_path / "bundles"
    src = ROOT / "app/fixtures/plugin_lifecycle/bundles/com.nf.word-count/1.1.0/plugin.json"
    dst = bundles / "com.nf.word-count" / "1.1.0" / "plugin.json"
    dst.parent.mkdir(parents=True)
    doc = json.loads(src.read_text(encoding="utf-8"))
    doc["ports"] = {"provides": [{"port": "out", "contract": "nf.asset.legacy.text@1"}], "requires": []}
    dst.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    root = tmp_path / "root"
    pl.install(root, "com.nf.word-count", version="1.1.0", bundles=bundles)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "app" / "cli") + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    cmd = [sys.executable, "-m", "nf_app", "--json", "plugin-lifecycle", "providers", "--root", str(root), "--bundles", str(bundles)]
    ok = subprocess.run(cmd + ["--granted-permissions", "workspace.read"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert ok.returncode == 0, ok.stderr
    env_ok = json.loads(ok.stdout)
    assert env_ok["ok"] is True and env_ok["result"]["schema"] == "nf-plugin-provider-list/1"
    assert env_ok["result"]["providers"][0]["id"] == "plugin:com.nf.word-count@1.1.0"
    assert env_ok["result"]["providers"][0]["availability"] == "available"
    no_grant = subprocess.run(cmd + ["--granted-permissions", ""], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert no_grant.returncode == 0
    env_no = json.loads(no_grant.stdout)
    assert env_no["result"]["providers"][0]["availability"] == "unavailable"
    assert env_no["result"]["providers"][0]["adapter"]["missing_permissions"] == sorted(doc["permissions"])


def test_plugin_lifecycle_port_exec_routes_installed_provider_and_reenters(tmp_path):
    from nf_app import plugin_lifecycle as pl
    bundles = tmp_path / "bundles"
    src = ROOT / "app/fixtures/plugin_lifecycle/bundles/com.nf.word-count/1.1.0/plugin.json"
    dst = bundles / "com.nf.word-count" / "1.1.0" / "plugin.json"
    dst.parent.mkdir(parents=True)
    doc = json.loads(src.read_text(encoding="utf-8"))
    doc["ports"] = {"provides": [{"port": "out", "contract": "nf.asset.legacy.text@1"}], "requires": []}
    dst.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    root = tmp_path / "root"
    pl.install(root, "com.nf.word-count", version="1.1.0", bundles=bundles)
    plugin_dir = tmp_path / "word_count"
    shutil.copytree(ROOT / "app/fixtures/plugin_sandbox/word_count", plugin_dir)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "app" / "cli") + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    cmd = [sys.executable, "-m", "nf_app", "--json", "plugin-lifecycle", "port-exec",
           "--root", str(root), "--bundles", str(bundles), "--plugin-id", "com.nf.word-count",
           "--contract", "nf.asset.legacy.text@1", "--plugin-dir", str(plugin_dir),
           "--request", json.dumps({"text": "a b"}), "--consent", "--reenter-asset",
           "--granted-permissions", "workspace.read"]
    ok = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    env_ok = json.loads(ok.stdout)
    assert env_ok["ok"] is True, env_ok
    out = env_ok["result"]
    assert out["schema"] == "nf-plugin-port-exec/1"
    assert out["provider_id"] == "plugin:com.nf.word-count@1.1.0"
    assert out["record"]["status"] == "ok" and out["record"]["result"]["words"] == 2
    reentry = out["reentry"]
    assert reentry["status"] == "candidate"
    cand = json.loads((root / "asset-ledger" / "candidate" / f"{reentry['id']}.json").read_text(encoding="utf-8"))
    assert cand["interfaces"]["provides"][0]["contract"] == "nf.asset.legacy.text@1"
    assert not (root / "asset-ledger" / "accepted").exists()
    bad_cmd = [c.replace("nf.asset.legacy.text@1", "nf.asset.image@1") for c in cmd]
    bad = subprocess.run(bad_cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert bad.returncode != 0
    bad_env = json.loads(bad.stdout)
    assert bad_env["ok"] is False and bad_env["error"]["code"] == "NF-PTR-021"


def test_meta_skill_port_route_uses_pack_provider_and_contracts(tmp_path, core):
    from nf_app import core as core_bridge
    out = tmp_path / "skill"
    out.mkdir()
    env_export = core_bridge.call("export", {"markdown": "# demo\n", "format": "skill", "out_dir": str(out),
                                              "title": "演示技能", "project_id": "demo-project"}, explicit=str(core))
    assert env_export["ok"] is True, env_export
    pack = out / "result.skill.zip"
    assert pack.is_file()
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "app" / "cli") + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    cmd = [sys.executable, "-m", "nf_app", "--json", "meta", "skill-port-route", "--pack", str(pack),
           "--contract", "nf.skill.demo-project.result@1", "--available", "nf.skill.demo-project.request@1"]
    ok = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    env_ok = json.loads(ok.stdout)
    assert env_ok["ok"] is True, env_ok
    plan = env_ok["result"]
    assert plan["routable"] is True
    chosen = plan["requirements"][0]["chosen"]
    assert chosen["provider_id"] == "skill:demo-project@0.1.0" and chosen["kind"] == "skill"
    bad = [c.replace("nf.skill.demo-project.result@1", "nf.skill.other.result@1") for c in cmd]
    env_bad = subprocess.run(bad, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert env_bad.returncode != 0
    env_bad_json = json.loads(env_bad.stdout)
    assert env_bad_json["ok"] is False and env_bad_json["error"]["code"] == "NF-PTR-021"
