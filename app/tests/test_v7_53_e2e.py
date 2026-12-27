"""V7-53 AI 任务计划板（nf-ai-task-board/1）e2e（14 道）。

S1 closed schema / plan / fixtures / 错误码 / help / docs §115 / plan §10 / 纯 Python；
S2 从真实 nf-production-order/1 输入槽位派生（att_/atb_ 确定性 id、slot{slot_id,path,pointer} 指回真实 input、
   plan 依赖/instruction/max_attempts、同 at 幂等、坏 order/缺槽/重名/未知/自依赖/环/越界 plan 拒绝零写）；
S3 blocked_by 精确列表 + summary.blocked 一眼看阻塞；依赖全 done 自动 ready；start 仅 ready；
S4 complete 需候选真实存在于 V7-17 slot-candidate-sets store 且 ai_task provenance + 槽位匹配（不自动 select）；
   fail 记录 reason；retry 仅 failed、attempt+1、max_attempts 上限拒绝、history 全保留；
S5 verify 检出 board/history/digest tamper、候选缺失/被改/槽位或 provenance 不符、order/slot stale；
   CLI human/JSON/exit 码、list、性能、LF hygiene、V7-17/V6-01 回归。不调用 AI，未接 MCP/Studio。
"""
from __future__ import annotations

import ast
import contextlib
import copy
import hashlib
import io
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import ai_task_board as atb  # noqa: E402
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import slot_candidates as sc  # noqa: E402
from nf_app.canonical import digest, sha256_hex  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "ai_task_board"
ROOT_FX = FX / "root"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "ai_task_board"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-53_AI_TASK_PLAN_BOARD_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "ai_task_board.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "ai_task_board_cmd.py"
TEST_FILE = Path(__file__).resolve()
AT = EX["at"]
AT2 = "2026-12-19T02:10:00Z"
AT3 = "2026-12-19T02:11:00Z"
AT4 = "2026-12-19T02:12:00Z"
AT5 = "2026-12-19T02:13:00Z"
AT6 = "2026-12-19T02:14:00Z"
AT7 = "2026-12-19T02:15:00Z"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
ATB_CODES = ["NF-ATB-%03d" % i for i in range(1, 6)]
FORBIDDEN = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib", "openai", "anthropic"}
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
    prefix = ["ai-task-board", "--root", str(root)] if human else ["--json", "ai-task-board", "--root", str(root)]
    argv = prefix + list(args)
    if root_last:
        argv = (prefix[:-2] if human else prefix[:-2]) + list(args) + ["--root", str(root)]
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


def _v(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        VALIDATORS[name] = Draft202012Validator(json.loads((SCHEMA_ROOT / atb.SCHEMA_FILES[name]).read_text(encoding="utf-8")))
    return VALIDATORS[name]


def _validate(name: str, obj) -> None:
    errs = list(_v(name).iter_errors(obj))
    assert not errs, (name, [(list(e.absolute_path), e.message[:200]) for e in errs][:5])


def _copy(tmp_path: Path, name: str = "root") -> Path:
    d = tmp_path / name
    shutil.copytree(ROOT_FX, d)
    return d


def _derive(root: Path, *, at: str = AT, plan: str | None = "plans/board-plan.json") -> dict:
    args = ["derive", "orders/po_ai-board-0001.json", "--at", at]
    if plan is not None:
        args += ["--plan", plan]
    return _ok(_cli(root, *args))


def _board(root: Path, bid: str) -> dict:
    return json.loads((root / "ai-task-boards" / (bid + ".json")).read_text(encoding="utf-8"))


def _write_board(root: Path, doc: dict) -> None:
    (root / "ai-task-boards" / (doc["id"] + ".json")).write_bytes(json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): sha256_hex(p.read_bytes()) for p in sorted(root.rglob("*")) if p.is_file()}


def _rewrite_set(root: Path, sid: str, fn) -> dict:
    p = root / "slot-candidate-sets" / (sid + ".json")
    doc = json.loads(p.read_text(encoding="utf-8"))
    fn(doc)
    doc["set_digest"] = digest({k: v for k, v in doc.items() if k != "set_digest"})
    p.write_bytes(json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return doc


def _resign_board(doc: dict) -> None:
    doc["board_digest"] = digest({k: v for k, v in doc.items() if k != "board_digest"})


def _set_id(card: str) -> str:
    return EX["candidate_sets"][card]["set_id"]


def _cand_id(card: str) -> str:
    return EX["candidate_sets"][card]["candidate_id"]


def _tid(slot: str) -> str:
    return EX["task_ids"][slot]


def _mk_set(root: Path, *, slot_id: str, slot_index: int, ref_board: str, ref_task: str, cid: str, at: str = "2026-12-19T03:00:00Z", text: str = "测试候选正文内容") -> dict:
    slot = {"slot_id": slot_id, "path": "orders/po_ai-board-0001.json", "object_ref": {"kind": "production-order-input", "id": "po_ai-board-0001#/inputs/" + str(slot_index), "digest": EX["order_digest"]}}
    cands = [
        {"id": cid, "label": "AI 候选", "source": {"kind": "ai_task", "ref": atb.provenance(ref_board, ref_task), "digest": sha256_hex(text.encode("utf-8"))}, "value": {"text": text}, "summary": "AI 候选摘要"},
        {"id": cid + "_m", "label": "人工候选", "source": {"kind": "manual", "ref": "human:bob"}, "value": {"text": "人工对照正文"}, "summary": "人工候选摘要"},
    ]
    return sc.create_set(root, {"slot": slot, "candidates": cands}, by="alice", at=at)


def _complete_brief(root: Path, bid: str) -> dict:
    """把 brief 走完 start→complete（真实 ai_task 候选）。"""
    _ok(_cli(root, "start", bid, "brief", "--at", AT2))
    return _ok(_cli(root, "complete", bid, "brief", "--set", _set_id("brief"), "--candidate", _cand_id("brief"), "--at", AT4))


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
    assert len(atb.SCHEMA_FILES) == 8
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(atb.SCHEMA_FILES.values())
    for name in atb.SCHEMA_FILES.values():
        schema = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
        _closed(schema)
    # fixtures：全部文本 UTF-8 无 BOM + LF；examples.files 摘要/bytes 按最终磁盘字节复算；集合与磁盘一致
    assert EX["schema"] == "nf-ai-task-board-examples/1" and EX["root"] == "root"
    actual = sorted(p.relative_to(ROOT_FX).as_posix() for p in ROOT_FX.rglob("*") if p.is_file())
    assert sorted(EX["files"]) == actual
    if actual:
        assert "slot-candidate-sets" in " ".join(actual)
    for rel, meta in EX["files"].items():
        raw = (ROOT_FX / rel).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), rel
        assert b"\r\n" not in raw, rel
        assert hashlib.sha256(raw).hexdigest() == meta["sha256"], rel
        assert len(raw) == meta["bytes"], rel
    assert sha256_hex((ROOT_FX / "orders" / "po_ai-board-0001.json").read_bytes()) == EX["order_digest"]
    assert sha256_hex((ROOT_FX / "plans" / "board-plan.json").read_bytes()) == EX["plan_digest"]
    for card, info in EX["candidate_sets"].items():
        sd = json.loads((ROOT_FX / info["candidate_path"]).read_text(encoding="utf-8"))
        srep = sc._integrity_report(ROOT_FX, sd)
        assert srep["verified"] is True, srep["issues"]
        assert sd["id"] == info["set_id"] and sd["set_digest"] == info["set_digest"]
        cand = next(c for c in sd["candidates"] if c["id"] == info["candidate_id"])
        assert digest(cand) == info["candidate_digest"]
        assert cand["source"]["kind"] == "ai_task" and cand["source"]["ref"] == atb.provenance(EX["board_id"], _tid(card))
        assert sd["current_selection"] is None and sd["history"] == [] and sd["selection_status"] == "unselected"
    # 错误码登记 + exit 码
    for i, code in enumerate(ATB_CODES):
        assert code in CODES, code
        assert CODES[code]["severity"] == "error"
        assert CODES[code]["exit"] == [1, 2, 3, 3, 1][i], code
        assert CODES[code]["message"] and CODES[code]["fix"]
    assert b"\r\n" not in (SCHEMA_DIR / "error_codes.json").read_bytes()
    # help：全部 9 个子命令
    subs = ["derive", "show", "list", "blockers", "start", "complete", "fail", "retry", "verify"]
    top = _run_argv(["ai-task-board", "--help"])
    assert top.returncode == 0 and "ai-task-board" in top.stdout
    for sub in subs:
        assert sub in top.stdout, sub
        h = _run_argv(["ai-task-board", sub, "--help"])
        assert h.returncode == 0, (sub, h.stderr[:300])
        assert "usage:" in h.stdout and sub in h.stdout, sub
    # docs §115 / plan §10
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    assert "## 115. `nf ai-task-board`" in cli_text
    for sub in subs:
        assert sub in cli_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "V7-53" in plan_text and "nf-ai-task-board/1" in plan_text
    # 纯 Python：模块/命令封装不引 subprocess/tempfile/shutil/网络/SDK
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
        for bad in ("subprocess.", "tempfile.", "shutil.", "urllib.", "requests."):
            assert bad not in src, (mod.name, bad)
    # 纯 Python 模块不调 LLM SDK/不 spawn
    assert "aisdk" not in MODULE.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- T02
