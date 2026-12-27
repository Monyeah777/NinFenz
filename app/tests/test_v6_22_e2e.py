"""V6-22 数据槽位（Dataset Slot）E2E：真实 nf-app-core + nf_app CLI。

覆盖 S1 契约/CSV/JSON 解析/错误定位到列/行/field；S2 import/show/list/verify/槽位/清单/order-view；
S3 正文/表格/图表绑定 + 同 schema 换数据重装配 + 异 schema/行键拒绝 + 旧数据/旧产物可追 + stale；
S4 CLI==core 同 digest + write consent/capability（registry 静态在 contract 测试） + 三面同 digest；
S5 性能预算、坏 CSV/重复列/缺列/坏类型/坏 digest/路径/超大/公式安全矩阵。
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
    assert env["ok"] is True and env["exit"] == 0, (op, env.get("error"), str(env.get("result"))[:600])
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


COLUMNS = [
    {"name": "region", "type": "string", "required": True, "min_length": 2, "pattern": "^[a-z]+$"},
    {"name": "month", "type": "date", "required": True},
    {"name": "amount", "type": "number", "required": True, "minimum": 0},
    {"name": "qty", "type": "integer", "required": True, "minimum": 1},
    {"name": "active", "type": "boolean"},
    {"name": "category", "type": "enum", "enum": ["east", "west"]},
    {"name": "note", "type": "string", "unique": True, "max_length": 40},
]

VALID_CSV = (
    "\ufeffregion,month,amount,qty,active,category,note\r\n"
    'east,2026-01-01,10.5,2,true,east,"hello, ""world"""\r\n'
    'west,2026-02-01,20,3,false,west,"multi\nline"\r\n'
)
VALID_ROWS = [
    {"region": "east", "month": "2026-01-01", "amount": 10.5, "qty": 2, "active": True, "category": "east", "note": 'hello, "world"'},
    {"region": "west", "month": "2026-02-01", "amount": 20, "qty": 3, "active": False, "category": "west", "note": "multi\nline"},
]
CSV2 = (
    "region,month,amount,qty,active,category,note\n"
    "east,2026-01-01,99.5,5,true,east,new-east\n"
    "west,2026-02-01,30,4,false,west,new-west\n"
)


