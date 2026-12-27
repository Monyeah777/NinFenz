"""V6-23 可复算数字 E2E：真实 nf-app-core + nf_app CLI。

覆盖 S1 AST/校验/错误定位；S2 精确求值（sum/count/avg/min/max/ratio/percent/round/growth/yoy、空集/null/除0/期间、
half_up/half_even/half_down/truncate、负数/大整数/千分位/canonical value/display/digests/trace）；
S3 dataset swap/reassemble 自动重算 + 旧值旧 trace 可读 + md/html/docx 同 AST 同显示串 + manifest；
S4 CLI==core 同 digest + 写 consent/只读（registry/MCP 静态在 contract 测试）；S5 性能预算 + 安全/错误矩阵。
不使用 mock；只读断言用树快照逐字节比较。
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import re
import time
import zipfile
from pathlib import Path

import jsonschema
import pytest

import perf_gate

from conftest import REPO, run_core_raw, run_cli_inprocess as run_cli
from conftest import preload_cli_inprocess
preload_cli_inprocess()

SCHEMA = REPO / "app" / "schema"
AT = "2026-12-17T02:00:00+08:00"
AT2 = "2026-12-17T03:00:00+08:00"
AT3 = "2026-12-17T04:00:00+08:00"


# ------------------------------------------------------------------ helpers


def _schema(name: str) -> dict:
    return json.loads((SCHEMA / (name + ".schema.json")).read_text(encoding="utf-8"))


def _validate(name: str, obj) -> None:
    jsonschema.Draft202012Validator(_schema(name)).validate(obj)


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha(obj_or_text) -> str:
    text = obj_or_text if isinstance(obj_or_text, str) else _canon(obj_or_text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _core(core: Path, op: str, req: dict) -> dict:
    code, out, err = run_core_raw(core, op, req)
    assert out, (op, err[:500])
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (op, env["exit"], code)
    return env


def _core_ok(core: Path, op: str, req: dict) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is True and env["exit"] == 0, (op, env.get("error"), str(env.get("result"))[:800])
    return env["result"]


def _core_err(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is False and env["exit"] != 0, (op, env)
    assert env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env["error"]
    if code:
        assert env["error"]["code"] == code, (op, code, env["error"])
    return env


def _cli_ok(*args: str) -> dict:
    res = run_cli(*args, "--json")
    env = res.envelope()
    assert env["ok"] is True and env["exit"] == 0, (args, env, res.stderr[:800])
    return env["result"]


def _cli_err(*args: str) -> dict:
    res = run_cli(*args, "--json")
    assert res.returncode != 0, res.stdout[:600]
    return res.json()


def _tree(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def P(decimals: int = 2, scale: str = "decimal", rounding: str = "half_up", grouping: bool = False) -> dict:
    return {"decimals": decimals, "scale": scale, "rounding": rounding, "grouping": grouping}


def agg(op: str, column: str | None = "amount", where: dict | None = None) -> dict:
    a: dict = {"op": op}
    if column is not None:
        a["column"] = column
    if where:
        a["where"] = where
    return a


def F_sum(where=None, **kw) -> dict:
    f = agg("sum", "amount", where)
    f["precision"] = P(**kw)
    return f


def F_count(column="amount", where=None, **kw) -> dict:
    f = agg("count", column, where)
    f["precision"] = P(**kw)
    return f


def F_ratio(num: dict, den: dict, **kw) -> dict:
    return {"op": "ratio", "numerator": num, "denominator": den, "precision": P(**kw)}


def _eval(core: Path, root: Path, formula: dict, name: str = "n", slot: str = "sales", dataset_id: str | None = None) -> dict:
    req = {"root": str(root), "formula": formula, "name": name}
    if dataset_id:
        req["dataset_id"] = dataset_id
    else:
        req["slot"] = slot
    r = _core_ok(core, "number-eval", req)
    _validate("nf-computed-number-eval", r)
    _validate("nf-computed-number", r["node"])
    _validate("nf-computed-number-trace", r["trace"])
    return r


def _validate_formula(core: Path, root: Path | None, formula: dict, name: str = "n", slot: str = "sales", dataset_id: str | None = None) -> dict:
    req = {"formula": formula, "name": name}
    if root is not None:
        req["root"] = str(root)
        if dataset_id:
            req["dataset_id"] = dataset_id
        else:
            req["slot"] = slot
    r = _core_ok(core, "number-validate", req)
    _validate("nf-computed-number-check", r)
    return r


def _save(core: Path, root: Path, formula: dict, name: str, slot: str = "sales", **kw) -> dict:
    req = {"root": str(root), "formula": formula, "name": name, "slot": slot,
           "confirm": True, "at": AT, "by": "tester"}
    req.update(kw)
    r = _core_ok(core, "number-save", req)
    _validate("nf-computed-number-operation", r)
    return r


# ------------------------------------------------------------------ fixtures

COLUMNS = [
    {"name": "region", "type": "string", "required": True},
    {"name": "month", "type": "date", "required": True},
    {"name": "amount", "type": "number"},
    {"name": "qty", "type": "integer", "required": True, "minimum": 1},
    {"name": "note", "type": "string"},
]

MAIN_CSV = (
    "region,month,amount,qty,note\n"
    "east,2024-03-01,50,5,a\n"
    "east,2025-03-01,70,7,b\n"
    "east,2025-04-01,20,2,c\n"
    "east,2026-03-01,105,10,d\n"
    "east,2026-04-01,15,1,h\n"
    "west,2025-07-01,,3,e\n"
    "west,2026-03-01,60,6,f\n"
    "north,2026-05-01,0,1,g\n"
    "north,2025-05-01,0,2,i\n"
)

MAIN_V2_CSV = (
    "region,month,amount,qty,note\n"
    "east,2024-03-01,500,5,a\n"
    "east,2025-03-01,70,7,b\n"
    "east,2025-04-01,20,2,c\n"
    "east,2026-03-01,105,10,d\n"
    "east,2026-04-01,15,1,h\n"
    "west,2025-07-01,,3,e\n"
    "west,2026-03-01,60,6,f\n"
    "north,2026-05-01,0,1,g\n"
    "north,2025-05-01,0,2,i\n"
)

NUMS_CSV = (
    "tag,v\n"
    "a,1.25\n"
    "a,1.25\n"
    "b,-1.25\n"
    "b,-1.25\n"
    "c,0.0005\n"
    "d,12345.6789\n"
    "e,-0.005\n"
)

BIG_CSV = (
    "k,n\n"
    "a,9007199254740993\n"
    "b,9007199254740995\n"
)


def _contract(cid: str = "sales_contract", columns=None, pk=None, title: str = "销售明细") -> dict:
    c = {
        "schema": "nf-dataset-contract/1", "id": cid, "title": title, "version": "1.0.0",
        "columns": copy.deepcopy(COLUMNS if columns is None else columns),
    }
    if pk is None:
        c["primary_key"] = ["region", "month"]
    elif pk:
        c["primary_key"] = pk
    return c


def _register(core: Path, root: Path, c: dict | None = None, **kw) -> dict:
    req = {"root": str(root), "contract": c or _contract(), "confirm": True, "at": AT, "by": "tester"}
    req.update(kw)
    return _core_ok(core, "dataset-contract-register", req)


def _import(core: Path, root: Path, text: str = MAIN_CSV, contract_id: str = "sales_contract",
            slot: str = "sales", source_name: str = "sales.csv", fmt: str = "csv", **kw) -> dict:
    req = {"root": str(root), "contract_id": contract_id, "text": text, "format": fmt,
           "source_name": source_name, "slot": slot, "confirm": True, "at": AT, "by": "tester"}
    req.update(kw)
    return _core_ok(core, "dataset-import", req)


def _setup_main(core: Path, tmp_path: Path, csv_text: str = MAIN_CSV) -> Path:
    root = tmp_path / "root"
    root.mkdir()
    _register(core, root)
    _import(core, root, text=csv_text)
    return root


def _setup_numbers(core: Path, tmp_path: Path) -> Path:
    root = tmp_path / "root"
    root.mkdir()
    cols = [{"name": "tag", "type": "string", "required": True},
            {"name": "v", "type": "number", "required": True}]
    _register(core, root, _contract("num_contract", cols, [], "数值边界"))
    _import(core, root, text=NUMS_CSV, contract_id="num_contract", slot="nums", source_name="nums.csv")
    return root


# ------------------------------------------------------------------ S1: formula AST / validation


def test_s1_formula_validate_structure_semantics_and_digests(core, tmp_path) -> None:
    root = _setup_main(core, tmp_path)
    ratio = F_ratio(agg("sum", "amount", {"region": "east"}), agg("sum", "amount"), decimals=1, scale="percent")

    # 无 root：只做结构校验（未给数据集 → 未求值）
    chk0 = _validate_formula(core, None, ratio, name="east_share")
    assert chk0["valid"] is True and chk0["evaluated"] is False and chk0["result"] is None
    assert len(chk0["formula_digest"]) == 64 and chk0["formula_text"]
    assert chk0["normalized_formula"]["precision"] == P(decimals=1, scale="percent")
    assert chk0["unit"] == "percent" and chk0["id"] is None

    # 给 root+slot：语义校验 + 求值预览
    chk = _validate_formula(core, root, ratio, name="east_share")
    assert chk["valid"] is True and chk["evaluated"] is True
    assert chk["result"] == {"value": "0.813", "display": "81.3%"}
    assert chk["evaluated"] is True and chk["unit"] == "percent" and chk["id"].startswith("num_")
    assert chk["dataset_digest"] == _core_ok(core, "dataset-list", {"root": str(root)})["datasets"][0]["dataset_digest"]
    assert chk["contract_digest"] and len(chk["contract_digest"]) == 64
    assert chk["issues"] == [] and chk["error_count"] == 0
    assert chk["formula_digest"] == _sha({"schema": "nf-computed-number-formula/1", "formula": chk["normalized_formula"]})

    # 未知 op / 字符串公式 / 未知字段 → NF-CALC-001（path+fix，不执行）
    for bad in (
        {"op": "eval", "expr": "1+1", "precision": P()},
        {"op": "sum", "column": "amount", "precision": P(), "script": "calc()"},
        {"op": "sum", "formula_text": "amount", "precision": P()},
        "sum(amount)",
        {"op": "sum", "column": "amount", "precision": P(), "where": {"region": {"$ne": "x"}}},
    ):
        r = _validate_formula(core, root, bad)
        assert r["valid"] is False and r["result"] is None and r["issues"], bad
        assert r["issues"][0]["code"] == "NF-CALC-001", (bad, r["issues"][0])
        assert r["issues"][0]["path"].startswith("$") and r["issues"][0]["fix"]

    # 精度语义错（normalize 前置）→ NF-CALC-008
    for bad in (
        {"op": "sum", "column": "amount", "precision": P(decimals=13)},
        {"op": "sum", "column": "amount", "precision": {"decimals": 99, "scale": "decimal"}},
        {"op": "sum", "column": "amount", "precision": {"decimals": 2, "scale": "fraction"}},
        {"op": "sum", "column": "amount", "precision": {"decimals": 2, "scale": "decimal", "rounding": "banker"}},
        {"op": "sum", "column": "amount", "precision": {"decimals": 2, "scale": "decimal", "grouping": "yes"}},
        {"op": "sum", "column": "amount", "precision": {"decimals": 2, "scale": "decimal", "grouping": 1}},
        {"op": "sum", "column": "amount", "precision": "2dp"},
    ):
        r = _validate_formula(core, root, bad)
        assert r["valid"] is False and r["result"] is None
        assert r["issues"][0]["code"] in ("NF-CALC-008", "NF-CALC-001"), (bad, r["issues"][0])

    # 缺列/非数值列/where 非法/未知列 → 002/003/004
    r = _validate_formula(core, root, {"op": "sum", "column": "nope", "precision": P()})
    assert r["valid"] is False and r["issues"][0]["code"] == "NF-CALC-002"
    assert r["issues"][0]["path"] == "$.formula.column" and "nope" in r["issues"][0]["message"]
    r = _validate_formula(core, root, {"op": "sum", "column": "note", "precision": P()})
    assert r["valid"] is False and r["issues"][0]["code"] == "NF-CALC-003"
    r = _validate_formula(core, root, {"op": "sum", "column": "amount", "where": {"nope": "x"}, "precision": P()})
    assert r["valid"] is False and r["issues"][0]["code"] == "NF-CALC-004" and "where" in r["issues"][0]["path"]
    r = _validate_formula(core, root, {"op": "sum", "column": "amount", "where": {"region": 5}, "precision": P()})
    assert r["valid"] is False and r["issues"][0]["code"] == "NF-CALC-004"
    r = _validate_formula(core, root, {"op": "sum", "column": "amount", "where": {"amount": 1.5}, "precision": P()})
    assert r["valid"] is False and r["issues"][0]["code"] in ("NF-CALC-001", "NF-CALC-004")
    r = _validate_formula(core, root, {"op": "sum", "column": "amount", "where": {f"k{i}": 1 for i in range(17)}, "precision": P()})
    assert r["valid"] is False and r["issues"][0]["code"] == "NF-CALC-004"
    # count 可用任意类型列（非数值列也可计数）
    r = _validate_formula(core, root, F_count("note", where={"region": "east"}, decimals=0))
    assert r["valid"] is True and r["result"]["value"] == "5"

    # yoy 语义：时间列类型 / 未知时间列 / percent+scale 冲突 / 嵌套过深
    yoy_bad_type = {"op": "yoy", "metric": agg("sum"), "time_column": "note", "grain": "year", "offset": 1, "precision": P()}
    r = _validate_formula(core, root, yoy_bad_type)
    assert r["valid"] is False and r["issues"][0]["code"] == "NF-CALC-007" and r["issues"][0]["path"] == "$.formula.time_column"
    yoy_unknown = {"op": "yoy", "metric": agg("sum"), "time_column": "zzz", "grain": "year", "offset": 1, "precision": P()}
    r = _validate_formula(core, root, yoy_unknown)
    assert r["valid"] is False and r["issues"][0]["code"] == "NF-CALC-002"
    pct_conflict = {"op": "percent", "value": F_ratio(agg("sum"), agg("sum")), "precision": P(decimals=1, scale="percent")}
    pct_conflict["value"].pop("precision")
    r = _validate_formula(core, root, pct_conflict)
    assert r["valid"] is False and r["issues"][0]["code"] == "NF-CALC-015"
    deep = agg("sum")
    for _ in range(14):
        deep = {"op": "round", "value": deep, "decimals": 2, "mode": "half_up"}
    r = _validate_formula(core, None, {"op": "round", "value": deep, "decimals": 2, "mode": "half_up", "precision": P()})
    assert r["valid"] is False and any(i["code"] == "NF-CALC-010" for i in r["issues"])

    # 直接 eval 非法公式 → core error 带 code/path/fix，不产出 result
    env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": {"op": "sum", "column": "nope", "precision": P()}, "name": "bad"})
    assert env["error"]["code"] == "NF-CALC-002" and env["error"].get("path") == "$.formula.column"
    env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": {"op": "eval", "expr": "os.system('calc')", "precision": P()}, "name": "bad"})
    assert env["error"]["code"] == "NF-CALC-001"

    # 节点 schema 拒假的 recomputable 标记（无 dataset/formula/digests 的「可复算」不成立）
    fake = {"schema": "nf-computed-number/1", "id": "num_aaaaaaaaaaaaaaaa", "name": "fake", "slot": "sales",
            "recomputable": True, "result": {"value": "1", "display": "1.00"}}
    errs = list(jsonschema.Draft202012Validator(_schema("nf-computed-number")).iter_errors(fake))
    assert errs


# ------------------------------------------------------------------ S2: exact evaluation


def test_s2_sum_count_avg_min_max_canonical_value_and_display(core, tmp_path) -> None:
    root = _setup_main(core, tmp_path)
    imp = _core_ok(core, "dataset-list", {"root": str(root)})["datasets"][0]

    ev = _eval(core, root, F_sum(where={"region": "east"}, decimals=2), "east_sum")
    node = ev["node"]
    assert node["result"] == {"value": "260", "display": "260.00"}
    assert node["unit"] == "number" and node["recomputable"] is True
    assert node["dataset_id"] == imp["id"] and node["dataset_digest"] == imp["dataset_digest"]
    assert node["slot"] == "sales" and node["name"] == "east_sum" and node["id"].startswith("num_") and len(node["id"]) == 20
    deps = node["dependencies"]
    assert deps["columns"] == ["amount", "region"] and deps["where"] == {"region": "east"}
    assert deps["rows_scanned"] == 9 and deps["rows_used"] == 5 and deps["null_rows"] == 0
    assert deps["time"] is None and len(deps["aggregates"]) == 1 and len(deps["filters"]) == 1
    a0 = deps["aggregates"][0]
    assert a0["path"] == "$.formula" and a0["op"] == "sum" and a0["column"] == "amount"
    assert a0["where"] == {"region": "east"} and a0["rows_matched"] == 5 and a0["rows_used"] == 5 and a0["null_rows"] == 0

    # sum 全体：9 匹配、1 个 null（west 2025-07）、8 个非 null（含 north 的两个 0）；null 不参与、不当 0 造数
    ev_all = _eval(core, root, F_sum(decimals=2), "total")
    assert ev_all["node"]["result"] == {"value": "320", "display": "320.00"}
    ad = ev_all["node"]["dependencies"]["aggregates"][0]
    assert ad["rows_matched"] == 9 and ad["rows_used"] == 8 and ad["null_rows"] == 1
    assert ev_all["node"]["dependencies"]["rows_used"] == 8 and ev_all["node"]["dependencies"]["null_rows"] == 1

    # 零值行不是空集：sum(north)=0 是真实 0（行存在且非 null）
    ev_zero = _eval(core, root, F_sum(where={"region": "north"}, decimals=2), "north_sum")
    assert ev_zero["node"]["result"] == {"value": "0", "display": "0.00"}
    assert ev_zero["node"]["dependencies"]["aggregates"][0]["rows_matched"] == 2

    # count：count(*)=9；count(amount)=8（排除 null）；count(amount where west)=1；count(*) where west=2
    assert _eval(core, root, F_count(None, decimals=0), "cnt_rows")["node"]["result"] == {"value": "9", "display": "9"}
    assert _eval(core, root, F_count("amount", decimals=0), "cnt_amount")["node"]["result"] == {"value": "8", "display": "8"}
    assert _eval(core, root, F_count("amount", where={"region": "west"}, decimals=0), "cnt_w")["node"]["result"] == {"value": "1", "display": "1"}
    assert _eval(core, root, F_count(None, where={"region": "west"}, decimals=0), "cnt_wr")["node"]["result"] == {"value": "2", "display": "2"}
    # count 空集 = 0（数学恒等，显式记录 rows_matched=0）
    ev_cnt0 = _eval(core, root, F_count(None, where={"region": "nowhere"}, decimals=0), "cnt0")
    assert ev_cnt0["node"]["result"] == {"value": "0", "display": "0"}
    assert ev_cnt0["node"]["dependencies"]["aggregates"][0]["rows_matched"] == 0

    # avg：amount 320/8 = 40；qty 37/9 = 4.111... → 4.11（只在最终精度舍入一次）
    assert _eval(core, root, {"op": "avg", "column": "amount", "precision": P(decimals=2)}, "avg_amount")["node"]["result"] == {"value": "40", "display": "40.00"}
    ev_q = _eval(core, root, {"op": "avg", "column": "qty", "precision": P(decimals=2)}, "avg_qty")
    assert ev_q["node"]["result"] == {"value": "4.11", "display": "4.11"}
    assert ev_q["node"]["unit"] == "number"

    # min/max
    assert _eval(core, root, {"op": "min", "column": "amount", "precision": P(decimals=2)}, "min")["node"]["result"] == {"value": "0", "display": "0.00"}
    assert _eval(core, root, {"op": "max", "column": "amount", "precision": P(decimals=2)}, "max")["node"]["result"] == {"value": "105", "display": "105.00"}

    # 空集 / 全 null：明确 NF-CALC-005，不造假 0
    for bad in (
        F_sum(where={"region": "nowhere"}),
        {"op": "avg", "column": "amount", "where": {"region": "nowhere"}, "precision": P()},
        {"op": "min", "column": "amount", "where": {"region": "nowhere"}, "precision": P()},
        {"op": "max", "column": "amount", "where": {"region": "nowhere"}, "precision": P()},
        F_sum(where={"month": "2025-07-01"}),  # 唯一匹配行 amount=null → 全 null
    ):
        env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": bad, "name": "bad"})
        assert env["error"]["code"] == "NF-CALC-005", (bad, env["error"])
        assert env["error"].get("path") and env["error"].get("fix")

    # formula_digest 对 key 顺序不敏感；改精度/where → 变
    f1 = {"op": "sum", "column": "amount", "where": {"region": "east"}, "precision": P(decimals=2)}
    f2 = {"precision": {"grouping": False, "rounding": "half_up", "scale": "decimal", "decimals": 2},
          "where": {"region": "east"}, "column": "amount", "op": "sum"}
    a = _eval(core, root, f1, "order_a")
    b = _eval(core, root, f2, "order_a")
    assert a["node"]["formula_digest"] == b["node"]["formula_digest"]
    assert a["node"]["value_digest"] == b["node"]["value_digest"]
    assert a["node"]["computed_digest"] == b["node"]["computed_digest"]
    assert a["node"]["id"] == b["node"]["id"]
    c = _eval(core, root, f1, "order_b")  # 名字变 → id 变，值摘要不变
    assert c["node"]["id"] != a["node"]["id"] and c["node"]["value_digest"] == a["node"]["value_digest"]
    d = _eval(core, root, F_sum(where={"region": "east"}, decimals=3), "order_a")
    assert d["node"]["formula_digest"] != a["node"]["formula_digest"] and d["node"]["value_digest"] != a["node"]["value_digest"]

    # 确定性：同输入反复求值同 value/display/digests
    again = _eval(core, root, f1, "order_a")
    assert again["node"] == a["node"] and again["trace"] == a["trace"]

    # digests 可复算（独立实现）
    for evx in (a, ev_all, ev_q, ev_zero):
        n = evx["node"]
        fd = _sha({"schema": "nf-computed-number-formula/1", "formula": n["formula"]})
        vd = _sha({"schema": "nf-computed-number-value/1", "value": n["result"]["value"],
                   "display": n["result"]["display"], "unit": n["unit"], "precision": n["precision"]})
        cd = _sha({"schema": "nf-computed-number-digest/1", "formula_digest": fd,
                   "dataset_digest": n["dataset_digest"], "contract_digest": n["contract_digest"], "value_digest": vd})
        idv = "num_" + _sha({"schema": "nf-computed-number-id/1", "slot": n["slot"], "name": n["name"], "formula": n["formula"]})[:16]
        assert n["formula_digest"] == fd and n["value_digest"] == vd and n["computed_digest"] == cd and n["id"] == idv
    tr = a["trace"]
    body = {k: v for k, v in tr.items() if k != "trace_digest"}
    assert tr["trace_digest"] == _sha(body) and a["trace_digest"] == tr["trace_digest"]
    assert tr["formula"] == a["node"]["formula"] and tr["formula_text"] == a["node"]["formula_text"]
    assert tr["dataset"]["dataset_digest"] == a["node"]["dataset_digest"]
    assert tr["contract"]["contract_digest"] == a["node"]["contract_digest"]
    assert tr["rows_scanned"] == 9 and tr["rows_used"] == 5 and tr["null_rows"] == 0
    assert tr["result"] == a["node"]["result"] and tr["unit"] == a["node"]["unit"]
    assert tr["columns"] == [{"name": "amount", "type": "number", "roles": ["aggregate"]},
                             {"name": "region", "type": "string", "roles": ["filter"]}]


def test_s2_ratio_percent_growth_round_rounding_and_precision(core, tmp_path) -> None:
    root = _setup_main(core, tmp_path)
    east = agg("sum", "amount", {"region": "east"})
    total = agg("sum", "amount")
    west = agg("sum", "amount", {"region": "west"})

    # ratio east/total = 0.8125：half_up 81.3% / half_even 81.2% / half_down 81.2% / truncate 81.2%
    up = _eval(core, root, F_ratio(east, total, decimals=1, scale="percent", rounding="half_up"), "share_up")
    assert up["node"]["result"] == {"value": "0.813", "display": "81.3%"} and up["node"]["unit"] == "percent"
    ev = _eval(core, root, F_ratio(east, total, decimals=1, scale="percent", rounding="half_even"), "share_even")
    assert ev["node"]["result"] == {"value": "0.812", "display": "81.2%"}
    hd = _eval(core, root, F_ratio(east, total, decimals=1, scale="percent", rounding="half_down"), "share_down")
    assert hd["node"]["result"] == {"value": "0.812", "display": "81.2%"}
    tr = _eval(core, root, F_ratio(east, total, decimals=1, scale="percent", rounding="truncate"), "share_trunc")
    assert tr["node"]["result"] == {"value": "0.812", "display": "81.2%"}
    assert len({x["node"]["formula_digest"] for x in (up, ev, hd, tr)}) == 4  # precision 进 formula_digest
    assert len({x["node"]["value_digest"] for x in (up, ev)}) == 2

    # 百分比精度：decimals 4 → 81.2500%（value 仍为分数 0.8125）；scale decimal 4 → 0.8125
    p4 = _eval(core, root, F_ratio(east, total, decimals=4, scale="percent"), "share_p4")
    assert p4["node"]["result"] == {"value": "0.8125", "display": "81.2500%"}
    d4 = _eval(core, root, F_ratio(east, total, decimals=4, scale="decimal"), "share_d4")
    assert d4["node"]["result"] == {"value": "0.8125", "display": "0.8125"} and d4["node"]["unit"] == "ratio"

    # ratio 的 trace：分子/分母两个聚合都留证据；rows_used 去重；null_rows 为各聚合 null 计数之和
    dep = up["node"]["dependencies"]
    assert len(dep["aggregates"]) == 2
    assert dep["aggregates"][0]["path"] == "$.formula.numerator" and dep["aggregates"][0]["rows_matched"] == 5
    assert dep["aggregates"][1]["path"] == "$.formula.denominator" and dep["aggregates"][1]["rows_matched"] == 9
    assert dep["aggregates"][1]["null_rows"] == 1 and dep["rows_used"] == 8 and dep["null_rows"] == 1
    assert dep["filters"] == [{"path": "$.formula.numerator", "where": {"region": "east"}}]
    assert up["node"]["formula_text"] == '(sum(amount where region="east")) / (sum(amount))'

    # percent op = value×100（display 带 %，value 为百分数）；配 scale=percent 冲突 → 015
    pct = {"op": "percent", "value": {"op": "ratio", "numerator": agg("sum", "amount", {"region": "east"}), "denominator": agg("sum", "amount")},
           "precision": P(decimals=1, scale="decimal")}
    pe = _eval(core, root, pct, "share_pct")
    assert pe["node"]["result"] == {"value": "81.3", "display": "81.3%"} and pe["node"]["unit"] == "percent"
    assert pe["node"]["value_digest"] != up["node"]["value_digest"]
    pct_bad = copy.deepcopy(pct); pct_bad["precision"] = P(decimals=1, scale="percent")
    env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": pct_bad, "name": "pct_bad"})
    assert env["error"]["code"] == "NF-CALC-015"

    # growth = (value-previous)/previous：east 260 vs west 60 → 3.333... → 3.33（ratio）；percent → 333.3%
    g = _eval(core, root, {"op": "growth", "value": east, "previous": west, "precision": P(decimals=2)}, "growth")
    assert g["node"]["result"] == {"value": "3.33", "display": "3.33"} and g["node"]["unit"] == "ratio"
    gp = _eval(core, root, {"op": "growth", "value": east, "previous": west, "precision": P(decimals=1, scale="percent")}, "growth_pct")
    assert gp["node"]["result"] == {"value": "3.333", "display": "333.3%"} and gp["node"]["unit"] == "percent"

    # round 包装：ratio 原始 0.8125，round 到 3 位 half_up → 0.813；half_even → 0.812；再按 precision 显示
    r_up = _eval(core, root, {"op": "round", "value": {"op": "ratio", "numerator": east, "denominator": total},
                              "decimals": 3, "mode": "half_up", "precision": P(decimals=3)}, "round_up")
    assert r_up["node"]["result"] == {"value": "0.813", "display": "0.813"}
    r_even = _eval(core, root, {"op": "round", "value": {"op": "ratio", "numerator": east, "denominator": total},
                                "decimals": 3, "mode": "half_even", "precision": P(decimals=3)}, "round_even")
    assert r_even["node"]["result"] == {"value": "0.812", "display": "0.812"}

    # 除零：ratio 0/0、growth previous 0、yoy 上期 0 → NF-CALC-006
    zero = agg("sum", "amount", {"region": "north"})
    env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": F_ratio(zero, zero), "name": "div0"})
    assert env["error"]["code"] == "NF-CALC-006" and env["error"].get("path") == "$.formula.denominator"
    env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": {"op": "growth", "value": east, "previous": zero, "precision": P()}, "name": "div0"})
    assert env["error"]["code"] == "NF-CALC-006" and env["error"].get("path") == "$.formula.previous"

    # growth 负数/下降：previous > value → 负增长
    down = _eval(core, root, {"op": "growth", "value": west, "previous": east, "precision": P(decimals=2, scale="percent")}, "growth_down")
    # (60-260)/260 = -0.76923 → decimals=2 百分比 -76.92%（value -0.7692）
    assert down["node"]["result"] == {"value": "-0.7692", "display": "-76.92%"}


def test_s2_numbers_boundaries_half_modes_negatives_grouping_and_bigint(core, tmp_path) -> None:
    root = _setup_numbers(core, tmp_path)

    def ev(formula, name="n"):
        return _core_ok(core, "number-eval", {"root": str(root), "slot": "nums", "formula": formula, "name": name})["node"]

    # 正数 tie 1.25 → decimals 1：half_up 1.3；half_even 1.2；half_down 1.2；truncate 1.2
    avg_a = {"op": "avg", "column": "v", "where": {"tag": "a"}}
    for mode, disp in (("half_up", "1.3"), ("half_even", "1.2"), ("half_down", "1.2"), ("truncate", "1.2")):
        n = ev({**avg_a, "precision": P(decimals=1, rounding=mode)}, "avg_a_" + mode)
        assert n["result"]["display"] == disp, (mode, n["result"])
        assert n["result"]["value"] == disp
    # 负数 tie -1.25：half_up（远离 0）→ -1.3；half_even → -1.2；half_down（向 0）→ -1.2
    avg_b = {"op": "avg", "column": "v", "where": {"tag": "b"}}
    for mode, disp in (("half_up", "-1.3"), ("half_even", "-1.2"), ("half_down", "-1.2"), ("truncate", "-1.2")):
        n = ev({**avg_b, "precision": P(decimals=1, rounding=mode)}, "avg_b_" + mode)
        assert n["result"]["display"] == disp, (mode, n["result"])
    # 千分位 + 四舍五入：12345.6789 → 12,345.68
    n = ev({"op": "sum", "column": "v", "where": {"tag": "d"}, "precision": P(decimals=2, grouping=True)}, "grouped")
    assert n["result"] == {"value": "12345.68", "display": "12,345.68"}
    n = ev({"op": "sum", "column": "v", "where": {"tag": "d"}, "precision": P(decimals=2, grouping=False)}, "plain")
    assert n["result"] == {"value": "12345.68", "display": "12345.68"}
    # 极小值：0.0005，decimals 3 half_up → 0.001；decimals 4 → 0.0005（canonical value 无指数）
    n = ev({"op": "sum", "column": "v", "where": {"tag": "c"}, "precision": P(decimals=3)}, "tiny3")
    assert n["result"] == {"value": "0.001", "display": "0.001"}
    n = ev({"op": "sum", "column": "v", "where": {"tag": "c"}, "precision": P(decimals=4)}, "tiny4")
    assert n["result"] == {"value": "0.0005", "display": "0.0005"}
    assert "e" not in n["result"]["value"].lower() and "E" not in n["result"]["value"]
    # 负小数 tie -0.005：half_up → -0.01；half_even → 0（值为 0，显示 0.00 不带负号）
    n = ev({"op": "sum", "column": "v", "where": {"tag": "e"}, "precision": P(decimals=2, rounding="half_up")}, "neg_tiny_up")
    assert n["result"] == {"value": "-0.01", "display": "-0.01"}
    n = ev({"op": "sum", "column": "v", "where": {"tag": "e"}, "precision": P(decimals=2, rounding="half_even")}, "neg_tiny_even")
    assert n["result"] == {"value": "0", "display": "0.00"}
    # min/max 负数
    assert ev({"op": "min", "column": "v", "precision": P(decimals=2)}, "mn")["result"] == {"value": "-1.25", "display": "-1.25"}
    assert ev({"op": "max", "column": "v", "precision": P(decimals=2)}, "mx")["result"] == {"value": "12345.68", "display": "12345.68"}
    # 2.5 → decimal 0：half_up→3，half_even→2
    sum_a = {"op": "sum", "column": "v", "where": {"tag": "a"}}
    assert ev({**sum_a, "precision": P(decimals=0, rounding="half_up")}, "half0_up")["result"] == {"value": "3", "display": "3"}
    assert ev({**sum_a, "precision": P(decimals=0, rounding="half_even")}, "half0_even")["result"] == {"value": "2", "display": "2"}

    # 大整数：超过 f64 安全整数（2^53+1 / +3）仍精确求和（不经过 f64）
    big_root = tmp_path / "bigroot"
    big_root.mkdir()
    cols = [{"name": "k", "type": "string", "required": True}, {"name": "n", "type": "integer", "required": True}]
    _register(core, big_root, _contract("big_contract", cols, [], "大整数"))
    _import(core, big_root, text=BIG_CSV, contract_id="big_contract", slot="big", source_name="big.csv")
    env = _core_ok(core, "number-eval", {"root": str(big_root), "slot": "big",
        "formula": {"op": "sum", "column": "n", "precision": P(decimals=2, grouping=True)}, "name": "big_sum"})
    assert env["node"]["result"] == {"value": "18014398509481988", "display": "18,014,398,509,481,988.00"}
    env2 = _core_ok(core, "number-eval", {"root": str(big_root), "slot": "big",
        "formula": {"op": "avg", "column": "n", "precision": P(decimals=2)}, "name": "big_avg"})
    assert env2["node"]["result"] == {"value": "9007199254740994", "display": "9007199254740994.00"}


def test_s2_yoy_month_quarter_year_missing_duplicate_and_trace(core, tmp_path) -> None:
    root = _setup_main(core, tmp_path)
    east = agg("sum", "amount", {"region": "east"})

    # 月粒度 offset 12，根 where=east（期间只在 east 行里选）：2026-04(15) vs 2025-04(20) → -25.0%
    f = {"op": "yoy", "metric": agg("sum", "amount"), "where": {"region": "east"},
         "time_column": "month", "grain": "month", "offset": 12, "precision": P(decimals=1, scale="percent")}
    ev = _eval(core, root, f, "yoy_month")
    n = ev["node"]
    assert n["result"] == {"value": "-0.25", "display": "-25.0%"} and n["unit"] == "percent"
    tr = ev["trace"]
    assert tr["time"]["column"] == "month" and tr["time"]["grain"] == "month" and tr["time"]["offset"] == 12
    assert tr["time"]["current"]["key"] == "2026-04" and tr["time"]["current"]["start"] == "2026-04-01" and tr["time"]["current"]["end"] == "2026-04-30"
    assert tr["time"]["previous"]["key"] == "2025-04" and tr["time"]["previous"]["start"] == "2025-04-01" and tr["time"]["previous"]["end"] == "2025-04-30"
    assert tr["time"]["require_unique_period"] is False
    aggs = tr["aggregates"]
    assert len(aggs) == 2 and [a["period"] for a in aggs] == ["2026-04", "2025-04"]
    assert all(a["op"] == "sum" and a["column"] == "amount" for a in aggs)
    assert all(a["where"] is None for a in aggs) and tr["filters"] == [{"path": "$.formula", "where": {"region": "east"}}]
    assert tr["rows_used"] == 2 and tr["null_rows"] == 0 and tr["rows_scanned"] == 9
    assert {"name": "month", "type": "date", "roles": ["time"]} in tr["columns"]
    assert n["formula_text"].startswith("yoy(sum(amount") and "time_column=month" in n["formula_text"] and "offset=12" in n["formula_text"] and 'region="east"' in n["formula_text"]

    # 年粒度 offset 1，无 where：2026 合计 180 vs 2025 合计 90 → +100.0%
    f_year = {"op": "yoy", "metric": agg("sum", "amount"), "time_column": "month", "grain": "year", "offset": 1, "precision": P(decimals=1, scale="percent")}
    ev_y = _eval(core, root, f_year, "yoy_year")
    assert ev_y["node"]["result"] == {"value": "1", "display": "100.0%"}
    assert ev_y["trace"]["time"]["current"]["key"] == "2026" and ev_y["trace"]["time"]["current"]["start"] == "2026-01-01"
    assert ev_y["trace"]["time"]["previous"]["key"] == "2025" and ev_y["trace"]["time"]["previous"]["end"] == "2025-12-31"
    assert ev_y["trace"]["rows_used"] == 7  # 2026: 4 rows; 2025: east 2025-03/04 + north 2025-05(0) = 3 (west null not used)

    # 季粒度 offset 4：2026-Q2(15+0) vs 2025-Q2(20) → -25.0%
    f_q = {"op": "yoy", "metric": agg("sum", "amount"), "time_column": "month", "grain": "quarter", "offset": 4, "precision": P(decimals=1, scale="percent")}
    ev_q = _eval(core, root, f_q, "yoy_q")
    assert ev_q["node"]["result"] == {"value": "-0.25", "display": "-25.0%"}
    assert ev_q["trace"]["time"]["current"]["key"] == "2026-Q2" and ev_q["trace"]["time"]["previous"]["key"] == "2025-Q2"

    # 缺上期：月粒度 offset 24 → 2024-05 无行 → NF-CALC-007
    f_miss = {"op": "yoy", "metric": agg("sum", "amount"), "time_column": "month", "grain": "month", "offset": 24, "precision": P()}
    env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": f_miss, "name": "yoy_miss"})
    assert env["error"]["code"] == "NF-CALC-007" and "2024-05" in env["error"]["message"]

    # 上期为 0：where north 月粒度 offset 12 → 2026-05(0) vs 2025-05(0) → NF-CALC-006
    f_zero = {"op": "yoy", "metric": agg("sum", "amount"), "where": {"region": "north"}, "time_column": "month", "grain": "month", "offset": 12, "precision": P()}
    env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": f_zero, "name": "yoy_zero"})
    assert env["error"]["code"] == "NF-CALC-006"

    # 重复期间：require_unique_period=true（年粒度 2026 多行）→ NF-CALC-007；去掉开关即可按期间聚合
    f_dup = copy.deepcopy(f_year); f_dup["require_unique_period"] = True
    env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": f_dup, "name": "yoy_dup"})
    assert env["error"]["code"] == "NF-CALC-007" and "重复期间" in env["error"]["message"]

    # 非 date 时间列 / offset 越界
    f_tc = {"op": "yoy", "metric": agg("sum", "amount"), "time_column": "note", "grain": "year", "offset": 1, "precision": P()}
    env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": f_tc, "name": "yoy_tc"})
    assert env["error"]["code"] == "NF-CALC-007" and env["error"].get("path") == "$.formula.time_column"
    for off in (0, 121):
        fb = copy.deepcopy(f_year); fb["offset"] = off
        env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": fb, "name": "yoy_off"})
        assert env["error"]["code"] in ("NF-CALC-001", "NF-CALC-007") and env["error"].get("path")

    # yoy 的确定性 + digest 可复算
    again = _eval(core, root, f_year, "yoy_year")
    assert again["node"] == ev_y["node"] and again["trace"] == ev_y["trace"]
    body = {k: v for k, v in ev_y["trace"].items() if k != "trace_digest"}
    assert ev_y["trace"]["trace_digest"] == _sha(body)


# ------------------------------------------------------------------ S3: swap / reassemble / trace / render


def _output_digest(slot: str, ds: dict, bindings: list, rendered: dict, computed: list) -> str:
    body = {"schema": "nf-dataset-output/1", "slot": slot, "dataset_digest": ds["dataset_digest"],
            "schema_digest": ds["schema_digest"], "rows_digest": ds["rows_digest"],
            "bindings": bindings, "rendered": rendered}
    if computed:
        body["computed"] = [{"id": c["id"], "computed_digest": c["computed_digest"], "value_digest": c["value_digest"],
                             "value": c["result"]["value"], "display": c["result"]["display"],
                             "trace_digest": c["trace_digest"]} for c in computed]
    return _sha(body)


def test_s3_swap_reassemble_autorecompute_old_value_and_trace_kept(core, tmp_path) -> None:
    root = _setup_main(core, tmp_path)
    ratio = F_ratio(agg("sum", "amount", {"region": "east"}), agg("sum", "amount"), decimals=1, scale="percent")
    old_ev = _eval(core, root, ratio, "east_share")
    old_node = old_ev["node"]
    assert old_node["result"] == {"value": "0.813", "display": "81.3%"}
    old_id = old_node["id"]
    old_vd = old_node["value_digest"]
    old_cd = old_node["computed_digest"]
    old_td = old_node["trace_digest"]
    old_dataset = _core_ok(core, "dataset-list", {"root": str(root)})["datasets"][0]
    old_ds_id = old_dataset["id"]

    # save：节点 + 不可变 trace 快照落盘；幂等 already=true 时字节不变
    sv = _save(core, root, ratio, "east_share")
    assert sv["action"] == "save" and sv["already"] is False and sv["id"] == old_id
    assert sv["value_digest"] == old_vd and sv["formula_digest"] == old_node["formula_digest"]
    assert sv["computed_digest"] == old_cd and sv["dataset_digest"] == old_node["dataset_digest"]
    assert sv["result"] == {"value": "0.813", "display": "81.3%"}
    assert (root / sv["path"]).is_file() and sv["path"] == "computed-numbers/" + old_id + ".json"
    tr_path = root / "computed-number-traces" / (old_id + "-" + old_cd + ".json")
    assert tr_path.is_file()
    node_disk = json.loads((root / sv["path"]).read_text(encoding="utf-8"))
    _validate("nf-computed-number", node_disk)
    assert node_disk["recomputable"] is True and node_disk["history"][-1]["computed_digest"] == old_cd
    old_trace_bytes = tr_path.read_bytes()
    before = _tree(root)

    sv2 = _save(core, root, ratio, "east_share")
    assert sv2["already"] is True and _tree(root) == before, "重复保存同输入同 id 必须幂等零写入"
    assert _core_ok(core, "number-list", {"root": str(root)})["count"] == 1
    shown = _core_ok(core, "number-show", {"root": str(root), "id": old_id})
    assert shown["found"] is True and shown["stale"] is False and shown["node"]["recomputable"] is True
    assert shown["slot_dataset_digest"] == old_node["dataset_digest"]

    # number-trace 与 eval 的 trace 一致；旧 trace_digest 可复算
    tr0 = _core_ok(core, "number-trace", {"root": str(root), "id": old_id})
    _validate("nf-computed-number-trace", tr0)
    assert tr0 == old_ev["trace"] and tr0["trace_digest"] == old_td
    assert tr0["result"] == {"value": "0.813", "display": "81.3%"}
    assert tr0["dataset"]["dataset_digest"] == old_node["dataset_digest"]

    # reassemble（仅 computed 节点、无绑定）：只读重算，output_digest 含 computed[]
    before = _tree(root)
    r1 = _core_ok(core, "dataset-reassemble", {"root": str(root), "slot": "sales"})
    _validate("nf-dataset-reassemble", r1)
    assert _tree(root) == before, "reassemble 只读"
    assert r1["ok"] is True and r1["bindings"] == [] and r1["rendered"] == {}
    assert len(r1["computed"]) == 1
    c1 = r1["computed"][0]
    assert c1["id"] == old_id and c1["ok"] is True and c1["display"] == "81.3%" and c1["result"]["value"] == "0.813"
    assert c1["value_digest"] == old_vd and c1["computed_digest"] == old_cd and c1["trace_digest"] == old_td
    assert r1["output_digest"] == _output_digest("sales", r1["dataset"], [], {}, r1["computed"])
    assert r1["output_digest"] != old_dataset["dataset_digest"]

    out1 = _core_ok(core, "dataset-output-save", {"root": str(root), "slot": "sales", "out": "rendered/sales.json",
                                                 "confirm": True, "at": AT, "by": "tester"})
    _validate("nf-dataset-operation", out1)
    assert out1["output_digest"] == r1["output_digest"] and out1["already"] is False
    old_out_digest = out1["output_digest"]
    rec1 = json.loads((root / "dataset-outputs" / (old_out_digest + ".json")).read_text(encoding="utf-8"))
    assert rec1["computed"][0]["display"] == "81.3%" and rec1["computed"][0]["value_digest"] == old_vd
    rendered1 = json.loads((root / "rendered" / "sales.json").read_text(encoding="utf-8"))
    assert rendered1["output_digest"] == old_out_digest and rendered1["computed"][0]["display"] == "81.3%"

    # 同 schema 新数据（east 2024-03: 50→500）：east=710 total=770 → 92.2%
    imp2 = _import(core, root, text=MAIN_V2_CSV, source_name="sales_v2.csv", at=AT2)
    assert imp2["contract_digest"] == old_dataset["contract_digest"] and imp2["schema_digest"] == old_dataset["schema_digest"]
    assert imp2["dataset_digest"] != old_dataset["dataset_digest"]
    new_ds_id = imp2["id"]
    slot_before_swap = json.loads((root / "dataset-slots" / "sales.json").read_text(encoding="utf-8"))
    assert slot_before_swap["dataset_id"] == old_ds_id

    before = _tree(root)
    pv = _core_ok(core, "dataset-swap-preview", {"root": str(root), "slot": "sales", "dataset_id": new_ds_id})
    _validate("nf-dataset-swap", pv)
    assert _tree(root) == before, "swap preview 必须只读"
    assert pv["can_swap"] is True and pv["contract_same"] is True and pv["applied"] is False
    assert pv["issues"] == [] and len(pv["computed"]) == 1
    assert pv["computed"][0]["id"] == old_id and pv["computed"][0]["ok"] is True
    assert pv["computed"][0]["display"] == "92.2%" and pv["computed"][0]["result"]["value"] == "0.922"
    assert pv["computed"][0]["dataset_digest"] == imp2["dataset_digest"]
    assert pv["computed"][0]["computed_digest"] != old_cd and pv["computed"][0]["value_digest"] != old_vd

    # 未确认 → 零写入
    env = _core_err(core, "dataset-swap", {"root": str(root), "slot": "sales", "dataset_id": new_ds_id})
    assert env["error"]["code"] == "NF-DS-012" and _tree(root) == before

    # apply：槽位切换 + computed 节点自动重算（新值/新 digest/history 追加；旧 trace 文件不动）
    sw = _core_ok(core, "dataset-swap", {"root": str(root), "slot": "sales", "dataset_id": new_ds_id,
                                          "confirm": True, "at": AT2, "by": "tester"})
    _validate("nf-dataset-operation", sw)
    assert sw["action"] == "swap" and sw["already"] is False and sw["dataset_digest"] == imp2["dataset_digest"]
    assert _core_ok(core, "dataset-verify", {"root": str(root), "id": old_ds_id})["verdict"] == "pass"
    assert _core_ok(core, "dataset-verify", {"root": str(root), "id": new_ds_id})["verdict"] == "pass"
    assert tr_path.read_bytes() == old_trace_bytes, "旧 trace 快照必须逐字节保留（不覆盖）"

    node_after = json.loads((root / "computed-numbers" / (old_id + ".json")).read_text(encoding="utf-8"))
    _validate("nf-computed-number", node_after)
    assert node_after["result"] == {"value": "0.922", "display": "92.2%"}
    assert node_after["dataset_digest"] == imp2["dataset_digest"] and node_after["dataset_id"] == new_ds_id
    assert node_after["value_digest"] != old_vd and node_after["computed_digest"] != old_cd
    new_cd = node_after["computed_digest"]
    new_vd = node_after["value_digest"]
    new_td = node_after["trace_digest"]
    hist = node_after["history"]
    assert len(hist) == 2
    assert hist[0]["computed_digest"] == old_cd and hist[0]["value_digest"] == old_vd and hist[0]["display"] == "81.3%"
    assert hist[0]["dataset_digest"] == old_node["dataset_digest"] and hist[0]["trace_digest"] == old_td
    assert hist[1]["computed_digest"] == new_cd and hist[1]["display"] == "92.2%"
    assert (root / "computed-number-traces" / (old_id + "-" + new_cd + ".json")).is_file()
    assert _core_ok(core, "number-show", {"root": str(root), "id": old_id})["stale"] is False
    assert _core_ok(core, "number-list", {"root": str(root)})["nodes"][0]["stale"] is False
    assert _core_ok(core, "number-eval", {"root": str(root), "slot": "sales", "formula": ratio, "name": "east_share"})["node"]["computed_digest"] == new_cd

    # 换数据重算后三格式直接渲染新值（同 AST 同串）：md/html/docx 都含 92.2%，不含旧 81.3%
    out_after = tmp_path / "out_after"
    rd_after = _render(core, root, out_after, "华东占比：{{num:" + old_id + "}}")
    assert rd_after["computed"][0]["display"] == "92.2%" and rd_after["computed"][0]["value"] == "0.922"
    assert rd_after["computed"][0]["value_digest"] == new_vd and rd_after["computed"][0]["computed_digest"] == new_cd
    md_after = (out_after / "result.md").read_text(encoding="utf-8")
    with zipfile.ZipFile(io.BytesIO((out_after / "result.docx").read_bytes())) as z:
        doc_after = z.read("word/document.xml").decode("utf-8")
    assert "92.2%" in md_after and "92.2%" in doc_after and "81.3%" not in md_after and "81.3%" not in doc_after

    # 旧值 / 旧 trace 仍可读（按 value_digest 或 computed_digest 取旧快照）
    tr_old = _core_ok(core, "number-trace", {"root": str(root), "id": old_id, "value_digest": old_vd})
    _validate("nf-computed-number-trace", tr_old)
    assert tr_old == old_ev["trace"] and tr_old["result"] == {"value": "0.813", "display": "81.3%"}
    tr_old2 = _core_ok(core, "number-trace", {"root": str(root), "id": old_id, "computed_digest": old_cd})
    assert tr_old2 == tr_old
    tr_new = _core_ok(core, "number-trace", {"root": str(root), "id": old_id})
    assert tr_new["result"] == {"value": "0.922", "display": "92.2%"} and tr_new["dataset"]["dataset_id"] == new_ds_id
    assert tr_new["trace_digest"] == new_td
    env = _core_err(core, "number-trace", {"root": str(root), "id": old_id, "value_digest": "0" * 64})
    assert env["error"]["code"] == "NF-CALC-012"

    # 新数据重装配：output_digest 变；旧数据集重装配可复算旧 output_digest
    r2 = _core_ok(core, "dataset-reassemble", {"root": str(root), "slot": "sales", "compare_to_dataset_id": old_ds_id})
    _validate("nf-dataset-reassemble", r2)
    assert r2["ok"] is True and r2["computed"][0]["display"] == "92.2%"
    assert r2["output_digest"] != old_out_digest and r2["same_as_previous"] is False
    assert r2["previous"]["dataset_id"] == old_ds_id and r2["previous"]["output_digest"] == old_out_digest
    r_old = _core_ok(core, "dataset-reassemble", {"root": str(root), "slot": "sales", "dataset_id": old_ds_id})
    _validate("nf-dataset-reassemble", r_old)
    assert r_old["computed"][0]["display"] == "81.3%" and r_old["output_digest"] == old_out_digest
    r_same = _core_ok(core, "dataset-reassemble", {"root": str(root), "slot": "sales"})
    assert r_same["output_digest"] == r2["output_digest"]

    out2 = _core_ok(core, "dataset-output-save", {"root": str(root), "slot": "sales", "confirm": True, "at": AT2, "by": "tester"})
    assert out2["output_digest"] == r2["output_digest"] and out2["output_digest"] != old_out_digest
    o1 = _core_ok(core, "dataset-output-show", {"root": str(root), "output_digest": old_out_digest})
    o2 = _core_ok(core, "dataset-output-show", {"root": str(root), "output_digest": out2["output_digest"]})
    assert o1["found"] is True and o1["output"]["computed"][0]["display"] == "81.3%"
    assert o2["found"] is True and o2["output"]["computed"][0]["display"] == "92.2%"
    assert o1["output"]["dataset"]["dataset_digest"] == old_node["dataset_digest"]
    assert o2["output"]["dataset"]["dataset_digest"] == imp2["dataset_digest"]


def test_s3_swap_rejected_when_computed_number_fails(core, tmp_path) -> None:
    # 槽位有 yoy 节点时，新数据缺上期 → swap preview can_swap=false + NF-CALC-007；apply 拒绝且零写入
    root = _setup_main(core, tmp_path)
    yoy = {"op": "yoy", "metric": agg("sum", "amount"), "time_column": "month", "grain": "year", "offset": 1,
           "precision": P(decimals=1, scale="percent")}
    sv = _save(core, root, yoy, "yoy_year")
    old_id = sv["id"]
    old_dataset_id = json.loads((root / "dataset-slots" / "sales.json").read_text(encoding="utf-8"))["dataset_id"]
    # 新数据只有 2026 年，没有 2025 → 上期缺失
    cs_v3 = (
        "region,month,amount,qty,note\n"
        "east,2026-03-01,105,10,d\n"
        "east,2026-04-01,15,1,h\n"
        "west,2026-03-01,60,6,f\n"
    )
    imp3 = _import(core, root, text=cs_v3, source_name="sales_v3.csv", at=AT2)
    before = _tree(root)
    pv = _core_ok(core, "dataset-swap-preview", {"root": str(root), "slot": "sales", "dataset_id": imp3["id"]})
    assert pv["can_swap"] is False and pv["applied"] is False
    assert any(i["code"] == "NF-CALC-007" for i in pv["issues"]), pv["issues"]
    assert pv["computed"][0]["ok"] is False and pv["computed"][0]["error"]["code"] == "NF-CALC-007"
    assert pv["computed"][0]["result"] is None and pv["computed"][0]["value_digest"] is None
    assert _tree(root) == before, "失败的 swap preview 不得改树"
    env = _core_err(core, "dataset-swap", {"root": str(root), "slot": "sales", "dataset_id": imp3["id"], "confirm": True, "at": AT2})
    assert env["error"]["code"] == "NF-CALC-007"
    assert _tree(root) == before, "失败的 swap 零写入（槽位/节点/记录都不动）"
    slot = json.loads((root / "dataset-slots" / "sales.json").read_text(encoding="utf-8"))
    assert slot["dataset_id"] == old_dataset_id
    node = json.loads((root / "computed-numbers" / (old_id + ".json")).read_text(encoding="utf-8"))
    assert node["computed_digest"] == sv["computed_digest"] and len(node["history"]) == 1


def _render(core_or_cli, root, out_dir, markdown, formats=None, title="V6-23 测试", dataset_id=None, manifest=False, via_cli=False):
    if via_cli:
        args = ["number", "render", str(out_dir / "template.md"), "--root", str(root), "--out", str(out_dir),
                "--title", title, "--confirm"]
        if formats:
            args += ["--formats", ",".join(formats)]
        if dataset_id:
            args += ["--dataset-id", dataset_id]
        if manifest:
            args += ["--manifest"]
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "template.md").write_text(markdown, encoding="utf-8")
        return _cli_ok(*args)
    req = {"root": str(root), "out_dir": str(out_dir), "markdown": markdown, "title": title, "confirm": True}
    if formats is not None:
        req["formats"] = formats
    if dataset_id:
        req["dataset_id"] = dataset_id
    if manifest:
        req["manifest"] = True
    return _core_ok(core_or_cli, "number-render", req)


def test_s3_three_formats_same_ast_same_display_and_manifest(core, tmp_path) -> None:
    import io

    root = _setup_main(core, tmp_path)
    ratio = F_ratio(agg("sum", "amount", {"region": "east"}), agg("sum", "amount"), decimals=1, scale="percent")
    east_sum = F_sum(where={"region": "east"}, decimals=2)
    sv1 = _save(core, root, ratio, "east_share")
    sv2 = _save(core, root, east_sum, "east_sum")
    id1, id2 = sv1["id"], sv2["id"]
    md = "华东占比：{{num:" + id1 + "}}\n合计：{{num:" + id2 + "}} 元（含转义 <b>&\"）\n"
    out = tmp_path / "out"
    rd = _render(core, root, out, md, manifest=True)
    _validate("nf-computed-number-render", rd)
    assert rd["ok"] is True and rd["formats"] == ["md", "html", "docx"]
    assert len(rd["files"]) == 3 and {f["format"] for f in rd["files"]} == {"md", "html", "docx"}
    assert [c["id"] for c in rd["computed"]] == [id1, id2]
    assert [c["display"] for c in rd["computed"]] == ["81.3%", "260.00"]
    assert [c["value"] for c in rd["computed"]] == ["0.813", "260"]
    assert rd["computed"][0]["value_digest"] == sv1["value_digest"] and rd["computed"][0]["formula_digest"] == sv1["formula_digest"]
    assert rd["computed"][0]["computed_digest"] == sv1["computed_digest"] and rd["computed"][1]["value_digest"] == sv2["value_digest"]
    assert len(rd["ast_digest"]) == 64
    # 文件存在、sha256/bytes 与清单一致
    for f in rd["files"]:
        b = (out / f["name"]).read_bytes()
        assert hashlib.sha256(b).hexdigest() == f["sha256"] and len(b) == f["bytes"]
    assert rd["manifest_path"] == str(out / "manifest.json").replace("\\", "/")
    disk_manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert disk_manifest == rd

    md_txt = (out / "result.md").read_text(encoding="utf-8")
    html_txt = (out / "result.html").read_text(encoding="utf-8")
    with zipfile.ZipFile(io.BytesIO((out / "result.docx").read_bytes())) as z:
        doc_xml = z.read("word/document.xml").decode("utf-8")
    # md 原文
    assert "华东占比：81.3%" in md_txt and "合计：260.00 元（含转义 <b>&\"）" in md_txt
    # html：可见文本同串 + span 带 data-* 摘要；文本转义
    assert ">81.3%</span>" in html_txt and ">260.00</span>" in html_txt
    assert 'class="nf-computed-number"' in html_txt and 'data-recomputable="true"' in html_txt
    assert "data-node-id=\"" + id1 + "\"" in html_txt and 'data-value="0.813"' in html_txt
    assert 'data-value-digest="' + sv1["value_digest"] + '"' in html_txt
    assert 'data-formula-digest="' + sv1["formula_digest"] + '"' in html_txt
    assert "&lt;b&gt;&amp;&quot;" in html_txt
    import html as _html
    visible = _html.unescape(re.sub(r"<[^>]+>", "", html_txt))
    assert "华东占比：81.3%" in visible and "合计：260.00 元（含转义 <b>&\"）" in visible
    # docx：word/document.xml 文本含同一显示串（与 md/html 同串）
    assert "81.3%" in doc_xml and "260.00" in doc_xml and "华东占比" in doc_xml
    for disp in ("81.3%", "260.00"):
        assert disp in md_txt and disp in visible and disp in doc_xml

    # 再渲染（无数据变化）→ ast_digest 与文件 sha 完全一致（确定性）
    out_b = tmp_path / "out_b"
    rd_b = _render(core, root, out_b, md)
    assert rd_b["ast_digest"] == rd["ast_digest"]
    assert {f["name"]: f["sha256"] for f in rd_b["files"]} == {f["name"]: f["sha256"] for f in rd["files"]}
    # formats 子集只写请求的格式
    out_c = tmp_path / "out_c"
    rd_c = _render(core, root, out_c, md, formats=["md", "html"])
    assert rd_c["formats"] == ["md", "html"] and sorted(f["name"] for f in rd_c["files"]) == ["result.html", "result.md"]
    assert not (out_c / "result.docx").exists()

    # 未确认 → NF-CALC-011，不创建输出目录
    out_d = tmp_path / "never"
    env = _core_err(core, "number-render", {"root": str(root), "out_dir": str(out_d), "markdown": md})
    assert env["error"]["code"] == "NF-CALC-011" and not out_d.exists()
    tree_before = _tree(root)
    # 非法模板：未知节点 / 非法 id / 未闭合 / 无占位符 → NF-CALC-014（零写入）
    env = _core_err(core, "number-render", {"root": str(root), "out_dir": str(out_d), "markdown": "占比：{{num:num_0000000000000000}}", "confirm": True})
    assert env["error"]["code"] in ("NF-CALC-012", "NF-CALC-014") and not out_d.exists()
    for bad_md in (
        "占比：{{num:BAD}}",
        "占比：{{num:" + id1,
        "没有占位符",
    ):
        env = _core_err(core, "number-render", {"root": str(root), "out_dir": str(out_d), "markdown": bad_md, "confirm": True})
        assert env["error"]["code"] == "NF-CALC-014", (bad_md, env["error"])
        assert not out_d.exists()
    assert _tree(root) == tree_before

    # 换版：槽位指向新数据但节点未重算（绕过 swap 的旧节点）→ render 不带 dataset_id 必须拒绝 stale，不渲染旧值
    imp2 = _import(core, root, text=MAIN_V2_CSV, source_name="sales_v2.csv", at=AT2)
    slot_p = root / "dataset-slots" / "sales.json"
    slot = json.loads(slot_p.read_text(encoding="utf-8"))
    slot["dataset_id"] = imp2["id"]; slot["dataset_digest"] = imp2["dataset_digest"]
    slot["rows_digest"] = imp2["rows_digest"]; slot["schema_digest"] = imp2["schema_digest"]
    slot_p.write_text(json.dumps(slot, ensure_ascii=False), encoding="utf-8")
    env = _core_err(core, "number-render", {"root": str(root), "out_dir": str(out_d), "markdown": md, "confirm": True})
    assert env["error"]["code"] == "NF-CALC-009" and not out_d.exists()
    # 带 dataset_id 重新求值（不落盘节点）→ 新值 92.2%，三格式同新串；节点文件仍为旧值
    out_e = tmp_path / "out_e"
    rd_e = _render(core, root, out_e, md, dataset_id=imp2["id"])
    assert rd_e["computed"][0]["display"] == "92.2%" and rd_e["computed"][0]["value"] == "0.922"
    md_e = (out_e / "result.md").read_text(encoding="utf-8")
    html_e = (out_e / "result.html").read_text(encoding="utf-8")
    with zipfile.ZipFile(io.BytesIO((out_e / "result.docx").read_bytes())) as z:
        doc_e = z.read("word/document.xml").decode("utf-8")
    assert "92.2%" in md_e and "92.2%" in re.sub(r"<[^>]+>", "", html_e) and "92.2%" in doc_e
    assert "81.3%" not in md_e and "81.3%" not in doc_e
    node_now = json.loads((root / "computed-numbers" / (id1 + ".json")).read_text(encoding="utf-8"))
    assert node_now["result"]["display"] == "81.3%"  # 渲染不落盘节点


def test_s3_render_cross_contract_and_trace_tamper_are_rejected(core, tmp_path) -> None:
    root = _setup_main(core, tmp_path)
    ratio = F_ratio(agg("sum", "amount", {"region": "east"}), agg("sum", "amount"), decimals=1, scale="percent")
    sv = _save(core, root, ratio, "east_share")
    # 同 root 注册另一契约并导入（列不同 → 不同 contract_digest）
    cols2 = [{"name": "k", "type": "string", "required": True}, {"name": "v", "type": "integer", "required": True}]
    _register(core, root, _contract("other_contract", cols2, [], "别的表"))
    imp_other = _import(core, root, text="k,v\na,1\n", contract_id="other_contract", slot="other", source_name="other.csv")
    out = tmp_path / "out"
    md = "占比 {{num:" + sv["id"] + "}}"
    env = _core_err(core, "number-render", {"root": str(root), "out_dir": str(out), "markdown": md,
                                            "dataset_id": imp_other["id"], "confirm": True})
    assert env["error"]["code"] == "NF-CALC-016" and not out.exists()

    # trace 快照被改 → trace_digest 复算不符 → NF-CALC-012（不可变证据）
    tr_path = root / "computed-number-traces" / (sv["id"] + "-" + sv["computed_digest"] + ".json")
    tr = json.loads(tr_path.read_text(encoding="utf-8"))
    tr["result"]["display"] = "99.9%"
    tr_path.write_text(json.dumps(tr, ensure_ascii=False), encoding="utf-8")
    env = _core_err(core, "number-trace", {"root": str(root), "id": sv["id"]})
    assert env["error"]["code"] == "NF-CALC-012"

    # 节点不存在 / id 非法 → NF-CALC-012
    shown_missing = _core_ok(core, "number-show", {"root": str(root), "id": "num_0000000000000000"})
    assert shown_missing["found"] is False
    env = _core_err(core, "number-show", {"root": str(root), "id": "BAD"})
    assert env["error"]["code"] == "NF-CALC-012"
    env = _core_err(core, "number-trace", {"root": str(root), "id": "num_0000000000000000"})
    assert env["error"]["code"] == "NF-CALC-012"


# ------------------------------------------------------------------ S4: CLI == core, consent, read-only


def test_s4_cli_equals_core_digests_consent_and_read_only(core, tmp_path) -> None:
    root = _setup_main(core, tmp_path)
    ratio = F_ratio(agg("sum", "amount", {"region": "east"}), agg("sum", "amount"), decimals=1, scale="percent")
    ff = tmp_path / "formula.json"
    ff.write_text(json.dumps(ratio, ensure_ascii=False), encoding="utf-8")

    # validate: CLI == core（结构 only 与带 root/slot 求值两种）
    core_v0 = _core_ok(core, "number-validate", {"formula": ratio, "name": "east_share"})
    cli_v0 = _cli_ok("number", "validate", str(ff), "--json")
    assert cli_v0 == core_v0
    core_v = _core_ok(core, "number-validate", {"root": str(root), "slot": "sales", "formula": ratio, "name": "east_share"})
    cli_v = _cli_ok("number", "validate", str(ff), "--root", str(root), "--slot", "sales", "--name", "east_share")
    assert cli_v == core_v and cli_v["valid"] is True and cli_v["evaluated"] is True

    # eval: CLI == core 同一 result/value_digest/formula_digest/computed_digest/trace
    before = _tree(root)
    core_e = _core_ok(core, "number-eval", {"root": str(root), "slot": "sales", "formula": ratio, "name": "east_share"})
    cli_e = _cli_ok("number", "eval", str(ff), "--root", str(root), "--slot", "sales", "--name", "east_share")
    assert cli_e == core_e
    assert _tree(root) == before, "eval/validate 只读（CLI 后树逐字节不变）"
    nid = cli_e["node"]["id"]
    assert cli_e["node"]["result"] == {"value": "0.813", "display": "81.3%"}

    # save 缺 --confirm → NF-CALC-011，零写入
    env = _cli_err("number", "save", str(ff), "--root", str(root), "--slot", "sales", "--name", "east_share")
    assert env["error"]["code"] == "NF-CALC-011" and env["exit"] == 2
    assert _tree(root) == before
    # 写 op 的 core 面：confirm 缺失 → NF-CALC-011 exit 2 零写入
    env = _core_err(core, "number-save", {"root": str(root), "slot": "sales", "formula": ratio, "name": "east_share"}, code="NF-CALC-011")
    assert _tree(root) == before

    # CLI save == core 语义（同 id/value_digest/formula_digest/computed_digest/result）
    cli_s = _cli_ok("number", "save", str(ff), "--root", str(root), "--slot", "sales", "--name", "east_share",
                    "--confirm", "--at", AT, "--by", "tester")
    _validate("nf-computed-number-operation", cli_s)
    assert cli_s["already"] is False and cli_s["id"] == nid and cli_s["value_digest"] == core_e["node"]["value_digest"]
    assert cli_s["formula_digest"] == core_e["node"]["formula_digest"] and cli_s["computed_digest"] == core_e["node"]["computed_digest"]
    assert cli_s["result"] == core_e["node"]["result"]
    assert _cli_ok("number", "save", str(ff), "--root", str(root), "--slot", "sales", "--name", "east_share", "--confirm")["already"] is True

    # show / list / trace: CLI == core
    core_show = _core_ok(core, "number-show", {"root": str(root), "id": nid})
    assert _cli_ok("number", "show", nid, "--root", str(root)) == core_show
    core_list = _core_ok(core, "number-list", {"root": str(root)})
    assert _cli_ok("number", "list", "--root", str(root)) == core_list
    core_tr = _core_ok(core, "number-trace", {"root": str(root), "id": nid})
    assert _cli_ok("number", "trace", nid, "--root", str(root)) == core_tr
    assert core_tr["trace_digest"] == core_e["trace"]["trace_digest"]
    assert _cli_ok("number", "trace", nid, "--root", str(root), "--value-digest", core_e["node"]["value_digest"]) == core_tr

    # render: CLI == core（manifest computed/ast_digest/files sha 一致）；缺确认 → 011 不写
    md = "华东占比：{{num:" + nid + "}}"
    tpl = tmp_path / "template.md"
    tpl.write_text(md, encoding="utf-8")
    out_core = tmp_path / "out_core"
    out_cli = tmp_path / "out_cli"
    core_r = _render(core, root, out_core, md, manifest=True)
    _validate("nf-computed-number-render", core_r)
    cli_r = _cli_ok("number", "render", str(tpl), "--root", str(root), "--out", str(out_cli),
                    "--formats", "md,html,docx", "--title", "V6-23 测试", "--confirm", "--manifest")
    _validate("nf-computed-number-render", cli_r)
    assert cli_r["ast_digest"] == core_r["ast_digest"]
    assert cli_r["computed"] == core_r["computed"]
    assert {f["name"]: f["sha256"] for f in cli_r["files"]} == {f["name"]: f["sha256"] for f in core_r["files"]}
    assert (out_cli / "result.md").read_bytes() == (out_core / "result.md").read_bytes()
    assert (out_cli / "result.docx").read_bytes() == (out_core / "result.docx").read_bytes()
    out_bad = tmp_path / "out_bad"
    env = _cli_err("number", "render", str(tpl), "--root", str(root), "--out", str(out_bad))
    assert env["error"]["code"] == "NF-CALC-011" and env["exit"] == 2 and not out_bad.exists()

    # 只读 CLI 之后树仍逐字节一致
    before2 = _tree(root)
    _cli_ok("number", "eval", str(ff), "--root", str(root), "--slot", "sales", "--name", "east_share")
    _cli_ok("number", "validate", str(ff), "--root", str(root), "--slot", "sales", "--name", "east_share")
    _cli_ok("number", "show", nid, "--root", str(root))
    _cli_ok("number", "list", "--root", str(root))
    _cli_ok("number", "trace", nid, "--root", str(root))
    assert _tree(root) == before2


# ------------------------------------------------------------------ S5: perf / safety / regression of error matrix


def test_s5_perf_10k_and_reassemble_100_nodes(core, tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    n = 10000
    lines = ["id,region,month,amount,qty\n"]
    for i in range(n):
        y = 2020 + i % 6
        m = 1 + i % 12
        d = 1 + i % 28
        lines.append(f"{i},r{i % 50},{y:04d}-{m:02d}-{d:02d},{i * 1.5:.1f},{i % 1000}\n")
    big_csv = "".join(lines)
    contract = {
        "schema": "nf-dataset-contract/1", "id": "big_contract", "title": "大表", "version": "1.0.0",
        "columns": [
            {"name": "id", "type": "integer", "required": True},
            {"name": "region", "type": "string", "required": True},
            {"name": "month", "type": "date", "required": True},
            {"name": "amount", "type": "number", "required": True},
            {"name": "qty", "type": "integer", "required": True},
        ],
        "primary_key": ["id"],
    }
    _register(core, root, contract)
    _import(core, root, text=big_csv, contract_id="big_contract", slot="big", source_name="big.csv")
    p = {"decimals": 2, "scale": "decimal", "rounding": "half_up", "grouping": False}
    forms = {
        "sum": {"op": "sum", "column": "amount", "where": {"region": "r1"}, "precision": p},
        "count": {"op": "count", "where": {"region": "r1"}, "precision": p},
        "avg": {"op": "avg", "column": "amount", "precision": p},
        "ratio": {"op": "ratio", "numerator": {"op": "sum", "column": "amount", "where": {"region": "r1"}},
                  "denominator": {"op": "sum", "column": "amount"}, "precision": {"decimals": 1, "scale": "percent", "rounding": "half_up", "grouping": False}},
        "yoy": {"op": "yoy", "metric": {"op": "sum", "column": "amount"}, "time_column": "month", "grain": "year", "offset": 1,
                "precision": {"decimals": 1, "scale": "percent", "rounding": "half_up", "grouping": False}},
    }
    perf_results = []
    last_out = {}
    for name, formula in forms.items():
        def _eval_round(formula=formula, name=name):
            inner = []
            for _ in range(3):
                t0 = time.perf_counter()
                out = _core_ok(core, "number-eval", {"root": str(root), "slot": "big", "formula": formula, "name": "n_" + name})
                inner.append(time.perf_counter() - t0)
            assert out["node"]["recomputable"] is True
            last_out["r"] = out
            return inner
        budget = 0.1 if name in ("sum", "count", "avg") else 0.2
        perf_results += perf_gate.measure(_eval_round, [
            {"id": f"v6_23.number_eval.{name}.max", "budget_ms": budget * 1000.0, "metric": "max"},
        ], unit="s")
    # digest 复算预算（进程内 Python hashlib 同口径，仅作为 value/formula digest 成本观察）
    tr = last_out["r"]["trace"]
    body = {k: v for k, v in tr.items() if k != "trace_digest"}

    def _digest_round():
        inner = []
        for _ in range(50):
            t0 = time.perf_counter()
            _sha(body)
            inner.append(time.perf_counter() - t0)
        return inner

    perf_results += perf_gate.measure(_digest_round, [
        {"id": "v6_23.digest_sha.avg", "budget_ms": 20.0, "metric": "mean"},
    ], unit="s")

    # 100 个数字：保存（写 op 有 verify 成本）后 reassemble 重算 <= 1s
    for i in range(100):
        f = {"op": "sum", "column": "amount", "where": {"region": f"r{i % 50}"}, "precision": p}
        _save(core, root, f, f"n{i}", slot="big")
    reassembled = {}

    def _reassemble_round():
        t0 = time.perf_counter()
        out = _core_ok(core, "dataset-reassemble", {"root": str(root), "slot": "big"})
        elapsed = time.perf_counter() - t0
        reassembled["r"] = out
        return [elapsed]

    perf_results += perf_gate.measure(_reassemble_round, [
        {"id": "v6_23.reassemble_100.sum", "budget_ms": 1000.0, "metric": "sum"},
    ], unit="s", max_rounds=1)
    rr = reassembled["r"]
    _validate("nf-dataset-reassemble", rr)
    assert rr["ok"] is True and len(rr["computed"]) == 100
    assert all(c["ok"] for c in rr["computed"])
    for res in perf_results:
        print(f"PERF V6-23: {res.check_id} {res.metric}={res.measured_ms:.3f}ms budget={res.budget_ms:.0f}ms baseline={res.baseline_ms}ms ratio={res.ratio}")
    perf_gate.enforce(perf_results)


def test_s5_error_and_tamper_matrix_no_fake_zero(core, tmp_path) -> None:
    root = _setup_main(core, tmp_path)
    # 数据集被篡改 → verify 不过 → 求值拒绝（NF-CALC-009，不拿坏数据算数）
    ds_path = next((root / "datasets").glob("ds_*.json"))
    ds = json.loads(ds_path.read_text(encoding="utf-8"))
    orig = ds_path.read_bytes()
    ds["rows"][0]["amount"] = 999999   # 改一行但 digest 未变
    ds_path.write_text(json.dumps(ds, ensure_ascii=False), encoding="utf-8")
    env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": F_sum(), "name": "tampered"})
    assert env["error"]["code"] == "NF-CALC-009"
    ds_path.write_bytes(orig)
    assert _core_ok(core, "number-eval", {"root": str(root), "slot": "sales", "formula": F_sum(), "name": "ok"})["node"]["result"]["value"] == "320"

    # 数据集不存在 / 槽位无数据集 → NF-CALC-009
    env = _core_err(core, "number-eval", {"root": str(root), "dataset_id": "ds_0000000000000000", "formula": F_sum(), "name": "x"})
    assert env["error"]["code"] == "NF-CALC-009"
    env = _core_err(core, "number-eval", {"root": str(root), "slot": "nope", "formula": F_sum(), "name": "x"})
    assert env["error"]["code"] == "NF-CALC-009"

    # 全部错误路径带 path/fix，且空集/除0 不产出 result
    cases = [
        (F_sum(where={"region": "nowhere"}), "NF-CALC-005"),
        (F_ratio(agg("sum", "amount", {"region": "north"}), agg("sum", "amount", {"region": "north"})), "NF-CALC-006"),
        ({"op": "sum", "column": "note", "precision": P()}, "NF-CALC-003"),
        ({"op": "sum", "column": "nope", "precision": P()}, "NF-CALC-002"),
    ]
    for f, code in cases:
        env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": f, "name": "err"})
        assert env["error"]["code"] == code and env["error"].get("path") and env["error"].get("fix")
        assert env.get("result") is None or env["result"].get("node") is None

    # 注入型公式全部被 schema 拒绝（不执行字符串/脚本）
    for bad in (
        {"op": "sum", "column": "amount", "precision": P(), "eval": "process.mainModule.require('child_process')"},
        {"op": "eval", "expression": "1+1", "precision": P()},
        {"op": "sum", "column": "amount; DROP TABLE", "precision": P()},
        {"op": "sum", "column": "amount", "where": {"region": "east' OR '1'='1"}, "precision": P()},
        {"op": 'eval("x")', "precision": P()},
    ):
        env = _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": bad, "name": "inject"})
        assert env["error"]["code"] in ("NF-CALC-001", "NF-CALC-002", "NF-CALC-004", "NF-CALC-005"), (bad, env["error"])
    assert not (tmp_path / "pwned").exists()

    # 读 op 对树逐字节无副作用；写缺确认也无副作用
    before = _tree(root)
    _core_ok(core, "number-eval", {"root": str(root), "slot": "sales", "formula": F_sum(), "name": "ro"})
    _core_ok(core, "number-validate", {"root": str(root), "slot": "sales", "formula": F_sum(), "name": "ro"})
    _core_ok(core, "number-list", {"root": str(root)})
    env = _core_err(core, "number-save", {"root": str(root), "slot": "sales", "formula": F_sum(), "name": "ro"}, code="NF-CALC-011")
    assert _tree(root) == before
