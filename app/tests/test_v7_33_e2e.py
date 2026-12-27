"""V7-33 版本矩阵（受众 × 语言 × 篇幅）e2e（14 道）。

覆盖 S1–S5 与方案 §10：S1 closed schema（nf-matrix-source/1、nf-version-matrix/1、show/impact/build-result/list/verify）
+ fixtures（基于最终 LF 磁盘字节的摘要）+ 错误码 + docs §95/§10；S2 一份源内容按 audience × language × length
笛卡尔积生成全部 cells，每格确定性派生 text/summary、conditions[{dimension,value,rule}]、source_unit_ids/depends_on、
cell_digest，audience/language/length 各自真实改变派生；S3 单格缺译文/unsupported locale/no units 只让该格 failed 带
error code/message，其他格仍 done，counts done/failed，build 不整体抛错，show 正常显示失败格；S4 改源 unit/维度 →
matrix-impact 对当前源重算 affected（依赖变更 unit / 条件变化 / 摘要变 / 增删格）与 old/new digest，unaffected 不变；
rebuild --affected-only --confirm 只替换 affected 格、保留 unaffected cell/cell_digest、更新 source digest/revision/
history/matrix_digest；S5 stale（源变未重建）、tamper（matrix/cell/source/digest）、verify 全量/目标、CLI
build|list|show|impact|rebuild|verify（--matrix/位置参数/--root/--json/human）、性能、前序回归、LF。
"""
from __future__ import annotations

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
from nf_app import version_matrix as vm  # noqa: E402
from nf_app.canonical import digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-33_VERSION_MATRIX_TOP_BENCHMARK.md"
VM_SCHEMA_DIR = SCHEMA_DIR / "version_matrix"
FX_DIR = REPO / "app" / "fixtures" / "version_matrix"
FX_ROOT = FX_DIR / "root"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
SCHEMA_FILES = sorted([
    "nf-matrix-source.schema.json", "nf-version-matrix.schema.json",
    "nf-version-matrix-show.schema.json", "nf-version-matrix-impact.schema.json",
    "nf-version-matrix-build-result.schema.json", "nf-version-matrix-list.schema.json",
    "nf-version-matrix-verify.schema.json",
])
SCHEMA_BY_ID = {
    "nf-matrix-source/1": "nf-matrix-source.schema.json",
    "nf-version-matrix/1": "nf-version-matrix.schema.json",
    "nf-version-matrix-show/1": "nf-version-matrix-show.schema.json",
    "nf-version-matrix-impact/1": "nf-version-matrix-impact.schema.json",
    "nf-version-matrix-build-result/1": "nf-version-matrix-build-result.schema.json",
    "nf-version-matrix-list/1": "nf-version-matrix-list.schema.json",
    "nf-version-matrix-verify/1": "nf-version-matrix-verify.schema.json",
}
VM_CODES = {"NF-VM-001": 1, "NF-VM-002": 2, "NF-VM-003": 3, "NF-VM-004": 1, "NF-VM-005": 3}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}
MID = EXAMPLES["matrix_id"]
SRC_ID = "src_guide"
OTHER_ID = "src_quick"


def _ex_key(cell_key: str) -> str:
    """examples.json 查找表的键须过标识面词法：运行时 cell key 的 `|` 在 fixture 映射里写作 `::`。
    三个维度值受 schema 约束都不含 `:`，故映射可逆、无碰撞；运行时 cell key（值面）不变。"""
    return cell_key.replace("|", "::")


# --------------------------------------------------------------------------- helpers
def _validator(name: str) -> Draft202012Validator:
    name = SCHEMA_BY_ID.get(name, name)
    if name not in VALIDATORS:
        schema = json.loads((VM_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:8]], json.dumps(obj, ensure_ascii=False)[:1200])


def _cli(root: Path, *args: str, human: bool = False, env: dict | None = None):
    prefix = ("version-matrix", "--root", str(root)) if human else ("--json", "version-matrix", "--root", str(root))
    return run_cli(*prefix, *args, env=env)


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
    assert res.returncode == VM_CODES[code], (code, res.returncode, VM_CODES[code])
    return env


def _app_err(fn, code: str) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    assert ei.value.message and ei.value.fix
    return ei.value