def _contract(cid: str = "sales_contract", version: str = "1.0.0", columns=None, pk=None) -> dict:
    c = {
        "schema": "nf-dataset-contract/1", "id": cid, "title": "销售明细", "version": version,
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


def _import(core: Path, root: Path, text: str = VALID_CSV, contract_id: str = "sales_contract",
            slot: str = "sales", source_name: str = "sales.csv", fmt: str = "csv", **kw) -> dict:
    req = {"root": str(root), "contract_id": contract_id, "text": text, "format": fmt,
           "source_name": source_name, "slot": slot, "confirm": True, "at": AT, "by": "tester"}
    req.update(kw)
    return _core_ok(core, "dataset-import", req)


def _setup_root(core: Path, tmp_path: Path) -> Path:
    root = tmp_path / "root"
    root.mkdir()
    _register(core, root)
    return root


# ------------------------------------------------------------------ S1: contract + CSV/JSON


def test_s1_contract_validate_digest_and_matrix(core) -> None:
    c = _contract()
    chk = _core_ok(core, "dataset-contract-validate", {"contract": c})
    _validate("nf-dataset-contract-check", chk)
    assert chk["valid"] is True and chk["issues"] == []
    assert chk["contract_id"] == "sales_contract" and chk["contract_version"] == "1.0.0"
    assert len(chk["contract_digest"]) == 64 and len(chk["schema_digest"]) == 64
    norm = chk["normalized"]
    _validate("nf-dataset-contract", norm)
    assert norm["contract_digest"] == chk["contract_digest"]
    c2 = {k: c[k] for k in reversed(list(c.keys()))}
    chk2 = _core_ok(core, "dataset-contract-validate", {"contract": c2})
    assert chk2["contract_digest"] == chk["contract_digest"] and chk2["schema_digest"] == chk["schema_digest"]
    c3 = copy.deepcopy(c)
    c3["columns"][2]["minimum"] = 1
    chk3 = _core_ok(core, "dataset-contract-validate", {"contract": c3})
    assert chk3["valid"] and chk3["contract_digest"] != chk["contract_digest"] and chk3["schema_digest"] != chk["schema_digest"]
    c4 = copy.deepcopy(norm)
    chk4 = _core_ok(core, "dataset-contract-validate", {"contract": c4})
    assert chk4["valid"] and chk4["contract_digest"] == chk["contract_digest"]

    def dup_col(b):
        b["columns"][1]["name"] = "region"

    def min_on_string(b):
        b["columns"][0]["minimum"] = 1

    def enum_empty(b):
        b["columns"].append({"name": "kind", "type": "enum", "enum": []})

    def enum_on_string(b):
        b["columns"][0]["enum"] = ["east"]

    def bad_pattern(b):
        b["columns"][0]["pattern"] = "("

    def pk_missing(b):
        b["primary_key"] = ["region", "nope"]

    def pk_dup(b):
        b["primary_key"] = ["region", "region"]

    def digest_mismatch(b):
        b["contract_digest"] = "0" * 64

    cases = [
        ("dup-col", dup_col, "NF-DS-119", "columns[1].name"),
        ("empty-name", lambda b: b["columns"][0].__setitem__("name", ""), "NF-DS-119", "columns[0].name"),
        ("empty-columns", lambda b: b.__setitem__("columns", []), "NF-DS-119", "$.columns"),
        ("bad-type", lambda b: b["columns"][0].__setitem__("type", "blob"), "NF-DS-119", "columns[0].type"),
        ("required-non-bool", lambda b: b["columns"][0].__setitem__("required", "yes"), "NF-DS-119", "columns[0].required"),
        ("min-on-string", min_on_string, "NF-DS-119", "columns[0].minimum"),
        ("min-gt-max", lambda b: b["columns"][2].update({"minimum": 5, "maximum": 1}), "NF-DS-119", "columns[2].minimum"),
        ("enum-empty", enum_empty, "NF-DS-119", "columns[7].enum"),
        ("enum-on-string", enum_on_string, "NF-DS-119", "columns[0].enum"),
        ("bad-pattern", bad_pattern, "NF-DS-028", "columns[0].pattern"),
        ("pk-missing", pk_missing, "NF-DS-119", "primary_key[1]"),
        ("pk-dup", pk_dup, "NF-DS-119", "primary_key[1]"),
        ("bad-version", lambda b: b.__setitem__("version", "1.0"), "NF-DS-119", "$.version"),
        ("bad-id", lambda b: b.__setitem__("id", "Sales Contract"), "NF-DS-004", "$.id"),
        ("digest-mismatch", digest_mismatch, "NF-DS-005", "$.contract_digest"),
        ("unknown-top", lambda b: b.__setitem__("extra", 1), "NF-DS-119", "$.extra"),
        ("unknown-col", lambda b: b["columns"][0].__setitem__("zzz", 1), "NF-DS-119", "columns[0].zzz"),
        ("missing-enum", lambda b: b["columns"].append({"name": "kind", "type": "enum"}), "NF-DS-119", "columns[7].enum"),
    ]
    for name, mutate, code, path_sub in cases:
        bad = _contract()
        mutate(bad)
        chk = _core_ok(core, "dataset-contract-validate", {"contract": bad})
        assert chk["valid"] is False, name
        _validate("nf-dataset-contract-check", chk)
        hit = [i for i in chk["issues"] if i["code"] == code and path_sub in i["path"]]
        assert hit, (name, code, path_sub, [(i["code"], i["path"]) for i in chk["issues"]])
        assert all(i["message"] and i["fix"] and i["severity"] == "error" for i in chk["issues"]), name


def test_s1_csv_and_json_parsing_types_and_digests(core, tmp_path) -> None:
    root = _setup_root(core, tmp_path)
    chk = _core_ok(core, "dataset-validate", {
        "root": str(root), "contract_id": "sales_contract", "text": VALID_CSV, "format": "csv",
        "source_name": "sales.csv", "slot": "sales",
    })
    _validate("nf-dataset-check", chk)
    assert chk["valid"] is True and chk["issues"] == [] and chk["row_count"] == 2
    assert chk["formula_risk_count"] == 0 and chk["warnings"] == []
    assert len(chk["rows_digest"]) == 64 and len(chk["dataset_digest"]) == 64
    assert len(chk["id"]) == 19 and chk["id"].startswith("ds_")
    jchk = _core_ok(core, "dataset-validate", {
        "root": str(root), "contract_id": "sales_contract", "text": json.dumps(VALID_ROWS, ensure_ascii=False),
        "format": "json", "source_name": "sales.json", "slot": "sales",
    })
    assert jchk["valid"] is True and jchk["issues"] == [] and jchk["row_count"] == 2
    assert jchk["rows_digest"] == chk["rows_digest"]
    assert jchk["dataset_digest"] != chk["dataset_digest"]
    ochk = _core_ok(core, "dataset-validate", {
        "root": str(root), "contract_id": "sales_contract",
        "text": json.dumps({"columns": [c["name"] for c in COLUMNS], "rows": VALID_ROWS}, ensure_ascii=False),
        "format": "json", "source_name": "sales_obj.json", "slot": "sales",
    })
    assert ochk["valid"] is True and ochk["rows_digest"] == chk["rows_digest"]
    csv_formula = (
        "region,month,amount,qty,active,category,note\n"
        "east,2026-01-01,0,2,true,east,=1+1\n"
        "west,2026-02-01,5,3,false,west,@SUM(A1:A2)\n"
    )
    fchk = _core_ok(core, "dataset-validate", {
        "root": str(root), "contract_id": "sales_contract", "text": csv_formula, "format": "csv",
        "source_name": "formula.csv", "slot": "sales",
    })
    assert fchk["valid"] is True and fchk["issues"] == []
    assert fchk["formula_risk_count"] >= 2 and fchk["formula_safe"] is True
    assert any(w["code"] == "NF-DS-121" and w["severity"] == "warn" for w in fchk["warnings"])
    assert all("不执行" in w["message"] for w in fchk["warnings"] if w["code"] == "NF-DS-121")


def test_s1_bad_data_matrix_localizes_to_column_row_field(core, tmp_path) -> None:
    root = _setup_root(core, tmp_path)

    def csv_with(rows: list[str], header: str | None = None) -> str:
        h = header or "region,month,amount,qty,active,category,note"
        return h + "\n" + "\n".join(rows) + "\n"

    good = "east,2026-01-01,10.5,2,true,east,n1"
    good2 = "west,2026-02-01,20,3,false,west,n2"
    cases = [
        ("dup-header", csv_with([good, good2], "region,region,month,amount,qty,active,category,note"), "csv", "NF-DS-103", "columns[1]", "region", None),
        ("missing-column", csv_with(["east,2026-01-01,10.5,true,east,n1", "west,2026-02-01,20,false,west,n2"], "region,month,amount,active,category,note"), "csv", "NF-DS-101", "columns.qty", "qty", None),
        ("unknown-column", csv_with([good + ",x", good2 + ",y"], "region,month,amount,qty,active,category,note,extra"), "csv", "NF-DS-102", "columns.extra", "extra", None),
        ("required-empty", csv_with(["east,2026-01-01,,2,true,east,n1", good2]), "csv", "NF-DS-104", "rows[0].amount", "amount", 1),
        ("type-amount", csv_with(["east,2026-01-01,abc,2,true,east,n1", good2]), "csv", "NF-DS-105", "rows[0].amount", "amount", 1),
        ("type-integer-no-float", csv_with(["east,2026-01-01,10.5,2.5,true,east,n1", good2]), "csv", "NF-DS-105", "rows[0].qty", "qty", 1),
        ("type-boolean", csv_with(["east,2026-01-01,10.5,2,yes,east,n1", good2]), "csv", "NF-DS-105", "rows[0].active", "active", 1),
        ("type-date", csv_with(["east,2026-13-01,10.5,2,true,east,n1", good2]), "csv", "NF-DS-105", "rows[0].month", "month", 1),
        ("enum-invalid", csv_with(["east,2026-01-01,10.5,2,true,north,n1", good2]), "csv", "NF-DS-106", "rows[0].category", "category", 1),
        ("minimum", csv_with(["east,2026-01-01,-1,2,true,east,n1", good2]), "csv", "NF-DS-107", "rows[0].amount", "amount", 1),
        ("integer-minimum", csv_with(["east,2026-01-01,10.5,0,true,east,n1", good2]), "csv", "NF-DS-107", "rows[0].qty", "qty", 1),
        ("min-length", csv_with(["e,2026-01-01,10.5,2,true,east,n1", good2]), "csv", "NF-DS-108", "rows[0].region", "region", 1),
        ("max-length", csv_with(["east,2026-01-01,10.5,2,true,east," + "x" * 41, good2]), "csv", "NF-DS-108", "rows[0].note", "note", 1),
        ("pattern", csv_with(["E1,2026-01-01,10.5,2,true,east,n1", good2]), "csv", "NF-DS-109", "rows[0].region", "region", 1),
        ("unique", csv_with([good, "west,2026-02-01,20,3,false,west,n1"]), "csv", "NF-DS-110", "rows[1].note", "note", 2),
        ("pk-duplicate", csv_with([good, "east,2026-01-01,20,3,false,west,n2"]), "csv", "NF-DS-111", "rows[1]", None, 2),
        ("pk-null", csv_with(["east,,10.5,2,true,east,n1", good2]), "csv", "NF-DS-111", "rows[0]", None, 1),
    ]
    for name, text, fmt, code, path, column, row in cases:
        chk = _core_ok(core, "dataset-validate", {
            "root": str(root), "contract_id": "sales_contract", "text": text, "format": fmt,
            "source_name": "bad.csv", "slot": "sales",
        })
        assert chk["valid"] is False, (name, chk["issues"][:3])
        _validate("nf-dataset-check", chk)
        hit = [i for i in chk["issues"] if i["code"] == code and i["path"] == path]
        assert hit, (name, code, path, [(i["code"], i["path"]) for i in chk["issues"][:8]])
        i0 = hit[0]
        if column is not None:
            assert i0["column"] == column, (name, i0)
        if row is not None:
            assert i0["row"] == row, (name, i0)
        assert i0["message"] and i0["fix"] and i0["severity"] == "error", name
        assert chk["dataset_digest"] is None and chk["id"] is None, name

    unclosed = 'region,month,amount,qty,active,category,note\n"east,2026-01-01,10.5,2,true,east,n1\n'
    env = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": unclosed, "format": "csv", "source_name": "u.csv"})
    assert env["valid"] is False and any(i["code"] == "NF-DS-112" for i in env["issues"])
    wrong = "region,month,amount,qty,active,category,note\neast,2026-01-01,10.5\n"
    env = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": wrong, "format": "csv", "source_name": "w.csv"})
    hit = [i for i in env["issues"] if i["code"] == "NF-DS-112" and i["path"] == "rows[0]"]
    assert hit and hit[0]["row"] == 1 and hit[0]["line"] == 2

    bad_rows = copy.deepcopy(VALID_ROWS)
    bad_rows[0]["zzz"] = 1
    chk = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": json.dumps(bad_rows), "format": "json", "source_name": "b.json"})
    hit = [i for i in chk["issues"] if i["code"] == "NF-DS-102" and i["path"] == "rows[0].zzz"]
    assert chk["valid"] is False and hit and hit[0]["column"] == "zzz" and hit[0]["row"] == 1
    bad_rows = copy.deepcopy(VALID_ROWS)
    del bad_rows[0]["qty"]
    chk = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": json.dumps(bad_rows), "format": "json", "source_name": "b.json"})
    assert any(i["code"] == "NF-DS-104" and i["path"] == "rows[0].qty" for i in chk["issues"])
    bad_rows = copy.deepcopy(VALID_ROWS)
    bad_rows[0]["qty"] = "5"
    chk = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": json.dumps(bad_rows), "format": "json", "source_name": "b.json"})
    assert any(i["code"] == "NF-DS-105" and i["path"] == "rows[0].qty" for i in chk["issues"])
    bad_rows = copy.deepcopy(VALID_ROWS)
    bad_rows[0]["qty"] = 5.0
    chk = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": json.dumps(bad_rows), "format": "json", "source_name": "b.json"})
    assert any(i["code"] == "NF-DS-105" and i["path"] == "rows[0].qty" for i in chk["issues"])
    bad_rows = copy.deepcopy(VALID_ROWS)
    bad_rows[0]["region"] = ""
    chk = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": json.dumps(bad_rows), "format": "json", "source_name": "b.json"})
    assert any(i["code"] == "NF-DS-104" and i["path"] == "rows[0].region" for i in chk["issues"])
    chk = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": '[{"region":"east"}]', "format": "json", "source_name": "b.json"})
    assert any(i["code"] == "NF-DS-104" and i["path"] == "rows[0].month" for i in chk["issues"])
    chk = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": "not json", "format": "json", "source_name": "b.json"})
    assert chk["valid"] is False and any(i["code"] == "NF-DS-113" for i in chk["issues"])
    chk = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": "{}", "format": "json", "source_name": "b.json"})
    assert chk["valid"] is False and any(i["code"] == "NF-DS-113" for i in chk["issues"])
    chk = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": "[]", "format": "json", "source_name": "b.json"})
    assert chk["valid"] is False and any(i["code"] == "NF-DS-026" for i in chk["issues"])
    chk = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract",
        "text": json.dumps({"columns": ["region", "month"], "rows": VALID_ROWS}), "format": "json", "source_name": "b.json"})
    assert chk["valid"] is False and any(i["code"] == "NF-DS-101" and i["path"] == "columns.qty" for i in chk["issues"])

# ------------------------------------------------------------------ S2: import/list/show/verify/manifest/order-view


