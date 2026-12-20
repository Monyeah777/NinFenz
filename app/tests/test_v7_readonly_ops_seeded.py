"""Phase1 第五批：24 个需要种子/参数的 V7 只读 op 的真实执行与全链路测试。

覆盖 13 个剩余 V7 家族；种子只放进 pytest tmp_path（fixture copy / 真实 CLI 产生），
被测 op 自身全部只读（py_ops side_effect=none）；dev run / MCP generated tool / nf_op
与直接 py_ops.run 结果逐字段一致。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from conftest import REPO, run_cli

for _p in (str(REPO / "desktop" / "src"), str(REPO / "scripts"), str(REPO / "app" / "cli")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import py_ops  # noqa: E402

AT = "2026-12-18T00:00:00Z"
SCHEMAS = {
    "order-handoff-verify": "nf-order-handoff-verify/1",
    "order-timeline-show": "nf-order-timeline/1",
    "order-timeline-verify": "nf-order-timeline-verify/1",
    "debug-session-show": "nf-debug-session-show/1",
    "debug-session-verify": "nf-debug-session-verify/1",
    "tbd-draft-show": "nf-tbd-draft-show/1",
    "live-lint-rules": "nf-live-lint-rules/1",
    "live-lint-verify": "nf-live-lint-verify/1",
    "form-consistency-show": "nf-consistency-report/1",
    "form-consistency-receipts": "nf-consistency-receipts/1",
    "form-a11y-verify": "nf-a11y-verify/1",
    "export-checksum-list": "nf-export-checksum-list/1",
    "export-checksum-verify": "nf-export-checksum-verify/1",
    "cost-limit-status": "nf-cost-status/1",
    "cost-limit-verify": "nf-cost-verify/1",
    "inline-help-list": "nf-inline-help-list/1",
    "inline-help-verify": "nf-inline-help-verify/1",
    "drag-drop-list-windows": "nf-dnd-windows/1",
    "drag-drop-list-transfers": "nf-dnd-transfers/1",
    "drag-drop-verify": "nf-dnd-verify/1",
    "a11y-route-status": "nf-accessibility-route-status/1",
    "a11y-route-view": "nf-accessibility-route-view/1",
    "a11y-route-verify": "nf-accessibility-route-verify/1",
    "schema-gen-verify": "nf-schema-gen-verify/1",
}


def _registry() -> dict:
    return json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))


def _order_doc() -> dict:
    return {"schema": "nf-production-order/1", "id": "po_tl-demo", "revision": 1, "title": "时间线测试单",
            "state": "draft", "intent": "验证时间线",
            "inputs": [{"slot": "brief", "uri": "inputs/a.md", "digest": "a" * 64, "kind": "file"}],
            "recipe": {"id": "rcp_story", "version": "1.2.0", "digest": "c" * 64},
            "parameters": {"audience": "kids", "rounds": 2},
            "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
            "gates": [{"id": "preflight", "mode": "block"}], "tags": ["tl"], "runs": [], "release_digest": None,
            "created_at": AT, "updated_at": AT,
            "history": [{"at": AT, "actor": "user", "action": "created", "detail": "", "revision": 1}]}


def _seed(op: str, root: Path) -> dict:
    """为每个 op 独立的 tmp root 准备最小种子；返回真实调用参数（输入只读 op 的真实 CLI 面）。"""
    from nf_app import a11y_route, debug_session, tbd_draft  # noqa: F401
    root.mkdir(parents=True, exist_ok=True)
    if op == "order-handoff-verify":
        dst = root / "handoff.json"
        shutil.copyfile(REPO / "app" / "fixtures" / "order-handoff" / "valid" / "nf-order-handoff-released.json", dst)
        return {"root": str(root), "file_path": str(dst)}
    if op in ("order-timeline-show", "order-timeline-verify"):
        (root / "orders").mkdir()
        (root / "orders" / "po_tl-demo.json").write_text(json.dumps(_order_doc(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"root": str(root), "order_id": "po_tl-demo"}
    if op in ("debug-session-show", "debug-session-verify"):
        fx = REPO / "app" / "fixtures" / "debug-session" / "valid"
        (root / "orders").mkdir(); (root / "runs").mkdir(); (root / "artifacts").mkdir()
        shutil.copyfile(fx / "plan-debug-demo.json", root / "plan.json")
        (root / "orders" / "po-demo.json").write_bytes(b'{"id":"po-demo","state":"released"}\n')
        (root / "runs" / "run-demo.json").write_bytes(b'{"run_id":"run-demo","status":"completed"}\n')
        (root / "artifacts" / "result.md").write_bytes(b"# formal artifact sentinel\n")
        inputs = json.loads((fx / "inputs-demo.json").read_text(encoding="utf-8"))
        debug_session.start_session(root, root / "plan.json", inputs=inputs, session_id="dbg_demo_00000001", confirm=True)
        return {"root": str(root), "ref": "dbg_demo_00000001"}
    if op == "tbd-draft-show":
        shutil.copytree(REPO / "app" / "fixtures" / "tbd-draft" / "root", root, dirs_exist_ok=True)
        env = run_cli("--json", "tbd-draft", "--root", str(root), "create",
                      "--file", str(REPO / "app" / "fixtures" / "tbd-draft" / "create-partial.json"),
                      "--by", "alice", "--at", AT).envelope()
        assert env["ok"] is True, env
        return {"root": str(root), "target": env["result"]["draft_id"]}
    if op.startswith("live-lint-"):
        shutil.copytree(REPO / "app" / "fixtures" / "live-lint" / "root", root, dirs_exist_ok=True)
        return {"root": str(root)}
    if op.startswith("form-consistency-"):
        shutil.copytree(REPO / "app" / "fixtures" / "form_consistency" / "root", root, dirs_exist_ok=True)
        return {"root": str(root)}
    if op == "form-a11y-verify":
        (root / "forms").mkdir()
        docs = []
        for n in ("long.json", "card.json", "qa.json"):
            dst = root / "forms" / n
            shutil.copyfile(REPO / "app" / "fixtures" / "form_a11y" / "forms" / n, dst)
            docs.append(str(dst))
        report = root / "report.json"
        env = run_cli("--json", "form-a11y", "check", *docs, "--root", str(root), "--at", AT, "--out", str(report)).envelope()
        assert env["ok"] is True, env
        return {"root": str(root), "artifact_ref": str(report)}
    if op.startswith("export-checksum-"):
        shutil.copytree(REPO / "app" / "fixtures" / "export_checksum" / "root", root, dirs_exist_ok=True)
        return {"directory": str(root)}
    if op.startswith("cost-limit-"):
        shutil.copytree(REPO / "app" / "fixtures" / "cost_limit" / "root", root, dirs_exist_ok=True)
        ref = next((root / "cost-ledgers").glob("*.json")).stem
        return {"root": str(root), "ref": ref}
    if op.startswith("inline-help-"):
        return {}
    if op.startswith("drag-drop-"):
        env = run_cli("--json", "drag-drop", "init", "--from", str(REPO / "app" / "fixtures" / "drag_drop" / "workspace.json"),
                      "--root", str(root)).envelope()
        assert env["ok"] is True, env
        return {"root": str(root)}
    if op.startswith("a11y-route-"):
        a11y_route.init(root, at=AT)
        return {"root": str(root)}
    if op == "schema-gen-verify":
        proj = root / "proj"
        shutil.copytree(REPO / "app" / "fixtures" / "schema_gen" / "release_note", proj)
        return {"project": str(proj)}
    raise AssertionError("未覆盖种子：%s" % op)


def _mkroot(tmp_path: Path, op: str) -> tuple[Path, dict]:
    root = tmp_path / op.replace("-", "_")
    return root, _seed(op, root)


def test_batch5_registry_contract() -> None:
    reg = _registry()
    by = {e["name"]: e for e in reg["entries"]}
    import nf_tools
    for op in SCHEMAS:
        e = by[op]
        assert e["side_effect"] == "none" and e["capability"] is None, op
        assert e["consent_required"] is False and e["annotations"]["readOnlyHint"] is True, op
        assert nf_tools.PY_OPS[op] == "none" and op in py_ops.names() and py_ops.is_python_op(op), op
        inp = e["input_schema"]
        assert inp["type"] == "object" and inp["additionalProperties"] is False, op
        assert inp.get("x-schema-source") == "core-handler", op
        for p in inp["properties"].values():
            assert p.get("type") == "string" and p.get("minLength") == 1, (op, p)
        assert set(inp["required"]) <= set(inp["properties"]), op
        if op.startswith("inline-help-"):
            assert inp["required"] == [], op
        else:
            assert inp["required"], op
    assert by["inline-help-list"]["input_schema"]["required"] == []
    assert by["inline-help-verify"]["input_schema"]["required"] == []


def test_batch5_seeded_dev_run_parity(tmp_path: Path) -> None:
    for op, schema in SCHEMAS.items():
        root, args = _mkroot(tmp_path, op)
        env = run_cli("--json", "dev", "run", "--op", op, "--input", json.dumps(args)).envelope()
        assert env["ok"] is True, (op, env)
        assert env["result"]["schema"] == schema, (op, env["result"].get("schema"))
        assert env["result"] == py_ops.run(op, args), op
    # missing required argument hits typed schema before engine
    env = run_cli("--json", "dev", "run", "--op", "order-timeline-show",
                  "--input", json.dumps({"root": str(tmp_path)})).envelope()
    assert env["ok"] is False and env["exit"] == 2 and env["error"]["code"] == "NF-E-003"
    assert "/order_id" in env["error"]["message"]


def test_batch5_mcp_generated_and_nf_op_parity(tmp_path: Path) -> None:
    from core import mcp_ops
    reg = _registry()
    by = {e["name"]: e for e in reg["entries"]}
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=None)
    listed = rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    tools = {t["name"]: t for t in listed["result"]["tools"]}
    for op in SCHEMAS:
        assert op in tools, op
        assert tools[op]["inputSchema"] == by[op]["input_schema"], op
    for op in SCHEMAS:
        root, args = _mkroot(tmp_path, op)
        direct = py_ops.run(op, args)
        resp = rt.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": op, "arguments": args}})
        assert "error" not in resp, (op, resp)
        assert resp["result"]["structuredContent"] == direct, op
        resp2 = rt.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                           "params": {"name": "nf_op", "arguments": {"op": op, "payload": args}}})
        assert "error" not in resp2, (op, resp2)
        sc = resp2["result"]["structuredContent"]
        assert sc["ok"] is True and sc["result"] == direct, op


def test_batch5_views_and_generator_checks_consistent() -> None:
    reg = _registry()
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    assert mcp["registry_digest"] == reg["registry_digest"]
    mcp_names = {t["name"] for t in mcp["tools"]}
    matrix = json.loads((REPO / "app" / "capability-consistency-matrix.json").read_text(encoding="utf-8"))
    rows = {r["op"]: r for r in matrix["ops"]}
    idx = json.loads((REPO / "app" / "capability-index.json").read_text(encoding="utf-8"))
    idx_by = {o["name"]: o for o in idx["ops"]}
    at = json.loads((REPO / "app" / "agent-tools.json").read_text(encoding="utf-8"))
    pro_ops = set()
    for t in at["pro"]:
        pro_ops.update(t.get("ops") or [])
    for op in SCHEMAS:
        assert op in mcp_names and op in idx_by and op in pro_ops, op
        row = rows[op]
        assert row["kind"] == "read" and row["side_effect"] == "none", op
        assert row["surfaces"]["cli"]["status"] == "present", op
        assert row["surfaces"]["cli"]["evidence"]["route"] == "python", op
        assert row["surfaces"]["mcp"]["status"] == "present" and row["surfaces"]["tui"]["status"] == "present", op
    assert matrix["registry_digest"] == reg["registry_digest"] == idx["generated_from"]["registry"]["digest"]
    for script in ("nf_tools.py", "nf_capabilities.py", "agent_tools.py", "nf_capability_index.py", "nf_surface_matrix.py"):
        r = subprocess.run([sys.executable, "-X", "utf8", str(REPO / "scripts" / script), "--check"],
                           cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert r.returncode == 0, script + " --check 红：" + r.stdout[-800:] + r.stderr[-800:]
    r = subprocess.run([sys.executable, "-X", "utf8", str(REPO / "app" / "scripts" / "app_ops.py"), "--check"],
                       cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, "app_ops.py --check 红：" + r.stdout[-800:] + r.stderr[-800:]
