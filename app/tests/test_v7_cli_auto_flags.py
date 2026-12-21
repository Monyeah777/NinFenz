"""Phase1 auto read-only optional flags：argparse→typed schema/argv 映射 + 实调样本/未知字段拒绝。"""
from __future__ import annotations
import copy, json, shutil, sys
from pathlib import Path
from conftest import REPO, run_cli
for _p in (str(REPO / "desktop" / "src"), str(REPO / "scripts"), str(REPO / "app" / "cli")):
    if _p not in sys.path: sys.path.insert(0, _p)
from core import py_ops, v7_cli_auto_flags as flags, v7_cli_readonly_auto as a, v7_cli_seeded_auto as b  # noqa: E402

def _core_schema(schema: dict) -> dict:
    return {k: v for k, v in schema.items() if k not in ('description', 'x-schema-source')}


def _sample(prop: dict):
    if "enum" in prop:
        return prop["enum"][0]
    t = prop.get("type")
    if t == "boolean": return True
    if t == "integer": return 7
    if t == "array": return ["x"]
    return "x"

def test_optional_flag_metadata_schema_contract_and_exclusions() -> None:
    assert len(flags.OPS) == 127
    assert sum(len(x["options"]) for x in flags.OPS.values()) == 125
    assert sum(1 for x in flags.OPS.values() if x["options"]) == 77
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    for op, doc in flags.OPS.items():
        schema = doc["schema"]
        assert schema["additionalProperties"] is False, op
        base_req = {"root"} if op in a.OPS else {"root", b.OPS[op]["arg"]} if op in b.OPS else None
        assert base_req is not None and set(schema["required"]) == base_req, op
        assert _core_schema(by[op]["input_schema"]) == schema, op
        for o in doc["options"]:
            assert "skip" not in o
            assert o["dest"] in schema["properties"] and o["dest"] not in schema["required"], (op, o["dest"])
    # 危险写 flags 不暴露（避免只读 op 被变写）
    assert "save" not in flags.SCHEMAS["evidence-snapshot-compare"]["properties"]
    assert "copy" not in flags.SCHEMAS["human-log-show"]["properties"]
    assert "out" not in flags.SCHEMAS["build-receipt-render"]["properties"]
    for op in ("change-set-verify", "release-note-verify", "plugin-debug-verify"):
        assert "export" not in flags.SCHEMAS[op]["properties"], op
    # 代表性 inferred types/choices/defaults
    live = flags.SCHEMAS["live-lint-check"]["properties"]
    assert live["limit"] == {"type": "integer", "default": 3} and live["show_all"]["type"] == "boolean"
    assert flags.SCHEMAS["watch-events"]["properties"]["kind"]["enum"] == ["input_file", "template", "dataset", "order_param"]
    assert flags.SCHEMAS["source-coloring-show"]["properties"]["color"]["enum"] == ["on", "off"]
    hl = flags.SCHEMAS["human-log-show"]["properties"]
    assert hl["kind"] == {"type": "array", "items": {"type": "string"}} and hl["limit"]["type"] == "integer" and "copy" not in hl
    assert flags.SCHEMAS["context-action-bar-verify"]["properties"]["bar_file"]["type"] == "string"

def test_optional_flag_argv_mapping_all_options_synthetically() -> None:
    for op, doc in flags.OPS.items():
        for o in doc["options"]:
            prop = doc["schema"]["properties"][o["dest"]]
            val = _sample(prop)
            req = {o["dest"]: val}
            argv = flags.add_args(op, ["base"], req)
            flag = o["flag"]
            if prop["type"] == "boolean":
                assert (flag in argv) is bool(val), (op, flag, argv)
            elif prop["type"] == "array":
                assert flag + "=x" in argv, (op, flag, argv)
            else:
                assert (flag + "=" + str(val)) in argv, (op, flag, argv)
    # 不注入未知 flag / 不改默认 argv
    assert flags.add_args("live-lint-check", ["base"], {}) == ["base"]
    assert flags.option_keys("evidence-snapshot-compare").isdisjoint({"save"})

def test_optional_flags_real_call_samples(tmp_path: Path) -> None:
    cases = [
        ("live-lint-check", "live-lint", "login", {"limit": 1, "show_all": True}),
        ("watch-events", None, None, {"kind": "input_file"}),
        ("source-coloring-show", "source_coloring", "scl_6d4ee2c061889941", {"color": "off"}),
        ("human-log-show", "human-log", "po_humanlog-demo", {"limit": 1, "expand": True}),
        ("change-set-search", "change_set", "change-set/sets/chs_110c1e1f1fd127aa.json", {"category": "feat", "kind": "added"}),
        ("workspace-layout-resolve", None, None, {"viewport": "1280x720"}),
        ("plugin-debug-verify", None, None, {"all": True}),
    ]
    for op, fx, argval, extra in cases:
        root = tmp_path / op.replace("-", "_")
        if fx:
            shutil.copytree(REPO / "app" / "fixtures" / fx / "root", root)
        else:
            root.mkdir()
        args = {"root": str(root)}
        args.update(extra)
        if argval is not None:
            args[b.OPS[op]["arg"]] = argval
        res = py_ops.run(op, args)
        assert isinstance(res.get("schema"), str) and res["schema"].startswith("nf-"), (op, res)
    # 未知 optional key 被 schema/argv 双拒
    import pytest
    with pytest.raises(ValueError):
        py_ops.run("watch-events", {"root": str(tmp_path / "nope"), "bogus": 1})
    bad = run_cli("--json", "dev", "run", "--op", "watch-events", "--input", json.dumps({"root": str(tmp_path), "bogus": 1})).envelope()
    assert bad["ok"] is False and bad["error"]["code"] == "NF-E-003"

def test_optional_flags_dev_run_and_mcp_share_schema(tmp_path: Path) -> None:
    root = tmp_path / "live"
    shutil.copytree(REPO / "app" / "fixtures" / "live-lint" / "root", root)
    before = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    args = {"root": str(root), "doc": "login", "limit": 1, "show_all": True}
    env = run_cli("--json", "dev", "run", "--op", "live-lint-check", "--input", json.dumps(args)).envelope()
    assert env["ok"] is True and env["result"] == py_ops.run("live-lint-check", args)
    after = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert after == before
    from core import mcp_ops
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=None)
    r2 = tmp_path / "watch"; r2.mkdir()
    args2 = {"root": str(r2), "kind": "input_file"}
    direct = py_ops.run("watch-events", args2)
    resp = rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "watch-events", "arguments": args2}})
    assert "error" not in resp and resp["result"]["structuredContent"] == direct
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    assert _core_schema(next(e for e in reg["entries"] if e["name"] == "watch-events")["input_schema"]) == flags.SCHEMAS["watch-events"]