def test_s2_import_save_show_list_verify_manifest_order_view(core, tmp_path) -> None:
    root = _setup_root(core, tmp_path)
    before = _tree(root)
    env = _core_err(core, "dataset-import", {"root": str(root), "contract_id": "sales_contract", "text": VALID_CSV,
                                             "format": "csv", "source_name": "sales.csv", "slot": "sales"})
    assert env["error"]["code"] == "NF-DS-012" and _tree(root) == before
    bad_csv = "region,month,amount,qty,active,category,note\neast,2026-01-01,abc,2,true,east,n1\n"
    env = _core_err(core, "dataset-import", {"root": str(root), "contract_id": "sales_contract", "text": bad_csv,
                                             "format": "csv", "source_name": "sales.csv", "slot": "sales", "confirm": True})
    res = env["result"]
    assert env["error"]["code"] == "NF-DS-105" and res["valid"] is False
    hit = [i for i in res["issues"] if i["path"] == "rows[0].amount"]
    assert hit and hit[0]["column"] == "amount" and hit[0]["row"] == 1
    assert not (root / "datasets").exists() and not (root / "dataset-slots").exists(), "invalid import must not write dataset/slot"

    imp = _import(core, root)
    _validate("nf-dataset-operation", imp)
    assert imp["action"] == "import-dataset" and imp["ok"] is True and imp["already"] is False
    assert imp["slot"] == "sales" and imp["row_count"] == 2
    dsid = imp["id"]
    assert len(imp["dataset_digest"]) == 64 and len(imp["rows_digest"]) == 64 and len(imp["schema_digest"]) == 64
    assert len(imp["source_digest"]) == 64 and len(imp["contract_digest"]) == 64
    ds_path = root / "datasets" / (dsid + ".json")
    assert ds_path.is_file()
    ds_bytes = ds_path.read_bytes()
    imp2 = _import(core, root)
    assert imp2["already"] is True and imp2["dataset_digest"] == imp["dataset_digest"] and ds_path.read_bytes() == ds_bytes
    slot_doc = json.loads((root / "dataset-slots" / "sales.json").read_text(encoding="utf-8"))
    _validate("nf-dataset-slot", slot_doc)
    assert slot_doc["dataset_id"] == dsid and slot_doc["dataset_digest"] == imp["dataset_digest"]
    assert slot_doc["schema_digest"] == imp["schema_digest"]

    shown = _core_ok(core, "dataset-show", {"root": str(root), "id": dsid})
    assert shown["found"] is True and shown["verify"]["verdict"] == "pass" and shown["verify"]["ok"] is True
    ds = shown["dataset"]
    _validate("nf-dataset", ds)
    assert ds["rows"] == [{"region": "east", "month": "2026-01-01", "amount": 10.5, "qty": 2, "active": True, "category": "east", "note": 'hello, "world"'},
                          {"region": "west", "month": "2026-02-01", "amount": 20, "qty": 3, "active": False, "category": "west", "note": "multi\nline"}]

    def adig(v):
        return hashlib.sha256(json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()

    cols = [c["name"] for c in COLUMNS]
    row_digests = [adig({"schema": "nf-dataset-row/1", "columns": cols, "values": r}) for r in ds["rows"]]
    rows_digest = adig({"schema": "nf-dataset-rows/1", "row_count": 2, "row_digests": row_digests})
    assert rows_digest == ds["rows_digest"]
    dataset_digest = adig({"schema": "nf-dataset-digest/1", "schema_digest": ds["schema_digest"], "contract_digest": ds["contract_digest"],
                           "format": ds["format"], "source_digest": ds["source_digest"], "columns": cols, "row_count": 2, "rows_digest": rows_digest})
    assert dataset_digest == ds["dataset_digest"]
    assert "ds_" + hashlib.sha256(json.dumps({"schema": "nf-dataset-id/1", "slot": "sales", "dataset_digest": dataset_digest}, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16] == dsid
    changed_csv = VALID_CSV.replace("10.5", "10.6")
    ch = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": changed_csv, "format": "csv", "source_name": "sales.csv", "slot": "sales"})
    assert ch["valid"] and ch["rows_digest"] != imp["rows_digest"] and ch["dataset_digest"] != imp["dataset_digest"] and ch["source_digest"] != imp["source_digest"]

    lst = _core_ok(core, "dataset-list", {"root": str(root)})
    assert lst["count"] == 1 and lst["datasets"][0]["id"] == dsid and lst["datasets"][0]["state"] == "pass"
    assert lst["datasets"][0]["schema_digest"] == imp["schema_digest"] and lst["datasets"][0]["rows_digest"] == imp["rows_digest"]
    assert lst["invalid"] == []
    assert _core_ok(core, "dataset-list", {"root": str(root), "slot": "nope"})["count"] == 0

    v = _core_ok(core, "dataset-verify", {"root": str(root), "id": dsid})
    _validate("nf-dataset-verify", v)
    assert v["ok"] is True and v["verdict"] == "pass"
    tampered = json.loads(ds_path.read_text(encoding="utf-8"))
    tampered["rows"][0]["amount"] = 999
    ds_path.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    v = _core_ok(core, "dataset-verify", {"root": str(root), "id": dsid})
    assert v["ok"] is False and v["verdict"] == "failed" and any(i["code"] == "NF-DS-010" for i in v["issues"])
    tb = {"schema": "nf-dataset-binding/1", "id": "b_tamper", "slot": "sales", "target": {"kind": "text", "ref": "body:p1"},
          "scope": {"columns": ["region"], "rows": {"mode": "all"}}, "template": "{region}"}
    env = _core_err(core, "dataset-binding-save", {"root": str(root), "binding": tb, "confirm": True})
    assert env["error"]["code"] in ("NF-DS-023", "NF-DS-010") or any(i["code"] == "NF-DS-010" for i in (env.get("result") or {}).get("issues", []) or [])
    ds_path.write_bytes(ds_bytes)
    v = _core_ok(core, "dataset-verify", {"root": str(root), "id": dsid})
    assert v["verdict"] == "pass"
    changed_src = VALID_CSV.replace("10.5", "10.6")
    v2 = _core_ok(core, "dataset-verify", {"root": str(root), "id": dsid, "text": changed_src})
    assert v2["ok"] is False and v2["verdict"] == "stale" and any(i["code"] == "NF-DS-011" for i in v2["issues"])
    v3 = _core_ok(core, "dataset-verify", {"root": str(root), "id": "ds_" + "0" * 16})
    assert v3["ok"] is False and v3["verdict"] == "failed" and v3["issues"][0]["code"] == "NF-DS-009"

    man = _core_ok(core, "dataset-manifest", {"root": str(root)})
    _validate("nf-dataset-manifest", man)
    assert man["count"] >= 2 and len(man["manifest_digest"]) == 64
    d0 = man["datasets"][0]
    assert d0["id"] == dsid and d0["dataset_digest"] == imp["dataset_digest"] and d0["schema_digest"] == imp["schema_digest"] and d0["rows_digest"] == imp["rows_digest"] and d0["source_digest"] == imp["source_digest"]
    s0 = man["slots"][0]
    assert s0["id"] == "sales" and s0["dataset_digest"] == imp["dataset_digest"] and s0["rows_digest"] == imp["rows_digest"] and s0["dataset_state"] == "pass"
    assert s0["binding_state"] == "n/a" and s0["bindings"] == 0 and s0["stale"] is False
    assert man["outputs"] == [] and man["missing"]["outputs"] is True and man["missing"]["bindings"] is True
    man2 = _core_ok(core, "dataset-manifest", {"root": str(root)})
    assert man2["manifest_digest"] == man["manifest_digest"]
    before = _tree(root)
    _core_ok(core, "dataset-list", {"root": str(root)})
    _core_ok(core, "dataset-show", {"root": str(root), "id": dsid})
    _core_ok(core, "dataset-verify", {"root": str(root), "id": dsid})
    _core_ok(core, "dataset-manifest", {"root": str(root)})
    _core_ok(core, "dataset-slot-list", {"root": str(root)})
    _core_ok(core, "dataset-slot-show", {"root": str(root), "slot": "sales"})
    _core_ok(core, "dataset-contract-list", {"root": str(root)})
    _core_ok(core, "dataset-contract-show", {"root": str(root), "id": "sales_contract"})
    assert _tree(root) == before

    order = {"id": "po_v622", "inputs": [
        {"slot": "sales", "uri": "nf://dataset/" + dsid, "digest": imp["dataset_digest"], "kind": "dataset"},
        {"slot": "brief", "uri": "doc://brief", "digest": "a" * 64, "kind": "text"},
    ]}
    ov = _core_ok(core, "dataset-order-view", {"root": str(root), "order": order})
    assert ov["ok"] is True and ov["summary"]["ok"] == 1 and ov["summary"]["n_a"] == 1
    e0, e1 = ov["inputs"]
    assert e0["status"] == "ok" and e0["dataset_digest"] == imp["dataset_digest"] and e0["schema_digest"] == imp["schema_digest"] and e0["rows_digest"] == imp["rows_digest"] and e0["row_count"] == 2
    assert e1["status"] == "n/a" and e1["dataset_digest"] is None and e1["schema_digest"] is None and e1["rows_digest"] is None and "n/a" in e1["note"]
    bad_order = {"id": "po_bad", "inputs": [{"slot": "sales", "uri": "nf://dataset/" + dsid, "digest": "b" * 64, "kind": "dataset"},
                                             {"slot": "other", "uri": "nf://dataset/ds_" + "0" * 16, "digest": "c" * 64, "kind": "dataset"}]}
    ovb = _core_ok(core, "dataset-order-view", {"root": str(root), "order": bad_order})
    assert ovb["ok"] is False and ovb["summary"]["digest_mismatch"] == 1 and ovb["summary"]["missing"] == 1
    assert {e["status"] for e in ovb["inputs"]} == {"digest_mismatch", "missing"}
    assert all(i["code"] == "NF-DS-024" for i in ovb["issues"])


# ------------------------------------------------------------------ S3: bindings, swap, reassemble, provenance


def _binds() -> list[dict]:
    return [
        {"schema": "nf-dataset-binding/1", "id": "sales_text", "slot": "sales", "target": {"kind": "text", "ref": "body:paragraph.2"},
         "scope": {"columns": ["region", "month", "amount"], "rows": {"mode": "pk", "values": [["east", "2026-01-01"]]}},
         "template": "{region} 在 {month} 的销售额为 {amount}"},
        {"schema": "nf-dataset-binding/1", "id": "sales_table", "slot": "sales", "target": {"kind": "table", "ref": "table:1"},
         "scope": {"columns": ["region", "amount", "month"], "rows": {"mode": "range", "start": 0, "end": 1}}},
        {"schema": "nf-dataset-binding/1", "id": "sales_chart", "slot": "sales", "target": {"kind": "chart", "ref": "chart:1"},
         "scope": {"columns": ["region", "amount", "month"], "rows": {"mode": "all"}},
         "roles": {"x": "region", "y": ["amount"], "series": "region"}},
        {"schema": "nf-dataset-binding/1", "id": "sales_where", "slot": "sales", "target": {"kind": "table", "ref": "table:2"},
         "scope": {"columns": ["region", "amount"], "rows": {"mode": "where", "where": [{"column": "amount", "op": "gte", "value": 15}]}}},
    ]


def _compute_row_digest(row: dict) -> str:
    cols = [c["name"] for c in COLUMNS]
    return hashlib.sha256(json.dumps({"schema": "nf-dataset-row/1", "columns": cols, "values": row}, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def test_s3_bindings_text_table_chart_and_errors(core, tmp_path) -> None:
    root = _setup_root(core, tmp_path)
    imp = _import(core, root)
    _core_ok(core, "dataset-slot-save", {"root": str(root), "slot": "sales", "contract_id": "sales_contract", "confirm": True, "at": AT, "by": "tester"})
    binds = _binds()
    east_digest = _compute_row_digest(VALID_ROWS[0])
    for b in binds:
        chk = _core_ok(core, "dataset-binding-validate", {"root": str(root), "binding": b})
        _validate("nf-dataset-binding-check", chk)
        assert chk["valid"] is True and chk["issues"] == [], (b["id"], chk["issues"])
        assert len(chk["binding_digest"]) == 64
        saved = _core_ok(core, "dataset-binding-save", {"root": str(root), "binding": b, "confirm": True, "at": AT, "by": "tester"})
        assert saved["action"] == "save-binding" and saved["binding_digest"] == chk["binding_digest"] and saved["already"] is False
        again = _core_ok(core, "dataset-binding-save", {"root": str(root), "binding": b, "confirm": True, "at": AT, "by": "tester"})
        assert again["already"] is True
    dg = {"schema": "nf-dataset-binding/1", "id": "sales_digest", "slot": "sales", "target": {"kind": "text", "ref": "body:paragraph.3"},
          "scope": {"columns": ["region", "amount"], "rows": {"mode": "digest", "digests": [east_digest]}}, "template": "{region}:{amount}"}
    _core_ok(core, "dataset-binding-save", {"root": str(root), "binding": dg, "confirm": True, "at": AT, "by": "tester"})

    text = next(x for x in binds if x["id"] == "sales_text")
    c = _core_ok(core, "dataset-binding-validate", {"root": str(root), "binding": text, "dataset_id": imp["id"]})
    res = c["resolved"]
    assert res["text"] == "east 在 2026-01-01 的销售额为 10.5"
    assert res["row_indexes"] == [0] and res["row_identities"][0]["pk"] == {"region": "east", "month": "2026-01-01"}
    assert res["row_identities"][0]["row_digest"] == east_digest
    table = next(x for x in binds if x["id"] == "sales_table")
    c = _core_ok(core, "dataset-binding-validate", {"root": str(root), "binding": table})
    t = c["resolved"]["table"]
    assert t["columns"] == ["region", "amount", "month"]
    assert t["display_rows"] == [["east", "10.5", "2026-01-01"], ["west", "20", "2026-02-01"]]
    assert c["resolved"]["row_count"] == 2 and c["resolved"]["row_indexes"] == [0, 1]
    chart = next(x for x in binds if x["id"] == "sales_chart")
    c = _core_ok(core, "dataset-binding-validate", {"root": str(root), "binding": chart})
    ch = c["resolved"]["chart"]
    assert ch["x"] == ["east", "west"] and ch["series"][0]["name"] == "amount" and ch["series"][0]["values"] == [10.5, 20] and ch["null_count"] == 0
    where = next(x for x in binds if x["id"] == "sales_where")
    c = _core_ok(core, "dataset-binding-validate", {"root": str(root), "binding": where})
    assert c["resolved"]["row_indexes"] == [1] and c["resolved"]["display_rows"] == ["west | 20"]
    assert c["resolved"]["table"]["display_rows"] == [["west", "20"]]
    c = _core_ok(core, "dataset-binding-validate", {"root": str(root), "binding": dg})
    assert c["resolved"]["row_indexes"] == [0] and c["resolved"]["text"] == "east:10.5"

    bl = _core_ok(core, "dataset-binding-list", {"root": str(root), "slot": "sales"})
    assert bl["count"] == 5
    bs = _core_ok(core, "dataset-binding-show", {"root": str(root), "id": "sales_text"})
    assert bs["found"] and bs["binding"]["id"] == "sales_text" and bs["binding"]["sample_rendering"]["text"].startswith("east")

    def with_scope_cols(cols_):
        b = copy.deepcopy(text)
        b["scope"]["columns"] = cols_
        return b

    def with_rows(rows_):
        b = copy.deepcopy(text)
        b["scope"]["rows"] = rows_
        return b

    cases = [
        ("unknown-column", with_scope_cols(["region", "nope"]), "NF-DS-114", "scope.columns[1]", "nope"),
        ("chart-y-string", {**copy.deepcopy(chart), "roles": {"x": "region", "y": ["region"]}}, "NF-DS-116", "roles.y[0]", "region"),
        ("chart-no-y", {**copy.deepcopy(chart), "roles": {"x": "region"}}, "NF-DS-116", "roles.y", None),
        ("template-unknown", {**copy.deepcopy(text), "template": "{region} {nope}"}, "NF-DS-117", "template", "nope"),
        ("template-not-selected", {**copy.deepcopy(text), "template": "{note}"}, "NF-DS-117", "template", "note"),
        ("pk-missing-row", with_rows({"mode": "pk", "values": [["north", "2026-01-01"]]}), "NF-DS-115", "scope.rows.values[0]", None),
        ("range-out-of-bounds", with_rows({"mode": "range", "start": 0, "end": 5}), "NF-DS-115", "scope.rows.end", None),
        ("index-out-of-bounds", with_rows({"mode": "index", "indexes": [0, 9]}), "NF-DS-115", "scope.rows.indexes[1]", None),
        ("digest-missing", with_rows({"mode": "digest", "digests": ["f" * 64]}), "NF-DS-115", "scope.rows.digests[0]", None),
        ("rows-mode-unknown", with_rows({"mode": "bogus"}), "NF-DS-019", "scope.rows.mode", None),
        ("target-kind-bad", {**copy.deepcopy(text), "target": {"kind": "pie", "ref": "x"}}, "NF-DS-118", "target.kind", None),
        ("roles-on-table", {**copy.deepcopy(table), "roles": {"x": "region"}}, "NF-DS-118", "roles", None),
    ]
    for name, b, code, path_sub, col in cases:
        c = _core_ok(core, "dataset-binding-validate", {"root": str(root), "binding": b})
        assert c["valid"] is False, (name, c)
        hit = [i for i in c["issues"] if i["code"] == code and path_sub in i["path"]]
        assert hit, (name, code, path_sub, [(i["code"], i["path"]) for i in c["issues"]])
        if col is not None:
            assert hit[0]["column"] == col, (name, hit[0])
        assert c["resolved"] is None, name
        before = _tree(root)
        env = _core_err(core, "dataset-binding-save", {"root": str(root), "binding": {**b, "id": "bad_" + name.replace("-", "_")}, "confirm": True})
        assert _tree(root) == before, name

    # template is literal: dollar-brace text is not evaluated
    bexpr = copy.deepcopy(text)
    bexpr["template"] = "{region} $" + "{1+1} {amount}"
    c = _core_ok(core, "dataset-binding-validate", {"root": str(root), "binding": bexpr})
    assert c["valid"] is False and any(i["code"] == "NF-DS-117" and "1+1" in (i.get("column") or i["message"]) for i in c["issues"]), c["issues"]
    c2 = _contract(cid="nopk_contract")
    c2.pop("primary_key")
    _core_ok(core, "dataset-contract-register", {"root": str(root), "contract": c2, "confirm": True, "at": AT})
    row = {"region": "east", "month": "2026-01-01", "amount": 1, "qty": 1, "active": True, "category": "east", "note": "z"}
    _import(core, root, text=json.dumps([row]), contract_id="nopk_contract", slot="nopk", source_name="n.json", fmt="json")
    bpk = {"schema": "nf-dataset-binding/1", "id": "b_nopk", "slot": "nopk", "target": {"kind": "text", "ref": "body:x"},
           "scope": {"columns": ["region"], "rows": {"mode": "pk", "values": ["east"]}}, "template": "{region}"}
    c = _core_ok(core, "dataset-binding-validate", {"root": str(root), "binding": bpk})
    assert c["valid"] is False and any(i["code"] == "NF-DS-019" and i["path"].endswith("rows.mode") for i in c["issues"]), c["issues"]
    bw = copy.deepcopy(where)
    bw["scope"]["rows"]["where"] = [{"column": "region", "op": "eq", "value": "nowhere"}]
    c = _core_ok(core, "dataset-binding-validate", {"root": str(root), "binding": bw})
    assert c["valid"] is True and c["resolved"]["row_count"] == 0 and c["resolved"]["display_rows"] == []
    bt = copy.deepcopy(text)
    bt["binding_digest"] = "0" * 64
    c = _core_ok(core, "dataset-binding-validate", {"root": str(root), "binding": bt})
    assert c["valid"] is False and any(i["code"] == "NF-DS-019" and "binding_digest" in i["path"] for i in c["issues"])
    before = _tree(root)
    bchange = copy.deepcopy(text)
    bchange["template"] = "{region} CHANGED {amount}"
    env = _core_err(core, "dataset-binding-save", {"root": str(root), "binding": bchange, "confirm": True})
    assert env["error"]["code"] == "NF-DS-021" and _tree(root) == before


def test_s3_swap_reassemble_same_schema_and_old_data_traceable(core, tmp_path) -> None:
    root = _setup_root(core, tmp_path)
    imp_old = _import(core, root)
    old_id = imp_old["id"]
    for b in _binds():
        _core_ok(core, "dataset-binding-save", {"root": str(root), "binding": b, "confirm": True, "at": AT, "by": "tester"})
    before = _tree(root)
    r1 = _core_ok(core, "dataset-reassemble", {"root": str(root), "slot": "sales"})
    _validate("nf-dataset-reassemble", r1)
    assert _tree(root) == before, "reassemble dry-run must be read-only"
    assert r1["ok"] is True and len(r1["output_digest"]) == 64 and r1["output_digest"] != imp_old["dataset_digest"]
    assert r1["rendered"]["body:paragraph.2"] == "east 在 2026-01-01 的销售额为 10.5"
    assert r1["rendered"]["table:1"]["columns"] == ["region", "amount", "month"]
    assert r1["rendered"]["chart:1"]["series"][0]["values"] == [10.5, 20]
    assert r1["provenance"]["source_digest"] == imp_old["source_digest"]
    assert r1["provenance"]["dataset_digest"] == imp_old["dataset_digest"]
    assert r1["dataset"]["rows_digest"] == imp_old["rows_digest"] and r1["dataset"]["schema_digest"] == imp_old["schema_digest"]
    assert any(b["binding_digest"] for b in r1["provenance"]["bindings"])

    env = _core_err(core, "dataset-output-save", {"root": str(root), "slot": "sales", "out": "rendered/sales.json"})
    assert env["error"]["code"] == "NF-DS-012"
    out1 = _core_ok(core, "dataset-output-save", {"root": str(root), "slot": "sales", "out": "rendered/sales.json", "confirm": True, "at": AT, "by": "tester"})
    _validate("nf-dataset-operation", out1)
    assert out1["output_digest"] == r1["output_digest"] and out1["already"] is False
    old_out_digest = out1["output_digest"]
    assert (root / "dataset-outputs" / (old_out_digest + ".json")).is_file()
    assert (root / "rendered" / "sales.json").is_file()
    rendered1 = json.loads((root / "rendered" / "sales.json").read_text(encoding="utf-8"))
    assert rendered1["output_digest"] == old_out_digest and rendered1["rendered"]["body:paragraph.2"].startswith("east")

    imp_new = _import(core, root, text=CSV2, source_name="sales_v2.csv")
    assert imp_new["id"] != old_id and imp_new["dataset_digest"] != imp_old["dataset_digest"]
    assert imp_new["contract_digest"] == imp_old["contract_digest"] and imp_new["schema_digest"] == imp_old["schema_digest"]
    new_id = imp_new["id"]
    assert any(w["severity"] == "warn" and "swap" in w["message"] for w in imp_new["warnings"])
    slot_now = json.loads((root / "dataset-slots" / "sales.json").read_text(encoding="utf-8"))
    assert slot_now["dataset_id"] == old_id, "import must not silently switch slot dataset"
    assert _core_ok(core, "dataset-verify", {"root": str(root), "id": old_id})["verdict"] == "pass"
    assert _core_ok(core, "dataset-list", {"root": str(root)})["count"] == 2

    pv = _core_ok(core, "dataset-swap-preview", {"root": str(root), "slot": "sales", "dataset_id": new_id})
    _validate("nf-dataset-swap", pv)
    assert pv["ok"] is True and pv["can_swap"] is True and pv["contract_same"] is True and pv["applied"] is False
    assert pv["old"]["dataset_id"] == old_id and pv["new"]["dataset_id"] == new_id and pv["old"]["dataset_digest"] == imp_old["dataset_digest"]
    assert all(b["valid"] for b in pv["bindings"]) and len(pv["bindings"]) == 4 and pv["issues"] == []
    assert len(pv["swap_digest"]) == 64
    before = _tree(root)
    _core_ok(core, "dataset-swap-preview", {"root": str(root), "slot": "sales", "dataset_id": new_id})
    assert _tree(root) == before, "swap preview must be read-only"

    env = _core_err(core, "dataset-swap", {"root": str(root), "slot": "sales", "dataset_id": new_id})
    assert env["error"]["code"] == "NF-DS-012" and _tree(root) == before
    sw = _core_ok(core, "dataset-swap", {"root": str(root), "slot": "sales", "dataset_id": new_id, "confirm": True, "at": AT2, "by": "tester"})
    _validate("nf-dataset-operation", sw)
    assert sw["action"] == "swap" and sw["already"] is False and sw["dataset_digest"] == imp_new["dataset_digest"] and sw["rows_digest"] == imp_new["rows_digest"]
    assert sw["schema_digest"] == imp_new["schema_digest"] and sw["path"] and (root / sw["path"]).is_file()
    sw2 = _core_ok(core, "dataset-swap", {"root": str(root), "slot": "sales", "dataset_id": new_id, "confirm": True})
    assert sw2["already"] is True and sw2["dataset_digest"] == imp_new["dataset_digest"]
    slot_after = json.loads((root / "dataset-slots" / "sales.json").read_text(encoding="utf-8"))
    _validate("nf-dataset-slot", slot_after)
    assert slot_after["dataset_id"] == new_id and slot_after["dataset_digest"] == imp_new["dataset_digest"] and slot_after["rows_digest"] == imp_new["rows_digest"]
    assert len(slot_after["history"]) >= 1 and slot_after["history"][-1]["from_dataset_id"] == old_id and slot_after["history"][-1]["to_dataset_id"] == new_id

    r2 = _core_ok(core, "dataset-reassemble", {"root": str(root), "slot": "sales", "compare_to_dataset_id": old_id})
    _validate("nf-dataset-reassemble", r2)
    assert r2["ok"] is True and r2["output_digest"] != old_out_digest
    assert r2["rendered"]["body:paragraph.2"] == "east 在 2026-01-01 的销售额为 99.5"
    assert r2["rendered"]["chart:1"]["series"][0]["values"] == [99.5, 30]
    assert r2["rendered"]["table:2"] == {"columns": ["region", "amount"], "rows": [["east", 99.5], ["west", 30]], "display_rows": [["east", "99.5"], ["west", "30"]]}
    assert r2["same_as_previous"] is False and r2["previous"]["dataset_id"] == old_id
    assert r2["previous"]["output_digest"] == old_out_digest and r2["previous"]["dataset_digest"] == imp_old["dataset_digest"]
    assert r2["dataset"]["dataset_digest"] == imp_new["dataset_digest"] and r2["dataset"]["schema_digest"] == imp_old["schema_digest"]
    r2b = _core_ok(core, "dataset-reassemble", {"root": str(root), "slot": "sales", "compare_to_dataset_id": old_id})
    assert r2b["output_digest"] == r2["output_digest"]

    out2 = _core_ok(core, "dataset-output-save", {"root": str(root), "slot": "sales", "confirm": True, "at": AT2, "by": "tester"})
    assert out2["output_digest"] == r2["output_digest"] and out2["output_digest"] != old_out_digest
    o1 = _core_ok(core, "dataset-output-show", {"root": str(root), "output_digest": old_out_digest})
    o2 = _core_ok(core, "dataset-output-show", {"root": str(root), "output_digest": out2["output_digest"]})
    assert o1["found"] and o1["output"]["output_digest"] == old_out_digest and o2["found"]
    assert o1["output"]["dataset"]["dataset_digest"] == imp_old["dataset_digest"] and o2["output"]["dataset"]["dataset_digest"] == imp_new["dataset_digest"]
    assert _core_ok(core, "dataset-verify", {"root": str(root), "id": old_id})["verdict"] == "pass"
    man = _core_ok(core, "dataset-manifest", {"root": str(root)})
    assert len(man["outputs"]) == 2 and {o["output_digest"] for o in man["outputs"]} == {old_out_digest, out2["output_digest"]}
    sd = [d for d in man["datasets"] if d["id"] == old_id][0]
    assert sd["state"] == "pass" and sd["dataset_digest"] == imp_old["dataset_digest"]
    old_again = _import(core, root)
    assert old_again["id"] == old_id and old_again["already"] is True

    env = _core_err(core, "dataset-output-save", {"root": str(root), "slot": "sales", "dataset_id": old_id, "out": "rendered/sales.json", "confirm": True})
    assert env["error"]["code"] == "NF-DS-021"
    env = _core_err(core, "dataset-output-save", {"root": str(root), "slot": "sales", "out": "../escape.json", "confirm": True})
    assert env["error"]["code"] == "NF-DS-013" and not (root.parent / "escape.json").exists()
    env = _core_err(core, "dataset-output-save", {"root": str(root), "slot": "sales", "out": "C:/Windows/temp/x.json", "confirm": True})
    assert env["error"]["code"] == "NF-DS-013"


def test_s3_swap_rejects_different_schema_and_broken_rows(core, tmp_path) -> None:
    root = _setup_root(core, tmp_path)
    imp = _import(core, root)
    for b in _binds():
        _core_ok(core, "dataset-binding-save", {"root": str(root), "binding": b, "confirm": True, "at": AT})

    cols = copy.deepcopy(COLUMNS)
    cols[0] = {"name": "region", "type": "integer", "required": True}
    cols = [c for c in cols if c["name"] != "qty"]
    cols.append({"name": "extra", "type": "string"})
    c2 = _contract(cid="sales_contract_v2", version="2.0.0", columns=cols)
    _core_ok(core, "dataset-contract-register", {"root": str(root), "contract": c2, "confirm": True, "at": AT})
    bad_csv2 = "region,month,amount,active,category,note,extra\n1,2026-01-01,10,true,east,n1,x\n2,2026-02-01,20,false,west,n2,y\n"
    imp_other = _import(core, root, text=bad_csv2, contract_id="sales_contract_v2", slot="sales_alt", source_name="other.csv")
    base_slot = json.loads((root / "dataset-slots" / "sales.json").read_text(encoding="utf-8"))
    pv = _core_ok(core, "dataset-swap-preview", {"root": str(root), "slot": "sales", "dataset_id": imp_other["id"]})
    _validate("nf-dataset-swap", pv)
    assert pv["can_swap"] is False and pv["contract_same"] is False
    codes = {(i["code"], i["path"], i.get("column")) for i in pv["issues"]}
    assert any(c == "NF-DS-120" and p == "columns.qty" and col == "qty" for c, p, col in codes), codes
    assert any(c == "NF-DS-120" and p == "columns.region" and col == "region" for c, p, col in codes), codes
    assert any(c == "NF-DS-120" and p == "columns.extra" and col == "extra" for c, p, col in codes), codes
    before = _tree(root)
    env = _core_err(core, "dataset-swap", {"root": str(root), "slot": "sales", "dataset_id": imp_other["id"], "confirm": True})
    assert env["exit"] == 1 and env["result"]["can_swap"] is False
    assert _tree(root) == before, "rejected swap must be zero side effect"
    assert json.loads((root / "dataset-slots" / "sales.json").read_text(encoding="utf-8")) == base_slot

    csv_drop = "region,month,amount,qty,active,category,note\nnorth,2026-03-01,50,5,true,east,n1\nsouth,2026-04-01,30,4,false,west,other\n"
    imp_drop = _import(core, root, text=csv_drop, source_name="drop.csv")
    pv = _core_ok(core, "dataset-swap-preview", {"root": str(root), "slot": "sales", "dataset_id": imp_drop["id"]})
    assert pv["contract_same"] is True and pv["can_swap"] is False
    assert any(i["code"] == "NF-DS-115" and "bindings.sales_text" in i["path"] for i in pv["issues"]), pv["issues"]
    assert any(i["code"] == "NF-DS-020" for i in pv["issues"])
    b_text = [b for b in pv["bindings"] if b["id"] == "sales_text"][0]
    assert b_text["valid"] is False and any(i["code"] == "NF-DS-115" for i in b_text["issues"])
    before = _tree(root)
    env = _core_err(core, "dataset-swap", {"root": str(root), "slot": "sales", "dataset_id": imp_drop["id"], "confirm": True})
    assert env["exit"] == 1 and env["result"]["can_swap"] is False
    assert _tree(root) == before
    assert json.loads((root / "dataset-slots" / "sales.json").read_text(encoding="utf-8")) == base_slot

    env = _core_err(core, "dataset-reassemble", {"root": str(root), "slot": "sales", "dataset_id": imp_drop["id"]})
    assert env["result"]["ok"] is False and env["result"]["output_digest"] is None
    assert any(i["code"] == "NF-DS-115" for i in env["result"]["issues"])
    r = _core_ok(core, "dataset-reassemble", {"root": str(root), "slot": "sales", "dataset_id": imp_drop["id"], "binding_ids": ["sales_table"]})
    ids = r["bindings"][0]["resolved"]["row_identities"]
    assert [x["row_index"] for x in ids] == [0, 1]
    assert ids[0]["row_digest"] == _compute_row_digest({"region": "north", "month": "2026-03-01", "amount": 50, "qty": 5, "active": True, "category": "east", "note": "n1"})
    assert ids[0]["row_digest"] != _compute_row_digest(VALID_ROWS[0])


# ------------------------------------------------------------------ S4/S5: CLI == core, consent, perf, safety


def test_s4_cli_equals_core_same_digests_and_consent(core, tmp_path) -> None:
    root = _setup_root(core, tmp_path)
    cpath = tmp_path / "contract.json"
    cpath.write_text(json.dumps(_contract(), ensure_ascii=False), encoding="utf-8")
    cli_c = _cli_ok("dataset", "contract", "validate", str(cpath))
    core_c = _core_ok(core, "dataset-contract-validate", {"contract": _contract()})
    assert cli_c["contract_digest"] == core_c["contract_digest"] and cli_c["schema_digest"] == core_c["schema_digest"]
    env = _cli_err("dataset", "contract", "save", str(cpath), "--root", str(root))
    assert env["error"]["code"] == "NF-DS-012"
    _cli_ok("dataset", "contract", "save", str(cpath), "--root", str(root), "--confirm", "--at", AT, "--by", "tester")
    assert _core_ok(core, "dataset-contract-list", {"root": str(root)})["count"] == 1
    dpath = tmp_path / "sales.csv"
    dpath.write_bytes(VALID_CSV.encode("utf-8"))
    cli_v = _cli_ok("dataset", "validate", str(dpath), "--contract", "sales_contract", "--slot", "sales", "--root", str(root))
    core_v = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "sales_contract", "text": VALID_CSV, "format": "csv", "source_name": "sales.csv", "slot": "sales"})
    assert cli_v["rows_digest"] == core_v["rows_digest"] and cli_v["dataset_digest"] == core_v["dataset_digest"] and cli_v["source_digest"] == core_v["source_digest"]
    env = _cli_err("dataset", "import", str(dpath), "--contract", "sales_contract", "--slot", "sales", "--root", str(root))
    assert env["error"]["code"] == "NF-DS-012"
    cli_i = _cli_ok("dataset", "import", str(dpath), "--contract", "sales_contract", "--slot", "sales", "--root", str(root), "--confirm", "--at", AT, "--by", "tester")
    core_i = _import(core, root)
    assert cli_i["id"] == core_i["id"] and cli_i["dataset_digest"] == core_i["dataset_digest"] and cli_i["rows_digest"] == core_i["rows_digest"] and cli_i["schema_digest"] == core_i["schema_digest"]
    cli_l = _cli_ok("dataset", "list", "--root", str(root))
    assert cli_l["datasets"][0]["dataset_digest"] == core_i["dataset_digest"]
    cli_s = _cli_ok("dataset", "show", cli_i["id"], "--root", str(root))
    assert cli_s["dataset"]["rows_digest"] == core_i["rows_digest"] and cli_s["verify"]["verdict"] == "pass"
    cli_vf = _cli_ok("dataset", "verify", cli_i["id"], "--root", str(root))
    assert cli_vf["verdict"] == "pass"
    for name in ("binding_text.json", "binding_table.json", "binding_chart.json"):
        bp = tmp_path / name
        data = json.loads((REPO / "app" / "fixtures" / "dataset" / name).read_text(encoding="utf-8"))
        bp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        env = _cli_err("dataset", "bind", "save", str(bp), "--root", str(root))
        assert env["error"]["code"] == "NF-DS-012"
        _cli_ok("dataset", "bind", "save", str(bp), "--root", str(root), "--confirm", "--at", AT, "--by", "tester")
    cli_r = _cli_ok("dataset", "reassemble", "--slot", "sales", "--root", str(root))
    core_r = _core_ok(core, "dataset-reassemble", {"root": str(root), "slot": "sales"})
    assert cli_r["output_digest"] == core_r["output_digest"] and cli_r["rendered"] == core_r["rendered"]
    assert cli_r["dataset"]["dataset_digest"] == core_r["dataset"]["dataset_digest"]
    cli_o = _cli_ok("dataset", "output", "save", "--slot", "sales", "--out", "rendered/cli.json", "--root", str(root), "--confirm", "--at", AT2, "--by", "tester")
    assert cli_o["output_digest"] == core_r["output_digest"]
    cli_m = _cli_ok("dataset", "manifest", "--root", str(root))
    core_m = _core_ok(core, "dataset-manifest", {"root": str(root)})
    assert cli_m["manifest_digest"] == core_m["manifest_digest"] and len(cli_m["outputs"]) == 1
    d2 = tmp_path / "sales_v2.csv"; d2.write_text(CSV2, encoding="utf-8")
    cli_i2 = _cli_ok("dataset", "import", str(d2), "--contract", "sales_contract", "--slot", "sales", "--root", str(root), "--confirm", "--at", AT2, "--by", "tester")
    cli_pv = _cli_ok("dataset", "swap", "preview", "--slot", "sales", "--dataset", cli_i2["id"], "--root", str(root))
    core_pv = _core_ok(core, "dataset-swap-preview", {"root": str(root), "slot": "sales", "dataset_id": cli_i2["id"]})
    assert cli_pv["can_swap"] is True and cli_pv["swap_digest"] == core_pv["swap_digest"]
    cli_sw = _cli_ok("dataset", "swap", "apply", "--slot", "sales", "--dataset", cli_i2["id"], "--root", str(root), "--confirm", "--at", AT2)
    assert cli_sw["dataset_digest"] == cli_i2["dataset_digest"] and cli_sw["already"] is False
    cli_r2 = _cli_ok("dataset", "reassemble", "--slot", "sales", "--root", str(root), "--compare-to", cli_i["id"])
    assert cli_r2["output_digest"] != cli_r["output_digest"] and cli_r2["same_as_previous"] is False
    cli_sl = _cli_ok("dataset", "slot", "show", "sales", "--root", str(root))
    assert cli_sl["slot_doc"]["dataset_id"] == cli_i2["id"]
    cli_ord = tmp_path / "order.json"
    cli_ord.write_text(json.dumps({"id": "po_cli", "inputs": [{"slot": "sales", "uri": "nf://dataset/" + cli_i2["id"], "digest": cli_i2["dataset_digest"], "kind": "dataset"}]}), encoding="utf-8")
    cli_ov = _cli_ok("dataset", "order-view", str(cli_ord), "--root", str(root))
    core_ov = _core_ok(core, "dataset-order-view", {"root": str(root), "order": json.loads(cli_ord.read_text(encoding="utf-8"))})
    assert cli_ov["summary"] == core_ov["summary"] and cli_ov["inputs"][0]["rows_digest"] == cli_i2["rows_digest"]
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    ent = {e["name"]: e for e in reg["entries"]}
    for op in ("dataset-contract-validate", "dataset-validate", "dataset-binding-validate", "dataset-swap-preview", "dataset-reassemble", "dataset-manifest", "dataset-order-view", "dataset-verify"):
        assert ent[op]["annotations"]["readOnlyHint"] is True and ent[op]["consent_required"] is False and ent[op]["capability"] is None
    for op in ("dataset-contract-register", "dataset-import", "dataset-slot-save", "dataset-binding-save", "dataset-swap", "dataset-output-save"):
        assert ent[op]["capability"] == "edit" and ent[op]["consent_required"] is True and ent[op]["examples"] and any("output" in x for x in ent[op]["examples"])
    env = _cli_err("dataset", "manifest", "--root", str(tmp_path / "does-not-exist"))
    assert env["error"]["code"] == "NF-DS-003"
    c2 = _contract(cid="other_contract")
    cp2 = tmp_path / "c2.json"; cp2.write_text(json.dumps(c2), encoding="utf-8")
    _cli_ok("dataset", "contract", "save", str(cp2), "--root", str(root), "--confirm", "--at", AT)
    before = _tree(root)
    env = _cli_err("dataset", "import", str(d2), "--contract", "other_contract", "--slot", "sales", "--root", str(root), "--confirm")
    assert env["error"]["code"] == "NF-DS-025" and _tree(root) == before


def test_s5_perf_and_size_limits(core, tmp_path) -> None:
    root = _setup_root(core, tmp_path)
    n = 10000
    lines = ["id,region,amount,qty,note\n"]
    for i in range(n):
        lines.append(f"{i},r{i % 50},{i * 1.5:.1f},{i % 1000},note-{i}\n")
    big_csv = "".join(lines)
    big_contract = {
        "schema": "nf-dataset-contract/1", "id": "big_contract", "title": "大表", "version": "1.0.0",
        "columns": [
            {"name": "id", "type": "integer", "required": True},
            {"name": "region", "type": "string", "required": True},
            {"name": "amount", "type": "number", "required": True, "minimum": 0},
            {"name": "qty", "type": "integer", "required": True},
            {"name": "note", "type": "string"},
        ],
        "primary_key": ["id"],
    }
    _core_ok(core, "dataset-contract-register", {"root": str(root), "contract": big_contract, "confirm": True, "at": AT})

    perf_results = []

    def _validate_round() -> list[float]:
        inner = []
        for _ in range(5):
            t0 = time.perf_counter()
            chk = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "big_contract", "text": big_csv, "format": "csv", "source_name": "big.csv", "slot": "big"})
            inner.append(time.perf_counter() - t0)
            assert chk["valid"] is True and chk["row_count"] == n
        return inner

    perf_results += perf_gate.measure(_validate_round, [
        {"id": "v6_22.dataset_validate_10k.p95", "budget_ms": 2000.0, "metric": "p95"},
    ], unit="s")
    p95 = perf_results[-1].measured_ms / 1000.0

    import_state: dict = {}

    def _import_round() -> list[float]:
        t0 = time.perf_counter()
        imp = _import(core, root, text=big_csv, contract_id="big_contract", slot="big", source_name="big.csv")
        elapsed = time.perf_counter() - t0
        assert imp["row_count"] == n
        import_state["imp"] = imp
        return [elapsed]

    perf_results += perf_gate.measure(_import_round, [
        {"id": "v6_22.dataset_import_10k.sum", "budget_ms": 2000.0, "metric": "sum"},
    ], unit="s")
    imp = import_state["imp"]
    t_import = perf_results[-1].measured_ms / 1000.0

    def _verify_round() -> list[float]:
        inner = []
        for _ in range(5):
            t0 = time.perf_counter()
            v = _core_ok(core, "dataset-verify", {"root": str(root), "id": imp["id"]})
            inner.append(time.perf_counter() - t0)
            assert v["verdict"] == "pass"
        return inner

    perf_results += perf_gate.measure(_verify_round, [
        {"id": "v6_22.dataset_verify_10k.p95", "budget_ms": 200.0, "metric": "p95"},
    ], unit="s")
    vp95 = perf_results[-1].measured_ms / 1000.0
    for b in [
        {"schema": "nf-dataset-binding/1", "id": "big_table", "slot": "big", "target": {"kind": "table", "ref": "table:1"},
         "scope": {"columns": ["id", "region", "amount"], "rows": {"mode": "range", "start": 0, "end": 4}}},
        {"schema": "nf-dataset-binding/1", "id": "big_chart", "slot": "big", "target": {"kind": "chart", "ref": "chart:1"},
         "scope": {"columns": ["id", "amount"], "rows": {"mode": "range", "start": 0, "end": 4}}, "roles": {"x": "id", "y": ["amount"]}},
    ]:
        _core_ok(core, "dataset-binding-save", {"root": str(root), "binding": b, "confirm": True, "at": AT})
    big_binding = {"schema": "nf-dataset-binding/1", "id": "big_chart", "slot": "big",
        "target": {"kind": "chart", "ref": "chart:9"}, "scope": {"columns": ["id", "amount"], "rows": {"mode": "range", "start": 0, "end": 4}}, "roles": {"x": "id", "y": ["amount"]}}

    def _binding_validate_10k_round() -> list[float]:
        inner = []
        for _ in range(5):
            t0 = time.perf_counter()
            c = _core_ok(core, "dataset-binding-validate", {"root": str(root), "binding": big_binding})
            inner.append(time.perf_counter() - t0)
            assert c["valid"] is True
        return inner

    # 10k binding validate includes full dataset digest re-verification (verify ~75ms) to refuse tampered data
    perf_results += perf_gate.measure(_binding_validate_10k_round, [
        {"id": "v6_22.binding_validate_10k.p95", "budget_ms": 500.0, "metric": "p95"},
    ], unit="s")
    bp95_10k = perf_results[-1].measured_ms / 1000.0
    # binding parse budget <= 50ms measured on a small dataset (process roundtrip incl. dataset verify)
    sc = {"schema": "nf-dataset-contract/1", "id": "small_contract", "title": "小表", "version": "1.0.0",
          "columns": [{"name": "region", "type": "string", "required": True}, {"name": "amount", "type": "number", "required": True}], "primary_key": ["region"]}
    _core_ok(core, "dataset-contract-register", {"root": str(root), "contract": sc, "confirm": True, "at": AT})
    _import(core, root, text="region,amount\neast,10.5\nwest,20\n", contract_id="small_contract", slot="small", source_name="small.csv")
    small_binding = {"schema": "nf-dataset-binding/1", "id": "b_small", "slot": "small", "target": {"kind": "text", "ref": "body:p"},
                     "scope": {"columns": ["region", "amount"], "rows": {"mode": "all"}}, "template": "{region}:{amount}"}

    def _binding_resolve_small_round() -> list[float]:
        inner = []
        for _ in range(5):
            t0 = time.perf_counter()
            c = _core_ok(core, "dataset-binding-validate", {"root": str(root), "binding": small_binding})
            inner.append(time.perf_counter() - t0)
            assert c["valid"] is True and c["resolved"]["text"] == "east:10.5\nwest:20"
        return inner

    perf_results += perf_gate.measure(_binding_resolve_small_round, [
        {"id": "v6_22.binding_resolve_small.p95", "budget_ms": 50.0, "metric": "p95"},
    ], unit="s")
    bp95 = perf_results[-1].measured_ms / 1000.0

    def _slot_show_round() -> list[float]:
        inner = []
        for _ in range(5):
            t0 = time.perf_counter()
            sres = _core_ok(core, "dataset-slot-show", {"root": str(root), "slot": "big"})
            inner.append(time.perf_counter() - t0)
            assert sres["found"] is True
        return inner

    perf_results += perf_gate.measure(_slot_show_round, [
        {"id": "v6_22.slot_show_10k.p95", "budget_ms": 100.0, "metric": "p95"},
    ], unit="s")
    slot_p95 = perf_results[-1].measured_ms / 1000.0

    huge = "x" * (32 * 1024 * 1024 + 16)
    env = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "big_contract", "text": huge, "format": "csv", "source_name": "huge.csv"})
    assert env["valid"] is False and any(i["code"] == "NF-DS-014" for i in env["issues"])
    too_many = "id,region,amount,qty,note\n" + "1,r,1,1,n\n" * 200001
    env = _core_ok(core, "dataset-validate", {"root": str(root), "contract_id": "big_contract", "text": too_many, "format": "csv", "source_name": "rows.csv"})
    assert env["valid"] is False and any(i["code"] == "NF-DS-014" for i in env["issues"])
    print("PERF V6-22: validate_p95=%.3fs import=%.3fs verify_p95=%.3fs binding_p95=%.3fs binding10k_p95=%.3fs slot_p95=%.3fs" % (p95, t_import, vp95, bp95, bp95_10k, slot_p95))
    perf_gate.enforce(perf_results)

