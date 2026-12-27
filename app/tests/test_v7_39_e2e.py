"""V7-39 多形态一致性修复 e2e（14 道）。

S1 closed schema/fixtures/examples/errors/docs；S2 检查四形态 facts 不一致/缺失并定位；S3 fix-preview 两路
（authority 重投影 / manual 同时改）只读零写；S4 fix-apply confirm+human by+reason 只应用 preview changes、
旧值/摘要/receipt/history 留痕、写后复检、stale/重复 apply 零写；S5 tamper fail-closed、CLI/show/receipts/verify、
性能/回归/LF hygiene。纯 Python；MCP/Studio 如实未做。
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
from nf_app import form_consistency as fc  # noqa: E402
from nf_app.canonical import canonical_bytes, digest  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-39_FORM_CONSISTENCY_REPAIR_TOP_BENCHMARK.md"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
SCHEMA_DIR_FC = SCHEMA_DIR / "form_consistency"
FX_DIR = REPO / "app" / "fixtures" / "form_consistency"
FX_ROOT = FX_DIR / "root"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
FORMS = ("source", "long", "card", "qa")
SCHEMA_FILES = sorted([
    "nf-consistency-doc.schema.json", "nf-consistency-report.schema.json",
    "nf-consistency-fix-preview.schema.json", "nf-consistency-receipt.schema.json",
    "nf-consistency-receipts.schema.json", "nf-consistency-apply-result.schema.json",
    "nf-consistency-verify.schema.json",
])
SCHEMA_BY_ID = {
    "nf-consistency-doc/1": "nf-consistency-doc.schema.json",
    "nf-consistency-report/1": "nf-consistency-report.schema.json",
    "nf-consistency-fix-preview/1": "nf-consistency-fix-preview.schema.json",
    "nf-consistency-receipt/1": "nf-consistency-receipt.schema.json",
    "nf-consistency-receipts/1": "nf-consistency-receipts.schema.json",
    "nf-consistency-apply-result/1": "nf-consistency-apply-result.schema.json",
    "nf-consistency-verify/1": "nf-consistency-verify.schema.json",
}
FCO_EXIT = {"NF-FCO-001": 1, "NF-FCO-002": 2, "NF-FCO-003": 3,
            "NF-FCO-004": 1, "NF-FCO-005": 1, "NF-FCO-006": 3}
ALL_CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}

AT0 = "2026-12-19T12:00:00Z"
REASON = "对齐 source 事实"


# --------------------------------------------------------------------------- helpers
def _validator(name: str) -> Draft202012Validator:
    name = SCHEMA_BY_ID.get(name, name)
    if name not in VALIDATORS:
        schema = json.loads((SCHEMA_DIR_FC / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:8]], json.dumps(obj, ensure_ascii=False)[:1200])


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("form-consistency", "--root", str(root)) if human else ("--json", "form-consistency", "--root", str(root))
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
    assert res.returncode == FCO_EXIT[code], (code, res.returncode, FCO_EXIT[code])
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


def _doc_path(root: Path, form: str) -> Path:
    return root / "consistency-docs" / (form + ".json")


def _doc(root: Path, form: str) -> dict:
    return _load(_doc_path(root, form))


def _write_doc(root: Path, form: str, doc: dict) -> None:
    _doc_path(root, form).write_bytes(canonical_bytes(doc) + b"\n")


def _resign(doc: dict) -> dict:
    doc["doc_digest"] = digest({k: v for k, v in doc.items() if k != "doc_digest"})
    return doc


def _edit_doc(root: Path, form: str, mutate, *, resign: bool = True) -> dict:
    doc = _doc(root, form)
    mutate(doc)
    if resign:
        _resign(doc)
    _write_doc(root, form, doc)
    return doc


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)).replace("\\", "/"): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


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


def _diff_paths(a, b, prefix: str = "") -> set[str]:
    out: set[str] = set()
    if isinstance(a, dict) and isinstance(b, dict):
        for k in set(a) | set(b):
            if k not in a or k not in b:
                out.add(prefix + "/" + k)
            else:
                out |= _diff_paths(a[k], b[k], prefix + "/" + k)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            out |= _diff_paths(x, y, prefix + "/" + str(i))
    elif a != b:
        out.add(prefix)
    return out


def _manual_args(values: dict) -> list[str]:
    out: list[str] = []
    for f in FORMS:
        out += ["--manual", f + "=" + values[f]]
    return out


def _preview(root: Path, iid: str, *, mode: str = "authority", authority_form: str | None = "source",
             manual: dict | None = None) -> dict:
    args: list[str] = ["fix-preview", iid, "--mode", mode]
    if mode == "authority":
        args += ["--authority-form", str(authority_form)]
    else:
        args += _manual_args(manual or {})
    return _ok(_cli(root, *args), "nf-consistency-fix-preview/1")


def _apply(root: Path, iid: str, pv: dict, *, mode: str = "authority", authority_form: str | None = "source",
           manual: dict | None = None, confirm: bool = True, by: str | None = "human:alice",
           reason: str | None = REASON, at: str | None = AT0):
    args: list[str] = ["fix-apply", iid, "--mode", mode, "--preview-digest", pv["preview_digest"]]
    if mode == "authority":
        args += ["--authority-form", str(authority_form)]
    else:
        args += _manual_args(manual or {})
    if confirm:
        args += ["--confirm"]
    if by is not None:
        args += ["--by", by]
    if reason is not None:
        args += ["--reason", reason]
    if at is not None:
        args += ["--at", at]
    return _cli(root, *args)


def _apply_ok(root: Path, iid: str, *, mode: str = "authority", authority_form: str | None = "source",
              manual: dict | None = None, at: str = AT0, by: str = "human:alice",
              reason: str = REASON) -> tuple[dict, dict]:
    pv = _preview(root, iid, mode=mode, authority_form=authority_form, manual=manual)
    out = _ok(_apply(root, iid, pv, mode=mode, authority_form=authority_form, manual=manual,
                     by=by, reason=reason, at=at), "nf-consistency-apply-result/1")
    _schema("nf-consistency-receipt/1", out["receipt"])
    return pv, out


def _make_report_after_fix(root: Path) -> tuple[dict, list[dict]]:
    """把 fixture 的三个 issue 全按 authority=source 修完（确定性 at），返回最终报告与回执。"""
    recs: list[dict] = []
    for i, iid in enumerate(EXAMPLES["issue_ids"]):
        _, out = _apply_ok(root, iid, at="2026-12-19T12:00:0%dZ" % i)
        recs.append(out["receipt"])
    return _ok(_cli(root, "check"), "nf-consistency-report/1"), recs


# --------------------------------------------------------------------------- T01 schema / fixtures / examples / errors / docs
def test_01_schemas_fixtures_examples_errors_and_docs() -> None:
    assert sorted(p.name for p in SCHEMA_DIR_FC.glob("*.json")) == SCHEMA_FILES
    for name in SCHEMA_FILES:
        schema = json.loads((SCHEMA_DIR_FC / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        _all_closed(schema)
        assert "additionalProperties" in json.dumps(schema)
    # fixture root: exactly four docs, canonical LF, doc_digest recomputes and matches examples
    assert sorted(p.name for p in FX_DIR.iterdir()) == ["examples.json", "root"]
    assert sorted(p.name for p in (FX_ROOT / "consistency-docs").iterdir()) == sorted(f + ".json" for f in FORMS)
    assert not (FX_ROOT / "consistency-receipts").exists()
    assert EXAMPLES["schema"] == "nf-consistency-examples/1"
    for form in FORMS:
        raw = _doc_path(FX_ROOT, form).read_bytes()
        assert b"\r" not in raw and raw.endswith(b"\n")
        doc = _load(_doc_path(FX_ROOT, form))
        _schema("nf-consistency-doc/1", doc)
        assert doc["form"] == form and doc["id"] == "fcd_" + form
        assert doc["doc_digest"] == digest({k: v for k, v in doc.items() if k != "doc_digest"})
        assert doc["doc_digest"] == EXAMPLES["doc_digests"][form]
        assert raw == canonical_bytes(doc) + b"\n"
    # live read-only commands reproduce the examples digests
    rep = _ok(_cli(FX_ROOT, "check"), "nf-consistency-report/1")
    assert rep["id"] == EXAMPLES["report_id"] == "crs_35c999aefc7f6a3d"
    assert rep["report_digest"] == EXAMPLES["report_digest"]
    assert rep["consistent"] is EXAMPLES["consistent"] is False
    assert rep["counts"] == EXAMPLES["counts"] == {"docs": 4, "facts": 5, "issues": 3,
                                                  "value_mismatch": 2, "missing": 1}
    assert [i["id"] for i in rep["issues"]] == EXAMPLES["issue_ids"]
    assert {i["id"]: i["kind"] for i in rep["issues"]} == EXAMPLES["issue_kinds"]
    sh = _ok(_cli(FX_ROOT, "show"), "nf-consistency-report/1")
    assert sh == rep
    pv = _preview(FX_ROOT, "csi_price")
    assert pv["preview_digest"] == EXAMPLES["preview_price_authority_source_digest"]
    assert _preview(FX_ROOT, "csi_launch_date")["preview_digest"] == EXAMPLES["preview_launch_date_authority_source_digest"]
    assert _preview(FX_ROOT, "csi_support_level")["preview_digest"] == EXAMPLES["preview_support_level_authority_source_digest"]
    assert _preview(FX_ROOT, "csi_price", mode="manual", manual={f: "209" for f in FORMS})["preview_digest"] \
        == EXAMPLES["preview_price_manual_209_digest"]
    # error registry: NF-FCO-001..006 appended once with declared exits
    codes = [c["code"] for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]]
    assert len(codes) == len(set(codes))
    for code, exit_code in FCO_EXIT.items():
        assert codes.count(code) == 1, code
        assert ALL_CODES[code]["exit"] == exit_code, code
        assert ALL_CODES[code]["severity"] == "error"
        assert ALL_CODES[code]["message"] and ALL_CODES[code]["fix"]
    # docs: CLI §101 present with all verbs; plan §10 progress recorded; MCP/Studio honest not done
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    assert "## 101. `nf form-consistency`" in cli_text
    sec = cli_text.split("## 101. `nf form-consistency`", 1)[1]
    for verb in ("check", "show", "fix-preview", "fix-apply", "receipts", "verify"):
        assert verb in sec, verb
    for key in ("nf-consistency-doc/1", "nf-consistency-report/1", "nf-consistency-fix-preview/1",
                "nf-consistency-receipt/1", "NF-FCO-001", "NF-FCO-006", "test_v7_39_e2e.py"):
        assert key in sec, key
    assert "MCP/Studio" in sec and "未接" in sec
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "V7-39" in plan_text
    assert "14/14" in plan_text or "14 道通过" in plan_text


# --------------------------------------------------------------------------- T02 consistent clean passes
def test_02_consistent_clean_passes_check_and_verify(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    report, recs = _make_report_after_fix(root)
    assert report["consistent"] is True and report["issues"] == []
    assert report["counts"] == {"docs": 4, "facts": 5, "issues": 0, "value_mismatch": 0, "missing": 0}
    assert all(f["consistent"] is True for f in report["facts"].values())
    assert report["report_digest"] == EXAMPLES["post_fix_report_digest"]
    assert report["id"] == EXAMPLES["post_fix_report_id"]
    assert [r["receipt_digest"] for r in recs] == EXAMPLES["simulated_fix_receipt_digests"]
    for form in FORMS:
        doc = _doc(root, form)
        _schema("nf-consistency-doc/1", doc)
        assert doc["facts"]["product_name"] == "星桥 3.0"
        assert doc["facts"]["launch_date"] == "2026-12-01"
        assert doc["facts"]["price"] == "199"
        assert doc["facts"]["support_level"] == "standard"
        assert doc["facts"]["release_channel"] == "GA"
    assert all(root.joinpath("consistency-receipts", r["id"] + ".json").is_file() for r in recs)
    vr = _ok(_cli(root, "verify"), "nf-consistency-verify/1")
    assert vr["verified"] is True and vr["consistent"] is True
    assert vr["scope"] == {"kind": "all", "target": None}
    assert vr["counts"] == {"docs": 4, "facts": 5, "issues": 0, "receipts": 3}
    assert vr["issue_ids"] == [] and vr["artifact_digest"] is None
    assert vr["report_digest"] == report["report_digest"]
    assert set(vr["checks"]) == {"docs-closed", "docs-digests", "consistency", "receipts-closed",
                                 "receipts-digests", "receipts-unique-previews"}
    before = _tree(root)
    again = _ok(_cli(root, "check"), "nf-consistency-report/1")
    assert again["report_digest"] == report["report_digest"] and _tree(root) == before
    assert _ok(_cli(root, "verify"), "nf-consistency-verify/1")["verify_digest"] == vr["verify_digest"]


# --------------------------------------------------------------------------- T03 mismatch detection with locations
def test_03_mismatch_and_missing_detected_with_locations(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    rep = _ok(_cli(root, "check"), "nf-consistency-report/1")
    assert rep["consistent"] is False and len(rep["issues"]) == 3
    assert [i["id"] for i in rep["issues"]] == ["csi_launch_date", "csi_price", "csi_support_level"]
    by_id = {i["id"]: i for i in rep["issues"]}
    # value_mismatch: price has two distinct values on card/qa vs source/long
    price = by_id["csi_price"]
    assert price["fact"] == "price" and price["kind"] == "value_mismatch"
    assert price["distinct_values"] == ["199", "99"]
    assert [e["form"] for e in price["forms"]] == list(FORMS)
    for e in price["forms"]:
        assert e["path"] == "consistency-docs/" + e["form"] + ".json"
        assert e["pointer"] == "/facts/price"
        assert e["digest"] == digest(e["value"])
        assert e["digest"] == digest(_doc(root, e["form"])["facts"]["price"])
        assert e["value"] == _doc(root, e["form"])["facts"]["price"]
    assert {e["form"]: e["value"] for e in price["forms"]} == {"source": "199", "long": "199", "card": "99", "qa": "99"}
    # value_mismatch: launch_date differs only in card
    launch = by_id["csi_launch_date"]
    assert launch["kind"] == "value_mismatch" and launch["distinct_values"] == ["2026-12-01", "2026-12-05"]
    lv = {e["form"]: e["value"] for e in launch["forms"]}
    assert lv == {"source": "2026-12-01", "long": "2026-12-01", "card": "2026-12-05", "qa": "2026-12-01"}
    # missing: qa lacks support_level -> value null, pointer still the would-be field, digest( null )
    sup = by_id["csi_support_level"]
    assert sup["kind"] == "missing" and sup["distinct_values"] == ["standard"]
    sv = {e["form"]: e["value"] for e in sup["forms"]}
    assert sv == {"source": "standard", "long": "standard", "card": "standard", "qa": None}
    qa = next(e for e in sup["forms"] if e["form"] == "qa")
    assert qa["pointer"] == "/facts/support_level" and qa["digest"] == digest(None)
    assert "support_level" not in _doc(root, "qa")["facts"]
    # multi-fact visibility: agreeing facts are consistent, not issues
    assert rep["facts"]["product_name"]["consistent"] is True
    assert rep["facts"]["release_channel"]["consistent"] is True
    assert {"csi_product_name", "csi_release_channel"} & {i["id"] for i in rep["issues"]} == set()
    assert rep["facts"]["price"]["consistent"] is False
    assert rep["facts"]["support_level"]["values"]["qa"] is None
    assert _tree(root) == before  # check read-only: zero write
    # check does not hard-fail; verify does (005) with result carrying issue ids
    rv = _err(_cli(root, "verify"), "NF-FCO-005")
    _schema("nf-consistency-verify/1", rv["result"])
    assert rv["result"]["verified"] is False and rv["result"]["consistent"] is False
    assert rv["result"]["issue_ids"] == ["csi_launch_date", "csi_price", "csi_support_level"]
    assert _tree(root) == before


# --------------------------------------------------------------------------- T04 authority reproject preview
def test_04_authority_reproject_preview_changes_diff_digest(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    pv = _preview(root, "csi_price", mode="authority", authority_form="source")
    assert pv["schema"] == "nf-consistency-fix-preview/1"
    assert pv["mode"] == "authority" and pv["authority_form"] == "source" and pv["manual"] is None
    assert pv["fact"] == "price" and pv["issue_id"] == "csi_price"
    assert pv["report_id"] == EXAMPLES["report_id"] and pv["report_digest"] == EXAMPLES["report_digest"]
    # only the mismatching forms are projected; authority source and already-equal long are untouched
    assert pv["changes"] == [
        {"form": "card", "path": "consistency-docs/card.json", "pointer": "/facts/price", "fact": "price",
         "old": "99", "new": "199"},
        {"form": "qa", "path": "consistency-docs/qa.json", "pointer": "/facts/price", "fact": "price",
         "old": "99", "new": "199"},
    ]
    assert pv["affected"] == [
        {"form": "card", "path": "consistency-docs/card.json", "pointer": "/facts/price"},
        {"form": "qa", "path": "consistency-docs/qa.json", "pointer": "/facts/price"},
    ]
    assert {b["form"]: b["doc_digest"] for b in pv["base"]} == EXAMPLES["doc_digests"]
    assert '"99"' in pv["diff"] and '"199"' in pv["diff"] and "+++ b/consistency-docs/card.json" in pv["diff"]
    assert "+++ b/consistency-docs/qa.json" in pv["diff"]
    assert pv["diff"].startswith("--- a/consistency-docs/card.json\n+++ b/consistency-docs/card.json\n@@ /facts/price @@\n-")
    # digest is content-derived, deterministic across repeats and path spelling
    pv2 = _preview(root, "csi_price", mode="authority", authority_form="source")
    assert pv2 == pv and pv2["preview_digest"] == EXAMPLES["preview_price_authority_source_digest"]
    assert pv["preview_digest"] == digest({k: v for k, v in pv.items() if k != "preview_digest"})
    assert _preview(root, "csi_price", mode="authority", authority_form="long")["preview_digest"] != pv["preview_digest"]
    # a non-source authority: card's launch_date (2026-12-05) reprojects source/long/qa
    pc = _preview(root, "csi_launch_date", mode="authority", authority_form="card")
    assert pc["authority_form"] == "card"
    assert [(c["form"], c["old"], c["new"]) for c in pc["changes"]] == [
        ("source", "2026-12-01", "2026-12-05"),
        ("long", "2026-12-01", "2026-12-05"),
        ("qa", "2026-12-01", "2026-12-05"),
    ]
    assert "card" not in [c["form"] for c in pc["changes"]]
    # missing fact: qa gains the field (old=null) under authority source
    ps = _preview(root, "csi_support_level", mode="authority", authority_form="source")
    assert ps["changes"] == [{"form": "qa", "path": "consistency-docs/qa.json", "pointer": "/facts/support_level",
                              "fact": "support_level", "old": None, "new": "standard"}]
    assert '+"standard"' in ps["diff"] and '"-standard"' not in ps["diff"] and ps["diff"].count("\n-") == 0
    assert _tree(root) == before


# --------------------------------------------------------------------------- T05 manual preview
def test_05_manual_preview_simultaneous_multi_form_changes(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    vals = {f: "209" for f in FORMS}
    pv = _preview(root, "csi_price", mode="manual", manual=vals)
    assert pv["mode"] == "manual" and pv["authority_form"] is None and pv["manual"] == vals
    assert [c["form"] for c in pv["changes"]] == list(FORMS)
    assert [(c["old"], c["new"]) for c in pv["changes"]] == [
        ("199", "209"), ("199", "209"), ("99", "209"), ("99", "209")]
    assert all(c["pointer"] == "/facts/price" and c["fact"] == "price" for c in pv["changes"])
    assert [a["form"] for a in pv["affected"]] == list(FORMS)
    for form in FORMS:
        assert "-" + json.dumps(_doc(root, form)["facts"]["price"]) in pv["diff"]
        assert '+"209"' in pv["diff"]
    assert pv["preview_digest"] == EXAMPLES["preview_price_manual_209_digest"]
    assert pv["preview_digest"] == digest({k: v for k, v in pv.items() if k != "preview_digest"})
    assert _preview(root, "csi_price", mode="manual", manual=vals)["preview_digest"] == pv["preview_digest"]
    # manual can also fill a missing field while changing the others
    vals2 = {f: "premier" for f in FORMS}
    ps = _preview(root, "csi_support_level", mode="manual", manual=vals2)
    assert ps["manual"] == vals2 and ps["authority_form"] is None
    assert [(c["form"], c["old"], c["new"]) for c in ps["changes"]] == [
        ("source", "standard", "premier"), ("long", "standard", "premier"),
        ("card", "standard", "premier"), ("qa", None, "premier")]
    assert '+"premier"' in ps["diff"] and '"-premier"' not in ps["diff"]
    # keeping the common value with no change to existing forms still changes only the missing form (qa)
    vals3 = {f: "standard" for f in FORMS}
    ps3 = _preview(root, "csi_support_level", mode="manual", manual=vals3)
    assert [(c["form"], c["old"], c["new"]) for c in ps3["changes"]] == [("qa", None, "standard")]
    assert _tree(root) == before


# --------------------------------------------------------------------------- T06 preview zero write
def test_06_preview_and_invalid_preview_are_read_only(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    docs_before = {f: _doc_path(root, f).read_bytes() for f in FORMS}
    calls = [
        ("fix-preview", "csi_launch_date", "--mode", "authority", "--authority-form", "source"),
        ("fix-preview", "csi_price", "--mode", "authority", "--authority-form", "source"),
        ("fix-preview", "csi_support_level", "--mode", "authority", "--authority-form", "source"),
        ("fix-preview", "csi_price", "--mode", "manual", "--manual", "source=209", "--manual", "long=209",
         "--manual", "card=209", "--manual", "qa=209"),
        ("fix-preview", "csi_support_level", "--mode", "manual", "--manual", "source=premier", "--manual", "long=premier",
         "--manual", "card=premier", "--manual", "qa=premier"),
    ]
    for c in calls:
        out = _ok(_cli(root, *c))
        assert out["schema"] == "nf-consistency-fix-preview/1"
    # rejected previews are also zero-write
    for c, code in [
        (("fix-preview", "csi_price", "--mode", "authority", "--authority-form", "nope"), "NF-FCO-001"),
        (("fix-preview", "csi_price", "--mode", "manual", "--manual", "source=209"), "NF-FCO-001"),
        (("fix-preview", "csi_missing", "--mode", "authority", "--authority-form", "source"), "NF-FCO-002"),
    ]:
        _err(_cli(root, *c), code)
    assert _tree(root) == before
    assert {f: _doc_path(root, f).read_bytes() for f in FORMS} == docs_before
    assert not (root / "consistency-receipts").exists()
    # also zero new files for a few more read-only faces
    _ok(_cli(root, "check"))
    assert _tree(root) == before


def _save_tmp_json(tmp_path: Path, name: str, obj) -> Path:
    p = tmp_path / name
    _writej(p, obj)
    return p


# --------------------------------------------------------------------------- T07 apply authority -> target issue gone
def test_07_apply_authority_reprojects_only_target_and_rechecks(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    pv = _preview(root, "csi_launch_date", mode="authority", authority_form="source")
    # apply via a saved preview artifact (closed/digest/base validated)
    pv_path = _save_tmp_json(tmp_path, "preview.json", pv)
    out = _ok(run_cli("--json", "form-consistency", "--root", str(root), "fix-apply", "--preview", str(pv_path),
                      "--confirm", "--by", "human:alice", "--reason", REASON, "--at", AT0),
              "nf-consistency-apply-result/1")
    _schema("nf-consistency-receipt/1", out["receipt"])
    assert out["applied"] is True and out["idempotent"] is False
    assert out["action"] == "fix-apply" and out["target_issue_eliminated"] is True
    assert out["preview_digest"] == pv["preview_digest"]
    assert out["consistent"] is False and out["remaining_issue_ids"] == ["csi_price", "csi_support_level"]
    assert out["apply_digest"] == digest({k: v for k, v in out.items() if k != "apply_digest"})
    rec = out["receipt"]
    assert rec["schema"] == "nf-consistency-receipt/1" and rec["issue_id"] == "csi_launch_date"
    assert rec["preview_digest"] == pv["preview_digest"] and rec["fact"] == "launch_date"
    assert rec["mode"] == "authority" and rec["authority_form"] == "source" and rec["manual"] is None
    assert rec["by"] == "human:alice" and rec["reason"] == REASON and rec["applied_at"] == AT0
    assert rec["changes"] == pv["changes"] and rec["diff"] == pv["diff"]
    assert rec["changes"] == [{"form": "card", "path": "consistency-docs/card.json",
                               "pointer": "/facts/launch_date", "fact": "launch_date",
                               "old": "2026-12-05", "new": "2026-12-01"}]
    assert rec["before"] == [{"form": "card", "path": "consistency-docs/card.json",
                              "doc_digest": EXAMPLES["doc_digests"]["card"]}]
    after_tree = _tree(root)
    card_after = _doc(root, "card")
    assert card_after["doc_digest"] == digest({k: v for k, v in card_after.items() if k != "doc_digest"})
    assert card_after["doc_digest"] != EXAMPLES["doc_digests"]["card"]
    assert rec["after"] == [{"form": "card", "path": "consistency-docs/card.json",
                             "doc_digest": card_after["doc_digest"]}]
    assert rec["receipt_digest"] == digest({k: v for k, v in rec.items() if k != "receipt_digest"})
    assert rec["id"] == "cfr_" + digest({k: v for k, v in rec.items() if k not in ("id", "receipt_digest")})[:16]
    assert out["receipt_path"] == "consistency-receipts/" + rec["id"] + ".json"
    rec_bytes = (root / out["receipt_path"]).read_bytes()
    assert rec_bytes == canonical_bytes(rec) + b"\n" and b"\r" not in rec_bytes
    # only card changed; source/long/qa byte-identical to baseline
    for form in ("source", "long", "qa"):
        assert after_tree["consistency-docs/" + form + ".json"] == before["consistency-docs/" + form + ".json"]
    # card differs ONLY at /facts/launch_date and /doc_digest
    card_before = json.loads(before["consistency-docs/card.json"].decode("utf-8"))
    assert _diff_paths(card_before, card_after) == {"/facts/launch_date", "/doc_digest"}
    assert card_after["title"] == card_before["title"]
    assert card_after["facts"]["price"] == "99" and card_after["facts"]["launch_date"] == "2026-12-01"
    # recheck: target issue eliminated, remaining issues untouched
    rep = _ok(_cli(root, "check"), "nf-consistency-report/1")
    assert rep["report_digest"] == out["after_report"]["report_digest"] == rec["recheck"]["report_digest"]
    assert rep["id"] == rec["recheck"]["report_id"]
    assert [i["id"] for i in rep["issues"]] == ["csi_price", "csi_support_level"]
    assert rep["issues"] == out["after_report"]["issues"]
    assert rec["recheck"]["target_issue_eliminated"] is True and rec["recheck"]["consistent"] is False
    assert rep["facts"]["launch_date"]["consistent"] is True
    # new receipt file + changed card doc are the only new/changed tree members
    changed = {k for k in set(before) | set(after_tree) if before.get(k) != after_tree.get(k)}
    assert changed == {"consistency-docs/card.json", out["receipt_path"]}


# --------------------------------------------------------------------------- T08 old values / receipt history preserved
def test_08_old_values_and_receipt_history_preserved(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    _, out1 = _apply_ok(root, "csi_price", at="2026-12-19T12:00:01Z", reason="以 source 为准重投影价格")
    r1 = out1["receipt"]
    assert r1["changes"] == [
        {"form": "card", "path": "consistency-docs/card.json", "pointer": "/facts/price", "fact": "price", "old": "99", "new": "199"},
        {"form": "qa", "path": "consistency-docs/qa.json", "pointer": "/facts/price", "fact": "price", "old": "99", "new": "199"},
    ]
    assert [b["form"] for b in r1["before"]] == ["card", "qa"]
    assert [e["doc_digest"] for e in r1["before"]] == [EXAMPLES["doc_digests"]["card"], EXAMPLES["doc_digests"]["qa"]]
    assert all(b["doc_digest"] != a["doc_digest"] for b, a in zip(r1["before"], r1["after"]))
    assert _doc(root, "card")["facts"]["price"] == "199" and _doc(root, "qa")["facts"]["price"] == "199"
    # receipt persists on disk; receipts/show return the same validated record with old values intact
    r1_bytes = (root / out1["receipt_path"]).read_bytes()
    lst = _ok(_cli(root, "receipts"), "nf-consistency-receipts/1")
    assert lst["counts"] == {"receipts": 1} and lst["receipts"] == [r1]
    assert lst["receipts_digest"] == digest({k: v for k, v in lst.items() if k != "receipts_digest"})
    shown = _ok(_cli(root, "show", r1["id"]), "nf-consistency-receipt/1")
    assert shown == r1 and shown["changes"][0]["old"] == "99"
    # history accumulates: second apply appends a second receipt, first receipt bytes untouched
    _, out2 = _apply_ok(root, "csi_support_level", at="2026-12-19T12:00:02Z")
    r2 = out2["receipt"]
    assert (root / out1["receipt_path"]).read_bytes() == r1_bytes
    lst2 = _ok(_cli(root, "receipts"), "nf-consistency-receipts/1")
    assert [r["id"] for r in lst2["receipts"]] == [r1["id"], r2["id"]]
    assert lst2["counts"] == {"receipts": 2}
    assert lst2["receipts"][0] == r1
    assert r2["changes"] == [{"form": "qa", "path": "consistency-docs/qa.json", "pointer": "/facts/support_level",
                              "fact": "support_level", "old": None, "new": "standard"}]
    assert r2["before"] == [{"form": "qa", "path": "consistency-docs/qa.json",
                             "doc_digest": r1["after"][1]["doc_digest"]}]
    assert r2["recheck"]["remaining_issue_ids"] == ["csi_launch_date"]
    # third apply -> consistent, full history still there with all old values
    _, out3 = _apply_ok(root, "csi_launch_date", at="2026-12-19T12:00:03Z")
    assert out3["consistent"] is True and out3["remaining_issue_ids"] == [] and out3["after_report"]["issues"] == []
    lst3 = _ok(_cli(root, "receipts"), "nf-consistency-receipts/1")
    assert [r["id"] for r in lst3["receipts"]] == [r1["id"], r2["id"], out3["receipt"]["id"]]
    assert lst3["receipts"][0]["changes"][0]["old"] == "99" and lst3["receipts"][1]["changes"][0]["old"] is None
    assert _ok(_cli(root, "verify"), "nf-consistency-verify/1")["counts"]["receipts"] == 3
    assert _ok(_cli(root, "show", r1["id"]), "nf-consistency-receipt/1") == r1


# --------------------------------------------------------------------------- T09 only targeted fields changed
def test_09_only_targeted_facts_fields_change(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    docs_before = {f: _doc(root, f) for f in FORMS}
    # manual apply on price: all four docs change, but each differs ONLY at /facts/price + /doc_digest
    vals = {f: "209" for f in FORMS}
    pv, out = _apply_ok(root, "csi_price", mode="manual", manual=vals, at="2026-12-19T12:00:00Z")
    rec = out["receipt"]
    assert rec["mode"] == "manual" and rec["manual"] == vals and rec["authority_form"] is None
    assert [c["form"] for c in rec["changes"]] == list(FORMS)
    assert [b["form"] for b in rec["before"]] == list(FORMS)
    assert [a["form"] for a in rec["after"]] == list(FORMS)
    for form in FORMS:
        after = _doc(root, form)
        assert after["facts"]["price"] == "209"
        assert _diff_paths(docs_before[form], after) == {"/facts/price", "/doc_digest"}, form
        assert after["title"] == docs_before[form]["title"] and after["id"] == docs_before[form]["id"]
        assert after["schema"] == docs_before[form]["schema"] and after["form"] == form
        for k in docs_before[form]["facts"]:
            if k != "price":
                assert after["facts"][k] == docs_before[form]["facts"][k], (form, k)
        assert after["doc_digest"] == digest({k: v for k, v in after.items() if k != "doc_digest"})
        assert after["doc_digest"] != docs_before[form]["doc_digest"]
    # untouched issue (launch_date / support_level) facts and forms stayed as they were
    assert _doc(root, "card")["facts"]["launch_date"] == "2026-12-05"
    assert "support_level" not in _doc(root, "qa")["facts"]
    # no other files: exactly 4 doc changes + 1 receipt
    assert sorted(p.name for p in (root / "consistency-receipts").iterdir()) == [rec["id"] + ".json"]
    assert sorted(p.name for p in (root / "consistency-docs").iterdir()) == sorted(f + ".json" for f in FORMS)
    rep = _ok(_cli(root, "check"), "nf-consistency-report/1")
    assert [i["id"] for i in rep["issues"]] == ["csi_launch_date", "csi_support_level"]
    assert all(i["id"] != "csi_price" for i in rep["issues"])


# --------------------------------------------------------------------------- T10 manual apply -> consistent
def test_10_manual_apply_then_remaining_fixes_reach_consistent(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    vals = {f: "209" for f in FORMS}
    pv, out = _apply_ok(root, "csi_price", mode="manual", manual=vals, at="2026-12-19T12:00:00Z")
    assert pv["manual"] == vals
    rec = out["receipt"]
    assert rec["mode"] == "manual" and rec["manual"] == vals
    assert len(rec["changes"]) == 4 and all(c["new"] == "209" for c in rec["changes"])
    assert out["consistent"] is False and "csi_price" not in out["remaining_issue_ids"]
    rep = _ok(_cli(root, "check"), "nf-consistency-report/1")
    assert "csi_price" not in [i["id"] for i in rep["issues"]]
    assert all(_doc(root, f)["facts"]["price"] == "209" for f in FORMS)
    assert rep["facts"]["price"]["consistent"] is True
    # remaining issues resolved through both paths; end state is consistent and verify passes
    _apply_ok(root, "csi_launch_date", at="2026-12-19T12:00:01Z")
    _apply_ok(root, "csi_support_level", at="2026-12-19T12:00:02Z")
    final = _ok(_cli(root, "check"), "nf-consistency-report/1")
    assert final["consistent"] is True and final["issues"] == []
    assert all(f["consistent"] is True for f in final["facts"].values())
    for form in FORMS:
        assert _doc(root, form)["facts"]["price"] == "209"
        assert _doc(root, form)["facts"]["launch_date"] == "2026-12-01"
        assert _doc(root, form)["facts"]["support_level"] == "standard"
    vr = _ok(_cli(root, "verify"), "nf-consistency-verify/1")
    assert vr["verified"] is True and vr["consistent"] is True and vr["issue_ids"] == []
    assert vr["counts"] == {"docs": 4, "facts": 5, "issues": 0, "receipts": 3}
    assert vr["report_digest"] == final["report_digest"]
    rs = _ok(_cli(root, "receipts"), "nf-consistency-receipts/1")
    assert [r["mode"] for r in rs["receipts"]] == ["manual", "authority", "authority"]


# --------------------------------------------------------------------------- T11 invalid / missing input rejection
def test_11_invalid_and_missing_inputs_rejected_zero_write(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    pv_price = _preview(root, "csi_price")
    vals = {f: "209" for f in FORMS}
    # --- fix-preview invalid combinations -> 001 / 002, zero write
    preview_bad: list[tuple[list[str], str]] = [
        (["fix-preview", "csi_price", "--mode", "authority", "--authority-form", "source", "--manual", "source=1"], "NF-FCO-001"),
        (["fix-preview", "csi_price", "--mode", "manual", "--authority-form", "source"] + _manual_args(vals), "NF-FCO-001"),
        (["fix-preview", "csi_price", "--mode", "authority", "--authority-form", "source", "--manual", "source=1", "--manual", "long=1", "--manual", "card=1", "--manual", "qa=1"], "NF-FCO-001"),
        (["fix-preview", "csi_price", "--mode", "authority", "--authority-form", "nope"], "NF-FCO-001"),
        (["fix-preview", "csi_price", "--mode", "authority"], "NF-FCO-001"),
        (["fix-preview", "csi_price", "--mode", "manual", "--manual", "source=209", "--manual", "long=209", "--manual", "card=209"], "NF-FCO-001"),
        (["fix-preview", "csi_price", "--mode", "manual", "--manual", "source=209", "--manual", "long=209", "--manual", "card=209", "--manual", "qa=209x"], "NF-FCO-001"),
        (["fix-preview", "csi_price", "--mode", "manual", "--manual", "source=209", "--manual", "long=209", "--manual", "card=209", "--manual", "qa=210"], "NF-FCO-001"),
        (["fix-preview", "csi_price", "--mode", "manual", "--manual", "source=209", "--manual", "long=209", "--manual", "card=209", "--manual", "qa=209", "--manual", "source=209"], "NF-FCO-001"),
        (["fix-preview", "csi_price", "--mode", "manual", "--manual", "source=209", "--manual", "long=209", "--manual", "card=209", "--manual", "qa=209", "--manual", "other=209"], "NF-FCO-001"),
        (["fix-preview", "csi_support_level", "--mode", "authority", "--authority-form", "qa"], "NF-FCO-001"),
        (["fix-preview", "csi_price", "--mode", "manual", "--manual", "source=209", "--manual", "long=209", "--manual", "card=209", "--manual", "qa="], "NF-FCO-001"),
        (["fix-preview", "csi_nope", "--mode", "authority", "--authority-form", "source"], "NF-FCO-002"),
        (["fix-preview", "--mode", "authority", "--authority-form", "source"], "NF-E-003"),
    ]
    for args, code in preview_bad:
        res = _cli(root, *args) if code.startswith("NF-FCO") else run_cli("--json", "form-consistency", "--root", str(root), *args)
        if code.startswith("NF-FCO"):
            _err(res, code)
        else:
            assert res.returncode != 0 and res.envelope()["ok"] is False
    # --- fix-apply write gates / identity / preview digest -> reject, zero write
    _err(_apply(root, "csi_price", pv_price, confirm=False), "NF-FCO-004")
    for by in (None, "alice", "human:", "human:a b", "human:a:b", "bot:alice", "HUMAN:alice"):
        _err(_apply(root, "csi_price", pv_price, by=by), "NF-FCO-001")
    for reason in (None, "", "   ", "\n\t"):
        _err(_apply(root, "csi_price", pv_price, reason=reason), "NF-FCO-001")
    good_kw = dict(mode="authority", authority_form="source")
    base_args = ["fix-apply", "csi_price", "--mode", "authority", "--authority-form", "source", "--confirm",
                 "--by", "human:alice", "--reason", REASON]
    _err(_cli(root, *base_args), "NF-FCO-001")  # missing preview digest
    _err(_cli(root, *base_args, "--preview-digest", "0" * 64), "NF-FCO-006")  # wrong digest -> stale
    _err(_cli(root, *base_args, "--preview-digest", "nothex"), "NF-FCO-001")
    _err(_cli(root, *base_args, "--preview-digest", pv_price["preview_digest"], "--at", "not-a-time"), "NF-FCO-001")
    # wrong selection paired with price preview digest -> stale (recomputed digest differs) zero write
    _err(_cli(root, "fix-apply", "csi_price", "--mode", "authority", "--authority-form", "card",
              "--preview-digest", pv_price["preview_digest"], "--confirm", "--by", "human:alice", "--reason", REASON),
         "NF-FCO-006")
    _err(_cli(root, "fix-apply", "csi_nope", "--mode", "authority", "--authority-form", "source",
              "--preview-digest", pv_price["preview_digest"], "--confirm", "--by", "human:alice", "--reason", REASON),
         "NF-FCO-002")
    # preview artifact tamper/missing inputs
    pvp = _save_tmp_json(tmp_path, "pv.json", pv_price)
    _err(run_cli("--json", "form-consistency", "--root", str(root), "fix-apply", "--preview", str(pvp), "--confirm",
                 "--by", "human:alice", "--reason", REASON, "--mode", "manual"), "NF-FCO-001")
    _err(run_cli("--json", "form-consistency", "--root", str(root), "fix-apply", "--preview", str(tmp_path / "nope.json"),
                 "--confirm", "--by", "human:alice", "--reason", REASON), "NF-FCO-002")
    # verify args / missing docs
    _err(_cli(root, "verify", "--report", str(pvp), "--preview", str(pvp)), "NF-FCO-001")
    _err(_cli(root, "verify", "--report", str(tmp_path / "nope.json")), "NF-FCO-002")
    _err(_cli(root, "verify", "--preview", str(tmp_path / "nope.json")), "NF-FCO-002")
    _err(_cli(root, "show", "cfr_" + "0" * 16), "NF-FCO-002")
    _err(_cli(tmp_path / "nosuchroot", "check"), "NF-FCO-002")
    assert _tree(root) == before
    # missing single form doc -> 002 zero write
    root2 = _fresh(tmp_path, "root2")
    (root2 / "consistency-docs" / "card.json").unlink()
    before2 = _tree(root2)
    _err(_cli(root2, "check"), "NF-FCO-002")
    _err(_cli(root2, "verify"), "NF-FCO-002")
    _err(_cli(root2, "fix-preview", "csi_price", "--mode", "authority", "--authority-form", "source"), "NF-FCO-002")
    assert _tree(root2) == before2


# --------------------------------------------------------------------------- T12 stale / repeated apply / doc change
def test_12_repeat_apply_stale_and_doc_change_invalidates_preview(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    pv = _preview(root, "csi_price")
    out = _ok(_apply(root, "csi_price", pv), "nf-consistency-apply-result/1")
    after_apply = _tree(root)
    # repeated apply with the same digest -> 006 stale, zero write (no second receipt)
    _err(_apply(root, "csi_price", pv), "NF-FCO-006")
    assert _tree(root) == after_apply
    # repeated apply through a saved preview artifact -> also 006 stale, zero write
    pvp = _save_tmp_json(tmp_path, "applied.json", pv)
    _err(run_cli("--json", "form-consistency", "--root", str(root), "fix-apply", "--preview", str(pvp), "--confirm",
                 "--by", "human:alice", "--reason", REASON), "NF-FCO-006")
    assert _tree(root) == after_apply
    assert len(list((root / "consistency-receipts").glob("*.json"))) == 1
    # stale after a valid (re-signed) edit of another form / field: old preview digest no longer applies
    root2 = _fresh(tmp_path, "root2")
    pv2 = _preview(root2, "csi_launch_date")
    report_old = _ok(_cli(root2, "check"), "nf-consistency-report/1")
    rp = _save_tmp_json(tmp_path, "old_report.json", report_old)
    pp = _save_tmp_json(tmp_path, "old_preview.json", pv2)
    assert _ok(_cli(root2, "verify", "--report", str(rp)), "nf-consistency-verify/1")["scope"]["kind"] == "report"
    assert _ok(_cli(root2, "verify", "--preview", str(pp)), "nf-consistency-verify/1")["scope"]["kind"] == "preview"
    _edit_doc(root2, "source", lambda d: d["facts"].__setitem__("release_channel", "GA+"))
    before_apply = _tree(root2)
    _err(_apply(root2, "csi_launch_date", pv2), "NF-FCO-006")
    assert _tree(root2) == before_apply
    # old report/preview artifacts are now stale (006), not silently accepted
    _err(_cli(root2, "verify", "--report", str(rp)), "NF-FCO-006")
    _err(_cli(root2, "verify", "--preview", str(pp)), "NF-FCO-006")
    _err(run_cli("--json", "form-consistency", "--root", str(root2), "fix-apply", "--preview", str(pp), "--confirm",
                 "--by", "human:alice", "--reason", REASON), "NF-FCO-006")
    assert _tree(root2) == before_apply
    # fresh preview reflects the changed source doc digest and applies cleanly; unrelated edit stays
    pv_new = _preview(root2, "csi_launch_date")
    assert pv_new["preview_digest"] != pv2["preview_digest"]
    assert pv_new["base"] != pv2["base"]
    out2 = _ok(_apply(root2, "csi_launch_date", pv_new), "nf-consistency-apply-result/1")
    assert out2["receipt"]["changes"] == pv2["changes"]  # same target value, new base
    assert _doc(root2, "source")["facts"]["release_channel"] == "GA+"
    assert _doc(root2, "card")["facts"]["launch_date"] == "2026-12-01"
    assert "csi_launch_date" not in [i["id"] for i in out2["after_report"]["issues"]]
    # stale after an un-signed edit of a doc -> tamper 003, zero write
    root3 = _fresh(tmp_path, "root3")
    pv3 = _preview(root3, "csi_price")
    _edit_doc(root3, "card", lambda d: d["facts"].__setitem__("price", "77"), resign=False)
    bad_tree = _tree(root3)
    _err(_apply(root3, "csi_price", pv3), "NF-FCO-003")
    _err(_cli(root3, "check"), "NF-FCO-003")
    _err(_cli(root3, "fix-preview", "csi_price", "--mode", "authority", "--authority-form", "source"), "NF-FCO-003")
    assert _tree(root3) == bad_tree


# --------------------------------------------------------------------------- T13 tamper fail-closed
def test_13_tamper_fail_closed_report_preview_receipt_doc(tmp_path: Path) -> None:
    # (a) doc changed without re-sign -> 003 on every reading face, zero write
    root = _fresh(tmp_path)
    baseline = _tree(root)
    cardf = _doc_path(root, "card")
    orig_card = cardf.read_bytes()
    d = _load(cardf)
    d["facts"]["price"] = "77"
    cardf.write_bytes(canonical_bytes(d) + b"\n")
    for call in [("check",), ("show",), ("fix-preview", "csi_price", "--mode", "authority", "--authority-form", "source"),
                 ("verify",)]:
        _err(_cli(root, *call), "NF-FCO-003")
    # receipts only reads the receipt ledger (docs are not consulted); still no receipts yet
    assert _ok(_cli(root, "receipts"), "nf-consistency-receipts/1")["counts"] == {"receipts": 0}
    _err(run_cli("--json", "form-consistency", "--root", str(root), "fix-apply", "csi_price", "--mode", "authority",
                 "--authority-form", "source", "--preview-digest", "0" * 64, "--confirm", "--by", "human:alice",
                 "--reason", REASON), "NF-FCO-003")
    assert _tree(root) == baseline or _tree(root)["consistency-docs/card.json"] != orig_card
    cardf.write_bytes(orig_card)
    assert _tree(root) == baseline
    # (b) self-signed forged doc (extra closed-violating field / wrong id / wrong form) -> 003
    for mutate in (lambda x: x.__setitem__("extra", 1),
                   lambda x: x.__setitem__("form", "long"),
                   lambda x: x.__setitem__("id", "fcd_other"),
                   lambda x: x["facts"].__setitem__("Bad Key", "v"),
                   lambda x: x["facts"].__setitem__("price", "  ")):
        d = _load(cardf)
        mutate(d)
        _resign(d)
        cardf.write_bytes(canonical_bytes(d) + b"\n")
        _err(_cli(root, "check"), "NF-FCO-003")
        cardf.write_bytes(orig_card)
    # (c) extra unexpected json file in consistency-docs -> 003 (closed store); restore
    extra = root / "consistency-docs" / "other.json"
    extra.write_bytes(b"{}\n")
    _err(_cli(root, "check"), "NF-FCO-003")
    extra.unlink()
    assert _tree(root) == baseline
    _err(_cli(root, "verify"), "NF-FCO-005")
    # (d) receipt tamper: modify without re-sign -> 003 on receipts/show/verify/fix-apply; zero write
    pv = _preview(root, "csi_launch_date")
    out = _ok(_apply(root, "csi_launch_date", pv), "nf-consistency-apply-result/1")
    rec = out["receipt"]
    recf = root / out["receipt_path"]
    rec_bytes = recf.read_bytes()
    tampered = _load(recf)
    tampered["reason"] = "被人改过的原因"
    _writej(recf, tampered)
    tree_t = _tree(root)
    _err(_cli(root, "receipts"), "NF-FCO-003")
    _err(_cli(root, "show", rec["id"]), "NF-FCO-003")
    _err(_cli(root, "verify"), "NF-FCO-003")
    pv2 = _preview(root, "csi_price")  # fix-preview reads only docs; receipts not needed for preview
    _err(_apply(root, "csi_price", pv2), "NF-FCO-003")
    assert _tree(root) == tree_t
    # re-sign receipt_digest but leave id derivation stale -> 003
    forged = copy.deepcopy(tampered)
    forged["receipt_digest"] = digest({k: v for k, v in forged.items() if k != "receipt_digest"})
    _writej(recf, forged)
    _err(_cli(root, "receipts"), "NF-FCO-003")
    recf.write_bytes(rec_bytes)
    assert _ok(_cli(root, "show", rec["id"]), "nf-consistency-receipt/1") == rec
    # (e) report artifact tamper: value changed without re-sign -> 003; re-signed with stale id -> 003
    report = _ok(_cli(root, "check"), "nf-consistency-report/1")
    rp = _save_tmp_json(tmp_path, "t_report.json", report)
    assert _ok(_cli(root, "verify", "--report", str(rp)), "nf-consistency-verify/1")["verified"] is True
    tr = copy.deepcopy(report)
    tr["issues"][0]["forms"][0]["value"] = "篡改"
    _writej(rp, tr)
    _err(_cli(root, "verify", "--report", str(rp)), "NF-FCO-003")
    tr = copy.deepcopy(report)
    tr["issues"][0]["forms"][0]["value"] = "篡改"
    tr["report_digest"] = digest({k: v for k, v in tr.items() if k != "report_digest"})
    _writej(rp, tr)
    _err(_cli(root, "verify", "--report", str(rp)), "NF-FCO-003")
    tr = copy.deepcopy(report)
    tr["extra"] = True
    tr["report_digest"] = digest({k: v for k, v in tr.items() if k != "report_digest"})
    _writej(rp, tr)
    _err(_cli(root, "verify", "--report", str(rp)), "NF-FCO-003")
    _writej(rp, report)
    # (f) preview artifact tamper: changed new value -> 003 for verify and apply; re-signed forgery -> 003; zero write
    pv3 = _preview(root, "csi_price")
    pp = _save_tmp_json(tmp_path, "t_preview.json", pv3)
    assert _ok(_cli(root, "verify", "--preview", str(pp)), "nf-consistency-verify/1")["verified"] is True
    tp = copy.deepcopy(pv3)
    tp["changes"][0]["new"] = "1"
    _writej(pp, tp)
    _err(_cli(root, "verify", "--preview", str(pp)), "NF-FCO-003")
    tree_t = _tree(root)
    _err(run_cli("--json", "form-consistency", "--root", str(root), "fix-apply", "--preview", str(pp), "--confirm",
                 "--by", "human:alice", "--reason", REASON), "NF-FCO-003")
    assert _tree(root) == tree_t
    tp = copy.deepcopy(pv3)
    tp["changes"][0]["new"] = "1"
    tp["preview_digest"] = digest({k: v for k, v in tp.items() if k != "preview_digest"})
    _writej(pp, tp)
    _err(_cli(root, "verify", "--preview", str(pp)), "NF-FCO-003")
    _err(run_cli("--json", "form-consistency", "--root", str(root), "fix-apply", "--preview", str(pp), "--confirm",
                 "--by", "human:alice", "--reason", REASON), "NF-FCO-003")
    assert _tree(root) == tree_t
    _writej(pp, pv3)
    # (g) bad JSON artifacts -> 003; restoration still verifies / reads
    bad = tmp_path / "bad_report.json"
    bad.write_bytes(b"{not json")
    _err(_cli(root, "verify", "--report", str(bad)), "NF-FCO-003")
    assert _ok(_cli(root, "verify", "--preview", str(pp)), "nf-consistency-verify/1")["verified"] is True
    assert _ok(_cli(root, "show", rec["id"]), "nf-consistency-receipt/1")["receipt_digest"] == rec["receipt_digest"]


# --------------------------------------------------------------------------- T14 CLI / human / perf / docs / regression / LF hygiene
def test_14_cli_human_perf_docs_regression_and_lf_hygiene(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh(tmp_path)
    verbs = ("check", "show", "fix-preview", "fix-apply", "receipts", "verify")
    hr = run_cli("form-consistency", "--help")
    assert hr.returncode == 0, hr.stderr[:1000]
    for verb in verbs:
        assert verb in hr.stdout, verb
    assert "--root" in hr.stdout and "--confirm" in hr.stdout
    root_help = run_cli("--help")
    assert root_help.returncode == 0 and "form-consistency" in root_help.stdout and "i18n" in root_help.stdout
    for verb in verbs:
        h = run_cli("form-consistency", verb, "--help")
        assert h.returncode == 0 and "usage:" in h.stdout and verb in h.stdout, (verb, h.stderr[:300])
    before = _tree(root)
    # human rendering for check / preview / apply / receipts / show / verify
    hc = _cli(root, "check", human=True)
    assert hc.returncode == 0 and "form-consistency check" in hc.stdout
    assert "csi_price" in hc.stdout and "value_mismatch" in hc.stdout and "report_digest=" in hc.stdout
    assert "/facts/support_level" in hc.stdout and "(缺失)" in hc.stdout
    hp = _cli(root, "fix-preview", "csi_price", "--mode", "authority", "--authority-form", "source", human=True)
    assert hp.returncode == 0 and "form-consistency fix-preview" in hp.stdout and "preview_digest=" in hp.stdout
    assert "changes=2" in hp.stdout and "/facts/price" in hp.stdout
    pv = _preview(root, "csi_price")
    out = _ok(_apply(root, "csi_price", pv), "nf-consistency-apply-result/1")
    rec = out["receipt"]
    assert _tree(root) != before
    hrec = _cli(root, "receipts", human=True)
    assert hrec.returncode == 0 and "form-consistency receipts" in hrec.stdout and rec["id"] in hrec.stdout
    hshow = _cli(root, "show", rec["id"], human=True)
    assert hshow.returncode == 0 and "form-consistency receipt" in hshow.stdout and "receipt_digest=" in hshow.stdout
    hsh = _cli(root, "show", human=True)
    assert hsh.returncode == 0 and "form-consistency show" in hsh.stdout and "csi_price" not in hsh.stdout
    hv = _cli(root, "verify", human=True)
    assert hv.returncode != 0 and "NF-FCO-005" in hv.stderr
    # perf: 120 facts x 4 forms check stays fast and deterministic (module level avoids process startup noise)
    bulk = tmp_path / "bulk"
    (bulk / "consistency-docs").mkdir(parents=True)
    n = 120
    for form in FORMS:
        facts = {"fact_%03d" % i: "值%03d" % i for i in range(n)}
        if form == "card":
            facts["fact_000"] = "不同值"
        if form == "qa":
            facts.pop("fact_001", None)
        doc = {"schema": "nf-consistency-doc/1", "id": "fcd_" + form, "form": form,
               "title": "bulk " + form, "facts": facts}
        _resign(doc)
        (bulk / "consistency-docs" / (form + ".json")).write_bytes(canonical_bytes(doc) + b"\n")
    t0 = time.perf_counter()
    brep = fc.check(bulk)
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_39_e2e.elapsed.max", budget_ms=5000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert len(brep["facts"]) == n and brep["counts"]["issues"] == 2
    assert [i["id"] for i in brep["issues"]] == ["csi_fact_000", "csi_fact_001"]
    assert {i["kind"] for i in brep["issues"]} == {"value_mismatch", "missing"}
    assert fc.check(bulk)["report_digest"] == brep["report_digest"]
    t1 = time.perf_counter()
    for _ in range(5):
        fc.fix_preview(bulk, "csi_fact_000", mode="authority", authority_form="source")
    perf_results.append(perf_gate.check_samples("v7_39_e2e.elapsed_t1.max", budget_ms=5000.0, metric="max", samples_ms=[(time.perf_counter() - t1) * 1000.0], environment=_perf_env))
    # regression: earlier read-only i18n face still works on its fixture root (not touched by this feature)
    i18n_root = REPO / "app" / "fixtures" / "i18n" / "root"
    iv = run_cli("--json", "i18n", "--root", str(i18n_root), "verify")
    env = iv.envelope()
    assert env["ok"] is True and iv.returncode == 0 and env["result"]["verified"] is True
    assert env["result"]["counts"]["issues"] == 0
    # LF hygiene for all new/edited text files touched by V7-39 (unconverted)
    new_files = [
        CLI_DIR / "nf_app" / "form_consistency.py",
        CLI_DIR / "nf_app" / "commands" / "form_consistency_cmd.py",
        CLI_DIR / "nf_app" / "cli.py",
        Path(__file__), CLI_DOC, PLAN_DOC, SCHEMA_DIR / "error_codes.json",
    ]
    new_files += sorted(SCHEMA_DIR_FC.glob("*.json"))
    new_files += sorted(FX_DIR.rglob("*"))
    for p in new_files:
        if not p.is_file():
            continue
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), p
        assert b"\r" not in raw, str(p)
        raw.decode("utf-8")
    # docs/CLI §101 and plan §10 must exist with LF (already covered by explicit read)
    assert "\r" not in CLI_DOC.read_text(encoding="utf-8")
    assert "\r" not in PLAN_DOC.read_text(encoding="utf-8")
    perf_gate.enforce(perf_results)
