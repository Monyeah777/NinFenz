"""V7-81 完整方言（x-schema-dialect=full）schema 生成器专项测试。

覆盖：number/array/嵌套 object/$defs 本地 $ref/递归/oneOf/anyOf/allOf/format 实际校验/
additionalProperties schema|false/patternProperties/propertyNames/min-max-exclusive-multipleOf/
min-maxItems/uniqueItems/contains/min-maxLength/pattern/enum/const/default/examples；
四件 + form-html 递归一致、确定性、fixture 逐字节、漂移/篡改/陈旧/重生成；源 schema 拒绝矩阵与 canonical；
types 可导入且 _required/_optional 反映；validator 嵌套精确 path 且与 jsonschema 对账；HTML 转义/template/legend；
docs 完整；CLI 全流程与 hygiene。旧 V7-81 14 道仍由 test_v7_81_e2e.py 覆盖。
"""
from __future__ import annotations

import ast
import copy
import importlib.util
import json
import re
import shutil
import sys
import typing
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, SCHEMA_DIR, run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import schema_gen as sg  # noqa: E402
from nf_app import schema_gen_html as sgh  # noqa: E402
from nf_app.canonical import canonical_bytes, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402

FX = FIXTURES / "schema_gen_full"
PROJECT = FX / "release_plan"
SOURCE = PROJECT / "schema.json"
GEN = PROJECT / "generated"
SCHEMA_ROOT = SCHEMA_DIR / "schema_gen"
SRC_MODULE = CLI_DIR / "nf_app" / "schema_gen.py"
HTML_MODULE = CLI_DIR / "nf_app" / "schema_gen_html.py"
TEST_FILE = Path(__file__).resolve()
NL = b"\n"
BOM = b"\xef\xbb\xbf"
BT = chr(96)
BT3 = BT * 3
ARTIFACTS = ["types.py", "validator.py", "form.json", "docs.md"]
EXPECTED_ORDER = [
    "title", "slug", "priority", "weight", "status", "schema_version", "email", "website",
    "request_id", "launch_date", "created_at", "daily_time", "match_rule", "ip_address",
    "ipv6_address", "host", "tags", "attachments", "notify", "matrix", "tree", "contact",
    "external_id", "badge", "billing", "scores", "labels", "owner", "author", "nullable_note",
]
VALIDATORS: dict = {}


def _v(name: str):
    v = VALIDATORS.get(name)
    if v is None:
        v = Draft202012Validator(loads_strict((SCHEMA_ROOT / name).read_bytes()))
        VALIDATORS[name] = v
    return v


def _validate(name: str, value: object) -> None:
    errs = sorted(_v(name).iter_errors(value), key=lambda e: list(e.path))
    assert not errs, "%s 校验失败: %s" % (name, "; ".join(e.message + " at /" + "/".join(str(p) for p in e.path) for e in errs[:4]))


def _invalid(name: str, value: object) -> None:
    assert not _v(name).is_valid(value), "schema %s 不应接受该坏形状: %s" % (name, str(value)[:300])


def _schema() -> dict:
    return sg._loads_relaxed(SOURCE.read_bytes())


def _digest() -> str:
    return sha256_hex(SOURCE.read_bytes())


def _write_canonical_full(path: Path, obj) -> None:
    path.write_bytes(sg._canonical_lf_full(obj))


def _copy_project(tmp_path: Path, name: str = "proj") -> Path:
    dst = tmp_path / name
    shutil.copytree(PROJECT, dst)
    return dst


def _load_module(path: Path, name: str, register: bool = False):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    old = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    if register:
        sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = old
    return mod


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"}


def _err(errs: list[dict], path: str, keyword: str) -> dict | None:
    for e in errs:
        if e["path"] == path and e["keyword"] == keyword:
            return e
    return None


def _assert_errors_shape(errs: list[dict]) -> None:
    for e in errs:
        assert set(e) == {"path", "keyword", "message"}, e
        assert isinstance(e["path"], str) and (e["path"] == "" or e["path"].startswith("/")), e
        assert isinstance(e["keyword"], str) and e["keyword"] and isinstance(e["message"], str) and e["message"], e


def _set(data, path, value):
    cur = data
    for key in path[:-1]:
        cur = cur[key]
    cur[path[-1]] = value


def _drop(data, path):
    cur = data
    for key in path[:-1]:
        cur = cur[key]
    cur.pop(path[-1], None)


# ---------------------------------------------------------------- T01 fixture/meta/deterministic
def test_full_fixture_source_meta_deterministic_bytes(tmp_path: Path) -> None:
    raw = SOURCE.read_bytes()
    assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL)
    src = sg._loads_relaxed(raw)
    assert sg._canonical_lf_full(src) == raw, "full 方言 source 必须是允许 number 的 canonical JSON+LF"
    assert src["x-schema-dialect"] == "full" and "$defs" in src
    assert {"TreeNode", "Attachment", "Person"} <= set(src["$defs"])
    digest = sha256_hex(raw)
    model = sg.compile_schema(src)
    assert model["dialect"] == "full" and model["class_name"] == "ReleasePlan"
    assert [f["name"] for f in model["fields"]] == EXPECTED_ORDER
    assert len(model["fields"]) == 30
    assert model["required"] == ["title", "slug", "priority", "status", "email", "tags"]
    _validate("nf-declarative-schema-source.schema.json", src)
    bad = copy.deepcopy(src)
    bad["properties"]["title"]["oneOf"] = []
    _invalid("nf-declarative-schema-source.schema.json", bad)
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted([
        "nf-declarative-schema-source.schema.json", "nf-schema-gen-manifest.schema.json",
        "nf-schema-gen-form.schema.json", "nf-schema-gen-generate.schema.json",
        "nf-schema-gen-report.schema.json", "nf-schema-gen-show.schema.json",
        "nf-schema-gen-validate.schema.json", "nf-schema-gen-form-html.schema.json",
    ]), "不新增 schema json 文件（T01 名单保持 8 个）"
    manifest = loads_strict((GEN / "manifest.json").read_bytes())
    assert manifest["source_sha256"] == digest and manifest["source_digest"] == digest
    assert manifest["source_bytes"] == len(raw) and manifest["id"] == src["$id"]
    assert manifest["_generated"] == sg.marker(digest)
    assert manifest["artifacts"] == [
        {"kind": k, "path": n, "sha256": sha256_hex((GEN / n).read_bytes()), "bytes": len((GEN / n).read_bytes())}
        for k, n in zip(["types", "validator", "form", "docs"], ARTIFACTS)
    ]
    for name in ARTIFACTS:
        data = (GEN / name).read_bytes()
        assert not data.startswith(BOM) and b"\r" not in data and data.endswith(NL), name
        if name == "form.json":
            obj = sg._loads_relaxed(data)
            assert sg._canonical_lf_full(obj) == data
            assert obj["_generated"] == sg.marker(digest) and obj["dialect"] == "full"
            _validate("nf-schema-gen-form.schema.json", obj)
        else:
            first = data.split(b"\n", 1)[0].decode("utf-8")
            assert sg.marker(digest) in first, (name, first)
            assert b"generated_at" not in data and b"timestamp" not in data.lower(), name
    # 投影 schema 与运行结果形状均通过各自 closed schema
    proj = _copy_project(tmp_path)
    snap = _tree(proj)
    r = sg.generate(project=str(proj))
    assert r["dry_run"] is True and r["changed"] is False and r["already"] is True and r["written"] == []
    assert _tree(proj) == snap
    r2 = sg.generate(project=str(proj), write=True)
    assert r2["already"] is True and r2["changed"] is False and r2["written"] == []
    chk = sg.check(project=str(proj))
    _validate("nf-schema-gen-report.schema.json", chk)
    assert chk["state"] == "current" and chk["verified"] is True
    ver = sg.verify(project=str(proj))
    assert ver["state"] == "current" and ver["verified"] is True
    show = sg.show(project=str(proj))
    _validate("nf-schema-gen-show.schema.json", show)
    assert show["state"] == "current" and show["source"]["field_count"] == 30
    show_body = {k: v for k, v in show.items() if k != "show_digest"}
    assert show["show_digest"] == sha256_hex(sg._canonical_lf_full(show_body))
    vres = sg.validate_data(project=str(proj), data=json.dumps(src["examples"][0], ensure_ascii=False).encode("utf-8"))
    _validate("nf-schema-gen-validate.schema.json", vres)
    assert vres["valid"] is True and vres["errors"] == []
    # 另一目录从同源重建逐字节一致（无路径/时间依赖）
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    shutil.copy2(SOURCE, fresh / "schema.json")
    r3 = sg.generate(project=str(fresh), write=True)
    assert r3["changed"] is True and r3["written"] == ARTIFACTS + ["manifest.json"]
    for name in ARTIFACTS + ["manifest.json"]:
        assert (fresh / "generated" / name).read_bytes() == (GEN / name).read_bytes(), name


