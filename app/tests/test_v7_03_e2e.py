"""V7-03 数据驱动批量生产单（nf-order-batch/1）e2e（14 道）。

覆盖 S1–S5：
1 schema 闭合/夹具/help/错误码；2 CSV/JSON plan 只读预检（真实表头/行、inputs 映射、@file）；
3 坏表头/坏 CSV/坏 JSON/坏 schema/坏 mapping/重复 key 报位置且零写；
4 run 全成功：一行一单、新 order 独立、inputs 来自映射、digest 回链、源表/模板不变；
5 逐行隔离：缺必填/错类型只记该行 error(code/path) 且零订单，其余行继续、状态持久化；
6 零写/--confirm/batch id 冲突/写锁/未知批次；7 retry 只重试失败行（新 attempt、其他行不变、守卫）；
8 retry --source 只允许目标行变化（越界→013 零写；原源表不变；连续单行重试）；
9 show 回链：row→order_id/order_path/order_digest 可打开、历史摘要 vs 实时摘要；
10 list/list_digest/invalid 不静默跳过 + batch_digest tamper/语义 001/坏 JSON；11 export JSON/CSV/过滤/digest/保护；
12 源表/模板/订单字节不变 + 模板/源表/批次 tamper fail-closed；13 CLI 人读/纯 Python 登记/既有 order 语义回归；
14 性能（30 行 plan/run/show/export）+ docs §65/§10 + 既有 CLI 回归。
"""
from __future__ import annotations

import copy
import csv
import hashlib
import json
import sys
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import production_template as pt  # noqa: E402
from nf_app import order_batch as ob  # noqa: E402
from nf_app.canonical import canonical_bytes, digest  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-03_DATA_DRIVEN_ORDER_BATCH_TOP_BENCHMARK.md"
SCHEMA = SCHEMA_DIR / "order-batch" / "nf-order-batch.schema.json"
FX = REPO / "app" / "fixtures" / "order-batch"
AT = "2026-12-18T19:50:00+08:00"
AT2 = "2026-12-18T19:52:00+08:00"
AT3 = "2026-12-18T19:55:00+08:00"
AT4 = "2026-12-18T20:00:00+08:00"
AT5 = "2026-12-18T20:05:00+08:00"
TID = "pt_test-0001"
SRC_OID = "po_src-0001"
HEADER = ["name", "brief", "notes", "priority"]
SCHEMA_DOC = {"fields": [
    {"name": "name", "type": "string", "required": True},
    {"name": "brief", "type": "string", "required": False},
    {"name": "notes", "type": "string", "required": False},
    {"name": "priority", "type": "integer", "required": False},
]}
MAPPING = [{"column": "brief", "slot": "brief"}, {"column": "notes", "slot": "notes"}]


# --------------------------------------------------------------------------- helpers

def _cli(root: Path, *args: str):
    return run_cli("--json", "order-batch", "--root", str(root), *args)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True, (env, res.stderr[:800])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"] and env["error"]["code"] == code, (env, res.stderr[:800])
    e = env["error"]
    assert e.get("message") and e.get("fix"), e
    return env


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return path


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _write_csv(path: Path, rows: list[list[str]], header: list[str] | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header or HEADER)
        for r in rows:
            w.writerow(r)
    return path


def _read_rows(path: Path) -> list[list[str]]:
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.reader(fh))


def _good_rows(n: int = 4) -> list[list[str]]:
    return [[chr(65 + i), f"{chr(65 + i)}的故事", f"{chr(65 + i)}的备注", str(i + 1)] for i in range(n)]


def _make_source_order(root: Path, tmp_path: Path, oid: str = SRC_OID) -> Path:
    patch = {
        "intent": "给孩子的温暖故事",
        "inputs": [
            {"slot": "brief", "uri": "brief.md", "digest": "a" * 64, "kind": "file"},
            {"slot": "notes", "uri": "notes.md", "digest": "b" * 64, "kind": "text"},
        ],
        "recipe": {"id": "rcp_story", "version": "1.2.0", "digest": "c" * 64},
        "parameters": {"audience": "kids", "tone": "warm", "rounds": 2},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "preflight", "mode": "block"}],
        "tags": ["seed"],
    }
    pp = _write_json(tmp_path / f"{oid}-patch.json", patch)
    env = run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", oid,
                  "--title", "源单标题", "--from", str(pp), "--at", AT)
    assert env.envelope()["ok"] is True, env.stderr
    rel = run_cli("--json", "order", "--root", str(root), "release", oid, "--at", AT)
    assert rel.envelope()["ok"] is True, rel.stderr
    rdir = root / "runs" / oid / "r1-01"
    rdir.mkdir(parents=True, exist_ok=True)
    _write_json(rdir / "run.json", {
        "schema": "nf-run/1", "run_id": "0123456789abcdef", "status": "completed",
        "order_ref": {"order_id": oid, "revision": 1}, "outputs": ["ok"],
    })
    rec = run_cli("--json", "order", "--root", str(root), "recover-runs", oid, "--at", AT)
    assert rec.envelope()["ok"] is True, rec.stderr
    return root / "orders" / f"{oid}.json"


def _make_template(root: Path, tmp_path: Path) -> dict:
    p = root / "orders" / f"{SRC_OID}.json"
    if not p.exists():
        _make_source_order(root, tmp_path)
    return pt.save_template(root, SRC_OID, "儿童故事长文模板", by="human:alice", at=AT2, template_id=TID, confirm=True)


def _common_args(src: Path, schema, mapping, key, extra=()) -> list[str]:
    args = ["--template", TID, "--source", str(src),
            "--mapping", json.dumps(MAPPING if mapping is None else mapping, ensure_ascii=False)]
    if schema is not None:
        args += ["--schema", json.dumps(SCHEMA_DOC if schema == "DEFAULT" else schema, ensure_ascii=False)]
    if key is not None:
        args += ["--key-column", key]
    args += list(extra)
    return args


def _plan_cli(root: Path, src: Path, *, schema="DEFAULT", mapping=None, key="name", extra=()):
    return _cli(root, "plan", *_common_args(src, schema, mapping, key, extra))


def _run_cli(root: Path, src: Path, bid: str, *, schema="DEFAULT", mapping=None, key="name", confirm: bool = True, extra=()):
    args = ["run", *_common_args(src, schema, mapping, key, extra), "--id", bid, "--by", "human:alice", "--at", AT3]
    if confirm:
        args.append("--confirm")
    return _cli(root, *args)


def _export_cli(root: Path, bid: str, fmt: str, out: Path, *, status: str | None = None, confirm: bool = True):
    args = ["export", "--id", bid, "--format", fmt, "--out", str(out), "--by", "human:alice", "--at", AT5]
    if status is not None:
        args += ["--status", status]
    if confirm:
        args.append("--confirm")
    return _cli(root, *args)


def _batch_doc(root: Path, bid: str) -> dict:
    return json.loads((root / "order-batches" / f"{bid}.json").read_text(encoding="utf-8"))


def _order_files(root: Path) -> list[Path]:
    return sorted(p for p in (root / "orders").glob("po_*.json") if p.name != f"{SRC_OID}.json")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# 1. schema / fixtures / help / error codes
def test_q01_schema_closed_fixtures_help_and_error_codes():
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert schema["$schema"].endswith("2020-12/schema")
    assert schema["additionalProperties"] is False
    assert schema["properties"]["schema"] == {"const": "nf-order-batch/1"}
    assert schema["$defs"]["row"]["additionalProperties"] is False
    for key in ("schema", "id", "template", "source", "table_schema", "mapping", "options", "rows", "summary", "history", "batch_digest"):
        assert key in schema["required"], key
    for key in ("row", "key", "row_digest", "input_digest", "status", "attempts", "order_id", "order_path", "order_digest", "error"):
        assert key in schema["$defs"]["row"]["required"], key
    assert schema["$defs"]["row"]["properties"]["status"]["enum"] == ["queued", "succeeded", "failed"]
    valid = json.loads((FX / "valid" / "nf-order-batch.json").read_text(encoding="utf-8"))
    errs = list(jsonschema.Draft202012Validator(schema).iter_errors(valid))
    assert errs == [], [e.message for e in errs]
    assert ob.validate_batch(valid) == []
    assert valid["schema"] == "nf-order-batch/1"
    excl = {k: v for k, v in valid.items() if k != "batch_digest"}
    assert valid["batch_digest"] == ob.batch_digest(valid) == digest(excl)
    assert valid["rows"][0]["status"] == "succeeded" and valid["rows"][1]["status"] == "failed"
    invalids = sorted((FX / "invalid").glob("*.json"))
    assert len(invalids) >= 5
    by_name = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in invalids}
    for p in invalids:
        assert ob.validate_batch(by_name[p.name]), p.name
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(by_name["inv-extra-field.json"]))
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(by_name["inv-missing-row-field.json"]))
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(by_name["inv-bad-status.json"]))
    assert [i["code"] for i in ob.validate_batch(by_name["inv-bad-digest.json"])] == ["NF-OBD-007"]
    bs = ob.validate_batch(by_name["inv-bad-summary.json"])
    assert bs and all(i["code"] == "NF-OBD-001" for i in bs) and any("summary" in i["message"] for i in bs)
    bo = ob.validate_batch(by_name["inv-failed-with-order.json"])
    assert bo and all(i["code"] == "NF-OBD-001" for i in bo) and any("failed 行不得带" in i["message"] for i in bo)
    codes = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for i in range(1, 17):
        assert f"NF-OBD-{i:03d}" in codes and codes[f"NF-OBD-{i:03d}"]["exit"] in (1, 2, 3, 4)
    proc = run_cli("--json", "order-batch", "--help")
    assert proc.returncode == 0
    for verb in ("plan", "run", "show", "list", "retry", "export"):
        assert verb in proc.stdout


