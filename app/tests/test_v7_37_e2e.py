"""V7-37 交付规格包 e2e（14 道）。

S1 closed schema/fixtures/examples/错误码/docs；S2 规格 add/update/list/show（每形态多规格、坏规则拒绝、写闸）；
S3 同源按多个规格各 generate 独立 output（幂等、不互相覆盖、source_refs 可解析）；S4 合规/违规逐项定位
（char/word/line、必填字段、card_size）不假 pass；S5 同源 outputs 查询、规格更新保留旧版本与旧输出、
源/规格改动→stale、tamper fail-closed、CLI/human/perf/回归/LF hygiene。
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
from nf_app import delivery_spec as dsp  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-37_DELIVERY_SPEC_PACK_TOP_BENCHMARK.md"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
SCHEMA_DIR_DSP = SCHEMA_DIR / "delivery_spec"
FX_DIR = REPO / "app" / "fixtures" / "delivery_spec"
FX_ROOT = FX_DIR / "root"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
SCHEMA_FILES = sorted([
    "nf-delivery-source.schema.json", "nf-delivery-spec.schema.json", "nf-delivery-output.schema.json",
    "nf-delivery-spec-write-result.schema.json", "nf-delivery-spec-show.schema.json",
    "nf-delivery-spec-list.schema.json", "nf-delivery-generate-result.schema.json",
    "nf-delivery-outputs.schema.json", "nf-delivery-spec-check.schema.json",
    "nf-delivery-spec-verify.schema.json", "nf-delivery-source-create-result.schema.json",
])
SCHEMA_BY_ID = {
    "nf-delivery-source/1": "nf-delivery-source.schema.json",
    "nf-delivery-spec/1": "nf-delivery-spec.schema.json",
    "nf-delivery-output/1": "nf-delivery-output.schema.json",
    "nf-delivery-spec-write-result/1": "nf-delivery-spec-write-result.schema.json",
    "nf-delivery-spec-show/1": "nf-delivery-spec-show.schema.json",
    "nf-delivery-spec-list/1": "nf-delivery-spec-list.schema.json",
    "nf-delivery-generate-result/1": "nf-delivery-generate-result.schema.json",
    "nf-delivery-outputs/1": "nf-delivery-outputs.schema.json",
    "nf-delivery-spec-check/1": "nf-delivery-spec-check.schema.json",
    "nf-delivery-spec-verify/1": "nf-delivery-spec-verify.schema.json",
    "nf-delivery-source-create-result/1": "nf-delivery-source-create-result.schema.json",
}
DSP_CODES = {"NF-DSP-001": 1, "NF-DSP-002": 2, "NF-DSP-003": 3, "NF-DSP-004": 1, "NF-DSP-005": 1,
             "NF-DSP-006": 3, "NF-DSP-007": 3}
ALL_CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}

SRC = "dsrc_launch"
SRC_REL = "delivery-sources/dsrc_launch.json"
O_FIELDS = {"card": ("title", "text", "width", "height"), "qa": ("question", "answer"), "long": ("title", "text")}
FORM_FIELDS = {"card": ("title", "text"), "qa": ("question", "answer"), "long": ("title", "text")}
SPEC_IDS = sorted(EXAMPLES["spec_digests"])
OUT_BY_SPEC = {sid: EXAMPLES["outputs"][sid]["output_id"] for sid in SPEC_IDS}
SPEC_FILES = [sid + ".v1.json" for sid in SPEC_IDS]
OUT_FILES = [oid + ".json" for oid in EXAMPLES["output_order"]]
FIXTURE_TREE = sorted([SRC_REL] + ["delivery-specs/" + f for f in SPEC_FILES]
                      + ["delivery-spec-outputs/" + f for f in OUT_FILES])


# --------------------------------------------------------------------------- helpers
def _validator(name: str) -> Draft202012Validator:
    name = SCHEMA_BY_ID.get(name, name)
    if name not in VALIDATORS:
        schema = json.loads((SCHEMA_DIR_DSP / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:8]], json.dumps(obj, ensure_ascii=False)[:1200])


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("delivery-spec", "--root", str(root)) if human else ("--json", "delivery-spec", "--root", str(root))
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
    assert res.returncode == DSP_CODES[code], (code, res.returncode, DSP_CODES[code])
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
    return root / "delivery-sources" / (SRC + ".json")


def _specf(root: Path, sid: str, version: int = 1) -> Path:
    return root / "delivery-specs" / (sid + ".v" + str(version) + ".json")


def _outf(root: Path, oid: str) -> Path:
    return root / "delivery-spec-outputs" / (oid + ".json")


def _rule(rid: str, kind: str, **kw) -> dict:
    d = {"rule_id": rid, "kind": kind}
    d.update(kw)
    return d


def _draft(sid: str, name: str = "新增卡片规格", form: str = "card", rules=None, **extra) -> dict:
    if rules is None:
        rules = [
            _rule("req_title", "required_field", field="title", message="必含非空标题字段 title"),
            _rule("max_chars_text", "max_chars", field="text", limit=300, message="正文不超过 300 字符"),
            _rule("card_size", "card_size", width=1080, height=1080, message="卡片尺寸必须为 1080x1080"),
        ]
    d = {"schema": "nf-delivery-spec/1", "id": sid, "name": name, "form": form, "rules": rules}
    d.update(extra)
    return d


def _resign_source(doc: dict) -> dict:
    doc["source_digest"] = digest({k: v for k, v in doc.items() if k != "source_digest"})
    return doc


def _resign_spec(doc: dict) -> dict:
    doc["spec_digest"] = digest({k: v for k, v in doc.items() if k != "spec_digest"})
    return doc


def _resign_output(doc: dict) -> dict:
    doc["output_digest"] = digest({k: v for k, v in doc.items() if k != "output_digest"})
    return doc


def _ptr(doc, pointer: str):
    cur = doc
    for tok in pointer[1:].split("/"):
        tok = tok.replace("~1", "/").replace("~0", "~")
        cur = cur[int(tok)] if isinstance(cur, list) else cur[tok]
    return cur


def _ptr_ok(doc, pointer: str) -> bool:
    try:
        _ptr(doc, pointer)
        return True
    except (KeyError, IndexError, TypeError, ValueError):
        return False


def _show(root: Path, *args: str) -> dict:
    return _ok(_cli(root, "show", *args), "nf-delivery-spec-show/1")


def _list(root: Path) -> dict:
    return _ok(_cli(root, "list"), "nf-delivery-spec-list/1")


def _outputs(root: Path, *args: str) -> dict:
    return _ok(_cli(root, "outputs", *args), "nf-delivery-outputs/1")


def _verify(root: Path, *args: str) -> dict:
    return _ok(_cli(root, "verify", *args), "nf-delivery-spec-verify/1")


def _check_ok(root: Path, *args: str) -> dict:
    return _ok(_cli(root, "check", *args), "nf-delivery-spec-check/1")


def _check_bad(root: Path, code: str, *args: str) -> dict:
    env = _err(_cli(root, "check", *args), code)
    assert env["result"] is not None
    _schema("nf-delivery-spec-check/1", env["result"])
    return env["result"]


def _new_source(base_doc: dict, sid: str, **changes) -> dict:
    doc = copy.deepcopy(base_doc)
    doc["id"] = sid
    for k, v in changes.items():
        doc[k] = v
    return _resign_source(doc)


# --------------------------------------------------------------------------- T01 schema / fixtures / docs
def test_01_schema_fixtures_examples_errorcodes_docs() -> None:
    assert sorted(p.name for p in SCHEMA_DIR_DSP.glob("*.schema.json")) == SCHEMA_FILES
    assert sorted(SCHEMA_BY_ID.values()) == SCHEMA_FILES
    for name in SCHEMA_FILES:
        sch = json.loads((SCHEMA_DIR_DSP / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(sch)

        def walk(o):
            if isinstance(o, dict):
                if o.get("type") == "object":
                    # 闭合的两种等价写法：additionalProperties:false；或动态字段映射由
                    # propertyNames(pattern) 封住键 + additionalProperties(schema) 约束值
                    # （delivery source 的 fields；键面不再用含 regex 元字符的 patternProperties 键，
                    # 以过 text-hygiene 的 JSON 键标识词法）。
                    closed = o.get("additionalProperties") is False or (
                        isinstance(o.get("additionalProperties"), dict)
                        and isinstance(o.get("propertyNames"), dict)
                        and bool(o["propertyNames"].get("pattern")))
                    assert closed, (name, o.get("title"))
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)

        walk(sch)
    raw = _srcf(FX_ROOT).read_bytes()
    src = json.loads(raw.decode("utf-8"))
    _schema("nf-delivery-source/1", src)
    assert src["id"] == SRC and sha256_hex(raw) == EXAMPLES["source_file_sha256"]
    assert src["source_digest"] == EXAMPLES["source_digest"]
    assert digest({k: v for k, v in src.items() if k != "source_digest"}) == src["source_digest"]
    assert src["width"] == 1080 and src["height"] == 1080
    assert len(src["fields"]["text"]) == 129 and len(src["fields"]["text"].split()) == 12
    assert len(src["fields"]["text"].splitlines()) == 4 and len(src["fields"]["answer"]) == 72
    # 9 specs: closed, pinned digests, per-form multiple targets (card 4 / qa 2 / long 3)
    specs = {}
    for sid in SPEC_IDS:
        doc = _load(_specf(FX_ROOT, sid))
        assert _specf(FX_ROOT, sid).name == sid + ".v1.json"
        _schema("nf-delivery-spec/1", doc)
        assert doc["id"] == sid and doc["version"] == 1
        assert doc["spec_digest"] == EXAMPLES["spec_digests"][sid] == digest(
            {k: v for k, v in doc.items() if k != "spec_digest"})
        assert 1 <= len(doc["rules"]) <= 20
        assert len({r["rule_id"] for r in doc["rules"]}) == len(doc["rules"])
        specs[sid] = doc
    forms = {f: sorted(s["id"] for s in specs.values() if s["form"] == f) for f in ("card", "qa", "long")}
    assert forms == {f: sorted(v) for f, v in EXAMPLES["spec_ids_by_form"].items()}
    assert len(forms["card"]) >= 2 and len(forms["qa"]) >= 2 and len(forms["long"]) >= 2
    kinds = {r["kind"] for s in specs.values() for r in s["rules"]}
    assert {"max_chars", "max_words", "max_lines", "min_chars", "required_field", "card_size"} <= kinds
    # 9 outputs: closed, digests pinned, status/issues match examples, independent file per spec
    assert len(OUT_BY_SPEC) == 9 and len(set(OUT_BY_SPEC.values())) == 9
    seen_outputs = set()
    for sid in SPEC_IDS:
        info = EXAMPLES["outputs"][sid]
        oid = info["output_id"]
        path = _outf(FX_ROOT, oid)
        assert path.name == oid + ".json"
        out = _load(path)
        _schema("nf-delivery-output/1", out)
        dsp._validate_output_doc(out, "fixture")
        assert out["id"] == oid and oid not in seen_outputs
        seen_outputs.add(oid)
        assert out["spec_id"] == sid and out["spec_version"] == 1 and out["spec_digest"] == specs[sid]["spec_digest"]
        assert out["source"] == {"id": SRC, "digest": EXAMPLES["source_digest"]}
        assert out["form"] == specs[sid]["form"]
        assert out["output_digest"] == info["output_digest"]
        assert digest({k: v for k, v in out.items() if k != "output_digest"}) == info["output_digest"]
        assert dsp._compute_output_id(out["spec_id"], out["spec_version"], out["spec_digest"],
                                      out["source"]["id"], out["source"]["digest"]) == oid
        assert out["status"] == info["status"]
        assert out["issues"] == info["issues"]
        assert (out["status"] == "compliant") == (out["issues"] == [])
    assert sorted(EXAMPLES["compliant_specs"]) == sorted(s for s in SPEC_IDS
                                                          if EXAMPLES["outputs"][s]["status"] == "compliant")
    assert sorted(EXAMPLES["violated_specs"]) == sorted(s for s in SPEC_IDS
                                                         if EXAMPLES["outputs"][s]["status"] == "violated")
    assert len(EXAMPLES["compliant_specs"]) == 4 and len(EXAMPLES["violated_specs"]) == 5
    assert sorted(_tree(FX_ROOT)) == FIXTURE_TREE
    # error codes registered once with exits
    for code, exit_code in DSP_CODES.items():
        assert code in ALL_CODES, code
        assert ALL_CODES[code]["exit"] == exit_code and ALL_CODES[code]["severity"] == "error"
        assert ALL_CODES[code]["message"] and ALL_CODES[code]["fix"]
    code_names = [c["code"] for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]]
    assert len(code_names) == len(set(code_names))
    # docs: CLI section 99 + plan progress section 10
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 99." in cli_text and "nf delivery-spec" in cli_text and "nf-delivery-output/1" in cli_text
    assert "## 10." in plan_text and "V7-37" in plan_text and "S1" in plan_text and "S5" in plan_text
    assert "\r\n" not in cli_text and "\r\n" not in plan_text


# --------------------------------------------------------------------------- T02 add / update / list / show
def test_02_add_update_list_show_multi_specs_and_write_gates(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    lst = _list(root)
    assert lst["counts"] == {"specs": 9, "versions": 9, "sources": 1, "invalid": 0}
    assert lst["list_digest"] == EXAMPLES["list_digest"]
    assert sorted(s["id"] for s in lst["specs"]) == SPEC_IDS
    assert all(s["latest"] for s in lst["specs"])
    sh = _show(root, "ds_card_standard")
    assert sh["version"] == 1 and sh["is_latest"] is True and sh["versions"] == [1]
    assert sh["spec"]["spec_digest"] == EXAMPLES["spec_digests"]["ds_card_standard"]
    # add without --confirm: zero write
    new_spec = _draft("ds_card_square", "卡片方图新增规格 1080x1080")
    draft_file = tmp_path / "new_spec.json"
    _writej(draft_file, new_spec)
    before = _tree(root)
    _err(_cli(root, "add", str(draft_file)), "NF-DSP-004")
    assert _tree(root) == before
    # add with --confirm writes canonical LF + computed spec_digest/version default 1
    res = _ok(_cli(root, "add", str(draft_file), "--confirm"), "nf-delivery-spec-write-result/1")
    assert res["action"] == "add" and res["id"] == "ds_card_square" and res["version"] == 1
    assert res["previous_version"] is None and res["path"] == "delivery-specs/ds_card_square.v1.json"
    raw = (root / res["path"]).read_bytes()
    assert raw == canonical_bytes(res["spec"]) + b"\n" and b"\r\n" not in raw
    assert res["spec_digest"] == digest({k: v for k, v in res["spec"].items() if k != "spec_digest"})
    assert res["spec"]["version"] == 1 and "spec_digest" in res["spec"]
    lst2 = _list(root)
    assert lst2["counts"]["specs"] == 10 and lst2["counts"]["versions"] == 10
    assert any(s["id"] == "ds_card_square" and s["latest"] and s["version"] == 1 for s in lst2["specs"])
    assert len(EXAMPLES["spec_ids_by_form"]["card"]) + 1 == sum(
        1 for s in lst2["specs"] if s["form"] == "card" and s["latest"])
    # duplicate id rejected (007) zero write
    before = _tree(root)
    _err(_cli(root, "add", str(draft_file), "--confirm"), "NF-DSP-007")
    assert _tree(root) == before
    # add via stdin (dash) with a draft that carries explicit version + correct digest
    stdin_spec = _draft("ds_card_stdin", "stdin 草稿卡片规格", version=3)
    stdin_spec["spec_digest"] = digest({k: v for k, v in stdin_spec.items() if k != "spec_digest"})
    res_stdin = run_cli("--json", "delivery-spec", "--root", str(root), "add", "-", "--confirm",
                        stdin=json.dumps(stdin_spec, ensure_ascii=False).encode("utf-8"))
    ok_stdin = _ok(res_stdin, "nf-delivery-spec-write-result/1")
    assert ok_stdin["version"] == 3 and ok_stdin["spec_digest"] == stdin_spec["spec_digest"]
    assert _show(root, "ds_card_stdin")["version"] == 3
    # update ds_card_short -> v2; old v1 file, old output bytes untouched
    old_v1 = _specf(root, "ds_card_short", 1).read_bytes()
    old_out = _outf(root, OUT_BY_SPEC["ds_card_short"]).read_bytes()
    upd = {"schema": "nf-delivery-spec/1", "id": "ds_card_short",
           "name": "卡片短文案规格（200 字符上限，v2）", "form": "card",
           "rules": [
               _rule("req_title", "required_field", field="title", message="必含非空标题字段 title"),
               _rule("max_chars_text", "max_chars", field="text", limit=200, message="正文不超过 200 字符"),
               _rule("card_size", "card_size", width=1080, height=1080, message="卡片尺寸必须为 1080x1080"),
           ]}
    upd_file = tmp_path / "upd_short.json"
    _writej(upd_file, upd)
    before = _tree(root)
    _err(_cli(root, "update", "ds_card_short", str(upd_file)), "NF-DSP-004")
    assert _tree(root) == before
    ures = _ok(_cli(root, "update", "ds_card_short", str(upd_file), "--confirm"), "nf-delivery-spec-write-result/1")
    assert ures["action"] == "update" and ures["previous_version"] == 1 and ures["version"] == 2
    assert ures["path"] == "delivery-specs/ds_card_short.v2.json"
    assert _specf(root, "ds_card_short", 1).read_bytes() == old_v1
    assert _outf(root, OUT_BY_SPEC["ds_card_short"]).read_bytes() == old_out
    sh2 = _show(root, "ds_card_short")
    assert sh2["version"] == 2 and sh2["latest_version"] == 2 and sh2["is_latest"] is True and sh2["versions"] == [1, 2]
    lims = {r["rule_id"]: r.get("limit") for r in sh2["spec"]["rules"]}
    assert lims["max_chars_text"] == 200
    sh1 = _show(root, "ds_card_short", "--version", "1")
    assert sh1["version"] == 1 and sh1["is_latest"] is False and sh1["latest_version"] == 2
    assert sh1["spec"]["spec_digest"] == EXAMPLES["spec_digests"]["ds_card_short"]
    assert {r["rule_id"]: r.get("limit") for r in sh1["spec"]["rules"]}["max_chars_text"] == 120
    lst3 = _list(root)
    short_rows = [s for s in lst3["specs"] if s["id"] == "ds_card_short"]
    assert [(s["version"], s["latest"]) for s in short_rows] == [(1, False), (2, True)]
    # update draft id mismatch -> 001 zero write; update unknown spec with valid draft -> 002
    before = _tree(root)
    mismatch = dict(upd, id="ds_other")
    mm_file = tmp_path / "upd_mismatch.json"
    _writej(mm_file, mismatch)
    _err(_cli(root, "update", "ds_card_short", str(mm_file), "--confirm"), "NF-DSP-001")
    assert _tree(root) == before
    _err(_cli(root, "update", "ds_nope", str(upd_file), "--confirm"), "NF-DSP-002")
    assert _tree(root) == before
    # duplicate add of existing id whose versions > 1 -> 007
    _err(_cli(root, "add", str(upd_file), "--confirm"), "NF-DSP-007")


# --------------------------------------------------------------------------- T03 invalid rules rejection
def test_03_invalid_rules_duplicates_missing_fields_rejected_zero_write(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    base = {"schema": "nf-delivery-spec/1", "id": "ds_bad_tmp", "name": "坏规格", "version": 1, "form": "card",
            "rules": [
                _rule("req_title", "required_field", field="title", message="必含标题"),
                _rule("max_chars_text", "max_chars", field="text", limit=120, message="正文不超过 120 字符"),
                _rule("card_size", "card_size", width=1080, height=1080, message="卡片 1080x1080"),
            ]}

    def mut(fn):
        def apply():
            d = copy.deepcopy(base)
            fn(d)
            return d
        return apply

    def set_rule(i, **kw):
        def f(d):
            d["rules"][i].update(kw)
        return f

    def drop_rule(i, key):
        def f(d):
            d["rules"][i].pop(key, None)
        return f

    cases = [
        ("unknown-kind", mut(lambda d: d["rules"][0].update(kind="video_max"))),
        ("missing-kind", mut(drop_rule(0, "kind"))),
        ("missing-message", mut(drop_rule(0, "message"))),
        ("empty-message", mut(set_rule(0, message=""))),
        ("message-not-str", mut(set_rule(0, message=3))),
        ("missing-field-length", mut(drop_rule(1, "field"))),
        ("missing-field-required", mut(drop_rule(0, "field"))),
        ("limit-str", mut(set_rule(1, limit="120"))),
        ("limit-zero", mut(set_rule(1, limit=0))),
        ("limit-bool", mut(set_rule(1, limit=True))),
        ("duplicate-rule-id", mut(set_rule(1, rule_id="req_title"))),
        ("rule-extra-key", mut(set_rule(1, extra=1))),
        ("missing-rule-id", mut(drop_rule(2, "rule_id"))),
        ("bad-rule-id", mut(set_rule(0, rule_id="Bad-ID"))),
        ("bad-field-name", mut(set_rule(1, field="正文"))),
        ("card-size-on-qa", mut(lambda d: d.update(form="qa"))),
        ("card-size-missing-height", mut(drop_rule(2, "height"))),
        ("card-size-zero", mut(set_rule(2, width=0))),
        ("card-size-too-big", mut(set_rule(2, height=20001))),
        ("rules-empty", mut(lambda d: d.update(rules=[]))),
        ("rules-missing", mut(lambda d: d.pop("rules"))),
        ("schema-missing", mut(lambda d: d.pop("schema"))),
        ("schema-wrong", mut(lambda d: d.update(schema="nf-delivery-spec/2"))),
        ("name-missing", mut(lambda d: d.pop("name"))),
        ("name-empty", mut(lambda d: d.update(name="  "))),
        ("form-invalid", mut(lambda d: d.update(form="video"))),
        ("id-invalid", mut(lambda d: d.update(id="bad_id"))),
        ("extra-top-key", mut(lambda d: d.update(extra="x"))),
        ("digest-mismatch", mut(lambda d: d.update(spec_digest="0" * 64))),
        ("version-zero", mut(lambda d: d.update(version=0))),
        ("version-str", mut(lambda d: d.update(version="1"))),
        ("rules-not-list", mut(lambda d: d.update(rules={"a": 1}))),
        ("rule-not-object", mut(lambda d: d.update(rules=["max_chars"]))),
    ]
    before = _tree(root)
    df = tmp_path / "bad_draft.json"
    for label, builder in cases:
        d = builder()
        _writej(df, d)
        res = _cli(root, "add", str(df), "--confirm")
        env = res.envelope()
        assert env["ok"] is False and env["error"]["code"] == "NF-DSP-001", (label, env, res.stderr[:800])
        assert res.returncode == 1 and env["error"].get("path"), (label, res.returncode, env)
        assert _tree(root) == before, label
    assert not _specf(root, "ds_bad_tmp").exists()
    # module-level validation agrees (no CLI dependency)
    for label, builder in cases[:8]:
        with pytest.raises(Exception):
            dsp._validate_spec_doc(builder(), "draft", input_mode=True)
    # valid max_chars/min_chars/max_words/max_lines all accepted when well-formed
    good = _draft("ds_rules_good", "全规则卡片规格", "card", rules=[
        _rule("req_title", "required_field", field="title", message="必含标题"),
        _rule("max_chars_text", "max_chars", field="text", limit=300, message="最多 300 字符"),
        _rule("min_chars_text", "min_chars", field="text", limit=1, message="至少 1 字符"),
        _rule("max_words_text", "max_words", field="text", limit=40, message="最多 40 词"),
        _rule("max_lines_text", "max_lines", field="text", limit=10, message="最多 10 行"),
        _rule("card_size", "card_size", width=1080, height=1080, message="1080x1080"),
    ])
    _writej(df, good)
    gres = _ok(_cli(root, "add", str(df), "--confirm"), "nf-delivery-spec-write-result/1")
    assert gres["spec"]["id"] == "ds_rules_good" and len(gres["spec"]["rules"]) == 6


# --------------------------------------------------------------------------- T04 same source multiple outputs
def test_04_same_source_generates_independent_output_per_spec(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    # fixture: 9 outputs, one per spec, all distinct files, all same real source digest
    oq = _outputs(root, SRC)
    assert oq["counts"] == EXAMPLES["outputs_counts"]
    assert [e["output_id"] for e in oq["outputs"]] == EXAMPLES["output_order"]
    assert len({e["output_id"] for e in oq["outputs"]}) == 9
    assert {e["spec_id"] for e in oq["outputs"]} == set(SPEC_IDS)
    assert len({e["output_digest"] for e in oq["outputs"]}) == 9
    for form in ("card", "qa", "long"):
        assert sum(1 for e in oq["outputs"] if e["form"] == form) == len(EXAMPLES["spec_ids_by_form"][form]) >= 2
    for e in oq["outputs"]:
        assert e["source_id"] == SRC and e["path"] == "delivery-spec-outputs/" + e["output_id"] + ".json"
        assert e["state"] == "current" and e["stale"] is False and e["stale_reasons"] == []
        out = _load(root / e["path"])
        assert out["source"] == {"id": SRC, "digest": EXAMPLES["source_digest"]}
        assert out["spec_id"] == e["spec_id"] and out["form"] == e["form"]
    # generate on existing pair -> idempotent, byte identical, zero new files
    before = _tree(root)
    g = _ok(_cli(root, "generate", "ds_card_standard", SRC, "--confirm"), "nf-delivery-generate-result/1")
    assert g["idempotent"] is True and g["written"] is False
    assert g["output_id"] == OUT_BY_SPEC["ds_card_standard"]
    assert g["output"]["output_digest"] == EXAMPLES["outputs"]["ds_card_standard"]["output_digest"]
    assert _tree(root) == before
    # add a new card spec and generate it: new output file only, all 9 prior output bytes untouched
    new_spec = _draft("ds_card_new_target", "新增卡片规格（同源再出一份）")
    nf = tmp_path / "new_target.json"
    _writej(nf, new_spec)
    _ok(_cli(root, "add", str(nf), "--confirm"), "nf-delivery-spec-write-result/1")
    prior_outputs = {p.name: p.read_bytes() for p in sorted((root / "delivery-spec-outputs").glob("*.json"))}
    assert len(prior_outputs) == 9
    g2 = _ok(_cli(root, "generate", "ds_card_new_target", SRC, "--confirm"), "nf-delivery-generate-result/1")
    assert g2["idempotent"] is False and g2["written"] is True
    assert g2["output_id"] not in OUT_BY_SPEC.values()
    assert g2["output"]["status"] == "compliant" and g2["output"]["issues"] == []
    assert g2["output"]["spec_id"] == "ds_card_new_target" and g2["output"]["spec_version"] == 1
    assert g2["output"]["source"] == {"id": SRC, "digest": EXAMPLES["source_digest"]}
    for name, data in prior_outputs.items():
        assert (root / "delivery-spec-outputs" / name).read_bytes() == data
    assert len(list((root / "delivery-spec-outputs").glob("*.json"))) == 10
    oq2 = _outputs(root, SRC)
    assert oq2["counts"]["outputs"] == 10 and oq2["counts"]["specs"] == 10
    assert oq2["counts"]["current"] == 10 and oq2["counts"]["stale"] == 0
    assert g2["output_id"] in {e["output_id"] for e in oq2["outputs"]}
    # idempotent again for the new pair
    before = _tree(root)
    g3 = _ok(_cli(root, "generate", "ds_card_new_target", SRC, "--confirm"), "nf-delivery-generate-result/1")
    assert g3["idempotent"] is True and g3["written"] is False and _tree(root) == before


# --------------------------------------------------------------------------- T05 source refs resolve
def test_05_output_source_refs_resolve_to_real_source_fields(tmp_path: Path) -> None:
    raw = _srcf(FX_ROOT).read_bytes()
    src = json.loads(raw.decode("utf-8"))
    assert sha256_hex(raw) == EXAMPLES["source_file_sha256"]
    for sid in SPEC_IDS:
        out = _load(_outf(FX_ROOT, OUT_BY_SPEC[sid]))
        form = out["form"]
        content = out["content"]
        refs = out["source_refs"]
        expected_order = [f for f in O_FIELDS[form] if f in content]
        assert [r["field"] for r in refs] == expected_order, (sid, refs)
        assert set(content) == set(expected_order)
        for r in refs:
            assert set(r) == {"field", "path", "pointer", "digest", "value"}
            assert r["path"] == SRC_REL
            assert (FX_ROOT / r["path"]).read_bytes() == raw
            assert sha256_hex((FX_ROOT / r["path"]).read_bytes()) == r["digest"] == EXAMPLES["source_file_sha256"]
            assert r["digest"] != out["source"]["digest"]  # raw-byte sha256 vs canonical source_digest
            val = _ptr(src, r["pointer"])
            assert val == r["value"] == content[r["field"]], (sid, r)
            if r["field"] in ("width", "height"):
                assert r["pointer"] == "/" + r["field"] and val == 1080
            else:
                assert r["pointer"] == "/fields/" + r["field"] and val == src["fields"][r["field"]]
        if form == "card":
            assert content["width"] == src["width"] == 1080 and content["height"] == src["height"] == 1080
        if form == "qa":
            assert set(content) == {"question", "answer"}
            assert content["question"] == src["fields"]["question"] and content["answer"] == src["fields"]["answer"]
        if form == "long":
            assert set(content) == {"title", "text"}
            assert content["title"] == src["fields"]["title"] and content["text"] == src["fields"]["text"]


# --------------------------------------------------------------------------- T06 compliant case / clean verify
def test_06_compliant_outputs_check_and_clean_verify(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    for sid in EXAMPLES["compliant_specs"]:
        oid = OUT_BY_SPEC[sid]
        out = _load(_outf(root, oid))
        assert out["status"] == "compliant" and out["issues"] == []
        cres = _check_ok(root, oid)
        assert cres["mode"] == "stored" and cres["output_id"] == oid and cres["state"] == "current"
        assert cres["stale"] is False and cres["stale_reasons"] == []
        assert cres["compliant"] is True and cres["status"] == "compliant" and cres["issues"] == []
        assert cres["output"] == out
        assert cres["spec"] == {"id": sid, "version": 1, "digest": out["spec_digest"]}
        assert cres["source"] == {"id": SRC, "digest": EXAMPLES["source_digest"]}
        assert digest({k: v for k, v in cres.items() if k != "check_digest"}) == cres["check_digest"]
        # live preview without writing: same output as the stored current one
        live = _check_ok(root, sid, SRC)
        assert live["mode"] == "live" and live["compliant"] is True and live["issues"] == []
        assert live["output"] == out and live["output_id"] == oid
    assert _check_ok(root, OUT_BY_SPEC["ds_card_standard"])["check_digest"] == EXAMPLES["check_digest_compliant"]
    vr = _verify(root)
    assert vr["verified"] is True and vr["scope"] == {"kind": "all", "output_id": None}
    assert vr["counts"] == EXAMPLES["verify_counts"]
    assert vr["verify_digest"] == EXAMPLES["verify_digest"]
    assert vr["stale_outputs"] == []
    assert len(vr["items"]) == 1 + 9 + 9
    assert all(i["state"] == "current" for i in vr["items"])
    oq = _outputs(root, SRC)
    assert oq["outputs_digest"] == EXAMPLES["outputs_digest"] and oq["counts"] == EXAMPLES["outputs_counts"]
    # violated fixture outputs are honest: never compliant, issues non-empty
    for sid in EXAMPLES["violated_specs"]:
        e = next(x for x in oq["outputs"] if x["spec_id"] == sid)
        assert e["status"] == "violated" and e["compliant"] is False and len(e["issues"]) >= 1
    assert _tree(root) == before
    _verify(root, OUT_BY_SPEC["ds_card_standard"])
    assert _tree(root) == before


# --------------------------------------------------------------------------- T07 char / word violations
def test_07_char_and_word_limit_violations_are_localized(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    expected = {
        "ds_card_short": ("max_chars_text", "/content/text", 129, 120),
        "ds_card_terse": ("max_words_text", "/content/text", 12, 10),
        "ds_qa_brief": ("max_chars_answer", "/content/answer", 72, 60),
        "ds_long_tight": ("max_chars_text", "/content/text", 129, 100),
    }
    for sid, (rid, path, actual, limit) in expected.items():
        oid = OUT_BY_SPEC[sid]
        out = _load(_outf(root, oid))
        assert out["status"] == "violated" and len(out["issues"]) == 1
        it = out["issues"][0]
        assert it["rule_id"] == rid and it["path"] == path and it["actual"] == actual and it["limit"] == limit
        assert it["message"]
        field = path.rsplit("/", 1)[1]
        assert field in out["content"]
        val = out["content"][field]
        if rid.startswith("max_chars"):
            assert len(val) == actual and actual > limit
        else:
            assert len(val.split()) == actual and actual > limit
        # check -> NF-DSP-005 exit1 with localized result (never a silent pass)
        cres = _check_bad(root, "NF-DSP-005", oid)
        assert cres["mode"] == "stored" and cres["state"] == "current" and cres["stale"] is False
        assert cres["compliant"] is False and cres["status"] == "violated"
        assert cres["issues"] == out["issues"]
        assert cres["output"]["output_digest"] == out["output_digest"]
        # outputs query exposes the same locator
        e = next(x for x in _outputs(root, SRC)["outputs"] if x["output_id"] == oid)
        assert e["status"] == "violated" and e["compliant"] is False and e["issues"] == out["issues"]
        assert e["state"] == "current"
    # live preview for a violated spec/source also 005 with the same locator
    live = _check_bad(root, "NF-DSP-005", "ds_card_short", SRC)
    assert live["mode"] == "live" and live["issues"][0]["actual"] == 129 and live["issues"][0]["limit"] == 120
    # generating a violated output is an honest success: writes status=violated, not compliant
    before = _tree(root)
    g = _ok(_cli(root, "generate", "ds_card_terse", SRC, "--confirm"), "nf-delivery-generate-result/1")
    assert g["idempotent"] is True and g["output"]["status"] == "violated" and g["output"]["issues"]
    assert _tree(root) == before
    # add a max_lines spec -> violation actual=4 limit=1 path=/content/text
    ml = _draft("ds_card_oneline", "卡片单行规格", "card", rules=[
        _rule("req_title", "required_field", field="title", message="必含非空标题字段 title"),
        _rule("max_lines_text", "max_lines", field="text", limit=1, message="正文不超过 1 行"),
        _rule("card_size", "card_size", width=1080, height=1080, message="卡片尺寸必须为 1080x1080"),
    ])
    mf = tmp_path / "oneline.json"
    _writej(mf, ml)
    _ok(_cli(root, "add", str(mf), "--confirm"), "nf-delivery-spec-write-result/1")
    g2 = _ok(_cli(root, "generate", "ds_card_oneline", SRC, "--confirm"), "nf-delivery-generate-result/1")
    assert g2["output"]["status"] == "violated"
    assert g2["output"]["issues"] == [{"rule_id": "max_lines_text", "path": "/content/text", "actual": 4, "limit": 1,
                                       "message": "正文不超过 1 行"}]
    c2 = _check_bad(root, "NF-DSP-005", g2["output_id"])
    assert c2["issues"][0]["actual"] == 4 and c2["issues"][0]["limit"] == 1


# --------------------------------------------------------------------------- T08 missing required field
def test_08_missing_required_field_points_at_missing_field(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    src = _load(_srcf(root))
    min_src = _new_source(src, "dsrc_launch_min", title="无标题源稿")
    min_src["fields"].pop("title")
    _resign_source(min_src)
    assert "title" not in min_src["fields"]
    _write_canon(root / "delivery-sources" / "dsrc_launch_min.json", min_src)
    # live preview: required title is missing -> 005, path=/content/title, actual null, limit present
    live = _check_bad(root, "NF-DSP-005", "ds_card_standard", "dsrc_launch_min")
    assert live["mode"] == "live"
    assert live["issues"] == [{"rule_id": "req_title", "path": "/content/title", "actual": None, "limit": "present",
                               "message": "必含非空标题字段 title"}]
    assert "title" not in live["output"]["content"]
    assert all(r["field"] != "title" for r in live["output"]["source_refs"])
    assert _ptr_ok(live["output"]["content"], "/content/title") is False
    # generate still succeeds and records violated with output_digest
    g = _ok(_cli(root, "generate", "ds_card_standard", "dsrc_launch_min", "--confirm"),
            "nf-delivery-generate-result/1")
    out = g["output"]
    assert g["written"] is True and out["status"] == "violated"
    assert out["issues"] == live["issues"]
    assert out["output_digest"] and out["source"] == {"id": "dsrc_launch_min", "digest": min_src["source_digest"]}
    assert "title" not in out["content"] and [r["field"] for r in out["source_refs"]] == ["text", "width", "height"]
    stored = _load(root / g["path"])
    assert stored == out
    # stored check and source query carry the same missing-field locator
    c = _check_bad(root, "NF-DSP-005", g["output_id"])
    assert c["issues"][0]["path"] == "/content/title" and c["issues"][0]["actual"] is None
    oq = _outputs(root, "dsrc_launch_min")
    assert oq["counts"]["outputs"] == 1 and oq["counts"]["violated"] == 1 and oq["counts"]["stale"] == 0
    assert oq["outputs"][0]["issues"] == out["issues"] and oq["outputs"][0]["compliant"] is False
    # original source outputs unaffected; new violated output counted in full verify
    vr = _verify(root)
    assert vr["verified"] is True and vr["counts"]["stale"] == 0
    assert vr["counts"]["outputs"] == 10 and vr["counts"]["violated"] == 6 and vr["counts"]["compliant"] == 4
    assert oq["source"]["state"] == "current"
    # all-title-required specs reject missing title; title is not fabricated
    assert all(it["path"].startswith("/content/") for it in out["issues"])


# --------------------------------------------------------------------------- T09 card_size locator
def test_09_card_size_violations_are_localized_per_dimension(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    # fixture: portrait spec 1080x1350 vs source 1080x1080 -> height only
    oid = OUT_BY_SPEC["ds_card_portrait"]
    out = _load(_outf(root, oid))
    assert out["status"] == "violated" and len(out["issues"]) == 1
    it = out["issues"][0]
    assert it["rule_id"] == "card_size" and it["path"] == "/content/height"
    assert it["actual"] == 1080 and it["limit"] == 1350 and it["message"] == "卡片尺寸必须为 1080x1350"
    assert out["content"]["width"] == 1080 and out["content"]["height"] == 1080
    c = _check_bad(root, "NF-DSP-005", oid)
    assert c["issues"] == out["issues"] and c["compliant"] is False
    # both dimensions mismatched -> two issues, width then height
    sq = _draft("ds_card_square900", "卡片 900x900 规格", "card", rules=[
        _rule("req_title", "required_field", field="title", message="必含非空标题字段 title"),
        _rule("card_size", "card_size", width=900, height=900, message="卡片尺寸必须为 900x900"),
    ])
    sqf = tmp_path / "sq.json"
    _writej(sqf, sq)
    _ok(_cli(root, "add", str(sqf), "--confirm"), "nf-delivery-spec-write-result/1")
    g = _ok(_cli(root, "generate", "ds_card_square900", SRC, "--confirm"), "nf-delivery-generate-result/1")
    issues = g["output"]["issues"]
    assert g["output"]["status"] == "violated" and len(issues) == 2
    assert [(i["rule_id"], i["path"], i["actual"], i["limit"]) for i in issues] == [
        ("card_size", "/content/width", 1080, 900), ("card_size", "/content/height", 1080, 900)]
    assert issues[0]["message"] == issues[1]["message"] == "卡片尺寸必须为 900x900"
    live = _check_bad(root, "NF-DSP-005", "ds_card_square900", SRC)
    assert live["output"]["issues"] == issues
    # width-only mismatch -> only /content/width
    nar = _draft("ds_card_narrow", "卡片 900x1080 规格", "card", rules=[
        _rule("req_title", "required_field", field="title", message="必含非空标题字段 title"),
        _rule("card_size", "card_size", width=900, height=1080, message="卡片尺寸必须为 900x1080"),
    ])
    narf = tmp_path / "nar.json"
    _writej(narf, nar)
    _ok(_cli(root, "add", str(narf), "--confirm"), "nf-delivery-spec-write-result/1")
    g2 = _ok(_cli(root, "generate", "ds_card_narrow", SRC, "--confirm"), "nf-delivery-generate-result/1")
    assert [(i["rule_id"], i["path"], i["actual"], i["limit"]) for i in g2["output"]["issues"]] == [
        ("card_size", "/content/width", 1080, 900)]
    # matching card size passes (standard already compliant); card_size rule on non-card rejected in T03
    assert _load(_outf(root, OUT_BY_SPEC["ds_card_standard"]))["status"] == "compliant"


# --------------------------------------------------------------------------- T10 source query
def test_10_outputs_query_groups_all_outputs_and_specs_by_source(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    oq = _outputs(root, SRC)
    assert oq["source_id"] == SRC and oq["source"]["id"] == SRC
    assert oq["source"]["source_digest"] == EXAMPLES["source_digest"]
    assert oq["source"]["raw_digest"] == EXAMPLES["source_file_sha256"]
    assert oq["source"]["state"] == "current" and oq["source"]["path"] == SRC_REL
    assert oq["counts"] == EXAMPLES["outputs_counts"]
    assert len(oq["outputs"]) == 9 and len(oq["specs"]) == 9
    assert oq["outputs_digest"] == EXAMPLES["outputs_digest"]
    assert all(s["is_latest"] and s["resolved"] and s["latest_version"] == 1 for s in oq["specs"])
    assert {s["spec_id"] for s in oq["specs"]} == set(SPEC_IDS)
    all_ids = [oid for s in oq["specs"] for oid in s["output_ids"]]
    assert sorted(all_ids) == sorted(OUT_BY_SPEC.values())
    assert all(oid in all_ids for oid in OUT_BY_SPEC.values())
    for s in oq["specs"]:
        assert s["output_ids"] == [OUT_BY_SPEC[s["spec_id"]]] and s["spec_digest"] == EXAMPLES["spec_digests"][s["spec_id"]]
        assert s["name"] == _load(_specf(root, s["spec_id"]))["name"] and s["form"] == _load(_specf(root, s["spec_id"]))["form"]
    for e in oq["outputs"]:
        assert e["status"] == EXAMPLES["outputs"][e["spec_id"]]["status"]
        assert e["issues"] == EXAMPLES["outputs"][e["spec_id"]]["issues"]
        assert e["compliant"] == (e["status"] == "compliant")
    # no-arg outputs lists all sources (fixture has one source)
    allq = _outputs(root)
    assert allq["source_id"] is None and allq["source"] is None
    assert allq["counts"] == EXAMPLES["outputs_counts"]
    assert [e["output_id"] for e in allq["outputs"]] == EXAMPLES["output_order"]
    assert allq["outputs_digest"] != EXAMPLES["outputs_digest"]  # source_id=null vs dsrc_launch in digest body
    assert all(e["source_id"] == SRC for e in allq["outputs"])
    # read-only commands never write (checked before any test-side fixtures are added)
    _err(_cli(root, "outputs", "dsrc_nope"), "NF-DSP-002")
    _err(_cli(root, "outputs", "not a source"), "NF-DSP-001")
    assert _tree(root) == before
    # source with no outputs
    empty_src = _new_source(_load(_srcf(root)), "dsrc_empty")
    _write_canon(root / "delivery-sources" / "dsrc_empty.json", empty_src)
    eq = _outputs(root, "dsrc_empty")
    assert eq["outputs"] == [] and eq["specs"] == [] and eq["counts"]["outputs"] == 0
    assert eq["source"]["state"] == "current" and eq["source"]["id"] == "dsrc_empty"
    # adding a spec with no output does not appear in source spec list
    nf = tmp_path / "new_no_output.json"
    _writej(nf, _draft("ds_card_noout", "未生成规格"))
    _ok(_cli(root, "add", str(nf), "--confirm"), "nf-delivery-spec-write-result/1")
    oq2 = _outputs(root, SRC)
    assert oq2["counts"]["specs"] == 9 and "ds_card_noout" not in {s["spec_id"] for s in oq2["specs"]}


# --------------------------------------------------------------------------- T11 update keeps old spec/output, stale + regenerate
def test_11_update_preserves_old_spec_and_outputs_then_regenerates_new(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    old_ids = set(OUT_BY_SPEC.values())
    old_out_id = OUT_BY_SPEC["ds_card_short"]
    before = _tree(root)
    # add a brand new spec: only adds its spec file, nothing else changes
    nf = tmp_path / "new_spec.json"
    _writej(nf, _draft("ds_card_extra", "新增规格（不改旧产物）"))
    a = _ok(_cli(root, "add", str(nf), "--confirm"), "nf-delivery-spec-write-result/1")
    after_add = _tree(root)
    assert set(after_add) - set(before) == {a["path"]}
    assert all(after_add[k] == v for k, v in before.items())
    # update ds_card_short -> v2: only adds v2 spec file; old outputs & v1 bytes identical
    upd = {"schema": "nf-delivery-spec/1", "id": "ds_card_short", "name": "卡片短文案规格 v2（200 字符）",
           "form": "card", "rules": [
               _rule("req_title", "required_field", field="title", message="必含非空标题字段 title"),
               _rule("max_chars_text", "max_chars", field="text", limit=200, message="正文不超过 200 字符"),
               _rule("card_size", "card_size", width=1080, height=1080, message="卡片尺寸必须为 1080x1080"),
           ]}
    uf = tmp_path / "upd.json"
    _writej(uf, upd)
    u = _ok(_cli(root, "update", "ds_card_short", str(uf), "--confirm"), "nf-delivery-spec-write-result/1")
    after_upd = _tree(root)
    assert set(after_upd) - set(after_add) == {u["path"]}
    assert u["path"] == "delivery-specs/ds_card_short.v2.json"
    assert all(after_upd[k] == v for k, v in after_add.items())
    assert len([n for n in after_upd if n.startswith("delivery-specs/ds_card_short.")]) == 2
    # list/show: v1 preserved, v2 latest
    sh2 = _show(root, "ds_card_short")
    assert sh2["version"] == 2 and sh2["versions"] == [1, 2] and sh2["is_latest"] is True
    sh1 = _show(root, "ds_card_short", "--version", "1")
    assert sh1["version"] == 1 and sh1["is_latest"] is False and sh1["spec"]["spec_digest"] == EXAMPLES["spec_digests"]["ds_card_short"]
    assert sh1["spec"]["rules"] == _load(_specf(root, "ds_card_short", 1))["rules"]
    lst = _list(root)
    assert lst["counts"] == {"specs": 10, "versions": 11, "sources": 1, "invalid": 0}
    row = {s["version"]: s for s in lst["specs"] if s["id"] == "ds_card_short"}
    assert row[1]["latest"] is False and row[2]["latest"] is True
    # old output is stale with localized reason, still listed, bytes unchanged, never compliant=true
    oq = _outputs(root, SRC)
    e_old = next(x for x in oq["outputs"] if x["output_id"] == old_out_id)
    assert e_old["state"] == "stale" and e_old["stale"] is True and e_old["stale_reasons"] == ["spec_superseded"]
    assert e_old["compliant"] is False and e_old["status"] == "violated"
    assert e_old["spec_version"] == 1 and e_old["spec_digest"] == EXAMPLES["spec_digests"]["ds_card_short"]
    assert oq["counts"]["outputs"] == 9 and oq["counts"]["stale"] == 1 and oq["counts"]["current"] == 8
    s_old = next(s for s in oq["specs"] if s["spec_id"] == "ds_card_short")
    assert s_old["spec_version"] == 1 and s_old["is_latest"] is False and s_old["latest_version"] == 2 and s_old["resolved"] is True
    assert _outf(root, old_out_id).read_bytes() == after_upd["delivery-spec-outputs/" + old_out_id + ".json"]
    # check old -> 006 stale result; verify old -> 006; verify full counts stale but intact
    c_old = _check_bad(root, "NF-DSP-006", old_out_id)
    assert c_old["state"] == "stale" and c_old["stale"] is True and c_old["stale_reasons"] == ["spec_superseded"]
    assert c_old["compliant"] is False and c_old["status"] == "stale" and c_old["output"]["id"] == old_out_id
    assert c_old["output"]["issues"] == EXAMPLES["outputs"]["ds_card_short"]["issues"]
    v_old = _err(_cli(root, "verify", old_out_id), "NF-DSP-006")["result"]
    _schema("nf-delivery-spec-verify/1", v_old)
    assert v_old["verified"] is False and v_old["stale_outputs"] == [old_out_id] and v_old["counts"]["stale"] == 1
    vr = _verify(root)
    assert vr["verified"] is True and vr["counts"]["outputs"] == 9 and vr["counts"]["stale"] == 1
    assert vr["stale_outputs"] == [old_out_id]
    sup = [i for i in vr["items"] if i["kind"] == "spec" and i["id"] == "ds_card_short"]
    assert {(i["version"], i["state"]) for i in sup} == {(1, "superseded"), (2, "current")}
    # generate for updated spec -> new independent output id, old file untouched, new compliant
    before_gen = _tree(root)
    g = _ok(_cli(root, "generate", "ds_card_short", SRC, "--confirm"), "nf-delivery-generate-result/1")
    new_id = g["output_id"]
    assert new_id not in old_ids and new_id != old_out_id and g["output"]["spec_version"] == 2
    assert g["output"]["spec_digest"] != EXAMPLES["spec_digests"]["ds_card_short"]
    assert g["output"]["status"] == "compliant" and g["output"]["issues"] == []
    after_gen = _tree(root)
    assert set(after_gen) - set(before_gen) == {g["path"]}
    assert all(after_gen[k] == v for k, v in before_gen.items())
    assert _outf(root, old_out_id).exists()
    oq2 = _outputs(root, SRC)
    assert oq2["counts"]["outputs"] == 10 and oq2["counts"]["stale"] == 1 and oq2["counts"]["current"] == 9
    assert oq2["counts"]["compliant"] == 5 and oq2["counts"]["violated"] == 5
    e_new = next(x for x in oq2["outputs"] if x["output_id"] == new_id)
    assert e_new["state"] == "current" and e_new["status"] == "compliant" and e_new["compliant"] is True
    s_specs = sorted((s["spec_version"], s["is_latest"]) for s in oq2["specs"] if s["spec_id"] == "ds_card_short")
    assert s_specs == [(1, False), (2, True)]
    assert _check_ok(root, new_id)["compliant"] is True
    vr2 = _verify(root)
    assert vr2["verified"] is True and vr2["counts"]["outputs"] == 10 and vr2["counts"]["stale"] == 1
    assert vr2["counts"]["compliant"] == 5 and vr2["counts"]["violated"] == 5


# --------------------------------------------------------------------------- T12 source change / delete / restore
def test_12_source_change_makes_outputs_stale_and_regenerate_keeps_old(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    old_src_raw = _srcf(root).read_bytes()
    old_outputs = {p.name: p.read_bytes() for p in sorted((root / "delivery-spec-outputs").glob("*.json"))}
    # legitimate source change: append text + re-sign source_digest
    src = _load(_srcf(root))
    src["fields"]["text"] = src["fields"]["text"] + " 新增一句补充说明。"
    _resign_source(src)
    assert src["source_digest"] != EXAMPLES["source_digest"]
    _write_canon(_srcf(root), src)
    assert len(src["fields"]["text"]) == 139
    oq = _outputs(root, SRC)
    assert oq["source"]["source_digest"] == src["source_digest"] and oq["source"]["state"] == "current"
    assert oq["counts"]["outputs"] == 9 and oq["counts"]["stale"] == 9 and oq["counts"]["current"] == 0
    for e in oq["outputs"]:
        assert e["state"] == "stale" and e["stale"] is True and e["stale_reasons"] == ["source_changed"]
        assert e["compliant"] is False and e["output_digest"] in {EXAMPLES["outputs"][s]["output_digest"] for s in SPEC_IDS}
    c = _check_bad(root, "NF-DSP-006", OUT_BY_SPEC["ds_card_standard"])
    assert c["state"] == "stale" and c["stale"] is True and c["stale_reasons"] == ["source_changed"]
    assert c["compliant"] is False and c["status"] == "stale"
    assert c["output"]["output_digest"] == EXAMPLES["outputs"]["ds_card_standard"]["output_digest"]
    vo = _err(_cli(root, "verify", OUT_BY_SPEC["ds_card_standard"]), "NF-DSP-006")["result"]
    assert vo["verified"] is False and vo["counts"]["stale"] == 1 and vo["stale_outputs"] == [OUT_BY_SPEC["ds_card_standard"]]
    vr = _verify(root)
    assert vr["verified"] is True and vr["counts"]["stale"] == 9 and vr["counts"]["outputs"] == 9
    # regenerate for ds_card_standard: new output id/file; old output bytes untouched and still stale
    g = _ok(_cli(root, "generate", "ds_card_standard", SRC, "--confirm"), "nf-delivery-generate-result/1")
    assert g["written"] is True and g["output_id"] != OUT_BY_SPEC["ds_card_standard"]
    assert g["output"]["source"]["digest"] == src["source_digest"]
    assert g["output"]["status"] == "compliant" and g["output"]["issues"] == []
    for name, data in old_outputs.items():
        assert (root / "delivery-spec-outputs" / name).read_bytes() == data
    oq2 = _outputs(root, SRC)
    assert oq2["counts"]["outputs"] == 10 and oq2["counts"]["stale"] == 9 and oq2["counts"]["current"] == 1
    assert any(e["output_id"] == g["output_id"] and e["state"] == "current" for e in oq2["outputs"])
    assert _verify(root)["counts"]["stale"] == 9
    # delete source: all outputs listed as stale(source_missing) with source.state=missing, not 002
    _srcf(root).unlink()
    oq3 = _outputs(root, SRC)
    assert oq3["source"]["state"] == "missing" and oq3["source"]["source_digest"] is None
    assert oq3["source"]["raw_digest"] is None and oq3["source"]["id"] == SRC
    assert oq3["counts"]["outputs"] == 10 and oq3["counts"]["stale"] == 10 and oq3["counts"]["current"] == 0
    for e in oq3["outputs"]:
        assert e["stale"] is True and e["stale_reasons"] == ["source_missing"] and e["compliant"] is False
    c3 = _check_bad(root, "NF-DSP-006", g["output_id"])
    assert c3["stale_reasons"] == ["source_missing"] and c3["state"] == "stale"
    vr3 = _verify(root)
    assert vr3["verified"] is True and vr3["counts"]["stale"] == 10 and vr3["counts"]["outputs"] == 10
    _err(_cli(root, "generate", "ds_card_standard", SRC, "--confirm"), "NF-DSP-002")
    # restore original source bytes: original 9 outputs become current again; the changed-source output is stale
    _srcf(root).write_bytes(old_src_raw)
    oq4 = _outputs(root, SRC)
    assert oq4["source"]["source_digest"] == EXAMPLES["source_digest"] and oq4["source"]["state"] == "current"
    assert oq4["counts"]["current"] == 9 and oq4["counts"]["stale"] == 1
    stale_now = [e for e in oq4["outputs"] if e["state"] == "stale"]
    assert [e["output_id"] for e in stale_now] == [g["output_id"]] and stale_now[0]["stale_reasons"] == ["source_changed"]
    assert _check_ok(root, OUT_BY_SPEC["ds_card_standard"])["compliant"] is True
    # regenerating for the original source is idempotent against the preserved original output
    gi = _ok(_cli(root, "generate", "ds_card_standard", SRC, "--confirm"), "nf-delivery-generate-result/1")
    assert gi["idempotent"] is True and gi["written"] is False and gi["output_id"] == OUT_BY_SPEC["ds_card_standard"]
    vr4 = _verify(root)
    assert vr4["verified"] is True and vr4["counts"]["outputs"] == 10 and vr4["counts"]["stale"] == 1


# --------------------------------------------------------------------------- T13 tamper fail-closed
def test_13_tamper_output_spec_source_fail_closed_while_list_shows_invalid(tmp_path: Path) -> None:
    root = _fresh(tmp_path)

    def tamper_verify_all(code: str = "NF-DSP-003"):
        before = _tree(root)
        _err(_cli(root, "verify"), code)
        assert _tree(root) == before

    # (a) output digest mismatch (no re-sign)
    out_id = OUT_BY_SPEC["ds_card_terse"]
    op = _outf(root, out_id)
    good_out = op.read_bytes()
    o = _load(op)
    o["output_digest"] = "0" * 64
    _write_canon(op, o)
    tamper_verify_all()
    _err(_cli(root, "check", out_id), "NF-DSP-003")
    _err(_cli(root, "outputs", SRC), "NF-DSP-003")
    op.write_bytes(good_out)
    # (b) forge violated output into compliant with self-consistent re-signed digest -> derived mismatch 003
    forged = _load(op)
    assert forged["status"] == "violated"
    forged["status"] = "compliant"
    forged["issues"] = []
    _resign_output(forged)
    _write_canon(op, forged)
    tamper_verify_all()
    _err(_cli(root, "check", out_id), "NF-DSP-003")
    _err(_cli(root, "outputs", SRC), "NF-DSP-003")
    # (c) forge by changing content + re-sign -> still caught because content != derived projection
    forged2 = _load(op)
    forged2["status"] = "violated"
    forged2["issues"] = [{"rule_id": "fake", "path": "/content/text", "actual": 1, "limit": 1, "message": "假"}]
    forged2["content"]["text"] = "伪造正文"
    _resign_output(forged2)
    _write_canon(op, forged2)
    tamper_verify_all()
    _err(_cli(root, "check", out_id), "NF-DSP-003")
    op.write_bytes(good_out)
    # (d) bad JSON output
    op.write_bytes(b"{bad json")
    tamper_verify_all()
    _err(_cli(root, "check", out_id), "NF-DSP-003")
    op.write_bytes(good_out)
    # (e) tamper spec rule without re-sign -> 003; list reports invalid without crashing
    sp = _specf(root, "ds_card_short", 1)
    good_spec = sp.read_bytes()
    sd = _load(sp)
    sd["rules"][1]["limit"] = 500
    _write_canon(sp, sd)
    tamper_verify_all()
    _err(_cli(root, "generate", "ds_card_short", SRC, "--confirm"), "NF-DSP-003")
    _err(_cli(root, "show", "ds_card_short"), "NF-DSP-003")
    _err(_cli(root, "outputs", SRC), "NF-DSP-003")
    before = _tree(root)
    lr = _list(root)
    assert _tree(root) == before
    assert any(i["path"] == "delivery-specs/ds_card_short.v1.json" and i["code"] == "NF-DSP-003" for i in lr["invalid"])
    assert all(s["id"] != "ds_card_short" for s in lr["specs"])
    sp.write_bytes(good_spec)
    # (f) re-sign changed rule in place (same file/version): spec digest now differs from pinned output -> stale
    sd = _load(sp)
    sd["rules"][1]["limit"] = 500
    _resign_spec(sd)
    _write_canon(sp, sd)
    e = next(x for x in _outputs(root, SRC)["outputs"] if x["output_id"] == OUT_BY_SPEC["ds_card_short"])
    assert e["state"] == "stale" and e["stale_reasons"] == ["spec_changed"] and e["compliant"] is False
    c = _check_bad(root, "NF-DSP-006", OUT_BY_SPEC["ds_card_short"])
    assert c["stale_reasons"] == ["spec_changed"]
    vr = _verify(root)
    assert vr["verified"] is True and vr["counts"]["stale"] == 1
    sp.write_bytes(good_spec)
    # (g) tamper source content without re-sign -> 003 everywhere
    srcp = _srcf(root)
    good_src = srcp.read_bytes()
    sd_src = _load(srcp)
    sd_src["fields"]["text"] = sd_src["fields"]["text"] + "（未重签篡改）"
    _write_canon(srcp, sd_src)
    tamper_verify_all()
    _err(_cli(root, "outputs", SRC), "NF-DSP-003")
    _err(_cli(root, "generate", "ds_card_standard", SRC, "--confirm"), "NF-DSP-003")
    _err(_cli(root, "check", OUT_BY_SPEC["ds_card_standard"]), "NF-DSP-003")
    srcp.write_bytes(good_src)
    # (h) delete pinned spec version -> outputs stale(spec_missing) 006, full verify intact with counts.stale
    sp.write_bytes(good_spec)
    sp.unlink()
    oq = _outputs(root, SRC)
    e = next(x for x in oq["outputs"] if x["spec_id"] == "ds_card_short")
    assert e["state"] == "stale" and e["stale_reasons"] == ["spec_missing"] and e["stale"] is True
    srow = next(s for s in oq["specs"] if s["spec_id"] == "ds_card_short")
    assert srow["resolved"] is False and srow["latest_version"] is None and srow["is_latest"] is False
    c = _check_bad(root, "NF-DSP-006", OUT_BY_SPEC["ds_card_short"])
    assert c["stale_reasons"] == ["spec_missing"]
    vr = _verify(root)
    assert vr["verified"] is True and vr["counts"]["stale"] == 1 and vr["counts"]["spec_versions"] == 8
    sp.write_bytes(good_spec)
    # (i) unexpected output file name -> verify 003
    junk = root / "delivery-spec-outputs" / "zz_junk.json"
    junk.write_bytes(b"{}\n")
    tamper_verify_all()
    junk.unlink()
    # (j) misnamed spec file (doc id != filename prefix) -> verify 003, list invalid
    fake = root / "delivery-specs" / "ds_fake.v1.json"
    fake.write_bytes(good_spec)
    tamper_verify_all()
    lr = _list(root)
    assert any(i["path"] == "delivery-specs/ds_fake.v1.json" for i in lr["invalid"])
    fake.unlink()
    # clean again
    assert _tree(root) == {k: v for k, v in _tree(FX_ROOT).items()}
    vr = _verify(root)
    assert vr["verified"] is True and vr["counts"]["stale"] == 0 and vr["verify_digest"] == EXAMPLES["verify_digest"]


# --------------------------------------------------------------------------- T14 CLI / human / perf / docs / regression / hygiene
def test_14_cli_human_help_perf_docs_regression_and_lf_hygiene(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh(tmp_path)
    hr = run_cli("delivery-spec", "--help")
    assert hr.returncode == 0, hr.stderr[:1000]
    for verb in ("add", "update", "list", "show", "generate", "outputs", "check", "verify"):
        assert verb in hr.stdout, verb
    assert "--root" in hr.stdout and "--confirm" in hr.stdout
    root_help = run_cli("--help")
    assert root_help.returncode == 0 and "delivery-spec" in root_help.stdout
    for verb in ("add", "update", "list", "show", "generate", "outputs", "check", "verify"):
        h = run_cli("delivery-spec", verb, "--help")
        assert h.returncode == 0 and "usage:" in h.stdout and verb in h.stdout, (verb, h.stderr[:300])
    before = _tree(root)
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and "delivery-spec list" in hl.stdout and "ds_card_standard" in hl.stdout
    hs = _cli(root, "show", "ds_card_short", human=True)
    assert hs.returncode == 0 and "delivery-spec show" in hs.stdout and "ds_card_short v1" in hs.stdout and "latest" in hs.stdout
    ho = _cli(root, "outputs", SRC, human=True)
    assert ho.returncode == 0 and "delivery-spec outputs" in ho.stdout and "dso_" in ho.stdout
    assert "spec ds_card_short" in ho.stdout and "state=current" in ho.stdout and "max_chars_text @ /content/text" in ho.stdout
    hv = _cli(root, "verify", human=True)
    assert hv.returncode == 0 and "delivery-spec verify ✓" in hv.stdout and "stale=0" in hv.stdout and "outputs=9" in hv.stdout
    hc = _cli(root, "check", OUT_BY_SPEC["ds_card_standard"], human=True)
    assert hc.returncode == 0 and "delivery-spec check ✓" in hc.stdout and "compliant" in hc.stdout
    # violated human check: stderr names NF-DSP-005, stdout carries the localized result
    hb = _cli(root, "check", OUT_BY_SPEC["ds_card_short"], human=True)
    assert hb.returncode == 1 and "NF-DSP-005" in hb.stderr
    assert "/content/text" in hb.stdout and "max_chars_text" in hb.stdout
    # human add/update/generate (fresh root copy)
    root_h = _fresh(tmp_path, "human_root")
    hd = tmp_path / "human_draft.json"
    _writej(hd, _draft("ds_card_human", "human 新增规格"))
    ha = _cli(root_h, "add", str(hd), "--confirm", human=True)
    assert ha.returncode == 0 and "delivery-spec add ✓" in ha.stdout and "ds_card_human v1" in ha.stdout
    hu = _cli(root_h, "update", "ds_card_human", str(hd), "--confirm", human=True)
    assert hu.returncode == 0 and "delivery-spec update ✓" in hu.stdout and "v1 → v2" in hu.stdout and "旧版本与旧输出保留" in hu.stdout
    hg = _cli(root_h, "generate", "ds_card_human", SRC, "--confirm", human=True)
    assert hg.returncode == 0 and "delivery-spec generate ✓" in hg.stdout and "compliant" in hg.stdout
    assert _tree(root) == before
    # perf + determinism: 25 in-process rounds over list/outputs/verify
    t0 = time.perf_counter()
    digs = []
    for _ in range(25):
        digs.append((dsp.list_specs(FX_ROOT)["list_digest"], dsp.outputs(FX_ROOT, SRC)["outputs_digest"],
                     dsp.verify(FX_ROOT)["verify_digest"]))
    elapsed = time.perf_counter() - t0
    assert len(set(digs)) == 1, elapsed
    perf_results.append(perf_gate.check_samples("v7_37_e2e.elapsed.max", budget_ms=6000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert digs[0] == (EXAMPLES["list_digest"], EXAMPLES["outputs_digest"], EXAMPLES["verify_digest"])
    # docs present + LF
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 99." in cli_text and "nf delivery-spec" in cli_text and "nf-delivery-spec/1" in cli_text
    assert "## 10." in plan_text and "V7-37" in plan_text and "S1" in plan_text and "S5" in plan_text
    assert "NF-DSP-007" in cli_text
    # prior features still work read-only on their own fixture roots
    mf_root = REPO / "app" / "fixtures" / "multiform" / "root"
    mf_res = run_cli("--json", "multiform", "--root", str(mf_root), "show")
    env = mf_res.envelope()
    assert env["ok"] is True and env["result"]["schema"] == "nf-multiform-show/1"
    assert env["result"]["state"] == "current"
    lv_root = REPO / "app" / "fixtures" / "length_variant" / "root"
    lv_examples = json.loads((REPO / "app" / "fixtures" / "length_variant" / "examples.json").read_text(encoding="utf-8"))
    lv_res = run_cli("--json", "length-variant", "--root", str(lv_root), "show", lv_examples["set_id"])
    env = lv_res.envelope()
    assert env["ok"] is True and env["result"]["schema"] == "nf-length-variant-show/1"
    assert env["result"]["state"] == "current"
    # fixture root pristine; no residue
    assert sorted(_tree(FX_ROOT)) == FIXTURE_TREE
    assert sorted(p.name for p in FX_DIR.iterdir()) == ["examples.json", "root"]
    assert not (FX_DIR / "undefined").exists() and not (FX_DIR / "temp").exists()
    # LF / no BOM hygiene for every new or touched text file (before any post-hoc conversion)
    new_files = [
        REPO / "app" / "cli" / "nf_app" / "delivery_spec.py",
        REPO / "app" / "cli" / "nf_app" / "commands" / "delivery_spec_cmd.py",
        Path(__file__).resolve(), FX_DIR / "examples.json", CLI_DOC, PLAN_DOC,
        REPO / "app" / "cli" / "nf_app" / "cli.py", SCHEMA_DIR / "error_codes.json",
    ]
    new_files += [SCHEMA_DIR_DSP / name for name in SCHEMA_FILES]
    new_files += sorted(p for p in FX_ROOT.rglob("*") if p.is_file())
    for path in new_files:
        data = path.read_bytes()
        assert not data.startswith(b"\xef\xbb\xbf"), (str(path), "BOM")
        assert b"\r\n" not in data, (str(path), "CRLF")
        data.decode("utf-8")
    # error registry: appended once, closed JSON, LF, unique codes
    text = (SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8")
    assert "\r\n" not in text
    data = json.loads(text)
    assert data["schema"] == "nf-app-error-codes/1"
    codes = [c["code"] for c in data["codes"]]
    assert len(codes) == len(set(codes))
    for code in DSP_CODES:
        assert codes.count(code) == 1, code
    perf_gate.enforce(perf_results)