# ---------------------------------------------------------------- T02 generated validator
def test_full_generated_validator_nested_paths_formats_reference(tmp_path: Path) -> None:
    proj = _copy_project(tmp_path)
    ast_tree = ast.parse((proj / "generated" / "validator.py").read_bytes())
    for node in ast.walk(ast_tree):
        if isinstance(node, ast.Import):
            assert [a.name for a in node.names] == ["re"]
        elif isinstance(node, ast.ImportFrom):
            raise AssertionError("完整方言 validator.py 不得 from-import: %s" % node.module)
    vmod = _load_module(proj / "generated" / "validator.py", "nf_full_t02_validator")
    assert vmod.SOURCE_DIGEST == _digest() and vmod.SCHEMA_ID == "nf-generated:release-plan"
    src = _schema()
    ref = Draft202012Validator(src, format_checker=Draft202012Validator.FORMAT_CHECKER)
    base = copy.deepcopy(src["examples"][0])
    assert vmod.validate(base) == [] and vmod.is_valid(base) is True and vmod.errors(base) == []
    assert vmod.validate(src["examples"][1]) == []
    assert vmod.validate([])[0] == {"path": "", "keyword": "type", "message": "值必须是 object"}

    cases = [
        ("missing_required", lambda d: d.pop("title"), "/title", "required"),
        ("nested_required", lambda d: d["author"].pop("name"), "/author/name", "required"),
        ("nested_type", lambda d: _set(d, ["author", "name"], 3), "/author/name", "type"),
        ("nested_enum", lambda d: _set(d, ["author", "prefs", "timezone"], "Mars"), "/author/prefs/timezone", "enum"),
        ("tag_pattern", lambda d: _set(d, ["tags", 1], "BAD!"), "/tags/1", "pattern"),
        ("tag_item_type", lambda d: _set(d, ["tags", 0], 5), "/tags/0", "type"),
        ("attachment_maximum", lambda d: _set(d, ["attachments", 0, "size"], 2000000), "/attachments/0/size", "maximum"),
        ("attachment_extra", lambda d: _set(d, ["attachments", 0, "extra"], 1), "/attachments/0/extra", "additionalProperties"),
        ("author_extra", lambda d: _set(d, ["author", "extra"], 1), "/author/extra", "additionalProperties"),
        ("scores_maximum", lambda d: _set(d, ["scores", "quality"], 101), "/scores/quality", "maximum"),
        ("scores_propertyNames", lambda d: _set(d, ["scores", "Bad-Key"], 1), "/scores", "propertyNames"),
        ("scores_value_type", lambda d: _set(d, ["scores", "quality"], "high"), "/scores/quality", "type"),
        ("labels_minLength", lambda d: _set(d, ["labels", "area"], ""), "/labels/area", "minLength"),
        ("labels_extra_key", lambda d: _set(d, ["labels", "BadKey"], "x"), "/labels/BadKey", "additionalProperties"),
        ("tags_minItems", lambda d: _set(d, ["tags"], []), "/tags", "minItems"),
        ("tags_uniqueItems", lambda d: _set(d, ["tags"], ["a", "a"]), "/tags", "uniqueItems"),
        ("matrix_maxItems", lambda d: _set(d, ["matrix"], [[1], [2], [3], [4]]), "/matrix", "maxItems"),
        ("matrix_inner_maximum", lambda d: _set(d, ["matrix", 0, 0], 12), "/matrix/0/0", "maximum"),
        ("notify_minContains", lambda d: _set(d, ["notify"], ["bob", "carol"]), "/notify", "minContains"),
        ("notify_maxContains", lambda d: _set(d, ["notify"], ["@a", "@b", "@c"]), "/notify", "maxContains"),
        ("tree_deep_type", lambda d: _set(d, ["tree"], {"name": "root", "children": [{"name": "c", "children": [{"name": 5}]}]}),
         "/tree/children/0/children/0/name", "type"),
        ("tree_deep_required", lambda d: _set(d, ["tree"], {"name": "root", "children": [{"name": "c", "children": [{}]}]}),
         "/tree/children/0/children/0/name", "required"),
        ("person_recursive_anyOf", lambda d: _set(d, ["owner"], {"name": "Alice", "mentor": {"name": "M", "mentor": {}}}),
         "/owner/mentor", "anyOf"),
        ("contact_oneOf", lambda d: _set(d, ["contact"], {"kind": "email", "value": "bad"}), "/contact", "oneOf"),
        ("external_anyOf", lambda d: _set(d, ["external_id"], 0), "/external_id", "anyOf"),
        ("badge_pattern", lambda d: _set(d, ["badge"], "rel-20"), "/badge", "pattern"),
        ("billing_city_required", lambda d: _drop(d, ["billing", "city"]), "/billing/city", "required"),
        ("billing_line_minimum", lambda d: _set(d, ["billing", "line_items", 0, "qty"], 0), "/billing/line_items/0/qty", "minimum"),
        ("billing_line_extra", lambda d: _set(d, ["billing", "line_items", 0, "extra"], 1), "/billing/line_items/0/extra", "additionalProperties"),
        ("weight_multipleOf", lambda d: _set(d, ["weight"], 3.7), "/weight", "multipleOf"),
        ("weight_maximum", lambda d: _set(d, ["weight"], 200.0), "/weight", "maximum"),
        ("weight_minimum", lambda d: _set(d, ["weight"], 0.25), "/weight", "minimum"),
        ("priority_integer_type", lambda d: _set(d, ["priority"], 2.5), "/priority", "type"),
        ("priority_maximum", lambda d: _set(d, ["priority"], 9), "/priority", "maximum"),
        ("const_mismatch", lambda d: _set(d, ["schema_version"], "v1"), "/schema_version", "const"),
        ("nullable_type", lambda d: _set(d, ["nullable_note"], 5), "/nullable_note", "type"),
        ("nullable_maxLength", lambda d: _set(d, ["nullable_note"], "x" * 101), "/nullable_note", "maxLength"),
        ("root_extra", lambda d: _set(d, ["extra"], 1), "/extra", "additionalProperties"),
        ("slug_pattern", lambda d: _set(d, ["slug"], "Bad Slug"), "/slug", "pattern"),
        ("title_minLength", lambda d: _set(d, ["title"], "A"), "/title", "minLength"),
        ("title_maxLength", lambda d: _set(d, ["title"], "x" * 61), "/title", "maxLength"),
        ("weight_type", lambda d: _set(d, ["weight"], "1.5"), "/weight", "type"),
        ("tags_type", lambda d: _set(d, ["tags"], "x"), "/tags", "type"),
        ("format_email", lambda d: _set(d, ["email"], "not-an-email"), "/email", "format"),
        ("format_uri", lambda d: _set(d, ["website"], "not a uri"), "/website", "format"),
        ("format_uuid", lambda d: _set(d, ["request_id"], "1234"), "/request_id", "format"),
        ("format_date", lambda d: _set(d, ["launch_date"], "2026-02-30"), "/launch_date", "format"),
        ("format_date_time", lambda d: _set(d, ["created_at"], "2026-12-20T25:00:00Z"), "/created_at", "format"),
        ("format_time", lambda d: _set(d, ["daily_time"], "25:00:00+08:00"), "/daily_time", "format"),
        ("format_regex", lambda d: _set(d, ["match_rule"], "[unclosed"), "/match_rule", "format"),
        ("format_ipv4", lambda d: _set(d, ["ip_address"], "999.1.1.1"), "/ip_address", "format"),
        ("format_ipv6", lambda d: _set(d, ["ipv6_address"], "2001:::1"), "/ipv6_address", "format"),
        ("format_hostname", lambda d: _set(d, ["host"], "-bad-.example.com"), "/host", "format"),
    ]
    for name, mutate, exp_path, exp_kw in cases:
        data = copy.deepcopy(base)
        mutate(data)
        before = copy.deepcopy(data)
        errs = vmod.validate(data)
        _assert_errors_shape(errs)
        assert _err(errs, exp_path, exp_kw) is not None, (name, exp_path, exp_kw, errs)
        assert vmod.is_valid(data) is False, name
        assert bool(errs) == (not ref.is_valid(data)), ("与 jsonschema 对账不一致", name)
        assert data == before, "validate 不得修改输入: " + name
    valid_cases = [
        ("float_integer", lambda d: _set(d, ["priority"], 2.0)),
        ("nullable_none", lambda d: _set(d, ["nullable_note"], None)),
        ("leap_day", lambda d: _set(d, ["launch_date"], "2024-02-29")),
        ("uri_urn", lambda d: _set(d, ["website"], "urn:isbn:0451450523")),
        ("ipv6_full", lambda d: _set(d, ["ipv6_address"], "2001:0db8:85a3:0000:0000:8a2e:0370:7334")),
        ("phone_contact", lambda d: _set(d, ["contact"], {"kind": "phone", "value": "+86 10 12345678"})),
        ("external_integer", lambda d: _set(d, ["external_id"], 7)),
        ("badge_allOf", lambda d: _set(d, ["badge"], "XYZ-99")),
        ("mentor_recursive_valid", lambda d: _set(d, ["owner"], {"name": "Alice", "mentor": {"name": "Mentor", "mentor": {"name": "Next", "mentor": None}}})),
        ("tree_recursive_valid", lambda d: _set(d, ["tree"], {"name": "r", "children": [{"name": "a", "children": [{"name": "b"}]}]})),
    ]
    for name, mutate in valid_cases:
        data = copy.deepcopy(base)
        mutate(data)
        assert vmod.validate(data) == [], name
        assert ref.is_valid(data) is True, name


