"""阶段9 通用多 required 自动发现：5 只读 + 3 写（golden/CLI/MCP gate/零写/回读）。"""
from __future__ import annotations
import hashlib, json, shutil, sys
from pathlib import Path
from conftest import REPO, run_cli
for _p in (str(REPO / "desktop" / "src"), str(REPO / "scripts"), str(REPO / "app" / "cli")):
    if _p not in sys.path: sys.path.insert(0, _p)
from core import py_ops, v7_cli_multi_auto as auto  # noqa: E402

def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}

def _seed(op: str, root: Path) -> dict:
    spec = auto.OPS[op]
    shutil.copytree(REPO / "app" / "fixtures" / spec["fixture"] / "root", root)
    args = {"root": str(root)}
    for a in spec["args"]: args[a["name"]] = a["value"]
    if spec["confirm"]: args["confirm"] = True
    return args

def _grant(tmp_path: Path, name="grant.json", granted=("edit",)) -> Path:
    p = tmp_path / name
    p.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "p9-test", "actor": {"kind": "human", "id": "tester"}, "granted": list(granted), "denied": []}), encoding="utf-8")
    return p

def test_multi_auto_registry_golden_contract() -> None:
    assert len(auto.OPS) == 9
    reads = [k for k, v in auto.OPS.items() if not v["write"]]
    writes = [k for k, v in auto.OPS.items() if v["write"]]
    assert len(reads) == 5 and len(writes) == 4
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    fx = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    import nf_tools, jsonschema
    for op, spec in auto.OPS.items():
        e = by[op]; inp = e["input_schema"]
        assert inp["type"] == "object" and inp["additionalProperties"] is False, op
        req = ["root"] + [a["name"] for a in spec["args"]] + (["confirm"] if spec["confirm"] else [])
        assert set(inp["required"]) == set(req), (op, inp["required"], req)
        for a in spec["args"]:
            assert inp["properties"][a["name"]]["type"] == ("integer" if a["type"] == "integer" else "string"), (op, a["name"])
        assert nf_tools.PY_OPS[op] == py_ops.side_effects()[op] and py_ops.is_python_op(op), op
        if spec["write"]:
            assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and caps[op] == "edit", op
            assert e["consent_required"] is True and e["annotations"]["readOnlyHint"] is False, op
            rows = fx["examples"].get(op)
            assert rows and rows[0]["input"]["root"] == "$TMP/root", op
            jsonschema.Draft202012Validator(e["input_schema"]).validate(rows[0]["input"])
            jsonschema.Draft202012Validator(e["output_schema"]).validate(rows[0]["output"])
        else:
            assert e["side_effect"] == "none" and e["capability"] is None, op
            assert e["consent_required"] is False and e["annotations"]["readOnlyHint"] is True, op

def test_multi_auto_read_zero_write_and_dev_mcp_parity(tmp_path: Path) -> None:
    from core import mcp_ops
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=None)
    volatile = {"compare-version-diff"}  # 输出含 created_at/id/digest；只校验 schema/零写
    for op, spec in auto.OPS.items():
        if spec["write"]: continue
        root = tmp_path / op.replace("-", "_")
        args = _seed(op, root); before = _tree(root)
        res = py_ops.run(op, args)
        assert res.get("schema") == spec["schema"], (op, res)
        assert _tree(root) == before, op
        env = run_cli("--json", "dev", "run", "--op", op, "--input", json.dumps(args)).envelope()
        if op in volatile:
            assert env["ok"] is True and env["result"].get("schema") == spec["schema"], (op, env)
        else:
            assert env["ok"] is True and env["result"] == res, (op, env)
        assert _tree(root) == before, op
        resp = rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": op, "arguments": args}})
        if op in volatile:
            assert "result" in resp and resp["result"]["structuredContent"].get("schema") == spec["schema"], (op, resp)
        else:
            assert "result" in resp and resp["result"]["structuredContent"] == res, (op, resp)
        assert _tree(root) == before, op

