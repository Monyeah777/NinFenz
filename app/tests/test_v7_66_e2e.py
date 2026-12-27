"""V7-66 任务线程（nf-task-thread/1）e2e（14 道）。

T01 7 份 closed schema / NF-THR-001..006 / 8 子命令 + 纯 Python AST / docs §128 / plan §10 / 恰好 14 道；
T02 fixtures 按最终 LF 磁盘字节摘要 + verify valid + list + 时间线重建；
T03 create 从真实 V7-53 board task 绑定 task/slot（by id / by slot_id；outline 真实槽位/阻塞）；
T04 create 拒绝：同任务重复/异内容 006、另一线程文件 006、未知 task 005、缺 board 002、坏 board 003、stale board 004、零写；
T05 append 六类 kind 顺序时间线 seq/prev 链/entry_digest/thread_digest/counts/actor/at/text/refs + 旧条目不变 + 幂等；
T06 show/context 时间线 + kind 过滤 + questions/answers/decisions/current_decision + board_task 真实上下文；
T07 candidate/result 必须真实 V7-17 候选且槽匹配/真实 digest，伪造 digest/错槽/不存在/result 未先记 candidate 拒；
T08 confinement：外 task provenance 候选拒、search 只本线程、context 只本任务、写 notes 不动 brief、无全局 post/feed/search；
T09 decision 具名人类 by+reason 选本线程已有候选、不删其他候选/旧决定、重复幂等、改选追加、机器身份/缺 by/缺 reason/actor 异人拒；
T10 tamper：改 entries/seq/kind/actor/text/refs/by/reason/prev 链/digest/counts/id/board ref（含重签后语义不合法）→ invalid 003；
T11 stale：--expect-digest 不符、board 改/删、order 改、候选集合坏/候选改/删/槽位变 → stale 004 且 append/decide 零写；无关候选新增仍 valid；
T12 真实 CLI 子进程：--json 信封/root 前後/human/help/append/decide/search/context/verify/list/错误码 exit/fix/create；
T13 list/verify all 混合 valid/invalid/stale/bad JSON 不静默跳过；空 root 不建目录；verify_digest/list_digest 复算；
T14 性能（30 show + 30 context + 10 verify < 15s）；新文本 LF 无 BOM；最终字节摘要；重建 fixture 字节一致；无 temp/undefined；V7-64/V7-53 回归；恰好 14 道。
"""
from __future__ import annotations

import ast
import contextlib
import hashlib
import io
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import ai_task_board as atb  # noqa: E402
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import slot_candidates as sc  # noqa: E402
from nf_app import source_coloring as scl  # noqa: E402
from nf_app import task_thread as tt  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "task_thread"
ROOT_FX = FX / "root"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "task_thread"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-66_TASK_THREAD_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "task_thread.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "task_thread_cmd.py"
TEST_FILE = Path(__file__).resolve()
BOM = b"\xef\xbb\xbf"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
THR_CODES = ["NF-THR-%03d" % i for i in range(1, 7)]
THR_EXITS = {"NF-THR-001": 1, "NF-THR-002": 2, "NF-THR-003": 3, "NF-THR-004": 3, "NF-THR-005": 1, "NF-THR-006": 1}
KINDS = ["instruction", "question", "answer", "candidate", "result", "decision"]
SUBS = ["create", "show", "context", "list", "append", "search", "decide", "verify"]
FORBIDDEN_IMPORT = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib", "openai", "anthropic", "ctypes", "asyncio", "threading", "multiprocessing"}
VALIDATORS: dict[str, Draft202012Validator] = {}
_CACHED_PARSER = None

BID = EX["board_id"]
BDIGEST = EX["board_digest"]
CID = EX["threads"]["brief"]["thread_id"]
NID = EX["threads"]["notes"]["thread_id"]
BRIEF_TASK = EX["task_ids"]["brief"]
NOTES_TASK = EX["task_ids"]["notes"]
OUTLINE_TASK = "att_c7716b382e520b4b"
B_SET = EX["set_ids"]["brief"]
N_SET = EX["set_ids"]["notes"]
C_BRIEF = EX["candidate_ids"]["brief_ai"]
C_MANUAL = EX["candidate_ids"]["brief_manual"]
C_NOTES = EX["candidate_ids"]["notes_ai"]
QID = EX["threads"]["brief"]["question_id"]
AID = EX["threads"]["brief"]["answer_id"]
NQID = EX["threads"]["notes"]["open_question_id"]


class _InProcResult:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.returncode = code
        self.stdout = out
        self.stderr = err

    def envelope(self) -> dict:
        text = self.stdout.strip()
        assert text, "stdout 为空；stderr=%s" % self.stderr[:1000]
        assert "\n" not in text, "--json 必须是单行 JSON"
        env = json.loads(text)
        assert set(env) == {"ok", "exit", "result", "error"}, env
        assert env["exit"] == self.returncode, (env["exit"], self.returncode)
        assert env["ok"] is (env["exit"] == 0), env
        if env["exit"] != 0:
            assert env["error"] and env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env
        return env


def _run_argv(argv: list[str]) -> _InProcResult:
    global _CACHED_PARSER
    out = io.StringIO()
    err = io.StringIO()
    if _CACHED_PARSER is None:
        _CACHED_PARSER = nf_cli.build_parser()
    orig = nf_cli.build_parser
    nf_cli.build_parser = lambda: _CACHED_PARSER
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = nf_cli.main(list(argv))
            except SystemExit as exc:
                code = int(exc.code or 0)
    finally:
        nf_cli.build_parser = orig
    return _InProcResult(int(code or 0), out.getvalue(), err.getvalue())


def _cli(root: Path, *args: str, human: bool = False, root_last: bool = False) -> _InProcResult:
    base = ["task-thread"] if human else ["--json", "task-thread"]
    if root_last:
        return _run_argv(base + list(args) + ["--root", str(root)])
    return _run_argv(base + ["--root", str(root)] + list(args))


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and res.returncode == THR_EXITS[code], (code, env, res.stderr[:800])
    assert env["error"]["code"] == code, env["error"]
    return env


def _raises(code: str, fn) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    return ei.value


def _v(key: str) -> Draft202012Validator:
    v = VALIDATORS.get(key)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / tt.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))
    assert not errs, (key, [(list(e.absolute_path), e.message[:220]) for e in errs[:5]])


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(ROOT_FX, root)
    return root


def _tpath(root: Path, tid: str) -> Path:
    return root / "task-threads" / (tid + ".json")


def _rec(root: Path, tid: str = CID) -> dict:
    return loads_strict(_tpath(root, tid).read_bytes())


def _write_doc(root: Path, tid: str, doc: dict) -> None:
    _tpath(root, tid).write_bytes(canonical_bytes(doc))


def _snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def _cand_digest(root: Path, set_id: str, cid: str) -> str:
    sd = loads_strict((root / "slot-candidate-sets" / (set_id + ".json")).read_bytes())
    return digest(next(c for c in sd["candidates"] if c["id"] == cid))


def _resign(doc: dict, fix_seq: bool = True, fix_counts: bool = True) -> dict:
    """重签全部 entry_digest/prev 链/counts/thread_digest（模拟能重签的去中心化篡改）。"""
    prev = None
    for i, e in enumerate(doc.get("entries") or []):
        if not isinstance(e, dict):
            continue
        if fix_seq:
            e["seq"] = i + 1
        e["prev_digest"] = prev
        e.pop("entry_digest", None)
        e["entry_digest"] = digest(e)
        prev = e["entry_digest"]
    if fix_counts:
        doc["counts"] = {k: sum(1 for e in (doc.get("entries") or []) if isinstance(e, dict) and e.get("kind") == k) for k in KINDS}
    doc.pop("thread_digest", None)
    doc["thread_digest"] = digest(doc)
    return doc


def _rebuild_fixture(root: Path) -> None:
    """用固定 at 从 V7-53 order/plan 重建 board+两条线程（与 fixtures 生成脚本一致）。"""
    d = atb.derive(root, "orders/po_ai-board-0001.json", "plans/board-plan.json", at="2026-12-19T02:00:00Z")
    bid = d["board_id"]
    brief = tt.create(root, bid, BRIEF_TASK, at="2026-12-19T03:00:00Z")
    notes = tt.create(root, bid, NOTES_TASK, at="2026-12-19T03:00:00Z")
    bt, nt = brief["id"], notes["id"]
    q = tt.append(root, bt, "instruction", "human:alice", at="2026-12-19T03:01:00Z", text="为 brief 槽位提炼 3 条核心事实并给出候选。")["entry"]
    q = tt.append(root, bt, "question", "ai:writer", at="2026-12-19T03:02:00Z", text="三条事实是否都要带来源链接？")["entry"]
    ans = tt.append(root, bt, "answer", "human:alice", at="2026-12-19T03:03:00Z", text="都要；无来源的断言删去。", question_id=q["id"])["entry"]
    tt.append(root, bt, "candidate", "ai:writer", at="2026-12-19T03:04:00Z", text="提交 AI brief 候选 sc_ai_brief。", candidate_id="sc_ai_brief", candidate_set=B_SET)
    tt.append(root, bt, "candidate", "human:alice", at="2026-12-19T03:05:00Z", text="同时保留人工对照候选 sc_manual_brief。", candidate_id="sc_manual_brief", candidate_set=B_SET)
    tt.append(root, bt, "result", "ai:writer", at="2026-12-19T03:06:00Z", text="brief 槽位产出已入候选区，等待人工决定。", candidate_id="sc_ai_brief")
    tt.decide(root, bt, "sc_ai_brief", "alice", "三条事实均有来源，结构清晰；人工对照候选保留不删。", at="2026-12-19T03:07:00Z")
    tt.append(root, nt, "instruction", "ai:planner", at="2026-12-19T03:10:00Z", text="为 notes 槽位整理待办并产出候选。")
    tt.append(root, nt, "candidate", "ai:writer", at="2026-12-19T03:11:00Z", text="提交 AI notes 候选 sc_ai_notes。", candidate_id="sc_ai_notes", candidate_set=N_SET)
    tt.append(root, nt, "question", "ai:writer", at="2026-12-19T03:12:00Z", text="notes 候选是否需要保留人工对照版本？")
    tt.append(root, nt, "result", "ai:writer", at="2026-12-19T03:13:00Z", text="notes 候选已入候选区，等待确认。", candidate_id="sc_ai_notes")


