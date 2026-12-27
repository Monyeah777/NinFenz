"""V7-28 实时结构提示（live lint）e2e（14 道）。

覆盖 S1–S5：7 个 closed schema（doc/ruleset/lint/explain/rules/verify/resolve）/ 真实 fixtures / help /
错误码 NF-LL-001..004 / 文档 §90 + 方案 §10；
S1 report 结构；S2 schema/必填/块类型/alt/xref；S3 规范词逐处 range+fix、多命中、explain；
S4 range/pointer/doc_ref 可解析点击、默认摘要不刷屏、--all 展开、warn/info 不阻断、error 阻断；
S5 stale/tamper/CLI/性能/回归。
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

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import live_lint as ll  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-28_LIVE_LINT_TOP_BENCHMARK.md"
LL_SCHEMA_DIR = SCHEMA_DIR / "live-lint"
FX_DIR = REPO / "app" / "fixtures" / "live-lint"
FX_ROOT = FX_DIR / "root"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
SCHEMA_FILES = sorted([
    "nf-live-doc.schema.json", "nf-live-ruleset.schema.json", "nf-live-lint.schema.json",
    "nf-live-lint-explain.schema.json", "nf-live-lint-rules.schema.json",
    "nf-live-lint-verify.schema.json", "nf-live-lint-resolve.schema.json",
])
LL_CODES = {"NF-LL-001": 1, "NF-LL-002": 2, "NF-LL-003": 3, "NF-LL-004": 3}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}
RULESET = json.loads((FX_ROOT / "live-lint-rules" / "ruleset.json").read_text(encoding="utf-8"))


def _validator(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        schema = json.loads((LL_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:6]], json.dumps(obj, ensure_ascii=False)[:800])


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    prefix = ("live-lint", "--root", str(root)) if human else ("--json", "live-lint", "--root", str(root))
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
    assert res.returncode == LL_CODES[code], (code, res.returncode, LL_CODES[code])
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


def _read_doc(root: Path, doc_id: str) -> dict:
    return json.loads((root / "live-lint-docs" / (doc_id + ".json")).read_text(encoding="utf-8"))


def _write_doc(root: Path, doc_id: str, obj) -> Path:
    p = root / "live-lint-docs" / (doc_id + ".json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return p


def _write_ruleset(root: Path, obj) -> Path:
    p = root / "live-lint-rules" / "ruleset.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(canonical_bytes(obj) + b"\n")
    return p


def _save_report(tmp_path: Path, name: str, obj) -> Path:
    p = tmp_path / name
    p.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return p


def _resign(rep: dict) -> dict:
    r = copy.deepcopy(rep)
    r.pop("id", None)
    r.pop("digest", None)
    r["id"] = "lint_" + digest(r)[:16]
    r["digest"] = digest(r)
    return r


def _rules(rep: dict) -> list[str]:
    return [i["rule_id"] for i in rep["issues"]]


def _ptr_get(doc, pointer: str):
    if pointer == "/":
        return doc
    cur = doc
    for seg in pointer[1:].split("/"):
        key = seg.replace("~1", "/").replace("~0", "~")
        cur = cur[int(key)] if isinstance(cur, list) else cur[key]
    return cur


def _term_of(issue: dict) -> str:
    msg = issue["message"]
    return msg.split("「", 1)[1].split("」", 1)[0]


def _doc(blocks, *, doc_id="probe", title="探针文档", **extra) -> dict:
    obj = {"schema": "nf-live-doc/1", "id": doc_id, "title": title, "blocks": blocks}
    obj.update(extra)
    return obj


# Q01
def test_q01_schema_fixtures_help_errors_docs() -> None:
    assert SCHEMA_FILES == sorted(p.name for p in LL_SCHEMA_DIR.glob("*.schema.json"))
    for name in SCHEMA_FILES:
        schema = json.loads((LL_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        _validator(name)
        assert schema.get("additionalProperties") is False, name
    _schema("nf-live-doc.schema.json", _read_doc(FX_ROOT, "guide"))
    _schema("nf-live-doc.schema.json", _read_doc(FX_ROOT, "login"))
    _schema("nf-live-ruleset.schema.json", RULESET)
    rs_raw = (FX_ROOT / "live-lint-rules" / "ruleset.json").read_bytes()
    assert EXAMPLES["ruleset"]["digest"] == sha256_hex(rs_raw)
    assert EXAMPLES["ruleset"]["id"] == RULESET["id"] and EXAMPLES["ruleset"]["version"] == RULESET["version"]
    for doc_id in ("guide", "login", "problem"):
        raw = (FX_ROOT / "live-lint-docs" / (doc_id + ".json")).read_bytes()
        assert b"\r\n" not in raw, doc_id
        rep = ll.check(FX_ROOT, doc_id)
        _schema("nf-live-lint.schema.json", rep)
        assert rep["doc"]["digest"] == sha256_hex(raw)
        ex = EXAMPLES["docs"][doc_id]
        assert (rep["id"], rep["digest"], rep["counts"], rep["can_save"], rep["save_blocked_by"]) == (
            ex["id"], ex["digest"], ex["counts"], ex["can_save"], ex["save_blocked_by"]), doc_id
    for code, exit_code in LL_CODES.items():
        assert code in CODES, code
        row = CODES[code]
        assert row["severity"] == "error" and row["exit"] == exit_code, row
        assert row["message"] and row["fix"], row
    top = run_cli("live-lint", "--help")
    assert top.returncode == 0, top.stderr[:500]
    for verb in ("check", "explain", "rules", "verify", "resolve"):
        assert verb in top.stdout, verb
        hv = run_cli("live-lint", verb, "--help")
        assert hv.returncode == 0 and "usage:" in hv.stdout.lower() and verb in hv.stdout, (verb, hv.stderr[:300])
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 90. `nf live-lint`" in cli_doc
    assert "nf-live-lint/1" in cli_doc and "NF-LL-004" in cli_doc
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "test_v7_28_e2e.py" in plan and "14" in plan
    _app_err(lambda: ll.check(FX_ROOT, "no-such-doc"), "NF-LL-002")
    _app_err(lambda: ll.read_input_json("{bad"), "NF-LL-001")
    _app_err(lambda: ll.rules(FX_ROOT / "missing-root"), "NF-LL-002")


# Q02
def test_q02_clean_docs_zero_issues_and_verify(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    for doc_id, revision in (("guide", 1), ("login", None)):
        rep = _ok(_cli(root, "check", doc_id), "nf-live-lint.schema.json")
        assert rep["schema"] == "nf-live-lint/1" and rep["id"] == EXAMPLES["docs"][doc_id]["id"]
        assert rep["issues"] == [] and rep["counts"] == {"error": 0, "warn": 0, "info": 0}
        assert rep["can_save"] is True and rep["save_blocked_by"] == []
        assert "未发现问题" in rep["summary"]
        assert rep["doc"]["id"] == doc_id and rep["doc"]["path"] == "live-lint-docs/" + doc_id + ".json"
        raw = (root / "live-lint-docs" / (doc_id + ".json")).read_bytes()
        assert rep["doc"]["digest"] == sha256_hex(raw)
        if revision is None:
            assert "revision" not in rep["doc"]
        else:
            assert rep["doc"]["revision"] == revision
        assert rep["ruleset"] == EXAMPLES["ruleset"]
    human = _cli(root, "check", "guide", human=True)
    assert human.returncode == 0 and "未发现问题" in human.stdout and "can_save=true" in human.stdout
    assert "WARN" not in human.stdout and "未展开" not in human.stdout
    rep = _ok(_cli(root, "check", "guide"))
    saved = _save_report(tmp_path, "guide-report.json", rep)
    ver = _ok(_cli(root, "verify", "--result", str(saved)), "nf-live-lint-verify.schema.json")
    assert ver["verified"] is True and ver["scope"] == {"kind": "result"}
    assert ver["result"]["id"] == rep["id"] and ver["result"]["digest"] == rep["digest"]
    assert ver["counts"] == {"docs": 1, "errors": 0, "warnings": 0, "infos": 0}
    assert "recomputed-digest" in ver["checks"]
    allv = _ok(_cli(root, "verify"), "nf-live-lint-verify.schema.json")
    assert allv["scope"] == {"kind": "all"}
    assert allv["counts"] == {"docs": 3, "errors": 7, "warnings": 3, "infos": 0}
    assert [r["doc_id"] for r in allv["reports"]] == ["guide", "login", "problem"]


# Q03
def test_q03_required_title_blocks_schema_errors(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    good_block = {"id": "b1", "type": "paragraph", "text": "正文"}
    cases = [
        (_doc([good_block]), {"required-field": ["/title"]}, False),
    ]
    # 逐例写 broken.json 并检查（每个用例独立覆盖）
    def run(obj, expect, can_save=False):
        _write_doc(root, "broken", obj)
        rep = _ok(_cli(root, "check", "broken"), "nf-live-lint.schema.json")
        pairs = {(i["rule_id"], i["pointer"]) for i in rep["issues"]}
        for rid, ptrs in expect.items():
            for p in ptrs:
                assert (rid, p) in pairs, (rid, p, sorted(pairs))
        assert rep["can_save"] is can_save, (expect, rep["counts"], rep["save_blocked_by"])
        for iss in rep["issues"]:
            assert iss["severity"] == "error" and iss["path"] == "live-lint-docs/broken.json"
            assert iss["doc_ref"] == "nf://live-lint-doc/broken#" + iss["pointer"]
            assert iss["message"] and iss["why"]
            for key in ("id", "rule_id", "severity", "path", "pointer", "message", "why", "doc_ref"):
                assert key in iss and iss[key] != ""
        return rep

    # missing title -> required-field /title
    obj = _doc([good_block], doc_id="broken"); del obj["title"]
    rep = run(obj, {"required-field": ["/title"]})
    assert rep["save_blocked_by"] == ["required-field"]
    # empty / whitespace title -> title-empty
    run(_doc([good_block], doc_id="broken", title=""), {"title-empty": ["/title"]})
    run(_doc([good_block], doc_id="broken", title="   "), {"title-empty": ["/title"]})
    # missing / wrong schema
    obj = _doc([good_block], doc_id="broken"); del obj["schema"]
    run(obj, {"required-field": ["/schema"]})
    run(_doc([good_block], doc_id="broken", schema="nf-live-doc/9"), {"doc-schema": ["/schema"]})
    # missing blocks / empty blocks
    obj = _doc([], doc_id="broken"); del obj["blocks"]
    run(obj, {"required-field": ["/blocks"]})
    run(_doc([], doc_id="broken"), {"blocks-empty": ["/blocks"]})
    # block missing id/type/text
    run(_doc([{"type": "paragraph", "text": "x"}, {"id": "b2"}, {"id": "b3", "type": "paragraph"}], doc_id="broken"),
        {"required-field": ["/blocks/0/id", "/blocks/1/type", "/blocks/2/text"]})
    # doc id mismatch filename / invalid id / invalid revision
    run(_doc([good_block], doc_id="other"), {"doc-schema": ["/id"]})
    run(_doc([good_block], doc_id="Bad"), {"doc-schema": ["/id"]})
    run(_doc([good_block], doc_id="broken", revision=-1), {"doc-schema": ["/revision"]})
    # root not object -> doc-schema at /
    _write_doc(root, "broken", ["not", "object"])
    rep = _ok(_cli(root, "check", "broken"), "nf-live-lint.schema.json")
    assert {(i["rule_id"], i["pointer"]) for i in rep["issues"]} == {("doc-schema", "/")} and rep["can_save"] is False
    # malformed JSON -> doc-json error issue, not crash
    (root / "live-lint-docs" / "broken.json").write_bytes(b"{\"schema\": \"nf-live-doc/1\", \"blocks\": [}")
    rep = _ok(_cli(root, "check", "broken"), "nf-live-lint.schema.json")
    assert [i["rule_id"] for i in rep["issues"]] == ["doc-json"]
    assert rep["issues"][0]["pointer"] == "/" and "range" not in rep["issues"][0]
    assert rep["can_save"] is False and rep["save_blocked_by"] == ["doc-json"]


# Q04
def test_q04_invalid_block_type_unknown_fields_duplicates(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    blocks = [
        {"id": "b1", "type": "video", "text": "演示视频"},
        {"id": "b2", "type": "paragraph", "text": "正常段落", "colour": "red"},
        {"id": "b2", "type": "paragraph", "text": "重复 id"},
        "not-an-object",
        {"id": "b4", "type": "paragraph", "text": 123},
        {"id": "b5", "type": "paragraph", "text": "ok", "attrs": {"alt": "多余"}},
    ]
    obj = _doc(blocks, doc_id="struct", extra_top=1)
    _write_doc(root, "struct", obj)
    rep = _ok(_cli(root, "check", "struct"), "nf-live-lint.schema.json")
    pairs = {(i["rule_id"], i["pointer"]) for i in rep["issues"]}
    assert ("invalid-block-type", "/blocks/0/type") in pairs
    assert ("unknown-field", "/blocks/1/colour") in pairs
    assert ("doc-schema", "/blocks/2/id") in pairs
    assert ("doc-schema", "/blocks/3") in pairs
    assert ("doc-schema", "/blocks/4/text") in pairs
    assert ("unknown-field", "/extra_top") in pairs
    assert ("unknown-field", "/blocks/5/attrs/alt") in pairs  # attrs 只允许 alt/target，但 paragraph 的 alt 是语义未用？仅作为未知字段测试
    assert all(i["severity"] == "error" for i in rep["issues"])
    assert rep["can_save"] is False and rep["save_blocked_by"] == sorted(rep["save_blocked_by"])
    assert set(rep["save_blocked_by"]) == {"invalid-block-type", "unknown-field", "doc-schema"}
    # 现有 pointer 均可在真实文档上解引用（缺失字段的 pointer 除外：本用例都指向已存在节点）
    for ptr in ("/blocks/0/type", "/blocks/1/colour", "/blocks/2/id", "/blocks/3", "/blocks/4/text", "/extra_top"):
        rs = _ok(_cli(root, "resolve", "struct", "--pointer", ptr), "nf-live-lint-resolve.schema.json")
        assert rs["value"] == _ptr_get(obj, ptr)
    rs = _ok(_cli(root, "resolve", "struct", "--pointer", "/blocks/2/id"))
    assert rs["value"] == "b2" and rs["block"] == {"index": 2, "id": "b2", "type": "paragraph"}
    ex = ll.explain(root, "invalid-block-type")
    _schema("nf-live-lint-explain.schema.json", ex)
    assert ex["rule"]["severity"] == "error" and ex["rule"]["blocking"] is True
    assert ex["rule"]["title"] and ex["rule"]["examples"]


# Q05
def test_q05_image_alt_missing_and_empty(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    def doc(attrs_marker=None):
        blk = {"id": "shot", "type": "image", "text": "界面截图"}
        if attrs_marker is True:
            blk["attrs"] = {"alt": ""}
        elif attrs_marker == "blank":
            blk["attrs"] = {"alt": "   "}
        elif attrs_marker == "ok":
            blk["attrs"] = {"alt": "设置页面的界面截图"}
        elif attrs_marker == "null":
            blk["attrs"] = None
        return _doc([blk], doc_id="img")
    for marker in (None, True, "blank"):
        _write_doc(root, "img", doc(marker))
        rep = _ok(_cli(root, "check", "img"), "nf-live-lint.schema.json")
        assert rep["issues"] and rep["issues"][0]["rule_id"] == "image-alt"
        assert rep["issues"][0]["severity"] == "error"
        assert rep["issues"][0]["pointer"] == "/blocks/0/attrs/alt"
        assert rep["can_save"] is False and rep["save_blocked_by"] == ["image-alt"]
        assert "alt" in rep["issues"][0]["why"] and rep["issues"][0].get("fix")
    _write_doc(root, "img", doc("null"))
    rep = _ok(_cli(root, "check", "img"), "nf-live-lint.schema.json")
    pairs = {(i["rule_id"], i["pointer"]) for i in rep["issues"]}
    assert ("doc-schema", "/blocks/0/attrs") in pairs and ("image-alt", "/blocks/0/attrs/alt") in pairs
    _write_doc(root, "img", doc("ok"))
    rep = _ok(_cli(root, "check", "img"), "nf-live-lint.schema.json")
    assert rep["issues"] == [] and rep["can_save"] is True
    ex = _ok(_cli(root, "explain", "image-alt"), "nf-live-lint-explain.schema.json")
    assert ex["rule"]["blocking"] is True and ex["rule"]["severity"] == "error"
    assert ex["rule"]["examples"], "explain 必须给例子"
    assert "alt" in ex["rule"]["description"]


# Q06
def test_q06_broken_xref_rules(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    blocks = [
        {"id": "b0", "type": "paragraph", "text": "说明"},
        {"id": "b1", "type": "xref", "text": "同文档", "attrs": {"target": "b0"}},
        {"id": "b2", "type": "xref", "text": "跨文档", "attrs": {"target": "login"}},
        {"id": "b3", "type": "xref", "text": "断链", "attrs": {"target": "missing-target"}},
        {"id": "b4", "type": "xref", "text": "无 target"},
        {"id": "b5", "type": "xref", "text": "空 target", "attrs": {"target": ""}},
        {"id": "b6", "type": "xref", "text": "非字符串", "attrs": {"target": 42}},
        {"id": "b7", "type": "xref", "attrs": {"target": "b0"}},
    ]
    obj = _doc(blocks, doc_id="refdoc")
    _write_doc(root, "refdoc", obj)
    rep = _ok(_cli(root, "check", "refdoc"), "nf-live-lint.schema.json")
    pairs = [(i["rule_id"], i["pointer"]) for i in rep["issues"]]
    assert pairs == [
        ("broken-xref", "/blocks/3/attrs/target"),
        ("required-field", "/blocks/4/attrs/target"),
        ("broken-xref", "/blocks/5/attrs/target"),
        ("broken-xref", "/blocks/6/attrs/target"),
        ("required-field", "/blocks/7/text"),
    ], pairs
    assert rep["can_save"] is False and rep["save_blocked_by"] == ["broken-xref", "required-field"]
    for rid, ptr in pairs:
        if rid == "broken-xref" and ptr != "/blocks/5/attrs/target":
            rs = _ok(_cli(root, "resolve", "refdoc", "--pointer", ptr), "nf-live-lint-resolve.schema.json")
            assert rs["value"] == _ptr_get(obj, ptr)
    _write_doc(root, "refdoc", _doc(blocks[:4], doc_id="refdoc"))
    rep = _ok(_cli(root, "check", "refdoc"), "nf-live-lint.schema.json")
    assert [(i["rule_id"], i["pointer"]) for i in rep["issues"]] == [("broken-xref", "/blocks/3/attrs/target")]
    # 引用目标文档是实时的：删掉 login 后 guide 的跨文档 xref 变 broken；恢复后又零 issue
    login_path = root / "live-lint-docs" / "login.json"
    login_raw = login_path.read_bytes()
    login_path.unlink()
    rep = _ok(_cli(root, "check", "guide"), "nf-live-lint.schema.json")
    assert [(i["rule_id"], i["pointer"]) for i in rep["issues"]] == [("broken-xref", "/blocks/3/attrs/target")]
    assert rep["can_save"] is False and rep["save_blocked_by"] == ["broken-xref"]
    login_path.write_bytes(login_raw)
    assert _ok(_cli(root, "check", "guide"))["issues"] == []
    ex = ll.explain(root, "broken-xref")
    _schema("nf-live-lint-explain.schema.json", ex)
    assert ex["rule"]["category"] == "ref" and ex["rule"]["blocking"] is True


# Q07
def test_q07_preferred_term_single_range_fix(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    obj = _doc([{"id": "p", "type": "paragraph", "text": "请先登陆系统。"}], doc_id="terms")
    path = _write_doc(root, "terms", obj)
    raw = path.read_bytes()
    rep = _ok(_cli(root, "check", "terms"), "nf-live-lint.schema.json")
    assert len(rep["issues"]) == 1, rep["issues"]
    iss = rep["issues"][0]
    assert iss["rule_id"] == "preferred-term" and iss["severity"] == "warn"
    assert iss["path"] == "live-lint-docs/terms.json" and iss["pointer"] == "/blocks/0/text"
    assert "登陆" in iss["message"] and "登录" in iss["message"]
    assert iss["fix"] == {"suggestion": "登录"}
    assert iss["why"] and "登录" in iss["why"]
    rng = iss["range"]
    assert set(rng) == {"line", "column", "end_line", "end_column"}
    assert rng["line"] == rng["end_line"] and rng["end_column"] - rng["column"] == 2
    line = raw.decode("utf-8").split("\n")[rng["line"] - 1]
    assert line[rng["column"] - 1:rng["end_column"] - 1] == "登陆"
    assert line[rng["column"] - 3:rng["column"] - 1] == "请先"
    assert iss["doc_ref"] == "nf://live-lint-doc/terms#/blocks/0/text"
    assert rep["counts"] == {"error": 0, "warn": 1, "info": 0}
    assert rep["can_save"] is True and rep["save_blocked_by"] == []
    assert "提醒" in rep["summary"] and "可以保存" in rep["summary"]
    # 推荐写法不再命中
    _write_doc(root, "terms", _doc([{"id": "p", "type": "paragraph", "text": "请先登录系统。"}], doc_id="terms"))
    assert _ok(_cli(root, "check", "terms"))["issues"] == []
    # 原始 report verify 通过；explain issue 给规则与现场
    rep2 = _ok(_cli(root, "check", "terms"))
    _write_doc(root, "terms", obj)
    rep = _ok(_cli(root, "check", "terms"))
    saved = _save_report(tmp_path, "terms-report.json", rep)
    _ok(_cli(root, "verify", "--result", str(saved)), "nf-live-lint-verify.schema.json")
    ex = _ok(_cli(root, "explain", iss["id"], "--result", str(saved)), "nf-live-lint-explain.schema.json")
    assert ex["target_kind"] == "issue" and ex["rule"]["id"] == "preferred-term"
    assert ex["rule"]["blocking"] is False and ex["rule"]["severity"] == "warn"
    assert ex["issue"] == iss and ex["doc"]["id"] == "terms"
    # 不经 --result：扫当前文档也应找到同一 issue
    ex2 = _ok(_cli(root, "explain", iss["id"]), "nf-live-lint-explain.schema.json")
    assert ex2["issue"] == iss and ex2["rule"] == ex["rule"]
    # 规则/词表分别由 rules 给出
    rl = _ok(_cli(root, "rules"), "nf-live-lint-rules.schema.json")
    assert {"term": "登陆", "preferred": "登录", "why": RULESET["terms"][0]["why"]} in rl["terms"]
    assert rl["count"] == 10 and {r["id"] for r in rl["rules"]} == set(ll.RULE_IDS)


# Q08
def test_q08_multiple_occurrences_all_listed(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    t1 = "登陆后请先登陆，再单击“保存”。"
    t2 = "帐号与帐号都要改成账号，登陆也要改。"
    obj = _doc([
        {"id": "p1", "type": "paragraph", "text": t1},
        {"id": "p2", "type": "paragraph", "text": t2},
    ], doc_id="multi")
    path = _write_doc(root, "multi", obj)
    raw = path.read_bytes()
    rep = _ok(_cli(root, "check", "multi"), "nf-live-lint.schema.json")
    issues = rep["issues"]
    assert len(issues) == 6, [(i["rule_id"], i["message"], i.get("range")) for i in issues]
    assert rep["counts"] == {"error": 0, "warn": 6, "info": 0}
    assert rep["can_save"] is True and rep["save_blocked_by"] == []
    assert len({i["id"] for i in issues}) == 6
    assert all(i["rule_id"] == "preferred-term" and i["severity"] == "warn" for i in issues)
    # 同一词多次出现全部逐处列出（不合并），每条独立 range；顺序按文档行列
    keys = [(i["range"]["line"], i["range"]["column"]) for i in issues]
    assert keys == sorted(keys) and len(set(keys)) == 6
    expect = {"登陆": "登录", "帐号": "账号", "单击": "点击"}
    lines = raw.decode("utf-8").split("\n")
    got: dict[str, list[tuple[int, int, str]]] = {}
    for iss in issues:
        term = _term_of(iss)
        rng = iss["range"]
        assert iss["fix"] == {"suggestion": expect[term]}, iss
        assert iss["pointer"] in ("/blocks/0/text", "/blocks/1/text")
        assert rng["line"] == rng["end_line"]
        sl = lines[rng["line"] - 1][rng["column"] - 1:rng["end_column"] - 1]
        assert sl == term, (sl, term, rng)
        got.setdefault(term, []).append((rng["line"], rng["column"], sl))
    assert [x[2] for x in got["登陆"]] == ["登陆", "登陆", "登陆"]
    assert [x[2] for x in got["帐号"]] == ["帐号", "帐号"]
    assert len(got["单击"]) == 1 and got["单击"][0][2] == "单击"
    # 每条 doc_ref 都能 resolve 到对应 block 正文，range 在正文里命中同一处
    for iss in issues:
        rs = _ok(_cli(root, "resolve", iss["doc_ref"]), "nf-live-lint-resolve.schema.json")
        rng = iss["range"]
        assert _term_of(iss) in rs["value"]
        assert rs["block"]["index"] in (0, 1) and rs["block"]["type"] == "paragraph"
    # 同一 (rule,pointer,message) 但不同 occurrence → issue id 必须不同
    same_pointer = [i for i in issues if i["pointer"] == "/blocks/0/text"]
    assert len(same_pointer) == 3 and len({i["id"] for i in same_pointer}) == 3


# Q09
def test_q09_explain_rule_and_issue_unknown(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    rl = _ok(_cli(root, "rules"), "nf-live-lint-rules.schema.json")
    for rule in rl["rules"]:
        ex = _ok(_cli(root, "explain", rule["id"]), "nf-live-lint-explain.schema.json")
        assert ex["target_kind"] == "rule" and ex["target"] == rule["id"]
        r = ex["rule"]
        assert r["id"] == rule["id"] and r["severity"] == rule["severity"]
        assert r["blocking"] is (rule["severity"] == "error")
        assert r["title"] and r["description"] and r["why"] and r["examples"]
        for e in r["examples"]:
            assert set(e) == {"bad", "good"} and e["bad"] != e["good"]
        assert ex["ruleset"] == rl["ruleset"]
        assert ex["explain_digest"] == digest({k: v for k, v in ex.items() if k != "explain_digest"})
    human = _cli(root, "explain", "preferred-term", human=True)
    assert human.returncode == 0, human.stderr[:500]
    assert "使用规范词" in human.stdout and "blocking=false" in human.stdout
    assert "反例" in human.stdout and "正例" in human.stdout and "为什么" in human.stdout
    rep = _ok(_cli(root, "check", "problem"), "nf-live-lint.schema.json")
    saved = _save_report(tmp_path, "problem-report.json", rep)
    warn_iss = next(i for i in rep["issues"] if i["severity"] == "warn")
    err_iss = next(i for i in rep["issues"] if i["rule_id"] == "broken-xref")
    for iss, blocking in ((warn_iss, False), (err_iss, True)):
        ex = _ok(_cli(root, "explain", iss["id"], "--result", str(saved)), "nf-live-lint-explain.schema.json")
        assert ex["target_kind"] == "issue" and ex["target"] == iss["id"]
        assert ex["issue"] == iss and ex["rule"]["id"] == iss["rule_id"]
        assert ex["rule"]["blocking"] is blocking
        assert ex["doc"] == rep["doc"]
        ex_scan = _ok(_cli(root, "explain", iss["id"]), "nf-live-lint-explain.schema.json")
        assert ex_scan["issue"] == iss and ex_scan["rule"] == ex["rule"]
    # stdin --result
    ex_stdin = _ok(_cli(root, "explain", warn_iss["id"], "--result", "-", stdin=saved.read_bytes()), "nf-live-lint-explain.schema.json")
    assert ex_stdin["issue"] == warn_iss
    _err(_cli(root, "explain", "no-such-rule"), "NF-LL-002")
    _err(_cli(root, "explain", "iss_0000000000000000"), "NF-LL-002")
    _err(_cli(root, "explain", "iss_0000000000000000", "--result", str(saved)), "NF-LL-002")
    _err(_cli(root, "explain", "preferred-term", "--result", "{bad"), "NF-LL-001")
    tampered = copy.deepcopy(rep); tampered["summary"] = "伪造摘要"
    bad = _save_report(tmp_path, "tampered-explain.json", tampered)
    _err(_cli(root, "explain", warn_iss["id"], "--result", str(bad)), "NF-LL-004")


# Q10
def test_q10_range_resolves_and_click_locates(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    rep = _ok(_cli(root, "check", "problem"), "nf-live-lint.schema.json")
    doc = _read_doc(root, "problem")
    raw = (root / "live-lint-docs" / "problem.json").read_bytes()
    lines = raw.decode("utf-8").split("\n")
    ranged = [i for i in rep["issues"] if "range" in i]
    assert len(ranged) == 3 and all(i["rule_id"] == "preferred-term" for i in ranged)
    resolved_count = 0
    for iss in rep["issues"]:
        assert iss["path"] == "live-lint-docs/problem.json"
        assert iss["doc_ref"] == "nf://live-lint-doc/problem#" + iss["pointer"]
        assert iss["pointer"].startswith("/")
        assert iss["message"] and iss["why"]
        # doc_ref 可 click/resolve；缺失字段的 pointer 允许 002，但必须给出 pointer
        try:
            target_val = _ptr_get(doc, iss["pointer"])
        except (KeyError, IndexError, TypeError, ValueError):
            target_val = None
            rs = _cli(root, "resolve", iss["doc_ref"])
            env = rs.envelope()
            assert env["ok"] is False and env["error"]["code"] == "NF-LL-002", env
        else:
            rs = _ok(_cli(root, "resolve", iss["doc_ref"]), "nf-live-lint-resolve.schema.json")
            assert rs["resolved"] is True and rs["doc_id"] == "problem"
            assert rs["path"] == iss["path"] and rs["pointer"] == iss["pointer"]
            assert rs["digest"] == sha256_hex(raw)
            assert rs["value"] == target_val
            resolved_count += 1
        if "range" in iss:
            rng = iss["range"]
            term = _term_of(iss)
            assert 1 <= rng["line"] <= len(lines) and rng["end_line"] == rng["line"]
            assert rng["column"] >= 1 and rng["end_column"] > rng["column"]
            line = lines[rng["line"] - 1]
            assert line[rng["column"] - 1:rng["end_column"] - 1] == term, (line, rng, term)
            assert term in target_val, (term, target_val)
    assert resolved_count >= 7
    # 点击 warn issue -> 定位到 block b_terms 的 text 字段
    warn = ranged[0]
    rs = _ok(_cli(root, "resolve", warn["doc_ref"]), "nf-live-lint-resolve.schema.json")
    assert rs["block"] == {"index": 4, "id": "b_terms", "type": "paragraph"}
    assert rs["value"] == "请先登陆系统，登陆后单击“保存”。"
    assert rs["pointer"] == "/blocks/4/text" and rs["doc_ref"] == "nf://live-lint-doc/problem#/blocks/4/text"
    # 纯 pointer / 根指针 / 人类输出
    rs2 = _ok(_cli(root, "resolve", "problem", "--pointer", "/blocks/4/text"), "nf-live-lint-resolve.schema.json")
    assert rs2["value"] == rs["value"] and rs2["doc_ref"] == rs["doc_ref"]
    root_rs = _ok(_cli(root, "resolve", "nf://live-lint-doc/problem#/"), "nf-live-lint-resolve.schema.json")
    assert root_rs["value"] == doc and root_rs["pointer"] == "/" and "block" not in root_rs
    human = _cli(root, "resolve", warn["doc_ref"], human=True)
    assert human.returncode == 0 and "定位成功" in human.stdout and "b_terms" in human.stdout
    _err(_cli(root, "resolve", "problem", "--pointer", "/blocks/99/text"), "NF-LL-002")
    _err(_cli(root, "resolve", "problem", "--pointer", "blocks/0"), "NF-LL-001")
    _err(_cli(root, "resolve", "nf://other/thing"), "NF-LL-001")
    frag = "nf://live-lint-doc/problem#/blocks/0/text"
    _err(_cli(root, "resolve", frag, "--pointer", "/blocks/4/text"), "NF-LL-001")
    _err(_cli(root, "resolve", "missing-doc"), "NF-LL-002")
    assert _ok(_cli(root, "resolve", "problem"))["value"] == doc


# Q11
def test_q11_warn_not_blocking_error_blocks(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    rep = _ok(_cli(root, "check", "problem"), "nf-live-lint.schema.json")
    assert rep["can_save"] is False
    assert rep["counts"] == {"error": 7, "warn": 3, "info": 0}
    err_rules = sorted({i["rule_id"] for i in rep["issues"] if i["severity"] == "error"})
    assert rep["save_blocked_by"] == err_rules
    assert "preferred-term" not in rep["save_blocked_by"]
    assert set(err_rules) == {"broken-xref", "image-alt", "invalid-block-type", "required-field", "title-empty", "unknown-field"}
    assert "阻止" in rep["summary"] and "broken-xref" in rep["summary"]
    # 纯 warn 文档：可保存
    style = _doc([{"id": "p", "type": "paragraph", "text": "请先登陆再单击保存，帐号不变。"}], doc_id="style")
    _write_doc(root, "style", style)
    srep = _ok(_cli(root, "check", "style"), "nf-live-lint.schema.json")
    assert srep["counts"] == {"error": 0, "warn": 3, "info": 0}
    assert srep["can_save"] is True and srep["save_blocked_by"] == []
    assert "可以保存" in srep["summary"] and "提醒不阻断" in srep["summary"]
    saved = _save_report(tmp_path, "style-report.json", srep)
    ver = _ok(_cli(root, "verify", "--result", str(saved)), "nf-live-lint-verify.schema.json")
    assert ver["result"]["can_save"] is True and ver["counts"]["warnings"] == 3 and ver["counts"]["errors"] == 0
    # 纯 error 文档：不能保存；verify 只验证结果不替用户保存
    _write_doc(root, "err", _doc([{"id": "p", "type": "image"}], doc_id="err"))
    erep = _ok(_cli(root, "check", "err"), "nf-live-lint.schema.json")
    assert erep["counts"]["error"] >= 1 and erep["can_save"] is False and "image-alt" in erep["save_blocked_by"]
    esaved = _save_report(tmp_path, "err-report.json", erep)
    ever = _ok(_cli(root, "verify", "--result", str(esaved)), "nf-live-lint-verify.schema.json")
    assert ever["verified"] is True and ever["result"]["can_save"] is False and ever["counts"]["errors"] == erep["counts"]["error"]
    # 把 preferred-term 改成 info：仍然可以保存且报告 info 计数
    rs = copy.deepcopy(RULESET)
    for r in rs["rules"]:
        if r["id"] == "preferred-term":
            r["severity"] = "info"
    _write_ruleset(root, rs)
    irep = _ok(_cli(root, "check", "style"), "nf-live-lint.schema.json")
    assert irep["counts"] == {"error": 0, "warn": 0, "info": 3}
    assert irep["can_save"] is True and irep["save_blocked_by"] == []
    assert all(i["severity"] == "info" for i in irep["issues"])
    iex = _ok(_cli(root, "explain", "preferred-term"), "nf-live-lint-explain.schema.json")
    assert iex["rule"]["severity"] == "info" and iex["rule"]["blocking"] is False
    # clean doc 仍然零 issue
    assert _ok(_cli(root, "check", "guide"))["issues"] == []


# Q12
def test_q12_summary_not_spam_human_and_all(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    text = "登陆，" * 30 + "完成。"
    _write_doc(root, "many", _doc([{"id": "p", "type": "paragraph", "text": text}], doc_id="many"))
    rep = _ok(_cli(root, "check", "many"), "nf-live-lint.schema.json")
    assert len(rep["issues"]) == 30 and rep["counts"] == {"error": 0, "warn": 30, "info": 0}
    assert rep["can_save"] is True
    default = _cli(root, "check", "many", human=True)
    assert default.returncode == 0, default.stderr[:500]
    out = default.stdout
    assert "错误 error=0 · 提醒 warn=30 · 提示 info=0" in out
    assert "can_save=true" in out and "摘要：" in out and "还有 27 条未展开" in out and "--all" in out
    assert out.count("⚠ WARN") == 3 and len(out.splitlines()) < 20, out
    allout = _cli(root, "check", "many", "--all", human=True)
    assert allout.returncode == 0 and allout.stdout.count("⚠ WARN") == 30 and "共 30 条" in allout.stdout
    lim = _cli(root, "check", "many", "--limit", "1", human=True)
    assert lim.returncode == 0 and lim.stdout.count("⚠ WARN") == 1 and "还有 29 条未展开" in lim.stdout
    zero = _cli(root, "check", "many", "--limit", "0", human=True)
    assert zero.returncode == 0 and zero.stdout.count("⚠ WARN") == 0 and "还有 30 条未展开" in zero.stdout
    _err(_cli(root, "check", "many", "--limit", "-1"), "NF-LL-001")
    # JSON 始终全量 issues（不因默认不展开而截断）
    jrep = _ok(_cli(root, "check", "many", "--limit", "1"), "nf-live-lint.schema.json")
    assert len(jrep["issues"]) == 30 and jrep["digest"] == rep["digest"]
    # 有错文档：默认显示摘要+计数+前3条+提示，--all 展开所有 10 条
    prob = _cli(root, "check", "problem", human=True)
    assert prob.returncode == 0
    assert "错误 error=7 · 提醒 warn=3" in prob.stdout and "can_save=false" in prob.stdout
    assert "save_blocked_by=[broken-xref, image-alt, invalid-block-type, required-field, title-empty, unknown-field]" in prob.stdout
    assert "还有 7 条未展开" in prob.stdout and prob.stdout.count("✗ ERROR") == 3
    pall = _cli(root, "check", "problem", "--all", human=True)
    assert pall.returncode == 0 and pall.stdout.count("✗ ERROR") == 7 and pall.stdout.count("⚠ WARN") == 3 and "共 10 条" in pall.stdout
    for rid in ("preferred-term", "broken-xref", "image-alt", "unknown-field"):
        assert rid in pall.stdout
    clean = _cli(root, "check", "guide", human=True)
    assert clean.returncode == 0 and "未发现问题，可以保存" in clean.stdout and "WARN" not in clean.stdout and "未展开" not in clean.stdout
    assert len(clean.stdout.splitlines()) < 10
    # 确定性：重复 check 同一摘要
    again = _ok(_cli(root, "check", "many"))
    assert again == jrep


# Q13
def test_q13_stale_tamper_and_verify_closed(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    rep = _ok(_cli(root, "check", "problem"), "nf-live-lint.schema.json")
    saved = _save_report(tmp_path, "problem-report.json", rep)
    ver = _ok(_cli(root, "verify", "--result", str(saved)), "nf-live-lint-verify.schema.json")
    assert ver["verified"] is True and ver["scope"] == {"kind": "result"}
    assert ver["result"]["id"] == rep["id"] and ver["result"]["digest"] == rep["digest"]
    assert ver["result"]["can_save"] is False and ver["counts"] == {"docs": 1, "errors": 7, "warnings": 3, "infos": 0}
    for name in ("report-closed", "report-digest", "id-derivation", "counts-consistent", "doc-digest-current", "ruleset-digest-current", "recomputed-digest"):
        assert name in ver["checks"]
    assert ver["verify_digest"] == digest({k: v for k, v in ver.items() if k != "verify_digest"})
    # CLI --result 内联 JSON 与 stdin
    inline = _ok(_cli(root, "verify", "--result", json.dumps(rep, ensure_ascii=False)), "nf-live-lint-verify.schema.json")
    assert inline["result"] == ver["result"]
    via_stdin = _ok(_cli(root, "verify", "--result", "-", stdin=saved.read_bytes()), "nf-live-lint-verify.schema.json")
    assert via_stdin["result"] == ver["result"]
    # target 一致 / 不一致
    vt = _ok(_cli(root, "verify", "problem", "--result", str(saved)), "nf-live-lint-verify.schema.json")
    assert vt["scope"] == {"kind": "result", "target": "problem"}
    _err(_cli(root, "verify", "guide", "--result", str(saved)), "NF-LL-001")
    human = _cli(root, "verify", "--result", str(saved), human=True)
    assert human.returncode == 0 and "verify 通过" in human.stdout and "recomputed-digest" in human.stdout
    # 零写：check/explain/verify 不改 root 任何字节
    def tree_hash() -> str:
        h = hashlib.sha256()
        for p in sorted(root.rglob("*")):
            if p.is_file():
                h.update(str(p.relative_to(root)).encode("utf-8")); h.update(p.read_bytes())
        return h.hexdigest()
    before = tree_hash()
    _ok(_cli(root, "verify")); _ok(_cli(root, "explain", "preferred-term")); _ok(_cli(root, "check", "problem"))
    assert tree_hash() == before
    # doc 变 → stale 003；恢复 → 通过
    doc_path = root / "live-lint-docs" / "problem.json"
    original_doc = doc_path.read_bytes()
    doc_path.write_bytes(original_doc.replace("演示视频".encode("utf-8"), "演示视频（已编辑）".encode("utf-8")))
    assert json.loads(doc_path.read_bytes().decode("utf-8"))["blocks"][1]["text"] == "演示视频（已编辑）"
    _err(_cli(root, "verify", "--result", str(saved)), "NF-LL-003")
    doc_path.write_bytes(original_doc)
    assert _ok(_cli(root, "verify", "--result", str(saved)))["verified"] is True
    # ruleset 变 → stale 003；新规则集生效；恢复 → 通过
    rs_path = root / "live-lint-rules" / "ruleset.json"
    original_rs = rs_path.read_bytes()
    rs2 = copy.deepcopy(RULESET)
    rs2["terms"].append({"term": "视频", "preferred": "影片", "why": "测试规则集变更"})
    _write_ruleset(root, rs2)
    _err(_cli(root, "verify", "--result", str(saved)), "NF-LL-003")
    newrep = _ok(_cli(root, "check", "problem"), "nf-live-lint.schema.json")
    assert newrep["ruleset"]["digest"] == sha256_hex(rs_path.read_bytes()) != rep["ruleset"]["digest"]
    assert newrep["counts"]["warn"] == 4 and any("视频" in i["message"] for i in newrep["issues"])
    rs_path.write_bytes(original_rs)
    assert _ok(_cli(root, "verify", "--result", str(saved)))["verified"] is True
    # tamper 矩阵：未重签 / 自签字段 / 自签 id+digest / 额外字段 / doc_ref / range
    def bad(rep_obj, code="NF-LL-004"):
        f = _save_report(tmp_path, "tampered.json", rep_obj)
        res = _cli(root, "verify", "--result", str(f))
        return _err(res, code)
    t = copy.deepcopy(rep); t["issues"][0]["message"] = "被改的消息"; bad(t)
    t = copy.deepcopy(rep); t["counts"]["error"] = 0; bad(t)
    t = copy.deepcopy(rep); t["summary"] = "伪造摘要"; bad(_resign(t))
    t = copy.deepcopy(rep); t["can_save"] = True; bad(_resign(t))
    t = copy.deepcopy(rep); t["extra"] = 1; bad(t)
    t = copy.deepcopy(rep); t["issues"][0]["doc_ref"] = "nf://live-lint-doc/problem#/blocks/0"; bad(t)
    t = copy.deepcopy(rep); t["issues"][-1]["range"]["end_column"] = 1; bad(t)
    t = copy.deepcopy(rep); t["id"] = "lint_0000000000000000"; t.pop("digest", None); t["digest"] = digest(t); bad(t)
    t = copy.deepcopy(rep); t["issues"] = []; t["counts"] = {"error": 0, "warn": 0, "info": 0}; t["can_save"] = True; t["save_blocked_by"] = []; t["summary"] = "未发现问题，可以保存"; bad(_resign(t))
    _err(_cli(root, "verify", "--result", "{bad"), "NF-LL-001")
    _err(_cli(root, "verify", "--result", "[]"), "NF-LL-004")
    _err(_cli(root, "verify", "--result", str(tmp_path / "no-such-report.json")), "NF-LL-001")
    # 缺失文档 / 缺失 ruleset / 坏 ruleset
    _err(_cli(root, "check", "no-such-doc"), "NF-LL-002")
    rs_good = rs_path.read_bytes()
    rs_path.unlink()
    _err(_cli(root, "check", "problem"), "NF-LL-002")
    rs_path.write_bytes(b"{bad json")
    _err(_cli(root, "check", "problem"), "NF-LL-001")
    rs_path.write_bytes(b"{\"schema\": \"nf-live-ruleset/1\"}")
    _err(_cli(root, "check", "problem"), "NF-LL-001")
    rs_path.write_bytes(rs_good)
    assert _ok(_cli(root, "verify", "--result", str(saved)))["verified"] is True
    # 全量 verify 前/后报告矩阵摘要与约定一致
    allv = _ok(_cli(root, "verify"), "nf-live-lint-verify.schema.json")
    assert allv["counts"] == {"docs": 3, "errors": 7, "warnings": 3, "infos": 0}
    g = _ok(_cli(root, "verify", "guide"), "nf-live-lint-verify.schema.json")
    assert g["scope"] == {"kind": "doc", "target": "guide"} and g["counts"] == {"docs": 1, "errors": 0, "warnings": 0, "infos": 0}


# Q14
def test_q14_performance_determinism_and_regression(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    (root / "live-lint-docs").mkdir(parents=True)
    shutil.copytree(FX_ROOT / "live-lint-rules", root / "live-lint-rules")
    ids = ["perf-%02d" % i for i in range(20)]
    for doc_id in ids:
        blocks = []
        for j in range(12):
            blocks.append({"id": "b%d" % j, "type": "paragraph",
                           "text": "第%d段：请先登陆，再单击保存；帐号保持不变。" % j})
        _write_doc(root, doc_id, _doc(blocks, doc_id=doc_id))
    t0 = time.perf_counter()
    reports = [ll.check(root, doc_id) for doc_id in ids]
    dt = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_28_e2e.dt.max", budget_ms=5000.0, metric="max", samples_ms=[(dt) * 1000.0], environment=_perf_env))
    for rep in reports:
        assert rep["counts"] == {"error": 0, "warn": 36, "info": 0} and rep["can_save"] is True
        assert len(rep["issues"]) == 36
    _schema("nf-live-lint.schema.json", reports[0])
    # 确定性：同输入重复计算摘要一致；跨文档 id 唯一
    again = [ll.check(root, doc_id) for doc_id in ids]
    assert [r["digest"] for r in again] == [r["digest"] for r in reports]
    assert len({r["digest"] for r in reports}) == 20
    t1 = time.perf_counter()
    allv = ll.verify(root)
    dt2 = time.perf_counter() - t1
    perf_results.append(perf_gate.check_samples("v7_28_e2e.dt2.max", budget_ms=5000.0, metric="max", samples_ms=[(dt2) * 1000.0], environment=_perf_env))
    _schema("nf-live-lint-verify.schema.json", allv)
    assert allv["counts"] == {"docs": 20, "errors": 0, "warnings": 720, "infos": 0}
    # CLI 端到端仍正常（一次 check --all + 一次 verify），且耗时合理
    t2 = time.perf_counter()
    cres = _ok(_cli(root, "check", "perf-00", "--all"), "nf-live-lint.schema.json")
    callv = _ok(_cli(root, "verify"), "nf-live-lint-verify.schema.json")
    dt3 = time.perf_counter() - t2
    assert cres["digest"] == reports[0]["digest"] and len(cres["issues"]) == 36
    assert callv["counts"]["docs"] == 20 and callv["counts"]["warnings"] == 720
    perf_results.append(perf_gate.check_samples("v7_28_e2e.dt3.max", budget_ms=20000.0, metric="max", samples_ms=[(dt3) * 1000.0], environment=_perf_env))
    # 前序 CLI / error_codes 回归：saved-view 只读命令仍工作，NF-SV 码仍在
    empty = tmp_path / "empty"
    sv = run_cli("--json", "saved-view", "--root", str(empty), "list")
    env = sv.envelope()
    assert env["ok"] is True and env["result"]["total"] == 0 and sv.returncode == 0
    assert "NF-SV-005" in CODES and "NF-RF-005" in CODES and "NF-LL-004" in CODES
    top = run_cli("--help")
    assert top.returncode == 0 and "live-lint" in top.stdout and "saved-view" in top.stdout
    # 规则集与 schema 文件均为 LF
    for p in list((FX_ROOT).rglob("*")) + list(LL_SCHEMA_DIR.glob("*.json")):
        if p.is_file():
            assert b"\r\n" not in p.read_bytes(), p
    perf_gate.enforce(perf_results)

