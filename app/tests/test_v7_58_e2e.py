"""V7-58 上下文预算分配（nf-context-budget/1）e2e（14 道）。

T01 7 份 closed schema / 夹具摘要复算 / 5 错误码 / 5 子命令 help / docs §120 / plan §10 / 纯 Python AST / 恰好 14 道；
T02 plan 从真实 nf-context-input/1 生成确定性预算表 id/digest/canonical LF/幂等/show/list；
T03 每任务一份预算表：每 section requested/allocated/used/dropped/status + summary 总量 + used<=budget；
T04 超预算先裁 optional（即使 optional 优先级高），constraints/evidence 保持 full；
T05 同 kind 等级低 priority 先裁、kind 等级优先于 priority、同分按 id 升序；
T06 裁剪报告：被裁 section/dropped token 数/摘要/规则 + human 可读 + report_digest；
T07 adjust --budget 调大恢复 full、history 保留旧 settings、旧 digest stale；
T08 手工调 --section --tokens / --priority 重 plan + 非法调整（负预算/未知 section）001 零写；
T09 预算容不下 constraints+evidence -> NF-CTB-005 budget_too_small 显式报错零写，恰好等于 core 可成功；
T10 nf_tokens_v1 明文估算确定性、trim 按 token 边界、estimate 篡改 invalid；
T11 tamper：改 total_budget/section/summary/history/rules/estimate/id/input_digest/digest（即使重算 plan_digest）均 invalid；
T12 input 副本被改/缺失 -> stale（verify 004、show exit0、adjust 零写）；--expect-digest stale；重 plan 恢复；
T13 CLI human/JSON 信封/exit/--root 位置/list 空与坏条目/show human；
T14 性能(<20s) / 新文本 LF 无 BOM / V7-57 回归 / 恰好 14 道。纯 Python，不调用 AI，未接 MCP/Studio。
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
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import context_budget as cb  # noqa: E402
from nf_app import project_memory as pm  # noqa: E402
from nf_app.canonical import canonical_bytes, digest  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "context_budget"
ROOT_FX = FX / "root"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "context_budget"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-58_CONTEXT_BUDGET_ALLOCATION_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "context_budget.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "context_budget_cmd.py"
TEST_FILE = Path(__file__).resolve()
T1 = "att_58c0ffee1a2b3d4e"
T2 = "att_2f4e6a8b0c1d3e5f"
PID1 = next(k for k, v in EX["plans"].items() if v["task_id"] == T1)
PID2 = next(k for k, v in EX["plans"].items() if v["task_id"] == T2)
AT = "2026-12-19T05:00:00Z"
AT1 = "2026-12-19T05:01:00Z"
AT2 = "2026-12-19T05:02:00Z"
HEX_RE = __import__("re").compile(r"^[0-9a-f]{64}$")
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
CTB_CODES = ["NF-CTB-%03d" % i for i in range(1, 6)]
FORBIDDEN = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib", "openai", "anthropic", "ctypes"}
SUBS = ["plan", "show", "list", "adjust", "verify"]
BOM = b"\xef\xbb\xbf"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
TITLES = {
    "plan": "nf-context-budget/1", "input": "nf-context-input/1", "operation": "nf-context-budget-operation/1",
    "show": "nf-context-budget-show/1", "list": "nf-context-budget-list/1", "verify": "nf-context-budget-verify/1",
    "report": "nf-context-budget-report/1",
}
VALIDATORS: dict[str, Draft202012Validator] = {}
_CACHED_PARSER = None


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
                code = nf_cli.main(argv)
            except SystemExit as exc:
                code = int(exc.code or 0)
    finally:
        nf_cli.build_parser = orig
    return _InProcResult(int(code or 0), out.getvalue(), err.getvalue())


def _cli(root: Path, *args: str, human: bool = False, root_last: bool = False) -> _InProcResult:
    if root_last:
        base = ["context-budget"] if human else ["--json", "context-budget"]
        return _run_argv(base + list(args) + ["--root", str(root)])
    if human:
        return _run_argv(["context-budget", "--root", str(root)] + list(args))
    return _run_argv(["--json", "context-budget", "--root", str(root)] + list(args))


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and res.returncode == CODES[code]["exit"], (code, env, res.stderr[:800])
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
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / cb.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))
    assert not errs, (key, [e.message for e in errs[:5]])


def _copy(tmp_path: Path, name: str = "root") -> Path:
    dst = tmp_path / name
    shutil.copytree(ROOT_FX, dst)
    return dst


def _put(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj))


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _plan_path(root: Path, pid: str = PID1) -> Path:
    return root / "context-budgets" / (pid + ".json")


def _words(n: int, prefix: str = "w") -> str:
    return " ".join("%s%d" % (prefix, i) for i in range(n))


def _sec(sid: str, kind: str, priority: int, text: str, ref: str | None = None) -> dict:
    s: dict = {"id": sid, "kind": kind, "priority": priority, "text": text}
    if ref is not None:
        s["ref"] = ref
    return s


def _write_input(path: Path, sections: list[dict], task_id: str = T1, budget: int | None = None) -> dict:
    doc = {"schema": "nf-context-input/1", "task_id": task_id, "sections": sections}
    if budget is not None:
        doc["budget"] = budget
    _put(path, doc)
    return doc


def _replan(doc: dict) -> dict:
    d = copy.deepcopy(doc)
    d["plan_digest"] = digest({k: v for k, v in d.items() if k != "plan_digest"})
    return d


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_codes_help_docs_ast() -> None:
    assert set(cb.SCHEMA_FILES) == set(TITLES)
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 7
    for key, title in TITLES.items():
        path = SCHEMA_ROOT / cb.SCHEMA_FILES[key]
        raw = path.read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, path
        doc = json.loads(raw.decode("utf-8"))
        assert doc["$schema"] == DRAFT and doc["title"] == title, key
        assert doc["type"] == "object" and doc["additionalProperties"] is False, key
        assert doc.get("required"), key
        Draft202012Validator.check_schema(doc)
    plan_schema = json.loads((SCHEMA_ROOT / cb.SCHEMA_FILES["plan"]).read_text(encoding="utf-8"))
    for k in ("schema", "id", "task_id", "total_budget", "estimate", "input_ref", "input_digest", "sections", "summary", "rules", "history", "plan_digest"):
        assert k in plan_schema["properties"], k
    for k in ("id", "kind", "priority", "text", "tokens_requested", "allocated", "tokens_used", "dropped_tokens", "status", "reason", "token_cap"):
        assert k in plan_schema["properties"]["sections"]["items"]["properties"], k
    for code in CTB_CODES:
        assert code in CODES and CODES[code]["severity"] == "error" and CODES[code]["message"] and CODES[code]["fix"], code
    assert [CODES[c]["exit"] for c in CTB_CODES] == [1, 2, 3, 3, 1]
    for sub in SUBS:
        res = _run_argv(["context-budget", sub, "--help"])
        assert res.returncode == 0 and sub in res.stdout, (sub, res.stderr[:300])
    top = _run_argv(["context-budget", "--help"])
    assert top.returncode == 0
    for sub in SUBS:
        assert sub in top.stdout, sub
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    assert "## 120. `nf context-budget`" in cli_text and "nf-context-budget/1" in cli_text and "MCP/Studio" in cli_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "test_v7_58_e2e.py" in plan_text and "14 passed" in plan_text, "plan §10 需记录执行结果与 14 passed"
    for mod in (MODULE, CMD_MODULE):
        tree = ast.parse(mod.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            for n in names:
                assert n not in FORBIDDEN, (mod.name, n)
    disk = {p.relative_to(ROOT_FX).as_posix(): p for p in sorted(ROOT_FX.rglob("*")) if p.is_file()}
    assert set(EX["files"]) == set(disk), set(EX["files"]) ^ set(disk)
    for rel, meta in EX["files"].items():
        raw = disk[rel].read_bytes()
        assert hashlib.sha256(raw).hexdigest() == meta["sha256"] and len(raw) == meta["bytes"], rel
        assert not raw.startswith(BOM) and b"\r\n" not in raw, rel
        raw.decode("utf-8")
    assert len(list((ROOT_FX / "context-budgets").glob("*.json"))) == 2
    assert set(EX["plans"]) == {p.stem for p in (ROOT_FX / "context-budgets").glob("*.json")}
    for pid, meta in EX["plans"].items():
        doc = _read(ROOT_FX / "context-budgets" / (pid + ".json"))
        _validate("plan", doc)
        assert doc["task_id"] == meta["task_id"] and doc["plan_digest"] == meta["plan_digest"] and doc["total_budget"] == meta["total_budget"]
        assert doc["summary"] == meta["summary"] and [h["action"] for h in doc["history"]] == meta["history_actions"]
        for sid, sm in meta["sections"].items():
            got = next(s for s in doc["sections"] if s["id"] == sid)
            for k in ("kind", "priority", "tokens_requested", "allocated", "tokens_used", "dropped_tokens", "status", "reason"):
                assert got[k] == sm[k], (pid, sid, k)
        rep = cb.verify(ROOT_FX, pid)
        assert rep["state"] == "valid" and rep["valid"] and not rep["stale"] and rep["issues"] == [], rep["issues"][:3]
        _validate("verify", rep)
    listing = cb.list_plans(ROOT_FX)
    assert listing["count"] == 2 and all(r["state"] == "valid" for r in listing["plans"])
    _validate("list", listing)
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests


# --------------------------------------------------------------------------- T02
def test_t02_plan_from_input_deterministic_idempotent_show_list(tmp_path: Path) -> None:
    fresh = tmp_path / "fresh"
    src_input = ROOT_FX / "context-inputs" / (T1 + ".json")
    res = cb.plan(fresh, src_input, 150, at=AT)
    assert res["written"] is True and res["already"] is False and res["action"] == "plan" and res["changed"] == []
    doc = res["plan"]
    assert res["plan_id"] == PID1 and doc["id"] == PID1 and doc["plan_digest"] == EX["plans"][PID1]["plan_digest"]
    assert doc["task_id"] == T1 and doc["total_budget"] == 150 and doc["input_ref"] == "context-inputs/%s.json" % T1
    assert doc["input_digest"] == digest(_read(src_input))
    assert doc["id"] == cb.plan_id_for(T1, doc["input_digest"])
    assert doc["plan_digest"] == digest({k: v for k, v in doc.items() if k != "plan_digest"})
    raw = _plan_path(fresh, PID1).read_bytes()
    assert raw == canonical_bytes(doc) and not raw.startswith(BOM) and b"\r\n" not in raw
    assert (fresh / "context-inputs" / (T1 + ".json")).read_bytes() == canonical_bytes(_read(src_input))
    _validate("plan", doc)
    _validate("operation", res)
    _validate("report", res["report"])
    assert res["report"]["report_digest"] == digest({k: v for k, v in res["report"].items() if k != "report_digest"})
    assert cb.verify(fresh, PID1)["state"] == "valid"
    tree = _tree(fresh)
    again = cb.plan(fresh, src_input, 150, at=AT1)
    assert again["written"] is False and again["already"] is True and again["plan_digest"] == res["plan_digest"]
    assert _tree(fresh) == tree
    sh = cb.show(fresh, PID1)
    _validate("show", sh)
    assert sh["state"] == "valid" and sh["valid"] and not sh["stale"] and sh["plan"]["id"] == PID1
    assert sh["summary"] == doc["summary"] and sh["plan_digest"] == doc["plan_digest"] and sh["issues"] == []
    assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    assert sh["plan"] == doc and sh["report"] == res["report"]
    listing = cb.list_plans(fresh)
    assert listing["count"] == 1 and listing["plans"][0]["plan_id"] == PID1 and listing["plans"][0]["task_id"] == T1
    assert listing["plans"][0]["state"] == "valid" and listing["plans"][0]["issues_count"] == 0
    # default budget comes from input.budget (150); 200 for the other input
    fresh2 = tmp_path / "fresh2"
    r2 = cb.plan(fresh2, ROOT_FX / "context-inputs" / (T2 + ".json"), None, at=AT)
    assert r2["plan_id"] == PID2 and r2["plan_digest"] == EX["plans"][PID2]["plan_digest"] and r2["total_budget"] == 200
    # missing input / bad JSON input
    _raises("NF-CTB-002", lambda: cb.plan(fresh, tmp_path / "nope.json", 100))
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    _raises("NF-CTB-002", lambda: cb.plan(fresh, bad, 100))


# --------------------------------------------------------------------------- T03
def test_t03_plan_budget_table_per_section_and_summary(tmp_path: Path) -> None:
    root = tmp_path / "r"
    inp = tmp_path / "in.json"
    secs = [_sec("s_constraints", "constraints", 100, _words(12, "c")), _sec("s_evidence", "evidence", 90, _words(10, "e")),
            _sec("s_slots", "slots", 40, _words(8, "s")), _sec("s_optional", "optional", 10, _words(6, "o"))]
    _write_input(inp, secs)
    res = cb.plan(root, inp, 100, at=AT)
    doc = res["plan"]
    _validate("plan", doc)
    _validate("operation", res)
    assert len(doc["sections"]) == 4
    for s in doc["sections"]:
        for k in ("id", "kind", "priority", "text", "tokens_requested", "allocated", "tokens_used", "dropped_tokens", "status", "reason", "token_cap"):
            assert k in s, (s["id"], k)
        assert s["tokens_requested"] == cb.estimate_tokens(s["text"]) == s["allocated"] == s["tokens_used"]
        assert s["dropped_tokens"] == 0 and s["status"] == "full" and s["reason"] is None and s["token_cap"] is None
        assert "trimmed_text" not in s and "trimmed_preview" not in s
    sm = doc["summary"]
    assert sm["requested"] == sum(s["tokens_requested"] for s in doc["sections"]) == 36
    assert sm["used"] == sum(s["tokens_used"] for s in doc["sections"]) == 36 <= doc["total_budget"]
    assert sm["allocated"] == sm["used"] == 36 and sm["dropped"] == sm["requested"] - sm["used"] == 0
    assert sm["budget_remaining"] == doc["total_budget"] - sm["used"] == 64
    assert sm["trimmed_ids"] == [] and sm["excluded_ids"] == [] and sm["counts"] == {"full": 4, "trimmed": 0, "excluded": 0}
    # tight budget -> mixed statuses; every section still in the table; used <= budget
    inp2 = tmp_path / "in2.json"
    _write_input(inp2, secs, task_id="att_aaaaaaaaaaaaaaaa")
    r2 = cb.plan(root, inp2, 27, at=AT)
    d2 = r2["plan"]
    _validate("plan", d2)
    assert r2["plan_id"] != res["plan_id"] and d2["task_id"] == "att_aaaaaaaaaaaaaaaa"
    st = {s["id"]: s for s in d2["sections"]}
    assert st["s_constraints"]["status"] == "full" and st["s_evidence"]["status"] == "full"
    assert st["s_optional"]["status"] == "excluded" and st["s_optional"]["tokens_used"] == 0 and st["s_optional"]["dropped_tokens"] == 6
    assert st["s_slots"]["status"] == "trimmed" and st["s_slots"]["tokens_used"] == 5 and st["s_slots"]["dropped_tokens"] == 3
    assert "trimmed_text" in st["s_slots"] and "trimmed_preview" in st["s_slots"]
    assert st["s_slots"]["reason"] == "budget_exceeded_lowest_priority" and st["s_optional"]["reason"] == "excluded_budget_exhausted"
    assert d2["summary"]["used"] == sum(s["tokens_used"] for s in d2["sections"]) == 27 <= 27
    assert d2["summary"]["budget_remaining"] == 0
    for s in d2["sections"]:
        assert s["allocated"] == s["tokens_used"]
        assert s["dropped_tokens"] == s["tokens_requested"] - s["tokens_used"]
        assert s["status"] in ("full", "trimmed", "excluded")
    assert d2["summary"]["requested"] == 36 and d2["summary"]["dropped"] == 36 - d2["summary"]["used"]
    assert set(d2["summary"]["trimmed_ids"]) == {s["id"] for s in d2["sections"] if s["status"] == "trimmed"}
    assert set(d2["summary"]["excluded_ids"]) == {s["id"] for s in d2["sections"] if s["status"] == "excluded"}
    # one plan per task: list has 2 plans for 2 distinct tasks
    listing = cb.list_plans(root)
    assert listing["count"] == 2 and sorted(r["task_id"] for r in listing["plans"]) == sorted([T1, "att_aaaaaaaaaaaaaaaa"])


# --------------------------------------------------------------------------- T04
def test_t04_over_budget_trims_optional_first_core_preserved(tmp_path: Path) -> None:
    root = tmp_path / "r"
    inp = tmp_path / "in.json"
    secs = [_sec("c_rules", "constraints", 100, _words(30, "c")), _sec("e_proof", "evidence", 90, _words(30, "e")),
            _sec("o_high", "optional", 80, _words(20, "oh")), _sec("o_low", "optional", 5, _words(20, "ol")),
            _sec("i_steps", "instructions", 50, _words(20, "i")), _sec("s_slot", "slots", 50, _words(20, "s"))]
    doc_in = _write_input(inp, secs)
    assert doc_in["sections"][2]["priority"] > doc_in["sections"][4]["priority"]
    res = cb.plan(root, inp, 90, at=AT)
    d = res["plan"]
    st = {s["id"]: s for s in d["sections"]}
    assert st["c_rules"]["status"] == "full" and st["c_rules"]["tokens_used"] == 30
    assert st["e_proof"]["status"] == "full" and st["e_proof"]["tokens_used"] == 30
    assert st["o_high"]["status"] == "excluded" and st["o_high"]["tokens_used"] == 0 and st["o_high"]["dropped_tokens"] == 20
    assert st["o_low"]["status"] == "excluded" and st["o_low"]["tokens_used"] == 0
    assert st["i_steps"]["status"] == "full" and st["i_steps"]["tokens_used"] == 20
    assert st["s_slot"]["status"] == "trimmed" and st["s_slot"]["tokens_used"] == 10 and st["s_slot"]["dropped_tokens"] == 10
    assert d["summary"]["used"] == 30 + 30 + 20 + 10 == 90 <= d["total_budget"] and d["summary"]["dropped"] == 50
    assert d["summary"]["trimmed_ids"] == ["s_slot"]
    assert set(d["summary"]["excluded_ids"]) == {"o_high", "o_low"}
    # constraints + evidence never trimmed even when budget exactly equals core
    r2 = cb.plan(root, inp, 60, at=AT)
    d2 = r2["plan"]
    st2 = {s["id"]: s for s in d2["sections"]}
    assert st2["c_rules"]["status"] == "full" and st2["e_proof"]["status"] == "full"
    assert all(st2[k]["status"] == "excluded" and st2[k]["tokens_used"] == 0 for k in ("o_high", "o_low", "i_steps", "s_slot"))
    assert d2["summary"]["used"] == 60 and d2["summary"]["dropped"] == 80 and d2["summary"]["budget_remaining"] == 0
    assert d2["summary"]["trimmed_ids"] == []


# --------------------------------------------------------------------------- T05
def test_t05_lower_priority_and_kind_tier_then_id_order(tmp_path: Path) -> None:
    root = tmp_path / "r"
    inp = tmp_path / "in.json"
    secs = [_sec("c_core", "constraints", 100, _words(10, "c")),
            _sec("s_p30", "slots", 30, _words(15, "a")), _sec("s_p10", "slots", 10, _words(15, "b")), _sec("s_p20", "slots", 20, _words(15, "d"))]
    _write_input(inp, secs)
    res = cb.plan(root, inp, 35, at=AT)
    st = {s["id"]: s for s in res["plan"]["sections"]}
    assert st["c_core"]["status"] == "full"
    assert st["s_p10"]["status"] == "excluded" and st["s_p10"]["tokens_used"] == 0
    assert st["s_p20"]["status"] == "trimmed" and st["s_p20"]["tokens_used"] == 10 and st["s_p20"]["dropped_tokens"] == 5
    assert st["s_p30"]["status"] == "full" and st["s_p30"]["tokens_used"] == 15
    assert res["plan"]["summary"]["used"] == 35 <= 35
    # kind tier dominates priority: optional p=900 trimmed before history/slots/instructions p=1
    inp2 = tmp_path / "in2.json"
    secs2 = [_sec("c_core", "constraints", 10, _words(10, "c")), _sec("o_opt", "optional", 900, _words(10, "o")),
             _sec("h_hist", "history", 1, _words(10, "h")), _sec("s_slot", "slots", 1, _words(10, "s")),
             _sec("i_ins", "instructions", 1, _words(10, "i"))]
    _write_input(inp2, secs2)
    r2 = cb.plan(root, inp2, 30, at=AT)
    st2 = {s["id"]: s for s in r2["plan"]["sections"]}
    assert st2["o_opt"]["status"] == "excluded" and st2["h_hist"]["status"] == "excluded"
    assert st2["s_slot"]["status"] == "full" and st2["i_ins"]["status"] == "full"
    assert st2["c_core"]["status"] == "full"
    # same kind, same priority -> id ascending is trimmed first
    inp3 = tmp_path / "in3.json"
    secs3 = [_sec("c_core", "constraints", 10, _words(10, "c")), _sec("h_b", "history", 5, _words(10, "b")),
             _sec("h_a", "history", 5, _words(10, "a"))]
    _write_input(inp3, secs3)
    r3 = cb.plan(root, inp3, 20, at=AT)
    st3 = {s["id"]: s for s in r3["plan"]["sections"]}
    assert st3["h_a"]["status"] == "excluded" and st3["h_b"]["status"] == "full"
    # direct allocate: never trims protected, tokens sum invariant
    meta = [{"id": "c", "kind": "constraints", "priority": 0, "text": _words(5), "ref": None, "cap": None},
            {"id": "e", "kind": "evidence", "priority": 1000, "text": _words(5), "ref": None, "cap": None},
            {"id": "o", "kind": "optional", "priority": 1000, "text": _words(5), "ref": None, "cap": None}]
    out, sm = cb.allocate(meta, 10)
    assert [s["status"] for s in out] == ["full", "full", "excluded"] and sm["used"] == 10 <= 10
    with pytest.raises(cb.TooSmall) as ei:
        cb.allocate(meta, 9)
    assert ei.value.detail["required_core"] == 10 and ei.value.detail["deficit"] == 1


# --------------------------------------------------------------------------- T06
def test_t06_trim_report_names_amount_preview_rules_human(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    sh = cb.show(root, PID1)
    plan = sh["plan"]
    rep = sh["report"]
    _validate("report", rep)
    sm = plan["summary"]
    assert rep["plan_id"] == PID1 and rep["task_id"] == T1 and rep["total_budget"] == 150
    assert rep["dropped_ids"] == ["sec_slot_outline", "sec_history_prior", "sec_history_note", "sec_optional_appendix", "sec_optional_links", "sec_slot_draft"] or set(rep["dropped_ids"]) == set(sm["trimmed_ids"]) | set(sm["excluded_ids"])
    assert set(rep["dropped_ids"]) == set(sm["trimmed_ids"]) | set(sm["excluded_ids"])
    assert len(rep["dropped"]) == 6 and len(rep["dropped_ids"]) == 6
    assert sum(r["dropped_tokens"] for r in rep["dropped"]) == sm["dropped"] == 140
    by_id = {r["id"]: r for r in rep["dropped"]}
    assert by_id["sec_slot_draft"]["status"] == "trimmed" and by_id["sec_slot_draft"]["dropped_tokens"] == 6
    assert by_id["sec_slot_draft"]["reason"] == "budget_exceeded_lowest_priority"
    assert by_id["sec_optional_appendix"]["status"] == "excluded" and by_id["sec_optional_appendix"]["dropped_tokens"] == 35
    assert by_id["sec_optional_appendix"]["reason"] == "excluded_budget_exhausted"
    for r in rep["dropped"]:
        assert r["reason"] and r["tokens_requested"] == r["allocated"] + r["dropped_tokens"]
        assert r["trimmed_preview"] and r["trimmed_preview"].rstrip("\u2026") in next(s["text"] for s in plan["sections"] if s["id"] == r["id"])
        assert r["status"] in ("trimmed", "excluded")
    for s in plan["sections"]:
        if s["status"] == "full":
            assert s["id"] not in rep["dropped_ids"]
    assert rep["rules"] == plan["rules"] and rep["report_digest"] == digest({k: v for k, v in rep.items() if k != "report_digest"})
    assert any("optional" in r and "history" in r and "slots" in r for r in plan["rules"])
    assert any("budget_too_small" in r for r in plan["rules"])
    human = sh["human"]
    for r in rep["dropped"]:
        assert r["id"] in human and r["reason"] in human
    assert "裁剪报告" in human and "规则" in human and "裁剪 140" in human and "裁剪 %s" % sm["dropped"] in human
    assert "dropped=6" in human and "dropped=35" in human
    assert "sec_rules" in human and "[full]" in human and "[excluded]" in human and "[trimmed]" in human
    # operation report equals show report for the same stored plan
    fresh = tmp_path / "fresh"
    op = cb.plan(fresh, root / "context-inputs" / (T1 + ".json"), 150, at=AT)
    assert op["report"] == rep and op["human"] == human
    # a plan with no trimming reports an explicit empty report
    sh2 = cb.show(root, PID2)
    assert sh2["report"]["dropped"] == [] and sh2["report"]["dropped_ids"] == [] and sh2["report"]["report_digest"]
    assert "无裁剪" in sh2["human"]


# --------------------------------------------------------------------------- T07
def test_t07_adjust_budget_larger_restores_full_history_keeps_old_settings(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    old = _read(_plan_path(root, PID1))
    old_digest = old["plan_digest"]
    assert old["history"][0]["settings"]["budget"] == 150
    res = cb.adjust(root, PID1, budget=300, at=AT1)
    assert res["written"] is True and res["already"] is False and res["action"] == "adjust"
    assert res["changed"] == [{"section_id": None, "field": "budget", "from": 150, "to": 300}]
    d = res["plan"]
    _validate("operation", res)
    _validate("plan", d)
    assert d["id"] == PID1 and d["plan_digest"] != old_digest and d["total_budget"] == 300
    assert all(s["status"] == "full" and s["dropped_tokens"] == 0 and s["reason"] is None for s in d["sections"])
    assert all("trimmed_text" not in s and "trimmed_preview" not in s for s in d["sections"])
    assert d["summary"]["trimmed_ids"] == [] and d["summary"]["excluded_ids"] == [] and d["summary"]["dropped"] == 0
    assert d["summary"]["used"] == d["summary"]["requested"] == 290 and d["summary"]["budget_remaining"] == 10
    assert d["summary"]["counts"] == {"full": 10, "trimmed": 0, "excluded": 0}
    assert len(d["history"]) == 2 and [h["seq"] for h in d["history"]] == [1, 2]
    assert d["history"][0] == old["history"][0], "old history/settings must be preserved verbatim"
    assert d["history"][1]["action"] == "adjust" and d["history"][1]["at"] == AT1 and d["history"][1]["total_budget"] == 300
    assert d["history"][1]["changes"] == res["changed"]
    assert d["history"][1]["settings"]["budget"] == 300
    assert d["history"][1]["settings"]["priorities"] == old["history"][0]["settings"]["priorities"]
    assert d["history"][1]["settings"]["caps"] == {}
    rep = cb.verify(root, PID1, expect_digest=d["plan_digest"])
    assert rep["state"] == "valid" and rep["checks"]["expected_digest"] is True
    # old digest is stale now; adjust with old digest refused zero write
    stale = cb.verify(root, PID1, expect_digest=old_digest)
    assert stale["state"] == "stale" and stale["stale"] is True and stale["valid"] is False
    assert any(i["code"] == "expected_digest_mismatch" for i in stale["issues"]) and stale["checks"]["expected_digest"] is False
    tree = _tree(root)
    _raises("NF-CTB-004", lambda: cb.adjust(root, PID1, budget=400, expect_digest=old_digest))
    assert _tree(root) == tree
    # adjusting back restores trimming, history length 3 with old entries intact
    back = cb.adjust(root, PID1, budget=150, at=AT2, expect_digest=d["plan_digest"])
    assert back["changed"] == [{"section_id": None, "field": "budget", "from": 300, "to": 150}]
    assert len(back["plan"]["history"]) == 3 and back["plan"]["history"][0] == old["history"][0] and back["plan"]["history"][1] == d["history"][1]
    assert back["plan"]["summary"] == old["summary"] and back["plan"]["sections"] == old["sections"]
    assert cb.verify(root, PID1)["state"] == "valid"
    # plan with same input and another budget behaves as re-plan/adjust keeping the same id and history
    via_plan = cb.plan(root, root / "context-inputs" / (T1 + ".json"), 300, at=AT2)
    assert via_plan["plan_id"] == PID1 and via_plan["action"] == "plan" and via_plan["written"] is True
    assert len(via_plan["plan"]["history"]) == 4 and via_plan["plan"]["total_budget"] == 300 and via_plan["summary"]["dropped"] == 0
    assert cb.verify(root, PID1)["state"] == "valid"


# --------------------------------------------------------------------------- T08
def test_t08_manual_section_tokens_priority_and_invalid_adjust_zero_write(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    # raise budget to full, then cap one optional section: it becomes trimmed for manual_cap only
    r = cb.adjust(root, PID1, budget=300, at=AT1)
    old_digest = r["plan_digest"]
    cap = cb.adjust(root, PID1, section="sec_slot_draft", tokens=10, at=AT2, expect_digest=old_digest)
    assert cap["changed"] == [{"section_id": "sec_slot_draft", "field": "tokens", "from": None, "to": 10}]
    d = cap["plan"]
    s = next(x for x in d["sections"] if x["id"] == "sec_slot_draft")
    assert s["token_cap"] == 10 and s["tokens_requested"] == 29 and s["allocated"] == 10 and s["tokens_used"] == 10
    assert s["dropped_tokens"] == 19 and s["status"] == "trimmed" and s["reason"] == "manual_cap"
    assert s["trimmed_text"] == cb.take_tokens(s["text"], 10) and cb.estimate_tokens(s["trimmed_text"]) == 10
    assert d["summary"]["used"] == 271 and d["summary"]["dropped"] == 19 and d["summary"]["budget_remaining"] == 29
    _validate("operation", cap)
    assert cb.verify(root, PID1)["state"] == "valid"
    assert d["history"][-1]["settings"]["caps"] == {"sec_slot_draft": 10}
    # adjusting priority of an instructions section under tight budget changes who is trimmed
    root2 = _copy(tmp_path, "root2")
    before = cb.show(root2, PID1)["plan"]
    b_st = {x["id"]: x for x in before["sections"]}
    assert b_st["sec_slot_draft"]["status"] == "trimmed" and b_st["sec_slot_draft"]["tokens_used"] == 23
    assert b_st["sec_slot_outline"]["status"] == "excluded" and b_st["sec_write_steps"]["status"] == "full"
    # lower sec_slot_draft priority 40 -> 5 below sec_slot_outline(20): now draft is excluded first, outline survives full
    pr = cb.adjust(root2, PID1, section="sec_slot_draft", priority=5, at=AT1)
    assert pr["changed"] == [{"section_id": "sec_slot_draft", "field": "priority", "from": 40, "to": 5}]
    p_st = {x["id"]: x for x in pr["plan"]["sections"]}
    assert p_st["sec_slot_draft"]["priority"] == 5 and p_st["sec_slot_draft"]["status"] == "excluded"
    assert p_st["sec_slot_draft"]["tokens_used"] == 0 and p_st["sec_slot_draft"]["dropped_tokens"] == 29
    assert p_st["sec_slot_outline"]["status"] == "full" and p_st["sec_slot_outline"]["tokens_used"] == 23
    assert p_st["sec_write_steps"]["status"] == "full" and p_st["sec_write_steps"]["tokens_used"] == 34
    assert p_st["sec_rules"]["status"] == "full" and p_st["sec_evidence_memory"]["status"] == "full"
    assert pr["plan"]["summary"]["used"] == 150 and pr["plan"]["summary"]["trimmed_ids"] == []
    assert len(pr["plan"]["summary"]["excluded_ids"]) == 5 and cb.verify(root2, PID1)["state"] == "valid"
    assert pr["plan"]["history"][0] == before["history"][0]
    assert pr["plan"]["history"][-1]["changes"] == pr["changed"]
    assert pr["plan"]["history"][-1]["settings"]["priorities"]["sec_slot_draft"] == 5
    assert before["history"][0]["settings"]["priorities"]["sec_slot_draft"] == 40
    # cap 0 -> excluded with manual_cap
    zero = cb.adjust(root2, PID1, section="sec_optional_links", tokens=0, at=AT2)
    zs = next(x for x in zero["plan"]["sections"] if x["id"] == "sec_optional_links")
    assert zs["token_cap"] == 0 and zs["tokens_used"] == 0 and zs["status"] == "excluded" and zs["reason"] == "manual_cap"
    assert zs["dropped_tokens"] == zs["tokens_requested"] and cb.verify(root2, PID1)["state"] == "valid"
    # no-op adjust is already=true and writes nothing
    tree = _tree(root2)
    same = cb.adjust(root2, PID1, budget=150)
    assert same["written"] is False and same["already"] is True and _tree(root2) == tree
    # invalid adjustments: NF-CTB-001, zero write
    _raises("NF-CTB-001", lambda: cb.adjust(root2, PID1, budget=-1))
    _raises("NF-CTB-001", lambda: cb.adjust(root2, PID1, section="nope", tokens=5))
    _raises("NF-CTB-001", lambda: cb.adjust(root2, PID1, section="sec_slot_draft", tokens=-1))
    _raises("NF-CTB-001", lambda: cb.adjust(root2, PID1, section="sec_slot_draft", priority=-2))
    _raises("NF-CTB-001", lambda: cb.adjust(root2, PID1))
    _raises("NF-CTB-001", lambda: cb.adjust(root2, PID1, section="sec_slot_draft"))
    _raises("NF-CTB-001", lambda: cb.adjust(root2, PID1, budget=150, section="sec_slot_draft", priority=1001))
    _raises("NF-CTB-001", lambda: cb.adjust(root2, PID1, section="BAD ID", tokens=1))
    _raises("NF-CTB-002", lambda: cb.adjust(root2, "ctb_" + "0" * 16, budget=10))
    assert _tree(root2) == tree, "invalid adjust must be zero-write"
    assert cb.verify(root2, PID1)["state"] == "valid"


# --------------------------------------------------------------------------- T09
def test_t09_budget_too_small_for_constraints_evidence_error_zero_write(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    orig = _read(_plan_path(root, PID1))
    tree = _tree(root)
    core = sum(s["tokens_requested"] for s in orig["sections"] if s["kind"] in ("constraints", "evidence"))
    assert core == 93
    for budget in (0, 1, 92):
        e = _raises("NF-CTB-005", lambda b=budget: cb.adjust(root, PID1, budget=b))
        assert "budget_too_small" in (e.message or "") and "constraints" in (e.message or "") and "evidence" in (e.message or "")
        assert e.result and e.result["error"] == "budget_too_small" and e.result["budget"] == budget
        assert e.result["required_core"] == core and e.result["deficit"] == core - budget
        assert e.result["required_section_ids"] == ["sec_rules", "sec_evidence_memory", "sec_evidence_budget"]
        assert _tree(root) == tree, "budget_too_small must be zero-write"
    res = _cli(root, "adjust", PID1, "--budget", "92")
    env = _err(res, "NF-CTB-005")
    assert "budget_too_small" in env["error"]["message"]
    assert env["result"]["required_core"] == 93 and env["result"]["deficit"] == 1
    assert _tree(root) == tree
    assert cb.verify(root, PID1)["state"] == "valid" and _read(_plan_path(root, PID1)) == orig
    # exactly the protected core fits: succeeded, protected full, everything else excluded, used == budget
    exactly = cb.adjust(root, PID1, budget=93, at=AT1)
    d = exactly["plan"]
    st = {s["id"]: s for s in d["sections"]}
    for sid in ("sec_rules", "sec_evidence_memory", "sec_evidence_budget"):
        assert st[sid]["status"] == "full" and st[sid]["tokens_used"] == st[sid]["tokens_requested"]
    for sid in ("sec_write_steps", "sec_slot_draft", "sec_slot_outline", "sec_history_prior", "sec_history_note", "sec_optional_appendix", "sec_optional_links"):
        assert st[sid]["status"] == "excluded" and st[sid]["tokens_used"] == 0
    assert d["summary"]["used"] == 93 <= d["total_budget"] == 93 and d["summary"]["dropped"] == 197
    assert d["summary"]["budget_remaining"] == 0 and d["summary"]["trimmed_ids"] == []
    assert cb.verify(root, PID1)["state"] == "valid"
    # fresh root: plan below core -> 005 zero-write (nothing created)
    fresh = tmp_path / "fresh"
    e2 = _raises("NF-CTB-005", lambda: cb.plan(fresh, root / "context-inputs" / (T1 + ".json"), 92, at=AT))
    assert "budget_too_small" in (e2.message or "") and e2.result["required_core"] == 93
    assert not (fresh / "context-budgets").exists() and not (fresh / "context-inputs").exists()
    env2 = _err(_cli(fresh, "plan", str(root / "context-inputs" / (T1 + ".json")), "--budget", "0"), "NF-CTB-005")
    assert env2["result"]["required_core"] == 93 and env2["result"]["deficit"] == 93
    assert not (fresh / "context-budgets").exists()
    # lowering a protected section token_cap is an explicit manual decision that lowers required core
    root2 = _copy(tmp_path, "root2")
    cap = cb.adjust(root2, PID1, section="sec_rules", tokens=20, at=AT1)
    rs = next(s for s in cap["plan"]["sections"] if s["id"] == "sec_rules")
    assert rs["token_cap"] == 20 and rs["tokens_used"] == 20 and rs["status"] == "trimmed" and rs["reason"] == "manual_cap"
    low = cb.adjust(root2, PID1, budget=71, at=AT2)
    assert low["plan"]["total_budget"] == 71 and low["plan"]["summary"]["used"] == 71
    assert cb.verify(root2, PID1)["state"] == "valid"


# --------------------------------------------------------------------------- T10
def test_t10_estimate_nf_tokens_v1_deterministic_and_token_boundary(tmp_path: Path) -> None:
    assert cb.ESTIMATE_NAME == "nf_tokens_v1" and cb.ESTIMATE == {"name": "nf_tokens_v1", "method": cb.ESTIMATE_METHOD}
    assert "deterministic estimate, not a provider tokenizer" in cb.ESTIMATE_METHOD
    assert cb.estimate_tokens("你好世界") == 4
    assert cb.estimate_tokens("hello world") == 2
    assert cb.estimate_tokens("  hello \n\t world  ") == 2
    assert cb.estimate_tokens("   \n\t ") == 0
    assert cb.estimate_tokens("V7-58 上下文预算") == 8  # V7 - 58 上 下 文 预 算
    assert cb.estimate_tokens("a_b c-d!") == 5  # a_b | c | - | d | !
    assert cb.estimate_tokens("😀") == 1  # any other non-whitespace char counts 1
    assert cb.take_tokens("one two three", 2) == "one two" and cb.estimate_tokens("one two") == 2
    assert cb.take_tokens("one two three", 0) == "" and cb.take_tokens("one two three", 99) == "one two three"
    assert cb.take_tokens("中文分词测试", 3) == "中文分" and cb.estimate_tokens("中文分") == 3
    for seed in range(5):
        text = "中文 abc_%d " % seed * 3 + "tail"
        assert cb.estimate_tokens(text) == cb.estimate_tokens(text)
    # plan records the explicit estimate and costs are deterministic
    root = tmp_path / "r"
    src = ROOT_FX / "context-inputs" / (T1 + ".json")
    res = cb.plan(root, src, 150, at=AT)
    doc = res["plan"]
    assert doc["estimate"] == {"name": "nf_tokens_v1", "method": cb.ESTIMATE_METHOD}
    for s in doc["sections"]:
        assert s["tokens_requested"] == cb.estimate_tokens(s["text"])
        if s["status"] == "trimmed":
            assert s["trimmed_text"] == cb.take_tokens(s["text"], s["tokens_used"])
            assert s["text"].startswith(s["trimmed_text"]) and cb.estimate_tokens(s["trimmed_text"]) == s["tokens_used"]
            assert s["dropped_tokens"] == s["tokens_requested"] - s["tokens_used"]
    # identical input in another root -> identical plan id / digest / sections (at fixed)
    root2 = tmp_path / "r2"
    res2 = cb.plan(root2, src, 150, at=AT)
    assert res2["plan_id"] == res["plan_id"] and res2["plan_digest"] == res["plan_digest"]
    assert res2["plan"]["sections"] == doc["sections"] and res2["plan"]["summary"] == doc["summary"]
    assert _plan_path(root2).read_bytes() == _plan_path(root).read_bytes()
    # tamper the estimate object -> invalid even with recomputed plan_digest
    _put(_plan_path(root), _replan({**doc, "estimate": {"name": "gpt_tokens", "method": "chars/4"}}))
    rep = cb.verify(root, PID1)
    assert rep["state"] == "invalid" and any(i["code"] == "estimate_mismatch" for i in rep["issues"])


# --------------------------------------------------------------------------- T11
def test_t11_tamper_plan_sections_summary_history_digest_invalid(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    assert cb.verify(root, PID1)["state"] == "valid"
    # work on an adjusted plan so history has 2 entries (plan + adjust state chain) to tamper
    cb.adjust(root, PID1, budget=300, at=AT1)
    orig = _read(_plan_path(root, PID1))
    assert len(orig["history"]) == 2 and orig["history"][1]["action"] == "adjust" and orig["history"][1]["settings"]["budget"] == 300
    def m_budget(d): d["total_budget"] = 301
    def m_alloc(d): d["sections"][0]["allocated"] += 1
    def m_used(d): d["sections"][4]["tokens_used"] = 1
    def m_status(d): d["sections"][2]["status"] = "trimmed"
    def m_priority(d): d["sections"][0]["priority"] = 1
    def m_text(d): d["sections"][0]["text"] += " tampered"
    def m_ref(d): d["sections"][0]["ref"] = "docs/evil.md"
    def m_summary(d): d["summary"]["used"] = 1
    def m_summary_ids(d): d["summary"]["trimmed_ids"] = ["sec_slot_draft"]
    def m_rules(d): d["rules"] = d["rules"][:-1]
    def m_hist_seq(d): d["history"][1]["seq"] = 5
    def m_hist_settings(d): d["history"][0]["settings"]["budget"] = 1
    def m_hist_changes(d): d["history"][1]["changes"][0]["from"] = 1
    def m_hist_action(d): d["history"][1]["action"] = "plan"
    def m_hist_last_caps(d): d["history"][1]["settings"]["caps"] = {"sec_slot_draft": 1}
    def m_hist_first_changes(d): d["history"][0]["changes"] = [{"section_id": None, "field": "budget", "from": 150, "to": 300}]
    def m_estimate(d): d["estimate"]["name"] = "gpt_tokens"
    def m_id(d): d["id"] = "ctb_" + "0" * 16
    def m_task(d): d["task_id"] = "att_" + "0" * 16
    def m_input_digest(d): d["input_digest"] = "0" * 64
    def m_input_ref(d): d["input_ref"] = "context-inputs/att_" + "0" * 16 + ".json"
    def m_pop(d): d["sections"].pop()
    def m_cap(d): d["sections"][4]["token_cap"] = 1
    cases = [m_budget, m_alloc, m_used, m_status, m_priority, m_text, m_ref, m_summary, m_summary_ids, m_rules,
             m_hist_seq, m_hist_settings, m_hist_changes, m_hist_action, m_hist_last_caps, m_hist_first_changes,
             m_estimate, m_id, m_task, m_input_digest, m_input_ref, m_pop, m_cap]
    for mut in cases:
        bad = copy.deepcopy(orig)
        mut(bad)
        bad = _replan(bad)
        _put(_plan_path(root), bad)
        rep = cb.verify(root, PID1)
        assert rep["state"] == "invalid" and rep["valid"] is False and rep["stale"] is False, (mut.__name__, rep["state"], rep["issues"][:2])
        assert rep["issues"] and any(i["code"] not in cb.STALE_CODES for i in rep["issues"]), mut.__name__
        assert rep["plan_digest"] == bad["plan_digest"], mut.__name__
        # default digest check: recomputed digest matches, so failure is semantic recomputation not just digest
        assert not any(i["code"] == "plan_digest_mismatch" for i in rep["issues"]), mut.__name__
        sh = cb.show(root, PID1)
        assert sh["state"] == "invalid" and sh["issues"], (mut.__name__, sh["state"])
        if mut is m_budget:
            env_bad = _err(_cli(root, "show", PID1), "NF-CTB-003")
            assert env_bad["result"]["state"] == "invalid"
    _put(_plan_path(root), orig)
    assert cb.verify(root, PID1)["state"] == "valid"
    # raw digest tamper without recompute -> plan_digest_mismatch; bad JSON -> 002
    bad = copy.deepcopy(orig); bad["plan_digest"] = "0" * 64
    _put(_plan_path(root), bad)
    rep = cb.verify(root, PID1)
    assert rep["state"] == "invalid" and any(i["code"] == "plan_digest_mismatch" for i in rep["issues"])
    env = _err(_cli(root, "verify", PID1), "NF-CTB-003")
    assert env["result"]["state"] == "invalid"
    tree_bad = _tree(root)
    env2 = _err(_cli(root, "adjust", PID1, "--budget", "300"), "NF-CTB-003")
    assert env2["result"] is None
    assert _tree(root) == tree_bad, "adjust on invalid must be zero-write"
    _plan_path(root).write_text("{broken json", encoding="utf-8")
    _raises("NF-CTB-002", lambda: cb.verify(root, PID1))
    _err(_cli(root, "show", PID1), "NF-CTB-002")
    # restore and check valid again
    _put(_plan_path(root), orig)
    assert cb.verify(root, PID1)["state"] == "valid"


# --------------------------------------------------------------------------- T12
def test_t12_input_stale_expect_digest_and_replan_restore(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    inp_path = root / "context-inputs" / (T1 + ".json")
    orig_input = inp_path.read_bytes()
    orig_tree = _tree(root)
    # tamper input copy -> stale (not invalid), verify 004, show exit0 stale, adjust 004 zero write
    idoc = _read(inp_path)
    idoc["sections"][0]["text"] += "（被改）"
    _put(inp_path, idoc)
    rep = cb.verify(root, PID1)
    assert rep["state"] == "stale" and rep["stale"] is True and rep["valid"] is False
    assert any(i["code"] == "input_changed" for i in rep["issues"]) and rep["checks"]["input"] is False
    env = _err(_cli(root, "verify", PID1), "NF-CTB-004")
    assert env["result"]["state"] == "stale"
    sh = cb.show(root, PID1)
    assert sh["state"] == "stale" and sh["stale"] is True and "stale" in sh["human"]
    assert _ok(_cli(root, "show", PID1))["state"] == "stale"
    tree = _tree(root)
    _raises("NF-CTB-004", lambda: cb.adjust(root, PID1, budget=300))
    _raises("NF-CTB-004", lambda: cb.adjust(root, PID1, section="sec_slot_draft", tokens=5))
    assert _tree(root) == tree
    # re-plan with the original input restores the stored input copy and validity
    restored = cb.plan(root, ROOT_FX / "context-inputs" / (T1 + ".json"), 150, at=AT)
    assert restored["plan_id"] == PID1 and restored["already"] is True and restored["written"] is False
    assert inp_path.read_bytes() == orig_input
    assert cb.verify(root, PID1)["state"] == "valid"
    # delete input copy -> input_missing stale; re-plan restores again
    inp_path.unlink()
    rep = cb.verify(root, PID1)
    assert rep["state"] == "stale" and any(i["code"] == "input_missing" for i in rep["issues"])
    _raises("NF-CTB-004", lambda: cb.adjust(root, PID1, budget=300))
    cb.plan(root, ROOT_FX / "context-inputs" / (T1 + ".json"), 150, at=AT)
    assert inp_path.read_bytes() == orig_input and cb.verify(root, PID1)["state"] == "valid"
    # plan from a changed input: new plan id for same task (new input digest), old plan becomes stale
    changed = _read(inp_path); changed["sections"][3]["text"] += " extra instruction token"
    new_in = tmp_path / "new_input.json"
    _put(new_in, changed)
    r_new = cb.plan(root, new_in, 150, at=AT1)
    assert r_new["written"] is True and r_new["plan_id"] != PID1 and r_new["plan"]["task_id"] == T1
    assert cb.verify(root, r_new["plan_id"])["state"] == "valid"
    assert cb.verify(root, PID1)["state"] == "stale"
    listing = cb.list_plans(root)
    assert listing["count"] == 3 and {r["plan_id"]: r["state"] for r in listing["plans"]} == {PID1: "stale", r_new["plan_id"]: "valid", PID2: "valid"}
    # restore original input by re-planning original -> old plan valid again, new plan stale
    cb.plan(root, ROOT_FX / "context-inputs" / (T1 + ".json"), 150, at=AT2)
    assert inp_path.read_bytes() == orig_input and cb.verify(root, PID1)["state"] == "valid"
    assert cb.verify(root, r_new["plan_id"])["state"] == "stale"
    # --expect-digest mismatch is stale even though the plan itself is valid; correct digest works
    cur = _read(_plan_path(root, PID1))["plan_digest"]
    for bad_exp in ("0" * 64, cur[:-1] + ("0" if cur[-1] != "0" else "1")):
        s = cb.verify(root, PID1, expect_digest=bad_exp)
        assert s["state"] == "stale" and any(i["code"] == "expected_digest_mismatch" for i in s["issues"])
        assert s["checks"]["expected_digest"] is False
    env = _err(_cli(root, "verify", PID1, "--expect-digest", "0" * 64), "NF-CTB-004")
    assert any(i["code"] == "expected_digest_mismatch" for i in env["result"]["issues"])
    tree = _tree(root)
    _raises("NF-CTB-004", lambda: cb.adjust(root, PID1, budget=250, expect_digest="0" * 64))
    assert _tree(root) == tree
    ok = cb.adjust(root, PID1, budget=250, at=AT2, expect_digest=cur)
    assert ok["written"] is True and cb.verify(root, PID1, expect_digest=ok["plan_digest"])["state"] == "valid"
    assert _raises("NF-CTB-001", lambda: cb.verify(root, PID1, expect_digest="xyz"))


# --------------------------------------------------------------------------- T13
def test_t13_cli_envelopes_human_root_placement_and_list_bad_items(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    # JSON envelope, top-level (before subcommand) and trailing --root placement
    env = _ok(_cli(root, "verify", PID1, root_last=True))
    assert env["state"] == "valid" and env["plan_id"] == PID1
    sh = _ok(_cli(root, "show", PID1, root_last=True))
    assert sh["state"] == "valid" and sh["plan"]["id"] == PID1 and "裁剪报告" in sh["human"]
    lst = _ok(_cli(root, "list", root_last=True))
    assert lst["count"] == 2 and {r["plan_id"] for r in lst["plans"]} == {PID1, PID2}
    # human output (no --json): readable table, no JSON envelope
    h = _cli(root, "show", PID1, human=True)
    assert h.returncode == 0 and "预算表" in h.stdout and "裁剪报告" in h.stdout and "sec_optional_appendix" in h.stdout
    assert '"schema"' not in h.stdout
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and PID1 in hl.stdout and PID2 in hl.stdout and "预算表清单" in hl.stdout
    # human plan via CLI using copied source
    fresh = tmp_path / "fresh"
    hp = _cli(fresh, "plan", str(ROOT_FX / "context-inputs" / (T1 + ".json")), "--budget", "150", "--root", str(fresh), human=True)
    assert hp.returncode == 0 and PID1 in hp.stdout and "预算表" in hp.stdout
    # subprocess smoke via run_cli (real new process): JSON single-line envelope
    proc = run_cli("--json", "context-budget", "show", PID2, "--root", str(ROOT_FX))
    assert proc.returncode == 0, proc.stderr[:800]
    envp = proc.envelope()
    assert envp["ok"] is True and envp["result"]["plan_id"] == PID2 and envp["result"]["state"] == "valid"
    proc2 = run_cli("--json", "context-budget", "verify", PID2, "--root", str(ROOT_FX), "--expect-digest", "0" * 64)
    envp2 = proc2.envelope()
    assert proc2.returncode == 3 and envp2["error"]["code"] == "NF-CTB-004"
    # exit codes: 1 input/policy, 2 missing, 3 invalid/stale
    _err(_cli(root, "adjust", PID1, "--budget", "-5"), "NF-CTB-001")
    _err(_cli(root, "adjust", PID1, "--section", "nope", "--tokens", "5"), "NF-CTB-001")
    _err(_cli(root, "adjust", PID1), "NF-CTB-001")
    _err(_cli(root, "show", "ctb_" + "f" * 16), "NF-CTB-002")
    _err(_cli(root, "verify", "ctb_" + "f" * 16), "NF-CTB-002")
    _err(_cli(root, "plan", str(tmp_path / "missing.json"), "--budget", "10"), "NF-CTB-002")
    _err(_cli(root, "adjust", PID1, "--budget", "5"), "NF-CTB-005")
    # empty root list
    empty = tmp_path / "empty"
    e = _ok(_cli(empty, "list"))
    assert e["count"] == 0 and e["plans"] == [] and e["root"] == str(empty.resolve())
    assert _cli(empty, "list", human=True).returncode == 0
    # list does not silently skip invalid/bad files
    badp = root / "context-budgets" / ("ctb_" + "a" * 16 + ".json")
    badp.write_text("{bad", encoding="utf-8")
    bad_doc = _read(_plan_path(root, PID2)); bad_doc["total_budget"] = 999
    _put(root / "context-budgets" / ("ctb_" + "b" * 16 + ".json"), bad_doc)
    li = _ok(_cli(root, "list"))
    rows = {r["plan_path"]: r for r in li["plans"]}
    assert li["count"] == 4
    assert rows["context-budgets/" + badp.name]["state"] == "invalid" and rows["context-budgets/" + badp.name]["error"].startswith("bad_json")
    assert rows["context-budgets/" + badp.name]["issues_count"] == 1
    b_row = rows["context-budgets/ctb_" + "b" * 16 + ".json"]
    assert b_row["state"] == "invalid" and b_row["valid"] is False and b_row["issues_count"] > 0
    assert "STATE" not in json.dumps(li)


# --------------------------------------------------------------------------- T14
def test_t14_perf_lf_hygiene_regression_exact14(tmp_path: Path) -> None:
    # performance: build + adjust + verify loops stay well under 20s in-process
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    start = time.perf_counter()
    root = tmp_path / "perf"
    inp = tmp_path / "perf_input.json"
    secs = [_sec("c_rules", "constraints", 100, _words(40, "c")), _sec("e_proof", "evidence", 90, _words(40, "e"))]
    for i in range(38):
        kind = ("optional", "history", "slots", "instructions")[i % 4]
        secs.append(_sec("s_%02d" % i, kind, (i * 7) % 100, _words(20 + (i % 5), "t%d_" % i)))
    _write_input(inp, secs, task_id="att_1234567890abcdef")
    r = cb.plan(root, inp, 300, at=AT)
    assert r["written"] is True and len(r["plan"]["sections"]) == 40 and r["plan"]["summary"]["used"] <= 300
    for k in range(4):
        r = cb.adjust(root, r["plan_id"], budget=300 + (k + 1) * 10, at=AT1)
        assert r["written"] is True and r["plan"]["summary"]["used"] <= r["plan"]["total_budget"]
        assert cb.verify(root, r["plan_id"])["state"] == "valid"
    r = cb.adjust(root, r["plan_id"], budget=300, at=AT2)
    assert r["plan"]["summary"]["used"] <= 300 and cb.verify(root, r["plan_id"])["state"] == "valid"
    assert cb.show(root, r["plan_id"])["state"] == "valid"
    assert cb.list_plans(root)["count"] == 1
    elapsed = time.perf_counter() - start
    perf_results.append(perf_gate.check_samples("v7_58_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # LF/UTF-8/no BOM hygiene for every new file (without any post-conversion)
    new_files = [MODULE, CMD_MODULE, TEST_FILE]
    new_files += sorted(SCHEMA_ROOT.glob("*.json"))
    new_files += sorted(p for p in FX.rglob("*") if p.is_file())
    assert len(new_files) >= 15
    for p in new_files:
        raw = p.read_bytes()
        assert not raw.startswith(BOM), p
        assert b"\r\n" not in raw, "%s contains CRLF" % p
        raw.decode("utf-8")
    # V7-57 regression smoke: its fixture store still verifies valid and error code registry still loads
    mem = pm.verify(REPO / "app" / "fixtures" / "project_memory" / "root")
    assert mem["state"] == "valid" and mem["valid"] is True
    assert all(c in CODES for c in ("NF-PMEM-001", "NF-RTY-001", "NF-ACL-001", "NF-CLB-001")) and len(CODES) >= 1703
    # exactly 14 tests in this file
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests
    assert sum(1 for _ in TEST_FILE.read_text(encoding="utf-8").splitlines()) > 300
    perf_gate.enforce(perf_results)
