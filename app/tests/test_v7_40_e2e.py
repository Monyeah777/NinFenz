"""V7-40 形态包（form pack）e2e（14 道）。

S1 closed schema/manifest/fixtures/errors/docs；S2 validate 校验样例可复现+output_schema+digest；S3 preview 对样例/
输入投射新 form_kind 并渲染预览、只读零写；S4 install --confirm 按 digest 入库（幂等/冲突）、enable/disable、
list/show、启用后 project --kind 新形态；S5 不改核心（新 kind 仅 manifest 全链路）、tamper fail-closed、verify、
纯 Python CLI、性能/回归/LF hygiene。MCP/Studio 如实未做。
"""
from __future__ import annotations

import copy
import hashlib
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
from nf_app import form_pack as fp  # noqa: E402
from nf_app.canonical import canonical_bytes, digest  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-40_FORM_PACK_TOP_BENCHMARK.md"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
SCHEMA_DIR_FP = SCHEMA_DIR / "form_pack"
FX_DIR = REPO / "app" / "fixtures" / "form_pack"
PACKS = FX_DIR / "packs"
FAQ_DIR = PACKS / "faq"
FC_DIR = PACKS / "flashcard"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
SCHEMA_FILES = sorted([
    "nf-form-pack.schema.json", "nf-form-pack-installed.schema.json", "nf-form-pack-enabled.schema.json",
    "nf-form-pack-validation.schema.json", "nf-form-pack-preview.schema.json",
    "nf-form-pack-projection.schema.json", "nf-form-pack-install-result.schema.json",
    "nf-form-pack-operation.schema.json", "nf-form-pack-library.schema.json",
    "nf-form-pack-show.schema.json", "nf-form-pack-verify.schema.json",
])
FPK_EXIT = {"NF-FPK-001": 1, "NF-FPK-002": 2, "NF-FPK-003": 3,
            "NF-FPK-004": 1, "NF-FPK-005": 3, "NF-FPK-006": 1}
ALL_CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}
AT0 = "2026-12-19T12:00:00Z"
AT_RE = __import__("re").compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$"
)
CORE_MODULES = ["form_consistency.py", "multiform.py", "delivery_spec.py", "canonical.py", "errors.py"]
VERBS = ("validate", "preview", "install", "enable", "disable", "list", "show", "project", "verify")


