"""V7-54 澄清问题箱（nf-clarification-box/1）e2e（14 道）。

T01 schema / fixtures / 错误码 / help / docs §116 / plan §10 / 纯 Python；
T02 ask choice/fill 结构化挂真实 V7-53 任务/槽位 + id / task_ref / 幂等 / 多任务；
T03 非法 kind/options/prompt/at/未知任务拒绝零写；
T04 open blocking 阻塞 + 不猜默认值 + optional 非阻塞 + context 任务/槽位查询；
T05 answer 具名 human / option / 填空校验 + answered 不可再答；
T06 answer 进上下文档案 + 答案档案 + source_ref 追溯 answer→question→task→slot→board + verify；
T07 open 直接 close → withdrawn + reason + 无 answer/无上下文 item + verify；
T08 answered close → closed（resolved）保留 answer/上下文 item + 重关/再答拒绝；
T09 状态机守卫与零写；
T10 box 摘要/问题/历史/状态篡改；
T11 context / answer 档案篡改/缺失与重算摘要仍不符；
T12 stale（order 字节/board 缺失/被改）+ show/list/context/写操作行为；
T13 CLI human/JSON/exit/list/show/--root 位置/--task 别名；
T14 性能(<20s) / LF hygiene / V7-53+V7-17 回归 / 恰好 14 道。不调用 AI，未接 MCP/Studio。
"""
from __future__ import annotations

import ast
import contextlib
import copy
import hashlib
import io
import json
import re
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR

sys.path.insert(0, str(CLI_DIR))
from nf_app import ai_task_board as atb  # noqa: E402
from nf_app import clarification_box as cb  # noqa: E402
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import slot_candidates as sc  # noqa: E402
from nf_app.canonical import canonical_bytes, canonical_text, digest, loads_strict, sha256_hex  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "clarification_box"
ROOT_FX = FX / "root"
EX_PATH = FX / "examples.json"
EX = json.loads(EX_PATH.read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "clarification_box"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-54_CLARIFICATION_QUESTION_BOX_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "clarification_box.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "clarification_box_cmd.py"
TEST_FILE = Path(__file__).resolve()
AT = EX["at"]
AT2 = "2026-12-19T02:30:00Z"
AT3 = "2026-12-19T02:31:00Z"
AT4 = "2026-12-19T02:32:00Z"
AT5 = "2026-12-19T02:33:00Z"
AT6 = "2026-12-19T02:34:00Z"
BID = EX["box_id"]
Q1 = EX["question_ids"]["choice_answered"]
QF = EX["question_ids"]["fill_open_blocking"]
QO = EX["question_ids"]["choice_open_optional"]
TASK = EX["task_ids"]["outline"]
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
CLB_CODES = ["NF-CLB-%03d" % i for i in range(1, 6)]
FORBIDDEN = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib", "openai", "anthropic"}
SUBS = ["ask", "show", "list", "answer", "close", "context", "verify"]
VALIDATORS: dict[str, Draft202012Validator] = {}


class _InProcResult:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.returncode = code
        self.stdout = out
        self.stderr = err

    def envelope(self) -> dict:
        text = self.stdout.strip()
        assert text, "stdout 为空；stderr=%s" % self.stderr[:1000]
        assert chr(10) not in text, "--json 必须是单行 JSON"
        env = json.loads(text)
        assert set(env) == {"ok", "exit", "result", "error"}, env
        assert env["exit"] == self.returncode, (env["exit"], self.returncode)
        assert env["ok"] is (env["exit"] == 0), env
        if env["exit"] != 0:
            assert env["error"] and env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env
        return env


def _run_argv(argv: list[str]) -> _InProcResult:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = nf_cli.main(argv)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return _InProcResult(int(code or 0), out.getvalue(), err.getvalue())


def _cli(root: Path, *args: str, human: bool = False, root_last: bool = False) -> _InProcResult:
    if human:
        argv = ["clarification-box", "--root", str(root)] + list(args)
    else:
        argv = ["--json", "clarification-box", "--root", str(root)] + list(args)
    if root_last:
        base = ["clarification-box"] if human else ["--json", "clarification-box"]
        argv = base + list(args) + ["--root", str(root)]
    return _run_argv(argv)


def _ok(res: _InProcResult) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res: _InProcResult, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:1200])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _raises(code: str, fn):
    try:
        fn()
    except Exception as exc:  # AppError
        assert getattr(exc, "code", None) == code, (code, getattr(exc, "code", None), str(exc))
        assert getattr(exc, "message", None) and getattr(exc, "fix", None)
        return exc
    raise AssertionError("expected AppError %s" % code)