# --------------------------------------------------------------------------- T01
def test_t01_schema_codes_cli_docs_ast_count() -> None:
    assert set(tt.SCHEMA_FILES) == {"thread", "show", "context", "list", "operation", "verify", "search"}
    for key, fname in tt.SCHEMA_FILES.items():
        path = SCHEMA_ROOT / fname
        assert path.is_file(), path
        data = path.read_bytes()
        assert not data.startswith(BOM) and b"\r\n" not in data, fname
        schema = json.loads(data.decode("utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object" and schema["additionalProperties"] is False, key
        Draft202012Validator.check_schema(schema)
    for code in THR_CODES:
        assert code in CODES, code
        row = CODES[code]
        assert row["severity"] == "error" and row["message"] and row["fix"], code
        assert row["exit"] == THR_EXITS[code], code
    parser = nf_cli.build_parser()
    sub = next(a for a in parser._actions if a.dest == "command").choices["task-thread"]
    ttsub = next(a for a in sub._actions if getattr(a, "dest", "") == "task_thread_cmd")
    assert set(ttsub.choices) == set(SUBS), sorted(ttsub.choices)
    for banned in ("post", "feed", "chat", "broadcast"):
        assert banned not in ttsub.choices
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 128. " in doc and "nf task-thread" in doc and "任务线程" in doc
    section = doc[doc.index("## 128. "):]
    for token in ["nf-task-thread/1", "nf-task-thread-show/1", "nf-task-thread-context/1", "nf-task-thread-verify/1", "instruction", "question", "answer", "candidate", "result", "decision", "--kind", "decide", "search", "tamper", "stale", "NF-THR-001", "NF-THR-006", "MCP/Studio 如实未做"]:
        assert token in section, token
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan
    tail = plan[plan.rfind("## 10."):]
    for token in ["NF-THR-001", "NF-THR-006", "task_thread.py", "test_v7_66_e2e.py", "未接", "MCP/Studio 如实未做"]:
        assert token in tail, token
    for path in (MODULE, CMD_MODULE):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        mods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.add(node.module.split(".")[0])
        assert not (mods & FORBIDDEN_IMPORT), (path.name, mods & FORBIDDEN_IMPORT)
    for banned in ("post", "feed", "chat", "search_all"):
        assert not hasattr(tt, banned), banned
    fns = [n.name for n in ast.parse(TEST_FILE.read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(fns) == 14, fns


# --------------------------------------------------------------------------- T02
def test_t02_fixtures_lf_digests_verify_list_timeline() -> None:
    disk = {p.relative_to(ROOT_FX).as_posix() for p in ROOT_FX.rglob("*") if p.is_file()}
    assert disk == set(EX["files"]), (disk, set(EX["files"]))
    for rel, meta in EX["files"].items():
        p = ROOT_FX / rel
        data = p.read_bytes()
        assert not data.startswith(BOM) and b"\r\n" not in data, rel
        assert len(data) == meta["bytes"], rel
        assert hashlib.sha256(data).hexdigest() == meta["sha256"], rel
    ex_raw = (FX / "examples.json").read_bytes()
    assert not ex_raw.startswith(BOM) and b"\r\n" not in ex_raw
    rec = _rec(ROOT_FX)
    _validate("thread", rec)
    assert rec["id"] == CID == EX["threads"]["brief"]["thread_id"]
    assert rec["id"] == "thr_" + digest({"schema": "nf-task-thread-id/1", "board_id": BID, "task_id": BRIEF_TASK, "slot_id": "brief"})[:16]
    assert rec["task_ref"] == {"board_id": BID, "board_path": "ai-task-boards/" + BID + ".json", "board_digest": BDIGEST, "task_id": BRIEF_TASK, "slot_id": "brief"}
    assert rec["thread_digest"] == EX["threads"]["brief"]["thread_digest"] == digest({k: v for k, v in rec.items() if k != "thread_digest"})
    assert rec["counts"] == EX["threads"]["brief"]["counts"] == {k: (1 if k in ("instruction", "question", "answer", "result", "decision") else 2) for k in KINDS}
    prev = None
    for i, e in enumerate(rec["entries"]):
        assert e["seq"] == i + 1 and e["prev_digest"] == prev
        assert e["entry_digest"] == digest({k: v for k, v in e.items() if k != "entry_digest"})
        prev = e["entry_digest"]
    assert [e["id"] for e in rec["entries"]] == EX["threads"]["brief"]["entry_ids"]
    for tid in (CID, NID):
        v = tt.verify(ROOT_FX, tid)
        _validate("verify", v)
        assert v["state"] == "valid" and v["scope"] == "thread" and v["valid"] is True and v["stale"] is False and v["issues"] == []
        assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
        assert v["thread_digest"] == EX["threads"]["brief" if tid == CID else "notes"]["thread_digest"]
    va = tt.verify(ROOT_FX)
    _validate("verify", va)
    assert va["state"] == "valid" and va["scope"] == "all" and va["counts"] == {"threads": 2, "entries": 11, "valid": 2, "invalid": 0, "stale": 0}
    s = tt.show(ROOT_FX, CID)
    _validate("show", s)
    assert s["state"] == "valid" and s["entries"] == rec["entries"] and s["shown"] == 7 and s["kinds"] == []
    assert s["counts"] == rec["counts"] and s["thread_digest"] == rec["thread_digest"]
    assert s["show_digest"] == digest({k: v for k, v in s.items() if k != "show_digest"})
    assert s["questions"] == [{"question_id": QID, "seq": 2, "text": "三条事实是否都要带来源链接？", "asked_by": {"kind": "ai", "id": "writer"}, "asked_at": "2026-12-19T03:02:00Z", "answer_ids": [AID], "answer_count": 1, "answered": True}]
    assert s["current_decision"]["candidate_id"] == C_BRIEF and s["current_decision"]["by"]["id"] == "alice" and s["current_decision"]["by"]["kind"] == "human"
    sn = tt.show(ROOT_FX, NID)
    _validate("show", sn)
    assert sn["current_decision"] is None and sn["decisions"] == [] and sn["counts"]["question"] == 1 and sn["questions"][0]["answered"] is False
    la = tt.list_threads(ROOT_FX)
    _validate("list", la)
    assert la["count"] == 2 and la["counts"] == {"valid": 2, "invalid": 0, "stale": 0} and la["invalid"] == [] and la["stale"] == []
    assert la["list_digest"] == digest({k: x for k, x in la.items() if k != "list_digest"})
    assert {t["id"] for t in la["threads"]} == {CID, NID} and all(t["valid"] and t["state"] == "valid" for t in la["threads"])


# --------------------------------------------------------------------------- T03
def test_t03_create_binds_real_task_slot(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "a")
    _tpath(root, CID).unlink()
    res = tt.create(root, BID, BRIEF_TASK, at=EX["at"])
    _validate("operation", res)
    assert res["action"] == "create" and res["written"] is True and res["already"] is False and res["id"] == CID
    assert "entry" not in res
    assert res["path"] == "task-threads/" + CID + ".json"
    assert res["operation_digest"] == digest({k: v for k, v in res.items() if k != "operation_digest"})
    rec = _rec(root)
    _validate("thread", rec)
    assert rec["id"] == CID == tt.thread_id_for(rec["task_ref"])
    assert rec["task_ref"] == {"board_id": BID, "board_path": "ai-task-boards/" + BID + ".json", "board_digest": BDIGEST, "task_id": BRIEF_TASK, "slot_id": "brief"}
    assert rec["entries"] == [] and rec["counts"] == {k: 0 for k in KINDS} and rec["created_at"] == rec["updated_at"] == EX["at"]
    assert rec["thread_digest"] == digest({k: v for k, v in rec.items() if k != "thread_digest"})
    assert _tpath(root, CID).read_bytes() == canonical_bytes(rec)
    v = tt.verify(root, CID)
    _validate("verify", v)
    assert v["state"] == "valid"
    assert rec == res["thread"]
    # by slot_id -> outline 真实槽位/阻塞/instruction
    before = _snapshot(root)
    res2 = tt.create(root, BID, "outline", at="2026-12-19T04:00:00Z")
    _validate("operation", res2)
    assert res2["written"] is True and res2["id"] != CID and res2["action"] == "create"
    rec2 = _rec(root, res2["id"])
    tr2 = rec2["task_ref"]
    assert tr2 == {"board_id": BID, "board_path": "ai-task-boards/" + BID + ".json", "board_digest": BDIGEST, "task_id": OUTLINE_TASK, "slot_id": "outline"}
    assert res2["id"] == tt.thread_id_for(tr2) == "thr_" + digest({"schema": "nf-task-thread-id/1", "board_id": BID, "task_id": OUTLINE_TASK, "slot_id": "outline"})[:16]
    ctx = tt.context(root, res2["id"])
    _validate("context", ctx)
    bt = ctx["board_task"]
    assert bt["task_id"] == OUTLINE_TASK and bt["slot_id"] == "outline" and bt["slot"] == {"slot_id": "outline", "path": "orders/po_ai-board-0001.json", "pointer": "/inputs/2"}
    assert bt["status"] == "todo" and set(bt["blocked_by"]) == {BRIEF_TASK, NOTES_TASK} and bt["attempt"] == 0 and bt["max_attempts"] == 2
    assert bt["instruction"] == "基于 brief 与 notes 生成大纲槽位候选。" and bt["result"] is None and bt["error"] is None
    after = _snapshot(root)
    assert set(after) - set(before) == {"task-threads/" + res2["id"] + ".json"}
    assert all(after[k] == before[k] for k in before)
    again = tt.create(root, BID, "outline", at="2026-12-19T04:00:00Z")
    assert again["written"] is False and again["already"] is True and again["id"] == res2["id"] and _snapshot(root) == after


# --------------------------------------------------------------------------- T04
def test_t04_create_rejects_duplicate_unknown_bad_stale_zero_write(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "a")
    snap = _snapshot(root)
    for at in (EX["at"], "2026-12-20T00:00:00Z"):
        _raises("NF-THR-006", lambda at=at: tt.create(root, BID, BRIEF_TASK, at=at))
        _raises("NF-THR-006", lambda at=at: tt.create(root, BID, "brief", at=at))
        assert _snapshot(root) == snap
    _raises("NF-THR-005", lambda: tt.create(root, BID, "att_0000000000000000", at=EX["at"]))
    _raises("NF-THR-005", lambda: tt.create(root, BID, "no-such-slot", at=EX["at"]))
    _raises("NF-THR-002", lambda: tt.create(root, "atb_0000000000000000", BRIEF_TASK, at=EX["at"]))
    _raises("NF-THR-002", lambda: tt.create(root, "ai-task-boards/atb_0000000000000000.json", BRIEF_TASK, at=EX["at"]))
    _raises("NF-THR-001", lambda: tt.create(root, BID, BRIEF_TASK, at="x" * 65))
    assert _snapshot(root) == snap
    # 另一线程文件已绑定同任务（伪造文件名）→ 006，不创建目标
    root2 = _fresh(tmp_path, "b")
    p = _tpath(root2, CID)
    data = p.read_bytes()
    p.unlink()
    (root2 / "task-threads" / ("thr_" + "a" * 16 + ".json")).write_bytes(data)
    snap2 = _snapshot(root2)
    _raises("NF-THR-006", lambda: tt.create(root2, BID, "brief", at=EX["at"]))
    assert not p.exists() and _snapshot(root2) == snap2
    # 空线程：同 at 幂等 already，不同 at 冲突 006
    root3 = _fresh(tmp_path, "c")
    _tpath(root3, CID).unlink()
    r1 = tt.create(root3, BID, BRIEF_TASK, at="2026-12-19T05:00:00Z")
    assert r1["written"] is True and r1["id"] == CID
    snap3 = _snapshot(root3)
    r2 = tt.create(root3, BID, BRIEF_TASK, at="2026-12-19T05:00:00Z")
    assert r2["written"] is False and r2["already"] is True and _snapshot(root3) == snap3
    _raises("NF-THR-006", lambda: tt.create(root3, BID, BRIEF_TASK, at="2026-12-19T05:00:01Z"))
    assert _snapshot(root3) == snap3
    # 坏 board JSON / board 摘要不符 → 003 零写
    root4 = _fresh(tmp_path, "d")
    bp = root4 / "ai-task-boards" / (BID + ".json")
    bad = loads_strict(bp.read_bytes())
    bad["created_at"] = "2026-12-20T00:00:00Z"
    bp.write_bytes(canonical_bytes(bad))
    snap4 = _snapshot(root4)
    _raises("NF-THR-003", lambda: tt.create(root4, BID, "outline", at="2026-12-19T06:00:00Z"))
    assert _snapshot(root4) == snap4 and not _tpath(root4, tt.thread_id_for({"board_id": BID, "task_id": OUTLINE_TASK, "slot_id": "outline"})).exists()
    root5 = _fresh(tmp_path, "e")
    (root5 / "ai-task-boards" / (BID + ".json")).write_bytes(b"{bad json")
    snap5 = _snapshot(root5)
    _raises("NF-THR-003", lambda: tt.create(root5, BID, "outline", at="2026-12-19T06:00:00Z"))
    assert _snapshot(root5) == snap5
    # order 外部变化 → board stale → 004 零写
    root6 = _fresh(tmp_path, "f")
    op = root6 / "orders" / "po_ai-board-0001.json"
    od = loads_strict(op.read_bytes())
    od["title"] = "changed order"
    op.write_bytes(canonical_bytes(od))
    snap6 = _snapshot(root6)
    _raises("NF-THR-004", lambda: tt.create(root6, BID, "outline", at="2026-12-19T06:00:00Z"))
    assert _snapshot(root6) == snap6


# --------------------------------------------------------------------------- T05
def test_t05_append_all_kinds_timeline_chain_immutable_idempotent(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "a")
    _tpath(root, CID).unlink()
    tt.create(root, BID, BRIEF_TASK, at="2026-12-19T06:00:00Z")
    sets_before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / "slot-candidate-sets").glob("*.json")}
    cdig = _cand_digest(root, B_SET, C_BRIEF)
    ats = ["2026-12-19T06:0%d:00Z" % i for i in range(1, 7)]
    old: list = []
    steps: list = []

    def op(res: dict) -> dict:
        _validate("operation", res)
        assert res["operation_digest"] == digest({k: v for k, v in res.items() if k != "operation_digest"})
        return res

    r1 = op(tt.append(root, CID, "instruction", "human:alice", at=ats[0], text="请给 brief 出 3 条事实。"))
    assert r1["action"] == "append" and r1["written"] is True and r1["already"] is False
    e1 = r1["entry"]
    steps.append(e1)
    r2 = op(tt.append(root, CID, "question", "ai:writer", at=ats[1], text="三条事实要带来源吗？"))
    e2 = r2["entry"]
    steps.append(e2)
    r3 = op(tt.append(root, CID, "answer", "human:alice", at=ats[2], text="都要带来源。", question_id=e2["id"]))
    e3 = r3["entry"]
    steps.append(e3)
    r4 = op(tt.append(root, CID, "candidate", "ai:writer", at=ats[3], text="提交 sc_ai_brief。", candidate_id=C_BRIEF, candidate_set=B_SET))
    e4 = r4["entry"]
    steps.append(e4)
    r5 = op(tt.append(root, CID, "result", "ai:writer", at=ats[4], text="brief 产出完成。", candidate_id=C_BRIEF, candidate_digest=cdig))
    e5 = r5["entry"]
    steps.append(e5)
    r6 = op(tt.append(root, CID, "decision", "human:alice", at=ats[5], text="选定 AI brief。", by="alice", reason="事实准确、有来源。", candidate_id=C_BRIEF))
    e6 = r6["entry"]
    steps.append(e6)
    assert [e["kind"] for e in steps] == KINDS
    rec = _rec(root)
    _validate("thread", rec)
    assert rec["entries"] == steps and rec["created_at"] == "2026-12-19T06:00:00Z" and rec["updated_at"] == ats[5]
    assert [e["seq"] for e in rec["entries"]] == [1, 2, 3, 4, 5, 6]
    assert rec["counts"] == {k: 1 for k in KINDS}
    assert len({e["id"] for e in rec["entries"]}) == 6 and all(e["id"].startswith("the_") and tt.ENTRY_ID_RE.fullmatch(e["id"]) for e in rec["entries"])
    for i, e in enumerate(rec["entries"]):
        assert e["prev_digest"] is None if i == 0 else e["prev_digest"] == rec["entries"][i - 1]["entry_digest"]
        assert e["entry_digest"] == digest({k: v for k, v in e.items() if k != "entry_digest"})
        assert e["at"] == ats[i]
    assert e1["actor"] == {"kind": "human", "id": "alice"} and e1["text"] == "请给 brief 出 3 条事实。" and "refs" not in e1
    assert e2["actor"] == {"kind": "ai", "id": "writer"} and "refs" not in e2
    assert e3["refs"] == {"question_id": e2["id"]} and e3["actor"] == {"kind": "human", "id": "alice"}
    want_refs = {"candidate_id": C_BRIEF, "candidate_set_id": B_SET, "candidate_digest": cdig}
    assert e4["refs"] == want_refs and e5["refs"] == want_refs and e6["refs"] == want_refs
    assert e6["by"] == {"id": "alice", "kind": "human", "name": "alice"} and e6["reason"] == "事实准确、有来源。"
    assert e6["actor"] == {"kind": "human", "id": "alice"} and e6["text"] == "选定 AI brief。"
    assert rec["thread_digest"] == digest({k: v for k, v in rec.items() if k != "thread_digest"})
    assert tt.verify(root, CID)["state"] == "valid"
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / "slot-candidate-sets").glob("*.json")} == sets_before
    # 旧条目原样不变（逐次检查由 steps 相等保证）；幂等：末尾 decision 同参数重提 already，字节不变
    before = _snapshot(root)
    again = op(tt.append(root, CID, "decision", "human:alice", at=ats[5], text="选定 AI brief。", by="alice", reason="事实准确、有来源。", candidate_id=C_BRIEF))
    assert again["written"] is False and again["already"] is True and again["entry"]["id"] == e6["id"] and _snapshot(root) == before
    r7 = op(tt.append(root, CID, "instruction", "human:alice", at="2026-12-19T06:07:00Z", text="补充一条指令。"))
    assert r7["written"] is True and r7["entry"]["seq"] == 7 and r7["entry"]["prev_digest"] == e6["entry_digest"]
    before7 = _snapshot(root)
    again7 = tt.append(root, CID, "instruction", "human:alice", at="2026-12-19T06:07:00Z", text="补充一条指令。")
    assert again7["already"] is True and again7["written"] is False and _snapshot(root) == before7
    assert len(_rec(root)["entries"]) == 7
    # 参数非法零写
    before_bad = _snapshot(root)
    _raises("NF-THR-001", lambda: tt.append(root, CID, "instruction", None, at="2026-12-19T06:08:00Z", text="x"))
    _raises("NF-THR-001", lambda: tt.append(root, CID, "note", "ai:writer", at="2026-12-19T06:08:00Z", text="x"))
    _raises("NF-THR-001", lambda: tt.append(root, CID, "instruction", "ai:writer", at="2026-12-19T06:08:00Z"))
    _raises("NF-THR-001", lambda: tt.append(root, CID, "answer", "human:alice", at="2026-12-19T06:08:00Z", text="x"))
    _raises("NF-THR-001", lambda: tt.append(root, CID, "instruction", "human:alice", at="2026-12-19T06:08:00Z", text="x", by="alice"))
    _raises("NF-THR-001", lambda: tt.append(root, CID, "instruction", "human:alice", at="2026-12-19T06:08:00Z", text="x", candidate_id=C_BRIEF))
    _raises("NF-THR-001", lambda: tt.append(root, CID, "instruction", "bot", at="2026-12-19T06:08:00Z", text="x"))
    _raises("NF-THR-001", lambda: tt.append(root, CID, "instruction", "human:alice", at="x" * 65, text="x"))
    _raises("NF-THR-001", lambda: tt.append(root, CID, "instruction", "human:alice", at="2026-12-19T06:08:00Z", text="x\r\ny"))
    assert _snapshot(root) == before_bad


