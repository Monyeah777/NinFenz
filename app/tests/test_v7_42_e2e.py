"""V7-42 形态可访问性检查（form accessibility check）e2e（14 道）。

S1 closed schema / fixtures / errors / docs / help；S2 long/card/qa 同一套规则（alt/标题层级/阅读顺序/卡片问答结构）；
S3 per_form + overall 状态与违规定位；S4 fix-preview（changes/diff/unrepairable/零写）与 fix-apply
（confirm+具名人类 by+reason、只改目标 alt、旧值/receipt 保留、复检通过）；S5 tamper/stale、纯 Python CLI、
性能/回归/LF hygiene；MCP/Studio 如实未做。
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import form_a11y as fa  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "form_a11y"
FORMS_FX = FX / "forms"
SCHEMA_ROOT = SCHEMA_DIR / "form_a11y"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-42_FORM_ACCESSIBILITY_CHECK_TOP_BENCHMARK.md"
EXAMPLES = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
AT = "2026-12-19T12:00:00Z"
AT2 = "2026-12-19T12:10:00Z"
EXP = "2026-12-19T13:00:00Z"
BY = EXAMPLES["fix_apply"]["by"]
REASON = EXAMPLES["fix_apply"]["reason"]
CLEAN = ["long.json", "card.json", "qa.json"]
BAD = ["long_bad.json", "card_bad.json", "qa_bad.json"]
FIX = ["fix_long.json", "fix_card.json", "fix_qa.json"]
ALL_DOCS = CLEAN + BAD + FIX
SCHEMA_FILES = [
    "nf-a11y-doc.schema.json", "nf-a11y-ruleset.schema.json", "nf-a11y-result.schema.json",
    "nf-a11y-fix-preview.schema.json", "nf-a11y-receipt.schema.json", "nf-a11y-fix-apply-result.schema.json",
    "nf-a11y-show.schema.json", "nf-a11y-verify.schema.json", "nf-a11y-list.schema.json",
]
SCHEMA_FOR = {
    "doc": "nf-a11y-doc.schema.json", "ruleset": "nf-a11y-ruleset.schema.json",
    "result": "nf-a11y-result.schema.json", "preview": "nf-a11y-fix-preview.schema.json",
    "receipt": "nf-a11y-receipt.schema.json", "apply": "nf-a11y-fix-apply-result.schema.json",
    "show": "nf-a11y-show.schema.json", "verify": "nf-a11y-verify.schema.json",
    "list": "nf-a11y-list.schema.json",
}
ALL_CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}
NON_FIXABLE = {r["rule_id"] for r in fa.RULESET["rules"] if not r["fixable"]}


# --------------------------------------------------------------------------- helpers
def _v(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        schema = json.loads((SCHEMA_ROOT / SCHEMA_FOR[name]).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _validate(name: str, obj) -> None:
    errs = sorted(_v(name).iter_errors(obj), key=lambda e: list(e.absolute_path))
    assert not errs, (name, [str(e.message) for e in errs][:5])


def _load(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj) + b"\n")
    return path


def _seal_doc(doc: dict) -> dict:
    doc = copy.deepcopy(doc)
    doc["doc_digest"] = digest({k: v for k, v in doc.items() if k != "doc_digest"})
    return doc


def _root(tmp_path: Path, names, sub: str = "root") -> Path:
    root = tmp_path / sub
    (root / "forms").mkdir(parents=True, exist_ok=True)
    for n in names:
        shutil.copyfile(FORMS_FX / n, root / "forms" / n)
    return root


def _docs(root: Path, names) -> list[str]:
    return [str(root / "forms" / n) for n in names]


def _tree(root: Path) -> dict:
    out: dict[str, bytes] = {}
    if root.is_dir():
        for p in sorted(root.rglob("*")):
            if p.is_file():
                out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def _no_store(root: Path) -> None:
    assert not (root / "form-a11y").exists(), "只读命令不应创建 form-a11y store"


def _check(root: Path, names, at: str = AT, out: Path | None = None, json_mode: bool = True):
    args = ["form-a11y", "check", *_docs(root, names), "--root", str(root), "--at", at]
    if out is not None:
        args += ["--out", str(out)]
    r = run_cli(("--json" if json_mode else "--no-json"), *args) if json_mode else run_cli(*args)
    return r, (r.json() if json_mode else None)


def _preview(root: Path, names, report: Path | None = None, at: str = AT, expires: str | None = EXP,
             out: Path | None = None, json_mode: bool = True):
    args = ["form-a11y", "fix-preview", *_docs(root, names), "--root", str(root), "--at", at]
    if expires is not None:
        args += ["--expires-at", expires]
    if report is not None:
        args += ["--report", str(report)]
    if out is not None:
        args += ["--out", str(out)]
    r = run_cli(("--json" if json_mode else "--no-json"), *args) if json_mode else run_cli(*args)
    return r, (r.json() if json_mode else None)


def _apply(root: Path, preview: Path, *, confirm: bool = True, by=BY, reason=REASON, at: str = AT2):
    args = ["--json", "form-a11y", "fix-apply", str(preview), "--root", str(root)]
    if confirm:
        args.append("--confirm")
    if by is not None:
        args += ["--by", by]
    if reason is not None:
        args += ["--reason", reason]
    if at is not None:
        args += ["--at", at]
    r = run_cli(*args)
    return r, r.json()


def _show(root: Path, report) -> tuple:
    r = run_cli("--json", "form-a11y", "show", str(report), "--root", str(root))
    return r, r.json()


def _verify(root: Path, artifact=None) -> tuple:
    args = ["--json", "form-a11y", "verify"]
    if artifact is not None:
        args.append(str(artifact))
    args += ["--root", str(root)]
    r = run_cli(*args)
    return r, r.json()


def _rewrite_doc(path: Path, fn, reseal: bool = True) -> None:
    doc = json.loads(path.read_text(encoding="utf-8"))
    fn(doc)
    if reseal:
        doc["doc_digest"] = digest({k: v for k, v in doc.items() if k != "doc_digest"})
    path.write_bytes(canonical_bytes(doc) + b"\n")


def _err_code(env: dict) -> str | None:
    return (env.get("error") or {}).get("code")


def _issue_refs(issues: list[dict]) -> list[tuple]:
    return [(i["rule_id"], i["form"], i["pointer"]) for i in issues]


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_docs_help(tmp_path):
    assert len(SCHEMA_FILES) == 9
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(SCHEMA_FILES)
    for name in SCHEMA_FILES:
        raw = (SCHEMA_ROOT / name).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n")
        schema = json.loads(raw.decode("utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["additionalProperties"] is False
        assert "form-a11y" in schema["title"]

    rs_raw = (FX / "ruleset.json").read_bytes()
    assert not rs_raw.startswith(b"\xef\xbb\xbf") and b"\r" not in rs_raw and rs_raw.endswith(b"\n")
    rs = json.loads(rs_raw.decode("utf-8"))
    _validate("ruleset", rs)
    assert rs == fa.RULESET
    assert EXAMPLES["ruleset"]["digest"] == fa.RULESET_REF["digest"] == rs["ruleset_digest"]
    assert EXAMPLES["ruleset"]["sha256"] == sha256_hex(rs_raw) and EXAMPLES["ruleset"]["bytes"] == len(rs_raw)
    assert len(rs["rules"]) == 9
    assert sorted(r["rule_id"] for r in rs["rules"]) == sorted(fa.RULE_BY_ID)

    assert sorted(p.name for p in FORMS_FX.glob("*.json")) == sorted(ALL_DOCS)
    for name in ALL_DOCS:
        raw = (FORMS_FX / name).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n")
        doc = json.loads(raw.decode("utf-8"))
        _validate("doc", doc)
        assert doc["doc_digest"] == digest({k: v for k, v in doc.items() if k != "doc_digest"})
        ex = EXAMPLES["docs"][name]
        assert ex["sha256"] == sha256_hex(raw) and ex["bytes"] == len(raw)
        assert ex["doc_digest"] == doc["doc_digest"] and ex["doc_id"] == doc["id"]
        assert ex["form"] == doc["form"] and ex["path"] == "forms/" + name

    root = _root(tmp_path, ALL_DOCS, sub="t01root")
    clean = fa.check(_docs(root, CLEAN), root, at=AT)
    _validate("result", clean)
    for k in ("result_id", "result_digest", "overall", "per_form", "counts"):
        assert EXAMPLES["clean"][k] == clean[k if k != "result_id" else "id"], k
    bad = fa.check(_docs(root, BAD), root, at=AT)
    _validate("result", bad)
    for k in ("result_id", "result_digest", "overall", "per_form", "counts"):
        assert EXAMPLES["bad"][k] == bad[k if k != "result_id" else "id"], k
    got = [{"issue_id": i["id"], "rule_id": i["rule_id"], "form": i["form"], "path": i["path"],
            "pointer": i["pointer"], "message": i["message"], "fix": i["fix"]} for i in bad["issues"]]
    assert got == EXAMPLES["bad"]["issues"]
    fixres = fa.check(_docs(root, FIX), root, at=AT)
    _validate("result", fixres)
    for k in ("result_id", "result_digest", "overall", "per_form", "counts"):
        assert EXAMPLES["fix"][k] == fixres[k if k != "result_id" else "id"], k

    bad_pv = fa.fix_preview(_docs(root, BAD), root, at=AT, expires_at=EXP)
    _validate("preview", bad_pv)
    assert bad_pv["id"] == EXAMPLES["bad_preview"]["id"]
    assert bad_pv["preview_digest"] == EXAMPLES["bad_preview"]["preview_digest"]
    assert bad_pv["counts"] == EXAMPLES["bad_preview"]["counts"] == {"changes": 5, "unrepairable": 12}
    assert [c for c in bad_pv["changes"]] == EXAMPLES["bad_preview"]["changes"]
    assert bad_pv["unrepairable"] == EXAMPLES["bad_preview"]["unrepairable"]
    assert bad_pv["diff"] == EXAMPLES["bad_preview"]["diff"]
    fix_pv = fa.fix_preview(_docs(root, FIX), root, at=AT, expires_at=EXP)
    _validate("preview", fix_pv)
    assert fix_pv["id"] == EXAMPLES["fix_preview"]["id"]
    assert fix_pv["preview_digest"] == EXAMPLES["fix_preview"]["preview_digest"]
    assert fix_pv["counts"] == EXAMPLES["fix_preview"]["counts"] == {"changes": 4, "unrepairable": 0}
    assert fix_pv["changes"] == EXAMPLES["fix_preview"]["changes"]
    assert fix_pv["diff"] == EXAMPLES["fix_preview"]["diff"]
    assert not (root / "form-a11y").exists()

    for code, exit_code in [("NF-FAA-001", 1), ("NF-FAA-002", 2), ("NF-FAA-003", 3),
                            ("NF-FAA-004", 1), ("NF-FAA-005", 1), ("NF-FAA-006", 3)]:
        assert code in ALL_CODES, code
        assert ALL_CODES[code]["exit"] == exit_code
        assert ALL_CODES[code]["message"] and ALL_CODES[code]["fix"]

    doc = CLI_DOC.read_text(encoding="utf-8")
    assert doc.count("## 104.") == 1
    for word in ["nf form-a11y", "nf-a11y-result/1", "nf-a11y-fix-preview/1", "nf-a11y-receipt/1",
                 "NF-FAA-006", "MCP/Studio 如实未做"]:
        assert word in doc, word
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "test_v7_42_e2e" in plan and "task-110" in plan

    h = run_cli("form-a11y", "--help")
    assert h.returncode == 0
    for word in ["check", "show", "fix-preview", "fix-apply", "verify"]:
        assert word in h.stdout, word
    for verb in ["check", "show", "fix-preview", "fix-apply", "verify"]:
        hv = run_cli("form-a11y", verb, "--help")
        assert hv.returncode == 0, (verb, hv.stderr)


# --------------------------------------------------------------------------- T02
def test_t02_clean_all_three_forms_overall_pass_and_zero_write(tmp_path):
    root = _root(tmp_path, CLEAN)
    before = _tree(root)
    r, env = _check(root, CLEAN)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert set(env) == {"ok", "exit", "result", "error"}
    assert env["ok"] is True and env["exit"] == 0 and env["error"] is None
    res = env["result"]
    _validate("result", res)
    assert res["schema"] == "nf-a11y-result/1"
    assert res["overall"] == "pass"
    assert res["ruleset"] == fa.RULESET_REF == {"id": "wcag-forms-struct", "version": 1,
                                               "digest": EXAMPLES["ruleset"]["digest"]}
    assert res["per_form"] == {f: {"pass": True, "errors": 0, "warns": 0} for f in ("long", "card", "qa")}
    assert res["counts"] == {"issues": 0, "errors": 0, "warns": 0, "forms_checked": 3, "forms_passed": 3}
    assert res["issues"] == []
    assert res["id"] == EXAMPLES["clean"]["result_id"] and res["result_digest"] == EXAMPLES["clean"]["result_digest"]
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    body = {k: v for k, v in res.items() if k not in ("id", "result_digest")}
    assert res["id"] == "aar_" + digest(body)[:16]

    assert [d["form"] for d in res["docs"]] == ["long", "card", "qa"]
    for d in res["docs"]:
        raw = (root / d["path"]).read_bytes()
        assert d["sha256"] == sha256_hex(raw)
        assert d["doc_id"] == _load(root / d["path"])["id"]
        assert d["doc_digest"] == _load(root / d["path"])["doc_digest"]

    r2, env2 = _check(root, CLEAN)
    assert env2["result"] == res, "同一文档同一 --at 的 check 必须确定可复现"
    assert fa.check(_docs(root, CLEAN), root, at=AT) == res
    assert _tree(root) == before
    _no_store(root)


# --------------------------------------------------------------------------- T03
def test_t03_image_alt_missing_or_empty_located_in_each_form(tmp_path):
    root = _root(tmp_path, CLEAN + BAD)
    r, env = _check(root, BAD)
    assert r.returncode == 0
    res = env["result"]
    _validate("result", res)
    assert res["overall"] == "fail"
    alt_issues = [i for i in res["issues"] if i["rule_id"] in ("image_alt_missing", "image_alt_empty")]
    assert len(alt_issues) == len(EXAMPLES["bad_preview"]["changes"]) == 5
    by_key = {(c["form"], c["pointer"]): c for c in EXAMPLES["bad_preview"]["changes"]}
    got = {}
    for iss in alt_issues:
        key = (iss["form"], iss["pointer"])
        assert key in by_key, key
        ch = by_key[key]
        assert iss["rule_id"] == ch["rule_id"]
        assert iss["path"] == "forms/" + iss["form"] + "_bad.json" == ch["path"]
        assert iss["fix"]["repairable"] is True
        assert iss["fix"]["suggested_alt"] == ch["new"]
        got[key] = (iss["fix"]["from"], iss["fix"]["suggested_alt"])
    assert got == {
        ("long", "/items/4/alt"): ("title", "发射准备"),
        ("long", "/items/5/alt"): ("caption", "空白插图"),
        ("card", "/items/2/image/alt"): ("alt_hints", "离线写作卡片插图"),
        ("card", "/items/3/image/alt"): ("filename", "export card"),
        ("qa", "/items/3/image/alt"): ("filename", "upgrade faq"),
    }
    # qa 也覆盖缺 alt（嵌入图，无 alt 字段）；从 title 推导
    qa = _load(root / "forms" / "qa.json")
    qa2 = copy.deepcopy(qa)
    del qa2["items"][2]["image"]["alt"]
    qa2 = _seal_doc(qa2)
    qa_path = _write_json(tmp_path / "qa_missing_alt.json", qa2)
    # 只给两份文档（缺一个形态）→ NF-FAA-001 零写；三形态必须全查
    r2, env2 = _check(root, CLEAN[:2])
    assert r2.returncode == 1 and _err_code(env2) == "NF-FAA-001"
    assert sorted(_tree(root)) == sorted("forms/" + n for n in CLEAN + BAD)
    # 用 temp 文档替代：通过 fa.check 直接验证（路径 root 外，不写 store）
    res2 = fa.check([str(root / "forms" / "long.json"), str(root / "forms" / "card.json"), str(qa_path)], root, at=AT)
    _validate("result", res2)
    assert res2["overall"] == "fail"
    alt2 = [i for i in res2["issues"] if i["rule_id"] in ("image_alt_missing", "image_alt_empty")]
    assert len(alt2) == 1
    assert (alt2[0]["form"], alt2[0]["pointer"], alt2[0]["rule_id"]) == ("qa", "/items/2/image/alt", "image_alt_missing")
    assert alt2[0]["path"] == qa_path.as_posix()
    assert alt2[0]["fix"] == {"repairable": True, "suggested_alt": "升级流程", "from": "title"}
    # clean 三形态无 alt 问题
    clean = fa.check(_docs(root, CLEAN), root, at=AT)
    assert [i for i in clean["issues"] if i["rule_id"] in ("image_alt_missing", "image_alt_empty")] == []
    _no_store(root)


# --------------------------------------------------------------------------- T04
def test_t04_heading_multiple_h1_and_level_skip_in_all_forms(tmp_path):
    root = _root(tmp_path, CLEAN + BAD)
    r, env = _check(root, BAD)
    res = env["result"]
    _validate("result", res)
    heading = [i for i in res["issues"] if i["rule_id"].startswith("heading_")]
    got = {(i["rule_id"], i["form"], i["pointer"]) for i in heading}
    assert got == {
        ("heading_multiple_h1", "long", "/items/1/level"),
        ("heading_level_skip", "long", "/items/2/level"),
        ("heading_level_skip", "card", "/items/1/level"),
        ("heading_multiple_h1", "card", "/items/4/level"),
        ("heading_level_skip", "qa", "/items/4/level"),
        ("heading_multiple_h1", "qa", "/items/5/level"),
    }
    for i in heading:
        assert i["path"] == "forms/" + i["form"] + "_bad.json"
        assert i["why"] == fa.RULE_BY_ID[i["rule_id"]]["why"]
        assert i["fix"]["repairable"] is False and i["fix"]["reason"]
        assert i["severity"] == "error"
    long_msgs = [i["message"] for i in heading if i["form"] == "long"]
    assert any("h1" in m and "第 2 个" in m for m in long_msgs)
    assert any("h3" in m and "跳" in m for m in long_msgs)
    # clean 不触发
    clean = fa.check(_docs(root, CLEAN), root, at=AT)
    assert [i for i in clean["issues"] if i["rule_id"].startswith("heading_")] == []
    # 首个标题不是 h1 也要报 heading_level_skip，并定位到 /items/0/level
    card = _load(root / "forms" / "card.json")
    card["items"][0]["level"] = 2
    card = _seal_doc(card)
    card_path = _write_json(tmp_path / "card_first_h2.json", card)
    res2 = fa.check([str(root / "forms" / "long.json"), str(card_path), str(root / "forms" / "qa.json")], root, at=AT)
    _validate("result", res2)
    assert res2["overall"] == "fail"
    hs = [i for i in res2["issues"] if i["form"] == "card"]
    assert len(hs) == 1 and hs[0]["rule_id"] == "heading_level_skip" and hs[0]["pointer"] == "/items/0/level"
    assert "首个标题" in hs[0]["message"] and "h2" in hs[0]["message"]
    assert hs[0]["fix"]["repairable"] is False


# --------------------------------------------------------------------------- T05
def test_t05_reading_order_missing_invalid_anomaly(tmp_path):
    root = _root(tmp_path, CLEAN + BAD)
    r, env = _check(root, BAD)
    res = env["result"]
    _validate("result", res)
    ro = [i for i in res["issues"] if i["rule_id"].startswith("reading_order_")]
    got = {(i["rule_id"], i["form"], i["pointer"]) for i in ro}
    assert got == {
        ("reading_order_anomaly", "long", "/reading_order/1"),
        ("reading_order_anomaly", "card", "/reading_order/1"),
        ("reading_order_missing", "qa", "/reading_order"),
    }
    for i in ro:
        assert i["fix"]["repairable"] is False and i["fix"]["reason"]
        assert i["path"] == "forms/" + i["form"] + "_bad.json"
    anomaly = [i for i in ro if i["rule_id"] == "reading_order_anomaly"]
    assert all("排在标题之前" in i["message"] for i in anomaly)
    clean = fa.check(_docs(root, CLEAN), root, at=AT)
    assert [i for i in clean["issues"] if i["rule_id"].startswith("reading_order_")] == []

    base = _load(root / "forms" / "qa.json")

    def _qa_with(ro_value):
        d = copy.deepcopy(base)
        d["reading_order"] = ro_value
        return _seal_doc(d)

    # 未知 id（/reading_order/1）+ 未覆盖 q4（/reading_order）
    p1 = _write_json(tmp_path / "qa_ro_unknown.json", _qa_with(["q0", "zz", "q1", "q2", "q3"]))
    res1 = fa.check([str(root / "forms" / "long.json"), str(root / "forms" / "card.json"), str(p1)], root, at=AT)
    _validate("result", res1)
    inv1 = [i for i in res1["issues"] if i["form"] == "qa"]
    assert {(i["rule_id"], i["pointer"]) for i in inv1} == {
        ("reading_order_invalid", "/reading_order/1"), ("reading_order_invalid", "/reading_order")}
    assert any("不存在" in i["message"] for i in inv1) and any("未覆盖" in i["message"] and "q4" in i["message"] for i in inv1)

    # 重复 id（/reading_order/2）+ 未覆盖 q4
    p2 = _write_json(tmp_path / "qa_ro_dup.json", _qa_with(["q0", "q1", "q1", "q2", "q3"]))
    res2 = fa.check([str(root / "forms" / "long.json"), str(root / "forms" / "card.json"), str(p2)], root, at=AT)
    inv2 = [i for i in res2["issues"] if i["form"] == "qa"]
    assert ("reading_order_invalid", "/reading_order/2") in {(i["rule_id"], i["pointer"]) for i in inv2}
    assert any("重复" in i["message"] for i in inv2)
    # 空数组等同缺失
    p3 = _write_json(tmp_path / "qa_ro_empty.json", _qa_with([]))
    res3 = fa.check([str(root / "forms" / "long.json"), str(root / "forms" / "card.json"), str(p3)], root, at=AT)
    inv3 = [i for i in res3["issues"] if i["form"] == "qa"]
    assert [(i["rule_id"], i["pointer"]) for i in inv3] == [("reading_order_missing", "/reading_order")]


# --------------------------------------------------------------------------- T06
def test_t06_issue_locator_rule_semantics_consistent_across_forms(tmp_path):
    root = _root(tmp_path, BAD)
    r, env = _check(root, BAD)
    res = env["result"]
    _validate("result", res)
    assert len({i["id"] for i in res["issues"]}) == len(res["issues"])
    doc_by_form = {d["form"]: d for d in res["docs"]}
    rule_forms: dict[str, set] = {}
    for iss in res["issues"]:
        for key in ("id", "rule_id", "severity", "form", "doc_id", "path", "pointer", "message", "why", "fix"):
            assert key in iss, key
        assert iss["rule_id"] in fa.RULE_BY_ID
        rule = fa.RULE_BY_ID[iss["rule_id"]]
        assert iss["severity"] == rule["severity"] == "error"
        assert iss["why"] == rule["why"]
        assert iss["message"] and len(iss["message"]) <= 500
        assert iss["pointer"].startswith("/items/") or iss["pointer"].startswith("/reading_order")
        de = doc_by_form[iss["form"]]
        assert iss["path"] == de["path"] and iss["doc_id"] == de["doc_id"]
        assert iss["path"] == "forms/" + iss["form"] + "_bad.json"
        assert iss["id"] == "aai_" + digest({"rule_id": iss["rule_id"], "form": iss["form"],
                                             "doc_id": iss["doc_id"], "pointer": iss["pointer"]})[:16]
        fx = iss["fix"]
        assert fx["repairable"] is bool(rule["fixable"])
        if fx["repairable"]:
            assert fx["suggested_alt"] and fx["suggested_alt"].strip()
            assert fx["from"] in ("title", "caption", "alt_hints", "filename")
        else:
            assert fx["reason"]
        rule_forms.setdefault(iss["rule_id"], set()).add(iss["form"])
    assert rule_forms == {
        "image_alt_missing": {"long", "card"},
        "image_alt_empty": {"long", "card", "qa"},
        "heading_multiple_h1": {"long", "card", "qa"},
        "heading_level_skip": {"long", "card", "qa"},
        "reading_order_anomaly": {"long", "card"},
        "reading_order_missing": {"qa"},
        "card_fields_missing": {"card"},
        "qa_fields_missing": {"qa"},
    }
    # 同一规则 id 在三形态的 why 完全相同（同一套口径）
    for rid in ("heading_multiple_h1", "heading_level_skip", "image_alt_empty"):
        whys = {i["why"] for i in res["issues"] if i["rule_id"] == rid}
        assert whys == {fa.RULE_BY_ID[rid]["why"]}


# --------------------------------------------------------------------------- T07
def test_t07_per_form_and_overall_status_visible(tmp_path):
    root = _root(tmp_path, ALL_DOCS)

    def run(names):
        rr, ee = _check(root, names)
        assert rr.returncode == 0
        out = ee["result"]
        _validate("result", out)
        assert out["counts"]["errors"] == sum(v["errors"] for v in out["per_form"].values())
        assert out["counts"]["warns"] == sum(v["warns"] for v in out["per_form"].values())
        assert out["counts"]["issues"] == out["counts"]["errors"] + out["counts"]["warns"]
        assert out["counts"]["forms_passed"] == sum(1 for v in out["per_form"].values() if v["pass"])
        want = "pass" if all(v["pass"] for v in out["per_form"].values()) else "fail"
        assert out["overall"] == want
        return out

    out = run(CLEAN)
    assert out["overall"] == "pass" and all(v == {"pass": True, "errors": 0, "warns": 0} for v in out["per_form"].values())
    bad = run(BAD)
    assert bad["overall"] == "fail"
    assert bad["per_form"] == {"long": {"pass": False, "errors": 5, "warns": 0},
                               "card": {"pass": False, "errors": 6, "warns": 0},
                               "qa": {"pass": False, "errors": 6, "warns": 0}}
    assert bad["counts"] == {"issues": 17, "errors": 17, "warns": 0, "forms_checked": 3, "forms_passed": 0}
    # 只坏一个形态：其余形态仍各自 pass，overall fail
    for idx, (form, n) in enumerate([("long", 5), ("card", 6), ("qa", 6)]):
        names = list(CLEAN)
        names[idx] = BAD[idx]
        out = run(names)
        assert out["overall"] == "fail"
        assert out["per_form"][form] == {"pass": False, "errors": n, "warns": 0}
        for other in ("long", "card", "qa"):
            if other != form:
                assert out["per_form"][other] == {"pass": True, "errors": 0, "warns": 0}
        assert out["counts"]["forms_passed"] == 2 and out["counts"]["errors"] == n


# --------------------------------------------------------------------------- T08
def test_t08_fix_preview_changes_diff_unrepairable_all_forms(tmp_path):
    root = _root(tmp_path, CLEAN + BAD + FIX)
    report = tmp_path / "report.json"
    r, env = _check(root, FIX, out=report)
    assert r.returncode == 0 and report.is_file()
    rep = env["result"]
    _validate("result", rep)
    before = _tree(root)
    preview_path = tmp_path / "preview.json"
    pr, pe = _preview(root, FIX, report=report, at=AT, expires=EXP, out=preview_path)
    assert pr.returncode == 0, (pr.stdout, pr.stderr)
    pv = pe["result"]
    _validate("preview", pv)
    assert pv["schema"] == "nf-a11y-fix-preview/1"
    assert pv["result"] == {"id": rep["id"], "result_digest": rep["result_digest"], "at": AT}
    assert pv["ruleset"] == fa.RULESET_REF
    assert pv["docs"] == rep["docs"]
    assert pv["counts"] == {"changes": 4, "unrepairable": 0} == EXAMPLES["fix_preview"]["counts"]
    assert pv["unrepairable"] == []
    assert pv["changes"] == EXAMPLES["fix_preview"]["changes"]
    assert [(c["form"], c["path"], c["pointer"], c["old"], c["new"]) for c in pv["changes"]] == [
        ("long", "forms/fix_long.json", "/items/2/alt", None, "发射准备"),
        ("long", "forms/fix_long.json", "/items/3/alt", "", "上线检查清单"),
        ("card", "forms/fix_card.json", "/items/3/image/alt", None, "导出文件命名示意"),
        ("qa", "forms/fix_qa.json", "/items/2/image/alt", "", "upgrade faq"),
    ]
    assert {c["rule_id"] for c in pv["changes"]} == {"image_alt_missing", "image_alt_empty"}
    assert pv["diff"] == EXAMPLES["fix_preview"]["diff"]
    for c in pv["changes"]:
        assert ("a/" + c["path"] + "#" + c["pointer"]) in pv["diff"]
        assert c["new"] in pv["diff"]
    assert pv["id"] == EXAMPLES["fix_preview"]["id"]
    assert pv["preview_digest"] == EXAMPLES["fix_preview"]["preview_digest"]
    body = {k: v for k, v in pv.items() if k not in ("id", "preview_digest")}
    assert pv["id"] == "aap_" + digest(body)[:16]
    assert pv["preview_digest"] == digest({k: v for k, v in pv.items() if k != "preview_digest"})
    assert preview_path.read_bytes() == canonical_bytes(pv) + b"\n"
    assert _tree(root) == before
    _no_store(root)

    # bad 三形态：可修 alt 5 条进 changes，12 条不可修诚实列 unrepairable，不产生假 change
    bp, be = _preview(root, BAD, at=AT, expires=EXP)
    assert bp.returncode == 0
    bpv = be["result"]
    _validate("preview", bpv)
    assert bpv["counts"] == {"changes": 5, "unrepairable": 12} == EXAMPLES["bad_preview"]["counts"]
    assert bpv["changes"] == EXAMPLES["bad_preview"]["changes"]
    assert bpv["id"] == EXAMPLES["bad_preview"]["id"] and bpv["preview_digest"] == EXAMPLES["bad_preview"]["preview_digest"]
    assert {c["form"] for c in bpv["changes"]} == {"long", "card", "qa"}
    unrep = bpv["unrepairable"]
    assert len(unrep) == 12
    assert all(u["rule_id"] in NON_FIXABLE for u in unrep)
    assert all(u["reason"] and u["path"] == "forms/" + u["form"] + "_bad.json" for u in unrep)
    assert {u["rule_id"] for u in unrep} == {"heading_multiple_h1", "heading_level_skip",
                                             "reading_order_anomaly", "reading_order_missing",
                                             "card_fields_missing", "qa_fields_missing"}
    change_ids = {c["issue_id"] for c in bpv["changes"]}
    assert not (change_ids & {u["issue_id"] for u in unrep})
    badres = fa.check(_docs(root, BAD), root, at=AT)
    assert {c["issue_id"] for c in bpv["changes"]} == {i["id"] for i in badres["issues"] if i["fix"]["repairable"]}

    # clean：没有可修项也没有不可修项，changes/unrepairable 都空、diff 为空
    cp, ce = _preview(root, CLEAN, at=AT, expires=EXP)
    assert cp.returncode == 0
    cpv = ce["result"]
    _validate("preview", cpv)
    assert cpv["changes"] == [] and cpv["unrepairable"] == [] and cpv["diff"] == ""
    assert cpv["counts"] == {"changes": 0, "unrepairable": 0}


# --------------------------------------------------------------------------- T09
def test_t09_check_and_preview_read_only_zero_write(tmp_path):
    root = _root(tmp_path, FIX)
    outdir = tmp_path / "out"
    outdir.mkdir()
    # check 无 --out：零写
    r, env = _check(root, FIX)
    assert r.returncode == 0
    _validate("result", env["result"])
    assert sorted(_tree(root)) == sorted("forms/" + n for n in FIX)  # root 仍只有 forms，无 store
    _no_store(root)
    # check --out：只写报告文件，root / store 不变
    before = _tree(root)
    report = outdir / "report.json"
    r, env = _check(root, FIX, out=report)
    assert r.returncode == 0 and report.is_file()
    assert report.read_bytes() == canonical_bytes(env["result"]) + b"\n"
    assert _tree(root) == before
    _no_store(root)
    assert sorted(p.name for p in outdir.iterdir()) == ["report.json"]
    # fix-preview 无 --out：零写（不写 root/store，不出预览文件）
    out_before = _tree(outdir)
    pr, pe = _preview(root, FIX, report=report, at=AT, expires=EXP)
    assert pr.returncode == 0
    _validate("preview", pe["result"])
    assert _tree(root) == before and _tree(outdir) == out_before
    _no_store(root)
    # fix-preview --out：只新增预览文件，root/store 零变化
    preview = outdir / "preview.json"
    pr, pe = _preview(root, FIX, report=report, at=AT, expires=EXP, out=preview)
    assert pr.returncode == 0 and preview.is_file()
    assert preview.read_bytes() == canonical_bytes(pe["result"]) + b"\n"
    assert _tree(root) == before
    _no_store(root)
    assert sorted(p.name for p in outdir.iterdir()) == ["preview.json", "report.json"]
    # 文档字节逐一未变
    for n in FIX:
        assert (root / "forms" / n).read_bytes() == (FORMS_FX / n).read_bytes()


# --------------------------------------------------------------------------- T10
def test_t10_fix_apply_gate_only_target_fields_and_recheck_pass(tmp_path):
    root = _root(tmp_path, FIX)
    originals = {n: (root / "forms" / n).read_bytes() for n in FIX}
    orig_docs = {n: json.loads(b.decode("utf-8")) for n, b in originals.items()}
    report = tmp_path / "report.json"
    preview = tmp_path / "preview.json"
    r, env = _check(root, FIX, out=report)
    assert r.returncode == 0
    pr, pe = _preview(root, FIX, report=report, at=AT, expires=EXP, out=preview)
    assert pr.returncode == 0
    pv = pe["result"]
    before = _tree(root)

    # 写闸：缺 --confirm / --by / --reason、占位名、空理由都 NF-FAA-004 exit1 零写
    for kwargs in [dict(confirm=False), dict(by=None), dict(reason=None), dict(by="ai"), dict(by="Agent"),
                   dict(by="  "), dict(reason="   ")]:
        ar, ae = _apply(root, preview, **kwargs)
        assert ar.returncode == 1, (kwargs, ar.stdout)
        assert ae["ok"] is False and ae["exit"] == 1
        assert _err_code(ae) == "NF-FAA-004", (kwargs, ae.get("error"))
        assert ae["error"]["fix"]
        assert _tree(root) == before, f"写闸失败必须零写：{kwargs}"
        _no_store(root)

    # 成功应用
    ar, ae = _apply(root, preview)
    assert ar.returncode == 0, (ar.stdout, ar.stderr)
    assert ae["ok"] is True and ae["exit"] == 0 and ae["error"] is None
    res = ae["result"]
    _validate("apply", res)
    assert res["schema"] == "nf-a11y-fix-apply-result/1"
    assert res["action"] == "fix_apply" and res["changed"] is True and res["at"] == AT2
    receipt = res["receipt"]
    _validate("receipt", receipt)
    recheck = res["recheck"]
    _validate("result", recheck)
    assert res["overall"] == "pass" and recheck["overall"] == "pass"
    assert recheck["issues"] == [] and res["remaining_issues"] == []
    assert recheck["per_form"] == {f: {"pass": True, "errors": 0, "warns": 0} for f in ("long", "card", "qa")}
    assert recheck["counts"] == {"issues": 0, "errors": 0, "warns": 0, "forms_checked": 3, "forms_passed": 3}
    assert res["all_applied_resolved"] is True
    assert res["resolved_issue_ids"] == [c["issue_id"] for c in pv["changes"]]
    assert len(res["resolved_issue_ids"]) == 4
    assert res["overall"] == EXAMPLES["fix_apply"]["overall"] == "pass"
    assert recheck["id"] == EXAMPLES["fix_apply"]["recheck_id"]
    assert recheck["result_digest"] == EXAMPLES["fix_apply"]["recheck_result_digest"]
    assert receipt["id"] == EXAMPLES["fix_apply"]["receipt_id"]
    assert receipt["receipt_digest"] == EXAMPLES["fix_apply"]["receipt_digest"]
    assert res["receipt_path"] == EXAMPLES["fix_apply"]["receipt_path"] == "form-a11y/receipts/" + receipt["id"] + ".json"
    assert res["apply_digest"] == EXAMPLES["fix_apply"]["apply_digest"]
    assert res["apply_digest"] == digest({k: v for k, v in res.items() if k != "apply_digest"})
    receipt_path = root / res["receipt_path"]
    assert receipt_path.is_file() and receipt_path.read_bytes() == canonical_bytes(receipt) + b"\n"
    assert sha256_hex(receipt_path.read_bytes()) == EXAMPLES["fix_apply"]["receipt_sha256"]
    assert (root / EXAMPLES["fix_apply"]["report_path"]).is_file()
    assert (root / EXAMPLES["fix_apply"]["report_path"]).read_bytes() == canonical_bytes(recheck) + b"\n"

    # receipt 保留：具名人类 by / reason / at / 预览与报告引用 / 旧值 old / docs_before
    assert receipt["by"] == BY and receipt["reason"] == REASON and receipt["at"] == AT2
    assert receipt["action"] == "fix_apply"
    assert receipt["preview"] == {"id": pv["id"], "preview_digest": pv["preview_digest"]}
    assert receipt["result"] == {"id": pv["result"]["id"], "result_digest": pv["result"]["result_digest"], "at": AT}
    assert receipt["changes"] == pv["changes"]
    assert [c["old"] for c in receipt["changes"]] == [None, "", None, ""]
    assert [c["new"] for c in receipt["changes"]] == ["发射准备", "上线检查清单", "导出文件命名示意", "upgrade faq"]
    assert receipt["docs_before"] == [
        {"form": form, "path": "forms/" + n, "sha256": sha256_hex(originals[n]),
         "doc_digest": orig_docs[n]["doc_digest"]}
        for n, form in (("fix_long.json", "long"), ("fix_card.json", "card"), ("fix_qa.json", "qa"))
    ]
    assert receipt["recheck"] == recheck
    assert receipt["before_issues"]
    assert len([i for i in receipt["before_issues"] if i["rule_id"].startswith("image_alt_")]) == 4
    assert receipt["resolved_issue_ids"] == res["resolved_issue_ids"]

    # 只改目标字段：把 changes 套到原文档后应与磁盘文档完全一致（除 alt 与 doc_digest 外无差异）
    for form, name in (("long", "fix_long.json"), ("card", "fix_card.json"), ("qa", "fix_qa.json")):
        new_raw = (root / "forms" / name).read_bytes()
        assert not new_raw.startswith(b"\xef\xbb\xbf") and b"\r" not in new_raw and new_raw.endswith(b"\n")
        new_doc = json.loads(new_raw.decode("utf-8"))
        _validate("doc", new_doc)
        expected = copy.deepcopy(orig_docs[name])
        for c in pv["changes"]:
            if c["form"] == form:
                fa._set_alt(expected, c["pointer"], c["new"])
        expected["doc_digest"] = digest({k: v for k, v in expected.items() if k != "doc_digest"})
        assert new_doc == expected, form
        assert new_raw == canonical_bytes(new_doc) + b"\n"
        assert new_doc["doc_digest"] == digest({k: v for k, v in new_doc.items() if k != "doc_digest"})
        da = [d for d in recheck["docs"] if d["form"] == form][0]
        assert da["sha256"] == sha256_hex(new_raw) and da["doc_digest"] == new_doc["doc_digest"]
        after_ex = EXAMPLES["fix_apply"]["docs_after"][form]
        assert da["sha256"] == after_ex["sha256"] and da["doc_digest"] == after_ex["doc_digest"]
        # 原文档里目标字段之外的一切保持同值（逐 item 逐字段；alt 是目标字段，由上面的整文档对照覆盖）
        for oi, ni in zip(orig_docs[name]["items"], new_doc["items"]):
            assert oi["id"] == ni["id"] and oi["type"] == ni["type"]
            for k in oi:
                if k in ("alt", "doc_digest"):
                    continue
                if k == "image":
                    for ik in oi[k]:
                        if ik != "alt":
                            assert ni[k][ik] == oi[k][ik], (form, oi["id"], "image." + ik)
                else:
                    assert ni[k] == oi[k], (form, oi["id"], k)
    assert sorted(_tree(root)) == sorted(
        ["form-a11y/receipts/" + receipt["id"] + ".json",
         "form-a11y/reports/" + recheck["id"] + ".json"] + ["forms/" + n for n in FIX])

    # verify / show 复检通过可见
    vr, ve = _verify(root, res["receipt_path"])
    assert vr.returncode == 0, (vr.stdout, vr.stderr)
    vres = ve["result"]
    _validate("verify", vres)
    assert vres["verified"] is True and vres["scope"]["artifact"] == "receipt"
    assert vres["items"][0]["overall"] == "pass" and vres["items"][0]["valid"] is True
    sr, se = _show(root, EXAMPLES["fix_apply"]["report_path"])
    assert sr.returncode == 0
    sv = se["result"]
    _validate("show", sv)
    assert sv["state"] == "current" and sv["overall"] == "pass" and sv["issues"] == []
    assert sv["per_form"] == recheck["per_form"]
    assert sv["report"] == recheck
    # 同一预览再次应用：源已变 → stale，NF-FAA-006 零写
    snap = _tree(root)
    ar2, ae2 = _apply(root, preview)
    assert ar2.returncode == 3 and _err_code(ae2) == "NF-FAA-006"
    assert _tree(root) == snap


# --------------------------------------------------------------------------- T11
def test_t11_recheck_honest_when_unrepairable_remain_and_no_fake_fix(tmp_path):
    root = _root(tmp_path, BAD + CLEAN)
    report = tmp_path / "bad_report.json"
    preview = tmp_path / "bad_preview.json"
    r, env = _check(root, BAD, out=report)
    assert r.returncode == 0
    badres = env["result"]
    pr, pe = _preview(root, BAD, report=report, at=AT, expires=EXP, out=preview)
    assert pr.returncode == 0
    pv = pe["result"]
    assert len(pv["changes"]) == 5 and len(pv["unrepairable"]) == 12

    ar, ae = _apply(root, preview)
    assert ar.returncode == 0, (ar.stdout, ar.stderr)
    res = ae["result"]
    _validate("apply", res)
    _validate("receipt", res["receipt"])
    recheck = res["recheck"]
    _validate("result", recheck)
    # 5 条可修 alt 消除；12 条不可修保留；不谎报 overall=pass
    assert res["all_applied_resolved"] is True
    assert len(res["resolved_issue_ids"]) == 5 == len(pv["changes"])
    assert res["overall"] == recheck["overall"] == "fail"
    assert len(recheck["issues"]) == 12 == len(res["remaining_issues"])
    assert _issue_refs(recheck["issues"]) and all(i["rule_id"] in NON_FIXABLE for i in recheck["issues"])
    assert set(res["resolved_issue_ids"]) == {c["issue_id"] for c in pv["changes"]}
    assert not (set(res["resolved_issue_ids"]) & {i["id"] for i in recheck["issues"]})
    assert all(pf["pass"] is False for pf in recheck["per_form"].values())
    assert recheck["counts"]["errors"] == 12 and recheck["counts"]["forms_passed"] == 0
    # unrepairable 内容未被改动
    assert [u["issue_id"] for u in pv["unrepairable"]] == [i["id"] for i in recheck["issues"]]
    assert {u["rule_id"] for u in pv["unrepairable"]} == {i["rule_id"] for i in recheck["issues"]}
    assert {u["pointer"] for u in pv["unrepairable"]} == {i["pointer"] for i in recheck["issues"]}
    # 原始 17 条违规记录在 receipt.before_issues；before_issues 中 5 条可修已全部消失
    assert len(res["receipt"]["before_issues"]) == 17
    assert {i["id"] for i in badres["issues"]} == {i["id"] for i in res["receipt"]["before_issues"]}
    # receipt verify 通过且 overall=fail 诚实
    vr, ve = _verify(root, res["receipt_path"])
    assert vr.returncode == 0, (vr.stdout, vr.stderr)
    assert ve["result"]["verified"] is True and ve["result"]["items"][0]["overall"] == "fail"
    sr, se = _show(root, EXAMPLES["fix_apply"]["report_path"].replace(EXAMPLES["fix_apply"]["recheck_id"], recheck["id"]))
    assert sr.returncode == 0
    assert se["result"]["overall"] == "fail" and len(se["result"]["issues"]) == 12

    # 修复后重新 fix-preview：changes=0、unrepairable=12；apply 拒绝且零写（不可修不假装）
    p2, e2 = _preview(root, BAD, at=AT2, expires=EXP)
    assert p2.returncode == 0
    pv2 = e2["result"]
    _validate("preview", pv2)
    assert pv2["counts"] == {"changes": 0, "unrepairable": 12} and pv2["changes"] == [] and pv2["diff"] == ""
    p2path = _write_json(tmp_path / "bad_preview_after.json", pv2)
    snap = _tree(root)
    ar2, ae2 = _apply(root, p2path, at=AT2)
    assert ar2.returncode == 1 and _err_code(ae2) == "NF-FAA-005"
    assert _tree(root) == snap
    # clean 文档的预览零 changes，apply 同样 005 零写
    cp, ce = _preview(root, CLEAN, at=AT, expires=EXP)
    cpv = ce["result"]
    assert cpv["changes"] == [] and cpv["unrepairable"] == []
    cpath = _write_json(tmp_path / "clean_preview.json", cpv)
    snap2 = _tree(root)
    ar3, ae3 = _apply(root, cpath)
    assert ar3.returncode == 1 and _err_code(ae3) == "NF-FAA-005"
    assert _tree(root) == snap2


# --------------------------------------------------------------------------- T12
def test_t12_stale_and_tamper_docs_report_preview_receipt(tmp_path):
    # ---- a) stale：改源（有效重签 doc_digest）→ 旧报告/预览 stale
    root = _root(tmp_path, FIX, sub="r_stale")
    report = tmp_path / "stale_report.json"
    preview = tmp_path / "stale_preview.json"
    r, env = _check(root, FIX, out=report)
    assert r.returncode == 0
    pr, pe = _preview(root, FIX, report=report, at=AT, expires=EXP, out=preview)
    assert pr.returncode == 0
    snap = _tree(root)

    doc = _load(root / "forms" / "fix_long.json")
    doc["items"][1]["text"] = "这一段被改写后再重签（合法的新文档）。"
    doc["doc_digest"] = digest({k: v for k, v in doc.items() if k != "doc_digest"})
    (root / "forms" / "fix_long.json").write_bytes(canonical_bytes(doc) + b"\n")
    new_snap = _tree(root)

    sr, se = _show(root, report)
    assert sr.returncode == 3 and _err_code(se) == "NF-FAA-006"
    assert se["result"]["state"] == "stale" and se["result"]["problems"][0]["code"] == "doc_changed"
    vr, ve = _verify(root, report)
    assert vr.returncode == 3 and _err_code(ve) == "NF-FAA-006"
    assert ve["result"]["verified"] is False and ve["result"]["items"][0]["stale"] is True
    pr2, pe2 = _preview(root, FIX, report=report, at=AT, expires=EXP)
    assert pr2.returncode == 3 and _err_code(pe2) == "NF-FAA-006"
    pvr, pve = _verify(root, preview)
    assert pvr.returncode == 3 and _err_code(pve) == "NF-FAA-006"
    ar, ae = _apply(root, preview)
    assert ar.returncode == 3 and _err_code(ae) == "NF-FAA-006"
    assert _tree(root) == new_snap, "stale 的 show/verify/fix-preview/fix-apply 必须零写"
    _no_store(root)

    # ---- b) 过期 preview：expires_at 早于 apply.at → 006 零写
    rootb = _root(tmp_path, FIX, sub="r_expired")
    reportb = tmp_path / "exp_report.json"
    previewb = tmp_path / "exp_preview.json"
    rb, eb = _check(rootb, FIX, out=reportb)
    assert rb.returncode == 0
    pb, peb = _preview(rootb, FIX, report=reportb, at=AT, expires="2026-12-19T12:05:00Z", out=previewb)
    assert pb.returncode == 0
    snapb = _tree(rootb)
    arb, aeb = _apply(rootb, previewb, at=AT2)
    assert arb.returncode == 3 and _err_code(aeb) == "NF-FAA-006"
    assert "过期" in (aeb["error"]["message"] or "")
    assert _tree(rootb) == snapb
    _no_store(rootb)

    # ---- c) tamper doc：改字段不重签 doc_digest → check NF-FAA-003
    rootc = _root(tmp_path, FIX, sub="r_doc_tamper")
    p = rootc / "forms" / "fix_long.json"
    d = _load(p)
    d["title"] = "被篡改的标题"
    p.write_bytes(canonical_bytes(d) + b"\n")
    snapc = _tree(rootc)
    rc, ec = _check(rootc, FIX)
    assert rc.returncode == 3 and _err_code(ec) == "NF-FAA-003"
    assert _tree(rootc) == snapc
    _no_store(rootc)

    # ---- d) tamper report：改 overall 不重算 digest → show/verify 003 零写
    rootd = _root(tmp_path, FIX, sub="r_report_tamper")
    reportd = tmp_path / "tamper_report.json"
    rd, ed = _check(rootd, FIX, out=reportd)
    assert rd.returncode == 0
    tr = _load(reportd)
    assert tr["overall"] == "fail"
    tr["overall"] = "pass"
    reportd.write_bytes(canonical_bytes(tr) + b"\n")
    snapd = _tree(rootd)
    sd, sed = _show(rootd, reportd)
    assert sd.returncode == 3 and _err_code(sed) == "NF-FAA-003"
    vd, ved = _verify(rootd, reportd)
    assert vd.returncode == 3 and _err_code(ved) == "NF-FAA-003"
    assert ved["result"]["verified"] is False and ved["result"]["items"][0]["valid"] is False
    assert _tree(rootd) == snapd
    _no_store(rootd)

    # ---- e) tamper preview：改 change.new 不重算 digest → fix-apply/verify 003 零写
    roote = _root(tmp_path, FIX, sub="r_preview_tamper")
    reporte = tmp_path / "e_report.json"
    previewe = tmp_path / "tamper_preview.json"
    re_, ee = _check(roote, FIX, out=reporte)
    assert re_.returncode == 0
    rp, ep = _preview(roote, FIX, report=reporte, at=AT, expires=EXP, out=previewe)
    assert rp.returncode == 0
    tp = _load(previewe)
    tp["changes"][0]["new"] = "被篡改的 alt"
    previewe.write_bytes(canonical_bytes(tp) + b"\n")
    snape = _tree(roote)
    ae_, aee = _apply(roote, previewe)
    assert ae_.returncode == 3 and _err_code(aee) == "NF-FAA-003"
    ve_, vee = _verify(roote, previewe)
    assert ve_.returncode == 3 and _err_code(vee) == "NF-FAA-003"
    assert _tree(roote) == snape
    _no_store(roote)

    # ---- f) tamper receipt：改 by（另一具名）不重算 → verify receipt/root 003
    rootf = _root(tmp_path, FIX, sub="r_receipt_tamper")
    reportf = tmp_path / "f_report.json"
    previewf = tmp_path / "f_preview.json"
    rf, ef = _check(rootf, FIX, out=reportf)
    assert rf.returncode == 0
    pf, pef = _preview(rootf, FIX, report=reportf, at=AT, expires=EXP, out=previewf)
    assert pf.returncode == 0
    af, aef = _apply(rootf, previewf)
    assert af.returncode == 0
    receipt_path = rootf / aef["result"]["receipt_path"]
    rcpt = _load(receipt_path)
    rcpt["by"] = "李雷"
    receipt_path.write_bytes(canonical_bytes(rcpt) + b"\n")
    snapf = _tree(rootf)
    vf, vef = _verify(rootf, aef["result"]["receipt_path"])
    assert vf.returncode == 3 and _err_code(vef) == "NF-FAA-003"
    assert vef["result"]["items"][0]["artifact"] == "receipt" and vef["result"]["items"][0]["stale"] is False
    vrf, vref = _verify(rootf)
    assert vrf.returncode == 3 and _err_code(vref) == "NF-FAA-003"
    assert vref["result"]["verified"] is False and vref["result"]["counts"]["invalid"] >= 1
    assert _tree(rootf) == snapf


# --------------------------------------------------------------------------- T13
def test_t13_cli_human_output_perf_verify_root_and_pure_python(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _root(tmp_path, ALL_DOCS)
    # human check（--json 缺省 false）：状态/定位/why 可读
    hr = run_cli("form-a11y", "check", *_docs(root, BAD), "--root", str(root), "--at", AT)
    assert hr.returncode == 0, hr.stderr
    for word in ["overall=fail", "long: FAIL", "card: FAIL", "qa: FAIL", "image_alt_missing",
                 "form=long", "path=forms/long_bad.json", "pointer=/items/4/alt", "why:", "unrepairable"]:
        assert word in hr.stdout, word
    hc = run_cli("form-a11y", "check", *_docs(root, CLEAN), "--root", str(root), "--at", AT)
    assert hc.returncode == 0
    for word in ["overall=pass", "long: PASS", "card: PASS", "qa: PASS"]:
        assert word in hc.stdout, word

    # root flag 放在子命令之前也能用；JSON 单行信封
    rr = run_cli("--json", "form-a11y", "--root", str(root), "check", *_docs(root, CLEAN), "--at", AT)
    assert rr.returncode == 0 and "\n" not in rr.stdout.strip()
    assert rr.json()["result"]["overall"] == "pass"

    # perf：check / fix-preview / apply 在本地小夹具上远低于阈值
    report = tmp_path / "perf_report.json"
    preview = tmp_path / "perf_preview.json"
    t0 = time.perf_counter()
    r1 = run_cli("--json", "form-a11y", "check", *_docs(root, FIX), "--root", str(root), "--at", AT, "--out", str(report))
    t1 = time.perf_counter()
    assert r1.returncode == 0, t1 - t0
    perf_results.append(perf_gate.check_samples("v7_42_e2e.t1_minus_t0.max", budget_ms=10000.0, metric="max", samples_ms=[(t1 - t0) * 1000.0], environment=_perf_env))
    hp = run_cli("form-a11y", "fix-preview", *_docs(root, FIX), "--root", str(root), "--at", AT,
                 "--expires-at", EXP, "--report", str(report), "--out", str(preview))
    t2 = time.perf_counter()
    assert hp.returncode == 0, t2 - t1
    perf_results.append(perf_gate.check_samples("v7_42_e2e.t2_minus_t1.max", budget_ms=10000.0, metric="max", samples_ms=[(t2 - t1) * 1000.0], environment=_perf_env))
    for word in ["changes=4", "unrepairable=0", "old=", "new=", "diff:", "+ alt:", "preview_digest=", "form=long"]:
        assert word in hp.stdout, word
    ha = run_cli("form-a11y", "fix-apply", str(preview), "--root", str(root), "--confirm", "--by", BY,
                 "--reason", REASON, "--at", AT2)
    t3 = time.perf_counter()
    assert ha.returncode == 0, (ha.stdout, ha.stderr)
    perf_results.append(perf_gate.check_samples("v7_42_e2e.t3_minus_t2.max", budget_ms=10000.0, metric="max", samples_ms=[(t3 - t2) * 1000.0], environment=_perf_env))
    for word in ["overall=pass", "receipt=", "PASS", "recheck id=", "by=" + BY, "reason=" + REASON,
                 "old=", "new="]:
        assert word in ha.stdout, word

    # 只读命令零写：show / verify / verify root
    snap = _tree(root)
    hs = run_cli("form-a11y", "show", EXAMPLES["fix_apply"]["report_path"], "--root", str(root))
    assert hs.returncode == 0, hs.stderr
    for word in ["state=current", "overall=pass", "long: PASS", "result_digest=", "show_digest="]:
        assert word in hs.stdout, word
    hv = run_cli("form-a11y", "verify", "--root", str(root))
    assert hv.returncode == 0, hv.stderr
    for word in ["verify ✓", "verified=true", "checks:", "scope=root"]:
        assert word in hv.stdout, word
    assert _tree(root) == snap

    # verify root（JSON）：刚 apply 后 root 里有复检报告 + receipt，应全部 verified
    vr, ve = _verify(root)
    assert vr.returncode == 0, (vr.stdout, vr.stderr)
    vres = ve["result"]
    _validate("verify", vres)
    assert vres["verified"] is True and vres["scope"] == {"kind": "root", "artifact": "root", "target": None}
    assert vres["counts"] == {"artifacts": 2, "valid": 2, "invalid": 0, "stale": 0}
    assert {it["artifact"] for it in vres["items"]} == {"report", "receipt"}
    assert all(it["valid"] is True and it["overall"] == "pass" for it in vres["items"])
    assert vres["verify_digest"] == digest({k: v for k, v in vres.items() if k != "verify_digest"})

    # 空 root verify：verified=true counts 0 且零写（不建目录）
    empty = tmp_path / "empty_root"
    vr0, ve0 = _verify(empty)
    assert vr0.returncode == 0 and ve0["result"]["verified"] is True
    assert ve0["result"]["counts"] == {"artifacts": 0, "valid": 0, "invalid": 0, "stale": 0}
    assert not empty.exists() or _tree(empty) == {}

    # 纯 Python：模块不依赖网络/子进程/外部引擎
    src = (REPO / "app" / "cli" / "nf_app" / "form_a11y.py").read_text(encoding="utf-8")
    for bad_mod in ("subprocess", "requests", "urllib", "socket", "httpx"):
        assert ("import " + bad_mod) not in src and ("from " + bad_mod) not in src, bad_mod
    assert "from .canonical import" in src and "jsonschema" in src
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- T14
def test_t14_regression_hygiene_docs_and_no_temp_leaks():
    for cmd, words in [("multiform-export", ["run", "show", "verify"]),
                       ("live-lint", ["check", "verify"]),
                       ("multiform", ["build", "show", "verify"]),
                       ("form-pack", ["validate", "project", "verify"]),
                       ("delivery-spec", ["generate", "outputs", "verify"]),
                       ("repair", ["plan", "show", "verify"]),
                       ("i18n", ["build", "status", "verify"])]:
        r = run_cli(cmd, "--help")
        assert r.returncode == 0, (cmd, r.stderr)
        for word in words:
            assert word in r.stdout, (cmd, word)
    root_help = run_cli("--help")
    assert root_help.returncode == 0
    assert "form-a11y" in root_help.stdout and "multiform-export" in root_help.stdout

    git = shutil.which("git")
    if git:
        paths = ["app/cli/nf_app/form_pack.py", "app/cli/nf_app/multiform.py", "app/cli/nf_app/multiform_export.py",
                 "app/cli/nf_app/live_lint.py", "app/cli/nf_app/repair.py", "app/cli/nf_app/i18n.py",
                 "app/cli/nf_app/canonical.py", "app/cli/nf_app/errors.py", "app/cli/nf_app/delivery_spec.py"]
        p = subprocess.run([git, "-C", str(REPO), "diff", "--name-only", "--", *paths],
                           capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0 and p.stdout.strip() == "", p.stdout

    files = [
        REPO / "app" / "cli" / "nf_app" / "form_a11y.py",
        REPO / "app" / "cli" / "nf_app" / "commands" / "form_a11y_cmd.py",
        REPO / "app" / "cli" / "nf_app" / "cli.py",
        REPO / "app" / "schema" / "error_codes.json",
        REPO / "app" / "docs" / "CLI.md",
        REPO / "app" / "tests" / "test_v7_42_e2e.py",
        PLAN_DOC,
    ]
    files += sorted(SCHEMA_ROOT.glob("*.json")) + sorted(FX.glob("*.json")) + sorted(FORMS_FX.glob("*.json"))
    for f in files:
        data = f.read_bytes()
        assert data, f
        assert not data.startswith(b"\xef\xbb\xbf"), f
        assert b"\r" not in data, f
        data.decode("utf-8")
        if f.suffix == ".json":
            json.loads(data.decode("utf-8"))
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 9
    assert len(list(FX.glob("*.json"))) == 2 and len(list(FORMS_FX.glob("*.json"))) == 9

    doc = CLI_DOC.read_text(encoding="utf-8")
    assert doc.count("## 104.") == 1 and "nf form-a11y" in doc
    assert "NF-FAA-006" in doc and "MCP/Studio 如实未做" in doc
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "test_v7_42_e2e" in plan and "task-110" in plan

    ec = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in ec["codes"]]
    assert len(codes) == len(set(codes))
    for code in ("NF-FAA-001", "NF-FAA-002", "NF-FAA-003", "NF-FAA-004", "NF-FAA-005", "NF-FAA-006",
                 "NF-MFX-006", "NF-FPK-006", "NF-LL-001"):
        assert code in codes, code

    for base in (REPO / "app" / "cli" / "nf_app", FX, SCHEMA_ROOT):
        bad = [p.name for p in base.iterdir() if ".tmp-" in p.name or p.name.startswith("undefined") or p.name == "temp"]
        assert not bad, (base, bad)