def _v(key: str) -> Draft202012Validator:
    if key not in VALIDATORS:
        VALIDATORS[key] = Draft202012Validator(json.loads((SCHEMA_ROOT / cb.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
    return VALIDATORS[key]


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: (cb._epath(e), e.message))
    assert not errs, (key, [(cb._epath(e), e.message) for e in errs][:6])


def _copy(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(ROOT_FX, root)
    return root


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _put(path: Path, doc: dict) -> None:
    path.write_bytes(canonical_bytes(doc))


def _seal_box(doc: dict) -> dict:
    doc["box_digest"] = digest({k: v for k, v in doc.items() if k != "box_digest"})
    return doc


def _box(root: Path) -> dict:
    return loads_strict((root / EX["box_path"]).read_bytes())


def _ctx(root: Path) -> dict:
    return loads_strict((root / EX["context_path"]).read_bytes())


def _closed(node, path: str = "#", cond: bool = False) -> None:
    if isinstance(node, dict):
        if not cond and (node.get("type") == "object" or "properties" in node):
            ap = node.get("additionalProperties")
            assert ap is False or isinstance(ap, dict), "open object at " + path
        for k, v in node.items():
            _closed(v, path + "/" + str(k), cond or k in {"$defs"})
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _closed(v, path + "/" + str(i), cond)


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_help_docs_plan_pure_python() -> None:
    assert len(cb.SCHEMA_FILES) == 7
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(cb.SCHEMA_FILES.values())
    for name in cb.SCHEMA_FILES.values():
        raw = (SCHEMA_ROOT / name).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r\n" not in raw, name
        schema = json.loads(raw.decode("utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
        _closed(schema)
    # fixtures: all files listed, UTF-8 no BOM + LF, sha256/bytes按最终LF磁盘字节复算
    assert EX["schema"] == "nf-clarification-box-examples/1" and EX["root"] == "root"
    actual = sorted(p.relative_to(ROOT_FX).as_posix() for p in ROOT_FX.rglob("*") if p.is_file())
    assert sorted(EX["files"]) == actual
    for rel, meta in EX["files"].items():
        raw = (ROOT_FX / rel).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), rel
        assert b"\r\n" not in raw, rel
        assert hashlib.sha256(raw).hexdigest() == meta["sha256"], rel
        assert len(raw) == meta["bytes"], rel
    assert sha256_hex((ROOT_FX / "orders" / "po_ai-board-0001.json").read_bytes()) == "5e202c70209b0ba7473fa993ee3bdf7b5e0fdc38a89a2e087aea2185525e6982"
    assert sha256_hex((ROOT_FX / "plans" / "board-plan.json").read_bytes()) == "4af9dd5d3d0ccc576df00bb9d2ff4d3152b85150ecb8ee242ed26258ea3a98b3"
    assert EX["board_id"] == "atb_459b75d93a2717dc" and EX["board_digest"] == "133b4a21df4555ece45baaca14a09583bd9e2f1b9427b5421612da24e2f77b4d"
    box = _box(ROOT_FX)
    _validate("box", box)
    assert box["id"] == BID and box["id"] == cb.box_id_for(box["task_ref"])
    assert box["box_digest"] == EX["box_digest"] == digest({k: v for k, v in box.items() if k != "box_digest"})
    assert [q["id"] for q in box["questions"]] == EX["question_ids_all"] == [Q1, QF, QO]
    assert box["task_ref"]["task_id"] == TASK and box["task_ref"]["slot_id"] == "outline"
    assert box["task_ref"]["board_id"] == EX["board_id"] and box["task_ref"]["board_digest"] == EX["board_digest"]
    ctx = _ctx(ROOT_FX)
    _validate("context", ctx)
    assert ctx == cb.build_context(box, EX["box_path"])
    assert ctx["box_digest"] == box["box_digest"]
    assert ctx["context_digest"] == EX["context_digest"] == digest({k: v for k, v in ctx.items() if k != "context_digest"})
    assert ctx["complete"] is False and ctx["blocking_questions"] == [QF] and ctx["open_questions"] == [QF, QO]
    assert ctx["items"][0]["question_id"] == Q1 and ctx["items"][0]["value"] == "专家"
    rec = loads_strict((ROOT_FX / EX["answer_record_path"]).read_bytes())
    _validate("answer", rec)
    assert rec["record_digest"] == EX["answer_record_digest"] == digest({k: v for k, v in rec.items() if k != "record_digest"})
    assert rec["answer"]["answer_digest"] == EX["answer_digest"] and rec["question_id"] == Q1
    assert rec["recorded_at"] == "2026-12-19T02:21:00Z" and rec["answer"]["by"] == "human:alice"
    v = cb.verify(ROOT_FX, BID)
    assert v["state"] == "valid" and v["valid"] is True and v["stale"] is False and v["issues"] == []
    assert v["summary"] == EX["initial_summary"]
    _validate("verify", v)
    # persisted JSON docs validate against their closed schemas
    for rel in (EX["box_path"], EX["context_path"], EX["answer_record_path"]):
        assert b"\r\n" not in (ROOT_FX / rel).read_bytes()
    # error codes
    for i, code in enumerate(CLB_CODES):
        assert code in CODES, code
        assert CODES[code]["severity"] == "error"
        assert CODES[code]["exit"] == [1, 2, 3, 3, 1][i], code
        assert CODES[code]["message"] and CODES[code]["fix"]
    assert b"\r\n" not in (SCHEMA_DIR / "error_codes.json").read_bytes()
    # help: 7 subcommands
    top = _run_argv(["clarification-box", "--help"])
    assert top.returncode == 0 and "clarification-box" in top.stdout
    for sub in SUBS:
        assert sub in top.stdout, sub
        h = _run_argv(["clarification-box", sub, "--help"])
        assert h.returncode == 0, (sub, h.stderr[:300])
        assert "usage:" in h.stdout and sub in h.stdout, sub
    # docs §116 / plan §10
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    assert "## 116." in cli_text and "nf clarification-box" in cli_text
    for sub in SUBS:
        assert sub in cli_text
    assert "nf-clarification-box/1" in cli_text and "nf-clarification-context/1" in cli_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "V7-54" in plan_text and "nf-clarification-box/1" in plan_text and "task-122" in plan_text
    # pure Python module/CLI wrapper: no subprocess/tempfile/shutil/network/SDK
    for mod in (MODULE, CMD_MODULE):
        tree = ast.parse(mod.read_text(encoding="utf-8"))
        roots: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                roots.add(node.module.split(".")[0])
        assert not (roots & FORBIDDEN), (mod.name, roots & FORBIDDEN)
        src = mod.read_text(encoding="utf-8")
        for bad in ("subprocess.", "tempfile.", "shutil.", "urllib.", "requests.", "time.sleep"):
            assert bad not in src, (mod.name, bad)
        assert "aisdk" not in src and "openai" not in src and "anthropic" not in src


# --------------------------------------------------------------------------- T02
def test_t02_ask_choice_fill_real_task_slot_idempotent(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    res = _ok(_cli(root, "ask", "brief", "--kind", "choice", "--prompt", "目标读者是谁？", "--option", "新手", "--option", "专家", "--at", AT2))
    _validate("operation", res)
    box = res["box"]
    _validate("box", box)
    ctx = res["context"]
    _validate("context", ctx)
    assert res["action"] == "ask" and res["written"] is True and res["already"] is False and res["schema"] == cb.OPERATION_SCHEMA
    assert box["task_id"] == EX["task_ids"]["brief"] and box["slot_id"] == "brief"
    tref = box["task_ref"]
    assert tref == {
        "board_id": EX["board_id"],
        "board_path": "ai-task-boards/" + EX["board_id"] + ".json",
        "board_digest": EX["board_digest"],
        "task_id": EX["task_ids"]["brief"],
        "slot_id": "brief",
        "slot_path": "orders/po_ai-board-0001.json",
        "slot_pointer": "/inputs/0",
    }
    assert res["box_id"] == box["id"] == cb.box_id_for(tref)
    assert res["box_path"] == "clarification-boxes/" + box["id"] + ".json"
    assert res["box_digest"] == box["box_digest"] == digest({k: v for k, v in box.items() if k != "box_digest"})
    q = box["questions"][0]
    assert res["question"] == q
    assert q["kind"] == "choice" and q["options"] == ["新手", "专家"] and q["blocking"] is True and q["status"] == "open"
    assert "answer" not in q and "closed" not in q
    assert q["id"] == cb.question_id_for(box["id"], "choice", "目标读者是谁？", ["新手", "专家"])
    assert box["history"] == [{"seq": 1, "at": AT2, "action": "ask", "question_id": q["id"], "from": None, "to": "open", "by": None, "detail": "blocking"}]
    assert ctx == cb.build_context(box, res["box_path"])
    assert ctx["items"] == [] and ctx["open_questions"] == [q["id"]] and ctx["blocking_questions"] == [q["id"]] and ctx["complete"] is False
    assert (root / res["box_path"]).read_bytes() == canonical_bytes(box)
    assert (root / cb.context_path_for(box["task_id"])).read_bytes() == canonical_bytes(ctx)
    assert not (root / cb.answer_source_ref(box["task_id"], q["id"])).exists()
    # fill on same box (resolved via att_ id); choice on same box with --optional
    r2 = _ok(_cli(root, "ask", tref["task_id"], "--kind", "fill", "--prompt", "时间范围？", "--at", AT2))
    q2 = r2["question"]
    assert r2["box_id"] == box["id"] and q2["kind"] == "fill" and "options" not in q2 and q2["blocking"] is True
    assert r2["context"]["open_questions"] == [q["id"], q2["id"]] and r2["context"]["blocking_questions"] == [q["id"], q2["id"]]
    r3 = _ok(_cli(root, "ask", "brief", "--kind", "choice", "--prompt", "是否附摘要？", "--option", "是", "--option", "否", "--optional", "--at", AT3))
    q3 = r3["question"]
    assert q3["blocking"] is False and q3["id"] in r3["context"]["open_questions"]
    assert r3["context"]["blocking_questions"] == [q["id"], q2["id"]]
    assert r3["context"]["blocking_questions"] == [x for x in r3["context"]["open_questions"] if x != q3["id"]]
    # same question same blocking -> idempotent zero-write
    snap = _tree(root)
    again = _ok(_cli(root, "ask", "brief", "--kind", "choice", "--prompt", "目标读者是谁？", "--option", "新手", "--option", "专家", "--at", AT4))
    assert again["written"] is False and again["already"] is True and again["question"]["id"] == q["id"]
    assert _tree(root) == snap
    # another task -> different box (att_ id input, draft slot pointer /inputs/3)
    r4 = _ok(_cli(root, "ask", EX["task_ids"]["draft"], "--kind", "fill", "--prompt", "draft 补充要求？", "--at", AT3))
    assert r4["box_id"] != box["id"] and r4["box"]["slot_id"] == "draft"
    assert r4["box"]["task_id"] == EX["task_ids"]["draft"]
    assert r4["box"]["task_ref"]["slot_pointer"] == "/inputs/3"
    assert r4["context"]["task_id"] == EX["task_ids"]["draft"] and r4["context"]["complete"] is False
    assert (root / res["box_path"]).is_file() and (root / r4["box_path"]).is_file()


# --------------------------------------------------------------------------- T03
def test_t03_invalid_ask_rejected_zero_write(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    snap = _tree(root)

    def bad(*args: str, code: str = "NF-CLB-001") -> None:
        _err(_cli(root, "ask", *args), code)
        assert _tree(root) == snap, args

    bad("brief", "--kind", "choice", "--prompt", "p", "--option", "only")
    bad("brief", "--kind", "choice", "--prompt", "p", "--option", "a", "--option", "a")
    bad("brief", "--kind", "choice", "--prompt", "p", "--option", "a", "--option", " a ")
    bad("brief", "--kind", "choice", "--prompt", "p", "--option", "a", "--option", "   ")
    bad("brief", "--kind", "choice", "--prompt", "p")
    bad("brief", "--kind", "choice", "--prompt", "p", "--option", "x" * 101, "--option", "b")
    bad("brief", "--kind", "choice", "--prompt", "p", *[x for i in range(21) for x in ("--option", "o" + str(i))])
    bad("brief", "--kind", "fill", "--prompt", "p", "--option", "a", "--option", "b")
    bad("brief", "--kind", "fill", "--prompt", "")
    bad("brief", "--kind", "fill", "--prompt", "   ")
    bad("brief", "--kind", "fill", "--prompt", "x" * 1001)
    bad("brief", "--kind", "fill", "--prompt", "p", "--at", "x" * 65)
    bad("ghostslot", "--kind", "fill", "--prompt", "p", code="NF-CLB-002")
    bad("att_0000000000000000", "--kind", "fill", "--prompt", "p", code="NF-CLB-002")
    bad("", "--kind", "fill", "--prompt", "p")
    # unknown kind: CLI arg parse rejects (non-zero, zero write); module validates -> 001
    r = _cli(root, "ask", "brief", "--kind", "rating", "--prompt", "p")
    assert r.returncode != 0 and _tree(root) == snap
    _raises("NF-CLB-001", lambda: cb.ask(root, "brief", "rating", "p"))
    assert _tree(root) == snap
    # missing positional TASK: argparse usage error non-zero, zero write
    r = _cli(root, "--kind", "fill", "--prompt", "p")
    assert r.returncode != 0 and _tree(root) == snap
    # valid fill then same question different blocking -> 001 zero write; same blocking idempotent
    ok = _ok(_cli(root, "ask", "brief", "--kind", "fill", "--prompt", "同一问题", "--at", AT2))
    qid = ok["question"]["id"]
    snap2 = _tree(root)
    _err(_cli(root, "ask", "brief", "--kind", "fill", "--prompt", "同一问题", "--optional", "--at", AT3), "NF-CLB-001")
    assert _tree(root) == snap2
    again = _ok(_cli(root, "ask", "brief", "--kind", "fill", "--prompt", "同一问题", "--at", AT4))
    assert again["already"] is True and again["written"] is False and again["question"]["id"] == qid
    assert _tree(root) == snap2
    # invalid board name -> 002 zero write
    _err(_cli(root, "ask", "brief", "--kind", "fill", "--prompt", "p2", "--board", "atb_0000000000000000"), "NF-CLB-002")
    assert _tree(root) == snap2


# --------------------------------------------------------------------------- T04
def test_t04_open_blocking_no_guess_optional_nonblocking(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    out = _ok(_cli(root, "context", "outline"))
    _validate("context", out)
    assert out == _ctx(root)
    assert out["task_id"] == TASK and out["slot_id"] == "outline" and out["box_id"] == BID
    assert out["complete"] is False and out["blocking_questions"] == [QF] and out["open_questions"] == [QF, QO]
    assert len(out["items"]) == 1
    item = out["items"][0]
    assert item["question_id"] == Q1 and item["value"] == "专家" and item["by"] == "human:alice"
    assert set(item) == {"id", "question_id", "question_kind", "prompt", "answer_digest", "value", "by", "at", "task_id", "slot_id", "board_id", "board_digest", "source_ref"}
    assert all(it["question_id"] not in out["open_questions"] for it in out["items"])
    # no guessed/default value: the unchosen option appears nowhere in context; open questions have no items
    assert "新手" not in canonical_text(out)
    assert all(it["question_id"] != QF and it["question_id"] != QO for it in out["items"])
    assert out["context_digest"] == digest({k: v for k, v in out.items() if k != "context_digest"})
    # same context by att_/slot/clb/path and --task alias
    for ref in (TASK, "outline", BID, EX["box_path"]):
        assert _ok(_cli(root, "context", ref)) == out
        assert _ok(_cli(root, "context", "--task", ref)) == out
    # answer blocking fill -> complete true, optional still open but nonblocking and no guessed item
    res = _ok(_cli(root, "answer", BID, QF, "--by", "alice", "--text", "事实一" + chr(10) + "事实二", "--at", AT2))
    ctx = res["context"]
    _validate("context", ctx)
    assert ctx["complete"] is True and ctx["blocking_questions"] == [] and ctx["open_questions"] == [QO]
    assert len(ctx["items"]) == 2 and any(it["question_id"] == QF for it in ctx["items"])
    assert all(it["question_id"] != QO for it in ctx["items"])
    assert _ok(_cli(root, "context", "outline")) == ctx
    # fresh blocking question on brief blocks with empty items (nothing guessed)
    r = _ok(_cli(root, "ask", "brief", "--kind", "fill", "--prompt", "目标读者年龄段？", "--at", AT3))
    ctx2 = _ok(_cli(root, "context", "brief"))
    assert ctx2["complete"] is False and ctx2["blocking_questions"] == [r["question"]["id"]]
    assert ctx2["open_questions"] == [r["question"]["id"]] and ctx2["items"] == []
    assert _ok(_cli(root, "context", r["box_id"])) == ctx2
    # no box for notes -> 002
    _err(_cli(root, "context", "notes"), "NF-CLB-002")


# --------------------------------------------------------------------------- T05
def test_t05_answer_validation_human_and_not_answerable_again(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    snap = _tree(root)

    def bad(*args: str, code: str = "NF-CLB-001") -> None:
        _err(_cli(root, "answer", *args), code)
        assert _tree(root) == snap, args

    bad(BID, QO, "--by", "bob", "--value", "maybe")
    bad(BID, QO, "--by", "bob", "--value", "  ")
    bad(BID, QO, "--by", "", "--value", "需要")
    bad(BID, QO, "--by", "ai", "--value", "需要")
    bad(BID, QO, "--by", "bot:x", "--value", "需要")
    bad(BID, QO, "--by", "assistant", "--value", "需要")
    bad(BID, QO, "--by", "auto", "--value", "需要")
    bad(BID, QO, "--by", "human:", "--value", "需要")
    bad(BID, QO, "--by", "bob", "--value", "需要", "--at", "x" * 65)
    bad(BID, QF, "--by", "bob", "--value", "   ")
    bad(BID, QF, "--by", "bob", "--value", "x" * 4001)
    r_both = _cli(root, "answer", BID, QF, "--by", "bob", "--value", "", "--text", "x")
    assert r_both.returncode != 0 and _tree(root) == snap
    _raises("NF-CLB-001", lambda: cb.answer(root, BID, QF, by="bob", value="", text="x"))
    assert _tree(root) == snap
    bad(BID, "clq_0000000000000000", "--by", "bob", "--value", "需要", code="NF-CLB-002")
    assert _tree(root) == snap
    # valid choice answer by named human (alice -> human:alice)
    res = _ok(_cli(root, "answer", BID, QO, "--by", "bob", "--value", "需要", "--at", AT2))
    _validate("operation", res)
    _validate("box", res["box"])
    _validate("context", res["context"])
    q = next(x for x in res["box"]["questions"] if x["id"] == QO)
    assert q["status"] == "answered" and "closed" not in q
    ans = q["answer"]
    assert ans == {"value": "需要", "by": "human:bob", "at": AT2, "answer_digest": digest({"value": "需要", "by": "human:bob", "at": AT2})}
    h = res["box"]["history"][-1]
    assert h["action"] == "answer" and h["from"] == "open" and h["to"] == "answered" and h["by"] == "human:bob" and h["question_id"] == QO
    assert res["context"]["complete"] is False and QO not in res["context"]["open_questions"]
    assert len(res["context"]["items"]) == 2
    assert (root / cb.answer_source_ref(TASK, QO)).is_file()
    # answered cannot be answered again (zero write)
    snap = _tree(root)
    _err(_cli(root, "answer", BID, QO, "--by", "carol", "--value", "不需要"), "NF-CLB-005")
    assert _tree(root) == snap
    # fill multiline by human:carol -> complete true (optional already answered)
    res2 = _ok(_cli(root, "answer", BID, QF, "--by", "human:carol", "--text", "事实A" + chr(10) + "事实B", "--at", AT3))
    q2 = next(x for x in res2["box"]["questions"] if x["id"] == QF)
    assert q2["status"] == "answered" and q2["answer"]["value"] == "事实A" + chr(10) + "事实B"
    assert q2["answer"]["by"] == "human:carol" and q2["answer"]["at"] == AT3
    assert res2["context"]["complete"] is True and len(res2["context"]["items"]) == 3
    assert res2["context"]["blocking_questions"] == [] and res2["context"]["open_questions"] == []
    assert _ok(_cli(root, "verify", BID))["state"] == "valid"


# --------------------------------------------------------------------------- T06
def test_t06_answer_enters_context_archive_and_trace_chain(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    res = _ok(_cli(root, "answer", BID, QF, "--by", "carol", "--text", "事实A" + chr(10) + "事实B", "--at", AT3))
    box = res["box"]
    ctx = res["context"]
    _validate("box", box)
    _validate("context", ctx)
    q = next(x for x in box["questions"] if x["id"] == QF)
    a = q["answer"]
    assert ctx == cb.build_context(box, EX["box_path"]) == _ok(_cli(root, "context", TASK))
    assert (root / EX["context_path"]).read_bytes() == canonical_bytes(ctx)
    assert ctx["context_digest"] == digest({k: v for k, v in ctx.items() if k != "context_digest"})
    items = [it for it in ctx["items"] if it["question_id"] == QF]
    assert len(items) == 1
    it = items[0]
    assert it["id"] == cb.context_item_id(box["task_id"], QF)
    assert it["value"] == a["value"] == "事实A" + chr(10) + "事实B"
    assert it["by"] == a["by"] == "human:carol" and it["at"] == a["at"] == AT3
    assert it["answer_digest"] == a["answer_digest"]
    assert it["question_kind"] == "fill" and it["prompt"] == q["prompt"]
    assert it["task_id"] == box["task_id"] == TASK and it["slot_id"] == "outline"
    assert it["board_id"] == EX["board_id"] and it["board_digest"] == EX["board_digest"]
    assert it["source_ref"] == "clarification-answers/" + TASK + "/" + QF + ".json"
    # answer archive record
    rec = loads_strict((root / it["source_ref"]).read_bytes())
    _validate("answer", rec)
    assert rec["record_digest"] == digest({k: v for k, v in rec.items() if k != "record_digest"})
    assert rec["answer"] == a and rec["question_id"] == QF and rec["task_id"] == TASK
    assert rec["slot_id"] == "outline" and rec["board_id"] == EX["board_id"] and rec["board_digest"] == EX["board_digest"]
    assert rec["box_id"] == BID and rec["kind"] == "fill" and rec["prompt"] == q["prompt"]
    assert rec["recorded_at"] == AT3
    # trace answer -> question -> task -> slot -> board -> order
    board = loads_strict((root / "ai-task-boards" / (EX["board_id"] + ".json")).read_bytes())
    assert board["board_digest"] == it["board_digest"]
    task = next(t for t in board["tasks"] if t["id"] == it["task_id"])
    assert task["slot"]["slot_id"] == it["slot_id"] == "outline"
    order = loads_strict((root / task["slot"]["path"]).read_bytes())
    slotobj = atb._resolve_pointer(order, task["slot"]["pointer"])
    assert slotobj["slot"] == it["slot_id"]
    assert box["questions"][[x["id"] for x in box["questions"]].index(QF)]["answer"]["answer_digest"] == it["answer_digest"]
    v = _ok(_cli(root, "verify", BID))
    assert v["state"] == "valid" and v["counts"]["answers_checked"] == 2 and v["summary"]["context_items"] == 2


# --------------------------------------------------------------------------- T07
def test_t07_close_open_is_withdrawn_with_reason_no_item(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    res = _ok(_cli(root, "close", BID, QF, "--by", "bob", "--reason", "用户决定不提供", "--at", AT4))
    _validate("operation", res)
    _validate("box", res["box"])
    _validate("context", res["context"])
    q = next(x for x in res["box"]["questions"] if x["id"] == QF)
    assert q["status"] == "withdrawn" and "answer" not in q
    assert q["closed"] == {"by": "human:bob", "at": AT4, "reason": "用户决定不提供"}
    h = res["box"]["history"][-1]
    assert h["action"] == "close" and h["from"] == "open" and h["to"] == "withdrawn" and h["by"] == "human:bob" and h["detail"] == "用户决定不提供"
    ctx = res["context"]
    assert ctx["complete"] is True and ctx["blocking_questions"] == [] and QF not in ctx["open_questions"] and QO in ctx["open_questions"]
    assert [it["question_id"] for it in ctx["items"]] == [Q1]
    assert not (root / cb.answer_source_ref(TASK, QF)).exists()
    assert _ok(_cli(root, "verify", BID))["state"] == "valid"
    # withdrawn cannot be answered nor re-closed; zero write
    snap = _tree(root)
    _err(_cli(root, "close", BID, QF, "--by", "bob", "--reason", "再关"), "NF-CLB-005")
    _err(_cli(root, "answer", BID, QF, "--by", "bob", "--value", "迟到的答案"), "NF-CLB-005")
    assert _tree(root) == snap
    # close needs non-empty reason and named human; unknown question -> 002; zero write
    _err(_cli(root, "close", BID, QO, "--by", "bob", "--reason", "   "), "NF-CLB-001")
    _err(_cli(root, "close", BID, QO, "--by", "ai", "--reason", "x"), "NF-CLB-001")
    _err(_cli(root, "close", BID, "clq_0000000000000000", "--by", "bob", "--reason", "x"), "NF-CLB-002")
    assert _tree(root) == snap


# --------------------------------------------------------------------------- T08
def test_t08_close_answered_is_closed_resolved_keeps_answer_and_item(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    before = _box(root)
    before_answer = copy.deepcopy(before["questions"][0]["answer"])
    before_ctx = _ctx(root)
    res = _ok(_cli(root, "close", BID, Q1, "--by", "human:dave", "--reason", "已确认专家读者", "--at", AT5))
    _validate("operation", res)
    _validate("box", res["box"])
    _validate("context", res["context"])
    q = res["box"]["questions"][0]
    assert q["id"] == Q1 and q["status"] == "closed"
    assert q["answer"] == before_answer
    assert q["closed"] == {"by": "human:dave", "at": AT5, "reason": "已确认专家读者"}
    h = res["box"]["history"][-1]
    assert h["action"] == "close" and h["from"] == "answered" and h["to"] == "closed" and h["by"] == "human:dave" and h["detail"] == "已确认专家读者"
    assert res["context"]["items"] == before_ctx["items"]
    assert res["context"]["items"][0]["value"] == "专家"
    assert res["context"]["complete"] is False and res["context"]["blocking_questions"] == [QF]
    assert res["context"]["box_digest"] == res["box"]["box_digest"] != before["box_digest"]
    assert (root / cb.answer_source_ref(TASK, Q1)).is_file()
    v = _ok(_cli(root, "verify", BID))
    assert v["state"] == "valid" and v["summary"]["closed"] == 1 and v["summary"]["answered"] == 0 and v["counts"]["answers_checked"] == 1
    # closed cannot be re-closed or re-answered; zero write
    snap = _tree(root)
    _err(_cli(root, "close", BID, Q1, "--by", "dave", "--reason", "重关"), "NF-CLB-005")
    _err(_cli(root, "answer", BID, Q1, "--by", "dave", "--value", "新手"), "NF-CLB-005")
    assert _tree(root) == snap
    # resolved answer stays in context even after box digest changes; archive still traceable
    ctx = _ok(_cli(root, "context", "outline"))
    assert len(ctx["items"]) == 1 and ctx["items"][0]["answer_digest"] == before_answer["answer_digest"]


# --------------------------------------------------------------------------- T09
def test_t09_state_machine_guards_zero_write(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    # open optional -> withdrawn; then re-close/answer rejected
    r = _ok(_cli(root, "close", BID, QO, "--by", "eve", "--reason", "无需摘要", "--at", AT4))
    assert r["question"]["status"] == "withdrawn"
    snap = _tree(root)
    _err(_cli(root, "close", BID, QO, "--by", "eve", "--reason", "再关"), "NF-CLB-005")
    _err(_cli(root, "answer", BID, QO, "--by", "eve", "--value", "需要"), "NF-CLB-005")
    assert _tree(root) == snap
    # answer blocking fill once; second answer rejected; answer keeps first value
    r2 = _ok(_cli(root, "answer", BID, QF, "--by", "eve", "--value", "事实X", "--at", AT5))
    assert r2["question"]["answer"]["value"] == "事实X"
    snap = _tree(root)
    _err(_cli(root, "answer", BID, QF, "--by", "eve", "--value", "事实Y"), "NF-CLB-005")
    assert _tree(root) == snap
    # close answered -> closed; then re-close/re-answer rejected; statuses/summary
    r3 = _ok(_cli(root, "close", BID, QF, "--by", "eve", "--reason", "已确认", "--at", AT6))
    assert r3["question"]["status"] == "closed" and r3["question"]["answer"]["value"] == "事实X"
    snap = _tree(root)
    _err(_cli(root, "close", BID, QF, "--by", "eve", "--reason", "重关"), "NF-CLB-005")
    _err(_cli(root, "answer", BID, QF, "--by", "eve", "--value", "事实Z"), "NF-CLB-005")
    assert _tree(root) == snap
    v = _ok(_cli(root, "verify", BID))
    assert v["state"] == "valid"
    assert v["summary"]["open"] == 0 and v["summary"]["blocking_open"] == 0 and v["summary"]["closed"] == 1 and v["summary"]["withdrawn"] == 1 and v["summary"]["answered"] == 1
    ctx = _ok(_cli(root, "context", BID))
    assert ctx["complete"] is True and len(ctx["items"]) == 2
    # state machine module also rejects directly (answered -> answered)
    _raises("NF-CLB-005", lambda: cb.answer(root, BID, Q1, by="eve", value="新手"))


# --------------------------------------------------------------------------- T10
def test_t10_box_tamper_detected(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    bp = root / EX["box_path"]
    orig = bp.read_bytes()
    fill_q = EX["question_ids"]["fill_open_blocking"]

    def codes(v: dict) -> set[str]:
        return {i["code"] for i in v["issues"]}

    # a) prompt changed without recompute -> digest + question id mismatch
    d = loads_strict(orig)
    d["questions"][0]["prompt"] = "目标读者是谁（被改）？"
    _put(bp, d)
    v = cb.verify(root, BID)
    _validate("verify", v)
    assert v["state"] == "invalid" and v["valid"] is False and v["stale"] is False and v["checks"]["box_digest"] is False
    assert "box_digest_mismatch" in codes(v) and "question_id_mismatch" in codes(v)
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    e = _err(_cli(root, "verify", BID), "NF-CLB-003")
    assert e["result"]["state"] == "invalid" and e["result"]["issues"]
    _err(_cli(root, "context", BID), "NF-CLB-003")
    snap = _tree(root)
    _err(_cli(root, "answer", BID, fill_q, "--by", "bob", "--value", "x"), "NF-CLB-003")
    _err(_cli(root, "close", BID, fill_q, "--by", "bob", "--reason", "x"), "NF-CLB-003")
    _err(_cli(root, "ask", "outline", "--kind", "fill", "--prompt", "新问题", "--at", AT2), "NF-CLB-003")
    assert _tree(root) == snap
    # b) recompute box_digest after prompt tamper -> still question id + context mismatch
    _seal_box(d)
    _put(bp, d)
    v = cb.verify(root, BID)
    assert v["state"] == "invalid" and "question_id_mismatch" in codes(v) and "context_mismatch" in codes(v)
    assert "box_digest_mismatch" not in codes(v)
    # c) box_digest field tamper
    d = loads_strict(orig)
    d["box_digest"] = "0" * 64
    _put(bp, d)
    v = cb.verify(root, BID)
    assert v["state"] == "invalid" and "box_digest_mismatch" in codes(v)
    # d) history seq tamper with recomputed digest -> history_seq_mismatch (box id unaffected)
    d = loads_strict(orig)
    d["history"][0]["seq"] = 5
    _seal_box(d)
    _put(bp, d)
    v = cb.verify(root, BID)
    assert v["state"] == "invalid" and "history_seq_mismatch" in codes(v) and v["checks"]["history"] is False
    # e) box id tamper
    d = loads_strict(orig)
    d["id"] = "clb_" + "0" * 16
    _put(bp, d)
    v = cb.verify(root, BID)
    assert v["state"] == "invalid" and "box_id_mismatch" in codes(v)
    # f) status tamper (open -> closed with fake closed) with recomputed digest -> history/context inconsistent
    d = loads_strict(orig)
    q = next(x for x in d["questions"] if x["id"] == fill_q)
    fake_val = "伪造答案"
    q["status"] = "answered"
    q["answer"] = {"value": fake_val, "by": "human:mallory", "at": AT6, "answer_digest": digest({"value": fake_val, "by": "human:mallory", "at": AT6})}
    _seal_box(d)
    _put(bp, d)
    v = cb.verify(root, BID)
    assert v["state"] == "invalid"
    assert "history_state_mismatch" in codes(v) and "context_mismatch" in codes(v) and "answer_archive_missing" in codes(v)
    # g) answer.value tamper without recompute -> digest + answer digest mismatch
    d = loads_strict(orig)
    d["questions"][0]["answer"]["value"] = "新手"
    _put(bp, d)
    v = cb.verify(root, BID)
    assert v["state"] == "invalid" and "box_digest_mismatch" in codes(v) and "answer_digest_mismatch" in codes(v)
    # h) tamper value + recompute answer_digest + box_digest + context -> archive mismatch
    d = loads_strict(orig)
    ans = d["questions"][0]["answer"]
    ans["value"] = "新手"
    ans["answer_digest"] = digest({"value": "新手", "by": ans["by"], "at": ans["at"]})
    _seal_box(d)
    _put(bp, d)
    cp = root / EX["context_path"]
    ctx = cb.build_context(d, EX["box_path"])
    _put(cp, ctx)
    v = cb.verify(root, BID)
    assert v["state"] == "invalid" and "answer_archive_mismatch" in codes(v) and "box_digest_mismatch" not in codes(v)
    # i) answer_not_option: tamper value to a non-option and recompute all digests -> answer_not_option
    d = loads_strict(orig)
    ans = d["questions"][0]["answer"]
    ans["value"] = "外星读者"
    ans["answer_digest"] = digest({"value": "外星读者", "by": ans["by"], "at": ans["at"]})
    _seal_box(d)
    _put(bp, d)
    _put(cp, cb.build_context(d, EX["box_path"]))
    v = cb.verify(root, BID)
    assert v["state"] == "invalid" and "answer_not_option" in codes(v)
    # restore -> valid again (read-only verify does not repair)
    bp.write_bytes(orig)
    cp.write_bytes((ROOT_FX / EX["context_path"]).read_bytes())
    assert cb.verify(root, BID)["state"] == "valid"


# --------------------------------------------------------------------------- T11
def test_t11_context_and_answer_archive_tamper_missing(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    cp = root / EX["context_path"]
    orig_ctx = cp.read_bytes()
    rp = root / EX["answer_record_path"]
    orig_rec = rp.read_bytes()

    def codes(v: dict) -> set[str]:
        return {i["code"] for i in v["issues"]}

    # a) context item value tamper without recompute
    d = loads_strict(orig_ctx)
    d["items"][0]["value"] = "新手"
    _put(cp, d)
    v = cb.verify(root, BID)
    _validate("verify", v)
    assert v["state"] == "invalid" and "context_digest_mismatch" in codes(v) and "context_mismatch" in codes(v)
    assert v["checks"]["context"] is False
    _err(_cli(root, "verify", BID), "NF-CLB-003")
    _err(_cli(root, "context", BID), "NF-CLB-003")
    snap = _tree(root)
    _err(_cli(root, "answer", BID, QF, "--by", "bob", "--value", "x"), "NF-CLB-003")
    assert _tree(root) == snap
    # b) recompute context_digest -> still mismatch with box projection
    d = loads_strict(orig_ctx)
    d["items"][0]["value"] = "新手"
    d["context_digest"] = digest({k: x for k, x in d.items() if k != "context_digest"})
    _put(cp, d)
    v = cb.verify(root, BID)
    assert v["state"] == "invalid" and "context_mismatch" in codes(v) and "context_digest_mismatch" not in codes(v)
    # c) context removed -> context_missing, fail-closed
    cp.unlink()
    v = cb.verify(root, BID)
    assert v["state"] == "invalid" and "context_missing" in codes(v) and v["checks"]["context"] is False
    _err(_cli(root, "context", BID), "NF-CLB-003")
    cp.write_bytes(orig_ctx)
    # d) answer archive removed -> answer_archive_missing
    rp.unlink()
    v = cb.verify(root, BID)
    assert v["state"] == "invalid" and "answer_archive_missing" in codes(v) and v["checks"]["answers"] is False
    # e) answer archive value tamper without recompute
    d = loads_strict(orig_rec)
    d["answer"]["value"] = "新手"
    _put(rp, d)
    v = cb.verify(root, BID)
    assert v["state"] == "invalid" and "answer_record_digest_mismatch" in codes(v) and "answer_archive_mismatch" in codes(v)
    # f) recompute record_digest -> still archive fields mismatch vs box
    d["record_digest"] = digest({k: x for k, x in d.items() if k != "record_digest"})
    _put(rp, d)
    v = cb.verify(root, BID)
    assert v["state"] == "invalid" and "answer_archive_mismatch" in codes(v) and "answer_record_digest_mismatch" not in codes(v)
    # g) box/answer/context all still intact after restore -> valid
    cp.write_bytes(orig_ctx)
    rp.write_bytes(orig_rec)
    assert cb.verify(root, BID)["state"] == "valid"
    # h) context schema-invalid (e.g. extra/default field injected) -> schema_invalid
    d = loads_strict(orig_ctx)
    d["items"][0]["default"] = "新手"
    _put(cp, d)
    v = cb.verify(root, BID)
    assert v["state"] == "invalid" and "schema_invalid" in codes(v)
    cp.write_bytes(orig_ctx)
    assert cb.verify(root, BID)["state"] == "valid"


# --------------------------------------------------------------------------- T12
def test_t12_stale_v7_53_task_slot_reference(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    op = root / "orders" / "po_ai-board-0001.json"
    raw_order = op.read_bytes()
    board_rel = "ai-task-boards/" + EX["board_id"] + ".json"
    raw_board = (root / board_rel).read_bytes()
    # a) order bytes changed -> V7-53 board stale -> our verify stale
    op.write_bytes(raw_order + b"  ")
    v = cb.verify(root, BID)
    _validate("verify", v)
    assert v["state"] == "stale" and v["stale"] is True and v["valid"] is False and v["checks"]["task_ref"] is False
    assert set(i["code"] for i in v["issues"]) <= cb.STALE_CODES
    assert "board_changed" in {i["code"] for i in v["issues"]}
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    e = _err(_cli(root, "verify", BID), "NF-CLB-004")
    assert e["result"]["state"] == "stale"
    # show/list read-only still return and say stale
    sh = _ok(_cli(root, "show", BID))
    _validate("show", sh)
    assert sh["state"] == "stale" and sh["stale"] is True and "stale" in sh["human"]
    ls = _ok(_cli(root, "list"))
    _validate("list", ls)
    entry = next(b for b in ls["boxes"] if b["box_id"] == BID)
    assert entry["state"] == "stale" and entry["valid"] is False and entry["stale"] is True and entry["issues_count"] >= 1
    # context fail-closed 004; all box writes refuse 004 with zero write
    _err(_cli(root, "context", "outline"), "NF-CLB-004")
    snap = _tree(root)
    _err(_cli(root, "answer", BID, QO, "--by", "bob", "--value", "需要"), "NF-CLB-004")
    _err(_cli(root, "close", BID, QF, "--by", "bob", "--reason", "x"), "NF-CLB-004")
    _err(_cli(root, "ask", "outline", "--kind", "fill", "--prompt", "新问题"), "NF-CLB-004")
    assert _tree(root) == snap
    # restore order; delete board file -> stale board_missing; no task to ask -> 002
    op.write_bytes(raw_order)
    (root / board_rel).unlink()
    v = cb.verify(root, BID)
    assert v["state"] == "stale" and "board_missing" in {i["code"] for i in v["issues"]}
    _err(_cli(root, "verify", BID), "NF-CLB-004")
    _err(_cli(root, "ask", "brief", "--kind", "fill", "--prompt", "新问题"), "NF-CLB-002")
    # restore board; tamper board bytes -> reference changed (stale); context 004
    (root / board_rel).write_bytes(raw_board)
    assert cb.verify(root, BID)["state"] == "valid"
    bdoc = loads_strict(raw_board)
    bdoc["summary"]["ready"] = bdoc["summary"]["ready"] + 1
    _put(root / board_rel, bdoc)
    v = cb.verify(root, BID)
    assert v["state"] == "stale" and "board_changed" in {i["code"] for i in v["issues"]}
    _err(_cli(root, "verify", BID), "NF-CLB-004")
    _err(_cli(root, "context", BID), "NF-CLB-004")
    snap = _tree(root)
    _err(_cli(root, "answer", BID, QO, "--by", "bob", "--value", "需要"), "NF-CLB-004")
    assert _tree(root) == snap
    # restore -> valid
    (root / board_rel).write_bytes(raw_board)
    assert cb.verify(root, BID)["state"] == "valid"


# --------------------------------------------------------------------------- T13
def test_t13_cli_human_json_list_show_flags(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    r = _cli(root, "verify", BID)
    env = r.envelope()
    assert env["ok"] is True and env["exit"] == 0 and env["result"]["state"] == "valid" and r.returncode == 0
    _validate("verify", env["result"])
    h = _cli(root, "verify", BID, human=True)
    assert h.returncode == 0 and "state=valid" in h.stdout and "澄清问题箱 verify" in h.stdout and "全部一致" in h.stdout
    h = _cli(root, "show", BID, human=True)
    assert h.returncode == 0 and "澄清问题箱" in h.stdout and "目标读者是谁" in h.stdout and "阻塞" in h.stdout and QF in h.stdout
    h = _cli(root, "context", "outline", human=True)
    assert h.returncode == 0 and "complete=false" in h.stdout and "阻塞" in h.stdout and "专家" in h.stdout and "source_ref=" in h.stdout
    h = _cli(root, "list", human=True)
    assert h.returncode == 0 and "澄清问题箱列表" in h.stdout and BID in h.stdout
    # --root after subcommand args works; --json after top-level works
    r2 = _cli(root, "verify", BID, root_last=True)
    assert r2.returncode == 0 and _ok(r2)["state"] == "valid"
    # human ask -> then list/show/answer/close human
    ha = _cli(root, "ask", "notes", "--kind", "choice", "--prompt", "语气风格？", "--option", "简洁", "--option", "详细", "--at", AT2, human=True)
    assert ha.returncode == 0 and "已写入" in ha.stdout and "clarification-boxes/" in ha.stdout
    ls = _ok(_cli(root, "list"))
    _validate("list", ls)
    assert ls["count"] == 2 and digest({k: v for k, v in ls.items() if k != "list_digest"}) == ls["list_digest"]
    nb = next(b for b in ls["boxes"] if b["slot_id"] == "notes")
    assert nb["state"] == "valid" and nb["task_id"] == EX["task_ids"]["notes"] and nb["summary"]["open"] == 1 and nb["summary"]["blocking_open"] == 1 and nb["issues_count"] == 0
    sh = _ok(_cli(root, "show", nb["box_id"]))
    _validate("show", sh)
    assert sh["state"] == "valid" and sh["valid"] is True
    assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    qid = sh["questions"][0]["id"]
    h = _cli(root, "answer", nb["box_id"], qid, "--by", "zoe", "--value", "简洁", "--at", AT3, human=True)
    assert h.returncode == 0 and "answer" in h.stdout and "complete=true" in h.stdout
    h = _cli(root, "close", nb["box_id"], qid, "--by", "zoe", "--reason", "已确认", "--at", AT4, human=True)
    assert h.returncode == 0 and "closed" in h.stdout
    # ask fill human with --optional -> complete stays true
    h = _cli(root, "ask", nb["task_id"], "--kind", "fill", "--prompt", "补充备注（可选）", "--optional", "--at", AT5, human=True)
    assert h.returncode == 0 and "complete=true" in h.stdout
    # corrupt box file is not silently skipped by list; show bad JSON -> 002
    badp = root / "clarification-boxes" / "clb_ffffffffffffffff.json"
    badp.write_bytes(b"{bad")
    ls2 = _ok(_cli(root, "list"))
    _validate("list", ls2)
    assert ls2["count"] == 3
    be = next(b for b in ls2["boxes"] if b["box_id"] == "clb_ffffffffffffffff")
    assert be["state"] == "invalid" and be["valid"] is False and be["error"]
    _err(_cli(root, "show", "clb_ffffffffffffffff"), "NF-CLB-002")
    # missing box / missing task -> 002
    _err(_cli(root, "show", "clb_0000000000000000"), "NF-CLB-002")
    _err(_cli(root, "verify", "clb_0000000000000000"), "NF-CLB-002")
    _err(_cli(root, "context", "ghosttask"), "NF-CLB-002")


# --------------------------------------------------------------------------- T14
def test_t14_performance_hygiene_regression_exactly_14(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    src = TEST_FILE.read_text(encoding="utf-8")
    assert len(re.findall(r"^def test_", src, flags=re.M)) == 14
    # LF hygiene on every new/modified text we own (no post-conversion)
    docs_and_code = [EX_PATH, MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, PLAN_DOC] + sorted(SCHEMA_ROOT.glob("*.json"))
    for p in docs_and_code:
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), p
        assert b"\r\n" not in raw, p
        raw.decode("utf-8")
    for p in sorted(FX.rglob("*")):
        if p.is_file():
            raw = p.read_bytes()
            assert not raw.startswith(b"\xef\xbb\xbf"), p
            assert b"\r\n" not in raw, p
    assert not (FX / "undefined").exists() and not (REPO / "undefined").exists()
    assert not (FX / "temp").exists()
    # performance: in-process CLI sequence on a real fixture copy well under 20s
    root = _copy(tmp_path, "perf")
    t0 = time.perf_counter()
    for i in range(3):
        r = _ok(_cli(root, "ask", "notes", "--kind", "choice", "--prompt", "性能题" + str(i), "--option", "甲", "--option", "乙", "--at", AT2))
        qid = r["question"]["id"]
        bid = r["box_id"]
        _ok(_cli(root, "answer", bid, qid, "--by", "perf", "--value", "甲", "--at", AT3))
        _ok(_cli(root, "close", bid, qid, "--by", "perf", "--reason", "性能", "--at", AT4))
        _ok(_cli(root, "context", "notes"))
        _ok(_cli(root, "verify", bid))
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_54_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # regression: V7-53 fixture board still valid; V7-17 candidate set still verified; V7-54 fixture verify valid
    assert atb.verify(ROOT_FX, EX["board_id"])["state"] == "valid"
    sd = loads_strict((ROOT_FX / "slot-candidate-sets" / "scs_f407dfbb7703fe74.json").read_bytes())
    assert sc._integrity_report(ROOT_FX, sd)["verified"] is True
    assert cb.verify(ROOT_FX, BID)["state"] == "valid" and cb.verify(ROOT_FX, BID)["issues"] == []
    # V7-53 error codes unchanged / still registered
    for i in range(1, 6):
        assert ("NF-ATB-%03d" % i) in CODES and ("NF-CLB-%03d" % i) in CODES
    assert len([c for c in CODES if c.startswith("NF-CLB-")]) == 5
    perf_gate.enforce(perf_results)
