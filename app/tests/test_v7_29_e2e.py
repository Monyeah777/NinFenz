"""V7-29 术语替换影响预检（term change impact preflight）e2e（14 道）。

覆盖 S1–S5 与方案 §3 的 14 项：S1 closed schema / 夹具 / §91 + §10；
S2 全量 occurrence + 精确 location/context/before→after；S3 protected 分类（专名/锁定术语/代码/引用/标识符）；
S4 逐处 decisions（缺/未知/非法/对 protected 给 replace 均拒且零写）、keep 尊重、仅 selected replaceable 被替换；
S5 receipt/pre_state/verify、undo 精确字节、stale/tamper、CLI/确定性/性能/回归/LF。
"""
from __future__ import annotations

import base64
import copy
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import term_change as tc  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-29_TERM_REPLACE_IMPACT_TOP_BENCHMARK.md"
TC_SCHEMA_DIR = SCHEMA_DIR / "term-change"
FX_DIR = REPO / "app" / "fixtures" / "term-change"
FX_ROOT = FX_DIR / "root"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
OLD, NEW = "主数据", "基准数据"
TICK = chr(96)
SCHEMA_FILES = sorted([
    "nf-term-protection.schema.json", "nf-term-change-plan.schema.json", "nf-term-change-receipt.schema.json",
    "nf-term-change-undo.schema.json", "nf-term-change-apply-result.schema.json", "nf-term-change-undo-result.schema.json",
    "nf-term-change-show.schema.json", "nf-term-change-list.schema.json", "nf-term-change-verify.schema.json",
])
TCP_CODES = {"NF-TCP-001": 1, "NF-TCP-002": 2, "NF-TCP-003": 1, "NF-TCP-004": 3, "NF-TCP-005": 3}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}
KINDS = ["proper_name", "locked_term", "code_block", "code_span", "reference", "identifier"]
BY = "term-owner"
AT = "2026-12-19T05:30:00Z"
REASON = "统一术语：主数据→基准数据（保留专名/代码/引用与指定 keep）"


SCHEMA_BY_ID = {
    "nf-term-protection/1": "nf-term-protection.schema.json",
    "nf-term-change-plan/1": "nf-term-change-plan.schema.json",
    "nf-term-change-receipt/1": "nf-term-change-receipt.schema.json",
    "nf-term-change-undo/1": "nf-term-change-undo.schema.json",
    "nf-term-change-apply-result/1": "nf-term-change-apply-result.schema.json",
    "nf-term-change-undo-result/1": "nf-term-change-undo-result.schema.json",
    "nf-term-change-show/1": "nf-term-change-show.schema.json",
    "nf-term-change-list/1": "nf-term-change-list.schema.json",
    "nf-term-change-verify/1": "nf-term-change-verify.schema.json",
}


def _validator(name: str) -> Draft202012Validator:
    name = SCHEMA_BY_ID.get(name, name)
    if name not in VALIDATORS:
        schema = json.loads((TC_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:6]], json.dumps(obj, ensure_ascii=False)[:800])


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    prefix = ("term-change", "--root", str(root)) if human else ("--json", "term-change", "--root", str(root))
    return run_cli(*prefix, *args, stdin=stdin)


def _ok(res, schema: str | None = None) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200], res.stdout[:800])
    result = env["result"]
    if schema is not None:
        _schema(schema, result)
    return result


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:1200], res.stdout[:800])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == TCP_CODES[code], (code, res.returncode, TCP_CODES[code])
    return env


def _app_err(fn, code: str) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    assert ei.value.message and ei.value.fix
    return ei.value


def _copy_root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    shutil.copytree(FX_ROOT, root)
    return root


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _docs_files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted((root / "term-docs").rglob("*")) if p.is_file()}


def _save_json(tmp_path: Path, name: str, obj) -> Path:
    p = tmp_path / name
    p.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return p


def _decisions_for(plan: dict, *, keep=(), replace_only=None) -> dict:
    keep = set(keep)
    out = {}
    for o in plan["occurrences"]:
        if o["classification"] == "protected":
            out[o["id"]] = "keep"
        elif replace_only is not None:
            out[o["id"]] = "replace" if o["id"] in replace_only else "keep"
        else:
            out[o["id"]] = "keep" if o["id"] in keep else "replace"
    return out


def _apply(root: Path, plan: dict, decisions: dict, **kw) -> dict:
    args = dict(confirm=True, by=BY, at=AT, reason=REASON)
    args.update(kw)
    return tc.apply(root, plan, decisions=decisions, **args)


def _undo(root: Path, rid: str, **kw) -> dict:
    args = dict(confirm=True, by=EXAMPLES["undo"]["by"], at=EXAMPLES["undo"]["at"], reason=EXAMPLES["undo"]["reason"])
    args.update(kw)
    return tc.undo(root, rid, **args)


def _expected_after(docs: dict[str, bytes], plan: dict, replace_ids) -> dict[str, str]:
    out = {}
    for rel in sorted(docs):
        text = docs[rel].decode("utf-8")
        edits = sorted([o for o in plan["occurrences"] if o["path"] == rel and o["id"] in replace_ids],
                       key=lambda o: o["range"]["start"], reverse=True)
        for o in edits:
            s, e = o["range"]["start"], o["range"]["end"]
            assert text[s:e] == OLD
            text = text[:s] + NEW + text[e:]
        out[rel] = text
    return out


def _resign_plan(plan: dict) -> dict:
    p = copy.deepcopy(plan)
    p.pop("id", None)
    p.pop("plan_digest", None)
    p["id"] = "tcp_" + digest(p)[:16]
    p["plan_digest"] = digest(p)
    return p


def _resign_receipt(rec: dict) -> dict:
    r = copy.deepcopy(rec)
    r.pop("id", None)
    r.pop("receipt_digest", None)
    r["id"] = "tcr_" + digest(r)[:16]
    r["receipt_digest"] = digest(r)
    return r


