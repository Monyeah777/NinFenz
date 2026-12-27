"""V7-12 做法变体（继承 + 覆盖）e2e（14 道）。

覆盖 S1–S5：nf-recipe-variant/1 闭合 schema 与真实 nf-recipe/1 base 引用；
create 只存 base 引用 + 差异 overrides + history（零 override/单覆盖/多覆盖，不复制基础全文，sentinel+长度断言）；
effective 由 pinned base + overrides 派生（空 overrides=base）；坏 path/类型不符/不可变身份字段/套用后不合法 → 拒绝零写；
impact 对照真实 <root>/recipes store 最新版本：pinned/latest version+digest、changed_paths、与 overrides 重叠 conflicts；
无升级 ok、无关版本不影响；decide 必须 --confirm --reason --by：adopt 逐冲突 keep_variant|take_base 更新 pin/overrides/history，
keep_pin 留痕保持旧 pin，未解决/非法 choices 零写拒绝；revert 清空 overrides 回落基础并保留旧 history/decision；
tamper（variant_digest / base digest / history）fail-closed；CLI 8 子命令、human 输出、性能与回归、docs §74 / 方案 §10。
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import recipe_variant as rv  # noqa: E402
from nf_app.canonical import digest  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-12_RECIPE_VARIANT_TOP_BENCHMARK.md"
SCHEMA_DIR_RV = SCHEMA_DIR / "recipe-variant"
BASE_SCHEMA_PATH = SCHEMA_DIR_RV / "nf-recipe-variant.schema.json"
EFFECTIVE_SCHEMA = SCHEMA_DIR_RV / "nf-recipe-variant-effective.schema.json"
IMPACT_SCHEMA = SCHEMA_DIR_RV / "nf-recipe-variant-impact.schema.json"
DECISION_SCHEMA = SCHEMA_DIR_RV / "nf-recipe-variant-decision.schema.json"
VERIFY_SCHEMA = SCHEMA_DIR_RV / "nf-recipe-variant-verify.schema.json"
VALIDATION_SCHEMA = SCHEMA_DIR_RV / "nf-recipe-variant-validation.schema.json"
FX = REPO / "app" / "fixtures" / "recipe-variant"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
RV_CODES = [f"NF-RV-{i:03d}" for i in range(1, 11)]
RV_EXITS = [1, 1, 3, 3, 1, 1, 2, 3, 1, 1]
VALID_DEMO = FX / "valid" / "nf-recipe-variant-demo.json"
VALID_ZERO = FX / "valid" / "nf-recipe-variant-zero.json"


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("recipe-variant", "--root", str(root)) if human else ("--json", "recipe-variant", "--root", str(root))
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


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return path


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): _sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    shutil.copytree(FX / "recipes", root / "recipes")
    return root


def _redigest(obj: dict, key: str) -> str:
    return digest({k: v for k, v in obj.items() if k != key})


def _sign(obj: dict, key: str = "variant_digest") -> dict:
    body = {k: v for k, v in obj.items() if k != key}
    obj[key] = digest(body)
    return obj


def _base_v11(old: dict) -> dict:
    """模拟真实基础做法升级：1.0.0 → 1.1.0，改 title/refs.graph/output_presets/parameter_schema。"""
    new = copy.deepcopy(old)
    new["version"] = "1.1.0"
    new["title"] = "起稿演示做法 2.0"
    new["refs"]["graph"]["version"] = "1.1.0"
    new["refs"]["graph"]["digest"] = "8" * 64
    new["output_presets"] = ["md-default", "brief", "review-pack"]
    new["parameter_schema"]["properties"]["tone"]["enum"] = ["formal", "friendly", "casual"]
    new["parameter_schema"]["properties"].pop("depth")
    new["parameter_schema"]["properties"]["audience"] = {"type": "string", "default": "general"}
    return new


def _add_v11(root: Path) -> tuple[dict, dict]:
    old = _read(root / "recipes" / "rcp-variant-demo.v1.0.0.json")
    new = _base_v11(old)
    _write_json(root / "recipes" / "rcp-variant-demo.v1.1.0.json", new)
    return old, new


def _demo_variant_path(root: Path, vid: str) -> Path:
    return root / "recipe-variants" / f"{vid}.json"


def _recipes_tree(root: Path) -> dict:
    return {k: v for k, v in _tree(root).items() if k.startswith("recipes/")}


def _js(obj) -> str:
    return json.dumps(obj, ensure_ascii=True)


# --------------------------------------------------------------------------- q01
def test_q01_schemas_fixtures_help_and_error_codes():
    schema = json.loads(BASE_SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    assert schema["$id"] == "https://ninfenz.dev/app/schema/recipe-variant/nf-recipe-variant.schema.json"
    assert schema["additionalProperties"] is False
    for k in ("schema", "id", "name", "base", "overrides", "history", "variant_digest"):
        assert k in schema["required"], k
    for k in ("baseRef", "historyEntry", "choice", "pointer", "hex64"):
        assert k in schema["$defs"], k
    assert schema["$defs"]["baseRef"]["additionalProperties"] is False
    assert schema["$defs"]["historyEntry"]["additionalProperties"] is False
    assert set(schema["$defs"]["baseRef"]["required"]) == {"recipe_id", "version", "digest"}
    assert schema["properties"]["overrides"]["propertyNames"] == {"$ref": "#/$defs/pointer"}
    assert "notes" in schema["properties"] and "notes" not in schema["required"]
    assert not (SCHEMA_DIR / "nf-recipe-variant.schema.json").exists()  # 子目录，不改顶层 schema 计数
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    for path in (EFFECTIVE_SCHEMA, IMPACT_SCHEMA, DECISION_SCHEMA, VERIFY_SCHEMA, VALIDATION_SCHEMA):
        sub = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(sub)
        assert sub["additionalProperties"] is False, path.name
        assert sub["$id"].startswith("https://ninfenz.dev/app/schema/recipe-variant/"), path.name
    # valid fixtures: schema + semantics valid, digest 复算
    valid = sorted((FX / "valid").glob("*.json"))
    assert [p.name for p in valid] == ["nf-recipe-variant-demo.json", "nf-recipe-variant-zero.json"]
    for p in valid:
        doc = _read(p)
        Draft202012Validator(schema).validate(doc)
        assert rv.validate_variant(doc, FX) == [], (p.name, rv.validate_variant(doc, FX))
        assert doc["variant_digest"] == rv.variant_digest(doc)
    demo = _read(VALID_DEMO)
    assert demo["base"] == {"recipe_id": "rcp-variant-demo", "version": "1.0.0",
                            "digest": digest(_read(FX / "recipes" / "rcp-variant-demo.v1.0.0.json"))}
    assert "起稿演示做法" not in VALID_ZERO.read_text(encoding="utf-8")  # 零覆盖不复制基础 title
    # invalid fixtures → 预期首 issue code
    expected = {
        "inv-bad-base.json": "NF-RV-004", "inv-bad-digest.json": "NF-RV-003", "inv-bad-effective.json": "NF-RV-002",
        "inv-bad-history.json": "NF-RV-010", "inv-bad-output-presets.json": "NF-RV-002",
        "inv-bad-pointer.json": "NF-RV-001", "inv-extra-field.json": "NF-RV-001",
        "inv-immutable-path.json": "NF-RV-002", "inv-type-mismatch.json": "NF-RV-002",
        "inv-unknown-path.json": "NF-RV-002",
    }
    invalid = sorted((FX / "invalid").glob("*.json"))
    assert [p.name for p in invalid] == sorted(expected)
    for p in invalid:
        doc = _read(p)
        issues = rv.validate_variant(doc, FX)
        assert issues and issues[0]["code"] == expected[p.name], (p.name, issues)
        for i in issues:
            assert i["code"] in RV_CODES and i["path"].startswith("$") and i["reason"] and i["fix"], i
    # error codes registered with exits
    for code, ex in zip(RV_CODES, RV_EXITS):
        assert code in CODES and CODES[code]["message"] and CODES[code]["fix"]
        assert CODES[code]["exit"] == ex, (code, CODES[code]["exit"], ex)
    all_codes = [c["code"] for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]]
    assert len(all_codes) == len(set(all_codes))
    # help: 8 子命令 + tokens
    top_help = run_cli("recipe-variant", "--help").stdout
    for token in ("create", "list", "show", "effective", "impact", "decide", "revert", "verify", "recipe-variants"):
        assert token in top_help, token
    flat_all = "".join(top_help.split())
    for sub in ("create", "list", "show", "effective", "impact", "decide", "revert", "verify"):
        r = run_cli("recipe-variant", sub, "--help")
        assert r.returncode == 0 and sub in r.stdout, (sub, r.returncode, r.stdout[:200])
        flat_all += "".join(r.stdout.split())
    for token in ("nf-recipe-variant/1", "keep_variant", "take_base", "keep_pin", "variant_digest"):
        assert token in flat_all, token
    assert "--confirm" in run_cli("recipe-variant", "create", "--help").stdout
    assert "--overrides" in run_cli("recipe-variant", "create", "--help").stdout
    dh = run_cli("recipe-variant", "decide", "--help").stdout
    assert "--choices" in dh and "--confirm" in dh and "--reason" in dh and "--by" in dh and "keep_pin" in dh


# --------------------------------------------------------------------------- q02
def test_q02_zero_override_inherits_base_without_copying_full_recipe(tmp_path: Path):
    root = _root(tmp_path)
    before = _tree(root)
    base_doc = _read(root / "recipes" / "rcp-variant-demo.v1.0.0.json")
    base_dig = digest(base_doc)
    res = _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "零覆盖变体", "--id", "rv_q02-zero",
                  "--confirm", "--at", "2026-12-18T23:31:00+08:00", "--reason", "zero override"))
    assert res["schema"] == "nf-recipe-variant-create/1" and res["status"] == "created"
    assert res["override_paths"] == [] and res["equals_base"] is True and res["effective_digest"] == base_dig
    assert res["base_modified"] is False and res["base"] == {"recipe_id": "rcp-variant-demo", "version": "1.0.0", "digest": base_dig}
    vpath = _demo_variant_path(root, "rv_q02-zero")
    raw = vpath.read_text(encoding="utf-8")
    stored = _read(vpath)
    # 只存 base 引用 + overrides + history：base 的未覆盖字段（title/refs/output_presets/parameter_schema）一个都不在存储里
    for sentinel in ("起稿演示做法", "md-default", "rcp-variant-demo-spec", "4" * 64, "5" * 64, "brief", "parameter_schema"):
        assert sentinel not in raw, sentinel
    assert stored["overrides"] == {}
    assert stored["base"] == {"recipe_id": "rcp-variant-demo", "version": "1.0.0", "digest": base_dig}
    assert len(stored["history"]) == 1 and stored["history"][0]["action"] == "created"
    assert len(raw.encode("utf-8")) < len((root / "recipes" / "rcp-variant-demo.v1.0.0.json").read_bytes())
    # effective（零覆盖）== base 原文、digest 相同
    eff = _ok(_cli(root, "effective", "rv_q02-zero"))
    Draft202012Validator(json.loads(EFFECTIVE_SCHEMA.read_text(encoding="utf-8"))).validate(eff)
    assert eff["effective_recipe"] == base_doc
    assert eff["equals_base"] is True and eff["applied"] == [] and eff["override_paths"] == []
    assert eff["effective_digest"] == base_dig == eff["base_recipe_digest"] == eff["base"]["digest"]
    assert eff["effective_report_digest"] == _redigest(eff, "effective_report_digest")
    v = _ok(_cli(root, "verify", "rv_q02-zero"))
    assert v["verified"] is True and all(v["checks"].values())
    assert v["verify_digest"] == _redigest(v, "verify_digest")
    # base 与 store 其它文件不变；只新增 variant 文件
    after = _tree(root)
    assert {k: val for k, val in after.items() if not k.startswith("recipe-variants/")} == before
    assert set(after) - set(before) == {"recipe-variants/rv_q02-zero.json"}
    assert digest(_read(root / "recipes" / "rcp-variant-demo.v1.0.0.json")) == base_dig
    # 同 id 同内容幂等 already
    res2 = _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "零覆盖变体", "--id", "rv_q02-zero",
                    "--confirm", "--at", "2026-12-18T23:31:00+08:00", "--reason", "zero override"))
    assert res2["status"] == "already" and res2["variant_digest"] == res["variant_digest"]
    assert _tree(root) == after


# --------------------------------------------------------------------------- q03
def test_q03_one_override_stored_as_delta_only_and_effective_applies_it(tmp_path: Path):
    root = _root(tmp_path)
    before = _tree(root)
    base_path = root / "recipes" / "rcp-variant-demo.v1.0.0.json"
    base_raw = base_path.read_bytes()
    base_doc = _read(base_path)
    base_dig = digest(base_doc)
    res = _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--version", "1.0.0", "--name", "单覆盖变体",
                  "--id", "rv_q03-one", "--overrides", _js({"/title": "变体：仅替换标题"}),
                  "--confirm", "--at", "2026-12-18T23:32:00+08:00"))
    assert res["override_paths"] == ["/title"] and res["equals_base"] is False and res["effective_digest"] != base_dig
    vpath = _demo_variant_path(root, "rv_q03-one")
    raw = vpath.read_text(encoding="utf-8")
    stored = _read(vpath)
    assert stored["overrides"] == {"/title": "变体：仅替换标题"}
    assert set(stored) == {"schema", "id", "name", "base", "overrides", "history", "variant_digest"}
    for sentinel in ("起稿演示做法", "md-default", "brief", "rcp-variant-demo-spec", "4" * 64, "parameter_schema", "longform"):
        assert sentinel not in raw, sentinel
    assert "变体：仅替换标题" in raw
    assert len(raw.encode("utf-8")) < len(base_raw)
    # effective = base + 仅 /title 变更，其余字段逐字节相等
    eff = _ok(_cli(root, "effective", "rv_q03-one"))
    expected = copy.deepcopy(base_doc)
    expected["title"] = "变体：仅替换标题"
    assert eff["effective_recipe"] == expected
    assert eff["effective_digest"] == digest(expected) != base_dig
    assert eff["applied"] == [{"path": "/title", "old": "起稿演示做法", "new": "变体：仅替换标题"}]
    assert eff["equals_base"] is False
    # base 字节/digest 未变；仅新增变体文件
    assert base_path.read_bytes() == base_raw and digest(_read(base_path)) == base_dig == stored["base"]["digest"]
    after = _tree(root)
    assert {k: val for k, val in after.items() if not k.startswith("recipe-variants/")} == before
    assert set(after) - set(before) == {"recipe-variants/rv_q03-one.json"}
    # --file 直接读磁盘变体同样派生（同 digest）
    eff2 = _ok(_cli(root, "effective", "--file", str(vpath)))
    assert eff2["effective_digest"] == eff["effective_digest"] and eff2["source"]["kind"] == "file"
    assert eff2["effective_recipe"] == expected


# --------------------------------------------------------------------------- q04
def test_q04_multi_overrides_nested_and_escaped_pointer_are_applied(tmp_path: Path):
    root = _root(tmp_path)
    base_path = root / "recipes" / "rcp-variant-demo.v1.0.0.json"
    base = _read(base_path)
    base["style_id"] = "style-original"
    base["parameter_schema"]["properties"]["x/y~z"] = {"type": "string", "default": "plain"}
    _write_json(base_path, base)
    base_dig = digest(base)
    overrides = {
        "/title": "多覆盖变体",
        "/refs/graph/digest": "9" * 64,
        "/output_presets/1": "brief-variant",
        "/parameter_schema/properties/tone/enum": ["formal", "casual"],
        "/parameter_schema/properties/x~1y~0z/default": "escaped-default",
        "/style_id": "style-variant",
        "/form": "report",
    }
    before = _tree(root)
    res = _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "多覆盖", "--id", "rv_q04-multi",
                  "--overrides", _js(overrides), "--confirm"))
    assert res["override_paths"] == sorted(overrides)
    assert res["equals_base"] is False
    eff = _ok(_cli(root, "effective", "rv_q04-multi"))
    er = eff["effective_recipe"]
    assert er["title"] == "多覆盖变体"
    assert er["refs"]["graph"]["digest"] == "9" * 64 and er["refs"]["spec"] == base["refs"]["spec"]
    assert er["refs"]["pack"] == base["refs"]["pack"]
    assert er["output_presets"] == ["md-default", "brief-variant"]
    assert er["parameter_schema"]["properties"]["tone"]["enum"] == ["formal", "casual"]
    assert er["parameter_schema"]["properties"]["tone"]["default"] == "formal"
    assert er["parameter_schema"]["properties"]["x/y~z"]["default"] == "escaped-default"
    assert er["parameter_schema"]["properties"]["x/y~z"]["type"] == "string"
    assert er["parameter_schema"]["properties"]["depth"] == base["parameter_schema"]["properties"]["depth"]
    assert er["style_id"] == "style-variant" and er["form"] == "report"
    assert eff["effective_digest"] == digest(er)
    assert len(eff["applied"]) == len(overrides) and {a["path"] for a in eff["applied"]} == set(overrides)
    # 存储文档的 variant_digest 可复算；base 未变
    stored = _read(_demo_variant_path(root, "rv_q04-multi"))
    assert stored["variant_digest"] == digest({k: v for k, v in stored.items() if k != "variant_digest"})
    assert digest(_read(base_path)) == base_dig
    after = _tree(root)
    assert {k: val for k, val in after.items() if not k.startswith("recipe-variants/")} == before
    v = _ok(_cli(root, "verify", "rv_q04-multi"))
    assert v["verified"] is True and v["checks"]["overrides"] is True and v["checks"]["effective_recipe"] is True


# --------------------------------------------------------------------------- q05
def test_q05_readonly_commands_zero_write_and_list_show_reports(tmp_path: Path):
    root = _root(tmp_path)
    before = _tree(root)
    empty = _ok(_cli(root, "list"))
    assert empty["count"] == 0 and empty["variants"] == [] and empty["list_digest"] == _redigest(empty, "list_digest")
    assert not (root / "recipe-variants").exists() and _tree(root) == before
    _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "读命令 A", "--id", "rv_q05-a",
             "--overrides", _js({"/title": "A 标题"}), "--confirm"))
    _ok(_cli(root, "create", "--from", "rcp-variant-other", "--name", "读命令 B", "--id", "rv_q05-b", "--confirm"))
    snap = _tree(root)
    lst = _ok(_cli(root, "list"))
    assert lst["schema"] == "nf-recipe-variant-list/1" and lst["count"] == 2
    assert [e["id"] for e in lst["variants"]] == ["rv_q05-a", "rv_q05-b"]
    by = {e["id"]: e for e in lst["variants"]}
    assert by["rv_q05-a"]["override_count"] == 1 and by["rv_q05-a"]["override_paths"] == ["/title"]
    assert by["rv_q05-b"]["override_count"] == 0 and by["rv_q05-b"]["base"]["recipe_id"] == "rcp-variant-other"
    assert all(e["valid"] is True and e["upgrade_available"] is False and e["issue_count"] == 0 for e in lst["variants"])
    assert lst["list_digest"] == _redigest(lst, "list_digest")
    show = _ok(_cli(root, "show", "rv_q05-a"))
    assert show["schema"] == "nf-recipe-variant-show/1" and show["valid"] is True and show["issues"] == []
    assert show["variant"] == _read(_demo_variant_path(root, "rv_q05-a"))
    assert show["variant_digest"] == show["recomputed_digest"] == show["variant"]["variant_digest"]
    assert show["source"]["kind"] == "store"
    eff = _ok(_cli(root, "effective", "--file", str(_demo_variant_path(root, "rv_q05-a"))))
    Draft202012Validator(json.loads(EFFECTIVE_SCHEMA.read_text(encoding="utf-8"))).validate(eff)
    assert eff["source"]["kind"] == "file" and eff["equals_base"] is False
    assert eff["effective_report_digest"] == _redigest(eff, "effective_report_digest")
    imp = _ok(_cli(root, "impact", "rv_q05-a"))
    Draft202012Validator(json.loads(IMPACT_SCHEMA.read_text(encoding="utf-8"))).validate(imp)
    assert imp["status"] == "ok" and imp["upgrade_available"] is False
    assert imp["impact_digest"] == _redigest(imp, "impact_digest")
    ver = _ok(_cli(root, "verify", "--file", str(_demo_variant_path(root, "rv_q05-a"))))
    Draft202012Validator(json.loads(VERIFY_SCHEMA.read_text(encoding="utf-8"))).validate(ver)
    assert ver["verified"] is True and ver["verify_digest"] == _redigest(ver, "verify_digest")
    # 全部只读命令零写（文件树字节一致、无新目录）
    assert _tree(root) == snap
    # 坏 JSON 变体文件：list 显示 invalid 不静默跳过；verify 该 id → NF-RV-001 exit 1
    (root / "recipe-variants" / "rv_q05-broken.json").write_text("{not json", encoding="utf-8")
    lst2 = _ok(_cli(root, "list"))
    assert lst2["count"] == 3
    broken = {e["id"]: e for e in lst2["variants"]}["rv_q05-broken"]
    assert broken["valid"] is False and broken["codes"] == ["NF-RV-001"] and broken["issue_count"] == 1
    assert lst2["list_digest"] == _redigest(lst2, "list_digest")
    _err(_cli(root, "verify", "rv_q05-broken"), "NF-RV-001")


# --------------------------------------------------------------------------- q06
def test_q06_bad_path_type_immutable_recipe_and_schema_rejected_zero_write(tmp_path: Path):
    root = _root(tmp_path)
    before = _tree(root)

    def create_args(overrides, vid="rv_q06-bad"):
        return ("create", "--from", "rcp-variant-demo", "--name", "坏变体", "--id", vid,
                "--overrides", _js(overrides), "--confirm")

    bad_semantics = [
        {"/nope": "x"},
        {"/title": 123},
        {"/output_presets": {"a": 1}},
        {"/parameter_schema/properties/tone/default": 1},
        {"/version": "1.0.1"},
        {"/id": "rcp-hijack"},
        {"/schema": "nf-recipe/2"},
        {"/form": "nonsense"},
        {"/output_presets": []},
        {"/title": ""},
    ]
    for ov in bad_semantics:
        env = _err(_cli(root, *create_args(ov)), "NF-RV-002")
        assert env["result"]["written"] is False
        assert env["result"]["validation"]["valid"] is False
        assert not (root / "recipe-variants").exists()
    bad_structural = [{"title": "x"}, {"/": "x"}, {"/a//b": "x"}, {"/title~2": "x"}]
    for ov in bad_structural:
        _err(_cli(root, *create_args(ov)), "NF-RV-001")
        assert not (root / "recipe-variants").exists()
    # create base 引用未知/版本未知 → NF-RV-002；缺 --confirm / 非 JSON overrides → NF-RV-006；均零写
    _err(_cli(root, "create", "--from", "rcp-none", "--name", "x", "--confirm"), "NF-RV-002")
    _err(_cli(root, "create", "--from", "rcp-variant-demo", "--version", "9.9.9", "--name", "x", "--confirm"), "NF-RV-002")
    _err(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "x", "--id", "rv_q06-noconfirm",
             "--overrides", _js({"/title": "x"})), "NF-RV-006")
    _err(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "x", "--id", "rv_q06-badjson",
             "--overrides", "{oops", "--confirm"), "NF-RV-006")
    _err(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "x", "--id", "rv_q06-arr",
             "--overrides", "[1,2]", "--confirm"), "NF-RV-006")
    assert _tree(root) == before and not (root / "recipe-variants").exists()
    # 合法 create 后：同 id 不同内容 NF-RV-008 零写；同内容 already
    ok = _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "合法", "--id", "rv_q06-ok",
                  "--overrides", _js({"/title": "合法覆盖"}), "--confirm", "--at", "2026-12-18T23:40:00+08:00"))
    assert ok["status"] == "created"
    snap = _tree(root)
    _err(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "合法改名", "--id", "rv_q06-ok", "--confirm"), "NF-RV-008")
    _err(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "合法", "--id", "rv_q06-ok",
             "--overrides", _js({"/title": "不同覆盖"}), "--confirm"), "NF-RV-008")
    assert _tree(root) == snap
    same = _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "合法", "--id", "rv_q06-ok",
                    "--overrides", _js({"/title": "合法覆盖"}), "--confirm", "--at", "2026-12-18T23:40:00+08:00"))
    assert same["status"] == "already" and _tree(root) == snap
    # 非法 fixture 通过 API 校验也报同样 code（不是只靠 CLI）
    assert rv.validate_variant(_read(FX / "invalid" / "inv-type-mismatch.json"), FX)[0]["code"] == "NF-RV-002"


# --------------------------------------------------------------------------- q07
def test_q07_upgrade_impact_lists_old_new_changed_paths_and_conflicts_without_auto_change(tmp_path: Path):
    root = _root(tmp_path)
    ov = {"/title": "升级影响标题", "/parameter_schema/properties/tone/default": "friendly", "/form": "report"}
    _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "升级影响", "--id", "rv_q07-up",
             "--overrides", _js(ov), "--confirm", "--at", "2026-12-18T23:42:00+08:00"))
    vpath = _demo_variant_path(root, "rv_q07-up")
    vraw = vpath.read_bytes()
    vdig = _read(vpath)["variant_digest"]
    eff0 = _ok(_cli(root, "effective", "rv_q07-up"))["effective_digest"]
    old, new = _add_v11(root)
    recipes_before = _recipes_tree(root)
    imp = _ok(_cli(root, "impact", "rv_q07-up"))
    Draft202012Validator(json.loads(IMPACT_SCHEMA.read_text(encoding="utf-8"))).validate(imp)
    assert imp["schema"] == "nf-recipe-variant-impact/1" and imp["status"] == "upgrade_available"
    assert imp["upgrade_available"] is True and imp["version_changed"] is True and imp["digest_changed"] is True
    assert imp["variant_digest"] == vdig
    assert imp["pinned"] == {"recipe_id": "rcp-variant-demo", "version": "1.0.0", "digest": digest(old)}
    assert imp["latest"] == {"recipe_id": "rcp-variant-demo", "version": "1.1.0", "digest": digest(new)}
    assert imp["pinned"]["version"] == "1.0.0" and imp["latest"]["version"] == "1.1.0"
    assert imp["pinned"]["digest"] != imp["latest"]["digest"]
    paths = {c["path"]: c for c in imp["changed_paths"]}
    expected = {"/version", "/title", "/refs/graph/digest", "/refs/graph/version",
                "/parameter_schema/properties/tone/enum/2", "/parameter_schema/properties/audience",
                "/parameter_schema/properties/depth", "/output_presets/2"}
    assert expected <= set(paths), sorted(paths)
    assert paths["/title"] == {"path": "/title", "kind": "changed", "old": "起稿演示做法", "new": "起稿演示做法 2.0"}
    assert paths["/version"]["old"] == "1.0.0" and paths["/version"]["new"] == "1.1.0"
    assert paths["/parameter_schema/properties/audience"]["kind"] == "added" and paths["/parameter_schema/properties/audience"]["new"]["type"] == "string"
    assert paths["/parameter_schema/properties/depth"]["kind"] == "removed"
    assert paths["/parameter_schema/properties/tone/enum/2"] == {"path": "/parameter_schema/properties/tone/enum/2", "kind": "added", "new": "casual"}
    assert paths["/output_presets/2"] == {"path": "/output_presets/2", "kind": "added", "new": "review-pack"}
    assert paths["/refs/graph/digest"]["old"] == "4" * 64 and paths["/refs/graph/digest"]["new"] == "8" * 64
    # 冲突只来自与 overrides 重叠的改动；未改动的 override 归 unaffected
    assert [c["path"] for c in imp["conflicts"]] == ["/title"]
    assert set(imp["unaffected_overrides"]) == {"/parameter_schema/properties/tone/default", "/form"}
    cf = imp["conflicts"][0]
    assert cf["override_value"] == "升级影响标题" and cf["resolution_options"] == ["keep_variant", "take_base"]
    assert [b["path"] for b in cf["base_changes"]] == ["/title"] and cf["base_changes"][0]["kind"] == "changed"
    assert imp["summary"] == {"changed_paths": len(imp["changed_paths"]), "conflicts": 1, "unaffected_overrides": 2}
    assert imp["auto_applied"] is False and imp["base_modified"] is False
    assert imp["impact_digest"] == _redigest(imp, "impact_digest")
    # 不自动改变体/不自动改 base
    assert vpath.read_bytes() == vraw
    assert _recipes_tree(root) == recipes_before
    eff1 = _ok(_cli(root, "effective", "rv_q07-up"))
    assert eff1["effective_digest"] == eff0
    er = eff1["effective_recipe"]
    assert er["title"] == "升级影响标题" and er["version"] == "1.0.0"
    assert "audience" not in er["parameter_schema"]["properties"]
    assert er["output_presets"] == ["md-default", "brief"]
    assert _ok(_cli(root, "verify", "rv_q07-up"))["verified"] is True
    assert _ok(_cli(root, "show", "rv_q07-up"))["variant"]["base"]["version"] == "1.0.0"
    # --file 与 store id 报告一致
    imp_file = _ok(_cli(root, "impact", "--file", str(vpath)))
    assert imp_file["impact_digest"] == imp["impact_digest"]


# --------------------------------------------------------------------------- q08
def test_q08_conflict_overlap_parent_child_and_unaffected_overrides(tmp_path: Path):
    root = _root(tmp_path)
    ov = {
        "/parameter_schema/properties/tone": {"type": "string", "enum": ["formal", "friendly"], "default": "friendly"},
        "/parameter_schema/properties/depth": {"type": "string", "enum": ["short", "deep"], "default": "deep"},
        "/parameter_schema/properties/brief/title": "要点（变体）",
        "/output_presets/0": "md-variant",
        "/refs/graph/version": "1.0.0-variant",
    }
    _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "重叠语义", "--id", "rv_q08-overlap",
             "--overrides", _js(ov), "--confirm"))
    _add_v11(root)
    vpath = _demo_variant_path(root, "rv_q08-overlap")
    snap = _tree(root)
    imp = _ok(_cli(root, "impact", "rv_q08-overlap"))
    assert imp["upgrade_available"] is True
    conflicts = {c["path"]: c for c in imp["conflicts"]}
    # override 整个 tone 对象 ↔ base 改 tone/enum/2（子路径）→ 重叠冲突
    assert set(conflicts) == {"/parameter_schema/properties/tone", "/parameter_schema/properties/depth", "/refs/graph/version"}, sorted(conflicts)
    tone_changes = [b["path"] for b in conflicts["/parameter_schema/properties/tone"]["base_changes"]]
    assert tone_changes == ["/parameter_schema/properties/tone/enum/2"], tone_changes
    assert conflicts["/parameter_schema/properties/tone"]["override_value"] == ov["/parameter_schema/properties/tone"]
    depth_changes = conflicts["/parameter_schema/properties/depth"]["base_changes"]
    assert depth_changes == [{"path": "/parameter_schema/properties/depth", "kind": "removed",
                               "old": {"type": "string", "enum": ["short", "deep"], "default": "short"}}]
    ref_change = conflicts["/refs/graph/version"]["base_changes"]
    assert ref_change[0]["kind"] == "changed" and ref_change[0]["old"] == "1.0.0" and ref_change[0]["new"] == "1.1.0"
    # 兄弟路径改动 / 未变的 /output_presets/0 → 不冲突
    assert imp["unaffected_overrides"] == ["/output_presets/0", "/parameter_schema/properties/brief/title"]
    for c in conflicts.values():
        assert c["resolution_options"] == ["keep_variant", "take_base"] and c["base_changes"]
    # 不相关改动（refs.graph.digest、audience、version 等）不算冲突
    assert "/refs/graph/digest" in {c["path"] for c in imp["changed_paths"]}
    assert imp["impact_digest"] == _redigest(imp, "impact_digest")
    assert _tree(root) == snap  # impact 只读


# --------------------------------------------------------------------------- q09
def test_q09_no_upgrade_ok_and_unrelated_versions_ignored_and_pinned_latest_ok(tmp_path: Path):
    root = _root(tmp_path)
    _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "无升级", "--id", "rv_q09-ok",
             "--overrides", _js({"/title": "无升级变体"}), "--confirm"))
    imp = _ok(_cli(root, "impact", "rv_q09-ok"))
    assert imp["status"] == "ok" and imp["upgrade_available"] is False
    assert imp["changed_paths"] == [] and imp["conflicts"] == [] and imp["unaffected_overrides"] == ["/title"]
    assert imp["pinned"] == imp["latest"] == imp["pinned"]
    assert imp["version_changed"] is False and imp["digest_changed"] is False
    assert imp["summary"] == {"changed_paths": 0, "conflicts": 0, "unaffected_overrides": 1}
    assert imp["auto_applied"] is False and imp["impact_digest"] == _redigest(imp, "impact_digest")
    # 加一个无关 recipe id/版本：不影响本变体
    unrelated = copy.deepcopy(_read(root / "recipes" / "rcp-variant-other.v1.0.0.json"))
    unrelated["id"] = "rcp-unrelated"
    unrelated["version"] = "9.4.2"
    unrelated["title"] = "无关做法"
    _write_json(root / "recipes" / "rcp-unrelated.9.4.2.json", unrelated)
    again = _ok(_cli(root, "impact", "rv_q09-ok"))
    assert again["status"] == "ok" and again["upgrade_available"] is False
    assert again["pinned"] == imp["pinned"] and again["latest"] == imp["latest"]
    assert again["changed_paths"] == [] and again["conflicts"] == []
    # 基础升级后：新变体显式钉住最新 1.1.0 → 已是 latest → ok（不是 upgrade_available）
    _old, new = _add_v11(root)
    res = _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--version", "1.1.0", "--name", "钉最新",
                   "--id", "rv_q09-latest", "--overrides", _js({"/title": "最新版变体"}), "--confirm"))
    assert res["base"]["version"] == "1.1.0" and res["base"]["digest"] == digest(new)
    imp2 = _ok(_cli(root, "impact", "rv_q09-latest"))
    assert imp2["status"] == "ok" and imp2["upgrade_available"] is False
    assert imp2["pinned"] == imp2["latest"] == {"recipe_id": "rcp-variant-demo", "version": "1.1.0", "digest": digest(new)}
    assert imp2["changed_paths"] == [] and imp2["conflicts"] == [] and imp2["version_changed"] is False and imp2["digest_changed"] is False
    # 原钉 1.0.0 的变体现报 upgrade_available（对照真实 store 最新）
    imp3 = _ok(_cli(root, "impact", "rv_q09-ok"))
    assert imp3["status"] == "upgrade_available" and imp3["upgrade_available"] is True
    assert imp3["pinned"]["version"] == "1.0.0" and imp3["latest"]["version"] == "1.1.0"
    assert _ok(_cli(root, "verify", "rv_q09-ok"))["verified"] is True


# --------------------------------------------------------------------------- q10
def test_q10_adopt_decision_updates_pin_overrides_history_and_respects_keep_variant(tmp_path: Path):
    root = _root(tmp_path)
    ov = {"/title": "变体标题", "/parameter_schema/properties/tone/default": "friendly", "/form": "report"}
    _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "决定采用", "--id", "rv_q10-adopt",
             "--overrides", _js(ov), "--confirm", "--at", "2026-12-18T23:45:00+08:00"))
    _ok(_cli(root, "create", "--from", "rcp-variant-other", "--name", "别的变体", "--id", "rv_q10-other",
             "--overrides", _js({"/title": "其它变体标题"}), "--confirm"))
    old, new = _add_v11(root)
    vpath = _demo_variant_path(root, "rv_q10-adopt")
    before = _read(vpath)
    vdig_before = before["variant_digest"]
    eff_before = _ok(_cli(root, "effective", "rv_q10-adopt"))["effective_digest"]
    other_before = _demo_variant_path(root, "rv_q10-other").read_bytes()
    recipes_before = _recipes_tree(root)
    snap = _tree(root)
    imp = _ok(_cli(root, "impact", "rv_q10-adopt"))
    assert [c["path"] for c in imp["conflicts"]] == ["/title"]
    assert imp["unaffected_overrides"] == ["/form", "/parameter_schema/properties/tone/default"]
    # 未解决冲突 → NF-RV-005 零写（missing 列出）
    env = _err(_cli(root, "decide", "rv_q10-adopt", "--action", "adopt", "--confirm", "--reason", "升级", "--by", "alice"), "NF-RV-005")
    assert env["result"]["written"] is False and env["result"]["missing"] == ["/title"]
    assert _tree(root) == snap
    # 缺 --confirm / --reason / --by → NF-RV-006 零写
    choices = {"/title": "keep_variant"}
    _err(_cli(root, "decide", "rv_q10-adopt", "--action", "adopt", "--choices", _js(choices), "--reason", "升级", "--by", "alice"), "NF-RV-006")
    _err(_cli(root, "decide", "rv_q10-adopt", "--action", "adopt", "--choices", _js(choices), "--confirm", "--by", "alice"), "NF-RV-006")
    _err(_cli(root, "decide", "rv_q10-adopt", "--action", "adopt", "--choices", _js(choices), "--confirm", "--reason", "升级"), "NF-RV-006")
    assert _tree(root) == snap
    dec = _ok(_cli(root, "decide", "rv_q10-adopt", "--action", "adopt", "--choices", _js(choices), "--confirm",
                   "--reason", "接受 1.1.0，标题保留变体", "--by", "alice", "--at", "2026-12-18T23:50:00+08:00"))
    Draft202012Validator(json.loads(DECISION_SCHEMA.read_text(encoding="utf-8"))).validate(dec)
    assert dec["schema"] == "nf-recipe-variant-decision/1" and dec["action"] == "adopt" and dec["status"] == "adopted"
    assert dec["written"] is True and dec["fallback_to_base"] is False
    assert dec["by"] == "alice" and dec["reason"] == "接受 1.1.0，标题保留变体" and dec["at"] == "2026-12-18T23:50:00+08:00"
    assert dec["decision_id"].startswith("dec_") and dec["history_seq"] == 2
    assert dec["base_before"] == {"recipe_id": "rcp-variant-demo", "version": "1.0.0", "digest": digest(old)}
    assert dec["base_after"] == {"recipe_id": "rcp-variant-demo", "version": "1.1.0", "digest": digest(new)}
    assert dec["overrides_before"] == sorted(ov) and dec["overrides_after"] == sorted(ov) and dec["removed_overrides"] == []
    assert dec["choices"] == [{"path": "/title", "choice": "keep_variant"}] and dec["conflict_paths"] == ["/title"]
    assert dec["variant_digest_before"] == vdig_before
    assert dec["variant_digest_after"] == _read(vpath)["variant_digest"] != vdig_before
    assert dec["effective_digest_before"] == eff_before and dec["effective_digest_after"] != eff_before
    assert dec["decision_digest"] == _redigest(dec, "decision_digest")
    # 存储：pin/base digest/overrides/history 更新；旧 history 保留
    stored = _read(vpath)
    assert stored["base"] == dec["base_after"] and stored["overrides"] == ov
    assert stored["history"][0] == before["history"][0]
    assert [h["action"] for h in stored["history"]] == ["created", "adopted"]
    h = stored["history"][1]
    assert h["seq"] == 2 and h["by"] == "alice" and h["reason"] == "接受 1.1.0，标题保留变体"
    assert h["decision_id"] == dec["decision_id"] and h["at"] == dec["at"]
    assert h["base_before"] == dec["base_before"] and h["base_after"] == dec["base_after"]
    assert h["overrides_before"] == sorted(ov) and h["overrides_after"] == sorted(ov)
    assert h["choices"] == [{"path": "/title", "choice": "keep_variant"}]
    assert h["variant_digest_before"] == vdig_before
    assert stored["variant_digest"] == digest({k: v for k, v in stored.items() if k != "variant_digest"})
    # effective 用新 base：kept override 生效、unaffected override 保留、新 base 改动带入
    eff = _ok(_cli(root, "effective", "rv_q10-adopt"))
    er = eff["effective_recipe"]
    assert er["title"] == "变体标题" and er["version"] == "1.1.0" and er["form"] == "report"
    tone = er["parameter_schema"]["properties"]["tone"]
    assert tone["default"] == "friendly" and tone["enum"] == ["formal", "friendly", "casual"]
    assert er["output_presets"] == ["md-default", "brief", "review-pack"]
    assert "audience" in er["parameter_schema"]["properties"] and "depth" not in er["parameter_schema"]["properties"]
    assert er["refs"]["graph"]["digest"] == "8" * 64
    assert eff["effective_digest"] == digest(er) == dec["effective_digest_after"] and eff["equals_base"] is False
    assert eff["base"]["version"] == "1.1.0"
    # 基础/其它变体不被修改；只有本变体文件变
    after = _tree(root)
    assert {k: val for k, val in after.items() if not k.startswith("recipe-variants/")} == recipes_before
    assert _demo_variant_path(root, "rv_q10-other").read_bytes() == other_before
    assert set(after) == set(snap) and {k for k in after if after[k] != snap[k]} == {"recipe-variants/rv_q10-adopt.json"}
    # verify / impact after：已最新
    v = _ok(_cli(root, "verify", "rv_q10-adopt"))
    assert v["verified"] is True and all(v["checks"].values())
    imp2 = _ok(_cli(root, "impact", "rv_q10-adopt"))
    assert imp2["status"] == "ok" and imp2["upgrade_available"] is False and imp2["pinned"]["version"] == "1.1.0"


# --------------------------------------------------------------------------- q11
def test_q11_keep_pin_records_decision_changes_nothing_else_and_stays_upgrade_available(tmp_path: Path):
    root = _root(tmp_path)
    ov = {"/title": "保持 pin 的变体"}
    _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "保持旧 pin", "--id", "rv_q11-pin",
             "--overrides", _js(ov), "--confirm", "--at", "2026-12-18T23:51:00+08:00"))
    old, new = _add_v11(root)
    vpath = _demo_variant_path(root, "rv_q11-pin")
    before = _read(vpath)
    before_bytes = vpath.read_bytes()
    eff0 = _ok(_cli(root, "effective", "rv_q11-pin"))["effective_digest"]
    recipes_before = _recipes_tree(root)
    # 缺参数 / keep_pin 带 choices → NF-RV-006 零写
    _err(_cli(root, "decide", "rv_q11-pin", "--action", "keep_pin", "--reason", "先保持", "--by", "bob"), "NF-RV-006")
    _err(_cli(root, "decide", "rv_q11-pin", "--action", "keep_pin", "--confirm", "--by", "bob"), "NF-RV-006")
    _err(_cli(root, "decide", "rv_q11-pin", "--action", "keep_pin", "--confirm", "--reason", "先保持"), "NF-RV-006")
    _err(_cli(root, "decide", "rv_q11-pin", "--action", "keep_pin", "--choices", _js({"/title": "keep_variant"}),
             "--confirm", "--reason", "先保持", "--by", "bob"), "NF-RV-006")
    _err(_cli(root, "decide", "rv_q11-pin", "--action", "bogus", "--confirm", "--reason", "先保持", "--by", "bob"), "NF-RV-006")
    assert vpath.read_bytes() == before_bytes
    dec = _ok(_cli(root, "decide", "rv_q11-pin", "--action", "keep_pin", "--confirm",
                   "--reason", "先保持 1.0.0，等待评估", "--by", "bob", "--at", "2026-12-18T23:55:00+08:00"))
    Draft202012Validator(json.loads(DECISION_SCHEMA.read_text(encoding="utf-8"))).validate(dec)
    assert dec["action"] == "keep_pin" and dec["status"] == "pinned_kept" and dec["written"] is True
    assert dec["base_before"] == dec["base_after"] == before["base"]
    assert dec["overrides_before"] == dec["overrides_after"] == ["/title"] and dec["removed_overrides"] == []
    assert dec["choices"] == [] and dec["conflict_paths"] == ["/title"] and dec["fallback_to_base"] is False
    assert dec["variant_digest_before"] == before["variant_digest"]
    assert dec["variant_digest_after"] != before["variant_digest"]
    assert dec["effective_digest_before"] == dec["effective_digest_after"] == eff0
    assert dec["history_seq"] == 2 and dec["decision_digest"] == _redigest(dec, "decision_digest")
    stored = _read(vpath)
    assert stored["base"] == before["base"] and stored["overrides"] == before["overrides"]
    assert stored["variant_digest"] == dec["variant_digest_after"] == digest({k: v for k, v in stored.items() if k != "variant_digest"})
    assert stored["history"][0] == before["history"][0]
    assert [h["action"] for h in stored["history"]] == ["created", "kept_pin"]
    h = stored["history"][1]
    assert h["seq"] == 2 and h["by"] == "bob" and h["reason"] == "先保持 1.0.0，等待评估"
    assert h["choices"] == [] and h["decision_id"] == dec["decision_id"] and h["variant_digest_before"] == before["variant_digest"]
    # base 未改；impact 仍提示升级（keep_pin 不吞掉提示）；effective 仍用旧 pin
    assert _recipes_tree(root) == recipes_before
    imp = _ok(_cli(root, "impact", "rv_q11-pin"))
    assert imp["status"] == "upgrade_available" and imp["upgrade_available"] is True
    assert imp["pinned"]["version"] == "1.0.0" and [c["path"] for c in imp["conflicts"]] == ["/title"]
    eff = _ok(_cli(root, "effective", "rv_q11-pin"))
    assert eff["effective_digest"] == eff0 and eff["effective_recipe"]["version"] == "1.0.0"
    assert eff["effective_recipe"]["title"] == "保持 pin 的变体"
    assert "audience" not in eff["effective_recipe"]["parameter_schema"]["properties"]
    assert _ok(_cli(root, "verify", "rv_q11-pin"))["verified"] is True
    # 无升级时 decide adopt / keep_pin → NF-RV-009 零写
    _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--version", "1.1.0", "--name", "无升级可决定",
             "--id", "rv_q11-latest", "--overrides", _js({"/title": "最新"}), "--confirm"))
    snap = _tree(root)
    _err(_cli(root, "decide", "rv_q11-latest", "--action", "adopt", "--confirm", "--reason", "r", "--by", "b"), "NF-RV-009")
    _err(_cli(root, "decide", "rv_q11-latest", "--action", "keep_pin", "--confirm", "--reason", "r", "--by", "b"), "NF-RV-009")
    assert _tree(root) == snap


# --------------------------------------------------------------------------- q12
def test_q12_invalid_or_unresolved_choices_rejected_zero_write_and_take_base_drops_override(tmp_path: Path):
    root = _root(tmp_path)
    ov = {"/title": "变体标题", "/parameter_schema/properties/depth/default": "deep",
          "/refs/graph/digest": "9" * 64, "/form": "report"}
    _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "冲突决定", "--id", "rv_q12-decide",
             "--overrides", _js(ov), "--confirm"))
    _add_v11(root)
    vpath = _demo_variant_path(root, "rv_q12-decide")
    snap_v = vpath.read_bytes()
    base_snap = _recipes_tree(root)
    imp = _ok(_cli(root, "impact", "rv_q12-decide"))
    conflicts = [c["path"] for c in imp["conflicts"]]
    assert conflicts == ["/parameter_schema/properties/depth/default", "/refs/graph/digest", "/title"]
    assert imp["unaffected_overrides"] == ["/form"]

    def bad(choices, code="NF-RV-005"):
        args = ["decide", "rv_q12-decide", "--action", "adopt", "--confirm", "--reason", "决定", "--by", "carol"]
        if choices is not None:
            args += ["--choices", _js(choices)]
        env = _err(_cli(root, *args), code)
        assert vpath.read_bytes() == snap_v
        assert _recipes_tree(root) == base_snap
        assert _read(vpath)["history"] == _read(vpath)["history"][:1]
        return env

    # 无 choices → 三个冲突都 missing
    env = bad(None)
    assert env["result"]["missing"] == conflicts and env["result"]["written"] is False
    # 缺一个冲突
    env = bad({"/title": "keep_variant", "/refs/graph/digest": "take_base"})
    assert env["result"]["missing"] == ["/parameter_schema/properties/depth/default"]
    # 非冲突/未知 path
    env = bad({"/title": "keep_variant", "/refs/graph/digest": "take_base",
               "/parameter_schema/properties/depth/default": "take_base", "/form": "take_base"})
    assert env["result"]["unknown"] == ["/form"]
    # 非法 choice 值
    env = bad({"/title": "merge", "/refs/graph/digest": "take_base",
               "/parameter_schema/properties/depth/default": "take_base"})
    assert env["result"]["invalid"] == "/title"
    # keep_variant 在新 base 上不可套用（depth 已被新 base 移除）→ 005 零写
    env = bad({"/title": "keep_variant", "/refs/graph/digest": "take_base",
               "/parameter_schema/properties/depth/default": "keep_variant"})
    assert any(i["path"] == '$' + '.overrides["/parameter_schema/properties/depth/default"]' for i in env["result"]["issues"])
    # choices 不是对象 → 006 零写
    _err(_cli(root, "decide", "rv_q12-decide", "--action", "adopt", "--choices", "[1,2]", "--confirm",
              "--reason", "决定", "--by", "carol"), "NF-RV-006")
    assert vpath.read_bytes() == snap_v and _recipes_tree(root) == base_snap
    # 合法 choices：/title keep_variant；depth、graph digest take_base（放弃 override，采用新 base 值）
    good = {"/title": "keep_variant", "/refs/graph/digest": "take_base",
            "/parameter_schema/properties/depth/default": "take_base"}
    dec = _ok(_cli(root, "decide", "rv_q12-decide", "--action", "adopt", "--choices", _js(good), "--confirm",
                   "--reason", "保留标题，其余采用新 base", "--by", "carol"))
    assert dec["status"] == "adopted" and dec["choices"] == [{"path": k, "choice": good[k]} for k in sorted(good)]
    assert dec["overrides_before"] == sorted(ov)
    assert dec["overrides_after"] == ["/form", "/title"]
    assert dec["removed_overrides"] == ["/parameter_schema/properties/depth/default", "/refs/graph/digest"]
    assert dec["conflict_paths"] == conflicts
    stored = _read(vpath)
    assert stored["overrides"] == {"/title": "变体标题", "/form": "report"}
    assert stored["history"][1]["choices"] == [{"path": k, "choice": good[k]} for k in sorted(good)]
    assert stored["base"]["version"] == "1.1.0"
    eff = _ok(_cli(root, "effective", "rv_q12-decide"))
    er = eff["effective_recipe"]
    assert er["title"] == "变体标题" and er["form"] == "report" and er["version"] == "1.1.0"
    assert er["refs"]["graph"]["digest"] == "8" * 64 and er["refs"]["graph"]["version"] == "1.1.0"
    assert "depth" not in er["parameter_schema"]["properties"]
    assert eff["applied"] and {a["path"] for a in eff["applied"]} == {"/title", "/form"}
    assert eff["effective_digest"] == digest(er) == dec["effective_digest_after"]
    assert _ok(_cli(root, "verify", "rv_q12-decide"))["verified"] is True
    assert _recipes_tree(root) == base_snap


# --------------------------------------------------------------------------- q13
def test_q13_revert_clears_overrides_falls_back_to_base_and_keeps_old_decisions(tmp_path: Path):
    root = _root(tmp_path)
    ov = {"/title": "回落前标题", "/form": "report"}
    _ok(_cli(root, "create", "--from", "rcp-variant-demo", "--name", "可回落变体", "--id", "rv_q13-revert",
             "--overrides", _js(ov), "--confirm"))
    _old, new = _add_v11(root)
    vpath = _demo_variant_path(root, "rv_q13-revert")
    base_dig = digest(new)
    recipes_before = _recipes_tree(root)
    _ok(_cli(root, "create", "--from", "rcp-variant-other", "--name", "旁观变体", "--id", "rv_q13-other",
             "--overrides", _js({"/title": "旁观"}), "--confirm"))
    other_before = _demo_variant_path(root, "rv_q13-other").read_bytes()
    # 先 adopt（保留 /title[keep_variant]，/form 自动保留）→ history 2 条
    dec1 = _ok(_cli(root, "decide", "rv_q13-revert", "--action", "adopt", "--choices", _js({"/title": "keep_variant"}),
                    "--confirm", "--reason", "采用 1.1.0 保留标题", "--by", "alice", "--at", "2026-12-18T23:56:00+08:00"))
    assert dec1["status"] == "adopted" and dec1["base_after"] == {"recipe_id": "rcp-variant-demo", "version": "1.1.0", "digest": base_dig}
    d1 = _read(vpath)
    dig1 = d1["variant_digest"]
    hist1 = copy.deepcopy(d1["history"])
    assert [h["action"] for h in hist1] == ["created", "adopted"]
    eff1 = _ok(_cli(root, "effective", "rv_q13-revert"))
    assert eff1["effective_recipe"]["title"] == "回落前标题" and eff1["effective_recipe"]["version"] == "1.1.0"
    snap_v = vpath.read_bytes()
    # 缺 --confirm / --reason / --by → NF-RV-006 零写
    _err(_cli(root, "revert", "rv_q13-revert", "--reason", "回到基础", "--by", "bob"), "NF-RV-006")
    _err(_cli(root, "revert", "rv_q13-revert", "--confirm", "--by", "bob"), "NF-RV-006")
    _err(_cli(root, "revert", "rv_q13-revert", "--confirm", "--reason", "回到基础"), "NF-RV-006")
    assert vpath.read_bytes() == snap_v
    rev = _ok(_cli(root, "revert", "rv_q13-revert", "--confirm", "--reason", "放弃变体覆盖，回落基础",
                   "--by", "bob", "--at", "2026-12-18T23:59:00+08:00"))
    Draft202012Validator(json.loads(DECISION_SCHEMA.read_text(encoding="utf-8"))).validate(rev)
    assert rev["action"] == "revert" and rev["status"] == "reverted" and rev["written"] is True
    assert rev["fallback_to_base"] is True and rev["by"] == "bob" and rev["reason"] == "放弃变体覆盖，回落基础"
    assert rev["base_before"] == rev["base_after"] == {"recipe_id": "rcp-variant-demo", "version": "1.1.0", "digest": base_dig}
    assert rev["overrides_before"] == ["/form", "/title"] and rev["overrides_after"] == []
    assert rev["removed_overrides"] == ["/form", "/title"] and rev["choices"] == [] and rev["conflict_paths"] == []
    assert rev["variant_digest_before"] == dig1 and rev["variant_digest_after"] != dig1
    assert rev["effective_digest_before"] == eff1["effective_digest"]
    assert rev["effective_digest_after"] == base_dig == rev["base_after"]["digest"]
    assert rev["history_seq"] == 3 and rev["decision_digest"] == _redigest(rev, "decision_digest")
    # 存储：overrides 清空、base 不变、旧 history/旧 decision 原样保留、追加 reverted 记录
    stored = _read(vpath)
    assert stored["overrides"] == {} and stored["base"] == rev["base_after"]
    assert [h["action"] for h in stored["history"]] == ["created", "adopted", "reverted"]
    assert stored["history"][:2] == hist1
    assert stored["history"][1]["choices"] == [{"path": "/title", "choice": "keep_variant"}]
    assert stored["history"][1]["decision_id"] == dec1["decision_id"]
    hr = stored["history"][2]
    assert hr["seq"] == 3 and hr["by"] == "bob" and hr["reason"] == "放弃变体覆盖，回落基础"
    assert hr["variant_digest_before"] == dig1 and hr["overrides_before"] == ["/form", "/title"]
    assert hr["overrides_after"] == [] and hr["choices"] == [] and hr["decision_id"] == rev["decision_id"]
    assert stored["variant_digest"] == rev["variant_digest_after"] == digest({k: v for k, v in stored.items() if k != "variant_digest"})
    # effective == base（新 base 全文），说明有效=base；equals_base true
    eff = _ok(_cli(root, "effective", "rv_q13-revert"))
    assert eff["equals_base"] is True and eff["override_paths"] == [] and eff["applied"] == []
    assert eff["effective_recipe"] == new and eff["effective_digest"] == base_dig == eff["base"]["digest"]
    assert eff["effective_report_digest"] == _redigest(eff, "effective_report_digest")
    v = _ok(_cli(root, "verify", "rv_q13-revert"))
    assert v["verified"] is True and all(v["checks"].values())
    imp = _ok(_cli(root, "impact", "rv_q13-revert"))
    assert imp["status"] == "ok" and imp["upgrade_available"] is False and imp["unaffected_overrides"] == []
    # 再次 revert → overrides 已空 → NF-RV-009 零写；base/其它变体不变
    snap2 = _tree(root)
    _err(_cli(root, "revert", "rv_q13-revert", "--confirm", "--reason", "再来", "--by", "bob"), "NF-RV-009")
    assert _tree(root) == snap2
    assert _recipes_tree(root) == recipes_before
    assert _demo_variant_path(root, "rv_q13-other").read_bytes() == other_before


# --------------------------------------------------------------------------- q14
def test_q14_cli_usage_human_tamper_perf_docs_and_regression(tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _root(tmp_path)
    # --- usage errors
    for cmd in ("show", "effective", "impact", "verify"):
        _err(_cli(root, cmd), "NF-RV-006")
    _err(_cli(root, "show", "rv_nope"), "NF-RV-007")
    _err(_cli(root, "show", "not-a-variant"), "NF-RV-007")
    _err(_cli(root, "show", "--file", str(tmp_path / "missing.json")), "NF-RV-007")
    _err(_cli(root, "show", "rv_x", "--file", str(VALID_DEMO)), "NF-RV-006")
    _err(_cli(root, "decide", "rv_nope", "--action", "adopt", "--confirm", "--reason", "r", "--by", "b"), "NF-RV-007")
    _err(_cli(root, "decide", "not-valid", "--action", "adopt", "--confirm", "--reason", "r", "--by", "b"), "NF-RV-007")
    _err(_cli(root, "decide", "rv_x", "--action", "bogus", "--confirm", "--reason", "r", "--by", "b"), "NF-RV-006")
    # --- human outputs
    hc = _cli(root, "create", "--from", "rcp-variant-demo", "--name", "人读变体", "--id", "rv_q14-human",
              "--overrides", _js({"/title": "人读标题"}), "--confirm", human=True)
    assert hc.returncode == 0 and "rv_q14-human" in hc.stdout and "created" in hc.stdout and "equals_base=False" in hc.stdout
    assert "未复制基础全文" in hc.stdout
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and "rv_q14-human" in hl.stdout and "overrides=1" in hl.stdout
    hs = _cli(root, "show", "rv_q14-human", human=True)
    assert hs.returncode == 0 and "rv_q14-human" in hs.stdout and "history#1 created" in hs.stdout and "/title" in hs.stdout
    he = _cli(root, "effective", "rv_q14-human", human=True)
    assert he.returncode == 0 and "effective_digest=" in he.stdout and "人读标题" in he.stdout and "equals_base=False" in he.stdout
    hi = _cli(root, "impact", "rv_q14-human", human=True)
    assert hi.returncode == 0 and "upgrade_available=False" in hi.stdout and "auto_applied=False" in hi.stdout
    hv = _cli(root, "verify", "rv_q14-human", human=True)
    assert hv.returncode == 0 and "verified=True" in hv.stdout
    _add_v11(root)
    hd = _cli(root, "decide", "rv_q14-human", "--action", "adopt", "--choices", _js({"/title": "keep_variant"}),
              "--confirm", "--reason", "人读决定", "--by", "h", human=True)
    assert hd.returncode == 0 and "status=adopted" in hd.stdout and "action=adopt" in hd.stdout and "history_seq=2" in hd.stdout
    hr = _cli(root, "revert", "rv_q14-human", "--confirm", "--reason", "人读回落", "--by", "h", human=True)
    assert hr.returncode == 0 and "status=reverted" in hr.stdout and "fallback_to_base=True" in hr.stdout
    # --- tamper: variant_digest mismatch → NF-RV-003 exit 3 for all relevant commands, zero write
    vpath = _demo_variant_path(root, "rv_q14-human")
    good_raw = vpath.read_bytes()
    tampered = _read(vpath)
    tampered["name"] = "被篡改的变体名"
    _write_json(vpath, tampered)
    snap = _tree(root)
    _err(_cli(root, "verify", "rv_q14-human"), "NF-RV-003")
    _err(_cli(root, "show", "rv_q14-human"), "NF-RV-003")
    _err(_cli(root, "effective", "rv_q14-human"), "NF-RV-003")
    _err(_cli(root, "impact", "rv_q14-human"), "NF-RV-003")
    _err(_cli(root, "decide", "rv_q14-human", "--action", "keep_pin", "--confirm", "--reason", "r", "--by", "b"), "NF-RV-003")
    _err(_cli(root, "revert", "rv_q14-human", "--confirm", "--reason", "r", "--by", "b"), "NF-RV-003")
    assert _tree(root) == snap
    env = _err(_cli(root, "verify", "rv_q14-human"), "NF-RV-003")
    assert env["result"]["verified"] is False and env["result"]["checks"]["digest"] is False and env["result"]["checks"]["schema"] is True
    assert env["result"]["verify_digest"] == _redigest(env["result"], "verify_digest")
    vpath.write_bytes(good_raw)
    # --- tamper history (seq) with recomputed digest → NF-RV-010
    bad_hist = copy.deepcopy(_read(vpath))
    bad_hist["history"][0]["seq"] = 2
    _sign(bad_hist)
    _write_json(vpath, bad_hist)
    env = _err(_cli(root, "verify", "rv_q14-human"), "NF-RV-010")
    assert any(i["code"] == "NF-RV-010" for i in env["result"]["issues"]) and env["result"]["checks"]["history"] is False
    _err(_cli(root, "effective", "rv_q14-human"), "NF-RV-010")
    _err(_cli(root, "impact", "rv_q14-human"), "NF-RV-010")
    _err(_cli(root, "decide", "rv_q14-human", "--action", "keep_pin", "--confirm", "--reason", "r", "--by", "b"), "NF-RV-010")
    _err(_cli(root, "revert", "rv_q14-human", "--confirm", "--reason", "r", "--by", "b"), "NF-RV-010")
    hs2 = _ok(_cli(root, "show", "rv_q14-human"))
    assert hs2["valid"] is False and any(i["code"] == "NF-RV-010" for i in hs2["issues"])
    vpath.write_bytes(good_raw)
    # --- tamper base recipe in place → NF-RV-004 exit 3；恢复后 ok
    base_path = root / "recipes" / "rcp-variant-demo.v1.1.0.json"
    base_raw = base_path.read_bytes()
    base_doc = _read(base_path)
    base_doc["title"] = "被改的基础做法"
    _write_json(base_path, base_doc)
    snap = _tree(root)
    env = _err(_cli(root, "verify", "rv_q14-human"), "NF-RV-004")
    assert env["result"]["checks"]["base_pin"] is False and env["result"]["checks"]["digest"] is True
    _err(_cli(root, "effective", "rv_q14-human"), "NF-RV-004")
    env_i = _err(_cli(root, "impact", "rv_q14-human"), "NF-RV-004")
    assert env_i["result"]["pinned"]["version"] == "1.1.0" and "latest" in env_i["result"]
    _err(_cli(root, "decide", "rv_q14-human", "--action", "keep_pin", "--confirm", "--reason", "r", "--by", "b"), "NF-RV-004")
    _err(_cli(root, "revert", "rv_q14-human", "--confirm", "--reason", "r", "--by", "b"), "NF-RV-004")
    assert _tree(root) == snap
    hs3 = _ok(_cli(root, "show", "rv_q14-human"))
    assert hs3["valid"] is False and any(i["code"] == "NF-RV-004" for i in hs3["issues"])
    base_path.write_bytes(base_raw)
    assert _ok(_cli(root, "verify", "rv_q14-human"))["verified"] is True
    # --- malformed JSON variant in store: list invalid + verify NF-RV-001
    badp = root / "recipe-variants" / "rv_q14-badjson.json"
    badp.write_text("{not json", encoding="utf-8")
    lst = _ok(_cli(root, "list"))
    entry = {e["id"]: e for e in lst["variants"]}["rv_q14-badjson"]
    assert entry["valid"] is False and entry["codes"] == ["NF-RV-001"]
    _err(_cli(root, "verify", "rv_q14-badjson"), "NF-RV-001")
    badp.unlink()
    # --- no execution / auto-upgrade surface
    for name in ("execute_variant", "run_variant", "apply_upgrades", "auto_upgrade", "upgrade_variant", "write_recipe"):
        assert not hasattr(rv, name), name
    for name in ("create_variant", "list_variants", "show_variant", "effective_variant", "impact_variant",
                 "decide_variant", "revert_variant", "verify_variant", "build_validation"):
        assert callable(getattr(rv, name)), name
    # --- perf: 40-property base, 40 overrides, real store, big diff
    perf_root = tmp_path / "perf-root"
    shutil.copytree(FX / "recipes", perf_root / "recipes")
    pbase = copy.deepcopy(_read(FX / "recipes" / "rcp-variant-demo.v1.0.0.json"))
    pbase["id"] = "rcp-variant-perf"
    pbase["parameter_schema"]["properties"].update({f"p{i:02d}": {"type": "string", "default": f"v{i}"} for i in range(40)})
    _write_json(perf_root / "recipes" / "rcp-variant-perf.v1.0.0.json", pbase)
    pov = {f"/parameter_schema/properties/p{i:02d}/default": f"o{i}" for i in range(40)}
    t0 = time.perf_counter()
    pres = rv.create_variant(perf_root, base_recipe_id="rcp-variant-perf", name="40 覆盖性能", variant_id="rv_q14-perf",
                             overrides=pov, confirm=True, at="2026-12-19T00:00:00+08:00", by="perf", reason="perf")
    elapsed_create = time.perf_counter() - t0
    assert pres['status'] == 'created' and len(pres['override_paths']) == 40, elapsed_create
    perf_results.append(perf_gate.check_samples("v7_12_e2e.elapsed_create.max", budget_ms=3000.0, metric="max", samples_ms=[(elapsed_create) * 1000.0], environment=_perf_env))
    pdoc = _read(_demo_variant_path(perf_root, "rv_q14-perf"))
    t1 = time.perf_counter()
    peff = rv.build_effective_report(pdoc, perf_root)
    elapsed_eff = time.perf_counter() - t1
    assert peff["effective_recipe"]["parameter_schema"]["properties"]["p39"]["default"] == "o39"
    assert peff["effective_digest"] == digest(peff["effective_recipe"])
    perf_results.append(perf_gate.check_samples("v7_12_e2e.elapsed_eff.max", budget_ms=2000.0, metric="max", samples_ms=[(elapsed_eff) * 1000.0], environment=_perf_env))
    pnew = copy.deepcopy(pbase)
    pnew["version"] = "1.1.0"
    for i in range(40):
        pnew["parameter_schema"]["properties"][f"p{i:02d}"]["default"] = f"n{i}"
    pnew["parameter_schema"]["properties"]["audience"] = {"type": "string", "default": "general"}
    _write_json(perf_root / "recipes" / "rcp-variant-perf.v1.1.0.json", pnew)
    t2 = time.perf_counter()
    pimp = rv.build_impact_report(pdoc, perf_root)
    elapsed_imp = time.perf_counter() - t2
    assert pimp["upgrade_available"] is True and len(pimp["conflicts"]) == 40 and len(pimp["changed_paths"]) >= 41
    assert pimp["impact_digest"] == _redigest(pimp, "impact_digest")
    perf_results.append(perf_gate.check_samples("v7_12_e2e.elapsed_imp.max", budget_ms=2000.0, metric="max", samples_ms=[(elapsed_imp) * 1000.0], environment=_perf_env))
    t3 = time.perf_counter()
    cli_eff = _cli(perf_root, "effective", "rv_q14-perf")
    elapsed_cli = time.perf_counter() - t3
    assert cli_eff.returncode == 0, elapsed_cli
    perf_results.append(perf_gate.check_samples("v7_12_e2e.elapsed_cli.max", budget_ms=10000.0, metric="max", samples_ms=[(elapsed_cli) * 1000.0], environment=_perf_env))
    for i in range(1, 11):
        rv.create_variant(perf_root, base_recipe_id="rcp-variant-perf", name=f"批量 {i}",
                          variant_id=f"rv_q14-bulk-{i:02d}", overrides={f"/parameter_schema/properties/p{i:02d}/default": f"b{i}"},
                          confirm=True, at="2026-12-19T00:00:00+08:00", by="perf")
    t4 = time.perf_counter()
    plist = rv.list_variants(perf_root)
    elapsed_list = time.perf_counter() - t4
    assert plist['count'] == 11, elapsed_list
    perf_results.append(perf_gate.check_samples("v7_12_e2e.elapsed_list.max", budget_ms=2000.0, metric="max", samples_ms=[(elapsed_list) * 1000.0], environment=_perf_env))
    # --- docs §74 / plan §10 / regression
    cli_text = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 74." in cli_text and "nf recipe-variant" in cli_text
    for token in ("nf-recipe-variant/1", "create", "list", "show", "effective", "impact", "decide", "revert", "verify",
                  "keep_variant", "take_base", "keep_pin", "variant_digest", "changed_paths", "conflicts",
                  "只读", "NF-RV-003", "NF-RV-004", "NF-RV-009", "NF-RV-010", "Studio", "test_v7_12_e2e.py"):
        assert token in cli_text, token
    plan_text = PLAN.read_text(encoding="utf-8")
    assert "V7-12" in plan_text and "## 10." in plan_text
    for token in ("S1", "S2", "S3", "S4", "S5", "test_v7_12_e2e.py", "python -X utf8 -m pytest app/tests/test_v7_12_e2e.py -q"):
        assert token in plan_text, token
    # existing CLI surface / error codes / schema count regression
    assert run_cli("recipe", "--help").returncode == 0
    assert "card" in run_cli("recipe", "--help").stdout
    assert run_cli("recipe-composition", "--help").returncode == 0
    for code in ("NF-RCP-001", "NF-RCP-009", "NF-OTL-001", "NF-PTM-001", "NF-PSR-001" if "NF-PSR-001" in CODES else "NF-RCP-012"):
        assert code in CODES, code
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    perf_gate.enforce(perf_results)