# ---------------------------------------------------------------- T03 ad hoc bounds + data validate
def _bounds_schema() -> dict:
    return {
        "$schema": sg.SOURCE_SCHEMA_URL,
        "$id": "nf-generated:bounds-full",
        "title": "边界测试",
        "version": "1.0.0",
        "x-schema-dialect": "full",
        "type": "object",
        "$defs": {
            "Chain": {
                "type": "object",
                "properties": {"n": {"type": "integer"}, "next": {"$ref": "#/$defs/Chain"}},
                "required": ["n"], "additionalProperties": False,
            },
        },
        "properties": {
            "excl": {"type": "number", "exclusiveMinimum": 1.5, "exclusiveMaximum": 3.5},
            "mul": {"type": "number", "multipleOf": 0.1},
            "free": {"type": "object", "additionalProperties": {"type": "integer", "minimum": 0}},
            "pats": {"type": "object", "properties": {"known": {"type": "string", "minLength": 2}},
                     "patternProperties": {"^x_": {"type": "integer", "minimum": 0}}, "additionalProperties": False},
            "names": {"type": "object", "propertyNames": {"type": "string", "enum": ["alpha", "beta"]},
                      "additionalProperties": {"type": "boolean"}},
            "has": {"type": "array", "items": {"type": "integer"}, "contains": {"type": "integer", "minimum": 10}},
            "cap": {"type": "array", "items": {"type": "integer"}, "contains": {"type": "integer", "minimum": 10},
                    "minContains": 1, "maxContains": 1},
            "nullable": {"type": ["integer", "null"], "minimum": 1},
            "chain": {"$ref": "#/$defs/Chain"},
        },
        "required": [],
        "additionalProperties": {"type": "string"},
        "examples": [{
            "excl": 2.5, "mul": 0.3, "free": {"a": 1}, "pats": {"known": "ok", "x_a": 2},
            "names": {"alpha": True}, "has": [10], "cap": [10], "nullable": None, "extra_note": "allowed",
        }],
    }


def _deep_chain(depth: int) -> dict:
    node = {"n": depth}
    for i in range(depth - 1, -1, -1):
        node = {"n": i, "next": node}
    return node


def test_full_ad_hoc_exclusive_bounds_root_additional_properties_contains_cycles_depth_and_data_validate(tmp_path: Path) -> None:
    proj = tmp_path / "bounds"
    proj.mkdir()
    src = _bounds_schema()
    _write_canonical_full(proj / "schema.json", src)
    assert sg.generate(project=str(proj), write=True)["changed"] is True
    assert sg.check(project=str(proj))["state"] == "current"
    vmod = _load_module(proj / "generated" / "validator.py", "nf_full_t03_validator")
    base = copy.deepcopy(src["examples"][0])
    assert vmod.validate(base) == []
    ref = Draft202012Validator(src)

    def bad(mutate, exp_path, exp_kw):
        data = copy.deepcopy(base)
        mutate(data)
        errs = vmod.validate(data)
        assert _err(errs, exp_path, exp_kw) is not None, (exp_path, exp_kw, errs)
        assert bool(errs) == (not ref.is_valid(data)), (exp_path, exp_kw)

    bad(lambda d: _set(d, ["excl"], 1.5), "/excl", "exclusiveMinimum")
    bad(lambda d: _set(d, ["excl"], 3.5), "/excl", "exclusiveMaximum")
    bad(lambda d: _set(d, ["mul"], 0.35), "/mul", "multipleOf")
    bad(lambda d: _set(d, ["mul"], 0.30000000000000004), "/mul", "multipleOf")
    bad(lambda d: _set(d, ["extra_bad"], 123), "/extra_bad", "type")
    bad(lambda d: _set(d, ["free"], {"a": -1}), "/free/a", "minimum")
    bad(lambda d: _set(d, ["free"], {"a": "x"}), "/free/a", "type")
    bad(lambda d: _set(d, ["pats"], {"known": "x"}), "/pats/known", "minLength")
    bad(lambda d: _set(d, ["pats"], {"x_a": -1}), "/pats/x_a", "minimum")
    bad(lambda d: _set(d, ["pats"], {"other": 1}), "/pats/other", "additionalProperties")
    bad(lambda d: _set(d, ["names"], {"gamma": True}), "/names", "propertyNames")
    bad(lambda d: _set(d, ["names"], {"alpha": 1}), "/names/alpha", "type")
    bad(lambda d: _set(d, ["has"], []), "/has", "contains")
    bad(lambda d: _set(d, ["has"], [1, 2]), "/has", "contains")
    bad(lambda d: _set(d, ["cap"], [10, 20]), "/cap", "maxContains")
    bad(lambda d: _set(d, ["cap"], [1, 2]), "/cap", "minContains")
    bad(lambda d: _set(d, ["nullable"], 0), "/nullable", "minimum")
    bad(lambda d: _set(d, ["nullable"], "1"), "/nullable", "type")
    bad(lambda d: _set(d, ["chain"], {"n": 1, "next": {"n": "x"}}), "/chain/next/n", "type")
    for val in (0.3, 1.7, 2.0, -0.2):
        data = copy.deepcopy(base)
        data["mul"] = val
        assert vmod.validate(data) == [], val
    for mutate in (
        lambda d: _set(d, ["extra_note"], "ok"),
        lambda d: _set(d, ["free"], {}),
        lambda d: _set(d, ["pats"], {"known": "ok", "x_a": 2}),
        lambda d: _set(d, ["has"], [5, 10]),
        lambda d: _set(d, ["cap"], [10]),
        lambda d: _set(d, ["nullable"], 1.0),
        lambda d: _set(d, ["chain"], _deep_chain(8)),
    ):
        data = copy.deepcopy(base)
        mutate(data)
        assert vmod.validate(data) == [], data
    # 防环/深度上限：同层 $ref 循环在编译期拒绝；递归数据超过深度上限给 depth 错误（不 RecursionError）
    cycle = copy.deepcopy(src)
    cycle["$defs"]["Loop"] = {"$ref": "#/$defs/Loop"}
    with pytest.raises(AppError) as ei:
        sg.compile_schema(cycle)
    assert ei.value.code == "NF-SCG-001" and "循环 $ref" in (ei.value.message or "")
    deep = copy.deepcopy(base)
    deep["chain"] = _deep_chain(80)
    derrs = vmod.validate(deep)
    assert any(e["keyword"] == "depth" for e in derrs), derrs[:3]
    # 数据校验入口：允许有限浮点 JSON，非法时 NF-SCG-005 带精确 errors；NaN/BOM NF-SCG-001
    good_data = copy.deepcopy(base)
    good_data["excl"] = 2.25
    good_data["mul"] = 1.7
    vr = sg.validate_data(project=str(proj), data=json.dumps(good_data, ensure_ascii=False).encode("utf-8"))
    assert vr["valid"] is True and vr["errors"] == []
    bad_data = copy.deepcopy(base)
    bad_data["excl"] = 3.5
    bad_data["free"] = {"a": -1}
    with pytest.raises(AppError) as ei2:
        sg.validate_data(project=str(proj), data=json.dumps(bad_data, ensure_ascii=False).encode("utf-8"))
    assert ei2.value.code == "NF-SCG-005" and ei2.value.exit == 1
    rep = ei2.value.result
    _validate("nf-schema-gen-validate.schema.json", rep)
    assert rep["valid"] is False
    assert _err(rep["errors"], "/excl", "exclusiveMaximum") and _err(rep["errors"], "/free/a", "minimum")
    for raw_data, needle in [(b'{"mul": NaN}', "JSON"), (BOM + b'{"mul": 0.3}', "BOM")]:
        with pytest.raises(AppError) as ei3:
            sg.validate_data(project=str(proj), data=raw_data)
        assert ei3.value.code == "NF-SCG-001" and (needle in (ei3.value.message or "") or "严格 JSON" in (ei3.value.message or ""))