# --------------------------------------------------------------------------- T06
def test_t06_show_context_timeline_filters_questions_decisions(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "a")
    snap = _snapshot(root)
    rec = _rec(root)
    s = tt.show(root, CID)
    _validate("show", s)
    assert [e["seq"] for e in s["entries"]] == [1, 2, 3, 4, 5, 6, 7] and s["shown"] == 7
    assert s["task_ref"] == rec["task_ref"] and s["created_at"] == rec["created_at"] and s["updated_at"] == rec["updated_at"]
    q = s["questions"][0]
    assert q["question_id"] == QID and q["answer_ids"] == [AID] and q["answer_count"] == 1 and q["answered"] is True and q["asked_by"] == {"kind": "ai", "id": "writer"}
    assert len(s["decisions"]) == 1 and s["current_decision"] == s["decisions"][0]
    d = s["current_decision"]
    assert d["entry_id"] == EX["threads"]["brief"]["decision_entry_id"] and d["candidate_id"] == C_BRIEF and d["candidate_set_id"] == B_SET and d["by"]["id"] == "alice" and d["reason"].startswith("三条事实均有来源")
    # kind 过滤：entries 变，counts/thread_digest 不变，show_digest 仍复算
    s1 = tt.show(root, CID, kinds=["instruction"])
    _validate("show", s1)
    assert [e["seq"] for e in s1["entries"]] == [1] and s1["shown"] == 1 and s1["kinds"] == ["instruction"]
    assert s1["counts"] == rec["counts"] and s1["thread_digest"] == rec["thread_digest"] and s1["show_digest"] == digest({k: v for k, v in s1.items() if k != "show_digest"})
    s2 = tt.show(root, CID, kinds=["decision", "candidate"])
    assert [e["seq"] for e in s2["entries"]] == [4, 5, 7] and s2["kinds"] == ["candidate", "decision"]
    s3 = tt.show(root, CID, kinds="question,answer")
    assert [e["seq"] for e in s3["entries"]] == [2, 3] and s3["kinds"] == ["question", "answer"]
    s4 = tt.show(root, CID, kinds=["result", "result"])
    assert [e["seq"] for e in s4["entries"]] == [6] and s4["kinds"] == ["result"]
    assert s4["questions"] == s["questions"] and s4["current_decision"] == d
    _raises("NF-THR-001", lambda: tt.show(root, CID, kinds=["note"]))
    # context 真任务上下文 + 六类分组
    c = tt.context(root, CID)
    _validate("context", c)
    bt = c["board_task"]
    assert bt == {"task_id": BRIEF_TASK, "slot_id": "brief", "slot": {"slot_id": "brief", "path": "orders/po_ai-board-0001.json", "pointer": "/inputs/0"}, "instruction": "提炼 3 条核心事实，产出 brief 槽位候选。", "status": "ready", "attempt": 0, "max_attempts": 3, "blocked_by": [], "result": None, "error": None}
    assert [e["seq"] for e in c["entries"]] == list(range(1, 8)) and c["shown"] == 7
    assert [e["seq"] for e in c["instructions"]] == [1] and [e["seq"] for e in c["answers"]] == [3] and [e["seq"] for e in c["candidates"]] == [4, 5] and [e["seq"] for e in c["results"]] == [6]
    assert c["questions"] == s["questions"] and c["open_questions"] == [] and c["current_decision"] == d and c["decisions"] == s["decisions"]
    assert c["counts"] == rec["counts"] and c["thread_digest"] == rec["thread_digest"] and c["context_digest"] == digest({k: v for k, v in c.items() if k != "context_digest"})
    c2 = tt.context(root, CID, kinds=["result"])
    _validate("context", c2)
    assert [e["seq"] for e in c2["entries"]] == [6] and c2["shown"] == 1 and c2["kinds"] == ["result"]
    assert len(c2["instructions"]) == 1 and len(c2["candidates"]) == 2 and len(c2["answers"]) == 1 and c2["open_questions"] == []
    # notes 线程独立：open question、无 decision
    cn = tt.context(root, NID)
    _validate("context", cn)
    assert cn["board_task"]["task_id"] == NOTES_TASK and cn["board_task"]["slot"]["pointer"] == "/inputs/1" and cn["board_task"]["status"] == "ready"
    assert cn["current_decision"] is None and cn["decisions"] == [] and len(cn["open_questions"]) == 1
    assert cn["open_questions"][0]["question_id"] == NQID and cn["open_questions"][0]["answered"] is False and cn["open_questions"][0]["answer_count"] == 0
    assert [e["seq"] for e in cn["entries"]] == [1, 2, 3, 4] and cn["counts"] == {"instruction": 1, "question": 1, "answer": 0, "candidate": 1, "result": 1, "decision": 0}
    assert _snapshot(root) == snap


