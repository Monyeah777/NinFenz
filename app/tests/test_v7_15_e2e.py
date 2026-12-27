"""V7-15 自动修复候选（nf-repair-session/1 + nf-repair-candidate/1）e2e（14 道）。

覆盖 S1–S5：closed schema/夹具/错误码；plan 确定性候选（add_alt/fix_link/adjust_length/fill_required）why/basis/preview；
无来源/无匹配/无上限/无默认/已命中/同分 → unapplicable 不编造；预览不写目标（树哈希/目标字节）；accept 仅 target_path
单点变化 + receipt/digests/recheck + 幂等 already；reject 保留 reason 不改目标；多候选独立 accept/reject 与状态冲突；
history generated/accepted/rejected/applied/undone + revision/digests；undo 原始字节快照精确回退并可再 accept；
tamper→NF-RPR-003 / 重签语义→002 / 目标 stale→004 / 缺参→006 / 状态冲突→008 / revision→009 全 fail-closed 零写；
verify 强校验报告；CLI JSON/human/help/constraint-report 适配；性能/回归/docs §77 / 方案 §10。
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
from nf_app import repair as rp  # noqa: E402
from nf_app.canonical import digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-15_AUTO_REPAIR_CANDIDATES_TOP_BENCHMARK.md"
R_SCHEMA_DIR = SCHEMA_DIR / "repair"
SESSION_SCHEMA = R_SCHEMA_DIR / "nf-repair-session.schema.json"
CAND_SCHEMA = R_SCHEMA_DIR / "nf-repair-candidate.schema.json"
VERIFY_SCHEMA = R_SCHEMA_DIR / "nf-repair-verify.schema.json"
FX = REPO / "app" / "fixtures" / "repair"
VALID = FX / "valid"
INVALID = FX / "invalid"
TARGET_FIX = VALID / "target.json"
ISSUES_FIX = VALID / "issues.json"
REPORT_FIX = VALID / "constraint-report.json"
TARGET_DOC = json.loads(TARGET_FIX.read_text(encoding="utf-8"))
ISSUES = json.loads(ISSUES_FIX.read_text(encoding="utf-8"))
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
AT = "2026-12-19T00:40:00Z"


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("repair", "--root", str(root)) if human else ("--json", "repair", "--root", str(root))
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


def _write(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _js(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _schema(path: Path, obj) -> None:
    Draft202012Validator(_read(path)).validate(obj)


def _resign(session: dict) -> dict:
    session["session_digest"] = digest({k: v for k, v in session.items() if k != "session_digest"})
    return session


def _all(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): _sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def _root(tmp_path: Path, name: str = "root") -> tuple[Path, Path]:
    root = tmp_path / name
    root.mkdir(parents=True)
    target = root / "target.json"
    target.write_bytes(TARGET_FIX.read_bytes())
    (root / "other.json").write_bytes(b'{"untouched":"other document","n":1}\n')
    (root / "notes.txt").write_text("sentinel: do not touch\n", encoding="utf-8")
    return root, target


def _sfile(root: Path, sid: str) -> Path:
    return root / "repair-sessions" / (sid + ".json")


def _snapfile(root: Path, sid: str) -> Path:
    return root / "repair-sessions" / "snapshots" / (sid + ".orig.json")


def _plan(root: Path, target: Path, issues=None, sid=None, confirm: bool = True) -> dict:
    return rp.plan_session(root, target, ISSUES if issues is None else issues, session_id=sid, by="tester", at=AT, confirm=confirm)


def _accept(root: Path, sid: str, cid: str, **kw) -> dict:
    kw.setdefault("confirm", True)
    kw.setdefault("by", "tester")
    kw.setdefault("at", "2026-12-19T00:41:00Z")
    return rp.accept_candidate(root, sid, cid, **kw)


def _reject(root: Path, sid: str, cid: str, reason: str = "not desirable", **kw) -> dict:
    kw.setdefault("confirm", True)
    kw.setdefault("by", "tester")
    kw.setdefault("at", "2026-12-19T00:42:00Z")
    return rp.reject_candidate(root, sid, cid, reason=reason, **kw)


def _raises(code: str, fn):
    try:
        fn()
    except AppError as exc:
        assert exc.code == code, (code, exc.code, exc.message)
        assert exc.message and exc.fix
        return exc
    raise AssertionError("expected AppError %s" % code)


def _by_path(session: dict, ptr: str) -> dict:
    hits = [c for c in session["candidates"] if c["target_path"] == ptr]
    assert hits, ptr
    return hits[0]


def _by_kind(session: dict, kind: str) -> list[dict]:
    return [c for c in session["candidates"] if c["kind"] == kind]


def _changed(a, b, prefix: str = "") -> set:
    if a == b:
        return set()
    if isinstance(a, dict) and isinstance(b, dict):
        out = set()
        for k in set(a) | set(b):
            p = prefix + "/" + str(k).replace("~", "~0").replace("/", "~1")
            if k not in a or k not in b:
                out.add(p)
            else:
                out |= _changed(a[k], b[k], p)
        return out
    if isinstance(a, list) and isinstance(b, list):
        out = set()
        for i in range(max(len(a), len(b))):
            p = prefix + "/" + str(i)
            if i >= len(a) or i >= len(b):
                out.add(p)
            else:
                out |= _changed(a[i], b[i], p)
        return out
    return {prefix}


def _core(c: dict) -> dict:
    return {k: c[k] for k in ("id", "session_id", "issue_ref", "kind", "target_path", "operation", "why", "basis", "preview")}


# --------------------------------------------------------------------------- q01
def test_q01_schemas_fixtures_help_and_error_codes(tmp_path):
    for path in (SESSION_SCHEMA, CAND_SCHEMA, VERIFY_SCHEMA):
        sch = _read(path)
        Draft202012Validator.check_schema(sch)
        if path != CAND_SCHEMA:
            assert sch["additionalProperties"] is False, path.name
    assert _read(CAND_SCHEMA)["$defs"]["candidate"]["additionalProperties"] is False
    ssch = _read(SESSION_SCHEMA)
    assert {"schema", "id", "revision", "created_at", "created_by", "target", "issues", "snapshot",
            "original_sha256", "candidates", "current_digest", "history", "session_digest"} <= set(ssch["required"])
    csch = _read(CAND_SCHEMA)
    cdef = csch["$defs"]["candidate"]
    assert cdef["additionalProperties"] is False
    assert {"id", "session_id", "issue_ref", "kind", "target_path", "operation", "why", "basis", "preview",
            "state", "receipt", "rejection"} <= set(cdef["required"])
    assert cdef["properties"]["state"]["enum"] == ["proposed", "accepted", "rejected", "applied", "unapplicable"]
    assert cdef["properties"]["kind"]["enum"] == ["add_alt", "fix_link", "adjust_length", "fill_required"]
    assert set(csch["$defs"]["operation"]["properties"]) == {"op", "value"}
    assert csch["$defs"]["operation"]["additionalProperties"] is False
    assert set(csch["$defs"]["preview"]["required"]) == {"before", "after", "diff", "diff_digest", "before_digest", "after_digest"}
    _schema(VERIFY_SCHEMA, {"schema": "nf-repair-verify/1", "verified": True, "session_id": "x",
                            "checks": {k: True for k in ("schema", "digest", "target_freshness", "candidates", "previews", "history", "receipts", "states")},
                            "issues": [], "candidates_checked": 0, "applied_checked": 0,
                            "current_digest": "0" * 64, "session_digest": "0" * 64, "verify_digest": "0" * 64})
    # 夹具：真实目标 JSON 对象 + 15 条混合 issues（四类）
    assert isinstance(TARGET_DOC, dict) and TARGET_DOC["id"] == "doc-repair-demo" and len(TARGET_DOC["blocks"]) == 14
    assert ISSUES["schema"] == "nf-repair-issues/1" and len(ISSUES["issues"]) == 15
    assert {i["kind"] for i in ISSUES["issues"]} == {"add_alt", "fix_link", "adjust_length", "fill_required"}
    assert len(rp.normalize_issues(ISSUES)) == 15
    # invalid 夹具：normalize 阶段或 plan 语义阶段拒绝（002），零写
    for name in ("issues-unknown-kind.json", "issues-bad-pointer.json", "issues-duplicate-id.json",
                 "issues-unknown-field.json", "issues-empty.json", "issues-bad-hint.json"):
        with pytest.raises(AppError) as ei:
            rp.normalize_issues(_read(INVALID / name))
        assert ei.value.code == "NF-RPR-002", name
    root, target = _root(tmp_path)
    for name in ("issues-missing-parent.json", "issues-root-path.json"):
        with pytest.raises(AppError) as ei:
            _plan(root, target, _read(INVALID / name))
        assert ei.value.code == "NF-RPR-002", name
        assert not (root / "repair-sessions").exists()
    assert isinstance(_read(INVALID / "target-array.json"), list)
    array_target = root / "array-target.json"
    _write(array_target, [1, 2, 3])
    with pytest.raises(AppError) as ei:
        _plan(root, array_target, [{"id": "i1", "kind": "add_alt", "code": "x", "path": "/0/alt", "message": "m"}])
    assert ei.value.code == "NF-RPR-002"
    assert not (root / "repair-sessions").exists()
    # 错误码 NF-RPR-001..010
    exits = {"NF-RPR-001": 1, "NF-RPR-002": 1, "NF-RPR-003": 3, "NF-RPR-004": 3, "NF-RPR-005": 2,
             "NF-RPR-006": 1, "NF-RPR-007": 3, "NF-RPR-008": 3, "NF-RPR-009": 3, "NF-RPR-010": 1}
    for code, ex in exits.items():
        assert code in CODES and CODES[code]["exit"] == ex and CODES[code]["severity"] == "error", code
        assert CODES[code]["message"] and CODES[code]["fix"]
    h = run_cli("repair", "--help")
    assert h.returncode == 0 and "repair" in h.stdout
    for sub in ("plan", "list", "show", "accept", "reject", "undo", "verify"):
        hs = run_cli("repair", sub, "--help")
        assert hs.returncode == 0 and sub in hs.stdout, (sub, hs.stderr[:300])
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    r = _plan(root, target)
    _schema(SESSION_SCHEMA, r["session"])
    for c in r["session"]["candidates"]:
        _schema(CAND_SCHEMA, c)
    assert not _read(VERIFY_SCHEMA).get("additionalProperties", True) is True


# --------------------------------------------------------------------------- q02
def test_q02_plan_preview_does_not_write_target(tmp_path):
    root, target = _root(tmp_path)
    before_all = _all(root)
    before_target = _sha(target)
    before_doc = _read(target)
    r = _plan(root, target)
    s = r["session"]
    assert r["status"] == "created" and r["written"] is True and r["target_unchanged"] is True
    assert _sha(target) == before_target and _read(target) == before_doc
    after_all = _all(root)
    added = set(after_all) - set(before_all)
    assert added == {"repair-sessions/%s.json" % s["id"], "repair-sessions/snapshots/%s.orig.json" % s["id"]}, added
    for k in before_all:
        assert after_all[k] == before_all[k], k
    assert _snapfile(root, s["id"]).read_bytes() == TARGET_FIX.read_bytes()
    assert sha256_hex(_snapfile(root, s["id"]).read_bytes()) == s["original_sha256"]
    assert s["snapshot"] == before_doc and s["target"]["digest"] == digest(before_doc)
    assert s["current_digest"] == digest(before_doc) and s["target"]["path"] == str(target.resolve())
    assert s["session_digest"] == digest({k: v for k, v in s.items() if k != "session_digest"})
    assert len(s["candidates"]) == 15 and len(s["history"]) == 15 and s["revision"] == 1
    assert all(h["action"] == "generated" for h in s["history"])
    assert set(h["candidate_id"] for h in s["history"]) == {c["id"] for c in s["candidates"]}
    # 每条候选有 why/basis/preview/digests；proposed diff 单条且应用后变更集合 == {target_path}
    for c in s["candidates"]:
        _schema(CAND_SCHEMA, c)
        pv = c["preview"]
        assert c["why"] and c["basis"]["kind"] and c["basis"]["detail"]
        assert pv["before_digest"] == digest(pv["before"]) and pv["after_digest"] == digest(pv["after"])
        assert pv["diff_digest"] == digest(pv["diff"])
        if c["state"] == "proposed":
            assert c["operation"]["value"] is not None
            assert pv["diff"] == [{"op": "add" if c["operation"]["op"] == "add" else "replace",
                                   "path": c["target_path"], "before": pv["before"], "after": pv["after"]}]
            new_doc = rp._apply_op(before_doc, c["target_path"], c["operation"]["op"], c["operation"]["value"])
            assert _changed(before_doc, new_doc) == {c["target_path"]}
            ex, nv = rp._get_at(new_doc, c["target_path"])
            assert ex and digest(nv) == pv["after_digest"]
        else:
            assert c["state"] == "unapplicable" and c["operation"]["value"] is None
            assert c["basis"]["kind"] == "none" and pv["diff"] == [] and pv["before"] == pv["after"]
    # 幂等 already：不重写任何字节
    bytes_before = _all(root)
    r2 = _plan(root, target)
    assert r2["status"] == "already" and r2["written"] is False and r2["session"] == s
    assert _all(root) == bytes_before
    # 缺 --confirm → 006 零写
    _raises("NF-RPR-006", lambda: _plan(root, target, confirm=False))
    assert _all(root) == bytes_before and not (root / "repair-sessions" / "rps_unused.json").exists()
    # 同目标同 issues 显式不同 id 可建；同 id 不同内容 → 007 零写
    r3 = _plan(root, target, sid="rps_custom_one")
    assert r3["status"] == "created" and r3["session"]["id"] == "rps_custom_one"
    bytes_before = _all(root)
    with pytest.raises(AppError) as ei:
        _plan(root, target, {"schema": "nf-repair-issues/1", "issues": [ISSUES["issues"][0]]}, sid="rps_custom_one")
    assert ei.value.code == "NF-RPR-007"
    assert _all(root) == bytes_before
    # list 只读
    lr = rp.list_sessions(root)
    assert lr["count"] == 2 and all(row["valid"] for row in lr["sessions"])
    assert lr["list_digest"] == digest({k: v for k, v in lr.items() if k != "list_digest"})
    assert _all(root) == bytes_before


# --------------------------------------------------------------------------- q03
def test_q03_add_alt_candidates_and_basis(tmp_path):
    root, target = _root(tmp_path)
    s = _plan(root, target)["session"]
    by = lambda p: _by_path(s, p)
    assert [by("/blocks/0/alt")["basis"]["kind"], by("/blocks/0/alt")["preview"]["after"]] == ["object_title", "Hero banner"]
    assert by("/blocks/0/alt")["basis"]["ref"] == "/blocks/0/title"
    assert [by("/blocks/1/alt")["basis"]["kind"], by("/blocks/1/alt")["preview"]["after"]] == ["object_caption", "Team offsite 2026"]
    assert by("/blocks/1/alt")["basis"]["ref"] == "/blocks/1/caption"
    assert [by("/blocks/2/alt")["basis"]["kind"], by("/blocks/2/alt")["preview"]["after"]] == ["filename", "nf-logo.svg"]
    assert by("/blocks/2/alt")["basis"]["ref"] == "/blocks/2/src"
    assert by("/blocks/10/alt")["basis"]["kind"] == "explicit_hint"
    assert by("/blocks/10/alt")["preview"]["after"] == "Explicit human-supplied alt"
    bare = by("/blocks/3/alt")
    assert bare["state"] == "unapplicable" and bare["basis"]["kind"] == "none"
    assert bare["operation"]["value"] is None and bare["preview"]["before"] is None and bare["preview"]["after"] is None
    assert "不编造" in bare["why"]
    for c in _by_kind(s, "add_alt"):
        assert c["operation"]["op"] == ("add" if c["target_path"] != "/blocks/10/alt" else "add")
        assert c["issue_ref"]["path"] == c["target_path"]
        assert c["why"] and c["basis"]["detail"]
    # 确定性：同 snapshot+issues → 候选全等（含 id/preview/why/basis）
    again = rp.generate_candidates(s["id"], s["snapshot"], rp.normalize_issues(ISSUES))
    assert again == s["candidates"]
    # 显式 hint 优先于 title
    root2, target2 = _root(tmp_path, "root2")
    hinted = copy.deepcopy(ISSUES)
    hinted["issues"][0]["hint"] = {"alt": "Override title alt"}
    s2 = _plan(root2, target2, hinted)["session"]
    c0 = _by_path(s2, "/blocks/0/alt")
    assert c0["basis"]["kind"] == "explicit_hint" and c0["preview"]["after"] == "Override title alt"
    # 已有非空 alt → unapplicable（不覆盖）
    root3, target3 = _root(tmp_path, "root3")
    doc = copy.deepcopy(TARGET_DOC)
    doc["blocks"][0]["alt"] = "existing alt"
    _write(target3, doc)
    s3 = _plan(root3, target3, {"issues": [ISSUES["issues"][0]]})["session"]
    c3 = _by_path(s3, "/blocks/0/alt")
    assert c3["state"] == "unapplicable" and "已非空" in c3["why"] and c3["operation"]["value"] is None
    # 非字符串 alt → unapplicable
    doc["blocks"][0]["alt"] = 7
    _write(target3, doc)
    s3b = _plan(root3, target3, {"issues": [{"id": "nonstr", "kind": "add_alt", "code": "missing_alt", "path": "/blocks/0/alt", "message": "m"}]})["session"]
    assert _by_path(s3b, "/blocks/0/alt")["state"] == "unapplicable"


# --------------------------------------------------------------------------- q04
def test_q04_fix_link_similar_existing_id_only(tmp_path):
    root, target = _root(tmp_path)
    s = _plan(root, target)["session"]
    link = _by_path(s, "/blocks/6/href")
    assert link["state"] == "proposed" and link["kind"] == "fix_link"
    assert link["operation"] == {"op": "set", "value": "#blk-hero"}
    assert link["basis"]["kind"] == "existing_id" and link["basis"]["ref"] == "/blocks/0/id"
    assert "blk-hero" in link["basis"]["detail"] and "#blk-heroo" in link["why"]
    none = _by_path(s, "/blocks/7/href")
    assert none["state"] == "unapplicable" and none["basis"]["kind"] == "none" and "不编造" in none["why"]
    hinted = _by_path(s, "/blocks/11/href")
    assert hinted["state"] == "proposed" and hinted["operation"]["value"] == "#blk-logo" and hinted["basis"]["kind"] == "explicit_hint"
    # 同分歧义 → unapplicable（不自动选）
    root2, target2 = _root(tmp_path, "root2")
    _write(target2, {"blocks": [{"id": "item-aa"}, {"id": "item-ab"}, {"type": "link", "href": "#item-ac"}]})
    tie_issue = [{"id": "tie", "kind": "fix_link", "code": "broken_link", "path": "/blocks/2/href", "message": "tie"}]
    s2 = _plan(root2, target2, tie_issue)["session"]
    tie = s2["candidates"][0]
    assert tie["state"] == "unapplicable" and tie["basis"]["detail"] == "ambiguous_match" and tie["operation"]["value"] is None
    # hint.target_id 不在现存 id → unapplicable
    root3, target3 = _root(tmp_path, "root3")
    bad_hint = [{"id": "bh", "kind": "fix_link", "code": "broken_link", "path": "/blocks/6/href", "message": "m", "hint": {"target_id": "does-not-exist"}}]
    s3 = _plan(root3, target3, bad_hint)["session"]
    c3 = s3["candidates"][0]
    assert c3["state"] == "unapplicable" and c3["basis"]["detail"].startswith("hint_target_missing")
    # 链接已命中现存 id → 无需修复
    root4, target4 = _root(tmp_path, "root4")
    doc = copy.deepcopy(TARGET_DOC)
    doc["blocks"][6]["href"] = "#blk-hero"
    _write(target4, doc)
    s4 = _plan(root4, target4, {"issues": [ISSUES["issues"][7]]})["session"]
    c4 = s4["candidates"][0]
    assert c4["state"] == "unapplicable" and c4["basis"]["detail"] == "link_already_resolves"
    # 应用相似 id 候选：只改 href
    res = _accept(root, s["id"], link["id"])
    d = _read(target)
    assert res["status"] == "applied" and d["blocks"][6]["href"] == "#blk-hero"
    expected = copy.deepcopy(TARGET_DOC)
    expected["blocks"][6]["href"] = "#blk-hero"
    assert d == expected
    assert rp.verify_session(root, ref=s["id"])["verified"] is True


# --------------------------------------------------------------------------- q05
def test_q05_adjust_length_by_declared_max_only(tmp_path):
    root, target = _root(tmp_path)
    s = _plan(root, target)["session"]
    quote = _by_path(s, "/blocks/4/text")
    orig_quote = TARGET_DOC["blocks"][4]["text"]
    assert quote["state"] == "proposed" and quote["basis"]["kind"] == "object_max_length"
    assert quote["basis"]["ref"] == "/blocks/4/max_length"
    assert len(quote["preview"]["after"]) <= 30 and orig_quote.startswith(quote["preview"]["after"])
    assert quote["preview"]["before"] == orig_quote and quote["preview"]["diff"][0]["path"] == "/blocks/4/text"
    assert "48" in quote["why"] and "30" in quote["why"] and "省略号" in quote["why"]
    note = _by_path(s, "/blocks/5/text")
    assert note["state"] == "proposed" and note["basis"]["kind"] == "issue_max_length"
    assert len(note["preview"]["after"]) == 24 and TARGET_DOC["blocks"][5]["text"].startswith(note["preview"]["after"])
    nomax = _by_path(s, "/blocks/13/text")
    assert nomax["state"] == "unapplicable" and nomax["basis"]["kind"] == "none" and nomax["operation"]["value"] is None
    assert "不猜上限" in nomax["why"]
    # 未超长 → unapplicable
    root2, target2 = _root(tmp_path, "root2")
    doc = copy.deepcopy(TARGET_DOC)
    doc["blocks"][4]["text"] = "short"
    _write(target2, doc)
    s2 = _plan(root2, target2, {"issues": [ISSUES["issues"][4]]})["session"]
    c2 = s2["candidates"][0]
    assert c2["state"] == "unapplicable" and c2["basis"]["detail"] == "within_limit"
    # 应用 quote 候选：长度 <= 30，其他字段不变
    _accept(root, s["id"], quote["id"])
    d = _read(target)
    assert len(d["blocks"][4]["text"]) == len(quote["preview"]["after"]) and len(d["blocks"][4]["text"]) <= 30
    expected = copy.deepcopy(TARGET_DOC)
    expected["blocks"][4]["text"] = quote["preview"]["after"]
    assert d == expected
    # hint max_length 优先于对象 max_length
    root3, target3 = _root(tmp_path, "root3")
    hint_issue = [{"id": "h", "kind": "adjust_length", "code": "too_long", "path": "/blocks/4/text", "message": "m", "hint": {"max_length": 12}}]
    s3 = _plan(root3, target3, hint_issue)["session"]
    c3 = s3["candidates"][0]
    assert c3["basis"]["kind"] == "issue_max_length" and len(c3["preview"]["after"]) <= 12


# --------------------------------------------------------------------------- q06
def test_q06_fill_required_default_or_explicit_only(tmp_path):
    root, target = _root(tmp_path)
    s = _plan(root, target)["session"]
    status = _by_path(s, "/blocks/8/status")
    assert status["state"] == "proposed" and status["operation"] == {"op": "add", "value": "draft"}
    assert status["basis"]["kind"] == "object_default" and status["basis"]["ref"] == "/blocks/8/defaults/status"
    lang = _by_path(s, "/language")
    assert lang["state"] == "proposed" and lang["operation"] == {"op": "add", "value": "zh-CN"}
    assert lang["basis"]["ref"] == "/defaults/language"
    owner = _by_path(s, "/blocks/12/owner")
    assert owner["state"] == "proposed" and owner["operation"] == {"op": "add", "value": "unassigned"} and owner["basis"]["kind"] == "explicit_hint"
    none = _by_path(s, "/blocks/9/owner")
    assert none["state"] == "unapplicable" and none["basis"]["kind"] == "none" and "不编造" in none["why"]
    assert none["operation"]["value"] is None
    # 应用后根与对象字段出现且其它不变
    _accept(root, s["id"], lang["id"])
    _accept(root, s["id"], status["id"])
    d = _read(target)
    expected = copy.deepcopy(TARGET_DOC)
    expected["language"] = "zh-CN"
    expected["blocks"][8]["status"] = "draft"
    assert d == expected and "owner" not in expected["blocks"][9]
    assert rp.verify_session(root, ref=s["id"])["verified"] is True
    # null 默认不算 default；已有字段 → unapplicable
    root2, target2 = _root(tmp_path, "root2")
    doc = copy.deepcopy(TARGET_DOC)
    doc["blocks"][8]["defaults"]["status"] = None
    _write(target2, doc)
    s2 = _plan(root2, target2, {"issues": [ISSUES["issues"][10]]})["session"]
    assert s2["candidates"][0]["state"] == "unapplicable" and s2["candidates"][0]["basis"]["detail"].startswith("no_default")
    doc["blocks"][8]["status"] = "open"
    _write(target2, doc)
    s2b = _plan(root2, target2, {"issues": [ISSUES["issues"][10]]})["session"]
    assert s2b["candidates"][0]["state"] == "unapplicable" and s2b["candidates"][0]["basis"]["detail"].startswith("already_present")
    # hint.value 支持 false / 0（非 null 的明确建议值）
    root3, target3 = _root(tmp_path, "root3")
    f = [{"id": "f0", "kind": "fill_required", "code": "required_missing", "path": "/blocks/9/pinned", "message": "m", "hint": {"value": False}}]
    s3 = _plan(root3, target3, f)["session"]
    c3 = s3["candidates"][0]
    assert c3["state"] == "proposed" and c3["operation"]["value"] is False
    _accept(root3, s3["id"], c3["id"])
    assert _read(target3)["blocks"][9]["pinned"] is False


# --------------------------------------------------------------------------- q07
def test_q07_accept_only_target_field_receipt_and_idempotent(tmp_path):
    root, target = _root(tmp_path)
    before_tree = _all(root)
    s = _plan(root, target)["session"]
    sid = s["id"]
    title = _by_path(s, "/blocks/0/alt")
    caption = _by_path(s, "/blocks/1/alt")
    # 缺 confirm → 006 零写（目标/会话字节都不变）
    mid = _all(root)
    _raises("NF-RPR-006", lambda: rp.accept_candidate(root, sid, title["id"], confirm=False))
    assert _all(root) == mid
    res = _accept(root, sid, title["id"], reason="title is alt source")
    assert res["status"] == "applied" and res["written"] is True and res["target_unchanged"] is False
    _schema(SESSION_SCHEMA, res["session"])
    c = _by_path(res["session"], "/blocks/0/alt")
    _schema(CAND_SCHEMA, c)
    assert c["state"] == "applied" and c["rejection"] is None and c["receipt"]
    d = _read(target)
    expected = copy.deepcopy(TARGET_DOC)
    expected["blocks"][0]["alt"] = "Hero banner"
    assert d == expected, "only target field may change"
    assert _changed(TARGET_DOC, d) == {"/blocks/0/alt"}
    assert _read(root / "other.json") == {"untouched": "other document", "n": 1}
    assert (root / "notes.txt").read_text(encoding="utf-8") == "sentinel: do not touch\n"
    rc = c["receipt"]
    assert rc["by"] == "tester" and rc["reason"] == "title is alt source" and rc["at"] == "2026-12-19T00:41:00Z"
    assert rc["target_before_digest"] == digest(TARGET_DOC) and rc["target_after_digest"] == digest(d)
    assert rc["value_digest"] == c["preview"]["after_digest"] == digest("Hero banner")
    assert rc["snapshot_path"] == str(_snapfile(root, sid)) and rc["snapshot_sha256"] == s["original_sha256"]
    assert rc["receipt_digest"] == digest({k: v for k, v in rc.items() if k != "receipt_digest"})
    assert res["target"] == {"path": str(target.resolve()), "digest_before": digest(TARGET_DOC), "digest_after": digest(d)}
    rk = res["recheck"]
    assert rk["after_digest"] == digest(d) and "issue-title" in rk["resolved_issue_ids"] and "issue-caption" in rk["unresolved_issue_ids"]
    assert rk["recheck_digest"] == digest({k: v for k, v in rk.items() if k != "recheck_digest"})
    assert rp.verify_session(root, ref=sid)["verified"] is True
    # 幂等重接受：不重写目标/会话，返回 already + 原 receipt
    mid = _all(root)
    res2 = _accept(root, sid, title["id"])
    assert res2["status"] == "already" and res2["written"] is False and res2["target_unchanged"] is True
    assert res2["receipt"] == rc and _all(root) == mid
    # 第二候选独立应用：两个路径变化，其余保持原始值
    res3 = _accept(root, sid, caption["id"], reason="caption fallback")
    assert res3["status"] == "applied"
    expected["blocks"][1]["alt"] = "Team offsite 2026"
    assert _read(target) == expected
    assert _changed(TARGET_DOC, _read(target)) == {"/blocks/0/alt", "/blocks/1/alt"}
    assert rp.verify_session(root, ref=sid)["verified"] is True
    # expect-revision 不符 → 009 零写
    link = _by_path(res3["session"], "/blocks/6/href")
    mid = _all(root)
    _raises("NF-RPR-009", lambda: _accept(root, sid, link["id"], expect_revision=999))
    assert _all(root) == mid
    # 目标/快照以外没有新增/修改文件
    after = set(_all(root)) - set(before_tree)
    assert all(k.startswith("repair-sessions/") for k in after), after


# --------------------------------------------------------------------------- q08
def test_q08_reject_keeps_reason_and_never_changes_target(tmp_path):
    root, target = _root(tmp_path)
    s = _plan(root, target)["session"]
    sid = s["id"]
    quote = _by_path(s, "/blocks/4/text")
    bare = _by_path(s, "/blocks/3/alt")
    before_target = _sha(target)
    mid = _all(root)
    _raises("NF-RPR-006", lambda: rp.reject_candidate(root, sid, quote["id"], reason="r", confirm=False))
    _raises("NF-RPR-006", lambda: rp.reject_candidate(root, sid, quote["id"], reason=None, confirm=True))
    _raises("NF-RPR-006", lambda: rp.reject_candidate(root, sid, quote["id"], reason="   ", confirm=True))
    assert _all(root) == mid and _sha(target) == before_target
    res = _reject(root, sid, quote["id"], reason="keep original wording")
    assert res["status"] == "rejected" and res["written"] is True and res["target_unchanged"] is True
    c = _by_path(res["session"], "/blocks/4/text")
    _schema(CAND_SCHEMA, c)
    assert c["state"] == "rejected" and c["receipt"] is None
    assert c["rejection"] == {"at": "2026-12-19T00:42:00Z", "by": "tester", "reason": "keep original wording"}
    assert _sha(target) == before_target and _read(target) == TARGET_DOC
    h = res["session"]["history"][-1]
    assert h["action"] == "rejected" and h["candidate_id"] == quote["id"] and h["reason"] == "keep original wording"
    assert h["by"] == "tester" and h["target_digest_before"] == h["target_digest_after"] == digest(TARGET_DOC)
    assert rp.verify_session(root, ref=sid)["verified"] is True
    # 同 by/reason 幂等 already；不同 reason 冲突；已拒绝不能 accept
    mid = _all(root)
    res2 = _reject(root, sid, quote["id"], reason="keep original wording")
    assert res2["status"] == "already" and res2["written"] is False and _all(root) == mid
    _raises("NF-RPR-008", lambda: _reject(root, sid, quote["id"], reason="different reason"))
    _raises("NF-RPR-008", lambda: _accept(root, sid, quote["id"]))
    # unapplicable 不能 reject；已 applied 不能 reject
    _raises("NF-RPR-008", lambda: _reject(root, sid, bare["id"], reason="x"))
    title = _by_path(s, "/blocks/0/alt")
    _accept(root, sid, title["id"])
    mid = _all(root)
    _raises("NF-RPR-008", lambda: _reject(root, sid, title["id"], reason="too late"))
    assert _all(root) == mid
    assert rp.verify_session(root, ref=sid)["verified"] is True


# --------------------------------------------------------------------------- q09
def test_q09_audit_history_generated_accepted_rejected_applied(tmp_path):
    root, target = _root(tmp_path)
    s = _plan(root, target)["session"]
    sid = s["id"]
    n = len(s["candidates"])
    assert n == 15 and s["revision"] == 1 and len(s["history"]) == n
    for i, h in enumerate(s["history"]):
        c = s["candidates"][i]
        assert h["seq"] == i + 1 and h["action"] == "generated" and h["candidate_id"] == c["id"]
        assert h["at"] == AT and h["by"] == "tester" and h["reason"] is None
        assert h["candidate_digest"] == digest(_core(c)) and h["preview_digest"] == digest(c["preview"])
        assert h["target_digest_before"] == h["target_digest_after"] == digest(TARGET_DOC)
        assert h["receipt_digest"] is None
    title = _by_path(s, "/blocks/0/alt")
    quote = _by_path(s, "/blocks/4/text")
    link = _by_path(s, "/blocks/6/href")
    _reject(root, sid, quote["id"], reason="keep wording")
    _accept(root, sid, title["id"], reason="title fallback", at="2026-12-19T00:43:00Z", by="alice")
    res = _accept(root, sid, link["id"], reason="near id", at="2026-12-19T00:44:00Z", by="bob")
    s2 = res["session"]
    actions = [h["action"] for h in s2["history"]]
    assert actions == ["generated"] * n + ["rejected", "accepted", "applied", "accepted", "applied"]
    assert [h["seq"] for h in s2["history"]] == list(range(1, len(s2["history"]) + 1))
    assert s2["revision"] == 1 + 5 == len(s2["history"]) - n + 1
    assert s2["revision"] == len(s2["history"]) - n + 1
    by_action = {}
    for h in s2["history"][n:]:
        by_action.setdefault(h["action"], []).append(h)
    assert by_action["rejected"][0]["by"] == "tester" and by_action["rejected"][0]["reason"] == "keep wording"
    assert by_action["accepted"][0]["by"] == "alice" and by_action["accepted"][0]["reason"] == "title fallback"
    assert by_action["applied"][0]["by"] == "alice" and by_action["accepted"][1]["by"] == "bob"
    assert by_action["applied"][0]["target_digest_before"] == digest(TARGET_DOC)
    assert by_action["applied"][0]["target_digest_after"] == by_action["accepted"][0]["target_digest_after"]
    rc = _by_path(s2, "/blocks/6/href")["receipt"]
    assert by_action["applied"][1]["target_digest_after"] == rc["target_after_digest"] == digest(_read(target))
    assert by_action["applied"][1]["receipt_digest"] == rc["receipt_digest"]
    assert by_action["applied"][1]["candidate_digest"] == digest(_core(_by_path(s2, "/blocks/6/href")))
    assert s2["session_digest"] == digest({k: v for k, v in s2.items() if k != "session_digest"})
    assert s2["snapshot"] == TARGET_DOC and _snapfile(root, sid).read_bytes() == TARGET_FIX.read_bytes()
    v = rp.verify_session(root, ref=sid)
    assert v["verified"] is True and v["candidates_checked"] == n and v["applied_checked"] == 2
    assert all(v["checks"].values()) and v["issues"] == []
    assert v["verify_digest"] == digest({k: vv for k, vv in v.items() if k != "verify_digest"})
    _schema(VERIFY_SCHEMA, v)
    st = _read(_sfile(root, sid))
    assert st["candidates"] == s2["candidates"] and st["history"] == s2["history"]


# --------------------------------------------------------------------------- q10
def test_q10_tamper_and_stale_fail_closed_zero_write(tmp_path):
    root, target = _root(tmp_path)
    s = _plan(root, target)["session"]
    sid = s["id"]
    title = _by_path(s, "/blocks/0/alt")
    link = _by_path(s, "/blocks/6/href")
    _accept(root, sid, title["id"])
    sfile = _sfile(root, sid)
    snap = _snapfile(root, sid)
    good_session_bytes = sfile.read_bytes()
    good_target_bytes = target.read_bytes()
    good_snap_bytes = snap.read_bytes()
    # a) 改候选 why 不复签 → session_digest 不符 003；accept/show/verify fail-closed 零写
    sess = _read(sfile)
    sess["candidates"][1]["why"] = "tampered why"
    _write(sfile, sess)
    _raises("NF-RPR-003", lambda: _accept(root, sid, link["id"]))
    assert target.read_bytes() == good_target_bytes
    _raises("NF-RPR-003", lambda: rp.show_session(root, ref=sid))
    exc = _raises("NF-RPR-003", lambda: rp.verify_session(root, ref=sid))
    assert exc.result["verified"] is False and exc.result["checks"]["digest"] is False
    assert exc.result["issues"][0]["code"] == "NF-RPR-003"
    sfile.write_bytes(good_session_bytes)
    # b) 重签语义篡改（候选 why 改 + session_digest 重算）→ verify/accept 002 零写
    sess = _read(sfile)
    sess["candidates"][1]["why"] = "tampered why but resigned"
    _resign(sess)
    _write(sfile, sess)
    exc = _raises("NF-RPR-002", lambda: rp.verify_session(root, ref=sid))
    assert exc.result["verified"] is False and exc.result["checks"]["candidates"] is False
    _raises("NF-RPR-002", lambda: _accept(root, sid, link["id"]))
    assert target.read_bytes() == good_target_bytes
    sfile.write_bytes(good_session_bytes)
    # c) session_digest 被改 → 003
    sess = _read(sfile)
    sess["session_digest"] = "0" * 64
    _write(sfile, sess)
    _raises("NF-RPR-003", lambda: rp.show_session(root, ref=sid))
    sfile.write_bytes(good_session_bytes)
    # d) 快照字节被改 → 003（accept/show 都零写）
    snap.write_bytes(good_snap_bytes + b"\n")
    _raises("NF-RPR-003", lambda: _accept(root, sid, link["id"]))
    _raises("NF-RPR-003", lambda: rp.show_session(root, ref=sid))
    assert target.read_bytes() == good_target_bytes
    snap.write_bytes(good_snap_bytes)
    # e) --expect-revision 不符 → 009 零写
    mid = (_sha(target), _sha(sfile))
    _raises("NF-RPR-009", lambda: _accept(root, sid, link["id"], expect_revision=999))
    assert (_sha(target), _sha(sfile)) == mid
    # f) 目标外部改动 → stale 004；accept/reject/show/verify 全 fail-closed 零写
    doc = _read(target)
    doc["meta"]["note"] = "externally changed"
    _write(target, doc)
    external_bytes = target.read_bytes()
    _raises("NF-RPR-004", lambda: _accept(root, sid, link["id"]))
    _raises("NF-RPR-004", lambda: _reject(root, sid, link["id"], reason="x"))
    _raises("NF-RPR-004", lambda: rp.show_session(root, ref=sid))
    exc = _raises("NF-RPR-004", lambda: rp.verify_session(root, ref=sid))
    assert exc.result["checks"]["target_freshness"] is False and exc.result["verified"] is False
    assert target.read_bytes() == external_bytes and sfile.read_bytes() == good_session_bytes
    target.write_bytes(good_target_bytes)
    # g) 目标缺失 → 004；会话缺失 → 005；坏 JSON 会话 → 003；结构非法会话（即使重签）→ 001
    target.unlink()
    _raises("NF-RPR-004", lambda: rp.show_session(root, ref=sid))
    target.write_bytes(good_target_bytes)
    _raises("NF-RPR-005", lambda: rp.show_session(root, ref="rps_missing_abcd"))
    bad_json = root / "repair-sessions" / "rps_badjson_abcd.json"
    bad_json.write_text("{not json", encoding="utf-8")
    _raises("NF-RPR-003", lambda: rp.show_session(root, ref="rps_badjson_abcd"))
    bad = _read(sfile)
    bad["id"] = "rps_badshape_abcd"
    del bad["created_at"]
    _resign(bad)
    bad_shape = root / "repair-sessions" / "rps_badshape_abcd.json"
    _write(bad_shape, bad)
    _raises("NF-RPR-001", lambda: rp.show_session(root, ref="rps_badshape_abcd"))
    assert target.read_bytes() == good_target_bytes and sfile.read_bytes() == good_session_bytes
    assert rp.verify_session(root, ref=sid)["verified"] is True


# --------------------------------------------------------------------------- q11
def test_q11_multiple_candidates_independent_and_state_conflicts(tmp_path):
    root, target = _root(tmp_path)
    s = _plan(root, target)["session"]
    sid = s["id"]
    title = _by_path(s, "/blocks/0/alt")
    caption = _by_path(s, "/blocks/1/alt")
    quote = _by_path(s, "/blocks/4/text")
    status = _by_path(s, "/blocks/8/status")
    bare = _by_path(s, "/blocks/3/alt")
    # 每个候选初始 proposed 或 unapplicable；未决定互不影响
    assert title["state"] == caption["state"] == quote["state"] == status["state"] == "proposed"
    assert bare["state"] == "unapplicable"
    _accept(root, sid, title["id"])
    _reject(root, sid, quote["id"], reason="keep wording")
    _accept(root, sid, status["id"])
    st = rp.show_session(root, ref=sid)
    s2 = st["session"]
    assert _by_path(s2, "/blocks/0/alt")["state"] == "applied"
    assert _by_path(s2, "/blocks/8/status")["state"] == "applied"
    assert _by_path(s2, "/blocks/4/text")["state"] == "rejected"
    assert _by_path(s2, "/blocks/1/alt")["state"] == "proposed"
    assert _by_path(s2, "/blocks/6/href")["state"] == "proposed"
    assert _by_path(s2, "/blocks/3/alt")["state"] == "unapplicable"
    d = _read(target)
    assert d["blocks"][0]["alt"] == "Hero banner" and d["blocks"][8]["status"] == "draft"
    assert "alt" not in d["blocks"][1] and "owner" not in d["blocks"][9]
    assert d["blocks"][4]["text"] == TARGET_DOC["blocks"][4]["text"]
    assert d["blocks"][6]["href"] == TARGET_DOC["blocks"][6]["href"]
    assert rp.verify_session(root, ref=sid)["verified"] is True
    # 已接受幂等 already、已拒绝同因 already、状态冲突 008 零写
    mid = _all(root)
    assert _accept(root, sid, title["id"])["status"] == "already"
    assert _reject(root, sid, quote["id"], reason="keep wording")["status"] == "already"
    _raises("NF-RPR-008", lambda: _accept(root, sid, quote["id"]))
    _raises("NF-RPR-008", lambda: _reject(root, sid, title["id"], reason="x"))
    _raises("NF-RPR-008", lambda: _accept(root, sid, bare["id"]))
    assert _all(root) == mid
    # 同 target_path 的后续 issue → 不重复生成（unapplicable）
    root2, target2 = _root(tmp_path, "root2")
    dup_issues = [
        ISSUES["issues"][0],
        {"id": "issue-dup-alt", "kind": "fill_required", "code": "required_missing", "path": "/blocks/0/alt", "message": "dup", "hint": {"value": "other"}},
    ]
    s3 = _plan(root2, target2, dup_issues)["session"]
    assert s3["candidates"][0]["state"] == "proposed"
    dup = s3["candidates"][1]
    assert dup["state"] == "unapplicable" and "同一 target_path" in dup["why"] and dup["operation"]["value"] is None
    assert rp.verify_session(root2, ref=s3["id"])["verified"] is True
    # 多候选全量依次 accept 后 verify 通过且只改各自 target_path
    root3, target3 = _root(tmp_path, "root3")
    s4 = _plan(root3, target3)["session"]
    proposed = [c for c in s4["candidates"] if c["state"] == "proposed"]
    for c in proposed:
        _accept(root3, s4["id"], c["id"])
    expected = copy.deepcopy(TARGET_DOC)
    for c in proposed:
        ex = c["target_path"]
        # 仅依据每个候选单点变更（不同 target_path 可交换）
        if ex == "/language":
            expected["language"] = c["operation"]["value"]
        else:
            expected = rp._apply_op(expected, ex, c["operation"]["op"], c["operation"]["value"])
    assert _read(target3) == expected
    assert _changed(TARGET_DOC, _read(target3)) == {c["target_path"] for c in proposed}
    assert rp.verify_session(root3, ref=s4["id"])["verified"] is True


# --------------------------------------------------------------------------- q12
def test_q12_undo_restores_original_snapshot_bytes_and_can_reaccept(tmp_path):
    root, target = _root(tmp_path)
    s = _plan(root, target)["session"]
    sid = s["id"]
    title = _by_path(s, "/blocks/0/alt")
    link = _by_path(s, "/blocks/6/href")
    orig = TARGET_FIX.read_bytes()
    _accept(root, sid, title["id"])
    res = _accept(root, sid, link["id"])
    s3 = res["session"]
    assert _by_path(s3, "/blocks/0/alt")["state"] == "applied" and _by_path(s3, "/blocks/6/href")["state"] == "applied"
    assert target.read_bytes() != orig
    mid = _all(root)
    _raises("NF-RPR-006", lambda: rp.undo_session(root, sid, confirm=False))
    assert _all(root) == mid
    ur = rp.undo_session(root, sid, confirm=True, by="tester", reason="rollback all", at="2026-12-19T00:45:00Z")
    assert ur["status"] == "undone" and ur["written"] is True and ur["target_unchanged"] is False
    assert ur["undone_candidate_ids"] == [link["id"], title["id"]]
    assert ur["restored"]["matches_original"] is True and ur["restored"]["target_digest"] == digest(TARGET_DOC)
    assert target.read_bytes() == orig and "exact original bytes restored"
    us = ur["session"]
    _schema(SESSION_SCHEMA, us)
    for cid in (title["id"], link["id"]):
        c = next(c for c in us["candidates"] if c["id"] == cid)
        assert c["state"] == "proposed" and c["receipt"] is None and c["rejection"] is None
    assert [h["action"] for h in us["history"][-2:]] == ["undone", "undone"]
    assert us["history"][-1]["reason"] == "rollback all" and us["history"][-1]["by"] == "tester"
    assert us["history"][-1]["target_digest_after"] == digest(TARGET_DOC)
    assert us["current_digest"] == digest(TARGET_DOC)
    assert us["session_digest"] == digest({k: v for k, v in us.items() if k != "session_digest"})
    assert len(us["history"]) == len(s["history"]) + 4 + 2
    assert rp.verify_session(root, ref=sid)["verified"] is True
    # 已无 applied → 008
    _raises("NF-RPR-008", lambda: rp.undo_session(root, sid, confirm=True))
    # undo 后可再次 accept；再次 undo 仍恢复原字节
    r2 = _accept(root, sid, title["id"], reason="reapply after undo", at="2026-12-19T00:46:00Z")
    assert r2["status"] == "applied" and _read(target)["blocks"][0]["alt"] == "Hero banner"
    assert rp.verify_session(root, ref=sid)["verified"] is True
    ur2 = rp.undo_session(root, sid, confirm=True, reason="rollback again")
    assert target.read_bytes() == orig and ur2["undone_candidate_ids"] == [title["id"]]
    assert rp.verify_session(root, ref=sid)["verified"] is True
    assert _snapfile(root, sid).read_bytes() == orig


# --------------------------------------------------------------------------- q13
def test_q13_cli_json_human_and_constraint_report_adapter(tmp_path):
    root, target = _root(tmp_path)
    # CLI JSON plan（@file issues，固定时间）
    res = _cli(root, "plan", str(target), "--issues", "@" + str(ISSUES_FIX), "--confirm", "--by", "cli-user", "--at", AT)
    r = _ok(res)
    s = r["session"]
    sid = s["id"]
    assert r["status"] == "created" and r["written"] is True and r["target_unchanged"] is True
    assert _read(target) == TARGET_DOC
    _schema(SESSION_SCHEMA, s)
    # 缺 --confirm → NF-RPR-006 零写
    root_nc, target_nc = _root(tmp_path, "root_nc")
    before_nc = _all(root_nc)
    _err(_cli(root_nc, "plan", str(target_nc), "--issues", str(ISSUES_FIX)), "NF-RPR-006")
    assert _all(root_nc) == before_nc
    # human show 输出可读候选（why/basis/preview/id/state）
    hs = _cli(root, "show", sid, human=True)
    assert hs.returncode == 0 and sid in hs.stdout and "why:" in hs.stdout and "basis:" in hs.stdout and "preview:" in hs.stdout
    assert "unapplicable" in hs.stdout and "proposed" in hs.stdout
    # CLI accept（JSON）→ applied + receipt；human accept 幂等 already
    title = _by_path(s, "/blocks/0/alt")
    link = _by_path(s, "/blocks/6/href")
    quote = _by_path(s, "/blocks/4/text")
    ar = _ok(_cli(root, "accept", sid, title["id"], "--confirm", "--by", "cli-user", "--reason", "cli accepted", "--at", "2026-12-19T00:47:00Z"))
    assert ar["status"] == "applied" and ar["session"]["candidates"][0]["state"] == "applied"
    ah = _cli(root, "accept", sid, title["id"], "--confirm", human=True)
    assert ah.returncode == 0 and "already" in ah.stdout
    # CLI reject（human）保留原因不改目标
    tbefore = _sha(target)
    rh = _cli(root, "reject", sid, quote["id"], "--reason", "cli says no", "--confirm", human=True)
    assert rh.returncode == 0 and "rejected" in rh.stdout
    assert _sha(target) == tbefore and _read(target)["blocks"][4]["text"] == TARGET_DOC["blocks"][4]["text"]
    # CLI verify JSON 通过；list JSON 摘要
    vr = _ok(_cli(root, "verify", sid))
    assert vr["verified"] is True and all(vr["checks"].values())
    lr = _ok(_cli(root, "list"))
    row = next(x for x in lr["sessions"] if x["id"] == sid)
    assert row["valid"] is True and row["candidates_count"] == 15 and row["states"]["applied"] == 1 and row["states"]["rejected"] == 1
    # list 对坏文件显示 invalid（不静默跳过），且只读
    bad = root / "repair-sessions" / "rps_corrupt_cli.json"
    bad.write_text("{broken", encoding="utf-8")
    lr2 = _ok(_cli(root, "list"))
    badrow = next(x for x in lr2["sessions"] if x["id"] == "rps_corrupt_cli")
    assert badrow["valid"] is False and badrow["codes"] == ["NF-RPR-003"]
    bad.unlink()
    # CLI 状态冲突退出码来自 error_codes：reject applied → 008 exit 3；accept rejected → 008
    _err(_cli(root, "reject", sid, title["id"], "--reason", "x", "--confirm"), "NF-RPR-008")
    _err(_cli(root, "accept", sid, quote["id"], "--confirm"), "NF-RPR-008")
    # CLI 内联 issues + undo human
    root2, target2 = _root(tmp_path, "root2")
    inline = [{"id": "i1", "kind": "add_alt", "code": "missing_alt", "path": "/blocks/0/alt", "message": "missing"}]
    r2 = _ok(_cli(root2, "plan", str(target2), "--issues", _js(inline), "--confirm"))
    sid2 = r2["session"]["id"]
    cid2 = r2["session"]["candidates"][0]["id"]
    assert _ok(_cli(root2, "accept", sid2, cid2, "--confirm"))["status"] == "applied"
    uh = _cli(root2, "undo", sid2, "--confirm", human=True)
    assert uh.returncode == 0 and "undo" in uh.stdout and target2.read_bytes() == TARGET_FIX.read_bytes()
    assert _ok(_cli(root2, "verify", sid2))["verified"] is True
    # V6-49 constraint-report 适配（仅 details.repair）：两种 path 写法 + hint
    root3, target3 = _root(tmp_path, "root3")
    r3 = _plan(root3, target3, _read(REPORT_FIX))
    s3 = r3["session"]
    alt = _by_path(s3, "/blocks/0/alt")
    assert alt["state"] == "proposed" and alt["preview"]["after"] == "Report-mapped alt" and alt["basis"]["kind"] == "explicit_hint"
    assert alt["issue_ref"]["issue_id"] == "cr-alt"
    ln = _by_path(s3, "/blocks/4/text")
    assert ln["state"] == "proposed" and ln["basis"]["kind"] == "issue_max_length" and len(ln["preview"]["after"]) <= 20
    assert rp.verify_session(root3, ref=s3["id"])["verified"] is True
    # 未带 details.repair 的 constraint-report 违规 → 002 零写（不猜 pointer）
    root4, target4 = _root(tmp_path, "root4")
    before4 = _all(root4)
    with pytest.raises(AppError) as ei:
        _plan(root4, target4, _read(INVALID / "constraint-report-unmapped.json"))
    assert ei.value.code == "NF-RPR-002" and "details.repair" in ei.value.message
    assert _all(root4) == before4


# --------------------------------------------------------------------------- q14
def test_q14_perf_docs_and_regression(tmp_path):
    # ---- 性能：120 个 image 缺 alt + 120 条 issue；plan→accept→verify
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    perf = tmp_path / "perf"
    perf.mkdir()
    big_target = perf / "big-target.json"
    blocks = [{"id": "img-%03d" % i, "type": "image", "title": "Image %d" % i, "src": "img/%d.png" % i} for i in range(120)]
    _write(big_target, {"id": "doc-perf", "blocks": blocks, "sentinel": {"keep": True}})
    big_issues = {"schema": "nf-repair-issues/1", "issues": [
        {"id": "iss-%03d" % i, "kind": "add_alt", "code": "missing_alt", "path": "/blocks/%d/alt" % i, "message": "missing alt"} for i in range(120)
    ]}
    t0 = time.perf_counter()
    pr = rp.plan_session(perf, big_target, big_issues, confirm=True, by="perf", at=AT)
    ps = pr["session"]
    assert len(ps["candidates"]) == 120 and all(c["state"] == "proposed" for c in ps["candidates"])
    assert all(c["preview"]["after"] == "Image %d" % i for i, c in enumerate(ps["candidates"]))
    acc = rp.accept_candidate(perf, ps["id"], ps["candidates"][0]["id"], confirm=True, by="perf", at="2026-12-19T00:41:00Z")
    assert acc["status"] == "applied" and _read(big_target)["blocks"][0]["alt"] == "Image 0"
    pv = rp.verify_session(perf, ref=ps["id"])
    t1 = time.perf_counter()
    assert pv["verified"] is True and pv["candidates_checked"] == 120 and pv["applied_checked"] == 1
    perf_results.append(perf_gate.check_samples("v7_15_e2e.t1_minus_t0.max", budget_ms=12000.0, metric="max", samples_ms=[(t1 - t0) * 1000.0], environment=_perf_env))
    assert _read(big_target)["sentinel"] == {"keep": True}
    # ---- docs §77 / plan §10
    cli_text = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 77." in cli_text and "nf repair" in cli_text
    for token in ("nf-repair-session/1", "nf-repair-candidate/1", "nf-repair-verify/1", "add_alt", "fix_link", "adjust_length",
                  "fill_required", "unapplicable", "why", "basis", "preview", "before_digest", "after_digest", "diff_digest",
                  "session_digest", "NF-RPR-001", "NF-RPR-003", "NF-RPR-004", "NF-RPR-006", "NF-RPR-008", "NF-RPR-010",
                  "constraint-report", "details.repair", "Studio", "MCP", "纯 Python", "test_v7_15_e2e.py"):
        assert token in cli_text, token
    for sub in ("plan", "list", "show", "accept", "reject", "undo", "verify"):
        assert sub in cli_text, sub
    plan_text = PLAN.read_text(encoding="utf-8")
    assert "V7-15" in plan_text and "## 10." in plan_text
    for token in ("S1", "S2", "S3", "S4", "S5", "test_v7_15_e2e.py",
                  "python -X utf8 -m pytest app/tests/test_v7_15_e2e.py -q"):
        assert token in plan_text, token
    # ---- 回归：旧 CLI / 错误码 / 顶层 schema 计数 383 / 本任务不写非 repair-sessions 区
    for cmd in ("recipe-composition", "recipe-variant", "conditional-route", "debug-session", "repair"):
        assert run_cli(cmd, "--help").returncode == 0, cmd
    for code in ("NF-CR-009", "NF-RV-010", "NF-RCP-012", "NF-DBG-001", "NF-DBG-009"):
        assert code in CODES, code
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    root, target = _root(tmp_path)
    before = _all(root)
    s = _plan(root, target)["session"]
    after = _all(root)
    assert set(after) - set(before) == {"repair-sessions/%s.json" % s["id"], "repair-sessions/snapshots/%s.orig.json" % s["id"]}
    assert target.read_bytes() == TARGET_FIX.read_bytes()
    perf_gate.enforce(perf_results)