# ---------------------------------------------------------------- T04 generated types
def test_full_generated_types_required_optional_nested_recursive_unions(tmp_path: Path) -> None:
    mod_name = "nf_full_t04_types"
    tm = _load_module(PROJECT / "generated" / "types.py", mod_name, register=True)
    try:
        Root = tm.ReleasePlan
        assert Root.__total__ is False
        assert Root.__required_keys__ == frozenset({"title", "slug", "priority", "status", "email", "tags"})
        assert Root.__optional_keys__ == frozenset(EXPECTED_ORDER) - Root.__required_keys__
        assert set(tm.REQUIRED_FIELDS) == {"title", "slug", "priority", "status", "email", "tags"}
        assert set(tm.OPTIONAL_FIELDS) == set(Root.__optional_keys__)
        assert tm.FIELD_ORDER == tuple(EXPECTED_ORDER) and tm.DIALECT == "full"
        assert tm.SOURCE_DIGEST == _digest() and tm.SCHEMA_ID == "nf-generated:release-plan"
        assert tm.CLASS_NAMES == ("Attachment", "Person", "ReleasePlan", "ReleasePlanAuthor",
                                  "ReleasePlanAuthorPrefs", "ReleasePlanBilling",
                                  "ReleasePlanBillingLineItemsItem", "ReleasePlanContactVariant0",
                                  "ReleasePlanContactVariant1", "TreeNode")
        hints = typing.get_type_hints(Root)
        assert hints["title"] is str and hints["weight"] is float and hints["nullable_note"] == typing.Optional[str]
        assert hints["tags"] == list[str] and hints["matrix"] == list[list[int]]
        assert hints["scores"] == dict[str, int] and hints["labels"] == dict[str, str]
        assert hints["status"] == typing.Literal["draft", "active", "archived"]
        assert hints["schema_version"] == typing.Literal["v2"]
        assert hints["owner"] is tm.Person and hints["tree"] is tm.TreeNode
        assert hints["author"] is tm.ReleasePlanAuthor and hints["billing"] is tm.ReleasePlanBilling
        assert typing.get_args(hints["external_id"]) == (str, int)
        assert set(typing.get_args(hints["contact"])) == {tm.ReleasePlanContactVariant0, tm.ReleasePlanContactVariant1}
        # 原始注解中的 Required/NotRequired 反映 source.required；递归用 ForwardRef，导入后可解析
        assert typing.get_origin(Root.__annotations__["title"]) is typing.Required
        assert typing.get_origin(Root.__annotations__["weight"]) is typing.NotRequired
        tree_hints = typing.get_type_hints(tm.TreeNode)
        assert typing.get_origin(tree_hints["children"]) is list and typing.get_args(tree_hints["children"]) == (tm.TreeNode,)
        person_hints = typing.get_type_hints(tm.Person)
        assert person_hints["mentor"] == typing.Optional[tm.Person]
        assert tm.Person.__required_keys__ == frozenset({"name"})
        assert tm.Person.__optional_keys__ == frozenset({"email", "mentor"})
        assert tm.TreeNode.__required_keys__ == frozenset({"name"})
        assert tm.TreeNode.__optional_keys__ == frozenset({"children"})
        assert tm.Attachment.__required_keys__ == frozenset({"filename"})
        assert tm.Attachment.__optional_keys__ == frozenset({"size", "public"})
        assert tm.ReleasePlanAuthor.__required_keys__ == frozenset({"name"})
        assert tm.ReleasePlanAuthorPrefs.__required_keys__ == frozenset()
        assert tm.ReleasePlanAuthorPrefs.__optional_keys__ == frozenset({"digest", "timezone"})
        assert tm.ReleasePlanBilling.__required_keys__ == frozenset({"country", "city"})
        assert "line_items" in tm.ReleasePlanBilling.__optional_keys__
        item_hints = typing.get_type_hints(tm.ReleasePlanBillingLineItemsItem)
        assert item_hints["sku"] is str and item_hints["qty"] is int
        assert tm.ReleasePlanBillingLineItemsItem.__required_keys__ == frozenset({"sku", "qty"})
        for variant in (tm.ReleasePlanContactVariant0, tm.ReleasePlanContactVariant1):
            assert variant.__required_keys__ == frozenset({"kind", "value"})
        # AST：只用 typing；无 future annotations（运行时 keys 可测）
        raw = (PROJECT / "generated" / "types.py").read_bytes()
        parsed = ast.parse(raw)
        imports = [n for n in parsed.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        assert len(imports) == 1 and isinstance(imports[0], ast.ImportFrom) and imports[0].module == "typing"
        assert not any(isinstance(n, ast.ImportFrom) and n.module == "__future__" for n in ast.walk(parsed))
        class_names = [n.name for n in parsed.body if isinstance(n, ast.ClassDef)]
        assert sorted(class_names) == sorted(tm.CLASS_NAMES)
    finally:
        sys.modules.pop(mod_name, None)
    # source 改 required/enum 后重生成：_required/_optional 与 Literal 跟着变，四件同步
    proj = _copy_project(tmp_path, "types_change")
    src = copy.deepcopy(_schema())
    src["required"].append("weight")
    src["properties"]["status"]["enum"] = ["draft", "active"]
    src["properties"]["status"]["x-form"]["options"] = src["properties"]["status"]["x-form"]["options"][:2]
    _write_canonical_full(proj / "schema.json", src)
    old = {n: (GEN / n).read_bytes() for n in ARTIFACTS}
    assert sg.generate(project=str(proj), write=True)["changed"] is True
    tm2 = _load_module(proj / "generated" / "types.py", "nf_full_t04_types2", register=True)
    try:
        assert "weight" in tm2.ReleasePlan.__required_keys__
        assert "weight" not in tm2.ReleasePlan.__optional_keys__
        assert typing.get_type_hints(tm2.ReleasePlan)["status"] == typing.Literal["draft", "active"]
        assert tm2.ReleasePlan.__required_keys__ == frozenset({"title", "slug", "priority", "status", "email", "tags", "weight"})
    finally:
        sys.modules.pop("nf_full_t04_types2", None)
    for name in ARTIFACTS:
        assert (proj / "generated" / name).read_bytes() != old[name], "改 schema 后每件必须更新: " + name
    vmod = _load_module(proj / "generated" / "validator.py", "nf_full_t04_validator2")
    ok = copy.deepcopy(src["examples"][0])
    assert vmod.validate(ok) == []
    no_weight = copy.deepcopy(ok)
    no_weight.pop("weight")
    assert _err(vmod.validate(no_weight), "/weight", "required") is not None
    old_status = copy.deepcopy(ok)
    old_status["status"] = "archived"
    assert _err(vmod.validate(old_status), "/status", "enum") is not None


# ---------------------------------------------------------------- T05 form.json
def _form_field(form: dict, name: str) -> dict:
    return next(f for f in form["fields"] if f["name"] == name)


def test_full_form_json_nested_arrays_refs_variants_allof_meta() -> None:
    raw = (GEN / "form.json").read_bytes()
    form = sg._loads_relaxed(raw)
    assert sg._canonical_lf_full(form) == raw
    _validate("nf-schema-gen-form.schema.json", form)
    assert form["schema"] == "nf-schema-gen-form/1" and form["dialect"] == "full"
    assert form["_generated"] == sg.marker(_digest()) and form["source_digest"] == _digest()
    assert form["id"] == "nf-generated:release-plan" and form["field_count"] == 30
    assert [f["name"] for f in form["fields"]] == EXPECTED_ORDER
    assert [f["order"] for f in form["fields"]] == list(range(30))
    assert form["required"] == ["title", "slug", "priority", "status", "email", "tags"]
    assert form["sections"][0]["name"] == "基本信息"
    assert all(f["name"] in next(s["field_names"] for s in form["sections"] if s["name"] == f["section"]) for f in form["fields"])
    by = {f["name"]: f for f in form["fields"]}
    w = by["weight"]
    assert w["type"] == "number" and w["widget"] == "number" and w["default"] == 1.5
    assert w["constraints"] == {"minimum": 0.5, "maximum": 99.5, "exclusiveMinimum": 0.0, "exclusiveMaximum": 100.0, "multipleOf": 0.25}
    tags = by["tags"]
    assert tags["type"] == "array" and tags["widget"] == "array"
    assert tags["constraints"] == {"minItems": 1, "maxItems": 5, "uniqueItems": True}
    assert tags["default"] == ["release"]
    assert tags["items"]["type"] == "string" and tags["items"]["constraints"]["pattern"] == "^[a-z0-9-]+$"
    att = by["attachments"]
    assert att["items"]["type"] == "object" and att["items"]["ref"] == "#/$defs/Attachment"
    assert [f["name"] for f in att["items"]["fields"]] == ["filename", "public", "size"]
    assert att["items"]["additionalProperties"] is False
    tree = by["tree"]
    assert tree["ref"] == "#/$defs/TreeNode" and tree["type"] == "object"
    tchildren = next(f for f in tree["fields"] if f["name"] == "children")
    assert tchildren["type"] == "array" and tchildren["items"]["recursive"] is True
    assert tchildren["items"]["ref"] == "#/$defs/TreeNode" and tchildren["items"]["type"] == "object"
    owner = by["owner"]
    mentor = next(f for f in owner["fields"] if f["name"] == "mentor")
    assert mentor["type"] == "anyOf" and [v["type"] for v in mentor["variants"]] == ["null", "object"]
    assert mentor["variants"][1]["recursive"] is True and mentor["variants"][1]["ref"] == "#/$defs/Person"
    author = by["author"]
    prefs = next(f for f in author["fields"] if f["name"] == "prefs")
    assert prefs["widget"] == "group" and prefs["section"] == "偏好设置"
    assert [f["name"] for f in prefs["fields"]] == ["digest", "timezone"]
    assert prefs["fields"][0]["default"] is True and prefs["fields"][1]["constraints"] == {"enum": ["UTC", "Asia/Shanghai"]}
    contact = by["contact"]
    assert contact["type"] == "oneOf" and contact["widget"] == "group" and len(contact["variants"]) == 2
    assert [f["name"] for f in contact["variants"][0]["fields"]] == ["kind", "value"]
    assert contact["variants"][0]["fields"][1]["constraints"] == {"format": "email"}
    ext = by["external_id"]
    assert ext["type"] == "anyOf" and [v["type"] for v in ext["variants"]] == ["string", "integer"]
    badge = by["badge"]
    assert badge["type"] == "string" and len(badge["allOf"]) == 2
    assert badge["constraints"] == {"minLength": 4, "pattern": "^[A-Z]{3}-[0-9]{2}$"}
    billing = by["billing"]
    assert billing["type"] == "object" and [p["type"] for p in billing["allOf"]] == ["object", "object"]
    assert [f["name"] for f in billing["fields"]] == ["country", "city", "line_items", "postal_code"]
    line = next(f for f in billing["fields"] if f["name"] == "line_items")
    assert line["type"] == "array" and line["widget"] == "array"
    assert [f["name"] for f in line["items"]["fields"]] == ["qty", "sku"]
    assert line["items"]["fields"][0]["required"] is True and line["items"]["additionalProperties"] is False
    scores = by["scores"]
    assert scores["fields"] == [] and scores["additionalPropertiesSchema"]["type"] == "integer"
    assert scores["propertyNames"]["constraints"] == {"pattern": "^[a-z][a-z0-9_]{0,15}$"}
    assert scores["constraints"] == {"minProperties": 1, "maxProperties": 10}
    labels = by["labels"]
    assert labels["additionalProperties"] is False
    assert [p["pattern"] for p in labels["patternProperties"]] == ["^[a-z_]+$"]
    assert labels["patternProperties"][0]["schema"]["constraints"] == {"minLength": 1, "maxLength": 30}
    assert by["nullable_note"]["nullable"] is True and by["nullable_note"]["type"] == "string"
    assert by["schema_version"]["constraints"] == {"const": "v2"}
    assert by["external_id"]["widget"] == "group" and by["contact"]["widget"] == "group"
    # closed schema 拒绝嵌套/顶层坏形状
    bad = copy.deepcopy(form)
    bad["fields"][0]["extra"] = 1
    _invalid("nf-schema-gen-form.schema.json", bad)
    bad = copy.deepcopy(form)
    bad["dialect"] = "legacy"
    _invalid("nf-schema-gen-form.schema.json", bad)
    bad = copy.deepcopy(form)
    bad["fields"][16]["items"]["type"] = "date"
    _invalid("nf-schema-gen-form.schema.json", bad)
    bad = copy.deepcopy(form)
    bad["fields"][21]["variants"][0]["extra"] = 1
    _invalid("nf-schema-gen-form.schema.json", bad)


# ---------------------------------------------------------------- T06 form-html
def test_full_form_html_nested_legend_arrays_variants_recursive_escaping(tmp_path: Path) -> None:
    res = sgh.form_html(project=str(PROJECT))
    _validate("nf-schema-gen-form-html.schema.json", res)
    assert res["schema"] == "nf-schema-gen-form-html/1" and res["id"] == "nf-generated:release-plan"
    assert res["version"] == "2.0.0" and res["source_digest"] == _digest()
    html = res["html"]
    assert res["html_sha256"] == sha256_hex(html.encode("utf-8")) and res["html_bytes"] == len(html.encode("utf-8"))
    assert "out" not in res
    assert html.startswith("<!DOCTYPE html>\n<!-- nf-schema-gen-form-html/1 source_digest=")
    assert 'data-nf-no-backend="true"' in html and 'data-nf-schema-dialect="full"' in html
    assert "<script" not in html and 'data-nf-no-backend="true" data-nf-schema-dialect="full"' in html
    assert res == sgh.form_html(project=str(PROJECT)), "form-html 必须确定性"
    assert re.findall(r'data-nf-template="([^"]*)"', html) == [
        "tags", "attachments", "notify", "matrix", "matrix[]", "tree[children]", "billing[line_items]"
    ]
    assert re.findall(r'data-nf-mode="([^"]*)"', html) == ["oneOf", "anyOf", "anyOf"]
    assert re.findall(r'data-nf-allof="([^"]*)"', html) == ["2", "2"]
    assert re.findall(r'data-nf-ref="([^"]*)"', html) == ["#/$defs/TreeNode", "#/$defs/Person"]
    names = []
    for nm in re.findall(r'name="([^"]*)"', html):
        if nm not in names:
            names.append(nm)
    for nm in ["title", "weight", "status", "contact[kind]", "contact[value]", "external_id", "tags[]",
               "attachments[][filename]", "attachments[][size]", "notify[]", "matrix[][]", "tree[name]",
               "badge", "billing[country]", "billing[city]", "billing[postal_code]",
               "billing[line_items][][qty]", "billing[line_items][][sku]", "owner[name]", "owner[email]",
               "owner[mentor]", "author[name]", "author[profile]", "author[prefs][digest]", "author[prefs][timezone]",
               "nullable_note"]:
        assert nm in names, nm
    legends = [x.strip() for x in re.findall(r"<legend>([^<]*)</legend>", html)]
    for leg in ["基本信息", "联系信息", "内容设置", "责任信息", "偏好设置"]:
        assert any(leg in x for x in legends), (leg, legends[:10])
    assert any("分支 1" in x for x in legends) and any("分支 2" in x for x in legends)
    assert "data-nf-array=\"tags\"" in html and 'type="number"' in html and 'step="0.25"' in html
    assert "data-nf-format=\"email\"" in html and 'minlength="2"' in html and 'maxlength="60"' in html
    assert "递归引用" in html and "数组元素" in html
    # --out 落盘与只读
    proj = _copy_project(tmp_path)
    snap = _tree(proj)
    out_file = tmp_path / "form.html"
    res2 = sgh.form_html(project=str(proj), out=str(out_file))
    assert res2["out"] == str(out_file.resolve())
    assert out_file.read_bytes() == html.encode("utf-8")
    assert _tree(proj) == snap, "form-html 不得写 generated/ 或 fixture"
    # 转义：恶意标签/说明/选项/分组/pattern 属性不得产生原始 <script>/<img>/<svg>
    proj2 = tmp_path / "xss"
    proj2.mkdir()
    bad = copy.deepcopy(_schema())
    bad["title"] = '测试 <script>alert("t")</script> & 标题'
    bad["description"] = '说明 <b>加粗</b> & "引号"'
    bad["properties"]["title"]["x-form"]["label"] = '标签 <img src=x onerror=alert(1)> & "x"'
    bad["properties"]["title"]["description"] = '提示 <script>bad()</script> & 更多'
    bad["properties"]["tags"]["x-form"]["section"] = '分组 <svg onload=alert(1)>'
    bad["properties"]["status"]["x-form"]["options"][0]["label"] = '草稿 <i>斜体</i> & "x"'
    bad["properties"]["website"]["x-form"]["label"] = '官网 <a href="javascript:alert(1)">链接</a>'
    bad["properties"]["xss_pattern"] = {
        "type": "string", "title": "正则 <script>",
        "description": "模式 <script>alert(2)</script> & 说明",
        "pattern": '^<script>alert\\("x"\\)</script>&$',
        "x-form": {"section": "安全 <script>", "label": "正则 & <script>", "order": 999},
    }
    _write_canonical_full(proj2 / "schema.json", bad)
    res3 = sgh.form_html(project=str(proj2))
    _validate("nf-schema-gen-form-html.schema.json", res3)
    html2 = res3["html"]
    assert res3["source_digest"] == sha256_hex((proj2 / "schema.json").read_bytes())
    assert "<script" not in html2 and "<img" not in html2 and "<svg" not in html2
    assert "&lt;script&gt;alert(&quot;t&quot;)&lt;/script&gt; &amp; 标题" in html2
    assert "&lt;img src=x onerror=alert(1)&gt; &amp; &quot;x&quot;" in html2
    assert "&lt;svg onload=alert(1)&gt;" in html2
    assert "&lt;i&gt;斜体&lt;/i&gt; &amp; &quot;x&quot;" in html2
    assert "&lt;a href=&quot;javascript:alert(1)&quot;&gt;链接&lt;/a&gt;" in html2
    assert "&lt;b&gt;加粗&lt;/b&gt; &amp; &quot;引号&quot;" in html2
    assert "&lt;script&gt;alert" in html2
    # 恶意源仍可正常确定生成四件，form.json 为 JSON（不要求 HTML 转义）
    assert sg.generate(project=str(proj2), write=True)["changed"] is True
    form_bad = sg._loads_relaxed((proj2 / "generated" / "form.json").read_bytes())
    _validate("nf-schema-gen-form.schema.json", form_bad)


# ---------------------------------------------------------------- T07 docs
def test_full_docs_complete_constraints_defs_combos_examples() -> None:
    raw = (GEN / "docs.md").read_bytes()
    assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL)
    text = raw.decode("utf-8")
    lines = text.splitlines()
    digest = _digest()
    assert lines[0] == "<!-- " + sg.marker(digest) + " -->"
    assert "# 发布计划（完整方言）" in lines
    assert ("dialect: " + BT + "full" + BT) in text
    assert BT + "nf-generated:release-plan" + BT in text and BT + "2.0.0" + BT in text
    assert "source_digest: " + BT + digest + BT in text
    rows = {}
    for line in lines:
        m = re.match(r"^\| " + BT + r"([^" + BT + r"]+)" + BT + r" \|", line)
        if m:
            rows[m.group(1)] = line
    for path in ["title", "weight", "tags", "tags[]", "attachments", "attachments[].filename",
                 "attachments[].size", "matrix", "matrix[]", "matrix[][]", "tree", "tree.children",
                 "tree.children[]", "owner", "owner.name", "owner.email", "owner.mentor",
                 "owner.mentor<variant 1>", "owner.mentor<variant 2>",
                 "contact", "contact<variant 1>", "contact<variant 1>.kind", "contact<variant 1>.value",
                 "contact<variant 2>.value", "external_id", "external_id<variant 1>", "external_id<variant 2>",
                 "badge", "badge<allOf 1>", "badge<allOf 2>", "billing", "billing.country", "billing.city",
                 "billing.line_items", "billing.line_items[]", "billing.line_items[].sku",
                 "billing.line_items[].qty", "billing<allOf 1>.country", "billing<allOf 2>.city",
                 "billing<allOf 2>.line_items[]", "scores", "labels", "author", "author.name", "author.prefs",
                 "author.prefs.digest", "author.prefs.timezone", "nullable_note", "schema_version"]:
        assert path in rows, "docs 字段表缺嵌套/数组/分支路径: " + path
    assert len(rows) >= 60
    for fragment in ["format=email", "format=uri", "format=uuid", "format=date", "format=date-time",
                     "format=time", "format=regex", "format=ipv4", "format=ipv6", "format=hostname",
                     "multipleOf=0.25", "exclusiveMinimum=0.0", "exclusiveMaximum=100.0",
                     "uniqueItems=true", "minContains=1", "maxContains=2",
                     "minProperties=1", "maxProperties=10", "pattern=" + BT + "^[a-z][a-z0-9-]{2,31}$" + BT,
                     "enum='draft' / 'active' / 'archived'", "const='v2'", "minItems=1", "maxItems=5"]:
        assert fragment in text, fragment
    # 表单分组：顶层 + 嵌套分组都在
    for sec_prefix in ["- **基本信息**:", "- **联系信息**:", "- **内容设置**:", "- **责任信息**:"]:
        assert any(line.startswith(sec_prefix) for line in lines), sec_prefix
    for sec_line in ["- **author / 偏好设置**: " + BT + "prefs" + BT,
                     "- **author.prefs / General**: " + BT + "digest" + BT + ", " + BT + "timezone" + BT]:
        assert sec_line in lines, sec_line
    # 组合小节
    assert "## 组合（oneOf/anyOf/allOf）" in lines
    for combo in ["- " + BT + "contact" + BT + ": oneOf（2 分支）",
                  "- " + BT + "external_id" + BT + ": anyOf（2 分支）",
                  "- " + BT + "badge" + BT + ": allOf（2 部分）",
                  "- " + BT + "billing" + BT + ": allOf（2 部分）"]:
        assert combo in lines, combo
    # $defs 原文完整
    assert "## 类型定义（$defs）" in lines
    d_idx = lines.index("## 类型定义（$defs）")
    d_start = lines.index(BT3 + "json", d_idx)
    d_end = lines.index(BT3, d_start + 1)
    assert json.loads("\n".join(lines[d_start + 1:d_end])) == _schema()["$defs"]
    # 机器可读结构 JSON = form fields 全量（嵌套/数组/引用/组合）
    m_idx = lines.index("## 约束（机器可读）")
    f_start = lines.index(BT3 + "json", m_idx)
    f_end = lines.index(BT3, f_start + 1)
    machine = json.loads("\n".join(lines[f_start + 1:f_end]))
    form = sg._loads_relaxed((GEN / "form.json").read_bytes())
    assert list(machine) == EXPECTED_ORDER
    assert machine == {f["name"]: f for f in form["fields"]}
    assert machine["weight"]["default"] == 1.5
    assert machine["scores"]["propertyNames"]["constraints"] == {"pattern": "^[a-z][a-z0-9_]{0,15}$"}
    assert machine["scores"]["additionalPropertiesSchema"]["type"] == "integer"
    assert machine["labels"]["additionalProperties"] is False
    assert machine["labels"]["patternProperties"][0]["pattern"] == "^[a-z_]+$"
    assert machine["attachments"]["items"]["ref"] == "#/$defs/Attachment"
    assert machine["tree"]["fields"][0]["items"]["recursive"] is True
    assert machine["contact"]["variants"][1]["fields"][1]["type"] == "string"
    assert machine["billing"]["fields"][2]["items"]["fields"][1]["name"] == "sku"
    # 示例与 source 完全一致
    ex_idx = lines.index("## 示例")
    example_blocks = []
    cur = None
    for line in lines[ex_idx + 1:]:
        if line == BT3 + "json":
            cur = []
        elif line == BT3 and cur is not None:
            example_blocks.append(json.loads("\n".join(cur)))
            cur = None
        elif cur is not None:
            cur.append(line)
    assert example_blocks == _schema()["examples"] and len(example_blocks) == 2


