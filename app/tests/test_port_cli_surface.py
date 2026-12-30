"""Real CLI surface smoke: read port ops execute; ledger write ops stay behind consent."""
from __future__ import annotations

import json
from pathlib import Path

from conftest import run_cli

ROOT = Path(__file__).resolve().parents[2]


def test_dev_run_exposes_port_route_and_port_plan():
    req = {"requirements":[{"contract":"nf.op.assemble.out@1","allow_write":True,"available":["nf.op.assemble.in@1"]}]}
    r = run_cli("dev","run","--op","port-route","--input",json.dumps(req),"--json")
    env = r.envelope(); assert env["ok"] is True
    plan = env["result"]
    assert plan["routable"] is True and plan["requirements"][0]["chosen"]["provider_id"] == "core_op:assemble"
    req2 = {"goal":"nf.op.assemble.out@1","seeds":["nf.op.assemble.in@1"],"allow_write":True}
    r2 = run_cli("dev","run","--op","port-plan","--input",json.dumps(req2),"--json")
    env2 = r2.envelope(); assert env2["ok"] is True
    cl = env2["result"]
    assert cl["reachable"] is True and cl["steps"][0]["provider_id"] == "core_op:assemble"


def test_ledger_write_requires_explicit_approval_and_creates_nothing(tmp_path):
    asset = {"schema":"nf-asset/2","id":"a_cli-gate","kind":"text","name":"CLI gate","digest":"c"*64,"size":1,"revision":1,"status":"candidate","interfaces":{"provides":[{"port":"legacy","contract":"nf.asset.legacy.text@1"}],"requires":[]},"provenance":{"source_digest":"d"*64,"captured_at":"2026-01-01T00:00:00Z"}}
    req = {"root":str(tmp_path / "root"),"asset":asset}
    r = run_cli("dev","run","--op","asset-ledger-propose","--input",json.dumps(req),"--json")
    assert r.returncode != 0
    env = r.json(); assert env["ok"] is False and env["error"]["code"] == "NF-E-003"
    assert any(w in env["error"]["message"] for w in ("approve", "同意", "审批"))
    assert not (tmp_path / "root" / "asset-ledger").exists()