# --------------------------------------------------------------------------- T07
def test_t07_candidate_result_real_v717_slot_match_fake_digest_rejected(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "a")
    cdig = _cand_digest(root, B_SET, C_MANUAL)
    snap = _snapshot(root)
    # 错槽：notes 候选进 brief 线程；不存在候选/集合；伪造 digest；非法形状
    _raises("NF-THR-005", lambda: tt.append(root, CID, "candidate", "ai:writer", at="2026-12-19T07:00:00Z", text="x", candidate_id=C_NOTES, candidate_set=N_SET))
    _raises("NF-THR-005", lambda: tt.append(root, CID, "candidate", "ai:writer", at="2026-12-19T07:00:00Z", text="x", candidate_id=C_NOTES))
    _raises("NF-THR-005", lambda: tt.append(root, CID, "candidate", "ai:writer", at="2026-12-19T07:00:00Z", text="x", candidate_id="sc_nope", candidate_set=B_SET))
    _raises("NF-THR-005", lambda: tt.append(root, CID, "candidate", "ai:writer", at="2026-12-19T07:00:00Z", text="x", candidate_id=C_MANUAL, candidate_set="scs_" + "0" * 16))
    _raises("NF-THR-001", lambda: tt.append(root, CID, "candidate", "ai:writer", at="2026-12-19T07:00:00Z", text="x", candidate_id=C_MANUAL, candidate_set="bad"))
    _raises("NF-THR-005", lambda: tt.append(root, CID, "candidate", "ai:writer", at="2026-12-19T07:00:00Z", text="x", candidate_id=C_MANUAL, candidate_set=B_SET, candidate_digest="0" * 64))
    _raises("NF-THR-005", lambda: tt.append(root, CID, "result", "ai:writer", at="2026-12-19T07:00:00Z", text="x", candidate_id=C_BRIEF, candidate_digest="0" * 64))
    # result 未先在本线程记 candidate（新增一个真实 brief 槽候选 sc_extra_brief 但尚未作为 candidate 条目入线程）
    sc.add_candidates(root, B_SET, [{"id": "sc_extra_brief", "label": "额外 brief 候选", "source": {"kind": "manual", "ref": "human:alice"}, "value": {"text": "extra brief"}, "summary": "额外 brief 候选"}])
    snap = _snapshot(root)
    _raises("NF-THR-005", lambda: tt.append(root, CID, "result", "ai:writer", at="2026-12-19T07:00:00Z", text="x", candidate_id="sc_extra_brief"))
    _raises("NF-THR-005", lambda: tt.append(root, CID, "result", "ai:writer", at="2026-12-19T07:00:00Z", text="x", candidate_id="sc_nope"))
    assert _snapshot(root) == snap
    _raises("NF-THR-005", lambda: tt.append(root, CID, "result", "ai:writer", at="2026-12-19T07:00:00Z", text="x", candidate_id=C_NOTES, candidate_set=N_SET))
    _raises("NF-THR-001", lambda: tt.append(root, CID, "result", "ai:writer", at="2026-12-19T07:00:00Z", text="x", candidate_id=C_BRIEF, question_id=QID))
    _raises("NF-THR-001", lambda: tt.append(root, CID, "candidate", "ai:writer", at="2026-12-19T07:00:00Z", text="x", candidate_id=C_BRIEF, answer_id=AID))
    assert _snapshot(root) == snap
    # 真实同名候选 manual 显式 set：refs digest = 真实 digest
    rc = tt.append(root, CID, "candidate", "ai:writer", at="2026-12-19T07:01:00Z", text="人工对照候选也入线程。", candidate_id=C_MANUAL, candidate_set=B_SET)
    _validate("operation", rc)
    assert rc["entry"]["seq"] == 8 and rc["entry"]["refs"] == {"candidate_id": C_MANUAL, "candidate_set_id": B_SET, "candidate_digest": cdig}
    # result 先有 candidate 条目后 OK（sc_ai_brief 已在 fixture 的 seq4）
    rr = tt.append(root, CID, "result", "ai:writer", at="2026-12-19T07:02:00Z", text="按真实候选提交结果。", candidate_id=C_BRIEF, candidate_digest=_cand_digest(root, B_SET, C_BRIEF))
    assert rr["entry"]["seq"] == 9 and rr["entry"]["refs"] == {"candidate_id": C_BRIEF, "candidate_set_id": B_SET, "candidate_digest": _cand_digest(root, B_SET, C_BRIEF)}
    # notes：candidate 缺省 set 自动发现唯一同槽有效集合
    rc2 = tt.append(root, NID, "candidate", "ai:writer", at="2026-12-19T07:03:00Z", text="notes 人工对照候选入线程。", candidate_id="sc_manual_notes")
    assert rc2["entry"]["refs"] == {"candidate_id": "sc_manual_notes", "candidate_set_id": N_SET, "candidate_digest": _cand_digest(root, N_SET, "sc_manual_notes")}
    rr2 = tt.append(root, NID, "result", "ai:writer", at="2026-12-19T07:04:00Z", text="notes 人工候选结果。", candidate_id="sc_manual_notes")
    assert rr2["entry"]["refs"]["candidate_digest"] == _cand_digest(root, N_SET, "sc_manual_notes")
    assert tt.verify(root, CID)["state"] == "valid" and tt.verify(root, NID)["state"] == "valid"
    assert tt.verify(root)["state"] == "valid"