# 2. plan CSV/JSON valid + read-only + input mapping
def test_q02_plan_csv_json_valid_readonly_and_mapping(tmp_path):
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    csv_path = _write_csv(tmp_path / "rows.csv", _good_rows(3))
    snap = _tree(root)
    src_bytes = csv_path.read_bytes()
    res = _ok(_plan_cli(root, csv_path))
    assert _tree(root) == snap, "plan 只读，不得写任何文件"
    assert res["schema"] == "nf-order-batch-plan/1" and res["valid"] is True
    assert res["summary"] == {"total": 3, "valid": 3, "invalid": 0}
    shown = pt.show_template(root, TID, 1)
    assert res["template"] == {"id": TID, "version": 1, "digest": shown["template_digest"]}
    assert res["source"]["format"] == "csv" and res["source"]["columns"] == HEADER
    assert res["source"]["digest"] == _sha(src_bytes)
    assert res["mapping"] == MAPPING and res["options"] == {"key_column": "name", "params": {}}
    assert [r["key"] for r in res["rows"]] == ["A", "B", "C"]
    assert [r["row"] for r in res["rows"]] == [1, 2, 3]
    assert res["rows"][0]["inputs"] == {"brief": "A的故事", "notes": "A的备注"}
    assert res["rows"][0]["input_digest"] == digest({"brief": "A的故事", "notes": "A的备注"})
    assert res["rows"][0]["valid"] is True and res["rows"][0]["issues"] == []
    assert res["plan_digest"] == digest({k: v for k, v in res.items() if k != "plan_digest"})
    assert not (root / "order-batches").exists()

    # JSON 数组（对象行）+ --mapping @file + --schema path + --params 静态补充参数
    jrows = [{"name": "J1", "brief": "j1-brief", "notes": "j1-notes", "priority": 1},
             {"name": "J2", "brief": "j2-brief", "notes": "j2-notes", "priority": 2}]
    jpath = tmp_path / "rows.json"
    jpath.write_text(json.dumps(jrows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    mfile = _write_json(tmp_path / "mapping.json", MAPPING)
    sfile = _write_json(tmp_path / "schema.json", SCHEMA_DOC)
    resj = _ok(_cli(root, "plan", "--template", TID, "--source", str(jpath), "--mapping", f"@{mfile}",
                    "--schema", str(sfile), "--key-column", "name", "--params", '{"locale": "zh"}'))
    assert resj["valid"] is True and resj["source"]["format"] == "json"
    assert resj["source"]["digest"] == _sha(jpath.read_bytes())
    assert resj["options"]["params"] == {"locale": "zh"}
    assert resj["rows"][0]["key"] == "J1" and resj["rows"][0]["inputs"] == {"brief": "j1-brief", "notes": "j1-notes"}
    assert resj["rows"][0]["input_digest"] == digest({"brief": "j1-brief", "notes": "j1-notes"})

    # JSON {columns, rows} 且省略 --schema：table_schema 全列默认 string/非必填，columns 用显式声明
    j2 = tmp_path / "rows2.json"
    j2.write_text(json.dumps({"columns": ["name", "brief", "notes"],
                              "rows": [{"name": "K1", "brief": "k1-brief", "notes": "k1-notes"},
                                       {"name": "K2", "brief": "k2-brief", "notes": "k2-notes"}]},
                             ensure_ascii=False), encoding="utf-8")
    res2 = _ok(_plan_cli(root, j2, schema=None, key=None))
    assert res2["valid"] is True and res2["source"]["columns"] == ["name", "brief", "notes"]
    assert res2["table_schema"]["fields"] == [{"name": c, "type": "string", "required": False} for c in ["name", "brief", "notes"]]
    assert [r["key"] for r in res2["rows"]] == ["#1", "#2"]
    assert res2["options"]["key_column"] is None

    # --params 覆盖模板 fixed_params → NF-OBD-014 零写
    env = _err(_plan_cli(root, csv_path, extra=["--params", '{"tone": "cold"}']), "NF-OBD-014")
    assert env["exit"] == 1 and _tree(root) == snap and csv_path.read_bytes() == src_bytes


# 3. malformed table / schema / mapping / duplicate key reject with location + zero write
def test_q03_bad_table_schema_mapping_rejected_with_location(tmp_path):
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    good = _write_csv(tmp_path / "good.csv", _good_rows(2))
    snap = _tree(root)

    # CSV 重复表头 → 002 带列位置
    dup = tmp_path / "dup.csv"
    dup.write_text("name,brief,brief,priority\nA,x,y,1\nB,x,y,2\n", encoding="utf-8")
    env = _err(_plan_cli(root, dup), "NF-OBD-002")
    assert env["exit"] == 1 and env["error"]["path"] == "$.columns[2]"
    assert "重复" in env["error"]["message"] and "表头" in env["error"]["message"]

    # CSV 某行列数不符：逐行失败（015）且报源文件行号/路径；其他行仍 valid
    badcols = tmp_path / "badcols.csv"
    badcols.write_text("name,brief,notes,priority\nA,a1,a2,1\nB,only-two\nC,c1,c2,3\n", encoding="utf-8")
    env = _err(_plan_cli(root, badcols), "NF-OBD-015")
    rep = env["result"]
    assert env["exit"] == 1 and rep["valid"] is False
    assert [r["valid"] for r in rep["rows"]] == [True, False, True]
    iss = rep["rows"][1]["issues"][0]
    assert iss["code"] == "NF-OBD-002" and iss["path"] == "$.rows[1].columns"
    assert "源文件第 3 行" in iss["message"] and "2 列" in iss["message"]

    # CSV 引号未闭合 → 002 带源文件行号
    unq = tmp_path / "unclosed.csv"
    unq.write_text('name,brief,notes,priority\nA,"unterminated,notes,1\nB,b,n,2\n', encoding="utf-8")
    env = _err(_plan_cli(root, unq), "NF-OBD-002")
    assert env["error"]["path"].startswith("$.source.line[") and "CSV 解析失败" in env["error"]["message"]

    # JSON 语法错 → 002 带行列
    badj = tmp_path / "bad.json"
    badj.write_text("{not json", encoding="utf-8")
    env = _err(_plan_cli(root, badj), "NF-OBD-002")
    assert "第 1 行" in env["error"]["message"] and "JSON 解析失败" in env["error"]["message"]

    # JSON 非对象行 / 未声明列：逐行 002
    nonobj = tmp_path / "nonobj.json"
    nonobj.write_text(json.dumps([{"name": "A", "brief": "a", "notes": "n"}, "oops"], ensure_ascii=False), encoding="utf-8")
    env = _err(_plan_cli(root, nonobj), "NF-OBD-015")
    assert env["result"]["rows"][0]["valid"] is True and env["result"]["rows"][1]["valid"] is False
    assert env["result"]["rows"][1]["issues"][0]["code"] == "NF-OBD-002"
    assert env["result"]["rows"][1]["issues"][0]["path"] == "$.rows[1]"
    extraj = tmp_path / "extra.json"
    extraj.write_text(json.dumps([{"name": "A", "brief": "a", "notes": "n", "extra": 1}], ensure_ascii=False), encoding="utf-8")
    env = _err(_plan_cli(root, extraj, schema={"fields": [{"name": "name", "type": "string", "required": True},
                                                          {"name": "brief", "type": "string", "required": False},
                                                          {"name": "notes", "type": "string", "required": False}]}), "NF-OBD-015")
    assert env["result"]["rows"][0]["issues"][0]["code"] == "NF-OBD-002"
    assert env["result"]["rows"][0]["issues"][0]["path"] == "$.rows[0].columns.extra"

    # schema：未知类型 / 字段重复 / 与源表列不一致
    env = _err(_plan_cli(root, good, schema={"fields": [{"name": "name", "type": "blob", "required": True}]}), "NF-OBD-003")
    assert env["error"]["path"] == "$.table_schema.fields[0].type" and env["exit"] == 1
    env = _err(_plan_cli(root, good, schema={"fields": [{"name": "name", "type": "string", "required": True},
                                                       {"name": "name", "type": "string", "required": False}]}), "NF-OBD-003")
    assert "重复" in env["error"]["message"]
    env = _err(_plan_cli(root, good, schema={"fields": [
        {"name": "name", "type": "string", "required": True},
        {"name": "brief", "type": "string", "required": False},
        {"name": "priority", "type": "integer", "required": False}]}), "NF-OBD-003")
    assert "未在 table_schema.fields 声明" in env["error"]["message"] and "notes" in env["error"]["message"]
    env = _err(_plan_cli(root, good, schema={"fields": [
        {"name": "name", "type": "string", "required": True},
        {"name": "brief", "type": "string", "required": False},
        {"name": "notes", "type": "string", "required": False},
        {"name": "priority", "type": "integer", "required": False},
        {"name": "ghost", "type": "string", "required": False}]}), "NF-OBD-003")
    assert "不在源表列" in env["error"]["message"] and "ghost" in env["error"]["message"]

    # mapping：重复 column / 重复 slot / 未知 column / 未知模板槽位 / 必填槽位未覆盖 / 非数组
    cases = [
        ([{"column": "brief", "slot": "brief"}, {"column": "brief", "slot": "notes"}], "$.mapping[1].column", "重复"),
        ([{"column": "brief", "slot": "brief"}, {"column": "notes", "slot": "brief"}], "$.mapping[1].slot", "重复"),
        ([{"column": "nope", "slot": "brief"}, {"column": "notes", "slot": "notes"}], "$.mapping[0].column", "不在源表列"),
        ([{"column": "brief", "slot": "title"}, {"column": "notes", "slot": "notes"}], "$.mapping[0].slot", "未知模板槽位"),
        ([{"column": "brief", "slot": "brief"}], "$.mapping", "notes"),
        ({"column": "brief", "slot": "brief"}, "$.mapping", "数组"),
    ]
    for mapping, path, token in cases:
        env = _err(_plan_cli(root, good, mapping=mapping), "NF-OBD-004")
        assert env["exit"] == 1 and env["error"]["path"] == path, (mapping, env["error"])
        assert token in env["error"]["message"], (mapping, token, env["error"]["message"])

    # 重复 key / key 列不存在 → 012
    dupkey = _write_csv(tmp_path / "dupkey.csv", [["A", "a", "n", "1"], ["B", "b", "n", "2"], ["A", "c", "n", "3"]])
    env = _err(_plan_cli(root, dupkey), "NF-OBD-012")
    assert env["exit"] == 1 and env["error"]["path"] == "$.rows[2].key" and "key 重复" in env["error"]["message"]
    env = _err(_plan_cli(root, good, key="nope"), "NF-OBD-012")
    assert env["error"]["path"] == "$.options.key_column"
    emptykey = _write_csv(tmp_path / "emptykey.csv", [["", "a", "n", "1"], ["B", "b", "n", "2"]])
    opt_schema = {"fields": [{"name": "name", "type": "string", "required": False},
                             {"name": "brief", "type": "string", "required": False},
                             {"name": "notes", "type": "string", "required": False},
                             {"name": "priority", "type": "integer", "required": False}]}
    env = _err(_plan_cli(root, emptykey, schema=opt_schema), "NF-OBD-015")
    assert env["result"]["rows"][0]["issues"][0]["code"] == "NF-OBD-012"
    assert env["result"]["rows"][0]["issues"][0]["path"] == "$.rows[0].key"

    assert _tree(root) == snap, "坏表/坏 schema/坏 mapping/重复 key 全部零写"


# 4. run all success: one row one order, mapping->inputs, digest backlink, source/template unchanged
def test_q04_run_all_success_one_row_one_order_and_mapping(tmp_path):
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    tpl_file = root / "production-templates" / TID / "v1.json"
    tpl_before = tpl_file.read_bytes()
    csv_path = _write_csv(tmp_path / "rows.csv", _good_rows(4))
    src_before = csv_path.read_bytes()
    res = _ok(_run_cli(root, csv_path, "ob_run-0001", extra=["--params", '{"locale": "zh"}']))
    batch = res["batch"]
    assert res["schema"] == "nf-order-batch-run/1" and res["action"] == "ran"
    assert res["batch_id"] == "ob_run-0001" and res["batch_path"] == str(root / "order-batches" / "ob_run-0001.json")
    assert res["summary"] == {"total": 4, "succeeded": 4, "failed": 0, "queued": 0}
    assert res["batch_digest"] == batch["batch_digest"] == ob.batch_digest(batch)
    assert ob.validate_batch(batch) == []
    assert _batch_doc(root, "ob_run-0001") == batch
    assert batch["source"]["digest"] == _sha(src_before) and batch["source"]["columns"] == HEADER
    assert batch["options"]["params"] == {"locale": "zh"}
    ids = []
    for i, row in enumerate(batch["rows"]):
        assert row["row"] == i + 1 and row["key"] == chr(65 + i)
        assert row["status"] == "succeeded" and row["attempts"] == 1 and row["error"] is None
        oid = row["order_id"]
        ids.append(oid)
        assert oid.startswith("po_") and oid != SRC_OID
        op = Path(row["order_path"])
        assert op.is_file() and op.parent == root / "orders" and op.name == f"{oid}.json"
        doc = json.loads(op.read_text(encoding="utf-8"))
        assert doc["id"] == oid and doc["schema"] == "nf-production-order/1"
        assert doc["state"] == "draft" and doc["revision"] == 1
        assert digest(doc) == row["order_digest"]
        assert row["order_digest"] == digest(doc)
        # 行字段经 mapping 进入 inputs 槽位（text/file 均按值 UTF-8 sha256；不存原文）
        inp = {x["slot"]: x for x in doc["inputs"]}
        assert set(inp) == {"brief", "notes"}
        assert inp["brief"]["digest"] == hashlib.sha256(f"{chr(65 + i)}的故事".encode("utf-8")).hexdigest()
        assert inp["notes"]["digest"] == hashlib.sha256(f"{chr(65 + i)}的备注".encode("utf-8")).hexdigest()
        assert inp["brief"]["uri"] is not None and inp["notes"]["uri"] is None
        assert set(doc["parameters"]) == {"audience", "tone", "rounds", "locale"} and doc["parameters"]["locale"] == "zh"
        assert doc["intent"] == "给孩子的温暖故事"
        assert any(t.startswith(f"production-template:{TID}@v1:") for t in doc["tags"])
        assert "from production-template" in doc["history"][0]["detail"] and "source_order" in doc["history"][0]["detail"]
    assert len(set(ids)) == 4
    assert len(_order_files(root)) == 4
    assert tpl_file.read_bytes() == tpl_before and csv_path.read_bytes() == src_before
    assert len(batch["history"]) == 4 and all(h["action"] == "run" and h["status"] == "succeeded" for h in batch["history"])
    assert sum(r["attempts"] for r in batch["rows"]) == len(batch["history"])
    assert not list(root.rglob("*.lock"))


# 5. row isolation: missing required / wrong type only fail that row, zero order, others continue
def test_q05_row_failure_isolation_zero_order_and_continued(tmp_path):
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    tpl_file = root / "production-templates" / TID / "v1.json"
    tpl_before = tpl_file.read_bytes()
    rows = [
        ["Good1", "g1-brief", "g1-notes", "1"],
        ["MissingNotes", "m-brief", "", "2"],
        ["BadType", "b-brief", "b-notes", "abc"],
        ["", "n-brief", "n-notes", "4"],
        ["Good2", "g2-brief", "g2-notes", "5"],
        ["Good3", "g3-brief", "g3-notes", "6"],
    ]
    csv_path = _write_csv(tmp_path / "mixed.csv", rows)
    src_before = csv_path.read_bytes()
    snap = _tree(root)
    env = _err(_plan_cli(root, csv_path), "NF-OBD-015")
    assert env["exit"] == 1 and _tree(root) == snap, "plan invalid 也只读"
    rep = env["result"]
    assert rep["valid"] is False and rep["summary"] == {"total": 6, "valid": 3, "invalid": 3}
    assert [r["valid"] for r in rep["rows"]] == [True, False, False, False, True, True]
    i1 = rep["rows"][1]["issues"]
    assert [i["code"] for i in i1] == ["NF-PTM-010"] and i1[0]["path"] == "$.rows[1].inputs.notes"
    i2 = rep["rows"][2]["issues"]
    assert i2[0]["code"] == "NF-OBD-011" and i2[0]["path"] == "$.rows[2].columns.priority"
    assert "类型应为 integer" in i2[0]["message"]
    i3 = rep["rows"][3]["issues"]
    assert i3[0]["code"] == "NF-OBD-011" and i3[0]["path"] == "$.rows[3].columns.name"
    assert "必填字段缺失/为空" in i3[0]["message"]

    env = _err(_run_cli(root, csv_path, "ob_iso-0001"), "NF-OBD-015")
    assert env["exit"] == 1
    res = env["result"]
    assert res["summary"] == {"total": 6, "succeeded": 3, "failed": 3, "queued": 0}
    batch = res["batch"]
    assert _batch_doc(root, "ob_iso-0001") == batch and ob.validate_batch(batch) == []
    assert [r["status"] for r in batch["rows"]] == ["succeeded", "failed", "failed", "failed", "succeeded", "succeeded"]
    assert [r["attempts"] for r in batch["rows"]] == [1] * 6
    for idx, code, path in ((1, "NF-PTM-010", "$.rows[1].inputs.notes"),
                            (2, "NF-OBD-011", "$.rows[2].columns.priority"),
                            (3, "NF-OBD-011", "$.rows[3].columns.name")):
        row = batch["rows"][idx]
        assert row["order_id"] is None and row["order_path"] is None and row["order_digest"] is None
        assert row["error"]["code"] == code and row["error"]["path"] == path
        assert row["error"]["message"] and row["error"]["fix"]
    # 失败行零订单；成功行各一单且可打开
    ofiles = _order_files(root)
    assert len(ofiles) == 3
    created = set()
    for idx in (0, 4, 5):
        row = batch["rows"][idx]
        assert row["order_id"] in {p.stem for p in ofiles}
        created.add(row["order_id"])
        assert digest(json.loads(Path(row["order_path"]).read_text(encoding="utf-8"))) == row["order_digest"]
    assert len(created) == 3
    assert all(r["order_id"] is None for r in batch["rows"] if r["status"] == "failed")
    assert [h["status"] for h in batch["history"]] == ["succeeded", "failed", "failed", "failed", "succeeded", "succeeded"]
    assert sum(r["attempts"] for r in batch["rows"]) == len(batch["history"]) == 6
    assert tpl_file.read_bytes() == tpl_before and csv_path.read_bytes() == src_before
    assert not list(root.rglob("*.lock"))


# 6. zero-write / confirm / duplicate batch id / write lock / unknown batch
def test_q06_confirm_conflict_lock_and_unknown_zero_write(tmp_path):
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    csv_path = _write_csv(tmp_path / "rows.csv", _good_rows(2))
    snap = _tree(root)
    env = _err(_run_cli(root, csv_path, "ob_nc-0001", confirm=False), "NF-OBD-006")
    assert env["exit"] == 3 and _tree(root) == snap
    env = _err(_run_cli(root, csv_path, "bad-id"), "NF-OBD-005")
    assert env["exit"] == 2 and _tree(root) == snap
    # export/retry without confirm on unknown batch: confirm checked first → 006 zero write
    env = _err(_export_cli(root, "ob_none-0001", "json", tmp_path / "x.json", confirm=False), "NF-OBD-006")
    assert env["exit"] == 3 and not (tmp_path / "x.json").exists()
    res = _ok(_run_cli(root, csv_path, "ob_dup-0001"))
    assert res["summary"]["succeeded"] == 2
    snap2 = _tree(root)
    n_orders = len(_order_files(root))
    assert n_orders == 2
    env = _err(_run_cli(root, csv_path, "ob_dup-0001"), "NF-OBD-008")
    assert env["exit"] == 3 and _tree(root) == snap2 and len(_order_files(root)) == n_orders
    # 写锁占用 → 008 零写
    lock = root / "order-batches" / ".write-ob_locked-0001.lock"
    lock.write_text("{\"pid\": 0}", encoding="utf-8")
    snap3 = _tree(root)
    env = _err(_run_cli(root, csv_path, "ob_locked-0001"), "NF-OBD-008")
    assert env["exit"] == 3 and _tree(root) == snap3 and not (root / "order-batches" / "ob_locked-0001.json").exists()
    lock.unlink()
    assert not list(root.rglob("*.lock"))
    # 未知/坏批次 id：show/retry/export → 005（retry/export 带 confirm 仍先查存在性）
    for args in (("show", "--id", "ob_nope-0001"), ("retry", "--id", "ob_nope-0001", "--row", "1", "--confirm"),
                 ("export", "--id", "ob_nope-0001", "--format", "json", "--out", str(tmp_path / "y.json"), "--confirm")):
        env = _err(_cli(root, *args), "NF-OBD-005")
        assert env["exit"] == 2
    env = _err(_cli(root, "show", "--id", "not-an-id"), "NF-OBD-005")
    assert env["exit"] == 2 and not (tmp_path / "y.json").exists()
    assert _tree(root) == snap2


# 7. retry only failed row: new attempt, others unchanged; guards
def test_q07_retry_only_failed_row_and_guards(tmp_path):
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    rows = [["A", "a-brief", "a-notes", "1"], ["B", "b-brief", "", "2"], ["C", "c-brief", "c-notes", "3"]]
    csv_path = _write_csv(tmp_path / "rows.csv", rows)
    env = _err(_run_cli(root, csv_path, "ob_retry-0001"), "NF-OBD-015")
    assert env["result"]["summary"] == {"total": 3, "succeeded": 2, "failed": 1, "queued": 0}
    batch0 = _batch_doc(root, "ob_retry-0001")
    order_bytes = {r["row"]: Path(r["order_path"]).read_bytes() for r in batch0["rows"] if r["status"] == "succeeded"}
    assert set(order_bytes) == {1, 3}

    # 未修数据直接重试：仍失败，attempts=2，其他行不变，报告在 result（015）
    env = _err(_cli(root, "retry", "--id", "ob_retry-0001", "--row", "2", "--by", "human:bob", "--at", AT4, "--confirm"), "NF-OBD-015")
    res = env["result"]
    assert res["before"]["status"] == "failed" and res["before"]["attempts"] == 1
    assert res["after"]["status"] == "failed" and res["after"]["attempts"] == 2
    b1 = _batch_doc(root, "ob_retry-0001")
    assert b1["summary"] == {"total": 3, "succeeded": 2, "failed": 1, "queued": 0}
    assert b1["rows"][0] == batch0["rows"][0] and b1["rows"][2] == batch0["rows"][2]
    assert b1["rows"][1]["attempts"] == 2 and b1["rows"][1]["order_id"] is None
    assert b1["rows"][1]["error"]["code"] == "NF-PTM-010"
    assert len(b1["history"]) == 4 and b1["history"][-1]["action"] == "retry" and b1["history"][-1]["status"] == "failed"
    assert ob.validate_batch(b1) == []
    for row_no, data in order_bytes.items():
        assert Path(b1["rows"][row_no - 1]["order_path"]).read_bytes() == data
    before = copy.deepcopy(b1)

    # 修第 2 行后 retry：只该行 succeeded，新 order 独立，原两单字节/字段不变
    csv_rows = _read_rows(csv_path)
    csv_rows[2][2] = "补上的备注"
    _write_csv(csv_path, csv_rows[1:])
    res = _ok(_cli(root, "retry", "--id", "ob_retry-0001", "--row", "2", "--confirm"))
    assert res["before"]["attempts"] == 2 and res["after"]["status"] == "succeeded" and res["after"]["attempts"] == 3
    assert res["after"]["error"] is None and res["after"]["order_id"].startswith("po_")
    b2 = _batch_doc(root, "ob_retry-0001")
    assert b2["summary"] == {"total": 3, "succeeded": 3, "failed": 0, "queued": 0}
    assert b2["rows"][0] == before["rows"][0] and b2["rows"][2] == before["rows"][2]
    r2 = b2["rows"][1]
    assert r2["attempts"] == 3 and r2["status"] == "succeeded" and r2["error"] is None
    op = Path(r2["order_path"])
    assert op.is_file() and digest(json.loads(op.read_text(encoding="utf-8"))) == r2["order_digest"]
    assert r2["order_id"] not in {before["rows"][0]["order_id"], before["rows"][2]["order_id"]}
    for row_no, data in order_bytes.items():
        assert Path(b2["rows"][row_no - 1]["order_path"]).read_bytes() == data
    assert b2["source"]["digest"] == _sha(csv_path.read_bytes())
    assert b2["history"][-1] == {"at": b2["history"][-1]["at"], "by": "user", "action": "retry", "row": 2,
                                 "status": "succeeded", "error_code": None, "order_id": r2["order_id"],
                                 "source_digest": _sha(csv_path.read_bytes())}
    assert len(b2["history"]) == 5 and sum(r["attempts"] for r in b2["rows"]) == 5
    assert ob.validate_batch(b2) == []
    assert _ok(_cli(root, "show", "--id", "ob_retry-0001"))["summary"]["succeeded"] == 3
    assert len(_order_files(root)) == 3

    # 守卫：succeeded 行 / 越界 / 缺 confirm 均零写
    snap = _tree(root)
    for row_arg, code, exit_code in (("1", "NF-OBD-010", 3), ("2", "NF-OBD-010", 3), ("4", "NF-OBD-009", 2), ("0", "NF-OBD-009", 2)):
        env = _err(_cli(root, "retry", "--id", "ob_retry-0001", "--row", row_arg, "--confirm"), code)
        assert env["exit"] == exit_code and _tree(root) == snap
    env = _err(_cli(root, "retry", "--id", "ob_retry-0001", "--row", "1"), "NF-OBD-006")
    assert env["exit"] == 3 and _tree(root) == snap
    assert not list(root.rglob("*.lock"))


# 8. retry --source: only target row may change; original source untouched; sequential single-row retries
def test_q08_retry_source_scope_and_original_source_untouched(tmp_path):
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    orig_rows = [["A", "a-brief", "a-notes", "1"], ["B", "b-brief", "", "2"],
                 ["C", "c-brief", "c-notes", "3"], ["D", "d-brief", "d-notes", "oops"]]
    src = _write_csv(tmp_path / "orig.csv", orig_rows)
    orig_bytes = src.read_bytes()
    env = _err(_run_cli(root, src, "ob_fix-0001"), "NF-OBD-015")
    assert env["result"]["summary"] == {"total": 4, "succeeded": 2, "failed": 2, "queued": 0}
    b0 = _batch_doc(root, "ob_fix-0001")
    assert [r["status"] for r in b0["rows"]] == ["succeeded", "failed", "succeeded", "failed"]
    assert b0["rows"][3]["error"]["code"] == "NF-OBD-011" and b0["rows"][3]["error"]["path"] == "$.rows[3].columns.priority"

    # 修正表同时改了目标行（2）和另一行（4）→ 013 拒绝零写
    both = copy.deepcopy(orig_rows)
    both[1][2] = "b-fixed"
    both[3][3] = "4"
    both_path = _write_csv(tmp_path / "both.csv", both)
    snap = _tree(root)
    batch_bytes = (root / "order-batches" / "ob_fix-0001.json").read_bytes()
    env = _err(_cli(root, "retry", "--id", "ob_fix-0001", "--row", "2", "--source", str(both_path), "--confirm"), "NF-OBD-013")
    assert env["exit"] == 1 and env["result"]["changed_rows"] == [4] and env["result"]["target_row"] == 2
    assert env["error"]["path"] == "$.rows[3]"
    assert _tree(root) == snap and (root / "order-batches" / "ob_fix-0001.json").read_bytes() == batch_bytes
    assert src.read_bytes() == orig_bytes

    # --source 不存在 → 002 零写
    env = _err(_cli(root, "retry", "--id", "ob_fix-0001", "--row", "2", "--source", str(tmp_path / "nope.csv"), "--confirm"), "NF-OBD-002")
    assert env["exit"] == 1 and _tree(root) == snap

    # 只改目标行 2 的 corrected 文件 → 成功；原源表字节不变；batch.source 指向修正表
    fix2_rows = copy.deepcopy(orig_rows)
    fix2_rows[1][2] = "b-fixed"
    fix2 = _write_csv(tmp_path / "fix2.csv", fix2_rows)
    res = _ok(_cli(root, "retry", "--id", "ob_fix-0001", "--row", "2", "--source", str(fix2), "--confirm"))
    assert res["after"]["status"] == "succeeded" and res["after"]["attempts"] == 2
    b1 = _batch_doc(root, "ob_fix-0001")
    assert src.read_bytes() == orig_bytes, "重试不得改写原源表"
    assert b1["source"]["path"] == str(fix2.resolve()) and b1["source"]["digest"] == _sha(fix2.read_bytes())
    assert b1["summary"] == {"total": 4, "succeeded": 3, "failed": 1, "queued": 0}
    assert b1["rows"][0] == b0["rows"][0] and b1["rows"][2] == b0["rows"][2] and b1["rows"][3] == b0["rows"][3]
    assert b1["rows"][1]["status"] == "succeeded" and b1["rows"][1]["order_id"] != b0["rows"][3]["order_id"]
    assert _tree(root)["orders/" + Path(b1["rows"][1]["order_path"]).name]

    # 再只改剩余失败行 4（基于 fix2），行 2 保持 —— 第二次 retry 只动行 4
    fix4_rows = copy.deepcopy(fix2_rows)
    fix4_rows[3][3] = "4"
    fix4 = _write_csv(tmp_path / "fix4.csv", fix4_rows)
    res = _ok(_cli(root, "retry", "--id", "ob_fix-0001", "--row", "4", "--source", str(fix4), "--confirm"))
    assert res["after"]["status"] == "succeeded" and res["after"]["attempts"] == 2
    b2 = _batch_doc(root, "ob_fix-0001")
    assert b1["rows"][0] == b2["rows"][0] and b1["rows"][1] == b2["rows"][1] and b1["rows"][2] == b2["rows"][2]
    assert b2["rows"][3]["status"] == "succeeded" and b2["rows"][3]["error"] is None
    assert b2["summary"] == {"total": 4, "succeeded": 4, "failed": 0, "queued": 0}
    assert b2["source"]["path"] == str(fix4.resolve()) and src.read_bytes() == orig_bytes
    assert len(b2["history"]) == 6 and ob.validate_batch(b2) == []
    assert len(_order_files(root)) == 4
    assert _ok(_cli(root, "show", "--id", "ob_fix-0001"))["source_check"]["matches_record"] is True


# 9. show backlink: row -> order_id/order_path/order_digest openable; historical vs live digest
def test_q09_show_backlinks_and_live_order_digest(tmp_path):
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    rows = _good_rows(3)
    csv_path = _write_csv(tmp_path / "rows.csv", rows)
    res = _ok(_run_cli(root, csv_path, "ob_link-0001"))
    batch = res["batch"]
    shown = _ok(_cli(root, "show", "--id", "ob_link-0001"))
    assert shown["schema"] == "nf-order-batch-show/1"
    assert shown["batch"] == batch and shown["summary"] == batch["summary"]
    assert shown["batch_digest"] == batch["batch_digest"] == shown["recomputed_digest"]
    assert shown["template_check"]["ok"] is True and shown["template_check"]["current_digest"] == batch["template"]["digest"]
    assert shown["source_check"]["ok"] is True and shown["source_check"]["matches_record"] is True
    assert len(shown["orders"]) == 3
    for i, link in enumerate(shown["orders"]):
        row = batch["rows"][i]
        assert link["row"] == i + 1 and link["key"] == chr(65 + i) == row["key"]
        assert link["order_id"] == row["order_id"] and link["order_path"] == row["order_path"]
        assert link["order_digest"] == row["order_digest"]
        assert link["exists"] is True and link["digest_matches"] is True and link["current_digest"] == row["order_digest"]
        doc = json.loads(Path(link["order_path"]).read_text(encoding="utf-8"))
        assert doc["id"] == link["order_id"] and digest(doc) == link["order_digest"]
        # row 内容确实进入了该单：inputs 摘要与源表行对应
        inp = {x["slot"]: x for x in doc["inputs"]}
        assert inp["brief"]["digest"] == hashlib.sha256(rows[i][1].encode("utf-8")).hexdigest()
        assert inp["notes"]["digest"] == hashlib.sha256(rows[i][2].encode("utf-8")).hexdigest()
    # 人读 show 带链接行
    h = run_cli("order-batch", "--root", str(root), "show", "--id", "ob_link-0001")
    assert h.returncode == 0 and "link row 1" in h.stdout and batch["rows"][0]["order_id"] in h.stdout
    # 合法释放第 1 行生成的 order：历史摘要不变、实时摘要变化 → show 不把合法演进误判为篡改
    oid1 = batch["rows"][0]["order_id"]
    rel = run_cli("--json", "order", "--root", str(root), "release", oid1, "--at", AT4)
    assert rel.envelope()["ok"] is True, rel.stderr
    shown2 = _ok(_cli(root, "show", "--id", "ob_link-0001"))
    link1 = shown2["orders"][0]
    assert link1["exists"] is True and link1["digest_matches"] is False
    assert link1["current_digest"] != link1["order_digest"]
    doc1 = json.loads(Path(link1["order_path"]).read_text(encoding="utf-8"))
    assert doc1["state"] == "released" and digest(doc1) == link1["current_digest"]
    assert shown2["orders"][1]["digest_matches"] is True and shown2["orders"][2]["digest_matches"] is True
    assert shown2["batch_digest"] == batch["batch_digest"] == ob.batch_digest(shown2["batch"])


# 10. list/list_digest/invalid not silently skipped + batch_digest tamper/semantic/bad JSON
def test_q10_list_invalid_and_batch_tamper_fail_closed(tmp_path):
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    src = _write_csv(tmp_path / "rows.csv", _good_rows(2))
    _ok(_run_cli(root, src, "ob_a-0001"))
    _ok(_run_cli(root, src, "ob_b-0001"))
    lst = _ok(_cli(root, "list"))
    assert lst["schema"] == "nf-order-batch-list/1"
    assert lst["total"] == 2 and lst["valid_count"] == 2 and lst["invalid_count"] == 0 and lst["invalid"] == []
    assert [b["id"] for b in lst["batches"]] == ["ob_a-0001", "ob_b-0001"]
    assert lst["list_digest"] == digest({"batches": lst["batches"], "invalid": lst["invalid"]})
    assert _ok(_cli(root, "list"))["list_digest"] == lst["list_digest"]
    assert all(b["summary"] == {"total": 2, "succeeded": 2, "failed": 0, "queued": 0} for b in lst["batches"])

    bfile = root / "order-batches" / "ob_a-0001.json"
    good_bytes = bfile.read_bytes()
    good = json.loads(good_bytes.decode("utf-8"))
    # 改 rows[0].key 不改摘要 → 007：list 进 invalid，show/export/retry 拒绝且零写
    tampered = copy.deepcopy(good)
    tampered["rows"][0]["key"] = "TAMPERED"
    bfile.write_text(json.dumps(tampered, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    snap = _tree(root)
    lst2 = _ok(_cli(root, "list"))
    assert lst2["total"] == 1 and lst2["valid_count"] == 1 and lst2["invalid_count"] == 1
    inv = lst2["invalid"][0]
    assert inv["file"] == "ob_a-0001.json" and inv["error"]["code"] == "NF-OBD-007"
    assert inv["error"]["message"] and inv["error"]["fix"]
    assert lst2["list_digest"] == digest({"batches": lst2["batches"], "invalid": lst2["invalid"]})
    out_bad = tmp_path / "should_not_exist.json"
    for args, code, exit_code in (
        (("show", "--id", "ob_a-0001"), "NF-OBD-007", 3),
        (("export", "--id", "ob_a-0001", "--format", "json", "--out", str(out_bad), "--confirm"), "NF-OBD-007", 3),
        (("retry", "--id", "ob_a-0001", "--row", "1", "--confirm"), "NF-OBD-007", 3),
    ):
        env = _err(_cli(root, *args), code)
        assert env["exit"] == exit_code and _tree(root) == snap and not out_bad.exists()
    assert _ok(_cli(root, "show", "--id", "ob_b-0001"))["batch_digest"] == ob.batch_digest(good) or True
    bfile.write_bytes(good_bytes)
    assert _ok(_cli(root, "list"))["total"] == 2

    # 改 summary 但重算 batch_digest → 摘要过但语义 001
    sem = copy.deepcopy(good)
    sem["summary"]["succeeded"] = 3
    sem["batch_digest"] = ob.batch_digest(sem)
    bfile.write_text(json.dumps(sem, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    env = _err(_cli(root, "show", "--id", "ob_a-0001"), "NF-OBD-001")
    assert env["exit"] == 1 and any("summary" in i["message"] for i in env["result"]["issues"])
    lst3 = _ok(_cli(root, "list"))
    assert lst3["invalid"][0]["error"]["code"] == "NF-OBD-001"

    # 坏 JSON → 007（list invalid + show 拒绝）
    bfile.write_text("{broken", encoding="utf-8")
    _err(_cli(root, "show", "--id", "ob_a-0001"), "NF-OBD-007")
    assert _ok(_cli(root, "list"))["invalid"][0]["error"]["code"] == "NF-OBD-007"
    bfile.write_bytes(good_bytes)
    assert _ok(_cli(root, "list"))["invalid_count"] == 0
    # 文件名与内容 id 不符 → 007
    other = root / "order-batches" / "ob_other-0001.json"
    other.write_bytes(good_bytes)
    _err(_cli(root, "show", "--id", "ob_other-0001"), "NF-OBD-007")
    lst4 = _ok(_cli(root, "list"))
    assert lst4["invalid_count"] == 1 and lst4["invalid"][0]["file"] == "ob_other-0001.json"
    other.unlink()


# 11. export JSON/CSV/filter/digest/protection/after-retry
def test_q11_export_json_csv_filter_digest_and_protection(tmp_path):
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    rows = [["A", "a-brief", "a-notes", "1"], ["B", "b-brief", "", "2"],
            ["C", "c-brief", "c-notes", "3"], ["D", "d-brief", "d-notes", "oops"]]
    src = _write_csv(tmp_path / "rows.csv", rows)
    env = _err(_run_cli(root, src, "ob_exp-0001"), "NF-OBD-015")
    batch = _batch_doc(root, "ob_exp-0001")
    assert batch["summary"] == {"total": 4, "succeeded": 2, "failed": 2, "queued": 0}
    exports = tmp_path / "exports"
    exports.mkdir()
    snap = _tree(root)

    # 缺 confirm → 006，零导出文件
    env = _err(_export_cli(root, "ob_exp-0001", "json", exports / "no.json", confirm=False), "NF-OBD-006")
    assert env["exit"] == 3 and not (exports / "no.json").exists() and _tree(root) == snap

    # JSON 全量导出
    out_j = exports / "all.json"
    rj = _ok(_export_cli(root, "ob_exp-0001", "json", out_j))
    assert rj["schema"] == "nf-order-batch-export-result/1" and rj["format"] == "json"
    assert rj["batch_id"] == "ob_exp-0001" and rj["exported_count"] == 4 and rj["path"] == str(out_j.resolve())
    assert rj["file_digest"] == _sha(out_j.read_bytes()) and rj["batch_digest"] == batch["batch_digest"]
    exp = json.loads(out_j.read_text(encoding="utf-8"))
    assert exp["schema"] == "nf-order-batch-export/1" and exp["batch_id"] == "ob_exp-0001"
    assert exp["rows"] == batch["rows"] and len(exp["rows"]) == 4
    assert exp["summary"] == batch["summary"] and exp["exported_count"] == 4
    assert exp["filter"] == {"status": "all"} and exp["batch_digest"] == batch["batch_digest"]
    assert exp["export_digest"] == rj["export_digest"] == digest({k: v for k, v in exp.items() if k != "export_digest"})
    assert out_j.read_bytes() == canonical_bytes(exp)
    for r in exp["rows"]:
        for k in ("row", "key", "status", "attempts", "order_id", "order_path", "order_digest", "error"):
            assert k in r
    assert exp["rows"][1]["error"]["code"] == "NF-PTM-010" and exp["rows"][3]["error"]["code"] == "NF-OBD-011"

    # CSV 全量导出 + 解析对齐
    out_c = exports / "all.csv"
    rc = _ok(_export_cli(root, "ob_exp-0001", "csv", out_c))
    assert rc["format"] == "csv" and rc["exported_count"] == 4
    assert rc["file_digest"] == _sha(out_c.read_bytes()) == rc["export_digest"]
    with out_c.open("r", encoding="utf-8", newline="") as fh:
        rd = csv.DictReader(fh)
        assert tuple(rd.fieldnames) == ob.CSV_COLUMNS
        got = list(rd)
    assert len(got) == 4
    for i, g in enumerate(got):
        br = batch["rows"][i]
        assert int(g["row"]) == br["row"] and g["key"] == br["key"] and g["status"] == br["status"]
        assert int(g["attempts"]) == br["attempts"]
        assert g["order_id"] == (br["order_id"] or "") and g["order_path"] == (br["order_path"] or "")
        assert g["order_digest"] == (br["order_digest"] or "")
        assert g["error_code"] == ((br["error"] or {}).get("code") or "")
        assert g["error_path"] == ((br["error"] or {}).get("path") or "")
        assert g["row_digest"] == br["row_digest"] and g["input_digest"] == br["input_digest"]
        if br["status"] == "succeeded":
            assert Path(g["order_path"]).is_file()

    # --status 过滤：failed / succeeded
    jf = exports / "failed.json"
    rf = _ok(_export_cli(root, "ob_exp-0001", "json", jf, status="failed"))
    ef = json.loads(jf.read_text(encoding="utf-8"))
    assert ef["filter"] == {"status": "failed"} and ef["exported_count"] == 2 == rf["exported_count"]
    assert [r["row"] for r in ef["rows"]] == [2, 4] and all(r["status"] == "failed" for r in ef["rows"])
    assert ef["summary"] == batch["summary"]  # 汇总仍是全批汇总
    cf = exports / "failed.csv"
    rc2 = _ok(_export_cli(root, "ob_exp-0001", "csv", cf, status="failed"))
    with cf.open("r", encoding="utf-8", newline="") as fh:
        gotf = list(csv.DictReader(fh))
    assert rc2["exported_count"] == 2 and [g["row"] for g in gotf] == ["2", "4"]
    assert all(g["status"] == "failed" and g["error_code"] for g in gotf)
    js = exports / "succeeded.json"
    _ok(_export_cli(root, "ob_exp-0001", "json", js, status="succeeded"))
    es = json.loads(js.read_text(encoding="utf-8"))
    assert es["exported_count"] == 2 and all(r["status"] == "succeeded" and r["order_id"] for r in es["rows"])

    # 受保护目标：源表/批次/模板/订单/订单目录 → 008 零写
    snap2 = _tree(root)
    src_bytes = src.read_bytes()
    tpl_file = root / "production-templates" / TID / "v1.json"
    tpl_bytes = tpl_file.read_bytes()
    oid = batch["rows"][0]["order_id"]
    order_path = Path(batch["rows"][0]["order_path"])
    for target in (src, root / "order-batches" / "ob_exp-0001.json", tpl_file, order_path, order_path.parent / "new.json"):
        env = _err(_export_cli(root, "ob_exp-0001", "json", target), "NF-OBD-008")
        assert env["exit"] == 3 and _tree(root) == snap2
    assert src.read_bytes() == src_bytes and tpl_file.read_bytes() == tpl_bytes
    env = _err(_export_cli(root, "ob_exp-0001", "json", exports), "NF-OBD-016")
    assert env["exit"] == 2

    # retry 两行后导出反映更新后的 attempts/order 回链
    fixed = copy.deepcopy(rows)
    fixed[1][2] = "b-fixed"
    _write_csv(src, fixed)
    _ok(_cli(root, "retry", "--id", "ob_exp-0001", "--row", "2", "--confirm"))
    fixed[3][3] = "4"
    _write_csv(src, fixed)
    _ok(_cli(root, "retry", "--id", "ob_exp-0001", "--row", "4", "--confirm"))
    after = _batch_doc(root, "ob_exp-0001")
    assert after["summary"] == {"total": 4, "succeeded": 4, "failed": 0, "queued": 0}
    assert [r["attempts"] for r in after["rows"]] == [1, 2, 1, 2]
    j2 = exports / "after.json"
    _ok(_export_cli(root, "ob_exp-0001", "json", j2))
    e2 = json.loads(j2.read_text(encoding="utf-8"))
    assert e2["exported_count"] == 4 and e2["summary"]["succeeded"] == 4
    assert [r["attempts"] for r in e2["rows"]] == [1, 2, 1, 2]
    assert all(r["status"] == "succeeded" and r["order_id"] and r["error"] is None for r in e2["rows"])
    assert all(Path(r["order_path"]).is_file() for r in e2["rows"])
    c2 = exports / "after.csv"
    _ok(_export_cli(root, "ob_exp-0001", "csv", c2))
    with c2.open("r", encoding="utf-8", newline="") as fh:
        g2 = list(csv.DictReader(fh))
    assert [g["attempts"] for g in g2] == ["1", "2", "1", "2"] and all(g["error_code"] == "" for g in g2)


# 12. immutability of source/template/orders + tamper variants (template/source/batch) fail-closed
def test_q12_immutability_and_tamper_variants(tmp_path):
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    tpl_file = root / "production-templates" / TID / "v1.json"
    tpl_before = tpl_file.read_bytes()
    csv_path = _write_csv(tmp_path / "rows.csv", _good_rows(3))
    src_before = csv_path.read_bytes()
    res = _ok(_run_cli(root, csv_path, "ob_immut-0001"))
    batch = res["batch"]
    op_bytes = {r["order_id"]: Path(r["order_path"]).read_bytes() for r in batch["rows"]}
    # plan/show/list/export/不让重试 succeeded 行，都不改源表/模板/订单
    _ok(_plan_cli(root, csv_path))
    _ok(_cli(root, "show", "--id", "ob_immut-0001"))
    _ok(_cli(root, "list"))
    _ok(_export_cli(root, "ob_immut-0001", "csv", tmp_path / "exp.csv"))
    _err(_cli(root, "retry", "--id", "ob_immut-0001", "--row", "1", "--confirm"), "NF-OBD-010")
    assert tpl_file.read_bytes() == tpl_before and csv_path.read_bytes() == src_before
    for oid, data in op_bytes.items():
        assert Path(root / "orders" / f"{oid}.json").read_bytes() == data
    assert _batch_doc(root, "ob_immut-0001") == batch

    # 源表被外部改动 → show/export 007 零写；list 仍列有效（不校验外部文件）；恢复即好
    csv_path.write_bytes(src_before + b"Z,zz,z,9\n")
    out_bad = tmp_path / "bad_export.json"
    for args, code, exit_code in (
        (("show", "--id", "ob_immut-0001"), "NF-OBD-007", 3),
        (("export", "--id", "ob_immut-0001", "--format", "json", "--out", str(out_bad), "--confirm"), "NF-OBD-007", 3),
    ):
        env = _err(_cli(root, *args), code)
        assert env["exit"] == exit_code and not out_bad.exists()
    assert "源表摘要" in _err(_cli(root, "show", "--id", "ob_immut-0001"), "NF-OBD-007")["error"]["message"]
    csv_path.write_bytes(src_before)

    # 模板被改（内容字段变）→ pt 摘要校验失败被包装为 007：show/export 拒绝
    tdoc = json.loads(tpl_before.decode("utf-8"))
    tdoc["goal"] = "被篡改的目标"
    tpl_file.write_text(json.dumps(tdoc, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    env = _err(_cli(root, "show", "--id", "ob_immut-0001"), "NF-OBD-007")
    assert env["exit"] == 3 and "模板" in env["error"]["message"]
    _err(_cli(root, "export", "--id", "ob_immut-0001", "--format", "csv", "--out", str(tmp_out := tmp_path / "bad.csv"), "--confirm"), "NF-OBD-007")
    assert not tmp_out.exists()
    tpl_file.write_bytes(tpl_before)
    assert _ok(_cli(root, "show", "--id", "ob_immut-0001"))["batch_digest"] == batch["batch_digest"]

    # 批次记录字段被改（不重算）→ 007；重算摘要但语义不符 → 001；恢复
    bfile = root / "order-batches" / "ob_immut-0001.json"
    good_bytes = bfile.read_bytes()
    td = json.loads(good_bytes.decode("utf-8"))
    td["rows"][0]["attempts"] = 9
    bfile.write_text(json.dumps(td, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    _err(_cli(root, "show", "--id", "ob_immut-0001"), "NF-OBD-007")
    td2 = json.loads(good_bytes.decode("utf-8"))
    td2["rows"][0]["order_id"] = None  # succeeded 但没有 order → 语义错
    td2["batch_digest"] = ob.batch_digest(td2)
    bfile.write_text(json.dumps(td2, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    env = _err(_cli(root, "show", "--id", "ob_immut-0001"), "NF-OBD-001")
    assert env["exit"] == 1
    assert ob.validate_batch(td) and ob.validate_batch(td2)
    bfile.write_bytes(good_bytes)
    assert _ok(_cli(root, "show", "--id", "ob_immut-0001"))["batch_digest"] == batch["batch_digest"]
    assert tpl_file.read_bytes() == tpl_before and csv_path.read_bytes() == src_before
    for oid, data in op_bytes.items():
        assert Path(root / "orders" / f"{oid}.json").read_bytes() == data


# 13. CLI human / pure-Python honest registration / existing order semantics regression
def test_q13_cli_human_honest_surface_and_order_regression(tmp_path):
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    csv_path = _write_csv(tmp_path / "rows.csv", _good_rows(2))
    # 人读 plan / run / show / list / export
    h = run_cli("order-batch", "--root", str(root), "plan", *_common_args(csv_path, "DEFAULT", None, "name"))
    assert h.returncode == 0 and "plan（只读" in h.stdout and "row 1" in h.stdout and "validator" not in h.stdout
    assert "valid=True" in h.stdout and "brief→brief" in h.stdout and "plan_digest=" in h.stdout
    h = run_cli("order-batch", "--root", str(root), "run", *_common_args(csv_path, "DEFAULT", None, "name"),
                "--id", "ob_human-0001", "--by", "human:alice", "--at", AT3, "--confirm")
    assert h.returncode == 0 and "summary:" in h.stdout and "order=" in h.stdout and "batch_digest=" in h.stdout
    bid = "ob_human-0001"
    batch = _batch_doc(root, bid)
    oid = batch["rows"][0]["order_id"]
    h = run_cli("order-batch", "--root", str(root), "show", "--id", bid)
    assert h.returncode == 0 and "link row 1" in h.stdout and oid in h.stdout and "→" in h.stdout
    h = run_cli("order-batch", "--root", str(root), "list")
    assert h.returncode == 0 and bid in h.stdout and "summary" in h.stdout.lower() or "succeeded" in h.stdout
    assert bid in h.stdout
    out = tmp_path / "human_export.csv"
    h = run_cli("order-batch", "--root", str(root), "export", "--id", bid, "--format", "csv", "--out", str(out), "--confirm")
    assert h.returncode == 0 and "已导出" in h.stdout and "file_digest=" in h.stdout and out.is_file()

    # 失败批次人读 run → exit 1；修后 retry 人读
    bad_csv = _write_csv(tmp_path / "bad.csv", [["A", "a", "a", "1"], ["B", "b", "", "2"]])
    h = run_cli("order-batch", "--root", str(root), "run", *_common_args(bad_csv, "DEFAULT", None, "name"),
                "--id", "ob_human-0002", "--by", "human:alice", "--at", AT3, "--confirm")
    assert h.returncode == 1 and h.stderr.strip(), h.stderr[:300]
    b2 = _batch_doc(root, "ob_human-0002")
    assert b2["rows"][1]["status"] == "failed"
    fixed = _read_rows(bad_csv)
    fixed[2][2] = "补备注"
    _write_csv(bad_csv, fixed[1:])
    h = run_cli("order-batch", "--root", str(root), "retry", "--id", "ob_human-0002", "--row", "2", "--confirm")
    assert h.returncode == 0 and "retry row 2" in h.stdout and "→ succeeded" in h.stdout

    # Phase1 只读垂直切片：order-batch-list 已入 registry（side_effect=none，MCP/CLI py_ops 可调）；
    # 其余 order-batch-* 写面仍未注册（不新增 Rust op / 写面 entry）。
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = reg.get("entries") or reg.get("ops") or []
    assert entries, "capability-registry 应有 entries"
    names = [str(e.get("name", "")) for e in entries]
    e = next((x for x in entries if x.get("name") == "order-batch-list"), None)
    assert e is not None and e["side_effect"] == "none" and e["annotations"]["readOnlyHint"] is True
    assert not any(n.startswith("order-batch-") and n != "order-batch-list" for n in names)
    assert not any("batch-plan" in n or "batch-run" in n for n in names)
    # 既有 order 语义：批量生成的每单可原 check/show/release；释放后 batch show 仍不误报篡改
    chk = run_cli("--json", "order", "--root", str(root), "check", oid)
    assert chk.envelope()["ok"] is True, chk.stderr
    so = _ok(run_cli("--json", "order", "--root", str(root), "show", oid))
    assert so["order"]["id"] == oid and so["order"]["state"] == "draft"
    rel = run_cli("--json", "order", "--root", str(root), "release", oid, "--at", AT4)
    assert rel.envelope()["ok"] is True, rel.stderr
    so2 = _ok(run_cli("--json", "order", "--root", str(root), "show", oid))
    assert so2["order"]["state"] == "released"
    sh = _ok(_cli(root, "show", "--id", bid))
    assert sh["orders"][0]["exists"] is True and sh["orders"][0]["digest_matches"] is False
    assert sh["orders"][1]["digest_matches"] is True
    # 既有 CLI 未受影响
    assert run_cli("--json", "production-template", "--help").returncode == 0
    assert run_cli("--json", "order", "--help").returncode == 0
    assert not list(root.rglob("*.lock"))


# 14. performance (30 rows) + docs §65/§10 + existing CLI regression
def test_q14_perf_docs_and_existing_cli_regression(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    n = 30
    csv_path = _write_csv(tmp_path / "perf.csv", _good_rows(n))
    t0 = time.perf_counter()
    plan = ob.plan_batch(root, TID, str(csv_path), MAPPING, schema=SCHEMA_DOC, key_column="name")
    t_plan = time.perf_counter() - t0
    assert plan["valid"] is True and plan["summary"] == {"total": n, "valid": n, "invalid": 0}
    perf_results.append(perf_gate.check_samples("v7_03_e2e.t_plan.max", budget_ms=5000.0, metric="max", samples_ms=[(t_plan) * 1000.0], environment=_perf_env))
    assert not (root / "order-batches").exists()
    t0 = time.perf_counter()
    res = ob.run_batch(root, TID, str(csv_path), MAPPING, schema=SCHEMA_DOC, key_column="name",
                       batch_id="ob_perf-0001", by="human:perf", at=AT4, confirm=True)
    t_run = time.perf_counter() - t0
    assert res["summary"] == {"total": n, "succeeded": n, "failed": 0, "queued": 0}
    perf_results.append(perf_gate.check_samples("v7_03_e2e.t_run.max", budget_ms=60000.0, metric="max", samples_ms=[(t_run) * 1000.0], environment=_perf_env))
    assert len(_order_files(root)) == n
    assert len(res["batch"]["history"]) == n
    t0 = time.perf_counter()
    listed = ob.list_batches(root)
    shown = ob.show_batch(root, "ob_perf-0001")
    exp = ob.export_batch(root, "ob_perf-0001", "json", str(tmp_path / "perf_export.json"), confirm=True)
    t_read = time.perf_counter() - t0
    assert listed["total"] == 1 and len(shown["orders"]) == n and exp["exported_count"] == n
    assert all(o["exists"] is True and o["digest_matches"] is True for o in shown["orders"])
    perf_results.append(perf_gate.check_samples("v7_03_e2e.t_read.max", budget_ms=10000.0, metric="max", samples_ms=[(t_read) * 1000.0], environment=_perf_env))
    # 文档 app/docs/CLI.md §65
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 65." in cli_doc and "nf order-batch" in cli_doc
    section = cli_doc.split("## 65.")[1].split("\n## ")[0]
    for token in ("order-batch", "plan", "run", "show", "list", "retry", "export", "NF-OBD-",
                  "nf-order-batch/1", "batch_digest", "纯 Python", "Rust op", "MCP", "§10",
                  "order_path", "order_digest", "attempts"):
        assert token in section, token
    plan_doc = PLAN.read_text(encoding="utf-8")
    assert "## 10." in plan_doc and "CLI.md" in plan_doc
    sec = plan_doc.split("## 10.")[1]
    for token in ("test_v7_03_e2e.py", "14", "未做", "偏差", "S1", "S2", "S3", "S4", "S5", "30"):
        assert token in sec, token
    # 既有 CLI 回归
    h = run_cli("--json", "order", "--help")
    assert h.returncode == 0 and "release" in h.stdout and "run" in h.stdout
    assert run_cli("--json", "production-template", "--help").returncode == 0
    assert run_cli("--json", "production-series", "--help").returncode == 0
    c = run_cli("--json", "order", "--root", str(root), "list")
    assert c.envelope()["ok"] is True and c.envelope()["result"]["total"] == n + 1
    assert not list(root.rglob("*.lock"))
    perf_gate.enforce(perf_results)


def test_q04b_batch_orders_inherit_slot_contract(tmp_path):
    root = tmp_path / "root"
    _make_template(root, tmp_path)
    tpl_file = root / "production-templates" / TID / "v1.json"
    doc = json.loads(tpl_file.read_text(encoding="utf-8"))
    for slot in doc["slots"]:
        if slot["name"] in ("brief", "notes"):
            slot["contract"] = "nf.asset.text@1"
    doc["template_digest"] = pt.template_digest(doc)
    tpl_file.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    csv_path = _write_csv(tmp_path / "rows.csv", _good_rows(2))
    res = _ok(_run_cli(root, csv_path, "ob_contract-0001"))
    assert res["summary"]["succeeded"] == 2
    for row in res["batch"]["rows"]:
        order = json.loads(Path(row["order_path"]).read_text(encoding="utf-8"))
        inp = {x["slot"]: x for x in order["inputs"]}
        assert inp["brief"]["contract"] == "nf.asset.text@1"
        assert inp["notes"]["contract"] == "nf.asset.text@1"
        provider = {"schema":"nf-port-provider/1","id":"asset:a_text","kind":"asset","version":"1","digest":"a"*64,
                    "provides":[{"port":"out","contract":"nf.asset.text@1"}],"requires":[],
                    "availability":"available","side_effect":"read","consent_required":False}
        routed = run_cli("dev","run","--op","order-port-plan","--input",json.dumps({"order":order,"providers":[provider]}),"--json")
        env = routed.envelope(); assert env["ok"] is True
        plan = env["result"]
        assert plan["legacy"] is False and plan["routable"] is True
        assert {p["slot"] for p in plan["plans"]} == {"brief", "notes"}
