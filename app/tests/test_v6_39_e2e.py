"""V6-39 重建验证 S1–S5 e2e（真 core + CLI + schema/fixtures + Studio 静态 + MCP 见 desktop 测试）。

覆盖 14 道：schema/夹具/registry/docs；同输入同字节 identical（真实 order run --spec → rebuild verify）；
差异 first_diff 定位与 --entry、二进制；missing/extra/slot 输入不符 blocked；缺锁/坏锁/legacy blocked；
不支持状态与缺快照 blocked；报告 save/show/list/verify-report/不覆盖/stale；原交付不改 + 隔离临时目录清理；
Studio 静态/a11y；性能 + 预览上限；坏请求/路径穿越；digest 公式与重复确定性；回归/三面同 digest。

运行：python -X utf8 -m pytest app/tests/test_v6_39_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
AT = "2026-12-17T21:20:00+08:00"
AT2 = "2026-12-17T21:21:00+08:00"
AT3 = "2026-12-17T21:22:00+08:00"


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[e.message for e in errs]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _cli_ok(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] == 0 and env["ok"] is True, env
    return env["result"]


def _cli_err(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), env
    err = env["error"]
    assert err.get("code") and err.get("message") and err.get("fix"), err
    return env


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"))
    return env["result"]


def _fail(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), (op, env)
    if code is not None:
        assert env["error"]["code"] == code, (op, code, env["error"])
    return env


def _plan(slots: list[str] | None = None, gate: bool = False) -> dict:
    slots = slots or ["SLT-01", "SLT-02"]
    steps = [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "m",
              "weight": 100, "inputs": list(slots), "outputs": list(slots), "inputs_digest": "a" * 64}]
    if gate:
        steps.append({"id": "S02", "node": "N09", "stage": "N02", "executor": "gate", "weight": 0,
                      "inputs": [], "outputs": [], "gate": {"prompt": "人工确认", "block_on": "always"}})
    plan = {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": steps,
        "modules": [{"id": "m", "version": "1.0.0"}],
        "assets": [],
        "slots": list(slots),
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
    }
    plan["digest"] = _digest(plan)
    return plan


def _slot_spec(sid: str) -> dict:
    return {"id": sid, "name": sid, "section": "SEC-01", "kind": "text", "required": True,
            "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 4000}}


def _spec(slots: list[str] | None = None) -> dict:
    slots = slots or ["SLT-01", "SLT-02"]
    return {"schema": "nf-md-spec/1", "id": "rebuild-demo-spec", "title": "重建验证演示", "domain": "demo",
            "version": "1.0.0", "heading_level": 2,
            "sections": [{"id": "SEC-01", "title": "正文", "order": 1, "required": True, "slots": list(slots)}],
            "slots": [_slot_spec(s) for s in slots], "constraints": [], "acceptance": [], "references": []}


BRIEF = "V6-39 重建验证：同输入同字节是验收底线。\n第二行：批处理让单位成本下降 32%。\n"
NOTES = "备注：口径说明（inline text 快照）。\n"


def _make_delivery(tmp_path: Path, tag: str = "root", *, oid: str = "po_rb-0001", spec: bool = True,
                   legacy: bool = False, released: bool = True, run: bool = True,
                   slots: list[str] | None = None, gate: bool = False, at: str = AT) -> dict:
    """真实 order new --form longform → release → order run（默认带 --spec/--inputs）。"""
    slots = slots or ["SLT-01", "SLT-02"]
    root = tmp_path / tag
    root.mkdir(parents=True, exist_ok=True)
    brief_b = BRIEF.encode("utf-8")
    notes_b = NOTES.encode("utf-8")
    (root / "brief.txt").write_bytes(brief_b)
    (root / "notes.md").write_bytes(notes_b)
    inputs = [
        {"slot": slots[0], "uri": "brief.txt", "digest": _sha(brief_b), "kind": "file"},
        {"slot": slots[1], "uri": "notes.md", "digest": _sha(notes_b), "kind": "text"},
    ]
    for extra in slots[2:]:
        p = root / f"{extra}.txt"
        p.write_bytes(f"input {extra}\n".encode("utf-8"))
        inputs.append({"slot": extra, "uri": f"{extra}.txt", "digest": _sha(p.read_bytes()), "kind": "file"})
    plan = _plan(slots, gate=gate)
    spec_doc = _spec(slots)
    texts = {slots[0]: BRIEF, slots[1]: NOTES}
    for extra in slots[2:]:
        texts[extra] = f"input {extra}\n"
    patch = {"inputs": inputs, "recipe": {"id": "recipe-demo", "version": "1.0.0", "digest": "b" * 64},
             "parameters": {}, "targets": [{"form": "longform", "format": "md", "profile": "default", "required": True}], "gates": []}
    planp = _write(tmp_path / f"{tag}-plan.json", plan)
    specp = _write(tmp_path / f"{tag}-spec.json", spec_doc)
    inputsp = _write(tmp_path / f"{tag}-inputs.json", texts)
    patchp = _write(tmp_path / f"{tag}-patch.json", patch)
    args = ["order", "new", "--root", str(root), "--id", oid, "--title", f"重建验证 {tag}", "--from", str(patchp), "--at", at]
    if legacy:
        args.append("--legacy")
    else:
        args += ["--form", "longform"]
    _cli_ok(*args)
    if released:
        _cli_ok("order", "release", oid, "--root", str(root), "--at", at)
    run_res = None
    if run and released:
        rargs = ["order", "run", oid, "--root", str(root), "--plan", str(planp), "--at", at]
        if spec and not legacy:
            rargs += ["--spec", str(specp), "--inputs", str(inputsp)]
        run_res = _cli_ok(*rargs)
    return {"root": root, "oid": oid, "plan": plan, "spec": spec_doc, "texts": texts,
            "inputs": inputs, "planp": planp, "specp": specp, "inputsp": inputsp,
            "run": run_res, "run_dir": Path(run_res["run_dir"]) if run_res else None}


def _verify(root: Path, oid: str, *extra: str) -> dict:
    return _cli_ok("rebuild", "verify", oid, "--root", str(root), "--at", AT, *extra)


def _verify_env(root: Path, oid: str, *extra: str) -> dict:
    return run_cli("--json", "rebuild", "verify", oid, "--root", str(root), "--at", AT, *extra).envelope()


# ================================================================== Q1 schema / fixtures / registry / docs

def test_q1_schema_fixtures_registry_and_docs():
    for schema in ("nf-rebuild-report", "nf-rebuild-verify", "nf-rebuild-save", "nf-rebuild-report-list"):
        valids = list((REPO / "app/fixtures/schema/valid" / schema).glob("*.json"))
        invalids = list((REPO / "app/fixtures/schema/invalid" / schema).glob("*.json"))
        assert valids and len(invalids) >= 2, schema
        for p in valids:
            _js(schema, _load(p))
        for p in invalids:
            assert list(jsonschema.Draft202012Validator(_schema(schema)).iter_errors(_load(p))), p
    rep = _load(REPO / "app/fixtures/schema/valid/nf-rebuild-report/minimal.json")
    _js("nf-rebuild-report", rep)
    body = {k: v for k, v in rep.items() if k not in ("report_digest", "created_at", "id")}
    assert _digest(body) == rep["report_digest"] and rep["id"] == "rb_" + rep["report_digest"][:16]
    assert rep["verdict"] == "identical" and rep["blockers"] == []
    assert {e["kind"] for e in rep["entries"]} == {"slot", "file", "output"}
    assert all(e["state"] == "equal" and e["old"] == e["new"] for e in rep["entries"])
    assert rep["summary"]["total"] == len(rep["entries"]) and rep["summary"]["different"] == 0
    assert rep["isolation"]["original_unchanged"] is True and rep["isolation"]["temp_root_cleaned"] is True

    reg = json.loads((REPO / "app/capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    reads = ["rebuild-verify", "rebuild-report-show", "rebuild-report-verify", "rebuild-report-list"]
    for n in reads:
        e = by[n]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True and e["annotations"]["idempotentHint"] is True
    w = by["rebuild-report-save"]
    assert w["side_effect"] == "fs_write" and w["capability"] == "edit" and w["consent_required"] is True
    assert w["annotations"]["readOnlyHint"] is False and w["annotations"]["destructiveHint"] is False
    assert w["examples"] and "output" in w["examples"][0] and not w["examples"][0]["name"].endswith("-input-shape")
    caps = json.loads((REPO / "protocol/capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert caps["rebuild-report-save"] == "edit" and all(n not in caps for n in reads)
    tools = json.loads((REPO / "app/nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    for n in reads:
        assert ops[n]["side_effect"] == "none" and ops[n]["documented"] is True
    assert ops["rebuild-report-save"]["side_effect"] == "fs_write"
    mcp = json.loads((REPO / "app/mcp-capability-tools.json").read_text(encoding="utf-8"))
    mt = {t["name"]: t for t in mcp["tools"]}
    for n in reads + ["rebuild-report-save"]:
        assert n in mt and mt[n]["annotations"] == by[n]["annotations"]
    cli = (REPO / "app/docs/CLI.md").read_text(encoding="utf-8")
    assert "## 35. `nf rebuild` 子命令（V6-39 重建验证" in cli
    for op in reads + ["rebuild-report-save"]:
        assert "`" + op + "`" in cli
    for needle in ("NF-RB-010", "NF-RB-030", "report_digest", "first_diff", "rebuild-source", "rebuild-reports", "未跑"):
        assert needle in cli, needle
    contract = (REPO / "app/docs/CONTRACT.md").read_text(encoding="utf-8")
    assert "## 5.49 V6-39 重建验证" in contract
    for needle in ("report_digest=sha256", "first_diff", "rebuild-reports/<rb_id>.json", "rebuild-source/order.json", "NF-RB-011"):
        assert needle in contract, needle
    for script in ("scripts/nf_tools.py", "scripts/nf_capabilities.py"):
        p = subprocess.run([sys.executable, script, "--check"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0, (script, p.stdout[-1200:], p.stderr[-1200:])
    codes = {r["code"] for r in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for i in list(range(1, 27)) + [30, 31]:
        assert ("NF-RB-%03d" % i) in codes, i


# ================================================================== Q2 baseline identical

def test_q2_baseline_identical_report(core, tmp_path):
    d = _make_delivery(tmp_path)
    root, oid, run_dir = d["root"], d["oid"], d["run_dir"]
    assert (run_dir / "input-lock.json").is_file() and (run_dir / "lock.json").is_file()
    # snapshot written by order run (V6-39 minimal wiring)
    for n in ("order.json", "spec.json", "inputs.json"):
        assert (run_dir / "rebuild-source" / n).is_file(), n
    assert _load(run_dir / "rebuild-source" / "spec.json") == d["spec"]
    assert _load(run_dir / "rebuild-source" / "inputs.json") == d["texts"]
    assert _load(run_dir / "rebuild-source" / "order.json")["runs"] == []  # pre-run order snapshot

    env = _verify_env(root, oid)
    assert env["exit"] == 0 and env["ok"] is True, env
    rep = env["result"]
    _js("nf-rebuild-report", rep)
    assert rep["verdict"] == "identical" and rep["blockers"] == []
    assert rep["order_id"] == oid and rep["run_ref"]["run_id"] == d["run"]["run_ref"]["run_id"]
    assert rep["run_ref"]["run_dir"] == d["run"]["run_ref"]["run_dir"]
    sm = rep["summary"]
    assert sm["different"] == 0 and sm["missing"] == 0 and sm["extra"] == 0 and sm["total"] == sm["equal"] == len(rep["entries"])
    by_kind = sm["by_kind"]
    assert by_kind["slot"] == 2 and by_kind["output"] == 3 and by_kind["file"] >= 6
    entries = {(e["kind"], e["path"]): e for e in rep["entries"]}
    for slot in ("SLT-01", "SLT-02"):
        e = entries[("slot", "brief.txt")] if slot == "SLT-01" else entries[("slot", "inline:inputs[SLT-02]")]
        assert e["slot"] == slot and e["key"] == f"slot:{slot}" and e["state"] == "equal"
        assert e["old"] == e["new"] and e["relative_path"] is None
    for out in ("result.md", "result.meta.json", "provenance.json"):
        e = entries[("output", out)]
        assert e["key"] == f"output:{out}" and e["state"] == "equal" and e["old"]["digest"] == e["new"]["digest"]
        assert e["relative_path"] == f"{rep['run_ref']['run_dir']}/{out}"
        assert "first_diff" not in e
    run_bytes = (run_dir / "result.md").read_bytes()
    assert entries[("output", "result.md")]["old"] == {"digest": _sha(run_bytes), "bytes": len(run_bytes)}
    assert "file:run.json" in {e["key"] for e in rep["entries"]}
    assert "file:input-lock.json" in {e["key"] for e in rep["entries"]}
    assert "file:lock.json" in {e["key"] for e in rep["entries"]}
    iso = rep["isolation"]
    assert iso["temp"] is True and iso["temp_root_cleaned"] is True and iso["original_unchanged"] is True
    assert iso["original_digest_before"] == iso["original_digest_after"]
    assert rep["inputs"]["input_lock_digest"] == _load(run_dir / "input-lock.json")["lock_digest"]
    assert rep["inputs"]["run_lock_digest"] == _load(run_dir / "lock.json")["lock_digest"]
    assert rep["inputs"]["run_json_digest"] == _sha((run_dir / "run.json").read_bytes())
    # repeat: same report_digest/id and whole report
    rep2 = _verify(root, oid)
    assert rep2 == rep
    # created_at not in digest: different --at → same digest/id, only created_at differs
    rep3 = _cli_ok("rebuild", "verify", oid, "--root", str(root), "--at", AT2)
    assert rep3["report_digest"] == rep["report_digest"] and rep3["id"] == rep["id"]
    assert rep3["created_at"] == AT2 and rep["created_at"] == AT


# ================================================================== Q3 output diff + first_diff + entry query

def test_q3_output_diff_first_diff_and_entry_query(core, tmp_path):
    d = _make_delivery(tmp_path)
    root, oid, run_dir = d["root"], d["oid"], d["run_dir"]
    orig = (run_dir / "result.md").read_bytes()
    tampered = orig + "\n篡改行：仅验证差异定位，不改原交付结构\n".encode("utf-8")
    (run_dir / "result.md").write_bytes(tampered)
    env = _verify_env(root, oid)
    assert env["exit"] == 1 and env["ok"] is False
    assert env["error"]["code"] == "NF-RB-030"
    rep = env["result"]
    _js("nf-rebuild-report", rep)
    assert rep["verdict"] == "different" and rep["blockers"] == []
    assert rep["summary"]["different"] == 1 and rep["summary"]["equal"] == rep["summary"]["total"] - 1
    bad = [e for e in rep["entries"] if e["state"] != "equal"]
    assert len(bad) == 1
    e = bad[0]
    assert e["kind"] == "output" and e["path"] == "result.md" and e["key"] == "output:result.md"
    assert e["old"]["digest"] != e["new"]["digest"]
    assert e["old"]["bytes"] == len(tampered) and e["new"]["bytes"] == len(orig)
    fd = e["first_diff"]
    assert fd["encoding"] == "text" and fd["offset"] == len(orig) and fd["line"] == 1 + orig.count(b"\n") and fd["truncated"] is False
    assert "篡改行" in fd["old"] and "篡改行" not in fd["new"]
    # --entry (human) expands the single entry with first_diff
    eres = run_cli("rebuild", "verify", oid, "--root", str(root), "--at", AT, "--entry", "output:result.md")
    human = eres.stdout + eres.stderr
    assert "展开 entry" in human and "first_diff" in human and "篡改行" in human and "NF-RB-030" in eres.stderr
    # unknown entry → NF-RB-026 (exit 2)
    env2 = _verify_env(root, oid, "--entry", "nope")
    assert env2["error"]["code"] == "NF-RB-026"
    # restore → identical; then non-UTF-8 tamper → binary first_diff with offset + hex
    (run_dir / "result.md").write_bytes(orig)
    assert _verify(root, oid)["verdict"] == "identical"
    (run_dir / "result.md").write_bytes(b"\xff\xfe" + orig)
    envb = _verify_env(root, oid)
    assert envb["exit"] == 1 and envb["error"]["code"] == "NF-RB-030"
    eb = next(e for e in envb["result"]["entries"] if e["state"] == "different")
    fdb = eb["first_diff"]
    assert fdb["encoding"] == "binary" and fdb["line"] is None and fdb["offset"] == 0
    assert fdb["old"].startswith("fffe") and fdb["new"].startswith(orig[:8].hex())
    (run_dir / "result.md").write_bytes(orig)
    assert _verify(root, oid)["verdict"] == "identical"


# ================================================================== Q4 missing / extra / slot mismatch blocked

def test_q4_missing_extra_and_slot_mismatch_blocked(core, tmp_path):
    d = _make_delivery(tmp_path)
    root, oid, run_dir = d["root"], d["oid"], d["run_dir"]
    art = run_dir / "S01" / "artifact.json"
    art_b = art.read_bytes()
    (run_dir / "extra.txt").write_bytes(b"not produced by rebuild")
    env = _verify_env(root, oid)
    assert env["exit"] == 1 and env["error"]["code"] == "NF-RB-030"
    rep = env["result"]
    assert rep["verdict"] == "different" and rep["blockers"] == []
    states = {(e["kind"], e["path"]): e["state"] for e in rep["entries"]}
    assert states[("file", "extra.txt")] == "missing"
    assert rep["summary"]["missing"] == 1
    (run_dir / "extra.txt").unlink()
    art.unlink()
    env = _verify_env(root, oid)
    rep = env["result"]
    states = {(e["kind"], e["path"]): e["state"] for e in rep["entries"]}
    assert states[("file", "S01/artifact.json")] == "extra" and rep["summary"]["extra"] == 1
    ae = next(e for e in rep["entries"] if e["key"] == "file:S01/artifact.json")
    assert ae["old"] is None and ae["new"]["digest"] == _sha(art_b) and "first_diff" not in ae
    art.write_bytes(art_b)
    assert _verify(root, oid)["verdict"] == "identical"

    # input changed → blocked (NF-RB-010), slot entry different, never silent pass
    brief = root / "brief.txt"
    brief_b = brief.read_bytes()
    brief.write_bytes(brief_b.replace(b"32%", b"99%"))
    env = _verify_env(root, oid)
    assert env["exit"] == 1 and env["error"]["code"] == "NF-RB-010"
    rep = env["result"]
    _js("nf-rebuild-report", rep)
    assert rep["verdict"] == "blocked"
    b = rep["blockers"][0]
    assert b["code"] == "NF-RB-010" and b["path"] == "inputs/SLT-01" and b["slot"] == "SLT-01" and b["fix"]
    slots = {e["slot"]: e for e in rep["entries"] if e["kind"] == "slot"}
    assert slots["SLT-01"]["state"] == "different" and slots["SLT-01"]["old"]["digest"] != slots["SLT-01"]["new"]["digest"]
    assert slots["SLT-01"]["new"]["bytes"] == len(brief_b) and slots["SLT-02"]["state"] == "equal"
    assert rep["rebuild_manifest_digest"] is None and rep["isolation"]["original_unchanged"] is True
    brief.write_bytes(brief_b)

    # inline text changed in snapshot → blocked NF-RB-010 for that slot (not silently pass)
    inp = run_dir / "rebuild-source" / "inputs.json"
    inp_b = inp.read_bytes()
    mod = json.loads(inp_b.decode("utf-8"))
    mod["SLT-02"] = "改了内联文本\n"
    inp.write_text(json.dumps(mod, ensure_ascii=False), encoding="utf-8")
    env = _verify_env(root, oid)
    assert env["exit"] == 1 and env["error"]["code"] == "NF-RB-010"
    rep = env["result"]
    assert rep["verdict"] == "blocked"
    assert any(b["code"] == "NF-RB-010" and b.get("slot") == "SLT-02" for b in rep["blockers"])
    assert {e["slot"]: e["state"] for e in rep["entries"] if e["kind"] == "slot"}["SLT-02"] == "different"
    inp.write_bytes(inp_b)
    assert _verify(root, oid)["verdict"] == "identical"


# ================================================================== Q5 missing / bad locks / legacy blocked

def test_q5_missing_bad_locks_and_legacy_blocked(core, tmp_path):
    d = _make_delivery(tmp_path)
    root, oid, run_dir = d["root"], d["oid"], d["run_dir"]
    lock_p, il_p, run_p = run_dir / "lock.json", run_dir / "input-lock.json", run_dir / "run.json"
    lock_b, il_b, run_b = lock_p.read_bytes(), il_p.read_bytes(), run_p.read_bytes()

    lock_p.unlink()
    env = _verify_env(root, oid)
    assert env["error"]["code"] == "NF-RB-006" and env["result"]["verdict"] == "blocked"
    assert [b["code"] for b in env["result"]["blockers"]] == ["NF-RB-006"] and env["result"]["blockers"][0]["fix"]
    lock_p.write_bytes(lock_b)

    il_p.unlink()
    env = _verify_env(root, oid)
    assert env["error"]["code"] == "NF-RB-007" and env["result"]["verdict"] == "blocked"
    assert [b["code"] for b in env["result"]["blockers"]] == ["NF-RB-007"]
    il_p.write_bytes(il_b)

    bad = json.loads(lock_b.decode("utf-8")); bad["lock_digest"] = "0" * 64
    lock_p.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    env = _verify_env(root, oid)
    assert env["error"]["code"] == "NF-RB-008" and env["result"]["verdict"] == "blocked"
    assert env["result"]["blockers"][0]["code"] == "NF-RB-008"
    lock_p.write_bytes(lock_b)

    bad = json.loads(il_b.decode("utf-8")); bad["entries"][0]["digest"] = "0" * 64
    il_p.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    env = _verify_env(root, oid)
    assert env["error"]["code"] == "NF-RB-008" and env["result"]["verdict"] == "blocked"
    il_p.write_bytes(il_b)

    rj = json.loads(run_b.decode("utf-8")); rj["lock_digest"] = "1" * 64
    run_p.write_text(json.dumps(rj, ensure_ascii=False), encoding="utf-8")
    env = _verify_env(root, oid)
    assert env["error"]["code"] == "NF-RB-008" and env["result"]["verdict"] == "blocked"
    run_p.write_bytes(run_b)
    assert _verify(root, oid)["verdict"] == "identical"

    # legacy order (no delivery_form) → run has no input-lock → blocked NF-RB-007, never pass
    leg = _make_delivery(tmp_path, "legacy", oid="po_rb-legacy", spec=False, legacy=True)
    lroot, lrun = leg["root"], leg["run_dir"]
    assert not (lrun / "input-lock.json").exists()
    assert "input_lock_digest" not in _load(lrun / "run.json")
    env = _verify_env(lroot, "po_rb-legacy")
    assert env["exit"] == 1 and env["error"]["code"] == "NF-RB-007"
    rep = env["result"]
    _js("nf-rebuild-report", rep)
    assert rep["verdict"] == "blocked" and rep["blockers"][0]["code"] == "NF-RB-007"
    assert "legacy" in rep["blockers"][0]["message"] or "input-lock" in rep["blockers"][0]["message"]


# ================================================================== Q6 unsupported states / snapshots

def test_q6_unsupported_states_and_snapshots(core, tmp_path):
    # non-spec delivery run works identical; removing rebuild-source/order.json still derives pre-run order
    d = _make_delivery(tmp_path, spec=False)
    root, oid, run_dir = d["root"], d["oid"], d["run_dir"]
    assert not (run_dir / "result.md").exists()
    rep = _verify(root, oid)
    assert rep["verdict"] == "identical" and rep["summary"]["by_kind"]["output"] == 0
    src_dir = run_dir / "rebuild-source"
    order_b = (src_dir / "order.json").read_bytes()
    (src_dir / "order.json").unlink()
    rep = _verify(root, oid)
    assert rep["verdict"] == "identical" and rep["inputs"]["pre_run_order_digest"] is not None
    # add a 2nd run → the 1st run is no longer last → derive fails and no snapshot → blocked NF-RB-011
    _cli_ok("order", "revise", oid, "--root", str(root), "--at", AT2)
    _cli_ok("order", "release", oid, "--root", str(root), "--at", AT2)
    second = _cli_ok("order", "run", oid, "--root", str(root), "--plan", str(d["planp"]), "--at", AT2)
    assert second["run_ref"]["run_dir"] != d["run"]["run_ref"]["run_dir"]
    env = _verify_env(root, oid, "--run", "0")
    assert env["exit"] == 1 and env["error"]["code"] == "NF-RB-011"
    rep = env["result"]
    assert rep["verdict"] == "blocked" and rep["blockers"][0]["code"] == "NF-RB-011"
    # the 2nd run (latest) is identical and has its own snapshot
    assert _verify(root, oid)["verdict"] == "identical"
    # restore snapshot for run 0 → identical again
    (src_dir / "order.json").write_bytes(order_b)

    # spec output run missing spec/inputs snapshot → blocked NF-RB-011 (old CLI run without snapshot cannot fake pass)
    d2 = _make_delivery(tmp_path, "spec-root", oid="po_rb-spec")
    rd2 = d2["run_dir"]
    (rd2 / "rebuild-source" / "spec.json").unlink()
    env = _verify_env(d2["root"], "po_rb-spec")
    assert env["exit"] == 1 and env["error"]["code"] == "NF-RB-011"
    rep = env["result"]
    assert rep["verdict"] == "blocked" and any(b["code"] == "NF-RB-011" and "spec.json" in b["path"] for b in rep["blockers"])

    # gate plan → awaiting_gate run → blocked NF-RB-009 (not auto-confirmed / not passed)
    g = _make_delivery(tmp_path, "gate-root", oid="po_rb-gate", spec=False, gate=True)
    assert g["run"]["run"]["status"] == "awaiting_gate"
    env = _verify_env(g["root"], "po_rb-gate")
    assert env["exit"] == 1 and env["error"]["code"] == "NF-RB-009"
    rep = env["result"]
    assert rep["verdict"] == "blocked"
    assert any(b["code"] == "NF-RB-009" and ("gate" in b["message"] or "completed" in b["message"]) for b in rep["blockers"])
    _js("nf-rebuild-report", rep)


# ================================================================== Q7 save / show / verify-report / immutability / stale

def test_q7_save_show_verify_and_immutability(core, tmp_path):
    d = _make_delivery(tmp_path)
    root, oid, run_dir = d["root"], d["oid"], d["run_dir"]
    rep = _verify(root, oid)
    rid, rdig = rep["id"], rep["report_digest"]
    reports_dir = root / "rebuild-reports"

    # missing confirm / empty reason → exit 3 zero write
    env = _verify_env(root, oid, "--save")
    assert env["exit"] == 3 and env["error"]["code"] == "NF-RB-021"
    assert not reports_dir.exists()
    env = _verify_env(root, oid, "--save", "--confirm", "--reason", "  ")
    assert env["exit"] == 3 and env["error"]["code"] == "NF-RB-022"
    assert not reports_dir.exists()

    saved_env = run_cli("--json", "rebuild", "verify", oid, "--root", str(root), "--at", AT,
                        "--save", "--confirm", "--reason", "收口证据", "--by", "tester").envelope()
    assert saved_env["exit"] == 0 and saved_env["ok"] is True, saved_env
    saved = saved_env["result"]["saved"]
    assert saved["already"] is False and saved["path"] == f"rebuild-reports/{rid}.json"
    assert saved["report_digest"] == rdig and saved["report_id"] == rid and saved["confirm"] is True
    assert (root / "rebuild-reports" / f"{rid}.json").is_file()
    assert _load(root / "rebuild-reports" / f"{rid}.json") == saved["report"]

    shown = _cli_ok("rebuild", "show", rid, "--root", str(root))
    assert shown["report_digest"] == rdig and shown["id"] == rid and shown == rep
    shown_f = _cli_ok("rebuild", "show", str(root / "rebuild-reports" / f"{rid}.json"))
    assert shown_f == rep
    listed = _cli_ok("rebuild", "list", "--root", str(root))
    _js("nf-rebuild-report-list", listed)
    assert listed["count"] == 1 and listed["reports"][0]["id"] == rid and listed["reports"][0]["valid"] is True
    v = _cli_ok("rebuild", "verify-report", rid, "--root", str(root))
    _js("nf-rebuild-verify", v)
    assert v["ok"] is True and v["valid"] is True and v["report_digest"] == rdig and v["digest_match"] and v["id_match"]
    assert v["summary_ok"] and v["verdict_ok"] and v["evidence_checked"] is True and v["issues"] == []
    assert v["entries_checked"] == len(rep["entries"]) and v["report_verdict"] == "identical"

    # repeat save → already=true idempotent
    again = run_cli("--json", "rebuild", "verify", oid, "--root", str(root), "--at", AT2,
                    "--save", "--confirm", "--reason", "再次保存").envelope()
    assert again["ok"] and again["result"]["saved"]["already"] is True
    assert again["result"]["saved"]["report_digest"] == rdig

    rp = root / "rebuild-reports" / f"{rid}.json"
    orig_saved = rp.read_bytes()
    bad = json.loads(orig_saved.decode("utf-8")); bad["entries"][0]["new"]["bytes"] = 1
    rp.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    env = _cli_err("rebuild", "show", rid, "--root", str(root))
    assert env["error"]["code"] == "NF-RB-018"
    env = _cli_err("rebuild", "verify-report", rid, "--root", str(root))
    assert env["error"]["code"] in ("NF-RB-018", "NF-RB-019")
    codes = {i["code"] for i in env["result"]["issues"]}
    assert "NF-RB-018" in codes
    # saving valid report again must not overwrite the tampered/corrupt old report (NF-RB-023)
    valid_file = tmp_path / "valid-report.json"
    _write(valid_file, rep)
    env = _cli_err("rebuild", "save", str(valid_file), "--root", str(root), "--confirm", "--reason", "冲突测试")
    assert env["error"]["code"] == "NF-RB-023"
    assert rp.read_bytes() == json.dumps(bad, ensure_ascii=False).encode("utf-8")  # untouched
    rp.write_bytes(orig_saved)
    assert _cli_ok("rebuild", "verify-report", rid, "--root", str(root))["ok"] is True

    # stale: baseline evidence changes after save → verify-report ok=false with NF-RB-025
    res_p = run_dir / "result.md"
    res_b = res_p.read_bytes()
    res_p.write_bytes(res_b + b"\nSTALE\n")
    env = _cli_err("rebuild", "verify-report", rid, "--root", str(root))
    assert env["error"]["code"] == "NF-RB-025"
    assert env["result"]["ok"] is False and env["result"]["evidence_checked"] is True
    assert any(i["code"] == "NF-RB-025" for i in env["result"]["issues"])
    # saved old report is retained as-is; new verification yields a different report with new id
    envn = _verify_env(root, oid)
    assert envn["exit"] == 1 and envn["error"]["code"] == "NF-RB-030"
    rep_new = envn["result"]
    assert rep_new["verdict"] == "different" and rep_new["id"] != rid
    assert _cli_ok("rebuild", "show", rid, "--root", str(root))["report_digest"] == rdig
    saved_new = run_cli("--json", "rebuild", "verify", oid, "--root", str(root), "--at", AT,
                        "--save", "--confirm", "--reason", "差异报告").envelope()
    assert saved_new["error"]["code"] == "NF-RB-030"
    assert saved_new["result"]["saved"]["report_digest"] == rep_new["report_digest"]
    listed = _cli_ok("rebuild", "list", "--root", str(root))
    assert listed["count"] == 2 and {r["id"] for r in listed["reports"]} == {rid, rep_new["id"]}
    assert _load(rp) == rep  # old report bytes still intact
    res_p.write_bytes(res_b)


# ================================================================== Q8 original untouched / temp isolation

def test_q8_original_unchanged_and_temp_isolation(core, tmp_path):
    d = _make_delivery(tmp_path)
    root, oid, run_dir = d["root"], d["oid"], d["run_dir"]

    def snap(r: Path) -> dict:
        return {p.relative_to(r).as_posix(): p.read_bytes() for p in sorted(r.rglob("*")) if p.is_file()}

    before = snap(root)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    rep = _verify(root, oid, "--temp-dir", str(scratch))
    assert rep["verdict"] == "identical"
    assert rep["isolation"]["temp"] is True and rep["isolation"]["temp_root_cleaned"] is True
    assert rep["isolation"]["original_unchanged"] is True
    assert snap(root) == before  # 原交付/整个数据根字节不变，且无 rebuild-reports
    assert not (root / "rebuild-reports").exists()
    assert list(scratch.iterdir()) == []  # 临时隔离目录已清理

    # re-read-only ops (show/verify-report/list) do not write root either
    saved = run_cli("--json", "rebuild", "verify", oid, "--root", str(root), "--at", AT,
                    "--save", "--confirm", "--reason", "隔离检查").envelope()
    assert saved["ok"]
    after_save = snap(root)
    _cli_ok("rebuild", "show", saved["result"]["report"]["id"], "--root", str(root))
    _cli_ok("rebuild", "verify-report", saved["result"]["report"]["id"], "--root", str(root))
    _cli_ok("rebuild", "list", "--root", str(root))
    _verify(root, oid)
    assert snap(root) == after_save


# ================================================================== Q9 Studio static / a11y + plan honest

def test_q9_studio_static_accessibility_and_plan_honest():
    app = REPO / "app/windows/src/NFStudio.App"
    core_dir = REPO / "app/windows/src/NFStudio.App.Core"
    svc = (core_dir / "RebuildService.cs").read_text(encoding="utf-8")
    xaml = (app / "Pages/RebuildPage.xaml").read_text(encoding="utf-8")
    cs = (app / "Pages/RebuildPage.xaml.cs").read_text(encoding="utf-8")
    for op in ("rebuild-verify", "rebuild-report-show", "rebuild-report-verify", "rebuild-report-list", "rebuild-report-save"):
        assert op in svc, op
    for token in ("重建验证", "verdict", "identical", "different", "blocked", "first_diff", "offset", "line",
                  "[EQUAL]", "[DIFFERENT]", "[MISSING]", "[EXTRA]", "AutomationProperties.Name",
                  "AutomationProperties.LiveSetting", "AccessKey", "TabIndex", "Foreground", "report_digest"):
        assert token in xaml or token in cs, token
    for token in ("OnPageKeyDown", "KeyDown", "EntriesList", "DiffText", "ErrorText", "VerdictText",
                  "NF-RB-030", "NF-RB-021", "NF-RB-022", "NF-RB-025", "rebuild-verify",
                  "rebuild-report-save", "rebuild-report-verify", "rebuild-report-list",
                  "first_diff", "old", "new", "未跑"):
        assert token in xaml or token in cs or token in svc, token
    appsvc = "\n".join((app / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    mainxaml = (app / "MainWindow.xaml").read_text(encoding="utf-8")
    maincs = (app / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert "RebuildService" in appsvc and "_next.Rebuild = new RebuildService(_client, home);" in appsvc
    assert "RebuildPage" in maincs and "OnRebuild" in maincs
    assert "RebuildNav" in mainxaml and "OnRebuild" in mainxaml and "重建验证" in mainxaml
    plan = (REPO / ".nf-logs/plans/2026-12-15_V6-39_REBUILD_VERIFICATION_TOP_BENCHMARK.md").read_text(encoding="utf-8")
    assert "未跑" in plan and "WinUI" in plan and "S1" in plan and "S5" in plan


# ================================================================== Q10 perf + bounded preview

def test_q10_perf_many_inputs_and_bounded_preview(core, tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    slots = ["SLT-%04d" % i for i in range(1, 121)]
    d = _make_delivery(tmp_path, "many", oid="po_rb-many", slots=slots)
    root, oid, run_dir = d["root"], d["oid"], d["run_dir"]
    t0 = time.perf_counter()
    rep = _verify(root, oid)
    dt = time.perf_counter() - t0
    assert rep["verdict"] == "identical" and rep["summary"]["by_kind"]["slot"] == 120
    perf_results.append(perf_gate.check_samples("v6_39_e2e.dt.max", budget_ms=30000000.0, metric="max", samples_ms=[(dt) * 1000.0], environment=_perf_env))

    # bounded first_diff preview: long differing line is clipped (truncated=true)
    res_p = run_dir / "result.md"
    orig = res_p.read_bytes()
    res_p.write_bytes(orig + b"\n" + b"L" * 400 + b"\n")
    env = _verify_env(root, oid, "--max-preview-bytes", "24")
    assert env["error"]["code"] == "NF-RB-030"
    e = next(x for x in env["result"]["entries"] if x["state"] == "different")
    fd = e["first_diff"]
    assert fd["truncated"] is True and fd["encoding"] == "text"
    assert len(fd["old"]) <= 25 and len(fd["new"]) <= 25 and fd["line"] == 1 + orig.count(b"\n")
    # full-ish default preview still bounded
    env2 = _verify_env(root, oid)
    fd2 = next(x for x in env2["result"]["entries"] if x["state"] == "different")["first_diff"]
    assert fd2["truncated"] is True and len(fd2["old"]) <= 241
    res_p.write_bytes(orig)
    assert _verify(root, oid)["verdict"] == "identical"
    perf_gate.enforce(perf_results)


# ================================================================== Q11 request errors / path traversal / bad reports

def test_q11_request_errors_path_safety_and_bad_reports(core, tmp_path):
    d = _make_delivery(tmp_path)
    root, oid = d["root"], d["oid"]
    assert _cli_err("rebuild", "verify", "po_missing", "--root", str(root))["error"]["code"] == "NF-RB-002"
    assert _cli_err("rebuild", "verify", oid, "--root", str(root), "--run", "99")["error"]["code"] == "NF-RB-004"
    assert _cli_err("rebuild", "verify", oid, "--root", str(root), "--run", "../outside")["error"]["code"] == "NF-RB-004"
    assert _cli_err("rebuild", "verify", oid, "--root", str(root), "--max-preview-bytes", "5")["error"]["code"] == "NF-RB-001"
    # order without runs → NF-RB-003
    n = _make_delivery(tmp_path, "norun", oid="po_rb-norun", run=False)
    assert _cli_err("rebuild", "verify", "po_rb-norun", "--root", str(n["root"]))["error"]["code"] == "NF-RB-003"
    # missing report id → NF-RB-020; bad JSON file → NF-RB-017; wrong-shaped JSON → NF-RB-016
    assert _cli_err("rebuild", "show", "rb_0000000000000000", "--root", str(root))["error"]["code"] == "NF-RB-020"
    bad = tmp_path / "bad.json"; bad.write_text("{not json", encoding="utf-8")
    assert _cli_err("rebuild", "show", str(bad))["error"]["code"] == "NF-RB-017"
    wrong = tmp_path / "wrong.json"; _write(wrong, {"schema": "nf-rebuild-report/1", "id": "rb_x"})
    env = _cli_err("rebuild", "show", str(wrong))
    assert env["error"]["code"] in ("NF-RB-016", "NF-RB-018", "NF-RB-019")
    # raw core op validation: bad request / missing root
    _fail(core, "rebuild-verify", {"root": str(root)}, "NF-RB-001")
    _fail(core, "rebuild-verify", {"root": str(root), "order_id": oid, "max_preview_bytes": 99999}, "NF-RB-001")
    _fail(core, "rebuild-report-save", {"root": str(root), "report": {}, "confirm": True, "reason": "x"}, "NF-RB-016")
    # run_dir-only form resolves order_id from run.json.order_ref
    rd = d["run"]["run_ref"]["run_dir"]
    rep = _ok(core, "rebuild-verify", {"root": str(root), "run_dir": rd})
    assert rep["verdict"] == "identical" and rep["order_id"] == oid


# ================================================================== Q12 report digest / manifests / determinism

def test_q12_report_digest_formula_manifest_and_determinism(core, tmp_path):
    d = _make_delivery(tmp_path)
    root, oid, run_dir = d["root"], d["oid"], d["run_dir"]
    rep = _verify(root, oid)
    body = {k: v for k, v in rep.items() if k not in ("report_digest", "created_at", "id")}
    assert _digest(body) == rep["report_digest"]
    assert rep["id"] == "rb_" + rep["report_digest"][:16]
    # summary is recomputable from entries
    counts = {"equal": 0, "different": 0, "missing": 0, "extra": 0}
    for e in rep["entries"]:
        counts[e["state"]] += 1
    assert all(rep["summary"][k] == v for k, v in counts.items())
    assert rep["summary"]["total"] == len(rep["entries"])
    # baseline manifest digest = sha256(canonical({schema:nf-rebuild-manifest/1, files:[sorted path,digest,bytes]}))
    files = [{"path": p.relative_to(run_dir).as_posix(), "digest": _sha(p.read_bytes()), "bytes": p.stat().st_size}
             for p in sorted(run_dir.rglob("*")) if p.is_file()]
    files.sort(key=lambda x: x["path"])
    want_base = _digest({"schema": "nf-rebuild-manifest/1", "files": files})
    assert rep["baseline_manifest_digest"] == want_base
    assert rep["rebuild_manifest_digest"] == want_base  # byte-identical rebuild → same manifest
    # repeat determinism: core raw op vs CLI same report digest/id/entries
    raw = _ok(core, "rebuild-verify", {"root": str(root), "order_id": oid, "at": AT})
    assert raw == rep
    # report-verify self-consistency via core (no root → evidence_checked false)
    v = _ok(core, "rebuild-report-verify", {"report": rep})
    _js("nf-rebuild-verify", v)
    assert v["ok"] is True and v["digest_match"] and v["id_match"] and v["summary_ok"] and v["verdict_ok"]
    assert v["evidence_checked"] is False and v["entries_checked"] == len(rep["entries"])
    vd = {k: x for k, x in v.items() if k != "verify_digest"}
    assert _digest(vd) == v["verify_digest"]
    # tampered report (digest mismatch / summary inconsistent) fails verify + show
    bad = copy.deepcopy(rep); bad["entries"][0]["new"]["bytes"] += 1
    v2 = _ok(core, "rebuild-report-verify", {"report": bad})
    assert v2["ok"] is False and v2["digest_match"] is False
    assert any(i["code"] in ("NF-RB-018", "NF-RB-019") for i in v2["issues"])
    _fail(core, "rebuild-report-show", {"report": bad}, "NF-RB-018")
    # verdict rule: identical requires all equal & no blockers; forged identical with a different entry rejected
    forged = copy.deepcopy(rep); forged["entries"][0]["state"] = "different"; forged["entries"][0]["first_diff"] = {
        "offset": 0, "line": 1, "old": "a", "new": "b", "encoding": "text", "truncated": False}
    forged["entries"][0]["new"]["digest"] = "0" * 64; forged["entries"][0]["new"]["bytes"] = 0
    forged["summary"] = {**forged["summary"], "equal": forged["summary"]["equal"] - 1, "different": 1}
    forged["verdict"] = "identical"
    forged.pop("report_digest"); forged.pop("id")
    fbody = {k: v for k, v in forged.items() if k not in ("created_at",)}
    forged["report_digest"] = _digest(fbody); forged["id"] = "rb_" + forged["report_digest"][:16]
    v3 = _ok(core, "rebuild-report-verify", {"report": forged})
    assert v3["ok"] is False and v3["verdict_ok"] is False
    assert any(i["code"] == "NF-RB-019" for i in v3["issues"])


# ================================================================== Q13 regression existing V6-38/16/1 semantics

def test_q13_existing_semantics_regression(core, tmp_path):
    # new delivery run still enforces input-lock (V6-38): changed input → NF-FPR-007 before run dir creation
    d = _make_delivery(tmp_path, "r1", oid="po_rb-reg1")
    root = d["root"]
    brief_b = (root / "brief.txt").read_bytes()
    (root / "brief.txt").write_bytes(b"changed after release\n")
    before_dirs = sorted(p.name for p in (root / "runs" / "po_rb-reg1").iterdir())
    env = _cli_err("order", "run", "po_rb-reg1", "--root", str(root), "--plan", str(d["planp"]), "--at", AT2)
    assert env["error"]["code"] == "NF-FPR-007"
    assert sorted(p.name for p in (root / "runs" / "po_rb-reg1").iterdir()) == before_dirs
    (root / "brief.txt").write_bytes(brief_b)
    # input-lock show/verify still work on the delivered run
    lic = _cli_ok("input-lock", "verify", str(d["run_dir"]), "--root", str(root), "--inputs", str(d["inputsp"]))
    assert lic["ok"] is True and lic["content_checked"] is True
    # legacy order without delivery_form keeps legacy semantics (no forced input lock, run OK)
    leg = _make_delivery(tmp_path, "r2", oid="po_rb-reg2", spec=False, legacy=True)
    assert not (leg["run_dir"] / "input-lock.json").exists()
    assert "input_lock_digest" not in _load(leg["run_dir"] / "run.json")
    # rebuild verify on legacy → blocked (not pass), no writes
    snap = {p.relative_to(leg["root"]).as_posix(): p.read_bytes() for p in sorted(leg["root"].rglob("*")) if p.is_file()}
    env = _verify_env(leg["root"], "po_rb-reg2")
    assert env["error"]["code"] == "NF-RB-007"
    snap2 = {p.relative_to(leg["root"]).as_posix(): p.read_bytes() for p in sorted(leg["root"].rglob("*")) if p.is_file()}
    assert snap == snap2
