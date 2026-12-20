"""Phase1 V7 只读能力注册 + 真实可执行垂直切片（76 op / 73 家族）。

锁定：typed-closed schema 入 registry；PY_OPS side_effect=none；nf dev run / MCP generated
tool / nf_op 三入口均走同一 core.py_ops → V7 引擎函数（返回结构一致、不是 echo）；
生成器 --check 连贯，views 同步。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import REPO, run_cli

for _p in (str(REPO / "desktop" / "src"), str(REPO / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import py_ops  # noqa: E402

SLICE = {
    "production-template-list": "nf-production-template-list/1",
    "production-series-list": "nf-production-series-list/1",
    "order-batch-list": "nf-order-batch-list/1",
    "order-branch-list": "nf-order-branch-list/1",
    "delivery-receipt-list": "nf-delivery-receipt-list/1",
    "delivery-spec-list": "nf-delivery-spec-list/1",
    "plugin-debug-capabilities": "nf-plugin-debug-capabilities/1",
    "plugin-debug-sessions": "nf-plugin-debug-sessions/1",
}

#: Phase1 第二批（20 个 root-only V7 只读 list op / 20 家族）。
SLICE2 = {
    "multiform-export-list": "nf-multiform-export-list/1",
    "failure-diagnose-list": "nf-failure-diagnosis-list/1",
    "human-log-list": "nf-human-log-list/1",
    "verify-only-list": "nf-verify-only-list/1",
    "build-receipt-list": "nf-build-receipt-list/1",
    "saved-view-list": "nf-saved-view-list/1",
    "task-thread-list": "nf-task-thread-list/1",
    "undo-tree-list": "nf-undo-tree-list/1",
    "workspace-layout-list": "nf-workspace-layout-list/1",
    "source-coloring-list": "nf-source-coloring-list/1",
    "context-budget-list": "nf-context-budget-list/1",
    "handoff-list": "nf-handoff-list/1",
    "permission-list": "nf-permission-list/1",
    "provider-trial-list": "nf-provider-trial-list/1",
    "clarification-box-list": "nf-clarification-box-list/1",
    "ai-task-board-list": "nf-ai-task-board-list/1",
    "assembly-report-list": "nf-assembly-report-list/1",
    "preservation-archive-list": "nf-preservation-list/1",
    "release-note-list": "nf-release-note-list/1",
    "evidence-snapshot-list": "nf-evidence-list/1",
}

#: Phase1 第三批（24 个 root-only V7 只读 list op）。
SLICE3 = {
    "recipe-pack-list": "nf-recipe-pack-list/1",
    "review-pack-list": "nf-review-list/1",
    "style-pack-list": "nf-style-pack-list/1",
    "data-source-list": "nf-data-source-list/1",
    "slot-candidates-list": "nf-slot-candidate-list/1",
    "version-matrix-list": "nf-version-matrix-list/1",
    "fact-conflict-list": "nf-fact-conflict-list/1",
    "recipe-composition-list": "nf-recipe-composition-list/1",
    "recipe-variant-list": "nf-recipe-variant-list/1",
    "conditional-route-list": "nf-conditional-route-list/1",
    "repair-list": "nf-repair-list/1",
    "recipe-change-impact-list": "nf-recipe-change-impact-list/1",
    "run-replay-list": "nf-run-replay-list/1",
    "recipe-standoff-list": "nf-recipe-standoff-list/1",
    "param-snippet-list": "nf-param-snippet-list/1",
    "shared-block-list": "nf-shared-block-list/1",
    "content-branch-list": "nf-content-branch-list/1",
    "outline-list": "nf-outline-list/1",
    "duplicate-list": "nf-duplicate-list/1",
    "order-merge-list": "nf-order-merge-list/1",
    "order-freeze-list": "nf-order-freeze-list/1",
    "watch-list": "nf-watch-list/1",
    "i18n-list": "nf-i18n-list/1",
    "change-set-list": "nf-change-set-list/1",
}

#: Phase1 第四批（24 个只读 op：21 root-only + 3 无 root 参数；覆盖 22 个新家族）。
SLICE4 = {
    "refactor-list": "nf-refactor-list/1",
    "term-change-list": "nf-term-change-list/1",
    "length-variant-list": "nf-length-variant-list/1",
    "multiform-list": "nf-multiform-list/1",
    "repro-failure-list": "nf-repro-failure-list/1",
    "compare-version-list": "nf-compare-list/1",
    "action-chain-list": "nf-action-chain-list/1",
    "ai-retry-list": "nf-retry-list/1",
    "collab-edit-list": "nf-collab-edit-list/1",
    "session-snapshot-list": "nf-session-snapshot-list/1",
    "side-by-side-list": "nf-side-by-side-list/1",
    "window-object-list": "nf-window-object-list/1",
    "plugin-lifecycle-list": "nf-plugin-lifecycle-list/1",
    "memory-list": "nf-project-memory-list/1",
    "extension-source-list": "nf-extension-source-result/1",
    "extension-source-list-updates": "nf-extension-update-list/1",
    "slot-template-list": "nf-slot-task-template-list/1",
    "form-pack-list": "nf-form-pack-library/1",
    "domain-scaffold-links": "nf-domain-scaffold-links/1",
    "domain-scaffold-templates": "nf-domain-scaffold-templates/1",
    "context-action-bar-list": "nf-context-action-bar-list/1",
    "card-writeback-verify": "nf-writeback-verify/1",
    "work-mode-modes": "nf-work-mode-modes/1",
    "adapter-matrix-list": "nf-adapter-matrix-list/1",
}
#: 无 root 参数（schema required=[]；NO_ROOT 也含第一批 plugin-debug-capabilities）。
NO_ROOT = {"plugin-debug-capabilities", "work-mode-modes", "adapter-matrix-list", "domain-scaffold-templates"}
ALL = {**SLICE, **SLICE2, **SLICE3, **SLICE4}


def _registry() -> dict:
    return json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))


def _req(name: str, root: Path) -> dict:
    return {} if name in NO_ROOT else {"root": str(root)}


def test_slice_entries_are_typed_closed_readonly_and_manifested(tmp_path: Path) -> None:
    reg = _registry()
    by = {e["name"]: e for e in reg["entries"]}
    import nf_tools
    for name in ALL:
        e = by[name]
        assert e["side_effect"] == "none" and e["capability"] is None
        assert e["consent_required"] is False and e["annotations"]["readOnlyHint"] is True
        assert e["annotations"]["destructiveHint"] is False and e["annotations"]["openWorldHint"] is False
        inp = e["input_schema"]
        assert inp["type"] == "object" and inp["additionalProperties"] is False
        assert inp.get("x-schema-source") == "core-handler"
        props = inp["properties"]
        assert props, name
        for prop in props.values():
            assert prop.get("type") or prop.get("enum"), (name, prop)
        assert set(inp["required"]) <= set(props)
        assert nf_tools.PY_OPS[name] == "none"
        assert name in py_ops.names() and py_ops.is_python_op(name)
    # plugin-debug-capabilities 只读静态清单 → root 可选；其余需数据根
    for name in ALL:
        req = by[name]["input_schema"]["required"]
        assert req == ([] if name in NO_ROOT else ["root"]), (name, req)


def test_dev_run_executes_real_v7_engine_result_parity(tmp_path: Path) -> None:
    for name, schema in ALL.items():
        req = _req(name, tmp_path)
        env = run_cli("--json", "dev", "run", "--op", name, "--input", json.dumps(req)).envelope()
        assert env["ok"] is True, (name, env)
        assert env["result"]["schema"] == schema
        assert env["result"] == py_ops.run(name, req), name
    # schema 在 handler 之前拦：缺必填根 / 非法 enum
    missing = run_cli("--json", "dev", "run", "--op", "production-template-list", "--input", "{}").envelope()
    assert missing["ok"] is False and missing["exit"] == 2 and missing["error"]["code"] == "NF-E-003"
    assert "/root" in missing["error"]["message"]
    bad_enum = run_cli("--json", "dev", "run", "--op", "order-branch-list",
                       "--input", json.dumps({"root": str(tmp_path), "state": "bogus"})).envelope()
    assert bad_enum["ok"] is False and bad_enum["exit"] == 2 and "/state" in bad_enum["error"]["message"]
    # 业务错误经 PyOpError（nv_app AppError）保留 code/exit
    with pytest.raises(py_ops.PyOpError) as ei:
        py_ops.run("order-branch-list", {"root": str(tmp_path), "state": "bogus"})
    assert ei.value.code == "NF-OBR-010" and ei.value.exit_code == 1


def test_mcp_generated_tools_and_nf_op_call_same_python_router(tmp_path: Path) -> None:
    from core import mcp_ops
    reg = _registry()
    by = {e["name"]: e for e in reg["entries"]}
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=None)
    listed = rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    tools = {t["name"]: t for t in listed["result"]["tools"]}
    for name in ALL:
        assert name in tools, name
        assert tools[name]["inputSchema"] == by[name]["input_schema"]
        assert tools[name]["registry_digest"] == reg["registry_digest"]
    for name in ALL:
        req = _req(name, tmp_path)
        direct = py_ops.run(name, req)
        resp = rt.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": name, "arguments": req}})
        assert "error" not in resp, (name, resp)
        assert resp["result"]["structuredContent"] == direct, name
        # 通用只读入口 nf_op 同一路由/同一结果
        resp2 = rt.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                           "params": {"name": "nf_op", "arguments": {"op": name, "payload": req}}})
        assert "error" not in resp2, (name, resp2)
        sc = resp2["result"]["structuredContent"]
        assert sc["ok"] is True and sc["result"] == direct, name


def test_generated_views_and_generator_checks_are_consistent() -> None:
    reg = _registry()
    for script in ("nf_tools.py", "nf_capabilities.py", "agent_tools.py",
                   "nf_capability_index.py", "nf_surface_matrix.py"):
        r = subprocess.run([sys.executable, "-X", "utf8", str(REPO / "scripts" / script), "--check"],
                           cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert r.returncode == 0, script + " --check 红：" + r.stdout[-800:] + r.stderr[-800:]
    # app-facing op allowlist 也由 nf-tools 派生（V6-17 等发现的新派生面）
    r = subprocess.run([sys.executable, "-X", "utf8", str(REPO / "app" / "scripts" / "app_ops.py"), "--check"],
                       cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, "app_ops.py --check 红：" + r.stdout[-800:] + r.stderr[-800:]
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
    for name in ALL:
        assert name in mcp_names and name in idx_by and name in pro_ops
        row = rows[name]
        assert row["kind"] == "read" and row["side_effect"] == "none"
        assert row["surfaces"]["cli"]["status"] == "present"
        assert row["surfaces"]["cli"]["evidence"]["route"] == "python"
        assert row["surfaces"]["mcp"]["status"] == "present"
        assert row["surfaces"]["tui"]["status"] == "present"
    assert matrix["registry_digest"] == reg["registry_digest"] == idx["generated_from"]["registry"]["digest"]
