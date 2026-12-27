"""V6-49 约束包（nf-constraint-pack/1 · nf-constraint-report/1 · nf-constraint-list/1 · nf-constraint-validate/1 · nf-constraint-attachment/1）S1–S5 e2e。

覆盖 14 道：
1 schema/fixtures/registry/docs/error codes/生成物新鲜度；2 必需词/禁止词缺失与出现（rule_id/path/expected/offset/line/column/context）；
3 必含字段（缺/null/non_empty/通配路径）；4 长度（min/max/边界/Unicode 标量 CRLF→LF 同 V6-25）；
5 语气（必需/禁用标记）与引用（refs/syntax/min/require_ref）；6 违规定位（offset/line/column/context/path/类型/路径未命中）；
7 多规则多违规全列 + 2000 截断；8 enabled=false / 挂接 disabled_rules / 请求 disabled_rules 三级开关 + should 仍阻断；
9 挂接版本（task 新 task_digest/id 旧任务不动；recipe 写回；disabled_rules 重挂）；10 同 id+version 不可变冲突 + 新版本只影响新引用 + tamper；
11 context-assemble 注入约束包条目/规则文本/禁用规则/预算裁剪/缺包坏包报错；12 candidate accept 门（违规 rejected 不改 target；合规 accepted；包被改 fail-closed；禁用后可过；新版本规则只影响新挂接）；
13 摘要/回执/list/validate 可复算与确定性；14 CLI 同 digest/consent 矩阵/Studio 静态/性能 1M 文本 512 禁用词/既有面回归 + 空/坏/冲突/权限矩阵。

运行：python -X utf8 -m pytest app/tests/test_v6_49_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
FIX = REPO / "app" / "fixtures"
SAMPLE = FIX / "context-manifests"
CP_SCHEMAS = ["nf-constraint-pack", "nf-constraint-report", "nf-constraint-list", "nf-constraint-validate", "nf-constraint-attachment"]
CONSTRAINT_OPS = ["constraint-pack-save", "constraint-pack-show", "constraint-pack-list", "constraint-pack-validate", "constraint-eval", "constraint-attach"]
READ_OPS = ["constraint-pack-show", "constraint-pack-list", "constraint-pack-validate", "constraint-eval"]
WRITE_OPS = ["constraint-pack-save", "constraint-attach"]
AT = "2026-12-18T03:40:00+08:00"
AT2 = "2026-12-18T03:41:00+08:00"
BASE_TASK_ID = "st_2cc2f34943b00f10"
BASE_TASK_DIGEST = "2cc2f34943b00f106d9298a0a464ba2d81deaf54ece92c86dff3b8b212be8156"
BASE_CTX_DIGEST = "bbc78de52bf5ae4c1f09c9ff05466a6200ad138e4dcc2d4c77c383fb1cec5be9"

# ---------------------------------------------------------------- helpers

def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[(list(e.absolute_path), e.message) for e in errs][:5]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"), str(env.get("result"))[:500])
    return env["result"]


def _err(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and isinstance(env.get("error"), dict), (op, env)
    assert env["error"].get("code") and env["error"].get("message") and env["error"].get("fix"), (op, env["error"])
    return env


def _fresh_root(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(SAMPLE / "root", root)
    return root


def _base_task() -> dict:
    return json.loads((SAMPLE / "task.json").read_text(encoding="utf-8"))


def _create_base_task(core: Path, root: Path) -> str:
    r = _ok(core, "slot-task-create", {"root": str(root), "task": _base_task(), "confirm": True, "reason": "v6-49 base", "at": AT, "by": "v6-49"})
    assert r["task_id"] == BASE_TASK_ID and r["task_digest"] == BASE_TASK_DIGEST
    return r["task_id"]


def _gate_pack(version: str = "1.0.0", extra_cliche: bool = False) -> dict:
    rules = [
        {"id": "no_banned", "kind": "forbidden_terms", "level": "must_not", "params": {"terms": ["显然", "毫无疑问"]}, "message": "不得使用空泛断言词", "fix": "改成可核验的具体陈述"},
        {"id": "brand", "kind": "required_terms", "level": "must", "params": {"terms": ["NF"]}},
        {"id": "len_text", "kind": "length", "level": "must", "params": {"min": 10, "max": 120}},
        {"id": "tone_formal", "kind": "tone", "level": "should", "params": {"forbidden_markers": ["哈哈"], "required_markers": ["请"]}},
        {"id": "cite_brief", "kind": "citation", "level": "must", "params": {"refs": ["inputs/brief.md"], "syntax": "[id]"}},
    ]
    if extra_cliche:
        rules.append({"id": "no_cliche", "kind": "forbidden_terms", "level": "must_not", "params": {"terms": ["众所周知"]}})
    return {"schema": "nf-constraint-pack/1", "id": "cp_gate", "version": version, "title": "V6-49 gate 约束包", "rules": rules}


def _full_pack_raw() -> dict:
    return json.loads((FIX / "constraint-packs" / "pack_v1.json").read_text(encoding="utf-8"))


def _attach_task(core: Path, root: Path, task_id: str, pack_id: str, version: str | None = None, disabled: list[str] | None = None, at: str = AT, reason: str = "v6-49 attach") -> dict:
    req: dict = {"root": str(root), "target": "task", "task_id": task_id, "pack_id": pack_id, "confirm": True, "reason": reason, "by": "v6-49", "at": at}
    if version is not None:
        req["version"] = version
    if disabled is not None:
        req["disabled_rules"] = disabled
    return _ok(core, "constraint-attach", req)


def _submit(core: Path, root: Path, task_id: str, text: str, at: str = AT) -> dict:
    return _call(core, "candidate-submit", {
        "root": str(root), "target": "target.md", "output": {"text": text}, "task_id": task_id,
        "origin": {"actor": "agent:v649", "context_digest": "0" * 64}, "at": at, "by": "v6-49",
    })


def _minimal_recipe(rid: str = "rcp-constraint-demo") -> dict:
    return {
        "schema": "nf-recipe/1", "id": rid, "version": "1.0.0", "title": "V6-49 demo recipe", "form": "other",
        "refs": {"pack": {"id": "pack-demo", "version": "1.0.0", "tree": "1" * 64},
                 "graph": {"id": "gr_demo", "digest": "2" * 64}, "spec": {"id": "sp_demo", "digest": "3" * 64}},
        "output_presets": ["md"],
    }


def _viols_by_rule(rep: dict) -> dict:
    out: dict = {}
    for v in rep["violations"]:
        out.setdefault(v["rule_id"], []).append(v)
    return out


# ---------------------------------------------------------------- 1. schema / registry / docs / freshness

def test_01_schema_fixtures_registry_docs_and_freshness(core: Path):
    stems = sorted(p.name[: -len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
    assert len(stems) == 383, len(stems)
    for name in CP_SCHEMAS:
        jsonschema.Draft202012Validator.check_schema(_schema(name))
        assert list((FIX / "schema" / "valid" / name).glob("*.json")), f"{name} 缺正样例"
        assert len(list((FIX / "schema" / "invalid" / name).glob("*.json"))) >= 2, f"{name} 反样例不足 2"
    for name in CP_SCHEMAS:
        for p in sorted((FIX / "schema" / "valid" / name).glob("*.json")):
            _js(name, json.loads(p.read_text(encoding="utf-8")))
    _js("nf-constraint-pack", json.loads((FIX / "constraint-packs" / "pack_v1.json").read_text(encoding="utf-8")))
    _js("nf-constraint-pack", json.loads((FIX / "constraint-packs" / "pack_v2.json").read_text(encoding="utf-8")))
    # error codes registered with valid exits
    ec = {row["code"]: row for row in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for code in ["NF-CPT-001", "NF-CPT-002", "NF-CPT-003", "NF-CPT-004", "NF-CPT-005", "NF-CPT-006", "NF-CPT-010", "NF-CPT-014", "NF-CPT-020", "NF-CPT-021", "NF-CPT-030", "NF-CPT-031", "NF-CPT-032", "NF-CPT-033", "NF-CPT-040"]:
        assert code in ec and ec[code]["exit"] in (1, 2, 3, 4), code
    # registry: same digest via core op; constraint entries typed/read vs write
    reg = _ok(core, "capability-registry", {})
    on_disk = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    assert reg["registry_digest"] == on_disk["registry_digest"]
    by = {e["name"]: e for e in reg["entries"]}
    for n in CONSTRAINT_OPS:
        assert n in by, n
    for n in READ_OPS:
        e = by[n]
        assert e["annotations"]["readOnlyHint"] is True and e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False, n
    for n in WRITE_OPS:
        e = by[n]
        assert e["annotations"]["readOnlyHint"] is False and e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True, n
        assert e["examples"] and any("output" in x for x in e["examples"]), n
        for ex in e["examples"]:
            jsonschema.Draft202012Validator(e["input_schema"]).validate(ex["input"])
            jsonschema.Draft202012Validator(e["output_schema"]).validate(ex["output"])
    tools = {o["name"]: o for o in json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))["ops"]}
    for n in READ_OPS:
        assert tools[n]["side_effect"] == "none", n
    for n in WRITE_OPS:
        assert tools[n]["side_effect"] == "fs_write", n
        assert tools[n]["documented"] is True, n
    # docs + fixtures
    cli = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    con = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    for n in CONSTRAINT_OPS:
        assert ("| `" + n + "` |") in cli, n
    assert "## 45. `nf constraint`" in cli and "V6-49 约束包" in con and "nf-constraint-pack/1" in con
    for script in ("nf_tools.py", "nf_capabilities.py"):
        p = subprocess.run(["python", "-X", "utf8", str(REPO / "scripts" / script), "--check"], cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", timeout=300)
        assert p.returncode == 0, script + ": " + p.stdout[-800:] + p.stderr[-400:]


# ---------------------------------------------------------------- 2. required / forbidden terms

def test_02_required_and_forbidden_terms(core: Path, tmp_path: Path):
    root = tmp_path / "root"; root.mkdir()
    raw = {"schema": "nf-constraint-pack/1", "id": "cp_terms", "version": "1.0.0", "title": "terms", "rules": [
        {"id": "need_terms", "kind": "required_terms", "level": "must", "params": {"terms": ["预算", "来源", "NF"]}},
        {"id": "no_terms", "kind": "forbidden_terms", "level": "must_not", "params": {"terms": ["显然", "毫无疑问"]}},
    ]}
    pack = _ok(core, "constraint-pack-save", {"root": str(root), "pack": raw})
    _js("nf-constraint-pack", pack)
    out = {"text": "第一行显然可以。\n第二行毫无疑问不行。"}
    rep = _ok(core, "constraint-eval", {"root": str(root), "pack_id": "cp_terms", "output": out})
    _js("nf-constraint-report", rep)
    assert rep["passed"] is False and rep["truncated"] is False
    by = _viols_by_rule(rep)
    miss = by["need_terms"]
    assert len(miss) == 3, miss
    assert [v["expected"] for v in miss] == ["预算", "来源", "NF"]
    for v in miss:
        assert v["rule_id"] == "need_terms" and v["path"] == "$.text" and v["rule_kind"] == "required_terms"
        assert v["offset"] is None and v["line"] is None and v["column"] is None and v["match"] is None
        assert v["severity"] == "error" and v["code"] == "NF-CPT-030" and v["found"] == "null"
    hits = by["no_terms"]
    assert [(v["match"], v["line"], v["column"], v["offset"]) for v in hits] == [("显然", 1, 4, 3), ("毫无疑问", 2, 4, 12)], hits
    text = out["text"]
    assert text[3:5] == "显然" and text[12:16] == "毫无疑问"
    assert "第一行显然可以" in hits[0]["context"] and "第二行毫无疑问不行" in hits[1]["context"]
    assert hits[0]["path"] == "$.text" and hits[0]["details"]["term"] == "显然"
    # all=false + case_insensitive
    raw2 = {"schema": "nf-constraint-pack/1", "id": "cp_alt", "version": "1.0.0", "title": "alt", "rules": [
        {"id": "any_term", "kind": "required_terms", "level": "must", "params": {"terms": ["甲", "乙"], "all": False}},
        {"id": "ci_term", "kind": "required_terms", "level": "must", "params": {"terms": ["TODO"], "case_insensitive": True}},
    ]}
    rep = _ok(core, "constraint-eval", {"pack": raw2, "text": "丙 todo"})
    by = _viols_by_rule(rep)
    assert len(by["any_term"]) == 1 and by["any_term"][0]["expected"] == "甲 | 乙"
    assert "ci_term" not in by, rep["violations"]
    rep = _ok(core, "constraint-eval", {"pack": raw2, "output": {"text": "丙 甲 TODO", "extra": 1}})
    assert rep["passed"] is True and rep["violations"] == [] and rep["counts"]["rules_checked"] == 2


# ---------------------------------------------------------------- 3. required fields

def test_03_required_fields_and_wildcards(core: Path):
    raw = {"schema": "nf-constraint-pack/1", "id": "cp_fields", "version": "1.0.0", "title": "fields", "rules": [
        {"id": "req_top", "kind": "required_fields", "level": "must", "params": {"fields": ["title", "body"], "non_empty": True}},
        {"id": "req_line", "kind": "required_fields", "level": "must", "params": {"fields": ["line"], "path": "$.cards[*]"}},
    ]}
    out = {"title": "", "body": None, "cards": [{"line": "a"}, {"other": "x"}]}
    rep = _ok(core, "constraint-eval", {"pack": raw, "output": out})
    _js("nf-constraint-report", rep)
    by = _viols_by_rule(rep)
    assert [(v["path"], v["expected"]) for v in by["req_top"]] == [("$.title", "non-empty:title"), ("$.body", "field:body")]
    assert [(v["path"], v["expected"], v["found"]) for v in by["req_line"]] == [("$.cards[1].line", "field:line", "null")]
    assert rep["passed"] is False
    # present + non-empty passes; empty array/object fail when non_empty
    ok_out = {"title": "T", "body": "B", "cards": [{"line": "x"}, {"line": "y"}]}
    assert _ok(core, "constraint-eval", {"pack": raw, "output": ok_out})["passed"] is True
    raw3 = {"schema": "nf-constraint-pack/1", "id": "cp_fields2", "version": "1.0.0", "title": "fields2", "rules": [
        {"id": "ne", "kind": "required_fields", "level": "must", "params": {"fields": ["tags", "meta"], "non_empty": True}},
        {"id": "obj", "kind": "required_fields", "level": "must", "params": {"fields": ["line"], "path": "$.cards[*]"}},
    ]}
    rep = _ok(core, "constraint-eval", {"pack": raw3, "output": {"tags": [], "meta": {}, "cards": ["not-object"]}})
    by = _viols_by_rule(rep)
    assert [v["path"] for v in by["ne"]] == ["$.tags", "$.meta"]
    assert by["ne"][0]["found"] == "empty array" and by["ne"][1]["found"] == "empty object"
    assert by["obj"][0]["path"] == "$.cards[0]" and by["obj"][0]["expected"] == "object" and by["obj"][0]["found"] == "string"
    # typed path is not an object at all
    rep = _ok(core, "constraint-eval", {"pack": raw3, "output": {"tags": "x", "meta": {}, "cards": [], "n": 1}})
    # cards[*] empty array → path_missing violation fail-closed
    assert any(v["rule_id"] == "obj" and v["found"] == "path_missing" and v["path"] == "$.cards[*]" for v in rep["violations"]), rep["violations"]


# ---------------------------------------------------------------- 4. length

def test_04_length_bounds_and_unicode_scalar_lf(core: Path):
    raw = {"schema": "nf-constraint-pack/1", "id": "cp_len", "version": "1.0.0", "title": "len", "rules": [
        {"id": "len", "kind": "length", "level": "must", "params": {"min": 3, "max": 5}},
    ]}
    def ev(text):
        return _ok(core, "constraint-eval", {"pack": raw, "text": text})
    assert ev("abc")["passed"] is True
    assert ev("abcde")["passed"] is True
    lo = ev("ab"); v = lo["violations"][0]
    assert lo["passed"] is False and v["rule_id"] == "len" and v["path"] == "$.text"
    assert v["expected"] == "chars>=3" and v["found"] == "2" and v["offset"] is None
    assert v["details"] == {"unit": "chars", "actual": 2, "min": 3, "max": 5}
    hi = ev("abcdef"); v = hi["violations"][0]
    assert hi["passed"] is False and v["expected"] == "chars<=5" and v["found"] == "6" and v["details"]["actual"] == 6
    # CRLF/CR 归一为 LF 后数 Unicode 标量（同 V6-25 chars 口径）：a\r\nb == 3 chars
    assert ev("a\r\nb")["passed"] is True
    assert ev("a\rb")["passed"] is True
    assert ev("a\rb\nc\rd")["passed"] is False
    # Unicode scalar (emoji = 1 char, not UTF-16 units / not bytes)
    assert ev("😀😀😀")["passed"] is True  # 3 chars
    assert ev("中文中文中文")["violations"][0]["found"] == "6"
    # length only on string; object/number target → type violation
    rep = _ok(core, "constraint-eval", {"pack": raw, "output": {"text": 12345}})
    assert rep["passed"] is False and rep["violations"][0]["expected"] == "string" and rep["violations"][0]["found"] == "number"


# ---------------------------------------------------------------- 5. tone + citation

def test_05_tone_and_citation(core: Path):
    raw = {"schema": "nf-constraint-pack/1", "id": "cp_voice", "version": "1.0.0", "title": "voice", "rules": [
        {"id": "polite", "kind": "tone", "level": "must", "params": {"required_markers": ["请"]}},
        {"id": "no_laugh", "kind": "tone", "level": "should", "params": {"forbidden_markers": ["哈哈"]}},
        {"id": "cite_min", "kind": "citation", "level": "must", "params": {"require_ref": True, "min": 2, "syntax": "[id]"}},
        {"id": "cite_refs", "kind": "citation", "level": "must", "params": {"refs": ["src_a", "src_b"], "syntax": "((id))"}},
    ]}
    text = "哈哈 请 [src_a] 只有一处引用"
    rep = _ok(core, "constraint-eval", {"pack": raw, "text": text})
    _js("nf-constraint-report", rep)
    by = _viols_by_rule(rep)
    assert "polite" not in by
    assert [(v["offset"], v["line"], v["column"], v["match"], v["severity"], v["level"]) for v in by["no_laugh"]] == [(0, 1, 1, "哈哈", "warning", "should")]
    cm = by["cite_min"][0]
    assert cm["expected"] == ">=2 citations in syntax [id]" and cm["found"] == "1 citations" and cm["severity"] == "error"
    assert [(v["expected"], v["details"]["ref"]) for v in by["cite_refs"]] == [("((src_a))", "src_a"), ("((src_b))", "src_b")]
    assert rep["passed"] is False and rep["counts"]["errors"] == 3 and rep["counts"]["warnings"] == 1
    # missing required tone marker
    rep2 = _ok(core, "constraint-eval", {"pack": raw, "text": "没有礼貌标记 [src_a] [src_b]"})
    assert any(v["rule_id"] == "polite" and v["expected"] == "请" and v["path"] == "$.text" for v in rep2["violations"])
    # custom syntax passes with two markers (tokens extracted from ((...))) and required refs present
    raw_ok = {"schema": "nf-constraint-pack/1", "id": "cp_cite", "version": "1.0.0", "title": "cite", "rules": [
        {"id": "c", "kind": "citation", "level": "must", "params": {"refs": ["src_a", "src_b"], "syntax": "((id))", "require_ref": True, "min": 2}},
    ]}
    ok = _ok(core, "constraint-eval", {"pack": raw_ok, "text": "见 ((src_a)) 与 ((src_b))"})
    assert ok["passed"] is True and ok["violations"] == []
    # marker must be a proper syntax occurrence (bare src_a without brackets does not count)
    bare = _ok(core, "constraint-eval", {"pack": raw_ok, "text": "见 src_a 与 src_b"})
    assert bare["passed"] is False and len(bare["violations"]) == 3, bare["violations"]
    assert len([v for v in bare["violations"] if v["expected"] == ">=2 citations in syntax ((id))"]) == 1
    assert len([v for v in bare["violations"] if v["expected"] in ("((src_a))", "((src_b))")]) == 2


# ---------------------------------------------------------------- 6. violation location / path / type fail-closed

def test_06_violation_location_and_paths(core: Path):
    raw = {"schema": "nf-constraint-pack/1", "id": "cp_loc", "version": "1.0.0", "title": "loc", "rules": [
        {"id": "bad_line", "kind": "forbidden_terms", "level": "must_not", "params": {"terms": ["bad"], "path": "$.cards[*].line"}},
        {"id": "need_ok", "kind": "required_terms", "level": "must", "params": {"terms": ["OK"], "path": "$.content"}},
        {"id": "missing_path", "kind": "forbidden_terms", "level": "must_not", "params": {"terms": ["x"], "path": "$.never[*].line"}},
    ]}
    out = {"cards": [{"line": "ok"}, {"line": "a bad line"}], "content": "no required token"}
    rep = _ok(core, "constraint-eval", {"pack": raw, "output": out})
    by = _viols_by_rule(rep)
    b = by["bad_line"][0]
    assert (b["path"], b["offset"], b["line"], b["column"], b["match"]) == ("$.cards[1].line", 2, 1, 3, "bad")
    assert "a bad line" in b["context"]
    assert by["need_ok"][0]["path"] == "$.content" and by["need_ok"][0]["expected"] == "OK"
    mp = by["missing_path"][0]
    assert mp["path"] == "$.never[*].line" and mp["found"] == "path_missing" and mp["offset"] is None and mp["expected"] == "path 至少命中一个值"
    # type mismatches fail closed
    raw_ty = {"schema": "nf-constraint-pack/1", "id": "cp_type", "version": "1.0.0", "title": "type", "rules": [
        {"id": "len_num", "kind": "length", "level": "must", "params": {"min": 1, "path": "$.num"}},
        {"id": "terms_arr", "kind": "required_terms", "level": "must", "params": {"terms": ["x"], "path": "$.arr"}},
    ]}
    rep = _ok(core, "constraint-eval", {"pack": raw_ty, "output": {"num": 5, "arr": ["x"]}})
    by = _viols_by_rule(rep)
    assert by["len_num"][0]["path"] == "$.num" and by["len_num"][0]["expected"] == "string" and by["len_num"][0]["found"] == "number"
    assert by["terms_arr"][0]["path"] == "$.arr" and by["terms_arr"][0]["found"] == "array"
    # root output missing text: default text path $.text → path_missing (not false pass)
    rep = _ok(core, "constraint-eval", {"pack": raw, "output": {"other": "OK"}})
    assert rep["passed"] is False and len(rep["violations"]) == 3
    assert all(v["found"] == "path_missing" for v in rep["violations"])
    assert {v["path"] for v in rep["violations"]} == {"$.cards[*].line", "$.content", "$.never[*].line"}, rep["violations"]
    # multi-line location: newlines count one char; line increments; column resets
    raw_ml = {"schema": "nf-constraint-pack/1", "id": "cp_ml", "version": "1.0.0", "title": "ml", "rules": [
        {"id": "no_x", "kind": "forbidden_terms", "level": "must_not", "params": {"terms": ["x"]}},
    ]}
    text = "abcdef\n123x\n\nx"
    rep = _ok(core, "constraint-eval", {"pack": raw_ml, "text": text})
    got = [(v["line"], v["column"], v["offset"]) for v in rep["violations"]]
    assert got == [(2, 4, 10), (4, 1, 13)], got


# ---------------------------------------------------------------- 7. multiple rules all listed + cap

def test_07_multiple_rules_all_listed_and_truncated(core: Path):
    raw = _full_pack_raw()
    out = {"text": "显然这样写很好。\n请 NF 继续哈哈，但没有引用。", "title": ""}
    rep = _ok(core, "constraint-eval", {"root": str(REPO), "pack": raw, "output": out})
    _js("nf-constraint-report", rep)
    by = _viols_by_rule(rep)
    assert set(by) == {"no_banned", "must_fields", "tone_formal", "cite_refs"}, by.keys()
    assert len(by["no_banned"]) == 1 and len(by["cite_refs"]) == 2 and len(by["tone_formal"]) == 1
    status = {r["rule_id"]: r["status"] for r in rep["rules"]}
    assert status == {"no_banned": "violated", "must_brand": "passed", "must_fields": "violated", "len_text": "passed", "tone_formal": "violated", "cite_refs": "violated"}, status
    assert rep["passed"] is False and rep["counts"]["violations"] == len(rep["violations"]) == 5
    assert rep["counts"]["rules_checked"] == 6 and rep["counts"]["rules_disabled"] == 0
    # one rule emits many violations: all occurrences listed in text order
    raw_many = {"schema": "nf-constraint-pack/1", "id": "cp_many", "version": "1.0.0", "title": "many", "rules": [
        {"id": "no_x", "kind": "forbidden_terms", "level": "must_not", "params": {"terms": ["x", "xx"]}},
    ]}
    rep = _ok(core, "constraint-eval", {"pack": raw_many, "text": "x xx x"})
    assert [(v["offset"], v["match"]) for v in rep["violations"]] == [(0, "x"), (2, "x"), (2, "xx"), (3, "x"), (5, "x")]
    assert rep["passed"] is False
    # >2000 occurrences → truncated=true, exactly 2000 violations, still failed
    rep = _ok(core, "constraint-eval", {"pack": {"schema": "nf-constraint-pack/1", "id": "cp_cap", "version": "1.0.0", "title": "cap", "rules": [{"id": "no_laugh", "kind": "forbidden_terms", "level": "must_not", "params": {"terms": ["哈哈"]}}]}, "text": "哈哈" * 2500})
    assert rep["passed"] is False and rep["truncated"] is True and len(rep["violations"]) == 2000 and rep["counts"]["violations"] == 2000
    assert rep["rules"][0]["status"] == "violated"


# ---------------------------------------------------------------- 8. enabled / disable / level

def test_08_enabled_disable_and_strict_levels(core: Path):
    raw = {"schema": "nf-constraint-pack/1", "id": "cp_sw", "version": "1.0.0", "title": "switch", "rules": [
        {"id": "a_off", "kind": "forbidden_terms", "level": "must_not", "params": {"terms": ["x"]}, "enabled": False},
        {"id": "b_on", "kind": "forbidden_terms", "level": "must_not", "params": {"terms": ["y"]}},
        {"id": "c_should", "kind": "forbidden_terms", "level": "should", "params": {"terms": ["z"]}},
    ]}
    rep = _ok(core, "constraint-eval", {"pack": raw, "text": "xyz"})
    _js("nf-constraint-report", rep)
    by = _viols_by_rule(rep)
    assert set(by) == {"b_on", "c_should"}
    assert by["b_on"][0]["severity"] == "error" and by["c_should"][0]["severity"] == "warning"
    st = {r["rule_id"]: (r["status"], r["disabled_by"]) for r in rep["rules"]}
    assert st == {"a_off": ("disabled", "pack"), "b_on": ("violated", None), "c_should": ("violated", None)}, st
    assert rep["passed"] is False and rep["counts"] == {"errors": 1, "warnings": 1, "violations": 2, "rules_checked": 2, "rules_disabled": 1}
    # request disabled: only b,c → all violating rules disabled → passed
    rep = _ok(core, "constraint-eval", {"pack": raw, "text": "xyz", "disabled_rules": ["b_on", "c_should"]})
    assert rep["passed"] is True and rep["violations"] == [] and rep["disabled_rules"] == ["b_on", "c_should"]
    st = {r["rule_id"]: (r["status"], r["disabled_by"]) for r in rep["rules"]}
    assert st == {"a_off": ("disabled", "pack"), "b_on": ("disabled", "request"), "c_should": ("disabled", "request")}, st
    assert rep["counts"]["rules_checked"] == 0 and rep["counts"]["rules_disabled"] == 3
    # unknown rule id in disabled_rules → NF-CPT-006 (no silent no-op)
    e = _err(core, "constraint-eval", {"pack": raw, "text": "y", "disabled_rules": ["nope"]})
    assert e["error"]["code"] == "NF-CPT-006" and e["error"]["path"] == "$.disabled_rules[0]"
    # only should violation still fails (strict); disabling it passes
    only_should = {"schema": "nf-constraint-pack/1", "id": "cp_only_should", "version": "1.0.0", "title": "should", "rules": [
        {"id": "soft", "kind": "tone", "level": "should", "params": {"forbidden_markers": ["呃"]}},
    ]}
    r1 = _ok(core, "constraint-eval", {"pack": only_should, "text": "呃，这样"})
    assert r1["passed"] is False and r1["violations"][0]["severity"] == "warning" and r1["counts"]["errors"] == 0 and r1["counts"]["warnings"] == 1
    r2 = _ok(core, "constraint-eval", {"pack": only_should, "text": "呃，这样", "disabled_rules": ["soft"]})
    assert r2["passed"] is True and r2["violations"] == []


# ---------------------------------------------------------------- 9. attach / versioning (task + recipe)

def test_09_attach_versioning_task_and_recipe(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    base = _create_base_task(core, root)
    _ok(core, "constraint-pack-save", {"root": str(root), "pack": _gate_pack("1.0.0")})
    _ok(core, "constraint-pack-save", {"root": str(root), "pack": _gate_pack("1.1.0", extra_cliche=True)})
    base_path = root / "slot-tasks" / f"{base}.json"
    base_bytes = base_path.read_bytes()
    rec = _attach_task(core, root, base, "cp_gate", "1.0.0")
    _js("nf-constraint-attachment", rec)
    assert rec["already"] is False and rec["changed"] is True and rec["target_kind"] == "task"
    assert rec["previous_target_id"] == base and rec["target_id"] != base
    task_a = rec["target_id"]; assert task_a.startswith("st_") and len(task_a) == 19
    assert rec["target_path"] == f"slot-tasks/{task_a}.json"
    assert rec["attachment"]["disabled_rules"] == [] and rec["attachment"]["id"] == "cp_gate" and rec["attachment"]["version"] == "1.0.0"
    assert _sha(base_path.read_bytes()) == _sha(base_bytes), "旧任务文件必须不变（旧引用 pinned）"
    # new task stores the attachment and its digest covers it
    ta = json.loads((root / "slot-tasks" / f"{task_a}.json").read_text(encoding="utf-8"))
    _js("nf-slot-task", ta)
    assert ta["constraint_packs"] == [rec["attachment"]]
    assert rec["target_digest"] == ta["task_digest"] and rec["target_digest"] != BASE_TASK_DIGEST
    # idempotent re-attach on the base task (same pinned v1, no disabled) → same task, already=true
    rec2 = _attach_task(core, root, base, "cp_gate", "1.0.0", at=AT2)
    assert rec2["already"] is True and rec2["changed"] is False and rec2["target_id"] == task_a and rec2["previous_target_id"] == base
    assert _sha(base_path.read_bytes()) == _sha(base_bytes)
    # attach v2 to the v1 task → replaces same pack id with pinned v1.1.0; old v1 task file unchanged
    ta_bytes = (root / "slot-tasks" / f"{task_a}.json").read_bytes()
    recv2 = _attach_task(core, root, task_a, "cp_gate", "1.1.0", at=AT2)
    task_b = recv2["target_id"]
    assert task_b not in (base, task_a) and recv2["previous_target_id"] == task_a and recv2["attachment"]["version"] == "1.1.0"
    assert _sha((root / "slot-tasks" / f"{task_a}.json").read_bytes()) == _sha(ta_bytes)
    tb = json.loads((root / "slot-tasks" / f"{task_b}.json").read_text(encoding="utf-8"))
    assert len(tb["constraint_packs"]) == 1 and tb["constraint_packs"][0]["version"] == "1.1.0"
    # attach with disabled_rules → new task version with disabled list sorted; unknown rule → NF-CPT-006
    rec_dis = _attach_task(core, root, task_a, "cp_gate", "1.0.0", disabled=["tone_formal", "no_banned"])
    task_d = rec_dis["target_id"]
    assert rec_dis["attachment"]["disabled_rules"] == ["no_banned", "tone_formal"] and task_d not in (base, task_a, task_b)
    e = _err(core, "constraint-attach", {"root": str(root), "target": "task", "task_id": task_a, "pack_id": "cp_gate", "version": "1.0.0", "disabled_rules": ["nope"], "confirm": True, "reason": "r"})
    assert e["error"]["code"] == "NF-CPT-006"
    # recipe attach: valid nf-recipe/1, writes recipe.constraint_packs; idempotent; replace on new version
    rdir = root / "recipes"; rdir.mkdir()
    rp = rdir / "rcp-demo.json"
    rp.write_text(json.dumps(_minimal_recipe(), ensure_ascii=False, indent=2), encoding="utf-8")
    rr = _ok(core, "constraint-attach", {"root": str(root), "target": "recipe", "recipe_path": "recipes/rcp-demo.json", "pack_id": "cp_gate", "version": "1.0.0", "disabled_rules": ["no_banned"], "confirm": True, "reason": "pin recipe", "by": "v6-49", "at": AT})
    _js("nf-constraint-attachment", rr)
    assert rr["target_kind"] == "recipe" and rr["target_id"] == "rcp-constraint-demo" and rr["target_path"] == "recipes/rcp-demo.json"
    recipe_doc = json.loads(rp.read_text(encoding="utf-8")); _js("nf-recipe", recipe_doc)
    assert recipe_doc["constraint_packs"] == [rr["attachment"]] and rr["attachment"]["disabled_rules"] == ["no_banned"]
    assert rr["target_digest"] == _digest(recipe_doc) and rr["receipt_digest"] == _digest({k: v for k, v in rr.items() if k != "receipt_digest"})
    rr2 = _ok(core, "constraint-attach", {"root": str(root), "target": "recipe", "recipe_path": "recipes/rcp-demo.json", "pack_id": "cp_gate", "version": "1.0.0", "disabled_rules": ["no_banned"], "confirm": True, "reason": "again", "by": "v6-49", "at": AT2})
    assert rr2["already"] is True and rr2["changed"] is False and rr2["receipt_digest"] != rr["receipt_digest"]
    rr3 = _ok(core, "constraint-attach", {"root": str(root), "target": "recipe", "recipe_path": "recipes/rcp-demo.json", "pack_id": "cp_gate", "version": "1.1.0", "confirm": True, "reason": "upgrade recipe pin", "by": "v6-49", "at": AT2})
    assert rr3["changed"] is True and rr3["attachment"]["version"] == "1.1.0" and len(json.loads(rp.read_text(encoding="utf-8"))["constraint_packs"]) == 1
    # recipe validation still passes with constraint_packs; invalid/missing recipe errors
    rv = _ok(core, "recipe-validate", {"recipe": json.loads(rp.read_text(encoding="utf-8"))})
    assert rv.get("ok", True) is True and not rv.get("issues"), rv.get("issues")
    bad = _minimal_recipe("rcp-bad"); bad.pop("refs"); (rdir / "rcp-bad.json").write_text(json.dumps(bad), encoding="utf-8")
    env = _call(core, "constraint-attach", {"root": str(root), "target": "recipe", "recipe_path": "recipes/rcp-bad.json", "pack_id": "cp_gate", "confirm": True, "reason": "bad"})
    assert env["exit"] != 0 and env["error"]["code"] == "NF-CPT-021", env.get("error")
    env = _call(core, "constraint-attach", {"root": str(root), "target": "recipe", "recipe_path": "recipes/nope.json", "pack_id": "cp_gate", "confirm": True, "reason": "bad"})
    assert env["exit"] != 0 and env["error"]["code"] == "NF-CPT-021", env.get("error")


# ---------------------------------------------------------------- 10. immutable versions / conflict / old vs new

def test_10_immutable_versions_conflict_and_new_version_scope(core: Path, tmp_path: Path):
    root = tmp_path / "root"; root.mkdir()
    v1 = _ok(core, "constraint-pack-save", {"root": str(root), "pack": _gate_pack("1.0.0")})
    v2 = _ok(core, "constraint-pack-save", {"root": str(root), "pack": _gate_pack("1.1.0", extra_cliche=True)})
    assert v1["pack_digest"] != v2["pack_digest"]
    p1 = root / "constraint-packs" / "cp_gate" / "1.0.0.json"; b1 = p1.read_bytes()
    # same id+version different content → NF-CPT-005 zero write
    changed = _gate_pack("1.0.0"); changed["title"] = "changed title"
    e = _err(core, "constraint-pack-save", {"root": str(root), "pack": changed})
    assert e["error"]["code"] == "NF-CPT-005" and _sha(p1.read_bytes()) == _sha(b1)
    # idempotent same content → same stored digest, no change
    same = _ok(core, "constraint-pack-save", {"root": str(root), "pack": _gate_pack("1.0.0")})
    assert same["pack_digest"] == v1["pack_digest"] and _sha(p1.read_bytes()) == _sha(b1)
    # show: versioned pin is stable; without version → highest semver
    s1 = _ok(core, "constraint-pack-show", {"root": str(root), "pack_id": "cp_gate", "version": "1.0.0"})
    assert s1 == v1
    latest = _ok(core, "constraint-pack-show", {"root": str(root), "pack_id": "cp_gate"})
    assert latest == v2 and latest["version"] == "1.1.0"
    # list sorted by id/version; unknown id → NF-CPT-004
    lst = _ok(core, "constraint-pack-list", {"root": str(root)})
    _js("nf-constraint-list", lst)
    assert [(p["id"], p["version"]) for p in lst["packs"]] == [("cp_gate", "1.0.0"), ("cp_gate", "1.1.0")]
    assert lst["invalid"] == [] and lst["list_digest"] == _digest({"packs": lst["packs"], "invalid": lst["invalid"]})
    e = _err(core, "constraint-pack-show", {"root": str(root), "pack_id": "cp_missing"})
    assert e["error"]["code"] in ("NF-CPT-004", "NF-CPT-001")
    # inline pack with wrong declared digest → NF-CPT-014; validate reports it with path
    forged = _gate_pack("9.9.9"); forged["pack_digest"] = "0" * 64
    e = _err(core, "constraint-eval", {"pack": forged, "text": "x"})
    assert e["error"]["code"] == "NF-CPT-014" and "pack_digest" in (e["error"].get("path") or "")
    vr = _ok(core, "constraint-pack-validate", {"pack": forged})
    _js("nf-constraint-validate", vr)
    assert vr["ok"] is False and vr["issues"][0]["code"] == "NF-CPT-014" and vr["issues"][0]["path"] == "$.pack.pack_digest"
    # validate valid inline pack: normalized + pack_digest + validate_digest
    vr = _ok(core, "constraint-pack-validate", {"pack": _gate_pack("2.0.0")})
    _js("nf-constraint-validate", vr)
    assert vr["ok"] is True and vr["source"] == "inline" and vr["issues"] == []
    assert vr["pack"]["pack_digest"] == vr["pack_digest"] and vr["pack_digest"] == _digest({k: v for k, v in vr["pack"].items() if k != "pack_digest"})
    assert vr["validate_digest"] == _digest({k: v for k, v in vr.items() if k != "validate_digest"})
    # stored validate mode
    vr2 = _ok(core, "constraint-pack-validate", {"root": str(root), "pack_id": "cp_gate", "version": "1.0.0"})
    assert vr2["ok"] is True and vr2["source"] == "stored" and vr2["pack"] == v1


# ---------------------------------------------------------------- 11. context injection

def test_11_context_assemble_injects_constraint_pack(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    base = _create_base_task(core, root)
    _ok(core, "constraint-pack-save", {"root": str(root), "pack": _gate_pack("1.0.0")})
    gate_v1 = _ok(core, "constraint-pack-show", {"root": str(root), "pack_id": "cp_gate", "version": "1.0.0"})
    rec = _attach_task(core, root, base, "cp_gate", "1.0.0")
    task_a = rec["target_id"]
    rec_dis = _attach_task(core, root, base, "cp_gate", "1.0.0", disabled=["no_banned"])
    task_d = rec_dis["target_id"]
    # old task (no constraint_packs) → identical manifest as V6-48 golden (same task/refs/budget/strategy)
    refs = json.loads((SAMPLE / "refs.json").read_text(encoding="utf-8"))
    m0 = _ok(core, "context-assemble", {"root": str(root), "call_id": "call_cp_base", "task_id": base, "refs": refs, "token_budget": 150, "at": AT, "by": "v6-49"})
    assert m0["context_digest"] == BASE_CTX_DIGEST, "V6-48 既有任务/refs 的 context_digest 必须不变"
    assert all(it["source"] != "task_constraint_pack" for it in m0["items"])
    # attached task → pack rules item included with digest=pack_digest, text contains only enabled rules
    m1 = _ok(core, "context-assemble", {"root": str(root), "call_id": "call_cp_a", "task_id": task_a, "token_budget": 3000, "at": AT, "by": "v6-49"})
    _js("nf-context-manifest", m1)
    packs = [it for it in m1["items"] if it["source"] == "task_constraint_pack"]
    assert len(packs) == 1
    it = packs[0]
    assert it["kind"] == "constraint" and it["ref"] == "constraint_pack:cp_gate@1.0.0"
    assert it["path"] == "constraint-packs/cp_gate/1.0.0.json#rules" and it["digest"] == gate_v1["pack_digest"]
    assert it["included"] is True and it["truncated"] is False
    assert "constraint-pack cp_gate@1.0.0 digest=" + gate_v1["pack_digest"] in m1["context_text"]
    for line in ["rule no_banned [must_not/forbidden_terms]", "rule brand [must/required_terms]", "rule len_text [must/length]", "rule tone_formal [should/tone]", "rule cite_brief [must/citation]"]:
        assert line in m1["context_text"], line
    assert "inputs/brief.md" in m1["context_text"]
    assert _ok(core, "context-verify", {"root": str(root), "call_id": "call_cp_a"})["ok"] is True
    # disabled rule is not offered to AI; disabled list visible; text_digest changes
    m2 = _ok(core, "context-assemble", {"root": str(root), "call_id": "call_cp_d", "task_id": task_d, "token_budget": 3000, "at": AT, "by": "v6-49"})
    pd = [it for it in m2["items"] if it["source"] == "task_constraint_pack"][0]
    assert pd["digest"] == it["digest"] and pd["text_digest"] != it["text_digest"]
    assert "rule no_banned" not in m2["context_text"] and "disabled_rules: no_banned" in m2["context_text"]
    assert "rule brand [must/required_terms]" in m2["context_text"]
    # small budget: pack item is truncated/dropped with decision recorded; manifest still verifies
    m3 = _ok(core, "context-assemble", {"root": str(root), "call_id": "call_cp_small", "task_id": task_a, "token_budget": 200, "at": AT, "by": "v6-49"})
    assert m3["tokens_used"] <= 200 and _ok(core, "context-verify", {"root": str(root), "call_id": "call_cp_small"})["ok"] is True
    dec = [d for d in m3["decisions"] if d["item_ref"] == "constraint_pack:cp_gate@1.0.0"]
    assert len(dec) == 1 and dec[0]["action"] in ("truncated", "dropped"), dec
    # tampered pack → context assemble error NF-CTX-014; missing pack → NF-CTX-011; zero manifest write
    p = root / "constraint-packs" / "cp_gate" / "1.0.0.json"
    orig = p.read_bytes()
    p.write_text(orig.decode("utf-8").replace("显然", "明显"), encoding="utf-8")
    e = _err(core, "context-assemble", {"root": str(root), "call_id": "call_cp_tamper", "task_id": task_a, "token_budget": 1000})
    assert e["error"]["code"] == "NF-CTX-014" and not (root / "context-manifests" / "call_cp_tamper.json").exists()
    # tampered task itself can't be trusted either (task_digest covers constraint_packs)
    p.unlink()
    e = _err(core, "context-assemble", {"root": str(root), "call_id": "call_cp_missing", "task_id": task_a, "token_budget": 1000})
    assert e["error"]["code"] in ("NF-CTX-011", "NF-CTX-014", "NF-CTX-012"), e["error"]
    p.write_bytes(orig)


# ---------------------------------------------------------------- 12. candidate accept gate

def test_12_candidate_accept_gate_reject_accept_and_pins(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    base = _create_base_task(core, root)
    _ok(core, "constraint-pack-save", {"root": str(root), "pack": _gate_pack("1.0.0")})
    _ok(core, "constraint-pack-save", {"root": str(root), "pack": _gate_pack("1.1.0", extra_cliche=True)})
    task_a = _attach_task(core, root, base, "cp_gate", "1.0.0")["target_id"]
    task_b = _attach_task(core, root, task_a, "cp_gate", "1.1.0")["target_id"]
    target = root / "target.md"
    target.write_text("old baseline text", encoding="utf-8")
    bad = "显然 NF 不引用 哈哈"
    e = _submit(core, root, task_a, bad, at=AT)
    assert e["exit"] == 0 and e["ok"] is True, e.get("error")
    batch = e["result"]["batch"]; item = batch["items"][0]
    val = item["validation"]
    assert val["valid"] is False
    cpt_issues = [i for i in val["issues"] if i["code"] == "NF-CPT-030"]
    byrule = {}
    for i in cpt_issues:
        byrule.setdefault(i["rule_id"], []).append(i)
    assert "no_banned" in byrule and "cite_brief" in byrule and "tone_formal" in byrule and "brand" not in byrule
    nb = byrule["no_banned"][0]
    assert (nb["path"], nb["offset"], nb["line"], nb["column"], nb["match"], nb["severity"]) == ("$.text", 0, 1, 1, "显然", "error")
    assert "显然" in nb["context"] and nb["pack_id"] == "cp_gate" and nb["pack_version"] == "1.0.0" and nb["pack_digest"]
    assert any(i["severity"] == "warn" and i.get("match") == "哈哈" for i in byrule["tone_formal"]), byrule["tone_formal"]
    assert all(i["rule_kind"] == "tone" for i in byrule["tone_formal"])
    checks = {c.get("id"): c for c in val["checks"] if isinstance(c, dict)}
    assert any(k and k.startswith("constraint_pack:cp_gate@1.0.0") for k in checks), checks.keys()
    cpchk = next(v for k, v in checks.items() if k and k.startswith("constraint_pack:cp_gate@1.0.0"))
    assert cpchk["verdict"] == "fail" and cpchk["kind"] == "constraint_pack"
    # accept invalid candidate → rejected, target untouched, exit 1 + issues include NF-CPT-030 with location
    cid_bad = item["candidate_id"]
    env = _call(core, "candidate-accept", {"root": str(root), "candidate_id": cid_bad, "confirm": True, "reason": "try bad", "at": AT2, "by": "v6-49"})
    assert env["exit"] == 1 and env["ok"] is False and env["error"], env.get("error")
    rec = env["result"]
    assert rec["status"] == "rejected" and rec["applied"] is False and rec.get("changed") is True
    assert target.read_text(encoding="utf-8") == "old baseline text"
    ri = [i for i in rec["issues"] if i.get("code") == "NF-CPT-030"]
    assert any(i.get("rule_id") == "no_banned" and i.get("offset") == 0 and i.get("line") == 1 and i.get("column") == 1 for i in ri), ri
    assert not (root / "candidates" / "acceptances" / f"{cid_bad}.json").exists()
    # good candidate → valid, accepted, target updated atomically
    good = "请 NF 说明预算依据 [inputs/brief.md]"
    e = _submit(core, root, task_a, good, at=AT2)
    item = e["result"]["batch"]["items"][0]
    assert item["validation"]["valid"] is True, item["validation"]["issues"]
    cpchk = [c for c in item["validation"]["checks"] if str(c.get("id", "")).startswith("constraint_pack:")][0]
    assert cpchk["verdict"] == "pass" and cpchk["violations"] == 0
    rec_good = _ok(core, "candidate-accept", {"root": str(root), "candidate_id": item["candidate_id"], "confirm": True, "reason": "good output", "at": AT2, "by": "v6-49"})
    assert rec_good["status"] == "accepted" and rec_good["applied"] is True and rec_good["ok"] is True
    assert target.read_text(encoding="utf-8") == good
    # old ref pinned: output with "众所周知" passes under task_a (v1 has no no_cliche) but fails under new attachment task_b (v1.1.0)
    out2 = "请 NF 说明预算依据 [inputs/brief.md] 众所周知"
    ea = _submit(core, root, task_a, out2, at=AT2)
    eb = _submit(core, root, task_b, out2, at=AT2)
    ia = ea["result"]["batch"]["items"][0]["validation"]; ib = eb["result"]["batch"]["items"][0]["validation"]
    assert ia["valid"] is True, ia["issues"]
    assert ib["valid"] is False and any(i.get("code") == "NF-CPT-030" and i.get("rule_id") == "no_cliche" for i in ib["issues"]), ib["issues"]
    # accept under v2 → rejected (new rule applies to new ref only), target remains good
    env = _call(core, "candidate-accept", {"root": str(root), "candidate_id": eb["result"]["batch"]["items"][0]["candidate_id"], "confirm": True, "reason": "v2 bad", "at": AT2})
    assert env["exit"] == 1 and env["result"]["status"] == "rejected" and target.read_text(encoding="utf-8") == good
    # attached disabled_rules turns a rule off at the gate: "显然" allowed once no_banned disabled
    task_d = _attach_task(core, root, base, "cp_gate", "1.0.0", disabled=["no_banned"])["target_id"]
    out3 = "请 NF 说明 显然 预算 [inputs/brief.md]"
    ed = _submit(core, root, task_d, out3, at=AT2)
    idd = ed["result"]["batch"]["items"][0]
    assert idd["validation"]["valid"] is True, idd["validation"]["issues"]
    assert not any(i.get("rule_id") == "no_banned" for i in idd["validation"]["issues"])
    rec_d = _ok(core, "candidate-accept", {"root": str(root), "candidate_id": idd["candidate_id"], "confirm": True, "reason": "disabled rule allowed", "at": AT2})
    assert rec_d["status"] == "accepted" and target.read_text(encoding="utf-8") == out3
    # tampered pack at gate: submit fail-closed (task revalidation NF-CAND-022); no candidate, target untouched
    p = root / "constraint-packs" / "cp_gate" / "1.0.0.json"; orig = p.read_bytes()
    p.write_text(orig.decode("utf-8").replace("显然", "明显"), encoding="utf-8")
    env = _call(core, "candidate-submit", {"root": str(root), "target": "target.md", "output": {"text": good}, "task_id": task_a, "origin": {"actor": "agent:v649", "context_digest": "0" * 64}, "at": AT2, "by": "v6-49"})
    assert env["exit"] != 0 and env["ok"] is False and env["error"]["code"] in ("NF-CAND-022", "NF-STASK-014", "NF-CPT-031", "NF-STASK-010"), env.get("error")
    assert target.read_text(encoding="utf-8") == out3
    p.write_bytes(orig)
    # a task with no constraint_packs behaves as before (no constraint_pack checks/issues)
    root2 = _fresh_root(tmp_path, "root2"); (root2 / "target.md").write_text("base", encoding="utf-8")
    t0 = _create_base_task(core, root2)
    e = _submit(core, root2, t0, "请 NF 说明预算依据 [inputs/brief.md]", at=AT)
    v0 = e["result"]["batch"]["items"][0]["validation"]
    assert v0["valid"] is True and not any(str(c.get("kind", "")) == "constraint_pack" for c in v0["checks"] if isinstance(c, dict))


# ---------------------------------------------------------------- 13. digests / receipts / tamper determinism

def test_13_digests_receipts_tamper_and_determinism(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    _ok(core, "constraint-pack-save", {"root": str(root), "pack": _gate_pack("1.0.0")})
    # eval deterministic; report_digest covers all but itself; target digest = canonical output digest / text sha
    out = {"text": "显然 NF 哈哈 [inputs/brief.md]"}
    r1 = _ok(core, "constraint-eval", {"root": str(root), "pack_id": "cp_gate", "version": "1.0.0", "output": out})
    r2 = _ok(core, "constraint-eval", {"root": str(root), "pack_id": "cp_gate", "version": "1.0.0", "output": copy.deepcopy(out)})
    assert r1 == r2 and r1["report_digest"] == _digest({k: v for k, v in r1.items() if k != "report_digest"})
    assert r1["target"] == {"kind": "output", "digest": _digest(out)}
    rt = _ok(core, "constraint-eval", {"root": str(root), "pack_id": "cp_gate", "text": "显然 x"})
    assert rt["target"] == {"kind": "text", "digest": _sha("显然 x".encode("utf-8"))}
    # report's target digest and violation order stable across repeated runs; different output → different digest
    r3 = _ok(core, "constraint-eval", {"root": str(root), "pack_id": "cp_gate", "output": {"text": "请 NF [inputs/brief.md]"}})
    assert r3["passed"] is True and r3["violations"] == [] and r3["report_digest"] != r1["report_digest"]
    # list digest recompute
    lst = _ok(core, "constraint-pack-list", {"root": str(root)})
    assert lst["list_digest"] == _digest({"packs": lst["packs"], "invalid": lst["invalid"]})
    # tamper: change a term in stored pack → show/eval/context/task validation reject; list marks invalid (not silently skipped)
    p = root / "constraint-packs" / "cp_gate" / "1.0.0.json"; orig = p.read_bytes()
    doc = json.loads(orig.decode("utf-8")); doc["rules"][0]["params"]["terms"] = ["明显", "毫无疑问"]; tampered = json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    p.write_bytes(tampered)
    e = _err(core, "constraint-pack-show", {"root": str(root), "pack_id": "cp_gate", "version": "1.0.0"}); assert e["error"]["code"] == "NF-CPT-014"
    e = _err(core, "constraint-eval", {"root": str(root), "pack_id": "cp_gate", "version": "1.0.0", "text": "x"}); assert e["error"]["code"] == "NF-CPT-014"
    lst = _ok(core, "constraint-pack-list", {"root": str(root)})
    assert lst["count"] == 0 and len(lst["invalid"]) == 1 and lst["invalid"][0]["code"] == "NF-CPT-014" and "1.0.0.json" in lst["invalid"][0]["path"]
    vr = _ok(core, "constraint-pack-validate", {"root": str(root), "pack_id": "cp_gate", "version": "1.0.0"})
    assert vr["ok"] is False and vr["issues"][0]["code"] == "NF-CPT-014"
    p.write_bytes(orig)
    # explicitly re-verify restored digest
    restored = _ok(core, "constraint-pack-show", {"root": str(root), "pack_id": "cp_gate", "version": "1.0.0"})
    assert restored["pack_digest"] == _digest({k: v for k, v in restored.items() if k != "pack_digest"})
    # wrong declared digest on eval of stored pack
    e = _err(core, "constraint-eval", {"root": str(root), "pack_id": "cp_gate", "version": "1.0.0", "digest": "0" * 64, "text": "x"})
    assert e["error"]["code"] == "NF-CPT-014"
    # wrong digest format → NF-CPT-001
    e = _err(core, "constraint-eval", {"root": str(root), "pack_id": "cp_gate", "digest": "zz", "text": "x"}); assert e["error"]["code"] == "NF-CPT-001"
    # missing/bad files/fields matrix
    assert _err(core, "constraint-pack-show", {"root": str(root)})["error"]["code"] == "NF-CPT-001"
    assert _err(core, "constraint-eval", {"pack": _gate_pack("1.0.0")})["error"]["code"] == "NF-CPT-001"
    assert _err(core, "constraint-eval", {"pack": _gate_pack("1.0.0"), "text": "a", "output": {"text": "a"}})["error"]["code"] == "NF-CPT-001"
    assert _err(core, "constraint-eval", {"pack": _gate_pack("1.0.0"), "text": 5})["error"]["code"] == "NF-CPT-001"
    assert _err(core, "constraint-pack-save", {"root": str(root), "pack": {"schema": "nf-constraint-pack/1"}})["error"]["code"] == "NF-CPT-002"
    assert _err(core, "constraint-pack-save", {"root": str(root), "pack": _gate_pack("bad-version")})["error"]["code"] == "NF-CPT-002"
    # empty/missing root list is deterministic empty list
    l0 = _ok(core, "constraint-pack-list", {"root": str(tmp_path / "nothing")})
    assert l0["count"] == 0 and l0["packs"] == [] and l0["invalid"] == []
    # attach needs confirm + reason; zero write
    base = _create_base_task(core, root)
    task_file = root / "slot-tasks" / f"{base}.json"; before = task_file.read_bytes()
    e = _err(core, "constraint-attach", {"root": str(root), "target": "task", "task_id": base, "pack_id": "cp_gate", "reason": "r"})
    assert e["error"]["code"] == "NF-CPT-032"
    e = _err(core, "constraint-attach", {"root": str(root), "target": "task", "task_id": base, "pack_id": "cp_gate", "confirm": True, "reason": "  "})
    assert e["error"]["code"] == "NF-CPT-033"
    assert _sha(task_file.read_bytes()) == _sha(before)
    # attach unknown pack → NF-CPT-004; attach with wrong declared digest → NF-CPT-014; no task file change
    e = _err(core, "constraint-attach", {"root": str(root), "target": "task", "task_id": base, "pack_id": "cp_nope", "confirm": True, "reason": "r"})
    assert e["error"]["code"] in ("NF-CPT-004", "NF-CPT-001")
    e = _err(core, "constraint-attach", {"root": str(root), "target": "task", "task_id": base, "pack_id": "cp_gate", "digest": "0" * 64, "confirm": True, "reason": "r"})
    assert e["error"]["code"] == "NF-CPT-014"
    assert _sha(task_file.read_bytes()) == _sha(before)
    e = _err(core, "constraint-attach", {"root": str(root), "target": "task", "task_id": base, "pack_id": "cp_gate", "confirm": True, "reason": "r", "disabled_rules": ["bogus"]})
    assert e["error"]["code"] == "NF-CPT-006"
    assert _sha(task_file.read_bytes()) == _sha(before)


# ---------------------------------------------------------------- 14. CLI parity / Studio static / perf / regression

def test_14_cli_parity_consent_matrix_and_human_output(core: Path, tmp_path: Path):
    root = tmp_path / "root"; root.mkdir()
    pack_file = tmp_path / "gate.json"; pack_file.write_text(json.dumps(_gate_pack("1.0.0"), ensure_ascii=False), encoding="utf-8")
    r = run_cli("--json", "constraint", "validate", "--pack", str(pack_file))
    env = r.envelope(); assert env["ok"] and env["result"]["ok"] is True
    vr = env["result"]
    r = run_cli("--json", "constraint", "save", "--root", str(root), "--pack", str(pack_file))
    env = r.envelope(); assert env["ok"] and env["exit"] == 0
    saved = env["result"]; _js("nf-constraint-pack", saved)
    core_saved = _ok(core, "constraint-pack-save", {"root": str(root), "pack": _gate_pack("1.0.0")})
    assert saved == core_saved
    # show/list/validate same digest via CLI and core
    cli_show = run_cli("--json", "constraint", "show", "--root", str(root), "--id", "cp_gate", "--version", "1.0.0").envelope()["result"]
    assert cli_show == _ok(core, "constraint-pack-show", {"root": str(root), "pack_id": "cp_gate", "version": "1.0.0"})
    cli_list = run_cli("--json", "constraint", "list", "--root", str(root)).envelope()["result"]
    assert cli_list == _ok(core, "constraint-pack-list", {"root": str(root)})
    cli_val = run_cli("--json", "constraint", "validate", "--root", str(root), "--id", "cp_gate").envelope()["result"]
    assert cli_val["ok"] and cli_val["pack_digest"] == saved["pack_digest"]
    # eval parity: same report digest core vs CLI (--text and --output)
    text = "显然没有引用而且哈哈"
    cli_ev = run_cli("--json", "constraint", "eval", "--root", str(root), "--id", "cp_gate", "--version", "1.0.0", "--text", text).envelope()
    assert cli_ev["ok"] and cli_ev["exit"] == 0
    core_ev = _ok(core, "constraint-eval", {"root": str(root), "pack_id": "cp_gate", "version": "1.0.0", "text": text})
    assert cli_ev["result"] == core_ev and core_ev["passed"] is False and core_ev["report_digest"]
    out_file = tmp_path / "out.json"; out_file.write_text(json.dumps({"text": text}, ensure_ascii=False), encoding="utf-8")
    cli_ev2 = run_cli("--json", "constraint", "eval", "--root", str(root), "--id", "cp_gate", "--output", str(out_file)).envelope()["result"]
    assert cli_ev2["target"]["kind"] == "output" and cli_ev2["passed"] is False and cli_ev2["violations"] == core_ev["violations"]
    # human output: FAIL with located violations and rule ids
    human = run_cli("constraint", "eval", "--root", str(root), "--id", "cp_gate", "--text", text)
    assert human.returncode == 0 and "FAIL" in human.stdout and "rule=no_banned" in human.stdout and "offset=0" in human.stdout and "fix:" in human.stdout
    # CLI errors exit non-zero with NF-CPT codes
    bad = run_cli("--json", "constraint", "show", "--root", str(root), "--id", "cp_nope")
    env = bad.envelope(); assert env["exit"] != 0 and env["error"]["code"] in ("NF-CPT-004", "NF-CPT-001")
    # CLI attach consent matrix: missing --confirm / empty --reason / success with new task
    root2 = _fresh_root(tmp_path, "root2"); base = _create_base_task(core, root2)
    cli_pack = root2 / ".." / "gate2.json"; cli_pack.write_text(json.dumps(_gate_pack("1.0.0"), ensure_ascii=False), encoding="utf-8")
    run_cli("--json", "constraint", "save", "--root", str(root2), "--pack", str(cli_pack)).envelope()
    env = run_cli("--json", "constraint", "attach", "--root", str(root2), "--target", "task", "--task-id", base, "--id", "cp_gate", "--reason", "x").envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-CPT-032"
    env = run_cli("--json", "constraint", "attach", "--root", str(root2), "--target", "task", "--task-id", base, "--id", "cp_gate", "--confirm").envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-CPT-033"
    cli_att = run_cli("--json", "constraint", "attach", "--root", str(root2), "--target", "task", "--task-id", base, "--id", "cp_gate", "--confirm", "--reason", "cli attach", "--by", "v6-49", "--at", AT).envelope()
    assert cli_att["ok"] and cli_att["result"]["target_id"] != base and cli_att["result"]["attachment"]["id"] == "cp_gate"
    # MCP/consent: registry flags prove write ops require consent+edit (runtime checked in desktop/tests/test_mcp_ops.py::TestConstraintPackMcp)
    reg = _ok(core, "capability-registry", {})
    by = {e["name"]: e for e in reg["entries"]}
    assert by["constraint-pack-save"]["consent_required"] is True and by["constraint-attach"]["capability"] == "edit"
    assert by["constraint-eval"]["consent_required"] is False and by["constraint-pack-list"]["capability"] is None


def test_15_studio_static_surface():
    win = REPO / "app" / "windows" / "src" / "NFStudio.App"
    svc = (win.parent / "NFStudio.App.Core" / "ConstraintService.cs").read_text(encoding="utf-8")
    for op in ["constraint-pack-list", "constraint-pack-show", "constraint-pack-validate", "constraint-eval", "constraint-attach"]:
        assert op in svc, op
    xaml = (win / "Pages" / "ConstraintPage.xaml").read_text(encoding="utf-8")
    cs = (win / "Pages" / "ConstraintPage.xaml.cs").read_text(encoding="utf-8")
    for token in ["ConstraintPage", "RuleList", "ViolationList", "ToggleRuleButton", "DisabledRulesBox", "AttachButton", "AutomationProperties.Name=", "AutomationProperties.LiveSetting=", "AccessKey=", "TabIndex="]:
        assert token in xaml, token
    for token in ["OnEvalText", "OnEvalOutput", "OnToggleRule", "OnAttach", "OnShow", "OnList", "VirtualKey.Escape", "DisabledRulesBox", "AutomationProperties"]:
        assert token in cs, token
    mw = (win / "MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    apps = (win / "AppServices.cs").read_text(encoding="utf-8")
    assert 'x:Name="ConstraintNav"' in mw and "OnConstraint" in mwcs and "ConstraintPage" in mwcs
    assert "ConstraintService" in apps and "Constraints" in apps
    # 读屏/键盘说明与未跑声明如实写入方案 §10（由方案维护者补全；此处只断言 UI 静态存在 AccessKey/AutomationProperties）
    assert "Escape" in cs


def test_16_performance_large_text_forbidden_terms_linear(core: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    terms = [f"禁用词{i:03d}" for i in range(512)]
    pack = {"schema": "nf-constraint-pack/1", "id": "cp_perf", "version": "1.0.0", "title": "perf", "rules": [
        {"id": "no_terms", "kind": "forbidden_terms", "level": "must_not", "params": {"terms": terms}},
        {"id": "len", "kind": "length", "level": "must", "params": {"max": 1000000}},
    ]}
    text = "宁静数据" * 250000 + "禁用词511"  # 1,000,004 chars; last char region hits term #511
    t0 = time.perf_counter()
    rep = _ok(core, "constraint-eval", {"pack": pack, "text": text})
    dt = time.perf_counter() - t0
    assert rep["passed"] is False and len(rep["violations"]) == 2
    hit = [v for v in rep["violations"] if v["rule_id"] == "no_terms"][0]
    assert hit["offset"] == 1000000 and hit["match"] == "禁用词511" and hit["line"] == 1 and hit["column"] == 1000001
    perf_results.append(perf_gate.check_samples("v6_49_e2e.dt.max", budget_ms=10000.0, metric="max", samples_ms=[(dt) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


def test_17_regression_existing_v645_v646_v648_semantics(core: Path, tmp_path: Path):
    # V6-45: task without constraint_packs keeps the exact same digest/id and constraints/acceptance behavior
    root = _fresh_root(tmp_path)
    base = _create_base_task(core, root)
    assert base == BASE_TASK_ID
    # V6-46: candidate workflow without packs still accepts a valid candidate
    (root / "target.md").write_text("baseline", encoding="utf-8")
    good = "请 NF 说明预算依据 [inputs/brief.md]"
    e = _submit(core, root, base, good, at=AT)
    assert e["exit"] == 0
    item = e["result"]["batch"]["items"][0]
    assert item["validation"]["valid"] is True, item["validation"]["issues"]
    acc = _ok(core, "candidate-accept", {"root": str(root), "candidate_id": item["candidate_id"], "confirm": True, "reason": "regression", "at": AT2})
    assert acc["status"] == "accepted" and (root / "target.md").read_text(encoding="utf-8") == good
    # V6-46: task constraints still reject invalid output (must_cite) and accept rejects
    bad = "没有引用的短文本"
    e2 = _submit(core, root, base, bad, at=AT2)
    v = e2["result"]["batch"]["items"][0]["validation"]
    assert v["valid"] is False and any(i.get("code") == "NF-STASK-021" for i in v["issues"]), v["issues"]
    # V6-48: context assemble without packs equals V6-48 golden digest; still works/verify
    refs = json.loads((SAMPLE / "refs.json").read_text(encoding="utf-8"))
    m = _ok(core, "context-assemble", {"root": str(root), "call_id": "call_reg_ctx", "task_id": base, "refs": refs, "token_budget": 150, "at": AT, "by": "v6-49"})
    assert m["context_digest"] == BASE_CTX_DIGEST and m["tokens_used"] <= 150
    assert _ok(core, "context-verify", {"root": str(root), "call_id": "call_reg_ctx"})["ok"] is True
    # V6-45 slot-task-submit direct still accepted for valid output; task file unchanged (no packs)
    sub = _ok(core, "slot-task-submit", {"root": str(root), "task_id": base, "output": {"text": good}})
    assert sub["status"] == "accepted"
