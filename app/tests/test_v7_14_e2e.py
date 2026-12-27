"""V7-14 逐步执行 / 调试装配（nf-debug-session/1）e2e（14 道）。

覆盖 S1–S5：closed schema/夹具/错误码；从真实 nf-assembly-plan/2 步骤定义 start（快照+digest、active、cursor=0、
全 pending、幂等 already、拒覆盖、缺 confirm 零写）；show 下一步/槽位值中间产物/上一输出/只读；step 只执行 cursor 的
下一步并立刻暂停、不越游标、旧 revision 零写；完整走查与每步 input/output digest 可复算（artifact_for 公式）；skip；
edit params 重走输出变化+旧 attempt/outputs 保留；edit 槽位值重走+坏 edit 零改；history attempts 一致；failed 前置态
与 edit 恢复；正式区树哈希前后不变（只写 debug-sessions/）；步骤同源（plan 快照/step 字段/公式/gate 拒绝/stale）；
tamper 003 / 语义 002 / stale 004 / revision 冲突 008 / 缺文件 005；abort 终态、human、40 步性能、docs §76 / 方案 §10、回归。
"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import debug_session as dbg  # noqa: E402
from nf_app.canonical import digest, loads_strict  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-14_STEP_DEBUG_ASSEMBLY_TOP_BENCHMARK.md"
DS_SCHEMA_DIR = SCHEMA_DIR / "debug-session"
SESSION_SCHEMA = DS_SCHEMA_DIR / "nf-debug-session.schema.json"
SHOW_SCHEMA = DS_SCHEMA_DIR / "nf-debug-session-show.schema.json"
VERIFY_SCHEMA = DS_SCHEMA_DIR / "nf-debug-session-verify.schema.json"
PLAN_V2_SCHEMA = SCHEMA_DIR / "nf-assembly-plan-v2.schema.json"
FX = REPO / "app" / "fixtures" / "debug-session"
PLAN_FIX = FX / "valid" / "plan-debug-demo.json"
INPUTS_FIX = FX / "valid" / "inputs-demo.json"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
INPUTS = json.loads(INPUTS_FIX.read_text(encoding="utf-8"))
PLAN_DOC = json.loads(PLAN_FIX.read_text(encoding="utf-8"))
PLAN_DIGEST = digest(PLAN_DOC)
SID_DEFAULT = "dbg_" + PLAN_DIGEST[:16]


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("debug-session", "--root", str(root)) if human else ("--json", "debug-session", "--root", str(root))
    return run_cli(*prefix, *args)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:800])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:800])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _js(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _schema(path: Path, obj) -> None:
    Draft202012Validator(_read(path)).validate(obj)


def _resign(session: dict) -> dict:
    session["debug_digest"] = digest({k: v for k, v in session.items() if k != "debug_digest"})
    return session


def _formal(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): _sha(p) for p in sorted(root.rglob("*"))
            if p.is_file() and not p.relative_to(root).as_posix().startswith("debug-sessions/")}


def _all(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): _sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def _debug(root: Path) -> dict:
    d = root / "debug-sessions"
    if not d.exists():
        return {}
    return {p.relative_to(root).as_posix(): _sha(p) for p in sorted(d.rglob("*")) if p.is_file()}


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    root.mkdir(parents=True)
    (root / "plan.json").write_bytes(PLAN_FIX.read_bytes())
    (root / "orders").mkdir()
    (root / "orders" / "po-demo.json").write_bytes(b'{"id":"po-demo","state":"released"}\n')
    (root / "runs").mkdir()
    (root / "runs" / "run-demo.json").write_bytes(b'{"run_id":"run-demo","status":"completed"}\n')
    (root / "artifacts").mkdir()
    (root / "artifacts" / "result.md").write_bytes(b"# formal artifact sentinel\n")
    return root


def _start(root: Path, inputs=None, sid=None, confirm: bool = True) -> dict:
    if inputs is None:
        inputs = copy.deepcopy(INPUTS)
    return dbg.start_session(root, root / "plan.json", inputs=inputs, session_id=sid, confirm=confirm)


def _step(root: Path, sid: str, rev=None) -> dict:
    return dbg.step_session(root, sid, expect_revision=rev, confirm=True)


def _rust_artifact(plan_digest: str, plan_step: dict, params: dict) -> dict:
    """测试侧独立按 Rust ops/run.rs 的公式复算（不调 dbg.artifact_for）。"""
    eff = copy.deepcopy(plan_step)
    eff["params"] = params
    declared = eff.get("inputs_digest")
    if isinstance(declared, str) and declared:
        inputs_digest = declared
    else:
        inputs_digest = digest({"inputs": eff.get("inputs", []), "outputs": eff.get("outputs", []),
                                "params": eff.get("params", {}), "executor": eff.get("executor"),
                                "module": eff.get("module")})
    params_digest = digest(params)
    result_digest = digest({"plan_digest": plan_digest, "step": eff["id"], "node": eff.get("node"),
                            "executor": eff.get("executor"), "inputs_digest": inputs_digest,
                            "params_digest": params_digest})
    return {"schema": "nf-step-artifact/1", "step": eff["id"], "node": eff.get("node"),
            "executor": eff.get("executor"), "inputs_digest": inputs_digest,
            "params_digest": params_digest, "result_digest": result_digest}


# --------------------------------------------------------------------------- q01
def test_q01_schemas_fixtures_help_and_error_codes(tmp_path):
    for path in (SESSION_SCHEMA, SHOW_SCHEMA, VERIFY_SCHEMA):
        sch = _read(path)
        Draft202012Validator.check_schema(sch)
        assert sch["additionalProperties"] is False, path.name
    ssch = _read(SESSION_SCHEMA)
    assert {"schema", "id", "revision", "status", "cursor", "source", "steps", "slot_values", "history", "debug_digest"} <= set(ssch["required"])
    assert ssch["properties"]["status"]["enum"] == ["active", "completed", "aborted"]
    stepdef = ssch["$defs"]["step"]
    assert stepdef["additionalProperties"] is False
    assert {"index", "step_id", "name", "status", "attempt", "inputs", "inputs_digest", "outputs",
            "outputs_digest", "error", "skip_reason"} <= set(stepdef["required"])
    assert stepdef["properties"]["status"]["enum"] == ["pending", "done", "skipped", "failed"]
    assert ssch["$defs"]["history"]["properties"]["action"]["enum"] == ["start", "step", "skip", "edit", "abort"]
    assert ssch["$defs"]["cell"]["properties"]["source"]["enum"] == ["unbound", "input", "edit", "step"]
    # 真实 nf-assembly-plan/2 夹具过真实 schema + 自身 digest 可复算
    plan_validator = Draft202012Validator(_read(PLAN_V2_SCHEMA))
    plan = _read(PLAN_FIX)
    plan_validator.validate(plan)
    assert plan["schema"] == "nf-assembly-plan/2" and len(plan["steps"]) == 3 and len(plan["slots"]) == 4
    assert plan["digest"] == digest({k: v for k, v in plan.items() if k != "digest"})
    for bad in ("plan-unknown-executor.json", "plan-extra-field.json"):
        assert list(plan_validator.iter_errors(_read(FX / "invalid" / bad))), bad
    gate = _read(FX / "invalid" / "plan-with-gate.json")
    plan_validator.validate(gate)  # 形状合法但含 gate；由 start 语义拒绝
    root = _root(tmp_path)
    r = _start(root, inputs=json.loads(INPUTS_FIX.read_text(encoding="utf-8")))
    _schema(SESSION_SCHEMA, r["session"])
    exits = {"NF-DBG-001": 1, "NF-DBG-002": 1, "NF-DBG-003": 3, "NF-DBG-004": 3, "NF-DBG-005": 2,
             "NF-DBG-006": 1, "NF-DBG-007": 1, "NF-DBG-008": 3, "NF-DBG-009": 3}
    for code, ex in exits.items():
        assert code in CODES and CODES[code]["exit"] == ex and CODES[code]["severity"] == "error", code
        assert CODES[code]["message"] and CODES[code]["fix"]
    h = run_cli("debug-session", "--help")
    assert h.returncode == 0 and "debug-session" in h.stdout
    for sub in ("start", "step", "show", "skip", "edit", "abort", "verify"):
        hs = run_cli("debug-session", sub, "--help")
        assert hs.returncode == 0 and sub in hs.stdout, (sub, hs.stderr[:300])
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383


# --------------------------------------------------------------------------- q02
def test_q02_start_paused_at_zero_idempotent_refuse_overwrite(tmp_path):
    root = _root(tmp_path)
    before_formal = _formal(root)
    before_all = _all(root)
    r = _ok(_cli(root, "start", str(root / "plan.json"), "--inputs", _js(INPUTS), "--confirm"))
    assert r["schema"] == "nf-debug-session-operation/1" and r["action"] == "start"
    assert r["status"] == "created" and r["written"] is True
    s = r["session"]
    _schema(SESSION_SCHEMA, s)
    assert s["id"] == SID_DEFAULT and r["session_id"] == SID_DEFAULT
    assert s["status"] == "active" and s["cursor"] == 0 and s["revision"] == 1
    assert len(s["steps"]) == 3 and [st["status"] for st in s["steps"]] == ["pending", "pending", "pending"]
    assert [st["attempt"] for st in s["steps"]] == [0, 0, 0]
    assert all(st["inputs"] is None and st["outputs"] is None and st["inputs_digest"] is None and st["outputs_digest"] is None for st in s["steps"])
    assert s["source"]["kind"] == "assembly_plan" and s["source"]["id"] == "pipe-debug-demo"
    assert s["source"]["schema"] == "nf-assembly-plan/2" and s["source"]["digest"] == PLAN_DIGEST
    assert s["source"]["plan"] == PLAN_DOC and Path(s["source"]["path"]) == (root / "plan.json").resolve()
    assert s["source"]["inputs"] == INPUTS
    assert s["history"][0]["action"] == "start" and s["history"][0]["revision"] == 1 and len(s["history"]) == 1
    assert s["debug_digest"] == digest({k: v for k, v in s.items() if k != "debug_digest"})
    sv = s["slot_values"]
    assert set(sv) == {"SLT-01", "SLT-02", "SLT-03", "SLT-04"}
    assert sv["SLT-01"]["bound"] is True and sv["SLT-01"]["source"] == "input" and sv["SLT-01"]["value"] == INPUTS["SLT-01"]
    assert sv["SLT-01"]["value_digest"] == digest(INPUTS["SLT-01"])
    assert all(sv[n]["bound"] is False and sv[n]["source"] == "unbound" and sv[n]["value"] is None for n in ("SLT-02", "SLT-03", "SLT-04"))
    # 只写 debug-sessions/<id>.json；正式区字节不变，源计划不变
    assert _formal(root) == before_formal
    assert set(_all(root)) - set(before_all) == {"debug-sessions/%s.json" % SID_DEFAULT}
    p = root / "debug-sessions" / (SID_DEFAULT + ".json")
    b0 = p.read_bytes()
    # 幂等 already：同来源同初始 inputs，不重写
    r2 = _ok(_cli(root, "start", str(root / "plan.json"), "--inputs", _js(INPUTS), "--confirm"))
    assert r2["status"] == "already" and r2["written"] is False and r2["changed"] is False
    assert r2["session"]["debug_digest"] == s["debug_digest"] and p.read_bytes() == b0
    # 缺 --confirm → NF-DBG-006 零写
    env = _err(_cli(root, "start", str(root / "plan.json"), "--inputs", _js(INPUTS)), "NF-DBG-006")
    assert env["result"] is None and p.read_bytes() == b0 and set(_all(root)) == set(before_all) | {"debug-sessions/%s.json" % SID_DEFAULT}
    # 同 id 不同 inputs → 拒绝覆盖零写
    _err(_cli(root, "start", str(root / "plan.json"), "--inputs", _js({"SLT-01": "different"}), "--confirm"), "NF-DBG-002")
    assert p.read_bytes() == b0
    # 未知槽位 → NF-DBG-002 零写（连目录/文件都不新建）
    _err(_cli(root, "start", str(root / "plan.json"), "--id", "dbg_other01", "--inputs", _js({"NOPE": 1}), "--confirm"), "NF-DBG-002")
    assert _debug(root) == {"debug-sessions/%s.json" % SID_DEFAULT: _sha(p)}
    # 坏 inputs JSON → NF-DBG-006 零写
    _err(_cli(root, "start", str(root / "plan.json"), "--id", "dbg_other02", "--inputs", "{bad", "--confirm"), "NF-DBG-006")
    assert _debug(root) == {"debug-sessions/%s.json" % SID_DEFAULT: _sha(p)}


# --------------------------------------------------------------------------- q03
def test_q03_show_next_slots_last_output_readonly(tmp_path):
    root = _root(tmp_path)
    sid = _start(root)["session"]["id"]
    tree0 = _all(root)
    sh = _ok(_cli(root, "show", sid))
    _schema(SHOW_SCHEMA, sh)
    assert sh["schema"] == "nf-debug-session-show/1" and sh["session_id"] == sid
    assert sh["status"] == "active" and sh["cursor"] == 0 and sh["revision"] == 1
    assert sh["next_step"]["index"] == 0 and sh["next_step"]["step_id"] == "S01" and sh["next_step"]["retry"] is False
    assert sh["current"]["step_id"] == "S01" and sh["last_output"] is None
    assert sh["progress"] == {"total": 3, "done": 0, "skipped": 0, "failed": 0, "pending": 3}
    assert sh["slot_values"]["SLT-01"]["bound"] is True and sh["slot_values"]["SLT-02"]["source"] == "unbound"
    assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    assert _all(root) == tree0, "show 必须只读零写"
    _step(root, sid)
    tree1 = _all(root)
    sh2 = _ok(_cli(root, "show", sid))
    sess = _read(root / "debug-sessions" / (sid + ".json"))
    assert sh2["next_step"]["index"] == 1 and sh2["next_step"]["step_id"] == "S02"
    assert sh2["current"]["step_id"] == "S02" and sh2["last_output"]["step_id"] == "S01"
    assert sh2["last_output"]["outputs_digest"] == sess["steps"][0]["outputs_digest"]
    assert sh2["last_output"]["outputs"] == sess["steps"][0]["outputs"]
    c2 = sh2["slot_values"]["SLT-02"]
    assert c2["bound"] is True and c2["source"] == "step" and c2["from_step"] == "S01" and c2["from_output"] == "SLT-02"
    assert c2["value"] == sess["steps"][0]["outputs"]  # 中间产物投影
    assert c2["artifact_digest"] == c2["value_digest"] == sess["steps"][0]["outputs_digest"] == digest(c2["value"])
    assert sh2["slot_values"]["SLT-03"]["source"] == "unbound" and sh2["progress"]["done"] == 1 and sh2["progress"]["pending"] == 2
    assert sh2["show_digest"] == digest({k: v for k, v in sh2.items() if k != "show_digest"})
    assert _all(root) == tree1, "show 必须只读零写"
    h = _cli(root, "show", sid, human=True)
    assert h.returncode == 0
    for tok in ("status=active", "cursor=1/3", "next: #1 S02", "slot[SLT-02] bound=True source=step",
                "last_output: S01 attempt=1", "outputs_digest=", "intermediate SLT-02 ← S01.SLT-02", "只读"):
        assert tok in h.stdout, (tok, h.stdout[:1200])


# --------------------------------------------------------------------------- q04
def test_q04_step_executes_only_next_and_pauses(tmp_path):
    root = _root(tmp_path)
    r = _ok(_cli(root, "start", str(root / "plan.json"), "--inputs", _js(INPUTS), "--confirm"))
    sid = r["session_id"]
    before_formal = _formal(root)
    p = root / "debug-sessions" / (sid + ".json")
    r1 = _ok(_cli(root, "step", sid, "--confirm"))
    s1 = r1["session"]
    _schema(SESSION_SCHEMA, s1)
    assert r1["action"] == "step" and r1["step_index"] == 0 and r1["step_id"] == "S01"
    assert s1["status"] == "active" and s1["cursor"] == 1 and s1["revision"] == 2
    assert [st["status"] for st in s1["steps"]] == ["done", "pending", "pending"]
    assert [st["attempt"] for st in s1["steps"]] == [1, 0, 0]
    st0 = s1["steps"][0]
    assert st0["inputs"]["resolved"]["SLT-01"]["value"] == INPUTS["SLT-01"]
    assert st0["inputs"]["missing"] == [] and st0["inputs"]["definition_digest"] == st0["outputs"]["inputs_digest"]
    assert st0["inputs_digest"] == digest(st0["inputs"]) and st0["outputs_digest"] == digest(st0["outputs"])
    assert st0["outputs"]["schema"] == "nf-step-artifact/1" and st0["outputs"]["step"] == "S01"
    assert s1["steps"][1]["inputs"] is None and s1["steps"][2]["outputs"] is None
    assert s1["slot_values"]["SLT-02"]["source"] == "step" and s1["slot_values"]["SLT-03"]["source"] == "unbound"
    assert [h["action"] for h in s1["history"]] == ["start", "step"]
    # 再走一步：只执行 S02，仍暂停
    r2 = _ok(_cli(root, "step", sid, "--confirm"))
    s2 = r2["session"]
    assert r2["step_id"] == "S02" and s2["cursor"] == 2 and s2["status"] == "active"
    assert [st["status"] for st in s2["steps"]] == ["done", "done", "pending"]
    assert s2["steps"][0]["outputs_digest"] == st0["outputs_digest"]  # 前一步不被重算
    assert s2["steps"][2]["attempt"] == 0 and s2["steps"][2]["outputs"] is None
    assert _formal(root) == before_formal
    # 缺 confirm → NF-DBG-006 零写
    b = p.read_bytes()
    _err(_cli(root, "step", sid), "NF-DBG-006")
    assert p.read_bytes() == b
    # 旧 revision → NF-DBG-008 exit 3 零写
    _err(_cli(root, "step", sid, "--expect-revision", "2", "--confirm"), "NF-DBG-008")
    assert p.read_bytes() == b
    # 正确 revision 才推进
    r3 = _ok(_cli(root, "step", sid, "--expect-revision", "3", "--confirm"))
    assert r3["session"]["status"] == "completed" and r3["session"]["cursor"] == 3
    # 不能越过 cursor：新会话 cursor=0 时不能 edit 后续步
    root2 = _root(tmp_path / "leap")
    s_other = _start(root2)["session"]["id"]
    p2 = root2 / "debug-sessions" / (s_other + ".json")
    b2 = p2.read_bytes()
    env = _err(_cli(root2, "edit", s_other, "--at", "S02", "--params", _js({"style": "x"}), "--confirm"), "NF-DBG-002")
    assert env["result"] is None and p2.read_bytes() == b2


# --------------------------------------------------------------------------- q05
def test_q05_full_walkthrough_and_per_step_digests(tmp_path):
    root = _root(tmp_path)
    sid = _start(root)["session"]["id"]
    for i in range(3):
        r = _step(root, sid)
        assert r["session"]["cursor"] == i + 1 and r["session"]["status"] == ("completed" if i == 2 else "active")
    s = _read(root / "debug-sessions" / (sid + ".json"))
    _schema(SESSION_SCHEMA, s)
    assert s["status"] == "completed" and s["cursor"] == 3 == len(s["steps"])
    assert [st["status"] for st in s["steps"]] == ["done", "done", "done"]
    assert [st["attempt"] for st in s["steps"]] == [1, 1, 1]
    for i, st in enumerate(s["steps"]):
        ps = PLAN_DOC["steps"][i]
        assert st["step_id"] == ps["id"] and st["executor"] == ps["executor"] and st["node"] == ps["node"]
        assert st["params"] == ps.get("params", {})
        # 每步 input/output digest 可复算
        assert st["inputs_digest"] == digest(st["inputs"])
        assert st["outputs_digest"] == digest(st["outputs"])
        # 与 Rust ops/run.rs 同公式（测试侧独立复算）
        expected = _rust_artifact(PLAN_DIGEST, ps, st["params"])
        assert st["outputs"] == expected
        assert st["outputs"]["inputs_digest"] == st["inputs"]["definition_digest"] == dbg.step_inputs_digest(dbg.effective_step(ps, st["params"]))
        assert st["outputs"]["params_digest"] == digest(st["params"])
        assert st["outputs"]["result_digest"] == digest({"plan_digest": PLAN_DIGEST, "step": st["step_id"],
                                                          "node": st["node"], "executor": st["executor"],
                                                          "inputs_digest": st["outputs"]["inputs_digest"],
                                                          "params_digest": st["outputs"]["params_digest"]})
    # 槽位值：输入 → step 来源中间产物 SLT-02/03/04
    sv = s["slot_values"]
    assert sv["SLT-01"]["source"] == "input"
    for i, slot in enumerate(("SLT-02", "SLT-03", "SLT-04")):
        c = sv[slot]
        assert c["bound"] is True and c["source"] == "step" and c["from_step"] == "S0%d" % (i + 1) and c["from_output"] == slot
        assert c["value"] == s["steps"][i]["outputs"]
        assert c["artifact_digest"] == c["value_digest"] == s["steps"][i]["outputs_digest"] == digest(c["value"])
    # verify 报告
    v = _ok(_cli(root, "verify", sid))
    _schema(VERIFY_SCHEMA, v)
    assert v["schema"] == "nf-debug-session-verify/1" and v["verified"] is True and v["issues"] == []
    assert v["checks"] == {"schema": True, "digest": True, "source": True, "cursor_status": True, "steps": True,
                           "digests": True, "artifacts": True, "slots": True, "history": True}
    assert v["steps_checked"] == 3 and v["attempts_checked"] == 3
    assert v["session_digest"] == s["debug_digest"]
    assert v["verify_digest"] == digest({k: val for k, val in v.items() if k != "verify_digest"})
    # completed 后 step / abort → NF-DBG-009 零写
    p = root / "debug-sessions" / (sid + ".json")
    b = p.read_bytes()
    _err(_cli(root, "step", sid, "--confirm"), "NF-DBG-009")
    _err(_cli(root, "abort", sid, "--confirm"), "NF-DBG-009")
    _err(_cli(root, "skip", sid, "--confirm"), "NF-DBG-009")
    assert p.read_bytes() == b
    # verify 只读零写
    tree = _all(root)
    _ok(_cli(root, "verify", sid))
    assert _all(root) == tree


# --------------------------------------------------------------------------- q06
def test_q06_skip_marks_skipped_without_executing_and_advances(tmp_path):
    root = _root(tmp_path)
    before_formal = _formal(root)
    sid = _start(root)["session"]["id"]
    _step(root, sid)
    p = root / "debug-sessions" / (sid + ".json")
    b = p.read_bytes()
    _err(_cli(root, "skip", sid, "--reason", "x"), "NF-DBG-006")  # 缺 confirm
    _err(_cli(root, "skip", sid, "--reason", "", "--confirm"), "NF-DBG-006")
    assert p.read_bytes() == b
    r = _ok(_cli(root, "skip", sid, "--reason", "审阅跳过：直接发布", "--confirm"))
    s = r["session"]
    _schema(SESSION_SCHEMA, s)
    assert s["cursor"] == 2 and s["status"] == "active" and s["revision"] == 3
    st1 = s["steps"][1]
    assert st1["status"] == "skipped" and st1["skip_reason"] == "审阅跳过：直接发布"
    assert st1["attempt"] == 0 and st1["outputs"] is None and st1["outputs_digest"] is None
    assert st1["inputs"] is None and st1["inputs_digest"] is None and st1["error"] is None
    assert s["steps"][0]["status"] == "done" and s["steps"][2]["status"] == "pending"
    assert s["slot_values"]["SLT-03"]["source"] == "unbound"  # S02 未执行，没有产物
    assert s["history"][-1]["action"] == "skip" and s["history"][-1]["skip_reason"] == "审阅跳过：直接发布"
    assert s["history"][-1]["outputs"] is None
    assert _formal(root) == before_formal
    # S03 需要 SLT-03（被跳过的 S02 才产出）→ step 失败 NF-DBG-007，不偷偷借用
    env = _err(_cli(root, "step", sid, "--confirm"), "NF-DBG-007")
    sf = env["result"]["session"]
    assert sf["steps"][2]["status"] == "failed" and sf["steps"][2]["attempt"] == 1
    assert sf["steps"][2]["inputs"]["missing"] == ["SLT-03"] and sf["cursor"] == 2
    assert sf["steps"][1]["status"] == "skipped" and sf["status"] == "active"
    v = _ok(_cli(root, "verify", sid))
    assert v["verified"] is True and v["attempts_checked"] == 2
    # skip 掉 failed 的 S03 → completed
    r2 = _ok(_cli(root, "skip", sid, "--reason", "也跳过发布", "--confirm"))
    s2 = r2["session"]
    assert s2["status"] == "completed" and s2["cursor"] == 3
    assert [st["status"] for st in s2["steps"]] == ["done", "skipped", "skipped"]
    assert s2["steps"][2]["skip_reason"] == "也跳过发布" and s2["steps"][2]["error"] is None
    assert s2["steps"][2]["attempt"] == 1  # attempt 不因 skip 改变
    v2 = _ok(_cli(root, "verify", sid))
    assert v2["verified"] is True
    _err(_cli(root, "skip", sid, "--reason", "again", "--confirm"), "NF-DBG-009")
    # human 输出含 skipped/reason
    root2 = _root(tmp_path / "human")
    sid2 = _start(root2)["session"]["id"]
    hs = _cli(root2, "skip", sid2, "--reason", "先不跑", "--confirm", human=True)
    assert hs.returncode == 0 and "skipped" in hs.stdout and "先不跑" in hs.stdout and "cursor=1/3" in hs.stdout
    assert _formal(root) == before_formal


# --------------------------------------------------------------------------- q07
def test_q07_edit_params_reruns_changes_output_and_keeps_old_attempt(tmp_path):
    root = _root(tmp_path)
    sid = _start(root)["session"]["id"]
    s0 = _step(root, sid)["session"]
    old0 = copy.deepcopy(s0["steps"][0]["outputs"])
    old_dg = s0["steps"][0]["outputs_digest"]
    p = root / "debug-sessions" / (sid + ".json")
    b = p.read_bytes()
    _err(_cli(root, "edit", sid, "--at", "S01", "--params", _js({"tone": "温暖"})), "NF-DBG-006")
    assert p.read_bytes() == b
    r = _ok(_cli(root, "edit", sid, "--at", "S01", "--params", _js({"tone": "温暖", "level": 3}), "--confirm"))
    s = r["session"]
    _schema(SESSION_SCHEMA, s)
    st = s["steps"][0]
    assert st["status"] == "done" and st["attempt"] == 2 and st["params"] == {"tone": "温暖", "level": 3}
    assert st["outputs_digest"] != old_dg and st["outputs"]["params_digest"] == digest({"tone": "温暖", "level": 3})
    assert st["outputs"] == _rust_artifact(PLAN_DIGEST, PLAN_DOC["steps"][0], {"tone": "温暖", "level": 3})
    assert st["inputs"]["resolved"]["SLT-01"]["value"] == INPUTS["SLT-01"]
    assert s["cursor"] == 1 and s["status"] == "active" and [x["status"] for x in s["steps"]] == ["done", "pending", "pending"]
    hist = s["history"]
    old_events = [h for h in hist if h["action"] == "step" and h["step_index"] == 0 and h["attempt"] == 1]
    assert len(old_events) == 1 and old_events[0]["outputs"] == old0 and old_events[0]["outputs_digest"] == old_dg
    assert old_events[0]["outputs_digest"] != st["outputs_digest"]
    edit_ev = [h for h in hist if h["action"] == "edit"][-1]
    ed = edit_ev["edit"]
    assert ed["at_index"] == 0 and ed["at_step_id"] == "S01" and ed["params_before"] == {"tone": "冷静"}
    assert ed["params_after"] == {"tone": "温暖", "level": 3} and ed["rerun"] is True
    assert any(r_entry["index"] == 0 and r_entry["from_status"] == "done" and r_entry["outputs"] == old0 and
               r_entry["outputs_digest"] == old_dg for r_entry in ed["reset"])
    new_events = [h for h in hist if h["action"] == "step" and h["step_index"] == 0 and h["attempt"] == 2]
    assert len(new_events) == 1 and new_events[0]["outputs"] == st["outputs"] and new_events[0]["outputs_digest"] == st["outputs_digest"]
    assert hist[-1]["action"] == "step" and hist[-1]["attempt"] == 2
    assert _schema(SESSION_SCHEMA, s) is None
    v = _ok(_cli(root, "verify", sid))
    assert v["verified"] is True and v["attempts_checked"] == 2
    # 继续 S02/S03 → completed
    _step(root, sid)
    s3 = _step(root, sid)["session"]
    assert s3["status"] == "completed" and [x["attempt"] for x in s3["steps"]] == [2, 1, 1]
    old_s01 = s3["steps"][0]["outputs_digest"]
    old_s02 = s3["steps"][1]["outputs_digest"]
    old_s03 = s3["steps"][2]["outputs_digest"]
    # completed 后 --at S02 重走：S02 重跑 attempt=2，S03 重置 pending（attempt 保留 1）
    r4 = _ok(_cli(root, "edit", sid, "--at", "S02", "--params", _js({"style": "rich"}), "--confirm"))
    s4 = r4["session"]
    assert [x["status"] for x in s4["steps"]] == ["done", "done", "pending"]
    assert [x["attempt"] for x in s4["steps"]] == [2, 2, 1]
    assert s4["steps"][0]["outputs_digest"] == old_s01  # 之前步骤原样
    assert s4["steps"][1]["outputs_digest"] != old_s02 and s4["steps"][1]["params"] == {"style": "rich"}
    assert s4["steps"][2]["outputs"] is None and s4["steps"][2]["outputs_digest"] is None
    assert s4["cursor"] == 2 and s4["status"] == "active"
    ed4 = [h for h in s4["history"] if h["action"] == "edit"][-1]["edit"]
    assert [r_entry["index"] for r_entry in ed4["reset"]] == [1, 2]
    assert ed4["reset"][0]["outputs_digest"] == old_s02 and ed4["reset"][1]["outputs_digest"] == old_s03
    assert ed4["reset"][1]["outputs"] == _rust_artifact(PLAN_DIGEST, PLAN_DOC["steps"][2], {"format": "md"})
    assert s4["slot_values"]["SLT-03"]["source"] == "step" and s4["slot_values"]["SLT-04"]["source"] == "unbound"
    assert _ok(_cli(root, "verify", sid))["verified"] is True
    s5 = _step(root, sid)["session"]
    assert s5["status"] == "completed" and [x["attempt"] for x in s5["steps"]] == [2, 2, 2]
    # artifact 投影只由步骤定义/params/plan_digest 决定（同源公式）：S03 params 未变 → outputs_digest 不变；
    # 上游 S02 的改变进入 S03 的 inputs 槽位快照（SLT-03 的 artifact_digest=新 S02 outputs_digest）。
    assert s5["steps"][2]["outputs_digest"] == old_s03
    assert s5["steps"][2]["inputs"]["resolved"]["SLT-03"]["artifact_digest"] == s5["steps"][1]["outputs_digest"] != old_s02
    v5 = _ok(_cli(root, "verify", sid))
    assert v5["verified"] is True and v5["attempts_checked"] == 6
    # human edit 输出保留旧 attempt 说明
    he = _cli(root, "edit", sid, "--at", "S03", "--slot", "SLT-03=" + _js("edited-input"), "--confirm", human=True)
    assert he.returncode == 0 and "attempt=3" in he.stdout and "旧 attempt/outputs 保留在 history" in he.stdout


# --------------------------------------------------------------------------- q08
def test_q08_edit_slots_rerun_and_invalid_edit_zero_change(tmp_path):
    root = _root(tmp_path)
    sid = _start(root, inputs={})["session"]["id"]
    p = root / "debug-sessions" / (sid + ".json")
    env = _err(_cli(root, "step", sid, "--confirm"), "NF-DBG-007")
    assert env["result"]["session"]["steps"][0]["status"] == "failed" and env["result"]["session"]["steps"][0]["attempt"] == 1
    b = p.read_bytes()
    failed_inputs_digest = env["result"]["session"]["steps"][0]["inputs_digest"]
    bad = [
        (("edit", sid, "--slot", "SLT-99=1", "--confirm"), "NF-DBG-002"),
        (("edit", sid, "--slot", "SLT-01=notjson", "--confirm"), "NF-DBG-006"),
        (("edit", sid, "--slot", "SLT-01", "--confirm"), "NF-DBG-006"),
        (("edit", sid, "--params", "[1,2]", "--confirm"), "NF-DBG-006"),
        (("edit", sid, "--params", "{bad", "--confirm"), "NF-DBG-006"),
        (("edit", sid, "--at", "S03", "--slot", "SLT-01=" + _js("x"), "--confirm"), "NF-DBG-002"),
        (("edit", sid, "--at", "S99", "--slot", "SLT-01=" + _js("x"), "--confirm"), "NF-DBG-002"),
        (("edit", sid, "--at", "S01", "--confirm"), "NF-DBG-006"),
        (("edit", sid, "--slot", "SLT-01=" + _js("x")), "NF-DBG-006"),
    ]
    for args, code in bad:
        _err(_cli(root, *args), code)
        assert p.read_bytes() == b, args
    # 合法 edit 槽位：绑定 SLT-01 → 重走 S01 attempt=2 done，inputs 快照反映新值
    r = _ok(_cli(root, "edit", sid, "--slot", "SLT-01=" + _js("补绑的新输入"), "--confirm"))
    s = r["session"]
    _schema(SESSION_SCHEMA, s)
    st = s["steps"][0]
    assert st["status"] == "done" and st["attempt"] == 2 and st["error"] is None
    assert st["inputs"]["resolved"]["SLT-01"]["value"] == "补绑的新输入" and st["inputs"]["missing"] == []
    assert st["inputs_digest"] != failed_inputs_digest
    assert s["slot_values"]["SLT-01"]["source"] == "edit" and s["slot_values"]["SLT-01"]["value"] == "补绑的新输入"
    assert s["slot_values"]["SLT-01"]["value_digest"] == digest("补绑的新输入")
    assert s["slot_values"]["SLT-02"]["source"] == "step" and s["slot_values"]["SLT-02"]["from_step"] == "S01"
    assert s["cursor"] == 1 and s["status"] == "active"
    assert s["history"][-2]["action"] == "edit" and s["history"][-1]["action"] == "step" and s["history"][-1]["attempt"] == 2
    failed_ev = [h for h in s["history"] if h["action"] == "step" and h["to_status"] == "failed"][0]
    assert failed_ev["attempt"] == 1 and failed_ev["inputs_digest"] == failed_inputs_digest and failed_ev["error"]["code"] == "NF-DBG-007"
    assert _ok(_cli(root, "verify", sid))["verified"] is True
    # edit params 也改输出
    dg_before = st["outputs_digest"]
    r2 = _ok(_cli(root, "edit", sid, "--at", "S01", "--params", _js({"tone": "温暖"}), "--confirm"))
    st2 = r2["session"]["steps"][0]
    assert st2["attempt"] == 3 and st2["outputs_digest"] != dg_before
    assert st2["outputs"]["params_digest"] == digest({"tone": "温暖"})
    assert r2["session"]["slot_values"]["SLT-01"]["source"] == "edit"  # 槽位仍保留编辑值
    assert _ok(_cli(root, "verify", sid))["verified"] is True
    # 未知槽位/无效 --slot 在 cmd 层报错 human 也带 fix
    h = _cli(root, "edit", sid, "--slot", "SLT-99=1", "--confirm", human=True)
    assert h.returncode == 1 and "NF-DBG-002" in h.stderr + h.stdout


# --------------------------------------------------------------------------- q09
def test_q09_history_attempts_preserved_across_skip_failed_edit(tmp_path):
    root = _root(tmp_path)
    sid = _start(root)["session"]["id"]
    _step(root, sid)                        # S01 done attempt 1
    dbg.skip_session(root, sid, reason="跳过审阅", confirm=True)   # S02 skipped
    try:
        _step(root, sid)                    # S03 缺 SLT-03 → failed attempt 1
        raise AssertionError("expected failure")
    except AppError as exc:
        assert exc.code == "NF-DBG-007" and exc.result is not None
        assert exc.result["session"]["steps"][2]["status"] == "failed"
    # 给 S03 编辑槽位 SLT-03 → 从 S03（failed）重置并重走 attempt 2 done → completed
    r = dbg.edit_session(root, sid, at="S03", slots={"SLT-03": {"from": "edit", "text": "人工补齐"}}, confirm=True)
    s = r["session"]
    _schema(SESSION_SCHEMA, s)
    assert s["status"] == "completed" and s["cursor"] == 3
    assert [x["status"] for x in s["steps"]] == ["done", "skipped", "done"]
    assert [x["attempt"] for x in s["steps"]] == [1, 0, 2]
    hist = s["history"]
    assert [h["action"] for h in hist] == ["start", "step", "skip", "step", "edit", "step"]
    assert [h["seq"] for h in hist] == [1, 2, 3, 4, 5, 6] and [h["revision"] for h in hist] == [1, 2, 3, 4, 5, 6]
    assert s["revision"] == 6 == len(hist)
    assert hist[1]["attempt"] == 1 and hist[1]["to_status"] == "done"
    assert hist[2]["action"] == "skip" and hist[2]["skip_reason"] == "跳过审阅" and hist[2]["outputs"] is None
    assert hist[3]["to_status"] == "failed" and hist[3]["error"]["code"] == "NF-DBG-007" and hist[3]["outputs"] is None
    ed = hist[4]["edit"]
    assert ed["at_index"] == 2 and [x["index"] for x in ed["reset"]] == [2] and ed["reset"][0]["from_status"] == "failed"
    assert ed["reset"][0]["attempt"] == 1 and ed["reset"][0]["outputs"] is None
    assert list(ed["slots_after"]) == ["SLT-03"] and ed["slots_after"]["SLT-03"]["source"] == "edit"
    assert hist[5]["attempt"] == 2 and hist[5]["to_status"] == "done"
    s03_events = [h for h in hist if h["action"] == "step" and h["step_index"] == 2]
    assert [h["attempt"] for h in s03_events] == [1, 2]
    assert s03_events[0]["error"]["code"] == "NF-DBG-007" and s03_events[1]["outputs_digest"] == s["steps"][2]["outputs_digest"]
    assert s["slot_values"]["SLT-01"]["source"] == "input" and s["slot_values"]["SLT-02"]["source"] == "step"
    assert s["slot_values"]["SLT-03"]["source"] == "edit" and s["slot_values"]["SLT-03"]["value"] == {"from": "edit", "text": "人工补齐"}
    assert s["slot_values"]["SLT-04"]["source"] == "step" and s["slot_values"]["SLT-04"]["from_step"] == "S03"
    v = _ok(_cli(root, "verify", sid))
    assert v["verified"] is True and v["attempts_checked"] == 3
    # 按 history 重放槽位值与当前一致：手工复算
    assert s["history"][-1]["outputs_digest"] == s["steps"][2]["outputs_digest"]


# --------------------------------------------------------------------------- q10
def test_q10_failed_step_precondition_and_edit_recovery(tmp_path):
    root = _root(tmp_path)
    sid = _start(root, inputs={})["session"]["id"]
    env = _err(_cli(root, "step", sid, "--confirm"), "NF-DBG-007")
    s = env["result"]["session"]
    _schema(SESSION_SCHEMA, s)
    st = s["steps"][0]
    assert s["status"] == "active" and s["cursor"] == 0 and s["revision"] == 2
    assert st["status"] == "failed" and st["attempt"] == 1
    assert st["error"]["code"] == "NF-DBG-007" and "SLT-01" in st["error"]["message"] and st["error"]["fix"]
    assert st["inputs"]["missing"] == ["SLT-01"] and st["inputs"]["resolved"]["SLT-01"]["bound"] is False
    assert st["outputs"] is None and st["outputs_digest"] is None and st["inputs_digest"] == digest(st["inputs"])
    assert [x["status"] for x in s["steps"]] == ["failed", "pending", "pending"]
    assert s["slot_values"]["SLT-01"]["source"] == "unbound" and s["history"][-1]["to_status"] == "failed"
    sh = _ok(_cli(root, "show", sid))
    assert sh["next_step"]["retry"] is True and sh["next_step"]["step_id"] == "S01" and sh["last_output"] is None
    assert sh["progress"] == {"total": 3, "done": 0, "skipped": 0, "failed": 1, "pending": 2}
    # 再 step 只重试 cursor 的 failed 步（attempt=2），不跳到 S02
    env2 = _err(_cli(root, "step", sid, "--confirm"), "NF-DBG-007")
    s2 = env2["result"]["session"]
    assert s2["steps"][0]["attempt"] == 2 and s2["steps"][0]["status"] == "failed"
    assert s2["steps"][1]["status"] == "pending" and s2["steps"][1]["attempt"] == 0
    assert _ok(_cli(root, "verify", sid))["verified"] is True
    # skip 掉 failed → 前进；再 edit --at S01 补绑定，S01 重新执行 attempt=3 done
    s3 = _ok(_cli(root, "skip", sid, "--reason", "先过这一关", "--confirm"))["session"]
    assert s3["steps"][0]["status"] == "skipped" and s3["cursor"] == 1 and s3["steps"][0]["error"] is None
    r = _ok(_cli(root, "edit", sid, "--at", "S01", "--slot", "SLT-01=" + _js("恢复输入"), "--confirm"))
    s4 = r["session"]
    assert s4["steps"][0]["status"] == "done" and s4["steps"][0]["attempt"] == 3 and s4["cursor"] == 1
    assert [x["status"] for x in s4["steps"]] == ["done", "pending", "pending"]
    assert s4["slot_values"]["SLT-02"]["source"] == "step"
    assert len([h for h in s4["history"] if h["action"] == "step" and h["step_index"] == 0]) == 3
    v = _ok(_cli(root, "verify", sid))
    assert v["verified"] is True and v["attempts_checked"] == 3
    # human show 显示 failed/retry 状态
    root2 = _root(tmp_path / "human")
    sid2 = _start(root2, inputs={})["session"]["id"]
    hf = _cli(root2, "step", sid2, "--confirm", human=True)
    assert hf.returncode == 1 and "NF-DBG-007" in hf.stderr + hf.stdout
    hshow = _cli(root2, "show", sid2, human=True)
    assert hshow.returncode == 0 and "retry=True" in hshow.stdout and "failed" in hshow.stdout


# --------------------------------------------------------------------------- q11
def test_q11_formal_tree_untouched_full_workflow(tmp_path):
    root = _root(tmp_path)
    formal0 = _formal(root)
    plan_sha = _sha(root / "plan.json")
    order_sha = _sha(root / "orders" / "po-demo.json")
    run_sha = _sha(root / "runs" / "run-demo.json")
    art_sha = _sha(root / "artifacts" / "result.md")
    sid = _ok(_cli(root, "start", str(root / "plan.json"), "--inputs", _js(INPUTS), "--confirm"))["session_id"]
    _ok(_cli(root, "step", sid, "--confirm"))
    _ok(_cli(root, "edit", sid, "--at", "S01", "--params", _js({"tone": "温暖"}), "--confirm"))
    _ok(_cli(root, "show", sid))
    _ok(_cli(root, "verify", sid))
    _ok(_cli(root, "skip", sid, "--reason", "调试中跳过", "--confirm"))
    _ok(_cli(root, "abort", sid, "--reason", "调试结束", "--confirm"))
    assert _formal(root) == formal0, "正式区/源计划必须字节不变"
    assert _sha(root / "plan.json") == plan_sha and _sha(root / "orders" / "po-demo.json") == order_sha
    assert _sha(root / "runs" / "run-demo.json") == run_sha and _sha(root / "artifacts" / "result.md") == art_sha
    assert set(_all(root)) - set(formal0) == {"debug-sessions/%s.json" % sid}, "只允许新增 debug 会话文件"
    assert not (root / "debug-sessions" / (sid + ".lock")).exists()
    assert not [p for p in (root / "debug-sessions").iterdir() if ".tmp-" in p.name]
    assert not (root / "orders").joinpath(sid).exists() and not (root / "runs").joinpath(sid).exists()
    sess = _read(root / "debug-sessions" / (sid + ".json"))
    assert sess["source"]["plan"] == PLAN_DOC, "调试只读源计划快照，不改源计划"
    assert Path(sess["source"]["path"]) == (root / "plan.json").resolve()
    assert _ok(_cli(root, "verify", sid))["verified"] is True  # aborted 仍可只读回查
    assert _formal(root) == formal0


# --------------------------------------------------------------------------- q12
def test_q12_same_step_definitions_and_shared_contract(tmp_path):
    root = _root(tmp_path)
    r = _start(root)
    s = r["session"]
    assert s["source"]["plan"] == PLAN_DOC  # 步骤定义不是另写一份，而是真实计划快照
    assert len(s["steps"]) == len(PLAN_DOC["steps"]) == 3
    for i, (st, ps) in enumerate(zip(s["steps"], PLAN_DOC["steps"])):
        assert st["index"] == i and st["step_id"] == ps["id"]
        assert st["executor"] == ps["executor"] and st["node"] == ps["node"] and st["module"] == ps.get("module")
        assert st["params"] == ps.get("params", {}) and st["name"] == (ps.get("module") or "%s@%s" % (ps["executor"], ps["node"]))
    # 走一步：outputs 必须等于测试侧按 Rust 公式独立复算的结果
    ss = _step(root, s["id"])["session"]
    st0 = ss["steps"][0]
    assert st0["outputs"] == _rust_artifact(PLAN_DIGEST, PLAN_DOC["steps"][0], PLAN_DOC["steps"][0]["params"])
    assert st0["outputs"] == dbg.artifact_for(PLAN_DIGEST, dbg.effective_step(PLAN_DOC["steps"][0], st0["params"]))
    assert st0["outputs"]["inputs_digest"] == dbg.step_inputs_digest(dbg.effective_step(PLAN_DOC["steps"][0], st0["params"]))
    assert st0["outputs"]["inputs_digest"] == digest({"inputs": ["SLT-01"], "outputs": ["SLT-02"],
                                                       "params": {"tone": "冷静"}, "executor": "module",
                                                       "module": "mod-outline"})
    # gate/粒度/未知 executor/多余字段 → start 拒绝且零写
    for bad, code in (("plan-with-gate.json", "NF-DBG-002"), ("plan-granularity-slot.json", "NF-DBG-002"),
                      ("plan-unknown-executor.json", "NF-DBG-002"), ("plan-extra-field.json", "NF-DBG-002")):
        root_b = _root(tmp_path / bad.replace(".json", ""))
        (root_b / "badplan.json").write_bytes((FX / "invalid" / bad).read_bytes())
        before = _all(root_b)
        with pytest.raises(AppError) as ei:
            dbg.start_session(root_b, root_b / "badplan.json", inputs=INPUTS, session_id="dbg_badplan01", confirm=True)
        assert ei.value.code == code, bad
        assert _all(root_b) == before, bad
        assert ei.value.message and ei.value.fix
    # 源计划被改 → stale fail-closed（show/step/verify 全部 NF-DBG-004 exit 3，零写）
    root2 = _root(tmp_path / "stale")
    sid2 = _start(root2)["session"]["id"]
    _step(root2, sid2)
    p2 = root2 / "debug-sessions" / (sid2 + ".json")
    b0 = p2.read_bytes()
    plan2 = root2 / "plan.json"
    orig = plan2.read_text(encoding="utf-8")
    plan2.write_text(orig.replace("冷静", "热情"), encoding="utf-8")
    for args in (("show", sid2), ("verify", sid2), ("step", sid2, "--confirm")):
        _err(_cli(root2, *args), "NF-DBG-004")
    assert p2.read_bytes() == b0
    plan2.write_text(orig, encoding="utf-8")
    assert _ok(_cli(root2, "verify", sid2))["verified"] is True
    plan2.unlink()
    _err(_cli(root2, "show", sid2), "NF-DBG-004")


# --------------------------------------------------------------------------- q13
def test_q13_tamper_semantic_stale_and_revision_conflict(tmp_path):
    root = _root(tmp_path)
    sid = _start(root)["session"]["id"]
    _step(root, sid)
    p = root / "debug-sessions" / (sid + ".json")
    raw = p.read_text(encoding="utf-8")
    good = json.loads(raw)
    # 1) tamper outputs 但不重算 debug_digest → NF-DBG-003 exit 3，零写
    d = copy.deepcopy(good)
    d["steps"][0]["outputs"]["result_digest"] = "0" * 64
    p.write_text(_js(d) + "\n", encoding="utf-8")
    tampered_bytes = p.read_bytes()
    for args in (("show", sid), ("verify", sid), ("step", sid, "--confirm")):
        env = _err(_cli(root, *args), "NF-DBG-003")
        assert env["error"]["code"] == "NF-DBG-003" and env["exit"] == 3
    assert p.read_bytes() == tampered_bytes
    # 2) 重签但语义坏（done 改 pending 保留 attempt/outputs）→ verify NF-DBG-002 exit 1 + report
    d2 = copy.deepcopy(good)
    d2["steps"][0]["status"] = "pending"
    _resign(d2)
    p.write_text(_js(d2) + "\n", encoding="utf-8")
    env2 = _err(_cli(root, "verify", sid), "NF-DBG-002")
    rep = env2["result"]
    _schema(VERIFY_SCHEMA, rep)
    assert rep["verified"] is False and rep["issues"] and rep["checks"]["schema"] is True
    assert rep["checks"]["digest"] is True and rep["checks"]["steps"] is False
    # 3) 重签但 outputs 与 artifact_for 不符 → verify artifacts=False
    d3 = copy.deepcopy(good)
    d3["steps"][0]["outputs"]["params_digest"] = "f" * 64
    d3["steps"][0]["outputs_digest"] = digest(d3["steps"][0]["outputs"])
    _resign(d3)
    p.write_text(_js(d3) + "\n", encoding="utf-8")
    env3 = _err(_cli(root, "verify", sid), "NF-DBG-002")
    assert env3["result"]["checks"]["artifacts"] is False and env3["result"]["verified"] is False
    # 恢复干净快照
    p.write_text(raw, encoding="utf-8")
    assert _ok(_cli(root, "verify", sid))["verified"] is True
    # 4) revision 冲突 → NF-DBG-008 exit 3 零写
    b = p.read_bytes()
    env4 = _err(_cli(root, "step", sid, "--expect-revision", "99", "--confirm"), "NF-DBG-008")
    assert env4["exit"] == 3 and p.read_bytes() == b
    # 5) 不存在的 id → NF-DBG-005 exit 2
    for args in (("show", "dbg_missing01"), ("verify", "dbg_missing01"), ("step", "dbg_missing01", "--confirm")):
        env5 = _err(_cli(root, *args), "NF-DBG-005")
        assert env5["exit"] == 2
    # 6) 坏 id → NF-DBG-006；坏 JSON 会话文件 → NF-DBG-003 exit 3
    _err(_cli(root, "show", "../evil"), "NF-DBG-006")
    (root / "debug-sessions" / "dbg_badjson01.json").write_text("{not json", encoding="utf-8")
    env6 = _err(_cli(root, "show", "dbg_badjson01"), "NF-DBG-003")
    assert env6["exit"] == 3
    # 7) --file 视图同样 tamper fail-closed；缺 --file → NF-DBG-005
    f = root / "copy-session.json"
    f.write_text(_js(good) + "\n", encoding="utf-8")
    assert _ok(_cli(root, "show", "--file", str(f)))["session_id"] == sid
    assert _ok(_cli(root, "verify", "--file", str(f)))["verified"] is True
    _err(_cli(root, "show", "--file", str(root / "nope.json")), "NF-DBG-005")
    _err(_cli(root, "show", sid, "--file", str(f)), "NF-DBG-006")


# --------------------------------------------------------------------------- q14
def test_q14_abort_human_perf_docs_and_regression(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _root(tmp_path)
    sid = _start(root)["session"]["id"]
    _step(root, sid)
    p = root / "debug-sessions" / (sid + ".json")
    before = _formal(root)
    r = _ok(_cli(root, "abort", sid, "--reason", "停止调试", "--confirm"))
    sa = r["session"]
    _schema(SESSION_SCHEMA, sa)
    assert sa["status"] == "aborted" and sa["cursor"] == 1 and sa["steps"][0]["status"] == "done"
    assert sa["history"][-1]["action"] == "abort" and sa["history"][-1]["revision"] == sa["revision"]
    b = p.read_bytes()
    for args in (("step", sid, "--confirm"), ("skip", sid, "--confirm"),
                 ("edit", sid, "--slot", "SLT-01=" + _js("x"), "--confirm"), ("abort", sid, "--confirm")):
        env = _err(_cli(root, *args), "NF-DBG-009")
        assert env["exit"] == 3 and p.read_bytes() == b
    v = _ok(_cli(root, "verify", sid))
    assert v["verified"] is True and v["attempts_checked"] == 1
    # ---- human 输出（新会话）
    rooth = _root(tmp_path / "human")
    hs = _cli(rooth, "start", str(rooth / "plan.json"), "--inputs", _js(INPUTS), "--confirm", human=True)
    assert hs.returncode == 0 and "status=active" in hs.stdout and "cursor=0/3" in hs.stdout and "下一步 #0 S01" in hs.stdout
    sidh = SID_DEFAULT
    ht = _cli(rooth, "step", sidh, "--confirm", human=True)
    assert ht.returncode == 0 and "→ done" in ht.stdout and "已暂停：下一步 #1 S02" in ht.stdout
    hsh = _cli(rooth, "show", sidh, human=True)
    assert hsh.returncode == 0 and "next: #1 S02" in hsh.stdout and "slot[SLT-02] bound=True source=step" in hsh.stdout
    hskip = _cli(rooth, "skip", sidh, "--reason", "human 跳过", "--confirm", human=True)
    assert hskip.returncode == 0 and "→ skipped" in hskip.stdout and "human 跳过" in hskip.stdout
    habort = _cli(rooth, "abort", sidh, "--reason", "human 中止", "--confirm", human=True)
    assert habort.returncode == 0 and "status=aborted" in habort.stdout and "cursor 保持" in habort.stdout
    hver = _cli(rooth, "verify", sidh, human=True)
    assert hver.returncode == 0 and "verified=True" in hver.stdout and "steps_checked=3" in hver.stdout and "checks:" in hver.stdout
    # ---- perf：40 步真实形状计划（真实 nf-assembly-plan/2）全程 engine：start + 40 step + verify
    big = copy.deepcopy(PLAN_DOC)
    big["pipeline"]["id"] = "pipe-debug-perf"
    big["slots"] = ["SLT-%02d" % i for i in range(1, 42)]
    big["steps"] = []
    for i in range(40):
        big["steps"].append({"id": "S%02d" % (i + 1), "node": "N02", "stage": "N01", "module": "mod-outline",
                             "executor": "module", "weight": 1, "inputs": ["SLT-%02d" % (i + 1)],
                             "outputs": ["SLT-%02d" % (i + 2)], "params": {"i": i, "tone": "冷静"},
                             "effects": [{"kind": "none"}]})
    big["digest"] = digest({k: v for k, v in big.items() if k != "digest"})
    Draft202012Validator(_read(PLAN_V2_SCHEMA)).validate(big)
    perf_root = tmp_path / "perf"
    perf_root.mkdir()
    perf_plan = perf_root / "plan.json"
    perf_plan.write_text(_js(big) + "\n", encoding="utf-8")
    t0 = time.perf_counter()
    rs = dbg.start_session(perf_root, perf_plan, inputs={"SLT-01": "perf"}, confirm=True)
    psid = rs["session"]["id"]
    for _ in range(40):
        dbg.step_session(perf_root, psid, confirm=True)
    t1 = time.perf_counter()
    pv = dbg.verify_session(perf_root, ref=psid)
    t2 = time.perf_counter()
    assert pv["verified"] is True and pv["steps_checked"] == 40 and pv["attempts_checked"] == 40
    pfinal = _read(perf_root / "debug-sessions" / (psid + ".json"))
    assert pfinal["status"] == "completed" and pfinal["cursor"] == 40
    perf_results.append(perf_gate.check_samples("v7_14_e2e.t1_minus_t0.max", budget_ms=5000.0, metric="max", samples_ms=[(t1 - t0) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_14_e2e.t2_minus_t1.max", budget_ms=3000.0, metric="max", samples_ms=[(t2 - t1) * 1000.0], environment=_perf_env))
    # ---- docs §76 / plan §10
    cli_text = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 76." in cli_text and "nf debug-session" in cli_text
    for token in ("nf-debug-session/1", "nf-debug-session-show/1", "nf-debug-session-verify/1", "start", "step", "show", "skip",
                  "edit", "abort", "verify", "nf-assembly-plan/2", "nf-step-artifact/1", "ops/run.rs", "debug_digest",
                  "slot_values", "attempt", "history", "inputs_digest", "outputs_digest", "NF-DBG-001", "NF-DBG-003",
                  "NF-DBG-007", "NF-DBG-009", "Studio", "MCP", "纯 Python", "test_v7_14_e2e.py"):
        assert token in cli_text, token
    plan_text = PLAN.read_text(encoding="utf-8")
    assert "V7-14" in plan_text and "## 10." in plan_text
    for token in ("S1", "S2", "S3", "S4", "S5", "test_v7_14_e2e.py",
                  "python -X utf8 -m pytest app/tests/test_v7_14_e2e.py -q"):
        assert token in plan_text, token
    # ---- 回归：既有 CLI / 错误码 / 顶 schema 计数 / 本任务未改既有语义
    for cmd in ("recipe-composition", "recipe-variant", "conditional-route", "recipe", "recipe-variant"):
        assert run_cli(cmd, "--help").returncode == 0, cmd
    for code in ("NF-CR-009", "NF-RV-010", "NF-RCP-012", "NF-DBG-001", "NF-DBG-009"):
        assert code in CODES, code
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    assert _formal(root) == before
    perf_gate.enforce(perf_results)

