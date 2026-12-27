"""V6-64 适配器契约（nf-adapter-package/1）e2e：14 道。

运行：python -X utf8 -m pytest app/tests/test_v6_64_e2e.py -q
覆盖：闭合 manifest schema；run import/export；round_trip 通过；坏 round_trip 定位；缺输出字段；
未知 op/安全白名单；不改核心安装新格式包；drop-in 自动发现；卸载/确认闸/zip；坏 manifest；
摘要篡改；契约版本；报告 schema/确定性/只读权限矩阵/性能。
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import jsonschema
import pytest

REPO = Path(__file__).resolve().parents[2]
CLI_DIR = REPO / "app" / "cli"
SCHEMA_DIR = REPO / "app" / "schema" / "adapters"
FX = REPO / "app" / "fixtures" / "adapters"
sys.path.insert(0, str(CLI_DIR))

from nf_app import adapter  # noqa: E402
from nf_app.canonical import digest, digest_excluding  # noqa: E402
import perf_gate


# --------------------------------------------------------------------------- helpers

def fixture(name: str) -> dict:
    return json.loads((FX / name / "package.json").read_text(encoding="utf-8"))


def schema(stem: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{stem}.schema.json").read_text(encoding="utf-8"))


def assert_schema(stem: str, doc: dict) -> None:
    s = schema(stem)
    jsonschema.Draft202012Validator.check_schema(s)
    errs = list(jsonschema.Draft202012Validator(s).iter_errors(doc))
    assert errs == [], (stem, [(list(e.absolute_path), e.message) for e in errs][:5])


def seal(doc: dict) -> dict:
    d = copy.deepcopy(doc)
    d["adapter_digest"] = adapter.compute_adapter_digest(d)
    return d


def write_pkg(root: Path, doc: dict, *, dirname: str | None = None, sealed: bool = True) -> Path:
    d = copy.deepcopy(doc)
    if sealed:
        d["adapter_digest"] = adapter.compute_adapter_digest(d)
    name = dirname or d.get("id") or "bad_one"
    dest = root / "adapters" / name / "package.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dest


def install_fixture(root: Path, name: str) -> Path:
    doc = fixture(name)
    return write_pkg(root, doc, dirname=doc["id"], sealed=False)


def run_cli(*args: str, cwd: Path | None = None, stdin: str | None = None, json_mode: bool = True):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(CLI_DIR)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    cmd = [sys.executable, "-X", "utf8", "-m", "nf_app", "adapter", *args] + (["--json"] if json_mode else [])
    proc = subprocess.run(cmd, cwd=str(cwd or REPO), input=stdin, capture_output=True, text=True, encoding="utf-8", env=env)
    envl = None
    if json_mode and proc.stdout.strip():
        lines = proc.stdout.strip().splitlines()
        assert len(lines) == 1, "adapter --json 必须是单行信封: %r" % proc.stdout[:400]
        envl = json.loads(lines[0])
        assert set(envl) == {"ok", "exit", "result", "error"}, envl
        assert envl["exit"] == proc.returncode, (envl["exit"], proc.returncode)
        assert envl["ok"] is (proc.returncode == 0), envl
    return proc, envl


def assert_err(envl, code: str, path: str | None = None) -> dict:
    assert envl is not None and envl["ok"] is False and envl["error"], envl
    err = envl["error"]
    assert err["code"] == code, (err, code)
    assert err.get("message") and err.get("fix"), err
    if path is not None:
        assert err.get("path") == path, (err.get("path"), path)
    return err


def snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


# 1 manifest schema：闭合 + 夹具 + 帮助
def test_q01_manifest_schema_closed_fixtures_help():
    for stem in ("nf-adapter-package", "nf-adapter-run", "nf-adapter-test-report", "nf-adapter-verify"):
        s = schema(stem)
        jsonschema.Draft202012Validator.check_schema(s)
        assert s["$schema"].endswith("2020-12/schema"), stem
        assert s["additionalProperties"] is False, stem
    pkg = schema("nf-adapter-package")
    assert pkg["properties"]["schema"] == {"const": "nf-adapter-package/1"}
    assert set(pkg["required"]) == {"schema", "id", "format", "direction", "contract_version", "input_schema", "output_schema", "transform", "examples", "round_trip", "adapter_digest"}
    for name in ("csv-json", "rename-json", "broken-roundtrip", "broken-missing-output"):
        doc = fixture(name)
        assert_schema("nf-adapter-package", doc)
        assert adapter.validate_package(doc)["id"] == doc["id"]
    v = jsonschema.Draft202012Validator(pkg)
    base = fixture("csv-json")
    negs = []
    d = copy.deepcopy(base); d["extra"] = 1; negs.append(("extra", d))
    d = copy.deepcopy(base); del d["adapter_digest"]; negs.append(("adapter_digest", d))
    d = copy.deepcopy(base); d["direction"] = "sideways"; negs.append(("direction", d))
    d = copy.deepcopy(base); d["schema"] = "nf-adapter-package/2"; negs.append(("schema", d))
    d = copy.deepcopy(base); d["examples"] = []; negs.append(("examples", d))
    d = copy.deepcopy(base); d["transform"]["import"] = {"op": "eval_js"}; negs.append(("transform", d))
    d = copy.deepcopy(base); d["round_trip"] = {"assert": "fuzzy"}; negs.append(("round_trip", d))
    for key, doc in negs:
        errs = list(v.iter_errors(doc))
        assert errs, key
        assert any(key in list(e.absolute_path) or key in e.message for e in errs), (key, [e.message for e in errs])
    # 语义面：validate_package 给可读 code/path/fix
    d = seal({**copy.deepcopy(base), "extra": 1})
    with pytest.raises(adapter.AdapterError) as ei:
        adapter.validate_package(d)
    assert (ei.value.code, ei.value.path) == ("NF-ADP-001", "$.extra") and ei.value.fix
    d = copy.deepcopy(base); d.pop("input_schema")
    with pytest.raises(adapter.AdapterError) as ei:
        adapter.validate_package(d)
    assert (ei.value.code, ei.value.path) == ("NF-ADP-001", "$.input_schema")
    env = dict(os.environ); env["PYTHONPATH"] = str(CLI_DIR); env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run([sys.executable, "-X", "utf8", "-m", "nf_app", "adapter", "--help"], capture_output=True, text=True, encoding="utf-8", env=env)
    assert proc.returncode == 0
    for verb in ("list", "show", "add", "run", "test", "verify", "remove"):
        assert verb in proc.stdout, verb


# 2 run import：input_schema → transform → output_schema，output/digest
def test_q02_run_import_valid(tmp_path: Path):
    root = tmp_path / "root"
    proc, envl = run_cli("add", "--from", str(FX / "csv-json"), "--root", str(root), "--confirm")
    assert proc.returncode == 0, envl or proc.stderr
    assert envl["result"]["added"] is True and envl["result"]["adapter_id"] == "csv_json"
    csv_text = "id,name,age\n1,Alice,30\n2,Bob,25\n"
    inp = tmp_path / "input.json"
    inp.write_text(json.dumps(csv_text), encoding="utf-8")
    proc, envl = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input", str(inp))
    assert proc.returncode == 0, envl or proc.stderr
    res = envl["result"]
    assert_schema("nf-adapter-run", res)
    assert res["schema"] == "nf-adapter-run/1" and res["output"] == [{"id": 1, "name": "Alice", "age": 30}, {"id": 2, "name": "Bob", "age": 25}]
    assert res["input_digest"] == digest(csv_text) and res["output_digest"] == digest(res["output"])
    assert res["run_digest"] == digest_excluding(res, ["run_digest"])
    assert res["adapter_digest"] == fixture("csv-json")["adapter_digest"]
    # --input-json 与 stdin 同一结果（确定性）
    _, e2 = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", json.dumps(csv_text))
    _, e3 = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input", "-", stdin=json.dumps(csv_text))
    assert e2["result"] == res and e3["result"] == res
    # 引号/逗号转义样例
    _, e4 = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", json.dumps("id,name,age\n3,\"Carol, Jr.\",41\n"))
    assert e4["result"]["output"] == [{"id": 3, "name": "Carol, Jr.", "age": 41}]


# 3 run export：output_schema → export → input_schema
def test_q03_run_export_valid(tmp_path: Path):
    root = tmp_path / "root"
    install_fixture(root, "csv-json")
    records = [{"id": 7, "name": 'Dan "D"', "age": 19}]
    proc, envl = run_cli("run", "--id", "csv_json", "--direction", "export", "--root", str(root), "--input-json", json.dumps(records))
    assert proc.returncode == 0, envl or proc.stderr
    res = envl["result"]
    assert_schema("nf-adapter-run", res)
    assert res["direction"] == "export"
    assert res["output"] == 'id,name,age\n7,"Dan ""D""",19\n'
    assert res["input_digest"] == digest(records)
    assert res["output_digest"] == digest(res["output"])
    assert res["run_digest"] == digest_excluding(res, ["run_digest"])
    # 写出的 CSV 能被同一适配器 import 回去（语义回环）
    _, e2 = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", json.dumps(res["output"]))
    assert e2["result"]["output"] == records
    # export 输入不符合 output_schema 时给 path/fix
    _, e3 = run_cli("run", "--id", "csv_json", "--direction", "export", "--root", str(root), "--input-json", json.dumps([{"id": "x", "name": "A", "age": -1}]))
    err = assert_err(e3, "NF-ADP-006")
    assert err["path"] in ("$[0].id", "$[0].age"), err


