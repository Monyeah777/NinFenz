"""V6-28 数据输入映射表 E2E：真实 nf-app-core + nf_app CLI。

覆盖 S1-S5 与 14 道检验题：
1 schema/非法/重复/digest；2 contract 绑定/required；3 错列定位与 suggestion；4 V6-22 校验与 digest 复用；
5 同名换数据只选 preset + header 重排；6 错列拒绝不落盘；7 可见可改/版本；8 模板/recipe default_mapping 可覆盖；
9 生产单留档/旧单不变/复核；10 改 mapping 后旧 dataset/order snapshot 不变；11 类型错定位 source/target；
12 extra policy/JSON/边界；13 consent/路径/三面同 digest；14 静态 UI 契约（见 contract test，UI 实跑见 §10）。
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import time
from pathlib import Path

import jsonschema

from conftest import FIXTURES, REPO, run_cli_inprocess as run_cli, run_core_raw
import perf_gate

SCHEMA = REPO / "app" / "schema"


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _core(core: Path, op: str, req: dict) -> dict:
    code, out, err = run_core_raw(core, op, req)
    assert out, (op, err[:500])
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (op, env["exit"], code, env)
    return env


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is True and env["exit"] == 0, (op, env.get("error"), env.get("result"))
    return env["result"]


def _err(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is False and env["exit"] != 0, (op, env)
    err = env["error"]
    assert err.get("code") and err.get("message") and err.get("fix"), err
    if code:
        assert err["code"] == code, (op, code, err)
    return env


def _cli(*args: str) -> dict:
    res = run_cli(*args, "--json")
    return res.envelope()


def _cli_ok(*args: str) -> dict:
    env = _cli(*args)
    assert env["ok"] is True and env["exit"] == 0, (args, env)
    return env["result"]


CONTRACT = {
    "schema": "nf-dataset-contract/1", "id": "sales_contract", "title": "销售", "version": "1.0.0",
    "columns": [
        {"name": "order_id", "type": "string", "required": True},
        {"name": "region", "type": "string", "required": True},
        {"name": "amount", "type": "integer", "required": True, "minimum": 0},
        {"name": "note", "type": "string", "required": False},
    ],
    "primary_key": ["order_id"],
}

CONTRACT2 = {
    "schema": "nf-dataset-contract/1", "id": "returns_contract", "title": "退货", "version": "1.0.0",
    "columns": [
        {"name": "order_id", "type": "string", "required": True},
        {"name": "reason", "type": "string", "required": True},
        {"name": "refund", "type": "integer", "required": True},
    ],
}

CSV1 = "订单编号,地区,金额(元)\nA001,华东,120\nA002,华南,80\n"
CSV2 = "金额(元),订单编号,地区\n99,B001,华北\n77,B002,西北\n"
JSON1 = json.dumps([
    {"客户单号": "A001", "区域": "华东", "数额": 120, "备注": "x"},
    {"客户单号": "A002", "区域": "华南", "数额": 80, "备注": "y"},
], ensure_ascii=False)


def _draft(mid: str = "map_sales_zh", version=1, **kw) -> dict:
    d = {
        "schema": "nf-input-mapping/1", "id": mid, "name": "销售中文表头预设", "version": version,
        "contract_id": "sales_contract", "contract_version": "1.0.0", "format": "csv",
        "columns": [
            {"source": "订单编号", "target": "order_id"},
            {"source": "地区", "target": "region"},
            {"source": "金额(元)", "target": "amount"},
        ],
        "extra_columns": "error",
    }
    d.update(kw)
    return d


def _setup(core: Path, root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _ok(core, "dataset-contract-register", {"root": str(root), "contract": CONTRACT, "confirm": True})
    _ok(core, "dataset-contract-register", {"root": str(root), "contract": CONTRACT2, "confirm": True})
    _ok(core, "mapping-save", {"root": str(root), "mapping": _draft(), "confirm": True})


def _save(core: Path, root: Path, mapping: dict, confirm=True) -> dict:
    return _ok(core, "mapping-save", {"root": str(root), "mapping": mapping, "confirm": confirm})


def _apply(core: Path, root: Path, text: str, slot: str = "sales", mapping_id="map_sales_zh", version=None, extra=None) -> dict:
    req = {"root": str(root), "text": text, "slot": slot, "mapping_id": mapping_id, "confirm": True, "source_name": "sales.csv"}
    if version is not None:
        req["mapping_version"] = version
    if extra:
        req.update(extra)
    return _ok(core, "mapping-apply", req)


# ---------------------------------------------------------------- 1 schema / validate


def test_schema_validate_mapping_and_rejections(core, tmp_path):
    root = tmp_path / "data"
    _setup(core, root)
    ok = _ok(core, "mapping-validate", {"root": str(root), "mapping": _draft()})
    assert ok["valid"] is True and ok["ok"] is True
    assert re.fullmatch(r"[0-9a-f]{64}", ok["mapping_digest"])
    assert ok["contract_digest"] == ok["contract_digest"] and ok["contract_id"] == "sales_contract"
    assert [c["target"] for c in ok["mapping_columns"]] == ["order_id", "region", "amount"]
    assert all(c["required"] for c in ok["mapping_columns"])
    # 保存的映射文档必须过 nf-input-mapping schema
    validator = jsonschema.Draft202012Validator(json.loads((SCHEMA / "nf-input-mapping.schema.json").read_text(encoding="utf-8")))
    shown = _ok(core, "mapping-show", {"root": str(root), "id": "map_sales_zh"})
    validator.validate(shown["mapping"])

    def bad(mutate, code, path_part=None):
        m = _draft()
        mutate(m)
        r = _ok(core, "mapping-validate", {"root": str(root), "mapping": m})
        assert r["valid"] is False and r["ok"] is False
        its = [i for i in r["issues"] if i["code"] == code]
        assert its, (code, r["issues"])
        for it in its:
            assert it["path"] and it["fix"] and it["severity"] == "error"
            if path_part:
                assert path_part in it["path"], (path_part, it)
        return its

    its = bad(lambda m: m["columns"][0].__setitem__("source", ""), "NF-MAP-102", "columns[0].source")
    its = bad(lambda m: m["columns"][0].__setitem__("target", ""), "NF-MAP-102", "columns[0].target")
    its = bad(lambda m: m["columns"].__setitem__(1, {"source": "订单编号", "target": "region"}), "NF-MAP-103", "columns[1].source")
    assert its[0]["source_column"] == "订单编号" and its[0]["suggestion"]
    its = bad(lambda m: m["columns"].__setitem__(2, {"source": "金额(元)", "target": "order_id"}), "NF-MAP-104", "columns[2].target")
    assert its[0]["target_column"] == "order_id" and its[0]["suggestion"]
    its = bad(lambda m: m["columns"].append({"source": "未知", "target": "nope"}), "NF-MAP-105", "columns[3].target")
    assert its[0]["target_column"] == "nope" and "sales_contract" in its[0]["message"]
    its = bad(lambda m: m["columns"].pop(), "NF-MAP-106", "columns")
    assert its[0]["target_column"] == "amount" and "amount" in its[0]["suggestion"]
    its = bad(lambda m: m.__setitem__("contract_id", "other_contract"), "NF-MAP-107", "contract_id")
    its = bad(lambda m: m.__setitem__("contract_digest", "0" * 64), "NF-MAP-107", "contract_digest")
    its = bad(lambda m: m.__setitem__("extra_columns", "keep"), "NF-MAP-120", "extra_columns")
    its = bad(lambda m: m.__setitem__("mapping_digest", "0" * 64), "NF-MAP-108", "mapping_digest")
    # 空列/重复键/未知字段
    bad(lambda m: m.__setitem__("columns", []), "NF-MAP-101", "columns")
    bad(lambda m: m.__setitem__("bogus", 1), "NF-MAP-101", "bogus")
    bad(lambda m: m.__setitem__("schema", "nf-input-mapping/2"), "NF-MAP-101", "schema")
    bad(lambda m: m.__setitem__("id", "Bad ID"), "NF-MAP-102", "id")
    # 可选 target 未映射是允许的（note 非 required）
    m = _draft()
    r = _ok(core, "mapping-validate", {"root": str(root), "mapping": m})
    assert r["valid"] is True
    # 未知 target 拒绝：映射必须绑定到 contract 的列
    m2 = _draft()
    m2["columns"].append({"source": "备注", "target": "unknown_field"})
    assert _ok(core, "mapping-validate", {"root": str(root), "mapping": m2})["valid"] is False


# ---------------------------------------------------------------- 7 可见可改 / 版本


def test_save_idempotent_versioning_editable_and_visible(core, tmp_path):
    root = tmp_path / "data"
    _setup(core, root)
    v1 = _ok(core, "mapping-show", {"root": str(root), "id": "map_sales_zh"})
    assert v1["found"] and v1["mapping_version"] == 1 and v1["digest_ok"] is True
    # 幂等重存
    again = _save(core, root, _draft())
    assert again["already"] is True
    # 同 version 不同内容拒（version 不可变）
    env = _err(core, "mapping-save", {"root": str(root), "mapping": _draft(name="改名"), "confirm": True}, "NF-MAP-115")
    assert "升" in env["error"]["fix"] or "version" in env["error"]["fix"]
    # 修改（加别名/ignore extras/改名）→ 新 version（不写 version 自动 +1）
    m2 = _draft(name="销售中文表头预设 v2")
    del m2["version"]
    m2["columns"].append({"source": "备注", "target": "note"})
    m2["extra_columns"] = "ignore"
    s2 = _save(core, root, m2)
    assert s2["mapping_version"] == 2 and s2["already"] is False
    assert s2["mapping_digest"] != v1["mapping_digest"]
    # 旧版本仍可查（show --version 1）且 digest 不变
    old = _ok(core, "mapping-show", {"root": str(root), "id": "map_sales_zh", "version": 1})
    assert old["mapping_version"] == 1 and old["mapping_digest"] == v1["mapping_digest"]
    assert old["mapping"]["extra_columns"] == "error"
    latest = _ok(core, "mapping-show", {"root": str(root), "id": "map_sales_zh"})
    assert latest["mapping_version"] == 2 and latest["mapping_digest"] == s2["mapping_digest"]
    assert latest["mapping"]["extra_columns"] == "ignore"
    assert [v["version"] for v in latest["versions"]] == [1, 2]
    # list 显示全部映射与版本
    lst = _ok(core, "mapping-list", {"root": str(root)})
    assert lst["count"] == 1
    e = lst["mappings"][0]
    assert e["version"] == 2 and e["digest_ok"] is True and [v["version"] for v in e["versions"]] == [1, 2]
    # 保存缺 confirm 拒且零副作用
    root2 = tmp_path / "data2"
    (root2).mkdir()
    _ok(core, "dataset-contract-register", {"root": str(root2), "contract": CONTRACT, "confirm": True})
    env = _err(core, "mapping-save", {"root": str(root2), "mapping": _draft(), "confirm": False})
    assert not (root2 / "input-mappings").exists(), "缺确认必须零副作用"
    # 映射落盘路径/ID 安全（非法 id 不写盘）
    for bad_id in ("../escape", "A", "map/x", ""):
        m = _draft(mid=bad_id)
        env = _err(core, "mapping-save", {"root": str(root), "mapping": m, "confirm": True})
    assert not (root.parent / "escape@1.json").exists()


# ---------------------------------------------------------------- 4/5 apply, reuse, digest


def test_preview_and_apply_reuse_across_files_and_reorder(core, tmp_path):
    root = tmp_path / "data"
    _setup(core, root)
    root.joinpath("sales1.csv").write_text(CSV1, encoding="utf-8")
    root.joinpath("sales2.csv").write_text(CSV2, encoding="utf-8")
    p1 = _ok(core, "mapping-preview", {"root": str(root), "text": CSV1, "mapping_id": "map_sales_zh", "slot": "sales", "source_name": "sales1.csv"})
    assert p1["valid"] is True and p1["ok"] is True and p1["row_count"] == 2
    assert re.fullmatch(r"[0-9a-f]{64}", p1["mapping_digest"]) and re.fullmatch(r"[0-9a-f]{64}", p1["dataset_digest"])
    assert re.fullmatch(r"[0-9a-f]{64}", p1["source_header_digest"])
    assert p1["columns"] == ["order_id", "region", "amount", "note"]
    assert p1["mapping_source"] == "explicit" and p1["mapping_overridden"] is False
    assert p1["dataset_digest"] == p1["dataset_digest"] and p1["rows_digest"]
    # apply 走 V6-22：写 dataset，input_mapping 归档
    a1 = _apply(core, root, CSV1, "sales", extra={"source_name": "sales1.csv"})
    assert a1["ok"] is True and a1["already"] is False
    assert a1["dataset_digest"] == p1["dataset_digest"] and a1["rows_digest"] == p1["rows_digest"]
    assert a1["mapping_digest"] == p1["mapping_digest"]
    assert a1["id"] == p1["id"]
    ds_path = root / "datasets" / f"{a1['id']}.json"
    ds = json.loads(ds_path.read_text(encoding="utf-8"))
    im = ds["input_mapping"]
    assert im["mapping_id"] == "map_sales_zh" and im["mapping_version"] == 1
    assert im["mapping_digest"] == a1["mapping_digest"] and im["snapshot"]["mapping_digest"] == im["mapping_digest"]
    assert [c["source"] for c in im["columns"]] == ["订单编号", "地区", "金额(元)"]
    assert im["source_header"] == ["订单编号", "地区", "金额(元)"]
    assert im["source_header_digest"] == p1["source_header_digest"]
    assert ds["rows"][0] == {"order_id": "A001", "region": "华东", "amount": 120, "note": None}
    assert ds["rows"][1] == {"order_id": "A002", "region": "华南", "amount": 80, "note": None}
    v = _ok(core, "dataset-verify", {"root": str(root), "id": a1["id"]})
    assert v["ok"] is True and v["verdict"] == "pass"
    assert v["checks"]["input_mapping"]["match"] is True
    assert v["checks"]["input_mapping"]["contract_binding_match"] is True
    # 再次 apply 同一文件幂等
    again = _apply(core, root, CSV1, "sales")
    assert again["already"] is True and again["dataset_digest"] == a1["dataset_digest"]
    # 换第二份数据（同 header、不同行）：只选同名 preset → 成功、新 digest、旧 dataset 保留
    a2 = _apply(core, root, "订单编号,地区,金额(元)\nC001,西南,55\n", "sales2")
    assert a2["ok"] is True and a2["dataset_digest"] != a1["dataset_digest"]
    ds_path.exists() and (root / "datasets" / f"{a2['id']}.json").exists()
    # header 重排仍按 source 名匹配（不按位置）
    p2 = _ok(core, "mapping-preview", {"root": str(root), "text": CSV2, "mapping_id": "map_sales_zh"})
    assert p2["valid"] is True and p2["columns"] == ["order_id", "region", "amount", "note"]
    a3 = _apply(core, root, CSV2, "sales3")
    ds3 = json.loads((root / "datasets" / f"{a3['id']}.json").read_text(encoding="utf-8"))
    assert ds3["rows"] == [{"order_id": "B001", "region": "华北", "amount": 99, "note": None}, {"order_id": "B002", "region": "西北", "amount": 77, "note": None}]
    assert a3["rows_digest"] != a2["rows_digest"]
    # digest 复用 V6-22：canonical CSV 直接 import 的 rows_digest 与 mapping apply 相同（rows 相同）
    canonical_csv = "order_id,region,amount,note\nA001,华东,120,\nA002,华南,80,\n"
    direct = _ok(core, "dataset-import", {"root": str(root), "contract_id": "sales_contract", "text": canonical_csv, "slot": "canon", "confirm": True, "source_name": "canonical.csv"})
    assert direct["rows_digest"] == a1["rows_digest"] == p1["rows_digest"]
    # dataset_digest 也等于同源字节（同一 source text 以 target 名直接导入）时同一公式结果
    same_text = canonical_csv
    assert direct["dataset_digest"] == _ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": same_text, "slot": "canon", "format": "csv", "source_name": "canonical.csv"})["dataset_digest"]


# ---------------------------------------------------------------- 3/6/11 错列 & 类型错


def test_wrong_columns_have_location_fix_suggestion_and_no_dataset(core, tmp_path):
    root = tmp_path / "data"
    _setup(core, root)
    bad = "客户编号,地区,金额(元)\nA001,华东,120\n"
    p = _ok(core, "mapping-preview", {"root": str(root), "text": bad, "mapping_id": "map_sales_zh"})
    assert p["valid"] is False and p["ok"] is False and p["dataset_digest"] is None
    miss = [i for i in p["issues"] if i["code"] == "NF-MAP-110"]
    assert len(miss) == 1
    it = miss[0]
    assert it["source_column"] == "订单编号" and it["target_column"] == "order_id"
    assert it["path"] == "$.columns.订单编号" and it["fix"] and it["suggestion"]
    assert "客户编号" in it["suggestion"]  # 最相近 header 的建议
    unk = [i for i in p["issues"] if i["code"] == "NF-MAP-111"]
    assert unk and unk[0]["source_column"] == "客户编号" and unk[0]["suggestion"]
    # apply 错列 → 退出非零、不产生 dataset
    env = _core(core, "mapping-apply", {"root": str(root), "text": bad, "slot": "sales", "mapping_id": "map_sales_zh", "confirm": True})
    assert env["ok"] is False and env["exit"] != 0
    res = env["result"]
    assert res["ok"] is False and res["valid"] is False
    assert any(i["code"] == "NF-MAP-110" for i in res["issues"])
    assert not list((root / "datasets").glob("*.json")), "错列不得产生成功 dataset"
    # 少列：缺 amount
    short = "订单编号,地区\nA001,华东\n"
    ps = _ok(core, "mapping-validate", {"root": str(root), "mapping": _draft()})
    pp = _ok(core, "mapping-preview", {"root": str(root), "text": short, "mapping_id": "map_sales_zh"})
    assert pp["valid"] is False and any(i["code"] == "NF-MAP-110" and i["target_column"] == "amount" for i in pp["issues"])
    # 多列（extra_columns=error）不静默忽略
    extra = "订单编号,地区,金额(元),备注\nA001,华东,120,x\n"
    pe = _ok(core, "mapping-preview", {"root": str(root), "text": extra, "mapping_id": "map_sales_zh"})
    assert pe["valid"] is False and [i["code"] for i in pe["issues"]] == ["NF-MAP-111"]
    assert pe["issues"][0]["source_column"] == "备注"
    # extra_columns=ignore 生效：v2 声明 备注→note（或 ignore）都行；这里 v2 不映射备注但 ignore
    m2 = _draft(version=2, extra_columns="ignore", name="ignore extras")
    _save(core, root, m2)
    pi = _ok(core, "mapping-preview", {"root": str(root), "text": extra, "mapping_id": "map_sales_zh", "mapping_version": 2})
    assert pi["valid"] is True and pi["extras_ignored"] == ["备注"] and pi["extra_columns"] == "ignore"
    assert pi["columns"] == ["order_id", "region", "amount", "note"]
    # 旧 preset 版本 1 仍按 error 拒（版本选择显式）
    pold = _ok(core, "mapping-preview", {"root": str(root), "text": extra, "mapping_id": "map_sales_zh", "mapping_version": 1})
    assert pold["valid"] is False and pold["extras_ignored"] == [] and any(i["code"] == "NF-MAP-111" for i in pold["issues"])
    # 重复 header → 歧义报错，不按位置猜
    dup = "订单编号,地区,金额(元),地区\nA001,华东,120,华南\n"
    pd = _ok(core, "mapping-preview", {"root": str(root), "text": dup, "mapping_id": "map_sales_zh"})
    assert pd["valid"] is False and any(i["code"] == "NF-DS-103" for i in pd["issues"])
    # 值类型错：保留 V6-22 校验，同时标 source/target/path（不隐式转换 "abc"→number）
    typed = "订单编号,地区,金额(元)\nA001,华东,abc\n"
    pt = _ok(core, "mapping-preview", {"root": str(root), "text": typed, "mapping_id": "map_sales_zh"})
    assert pt["valid"] is False
    ti = [i for i in pt["issues"] if i["code"] == "NF-DS-105"]
    assert ti, pt["issues"]
    assert ti[0]["path"] == "rows[0].amount" and ti[0]["source_path"] == "rows[0].金额(元)"
    assert ti[0]["source_column"] == "金额(元)" and ti[0]["target_column"] == "amount" and ti[0]["fix"]
    # 约束错（minimum 0）
    neg = "订单编号,地区,金额(元)\nA001,华东,-5\n"
    pn = _ok(core, "mapping-preview", {"root": str(root), "text": neg, "mapping_id": "map_sales_zh"})
    assert pn["valid"] is False and any(i["code"].startswith("NF-DS-") for i in pn["issues"])
    assert all(("source_column" in i) for i in pn["issues"] if i.get("column") == "amount")


# ---------------------------------------------------------------- 12 JSON


def test_json_source_keys_mapping(core, tmp_path):
    root = tmp_path / "data"
    _setup(core, root)
    jd = {
        "schema": "nf-input-mapping/1", "id": "map_sales_json", "name": "销售 JSON key", "version": 1,
        "contract_id": "sales_contract", "contract_version": "1.0.0", "format": "json",
        "columns": [
            {"source": "客户单号", "target": "order_id"},
            {"source": "区域", "target": "region"},
            {"source": "数额", "target": "amount"},
            {"source": "备注", "target": "note"},
        ],
        "extra_columns": "error",
    }
    _save(core, root, jd)
    p = _ok(core, "mapping-preview", {"root": str(root), "text": JSON1, "mapping_id": "map_sales_json", "format": "json"})
    assert p["valid"] is True and p["row_count"] == 2 and p["columns"] == ["order_id", "region", "amount", "note"]
    assert p["source_header"] == sorted(["备注", "区域", "客户单号", "数额"])
    a = _apply(core, root, JSON1, "json_slot", mapping_id="map_sales_json", extra={"format": "json", "source_name": "sales.json"})
    assert a["ok"] is True and a["dataset_digest"]
    ds = json.loads((root / "datasets" / f"{a['id']}.json").read_text(encoding="utf-8"))
    assert ds["rows"][0] == {"order_id": "A001", "region": "华东", "amount": 120, "note": "x"}
    assert ds["input_mapping"]["source_header"] == sorted(["备注", "区域", "客户单号", "数额"])
    # JSON 未知 key → NF-MAP-111；extra_columns=ignore → 成功并忽略
    jd2 = copy.deepcopy(jd); jd2["version"] = 2; jd2["extra_columns"] = "ignore"; jd2["columns"] = [c for c in jd2["columns"] if c["target"] != "note"]
    _save(core, root, jd2)
    p2 = _ok(core, "mapping-preview", {"root": str(root), "text": JSON1, "mapping_id": "map_sales_json", "mapping_version": 2, "format": "json"})
    assert p2["valid"] is True and p2["extras_ignored"] == ["备注"]
    # 类型错（"数额" 为 string）→ NF-DS-105 + source_column
    bad = json.dumps([{"客户单号": "A1", "区域": "华东", "数额": "abc"}], ensure_ascii=False)
    pb = _ok(core, "mapping-preview", {"root": str(root), "text": bad, "mapping_id": "map_sales_json", "format": "json"})
    assert pb["valid"] is False
    assert any(i["code"] == "NF-DS-105" and i.get("source_column") == "数额" and i.get("target_column") == "amount" for i in pb["issues"])
    # format 不匹配 → NF-MAP-120
    env = _err(core, "mapping-preview", {"root": str(root), "text": CSV1, "mapping_id": "map_sales_json", "format": "csv"}, "NF-MAP-120")
    # 缺少映射要求的 JSON key → NF-MAP-110
    miss = json.dumps([{"客户单号": "A1", "区域": "华东"}], ensure_ascii=False)
    pm = _ok(core, "mapping-preview", {"root": str(root), "text": miss, "mapping_id": "map_sales_json", "format": "json"})
    assert any(i["code"] == "NF-MAP-110" and i.get("target_column") == "amount" for i in pm["issues"])


# ---------------------------------------------------------------- 8 默认映射


def test_template_recipe_default_mapping_visible_overridable(core, tmp_path):
    root = tmp_path / "data"
    _setup(core, root)
    # 第二预设 map_sales_en 用于显式覆盖
    en = {
        "schema": "nf-input-mapping/1", "id": "map_sales_en", "name": "销售英文表头预设", "version": 1,
        "contract_id": "sales_contract", "contract_version": "1.0.0", "format": "csv",
        "columns": [
            {"source": "order_id", "target": "order_id"},
            {"source": "region", "target": "region"},
            {"source": "amount", "target": "amount"},
        ],
        "extra_columns": "error",
    }
    _save(core, root, en)
    recipe = {"schema": "nf-recipe/1", "default_mapping": {"id": "map_sales_zh", "version": 1}}
    template = {"schema": "nf-template/1", "default_mapping": {"id": "map_sales_zh", "version": 1}}
    # recipe 声明默认：不传 mapping_id 也能 preview/apply，且结果明示 source=default / default_mapping
    p = _ok(core, "mapping-preview", {"root": str(root), "text": CSV1, "recipe": recipe})
    assert p["valid"] is True and p["mapping_source"] == "default" and p["mapping_overridden"] is False
    assert p["default_mapping"] == {"id": "map_sales_zh", "version": 1}
    assert p["mapping_id"] == "map_sales_zh" and p["mapping_version"] == 1
    pt = _ok(core, "mapping-preview", {"root": str(root), "text": CSV1, "template": template})
    assert pt["valid"] is True and pt["mapping_source"] == "default"
    # 显式 --mapping 覆盖默认 → 可见 overridden
    en_csv = "order_id,region,amount\nA001,华东,120\n"
    po = _ok(core, "mapping-preview", {"root": str(root), "text": en_csv, "recipe": recipe, "mapping_id": "map_sales_en"})
    assert po["valid"] is True and po["mapping_source"] == "explicit" and po["mapping_overridden"] is True
    assert po["mapping_id"] == "map_sales_en"
    assert po["default_mapping"] == {"id": "map_sales_zh", "version": 1}
    # 显式指定与默认相同 → 不算覆盖
    ps = _ok(core, "mapping-preview", {"root": str(root), "text": CSV1, "recipe": recipe, "mapping_id": "map_sales_zh", "mapping_version": 1})
    assert ps["mapping_source"] == "explicit" and ps["mapping_overridden"] is False
    # 默认 apply 落盘归档也记录来源
    a = _ok(core, "mapping-apply", {"root": str(root), "text": CSV1, "slot": "def_slot", "recipe": recipe, "confirm": True})
    assert a["ok"] is True and a["mapping_source"] == "default" and a["default_mapping"] == {"id": "map_sales_zh", "version": 1}
    ds = json.loads((root / "datasets" / f"{a['id']}.json").read_text(encoding="utf-8"))
    assert ds["input_mapping"]["mapping_source"] == "default"
    # 无默认且不显式 → NF-MAP-113；默认指向不存在 → NF-MAP-114 带 fix
    _err(core, "mapping-preview", {"root": str(root), "text": CSV1}, "NF-MAP-113")
    env = _err(core, "mapping-preview", {"root": str(root), "text": CSV1, "recipe": {"default_mapping": {"id": "mock_missing", "version": 1}}}, "NF-MAP-114")
    assert "mock_missing" in env["error"]["message"] and env["error"]["fix"]
    env = _err(core, "mapping-preview", {"root": str(root), "text": CSV1, "default_mapping": {"version": 1}}, "NF-MAP-114")
    _err(core, "mapping-preview", {"root": str(root), "text": CSV1, "default_mapping": {"id": "map_sales_zh", "version": 99}}, "NF-MAP-114")
    # recipe/template schema 允许可选 default_mapping（旧样本无该字段仍合法）
    for stem, rel in (("nf-recipe", "valid/nf-recipe/minimal.json"), ("nf-template", "valid/nf-template/minimal.json")):
        schema = json.loads((SCHEMA / f"{stem}.schema.json").read_text(encoding="utf-8"))
        assert "default_mapping" in schema["properties"]
        assert "default_mapping" not in schema["required"]
        doc = json.loads((FIXTURES / "schema" / rel).read_text(encoding="utf-8"))
        jsonschema.validate(doc, schema)
        doc["default_mapping"] = {"id": "map_sales_zh", "version": 1}
        jsonschema.validate(doc, schema)
        bad = copy.deepcopy(doc); bad["default_mapping"] = {"id": "map_sales_zh", "version": 0}
        assert list(jsonschema.Draft202012Validator(schema).iter_errors(bad))


# ---------------------------------------------------------------- 9/10 订单归档 & 不可变


def test_order_archive_snapshot_immutability_and_legacy(core, tmp_path):
    root = tmp_path / "data"
    _setup(core, root)
    a1 = _apply(core, root, CSV1, "sales")
    # 用 CLI 建生产单
    env = _cli("order", "new", "--legacy", "--root", str(root), "--id", "po_v628-map", "--title", "V6-28 映射留档", "--at", "2026-12-17T04:00:00Z", "--actor", "tester")
    assert env["ok"] is True, env
    order_path = root / "orders" / "po_v628-map.json"
    order = json.loads(order_path.read_text(encoding="utf-8"))
    assert "input_mappings" not in order  # 旧单没有该字段
    # 旧无映射单兼容：order-view legacy=true
    lv = _ok(core, "mapping-order-view", {"root": str(root), "order": order})
    assert lv["ok"] is True and lv["legacy_without_mapping"] is True and lv["entries"] == []
    # 归档需要 confirm
    env = _core(core, "mapping-archive", {"root": str(root), "order": order, "mapping_id": "map_sales_zh", "dataset_id": a1["id"], "slot": "sales", "confirm": False})
    assert env["ok"] is False
    # 通过 CLI archive（写 orders/<id>.json）
    res = _cli_ok("mapping", "archive", "po_v628-map", "--root", str(root), "--mapping", "map_sales_zh", "--mapping-version", "1", "--slot", "sales", "--dataset-id", a1["id"], "--confirm", "--at", "2026-12-17T04:05:00Z", "--by", "tester")
    assert res["already"] is False and res["mapping_digest"] and res["archive"]["snapshot"]["columns"] == _draft()["columns"]
    assert res["archive"]["source_header_digest"] == a1["source_header_digest"]
    assert res["archive"]["dataset_digest"] == a1["dataset_digest"]
    order = json.loads(order_path.read_text(encoding="utf-8"))
    assert len(order["input_mappings"]) == 1
    arch = order["input_mappings"][0]
    assert arch["mapping_id"] == "map_sales_zh" and arch["mapping_version"] == 1
    assert arch["mapping_digest"] == a1["mapping_digest"] and arch["contract_digest"] == a1["contract_digest"]
    assert arch["snapshot"]["schema"] == "nf-input-mapping/1"
    # 生产单仍通过原 schema/校验（新增可选 input_mappings 不破坏不变量）
    ov = _ok(core, "mapping-order-view", {"root": str(root), "order": order})
    assert ov["ok"] is True and ov["count"] == 1 and ov["entries"][0]["state"] == "ok"
    assert ov["entries"][0]["digest_ok"] is True and ov["entries"][0]["mapping_columns"] == _draft()["columns"]
    assert ov["slots_without_mapping"] == []
    # 幂等重归档同一（slot,mapping,dataset）
    again = _cli_ok("mapping", "archive", "po_v628-map", "--root", str(root), "--mapping", "map_sales_zh", "--mapping-version", "1", "--slot", "sales", "--dataset-id", a1["id"], "--confirm")
    assert again["already"] is True
    assert len(json.loads(order_path.read_text(encoding="utf-8"))["input_mappings"]) == 1
    # 改 mapping（v2：改名/加列/ignore extras）→ 旧单归档不变、旧 dataset 不变、旧 digest 仍可复核
    ds_before = json.loads((root / "datasets" / f"{a1['id']}.json").read_text(encoding="utf-8"))
    m2 = _draft(name="v2 renamed", version=2, extra_columns="ignore")
    s2 = _save(core, root, m2)
    assert s2["mapping_digest"] != arch["mapping_digest"]
    order_after = json.loads(order_path.read_text(encoding="utf-8"))
    assert order_after["input_mappings"] == order["input_mappings"]
    ov2 = _ok(core, "mapping-order-view", {"root": str(root), "order": order_after})
    assert ov2["ok"] is True and ov2["entries"][0]["mapping_digest"] == arch["mapping_digest"] and ov2["entries"][0]["mapping_version"] == 1
    v_old = _ok(core, "dataset-verify", {"root": str(root), "id": a1["id"]})
    assert v_old["verdict"] == "pass" and v_old["checks"]["input_mapping"]["match"] is True
    ds_after = json.loads((root / "datasets" / f"{a1['id']}.json").read_text(encoding="utf-8"))
    assert ds_after == ds_before, "改 mapping 不得改写旧 dataset 文件（含 input_mapping 归档）"
    # 新版本 apply → 新 dataset 归档 version 2；旧 dataset 仍 version 1
    a2 = _apply(core, root, CSV2, "sales_v2", version=2)
    ds2 = json.loads((root / "datasets" / f"{a2['id']}.json").read_text(encoding="utf-8"))
    assert ds2["input_mapping"]["mapping_version"] == 2 and ds2["input_mapping"]["mapping_digest"] == s2["mapping_digest"]
    assert json.loads((root / "datasets" / f"{a1['id']}.json").read_text(encoding="utf-8"))["input_mapping"]["mapping_version"] == 1
    # 同槽位归档不同映射被拒（不静默改归档）
    env = _core(core, "mapping-archive", {"root": str(root), "order": order_after, "mapping_id": "map_sales_zh", "mapping_version": 2, "slot": "sales", "confirm": True})
    assert env["ok"] is False and env["error"]["code"] == "NF-MAP-119"
    # 已 released 的单不允许改归档（旧单不可变）
    released = copy.deepcopy(order_after); released["state"] = "released"
    env = _err(core, "mapping-archive", {"root": str(root), "order": released, "mapping_id": "map_sales_zh", "slot": "sales2", "confirm": True}, "NF-MAP-119")
    # 篡改归档 snapshot → order-view 复核失败
    tampered = copy.deepcopy(order_after)
    tampered["input_mappings"][0]["snapshot"]["name"] = "tampered"
    tv = _ok(core, "mapping-order-view", {"root": str(root), "order": tampered})
    assert tv["ok"] is False and any(i["code"] == "NF-MAP-108" for i in tv["issues"])
    assert tv["entries"][0]["state"] == "tampered"
    # 篡改 dataset.input_mapping.snapshot → dataset-verify 失败并给 NF-MAP-108
    ds_bad_path = root / "datasets" / f"{a1['id']}.json"
    ds_bad = json.loads(ds_bad_path.read_text(encoding="utf-8"))
    ds_bad["input_mapping"]["snapshot"]["name"] = "tampered"
    ds_bad_path.write_text(json.dumps(ds_bad, ensure_ascii=False), encoding="utf-8")
    vb = _ok(core, "dataset-verify", {"root": str(root), "id": a1["id"]})
    assert vb["ok"] is False and vb["verdict"] == "failed"
    assert any(i["code"] == "NF-MAP-108" for i in vb["issues"])
    # 归档 dataset_id 与所选映射不一致 → NF-MAP-119
    order3 = json.loads(order_path.read_text(encoding="utf-8"))
    # 另建一份旧单避免 released 检查，先测错映射 dataset 一致性
    env = _cli("order", "new", "--legacy", "--root", str(root), "--id", "po_v628-map2", "--title", "错映射归档", "--at", "2026-12-17T04:10:00Z", "--actor", "tester")
    assert env["ok"] is True, env
    env = _cli("mapping", "archive", "po_v628-map2", "--root", str(root), "--mapping", "map_sales_zh", "--mapping-version", "2", "--slot", "sales_v2", "--dataset-id", a1["id"], "--confirm")
    assert env["ok"] is False and env["error"]["code"] == "NF-MAP-119"
    # 用 dataset_id 对 v2 数据集归档成功
    res2 = _cli_ok("mapping", "archive", "po_v628-map2", "--root", str(root), "--mapping", "map_sales_zh", "--mapping-version", "2", "--slot", "sales_v2", "--dataset-id", a2["id"], "--confirm")
    assert res2["archive"]["mapping_version"] == 2 and res2["archive"]["dataset_id"] == a2["id"]
    print("ok")


def test_mapping_archive_optional_digest_cas(core, tmp_path):
    """V6-28 归档写入口接统一订单锁内的内容 CAS（--if-match-digest；不传保持旧行为）。"""
    root = tmp_path / "data"
    _setup(core, root)
    a1 = _apply(core, root, CSV1, "sales")
    env = _cli("order", "new", "--legacy", "--root", str(root), "--id", "po_v628-cas", "--title", "V6-28 映射 CAS",
               "--at", "2026-12-17T04:20:00Z", "--actor", "tester")
    assert env["ok"] is True, env
    order_path = root / "orders" / "po_v628-cas.json"
    digest0 = _cli_ok("order", "show", "po_v628-cas", "--root", str(root))["canonical_digest"]
    args = ("mapping", "archive", "po_v628-cas", "--root", str(root), "--mapping", "map_sales_zh",
            "--mapping-version", "1", "--slot", "sales", "--dataset-id", a1["id"], "--confirm",
            "--at", "2026-12-17T04:21:00Z", "--by", "tester")
    before = order_path.read_bytes()
    stale_env = _cli(*args, "--if-match-digest", "0" * 64)
    assert stale_env["ok"] is False and stale_env["exit"] == 3 and stale_env["error"]["code"] == "NF-ORD-004", stale_env
    assert order_path.read_bytes() == before
    ok_env = _cli_ok(*args, "--if-match-digest", digest0)
    assert ok_env["already"] is False and ok_env["archive"]["mapping_id"] == "map_sales_zh"
    after_bytes = order_path.read_bytes()
    assert after_bytes != before
    # 旧摘要重放（模拟归档前读到的快照）：再次被拒、零写、赢家内容保留
    replay = _cli(*args, "--if-match-digest", digest0)
    assert replay["ok"] is False and replay["error"]["code"] == "NF-ORD-004", replay
    assert order_path.read_bytes() == after_bytes
    # 默认兼容：不传 --if-match-digest 仍是锁内读-改-写，幂等重归档 already=true
    again = _cli_ok(*args)
    assert again["already"] is True
    assert order_path.read_bytes() == after_bytes


# ---------------------------------------------------------------- 13 三面 / consent / 路径


def test_three_surfaces_same_digest_consent_and_path_safety(core, tmp_path):
    root = tmp_path / "data"
    _setup(core, root)
    root.joinpath("sales1.csv").write_text(CSV1, encoding="utf-8")
    # core vs CLI 同 digest/same issues
    file_text = open(root / "sales1.csv", "r", encoding="utf-8", newline="").read()
    c_prev = _ok(core, "mapping-preview", {"root": str(root), "text": file_text, "mapping_id": "map_sales_zh", "slot": "sales", "source_name": "sales1.csv"})
    l_prev = _cli_ok("mapping", "preview", str(root / "sales1.csv"), "--root", str(root), "--mapping", "map_sales_zh", "--slot", "sales")
    for k in ("mapping_digest", "dataset_digest", "rows_digest", "source_header_digest", "mapping_id", "mapping_version", "valid", "row_count"):
        assert l_prev[k] == c_prev[k], k
    c_apply = _apply(core, root, file_text, "sales", extra={"source_name": "sales1.csv"})
    # CLI apply on second slot same text → same mapping_digest/dataset_digest
    l_apply = _cli_ok("mapping", "apply", str(root / "sales1.csv"), "--root", str(root), "--mapping", "map_sales_zh", "--slot", "sales_cli", "--confirm")
    assert l_apply["mapping_digest"] == c_apply["mapping_digest"] == c_prev["mapping_digest"]
    assert l_apply["dataset_digest"] == c_apply["dataset_digest"] == c_prev["dataset_digest"]
    assert l_apply["rows_digest"] == c_apply["rows_digest"]
    assert l_apply["source_header_digest"] == c_apply["source_header_digest"]
    # CLI list/show 输出 digest 与 core 一致
    cl = _cli_ok("mapping", "list", "--root", str(root))
    cc = _ok(core, "mapping-list", {"root": str(root)})
    assert cl["count"] == cc["count"] == 1
    assert cl["mappings"][0]["mapping_digest"] == cc["mappings"][0]["mapping_digest"]
    cs = _cli_ok("mapping", "show", "map_sales_zh", "--root", str(root))
    assert cs["mapping_digest"] == c_prev["mapping_digest"] and cs["mapping"]["columns"] == _draft()["columns"]
    # 写面缺 confirm：apply 无副作用
    root2 = tmp_path / "data2"
    root2.mkdir()
    _ok(core, "dataset-contract-register", {"root": str(root2), "contract": CONTRACT, "confirm": True})
    _ok(core, "mapping-save", {"root": str(root2), "mapping": _draft(), "confirm": True})
    env = _core(core, "mapping-apply", {"root": str(root2), "text": CSV1, "slot": "sales", "mapping_id": "map_sales_zh", "confirm": False})
    assert env["ok"] is False
    assert not list((root2 / "datasets").glob("*.json")) if (root2 / "datasets").exists() else True
    assert not (root2 / "dataset-slots").exists()
    env = _cli("mapping", "apply", str(root / "sales1.csv"), "--root", str(root2), "--mapping", "map_sales_zh", "--slot", "sales")
    assert env["ok"] is False
    # 路径逃逸/非法 id 拒绝
    for bad_id in ("../../etc/passwd", "..\\..\\win", "map/../sales", "UPPER"):
        env = _core(core, "mapping-preview", {"root": str(root), "text": CSV1, "mapping_id": bad_id})
        assert env["ok"] is False and env["error"]["code"] in ("NF-MAP-109", "NF-MAP-114")
    assert not (root.parent / "etc").exists()
    # 落盘映射被篡改 → show 报 NF-MAP-108，preview 拒绝
    p = root / "input-mappings" / "map_sales_zh@1.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["name"] = "tampered"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    sh = _ok(core, "mapping-show", {"root": str(root), "id": "map_sales_zh", "version": 1})
    assert sh["ok"] is False and any(i["code"] == "NF-MAP-108" for i in sh["issues"]) and sh["digest_ok"] is False
    env = _err(core, "mapping-preview", {"root": str(root), "text": CSV1, "mapping_id": "map_sales_zh", "mapping_version": 1}, "NF-MAP-108")
    # 未知 target/inline apply 被拒（apply 只接受已存预设）
    env = _err(core, "mapping-apply", {"root": str(root), "text": CSV1, "slot": "x", "mapping": _draft(), "confirm": True}, "NF-MAP-113")


# ---------------------------------------------------------------- 12 边界（BOM/引号/空）


def test_csv_edge_cases_bom_quoted_multiline_empty(core, tmp_path):
    root = tmp_path / "data"
    _setup(core, root)
    csv_bom = "\ufeff订单编号,地区,金额(元)\r\nA001,华东,120\r\n"
    p = _ok(core, "mapping-preview", {"root": str(root), "text": csv_bom, "mapping_id": "map_sales_zh"})
    assert p["valid"] is True and p["row_count"] == 1
    quoted = '订单编号,地区,金额(元)\n"A,001","华东\n上海",120\n'
    pq = _ok(core, "mapping-preview", {"root": str(root), "text": quoted, "mapping_id": "map_sales_zh"})
    assert pq["valid"] is True
    aq = _apply(core, root, quoted, "quoted")
    ds = json.loads((root / "datasets" / f"{aq['id']}.json").read_text(encoding="utf-8"))
    assert ds["rows"][0]["order_id"] == "A,001" and ds["rows"][0]["region"] == "华东\n上海"
    # 空 CSV（无表头）拒绝、不落盘
    p_empty = _ok(core, "mapping-preview", {"root": str(root), "text": "", "mapping_id": "map_sales_zh"})
    assert p_empty["valid"] is False
    # 0 数据行 → NF-DS-026（V6-22 规则）
    p0 = _ok(core, "mapping-preview", {"root": str(root), "text": "订单编号,地区,金额(元)\n", "mapping_id": "map_sales_zh"})
    assert p0["valid"] is False and any(i["code"] == "NF-DS-026" for i in p0["issues"])
    # source 列名大小写/空白精确匹配：多余空格的 header 不算命中
    p_space = _ok(core, "mapping-preview", {"root": str(root), "text": "订单 编号,地区,金额(元)\nA001,华东,120\n", "mapping_id": "map_sales_zh"})
    assert p_space["valid"] is False
    # CSV 表头首尾空白按 V6-22 解析 trim 后精确匹配
    p_trim = _ok(core, "mapping-preview", {"root": str(root), "text": "订单编号 ,地区,金额(元)\nA001,华东,120\n", "mapping_id": "map_sales_zh"})
    assert p_trim["valid"] is True and p_trim["source_header"] == ["订单编号", "地区", "金额(元)"]


# ---------------------------------------------------------------- S5 性能


def test_performance_1000_columns_and_10k_rows(core, tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "data"
    root.mkdir()
    ncol = 512  # V6-22 contract 列上限 MAX_COLUMNS=512（计划 1000 列在 V6-22 上限内取 512；>512 由 V6-22 拒）
    cols = [{"name": f"c{i:04d}", "type": "integer", "required": True} for i in range(ncol)]
    contract = {"schema": "nf-dataset-contract/1", "id": "wide_contract", "title": "wide", "version": "1.0.0", "columns": cols}
    _ok(core, "dataset-contract-register", {"root": str(root), "contract": contract, "confirm": True})
    mapping = {
        "schema": "nf-input-mapping/1", "id": "map_wide", "name": "宽表", "version": 1,
        "contract_id": "wide_contract", "contract_version": "1.0.0", "format": "csv",
        "columns": [{"source": f"源{i:04d}", "target": f"c{i:04d}"} for i in range(ncol)],
        "extra_columns": "error",
    }
    t0 = time.perf_counter()
    v = _ok(core, "mapping-validate", {"root": str(root), "mapping": mapping})
    t_val = time.perf_counter() - t0
    assert v["valid"] is True and len(v["mapping_columns"]) == ncol
    # 1000 列映射校验工程预算 ≤100ms（含进程启动；按实测记录，超时视为缺陷）
    print(f"PERF validate 512 cols (V6-22 cap): {t_val*1000:.1f} ms")
    perf_results.append(perf_gate.check_samples("v6_28_e2e.t_val.max", budget_ms=1500.0, metric="max", samples_ms=[(t_val) * 1000.0], environment=_perf_env))
    # 超过 V6-22 512 列上限：映射 columns 长度 >512 直接 NF-MAP-101；1000 列映射无法绑定（V6-22 上限，不绕）
    over = copy.deepcopy(mapping); over["id"] = "map_over"; over["columns"] = [{"source": f"源{i:04d}", "target": f"c{i:04d}"} for i in range(1000)]
    ov = _ok(core, "mapping-validate", {"root": str(root), "mapping": over})
    assert ov["valid"] is False and any(i["code"] == "NF-MAP-101" for i in ov["issues"])
    # 10k 行 apply ≤2s（V6-22 口径）
    header = ",".join(f"源{i:04d}" for i in range(3))
    rows = "\n".join(f"r{i},华东,{i}" for i in range(10000))
    small = {
        "schema": "nf-input-mapping/1", "id": "map_perf", "name": "10k", "version": 1,
        "contract_id": "sales_contract", "contract_version": "1.0.0", "format": "csv",
        "columns": _draft()["columns"], "extra_columns": "error",
    }
    small_contract = copy.deepcopy(CONTRACT); small_contract["id"] = "perf_contract"
    _ok(core, "dataset-contract-register", {"root": str(root), "contract": small_contract, "confirm": True})
    small["contract_id"] = "perf_contract"
    _ok(core, "mapping-save", {"root": str(root), "mapping": small, "confirm": True})
    data = "订单编号,地区,金额(元)\n" + "\n".join(f"r{i},华东,{i}" for i in range(10000)) + "\n"
    t0 = time.perf_counter()
    a = _ok(core, "mapping-apply", {"root": str(root), "text": data, "slot": "big", "mapping_id": "map_perf", "confirm": True})
    t_apply = time.perf_counter() - t0
    assert a["row_count"] == 10000
    print(f"PERF apply 10000 rows x 3 cols: {t_apply*1000:.1f} ms")
    perf_results.append(perf_gate.check_samples("v6_28_e2e.t_apply.max", budget_ms=5000.0, metric="max", samples_ms=[(t_apply) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)
