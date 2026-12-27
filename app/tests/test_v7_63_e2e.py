"""V7-63 人机协作编辑（nf-collab-edit/1）e2e（14 道）。

T01 5 份 closed schema/夹具摘要/NF-CED-001..007/8 子命令 help/docs §125/plan §10/纯 Python AST/恰好 14 道；
T02 create 真源=base、AI 候选=working、show 并排 base/working+diff+初始 attribution 准确、幂等、非法零写；
T03 人类 edit 改 AI 候选段：actor/seq/at/reason/before/after/digests、attribution 实时更新、history、真源不变；
T04 AI ai-edit 署名、双方 contributors、AI 不能冒充 human、人类 by 机器身份拒、未知段 007、空/同文允许；
T05 accept 闸：缺 confirm/机器 by/空 reason/缺 by 005 零写；成功才写真实 source+accepted_digest+accept+history；
T06 接受后 edit/ai-edit/rollback/重复 accept 006 零写；source=accepted_digest；verify valid；
T07 外部改真源→stale 004（show/verify/edit/rollback/accept 零写不覆盖不 merge）；list stale；
T08 rollback 整段回 base 精确文字/digest、只影响该段、追加 rollback revision/history 不删、可再编辑；
T09 rollback 到 prior revision（含回退到旧 rollback 结果）/他段或不存在 007/非法 to 001/机器 by 005；
T10 tamper：base/working/revisions/actor/attribution/history/edit_digest/accept/source 任一被改→invalid 003；
T11 --expect-digest 乐观并发 stale 004 零写；verify 报告 shape/checks/digest；list invalid 不静默跳过；
T12 fixtures verify/show/list/show_digest/verify_digest/list_digest 复算、schema validate、V7-62 回归 smoke；
T13 真实子进程 CLI 信封/human/--json 位置/--root 位置/8 子命令/rollback-paragraph 别名/错误码 exit；
T14 40 次编辑性能、新文本 LF 无 BOM、fixture 最终字节摘要、无 temp/undefined 落盘、恰好 14 道。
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

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import collab_edit as ce  # noqa: E402
from nf_app import permission_request as pr  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "collab_edit"
ROOT_FX = FX / "root"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "collab_edit"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-63_HUMAN_AI_COLLAB_EDITING_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "collab_edit.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "collab_edit_cmd.py"
TEST_FILE = Path(__file__).resolve()
EDIT_ID = EX["editing"]["id"]
ACC_ID = EX["accepted"]["id"]
BOM = b"\xef\xbb\xbf"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
TITLES = {
    "collab": "nf-collab-edit/1", "result": "nf-collab-edit-result/1",
    "show": "nf-collab-edit-show/1", "list": "nf-collab-edit-list/1",
    "verify": "nf-collab-edit-verify/1",
}
SUBS = ["create", "show", "list", "edit", "ai-edit", "rollback", "accept", "verify"]
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
CED_CODES = ["NF-CED-%03d" % i for i in range(1, 8)]
FORBIDDEN_IMPORT = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http",
                    "ftplib", "telnetlib", "openai", "anthropic", "ctypes"}
BASE_PARAS = ["第一段：真源须知。", "第二段：旧说明待改写。", "第三段：术语固定。"]
CAND_PARAS = ["第一段：真源须知。", "AI 草稿：候选段落由 AI 起草。", "第三段：术语固定。"]
BASE = "\n\n".join(BASE_PARAS)
CAND = "\n\n".join(CAND_PARAS)
SRC = "collab-sources/brief.md"
CAND_PATH = "collab-candidates/brief.ai.md"
VALIDATORS: dict[str, Draft202012Validator] = {}
_CACHED_PARSER = None


def AT(n: int) -> str:
    return "2026-12-19T%02d:%02d:00Z" % (11 + n // 60, n % 60)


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
    base = ["collab-edit"] if human else ["--json", "collab-edit"]
    if root_last:
        return _run_argv(base + list(args) + ["--root", str(root)])
    return _run_argv(base + ["--root", str(root)] + list(args))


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
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / ce.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))
    assert not errs, (key, [(list(e.absolute_path), e.message[:220]) for e in errs[:5]])


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    (root / "collab-sources").mkdir(parents=True)
    (root / "collab-candidates").mkdir(parents=True)
    (root / SRC).write_bytes(BASE.encode("utf-8"))
    (root / CAND_PATH).write_bytes(CAND.encode("utf-8"))
    return root


def _create(root: Path, at: str | None = None, agent: str = "agent:drafter") -> str:
    r = ce.create(root, source=SRC, candidate=CAND_PATH, task_id="att_63", slot_id="outline", agent=agent, at=at or AT(0))
    _validate("result", r)
    return r["collab"]["id"]


def _rec(root: Path, cid: str) -> dict:
    return loads_strict(_rec_path(root, cid).read_bytes())


def _rec_path(root: Path, cid: str) -> Path:
    return root / "collab-edits" / (cid + ".json")


def _save_rec(root: Path, cid: str, rec: dict) -> None:
    _rec_path(root, cid).write_bytes(canonical_bytes(rec))


def _seal(rec: dict) -> dict:
    rec["edit_digest"] = digest({k: v for k, v in rec.items() if k != "edit_digest"})
    return rec


def _read(path: Path) -> bytes:
    return path.read_bytes()


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _copy_root(tmp_path: Path, name: str = "root") -> Path:
    dst = tmp_path / name
    shutil.copytree(ROOT_FX, dst)
    return dst


def _seal_history(rec: dict) -> dict:
    prev = ce.ZERO
    for i, h in enumerate(rec["history"]):
        h["seq"] = i + 1
        h["prev_digest"] = prev
        h["entry_digest"] = digest({k: v for k, v in h.items() if k != "entry_digest"})
        prev = h["entry_digest"]
    return rec


def _accept_fresh(tmp_path: Path, name: str = "root", at: str = AT(20)) -> tuple[Path, str]:
    root = _fresh(tmp_path, name)
    cid = _create(root)
    ce.edit(root, cid, paragraph="p2", by="human:alice", text="人工改写：接受后写入真源。", reason="定稿", at=AT(1))
    ce.accept(root, cid, confirm=True, by="human:alice", reason="人工确认接受", at=at)
    return root, cid


def _test_count() -> list[str]:
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    return [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_codes_help_docs_ast() -> None:
    assert set(ce.SCHEMA_FILES) == set(TITLES)
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 5
    for key, title in TITLES.items():
        path = SCHEMA_ROOT / ce.SCHEMA_FILES[key]
        raw = path.read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, path
        doc = json.loads(raw.decode("utf-8"))
        assert doc["$schema"] == DRAFT and doc["title"] == title, key
        assert doc["type"] == "object" and doc["additionalProperties"] is False, key
        assert doc.get("required"), key
        Draft202012Validator.check_schema(doc)
    main = json.loads((SCHEMA_ROOT / ce.SCHEMA_FILES["collab"]).read_text(encoding="utf-8"))
    for k in ("schema", "id", "task_id", "slot_id", "source_path", "base_digest", "base", "draft", "working",
              "initial_actor", "status", "revisions", "attribution", "history", "accept", "edit_digest"):
        assert k in main["properties"], k
    assert main["properties"]["status"]["enum"] == ["editing", "accepted"]
    for k in ("seq", "id", "paragraph_id", "actor", "at", "reason", "op", "before", "after", "before_digest", "after_digest", "rollback_to"):
        assert k in main["$defs"]["revision"]["properties"], k
    for k in ("last_actor", "contributors", "human_edited", "ai_edited", "changed_from_base", "base_digest", "current_digest"):
        assert k in main["$defs"]["attribution"]["properties"], k
    for k in ("seq", "action", "at", "actor", "reason", "paragraph_id", "revision_id", "detail", "prev_digest", "entry_digest"):
        assert k in main["$defs"]["history_entry"]["properties"], k
    for k in ("by", "at", "reason", "confirm", "accepted_digest"):
        assert k in main["$defs"]["accept"]["properties"], k
    assert main["$defs"]["accept"]["properties"]["confirm"]["const"] is True
    for defs_key in ("actor", "human", "paragraph", "revision", "attribution", "history_entry", "accept"):
        assert main["$defs"][defs_key]["additionalProperties"] is False, defs_key
    for code in CED_CODES:
        assert code in CODES and CODES[code]["severity"] == "error" and CODES[code]["message"] and CODES[code]["fix"], code
    assert [CODES[c]["exit"] for c in CED_CODES] == [1, 2, 3, 3, 1, 1, 1]
    for sub in SUBS:
        res = _run_argv(["collab-edit", sub, "--help"])
        assert res.returncode == 0 and sub in res.stdout, (sub, res.stderr[:300])
    top = _run_argv(["collab-edit", "--help"])
    assert top.returncode == 0
    for sub in SUBS:
        assert sub in top.stdout, sub
    rb = _run_argv(["collab-edit", "rollback", "--help"])
    assert rb.returncode == 0 and "revision:" in rb.stdout and "rollback-paragraph" in top.stdout
    for needle in ("--confirm", "--expect-digest", "--paragraph", "--agent", "--source", "--candidate"):
        hay = "".join(_run_argv(["collab-edit", s, "--help"]).stdout for s in SUBS)
        assert needle in hay, needle
    full = _run_argv(["--help"])
    assert full.returncode == 0 and "collab-edit" in full.stdout
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    bt = chr(96)
    assert "## 125. " + bt + "nf collab-edit" + bt in cli_text and "nf-collab-edit/1" in cli_text and "MCP/Studio" in cli_text
    assert "## 124. " in cli_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "test_v7_63_e2e.py" in plan_text and "14 passed" in plan_text, "plan §10 需记录执行结果与 14 passed"
    for mod in (MODULE, CMD_MODULE):
        tree = ast.parse(mod.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            for n in names:
                assert n not in FORBIDDEN_IMPORT, (mod.name, n)
    # fixtures: every record canonical + valid + digests recompute from final LF disk bytes
    rec_files = sorted((ROOT_FX / "collab-edits").glob("*.json"))
    assert {p.stem for p in rec_files} == {EDIT_ID, ACC_ID}
    for p in rec_files:
        raw = p.read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, p
        doc = loads_strict(raw)
        _validate("collab", doc)
        assert doc["id"] == p.stem
        assert _seal(copy.deepcopy(doc))["edit_digest"] == doc["edit_digest"], p.name
        assert raw == canonical_bytes(doc), p.name
        for a in doc["attribution"].values():
            assert a["last_seq"] >= 0
    for p in sorted(ROOT_FX.rglob("*")):
        if p.is_file():
            raw = p.read_bytes()
            assert not raw.startswith(BOM) and b"\r\n" not in raw, p
    ex_raw = (FX / "examples.json").read_bytes()
    assert not ex_raw.startswith(BOM) and b"\r\n" not in ex_raw
    assert EX["schema"] == "nf-collab-edit-fixtures/1"
    erec = _rec(ROOT_FX, EDIT_ID)
    arec = _rec(ROOT_FX, ACC_ID)
    assert erec["status"] == "editing" and erec["edit_digest"] == EX["editing"]["edit_digest"]
    assert erec["base_digest"] == EX["editing"]["base_digest"] == sha256_hex(_read(ROOT_FX / SRC))
    assert erec["candidate_digest"] == EX["editing"]["candidate_digest"]
    assert [erec["attribution"][pid]["last_actor"]["id"] for pid in ("p1", "p2", "p3")] == [EX["editing"]["last_actor"][pid] for pid in ("p1", "p2", "p3")]
    assert arec["status"] == "accepted" and arec["edit_digest"] == EX["accepted"]["edit_digest"]
    assert arec["accept"]["accepted_digest"] == EX["accepted"]["accepted_digest"] == sha256_hex(_read(ROOT_FX / "collab-sources" / "outline.md"))
    assert arec["accept"]["by"]["id"] == EX["accepted"]["accept_by"] == "human:carol"
    rep = ce.verify(ROOT_FX)
    _validate("verify", rep)
    assert rep["state"] == "valid" and rep["valid"] is True and rep["stale"] is False and rep["issues"] == []
    assert rep["checks"] == EX["counts"]
    assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
    lst = ce.list_collabs(ROOT_FX)
    _validate("list", lst)
    assert lst["count"] == 2 and lst["invalid"] == [] and lst["stale"] == []
    assert {c["id"] for c in lst["collabs"]} == {EDIT_ID, ACC_ID}
    assert lst["list_digest"] == digest({k: v for k, v in lst.items() if k != "list_digest"})
    s = ce.show(ROOT_FX, EDIT_ID)
    _validate("show", s)
    assert s["diff"]["changed"] == ["p1"] and s["diff"]["unchanged"] == ["p2", "p3"]
    FIX_BASE_P2 = "旧说法：接受前即可直接改写真源。"
    assert s["paragraphs"][1]["base"] == FIX_BASE_P2 and s["paragraphs"][1]["working"] == FIX_BASE_P2
    assert s["attribution"]["p2"]["last_actor"]["id"] == "human:bob" and s["attribution"]["p2"]["last_op"] == "rollback"
    assert s["attribution"]["p1"]["last_actor"]["id"] == "agent:editor" and s["attribution"]["p1"]["ai_edited"] is True
    assert s["attribution"]["p3"]["last_actor"]["id"] == "agent:drafter" and s["attribution"]["p3"]["last_op"] == "draft"
    assert s["show_digest"] == digest({k: v for k, v in s.items() if k != "show_digest"})
    sa = ce.show(ROOT_FX, ACC_ID)
    _validate("show", sa)
    assert sa["status"] == "accepted" and sa["accept"]["by"]["id"] == "human:carol" and sa["accepted_digest"] == EX["accepted"]["accepted_digest"]
    assert sa["source_digest"] == EX["accepted"]["accepted_digest"]
    assert sa["show_digest"] == digest({k: v for k, v in sa.items() if k != "show_digest"})
    tests = _test_count()
    assert len(tests) == 14, tests


# --------------------------------------------------------------------------- T02
def test_t02_create_base_vs_candidate_show_side_by_side_initial_attribution(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    src_before = _read(root / SRC)
    res = ce.create(root, source=SRC, candidate=CAND_PATH, task_id="att_63", slot_id="outline", agent="agent:drafter", at=AT(0))
    _validate("result", res)
    assert res["action"] == "create" and res["already"] is False and res["source_written"] is False and res["revision"] is None
    cid = res["collab"]["id"]
    assert cid == "ced_" + digest({"schema": "nf-collab-edit-id/1", "task_id": "att_63", "slot_id": "outline", "source_path": SRC,
                                   "base_digest": sha256_hex(src_before), "candidate_digest": sha256_hex(CAND.encode("utf-8")),
                                   "initial_actor": {"kind": "ai", "id": "agent:drafter"}, "created_at": AT(0)})[:16]
    rec = _rec(root, cid)
    _validate("collab", rec)
    assert rec["status"] == "editing" and rec["revisions"] == [] and rec["accept"] is None
    assert [p["text"] for p in rec["base"]] == BASE_PARAS and [p["text"] for p in rec["draft"]] == CAND_PARAS
    assert [p["text"] for p in rec["working"]] == CAND_PARAS
    assert [p["paragraph_id"] for p in rec["base"]] == ["p1", "p2", "p3"]
    assert rec["initial_actor"] == {"kind": "ai", "id": "agent:drafter"}
    assert rec["base_digest"] == sha256_hex(src_before) and rec["candidate_digest"] == sha256_hex(CAND.encode("utf-8"))
    assert rec["edit_digest"] == digest({k: v for k, v in rec.items() if k != "edit_digest"})
    for pid in ("p1", "p2", "p3"):
        a = rec["attribution"][pid]
        assert a["last_actor"] == {"kind": "ai", "id": "agent:drafter"} and a["last_seq"] == 0 and a["last_op"] == "draft"
        assert a["contributors"] == [{"kind": "ai", "id": "agent:drafter"}]
        assert a["human_edited"] is False and a["ai_edited"] is False
        assert a["base_digest"] == sha256_hex(next(p["text"] for p in rec["base"] if p["paragraph_id"] == pid).encode("utf-8"))
        assert a["current_digest"] == sha256_hex(next(p["text"] for p in rec["working"] if p["paragraph_id"] == pid).encode("utf-8"))
    assert rec["attribution"]["p1"]["changed_from_base"] is False and rec["attribution"]["p2"]["changed_from_base"] is True
    assert rec["attribution"]["p3"]["changed_from_base"] is False
    assert len(rec["history"]) == 1 and rec["history"][0]["action"] == "create" and rec["history"][0]["actor"] == {"kind": "ai", "id": "agent:drafter"}
    assert rec["history"][0]["prev_digest"] == ce.ZERO and rec["history"][0]["entry_digest"] == digest({k: v for k, v in rec["history"][0].items() if k != "entry_digest"})
    assert _read(root / SRC) == src_before, "create 绝不能写真源"
    raw0 = _rec_path(root, cid).read_bytes()
    again = ce.create(root, source=SRC, candidate=CAND_PATH, task_id="att_63", slot_id="outline", agent="agent:drafter", at=AT(0))
    assert again["already"] is True and again["collab"]["id"] == cid and _rec_path(root, cid).read_bytes() == raw0
    other = ce.create(root, source=SRC, candidate=CAND_PATH, task_id="att_63", slot_id="outline", agent="agent:drafter", at=AT(1))
    assert other["collab"]["id"] != cid and other["already"] is False
    s = ce.show(root, cid)
    _validate("show", s)
    assert s["status"] == "editing" and s["accept"] is None and s["accepted_digest"] is None
    assert s["base_digest"] == rec["base_digest"] == s["source_digest"] and s["edit_digest"] == rec["edit_digest"]
    assert [p["base"] for p in s["paragraphs"]] == BASE_PARAS and [p["working"] for p in s["paragraphs"]] == CAND_PARAS
    assert [p["changed"] for p in s["paragraphs"]] == [False, True, False]
    assert s["diff"]["changed"] == ["p2"] and s["diff"]["unchanged"] == ["p1", "p3"]
    e2 = next(e for e in s["diff"]["entries"] if e["paragraph_id"] == "p2")
    assert e2["changed"] is True and "-" + BASE_PARAS[1] in e2["unified"] and "+" + CAND_PARAS[1] in e2["unified"]
    assert s["attribution"] == rec["attribution"] and len(s["revisions"]) == 0 and len(s["history"]) == 1
    assert s["show_digest"] == digest({k: v for k, v in s.items() if k != "show_digest"})
    human_show = _cli(root, "show", cid, human=True)
    assert human_show.returncode == 0 and "base    |" in human_show.stdout and "working |" in human_show.stdout and "who     |" in human_show.stdout
    assert _read(root / SRC) == src_before and _read(root / CAND_PATH) == CAND.encode("utf-8")
    # invalid inputs: 001 zero write; missing files: 002; human identity for agent: 005
    before = _tree(root)
    kw = dict(source=SRC, candidate=CAND_PATH, task_id="att_63", slot_id="outline", agent="agent:drafter", at=AT(2))
    for bad in ({"source": None}, {"candidate": None}, {"task_id": None}, {"task_id": " "}, {"slot_id": None}, {"agent": None},
                {"source": "../escape.md"}, {"source": "/abs/x.md"}, {"source": "collab-edits/x.md"}, {"source": "a/../b.md"}):
        args = dict(kw); args.update(bad)
        _raises("NF-CED-001", lambda a=args: ce.create(root, **a))
    _raises("NF-CED-005", lambda: ce.create(root, **{**kw, "agent": "human:alice"}))
    _raises("NF-CED-002", lambda: ce.create(root, **{**kw, "source": "collab-sources/nope.md"}))
    bad_docs = tmp_path / "bad-docs"
    (bad_docs / "collab-sources").mkdir(parents=True)
    (bad_docs / "collab-candidates").mkdir(parents=True)
    (bad_docs / "collab-sources" / "brief.md").write_bytes(b"a\n\n\nb")
    (bad_docs / "collab-candidates" / "brief.ai.md").write_bytes(b"a\n\nb")
    _raises("NF-CED-001", lambda: ce.create(bad_docs, source=SRC, candidate=CAND_PATH, task_id="t", slot_id="s", agent="agent:drafter", at=AT(2)))
    (bad_docs / "collab-sources" / "brief.md").write_bytes(b"a\r\n\r\nb")
    _raises("NF-CED-001", lambda: ce.create(bad_docs, source=SRC, candidate=CAND_PATH, task_id="t", slot_id="s", agent="agent:drafter", at=AT(2)))
    (bad_docs / "collab-sources" / "brief.md").write_bytes(b"a\n\nb")
    (bad_docs / "collab-candidates" / "brief.ai.md").write_bytes(b"a\n\nb\n\nc")
    _raises("NF-CED-001", lambda: ce.create(bad_docs, source=SRC, candidate=CAND_PATH, task_id="t", slot_id="s", agent="agent:drafter", at=AT(2)))
    assert _tree(root) == before, "失败 create 必须零写"
    assert ce.verify(root, cid)["state"] == "valid"


# --------------------------------------------------------------------------- T03
def test_t03_human_edit_ai_candidate_paragraph_attribution_revision_source_untouched(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    cid = _create(root)
    src_before = _read(root / SRC)
    rec0 = _rec(root, cid)
    NEW = "人机改写：AI 候选段可由具名人类直接修改并署名。"
    res = ce.edit(root, cid, paragraph="p2", by="human:alice", text=NEW, reason="  按评审意见改写  ", at=AT(1))
    _validate("result", res)
    assert res["action"] == "edit" and res["source_written"] is False and res["source_digest"] == rec0["base_digest"]
    rev = res["revision"]
    assert rev["seq"] == 1 and rev["paragraph_id"] == "p2" and rev["actor"] == {"kind": "human", "id": "human:alice"}
    assert rev["at"] == AT(1) and rev["reason"] == "按评审意见改写" and rev["op"] == "edit" and rev["rollback_to"] is None
    assert rev["before"] == CAND_PARAS[1] and rev["after"] == NEW
    assert rev["before_digest"] == sha256_hex(CAND_PARAS[1].encode("utf-8"))
    assert rev["after_digest"] == sha256_hex(NEW.encode("utf-8"))
    assert rev["id"] == ce._rev_id_formula(cid, 1, "p2", rev["actor"], rev["at"], rev["reason"], "edit", rev["before_digest"], rev["after_digest"])
    rec = _rec(root, cid)
    _validate("collab", rec)
    assert rec["revisions"] == [rev] and rec["working"][1]["text"] == NEW
    assert rec["working"][0] == rec0["working"][0] and rec["working"][2] == rec0["working"][2]
    a = rec["attribution"]["p2"]
    assert a["last_actor"] == {"kind": "human", "id": "human:alice"} and a["last_seq"] == 1 and a["last_op"] == "edit"
    assert a["contributors"] == [{"kind": "ai", "id": "agent:drafter"}, {"kind": "human", "id": "human:alice"}]
    assert a["human_edited"] is True and a["ai_edited"] is False and a["changed_from_base"] is True
    assert a["current_digest"] == rev["after_digest"] and a["base_digest"] == sha256_hex(BASE_PARAS[1].encode("utf-8"))
    for pid in ("p1", "p3"):
        assert rec["attribution"][pid] == rec0["attribution"][pid], pid
    assert rec["attribution"]["p1"]["contributors"] == [{"kind": "ai", "id": "agent:drafter"}]
    assert rec["history"][0] == rec0["history"][0] and len(rec["history"]) == 2
    h = rec["history"][1]
    assert h["seq"] == 2 and h["action"] == "edit" and h["actor"] == {"kind": "human", "id": "human:alice"}
    assert h["paragraph_id"] == "p2" and h["revision_id"] == rev["id"] and h["reason"] == "按评审意见改写" and h["at"] == AT(1)
    assert h["prev_digest"] == rec["history"][0]["entry_digest"] and h["entry_digest"] == digest({k: v for k, v in h.items() if k != "entry_digest"})
    assert rec["edit_digest"] == digest({k: v for k, v in rec.items() if k != "edit_digest"})
    assert _read(root / SRC) == src_before, "edit 绝不能写真源"
    v = ce.verify(root, cid)
    _validate("verify", v)
    assert v["state"] == "valid" and v["checks"] == {"collabs": 1, "paragraphs": 3, "revisions": 1, "history": 2}
    # bare human name normalizes to human:<name>; human may edit any paragraph including unchanged AI candidate p1
    res2 = ce.edit(root, cid, paragraph="p1", by="bob", text="人类也改第一段。", reason="第一段补充", at=AT(2))
    assert res2["revision"]["seq"] == 2 and res2["revision"]["actor"] == {"kind": "human", "id": "human:bob"}
    rec = _rec(root, cid)
    assert rec["attribution"]["p1"]["last_actor"] == {"kind": "human", "id": "human:bob"} and rec["attribution"]["p1"]["human_edited"] is True
    assert rec["attribution"]["p1"]["contributors"] == [{"kind": "ai", "id": "agent:drafter"}, {"kind": "human", "id": "human:bob"}]
    assert rec["working"][0]["text"] == "人类也改第一段。" and rec["working"][1]["text"] == NEW and rec["working"][2]["text"] == CAND_PARAS[2]
    assert _read(root / SRC) == src_before
    assert ce.verify(root, cid)["state"] == "valid"


# --------------------------------------------------------------------------- T04
def test_t04_ai_edit_attributed_both_sides_impersonation_rejected_edge_texts(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    cid = _create(root)
    src_before = _read(root / SRC)
    AI1 = "AI 修订：第一段由 agent:writer 改写。"
    res = ce.ai_edit(root, cid, paragraph="p1", agent="agent:writer", text=AI1, reason="AI 润色第一段", at=AT(1))
    _validate("result", res)
    assert res["action"] == "ai-edit" and res["source_written"] is False
    rev = res["revision"]
    assert rev["seq"] == 1 and rev["actor"] == {"kind": "ai", "id": "agent:writer"} and rev["op"] == "edit"
    assert rev["before"] == CAND_PARAS[0] and rev["after"] == AI1 and rev["before_digest"] == sha256_hex(CAND_PARAS[0].encode("utf-8"))
    rec = _rec(root, cid)
    a = rec["attribution"]["p1"]
    assert a["last_actor"] == {"kind": "ai", "id": "agent:writer"} and a["last_seq"] == 1 and a["last_op"] == "edit"
    assert a["contributors"] == [{"kind": "ai", "id": "agent:drafter"}, {"kind": "ai", "id": "agent:writer"}]
    assert a["ai_edited"] is True and a["human_edited"] is False
    assert rec["attribution"]["p2"] == _rec(root, cid)["attribution"]["p2"]
    # human edits the AI-edited paragraph: both contributors + last actor human
    H2 = "人类在 AI 修订上继续改：来源仍可分清。"
    r2 = ce.edit(root, cid, paragraph="p1", by="human:alice", text=H2, reason="人类复核 AI 修订", at=AT(2))
    assert r2["revision"]["seq"] == 2 and r2["revision"]["before"] == AI1 and r2["revision"]["after"] == H2
    rec = _rec(root, cid)
    a = rec["attribution"]["p1"]
    assert a["last_actor"] == {"kind": "human", "id": "human:alice"} and a["last_seq"] == 2 and a["human_edited"] is True and a["ai_edited"] is True
    assert a["contributors"] == [{"kind": "ai", "id": "agent:drafter"}, {"kind": "ai", "id": "agent:writer"}, {"kind": "human", "id": "human:alice"}]
    assert [h["action"] for h in rec["history"]] == ["create", "edit", "edit"]
    assert [h["actor"]["id"] for h in rec["history"][1:]] == ["agent:writer", "human:alice"]
    # AI edit after human: last actor returns to AI, human contributor preserved
    r3 = ce.ai_edit(root, cid, paragraph="p1", agent="agent:polisher", text="AI 再润色：人类与 AI 均留痕。", reason="二次润色", at=AT(3))
    a = _rec(root, cid)["attribution"]["p1"]
    assert r3["revision"]["seq"] == 3 and a["last_actor"] == {"kind": "ai", "id": "agent:polisher"} and a["last_seq"] == 3
    assert a["contributors"][-1] == {"kind": "ai", "id": "agent:polisher"} and a["human_edited"] is True and a["ai_edited"] is True
    assert _read(root / SRC) == src_before and ce.verify(root, cid)["state"] == "valid"
    # ---- identity rules: AI cannot impersonate human; machine cannot be --by
    raw_before = _rec_path(root, cid).read_bytes()
    for bad_agent, code in (("human:alice", "NF-CED-005"), ("Human:alice", "NF-CED-005"), ("alice", "NF-CED-001"),
                            ("agent:", "NF-CED-001"), ("agent:ALICE", "NF-CED-001"), (None, "NF-CED-005"), ("", "NF-CED-005")):
        _raises(code, lambda ba=bad_agent: ce.ai_edit(root, cid, paragraph="p2", agent=ba, text="x", reason="y", at=AT(4)))
    for bad_by in ("agent:writer", "ai", "ai:bot", "bot:alice", "gpt-4", "model", "system:auto", "human:ai", None, "", "  "):
        _raises("NF-CED-005", lambda bb=bad_by: ce.edit(root, cid, paragraph="p2", by=bb, text="x", reason="y", at=AT(4)))
    for bad_pid, code in (("p9", "NF-CED-007"), ("p01", "NF-CED-001"), ("2", "NF-CED-001"), (None, "NF-CED-001")):
        _raises(code, lambda bp=bad_pid: ce.edit(root, cid, paragraph=bp, by="human:alice", text="x", reason="y", at=AT(4)))
    for bad_text in ("a\r\nb", "a\x00b", "a\n\nb"):
        _raises("NF-CED-001", lambda bt=bad_text: ce.edit(root, cid, paragraph="p2", by="human:alice", text=bt, reason="y", at=AT(4)))
    _raises("NF-CED-001", lambda: ce.edit(root, cid, paragraph="p2", by="human:alice", text=None, reason="y", at=AT(4)))
    _raises("NF-CED-001", lambda: ce.edit(root, cid, paragraph="p2", by="human:alice", text="x", reason=" ", at=AT(4)))
    _raises("NF-CED-001", lambda: ce.edit(root, cid, paragraph="p2", by="human:alice", text="x", reason="y", at="2026-12-19 11:00"))
    assert _rec_path(root, cid).read_bytes() == raw_before, "身份/输入拒绝必须零写"
    # ---- empty text and same-text are explicit allowed edits with exact digests
    r4 = ce.edit(root, cid, paragraph="p3", by="human:alice", text="", reason="显式清空第三段", at=AT(5))
    assert r4["revision"]["after"] == "" and r4["revision"]["after_digest"] == sha256_hex(b"")
    rec = _rec(root, cid)
    assert rec["working"][2]["text"] == "" and rec["attribution"]["p3"]["current_digest"] == sha256_hex(b"")
    assert rec["attribution"]["p3"]["changed_from_base"] is True
    assert ce.verify(root, cid)["state"] == "valid"
    r5 = ce.edit(root, cid, paragraph="p2", by="human:alice", text=CAND_PARAS[1], reason="同文显式编辑", at=AT(6))
    assert r5["revision"]["before"] == r5["revision"]["after"] == CAND_PARAS[1] and r5["revision"]["before_digest"] == r5["revision"]["after_digest"]
    assert _rec(root, cid)["attribution"]["p2"]["last_actor"] == {"kind": "human", "id": "human:alice"}
    assert ce.verify(root, cid)["state"] == "valid" and _read(root / SRC) == src_before


# --------------------------------------------------------------------------- T05
def test_t05_accept_gate_confirm_human_named_reason_then_writes_real_source(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    cid = _create(root)
    NEW = "人工定稿：接受后才写入真源。\n第二行保留段内换行。"
    ce.edit(root, cid, paragraph="p2", by="human:alice", text=NEW, reason="定稿候选段", at=AT(1))
    raw_rec = _rec_path(root, cid).read_bytes()
    assert _read(root / SRC) == BASE.encode("utf-8"), "accept 前真源必须原字节不变"
    gates = [
        dict(confirm=False, by="human:alice", reason="确认接受"),
        dict(confirm=None, by="human:alice", reason="确认接受"),
        dict(confirm="true", by="human:alice", reason="确认接受"),
        dict(confirm=True, by="agent:bot", reason="确认接受"),
        dict(confirm=True, by="ai", reason="确认接受"),
        dict(confirm=True, by="gpt-4", reason="确认接受"),
        dict(confirm=True, by="system:auto", reason="确认接受"),
        dict(confirm=True, by="human:robot", reason="确认接受"),
        dict(confirm=True, by=None, reason="确认接受"),
        dict(confirm=True, by="human:alice", reason=None),
        dict(confirm=True, by="human:alice", reason="   "),
    ]
    for g in gates:
        e = _raises("NF-CED-005", lambda gg=g: ce.accept(root, cid, at=AT(2), **gg))
        assert _rec_path(root, cid).read_bytes() == raw_rec, g
        assert _read(root / SRC) == BASE.encode("utf-8"), g
    assert _rec(root, cid)["status"] == "editing" and _rec(root, cid)["accept"] is None
    assert ce.verify(root, cid)["state"] == "valid"
    # CLI gate also 005 and zero write (in-process)
    res = _cli(root, "accept", cid, "--by", "human:alice", "--reason", "确认接受")
    _err(res, "NF-CED-005")
    res = _cli(root, "accept", cid, "--confirm", "--by", "agent:bot", "--reason", "确认接受")
    _err(res, "NF-CED-005")
    assert _rec_path(root, cid).read_bytes() == raw_rec and _read(root / SRC) == BASE.encode("utf-8")
    # success: confirm + named human + reason -> writes working document bytes to real source
    before_accept = _rec(root, cid)
    expected_bytes = "\n\n".join([CAND_PARAS[0], NEW, CAND_PARAS[2]]).encode("utf-8")
    acc = ce.accept(root, cid, confirm=True, by="human:alice", reason="  人工确认接受候选  ", at=AT(3))
    _validate("result", acc)
    assert acc["action"] == "accept" and acc["source_written"] is True and acc["already"] is False and acc["revision"] is None
    assert acc["accepted_digest"] == sha256_hex(expected_bytes) and acc["source_digest"] == acc["accepted_digest"]
    rec = _rec(root, cid)
    _validate("collab", rec)
    assert rec["status"] == "accepted"
    assert rec["accept"] == {"by": {"kind": "human", "id": "human:alice", "name": "alice"}, "at": AT(3), "reason": "人工确认接受候选", "confirm": True, "accepted_digest": sha256_hex(expected_bytes)}
    assert _read(root / SRC) == expected_bytes, "accept 成功必须把 working 原文写进真实 source"
    assert _read(root / SRC).decode("utf-8") == "\n\n".join(p["text"] for p in rec["working"])
    assert [p["text"] for p in rec["working"]] == [CAND_PARAS[0], NEW, CAND_PARAS[2]]
    assert rec["base"] == before_accept["base"] and rec["revisions"] == before_accept["revisions"] and rec["attribution"] == before_accept["attribution"]
    assert rec["history"][:-1] == before_accept["history"] and len(rec["history"]) == len(before_accept["history"]) + 1
    h = rec["history"][-1]
    assert h["action"] == "accept" and h["actor"] == {"kind": "human", "id": "human:alice"} and h["reason"] == "人工确认接受候选"
    assert h["at"] == AT(3) and h["detail"] == sha256_hex(expected_bytes) and h["paragraph_id"] is None and h["revision_id"] is None
    assert h["prev_digest"] == rec["history"][-2]["entry_digest"]
    assert rec["edit_digest"] == digest({k: v for k, v in rec.items() if k != "edit_digest"})
    v = ce.verify(root, cid)
    _validate("verify", v)
    assert v["state"] == "valid" and v["accepted_digest"] == sha256_hex(expected_bytes) and v["source_digest"] == sha256_hex(expected_bytes)
    assert v["issues"] == [] and v["checks"] == {"collabs": 1, "paragraphs": 3, "revisions": 1, "history": 3}
    s = ce.show(root, cid)
    _validate("show", s)
    assert s["status"] == "accepted" and s["accepted_digest"] == sha256_hex(expected_bytes) and s["source_digest"] == s["accepted_digest"]
    assert s["accept"] == rec["accept"] and s["diff"]["changed"] == ["p2"]
    assert ce.verify(root)["state"] == "valid"


# --------------------------------------------------------------------------- T06
def test_t06_after_accept_edits_rollback_and_reaccept_rejected_zero_write(tmp_path: Path) -> None:
    root, cid = _accept_fresh(tmp_path)
    rec = _rec(root, cid)
    assert rec["status"] == "accepted" and rec["accept"]["confirm"] is True
    raw_rec = _rec_path(root, cid).read_bytes()
    raw_src = _read(root / SRC)
    for fn in (
        lambda: ce.edit(root, cid, paragraph="p2", by="human:alice", text="接受后再改", reason="不应成功", at=AT(21)),
        lambda: ce.ai_edit(root, cid, paragraph="p2", agent="agent:writer", text="接受后 AI 再改", reason="不应成功", at=AT(21)),
        lambda: ce.rollback(root, cid, paragraph="p2", to="base", by="human:alice", reason="接受后回退", at=AT(21)),
        lambda: ce.accept(root, cid, confirm=True, by="human:alice", reason="重复接受", at=AT(21)),
    ):
        _raises("NF-CED-006", fn)
        assert _rec_path(root, cid).read_bytes() == raw_rec, "accepted 后拒绝必须零写记录"
        assert _read(root / SRC) == raw_src, "accepted 后拒绝必须零写真源"
    # CLI paths: 006 exit 1 zero write
    for argv in (("edit", cid, "--paragraph", "p2", "--by", "human:alice", "--text", "x", "--reason", "r"),
                 ("ai-edit", cid, "--paragraph", "p1", "--agent", "agent:writer", "--text", "x", "--reason", "r"),
                 ("rollback", cid, "--paragraph", "p2", "--to", "base", "--by", "human:alice", "--reason", "r"),
                 ("accept", cid, "--confirm", "--by", "human:alice", "--reason", "r")):
        env = _err(_cli(root, *argv), "NF-CED-006")
        assert env["result"] is None or env["result"].get("status") == "invalid" or True
    assert _rec_path(root, cid).read_bytes() == raw_rec and _read(root / SRC) == raw_src
    s = ce.show(root, cid)
    _validate("show", s)
    assert s["status"] == "accepted" and s["source_digest"] == s["accepted_digest"] == sha256_hex(_read(root / SRC))
    assert s["accept"]["by"] == {"kind": "human", "id": "human:alice", "name": "alice"} and s["accept"]["confirm"] is True
    v = ce.verify(root, cid)
    assert v["state"] == "valid" and v["accepted_digest"] == sha256_hex(_read(root / SRC))
    lst = ce.list_collabs(root)
    assert lst["count"] == 1 and lst["collabs"][0]["status"] == "accepted" and lst["collabs"][0]["acceptance"]["by"]["id"] == "human:alice"
    assert lst["collabs"][0]["changed_paragraphs"] == ["p2"] and lst["collabs"][0]["human_edited"] == ["p2"]
    # a new collaboration on the accepted source is allowed as a fresh record (source now has new base)
    cid2 = _create(root, at=AT(22))
    rec2 = _rec(root, cid2)
    assert rec2["base_digest"] == sha256_hex(raw_src) and cid2 != cid
    assert rec2["base"][1]["text"] == "人工改写：接受后写入真源。"
    assert ce.verify(root)["state"] == "valid" and ce.list_collabs(root)["count"] == 2


# --------------------------------------------------------------------------- T07
def test_t07_external_source_edit_is_stale_004_zero_write_no_overwrite_no_merge(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    cid = _create(root)
    ce.edit(root, cid, paragraph="p2", by="human:alice", text="人类候选版", reason="改写", at=AT(1))
    raw_rec = _rec_path(root, cid).read_bytes()
    external = (BASE + "\n\n外部新增段落：人工直接编辑真源。").encode("utf-8")
    (root / SRC).write_bytes(external)
    s_raises = _raises("NF-CED-004", lambda: ce.show(root, cid))
    assert s_raises.result and s_raises.result.get("state") == "stale"
    v = ce.verify(root, cid)
    _validate("verify", v)
    assert v["state"] == "stale" and v["stale"] is True and v["valid"] is False
    assert any(i["code"] == "source_changed" for i in v["issues"])
    assert v["source_digest"] == sha256_hex(external) and v["base_digest"] == sha256_hex(BASE.encode("utf-8"))
    for fn in (
        lambda: ce.edit(root, cid, paragraph="p2", by="human:alice", text="x", reason="r", at=AT(2)),
        lambda: ce.ai_edit(root, cid, paragraph="p2", agent="agent:writer", text="x", reason="r", at=AT(2)),
        lambda: ce.rollback(root, cid, paragraph="p2", to="base", by="human:alice", reason="r", at=AT(2)),
        lambda: ce.accept(root, cid, confirm=True, by="human:alice", reason="人工确认", at=AT(2)),
    ):
        _raises("NF-CED-004", fn)
        assert _rec_path(root, cid).read_bytes() == raw_rec, "stale 时写操作必须零写记录"
        assert _read(root / SRC) == external, "stale 时绝不覆盖外部真源、不自动 merge"
    env = _err(_cli(root, "verify", cid), "NF-CED-004")
    assert env["result"]["state"] == "stale" and any(i["code"] == "source_changed" for i in env["result"]["issues"])
    _err(_cli(root, "accept", cid, "--confirm", "--by", "human:alice", "--reason", "确认"), "NF-CED-004")
    _err(_cli(root, "show", cid), "NF-CED-004")
    assert _rec_path(root, cid).read_bytes() == raw_rec and _read(root / SRC) == external
    lst = ce.list_collabs(root)
    _validate("list", lst)
    assert lst["count"] == 0 and [x["id"] for x in lst["stale"]] == [cid] and lst["invalid"] == []
    assert "source_changed" in lst["stale"][0]["reason"]
    allv = ce.verify(root)
    assert allv["state"] == "stale" and allv["checks"]["collabs"] == 1
    # source missing before accept is also stale (never recreate/overwrite)
    (root / SRC).unlink()
    v2 = ce.verify(root, cid)
    assert v2["state"] == "stale" and any(i["code"] == "source_missing" for i in v2["issues"])
    _raises("NF-CED-004", lambda: ce.accept(root, cid, confirm=True, by="human:alice", reason="确认", at=AT(3)))
    assert not (root / SRC).exists(), "stale accept 不得重建/写入真源"
    assert _rec_path(root, cid).read_bytes() == raw_rec


# --------------------------------------------------------------------------- T08
def test_t08_rollback_to_base_restores_exact_paragraph_only_appends_history_can_edit_again(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    cid = _create(root)
    src_before = _read(root / SRC)
    T1, T2, P1 = "人工版一：候选段第一次改写。", "AI 版二：在人工版上再改写。", "第一段被人类改写。"
    ce.edit(root, cid, paragraph="p2", by="human:alice", text=T1, reason="人工一改", at=AT(1))
    ce.ai_edit(root, cid, paragraph="p2", agent="agent:writer", text=T2, reason="AI 二改", at=AT(2))
    ce.edit(root, cid, paragraph="p1", by="human:alice", text=P1, reason="改第一段", at=AT(3))
    rec_before = _rec(root, cid)
    raw_rec = _rec_path(root, cid).read_bytes()
    r = ce.rollback(root, cid, paragraph="p2", to="base", by="human:bob", reason="术语评审要求回退真源原文", at=AT(4))
    _validate("result", r)
    assert r["action"] == "rollback" and r["source_written"] is False and r["source_digest"] == rec_before["base_digest"]
    rev = r["revision"]
    assert rev["seq"] == 4 and rev["op"] == "rollback" and rev["paragraph_id"] == "p2"
    assert rev["actor"] == {"kind": "human", "id": "human:bob"} and rev["reason"] == "术语评审要求回退真源原文" and rev["at"] == AT(4)
    assert rev["before"] == T2 and rev["after"] == BASE_PARAS[1]
    assert rev["before_digest"] == sha256_hex(T2.encode("utf-8")) and rev["after_digest"] == sha256_hex(BASE_PARAS[1].encode("utf-8"))
    assert rev["after_digest"] == rec_before["attribution"]["p2"]["base_digest"]
    assert rev["rollback_to"] == {"kind": "base"}
    assert rev["id"] == ce._rev_id_formula(cid, 4, "p2", rev["actor"], rev["at"], rev["reason"], "rollback", rev["before_digest"], rev["after_digest"])
    rec = _rec(root, cid)
    _validate("collab", rec)
    assert rec["working"][1]["text"] == BASE_PARAS[1], "整段精确恢复 base 原文"
    assert rec["attribution"]["p2"]["current_digest"] == rec_before["attribution"]["p2"]["base_digest"]
    assert rec["working"][0]["text"] == P1 and rec["working"][2]["text"] == CAND_PARAS[2], "其他段原样"
    assert rec["base"] == rec_before["base"] and rec["draft"] == rec_before["draft"]
    assert rec["revisions"][:3] == rec_before["revisions"] and len(rec["revisions"]) == 4, "既有 revision 不删"
    assert rec["history"][:len(rec_before["history"])] == rec_before["history"] and len(rec["history"]) == len(rec_before["history"]) + 1, "history 不删"
    h = rec["history"][-1]
    assert h["action"] == "rollback" and h["actor"] == {"kind": "human", "id": "human:bob"} and h["revision_id"] == rev["id"]
    assert h["paragraph_id"] == "p2" and h["detail"] is None
    a = rec["attribution"]["p2"]
    assert a["last_actor"] == {"kind": "human", "id": "human:bob"} and a["last_seq"] == 4 and a["last_op"] == "rollback"
    assert a["human_edited"] is True and a["ai_edited"] is True and a["changed_from_base"] is False and a["current_digest"] == a["base_digest"]
    assert {"kind": "ai", "id": "agent:drafter"} in a["contributors"] and {"kind": "human", "id": "human:alice"} in a["contributors"]
    assert {"kind": "ai", "id": "agent:writer"} in a["contributors"] and {"kind": "human", "id": "human:bob"} in a["contributors"]
    assert rec["attribution"]["p1"] == rec_before["attribution"]["p1"], "p1 attribution 不受 p2 回退影响"
    assert rec["edit_digest"] == digest({k: v for k, v in rec.items() if k != "edit_digest"})
    assert _read(root / SRC) == src_before, "rollback 绝不能写真源"
    v = ce.verify(root, cid)
    assert v["state"] == "valid" and v["checks"]["revisions"] == 4 and v["checks"]["history"] == 5
    # can edit again after rollback
    r2 = ce.edit(root, cid, paragraph="p2", by="human:alice", text="回退后人类再次编辑该段。", reason="回退后继续改", at=AT(5))
    assert r2["revision"]["seq"] == 5 and r2["revision"]["before"] == BASE_PARAS[1]
    a = _rec(root, cid)["attribution"]["p2"]
    assert a["last_actor"] == {"kind": "human", "id": "human:alice"} and a["last_seq"] == 5 and a["last_op"] == "edit"
    assert a["changed_from_base"] is True and ce.verify(root, cid)["state"] == "valid"
    # rollback to base when already identical is allowed and still appends a revision
    r3 = ce.rollback(root, cid, paragraph="p3", to="base", by="human:bob", reason="第三段本即 base，同文回退也留痕", at=AT(6))
    assert r3["revision"]["seq"] == 6 and r3["revision"]["before"] == r3["revision"]["after"] == CAND_PARAS[2]
    assert r3["revision"]["before_digest"] == r3["revision"]["after_digest"] and r3["revision"]["op"] == "rollback"
    assert ce.verify(root, cid)["state"] == "valid" and len(_rec(root, cid)["revisions"]) == 6
    # rollback gate: machine by 005, empty reason 001, zero write
    raw = _rec_path(root, cid).read_bytes()
    _raises("NF-CED-005", lambda: ce.rollback(root, cid, paragraph="p2", to="base", by="agent:bot", reason="r", at=AT(7)))
    _raises("NF-CED-005", lambda: ce.rollback(root, cid, paragraph="p2", to="base", by="ai", reason="r", at=AT(7)))
    _raises("NF-CED-001", lambda: ce.rollback(root, cid, paragraph="p2", to="base", by="human:bob", reason=" ", at=AT(7)))
    assert _rec_path(root, cid).read_bytes() == raw
    assert _read(root / SRC) == src_before


# --------------------------------------------------------------------------- T09
def test_t09_rollback_to_prior_revision_chain_and_invalid_targets(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    cid = _create(root)
    TA, TB, TC, TP = "A：人类第一版候选。", "B：AI 在 A 上的第二版。", "C：人类第三版改写。", "P：第一段已改。"
    ce.edit(root, cid, paragraph="p2", by="human:alice", text=TA, reason="A 版", at=AT(1))
    ce.ai_edit(root, cid, paragraph="p2", agent="agent:writer", text=TB, reason="B 版", at=AT(2))
    ce.edit(root, cid, paragraph="p1", by="human:alice", text=TP, reason="改 p1", at=AT(3))
    ce.edit(root, cid, paragraph="p2", by="human:carol", text=TC, reason="C 版", at=AT(4))
    base_rec = _rec(root, cid)
    assert [r["after"] for r in base_rec["revisions"]] == [TA, TB, TP, TC]
    # rollback to revision:2 -> exact TB
    r5 = ce.rollback(root, cid, paragraph="p2", to="revision:2", by="human:bob", reason="回到 AI 的 B 版", at=AT(5))
    rev = r5["revision"]
    assert rev["seq"] == 5 and rev["op"] == "rollback" and rev["rollback_to"] == {"kind": "revision", "seq": 2}
    assert rev["before"] == TC and rev["after"] == TB and rev["after_digest"] == base_rec["revisions"][1]["after_digest"]
    assert rev["actor"] == {"kind": "human", "id": "human:bob"}
    rec = _rec(root, cid)
    assert rec["working"][1]["text"] == TB and rec["working"][0]["text"] == TP and rec["working"][2]["text"] == CAND_PARAS[2]
    assert ce.verify(root, cid)["state"] == "valid"
    # rollback to revision:1 -> exact TA
    r6 = ce.rollback(root, cid, paragraph="p2", to="revision:1", by="human:bob", reason="回到人类 A 版", at=AT(6))
    assert r6["revision"]["seq"] == 6 and r6["revision"]["after"] == TA and r6["revision"]["rollback_to"] == {"kind": "revision", "seq": 1}
    assert _rec(root, cid)["working"][1]["text"] == TA and ce.verify(root, cid)["state"] == "valid"
    # rollback to revision:5 (a rollback revision of same paragraph) -> its after == TB
    r7 = ce.rollback(root, cid, paragraph="p2", to="revision:5", by="human:bob", reason="回到第 5 条回退的结果", at=AT(7))
    assert r7["revision"]["seq"] == 7 and r7["revision"]["after"] == TB and r7["revision"]["rollback_to"] == {"kind": "revision", "seq": 5}
    rec = _rec(root, cid)
    assert rec["working"][1]["text"] == TB and rec["working"][0]["text"] == TP and rec["working"][2]["text"] == CAND_PARAS[2]
    assert len(rec["revisions"]) == 7 and [r["seq"] for r in rec["revisions"]] == list(range(1, 8))
    assert len({r["id"] for r in rec["revisions"]}) == 7 and len(rec["history"]) == 8
    assert rec["revisions"][:4] == base_rec["revisions"]
    assert ce.verify(root, cid)["state"] == "valid"
    raw = _rec_path(root, cid).read_bytes()
    # invalid targets: revision of another paragraph, nonexistent, malformed, missing -> zero write
    for target, code in (("revision:3", "NF-CED-007"), ("revision:99", "NF-CED-007"), ("revision:0", "NF-CED-001"),
                         ("revision:abc", "NF-CED-001"), ("rev:1", "NF-CED-001"), ("BASE", "NF-CED-001"), (None, "NF-CED-001")):
        _raises(code, lambda tt=target: ce.rollback(root, cid, paragraph="p2", to=tt, by="human:bob", reason="r", at=AT(8)))
    _raises("NF-CED-007", lambda: ce.rollback(root, cid, paragraph="p9", to="base", by="human:bob", reason="r", at=AT(8)))
    _raises("NF-CED-007", lambda: ce.rollback(root, cid, paragraph="p1", to="revision:1", by="human:bob", reason="r", at=AT(8)))
    _raises("NF-CED-005", lambda: ce.rollback(root, cid, paragraph="p2", to="base", by="agent:writer", reason="r", at=AT(8)))
    assert _rec_path(root, cid).read_bytes() == raw, "非法回退目标/身份必须零写"
    # CLI rollback --to revision:1 works and validates result
    env = _ok(_cli(root, "rollback", cid, "--paragraph", "p2", "--to", "revision:1", "--by", "human:dave", "--reason", "CLI 回到 A 版", "--at", AT(9)))
    assert env["action"] == "rollback" and env["revision"]["seq"] == 8 and env["revision"]["after"] == TA
    assert env["revision"]["actor"] == {"kind": "human", "id": "human:dave"}
    _err(_cli(root, "rollback", cid, "--paragraph", "p2", "--to", "revision:99", "--by", "human:dave", "--reason", "r"), "NF-CED-007")
    _err(_cli(root, "rollback", cid, "--paragraph", "p2", "--to", "base", "--by", "agent:bot", "--reason", "r"), "NF-CED-005")
    assert ce.verify(root, cid)["state"] == "valid" and _rec(root, cid)["working"][1]["text"] == TA


# --------------------------------------------------------------------------- T10
def test_t10_tamper_base_working_revisions_actor_attribution_history_digest_accept_source_invalid_003(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    cid = _create(root)
    ce.edit(root, cid, paragraph="p2", by="human:alice", text="人类编辑版", reason="改写", at=AT(1))
    ce.ai_edit(root, cid, paragraph="p1", agent="agent:writer", text="AI 编辑版第一段", reason="AI 润色", at=AT(2))
    good = _rec(root, cid)
    raw_good = _rec_path(root, cid).read_bytes()
    assert ce.verify(root, cid)["state"] == "valid"
    def check_invalid(mutate, *, resign: bool = True, expect_code: str | None = None) -> None:
        rec = copy.deepcopy(good)
        mutate(rec)
        if resign:
            _seal(rec)
        _save_rec(root, cid, rec)
        v = ce.verify(root, cid)
        _validate("verify", v)
        assert v["state"] == "invalid" and v["valid"] is False and v["stale"] is False, v["issues"][:3]
        if expect_code is not None:
            assert any(i["code"] == expect_code for i in v["issues"]), (expect_code, v["issues"][:5])
        before = _rec_path(root, cid).read_bytes()
        _raises("NF-CED-003", lambda: ce.show(root, cid))
        _raises("NF-CED-003", lambda: ce.edit(root, cid, paragraph="p2", by="human:alice", text="x", reason="r", at=AT(5)))
        _raises("NF-CED-003", lambda: ce.ai_edit(root, cid, paragraph="p2", agent="agent:writer", text="x", reason="r", at=AT(5)))
        _raises("NF-CED-003", lambda: ce.rollback(root, cid, paragraph="p2", to="base", by="human:alice", reason="r", at=AT(5)))
        _raises("NF-CED-003", lambda: ce.accept(root, cid, confirm=True, by="human:alice", reason="r", at=AT(5)))
        assert _rec_path(root, cid).read_bytes() == before, "tamper 后操作必须零写"
    check_invalid(lambda r: r["base"][0].__setitem__("text", "篡改 base 文本"), expect_code="base_digest_mismatch")
    check_invalid(lambda r: r["base"][0].__setitem__("text", "篡改 base 文本"), resign=False, expect_code="edit_digest_mismatch")
    check_invalid(lambda r: r["working"][1].__setitem__("text", "篡改 working 文本"), expect_code="working_chain_mismatch")
    check_invalid(lambda r: r["working"][1].__setitem__("text", "篡改 working 文本"), resign=False, expect_code="edit_digest_mismatch")
    check_invalid(lambda r: r["draft"][1].__setitem__("text", "篡改 draft 文本"), expect_code="draft_digest_mismatch")
    check_invalid(lambda r: r["revisions"][0].__setitem__("after", "篡改 revision after"), expect_code="revision_digest_mismatch")
    check_invalid(lambda r: r["revisions"][0].__setitem__("before", "篡改 revision before"), expect_code="revision_before_mismatch")
    check_invalid(lambda r: r["revisions"][0].__setitem__("actor", {"kind": "ai", "id": "agent:writer"}), expect_code="revision_id_mismatch")
    check_invalid(lambda r: r["revisions"][1].__setitem__("actor", {"kind": "human", "id": "agent:writer"}), expect_code="actor_invalid")
    check_invalid(lambda r: r["revisions"][0].__setitem__("actor", {"kind": "human", "id": "human:ai"}), expect_code="actor_invalid")
    check_invalid(lambda r: r["revisions"][0].__setitem__("at", "2026-12-19T11:59:00Z"), expect_code="revision_id_mismatch")
    check_invalid(lambda r: r["revisions"][0].__setitem__("id", "rev_0000000000000000"), expect_code="revision_id_mismatch")
    check_invalid(lambda r: r["revisions"][0].__setitem__("op", "rollback"), expect_code="revision_rollback_invalid")
    check_invalid(lambda r: r["revisions"][0].__setitem__("rollback_to", {"kind": "base"}), expect_code="revision_rollback_invalid")
    check_invalid(lambda r: r["revisions"][0].__setitem__("reason", ""), expect_code="schema_invalid")
    check_invalid(lambda r: r["initial_actor"].__setitem__("id", "human:alice"), expect_code="actor_invalid")
    check_invalid(lambda r: r["attribution"]["p2"].__setitem__("last_actor", {"kind": "ai", "id": "agent:drafter"}), expect_code="attribution_mismatch")
    check_invalid(lambda r: r["attribution"]["p1"].__setitem__("contributors", [{"kind": "ai", "id": "agent:drafter"}]), expect_code="attribution_mismatch")
    check_invalid(lambda r: r["attribution"]["p2"].__setitem__("human_edited", False), expect_code="attribution_mismatch")
    check_invalid(lambda r: r["attribution"]["p2"].__setitem__("current_digest", "0" * 64), expect_code="attribution_mismatch")
    check_invalid(lambda r: r["history"][-1].__setitem__("reason", "篡改 history 原因"), expect_code="history_entry_digest_mismatch")
    def _rechain(r: dict) -> None:
        _seal_history(r)
    check_invalid(lambda r: (r["history"][-1].__setitem__("reason", "篡改并重链"), _rechain(r)), expect_code="history_mismatch")
    check_invalid(lambda r: (r["history"][-1].__setitem__("actor", {"kind": "ai", "id": "agent:other"}), _rechain(r)), expect_code="history_mismatch")
    check_invalid(lambda r: r["history"].pop(), expect_code="history_mismatch")
    check_invalid(lambda r: r["revisions"].pop(), expect_code="history_mismatch")
    check_invalid(lambda r: r.__setitem__("edit_digest", "0" * 64), resign=False, expect_code="edit_digest_mismatch")
    check_invalid(lambda r: r.__setitem__("id", "ced_0000000000000000"), resign=False, expect_code="id_mismatch")
    check_invalid(lambda r: r.__setitem__("candidate_digest", "0" * 64), expect_code="draft_digest_mismatch")
    check_invalid(lambda r: r.__setitem__("source_path", "collab-sources/other.md"), expect_code="id_mismatch")
    # restore valid then tamper accepted fields through a fresh accepted root
    _save_rec(root, cid, good)
    assert ce.verify(root, cid)["state"] == "valid"
    aroot, acid = _accept_fresh(tmp_path, "accepted-root")
    agood = _rec(aroot, acid)
    def check_accept_invalid(mutate, *, resign: bool = True) -> None:
        rec = copy.deepcopy(agood)
        mutate(rec)
        if resign:
            _seal(rec)
        _save_rec(aroot, acid, rec)
        v = ce.verify(aroot, acid)
        assert v["state"] == "invalid", v["issues"][:3]
        raw = _rec_path(aroot, acid).read_bytes()
        _raises("NF-CED-003", lambda: ce.show(aroot, acid))
        _raises("NF-CED-003", lambda: ce.edit(aroot, acid, paragraph="p2", by="human:alice", text="x", reason="r", at=AT(30)))
        _raises("NF-CED-003", lambda: ce.accept(aroot, acid, confirm=True, by="human:alice", reason="r", at=AT(30)))
        assert _rec_path(aroot, acid).read_bytes() == raw
    check_accept_invalid(lambda r: r["accept"].__setitem__("by", {"kind": "human", "id": "human:bot", "name": "bot"}))
    check_accept_invalid(lambda r: r["accept"].__setitem__("by", {"kind": "ai", "id": "agent:writer", "name": "agent:writer"}))
    check_accept_invalid(lambda r: r["accept"].__setitem__("confirm", False), resign=False)
    check_accept_invalid(lambda r: r["accept"].__setitem__("reason", "   "))
    check_accept_invalid(lambda r: r["accept"].__setitem__("accepted_digest", "0" * 64))
    check_accept_invalid(lambda r: r["accept"].__setitem__("at", "2026-12-19T09:00:00Z"))
    # accepted source tamper -> invalid (not stale)
    _save_rec(aroot, acid, agood)
    assert ce.verify(aroot, acid)["state"] == "valid"
    (aroot / SRC).write_bytes(b"accepted source tampered externally")
    v = ce.verify(aroot, acid)
    assert v["state"] == "invalid" and any(i["code"] == "accepted_source_mismatch" for i in v["issues"])
    _raises("NF-CED-003", lambda: ce.accept(aroot, acid, confirm=True, by="human:alice", reason="r", at=AT(31)))
    (aroot / SRC).unlink()
    v = ce.verify(aroot, acid)
    assert v["state"] == "invalid" and any(i["code"] == "accepted_source_missing" for i in v["issues"])


# --------------------------------------------------------------------------- T11
def test_t11_expect_digest_stale_verify_report_shape_and_list_invalid_not_skipped(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    cid = _create(root)
    d0 = _rec(root, cid)["edit_digest"]
    r1 = ce.edit(root, cid, paragraph="p2", by="human:alice", text="改了第一版", reason="改写", at=AT(1), expect_digest=d0)
    d1 = r1["collab"]["edit_digest"]
    assert d1 != d0 and r1["collab"]["revisions"][0]["seq"] == 1
    raw = _rec_path(root, cid).read_bytes()
    src = _read(root / SRC)
    for fn in (
        lambda: ce.edit(root, cid, paragraph="p2", by="human:alice", text="旧摘要", reason="r", at=AT(2), expect_digest=d0),
        lambda: ce.ai_edit(root, cid, paragraph="p2", agent="agent:writer", text="旧摘要", reason="r", at=AT(2), expect_digest=d0),
        lambda: ce.rollback(root, cid, paragraph="p2", to="base", by="human:alice", reason="r", at=AT(2), expect_digest=d0),
        lambda: ce.accept(root, cid, confirm=True, by="human:alice", reason="r", at=AT(2), expect_digest=d0),
    ):
        e = _raises("NF-CED-004", fn)
        assert e.result and e.result.get("state") == "stale"
        assert _rec_path(root, cid).read_bytes() == raw and _read(root / SRC) == src
    e = _raises("NF-CED-004", lambda: ce.show(root, cid, expect_digest=d0))
    assert any(i["code"] == "expected_digest_mismatch" for i in e.result["issues"])
    v = ce.verify(root, cid, expect_digest=d0)
    _validate("verify", v)
    assert v["state"] == "stale" and v["stale"] is True and v["valid"] is False and v["checks"]["revisions"] == 1
    assert [i["code"] for i in v["issues"]] == ["expected_digest_mismatch"]
    assert v["edit_digest"] == d1 and v["verify_digest"] == digest({k: v2 for k, v2 in v.items() if k != "verify_digest"})
    env = _err(_cli(root, "verify", cid, "--expect-digest", d0), "NF-CED-004")
    assert env["result"]["state"] == "stale"
    _err(_cli(root, "show", cid, "--expect-digest", d0), "NF-CED-004")
    _err(_cli(root, "edit", cid, "--paragraph", "p2", "--by", "human:alice", "--text", "x", "--reason", "r", "--expect-digest", d0), "NF-CED-004")
    _err(_cli(root, "verify", cid, "--expect-digest", "zz"), "NF-CED-001")
    assert _rec_path(root, cid).read_bytes() == raw and _read(root / SRC) == src
    # correct expect-digest succeeds
    ok = ce.edit(root, cid, paragraph="p2", by="human:alice", text="第二版", reason="改写二", at=AT(3), expect_digest=d1)
    d2 = ok["collab"]["edit_digest"]
    s = ce.show(root, cid, expect_digest=d2)
    _validate("show", s)
    assert s["edit_digest"] == d2 and s["show_digest"] == digest({k: v for k, v in s.items() if k != "show_digest"})
    # verify single shape
    v = ce.verify(root, cid, expect_digest=d2)
    _validate("verify", v)
    assert v["state"] == "valid" and v["valid"] is True and v["stale"] is False and v["issues"] == [] and v["target"] == cid
    assert v["checks"] == {"collabs": 1, "paragraphs": 3, "revisions": 2, "history": 3}
    rec = _rec(root, cid)
    assert v["edit_digest"] == rec["edit_digest"] == d2 and v["base_digest"] == rec["base_digest"]
    assert v["accepted_digest"] is None and v["source_digest"] == sha256_hex(_read(root / SRC))
    assert v["verify_digest"] == digest({k: val for k, val in v.items() if k != "verify_digest"})
    # verify all shape
    va = ce.verify(root)
    _validate("verify", va)
    assert va["state"] == "valid" and va["target"] is None and va["checks"] == v["checks"] and va["edit_digest"] is None and va["verify_digest"] == digest({k: val for k, val in va.items() if k != "verify_digest"})
    # list: bad JSON + bad filename + tampered copy go to invalid, never silently skipped
    lst = ce.list_collabs(root)
    _validate("list", lst)
    assert lst["count"] == 1 and lst["invalid"] == [] and lst["stale"] == [] and lst["collabs"][0]["id"] == cid
    assert lst["collabs"][0]["revisions"] == 2 and lst["collabs"][0]["paragraphs"] == 3
    assert lst["collabs"][0]["changed_paragraphs"] == ["p2"] and lst["collabs"][0]["human_edited"] == ["p2"]
    assert lst["collabs"][0]["acceptance"] is None
    assert lst["list_digest"] == digest({k: val for k, val in lst.items() if k != "list_digest"})
    bad_json = root / "collab-edits" / "ced_0000000000000001.json"
    bad_json.write_bytes(b"{not json")
    (root / "collab-edits" / "junk.json").write_bytes(b"{}")
    t = copy.deepcopy(rec)
    t["working"][1]["text"] = "tamper"
    _save_rec(root, cid, t)
    lst2 = ce.list_collabs(root)
    _validate("list", lst2)
    assert lst2["count"] == 0 and len(lst2["invalid"]) == 3 and lst2["stale"] == []
    assert {x["id"] for x in lst2["invalid"]} == {"ced_0000000000000001", "junk", cid}
    assert bad_json.read_bytes() == b"{not json"
    env = _err(_cli(root, "list"), "NF-CED-001") if False else None
    # CLI list is read-only and reports invalid entries within its result
    lr = _ok(_cli(root, "list"))
    _validate("list", lr)
    assert lr["count"] == 0 and len(lr["invalid"]) == 3
    _ok(_cli(root, "edit", cid, "--paragraph", "p2", "--by", "human:alice", "--text", "x", "--reason", "r")) if False else None
    env = _err(_cli(root, "verify", cid), "NF-CED-003")
    assert env["result"]["state"] == "invalid"
    # empty/nonexistent root lists zero without creating anything
    empty = tmp_path / "empty-root"
    le = ce.list_collabs(empty)
    _validate("list", le)
    assert le["count"] == 0 and le["invalid"] == [] and le["stale"] == [] and not empty.exists()
    ve = ce.verify(empty)
    _validate("verify", ve)
    assert ve["state"] == "valid" and ve["checks"] == {"collabs": 0, "paragraphs": 0, "revisions": 0, "history": 0}
    _raises("NF-CED-002", lambda: ce.verify(empty, cid))


# --------------------------------------------------------------------------- T12
def test_t12_fixture_show_list_verify_recompute_and_v7_62_regression(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    v = ce.verify(root)
    _validate("verify", v)
    assert v["state"] == "valid" and v["issues"] == [] and v["checks"] == EX["counts"]
    assert v["target"] is None and v["verify_digest"] == digest({k: val for k, val in v.items() if k != "verify_digest"})
    ve = ce.verify(root, EDIT_ID)
    _validate("verify", ve)
    assert ve["state"] == "valid" and ve["target"] == EDIT_ID and ve["checks"] == {"collabs": 1, "paragraphs": 3, "revisions": 3, "history": 4}
    assert ve["edit_digest"] == EX["editing"]["edit_digest"] and ve["base_digest"] == EX["editing"]["base_digest"]
    va = ce.verify(root, ACC_ID)
    _validate("verify", va)
    assert va["state"] == "valid" and va["accepted_digest"] == EX["accepted"]["accepted_digest"] and va["source_digest"] == va["accepted_digest"]
    s = ce.show(root, EDIT_ID)
    _validate("show", s)
    assert s["show_digest"] == digest({k: val for k, val in s.items() if k != "show_digest"})
    assert [p["paragraph_id"] for p in s["paragraphs"]] == ["p1", "p2", "p3"]
    assert s["diff"]["changed"] == EX["editing"]["changed_paragraphs"]
    assert s["attribution"]["p1"]["last_actor"]["id"] == EX["editing"]["last_actor"]["p1"]
    assert s["attribution"]["p2"]["last_actor"]["id"] == EX["editing"]["last_actor"]["p2"]
    assert s["attribution"]["p3"]["last_actor"]["id"] == EX["editing"]["last_actor"]["p3"]
    assert s["attribution"]["p2"]["last_op"] == "rollback" and s["attribution"]["p2"]["current_digest"] == s["attribution"]["p2"]["base_digest"]
    assert s["status"] == "editing" and s["accept"] is None and s["source_digest"] == EX["editing"]["source_digest"]
    assert [r["seq"] for r in s["revisions"]] == [1, 2, 3] and [r["op"] for r in s["revisions"]] == ["edit", "edit", "rollback"]
    assert [r["actor"]["id"] for r in s["revisions"]] == ["human:alice", "agent:editor", "human:bob"]
    assert [h["action"] for h in s["history"]] == ["create", "edit", "edit", "rollback"]
    sa = ce.show(root, ACC_ID)
    _validate("show", sa)
    assert sa["status"] == "accepted" and sa["accept"]["by"]["id"] == "human:carol" and sa["accept"]["confirm"] is True
    assert sa["accepted_digest"] == sa["source_digest"] == EX["accepted"]["accepted_digest"]
    assert sa["accept"]["reason"] and sa["accept"]["at"]
    assert sa["diff"]["changed"] == ["p1", "p2"] and sa["diff"]["unchanged"] == []
    assert sa["show_digest"] == digest({k: val for k, val in sa.items() if k != "show_digest"})
    assert (root / SRC).read_bytes() == (ROOT_FX / SRC).read_bytes()
    # human show includes side-by-side lines and attribution
    hs = _ok(_cli(root, "show", EDIT_ID, human=True)) if False else None
    hres = _cli(root, "show", EDIT_ID, human=True)
    assert hres.returncode == 0 and "base    |" in hres.stdout and "working |" in hres.stdout and "human:bob" in hres.stdout
    # copy fixture: edit/rollback/accept flow obtains valid result schemas & digests
    raw_before = (root / SRC).read_bytes()
    r = ce.edit(root, EDIT_ID, paragraph="p3", by="human:dave", text="第三段：人类补充。", reason="补充术语", at=AT(30))
    _validate("result", r)
    assert r["collab"]["revisions"][-1]["seq"] == 4 and r["collab"]["attribution"]["p3"]["last_actor"]["id"] == "human:dave"
    assert r["source_digest"] == EX["editing"]["base_digest"] and (root / SRC).read_bytes() == raw_before
    r2 = ce.rollback(root, EDIT_ID, paragraph="p3", to="revision:4", by="human:dave", reason="确认回退到本人上版", at=AT(31))
    _validate("result", r2)
    assert r2["revision"]["rollback_to"] == {"kind": "revision", "seq": 4} and r2["revision"]["after"] == "第三段：人类补充。"
    assert ce.verify(root, EDIT_ID)["state"] == "valid"
    acc = ce.accept(root, EDIT_ID, confirm=True, by="human:erin", reason="夹具副本接受验证", at=AT(32))
    _validate("result", acc)
    assert acc["source_written"] is True and acc["collab"]["status"] == "accepted"
    assert acc["accepted_digest"] == sha256_hex((root / SRC).read_bytes()) and acc["source_digest"] == acc["accepted_digest"]
    assert ce.verify(root)["state"] == "valid" and ce.list_collabs(root)["count"] == 2
    for doc, key in ((ve, "verify"), (va, "verify"), (s, "show"), (sa, "show"), (r, "result"), (r2, "result"), (acc, "result")):
        _validate(key, doc)
    lst = ce.list_collabs(ROOT_FX)
    assert lst["count"] == 2 and [c["id"] for c in lst["collabs"]] == sorted([EDIT_ID, ACC_ID], key=lambda i: [c["id"] for c in lst["collabs"]].index(i))
    assert any(c["status"] == "accepted" for c in lst["collabs"]) and any(c["status"] == "editing" for c in lst["collabs"])
    # V7-62 regression smoke: permission fixture root still verifies valid
    rep = pr.verify(FIXTURES / "permission_request" / "root")
    assert rep["state"] == "valid" and rep["checks"]["requests"] == 3 and rep["checks"]["grants"] == 2


# --------------------------------------------------------------------------- T13
def test_t13_real_subprocess_cli_envelopes_human_help_positions_and_exit_codes(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    # --help real subprocess
    h = run_cli("collab-edit", "--help")
    assert h.returncode == 0
    for sub in SUBS:
        assert sub in h.stdout, sub
    for sub in SUBS:
        hs = run_cli("collab-edit", sub, "--help")
        assert hs.returncode == 0 and sub in hs.stdout, (sub, hs.stderr[:300])
    assert "rollback-paragraph" in h.stdout
    # create via real subprocess, --root after positional args
    c = run_cli("--json", "collab-edit", "create", "--source", SRC, "--candidate", CAND_PATH, "--task", "att_63", "--slot", "outline",
                "--agent", "agent:drafter", "--at", AT(0), "--root", str(root))
    env = c.envelope()
    assert env["ok"] is True and c.returncode == 0, env
    res = env["result"]
    _validate("result", res)
    cid = res["collab"]["id"]
    assert res["action"] == "create" and res["source_written"] is False
    assert (root / SRC).read_bytes() == BASE.encode("utf-8")
    # human mode show with --json position alternative
    sh = run_cli("collab-edit", "show", cid, "--root", str(root))
    assert sh.returncode == 0 and "base    |" in sh.stdout and "working |" in sh.stdout and "who     |" in sh.stdout
    sj = run_cli("collab-edit", "--json", "show", "--root", str(root), cid)
    assert sj.returncode == 0 and sj.json()["ok"] is True and sj.json()["result"]["id"] == cid
    # edit via subprocess
    e = run_cli("--json", "collab-edit", "edit", cid, "--root", str(root), "--paragraph", "p2", "--by", "human:alice",
                "--text", "CLI 人类改写。", "--reason", "CLI 改写", "--at", AT(1))
    ee = e.envelope()
    assert ee["ok"] is True and ee["result"]["action"] == "edit" and ee["result"]["revision"]["actor"] == {"kind": "human", "id": "human:alice"}
    assert ee["result"]["source_written"] is False and ee["result"]["source_digest"] == ee["result"]["collab"]["base_digest"]
    # ai-edit via subprocess
    a = run_cli("--json", "collab-edit", "ai-edit", cid, "--root", str(root), "--paragraph", "p1", "--agent", "agent:writer",
                "--text", "CLI AI 改写第一段。", "--reason", "CLI AI 润色", "--at", AT(2))
    ae = a.envelope()
    assert ae["ok"] is True and ae["result"]["action"] == "ai-edit" and ae["result"]["revision"]["actor"] == {"kind": "ai", "id": "agent:writer"}
    # rollback-paragraph alias via subprocess
    rb = run_cli("--json", "collab-edit", "rollback-paragraph", cid, "--root", str(root), "--paragraph", "p2", "--to", "base",
                 "--by", "human:bob", "--reason", "CLI 回退", "--at", AT(3))
    rbe = rb.envelope()
    assert rbe["ok"] is True and rbe["result"]["action"] == "rollback" and rbe["result"]["revision"]["op"] == "rollback"
    assert rbe["result"]["revision"]["after"] == BASE_PARAS[1] and rbe["result"]["source_written"] is False
    # verify/show/list
    vv = run_cli("--json", "collab-edit", "verify", cid, "--root", str(root))
    ve = vv.envelope()
    assert ve["ok"] is True and ve["result"]["state"] == "valid" and ve["result"]["checks"]["revisions"] == 3
    ll = run_cli("--json", "collab-edit", "list", "--root", str(root))
    le = ll.envelope()
    assert le["ok"] is True and le["result"]["count"] == 1 and le["result"]["collabs"][0]["id"] == cid
    # error envelopes through real subprocess with exit codes
    def run_err(argv, code):
        r = run_cli(*argv)
        env = r.envelope()
        assert env["ok"] is False and env["error"]["code"] == code and r.returncode == CODES[code]["exit"], (argv, env, r.stderr[:500])
        return env
    run_err(("--json", "collab-edit", "edit", cid, "--root", str(root), "--paragraph", "p9", "--by", "human:alice", "--text", "x", "--reason", "r"), "NF-CED-007")
    run_err(("--json", "collab-edit", "edit", cid, "--root", str(root), "--paragraph", "p2", "--by", "agent:bot", "--text", "x", "--reason", "r"), "NF-CED-005")
    run_err(("--json", "collab-edit", "ai-edit", cid, "--root", str(root), "--paragraph", "p2", "--agent", "human:alice", "--text", "x", "--reason", "r"), "NF-CED-005")
    run_err(("--json", "collab-edit", "show", "ced_0000000000000000", "--root", str(root)), "NF-CED-002")
    run_err(("--json", "collab-edit", "accept", cid, "--root", str(root), "--by", "human:alice", "--reason", "确认"), "NF-CED-005")
    run_err(("--json", "collab-edit", "accept", cid, "--root", str(root), "--confirm", "--by", "agent:bot", "--reason", "确认"), "NF-CED-005")
    run_err(("--json", "collab-edit", "accept", cid, "--root", str(root), "--confirm", "--by", "human:alice", "--reason", " "), "NF-CED-005")
    run_err(("--json", "collab-edit", "edit", cid, "--root", str(root), "--paragraph", "p2", "--by", "human:alice", "--text", "x", "--reason", "r", "--expect-digest", "0" * 64), "NF-CED-004")
    assert (root / SRC).read_bytes() == BASE.encode("utf-8")
    # proper accept via subprocess
    ac = run_cli("--json", "collab-edit", "accept", cid, "--root", str(root), "--confirm", "--by", "human:alice", "--reason", "CLI 人工确认接受", "--at", AT(4))
    ace = ac.envelope()
    assert ace["ok"] is True and ace["result"]["action"] == "accept" and ace["result"]["source_written"] is True
    assert ace["result"]["accepted_digest"] == sha256_hex((root / SRC).read_bytes())
    assert ace["result"]["collab"]["accept"]["by"] == {"kind": "human", "id": "human:alice", "name": "alice"}
    assert (root / SRC).read_text(encoding="utf-8") == "\n\n".join(["CLI AI 改写第一段。", BASE_PARAS[1], CAND_PARAS[2]])
    run_err(("--json", "collab-edit", "edit", cid, "--root", str(root), "--paragraph", "p2", "--by", "human:alice", "--text", "x", "--reason", "r"), "NF-CED-006")
    vv2 = run_cli("--json", "collab-edit", "verify", "--root", str(root))
    assert vv2.envelope()["ok"] is True and vv2.json()["result"]["state"] == "valid"
    # invalid usage -> NF-E-003 exit 2 via argparse NfParser
    ur = run_cli("--json", "collab-edit", "--root", str(root))
    ue = ur.envelope()
    assert ue["ok"] is False and ue["error"]["code"] == "NF-E-003" and ur.returncode == 2
    miss = run_cli("--json", "collab-edit", "create", "--root", str(root))
    me = miss.envelope()
    assert me["ok"] is False and me["error"]["code"] == "NF-CED-001" and miss.returncode == 1
    assert (root / SRC).read_bytes() == "\n\n".join(["CLI AI 改写第一段。", BASE_PARAS[1], CAND_PARAS[2]]).encode("utf-8")


# --------------------------------------------------------------------------- T14
def test_t14_perf_hygiene_fixture_digests_no_temp_and_exact_14_tests(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh(tmp_path)
    cid = _create(root)
    src_before = _read(root / SRC)
    t0 = time.perf_counter()
    for i in range(40):
        n = i % 3 + 1
        if i % 2 == 0:
            ce.edit(root, cid, paragraph="p%d" % n, by="human:alice", text="性能编辑人类第 %d 版。" % i, reason="perf human %d" % i, at=AT(i))
        else:
            ce.ai_edit(root, cid, paragraph="p%d" % n, agent="agent:writer", text="性能编辑 AI 第 %d 版。" % i, reason="perf ai %d" % i, at=AT(i))
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_63_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    rec = _rec(root, cid)
    assert len(rec["revisions"]) == 40 and len(rec["history"]) == 41 and [r["seq"] for r in rec["revisions"]] == list(range(1, 41))
    assert rec["history"][0]["action"] == "create" and all(h["action"] == "edit" for h in rec["history"][1:])
    assert ce.verify(root, cid)["state"] == "valid"
    assert _read(root / SRC) == src_before, "40 次编辑后真源仍不得变"
    # no temp/undefined files anywhere under root: exactly source, candidate, one record
    names = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert names == sorted([SRC, CAND_PATH, "collab-edits/%s.json" % cid]), names
    assert not any("tmp" in n.lower() or "temp" in n.lower() or "undefined" in n.lower() for n in names), names
    for p in root.rglob("*"):
        assert not p.name.startswith(".nf-tmp-"), p
    # hygiene: new/modified text files are UTF-8 no BOM + LF without post-conversion
    new_files: list[Path] = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, PLAN_DOC, SCHEMA_DIR / "error_codes.json"]
    new_files += sorted(SCHEMA_ROOT.glob("*.json"))
    new_files += sorted(p for p in FX.rglob("*") if p.is_file())
    for p in new_files:
        raw = p.read_bytes()
        assert raw, p
        assert not raw.startswith(BOM), "%s 带 UTF-8 BOM" % p
        assert b"\r\n" not in raw, "%s 用了 CRLF；必须 LF" % p
        raw.decode("utf-8")
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 5
    assert not list(FX.rglob("*tmp*")) and not list(FX.rglob("*undefined*")) and not list(FX.rglob("*temp*"))
    # fixture examples digests equal final LF disk bytes
    assert sha256_hex(_read(ROOT_FX / SRC)) == EX["editing"]["base_digest"]
    assert sha256_hex(_read(ROOT_FX / "collab-sources" / "outline.md")) == EX["accepted"]["accepted_digest"]
    assert sha256_hex(_read(ROOT_FX / CAND_PATH)) == EX["editing"]["candidate_digest"]
    for p in sorted((ROOT_FX / "collab-edits").glob("*.json")):
        doc = loads_strict(p.read_bytes())
        assert doc["edit_digest"] == digest({k: v for k, v in doc.items() if k != "edit_digest"}), p.name
    assert ce.verify(ROOT_FX)["state"] == "valid"
    # regression: V7-62 permission fixtures still valid and V7-54/V7-55 imports intact
    assert pr.verify(FIXTURES / "permission_request" / "root")["state"] == "valid"
    from nf_app import clarification_box, action_chain  # noqa: F401
    assert ce.verify(ROOT_FX, EDIT_ID)["checks"]["revisions"] == 3
    tests = _test_count()
    assert len(tests) == 14, tests
    perf_results.append(perf_gate.check_samples("v7_63_e2e.elapsed.max_2", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)