def test_t02_derive_real_order_slots_and_idempotent(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    res = _derive(root)
    _validate("derive", res)
    _validate("board", res["board"])
    assert res["schema"] == "nf-ai-task-board-derive/1" and res["written"] is True and res["already"] is False
    assert res["board_id"] == EX["board_id"] and res["board_digest"] == EX["board_digest"]
    assert res["board_path"] == "ai-task-boards/" + EX["board_id"] + ".json"
    board = _board(root, EX["board_id"])
    assert board == res["board"]
    raw = (root / res["board_path"]).read_bytes()
    assert b"\r\n" not in raw and raw == json.dumps(board, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    # board_digest 复算
    assert board["board_digest"] == digest({k: v for k, v in board.items() if k != "board_digest"})
    assert board["order"] == {"id": EX["order_id"], "digest": EX["order_digest"], "path": "orders/po_ai-board-0001.json"}
    assert board["plan"] == {"path": "plans/board-plan.json", "digest": EX["plan_digest"]}
    # 每槽位一个 task：slot{slot_id,path,pointer} 指回真实 order.inputs[i]
    order = json.loads((root / "orders" / "po_ai-board-0001.json").read_text(encoding="utf-8"))
    assert [t["slot"]["slot_id"] for t in board["tasks"]] == [i["slot"] for i in order["inputs"]]
    for i, t in enumerate(board["tasks"]):
        assert t["id"] == _tid(t["slot"]["slot_id"]) and t["slot"]["path"] == "orders/po_ai-board-0001.json"
        assert t["slot"]["pointer"] == "/inputs/" + str(i)
        obj = atb._resolve_pointer(order, t["slot"]["pointer"])
        assert obj is order["inputs"][i] and obj["slot"] == t["slot"]["slot_id"]
    by = {t["slot"]["slot_id"]: t for t in board["tasks"]}
    assert by["brief"]["instruction"] == "提炼 3 条核心事实，产出 brief 槽位候选。"
    assert by["outline"]["depends_on"] == [_tid("brief"), _tid("notes")]
    assert by["draft"]["depends_on"] == [_tid("outline")]
    assert [by[k]["max_attempts"] for k in ("brief", "notes", "outline", "draft")] == [3, 3, 2, 1]
    assert by["brief"]["status"] == "ready" and by["notes"]["status"] == "ready"
    assert by["outline"]["status"] == "todo" and by["outline"]["blocked_by"] == [_tid("brief"), _tid("notes")]
    assert by["draft"]["status"] == "todo" and by["draft"]["blocked_by"] == [_tid("outline")]
    assert board["summary"] == EX["initial_summary"]
    assert [e["seq"] for e in board["history"]] == [1, 2, 3, 4]
    assert all(e["action"] == "derive" and e["from"] is None for e in board["history"])
    # 同输入同 at 幂等：零写
    snap = _tree(root)
    again = _derive(root)
    assert again["written"] is False and again["already"] is True and again["board"] == board
    assert _tree(root) == snap
    # 无 plan：全部 ready、默认 instruction / max_attempts=3
    root2 = _copy(tmp_path, "root2")
    r2 = _derive(root2, plan=None)
    _validate("board", r2["board"])
    assert r2["board_id"] != EX["board_id"]
    assert all(t["status"] == "ready" and t["depends_on"] == [] and t["blocked_by"] == [] and t["max_attempts"] == 3 for t in r2["board"]["tasks"])
    assert r2["board"]["plan"] is None and r2["board"]["summary"]["ready"] == 4 and r2["board"]["summary"]["blocked"] == 0
    # 同 at 不同 plan→不同 id；同 id 不同 at→冲突 005 零写
    conflict_root = _copy(tmp_path, "root3")
    _derive(conflict_root, at=AT)
    snap = _tree(conflict_root)
    _err(_cli(conflict_root, "derive", "orders/po_ai-board-0001.json", "--plan", "plans/board-plan.json", "--at", AT2), "NF-ATB-005")
    assert _tree(conflict_root) == snap


# --------------------------------------------------------------------------- T03
def test_t03_derive_rejects_bad_order_and_bad_plan_zero_write(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    order_path = root / "orders" / "po_ai-board-0001.json"
    good = json.loads(order_path.read_text(encoding="utf-8"))
    # 缺 order → 002
    _err(_cli(root, "derive", "orders/missing.json"), "NF-ATB-002")
    # 坏 JSON → 001
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"{not json")
    (root / "orders" / "bad.json").write_bytes(b"{not json")
    _err(_cli(root, "derive", "orders/bad.json"), "NF-ATB-001")
    # 非 production order / closed schema 不符 → 001
    (root / "orders" / "wrong.json").write_bytes(json.dumps({"schema": "nf-other/1"}).encode("utf-8"))
    _err(_cli(root, "derive", "orders/wrong.json"), "NF-ATB-001")
    # 空 inputs → 001
    empty = copy.deepcopy(good)
    empty["inputs"] = []
    (root / "orders" / "empty.json").write_bytes(json.dumps(empty, ensure_ascii=False).encode("utf-8"))
    _err(_cli(root, "derive", "orders/empty.json"), "NF-ATB-001")
    # 槽位重名 → 001
    dup = copy.deepcopy(good)
    dup["inputs"][1]["slot"] = "brief"
    (root / "orders" / "dup.json").write_bytes(json.dumps(dup, ensure_ascii=False).encode("utf-8"))
    _err(_cli(root, "derive", "orders/dup.json"), "NF-ATB-001")
    # 未知字段 order → 001 (closed schema)
    extra = copy.deepcopy(good)
    extra["unknown_field"] = 1
    (root / "orders" / "extra.json").write_bytes(json.dumps(extra, ensure_ascii=False).encode("utf-8"))
    _err(_cli(root, "derive", "orders/extra.json"), "NF-ATB-001")
    # order 在 root 外 → 001
    outside = tmp_path / "outside-order.json"
    outside.write_bytes(json.dumps(good, ensure_ascii=False).encode("utf-8"))
    _err(_cli(root, "derive", str(outside)), "NF-ATB-001")
    # plan 各种非法：未知槽位 key / 依赖未知 / 自依赖 / 重复 / 环 / instruction 未知 / max_attempts 越界 / 未知字段 / 缺 plan → 002
    plan0 = json.loads((root / "plans" / "board-plan.json").read_text(encoding="utf-8"))
    cases = {
        "unknown_key": lambda p: p["dependencies"].__setitem__("ghost", []),
        "unknown_dep": lambda p: p["dependencies"].__setitem__("brief", ["ghost"]),
        "self_dep": lambda p: p["dependencies"].__setitem__("brief", ["brief"]),
        "dup_dep": lambda p: p["dependencies"].__setitem__("draft", ["outline", "outline"]),
        "cycle": lambda p: (p["dependencies"].__setitem__("brief", ["draft"]), p["dependencies"].__setitem__("draft", ["brief"])),
        "bad_instr_key": lambda p: p["instructions"].__setitem__("ghost", "x"),
        "empty_instr": lambda p: p["instructions"].__setitem__("brief", ""),
        "max_zero": lambda p: p["max_attempts"].__setitem__("brief", 0),
        "max_eleven": lambda p: p["max_attempts"].__setitem__("brief", 11),
        "extra_field": lambda p: p.__setitem__("extra", 1),
        "bad_schema": lambda p: p.__setitem__("schema", "nf-ai-task-plan/2"),
    }
    snap = _tree(root)
    for name, mutate in cases.items():
        p = copy.deepcopy(plan0)
        mutate(p)
        pp = root / "plans" / (name + ".json")
        pp.write_bytes(json.dumps(p, ensure_ascii=False).encode("utf-8"))
        res = _cli(root, "derive", "orders/po_ai-board-0001.json", "--plan", "plans/" + name + ".json", "--at", AT)
        env = _err(res, "NF-ATB-001")
        assert not (root / "ai-task-boards").exists(), name
    _err(_cli(root, "derive", "orders/po_ai-board-0001.json", "--plan", "plans/missing.json", "--at", AT), "NF-ATB-002")
    assert _tree(root) == snap or not (root / "ai-task-boards").exists()
    assert not (root / "ai-task-boards").exists()
    # 坏 --at
    _err(_cli(root, "derive", "orders/po_ai-board-0001.json", "--plan", "plans/board-plan.json", "--at", "x" * 70), "NF-ATB-001")
    assert not (root / "ai-task-boards").exists()
    # 原样仍可派生 → valid
    res = _derive(root)
    assert res["board_id"] == EX["board_id"]


# --------------------------------------------------------------------------- T04
def test_t04_blockers_and_summary_at_a_glance(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    bid = _derive(root)["board_id"]
    bl = _ok(_cli(root, "blockers", bid))
    _validate("blockers", bl)
    assert bl["summary"] == {"todo": 2, "ready": 2, "running": 0, "done": 0, "failed": 0, "blocked": 2}
    assert bl["todo"] == [_tid("outline"), _tid("draft")]
    assert bl["ready"] == [_tid("brief"), _tid("notes")] and bl["running"] == [] and bl["done"] == [] and bl["failed"] == []
    assert [b["slot_id"] for b in bl["blocked"]] == ["outline", "draft"]
    outline = next(b for b in bl["blocked"] if b["slot_id"] == "outline")
    assert outline["task_id"] == _tid("outline")
    assert outline["blocked_by"] == [
        {"task_id": _tid("brief"), "slot_id": "brief", "status": "ready"},
        {"task_id": _tid("notes"), "slot_id": "notes", "status": "ready"},
    ]
    draft = next(b for b in bl["blocked"] if b["slot_id"] == "draft")
    assert draft["blocked_by"] == [{"task_id": _tid("outline"), "slot_id": "outline", "status": "todo"}]
    assert "blocked=2" in bl["human"] and "outline" in bl["human"] and "draft" in bl["human"]
    assert bl["human"].count(chr(10)) == 3
    assert bl["blockers_digest"] == digest({k: v for k, v in bl.items() if k != "blockers_digest"})
    # 只读零写
    snap = _tree(root)
    _ok(_cli(root, "blockers", bid))
    _ok(_cli(root, "show", bid))
    _ok(_cli(root, "verify", bid))
    _ok(_cli(root, "list"))
    assert _tree(root) == snap
    sh = _ok(_cli(root, "show", bid))
    _validate("show", sh)
    assert sh["state"] == "valid" and sh["valid"] is True and sh["stale"] is False
    assert sh["order"]["id"] == EX["order_id"] and sh["board_digest"] == EX["board_digest"]
    assert [t["id"] for t in sh["tasks"]] == [t["id"] for t in _board(root, bid)["tasks"]]
    assert "AI 任务计划板" in sh["human"] and "blocked=2" in sh["human"]
    assert "阻塞于 brief(ready), notes(ready)" in sh["human"] and "阻塞于 outline(todo)" in sh["human"]
    assert "todo=2 ready=2 running=0 done=0 failed=0 blocked=2" in sh["human"]
    assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    # human 模式可读
    h = _cli(root, "show", bid, human=True)
    assert h.returncode == 0 and "阻塞于 brief(ready), notes(ready)" in h.stdout and "汇总：" in h.stdout
    hb = _cli(root, "blockers", bid, human=True)
    assert hb.returncode == 0 and "outline" in hb.stdout and "←" in hb.stdout
    # verify 报告 schema + checks 全真
    v = _ok(_cli(root, "verify", bid))
    _validate("verify", v)
    assert v["state"] == "valid" and v["valid"] is True and v["stale"] is False and v["issues"] == []
    assert all(v["checks"].values()) and set(v["checks"]) == set(atb.CHECK_KEYS)
    assert v["counts"] == {"tasks": 4, "history": 4, "candidates_checked": 0}
    assert v["summary"] == bl["summary"]
    assert v["verify_digest"] == digest({k: v for k, v in v.items() if k != "verify_digest"})
    # 空 root list
    empty = tmp_path / "empty-root"
    empty.mkdir()
    le = _ok(_cli(empty, "list"))
    _validate("list", le)
    assert le["count"] == 0 and le["boards"] == [] and le["list_digest"] == digest({k: v for k, v in le.items() if k != "list_digest"})


# --------------------------------------------------------------------------- T05
def test_t05_start_only_ready_state_machine(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    bid = _derive(root)["board_id"]
    bpath = root / "ai-task-boards" / (bid + ".json")
    # todo（被阻塞）不能 start；零写 005
    snap = _tree(root)
    env = _err(_cli(root, "start", bid, "outline", "--at", AT2), "NF-ATB-005")
    assert _tid("brief") in env["error"]["message"] or "todo" in env["error"]["message"]
    _err(_cli(root, "start", bid, _tid("draft"), "--at", AT2), "NF-ATB-005")
    _err(_cli(root, "start", bid, _tid("outline"), "--at", AT2), "NF-ATB-005")
    assert _tree(root) == snap
    # ready → running：support att_ id 或 slot_id
    res = _ok(_cli(root, "start", bid, "brief", "--at", AT2))
    _validate("operation", res)
    assert res["action"] == "start" and res["written"] is True and res["task"]["status"] == "running"
    assert res["task"]["attempt"] == 0 and res["task"]["blocked_by"] == [] and res["task"]["result"] is None
    assert res["board"]["summary"]["running"] == 1 and res["board"]["summary"]["ready"] == 1
    board = _board(root, bid)
    assert board == res["board"] and board["history"][-1]["action"] == "start"
    assert board["history"][-1]["seq"] == len(board["history"]) and board["history"][-1]["from"] == "ready" and board["history"][-1]["to"] == "running"
    assert board["board_digest"] == res["board_digest"]
    _validate("verify", _ok(_cli(root, "verify", bid)))
    # 重复 start / 对 running 再 start / 未知任务 / 缺任务
    snap = _tree(root)
    _err(_cli(root, "start", bid, "brief", "--at", AT3), "NF-ATB-005")
    _err(_cli(root, "start", bid, _tid("brief"), "--at", AT3), "NF-ATB-005")
    _err(_cli(root, "start", bid, "ghost", "--at", AT3), "NF-ATB-002")
    _err(_cli(root, "start", bid, "ghost-task-id", "--at", AT3), "NF-ATB-002")
    assert _tree(root) == snap
    # notes 仍可 start（独立 ready）
    r2 = _ok(_cli(root, "start", bid, _tid("notes"), "--at", AT3))
    assert r2["task"]["status"] == "running" and _board(root, bid)["summary"]["running"] == 2
    # human 模式操作输出
    h = _cli(root, "start", bid, "outline", "--at", AT3, human=True)
    assert h.returncode != 0 and "NF-ATB-005" in h.stderr


# --------------------------------------------------------------------------- T06
def test_t06_complete_requires_real_candidate_area_and_slot_match(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    bid = _derive(root)["board_id"]
    # 未 running（ready）complete → 005 零写
    snap = _tree(root)
    _err(_cli(root, "complete", bid, "brief", "--set", _set_id("brief"), "--candidate", _cand_id("brief"), "--at", AT2), "NF-ATB-005")
    assert _tree(root) == snap
    # 未 start 的 todo 也拒绝
    _err(_cli(root, "complete", bid, "outline", "--set", _set_id("brief"), "--candidate", _cand_id("brief"), "--at", AT2), "NF-ATB-005")
    _ok(_cli(root, "start", bid, "brief", "--at", AT2))
    bpath = root / "ai-task-boards" / (bid + ".json")
    snap = _tree(root)
    # 不存在的 set id 格式 → 001；合法格式但不存在 → 003
    _err(_cli(root, "complete", bid, "brief", "--set", "scs_nothex", "--candidate", _cand_id("brief"), "--at", AT3), "NF-ATB-001")
    _err(_cli(root, "complete", bid, "brief", "--set", "scs_0000000000000000", "--candidate", _cand_id("brief"), "--at", AT3), "NF-ATB-003")
    # 候选不在 set → 003
    _err(_cli(root, "complete", bid, "brief", "--set", _set_id("brief"), "--candidate", "sc_nope", "--at", AT3), "NF-ATB-003")
    # 在候选区但候选来自另一槽位 set（notes set）→ 槽位不匹配 003
    _err(_cli(root, "complete", bid, "brief", "--set", _set_id("notes"), "--candidate", _cand_id("notes"), "--at", AT3), "NF-ATB-003")
    assert _tree(root) == snap
    # 新造 set：slot 错误（slot_id=notes 指 brief 的 provenance）→ 003 零写
    wrong_slot = _mk_set(root, slot_id="notes", slot_index=1, ref_board=bid, ref_task=_tid("brief"), cid="sc_ai_wrongslot")
    snap = _tree(root)
    env = _err(_cli(root, "complete", bid, "brief", "--set", wrong_slot["set_id"], "--candidate", "sc_ai_wrongslot", "--at", AT3), "NF-ATB-003")
    assert "槽位" in env["error"]["message"]
    assert _tree(root) == snap
    # 新造 set：slot 正确但 provenance 指向别的任务 → 003
    wrong_ref = _mk_set(root, slot_id="brief", slot_index=0, ref_board=bid, ref_task=_tid("notes"), cid="sc_ai_wrongref", at="2026-12-19T03:01:00Z")
    snap = _tree(root)
    env = _err(_cli(root, "complete", bid, "brief", "--set", wrong_ref["set_id"], "--candidate", "sc_ai_wrongref", "--at", AT3), "NF-ATB-003")
    assert "ai_task" in env["error"]["message"] or "来源" in env["error"]["message"]
    assert _tree(root) == snap
    # 新造 set：slot 正确/provenance 正确但 object_ref 指向错误 input → 003
    bad_obj = _mk_set(root, slot_id="brief", slot_index=1, ref_board=bid, ref_task=_tid("brief"), cid="sc_ai_badobj", at="2026-12-19T03:02:00Z")
    snap = _tree(root)
    _err(_cli(root, "complete", bid, "brief", "--set", bad_obj["set_id"], "--candidate", "sc_ai_badobj", "--at", AT3), "NF-ATB-003")
    assert _tree(root) == snap
    # 新造 set：把 ai_task 候选改成 manual 来源（set 仍完整）→ 003 source.kind 不符
    man = _mk_set(root, slot_id="brief", slot_index=0, ref_board=bid, ref_task=_tid("brief"), cid="sc_manual_like", at="2026-12-19T03:03:00Z")
    _rewrite_set(root, man["set_id"], lambda d: [c["source"].__setitem__("kind", "manual") for c in d["candidates"] if c["id"] == "sc_manual_like"])
    snap = _tree(root)
    _err(_cli(root, "complete", bid, "brief", "--set", man["set_id"], "--candidate", "sc_manual_like", "--at", AT3), "NF-ATB-003")
    assert _tree(root) == snap
    # 候选集合被篡改（set_digest 不符）→ 003
    raw_set = json.loads((root / "slot-candidate-sets" / (_set_id("brief") + ".json")).read_text(encoding="utf-8"))
    raw_set["candidates"][0]["label"] = "被改过的候选标签"
    (root / "slot-candidate-sets" / (_set_id("brief") + ".json")).write_bytes(json.dumps(raw_set, ensure_ascii=False).encode("utf-8"))
    snap = _tree(root)
    _err(_cli(root, "complete", bid, "brief", "--set", _set_id("brief"), "--candidate", _cand_id("brief"), "--at", AT3), "NF-ATB-003")
    assert _tree(root) == snap
    # 恢复 fixture 候选集合
    (root / "slot-candidate-sets" / (_set_id("brief") + ".json")).write_bytes((ROOT_FX / "slot-candidate-sets" / (_set_id("brief") + ".json")).read_bytes())
    set_before = (root / "slot-candidate-sets" / (_set_id("brief") + ".json")).read_bytes()
    # 真实候选 → complete 成功：done + result + 候选区不被改写/不自动 select
    res = _ok(_cli(root, "complete", bid, "brief", "--set", _set_id("brief"), "--candidate", _cand_id("brief"), "--at", AT4))
    _validate("operation", res)
    assert res["action"] == "complete" and res["task"]["status"] == "done"
    assert res["task"]["result"] == {
        "candidate_id": _cand_id("brief"),
        "candidate_set_id": _set_id("brief"),
        "candidate_path": "slot-candidate-sets/" + _set_id("brief") + ".json",
        "digest": EX["candidate_sets"]["brief"]["candidate_digest"],
    }
    assert res["task"]["error"] is None
    assert res["board"]["summary"] == {"todo": 2, "ready": 1, "running": 0, "done": 1, "failed": 0, "blocked": 2}
    assert (root / "slot-candidate-sets" / (_set_id("brief") + ".json")).read_bytes() == set_before
    assert res["board"]["history"][-1]["action"] == "complete" and res["board"]["history"][-1]["to"] == "done"
    v = _ok(_cli(root, "verify", bid))
    _validate("verify", v)
    assert v["state"] == "valid" and v["counts"]["candidates_checked"] == 1
    # done 的 brief 不能再次 start/complete/fail
    snap = _tree(root)
    _err(_cli(root, "start", bid, "brief", "--at", AT5), "NF-ATB-005")
    _err(_cli(root, "complete", bid, "brief", "--set", _set_id("brief"), "--candidate", _cand_id("brief"), "--at", AT5), "NF-ATB-005")
    _err(_cli(root, "fail", bid, "brief", "--reason", "x", "--at", AT5), "NF-ATB-005")
    assert _tree(root) == snap
    # human complete 输出
    _ok(_cli(root, "start", bid, "notes", "--at", AT5))
    h = _cli(root, "complete", bid, "notes", "--set", _set_id("notes"), "--candidate", _cand_id("notes"), "--at", AT6, human=True)
    assert h.returncode == 0 and "done" in h.stdout and "sc_ai_notes" in h.stdout


# --------------------------------------------------------------------------- T07
def test_t07_dependency_advance_blocked_to_ready(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    bid = _derive(root)["board_id"]
    # 依赖未全 done：outline 仍 todo 且 blocked_by 精确为未完成者
    _complete_brief(root, bid)
    board = _board(root, bid)
    by = {t["slot"]["slot_id"]: t for t in board["tasks"]}
    assert by["outline"]["status"] == "todo" and by["outline"]["blocked_by"] == [_tid("notes")]
    assert board["summary"] == {"todo": 2, "ready": 1, "running": 0, "done": 1, "failed": 0, "blocked": 2}
    bl = _ok(_cli(root, "blockers", bid))
    outline = next(b for b in bl["blocked"] if b["slot_id"] == "outline")
    assert outline["blocked_by"] == [{"task_id": _tid("notes"), "slot_id": "notes", "status": "ready"}]
    _err(_cli(root, "start", bid, "outline", "--at", AT5), "NF-ATB-005")
    # notes 完成 → outline 自动 todo→ready（blocked_by 清空，history 追加 refresh）
    _ok(_cli(root, "start", bid, "notes", "--at", AT5))
    res = _ok(_cli(root, "complete", bid, "notes", "--set", _set_id("notes"), "--candidate", _cand_id("notes"), "--at", AT6))
    board = _board(root, bid)
    by = {t["slot"]["slot_id"]: t for t in board["tasks"]}
    assert by["outline"]["status"] == "ready" and by["outline"]["blocked_by"] == []
    assert by["draft"]["status"] == "todo" and by["draft"]["blocked_by"] == [_tid("outline")]
    assert board["summary"] == {"todo": 1, "ready": 1, "running": 0, "done": 2, "failed": 0, "blocked": 1}
    assert res["board"]["history"][-1]["action"] == "refresh" and res["board"]["history"][-1]["task_id"] == _tid("outline")
    assert res["board"]["history"][-1]["from"] == "todo" and res["board"]["history"][-1]["to"] == "ready"
    bl = _ok(_cli(root, "blockers", bid))
    assert bl["summary"]["blocked"] == 1 and bl["ready"] == [_tid("outline")] and bl["todo"] == [_tid("draft")]
    assert [b["slot_id"] for b in bl["blocked"]] == ["draft"] and bl["blocked"][0]["blocked_by"][0]["status"] == "ready"
    show = _ok(_cli(root, "show", bid))
    assert "draft (" + _tid("draft") + ") attempt 0/1 阻塞于 outline(ready)" in show["human"]
    v = _ok(_cli(root, "verify", bid))
    assert v["state"] == "valid", v["issues"]
    # outline 现在可 start（ready）
    r = _ok(_cli(root, "start", bid, "outline", "--at", AT7))
    assert r["task"]["status"] == "running"
    # draft 仍被 outline 未完成阻塞
    _err(_cli(root, "start", bid, "draft", "--at", AT7), "NF-ATB-005")
    # outline complete（fixture 未预置 outline set → 用 mismatch fixture notes set 不可用；仅验证状态）
    assert _ok(_cli(root, "verify", bid))["state"] == "valid"


# --------------------------------------------------------------------------- T08
def test_t08_fail_records_reason_and_requires_running(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    bid = _derive(root)["board_id"]
    # ready 不能 fail（仅 running）→ 005 零写
    snap = _tree(root)
    _err(_cli(root, "fail", bid, "brief", "--reason", "oops", "--at", AT2), "NF-ATB-005")
    _err(_cli(root, "fail", bid, "outline", "--reason", "oops", "--at", AT2), "NF-ATB-005")
    assert _tree(root) == snap
    _ok(_cli(root, "start", bid, "brief", "--at", AT2))
    snap = _tree(root)
    # reason 缺失/空白/过长 → 001 零写
    _err(_cli(root, "fail", bid, "brief", "--reason", "   ", "--at", AT3), "NF-ATB-001")
    _err(_cli(root, "fail", bid, "brief", "--reason", "x" * 1001, "--at", AT3), "NF-ATB-001")
    assert _tree(root) == snap
    res = _ok(_cli(root, "fail", bid, "brief", "--reason", "生成内容不足，需补充事实", "--at", AT3))
    _validate("operation", res)
    assert res["action"] == "fail" and res["task"]["status"] == "failed"
    assert res["task"]["error"] == {"reason": "生成内容不足，需补充事实", "at": AT3}
    assert res["task"]["result"] is None and res["task"]["blocked_by"] == []
    board = _board(root, bid)
    assert board["summary"] == {"todo": 2, "ready": 1, "running": 0, "done": 0, "failed": 1, "blocked": 2}
    last = board["history"][-1]
    assert last["action"] == "fail" and last["from"] == "running" and last["to"] == "failed" and last["detail"] == "生成内容不足，需补充事实"
    assert last["seq"] == len(board["history"]) and board["history"][-2]["action"] == "start"
    # 失败任务不能被 start/complete（仅 retry）
    snap = _tree(root)
    _err(_cli(root, "start", bid, "brief", "--at", AT4), "NF-ATB-005")
    _err(_cli(root, "complete", bid, "brief", "--set", _set_id("brief"), "--candidate", _cand_id("brief"), "--at", AT4), "NF-ATB-005")
    _err(_cli(root, "fail", bid, "brief", "--reason", "again", "--at", AT4), "NF-ATB-005")
    assert _tree(root) == snap
    # 失败不影响依赖语义：outline 仍被 brief(failed) 阻塞
    bl = _ok(_cli(root, "blockers", bid))
    assert bl["summary"]["blocked"] == 2 and bl["failed"] == [_tid("brief")]
    outline = next(b for b in bl["blocked"] if b["slot_id"] == "outline")
    assert outline["blocked_by"][0] == {"task_id": _tid("brief"), "slot_id": "brief", "status": "failed"}
    show = _ok(_cli(root, "show", bid))
    assert "错误=生成内容不足，需补充事实" in show["human"]
    v = _ok(_cli(root, "verify", bid))
    _validate("verify", v)
    assert v["state"] == "valid" and v["summary"]["failed"] == 1


# --------------------------------------------------------------------------- T09
def test_t09_retry_failed_attempt_and_history(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    bid = _derive(root)["board_id"]
    _ok(_cli(root, "start", bid, "brief", "--at", AT2))
    _ok(_cli(root, "fail", bid, "brief", "--reason", "第一次失败", "--at", AT3))
    before = _board(root, bid)
    # 非 failed 不能 retry（ready notes / todo outline）
    snap = _tree(root)
    _err(_cli(root, "retry", bid, "notes", "--at", AT4), "NF-ATB-005")
    _err(_cli(root, "retry", bid, "outline", "--at", AT4), "NF-ATB-005")
    assert _tree(root) == snap
    # failed → retry：attempt+1、回 ready、清 error/result、history 保留旧条 + 追加 retry
    res = _ok(_cli(root, "retry", bid, "brief", "--at", AT4, "--reason", "补充事实后重试"))
    _validate("operation", res)
    assert res["action"] == "retry" and res["task"]["status"] == "ready"
    assert res["task"]["attempt"] == 1 and res["task"]["max_attempts"] == 3
    assert res["task"]["error"] is None and res["task"]["result"] is None and res["task"]["blocked_by"] == []
    board = _board(root, bid)
    assert board["history"][:len(before["history"])] == before["history"], "旧 history 必须逐字节保留"
    assert len(board["history"]) == len(before["history"]) + 1
    last = board["history"][-1]
    assert last["action"] == "retry" and last["from"] == "failed" and last["to"] == "ready" and last["attempt"] == 1
    assert last["detail"] == "补充事实后重试" and last["seq"] == len(board["history"])
    assert board["summary"] == {"todo": 2, "ready": 2, "running": 0, "done": 0, "failed": 0, "blocked": 2}
    v = _ok(_cli(root, "verify", bid))
    assert v["state"] == "valid", v["issues"]
    # retry 后不自动 start：状态 ready；需显式 start
    _ok(_cli(root, "start", bid, "brief", "--at", AT5))
    assert _board(root, bid)["tasks"][0]["status"] == "running"
    _ok(_cli(root, "fail", bid, "brief", "--reason", "第二次失败", "--at", AT6))
    r2 = _ok(_cli(root, "retry", bid, "brief", "--at", AT7))
    assert r2["task"]["status"] == "ready" and r2["task"]["attempt"] == 2
    assert r2["board"]["history"][-1]["detail"] is None
    # 再次 start→fail→retry：attempt 3 达到 max_attempts → 005 零写（max_attempts 为总允许运行数）
    _ok(_cli(root, "start", bid, "brief", "--at", AT7))
    _ok(_cli(root, "fail", bid, "brief", "--reason", "第三次失败", "--at", AT7))
    snap = _tree(root)
    env = _err(_cli(root, "retry", bid, "brief", "--at", AT7), "NF-ATB-005")
    assert "max_attempts" in env["error"]["message"] or "用尽" in env["error"]["message"]
    assert _tree(root) == snap
    assert _board(root, bid)["tasks"][0]["attempt"] == 2
    # 完成一次后 done 不可 retry；history 中 3 次 fail 全在
    assert [e["action"] for e in _board(root, bid)["history"]].count("fail") == 3
    assert [e["action"] for e in _board(root, bid)["history"]].count("retry") == 2
    assert _ok(_cli(root, "verify", bid))["state"] == "valid"
    # failed 且有未完成依赖的情形：直接构造 draft(max1) 不行；用 plan 建 max_attempts=2 的 draft? 这里验证 retry 仅 failed 已够；
    # 另用 root2：plan 把 notes 依赖设为 outline 不可达会阻塞；改 plan：brief 依赖 notes、notes 无依赖，则 brief failed 时依赖未完成
    root2 = _copy(tmp_path, "root2")
    p = json.loads((root2 / "plans" / "board-plan.json").read_text(encoding="utf-8"))
    p["dependencies"] = {"brief": ["notes"], "notes": [], "outline": ["brief", "notes"], "draft": ["outline"]}
    (root2 / "plans" / "dep-brief.json").write_bytes(json.dumps(p, ensure_ascii=False).encode("utf-8"))
    bid2 = _derive(root2, plan="plans/dep-brief.json", at="2026-12-19T04:00:00Z")["board_id"]
    _ok(_cli(root2, "start", bid2, "notes", "--at", AT2))
    _ok(_cli(root2, "fail", bid2, "notes", "--reason", "依赖失败", "--at", AT3))
    r = _ok(_cli(root2, "retry", bid2, "notes", "--at", AT4))
    # notes 自身无依赖 → ready；brief 仍 todo blocked_by notes(ready)
    assert r["task"]["status"] == "ready" and r["board"]["summary"]["blocked"] == 3
    assert _ok(_cli(root2, "verify", bid2))["state"] == "valid"


# --------------------------------------------------------------------------- T10
def test_t10_retry_cap_rejects_over_max_and_no_auto_retry(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    bid = _derive(root)["board_id"]
    # notes max_attempts=3：attempt 0,1,2 三次运行，之后 retry 拒绝
    for i in range(3):
        _ok(_cli(root, "start", bid, "notes", "--at", "2026-12-19T05:0%d:00Z" % i))
        _ok(_cli(root, "fail", bid, "notes", "--reason", "失败 %d" % i, "--at", "2026-12-19T05:0%d:10Z" % i))
        if i < 2:
            r = _ok(_cli(root, "retry", bid, "notes", "--at", "2026-12-19T05:0%d:20Z" % i))
            assert r["task"]["attempt"] == i + 1 and r["task"]["status"] == "ready"
            assert r["board"]["history"][-1]["action"] == "retry"
    board = _board(root, bid)
    t = next(x for x in board["tasks"] if x["slot"]["slot_id"] == "notes")
    assert t["status"] == "failed" and t["attempt"] == 2 and t["max_attempts"] == 3
    snap = _tree(root)
    env = _err(_cli(root, "retry", bid, "notes", "--at", "2026-12-19T05:09:00Z"), "NF-ATB-005")
    assert "max_attempts" in env["error"]["message"]
    assert _tree(root) == snap, "超上限 retry 必须零写（不增 attempt、不写 history）"
    board2 = _board(root, bid)
    assert board2["board_digest"] == board["board_digest"] and board2["history"] == board["history"]
    assert next(x for x in board2["tasks"] if x["slot"]["slot_id"] == "notes")["status"] == "failed"
    # 不自动重试：经过多次 verify/show/blockers 后仍 failed/attempt=2/history 不变
    for _ in range(3):
        _ok(_cli(root, "verify", bid))
        _ok(_cli(root, "show", bid))
        _ok(_cli(root, "blockers", bid))
    assert _board(root, bid) == board2
    # 依赖 notes 的 outline 仍被阻塞（且 blocked_by 列出 failed 的 notes）
    bl = _ok(_cli(root, "blockers", bid))
    outline = next(b for b in bl["blocked"] if b["slot_id"] == "outline")
    assert outline["blocked_by"] == [
        {"task_id": _tid("brief"), "slot_id": "brief", "status": "ready"},
        {"task_id": _tid("notes"), "slot_id": "notes", "status": "failed"},
    ]
    assert bl["summary"]["failed"] == 1 and bl["summary"]["blocked"] == 2
    # max_attempts=1 的任务（draft）一旦 failed 就不能 retry：用 notes? draft 有依赖暂不可 start；改 plan 派生 root2 让 draft 无依赖 max_attempts=1
    root2 = _copy(tmp_path, "root2")
    p = json.loads((root2 / "plans" / "board-plan.json").read_text(encoding="utf-8"))
    p["dependencies"] = {"brief": [], "notes": [], "outline": [], "draft": []}
    (root2 / "plans" / "flat.json").write_bytes(json.dumps(p, ensure_ascii=False).encode("utf-8"))
    bid2 = _derive(root2, plan="plans/flat.json", at="2026-12-19T06:00:00Z")["board_id"]
    _ok(_cli(root2, "start", bid2, "draft", "--at", AT2))
    _ok(_cli(root2, "fail", bid2, "draft", "--reason", "只有一次机会", "--at", AT3))
    snap2 = _tree(root2)
    _err(_cli(root2, "retry", bid2, "draft", "--at", AT4), "NF-ATB-005")
    assert _tree(root2) == snap2
    d = next(x for x in _board(root2, bid2)["tasks"] if x["slot"]["slot_id"] == "draft")
    assert d["attempt"] == 0 and d["max_attempts"] == 1 and d["status"] == "failed"


# --------------------------------------------------------------------------- T11
def test_t11_tamper_board_history_digest_detected(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    bid = _derive(root)["board_id"]
    bpath = root / "ai-task-boards" / (bid + ".json")
    original = bpath.read_bytes()
    # 1) 改 board_digest 一字符 → invalid board_digest_mismatch；verify exit3；show invalid 003；写操作拒绝零写
    doc = json.loads(original)
    doc["board_digest"] = ("0" if doc["board_digest"][0] != "0" else "1") + doc["board_digest"][1:]
    _write_board(root, doc)
    env = _err(_cli(root, "verify", bid), "NF-ATB-003")
    rep = env["result"]
    _validate("verify", rep)
    assert rep["state"] == "invalid" and rep["valid"] is False and rep["stale"] is False
    assert "board_digest_mismatch" in [i["code"] for i in rep["issues"]] and rep["checks"]["board_digest"] is False
    snap = _tree(root)
    _err(_cli(root, "start", bid, "brief", "--at", AT2), "NF-ATB-003")
    _err(_cli(root, "show", bid), "NF-ATB-003")
    _err(_cli(root, "blockers", bid), "NF-ATB-003")
    assert _tree(root) == snap
    bpath.write_bytes(original)
    assert _ok(_cli(root, "verify", bid))["state"] == "valid"
    # 2) 改任务字段（instruction）不重算 digest → board_digest_mismatch
    doc = json.loads(original)
    doc["tasks"][0]["instruction"] = "被篡改的指令"
    _write_board(root, doc)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    assert "board_digest_mismatch" in [i["code"] for i in rep["issues"]]
    bpath.write_bytes(original)
    # 3) 改 history 字段不重算 digest → board_digest_mismatch
    doc = json.loads(original)
    doc["history"][1]["detail"] = "tampered history detail"
    _write_board(root, doc)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    codes = [i["code"] for i in rep["issues"]]
    assert "board_digest_mismatch" in codes
    bpath.write_bytes(original)
    # 4) 改 history.seq 并重算 board_digest → history_seq_mismatch（history 自身结构可验）
    doc = json.loads(original)
    doc["history"][1]["seq"] = 99
    _resign_board(doc)
    _write_board(root, doc)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    codes = [i["code"] for i in rep["issues"]]
    assert "history_seq_mismatch" in codes and rep["checks"]["history"] is False
    bpath.write_bytes(original)
    # 5) 改 history 末条 to 并重算 digest → history_state_mismatch
    doc = json.loads(original)
    doc["history"][-1]["to"] = "done"
    _resign_board(doc)
    _write_board(root, doc)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    assert "history_state_mismatch" in [i["code"] for i in rep["issues"]]
    bpath.write_bytes(original)
    # 6) 改任务 status→done 并重算 digest（无 result、summary 不符、history 不符）→ invalid 多 issue
    doc = json.loads(original)
    doc["tasks"][0]["status"] = "done"
    doc["tasks"][0]["blocked_by"] = []
    _resign_board(doc)
    _write_board(root, doc)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    codes = [i["code"] for i in rep["issues"]]
    assert "task_result_missing" in codes and "summary_mismatch" in codes and "history_state_mismatch" in codes
    bpath.write_bytes(original)
    # 7) 改 board.summary 并重算 digest → summary_mismatch
    doc = json.loads(original)
    doc["summary"]["blocked"] = 0
    _resign_board(doc)
    _write_board(root, doc)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    assert "summary_mismatch" in [i["code"] for i in rep["issues"]]
    bpath.write_bytes(original)
    # 8) 改 task.id 并重算 digest → task_id_mismatch/board_id_mismatch
    doc = json.loads(original)
    old = doc["tasks"][0]["id"]
    doc["tasks"][0]["id"] = "att_" + ("0" if old[4] != "0" else "1") * 16
    _resign_board(doc)
    _write_board(root, doc)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    codes = [i["code"] for i in rep["issues"]]
    assert "task_id_mismatch" in codes and "board_id_mismatch" in codes
    bpath.write_bytes(original)
    # 9) 坏 JSON → 003；缺 board → 002
    bpath.write_bytes(b"{broken")
    _err(_cli(root, "verify", bid), "NF-ATB-003")
    _err(_cli(root, "show", bid), "NF-ATB-003")
    bpath.unlink()
    _err(_cli(root, "verify", bid), "NF-ATB-002")
    _err(_cli(root, "show", bid), "NF-ATB-002")
    _err(_cli(root, "start", bid, "brief", "--at", AT2), "NF-ATB-002")
    # 10) 恢复后仍 valid；list 扫到被改文件时标 invalid 不静默跳过
    bpath.write_bytes(original)
    assert _ok(_cli(root, "verify", bid))["state"] == "valid"
    (root / "ai-task-boards" / "broken.json").write_bytes(b"{bad json")
    le = _ok(_cli(root, "list"))
    _validate("list", le)
    assert le["count"] == 2
    states = {b["board_path"]: b for b in le["boards"]}
    assert states["ai-task-boards/broken.json"]["state"] == "invalid" and states["ai-task-boards/broken.json"]["valid"] is False
    assert states["ai-task-boards/" + bid + ".json"]["state"] == "valid"
    (root / "ai-task-boards" / "broken.json").unlink()
    # 11) 非 canonical 但 digest 可复算的 board（不要求字节 canonical；按 canonical 语义校验）→ 仍 valid
    doc = json.loads(original)
    bpath.write_bytes((json.dumps(doc, ensure_ascii=False, indent=2) + chr(10)).encode("utf-8"))
    assert _ok(_cli(root, "verify", bid))["state"] == "valid"
    bpath.write_bytes(original)


# --------------------------------------------------------------------------- T12
def test_t12_stale_when_order_or_slot_changes(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    bid = _derive(root)["board_id"]
    bpath = root / "ai-task-boards" / (bid + ".json")
    opath = root / "orders" / "po_ai-board-0001.json"
    original_board = bpath.read_bytes()
    original_order = opath.read_bytes()
    # 1) order 文件追加一个换行（字节变，db 逻辑内容仍合法）→ stale order_changed exit3(004)
    opath.write_bytes(original_order + chr(10).encode("utf-8"))
    env = _err(_cli(root, "verify", bid), "NF-ATB-004")
    rep = env["result"]
    _validate("verify", rep)
    assert rep["state"] == "stale" and rep["valid"] is False and rep["stale"] is True
    assert "order_changed" in [i["code"] for i in rep["issues"]] and rep["checks"]["order"] is False
    snap = _tree(root)
    for args in (("start", bid, "brief", "--at", AT2), ("fail", bid, "brief", "--reason", "x", "--at", AT2), ("retry", bid, "brief", "--at", AT2), ("complete", bid, "brief", "--set", _set_id("brief"), "--candidate", _cand_id("brief"), "--at", AT2)):
        _err(_cli(root, *args), "NF-ATB-004")
    assert _tree(root) == snap, "stale board 写操作必须零写"
    # show/blockers 只读仍返回 state=stale exit0 并明示
    sh = _ok(_cli(root, "show", bid))
    _validate("show", sh)
    assert sh["state"] == "stale" and sh["stale"] is True and sh["valid"] is False
    assert "order_changed" in [i["code"] for i in sh["issues"]]
    bl = _ok(_cli(root, "blockers", bid))
    _validate("blockers", bl)
    assert bl["state"] == "stale" and bl["summary"]["blocked"] == 2
    h = _cli(root, "verify", bid, human=True)
    assert h.returncode == 3 and "NF-ATB-004" in h.stderr
    # list 标 stale
    le = _ok(_cli(root, "list"))
    assert le["boards"][0]["state"] == "stale" and le["boards"][0]["stale"] is True
    # 恢复 order 原字节 → 重新 valid
    opath.write_bytes(original_order)
    assert _ok(_cli(root, "verify", bid))["state"] == "valid"
    # 2) 改真实槽位定义：把 /inputs/0 的 slot 名改名（order 字节也变）→ order_changed + slot_mismatch
    od = json.loads(original_order.decode("utf-8"))
    od["inputs"][0]["slot"] = "brief-v2"
    opath.write_bytes((json.dumps(od, ensure_ascii=False, indent=2) + chr(10)).encode("utf-8"))
    rep = _err(_cli(root, "verify", bid), "NF-ATB-004")["result"]
    codes = [i["code"] for i in rep["issues"]]
    assert "order_changed" in codes and "slot_mismatch" in codes
    opath.write_bytes(original_order)
    assert _ok(_cli(root, "verify", bid))["state"] == "valid"
    # 3) order 文件缺失 → stale order_missing（不是 invalid/崩溃）
    opath.unlink()
    rep = _err(_cli(root, "verify", bid), "NF-ATB-004")["result"]
    assert rep["state"] == "stale" and "order_missing" in [i["code"] for i in rep["issues"]]
    _err(_cli(root, "start", bid, "brief", "--at", AT2), "NF-ATB-004")
    # 4) order 文件变成坏 JSON → stale order_invalid
    opath.write_bytes(b"{bad order")
    rep = _err(_cli(root, "verify", bid), "NF-ATB-004")["result"]
    assert rep["state"] == "stale" and "order_invalid" in [i["code"] for i in rep["issues"]]
    opath.write_bytes(original_order)
    assert bpath.read_bytes() == original_board
    assert _ok(_cli(root, "verify", bid))["state"] == "valid"
    # 5) 重建新 board：重新 derive 同一 order/plan/at 幂等；换 at 冲突；换 order digest 得到新 id（新 board 不复用旧 id）
    od = json.loads(original_order.decode("utf-8"))
    od["revision"] = 2
    od["history"].append({"at": "2026-12-19T02:30:00Z", "actor": "user", "action": "revised", "detail": "revision 1 → 2", "revision": 2})
    opath.write_bytes((json.dumps(od, ensure_ascii=False, indent=2) + chr(10)).encode("utf-8"))
    new = _derive(root, at="2026-12-19T07:00:00Z")
    _validate("derive", new)
    assert new["board_id"] != bid and new["board"]["order"]["digest"] == sha256_hex(opath.read_bytes())
    assert _ok(_cli(root, "verify", new["board_id"]))["state"] == "valid"
    assert _err(_cli(root, "verify", bid), "NF-ATB-004")["result"]["state"] == "stale"
    le = _ok(_cli(root, "list"))
    assert {b["board_id"]: b["state"] for b in le["boards"]} == {bid: "stale", new["board_id"]: "valid"}


# --------------------------------------------------------------------------- T13
def test_t13_candidate_missing_tampered_and_slot_mismatch_in_verify(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    bid = _derive(root)["board_id"]
    set_path = root / "slot-candidate-sets" / (_set_id("brief") + ".json")
    _complete_brief(root, bid)
    v = _ok(_cli(root, "verify", bid))
    assert v["state"] == "valid" and v["counts"]["candidates_checked"] == 1
    original_set = set_path.read_bytes()
    # 1) 候选集合文件删除 → candidate_set_missing invalid 003
    set_path.unlink()
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    _validate("verify", rep)
    assert "candidate_set_missing" in [i["code"] for i in rep["issues"]] and rep["checks"]["candidates"] is False
    assert rep["state"] == "invalid"
    set_path.write_bytes(original_set)
    assert _ok(_cli(root, "verify", bid))["state"] == "valid"
    # 2) 候选不存在：从集合中删掉该候选并重算 set_digest（set 自身完整性仍可能通过；candidate_missing/集合校验失败都要出现）
    def drop_candidate(doc):
        doc["candidates"] = [c for c in doc["candidates"] if c["id"] != _cand_id("brief")]
        doc["current_selection"] = None
        doc["history"] = []
        doc["selection_status"] = "unselected"
    _rewrite_set(root, _set_id("brief"), drop_candidate)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    codes = [i["code"] for i in rep["issues"]]
    assert "candidate_missing" in codes
    set_path.write_bytes(original_set)
    assert _ok(_cli(root, "verify", bid))["state"] == "valid"
    # 3) 候选内容被改并重算 set_digest（集合自洽但 result.digest 不符）→ candidate_changed
    def change_candidate(doc):
        for c in doc["candidates"]:
            if c["id"] == _cand_id("brief"):
                c["value"]["text"] = "被篡改后的候选正文"
    _rewrite_set(root, _set_id("brief"), change_candidate)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    codes = [i["code"] for i in rep["issues"]]
    assert "candidate_changed" in codes and "candidate_set_invalid" not in codes
    set_path.write_bytes(original_set)
    assert _ok(_cli(root, "verify", bid))["state"] == "valid"
    # 4) 候选 source.ref 改为别的 provenance 并重算 set_digest → candidate_source_invalid
    def change_source(doc):
        for c in doc["candidates"]:
            if c["id"] == _cand_id("brief"):
                c["source"]["ref"] = atb.provenance(bid, _tid("notes"))
    _rewrite_set(root, _set_id("brief"), change_source)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    assert "candidate_source_invalid" in [i["code"] for i in rep["issues"]]
    set_path.write_bytes(original_set)
    # 5) 候选集合 slot.slot_id 改成别的槽位并重算 set_digest → candidate_slot_mismatch
    def change_slot(doc):
        doc["slot"]["slot_id"] = "notes"
    _rewrite_set(root, _set_id("brief"), change_slot)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    assert "candidate_slot_mismatch" in [i["code"] for i in rep["issues"]]
    set_path.write_bytes(original_set)
    # 6) 候选集合 slot.object_ref 改错并重算 set_digest → candidate_slot_mismatch
    def change_obj(doc):
        doc["slot"]["object_ref"]["id"] = "po_ai-board-0001#/inputs/1"
    _rewrite_set(root, _set_id("brief"), change_obj)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    assert "candidate_slot_mismatch" in [i["code"] for i in rep["issues"]]
    set_path.write_bytes(original_set)
    # 7) 候选集合直接改标签不重算 set_digest → candidate_set_invalid
    d = json.loads(original_set)
    d["candidates"][0]["label"] = "tamper"
    set_path.write_bytes(json.dumps(d, ensure_ascii=False).encode("utf-8"))
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    codes = [i["code"] for i in rep["issues"]]
    assert "candidate_set_invalid" in codes and "candidate_changed" in codes
    set_path.write_bytes(original_set)
    # 8) 改 board result.digest 并重算 board_digest → candidate_changed
    doc = _board(root, bid)
    t = next(x for x in doc["tasks"] if x["slot"]["slot_id"] == "brief")
    t["result"]["digest"] = ("0" if t["result"]["digest"][0] != "0" else "1") + t["result"]["digest"][1:]
    _resign_board(doc)
    _write_board(root, doc)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    codes = [i["code"] for i in rep["issues"]]
    assert "candidate_changed" in codes and "board_digest_mismatch" not in codes
    # 9) 改 result.candidate_set_id 指向 notes set（并同步 path，重算 board_digest）→ source/slot/digest 均不符 → 多个 issue
    doc2 = _board(root, bid)
    t2 = next(x for x in doc2["tasks"] if x["slot"]["slot_id"] == "brief")
    t2["result"]["candidate_set_id"] = _set_id("notes")
    t2["result"]["candidate_id"] = _cand_id("notes")
    t2["result"]["candidate_path"] = "slot-candidate-sets/" + _set_id("notes") + ".json"
    _resign_board(doc2)
    _write_board(root, doc2)
    rep = _err(_cli(root, "verify", bid), "NF-ATB-003")["result"]
    codes = [i["code"] for i in rep["issues"]]
    assert "candidate_source_invalid" in codes and "candidate_slot_mismatch" in codes
    # 全新 root 再走一遍完整流程验证恢复能力（本 root 的 board 已被人为改过）
    root2 = _copy(tmp_path, "root2")
    bid2 = _derive(root2)["board_id"]
    _complete_brief(root2, bid2)
    assert _ok(_cli(root2, "verify", bid2))["state"] == "valid"


# --------------------------------------------------------------------------- T14
def test_t14_cli_human_json_list_perf_hygiene_regression_14_tests(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _copy(tmp_path)
    # --root 可放在 ai-task-board 后或子命令后；human 与 JSON 同源；默认（无 --json）human 输出
    h = _run_argv(["ai-task-board", "--root", str(root), "derive", "orders/po_ai-board-0001.json", "--plan", "plans/board-plan.json", "--at", AT])
    assert h.returncode == 0 and "AI 任务计划板已派生" in h.stdout and "blocked=2" in h.stdout
    assert not h.stdout.lstrip().startswith("{")
    hs = _run_argv(["ai-task-board", "show", EX["board_id"], "--root", str(root)])
    assert hs.returncode == 0 and "AI 任务计划板" in hs.stdout and "阻塞于" in hs.stdout
    js = _run_argv(["--json", "ai-task-board", "verify", EX["board_id"], "--root", str(root)])
    _validate("verify", _ok(js))
    # 真实子进程走一次 CLI（console entry smoke）
    sub = run_cli("--json", "ai-task-board", "show", EX["board_id"], "--root", str(root))
    assert sub.returncode == 0 and _ok(sub)["board_id"] == EX["board_id"]
    # 缺值与非法用法：exit 码 / 信封 / human stderr
    e1 = _cli(root, "show", "atb_0000000000000000")
    _err(e1, "NF-ATB-002")
    e1h = _cli(root, "show", "atb_0000000000000000", human=True)
    assert e1h.returncode == 2 and "NF-ATB-002" in e1h.stderr
    e2 = _cli(root, "retry", EX["board_id"], "brief", "--at", AT2)
    _err(e2, "NF-ATB-005")
    e2h = _cli(root, "retry", EX["board_id"], "brief", "--at", AT2, human=True)
    assert e2h.returncode == 1 and "NF-ATB-005" in e2h.stderr
    # list 内容 + digest
    le = _ok(_cli(root, "list"))
    _validate("list", le)
    assert le["count"] == 1 and le["boards"][0]["board_id"] == EX["board_id"] and le["boards"][0]["order_id"] == EX["order_id"]
    assert le["boards"][0]["state"] == "valid" and le["boards"][0]["task_count"] == 4 and le["boards"][0]["issues_count"] == 0
    assert le["boards"][0]["summary"] == EX["initial_summary"]
    assert le["list_digest"] == digest({k: v for k, v in le.items() if k != "list_digest"})
    # 性能：再建 2 个干净 root 派生，并在现 root 上 10 轮只读 verify/show/blockers < 20s
    t0 = time.perf_counter()
    for i in range(2):
        r = tmp_path / ("perf%d" % i)
        shutil.copytree(ROOT_FX, r)
        _derive(r)
    for _ in range(5):
        _ok(_cli(root, "verify", EX["board_id"]))
        _ok(_cli(root, "show", EX["board_id"]))
        _ok(_cli(root, "blockers", EX["board_id"]))
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_53_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # 文本 hygiene：新文件（模块/命令/schema/fixtures/测试/文档）当前磁盘字节 UTF-8 无 BOM + LF
    paths = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, *(SCHEMA_ROOT.glob("*.json")), *(FX.rglob("*"))]
    for p in paths:
        if p.is_file() and p.suffix.lower() in {".py", ".json", ".md", ".txt"}:
            raw = p.read_bytes()
            assert not raw.startswith(b"\xef\xbb\xbf"), str(p)
            assert b"\r\n" not in raw, str(p)
            raw.decode("utf-8")
    # 回归：V6-01 真实 production order fixture 仍过 closed schema；V7-17 module/fixture 语义未改
    for rel in ("basic.json", "with-combo-workbench.json"):
        od = json.loads((REPO / "app" / "fixtures" / "schema" / "valid" / "nf-production-order" / rel).read_text(encoding="utf-8"))
        Draft202012Validator(json.loads((SCHEMA_DIR / "nf-production-order.schema.json").read_text(encoding="utf-8"))).validate(od)
    assert sc.SET_SCHEMA == "nf-slot-candidate-set/1" and sc.SOURCE_KINDS == ("asset", "input", "ai_task", "manual")
    draft = json.loads((REPO / "app" / "fixtures" / "slot-candidates" / "draft.json").read_text(encoding="utf-8"))
    assert [c["source"]["kind"] for c in draft["candidates"]].count("ai_task") == 1
    # V7-17 fixture 真实 slot task 仍可读 + task_digest 复算不变（未改 V7-17 语义）
    st = json.loads((REPO / "app" / "fixtures" / "slot-candidates" / "root" / "slot-tasks" / "st_07f7576141ef3402.json").read_text(encoding="utf-8"))
    assert st["schema"] == "nf-slot-task/1" and st["id"] == "st_07f7576141ef3402"
    # 本文件恰好 14 道 test_ 函数
    funcs = [n.name for n in ast.parse(TEST_FILE.read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(funcs) == 14, funcs
    perf_gate.enforce(perf_results)
