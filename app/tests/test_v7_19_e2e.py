"""V7-19 运行重放（改一处再跑，nf-run-replay/1）e2e（14 道）。

覆盖 S1–S5：closed schema/夹具/错误码；从真实 nf-run/1 + 关联 plan.json + 槽位输入只改一处 slot/param 重放，
校验 parent digest/one-change/old 严格等于源当前值；新 child run（rr_...）带 parent_run_id/parent_run_digest/change/replay_id；
原 run 与 artifacts 字节始终不变；同源 V7-14/Rust artifact_for/step_inputs_digest 公式重算 child artifacts；
只读 diff old/new 输出/slot/字段/步骤（只列受影响部分）；promote 显式 confirm + 具名人类 by + 非空 reason，
append-only promotion 记录 + official-runs/<scope>.json 正式指针，旧 run/旧 promotion 保留，重复幂等/改选/改回；
stale/tamper fail-closed 零写；list/show/verify/docs §81/方案 §10；确定性、引擎 15 轮与 CLI 主流程性能、回归。
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(REPO / "app" / "cli"))
from nf_app import debug_session as dbg  # noqa: E402
from nf_app import run_replay as rr  # noqa: E402
from nf_app.canonical import digest, sha256_hex  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-19_RUN_REPLAY_CHANGE_ONE_TOP_BENCHMARK.md"
RR_SCHEMA_DIR = SCHEMA_DIR / "run-replay"
FX = REPO / "app" / "fixtures" / "run-replay"
FX_ROOT = FX / "root"
PARENT_REL = "runs/po_replay-demo/r1"
PARENT_RUN_ID = "8eff1a5b1e010fca"
ORDER_ID = "po_replay-demo"
T0 = "2026-12-19T02:00:00Z"
T1 = "2026-12-19T02:01:00Z"
T2 = "2026-12-19T02:02:00Z"
T3 = "2026-12-19T02:03:00Z"
T4 = "2026-12-19T02:04:00Z"
OLD = "第一版：批处理让单位成本下降 32%。\n第二行：其余行保持不变。\n"
NEW = "第一版：批处理让单位成本下降 48%。\n第二行：其余行保持不变。\n"
CHANGE_SLOT = {"kind": "slot", "path": "$.slot_values.SLT-01", "old": OLD, "new": NEW}
CHANGE_PARAM = {"kind": "param", "path": "$.steps[0].params.tone", "old": "formal", "new": "concise"}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
SCHEMA_FILES = ["nf-run-replay.schema.json", "nf-run-promotion.schema.json", "nf-run-replay-child.schema.json",
                "nf-run-replay-official.schema.json", "nf-run-replay-diff.schema.json", "nf-run-replay-verify.schema.json",
                "nf-run-replay-list.schema.json", "nf-run-replay-show.schema.json"]


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("run-replay", "--root", str(root)) if human else ("--json", "run-replay", "--root", str(root))
    return run_cli(*prefix, *args)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200], res.stdout[:500])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:1200], res.stdout[:500])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _js(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _schema(name: str, obj) -> None:
    Draft202012Validator(_read(RR_SCHEMA_DIR / name)).validate(obj)


def _fresh(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    shutil.copytree(FX_ROOT, root)
    return root


def _state(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            out[rel] = "DIR"
        elif p.is_file():
            out[rel] = _sha(p)
    return out


def _runs(root: Path) -> dict:
    return {k: v for k, v in _state(root).items() if k.startswith("runs/")}


def _replay(root: Path, change: dict, *, at=T0, by="tester", run=PARENT_RUN_ID):
    return _ok(_cli(root, "replay", "--run", run, "--change", _js(change), "--by", by, "--at", at))


def _promote(root: Path, rid: str, *, at=T1, by="alice", reason="looks better", confirm=True):
    args = ["promote", rid, "--by", by, "--reason", reason, "--at", at]
    if confirm:
        args.append("--confirm")
    return _ok(_cli(root, *args))


def _parent_bundle(root: Path) -> str:
    return rr._bundle_digest(root / PARENT_REL)[0]


# --------------------------------------------------------------------------- Q01 schema/fixtures/help/codes

def test_q01_schemas_fixtures_help_and_error_codes(tmp_path):
    assert sorted(p.name for p in RR_SCHEMA_DIR.glob("*.schema.json")) == sorted(SCHEMA_FILES)
    for name in SCHEMA_FILES:
        doc = _read(RR_SCHEMA_DIR / name)
        Draft202012Validator.check_schema(doc)
        assert doc.get("additionalProperties") is False, (name, "需 closed")
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383  # 子目录 schema 不改顶层计数
    # fixture 是真实 nf-run/1 目录形态且各层 schema 合格
    run = _read(FX_ROOT / PARENT_REL / "run.json")
    plan = _read(FX_ROOT / PARENT_REL / "plan.json")
    prov = _read(FX_ROOT / PARENT_REL / "provenance.json")
    Draft202012Validator(_read(SCHEMA_DIR / "nf-run-state.schema.json")).validate(run)
    Draft202012Validator(_read(SCHEMA_DIR / "nf-assembly-plan-v2.schema.json")).validate(plan)
    Draft202012Validator(_read(SCHEMA_DIR / "nf-provenance.schema.json")).validate(prov)
    assert run["run_id"] == PARENT_RUN_ID and run["status"] == "completed" and run["order_ref"]["order_id"] == ORDER_ID
    assert run["plan_digest"] == digest(plan)
    assert prov["artifact_digest"] == _sha(FX_ROOT / PARENT_REL / "result.md")
    for row, pstep in zip(run["steps"], plan["steps"]):
        art = _read(FX_ROOT / PARENT_REL / row["artifact"])
        assert art == dbg.artifact_for(run["plan_digest"], pstep)
        assert digest(art) == row["artifact_digest"]
    for i in range(1, 9):
        code = "NF-RRP-%03d" % i
        assert code in CODES, code
        assert CODES[code]["exit"] == {1: 1, 2: 1, 3: 3, 4: 3, 5: 2, 6: 1, 7: 3, 8: 1}[i]
        assert CODES[code]["message"] and CODES[code]["fix"]
    top = run_cli("--help")
    assert top.returncode == 0 and "run-replay" in top.stdout and "tbd-draft" in top.stdout and "debug-session" in top.stdout
    h = run_cli("run-replay", "--help")
    assert h.returncode == 0
    for word in ("replay", "show", "list", "diff", "promote", "verify"):
        assert word in h.stdout, word
    h = run_cli("run-replay", "replay", "--help")
    assert h.returncode == 0 and "--change" in h.stdout and "--parent-digest" in h.stdout and "--kind" in h.stdout
    h = run_cli("run-replay", "promote", "--help")
    assert h.returncode == 0 and "--confirm" in h.stdout and "--by-json" in h.stdout and "--reason" in h.stdout
    h = run_cli("run-replay", "diff", "--help")
    assert h.returncode == 0 and "rrp_..." in h.stdout and "replay id" in h.stdout


# --------------------------------------------------------------------------- Q02 replay slot / child / parent untouched

def test_q02_replay_slot_one_change_child_lineage_and_parent_immutable(tmp_path):
    root = _fresh(tmp_path)
    before = _state(root)
    runs_before = _runs(root)
    pdigest = _parent_bundle(root)
    res = _replay(root, CHANGE_SLOT)
    assert res["action"] == "replay" and res["already"] is False and res["written"] is True and res["changed"] is True
    assert res["occurrences"] == 1
    rec = res["replay"]
    _schema("nf-run-replay.schema.json", rec)
    assert rec["schema"] == "nf-run-replay/1" and rec["id"] == res["replay_id"] == res["id"]
    assert rec["id"].startswith("rrp_") and len(rec["id"]) == 20
    assert rec["replay_digest"] == digest({k: v for k, v in rec.items() if k != "replay_digest"})
    assert rec["parent"] == {"run_id": PARENT_RUN_ID, "path": PARENT_REL, "digest": pdigest}
    assert rec["change"] == CHANGE_SLOT and rec["lineage"] == [PARENT_RUN_ID, rec["child"]["run_id"]]
    assert rec["order_id"] == ORDER_ID and rec["at"] == T0 and rec["by"] == "tester"
    child_id = rec["child"]["run_id"]
    assert child_id.startswith("rr_") and child_id != PARENT_RUN_ID and len(child_id) == 19
    assert rec["child"]["path"] == "replayed-runs/" + child_id and rec["child"]["status"] == "completed"
    child_dir = root / rec["child"]["path"]
    assert sorted(p.relative_to(child_dir).as_posix() for p in child_dir.rglob("*") if p.is_file()) == [
        "S01/artifact.json", "S02/artifact.json", "inputs.json", "plan.json", "result.md", "run.json"]
    cdigest, _ = rr._bundle_digest(child_dir)
    assert cdigest == rec["child"]["digest"]
    child_run = _read(child_dir / "run.json")
    _schema("nf-run-replay-child.schema.json", child_run)
    assert child_run["parent_run_id"] == PARENT_RUN_ID and child_run["parent_run_digest"] == pdigest
    assert child_run["parent_path"] == PARENT_REL and child_run["replay_id"] == rec["id"]
    assert child_run["change"] == CHANGE_SLOT and child_run["run_id"] == child_id and child_run["status"] == "completed"
    assert child_run["run_digest"] == digest({k: v for k, v in child_run.items() if k != "run_digest"})
    assert child_run["changes_applied"] == {"count": 1, "kind": "slot", "path": "$.slot_values.SLT-01", "occurrences": 1}
    # child 结果 / 输入 / plan / artifacts
    assert (child_dir / "result.md").read_text(encoding="utf-8") == (FX_ROOT / PARENT_REL / "result.md").read_text(encoding="utf-8").replace(OLD, NEW)
    assert NEW in (child_dir / "result.md").read_text(encoding="utf-8") and OLD not in (child_dir / "result.md").read_text(encoding="utf-8")
    c_inputs = _read(child_dir / "inputs.json")
    p_inputs = _read(FX_ROOT / PARENT_REL / "rebuild-source" / "inputs.json")
    assert c_inputs == {**p_inputs, "SLT-01": NEW} and c_inputs["SLT-02"] == p_inputs["SLT-02"]
    assert _read(child_dir / "plan.json") == _read(FX_ROOT / PARENT_REL / "plan.json")  # slot change 不动 plan
    # 原 run 与 artifacts 字节始终不变；只新增 replay store 文件
    after = _state(root)
    assert _runs(root) == runs_before
    assert {k: v for k, v in before.items() if k.startswith("runs/")} == {k: v for k, v in after.items() if k.startswith("runs/")}
    added = set(after) - set(before)
    assert all(k.startswith("run-replays") or k.startswith("replayed-runs") for k in added), added
    assert "run-replays/" + rec["id"] + ".json" in added
    assert "run-replays/" + rec["id"] + ".json" in after and after["run-replays/" + rec["id"] + ".json"] == _sha(root / "run-replays" / (rec["id"] + ".json"))
    assert all(k in ("replayed-runs", "replayed-runs/" + child_id) or k.startswith("replayed-runs/" + child_id + "/") for k in added if k.startswith("replayed-runs"))
    assert _read(root / "run-replays" / (rec["id"] + ".json")) == rec
    assert not (root / "run-promotions").exists() and not (root / "official-runs").exists()


# --------------------------------------------------------------------------- Q03 diff only affected

def test_q03_diff_only_affected_slot_target_step_and_text_segment(tmp_path):
    root = _fresh(tmp_path)
    res = _replay(root, CHANGE_SLOT)
    rid = res["replay_id"]
    before = _state(root)
    diff = _ok(_cli(root, "diff", rid))
    _schema("nf-run-replay-diff.schema.json", diff)
    assert _state(root) == before  # 只读零写
    assert diff["replay_id"] == rid and diff["replay_digest"] == res["replay"]["replay_digest"] and diff["changed"] is True
    assert diff["slot_changes"] == [{"path": "$.slot_values.SLT-01", "old": OLD, "new": NEW}]
    assert diff["param_changes"] == [] and diff["change"] == CHANGE_SLOT
    out = diff["outputs"]
    result = out["result"]
    assert result["path"] == "result.md" and result["changed"] is True and result["occurrences"] == 1
    assert result["old_digest"] == _sha(root / PARENT_REL / "result.md")
    assert result["new_digest"] == _sha(root / res["child"]["path"] / "result.md")
    assert len(result["text_diff"]) == 1
    block = result["text_diff"][0]
    assert block["op"] == "replace"
    assert block["old_lines"] == ["第一版：批处理让单位成本下降 32%。\n"]
    assert block["new_lines"] == ["第一版：批处理让单位成本下降 48%。\n"]
    # 未受影响的行/步骤/参数不在差异中列出
    assert "第二行" not in json.dumps(block, ensure_ascii=False)
    steps = out["steps"]
    assert steps["changed_count"] == 1 and steps["unchanged_count"] == 1 and steps["total"] == 2
    assert [s["step"] for s in steps["changed"]] == ["S01"]
    assert "S02" not in json.dumps(steps["changed"], ensure_ascii=False)
    fields = steps["changed"][0]["fields"]
    assert {f["path"] for f in fields} == {"$.steps.S01.inputs_digest", "$.steps.S01.result_digest"}
    by_path = {f["path"]: f for f in fields}
    assert by_path["$.steps.S01.inputs_digest"]["old"] == "a" * 64
    assert by_path["$.steps.S01.inputs_digest"]["new"] != "a" * 64
    p_art = _read(root / PARENT_REL / "S01" / "artifact.json")
    c_art = _read(root / res["child"]["path"] / "S01" / "artifact.json")
    assert by_path["$.steps.S01.result_digest"]["old"] == p_art["result_digest"]
    assert by_path["$.steps.S01.result_digest"]["new"] == c_art["result_digest"]
    assert p_art["params_digest"] == c_art["params_digest"]  # 参数未变不列/不变
    # S02（另一槽）artifact 字节完全相同，未被列出
    assert (root / res["child"]["path"] / "S02" / "artifact.json").read_bytes() == (root / PARENT_REL / "S02" / "artifact.json").read_bytes()
    assert out["old_outputs_digest"] != out["new_outputs_digest"]
    assert diff["diff_digest"] == digest({k: v for k, v in diff.items() if k != "diff_digest"})
    # 同一 diff 重复调用给同一 diff_digest
    assert _ok(_cli(root, "diff", rid))["diff_digest"] == diff["diff_digest"]


# --------------------------------------------------------------------------- Q04 one-change gate zero write

def test_q04_one_change_gate_bad_paths_old_mismatch_and_noop_zero_write(tmp_path):
    root = _fresh(tmp_path)
    before = _state(root)
    bad_file = tmp_path / "bad-change.json"
    bad_file.write_text("{not-json", encoding="utf-8")

    def bad(*args, code="NF-RRP-002"):
        res = _cli(root, *args)
        env = _err(res, code)
        assert _state(root) == before, ("零写失败", args, env["error"]["code"])
        assert not (root / "run-replays").exists() and not (root / "replayed-runs").exists()

    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({"changes": [CHANGE_SLOT]}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js([CHANGE_SLOT]))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({**CHANGE_SLOT, "extra": 1}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({"kind": "slot", "path": "$.slot_values.SLT-01", "old": OLD}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({"kind": "recipe", "path": "$.slot_values.SLT-01", "old": OLD, "new": NEW}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({**CHANGE_SLOT, "old": "wrong"}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({**CHANGE_SLOT, "new": OLD}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({**CHANGE_SLOT, "path": "$.slot_values.SLT-99"}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({**CHANGE_SLOT, "path": "$.slot_values.SLT-01.extra"}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({**CHANGE_SLOT, "path": "$.slots.SLT-01"}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({**CHANGE_SLOT, "old": 32, "new": 48}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({**CHANGE_SLOT, "old": OLD + "x"}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({**CHANGE_SLOT, "new": ""}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({"kind": "param", "path": "$.steps[0].params.nope", "old": "x", "new": "y"}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({"kind": "param", "path": "$.steps[9].params.tone", "old": "formal", "new": "concise"}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({"kind": "param", "path": "$.steps[0].id", "old": "S01", "new": "S09"}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({"kind": "param", "path": "$.steps[0].params.tone", "old": "casual", "new": "concise"}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js({"kind": "param", "path": "$.steps[0].params[0]", "old": "formal", "new": "concise"}))
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js(CHANGE_SLOT), "--kind", "slot", "--path", "$.slot_values.SLT-01", "--old", OLD, "--new", NEW)
    bad("replay", "--run", PARENT_RUN_ID)
    bad("replay", "--run", PARENT_RUN_ID, "--change", "{bad", code="NF-RRP-001")
    bad("replay", "--run", PARENT_RUN_ID, "--change", str(bad_file), code="NF-RRP-001")
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js(CHANGE_SLOT), "--at", "", code="NF-RRP-001")
    bad("replay", "--run", PARENT_RUN_ID, "--change", _js(CHANGE_SLOT), "--parent-digest", "zz", code="NF-RRP-001")
    assert not (root / "run-replays").exists() and not (root / "replayed-runs").exists()


# --------------------------------------------------------------------------- Q05 parent digest/tamper/integrity zero write

def test_q05_parent_digest_tamper_missing_inputs_and_escape_zero_write(tmp_path):
    root = _fresh(tmp_path)
    before = _state(root)

    def bad(*args, code, snapshot=None):
        res = _cli(root, *args)
        _err(res, code)
        assert _state(root) == (snapshot or before), ("零写失败", args, code)
        assert not (root / "run-replays").exists() and not (root / "replayed-runs").exists()

    bad("replay", "--run", PARENT_RUN_ID, "--change", _js(CHANGE_SLOT), "--parent-digest", "0" * 64, code="NF-RRP-003")
    bad("replay", "--run", "no_such_run", "--change", _js(CHANGE_SLOT), code="NF-RRP-005")
    bad("replay", "--run", "../outside", "--change", _js(CHANGE_SLOT), code="NF-RRP-008")
    bad("replay", "--run", str(tmp_path), "--change", _js(CHANGE_SLOT), code="NF-RRP-008")
    # 源内部摘要/文件 tamper：每种都拒绝且零写（snapshot 是篡改后的状态）
    pdir = root / PARENT_REL
    files = ["S01/artifact.json", "plan.json", "result.md", "provenance.json", "run.json"]
    for rel in files:
        fp = pdir / rel
        orig = fp.read_bytes()
        try:
            if rel.endswith(".md"):
                fp.write_bytes(orig + b"tamper")
            elif rel == "plan.json":
                d = _read(fp); d["steps"][0]["params"]["tone"] = "hacked"; fp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            elif rel == "run.json":
                d = _read(fp); d["steps"][0]["artifact_digest"] = "0" * 64; fp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            elif rel == "provenance.json":
                d = _read(fp); d["artifact_digest"] = "0" * 64; fp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            else:
                d = _read(fp); d["result_digest"] = "0" * 64; fp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            snap = _state(root)
            bad("replay", "--run", PARENT_RUN_ID, "--change", _js(CHANGE_SLOT), code="NF-RRP-003", snapshot=snap)
        finally:
            fp.write_bytes(orig)
    # 缺 plan.json → 002
    pf = pdir / "plan.json"; p_orig = pf.read_bytes(); pf.unlink()
    try:
        # run.json 仍在但关联 plan.json 缺失 → 002（按 run_id 或显式路径均同）
        bad("replay", "--run", PARENT_RUN_ID, "--change", _js(CHANGE_SLOT), code="NF-RRP-002", snapshot=_state(root))
        bad("replay", "--run", PARENT_REL, "--change", _js(CHANGE_SLOT), code="NF-RRP-002", snapshot=_state(root))
    finally:
        pf.write_bytes(p_orig)
    # status 非 completed → 002
    rf = pdir / "run.json"; r_orig = rf.read_bytes()
    try:
        d = _read(rf); d["status"] = "stopped"; rf.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        bad("replay", "--run", PARENT_RUN_ID, "--change", _js(CHANGE_SLOT), code="NF-RRP-002", snapshot=_state(root))
    finally:
        rf.write_bytes(r_orig)
    # 缺槽位输入 → 002
    inp = pdir / "rebuild-source" / "inputs.json"; i_orig = inp.read_bytes(); inp.unlink()
    try:
        bad("replay", "--run", PARENT_RUN_ID, "--change", _js(CHANGE_SLOT), code="NF-RRP-002", snapshot=_state(root))
    finally:
        inp.write_bytes(i_orig)
    # plan 含 gate 步（重算内部 digest）→ 002 零写
    try:
        d = _read(pf); d["steps"][0]["executor"] = "gate"; d["digest"] = digest({k: v for k, v in d.items() if k != "digest"})
        pf.write_bytes(json.dumps(d, ensure_ascii=False).encode("utf-8"))
        rd = _read(rf); rd["plan_digest"] = digest(d); rf.write_bytes(json.dumps(rd, ensure_ascii=False).encode("utf-8"))
        bad("replay", "--run", PARENT_RUN_ID, "--change", _js(CHANGE_SLOT), code="NF-RRP-002", snapshot=_state(root))
    finally:
        pf.write_bytes(p_orig); rf.write_bytes(r_orig)
    assert not (root / "run-replays").exists() and not (root / "replayed-runs").exists()
    assert _state(root) == before


# --------------------------------------------------------------------------- Q06 param change

def test_q06_param_change_replays_child_plan_and_diff_fields(tmp_path):
    root = _fresh(tmp_path)
    before = _state(root)
    res = _replay(root, CHANGE_PARAM)
    rec = res["replay"]
    _schema("nf-run-replay.schema.json", rec)
    assert rec["change"] == CHANGE_PARAM and res["occurrences"] == 0
    child_dir = root / rec["child"]["path"]
    p_plan = _read(root / PARENT_REL / "plan.json")
    c_plan = _read(child_dir / "plan.json")
    assert c_plan["steps"][0]["params"]["tone"] == "concise" and c_plan["steps"][0]["params"]["style"] == "plain"
    assert c_plan["steps"][1] == p_plan["steps"][1]
    assert c_plan["digest"] == digest({k: v for k, v in c_plan.items() if k != "digest"}) != p_plan["digest"]
    assert c_plan["digest"] != p_plan["digest"]
    c_run = _read(child_dir / "run.json")
    assert c_run["plan_digest"] == digest(c_plan) and c_run["plan_digest"] != _read(root / PARENT_REL / "run.json")["plan_digest"]
    # param change 不改 result 文本，但步骤 artifact 按新 plan digest 重算
    assert (child_dir / "result.md").read_bytes() == (root / PARENT_REL / "result.md").read_bytes()
    p_arts = {sid: _read(root / PARENT_REL / sid / "artifact.json") for sid in ("S01", "S02")}
    c_arts = {sid: _read(child_dir / sid / "artifact.json") for sid in ("S01", "S02")}
    expected01 = dbg.artifact_for(digest(c_plan), c_plan["steps"][0])
    expected02 = dbg.artifact_for(digest(c_plan), c_plan["steps"][1])
    assert c_arts["S01"] == expected01 and c_arts["S02"] == expected02
    assert c_arts["S01"]["params_digest"] != p_arts["S01"]["params_digest"]
    assert c_arts["S02"]["params_digest"] == p_arts["S02"]["params_digest"]
    assert c_arts["S02"]["inputs_digest"] == p_arts["S02"]["inputs_digest"]
    diff = _ok(_cli(root, "diff", rec["id"]))
    _schema("nf-run-replay-diff.schema.json", diff)
    assert diff["slot_changes"] == [] and diff["param_changes"] == [{"path": "$.steps[0].params.tone", "old": "formal", "new": "concise"}]
    out = diff["outputs"]
    assert out["result"]["changed"] is False and out["result"]["occurrences"] == 0 and out["result"]["text_diff"] == []
    assert out["result"]["old_digest"] == out["result"]["new_digest"]
    changed = {s["step"]: s for s in out["steps"]["changed"]}
    assert set(changed) == {"S01", "S02"} and out["steps"]["changed_count"] == 2 and out["steps"]["unchanged_count"] == 0
    f01 = {f["path"] for f in changed["S01"]["fields"]}
    assert f01 == {"$.steps.S01.params_digest", "$.steps.S01.result_digest"}
    assert {f["path"] for f in changed["S02"]["fields"]} == {"$.steps.S02.result_digest"}
    assert all("style" not in f["path"] and "tone" not in f["path"] for f in changed["S01"]["fields"])  # 只列 artifact 字段差异，不列未变参数
    assert diff["diff_digest"] == digest({k: v for k, v in diff.items() if k != "diff_digest"})
    # param replay id/child 与 slot replay 不同；顺序无关的确定性
    r2 = _replay(root, CHANGE_PARAM, at=T3)
    assert r2["already"] is True and r2["written"] is False and r2["id"] == rec["id"]
    assert _runs(root) == {k: v for k, v in before.items() if k.startswith("runs/")}
    v = _ok(_cli(root, "verify", rec["id"]))
    assert v["verified"] is True and all(v["checks"].values())


# --------------------------------------------------------------------------- Q07 outputs digests recompute & tamper

def test_q07_outputs_digests_recompute_and_tamper_fail(tmp_path):
    root = _fresh(tmp_path)
    res = _replay(root, CHANGE_SLOT)
    rec = res["replay"]; rid = rec["id"]
    child_dir = root / rec["child"]["path"]
    c_run = _read(child_dir / "run.json")
    c_plan = _read(child_dir / "plan.json")
    c_inputs = _read(child_dir / "inputs.json")
    # 独立重算（不使用 rr 的私有 helper）：artifact_for + effective step resolved inputs_digest
    st1 = copy.deepcopy(c_plan["steps"][0])
    st1["inputs_digest"] = digest({"definition_inputs_digest": dbg.step_inputs_digest(c_plan["steps"][0]), "resolved_inputs": {"SLT-01": c_inputs["SLT-01"]}})
    art1 = dbg.artifact_for(digest(c_plan), st1)
    art2 = dbg.artifact_for(digest(c_plan), c_plan["steps"][1])
    assert _read(child_dir / "S01" / "artifact.json") == art1 and _read(child_dir / "S02" / "artifact.json") == art2
    assert (child_dir / "S02" / "artifact.json").read_bytes() == (root / PARENT_REL / "S02" / "artifact.json").read_bytes()
    assert c_run["steps"][0]["artifact_digest"] == digest(art1) and c_run["steps"][1]["artifact_digest"] == digest(art2)
    assert c_run["steps"][0]["inputs_digest"] == art1["inputs_digest"] and c_run["steps"][0]["params_digest"] == art1["params_digest"]
    result_sha = _sha(child_dir / "result.md")
    outputs_digest = digest({"result": result_sha, "steps": {"S01": digest(art1), "S02": digest(art2)}})
    assert rec["child"]["outputs_digest"] == outputs_digest == c_run["outputs"]["outputs_digest"] == res["replay"]["child"]["outputs_digest"]
    assert c_run["outputs"]["result_digest"] == result_sha
    assert c_run["inputs_digest"] == digest(c_inputs) and c_run["plan_digest"] == digest(c_plan)
    assert c_run["run_digest"] == digest({k: v for k, v in c_run.items() if k != "run_digest"})
    p_run = _read(root / PARENT_REL / "run.json")
    p_out = digest({"result": _sha(root / PARENT_REL / "result.md"), "steps": {s["id"]: s["artifact_digest"] for s in p_run["steps"]}})
    assert _ok(_cli(root, "diff", rid))["outputs"]["old_outputs_digest"] == p_out
    # child bundle digest independent
    files_sha = {p.relative_to(child_dir).as_posix(): _sha(p) for p in sorted(child_dir.rglob("*")) if p.is_file()}
    assert rec["child"]["digest"] == digest({"files": files_sha}) == rr._bundle_digest(child_dir)[0]
    assert rec["child"]["artifacts"] == [{"path": "result.md", "digest": result_sha, "bytes": (child_dir / "result.md").stat().st_size}] + [
        {"path": sid + "/artifact.json", "digest": _sha(child_dir / sid / "artifact.json"), "bytes": (child_dir / sid / "artifact.json").stat().st_size} for sid in ("S01", "S02")]
    v = _ok(_cli(root, "verify", rid))
    _schema("nf-run-replay-verify.schema.json", v)
    assert v["verified"] is True and v["issues"] == [] and all(v["checks"].values())
    assert v["parent_digest"] == rec["parent"]["digest"] and v["child_digest"] == rec["child"]["digest"] and v["outputs_digest"] == outputs_digest
    assert v["verify_digest"] == digest({k: vv for k, vv in v.items() if k != "verify_digest"})
    # child 被篡改 → verify/show/diff/promote 全 003 零写
    targets = ["S02/artifact.json", "inputs.json", "result.md", "run.json"]
    for rel in targets:
        fp = child_dir / rel
        orig = fp.read_bytes()
        try:
            if rel == "result.md":
                fp.write_bytes(orig + b"x")
            elif rel == "run.json":
                d = _read(fp); d["outputs"]["outputs_digest"] = "0" * 64; fp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            elif rel == "inputs.json":
                d = _read(fp); d["SLT-02"] = "tampered"; fp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            else:
                d = _read(fp); d["result_digest"] = "0" * 64; fp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            snap = _state(root)
            for cmd in (("verify", rid), ("show", rid), ("diff", rid)):
                _err(_cli(root, *cmd), "NF-RRP-003")
            _err(_cli(root, "promote", rid, "--confirm", "--by", "alice", "--reason", "ok", "--at", T1), "NF-RRP-003")
            assert _state(root) == snap
            assert not (root / "official-runs").exists() and not (root / "run-promotions").exists()
        finally:
            fp.write_bytes(orig)
    # 额外文件（未列入 bundle）→ 003 零写
    (child_dir / "extra.txt").write_text("extra", encoding="utf-8")
    snap = _state(root)
    try:
        _err(_cli(root, "verify", rid), "NF-RRP-003")
        assert _state(root) == snap
    finally:
        (child_dir / "extra.txt").unlink()
    assert _ok(_cli(root, "verify", rid))["verified"] is True


# --------------------------------------------------------------------------- Q08 promote gate

def test_q08_promote_requires_confirm_reason_and_named_human(tmp_path):
    root = _fresh(tmp_path)
    rid = _replay(root, CHANGE_SLOT)["replay_id"]
    before = _state(root)

    def bad(*args, code="NF-RRP-006"):
        _err(_cli(root, "promote", rid, *args), code)
        assert _state(root) == before, ("零写失败", args, code)
        assert not (root / "run-promotions").exists() and not (root / "official-runs").exists()

    bad("--by", "alice", "--reason", "ok", "--at", T1)  # 缺 confirm
    bad("--confirm", "--by", "alice", "--at", T1)  # 缺 reason
    bad("--confirm", "--by", "alice", "--reason", "   ", "--at", T1)  # 空 reason
    bad("--confirm", "--reason", "ok", "--at", T1)  # 缺 by
    for by in ("ai", "gpt-4", "auto", "system", "agent", "model", "GPT", "deepseek", "bot"):
        bad("--confirm", "--by", by, "--reason", "ok", "--at", T1)
    bad("--confirm", "--by-json", _js({"id": "x", "kind": "machine", "name": "X"}), "--reason", "ok", "--at", T1)
    bad("--confirm", "--by-json", _js({"id": "gpt", "kind": "human", "name": "GPT"}), "--reason", "ok", "--at", T1)
    bad("--confirm", "--by-json", _js({"id": "alice", "kind": "human", "name": "Alice", "extra": 1}), "--reason", "ok", "--at", T1)
    bad("--confirm", "--by-json", "{bad", "--reason", "ok", "--at", T1, code="NF-RRP-001")
    # 门禁先于读：未知 id + 缺 confirm 仍 006（零写）
    res = _cli(root, "promote", "rrp_0000000000000000", "--by", "alice", "--reason", "ok")
    _err(res, "NF-RRP-006")
    assert _state(root) == before
    # 合法：--by-json 具名人类 + role
    ok = _ok(_cli(root, "promote", rid, "--confirm", "--by-json", _js({"id": "alice", "kind": "human", "name": "Alice", "role": "editor"}), "--reason", "better output", "--at", T1))
    assert ok["already"] is False and ok["written"] is True and ok["changed"] is True
    promo = ok["promotion"]; ptr = ok["official"]
    _schema("nf-run-promotion.schema.json", promo)
    _schema("nf-run-replay-official.schema.json", ptr)
    assert promo["schema"] == "nf-run-promotion/1" and promo["by"] == {"id": "alice", "kind": "human", "name": "Alice", "role": "editor"}
    assert promo["reason"] == "better output" and promo["at"] == T1 and promo["previous_run_id"] is None
    assert promo["promotion_digest"] == digest({k: v for k, v in promo.items() if k != "promotion_digest"})
    assert ptr["official_digest"] == digest({k: v for k, v in ptr.items() if k != "official_digest"})
    assert _read(root / "run-promotions" / (promo["id"] + ".json")) == promo
    assert _read(root / "official-runs" / (ORDER_ID + ".json")) == ptr


# --------------------------------------------------------------------------- Q09 promote sets pointer, old run retained

def test_q09_promote_sets_official_pointer_and_keeps_old_run(tmp_path):
    root = _fresh(tmp_path)
    runs_before = _runs(root)
    rec = _replay(root, CHANGE_SLOT)["replay"]; rid = rec["id"]
    before_promote = _state(root)
    # 未 promote 不改 official 指针
    assert not (root / "official-runs").exists() and not (root / "run-promotions").exists()
    show0 = _ok(_cli(root, "show", rid))
    assert show0["official"]["is_official"] is False and show0["official"]["pointer"] is None and show0["promotions"] == []
    out = _promote(root, rid, at=T1, by="alice", reason="new result is better")
    promo = out["promotion"]; ptr = out["official"]
    assert out["replay_id"] == rid and out["promotion_id"] == promo["id"] and out["new_run_id"] == rec["child"]["run_id"]
    assert out["previous_run_id"] is None
    assert ptr["schema"] == "nf-official-run/1" and ptr["scope"] == ORDER_ID and ptr["order_id"] == ORDER_ID
    assert ptr["run_id"] == rec["child"]["run_id"] and ptr["run_path"] == rec["child"]["path"] and ptr["run_digest"] == rec["child"]["digest"]
    assert ptr["replay_id"] == rid and ptr["replay_digest"] == rec["replay_digest"] and ptr["promotion_id"] == promo["id"]
    assert ptr["previous_run_id"] is None and ptr["by"] == promo["by"] and ptr["at"] == T1 and ptr["reason"] == "new result is better"
    assert ptr["history"] == [{"promotion_id": promo["id"], "replay_id": rid, "new_run_id": rec["child"]["run_id"], "previous_run_id": None, "at": T1}]
    assert (root / "official-runs" / (ORDER_ID + ".json")).is_file()
    assert (root / "run-promotions" / (promo["id"] + ".json")).is_file()
    # 原 run 与所有 artifacts 字节未变、仍可查
    assert _runs(root) == runs_before
    assert (root / PARENT_REL / "run.json").is_file() and (root / PARENT_REL / "result.md").read_text(encoding="utf-8").count("32%") == 1
    assert (root / rec["child"]["path"] / "result.md").read_text(encoding="utf-8").count("48%") == 1
    # 可查询：show / list / verify
    show = _ok(_cli(root, "show", rid))
    assert show["official"]["is_official"] is True and show["official"]["pointer"] == ptr
    assert len(show["promotions"]) == 1 and show["promotions"][0] == promo
    ver = _ok(_cli(root, "verify", rid))
    assert ver["is_official"] is True and ver["promotions_checked"] == 1 and all(ver["checks"].values())
    lst = _ok(_cli(root, "list"))
    _schema("nf-run-replay-list.schema.json", lst)
    assert lst["count"] == 1 and lst["invalid_count"] == 0 and len(lst["officials"]) == 1 and lst["invalid_officials"] == []
    off = lst["officials"][0]
    assert off["scope"] == ORDER_ID and off["run_id"] == rec["child"]["run_id"] and off["replay_id"] == rid
    assert off["promotion_id"] == promo["id"] and off["previous_run_id"] is None and off["history_count"] == 1
    assert lst["replays"][0]["id"] == rid and lst["replays"][0]["parent_run_id"] == PARENT_RUN_ID and lst["replays"][0]["child_run_id"] == rec["child"]["run_id"]
    assert lst["replays"][0]["change"] == CHANGE_SLOT and lst["replays"][0]["order_id"] == ORDER_ID
    assert lst["list_digest"] == digest({k: v for k, v in lst.items() if k != "list_digest"})
    # promote 只新增 promotions/official 文件；原 run 与 replay/child 字节未被改写
    after = _state(root)
    for k, v in before_promote.items():
        assert after[k] == v, ("已有文件被改", k)
    new_keys = set(after) - set(before_promote)
    assert all(k in ("run-promotions", "official-runs") or k.startswith("run-promotions/") or k.startswith("official-runs/") for k in new_keys), new_keys


# --------------------------------------------------------------------------- Q10 idempotent / reselect / re-promote

def test_q10_repeat_promote_idempotent_reselect_and_repromote_keep_history(tmp_path):
    root = _fresh(tmp_path)
    ra = _replay(root, CHANGE_SLOT, at=T0); rb = _replay(root, CHANGE_PARAM, at=T0)
    rid_a, rid_b = ra["replay_id"], rb["replay_id"]
    pa = _promote(root, rid_a, at=T1, by="alice", reason="A better")
    promo_a = pa["promotion"]
    snap = _state(root)
    # 重复 promote 同一 replay：幂等，不写、不改字节（即使 --at/--reason 不同）
    again = _ok(_cli(root, "promote", rid_a, "--confirm", "--by", "bob", "--reason", "different words", "--at", T2))
    assert again["already"] is True and again["written"] is False and again["changed"] is False
    assert again["promotion_id"] == promo_a["id"] and again["promotion"] == promo_a and again["official"] == pa["official"]
    assert _state(root) == snap
    # 改选 B：新 promotion，previous_run_id=旧 official run；旧 promotion/旧 child 保留
    pb = _promote(root, rid_b, at=T2, by="bob", reason="B preferred")
    promo_b = pb["promotion"]; ptr_b = pb["official"]
    assert pb["already"] is False and promo_b["id"] != promo_a["id"]
    assert promo_b["previous_run_id"] == ra["child"]["run_id"] and promo_b["new_run_id"] == rb["child"]["run_id"]
    assert ptr_b["previous_run_id"] == ra["child"]["run_id"] and ptr_b["history"] == [
        {"promotion_id": promo_a["id"], "replay_id": rid_a, "new_run_id": ra["child"]["run_id"], "previous_run_id": None, "at": T1},
        {"promotion_id": promo_b["id"], "replay_id": rid_b, "new_run_id": rb["child"]["run_id"], "previous_run_id": ra["child"]["run_id"], "at": T2},
    ]
    assert (root / "run-promotions" / (promo_a["id"] + ".json")).is_file()
    assert (root / "run-promotions" / (promo_b["id"] + ".json")).is_file()
    assert (root / ra["child"]["path"] / "result.md").is_file() and (root / rb["child"]["path"] / "result.md").is_file()
    show_a = _ok(_cli(root, "show", rid_a))
    assert show_a["official"]["is_official"] is False and show_a["official"]["pointer"]["run_id"] == rb["child"]["run_id"]
    assert len(show_a["promotions"]) == 1 and show_a["promotions"][0] == promo_a
    assert _ok(_cli(root, "show", rid_b))["official"]["is_official"] is True
    # 改回 A：追加第三条 promotion，previous=B；旧记录全保留
    pa2 = _promote(root, rid_a, at=T3, by="alice", reason="rollback to A")
    promo_a2 = pa2["promotion"]; ptr_a2 = pa2["official"]
    assert pa2["already"] is False and promo_a2["id"] != promo_a["id"]
    assert promo_a2["previous_run_id"] == rb["child"]["run_id"] and promo_a2["new_run_id"] == ra["child"]["run_id"]
    assert [h["promotion_id"] for h in ptr_a2["history"]] == [promo_a["id"], promo_b["id"], promo_a2["id"]]
    assert [h["previous_run_id"] for h in ptr_a2["history"]] == [None, ra["child"]["run_id"], rb["child"]["run_id"]]
    assert all((root / "run-promotions" / (x["id"] + ".json")).is_file() for x in (promo_a, promo_b, promo_a2))
    assert _read(root / "run-promotions" / (promo_a["id"] + ".json")) == promo_a  # 旧记录原样
    assert _read(root / "run-promotions" / (promo_b["id"] + ".json")) == promo_b
    assert _read(root / "run-promotions" / (promo_a2["id"] + ".json")) == promo_a2
    show_a2 = _ok(_cli(root, "show", rid_a))
    assert show_a2["official"]["is_official"] is True and len(show_a2["promotions"]) == 2
    assert [x["id"] for x in show_a2["promotions"]] == sorted([promo_a["id"], promo_a2["id"]], key=lambda x: next(p["at"] for p in (promo_a, promo_a2) if p["id"] == x))
    ver_a = _ok(_cli(root, "verify", rid_a)); ver_b = _ok(_cli(root, "verify", rid_b))
    assert ver_a["verified"] and ver_b["verified"] and ver_a["promotions_checked"] == 2 and ver_b["promotions_checked"] == 1
    assert ver_a["is_official"] is True and ver_b["is_official"] is False
    lst = _ok(_cli(root, "list"))
    assert lst["count"] == 2 and len(lst["officials"]) == 1 and lst["officials"][0]["history_count"] == 3
    assert lst["officials"][0]["run_id"] == ra["child"]["run_id"] and lst["officials"][0]["previous_run_id"] == rb["child"]["run_id"]
    # 原源 run 始终未变
    assert _runs(root) == {k: v for k, v in _state(FX_ROOT).items() if k.startswith("runs/")}


# --------------------------------------------------------------------------- Q11 stale source / stale current official

def test_q11_stale_source_and_stale_current_official_fail_closed(tmp_path):
    root = _fresh(tmp_path)
    ra = _replay(root, CHANGE_SLOT, at=T0); rb = _replay(root, CHANGE_PARAM, at=T0)
    rid_a, rid_b = ra["replay_id"], rb["replay_id"]
    pa = _promote(root, rid_a, at=T1)
    # 1) 源 run 被改：旧 replay 的 verify/show/diff/promote 全部 004 零写
    src = root / PARENT_REL / "result.md"
    orig = src.read_bytes()
    snap = None
    try:
        src.write_bytes(orig + b"stale")
        snap = _state(root)
        for cmd in (("verify", rid_a), ("show", rid_a), ("diff", rid_a)):
            _err(_cli(root, *cmd), "NF-RRP-004")
            assert _state(root) == snap
        _err(_cli(root, "promote", rid_a, "--confirm", "--by", "alice", "--reason", "ok", "--at", T2), "NF-RRP-004")
        _err(_cli(root, "promote", rid_b, "--confirm", "--by", "alice", "--reason", "ok", "--at", T2), "NF-RRP-004")
        assert _state(root) == snap
        lst = _ok(_cli(root, "list"))
        assert lst["count"] == 0 and lst["invalid_count"] == 2 and {x["code"] for x in lst["invalid"]} == {"NF-RRP-004"}
        # official 指针本身仍摘要完好；list 的 officials 仍显示当前指针；旧指针指向的 child 未改
        assert len(lst["officials"]) == 1 and lst["officials"][0]["run_id"] == ra["child"]["run_id"]
    finally:
        src.write_bytes(orig)
    # 恢复源后旧 replay 再次有效（stale 是实时判定）
    assert _ok(_cli(root, "verify", rid_a))["verified"] is True
    # 2) 当前 official 指向的 child run 被改：promote 另一个 replay B → 004 零写（不覆盖 official）
    off_file = root / "official-runs" / (ORDER_ID + ".json")
    off_before = off_file.read_bytes()
    cf = root / ra["child"]["path"] / "result.md"
    c_orig = cf.read_bytes()
    try:
        cf.write_bytes(c_orig + b"tampered-current")
        snap = _state(root)
        _err(_cli(root, "promote", rid_b, "--confirm", "--by", "alice", "--reason", "switch to B", "--at", T2), "NF-RRP-004")
        assert _state(root) == snap and off_file.read_bytes() == off_before
        assert not any(p.stem != pa["promotion"]["id"] for p in (root / "run-promotions").glob("*.json"))
    finally:
        cf.write_bytes(c_orig)
    # 恢复后可改选 B
    pb = _promote(root, rid_b, at=T4, reason="switch to B")
    assert pb["already"] is False and pb["promotion"]["previous_run_id"] == ra["child"]["run_id"]
    assert _ok(_cli(root, "verify", rid_a))["is_official"] is False
    assert _ok(_cli(root, "verify", rid_b))["is_official"] is True
    # 3) 缺失源目录也 stale 004（不 500）
    # 不删 fixture；重命名根 runs 目录再恢复（本测试自建临时目录）
    runs_dir = root / "runs"
    moved = root / "runs-moved"
    runs_dir.rename(moved)
    try:
        snap = _state(root)
        _err(_cli(root, "verify", rid_a), "NF-RRP-004")
        assert _state(root) == snap
    finally:
        moved.rename(runs_dir)
    assert _ok(_cli(root, "verify", rid_a))["verified"] is True


# --------------------------------------------------------------------------- Q12 tamper matrix record/child/promotion/official

def test_q12_tamper_matrix_record_child_promotion_official_and_list_invalid(tmp_path):
    root = _fresh(tmp_path)
    ra = _replay(root, CHANGE_SLOT, at=T0); rid = ra["replay_id"]
    pa = _promote(root, rid, at=T1)
    rec_path = root / "run-replays" / (rid + ".json")
    child_dir = root / ra["child"]["path"]
    promo = pa["promotion"]; promo_path = root / "run-promotions" / (promo["id"] + ".json")
    off_path = root / "official-runs" / (ORDER_ID + ".json")
    rec_orig = rec_path.read_bytes(); promo_orig = promo_path.read_bytes(); off_orig = off_path.read_bytes()

    def tamper_fail(path: Path, mutate, expect="NF-RRP-003", check_diff=True):
        orig = path.read_bytes()
        try:
            doc = _read(path)
            new = mutate(copy.deepcopy(doc))
            path.write_bytes(json.dumps(new if new is not None else doc, ensure_ascii=False).encode("utf-8"))
            snap = _state(root)
            cmds = [("verify", rid), ("show", rid)] + ([("diff", rid)] if check_diff else [])
            for cmd in cmds:
                _err(_cli(root, *cmd), expect)
            _err(_cli(root, "promote", rid, "--confirm", "--by", "alice", "--reason", "ok", "--at", T2), expect)
            assert _state(root) == snap, ("tamper 后写盘", path.name, expect)
        finally:
            path.write_bytes(orig)
        assert _ok(_cli(root, "verify", rid))["verified"] is True

    def resign(rec, field):
        rec[field] = digest({k: v for k, v in rec.items() if k != field})
        return rec

    # record tamper：改 change.new（schema 仍合法）→ 003
    tamper_fail(rec_path, lambda d: {**d, "change": {**d["change"], "new": "hacked"}})
    # 重签 replay_digest 也逃不过 child lineage/重算 → 003
    def mutate_and_resign(d):
        d["change"]["new"] = "hacked"
        return resign(d, "replay_digest")
    tamper_fail(rec_path, mutate_and_resign)
    # 改 parent.digest 并重签 → 004 stale
    def parent_digest_bad(d):
        d["parent"]["digest"] = "0" * 64
        return resign(d, "replay_digest")
    tamper_fail(rec_path, parent_digest_bad, expect="NF-RRP-004")
    # 改 child.digest / outputs_digest 并重签 replay_digest → 003
    def child_digest_bad(d):
        d["child"]["digest"] = "0" * 64
        return resign(d, "replay_digest")
    tamper_fail(rec_path, child_digest_bad)
    def outputs_digest_bad(d):
        d["child"]["outputs_digest"] = "0" * 64
        return resign(d, "replay_digest")
    tamper_fail(rec_path, outputs_digest_bad)
    # record 额外字段（closed schema）→ 003
    tamper_fail(rec_path, lambda d: {**d, "extra": 1})
    # 改 child 的 result / artifact / run.json / plan.json / inputs.json → 003
    # result.md 是文本，单独处理
    rf = child_dir / "result.md"; ro = rf.read_bytes()
    try:
        rf.write_bytes(ro + b"tamper")
        snap = _state(root)
        _err(_cli(root, "verify", rid), "NF-RRP-003"); assert _state(root) == snap
    finally:
        rf.write_bytes(ro)
    tamper_fail(child_dir / "S01" / "artifact.json", lambda d: {**d, "result_digest": "0" * 64})
    tamper_fail(child_dir / "run.json", lambda d: {**d, "parent_run_id": "rr_0000000000000000"})
    tamper_fail(child_dir / "run.json", lambda d: {**d, "run_digest": "0" * 64})
    tamper_fail(child_dir / "plan.json", lambda d: {**d, "settings": {"seed": 7}})
    tamper_fail(child_dir / "inputs.json", lambda d: {**d, "SLT-02": "changed"})
    # promotion 记录 tamper：改 reason → 003；改 new_run_id 并重签 promotion_digest → 003
    tamper_fail(promo_path, lambda d: {**d, "reason": "tampered reason"}, check_diff=False)
    def promo_new_run_bad(d):
        d["new_run_id"] = "rr_0000000000000000"
        return resign(d, "promotion_digest")
    tamper_fail(promo_path, promo_new_run_bad, check_diff=False)
    # official 指针 tamper：改 run_id → 003；改 run_id 并重签 official_digest → 003（promotion/run 不符）
    tamper_fail(off_path, lambda d: {**d, "run_id": "rr_0000000000000000"}, check_diff=False)
    def off_resign_bad(d):
        d["run_id"] = "rr_0000000000000000"
        return resign(d, "official_digest")
    tamper_fail(off_path, off_resign_bad, check_diff=False)
    # 坏 JSON replay 记录：show/verify 003；list 不静默跳过 → invalid 带 code；promote 003 零写
    rec_path.write_bytes(b"{broken-json")
    try:
        snap = _state(root)
        _err(_cli(root, "verify", rid), "NF-RRP-003"); assert _state(root) == snap
        _err(_cli(root, "show", rid), "NF-RRP-003"); assert _state(root) == snap
        _err(_cli(root, "promote", rid, "--confirm", "--by", "alice", "--reason", "ok", "--at", T2), "NF-RRP-003"); assert _state(root) == snap
        lst = _ok(_cli(root, "list"))
        assert lst["count"] == 0 and lst["invalid_count"] == 1
        assert lst["invalid"][0]["file"] == rid + ".json" and lst["invalid"][0]["code"] == "NF-RRP-003" and lst["invalid"][0]["message"]
    finally:
        rec_path.write_bytes(rec_orig)
    assert _ok(_cli(root, "verify", rid))["verified"] is True
    assert _read(rec_path)["id"] == rid and _read(promo_path)["id"] == promo["id"] and _read(off_path)["run_id"] == ra["child"]["run_id"]


# --------------------------------------------------------------------------- Q13 CLI human/docs/list empty

def test_q13_cli_human_list_empty_docs_81_and_plan_10(tmp_path):
    root = _fresh(tmp_path)
    # 空 store list 只读不建目录
    lst0 = _ok(_cli(root, "list"))
    assert lst0["count"] == 0 and lst0["replays"] == [] and lst0["officials"] == [] and lst0["invalid"] == [] and lst0["invalid_officials"] == []
    assert not (root / "run-replays").exists() and not (root / "replayed-runs").exists()
    assert not (root / "run-promotions").exists() and not (root / "official-runs").exists()
    h = _cli(root, "replay", "--run", PARENT_RUN_ID, "--change", _js(CHANGE_SLOT), "--by", "human-tester", "--at", T0, human=True)
    assert h.returncode == 0 and "replay rrp_" in h.stdout and "one change slot $.slot_values.SLT-01" in h.stdout
    assert "parent: " + PARENT_RUN_ID in h.stdout and "child: rr_" in h.stdout and "lineage: " + PARENT_RUN_ID in h.stdout
    assert "already=false" in h.stdout and "written=true" in h.stdout
    rid = _ok(_cli(root, "list"))["replays"][0]["id"]
    h = _cli(root, "show", rid, human=True)
    assert h.returncode == 0 and "show " + rid in h.stdout and "parent: " + PARENT_RUN_ID in h.stdout
    assert "child: rr_" in h.stdout and "change: slot" in h.stdout and "lineage: " + PARENT_RUN_ID in h.stdout
    assert "official: is_official=false" in h.stdout and "promotions: 0" in h.stdout
    h = _cli(root, "diff", rid, human=True)
    assert h.returncode == 0 and "diff " + rid in h.stdout and "result.md: changed=true" in h.stdout and "text replace:" in h.stdout
    assert "S01" in h.stdout and "steps: changed=1 unchanged=1 total=2" in h.stdout and "outputs_digest:" in h.stdout
    h = _cli(root, "verify", rid, human=True)
    assert h.returncode == 0 and "verified=true" in h.stdout and "issues=0" in h.stdout and "checks:" in h.stdout and "parent_digest=" in h.stdout
    h = _cli(root, "promote", rid, "--confirm", "--by", "alice", "--reason", "human flow", "--at", T1, human=True)
    assert h.returncode == 0 and "promote " + rid in h.stdout and "promotion=rpm_" in h.stdout and "official[" + ORDER_ID + "]" in h.stdout
    assert "by: alice <alice>" in h.stdout and "human flow" in h.stdout and "history=1" in h.stdout
    h = _cli(root, "list", human=True)
    assert h.returncode == 0 and "list replays=1 invalid=0 officials=1" in h.stdout and "official[" + ORDER_ID + "]" in h.stdout
    assert rid in h.stdout and "parent=" + PARENT_RUN_ID in h.stdout and "child=rr_" in h.stdout and "$.slot_values.SLT-01" in h.stdout
    # --root 可放在子命令之后（leaf 亦接受）
    res = run_cli("--json", "run-replay", "verify", rid, "--root", str(root))
    assert _ok(res)["verified"] is True
    # --change @file 也支持
    chfile = tmp_path / "change.json"
    chfile.write_text(_js({**CHANGE_SLOT, "new": NEW.replace("48%", "52%")}), encoding="utf-8")
    res = _ok(_cli(root, "replay", "--run", PARENT_RUN_ID, "--change", "@" + str(chfile), "--at", T2))
    assert res["already"] is False and res["replay"]["change"]["new"].endswith("52%。\n第二行：其余行保持不变。\n")
    # docs CLI §81 + 方案 §10
    docs = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 81." in docs and "nf run-replay" in docs and "nf-run-replay/1" in docs and "test_v7_19_e2e.py" in docs
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "V7-19" in plan_text and "test_v7_19_e2e.py" in plan_text and "S1–S5" in plan_text
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383  # 子目录 schema 不改顶层计数


# --------------------------------------------------------------------------- Q14 determinism / perf / regression

def test_q14_determinism_performance_and_regression(tmp_path):
    # 两个独立副本按相同 at/by 走同一流程 → 所有 digest/id/字节一致
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    roots = []
    results = []
    for name in ("a", "b"):
        root = tmp_path / name / "root"
        shutil.copytree(FX_ROOT, root)
        ra = _replay(root, CHANGE_SLOT, at=T0, by="tester")
        rb = _replay(root, CHANGE_PARAM, at=T0, by="tester")
        d = _ok(_cli(root, "diff", ra["replay_id"]))
        v = _ok(_cli(root, "verify", ra["replay_id"]))
        pa = _promote(root, ra["replay_id"], at=T1, by="alice", reason="A")
        pb = _promote(root, rb["replay_id"], at=T2, by="bob", reason="B")
        results.append({"ra": ra["replay"], "rb": rb["replay"], "diff": d, "verify": v, "pa": pa, "pb": pb})
        roots.append(root)
    a, b = results
    for k in ("id", "replay_digest", "lineage"):
        assert a["ra"][k] == b["ra"][k] and a["rb"][k] == b["rb"][k], k
    assert a["ra"]["child"] == b["ra"]["child"] and a["rb"]["child"] == b["rb"]["child"]
    assert a["diff"]["diff_digest"] == b["diff"]["diff_digest"] and a["verify"]["verify_digest"] == b["verify"]["verify_digest"]
    assert a["pa"]["promotion"]["promotion_digest"] == b["pa"]["promotion"]["promotion_digest"]
    assert a["pb"]["promotion"]["promotion_digest"] == b["pb"]["promotion"]["promotion_digest"] and a["pb"]["official"]["official_digest"] == b["pb"]["official"]["official_digest"]
    assert a["pb"]["promotion"]["id"] == b["pb"]["promotion"]["id"] and a["pb"]["official"]["history"] == b["pb"]["official"]["history"]
    # 两副本 child 文件字节逐字节相同
    ra_id = a["ra"]["child"]["run_id"]
    fa = {p.relative_to(roots[0] / "replayed-runs" / ra_id).as_posix(): _sha(p) for p in sorted((roots[0] / "replayed-runs" / ra_id).rglob("*")) if p.is_file()}
    fb = {p.relative_to(roots[1] / "replayed-runs" / ra_id).as_posix(): _sha(p) for p in sorted((roots[1] / "replayed-runs" / ra_id).rglob("*")) if p.is_file()}
    assert fa == fb and len(fa) == 6
    # 引擎 15 轮只读（verify+diff+show+list）< 15s
    root = roots[0]; rid = a["ra"]["id"]
    t0 = time.perf_counter()
    for _ in range(15):
        assert rr.verify_replay(root, rid)["verified"] is True
        assert rr.diff_replay(root, rid)["changed"] is True
        assert rr.show_replay(root, rid)["replay_id"] == rid
        assert rr.list_replays(root)["count"] == 2
    engine_elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_19_e2e.engine_elapsed.max", budget_ms=15000.0, metric="max", samples_ms=[(engine_elapsed) * 1000.0], environment=_perf_env))
    # CLI 主流程（replay→diff→verify→promote→show/list）< 30s
    t0 = time.perf_counter()
    r = _replay(root, CHANGE_SLOT, at=T0)
    rid2 = r["replay_id"]
    _ok(_cli(root, "diff", rid2)); _ok(_cli(root, "verify", rid2))
    _ok(_cli(root, "promote", rid2, "--confirm", "--by", "alice", "--reason", "perf", "--at", T4))
    _ok(_cli(root, "show", rid2)); _ok(_cli(root, "list"))
    cli_elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_19_e2e.cli_elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(cli_elapsed) * 1000.0], environment=_perf_env))
    # 回归：V7-14 debug_session 的 artifact_for/step_inputs_digest 原语义仍在（fixture 源 artifact 可直接对账）
    run = _read(root / PARENT_REL / "run.json"); plan = _read(root / PARENT_REL / "plan.json")
    for row, pstep in zip(run["steps"], plan["steps"]):
        assert dbg.artifact_for(run["plan_digest"], pstep) == _read(root / PARENT_REL / row["artifact"])
        assert dbg.step_inputs_digest(pstep) == "a" * 64 if pstep["id"] == "S01" else dbg.step_inputs_digest(pstep) == "b" * 64
    # V7-18 tbd-draft 与 V7-14 debug-session CLI 仍可用（help 回归）
    for legacy in ("tbd-draft", "debug-session", "run-replay"):
        res = run_cli(legacy, "--help")
        assert res.returncode == 0 and legacy in res.stdout
    perf_gate.enforce(perf_results)
