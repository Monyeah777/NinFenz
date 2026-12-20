"""Phase2 V7 写能力垂直切片（4 个真实写 op）的门禁/执行/回读/真实 golden 测试。

覆盖：typed closed schema + fs_write + capability bucket + consent_required；
CLI dev run 的 --approve + NF_CAPABILITY_GRANT(cap-check) 门；MCP tools/call 的
params._meta.consent + grant/cap-check 门；参数 schema 校验；无副作用绕过（无 consent/
无 grant/错 grant/坏参数/nf_op 写拒绝都零写）；写后通过既有只读 op 回读 verify；
write-examples.json 的脱敏 golden 能在同一 fixture 种子上真实重放。
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import jsonschema
from conftest import REPO, run_cli

for _p in (str(REPO / "desktop" / "src"), str(REPO / "scripts"), str(REPO / "app" / "cli")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import py_ops  # noqa: E402

AT = "2026-12-19T06:10:00Z"
SCHEMAS = {
    "saved-view-create": "nf-saved-view-create/1",
    "saved-view-pin": "nf-view-pin-result/1",
    "cost-limit-raise": "nf-cost-raise/1",
    "watch-add": "nf-watch-create/1",
}


def _golden(op: str) -> dict:
    doc = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    return doc["examples"][op][0]


def _seed(op: str, root: Path) -> None:
    if op in ("saved-view-create", "saved-view-pin"):
        shutil.copytree(REPO / "app" / "fixtures" / "saved-views" / "root", root)
    elif op == "cost-limit-raise":
        shutil.copytree(REPO / "app" / "fixtures" / "cost_limit" / "root", root)
    elif op == "watch-add":
        (root / "inputs").mkdir(parents=True)
        (root / "inputs" / "brief.md").write_text("brief v1\n", encoding="utf-8")
    else:
        raise AssertionError(op)


def _subst(v, root: Path):
    if isinstance(v, str):
        return v.replace("$TMP/root", str(root))
    if isinstance(v, list):
        return [_subst(x, root) for x in v]
    if isinstance(v, dict):
        return {k: _subst(x, root) for k, x in v.items()}
    return v


def _norm(v, root: Path):
    variants = sorted({str(root), root.as_posix(), str(root).replace("\\", "/"), str(root).replace("/", "\\")}, key=len, reverse=True)
    def rec(x):
        if isinstance(x, str):
            out = x
            for var in variants:
                if var:
                    out = out.replace(var, "$TMP/root")
            return out
        if isinstance(x, list):
            return [rec(i) for i in x]
        if isinstance(x, dict):
            return {k: rec(v) for k, v in x.items()}
        return x
    return rec(v)


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _grant(tmp_path: Path, name: str = "grant.json", granted=("edit",)) -> Path:
    p = tmp_path / name
    p.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "p2-test",
                             "actor": {"kind": "human", "id": "tester"},
                             "granted": list(granted), "denied": []}), encoding="utf-8")
    return p


def _verify_state(op: str, root: Path, result: dict, args: dict) -> None:
    if op == "saved-view-create":
        lv = py_ops.run("saved-view-list", {"root": str(root)})
        assert any(v["name"] == args["name"] for v in lv["views"])
    elif op == "saved-view-pin":
        lv = py_ops.run("saved-view-list", {"root": str(root)})
        vid = next(v["id"] for v in lv["views"] if v["name"] == args["target"])
        sidebar = json.loads((root / "view-sidebar.json").read_text(encoding="utf-8"))
        assert vid in sidebar["pinned"] and vid in result["pinned"]
    elif op == "cost-limit-raise":
        v = py_ops.run("cost-limit-verify", {"root": str(root), "ref": args["ref"]})
        assert v["valid"] is True and v["ledger_digest"] == result["ledger_digest"]
        st = py_ops.run("cost-limit-status", {"root": str(root), "ref": args["ref"]})
        assert st["limits"]["order"]["tokens"] == args["order_tokens"]
    elif op == "watch-add":
        wl = py_ops.run("watch-list", {"root": str(root)})
        assert wl["total"] == 1 and any(w["id"] == args.get("watch_id") for w in wl["watches"])
    else:
        raise AssertionError(op)


def test_phase2_registry_contract_buckets_and_golden_shape() -> None:
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    import nf_tools
    for op in SCHEMAS:
        e = by[op]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and caps[op] == "edit", op
        assert e["consent_required"] is True and e["annotations"]["readOnlyHint"] is False, op
        assert e["annotations"]["idempotentHint"] is False, op
        assert e["input_schema"]["additionalProperties"] is False and e["input_schema"].get("x-schema-source") == "core-handler", op
        assert nf_tools.PY_OPS[op] == "fs_write" and py_ops.side_effects()[op] == "fs_write" and op in py_ops.names(), op
        assert e["examples"] and any("output" in ex and not ex["name"].endswith("-input-shape") for ex in e["examples"]), op
        g = _golden(op)
        assert "output" in g and g["input"].get("root") == "$TMP/root", op
        jsonschema.Draft202012Validator(e["input_schema"]).validate(g["input"])
        jsonschema.Draft202012Validator(e["output_schema"]).validate(g["output"])
    blob = json.dumps(json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8")), ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData", "mon_7"):
        assert leaked not in blob, leaked


def test_phase2_goldens_replay_as_real_writes(tmp_path: Path) -> None:
    for op, schema in SCHEMAS.items():
        root = tmp_path / op.replace("-", "_")
        _seed(op, root)
        args = _subst(copy.deepcopy(_golden(op)["input"]), root)
        res = py_ops.run(op, args)
        assert res["schema"] == schema, op
        assert _norm(res, root) == _golden(op)["output"], "golden 不能重放：" + op


def test_phase2_cli_dev_run_gate_and_verify(tmp_path: Path) -> None:
    grant = _grant(tmp_path)
    for op, schema in SCHEMAS.items():
        root = tmp_path / ("cli_" + op.replace("-", "_"))
        _seed(op, root)
        args = _subst(copy.deepcopy(_golden(op)["input"]), root)
        before = _tree(root)
        r0 = run_cli("--json", "dev", "run", "--op", op, "--input", json.dumps(args)).envelope()
        assert r0["ok"] is False and r0["error"]["code"] == "NF-E-003" and ("需要审批" in r0["error"]["message"] or "需要显式同意" in r0["error"]["message"]), (op, r0)
        assert _tree(root) == before, op
        r1 = run_cli("--json", "dev", "run", "--op", op, "--input", json.dumps(args), "--approve",
                     env={"NF_CAPABILITY_GRANT": ""}).envelope()
        assert r1["ok"] is False and r1["error"]["code"] == "NF-AUTH-001", (op, r1)
        assert _tree(root) == before, op
        r2 = run_cli("--json", "dev", "run", "--op", op, "--input", json.dumps(args), "--approve",
                     env={"NF_CAPABILITY_GRANT": str(grant)}).envelope()
        assert r2["ok"] is True and r2["result"]["schema"] == schema, (op, r2)
        _verify_state(op, root, r2["result"], args)


def test_phase2_mcp_consent_grant_schema_gate_and_success(tmp_path: Path, monkeypatch) -> None:
    from core import mcp_ingress as ing
    from core import mcp_ops
    policy = {"require_consent_for_effects": True}
    gate = ing.Ingress(policy, side_effects=dict(mcp_ops.SIDE_EFFECTS))
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)
    def call(name, args, meta=None):
        params = {"name": name, "arguments": args}
        if meta is not None:
            params["_meta"] = meta
        return rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    tools = {t["name"]: t for t in rt.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})["result"]["tools"]}
    for op in SCHEMAS:
        assert op in tools and tools[op]["inputSchema"] == by[op]["input_schema"], op
        assert tools[op]["annotations"]["readOnlyHint"] is False, op
    good = _grant(tmp_path, "good.json")
    wrong = _grant(tmp_path, "wrong.json", granted=("export",))
    for op, schema in SCHEMAS.items():
        root = tmp_path / ("mcp_" + op.replace("-", "_"))
        _seed(op, root)
        args = _subst(copy.deepcopy(_golden(op)["input"]), root)
        before = _tree(root)
        monkeypatch.delenv("NF_CAPABILITY_GRANT", raising=False)
        denied = call(op, args)
        assert "error" in denied and denied["error"]["code"] == -32602 and "consent" in denied["error"]["message"], (op, denied)
        assert _tree(root) == before, op
        no_grant = call(op, args, meta={"consent": True})
        assert "error" in no_grant and no_grant["error"]["code"] == -32602 and "NF-AUTH-001" in no_grant["error"]["message"], (op, no_grant)
        assert _tree(root) == before, op
        monkeypatch.setenv("NF_CAPABILITY_GRANT", str(wrong))
        wrong_grant = call(op, args, meta={"consent": True})
        assert "error" in wrong_grant and wrong_grant["error"]["code"] == -32602 and "NF-AUTH-" in wrong_grant["error"]["message"], (op, wrong_grant)
        assert _tree(root) == before, op
        monkeypatch.setenv("NF_CAPABILITY_GRANT", str(good))
        bad = dict(args); bad.pop("confirm")
        bad_resp = call(op, bad, meta={"consent": True})
        assert "error" in bad_resp and bad_resp["error"]["code"] == -32602, (op, bad_resp)
        assert _tree(root) == before, op
        ok = call(op, args, meta={"consent": True})
        assert "result" in ok, (op, ok)
        sc = ok["result"]["structuredContent"]
        assert sc["schema"] == schema, op
        _verify_state(op, root, sc, args)
        after = _tree(root)
        nop = call("nf_op", {"op": op, "payload": args})
        assert "error" in nop and nop["error"]["code"] == -32602 and "side_effect" in nop["error"]["message"], (op, nop)
        assert _tree(root) == after, op


def test_phase2_views_and_generator_checks_consistent() -> None:
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    assert mcp["registry_digest"] == reg["registry_digest"]
    mt = {t["name"]: t for t in mcp["tools"]}
    matrix = json.loads((REPO / "app" / "capability-consistency-matrix.json").read_text(encoding="utf-8"))
    rows = {r["op"]: r for r in matrix["ops"]}
    idx = json.loads((REPO / "app" / "capability-index.json").read_text(encoding="utf-8"))
    idx_by = {o["name"]: o for o in idx["ops"]}
    at = json.loads((REPO / "app" / "agent-tools.json").read_text(encoding="utf-8"))
    pro_ops = set()
    for t in at["pro"]:
        pro_ops.update(t.get("ops") or [])
    for op in SCHEMAS:
        assert op in mt and mt[op]["annotations"]["readOnlyHint"] is False and op in idx_by and op in pro_ops, op
        row = rows[op]
        assert row["side_effect"] == "fs_write", op
        assert row["surfaces"]["cli"]["status"] == "present" and row["surfaces"]["cli"]["evidence"]["route"] == "python", op
        assert row["surfaces"]["mcp"]["status"] == "present" and row["surfaces"]["tui"]["status"] == "present", op
    assert matrix["registry_digest"] == reg["registry_digest"] == idx["generated_from"]["registry"]["digest"]
    for script in ("nf_tools.py", "nf_capabilities.py", "agent_tools.py", "nf_capability_index.py", "nf_surface_matrix.py"):
        r = subprocess.run([sys.executable, "-X", "utf8", str(REPO / "scripts" / script), "--check"],
                           cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert r.returncode == 0, script + " --check 红：" + r.stdout[-800:] + r.stderr[-800:]
    r = subprocess.run([sys.executable, "-X", "utf8", str(REPO / "app" / "scripts" / "app_ops.py"), "--check"],
                       cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, "app_ops.py --check 红：" + r.stdout[-800:] + r.stderr[-800:]
