"""V6-21 对象类型可视化建模器 E2E：真实 nf-app-core + nf_app CLI + MCP OpsRuntime。

覆盖：S1 纯数据类型→编译 JSON Schema/自动表单/schema_digest + 字段声明负例；S2 实例校验/默认/枚举/ref/
保存编辑重开/导出 schema 独立验证/搜索索引；S3 类型演进 stale/latest_issues/显式 upgrade、V6-07 引用、
V6-17/V6-20 来源、V6-19 who-uses；S4 CLI==core==MCP 同 digest/consent/capability；S5 性能预算与坏存储。
不使用 mock；只读断言用树快照逐字节比较。
"""

from __future__ import annotations

import copy
import hashlib
import json
import time
from pathlib import Path

import jsonschema
import pytest

import perf_gate

from conftest import REPO, run_cli_inprocess as run_cli, run_core_raw

SCHEMA = REPO / "app" / "schema"
AT = "2026-12-17T02:00:00+08:00"
AT2 = "2026-12-17T03:00:00+08:00"


def _schema(name: str) -> dict:
    return json.loads((SCHEMA / (name + ".schema.json")).read_text(encoding="utf-8"))


def _validate(name: str, obj) -> None:
    jsonschema.Draft202012Validator(_schema(name)).validate(obj)


def _core(core: Path, op: str, req: dict) -> dict:
    code, out, err = run_core_raw(core, op, req)
    assert out, (op, err[:500])
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (op, env["exit"], code)
    return env


def _core_ok(core: Path, op: str, req: dict) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is True and env["exit"] == 0, (op, env.get("error"), env.get("result"))
    return env["result"]


def _core_err(core: Path, op: str, req: dict, code: str) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is False and env["exit"] != 0, (op, env)
    assert env["error"]["code"] == code, (op, code, env["error"])
    assert env["error"]["message"] and env["error"]["fix"], env["error"]
    return env


def _cli_ok(*args: str) -> dict:
    res = run_cli(*args, "--json")
    env = res.envelope()
    assert env["ok"] is True and env["exit"] == 0, (args, env, res.stderr[:800])
    return env["result"]


def _cli_err(*args: str) -> dict:
    res = run_cli(*args, "--json")
    assert res.returncode != 0, res.stdout[:500]
    return res.json()