# ---------------------------------------------------------------- T08 drift/tamper/stale/regen
def test_full_drift_stale_tamper_regen_all_four_expect_digest_and_show(tmp_path: Path) -> None:
    proj = _copy_project(tmp_path)
    snap = _tree(proj)
    cur = sg.verify(project=str(proj))
    assert cur["state"] == "current"
    md = cur["manifest"]["manifest_digest"]
    assert sg.verify(project=str(proj), expect_digest=md)["state"] == "current"
    with pytest.raises(AppError) as ei:
        sg.verify(project=str(proj), expect_digest="0" * 64)
    assert ei.value.code == "NF-SCG-004" and ei.value.result["state"] == "drift"
    assert any(i["code"] == "expected_digest_mismatch" for i in ei.value.result["issues"])
    assert sg.check(project=str(proj))["state"] == "current" and _tree(proj) == snap
    # 篡改 docs.md：check→drift 004，verify→invalid 003（sha/marker）；不修复
    docs = proj / "generated" / "docs.md"
    orig_docs = docs.read_bytes()
    docs.write_bytes(orig_docs + b"TAMPER\n")
    with pytest.raises(AppError) as ei:
        sg.check(project=str(proj))
    rep = ei.value.result
    assert ei.value.code == "NF-SCG-004" and rep["state"] == "drift"
    hit = next(i for i in rep["issues"] if i["code"] == "artifact_content_drift" and i["artifact"] == "docs.md")
    assert hit["kind"] == "drift" and hit["mismatch"] == "content" and hit["path"] == "docs.md" and hit["line"] >= 1
    with pytest.raises(AppError) as ei:
        sg.verify(project=str(proj))
    vrep = ei.value.result
    assert ei.value.code == "NF-SCG-003" and vrep["state"] == "invalid"
    assert any(i["code"] == "artifact_sha256_mismatch" and i["artifact"] == "docs.md" for i in vrep["issues"])
    assert docs.read_bytes().endswith(b"TAMPER\n"), "verify 不得修复"
    docs.write_bytes(orig_docs)
    assert sg.verify(project=str(proj))["state"] == "current"
    # 缺件/多余文件
    form_path = proj / "generated" / "form.json"
    orig_form = form_path.read_bytes()
    form_path.unlink()
    with pytest.raises(AppError) as ei:
        sg.check(project=str(proj))
    assert ei.value.code == "NF-SCG-004" and any(i["code"] == "artifact_missing" and i["artifact"] == "form.json" for i in ei.value.result["issues"])
    assert not form_path.exists()
    form_path.write_bytes(orig_form)
    extra = proj / "generated" / "extra.txt"
    extra.write_bytes(b"extra\n")
    with pytest.raises(AppError) as ei:
        sg.verify(project=str(proj))
    assert ei.value.code == "NF-SCG-004" and ei.value.result["extra_files"] == ["extra.txt"]
    extra.unlink()
    # manifest_digest 篡改 → verify invalid
    mpath = proj / "generated" / "manifest.json"
    orig_manifest = mpath.read_bytes()
    mobj = loads_strict(orig_manifest)
    mobj["manifest_digest"] = "0" * 64
    mpath.write_bytes(canonical_bytes(mobj) + NL)
    with pytest.raises(AppError) as ei:
        sg.verify(project=str(proj))
    assert ei.value.code == "NF-SCG-003" and any(i["code"] == "manifest_digest_mismatch" for i in ei.value.result["issues"])
    mpath.write_bytes(orig_manifest)
    # marker digest 篡改 → verify invalid marker
    tpath = proj / "generated" / "types.py"
    orig_types = tpath.read_bytes()
    tpath.write_bytes(orig_types.replace(b"GENERATED from digest " + _digest().encode(), b"GENERATED from digest " + b"0" * 64))
    with pytest.raises(AppError) as ei:
        sg.verify(project=str(proj))
    assert ei.value.code == "NF-SCG-003" and any(i["code"] == "marker_digest_mismatch" and i["artifact"] == "types.py" for i in ei.value.result["issues"])
    tpath.write_bytes(orig_types)
    assert sg.verify(project=str(proj))["state"] == "current"
    # 只改 source 未重生成：stale/drift（四件全漂移，manifest stale，非 marker 篡改）
    old_blobs = {n: (proj / "generated" / n).read_bytes() for n in ARTIFACTS}
    src = copy.deepcopy(_schema())
    src["properties"]["priority"]["maximum"] = 7
    src["properties"]["tags"]["maxItems"] = 6
    src["properties"]["weight"]["default"] = 2.0
    src["properties"]["title"]["title"] = "标题（新）"
    src["properties"]["title"]["x-form"]["label"] = "标题（新）"
    _write_canonical_full(proj / "schema.json", src)
    assert (proj / "schema.json").read_bytes() == sg._canonical_lf_full(src)
    stale_tree = _tree(proj)
    with pytest.raises(AppError) as ei:
        sg.check(project=str(proj))
    rep = ei.value.result
    assert ei.value.code == "NF-SCG-004" and rep["state"] == "drift"
    drift = [i for i in rep["issues"] if i["code"] == "artifact_content_drift"]
    assert {i["artifact"] for i in drift} == set(ARTIFACTS)
    assert any(i["code"] == "source_changed" for i in rep["issues"])
    assert any(i["code"] == "manifest_content_drift" for i in rep["issues"])
    with pytest.raises(AppError) as ei:
        sg.verify(project=str(proj))
    assert ei.value.code == "NF-SCG-004" and ei.value.result["state"] == "drift"
    assert not any(i["mismatch"] == "marker" for i in ei.value.result["issues"])
    show = sg.show(project=str(proj))
    assert show["state"] == "stale" and show["issues"]
    _validate("nf-schema-gen-show.schema.json", show)
    dry = sg.generate(project=str(proj))
    assert dry["dry_run"] is True and dry["changed"] is True and dry["written"] == []
    assert _tree(proj) == stale_tree
    r = sg.generate(project=str(proj), write=True)
    assert r["changed"] is True and r["written"] == ARTIFACTS + ["manifest.json"]
    assert [a["status"] for a in r["artifacts"]] == ["changed"] * 4
    assert sg.check(project=str(proj))["state"] == "current"
    assert sg.verify(project=str(proj))["state"] == "current"
    assert sg.show(project=str(proj))["state"] == "current"
    for name in ARTIFACTS:
        assert (proj / "generated" / name).read_bytes() != old_blobs[name], "source 改后四件都必须变: " + name
    # 新 validator/types/form/docs 反映变化
    vmod = _load_module(proj / "generated" / "validator.py", "nf_full_t08_validator")
    example = copy.deepcopy(src["examples"][0])
    example["priority"] = 7
    example["tags"] = ["a", "b", "c", "d", "e", "f"]
    assert vmod.validate(example) == []
    bad = copy.deepcopy(example)
    bad["priority"] = 8
    bad["tags"].append("g")
    errs = vmod.validate(bad)
    assert _err(errs, "/priority", "maximum") and _err(errs, "/tags", "maxItems")
    new_form = sg._loads_relaxed((proj / "generated" / "form.json").read_bytes())
    nby = {f["name"]: f for f in new_form["fields"]}
    assert nby["priority"]["constraints"]["maximum"] == 7
    assert nby["tags"]["constraints"]["maxItems"] == 6
    assert nby["weight"]["default"] == 2.0 and nby["title"]["label"] == "标题（新）"
    new_docs = (proj / "generated" / "docs.md").read_text(encoding="utf-8")
    for frag in ["maximum=7", "maxItems=6", "标题（新）", '"default": 2.0', "| 2.0 |"]:
        assert frag in new_docs, frag
    tmod = _load_module(proj / "generated" / "types.py", "nf_full_t08_types")
    assert tmod.SOURCE_DIGEST == sha256_hex((proj / "schema.json").read_bytes())
    # 幂等 + 删 generated 后重建逐字节一致
    r2 = sg.generate(project=str(proj), write=True)
    assert r2["already"] is True and r2["written"] == [] and r2["changed"] is False
    rebuilt = {n: (proj / "generated" / n).read_bytes() for n in ARTIFACTS + ["manifest.json"]}
    shutil.rmtree(proj / "generated")
    r3 = sg.generate(project=str(proj), write=True)
    assert r3["changed"] is True and r3["written"] == ARTIFACTS + ["manifest.json"]
    for name, data in rebuilt.items():
        assert (proj / "generated" / name).read_bytes() == data, name
    assert (proj / "schema.json").read_bytes() == sg._canonical_lf_full(src)