# --------------------------------------------------------------------------- T08
def test_t08_confinement_foreign_candidate_search_context_no_global(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "a")
    # 外 task provenance 候选（真实 V7-17 集合合法新增，但 source.ref 指向别的 board task）
    foreign = {"id": "sc_foreign_notes", "label": "外任务候选", "source": {"kind": "ai_task", "ref": atb.provenance(BID, BRIEF_TASK), "digest": "a" * 64}, "value": {"text": "foreign"}, "summary": "外 task 候选"}
    add = sc.add_candidates(root, N_SET, [foreign])
    assert add["written"] is True and "sc_foreign_notes" in add["added_ids"]
    sd = loads_strict((root / "slot-candidate-sets" / (N_SET + ".json")).read_bytes())
    assert sc._integrity_report(root, sd)["verified"] is True
    snap = _snapshot(root)
    _raises("NF-THR-005", lambda: tt.append(root, NID, "candidate", "ai:writer", at="2026-12-19T07:10:00Z", text="外 task 候选", candidate_id="sc_foreign_notes", candidate_set=N_SET))
    assert _snapshot(root) == snap
    foreign2 = {"id": "sc_foreign2_notes", "label": "外任务候选2", "source": {"kind": "ai_task", "ref": atb.provenance(BID, "att_0000000000000000"), "digest": "b" * 64}, "value": {"text": "foreign2"}, "summary": "外 task 候选2"}
    sc.add_candidates(root, N_SET, [foreign2])
    snap = _snapshot(root)
    _raises("NF-THR-005", lambda: tt.append(root, NID, "candidate", "ai:writer", at="2026-12-19T07:11:00Z", text="外 task 候选2", candidate_id="sc_foreign2_notes", candidate_set=N_SET))
    assert _snapshot(root) == snap
    assert tt.verify(root, NID)["state"] == "valid"
    # search 只本线程
    brief_ids = {e["id"] for e in _rec(root, CID)["entries"]}
    notes_ids = {e["id"] for e in _rec(root, NID)["entries"]}
    sb = tt.search(root, CID, "人工对照")
    _validate("search", sb)
    assert sb["scope"] == "thread" and sb["thread_id"] == CID and sb["query"] == "人工对照" and sb["scanned"] == 7 and sb["match_count"] == len(sb["matches"]) == 2
    assert all(m["id"] in brief_ids and m["id"] not in notes_ids for m in sb["matches"])
    assert [(m["seq"], "text" in m["matched_fields"]) for m in sb["matches"]] == [(5, True), (7, False)]
    assert "reason" in sb["matches"][1]["matched_fields"] and sb["matches"][1]["matched_fields"] == ["reason"]
    assert sb["search_digest"] == digest({k: v for k, v in sb.items() if k != "search_digest"})
    sn = tt.search(root, NID, "人工对照")
    _validate("search", sn)
    assert sn["scope"] == "thread" and sn["thread_id"] == NID and [m["seq"] for m in sn["matches"]] == [3] and sn["matches"][0]["id"] in notes_ids and sn["matches"][0]["id"] not in brief_ids
    assert tt.search(root, CID, "notes 候选")["match_count"] == 0
    assert tt.search(root, NID, "brief 槽位")["match_count"] == 0
    assert tt.search(root, CID, "三条事实")["match_count"] >= 1 and tt.search(root, NID, "三条事实")["match_count"] == 0
    kc = tt.search(root, CID, "人工对照", kinds=["candidate"])
    assert [m["seq"] for m in kc["matches"]] == [5] and kc["scanned"] == 2 and kc["kinds"] == ["candidate"]
    kd = tt.search(root, CID, "人工对照", kinds=["decision"])
    assert [m["seq"] for m in kd["matches"]] == [7] and kd["scanned"] == 1
    _raises("NF-THR-001", lambda: tt.search(root, CID, "   "))
    _raises("NF-THR-001", lambda: tt.search(root, CID, "x" * 201))
    _raises("NF-THR-001", lambda: tt.search(root, CID, "x", kinds=["note"]))
    _raises("NF-THR-002", lambda: tt.search(root, "thr_0000000000000000", "x"))
    # 写 notes 不动 brief；context 只本任务
    before_brief = _tpath(root, CID).read_bytes()
    before_notes = _tpath(root, NID).read_bytes()
    r = tt.append(root, NID, "instruction", "human:alice", at="2026-12-19T07:12:00Z", text="只写 notes 线程。")
    assert _tpath(root, CID).read_bytes() == before_brief and _tpath(root, NID).read_bytes() != before_notes
    assert _rec(root, NID)["entries"][-1]["id"] == r["entry"]["id"]
    cb = tt.context(root, CID)
    cn = tt.context(root, NID)
    assert cb["board_task"]["task_id"] == BRIEF_TASK and cn["board_task"]["task_id"] == NOTES_TASK
    assert {e["id"] for e in cb["entries"]} <= brief_ids and {e["id"] for e in cn["entries"]} <= notes_ids | {r["entry"]["id"]}
    assert not ({e["id"] for e in cb["entries"]} & {e["id"] for e in cn["entries"]})
    assert cb["current_decision"]["candidate_id"] == C_BRIEF and cn["current_decision"] is None
    # 无全局不绑定接口：所有 API 需 thread；未知线程 002 零写
    for banned in ("post", "feed", "chat", "search_all", "broadcast"):
        assert not hasattr(tt, banned)
    snap2 = _snapshot(root)
    _raises("NF-THR-002", lambda: tt.append(root, "thr_0000000000000000", "instruction", "human:alice", at="2026-12-19T07:13:00Z", text="x"))
    _raises("NF-THR-002", lambda: tt.append(root, "global", "instruction", "human:alice", at="2026-12-19T07:13:00Z", text="x"))
    _raises("NF-THR-002", lambda: tt.show(root, "global"))
    _raises("NF-THR-002", lambda: tt.context(root, "global"))
    _raises("NF-THR-002", lambda: tt.decide(root, "global", C_BRIEF, "alice", "x"))
    assert _snapshot(root) == snap2


# --------------------------------------------------------------------------- T09
def test_t09_decision_human_by_reason_preserves_all_idempotent_redecide_rejects(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "a")
    rec0 = _rec(root)
    old_entries = rec0["entries"]
    old_decision = old_entries[-1]
    sets_before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / "slot-candidate-sets").glob("*.json")}
    sd0 = loads_strict((root / "slot-candidate-sets" / (B_SET + ".json")).read_bytes())
    assert [c["id"] for c in sd0["candidates"]] == [C_BRIEF, C_MANUAL]
    cdig_manual = _cand_digest(root, B_SET, C_MANUAL)
    cdig_brief = _cand_digest(root, B_SET, C_BRIEF)
    # 改选：bob 选 manual → 追加新 decision，旧 decision/候选/条目全保留；候选集合零改
    r1 = tt.decide(root, CID, C_MANUAL, "bob", "人工草案更稳妥。", at="2026-12-19T08:01:00Z")
    _validate("operation", r1)
    assert r1["action"] == "decide" and r1["written"] is True and r1["already"] is False and r1["entry"]["seq"] == 8
    e1 = r1["entry"]
    assert e1["kind"] == "decision" and e1["actor"] == {"kind": "human", "id": "bob"} and e1["by"] == {"id": "bob", "kind": "human", "name": "bob"} and e1["reason"] == "人工草案更稳妥。"
    assert e1["refs"] == {"candidate_id": C_MANUAL, "candidate_set_id": B_SET, "candidate_digest": cdig_manual}
    rec = _rec(root)
    assert rec["entries"][:7] == old_entries and rec["entries"][7] == e1
    s = tt.show(root, CID)
    assert len(s["decisions"]) == 2 and s["decisions"][0]["candidate_id"] == C_BRIEF and s["decisions"][0]["by"]["id"] == "alice"
    assert s["current_decision"]["candidate_id"] == C_MANUAL and s["current_decision"]["by"]["id"] == "bob" and s["decisions"][-1] == s["current_decision"]
    sd = loads_strict((root / "slot-candidate-sets" / (B_SET + ".json")).read_bytes())
    assert [c["id"] for c in sd["candidates"]] == [C_BRIEF, C_MANUAL] and sd["selection_status"] == "unselected" and sd["current_selection"] is None and sd["history"] == []
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / "slot-candidate-sets").glob("*.json")} == sets_before
    # 精确相同 decision 重复提（不同 at）→ already 零写，不追加
    before = _snapshot(root)
    again = tt.decide(root, CID, C_MANUAL, "bob", "人工草案更稳妥。", at="2026-12-19T08:02:00Z")
    assert again["action"] == "decide" and again["written"] is False and again["already"] is True and again["entry"]["id"] == e1["id"] and _snapshot(root) == before
    assert len(_rec(root)["entries"]) == 8
    # 同候选换理由 → 追加新 decision；换回 AI → 追加新 decision；旧的全在
    r2 = tt.decide(root, CID, C_MANUAL, "bob", "补充：人工草案已核对来源。", at="2026-12-19T08:03:00Z")
    assert r2["written"] is True and r2["entry"]["seq"] == 9 and r2["entry"]["refs"]["candidate_digest"] == cdig_manual
    r3 = tt.decide(root, CID, C_BRIEF, "alice", "AI 候选事实更完整，改选回 AI。", at="2026-12-19T08:04:00Z", actor="human:alice")
    assert r3["written"] is True and r3["entry"]["seq"] == 10 and r3["entry"]["refs"] == {"candidate_id": C_BRIEF, "candidate_set_id": B_SET, "candidate_digest": cdig_brief}
    rec = _rec(root)
    assert rec["entries"][:7] == old_entries and rec["entries"][7:10] == [e1, r2["entry"], r3["entry"]] and rec["counts"]["decision"] == 4
    s = tt.show(root, CID)
    assert [d["candidate_id"] for d in s["decisions"]] == [C_BRIEF, C_MANUAL, C_MANUAL, C_BRIEF]
    assert [d["by"]["id"] for d in s["decisions"]] == ["alice", "bob", "bob", "alice"] and s["current_decision"]["entry_id"] == r3["entry"]["id"]
    assert tt.verify(root, CID)["state"] == "valid"
    # 拒绝：缺 by / 机器样身份 / 缺 reason / actor 异人 / 候选不在本线程 / 伪造 digest —— 全部零写
    before = _snapshot(root)
    for bad_by in (None, "", "   ", "gpt", "agent:writer", "ai:bot", "model:deepseek", "auto", "system:x", "bot:helper", {"id": "alice", "kind": "ai", "name": "alice"}):
        _raises("NF-THR-006", lambda bad_by=bad_by: tt.decide(root, CID, C_BRIEF, bad_by, "理由"))
    for bad_reason in (None, "", "   ", "x" * 1001, "line1\r\nline2"):
        _raises("NF-THR-006", lambda bad_reason=bad_reason: tt.decide(root, CID, C_BRIEF, "alice", bad_reason))
    _raises("NF-THR-006", lambda: tt.decide(root, CID, C_BRIEF, "alice", "理由", actor="human:bob"))
    _raises("NF-THR-006", lambda: tt.decide(root, CID, C_BRIEF, "alice", "理由", actor="ai:writer"))
    _raises("NF-THR-005", lambda: tt.decide(root, CID, C_BRIEF, "alice", "理由", candidate_digest="0" * 64))
    _raises("NF-THR-005", lambda: tt.decide(root, CID, C_BRIEF, "alice", "理由", candidate_set=N_SET))
    _raises("NF-THR-005", lambda: tt.decide(root, CID, C_NOTES, "alice", "别的线程候选"))
    _raises("NF-THR-005", lambda: tt.decide(root, CID, "sc_nope", "alice", "不存在候选"))
    _raises("NF-THR-006", lambda: tt.append(root, CID, "decision", "human:alice", at="2026-12-19T08:05:00Z", reason="缺 by"))
    _raises("NF-THR-001", lambda: tt.append(root, CID, "decision", "human:alice", at="2026-12-19T08:05:00Z", text="x", by="alice", reason="x", question_id=QID))
    assert _snapshot(root) == before
    # notes 线程也能正常 decide（用本线程已有候选）
    rn = tt.decide(root, NID, C_NOTES, "carol", "notes 候选可用。", at="2026-12-19T08:06:00Z")
    assert rn["written"] is True and rn["entry"]["seq"] == 5 and rn["entry"]["by"]["name"] == "carol" and rn["entry"]["refs"]["candidate_digest"] == _cand_digest(root, N_SET, C_NOTES)
    assert tt.verify(root, NID)["state"] == "valid"
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / "slot-candidate-sets").glob("*.json")} == sets_before


