"""V7-38 多语言同源版本 e2e（14 道）。

S1 closed schema/fixtures/examples/errors/docs；S2 源 segment 结构 ↔ 译文同构对齐（missing/extra/duplicate/order/parent/kind 定位）；
S3 TM 精确复用带 provenance tm_id、termbase 命中/整句术语填充、required 术语缺译/用错定位；
S4 translated/missing/stale 计数+ids、源改旧译 stale 保留旧 target/旧源句 diff、retranslate 后 fresh；
S5 source_ref 实测回原句、trace、tamper fail-closed、verify、import、list、CLI/human/perf/回归/LF hygiene。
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
from nf_app import i18n as i18n_mod  # noqa: E402
from nf_app.canonical import canonical_bytes, digest  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-38_MULTILINGUAL_SAME_SOURCE_TOP_BENCHMARK.md"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
SCHEMA_DIR_I18N = SCHEMA_DIR / "i18n"
FX_DIR = REPO / "app" / "fixtures" / "i18n"
FX_ROOT = FX_DIR / "root"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
SRC = "isrc_intro"
LOC = "en-US"
SCHEMA_FILES = sorted([
    "nf-i18n-source.schema.json", "nf-i18n-translation.schema.json", "nf-i18n-termbase.schema.json",
    "nf-i18n-tm.schema.json", "nf-i18n-status.schema.json", "nf-i18n-lookup.schema.json",
    "nf-i18n-trace.schema.json", "nf-i18n-verify.schema.json", "nf-i18n-list.schema.json",
    "nf-i18n-build-result.schema.json", "nf-i18n-import-result.schema.json",
    "nf-i18n-asset-create-result.schema.json",
])
SCHEMA_BY_ID = {
    "nf-i18n-source/1": "nf-i18n-source.schema.json",
    "nf-i18n-translation/1": "nf-i18n-translation.schema.json",
    "nf-i18n-termbase/1": "nf-i18n-termbase.schema.json",
    "nf-i18n-tm/1": "nf-i18n-tm.schema.json",
    "nf-i18n-status/1": "nf-i18n-status.schema.json",
    "nf-i18n-lookup/1": "nf-i18n-lookup.schema.json",
    "nf-i18n-trace/1": "nf-i18n-trace.schema.json",
    "nf-i18n-verify/1": "nf-i18n-verify.schema.json",
    "nf-i18n-list/1": "nf-i18n-list.schema.json",
    "nf-i18n-build-result/1": "nf-i18n-build-result.schema.json",
    "nf-i18n-import-result/1": "nf-i18n-import-result.schema.json",
    "nf-i18n-asset-create-result/1": "nf-i18n-asset-create-result.schema.json",
}
I18N_CODES = {"NF-I18N-001": 1, "NF-I18N-002": 2, "NF-I18N-003": 3, "NF-I18N-004": 1,
              "NF-I18N-005": 1, "NF-I18N-006": 3, "NF-I18N-007": 3}
ALL_CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}

OLD_TARGET_S2 = "StarBridge makes the master data platform simpler."
OLD_SRC_S2 = "星桥让主数据平台更简单。"
NEW_SRC_S2 = "星桥让主数据平台更好用。"


# --------------------------------------------------------------------------- helpers
def _validator(name: str) -> Draft202012Validator:
    name = SCHEMA_BY_ID.get(name, name)
    if name not in VALIDATORS:
        schema = json.loads((SCHEMA_DIR_I18N / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:8]], json.dumps(obj, ensure_ascii=False)[:1200])


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("i18n", "--root", str(root)) if human else ("--json", "i18n", "--root", str(root))
    return run_cli(*prefix, *args)


def _ok(res, schema: str | None = None) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200], res.stdout[:800])
    result = env["result"]
    if schema is not None:
        _schema(schema, result)
    return result


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (code, env, res.stderr[:1200], res.stdout[:800])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == I18N_CODES[code], (code, res.returncode, I18N_CODES[code])
    return env


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(FX_ROOT, root)
    return root


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _writej(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _write_canon(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj) + b"\n")


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)).replace("\\", "/"): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _srcf(root: Path) -> Path:
    return root / "i18n-sources" / (SRC + ".json")


def _trf(root: Path) -> Path:
    return root / "i18n-translations" / (SRC + "." + LOC + ".json")


def _tbf(root: Path) -> Path:
    return root / "i18n-terms" / (LOC + ".json")


def _tmf(root: Path) -> Path:
    return root / "i18n-tm" / (LOC + ".json")


def _seg_digest(seg: dict) -> str:
    return digest({"id": seg.get("id"), "parent": seg.get("parent"), "order": seg.get("order"),
                   "kind": seg.get("kind"), "text": seg.get("text")})


def _resign(doc: dict, key: str) -> dict:
    doc[key] = digest({k: v for k, v in doc.items() if k != key})
    return doc


def _set_human(tr: dict, src: dict, seg_id: str, target: str, ref: str = "human:alice") -> None:
    idx = next(i for i, s in enumerate(src["segments"]) if s["id"] == seg_id)
    s = src["segments"][idx]
    t = next(x for x in tr["segments"] if x["id"] == seg_id)
    dg = _seg_digest(s)
    t.update({"parent": s.get("parent"), "order": s["order"], "kind": s["kind"],
              "source_segment_digest": dg, "target": target, "state": "translated",
              "provenance": {"kind": "human", "ref": ref},
              "source_ref": {"path": "i18n-sources/" + SRC + ".json",
                             "pointer": "/segments/" + str(idx) + "/text",
                             "quote": s["text"], "digest": dg}})
    tr["source_digest"] = src["source_digest"]


def _edit_source(root: Path, mutate) -> dict:
    src = _load(_srcf(root))
    mutate(src)
    _resign(src, "source_digest")
    _write_canon(_srcf(root), src)
    return src


def _edit_tr(root: Path, mutate) -> dict:
    tr = _load(_trf(root))
    mutate(tr)
    _resign(tr, "translation_digest")
    _write_canon(_trf(root), tr)
    return tr


def _all_closed(node) -> None:
    if isinstance(node, dict):
        if isinstance(node.get("properties"), dict) and not any(k in node for k in ("if", "then", "else")):
            assert node.get("additionalProperties") is False, node
        for k, v in node.items():
            if k in ("if", "then", "else"):
                continue
            _all_closed(v)
    elif isinstance(node, list):
        for v in node:
            _all_closed(v)


def _mut_extra(d: dict) -> None:
    x = copy.deepcopy(d["segments"][-1])
    x["id"] = "s9"
    x["order"] = 9
    x["parent"] = "s1"
    d["segments"].append(x)


def _mut_duplicate(d: dict) -> None:
    d["segments"].append(copy.deepcopy(d["segments"][1]))


def _mut_swap(d: dict) -> None:
    d["segments"][1], d["segments"][2] = d["segments"][2], d["segments"][1]


def _mut_parent(d: dict) -> None:
    d["segments"][1]["parent"] = None


def _mut_order_field(d: dict) -> None:
    d["segments"][1]["order"] = 99


# --------------------------------------------------------------------------- T01 schema / fixtures / examples / errors
def test_01_schemas_fixtures_examples_errors_and_docs() -> None:
    assert sorted(p.name for p in SCHEMA_DIR_I18N.glob("*.json")) == SCHEMA_FILES
    for name in SCHEMA_FILES:
        schema = json.loads((SCHEMA_DIR_I18N / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        _all_closed(schema)
        assert "additionalProperties" in json.dumps(schema)
    src = _load(_srcf(FX_ROOT))
    tr = _load(_trf(FX_ROOT))
    tb = _load(_tbf(FX_ROOT))
    tm = _load(_tmf(FX_ROOT))
    _schema("nf-i18n-source/1", src)
    _schema("nf-i18n-translation/1", tr)
    _schema("nf-i18n-termbase/1", tb)
    _schema("nf-i18n-tm/1", tm)
    # fixture digests/examples anchored on final LF disk bytes
    assert digest({k: v for k, v in src.items() if k != "source_digest"}) == src["source_digest"] == EXAMPLES["source_digest"]
    assert {s["id"]: _seg_digest(s) for s in src["segments"]} == EXAMPLES["segment_digests"]
    assert digest({k: v for k, v in tb.items() if k != "termbase_digest"}) == tb["termbase_digest"] == EXAMPLES["termbase_digest"]
    assert digest({k: v for k, v in tm.items() if k != "tm_digest"}) == tm["tm_digest"] == EXAMPLES["tm_digest"]
    assert digest({k: v for k, v in tr.items() if k != "translation_digest"}) == tr["translation_digest"] == EXAMPLES["translation_digest"]
    assert tr["id"] == EXAMPLES["translation_id"] and len(src["segments"]) == 5
    # live read-only commands validate against closed schemas + examples digests
    st = _ok(_cli(FX_ROOT, "status", SRC, LOC), "nf-i18n-status/1")
    lk2 = _ok(_cli(FX_ROOT, "lookup", LOC, OLD_SRC_S2), "nf-i18n-lookup/1")
    lk5 = _ok(_cli(FX_ROOT, "lookup", LOC, "主数据"), "nf-i18n-lookup/1")
    tr2 = _ok(_cli(FX_ROOT, "trace", LOC, "s2"), "nf-i18n-trace/1")
    vr = _ok(_cli(FX_ROOT, "verify"), "nf-i18n-verify/1")
    li = _ok(_cli(FX_ROOT, "list"), "nf-i18n-list/1")
    assert st["status_digest"] == EXAMPLES["status_digest"]
    assert st["state"] == EXAMPLES["status_state"] == "missing"
    assert st["counts"]["source_segments"] == 5
    assert st["counts"]["translated"] == EXAMPLES["counts"]["translated"] == 4
    assert st["counts"]["missing"] == EXAMPLES["counts"]["missing"] == 1
    assert st["counts"]["stale"] == EXAMPLES["counts"]["stale"] == 0
    assert st["translated_ids"] == EXAMPLES["translated_ids"]
    assert st["missing_ids"] == EXAMPLES["missing_ids"] and st["stale_ids"] == EXAMPLES["stale_ids"]
    assert lk2["lookup_digest"] == EXAMPLES["lookup_s2_digest"] and lk5["lookup_digest"] == EXAMPLES["lookup_s5_digest"]
    assert tr2["trace_digest"] == EXAMPLES["trace_s2_digest"]
    assert vr["verify_digest"] == EXAMPLES["verify_digest"] and vr["verified"] is True and vr["complete"] is False
    assert vr["counts"]["issues"] == 0 and vr["counts"]["missing"] == 1 and vr["counts"]["stale"] == 0
    assert li["list_digest"] == EXAMPLES["list_digest"]
    assert li["counts"] == {"sources": 1, "translations": 1, "termbases": 1, "tms": 1, "invalid": 0}
    # error registry: NF-I18N-001..007 appended once with declared exits
    codes = [c["code"] for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]]
    assert len(codes) == len(set(codes))
    for code, exit_code in I18N_CODES.items():
        assert codes.count(code) == 1, code
        assert ALL_CODES[code]["exit"] == exit_code, code
        assert ALL_CODES[code]["severity"] == "error"
        assert ALL_CODES[code]["message"] and ALL_CODES[code]["fix"]
    # fixture root pristine
    assert sorted(str(p.relative_to(FX_ROOT)).replace("\\", "/") for p in FX_ROOT.rglob("*") if p.is_file()) == sorted(
        [EXAMPLES["source_path"], EXAMPLES["termbase_path"], EXAMPLES["tm_path"], EXAMPLES["translation_path"]])
    assert sorted(p.name for p in FX_DIR.iterdir()) == ["examples.json", "root"]


# --------------------------------------------------------------------------- T02 build from empty: TM/term reuse + missing honest
def test_02_build_tm_term_reuse_and_missing_stays_missing(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    _trf(root).unlink()
    st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
    assert st["state"] == "missing" and st["translation"] is None and st["ready"] is False
    assert st["aligned"] is False and st["alignment"]["issues"][0]["kind"] == "translation_missing"
    assert st["counts"]["translated"] == 0 and st["counts"]["missing"] == 5 and st["counts"]["stale"] == 0
    assert st["missing_ids"] == ["s1", "s2", "s3", "s4", "s5"]
    before = _tree(root)
    _err(_cli(root, "build", SRC, LOC), "NF-I18N-004")
    assert _tree(root) == before and not _trf(root).exists()
    b = _ok(_cli(root, "build", SRC, LOC, "--confirm"), "nf-i18n-build-result/1")
    _schema("nf-i18n-translation/1", b["translation"])
    assert b["written"] is True and b["idempotent"] is False
    assert b["counts"] == {"segments": 5, "translated": 4, "missing": 1, "stale": 0,
                           "tm_reused": 3, "term_reused": 1, "kept": 0}
    assert b["translation_digest"] == EXAMPLES["translation_digest"]
    segs = {s["id"]: s for s in b["translation"]["segments"]}
    assert segs["s1"]["provenance"] == {"kind": "tm", "tm_id": "tm_s1", "term_ids": ["term_starbridge"]}
    assert segs["s1"]["target"] == "StarBridge 3.0 is officially released"
    assert segs["s2"]["provenance"] == {"kind": "tm", "tm_id": "tm_s2",
                                       "term_ids": ["term_starbridge", "term_masterdata", "term_platform"]}
    assert segs["s4"]["provenance"] == {"kind": "tm", "tm_id": "tm_s4", "term_ids": []}
    assert segs["s5"]["provenance"] == {"kind": "term", "term_ids": ["term_masterdata"]}
    assert segs["s5"]["target"] == "master data" and segs["s5"]["state"] == "translated"
    assert segs["s3"]["state"] == "missing" and segs["s3"]["target"] is None and segs["s3"]["provenance"] is None
    assert segs["s3"]["source_segment_digest"] == EXAMPLES["segment_digests"]["s3"]
    for sid, seg in segs.items():
        assert seg["parent"] == (None if sid == "s1" else "s1")
        assert seg["order"] == int(sid[1:])
    after = _tree(root)
    b2 = _ok(_cli(root, "build", SRC, LOC, "--confirm"), "nf-i18n-build-result/1")
    assert b2["idempotent"] is True and b2["written"] is False and _tree(root) == after
    assert b2["counts"]["kept"] == 4 and b2["counts"]["tm_reused"] == 0 and b2["counts"]["term_reused"] == 0
    st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
    assert st["aligned"] is True and st["state"] == "missing" and st["ready"] is False
    assert st["counts"]["translated"] == 4 and st["counts"]["missing"] == 1 and st["counts"]["stale"] == 0
    assert st["translated_ids"] == ["s1", "s2", "s4", "s5"] and st["missing_ids"] == ["s3"] and st["stale_ids"] == []
    assert st["alignment"]["issues"] == [] and st["term_violations"] == [] and st["provenance_violations"] == []
    vr = _ok(_cli(root, "verify"), "nf-i18n-verify/1")
    assert vr["verified"] is True and vr["complete"] is False and vr["issues"] == []
    assert vr["counts"]["missing"] == 1 and vr["counts"]["stale"] == 0 and vr["counts"]["issues"] == 0
    assert vr["verify_digest"] == EXAMPLES["verify_digest"]


# --------------------------------------------------------------------------- T03 aligned clean translation passes
def test_03_aligned_clean_translation_passes_verify(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    src = _load(_srcf(root))
    tr = _load(_trf(root))
    _set_human(tr, src, "s3", "Publish reusable content.")
    _resign(tr, "translation_digest")
    _write_canon(_trf(root), tr)
    before = _tree(root)
    st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
    assert st["state"] == "current" and st["ready"] is True and st["aligned"] is True
    assert st["counts"]["translated"] == 5 and st["counts"]["missing"] == 0 and st["counts"]["stale"] == 0
    assert st["counts"]["term_violations"] == 0 and st["counts"]["provenance_violations"] == 0
    assert st["translated_ids"] == ["s1", "s2", "s3", "s4", "s5"]
    assert st["missing_ids"] == [] and st["stale_ids"] == []
    s3 = next(s for s in st["segments"] if s["id"] == "s3")
    assert s3["state"] == "translated" and s3["stored_state"] == "translated" and s3["target"] == "Publish reusable content."
    assert s3["provenance"] == {"kind": "human", "ref": "human:alice"} and s3["stale_reason"] is None and s3["diff"] is None
    v = _ok(_cli(root, "verify", SRC, LOC), "nf-i18n-verify/1")
    assert v["verified"] is True and v["complete"] is True and v["issues"] == []
    assert v["scope"] == {"kind": "translation", "source_id": SRC, "locale": LOC}
    assert v["counts"]["translations"] == 1 and v["counts"]["segments"] == 5 and v["counts"]["translated"] == 5
    assert v["counts"]["missing"] == 0 and v["counts"]["stale"] == 0 and v["counts"]["misaligned"] == 0 and v["counts"]["issues"] == 0
    vf = _ok(_cli(root, "verify"), "nf-i18n-verify/1")
    assert vf["verified"] is True and vf["complete"] is True and vf["scope"]["kind"] == "all"
    lk = _ok(_cli(root, "lookup", LOC, "发布可复用内容。"), "nf-i18n-lookup/1")
    assert lk["tm"] is None and lk["terms"] == [] and lk["tm_matched"] is False and lk["term_matched"] is False and lk["matched"] is False
    li = _ok(_cli(root, "list"), "nf-i18n-list/1")
    assert li["translations"][0]["state"] == "current" and li["translations"][0]["aligned"] is True
    assert li["translations"][0]["counts"] == {"translated": 5, "missing": 0, "stale": 0}
    assert _tree(root) == before


# --------------------------------------------------------------------------- T04 misalignment detection
def test_04_misalignment_missing_extra_duplicate_order_hierarchy(tmp_path: Path) -> None:
    cases = [
        ("missing", lambda d: d.__setitem__("segments", [s for s in d["segments"] if s["id"] != "s4"]),
         "missing_segment", "/segments/3", "s4"),
        ("extra", _mut_extra, "extra_segment", "/segments/5", "s9"),
        ("duplicate", _mut_duplicate, "duplicate_segment", "/segments/5", "s2"),
        ("wrong_order", _mut_swap, "wrong_order", "/segments/1", "s3"),
        ("hierarchy", _mut_parent, "hierarchy_mismatch", "/segments/1/parent", "s2"),
        ("order_field", _mut_order_field, "order_mismatch", "/segments/1/order", "s2"),
    ]
    for name, mutate, kind, path, seg_id in cases:
        root = _fresh(tmp_path, "m_" + name)
        _edit_tr(root, mutate)
        before = _tree(root)
        st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
        assert st["state"] == "misaligned" and st["aligned"] is False and st["ready"] is False, (name, st["state"])
        assert st["alignment"]["aligned"] is False and st["alignment"]["issues"], name
        assert st["counts"]["alignment_issues"] == len(st["alignment"]["issues"])
        hits = [i for i in st["alignment"]["issues"] if i["kind"] == kind]
        assert any(i["path"] == path and i["segment_id"] == seg_id for i in hits), (name, st["alignment"]["issues"])
        er = _err(_cli(root, "verify"), "NF-I18N-005")
        _schema("nf-i18n-verify/1", er["result"])
        assert er["result"]["verified"] is False and er["result"]["complete"] is False
        assert er["result"]["counts"]["misaligned"] == 1
        assert any(i["kind"] == kind and i["segment_id"] == seg_id for i in er["result"]["issues"]), (name, er["result"]["issues"])
        et = _err(_cli(root, "verify", SRC, LOC), "NF-I18N-005")
        _schema("nf-i18n-verify/1", et["result"])
        assert _tree(root) == before, name
    # build heals structure: missing s4 restored through exact TM, s5 kept, alignment clean
    root = _fresh(tmp_path, "heal")
    _edit_tr(root, cases[0][1])
    b = _ok(_cli(root, "build", SRC, LOC, "--confirm"), "nf-i18n-build-result/1")
    assert b["counts"]["translated"] == 4 and b["counts"]["missing"] == 1 and b["counts"]["stale"] == 0
    st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
    assert st["state"] == "missing" and st["aligned"] is True and st["alignment"]["issues"] == []
    s4 = next(s for s in st["segments"] if s["id"] == "s4")
    assert s4["state"] == "translated" and s4["provenance"] == {"kind": "tm", "tm_id": "tm_s4", "term_ids": []}
    assert s4["target"] == "Supports multilingual single-source versions."


# --------------------------------------------------------------------------- T05 TM exact reuse with provenance
def test_05_tm_exact_reuse_provenance_and_lookup(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    _trf(root).unlink()
    lk = _ok(_cli(root, "lookup", LOC, OLD_SRC_S2), "nf-i18n-lookup/1")
    assert lk["tm"] == {"tm_id": "tm_s2", "source_text": OLD_SRC_S2, "target_text": OLD_TARGET_S2}
    assert lk["tm_matched"] is True and lk["term_matched"] is True and lk["matched"] is True
    assert [t["term_id"] for t in lk["terms"]] == ["term_starbridge", "term_masterdata", "term_platform"]
    assert [t["required"] for t in lk["terms"]] == [True, True, False]
    lk_nd = _ok(_cli(root, "lookup", LOC, "主数据很重要"), "nf-i18n-lookup/1")
    assert lk_nd["tm"] is None and lk_nd["tm_matched"] is False and lk_nd["term_matched"] is True and lk_nd["matched"] is True
    assert [t["term_id"] for t in lk_nd["terms"]] == ["term_masterdata"]
    lk_none = _ok(_cli(root, "lookup", LOC, "完全不存在的内容"), "nf-i18n-lookup/1")
    assert lk_none["tm"] is None and lk_none["terms"] == [] and lk_none["matched"] is False
    b = _ok(_cli(root, "build", SRC, LOC, "--confirm"), "nf-i18n-build-result/1")
    tr = b["translation"]
    by = {s["id"]: s for s in tr["segments"]}
    tm = _load(_tmf(root))
    tm_by = {e["tm_id"]: e for e in tm["entries"]}
    for sid in ("s1", "s2", "s4"):
        seg = by[sid]
        assert seg["state"] == "translated" and seg["provenance"]["kind"] == "tm", sid
        tm_id = seg["provenance"]["tm_id"]
        assert tm_id == EXAMPLES["tm_ids"][sid]
        assert seg["target"] == tm_by[tm_id]["target_text"] and seg["target"] == seg["target"]
        assert seg["provenance"]["term_ids"] == EXAMPLES["term_ids"][sid]
        assert seg["source_ref"]["quote"] == tm_by[tm_id]["source_text"]
    # changing a TM entry (validly re-signed) breaks provenance for the reuse that referenced it
    before_tm = _tmf(root).read_bytes()
    tm_doc = _load(_tmf(root))
    next(e for e in tm_doc["entries"] if e["tm_id"] == "tm_s1")["target_text"] = "StarBridge 3.0 released"
    _resign(tm_doc, "tm_digest")
    _write_canon(_tmf(root), tm_doc)
    er = _err(_cli(root, "verify"), "NF-I18N-005")
    _schema("nf-i18n-verify/1", er["result"])
    assert any(i["kind"] == "provenance_mismatch" and i["segment_id"] == "s1" and i["tm_id"] == "tm_s1"
               and i["path"] == "/segments/0/provenance" for i in er["result"]["issues"]), er["result"]["issues"]
    st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
    assert st["counts"]["provenance_violations"] == 1 and st["ready"] is False
    assert st["provenance_violations"][0]["kind"] == "provenance_mismatch"
    _tmf(root).write_bytes(before_tm)
    v = _ok(_cli(root, "verify"), "nf-i18n-verify/1")
    assert v["verified"] is True and v["issues"] == []


# --------------------------------------------------------------------------- T06 termbase hit + term exact fill
def test_06_termbase_hit_and_term_exact_fill(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    _trf(root).unlink()
    lk = _ok(_cli(root, "lookup", LOC, "主数据"), "nf-i18n-lookup/1")
    assert lk["tm"] is None and lk["tm_matched"] is False and lk["term_matched"] is True and lk["matched"] is True
    assert lk["terms"] == [{"term_id": "term_masterdata", "source_term": "主数据",
                            "target_term": "master data", "required": True}]
    lk2 = _ok(_cli(root, "lookup", LOC, "平台"), "nf-i18n-lookup/1")
    assert lk2["terms"] == [{"term_id": "term_platform", "source_term": "平台",
                             "target_term": "platform", "required": False}]
    tb = _load(_tbf(root))
    _schema("nf-i18n-termbase/1", tb)
    tm = _load(_tmf(root))
    _schema("nf-i18n-tm/1", tm)
    assert tb["termbase_digest"] == EXAMPLES["termbase_digest"] and tm["tm_digest"] == EXAMPLES["tm_digest"]
    b = _ok(_cli(root, "build", SRC, LOC, "--confirm"), "nf-i18n-build-result/1")
    by = {s["id"]: s for s in b["translation"]["segments"]}
    assert by["s5"]["state"] == "translated" and by["s5"]["target"] == "master data"
    assert by["s5"]["provenance"] == {"kind": "term", "term_ids": ["term_masterdata"]}
    assert by["s2"]["provenance"]["term_ids"] == ["term_starbridge", "term_masterdata", "term_platform"]
    assert by["s3"]["state"] == "missing" and by["s3"]["target"] is None and by["s3"]["provenance"] is None
    assert by["s1"]["provenance"]["kind"] == "tm"  # TM wins over term when both available
    st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
    st_by = {s["id"]: s for s in st["segments"]}
    assert [h["term_id"] for h in st_by["s5"]["term_hits"]] == ["term_masterdata"]
    assert [h["term_id"] for h in st_by["s2"]["term_hits"]] == ["term_starbridge", "term_masterdata", "term_platform"]
    assert st["aligned"] is True and st["counts"]["term_violations"] == 0 and st["counts"]["translated"] == 4


# --------------------------------------------------------------------------- T07 required term missing/wrong flags
def test_07_required_term_missing_and_wrong_flagged_with_location(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    new_s3 = "使用主数据发布可复用内容。"
    _edit_source(root, lambda s: s["segments"][2].__setitem__("text", new_s3))
    st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
    assert st["state"] == "missing" and st["aligned"] is True and st["ready"] is False
    assert st["counts"]["term_violations"] == 1 and st["counts"]["missing"] == 1
    tv = st["term_violations"][0]
    assert tv["kind"] == "term_untranslated" and tv["path"] == "/segments/2/target" and tv["segment_id"] == "s3"
    assert tv["term_id"] == "term_masterdata" and tv["source_term"] == "主数据"
    assert tv["expected_target_term"] == "master data" and tv["actual_target"] is None
    er = _err(_cli(root, "verify"), "NF-I18N-005")
    _schema("nf-i18n-verify/1", er["result"])
    issue = er["result"]["issues"][0]
    assert issue["kind"] == "term_untranslated" and issue["path"] == "/segments/2/target"
    assert issue["segment_id"] == "s3" and issue["term_id"] == "term_masterdata" and issue["expected"] == "master data"
    # human translate s3 with the WRONG term (main data instead of master data) via import seed
    src = _load(_srcf(root))
    tr = _load(_trf(root))
    _set_human(tr, src, "s3", "Publish reusable content with the main data platform.")
    _resign(tr, "translation_digest")
    draft = tmp_path / "draft_wrong.json"
    _writej(draft, tr)
    _trf(root).unlink()
    imp = _ok(_cli(root, "import", str(draft), "--confirm"), "nf-i18n-import-result/1")
    assert imp["written"] is True and imp["counts"]["translated"] == 5 and imp["counts"]["missing"] == 0
    st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
    assert st["state"] == "current" and st["aligned"] is True and st["ready"] is False
    assert st["counts"]["term_violations"] == 1
    tv = st["term_violations"][0]
    assert tv["kind"] == "term_wrong" and tv["path"] == "/segments/2/target" and tv["segment_id"] == "s3"
    assert tv["term_id"] == "term_masterdata" and tv["expected_target_term"] == "master data"
    assert tv["actual_target"] == "Publish reusable content with the main data platform."
    er = _err(_cli(root, "verify"), "NF-I18N-005")
    issue = er["result"]["issues"][0]
    assert issue["kind"] == "term_wrong" and issue["path"] == "/segments/2/target" and issue["expected"] == "master data"
    assert issue["actual"] == "Publish reusable content with the main data platform."
    et = _err(_cli(root, "verify", SRC, LOC), "NF-I18N-005")
    assert et["result"]["verified"] is False
    # fixing the translated term clears the violation and completes verification
    tr = _load(_trf(root))
    next(x for x in tr["segments"] if x["id"] == "s3")["target"] = "Use the master data platform to publish reusable content."
    _resign(tr, "translation_digest")
    _write_canon(_trf(root), tr)
    st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
    assert st["state"] == "current" and st["ready"] is True and st["term_violations"] == []
    v = _ok(_cli(root, "verify", SRC, LOC), "nf-i18n-verify/1")
    assert v["verified"] is True and v["complete"] is True


# --------------------------------------------------------------------------- T08 source edit -> stale visible, old target kept
def test_08_source_edit_marks_stale_keeps_old_target_and_diff(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    old_bytes = _trf(root).read_bytes()
    src = _edit_source(root, lambda s: s["segments"][1].__setitem__("text", NEW_SRC_S2))
    st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
    assert st["state"] == "stale" and st["aligned"] is True and st["ready"] is False
    c = st["counts"]
    assert (c["translated"], c["missing"], c["stale"]) == (3, 1, 1)
    assert c["alignment_issues"] == 0 and c["term_violations"] == 0 and c["provenance_violations"] == 0
    assert st["translated_ids"] == ["s1", "s4", "s5"] and st["stale_ids"] == ["s2"] and st["missing_ids"] == ["s3"]
    s2 = next(s for s in st["segments"] if s["id"] == "s2")
    assert s2["state"] == "stale" and s2["stored_state"] == "translated"
    assert s2["target"] == OLD_TARGET_S2
    assert s2["provenance"] == {"kind": "tm", "tm_id": "tm_s2",
                                "term_ids": ["term_starbridge", "term_masterdata", "term_platform"]}
    assert s2["stale_reason"] == "source_changed"
    assert s2["diff"] == {"old_source_text": OLD_SRC_S2, "new_source_text": NEW_SRC_S2,
                          "old_source_segment_digest": EXAMPLES["segment_digests"]["s2"],
                          "new_source_segment_digest": _seg_digest(src["segments"][1])}
    assert s2["pinned_source_segment_digest"] == EXAMPLES["segment_digests"]["s2"]
    assert s2["source_segment_digest"] == _seg_digest(src["segments"][1])
    assert s2["source_ref"]["quote"] == OLD_SRC_S2 and s2["current_source_ref"]["quote"] == NEW_SRC_S2
    assert s2["source_ref"]["digest"] == EXAMPLES["segment_digests"]["s2"]
    for sid in ("s1", "s4", "s5"):
        other = next(s for s in st["segments"] if s["id"] == sid)
        assert other["state"] == "translated" and other["stale_reason"] is None and other["diff"] is None, sid
    assert _trf(root).read_bytes() == old_bytes  # status is read-only; old translation bytes intact
    vr = _ok(_cli(root, "verify"), "nf-i18n-verify/1")
    assert vr["verified"] is True and vr["complete"] is False and vr["issues"] == []
    assert vr["counts"]["stale"] == 1 and vr["counts"]["missing"] == 1 and vr["counts"]["issues"] == 0
    et = _err(_cli(root, "verify", SRC, LOC), "NF-I18N-006")
    _schema("nf-i18n-verify/1", et["result"])
    assert et["result"]["verified"] is True and et["result"]["counts"]["stale"] == 1


# --------------------------------------------------------------------------- T09 trace diff / old target retained when retranslate has no TM
def test_09_trace_stale_diff_and_retranslate_without_tm_keeps_old(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    src = _edit_source(root, lambda s: s["segments"][1].__setitem__("text", NEW_SRC_S2))
    tr = _ok(_cli(root, "trace", LOC, "s2", "--source", SRC), "nf-i18n-trace/1")
    assert tr["state"] == "stale" and tr["target"] == OLD_TARGET_S2
    assert tr["provenance"]["kind"] == "tm" and tr["provenance"]["tm_id"] == "tm_s2"
    assert tr["stale_reason"] == "source_changed"
    assert tr["diff"]["old_source_text"] == OLD_SRC_S2 and tr["diff"]["new_source_text"] == NEW_SRC_S2
    assert tr["stored_source_ref"]["quote"] == OLD_SRC_S2 and tr["stored_source_ref"]["digest"] == EXAMPLES["segment_digests"]["s2"]
    assert tr["stored_ref_resolves"] is False
    assert tr["current_source"]["path"] == "i18n-sources/" + SRC + ".json"
    assert tr["current_source"]["pointer"] == "/segments/1/text"
    assert tr["current_source"]["quote"] == src["segments"][1]["text"] == NEW_SRC_S2
    assert tr["current_source"]["digest"] == _seg_digest(src["segments"][1])
    assert tr["segment"]["text"] == NEW_SRC_S2 and tr["segment"]["source_segment_digest"] == _seg_digest(src["segments"][1])
    assert tr["translation"]["aligned"] is True and tr["translation"]["state"] == "stale"
    assert tr["stored_source_ref"]["path"] == tr["current_source"]["path"]
    # manual pointer resolution against the real current source file
    raw = _load(_srcf(root))
    assert raw["segments"][1]["text"] == tr["current_source"]["quote"] == tr["segment"]["text"]
    # trace without --source resolves the unique candidate identically
    tr_ns = _ok(_cli(root, "trace", LOC, "s2"), "nf-i18n-trace/1")
    assert tr_ns["source_id"] == SRC and tr_ns["trace_digest"] == tr["trace_digest"]
    # missing segment trace: no fake translation, source_ref still resolves current sentence
    tr3 = _ok(_cli(root, "trace", LOC, "s3"), "nf-i18n-trace/1")
    assert tr3["state"] == "missing" and tr3["target"] is None and tr3["provenance"] is None
    assert tr3["stored_ref_resolves"] is True
    assert tr3["stored_source_ref"]["quote"] == src["segments"][2]["text"]
    assert tr3["current_source"]["quote"] == src["segments"][2]["text"]
    assert tr3["current_source"]["digest"] == _seg_digest(src["segments"][2])
    # retranslate with no TM match for new source text: old target stays visible as stale
    b = _ok(_cli(root, "retranslate", SRC, LOC, "--confirm"), "nf-i18n-build-result/1")
    assert b["action"] == "retranslate" and b["written"] is True and b["idempotent"] is False
    assert b["counts"] == {"segments": 5, "translated": 3, "missing": 1, "stale": 1,
                           "tm_reused": 0, "term_reused": 0, "kept": 3}
    s2 = next(s for s in b["translation"]["segments"] if s["id"] == "s2")
    assert s2["state"] == "stale" and s2["target"] == OLD_TARGET_S2
    assert s2["source_segment_digest"] == EXAMPLES["segment_digests"]["s2"]
    assert s2["source_ref"]["quote"] == OLD_SRC_S2
    assert s2["parent"] == "s1" and s2["order"] == 2 and s2["kind"] == "para"  # structural fields refreshed to current source
    st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
    assert st["state"] == "stale" and st["aligned"] is True and st["stale_ids"] == ["s2"] and st["missing_ids"] == ["s3"]
    s2 = next(s for s in st["segments"] if s["id"] == "s2")
    assert s2["state"] == "stale" and s2["target"] == OLD_TARGET_S2 and s2["diff"]["new_source_text"] == NEW_SRC_S2
    b2 = _ok(_cli(root, "retranslate", SRC, LOC, "--confirm"), "nf-i18n-build-result/1")
    assert b2["idempotent"] is True and b2["written"] is False
    _err(_cli(root, "verify", SRC, LOC), "NF-I18N-006")


# --------------------------------------------------------------------------- T10 retranslate after TM update -> fresh
def test_10_retranslate_after_tm_update_becomes_fresh(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    _edit_source(root, lambda s: s["segments"][1].__setitem__("text", NEW_SRC_S2))
    _err(_cli(root, "verify", SRC, LOC), "NF-I18N-006")
    new_target = "StarBridge makes the master data platform even easier."
    tm = _load(_tmf(root))
    tm["entries"].append({"tm_id": "tm_s2_new", "source_text": NEW_SRC_S2, "target_text": new_target})
    _resign(tm, "tm_digest")
    _write_canon(_tmf(root), tm)
    lk = _ok(_cli(root, "lookup", LOC, NEW_SRC_S2), "nf-i18n-lookup/1")
    assert lk["tm"] == {"tm_id": "tm_s2_new", "source_text": NEW_SRC_S2, "target_text": new_target}
    b = _ok(_cli(root, "retranslate", SRC, LOC, "--confirm"), "nf-i18n-build-result/1")
    assert b["action"] == "retranslate" and b["written"] is True and b["idempotent"] is False
    assert b["counts"] == {"segments": 5, "translated": 4, "missing": 1, "stale": 0,
                           "tm_reused": 1, "term_reused": 0, "kept": 3}
    src = _load(_srcf(root))
    s2 = next(s for s in b["translation"]["segments"] if s["id"] == "s2")
    assert s2["state"] == "translated" and s2["target"] == new_target
    assert s2["provenance"] == {"kind": "tm", "tm_id": "tm_s2_new",
                                "term_ids": ["term_starbridge", "term_masterdata", "term_platform"]}
    assert s2["source_segment_digest"] == _seg_digest(src["segments"][1])
    assert s2["source_ref"]["quote"] == NEW_SRC_S2
    st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
    assert st["state"] == "missing" and st["aligned"] is True and st["stale_ids"] == [] and st["missing_ids"] == ["s3"]
    assert st["counts"]["translated"] == 4 and st["counts"]["missing"] == 1 and st["counts"]["stale"] == 0
    assert st["counts"]["term_violations"] == 0
    b2 = _ok(_cli(root, "retranslate", SRC, LOC, "--confirm"), "nf-i18n-build-result/1")
    assert b2["idempotent"] is True and b2["written"] is False
    # fill the only missing segment with a human translation -> target verify passes complete
    src = _load(_srcf(root))
    tr = _load(_trf(root))
    _set_human(tr, src, "s3", "Publish reusable content.")
    _resign(tr, "translation_digest")
    _write_canon(_trf(root), tr)
    v = _ok(_cli(root, "verify", SRC, LOC), "nf-i18n-verify/1")
    assert v["verified"] is True and v["complete"] is True and v["issues"] == []
    assert v["counts"]["translated"] == 5 and v["counts"]["missing"] == 0 and v["counts"]["stale"] == 0


# --------------------------------------------------------------------------- T11 trace back to original sentence
def test_11_trace_back_to_original_sentence_and_refs_resolve(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    src = _load(_srcf(root))
    tr = _ok(_cli(root, "trace", LOC, "s2", "--source", SRC), "nf-i18n-trace/1")
    ref = tr["stored_source_ref"]
    assert ref == tr["current_source"]
    assert ref["path"] == "i18n-sources/" + SRC + ".json" and ref["pointer"] == "/segments/1/text"
    assert ref["quote"] == src["segments"][1]["text"] == OLD_SRC_S2
    assert ref["digest"] == _seg_digest(src["segments"][1]) == EXAMPLES["segment_digests"]["s2"]
    assert tr["stored_ref_resolves"] is True and tr["state"] == "translated"
    assert tr["target"] == OLD_TARGET_S2
    assert tr["provenance"] == {"kind": "tm", "tm_id": "tm_s2",
                                "term_ids": ["term_starbridge", "term_masterdata", "term_platform"]}
    assert tr["translation"]["id"] == EXAMPLES["translation_id"] and tr["translation"]["aligned"] is True
    assert tr["translation"]["translation_digest"] == EXAMPLES["translation_digest"]
    assert tr["source"]["id"] == SRC and tr["source"]["source_locale"] == "zh-CN"
    assert tr["segment"]["text"] == OLD_SRC_S2 and tr["segment"]["parent"] == "s1" and tr["segment"]["order"] == 2
    # resolve the pointer against the actual raw source file
    raw = _load(_srcf(root))
    assert raw["segments"][1]["text"] == ref["quote"] == tr["current_source"]["quote"] == tr["segment"]["text"]
    assert _seg_digest(raw["segments"][1]) == ref["digest"]
    # trace without --source finds the unique translation for this locale
    tr_ns = _ok(_cli(root, "trace", LOC, "s2"), "nf-i18n-trace/1")
    assert tr_ns["source_id"] == SRC and tr_ns["trace_digest"] == tr["trace_digest"]
    # term-provenance segment: trace shows reused term and resolved source
    tr5 = _ok(_cli(root, "trace", LOC, "s5"), "nf-i18n-trace/1")
    assert tr5["state"] == "translated" and tr5["target"] == "master data"
    assert tr5["provenance"] == {"kind": "term", "term_ids": ["term_masterdata"]}
    assert tr5["stored_ref_resolves"] is True and tr5["current_source"]["quote"] == "主数据"
    assert [h["term_id"] for h in tr5["term_hits"]] == ["term_masterdata"]
    # missing segment: trace still returns original sentence, no fabricated target
    tr3 = _ok(_cli(root, "trace", LOC, "s3"), "nf-i18n-trace/1")
    assert tr3["state"] == "missing" and tr3["target"] is None and tr3["provenance"] is None
    assert tr3["stored_ref_resolves"] is True and tr3["current_source"]["quote"] == raw["segments"][2]["text"]
    # deterministic repeated trace
    again = _ok(_cli(root, "trace", LOC, "s2"), "nf-i18n-trace/1")
    assert again["trace_digest"] == tr["trace_digest"]
    # error paths
    _err(_cli(root, "trace", LOC, "s9"), "NF-I18N-002")
    _err(_cli(root, "trace", "en_US", "s2"), "NF-I18N-001")
    _err(_cli(root, "trace", LOC, "s2", "--source", "isrc_nope"), "NF-I18N-002")
    assert _tree(root) == before


# --------------------------------------------------------------------------- T12 invalid locale / bad input / missing / write gates
def test_12_invalid_locale_missing_targets_import_and_write_gates(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    for args in [("status", SRC, "en_US"), ("build", SRC, "en_US", "--confirm"),
                 ("lookup", "EN", "主数据"), ("trace", "zh_CN", "s2")]:
        _err(_cli(root, *args), "NF-I18N-001")
    assert _tree(root) == before
    _err(_cli(root, "build", "intro", LOC, "--confirm"), "NF-I18N-001")
    _err(_cli(root, "build", "isrc_nope", LOC, "--confirm"), "NF-I18N-002")
    _err(_cli(root, "status", "isrc_nope", LOC), "NF-I18N-002")
    _err(_cli(root, "verify", "isrc_nope", LOC), "NF-I18N-002")
    _err(_cli(root, "verify", SRC), "NF-I18N-001")
    _err(_cli(root, "lookup", LOC, ""), "NF-I18N-001")
    _err(_cli(root, "lookup", LOC, "   "), "NF-I18N-001")
    # write gates: build / retranslate / import need --confirm and leave the root untouched
    _trf(root).unlink()
    before2 = _tree(root)
    _err(_cli(root, "build", SRC, LOC), "NF-I18N-004")
    _err(_cli(root, "retranslate", SRC, LOC), "NF-I18N-004")
    draft = tmp_path / "draft.json"
    _writej(draft, json.loads((FX_ROOT / "i18n-translations" / (SRC + "." + LOC + ".json")).read_text(encoding="utf-8")))
    _err(_cli(root, "import", str(draft)), "NF-I18N-004")
    assert _tree(root) == before2 and not _trf(root).exists()
    # bad imports: bad JSON / missing file / wrong derived id / digest mismatch
    badjson = tmp_path / "bad.json"
    badjson.write_text("{not json", encoding="utf-8")
    _err(_cli(root, "import", str(badjson), "--confirm"), "NF-I18N-001")
    _err(_cli(root, "import", str(tmp_path / "nope.json"), "--confirm"), "NF-I18N-002")
    good = _load(draft)
    bad_id = copy.deepcopy(good)
    bad_id["id"] = "itr_wrong_en-US"
    _writej(tmp_path / "badid.json", bad_id)
    _err(_cli(root, "import", str(tmp_path / "badid.json"), "--confirm"), "NF-I18N-001")
    bad_digest = copy.deepcopy(good)
    bad_digest["segments"][0]["target"] = "Tampered target"
    _writej(tmp_path / "baddigest.json", bad_digest)
    _err(_cli(root, "import", str(tmp_path / "baddigest.json"), "--confirm"), "NF-I18N-001")
    bad_missing = copy.deepcopy(good)
    bad_missing["segments"][0]["state"] = "translated"
    bad_missing["segments"][0]["target"] = None
    bad_missing["segments"][0]["provenance"] = None
    _resign(bad_missing, "translation_digest")
    _writej(tmp_path / "badmissing.json", bad_missing)
    _err(_cli(root, "import", str(tmp_path / "badmissing.json"), "--confirm"), "NF-I18N-001")
    assert _tree(root) == before2
    # valid import: written once then idempotent; differing content refuses to overwrite (007)
    imp = _ok(_cli(root, "import", str(draft), "--confirm"), "nf-i18n-import-result/1")
    _schema("nf-i18n-translation/1", imp["translation"])
    assert imp["written"] is True and imp["idempotent"] is False
    assert imp["translation_digest"] == EXAMPLES["translation_digest"]
    after = _tree(root)
    imp2 = _ok(_cli(root, "import", str(draft), "--confirm"), "nf-i18n-import-result/1")
    assert imp2["idempotent"] is True and imp2["written"] is False and _tree(root) == after
    conflict = _load(draft)
    _set_human(conflict, _load(_srcf(root)), "s3", "Publish reusable content.")
    _resign(conflict, "translation_digest")
    _writej(tmp_path / "conflict.json", conflict)
    _err(_cli(root, "import", str(tmp_path / "conflict.json"), "--confirm"), "NF-I18N-007")
    assert _tree(root) == after
    # locale without TM/termbase: honest all-missing build, never a fabricated translation
    root_ja = _fresh(tmp_path, "root_ja")
    b = _ok(_cli(root_ja, "build", SRC, "ja-JP", "--confirm"), "nf-i18n-build-result/1")
    assert b["counts"] == {"segments": 5, "translated": 0, "missing": 5, "stale": 0,
                           "tm_reused": 0, "term_reused": 0, "kept": 0}
    assert all(s["state"] == "missing" and s["target"] is None and s["provenance"] is None
               and s["source_ref"]["quote"] == _load(_srcf(root_ja))["segments"][i]["text"]
               for i, s in enumerate(b["translation"]["segments"]))
    st = _ok(_cli(root_ja, "status", SRC, "ja-JP"), "nf-i18n-status/1")
    assert st["state"] == "missing" and st["counts"]["translated"] == 0 and st["counts"]["missing"] == 5
    assert st["missing_ids"] == ["s1", "s2", "s3", "s4", "s5"]
    _err(_cli(root_ja, "verify", SRC, "ja-JP"), "NF-I18N-005")


# --------------------------------------------------------------------------- T13 tamper fail-closed
def test_13_tamper_fail_closed_and_restore(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    baseline = _tree(root)
    trf = _trf(root)
    orig_tr = trf.read_bytes()
    # (a) modify target without re-signing translation_digest -> 003 on every integrity-reading face
    d = _load(trf)
    d["segments"][0]["target"] = "Tampered translation!"
    _write_canon(trf, d)
    for call in [("status", SRC, LOC), ("trace", LOC, "s2"), ("verify",), ("verify", SRC, LOC)]:
        _err(_cli(root, *call), "NF-I18N-003")
    li = _ok(_cli(root, "list"), "nf-i18n-list/1")
    assert li["counts"]["invalid"] == 1 and li["invalid"][0]["kind"] == "translation"
    assert li["invalid"][0]["path"] == "i18n-translations/" + SRC + "." + LOC + ".json"
    assert li["invalid"][0]["code"] == "NF-I18N-003"
    trf.write_bytes(orig_tr)
    v = _ok(_cli(root, "verify"), "nf-i18n-verify/1")
    assert v["verify_digest"] == EXAMPLES["verify_digest"] and v["verified"] is True
    # (b) modify source text without re-signing source_digest -> 003
    sf = _srcf(root)
    orig_sf = sf.read_bytes()
    s = _load(sf)
    s["segments"][0]["text"] = "星桥 4.0 正式发布"
    _write_canon(sf, s)
    for call in [("status", SRC, LOC), ("verify",), ("trace", LOC, "s2")]:
        _err(_cli(root, *call), "NF-I18N-003")
    li = _ok(_cli(root, "list"), "nf-i18n-list/1")
    assert any(iv["kind"] == "source" and iv["path"] == "i18n-sources/" + SRC + ".json" and iv["code"] == "NF-I18N-003"
               for iv in li["invalid"]), li["invalid"]
    sf.write_bytes(orig_sf)
    _ok(_cli(root, "verify"), "nf-i18n-verify/1")
    # (c) modify TM without re-signing tm_digest -> 003 (lookup/build/verify)
    tmf = _tmf(root)
    orig_tm = tmf.read_bytes()
    t = _load(tmf)
    t["entries"][0]["target_text"] = "Changed memory target"
    _write_canon(tmf, t)
    for call in [("lookup", LOC, "星桥 3.0 正式发布"), ("build", SRC, LOC, "--confirm"), ("verify",)]:
        _err(_cli(root, *call), "NF-I18N-003")
    tmf.write_bytes(orig_tm)
    _ok(_cli(root, "verify"), "nf-i18n-verify/1")
    # (d) modify termbase without re-signing termbase_digest -> 003
    tbf = _tbf(root)
    orig_tb = tbf.read_bytes()
    t = _load(tbf)
    t["terms"][0]["target_term"] = "Star Bridge"
    _write_canon(tbf, t)
    for call in [("lookup", LOC, "主数据"), ("verify",), ("status", SRC, LOC)]:
        _err(_cli(root, *call), "NF-I18N-003")
    tbf.write_bytes(orig_tb)
    _ok(_cli(root, "verify"), "nf-i18n-verify/1")
    # (e) provenance lie with a self-consistent digest -> 005 provenance_mismatch (not tamper)
    d = _load(trf)
    d["segments"][0]["provenance"] = {"kind": "tm", "tm_id": "tm_s2", "term_ids": ["term_starbridge"]}
    _resign(d, "translation_digest")
    _write_canon(trf, d)
    er = _err(_cli(root, "verify"), "NF-I18N-005")
    _schema("nf-i18n-verify/1", er["result"])
    assert any(i["kind"] == "provenance_mismatch" and i["segment_id"] == "s1"
               and i["path"] == "/segments/0/provenance" and i["tm_id"] == "tm_s2"
               for i in er["result"]["issues"]), er["result"]["issues"]
    st = _ok(_cli(root, "status", SRC, LOC), "nf-i18n-status/1")
    assert st["counts"]["provenance_violations"] == 1 and st["ready"] is False
    trf.write_bytes(orig_tr)
    # (f) state/target/provenance contradiction, self-signed -> closed invariant -> 003
    d = _load(trf)
    d["segments"][0]["state"] = "translated"
    d["segments"][0]["target"] = None
    d["segments"][0]["provenance"] = None
    _resign(d, "translation_digest")
    _write_canon(trf, d)
    _err(_cli(root, "status", SRC, LOC), "NF-I18N-003")
    trf.write_bytes(orig_tr)
    # (g) extra top-level key with self-consistent digest -> closed violation -> 003
    d = _load(trf)
    d["extra"] = "not allowed"
    _resign(d, "translation_digest")
    _write_canon(trf, d)
    _err(_cli(root, "verify"), "NF-I18N-003")
    trf.write_bytes(orig_tr)
    # (h) restoration returns exact baseline and original digest
    assert _tree(root) == baseline
    v = _ok(_cli(root, "verify"), "nf-i18n-verify/1")
    assert v["verify_digest"] == EXAMPLES["verify_digest"] and v["verified"] is True
    _err(_cli(root, "verify", SRC, LOC), "NF-I18N-005")  # fixture is aligned/term-consistent but still has missing s3


# --------------------------------------------------------------------------- T14 CLI / human / perf / docs / regression / hygiene
def test_14_cli_human_help_perf_docs_regression_and_lf_hygiene(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh(tmp_path)
    hr = run_cli("i18n", "--help")
    assert hr.returncode == 0, hr.stderr[:1000]
    verbs = ("build", "retranslate", "import", "status", "lookup", "trace", "verify", "list")
    for verb in verbs:
        assert verb in hr.stdout, verb
    assert "--root" in hr.stdout and "--confirm" in hr.stdout
    root_help = run_cli("--help")
    assert root_help.returncode == 0 and "i18n" in root_help.stdout
    for verb in verbs:
        h = run_cli("i18n", verb, "--help")
        assert h.returncode == 0 and "usage:" in h.stdout and verb in h.stdout, (verb, h.stderr[:300])
    before = _tree(root)
    hl = _cli(root, "status", SRC, LOC, human=True)
    assert hl.returncode == 0 and "i18n status" in hl.stdout and "isrc_intro" in hl.stdout
    assert "missing_ids=s3" in hl.stdout and "translated=4" in hl.stdout and "state=missing" in hl.stdout
    hk = _cli(root, "lookup", LOC, "主数据", human=True)
    assert hk.returncode == 0 and "i18n lookup" in hk.stdout and "term_masterdata" in hk.stdout and "master data" in hk.stdout
    ht = _cli(root, "trace", LOC, "s2", human=True)
    assert ht.returncode == 0 and "i18n trace" in ht.stdout and "tm_s2" in ht.stdout and "source_ref" in ht.stdout
    assert "current_source" in ht.stdout and "resolves=true" in ht.stdout
    hv = _cli(root, "verify", human=True)
    assert hv.returncode == 0 and "i18n verify ✓" in hv.stdout and "verified=true" in hv.stdout
    assert "missing=1" in hv.stdout and "translated=4" in hv.stdout and "issues=0" in hv.stdout
    hli = _cli(root, "list", human=True)
    assert hli.returncode == 0 and "i18n list" in hli.stdout and "source isrc_intro" in hli.stdout
    assert "translation itr_intro_en-US" in hli.stdout and "termbase en-US" in hli.stdout and "tm en-US" in hli.stdout
    he = _cli(root, "verify", SRC, LOC, human=True)
    assert he.returncode == 1 and "NF-I18N-005" in he.stderr and "missing" in he.stdout
    assert _tree(root) == before
    # human write flow on a fresh root with no translation yet
    root_h = _fresh(tmp_path, "human_root")
    _trf(root_h).unlink()
    hb = _cli(root_h, "build", SRC, LOC, "--confirm", human=True)
    assert hb.returncode == 0 and "i18n build ✓" in hb.stdout and "tm_reused=3" in hb.stdout and "已写" in hb.stdout
    hrs = _cli(root_h, "retranslate", SRC, LOC, "--confirm", human=True)
    assert hrs.returncode == 0 and "i18n retranslate ✓" in hrs.stdout and "idempotent" in hrs.stdout
    # perf + determinism: 25 in-process rounds over read-only status/lookup/trace/list/verify on the fixture root
    t0 = time.perf_counter()
    digs = []
    for _ in range(25):
        digs.append((i18n_mod.status(FX_ROOT, SRC, LOC)["status_digest"],
                     i18n_mod.lookup(FX_ROOT, LOC, "主数据")["lookup_digest"],
                     i18n_mod.trace(FX_ROOT, LOC, "s2")["trace_digest"],
                     i18n_mod.list_all(FX_ROOT)["list_digest"],
                     i18n_mod.verify(FX_ROOT)["verify_digest"]))
    elapsed = time.perf_counter() - t0
    assert len(set(digs)) == 1, elapsed
    perf_results.append(perf_gate.check_samples("v7_38_e2e.elapsed.max", budget_ms=8000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert digs[0] == (EXAMPLES["status_digest"], EXAMPLES["lookup_s5_digest"], EXAMPLES["trace_s2_digest"],
                       EXAMPLES["list_digest"], EXAMPLES["verify_digest"])
    # docs present and describing V7-38
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 100." in cli_text and "nf i18n" in cli_text and "nf-i18n-source/1" in cli_text
    assert "nf-i18n-translation/1" in cli_text and "nf-i18n-termbase/1" in cli_text and "nf-i18n-tm/1" in cli_text
    assert "NF-I18N-007" in cli_text and "term_untranslated" in cli_text and "provenance_mismatch" in cli_text
    assert "## 10." in plan_text and "V7-38" in plan_text and "S1" in plan_text and "S5" in plan_text
    # prior features still work read-only on their own fixture roots
    ds_root = REPO / "app" / "fixtures" / "delivery_spec" / "root"
    ds_ex = json.loads((REPO / "app" / "fixtures" / "delivery_spec" / "examples.json").read_text(encoding="utf-8"))
    ds_res = run_cli("--json", "delivery-spec", "--root", str(ds_root), "list")
    env = ds_res.envelope()
    assert env["ok"] is True and env["result"]["schema"] == "nf-delivery-spec-list/1"
    assert env["result"]["list_digest"] == ds_ex["list_digest"]
    mf_root = REPO / "app" / "fixtures" / "multiform" / "root"
    mf_res = run_cli("--json", "multiform", "--root", str(mf_root), "show")
    env = mf_res.envelope()
    assert env["ok"] is True and env["result"]["schema"] == "nf-multiform-show/1" and env["result"]["state"] == "current"
    # fixture root pristine; no residue
    assert sorted(str(p.relative_to(FX_ROOT)).replace("\\", "/") for p in FX_ROOT.rglob("*") if p.is_file()) == sorted(
        [EXAMPLES["source_path"], EXAMPLES["termbase_path"], EXAMPLES["tm_path"], EXAMPLES["translation_path"]])
    assert sorted(p.name for p in FX_DIR.iterdir()) == ["examples.json", "root"]
    assert not (FX_DIR / "undefined").exists() and not (FX_DIR / "temp").exists()
    # LF / no BOM hygiene for every new or touched text file (before any post-hoc conversion)
    new_files = [
        REPO / "app" / "cli" / "nf_app" / "i18n.py",
        REPO / "app" / "cli" / "nf_app" / "commands" / "i18n_cmd.py",
        Path(__file__).resolve(), FX_DIR / "examples.json", CLI_DOC, PLAN_DOC,
        REPO / "app" / "cli" / "nf_app" / "cli.py", SCHEMA_DIR / "error_codes.json",
    ]
    new_files += [SCHEMA_DIR_I18N / name for name in SCHEMA_FILES]
    new_files += sorted(p for p in FX_ROOT.rglob("*") if p.is_file())
    for path in new_files:
        data = path.read_bytes()
        assert not data.startswith(b"\xef\xbb\xbf"), (str(path), "BOM")
        assert b"\r\n" not in data, (str(path), "CRLF")
        data.decode("utf-8")
    # error registry: closed JSON, LF, unique codes, all NF-I18N-001..007 appended once
    text = (SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8")
    assert "\r\n" not in text
    data = json.loads(text)
    assert data["schema"] == "nf-app-error-codes/1"
    codes = [c["code"] for c in data["codes"]]
    assert len(codes) == len(set(codes))
    for code in I18N_CODES:
        assert codes.count(code) == 1, code
    perf_gate.enforce(perf_results)
