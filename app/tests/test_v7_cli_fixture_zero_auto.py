"""Phase1 自动只读批次 C（5）：fixture root 种子下零参实跑成功且零写。"""
from __future__ import annotations
import hashlib, json, shutil, sys
from pathlib import Path
from conftest import REPO, run_cli
for _p in (str(REPO / "desktop" / "src"), str(REPO / "scripts"), str(REPO / "app" / "cli")):
    if _p not in sys.path: sys.path.insert(0, _p)
from core import py_ops, v7_cli_fixture_zero_auto as auto  # noqa: E402

def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}

def _seed(op: str, root: Path) -> dict:
    spec = auto.OPS[op]
    shutil.copytree(REPO / "app" / "fixtures" / spec["fixture"] / "root", root)
    return {"root": str(root)}

def test_fixture_zero_read_registry_contract() -> None:
    assert len(auto.OPS) == 5
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    import nf_tools
    for op in auto.OPS:
        e = by[op]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False, op
        assert e["annotations"]["readOnlyHint"] is True, op
        inp = e["input_schema"]
        assert inp["type"] == "object" and inp["additionalProperties"] is False and inp.get("x-schema-source") == "core-handler", op
        assert inp["required"] == ["root"] and inp["properties"]["root"]["type"] == "string", op
        assert nf_tools.PY_OPS[op] == "none" and py_ops.side_effects()[op] == "none" and py_ops.is_python_op(op), op

def test_fixture_zero_read_dev_run_seeded(tmp_path: Path) -> None:
    for op in sorted(auto.OPS):
        root = tmp_path / op.replace("-", "_")
        args = _seed(op, root)
        before = _tree(root)
        env = run_cli("--json", "dev", "run", "--op", op, "--input", json.dumps(args)).envelope()
        assert env["ok"] is True, (op, env)
        res = env["result"]
        assert res.get("schema") == auto.OPS[op]["schema"], (op, res.get("schema"))
        assert res == py_ops.run(op, args), op
        assert _tree(root) == before, op

def test_fixture_zero_read_mcp_and_nf_op_parity(tmp_path: Path) -> None:
    from core import mcp_ops
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=None)
    tools = {t["name"]: t for t in rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})["result"]["tools"]}
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    for op in sorted(auto.OPS):
        assert op in tools and tools[op]["inputSchema"] == by[op]["input_schema"], op
        root = tmp_path / op.replace("-", "_")
        args = _seed(op, root)
        before = _tree(root)
        direct = py_ops.run(op, args)
        resp = rt.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": op, "arguments": args}})
        assert "error" not in resp and resp["result"]["structuredContent"] == direct, (op, resp)
        resp2 = rt.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "nf_op", "arguments": {"op": op, "payload": args}}})
        assert "error" not in resp2, (op, resp2)
        sc = resp2["result"]["structuredContent"]
        assert sc["ok"] is True and sc["result"] == direct, op
        assert _tree(root) == before, op

def test_fixture_zero_read_views() -> None:
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    mt = {t["name"] for t in mcp["tools"]}
    matrix = json.loads((REPO / "app" / "capability-consistency-matrix.json").read_text(encoding="utf-8"))
    rows = {r["op"]: r for r in matrix["ops"]}
    idx = json.loads((REPO / "app" / "capability-index.json").read_text(encoding="utf-8"))
    idx_by = {o["name"]: o for o in idx["ops"]}
    pro_ops = set()
    for t in json.loads((REPO / "app" / "agent-tools.json").read_text(encoding="utf-8"))["pro"]:
        pro_ops.update(t.get("ops") or [])
    for op in auto.OPS:
        assert op in mt and op in idx_by and op in pro_ops, op
        assert rows[op]["side_effect"] == "none" and rows[op]["surfaces"]["cli"]["evidence"]["route"] == "python", op
        assert rows[op]["surfaces"]["mcp"]["status"] == "present" and rows[op]["surfaces"]["tui"]["status"] == "present", op