# --------------------------------------------------------------------------- T10
def test_t10_tamper_invalid_including_resigned_semantics(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "a")
    base = _tpath(root, CID).read_bytes()

    def case(name: str, mutate, expected: set[str], resign: bool = False, fix_seq: bool = True, exact: bool = False, fix_counts: bool = True) -> None:
        doc = loads_strict(base)
        mutate(doc)
        if resign:
            _resign(doc, fix_seq=fix_seq, fix_counts=fix_counts)
        _tpath(root, CID).write_bytes(canonical_bytes(doc))
        v = tt.verify(root, CID)
        _validate("verify", v)
        assert v["state"] == "invalid" and v["valid"] is False and v["stale"] is False, (name, v["state"], v["issues"])
        codes = {i["code"] for i in v["issues"]}
        if exact:
            assert expected <= codes, (name, sorted(codes), sorted(expected))
        else:
            assert codes & expected, (name, sorted(codes), sorted(expected))
        for fn in (lambda: tt.show(root, CID), lambda: tt.context(root, CID)):
            err = _raises("NF-THR-003", fn)
            assert err.result and err.result["state"] == "invalid"
        tampered = _tpath(root, CID).read_bytes()
        _raises("NF-THR-003", lambda: tt.append(root, CID, "instruction", "human:alice", at="2026-12-19T09:00:00Z", text="不应写入"))
        _raises("NF-THR-003", lambda: tt.decide(root, CID, C_BRIEF, "alice", "不应写入"))
        assert _tpath(root, CID).read_bytes() == tampered, name
        la = tt.list_threads(root)
        _validate("list", la)
        item = next(t for t in la["threads"] if t["path"] == "task-threads/" + CID + ".json")
        assert item["state"] == "invalid" and item["id"] not in la["stale"] and la["counts"]["invalid"] >= 1, (name, la["counts"])
        _tpath(root, CID).write_bytes(base)

    case("text", lambda d: d["entries"][0].__setitem__("text", "被改的指令"), {"entry_digest_mismatch"})
    case("seq", lambda d: d["entries"][2].__setitem__("seq", 9), {"seq_mismatch"})
    case("kind", lambda d: d["entries"][0].__setitem__("kind", "question"), {"entry_digest_mismatch"})
    case("actor", lambda d: d["entries"][0]["actor"].__setitem__("id", "mallory"), {"entry_digest_mismatch"})
    case("refs-question", lambda d: d["entries"][2]["refs"].__setitem__("question_id", "the_" + "0" * 16), {"entry_digest_mismatch"})
    case("refs-candidate-digest", lambda d: d["entries"][3]["refs"].__setitem__("candidate_digest", "0" * 64), {"entry_digest_mismatch"})
    case("prev", lambda d: d["entries"][2].__setitem__("prev_digest", "0" * 64), {"chain_break"})
    case("entry-digest", lambda d: d["entries"][1].__setitem__("entry_digest", "0" * 64), {"entry_digest_mismatch"})
    case("thread-digest", lambda d: d.__setitem__("thread_digest", "0" * 64), {"thread_digest_mismatch"})
    case("counts-resigned", lambda d: d["counts"].__setitem__("answer", 9), {"counts_mismatch"}, resign=True, fix_counts=False)
    case("seq-resigned", lambda d: d["entries"][2].__setitem__("seq", 9), {"seq_mismatch"}, resign=True, fix_seq=False)
    case("answer-question-missing-resigned", lambda d: d["entries"][2]["refs"].__setitem__("question_id", "the_" + "0" * 16), {"answer_question_invalid"}, resign=True)
    case("decision-by-machine-resigned", lambda d: (d["entries"][6]["by"].update({"id": "gpt", "name": "gpt"}), d["entries"][6]["actor"].update({"id": "gpt"})), {"decision_human_invalid"}, resign=True)
    case("decision-actor-mismatch-resigned", lambda d: d["entries"][6]["actor"].update({"id": "bob"}), {"decision_actor_mismatch"}, resign=True)
    case("decision-reason-blank-resigned", lambda d: d["entries"][6].__setitem__("reason", " "), {"decision_reason_invalid"}, resign=True)
    case("instruction-text-blank-resigned", lambda d: d["entries"][0].__setitem__("text", ""), {"text_invalid"}, resign=True)
    case("id-resigned", lambda d: d.__setitem__("id", "thr_" + "0" * 16), {"id_mismatch"}, resign=True)
    case("slot-id-resigned", lambda d: d["task_ref"].__setitem__("slot_id", "notes"), {"id_mismatch"}, resign=True)
    case("entry-not-object", lambda d: d["entries"].__setitem__(0, "oops"), {"schema_invalid"})
    case("duplicate-entry-id-resigned", lambda d: d["entries"][1].__setitem__("id", d["entries"][0]["id"]), {"entry_id_duplicate"}, resign=True)
    case("answer-as-question-resigned", lambda d: d["entries"][2].__setitem__("kind", "question"), {"refs_kind_mismatch"}, resign=True)

    # 重签后语义不合法：candidate 条目改成 instruction（带 refs）→ result/decision 失去本线程候选
    def drop_candidate(d):
        d["entries"][3]["kind"] = "instruction"
    case("result-without-candidate-resigned", drop_candidate, {"result_without_candidate", "decision_candidate_not_in_thread"}, resign=True, exact=True)

    # 坏 JSON → verify 报 invalid（bad_json），show/context 003，list 不静默
    _tpath(root, CID).write_bytes(b"{not json")
    v = tt.verify(root, CID)
    _validate("verify", v)
    assert v["state"] == "invalid" and v["valid"] is False and v["items"][0]["issues"][0]["code"] == "bad_json"
    _raises("NF-THR-003", lambda: tt.show(root, CID))
    _raises("NF-THR-003", lambda: tt.context(root, CID))
    assert CID in tt.list_threads(root)["invalid"]
    _tpath(root, CID).write_bytes(base)
    assert tt.verify(root, CID)["state"] == "valid" and tt.verify(root)["state"] == "valid"