# 4 round_trip 通过：examples + import→export→import；报告 schema/digest/人类摘要
def test_q04_roundtrip_pass_and_report(tmp_path: Path):
    root = tmp_path / "root"
    install_fixture(root, "csv-json")
    proc, envl = run_cli("test", "--id", "csv_json", "--root", str(root))
    assert proc.returncode == 0, envl or proc.stderr
    rep = envl["result"]
    assert_schema("nf-adapter-test-report", rep)
    assert rep["ok"] is True and rep["failed"] == 0 and rep["issues"] == []
    assert rep["examples_checked"] == 3 and rep["round_trips_checked"] == 3
    assert rep["checks_count"] == 6 and rep["passed"] == 6
    assert {c["id"] for c in rep["checks"]} == {"example:import-basic", "example:import-quoted", "example:export-basic",
                                                "round_trip:import-basic", "round_trip:import-quoted", "round_trip:export-basic"}
    assert all(c["ok"] is True for c in rep["checks"])
    assert rep["report_digest"] == digest_excluding(rep, ["report_digest"])
    _, envl2 = run_cli("test", "--id", "csv_json", "--root", str(root))
    assert envl2["result"] == rep, "test 报告必须确定性可重跑"
    # semantic_equal + compare_fields 断言也能通过
    doc = fixture("csv-json")
    doc["round_trip"] = {"assert": "semantic_equal", "compare_fields": ["id", "name"]}
    write_pkg(root, doc, dirname="csv_json")
    _, e3 = run_cli("test", "--id", "csv_json", "--root", str(root))
    assert e3["result"]["ok"] is True and e3["result"]["passed"] == 6
    # 人类摘要
    proc, _ = run_cli("test", "--id", "csv_json", "--root", str(root), json_mode=False)
    assert proc.returncode == 0 and "adapter test csv_json" in proc.stdout and "ok=true" in proc.stdout
    assert "examples=3" in proc.stdout and "PASS round_trip:import-basic" in proc.stdout