def test_multi_auto_write_cli_gate_and_state(tmp_path: Path) -> None:
    grant = _grant(tmp_path)
    for op, spec in auto.OPS.items():
        if not spec["write"]: continue
        root = tmp_path / ("cli_" + op.replace("-", "_"))
        args = _seed(op, root); before = _tree(root)
        r0 = run_cli("--json", "dev", "run", "--op", op, "--input", json.dumps(args)).envelope()
        assert r0["ok"] is False and r0["error"]["code"] == "NF-E-003", (op, r0)
        assert _tree(root) == before, op
        r1 = run_cli("--json", "dev", "run", "--op", op, "--input", json.dumps(args), "--approve", env={"NF_CAPABILITY_GRANT": ""}).envelope()
        assert r1["ok"] is False and r1["error"]["code"] == "NF-AUTH-001", (op, r1)
        assert _tree(root) == before, op
        if spec["confirm"]:
            nc = dict(args); nc["confirm"] = False
            rn = run_cli("--json", "dev", "run", "--op", op, "--input", json.dumps(nc), "--approve", env={"NF_CAPABILITY_GRANT": str(grant)}).envelope()
            assert rn["ok"] is False, (op, rn)
            assert _tree(root) == before, op
        r2 = run_cli("--json", "dev", "run", "--op", op, "--input", json.dumps(args), "--approve", env={"NF_CAPABILITY_GRANT": str(grant)}).envelope()
        assert r2["ok"] is True and r2["result"].get("schema") == spec["schema"], (op, r2)
        assert _tree(root) != before, op

def test_multi_auto_write_mcp_consent_grant_and_nf_op(tmp_path: Path, monkeypatch) -> None:
    from core import mcp_ingress as ing
    from core import mcp_ops
    gate = ing.Ingress({"require_consent_for_effects": True}, side_effects=dict(mcp_ops.SIDE_EFFECTS))
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)
    def call(name, args, meta=None):
        p = {"name": name, "arguments": args}
        if meta is not None: p["_meta"] = meta
        return rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": p})
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    good = _grant(tmp_path, "good.json"); wrong = _grant(tmp_path, "wrong.json", granted=("export",))
    for op, spec in auto.OPS.items():
        if not spec["write"]: continue
        assert op in by
        root = tmp_path / ("mcp_" + op.replace("-", "_"))
        args = _seed(op, root); before = _tree(root)
        monkeypatch.delenv("NF_CAPABILITY_GRANT", raising=False)
        denied = call(op, args)
        assert "error" in denied and denied["error"]["code"] == -32602 and "consent" in denied["error"]["message"], (op, denied)
        assert _tree(root) == before, op
        no_grant = call(op, args, meta={"consent": True})
        assert "error" in no_grant and "NF-AUTH-001" in no_grant["error"]["message"], (op, no_grant)
        assert _tree(root) == before, op
        monkeypatch.setenv("NF_CAPABILITY_GRANT", str(wrong))
        wg = call(op, args, meta={"consent": True})
        assert "error" in wg and wg["error"]["code"] == -32602 and "NF-AUTH-" in wg["error"]["message"], (op, wg)
        assert _tree(root) == before, op
        monkeypatch.setenv("NF_CAPABILITY_GRANT", str(good))
        bad = dict(args); bad.pop(spec["args"][0]["name"])
        bad_resp = call(op, bad, meta={"consent": True})
        assert "error" in bad_resp and bad_resp["error"]["code"] == -32602, (op, bad_resp)
        assert _tree(root) == before, op
        ok = call(op, args, meta={"consent": True})
        assert "result" in ok and ok["result"]["structuredContent"].get("schema") == spec["schema"], (op, ok)
        after = _tree(root); assert after != before, op
        nop = call("nf_op", {"op": op, "payload": args})
        assert "error" in nop and nop["error"]["code"] == -32602 and "side_effect" in nop["error"]["message"], (op, nop)
        assert _tree(root) == after, op