def _copy_root(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(FX_ROOT, root)
    return root


def _copy_bare(tmp_path: Path, name: str = "root") -> Path:
    root = _copy_root(tmp_path, name)
    shutil.rmtree(root / "version-matrices")
    return root


def _write_json_lf(path: Path, obj) -> None:
    data = (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    assert b"\r" not in data
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _read_source(root: Path, src_id: str = SRC_ID) -> dict:
    return json.loads((root / "matrix-sources" / (src_id + ".json")).read_text(encoding="utf-8"))


def _write_source(root: Path, doc: dict, *, resign: bool = True, src_id: str | None = None) -> dict:
    if resign:
        doc["doc_digest"] = vm._source_digest(doc)
    _write_json_lf(root / "matrix-sources" / ((src_id or doc["id"]) + ".json"), doc)
    return doc


def _edit_source(root: Path, mutate, src_id: str = SRC_ID) -> dict:
    doc = _read_source(root, src_id)
    mutate(doc)
    return _write_source(root, doc, src_id=src_id)


def _unit(doc: dict, uid: str) -> dict:
    return next(u for u in doc["units"] if u["id"] == uid)


def _matrix_doc(root: Path, mid: str | None = None) -> dict:
    return json.loads((root / "version-matrices" / ((mid or MID) + ".json")).read_text(encoding="utf-8"))


def _write_matrix(root: Path, m: dict, *, reseal: bool = True, mid: str | None = None) -> None:
    if reseal:
        m["matrix_digest"] = digest({k: v for k, v in m.items() if k != "matrix_digest"})
    _write_json_lf(root / "version-matrices" / ((mid or m["id"]) + ".json"), m)


def _cells(m: dict) -> dict[str, dict]:
    return {c["key"]: c for c in m["cells"]}


def _tree_snapshot(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): sha256_hex(p.read_bytes()) for p in sorted(root.rglob("*")) if p.is_file()}


def _seal_digest(obj: dict, field: str) -> str:
    return digest({k: v for k, v in obj.items() if k != field})


# --------------------------------------------------------------------------- Q01
def test_q01_schema_fixtures_docs_help_error_codes_lf() -> None:
    assert sorted(p.name for p in VM_SCHEMA_DIR.glob("*.schema.json")) == SCHEMA_FILES
    for name in SCHEMA_FILES:
        raw = (VM_SCHEMA_DIR / name).read_bytes()
        assert b"\r\n" not in raw and not raw.startswith(b"\xef\xbb\xbf"), name
        schema = json.loads(raw.decode("utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["type"] == "object" and schema["additionalProperties"] is False, name
        assert schema.get("$defs"), name
    for code, exit_code in VM_CODES.items():
        row = CODES[code]
        assert row["exit"] == exit_code and row["severity"] == "error" and row["message"] and row["fix"], code
    # fixture source: closed, LF, digest based on final LF bytes
    src_path = FX_ROOT / "matrix-sources" / "src_guide.json"
    raw = src_path.read_bytes()
    assert b"\r\n" not in raw and not raw.startswith(b"\xef\xbb\xbf")
    src = json.loads(raw.decode("utf-8"))
    _schema("nf-matrix-source/1", src)
    assert src["doc_digest"] == vm._source_digest(src) == EXAMPLES["source_doc_digest"]
    assert sha256_hex(raw) == EXAMPLES["source_sha256"]
    # fixture matrix: closed, fresh recompute matches examples and LF fixture bytes
    mat_path = FX_ROOT / "version-matrices" / (MID + ".json")
    mraw = mat_path.read_bytes()
    assert mraw.endswith(b"\n") and b"\r\n" not in mraw
    m = json.loads(mraw.decode("utf-8"))
    _schema("nf-version-matrix/1", m)
    assert m["id"] == MID == vm._matrix_id(SRC_ID)
    assert m["matrix_digest"] == EXAMPLES["matrix_digest"] == _seal_digest(m, "matrix_digest")
    assert m["revision"] == 1 and m["mode"] == "build" and m["history"] == []
    assert [c["key"] for c in m["cells"]] == EXAMPLES["cell_keys"]
    assert m["counts"] == EXAMPLES["counts"] == {"total": 8, "done": 7, "failed": 1}
    for c in m["cells"]:
        assert c["cell_digest"] == EXAMPLES["cell_digests"][_ex_key(c["key"])]
        assert c["status"] == EXAMPLES["cell_statuses"][_ex_key(c["key"])]
        assert c["source_unit_ids"] == EXAMPLES["cell_units"][_ex_key(c["key"])]
    s = vm.show(FX_ROOT, SRC_ID)
    _schema("nf-version-matrix-show/1", s)
    assert s["state"] == "current" and s["stale"] is False and s["stale_reasons"] == []
    assert s["show_digest"] == _seal_digest(s, "show_digest")
    imp = vm.impact(FX_ROOT, MID)
    _schema("nf-version-matrix-impact/1", imp)
    assert imp["impact_digest"] == EXAMPLES["current_impact_digest"] == _seal_digest(imp, "impact_digest")
    assert imp["affected"] == [] and imp["counts"]["affected"] == 0 and imp["counts"]["unaffected"] == 8
    ls = vm.list_all(FX_ROOT)
    _schema("nf-version-matrix-list/1", ls)
    assert ls["counts"] == {"matrices": 1, "current": 1, "stale": 0, "invalid": 0}
    assert ls["matrices"][0]["matrix_id"] == MID and ls["matrices"][0]["state"] == "current"
    assert ls["list_digest"] == _seal_digest(ls, "list_digest")
    v = vm.verify(FX_ROOT, SRC_ID)
    _schema("nf-version-matrix-verify/1", v)
    assert v["verify_digest"] == EXAMPLES["current_verify_digest"] == _seal_digest(v, "verify_digest")
    v_all = vm.verify(FX_ROOT)
    _schema("nf-version-matrix-verify/1", v_all)
    assert v_all["counts"] == {"matrices": 1, "sources": 1, "cells": 8, "done": 7, "failed": 1, "stale": 0, "invalid": 0}
    # idempotent build on fixture must not write (fixture stays at revision 1)
    res = vm.build(FX_ROOT, SRC_ID, confirm=True)
    _schema("nf-version-matrix-build-result/1", res)
    assert res["idempotent"] is True and res["result_digest"] == EXAMPLES["build_result_digest"]
    assert _matrix_doc(FX_ROOT) == m
    # docs + plan progress
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 95. `nf version-matrix`" in cli_doc and "NF-VM-005" in cli_doc
    assert "nf version-matrix rebuild" in cli_doc and "--affected-only" in cli_doc
    plan_txt = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_txt and "NF-VM" in plan_txt and "test_v7_33_e2e.py" in plan_txt
    # help lists all subcommands; JSON show validates
    h = run_cli("version-matrix", "--help")
    assert h.returncode == 0
    for word in ("build", "list", "show", "impact", "rebuild", "verify"):
        assert word in h.stdout
    bh = run_cli("version-matrix", "build", "--help")
    assert bh.returncode == 0 and "--confirm" in bh.stdout and "SOURCE" in bh.stdout
    rh = run_cli("version-matrix", "rebuild", "--help")
    assert rh.returncode == 0 and "--affected-only" in rh.stdout and "--confirm" in rh.stdout
    out = _cli(FX_ROOT, "show", SRC_ID)
    _ok(out, "nf-version-matrix-show/1")
    # LF / no BOM for every new text file + edited docs
    new_files = [REPO / "app" / "cli" / "nf_app" / "version_matrix.py",
                 REPO / "app" / "cli" / "nf_app" / "commands" / "version_matrix_cmd.py",
                 REPO / "app" / "tests" / "test_v7_33_e2e.py",
                 REPO / "app" / "cli" / "nf_app" / "cli.py",
                 REPO / "app" / "schema" / "error_codes.json",
                 REPO / "app" / "docs" / "CLI.md", PLAN_DOC, FX_DIR / "examples.json"]
    new_files += sorted(VM_SCHEMA_DIR.glob("*.schema.json"))
    new_files += sorted(p for p in FX_DIR.rglob("*") if p.is_file())
    for p in new_files:
        raw = p.read_bytes()
        assert b"\r\n" not in raw, p
        assert not raw.startswith(b"\xef\xbb\xbf"), p
        raw.decode("utf-8")


# --------------------------------------------------------------------------- Q02
def test_q02_build_all_cells_cartesian_deterministic_grid_idempotent(tmp_path: Path) -> None:
    root = _copy_bare(tmp_path)
    snap = _tree_snapshot(root)
    _app_err(lambda: vm.build(root, SRC_ID), "NF-VM-004")
    assert not (root / "version-matrices").exists() and _tree_snapshot(root) == snap
    res = vm.build(root, SRC_ID, confirm=True)
    _schema("nf-version-matrix-build-result/1", res)
    assert res["action"] == "build" and res["mode"] == "build" and res["idempotent"] is False
    assert res["revision"] == 1 and res["previous_revision"] is None and res["previous_matrix_digest"] is None
    assert res["matrix_id"] == MID and res["path"] == "version-matrices/" + MID + ".json"
    assert res["matrix_digest"] == EXAMPLES["matrix_digest"]
    assert res["counts"] == {"total": 8, "done": 7, "failed": 1}
    assert res["recomputed"] == 8 and res["preserved"] == 0 and res["preserved_keys"] == []
    assert res["affected_keys"] == EXAMPLES["cell_keys"]
    assert res["failed_cells"] == [{"key": "expert|en|short", "code": "missing_translation",
                                    "message": 'unit(s) missing "en" text: u_glossary'}]
    assert res["result_digest"] == _seal_digest(res, "result_digest")
    m = _matrix_doc(root)
    _schema("nf-version-matrix/1", m)
    assert m["id"] == MID and m["revision"] == 1 and m["counts"] == {"total": 8, "done": 7, "failed": 1}
    assert m["source"] == {"id": SRC_ID, "digest": EXAMPLES["source_sha256"], "path": "matrix-sources/src_guide.json"}
    assert m["source_snapshot"] == {"units": _read_source(root)["units"]}
    assert m["dimensions"] == EXAMPLES["dimensions"]
    dims = m["dimensions"]
    expected_keys = [a + "|" + l + "|" + g for a in dims["audience"] for l in dims["language"] for g in dims["length"]]
    assert expected_keys == EXAMPLES["cell_keys"]
    assert [c["key"] for c in m["cells"]] == expected_keys
    assert {c["key"] for c in m["cells"]} == {a + "|" + l + "|" + g for a in dims["audience"] for l in dims["language"] for g in dims["length"]}
    assert all(c["audience"] in dims["audience"] and c["language"] in dims["language"] and c["length"] in dims["length"] for c in m["cells"])
    assert m["matrix_digest"] == EXAMPLES["matrix_digest"] == _seal_digest(m, "matrix_digest")
    # determinism: fresh root -> same stored bytes and result digest
    root2 = _copy_bare(tmp_path, "root2")
    res2 = vm.build(root2, SRC_ID, confirm=True)
    assert res2["matrix_digest"] == res["matrix_digest"] and res2["result_digest"] == res["result_digest"]
    assert (root / "version-matrices" / (MID + ".json")).read_bytes() == (root2 / "version-matrices" / (MID + ".json")).read_bytes()
    # idempotent re-build -> no write
    before = (root / "version-matrices" / (MID + ".json")).read_bytes()
    res3 = vm.build(root, SRC_ID, confirm=True)
    _schema("nf-version-matrix-build-result/1", res3)
    assert res3["idempotent"] is True and res3["recomputed"] == 0 and res3["preserved"] == 8
    assert res3["preserved_keys"] == EXAMPLES["cell_keys"] and res3["affected_keys"] == []
    assert res3["result_digest"] == EXAMPLES["build_result_digest"]
    assert (root / "version-matrices" / (MID + ".json")).read_bytes() == before
    # build from an explicit path under matrix-sources works and is idempotent
    res4 = vm.build(root, str(root / "matrix-sources" / "src_guide.json"), confirm=True)
    assert res4["idempotent"] is True and res4["matrix_digest"] == res["matrix_digest"]
    # show: grid at a glance (rows audience x length, cols language), failed cell included without raising
    s = vm.show(root, MID)
    _schema("nf-version-matrix-show/1", s)
    assert s["state"] == "current" and s["stale"] is False and s["stale_reasons"] == []
    assert len(s["grid"]["rows"]) == 4 and s["grid"]["columns"] == ["zh", "en"]
    assert [(r["audience"], r["length"]) for r in s["grid"]["rows"]] == [
        ("beginner", "short"), ("beginner", "full"), ("expert", "short"), ("expert", "full")]
    by = _cells(m)
    for row in s["grid"]["rows"]:
        assert [c["language"] for c in row["cells"]] == ["zh", "en"]
        for gc in row["cells"]:
            src_cell = by[gc["key"]]
            assert gc["key"] == row["audience"] + "|" + gc["language"] + "|" + row["length"]
            assert gc["status"] == src_cell["status"] and gc["cell_digest"] == src_cell["cell_digest"]
            assert gc["conditions"] == src_cell["conditions"]
            assert gc["source_unit_ids"] == src_cell["source_unit_ids"] == gc["depends_on"]
            if gc["status"] == "failed":
                assert gc["error"] == src_cell["error"]
            else:
                assert "error" not in gc
    assert s["show_digest"] == _seal_digest(s, "show_digest")


# --------------------------------------------------------------------------- Q03
def test_q03_conditions_rules_units_refs_and_cell_digests() -> None:
    src = _read_source(FX_ROOT)
    m = _matrix_doc(FX_ROOT)
    for c in m["cells"]:
        key = c["key"]
        assert key == c["audience"] + "|" + c["language"] + "|" + c["length"]
        assert len(c["conditions"]) == 3
        assert [x["dimension"] for x in c["conditions"]] == ["audience", "language", "length"]
        assert [x["value"] for x in c["conditions"]] == [c["audience"], c["language"], c["length"]]
        for cond in c["conditions"]:
            assert set(cond) == {"dimension", "value", "rule"}
            assert cond["rule"] == vm._rule(cond["dimension"], cond["value"])
            assert cond["value"] in cond["rule"]
        assert "audiences includes" in c["conditions"][0]["rule"]
        assert "verbatim" in c["conditions"][1]["rule"] and "no translation engine" in c["conditions"][1]["rule"]
        assert "lengths includes" in c["conditions"][2]["rule"]
        # selected units exactly by audience & length membership (source order)
        expected = [u["id"] for u in src["units"] if c["audience"] in u["audiences"] and c["length"] in u["lengths"]]
        assert expected == EXAMPLES["cell_units"][_ex_key(key)]
        assert c["source_unit_ids"] == expected and c["depends_on"] == expected
        assert c["cell_digest"] == EXAMPLES["cell_digests"][_ex_key(key)]
        assert c["cell_digest"] == digest({k: v for k, v in c.items() if k != "cell_digest"})
        # independent deterministic re-derivation equals stored cell
        assert vm._derive_cell(src["units"], src["dimensions"], c["audience"], c["language"], c["length"]) == c
    # spot checks: expert/short picks u_glossary; beginner/full excludes expert-only units
    by = _cells(m)
    assert by["expert|en|short"]["source_unit_ids"] == ["u_intro", "u_glossary"]
    assert by["beginner|en|full"]["source_unit_ids"] == ["u_intro", "u_steps"]
    assert by["expert|zh|full"]["source_unit_ids"] == ["u_intro", "u_deep"]
    # rule text differs per dimension/value (used conditions are explicit, not a generic label)
    assert vm._rule("length", "full") != vm._rule("length", "short")
    assert '"full"' in vm._rule("length", "full") and '"short"' in vm._rule("length", "short")
    assert vm._rule("audience", "beginner") != vm._rule("audience", "expert")
    assert "beginner" in vm._rule("audience", "beginner") and "expert" in vm._rule("audience", "expert")
    assert vm._rule("language", "zh") != vm._rule("language", "en")


# --------------------------------------------------------------------------- Q04
def test_q04_derivations_vary_by_audience_language_length() -> None:
    src = _read_source(FX_ROOT)
    m = _matrix_doc(FX_ROOT)
    by = _cells(m)
    intro, steps, deep, glossary = (_unit(src, "u_intro"), _unit(src, "u_steps"), _unit(src, "u_deep"), _unit(src, "u_glossary"))

    def text(uid: str, lang: str) -> str:
        return _unit(src, uid)["texts"][lang]

    assert by["beginner|zh|short"]["text"] == text("u_intro", "zh") + "\n" + text("u_steps", "zh")
    assert by["beginner|zh|full"]["text"] == text("u_intro", "zh") + "\n\n" + text("u_steps", "zh")
    assert by["beginner|en|short"]["text"] == text("u_intro", "en") + "\n" + text("u_steps", "en")
    assert by["beginner|en|full"]["text"] == text("u_intro", "en") + "\n\n" + text("u_steps", "en")
    assert by["expert|zh|short"]["text"] == text("u_intro", "zh") + "\n" + text("u_glossary", "zh")
    assert by["expert|zh|full"]["text"] == text("u_intro", "zh") + "\n\n" + text("u_deep", "zh")
    assert by["expert|en|full"]["text"] == text("u_intro", "en") + "\n\n" + text("u_deep", "en")
    # language changes text (selection of texts, exact source text, not machine translation)
    assert by["beginner|zh|short"]["text"] != by["beginner|en|short"]["text"]
    assert by["beginner|en|short"]["text"] == text("u_intro", "en") + "\n" + text("u_steps", "en")
    # audience changes selected units (same language+length)
    assert by["beginner|zh|full"]["text"] != by["expert|zh|full"]["text"]
    assert by["beginner|zh|full"]["source_unit_ids"] != by["expert|zh|full"]["source_unit_ids"]
    # length changes selection and/or join separator
    assert by["beginner|zh|short"]["text"] != by["beginner|zh|full"]["text"]
    assert by["expert|zh|short"]["source_unit_ids"] != by["expert|zh|full"]["source_unit_ids"]
    assert by["expert|zh|short"]["text"] != by["expert|zh|full"]["text"]
    # every done cell has non-empty text + deterministic summary; failed cell has neither
    texts = set()
    for c in m["cells"]:
        if c["status"] == "done":
            assert isinstance(c["text"], str) and c["text"].strip()
            assert c["summary"] == vm._summary(c["text"])
            assert c["summary"] and len(c["summary"]) <= 81 and "\n" not in c["summary"]
            assert "error" not in c and "warning" not in c
            texts.add(c["text"])
        else:
            assert "text" not in c and "summary" not in c and c["error"]["code"] == "missing_translation"
    assert len(texts) == 7, "all seven done cells should have distinct derived text"
    # summary truncation determinism
    long_text = "字" * 120
    assert vm._summary(long_text) == "字" * 80 + "…"
    assert vm._summary("a  b\nc") == "a b c"
    # no translation-engine claims: rule/docs state deterministic selection; no extra fields on cells
    assert set(m["cells"][0]) == {"key", "audience", "language", "length", "status", "source_unit_ids",
                                   "depends_on", "conditions", "cell_digest", "text", "summary"}
    assert set(m["cells"][6]) == {"key", "audience", "language", "length", "status", "source_unit_ids",
                                   "depends_on", "conditions", "cell_digest", "error"}


# --------------------------------------------------------------------------- Q05
def test_q05_one_cell_failure_isolation_missing_translation_unsupported_locale_no_units(tmp_path: Path) -> None:
    s = vm.show(FX_ROOT, MID)
    _schema("nf-version-matrix-show/1", s)
    m = s["matrix"]
    failed = [c for c in m["cells"] if c["status"] == "failed"]
    assert len(failed) == 1
    fc = failed[0]
    assert fc["key"] == "expert|en|short" and fc["audience"] == "expert" and fc["language"] == "en" and fc["length"] == "short"
    assert fc["error"] == {"code": "missing_translation", "message": 'unit(s) missing "en" text: u_glossary'}
    assert "u_glossary" in fc["error"]["message"] and "en" in fc["error"]["message"]
    assert set(fc) == {"key", "audience", "language", "length", "status", "source_unit_ids", "depends_on",
                       "conditions", "cell_digest", "error"}
    assert "text" not in fc and "summary" not in fc
    assert fc["source_unit_ids"] == fc["depends_on"] == ["u_intro", "u_glossary"]
    assert len(fc["conditions"]) == 3 and fc["cell_digest"] == digest({k: v for k, v in fc.items() if k != "cell_digest"})
    done = [c for c in m["cells"] if c["status"] == "done"]
    assert len(done) == 7 and all(c["text"] and c["summary"] and "error" not in c for c in done)
    assert m["counts"] == {"total": 8, "done": 7, "failed": 1}
    # grid shows the failed cell alongside done ones
    row = next(r for r in s["grid"]["rows"] if r["audience"] == "expert" and r["length"] == "short")
    gc = {c["language"]: c for c in row["cells"]}
    assert gc["en"]["status"] == "failed" and gc["en"]["error"] == fc["error"]
    assert gc["zh"]["status"] == "done" and "error" not in gc["zh"]
    # build does not throw; failure recorded only in that cell, counts done/failed
    root = _copy_bare(tmp_path)
    res = vm.build(root, SRC_ID, confirm=True)
    _schema("nf-version-matrix-build-result/1", res)
    assert res["counts"] == {"total": 8, "done": 7, "failed": 1}
    assert res["failed_cells"] == [{"key": "expert|en|short", "code": "missing_translation",
                                    "message": 'unit(s) missing "en" text: u_glossary'}]
    assert res["recomputed"] == 8 and res["preserved"] == 0
    assert _matrix_doc(root)["counts"] == {"total": 8, "done": 7, "failed": 1}
    # add an unsupported locale + an audience with no units: only those new cells fail; old done cells stay done
    def mutate(doc: dict) -> None:
        doc["dimensions"]["language"].append("ja")
        doc["dimensions"]["audience"].append("guest")
    _edit_source(root, mutate)
    res2 = vm.build(root, SRC_ID, confirm=True)
    assert res2["action"] == "build" and res2["revision"] == 2 and res2["mode"] == "full"
    m2 = _matrix_doc(root)
    _schema("nf-version-matrix/1", m2)
    assert m2["counts"] == {"total": 18, "done": 7, "failed": 11}
    by2 = _cells(m2)
    for k, c in by2.items():
        if c["audience"] == "guest":
            assert c["status"] == "failed" and c["error"]["code"] == "no_units"
            assert c["source_unit_ids"] == [] and c["depends_on"] == []
        elif c["language"] == "ja":
            assert c["status"] == "failed" and c["error"]["code"] == "unsupported_locale"
            assert "ja" in c["error"]["message"]
        elif k == "expert|en|short":
            assert c["status"] == "failed" and c["error"]["code"] == "missing_translation"
        else:
            assert c["status"] == "done" and c["text"] and "error" not in c
    assert by2["beginner|zh|short"]["text"] == _cells(m)["beginner|zh|short"]["text"]
    s2 = vm.show(root, MID)
    _schema("nf-version-matrix-show/1", s2)
    assert s2["state"] == "current" and len(s2["grid"]["columns"]) == 3 and len(s2["grid"]["rows"]) == 6
    assert vm.verify(root, MID)["verified"] is True
    v_all = vm.verify(root)
    assert v_all["counts"] == {"matrices": 1, "sources": 1, "cells": 18, "done": 7, "failed": 11, "stale": 0, "invalid": 0}


# --------------------------------------------------------------------------- Q06
def test_q06_source_change_impact_exact_old_new_digest_unaffected(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    old_m = _matrix_doc(root)
    old_by = _cells(old_m)
    src0 = _read_source(root)
    old_deep = digest(_unit(src0, "u_deep"))

    def mutate_deep(doc: dict) -> None:
        _unit(doc, "u_deep")["texts"]["zh"] = _unit(doc, "u_deep")["texts"]["zh"] + "（修订）"

    src1 = _edit_source(root, mutate_deep)
    new_deep = digest(_unit(src1, "u_deep"))
    assert new_deep != old_deep
    # impact is read-only
    snap = _tree_snapshot(root)
    imp = vm.impact(root, MID)
    _schema("nf-version-matrix-impact/1", imp)
    assert _tree_snapshot(root) == snap
    assert imp["stale"] is True and imp["source_changed"] is True and imp["dimensions_changed"] is False
    assert imp["changed_unit_ids"] == ["u_deep"]
    assert imp["changed_units"] == [{"id": "u_deep", "kind": "changed", "old_digest": old_deep, "new_digest": new_deep}]
    aff = {a["key"]: a for a in imp["affected"]}
    assert set(aff) == {"expert|zh|full", "expert|en|full"}
    zh_full, en_full = aff["expert|zh|full"], aff["expert|en|full"]
    assert zh_full["old_digest"] == EXAMPLES["cell_digests"][_ex_key("expert|zh|full")]
    assert zh_full["new_digest"] != zh_full["old_digest"]
    assert zh_full["old_status"] == "done" and zh_full["new_status"] == "done"
    assert zh_full["reasons"] == ["dependency_changed", "digest_changed"]
    assert zh_full["changed_unit_ids"] == ["u_deep"]
    # en cell depends on the changed unit but its text is unchanged -> affected, same digest
    assert en_full["old_digest"] == en_full["new_digest"] == EXAMPLES["cell_digests"][_ex_key("expert|en|full")]
    assert en_full["reasons"] == ["dependency_changed"]
    assert en_full["changed_unit_ids"] == ["u_deep"]
    assert set(imp["unaffected_keys"]) == set(EXAMPLES["cell_keys"]) - set(aff)
    for k in imp["unaffected_keys"]:
        assert k not in aff
    assert imp["counts"] == {"cells_before": 8, "cells_after": 8, "affected": 2, "unaffected": 6, "added": 0, "removed": 0}
    assert imp["old_source_digest"] == EXAMPLES["source_sha256"]
    src_path = root / "matrix-sources" / "src_guide.json"
    assert imp["current_source_digest"] == sha256_hex(src_path.read_bytes()) != imp["old_source_digest"]
    assert imp["impact_digest"] == _seal_digest(imp, "impact_digest")
    # show marks stale and carries the same impact
    s = vm.show(root, MID)
    _schema("nf-version-matrix-show/1", s)
    assert s["state"] == "stale" and s["stale"] is True and s["stale_reasons"] == ["source-digest-mismatch"]
    assert s["impact"]["counts"]["affected"] == 2 and s["matrix"] == old_m
    # adding a unit changes only cells that newly depend on it
    root2 = _copy_root(tmp_path, "root2")
    m2 = _matrix_doc(root2)

    def add_unit(doc: dict) -> None:
        doc["units"].append({"id": "u_extra", "audiences": ["beginner"], "lengths": ["short"],
                             "texts": {"zh": "速查：先看结论。", "en": "Quick check: read the summary first."}})
    _edit_source(root2, add_unit)
    imp2 = vm.impact(root2, MID)
    _schema("nf-version-matrix-impact/1", imp2)
    assert imp2["changed_unit_ids"] == ["u_extra"]
    assert imp2["changed_units"][0]["kind"] == "added" and imp2["changed_units"][0]["old_digest"] is None
    assert {a["key"] for a in imp2["affected"]} == {"beginner|zh|short", "beginner|en|short"}
    for a in imp2["affected"]:
        assert "dependency_changed" in a["reasons"] and "digest_changed" in a["reasons"]
        assert a["old_digest"] == EXAMPLES["cell_digests"][_ex_key(a["key"])] and a["new_digest"] != a["old_digest"]
        assert a["changed_unit_ids"] == ["u_extra"]
    assert set(imp2["unaffected_keys"]) == set(EXAMPLES["cell_keys"]) - {"beginner|zh|short", "beginner|en|short"}
    # adding a dimension value -> new cells are cell_added; existing 8 remain unaffected
    root3 = _copy_root(tmp_path, "root3")

    def add_lang(doc: dict) -> None:
        doc["dimensions"]["language"].append("ja")
    _edit_source(root3, add_lang)
    imp3 = vm.impact(root3, MID)
    _schema("nf-version-matrix-impact/1", imp3)
    assert imp3["dimensions_changed"] is True and imp3["changed_unit_ids"] == [] and imp3["changed_units"] == []
    assert imp3["added_keys"] == ["beginner|ja|short", "beginner|ja|full", "expert|ja|short", "expert|ja|full"]
    assert imp3["removed_keys"] == []
    assert {a["key"] for a in imp3["affected"]} == set(imp3["added_keys"])
    for a in imp3["affected"]:
        assert a["reasons"] == ["cell_added"] and a["old_digest"] is None and a["new_digest"] is not None
        assert a["old_status"] is None and a["new_status"] == "failed"
    assert set(imp3["unaffected_keys"]) == set(EXAMPLES["cell_keys"])
    assert imp3["counts"] == {"cells_before": 8, "cells_after": 12, "affected": 4, "unaffected": 8, "added": 4, "removed": 0}
    # removing a dimension value -> old cells are cell_removed
    root4 = _copy_root(tmp_path, "root4")

    def drop_en(doc: dict) -> None:
        doc["dimensions"]["language"] = ["zh"]
    _edit_source(root4, drop_en)
    imp4 = vm.impact(root4, MID)
    _schema("nf-version-matrix-impact/1", imp4)
    assert imp4["dimensions_changed"] is True and imp4["removed_keys"] == ["beginner|en|short", "beginner|en|full", "expert|en|short", "expert|en|full"]
    assert imp4["added_keys"] == []
    assert {a["key"] for a in imp4["affected"]} == set(imp4["removed_keys"])
    for a in imp4["affected"]:
        assert a["reasons"] == ["cell_removed"] and a["new_digest"] is None and a["new_status"] is None and a["old_digest"]
    assert set(imp4["unaffected_keys"]) == {"beginner|zh|short", "beginner|zh|full", "expert|zh|short", "expert|zh|full"}
    assert imp4["counts"]["cells_before"] == 8 and imp4["counts"]["cells_after"] == 4
    assert m2["matrix_digest"] == old_m["matrix_digest"]


# --------------------------------------------------------------------------- Q07
def test_q07_rebuild_affected_only_preserves_unaffected_and_updates_digest_history(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    old_m = _matrix_doc(root)
    old_by = _cells(old_m)
    _edit_source(root, lambda doc: _unit(doc, "u_deep")["texts"].__setitem__("zh", _unit(doc, "u_deep")["texts"]["zh"] + "（修订）"))
    imp = vm.impact(root, MID)
    affected_keys = [a["key"] for a in imp["affected"]]
    unaffected_keys = set(imp["unaffected_keys"])
    assert affected_keys == ["expert|zh|full", "expert|en|full"]
    # missing --confirm -> NF-VM-004 zero write
    before = _tree_snapshot(root)
    _app_err(lambda: vm.rebuild(root, MID, affected_only=True), "NF-VM-004")
    assert _tree_snapshot(root) == before
    res = vm.rebuild(root, MID, affected_only=True, confirm=True)
    _schema("nf-version-matrix-build-result/1", res)
    assert res["action"] == "rebuild" and res["mode"] == "affected-only" and res["idempotent"] is False
    assert res["revision"] == 2 and res["previous_revision"] == 1
    assert res["previous_matrix_digest"] == EXAMPLES["matrix_digest"]
    assert res["affected_keys"] == affected_keys
    assert res["recomputed"] == 2 and res["preserved"] == 6 and set(res["preserved_keys"]) == unaffected_keys
    assert res["matrix_id"] == MID and res["path"] == "version-matrices/" + MID + ".json"
    assert res["result_digest"] == _seal_digest(res, "result_digest")
    m1 = _matrix_doc(root)
    _schema("nf-version-matrix/1", m1)
    new_by = _cells(m1)
    src = _read_source(root)
    assert m1["revision"] == 2 and m1["mode"] == "affected-only" and m1["affected_keys"] == affected_keys
    assert m1["source"]["digest"] == sha256_hex((root / "matrix-sources" / "src_guide.json").read_bytes()) == imp["current_source_digest"]
    assert m1["source"]["digest"] != EXAMPLES["source_sha256"]
    assert m1["matrix_digest"] == res["matrix_digest"] != old_m["matrix_digest"]
    assert m1["source_snapshot"] == {"units": src["units"]} and m1["dimensions"] == old_m["dimensions"]
    assert m1["history"] == [{"revision": 1, "matrix_digest": EXAMPLES["matrix_digest"],
                              "source_digest": EXAMPLES["source_sha256"], "mode": "build",
                              "affected_keys": EXAMPLES["cell_keys"]}]
    assert m1["counts"] == {"total": 8, "done": 7, "failed": 1}
    # unaffected cells are preserved object-for-object and byte/digest-level
    for k in unaffected_keys:
        assert new_by[k] == old_by[k]
        assert new_by[k]["cell_digest"] == old_by[k]["cell_digest"] == EXAMPLES["cell_digests"][_ex_key(k)]
        assert json.dumps(new_by[k], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8") ==             json.dumps(old_by[k], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    # affected cells equal fresh derivation; zh/full text changed, en/full same content/digest but was recomputed
    fresh = {c["key"]: c for c in vm._fresh_cells(src["units"], src["dimensions"])[0]}
    for k in affected_keys:
        assert new_by[k] == fresh[k]
    assert new_by["expert|zh|full"]["text"].endswith("（修订）") and new_by["expert|zh|full"]["cell_digest"] != old_by["expert|zh|full"]["cell_digest"]
    assert new_by["expert|en|full"]["cell_digest"] == old_by["expert|en|full"]["cell_digest"]
    assert "expert|zh|full" not in res["preserved_keys"] and "expert|en|full" not in res["preserved_keys"]
    # after rebuild: impact empty, show current, verify passes
    imp2 = vm.impact(root, MID)
    _schema("nf-version-matrix-impact/1", imp2)
    assert imp2["affected"] == [] and imp2["unaffected_keys"] == EXAMPLES["cell_keys"] and imp2["stale"] is False
    assert imp2["source_changed"] is False and imp2["old_source_digest"] == imp2["current_source_digest"] == m1["source"]["digest"]
    s = vm.show(root, MID)
    assert s["state"] == "current" and s["stale"] is False and s["stale_reasons"] == []
    v = vm.verify(root, MID)
    _schema("nf-version-matrix-verify/1", v)
    assert v["items"] == [{"kind": "matrix", "id": MID, "digest": m1["matrix_digest"], "state": "current"}]
    assert v["counts"] == {"matrices": 1, "sources": 1, "cells": 8, "done": 7, "failed": 1, "stale": 0, "invalid": 0}
    # unchanged source -> rebuild is idempotent, no write, same revision/digest
    file_bytes = (root / "version-matrices" / (MID + ".json")).read_bytes()
    res_noop = vm.rebuild(root, MID, affected_only=True, confirm=True)
    _schema("nf-version-matrix-build-result/1", res_noop)
    assert res_noop["idempotent"] is True and res_noop["revision"] == 2 and res_noop["recomputed"] == 0
    assert res_noop["preserved"] == 8 and res_noop["matrix_digest"] == m1["matrix_digest"]
    assert (root / "version-matrices" / (MID + ".json")).read_bytes() == file_bytes
    # full rebuild (no --affected-only) after another source change recomputes all, appends history
    _edit_source(root, lambda doc: _unit(doc, "u_steps")["texts"].__setitem__("en", _unit(doc, "u_steps")["texts"]["en"] + " Then publish."))
    res_full = vm.rebuild(root, MID, confirm=True)
    _schema("nf-version-matrix-build-result/1", res_full)
    assert res_full["mode"] == "full" and res_full["revision"] == 3 and res_full["previous_revision"] == 2
    assert res_full["recomputed"] == 8 and res_full["preserved"] == 0 and res_full["preserved_keys"] == []
    m3 = _matrix_doc(root)
    _schema("nf-version-matrix/1", m3)
    assert m3["mode"] == "full" and len(m3["history"]) == 2 and m3["history"][1] == {
        "revision": 2, "matrix_digest": m1["matrix_digest"], "source_digest": m1["source"]["digest"],
        "mode": "affected-only", "affected_keys": affected_keys}
    assert m3["history"][0]["revision"] == 1
    assert vm.verify(root, MID)["verified"] is True



# --------------------------------------------------------------------------- Q08
def test_q08_failed_done_transitions_and_dimension_change_affected_only(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    # fix u_glossary -> expert|en|short goes failed -> done
    glossary_en = "Glossary: a matrix is the set of derived versions of one source content along its dimensions."
    _edit_source(root, lambda doc: _unit(doc, "u_glossary")["texts"].__setitem__("en", glossary_en))
    imp = vm.impact(root, MID)
    _schema("nf-version-matrix-impact/1", imp)
    assert imp["changed_unit_ids"] == ["u_glossary"]
    aff = {a["key"]: a for a in imp["affected"]}
    assert set(aff) == {"expert|zh|short", "expert|en|short"}
    assert aff["expert|zh|short"]["reasons"] == ["dependency_changed"]
    assert aff["expert|zh|short"]["old_digest"] == aff["expert|zh|short"]["new_digest"] == EXAMPLES["cell_digests"][_ex_key("expert|zh|short")]
    assert aff["expert|en|short"]["old_status"] == "failed" and aff["expert|en|short"]["new_status"] == "done"
    assert aff["expert|en|short"]["new_digest"] != aff["expert|en|short"]["old_digest"]
    assert "digest_changed" in aff["expert|en|short"]["reasons"]
    assert set(imp["unaffected_keys"]) == set(EXAMPLES["cell_keys"]) - set(aff)
    res = vm.rebuild(root, MID, affected_only=True, confirm=True)
    _schema("nf-version-matrix-build-result/1", res)
    assert res["affected_keys"] == ["expert|zh|short", "expert|en|short"]
    assert res["recomputed"] == 2 and res["preserved"] == 6
    m1 = _matrix_doc(root)
    _schema("nf-version-matrix/1", m1)
    assert m1["counts"] == {"total": 8, "done": 8, "failed": 0}
    by1 = _cells(m1)
    fixed = by1["expert|en|short"]
    assert fixed["status"] == "done" and "error" not in fixed and "text" in fixed and "summary" in fixed
    assert fixed["source_unit_ids"] == ["u_intro", "u_glossary"]
    assert fixed["text"] == _unit(_read_source(root), "u_intro")["texts"]["en"] + chr(10) + glossary_en
    assert fixed["cell_digest"] != EXAMPLES["cell_digests"][_ex_key("expert|en|short")]
    assert vm.verify(root, MID)["counts"]["failed"] == 0
    # break u_steps.en -> two beginner/en cells go done -> failed; zh cells only dependency_changed
    _edit_source(root, lambda doc: _unit(doc, "u_steps")["texts"].pop("en"))
    imp2 = vm.impact(root, MID)
    _schema("nf-version-matrix-impact/1", imp2)
    assert imp2["changed_unit_ids"] == ["u_steps"]
    aff2 = {a["key"]: a for a in imp2["affected"]}
    assert set(aff2) == {"beginner|zh|short", "beginner|zh|full", "beginner|en|short", "beginner|en|full"}
    for k in ("beginner|en|short", "beginner|en|full"):
        assert aff2[k]["old_status"] == "done" and aff2[k]["new_status"] == "failed"
        assert aff2[k]["new_digest"] != aff2[k]["old_digest"]
    for k in ("beginner|zh|short", "beginner|zh|full"):
        assert aff2[k]["old_digest"] == aff2[k]["new_digest"]
        assert aff2[k]["reasons"] == ["dependency_changed"]
        assert aff2[k]["new_status"] == "done"
    res2 = vm.rebuild(root, MID, affected_only=True, confirm=True)
    _schema("nf-version-matrix-build-result/1", res2)
    assert set(res2["affected_keys"]) == set(aff2) and res2["recomputed"] == 4 and res2["preserved"] == 4
    m2 = _matrix_doc(root)
    _schema("nf-version-matrix/1", m2)
    assert m2["counts"] == {"total": 8, "done": 6, "failed": 2}
    by2 = _cells(m2)
    for k in ("beginner|en|short", "beginner|en|full"):
        c = by2[k]
        assert c["status"] == "failed" and "text" not in c and "summary" not in c
        assert c["error"]["code"] == "missing_translation" and "u_steps" in c["error"]["message"]
        assert c["source_unit_ids"] == ["u_intro", "u_steps"]
    for k, c in by2.items():
        if k in ("beginner|en|short", "beginner|en|full"):
            continue
        assert c["status"] == "done" and c["text"] and "error" not in c
    v = vm.verify(root, MID)
    _schema("nf-version-matrix-verify/1", v)
    assert v["counts"] == {"matrices": 1, "sources": 1, "cells": 8, "done": 6, "failed": 2, "stale": 0, "invalid": 0}
    s = vm.show(root, MID)
    _schema("nf-version-matrix-show/1", s)
    row = next(r for r in s["grid"]["rows"] if r["audience"] == "beginner" and r["length"] == "short")
    gc = {c["language"]: c for c in row["cells"]}
    assert gc["en"]["status"] == "failed" and gc["en"]["error"]["code"] == "missing_translation"
    assert gc["zh"]["status"] == "done"
    # remove the en language dimension -> 4 removed cells; affected-only drops them, zh cells preserved
    _edit_source(root, lambda doc: doc["dimensions"].__setitem__("language", ["zh"]))
    imp3 = vm.impact(root, MID)
    _schema("nf-version-matrix-impact/1", imp3)
    assert imp3["removed_keys"] == ["beginner|en|short", "beginner|en|full", "expert|en|short", "expert|en|full"]
    assert set(imp3["unaffected_keys"]) == {"beginner|zh|short", "beginner|zh|full", "expert|zh|short", "expert|zh|full"}
    assert all(a["reasons"] == ["cell_removed"] for a in imp3["affected"])
    res3 = vm.rebuild(root, MID, affected_only=True, confirm=True)
    _schema("nf-version-matrix-build-result/1", res3)
    assert res3["recomputed"] == 4 and res3["preserved"] == 4 and set(res3["preserved_keys"]) == set(imp3["unaffected_keys"])
    m3 = _matrix_doc(root)
    _schema("nf-version-matrix/1", m3)
    assert m3["dimensions"]["language"] == ["zh"] and len(m3["cells"]) == 4
    assert m3["counts"] == {"total": 4, "done": 4, "failed": 0}
    assert m3["revision"] == 4 and len(m3["history"]) == 3
    by3 = _cells(m3)
    for k in imp3["unaffected_keys"]:
        assert by3[k] == by2[k]
    v3 = vm.verify(root, MID)
    assert v3["counts"]["cells"] == 4 and v3["counts"]["done"] == 4 and v3["counts"]["failed"] == 0
    assert vm.show(root, MID)["state"] == "current"


# --------------------------------------------------------------------------- Q09
def test_q09_stale_tamper_source_missing_and_fail_closed(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    orig_matrix_bytes = (root / "version-matrices" / (MID + ".json")).read_bytes()
    orig_src_bytes = (root / "matrix-sources" / "src_guide.json").read_bytes()

    def reset() -> None:
        (root / "matrix-sources" / "src_guide.json").write_bytes(orig_src_bytes)
        (root / "version-matrices" / (MID + ".json")).write_bytes(orig_matrix_bytes)

    # source change without rebuild -> stale (show reports, TARGET verify fails 005, full verify counts stale)
    _edit_source(root, lambda d: _unit(d, "u_intro")["texts"].__setitem__("zh", _unit(d, "u_intro")["texts"]["zh"] + "！"))
    s = vm.show(root, MID)
    _schema("nf-version-matrix-show/1", s)
    assert s["state"] == "stale" and s["stale"] is True and s["stale_reasons"] == ["source-digest-mismatch"]
    assert s["matrix"] == json.loads(orig_matrix_bytes.decode("utf-8"))
    _app_err(lambda: vm.verify(root, MID), "NF-VM-005")
    _app_err(lambda: vm.verify(root, SRC_ID), "NF-VM-005")
    v = vm.verify(root)
    _schema("nf-version-matrix-verify/1", v)
    assert v["counts"]["stale"] == 1 and v["items"] == [{"kind": "matrix", "id": MID, "digest": EXAMPLES["matrix_digest"], "state": "stale"}]
    assert v["counts"]["cells"] == 8 and v["counts"]["done"] == 7 and v["counts"]["failed"] == 1
    ls = vm.list_all(root)
    _schema("nf-version-matrix-list/1", ls)
    assert ls["matrices"][0]["state"] == "stale" and ls["matrices"][0]["stale_reasons"] == ["source-digest-mismatch"]
    assert ls["matrices"][0]["affected"] == 8 and ls["matrices"][0]["unaffected"] == 0
    reset()
    assert vm.show(root, MID)["state"] == "current"

    def tampered(mutate, *, reseal: bool = True, code: str = "NF-VM-003") -> None:
        reset()
        m = _matrix_doc(root)
        mutate(m)
        if reseal:
            _write_matrix(root, m)
        else:
            _write_json_lf(root / "version-matrices" / (MID + ".json"), m)
        _app_err(lambda: vm.show(root, MID), code)
        _app_err(lambda: vm.impact(root, MID), code)
        _app_err(lambda: vm.verify(root, MID), code)
        _app_err(lambda: vm.verify(root), code)
        ls1 = vm.list_all(root)
        assert ls1["counts"]["invalid"] == len(ls1["invalid"]) and len(ls1["invalid"]) >= 1
        assert ls1["matrices"] == [] and ls1["counts"]["matrices"] == 0

    tampered(lambda m: m["cells"][0].__setitem__("text", m["cells"][0]["text"] + "x"))
    tampered(lambda m: m["cells"][0].__setitem__("cell_digest", "0" * 64))
    tampered(lambda m: m.__setitem__("matrix_digest", "0" * 64), reseal=False)
    tampered(lambda m: m["counts"].__setitem__("done", 0))
    tampered(lambda m: m.__setitem__("extra", True), code="NF-VM-001")
    tampered(lambda m: m.pop("history"), code="NF-VM-001")
    tampered(lambda m: m["source_snapshot"]["units"][0]["texts"].__setitem__("zh", m["source_snapshot"]["units"][0]["texts"]["zh"] + "x"))

    def add_history(m: dict) -> None:
        m["history"].append({"revision": 1, "matrix_digest": EXAMPLES["matrix_digest"],
                             "source_digest": EXAMPLES["source_sha256"], "mode": "build",
                             "affected_keys": EXAMPLES["cell_keys"]})
    tampered(add_history)
    tampered(lambda m: m["cells"][0].__setitem__("key", "beginner|zh|full"))
    tampered(lambda m: m["cells"][0]["conditions"][0].__setitem__("rule", "changed rule"))
    # bad JSON archive -> 003
    reset()
    (root / "version-matrices" / (MID + ".json")).write_bytes(b"{not json")
    _app_err(lambda: vm.show(root, MID), "NF-VM-003")
    _app_err(lambda: vm.verify(root), "NF-VM-003")
    assert vm.list_all(root)["counts"]["invalid"] == 1
    # tampered source without re-signing doc_digest -> 003 everywhere
    reset()
    doc = json.loads(orig_src_bytes.decode("utf-8"))
    _unit(doc, "u_intro")["texts"]["zh"] += "x"
    _write_json_lf(root / "matrix-sources" / "src_guide.json", doc)
    _app_err(lambda: vm.show(root, MID), "NF-VM-003")
    _app_err(lambda: vm.impact(root, MID), "NF-VM-003")
    _app_err(lambda: vm.verify(root), "NF-VM-003")
    _app_err(lambda: vm.verify(root, MID), "NF-VM-003")
    # title-only change -> source bytes stale, but no cell depends on the title: affected=[], unaffected=8
    reset()
    _edit_source(root, lambda d: d.__setitem__("title", d["title"] + "·第二版"))
    imp = vm.impact(root, MID)
    _schema("nf-version-matrix-impact/1", imp)
    assert imp["stale"] is True and imp["source_changed"] is True
    assert imp["changed_units"] == [] and imp["changed_unit_ids"] == []
    assert imp["affected"] == [] and imp["unaffected_keys"] == EXAMPLES["cell_keys"]
    assert imp["counts"] == {"cells_before": 8, "cells_after": 8, "affected": 0, "unaffected": 8, "added": 0, "removed": 0}
    res = vm.rebuild(root, MID, affected_only=True, confirm=True)
    _schema("nf-version-matrix-build-result/1", res)
    assert res["affected_keys"] == [] and res["recomputed"] == 0 and res["preserved"] == 8
    assert res["revision"] == 2 and res["mode"] == "affected-only"
    m = _matrix_doc(root)
    _schema("nf-version-matrix/1", m)
    assert m["title"].endswith("·第二版") and m["revision"] == 2
    assert m["cells"] == json.loads(orig_matrix_bytes.decode("utf-8"))["cells"]
    assert m["matrix_digest"] != EXAMPLES["matrix_digest"]
    assert vm.show(root, MID)["state"] == "current"
    assert vm.verify(root, MID)["verified"] is True
    # source missing -> show stale (not error), TARGET verify 005, full verify counts stale, impact/rebuild 002
    reset()
    (root / "matrix-sources" / "src_guide.json").unlink()
    s = vm.show(root, MID)
    _schema("nf-version-matrix-show/1", s)
    assert s["state"] == "stale" and s["stale"] is True and s["stale_reasons"] == ["source-missing"]
    assert s["impact"] is None and s["matrix"]["id"] == MID
    _app_err(lambda: vm.verify(root, MID), "NF-VM-005")
    _app_err(lambda: vm.impact(root, MID), "NF-VM-002")
    _app_err(lambda: vm.rebuild(root, MID, confirm=True), "NF-VM-002")
    v = vm.verify(root)
    _schema("nf-version-matrix-verify/1", v)
    assert v["counts"]["stale"] == 1 and v["counts"]["sources"] == 0
    assert v["items"] == [{"kind": "matrix", "id": MID, "digest": EXAMPLES["matrix_digest"], "state": "stale"}]
    ls = vm.list_all(root)
    assert ls["matrices"][0]["state"] == "stale" and ls["matrices"][0]["stale_reasons"] == ["source-missing"]
    assert ls["matrices"][0]["affected"] is None and ls["matrices"][0]["unaffected"] is None
    reset()
    assert vm.verify(root, MID)["verified"] is True


# --------------------------------------------------------------------------- Q10
def test_q10_cli_end_to_end_human_json_errors_and_empty_root(tmp_path: Path) -> None:
    root = _copy_bare(tmp_path)
    snap = _tree_snapshot(root)
    e = _err(_cli(root, "build", SRC_ID), "NF-VM-004")
    assert e["exit"] == 1
    assert not (root / "version-matrices").exists() and _tree_snapshot(root) == snap
    res = _ok(_cli(root, "build", SRC_ID, "--confirm"), "nf-version-matrix-build-result/1")
    assert res["matrix_id"] == MID and res["counts"] == {"total": 8, "done": 7, "failed": 1} and res["recomputed"] == 8
    hb = _cli(root, "build", SRC_ID, "--confirm", human=True)
    assert hb.returncode == 0 and "version-matrix build ✓" in hb.stdout and "idempotent" in hb.stdout
    hs = _cli(root, "show", SRC_ID, human=True)
    assert hs.returncode == 0
    for token in ("version-matrix show", "state=current", "grid (rows=audience × length; cols=language)",
                  "beginner", "short", "expert", "failed:missing_translation",
                  "conditions=[audience=beginner; language=zh; length=short]",
                  "units=u_intro,u_steps", "digest=", "error=missing_translation: "):
        assert token in hs.stdout, (token, hs.stdout[:1200])
    grid_lines = [ln for ln in hs.stdout.splitlines() if ln.startswith("  beginner") or ln.startswith("  expert")]
    assert any("failed:missing_translation" in ln for ln in grid_lines)
    assert any(("done" in ln and "failed:missing_translation" not in ln) for ln in grid_lines)
    s1 = _ok(_cli(root, "show", MID), "nf-version-matrix-show/1")
    s2 = _ok(_cli(root, "show", "--matrix", MID), "nf-version-matrix-show/1")
    s3 = _ok(_cli(root, "show", "--matrix", SRC_ID), "nf-version-matrix-show/1")
    assert s1["show_digest"] == s2["show_digest"] == s3["show_digest"] == vm.show(root, MID)["show_digest"]
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and "current=1" in hl.stdout and "failed=1" in hl.stdout
    _ok(_cli(root, "list"), "nf-version-matrix-list/1")
    hi0 = _cli(root, "impact", MID, human=True)
    assert hi0.returncode == 0 and "affected=0" in hi0.stdout and "no affected cells" in hi0.stdout
    hv0 = _cli(root, "verify", human=True)
    assert hv0.returncode == 0 and "version-matrix verify ✓" in hv0.stdout and "stale=0" in hv0.stdout
    _ok(_cli(root, "verify"), "nf-version-matrix-verify/1")
    _ok(_cli(root, "verify", MID), "nf-version-matrix-verify/1")
    _ok(_cli(root, "verify", "--matrix", SRC_ID), "nf-version-matrix-verify/1")
    # edit source -> CLI shows stale; TARGET verify 005 exit 3; full verify ok with stale count; human impact
    _edit_source(root, lambda d: _unit(d, "u_deep")["texts"].__setitem__("zh", _unit(d, "u_deep")["texts"]["zh"] + "（CLI）"))
    st = _ok(_cli(root, "show", MID), "nf-version-matrix-show/1")
    assert st["state"] == "stale"
    e5 = _err(_cli(root, "verify", MID), "NF-VM-005")
    assert e5["exit"] == 3
    _err(_cli(root, "verify", SRC_ID), "NF-VM-005")
    hv = _cli(root, "verify", human=True)
    assert hv.returncode == 0 and "stale=1" in hv.stdout
    hi = _cli(root, "impact", MID, human=True)
    assert hi.returncode == 0 and "affected=2" in hi.stdout and "expert|zh|full" in hi.stdout
    assert "reasons=dependency_changed,digest_changed" in hi.stdout
    # rebuild CLI needs --confirm; affected-only recomputes only 2
    snap = _tree_snapshot(root)
    _err(_cli(root, "rebuild", MID, "--affected-only"), "NF-VM-004")
    assert _tree_snapshot(root) == snap
    rr = _ok(_cli(root, "rebuild", MID, "--affected-only", "--confirm"), "nf-version-matrix-build-result/1")
    assert rr["mode"] == "affected-only" and rr["revision"] == 2 and rr["recomputed"] == 2 and rr["preserved"] == 6
    _ok(_cli(root, "verify", MID), "nf-version-matrix-verify/1")
    hr = _cli(root, "rebuild", MID, "--confirm", human=True)
    assert hr.returncode == 0 and "idempotent" in hr.stdout
    # error codes via CLI
    _err(_cli(root, "show", "vmt_0000000000000000"), "NF-VM-002")
    _err(_cli(root, "impact", "vmt_0000000000000000"), "NF-VM-002")
    _err(_cli(root, "verify", "vmt_0000000000000000"), "NF-VM-002")
    _err(_cli(root, "rebuild", "vmt_0000000000000000", "--confirm"), "NF-VM-002")
    _err(_cli(root, "show", "not-a-target"), "NF-VM-001")
    _err(_cli(root, "impact", MID, "--matrix", "src_other"), "NF-VM-001")
    _err(_cli(root, "build", "src_missing", "--confirm"), "NF-VM-002")
    # empty root: list/verify empty, zero write, no dirs created
    empty = tmp_path / "empty"
    empty.mkdir()
    snap0 = _tree_snapshot(empty)
    lb = _ok(_cli(empty, "list"), "nf-version-matrix-list/1")
    assert lb["matrices"] == [] and lb["invalid"] == [] and lb["counts"] == {"matrices": 0, "current": 0, "stale": 0, "invalid": 0}
    vb = _ok(_cli(empty, "verify"), "nf-version-matrix-verify/1")
    assert vb["counts"] == {"matrices": 0, "sources": 0, "cells": 0, "done": 0, "failed": 0, "stale": 0, "invalid": 0}
    assert vb["items"] == []
    _err(_cli(empty, "show", MID), "NF-VM-002")
    assert _tree_snapshot(empty) == snap0 and list(empty.iterdir()) == []
    # NFSTUDIO_HOME default root (no --root)
    env = {"NFSTUDIO_HOME": str(root)}
    envres = _ok(run_cli("--json", "version-matrix", "list", env=env), "nf-version-matrix-list/1")
    assert envres["matrices"][0]["matrix_id"] == MID
    _ok(run_cli("--json", "version-matrix", "show", SRC_ID, env=env), "nf-version-matrix-show/1")
    # tamper matrix → CLI 003 exit 3; list still answers (invalid)
    m = _matrix_doc(root)
    m["cells"][0]["text"] += "!"
    _write_matrix(root, m)
    e3 = _err(_cli(root, "show", MID), "NF-VM-003")
    assert e3["exit"] == 3
    lres = _ok(_cli(root, "list"), "nf-version-matrix-list/1")
    assert lres["counts"]["invalid"] == 1 and lres["matrices"] == []
    _err(_cli(root, "verify"), "NF-VM-003")


# --------------------------------------------------------------------------- Q11
def test_q11_invalid_source_dimensions_inputs_and_targets_zero_write(tmp_path: Path) -> None:
    def bad(name: str, mutate, code: str = "NF-VM-001", *, resign: bool = True) -> AppError:
        root = _copy_bare(tmp_path, name)
        doc = _read_source(root)
        out = mutate(copy.deepcopy(doc))
        if isinstance(out, dict):
            doc = out
        _write_source(root, doc, resign=resign, src_id=SRC_ID)
        e = _app_err(lambda: vm.build(root, SRC_ID, confirm=True), code)
        assert not (root / "version-matrices").exists(), name
        assert e.message and e.fix
        return e

    bad("extra_top", lambda d: (d.update({"extra": 1}), d)[1])
    bad("wrong_schema", lambda d: (d.update({"schema": "nf-version-matrix/1"}), d)[1])
    bad("bad_id", lambda d: (d.update({"id": "BAD"}), d)[1])
    bad("empty_title", lambda d: (d.update({"title": "   "}), d)[1])
    bad("missing_dim", lambda d: (d["dimensions"].pop("length"), d)[1])
    bad("extra_dim", lambda d: (d["dimensions"].update({"genre": ["x"]}), d)[1])
    bad("empty_audience", lambda d: (d["dimensions"].update({"audience": []}), d)[1])
    bad("dup_lang", lambda d: (d["dimensions"]["language"].append("zh"), d)[1])
    bad("bad_lang_tag", lambda d: (d["dimensions"]["language"].append("zh_CN"), d)[1])
    bad("bad_audience_value", lambda d: (d["dimensions"]["audience"].append("Expert"), d)[1])
    bad("dims_not_list", lambda d: (d["dimensions"].update({"length": "short"}), d)[1])
    bad("unit_extra", lambda d: (d["units"][0].update({"extra": "x"}), d)[1])
    bad("unit_bad_id", lambda d: (d["units"][0].update({"id": "bad"}), d)[1])
    bad("unit_dup_id", lambda d: (d["units"][1].update({"id": "u_intro"}), d)[1])
    bad("unit_unknown_aud", lambda d: (d["units"][0].update({"audiences": ["teen"]}), d)[1])
    bad("unit_unknown_len", lambda d: (d["units"][0].update({"lengths": ["tiny"]}), d)[1])
    bad("unit_empty_aud", lambda d: (d["units"][0].update({"audiences": []}), d)[1])
    bad("unit_dup_len", lambda d: (d["units"][0].update({"lengths": ["short", "short"]}), d)[1])
    bad("unit_empty_texts", lambda d: (d["units"][0].update({"texts": {}}), d)[1])
    bad("unit_empty_text", lambda d: (d["units"][0]["texts"].update({"zh": ""}), d)[1])
    bad("unit_text_blank", lambda d: (d["units"][0]["texts"].update({"zh": "   "}), d)[1])
    bad("unit_bad_text_lang", lambda d: (d["units"][0]["texts"].update({"zh_CN": "x"}), d)[1])
    bad("unit_text_too_long", lambda d: (d["units"][0]["texts"].update({"zh": "字" * 4001}), d)[1])
    bad("too_many_units", lambda d: (d["units"].extend({"id": "u_x%03d" % i, "audiences": ["beginner"],
                                                        "lengths": ["short"], "texts": {"zh": "x"}} for i in range(201)), d)[1])
    bad("bad_doc_digest_format", lambda d: (d.update({"doc_digest": "abc"}), d)[1], resign=False)
    bad("doc_digest_mismatch", lambda d: (d["units"][0]["texts"].update({"zh": "changed without re-sign"}), d)[1],
        "NF-VM-003", resign=False)
    # bad JSON source
    root = _copy_bare(tmp_path, "bad_json")
    (root / "matrix-sources" / "src_guide.json").write_bytes(b"{not json")
    _app_err(lambda: vm.build(root, SRC_ID, confirm=True), "NF-VM-003")
    assert not (root / "version-matrices").exists()
    # source outside matrix-sources/ rejected; missing source ids/paths -> 002; empty ref -> 001
    root = _copy_bare(tmp_path, "paths")
    outside = tmp_path / "outside.json"
    outside.write_bytes((root / "matrix-sources" / "src_guide.json").read_bytes())
    _app_err(lambda: vm.build(root, str(outside), confirm=True), "NF-VM-001")
    _app_err(lambda: vm.build(root, "src_nope", confirm=True), "NF-VM-002")
    _app_err(lambda: vm.build(root, str(tmp_path / "nope.json"), confirm=True), "NF-VM-002")
    _app_err(lambda: vm.build(root, "", confirm=True), "NF-VM-001")
    # filename must equal id.json
    doc = _read_source(root)
    _write_json_lf(root / "matrix-sources" / "src_other.json", doc)
    _app_err(lambda: vm.build(root, "matrix-sources/src_other.json", confirm=True), "NF-VM-001")
    (root / "matrix-sources" / "src_other.json").unlink()
    assert not (root / "version-matrices").exists()
    # targets: no matrix built yet -> 002; bad target/both args -> 001
    _app_err(lambda: vm.show(root, SRC_ID), "NF-VM-002")
    _app_err(lambda: vm.impact(root, MID), "NF-VM-002")
    _app_err(lambda: vm.rebuild(root, MID, confirm=True), "NF-VM-002")
    _app_err(lambda: vm.verify(root, MID), "NF-VM-002")
    _app_err(lambda: vm.show(root, None), "NF-VM-001")
    _app_err(lambda: vm.show(root, "foo"), "NF-VM-001")
    _app_err(lambda: vm.show(root, MID, matrix="src_other"), "NF-VM-001")
    _app_err(lambda: vm.verify(root, "foo"), "NF-VM-001")
    # CLI exit code for an invalid source shape
    croot = _copy_bare(tmp_path, "cli_bad")
    cdoc = _read_source(croot)
    cdoc["dimensions"]["audience"] = []
    _write_source(croot, cdoc)
    _err(_cli(croot, "build", SRC_ID, "--confirm"), "NF-VM-001")
    assert not (croot / "version-matrices").exists()


# --------------------------------------------------------------------------- Q12
def test_q12_verify_scopes_multiple_matrices_list_states_invalid_digests(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    second = copy.deepcopy(_read_source(root))
    second["id"] = OTHER_ID
    second["title"] = "星桥速查（版本矩阵）"
    _write_source(root, second, src_id=OTHER_ID)
    res2 = vm.build(root, OTHER_ID, confirm=True)
    _schema("nf-version-matrix-build-result/1", res2)
    mid2 = res2["matrix_id"]
    assert mid2 == vm._matrix_id(OTHER_ID) and mid2 != MID and res2["revision"] == 1
    assert res2["matrix_digest"] != EXAMPLES["matrix_digest"]
    v = vm.verify(root)
    _schema("nf-version-matrix-verify/1", v)
    assert v["scope"] == {"kind": "all", "target": None}
    assert v["counts"] == {"matrices": 2, "sources": 2, "cells": 16, "done": 14, "failed": 2, "stale": 0, "invalid": 0}
    assert len(v["items"]) == 2 and {it["id"] for it in v["items"]} == {MID, mid2}
    assert {it["digest"] for it in v["items"]} == {EXAMPLES["matrix_digest"], res2["matrix_digest"]}
    assert all(it["kind"] == "matrix" and it["state"] == "current" for it in v["items"])
    assert v["verify_digest"] == _seal_digest(v, "verify_digest")
    vt = vm.verify(root, OTHER_ID)
    _schema("nf-version-matrix-verify/1", vt)
    assert vt["scope"] == {"kind": "matrix", "target": mid2}
    assert vt["counts"] == {"matrices": 1, "sources": 1, "cells": 8, "done": 7, "failed": 1, "stale": 0, "invalid": 0}
    assert vt["items"] == [{"kind": "matrix", "id": mid2, "digest": res2["matrix_digest"], "state": "current"}]
    assert vm.verify(root, matrix=SRC_ID)["verify_digest"] == vm.verify(root, MID)["verify_digest"]
    assert vm.verify(root, MID)["verified"] is True
    # modify only the second source -> only its matrix is stale
    _edit_source(root, lambda d: _unit(d, "u_intro")["texts"].__setitem__("en", _unit(d, "u_intro")["texts"]["en"] + "!"), src_id=OTHER_ID)
    v2 = vm.verify(root)
    _schema("nf-version-matrix-verify/1", v2)
    assert v2["counts"]["stale"] == 1 and v2["counts"]["matrices"] == 2 and v2["counts"]["sources"] == 2
    states = {it["id"]: it["state"] for it in v2["items"]}
    assert states == {MID: "current", mid2: "stale"}
    _app_err(lambda: vm.verify(root, OTHER_ID), "NF-VM-005")
    assert vm.verify(root, SRC_ID)["verified"] is True
    ls = vm.list_all(root)
    _schema("nf-version-matrix-list/1", ls)
    assert ls["counts"] == {"matrices": 2, "current": 1, "stale": 1, "invalid": 0}
    byid = {x["matrix_id"]: x for x in ls["matrices"]}
    assert byid[MID]["state"] == "current" and byid[MID]["affected"] == 0
    assert byid[mid2]["state"] == "stale" and byid[mid2]["stale_reasons"] == ["source-digest-mismatch"]
    assert byid[mid2]["affected"] == 8 and byid[mid2]["unaffected"] == 0
    assert byid[MID]["matrix_digest"] == EXAMPLES["matrix_digest"]
    # rebuild affected-only only the second -> all current
    rb = vm.rebuild(root, OTHER_ID, affected_only=True, confirm=True)
    _schema("nf-version-matrix-build-result/1", rb)
    assert rb["matrix_id"] == mid2 and rb["mode"] == "affected-only" and rb["recomputed"] == 8 and rb["preserved"] == 0
    assert rb["revision"] == 2 and rb["previous_revision"] == 1
    assert _matrix_doc(root, MID) == json.loads((FX_ROOT / "version-matrices" / (MID + ".json")).read_text(encoding="utf-8"))
    v3 = vm.verify(root)
    assert v3["counts"]["stale"] == 0 and v3["counts"]["matrices"] == 2
    assert all(it["state"] == "current" for it in v3["items"])
    # tamper second matrix -> verify all/target 003, list has it invalid only
    mid2_path = root / "version-matrices" / (mid2 + ".json")
    good_mid2 = mid2_path.read_bytes()
    mm = _matrix_doc(root, mid2)
    mm["cells"][0]["text"] += "!"
    _write_matrix(root, mm, mid=mid2)
    _app_err(lambda: vm.verify(root), "NF-VM-003")
    _app_err(lambda: vm.verify(root, mid2), "NF-VM-003")
    ls = vm.list_all(root)
    _schema("nf-version-matrix-list/1", ls)
    assert len(ls["invalid"]) == 1 and ls["invalid"][0]["kind"] == "matrix"
    assert ls["invalid"][0]["file"] == "version-matrices/" + mid2 + ".json"
    assert ls["counts"] == {"matrices": 1, "current": 1, "stale": 0, "invalid": 1}
    assert [x["matrix_id"] for x in ls["matrices"]] == [MID]
    mid2_path.write_bytes(good_mid2)
    # junk file in version-matrices -> invalid, verify all still fail-closed
    junk = root / "version-matrices" / "junk.json"
    junk.write_bytes(b"{}\n")
    ls = vm.list_all(root)
    _schema("nf-version-matrix-list/1", ls)
    assert ls["counts"]["invalid"] == 1 and ls["invalid"][0]["file"] == "version-matrices/junk.json"
    assert ls["matrices"] and len(ls["matrices"]) == 2
    _app_err(lambda: vm.verify(root), "NF-VM-001")
    junk.unlink()
    # tampered source (no re-sign) -> list invalid kind source, matrix omitted, verify all 003
    srcp = root / "matrix-sources" / "src_guide.json"
    good_src = srcp.read_bytes()
    sdoc = json.loads(good_src.decode("utf-8"))
    _unit(sdoc, "u_intro")["texts"]["zh"] += "!"
    _write_json_lf(srcp, sdoc)
    _app_err(lambda: vm.verify(root), "NF-VM-003")
    ls = vm.list_all(root)
    _schema("nf-version-matrix-list/1", ls)
    assert any(i["kind"] == "source" and i["file"] == "matrix-sources/src_guide.json" for i in ls["invalid"])
    assert all(x["matrix_id"] != MID for x in ls["matrices"])
    assert any(x["matrix_id"] == mid2 for x in ls["matrices"])
    assert ls["counts"]["invalid"] == 1
    srcp.write_bytes(good_src)
    ls = vm.list_all(root)
    assert ls["list_digest"] == _seal_digest(ls, "list_digest")
    assert ls["counts"] == {"matrices": 2, "current": 2, "stale": 0, "invalid": 0}
    # show of second uses its own dimensions/grid
    s = vm.show(root, mid2)
    _schema("nf-version-matrix-show/1", s)
    assert s["state"] == "current" and s["matrix"]["title"] == "星桥速查（版本矩阵）" and s["grid"]["columns"] == ["zh", "en"]


# --------------------------------------------------------------------------- Q13
def test_q13_unit_add_remove_reorder_dependencies_and_conditions(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    m0 = _matrix_doc(root)
    old_by = _cells(m0)
    nl = chr(10)
    # reorder units (u_steps before u_intro): per-unit digests unchanged, derived order/text changes for cells using both
    _edit_source(root, lambda d: d["units"].__setitem__(slice(0, 2), list(reversed(d["units"][:2]))))
    imp = vm.impact(root, MID)
    _schema("nf-version-matrix-impact/1", imp)
    assert imp["changed_units"] == [] and imp["changed_unit_ids"] == []
    assert imp["source_changed"] is True
    assert {a["key"] for a in imp["affected"]} == {"beginner|zh|short", "beginner|zh|full", "beginner|en|short", "beginner|en|full"}
    for a in imp["affected"]:
        assert a["reasons"] == ["digest_changed"] and a["changed_unit_ids"] == []
    assert set(imp["unaffected_keys"]) == {"expert|zh|short", "expert|zh|full", "expert|en|short", "expert|en|full"}
    res = vm.rebuild(root, MID, affected_only=True, confirm=True)
    _schema("nf-version-matrix-build-result/1", res)
    assert res["affected_keys"] == ["beginner|zh|short", "beginner|zh|full", "beginner|en|short", "beginner|en|full"]
    assert res["recomputed"] == 4 and res["preserved"] == 4
    m1 = _matrix_doc(root)
    _schema("nf-version-matrix/1", m1)
    by1 = _cells(m1)
    src1 = _read_source(root)
    assert by1["beginner|zh|short"]["text"] == _unit(src1, "u_steps")["texts"]["zh"] + nl + _unit(src1, "u_intro")["texts"]["zh"]
    for k in imp["unaffected_keys"]:
        assert by1[k] == old_by[k]
    assert vm.verify(root, MID)["verified"] is True
    # remove u_steps: removed unit, beginner cells lose a dependency and their text/digest changes
    _edit_source(root, lambda d: d["units"].remove(_unit(d, "u_steps")))
    imp2 = vm.impact(root, MID)
    _schema("nf-version-matrix-impact/1", imp2)
    assert imp2["changed_unit_ids"] == ["u_steps"]
    assert imp2["changed_units"] == [{"id": "u_steps", "kind": "removed", "old_digest": digest(_unit(src1, "u_steps")), "new_digest": None}]
    aff2 = {a["key"]: a for a in imp2["affected"]}
    assert set(aff2) == {"beginner|zh|short", "beginner|zh|full", "beginner|en|short", "beginner|en|full"}
    for a in aff2.values():
        assert "dependency_changed" in a["reasons"] and "u_steps" in a["changed_unit_ids"]
    assert aff2["beginner|zh|short"]["old_digest"] == by1["beginner|zh|short"]["cell_digest"]
    assert aff2["beginner|zh|short"]["new_digest"] != aff2["beginner|zh|short"]["old_digest"]
    res2 = vm.rebuild(root, MID, affected_only=True, confirm=True)
    _schema("nf-version-matrix-build-result/1", res2)
    assert res2["recomputed"] == 4 and res2["preserved"] == 4
    m2 = _matrix_doc(root)
    _schema("nf-version-matrix/1", m2)
    by2 = _cells(m2)
    src2 = _read_source(root)
    assert by2["beginner|zh|short"]["source_unit_ids"] == ["u_intro"]
    assert by2["beginner|zh|short"]["text"] == _unit(src2, "u_intro")["texts"]["zh"]
    assert by2["beginner|en|full"]["text"] == _unit(src2, "u_intro")["texts"]["en"]
    assert by2["expert|zh|full"] == by1["expert|zh|full"] and by2["expert|zh|full"]["source_unit_ids"] == ["u_intro", "u_deep"]
    assert vm.verify(root, MID)["verified"] is True
    # add a new unit for beginner/short only -> two cells change (conditions stay coordinates, deps gain u_promo)
    def add_promo(d: dict) -> None:
        d["units"].append({"id": "u_promo", "audiences": ["beginner"], "lengths": ["short"],
                           "texts": {"zh": "限时提示：先备份再升级。", "en": "Tip: back up before upgrading."}})
    _edit_source(root, add_promo)
    imp3 = vm.impact(root, MID)
    _schema("nf-version-matrix-impact/1", imp3)
    assert imp3["changed_unit_ids"] == ["u_promo"]
    assert imp3["changed_units"][0]["kind"] == "added" and imp3["changed_units"][0]["old_digest"] is None
    assert {a["key"] for a in imp3["affected"]} == {"beginner|zh|short", "beginner|en|short"}
    for a in imp3["affected"]:
        assert a["changed_unit_ids"] == ["u_promo"] and "dependency_changed" in a["reasons"] and "digest_changed" in a["reasons"]
        assert "conditions_changed" not in a["reasons"]
    res3 = vm.rebuild(root, MID, affected_only=True, confirm=True)
    _schema("nf-version-matrix-build-result/1", res3)
    assert res3["recomputed"] == 2 and res3["preserved"] == 6
    m3 = _matrix_doc(root)
    _schema("nf-version-matrix/1", m3)
    by3 = _cells(m3)
    src3 = _read_source(root)
    assert by3["beginner|zh|short"]["source_unit_ids"] == by3["beginner|zh|short"]["depends_on"] == ["u_intro", "u_promo"]
    assert by3["beginner|zh|short"]["text"] == _unit(src3, "u_intro")["texts"]["zh"] + nl + _unit(src3, "u_promo")["texts"]["zh"]
    assert [c["value"] for c in by3["beginner|zh|short"]["conditions"]] == ["beginner", "zh", "short"]
    assert [c["dimension"] for c in by3["beginner|zh|short"]["conditions"]] == ["audience", "language", "length"]
    assert by3["beginner|zh|full"] == by2["beginner|zh|full"]
    assert by3["expert|zh|full"] == by2["expert|zh|full"]
    v = vm.verify(root, MID)
    _schema("nf-version-matrix-verify/1", v)
    assert v["counts"]["done"] == 7 and v["counts"]["failed"] == 1 and v["counts"]["cells"] == 8
    s = vm.show(root, MID)
    _schema("nf-version-matrix-show/1", s)
    row = next(r for r in s["grid"]["rows"] if r["audience"] == "beginner" and r["length"] == "short")
    gc = {c["language"]: c for c in row["cells"]}["zh"]
    assert gc["depends_on"] == ["u_intro", "u_promo"] and gc["source_unit_ids"] == ["u_intro", "u_promo"]
    assert [c["value"] for c in gc["conditions"]] == ["beginner", "zh", "short"]
    assert gc["status"] == "done"


# --------------------------------------------------------------------------- Q14
def test_q14_performance_regression_and_new_text_lf(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    CRLF = bytes([13, 10])
    BOM = bytes([239, 187, 191])
    root = tmp_path / "perfroot"
    (root / "matrix-sources").mkdir(parents=True)
    audiences = ["aud_a", "aud_b", "aud_c", "aud_d"]
    langs = ["zh", "en", "ja"]
    lengths = ["short", "medium", "full"]
    units = []
    for i in range(120):
        uid = "u_%03d" % i
        auds = [audiences[i % 4], audiences[(i + 1) % 4]]
        lens = [lengths[i % 3], lengths[(i + 1) % 3]]
        texts = {lang: (lang + " unit %03d " % i) * 3 for lang in langs}
        units.append({"id": uid, "audiences": auds, "lengths": lens, "texts": texts})
    doc = {"schema": "nf-matrix-source/1", "id": "src_perf", "title": "性能矩阵源",
           "dimensions": {"audience": audiences, "language": langs, "length": lengths},
           "units": units, "doc_digest": ""}
    doc["doc_digest"] = vm._source_digest(doc)
    _write_json_lf(root / "matrix-sources" / "src_perf.json", doc)
    t0 = time.perf_counter()
    res = vm.build(root, "src_perf", confirm=True)
    t_build = time.perf_counter() - t0
    _schema("nf-version-matrix-build-result/1", res)
    assert res["counts"] == {"total": 36, "done": 36, "failed": 0} and res["recomputed"] == 36
    mid = res["matrix_id"]
    t0 = time.perf_counter()
    s = vm.show(root, mid)
    t_show = time.perf_counter() - t0
    _schema("nf-version-matrix-show/1", s)
    assert s["state"] == "current" and len(s["grid"]["rows"]) == 12 and s["grid"]["columns"] == langs
    assert s["show_digest"] == _seal_digest(s, "show_digest")
    doc2 = _read_source(root, "src_perf")
    doc2["units"][0]["texts"]["zh"] += "（改）"
    _write_source(root, doc2, src_id="src_perf")
    t0 = time.perf_counter()
    imp = vm.impact(root, mid)
    t_impact = time.perf_counter() - t0
    _schema("nf-version-matrix-impact/1", imp)
    assert imp["changed_unit_ids"] == ["u_000"]
    assert imp["counts"]["affected"] == 12 and imp["counts"]["unaffected"] == 24
    assert imp["stale"] is True
    t0 = time.perf_counter()
    rr = vm.rebuild(root, mid, affected_only=True, confirm=True)
    t_rebuild = time.perf_counter() - t0
    _schema("nf-version-matrix-build-result/1", rr)
    assert rr["recomputed"] == 12 and rr["preserved"] == 24 and rr["mode"] == "affected-only" and rr["revision"] == 2
    t0 = time.perf_counter()
    v = vm.verify(root)
    t_verify = time.perf_counter() - t0
    _schema("nf-version-matrix-verify/1", v)
    assert v["counts"]["matrices"] == 1 and v["counts"]["cells"] == 36 and v["counts"]["stale"] == 0
    perf_results.append(perf_gate.check_samples("v7_33_e2e.t_build.max", budget_ms=10000.0, metric="max", samples_ms=[(t_build) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_33_e2e.t_show.max", budget_ms=5000.0, metric="max", samples_ms=[(t_show) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_33_e2e.t_impact.max", budget_ms=5000.0, metric="max", samples_ms=[(t_impact) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_33_e2e.t_rebuild.max", budget_ms=10000.0, metric="max", samples_ms=[(t_rebuild) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_33_e2e.t_verify.max", budget_ms=10000.0, metric="max", samples_ms=[(t_verify) * 1000.0], environment=_perf_env))
    # determinism on a fresh root
    root2 = tmp_path / "perfroot2"
    (root2 / "matrix-sources").mkdir(parents=True)
    _write_json_lf(root2 / "matrix-sources" / "src_perf.json", doc)
    r2 = vm.build(root2, "src_perf", confirm=True)
    assert r2["matrix_digest"] == res["matrix_digest"] and r2["result_digest"] == res["result_digest"]
    m2 = _matrix_doc(root2, mid)
    _schema("nf-version-matrix/1", m2)
    assert m2["revision"] == 1 and m2["cells"] == vm._fresh_cells(doc["units"], doc["dimensions"])[0]
    # regression: previous commands still parse; error registry retains prior + new codes
    for cmd in ("version-matrix", "fact-conflict", "duplicate", "outline", "term-change", "recipe-change-impact", "shared-block"):
        h = run_cli(cmd, "--help")
        assert h.returncode == 0 and "usage:" in h.stdout.lower(), (cmd, h.stderr[:300])
    for code in ("NF-DUP-001", "NF-DUP-005", "NF-OL-005", "NF-TCP-005", "NF-FCT-001", "NF-FCT-005",
                 "NF-VM-001", "NF-VM-002", "NF-VM-003", "NF-VM-004", "NF-VM-005"):
        assert code in CODES and CODES[code]["exit"] in (1, 2, 3)
    # LF / no BOM without any post-hoc conversion for every new/modified text file
    files = [REPO / "app" / "cli" / "nf_app" / "version_matrix.py",
             REPO / "app" / "cli" / "nf_app" / "commands" / "version_matrix_cmd.py",
             REPO / "app" / "tests" / "test_v7_33_e2e.py",
             REPO / "app" / "cli" / "nf_app" / "cli.py",
             REPO / "app" / "schema" / "error_codes.json",
             REPO / "app" / "docs" / "CLI.md", PLAN_DOC]
    for p in files:
        raw = p.read_bytes()
        assert CRLF not in raw and not raw.startswith(BOM), p
        raw.decode("utf-8")
    for d in (VM_SCHEMA_DIR, FX_DIR):
        for p in sorted(d.rglob("*")):
            if p.is_file():
                raw = p.read_bytes()
                assert CRLF not in raw and not raw.startswith(BOM), p
                raw.decode("utf-8")
    perf_gate.enforce(perf_results)