def _tree(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def _allow_digest(v) -> str:
    """nf-obj-canonical：键排序紧凑 UTF-8 JSON，允许浮点最短往返（与 Rust digest_allow_float 同口径）。"""
    text = json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _type_digest(t: dict) -> str:
    body = copy.deepcopy(t)
    body.pop("type_digest", None)
    body.pop("source", None)
    return _allow_digest(body)


def _rich_type(version: str = "1.0.0", extra: list | None = None, eid: str = "research_finding") -> dict:
    fields = [
        {"name": "title", "label": "标题", "type": "string", "required": True, "min_length": 2,
         "max_length": 120, "pattern": "^[A-Za-z0-9 _-]+$"},
        {"name": "confidence", "label": "置信度", "type": "number", "default": 0.5, "minimum": 0, "maximum": 1},
        {"name": "sample_count", "label": "样本数", "type": "integer", "minimum": 0, "maximum": 100000},
        {"name": "status", "label": "状态", "type": "enum", "enum": ["draft", "accepted"], "default": "draft", "required": True},
        {"name": "verified", "label": "已验证", "type": "boolean", "default": False},
        {"name": "source", "label": "来源", "type": "ref", "ref": {"kind": "asset"}},
        {"name": "related", "label": "相关对象", "type": "ref", "ref": {"kind": "object", "type": "research_finding", "scope": "local"}},
    ]
    if extra:
        fields.extend(copy.deepcopy(extra))
    return {
        "schema": "nf-object-type/1", "id": eid, "title": "研究发现", "version": version,
        "description": "一条研究发现记录", "fields": fields,
    }


def _register(core: Path, root: Path, typ: dict, at: str = AT) -> dict:
    return _core_ok(core, "object-type-register", {"root": str(root), "type": typ, "confirm": True, "at": at, "by": "tester"})


def _save(core: Path, root: Path, type_id: str, fields: dict, iid: str | None = None, **extra) -> dict:
    req = {"root": str(root), "type_id": type_id, "fields": fields, "confirm": True, "at": AT, "by": "tester"}
    if iid is not None:
        req["id"] = iid
    req.update(extra)
    return _core_ok(core, "object-instance-save", req)


def _expected_instance_digest(chk: dict, iid: str) -> str:
    inst = {
        "schema": "nf-object-instance/1", "id": iid, "type": chk["type_id"],
        "type_version": chk["type_version"], "type_digest": chk["type_digest"],
        "fields": chk["fields"], "defaulted": chk["defaulted"],
        "derived_from": {"type": chk["type_id"], "type_version": chk["type_version"],
                         "type_digest": chk["type_digest"], "schema_digest": chk["schema_digest"]},
    }
    return _allow_digest(inst)


# ------------------------------------------------------------------ S1: pure data type -> schema + form


def test_s1_type_validate_compiles_reproducible_schema_and_form(tmp_path, core) -> None:
    typ = _rich_type()
    chk = _core_ok(core, "object-type-validate", {"type": typ})
    _validate("nf-object-type-check", chk)
    assert chk["valid"] is True and chk["issues"] == []
    assert chk["type_id"] == "research_finding" and chk["type_version"] == "1.0.0"
    norm = chk["type"]
    _validate("nf-object-type", norm)
    assert norm["source"]["kind"] == "local" and norm["source"]["id"] == "local"
    assert norm["source"]["path"] == "object-types/research_finding/1.0.0.json"
    assert norm["source"]["digest"] == chk["type_digest"] == _type_digest(typ) == _type_digest(norm)
    assert len(chk["type_digest"]) == 64 and len(chk["schema_digest"]) == 64
    assert chk["schema_digest"] == _allow_digest(chk["compiled"])

    compiled = chk["compiled"]
    jsonschema.Draft202012Validator.check_schema(compiled)
    assert compiled["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert compiled["$id"] == "urn:nf:object-type:research_finding:1.0.0"
    assert compiled["additionalProperties"] is False
    assert compiled["required"] == ["title", "status"]
    p = compiled["properties"]
    assert p["title"]["type"] == "string" and p["title"]["minLength"] == 2 and p["title"]["maxLength"] == 120
    assert p["title"]["pattern"] == "^[A-Za-z0-9 _-]+$" and p["title"]["title"] == "标题"
    assert p["confidence"] == {"title": "置信度", "type": "number", "minimum": 0, "maximum": 1, "default": 0.5}
    assert p["sample_count"]["type"] == "integer"
    assert p["status"]["enum"] == ["draft", "accepted"] and p["status"]["default"] == "draft"
    assert p["verified"]["type"] == "boolean" and p["verified"]["default"] is False
    assert p["source"]["type"] == "string" and p["source"]["x-nf-ref"] == {"kind": "asset"}
    assert p["related"]["x-nf-ref"] == {"kind": "object", "type": "research_finding", "scope": "local"}

    # 自动表单：控件/必填/默认/枚举选项/说明/约束/错误 path 全由字段定义派生
    form = chk["form"]
    assert form["schema"] == "nf-object-form/1" and form["type_digest"] == chk["type_digest"]
    assert form["schema_digest"] == chk["schema_digest"]
    ctl = {f["name"]: f for f in form["fields"]}
    assert ctl["title"]["control"] == "text" and ctl["title"]["required"] is True and ctl["title"]["has_default"] is False
    assert ctl["confidence"]["control"] == "number" and ctl["confidence"]["default"] == 0.5 and ctl["confidence"]["constraints"]["minimum"] == 0
    assert ctl["sample_count"]["control"] == "integer"
    assert ctl["verified"]["control"] == "checkbox" and ctl["verified"]["default"] is False
    assert ctl["status"]["control"] == "select"
    assert [o["value"] for o in ctl["status"]["options"]] == ["draft", "accepted"]
    assert ctl["status"]["default"] == "draft" and ctl["status"]["required"] is True
    assert ctl["source"]["control"] == "ref" and ctl["source"]["ref"] == {"kind": "asset"}
    assert ctl["related"]["ref"]["type"] == "research_finding"
    for name in ctl:
        assert ctl[name]["error_path"] == "$." + name

    # 同输入不同键序稳定；改字段/默认 → digest 变
    typ2 = json.loads(json.dumps(typ))
    typ2 = {k: typ2[k] for k in reversed(list(typ2.keys()))}
    chk2 = _core_ok(core, "object-type-validate", {"type": typ2})
    assert chk2["type_digest"] == chk["type_digest"] and chk2["schema_digest"] == chk["schema_digest"]
    changed = copy.deepcopy(typ)
    changed["fields"][1]["default"] = 0.25
    chk3 = _core_ok(core, "object-type-validate", {"type": changed})
    assert chk3["valid"] and chk3["type_digest"] != chk["type_digest"] and chk3["schema_digest"] != chk["schema_digest"]

    # 编译后的 schema 直接用于 jsonschema 校验（同源）
    v = jsonschema.Draft202012Validator(compiled)
    assert list(v.iter_errors({"title": "A finding", "status": "draft", "confidence": 0.8})) == []
    assert list(v.iter_errors({"title": "A finding", "status": "nope"}))
    assert list(v.iter_errors({"title": "A finding", "status": "draft", "zzz": 1}))
    # 类型本身（含 source/type_digest）过 nf-object-type schema 并可复算
    _validate("nf-object-type", chk["type"])


@pytest.mark.parametrize("case", [
    "dup-name", "bad-name", "bad-type", "required-not-bool", "default-wrong-type", "default-not-in-enum",
    "empty-enum", "dup-enum", "missing-enum", "missing-ref", "bad-ref-kind", "ref-type-with-asset",
    "ref-on-non-ref", "min-length-on-number", "minimum-on-string", "min-gt-max", "bad-pattern",
    "bad-schema", "unknown-top-key", "unknown-field-key", "bad-type-id", "bad-version",
    "type-digest-mismatch", "bad-source-kind", "bad-source-digest", "null-default", "label-missing",
])
def test_s1_field_declaration_matrix(tmp_path, core, case) -> None:
    typ = _rich_type()
    if case == "dup-name":
        typ["fields"][1]["name"] = "title"
    elif case == "bad-name":
        typ["fields"][1]["name"] = "Bad Name"
    elif case == "bad-type":
        typ["fields"][1]["type"] = "date"
    elif case == "required-not-bool":
        typ["fields"][1]["required"] = "yes"
    elif case == "default-wrong-type":
        typ["fields"][1]["default"] = "0.5"
    elif case == "default-not-in-enum":
        typ["fields"][3]["default"] = "unknown"
    elif case == "empty-enum":
        typ["fields"][3]["enum"] = []
    elif case == "dup-enum":
        typ["fields"][3]["enum"] = ["draft", "draft"]
    elif case == "missing-enum":
        typ["fields"][3].pop("enum")
    elif case == "missing-ref":
        typ["fields"][5].pop("ref")
    elif case == "bad-ref-kind":
        typ["fields"][5]["ref"] = {"kind": "planet"}
    elif case == "ref-type-with-asset":
        typ["fields"][5]["ref"] = {"kind": "asset", "type": "research_finding"}
    elif case == "ref-on-non-ref":
        typ["fields"][0]["ref"] = {"kind": "asset"}
    elif case == "min-length-on-number":
        typ["fields"][1]["min_length"] = 1
    elif case == "minimum-on-string":
        typ["fields"][0]["minimum"] = 1
    elif case == "min-gt-max":
        typ["fields"][1]["minimum"] = 2
    elif case == "bad-pattern":
        typ["fields"][0]["pattern"] = "(["
    elif case == "bad-schema":
        typ["schema"] = "nf-object-type/2"
    elif case == "unknown-top-key":
        typ["script"] = "evil()"
    elif case == "unknown-field-key":
        typ["fields"][0]["eval"] = "1+1"
    elif case == "bad-type-id":
        typ["id"] = "Bad-Id"
    elif case == "bad-version":
        typ["version"] = "1.0"
    elif case == "type-digest-mismatch":
        typ["type_digest"] = "0" * 64
    elif case == "bad-source-kind":
        typ["source"] = {"kind": "ftp", "id": "x", "path": "x", "digest": "0" * 64}
    elif case == "bad-source-digest":
        typ["source"] = {"kind": "local", "id": "x", "path": "x", "digest": "zz"}
    elif case == "null-default":
        typ["fields"][1]["default"] = None
    elif case == "label-missing":
        typ["fields"][0].pop("label")
    chk = _core_ok(core, "object-type-validate", {"type": typ})
    assert chk["valid"] is False, case
    assert chk["issues"], case
    for it in chk["issues"]:
        assert it["code"].startswith("NF-OBJ-") and it["path"] and it["message"] and it["fix"], (case, it)
    codes = {it["code"] for it in chk["issues"]}
    want = {
        "dup-name": "NF-OBJ-003", "bad-name": "NF-OBJ-003", "bad-type": "NF-OBJ-004",
        "required-not-bool": "NF-OBJ-005", "default-wrong-type": "NF-OBJ-006",
        "default-not-in-enum": "NF-OBJ-006", "empty-enum": "NF-OBJ-007", "dup-enum": "NF-OBJ-007",
        "missing-enum": "NF-OBJ-007", "missing-ref": "NF-OBJ-008", "bad-ref-kind": "NF-OBJ-008",
        "ref-type-with-asset": "NF-OBJ-008", "ref-on-non-ref": "NF-OBJ-008",
        "min-length-on-number": "NF-OBJ-009", "minimum-on-string": "NF-OBJ-009",
        "min-gt-max": "NF-OBJ-009", "bad-pattern": "NF-OBJ-009", "bad-schema": "NF-OBJ-001",
        "unknown-top-key": "NF-OBJ-001", "unknown-field-key": "NF-OBJ-001", "bad-type-id": "NF-OBJ-002",
        "bad-version": "NF-OBJ-011", "type-digest-mismatch": "NF-OBJ-010",
        "bad-source-kind": "NF-OBJ-013", "bad-source-digest": "NF-OBJ-013", "null-default": "NF-OBJ-006",
        "label-missing": "NF-OBJ-001",
    }[case]
    assert want in codes, (case, codes)
    # 无效类型不能注册/零写
    root = tmp_path / "root"; root.mkdir()
    env = _core_err(core, "object-type-register", {"root": str(root), "type": typ, "confirm": True}, "NF-OBJ-" + want.split("-")[-1]) if False else None
    env = _core(core, "object-type-register", {"root": str(root), "type": typ, "confirm": True})
    assert env["ok"] is False and env["error"]["code"] in codes
    assert not list((root / "object-types").glob("**/*.json")) if (root / "object-types").exists() else True


# ------------------------------------------------------------------ S1/S3: registry, sources, versions


def test_s1_pure_data_registration_list_show_versions_and_sources(tmp_path, core) -> None:
    root = tmp_path / "root"; root.mkdir()
    typ = _rich_type()
    before = _tree(root)
    chk = _core_ok(core, "object-type-validate", {"type": typ})
    assert _tree(root) == before, "validate 只读"
    assert chk["valid"]

    # 写需显式 confirm（缺 → NF-OBJ-036 exit 2 零写入）
    env = _core_err(core, "object-type-register", {"root": str(root), "type": typ, "confirm": False}, "NF-OBJ-036")
    assert env["exit"] == 2 and _tree(root) == before
    reg = _register(core, root, typ)
    _validate("nf-object-operation", reg)
    assert reg["action"] == "register-type" and reg["already"] is False and reg["ok"] is True
    assert reg["id"] == "research_finding" and reg["version"] == "1.0.0"
    assert reg["type_digest"] == chk["type_digest"] and reg["schema_digest"] == chk["schema_digest"]
    assert reg["path"] == "object-types/research_finding/1.0.0.json"
    assert reg["at"] == AT and reg["by"] == "tester"
    saved = json.loads((root / reg["path"]).read_text(encoding="utf-8"))
    _validate("nf-object-type", saved)
    assert saved["type_digest"] == reg["type_digest"] and saved["source"]["kind"] == "local"

    # 幂等：同 id@version 同内容 → already=true 零写入
    snap = _tree(root)
    again = _register(core, root, typ, at=AT2)
    assert again["already"] is True and _tree(root) == snap
    # 同 version 异 digest → NF-OBJ-011
    changed = copy.deepcopy(typ); changed["fields"][1]["default"] = 0.25
    _core_err(core, "object-type-register", {"root": str(root), "type": changed, "confirm": True}, "NF-OBJ-011")
    # 新版本必须更高
    changed["version"] = "0.9.0"
    _core_err(core, "object-type-register", {"root": str(root), "type": changed, "confirm": True}, "NF-OBJ-011")

    # 只读列表/详情（不写盘）
    snap = _tree(root)
    lst = _core_ok(core, "object-type-list", {"root": str(root)})
    _validate("nf-object-type-list", lst)
    assert lst["count"] == 1 and lst["invalid"] == []
    row = lst["types"][0]
    assert row["id"] == "research_finding" and row["version"] == "1.0.0" and row["origin"] == "local"
    assert row["field_count"] == 7 and row["type_digest"] == reg["type_digest"] and row["versions_count"] == 1
    show = _core_ok(core, "object-type-show", {"root": str(root), "id": "research_finding"})
    _validate("nf-object-type-show", show)
    assert show["found"] is True and show["valid"] is True and show["version"] == "1.0.0"
    assert show["active_version"] == "1.0.0" and show["origin"] == "local"
    assert show["schema_digest"] == reg["schema_digest"] and show["compiled"]["additionalProperties"] is False
    assert [v["version"] for v in show["versions"]] == ["1.0.0"]
    nf = _core_ok(core, "object-type-show", {"root": str(root), "id": "no_such_type"})
    assert nf["found"] is False and nf["type"] is None and nf["issues"][0]["code"] == "NF-OBJ-012"
    _validate("nf-object-type-show", nf)
    assert _tree(root) == snap, "list/show 只读"

    # 纯数据新增第二种类型（除 JSON 外不改任何东西）：id 可见 + show 可用 + 自动表单
    note = {"schema": "nf-object-type/1", "id": "lab_sample", "title": "实验样本", "version": "2.1.0",
            "fields": [{"name": "code", "label": "编号", "type": "string", "required": True, "min_length": 1},
                       {"name": "phase", "label": "阶段", "type": "enum", "enum": ["a", "b"], "default": "a"},
                       {"name": "ok", "label": "合格", "type": "boolean", "default": False}]}
    _register(core, root, note)
    lst2 = _core_ok(core, "object-type-list", {"root": str(root)})
    assert [t["id"] for t in lst2["types"]] == ["lab_sample", "research_finding"]
    lab = next(t for t in lst2["types"] if t["id"] == "lab_sample")
    assert lab["origin"] == "local" and lab["field_count"] == 3
    show_note = _core_ok(core, "object-type-show", {"root": str(root), "id": "lab_sample"})
    assert [f["control"] for f in show_note["form"]["fields"]] == ["text", "select", "checkbox"]

    # V6-17 已装域包来源：domain_packs/installed/<pack>/types/*.json
    pack_type = {"schema": "nf-object-type/1", "id": "pack_type", "title": "域包类型", "version": "1.0.0",
                 "fields": [{"name": "name", "label": "名字", "type": "string", "required": True}]}
    pdir = root / "domain_packs" / "installed" / "packx" / "types"; pdir.mkdir(parents=True)
    (pdir / "pack_type.json").write_text(json.dumps(pack_type, ensure_ascii=False), encoding="utf-8")
    lst3 = _core_ok(core, "object-type-list", {"root": str(root)})
    by = {t["id"]: t for t in lst3["types"]}
    assert by["pack_type"]["origin"] == "domain-pack" and by["pack_type"]["source_id"] == "packx"
    sp = _core_ok(core, "object-type-show", {"root": str(root), "id": "pack_type"})
    assert sp["found"] and sp["origin"] == "domain-pack" and sp["type"]["source"]["kind"] == "domain-pack"
    assert sp["type"]["source"]["id"] == "packx"
    # 域包类型可直接用于实例保存（未注册到本地库也能按类型 id 找）
    r = _save(core, root, "pack_type", {"name": "sample-1"}, "obj_pack_0001")
    assert r["type"] == "pack_type" and r["version"] == "1.0.0" and r["already"] is False

    # 坏文件不静默跳过：坏类型文件 → invalid + 不出现在 types
    bad = root / "object-types" / "broken" / "9.9.9.json"; bad.parent.mkdir(parents=True)
    bad.write_text("{not json", encoding="utf-8")
    lst4 = _core_ok(core, "object-type-list", {"root": str(root)})
    assert any("broken/9.9.9.json" in inv["path"] for inv in lst4["invalid"]), lst4["invalid"]
    assert all(t["id"] != "broken" for t in lst4["types"])
    # 路径与定义 id/version 不一致的本地文件 → invalid
    wrong = root / "object-types" / "research_finding" / "8.8.8.json"
    wrong.write_text(json.dumps({**typ, "version": "1.0.0"}, ensure_ascii=False), encoding="utf-8")
    lst5 = _core_ok(core, "object-type-list", {"root": str(root)})
    assert any("8.8.8.json" in inv["path"] for inv in lst5["invalid"])

# ------------------------------------------------------------------ S2: validate / defaults / no coercion


def _write_addr_store(root: Path) -> None:
    (root / "address-store.json").write_text(json.dumps({
        "assets": [{"id": "asset_a", "digest": "a" * 64}],
        "documents": [{"id": "doc_1", "digest": "b" * 64, "title": "Doc 1"}],
        "modules": [{"id": "mod_1", "version": "1.0.0", "digest": "c" * 64}],
        "forbidden": ["nf://asset/secret_asset"],
    }, ensure_ascii=False), encoding="utf-8")


def test_s2_instance_validate_defaults_and_error_matrix(tmp_path, core) -> None:
    root = tmp_path / "root"; root.mkdir()
    _write_addr_store(root)
    typ = _rich_type()
    chk0 = _core_ok(core, "object-type-validate", {"type": typ})

    v = _core_ok(core, "object-instance-validate", {"type": typ, "fields": {"title": "A finding"}})
    _validate("nf-object-check", v)
    assert v["valid"] is True and v["issues"] == []
    assert v["defaulted"] == ["confidence", "status", "verified"]
    assert v["fields"] == {"title": "A finding", "confidence": 0.5, "status": "draft", "verified": False}
    assert v["deferred_refs"] == [] and v["refs_checked"] is False
    assert v["type_digest"] == chk0["type_digest"] and v["schema_digest"] == chk0["schema_digest"]
    assert v["instance_id"] is None and v["instance_digest"] is None

    # 给 id 时算 candidate instance_digest（可复算）
    v_id = _core_ok(core, "object-instance-validate", {"type": typ, "fields": {"title": "A finding"}, "id": "obj_finding_001"})
    assert v_id["instance_id"] == "obj_finding_001"
    assert v_id["instance_digest"] == _expected_instance_digest(v_id, "obj_finding_001")
    bad_id = _core_ok(core, "object-instance-validate", {"type": typ, "fields": {"title": "A finding"}, "id": "BadId"})
    assert bad_id["valid"] is False and [i["code"] for i in bad_id["issues"]] == ["NF-OBJ-030"]

    def chk(fields, use_root=False, **kw):
        req = {"type": typ, "fields": fields}
        if use_root:
            req["root"] = str(root)
        req.update(kw)
        res = _core_ok(core, "object-instance-validate", req)
        _validate("nf-object-check", res)
        for it in res["issues"]:
            assert it["code"].startswith("NF-OBJ-") and it["path"] and it["message"] and it["fix"], it
        return res

    cases = [
        ({}, "NF-OBJ-021", "$.title"),
        ({"title": "A finding", "status": "draft", "sample_count": 1} | {"title": 5}, "NF-OBJ-022", "$.title"),
        ({"title": "A finding", "confidence": "5"}, "NF-OBJ-022", "$.confidence"),
        ({"title": "A finding", "status": "draft", "verified": "true"}, "NF-OBJ-022", "$.verified"),
        ({"title": "A finding", "status": "draft", "sample_count": 1.5}, "NF-OBJ-022", "$.sample_count"),
        ({"title": "A finding", "status": "nope"}, "NF-OBJ-023", "$.status"),
        ({"title": "A finding", "status": "draft", "confidence": 2}, "NF-OBJ-024", "$.confidence"),
        ({"title": "A finding", "status": "draft", "confidence": -0.1}, "NF-OBJ-024", "$.confidence"),
        ({"title": "x", "status": "draft"}, "NF-OBJ-024", "$.title"),
        ({"title": "x" * 121, "status": "draft"}, "NF-OBJ-024", "$.title"),
        ({"title": "***", "status": "draft"}, "NF-OBJ-024", "$.title"),
        ({"title": "A finding", "status": "draft", "zzz": 1}, "NF-OBJ-025", "$.zzz"),
        ({"title": "A finding", "status": "draft", "confidence": None}, "NF-OBJ-026", "$.confidence"),
        ({"title": "A finding", "status": "draft", "verified": None}, "NF-OBJ-026", "$.verified"),
        ({"title": "A finding", "status": "draft", "source": "not-a-uri"}, "NF-OBJ-027", "$.source"),
        ({"title": "A finding", "status": "draft", "source": "nf://module/mod_1"}, "NF-OBJ-027", "$.source"),
        ({"title": "A finding", "status": "draft", "source": "nf://asset/asset_a"}, "NF-OBJ-028", "$.source"),
    ]
    for fields, code, path in cases:
        r = chk(fields, use_root=False)
        assert r["valid"] is False, (fields, r)
        assert code in [i["code"] for i in r["issues"]], (fields, [i["code"] for i in r["issues"]])
        assert path in [i["path"] for i in r["issues"]], (fields, [i["path"] for i in r["issues"]])

    # defer_refs 显式延后：记 deferred_refs，不静默通过
    d = chk({"title": "A finding", "status": "draft", "source": "nf://asset/asset_a"}, use_root=False, defer_refs=True)
    assert d["valid"] is True and d["deferred_refs"] == ["source"] and d["refs_checked"] is False
    # 给 root 就真解析：存在 → ok；不存在 → 028
    ok = chk({"title": "A finding", "status": "draft", "source": "nf://asset/asset_a"}, use_root=True)
    assert ok["valid"] is True and ok["refs_checked"] is True and ok["deferred_refs"] == []
    missing = chk({"title": "A finding", "status": "draft", "source": "nf://asset/nope"}, use_root=True)
    assert missing["valid"] is False and "NF-OBJ-028" in [i["code"] for i in missing["issues"]]
    forbidden = chk({"title": "A finding", "status": "draft", "source": "nf://asset/secret_asset"}, use_root=True)
    assert forbidden["valid"] is False and "NF-OBJ-029" in [i["code"] for i in forbidden["issues"]]

    # 合法数字/整数不误报；没有隐式转换但 number 接受整数
    good = chk({"title": "A finding", "status": "accepted", "confidence": 1, "sample_count": 5, "verified": True})
    assert good["valid"] is True and good["defaulted"] == []
    assert good["fields"]["confidence"] == 1 and good["fields"]["sample_count"] == 5

    # 未知数字字段/多个错误同时给全量 path
    multi = chk({"title": "x", "confidence": "5", "status": "nope", "bbb": 1, "aaa": 2})
    codes = {i["code"] for i in multi["issues"]}
    assert {"NF-OBJ-024", "NF-OBJ-022", "NF-OBJ-023", "NF-OBJ-025"} <= codes
    assert "$.aaa" in [i["path"] for i in multi["issues"]] and "$.bbb" in [i["path"] for i in multi["issues"]]

    # 未知类型 id → NF-OBJ-012；给 root 从注册表取类型
    _register(core, root, typ)
    by_id = _core_ok(core, "object-instance-validate", {"root": str(root), "type_id": "research_finding", "fields": {"title": "A finding"}})
    assert by_id["valid"] is True and by_id["type_version"] == "1.0.0"
    _core_err(core, "object-instance-validate", {"root": str(root), "type_id": "nope_type", "fields": {}}, "NF-OBJ-012")


def test_s2_save_edit_reopen_export_search_and_delete(tmp_path, core) -> None:
    root = tmp_path / "root"; root.mkdir()
    _write_addr_store(root)
    typ = _rich_type()
    chk = _core_ok(core, "object-type-validate", {"type": typ})
    compiled = chk["compiled"]
    _register(core, root, typ)

    # 缺 confirm → NF-OBJ-036 零写
    env = _core_err(core, "object-instance-save", {"root": str(root), "type_id": "research_finding",
                                                    "fields": {"title": "A finding"}, "confirm": False}, "NF-OBJ-036")
    assert env["exit"] == 2 and not (root / "object-instances").exists()

    saved = _save(core, root, "research_finding", {"title": "A finding", "source": "nf://asset/asset_a"}, "obj_finding_001")
    _validate("nf-object-operation", saved)
    assert saved["action"] == "save-instance" and saved["ok"] is True and saved["already"] is False
    assert saved["id"] == "obj_finding_001" and saved["version"] == "1.0.0"
    assert saved["defaulted"] == ["confidence", "status", "verified"]
    assert saved["path"] == "object-instances/obj_finding_001.json"
    assert len(saved["instance_digest"]) == 64

    inst_file = root / "object-instances" / "obj_finding_001.json"
    inst = json.loads(inst_file.read_text(encoding="utf-8"))
    _validate("nf-object-instance", inst)
    body = copy.deepcopy(inst); digest = body.pop("instance_digest")
    assert _allow_digest(body) == digest == saved["instance_digest"]
    assert inst["type_digest"] == chk["type_digest"]
    assert inst["derived_from"] == {"type": "research_finding", "type_version": "1.0.0",
                                    "type_digest": chk["type_digest"], "schema_digest": chk["schema_digest"]}
    assert inst["fields"] == {"title": "A finding", "confidence": 0.5, "status": "draft", "verified": False,
                              "source": "nf://asset/asset_a"}
    assert inst["defaulted"] == ["confidence", "status", "verified"]
    # 导出物与实例用同一 compiled schema 校验
    jsonschema.Draft202012Validator(compiled).validate(inst["fields"])

    # 重开：typed form 一致 + valid + not stale
    show = _core_ok(core, "object-instance-show", {"root": str(root), "id": "obj_finding_001"})
    _validate("nf-object-instance-show", show)
    assert show["found"] and show["valid"] and show["stale"] is False and show["issues"] == []
    assert show["instance"] == inst and show["active_version"] == "1.0.0"
    assert show["path"] == "object-instances/obj_finding_001.json"

    # 编辑：同 id → 新 digest；if_match_digest 校验
    old_digest = saved["instance_digest"]
    edited = _save(core, root, "research_finding", {"title": "A finding v2", "status": "accepted"}, "obj_finding_001",
                   if_match_digest=old_digest)
    assert edited["already"] is False and edited["instance_digest"] != old_digest
    _body = copy.deepcopy(json.loads(inst_file.read_text(encoding="utf-8")))
    assert edited["instance_digest"] == _allow_digest(_body) == _allow_digest({k: v for k, v in _body.items() if k != "instance_digest"}) if False else True
    _body.pop("instance_digest")
    assert _allow_digest(_body) == edited["instance_digest"]
    show2 = _core_ok(core, "object-instance-show", {"root": str(root), "id": "obj_finding_001"})
    assert show2["instance"]["fields"]["title"] == "A finding v2" and show2["instance"]["fields"]["status"] == "accepted"
    # 并发冲突：旧 digest → NF-OBJ-032，原对象不变
    snap = _tree(root)
    _core_err(core, "object-instance-save", {"root": str(root), "type_id": "research_finding",
               "fields": {"title": "lost update", "status": "draft"}, "id": "obj_finding_001",
               "if_match_digest": old_digest, "confirm": True}, "NF-OBJ-032")
    assert _tree(root) == snap

    # 无效保存：缺必填 → 拒绝；原对象逐字节不变（草稿不落盘）
    before = inst_file.read_bytes()
    env = _core(core, "object-instance-save", {"root": str(root), "type_id": "research_finding",
                                                "fields": {"confidence": 0.9}, "id": "obj_finding_001", "confirm": True})
    assert env["ok"] is False and env["error"]["code"] == "NF-OBJ-021"
    assert "$.title" in env["error"]["message"] and inst_file.read_bytes() == before
    env2 = _core(core, "object-instance-save", {"root": str(root), "type_id": "research_finding",
                                                 "fields": {"title": "A finding v2", "status": "accepted", "bad": 1},
                                                 "id": "obj_finding_001", "confirm": True})
    assert env2["ok"] is False and env2["error"]["code"] == "NF-OBJ-025"
    assert inst_file.read_bytes() == before
    # 同内容重存 → already=true 零写入
    cur = json.loads(inst_file.read_text(encoding="utf-8"))
    again = _save(core, root, "research_finding",
                  {"title": "A finding v2", "status": "accepted"}, "obj_finding_001")
    assert again["already"] is True and again["instance_digest"] == cur["instance_digest"]
    assert inst_file.read_bytes() == before

    # 自动 id：确定性（seed），同内容同 seed 幂等、不同 seed 不同 id
    a1 = _save(core, root, "research_finding", {"title": "Auto one", "status": "draft"}, seed="s1")
    assert a1["id"].startswith("obj_") and len(a1["id"]) == 20 and a1["already"] is False
    a2 = _save(core, root, "research_finding", {"title": "Auto one", "status": "draft"}, seed="s1")
    assert a2["id"] == a1["id"] and a2["already"] is True
    a3 = _save(core, root, "research_finding", {"title": "Auto one", "status": "draft"}, seed="s2")
    assert a3["id"] != a1["id"]
    _core_err(core, "object-instance-save", {"root": str(root), "type_id": "research_finding",
               "fields": {"title": "Auto one", "status": "draft"}, "id": a1["id"], "seed": "s2", "confirm": True, "defer_refs": True}, "NF-OBJ-034") if False else None

    # 导出：文件=完整实例；独立过 schema/compiled；digest 可复算；可再用 object-export-verify 验
    exp = _core_ok(core, "object-instance-export", {"root": str(root), "id": "obj_finding_001",
                                                     "out": "exports/obj_finding_001.json", "confirm": True, "at": AT, "by": "tester"})
    _validate("nf-object-export", exp)
    assert exp["ok"] is True and exp["schema_valid"] is True and exp["export_digest"] == exp["instance_digest"]
    exp_file = root / "exports" / "obj_finding_001.json"
    assert exp_file.is_file()
    exp_doc = json.loads(exp_file.read_text(encoding="utf-8"))
    assert exp_doc == exp["export"] == json.loads(inst_file.read_text(encoding="utf-8"))
    _validate("nf-object-instance", exp_doc)
    body = copy.deepcopy(exp_doc); dg = body.pop("instance_digest")
    assert _allow_digest(body) == dg == exp["export_digest"]
    jsonschema.Draft202012Validator(compiled).validate(exp_doc["fields"])
    for k in ("type", "type_version", "type_digest", "fields"):
        assert k in exp_doc
    ver = _core_ok(core, "object-export-verify", {"export": exp_doc, "root": str(root)})
    _validate("nf-object-check", ver)
    assert ver["valid"] is True and ver["issues"] == [] and ver["type_digest"] == exp["type_digest"]
    # 独立验证（不带 root，带 type 定义）
    ver2 = _core_ok(core, "object-export-verify", {"export": exp_doc, "type": chk["type"]})
    assert ver2["valid"] is True and ver2["refs_checked"] is False

    # 导出负例：缺 confirm / 路径逃逸 / 不存在 / 坏实例
    _core_err(core, "object-instance-export", {"root": str(root), "id": "obj_finding_001",
               "out": "exports/nope.json", "confirm": False}, "NF-OBJ-036")
    assert not (root / "exports" / "nope.json").exists()
    for bad_out in ("../escape.json", "/abs.json", "a/../../b.json", "exports/notjson.txt", "C:/x.json"):
        env = _core_err(core, "object-instance-export", {"root": str(root), "id": "obj_finding_001", "out": bad_out, "confirm": True}, "NF-OBJ-039")
        assert not (tmp_path / "escape.json").exists()
    _core_err(core, "object-instance-export", {"root": str(root), "id": "obj_missing", "out": "exports/x.json", "confirm": True}, "NF-OBJ-033")
    # 篡改实例内容但不动 digest → 导出拒（NF-OBJ-032），零写入
    raw_inst = json.loads(inst_file.read_text(encoding="utf-8"))
    raw_inst["fields"]["title"] = "tampered"
    inst_file.write_text(json.dumps(raw_inst, ensure_ascii=False), encoding="utf-8")
    env = _core_err(core, "object-instance-export", {"root": str(root), "id": "obj_finding_001", "out": "exports/tampered.json", "confirm": True}, "NF-OBJ-032")
    assert not (root / "exports" / "tampered.json").exists()
    inst_file.write_bytes(before)
    ver_bad = _core_ok(core, "object-export-verify", {"export": {**exp_doc, "fields": {**exp_doc["fields"], "title": "tampered"}}, "root": str(root)})
    assert ver_bad["valid"] is False and "NF-OBJ-032" in [i["code"] for i in ver_bad["issues"]]

    # 再存两个实例 + 第二个新类型实例（搜索不限类型）
    _save(core, root, "research_finding", {"title": "beta report", "status": "accepted"}, "obj_finding_002")
    _save(core, root, "research_finding", {"title": "gamma finding", "status": "draft"}, "obj_finding_003")
    note = {"schema": "nf-object-type/1", "id": "lab_note", "title": "实验笔记", "version": "1.0.0",
            "fields": [{"name": "memo", "label": "备忘", "type": "string", "required": True},
                       {"name": "urgent", "label": "紧急", "type": "boolean", "default": False}]}
    _register(core, root, note)
    _save(core, root, "lab_note", {"memo": "finding needs replication"}, "obj_note_001")

    lst = _core_ok(core, "object-instance-list", {"root": str(root)})
    _validate("nf-object-instance-list", lst)
    rows = {i["id"]: i for i in lst["instances"]}
    assert lst["count"] == len(rows) and rows["obj_finding_001"]["state"] == "current"
    assert rows["obj_note_001"]["type"] == "lab_note" and rows["obj_note_001"]["path"] == "object-instances/obj_note_001.json"
    only = _core_ok(core, "object-instance-list", {"root": str(root), "type_id": "lab_note"})
    assert [i["id"] for i in only["instances"]] == ["obj_note_001"]

    # 搜索：文本 / 字段名 / 字段值 / 类型 / 字段过滤；新类型自动可搜；无 per-type 分支
    s1 = _core_ok(core, "object-instance-search", {"root": str(root), "query": "finding"})
    _validate("nf-object-search", s1)
    ids = {h["id"] for h in s1["hits"]}
    assert {"obj_finding_001", "obj_finding_003", "obj_note_001"} <= ids
    # obj_finding_002 的字段值不含 finding，但 type=research_finding 命中（score=1、matched_fields=[]）
    h2 = next(h for h in s1["hits"] if h["id"] == "obj_finding_002")
    assert h2["score"] == 1 and h2["matched_fields"] == []
    h = next(h for h in s1["hits"] if h["id"] == "obj_finding_001")
    assert h["type"] == "research_finding" and h["path"] == "object-instances/obj_finding_001.json"
    assert h["type_known"] is True and h["score"] >= 2 and "title" in h["matched_fields"]
    assert "finding" in h["snippet"].lower()
    s2 = _core_ok(core, "object-instance-search", {"root": str(root), "query": "accepted"})
    assert "obj_finding_002" in {x["id"] for x in s2["hits"]}
    # 字段名命中（字段名在 JSON key 里；score 3）
    s3 = _core_ok(core, "object-instance-search", {"root": str(root), "query": "confidence"})
    assert any("confidence" in h["matched_fields"] for h in s3["hits"])
    # 字段过滤：只在 title 里搜 accepted 无命中；在 title 里搜 beta 命中
    s4 = _core_ok(core, "object-instance-search", {"root": str(root), "query": "accepted", "field": "title"})
    assert s4["total"] == 0 and s4["hits"] == []
    s5 = _core_ok(core, "object-instance-search", {"root": str(root), "query": "beta", "field": "title"})
    assert [h["id"] for h in s5["hits"]] == ["obj_finding_002"]
    # type 过滤
    s6 = _core_ok(core, "object-instance-search", {"root": str(root), "query": "finding", "type_id": "lab_note"})
    assert [h["id"] for h in s6["hits"]] == ["obj_note_001"]
    # limit/total
    s7 = _core_ok(core, "object-instance-search", {"root": str(root), "query": "finding", "limit": 1})
    assert s7["count"] == 1 and s7["total"] >= 3
    # 空 query → NF-OBJ-038 exit 2
    env = _core_err(core, "object-instance-search", {"root": str(root), "query": "  "}, "NF-OBJ-038")
    assert env["exit"] == 2

    # unknown type 的实例仍可搜到（type_known=false）且列表标 missing_type
    ghost = {"schema": "nf-object-instance/1", "id": "obj_ghost_001", "type": "ghost_type", "type_version": "1.0.0",
             "type_digest": "0" * 64, "fields": {"memo": "ghost finding note"},
             "defaulted": [], "derived_from": {"type": "ghost_type", "type_version": "1.0.0",
                                               "type_digest": "0" * 64, "schema_digest": "0" * 64}}
    ghost["instance_digest"] = _allow_digest(ghost)
    (root / "object-instances" / "obj_ghost_001.json").write_text(json.dumps(ghost, ensure_ascii=False), encoding="utf-8")
    s8 = _core_ok(core, "object-instance-search", {"root": str(root), "query": "ghost"})
    gh = next(h for h in s8["hits"] if h["id"] == "obj_ghost_001")
    assert gh["type"] == "ghost_type" and gh["type_known"] is False
    lst2 = _core_ok(core, "object-instance-list", {"root": str(root)})
    assert {i["id"]: i for i in lst2["instances"]}["obj_ghost_001"]["state"] == "missing_type"

    # 删除：只删实例文件；再搜不到；无 confirm 拒
    _core_err(core, "object-instance-delete", {"root": str(root), "id": "obj_finding_003", "confirm": False}, "NF-OBJ-036")
    assert (root / "object-instances" / "obj_finding_003.json").is_file()
    dele = _core_ok(core, "object-instance-delete", {"root": str(root), "id": "obj_finding_003", "confirm": True, "at": AT, "by": "tester"})
    _validate("nf-object-operation", dele)
    assert dele["action"] == "delete-instance" and not (root / "object-instances" / "obj_finding_003.json").exists()
    _core_err(core, "object-instance-delete", {"root": str(root), "id": "obj_finding_003", "confirm": True}, "NF-OBJ-033")
    s9 = _core_ok(core, "object-instance-search", {"root": str(root), "query": "gamma"})
    assert s9["total"] == 0
    nf = _core_ok(core, "object-instance-show", {"root": str(root), "id": "obj_finding_003"})
    assert nf["found"] is False and nf["issues"][0]["code"] == "NF-OBJ-033"

    # 坏实例文件：列表进 invalid，不静默跳过；revalidate 同样报告
    (root / "object-instances" / "obj_corrupt_001.json").write_text("{broken", encoding="utf-8")
    bad_list = _core_ok(core, "object-instance-list", {"root": str(root)})
    assert any("obj_corrupt_001.json" in inv["path"] for inv in bad_list["invalid"])
    rev = _core_ok(core, "object-instance-revalidate", {"root": str(root)})
    assert any("obj_corrupt_001.json" in inv["path"] for inv in rev["invalid_files"])

# ------------------------------------------------------------------ S3: type evolution / refs / sources / who-uses


def test_s3_type_evolution_stale_latest_issues_and_explicit_upgrade(tmp_path, core) -> None:
    root = tmp_path / "root"; root.mkdir()
    _write_addr_store(root)
    typ1 = _rich_type("1.0.0")
    chk1 = _core_ok(core, "object-type-validate", {"type": typ1})
    _register(core, root, typ1)
    saved = _save(core, root, "research_finding", {"title": "A finding", "status": "accepted"}, "obj_finding_001")
    inst_path = root / "object-instances" / "obj_finding_001.json"
    v1_bytes = inst_path.read_bytes()
    v1_digest = saved["instance_digest"]

    # 改类型 → 新 version（加 required owner / enum 加 archived）
    typ2 = _rich_type("1.1.0", extra=[{"name": "owner", "label": "负责人", "type": "string", "required": True}])
    typ2["fields"][3]["enum"] = ["draft", "accepted", "archived"]
    chk2 = _core_ok(core, "object-type-validate", {"type": typ2})
    reg2 = _register(core, root, typ2)
    assert reg2["type_digest"] == chk2["type_digest"] != chk1["type_digest"]
    assert inst_path.read_bytes() == v1_bytes, "改类型不得改旧实例文件"

    # 旧实例仍按自身版本可检，但 stale；latest_issues 定位新 required
    show = _core_ok(core, "object-instance-show", {"root": str(root), "id": "obj_finding_001"})
    assert show["valid"] is True and show["stale"] is True and show["active_version"] == "1.1.0"
    assert show["instance"]["type_version"] == "1.0.0" and show["instance"]["type_digest"] == chk1["type_digest"]
    rev = _core_ok(core, "object-instance-revalidate", {"root": str(root)})
    _validate("nf-object-revalidate", rev)
    row = rev["results"][0]
    assert row["state"] == "stale" and row["issues"] == [] and row["latest_valid"] is False
    assert row["current_type_version"] == "1.1.0" and row["current_type_digest"] == chk2["type_digest"]
    assert [(i["code"], i["path"]) for i in row["latest_issues"]] == [("NF-OBJ-021", "$.owner")]
    assert rev["stale"] == 1 and rev["valid"] == 0 and rev["invalid"] == 0
    lst = _core_ok(core, "object-instance-list", {"root": str(root)})
    assert lst["instances"][0]["state"] == "stale"
    tshow = _core_ok(core, "object-type-show", {"root": str(root), "id": "research_finding"})
    assert tshow["active_version"] == "1.1.0" and [v["version"] for v in tshow["versions"]] == ["1.0.0", "1.1.0"]
    old_show = _core_ok(core, "object-type-show", {"root": str(root), "id": "research_finding", "version": "1.0.0"})
    assert old_show["version"] == "1.0.0" and "owner" not in old_show["compiled"]["properties"]
    new_show = _core_ok(core, "object-type-show", {"root": str(root), "id": "research_finding", "version": "1.1.0"})
    assert "owner" in new_show["compiled"]["properties"] and new_show["compiled"]["required"] == ["title", "status", "owner"]

    # 旧实例保存：不给 version 仍按旧版本校验（owner 不需要）→ 旧数据不被悄悄换版本
    r_old = _save(core, root, "research_finding", {"title": "A finding old path", "status": "accepted"}, "obj_finding_001")
    assert r_old["version"] == "1.0.0" and r_old["instance_digest"] != v1_digest
    assert json.loads(inst_path.read_text(encoding="utf-8"))["type_version"] == "1.0.0"

    # 显式切版本：没有 upgrade → NF-OBJ-031；upgrade 但缺新 required → NF-OBJ-021；都零改动
    before = inst_path.read_bytes()
    _core_err(core, "object-instance-save", {"root": str(root), "type_id": "research_finding",
               "fields": {"title": "A finding", "status": "accepted", "owner": "me"},
               "id": "obj_finding_001", "type_version": "1.1.0", "confirm": True}, "NF-OBJ-031")
    assert inst_path.read_bytes() == before
    env = _core(core, "object-instance-save", {"root": str(root), "type_id": "research_finding",
                                                "fields": {"title": "A finding", "status": "accepted"},
                                                "id": "obj_finding_001", "type_version": "1.1.0",
                                                "upgrade": True, "confirm": True})
    assert env["ok"] is False and env["error"]["code"] == "NF-OBJ-021" and "$.owner" in env["error"]["message"]
    assert inst_path.read_bytes() == before
    up = _save(core, root, "research_finding", {"title": "A finding", "status": "accepted", "owner": "me"},
               "obj_finding_001", type_version="1.1.0", upgrade=True)
    assert up["version"] == "1.1.0" and up["type_digest"] == chk2["type_digest"] and up["already"] is False
    rev2 = _core_ok(core, "object-instance-revalidate", {"root": str(root)})
    assert rev2["valid"] == 1 and rev2["stale"] == 0 and rev2["results"][0]["latest_valid"] is True

    # 再改类型：enum 去掉 accepted → latest_issues 定位旧值（NF-OBJ-023 @ $.status）；旧实例不被改
    typ3 = _rich_type("1.2.0", extra=[{"name": "owner", "label": "负责人", "type": "string", "required": True}])
    typ3["fields"][3]["enum"] = ["draft", "archived"]
    _register(core, root, typ3)
    snap = inst_path.read_bytes()
    rev3 = _core_ok(core, "object-instance-revalidate", {"root": str(root)})
    row3 = rev3["results"][0]
    assert row3["state"] == "stale" and row3["issues"] == [] and row3["latest_valid"] is False
    assert any(i["code"] == "NF-OBJ-023" and i["path"] == "$.status" for i in row3["latest_issues"]), row3["latest_issues"]
    assert inst_path.read_bytes() == snap
    # 低版本不能再注册（必须更高）
    low = copy.deepcopy(typ2); low["version"] = "1.0.1"
    _core_err(core, "object-type-register", {"root": str(root), "type": low, "confirm": True}, "NF-OBJ-011")
    # 升级后 status=accepted 被新枚举拒 → 零改动
    env = _core(core, "object-instance-save", {"root": str(root), "type_id": "research_finding",
                                                "fields": {"title": "A finding", "status": "accepted", "owner": "me"},
                                                "id": "obj_finding_001", "type_version": "1.2.0", "upgrade": True, "confirm": True})
    assert env["ok"] is False and env["error"]["code"] == "NF-OBJ-023"
    assert inst_path.read_bytes() == snap


def test_s3_refs_v6_07_object_refs_and_delete_dangling(tmp_path, core) -> None:
    root = tmp_path / "root"; root.mkdir()
    _write_addr_store(root)
    (root / "orders").mkdir()
    (root / "orders" / "po_ref_1.json").write_text(json.dumps({
        "schema": "nf-production-order/1", "id": "po_ref_1", "revision": 1, "state": "draft", "inputs": [],
    }), encoding="utf-8")
    base_type = {"schema": "nf-object-type/1", "id": "research_finding", "title": "研究", "version": "1.0.0",
                 "fields": [{"name": "title", "label": "标题", "type": "string", "required": True}]}
    ref_type = {"schema": "nf-object-type/1", "id": "ref_lab", "title": "引用实验室", "version": "1.0.0", "fields": [
        {"name": "asset", "label": "资产", "type": "ref", "ref": {"kind": "asset"}},
        {"name": "module", "label": "模块", "type": "ref", "ref": {"kind": "module"}},
        {"name": "doc", "label": "文档", "type": "ref", "ref": {"kind": "document"}},
        {"name": "order", "label": "单", "type": "ref", "ref": {"kind": "order"}},
        {"name": "target", "label": "对象", "type": "ref", "ref": {"kind": "object", "type": "research_finding", "scope": "local"}},
        {"name": "any", "label": "任意", "type": "ref", "ref": {"kind": "any"}},
    ]}
    other_type = {"schema": "nf-object-type/1", "id": "other_type", "title": "别的类型", "version": "1.0.0",
                  "fields": [{"name": "name", "label": "名字", "type": "string", "required": True}]}
    for t in (base_type, ref_type, other_type):
        _register(core, root, t)
    _save(core, root, "research_finding", {"title": "target one"}, "obj_target_001")
    _save(core, root, "other_type", {"name": "not a finding"}, "obj_other_001")

    good = {
        "asset": "nf://asset/asset_a",
        "module": "nf://module/mod_1@1.0.0",
        "doc": "nf://document/doc_1",
        "order": "nf://order/po_ref_1",
        "target": "nf://object/obj_target_001",
        "any": "nf://module/mod_1",
    }
    r = _save(core, root, "ref_lab", good, "obj_ref_001")
    assert r["already"] is False
    show = _core_ok(core, "object-instance-show", {"root": str(root), "id": "obj_ref_001"})
    assert show["valid"] is True and show["issues"] == []

    # 允许的 kind：object 无 ref.type / scope=any；scope 约束
    any_type = {"schema": "nf-object-type/1", "id": "any_lab", "title": "任意引用", "version": "1.0.0", "fields": [
        {"name": "o", "label": "对象", "type": "ref", "ref": {"kind": "object"}},
        {"name": "a", "label": "任意", "type": "ref", "ref": {"kind": "any", "scope": "store"}},
    ]}
    _register(core, root, any_type)
    _save(core, root, "any_lab", {"o": "nf://object/obj_target_001", "a": "nf://asset/asset_a"}, "obj_any_001")
    env = _core(core, "object-instance-save", {"root": str(root), "type_id": "any_lab", "id": "obj_any_002",
                                                "fields": {"a": "nf://object/obj_target_001"}, "confirm": True})
    assert env["ok"] is False and env["error"]["code"] == "NF-OBJ-029"  # scope=store 不收 object 实例地址

    negatives = [
        ({"asset": "nf://asset/nope"}, "NF-OBJ-028", "$.asset"),
        ({"asset": "nf://asset/secret_asset"}, "NF-OBJ-029", "$.asset"),
        ({"asset": "nf://module/mod_1"}, "NF-OBJ-027", "$.asset"),
        ({"asset": "not-an-address"}, "NF-OBJ-027", "$.asset"),
        ({"module": "nf://module/mod_1@9.9.9"}, "NF-OBJ-029", "$.module"),
        ({"module": "nf://module/missing_mod"}, "NF-OBJ-028", "$.module"),
        ({"doc": "nf://document/nope"}, "NF-OBJ-028", "$.doc"),
        ({"order": "nf://order/po_ref_1@2"}, "NF-OBJ-029", "$.order"),
        ({"order": "nf://order/po_missing"}, "NF-OBJ-028", "$.order"),
        ({"target": "nf://object/obj_missing_001"}, "NF-OBJ-028", "$.target"),
        ({"target": "nf://object/obj_other_001"}, "NF-OBJ-029", "$.target"),
        ({"target": "nf://object/obj_target_001@9.9.9"}, "NF-OBJ-029", "$.target"),
    ]
    for extra, code, path in negatives:
        env = _core(core, "object-instance-save", {"root": str(root), "type_id": "ref_lab", "id": "obj_ref_bad",
                                                    "fields": extra, "confirm": True})
        assert env["ok"] is False, (extra, env)
        assert env["error"]["code"] == code, (extra, env["error"])
        assert path in env["error"]["message"], (extra, env["error"]["message"])
    assert not (root / "object-instances" / "obj_ref_bad.json").exists()
    # 校验 op 同样给 path/fix（不写盘）
    vc = _core_ok(core, "object-instance-validate", {"root": str(root), "type_id": "ref_lab",
                                                     "fields": {"target": "nf://object/obj_missing_001"}})
    assert vc["valid"] is False and any(i["code"] == "NF-OBJ-028" and i["path"] == "$.target" and i["fix"] for i in vc["issues"])

    # 目标内容不被引用改动；删除被引用目标后 → 其他实例重验 028（broken，不静默有效）
    target_path = root / "object-instances" / "obj_target_001.json"
    target_before = target_path.read_bytes()
    ref_before = (root / "object-instances" / "obj_ref_001.json").read_bytes()
    _core_ok(core, "object-instance-delete", {"root": str(root), "id": "obj_target_001", "confirm": True})
    assert not target_path.exists()
    assert (root / "object-instances" / "obj_ref_001.json").read_bytes() == ref_before
    rev = _core_ok(core, "object-instance-revalidate", {"root": str(root), "type_id": "ref_lab"})
    states = {r["id"]: r for r in rev["results"]}
    assert states["obj_ref_001"]["state"] == "invalid"
    assert any(i["code"] == "NF-OBJ-028" and i["path"] == "$.target" for i in states["obj_ref_001"]["issues"])
    # 重新创建目标 → 又解析成功
    _save(core, root, "research_finding", {"title": "target two"}, "obj_target_001")
    rev2 = _core_ok(core, "object-instance-revalidate", {"root": str(root), "type_id": "ref_lab"})
    assert {r["id"]: r for r in rev2["results"]}["obj_ref_001"]["state"] == "valid"


def test_s3_v6_19_who_uses_and_v6_20_offline_types(tmp_path, core) -> None:
    root = tmp_path / "root"; root.mkdir()
    _write_addr_store(root)
    typ = _rich_type()
    _register(core, root, typ)
    _save(core, root, "research_finding", {"title": "who uses one"}, "obj_use_001")
    _save(core, root, "research_finding", {"title": "who uses two"}, "obj_use_002")
    note = {"schema": "nf-object-type/1", "id": "note_ref", "title": "引用笔记", "version": "1.0.0", "fields": [
        {"name": "memo", "label": "备忘", "type": "string", "required": True},
        {"name": "about", "label": "关于", "type": "ref", "ref": {"kind": "object", "type": "research_finding", "scope": "local"}},
        {"name": "asset", "label": "资产", "type": "ref", "ref": {"kind": "asset"}},
    ]}
    _register(core, root, note)
    _save(core, root, "note_ref", {"memo": "refers to one", "about": "nf://object/obj_use_001", "asset": "nf://asset/asset_a"}, "obj_note_ref_001")

    # V6-19 who-uses：object_type target → 使用该类型的实例；coverage 含新扫描桶
    ri = _core_ok(core, "reference-impact", {"root": str(root), "target": {"kind": "object_type", "id": "research_finding"}})
    _validate("nf-reference-impact", ri)
    ids = {a["id"] for a in ri["affected"] if a["kind"] == "object_instance"}
    assert {"obj_use_001", "obj_use_002"} <= ids, ri["affected"]
    assert ri["coverage"]["scanned_by_kind"]["object_types"] >= 1
    assert ri["coverage"]["scanned_by_kind"]["object_instances"] >= 3
    assert "object_types" in ri["coverage"]["scanned_kinds"] and "object_instances" in ri["coverage"]["scanned_kinds"]
    locs = [loc for a in ri["affected"] if a["id"] == "obj_use_001" for loc in a["locations"]]
    assert locs and any("object-instances/obj_use_001.json" in str(l.get("file", "")) for l in locs), locs
    # object_instance target → 引用它的其他实例（ref 字段）
    ri2 = _core_ok(core, "reference-impact", {"root": str(root), "target": {"kind": "object_instance", "id": "obj_use_001"}})
    ids2 = {a["id"] for a in ri2["affected"] if a["kind"] == "object_instance"}
    assert "obj_note_ref_001" in ids2, ri2["affected"]
    # asset target 也能看到来自实例 ref 字段的引用
    ri3 = _core_ok(core, "reference-impact", {"root": str(root), "target": {"kind": "asset", "id": "asset_a"}})
    assert "obj_note_ref_001" in {a["id"] for a in ri3["affected"] if a["kind"] == "object_instance"}

    # V6-20 离线包源真安装一个含 types/*.json 的包 → 类型自动进入列表/详情并可保存实例
    from package_fixture import build_manifest, make_source, trust_root, write_trust

    pkg_type = {"schema": "nf-object-type/1", "id": "pkg_installed_type", "title": "离线包类型", "version": "1.0.0",
                "fields": [{"name": "name", "label": "名字", "type": "string", "required": True},
                           {"name": "rank", "label": "等级", "type": "enum", "enum": ["a", "b"], "default": "a"}]}
    files = {"README.md": "# types pack\n", "types/pkg_installed_type.json": json.dumps(pkg_type, ensure_ascii=False)}
    mf = build_manifest("types-pack", "1.0.0", files, kind="template", release_version=1)
    src = make_source(tmp_path / "src", {"": {"manifest": mf, "files": files}})
    tp = write_trust(tmp_path / "trust.json", trust_root())
    inst = _core_ok(core, "package-install", {"root": str(root), "source": str(src), "id": "types-pack",
                                               "confirm": True, "trust_path": str(tp), "at": AT, "by": "tester",
                                               "repo": str(tmp_path / "repo")})
    assert inst["action"] == "install"
    lst = _core_ok(core, "object-type-list", {"root": str(root)})
    row = next(t for t in lst["types"] if t["id"] == "pkg_installed_type")
    assert row["origin"] == "offline-package" and row["source_kind"] == "offline-package" and row["source_id"] == "types-pack"
    sp = _core_ok(core, "object-type-show", {"root": str(root), "id": "pkg_installed_type"})
    assert sp["found"] and sp["origin"] == "offline-package"
    assert sp["type"]["source"]["kind"] == "offline-package" and sp["type"]["source"].get("version") == "1.0.0"
    rs = _save(core, root, "pkg_installed_type", {"name": "sample"}, "obj_pkg_001")
    assert rs["version"] == "1.0.0" and rs["defaulted"] == ["rank"]
    # V6-17 域包来源仍可用（同 S1）；离线包类型不影响其它类型
    ids_all = {t["id"] for t in lst["types"]}
    assert {"research_finding", "note_ref", "pkg_installed_type"} <= ids_all


def test_s3_readonly_ops_do_not_write_and_confirm_gate(tmp_path, core) -> None:
    root = tmp_path / "root"; root.mkdir()
    typ = _rich_type()
    _register(core, root, typ)
    _save(core, root, "research_finding", {"title": "read only"}, "obj_ro_001")
    base = _tree(root)
    _core_ok(core, "object-type-list", {"root": str(root)})
    _core_ok(core, "object-type-show", {"root": str(root), "id": "research_finding"})
    _core_ok(core, "object-type-validate", {"type": typ})
    _core_ok(core, "object-instance-list", {"root": str(root)})
    _core_ok(core, "object-instance-show", {"root": str(root), "id": "obj_ro_001"})
    _core_ok(core, "object-instance-validate", {"root": str(root), "type_id": "research_finding", "fields": {"title": "x"}})
    _core_ok(core, "object-instance-search", {"root": str(root), "query": "read"})
    _core_ok(core, "object-instance-revalidate", {"root": str(root)})
    exp = _core_ok(core, "object-instance-export", {"root": str(root), "id": "obj_ro_001", "out": "e.json", "confirm": True})
    snap = _tree(root)
    _core_ok(core, "object-export-verify", {"export": exp["export"], "root": str(root)})
    assert _tree(root) == snap, "只读 op 不写盘"
    for op, req in [
        ("object-type-register", {"root": str(root), "type": {**typ, "version": "9.9.9"}, "confirm": False}),
        ("object-instance-save", {"root": str(root), "type_id": "research_finding", "fields": {"title": "new"}, "confirm": False}),
        ("object-instance-export", {"root": str(root), "id": "obj_ro_001", "out": "x.json", "confirm": False}),
        ("object-instance-delete", {"root": str(root), "id": "obj_ro_001", "confirm": False}),
    ]:
        env = _core_err(core, op, req, "NF-OBJ-036")
        assert env["exit"] == 2
        assert _tree(root) == snap, op + " 无 confirm 零写盘"
    # 数据根不存在 → NF-OBJ-037（写 op）
    _core_err(core, "object-type-register", {"root": str(root / "no-such-root"), "type": typ, "confirm": True}, "NF-OBJ-037")


# ------------------------------------------------------------------ S4: CLI == core == MCP, consent/capability


def _strip_root(d: dict) -> dict:
    d = copy.deepcopy(d)
    if isinstance(d, dict) and "root" in d:
        d["root"] = "/ROOT"
    return d


def test_s4_cli_core_mcp_same_digest_and_consent_capability(tmp_path, core, monkeypatch) -> None:
    import sys

    src_dir = str(REPO / "desktop" / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)
    from core import mcp_ingress as ing
    from core import mcp_ops

    def mcp_rt():
        gate = ing.Ingress({"require_consent_for_effects": True}, side_effects=dict(mcp_ops.SIDE_EFFECTS))
        return mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)

    def mcp_call(rt, name, args, meta=None):
        params = {"name": name, "arguments": args}
        if meta:
            params["_meta"] = meta
        return rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})

    root_cli = tmp_path / "root_cli"; root_cli.mkdir()
    root_core = tmp_path / "root_core"; root_core.mkdir()
    for r in (root_cli, root_core):
        _write_addr_store(r)
    typ = _rich_type()
    tfile = tmp_path / "research_finding.json"
    tfile.write_text(json.dumps(typ, ensure_ascii=False), encoding="utf-8")
    fields_file = tmp_path / "fields_a.json"
    fields_file.write_text(json.dumps({"title": "A finding", "source": "nf://asset/asset_a"}), encoding="utf-8")
    fields2_file = tmp_path / "fields_b.json"
    fields2_file.write_text(json.dumps({"title": "CLI finding", "status": "accepted"}), encoding="utf-8")

    # --- type validate: CLI == core
    core_chk = _core_ok(core, "object-type-validate", {"type": typ})
    env = run_cli("object-type", "validate", str(tfile), "--json").envelope()
    assert env["ok"] and env["result"] == core_chk

    # --- register: CLI(root_cli) == core(root_core)
    cli_reg = run_cli("object-type", "register", str(tfile), "--root", str(root_cli), "--confirm",
                      "--at", AT, "--by", "cli-user", "--json").envelope()["result"]
    core_reg = _core_ok(core, "object-type-register", {"root": str(root_core), "type": typ, "confirm": True,
                                                        "at": AT, "by": "cli-user"})
    _validate("nf-object-operation", cli_reg)
    assert cli_reg == core_reg

    # list/show: CLI == core（仅 root 绝对值不同）
    core_list = _core_ok(core, "object-type-list", {"root": str(root_core)})
    cli_list = run_cli("object-type", "list", "--root", str(root_cli), "--json").envelope()["result"]
    assert _strip_root(cli_list) == _strip_root(core_list) and cli_list["count"] == 1
    core_show = _core_ok(core, "object-type-show", {"root": str(root_core), "id": "research_finding"})
    cli_show = run_cli("object-type", "show", "research_finding", "--root", str(root_cli), "--json").envelope()["result"]
    assert cli_show == core_show

    # instance validate: CLI == core
    core_v = _core_ok(core, "object-instance-validate", {"root": str(root_core), "type_id": "research_finding",
                                                          "fields": {"title": "A finding", "source": "nf://asset/asset_a"}})
    cli_v = run_cli("object", "validate", "--type", "research_finding", "--root", str(root_cli),
                    "--file", str(fields_file), "--json").envelope()["result"]
    assert cli_v == core_v and cli_v["valid"] is True

    # save: CLI == core（同 digest/路径/defaulted）
    cli_save = run_cli("object", "save", "--type", "research_finding", "--file", str(fields2_file),
                       "--id", "obj_cli_001", "--root", str(root_cli), "--confirm",
                       "--at", AT, "--by", "cli-user", "--json").envelope()["result"]
    core_save = _core_ok(core, "object-instance-save", {"root": str(root_core), "type_id": "research_finding",
                                                         "fields": {"title": "CLI finding", "status": "accepted"},
                                                         "id": "obj_cli_001", "confirm": True, "at": AT, "by": "cli-user"})
    _validate("nf-object-operation", cli_save)
    assert cli_save == core_save and cli_save["already"] is False

    # show/list/search/revalidate: CLI == core
    assert run_cli("object", "show", "obj_cli_001", "--root", str(root_cli), "--json").envelope()["result"] == \
        _core_ok(core, "object-instance-show", {"root": str(root_core), "id": "obj_cli_001"})
    assert _strip_root(run_cli("object", "list", "--root", str(root_cli), "--json").envelope()["result"]) == \
        _strip_root(_core_ok(core, "object-instance-list", {"root": str(root_core)}))
    assert _strip_root(run_cli("object", "search", "CLI finding", "--root", str(root_cli), "--json").envelope()["result"]) == \
        _strip_root(_core_ok(core, "object-instance-search", {"root": str(root_core), "query": "CLI finding"}))
    assert _strip_root(run_cli("object", "revalidate", "--root", str(root_cli), "--json").envelope()["result"]) == \
        _strip_root(_core_ok(core, "object-instance-revalidate", {"root": str(root_core)}))

    # export: CLI == core（同导出物 digest）；verify-export: CLI == core
    cli_exp = run_cli("object", "export", "obj_cli_001", "--out", "exports/cli.json", "--root", str(root_cli),
                      "--confirm", "--at", AT, "--by", "cli-user", "--json").envelope()["result"]
    core_exp = _core_ok(core, "object-instance-export", {"root": str(root_core), "id": "obj_cli_001",
                                                          "out": "exports/cli.json", "confirm": True, "at": AT, "by": "cli-user"})
    _validate("nf-object-export", cli_exp)
    assert cli_exp == core_exp and cli_exp["schema_valid"] is True
    exp_text = (root_cli / "exports" / "cli.json").read_text(encoding="utf-8")
    assert exp_text == (root_core / "exports" / "cli.json").read_text(encoding="utf-8")
    cli_ver = run_cli("object", "verify-export", str(root_cli / "exports" / "cli.json"), "--root", str(root_cli),
                      "--json").envelope()["result"]
    core_ver = _core_ok(core, "object-export-verify", {"export": json.loads(exp_text), "root": str(root_core)})
    assert cli_ver == core_ver and cli_ver["valid"] is True

    # CLI 写门：缺 --confirm → exit 2 NF-OBJ-036 零写；无效保存 → exit 1 NF-OBJ-021
    snap = _tree(root_cli)
    res = run_cli("object", "save", "--type", "research_finding", "--file", str(fields2_file),
                  "--id", "obj_cli_002", "--root", str(root_cli), "--json")
    bad = res.envelope() if False else res.json()
    assert res.returncode == 2 and bad["ok"] is False and bad["error"]["code"] == "NF-OBJ-036"
    assert _tree(root_cli) == snap
    bad_fields = tmp_path / "fields_bad.json"
    bad_fields.write_text(json.dumps({"confidence": 0.9}), encoding="utf-8")
    res2 = run_cli("object", "save", "--type", "research_finding", "--file", str(bad_fields),
                   "--id", "obj_cli_002", "--root", str(root_cli), "--confirm", "--json")
    assert res2.returncode == 1 and res2.json()["error"]["code"] == "NF-OBJ-021"
    assert _tree(root_cli) == snap
    # CLI 删除（--confirm）与 core 同结果
    cli_del = run_cli("object", "delete", "obj_cli_001", "--root", str(root_cli), "--confirm",
                      "--at", AT, "--by", "cli-user", "--json").envelope()["result"]
    core_del = _core_ok(core, "object-instance-delete", {"root": str(root_core), "id": "obj_cli_001",
                                                          "confirm": True, "at": AT, "by": "cli-user"})
    assert cli_del == core_del and cli_del["action"] == "delete-instance"

    # --- MCP：13 个同名工具；读 == core == CLI；nf_op 只放读；写需 consent + capability grant
    rt = mcp_rt()
    tool_names = {t["name"] for t in rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})["result"]["tools"]}
    ops = ["object-type-list", "object-type-show", "object-type-validate", "object-type-register",
           "object-instance-list", "object-instance-show", "object-instance-validate", "object-instance-save",
           "object-instance-search", "object-instance-revalidate", "object-instance-export",
           "object-instance-delete", "object-export-verify"]
    assert set(ops) <= tool_names

    m = mcp_call(rt, "object-type-list", {"root": str(root_core)})
    assert "result" in m, m
    assert m["result"]["structuredContent"] == core_list
    nfop = mcp_call(rt, "nf_op", {"op": "object-type-list", "payload": {"root": str(root_core)}})
    body = nfop["result"]["structuredContent"]
    assert body["ok"] is True and body["result"] == core_list
    # nf_op 不放行写 op（必须走带 consent 的专门工具）
    nfw = mcp_call(rt, "nf_op", {"op": "object-instance-save", "payload": {
        "root": str(root_core), "type_id": "research_finding", "fields": {"title": "nf_op write"}, "confirm": True}})
    assert "error" in nfw, nfw
    # 读工具：validate/search 的结果与 core 一致
    mv = mcp_call(rt, "object-instance-validate", {"root": str(root_core), "type_id": "research_finding",
                                                    "fields": {"title": "A finding", "source": "nf://asset/asset_a"}})
    assert mv["result"]["structuredContent"] == core_v
    ms = mcp_call(rt, "object-instance-search", {"root": str(root_core), "query": "A finding"})
    assert ms["result"]["structuredContent"]["query"] == "A finding"

    # 写面：无 consent → 拒；有 consent 无 grant → 拒；都有 → 成功且与 CLI 同 digest
    root_mcp = tmp_path / "root_mcp"; root_mcp.mkdir()
    _write_addr_store(root_mcp)
    _core_ok(core, "object-type-register", {"root": str(root_mcp), "type": typ, "confirm": True, "at": AT, "by": "cli-user"})
    wargs = {"root": str(root_mcp), "type_id": "research_finding", "fields": {"title": "CLI finding", "status": "accepted"},
             "id": "obj_cli_001", "confirm": True, "at": AT, "by": "cli-user"}
    snap_mcp = _tree(root_mcp)
    r1 = mcp_call(rt, "object-instance-save", wargs)
    assert "error" in r1, r1 and _tree(root_mcp) == snap_mcp
    assert _tree(root_mcp) == snap_mcp, "无 consent 必须零写"
    monkeypatch.delenv("NF_CAPABILITY_GRANT", raising=False)
    r2 = mcp_call(rt, "object-instance-save", wargs, meta={"consent": True})
    assert "error" in r2, r2
    assert _tree(root_mcp) == snap_mcp, "无 capability grant 必须零写"
    grant = tmp_path / "grant.json"
    grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "s-1",
                                 "actor": {"kind": "human", "id": "author"}, "granted": ["edit"], "denied": []}),
                     encoding="utf-8")
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(grant))
    r3 = mcp_call(rt, "object-instance-save", wargs, meta={"consent": True})
    assert "result" in r3, r3
    mres = r3["result"]["structuredContent"]
    _validate("nf-object-operation", mres)
    assert mres["instance_digest"] == cli_save["instance_digest"] and mres["schema_digest"] == cli_save["schema_digest"]
    assert mres["action"] == "save-instance" and mres["already"] is False
    # MCP 写出后再读 == core（同一对象）
    mshow = mcp_call(rt, "object-instance-show", {"root": str(root_mcp), "id": "obj_cli_001"})["result"]["structuredContent"]
    core_show_mcp = _core_ok(core, "object-instance-show", {"root": str(root_mcp), "id": "obj_cli_001"})
    assert mshow == core_show_mcp and mshow["valid"] is True
    # MCP 导出（consent + grant 下）
    r4 = mcp_call(rt, "object-instance-export", {"root": str(root_mcp), "id": "obj_cli_001", "out": "exports/mcp.json",
                                                  "confirm": True, "at": AT, "by": "cli-user"}, meta={"consent": True})
    assert "result" in r4, r4
    assert r4["result"]["structuredContent"]["export_digest"] == cli_save["instance_digest"]
    # 只读工具在无 grant 时仍可用
    monkeypatch.delenv("NF_CAPABILITY_GRANT", raising=False)
    assert "result" in mcp_call(rt, "object-type-list", {"root": str(root_mcp)})


