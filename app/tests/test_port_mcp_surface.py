"""Real nf serve --ops MCP process smoke for newly registered port/template ops."""
from __future__ import annotations
import json, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NF = ROOT / "scripts" / "nf.py"


def _serve(frames):
    payload = "\n".join(json.dumps(f, ensure_ascii=False) for f in frames) + "\n"
    p = subprocess.run([sys.executable, str(NF), "serve", "--ops"], cwd=ROOT, input=payload.encode("utf-8"), capture_output=True, timeout=300)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[:800]
    lines = [ln for ln in p.stdout.decode("utf-8", "replace").splitlines() if ln.strip()]
    msgs = [json.loads(ln) for ln in lines]
    return {m.get("id"): m for m in msgs}


def _init(mid=1):
    return {"jsonrpc":"2.0","id":mid,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"port-smoke","version":"0"}}}


def test_live_mcp_process_lists_and_calls_port_route():
    by = _serve([_init(), {"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}, {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"port-route","arguments":{"requirements":[{"contract":"nf.op.assemble.out@1","allow_write":True,"available":["nf.op.assemble.in@1"]}]}}}])
    names = {t["name"] for t in by[2]["result"]["tools"]}
    assert {"port-route","port-plan","template-port-plan","template-port-requirements"}.issubset(names)
    got = by[3]; assert "error" not in got, got
    sc = got["result"]["structuredContent"]
    assert sc["routable"] is True and sc["requirements"][0]["chosen"]["provider_id"] == "core_op:assemble"


def test_live_mcp_process_calls_template_port_plan():
    t = json.loads((ROOT / "app/fixtures/production-template/valid/nf-production-template.json").read_text(encoding="utf-8"))
    t["slots"][0]["contract"] = "nf.asset.text@1"
    provider = {"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":"a"*64,"provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],"availability":"available","side_effect":"read","consent_required":False}
    by = _serve([_init(), {"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"template-port-plan","arguments":{"template":t,"providers":[provider]}}}])
    got = by[2]; assert "error" not in got, got
    sc = got["result"]["structuredContent"]
    assert sc["routable"] is True and sc["plans"][0]["plan"]["steps"][0]["provider_id"] == "asset:a_text"


def test_live_mcp_process_calls_order_port_plan():
    order = json.loads((ROOT / "app/fixtures/schema/valid/nf-production-order/basic.json").read_text(encoding="utf-8"))
    order["inputs"][0]["contract"] = "nf.asset.text@1"
    provider = {"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":"a"*64,"provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],"availability":"available","side_effect":"read","consent_required":False}
    by = _serve([_init(), {"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"order-port-plan","arguments":{"order":order,"providers":[provider]}}}])
    got = by[2]; assert "error" not in got, got
    sc = got["result"]["structuredContent"]
    assert sc["routable"] is True and sc["legacy"] is False
    assert sc["plans"][0]["plan"]["steps"][0]["provider_id"] == "asset:a_text"


def test_live_mcp_process_calls_order_batch_port_plan():
    order = json.loads((ROOT / "app/fixtures/schema/valid/nf-production-order/basic.json").read_text(encoding="utf-8"))
    order["inputs"][0]["contract"] = "nf.asset.text@1"
    batch = {"schema": "nf-order-batch/1", "id": "ob_mcp-0001",
             "rows": [{"row": 1, "key": "A", "status": "succeeded", "order_id": order["id"]}]}
    provider = {"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":"a"*64,
                "provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],
                "availability":"available","side_effect":"read","consent_required":False}
    by = _serve([_init(), {"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"order-batch-port-plan","arguments":{"batch":batch,"orders":[order],"providers":[provider]}}}])
    got = by[2]; assert "error" not in got, got
    sc = got["result"]["structuredContent"]
    assert sc["routable"] is True and sc["summary"]["planned"] == 1
    assert sc["rows"][0]["route_plan"]["plans"][0]["plan"]["steps"][0]["provider_id"] == "asset:a_text"


def test_live_mcp_process_calls_port_plan_stale():
    t = json.loads((ROOT / "app/fixtures/production-template/valid/nf-production-template.json").read_text(encoding="utf-8"))
    t["slots"][0]["contract"] = "nf.asset.text@1"
    def prov(digest):
        return {"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":digest*64,
                "provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],
                "availability":"available","side_effect":"read","consent_required":False}
    first = _serve([_init(), {"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"template-port-plan","arguments":{"template":t,"providers":[prov("a")]}}}])
    old = first[2]["result"]["structuredContent"]
    by = _serve([_init(), {"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"port-plan-stale","arguments":{"previous":old,"template":t,"providers":[prov("b")]}}}])
    got = by[2]; assert "error" not in got, got
    sc = got["result"]["structuredContent"]
    assert sc["stale"] is True and sc["plan_schema"] == "nf-template-route-plan/1"
    assert "slot:brief" in sc["stale_branches"]