def test_s2_v6_05_can_build_and_v6_16_lock_carry_dataset_digests(core, tmp_path) -> None:
    root = _setup_root(core, tmp_path)
    imp = _import(core, root)
    shown = _core_ok(core, "dataset-show", {"root": str(root), "id": imp["id"]})["dataset"]
    patch = {
        "inputs": [{"slot": "SLT-01", "uri": "nf://dataset/" + imp["id"], "digest": imp["dataset_digest"], "kind": "dataset"}],
        "recipe": {"id": "rcp", "version": "1.0.0", "digest": "b" * 64},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "g-1", "mode": "block"}],
    }
    order = _core_ok(core, "order-new", {"legacy": True, "id": "po_ds-0001", "title": "数据槽位单", "at": AT, "patch": patch})["order"]
    plan = {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                   "module": "m", "weight": 40, "inputs": ["SLT-01"], "outputs": ["out"], "inputs_digest": "a" * 64}],
        "modules": [{"id": "m", "version": "1.0.0"}],
        "assets": [{"key": "a-1"}],
        "slots": ["SLT-01"],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
        "digest": "3f" * 32,
    }
    inv = {
        "schema": "nf-can-build-inventory/1", "source": "acceptance", "packs": [],
        "modules": [{"id": "m", "version": "1.0.0", "provides": ["SLT-01"], "cost": 1}],
        "assets": [{"key": "a-1"}], "gates": [{"id": "g-1"}],
        "recipes": [{"id": "rcp", "version": "1.0.0", "digest": "b" * 64}], "budget": 5,
    }
    # 1) kind=dataset input without datasets[] -> fail-closed blocker (dataset_missing)
    cb0 = _core_ok(core, "order-can-build", {"order": order, "plan": plan, "inventory": inv})
    _validate("nf-can-build", cb0)
    assert cb0["verdict"] == "cannot_build", cb0["reasons"]
    b0 = [b for b in cb0["blockers"] if "req:input:SLT-01" in b["requirements"]][0]
    assert b0["reason_code"] == "dataset_missing" and b0["kind"] == "missing_input", b0
    assert any(f["action"] == "bind_input" for f in b0["fix_options"])
    # 2) with the real dataset in datasets[] -> can_build; evidence carries dataset/schema/rows digests
    cb1 = _core_ok(core, "order-can-build", {"order": order, "plan": plan, "inventory": inv, "datasets": [shown]})
    assert cb1["verdict"] == "can_build", cb1["reasons"]
    r1 = [r for r in cb1["requirements"] if r["id"] == "req:input:SLT-01"][0]
    assert r1["status"] == "met"
    detail = r1["evidence"]["detail"]
    assert imp["dataset_digest"] in detail and imp["schema_digest"] in detail and imp["rows_digest"] in detail, detail
    # 3) tampered dataset digest in datasets[] -> blocker dataset_invalid
    bad_ds = copy.deepcopy(shown)
    bad_ds["rows"][0]["amount"] = 1
    cb2 = _core_ok(core, "order-can-build", {"order": order, "plan": plan, "inventory": inv, "datasets": [bad_ds]})
    assert cb2["verdict"] == "cannot_build"
    b2 = [b for b in cb2["blockers"] if "req:input:SLT-01" in b["requirements"]][0]
    assert b2["reason_code"] == "dataset_invalid", b2
    # 4) run-lock-build optional datasets[] -> nf-run-lock.datasets[] + lock_digest changes; verify passes
    lock_plain = _core_ok(core, "run-lock-build", {"order": order, "plan": plan, "at": AT})
    lock_ds = _core_ok(core, "run-lock-build", {"order": order, "plan": plan, "datasets": [shown], "at": AT})
    _validate("nf-run-lock", lock_ds)
    assert "datasets" not in lock_plain
    assert lock_ds["datasets"][0]["dataset_digest"] == imp["dataset_digest"]
    assert lock_ds["datasets"][0]["schema_digest"] == imp["schema_digest"]
    assert lock_ds["datasets"][0]["rows_digest"] == imp["rows_digest"]
    assert lock_ds["datasets"][0]["slot"] == "sales" and lock_ds["datasets"][0]["id"] == imp["id"]
    assert lock_ds["lock_digest"] != lock_plain["lock_digest"]
    v = _core_ok(core, "run-lock-verify", {"lock": lock_ds})
    assert v["ok"] is True, v
    # tampering datasets[] digest breaks lock_digest verify
    bad_lock = copy.deepcopy(lock_ds)
    bad_lock["datasets"][0]["rows_digest"] = "0" * 64
    vb = _core_ok(core, "run-lock-verify", {"lock": bad_lock})
    assert vb["ok"] is False

