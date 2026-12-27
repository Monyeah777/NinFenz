"""V7-32 冲突内容并列对照（fact conflict side-by-side）e2e（14 道）。

覆盖 S1–S5 与方案 §3/§10：S1 closed schema（nf-fact-claims/1、nf-fact-conflict/1、nf-fact-resolution/1、receipt 等）
+ fixtures + 错误码 + docs §94/§10；S2 同一 fact_key 多来源 claims 并列、每条来源 path/pointer/quote/digest 可解析回
真实 fact-sources 文档；S3/S4 comparison rows 逐 claim values/equal/distinct + differences（数字/文字类型冲突）、
显式 select（--confirm + human by + reason + 存在 claim）写 current/history、其他 claims 全部保留、来源不改、
同 id 幂等、换选追加历史；S5 stale（改 claim/引文/来源文档/源码字节）、tamper（report/resolution/history/digest）、
CLI build/show/list/select/history/verify/--report、性能、前序回归、LF。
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
from nf_app import fact_conflict as fc  # noqa: E402
from nf_app.canonical import sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-32_FACT_CONFLICT_SIDE_BY_SIDE_TOP_BENCHMARK.md"
FC_SCHEMA_DIR = SCHEMA_DIR / "fact_conflict"
FX_DIR = REPO / "app" / "fixtures" / "fact_conflict"
FX_ROOT = FX_DIR / "root"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
SCHEMA_FILES = sorted([
    "nf-fact-claims.schema.json", "nf-fact-conflict.schema.json", "nf-fact-resolution.schema.json",
    "nf-fact-select-result.schema.json", "nf-fact-conflict-list.schema.json", "nf-fact-history.schema.json",
    "nf-fact-verify.schema.json",
])
FCT_CODES = {"NF-FCT-001": 1, "NF-FCT-002": 2, "NF-FCT-003": 1, "NF-FCT-004": 3, "NF-FCT-005": 3}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
SCHEMA_BY_ID = {
    "nf-fact-claims/1": "nf-fact-claims.schema.json",
    "nf-fact-conflict/1": "nf-fact-conflict.schema.json",
    "nf-fact-resolution/1": "nf-fact-resolution.schema.json",
    "nf-fact-select-result/1": "nf-fact-select-result.schema.json",
    "nf-fact-conflict-list/1": "nf-fact-conflict-list.schema.json",
    "nf-fact-history/1": "nf-fact-history.schema.json",
    "nf-fact-verify/1": "nf-fact-verify.schema.json",
}
VALIDATORS: dict[str, Draft202012Validator] = {}
KEY = "limit.daily"
AGREE_KEY = "fee.transfer"
BY, AT, REASON = EXAMPLES["select"]["by"], EXAMPLES["select"]["at"], EXAMPLES["select"]["reason"]
RBY, RAT, RREASON = EXAMPLES["reselect"]["by"], EXAMPLES["reselect"]["at"], EXAMPLES["reselect"]["reason"]
CLAIM_IDS = ["cl_a", "cl_b", "cl_c", "cl_d"]


# --------------------------------------------------------------------------- helpers
def _validator(name: str) -> Draft202012Validator:
    name = SCHEMA_BY_ID.get(name, name)
    if name not in VALIDATORS:
        schema = json.loads((FC_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:8]], json.dumps(obj, ensure_ascii=False)[:1200])


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None, env: dict | None = None):
    prefix = ("fact-conflict", "--root", str(root)) if human else ("--json", "fact-conflict", "--root", str(root))
    return run_cli(*prefix, *args, stdin=stdin, env=env)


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
    assert res.returncode == FCT_CODES[code], (code, res.returncode, FCT_CODES[code])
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


def _write_json_lf(path: Path, obj) -> None:
    data = (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    assert b"\r" not in data
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _resign(doc: dict) -> dict:
    doc["doc_digest"] = fc._dg({k: v for k, v in doc.items() if k != "doc_digest"})
    return doc


def _claim_doc(root: Path, doc_id: str) -> tuple[Path, dict]:
    p = root / "fact-claims" / (doc_id + ".json")
    return p, json.loads(p.read_text(encoding="utf-8"))


def _mutate_claim_doc(root: Path, doc_id: str, mutate) -> None:
    p, doc = _claim_doc(root, doc_id)
    mutate(doc)
    _resign(doc)
    _write_json_lf(p, doc)


def _write_claim_doc(root: Path, doc_id: str, fact_key: str, label: str, claims: list[dict]) -> dict:
    doc = {"schema": "nf-fact-claims/1", "id": doc_id, "fact_key": fact_key, "label": label, "claims": claims,
           "doc_digest": ""}
    _resign(doc)
    _write_json_lf(root / "fact-claims" / (doc_id + ".json"), doc)
    return doc


def _tree_snapshot(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): sha256_hex(p.read_bytes()) for p in sorted(root.rglob("*")) if p.is_file()}


def _resolve_source_quote(root: Path, src: dict) -> str:
    """独立于模块的引文解析：path 真实存在、digest==原始字节 sha256、pointer 定位、quote 是处原文子串。"""
    p = root / src["path"]
    assert p.is_file() and not p.is_symlink(), src
    raw = p.read_bytes()
    assert sha256_hex(raw) == src["digest"], src
    if src["path"].endswith(".json"):
        node = json.loads(raw.decode("utf-8"))
        assert src["pointer"].startswith("/")
        for tok in src["pointer"][1:].split("/"):
            tok = tok.replace("~1", "/").replace("~0", "~")
            node = node[int(tok)] if isinstance(node, list) else node[tok]
        assert isinstance(node, str) and src["quote"] in node, (src, node)
        return node
    lines = raw.decode("utf-8").split("\n")
    idx = int(src["pointer"].rsplit("/", 1)[1])
    assert src["pointer"].startswith("/lines/") and src["quote"] in lines[idx], (src, lines)
    return lines[idx]


def _resolved_root(tmp_path: Path, name: str = "resolved") -> tuple[Path, dict]:
    root = _copy_root(tmp_path, name)
    sel = fc.select(root, KEY, "cl_a", confirm=True, by=BY, at=AT, reason=REASON)
    assert sel["receipt_digest"] == EXAMPLES["receipt_digest"]
    return root, sel


def _archive_path(root: Path) -> Path:
    return root / "fact-resolutions" / (EXAMPLES["conflict_id"] + ".json")


# --------------------------------------------------------------------------- Q01
def test_q01_schema_fixtures_docs_help_error_codes_lf() -> None:
    assert sorted(p.name for p in FC_SCHEMA_DIR.glob("*.schema.json")) == SCHEMA_FILES
    for name in SCHEMA_FILES:
        raw = (FC_SCHEMA_DIR / name).read_bytes()
        assert b"\r\n" not in raw and not raw.startswith(b"\xef\xbb\xbf"), name
        schema = json.loads(raw.decode("utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["type"] == "object" and schema["additionalProperties"] is False, name
        assert schema.get("$defs"), name
    for code, exit_code in FCT_CODES.items():
        row = CODES[code]
        assert row["exit"] == exit_code and row["severity"] == "error" and row["message"] and row["fix"], code
    # fixtures: claims docs validate, LF, digests based on final LF bytes; examples match fresh recompute
    for p in sorted((FX_ROOT / "fact-claims").glob("*.json")):
        raw = p.read_bytes()
        assert b"\r\n" not in raw and not raw.startswith(b"\xef\xbb\xbf"), p
        doc = json.loads(raw.decode("utf-8"))
        _schema("nf-fact-claims.schema.json", doc)
        assert doc["doc_digest"] == fc._dg({k: v for k, v in doc.items() if k != "doc_digest"}), p
    for rel, dig in EXAMPLES["source_digests"].items():
        raw = (FX_ROOT / "fact-sources" / rel).read_bytes()
        assert sha256_hex(raw) == dig and b"\r\n" not in raw, rel
    rep = fc.show(FX_ROOT, KEY)
    _schema("nf-fact-conflict/1", rep)
    assert rep["id"] == EXAMPLES["conflict_id"] and rep["conflict_digest"] == EXAMPLES["conflict_digest"]
    assert rep["state"] == "unresolved" and rep["resolution"] is None and rep["history"] == []
    assert rep["report_digest"] == EXAMPLES["report_digest_unresolved"]
    assert [c["id"] for c in rep["claims"]] == EXAMPLES["claim_ids"]
    assert rep["comparison"]["values"] == EXAMPLES["values"]
    assert rep["conflict"] is True and rep["comparison"]["equal"] is False
    agree = fc.show(FX_ROOT, AGREE_KEY)
    assert agree["id"] == EXAMPLES["agree_conflict_id"] and agree["conflict_digest"] == EXAMPLES["agree_conflict_digest"]
    assert agree["conflict"] is False and agree["report_digest"] == EXAMPLES["agree_report_digest"]
    assert not (FX_ROOT / "fact-resolutions").exists(), "fixture root 必须未选定（unresolved）"
    # docs + plan progress
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 94. `nf fact-conflict`" in cli_doc and "NF-FCT-005" in cli_doc and "nf fact-conflict select" in cli_doc
    plan_txt = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_txt and "NF-FCT" in plan_txt and "test_v7_32_e2e.py" in plan_txt
    # help lists all subcommands; JSON show validates
    h = run_cli("fact-conflict", "--help")
    assert h.returncode == 0
    for word in ("build", "show", "list", "select", "history", "verify"):
        assert word in h.stdout
    selh = run_cli("fact-conflict", "select", "--help")
    assert selh.returncode == 0 and "--confirm" in selh.stdout and "--claim" in selh.stdout
    out = _cli(FX_ROOT, "show", KEY)
    _ok(out, "nf-fact-conflict/1")
    # LF / no BOM for every new text file + edited docs
    new_files = [REPO / "app" / "cli" / "nf_app" / "fact_conflict.py",
                 REPO / "app" / "cli" / "nf_app" / "commands" / "fact_conflict_cmd.py",
                 REPO / "app" / "tests" / "test_v7_32_e2e.py",
                 REPO / "app" / "docs" / "CLI.md", PLAN_DOC, FX_DIR / "examples.json"]
    new_files += sorted(FC_SCHEMA_DIR.glob("*.schema.json"))
    new_files += sorted(p for p in FX_DIR.rglob("*") if p.is_file())
    for p in new_files:
        raw = p.read_bytes()
        assert b"\r\n" not in raw, p
        assert not raw.startswith(b"\xef\xbb\xbf"), p
        raw.decode("utf-8")


# --------------------------------------------------------------------------- Q02
def test_q02_side_by_side_claims_sources_rows_differences() -> None:
    rep = fc.show(FX_ROOT, KEY)
    _schema("nf-fact-conflict/1", rep)
    assert rep["fact_key"] == KEY and rep["label"] == EXAMPLES["label"] == "每日转账限额"
    assert rep["state"] == "unresolved" and rep["conflict"] is True
    assert [c["id"] for c in rep["claims"]] == CLAIM_IDS and len(rep["claims"]) == 4
    assert rep["comparison"]["values"] == EXAMPLES["values"]
    assert rep["comparison"]["values"]["cl_a"] == {"number": 100}
    assert rep["comparison"]["values"]["cl_b"] == {"number": 200}
    assert rep["comparison"]["values"]["cl_c"] == {"text": "每日转账限额为一百元"}
    assert rep["comparison"]["values"]["cl_d"] == {"number": 100}
    # every claim has display + source with real quote resolvable back to real docs + provenance
    for c in rep["claims"]:
        assert c["display"] and c["source"]["quote"]
        assert c["source_status"] == "ok" and c["source_issue"] is None
        _resolve_source_quote(FX_ROOT, c["source"])
        assert c["by"] and c["at"] and c["stance"] in ("asserted", "reported")
        assert c["source"]["kind"] in ("doc", "message")
        assert c["source"]["path"].startswith("fact-sources/")
    assert {c["source"]["kind"] for c in rep["claims"]} == {"doc", "message"}
    # rows: display / value.number / value.text per claim, equal + distinct + differences
    rows = rep["comparison"]["rows"]
    assert [r["path"] for r in rows] == ["display", "value.number", "value.text"]
    by_path = {r["path"]: r for r in rows}
    for r in rows:
        assert list(r["values"]) == CLAIM_IDS and r["equal"] is (r["distinct"] <= 1)
    assert by_path["display"]["equal"] is False and by_path["display"]["distinct"] == 4
    assert len({r["values"]["cl_a"] for r in rows if r["path"] == "display"}) == 1
    assert by_path["value.number"]["values"] == {"cl_a": 100, "cl_b": 200, "cl_c": None, "cl_d": 100}
    assert by_path["value.number"]["equal"] is False and by_path["value.number"]["distinct"] == 3
    assert by_path["value.text"]["values"] == {"cl_a": None, "cl_b": None, "cl_c": "每日转账限额为一百元", "cl_d": None}
    assert by_path["value.text"]["equal"] is False and by_path["value.text"]["distinct"] == 2
    diffs = rep["comparison"]["differences"]
    assert [d["path"] for d in diffs] == ["display", "value.number", "value.text"]
    assert diffs == [r for r in rows if not r["equal"]]
    assert rep["comparison"]["equal"] is False and rep["conflict"] is True
    assert "4 claims" in rep["comparison"]["why"] and "3 of 3 compared fields differ" in rep["comparison"]["why"]
    assert [c["key"] for c in rep["comparison"]["columns"]] == ["claim_id", "value", "display", "source", "source_status"]
    # no scoring / auto authority anywhere
    assert "authority" not in rep and "score" not in rep and "winner" not in rep
    for c in rep["claims"]:
        assert not ({"score", "weight", "rank", "authority", "selected"} & set(c))
    assert set(rep["comparison"]) == {"columns", "values", "rows", "differences", "equal", "why"}
    # deterministic; human output shows every version side by side with quote + unresolved
    rep2 = fc.show(FX_ROOT, KEY)
    assert rep2 == rep
    h = _cli(FX_ROOT, "show", KEY, human=True)
    assert h.returncode == 0, h.stderr
    for c in rep["claims"]:
        assert c["id"] in h.stdout and c["display"] in h.stdout and c["source"]["quote"] in h.stdout
    assert "state=unresolved" in h.stdout and "row value.number" in h.stdout and "authoritative: (unresolved" in h.stdout
    hs = _cli(FX_ROOT, "build", KEY, human=True)
    assert hs.returncode == 0 and "fact-conflict " + EXAMPLES["conflict_id"] in hs.stdout


# --------------------------------------------------------------------------- Q03
def test_q03_quote_resolution_and_source_drift_errors(tmp_path: Path) -> None:
    # baseline: json pointer node / text-lines node resolved independently
    rep = fc.show(FX_ROOT, KEY)
    c_a = next(c for c in rep["claims"] if c["id"] == "cl_a")
    c_c = next(c for c in rep["claims"] if c["id"] == "cl_c")
    assert _resolve_source_quote(FX_ROOT, c_a["source"]) == "个人客户每日转账限额为 100 元，超出部分需到柜面办理。"
    assert _resolve_source_quote(FX_ROOT, c_c["source"]) == "温馨提示：每日转账限额为一百元，请合理安排资金。"
    # (1) quote edited in claim doc (re-signed) -> quote-not-found (digest still matches source doc)
    root = _copy_root(tmp_path, "quote")
    _mutate_claim_doc(root, "fcd_policy_2024", lambda d: d["claims"][0]["source"].__setitem__("quote", "并不存在的引文"))
    r1 = fc.show(root, KEY)
    ca = next(c for c in r1["claims"] if c["id"] == "cl_a")
    assert ca["source_status"] == "stale" and ca["source_issue"] == "quote-not-found"
    assert r1["state"] == "unresolved" and r1["conflict"] is True and len(r1["claims"]) == 4
    assert r1["conflict_digest"] != rep["conflict_digest"] and r1["report_digest"] != rep["report_digest"]
    v = fc.verify(root)
    assert v["counts"]["stale"] >= 1
    assert next(i for i in v["items"] if i["kind"] == "fact" and i["id"] == EXAMPLES["conflict_id"])["state"] == "stale_source"
    # (2) json source doc bytes changed -> digest-mismatch (stale, still queryable)
    root = _copy_root(tmp_path, "srcdoc")
    p = root / "fact-sources" / "policy_2024.json"
    p.write_bytes(p.read_bytes() + b" ")
    r2 = fc.show(root, KEY)
    ca = next(c for c in r2["claims"] if c["id"] == "cl_a")
    assert ca["source_status"] == "stale" and ca["source_issue"] == "digest-mismatch"
    assert len(r2["claims"]) == 4 and r2["comparison"]["equal"] is False
    assert r2["conflict_digest"] != rep["conflict_digest"]
    # (3) text source line changed + claim re-signed with new sha -> quote-not-found
    root = _copy_root(tmp_path, "txtline")
    tp = root / "fact-sources" / "customer_sms_2026.txt"
    old = tp.read_bytes()
    new = old.replace("每日转账限额为一百元".encode("utf-8"), "每日转账限额为两百元".encode("utf-8"))
    assert new != old
    tp.write_bytes(new)
    new_sha = sha256_hex(new)
    _mutate_claim_doc(root, "fcd_sms_2026", lambda d: d["claims"][0]["source"].__setitem__("digest", new_sha))
    r3 = fc.show(root, KEY)
    cc = next(c for c in r3["claims"] if c["id"] == "cl_c")
    assert cc["source_status"] == "stale" and cc["source_issue"] == "quote-not-found"
    # (4) missing source file -> missing
    root = _copy_root(tmp_path, "missing")
    (root / "fact-sources" / "faq_2024.txt").unlink()
    r4 = fc.show(root, KEY)
    cd = next(c for c in r4["claims"] if c["id"] == "cl_d")
    assert cd["source_status"] == "stale" and cd["source_issue"] == "missing"
    # (5) bad pointers with matching digest -> pointer-not-found / not-text
    root = _copy_root(tmp_path, "ptr")
    _mutate_claim_doc(root, "fcd_policy_2024", lambda d: d["claims"][0]["source"].__setitem__("pointer", "/clauses/nope"))
    _mutate_claim_doc(root, "fcd_sms_2026", lambda d: d["claims"][0]["source"].__setitem__("pointer", "/lines/99"))
    r5 = fc.show(root, KEY)
    assert next(c for c in r5["claims"] if c["id"] == "cl_a")["source_issue"] == "pointer-not-found"
    assert next(c for c in r5["claims"] if c["id"] == "cl_c")["source_issue"] == "pointer-not-found"
    root = _copy_root(tmp_path, "nottext")
    _mutate_claim_doc(root, "fcd_notice_2025", lambda d: d["claims"][0]["source"].__setitem__("pointer", "/announcements/0"))
    r6 = fc.show(root, KEY)
    assert next(c for c in r6["claims"] if c["id"] == "cl_b")["source_issue"] == "not-text"
    # (6) bad shape of source -> 001; bad claims doc_digest -> 004
    root = _copy_root(tmp_path, "badshape")
    _mutate_claim_doc(root, "fcd_policy_2024", lambda d: d["claims"][0]["source"].__setitem__("path", "fact-sources/../x.json"))
    _app_err(lambda: fc.show(root, KEY), "NF-FCT-001")
    root = _copy_root(tmp_path, "baddigest")
    p, doc = _claim_doc(root, "fcd_notice_2025")
    doc["claims"][0]["display"] = "被手改的表述"
    _write_json_lf(p, doc)
    _app_err(lambda: fc.show(root, KEY), "NF-FCT-004")
    _app_err(lambda: fc.verify(root), "NF-FCT-004")


# --------------------------------------------------------------------------- Q04
def test_q04_numeric_text_difference_and_agreement(tmp_path: Path) -> None:
    rep = fc.show(FX_ROOT, KEY)
    vals = rep["comparison"]["values"]
    assert "number" in vals["cl_a"] and "text" in vals["cl_c"] and "number" in vals["cl_d"]
    # numeric 100 vs 200 conflict visible in value.number row; 表述 conflict visible in display row; text type in value.text
    num_row = next(r for r in rep["comparison"]["rows"] if r["path"] == "value.number")
    txt_row = next(r for r in rep["comparison"]["rows"] if r["path"] == "value.text")
    assert num_row["equal"] is False and num_row["values"]["cl_a"] == 100 and num_row["values"]["cl_b"] == 200
    assert txt_row["equal"] is False and txt_row["values"]["cl_c"] == "每日转账限额为一百元"
    assert txt_row["values"]["cl_a"] is None and txt_row["values"]["cl_c"] is not None
    # agreement: same fact value+display from two real sources -> conflict False, differences []
    agree = fc.show(FX_ROOT, AGREE_KEY)
    assert agree["conflict"] is False and agree["comparison"]["equal"] is True
    assert agree["comparison"]["differences"] == []
    assert all(r["equal"] is True and r["distinct"] == 1 for r in agree["comparison"]["rows"])
    assert "2 claims agree on display, value.number and value.text" == agree["comparison"]["why"]
    assert [c["id"] for c in agree["claims"]] == EXAMPLES["agree_claim_ids"] == ["cl_f1", "cl_f2"]
    assert agree["state"] == "unresolved" and agree["resolution"] is None
    for c in agree["claims"]:
        _resolve_source_quote(FX_ROOT, c["source"])
    # same number, different wording -> only display differs
    root = _copy_root(tmp_path, "wording")
    src0 = json.loads((root / "fact-claims" / "fcd_notice_2025.json").read_text(encoding="utf-8"))["claims"][0]["source"]
    cl_w1 = {"id": "cl_w1", "value": {"number": 200}, "display": "每日转账限额为两百元", "source": copy.deepcopy(src0)}
    cl_w2 = {"id": "cl_w2", "value": {"number": 200}, "display": "每日转账限额调整为 200 元", "source": copy.deepcopy(src0)}
    _write_claim_doc(root, "fcd_wording", "limit.wording", "限额表述", [cl_w1, cl_w2])
    w = fc.show(root, "limit.wording")
    _schema("nf-fact-conflict/1", w)
    assert w["conflict"] is True and w["comparison"]["equal"] is False
    assert [d["path"] for d in w["comparison"]["differences"]] == ["display"]
    byp = {r["path"]: r for r in w["comparison"]["rows"]}
    assert byp["display"]["equal"] is False and byp["display"]["distinct"] == 2
    assert byp["value.number"]["equal"] is True and byp["value.number"]["distinct"] == 1
    assert byp["value.number"]["values"] == {"cl_w1": 200, "cl_w2": 200}
    assert byp["value.text"]["equal"] is True and byp["value.text"]["values"] == {"cl_w1": None, "cl_w2": None}
    assert "1 of 3 compared fields differ" in w["comparison"]["why"]
    # changing one claim value changes values + conflict_digest (re-signed)
    _mutate_claim_doc(root, "fcd_wording", lambda d: d["claims"][1]["value"].__setitem__("number", 201))
    w2 = fc.show(root, "limit.wording")
    assert w2["comparison"]["values"]["cl_w2"] == {"number": 201}
    assert w2["comparison"]["values"]["cl_w1"] == {"number": 200}
    assert w2["conflict_digest"] != w["conflict_digest"]
    assert [d["path"] for d in w2["comparison"]["differences"]] == ["display", "value.number"]
    # invalid value shapes -> 001
    for bad in ({"number": True}, {"text": ""}, {}, {"number": 1, "text": "x"}, {"number": "100"}):
        root2 = _copy_root(tmp_path, "badval_" + str(abs(hash(json.dumps(bad, sort_keys=True)))))
        _mutate_claim_doc(root2, "fcd_notice_2025", lambda d, b=bad: d["claims"][0].__setitem__("value", b))
        _app_err(lambda r=root2: fc.show(r, KEY), "NF-FCT-001")


# --------------------------------------------------------------------------- Q05
def test_q05_unresolved_no_auto_select_and_readonly_zero_write(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    before = _tree_snapshot(root)
    rep = fc.show(root, KEY)
    assert rep["state"] == "unresolved" and rep["resolution"] is None and rep["history"] == []
    _schema("nf-fact-conflict/1", rep)
    assert len(rep["claims"]) == 4 and [c["id"] for c in rep["claims"]] == CLAIM_IDS
    # build/show/list/history/verify all read-only: identical tree, no fact-resolutions dir
    for fn in (lambda: _cli(root, "build", KEY), lambda: _cli(root, "show", KEY), lambda: _cli(root, "list"),
               lambda: _cli(root, "history", KEY), lambda: _cli(root, "verify"), lambda: _cli(root, "verify", KEY)):
        res = fn()
        assert res.returncode == 0, (res.stderr, res.stdout[:400])
        assert _tree_snapshot(root) == before
        assert not (root / "fact-resolutions").exists()
    ls = _ok(_cli(root, "list"), "nf-fact-conflict-list/1")
    assert ls["counts"] == {"facts": 2, "conflicts": 1, "resolved": 0, "stale": 0, "unresolved": 2, "invalid": 0}
    by_key = {f["fact_key"]: f for f in ls["facts"]}
    assert by_key[KEY]["state"] == "unresolved" and by_key[KEY]["current_claim_id"] is None
    assert by_key[KEY]["current_by"] is None and by_key[KEY]["history"] == 0
    assert by_key[KEY]["conflict"] is True and by_key[KEY]["claims"] == 4
    assert by_key[AGREE_KEY]["conflict"] is False and by_key[AGREE_KEY]["state"] == "unresolved"
    assert by_key[KEY]["conflict_id"] == EXAMPLES["conflict_id"] and by_key[KEY]["conflict_digest"] == EXAMPLES["conflict_digest"]
    hist = fc.history(root, KEY)
    _schema("nf-fact-history/1", hist)
    assert hist["state"] == "unresolved" and hist["current"] is None and hist["history"] == []
    assert hist["current_conflict_digest"] is None and hist["history_digest"] == fc._dg({k: v for k, v in hist.items() if k != "history_digest"})
    v = fc.verify(root)
    _schema("nf-fact-verify/1", v)
    assert v["verified"] is True and v["scope"] == {"kind": "all", "target": None}
    assert v["counts"] == {"facts": 2, "resolutions": 0, "conflicts": 1, "resolved": 0, "stale": 0, "invalid": 0}
    states = {(i["kind"], i["id"]): i["state"] for i in v["items"]}
    assert states[("fact", EXAMPLES["conflict_id"])] == "conflict"
    assert states[("fact", EXAMPLES["agree_conflict_id"])] == "consistent"
    assert not any(i["kind"] == "resolution" for i in v["items"])
    assert _tree_snapshot(root) == before
    # agreement fact has no conflict rows differences and is never auto-resolved either
    agree = fc.show(root, AGREE_KEY)
    assert agree["state"] == "unresolved" and agree["resolution"] is None


# --------------------------------------------------------------------------- Q06
def test_q06_select_gates_invalid_candidate_zero_write(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    before = _tree_snapshot(root)
    good = {"claim_id": "cl_a", "confirm": True, "by": "human:lin", "at": AT, "reason": REASON}

    def call(**changes):
        kw = dict(good)
        kw.update(changes)
        return fc.select(root, KEY, kw.pop("claim_id"), **kw)

    # write gates -> NF-FCT-003
    _app_err(lambda: call(confirm=False), "NF-FCT-003")
    _app_err(lambda: call(by=None), "NF-FCT-003")
    _app_err(lambda: call(by=""), "NF-FCT-003")
    for bad_by in ("bot:x", "alice", "human:", "ai:claude"):
        _app_err(lambda b=bad_by: call(by=b), "NF-FCT-003")
    _app_err(lambda: call(reason=None), "NF-FCT-003")
    _app_err(lambda: call(reason=""), "NF-FCT-003")
    _app_err(lambda: call(claim_id=None), "NF-FCT-003")
    _app_err(lambda: call(claim_id=""), "NF-FCT-003")
    # invalid formats -> NF-FCT-001
    _app_err(lambda: call(claim_id="not-a-claim"), "NF-FCT-001")
    _app_err(lambda: call(claim_id="cl_ABC"), "NF-FCT-001")
    _app_err(lambda: call(by="human:alice bob"), "NF-FCT-001")
    _app_err(lambda: call(reason="  padded  "), "NF-FCT-001")
    _app_err(lambda: call(at="not-a-time"), "NF-FCT-001")
    _app_err(lambda: call(expect_conflict_digest="xyz"), "NF-FCT-001")
    _app_err(lambda: call(by="human:" + "x" * 61), "NF-FCT-001")
    # unknown candidate / unknown fact / unknown id -> NF-FCT-002
    _app_err(lambda: call(claim_id="cl_zzz"), "NF-FCT-002")
    _app_err(lambda: fc.select(root, "no.such.fact", "cl_a", confirm=True, by="human:lin", at=AT, reason=REASON), "NF-FCT-002")
    _app_err(lambda: fc.select(root, "fct_0000000000000000", "cl_a", confirm=True, by="human:lin", at=AT, reason=REASON), "NF-FCT-002")
    _app_err(lambda: fc.select(root, "fct_xyz", "cl_a", confirm=True, by="human:lin", at=AT, reason=REASON), "NF-FCT-001")
    _app_err(lambda: fc.show(root, "no.such.fact"), "NF-FCT-002")
    _app_err(lambda: fc.show(root, "fct_0000000000000000"), "NF-FCT-002")
    _app_err(lambda: call(expect_conflict_digest="0" * 64), "NF-FCT-005")
    # zero write for every rejection above
    assert _tree_snapshot(root) == before and not (root / "fact-resolutions").exists()
    # CLI envelope + exit codes for the same gates
    _err(_cli(root, "select", KEY, "--claim", "cl_a", "--by", "human:lin", "--reason", REASON, "--at", AT), "NF-FCT-003")
    _err(_cli(root, "select", KEY, "--claim", "cl_a", "--confirm", "--by", "bot:x", "--reason", REASON, "--at", AT), "NF-FCT-003")
    _err(_cli(root, "select", KEY, "--claim", "cl_a", "--confirm", "--by", "alice", "--reason", REASON, "--at", AT), "NF-FCT-003")
    _err(_cli(root, "select", KEY, "--claim", "cl_a", "--confirm", "--by", "human:lin", "--at", AT), "NF-FCT-003")
    _err(_cli(root, "select", KEY, "--confirm", "--by", "human:lin", "--reason", REASON, "--at", AT), "NF-FCT-003")
    _err(_cli(root, "select", KEY, "--claim", "cl_zzz", "--confirm", "--by", "human:lin", "--reason", REASON, "--at", AT), "NF-FCT-002")
    _err(_cli(root, "select", KEY, "--claim", "bad id", "--confirm", "--by", "human:lin", "--reason", REASON, "--at", AT), "NF-FCT-001")
    _err(_cli(root, "select", KEY, "--claim", "cl_a", "--confirm", "--by", "human:lin", "--reason", REASON, "--at", AT,
             "--expect-conflict-digest", "0" * 64), "NF-FCT-005")
    _err(_cli(root, "select", "no.such.fact", "--claim", "cl_a", "--confirm", "--by", "human:lin", "--reason", REASON, "--at", AT), "NF-FCT-002")
    assert _tree_snapshot(root) == before and not (root / "fact-resolutions").exists()


# --------------------------------------------------------------------------- Q07
def test_q07_explicit_select_writes_receipt_report_resolution(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    rep0 = fc.show(root, KEY)
    sel = fc.select(root, KEY, "cl_a", confirm=True, by=BY, at=AT, reason=REASON)
    _schema("nf-fact-select-result/1", sel)
    _schema("nf-fact-conflict/1", sel["report"])
    assert sel["selected"] is True and sel["idempotent"] is False and sel["action"] == "selected"
    assert sel["conflict_id"] == EXAMPLES["conflict_id"] and sel["fact_key"] == KEY and sel["claim_id"] == "cl_a"
    assert sel["history_count"] == 1 and sel["previous"] is None
    assert sel["conflict_digest"] == rep0["conflict_digest"]
    assert sel["receipt_digest"] == EXAMPLES["receipt_digest"]
    assert sel["select_digest"] == EXAMPLES["select_digest"]
    assert sel["select_digest"] == fc._dg({k: v for k, v in sel.items() if k != "select_digest"})
    assert sel["report"]["report_digest"] == EXAMPLES["report_digest_resolved"]
    assert sel["resolution_path"] == "fact-resolutions/" + EXAMPLES["conflict_id"] + ".json"
    r = sel["receipt"]
    assert set(r) == {"claim_id", "by", "at", "reason", "previous", "conflict_digest", "resolution_digest"}
    assert r["claim_id"] == "cl_a" and r["by"] == BY == "human:lin" and r["at"] == AT and r["reason"] == REASON
    assert r["previous"] is None and r["conflict_digest"] == rep0["conflict_digest"]
    assert r["resolution_digest"] == sel["receipt_digest"]
    assert r["resolution_digest"] == fc._dg({k: v for k, v in r.items() if k != "resolution_digest"})
    # archive on disk: closed, validated, snapshot == report content before selection
    ap = _archive_path(root)
    assert ap.is_file()
    raw = ap.read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw
    arch = json.loads(raw.decode("utf-8"))
    _schema("nf-fact-resolution/1", arch)
    assert arch["schema"] == "nf-fact-resolution/1" and arch["conflict_id"] == EXAMPLES["conflict_id"]
    assert arch["current"] == r and arch["history"] == [r] and arch["fact_key"] == KEY
    snap = {k: rep0[k] for k in ("schema", "id", "fact_key", "label", "claims", "comparison", "conflict", "conflict_digest")}
    assert arch["report"] == snap
    assert arch["resolution_digest"] == fc._dg({k: v for k, v in arch.items() if k != "resolution_digest"})
    assert arch["current"]["conflict_digest"] == arch["report"]["conflict_digest"]
    # report after selection
    rep1 = fc.show(root, KEY)
    _schema("nf-fact-conflict/1", rep1)
    assert rep1["state"] == "resolved" and rep1["resolution"] == r and rep1["history"] == [r]
    assert rep1["claims"] == rep0["claims"] and rep1["comparison"] == rep0["comparison"] and rep1["conflict"] is True
    assert rep1["conflict_digest"] == rep0["conflict_digest"] and rep1["report_digest"] == sel["report"]["report_digest"]
    assert rep1["report_digest"] == fc._dg({k: v for k, v in rep1.items() if k != "report_digest"})
    assert fc.show(root, EXAMPLES["conflict_id"]) == rep1
    # verify target/all, list, history all agree
    vt = fc.verify(root, KEY)
    _schema("nf-fact-verify/1", vt)
    assert vt["counts"] == {"facts": 1, "resolutions": 1, "conflicts": 1, "resolved": 1, "stale": 0, "invalid": 0}
    assert vt["scope"] == {"kind": "fact", "target": KEY}
    assert fc.verify(root, EXAMPLES["conflict_id"])["counts"] == vt["counts"]
    va = fc.verify(root)
    assert va["counts"] == {"facts": 2, "resolutions": 1, "conflicts": 1, "resolved": 1, "stale": 0, "invalid": 0}
    assert any(i["kind"] == "resolution" and i["state"] == "resolved" and i["digest"] == arch["resolution_digest"] for i in va["items"])
    ls = fc.list_all(root)
    _schema("nf-fact-conflict-list/1", ls)
    lim = next(f for f in ls["facts"] if f["fact_key"] == KEY)
    assert lim["state"] == "resolved" and lim["current_claim_id"] == "cl_a" and lim["current_by"] == "human:lin" and lim["history"] == 1
    assert ls["counts"]["resolved"] == 1 and ls["counts"]["stale"] == 0 and ls["counts"]["invalid"] == 0
    # deterministic CLI select yields identical digests on a fresh copy
    root2 = _copy_root(tmp_path, "root2")
    out = _ok(_cli(root2, "select", KEY, "--claim", "cl_a", "--confirm", "--by", BY, "--reason", REASON, "--at", AT), "nf-fact-select-result/1")
    assert out["receipt_digest"] == EXAMPLES["receipt_digest"] and out["select_digest"] == EXAMPLES["select_digest"]
    assert _ok(_cli(root2, "show", KEY), "nf-fact-conflict/1")["report_digest"] == EXAMPLES["report_digest_resolved"]


# --------------------------------------------------------------------------- Q08
def test_q08_select_preserves_alternatives_and_never_rewrites_inputs(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    inputs_before = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted((root).rglob("*")) if p.is_file()}
    rep0 = fc.show(root, KEY)
    sel = fc.select(root, KEY, "cl_a", confirm=True, by=BY, at=AT, reason=REASON)
    # only ONE new file was written: fact-resolutions/<fct>.json; every input byte identical
    inputs_after = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted((root).rglob("*")) if p.is_file()}
    added = set(inputs_after) - set(inputs_before)
    assert added == {"fact-resolutions/" + EXAMPLES["conflict_id"] + ".json"}
    for rel, raw in inputs_before.items():
        assert inputs_after[rel] == raw, "select 不许改 " + rel
    assert all(rel.startswith("fact-claims/") or rel.startswith("fact-sources/") for rel in inputs_before)
    rep1 = fc.show(root, KEY)
    # all four claims still side by side, identical values/display/source; nothing deleted or overwritten
    assert len(rep1["claims"]) == 4 and [c["id"] for c in rep1["claims"]] == CLAIM_IDS
    assert rep1["claims"] == rep0["claims"]
    assert rep1["comparison"] == rep0["comparison"] and rep1["conflict"] is True
    assert rep1["comparison"]["values"] == EXAMPLES["values"]
    assert len(rep1["comparison"]["differences"]) == 3
    assert rep1["resolution"]["claim_id"] == "cl_a" and rep1["state"] == "resolved"
    # the non-selected alternatives are still queryable with their own quotes/sources
    for cid in ("cl_b", "cl_c", "cl_d"):
        c = next(c for c in rep1["claims"] if c["id"] == cid)
        assert c["source_status"] == "ok"
        _resolve_source_quote(root, c["source"])
        assert cid != rep1["resolution"]["claim_id"]
    assert "cl_b" in json.dumps(rep1, ensure_ascii=False) and "每日转账限额调整为 200 元" in json.dumps(rep1, ensure_ascii=False)
    # any candidate may be chosen, including the text-only version; all others remain
    root2 = _copy_root(tmp_path, "text_choice")
    sel_c = fc.select(root2, KEY, "cl_c", confirm=True, by="human:王审核", at=AT, reason="以短信告知的文字版本为准")
    _schema("nf-fact-select-result/1", sel_c)
    assert sel_c["claim_id"] == "cl_c" and sel_c["receipt"]["by"] == "human:王审核"
    rep_c = fc.show(root2, KEY)
    assert rep_c["state"] == "resolved" and len(rep_c["claims"]) == 4 and rep_c["conflict"] is True
    assert rep_c["resolution"]["claim_id"] == "cl_c" and rep_c["comparison"]["values"]["cl_c"] == {"text": "每日转账限额为一百元"}
    assert rep_c["claims"] == rep0["claims"]
    # selecting a claim on agreeing fact keeps agreement; no claim was auto-removed
    root3 = _copy_root(tmp_path, "agree_choice")
    sel_f = fc.select(root3, AGREE_KEY, "cl_f1", confirm=True, by=BY, at=AT, reason="两来源一致，显式记一版为准")
    rep_f = fc.show(root3, AGREE_KEY)
    assert rep_f["state"] == "resolved" and rep_f["conflict"] is False and len(rep_f["claims"]) == 2
    assert rep_f["resolution"]["claim_id"] == "cl_f1" and sel_f["conflict_id"] == EXAMPLES["agree_conflict_id"]


# --------------------------------------------------------------------------- Q09
def test_q09_idempotent_same_claim_and_reselect_appends_history(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    s1 = fc.select(root, KEY, "cl_a", confirm=True, by=BY, at=AT, reason=REASON)
    assert s1["receipt_digest"] == EXAMPLES["receipt_digest"] and s1["action"] == "selected" and s1["history_count"] == 1
    arch_bytes = _archive_path(root).read_bytes()
    # same id + unchanged content -> idempotent, no append, no write even with different by/reason/at
    s2 = fc.select(root, KEY, "cl_a", confirm=True, by="human:other", at="2026-12-19T11:00:00+08:00", reason="再次确认同一版本")
    _schema("nf-fact-select-result/1", s2)
    assert s2["idempotent"] is True and s2["action"] == "idempotent" and s2["history_count"] == 1
    assert s2["receipt_digest"] == s1["receipt_digest"] and s2["receipt"] == s1["receipt"]
    assert s2["previous"] is None
    assert s2["select_digest"] == EXAMPLES["idempotent_select_digest"]
    assert s2["report"]["report_digest"] == EXAMPLES["idempotent_report_digest"] == s1["report"]["report_digest"]
    assert _archive_path(root).read_bytes() == arch_bytes
    # change the selected claim -> append new receipt with previous = old resolution_digest
    s3 = fc.select(root, KEY, "cl_b", confirm=True, by=RBY, at=RAT, reason=RREASON)
    _schema("nf-fact-select-result/1", s3)
    assert s3["action"] == "reselect" and s3["idempotent"] is False and s3["history_count"] == 2
    assert s3["claim_id"] == "cl_b" and s3["previous"] == s1["receipt_digest"]
    assert s3["receipt_digest"] == EXAMPLES["reselect_receipt_digest"] and s3["history_count"] == EXAMPLES["reselect_history_count"] == 2
    assert s3["select_digest"] == EXAMPLES["reselect_select_digest"]
    assert s3["report"]["report_digest"] == EXAMPLES["reselect_report_digest"]
    assert s3["receipt"]["previous"] == s1["receipt_digest"]
    assert s3["receipt"]["resolution_digest"] == s3["receipt_digest"] and s3["receipt"]["claim_id"] == "cl_b"
    hist = fc.history(root, KEY)
    _schema("nf-fact-history/1", hist)
    assert hist["state"] == "resolved" and len(hist["history"]) == 2 and hist["current"] == s3["receipt"]
    assert hist["history"][0] == s1["receipt"] and hist["history"][1] == s3["receipt"]
    assert hist["history"][1]["previous"] == hist["history"][0]["resolution_digest"]
    assert hist["history_digest"] == EXAMPLES["history_digest"]
    assert hist["history_digest"] == fc._dg({k: v for k, v in hist.items() if k != "history_digest"})
    assert hist["current_conflict_digest"] == EXAMPLES["conflict_digest"]
    rep = fc.show(root, KEY)
    _schema("nf-fact-conflict/1", rep)
    assert rep["history"] == hist["history"] and rep["resolution"] == s3["receipt"] and rep["state"] == "resolved"
    # reselect back to cl_a -> third receipt, earlier receipts immutable
    s4 = fc.select(root, KEY, "cl_a", confirm=True, by="human:auditor", at="2026-12-19T12:00:00+08:00", reason="复核后回到政策原文版本")
    assert s4["action"] == "reselect" and s4["history_count"] == 3 and s4["previous"] == s3["receipt_digest"]
    assert s4["receipt"]["claim_id"] == "cl_a" and s4["receipt"]["resolution_digest"] != s1["receipt_digest"]
    hist4 = fc.history(root, KEY)
    assert len(hist4["history"]) == 3 and hist4["history"][0] == s1["receipt"] and hist4["history"][1] == s3["receipt"]
    assert hist4["history"][2] == s4["receipt"] and hist4["history"][2]["previous"] == s3["receipt_digest"]
    assert hist4["current"] == s4["receipt"] and hist4["state"] == "resolved"
    assert fc.verify(root, KEY)["counts"]["resolved"] == 1
    # CLI reselect flow on a separate copy gives the same digests + human output
    root2 = _copy_root(tmp_path, "cli")
    c1 = _ok(_cli(root2, "select", KEY, "--claim", "cl_a", "--confirm", "--by", BY, "--reason", REASON, "--at", AT), "nf-fact-select-result/1")
    assert c1["receipt_digest"] == EXAMPLES["receipt_digest"]
    c2 = _ok(_cli(root2, "select", KEY, "--claim", "cl_b", "--confirm", "--by", RBY, "--reason", RREASON, "--at", RAT), "nf-fact-select-result/1")
    assert c2["receipt_digest"] == EXAMPLES["reselect_receipt_digest"] and c2["previous"] == c1["receipt_digest"]
    ch = _cli(root2, "history", KEY, human=True)
    assert ch.returncode == 0 and "receipts=2" in ch.stdout and "claim=cl_a" in ch.stdout and "claim=cl_b" in ch.stdout
    assert "previous=" + c1["receipt_digest"] in ch.stdout
    sh = _cli(root2, "select", KEY, "--claim", "cl_b", "--confirm", "--by", RBY, "--reason", "重复确认", "--at", RAT, human=True)
    assert sh.returncode == 0 and "idempotent" in sh.stdout and "fact-conflict select ✓" in sh.stdout


# --------------------------------------------------------------------------- Q10
def test_q10_stale_after_source_claim_and_expect_changes(tmp_path: Path) -> None:
    root, s1 = _resolved_root(tmp_path)
    old_rep = fc.show(root, KEY)
    assert old_rep["state"] == "resolved" and fc.verify(root, KEY)["counts"]["resolved"] == 1
    # (1) source document bytes change -> claim source_status stale; old resolution state stale (still queryable)
    sp = root / "fact-sources" / "faq_2024.txt"
    sp.write_bytes(sp.read_bytes().replace("单日转账上限 100 元".encode("utf-8"), "单日转账上限 150 元".encode("utf-8")))
    r_stale = fc.show(root, KEY)
    _schema("nf-fact-conflict/1", r_stale)
    assert r_stale["state"] == "stale" and r_stale["resolution"]["claim_id"] == "cl_a"
    assert r_stale["resolution"] == s1["receipt"] and r_stale["history"] == [s1["receipt"]]
    assert len(r_stale["claims"]) == 4
    cd = next(c for c in r_stale["claims"] if c["id"] == "cl_d")
    assert cd["source_status"] == "stale" and cd["source_issue"] == "digest-mismatch"
    assert r_stale["conflict_digest"] != old_rep["conflict_digest"]
    assert r_stale["resolution"]["conflict_digest"] != r_stale["conflict_digest"]
    _app_err(lambda: fc.verify(root, KEY), "NF-FCT-005")
    va = fc.verify(root)
    assert va["counts"]["resolved"] == 0 and va["counts"]["stale"] >= 2
    assert any(i["kind"] == "resolution" and i["state"] == "stale" for i in va["items"])
    assert any(i["kind"] == "fact" and i["state"] == "stale_source" for i in va["items"])
    hist = fc.history(root, KEY)
    assert hist["state"] == "stale" and hist["current"] == s1["receipt"] and len(hist["history"]) == 1
    ls = fc.list_all(root)
    lim = next(f for f in ls["facts"] if f["fact_key"] == KEY)
    assert lim["state"] == "stale" and lim["current_claim_id"] == "cl_a" and lim["current_by"] == "human:lin"
    # select with old expect digest -> stale zero-write
    before = _tree_snapshot(root)
    _app_err(lambda: fc.select(root, KEY, "cl_a", confirm=True, by=BY, at=AT, reason=REASON,
                               expect_conflict_digest=old_rep["conflict_digest"]), "NF-FCT-005")
    assert _tree_snapshot(root) == before
    # verify old resolved report -> 005; verify the fresh stale report -> 005 (state stale)
    _app_err(lambda: fc.verify(root, report=old_rep), "NF-FCT-005")
    _app_err(lambda: fc.verify(root, report=r_stale), "NF-FCT-005")
    # explicit reaffirm after content change: same claim, new conflict_digest, history appended
    s2 = fc.select(root, KEY, "cl_a", confirm=True, by=BY, at="2026-12-19T10:20:00+08:00", reason="来源已变更，复核后仍以 100 元版本为准")
    _schema("nf-fact-select-result/1", s2)
    assert s2["action"] == "reaffirm" and s2["idempotent"] is False and s2["history_count"] == 2
    assert s2["previous"] == s1["receipt_digest"] and s2["claim_id"] == "cl_a"
    assert s2["receipt"]["conflict_digest"] == r_stale["conflict_digest"] != s1["receipt"]["conflict_digest"]
    assert s2["report"]["state"] == "resolved" and len(s2["report"]["claims"]) == 4
    assert fc.show(root, KEY)["state"] == "resolved" and fc.verify(root, KEY)["counts"]["resolved"] == 1
    # stale sources still visible in the fresh resolved report (state reflects selection freshness only)
    assert next(c for c in s2["report"]["claims"] if c["id"] == "cl_d")["source_status"] == "stale"
    # (2) claim value changed + re-signed -> content conflict_digest changes, old fresh report/resolution stale
    fresh_before = fc.show(root, KEY)
    _mutate_claim_doc(root, "fcd_notice_2025", lambda d: d["claims"][0].__setitem__("value", {"number": 250}))
    r2 = fc.show(root, KEY)
    assert r2["state"] == "stale" and r2["conflict_digest"] != fresh_before["conflict_digest"]
    assert r2["comparison"]["values"]["cl_b"] == {"number": 250} and len(r2["claims"]) == 4
    _app_err(lambda: fc.verify(root, KEY), "NF-FCT-005")
    _app_err(lambda: fc.verify(root, report=fresh_before), "NF-FCT-005")
    _app_err(lambda: fc.verify(root, report=r2), "NF-FCT-005")
    assert fc.verify(root)["counts"]["resolved"] == 0 and fc.verify(root)["counts"]["stale"] >= 2
    # (3) claim display changed (re-signed) -> also stale, new display visible
    _mutate_claim_doc(root, "fcd_notice_2025", lambda d: d["claims"][0].__setitem__("display", "每日转账限额调整为 250 元"))
    r3 = fc.show(root, KEY)
    assert r3["state"] == "stale" and r3["conflict_digest"] != r2["conflict_digest"]
    assert "每日转账限额调整为 250 元" in [c["display"] for c in r3["claims"]]
    assert r3["history"][0] == s1["receipt"] and r3["history"][1] == s2["receipt"]


# --------------------------------------------------------------------------- Q11
def test_q11_tamper_report_resolution_history_digest_fail(tmp_path: Path) -> None:
    base, sel = _resolved_root(tmp_path, "base")
    ap = _archive_path(base)
    arch0 = json.loads(ap.read_text(encoding="utf-8"))
    good_report = fc.show(base, KEY)

    def fresh(name: str) -> Path:
        dst = tmp_path / name
        shutil.copytree(base, dst)
        return dst

    archive_tampers = {
        "current_claim": lambda a: a["current"].__setitem__("claim_id", "cl_b"),
        "receipt_reason": lambda a: a["history"][0].__setitem__("reason", "被改的理由"),
        "receipt_by": lambda a: a["history"][0].__setitem__("by", "human:attacker"),
        "receipt_previous": lambda a: a["history"][0].__setitem__("previous", "0" * 64),
        "receipt_conflict_digest": lambda a: a["history"][0].__setitem__("conflict_digest", "0" * 64),
        "report_display": lambda a: a["report"]["claims"][0].__setitem__("display", "被改的表述"),
        "report_row": lambda a: a["report"]["comparison"]["rows"][0].__setitem__("equal", True),
        "report_row_values": lambda a: a["report"]["comparison"]["rows"][1]["values"].__setitem__("cl_b", 999),
        "report_values": lambda a: a["report"]["comparison"]["values"].__setitem__("cl_b", {"number": 999}),
        "report_conflict": lambda a: a["report"].__setitem__("conflict", False),
        "report_conflict_digest": lambda a: a["report"].__setitem__("conflict_digest", "0" * 64),
        "report_state": lambda a: a["report"].__setitem__("state", "stale"),
        "report_source_quote": lambda a: a["report"]["claims"][0]["source"].__setitem__("quote", "被改的引文"),
        "current_extra": lambda a: a["current"].__setitem__("extra", 1),
        "archive_extra": lambda a: a.__setitem__("extra", 1),
        "archive_drop": lambda a: a.pop("current"),
        "archive_resolution_digest": lambda a: a.__setitem__("resolution_digest", "0" * 64),
        "archive_drop_history_current": lambda a: (a.__setitem__("current", copy.deepcopy(a["history"][0])),
                                                  a["current"].__setitem__("claim_id", "cl_b")),
    }
    for i, (name, mutate) in enumerate(archive_tampers.items()):
        root = fresh("t" + str(i))
        arch = json.loads((root / "fact-resolutions" / (EXAMPLES["conflict_id"] + ".json")).read_text(encoding="utf-8"))
        mutate(arch)
        _write_json_lf(root / "fact-resolutions" / (EXAMPLES["conflict_id"] + ".json"), arch)
        _app_err(lambda r=root: fc.show(r, KEY), "NF-FCT-004")
        _app_err(lambda r=root: fc.verify(r), "NF-FCT-004")
        _app_err(lambda r=root: fc.verify(r, KEY), "NF-FCT-004")
        _app_err(lambda r=root: fc.history(r, KEY), "NF-FCT-004")
        ls_t = fc.list_all(root)
        _schema("nf-fact-conflict-list/1", ls_t)
        assert ls_t["counts"]["invalid"] == 1 and ls_t["invalid"][0]["kind"] == "resolution"
        assert ls_t["counts"]["facts"] == 2 and ls_t["counts"]["resolved"] == 0
        _app_err(lambda r=root: fc.select(r, KEY, "cl_c", confirm=True, by=BY, at=AT, reason=REASON), "NF-FCT-004")
        _err(_cli(root, "show", KEY), "NF-FCT-004")
        _err(_cli(root, "verify", KEY), "NF-FCT-004")
    # bad JSON / truncated archive: show/verify/history -> 004; list -> invalid[] not silently skipped
    for i, bad in enumerate((b"{not json", b"", b"[]", b"null")):
        root = fresh("badjson" + str(i))
        (root / "fact-resolutions" / (EXAMPLES["conflict_id"] + ".json")).write_bytes(bad)
        _app_err(lambda r=root: fc.show(r, KEY), "NF-FCT-004")
        _app_err(lambda r=root: fc.verify(r), "NF-FCT-004")
        _app_err(lambda r=root: fc.history(r, KEY), "NF-FCT-004")
        ls = fc.list_all(root)
        _schema("nf-fact-conflict-list/1", ls)
        assert len(ls["invalid"]) == 1 and ls["invalid"][0]["kind"] == "resolution"
        assert ls["invalid"][0]["file"] == "fact-resolutions/" + EXAMPLES["conflict_id"] + ".json"
        assert ls["counts"]["invalid"] == 1
    # external report tamper -> 004
    report_tampers = {
        "display": lambda r: r["claims"][0].__setitem__("display", "被改的表述"),
        "value": lambda r: r["claims"][1]["value"].__setitem__("number", 999),
        "row_equal": lambda r: r["comparison"]["rows"][0].__setitem__("equal", True),
        "conflict": lambda r: r.__setitem__("conflict", False),
        "conflict_digest": lambda r: r.__setitem__("conflict_digest", "0" * 64),
        "report_digest": lambda r: r.__setitem__("report_digest", "0" * 64),
        "report_extra": lambda r: r.__setitem__("extra", 1),
        "report_drop": lambda r: r.pop("state"),
        "state_unresolved": lambda r: r.__setitem__("state", "unresolved"),
        "resolution_none": lambda r: r.__setitem__("resolution", None),
        "resolution_reason": lambda r: r["resolution"].__setitem__("reason", "被改的理由"),
        "resolution_by": lambda r: r["resolution"].__setitem__("by", "human:attacker"),
        "resolution_claim": lambda r: r["resolution"].__setitem__("claim_id", "cl_b"),
        "history_by": lambda r: r["history"][0].__setitem__("by", "human:attacker"),
        "history_extra_receipt": lambda r: r["history"].append(copy.deepcopy(r["history"][0])),
        "history_previous": lambda r: r["history"][0].__setitem__("previous", "0" * 64),
        "history_drop": lambda r: r.__setitem__("history", []),
        "source_digest": lambda r: r["claims"][0]["source"].__setitem__("digest", "0" * 64),
        "source_path": lambda r: r["claims"][0]["source"].__setitem__("path", "fact-sources/other.json"),
        "source_status": lambda r: r["claims"][0].__setitem__("source_status", "stale"),
    }
    for name, mutate in report_tampers.items():
        bad_rep = copy.deepcopy(good_report)
        mutate(bad_rep)
        _app_err(lambda b=bad_rep: fc.verify(base, report=b), "NF-FCT-004")
    _app_err(lambda: fc.verify(base, report={}), "NF-FCT-004")
    _app_err(lambda: fc.verify(base, report=[]), "NF-FCT-004")
    # claims doc tamper (not re-signed) -> 004 on every read path
    root = fresh("claimtamper")
    p, doc = _claim_doc(root, "fcd_notice_2025")
    doc["claims"][0]["display"] = "未重签的表述改动"
    _write_json_lf(p, doc)
    _app_err(lambda: fc.show(root, KEY), "NF-FCT-004")
    _app_err(lambda: fc.verify(root), "NF-FCT-004")
    _app_err(lambda: fc.list_all(root), "NF-FCT-004")
    p, doc = _claim_doc(root, "fcd_notice_2025")
    doc["doc_digest"] = "0" * 64
    _write_json_lf(p, doc)
    _app_err(lambda: fc.history(root, KEY), "NF-FCT-004")
    # valid archive still passes untouched (guard against over-eager tamper checks)
    assert fc.verify(base, KEY)["counts"]["resolved"] == 1
    assert fc.verify(base, report=good_report)["counts"]["resolved"] == 1
    assert arch0 == json.loads(ap.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- Q12
def test_q12_cli_end_to_end_report_inputs_human_and_empty_root(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    ls0 = _ok(_cli(root, "list"), "nf-fact-conflict-list/1")
    assert ls0["counts"]["facts"] == 2 and ls0["counts"]["unresolved"] == 2
    rep0 = _ok(_cli(root, "show", KEY), "nf-fact-conflict/1")
    assert rep0["state"] == "unresolved" and rep0["conflict"] is True
    assert _ok(_cli(root, "build", KEY), "nf-fact-conflict/1")["report_digest"] == rep0["report_digest"]
    assert _ok(_cli(root, "show", EXAMPLES["conflict_id"]), "nf-fact-conflict/1") == rep0
    h0 = _cli(root, "show", KEY, human=True)
    assert h0.returncode == 0 and EXAMPLES["conflict_id"] in h0.stdout and "cl_c" in h0.stdout and "quote:" in h0.stdout
    # select -> idempotent -> history -> verify -> list via CLI
    s1 = _ok(_cli(root, "select", KEY, "--claim", "cl_a", "--confirm", "--by", BY, "--reason", REASON, "--at", AT), "nf-fact-select-result/1")
    assert s1["receipt_digest"] == EXAMPLES["receipt_digest"] and s1["action"] == "selected" and s1["idempotent"] is False
    s2 = _ok(_cli(root, "select", KEY, "--claim", "cl_a", "--confirm", "--by", "human:other", "--reason", "重复确认", "--at", AT), "nf-fact-select-result/1")
    assert s2["idempotent"] is True and s2["receipt_digest"] == s1["receipt_digest"] and s2["history_count"] == 1
    hist = _ok(_cli(root, "history", KEY), "nf-fact-history/1")
    assert hist["state"] == "resolved" and len(hist["history"]) == 1 and hist["current"] == s1["receipt"]
    hist2 = _ok(_cli(root, "history", EXAMPLES["conflict_id"]), "nf-fact-history/1")
    assert hist2["history"] == hist["history"] and hist2["conflict_id"] == hist["conflict_id"]
    vt = _ok(_cli(root, "verify", KEY), "nf-fact-verify/1")
    assert vt["scope"] == {"kind": "fact", "target": KEY} and vt["counts"]["resolved"] == 1
    vt2 = _ok(_cli(root, "verify", EXAMPLES["conflict_id"]), "nf-fact-verify/1")
    assert vt2["scope"] == {"kind": "fact", "target": EXAMPLES["conflict_id"]} and vt2["counts"] == vt["counts"]
    va = _ok(_cli(root, "verify"), "nf-fact-verify/1")
    assert va["scope"] == {"kind": "all", "target": None} and va["counts"]["resolutions"] == 1 and va["counts"]["resolved"] == 1
    ls1 = _ok(_cli(root, "list"), "nf-fact-conflict-list/1")
    lim = next(f for f in ls1["facts"] if f["fact_key"] == KEY)
    assert lim["state"] == "resolved" and lim["current_claim_id"] == "cl_a" and lim["current_by"] == BY
    # --report inline / file / stdin on the current resolved report
    rep1 = _ok(_cli(root, "show", KEY), "nf-fact-conflict/1")
    assert rep1["state"] == "resolved" and rep1["report_digest"] == EXAMPLES["report_digest_resolved"]
    vin = _ok(_cli(root, "verify", "--report", json.dumps(rep1, ensure_ascii=False)), "nf-fact-verify/1")
    assert vin["scope"] == {"kind": "report_input", "target": rep1["id"]} and vin["counts"]["resolved"] == 1
    rp = tmp_path / "report.json"
    rp.write_bytes((json.dumps(rep1, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    vf = _ok(_cli(root, "verify", "--report", str(rp)), "nf-fact-verify/1")
    assert vf["counts"] == vin["counts"] and vf["scope"] == vin["scope"]
    vs = _ok(_cli(root, "verify", "--report", "-", stdin=json.dumps(rep1, ensure_ascii=False).encode("utf-8")), "nf-fact-verify/1")
    assert vs["counts"]["resolved"] == 1
    vs2 = _ok(_cli(root, "verify", "--report", "-", stdin=(json.dumps(rep1, ensure_ascii=False) + "\n").encode("utf-8")), "nf-fact-verify/1")
    assert vs2["counts"] == vin["counts"]
    # --report stale (unresolved old report; and tampered report)
    _err(_cli(root, "verify", "--report", json.dumps(rep0, ensure_ascii=False)), "NF-FCT-005")
    bad = copy.deepcopy(rep1)
    bad["resolution"]["reason"] = "被改的理由"
    _err(_cli(root, "verify", "--report", json.dumps(bad, ensure_ascii=False)), "NF-FCT-004")
    bad2 = copy.deepcopy(rep1)
    bad2["conflict_digest"] = "0" * 64
    _err(_cli(root, "verify", "--report", json.dumps(bad2, ensure_ascii=False)), "NF-FCT-004")
    _err(_cli(root, "verify", KEY, "--report", json.dumps(rep1, ensure_ascii=False)), "NF-FCT-001")
    _err(_cli(root, "verify", "--report", str(tmp_path / "nope.json")), "NF-FCT-002")
    _err(_cli(root, "verify", "--report", "{not json"), "NF-FCT-001")
    # human output for every subcommand
    hs = _cli(root, "select", KEY, "--claim", "cl_d", "--confirm", "--by", "human:王审核", "--reason", "以客服口径为准", "--at", AT, human=True)
    assert hs.returncode == 0, hs.stderr
    assert "fact-conflict select ✓" in hs.stdout and "claim=cl_d" in hs.stdout and "human:王审核" in hs.stdout
    assert "previous=" + s1["receipt_digest"] in hs.stdout and "resolution_path" not in hs.stdout
    hh = _cli(root, "history", KEY, human=True)
    assert hh.returncode == 0 and "receipts=2" in hh.stdout and "resolution_digest=" in hh.stdout
    hv = _cli(root, "verify", KEY, human=True)
    assert hv.returncode == 0 and "fact-conflict verify ✓" in hv.stdout and "checks:" in hv.stdout
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and "fact-conflict list" in hl.stdout and EXAMPLES["conflict_id"] in hl.stdout
    # NFSTUDIO_HOME default root works without --root
    envres = run_cli("--json", "fact-conflict", "list", env={"NFSTUDIO_HOME": str(root)})
    envok = _ok(envres, "nf-fact-conflict-list/1")
    assert envok["counts"]["facts"] == 2 and envok["counts"]["resolved"] == 1
    # empty root: list/verify return empty collections, no directories are created
    empty = tmp_path / "empty"
    empty.mkdir()
    el = _ok(_cli(empty, "list"), "nf-fact-conflict-list/1")
    assert el["facts"] == [] and el["invalid"] == [] and el["counts"] == {"facts": 0, "conflicts": 0, "resolved": 0, "stale": 0, "unresolved": 0, "invalid": 0}
    ev = _ok(_cli(empty, "verify"), "nf-fact-verify/1")
    assert ev["items"] == [] and ev["counts"] == {"facts": 0, "resolutions": 0, "conflicts": 0, "resolved": 0, "stale": 0, "invalid": 0}
    _err(_cli(empty, "show", KEY), "NF-FCT-002")
    _err(_cli(empty, "history", KEY), "NF-FCT-002")
    _err(_cli(empty, "verify", KEY), "NF-FCT-002")
    assert list(empty.iterdir()) == []


# --------------------------------------------------------------------------- Q13
def test_q13_verify_scopes_list_states_and_orphans(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    s1 = fc.select(root, KEY, "cl_a", confirm=True, by=BY, at=AT, reason=REASON)
    s2 = fc.select(root, KEY, "cl_b", confirm=True, by=RBY, at=RAT, reason=RREASON)
    rep = fc.show(root, KEY)
    arch_dig = json.loads(_archive_path(root).read_text(encoding="utf-8"))["resolution_digest"]
    va = fc.verify(root)
    _schema("nf-fact-verify/1", va)
    assert va["verified"] is True and va["scope"] == {"kind": "all", "target": None}
    assert va["counts"] == {"facts": 2, "resolutions": 1, "conflicts": 1, "resolved": 1, "stale": 0, "invalid": 0}
    assert va["checks"] == fc.VERIFY_CHECKS and len(va["checks"]) >= 9
    assert va["verify_digest"] == fc._dg({k: v for k, v in va.items() if k != "verify_digest"})
    res_items = [i for i in va["items"] if i["kind"] == "resolution"]
    assert len(res_items) == 1 and res_items[0]["state"] == "resolved" and res_items[0]["digest"] == arch_dig
    fact_items = [i for i in va["items"] if i["kind"] == "fact"]
    assert {(i["id"], i["state"]) for i in fact_items} == {(EXAMPLES["conflict_id"], "conflict"), (EXAMPLES["agree_conflict_id"], "consistent")}
    assert va["verify_digest"] == fc.verify(root)["verify_digest"]
    # target by id and by key; unresolved target without archive is OK
    vt_key = fc.verify(root, KEY)
    vt_id = fc.verify(root, EXAMPLES["conflict_id"])
    assert vt_key["counts"] == vt_id["counts"] == {"facts": 1, "resolutions": 1, "conflicts": 1, "resolved": 1, "stale": 0, "invalid": 0}
    assert vt_key["scope"] == {"kind": "fact", "target": KEY} and vt_id["scope"]["target"] == EXAMPLES["conflict_id"]
    assert vt_key["verify_digest"] != vt_id["verify_digest"]
    vu = fc.verify(root, AGREE_KEY)
    assert vu["counts"] == {"facts": 1, "resolutions": 0, "conflicts": 0, "resolved": 0, "stale": 0, "invalid": 0}
    assert vu["items"] == [{"kind": "fact", "id": EXAMPLES["agree_conflict_id"], "digest": EXAMPLES["agree_conflict_digest"], "state": "consistent"}]
    # report input for resolved report
    vin = fc.verify(root, report=rep)
    _schema("nf-fact-verify/1", vin)
    assert vin["scope"] == {"kind": "report_input", "target": rep["id"]}
    assert vin["counts"] == {"facts": 1, "resolutions": 1, "conflicts": 1, "resolved": 1, "stale": 0, "invalid": 0}
    assert vin["items"][0] == {"kind": "report_input", "id": rep["id"], "digest": rep["report_digest"], "state": "current"}
    # report input for an unresolved report on a fact with no archive
    rep_agree = fc.show(root, AGREE_KEY)
    vin_agree = fc.verify(root, report=rep_agree)
    assert vin_agree["counts"]["resolutions"] == 0 and vin_agree["counts"]["resolved"] == 0 and vin_agree["counts"]["conflicts"] == 0
    # archives for facts that disappeared -> orphan counted stale (verify all) and invalid (list)
    orphan_root = tmp_path / "orphan"
    shutil.copytree(root, orphan_root)
    for name in ("fcd_policy_2024.json", "fcd_notice_2025.json", "fcd_sms_2026.json"):
        (orphan_root / "fact-claims" / name).unlink()
    vo = fc.verify(orphan_root)
    _schema("nf-fact-verify/1", vo)
    assert vo["counts"] == {"facts": 1, "resolutions": 1, "conflicts": 0, "resolved": 0, "stale": 1, "invalid": 0}
    assert [i for i in vo["items"] if i["kind"] == "resolution"] == [{"kind": "resolution", "id": EXAMPLES["conflict_id"], "digest": arch_dig, "state": "stale"}]
    lo = fc.list_all(orphan_root)
    _schema("nf-fact-conflict-list/1", lo)
    assert lo["counts"]["facts"] == 1 and lo["counts"]["invalid"] == 1 and lo["counts"]["facts"] == 1
    assert lo["invalid"][0]["kind"] == "resolution" and lo["invalid"][0]["file"] == "fact-resolutions/" + EXAMPLES["conflict_id"] + ".json"
    # after changing a source: list keeps old choice visible as stale; verify all counts fact stale_source + resolution stale
    stale_root = tmp_path / "stale"
    shutil.copytree(root, stale_root)
    sp = stale_root / "fact-sources" / "faq_2024.txt"
    sp.write_bytes(sp.read_bytes() + b"\n")
    vs = fc.verify(stale_root)
    _schema("nf-fact-verify/1", vs)
    assert vs["counts"]["facts"] == 2 and vs["counts"]["resolutions"] == 1
    assert vs["counts"]["resolved"] == 0 and vs["counts"]["stale"] == 2
    item_states = {(i["kind"], i["id"]): i["state"] for i in vs["items"]}
    assert item_states[("fact", EXAMPLES["conflict_id"])] == "stale_source"
    assert item_states[("resolution", EXAMPLES["conflict_id"])] == "stale"
    assert item_states[("fact", EXAMPLES["agree_conflict_id"])] == "consistent"
    ls = fc.list_all(stale_root)
    lim = next(f for f in ls["facts"] if f["fact_key"] == KEY)
    assert lim["state"] == "stale" and lim["current_claim_id"] == "cl_b" and lim["history"] == 2 and lim["conflict"] is True
    assert ls["counts"] == {"facts": 2, "conflicts": 1, "resolved": 0, "stale": 1, "unresolved": 1, "invalid": 0}
    assert _audit_verify_digest(vs) and _audit_list_digest(ls) and _audit_history_digest(fc.history(stale_root, KEY))
    # stale reports rejected by --report; fresh resolved reaffirm accepted again
    _app_err(lambda: fc.verify(stale_root, report=rep), "NF-FCT-005")
    _app_err(lambda: fc.verify(stale_root, KEY), "NF-FCT-005")
    s3 = fc.select(stale_root, KEY, "cl_b", confirm=True, by="human:auditor", at="2026-12-19T12:30:00+08:00", reason="来源尾随换行变化后复核，仍以 200 元公告为准")
    assert s3["action"] == "reaffirm" and s3["history_count"] == 3 and s3["previous"] == s2["receipt_digest"]
    vr = fc.verify(stale_root, KEY)
    assert vr["counts"]["resolved"] == 1 and vr["counts"]["resolutions"] == 1
    vrep = fc.verify(stale_root, report=fc.show(stale_root, KEY))
    assert vrep["counts"]["resolved"] == 1 and vrep["counts"]["stale"] == 0


def _audit_verify_digest(v: dict) -> bool:
    return v["verify_digest"] == fc._dg({k: x for k, x in v.items() if k != "verify_digest"})


def _audit_list_digest(ls: dict) -> bool:
    return ls["list_digest"] == fc._dg({k: x for k, x in ls.items() if k != "list_digest"})


def _audit_history_digest(h: dict) -> bool:
    return h["history_digest"] == fc._dg({k: x for k, x in h.items() if k != "history_digest"})


# --------------------------------------------------------------------------- Q14
def test_q14_performance_regression_and_new_text_lf(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "perfroot"
    (root / "fact-claims").mkdir(parents=True)
    (root / "fact-sources").mkdir(parents=True)
    n_facts = 40
    for fi in range(n_facts):
        key = "perf.f%02d" % fi
        name = "src_f%02d.txt" % fi
        lines = ["性能事实 %02d 的三个来源版本：" % fi,
                 "第 A 版：限额为 %d 元。" % (100 + fi),
                 "第 B 版：限额为 %d 元。" % (200 + fi),
                 "第 C 版：限额为三百元（文字版）。"]
        src_bytes = ("\n".join(lines) + "\n").encode("utf-8")
        (root / "fact-sources" / name).write_bytes(src_bytes)
        sha = sha256_hex(src_bytes)
        claims = []
        for j, (cid, val, disp, ln, q) in enumerate([
                ("cl_a", {"number": 100 + fi}, "限额为 %d 元" % (100 + fi), 1, "限额为 %d 元" % (100 + fi)),
                ("cl_b", {"number": 200 + fi}, "限额为 %d 元" % (200 + fi), 2, "限额为 %d 元" % (200 + fi)),
                ("cl_c", {"text": "限额为三百元（文字版）"}, "限额为三百元（文字版）", 3, "限额为三百元（文字版）")]):
            claims.append({"id": cid, "value": val, "display": disp,
                           "source": {"kind": "doc", "ref": "perf-%02d-%s" % (fi, cid), "path": "fact-sources/" + name,
                                      "pointer": "/lines/" + str(ln), "quote": q, "digest": sha},
                           "by": "perf-owner", "at": "2026-12-01T09:00:00+08:00"})
        _write_claim_doc(root, "fcd_f%02d" % fi, key, "性能事实 %02d" % fi, claims)
    t0 = time.perf_counter()
    rep = fc.show(root, "perf.f00")
    t_show = time.perf_counter() - t0
    assert rep["conflict"] is True and len(rep["claims"]) == 3 and rep["state"] == "unresolved"
    assert all(c["source_status"] == "ok" for c in rep["claims"])
    assert fc.show(root, "perf.f00")["report_digest"] == rep["report_digest"]
    t0 = time.perf_counter()
    ls = fc.list_all(root)
    t_list = time.perf_counter() - t0
    assert ls["counts"]["facts"] == n_facts and ls["counts"]["conflicts"] == n_facts and ls["counts"]["unresolved"] == n_facts
    t0 = time.perf_counter()
    sel = fc.select(root, "perf.f00", "cl_b", confirm=True, by=BY, at=AT, reason="性能夹具：显式选 B 版")
    t_sel = time.perf_counter() - t0
    assert sel["action"] == "selected" and sel["history_count"] == 1
    sel2 = fc.select(root, "perf.f00", "cl_b", confirm=True, by=BY, at=AT, reason="性能夹具：显式选 B 版")
    assert sel2["idempotent"] is True and sel2["receipt_digest"] == sel["receipt_digest"]
    t0 = time.perf_counter()
    v = fc.verify(root)
    t_verify = time.perf_counter() - t0
    assert v["counts"]["facts"] == n_facts and v["counts"]["resolutions"] == 1 and v["counts"]["resolved"] == 1 and v["counts"]["stale"] == 0
    perf_results.append(perf_gate.check_samples("v7_32_e2e.t_show.max", budget_ms=5000.0, metric="max", samples_ms=[(t_show) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_32_e2e.t_list.max", budget_ms=10000.0, metric="max", samples_ms=[(t_list) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_32_e2e.t_sel.max", budget_ms=8000.0, metric="max", samples_ms=[(t_sel) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_32_e2e.t_verify.max", budget_ms=15000.0, metric="max", samples_ms=[(t_verify) * 1000.0], environment=_perf_env))
    # regression: previous V7 subcommands still parse / help; error code registry keeps prior codes
    for cmd in ("duplicate", "outline", "term-change", "shared-block", "fact-conflict"):
        h = run_cli(cmd, "--help")
        assert h.returncode == 0 and "usage:" in h.stdout.lower(), (cmd, h.stderr[:400])
    for code in ("NF-DUP-001", "NF-DUP-005", "NF-OL-005", "NF-TCP-005", "NF-FCT-001", "NF-FCT-005"):
        assert code in CODES and CODES[code]["exit"] in (1, 2, 3)
    # new/modified text files are UTF-8 no BOM + LF without any post-hoc conversion
    for p in [REPO / "app" / "cli" / "nf_app" / "fact_conflict.py",
              REPO / "app" / "cli" / "nf_app" / "commands" / "fact_conflict_cmd.py",
              REPO / "app" / "tests" / "test_v7_32_e2e.py", REPO / "app" / "docs" / "CLI.md", PLAN_DOC,
              REPO / "app" / "schema" / "error_codes.json", REPO / "app" / "cli" / "nf_app" / "cli.py"]:
        raw = p.read_bytes()
        assert b"\r\n" not in raw and not raw.startswith(b"\xef\xbb\xbf"), p
        raw.decode("utf-8")
    for d in (FC_SCHEMA_DIR, FX_DIR):
        for p in sorted(d.rglob("*")):
            if p.is_file():
                raw = p.read_bytes()
                assert b"\r\n" not in raw and not raw.startswith(b"\xef\xbb\xbf"), p
                raw.decode("utf-8")
    perf_gate.enforce(perf_results)