# ---------------------------------------------------------------- T09 source reject matrix/canonical
def test_full_source_rejects_bad_schema_and_noncanonical_sources(tmp_path: Path) -> None:
    def reject(mutate, needle: str, path_part: str = "$") -> None:
        obj = copy.deepcopy(_schema())
        mutate(obj)
        with pytest.raises(AppError) as ei:
            sg.compile_schema(obj)
        assert ei.value.code == "NF-SCG-001", (needle, ei.value.message)
        assert needle in (ei.value.message or ""), (needle, ei.value.message)
        assert path_part in (ei.value.path or ""), (path_part, ei.value.path)
        assert ei.value.fix

    reject(lambda o: o.__setitem__("unknown_dialect_key", 1), "不支持的关键字", "$.unknown_dialect_key")
    reject(lambda o: o.__setitem__("oneOf", []), "不支持的关键字", "$.oneOf")
    reject(lambda o: o["properties"]["title"].__setitem__("type", "date"), "type 不受支持", "properties.title.type")
    reject(lambda o: o["properties"]["title"].__setitem__("type", ["string", "integer"]), "type 数组仅支持可空联合", "properties.title.type")
    reject(lambda o: o["properties"]["priority"].__setitem__("minLength", 1), "仅适用于 string", "properties.priority.minLength")
    reject(lambda o: o["properties"]["title"].__setitem__("minimum", 1), "仅适用于 integer|number", "properties.title.minimum")
    reject(lambda o: o["properties"]["priority"].__setitem__("format", "email"), "仅适用于 string", "properties.priority.format")
    reject(lambda o: o["properties"]["title"].__setitem__("format", "nope"), "format 不受支持", "properties.title.format")
    reject(lambda o: o["properties"]["title"].__setitem__("pattern", "[bad"), "不是合法正则", "properties.title.pattern")
    reject(lambda o: o["properties"]["weight"].__setitem__("multipleOf", 0), "multipleOf 必须大于 0", "properties.weight.multipleOf")
    reject(lambda o: o["properties"]["weight"].__setitem__("multipleOf", "0.5"), "必须是 JSON number", "properties.weight.multipleOf")
    reject(lambda o: o["properties"]["title"].__setitem__("minLength", 100), "minLength 不能大于 maxLength", "properties.title.minLength")
    reject(lambda o: o["properties"]["weight"].__setitem__("minimum", 101), "minimum 不能大于 maximum", "properties.weight.minimum")
    reject(lambda o: o["properties"]["weight"].__setitem__("exclusiveMinimum", 100.0), "exclusiveMinimum 必须小于 maximum", "properties.weight.exclusiveMinimum")
    reject(lambda o: o["properties"]["tags"].__setitem__("items", "string"), "items 必须是单个 schema 对象", "properties.tags.items")
    reject(lambda o: o["properties"]["tags"].__setitem__("minItems", 6), "minItems 不能大于 maxItems", "properties.tags.minItems")
    reject(lambda o: o["properties"]["notify"].pop("contains"), "需要同时声明 contains", "properties.notify.contains")
    reject(lambda o: o["properties"]["tags"].__setitem__("uniqueItems", "yes"), "uniqueItems 必须是布尔值", "properties.tags.uniqueItems")
    reject(lambda o: o["properties"].__setitem__("Bad-Name", {"type": "string"}), "字段名", "Bad-Name")
    reject(lambda o: o["required"].append("ghost"), "required 引用了不存在的字段", "$.required[6]")
    reject(lambda o: o["required"].append("title"), "required 含重复字段", "$.required")
    reject(lambda o: o.__setitem__("additionalProperties", True), "additionalProperties 必须是 false 或 schema 对象", "$.additionalProperties")
    reject(lambda o: o["properties"]["author"].__setitem__("additionalProperties", "yes"), "additionalProperties 必须是 false 或 schema 对象", "properties.author.additionalProperties")
    reject(lambda o: o["properties"]["author"].__setitem__("patternProperties", {"[bad": {"type": "string"}}), "不是合法正则", "properties.author.patternProperties")
    reject(lambda o: o["properties"]["author"].__setitem__("patternProperties", {"^x": "string"}), "必须是 schema 对象", "properties.author.patternProperties")
    reject(lambda o: o["properties"]["scores"].__setitem__("propertyNames", "string"), "propertyNames 必须是 schema 对象", "properties.scores.propertyNames")
    reject(lambda o: o["properties"]["scores"].__setitem__("minProperties", 11), "minProperties 不能大于 maxProperties", "properties.scores.minProperties")
    reject(lambda o: o["properties"]["status"].__setitem__("enum", []), "enum 必须是 1..64 项的数组", "properties.status.enum")
    reject(lambda o: o["properties"]["status"].__setitem__("enum", ["draft", "draft"]), "enum 含重复值", "properties.status.enum")
    reject(lambda o: o["properties"]["status"].__setitem__("enum", ["draft", 1]), "enum[1] 与字段约束不自洽", "properties.status.enum[1]")
    reject(lambda o: o["properties"]["title"].__setitem__("const", "A"), "const 与字段约束不自洽", "properties.title.const")
    reject(lambda o: o["properties"]["priority"].__setitem__("default", 9), "default 与字段约束不自洽", "properties.priority.default")
    reject(lambda o: o["properties"]["title"].__setitem__("examples", ["A"]), "examples[0] 不是合法样例", "properties.title.examples[0]")
    reject(lambda o: o.__setitem__("examples", [{"title": "x"}]), "examples[0] 不是合法样例", "$.examples[0]")
    reject(lambda o: o.__setitem__("examples", []), "examples 必须是 1..5 个对象的数组", "$.examples")
    reject(lambda o: o["$defs"].__setitem__("bad name", {"type": "string"}), "$defs 的键", "$.$defs.bad name")
    reject(lambda o: o["properties"]["owner"].__setitem__("$ref", "https://example.com/x"), "$ref 必须是本地 JSON Pointer", "properties.owner.$ref")
    reject(lambda o: o["properties"]["owner"].__setitem__("$ref", "#/$defs/Nope"), "$ref 无法解析", "properties.owner.$ref")
    reject(lambda o: o["properties"]["owner"].__setitem__("minLength", 1), "与 $ref 同级的校验关键字不受支持", "properties.owner.minLength")
    reject(lambda o: o["$defs"].__setitem__("Loop", {"$ref": "#/$defs/Loop"}), "循环 $ref", "Loop.$ref")
    reject(lambda o: o["$defs"].update({"LoopA": {"$ref": "#/$defs/LoopB"}, "LoopB": {"$ref": "#/$defs/LoopA"}}), "循环 $ref", "$.$defs.LoopB.$ref")
    reject(lambda o: o["properties"]["badge"].__setitem__("type", "string"), "组合节点不支持同级关键字: type", "properties.badge.type")
    reject(lambda o: o["properties"]["external_id"].__setitem__("anyOf", []), "anyOf 必须是 1..16 个 schema 的数组", "properties.external_id.anyOf")
    reject(lambda o: o["properties"]["external_id"].__setitem__("oneOf", o["properties"]["external_id"]["anyOf"]), "不能在同一节点并用", "properties.external_id.oneOf")
    reject(lambda o: o["properties"]["title"].__setitem__("additionalItems", False), "不支持的关键字", "properties.title.additionalItems")
    reject(lambda o: o.__setitem__("type", "array"), "只支持顶层 type=object", "$.type")
    reject(lambda o: o["properties"]["title"]["x-form"].__setitem__("zzz", 1), "不支持的字段", "properties.title.x-form.zzz")
    reject(lambda o: o["properties"]["title"]["x-form"].__setitem__("widget", "stars"), "x-form.widget 不受支持", "properties.title.x-form.widget")
    reject(lambda o: o["properties"]["title"]["x-form"].__setitem__("widget", "number"), "只适用于 integer|number", "properties.title.x-form.widget")
    reject(lambda o: o["properties"]["title"]["x-form"].__setitem__("widget", "group"), "只适用于 object", "properties.title.x-form.widget")
    reject(lambda o: o["properties"]["status"]["x-form"].__setitem__("widget", "text"), "enum 时 widget 必须是 select 或 radio", "properties.status.x-form.widget")
    reject(lambda o: o["properties"]["status"]["x-form"]["options"][0].__setitem__("value", "nope"), "不在 schema.enum 中", "properties.status.x-form.options[0].value")
    reject(lambda o: o.__setitem__("$defs", []), "$defs 必须是对象", "$.$defs")
    reject(lambda o: o["properties"]["author"].__setitem__("required", ["name", "ghost"]), "required 引用了不存在的字段", "properties.author.required[1]")
    # 非 canonical / BOM / CRLF / 无末尾 LF / 浮点非规范写法 → NF-SCG-001，零写
    base_raw = SOURCE.read_bytes()
    raws = [
        ("bom", BOM + base_raw, "BOM"),
        ("crlf", base_raw.replace(NL, b"\r\n"), "LF"),
        ("no_lf", base_raw.rstrip(NL), "LF"),
        ("spaces", base_raw.replace(b",", b", ", 1), "canonical"),
        ("float_tail", base_raw.replace(b'"multipleOf":0.25', b'"multipleOf":0.250', 1), "canonical"),
    ]
    for name, raw_bad, needle in raws:
        proj = tmp_path / name
        proj.mkdir()
        (proj / "schema.json").write_bytes(raw_bad)
        with pytest.raises(AppError) as ei:
            sg.generate(project=str(proj))
        assert ei.value.code == "NF-SCG-001" and needle in (ei.value.message or ""), (name, ei.value.message)
        assert ei.value.fix and ei.value.path
        assert not (proj / "generated").exists()
    # 原 source 仍正常
    assert sg.check(project=str(PROJECT))["state"] == "current"