def test_dev_run_exposes_template_port_requirements_and_plan():
    t = json.loads((ROOT / "app/fixtures/production-template/valid/nf-production-template.json").read_text(encoding="utf-8"))
    t["slots"][0]["contract"] = "nf.asset.text@1"
    r = run_cli("dev","run","--op","template-port-requirements","--input",json.dumps({"template":t}),"--json")
    env = r.envelope(); assert env["ok"] is True
    assert env["result"]["requirements"][0]["slot"] == "brief"
    assert env["result"]["requirements"][0]["contract"] == "nf.asset.text@1"
    provider = {"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":"a"*64,"provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],"availability":"available","side_effect":"read","consent_required":False}
    r2 = run_cli("dev","run","--op","template-port-plan","--input",json.dumps({"template":t,"providers":[provider]}),"--json")
    env2 = r2.envelope(); assert env2["ok"] is True
    plan = env2["result"]
    assert plan["routable"] is True
    assert plan["plans"][0]["plan"]["steps"][0]["provider_id"] == "asset:a_text"


def test_mcp_generated_tool_list_exposes_port_and_template_ops():
    mcp = json.loads((ROOT / "app/mcp-capability-tools.json").read_text(encoding="utf-8"))
    by = {t["name"]: t for t in mcp["tools"]}
    for name in ("port-route","port-plan","port-graph-check","port-stale-diff","template-port-requirements","template-port-plan","asset-ledger-list","asset-ledger-verify","port-call","port-plan-call","asset-ledger-propose","asset-ledger-review","asset-ledger-promote","asset-ledger-deprecate","asset-ledger-mark-stale","asset-ledger-refresh","port-invoke"):
        assert name in by
    for name in ("asset-ledger-propose","asset-ledger-review","asset-ledger-promote","asset-ledger-deprecate","asset-ledger-mark-stale","asset-ledger-refresh"):
        assert by[name]["annotations"].get("readOnlyHint") is False
    for name in ("port-route","port-plan","template-port-plan","asset-ledger-verify","port-call","port-plan-call"):
        assert by[name]["annotations"].get("readOnlyHint") is True


def _write_grant(tmp_path, buckets=("edit",), name="grant.json"):
    g = tmp_path / name
    g.write_text(json.dumps({"schema":"nf-capability-grant/1","session":"port-cli-test","actor":{"kind":"human","id":"tester"},"granted":list(buckets),"denied":[]}), encoding="utf-8")
    return g


def test_granted_propose_review_routes_accepted_asset(tmp_path):
    grant_env = {"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path))}
    root = str(tmp_path / "root")
    asset = {"schema":"nf-asset/2","id":"a_cli-approved","kind":"text","name":"CLI approved","digest":"c"*64,"size":1,"revision":1,"status":"candidate","interfaces":{"provides":[{"port":"legacy","contract":"nf.asset.legacy.text@1"}],"requires":[]},"provenance":{"source_digest":"d"*64,"captured_at":"2026-01-01T00:00:00Z"}}
    p = run_cli("dev","run","--op","asset-ledger-propose","--input",json.dumps({"root":root,"asset":asset}),"--approve","--json",env=grant_env)
    env = p.envelope(); assert env["ok"] is True and env["result"]["status"] == "candidate"
    r = run_cli("dev","run","--op","asset-ledger-review","--input",json.dumps({"root":root,"id":"a_cli-approved","decision":"accept","reviewer":"tester","at":"2026-01-02T00:00:00Z","note":"cli"}),"--approve","--json",env=grant_env)
    env2 = r.envelope(); assert env2["ok"] is True and env2["result"]["status"] == "accepted"
    q = run_cli("dev","run","--op","port-route","--input",json.dumps({"root":root,"requirements":[{"contract":"nf.asset.legacy.text@1"}]}),"--json")
    env3 = q.envelope(); assert env3["ok"] is True
    assert env3["result"]["routable"] is True
    assert env3["result"]["requirements"][0]["chosen"]["provider_id"] == "asset:a_cli-approved"


def test_reentry_provenance_candidate_review_then_route(tmp_path):
    env_grant = {"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path))}
    root = str(tmp_path / "root")
    prov = json.loads((ROOT / "app/fixtures/schema/valid/nf-provenance/minimal.json").read_text(encoding="utf-8"))
    req = {"root": root, "provenance": prov, "content_len": 3, "contract": "nf.asset.text@1", "at": "2026-01-02T00:00:00Z"}
    r = run_cli("dev","run","--op","asset-ledger-reenter","--input",json.dumps(req),"--approve","--json",env=env_grant)
    env = r.envelope(); assert env["ok"] is True
    aid = env["result"]["id"]; assert env["result"]["status"] == "candidate"
    rv = run_cli("dev","run","--op","asset-ledger-review","--input",json.dumps({"root":root,"id":aid,"decision":"accept","reviewer":"tester","at":"2026-01-03T00:00:00Z","note":"reentry ok"}),"--approve","--json",env=env_grant)
    env2 = rv.envelope(); assert env2["ok"] is True and env2["result"]["status"] == "accepted"
    rt = run_cli("dev","run","--op","port-route","--input",json.dumps({"root":root,"requirements":[{"contract":"nf.asset.text@1"}]}),"--json")
    env3 = rt.envelope(); assert env3["ok"] is True
    assert env3["result"]["routable"] is True
    assert env3["result"]["requirements"][0]["chosen"]["provider_id"] == "asset:" + aid


def test_real_assemble_provenance_reenter_review_route(core, tmp_path):
    from nf_app import core as core_bridge
    from test_explain_perf import _build_fixture
    fx = _build_fixture(Path(core), 1)
    req = {"plan": fx["plan"], "spec": fx["spec"], "inputs": fx["inputs"], "with_spans": True, "with_provenance": True, "order": fx["order"]}
    env = core_bridge.call("assemble", req, explicit=str(core))
    assert env["ok"] is True, env
    prov = env["result"]["provenance"]
    assert prov["schema"] == "nf-provenance/1"
    content_len = len(env["result"]["markdown"].encode("utf-8"))
    grant_env = {"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path))}
    root = str(tmp_path / "root")
    r = run_cli("dev","run","--op","asset-ledger-reenter","--input",json.dumps({"root":root,"provenance":prov,"content_len":content_len,"contract":"nf.asset.text@1","at":"2026-02-01T00:00:00Z"}),"--approve","--json",env=grant_env)
    env2 = r.envelope(); assert env2["ok"] is True
    aid = env2["result"]["id"]
    rv = run_cli("dev","run","--op","asset-ledger-review","--input",json.dumps({"root":root,"id":aid,"decision":"accept","reviewer":"tester","at":"2026-02-02T00:00:00Z","note":"real assemble provenance"}),"--approve","--json",env=grant_env)
    env3 = rv.envelope(); assert env3["ok"] is True and env3["result"]["status"] == "accepted"
    rt = run_cli("dev","run","--op","port-route","--input",json.dumps({"root":root,"requirements":[{"contract":"nf.asset.text@1"}]}),"--json")
    env4 = rt.envelope(); assert env4["ok"] is True
    assert env4["result"]["routable"] is True
    assert env4["result"]["requirements"][0]["chosen"]["provider_id"] == "asset:" + aid


def test_order_port_plan_through_dev_run():
    order = json.loads((ROOT / "app/fixtures/schema/valid/nf-production-order/basic.json").read_text(encoding="utf-8"))
    order["inputs"][0]["contract"] = "nf.asset.text@1"
    provider = {"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":"a"*64,"provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],"availability":"available","side_effect":"read","consent_required":False}
    r = run_cli("dev","run","--op","order-port-plan","--input",json.dumps({"order":order,"providers":[provider]}),"--json")
    env = r.envelope(); assert env["ok"] is True
    plan = env["result"]
    assert plan["routable"] is True and plan["legacy"] is False
    assert plan["plans"][0]["plan"]["steps"][0]["provider_id"] == "asset:a_text"


def test_order_batch_port_plan_through_dev_run():
    order = json.loads((ROOT / "app/fixtures/schema/valid/nf-production-order/basic.json").read_text(encoding="utf-8"))
    order["inputs"][0]["contract"] = "nf.asset.text@1"
    batch = {"schema": "nf-order-batch/1", "id": "ob_smoke-0001",
             "rows": [{"row": 1, "key": "A", "status": "succeeded", "order_id": order["id"]}]}
    provider = {"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":"a"*64,
                "provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],
                "availability":"available","side_effect":"read","consent_required":False}
    r = run_cli("dev","run","--op","order-batch-port-plan","--input",json.dumps({"batch":batch,"orders":[order],"providers":[provider]}),"--json")
    env = r.envelope(); assert env["ok"] is True
    plan = env["result"]
    assert plan["routable"] is True and plan["summary"]["planned"] == 1 and plan["legacy_orders"] == 0
    assert plan["rows"][0]["route_plan"]["plans"][0]["plan"]["steps"][0]["provider_id"] == "asset:a_text"
    r2 = run_cli("dev","run","--op","order-batch-port-plan","--input",json.dumps({"batch":batch,"orders":[],"providers":[provider]}),"--json")
    env2 = r2.envelope(); assert env2["ok"] is True
    missing = env2["result"]
    assert missing["routable"] is False and missing["summary"]["missing_orders"] == 1
    assert missing["rows"][0]["error"] == "missing_order" and missing["rows"][0]["route_plan"] is None


def test_port_plan_stale_detects_template_and_order_provider_change():
    def prov(digest):
        return {"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":digest*64,
                "provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],
                "availability":"available","side_effect":"read","consent_required":False}
    t = json.loads((ROOT / "app/fixtures/production-template/valid/nf-production-template.json").read_text(encoding="utf-8"))
    t["slots"][0]["contract"] = "nf.asset.text@1"
    tp = run_cli("dev","run","--op","template-port-plan","--input",json.dumps({"template":t,"providers":[prov("a")]}),"--json").envelope()
    assert tp["ok"] is True
    old_t = tp["result"]
    same = run_cli("dev","run","--op","port-plan-stale","--input",json.dumps({"previous":old_t,"template":t,"providers":[prov("a")]}),"--json").envelope()
    assert same["ok"] is True and same["result"]["stale"] is False
    assert same["result"]["refreshed_plan"]["schema"] == "nf-template-route-plan/1"
    assert same["result"]["refreshed_plan"]["plan_digest"] == same["result"]["current_plan_digest"]
    changed = run_cli("dev","run","--op","port-plan-stale","--input",json.dumps({"previous":old_t,"template":t,"providers":[prov("b")]}),"--json").envelope()
    assert changed["ok"] is True
    d = changed["result"]
    assert d["schema"] == "nf-port-plan-stale-diff/1" and d["plan_schema"] == "nf-template-route-plan/1"
    assert d["stale"] is True and "slot:brief" in d["stale_branches"]
    assert d["changed_providers"] and d["previous_plan_digest"] != d["current_plan_digest"]
    assert d["refreshed_plan"]["schema"] == "nf-template-route-plan/1"
    assert d["refreshed_plan"]["plan_digest"] == d["current_plan_digest"]
    assert d["refreshed_plan"]["plan_digest"] != d["previous_plan_digest"]
    order = json.loads((ROOT / "app/fixtures/schema/valid/nf-production-order/basic.json").read_text(encoding="utf-8"))
    order["inputs"][0]["contract"] = "nf.asset.text@1"
    op = run_cli("dev","run","--op","order-port-plan","--input",json.dumps({"order":order,"providers":[prov("a")]}),"--json").envelope()
    assert op["ok"] is True
    od = run_cli("dev","run","--op","port-plan-stale","--input",json.dumps({"previous":op["result"],"order":order,"providers":[prov("b")]}),"--json").envelope()
    assert od["ok"] is True and od["result"]["stale"] is True
    assert od["result"]["plan_schema"] == "nf-order-route-plan/1" and "slot:brief" in od["result"]["stale_branches"]
    assert od["result"]["refreshed_plan"]["schema"] == "nf-order-route-plan/1"
    assert od["result"]["refreshed_plan"]["plan_digest"] == od["result"]["current_plan_digest"]


def test_ledger_promote_and_deprecate_lifecycle_via_cli(tmp_path):
    env_grant = {"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path))}
    root = str(tmp_path / "root")
    asset = {"schema":"nf-asset/2","id":"a_cli-lifecycle","kind":"text","name":"CLI lifecycle","digest":"c"*64,"size":1,"revision":1,"status":"candidate",
             "interfaces":{"provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[]},
             "provenance":{"source_digest":"d"*64,"captured_at":"2026-01-01T00:00:00Z"}}
    r = run_cli("dev","run","--op","asset-ledger-propose","--input",json.dumps({"root":root,"asset":asset}),"--approve","--json",env=env_grant)
    assert r.envelope()["ok"] is True
    rv = run_cli("dev","run","--op","asset-ledger-review","--input",json.dumps({"root":root,"id":"a_cli-lifecycle","decision":"accept","reviewer":"tester","at":"2026-01-02T00:00:00Z","note":"ok"}),"--approve","--json",env=env_grant)
    assert rv.envelope()["ok"] is True
    route_req = {"root":root,"requirements":[{"contract":"nf.asset.text@1"}]}
    routed = run_cli("dev","run","--op","port-route","--input",json.dumps(route_req),"--json").envelope()
    assert routed["ok"] is True and routed["result"]["routable"] is True
    assert routed["result"]["requirements"][0]["chosen"]["provider_id"] == "asset:a_cli-lifecycle"
    # 没有 --approve 的晋升不能改分区
    denied = run_cli("dev","run","--op","asset-ledger-promote","--input",json.dumps({"root":root,"id":"a_cli-lifecycle","reviewer":"curator","at":"2026-01-03T00:00:00Z","note":"stable"}),"--json",env=env_grant)
    denv = denied.envelope(); assert denv["ok"] is False and denv["error"]["code"] == "NF-E-003"
    assert (tmp_path / "root" / "asset-ledger" / "accepted" / "a_cli-lifecycle.json").is_file()
    assert not (tmp_path / "root" / "asset-ledger" / "canonical").exists()
    promoted = run_cli("dev","run","--op","asset-ledger-promote","--input",json.dumps({"root":root,"id":"a_cli-lifecycle","reviewer":"curator","at":"2026-01-03T00:00:00Z","note":"stable"}),"--approve","--json",env=env_grant)
    penv = promoted.envelope(); assert penv["ok"] is True
    assert penv["result"]["status"] == "canonical"
    assert (tmp_path / "root" / "asset-ledger" / "canonical" / "a_cli-lifecycle.json").is_file()
    assert not (tmp_path / "root" / "asset-ledger" / "accepted" / "a_cli-lifecycle.json").exists()
    routed2 = run_cli("dev","run","--op","port-route","--input",json.dumps(route_req),"--json").envelope()
    assert routed2["ok"] is True and routed2["result"]["routable"] is True
    assert routed2["result"]["requirements"][0]["chosen"]["provider_id"] == "asset:a_cli-lifecycle"
    dep = run_cli("dev","run","--op","asset-ledger-deprecate","--input",json.dumps({"root":root,"id":"a_cli-lifecycle","reviewer":"curator","at":"2026-01-06T00:00:00Z","note":"superseded","replaced_by":{"id":"a_next-1","digest":"e"*64,"revision":1,"relation":"superseded-by"}}),"--approve","--json",env=env_grant)
    denv2 = dep.envelope(); assert denv2["ok"] is True and denv2["result"]["status"] == "deprecated"
    assert denv2["result"]["record"]["replaced_by"]["id"] == "a_next-1"
    assert (tmp_path / "root" / "asset-ledger" / "deprecated" / "a_cli-lifecycle.json").is_file()
    assert not (tmp_path / "root" / "asset-ledger" / "canonical" / "a_cli-lifecycle.json").exists()
    routed3 = run_cli("dev","run","--op","port-route","--input",json.dumps(route_req),"--json").envelope()
    assert routed3["ok"] is True and routed3["result"]["routable"] is False


def test_ledger_mark_stale_and_refresh_via_cli(tmp_path):
    env_grant = {"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path))}
    root = str(tmp_path / "root")
    asset = {"schema":"nf-asset/2","id":"a_cli-fresh","kind":"text","name":"CLI freshness","digest":"c"*64,"size":1,"revision":1,"status":"candidate",
             "interfaces":{"provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[]},
             "provenance":{"source_digest":"d"*64,"captured_at":"2026-01-01T00:00:00Z"}}
    assert run_cli("dev","run","--op","asset-ledger-propose","--input",json.dumps({"root":root,"asset":asset}),"--approve","--json",env=env_grant).envelope()["ok"] is True
    assert run_cli("dev","run","--op","asset-ledger-review","--input",json.dumps({"root":root,"id":"a_cli-fresh","decision":"accept","reviewer":"tester","at":"2026-01-02T00:00:00Z","note":"ok"}),"--approve","--json",env=env_grant).envelope()["ok"] is True
    route_req = json.dumps({"root":root,"requirements":[{"contract":"nf.asset.text@1"}]})
    assert run_cli("dev","run","--op","port-route","--input",route_req,"--json").envelope()["result"]["routable"] is True
    stale_req = json.dumps({"root":root,"id":"a_cli-fresh","reviewer":"curator","at":"2026-01-05T00:00:00Z","reason":"source changed"})
    denied = run_cli("dev","run","--op","asset-ledger-mark-stale","--input",stale_req,"--json",env=env_grant).envelope()
    assert denied["ok"] is False and denied["error"]["code"] == "NF-E-003"
    assert run_cli("dev","run","--op","port-route","--input",route_req,"--json").envelope()["result"]["routable"] is True
    stale = run_cli("dev","run","--op","asset-ledger-mark-stale","--input",stale_req,"--approve","--json",env=env_grant).envelope()
    assert stale["ok"] is True and stale["result"]["status"] == "accepted"
    assert stale["result"]["record"]["freshness"]["state"] == "stale"
    assert run_cli("dev","run","--op","port-route","--input",route_req,"--json").envelope()["result"]["routable"] is False
    refresh_req = json.dumps({"root":root,"id":"a_cli-fresh","reviewer":"curator","at":"2026-01-06T00:00:00Z","note":"source reconciled"})
    refreshed = run_cli("dev","run","--op","asset-ledger-refresh","--input",refresh_req,"--approve","--json",env=env_grant).envelope()
    assert refreshed["ok"] is True and refreshed["result"]["record"]["freshness"]["state"] == "fresh"
    again = run_cli("dev","run","--op","port-route","--input",route_req,"--json").envelope()
    assert again["ok"] is True and again["result"]["routable"] is True
    twice = run_cli("dev","run","--op","asset-ledger-refresh","--input",refresh_req,"--approve","--json",env=env_grant).envelope()
    assert twice["ok"] is False


def test_plan_stale_follows_asset_freshness_and_deprecation(tmp_path):
    env_grant = {"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path))}
    root = str(tmp_path / "root")
    asset = {"schema":"nf-asset/2","id":"a_cli-staleplan","kind":"text","name":"CLI stale plan","digest":"c"*64,"size":1,"revision":1,"status":"candidate",
             "interfaces":{"provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[]},
             "provenance":{"source_digest":"d"*64,"captured_at":"2026-01-01T00:00:00Z"}}
    assert run_cli("dev","run","--op","asset-ledger-propose","--input",json.dumps({"root":root,"asset":asset}),"--approve","--json",env=env_grant).envelope()["ok"] is True
    assert run_cli("dev","run","--op","asset-ledger-review","--input",json.dumps({"root":root,"id":"a_cli-staleplan","decision":"accept","reviewer":"tester","at":"2026-01-02T00:00:00Z","note":"ok"}),"--approve","--json",env=env_grant).envelope()["ok"] is True
    order = json.loads((ROOT / "app/fixtures/schema/valid/nf-production-order/basic.json").read_text(encoding="utf-8"))
    order["inputs"][0]["contract"] = "nf.asset.text@1"
    old = run_cli("dev","run","--op","order-port-plan","--input",json.dumps({"order":order,"root":root}),"--json").envelope()
    assert old["ok"] is True and old["result"]["routable"] is True
    assert old["result"]["plans"][0]["plan"]["steps"][0]["provider_id"] == "asset:a_cli-staleplan"
    same = run_cli("dev","run","--op","port-plan-stale","--input",json.dumps({"previous":old["result"],"order":order,"root":root}),"--json").envelope()
    assert same["ok"] is True and same["result"]["stale"] is False
    stale_req = json.dumps({"root":root,"id":"a_cli-staleplan","reviewer":"curator","at":"2026-01-05T00:00:00Z","reason":"source changed"})
    assert run_cli("dev","run","--op","asset-ledger-mark-stale","--input",stale_req,"--approve","--json",env=env_grant).envelope()["ok"] is True
    stale = run_cli("dev","run","--op","port-plan-stale","--input",json.dumps({"previous":old["result"],"order":order,"root":root}),"--json").envelope()
    assert stale["ok"] is True
    d = stale["result"]
    assert d["stale"] is True and d["previous_routable"] is True and d["current_routable"] is False
    assert "slot:brief" in d["stale_branches"]
    assert any(r["code"] == "routability_changed" for r in d["reasons"])
    refresh_req = json.dumps({"root":root,"id":"a_cli-staleplan","reviewer":"curator","at":"2026-01-06T00:00:00Z","note":"source reconciled"})
    assert run_cli("dev","run","--op","asset-ledger-refresh","--input",refresh_req,"--approve","--json",env=env_grant).envelope()["ok"] is True
    restored = run_cli("dev","run","--op","port-plan-stale","--input",json.dumps({"previous":old["result"],"order":order,"root":root}),"--json").envelope()
    assert restored["ok"] is True and restored["result"]["stale"] is False
    dep_req = json.dumps({"root":root,"id":"a_cli-staleplan","reviewer":"curator","at":"2026-01-07T00:00:00Z","note":"superseded"})
    assert run_cli("dev","run","--op","asset-ledger-deprecate","--input",dep_req,"--approve","--json",env=env_grant).envelope()["ok"] is True
    gone = run_cli("dev","run","--op","port-plan-stale","--input",json.dumps({"previous":old["result"],"order":order,"root":root}),"--json").envelope()
    assert gone["ok"] is True and gone["result"]["stale"] is True and gone["result"]["current_routable"] is False


def test_asset_ledger_verify_via_dev_run(tmp_path):
    root = str(tmp_path / "root")
    clean = run_cli("dev","run","--op","asset-ledger-verify","--input",json.dumps({"root":root}),"--json").envelope()
    assert clean["ok"] is True
    assert clean["result"]["ok"] is True and clean["result"]["counts"]["total"] == 0
    assert len(clean["result"]["records_digest"]) == 64
    bad_dir = tmp_path / "root" / "asset-ledger" / "candidate"
    bad_dir.mkdir(parents=True)
    (bad_dir / "bad.json").write_text("{not json", encoding="utf-8")
    bad = run_cli("dev","run","--op","asset-ledger-verify","--input",json.dumps({"root":root}),"--json").envelope()
    assert bad["ok"] is True
    assert bad["result"]["ok"] is False
    assert any(i["code"] == "invalid_json" for i in bad["result"]["issues"])


def test_port_call_routes_and_executes_read_only_core_op():
    req = {"requirements": [{"contract": "nf.op.canonical.out@1", "available": ["nf.op.canonical.in@1"]}],
           "request": {"value": {"a": 1}}}
    env = run_cli("dev", "run", "--op", "port-call", "--input", json.dumps(req), "--json").envelope()
    assert env["ok"] is True, env
    out = env["result"]
    assert out["schema"] == "nf-port-exec-result/1" and out["ok"] is True
    assert out["provider_id"] == "core_op:canonical" and out["op"] == "canonical"
    assert out["result"]["canonical"] == '{"a":1}'
    assert len(out["route_plan_digest"]) == 64
    write_req = {"requirements": [{"contract": "nf.op.asset-ledger-propose.out@1", "allow_write": True,
                                   "available": ["nf.op.asset-ledger-propose.in@1"]}], "request": {"x": 1}}
    refused = run_cli("dev", "run", "--op", "port-call", "--input", json.dumps(write_req), "--json").envelope()
    assert refused["ok"] is False and refused["error"]["code"] == "NF-PTR-022"
    not_routable = {"requirements": [{"contract": "nf.op.canonical.out@1"}], "request": {"value": 1}}
    missing = run_cli("dev", "run", "--op", "port-call", "--input", json.dumps(not_routable), "--json").envelope()
    assert missing["ok"] is False and missing["error"]["code"] == "NF-PTR-021"


def test_port_invoke_executes_edit_bucket_provider_behind_write_gate(tmp_path):
    env_grant = {"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path))}
    root = str(tmp_path / "root")
    asset = {"schema":"nf-asset/2","id":"a_cli-invoke","kind":"text","name":"CLI invoke","digest":"c"*64,"size":1,"revision":1,"status":"candidate",
             "interfaces":{"provides":[{"port":"legacy","contract":"nf.asset.legacy.text@1"}],"requires":[]},
             "provenance":{"source_digest":"d"*64,"captured_at":"2026-01-01T00:00:00Z"}}
    req = {"requirements": [{"contract": "nf.op.asset-ledger-propose.out@1", "allow_write": True,
                             "available": ["nf.op.asset-ledger-propose.in@1"]}],
           "request": {"root": root, "asset": asset}}
    denied = run_cli("dev","run","--op","port-invoke","--input",json.dumps(req),"--json",env=env_grant).envelope()
    assert denied["ok"] is False and denied["error"]["code"] == "NF-E-003"
    assert not (tmp_path / "root" / "asset-ledger").exists()
    ok = run_cli("dev","run","--op","port-invoke","--input",json.dumps(req),"--approve","--json",env=env_grant).envelope()
    assert ok["ok"] is True, ok
    out = ok["result"]
    assert out["schema"] == "nf-port-exec-result/1" and out["ok"] is True
    assert out["provider_id"] == "core_op:asset-ledger-propose"
    assert out["result"]["status"] == "candidate"
    assert (tmp_path / "root" / "asset-ledger" / "candidate" / "a_cli-invoke.json").is_file()
    run_req = {"requirements": [{"contract": "nf.op.assemble.out@1", "allow_write": True,
                                 "available": ["nf.op.assemble.in@1"]}], "request": {}}
    bad = run_cli("dev","run","--op","port-invoke","--input",json.dumps(run_req),"--approve","--json",env=env_grant).envelope()
    assert bad["ok"] is False and bad["error"]["code"] == "NF-PTR-022"


def test_port_run_executes_run_bucket_provider_behind_run_grant(tmp_path):
    reg = json.loads((ROOT / "app/capability-registry.json").read_text(encoding="utf-8"))
    workbench = next(e for e in reg["entries"] if e["name"] == "workbench-assemble-v2")
    payload = workbench["examples"][0]["input"]
    grant_env = {"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path, buckets=("run",)))}
    req = {"requirements": [{"contract": "nf.op.workbench-assemble-v2.out@1", "allow_write": True,
                             "available": ["nf.op.workbench-assemble-v2.in@1"]}],
           "request": payload}
    denied = run_cli("dev","run","--op","port-run","--input",json.dumps(req),"--json",env=grant_env).envelope()
    assert denied["ok"] is False and denied["error"]["code"] == "NF-E-003"
    ok = run_cli("dev","run","--op","port-run","--input",json.dumps(req),"--approve","--json",env=grant_env).envelope()
    assert ok["ok"] is True, ok
    out = ok["result"]
    assert out["schema"] == "nf-port-exec-result/1" and out["ok"] is True
    assert out["provider_id"] == "core_op:workbench-assemble-v2"
    assert isinstance(out["result"]["markdown"], str)
    wrong = {"requirements": [{"contract": "nf.op.asset-ledger-propose.out@1", "allow_write": True,
                               "available": ["nf.op.asset-ledger-propose.in@1"]}],
             "request": {"root": str(tmp_path / "root"), "asset": {"schema": "nf-asset/2"}}}
    refused = run_cli("dev","run","--op","port-run","--input",json.dumps(wrong),"--approve","--json",env=grant_env).envelope()
    assert refused["ok"] is False and refused["error"]["code"] == "NF-PTR-022"


def test_port_export_and_audit_execute_their_buckets(tmp_path):
    reg = json.loads((ROOT / "app/capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    export_env = {"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path, buckets=("export",), name="grant-export.json"))}
    export_req = {"requirements": [{"contract": "nf.op.portable-export.out@1", "allow_write": True,
                                    "available": ["nf.op.portable-export.in@1"]}],
                  "request": by["portable-export"]["examples"][0]["input"]}
    denied = run_cli("dev","run","--op","port-export","--input",json.dumps(export_req),"--json",env=export_env).envelope()
    assert denied["ok"] is False and denied["error"]["code"] == "NF-E-003"
    out = run_cli("dev","run","--op","port-export","--input",json.dumps(export_req),"--approve","--json",env=export_env).envelope()
    assert out["ok"] is True, out
    assert out["result"]["ok"] is True and out["result"]["provider_id"] == "core_op:portable-export"
    audit_env = {"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path, buckets=("audit",), name="grant-audit.json"))}
    audit_req = {"requirements": [{"contract": "nf.op.claim-add.out@1", "allow_write": True,
                                   "available": ["nf.op.claim-add.in@1"]}],
                 "request": by["claim-add"]["examples"][0]["input"]}
    audited = run_cli("dev","run","--op","port-audit","--input",json.dumps(audit_req),"--approve","--json",env=audit_env).envelope()
    assert audited["ok"] is True, audited
    assert audited["result"]["ok"] is True and audited["result"]["provider_id"] == "core_op:claim-add"
    cross = run_cli("dev","run","--op","port-export","--input",json.dumps(audit_req),"--approve","--json",env=export_env).envelope()
    assert cross["ok"] is False and cross["error"]["code"] == "NF-PTR-022"


def test_port_bucket_wrappers_execute_their_own_buckets(tmp_path):
    reg = json.loads((ROOT / "app/capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    cases = [("port-pack", "pack", "preset-apply"), ("port-import", "import", "portable-import"),
             ("port-evidence", "evidence", "evidence-keygen"), ("port-ccos", "ccos", "ccos-import-result"),
             ("port-trust", "trust", "trust-root-add")]
    for wrapper, bucket, inner in cases:
        grant_env = {"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path, buckets=(bucket,), name=f"grant-{bucket}.json"))}
        req = {"requirements": [{"contract": f"nf.op.{inner}.out@1", "allow_write": True,
                                 "available": [f"nf.op.{inner}.in@1"]}],
               "request": by[inner]["examples"][0]["input"]}
        env = run_cli("dev","run","--op",wrapper,"--input",json.dumps(req),"--approve","--json",env=grant_env).envelope()
        assert env["ok"] is True, (wrapper, env)
        out = env["result"]
        assert out["ok"] is True and out["provider_id"] == f"core_op:{inner}", (wrapper, out)
    pack_env = {"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path, buckets=("pack",), name="grant-pack.json"))}
    cross = {"requirements": [{"contract": "nf.op.trust-root-add.out@1", "allow_write": True,
                               "available": ["nf.op.trust-root-add.in@1"]}],
             "request": by["trust-root-add"]["examples"][0]["input"]}
    refused = run_cli("dev","run","--op","port-pack","--input",json.dumps(cross),"--approve","--json",env=pack_env).envelope()
    assert refused["ok"] is False and refused["error"]["code"] == "NF-PTR-022"


def test_port_plan_call_executes_read_only_closure_plan():
    plan_env = run_cli("dev","run","--op","port-plan","--input",json.dumps({"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}),"--json").envelope()
    assert plan_env["ok"] is True
    plan = plan_env["result"]
    assert plan["reachable"] is True and plan["steps"][0]["step"] == "S1"
    env = run_cli("dev","run","--op","port-plan-call","--input",json.dumps({"plan": plan, "requests": {"S1": {"value": {"a": 1}}}}),"--json").envelope()
    assert env["ok"] is True, env
    out = env["result"]
    assert out["schema"] == "nf-port-plan-exec/1" and out["ok"] is True
    assert out["executed"] == 1 and out["remaining"] == []
    assert out["results"][0]["op"] == "canonical"
    assert out["results"][0]["result"]["canonical"] == '{"a":1}'
    unreachable = dict(plan); unreachable["reachable"] = False
    bad = run_cli("dev","run","--op","port-plan-call","--input",json.dumps({"plan": unreachable, "requests": {"S1": {"value": 1}}}),"--json").envelope()
    assert bad["ok"] is False and bad["error"]["code"] == "NF-PTR-021"
    missing = run_cli("dev","run","--op","port-plan-call","--input",json.dumps({"plan": plan, "requests": {}}),"--json").envelope()
    assert missing["ok"] is False and missing["error"]["code"] == "NF-PTR-020"


def test_port_invoke_executes_same_bucket_multi_step_plan(tmp_path):
    cat = json.loads((ROOT / "app/port-capability-catalog.json").read_text(encoding="utf-8"))
    provider = next(p for p in cat["providers"] if p["id"] == "core_op:quantity-render")
    def step(sid):
        return {"step": sid, "provider_id": provider["id"], "kind": provider["kind"],
                "version": provider["version"], "digest": provider["digest"], "requires": [], "provides": []}
    plan = {"schema": "nf-port-closure-plan/1", "goal": "x", "seeds": [], "allow_write": True,
            "allow_degraded": False, "reachable": True, "blocked": False,
            "steps": [step("S1"), step("S2")], "missing": [], "invalid_providers": [],
            "catalog_digest": "c" * 64, "providers_digest": "d" * 64, "plan_digest": "e" * 64}
    def payload(value):
        return {"value": value, "unit": "kg", "precision": {"decimals": 2, "rounding": "half_even"},
                "locale": "en-US", "title": value}
    req = {"plan": plan, "requests": {"S1": payload("1.5"), "S2": payload("2.5")}}
    env_grant = {"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path, buckets=("edit",), name="grant-plan.json"))}
    env = run_cli("dev", "run", "--op", "port-invoke", "--input", json.dumps(req), "--approve", "--json", env=env_grant).envelope()
    assert env["ok"] is True, env
    out = env["result"]
    assert out["schema"] == "nf-port-plan-exec/1" and out["ok"] is True
    assert out["executed"] == 2 and out["remaining"] == []
    assert out["results"][1]["op"] == "quantity-render"
    run_plan = dict(plan)
    bad = run_cli("dev", "run", "--op", "port-run", "--input", json.dumps(req), "--approve", "--json",
                  env={"NF_CAPABILITY_GRANT": str(_write_grant(tmp_path, buckets=("run",), name="grant-run2.json"))}).envelope()
    assert bad["ok"] is False and bad["error"]["code"] == "NF-PTR-022"


def _catalog_provider(op):
    cat = json.loads((ROOT / "app/port-capability-catalog.json").read_text(encoding="utf-8"))
    return json.loads(json.dumps(next(p for p in cat["providers"] if p["id"] == "core_op:" + op)))


def _write_plan_files(tmp_path, plan, requests, providers):
    pp = tmp_path / "plan.json"; pp.write_text(json.dumps(plan), encoding="utf-8")
    rp = tmp_path / "requests.json"; rp.write_text(json.dumps(requests), encoding="utf-8")
    vp = tmp_path / "providers.json"; vp.write_text(json.dumps(providers), encoding="utf-8")
    return pp, rp, vp


def _plan_exec(pp, rp, vp, *extra, env=None):
    return run_cli("dev", "plan-exec", "--plan", str(pp), "--requests", str(rp),
                   "--providers", str(vp), *extra, "--json", env=env)


def test_dev_plan_exec_mixed_bucket_requires_per_bucket_consent(tmp_path):
    canonical = _catalog_provider("canonical")
    propose = _catalog_provider("asset-ledger-propose")
    propose["requires"] = [{"port": "in", "contract": "nf.op.canonical.out@1", "required": True, "cardinality": "one"}]
    propose["provides"] = list(propose["provides"]) + [
        {"port": "goal", "contract": "nf.asset.text@1", "required": False, "cardinality": "one"}]
    providers = [canonical, propose]
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.asset.text@1", "seeds": ["nf.op.canonical.in@1"], "allow_write": True, "providers": providers}), "--json").envelope()
    assert pe["ok"] is True and pe["result"]["reachable"] is True, pe
    plan = pe["result"]
    assert [s["provider_id"] for s in plan["steps"]] == ["core_op:canonical", "core_op:asset-ledger-propose"]
    root = tmp_path / "root"
    asset = {"schema":"nf-asset/2","id":"a_exec-1","kind":"text","name":"Plan exec","digest":"c"*64,"size":1,"revision":1,"status":"candidate",
             "interfaces":{"provides":[{"port":"legacy","contract":"nf.asset.legacy.text@1"}],"requires":[]},
             "provenance":{"source_digest":"d"*64,"captured_at":"2026-01-01T00:00:00Z"}}
    by_provider = {"core_op:canonical": {"value": {"a": 1}},
                   "core_op:asset-ledger-propose": {"root": str(root), "asset": asset}}
    requests = {s["step"]: by_provider[s["provider_id"]] for s in plan["steps"]}
    pp, rp, vp = _write_plan_files(tmp_path, plan, requests, providers)
    grant = _write_grant(tmp_path, buckets=("edit",), name="grant_edit.json")
    env_grant = {"NF_CAPABILITY_GRANT": str(grant)}
    r0 = _plan_exec(pp, rp, vp)
    assert r0.returncode != 0
    e0 = r0.json(); assert e0["ok"] is False and e0["error"]["code"] == "NF-E-003", e0
    assert "edit" in e0["error"]["message"]
    r1 = _plan_exec(pp, rp, vp, "--allow-bucket", "edit", "--approve", env=env_grant)
    ok = r1.envelope(); assert ok["ok"] is True, ok
    out = ok["result"]
    assert out["schema"] == "nf-port-plan-exec/1" and out["ok"] is True and out["executed"] == 2
    assert out["plan_digest"] == plan["plan_digest"] and out["stopped_at"] is None
    assert out["results"][0]["op"] == "canonical" and out["results"][0]["result"]["canonical"] == "{\"a\":1}"
    assert out["results"][1]["op"] == "asset-ledger-propose" and out["results"][1]["result"]["status"] == "candidate"
    assert (root / "asset-ledger/candidate/a_exec-1.json").is_file()


def test_dev_plan_exec_refuses_missing_bucket_stale_and_plugin_steps(tmp_path):
    canonical = _catalog_provider("canonical")
    propose = _catalog_provider("asset-ledger-propose")
    propose["requires"] = [{"port": "in", "contract": "nf.op.canonical.out@1", "required": True, "cardinality": "one"}]
    propose["provides"] = list(propose["provides"]) + [
        {"port": "goal", "contract": "nf.asset.text@1", "required": False, "cardinality": "one"}]
    providers = [canonical, propose]
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.asset.text@1", "seeds": ["nf.op.canonical.in@1"], "allow_write": True, "providers": providers}), "--json").envelope()
    plan = pe["result"]
    root = tmp_path / "root"
    asset = {"schema":"nf-asset/2","id":"a_exec-2","kind":"text","name":"Plan exec skip","digest":"c"*64,"size":1,"revision":1,"status":"candidate",
             "interfaces":{"provides":[{"port":"legacy","contract":"nf.asset.legacy.text@1"}],"requires":[]},
             "provenance":{"source_digest":"d"*64,"captured_at":"2026-01-01T00:00:00Z"}}
    by_provider = {"core_op:canonical": {"value": {"a": 1}},
                   "core_op:asset-ledger-propose": {"root": str(root), "asset": asset}}
    requests = {s["step"]: by_provider[s["provider_id"]] for s in plan["steps"]}
    pp, rp, vp = _write_plan_files(tmp_path, plan, requests, providers)
    grant = _write_grant(tmp_path, buckets=("edit",), name="grant_edit.json")
    env_grant = {"NF_CAPABILITY_GRANT": str(grant)}
    # edit allowed but export not needed; wrong bucket is rejected before any op runs
    bad = _plan_exec(pp, rp, vp, "--allow-bucket", "export", "--approve", env=env_grant)
    assert bad.returncode != 0
    assert bad.json()["error"]["code"] == "NF-E-003"
    assert not (root / "asset-ledger").exists()
    # missing grant refuses before execution
    nog = _plan_exec(pp, rp, vp, "--allow-bucket", "edit", "--approve")
    assert nog.returncode != 0
    assert nog.json()["ok"] is False and not (root / "asset-ledger").exists()
    # stale plan (canonical provider version changed) refuses with NF-PTR-022
    stale_providers = [dict(canonical, version="2"), propose]
    stale_dir = tmp_path / "stale"
    stale_dir.mkdir()
    spp, srp, svp = _write_plan_files(stale_dir, plan, requests, stale_providers)
    stale = _plan_exec(spp, srp, svp, "--allow-bucket", "edit", "--approve", env=env_grant)
    assert stale.returncode != 0
    se = stale.json(); assert se["error"]["code"] == "NF-PTR-022" and "stale" in se["error"]["message"], se
    assert not (root / "asset-ledger").exists()
    # skill step is refused after the plan is confirmed fresh (no skill runtime)
    contracts = [
        {"schema":"nf-port-contract/1","id":"nf.skill.demo.request@1","title":"demo request","description":"x","value_schema":{"type":"object"},"implements":[]},
        {"schema":"nf-port-contract/1","id":"nf.skill.demo.result@1","title":"demo result","description":"x","value_schema":{"type":"object"},"implements":[]},
    ]
    skill_provider = {"schema":"nf-port-provider/1","id":"skill:demo@0.1.0","kind":"skill","version":"0.1.0","digest":"b"*64,"description":"Demo",
                      "requires":[{"port":"request","contract":"nf.skill.demo.request@1","required":True,"cardinality":"one"}],
                      "provides":[{"port":"result","contract":"nf.skill.demo.result@1","required":True,"cardinality":"one"}],
                      "availability":"available","side_effect":"read","consent_required":False,
                      "adapter":{"kind":"skill_package","plan_digest":"a"*64,"spec_digest":"a"*64,"markdown_digest":"a"*64}}
    pplan = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.skill.demo.result@1", "seeds": ["nf.skill.demo.request@1"], "allow_write": False,
         "providers": [skill_provider], "contracts": contracts}), "--json").envelope()
    assert pplan["ok"] is True and pplan["result"]["reachable"] is True, pplan
    step_ids = [s["step"] for s in pplan["result"]["steps"]]
    pq = {sid: {} for sid in step_ids}
    cp = stale_dir / "contracts.json"
    cp.write_text(json.dumps(contracts), encoding="utf-8")
    qq, rq, vq = _write_plan_files(stale_dir, pplan["result"], pq, [skill_provider])
    refused = run_cli("dev", "plan-exec", "--plan", str(qq), "--requests", str(rq), "--providers", str(vq),
                      "--contracts", str(cp), "--json")
    assert refused.returncode != 0
    fe = refused.json(); assert fe["error"]["code"] == "NF-PTR-022" and "needs --skill-command" in fe["error"]["message"], fe


def test_dev_plan_exec_mixed_bucket_plan_runs_only_with_every_bucket_authorized(tmp_path):
    canonical = _catalog_provider("canonical")
    propose = _catalog_provider("asset-ledger-propose")
    propose["requires"] = [{"port": "in", "contract": "nf.op.canonical.out@1", "required": True, "cardinality": "one"}]
    propose["provides"] = list(propose["provides"]) + [
        {"port": "goal", "contract": "nf.asset.text@1", "required": False, "cardinality": "one"}]
    export = _catalog_provider("export")
    export["requires"] = [
        {"port": "in", "contract": "nf.op.canonical.out@1", "required": True, "cardinality": "one"},
        {"port": "doc", "contract": "nf.asset.text@1", "required": True, "cardinality": "one"}]
    export["provides"] = list(export["provides"]) + [
        {"port": "goal", "contract": "nf.asset.legacy.text@1", "required": False, "cardinality": "one"}]
    providers = [canonical, propose, export]
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.asset.legacy.text@1", "seeds": ["nf.op.canonical.in@1"], "allow_write": True, "providers": providers}), "--json").envelope()
    assert pe["ok"] is True and pe["result"]["reachable"] is True, pe
    plan = pe["result"]
    assert [s["provider_id"] for s in plan["steps"]] == ["core_op:canonical", "core_op:asset-ledger-propose", "core_op:export"], plan["steps"]
    root = tmp_path / "root"
    out = tmp_path / "out"
    asset = {"schema":"nf-asset/2","id":"a_exec-3","kind":"text","name":"Plan exec mixed","digest":"c"*64,"size":1,"revision":1,"status":"candidate",
             "interfaces":{"provides":[{"port":"legacy","contract":"nf.asset.legacy.text@1"}],"requires":[]},
             "provenance":{"source_digest":"d"*64,"captured_at":"2026-01-01T00:00:00Z"}}
    by_provider = {
        "core_op:canonical": {"value": {"a": 1}},
        "core_op:asset-ledger-propose": {"root": str(root), "asset": asset},
        "core_op:export": {"format": "md", "out_dir": str(out), "markdown": "# Plan exec\n\ntext\n"},
    }
    requests = {s["step"]: by_provider[s["provider_id"]] for s in plan["steps"]}
    pp, rp, vp = _write_plan_files(tmp_path, plan, requests, providers)
    grant_both = _write_grant(tmp_path, buckets=("edit", "export"), name="grant_both.json")
    env_both = {"NF_CAPABILITY_GRANT": str(grant_both)}
    r0 = _plan_exec(pp, rp, vp, "--approve", env=env_both)
    assert r0.returncode != 0
    e0 = r0.json()
    assert e0["error"]["code"] == "NF-E-003", e0
    assert "edit" in e0["error"]["message"] and "export" in e0["error"]["message"]
    r1 = _plan_exec(pp, rp, vp, "--approve", "--allow-bucket", "edit", env=env_both)
    assert r1.returncode != 0
    e1 = r1.json()
    assert e1["error"]["code"] == "NF-E-003" and "export" in e1["error"]["message"], e1
    assert not (root / "asset-ledger").exists() and not out.exists()
    r2 = _plan_exec(pp, rp, vp, "--approve", "--allow-bucket", "edit", "--allow-bucket", "export", env=env_both)
    env2 = r2.envelope(); assert env2["ok"] is True, env2
    res = env2["result"]
    assert res["schema"] == "nf-port-plan-exec/1" and res["executed"] == 3, res
    assert res["results"][0]["ok"] is True and res["results"][1]["ok"] is True, res["results"]
    assert res["results"][2]["op"] == "export"
    assert (root / "asset-ledger/candidate/a_exec-3.json").is_file()


def test_dev_plan_exec_runs_plugin_step_in_sandbox_with_consent(tmp_path):
    import shutil
    from nf_app import plugin_lifecycle as pl
    from nf_app import plugin_port_provider as ppp
    pid, ver = "com.nf.plan-exec-demo", "1.0.0"
    bundles = tmp_path / "bundles"
    bdir = bundles / pid / ver
    bdir.mkdir(parents=True)
    manifest = {"schema":"nf-plugin-bundle/1","id":pid,"name":"Plan Exec Demo","version":ver,
                "permissions":["workspace.read"],"capabilities":["count"],"entry":"plugin.py",
                "ports":{"provides":[{"port":"out","contract":"nf.asset.legacy.text@1"}],"requires":[]}}
    (bdir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    root = tmp_path / "root"
    pl.install(root, pid, version=ver, bundles=bundles)
    listing = ppp.installed_providers(root, bundles=bundles, granted_permissions=["workspace.read"])
    provider = next(p for p in listing["providers"] if p["id"] == "plugin:%s@%s" % (pid, ver))
    assert provider["availability"] == "available", provider
    plan_env = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.asset.legacy.text@1", "seeds": [], "allow_write": True, "providers": [provider]}), "--json").envelope()
    assert plan_env["ok"] is True and plan_env["result"]["reachable"] is True, plan_env
    plan = plan_env["result"]
    step = plan["steps"][0]
    assert step["kind"] == "plugin" and step["provider_id"] == "plugin:%s@%s" % (pid, ver), step
    pp, rp, vp = _write_plan_files(tmp_path, plan, {step["step"]: {"text": "one two three"}}, [provider])
    plugin_dir = tmp_path / "word_count"
    shutil.copytree(ROOT / "app/fixtures/plugin_sandbox/word_count", plugin_dir)
    sm = json.loads((plugin_dir / "manifest.json").read_text(encoding="utf-8"))
    sm["id"] = pid
    sm["version"] = ver
    (plugin_dir / "manifest.json").write_text(json.dumps(sm), encoding="utf-8")
    audit = root / "plugin-sandbox" / "audit.jsonl"
    base = ["--root", str(root), "--bundles", str(bundles), "--granted-permissions", "workspace.read"]
    r1 = _plan_exec(pp, rp, vp, *base, "--approve")
    assert r1.returncode != 0
    e1 = r1.json()
    assert e1["error"]["code"] == "NF-PTR-022" and "plugin-dir" in e1["error"]["message"], e1
    assert not audit.exists()
    r2 = _plan_exec(pp, rp, vp, *base, "--plugin-dir", step["step"] + "=" + str(plugin_dir))
    assert r2.returncode != 0
    assert r2.json()["error"]["code"] == "NF-E-003"
    assert not audit.exists()
    wrong = tmp_path / "wrong"
    shutil.copytree(plugin_dir, wrong)
    wm = json.loads((wrong / "manifest.json").read_text(encoding="utf-8"))
    wm["id"] = "other.plugin"
    (wrong / "manifest.json").write_text(json.dumps(wm), encoding="utf-8")
    r3 = _plan_exec(pp, rp, vp, *base, "--approve", "--plugin-dir", step["step"] + "=" + str(wrong))
    assert r3.returncode != 0
    e3 = r3.json()
    assert e3["error"]["code"] == "NF-PTR-022" and "does not match installed bundle" in e3["error"]["message"], e3
    assert not audit.exists()
    r4 = _plan_exec(pp, rp, vp, *base, "--approve", "--plugin-dir", step["step"] + "=" + str(plugin_dir))
    env = r4.envelope(); assert env["ok"] is True, env
    out = env["result"]
    assert out["schema"] == "nf-port-plan-exec/1" and out["ok"] is True and out["executed"] == 1
    row = out["results"][0]
    assert row["op"] == "plugin:" + pid and row["ok"] is True
    assert row["result"]["schema"] == "nf-plugin-sandbox-run/1" and row["result"]["status"] == "ok"
    assert row["result"]["result"]["words"] == 3
    assert row["error"] is None
    assert audit.is_file()
    stale_plan = json.loads(json.dumps(plan))
    stale_plan["steps"][0]["digest"] = "0" * 64
    sp_dir = tmp_path / "staleplugin"
    sp_dir.mkdir()
    spp, srp, svp = _write_plan_files(sp_dir, stale_plan, {step["step"]: {"text": "one two three"}}, [provider])
    before = len(audit.read_text(encoding="utf-8").splitlines())
    r5 = _plan_exec(spp, srp, svp, *base, "--approve", "--plugin-dir", step["step"] + "=" + str(plugin_dir))
    assert r5.returncode != 0
    e5 = r5.json()
    assert e5["error"]["code"] == "NF-PTR-022" and "binding differs" in e5["error"]["message"], e5
    assert len(audit.read_text(encoding="utf-8").splitlines()) == before


def test_dev_plan_sweep_reports_stale_and_fresh_closure_plans(tmp_path):
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    assert pe["ok"] is True and pe["result"]["reachable"] is True, pe
    plan = pe["result"]
    (plans_dir / "a.json").write_text(json.dumps(plan), encoding="utf-8")
    (plans_dir / "order.json").write_text(json.dumps({"schema": "nf-production-order/1"}), encoding="utf-8")
    (plans_dir / "bad.json").write_text("{not json", encoding="utf-8")
    before = sorted(p.name for p in plans_dir.iterdir())
    r = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--json").envelope()
    assert r["ok"] is True, r
    rep = r["result"]
    assert rep["schema"] == "nf-port-plan-sweep/1" and rep["scanned"] == 3 and rep["evaluated"] == 1
    assert rep["stale"] == [] and rep["fresh"] == ["a.json"]
    assert rep["plans"][0]["refreshed_plan"] is None and rep["plans"][0]["stale"] is False
    assert {i["file"] for i in rep["ignored"]} == {"order.json"}
    assert {e["file"] for e in rep["errors"]} == {"bad.json"}
    assert sorted(p.name for p in plans_dir.iterdir()) == before
    changed = _catalog_provider("canonical")
    changed["version"] = "2"
    pv = tmp_path / "providers.json"
    pv.write_text(json.dumps([changed]), encoding="utf-8")
    r2 = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--providers", str(pv), "--json").envelope()
    rep2 = r2["result"]
    assert rep2["stale"] == ["a.json"] and rep2["fresh"] == []
    refreshed = rep2["plans"][0]["refreshed_plan"]
    assert refreshed is not None and refreshed["plan_digest"] == rep2["plans"][0]["current_plan_digest"]
    assert refreshed["steps"][0]["version"] == "2"
    assert rep2["plans"][0]["plan_digest"] == plan["plan_digest"]
    assert sorted(p.name for p in plans_dir.iterdir()) == before


def test_dev_plan_sweep_recomputes_template_and_order_plans_with_inputs(tmp_path):
    def prov(digest):
        return {"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":digest*64,
                "provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],
                "availability":"available","side_effect":"read","consent_required":False}
    t = json.loads((ROOT / "app/fixtures/production-template/valid/nf-production-template.json").read_text(encoding="utf-8"))
    t["slots"][0]["contract"] = "nf.asset.text@1"
    tp = run_cli("dev","run","--op","template-port-plan","--input",json.dumps({"template":t,"providers":[prov("a")]}),"--json").envelope()
    assert tp["ok"] is True and tp["result"]["routable"] is True, tp
    order = json.loads((ROOT / "app/fixtures/schema/valid/nf-production-order/basic.json").read_text(encoding="utf-8"))
    order["inputs"][0]["contract"] = "nf.asset.text@1"
    op = run_cli("dev","run","--op","order-port-plan","--input",json.dumps({"order":order,"providers":[prov("a")]}),"--json").envelope()
    assert op["ok"] is True and op["result"]["routable"] is True, op
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    (plans_dir / "t.json").write_text(json.dumps(tp["result"]), encoding="utf-8")
    (plans_dir / "o.json").write_text(json.dumps(op["result"]), encoding="utf-8")
    r0 = run_cli("dev","plan-sweep","--dir",str(plans_dir),"--json").envelope()
    rep0 = r0["result"]
    assert rep0["evaluated"] == 0 and {i["file"] for i in rep0["ignored"]} == {"t.json", "o.json"}, rep0
    assert all("needs inputs" in i["reason"] for i in rep0["ignored"])
    inputs = {"t.json": {"template": t}, "o.json": {"order": order}}
    ip = tmp_path / "inputs.json"
    ip.write_text(json.dumps(inputs), encoding="utf-8")
    pv = tmp_path / "providers_b.json"
    pv.write_text(json.dumps([prov("b")]), encoding="utf-8")
    r1 = run_cli("dev","plan-sweep","--dir",str(plans_dir),"--providers",str(pv),"--inputs",str(ip),"--json").envelope()
    assert r1["ok"] is True, r1
    rep1 = r1["result"]
    assert rep1["evaluated"] == 2 and set(rep1["stale"]) == {"t.json", "o.json"}, rep1
    byfile = {p["file"]: p for p in rep1["plans"]}
    assert byfile["t.json"]["plan_schema"] == "nf-template-route-plan/1"
    assert byfile["t.json"]["refreshed_plan"]["plan_digest"] == byfile["t.json"]["current_plan_digest"]
    assert byfile["o.json"]["plan_schema"] == "nf-order-route-plan/1"
    assert byfile["o.json"]["refreshed_plan"]["plan_digest"] == byfile["o.json"]["current_plan_digest"]
    pv_a = tmp_path / "providers_a.json"
    pv_a.write_text(json.dumps([prov("a")]), encoding="utf-8")
    r2 = run_cli("dev","plan-sweep","--dir",str(plans_dir),"--providers",str(pv_a),"--inputs",str(ip),"--json").envelope()
    assert r2["ok"] is True, r2
    rep2 = r2["result"]
    assert rep2["stale"] == [] and set(rep2["fresh"]) == {"t.json", "o.json"}, rep2
    bad = tmp_path / "bad_inputs.json"
    bad.write_text(json.dumps({"t.json": {"order": order}}), encoding="utf-8")
    r3 = run_cli("dev","plan-sweep","--dir",str(plans_dir),"--providers",str(pv_a),"--inputs",str(bad),"--json").envelope()
    assert r3["ok"] is True, r3
    rep3 = r3["result"]
    assert any(e["file"] == "t.json" and "missing key" in e["message"] for e in rep3["errors"]), rep3


def test_dev_plan_exec_reenters_plugin_result_as_candidate(tmp_path):
    import shutil
    from nf_app import plugin_lifecycle as pl
    from nf_app import plugin_port_provider as ppp
    pid, ver = "com.nf.plan-exec-reenter", "1.0.0"
    bundles = tmp_path / "bundles"
    bdir = bundles / pid / ver
    bdir.mkdir(parents=True)
    manifest = {"schema":"nf-plugin-bundle/1","id":pid,"name":"Plan Exec Reenter","version":ver,
                "permissions":["workspace.read"],"capabilities":["count"],"entry":"plugin.py",
                "ports":{"provides":[{"port":"out","contract":"nf.asset.legacy.text@1"}],"requires":[]}}
    (bdir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    root = tmp_path / "root"
    pl.install(root, pid, version=ver, bundles=bundles)
    listing = ppp.installed_providers(root, bundles=bundles, granted_permissions=["workspace.read"])
    provider = next(p for p in listing["providers"] if p["id"] == "plugin:%s@%s" % (pid, ver))
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.asset.legacy.text@1", "seeds": [], "allow_write": True, "providers": [provider]}), "--json").envelope()
    assert pe["ok"] is True and pe["result"]["reachable"] is True, pe
    plan = pe["result"]
    step = plan["steps"][0]
    sid = step["step"]
    pp, rp, vp = _write_plan_files(tmp_path, plan, {sid: {"text": "alpha beta"}}, [provider])
    plugin_dir = tmp_path / "word_count"
    shutil.copytree(ROOT / "app/fixtures/plugin_sandbox/word_count", plugin_dir)
    sm = json.loads((plugin_dir / "manifest.json").read_text(encoding="utf-8"))
    sm["id"] = pid
    sm["version"] = ver
    (plugin_dir / "manifest.json").write_text(json.dumps(sm), encoding="utf-8")
    grant = _write_grant(tmp_path, buckets=("edit",), name="grant_edit.json")
    env_grant = {"NF_CAPABILITY_GRANT": str(grant)}
    base = ["--root", str(root), "--bundles", str(bundles), "--granted-permissions", "workspace.read",
            "--plugin-dir", sid + "=" + str(plugin_dir)]
    audit = root / "plugin-sandbox" / "audit.jsonl"
    r0 = _plan_exec(pp, rp, vp, *base, "--approve", "--reenter-asset", sid, env=env_grant)
    assert r0.returncode != 0
    e0 = r0.json()
    assert e0["error"]["code"] == "NF-E-003" and "edit" in e0["error"]["message"], e0
    assert not audit.exists()
    r1 = _plan_exec(pp, rp, vp, *base, "--approve", "--allow-bucket", "edit", "--reenter-asset", "S999", env=env_grant)
    assert r1.returncode != 0 and r1.json()["error"]["code"] == "NF-E-003"
    assert not audit.exists()
    r2 = _plan_exec(pp, rp, vp, *base, "--approve", "--allow-bucket", "edit", "--reenter-asset", sid, env=env_grant)
    env = r2.envelope(); assert env["ok"] is True, env
    out = env["result"]
    assert out["schema"] == "nf-port-plan-exec/1" and out["ok"] is True and out["executed"] == 1
    assert len(out["reentries"]) == 1, out["reentries"]
    re_ = out["reentries"][0]
    assert re_["step"] == sid and re_["ok"] is True and re_["asset_id"].startswith("a_plug-")
    assert out["results"][0]["ok"] is True
    cand = root / "asset-ledger" / "candidate" / (re_["asset_id"] + ".json")
    assert cand.is_file()
    asset = json.loads(cand.read_text(encoding="utf-8"))
    assert asset["schema"] == "nf-asset/2" and asset["status"] == "candidate"
    assert "plugin-reentry" in asset["tags"]
    assert asset["interfaces"]["provides"][0]["contract"] == "nf.asset.legacy.text@1"
    assert asset["provenance"]["derived_from"]["sandbox_record_digest"] == out["results"][0]["result"]["record_digest"]


def test_dev_plan_sweep_repeat_polls_multiple_cycles(tmp_path):
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    assert pe["ok"] is True and pe["result"]["reachable"] is True, pe
    (plans_dir / "a.json").write_text(json.dumps(pe["result"]), encoding="utf-8")
    r = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--repeat", "2", "--interval", "0.01", "--json").envelope()
    assert r["ok"] is True, r
    rep = r["result"]
    assert rep["schema"] == "nf-port-plan-sweep-batch/1"
    assert rep["repeat"] == 2 and rep["cycles_completed"] == 2 and len(rep["reports"]) == 2
    assert all(x["schema"] == "nf-port-plan-sweep/1" and x["fresh"] == ["a.json"] for x in rep["reports"])
    assert rep["stale_seen"] == [] and rep["fresh_seen"] == ["a.json"]
    bad = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--repeat", "-1", "--json")
    assert bad.returncode != 0
    assert bad.json()["error"]["code"] == "NF-E-003"


def test_plan_sweep_repeat_zero_watches_until_interrupt(tmp_path):
    from nf_app import port_plan_sweep
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    (plans_dir / "a.json").write_text(json.dumps(pe["result"]), encoding="utf-8")
    calls = []

    def stop_after_first_wait(_seconds):
        calls.append(1)
        raise KeyboardInterrupt

    rep = port_plan_sweep.sweep_repeat(str(plans_dir), repeat=0, interval=0.01, sleep=stop_after_first_wait)
    assert rep["schema"] == "nf-port-plan-sweep-batch/1"
    assert rep["repeat"] == 0 and rep["cycles_completed"] == 1 and len(calls) == 1
    assert rep["interrupted"] is True and rep["fresh_seen"] == ["a.json"] and rep["stale_seen"] == []
    assert rep["reports"][0]["schema"] == "nf-port-plan-sweep/1"


def test_dev_plan_refresh_writes_stale_plan_once_with_approval(tmp_path):
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    assert pe["ok"] is True and pe["result"]["reachable"] is True, pe
    (plans_dir / "a.json").write_text(json.dumps(pe["result"]), encoding="utf-8")
    changed = _catalog_provider("canonical")
    changed["version"] = "2"
    pv = tmp_path / "providers.json"
    pv.write_text(json.dumps([changed]), encoding="utf-8")
    out = tmp_path / "refreshed"
    r0 = run_cli("dev", "plan-refresh", "--dir", str(plans_dir), "--out", str(out), "--providers", str(pv), "--json")
    assert r0.returncode != 0
    assert r0.json()["error"]["code"] == "NF-E-003" and not out.exists()
    r1 = run_cli("dev", "plan-refresh", "--dir", str(plans_dir), "--out", str(out), "--providers", str(pv), "--approve", "--json").envelope()
    assert r1["ok"] is True, r1
    rep = r1["result"]
    assert rep["schema"] == "nf-port-plan-refresh/1" and rep["stale"] == ["a.json"]
    assert len(rep["written"]) == 1 and rep["errors"] == []
    target = out / "a.refreshed.json"
    assert target.is_file()
    refreshed = json.loads(target.read_text(encoding="utf-8"))
    assert refreshed["schema"] == "nf-port-closure-plan/1" and refreshed["steps"][0]["version"] == "2"
    assert refreshed["plan_digest"] == rep["written"][0]["plan_digest"]
    before = target.read_text(encoding="utf-8")
    r2 = run_cli("dev", "plan-refresh", "--dir", str(plans_dir), "--out", str(out), "--providers", str(pv), "--approve", "--json")
    assert r2.returncode != 0 and r2.json()["error"]["code"] == "NF-E-003"
    assert target.read_text(encoding="utf-8") == before
    out2 = tmp_path / "fresh-out"
    r3 = run_cli("dev", "plan-refresh", "--dir", str(plans_dir), "--out", str(out2), "--approve", "--json").envelope()
    assert r3["ok"] is True and r3["result"]["written"] == [] and r3["result"]["stale"] == []
    assert not out2.exists()


def test_dev_plan_refresh_writes_template_refreshed_plan_with_inputs(tmp_path):
    def prov(digest):
        return {"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":digest*64,
                "provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],
                "availability":"available","side_effect":"read","consent_required":False}
    t = json.loads((ROOT / "app/fixtures/production-template/valid/nf-production-template.json").read_text(encoding="utf-8"))
    t["slots"][0]["contract"] = "nf.asset.text@1"
    tp = run_cli("dev","run","--op","template-port-plan","--input",json.dumps({"template":t,"providers":[prov("a")]}),"--json").envelope()
    assert tp["ok"] is True and tp["result"]["routable"] is True, tp
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    (plans_dir / "t.json").write_text(json.dumps(tp["result"]), encoding="utf-8")
    ip = tmp_path / "inputs.json"
    ip.write_text(json.dumps({"t.json": {"template": t}}), encoding="utf-8")
    pv = tmp_path / "providers.json"
    pv.write_text(json.dumps([prov("b")]), encoding="utf-8")
    out = tmp_path / "out"
    r = run_cli("dev","plan-refresh","--dir",str(plans_dir),"--out",str(out),"--providers",str(pv),
                "--inputs",str(ip),"--approve","--json").envelope()
    assert r["ok"] is True, r
    rep = r["result"]
    assert rep["stale"] == ["t.json"] and len(rep["written"]) == 1 and rep["errors"] == []
    target = out / "t.refreshed.json"
    assert target.is_file()
    refreshed = json.loads(target.read_text(encoding="utf-8"))
    assert refreshed["schema"] == "nf-template-route-plan/1"
    assert refreshed["plan_digest"] == rep["written"][0]["plan_digest"]
    assert refreshed["plan_digest"] != tp["result"]["plan_digest"]


def test_dev_plan_exec_resume_skips_completed_steps_and_refuses_mismatch(tmp_path):
    canonical = _catalog_provider("canonical")
    propose = _catalog_provider("asset-ledger-propose")
    propose["requires"] = [{"port": "in", "contract": "nf.op.canonical.out@1", "required": True, "cardinality": "one"}]
    propose["provides"] = list(propose["provides"]) + [
        {"port": "goal", "contract": "nf.asset.text@1", "required": False, "cardinality": "one"}]
    export = _catalog_provider("export")
    export["requires"] = [
        {"port": "in", "contract": "nf.op.canonical.out@1", "required": True, "cardinality": "one"},
        {"port": "doc", "contract": "nf.asset.text@1", "required": True, "cardinality": "one"}]
    export["provides"] = list(export["provides"]) + [
        {"port": "goal", "contract": "nf.asset.legacy.text@1", "required": False, "cardinality": "one"}]
    providers = [canonical, propose, export]
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.asset.legacy.text@1", "seeds": ["nf.op.canonical.in@1"], "allow_write": True,
         "providers": providers}), "--json").envelope()
    assert pe["ok"] is True and pe["result"]["reachable"] is True, pe
    plan = pe["result"]
    assert [s["provider_id"] for s in plan["steps"]] == [
        "core_op:canonical", "core_op:asset-ledger-propose", "core_op:export"], plan["steps"]
    step_ids = [s["step"] for s in plan["steps"]]
    root = tmp_path / "root"
    blocked = tmp_path / "blocked-out"
    blocked.write_text("not a directory", encoding="utf-8")
    asset = {"schema":"nf-asset/2","id":"a_exec-resume","kind":"text","name":"Plan exec resume",
             "digest":"c"*64,"size":1,"revision":1,"status":"candidate",
             "interfaces":{"provides":[{"port":"legacy","contract":"nf.asset.legacy.text@1"}],"requires":[]},
             "provenance":{"source_digest":"d"*64,"captured_at":"2026-01-01T00:00:00Z"}}
    by_provider = {
        "core_op:canonical": {"value": {"a": 1}},
        "core_op:asset-ledger-propose": {"root": str(root), "asset": asset},
        "core_op:export": {"format": "md", "out_dir": str(blocked), "markdown": "# resume\n\ntext\n"},
    }
    requests = {s["step"]: by_provider[s["provider_id"]] for s in plan["steps"]}
    pp, rp, vp = _write_plan_files(tmp_path, plan, requests, providers)
    grant_both = _write_grant(tmp_path, buckets=("edit", "export"), name="grant_resume_both.json")
    env_both = {"NF_CAPABILITY_GRANT": str(grant_both)}
    first = _plan_exec(pp, rp, vp, "--approve", "--allow-bucket", "edit", "--allow-bucket", "export", env=env_both)
    saved = tmp_path / "first-result.json"
    saved.write_text(json.dumps(first.envelope()), encoding="utf-8")
    out1 = first.envelope()["result"]
    assert out1["ok"] is False and out1["stopped_at"] == step_ids[2], out1
    assert out1["executed"] == 3 and out1["remaining"] == []
    assert out1["results"][0]["ok"] is True and out1["results"][1]["ok"] is True
    assert out1["results"][2]["ok"] is False and out1["results"][2]["op"] == "export"
    assert out1["resumed"] is False and out1["skipped"] == [] and len(out1["requests_digest"]) == 64
    assert out1["completed"] == step_ids[:2]
    assert (root / "asset-ledger/candidate/a_exec-resume.json").is_file()
    # requests changed -> digest mismatch refused before any step runs
    changed = json.loads(json.dumps(requests))
    changed[step_ids[0]] = {"value": {"a": 2}}
    cp = tmp_path / "changed-requests.json"
    cp.write_text(json.dumps(changed), encoding="utf-8")
    bad_req = _plan_exec(pp, cp, vp, "--approve", "--resume-from", str(saved), env=env_both)
    assert bad_req.returncode != 0
    be = bad_req.json()
    assert be["error"]["code"] == "NF-PTR-022" and "requests digest" in be["error"]["message"], be
    # plan digest in the saved result differs -> refused
    envelope = json.loads(saved.read_text(encoding="utf-8"))
    envelope["result"]["plan_digest"] = "0" * 64
    bad_plan = tmp_path / "bad-plan-result.json"
    bad_plan.write_text(json.dumps(envelope), encoding="utf-8")
    bad_p = _plan_exec(pp, rp, vp, "--approve", "--resume-from", str(bad_plan), env=env_both)
    assert bad_p.returncode != 0
    bpe = bad_p.json()
    assert bpe["error"]["code"] == "NF-PTR-022" and "plan_digest" in bpe["error"]["message"], bpe
    # legacy saved result without requests_digest cannot be resumed
    envelope = json.loads(saved.read_text(encoding="utf-8"))
    envelope["result"].pop("requests_digest", None)
    legacy = tmp_path / "legacy-result.json"
    legacy.write_text(json.dumps(envelope), encoding="utf-8")
    bad_l = _plan_exec(pp, rp, vp, "--approve", "--resume-from", str(legacy), env=env_both)
    assert bad_l.returncode != 0 and bad_l.json()["error"]["code"] == "NF-PTR-022"
    # malformed resume file -> NF-PTR-020
    malformed = tmp_path / "malformed-result.json"
    malformed.write_text(json.dumps({"schema": "nf-something-else/1"}), encoding="utf-8")
    bad_m = _plan_exec(pp, rp, vp, "--approve", "--resume-from", str(malformed), env=env_both)
    assert bad_m.returncode != 0 and bad_m.json()["error"]["code"] == "NF-PTR-020"
    assert not blocked.is_dir()
    # unblock the export step; resume only needs consent for the remaining bucket
    blocked.unlink()
    blocked.mkdir()
    grant_export = _write_grant(tmp_path, buckets=("export",), name="grant_resume_export.json")
    second = _plan_exec(pp, rp, vp, "--approve", "--allow-bucket", "export", "--resume-from", str(saved),
                        env={"NF_CAPABILITY_GRANT": str(grant_export)})
    out2 = second.envelope()["result"]
    assert out2["ok"] is True, json.dumps(out2, ensure_ascii=False)
    assert out2["resumed"] is True and out2["skipped"] == step_ids[:2]
    assert out2["completed"] == step_ids
    assert out2["executed"] == 1 and out2["remaining"] == [] and out2["stopped_at"] is None
    assert out2["results"][0]["step"] == step_ids[2] and out2["results"][0]["op"] == "export"
    assert blocked.is_dir()
    saved2 = tmp_path / "second-result.json"
    saved2.write_text(json.dumps(second.envelope()), encoding="utf-8")
    # everything already succeeded -> resume executes nothing and needs no bucket consent
    third = _plan_exec(pp, rp, vp, "--resume-from", str(saved2))
    assert third.returncode == 0, json.dumps(third.json(), ensure_ascii=False)
    out3 = third.envelope()["result"]
    assert out3["ok"] is True and out3["resumed"] is True and out3["executed"] == 0
    assert out3["skipped"] == step_ids and out3["results"] == [] and out3["remaining"] == []
    # a bare result object (not the JSON envelope) is accepted too
    bare = tmp_path / "bare-result.json"
    bare.write_text(json.dumps(out1), encoding="utf-8")
    again = _plan_exec(pp, rp, vp, "--approve", "--allow-bucket", "export", "--resume-from", str(bare),
                       env={"NF_CAPABILITY_GRANT": str(grant_export)})
    out4 = again.envelope()["result"]
    assert out4["ok"] is True and out4["resumed"] is True and out4["executed"] == 1
    assert out4["skipped"] == step_ids[:2] and out4["results"][0]["step"] == step_ids[2]
    # output schema still validates (resume fields are optional)
    schema = json.loads((ROOT / "app/schema/port/nf-port-plan-exec.schema.json").read_text(encoding="utf-8"))
    assert {"resumed", "skipped", "requests_digest", "completed"} <= set(schema["properties"])
    assert set(schema.get("required") or []) >= {"schema", "ok", "plan_digest", "executed", "results", "remaining", "stopped_at"}


def test_dev_plan_sweep_cache_hits_and_invalidates_on_runtime_changes(tmp_path):
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    plan = pe["result"]
    (plans_dir / "a.json").write_text(json.dumps(plan), encoding="utf-8")
    cache = tmp_path / "stale-cache.json"
    r1 = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--cache", str(cache), "--json").envelope()
    rep1 = r1["result"]
    assert rep1["cache"] == {"enabled": True, "hits": 0, "misses": 1}, rep1
    assert rep1["plans"][0]["cache_hit"] is False and rep1["fresh"] == ["a.json"]
    assert cache.is_file() and b"\r" not in cache.read_bytes()
    doc = json.loads(cache.read_text(encoding="utf-8"))
    assert doc["schema"] == "nf-port-plan-stale-cache/1" and doc["version"] == 1
    assert len(doc["entries"]) == 1 and doc["entries"][next(iter(doc["entries"]))]["directory"] == str(plans_dir.resolve())
    r2 = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--cache", str(cache), "--json").envelope()
    rep2 = r2["result"]
    assert rep2["cache"] == {"enabled": True, "hits": 1, "misses": 0}, rep2
    assert rep2["plans"][0]["cache_hit"] is True and rep2["fresh"] == ["a.json"] and rep2["stale"] == []
    changed = _catalog_provider("canonical")
    changed["version"] = "2"
    pv = tmp_path / "providers.json"
    pv.write_text(json.dumps([changed]), encoding="utf-8")
    r3 = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--providers", str(pv), "--cache", str(cache), "--json").envelope()
    rep3 = r3["result"]
    assert rep3["cache"] == {"enabled": True, "hits": 0, "misses": 1}, rep3
    assert rep3["stale"] == ["a.json"] and rep3["plans"][0]["cache_hit"] is False
    assert rep3["plans"][0]["refreshed_plan"]["steps"][0]["version"] == "2"
    r4 = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--providers", str(pv), "--cache", str(cache), "--json").envelope()
    rep4 = r4["result"]
    assert rep4["cache"] == {"enabled": True, "hits": 1, "misses": 0}, rep4
    assert rep4["plans"][0]["cache_hit"] is True and rep4["stale"] == ["a.json"]
    assert rep4["plans"][0]["refreshed_plan"] == rep3["plans"][0]["refreshed_plan"]
    plan2 = json.loads(json.dumps(plan))
    plan2["plan_digest"] = "f" * 64
    (plans_dir / "b.json").write_text(json.dumps(plan2), encoding="utf-8")
    r5 = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--cache", str(cache), "--json").envelope()
    rep5 = r5["result"]
    assert rep5["cache"] == {"enabled": True, "hits": 0, "misses": 2}, rep5["cache"]
    assert all(p["cache_hit"] is False for p in rep5["plans"])
    bad = tmp_path / "bad-cache.json"
    bad.write_text("{nope", encoding="utf-8")
    before = bad.read_bytes()
    r6 = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--cache", str(bad), "--json")
    assert r6.returncode != 0 and r6.json()["error"]["code"] == "NF-E-003"
    assert bad.read_bytes() == before
    wrong = tmp_path / "wrong-cache.json"
    wrong.write_text(json.dumps({"schema": "other/1", "version": 1, "entries": {}}), encoding="utf-8")
    r7 = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--cache", str(wrong), "--json")
    assert r7.returncode != 0 and r7.json()["error"]["code"] == "NF-E-003"
    # without --cache sweep stays read-only (no cache field movement, no files created)
    before_files = sorted(p.name for p in plans_dir.iterdir())
    r8 = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--json").envelope()
    assert r8["result"]["cache"] == {"enabled": False, "hits": 0, "misses": 0}
    assert sorted(p.name for p in plans_dir.iterdir()) == before_files


def test_dev_plan_sweep_repeat_reuses_cache_between_cycles(tmp_path):
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    (plans_dir / "a.json").write_text(json.dumps(pe["result"]), encoding="utf-8")
    cache = tmp_path / "stale-cache.json"
    r = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--repeat", "2", "--interval", "0.01",
                "--cache", str(cache), "--json").envelope()
    rep = r["result"]
    assert rep["schema"] == "nf-port-plan-sweep-batch/1" and len(rep["reports"]) == 2
    assert rep["reports"][0]["cache"] == {"enabled": True, "hits": 0, "misses": 1}
    assert rep["reports"][1]["cache"] == {"enabled": True, "hits": 1, "misses": 0}
    assert rep["reports"][1]["plans"][0]["cache_hit"] is True
    assert rep["stale_seen"] == [] and rep["fresh_seen"] == ["a.json"]
    assert cache.is_file()


def test_plan_stale_cache_ledger_fingerprint_and_refresh_reuse(tmp_path):
    from nf_app import port_plan_sweep as sps
    root = tmp_path / "root"
    fp0 = sps.runtime_fingerprint(str(root))
    accepted = root / "asset-ledger" / "accepted"
    accepted.mkdir(parents=True)
    (accepted / "a_demo.json").write_text("{}", encoding="utf-8")
    fp1 = sps.runtime_fingerprint(str(root))
    assert fp1 != fp0
    (accepted / "a_demo.json").write_text(json.dumps({"x": 1}), encoding="utf-8")
    fp2 = sps.runtime_fingerprint(str(root))
    assert fp2 != fp1
    candidate = root / "asset-ledger" / "candidate"
    candidate.mkdir(parents=True)
    (candidate / "c.json").write_text("{}", encoding="utf-8")
    assert sps.runtime_fingerprint(str(root)) == fp2
    assert sps.runtime_fingerprint(None) != sps.runtime_fingerprint(str(root))
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    plan = pe["result"]
    (plans_dir / "a.json").write_text(json.dumps(plan), encoding="utf-8")
    changed = _catalog_provider("canonical")
    changed["version"] = "2"
    pv = tmp_path / "providers.json"
    pv.write_text(json.dumps([changed]), encoding="utf-8")
    cache = tmp_path / "stale-cache.json"
    sw = run_cli("dev", "plan-sweep", "--dir", str(plans_dir), "--providers", str(pv),
                 "--cache", str(cache), "--json").envelope()["result"]
    assert sw["stale"] == ["a.json"] and sw["cache"] == {"enabled": True, "hits": 0, "misses": 1}
    refreshed = sw["plans"][0]["refreshed_plan"]
    out = tmp_path / "out"
    rf = run_cli("dev", "plan-refresh", "--dir", str(plans_dir), "--out", str(out),
                 "--providers", str(pv), "--cache", str(cache), "--approve", "--json").envelope()
    rrep = rf["result"]
    assert rrep["schema"] == "nf-port-plan-refresh/1" and len(rrep["written"]) == 1, rrep
    assert rrep["cache"] == {"enabled": True, "hits": 1, "misses": 0}, rrep
    target = out / "a.refreshed.json"
    assert target.is_file() and json.loads(target.read_text(encoding="utf-8")) == refreshed


def _wait_watch_state(state_dir, want, timeout=20.0):
    import time
    deadline = time.time() + timeout
    doc = None
    while time.time() < deadline:
        sp = state_dir / "state.json"
        if sp.is_file():
            try:
                doc = json.loads(sp.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                doc = None
            if doc and want(doc):
                return doc
        time.sleep(0.1)
    return doc


def test_dev_plan_watch_daemon_refreshes_stale_plan_and_finishes(tmp_path):
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    plan = pe["result"]
    (plans_dir / "a.json").write_text(json.dumps(plan), encoding="utf-8")
    changed = _catalog_provider("canonical")
    changed["version"] = "2"
    pv = tmp_path / "providers.json"
    pv.write_text(json.dumps([changed]), encoding="utf-8")
    state = tmp_path / "watch-state"
    out = tmp_path / "out"
    st = run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(state),
                 "--out", str(out), "--approve", "--providers", str(pv),
                 "--interval", "0.05", "--cycles", "2", "--json").envelope()
    assert st["ok"] is True, st
    start = st["result"]
    assert start["schema"] == "nf-port-plan-watch-start/1"
    assert isinstance(start["pid"], int) and start["pid"] > 0
    doc = _wait_watch_state(state, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc is not None and doc["schema"] == "nf-port-plan-watch/1", doc
    assert doc["status"] == "finished", doc
    assert doc["cycles_completed"] == 2 and doc["refresh"] is True
    assert doc["last"]["stale"] == 1 and doc["last"]["written"] == 0
    assert doc["last"]["skipped_existing"] == 1 and doc["last"]["errors"] == 0
    assert doc["last"]["cache"] == {"enabled": True, "hits": 1, "misses": 0}
    target = out / "a.refreshed.json"
    assert target.is_file()
    refreshed = json.loads(target.read_text(encoding="utf-8"))
    assert refreshed["schema"] == "nf-port-closure-plan/1"
    assert refreshed["steps"][0]["version"] == "2" and refreshed["plan_digest"] != plan["plan_digest"]
    status = run_cli("dev", "plan-watch", "status", "--state", str(state), "--json").envelope()
    assert status["ok"] is True and status["result"]["schema"] == "nf-port-plan-watch-status/1"
    assert status["result"]["alive"] is False and status["result"]["state"]["status"] == "finished"
    assert (state / "watch.log").is_file() and (state / "stale-cache.json").is_file()
    assert (state / "request.json").is_file()


def test_dev_plan_watch_readonly_start_status_stop_and_guards(tmp_path):
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    (plans_dir / "a.json").write_text(json.dumps(pe["result"]), encoding="utf-8")
    before = sorted(p.name for p in plans_dir.iterdir())
    bad = run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(tmp_path / "s0"),
                  "--interval", "0", "--json")
    assert bad.returncode != 0 and bad.json()["error"]["code"] == "NF-E-003"
    bad2 = run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(tmp_path / "s1"),
                   "--out", str(tmp_path / "out-nope"), "--interval", "0.05", "--json")
    assert bad2.returncode != 0 and "approve" in bad2.json()["error"]["message"]
    bad3 = run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(tmp_path / "s2"),
                   "--approve", "--interval", "0.05", "--json")
    assert bad3.returncode != 0 and "--out" in bad3.json()["error"]["message"]
    assert not (tmp_path / "s0").exists() and not (tmp_path / "s1").exists() and not (tmp_path / "s2").exists()
    state = tmp_path / "watch-state"
    st = run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(state),
                 "--interval", "5", "--json").envelope()
    assert st["ok"] is True, st
    try:
        doc = _wait_watch_state(state, lambda d: d.get("status") == "running" and (d.get("cycles_completed") or 0) >= 1)
        assert doc is not None and doc["status"] == "running" and doc["cycles_completed"] >= 1, doc
        assert doc["refresh"] is False and doc["out_dir"] is None
        assert doc["last"]["fresh"] == 1 and doc["last"]["stale"] == 0
        status = run_cli("dev", "plan-watch", "status", "--state", str(state), "--json").envelope()
        assert status["result"]["alive"] is True and status["result"]["state"]["status"] == "running"
        assert status["result"]["effective_status"] == "running"
        dup = run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(state),
                      "--interval", "5", "--json")
        assert dup.returncode != 0 and dup.json()["error"]["code"] == "NF-E-003"
        assert "已在运行" in dup.json()["error"]["message"]
        stopped = run_cli("dev", "plan-watch", "stop", "--state", str(state), "--timeout", "8", "--json").envelope()
        sr = stopped["result"]
        assert sr["schema"] == "nf-port-plan-watch-stop/1" and sr["was_alive"] is True, sr
        assert sr["state"]["status"] in ("stopped", "finished")
    finally:
        run_cli("dev", "plan-watch", "stop", "--state", str(state), "--timeout", "8", "--json")
    status2 = run_cli("dev", "plan-watch", "status", "--state", str(state), "--json").envelope()
    assert status2["result"]["alive"] is False
    assert status2["result"]["state"]["status"] == "stopped"
    assert status2["result"]["effective_status"] == "stopped"
    assert sorted(p.name for p in plans_dir.iterdir()) == before
    assert not (tmp_path / "out-nope").exists()


def test_dev_plan_watch_execute_readonly_plan_once_per_digest(tmp_path):
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    plan = pe["result"]
    sid = plan["steps"][0]["step"]
    (plans_dir / "a.json").write_text(json.dumps(plan), encoding="utf-8")
    changed = _catalog_provider("canonical")
    changed["version"] = "2"
    pv = tmp_path / "providers.json"
    pv.write_text(json.dumps([changed]), encoding="utf-8")
    reqdir = tmp_path / "requests"
    reqdir.mkdir()
    (reqdir / "a.requests.json").write_text(json.dumps({sid: {"value": {"a": 1}}}), encoding="utf-8")
    state = tmp_path / "watch-state"
    out = tmp_path / "out"
    st = run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(state),
                 "--out", str(out), "--approve", "--execute", "--requests-dir", str(reqdir),
                 "--providers", str(pv), "--interval", "0.05", "--cycles", "2", "--json").envelope()
    assert st["ok"] is True, st
    doc = _wait_watch_state(state, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc is not None and doc["status"] == "finished", doc
    assert doc["execute"] is True and doc["cycles_completed"] == 2
    assert len(doc["execution_keys"]) == 1 and len(doc["execution_keys"][0]) == 64
    assert doc["last"]["stale"] == 1 and doc["last"]["written"] == 0 and doc["last"]["skipped_existing"] == 1
    assert doc["last"]["exec"] == {"executed": 0, "ok": 0, "failed": 0, "already": 1, "skipped": 0,
                                   "files": [{"file": "a.json", "status": "already", "key": doc["execution_keys"][0]}]}
    assert (out / "a.refreshed.json").is_file()
    exec_dir = state / "executions"
    files = sorted(p.name for p in exec_dir.iterdir())
    assert files == ["a." + doc["execution_keys"][0][:12] + ".json"], files
    record = json.loads((exec_dir / files[0]).read_text(encoding="utf-8"))
    assert record["schema"] == "nf-port-plan-watch-exec/1" and record["ok"] is True
    assert record["file"] == "a.json" and record["key"] == doc["execution_keys"][0]
    assert record["result"]["schema"] == "nf-port-plan-exec/1" and record["result"]["ok"] is True
    assert record["result"]["executed"] == 1 and record["result"]["resumed"] is False
    assert record["result"]["results"][0]["result"]["canonical"] == '{"a":1}'
    assert record["result"]["plan_digest"] == record["plan_digest"]


def test_dev_plan_watch_execute_write_plan_needs_bucket_and_grant(tmp_path):
    def build_mixed():
        canonical = _catalog_provider("canonical")
        propose = _catalog_provider("asset-ledger-propose")
        propose["requires"] = [{"port": "in", "contract": "nf.op.canonical.out@1", "required": True, "cardinality": "one"}]
        propose["provides"] = list(propose["provides"]) + [
            {"port": "goal", "contract": "nf.asset.text@1", "required": False, "cardinality": "one"}]
        pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
            {"goal": "nf.asset.text@1", "seeds": ["nf.op.canonical.in@1"], "allow_write": True,
             "providers": [canonical, propose]}), "--json").envelope()
        assert pe["ok"] is True and pe["result"]["reachable"] is True, pe
        return pe["result"], propose
    plan, propose = build_mixed()
    assert [s["provider_id"] for s in plan["steps"]] == ["core_op:canonical", "core_op:asset-ledger-propose"]
    ids = [s["step"] for s in plan["steps"]]
    changed = _catalog_provider("canonical")
    changed["version"] = "2"
    pv = tmp_path / "providers.json"
    pv.write_text(json.dumps([changed, propose]), encoding="utf-8")
    def setup(name):
        base = tmp_path / name
        plans = base / "plans"
        plans.mkdir(parents=True)
        (plans / "a.json").write_text(json.dumps(plan), encoding="utf-8")
        root = base / "root"
        asset = {"schema":"nf-asset/2","id":"a_watch-exec","kind":"text","name":"Watch exec",
                 "digest":"c"*64,"size":1,"revision":1,"status":"candidate",
                 "interfaces":{"provides":[{"port":"legacy","contract":"nf.asset.legacy.text@1"}],"requires":[]},
                 "provenance":{"source_digest":"d"*64,"captured_at":"2026-01-01T00:00:00Z"}}
        reqdir = base / "requests"
        reqdir.mkdir()
        reqs = {ids[0]: {"value": {"a": 1}}, ids[1]: {"root": str(root), "asset": asset}}
        (reqdir / "a.requests.json").write_text(json.dumps(reqs), encoding="utf-8")
        return base, plans, root, reqdir
    # A: no --allow-bucket edit -> execution refused NF-E-003, record saved, zero writes
    base_a, plans_a, root_a, reqdir_a = setup("no-bucket")
    state_a = base_a / "state"
    run_cli("dev", "plan-watch", "start", "--dir", str(plans_a), "--state", str(state_a),
            "--out", str(base_a / "out"), "--approve", "--execute", "--requests-dir", str(reqdir_a),
            "--providers", str(pv), "--interval", "0.05", "--cycles", "1", "--json").envelope()
    doc_a = _wait_watch_state(state_a, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc_a is not None and doc_a["status"] == "finished", doc_a
    assert doc_a["last"]["exec"]["executed"] == 1 and doc_a["last"]["exec"]["failed"] == 1
    assert doc_a["last"]["exec"]["ok"] == 0 and len(doc_a["execution_keys"]) == 1
    exec_a = state_a / "executions"
    files_a = sorted(p.name for p in exec_a.iterdir())
    rec_a = json.loads((exec_a / files_a[0]).read_text(encoding="utf-8"))
    assert rec_a["ok"] is False and rec_a["result"] is None
    assert rec_a["error"]["code"] == "NF-E-003" and "edit" in rec_a["error"]["message"]
    assert not (root_a / "asset-ledger").exists()
    # B: bucket edit + capability grant -> candidate created
    base_b, plans_b, root_b, reqdir_b = setup("with-grant")
    state_b = base_b / "state"
    grant = _write_grant(base_b, buckets=("edit",), name="grant-edit.json")
    run_cli("dev", "plan-watch", "start", "--dir", str(plans_b), "--state", str(state_b),
            "--out", str(base_b / "out"), "--approve", "--execute", "--requests-dir", str(reqdir_b),
            "--allow-bucket", "edit", "--providers", str(pv), "--interval", "0.05", "--cycles", "1",
            "--json", env={"NF_CAPABILITY_GRANT": str(grant)}).envelope()
    doc_b = _wait_watch_state(state_b, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc_b is not None and doc_b["status"] == "finished", doc_b
    assert doc_b["last"]["exec"]["executed"] == 1 and doc_b["last"]["exec"]["ok"] == 1
    assert doc_b["last"]["exec"]["failed"] == 0
    exec_b = state_b / "executions"
    files_b = sorted(p.name for p in exec_b.iterdir())
    rec_b = json.loads((exec_b / files_b[0]).read_text(encoding="utf-8"))
    assert rec_b["ok"] is True and rec_b["result"]["executed"] == 2
    assert rec_b["result"]["results"][1]["result"]["status"] == "candidate"
    assert (root_b / "asset-ledger/candidate/a_watch-exec.json").is_file()
    # guards: --execute requires approve+out, requests-dir and known buckets (zero write)
    bad1 = run_cli("dev", "plan-watch", "start", "--dir", str(plans_b), "--state", str(base_b / "s1"),
                   "--approve", "--out", str(base_b / "o1"), "--execute",
                   "--interval", "0.05", "--json")
    assert bad1.returncode != 0 and bad1.json()["error"]["code"] == "NF-E-003"
    assert "--requests-dir" in bad1.json()["error"]["message"]
    bad2 = run_cli("dev", "plan-watch", "start", "--dir", str(plans_b), "--state", str(base_b / "s2"),
                   "--approve", "--out", str(base_b / "o2"), "--execute", "--requests-dir", str(reqdir_b),
                   "--allow-bucket", "nope", "--interval", "0.05", "--json")
    assert bad2.returncode != 0 and "unknown capability bucket" in bad2.json()["error"]["message"]
    bad3 = run_cli("dev", "plan-watch", "start", "--dir", str(plans_b), "--state", str(base_b / "s3"),
                   "--requests-dir", str(reqdir_b), "--interval", "0.05", "--json")
    assert bad3.returncode != 0 and "--execute" in bad3.json()["error"]["message"]
    assert not (base_b / "s1").exists() and not (base_b / "s2").exists() and not (base_b / "s3").exists()


def test_dev_plan_exec_runs_skill_step_through_external_command(tmp_path):
    import shutil
    from nf_app import external_command as ec
    root = tmp_path / "root"
    (root / "tools").mkdir(parents=True)
    shutil.copy(ROOT / "app/fixtures/external-command/tools/step_tool.py", root / "tools" / "step_tool.py")
    basic = json.loads((ROOT / "app/fixtures/external-command/valid/basic.json").read_text(encoding="utf-8"))
    norm = ec.validate_manifest(basic, root)
    dest = root / "external-commands" / (norm["id"] + ".json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(norm, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ec.enable_command(root, norm["id"], by="tester", reason="plan-exec skill runtime", at="2026-12-18T08:00:00Z", confirm=True)
    contracts = [
        {"schema":"nf-port-contract/1","id":"nf.skill.demo.request@1","title":"demo request","description":"x","value_schema":{"type":"object"},"implements":[]},
        {"schema":"nf-port-contract/1","id":"nf.skill.demo.result@1","title":"demo result","description":"x","value_schema":{"type":"object"},"implements":[]},
    ]
    skill_provider = {"schema":"nf-port-provider/1","id":"skill:demo@0.1.0","kind":"skill","version":"0.1.0","digest":"b"*64,"description":"Demo",
                      "requires":[{"port":"request","contract":"nf.skill.demo.request@1","required":True,"cardinality":"one"}],
                      "provides":[{"port":"result","contract":"nf.skill.demo.result@1","required":True,"cardinality":"one"}],
                      "availability":"available","side_effect":"read","consent_required":False,
                      "adapter":{"kind":"skill_package","plan_digest":"a"*64,"spec_digest":"a"*64,"markdown_digest":"a"*64}}
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.skill.demo.result@1", "seeds": ["nf.skill.demo.request@1"], "allow_write": False,
         "providers": [skill_provider], "contracts": contracts}), "--json").envelope()
    assert pe["ok"] is True and pe["result"]["reachable"] is True, pe
    plan = pe["result"]
    assert plan["steps"][0]["kind"] == "skill"
    sid = plan["steps"][0]["step"]
    plan_dir = tmp_path / "plan"
    plan_dir.mkdir()
    (plan_dir / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    (plan_dir / "requests.json").write_text(json.dumps({sid: {"value": "hello"}}), encoding="utf-8")
    (plan_dir / "providers.json").write_text(json.dumps([skill_provider]), encoding="utf-8")
    (plan_dir / "contracts.json").write_text(json.dumps(contracts), encoding="utf-8")
    def exec_skill(*extra, requests_path=None):
        return run_cli("dev", "plan-exec", "--plan", str(plan_dir / "plan.json"),
                       "--requests", str(requests_path or (plan_dir / "requests.json")),
                       "--providers", str(plan_dir / "providers.json"),
                       "--contracts", str(plan_dir / "contracts.json"),
                       "--root", str(root), *extra, "--json")
    runs_dir = root / "external-command-runs"
    before = len(list(runs_dir.glob("*.json"))) if runs_dir.is_dir() else 0
    no_approve = exec_skill("--skill-command", f"{sid}=ec_echo")
    na = no_approve.json()
    assert na["error"]["code"] == "NF-E-003" and "skill steps" in na["error"]["message"], na
    assert (len(list(runs_dir.glob("*.json"))) if runs_dir.is_dir() else 0) == before
    ok = exec_skill("--skill-command", f"{sid}=ec_echo", "--approve")
    envl = ok.envelope()
    out = envl["result"]
    assert out["schema"] == "nf-port-plan-exec/1" and out["ok"] is True and out["executed"] == 1, out
    row = out["results"][0]
    assert row["step"] == sid and row["ok"] is True and row["op"] == "skill:ec_echo"
    assert row["result"]["schema"] == "nf-external-command-run/1"
    assert row["result"]["command_id"] == "ec_echo" and row["result"]["status"] == "succeeded"
    assert row["result"]["output"]["echo"] == {"value": "hello"} and row["error"] is None
    assert out["completed"] == [sid] and out["stopped_at"] is None
    runs = sorted(runs_dir.glob("*.json"))
    assert len(runs) == before + 1
    run_doc = json.loads(runs[-1].read_text(encoding="utf-8"))
    assert run_doc["command_id"] == "ec_echo" and run_doc["ok"] is True and run_doc["confirmed"] is True
    # unenabled command is refused before any spawn or run record
    disabled = json.loads(json.dumps(basic))
    disabled["id"] = "ec_disabled"
    disabled.pop("command_digest", None)
    norm2 = ec.validate_manifest(disabled, root)
    (root / "external-commands" / "ec_disabled.json").write_text(json.dumps(norm2, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    count_before = len(list(runs_dir.glob("*.json")))
    not_enabled = exec_skill("--skill-command", f"{sid}=ec_disabled", "--approve")
    ne = not_enabled.json()
    assert ne["error"]["code"] == "NF-PTR-022" and "not enabled" in ne["error"]["message"], ne
    assert len(list(runs_dir.glob("*.json"))) == count_before
    # stdin schema mismatch refuses in prepare (no spawn, no run record)
    bad_req = plan_dir / "bad-requests.json"
    bad_req.write_text(json.dumps({sid: {"nope": 1}}), encoding="utf-8")
    bad_stdin = exec_skill("--skill-command", f"{sid}=ec_echo", "--approve", requests_path=bad_req)
    bs = bad_stdin.json()
    assert bs["error"]["code"] == "NF-PTR-022" and "stdin_schema" in bs["error"]["message"], bs
    assert len(list(runs_dir.glob("*.json"))) == count_before
    # mapping to an unknown step id is refused
    bad_map = exec_skill("--skill-command", "S9=ec_echo", "--approve")
    bm = bad_map.json()
    assert bm["error"]["code"] == "NF-E-003" and "unknown step" in bm["error"]["message"], bm
    # missing mapping refused with the skill-command hint
    no_map = exec_skill("--approve")
    nm = no_map.json()
    assert nm["error"]["code"] == "NF-PTR-022" and "needs --skill-command" in nm["error"]["message"], nm


def test_dev_plan_watch_execute_skill_step_via_runtime_config(tmp_path):
    import shutil
    from nf_app import external_command as ec
    root = tmp_path / "root"
    (root / "tools").mkdir(parents=True)
    shutil.copy(ROOT / "app/fixtures/external-command/tools/step_tool.py", root / "tools" / "step_tool.py")
    basic = json.loads((ROOT / "app/fixtures/external-command/valid/basic.json").read_text(encoding="utf-8"))
    norm = ec.validate_manifest(basic, root)
    dest = root / "external-commands" / (norm["id"] + ".json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(norm, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ec.enable_command(root, norm["id"], by="tester", reason="watch skill runtime", at="2026-12-18T08:00:00Z", confirm=True)
    contracts = [
        {"schema":"nf-port-contract/1","id":"nf.skill.demo.request@1","title":"demo request","description":"x","value_schema":{"type":"object"},"implements":[]},
        {"schema":"nf-port-contract/1","id":"nf.skill.demo.result@1","title":"demo result","description":"x","value_schema":{"type":"object"},"implements":[]},
    ]
    def skill_provider(version):
        return {"schema":"nf-port-provider/1","id":"skill:demo@0.1.0","kind":"skill","version":version,"digest":"b"*64,"description":"Demo",
                "requires":[{"port":"request","contract":"nf.skill.demo.request@1","required":True,"cardinality":"one"}],
                "provides":[{"port":"result","contract":"nf.skill.demo.result@1","required":True,"cardinality":"one"}],
                "availability":"available","side_effect":"read","consent_required":False,
                "adapter":{"kind":"skill_package","plan_digest":"a"*64,"spec_digest":"a"*64,"markdown_digest":"a"*64}}
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.skill.demo.result@1", "seeds": ["nf.skill.demo.request@1"], "allow_write": False,
         "providers": [skill_provider("0.1.0")], "contracts": contracts}), "--json").envelope()
    assert pe["ok"] is True and pe["result"]["reachable"] is True, pe
    plan = pe["result"]
    sid = plan["steps"][0]["step"] and plan["steps"][0]["step"]
    assert plan["steps"][0]["kind"] == "skill" and sid == "S1"
    cp = tmp_path / "contracts.json"
    cp.write_text(json.dumps(contracts), encoding="utf-8")
    pv = tmp_path / "providers.json"
    pv.write_text(json.dumps([skill_provider("0.2.0")]), encoding="utf-8")
    def setup(name, runtime):
        base = tmp_path / name
        plans = base / "plans"
        plans.mkdir(parents=True)
        (plans / "a.json").write_text(json.dumps(plan), encoding="utf-8")
        reqdir = base / "requests"
        reqdir.mkdir()
        (reqdir / "a.requests.json").write_text(json.dumps({sid: {"value": "hi"}}), encoding="utf-8")
        (reqdir / "a.runtime.json").write_text(json.dumps(runtime), encoding="utf-8")
        return base, plans, reqdir
    base, plans, reqdir = setup("good", {"skill_command": {sid: "ec_echo"}})
    state, out = base / "state", base / "out"
    st = run_cli("dev", "plan-watch", "start", "--dir", str(plans), "--state", str(state),
                 "--out", str(out), "--approve", "--execute", "--requests-dir", str(reqdir),
                 "--providers", str(pv), "--contracts", str(cp), "--root", str(root),
                 "--interval", "0.05", "--cycles", "1", "--json").envelope()
    assert st["ok"] is True, st
    doc = _wait_watch_state(state, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc is not None and doc["status"] == "finished", doc
    ex = doc["last"]["exec"]
    assert ex["executed"] == 1 and ex["ok"] == 1 and ex["failed"] == 0 and ex["skipped"] == 0, ex
    refreshed = json.loads((out / "a.refreshed.json").read_text(encoding="utf-8"))
    assert refreshed["steps"][0]["version"] == "0.2.0"
    exec_dir = state / "executions"
    files = sorted(p.name for p in exec_dir.iterdir())
    assert len(files) == 1, files
    rec = json.loads((exec_dir / files[0]).read_text(encoding="utf-8"))
    assert rec["ok"] is True and rec["result"]["ok"] is True
    row = rec["result"]["results"][0]
    assert row["op"] == "skill:ec_echo" and row["ok"] is True
    assert row["result"]["schema"] == "nf-external-command-run/1"
    assert row["result"]["output"]["echo"] == {"value": "hi"}
    runs = sorted((root / "external-command-runs").glob("*.json"))
    assert len(runs) == 1 and json.loads(runs[0].read_text(encoding="utf-8"))["command_id"] == "ec_echo"
    # invalid runtime config: skipped and nothing executed
    base2, plans2, reqdir2 = setup("bad", {"skill_command": {sid: 5}})
    state2, out2 = base2 / "state", base2 / "out"
    run_cli("dev", "plan-watch", "start", "--dir", str(plans2), "--state", str(state2),
            "--out", str(out2), "--approve", "--execute", "--requests-dir", str(reqdir2),
            "--providers", str(pv), "--contracts", str(cp), "--root", str(root),
            "--interval", "0.05", "--cycles", "1", "--json").envelope()
    doc2 = _wait_watch_state(state2, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc2 is not None and doc2["status"] == "finished", doc2
    ex2 = doc2["last"]["exec"]
    assert ex2["executed"] == 0 and ex2["skipped"] == 1 and ex2["failed"] == 0, ex2
    assert "skill_command must be an object" in ex2["files"][0]["error"]
    assert not (state2 / "executions").exists()
    assert len(sorted((root / "external-command-runs").glob("*.json"))) == 1


def test_dev_plan_watch_execute_reenters_plugin_result_with_runtime_config(tmp_path):
    import shutil
    from nf_app import plugin_lifecycle as pl
    from nf_app import plugin_port_provider as ppp
    pid, ver = "com.nf.watch-reenter", "1.0.0"
    bundles = tmp_path / "bundles"
    bdir = bundles / pid / ver
    bdir.mkdir(parents=True)
    manifest = {"schema":"nf-plugin-bundle/1","id":pid,"name":"Watch Reenter","version":ver,
                "permissions":["workspace.read"],"capabilities":["count"],"entry":"plugin.py",
                "ports":{"provides":[{"port":"out","contract":"nf.asset.legacy.text@1"}],"requires":[]}}
    (bdir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    root = tmp_path / "root"
    pl.install(root, pid, version=ver, bundles=bundles)
    listing = ppp.installed_providers(root, bundles=bundles, granted_permissions=["workspace.read"])
    provider = next(p for p in listing["providers"] if p["id"] == "plugin:%s@%s" % (pid, ver))
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.asset.legacy.text@1", "seeds": [], "allow_write": True, "providers": [provider]}), "--json").envelope()
    assert pe["ok"] is True and pe["result"]["reachable"] is True, pe
    plan = pe["result"]
    sid = plan["steps"][0]["step"]
    tampered = json.loads(json.dumps(plan))
    tampered["steps"][0]["version"] = "0.9.0"
    plans = tmp_path / "plans"
    plans.mkdir()
    (plans / "a.json").write_text(json.dumps(tampered), encoding="utf-8")
    plugin_dir = tmp_path / "word_count"
    shutil.copytree(ROOT / "app/fixtures/plugin_sandbox/word_count", plugin_dir)
    sm = json.loads((plugin_dir / "manifest.json").read_text(encoding="utf-8"))
    sm["id"] = pid
    sm["version"] = ver
    (plugin_dir / "manifest.json").write_text(json.dumps(sm), encoding="utf-8")
    pv = tmp_path / "providers.json"
    pv.write_text(json.dumps([provider]), encoding="utf-8")
    reqdir = tmp_path / "requests"
    reqdir.mkdir()
    (reqdir / "a.requests.json").write_text(json.dumps({sid: {"text": "alpha beta"}}), encoding="utf-8")
    (reqdir / "a.runtime.json").write_text(json.dumps({"plugin_dir": {sid: str(plugin_dir)},
                                                       "bundles": str(bundles),
                                                       "granted_permissions": ["workspace.read"],
                                                       "reenter": [sid]}), encoding="utf-8")
    grant = _write_grant(tmp_path, buckets=("edit",), name="grant_watch_edit.json")
    env_grant = {"NF_CAPABILITY_GRANT": str(grant)}
    state, out = tmp_path / "state", tmp_path / "out"
    st = run_cli("dev", "plan-watch", "start", "--dir", str(plans), "--state", str(state),
                 "--out", str(out), "--approve", "--execute", "--requests-dir", str(reqdir),
                 "--providers", str(pv), "--root", str(root), "--allow-bucket", "edit",
                 "--interval", "0.05", "--cycles", "1", "--json", env=env_grant).envelope()
    assert st["ok"] is True, st
    doc = _wait_watch_state(state, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc is not None and doc["status"] == "finished", doc
    ex = doc["last"]["exec"]
    assert ex["executed"] == 1 and ex["ok"] == 1 and ex["failed"] == 0, ex
    exec_dir = state / "executions"
    files = sorted(p.name for p in exec_dir.iterdir())
    assert len(files) == 1, files
    rec = json.loads((exec_dir / files[0]).read_text(encoding="utf-8"))
    assert rec["ok"] is True
    res = rec["result"]
    assert res["ok"] is True and res["executed"] == 1 and len(res["reentries"]) == 1, res
    re_ = res["reentries"][0]
    assert re_["step"] == sid and re_["ok"] is True and re_["asset_id"].startswith("a_plug-")
    cand = root / "asset-ledger" / "candidate" / (re_["asset_id"] + ".json")
    assert cand.is_file()
    asset = json.loads(cand.read_text(encoding="utf-8"))
    assert asset["schema"] == "nf-asset/2" and asset["status"] == "candidate" and "plugin-reentry" in asset["tags"]
    # without --allow-bucket edit the execution is refused before the plugin runs (no new candidate)
    before = sorted(p.name for p in (root / "asset-ledger" / "candidate").iterdir())
    state2, out2 = tmp_path / "state-negative", tmp_path / "out-negative"
    run_cli("dev", "plan-watch", "start", "--dir", str(plans), "--state", str(state2),
            "--out", str(out2), "--approve", "--execute", "--requests-dir", str(reqdir),
            "--providers", str(pv), "--root", str(root), "--interval", "0.05", "--cycles", "1",
            "--json", env=env_grant).envelope()
    doc2 = _wait_watch_state(state2, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc2 is not None and doc2["status"] == "finished", doc2
    ex2 = doc2["last"]["exec"]
    assert ex2["executed"] == 1 and ex2["failed"] == 1 and ex2["ok"] == 0, ex2
    files2 = sorted(p.name for p in (state2 / "executions").iterdir())
    assert len(files2) == 1
    rec2 = json.loads((state2 / "executions" / files2[0]).read_text(encoding="utf-8"))
    assert rec2["ok"] is False and rec2["error"]["code"] == "NF-E-003" and "edit" in rec2["error"]["message"]
    assert sorted(p.name for p in (root / "asset-ledger" / "candidate").iterdir()) == before


def test_dev_plan_watch_retries_failed_execution_via_resume(tmp_path):
    import time
    canonical = _catalog_provider("canonical")
    propose = _catalog_provider("asset-ledger-propose")
    propose["requires"] = [{"port": "in", "contract": "nf.op.canonical.out@1", "required": True, "cardinality": "one"}]
    propose["provides"] = list(propose["provides"]) + [
        {"port": "goal", "contract": "nf.asset.text@1", "required": False, "cardinality": "one"}]
    export = _catalog_provider("export")
    export["requires"] = [
        {"port": "in", "contract": "nf.op.canonical.out@1", "required": True, "cardinality": "one"},
        {"port": "doc", "contract": "nf.asset.text@1", "required": True, "cardinality": "one"}]
    export["provides"] = list(export["provides"]) + [
        {"port": "goal", "contract": "nf.asset.legacy.text@1", "required": False, "cardinality": "one"}]
    providers = [canonical, propose, export]
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.asset.legacy.text@1", "seeds": ["nf.op.canonical.in@1"], "allow_write": True,
         "providers": providers}), "--json").envelope()
    assert pe["ok"] is True and pe["result"]["reachable"] is True, pe
    plan = pe["result"]
    assert [s["provider_id"] for s in plan["steps"]] == [
        "core_op:canonical", "core_op:asset-ledger-propose", "core_op:export"], plan["steps"]
    ids = [s["step"] for s in plan["steps"]]
    tampered = json.loads(json.dumps(plan))
    tampered["steps"][0]["version"] = "0.9.0"
    plans = tmp_path / "plans"
    plans.mkdir()
    (plans / "a.json").write_text(json.dumps(tampered), encoding="utf-8")
    pv = tmp_path / "providers.json"
    pv.write_text(json.dumps(providers), encoding="utf-8")
    root = tmp_path / "root"
    blocked = tmp_path / "blocked-out"
    blocked.write_text("not a dir", encoding="utf-8")
    asset = {"schema":"nf-asset/2","id":"a_watch-retry","kind":"text","name":"Watch retry",
             "digest":"c"*64,"size":1,"revision":1,"status":"candidate",
             "interfaces":{"provides":[{"port":"legacy","contract":"nf.asset.legacy.text@1"}],"requires":[]},
             "provenance":{"source_digest":"d"*64,"captured_at":"2026-01-01T00:00:00Z"}}
    reqs = {ids[0]: {"value": {"a": 1}},
            ids[1]: {"root": str(root), "asset": asset},
            ids[2]: {"format": "md", "out_dir": str(blocked), "markdown": "# retry\n\ntext\n"}}
    reqdir = tmp_path / "requests"
    reqdir.mkdir()
    (reqdir / "a.requests.json").write_text(json.dumps(reqs), encoding="utf-8")
    (reqdir / "a.runtime.json").write_text(json.dumps({"retry_failed": 1}), encoding="utf-8")
    grant = _write_grant(tmp_path, buckets=("edit", "export"), name="grant_watch_retry.json")
    env_grant = {"NF_CAPABILITY_GRANT": str(grant)}
    state, out = tmp_path / "state", tmp_path / "out"
    st = run_cli("dev", "plan-watch", "start", "--dir", str(plans), "--state", str(state),
                 "--out", str(out), "--approve", "--execute", "--requests-dir", str(reqdir),
                 "--providers", str(pv), "--root", str(root), "--allow-bucket", "edit",
                 "--allow-bucket", "export", "--interval", "1", "--cycles", "2", "--json",
                 env=env_grant).envelope()
    assert st["ok"] is True, st
    first = _wait_watch_state(state, lambda d: (d.get("cycles_completed") or 0) >= 1, timeout=15.0)
    assert first is not None and first["cycles_completed"] == 1, first
    ex1 = first["last"]["exec"]
    assert ex1["executed"] == 1 and ex1["failed"] == 1 and ex1["ok"] == 0, ex1
    exec_dir = state / "executions"
    files = sorted(p.name for p in exec_dir.iterdir())
    assert len(files) == 1
    rec1 = json.loads((exec_dir / files[0]).read_text(encoding="utf-8"))
    assert rec1["ok"] is False and rec1["result"]["ok"] is False
    assert rec1["result"]["completed"] == ids[:2] and rec1["result"]["stopped_at"] == ids[2]
    assert first["executions"][first["execution_keys"][0]]["attempts"] == 1
    assert (root / "asset-ledger/candidate/a_watch-retry.json").is_file()
    blocked.unlink()
    blocked.mkdir()
    doc = _wait_watch_state(state, lambda d: d.get("status") in ("finished", "failed", "stopped"), timeout=25.0)
    assert doc is not None and doc["status"] == "finished", doc
    ex2 = doc["last"]["exec"]
    assert ex2["executed"] == 1 and ex2["ok"] == 1 and ex2["failed"] == 0, ex2
    assert ex2["files"][0].get("attempt") == 2 and ex2["files"][0]["status"] == "ok"
    key = doc["execution_keys"][0]
    assert doc["executions"][key] == {"file": "a.json", "attempts": 2, "ok": True, "resumed": True}
    rec2 = json.loads((exec_dir / files[0]).read_text(encoding="utf-8"))
    assert rec2["ok"] is True
    res = rec2["result"]
    assert res["ok"] is True and res["resumed"] is True and res["executed"] == 1
    assert res["skipped"] == ids[:2] and res["completed"] == ids and res["stopped_at"] is None
    assert res["results"][0]["step"] == ids[2] and res["results"][0]["op"] == "export"
    assert sorted(x.name for x in (root / "asset-ledger/candidate").iterdir()) == ["a_watch-retry.json"]


def test_dev_plan_watch_task_descriptor_launcher_and_apply_with_fake_runner(tmp_path):
    import os
    from nf_app import port_plan_watch as wv
    from nf_app.errors import AppError
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    (plans_dir / "a.json").write_text(json.dumps(pe["result"]), encoding="utf-8")
    state = tmp_path / "state"
    run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(state),
            "--interval", "0.05", "--cycles", "1", "--json").envelope()
    doc = _wait_watch_state(state, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc is not None and doc["status"] == "finished"
    r = run_cli("dev", "plan-watch", "task", "--state", str(state), "--every", "5",
                "--unit", "minute", "--name", "NFPortWatch-Test", "--json").envelope()
    desc = r["result"]
    assert desc["schema"] == "nf-port-plan-watch-task/1" and desc["name"] == "NFPortWatch-Test"
    assert desc["every"] == 5 and desc["unit"] == "minute"
    assert desc["state_dir"] == str(state.resolve())
    cmd = desc["command"]
    assert cmd[1:5] == ["-m", "nf_app", "dev", "plan-watch"] and cmd[5:7] == ["run", "--state"]
    assert cmd[7] == str(state.resolve()) and cmd[8:10] == ["--once", "--json"]
    if os.name == "nt":
        assert desc["platform"] == "windows"
        assert desc["register"]["tool"] == "schtasks" and desc["register"]["argv"][0] == "schtasks"
        assert desc["register"]["argv"][1:4] == ["/Create", "/SC", "MINUTE"] and "5" in desc["register"]["argv"]
        tr = desc["register"]["argv"][desc["register"]["argv"].index("/TR") + 1]
        assert "run-watch.cmd" in tr and "cmd.exe" in tr.lower()
        assert desc["launcher"]["path"].endswith("run-watch.cmd")
    else:
        assert desc["platform"] == "posix" and desc["register"]["tool"] == "crontab"
        assert desc["launcher"]["path"].endswith("run-watch.sh")
    assert desc["written"] is False and desc["registered"] is False
    assert not (state / "task.json").exists()
    bad_every = run_cli("dev", "plan-watch", "task", "--state", str(state), "--every", "0", "--json")
    assert bad_every.returncode != 0 and bad_every.json()["error"]["code"] == "NF-E-003"
    bad_name = run_cli("dev", "plan-watch", "task", "--state", str(state), "--name", "bad name/x", "--json")
    assert bad_name.returncode != 0 and bad_name.json()["error"]["code"] == "NF-E-003"
    missing = run_cli("dev", "plan-watch", "task", "--state", str(tmp_path / "nostate"), "--json")
    assert missing.returncode != 0 and missing.json()["error"]["code"] == "NF-E-004"
    w = run_cli("dev", "plan-watch", "task", "--state", str(state), "--every", "1", "--unit", "hour",
                "--name", "NFPortWatch-W", "--write", "--json").envelope()["result"]
    assert w["written"] is True and w["registered"] is False
    lp = state / ("run-watch.cmd" if os.name == "nt" else "run-watch.sh")
    assert lp.is_file() and str(lp) == w["launcher"]["path"]
    launcher = lp.read_text(encoding="utf-8")
    assert "--once" in launcher and str(state.resolve()) in launcher and "plan-watch" in launcher
    if os.name == "nt":
        assert b"\r\n" in lp.read_bytes()
    assert (state / "task.json").is_file()
    saved = json.loads((state / "task.json").read_text(encoding="utf-8"))
    assert saved["schema"] == "nf-port-plan-watch-task/1" and saved["written"] is True
    calls = []
    class _Proc:
        returncode = 0
        stdout = "SUCCESS"
        stderr = ""
    def fake(argv, **kw):
        calls.append((list(argv), kw))
        return _Proc()
    applied = wv.apply_task(desc, runner=fake)
    assert applied["registered"] is True
    assert calls and calls[0][0] == desc["register"]["argv"]
    if os.name != "nt":
        assert len(calls) == 2 and calls[1][0] == desc["register"]["install_argv"] and "--once" in calls[1][1]["input"]
    class _Fail:
        returncode = 1
        stdout = ""
        stderr = "denied"
    try:
        wv.apply_task(desc, runner=lambda argv, **kw: _Fail())
        raise AssertionError("expected AppError")
    except AppError as exc:
        assert exc.code == "NF-E-003" and "denied" in exc.message


def test_dev_plan_watch_run_once_preserves_execution_memory(tmp_path):
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    plan = pe["result"]
    (plans_dir / "a.json").write_text(json.dumps(plan), encoding="utf-8")
    sid = plan["steps"][0]["step"]
    changed = _catalog_provider("canonical")
    changed["version"] = "2"
    pv = tmp_path / "providers.json"
    pv.write_text(json.dumps([changed]), encoding="utf-8")
    reqdir = tmp_path / "requests"
    reqdir.mkdir()
    (reqdir / "a.requests.json").write_text(json.dumps({sid: {"value": {"a": 1}}}), encoding="utf-8")
    state, out = tmp_path / "state", tmp_path / "out"
    args = ["dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(state),
            "--out", str(out), "--approve", "--execute", "--requests-dir", str(reqdir),
            "--providers", str(pv), "--interval", "0.05", "--cycles", "1", "--json"]
    run_cli(*args).envelope()
    doc = _wait_watch_state(state, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc is not None and doc["status"] == "finished" and doc["cycles_completed"] == 1, doc
    ex = doc["last"]["exec"]
    assert ex["executed"] == 1 and ex["ok"] == 1 and len(doc["execution_keys"]) == 1
    key = doc["execution_keys"][0]
    assert doc["executions"][key]["attempts"] == 1 and doc["executions"][key]["ok"] is True
    # a stale stop flag must not block a one-shot scheduled run
    (state / "stop").write_text("stop\n", encoding="utf-8")
    once = run_cli("dev", "plan-watch", "run", "--state", str(state), "--once", "--json").envelope()["result"]
    assert once["schema"] == "nf-port-plan-watch/1" and once["status"] == "finished"
    assert once["cycles_completed"] == 2
    assert not (state / "stop").exists()
    ex2 = once["last"]["exec"]
    assert ex2["executed"] == 0 and ex2["already"] == 1 and ex2["failed"] == 0, ex2
    assert once["execution_keys"] == [key] and once["executions"][key]["attempts"] == 1
    exec_files = sorted((state / "executions").glob("*.json"))
    assert len(exec_files) == 1
    # starting again in the same state directory keeps the execution dedup memory
    args2 = list(args)
    args2[args2.index("--cycles") + 1] = "1"
    run_cli(*args2).envelope()
    doc2 = _wait_watch_state(state, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc2 is not None and doc2["status"] == "finished" and doc2["cycles_completed"] == 1, doc2
    assert doc2["execution_keys"] == [key] and doc2["executions"][key]["attempts"] == 1
    assert doc2["last"]["exec"]["executed"] == 0 and doc2["last"]["exec"]["already"] == 1, doc2["last"]["exec"]


def test_dev_plan_watch_task_launcher_runs_on_spaced_paths(tmp_path):
    import os
    import subprocess
    plans_dir = tmp_path / "plans dir"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    (plans_dir / "a.json").write_text(json.dumps(pe["result"]), encoding="utf-8")
    state = tmp_path / "watch state"
    run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(state),
            "--interval", "0.05", "--cycles", "1", "--json").envelope()
    doc = _wait_watch_state(state, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc is not None and doc["status"] == "finished" and doc["cycles_completed"] == 1, doc
    w = run_cli("dev", "plan-watch", "task", "--state", str(state), "--every", "5",
                "--write", "--json").envelope()["result"]
    launcher = state / ("run-watch.cmd" if os.name == "nt" else "run-watch.sh")
    assert launcher.is_file() and w["written"] is True
    text = launcher.read_text(encoding="utf-8")
    assert str(state.resolve()) in text and str(plans_dir.resolve()) not in text  # run --once reads request.json
    assert "--once" in text and "PYTHONPATH" in text
    for expected_cycles in (2, 3):
        if os.name == "nt":
            proc = subprocess.run(["cmd", "/c", str(launcher)], cwd=str(tmp_path), capture_output=True, text=True, timeout=120)
        else:
            proc = subprocess.run([str(launcher)], cwd=str(tmp_path), capture_output=True, text=True, timeout=120)
        assert proc.returncode == 0, (proc.returncode, proc.stdout[-500:], proc.stderr[-500:])
        doc = json.loads((state / "state.json").read_text(encoding="utf-8"))
        assert doc["status"] == "finished" and doc["cycles_completed"] == expected_cycles, doc
        assert doc["last"]["fresh"] == 1 and doc["last"]["stale"] == 0
        assert doc["last"]["cache"] == {"enabled": True, "hits": 1, "misses": 0}, doc["last"]["cache"]
        assert doc["execution_keys"] == []


def test_plan_watch_task_posix_descriptor_and_crontab_upsert_remove(tmp_path):
    import os
    from nf_app import port_plan_watch as wv
    from nf_app.errors import AppError
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    (plans_dir / "a.json").write_text(json.dumps(pe["result"]), encoding="utf-8")
    state = tmp_path / "state"
    run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(state),
            "--interval", "0.05", "--cycles", "1", "--json").envelope()
    _wait_watch_state(state, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    desc = wv.task_descriptor(str(state), every=5, unit="minute", name="nf-port-watch-test", platform="posix")
    assert desc["schema"] == "nf-port-plan-watch-task/1" and desc["platform"] == "posix"
    assert desc["launcher"]["path"].endswith("run-watch.sh")
    assert desc["launcher"]["content"].startswith("#!/bin/sh") and "--once" in desc["launcher"]["content"]
    assert desc["register"]["tool"] == "crontab" and desc["schedule"]["expression"] == "*/5 * * * *"
    assert desc["register"]["marker"] == "# nf-port-watch:nf-port-watch-test"
    assert "--once" in desc["register"]["line"] and str(state.resolve()) in desc["register"]["line"]
    hour = wv.task_descriptor(str(state), every=2, unit="hour", name="nf-port-watch-hour", platform="posix")
    assert hour["schedule"]["expression"] == "0 */2 * * *"
    for kwargs in ({"every": 60, "unit": "minute"}, {"every": 24, "unit": "hour"}):
        try:
            wv.task_descriptor(str(state), name="nf-port-watch-bad", platform="posix", **kwargs)
            raise AssertionError("expected AppError")
        except AppError as exc:
            assert exc.code == "NF-E-003"
    written = wv.write_launcher(desc)
    sh = state / "run-watch.sh"
    assert written["written"] is True and sh.is_file()
    assert b"\r" not in sh.read_bytes() and sh.read_text(encoding="utf-8").startswith("#!/bin/sh")
    cron = {"text": "0 1 * * * /bin/true\n"}
    class _P:
        returncode = 0
        stdout = ""
        stderr = ""
    calls = []
    def fake(argv, **kw):
        calls.append((list(argv), kw))
        p = _P()
        if list(argv) == ["crontab", "-l"]:
            p.stdout = cron["text"]
        elif list(argv) == ["crontab", "-"]:
            cron["text"] = kw.get("input", "")
        return p
    applied = wv.apply_task(desc, runner=fake)
    assert applied["registered"] is True
    lines = cron["text"].splitlines()
    assert lines[-2] == desc["register"]["marker"] and lines[-1] == desc["register"]["line"]
    assert "0 1 * * * /bin/true" in lines
    calls.clear()
    removed = wv.remove_task(applied, runner=fake)
    assert removed["registered"] is False and removed["removed"] is True and removed["already_absent"] is False
    assert desc["register"]["marker"] not in cron["text"] and desc["register"]["line"] not in cron["text"]
    assert cron["text"].strip() == "0 1 * * * /bin/true"
    again = wv.remove_task(applied, runner=fake)
    assert again["already_absent"] is True
    no_cron = {"calls": 0}
    class _None:
        returncode = 1
        stdout = ""
        stderr = "no crontab for tester"
    def fake_none(argv, **kw):
        no_cron["calls"] += 1
        return _None()
    absent = wv.remove_task(desc, runner=fake_none)
    assert absent["already_absent"] is True and no_cron["calls"] == 1
    # CLI --remove without a saved task.json is refused
    empty_state = tmp_path / "empty-state"
    empty_state.mkdir()
    miss = run_cli("dev", "plan-watch", "task", "--state", str(empty_state), "--remove", "--json")
    assert miss.returncode != 0 and miss.json()["error"]["code"] == "NF-E-004"
    # CLI --remove with a saved descriptor: a missing Windows task is reported already_absent
    if os.name == "nt":
        saved_dir = tmp_path / "saved-state"
        saved_dir.mkdir()
        (saved_dir / "request.json").write_text((state / "request.json").read_text(encoding="utf-8"), encoding="utf-8")
        w = run_cli("dev", "plan-watch", "task", "--state", str(saved_dir), "--name", "NFPortWatch-Absent-Test",
                    "--write", "--json").envelope()["result"]
        assert w["written"] is True and w["registered"] is False
        rm = run_cli("dev", "plan-watch", "task", "--state", str(saved_dir), "--remove", "--json").envelope()
        rr = rm["result"]
        assert rr["removed"] is True and rr["registered"] is False and rr["already_absent"] is True
        assert rr["name"] == "NFPortWatch-Absent-Test"
        saved = json.loads((saved_dir / "task.json").read_text(encoding="utf-8"))
        assert saved["removed"] is True and saved["already_absent"] is True and saved["registered"] is False


def test_plan_watch_status_reports_dead_when_pid_is_gone(tmp_path):
    from nf_app import port_plan_watch as wv
    state = tmp_path / "st"
    state.mkdir()
    doc = {"schema": "nf-port-plan-watch/1", "status": "running", "pid": 2147483000, "cycles": 0,
           "cycles_completed": 2, "started_at": "2026-12-30T00:00:00Z", "updated_at": "2026-12-30T00:00:00Z",
           "directory": str(tmp_path), "out_dir": None, "refresh": False, "interval_seconds": 1.0,
           "last": None, "error": None}
    (state / "state.json").write_text(json.dumps(doc), encoding="utf-8")
    before = (state / "state.json").read_bytes()
    res = wv.status(str(state))
    assert res["alive"] is False and res["effective_status"] == "dead"
    assert res["state"]["status"] == "running" and (state / "state.json").read_bytes() == before
    out = run_cli("dev", "plan-watch", "status", "--state", str(state), "--json").envelope()["result"]
    assert out["alive"] is False and out["effective_status"] == "dead" and out["state"]["status"] == "running"


def test_plan_watch_start_and_task_report_file_errors_as_app_errors(tmp_path):
    import os
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    (plans_dir / "a.json").write_text(json.dumps(pe["result"]), encoding="utf-8")
    state_file = tmp_path / "state-file"
    state_file.write_text("not a dir", encoding="utf-8")
    bad = run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(state_file),
                  "--interval", "0.05", "--json")
    assert bad.returncode != 0
    be = bad.json()
    assert be["error"]["code"] == "NF-E-003" and "目录" in be["error"]["message"], be
    miss = run_cli("dev", "plan-watch", "status", "--state", str(tmp_path / "no-such-state"), "--json")
    assert miss.returncode != 0 and miss.json()["error"]["code"] == "NF-E-004"
    state = tmp_path / "state"
    run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(state),
            "--interval", "0.05", "--cycles", "1", "--json").envelope()
    doc = _wait_watch_state(state, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc is not None and doc["status"] == "finished"
    launcher = state / ("run-watch.cmd" if os.name == "nt" else "run-watch.sh")
    launcher.mkdir()
    w = run_cli("dev", "plan-watch", "task", "--state", str(state), "--write", "--json")
    assert w.returncode != 0
    we = w.json()
    assert we["error"]["code"] == "NF-E-003" and "启动脚本" in we["error"]["message"], we
    assert not (state / "task.json").exists()


def test_plan_watch_logon_boot_descriptors_and_forever_worker(tmp_path):
    import os
    import subprocess
    import sys
    import time
    from nf_app import port_plan_watch as wv
    from nf_app.errors import AppError
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    (plans_dir / "a.json").write_text(json.dumps(pe["result"]), encoding="utf-8")
    state = tmp_path / "state"
    run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(state),
            "--interval", "0.05", "--cycles", "1", "--json").envelope()
    doc = _wait_watch_state(state, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    assert doc is not None and doc["status"] == "finished" and doc["cycles_completed"] == 1
    win = wv.task_descriptor(str(state), unit="logon", name="nf-port-watch-logon", platform="windows")
    assert "--forever" in win["command"] and "--once" not in win["command"]
    assert win["every"] is None and win["unit"] == "logon"
    assert win["schedule"] == {"kind": "schtasks", "sc": "ONLOGON"}
    argv = win["register"]["argv"]
    assert "/SC" in argv and argv[argv.index("/SC") + 1] == "ONLOGON" and "/MO" not in argv
    assert "run-watch.cmd" in argv[argv.index("/TR") + 1]
    posix = wv.task_descriptor(str(state), unit="boot", name="nf-port-watch-boot", platform="posix")
    assert "--forever" in posix["command"] and "--once" not in posix["command"]
    assert posix["every"] is None and posix["schedule"] == {"kind": "cron", "expression": "@reboot"}
    assert posix["register"]["line"].startswith("@reboot ")
    assert "--forever" in posix["register"]["line"] and "--once" not in posix["register"]["line"]
    assert "--forever" in posix["launcher"]["content"]
    for platform, unit in (("windows", "boot"), ("posix", "logon")):
        try:
            wv.task_descriptor(str(state), unit=unit, name="nf-port-watch-bad", platform=platform)
            raise AssertionError("expected AppError")
        except AppError as exc:
            assert exc.code == "NF-E-003"
    both = run_cli("dev", "plan-watch", "run", "--state", str(state), "--once", "--forever", "--json")
    assert both.returncode != 0 and both.json()["error"]["code"] == "NF-E-003"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "app/cli") + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONUTF8"] = "1"
    proc = subprocess.Popen([sys.executable, "-m", "nf_app", "dev", "plan-watch", "run", "--state", str(state),
                             "--forever", "--json"], cwd=str(ROOT), env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    try:
        running = _wait_watch_state(state, lambda d: (d.get("cycles_completed") or 0) >= 2 and d.get("status") == "running", timeout=20.0)
        assert running is not None and running["cycles_completed"] >= 2, running
        (state / "stop").write_text("stop\n", encoding="utf-8")
        out, err = proc.communicate(timeout=20)
        assert proc.returncode == 0, (proc.returncode, out[-400:], err[-400:])
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()
    final = json.loads((state / "state.json").read_text(encoding="utf-8"))
    assert final["status"] == "stopped" and final["cycles_completed"] >= 2, final
    assert final["last"]["fresh"] == 1 and final["last"]["stale"] == 0


def test_plan_watch_startup_folder_descriptor_apply_remove(tmp_path):
    from nf_app import port_plan_watch as wv
    from nf_app.errors import AppError
    plans_dir = tmp_path / "plans"
    plans_dir.mkdir()
    pe = run_cli("dev", "run", "--op", "port-plan", "--input", json.dumps(
        {"goal": "nf.op.canonical.out@1", "seeds": ["nf.op.canonical.in@1"]}), "--json").envelope()
    (plans_dir / "a.json").write_text(json.dumps(pe["result"]), encoding="utf-8")
    state = tmp_path / "state"
    run_cli("dev", "plan-watch", "start", "--dir", str(plans_dir), "--state", str(state),
            "--interval", "0.05", "--cycles", "1", "--json").envelope()
    _wait_watch_state(state, lambda d: d.get("status") in ("finished", "failed", "stopped"))
    startup = tmp_path / "Startup"
    desc = wv.task_descriptor(str(state), unit="startup", name="nf-port-watch-startup",
                              platform="windows", startup_dir=str(startup))
    assert "--forever" in desc["command"] and "--once" not in desc["command"]
    assert desc["every"] is None and desc["unit"] == "startup"
    assert desc["register"]["tool"] == "startup-folder"
    target = startup / "nf-port-watch-startup.cmd"
    assert desc["register"]["path"] == str(target)
    assert desc["schedule"] == {"kind": "startup-folder", "path": str(target)}
    applied = wv.apply_task(wv.write_launcher(desc))
    assert applied["registered"] is True and target.is_file()
    content = target.read_text(encoding="utf-8")
    assert content.startswith("@echo off") and "/min" in content and "run-watch.cmd" in content
    assert str(state.resolve()) in content
    cli_startup = run_cli("dev", "plan-watch", "task", "--state", str(state), "--unit", "startup",
                          "--name", "nf-port-watch-startup-cli", "--write", "--json").envelope()["result"]
    assert cli_startup["unit"] == "startup" and cli_startup["every"] is None
    assert cli_startup["register"]["tool"] == "startup-folder" and cli_startup["written"] is True
    assert cli_startup["register"]["path"].endswith("nf-port-watch-startup-cli.cmd")
    logon_cli = run_cli("dev", "plan-watch", "task", "--state", str(state), "--unit", "logon",
                        "--name", "nf-port-watch-logon-cli", "--write", "--json").envelope()["result"]
    assert logon_cli["unit"] == "logon" and logon_cli["every"] is None
    assert logon_cli["register"]["argv"][logon_cli["register"]["argv"].index("/SC") + 1] == "ONLOGON"
    removed = wv.remove_task(applied)
    assert removed["registered"] is False and removed["removed"] is True and removed["already_absent"] is False
    assert not target.exists()
    again = wv.remove_task(applied)
    assert again["already_absent"] is True
    try:
        wv.task_descriptor(str(state), unit="startup", name="nf-port-watch-bad", platform="posix")
        raise AssertionError("expected AppError")
    except AppError as exc:
        assert exc.code == "NF-E-003"
