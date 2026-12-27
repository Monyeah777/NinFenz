"""V7-59 多 provider 对照试跑（nf-provider-trial/1）e2e（14 道）。

T01 8 份 closed schema / 夹具摘要复算 / 6 错误码 / 6 子命令 help / docs §121 / plan §10 / 纯 Python AST / 恰好 14 道；
T02 record 同任务同输入两个 provider（done 文本/结构）、确定性 id/digest、canonical LF 落盘、幂等、show/list；
T03 非法草稿/重复 provider/重复 trial/缺 output|error/成本不一致/同 id 内容冲突 均零写且错误码明确；
T04 compare 并排 columns/rows：provider 列、输出或摘要、长度、状态、成本表，全部 trial 保留，只读；
T05 不评分不排名无最优：scoring/ranking=false、无 score/rank/best/winner 键、不自动选、comparison_digest 确定；
T06 来源清楚：provider{id,name,model?,version?}、source_ref 工件路径、sha256/bytes、工件内容==内嵌 trial、trial digest；
T07 事实 diff：逐对 fields、text_diff（difflib opcodes）、structure_changed/status_changed/text_changed、rows all_equal；
T08 成本照记：每 trial tokens/amount/currency、total_tokens=in+out、summary 按 provider/总成本、unpriced 如实、非法成本拒绝；
T09 failed 也记已花成本 + error（无 output）；compare 列/成本表/summary/human 含 failed 成本；
T10 summary 复算/按 provider 与总成本/show/list/human 可回看；
T11 choose 人工闸：缺 confirm/具名人类 by/非空 reason/机器身份 → 005 零写；failed 不可选；未知 trial/坏 at → 001；槽位不匹配/无候选集合/坏 V7-17 → 005/004 零写；
T12 choose → 真实 V7-17 slot-candidate-set：新增 ai_task 候选 provenance=provider-trial:<id>:<trial>+trial.digest，baseline 候选与全部 trial 保留，不调用 V7-17 select，V7-17 verify 通过；自动发现唯一同槽位集合也可；
T13 重复同 trial 幂等零写；choose 第二个 trial 追加候选保留旧的；再选第一个只追加 receipt 候选不变；--expect-digest/--expect-set-digest stale 004 零写；同 provenance 冲突 006 零写；
T14 tamper→invalid(003)、来源/候选区漂移→stale(004)、坏 JSON(002)、list 不静默跳过、CLI 信封/human/--root、性能<20s、LF 无 BOM、V7-58/V7-17 回归。纯 Python，不调用 provider/LLM，未接 MCP/Studio。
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
from nf_app import provider_trial as pt  # noqa: E402
from nf_app import slot_candidates as sc  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "provider_trial"
ROOT_FX = FX / "root"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
DRAFT_FX = json.loads((FX / "draft.json").read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "provider_trial"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-59_MULTI_PROVIDER_TRIAL_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "provider_trial.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "provider_trial_cmd.py"
TEST_FILE = Path(__file__).resolve()
RID = EX["record_id"]
SETID = EX["candidate_set"]["id"]
AT = "2026-12-19T06:10:00Z"
AT2 = "2026-12-19T06:11:00Z"
AT3 = "2026-12-19T06:12:00Z"
AT4 = "2026-12-19T06:13:00Z"
AT5 = "2026-12-19T06:14:00Z"
TA = "tr_provider_a"
TB = "tr_provider_b"
TC = "tr_provider_c"
HEX_RE = __import__("re").compile(r"^[0-9a-f]{64}$")
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
PRT_CODES = ["NF-PTV-%03d" % i for i in range(1, 7)]
FORBIDDEN_IMPORT = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib", "openai", "anthropic", "ctypes"}
SUBS = ["record", "show", "list", "compare", "choose", "verify"]
BOM = b"\xef\xbb\xbf"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
TITLES = {
    "doc": "nf-provider-trial/1", "draft": "nf-provider-trial-draft/1", "operation": "nf-provider-trial-operation/1",
    "choose": "nf-provider-trial-choose/1", "verify": "nf-provider-trial-verify/1", "show": "nf-provider-trial-show/1",
    "compare": "nf-provider-trial-compare/1", "list": "nf-provider-trial-list/1",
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
        base = ["provider-trial"] if human else ["--json", "provider-trial"]
        return _run_argv(base + list(args) + ["--root", str(root)])
    if human:
        return _run_argv(["provider-trial", "--root", str(root)] + list(args))
    return _run_argv(["--json", "provider-trial", "--root", str(root)] + list(args))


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
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / pt.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))
    assert not errs, (key, [(list(e.absolute_path), e.message[:200]) for e in errs[:5]])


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
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _doc_path(root: Path, rid: str = RID) -> Path:
    return root / "provider-trials" / (rid + ".json")


def _set_path(root: Path, sid: str = SETID) -> Path:
    return root / "slot-candidate-sets" / (sid + ".json")


def _draft() -> dict:
    return copy.deepcopy(DRAFT_FX)


def _minimal_draft(task_id: str = "att_0123456789abcdef", slot_id: str = "outline", input_digest: str | None = None) -> dict:
    return {
        "schema": "nf-provider-trial-draft/1",
        "task_id": task_id, "slot_id": slot_id,
        "input_digest": input_digest or ("ab" * 32),
        "trials": [
            {"id": "tr_a", "provider": {"id": "provider-a", "name": "Provider A", "model": "model-a"},
             "status": "done", "output": {"text": "Provider A 的第一行\n第二行输出"},
             "cost": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120, "amount_micro": 300, "currency": "USD"}},
            {"id": "tr_b", "provider": {"id": "provider-b", "name": "Provider B", "model": "model-b"},
             "status": "done", "output": {"structure": {"title": "B", "points": ["x", "y"]}},
             "cost": {"input_tokens": 80, "output_tokens": 10, "total_tokens": 90, "amount_micro": 150, "currency": "USD"}},
        ],
    }


def _choose(root: Path, trial: str = TA, **kw) -> dict:
    opts = dict(set_id=SETID, confirm=True, by="alice", reason="人工核对后显式选入候选", at=AT,
                expect_digest=None, expect_set_digest=None)
    opts.update(kw)
    return pt.choose(root, RID, trial, **opts)


def _rehash(doc: dict) -> dict:
    d = copy.deepcopy(doc)
    d["trial_digest"] = digest({k: v for k, v in d.items() if k != "trial_digest"})
    return d


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_codes_help_docs_ast() -> None:
    assert set(pt.SCHEMA_FILES) == set(TITLES)
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 8
    for key, title in TITLES.items():
        path = SCHEMA_ROOT / pt.SCHEMA_FILES[key]
        raw = path.read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, path
        doc = json.loads(raw.decode("utf-8"))
        assert doc["$schema"] == DRAFT and doc["title"] == title, key
        assert doc["type"] == "object" and doc["additionalProperties"] is False, key
        assert doc.get("required"), key
        Draft202012Validator.check_schema(doc)
    main = json.loads((SCHEMA_ROOT / pt.SCHEMA_FILES["doc"]).read_text(encoding="utf-8"))
    for k in ("schema", "id", "task_id", "slot_id", "input_digest", "trials", "scoring", "ranking", "chosen_trial_id", "history", "summary", "trial_digest"):
        assert k in main["properties"], k
    assert main["properties"]["scoring"] == {"const": False} and main["properties"]["ranking"] == {"const": False}
    for k in ("id", "provider", "status", "output", "error", "cost", "source_ref", "source_digest", "source_bytes", "started_at", "duration_ms", "digest"):
        assert k in main["$defs"]["trial"]["properties"], k
    for k in ("id", "name", "model", "version"):
        assert k in main["$defs"]["provider"]["properties"], k
    for k in ("input_tokens", "output_tokens", "total_tokens", "amount_micro", "currency"):
        assert k in main["$defs"]["cost"]["properties"], k
    for name in ("trial", "provider", "cost", "output", "human", "choose_entry", "provider_summary", "total_summary", "summary"):
        assert main["$defs"][name]["additionalProperties"] is False, name
    for code in PRT_CODES:
        assert code in CODES and CODES[code]["severity"] == "error" and CODES[code]["message"] and CODES[code]["fix"], code
    assert [CODES[c]["exit"] for c in PRT_CODES] == [1, 2, 3, 3, 1, 1]
    for sub in SUBS:
        res = _run_argv(["provider-trial", sub, "--help"])
        assert res.returncode == 0 and sub in res.stdout, (sub, res.stderr[:300])
    top = _run_argv(["provider-trial", "--help"])
    assert top.returncode == 0
    for sub in SUBS:
        assert sub in top.stdout, sub
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    assert "## 121. " + chr(96) + "nf provider-trial" + chr(96) in cli_text and "nf-provider-trial/1" in cli_text and "MCP/Studio" in cli_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "test_v7_59_e2e.py" in plan_text and "14 passed" in plan_text, "plan §10 需记录执行结果与 14 passed"
    for mod in (MODULE, CMD_MODULE):
        tree = ast.parse(mod.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            for n in names:
                assert n not in FORBIDDEN_IMPORT, (mod.name, n)
    # fixture root: every file LF/no BOM + sha256/bytes match examples; draft/record/set schema & summaries
    disk = {p.relative_to(ROOT_FX).as_posix(): p for p in sorted(ROOT_FX.rglob("*")) if p.is_file()}
    assert set(EX["files"]) == set(disk), set(EX["files"]) ^ set(disk)
    for rel, meta in EX["files"].items():
        raw = disk[rel].read_bytes()
        assert hashlib.sha256(raw).hexdigest() == meta["sha256"] and len(raw) == meta["bytes"], rel
        assert not raw.startswith(BOM) and b"\r\n" not in raw, rel
        raw.decode("utf-8")
    draft_raw = (FX / "draft.json").read_bytes()
    assert sha256_hex(draft_raw) == EX["draft"]["sha256"] and len(draft_raw) == EX["draft"]["bytes"]
    assert not draft_raw.startswith(BOM) and b"\r\n" not in draft_raw
    _validate("draft", json.loads(draft_raw.decode("utf-8")))
    doc = _read(_doc_path(ROOT_FX))
    _validate("doc", doc)
    assert doc["id"] == RID and doc["trial_digest"] == EX["trial_digest"] and doc["summary"] == EX["summary"]
    assert doc["chosen_trial_id"] is None and doc["history"] == []
    assert [t["id"] for t in doc["trials"]] == EX["trial_order"]
    for t in doc["trials"]:
        meta = EX["trials"][t["id"]]
        for k in ("status", "digest", "source_ref", "source_digest", "source_bytes", "cost"):
            assert t[k] == meta[k], (t["id"], k)
        assert t["provider"]["id"] == meta["provider_id"] and t["provider"]["name"] == meta["provider_name"]
        assert t["provider"].get("model") == meta["model"]
    sd = _read(_set_path(ROOT_FX))
    assert sd["id"] == SETID and sd["set_digest"] == EX["candidate_set"]["set_digest"]
    assert [c["id"] for c in sd["candidates"]] == EX["candidate_set"]["candidate_ids"]
    assert sd["candidates"][0]["source"]["kind"] == "asset" and sd["candidates"][1]["source"]["kind"] == "manual"
    srep = sc.verify_set_doc(ROOT_FX, sd)
    assert srep["verified"] is True and srep["issues"] == []
    for tid, meta in EX["expected_choices"].items():
        cand = pt._candidate_for(RID, next(t for t in doc["trials"] if t["id"] == tid))
        assert cand["id"] == meta["candidate_id"] and digest(cand) == meta["candidate_digest"]
        assert cand["source"] == meta["source"] == {"kind": "ai_task", "ref": "provider-trial:%s:%s" % (RID, tid), "digest": EX["trials"][tid]["digest"]}
        assert sorted(cand["value"].keys()) == meta["value_keys"]
    rep = pt.verify(ROOT_FX, RID)
    assert rep["state"] == "valid" and rep["valid"] is True and rep["stale"] is False and rep["issues"] == []
    _validate("verify", rep)
    cmp = pt.compare(ROOT_FX, RID)
    _validate("compare", cmp)
    show = pt.show(ROOT_FX, RID)
    _validate("show", show)
    listing = pt.list_records(ROOT_FX)
    _validate("list", listing)
    assert listing["count"] == 1 and listing["invalid_count"] == 0
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests


# --------------------------------------------------------------------------- T02
def test_t02_record_two_providers_deterministic_idempotent_show_list(tmp_path: Path) -> None:
    root = tmp_path / "fresh"
    draft = _minimal_draft()
    res = pt.record(root, draft)
    _validate("operation", res)
    doc = res["doc"]
    _validate("doc", doc)
    assert res["written"] is True and res["already"] is False and res["changed"] is True and res["action"] == "record"
    assert doc["schema"] == "nf-provider-trial/1" and doc["id"] == pt.trial_record_id(draft["task_id"], draft["slot_id"], draft["input_digest"])
    assert doc["id"].startswith("prt_") and len(doc["id"]) == 20
    assert res["path"] == "provider-trials/" + doc["id"] + ".json"
    assert doc["task_id"] == "att_0123456789abcdef" and doc["slot_id"] == "outline" and doc["input_digest"] == "ab" * 32
    assert doc["scoring"] is False and doc["ranking"] is False and doc["chosen_trial_id"] is None and doc["history"] == []
    assert [t["id"] for t in doc["trials"]] == ["tr_a", "tr_b"]
    assert [t["provider"]["id"] for t in doc["trials"]] == ["provider-a", "provider-b"]
    assert res["id"] == doc["id"] and res["trial_digest"] == doc["trial_digest"]
    raw = _doc_path(root, doc["id"]).read_bytes()
    assert raw == canonical_bytes(doc) and not raw.startswith(BOM) and b"\r\n" not in raw
    assert digest({k: v for k, v in doc.items() if k != "trial_digest"}) == doc["trial_digest"]
    for t in doc["trials"]:
        assert t["digest"] == digest({k: v for k, v in t.items() if k != "digest"})
        assert HEX_RE.fullmatch(t["digest"]) and HEX_RE.fullmatch(t["source_digest"])
    # idempotent re-record: zero write, same doc
    tree1 = _tree(root)
    res2 = pt.record(root, copy.deepcopy(draft))
    assert res2["written"] is False and res2["already"] is True and res2["changed"] is False
    assert res2["doc"] == doc and res2["trial_digest"] == doc["trial_digest"]
    assert _tree(root) == tree1
    # second different input_digest -> different prt id, own files, both list/show
    draft2 = _minimal_draft(input_digest="cd" * 32)
    res3 = pt.record(root, draft2)
    assert res3["written"] is True and res3["id"] != doc["id"]
    listing = pt.list_records(root)
    _validate("list", listing)
    assert listing["count"] == 2 and listing["invalid_count"] == 0
    assert {r["id"] for r in listing["records"]} == {doc["id"], res3["id"]}
    assert all(r["state"] == "valid" and r["valid"] is True for r in listing["records"])
    show = pt.show(root, res3["id"])
    _validate("show", show)
    assert show["state"] == "valid" and show["doc"] == res3["doc"]
    assert show["comparison"]["trial_count"] == 2 and show["human"].startswith("compare ")
    rep = pt.verify(root, doc["id"])
    _validate("verify", rep)
    assert rep["state"] == "valid" and rep["summary"]["trial_count"] == 2 and rep["summary"]["done_count"] == 2
    _raises("NF-PTV-002", lambda: pt.verify(root, "prt_" + "0" * 16))


# --------------------------------------------------------------------------- T03
def test_t03_invalid_drafts_and_conflicts_zero_write(tmp_path: Path) -> None:
    def bad(mutator, code: str = "NF-PTV-001") -> None:
        d = _draft()
        mutator(d)
        fresh = tmp_path / ("bad_" + str(abs(hash(code + repr(mutator.__name__)))) + "_" + str(time.perf_counter_ns()))
        before = _tree(fresh)
        _raises(code, lambda: pt.record(fresh, d))
        assert _tree(fresh) == before and not (fresh / "provider-trials").exists()

    bad(lambda d: d.__setitem__("trials", d["trials"][:1]))

    def dup_provider(d):
        d["trials"][1]["provider"] = copy.deepcopy(d["trials"][0]["provider"])
    bad(dup_provider, "NF-PTV-006")

    def dup_trial(d):
        d["trials"][1]["id"] = d["trials"][0]["id"]
    bad(dup_trial, "NF-PTV-006")
    bad(lambda d: d["trials"][0].pop("output"))
    bad(lambda d: d["trials"][0].__setitem__("error", "should not be here"))
    bad(lambda d: d["trials"][2].pop("error"))
    bad(lambda d: d["trials"][2].__setitem__("output", {"text": "failed 不应有 output"}))
    bad(lambda d: d["trials"][0].__setitem__("output", {}))
    bad(lambda d: d["trials"][0]["output"].__setitem__("text", ""))
    bad(lambda d: d["trials"][0]["output"].__setitem__("structure", "not-struct"))
    bad(lambda d: d["trials"][0].__setitem__("unknown_field", 1))
    bad(lambda d: d.__setitem__("unknown_top", 1))
    bad(lambda d: d["trials"][0]["cost"].__setitem__("total_tokens", 999))
    bad(lambda d: d["trials"][0]["cost"].__setitem__("input_tokens", -1))
    bad(lambda d: d["trials"][0]["cost"].__setitem__("input_tokens", 1.5))
    bad(lambda d: d["trials"][0]["cost"].__setitem__("currency", "usd"))
    bad(lambda d: d["trials"][0]["cost"].pop("currency"))
    bad(lambda d: d["trials"][1]["cost"].__setitem__("currency", "EUR"))
    bad(lambda d: d.__setitem__("task_id", "att_short"))
    bad(lambda d: d.__setitem__("slot_id", "Bad Slot!"))
    bad(lambda d: d.__setitem__("input_digest", "zz" * 32))
    bad(lambda d: d["trials"][0]["provider"].__setitem__("id", "Provider A"))
    bad(lambda d: d["trials"][0].__setitem__("status", "maybe"))
    # same prt id exists with different trials content -> 006 conflict, zero write
    root = tmp_path / "conflict"
    res = pt.record(root, _draft())
    _validate("operation", res)
    tree1 = _tree(root)
    d = _draft()
    d["trials"][0]["output"]["text"] = "被改写的另一份 trials 内容"
    _raises("NF-PTV-006", lambda: pt.record(root, d))
    assert _tree(root) == tree1
    d2 = _draft()
    d2["trials"][0]["cost"]["amount_micro"] = 9999
    _raises("NF-PTV-006", lambda: pt.record(root, d2))
    assert _tree(root) == tree1
    # original still valid & idempotent after conflict attempts
    assert pt.verify(root, RID)["state"] == "valid"
    again = pt.record(root, _draft())
    assert again["already"] is True and again["written"] is False and _tree(root) == tree1


# --------------------------------------------------------------------------- T04
def test_t04_compare_columns_rows_lengths_status_cost_table(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    tree0 = _tree(root)
    cmp = pt.compare(root, RID)
    _validate("compare", cmp)
    assert _tree(root) == tree0, "compare 必须只读零写"
    assert cmp["schema"] == "nf-provider-trial-compare/1" and cmp["id"] == RID and cmp["state"] == "valid"
    assert cmp["task_id"] == EX["task_id"] and cmp["slot_id"] == "cards" and cmp["input_digest"] == EX["input_digest"]
    assert cmp["trial_count"] == 3 and [c["trial_id"] for c in cmp["columns"]] == [TA, TB, TC]
    cols = {c["trial_id"]: c for c in cmp["columns"]}
    a, b, c = cols[TA], cols[TB], cols[TC]
    assert (a["provider_id"], a["provider_name"], a["model"], a["version"]) == ("provider-a", "Provider Alpha", "alpha-pro", "2026-12")
    assert a["status"] == "done" and a["output_kind"] == "text" and a["structure"] is None and a["error"] is None
    assert a["text"] == DRAFT_FX["trials"][0]["output"]["text"]
    assert a["text_chars"] == len(a["text"]) and a["text_bytes"] == len(a["text"].encode("utf-8")) and a["text_lines"] == 3
    assert a["summary"] == a["text"].replace("\n", " ")[:120] or a["summary"].endswith("…")
    assert b["status"] == "done" and b["output_kind"] == "text+structure" and b["structure"] == DRAFT_FX["trials"][1]["output"]["structure"]
    assert b["structure_fields"] == 3 and b["text_chars"] == len(b["text"])
    assert c["status"] == "failed" and c["output_kind"] == "none" and c["text"] is None and c["structure"] is None
    assert c["text_chars"] is None and c["text_bytes"] is None and c["text_lines"] is None and c["structure_fields"] is None
    assert "timeout" in c["error"] and "fixture" in c["error"]
    for col in cmp["columns"]:
        assert col["text"] is None or isinstance(col["text"], str)
        assert col["cost"]["total_tokens"] == col["cost"]["input_tokens"] + col["cost"]["output_tokens"]
    # rows: aligned fact table, one value per provider column
    assert cmp["row_count"] == len(cmp["rows"]) == 13
    rows = {r["field"]: r for r in cmp["rows"]}
    assert rows["provider"]["values"] == ["provider-a/Provider Alpha", "provider-b/Provider Beta", "provider-c/Provider Gamma"]
    assert rows["status"]["values"] == ["done", "done", "failed"] and rows["status"]["all_equal"] is False
    assert rows["text_chars"]["values"] == [a["text_chars"], b["text_chars"], None]
    assert rows["structure_fields"]["values"] == [None, 3, None]
    assert rows["input_tokens"]["values"] == [1200, 900, 640]
    assert rows["output_tokens"]["values"] == [300, 220, 80]
    assert rows["total_tokens"]["values"] == [1500, 1120, 720]
    assert rows["amount_micro"]["values"] == [3600, 1800, 500]
    assert rows["currency"]["values"] == ["USD", "USD", "USD"] and rows["currency"]["all_equal"] is True
    assert rows["version"]["values"] == ["2026-12", None, None]
    assert rows["model"]["all_equal"] is False
    # cost table includes every trial incl failed with spent cost
    assert cmp["cost_table"] == [
        {"trial_id": TA, "provider_id": "provider-a", "provider_name": "Provider Alpha", "model": "alpha-pro", "status": "done",
         "input_tokens": 1200, "output_tokens": 300, "total_tokens": 1500, "amount_micro": 3600, "currency": "USD", "priced": True},
        {"trial_id": TB, "provider_id": "provider-b", "provider_name": "Provider Beta", "model": "beta-lite", "status": "done",
         "input_tokens": 900, "output_tokens": 220, "total_tokens": 1120, "amount_micro": 1800, "currency": "USD", "priced": True},
        {"trial_id": TC, "provider_id": "provider-c", "provider_name": "Provider Gamma", "model": "gamma-mini", "status": "failed",
         "input_tokens": 640, "output_tokens": 80, "total_tokens": 720, "amount_micro": 500, "currency": "USD", "priced": True},
    ]
    assert cmp["status_counts"] == {"done": 2, "failed": 1, "total": 3}
    assert cmp["chosen_trial_id"] is None
    # human 并排 view carries columns/provider outputs/lengths/status/costs
    human = pt.render_compare(cmp)
    for needle in ("并排事实", "不评分", "不排名", "不自动选优", "Provider Alpha", "Provider Beta", "Provider Gamma",
                   "tr_provider_a", "tr_provider_b", "tr_provider_c", "status=done", "status=failed", "text_chars", "amount_micro=5900 USD", "error:"):
        assert needle in human, needle
    assert "季度复盘" in human


# --------------------------------------------------------------------------- T05
def test_t05_no_scoring_ranking_best_all_trials_kept(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    tree0 = _tree(root)
    cmp = pt.compare(root, RID)
    _validate("compare", cmp)
    assert cmp["scoring"] is False and cmp["ranking"] is False
    doc = _read(_doc_path(root))
    assert doc["scoring"] is False and doc["ranking"] is False
    forbidden = {"score", "scores", "scored", "rank", "ranks", "ranked", "ranking_score", "best", "best_trial", "best_trial_id", "winner", "winner_id", "rating", "points", "grade"}

    def walk_keys(obj, where: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                assert k not in forbidden, (where, k)
                if k not in ("scoring", "ranking"):
                    kl = k.lower()
                    assert "score" not in kl and "rank" not in kl and "best" not in kl and "winner" not in kl, (where, k)
                walk_keys(v, where + "." + k)
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk_keys(v, where + "[%d]" % i)

    walk_keys(cmp, "compare")
    walk_keys(doc, "doc")
    assert cmp["chosen_trial_id"] is None and doc["chosen_trial_id"] is None and doc["history"] == []
    # compare does not pick any trial/winner and keeps all three columns in original order
    assert [col["trial_id"] for col in cmp["columns"]] == [TA, TB, TC]
    assert cmp["trial_count"] == 3 and len(cmp["cost_table"]) == 3 and len(cmp["differences"]) == 3
    # modifying a flag in compare is rejected by closed schema (const false)
    bad = copy.deepcopy(cmp)
    bad["scoring"] = True
    assert list(_v("compare").iter_errors(bad)), "compare schema 必须锁定 scoring=false"
    bad2 = copy.deepcopy(doc)
    bad2["ranking"] = True
    bad2 = _rehash(bad2)
    assert list(_v("doc").iter_errors(bad2)), "doc schema 必须锁定 ranking=false"
    # read-only, deterministic
    assert _tree(root) == tree0
    cmp2 = pt.compare(root, RID)
    assert cmp2 == cmp and cmp2["comparison_digest"] == cmp["comparison_digest"]
    assert digest({k: v for k, v in cmp.items() if k != "comparison_digest"}) == cmp["comparison_digest"]
    sh = pt.show(root, RID)
    assert sh["chosen_trial_id"] is None and sh["comparison"]["chosen_trial_id"] is None
    assert "并排看" in sh["human"] or "并排事实" in sh["human"]


# --------------------------------------------------------------------------- T06
def test_t06_provenance_sources_digests_provider_fields(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    doc = _read(_doc_path(root))
    _validate("doc", doc)
    src_dir = root / "provider-trials" / "sources" / RID
    assert src_dir.is_dir()
    assert sorted(p.name for p in src_dir.glob("*.json")) == ["tr_provider_a.json", "tr_provider_b.json", "tr_provider_c.json"]
    assert [t["id"] for t in doc["trials"]] == [TA, TB, TC]
    for t in doc["trials"]:
        assert set(t["provider"]) >= {"id", "name"} and t["provider"]["name"]
        assert t["provider"]["id"] == t["provider"]["id"].lower()
        assert t["source_ref"] == "provider-trials/sources/%s/%s.json" % (RID, t["id"])
        sp = root / t["source_ref"]
        raw = sp.read_bytes()
        assert raw == canonical_bytes(json.loads(raw.decode("utf-8")))
        assert sha256_hex(raw) == t["source_digest"] and len(raw) == t["source_bytes"]
        assert digest({k: v for k, v in t.items() if k != "digest"}) == t["digest"]
        assert json.loads(raw.decode("utf-8")) == pt._raw_from_trial(t)
    ta = doc["trials"][0]
    tb = doc["trials"][1]
    tc = doc["trials"][2]
    assert ta["provider"] == {"id": "provider-a", "name": "Provider Alpha", "model": "alpha-pro", "version": "2026-12"}
    assert tb["provider"] == {"id": "provider-b", "name": "Provider Beta", "model": "beta-lite"}
    assert tc["provider"] == {"id": "provider-c", "name": "Provider Gamma", "model": "gamma-mini"}
    assert ta["status"] == "done" and ta["output"]["text"] == DRAFT_FX["trials"][0]["output"]["text"]
    assert tb["status"] == "done" and tb["output"]["structure"] == DRAFT_FX["trials"][1]["output"]["structure"] and tb["output"]["text"]
    assert tc["status"] == "failed" and tc["error"] == DRAFT_FX["trials"][2]["error"] and "output" not in tc
    assert ta.get("started_at") == "2026-12-19T06:01:00Z" and ta.get("duration_ms") == 1800
    assert tb["cost"] == {"input_tokens": 900, "output_tokens": 220, "total_tokens": 1120, "amount_micro": 1800, "currency": "USD"}
    cmp = pt.compare(root, RID)
    for col in cmp["columns"]:
        t = next(x for x in doc["trials"] if x["id"] == col["trial_id"])
        assert col["source_ref"] == t["source_ref"] and col["source_digest"] == t["source_digest"] and col["digest"] == t["digest"]
        assert col["provider_name"] == t["provider"]["name"] and col["provider_id"] == t["provider"]["id"]
    rep = pt.verify(root, RID)
    assert rep["checks"]["sources"] is True and rep["checks"]["trials"] is True and rep["checks"]["id"] is True
    assert rep["trial_path"] == "provider-trials/%s.json" % RID and rep["trial_digest"] == doc["trial_digest"]
    # digest of fixture in examples equals final LF disk bytes of sources/trials
    for tid, meta in EX["trials"].items():
        raw = (root / meta["source_ref"]).read_bytes()
        assert sha256_hex(raw) == meta["source_digest"] and len(raw) == meta["source_bytes"]


# --------------------------------------------------------------------------- T07
def test_t07_diff_fields_text_opcodes_structure_status(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    cmp = pt.compare(root, RID)
    assert cmp["pair_count"] == 3 and len(cmp["differences"]) == 3
    pairs = {(p["left"], p["right"]): p for p in cmp["differences"]}
    assert set(pairs) == {(TA, TB), (TA, TC), (TB, TC)}
    ab = pairs[(TA, TB)]
    paths = {f["path"] for f in ab["fields"]}
    assert ab["status_changed"] is False and ab["text_changed"] is True and ab["structure_changed"] is True
    assert {"provider_id", "provider_name", "model", "version", "structure_fields", "text_chars", "text_bytes", "text_lines",
            "input_tokens", "output_tokens", "total_tokens", "amount_micro"} <= paths
    assert ab["field_count"] == len(ab["fields"])
    amt = next(f for f in ab["fields"] if f["path"] == "amount_micro")
    assert amt["old"] == 3600 and amt["new"] == 1800
    assert ab["text_diff"] and any(op["op"] != "equal" for op in ab["text_diff"])
    old_lines = [ln for op in ab["text_diff"] for ln in op["old_lines"]]
    new_lines = [ln for op in ab["text_diff"] for ln in op["new_lines"]]
    assert "卡片标题：季度复盘" in old_lines and "卡片标题：季度复盘" in new_lines
    assert any("直营渠道清单已在周三前确认" in ln for ln in old_lines)
    assert any("周三前确认渠道清单" in ln for ln in new_lines)
    for op in ab["text_diff"]:
        assert op["op"] in ("equal", "replace", "delete", "insert") and isinstance(op["old_lines"], list) and isinstance(op["new_lines"], list)
    ac = pairs[(TA, TC)]
    assert ac["status_changed"] is True and ac["text_changed"] is True and ac["structure_changed"] is False
    acpaths = {f["path"] for f in ac["fields"]}
    assert {"status", "error", "input_tokens", "output_tokens", "amount_micro"} <= acpaths
    assert any(op["op"] == "delete" and any("直营渠道清单" in ln for ln in op["old_lines"]) and op["new_lines"] == [] for op in ac["text_diff"])
    assert ac["structure_changed"] is False
    bc = pairs[(TB, TC)]
    assert bc["status_changed"] is True and bc["structure_changed"] is True and bc["text_changed"] is True
    # rows all_equal agrees with agreement_fields; status differs so not all equal
    assert cmp["agreement_fields"] == [r["field"] for r in cmp["rows"] if r["all_equal"]]
    assert "currency" in cmp["agreement_fields"] and "status" not in cmp["agreement_fields"]
    assert "provider" not in cmp["agreement_fields"] and "model" not in cmp["agreement_fields"]
    # identical outputs -> no diff fields/text ops (same-provider not allowed, so compare two identical done providers in a fresh record)
    d = _minimal_draft()
    d["trials"][1]["output"] = {"text": d["trials"][0]["output"]["text"]}
    d["trials"][1]["cost"] = copy.deepcopy(d["trials"][0]["cost"])
    root2 = tmp_path / "same"
    res = pt.record(root2, d)
    cmp2 = pt.compare(root2, res["id"])
    assert cmp2["pair_count"] == 1 and cmp2["differences"][0]["fields"] == [
        {"path": "provider_id", "old": "provider-a", "new": "provider-b"},
        {"path": "provider_name", "old": "Provider A", "new": "Provider B"},
        {"path": "model", "old": "model-a", "new": "model-b"},
    ]
    assert [op["op"] for op in cmp2["differences"][0]["text_diff"]] == ["equal"] and cmp2["differences"][0]["text_changed"] is False
    assert cmp2["status_counts"]["done"] == 2
    assert cmp2["row_count"] == 13


# --------------------------------------------------------------------------- T08
def test_t08_costs_tokens_amount_currency_summary_unpriced(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    doc = _read(_doc_path(root))
    s = doc["summary"]
    _validate("doc", doc)
    assert s["trial_count"] == 3 and s["done_count"] == 2 and s["failed_count"] == 1
    assert [p["provider_id"] for p in s["providers"]] == ["provider-a", "provider-b", "provider-c"]
    assert [p["trial_id"] for p in s["providers"]] == [TA, TB, TC]
    assert [p["status"] for p in s["providers"]] == ["done", "done", "failed"]
    assert [p["input_tokens"] for p in s["providers"]] == [1200, 900, 640]
    assert [p["output_tokens"] for p in s["providers"]] == [300, 220, 80]
    assert [p["amount_micro"] for p in s["providers"]] == [3600, 1800, 500]
    assert all(p["currency"] == "USD" for p in s["providers"])
    assert s["providers"][0]["model"] == "alpha-pro" and s["providers"][1]["model"] == "beta-lite"
    tot = s["total"]
    assert tot == {"input_tokens": 2740, "output_tokens": 600, "total_tokens": 3340, "priced_trials": 3, "unpriced_trials": 0,
                   "amount_micro": 5900, "currency": "USD"}
    assert tot["total_tokens"] == tot["input_tokens"] + tot["output_tokens"]
    assert tot["amount_micro"] == sum(p["amount_micro"] for p in s["providers"])
    # unpriced provider: priced count + unpriced count + total known amount only
    d = _minimal_draft()
    d["trials"][1]["cost"].pop("amount_micro")
    d["trials"][1]["cost"].pop("currency")
    r2 = tmp_path / "unpriced"
    res = pt.record(r2, d)
    s2 = res["doc"]["summary"]
    assert s2["total"]["priced_trials"] == 1 and s2["total"]["unpriced_trials"] == 1
    assert s2["total"]["amount_micro"] == 300 and s2["total"]["currency"] == "USD"
    assert "amount_micro" not in s2["providers"][1] and "currency" not in s2["providers"][1]
    assert s2["providers"][1]["input_tokens"] == 80 and s2["providers"][1]["total_tokens"] == 90
    cmp = pt.compare(r2, res["id"])
    _validate("compare", cmp)
    assert [c["priced"] for c in cmp["cost_table"]] == [True, False]
    assert cmp["cost_table"][1]["amount_micro"] is None and cmp["cost_table"][1]["currency"] is None
    assert "unpriced=1" in pt.render_compare(cmp) and "未计" in pt.render_compare(cmp)
    assert cmp["summary"]["total"]["total_tokens"] == 210
    # priced trials with zero amount are still priced
    d2 = _minimal_draft(input_digest="ef" * 32)
    d2["trials"][0]["cost"]["amount_micro"] = 0
    d2["trials"][1]["cost"].pop("amount_micro")
    d2["trials"][1]["cost"].pop("currency")
    r3 = tmp_path / "zero"
    s3 = pt.record(r3, d2)["doc"]["summary"]
    assert s3["total"]["priced_trials"] == 1 and s3["total"]["amount_micro"] == 0 and s3["total"]["currency"] == "USD"
    # all unpriced -> no amount_micro/currency in total
    d3 = _minimal_draft(input_digest="fa" * 32)
    for t in d3["trials"]:
        t["cost"].pop("amount_micro"); t["cost"].pop("currency")
    r4 = tmp_path / "all_unpriced"
    s4 = pt.record(r4, d3)["doc"]["summary"]
    assert "amount_micro" not in s4["total"] and "currency" not in s4["total"]
    assert s4["total"]["priced_trials"] == 0 and s4["total"]["unpriced_trials"] == 2 and s4["total"]["total_tokens"] == 210
    assert pt.verify(r4, pt.trial_record_id(d3["task_id"], d3["slot_id"], d3["input_digest"]))["state"] == "valid"


# --------------------------------------------------------------------------- T09
def test_t09_failed_trial_records_error_and_spent_cost(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    doc = _read(_doc_path(root))
    tc = next(t for t in doc["trials"] if t["id"] == TC)
    assert tc["status"] == "failed" and "timeout" in tc["error"] and "output" not in tc
    assert tc["cost"] == {"input_tokens": 640, "output_tokens": 80, "total_tokens": 720, "amount_micro": 500, "currency": "USD"}
    assert tc["digest"] == digest({k: v for k, v in tc.items() if k != "digest"})
    raw = json.loads((root / tc["source_ref"]).read_text(encoding="utf-8"))
    assert raw["error"] == tc["error"] and raw["cost"] == tc["cost"] and raw["status"] == "failed" and "output" not in raw
    cmp = pt.compare(root, RID)
    col = next(c for c in cmp["columns"] if c["trial_id"] == TC)
    assert col["status"] == "failed" and "timeout" in col["error"] and col["text"] is None and col["output_kind"] == "none"
    assert col["cost"]["input_tokens"] == 640 and col["cost"]["amount_micro"] == 500
    row = next(c for c in cmp["cost_table"] if c["trial_id"] == TC)
    assert row["status"] == "failed" and row["total_tokens"] == 720 and row["amount_micro"] == 500 and row["priced"] is True
    assert cmp["status_counts"] == {"done": 2, "failed": 1, "total": 3}
    tot = cmp["summary"]["total"]
    assert tot["input_tokens"] == 2740 and tot["output_tokens"] == 600 and tot["amount_micro"] == 5900
    assert tot["input_tokens"] == sum(t["cost"]["input_tokens"] for t in doc["trials"])  # includes failed
    assert tot["amount_micro"] == sum(t["cost"]["amount_micro"] for t in doc["trials"])  # includes failed
    assert cmp["summary"]["providers"][2]["status"] == "failed" and cmp["summary"]["providers"][2]["amount_micro"] == 500
    human = pt.render_record(doc) + "\n" + pt.render_compare(cmp)
    assert "含 failed" in human and "amount_micro=5900 USD" in human and "Provider Gamma" in human
    # a failed trial with zero spent cost is still valid and required to carry cost
    d = _minimal_draft(input_digest="0f" * 32)
    d["trials"][1] = {"id": "tr_b", "provider": {"id": "provider-b", "name": "Provider B"}, "status": "failed",
                      "error": "provider 500 before any token", "cost": {"input_tokens": 0, "output_tokens": 0}}
    r2 = tmp_path / "zerofail"
    res = pt.record(r2, d)
    assert res["doc"]["summary"]["failed_count"] == 1 and res["doc"]["summary"]["total"]["unpriced_trials"] == 1 and res["doc"]["summary"]["total"]["priced_trials"] == 1
    assert res["doc"]["summary"]["total"]["total_tokens"] == 120
    bad = _minimal_draft(input_digest="1f" * 32)
    bad["trials"][1]["status"] = "failed"; bad["trials"][1].pop("output"); bad["trials"][1].pop("cost")
    bad["trials"][1]["error"] = "x"
    _raises("NF-PTV-001", lambda: pt.record(tmp_path / "badfail", bad))  # failed 无 cost 仍非法（成本照记）


# --------------------------------------------------------------------------- T10
def test_t10_summary_show_list_human_reviewable(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    doc = _read(_doc_path(root))
    cmp = pt.compare(root, RID)
    assert doc["summary"] == EX["summary"] == cmp["summary"]
    providers = doc["summary"]["providers"]
    assert [(p["provider_id"], p["provider_name"], p["model"], p["trial_id"]) for p in providers] == [
        ("provider-a", "Provider Alpha", "alpha-pro", TA), ("provider-b", "Provider Beta", "beta-lite", TB),
        ("provider-c", "Provider Gamma", "gamma-mini", TC)]
    assert all("amount_micro" in p and "currency" in p for p in providers)
    assert "input_tokens" in providers[0] and "output_tokens" in providers[0] and "total_tokens" in providers[0]
    show = pt.show(root, RID)
    _validate("show", show)
    assert show["state"] == "valid" and show["valid"] is True and show["stale"] is False and show["issues"] == []
    assert show["doc"] == doc and show["comparison"] == cmp and show["summary"] == doc["summary"]
    assert show["trial_digest"] == doc["trial_digest"] and show["chosen_trial_id"] is None and show["history_count"] == 0
    assert show["show_digest"] == digest({k: v for k, v in show.items() if k != "show_digest"})
    assert "总成本（含 failed）" in show["human"] and "tokens in=2740 out=600 total=3340" in show["human"]
    assert "amount_micro=5900 USD" in show["human"]
    for needle in ("Provider Alpha", "Provider Beta", "Provider Gamma", "不评分", "不排名", "不自动选优", "按 provider"):
        assert needle in show["human"], needle
    listing = pt.list_records(root)
    _validate("list", listing)
    assert listing["count"] == 1 and listing["invalid_count"] == 0 and listing["invalid"] == []
    r = listing["records"][0]
    assert r["id"] == RID and r["path"] == "provider-trials/%s.json" % RID and r["state"] == "valid" and r["valid"] is True
    assert r["task_id"] == EX["task_id"] and r["slot_id"] == "cards" and r["input_digest"] == EX["input_digest"]
    assert r["trial_count"] == 3 and r["done_count"] == 2 and r["failed_count"] == 1
    assert r["providers"] == ["provider-a", "provider-b", "provider-c"] and r["trial_digest"] == doc["trial_digest"]
    assert r["chosen_trial_id"] is None and r["history_count"] == 0 and r["error"] is None and r["issues_count"] == 0
    assert listing["list_digest"] == digest({k: v for k, v in listing.items() if k != "list_digest"})
    rh = pt.render_list(listing)
    assert RID in rh and "trials=3(done=2,failed=1)" in rh and "只读零写" in rh
    # empty root list is fine and read-only
    empty = tmp_path / "empty"
    el = pt.list_records(empty)
    assert el["count"] == 0 and el["invalid_count"] == 0 and not empty.exists()


# --------------------------------------------------------------------------- T11
def test_t11_choose_human_gates_and_refusals_zero_write(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    tree0 = _tree(root)
    for kw in ({"confirm": False}, {"confirm": "yes"}, {"by": None}, {"by": ""}, {"by": "gpt-4"}, {"by": "Auto System"},
               {"by": {"id": "bot", "kind": "human", "name": "Auto Agent"}}, {"by": {"id": "alice", "kind": "model", "name": "Alice"}},
               {"reason": None}, {"reason": "   "}, {"reason": "x" * 1001}):
        _raises("NF-PTV-005", lambda kw=kw: _choose(root, **kw))
        assert _tree(root) == tree0, kw
    # invalid trial id / unknown trial / bad at -> 001; failed trial -> 005
    _raises("NF-PTV-001", lambda: _choose(root, trial="not-a-trial"))
    _raises("NF-PTV-001", lambda: _choose(root, trial="tr_does_not_exist"))
    _raises("NF-PTV-001", lambda: _choose(root, at="2026/12/19 06:10"))
    _raises("NF-PTV-005", lambda: _choose(root, trial=TC))
    assert _tree(root) == tree0
    # invalid --set shape / missing --set id -> 001 / 002, zero write
    _raises("NF-PTV-001", lambda: _choose(root, set_id="not-a-set"))
    _raises("NF-PTV-002", lambda: _choose(root, set_id="scs_" + "0" * 16))
    assert _tree(root) == tree0
    # explicit set with a different slot -> 005 zero write
    other = sc.create_set(root, {"slot": {"slot_id": "other", "path": "units.other"},
                                 "candidates": [_read(_set_path(root))["candidates"][0], _read(_set_path(root))["candidates"][1]]},
                          by="bob", at=AT)
    assert other["set_id"] != SETID
    before = _tree(root)
    _raises("NF-PTV-005", lambda: _choose(root, set_id=other["set_id"]))
    assert _tree(root) == before
    # auto-discovery with exactly one matching valid set still works (other set is for other slot)
    ok = _choose(root, trial=TA, set_id=None)
    assert ok["candidate_set_id"] == SETID and ok["written"] is True
    # no matching set at all -> 005 zero write
    r2 = _copy(tmp_path, "noset")
    shutil.rmtree(r2 / "slot-candidate-sets")
    tree2 = _tree(r2)
    _raises("NF-PTV-005", lambda: _choose(r2, set_id=None))
    assert _tree(r2) == tree2
    # tampered V7-17 candidate set -> 004 zero write (trial record unchanged)
    r3 = _copy(tmp_path, "badset")
    sp = _set_path(r3)
    sd = _read(sp)
    sd["candidates"][0]["label"] = "被改的既有候选 label"
    _put(sp, sd)  # set_digest not recomputed -> V7-17 integrity fails
    assert sc._integrity_report(r3, sd)["verified"] is False
    tree3 = _tree(r3)
    e = _raises("NF-PTV-004", lambda: _choose(r3))
    assert e.result and e.result.get("verified") is False
    assert _tree(r3) == tree3
    # failed trial never enters candidate area even when set is fine
    r4 = _copy(tmp_path, "failchoose")
    tree4 = _tree(r4)
    _raises("NF-PTV-005", lambda: _choose(r4, trial=TC))
    assert _tree(r4) == tree4
    assert [c["id"] for c in _read(_set_path(r4))["candidates"]] == EX["candidate_set"]["candidate_ids"]
    assert _read(_doc_path(r4))["chosen_trial_id"] is None and _read(_doc_path(r4))["history"] == []


# --------------------------------------------------------------------------- T12
def test_t12_choose_adds_real_v717_candidate_with_provenance_slot_match(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    before_doc = _read(_doc_path(root))
    before_set = _read(_set_path(root))
    assert len(before_set["candidates"]) == 2 and before_set["selection_status"] == "unselected"
    ch = _choose(root, trial=TA, by={"id": "alice", "kind": "human", "name": "Alice", "role": "owner"})
    _validate("choose", ch)
    assert ch["schema"] == "nf-provider-trial-choose/1" and ch["id"] == RID and ch["trial_id"] == TA
    assert ch["written"] is True and ch["set_written"] is True and ch["trial_written"] is True
    assert ch["already"] is False and ch["changed"] is True and ch["candidate_added"] is True and ch["candidate_already_in_set"] is False
    assert ch["candidate_set_id"] == SETID and ch["candidate_set_path"] == "slot-candidate-sets/%s.json" % SETID
    assert ch["trial_path"] == "provider-trials/%s.json" % RID
    assert ch["candidate_id"] == EX["expected_choices"][TA]["candidate_id"] and ch["candidate_id"].startswith("sc_prt_")
    assert ch["candidate_digest"] == EX["expected_choices"][TA]["candidate_digest"] == digest(ch["candidate"])
    assert ch["set_digest_before"] == before_set["set_digest"] and ch["set_digest_after"] != ch["set_digest_before"]
    # receipt: explicit human by + at + reason, append-only seq 1
    rec = ch["receipt"]
    assert rec["seq"] == 1 and rec["trial_id"] == TA and rec["trial_digest"] == EX["trials"][TA]["digest"]
    assert rec["candidate_id"] == ch["candidate_id"] and rec["candidate_set_id"] == SETID and rec["candidate_digest"] == ch["candidate_digest"]
    assert rec["by"] == {"id": "alice", "kind": "human", "name": "Alice", "role": "owner"}
    assert rec["at"] == AT and rec["reason"] == "人工核对后显式选入候选" and rec["entry_digest"] == digest({k: v for k, v in rec.items() if k != "entry_digest"})
    assert ch["history_count"] == 1 and ch["chosen_trial_id"] == TA and ch["doc_digest"] == ch["doc"]["trial_digest"]
    assert ch["choose_digest"] == digest({k: v for k, v in ch.items() if k != "choose_digest"})
    # trial doc: chosen/receipt updated, all trials/summary unchanged
    doc2 = _read(_doc_path(root))
    assert doc2 == ch["doc"] and doc2["trial_digest"] == digest({k: v for k, v in doc2.items() if k != "trial_digest"})
    assert doc2["trials"] == before_doc["trials"] and doc2["summary"] == before_doc["summary"]
    assert doc2["chosen_trial_id"] == TA and doc2["history"] == [rec] and len(doc2["history"]) == 1
    assert doc2["trial_digest"] != before_doc["trial_digest"]
    _validate("doc", doc2)
    # REAL V7-17 candidate set: integrity passes, baseline candidates untouched, new candidate real and exact
    sd = _read(_set_path(root))
    srep = sc.verify_set_doc(root, sd)
    assert srep["verified"] is True and srep["issues"] == []
    assert sd["id"] == SETID and sd["set_digest"] == ch["set_digest_after"] and sd["set_digest"] == digest({k: v for k, v in sd.items() if k != "set_digest"})
    assert [c["id"] for c in sd["candidates"]] == EX["candidate_set"]["candidate_ids"] + [ch["candidate_id"]]
    assert sd["candidates"][:2] == before_set["candidates"]
    cand = sd["candidates"][2]
    assert cand == ch["candidate"]
    ta = before_doc["trials"][0]
    assert cand["source"] == {"kind": "ai_task", "ref": "provider-trial:%s:%s" % (RID, TA), "digest": ta["digest"]}
    assert cand["source"]["digest"] == digest({k: v for k, v in ta.items() if k != "digest"})
    assert cand["value"]["text"] == ta["output"]["text"] and cand["value"]["output"] == ta["output"]
    assert cand["value"]["status"] == "done" and cand["value"]["trial_id"] == TA
    assert cand["value"]["provider_id"] == "provider-a" and cand["value"]["provider_name"] == "Provider Alpha"
    assert cand["summary"] and len(cand["summary"]) <= 1000 and cand["label"] and len(cand["label"]) <= 160
    assert cand["notes"] and any("provider-trial:%s:%s" % (RID, TA) in n for n in cand["notes"])
    # V7-17 selection state untouched: choose adds candidate only (does not call V7-17 select)
    assert sd["selection_status"] == before_set["selection_status"] == "unselected"
    assert sd["current_selection"] is None and sd["history"] == []
    # trial verify valid and candidate link all true; show/compare surface chosen but still all 3 columns
    rep = pt.verify(root, RID)
    _validate("verify", rep)
    assert rep["state"] == "valid" and rep["issues"] == [] and rep["checks"]["candidates"] is True and rep["checks"]["history"] is True
    assert len(rep["candidate_links"]) == 1
    link = rep["candidate_links"][0]
    assert link == {"history_seq": 1, "trial_id": TA, "candidate_set_id": SETID, "candidate_id": ch["candidate_id"],
                    "set_valid": True, "present": True, "content_ok": True, "source_ok": True, "slot_ok": True}
    show = pt.show(root, RID)
    _validate("show", show)
    assert show["state"] == "valid" and show["chosen_trial_id"] == TA and show["history_count"] == 1
    assert [c["trial_id"] for c in show["comparison"]["columns"]] == [TA, TB, TC]
    assert show["comparison"]["chosen_trial_id"] == TA and len(show["doc"]["trials"]) == 3
    assert "tr_provider_c" in [c["trial_id"] for c in show["comparison"]["columns"]]
    # auto-discovery (no --set): unique matching valid set is found and used
    r2 = _copy(tmp_path, "auto")
    ch2 = _choose(r2, trial=TB, set_id=None, at=AT2)
    assert ch2["candidate_set_id"] == SETID and ch2["candidate_added"] is True and ch2["written"] is True
    assert ch2["receipt"]["by"] == {"id": "alice", "kind": "human", "name": "alice"} and ch2["receipt"]["at"] == AT2
    assert pt.verify(r2, RID)["state"] == "valid" and sc.verify_set_doc(r2, _read(_set_path(r2)))["verified"] is True
    assert [c["id"] for c in _read(_set_path(r2))["candidates"]] == EX["candidate_set"]["candidate_ids"] + [EX["expected_choices"][TB]["candidate_id"]]
    # candidate for trial B (fixture has text+structure) carries both output and top-level text/structure
    cb2 = next(c for c in _read(_set_path(r2))["candidates"] if c["id"] == ch2["candidate_id"])
    assert cb2["value"]["text"] == before_doc["trials"][1]["output"]["text"]
    assert cb2["value"]["structure"] == before_doc["trials"][1]["output"]["structure"]
    # structure-only output: candidate value has structure but no top-level text key
    sd_only = _draft()
    sd_only["input_digest"] = "34" * 32
    sd_only["trials"][0]["output"] = {"structure": {"title": "仅结构输出", "items": [1, 2, 3]}}
    rec2 = pt.record(r2, sd_only)
    ch_s = _choose(r2, trial=TA, at=AT3)
    # choose() targets record RID; use explicit new record id for structure-only choose
    ch_s2 = pt.choose(r2, rec2["id"], TA, set_id=SETID, confirm=True, by="alice", reason="结构输出候选", at=AT4)
    _validate("choose", ch_s2)
    cand_s = next(c for c in _read(_set_path(r2))["candidates"] if c["id"] == ch_s2["candidate_id"])
    assert "text" not in cand_s["value"] and cand_s["value"]["structure"] == {"title": "仅结构输出", "items": [1, 2, 3]}
    assert cand_s["value"]["output"]["structure"] == {"title": "仅结构输出", "items": [1, 2, 3]}
    assert pt.verify(r2, rec2["id"])["state"] == "valid" and pt.verify(r2, RID)["state"] == "valid"
    assert sc.verify_set_doc(r2, _read(_set_path(r2)))["verified"] is True
    assert ch_s["history_count"] == 2


# --------------------------------------------------------------------------- T13
def test_t13_choose_idempotent_repeat_second_stale_conflict(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    ch1 = _choose(root, trial=TA)
    tree1 = _tree(root)
    doc1 = _read(_doc_path(root))
    set1 = _read(_set_path(root))
    # repeat same trial: idempotent, no new receipt/set write, completely zero write
    ch2 = _choose(root, trial=TA, at=AT2, reason="另一个理由，但仍是同一 trial")
    _validate("choose", ch2)
    assert ch2["already"] is True and ch2["written"] is False and ch2["changed"] is False
    assert ch2["set_written"] is False and ch2["trial_written"] is False and ch2["candidate_added"] is False and ch2["candidate_already_in_set"] is True
    assert ch2["history_count"] == 1 and ch2["receipt"] == ch1["receipt"] and ch2["doc"]["trial_digest"] == doc1["trial_digest"]
    assert ch2["set_digest_after"] == set1["set_digest"] == ch2["set_digest_before"]
    assert _tree(root) == tree1
    # choose a second done trial: new candidate appended, old candidate/baselines kept, chosen switches, history 2
    ch3 = _choose(root, trial=TB, at=AT3)
    _validate("choose", ch3)
    assert ch3["written"] is True and ch3["changed"] is True and ch3["candidate_added"] is True and ch3["trial_written"] is True and ch3["set_written"] is True
    assert ch3["history_count"] == 2 and ch3["chosen_trial_id"] == TB and ch3["receipt"]["seq"] == 2
    assert ch3["candidate_id"] == EX["expected_choices"][TB]["candidate_id"]
    sd = _read(_set_path(root))
    assert [c["id"] for c in sd["candidates"]] == EX["candidate_set"]["candidate_ids"] + [ch1["candidate_id"], ch3["candidate_id"]]
    assert sd["candidates"][:3] == set1["candidates"]
    doc3 = _read(_doc_path(root))
    assert [h["trial_id"] for h in doc3["history"]] == [TA, TB] and len(doc3["trials"]) == 3
    assert doc3["chosen_trial_id"] == TB and pt.verify(root, RID)["state"] == "valid"
    assert sc.verify_set_doc(root, sd)["verified"] is True and sd["selection_status"] == "unselected" and sd["history"] == []
    # re-choose first trial: receipt appended (chosen switches back), candidate already exists -> set untouched
    tree3 = _tree(root)
    ch4 = _choose(root, trial=TA, at=AT4)
    _validate("choose", ch4)
    assert ch4["changed"] is True and ch4["trial_written"] is True and ch4["set_written"] is False and ch4["candidate_added"] is False
    assert ch4["candidate_already_in_set"] is True and ch4["written"] is True and ch4["already"] is False
    assert ch4["set_digest_before"] == ch4["set_digest_after"] == ch3["set_digest_after"]
    assert ch4["history_count"] == 3 and ch4["receipt"]["seq"] == 3 and ch4["chosen_trial_id"] == TA
    assert _read(_set_path(root)) == sd  # V7-17 set byte-identical
    doc4 = _read(_doc_path(root))
    assert [h["trial_id"] for h in doc4["history"]] == [TA, TB, TA] and doc4["chosen_trial_id"] == TA
    assert pt.verify(root, RID)["state"] == "valid" and sc.verify_set_doc(root, _read(_set_path(root)))["verified"] is True
    # repeat again: already, zero write
    tree4 = _tree(root)
    ch5 = _choose(root, trial=TA, at=AT5)
    assert ch5["already"] is True and ch5["written"] is False and ch5["history_count"] == 3 and _tree(root) == tree4
    # stale preconditions: expect-digest / expect-set-digest wrong -> 004 zero write
    _raises("NF-PTV-004", lambda: _choose(root, trial=TB, expect_digest="0" * 64))
    assert _tree(root) == tree4
    _raises("NF-PTV-004", lambda: _choose(root, trial=TB, expect_set_digest="0" * 64))
    assert _tree(root) == tree4
    # current trial_digest + set_digest preconditions pass and choose works
    ch6 = _choose(root, trial=TB, at=AT5, expect_digest=doc4["trial_digest"], expect_set_digest=sd["set_digest"])
    assert ch6["written"] is True and ch6["history_count"] == 4 and ch6["chosen_trial_id"] == TB and ch6["candidate_added"] is False
    assert pt.verify(root, RID)["state"] == "valid"
    # provenance conflict: another candidate with different id already points at same provider-trial ref -> 006 zero write
    r2 = _copy(tmp_path, "dup")
    sd2 = _read(_set_path(r2))
    ta = _read(_doc_path(r2))["trials"][0]
    fake = {"id": "sc_dup_provider_a", "label": "重复 provenance 候选", "source": {"kind": "ai_task", "ref": "provider-trial:%s:%s" % (RID, TA), "digest": ta["digest"]},
            "value": {"text": "duplicate ref"}, "summary": "same ref different id"}
    add = sc.add_candidates(r2, SETID, [fake])
    assert add["added_ids"] == ["sc_dup_provider_a"] and sc.verify_set_doc(r2, add["set"])["verified"] is True
    tree_dup = _tree(r2)
    _raises("NF-PTV-006", lambda: _choose(r2, trial=TA))
    assert _tree(r2) == tree_dup and _read(_doc_path(r2))["chosen_trial_id"] is None and _read(_doc_path(r2))["history"] == []


# --------------------------------------------------------------------------- T14
def test_t14_tamper_stale_list_cli_perf_lf_regression(tmp_path: Path) -> None:
    # --- tamper 1: embedded trial text modified -> invalid (trial digest / doc digest / source content mismatch)
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    r = _copy(tmp_path, "tamper_text")
    doc = _read(_doc_path(r))
    doc["trials"][0]["output"]["text"] = "被篡改的输出文本"
    _put(_doc_path(r), doc)
    rep = pt.verify(r, RID)
    _validate("verify", rep)
    assert rep["state"] == "invalid" and rep["valid"] is False and rep["stale"] is False
    codes = {i["code"] for i in rep["issues"]}
    assert {"trial_digest_mismatch", "source_content_mismatch"} <= codes and rep["checks"]["trial_digest"] is False
    _raises("NF-PTV-003", lambda: pt.compare(r, RID))
    _err(_cli(r, "verify", RID), "NF-PTV-003")
    _err(_cli(r, "show", RID), "NF-PTV-003")
    _raises("NF-PTV-003", lambda: _choose(r))
    lst = pt.list_records(r)
    _validate("list", lst)
    assert lst["count"] == 1 and lst["invalid_count"] == 1 and lst["records"][0]["state"] == "invalid" and len(lst["invalid"]) == 1
    assert lst["records"][0]["error"] is None and lst["records"][0]["issues_count"] >= 2
    # --- tamper 2: summary tampered AND trial_digest rehashed -> still invalid via recompute
    r = _copy(tmp_path, "tamper_summary")
    doc = _read(_doc_path(r))
    doc["summary"]["total"]["amount_micro"] += 1
    doc = _rehash(doc)
    _put(_doc_path(r), doc)
    rep = pt.verify(r, RID)
    assert rep["state"] == "invalid" and "summary_mismatch" in {i["code"] for i in rep["issues"]}
    assert rep["checks"]["trial_digest"] is True and rep["checks"]["summary"] is False
    _raises("NF-PTV-003", lambda: pt.compare(r, RID))
    # --- tamper 3: chosen_trial_id changed without matching receipt -> invalid even after rehash
    r = _copy(tmp_path, "tamper_chosen")
    _choose(r, trial=TA)
    doc = _read(_doc_path(r))
    doc["chosen_trial_id"] = TB
    doc = _rehash(doc)
    _put(_doc_path(r), doc)
    rep = pt.verify(r, RID)
    assert rep["state"] == "invalid" and "chosen_trial_mismatch" in {i["code"] for i in rep["issues"]}
    # --- tamper 4: receipt reason changed (+ doc rehash) -> entry_digest mismatch invalid
    r = _copy(tmp_path, "tamper_receipt")
    _choose(r, trial=TA)
    doc = _read(_doc_path(r))
    doc["history"][0]["reason"] = "被改的理由"
    doc = _rehash(doc)
    _put(_doc_path(r), doc)
    rep = pt.verify(r, RID)
    assert rep["state"] == "invalid" and "history_entry_digest_mismatch" in {i["code"] for i in rep["issues"]}
    # --- tamper 5: trial digest recomputed after editing trial content, doc rehashed, source digest rehashed? not source -> source mismatch invalid
    r = _copy(tmp_path, "tamper_rehash_trial")
    doc = _read(_doc_path(r))
    t0 = doc["trials"][0]
    t0["output"]["text"] = "被改且重算 trial digest"
    t0["digest"] = digest({k: v for k, v in t0.items() if k != "digest"})
    doc = _rehash(doc)
    _put(_doc_path(r), doc)
    rep = pt.verify(r, RID)
    assert rep["state"] == "invalid" and "source_content_mismatch" in {i["code"] for i in rep["issues"]}
    # --- stale 1: source artifact modified -> stale 004; show exit0 stale; compare state stale; choose 004 zero write
    r = _copy(tmp_path, "stale_source")
    sp = r / EX["trials"][TA]["source_ref"]
    sp.write_bytes(sp.read_bytes() + b" ")
    rep = pt.verify(r, RID)
    assert rep["state"] == "stale" and rep["stale"] is True and rep["valid"] is False
    assert "source_changed" in {i["code"] for i in rep["issues"]} and rep["checks"]["sources"] is False
    _err(_cli(r, "verify", RID), "NF-PTV-004")
    human_show = _cli(r, "show", RID, human=True)
    assert human_show.returncode == 0 and "[stale]" in human_show.stdout
    sh = _ok(_cli(r, "show", RID))
    assert sh["state"] == "stale" and sh["stale"] is True and sh["doc"]["trials"][0]["output"]["text"]
    assert _ok(_cli(r, "compare", RID))["state"] == "stale"
    tree_s = _tree(r)
    _raises("NF-PTV-004", lambda: _choose(r))
    assert _tree(r) == tree_s
    # --- stale 2: source artifact deleted -> stale source_missing
    r = _copy(tmp_path, "missing_source")
    (r / EX["trials"][TB]["source_ref"]).unlink()
    rep = pt.verify(r, RID)
    assert rep["state"] == "stale" and "source_missing" in {i["code"] for i in rep["issues"]}
    _raises("NF-PTV-004", lambda: _choose(r, trial=TB))
    # --- stale 3: V7-17 candidate set tampered after choose -> verify stale candidate_set_invalid; compare stale; choose 004
    r = _copy(tmp_path, "tamper_set_after")
    _choose(r, trial=TA)
    sraw = _set_path(r).read_bytes()
    _set_path(r).write_bytes(sraw.replace("sc_prt_".encode("utf-8"), "sc_prx_".encode("utf-8"), 1))
    rep = pt.verify(r, RID)
    assert rep["state"] == "stale" and "candidate_set_invalid" in {i["code"] for i in rep["issues"]} and rep["checks"]["candidates"] is False
    assert pt.compare(r, RID)["state"] == "stale"
    tree_t = _tree(r)
    _raises("NF-PTV-004", lambda: _choose(r, trial=TB))
    assert _tree(r) == tree_t
    # --- stale 4: candidate removed with V7-17 set_digest recomputed (valid V7-17 set, missing chosen candidate) -> stale candidate_missing
    r = _copy(tmp_path, "removed_candidate")
    _choose(r, trial=TA)
    sd = _read(_set_path(r))
    sd["candidates"] = [c for c in sd["candidates"] if not str(c["id"]).startswith("sc_prt_")]
    sd["set_digest"] = digest({k: v for k, v in sd.items() if k != "set_digest"})
    _put(_set_path(r), sd)
    assert sc.verify_set_doc(r, sd)["verified"] is True
    rep = pt.verify(r, RID)
    assert rep["state"] == "stale" and "candidate_missing" in {i["code"] for i in rep["issues"]}
    # --- stale 5: --expect-digest mismatch -> state stale expected_digest_mismatch (verify/compare/choose)
    r = _copy(tmp_path, "expect")
    rep = pt.verify(r, RID, expect_digest="0" * 64)
    assert rep["state"] == "stale" and "expected_digest_mismatch" in {i["code"] for i in rep["issues"]} and rep["checks"]["expected_digest"] is False
    _err(_cli(r, "verify", RID, "--expect-digest", "0" * 64), "NF-PTV-004")
    cmp_exp = _ok(_cli(r, "compare", RID, "--expect-digest", "0" * 64))
    assert cmp_exp["state"] == "stale" and "expected_digest_mismatch" in {i["code"] for i in cmp_exp["issues"]}
    tree_e = _tree(r)
    _raises("NF-PTV-004", lambda: _choose(r, expect_digest="0" * 64))
    assert _tree(r) == tree_e
    # --- bad JSON -> 002, list marks invalid not silently skipped (good record still shown)
    r = _copy(tmp_path, "badjson")
    good_id = RID
    bad_id = "prt_" + "1" * 16
    _doc_path(r, bad_id).write_bytes(b"{not valid json")
    _raises("NF-PTV-002", lambda: pt.verify(r, bad_id))
    _raises("NF-PTV-002", lambda: pt.show(r, bad_id))
    lst = pt.list_records(r)
    _validate("list", lst)
    assert lst["count"] == 2 and lst["invalid_count"] == 1
    by = {x["id"]: x for x in lst["records"]}
    assert by[good_id]["state"] == "valid" and by[bad_id]["state"] == "invalid" and "bad_json" in by[bad_id]["error"]
    assert lst["invalid"] and lst["invalid"][0]["path"] == "provider-trials/%s.json" % bad_id
    # --- CLI envelopes/human/--root placement
    rf = tmp_path / "cli_record_fresh"
    jrec = _ok(_cli(rf, "record", str(FX / "draft.json")))
    _validate("operation", jrec)
    assert jrec["written"] is True and jrec["id"] == RID and jrec["action"] == "record"
    again = _ok(_cli(rf, "record", str(FX / "draft.json")))
    assert again["written"] is False and again["already"] is True
    rc = _copy(tmp_path, "cli")
    env = _cli(rc, "verify", RID, root_last=True)
    v = _ok(env)
    _validate("verify", v)
    assert v["state"] == "valid" and env.returncode == 0
    assert _ok(_cli(rc, "show", RID, root_last=True))["state"] == "valid"
    assert _ok(_cli(rc, "compare", RID, root_last=True))["trial_count"] == 3
    assert _ok(_cli(rc, "list", root_last=True))["count"] == 1
    hshow = _cli(rc, "show", RID, human=True)
    assert hshow.returncode == 0 and "并排事实" in hshow.stdout and "Provider Beta" in hshow.stdout and "季度复盘" in hshow.stdout
    hcomp = _cli(rc, "compare", RID, human=True, root_last=True)
    assert hcomp.returncode == 0 and "不评分" in hcomp.stdout and "amount_micro=5900 USD" in hcomp.stdout
    hlist = _cli(rc, "list", human=True)
    assert hlist.returncode == 0 and RID in hlist.stdout and "只读零写" in hlist.stdout
    hver = _cli(rc, "verify", RID, human=True)
    assert hver.returncode == 0 and "verify valid" in hver.stdout and RID in hver.stdout
    _err(_cli(rc, "choose", RID, TA, "--set", SETID, "--by", "alice", "--reason", "x", "--at", AT), "NF-PTV-005")
    _err(_cli(rc, "choose", RID, TA, "--set", SETID, "--confirm", "--by", "gpt-4", "--reason", "x", "--at", AT), "NF-PTV-005")
    _err(_cli(rc, "choose", RID, TC, "--set", SETID, "--confirm", "--by", "alice", "--reason", "x", "--at", AT), "NF-PTV-005")
    cj = _ok(_cli(rc, "choose", RID, TA, "--set", SETID, "--confirm", "--by", "alice", "--reason", "CLI 人工选入", "--at", AT))
    _validate("choose", cj)
    assert cj["written"] is True and cj["chosen_trial_id"] == TA and cj["receipt"]["reason"] == "CLI 人工选入"
    assert _ok(_cli(rc, "verify", RID, root_last=True))["state"] == "valid"
    hch = _cli(rc, "choose", RID, TA, "--set", SETID, "--confirm", "--by", "alice", "--reason", "repeat", "--at", AT2, human=True)
    assert hch.returncode == 0 and "already" in hch.stdout and "幂等" in hch.stdout
    _err(_cli(rc, "verify", "prt_" + "0" * 16), "NF-PTV-002")
    # --- performance: 16 trials record + verify + compare + show + list well under 20s
    perf = tmp_path / "perf"
    d = {"schema": "nf-provider-trial-draft/1", "task_id": "att_0123456789abcdef", "slot_id": "outline", "input_digest": "12" * 32, "trials": []}
    for i in range(16):
        if i % 4 == 3:
            d["trials"].append({"id": "tr_p%02d" % i, "provider": {"id": "prov-%02d" % i, "name": "Provider %02d" % i, "model": "m-%02d" % i},
                                "status": "failed", "error": "timeout fixture %02d" % i,
                                "cost": {"input_tokens": 100 + i, "output_tokens": 5 + i, "amount_micro": 10 + i, "currency": "USD"}})
        else:
            d["trials"].append({"id": "tr_p%02d" % i, "provider": {"id": "prov-%02d" % i, "name": "Provider %02d" % i, "model": "m-%02d" % i},
                                "status": "done", "output": {"text": ("Provider %02d 输出行 " % i) + ("内容" * 300) + "\n第二行"},
                                "cost": {"input_tokens": 100 + i, "output_tokens": 50 + i, "amount_micro": 10 + i, "currency": "USD"}})
    t0 = time.perf_counter()
    op = pt.record(perf, d)
    _validate("operation", op)
    rep = pt.verify(perf, op["id"])
    cmp = pt.compare(perf, op["id"])
    show = pt.show(perf, op["id"])
    lst = pt.list_records(perf)
    elapsed = time.perf_counter() - t0
    for key, obj in (("verify", rep), ("compare", cmp), ("show", show), ("list", lst)):
        _validate(key, obj)
    assert rep["state"] == "valid" and cmp["trial_count"] == 16 and cmp["pair_count"] == 120 and cmp["status_counts"] == {"done": 12, "failed": 4, "total": 16}
    assert rep["summary"]["total"]["total_tokens"] == sum(t["cost"]["input_tokens"] + t["cost"]["output_tokens"] for t in d["trials"])
    assert rep["summary"]["failed_count"] == 4 and rep["summary"]["total"]["priced_trials"] == 16
    perf_results.append(perf_gate.check_samples("v7_59_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # --- LF/no BOM text hygiene on all new/modified text artifacts (no post-conversion)
    new_files = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, PLAN_DOC, SCHEMA_DIR / "error_codes.json"] + sorted(SCHEMA_ROOT.glob("*.json")) + sorted(FX.rglob("*"))
    for p in new_files:
        if p.is_dir():
            continue
        raw = p.read_bytes()
        assert not raw.startswith(BOM), p
        assert b"\r\n" not in raw, p
        raw.decode("utf-8")
    # --- regression: V7-58 context-budget fixture verify still valid; V7-17 fixture set verify still valid
    fx58 = REPO / "app" / "fixtures" / "context_budget"
    ex58 = json.loads((fx58 / "examples.json").read_text(encoding="utf-8"))
    for pid58 in ex58["plans"]:
        r58 = cb.verify(fx58 / "root", pid58)
        assert r58["state"] == "valid" and r58["valid"] is True
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests
    perf_gate.enforce(perf_results)