# 5 坏 round_trip：失败给 check_id/example/stage/path/reason；add 拒绝零写
def test_q05_broken_roundtrip_fail_location(tmp_path: Path):
    root = tmp_path / "root"
    install_fixture(root, "broken-roundtrip")
    proc, envl = run_cli("test", "--id", "broken_roundtrip", "--root", str(root))
    assert proc.returncode == 1 and envl["ok"] is False
    err = assert_err(envl, "NF-ADP-009")
    assert err["path"] == "$.round_trip[0].b", err
    rep = envl["result"]
    assert_schema("nf-adapter-test-report", rep)
    assert rep["ok"] is False and rep["failed"] == 1 and rep["passed"] == 3
    assert len(rep["issues"]) == 1
    it = rep["issues"][0]
    assert (it["check_id"], it["example"], it["index"], it["stage"], it["path"]) == (
        "round_trip:import-basic", "import-basic", 0, "round_trip", "$.round_trip[0].b")
    assert "期望 1" in it["reason"] and "实际 null" in it["reason"] and it["fix"]
    assert rep["report_digest"] == digest_excluding(rep, ["report_digest"])
    # 失败报告可重跑且稳定
    _, envl2 = run_cli("test", "--id", "broken_roundtrip", "--root", str(root))
    assert envl2["result"] == rep
    # add 拒绝坏适配器，store 零写
    root2 = tmp_path / "root2"
    proc, envl = run_cli("add", "--from", str(FX / "broken-roundtrip"), "--root", str(root2), "--confirm")
    assert proc.returncode == 1
    err = assert_err(envl, "NF-ADP-009")
    assert "拒绝安装" in err["message"] and "round_trip:import-basic" in err["message"]
    assert not (root2 / "adapters" / "broken_roundtrip").exists()
    # 人类模式失败也要有定位
    proc, _ = run_cli("test", "--id", "broken_roundtrip", "--root", str(root), json_mode=False)
    assert proc.returncode == 1 and "NF-ADP-009" in proc.stderr and "round_trip:import-basic" in proc.stdout
    assert "$.round_trip[0].b" in proc.stdout or "$.round_trip[0].b" in proc.stderr


# 6 缺输出字段：output_schema 失败给 path；test 给 stage=output_schema
def test_q06_missing_output_field_schema_fail(tmp_path: Path):
    root = tmp_path / "root"
    doc = fixture("broken-missing-output")
    assert doc["id"] == "broken_missing_output"
    install_fixture(root, "broken-missing-output")
    proc, envl = run_cli("run", "--id", "broken_missing_output", "--direction", "import", "--root", str(root), "--input-json", json.dumps({"name": "Ada"}))
    assert proc.returncode == 1
    err = assert_err(envl, "NF-ADP-008", "$.age")
    assert "age" in err["message"] and "output_schema" in err["message"] and err["fix"]
    proc, envl = run_cli("test", "--id", "broken_missing_output", "--root", str(root))
    assert proc.returncode == 1
    rep = envl["result"]
    assert_schema("nf-adapter-test-report", rep)
    assert rep["ok"] is False and rep["failed"] == 1 and rep["passed"] == 0
    it = rep["issues"][0]
    assert (it["check_id"], it["example"], it["stage"], it["path"]) == (
        "example:missing-age", "missing-age", "output_schema", "$.examples[0].output.age")
    assert "age" in it["reason"] and it["fix"]
    # 声明样例本身缺字段 → 静态校验拒绝（带 path）
    bad = fixture("csv-json")
    bad["examples"][0]["output"] = [{"id": 1, "name": "Alice"}]
    with pytest.raises(adapter.AdapterError) as ei:
        adapter.validate_package(seal(bad))
    assert ei.value.code == "NF-ADP-001" and ei.value.path == "$.examples[0].output[0].age", (ei.value.path, ei.value.message)