# ---------------------------------------------------------------- T10 CLI + hygiene
def test_full_cli_verify_validate_form_html_and_hygiene(tmp_path: Path) -> None:
    proj = _copy_project(tmp_path)
    env = run_cli("--json", "schema-gen", "verify", "--project", str(proj)).envelope()
    assert env["ok"] is True and env["result"]["state"] == "current"
    _validate("nf-schema-gen-report.schema.json", env["result"])
    data = copy.deepcopy(_schema()["examples"][0])
    data["priority"] = 2.0
    data["weight"] = 3.25
    good = tmp_path / "good-full.json"
    good.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    env = run_cli("--json", "schema-gen", "validate", "--data", str(good), "--project", str(proj)).envelope()
    assert env["ok"] is True and env["result"]["valid"] is True and env["result"]["error_count"] == 0
    _validate("nf-schema-gen-validate.schema.json", env["result"])
    bad = copy.deepcopy(_schema()["examples"][0])
    bad["priority"] = 9
    bad["author"]["name"] = 5
    bad_path = tmp_path / "bad-full.json"
    bad_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    env = run_cli("--json", "schema-gen", "validate", "--data", str(bad_path), "--project", str(proj)).envelope()
    assert env["ok"] is False and env["exit"] == 1 and env["error"]["code"] == "NF-SCG-005"
    assert _err(env["result"]["errors"], "/priority", "maximum") and _err(env["result"]["errors"], "/author/name", "type")
    _validate("nf-schema-gen-validate.schema.json", env["result"])
    env = run_cli("--json", "schema-gen", "form-html", "--project", str(proj)).envelope()
    assert env["ok"] is True and env["result"]["html_bytes"] == sgh.form_html(project=str(PROJECT))["html_bytes"]
    assert "data-nf-array=\"tags\"" in env["result"]["html"]
    _validate("nf-schema-gen-form-html.schema.json", env["result"])
    env = run_cli("--json", "schema-gen", "show", "--project", str(proj)).envelope()
    assert env["ok"] is True and env["result"]["state"] == "current"
    _validate("nf-schema-gen-show.schema.json", env["result"])
    # hygiene：新增/修改文件 UTF-8 无 BOM + LF；JSON 可解析；fixture generated 无 pycache；不写时间戳
    files = [SRC_MODULE, HTML_MODULE, TEST_FILE]
    files += sorted(p for p in (FX).rglob("*") if p.is_file())
    files += [SCHEMA_ROOT / n for n in ["nf-declarative-schema-source.schema.json", "nf-schema-gen-form.schema.json",
                                         "nf-schema-gen-show.schema.json"]]
    for path in files:
        raw = path.read_bytes()
        assert raw and not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), path
        raw.decode("utf-8")
        if path.suffix == ".json":
            obj = sg._loads_relaxed(raw) if path.is_relative_to(FX) else loads_strict(raw)
            assert isinstance(obj, (dict, list))
    assert not list(GEN.rglob("__pycache__")) and not list(GEN.rglob("*.pyc"))
    assert not (PROJECT / "form.html").exists()
    for name in ["types.py", "validator.py", "docs.md", "form.json"]:
        raw = (GEN / name).read_bytes()
        assert b"generated_at" not in raw and b"timestamp" not in raw.lower()
    # 旧 14 道测试文件保持原名/数量（未被本任务改动）
    old_test = Path(__file__).with_name("test_v7_81_e2e.py")
    old_names = [n.name for n in ast.parse(old_test.read_bytes()).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(old_names) == 14 and old_names[0] == "test_t01_schemas_errorcodes_cli_docs_pure_python"