# --------------------------------------------------------------------------- T11
def test_t11_stale_board_candidate_drift_expect_digest_zero_write(tmp_path: Path) -> None:
    def expect_stale(root: Path, tid: str, expected: set[str]) -> None:
        v = tt.verify(root, tid)
        _validate("verify", v)
        assert v["state"] == "stale" and v["stale"] is True and v["valid"] is False, (tid, v["state"], v["issues"])
        codes = {i["code"] for i in v["issues"]}
        assert codes & expected, (sorted(codes), sorted(expected))
        for fn in (lambda: tt.show(root, tid), lambda: tt.context(root, tid)):
            err = _raises("NF-THR-004", fn)
            assert err.result and err.result["state"] == "stale"
        before = _tpath(root, tid).read_bytes()
        _raises("NF-THR-004", lambda: tt.append(root, tid, "instruction", "human:alice", at="2026-12-19T09:00:00Z", text="不应写入"))
        _raises("NF-THR-004", lambda: tt.decide(root, tid, C_BRIEF if tid == CID else C_NOTES, "alice", "不应写入"))
        assert _tpath(root, tid).read_bytes() == before
        la = tt.list_threads(root)
        _validate("list", la)
        assert tid in la["stale"] and tid not in la["invalid"], (tid, la["counts"])

    # expect-digest 不符
    root = _fresh(tmp_path, "a")
    bad = "f" * 64
    v = tt.verify(root, CID, expect_digest=bad)
    _validate("verify", v)
    assert v["state"] == "stale" and {i["code"] for i in v["issues"]} == {"expected_digest_mismatch"}
    _raises("NF-THR-004", lambda: tt.show(root, CID, expect_digest=bad))
    _raises("NF-THR-004", lambda: tt.context(root, CID, expect_digest=bad))
    before = _snapshot(root)
    _raises("NF-THR-004", lambda: tt.append(root, CID, "instruction", "human:alice", at="2026-12-19T09:00:00Z", text="x", expect_digest=bad))
    _raises("NF-THR-004", lambda: tt.decide(root, CID, C_BRIEF, "alice", "x", expect_digest=bad))
    assert _snapshot(root) == before
    cur = _rec(root)["thread_digest"]
    assert tt.show(root, CID, expect_digest=cur)["state"] == "valid" and tt.verify(root, CID, expect_digest=cur)["state"] == "valid"
    _raises("NF-THR-001", lambda: tt.verify(root, CID, expect_digest="xyz"))
    _raises("NF-THR-001", lambda: tt.verify(root, expect_digest=cur))
    # board 被改（摘要不符）
    root = _fresh(tmp_path, "b")
    bp = root / "ai-task-boards" / (BID + ".json")
    bd = loads_strict(bp.read_bytes())
    bd["created_at"] = "2026-12-21T00:00:00Z"
    bp.write_bytes(canonical_bytes(bd))
    expect_stale(root, CID, {"board_digest_changed", "board_invalid"})
    # board 缺失
    (root / "ai-task-boards" / (BID + ".json")).unlink()
    expect_stale(root, CID, {"board_missing"})
    # 线程自身 board ref 被改并重签：board_digest 指向旧值/假值 → stale；board_path 指向不存在 → stale
    root = _fresh(tmp_path, "k")
    doc = _rec(root)
    doc["task_ref"]["board_digest"] = "0" * 64
    _resign(doc)
    _write_doc(root, CID, doc)
    expect_stale(root, CID, {"board_digest_changed"})
    root = _fresh(tmp_path, "l")
    doc = _rec(root)
    doc["task_ref"]["board_path"] = "ai-task-boards/atb_0000000000000000.json"
    _resign(doc)
    _write_doc(root, CID, doc)
    expect_stale(root, CID, {"board_missing"})
    # order 外部变化 → board stale
    root = _fresh(tmp_path, "c")
    op = root / "orders" / "po_ai-board-0001.json"
    od = loads_strict(op.read_bytes())
    od["title"] = "外部改了 order"
    op.write_bytes(canonical_bytes(od))
    expect_stale(root, CID, {"board_stale", "board_invalid"})
    # 候选集合文件被改且未重签 → 集合 invalid
    root = _fresh(tmp_path, "d")
    sp = root / "slot-candidate-sets" / (B_SET + ".json")
    sd = loads_strict(sp.read_bytes())
    sd["candidates"][0]["value"]["text"] = "被改的候选"
    sp.write_bytes(canonical_bytes(sd))
    expect_stale(root, CID, {"candidate_set_invalid"})
    # 候选被改且重签 set → 线程候选 digest 漂移
    root = _fresh(tmp_path, "e")
    sp = root / "slot-candidate-sets" / (B_SET + ".json")
    sd = loads_strict(sp.read_bytes())
    sd["candidates"][0]["value"]["text"] = "被改且重签的候选"
    sd["set_digest"] = digest({k: v for k, v in sd.items() if k != "set_digest"})
    assert sc._integrity_report(root, sd)["verified"] is True
    sp.write_bytes(canonical_bytes(sd))
    expect_stale(root, CID, {"candidate_digest_changed"})
    # 引用候选从集合消失（换成另一个 manual 候选以保持 V7-17 合法）且重签 → candidate_missing
    root = _fresh(tmp_path, "f")
    sp = root / "slot-candidate-sets" / (B_SET + ".json")
    sd = loads_strict(sp.read_bytes())
    for c in sd["candidates"]:
        if c["id"] == C_MANUAL:
            c["id"] = "sc_manual_brief_replaced"
    sd["set_digest"] = digest({k: v for k, v in sd.items() if k != "set_digest"})
    assert sc._integrity_report(root, sd)["verified"] is True
    sp.write_bytes(canonical_bytes(sd))
    expect_stale(root, CID, {"candidate_missing"})
    # 候选集合槽位被改且重签 → slot 不符 stale（或集合 invalid 仍 stale）
    root = _fresh(tmp_path, "g")
    sp = root / "slot-candidate-sets" / (B_SET + ".json")
    sd = loads_strict(sp.read_bytes())
    sd["slot"]["slot_id"] = "notes"
    sd["set_digest"] = digest({k: v for k, v in sd.items() if k != "set_digest"})
    sp.write_bytes(canonical_bytes(sd))
    expect_stale(root, CID, {"candidate_slot_changed", "candidate_set_invalid"})
    # 候选集合缺失
    root = _fresh(tmp_path, "h")
    (root / "slot-candidate-sets" / (B_SET + ".json")).unlink()
    expect_stale(root, CID, {"candidate_set_missing"})
    # 同集合新增无关候选：引用候选未变 → 线程仍 valid（不钉整个 set_digest）
    root = _fresh(tmp_path, "i")
    add = sc.add_candidates(root, B_SET, [{"id": "sc_manual_brief_extra", "label": "额外人工候选", "source": {"kind": "manual", "ref": "human:alice"}, "value": {"text": "extra"}, "summary": "无关新增"}])
    assert add["written"] is True and add["added_count"] == 1
    assert tt.verify(root, CID)["state"] == "valid" and tt.show(root, CID)["shown"] == 7
    assert len(loads_strict((root / "slot-candidate-sets" / (B_SET + ".json")).read_bytes())["candidates"]) == 3
    # notes 线程 stale 不影响 brief；verify all stale；CLI exit3 004
    root = _fresh(tmp_path, "j")
    nsp = root / "slot-candidate-sets" / (N_SET + ".json")
    nsd = loads_strict(nsp.read_bytes())
    nsd["candidates"][0]["value"]["text"] = "notes 候选被改"
    nsp.write_bytes(canonical_bytes(nsd))
    expect_stale(root, NID, {"candidate_set_invalid"})
    assert tt.verify(root, CID)["state"] == "valid"
    va = tt.verify(root)
    _validate("verify", va)
    assert va["state"] == "stale" and va["counts"] == {"threads": 2, "entries": 11, "valid": 1, "invalid": 0, "stale": 1}
    e = _err(_cli(root, "verify"), "NF-THR-004")
    assert e["result"]["state"] == "stale" and e["result"]["scope"] == "all"
    e1 = _err(_cli(root, "show", NID), "NF-THR-004")
    assert e1["result"]["state"] == "stale"


# --------------------------------------------------------------------------- T12
def test_t12_real_cli_subprocess_envelopes_human_commands_errors(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "a")
    r = run_cli("--json", "task-thread", "--root", str(root), "show", CID)
    env = r.envelope()
    _validate("show", env["result"])
    assert env["ok"] is True and env["result"]["id"] == CID and env["result"]["state"] == "valid" and env["result"]["shown"] == 7
    r2 = run_cli("--json", "task-thread", "show", CID, "--root", str(root))
    assert r2.envelope()["result"] == env["result"]
    h = run_cli("task-thread", "--root", str(root), "show", CID)
    assert h.returncode == 0 and h.stderr == ""
    for token in ("任务线程", CID, "[decision]", "当前决定", "sc_ai_brief", "alice"):
        assert token in h.stdout, token
    hp = run_cli("task-thread", "--help")
    assert hp.returncode == 0 and all(s in hp.stdout for s in SUBS + ["create", "show", "context", "list", "append", "search", "decide", "verify"])
    # CLI append instruction → notes entry seq5
    a = run_cli("--json", "task-thread", "--root", str(root), "append", NID, "--kind", "instruction", "--actor", "human:alice", "--at", "2026-12-19T08:00:00Z", "--text", "CLI 指令：notes 先审事实。")
    ea = a.envelope()
    _validate("operation", ea["result"])
    assert ea["ok"] is True and ea["result"]["action"] == "append" and ea["result"]["written"] is True and ea["result"]["already"] is False
    assert ea["result"]["entry"]["seq"] == 5 and ea["result"]["entry"]["text"] == "CLI 指令：notes 先审事实。" and ea["result"]["entry"]["actor"] == {"kind": "human", "id": "alice"}
    # CLI decide → entry seq6；重复 already
    d = run_cli("--json", "task-thread", "--root", str(root), "decide", NID, "--candidate", C_NOTES, "--by", "alice", "--reason", "notes 候选可追溯。", "--at", "2026-12-19T08:01:00Z")
    ed = d.envelope()
    _validate("operation", ed["result"])
    assert ed["ok"] is True and ed["result"]["action"] == "decide" and ed["result"]["written"] is True and ed["result"]["entry"]["seq"] == 6
    assert ed["result"]["entry"]["kind"] == "decision" and ed["result"]["entry"]["by"]["id"] == "alice" and ed["result"]["entry"]["by"]["kind"] == "human"
    d2 = run_cli("--json", "task-thread", "--root", str(root), "decide", NID, "--candidate", C_NOTES, "--by", "alice", "--reason", "notes 候选可追溯。", "--at", "2026-12-19T08:02:00Z")
    ed2 = d2.envelope()
    assert ed2["ok"] is True and ed2["result"]["written"] is False and ed2["result"]["already"] is True and ed2["result"]["entry"]["id"] == ed["result"]["entry"]["id"]
    # CLI search 仅本线程
    q = run_cli("--json", "task-thread", "--root", str(root), "search", NID, "CLI 指令")
    eq = q.envelope()
    _validate("search", eq["result"])
    assert eq["ok"] is True and eq["result"]["scope"] == "thread" and eq["result"]["thread_id"] == NID and eq["result"]["match_count"] == 1 and eq["result"]["matches"][0]["seq"] == 5
    q0 = run_cli("--json", "task-thread", "--root", str(root), "search", CID, "CLI 指令")
    assert q0.envelope()["result"]["match_count"] == 0
    # CLI context / verify / list human
    c = run_cli("--json", "task-thread", "--root", str(root), "context", NID)
    ec = c.envelope()
    _validate("context", ec["result"])
    assert ec["ok"] is True and ec["result"]["board_task"]["task_id"] == NOTES_TASK and ec["result"]["current_decision"]["candidate_id"] == C_NOTES
    hv = run_cli("task-thread", "--root", str(root), "verify", CID)
    assert hv.returncode == 0 and "state=valid" in hv.stdout
    hl = run_cli("task-thread", "--root", str(root), "list")
    assert hl.returncode == 0 and "count=2" in hl.stdout and "valid=2" in hl.stdout
    # CLI 错误信封 exit/code/fix
    e = run_cli("--json", "task-thread", "--root", str(root), "show", "thr_0000000000000000")
    ee = e.envelope()
    assert e.returncode == 2 and ee["error"]["code"] == "NF-THR-002" and ee["result"] is None and ee["error"]["fix"]
    e = run_cli("--json", "task-thread", "--root", str(root), "show", CID, "--kind", "note")
    assert e.envelope()["error"]["code"] == "NF-THR-001" and e.returncode == 1
    e = run_cli("--json", "task-thread", "--root", str(root), "append", NID, "--kind", "instruction", "--text", "x")
    ee = e.envelope()
    assert ee["error"]["code"] == "NF-THR-001" and e.returncode == 1 and ee["result"] is None
    e = run_cli("--json", "task-thread", "--root", str(root), "decide", NID, "--candidate", C_NOTES, "--by", "alice", "--reason", "   ")
    ee = e.envelope()
    assert ee["error"]["code"] == "NF-THR-006" and e.returncode == 1
    e = run_cli("--json", "task-thread", "--root", str(root), "show", CID, "--expect-digest", "f" * 64)
    ee = e.envelope()
    assert ee["error"]["code"] == "NF-THR-004" and e.returncode == 3 and ee["result"]["state"] == "stale"
    # CLI create（空线程）
    root2 = _fresh(tmp_path, "b")
    _tpath(root2, CID).unlink()
    cr = run_cli("--json", "task-thread", "--root", str(root2), "create", BID, "brief", "--at", "2026-12-19T08:30:00Z")
    ecr = cr.envelope()
    _validate("operation", ecr["result"])
    assert ecr["ok"] is True and ecr["result"]["action"] == "create" and ecr["result"]["written"] is True and ecr["result"]["id"] == CID
    hc = run_cli("task-thread", "--root", str(root2), "create", BID, "brief", "--at", "2026-12-19T08:30:00Z")
    assert hc.returncode == 0 and "already=true" in hc.stdout and CID in hc.stdout


