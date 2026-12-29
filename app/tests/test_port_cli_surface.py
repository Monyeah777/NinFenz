"""Real CLI surface smoke: read port ops execute; ledger write ops stay behind consent."""
from __future__ import annotations

import json
from conftest import run_cli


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
