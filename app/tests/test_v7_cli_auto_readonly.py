"""Phase1 自动化只读批次（64）：CLI parser 发现 → 空 root 实跑成功零写 → dev/MCP/nf_op parity。

这些 op 的 schema 当前是默认参数面（root required string，closed）；路由由
`v7_cli_readonly_auto.run_op` 真正调用 `nf_app.cli.main --json <family> --root <tmp> <verb>`。
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from conftest import REPO, run_cli

for _p in (str(REPO / "desktop" / "src"), str(REPO / "scripts"), str(REPO / "app" / "cli")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import py_ops, v7_cli_readonly_auto as auto  # noqa: E402

#: 这两个只读 op 的输出含当前时间（verified_at / as_of + 相关 digest）；跨秒调用值会变，只校验真实成功与 schema。
VOLATILE = {"data-source-verify", "memory-context"}


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_auto_readonly_registry_contract() -> None:
    names = sorted(auto.OPS)
    assert len(names) == 64
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    import nf_tools
    for op in names:
        e = by[op]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False, op
        assert e["annotations"]["readOnlyHint"] is True, op
        inp = e["input_schema"]
        assert inp["type"] == "object" and inp["additionalProperties"] is False, op
        assert inp.get("x-schema-source") == "core-handler", op
        assert inp["required"] == ["root"] and inp["properties"]["root"]["type"] == "string", op
        assert nf_tools.PY_OPS[op] == "none" and py_ops.side_effects()[op] == "none", op
        assert py_ops.is_python_op(op), op


def test_auto_readonly_dev_run_real_call_no_write(tmp_path: Path) -> None:
    for op in sorted(auto.OPS):
        root = tmp_path / ("dev_" + op.replace("-", "_"))
        root.mkdir()
        env = run_cli("--json", "dev", "run", "--op", op, "--input", json.dumps({"root": str(root)})).envelope()
        assert env["ok"] is True, (op, env)
        res = env["result"]
        assert isinstance(res.get("schema"), str) and res["schema"].startswith("nf-"), (op, res)
        if op not in VOLATILE:
            assert res == py_ops.run(op, {"root": str(root)}), op
        else:
            assert py_ops.run(op, {"root": str(root)}).get("schema") == res["schema"], op
        assert _tree(root) == {}, op


def test_auto_readonly_mcp_and_nf_op_parity(tmp_path: Path) -> None:
    from core import mcp_ops
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=None)
    listed = rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    tools = {t["name"]: t for t in listed["result"]["tools"]}
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    for op in sorted(auto.OPS):
        assert op in tools and tools[op]["inputSchema"] == by[op]["input_schema"], op
        root = tmp_path / ("mcp_" + op.replace("-", "_"))
        root.mkdir()
        direct = py_ops.run(op, {"root": str(root)})
        resp = rt.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": op, "arguments": {"root": str(root)}}})
        assert "error" not in resp, (op, resp)
        sc0 = resp["result"]["structuredContent"]
        if op not in VOLATILE:
            assert sc0 == direct, op
        else:
            assert sc0.get("schema") == direct.get("schema"), op
        resp2 = rt.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                           "params": {"name": "nf_op", "arguments": {"op": op, "payload": {"root": str(root)}}}})
        assert "error" not in resp2, (op, resp2)
        sc = resp2["result"]["structuredContent"]
        assert sc["ok"] is True, op
        if op not in VOLATILE:
            assert sc["result"] == direct, op
        else:
            assert sc["result"].get("schema") == direct.get("schema"), op
        assert _tree(root) == {}, op


def test_auto_readonly_views_and_generator_checks_consistent() -> None:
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
