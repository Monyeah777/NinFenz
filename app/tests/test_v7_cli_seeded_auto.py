"""Phase1 自动化只读批次 B（51）+ B2（12）：fixture 种子 + one-required 实跑成功零写的子命令。

元数据来自 `.nf-logs` 的自动发现（见 2026-12-20_PHASE1_AUTO_READONLY_64.md 方法）；
每个 op 的 handler 真调 `nf_app.cli.main --json <family> --root <tmp> <verb> <required>`。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

from conftest import REPO, run_cli

for _p in (str(REPO / "desktop" / "src"), str(REPO / "scripts"), str(REPO / "app" / "cli")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import py_ops, v7_cli_seeded_auto as auto  # noqa: E402

#: 输出带当前时间/id 的只读 op（金标不逐字段钉时间）。
VOLATILE = {"evidence-snapshot-compare"}


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _seed(op: str, root: Path) -> dict:
    spec = auto.OPS[op]
    shutil.copytree(REPO / "app" / "fixtures" / spec["fixture"] / "root", root)
    return {"root": str(root), spec["arg"]: spec["value"]}


def test_seeded_auto_registry_contract() -> None:
    assert len(auto.OPS) == 63
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    import nf_tools
    for op, spec in auto.OPS.items():
        e = by[op]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False, op
        assert e["annotations"]["readOnlyHint"] is True, op
        inp = e["input_schema"]
        assert inp["type"] == "object" and inp["additionalProperties"] is False, op
        assert inp.get("x-schema-source") == "core-handler", op
        assert set(inp["required"]) == {"root", spec["arg"]}, op
        assert inp["properties"]["root"]["type"] == "string" and inp["properties"][spec["arg"]]["type"] == "string", op
        assert nf_tools.PY_OPS[op] == "none" and py_ops.side_effects()[op] == "none" and py_ops.is_python_op(op), op


def test_seeded_auto_dev_run_real_call_no_write(tmp_path: Path) -> None:
    for op in sorted(auto.OPS):
        root = tmp_path / op.replace("-", "_")
        args = _seed(op, root)
        before = _tree(root)
        env = run_cli("--json", "dev", "run", "--op", op, "--input", json.dumps(args)).envelope()
        assert env["ok"] is True, (op, env)
        res = env["result"]
        assert res.get("schema") == auto.OPS[op]["schema"], (op, res.get("schema"))
        direct = py_ops.run(op, args)
        if op not in VOLATILE:
            assert res == direct, op
        else:
            assert direct.get("schema") == res["schema"], op
        assert _tree(root) == before, op


def test_seeded_auto_mcp_and_nf_op_parity(tmp_path: Path) -> None:
    from core import mcp_ops
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=None)
    listed = rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    tools = {t["name"]: t for t in listed["result"]["tools"]}
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    for op, spec in sorted(auto.OPS.items()):
        assert op in tools and tools[op]["inputSchema"] == by[op]["input_schema"], op
        root = tmp_path / op.replace("-", "_")
        args = _seed(op, root)
        before = _tree(root)
        direct = py_ops.run(op, args)
        resp = rt.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": op, "arguments": args}})
        assert "error" not in resp, (op, resp)
        sc0 = resp["result"]["structuredContent"]
        if op not in VOLATILE:
            assert sc0 == direct, op
        else:
            assert sc0.get("schema") == direct.get("schema"), op
        resp2 = rt.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                           "params": {"name": "nf_op", "arguments": {"op": op, "payload": args}}})
        assert "error" not in resp2, (op, resp2)
        sc = resp2["result"]["structuredContent"]
        assert sc["ok"] is True, op
        if op not in VOLATILE:
            assert sc["result"] == direct, op
        else:
            assert sc["result"].get("schema") == direct.get("schema"), op
        assert _tree(root) == before, op


def test_seeded_auto_views_and_generator_checks_consistent() -> None:
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    mt = {t["name"] for t in mcp["tools"]}
    matrix = json.loads((REPO / "app" / "capability-consistency-matrix.json").read_text(encoding="utf-8"))
    rows = {r["op"]: r for r in matrix["ops"]}
    idx = json.loads((REPO / "app" / "capability-index.json").read_text(encoding="utf-8"))
    idx_by = {o["name"]: o for o in idx["ops"]}
    at = json.loads((REPO / "app" / "agent-tools.json").read_text(encoding="utf-8"))
    pro_ops = set()
    for t in at["pro"]:
        pro_ops.update(t.get("ops") or [])
    for op in auto.OPS:
        assert op in mt and op in idx_by and op in pro_ops, op
        row = rows[op]
        assert row["side_effect"] == "none" and row["kind"] == "read", op
        assert row["surfaces"]["cli"]["status"] == "present" and row["surfaces"]["cli"]["evidence"]["route"] == "python", op
        assert row["surfaces"]["mcp"]["status"] == "present" and row["surfaces"]["tui"]["status"] == "present", op
    assert matrix["registry_digest"] == reg["registry_digest"] == idx["generated_from"]["registry"]["digest"]