# Q01
def test_q01_schema_fixtures_help_errors_docs() -> None:
    assert SCHEMA_FILES == sorted(p.name for p in TC_SCHEMA_DIR.glob("*.schema.json"))
    for name in SCHEMA_FILES:
        schema = json.loads((TC_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        _validator(name)
        assert schema.get("additionalProperties") is False, name
    show = json.loads((TC_SCHEMA_DIR / "nf-term-change-show.schema.json").read_text(encoding="utf-8"))
    for k in ("plan", "receipt", "undo"):
        assert show["$defs"][k]["additionalProperties"] is False, k
    prot = json.loads((FX_ROOT / "term-protection.json").read_text(encoding="utf-8"))
    _schema("nf-term-protection.schema.json", prot)
    assert prot["schema"] == "nf-term-protection/1"
    for p in [q for q in FX_DIR.rglob("*") if q.is_file()]:
        assert b"\r\n" not in p.read_bytes(), p
    plan = tc.preview(FX_ROOT, OLD, NEW)
    _schema("nf-term-change-plan.schema.json", plan)
    assert plan["id"] == EXAMPLES["plan"]["id"] and plan["plan_digest"] == EXAMPLES["plan"]["plan_digest"]
    assert plan["root_digest"] == EXAMPLES["root_digest"]
    assert plan["summary"] == EXAMPLES["plan"]["summary"]
    compact = [{"id": o["id"], "path": o["path"], "line": o["range"]["line"], "column": o["range"]["column"],
                "classification": o["classification"], "protected_kind": o.get("protected_kind", "")} for o in plan["occurrences"]]
    assert compact == EXAMPLES["occurrences"]
    assert plan["summary"]["occurrences"] == 39 and plan["summary"]["replaceable"] == 17 and plan["summary"]["protected"] == 22
    nh = tc.preview(FX_ROOT, "不存在的术语", NEW)
    _schema("nf-term-change-plan.schema.json", nh)
    assert nh["id"] == EXAMPLES["no_hits"]["id"] and nh["plan_digest"] == EXAMPLES["no_hits"]["plan_digest"]
    assert nh["occurrences"] == [] and nh["summary"]["occurrences"] == 0
    for code, exit_code in TCP_CODES.items():
        assert code in CODES, code
        row = CODES[code]
        assert row["severity"] == "error" and row["exit"] == exit_code, row
        assert row["message"] and row["fix"], row
    top = run_cli("term-change", "--help")
    assert top.returncode == 0, top.stderr[:500]
    for verb in ("preview", "apply", "show", "list", "undo", "verify"):
        assert verb in top.stdout, verb
        hv = run_cli("term-change", verb, "--help")
        assert hv.returncode == 0 and "usage:" in hv.stdout.lower() and verb in hv.stdout, (verb, hv.stderr[:300])
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 91. " + TICK + "nf term-change" + TICK in cli_doc
    for token in ("nf-term-change-plan/1", "nf-term-change-receipt/1", "NF-TCP-004", "NF-TCP-005", "term-protection.json"):
        assert token in cli_doc, token
    plan_doc = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_doc and "test_v7_29_e2e.py" in plan_doc and "14" in plan_doc
    assert b"\r\n" not in PLAN_DOC.read_bytes()


# Q02
def test_q02_preview_all_occurrences_across_real_docs() -> None:
    plan = tc.preview(FX_ROOT, OLD, NEW)
    expected = []
    for p in sorted((FX_ROOT / "term-docs").rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(FX_ROOT).as_posix()
        text = p.read_text(encoding="utf-8")
        pos = 0
        while True:
            i = text.find(OLD, pos)
            if i < 0:
                break
            expected.append((rel, i, i + len(OLD)))
            pos = i + len(OLD)
    got = [(o["path"], o["range"]["start"], o["range"]["end"]) for o in plan["occurrences"]]
    assert got == expected
    assert len(got) == 39
    assert [o["id"] for o in plan["occurrences"]] == ["occ_%04d" % (i + 1) for i in range(39)]
    assert len({o["id"] for o in plan["occurrences"]}) == 39
    assert {o["path"] for o in plan["occurrences"]} == {"term-docs/glossary.txt", "term-docs/guide.md", "term-docs/reference.md"}
    multiline_hits: dict[tuple[str, int], int] = {}
    for o in plan["occurrences"]:
        k = (o["path"], o["range"]["line"])
        multiline_hits[k] = multiline_hits.get(k, 0) + 1
    assert multiline_hits[("term-docs/guide.md", 10)] == 3
    assert multiline_hits[("term-docs/guide.md", 7)] == 2
    assert multiline_hits[("term-docs/reference.md", 18)] == 2
    assert sum(1 for v in multiline_hits.values() if v > 1) >= 5
    for o in plan["occurrences"]:
        assert o["before"] == OLD and o["after"] == NEW
        assert o["classification"] in ("replaceable", "protected")
        assert OLD in o["context"]
        assert o["pointer"] == "/text"
    prot_ids = [o["id"] for o in plan["occurrences"] if o["classification"] == "protected"]
    assert plan["protected"] == prot_ids
    assert plan["summary"]["protected"] == len(prot_ids) == 22
    assert plan["summary"]["replaceable"] == 39 - 22 == 17
    by_kind: dict[str, int] = {}
    for o in plan["occurrences"]:
        if o["classification"] == "protected":
            by_kind[o["protected_kind"]] = by_kind.get(o["protected_kind"], 0) + 1
    assert plan["summary"]["protected_by_kind"] == by_kind == {
        "code_block": 5, "code_span": 3, "identifier": 2, "locked_term": 2, "proper_name": 7, "reference": 3}


# Q03
def test_q03_location_line_column_context_resolves() -> None:
    plan = tc.preview(FX_ROOT, OLD, NEW)
    for o in plan["occurrences"]:
        text = (FX_ROOT / o["path"]).read_text(encoding="utf-8")
        r = o["range"]
        assert set(r) == {"line", "column", "end_line", "end_column", "start", "end"}
        s, e = r["start"], r["end"]
        assert text[s:e] == OLD
        assert e - s == len(OLD)
        line = text.count("\n", 0, s) + 1
        line_start = text.rfind("\n", 0, s) + 1
        col = s - line_start + 1
        end_line = text.count("\n", 0, e - 1) + 1
        end_line_start = text.rfind("\n", 0, e - 1) + 1
        end_col = e - end_line_start + 1
        assert (r["line"], r["column"], r["end_line"], r["end_column"]) == (line, col, end_line, end_col)
        assert r["line"] == r["end_line"] and r["end_column"] == r["column"] + len(OLD)
        line_end = text.find("\n", s)
        if line_end < 0:
            line_end = len(text)
        raw_line = text[line_start:line_end]
        assert o["context"] == raw_line
    l3 = [o for o in plan["occurrences"] if o["path"] == "term-docs/guide.md" and o["range"]["line"] == 3]
    assert [(o["range"]["column"], o["classification"]) for o in l3] == [(6, "replaceable"), (16, "protected")]
    text3 = (FX_ROOT / "term-docs/guide.md").read_text(encoding="utf-8").split("\n")[2]
    assert text3[5:8] == OLD and text3[15:20] == "主数据平台"
    assert l3[1]["context"] == text3 and "主数据平台" in l3[1]["context"]


# Q04
def test_q04_protected_proper_name_and_locked_term() -> None:
    plan = tc.preview(FX_ROOT, OLD, NEW)
    prot = [o for o in plan["occurrences"] if o["classification"] == "protected"]
    proper = [o for o in prot if o["protected_kind"] == "proper_name"]
    locked = [o for o in prot if o["protected_kind"] == "locked_term"]
    assert len(proper) == 7 and len(locked) == 2
    for o in proper:
        assert o["reason"].startswith("proper_name: ")
        assert ("「主数据平台」" in o["reason"]) or ("「主数据治理白皮书」" in o["reason"])
        assert "不可改写" in o["reason"]

    def occ_at(path, line, col):
        hit = [o for o in plan["occurrences"] if o["path"] == path and o["range"]["line"] == line and o["range"]["column"] == col]
        assert len(hit) == 1, (path, line, col)
        return hit[0]

    assert occ_at("term-docs/guide.md", 12, 1)["protected_kind"] == "proper_name"
    assert occ_at("term-docs/guide.md", 12, 18)["protected_kind"] == "proper_name"
    assert occ_at("term-docs/reference.md", 7, 7)["protected_kind"] == "proper_name"
    assert occ_at("term-docs/glossary.txt", 5, 1)["protected_kind"] == "proper_name"
    assert occ_at("term-docs/guide.md", 3, 6)["classification"] == "replaceable"
    assert occ_at("term-docs/guide.md", 3, 16)["protected_kind"] == "proper_name"
    assert "主数据平台" in occ_at("term-docs/guide.md", 3, 16)["context"]
    for o in locked:
        assert o["reason"].startswith("locked_term: ")
        assert "主数据标准" in o["reason"] and "2026-12" in o["reason"]
    assert [(o["path"], o["range"]["line"]) for o in locked] == [("term-docs/glossary.txt", 6), ("term-docs/reference.md", 5)]
    assert occ_at("term-docs/reference.md", 5, 7)["context"].startswith("- 已锁定：主数据标准")
    cfg = json.loads((FX_ROOT / "term-protection.json").read_text(encoding="utf-8"))
    for o in proper:
        text = (FX_ROOT / o["path"]).read_text(encoding="utf-8")
        s, e = o["range"]["start"], o["range"]["end"]
        matched = False
        for item in cfg["protected_phrases"]:
            ph = item["phrase"]
            j = text.find(ph)
            while j >= 0:
                if j <= s and e <= j + len(ph):
                    matched = True
                j = text.find(ph, j + 1)
        assert matched, o["id"]
    for o in locked:
        text = (FX_ROOT / o["path"]).read_text(encoding="utf-8")
        s, e = o["range"]["start"], o["range"]["end"]
        matched = False
        for item in cfg["locked_terms"]:
            tm = item["term"]
            j = text.find(tm)
            while j >= 0:
                if j <= s and e <= j + len(tm):
                    matched = True
                j = text.find(tm, j + 1)
        assert matched, o["id"]
    assert len([o for o in plan["occurrences"] if o["classification"] == "replaceable"]) == 17


# Q05
def test_q05_protected_code_refs_identifiers() -> None:
    plan = tc.preview(FX_ROOT, OLD, NEW)
    by_kind: dict[str, list] = {}
    for o in plan["occurrences"]:
        if o["classification"] == "protected":
            by_kind.setdefault(o["protected_kind"], []).append(o)
    assert sorted(by_kind) == sorted(KINDS)
    blocks = by_kind["code_block"]
    assert [(o["path"], o["range"]["line"]) for o in blocks] == [
        ("term-docs/guide.md", 19), ("term-docs/reference.md", 12), ("term-docs/reference.md", 12),
        ("term-docs/reference.md", 13), ("term-docs/reference.md", 13)]
    for o in blocks:
        assert "code_block" in o["reason"] and "围栏代码块" in o["reason"]
        if o["path"] == "term-docs/guide.md":
            assert o["context"] == '{"term": "主数据", "owner": "data-office"}'
        else:
            assert "主数据" in o["context"] and '"' in o["context"]
    spans = by_kind["code_span"]
    assert [(o["path"], o["range"]["line"]) for o in spans] == [
        ("term-docs/guide.md", 16), ("term-docs/reference.md", 16), ("term-docs/reference.md", 16)]
    for o in spans:
        assert "code_span" in o["reason"] and "行内代码" in o["reason"]
        assert TICK in o["context"] and o["context"].count(TICK) >= 2
    guide_span = [o for o in spans if o["path"] == "term-docs/guide.md"][0]
    assert (TICK + "主数据.owner" + TICK) in guide_span["context"]
    refs = by_kind["reference"]
    assert [(o["path"], o["range"]["line"]) for o in refs] == [
        ("term-docs/guide.md", 10), ("term-docs/guide.md", 10), ("term-docs/reference.md", 6)]
    for o in refs:
        assert "reference" in o["reason"] and "[[...]]" in o["reason"]
        text = (FX_ROOT / o["path"]).read_text(encoding="utf-8")
        s, e = o["range"]["start"], o["range"]["end"]
        lft = text.rfind("[[", 0, s)
        rgt = text.find("]]", e)
        assert lft >= 0 and rgt >= 0 and "[[" in text[lft:s] and "]]" in text[e:rgt + 2]
    assert any(o["context"].startswith("> 提示：") for o in refs)
    idents = by_kind["identifier"]
    assert [(o["path"], o["range"]["line"], o["range"]["column"]) for o in idents] == [
        ("term-docs/guide.md", 22, 17), ("term-docs/guide.md", 22, 32)]
    for o in idents:
        text = (FX_ROOT / o["path"]).read_text(encoding="utf-8")
        s, e = o["range"]["start"], o["range"]["end"]
        assert text[s - 1] in tc.WORD_CHARS or text[e] in tc.WORD_CHARS
        assert "identifier" in o["reason"]
        assert (text[s - 4:s] == "ter_" or text[s - 3:s] == "acy")
    assert "master_主数据_id" in idents[0]["context"] and "legacy主数据Key" in idents[1]["context"]
    for o in plan["occurrences"]:
        text = (FX_ROOT / o["path"]).read_text(encoding="utf-8")
        s, e = o["range"]["start"], o["range"]["end"]
        adjacent = (s > 0 and text[s - 1] in tc.WORD_CHARS) or (e < len(text) and text[e] in tc.WORD_CHARS)
        if adjacent:
            assert o["classification"] == "protected", o["id"]
    normal = [o for o in plan["occurrences"] if o["path"] == "term-docs/reference.md" and o["range"]["line"] == 18]
    assert [o["classification"] for o in normal] == ["replaceable", "replaceable"]
    assert all("reason" not in o and "protected_kind" not in o for o in plan["occurrences"] if o["classification"] == "replaceable")


# Q06
def test_q06_preview_zero_write_determinism_no_hit_and_bad_args(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    before = _tree(root)
    res = _ok(_cli(root, "preview", "--old", OLD, "--new", NEW), "nf-term-change-plan.schema.json")
    assert res["id"] == EXAMPLES["plan"]["id"] and res["plan_digest"] == EXAMPLES["plan"]["plan_digest"]
    assert _tree(root) == before
    assert not any(root.joinpath(d).exists() for d in ("term-change-plans", "term-change-receipts", "term-change-undos"))
    p1 = tc.preview(root, OLD, NEW)
    p2 = tc.preview(root, OLD, NEW)
    assert p1 == p2 == res and _tree(root) == before
    human = _cli(root, "preview", "--old", OLD, "--new", NEW, human=True)
    assert human.returncode == 0 and "term-change preview" in human.stdout and "protected(proper_name)" in human.stdout
    assert OLD in human.stdout and NEW in human.stdout and "context:" in human.stdout
    assert _tree(root) == before
    nh = _ok(_cli(root, "preview", "--old", "不存在的术语", "--new", NEW), "nf-term-change-plan.schema.json")
    assert nh["occurrences"] == [] and nh["protected"] == []
    assert nh["summary"] == {"docs": 3, "occurrences": 0, "replaceable": 0, "protected": 0, "protected_by_kind": {}}
    assert nh["id"] == EXAMPLES["no_hits"]["id"] and _tree(root) == before
    _err(_cli(root, "apply", "--old", "不存在的术语", "--new", NEW, "--decisions", "{}", "--confirm", "--by", BY, "--reason", REASON), "NF-TCP-003")
    assert _tree(root) == before
    for old, new in [(OLD, OLD), ("", NEW), (OLD, ""), ("   ", NEW), (OLD, "  "), ("主\n数据", NEW), (OLD, "基\r准"), ("x" * 121, NEW), (OLD, "y" * 121)]:
        _app_err(lambda old=old, new=new: tc.preview(root, old, new), "NF-TCP-001")
        _err(_cli(root, "preview", "--old", old, "--new", new), "NF-TCP-001")
    assert _tree(root) == before
    r2 = tmp_path / "r2"
    shutil.copytree(FX_ROOT, r2)
    shutil.rmtree(r2 / "term-docs")
    _app_err(lambda: tc.preview(r2, OLD, NEW), "NF-TCP-002")
    _err(_cli(r2, "preview", "--old", OLD, "--new", NEW), "NF-TCP-002")
    r3 = tmp_path / "r3"
    shutil.copytree(FX_ROOT, r3)
    (r3 / "term-protection.json").unlink()
    _app_err(lambda: tc.preview(r3, OLD, NEW), "NF-TCP-002")
    r4 = tmp_path / "r4"
    shutil.copytree(FX_ROOT, r4)
    p4 = r4 / "term-protection.json"
    p4.write_bytes(b'{"schema":"nf-term-protection/1","protected_phrases":[],"locked_terms":[],"extra":1}\n')
    _app_err(lambda: tc.preview(r4, OLD, NEW), "NF-TCP-001")
    p4.write_bytes(b"not json\n")
    _app_err(lambda: tc.preview(r4, OLD, NEW), "NF-TCP-001")
    p4.write_bytes((json.dumps({"schema": "nf-term-protection/1", "protected_phrases": [{"phrase": "x", "reason": "r"}, {"phrase": "x", "reason": "r2"}], "locked_terms": []}, ensure_ascii=False) + "\n").encode("utf-8"))
    _app_err(lambda: tc.preview(r4, OLD, NEW), "NF-TCP-001")
    r5 = tmp_path / "r5"
    shutil.copytree(FX_ROOT, r5)
    (r5 / "term-docs" / "bad.txt").write_bytes(b"\xff\xfe\x00bad\n")
    _app_err(lambda: tc.preview(r5, OLD, NEW), "NF-TCP-001")


# Q07
def test_q07_missing_or_bad_decisions_and_write_gate_reject_zero_write(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    plan = tc.preview(root, OLD, NEW)
    before = _tree(root)
    full = dict(EXAMPLES["decisions"])
    replaceable_ids = [o["id"] for o in plan["occurrences"] if o["classification"] == "replaceable"]
    assert set(full) == {o["id"] for o in plan["occurrences"]}
    missing = dict(full)
    drop = replaceable_ids[0]
    missing.pop(drop)
    e = _app_err(lambda: _apply(root, plan, missing), "NF-TCP-003")
    assert drop in e.message
    _app_err(lambda: _apply(root, plan, None), "NF-TCP-003")
    _app_err(lambda: _apply(root, plan, ["replace"]), "NF-TCP-003")
    bad1 = dict(full); bad1["occ_9999"] = "replace"
    _app_err(lambda: _apply(root, plan, bad1), "NF-TCP-003")
    bad2 = dict(full); bad2[replaceable_ids[0]] = "maybe"
    _app_err(lambda: _apply(root, plan, bad2), "NF-TCP-003")
    bad3 = dict(full); bad3["extra_key"] = "keep"
    _app_err(lambda: _apply(root, plan, bad3), "NF-TCP-003")
    bad4 = dict(full); bad4[replaceable_ids[0]] = None
    _app_err(lambda: _apply(root, plan, bad4), "NF-TCP-003")
    for kw in (dict(confirm=False), dict(by=None), dict(by=""), dict(reason=None), dict(reason="")):
        _app_err(lambda kw=kw: _apply(root, plan, full, **kw), "NF-TCP-003")
    _app_err(lambda: _apply(root, plan, full, at="not-a-time"), "NF-TCP-001")
    _app_err(lambda: _apply(root, plan, full, by="x" * 81), "NF-TCP-001")
    _app_err(lambda: _apply(root, plan, full, reason="y" * 301), "NF-TCP-001")
    _app_err(lambda: _apply(root, plan, full, expect_plan_digest="0" * 64), "NF-TCP-005")
    assert _tree(root) == before
    assert not any(root.joinpath(d).exists() for d in ("term-change-plans", "term-change-receipts", "term-change-undos"))
    plan_f = _save_json(tmp_path, "plan.json", plan)
    dec_f = _save_json(tmp_path, "dec.json", full)
    _err(_cli(root, "apply", "--plan", str(plan_f), "--decisions", str(dec_f), "--by", BY, "--reason", REASON), "NF-TCP-003")
    _err(_cli(root, "apply", "--plan", str(plan_f), "--confirm", "--by", BY, "--reason", REASON), "NF-TCP-003")
    _err(_cli(root, "apply", "--plan", str(plan_f), "--decisions", str(tmp_path / "nope.json"), "--confirm", "--by", BY, "--reason", REASON), "NF-TCP-002")
    _err(_cli(root, "apply", "--plan", str(plan_f), "--decisions", "{bad json", "--confirm", "--by", BY, "--reason", REASON), "NF-TCP-001")
    _err(_cli(root, "apply", "--plan", str(plan_f), "--decisions", str(dec_f), "--confirm", "--by", BY, "--reason", ""), "NF-TCP-003")
    assert _tree(root) == before
    res = _ok(_cli(root, "apply", "--plan", str(plan_f), "--decisions", "-", "--confirm", "--by", BY, "--reason", REASON,
                   "--at", AT, stdin=(json.dumps(full, ensure_ascii=False)).encode("utf-8")), "nf-term-change-apply-result/1")
    assert res["receipt_id"] == EXAMPLES["apply"]["receipt_id"]


# Q08
def test_q08_keep_honored_and_unselected_files_unchanged(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    plan = tc.preview(root, OLD, NEW)
    decisions = dict(EXAMPLES["decisions"])
    keep_user = [oid for oid, v in decisions.items() if v == "keep" and next(o for o in plan["occurrences"] if o["id"] == oid)["classification"] == "replaceable"]
    assert keep_user == ["occ_0010", "occ_0027", "occ_0039"]
    before = _docs_files(root)
    res = _apply(root, plan, decisions)
    _schema("nf-term-change-apply-result.schema.json", res)
    assert res["summary"] == {"occurrences": 39, "replaced": 14, "kept": 25, "protected": 22, "files_changed": 3}
    replace_ids = {oid for oid, v in decisions.items() if v == "replace"}
    expected = _expected_after(before, plan, replace_ids)
    after = _docs_files(root)
    for rel, text in expected.items():
        assert after[rel] == text.encode("utf-8"), rel
    for rel in after:
        orig_text = before[rel].decode("utf-8")
        orig_n = [o["range"]["start"] for o in plan["occurrences"] if o["path"] == rel]
        rep_n = sum(1 for o in plan["occurrences"] if o["path"] == rel and o["id"] in replace_ids)
        new_text = after[rel].decode("utf-8")
        assert new_text.count(OLD) == len(orig_n) - rep_n
        assert new_text.count(NEW) == orig_text.count(NEW) + rep_n
    g = after["term-docs/guide.md"].decode("utf-8").split("\n")
    assert g[6].startswith("主数据是企业内") and "基准数据需要统一口径" in g[6]
    r = after["term-docs/reference.md"].decode("utf-8").split("\n")
    assert r[2] == "本文件记录主数据的引用方式与历史决定。"
    assert r[17].endswith("以主数据为准。") and r[17].startswith("普通句子：基准数据与基准数据并存时，")
    rec = tc.show(root, res["receipt_id"])["receipt"]
    rows = {d["occurrence"]: d for d in rec["decisions"]}
    for oid in keep_user:
        assert rows[oid]["decision"] == "keep" and rows[oid]["applied"] is False and rows[oid]["reason"] == "user: keep"
        assert oid in rec["kept"] and oid not in rec["applied"]
    for oid in replace_ids:
        assert rows[oid]["decision"] == "replace" and rows[oid]["applied"] is True and "reason" not in rows[oid]
        assert oid in rec["applied"]
    r2 = tmp_path / "root2"
    shutil.copytree(FX_ROOT, r2)
    plan2 = tc.preview(r2, OLD, NEW)
    only = {"occ_0001", "occ_0002"}
    dec2 = _decisions_for(plan2, replace_only=only)
    before2 = _docs_files(r2)
    res2 = _apply(r2, plan2, dec2)
    after2 = _docs_files(r2)
    assert after2["term-docs/guide.md"] == before2["term-docs/guide.md"]
    assert after2["term-docs/reference.md"] == before2["term-docs/reference.md"]
    assert after2["term-docs/glossary.txt"] != before2["term-docs/glossary.txt"]
    assert [c["path"] for c in res2["changes"]] == ["term-docs/glossary.txt"] and res2["summary"]["replaced"] == 2
    assert res2["summary"]["kept"] == 37 and res2["summary"]["protected"] == 22
    assert after2["term-docs/glossary.txt"].decode("utf-8").count(NEW) == 1 + 2


# Q09
def test_q09_replace_applies_only_selected_replaceable(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    plan = tc.preview(root, OLD, NEW)
    chosen = ["occ_0007", "occ_0022", "occ_0023", "occ_0024", "occ_0038"]
    decisions = _decisions_for(plan, replace_only=chosen)
    assert decisions["occ_0007"] == "replace" and decisions["occ_0010"] == "keep"
    before = _docs_files(root)
    plan_f = _save_json(tmp_path, "plan.json", plan)
    dec_f = _save_json(tmp_path, "dec.json", decisions)
    res = _ok(_cli(root, "apply", "--plan", str(plan_f), "--decisions", str(dec_f), "--confirm", "--by", BY,
                   "--reason", REASON, "--at", AT), "nf-term-change-apply-result/1")
    assert res["summary"] == {"occurrences": 39, "replaced": 5, "kept": 34, "protected": 22, "files_changed": 2}
    assert [c["path"] for c in res["changes"]] == ["term-docs/guide.md", "term-docs/reference.md"]
    assert [c["replaced"] for c in res["changes"]] == [4, 1]
    after = _docs_files(root)
    expected = _expected_after(before, plan, set(chosen))
    for rel in expected:
        assert after[rel] == expected[rel].encode("utf-8"), rel
    assert after["term-docs/glossary.txt"] == before["term-docs/glossary.txt"]
    gtext = after["term-docs/guide.md"].decode("utf-8")
    assert gtext.startswith("# 基准数据迁移指南\n")
    assert "基准数据平台" not in gtext and "主数据平台" in gtext
    g_lines = gtext.split("\n")
    assert "1. 清点基准数据资产，登记基准数据责任人。" == g_lines[25]
    assert "2. 把基准数据写入基准库；主数据校验通过后再下线旧表。" == g_lines[26]
    rtext = after["term-docs/reference.md"].decode("utf-8")
    assert rtext.split("\n")[17] == "普通句子：基准数据与基准数据并存时，以主数据为准。"
    assert "[[主数据#定义]]" in gtext and "[[主数据标准]]" in gtext and "[[guide#主数据]]" in rtext
    assert (TICK + "主数据.owner" + TICK) in gtext
    assert "master_主数据_id" in gtext and "legacy主数据Key" in gtext
    assert '{"term": "主数据", "owner": "data-office"}' in gtext
    pp = root / res["plan_path"]
    rp = root / res["receipt_path"]
    assert pp.read_bytes() == canonical_bytes(plan) + b"\n"
    rec_disk = json.loads(rp.read_text(encoding="utf-8"))
    assert rp.read_bytes() == canonical_bytes(rec_disk) + b"\n"
    _schema("nf-term-change-receipt.schema.json", rec_disk)
    assert [c["path"] for c in rec_disk["changes"]] == ["term-docs/guide.md", "term-docs/reference.md"]
    assert rec_disk["changes"][0]["replaced"] == ["occ_0007", "occ_0022", "occ_0023", "occ_0024"]
    assert rec_disk["changes"][1]["replaced"] == ["occ_0038"]
    assert rec_disk["changes"][0]["before_sha256"] == sha256_hex(before["term-docs/guide.md"])
    assert rec_disk["changes"][0]["after_sha256"] == sha256_hex(after["term-docs/guide.md"])
    r2 = tmp_path / "root2"
    shutil.copytree(FX_ROOT, r2)
    res_cli = _ok(_cli(r2, "apply", "--old", OLD, "--new", NEW, "--decisions", str(dec_f), "--confirm", "--by", BY,
                       "--reason", REASON, "--at", AT), "nf-term-change-apply-result/1")
    r3 = tmp_path / "root3"
    shutil.copytree(FX_ROOT, r3)
    res_mod = _apply(r3, tc.preview(r3, OLD, NEW), decisions)
    assert res_cli["receipt_id"] == res_mod["receipt_id"] and res_cli["receipt_digest"] == res_mod["receipt_digest"]
    assert res_cli["apply_digest"] == res_mod["apply_digest"] and res_cli["post_root_digest"] == res_mod["post_root_digest"]
    assert _docs_files(r2) == _docs_files(r3)
    r4 = tmp_path / "root4"
    shutil.copytree(FX_ROOT, r4)
    _err(_cli(r4, "apply", "--old", OLD, "--new", NEW, "--decisions", str(dec_f), "--confirm", "--by", BY,
              "--reason", REASON, "--expect-plan-digest", "0" * 64), "NF-TCP-005")
    assert not (r4 / "term-change-receipts").exists()
    _ok(_cli(r4, "apply", "--old", OLD, "--new", NEW, "--decisions", str(dec_f), "--confirm", "--by", BY,
             "--reason", REASON, "--expect-plan-digest", plan["plan_digest"], "--at", AT), "nf-term-change-apply-result/1")


# Q10
def test_q10_protected_cannot_replace_and_stays_intact(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    plan = tc.preview(root, OLD, NEW)
    before = _tree(root)
    base = dict(EXAMPLES["decisions"])
    prot = [o for o in plan["occurrences"] if o["classification"] == "protected"]
    assert len({o["protected_kind"] for o in prot}) == 6
    seen_kinds = set()
    for o in prot:
        if o["protected_kind"] in seen_kinds:
            continue
        seen_kinds.add(o["protected_kind"])
        bad = dict(base); bad[o["id"]] = "replace"
        e = _app_err(lambda bad=bad: _apply(root, plan, bad), "NF-TCP-003")
        assert o["id"] in e.message and "protected" in e.message
        assert _tree(root) == before
        _err(_cli(root, "apply", "--old", OLD, "--new", NEW, "--decisions", json.dumps(bad, ensure_ascii=False),
                  "--confirm", "--by", BY, "--reason", REASON), "NF-TCP-003")
        assert _tree(root) == before
    assert seen_kinds == set(KINDS)
    assert not any(root.joinpath(d).exists() for d in ("term-change-plans", "term-change-receipts", "term-change-undos"))
    decisions = _decisions_for(plan, keep=())
    for o in prot:
        decisions.pop(o["id"])
    assert all(o["id"] not in decisions for o in prot)
    orig_docs = _docs_files(root)
    res = _apply(root, plan, decisions)
    assert res["summary"]["replaced"] == 17 and res["summary"]["protected"] == 22 and res["summary"]["kept"] == 22
    rec = tc.show(root, res["receipt_id"])["receipt"]
    rows = {d["occurrence"]: d for d in rec["decisions"]}
    assert set(rows) == {o["id"] for o in plan["occurrences"]}
    for o in prot:
        row = rows[o["id"]]
        assert row["classification"] == "protected" and row["decision"] == "keep" and row["applied"] is False
        assert row["protected_kind"] == o["protected_kind"] and row["reason"] == o["reason"]
        assert o["id"] in rec["kept"] and o["id"] not in rec["applied"]
        assert row["range"] == {"start": o["range"]["start"], "end": o["range"]["end"]}
    assert rec["applied"] == [o["id"] for o in plan["occurrences"] if o["classification"] == "replaceable"]
    after = _docs_files(root)
    expected = _expected_after(orig_docs, plan, {o["id"] for o in plan["occurrences"] if o["classification"] == "replaceable"})
    for rel in expected:
        assert after[rel] == expected[rel].encode("utf-8"), rel
    alltext = "\n".join(v.decode("utf-8") for v in after.values())
    for token in ("主数据平台", "主数据治理白皮书", "主数据标准", "[[主数据#定义]]", "[[主数据标准]]", "[[guide#主数据]]",
                  "master_主数据_id", "legacy主数据Key", TICK + "主数据.owner" + TICK,
                  TICK + "主数据_id" + TICK, TICK + "api.主数据" + TICK, '{"term": "主数据", "owner": "data-office"}'):
        assert token in alltext, token
    # 原文 reference.md 第 7 行本就含「基准数据平台」反例；保护后不得新增专名被改的痕迹
    assert "基准数据治理白皮书" not in alltext and "基准数据标准" not in alltext
    assert alltext.count("基准数据平台") == 1 and alltext.count("主数据平台") == 4 and alltext.count("主数据治理白皮书") == 3
    r2 = tmp_path / "root2"
    shutil.copytree(FX_ROOT, r2)
    plan2 = tc.preview(r2, OLD, NEW)
    dec2 = _decisions_for(plan2, replace_only={"occ_0001"})
    res2 = _apply(r2, plan2, dec2)
    assert res2["summary"]["replaced"] == 1 and res2["summary"]["protected"] == 22
    r3 = tmp_path / "root3"
    (r3 / "term-docs").mkdir(parents=True)
    shutil.copy(FX_ROOT / "term-protection.json", r3 / "term-protection.json")
    only_bytes = ("专有产品 主数据平台 与 " + TICK + "主数据" + TICK + " 不改。\n").encode("utf-8")
    (r3 / "term-docs" / "only.md").write_bytes(only_bytes)
    plan3 = tc.preview(r3, OLD, NEW)
    assert plan3["summary"]["replaceable"] == 0 and plan3["summary"]["protected"] == 2
    _app_err(lambda: _apply(r3, plan3, {"occ_0001": "keep"}), "NF-TCP-003")
    assert (r3 / "term-docs" / "only.md").read_bytes() == only_bytes


# Q11
def test_q11_receipt_verify_show_list_schema_and_digests(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    original = _docs_files(root)
    plan = tc.preview(root, OLD, NEW)
    decisions = dict(EXAMPLES["decisions"])
    res = _apply(root, plan, decisions)
    _schema("nf-term-change-apply-result.schema.json", res)
    assert res["receipt_id"] == EXAMPLES["apply"]["receipt_id"] and res["receipt_digest"] == EXAMPLES["apply"]["receipt_digest"]
    assert res["apply_digest"] == EXAMPLES["apply"]["apply_digest"]
    assert res["post_root_digest"] == EXAMPLES["apply"]["post_root_digest"]
    assert res["plan_path"] == "term-change-plans/" + plan["id"] + ".json"
    assert res["receipt_path"] == "term-change-receipts/" + res["receipt_id"] + ".json"
    shown = _ok(_cli(root, "show", res["receipt_id"]), "nf-term-change-show.schema.json")
    assert shown["target_kind"] == "receipt" and shown["status"] == "applied"
    rec = shown["receipt"]
    _schema("nf-term-change-receipt.schema.json", rec)
    _schema("nf-term-change-plan.schema.json", shown["plan"])
    assert shown["undo"] is None
    assert shown["show_digest"] == digest({k: v for k, v in shown.items() if k != "show_digest"})
    assert rec["plan_id"] == plan["id"] and rec["plan_digest"] == plan["plan_digest"]
    assert rec["old_term"] == OLD and rec["new_term"] == NEW and rec["root_digest"] == plan["root_digest"]
    assert rec["by"] == BY and rec["at"] == AT and rec["reason"] == REASON
    assert len(rec["decisions"]) == 39
    assert rec["applied"] == EXAMPLES["apply"]["applied"] and rec["kept"] == EXAMPLES["apply"]["kept"]
    assert len(rec["applied"]) == 14 and len(rec["kept"]) == 25
    assert rec["receipt_digest"] == digest({k: v for k, v in rec.items() if k != "receipt_digest"})
    assert rec["id"] == "tcr_" + digest({k: v for k, v in rec.items() if k not in ("id", "receipt_digest")})[:16]
    pre = rec["pre_state"]
    assert pre["root_digest"] == plan["root_digest"] == rec["root_digest"]
    assert [d["path"] for d in pre["docs"]] == sorted(original)
    for d in pre["docs"]:
        raw = base64.b64decode(d["content_b64"])
        assert raw == original[d["path"]] and d["sha256"] == sha256_hex(raw) and d["bytes"] == len(raw)
    praw = base64.b64decode(pre["protection"]["content_b64"])
    assert praw == (FX_ROOT / "term-protection.json").read_bytes()
    assert pre["protection"]["sha256"] == sha256_hex(praw) and pre["protection"]["path"] == "term-protection.json"
    post = rec["post_state"]
    assert post["root_digest"] == res["post_root_digest"]
    for d in post["docs"]:
        raw = _docs_files(root)[d["path"]]
        assert d["sha256"] == sha256_hex(raw) and d["bytes"] == len(raw)
    assert len(rec["changes"]) == 3
    for c in rec["changes"]:
        assert c["before_sha256"] == sha256_hex(original[c["path"]])
        assert c["after_sha256"] == sha256_hex(_docs_files(root)[c["path"]])
        assert len(c["replaced"]) >= 1
    v_all = _ok(_cli(root, "verify"), "nf-term-change-verify.schema.json")
    assert v_all["scope"] == {"kind": "all"}
    assert v_all["verified"] is True and v_all["counts"] == {"plans": 1, "receipts": 1, "undos": 0, "stale": 0, "invalid": 0}
    assert [(i["kind"], i["state"]) for i in v_all["items"]] == [("plan", "applied"), ("receipt", "applied")]
    assert v_all["current_root_digest"] == res["post_root_digest"]
    assert v_all["verify_digest"] == digest({k: v for k, v in v_all.items() if k != "verify_digest"})
    v_rec = _ok(_cli(root, "verify", res["receipt_id"]), "nf-term-change-verify.schema.json")
    assert v_rec["scope"] == {"kind": "receipt", "target": res["receipt_id"]}
    assert v_rec["items"][0]["kind"] == "receipt" and v_rec["items"][0]["state"] == "applied" and v_rec["counts"]["stale"] == 0
    v_plan = _ok(_cli(root, "verify", plan["id"]), "nf-term-change-verify.schema.json")
    assert v_plan["scope"]["kind"] == "plan" and v_plan["items"][0]["state"] == "applied"
    _err(_cli(root, "verify", "--plan", str(_save_json(tmp_path, "plan.json", plan))), "NF-TCP-005")
    p2 = tc.preview(root, OLD, NEW)
    assert p2["plan_digest"] != plan["plan_digest"]
    v2 = tc.verify(root, plan=p2)
    assert v2["verified"] is True and v2["scope"]["kind"] == "plan_input"
    v2c = _ok(_cli(root, "verify", "--plan", str(_save_json(tmp_path, "plan2.json", p2))), "nf-term-change-verify.schema.json")
    assert v2c["scope"] == {"kind": "plan_input"}
    sp = _ok(_cli(root, "show", plan["id"]), "nf-term-change-show.schema.json")
    assert sp["target_kind"] == "plan" and sp["status"] == "applied" and sp["receipt"]["id"] == rec["id"]
    _err(_cli(root, "show", "tcp_" + "0" * 16), "NF-TCP-002")
    _err(_cli(root, "show", "nope"), "NF-TCP-001")
    _err(_cli(root, "show", "tcr_" + "0" * 16), "NF-TCP-002")
    lst = _ok(_cli(root, "list"), "nf-term-change-list.schema.json")
    assert lst["counts"] == {"plans": 1, "receipts": 1, "undos": 0, "invalid": 0}
    assert lst["plans"][0]["status"] == "applied" and lst["receipts"][0]["status"] == "applied"
    assert lst["plans"][0]["occurrences"] == 39 and lst["plans"][0]["protected"] == 22
    assert lst["receipts"][0]["replaced"] == 14 and lst["receipts"][0]["kept"] == 25
    assert lst["list_digest"] == digest({k: v for k, v in lst.items() if k != "list_digest"})
    snap = _tree(root)
    _ok(_cli(root, "show", res["receipt_id"]))
    _ok(_cli(root, "list"))
    _ok(_cli(root, "verify"))
    assert _tree(root) == snap


# Q12
def test_q12_undo_restores_exact_bytes_and_keeps_history(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    before = _tree(root)
    plan = tc.preview(root, OLD, NEW)
    res = _apply(root, plan, dict(EXAMPLES["decisions"]))
    rid = res["receipt_id"]
    rec_bytes = (root / res["receipt_path"]).read_bytes()
    plan_bytes = (root / res["plan_path"]).read_bytes()
    after_apply = _tree(root)
    assert after_apply != before
    _err(_cli(root, "undo", rid), "NF-TCP-003")
    _err(_cli(root, "undo", rid, "--by", "x", "--reason", "y"), "NF-TCP-003")
    assert _tree(root) == after_apply
    u = _ok(_cli(root, "undo", rid, "--confirm", "--by", EXAMPLES["undo"]["by"], "--at", EXAMPLES["undo"]["at"],
                "--reason", EXAMPLES["undo"]["reason"]), "nf-term-change-undo-result.schema.json")
    assert u["receipt_id"] == rid and u["receipt_digest"] == res["receipt_digest"] == EXAMPLES["apply"]["receipt_digest"]
    assert u["undo_id"] == EXAMPLES["undo"]["undo_id"] and u["undo_digest"] == EXAMPLES["undo"]["undo_digest"]
    assert u["restored_root_digest"] == plan["root_digest"] == EXAMPLES["root_digest"]
    assert u["undo_path"] == "term-change-undos/" + rid + ".json"
    assert _docs_files(root) == {k: v for k, v in before.items() if k.startswith("term-docs/")}
    assert _tree(root)["term-protection.json"] == before["term-protection.json"]
    assert (root / res["receipt_path"]).read_bytes() == rec_bytes
    assert (root / res["plan_path"]).read_bytes() == plan_bytes
    undo_path = root / "term-change-undos" / (rid + ".json")
    assert undo_path.is_file()
    undo_rec = json.loads(undo_path.read_text(encoding="utf-8"))
    _schema("nf-term-change-undo.schema.json", undo_rec)
    assert undo_rec["id"] == u["undo_id"] and undo_rec["receipt_id"] == rid and undo_rec["receipt_digest"] == res["receipt_digest"]
    assert undo_rec["restored_root_digest"] == plan["root_digest"]
    assert undo_path.read_bytes() == canonical_bytes(undo_rec) + b"\n"
    sr = _ok(_cli(root, "show", rid), "nf-term-change-show.schema.json")
    assert sr["status"] == "undone" and sr["receipt"]["id"] == rid and sr["undo"]["id"] == u["undo_id"]
    assert sr["current_root_digest"] == plan["root_digest"]
    su = _ok(_cli(root, "show", u["undo_id"]), "nf-term-change-show.schema.json")
    assert su["target_kind"] == "undo" and su["status"] == "undone"
    vr = _ok(_cli(root, "verify", rid), "nf-term-change-verify.schema.json")
    assert vr["items"][0]["state"] == "undone" and vr["counts"]["undos"] == 1
    vu = _ok(_cli(root, "verify", u["undo_id"]), "nf-term-change-verify.schema.json")
    assert vu["scope"] == {"kind": "undo", "target": u["undo_id"]} and vu["items"][0]["state"] == "undone"
    va = _ok(_cli(root, "verify"), "nf-term-change-verify.schema.json")
    assert va["counts"] == {"plans": 1, "receipts": 1, "undos": 1, "stale": 0, "invalid": 0}
    assert [i["state"] for i in va["items"]] == ["undone", "undone", "undone"]
    lst = _ok(_cli(root, "list"), "nf-term-change-list.schema.json")
    assert lst["counts"] == {"plans": 1, "receipts": 1, "undos": 1, "invalid": 0}
    assert lst["plans"][0]["status"] == "undone" and lst["receipts"][0]["status"] == "undone"
    assert lst["undos"][0]["id"] == u["undo_id"] and lst["undos"][0]["receipt_id"] == rid
    snap = _tree(root)
    _app_err(lambda: _undo(root, rid), "NF-TCP-003")
    _err(_cli(root, "undo", rid, "--confirm"), "NF-TCP-003")
    assert _tree(root) == snap
    r2 = tmp_path / "root2"
    shutil.copytree(FX_ROOT, r2)
    g = r2 / "term-docs" / "guide.md"
    raw = g.read_bytes()
    marker = "## 迁移步骤\n".encode("utf-8")
    odd_extra = "## 迁移步骤  \t \n\n主数据  \t 出现  \n".encode("utf-8")
    odd = raw.replace(marker, odd_extra).rstrip(b"\n")
    g.write_bytes(odd)
    gl = r2 / "term-docs" / "glossary.txt"
    gl.write_bytes(gl.read_bytes().replace(b"\n", b"\r\n"))
    before2 = _tree(r2)
    plan2 = tc.preview(r2, OLD, NEW)
    assert plan2["summary"]["docs"] == 3 and plan2["summary"]["occurrences"] == 40
    dec2 = _decisions_for(plan2)
    res2 = _apply(r2, plan2, dec2)
    assert _docs_files(r2) != {k: v for k, v in before2.items() if k.startswith("term-docs/")}
    _undo(r2, res2["receipt_id"])
    assert _docs_files(r2) == {k: v for k, v in before2.items() if k.startswith("term-docs/")}
    assert _tree(r2)["term-protection.json"] == before2["term-protection.json"]
    assert "  \t 出现  ".encode("utf-8") in (r2 / "term-docs" / "guide.md").read_bytes()
    assert b"\r\n" in (r2 / "term-docs" / "glossary.txt").read_bytes()
    assert not (r2 / "term-docs" / "guide.md").read_bytes().endswith(b"\n")


# Q13
def test_q13_stale_tamper_and_fail_closed_zero_write(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    plan = tc.preview(root, OLD, NEW)
    dec = dict(EXAMPLES["decisions"])
    res = _apply(root, plan, dec)
    rid = res["receipt_id"]
    r_stale = tmp_path / "r_stale"
    shutil.copytree(root, r_stale)
    g = r_stale / "term-docs" / "guide.md"
    post_bytes = g.read_bytes()
    g.write_bytes(post_bytes + "改动后的一行\n".encode("utf-8"))
    dirty = _tree(r_stale)
    _app_err(lambda: _undo(r_stale, rid), "NF-TCP-005")
    _err(_cli(r_stale, "undo", rid, "--confirm"), "NF-TCP-005")
    assert _tree(r_stale) == dirty
    assert not (r_stale / "term-change-undos").exists()
    _err(_cli(r_stale, "verify", rid), "NF-TCP-005")
    _err(_cli(r_stale, "verify", plan["id"]), "NF-TCP-005")
    shown = _ok(_cli(r_stale, "show", rid), "nf-term-change-show.schema.json")
    assert shown["status"] == "stale"
    lst = _ok(_cli(r_stale, "list"), "nf-term-change-list.schema.json")
    assert lst["plans"][0]["status"] == "stale" and lst["receipts"][0]["status"] == "stale"
    g.write_bytes(post_bytes)
    u = _undo(r_stale, rid)
    assert u["undone"] is True
    v_ok = _ok(_cli(r_stale, "verify", rid), "nf-term-change-verify.schema.json")
    assert v_ok["items"][0]["state"] == "undone"
    g.write_bytes(post_bytes + "撤销后又改\n".encode("utf-8"))
    _err(_cli(r_stale, "verify", rid), "NF-TCP-005")
    _err(_cli(r_stale, "verify", u["undo_id"]), "NF-TCP-005")
    _err(_cli(r_stale, "undo", rid, "--confirm"), "NF-TCP-003")
    _app_err(lambda: tc.verify(r_stale, plan=plan), "NF-TCP-005")
    r2 = tmp_path / "r2"
    shutil.copytree(FX_ROOT, r2)
    plan2 = tc.preview(r2, OLD, NEW)
    (r2 / "term-docs" / "glossary.txt").write_bytes((r2 / "term-docs" / "glossary.txt").read_bytes() + b"new line\n")
    dirty2 = _tree(r2)
    _app_err(lambda: _apply(r2, plan2, _decisions_for(plan2)), "NF-TCP-005")
    _err(_cli(r2, "apply", "--plan", str(_save_json(tmp_path, "p2.json", plan2)), "--decisions", str(_save_json(tmp_path, "d2.json", dec)),
              "--confirm", "--by", BY, "--reason", REASON), "NF-TCP-005")
    assert _tree(r2) == dirty2
    assert not any((r2 / d).exists() for d in ("term-change-plans", "term-change-receipts", "term-change-undos"))
    r3 = tmp_path / "r3"
    shutil.copytree(FX_ROOT, r3)
    plan3 = tc.preview(r3, OLD, NEW)
    pp = r3 / "term-protection.json"
    cfg = json.loads(pp.read_text(encoding="utf-8"))
    cfg["locked_terms"].append({"term": "基准库", "reason": "新增锁定"})
    pp.write_bytes((json.dumps(cfg, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    dirty3 = _tree(r3)
    _app_err(lambda: _apply(r3, plan3, _decisions_for(plan3)), "NF-TCP-005")
    assert _tree(r3) == dirty3
    snap = _tree(root)
    _app_err(lambda: _apply(root, plan, dec), "NF-TCP-003")
    _err(_cli(root, "apply", "--plan", str(_save_json(tmp_path, "p.json", plan)), "--decisions", str(_save_json(tmp_path, "d.json", dec)),
              "--confirm", "--by", BY, "--reason", REASON), "NF-TCP-003")
    assert _tree(root) == snap
    r4 = tmp_path / "r4"
    shutil.copytree(FX_ROOT, r4)
    plan4 = tc.preview(r4, OLD, NEW)
    dirty4 = _tree(r4)
    t1 = copy.deepcopy(plan4)
    t1["occurrences"][0]["context"] = "篡改上下文 主数据"
    _app_err(lambda: _apply(r4, t1, _decisions_for(plan4)), "NF-TCP-004")
    t2 = copy.deepcopy(plan4)
    t2["plan_digest"] = "0" * 64
    _app_err(lambda: _apply(r4, t2, _decisions_for(plan4)), "NF-TCP-004")
    t3 = _resign_plan(t1)
    assert t3["plan_digest"] != plan4["plan_digest"]
    _app_err(lambda: _apply(r4, t3, _decisions_for(plan4)), "NF-TCP-004")
    t4 = copy.deepcopy(plan4)
    t4 = copy.deepcopy(plan4)
    t4["occurrences"][0]["classification"] = "protected"
    _app_err(lambda: _apply(r4, t4, _decisions_for(plan4)), "NF-TCP-004")
    _err(_cli(r4, "apply", "--plan", str(_save_json(tmp_path, "t3.json", t3)), "--decisions", str(_save_json(tmp_path, "d4.json", _decisions_for(plan4))),
              "--confirm", "--by", BY, "--reason", REASON), "NF-TCP-004")
    _err(_cli(r4, "verify", "--plan", str(_save_json(tmp_path, "t4.json", t4))), "NF-TCP-004")
    assert _tree(r4) == dirty4
    assert not any((r4 / d).exists() for d in ("term-change-plans", "term-change-receipts", "term-change-undos"))
    r5 = tmp_path / "r5"
    shutil.copytree(root, r5)
    rec_path = r5 / "term-change-receipts" / (rid + ".json")
    rec_obj = json.loads(rec_path.read_text(encoding="utf-8"))
    rec_obj["by"] = "mallory"
    rec_path.write_bytes((json.dumps(rec_obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    dirty5 = _tree(r5)
    _app_err(lambda: tc.verify(r5, rid), "NF-TCP-004")
    _app_err(lambda: tc.undo(r5, rid, confirm=True), "NF-TCP-004")
    _app_err(lambda: tc.show(r5, rid), "NF-TCP-004")
    lst5 = tc.list_all(r5)
    assert lst5["counts"]["invalid"] >= 1 and any(i["kind"] == "receipt" for i in lst5["invalid"])
    assert _tree(r5) == dirty5
    r6 = tmp_path / "r6"
    shutil.copytree(root, r6)
    rec6 = json.loads((r6 / "term-change-receipts" / (rid + ".json")).read_text(encoding="utf-8"))
    bad = copy.deepcopy(rec6)
    target_row = next(d for d in bad["decisions"] if d["occurrence"] == "occ_0010")
    target_row["decision"] = "replace"
    target_row["applied"] = True
    target_row.pop("reason", None)
    bad = _resign_receipt(bad)
    assert bad["id"] != rid
    (r6 / "term-change-receipts" / (bad["id"] + ".json")).write_bytes(canonical_bytes(bad) + b"\n")
    _app_err(lambda: tc.verify(r6, bad["id"]), "NF-TCP-004")
    r7 = tmp_path / "r7"
    shutil.copytree(root, r7)
    plan_path = r7 / "term-change-plans" / (plan["id"] + ".json")
    po = json.loads(plan_path.read_text(encoding="utf-8"))
    po["old_term"] = "被改的旧术语"
    plan_path.write_bytes((json.dumps(po, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    _app_err(lambda: tc.verify(r7, rid), "NF-TCP-004")
    _app_err(lambda: tc.undo(r7, rid, confirm=True), "NF-TCP-004")
    r8 = tmp_path / "r8"
    shutil.copytree(root, r8)
    (r8 / "term-change-plans" / "tcp_0000000000000000.json").write_bytes(b"not json")
    _app_err(lambda: tc.verify(r8), "NF-TCP-004")
    lst8 = tc.list_all(r8)
    assert lst8["counts"]["invalid"] == 1 and lst8["invalid"][0]["kind"] == "plan"
    assert lst8["counts"]["receipts"] == 1


# Q14
def test_q14_performance_determinism_regression_lf(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "perf-root"
    (root / "term-docs").mkdir(parents=True)
    shutil.copy(FX_ROOT / "term-protection.json", root / "term-protection.json")
    n_docs, n_lines = 40, 10
    for i in range(n_docs):
        lines = ["# 文档 %02d" % i, ""]
        for j in range(n_lines):
            lines.append("第%d段：主数据、主数据与主数据；主数据平台保持不变。" % j)
        lines.append("")
        (root / "term-docs" / ("doc-%02d.md" % i)).write_bytes("\n".join(lines).encode("utf-8"))
    t0 = time.perf_counter()
    plan = tc.preview(root, OLD, NEW)
    dt = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_29_e2e.dt.max", budget_ms=8000.0, metric="max", samples_ms=[(dt) * 1000.0], environment=_perf_env))
    assert plan["summary"]["occurrences"] == n_docs * n_lines * 4 == 1600
    assert plan["summary"]["replaceable"] == 1200 and plan["summary"]["protected"] == 400
    assert plan["summary"]["protected_by_kind"] == {"proper_name": 400}
    _schema("nf-term-change-plan.schema.json", plan)
    again = tc.preview(root, OLD, NEW)
    assert again["plan_digest"] == plan["plan_digest"] and again["id"] == plan["id"]
    assert [o["id"] for o in plan["occurrences"][:4]] == ["occ_0001", "occ_0002", "occ_0003", "occ_0004"]
    decisions = _decisions_for(plan)
    plan_f = _save_json(tmp_path, "perf-plan.json", plan)
    dec_f = _save_json(tmp_path, "perf-dec.json", decisions)
    t1 = time.perf_counter()
    res = _ok(_cli(root, "apply", "--plan", str(plan_f), "--decisions", str(dec_f), "--confirm", "--by", "perf-owner",
                   "--reason", "性能夹具：批量替换主数据→基准数据", "--at", AT), "nf-term-change-apply-result/1")
    dt1 = time.perf_counter() - t1
    perf_results.append(perf_gate.check_samples("v7_29_e2e.dt1.max", budget_ms=20000.0, metric="max", samples_ms=[(dt1) * 1000.0], environment=_perf_env))
    assert res["summary"] == {"occurrences": 1600, "replaced": 1200, "kept": 400, "protected": 400, "files_changed": n_docs}
    sample = (root / "term-docs" / "doc-00.md").read_text(encoding="utf-8")
    assert sample.count(NEW) == 30 and "基准数据平台" not in sample and "主数据平台" in sample
    t2 = time.perf_counter()
    v = _ok(_cli(root, "verify"), "nf-term-change-verify.schema.json")
    vu = _ok(_cli(root, "undo", res["receipt_id"], "--confirm", "--by", "perf-owner", "--at", AT, "--reason", "回滚性能夹具"),
             "nf-term-change-undo-result.schema.json")
    dt2 = time.perf_counter() - t2
    perf_results.append(perf_gate.check_samples("v7_29_e2e.dt2.max", budget_ms=20000.0, metric="max", samples_ms=[(dt2) * 1000.0], environment=_perf_env))
    assert v["counts"] == {"plans": 1, "receipts": 1, "undos": 0, "stale": 0, "invalid": 0}
    assert vu["restored_root_digest"] == plan["root_digest"]
    for i in range(n_docs):
        text = (root / "term-docs" / ("doc-%02d.md" % i)).read_text(encoding="utf-8")
        assert text.count(OLD) == 30 + 10 and text.count(NEW) == 0
    empty = tmp_path / "empty"
    sv = run_cli("--json", "saved-view", "--root", str(empty), "list")
    env = sv.envelope()
    assert env["ok"] is True and env["result"]["total"] == 0 and sv.returncode == 0
    for code in ("NF-RF-005", "NF-SV-005", "NF-LL-004", "NF-TCP-005"):
        assert code in CODES
    top = run_cli("--help")
    assert top.returncode == 0
    for name in ("term-change", "live-lint", "saved-view", "refactor"):
        assert name in top.stdout
    for p in list(FX_DIR.rglob("*")) + list(TC_SCHEMA_DIR.glob("*.json")) + [
            CLI_DIR / "nf_app" / "term_change.py", CLI_DIR / "nf_app" / "commands" / "term_change_cmd.py",
            REPO / "app" / "tests" / "test_v7_29_e2e.py"]:
        if p.is_file():
            assert b"\r\n" not in p.read_bytes(), p
    perf_gate.enforce(perf_results)