# 7 未知 op / 非法 transform 配置；无动态代码/子进程
def test_q07_unknown_op_and_safe_primitives(tmp_path: Path):
    root = tmp_path / "root"
    doc = fixture("csv-json")
    doc["transform"]["import"] = {"op": "eval_js"}
    write_pkg(root, doc, dirname="csv_json")
    proc, envl = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", json.dumps("id,name,age\n1,A,2\n"))
    err = assert_err(envl, "NF-ADP-005", "$.transform.import.op")
    assert "eval_js" in err["message"] and "csv_to_records" in err["fix"]
    _, envl = run_cli("verify", "--id", "csv_json", "--root", str(root))
    assert_err(envl, "NF-ADP-005", "$.transform.import.op")
    _, envl = run_cli("list", "--root", str(root))
    entry = envl["result"]["adapters"][0]
    assert entry["valid"] is False and entry["error"]["code"] == "NF-ADP-005" and entry["error"]["path"] == "$.transform.import.op"
    # 配置级非法
    for mutate, path in [
        (lambda d: d["transform"].__setitem__("import", {"op": "csv_to_records", "columns": ["id"], "delimiter": "::"}), "$.transform.import.delimiter"),
        (lambda d: d["transform"].__setitem__("import", {"op": "csv_to_records", "columns": ["id"], "extra": 1}), "$.transform.import.extra"),
        (lambda d: d["transform"].__setitem__("import", {"op": "csv_to_records", "columns": ["id"], "types": {"id": "float"}}), "$.transform.import.types.id"),
        (lambda d: d["transform"].__setitem__("export", {"op": "rename_keys", "map": {}}), "$.transform.export.map"),
    ]:
        d = copy.deepcopy(fixture("csv-json"))
        mutate(d)
        with pytest.raises(adapter.AdapterError) as ei:
            adapter.validate_package(seal(d))
        assert ei.value.code == "NF-ADP-005" and ei.value.path == path, (ei.value.code, ei.value.path, path)
    assert set(adapter.OPS) == {"csv_to_records", "records_to_csv", "rename_keys", "select_keys", "identity"}
    src = (CLI_DIR / "nf_app" / "adapter.py").read_text(encoding="utf-8")
    cmd_src = (CLI_DIR / "nf_app" / "commands" / "adapter_cmd.py").read_text(encoding="utf-8")
    for token in ("subprocess", "os.system", "eval(", "exec(", "__import__", "pickle"):
        assert token not in src and token not in cmd_src, token
    tree = ast.parse(src)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not (imported & {"subprocess", "socket", "pickle", "ctypes", "importlib", "os"}), imported
    called = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not (called & {"eval", "exec", "compile", "__import__", "open"}), called


# 8 新格式只加适配器包，不改核心：baseline 无 → add → run import/export 成功
def test_q08_new_adapter_package_no_core_change(tmp_path: Path):
    root = tmp_path / "root"
    _, envl = run_cli("list", "--root", str(root))
    assert envl["result"]["count"] == 0 and envl["result"]["valid_count"] == 0
    assert_err((run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", json.dumps("x")))[1], "NF-ADP-004", "$.id")
    assert_err((run_cli("test", "--id", "csv_json", "--root", str(root)))[1], "NF-ADP-004", "$.id")
    watched = [CLI_DIR / "nf_app" / "adapter.py", CLI_DIR / "nf_app" / "commands" / "adapter_cmd.py", CLI_DIR / "nf_app" / "cli.py",
               SCHEMA_DIR / "nf-adapter-package.schema.json"]
    before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in watched}
    proc, envl = run_cli("add", "--from", str(FX / "csv-json"), "--root", str(root), "--confirm")
    assert proc.returncode == 0, envl or proc.stderr
    add = envl["result"]
    assert add["schema"] == "nf-adapter-add/1" and add["adapter_id"] == "csv_json" and add["added"] is True and add["already"] is False
    assert add["examples_checked"] == 3 and add["failed"] == 0 and add["passed"] == 6
    assert add["adapter_digest"] == digest_excluding(fixture("csv-json"), ["adapter_digest"])
    assert add["add_digest"] == digest_excluding(add, ["add_digest"])
    assert (root / "adapters" / "csv_json" / "package.json").is_file()
    assert sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()) == ["adapters/csv_json/package.json"]
    after = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in watched}
    assert before == after, "新增格式不能改核心/运行时源码"
    src = (CLI_DIR / "nf_app" / "adapter.py").read_text(encoding="utf-8")
    for needle in ("csv_json", "rename_json", "broken_roundtrip", "broken_missing_output", "Dan \"D\""):
        assert needle not in src, needle
    _, envl = run_cli("list", "--root", str(root))
    assert envl["result"]["count"] == 1 and envl["result"]["valid_count"] == 1 and envl["result"]["adapters"][0]["id"] == "csv_json"
    _, envl = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", json.dumps("id,name,age\n9,Zoe,44\n"))
    assert envl["result"]["output"] == [{"id": 9, "name": "Zoe", "age": 44}]
    # 同摘要重复 add 幂等
    _, envl = run_cli("add", "--from", str(FX / "csv-json"), "--root", str(root), "--confirm")
    assert envl["result"]["added"] is False and envl["result"]["already"] is True
    assert envl["result"]["adapter_digest"] == add["adapter_digest"]