# --------------------------------------------------------------------------- T13
def test_t13_list_verify_all_mixed_states_bad_json_and_empty_root(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "a")
    # brief: tamper text without resign -> invalid
    bd = loads_strict(_tpath(root, CID).read_bytes())
    bd["entries"][0]["text"] = "tampered text"
    _write_doc(root, CID, bd)
    # notes: candidate set raw tamper -> stale
    nsp = root / "slot-candidate-sets" / (N_SET + ".json")
    nsd = loads_strict(nsp.read_bytes())
    nsd["candidates"][0]["value"]["text"] = "tampered candidate"
    nsp.write_bytes(canonical_bytes(nsd))
    # bad JSON thread file
    bad_id = "thr_" + "deadbeefdeadbeef"
    (root / "task-threads" / (bad_id + ".json")).write_bytes(b"{not json")
    # copied notes thread under wrong filename -> path/id mismatch invalid（doc id still NID）
    copyname = "thr_" + "1" * 16
    (root / "task-threads" / (copyname + ".json")).write_bytes(_tpath(root, NID).read_bytes())
    la = tt.list_threads(root)
    _validate("list", la)
    assert la["count"] == 4 and la["counts"] == {"valid": 0, "invalid": 3, "stale": 1}
    assert la["list_digest"] == digest({k: v for k, v in la.items() if k != "list_digest"})
    assert CID in la["invalid"] and bad_id in la["invalid"] and NID in la["stale"] and NID in la["invalid"]
    by_path = {t["path"]: t for t in la["threads"]}
    assert by_path["task-threads/" + bad_id + ".json"]["state"] == "invalid" and by_path["task-threads/" + bad_id + ".json"]["id"] == bad_id
    assert by_path["task-threads/" + bad_id + ".json"]["issues"][0]["code"] == "bad_json"
    assert by_path["task-threads/" + copyname + ".json"]["state"] == "invalid" and "path_id_mismatch" in {i["code"] for i in by_path["task-threads/" + copyname + ".json"]["issues"]}
    assert by_path["task-threads/" + NID + ".json"]["state"] == "stale" and "candidate_set_invalid" in {i["code"] for i in by_path["task-threads/" + NID + ".json"]["issues"]}
    assert by_path["task-threads/" + CID + ".json"]["state"] == "invalid" and "entry_digest_mismatch" in {i["code"] for i in by_path["task-threads/" + CID + ".json"]["issues"]}
    va = tt.verify(root)
    _validate("verify", va)
    assert va["scope"] == "all" and va["target"] is None and va["state"] == "invalid" and va["valid"] is False and va["stale"] is False
    assert va["counts"] == {"threads": 4, "entries": 15, "valid": 0, "invalid": 3, "stale": 1}
    assert len(va["items"]) == 4 and va["verify_digest"] == digest({k: v for k, v in va.items() if k != "verify_digest"})
    codes = {i["code"] for i in va["issues"]}
    assert {"bad_json", "entry_digest_mismatch", "candidate_set_invalid", "path_id_mismatch"} <= codes
    e = _err(_cli(root, "verify"), "NF-THR-003")
    assert e["result"]["state"] == "invalid" and e["result"]["scope"] == "all" and e["result"]["counts"]["invalid"] == 3
    lr = _ok(_cli(root, "list"))
    assert lr["count"] == 4 and lr["counts"] == {"valid": 0, "invalid": 3, "stale": 1}
    # bad JSON single verify → invalid report; show 003
    v = tt.verify(root, bad_id)
    _validate("verify", v)
    assert v["scope"] == "thread" and v["state"] == "invalid" and v["items"][0]["issues"][0]["code"] == "bad_json"
    _raises("NF-THR-003", lambda: tt.show(root, bad_id))
    eb = _err(_cli(root, "verify", bad_id), "NF-THR-003")
    assert eb["result"]["state"] == "invalid" and eb["result"]["scope"] == "thread"
    # stale-only all
    root2 = _fresh(tmp_path, "b")
    nsp2 = root2 / "slot-candidate-sets" / (N_SET + ".json")
    nsd2 = loads_strict(nsp2.read_bytes())
    nsd2["candidates"][0]["value"]["text"] = "tampered candidate"
    nsp2.write_bytes(canonical_bytes(nsd2))
    va2 = tt.verify(root2)
    _validate("verify", va2)
    assert va2["state"] == "stale" and va2["stale"] is True and va2["counts"] == {"threads": 2, "entries": 11, "valid": 1, "invalid": 0, "stale": 1}
    e2 = _err(_cli(root2, "verify"), "NF-THR-004")
    assert e2["result"]["state"] == "stale" and e2["result"]["counts"]["stale"] == 1
    la2 = tt.list_threads(root2)
    assert la2["counts"] == {"valid": 1, "invalid": 0, "stale": 1} and la2["stale"] == [NID] and la2["invalid"] == []
    # 空 root：list/verify all exit0，不创建 task-threads 目录
    empty = tmp_path / "empty"
    empty.mkdir()
    le = tt.list_threads(empty)
    _validate("list", le)
    assert le["count"] == 0 and le["counts"] == {"valid": 0, "invalid": 0, "stale": 0} and le["threads"] == [] and le["invalid"] == [] and le["stale"] == []
    assert le["list_digest"] == digest({k: v for k, v in le.items() if k != "list_digest"})
    ve = tt.verify(empty)
    _validate("verify", ve)
    assert ve["state"] == "valid" and ve["scope"] == "all" and ve["counts"] == {"threads": 0, "entries": 0, "valid": 0, "invalid": 0, "stale": 0} and ve["items"] == [] and ve["issues"] == []
    assert ve["verify_digest"] == digest({k: v for k, v in ve.items() if k != "verify_digest"})
    _ok(_cli(empty, "list"))
    _ok(_cli(empty, "verify"))
    assert not (empty / "task-threads").exists()


# --------------------------------------------------------------------------- T14
def test_t14_perf_hygiene_final_digests_rebuild_regression_count(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh(tmp_path, "a")
    started = time.perf_counter()
    for i in range(30):
        s = tt.show(root, CID, kinds=["instruction", "result"] if i % 2 else None)
        assert s["state"] == "valid"
        c = tt.context(root, CID, kinds=["decision"] if i % 3 == 0 else None)
        assert c["state"] == "valid"
        if i % 3 == 0:
            v = tt.verify(root, CID)
            assert v["state"] == "valid"
    elapsed = time.perf_counter() - started
    perf_results.append(perf_gate.check_samples("v7_66_e2e.elapsed.max", budget_ms=15000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # 新文本/夹具 LF 无 BOM（未经事后转换）
    new_files = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, PLAN_DOC, REPO / "app" / "schema" / "error_codes.json", REPO / "app" / "cli" / "nf_app" / "cli.py"]
    new_files += sorted(SCHEMA_ROOT.glob("*.json"))
    new_files += sorted(p for p in FX.rglob("*") if p.is_file())
    for p in new_files:
        data = p.read_bytes()
        assert not data.startswith(BOM), "%s 带 BOM" % p
        assert b"\r\n" not in data, "%s 有 CRLF" % p
    # fixture 摘要基于最终 LF 磁盘字节
    for rel, meta in EX["files"].items():
        data = (ROOT_FX / rel).read_bytes()
        assert len(data) == meta["bytes"] and hashlib.sha256(data).hexdigest() == meta["sha256"], rel
    for p in FX.rglob("*"):
        name = p.name.lower()
        assert ".nf-tmp" not in name and "undefined" not in name and name not in ("temp", "tmp"), p
    assert not any(part in ("temp", "tmp", "undefined") for p in FX.rglob("*") for part in p.parts)
    # 从 V7-53 order/plan 重建 board+线程，逐字节等于仓库 fixture（固定 at）
    rebuilt = tmp_path / "rebuilt"
    shutil.copytree(ROOT_FX, rebuilt)
    shutil.rmtree(rebuilt / "task-threads")
    shutil.rmtree(rebuilt / "ai-task-boards")
    _rebuild_fixture(rebuilt)
    for rel in EX["files"]:
        assert (rebuilt / rel).read_bytes() == (ROOT_FX / rel).read_bytes(), rel
    assert tt.verify(rebuilt)["state"] == "valid" and tt.verify(ROOT_FX)["state"] == "valid"
    assert tt.show(rebuilt, CID)["thread_digest"] == EX["threads"]["brief"]["thread_digest"] == _rec(ROOT_FX)["thread_digest"]
    # 回归：V7-64 source-coloring fixture 仍 valid；V7-53 slot-candidate sets fixture 仍 valid；V7-53 derive 摘要一致
    scl_root = FIXTURES / "source_coloring" / "root"
    sv = scl.verify(scl_root)
    assert sv["state"] == "valid", sv.get("issues")
    sets = sc.list_sets(ROOT_FX)
    assert sets["count"] == 2 and sets["invalid_count"] == 0 and sets["invalid"] == []
    d = atb.derive(root, "orders/po_ai-board-0001.json", "plans/board-plan.json", at="2026-12-19T02:00:00Z")
    assert d["already"] is True and d["board_id"] == BID and d["board_digest"] == BDIGEST
    # 恰好 14 道测试函数
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests
    perf_gate.enforce(perf_results)