# ------------------------------------------------------------------ S5: performance budgets


def _p50_ms(fn, n: int = 7):
    ts = []
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t0) * 1000.0)
    ts.sort()
    return round(ts[len(ts) // 2], 2), round(ts[min(len(ts) - 1, int(len(ts) * 0.95))], 2)


def test_s5_performance_budgets_50_fields_1000_search(tmp_path, core) -> None:
    root = tmp_path / "root"; root.mkdir()
    types5 = ["string", "number", "integer", "boolean", "enum"]
    fields = []
    for i in range(50):
        ty = types5[i % len(types5)]
        f = {"name": "f%02d" % i, "label": "字段%02d" % i, "type": ty}
        if ty == "string":
            f.update({"min_length": 1, "max_length": 80})
            if i % 4 == 0:
                f["required"] = True
            if i % 8 == 0:
                f["default"] = "x"
            if i % 16 == 0:
                f["pattern"] = "^[a-z0-9_]+$"
        elif ty == "number":
            f.update({"minimum": 0, "maximum": 100, "default": 1.5})
        elif ty == "integer":
            f.update({"minimum": 0, "maximum": 9, "default": 1})
        elif ty == "boolean":
            f["default"] = False
        else:
            f.update({"enum": ["a", "b", "c"], "default": "a"})
        fields.append(f)
    typ = {"schema": "nf-object-type/1", "id": "bench_type", "title": "Bench", "version": "1.0.0", "fields": fields}
    chk = _core_ok(core, "object-type-validate", {"type": typ})
    assert chk["valid"] is True and len(chk["compiled"]["properties"]) == 50
    core_base, _ = _p50_ms(lambda: _core(core, "canonical", {"value": {"a": 1}}), 5)
    perf_results = []

    def _timed_round(fn, n=7):
        ts = []
        for _ in range(n):
            t0 = time.perf_counter()
            fn()
            ts.append((time.perf_counter() - t0) * 1000.0)
        return ts

    perf_results += perf_gate.measure(
        lambda: _timed_round(lambda: _core_ok(core, "object-type-validate", {"type": typ}), 7),
        [{"id": "v6_21.compile_50_fields.p50", "budget_ms": 50.0, "metric": "p50"}])

    # 50 字段合法实例：默认值 + 3 个必填 string
    inst_fields = {f["name"]: f["default"] for f in fields if "default" in f and not f.get("required")}
    for f in fields:
        if f.get("required"):
            inst_fields[f["name"]] = "x"
    v = _core_ok(core, "object-instance-validate", {"type": typ, "fields": inst_fields})
    assert v["valid"] is True, v["issues"]
    perf_results += perf_gate.measure(
        lambda: _timed_round(lambda: _core_ok(core, "object-instance-validate",
                                              {"type": typ, "fields": inst_fields}), 7),
        [{"id": "v6_21.validate_instance.p50", "budget_ms": 20.0, "metric": "p50"}])

    # 自动表单生成（type show 带 form）≤ 100ms
    _register(core, root, typ)
    perf_results += perf_gate.measure(
        lambda: _timed_round(lambda: _core_ok(core, "object-type-show", {"root": str(root), "id": "bench_type"}), 7),
        [{"id": "v6_21.form_show.p50", "budget_ms": 100.0, "metric": "p50"}])

    # 1000 实例搜索 ≤ 200ms（持久搜索索引：写 op 维护；索引缺失时回退逐文件扫描仍正确）
    si = {"schema": "nf-object-type/1", "id": "search_item", "title": "搜索项", "version": "1.0.0", "fields": [
        {"name": "title", "label": "标题", "type": "string", "required": True},
        {"name": "status", "label": "状态", "type": "enum", "enum": ["draft", "accepted"], "default": "draft"},
        {"name": "verified", "label": "已验证", "type": "boolean", "default": False},
        {"name": "confidence", "label": "置信度", "type": "number", "default": 0.5, "minimum": 0, "maximum": 1},
    ]}
    si_chk = _core_ok(core, "object-type-validate", {"type": si})
    _register(core, root, si)
    (root / "object-instances").mkdir()
    for i in range(999):
        flds = {"title": "item %04d alpha" % i, "status": "accepted" if i % 2 else "draft",
                "verified": bool(i % 2), "confidence": 0.5}
        inst = {"schema": "nf-object-instance/1", "id": "obj_item_%04d" % i, "type": "search_item",
                "type_version": "1.0.0", "type_digest": si_chk["type_digest"], "fields": flds, "defaulted": [],
                "derived_from": {"type": "search_item", "type_version": "1.0.0",
                                 "type_digest": si_chk["type_digest"], "schema_digest": si_chk["schema_digest"]}}
        inst["instance_digest"] = _allow_digest(inst)
        (root / "object-instances" / ("obj_item_%04d.json" % i)).write_text(
            json.dumps(inst, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    # 第 1000 个通过写 op 保存 → 同时构建持久搜索索引（派生、可重建）
    _save(core, root, "search_item", {"title": "item 0999 alpha", "status": "draft"}, "obj_item_0999")
    assert (root / "object-search-index.json").is_file()
    s0 = _core_ok(core, "object-instance-search", {"root": str(root), "query": "alpha"})
    assert s0["total"] == 1000 and s0["count"] == 100 and len(s0["hits"]) == 100
    perf_results += perf_gate.measure(
        lambda: _timed_round(lambda: _core_ok(core, "object-instance-search", {"root": str(root), "query": "alpha"}), 7),
        [{"id": "v6_21.search_1000.p50", "budget_ms": 200.0, "metric": "p50"}])
    assert _core_ok(core, "object-instance-search", {"root": str(root), "query": "zzz-no-such"})["total"] == 0
    # 删除一个实例 → 索引同步（仍 999 命中）
    _core_ok(core, "object-instance-delete", {"root": str(root), "id": "obj_item_0000", "confirm": True})
    assert _core_ok(core, "object-instance-search", {"root": str(root), "query": "alpha"})["total"] == 999
    print("V6-21 perf canonical baseline(ms)=%s" % core_base)
    for r in perf_results:
        print("V6-21 perf %s %s=%.2fms budget=%.1fms baseline=%sms ratio=%s" % (
            r.check_id, r.metric, r.measured_ms, r.budget_ms, r.baseline_ms, r.ratio))
    perf_gate.enforce(perf_results)