# 9 drop-in 自动发现：放包即 list/show/run；新放第三个包无需重启
def test_q09_dropin_auto_list_show(tmp_path: Path):
    root = tmp_path / "root"
    install_fixture(root, "csv-json")
    install_fixture(root, "rename-json")
    _, envl = run_cli("list", "--root", str(root))
    lst = envl["result"]
    assert lst["schema"] == "nf-adapter-list/1" and lst["count"] == 2 and lst["valid_count"] == 2 and lst["invalid_count"] == 0
    assert [a["id"] for a in lst["adapters"]] == ["csv_json", "rename_json"]
    assert lst["list_digest"] == digest_excluding(lst, ["list_digest"])
    _, envl = run_cli("show", "--id", "csv_json", "--root", str(root))
    show = envl["result"]
    assert show["schema"] == "nf-adapter-show/1" and show["adapter"]["id"] == "csv_json"
    assert show["adapter_digest"] == fixture("csv-json")["adapter_digest"]
    assert show["contract"]["supported"] == ">=1.0.0 <2.0.0" and show["contract"]["actual"] == "1.0.0"
    assert show["show_digest"] == digest_excluding(show, ["show_digest"])
    assert show["adapter"]["transform"]["import"]["op"] == "csv_to_records"
    # import-only 包能 import、不能 export（方向错误带 path/fix）
    _, envl = run_cli("run", "--id", "rename_json", "--direction", "import", "--root", str(root), "--input-json", json.dumps({"fullName": "Eve", "age": 22}))
    assert envl["result"]["output"] == {"name": "Eve", "age": 22}
    _, envl = run_cli("run", "--id", "rename_json", "--direction", "export", "--root", str(root), "--input-json", json.dumps({"name": "Eve", "age": 22}))
    err = assert_err(envl, "NF-ADP-011", "$.direction")
    assert "import" in err["message"] and "export" in err["message"]
    # drop-in 再放一个身份 JSON 包：list 立即发现（不重启/不改代码）
    ident = {"schema": "nf-adapter-package/1", "id": "identity_json", "format": "json-object", "direction": "import",
             "contract_version": "1.2.3", "input_schema": {"type": "object"}, "output_schema": {"type": "object"},
             "transform": {"import": {"op": "identity"}},
             "examples": [{"name": "id-basic", "direction": "import", "input": {"k": [1, True, "v"]}, "output": {"k": [1, True, "v"]}}],
             "round_trip": None}
    write_pkg(root, ident)
    _, envl = run_cli("list", "--root", str(root))
    assert envl["result"]["count"] == 3 and [a["id"] for a in envl["result"]["adapters"]] == ["csv_json", "identity_json", "rename_json"]
    _, envl = run_cli("run", "--id", "identity_json", "--direction", "import", "--root", str(root), "--input-json", json.dumps({"k": [1, True, "v"]}))
    assert envl["result"]["output"] == {"k": [1, True, "v"]}
    _, envl = run_cli("test", "--id", "identity_json", "--root", str(root))
    assert envl["result"]["ok"] is True and envl["result"]["round_trips_checked"] == 0 and envl["result"]["passed"] == 1
    assert_err((run_cli("show", "--id", "missing", "--root", str(root)))[1], "NF-ADP-004", "$.id")