# --------------------------------------------------------------------------- helpers
def _validator(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        schema = json.loads((SCHEMA_DIR_FP / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.absolute_path))
    assert not errs, (name, [e.message for e in errs[:8]], json.dumps(obj, ensure_ascii=False)[:800])


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("form-pack", "--root", str(root)) if human else ("--json", "form-pack", "--root", str(root))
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
    assert res.returncode == FPK_EXIT[code], (code, res.returncode, FPK_EXIT[code])
    return env


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _writej(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _tree(root: Path) -> dict[str, bytes]:
    if not root.exists():
        return {}
    return {str(p.relative_to(root)).replace("\\", "/"): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _manifest(key: str) -> dict:
    return _load(PACKS / key / "manifest.json")


def _resign(m: dict) -> dict:
    m["pack_digest"] = digest({k: v for k, v in m.items() if k != "pack_digest"})
    return m


def _new_pack(tmp_path: Path, name: str, *, base: str = "faq", mutate=None, resign: bool = True) -> Path:
    m = copy.deepcopy(_manifest(base))
    if mutate is not None:
        mutate(m)
    if resign and "pack_digest" in m:
        _resign(m)
    d = tmp_path / "packs" / name
    _writej(d / "manifest.json", m)
    return d


def _expect_bad_validate(pack: Path, code: str, *needles: str) -> dict:
    before = _tree(pack)
    root = pack.parent.parent / "never-root"
    env = _err(_cli(root, "validate", str(pack)), code)
    msg = env["error"]["message"]
    for n in needles:
        assert n in msg, (n, msg)
    assert _tree(pack) == before, "validate 必须零写"
    assert not root.exists(), "validate 不得创建 --root"
    return env


def _install_ok(root: Path, pack: Path, at: str = AT0) -> dict:
    return _ok(_cli(root, "install", str(pack), "--confirm", "--at", at), "nf-form-pack-install-result.schema.json")


def _setup_both(root: Path, tmp_path: Path) -> None:
    _install_ok(root, FAQ_DIR, AT0)
    _install_ok(root, FC_DIR, "2026-12-19T12:00:01Z")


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


def _src_snapshot() -> dict[str, str]:
    base = CLI_DIR / "nf_app"
    return {str(p.relative_to(base)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(base.rglob("*.py")) if "__pycache__" not in p.parts}


# --------------------------------------------------------------------------- T01 schema / fixtures / examples / errors / docs
def test_01_schemas_fixtures_examples_errors_and_docs() -> None:
    assert sorted(p.name for p in SCHEMA_DIR_FP.glob("*.json")) == SCHEMA_FILES
    for name in SCHEMA_FILES:
        schema = json.loads((SCHEMA_DIR_FP / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        _all_closed(schema)
        assert "additionalProperties" in json.dumps(schema)
    assert sorted(p.name for p in FX_DIR.iterdir()) == ["examples.json", "packs"]
    assert sorted(p.name for p in PACKS.iterdir()) == ["faq", "flashcard"]
    assert EXAMPLES["schema"] == "nf-form-pack-examples/1"
    for key, dirname in (("faq", "faq"), ("flashcard", "flashcard")):
        assert sorted(p.name for p in (PACKS / dirname).iterdir()) == ["manifest.json"]
        raw = (PACKS / dirname / "manifest.json").read_bytes()
        assert b"\r" not in raw and raw.endswith(b"\n")
        m = _load(PACKS / dirname / "manifest.json")
        _schema("nf-form-pack.schema.json", m)
        ex = EXAMPLES["packs"][key]
        assert m["id"] == ex["id"] and m["version"] == ex["version"] and m["form_kind"] == ex["form_kind"]
        assert m["pack_digest"] == ex["pack_digest"]
        assert _resign(copy.deepcopy(m))["pack_digest"] == m["pack_digest"]
        for s in m["samples"]:
            assert s["expected_digest"] == digest(s["expected_output"]) == ex["samples"][s["id"]]["expected_digest"]
            assert ex["samples"][s["id"]]["output_digest"] == s["expected_digest"]
        root = PACKS / "never-root"
        val = _ok(_cli(root, "validate", str(PACKS / dirname)), "nf-form-pack-validation.schema.json")
        assert val["validation_digest"] == ex["validation_digest"]
        assert val["pack_digest"] == m["pack_digest"] and val["sample_count"] == len(m["samples"])
        assert not root.exists()
        pv = _ok(_cli(root, "preview", str(PACKS / dirname)), "nf-form-pack-preview.schema.json")
        first = m["samples"][0]["id"]
        assert pv["preview_digest"] == ex["samples"][first]["preview_digest"]
        assert pv["preview"]["text"] == ex["samples"][first]["preview_text"]
        for s in m["samples"]:
            p2 = _ok(_cli(root, "preview", str(PACKS / dirname), "--sample", s["id"]))
            assert p2["preview_digest"] == ex["samples"][s["id"]]["preview_digest"]
            assert p2["preview"]["text"] == ex["samples"][s["id"]]["preview_text"]
    # error registry: NF-FPK-001..006 appended once with declared exits
    codes = [c["code"] for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]]
    assert len(codes) == len(set(codes))
    for code, exit_code in FPK_EXIT.items():
        assert codes.count(code) == 1, code
        assert ALL_CODES[code]["exit"] == exit_code, code
        assert ALL_CODES[code]["severity"] == "error"
        assert ALL_CODES[code]["message"] and ALL_CODES[code]["fix"]
    # docs: CLI §102 present with all verbs; plan §10 progress recorded; MCP/Studio honest not done
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    assert "## 102. `nf form-pack`" in cli_text
    sec = cli_text.split("## 102. `nf form-pack`", 1)[1]
    for verb in VERBS:
        assert verb in sec, verb
    for key in ("nf-form-pack/1", "nf-form-pack-installed/1", "nf-form-pack-enabled/1", "NF-FPK-001",
                "NF-FPK-006", "test_v7_40_e2e.py", "declarative-v1", "faq_list", "flashcard"):
        assert key in sec, key
    assert "MCP/Studio" in sec and "未接" in sec
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "V7-40" in plan_text
    assert "14/14" in plan_text or "14 道通过" in plan_text


# --------------------------------------------------------------------------- T02 validate good packs
def test_02_validate_good_packs_dir_manifest_and_missing_digest(tmp_path: Path) -> None:
    root = tmp_path / "root-never"
    fx_before = _tree(FX_DIR)
    for key, pack in (("faq", FAQ_DIR), ("flashcard", FC_DIR)):
        m = _manifest(key)
        res = _ok(_cli(root, "validate", str(pack)), "nf-form-pack-validation.schema.json")
        assert res["valid"] is True
        assert res["pack_id"] == m["id"] and res["version"] == m["version"] and res["form_kind"] == m["form_kind"]
        assert res["name"] == m["name"] and res["pack_digest"] == m["pack_digest"]
        assert res["sample_count"] == len(m["samples"]) == len(res["samples"])
        assert res["samples"] == [{"id": s["id"], "actual_digest": s["expected_digest"],
                                   "expected_digest": s["expected_digest"], "schema_valid": True}
                                  for s in m["samples"]]
        assert res["validation_digest"] == digest({k: v for k, v in res.items() if k != "validation_digest"})
        assert res["validation_digest"] == EXAMPLES["packs"][key]["validation_digest"]
        assert set(res["checks"]) == set(fp.VALIDATION_CHECKS) and len(res["checks"]) >= 8
        # same via manifest.json path and via module API
        by_file = _ok(_cli(root, "validate", str(pack / "manifest.json")))
        assert by_file == res == fp.validate(str(pack))
        again = _ok(_cli(root, "validate", str(pack)))
        assert again == res
    # manifest without pack_digest is accepted; computed digest equals the pinned one
    m = _manifest("faq")
    m.pop("pack_digest")
    d = tmp_path / "no-digest"
    _writej(d / "manifest.json", m)
    res = _ok(_cli(root, "validate", str(d)), "nf-form-pack-validation.schema.json")
    assert res["pack_digest"] == EXAMPLES["packs"]["faq"]["pack_digest"]
    assert res["validation_digest"] == EXAMPLES["packs"]["faq"]["validation_digest"]
    assert not root.exists()
    assert _tree(FX_DIR) == fx_before


# --------------------------------------------------------------------------- T03 invalid manifest rejected with clear messages
def test_03_invalid_manifest_schema_semver_schema_core_kind_rejected(tmp_path: Path) -> None:
    def extra(m):
        m["extra"] = 1

    def bad_name(m):
        m["name"] = ""

    def bad_version(m):
        m["version"] = "1.0"

    def bad_id(m):
        m["id"] = "nope_1"

    def bad_kind(m):
        m["form_kind"] = "Bad-Kind"

    def bad_out_schema(m):
        m["output_schema"] = {"type": "object", "properties": {"x": {"type": "nope"}}}

    def array_out(m):
        m["output_schema"] = {"type": "array", "items": {"type": "string"}}

    def remote_ref(m):
        m["output_schema"]["$ref"] = "https://example.com/remote.json"

    def schema_id(m):
        m["output_schema"]["$id"] = "https://example.com/s.json"

    def bad_core_min(m):
        m["core_min"] = "9.0.0"

    def bad_core_semver(m):
        m["core_min"] = "0.4"

    def reserved_kind(m):
        m["form_kind"] = "card"

    def dup_sample(m):
        m["samples"].append(copy.deepcopy(m["samples"][0]))

    def no_samples(m):
        m["samples"] = []

    def tampered_digest(m):
        m["description"] = "被改过但未重签"

    cases = [
        ("extra", extra, True, "NF-FPK-001", ("manifest", "extra")),
        ("bad-name", bad_name, True, "NF-FPK-001", ("name",)),
        ("bad-version", bad_version, True, "NF-FPK-001", ("version",)),
        ("bad-id", bad_id, True, "NF-FPK-001", ("id",)),
        ("bad-kind", bad_kind, True, "NF-FPK-001", ("form_kind",)),
        ("bad-out-schema", bad_out_schema, True, "NF-FPK-001", ("output_schema", "JSON Schema")),
        ("array-out", array_out, True, "NF-FPK-001", ("output_schema", "object")),
        ("remote-ref", remote_ref, True, "NF-FPK-001", ("output_schema", "$ref")),
        ("schema-id", schema_id, True, "NF-FPK-001", ("output_schema", "$id")),
        ("bad-core-min", bad_core_min, True, "NF-FPK-001", ("core_min", "0.4.0")),
        ("bad-core-semver", bad_core_semver, True, "NF-FPK-001", ("core_min",)),
        ("reserved-kind", reserved_kind, True, "NF-FPK-001", ("form_kind", "保留")),
        ("dup-sample", dup_sample, True, "NF-FPK-001", ("样例 id 重复", "smp_launch")),
        ("no-samples", no_samples, True, "NF-FPK-001", ("samples",)),
        ("tampered-digest", tampered_digest, False, "NF-FPK-003", ("pack_digest", "复算不符")),
    ]
    for name, mut, resign, code, needles in cases:
        pack = _new_pack(tmp_path, name, mutate=mut, resign=resign)
        _expect_bad_validate(pack, code, *needles)
    # missing manifest / directory / inputs -> 002 zero write
    empty = tmp_path / "empty-dir"
    empty.mkdir()
    env = _err(_cli(tmp_path / "never-root", "validate", str(empty)), "NF-FPK-002")
    assert "manifest" in env["error"]["message"]
    env2 = _err(_cli(tmp_path / "never-root", "validate", str(tmp_path / "no-such-pack")), "NF-FPK-002")
    assert "no-such-pack" in env2["error"]["message"]
    assert not (tmp_path / "never-root").exists()

    # tampered digest on fixture copy: reject, source stays untouched
    pack = _new_pack(tmp_path, "tampered-fixture", mutate=tampered_digest, resign=False)
    before = _tree(pack)
    env = _err(_cli(tmp_path / "never-root", "validate", str(pack)), "NF-FPK-003")
    assert "pack_digest" in env["error"]["message"]
    assert _tree(pack) == before


# --------------------------------------------------------------------------- T04 invalid projection rejected
def test_04_invalid_projection_ops_and_templates_rejected(tmp_path: Path) -> None:
    def unknown_op(m):
        m["projection"]["fields"][0]["node"] = {"op": "eval", "expr": "__import__('os').system('echo hi')"}

    def bad_placeholder(m):
        m["projection"]["fields"][0]["node"] = {"op": "template", "template": "{{title}}"}

    def unclosed_template(m):
        m["projection"]["fields"][0]["node"] = {"op": "template", "template": "{{/title"}

    def stray_close(m):
        m["projection"]["fields"][0]["node"] = {"op": "template", "template": "x }} y"}

    def bad_pointer(m):
        m["projection"]["fields"][0]["node"] = {"op": "path", "path": "title"}

    def bad_escape(m):
        m["projection"]["fields"][0]["node"] = {"op": "path", "path": "/ti~2tle"}

    def dup_fields(m):
        m["projection"]["fields"].append({"name": "heading", "node": {"op": "path", "path": "/title"}})

    def dup_object_fields(m):
        m["projection"]["fields"][0]["node"] = {"op": "object", "fields": [
            {"name": "a", "node": {"op": "path", "path": "/title"}},
            {"name": "a", "node": {"op": "path", "path": "/title"}},
        ]}

    def too_deep(m):
        node = {"op": "path", "path": "/title"}
        for _ in range(14):
            node = {"op": "object", "fields": [{"name": "n", "node": node}]}
        m["projection"]["fields"][0]["node"] = node

    def map_non_array(m):
        m["projection"]["fields"][1]["node"] = {
            "op": "map", "path": "/title", "item": {"op": "path", "path": ""}}

    def where_list(m):
        m["projection"]["fields"][1]["node"]["where"]["equals"] = ["faq"]

    def template_missing(m):
        m["projection"]["fields"][0]["node"] = {"op": "template", "template": "{{/nope}}"}

    def map_path_missing(m):
        m["projection"]["fields"][1]["node"]["path"] = "/no_such_array"

    def unknown_kind(m):
        m["projection"]["kind"] = "eval-v1"

    cases = [
        ("unknown-op", unknown_op, ("projection",)),
        ("bad-placeholder", bad_placeholder, ("projection", "占位符")),
        ("unclosed-template", unclosed_template, ("projection", "未闭合")),
        ("stray-close", stray_close, ("projection", "未配对")),
        ("bad-pointer", bad_pointer, ("projection", "JSON Pointer")),
        ("bad-escape", bad_escape, ("projection", "JSON Pointer")),
        ("dup-fields", dup_fields, ("projection", "重复")),
        ("dup-object-fields", dup_object_fields, ("projection", "重复")),
        ("too-deep", too_deep, ("projection", "嵌套")),
        ("map-non-array", map_non_array, ("smp_launch", "map", "数组")),
        ("where-list", where_list, ("equals",)),
        ("template-missing", template_missing, ("smp_launch", "路径缺失", "nope")),
        ("map-path-missing", map_path_missing, ("smp_launch", "no_such_array")),
        ("unknown-kind", unknown_kind, ("projection", "declarative-v1")),
    ]
    for name, mut, needles in cases:
        pack = _new_pack(tmp_path, name, mutate=mut)
        _expect_bad_validate(pack, "NF-FPK-001", *needles)


# --------------------------------------------------------------------------- T05 sample mismatch / digest rejected
def test_05_sample_mismatch_digest_and_output_schema_rejected(tmp_path: Path) -> None:
    def wrong_expected(m):
        m["samples"][0]["expected_output"]["heading"] = "另一个标题"

    def wrong_digest(m):
        m["samples"][0]["expected_digest"] = "0" * 64

    def stricter_schema(m):
        m["output_schema"]["properties"]["heading"]["maxLength"] = 10

    def missing_input_title(m):
        del m["samples"][0]["input"]["title"]

    def duplicate_sample(m):
        m["samples"].append(copy.deepcopy(m["samples"][0]))

    cases = [
        ("wrong-expected", wrong_expected, ("smp_launch", "expected_output", "不一致")),
        ("wrong-digest", wrong_digest, ("smp_launch", "expected_digest", "复算不符")),
        ("stricter-schema", stricter_schema, ("smp_launch", "output_schema")),
        ("missing-title", missing_input_title, ("smp_launch", "投射失败", "title")),
        ("duplicate", duplicate_sample, ("样例 id 重复", "smp_launch")),
    ]
    for name, mut, needles in cases:
        pack = _new_pack(tmp_path, name, mutate=mut)
        _expect_bad_validate(pack, "NF-FPK-001", *needles)
    # expected_digest optional: removing it stays valid
    def drop_digest(m):
        del m["samples"][0]["expected_digest"]

    d = _new_pack(tmp_path, "no-expected-digest", mutate=drop_digest)
    res = _ok(_cli(tmp_path / "never-root", "validate", str(d)), "nf-form-pack-validation.schema.json")
    assert res["samples"][0]["actual_digest"] == res["samples"][0]["expected_digest"] == digest(_manifest("faq")["samples"][0]["expected_output"])
    assert not (tmp_path / "never-root").exists()


# --------------------------------------------------------------------------- T06 preview new kind from sample / input
def test_06_preview_new_form_kind_sample_and_input(tmp_path: Path) -> None:
    root = tmp_path / "noroot"
    fx_before = _tree(FX_DIR)
    faq = _manifest("faq")
    fc = _manifest("flashcard")
    pv = _ok(_cli(root, "preview", str(FAQ_DIR), "--sample", "smp_launch"), "nf-form-pack-preview.schema.json")
    assert pv["form_kind"] == "faq_list" and pv["form_kind"] not in ("source", "long", "card", "qa")
    assert pv["pack_id"] == "fpk_faq_pack" and pv["version"] == "1.0.0" and pv["pack_digest"] == faq["pack_digest"]
    assert pv["source"] == {"kind": "sample", "sample_id": "smp_launch"}
    assert pv["output"] == faq["samples"][0]["expected_output"]
    assert pv["output_digest"] == digest(pv["output"]) == EXAMPLES["packs"]["faq"]["samples"]["smp_launch"]["output_digest"]
    Draft202012Validator(faq["output_schema"]).validate(pv["output"])
    assert pv["preview"]["title"] == "FAQ 列表预览"
    assert pv["preview"]["text"] == EXAMPLES["packs"]["faq"]["samples"]["smp_launch"]["preview_text"]
    assert "何时发布？" in pv["preview"]["text"] and "共 2 条" in pv["preview"]["text"]
    assert "内部备注" not in pv["preview"]["text"]
    assert pv["preview_digest"] == EXAMPLES["packs"]["faq"]["samples"]["smp_launch"]["preview_digest"]
    assert pv["preview_digest"] == digest({k: v for k, v in pv.items() if k != "preview_digest"})
    # default = first sample
    assert _ok(_cli(root, "preview", str(FAQ_DIR)), "nf-form-pack-preview.schema.json") == pv
    # second pack: flashcard (two samples incl. default path)
    for sid in ("smp_release", "smp_minimal"):
        pf = _ok(_cli(root, "preview", str(FC_DIR), "--sample", sid), "nf-form-pack-preview.schema.json")
        assert pf["form_kind"] == "flashcard"
        assert pf["output"] == [s for s in fc["samples"] if s["id"] == sid][0]["expected_output"]
        assert pf["preview_digest"] == EXAMPLES["packs"]["flashcard"]["samples"][sid]["preview_digest"]
        assert pf["preview"]["text"] == EXAMPLES["packs"]["flashcard"]["samples"][sid]["preview_text"]
        Draft202012Validator(fc["output_schema"]).validate(pf["output"])
        if sid == "smp_minimal":
            assert pf["output"]["tags"] == []
    assert _ok(_cli(root, "preview", str(FC_DIR)))["source"] == {"kind": "sample", "sample_id": "smp_release"}
    # custom input (new form_kind output, different digest)
    custom = {"title": "自定义发布", "faq": [
        {"kind": "faq", "question": "Q1", "answer": "A1", "tag": "T"},
        {"kind": "note", "question": "Q-note", "answer": "A-note", "tag": "N"},
        {"kind": "faq", "question": "Q2", "answer": "A2", "tag": "U"},
    ]}
    inp = tmp_path / "custom-input.json"
    _writej(inp, custom)
    pc = _ok(_cli(root, "preview", str(FAQ_DIR), "--input", str(inp)), "nf-form-pack-preview.schema.json")
    assert pc["source"] == {"kind": "input", "sample_id": None}
    assert pc["input"] == custom and pc["output"] == {
        "heading": "自定义发布 · FAQ",
        "items": [{"q": "Q1", "a": "A1（T）", "tag": "T"}, {"q": "Q2", "a": "A2（U）", "tag": "U"}],
        "count": 2,
    }
    assert pc["preview"]["text"] == "自定义发布 · FAQ\n共 2 条\n 1. Q1 → A1（T）\n 2. Q2 → A2（U）"
    assert pc["output_digest"] == digest(pc["output"]) and pc["output_digest"] != pv["output_digest"]
    assert pc["preview_digest"] == digest({k: v for k, v in pc.items() if k != "preview_digest"})
    assert pc["preview_digest"] != pv["preview_digest"]
    # stdin input for flashcard
    stdin_in = {"title": "闪卡输入", "summary": "来自 stdin", "tags": ["a"]}
    ps = _ok(run_cli("--json", "form-pack", "--root", str(root), "preview", str(FC_DIR), "--input", "-",
                     stdin=json.dumps(stdin_in, ensure_ascii=False).encode("utf-8")),
             "nf-form-pack-preview.schema.json")
    assert ps["source"] == {"kind": "input", "sample_id": None}
    assert ps["output"] == {"front": "闪卡输入", "back": "来自 stdin", "tags": ["a"]}
    assert ps["preview"]["text"] == '[front] 闪卡输入 | [back] 来自 stdin | tags: ["a"]'
    assert not root.exists() and _tree(FX_DIR) == fx_before


# --------------------------------------------------------------------------- T07 preview/validate zero write + bad inputs
def test_07_preview_validate_zero_write_and_bad_inputs_rejected(tmp_path: Path) -> None:
    root = tmp_path / "noroot"
    fx_before = _tree(FX_DIR)
    inp = tmp_path / "in.json"
    _writej(inp, _manifest("faq")["samples"][0]["input"])
    _ok(_cli(root, "validate", str(FAQ_DIR)))
    _ok(_cli(root, "preview", str(FAQ_DIR)))
    _ok(_cli(root, "preview", str(FAQ_DIR), "--sample", "smp_launch"))
    _ok(_cli(root, "preview", str(FAQ_DIR), "--input", str(inp)))
    _ok(_cli(root, "preview", str(FC_DIR), "--sample", "smp_minimal"))
    assert not root.exists(), "validate/preview 不得创建 --root 或 store"
    assert _tree(FX_DIR) == fx_before
    # nested existing root stays untouched too (no form-packs dir)
    existing = tmp_path / "existing-root"
    existing.mkdir()
    _ok(_cli(existing, "preview", str(FAQ_DIR)))
    _ok(_cli(existing, "validate", str(FAQ_DIR)))
    assert _tree(existing) == {}
    # bad invocations -> proper codes, message+fix, zero write
    def bad(args: list[str], code: str, needle: str) -> None:
        env = _err(_cli(root, *args), code)
        assert needle in env["error"]["message"], (needle, env["error"]["message"])
        assert not root.exists()

    bad(["preview", str(FAQ_DIR), "--sample", "smp_nope"], "NF-FPK-002", "样例不存在")
    bad(["preview", str(FAQ_DIR), "--input", str(tmp_path / "missing.json")], "NF-FPK-002", "输入文件不存在")
    bad(["preview", str(FAQ_DIR), "--sample", "smp_launch", "--input", str(inp)], "NF-FPK-001", "互斥")
    bad_json = tmp_path / "bad.json"
    bad_json.write_bytes(b"{not json")
    bad(["preview", str(FAQ_DIR), "--input", str(bad_json)], "NF-FPK-001", "合法 JSON")
    arr_json = tmp_path / "arr.json"
    arr_json.write_bytes(b"[]\n")
    bad(["preview", str(FAQ_DIR), "--input", str(arr_json)], "NF-FPK-001", "顶层必须是 JSON 对象")
    float_json = tmp_path / "float.json"
    float_json.write_bytes(b'{"title":"x","faq":[1.5]}\n')
    bad(["preview", str(FAQ_DIR), "--input", str(float_json)], "NF-FPK-001", "合法 JSON")
    miss = tmp_path / "miss.json"
    _writej(miss, {"faq": []})
    bad(["preview", str(FAQ_DIR), "--input", str(miss)], "NF-FPK-001", "路径缺失")
    empty_faq = tmp_path / "empty-faq.json"
    _writej(empty_faq, {"title": "x", "faq": []})
    bad(["preview", str(FAQ_DIR), "--input", str(empty_faq)], "NF-FPK-001", "output_schema")
    only_notes = tmp_path / "notes.json"
    _writej(only_notes, {"title": "x", "faq": [{"kind": "note", "question": "q", "answer": "a", "tag": "t"}]})
    bad(["preview", str(FAQ_DIR), "--input", str(only_notes)], "NF-FPK-001", "output_schema")
    bad(["preview", str(FC_DIR), "--sample", "smp_nope"], "NF-FPK-002", "样例不存在")
    assert _tree(FX_DIR) == fx_before


# --------------------------------------------------------------------------- T08 install --confirm digest-pinned store
def test_08_install_confirm_digest_pinned_store_and_idempotent(tmp_path: Path) -> None:
    root = tmp_path / "root"
    # write gate: missing --confirm zero write, even before reading/creating root
    _err(_cli(root, "install", str(FAQ_DIR), "--at", AT0), "NF-FPK-004")
    assert not root.exists()
    _err(_cli(root, "install", str(tmp_path / "nope"), "--at", AT0), "NF-FPK-004")
    assert not root.exists()
    ins = _install_ok(root, FAQ_DIR)
    ex = EXAMPLES["packs"]["faq"]
    assert ins["schema"] == "nf-form-pack-install-result/1" and ins["action"] == "install"
    assert ins["installed"] is True and ins["idempotent"] is False
    assert ins["pack_id"] == "fpk_faq_pack" and ins["version"] == "1.0.0" and ins["form_kind"] == "faq_list"
    assert ins["pack_digest"] == ex["pack_digest"] and ins["installed_at"] == AT0
    assert ins["path"] == "form-packs/installed/fpk_faq_pack@1.0.0.json"
    assert ins["install_digest"] == digest({k: v for k, v in ins.items() if k != "install_digest"})
    assert sorted(_tree(root)) == ["form-packs/installed/fpk_faq_pack@1.0.0.json"]
    raw = (root / ins["path"]).read_bytes()
    assert b"\r" not in raw and raw.endswith(b"\n")
    rec = json.loads(raw.decode("utf-8"))
    _schema("nf-form-pack-installed.schema.json", rec)
    assert raw == canonical_bytes(rec) + b"\n"
    assert rec["record_digest"] == digest({k: v for k, v in rec.items() if k != "record_digest"}) == ins["record_digest"]
    assert rec["manifest"]["pack_digest"] == ex["pack_digest"] == _resign(copy.deepcopy(rec["manifest"]))["pack_digest"]
    assert rec["manifest"]["samples"][0]["expected_digest"] == digest(rec["manifest"]["samples"][0]["expected_output"])
    assert not (root / "form-packs" / "enabled.json").exists()
    assert all(".tmp" not in k for k in _tree(root))
    # idempotent reinstall: same id+version+digest -> no rewrite, installed_at kept
    before = _tree(root)
    ins2 = _install_ok(root, FAQ_DIR, "2026-12-19T13:00:00Z")
    assert ins2["idempotent"] is True and ins2["installed_at"] == AT0 and ins2["record_digest"] == ins["record_digest"]
    assert _tree(root) == before
    ins3 = _install_ok(root, FAQ_DIR, "2026-12-19T13:00:00Z")
    assert ins3 == ins2
    # second pack (different form_kind) installs alongside
    ins_fc = _install_ok(root, FC_DIR, "2026-12-19T12:00:01Z")
    assert ins_fc["pack_id"] == "fpk_flashcard" and ins_fc["form_kind"] == "flashcard"
    assert sorted(_tree(root)) == ["form-packs/installed/fpk_faq_pack@1.0.0.json",
                                   "form-packs/installed/fpk_flashcard@1.0.0.json"]
    # invalid --at or invalid pack -> 001 zero write
    root2 = tmp_path / "root2"
    _err(_cli(root2, "install", str(FAQ_DIR), "--confirm", "--at", "not-a-time"), "NF-FPK-001")
    assert not root2.exists()
    bad_pack = _new_pack(tmp_path, "install-bad", mutate=lambda m: m.__setitem__("version", "1.0"))
    env = _err(_cli(root2, "install", str(bad_pack), "--confirm", "--at", AT0), "NF-FPK-001")
    assert "version" in env["error"]["message"]
    assert not root2.exists()
    # --at omitted -> real UTC timestamp
    root3 = tmp_path / "root3"
    ins_now = _ok(_cli(root3, "install", str(FAQ_DIR), "--confirm"), "nf-form-pack-install-result.schema.json")
    assert AT_RE.fullmatch(ins_now["installed_at"]), ins_now["installed_at"]
    assert ins_now["idempotent"] is False


# --------------------------------------------------------------------------- T09 list / show library
def test_09_list_and_show_available_enabled_and_empty_root(tmp_path: Path) -> None:
    empty = tmp_path / "empty-root"
    lib0 = _ok(_cli(empty, "list"), "nf-form-pack-library.schema.json")
    assert lib0["packs"] == [] and lib0["enabled"] == [] and lib0["counts"] == {"installed": 0, "enabled": 0}
    assert lib0["library_digest"] == digest({k: v for k, v in lib0.items() if k != "library_digest"})
    assert not empty.exists()
    existing = tmp_path / "existing-empty"
    existing.mkdir()
    assert _ok(_cli(existing, "list"))["counts"] == {"installed": 0, "enabled": 0}
    assert _tree(existing) == {}
    _err(_cli(existing, "show", "fpk_nope"), "NF-FPK-002")
    assert _tree(existing) == {}
    root = tmp_path / "root"
    _setup_both(root, tmp_path)
    before = _tree(root)
    lib = _ok(_cli(root, "list"), "nf-form-pack-library.schema.json")
    assert lib["counts"] == {"installed": 2, "enabled": 0} and lib["enabled"] == []
    assert [p["pack_id"] for p in lib["packs"]] == ["fpk_faq_pack", "fpk_flashcard"]
    faq, fc = lib["packs"]
    assert faq["name"] == "发布问答列表" and faq["version"] == "1.0.0" and faq["form_kind"] == "faq_list"
    assert faq["publisher"] == "third-party:星桥社区" and faq["sample_count"] == 1
    assert faq["enabled"] is False and faq["installed_at"] == AT0 and faq["pack_digest"] == EXAMPLES["packs"]["faq"]["pack_digest"]
    assert fc["form_kind"] == "flashcard" and fc["sample_count"] == 2 and fc["enabled"] is False
    assert lib["library_digest"] == digest({k: v for k, v in lib.items() if k != "library_digest"})
    assert _tree(root) == before, "list 必须零写"
    sh = _ok(_cli(root, "show", "fpk_faq_pack"), "nf-form-pack-show.schema.json")
    assert sh["enabled"] is False and sh["sample_count"] == 1 and sh["name"] == "发布问答列表"
    assert sh["pack_digest"] == EXAMPLES["packs"]["faq"]["pack_digest"]
    assert sh["manifest"] == _manifest("faq")
    rec = json.loads((root / "form-packs" / "installed" / "fpk_faq_pack@1.0.0.json").read_text(encoding="utf-8"))
    assert sh["record_digest"] == rec["record_digest"]
    assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    shf = _ok(_cli(root, "show", "fpk_flashcard", "--version", "1.0.0"), "nf-form-pack-show.schema.json")
    assert shf["form_kind"] == "flashcard" and shf["sample_count"] == 2 and shf["manifest"] == _manifest("flashcard")
    assert _err(_cli(root, "show", "fpk_flashcard", "--version", "9.9.9"), "NF-FPK-002")
    assert _err(_cli(root, "show", "fpk_nope"), "NF-FPK-002")
    assert _tree(root) == before
    # enable one -> list shows available vs enabled
    en = _ok(_cli(root, "enable", "fpk_faq_pack", "--version", "1.0.0"), "nf-form-pack-operation.schema.json")
    assert en["changed"] is True
    lib2 = _ok(_cli(root, "list"), "nf-form-pack-library.schema.json")
    assert lib2["counts"] == {"installed": 2, "enabled": 1}
    assert {p["pack_id"]: p["enabled"] for p in lib2["packs"]} == {"fpk_faq_pack": True, "fpk_flashcard": False}
    assert lib2["enabled"] == [{"pack_id": "fpk_faq_pack", "version": "1.0.0", "form_kind": "faq_list",
                                "pack_digest": EXAMPLES["packs"]["faq"]["pack_digest"]}]
    assert _ok(_cli(root, "show", "fpk_faq_pack"))["enabled"] is True
    assert _ok(_cli(root, "show", "fpk_flashcard"))["enabled"] is False
    assert sorted(_tree(root)) == sorted(list(before) + ["form-packs/enabled.json"])


# --------------------------------------------------------------------------- T10 enable -> project new form kind
def test_10_enable_then_project_new_form_kind_without_core_edits(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _setup_both(root, tmp_path)
    before_project = _tree(root)
    env = _err(_cli(root, "project", "--kind", "faq_list"), "NF-FPK-006")
    assert "faq_list" in env["error"]["message"] and "enable" in env["error"]["message"]
    assert _err(_cli(root, "project", "--kind", "flashcard"), "NF-FPK-006")
    assert _tree(root) == before_project, "未启用 project 必须零写"
    # invalid enable targets -> zero write
    assert _err(_cli(root, "enable", "fpk_faq_pack", "--version", "9.9.9"), "NF-FPK-002")
    assert _err(_cli(root, "enable", "fpk_nope"), "NF-FPK-002")
    assert _tree(root) == before_project
    en = _ok(_cli(root, "enable", "fpk_faq_pack", "--version", "1.0.0"), "nf-form-pack-operation.schema.json")
    assert en["action"] == "enable" and en["changed"] is True and en["enabled"] is True
    assert en["pack_id"] == "fpk_faq_pack" and en["form_kind"] == "faq_list"
    assert en["enabled_path"] == "form-packs/enabled.json"
    reg = json.loads((root / "form-packs" / "enabled.json").read_text(encoding="utf-8"))
    _schema("nf-form-pack-enabled.schema.json", reg)
    assert reg["enabled"] == [{"pack_id": "fpk_faq_pack", "version": "1.0.0", "form_kind": "faq_list",
                               "pack_digest": EXAMPLES["packs"]["faq"]["pack_digest"]}]
    assert reg["enabled_digest"] == en["enabled_digest"] == digest({"schema": "nf-form-pack-enabled/1", "enabled": reg["enabled"]})
    assert en["operation_digest"] == digest({k: v for k, v in en.items() if k != "operation_digest"})
    assert (root / "form-packs" / "enabled.json").read_bytes() == canonical_bytes(reg) + b"\n"
    # project sample via new kind
    proj = _ok(_cli(root, "project", "--kind", "faq_list"), "nf-form-pack-projection.schema.json")
    faq = _manifest("faq")
    assert proj["form_kind"] == "faq_list" and proj["pack_id"] == "fpk_faq_pack" and proj["version"] == "1.0.0"
    assert proj["pack_digest"] == faq["pack_digest"]
    assert proj["source"] == {"kind": "sample", "sample_id": "smp_launch"}
    assert proj["output"] == faq["samples"][0]["expected_output"]
    assert proj["output_digest"] == EXAMPLES["packs"]["faq"]["samples"]["smp_launch"]["output_digest"]
    assert proj["preview"]["text"] == EXAMPLES["packs"]["faq"]["samples"]["smp_launch"]["preview_text"]
    assert proj["projection_digest"] == digest({k: v for k, v in proj.items() if k != "projection_digest"})
    p2 = _ok(_cli(root, "project", "--kind", "faq_list", "--sample", "smp_launch"))
    assert p2 == proj == fp.project(root, "faq_list")
    # project custom input
    cust = {"title": "从输入投射", "faq": [
        {"kind": "faq", "question": "支持吗？", "answer": "支持", "tag": "FAQ"},
        {"kind": "faq", "question": "好用吗？", "answer": "好用", "tag": "FAQ"},
    ]}
    inp = tmp_path / "proj-input.json"
    _writej(inp, cust)
    pi = _ok(_cli(root, "project", "--kind", "faq_list", "--input", str(inp)), "nf-form-pack-projection.schema.json")
    assert pi["source"] == {"kind": "input", "sample_id": None}
    assert pi["output"] == {"heading": "从输入投射 · FAQ", "count": 2,
                            "items": [{"q": "支持吗？", "a": "支持（FAQ）", "tag": "FAQ"},
                                      {"q": "好用吗？", "a": "好用（FAQ）", "tag": "FAQ"}]}
    assert pi["output_digest"] == digest(pi["output"]) and pi["projection_digest"] == digest({k: v for k, v in pi.items() if k != "projection_digest"})
    assert _err(_cli(root, "project", "--kind", "faq_list", "--sample", "smp_launch", "--input", str(inp)), "NF-FPK-001")
    # enable flashcard too; both kinds usable
    enf = _ok(_cli(root, "enable", "fpk_flashcard"), "nf-form-pack-operation.schema.json")
    assert enf["changed"] is True and enf["enabled"] is True and enf["version"] == "1.0.0"
    pf = _ok(_cli(root, "project", "--kind", "flashcard", "--sample", "smp_minimal"), "nf-form-pack-projection.schema.json")
    fc = _manifest("flashcard")
    assert pf["output"] == fc["samples"][1]["expected_output"] == {"front": "只有标题", "back": "最小输入没有 tags。", "tags": []}
    assert pf["preview"]["text"] == EXAMPLES["packs"]["flashcard"]["samples"]["smp_minimal"]["preview_text"]
    # re-enable is idempotent (no rewrite)
    before = _tree(root)
    cur_digest = json.loads((root / "form-packs" / "enabled.json").read_text(encoding="utf-8"))["enabled_digest"]
    again = _ok(_cli(root, "enable", "fpk_faq_pack", "--version", "1.0.0"), "nf-form-pack-operation.schema.json")
    assert again["changed"] is False and again["enabled"] is True and again["enabled_digest"] == cur_digest
    assert _tree(root) == before
    vr = _ok(_cli(root, "verify"), "nf-form-pack-verify.schema.json")
    assert vr["verified"] is True and vr["counts"] == {"installed": 2, "enabled": 2, "checked_samples": 3}
    assert _err(_cli(root, "project", "--kind", "no_such_kind"), "NF-FPK-006")


# --------------------------------------------------------------------------- T11 disable blocks / re-enable
def test_11_disable_blocks_project_and_reenable_restores(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _setup_both(root, tmp_path)
    _ok(_cli(root, "enable", "fpk_faq_pack", "--version", "1.0.0"))
    _ok(_cli(root, "enable", "fpk_flashcard"))
    before = _tree(root)
    dis = _ok(_cli(root, "disable", "fpk_faq_pack", "--version", "1.0.0"), "nf-form-pack-operation.schema.json")
    assert dis["action"] == "disable" and dis["changed"] is True and dis["enabled"] is False
    assert dis["operation_digest"] == digest({k: v for k, v in dis.items() if k != "operation_digest"})
    reg = json.loads((root / "form-packs" / "enabled.json").read_text(encoding="utf-8"))
    _schema("nf-form-pack-enabled.schema.json", reg)
    assert reg["enabled"] == [{"pack_id": "fpk_flashcard", "version": "1.0.0", "form_kind": "flashcard",
                               "pack_digest": EXAMPLES["packs"]["flashcard"]["pack_digest"]}]
    assert reg["enabled_digest"] == dis["enabled_digest"] != ""
    # disabled kind unusable, zero write; other kind still works
    after_disable = _tree(root)
    env = _err(_cli(root, "project", "--kind", "faq_list"), "NF-FPK-006")
    assert "faq_list" in env["error"]["message"]
    assert _tree(root) == after_disable
    pf = _ok(_cli(root, "project", "--kind", "flashcard"))
    assert pf["output"] == _manifest("flashcard")["samples"][0]["expected_output"]
    lib = _ok(_cli(root, "list"))
    assert lib["counts"] == {"installed": 2, "enabled": 1}
    assert {p["pack_id"]: p["enabled"] for p in lib["packs"]} == {"fpk_faq_pack": False, "fpk_flashcard": True}
    # repeat disable -> changed=false, no rewrite
    dis2 = _ok(_cli(root, "disable", "fpk_faq_pack", "--version", "1.0.0"), "nf-form-pack-operation.schema.json")
    assert dis2["changed"] is False and dis2["enabled"] is False and dis2["enabled_digest"] == dis["enabled_digest"]
    assert _tree(root) == after_disable
    # invalid disable targets -> 002 zero write
    assert _err(_cli(root, "disable", "fpk_nope"), "NF-FPK-002")
    assert _err(_cli(root, "disable", "fpk_faq_pack", "--version", "9.9.9"), "NF-FPK-002")
    assert _tree(root) == after_disable
    # re-enable restores the kind
    en = _ok(_cli(root, "enable", "fpk_faq_pack", "--version", "1.0.0"), "nf-form-pack-operation.schema.json")
    assert en["changed"] is True and en["enabled"] is True
    proj = _ok(_cli(root, "project", "--kind", "faq_list"))
    assert proj["output"] == _manifest("faq")["samples"][0]["expected_output"]
    # disable everything -> empty enabled list, verify still ok
    assert _ok(_cli(root, "disable", "fpk_faq_pack", "--version", "1.0.0"))["changed"] is True
    dlast = _ok(_cli(root, "disable", "fpk_flashcard"), "nf-form-pack-operation.schema.json")
    assert dlast["changed"] is True and dlast["enabled_digest"] == digest({"schema": "nf-form-pack-enabled/1", "enabled": []})
    for kind in ("faq_list", "flashcard"):
        _err(_cli(root, "project", "--kind", kind), "NF-FPK-006")
    lib0 = _ok(_cli(root, "list"))
    assert lib0["counts"] == {"installed": 2, "enabled": 0} and lib0["enabled"] == []
    vr = _ok(_cli(root, "verify"), "nf-form-pack-verify.schema.json")
    assert vr["verified"] is True and vr["counts"] == {"installed": 2, "enabled": 0, "checked_samples": 3}
    assert _tree(root) != before


# --------------------------------------------------------------------------- T12 no core edits: brand-new kind from manifest only
def test_12_new_kind_needs_only_manifest_no_core_changes(tmp_path: Path) -> None:
    for fname in CORE_MODULES:
        text = (CLI_DIR / "nf_app" / fname).read_text(encoding="utf-8")
        for name in ("faq_list", "flashcard", "release_checklist"):
            assert name not in text, (fname, name)
    manifest = {
        "schema": "nf-form-pack/1", "id": "fpk_release_checklist", "name": "发布清单", "version": "1.0.0",
        "form_kind": "release_checklist", "publisher": "third-party:fixture-author",
        "description": "测试用全新形态：只用 manifest 声明 output_schema/projection/samples/preview，不改任何 Python。",
        "output_schema": {
            "type": "object", "additionalProperties": False,
            "required": ["title", "steps", "done_count"],
            "properties": {
                "title": {"type": "string", "minLength": 1},
                "steps": {"type": "array", "minItems": 1, "items": {"type": "string", "minLength": 1}},
                "done_count": {"type": "integer", "minimum": 1},
            },
        },
        "projection": {"kind": "declarative-v1", "fields": [
            {"name": "title", "node": {"op": "template", "template": "发布清单：{{/name}}"}},
            {"name": "steps", "node": {"op": "map", "path": "/tasks", "where": {"path": "/done", "equals": True},
                                       "item": {"op": "template", "template": "✓ {{/text}}"}}},
            {"name": "done_count", "node": {"op": "count", "path": "/tasks", "where": {"path": "/done", "equals": True}}},
        ]},
        "samples": [{
            "id": "smp_basic",
            "input": {"name": "星桥 3.0", "tasks": [
                {"text": "写发布稿", "done": True}, {"text": "内部演练", "done": False},
                {"text": "上线检查", "done": True}]},
            "expected_output": {"title": "发布清单：星桥 3.0", "steps": ["✓ 写发布稿", "✓ 上线检查"], "done_count": 2},
        }],
        "preview": {"title": "发布清单预览", "template": "{{/title}} · 已完成 {{/done_count}} 项：{{/steps}}"},
    }
    manifest["samples"][0]["expected_digest"] = digest(manifest["samples"][0]["expected_output"])
    _resign(manifest)
    pack = tmp_path / "new-author-pack"
    _writej(pack / "manifest.json", manifest)
    root = tmp_path / "root12"
    src_before = _src_snapshot()
    fx_before = _tree(FX_DIR)
    # validate -> preview -> install -> enable -> project: all driven by manifest data only
    val = _ok(_cli(root, "validate", str(pack)), "nf-form-pack-validation.schema.json")
    assert val["form_kind"] == "release_checklist" and val["pack_digest"] == manifest["pack_digest"]
    pv = _ok(_cli(root, "preview", str(pack)), "nf-form-pack-preview.schema.json")
    assert pv["form_kind"] == "release_checklist" and pv["output"] == manifest["samples"][0]["expected_output"]
    assert pv["preview"]["text"] == '发布清单：星桥 3.0 · 已完成 2 项：["✓ 写发布稿","✓ 上线检查"]'
    assert not root.exists()
    assert _err(_cli(root, "project", "--kind", "release_checklist"), "NF-FPK-006")
    ins = _install_ok(root, pack)
    assert ins["pack_id"] == "fpk_release_checklist" and ins["form_kind"] == "release_checklist"
    assert not (root / "form-packs" / "enabled.json").exists()
    _err(_cli(root, "project", "--kind", "release_checklist"), "NF-FPK-006")
    en = _ok(_cli(root, "enable", "fpk_release_checklist", "--version", "1.0.0"), "nf-form-pack-operation.schema.json")
    assert en["changed"] is True and en["form_kind"] == "release_checklist"
    proj = _ok(_cli(root, "project", "--kind", "release_checklist"), "nf-form-pack-projection.schema.json")
    assert proj["form_kind"] == "release_checklist" and proj["output"] == manifest["samples"][0]["expected_output"]
    assert proj["preview"]["text"] == '发布清单：星桥 3.0 · 已完成 2 项：["✓ 写发布稿","✓ 上线检查"]'
    assert proj["pack_id"] == "fpk_release_checklist" and proj["pack_digest"] == manifest["pack_digest"]
    Draft202012Validator(manifest["output_schema"]).validate(proj["output"])
    vr = _ok(_cli(root, "verify"), "nf-form-pack-verify.schema.json")
    assert vr["verified"] is True and vr["counts"] == {"installed": 1, "enabled": 1, "checked_samples": 1}
    # disable stops the brand-new kind
    _ok(_cli(root, "disable", "fpk_release_checklist", "--version", "1.0.0"))
    _err(_cli(root, "project", "--kind", "release_checklist"), "NF-FPK-006")
    # no Python source changed/added in app/cli/nf_app, fixtures untouched; only store files under root
    assert _src_snapshot() == src_before
    assert _tree(FX_DIR) == fx_before
    assert all(k.startswith("form-packs/") for k in _tree(root))
    # outputs are exactly the sample outputs (projection is data, not code)
    assert root.is_dir()


# --------------------------------------------------------------------------- T13 tamper fail-closed
def test_13_tamper_pack_records_registry_fail_closed_and_recover(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _setup_both(root, tmp_path)
    _ok(_cli(root, "enable", "fpk_faq_pack", "--version", "1.0.0"))
    _ok(_cli(root, "enable", "fpk_flashcard"))
    baseline = _tree(root)
    rec_rel = "form-packs/installed/fpk_faq_pack@1.0.0.json"
    rec_path = root / rec_rel
    rec_bytes = rec_path.read_bytes()
    # (a) installed record manifest changed without re-sign -> every reader fail-closed 003, zero write
    tampered = json.loads(rec_bytes.decode("utf-8"))
    tampered["manifest"]["description"] = "被人改过的描述"
    _writej(rec_path, tampered)
    ttree = _tree(root)
    for args in (("list",), ("show", "fpk_faq_pack"), ("verify",), ("project", "--kind", "faq_list"),
                 ("enable", "fpk_flashcard"), ("disable", "fpk_faq_pack")):
        env = _err(_cli(root, *args), "NF-FPK-003")
        assert "篡改" in env["error"]["message"] or "损坏" in env["error"]["message"]
        if args == ("verify",):
            _schema("nf-form-pack-verify.schema.json", env["result"])
            assert env["result"]["verified"] is False and env["result"]["issues"]
            assert env["result"]["issues"][0]["kind"] == "tamper"
            assert env["result"]["issues"][0]["message"]
            assert env["result"]["verify_digest"] == digest({k: v for k, v in env["result"].items() if k != "verify_digest"})
        assert _tree(root) == ttree, ("tamper read/write must be zero-write", args)
    # flashcard project only depends on its own record -> still usable
    assert _ok(_cli(root, "project", "--kind", "flashcard"))["form_kind"] == "flashcard"
    rec_path.write_bytes(rec_bytes)
    assert _tree(root) == baseline
    # (b) record_digest itself changed -> 003
    obj = json.loads(rec_bytes.decode("utf-8"))
    obj["record_digest"] = "0" * 64
    _writej(rec_path, obj)
    _err(_cli(root, "verify"), "NF-FPK-003")
    _err(_cli(root, "list"), "NF-FPK-003")
    rec_path.write_bytes(rec_bytes)
    # (c) re-signed record but stale manifest.pack_digest -> 003
    obj = json.loads(rec_bytes.decode("utf-8"))
    obj["manifest"]["description"] = "改了描述并重算 record_digest，但 manifest 没重签"
    obj["record_digest"] = digest({k: v for k, v in obj.items() if k != "record_digest"})
    _writej(rec_path, obj)
    env = _err(_cli(root, "verify"), "NF-FPK-003")
    assert "pack_digest" in env["error"]["message"]
    rec_path.write_bytes(rec_bytes)
    # (d) source manifest tampering -> validate/preview 003 (not silently accepted); zero write
    src_pack = tmp_path / "tampered-source"
    m = _manifest("faq")
    m["description"] = "源 manifest 被改未重签"
    _writej(src_pack / "manifest.json", m)
    sbefore = _tree(src_pack)
    for args in (("validate", str(src_pack)), ("preview", str(src_pack))):
        env = _err(_cli(tmp_path / "never", *args), "NF-FPK-003")
        assert "pack_digest" in env["error"]["message"]
    assert _tree(src_pack) == sbefore and not (tmp_path / "never").exists()
    # (e) enabled registry tampered without re-sign -> 003 on list/project/verify/show/enable/disable
    en_path = root / "form-packs" / "enabled.json"
    en_bytes = en_path.read_bytes()
    en = json.loads(en_bytes.decode("utf-8"))
    en["enabled"][0]["form_kind"] = "hacked_kind"
    _writej(en_path, en)
    etree = _tree(root)
    for args in (("list",), ("project", "--kind", "faq_list"), ("verify",), ("show", "fpk_faq_pack"),
                 ("enable", "fpk_flashcard"), ("disable", "fpk_faq_pack")):
        _err(_cli(root, *args), "NF-FPK-003")
        assert _tree(root) == etree
    en2 = json.loads(en_bytes.decode("utf-8"))
    en2["enabled_digest"] = "f" * 64
    _writej(en_path, en2)
    _err(_cli(root, "verify"), "NF-FPK-003")
    en_path.write_bytes(en_bytes)
    assert _tree(root) == baseline
    # (f) consistently re-signed enabled registry pointing to a different digest -> 003 on project/verify
    forged = json.loads(en_bytes.decode("utf-8"))
    forged["enabled"][0]["pack_digest"] = "a" * 64
    forged["enabled_digest"] = digest({"schema": "nf-form-pack-enabled/1", "enabled": forged["enabled"]})
    _writej(en_path, forged)
    _err(_cli(root, "project", "--kind", "faq_list"), "NF-FPK-003")
    env = _err(_cli(root, "verify"), "NF-FPK-003")
    assert env["result"]["verified"] is False
    en_path.write_bytes(en_bytes)
    # (g) extra stray json in installed dir -> 003 (closed store); remove -> recovered
    stray = root / "form-packs" / "installed" / "stray.json"
    stray.write_bytes(b"{}\n")
    _err(_cli(root, "list"), "NF-FPK-003")
    _err(_cli(root, "verify"), "NF-FPK-003")
    _err(_cli(root, "project", "--kind", "faq_list"), "NF-FPK-003")
    stray.unlink()
    # (h) fully restored: verify passes and project works again
    assert _tree(root) == baseline
    vr = _ok(_cli(root, "verify"), "nf-form-pack-verify.schema.json")
    assert vr["verified"] is True and vr["issues"] == []
    assert vr["counts"] == {"installed": 2, "enabled": 2, "checked_samples": 3}
    assert vr["verify_digest"] == digest({k: v for k, v in vr.items() if k != "verify_digest"})
    assert _ok(_cli(root, "project", "--kind", "faq_list"))["output"] == _manifest("faq")["samples"][0]["expected_output"]


# --------------------------------------------------------------------------- T14 conflict/version/human/help/perf/regression/LF
def test_14_conflicts_upgrade_human_help_perf_regression_and_lf(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    _install_ok(root, FAQ_DIR, AT0)
    _ok(_cli(root, "enable", "fpk_faq_pack", "--version", "1.0.0"))

    def v11(m):
        m["version"] = "1.1.0"
        m["projection"]["fields"][0]["node"]["template"] = "{{/title}} · FAQ v1.1"
        m["samples"][0]["expected_output"]["heading"] = "星桥 3.0 发布 · FAQ v1.1"
        m["samples"][0]["expected_digest"] = digest(m["samples"][0]["expected_output"])

    p11 = _new_pack(tmp_path, "faq110", mutate=v11)
    _ok(_cli(root, "validate", str(p11)), "nf-form-pack-validation.schema.json")
    ins11 = _install_ok(root, p11, "2026-12-19T12:00:02Z")
    assert ins11["version"] == "1.1.0" and ins11["idempotent"] is False
    lib = _ok(_cli(root, "list"), "nf-form-pack-library.schema.json")
    assert lib["counts"] == {"installed": 2, "enabled": 1}
    assert [(p["version"], p["enabled"]) for p in lib["packs"]] == [("1.0.0", True), ("1.1.0", False)]
    before = _tree(root)
    # enabling a second version of the same form_kind conflicts (005) while 1.0.0 enabled; zero write
    env = _err(_cli(root, "enable", "fpk_faq_pack", "--version", "1.1.0"), "NF-FPK-005")
    assert "faq_list" in env["error"]["message"] and "disable" in env["error"]["message"]
    assert _err(_cli(root, "enable", "fpk_faq_pack"), "NF-FPK-001")
    assert _err(_cli(root, "disable", "fpk_faq_pack"), "NF-FPK-001")
    assert _err(_cli(root, "disable", "fpk_faq_pack", "--version", "9.9.9"), "NF-FPK-002")
    assert _tree(root) == before
    # upgrade = disable old + enable new; project now uses 1.1.0 manifest (new heading)
    _ok(_cli(root, "disable", "fpk_faq_pack", "--version", "1.0.0"))
    _err(_cli(root, "project", "--kind", "faq_list"), "NF-FPK-006")
    en11 = _ok(_cli(root, "enable", "fpk_faq_pack", "--version", "1.1.0"), "nf-form-pack-operation.schema.json")
    assert en11["changed"] is True and en11["version"] == "1.1.0"
    pj = _ok(_cli(root, "project", "--kind", "faq_list"), "nf-form-pack-projection.schema.json")
    assert pj["version"] == "1.1.0" and pj["output"]["heading"] == "星桥 3.0 发布 · FAQ v1.1"
    # same id+version different digest -> 005, zero write, installed bytes untouched
    def conflicting(m):
        m["version"] = "1.1.0"
        m["projection"]["fields"][0]["node"]["template"] = "{{/title}} · FAQ v1.1 EVIL"
        m["samples"][0]["expected_output"]["heading"] = "星桥 3.0 发布 · FAQ v1.1 EVIL"
        m["samples"][0]["expected_digest"] = digest(m["samples"][0]["expected_output"])

    pconf = _new_pack(tmp_path, "faq110-conflict", mutate=conflicting)
    snap = _tree(root)
    env = _err(_cli(root, "install", str(pconf), "--confirm", "--at", AT0), "NF-FPK-005")
    assert "版本冲突" in env["error"]["message"] and "fpk_faq_pack@1.1.0" in env["error"]["message"]
    assert _tree(root) == snap
    assert _ok(_cli(root, "project", "--kind", "faq_list"))["output"]["heading"] == "星桥 3.0 发布 · FAQ v1.1"
    # different pack id claiming the same form_kind: install ok, enable conflicts until old disabled
    def alt(m):
        m["id"] = "fpk_faq_alt"
        m["name"] = "发布问答列表（另一发布者）"
        m["publisher"] = "third-party:another"

    palt = _new_pack(tmp_path, "faq-alt", mutate=alt)
    ins_alt = _install_ok(root, palt, "2026-12-19T12:00:03Z")
    assert ins_alt["pack_id"] == "fpk_faq_alt"
    snap = _tree(root)
    _err(_cli(root, "enable", "fpk_faq_alt"), "NF-FPK-005")
    assert _tree(root) == snap
    _ok(_cli(root, "disable", "fpk_faq_pack", "--version", "1.1.0"))
    _ok(_cli(root, "enable", "fpk_faq_alt"), "nf-form-pack-operation.schema.json")
    pja = _ok(_cli(root, "project", "--kind", "faq_list"))
    assert pja["pack_id"] == "fpk_faq_alt" and pja["output"]["heading"] == "星桥 3.0 发布 · FAQ"
    assert _ok(_cli(root, "verify"), "nf-form-pack-verify.schema.json")["counts"]["enabled"] == 1

    # ---------- human mode for all verbs on a fresh root
    hroot = tmp_path / "human-root"
    def human_ok(*args: str) -> str:
        res = _cli(hroot, *args, human=True)
        assert res.returncode == 0, (args, res.stderr[:800], res.stdout[:400])
        return res.stdout

    out = human_ok("validate", str(FAQ_DIR))
    assert "form-pack validate" in out and "fpk_faq_pack@1.0.0" in out and "faq_list" in out and "validation_digest=" in out
    out = human_ok("preview", str(FAQ_DIR))
    assert "form-pack preview" in out and "FAQ 列表预览" in out and "何时发布？" in out and "preview_digest=" in out
    out = human_ok("install", str(FAQ_DIR), "--confirm", "--at", AT0)
    assert "form-pack install" in out and "idempotent=false" in out and "form-packs/installed/fpk_faq_pack@1.0.0.json" in out
    out = human_ok("list")
    assert "form-pack list" in out and "installed=1" in out and "enabled=0" in out and "available" in out
    out = human_ok("show", "fpk_faq_pack")
    assert "form-pack show" in out and "publisher=third-party:星桥社区" in out and "enabled=false" in out
    out = human_ok("enable", "fpk_faq_pack", "--version", "1.0.0")
    assert "form-pack enable" in out and "changed=true" in out and "enabled=true" in out
    out = human_ok("project", "--kind", "faq_list")
    assert "form-pack project" in out and "何时发布？" in out and "projection_digest=" in out
    out = human_ok("disable", "fpk_faq_pack", "--version", "1.0.0")
    assert "form-pack disable" in out and "changed=true" in out and "enabled=false" in out
    out = human_ok("verify")
    assert "form-pack verify" in out and "verified=true" in out and "installed=1" in out
    # help lists all verbs; subcommand help works
    hp = run_cli("form-pack", "--help")
    assert hp.returncode == 0
    for verb in VERBS:
        assert verb in hp.stdout, verb
    assert "V7-40" in hp.stdout
    hv = run_cli("form-pack", "install", "--help")
    assert hv.returncode == 0 and "--confirm" in hv.stdout

    # ---------- performance (in-process, warm)
    t0 = time.perf_counter()
    for _ in range(20):
        fp.validate(str(FAQ_DIR))
    dt_validate = time.perf_counter() - t0
    t0 = time.perf_counter()
    for _ in range(20):
        fp.project(root, "faq_list")
    dt_project = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_40_e2e.dt_validate.max", budget_ms=5000.0, metric="max", samples_ms=[(dt_validate) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_40_e2e.dt_project.max", budget_ms=5000.0, metric="max", samples_ms=[(dt_project) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    _ok(_cli(tmp_path / "perf-root", "validate", str(FAQ_DIR)))
    perf_results.append(perf_gate.check_samples("v7_40_e2e.elapsed_t0.max", budget_ms=15000.0, metric="max", samples_ms=[(time.perf_counter() - t0) * 1000.0], environment=_perf_env))

    # ---------- regression: prior pure-Python command help still works
    mh = run_cli("multiform", "--help")
    assert mh.returncode == 0 and "multiform" in mh.stdout
    fh = run_cli("form-consistency", "--help")
    assert fh.returncode == 0 and "form-consistency" in fh.stdout

    # ---------- LF / UTF-8 no BOM on all new or modified task text files
    new_files = [
        CLI_DIR / "nf_app" / "form_pack.py", CLI_DIR / "nf_app" / "commands" / "form_pack_cmd.py",
        REPO / "app" / "tests" / "test_v7_40_e2e.py", CLI_DOC, PLAN_DOC,
        FX_DIR / "examples.json", FAQ_DIR / "manifest.json", FC_DIR / "manifest.json",
    ] + [SCHEMA_DIR_FP / n for n in SCHEMA_FILES]
    for path in new_files:
        raw = path.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), path
        assert b"\r" not in raw and raw.endswith(b"\n"), path
        raw.decode("utf-8")
    # whole fixture/schema dirs contain no CR
    for base in (FX_DIR, SCHEMA_DIR_FP):
        for p in base.rglob("*"):
            if p.is_file() and p.suffix in (".json", ".md", ".txt"):
                assert b"\r" not in p.read_bytes(), p
    perf_gate.enforce(perf_results)