# 10 卸载：缺 --confirm 零写；remove 后不可用；zip 重装
def test_q10_uninstall_confirm_and_zip_readd(tmp_path: Path):
    root = tmp_path / "root"
    install_fixture(root, "csv-json")
    before = snapshot(root)
    proc, envl = run_cli("remove", "--id", "csv_json", "--root", str(root))
    assert proc.returncode == 3
    err = assert_err(envl, "NF-ADP-010")
    assert "--confirm" in err["message"] and snapshot(root) == before
    # add 缺 --confirm 同样零写
    _, envl = run_cli("add", "--from", str(FX / "csv-json"), "--root", str(root))
    assert envl["exit"] == 3
    assert_err(envl, "NF-ADP-010") and snapshot(root) == before
    # id 路径穿越拒绝
    _, envl = run_cli("remove", "--id", "../escape", "--root", str(root), "--confirm")
    assert_err(envl, "NF-ADP-004", "$.id") and snapshot(root) == before
    # 真正卸载
    proc, envl = run_cli("remove", "--id", "csv_json", "--root", str(root), "--confirm")
    assert proc.returncode == 0, envl or proc.stderr
    rem = envl["result"]
    assert rem["schema"] == "nf-adapter-remove/1" and rem["removed"] is True and rem["adapter_id"] == "csv_json"
    assert rem["remove_digest"] == digest_excluding(rem, ["remove_digest"])
    assert not (root / "adapters" / "csv_json").exists()
    _, envl = run_cli("list", "--root", str(root))
    assert envl["result"]["count"] == 0
    assert_err((run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", json.dumps("x")))[1], "NF-ADP-004", "$.id")
    assert_err((run_cli("test", "--id", "csv_json", "--root", str(root)))[1], "NF-ADP-004", "$.id")
    assert_err((run_cli("remove", "--id", "csv_json", "--root", str(root), "--confirm"))[1], "NF-ADP-004", "$.id")
    # zip 重装（package.json 在 zip 根）
    zp = tmp_path / "csv_json.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.write(FX / "csv-json" / "package.json", "package.json")
    proc, envl = run_cli("add", "--from", str(zp), "--root", str(root), "--confirm")
    assert proc.returncode == 0, envl or proc.stderr
    assert envl["result"]["adapter_id"] == "csv_json" and envl["result"]["added"] is True
    _, envl = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", json.dumps("id,name,age\n1,A,2\n"))
    assert envl["result"]["output"] == [{"id": 1, "name": "A", "age": 2}]
    # 坏 zip（两个候选 package.json）拒绝
    badz = tmp_path / "bad.zip"
    with zipfile.ZipFile(badz, "w") as zf:
        zf.writestr("package.json", "{}")
        zf.writestr("other/package.json", "{}")
    _, envl = run_cli("add", "--from", str(badz), "--root", str(tmp_path / "root_bad"), "--confirm")
    assert_err(envl, "NF-ADP-001") and "zip" in envl["error"]["message"]


# 11 坏 manifest / 非法 JSON：可读 code+path+fix；list 不崩；add 拒绝零写
def test_q11_bad_manifest_rejected(tmp_path: Path):
    base = fixture("csv-json")
    cases = []
    d = copy.deepcopy(base); d.pop("input_schema"); cases.append(("NF-ADP-001", "$.input_schema", d))
    d = copy.deepcopy(base); d["extra"] = True; cases.append(("NF-ADP-001", "$.extra", d))
    d = copy.deepcopy(base); d["id"] = "../evil"; cases.append(("NF-ADP-001", "$.id", d))
    d = copy.deepcopy(base); d["direction"] = "sideways"; cases.append(("NF-ADP-001", "$.direction", d))
    d = copy.deepcopy(base); d["input_schema"] = {}; cases.append(("NF-ADP-001", "$.input_schema", d))
    d = copy.deepcopy(base); d["input_schema"] = {"type": 123}; cases.append(("NF-ADP-001", "$.input_schema", d))
    d = copy.deepcopy(base); d["examples"] = []; cases.append(("NF-ADP-001", "$.examples", d))
    d = copy.deepcopy(base); del d["transform"]["import"]; cases.append(("NF-ADP-005", "$.transform.import", d))
    d = copy.deepcopy(base); d["examples"][0]["input"] = 123; cases.append(("NF-ADP-001", "$.examples[0].input", d))
    d = copy.deepcopy(base); del d["round_trip"]; cases.append(("NF-ADP-001", "$.round_trip", d))
    for code, path, doc in cases:
        with pytest.raises(adapter.AdapterError) as ei:
            adapter.validate_package(seal(doc))
        assert (ei.value.code, ei.value.path) == (code, path), (code, path, ei.value.code, ei.value.path, ei.value.message)
        assert ei.value.message and ei.value.fix
    # CLI：verify/run/list/add 全部给可读失败
    root = tmp_path / "root"
    bad = copy.deepcopy(base); bad.pop("output_schema")
    write_pkg(root, bad, dirname="bad_one")
    proc, envl = run_cli("verify", "--id", "bad_one", "--root", str(root))
    assert proc.returncode == 1
    err = assert_err(envl, "NF-ADP-001", "$.output_schema")
    assert "output_schema" in err["message"]
    proc, envl = run_cli("run", "--id", "bad_one", "--direction", "import", "--root", str(root), "--input-json", json.dumps("x"))
    assert proc.returncode == 1 and assert_err(envl, "NF-ADP-001", "$.output_schema")
    _, envl = run_cli("list", "--root", str(root))
    entry = envl["result"]["adapters"][0]
    assert envl["result"]["invalid_count"] == 1 and entry["error"]["code"] == "NF-ADP-001" and entry["error"]["path"] == "$.output_schema"
    fresh = tmp_path / "fresh"
    proc, envl = run_cli("add", "--from", str(root / "adapters" / "bad_one"), "--root", str(fresh), "--confirm")
    assert proc.returncode == 1 and assert_err(envl, "NF-ADP-001", "$.output_schema")
    assert not (fresh / "adapters").exists(), "坏包 add 必须零写"
    # 非法 JSON：list 标 invalid，verify 报 NF-ADP-012 带位置与修复
    root2 = tmp_path / "root2"
    pj = root2 / "adapters" / "bad_json" / "package.json"
    pj.parent.mkdir(parents=True)
    pj.write_text("{not json", encoding="utf-8")
    _, envl = run_cli("list", "--root", str(root2))
    entry = envl["result"]["adapters"][0]
    assert entry["valid"] is False and entry["error"]["code"] == "NF-ADP-012" and entry["error"]["path"] == "$"
    assert "JSON" in entry["error"]["message"] and entry["error"]["fix"]
    _, envl = run_cli("verify", "--id", "bad_json", "--root", str(root2))
    err = assert_err(envl, "NF-ADP-012", "$")
    assert "第 1 行" in err["message"]


# 12 摘要篡改：NF-ADP-002 path=$.adapter_digest；修回摘要后可恢复
def test_q12_tamper_digest_detected_and_readable(tmp_path: Path):
    root = tmp_path / "root"
    install_fixture(root, "csv-json")
    pj = root / "adapters" / "csv_json" / "package.json"
    doc = json.loads(pj.read_text(encoding="utf-8"))
    good = copy.deepcopy(doc)
    doc["output_schema"]["title"] = "tampered-after-sign"
    assert doc["adapter_digest"] == good["adapter_digest"]
    pj.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    _, envl = run_cli("list", "--root", str(root))
    entry = envl["result"]["adapters"][0]
    assert entry["valid"] is False and entry["error"]["code"] == "NF-ADP-002" and entry["error"]["path"] == "$.adapter_digest"
    assert "不一致" in entry["error"]["message"] and "sha256" in entry["error"]["fix"]
    for args in (("verify", "--id", "csv_json", "--root", str(root)),
                 ("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", json.dumps("id,name,age\n1,A,2\n")),
                 ("test", "--id", "csv_json", "--root", str(root))):
        proc, envl = run_cli(*args)
        assert proc.returncode == 1, args
        err = assert_err(envl, "NF-ADP-002", "$.adapter_digest")
        assert err["message"] and "sha256" in err["fix"]
    # 按 fix 重算摘要后恢复通过
    doc["adapter_digest"] = adapter.compute_adapter_digest(doc)
    pj.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    proc, envl = run_cli("verify", "--id", "csv_json", "--root", str(root))
    assert proc.returncode == 0 and envl["result"]["ok"] is True
    proc, envl = run_cli("test", "--id", "csv_json", "--root", str(root))
    assert proc.returncode == 0 and envl["result"]["ok"] is True
    # 摘要本身改成另一个合法 hex 也拒绝
    doc["adapter_digest"] = "f" * 64
    pj.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    _, envl = run_cli("verify", "--id", "csv_json", "--root", str(root))
    assert_err(envl, "NF-ADP-002", "$.adapter_digest")


# 13 契约版本不符可读拒绝；1.x 允许；schema 版本错
def test_q13_contract_version_reject(tmp_path: Path):
    base = fixture("csv-json")
    d = copy.deepcopy(base); d["contract_version"] = "2.0.0"
    with pytest.raises(adapter.AdapterError) as ei:
        adapter.validate_package(seal(d))
    assert (ei.value.code, ei.value.path) == ("NF-ADP-003", "$.contract_version")
    assert "2.0.0" in ei.value.message and ">=1.0.0 <2.0.0" in ei.value.message and ei.value.fix
    root = tmp_path / "root"
    write_pkg(root, d, dirname="csv_json")
    proc, envl = run_cli("verify", "--id", "csv_json", "--root", str(root))
    assert proc.returncode == 1
    err = assert_err(envl, "NF-ADP-003", "$.contract_version")
    assert ">=1.0.0 <2.0.0" in err["message"]
    # 1.x 允许（运行时支持范围 >=1.0.0 <2.0.0）
    for okv in ("1.0.0", "1.9.9"):
        d2 = copy.deepcopy(base); d2["contract_version"] = okv
        adapter.validate_package(seal(d2))
    write_pkg(root, d2, dirname="csv_json")
    proc, envl = run_cli("verify", "--id", "csv_json", "--root", str(root))
    assert proc.returncode == 0 and envl["result"]["contract_version"] == "1.9.9"
    # 非法 semver
    d3 = copy.deepcopy(base); d3["contract_version"] = "1.0"
    with pytest.raises(adapter.AdapterError) as ei:
        adapter.validate_package(seal(d3))
    assert (ei.value.code, ei.value.path) == ("NF-ADP-001", "$.contract_version")
    # 包 schema 版本错
    d4 = copy.deepcopy(base); d4["schema"] = "nf-adapter-package/2"
    with pytest.raises(adapter.AdapterError) as ei:
        adapter.validate_package(seal(d4))
    assert (ei.value.code, ei.value.path) == ("NF-ADP-003", "$.schema")
    d5 = copy.deepcopy(base); d5["schema"] = "something-else/1"
    with pytest.raises(adapter.AdapterError) as ei:
        adapter.validate_package(seal(d5))
    assert (ei.value.code, ei.value.path) == ("NF-ADP-001", "$.schema")


# 14 报告 schema/确定性/只读权限矩阵/未知适配器/性能/人类摘要
def test_q14_report_schemas_permissions_perf(tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    install_fixture(root, "csv-json")
    env = dict(os.environ); env["PYTHONPATH"] = str(CLI_DIR); env["PYTHONIOENCODING"] = "utf-8"
    csv_in = json.dumps("id,name,age\n1,Alice,30\n2,Bob,25\n")
    # 只读矩阵：list/show/run/test/verify 不得改 root 任何字节
    before = snapshot(root)
    _, e_list = run_cli("list", "--root", str(root))
    _, e_show = run_cli("show", "--id", "csv_json", "--root", str(root))
    _, e_run = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", csv_in)
    _, e_test = run_cli("test", "--id", "csv_json", "--root", str(root))
    _, e_verify = run_cli("verify", "--id", "csv_json", "--root", str(root))
    assert snapshot(root) == before, "只读命令不得写 store"
    assert_schema("nf-adapter-run", e_run["result"])
    assert_schema("nf-adapter-test-report", e_test["result"])
    assert_schema("nf-adapter-verify", e_verify["result"])
    assert e_test["result"]["report_digest"] == digest_excluding(e_test["result"], ["report_digest"])
    assert e_verify["result"]["verify_digest"] == digest_excluding(e_verify["result"], ["verify_digest"])
    assert e_show["result"]["show_digest"] == digest_excluding(e_show["result"], ["show_digest"])
    assert e_list["result"]["list_digest"] == digest_excluding(e_list["result"], ["list_digest"])
    # 确定性：同输入两次 run 结果逐字段一致
    _, e_run2 = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", csv_in)
    assert e_run2["result"] == e_run["result"]
    # 人类摘要
    proc, _ = run_cli("list", "--root", str(root), json_mode=False)
    assert proc.returncode == 0 and "valid=1" in proc.stdout and "csv_json" in proc.stdout
    proc, _ = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", csv_in, json_mode=False)
    assert proc.returncode == 0 and "adapter run csv_json [import] ok=true" in proc.stdout and "output:" in proc.stdout
    proc, _ = run_cli("verify", "--id", "csv_json", "--root", str(root), json_mode=False)
    assert proc.returncode == 0 and "adapter verify csv_json" in proc.stdout and "PASS digest" in proc.stdout
    # 未知适配器：code/path/fix 可读 + 人类模式三行
    proc, envl = run_cli("run", "--id", "nope", "--direction", "import", "--root", str(root), "--input-json", csv_in)
    assert proc.returncode == 2 and assert_err(envl, "NF-ADP-004", "$.id")
    proc, _ = run_cli("run", "--id", "nope", "--direction", "import", "--root", str(root), "--input-json", csv_in, json_mode=False)
    assert proc.returncode == 2 and "NF-ADP-004" in proc.stderr and "位置: $.id" in proc.stderr and "修复:" in proc.stderr
    # 坏输入 JSON / 缺输入 / 非法方向
    _, envl = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", "{oops")
    assert assert_err(envl, "NF-ADP-012", "$")["message"]
    _, envl = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root))
    assert_err(envl, "NF-ADP-012")
    proc, envl = run_cli("run", "--id", "csv_json", "--direction", "sideways", "--root", str(root), "--input-json", csv_in)
    assert proc.returncode == 2 and envl["error"]["code"] == "NF-E-003"
    with pytest.raises(adapter.AdapterError) as ei:
        adapter.run_adapter(root, "csv_json", "sideways", "x")
    assert (ei.value.code, ei.value.path) == ("NF-ADP-011", "$.direction")
    # 性能：同进程 30 次 run（含校验+transform+输出 schema）+ 单次 CLI
    t0 = time.perf_counter()
    outs = [adapter.run_adapter(root, "csv_json", "import", "id,name,age\n1,Alice,30\n") for _ in range(30)]
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v6_64_e2e.elapsed.max", budget_ms=5000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert len({r["run_digest"] for r in outs}) == 1
    t1 = time.perf_counter()
    proc, envl = run_cli("run", "--id", "csv_json", "--direction", "import", "--root", str(root), "--input-json", csv_in)
    cli_elapsed = time.perf_counter() - t1
    assert proc.returncode == 0, '单次 CLI run 过慢：%.3fs' % cli_elapsed
    perf_results.append(perf_gate.check_samples("v6_64_e2e.cli_elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(cli_elapsed) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)
