"""V7-78 适配器兼容矩阵（nf-adapter-matrix/1）e2e（14 道）。

T01 6 份 closed schema / NF-AMX-001..004 / 6 子命令 / 纯 Python / docs §140 / plan §10 / 恰好 14 道；
T02 fixtures 最终 LF 字节摘要 + examples 固定事实重放；
T03 多适配器/多格式/方向/SemVer + closed schema 拒坏形状；
T04 query 按格式/方向/别名 + 未知 format not_found；
T05 supported_fields/lossy_fields 声明、排序、不重叠；
T06 loss-check 丢字段先告知（reason/impact/severity）+ unknown；
T07 无丢声明 none、未知字段不冒充支持、非法字段；
T08 tested_status 推导 + report counts；
T09 failed 主导 + 仅 not_tested/无 cases 不得 pass（临时重签矩阵验证）；
T10 counts/summary/case_counts 复算 + tamper counts；
T11 样例摘要真实、文件改/缺/不可读→stale 且全部命令 fail-closed；
T12 tamper 矩阵/字段/loss reason/测试/样例摘要/方向/版本→invalid（含重签后语义不自洽/非 canonical）；
T13 --expect-digest 过期 stale、非 hex、未知格式、结果 digest 可复算；
T14 CLI human/help/只读不写/性能/hygiene/旧命令回归/恰好 14。
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import copy
import io
import json
import shutil
import sys
import time
from pathlib import Path

from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import adapter_matrix as am  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
import perf_gate

FX = FIXTURES / "adapter_matrix"
SCHEMA_ROOT = SCHEMA_DIR / "adapter_matrix"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-78_ADAPTER_COMPATIBILITY_MATRIX_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "adapter_matrix.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "adapter_matrix_cmd.py"
TEST_FILE = Path(__file__).resolve()
BOM = bytes([0xEF, 0xBB, 0xBF])
NL = bytes([10])
SCHEMA_NAMES = [
    "nf-adapter-matrix.schema.json",
    "nf-adapter-matrix-list.schema.json",
    "nf-adapter-matrix-query.schema.json",
    "nf-adapter-matrix-loss-check.schema.json",
    "nf-adapter-matrix-report.schema.json",
    "nf-adapter-matrix-verify.schema.json",
    "nf-adapter-matrix-test-report.schema.json",
]
RESULT_SCHEMAS = {
    "nf-adapter-matrix/1": "nf-adapter-matrix.schema.json",
    "nf-adapter-matrix-list/1": "nf-adapter-matrix-list.schema.json",
    "nf-adapter-matrix-query/1": "nf-adapter-matrix-query.schema.json",
    "nf-adapter-matrix-loss-check/1": "nf-adapter-matrix-loss-check.schema.json",
    "nf-adapter-matrix-report/1": "nf-adapter-matrix-report.schema.json",
    "nf-adapter-matrix-verify/1": "nf-adapter-matrix-verify.schema.json",
    "nf-adapter-matrix-test-report/1": "nf-adapter-matrix-test-report.schema.json",
}
EXPECTED_TESTS = [
    "test_t01_schemas_errorcodes_cli_docs_pure_python",
    "test_t02_fixtures_lf_bytes_examples_replay",
    "test_t03_multiple_adapters_formats_directions_schema",
    "test_t04_query_by_format_direction_alias_unknown_notfound",
    "test_t05_supported_fields_and_lossy_declarations",
    "test_t06_loss_check_upfront_lost_fields_reason_impact",
    "test_t07_loss_check_no_loss_none_unknown_separate",
    "test_t08_tested_status_derivation_and_report_counts",
    "test_t09_failed_dominates_and_pass_requires_passed_sample",
    "test_t10_counts_summary_case_counts_recompute",
    "test_t11_sample_digests_real_change_missing_stale_fail_closed",
    "test_t12_tamper_matrix_fields_loss_reasons_tests_direction_version",
    "test_t13_expect_digest_unknown_format_and_digest_recompute",
    "test_t14_cli_human_help_readonly_perf_hygiene_regression_exactly_14",
]
VALIDATORS: dict = {}
PARSER = None
STD_ROOTS = {"__future__", "re", "datetime", "pathlib", "typing"}
EXPECTED_STATUS = {
    "md-export": "pass", "md-import": "not_tested", "docx-import": "pass", "docx-export": "fail",
    "html-export": "pass", "html-import": "not_tested", "json-roundtrip": "pass",
}


def _v(name: str):
    v = VALIDATORS.get(name)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8")))
        VALIDATORS[name] = v
    return v


def _validate(name: str, value: object) -> None:
    _v(name).validate(value)


def _invalid(name: str, value: object) -> None:
    assert not _v(name).is_valid(value), "schema %s 不应接受该坏形状" % name


class _InProcResult:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.returncode = code
        self.stdout = out
        self.stderr = err

    def envelope(self) -> dict:
        text = self.stdout.strip()
        assert text, "stdout 为空；stderr=%s" % self.stderr[:1000]
        assert chr(10) not in text, "--json 必须是单行 JSON"
        env = json.loads(text)
        assert set(env) == {"ok", "exit", "result", "error"}, env
        assert env["exit"] == self.returncode, (env["exit"], self.returncode)
        assert env["ok"] is (env["exit"] == 0), env
        if env["exit"] != 0:
            assert env["error"] and env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env
        return env


def _run_raw(argv: list[str]) -> _InProcResult:
    global PARSER
    out = io.StringIO()
    err = io.StringIO()
    if PARSER is None:
        PARSER = nf_cli.build_parser()
    orig = nf_cli.build_parser
    nf_cli.build_parser = lambda: PARSER
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = nf_cli.main(list(argv))
            except SystemExit as exc:
                code = int(exc.code or 0)
    finally:
        nf_cli.build_parser = orig
    return _InProcResult(int(code or 0), out.getvalue(), err.getvalue())


def _argv(args: tuple, matrix: Path | None, samples: Path | None) -> list[str]:
    argv = ["--json", "adapter-matrix", *args]
    if matrix is not None:
        argv += ["--matrix", str(matrix)]
    if samples is not None:
        argv += ["--samples", str(samples)]
    return argv


def _am(*args: str, matrix: Path | None = None, samples: Path | None = None) -> _InProcResult:
    return _run_raw(_argv(args, matrix, samples))


def _ok(*args: str, matrix: Path | None = None, samples: Path | None = None) -> dict:
    env = _am(*args, matrix=matrix, samples=samples).envelope()
    assert env["exit"] == 0 and env["ok"] is True and env["error"] is None, env
    r = env["result"]
    if isinstance(r, dict) and r.get("schema") in RESULT_SCHEMAS:
        _validate(RESULT_SCHEMAS[r["schema"]], r)
    return r


def _rej(code: str, *args: str, matrix: Path | None = None, samples: Path | None = None,
         exit_code: int | None = None) -> dict:
    env = _am(*args, matrix=matrix, samples=samples).envelope()
    assert env["ok"] is False and env["exit"] != 0, env
    assert env["error"]["code"] == code, (args, env["error"])
    assert env["error"]["message"] and env["error"]["fix"]
    if exit_code is not None:
        assert env["exit"] == exit_code, (args, env)
    if code in ("NF-AMX-003", "NF-AMX-004"):
        rep = env["result"]
        assert isinstance(rep, dict) and rep.get("schema") == "nf-adapter-matrix-verify/1", env["result"]
        _validate("nf-adapter-matrix-verify.schema.json", rep)
        assert rep["state"] == ("invalid" if code == "NF-AMX-003" else "stale"), rep
        assert rep["verified"] is False, rep
    return env


def _matrix() -> dict:
    return loads_strict((FX / "matrix.json").read_bytes())


def _write_matrix(path: Path, obj: dict) -> Path:
    path.write_bytes(canonical_bytes(obj) + NL)
    return path


def _reseal(obj: dict, *, counts: bool = True, summary: bool = True) -> dict:
    if counts:
        obj["counts"] = am._expected_counts(obj["adapters"])
    if summary:
        obj["summary"] = am._expected_summary(obj["adapters"])
    obj["matrix_digest"] = digest({k: v for k, v in obj.items() if k != "matrix_digest"})
    return obj


def _body_without(obj: dict, key: str) -> dict:
    return {k: v for k, v in obj.items() if k != key}


def _assert_issue(env: dict, code: str) -> None:
    codes = [i["code"] for i in env["result"]["issues"]]
    assert code in codes, (code, codes)


def _import_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                out.add("__relative__")
            elif node.module:
                out.add(node.module.split(".")[0])
    return out


def _assert_closed(node: object) -> None:
    if isinstance(node, dict):
        if node.get("type") == "object" and "properties" in node:
            assert node.get("additionalProperties") is False, node
            props = set(node["properties"])
            req = set(node.get("required", []))
            assert req <= props, (req - props)
        for value in node.values():
            _assert_closed(value)
    elif isinstance(node, list):
        for value in node:
            _assert_closed(value)


def test_t01_schemas_errorcodes_cli_docs_pure_python() -> None:
    assert len(SCHEMA_NAMES) == 7
    for name in SCHEMA_NAMES:
        p = SCHEMA_ROOT / name
        raw = p.read_bytes()
        assert raw.endswith(NL) and not raw.startswith(BOM) and b"\r" not in raw, name
        doc = json.loads(raw.decode("utf-8"))
        assert doc["$schema"] == "https://json-schema.org/draft/2020-12/schema", name
        assert doc["type"] == "object" and doc["additionalProperties"] is False, name
        assert set(doc["required"]) == set(doc["properties"]), name
        _assert_closed(doc)
        assert doc["$id"].endswith("/adapter_matrix/" + name), doc["$id"]
    matrix = _matrix()
    _validate("nf-adapter-matrix.schema.json", matrix)
    _validate("nf-adapter-matrix-list.schema.json", am.list_adapters())
    _validate("nf-adapter-matrix-query.schema.json", am.query("markdown"))
    _validate("nf-adapter-matrix-loss-check.schema.json", am.loss_check("markdown", "title,comments", direction="export"))
    _validate("nf-adapter-matrix-report.schema.json", am.report())
    _validate("nf-adapter-matrix-verify.schema.json", am.verify())
    _validate("nf-adapter-matrix-test-report.schema.json", am.test_report())
    codes = {row["code"]: row for row in json.loads(CODES_FILE.read_text(encoding="utf-8"))["codes"]}
    expected_codes = {"NF-AMX-001": 2, "NF-AMX-002": 3, "NF-AMX-003": 3, "NF-AMX-004": 3}
    assert sorted(c for c in codes if c.startswith("NF-AMX-")) == sorted(expected_codes)
    for code, exit_code in expected_codes.items():
        row = codes[code]
        assert row["exit"] == exit_code and row["severity"] == "error" and row["message"] and row["fix"], code
    assert _import_roots(MODULE) <= (STD_ROOTS | {"__relative__"}), _import_roots(MODULE)
    assert _import_roots(CMD_MODULE) <= {"__future__", "__relative__"}, _import_roots(CMD_MODULE)
    for banned in ("subprocess", "socket", "requests", "urllib", "ctypes", "http"):
        assert banned not in _import_roots(MODULE) and banned not in _import_roots(CMD_MODULE)
    parser = nf_cli.build_parser()
    sub = None
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            sub = action
            break
    assert sub is not None and "adapter-matrix" in sub.choices
    names = [a for a in sub.choices["adapter-matrix"]._actions if isinstance(a, argparse._SubParsersAction)][0].choices
    assert sorted(names) == ["list", "loss-check", "query", "report", "show", "test-report", "verify"], sorted(names)
    help_text = _run_raw(["--help"]).stdout
    assert "adapter-matrix" in help_text
    am_help = _run_raw(["adapter-matrix", "--help"]).stdout
    assert "--matrix" in am_help and "--samples" in am_help
    for name in ("show", "list", "query", "loss-check", "report", "test-report", "verify"):
        r = _run_raw(["adapter-matrix", name, "--help"])
        assert r.returncode == 0 and ("nf-app adapter-matrix " + name) in r.stdout, (name, r.stderr)
    cli_doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 140. `nf adapter-matrix` 子命令" in cli_doc
    for token in ("nf-adapter-matrix/1", "loss-check", "not_tested", "NF-AMX-002", "MCP/Studio 如实未做", "test_v7_78_e2e.py"):
        assert token in cli_doc, token
    assert b"\r" not in CLI_DOC.read_bytes()
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "S1–S5" in plan and "test_v7_78_e2e.py" in plan
    assert b"\r" not in PLAN_DOC.read_bytes()
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    names_found = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert names_found == EXPECTED_TESTS and len(names_found) == 14, names_found


def test_t02_fixtures_lf_bytes_examples_replay() -> None:
    raw = (FX / "matrix.json").read_bytes()
    assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL)
    m = loads_strict(raw)
    assert canonical_bytes(m) + NL == raw
    ex = loads_strict((FX / "examples.json").read_bytes())
    assert ex["schema"] == "nf-adapter-matrix-examples/1"
    assert ex["matrix_sha256"] == sha256_hex(raw)
    assert ex["matrix_digest"] == m["matrix_digest"]
    rows = ex["samples"]
    assert len(rows) == 8
    pins = {}
    for a in m["adapters"]:
        for c in a["tested_cases"]:
            assert c["sample"] not in pins
            pins[c["sample"]] = c["sample_digest"]
    assert set(pins) == {row["path"] for row in rows}
    for row in rows:
        data = (FX / row["path"]).read_bytes()
        assert sha256_hex(data) == row["sha256"] == pins[row["path"]], row["path"]
        assert len(data) == row["bytes"]
        assert data.endswith(NL) and not data.startswith(BOM) and b"\r" not in data
    assert ex["expected"]["counts"] == m["counts"] == am._expected_counts(m["adapters"])
    assert ex["expected"]["summary"] == m["summary"] == am._expected_summary(m["adapters"])
    rep = _ok("report")
    assert {a["id"]: a["tested_status"] for a in rep["adapters"]} == ex["expected"]["tested_status"]
    for aid, cc in ex["expected"]["case_counts"].items():
        got = next(a for a in rep["adapters"] if a["id"] == aid)["case_counts"]
        assert got == cc, (aid, got, cc)
    assert _ok("show") == m
    v = _ok("verify")
    assert v["state"] == "current" and v["verified"] is True and v["issues"] == []
    assert v["matrix_digest"] == m["matrix_digest"]


def test_t03_multiple_adapters_formats_directions_schema() -> None:
    m = _ok("show")
    _validate("nf-adapter-matrix.schema.json", m)
    assert m["schema"] == "nf-adapter-matrix/1" and m["id"] == "admx_v7_78_compat"
    adapters = m["adapters"]
    assert len(adapters) == 7
    ids = [a["id"] for a in adapters]
    assert len(set(ids)) == 7 and set(ids) == set(EXPECTED_STATUS)
    assert {a["format"] for a in adapters} == {"markdown", "docx", "html", "json"}
    assert {a["direction"] for a in adapters} == {"import", "export", "both"}
    rt = next(a for a in adapters if a["id"] == "json-roundtrip")
    assert rt["direction"] == "both" and rt["adapter_version"] == "3.0.0"
    assert rt["formats"] == ["json", "ndjson"]
    sem = am.SEMVER_RE
    for a in adapters:
        assert sem.fullmatch(a["adapter_version"]), a
    base = _matrix()
    bad1 = copy.deepcopy(base)
    del bad1["adapters"][0]["adapter_version"]
    _invalid("nf-adapter-matrix.schema.json", bad1)
    bad2 = copy.deepcopy(base)
    bad2["adapters"][0]["extra"] = 1
    _invalid("nf-adapter-matrix.schema.json", bad2)
    bad3 = copy.deepcopy(base)
    bad3["adapters"][0]["direction"] = "sideways"
    _invalid("nf-adapter-matrix.schema.json", bad3)
    bad4 = copy.deepcopy(base)
    bad4["adapters"][0]["adapter_version"] = "1.2"
    _invalid("nf-adapter-matrix.schema.json", bad4)
    bad5 = copy.deepcopy(base)
    bad5["adapters"][0]["supported_fields"] = []
    _invalid("nf-adapter-matrix.schema.json", bad5)
    bad6 = copy.deepcopy(base)
    bad6["adapters"][0]["lossy_fields"][0].pop("reason")
    _invalid("nf-adapter-matrix.schema.json", bad6)
    bad7 = copy.deepcopy(base)
    bad7["adapters"][0]["tested_cases"][0]["status"] = "skipped"
    _invalid("nf-adapter-matrix.schema.json", bad7)
    bad8 = copy.deepcopy(base)
    bad8["schema"] = "nf-adapter-matrix/2"
    _invalid("nf-adapter-matrix.schema.json", bad8)
    bad9 = copy.deepcopy(base)
    bad9["unexpected"] = True
    _invalid("nf-adapter-matrix.schema.json", bad9)
    lst = _ok("list")
    assert lst["count"] == 7 and lst["summary"] == m["summary"] and lst["counts"] == m["counts"]
    assert [a["id"] for a in lst["adapters"]] == sorted(EXPECTED_STATUS)
    for item in lst["adapters"]:
        assert isinstance(item["formats"], list) and item["format"] in item["formats"]
        assert item["tested_status"] == EXPECTED_STATUS[item["id"]]


def test_t04_query_by_format_direction_alias_unknown_notfound() -> None:
    md = _ok("query", "--format", "markdown")
    assert md["schema"] == "nf-adapter-matrix-query/1"
    assert [a["id"] for a in md["adapters"]] == ["md-export", "md-import"] and md["count"] == 2
    assert md["query"] == {"format": "markdown", "direction": None}
    assert md["query_digest"] == digest(_body_without(md, "query_digest"))

    def ids(*args: str) -> list[str]:
        return [a["id"] for a in _ok(*args)["adapters"]]

    assert ids("query", "--format", "markdown", "--direction", "export") == ["md-export"]
    assert ids("query", "--format", "markdown", "--direction", "import") == ["md-import"]
    assert ids("query", "--format", "docx", "--direction", "import") == ["docx-import"]
    assert ids("query", "--format", "docx", "--direction", "export") == ["docx-export"]
    assert ids("query", "--format", "html") == ["html-export", "html-import"]
    assert ids("query", "--format", "html", "--direction", "import") == ["html-import"]
    assert ids("query", "--format", "html", "--direction", "export") == ["html-export"]
    assert ids("query", "--format", "json") == ["json-roundtrip"]
    assert ids("query", "--format", "ndjson") == ["json-roundtrip"]
    assert ids("query", "--format", "json", "--direction", "import") == ["json-roundtrip"]
    assert ids("query", "--format", "json", "--direction", "export") == ["json-roundtrip"]
    md_export = _ok("query", "--format", "markdown", "--direction", "export")["adapters"][0]
    assert md_export["adapter_version"] == "1.2.0" and md_export["tested_status"] == "pass"
    assert md_export["supported_fields"] == ["body", "code_blocks", "headings", "links", "lists", "title"]
    assert [l["field"] for l in md_export["lossy_fields"]] == ["comments", "page_break", "tracked_changes"]
    assert md_export["case_counts"] == {"passed": 2, "failed": 0, "not_tested": 0, "total": 2}
    for key in ("format", "adapter_version", "direction", "supported_fields", "lossy_fields", "tested_status"):
        assert key in md_export
    _rej("NF-AMX-001", "query", "--format", "Bad Format", exit_code=2)
    _rej("NF-AMX-001", "query", "--format", "", exit_code=2)
    _rej("NF-AMX-001", "query", "--format", "markdown", "--direction", "sideways", exit_code=2)
    _rej("NF-AMX-001", "query", "--format", "markdown", "--direction", "both", exit_code=2)
    env = _rej("NF-AMX-002", "query", "--format", "xml", exit_code=3)
    assert "not_found" in env["error"]["message"]
    _rej("NF-AMX-002", "query", "--format", "pdf", exit_code=3)
    _rej("NF-AMX-002", "query", "--format", "txt", exit_code=3)


def test_t05_supported_fields_and_lossy_declarations() -> None:
    m = _ok("show")
    seen_lossy = seen_clean = False
    for a in m["adapters"]:
        sf = a["supported_fields"]
        lf = a["lossy_fields"]
        assert sf and sf == sorted(set(sf)), a["id"]
        assert [l["field"] for l in lf] == sorted(l["field"] for l in lf), a["id"]
        assert len({l["field"] for l in lf}) == len(lf)
        assert set(sf).isdisjoint(l["field"] for l in lf), a["id"]
        for l in lf:
            seen_lossy = True
            assert {"field", "loss", "reason", "impact", "severity"} <= set(l)
            assert l["loss"] and l["reason"] and l["impact"]
            assert l["severity"] in ("low", "medium", "high")
            assert "\n" not in l["reason"] and "\r" not in l["reason"] and len(l["reason"]) <= 500
        if not lf:
            seen_clean = True
    assert seen_lossy and seen_clean
    by = {a["id"]: a for a in m["adapters"]}
    assert set(by["md-export"]["supported_fields"]) == {"body", "code_blocks", "headings", "links", "lists", "title"}
    assert [(l["field"], l["loss"]) for l in by["md-export"]["lossy_fields"]] == [
        ("comments", "dropped"), ("page_break", "normalized"), ("tracked_changes", "flattened")]
    assert "comments" not in by["md-export"]["supported_fields"]
    assert {"comments", "tables", "toc"} <= set(by["docx-import"]["supported_fields"])
    assert [l["field"] for l in by["docx-import"]["lossy_fields"]] == ["embedded_charts", "tracked_changes"]
    assert [l["field"] for l in by["docx-export"]["lossy_fields"]] == ["code_blocks", "live_links"]
    assert [l["field"] for l in by["html-export"]["lossy_fields"]] == ["comments", "footnotes"]
    assert by["html-import"]["lossy_fields"] == [] and by["json-roundtrip"]["lossy_fields"] == []
    q = _ok("query", "--format", "markdown", "--direction", "export")["adapters"][0]
    assert q["supported_fields"] == by["md-export"]["supported_fields"]
    assert q["lossy_fields"] == by["md-export"]["lossy_fields"]


def test_t06_loss_check_upfront_lost_fields_reason_impact() -> None:
    r = _ok("loss-check", "--format", "markdown", "--direction", "export",
            "--fields", "title, body,comments,page_break,foo")
    assert r["schema"] == "nf-adapter-matrix-loss-check/1"
    assert r["requested_fields"] == ["title", "body", "comments", "page_break", "foo"]
    assert r["supported_fields"] == ["title", "body"]
    assert r["unknown_fields"] == ["foo"]
    assert [e["field"] for e in r["lost_fields"]] == ["comments", "page_break"]
    c = r["lost_fields"][0]
    assert c["loss"] == "dropped" and c["impact"] == "review_comments_lost" and c["severity"] == "high"
    assert c["reason"] == "Markdown 导出不携带批注线程" and c["adapter"] == "md-export"
    p = r["lost_fields"][1]
    assert p["loss"] == "normalized" and p["impact"] == "layout_only" and p["severity"] == "low"
    assert r["has_loss"] is True and r["warning"] is True and r["safe"] is False
    assert r["message"].startswith("丢字段先告知：将丢失 2 项：")
    for token in ("comments", "Markdown 导出不携带批注线程", "page_break", "foo"):
        assert token in r["message"], token
    assert r["adapter_ids"] == ["md-export"] and len(r["adapters"]) == 1
    assert r["adapters"][0]["lost_fields"] == r["lost_fields"]
    assert r["loss_check_digest"] == digest(_body_without(r, "loss_check_digest"))
    agg = _ok("loss-check", "--format", "markdown", "--fields", "title,comments")
    assert agg["adapter_ids"] == ["md-export", "md-import"]
    assert agg["supported_fields"] == ["title"] and agg["unknown_fields"] == []
    assert [(e["field"], e["adapter"]) for e in agg["lost_fields"]] == [
        ("comments", "md-export"), ("comments", "md-import")]
    assert agg["has_loss"] is True and agg["safe"] is False
    assert "md-export" in agg["message"] and "md-import" in agg["message"]
    assert len(agg["adapters"]) == 2
    for d in agg["adapters"]:
        assert d["lost_fields"] and all(e["adapter"] == d["id"] for e in d["lost_fields"])
        assert d["supported_fields"] == ["title"] and d["unknown_fields"] == []


def test_t07_loss_check_no_loss_none_unknown_separate() -> None:
    r = _ok("loss-check", "--format", "json", "--fields", "title,comments")
    assert r["lost_fields"] == [] and r["unknown_fields"] == []
    assert r["supported_fields"] == ["title", "comments"]
    assert r["has_loss"] is False and r["warning"] is False and r["safe"] is True
    assert "无丢字段声明" in r["message"] and "不会静默丢失" in r["message"]
    assert r["direction"] is None and r["adapter_ids"] == ["json-roundtrip"]
    u = _ok("loss-check", "--format", "docx", "--direction", "export", "--fields", "title,embedded_charts")
    assert u["supported_fields"] == ["title"] and u["lost_fields"] == []
    assert u["unknown_fields"] == ["embedded_charts"]
    assert u["has_loss"] is False and u["warning"] is True and u["safe"] is False
    assert "未知" in u["message"] and "embedded_charts" in u["message"]
    h = _ok("loss-check", "--format", "html", "--direction", "import", "--fields", "title,body")
    assert h["has_loss"] is False and h["warning"] is False and h["safe"] is True and h["lost_fields"] == []
    for bad in ("", "title,,body", "Title", "1bad", "a-b", "title,"):
        _rej("NF-AMX-001", "loss-check", "--format", "json", "--fields", bad, exit_code=2)
    _rej("NF-AMX-001", "loss-check", "--format", "json", "--fields", "title", "--direction", "both", exit_code=2)
    _rej("NF-AMX-002", "loss-check", "--format", "xml", "--fields", "title", exit_code=3)


def test_t08_tested_status_derivation_and_report_counts() -> None:
    def fake(statuses: list[str]) -> dict:
        return {"tested_cases": [{"status": s} for s in statuses]}

    for statuses, expected in [([], "not_tested"), (["not_tested"], "not_tested"), (["passed"], "pass"),
                               (["passed", "not_tested"], "pass"), (["failed"], "fail"),
                               (["not_tested", "failed"], "fail"), (["passed", "failed"], "fail")]:
        assert am._tested_status(fake(statuses)) == expected, statuses
    rep = _ok("report")
    assert [a["id"] for a in rep["adapters"]] == sorted(EXPECTED_STATUS)
    by = {a["id"]: a for a in rep["adapters"]}
    assert {aid: a["tested_status"] for aid, a in by.items()} == EXPECTED_STATUS
    assert rep["summary"] == {"pass": 4, "fail": 1, "not_tested": 2}
    assert rep["cases"] == {"total": 8, "passed": 6, "failed": 1, "not_tested": 1}
    assert by["docx-export"]["case_counts"] == {"passed": 1, "failed": 1, "not_tested": 0, "total": 2}
    assert by["md-export"]["case_counts"] == {"passed": 2, "failed": 0, "not_tested": 0, "total": 2}
    assert by["md-import"]["case_counts"] == {"passed": 0, "failed": 0, "not_tested": 1, "total": 1}
    assert by["html-import"]["case_counts"] == {"passed": 0, "failed": 0, "not_tested": 0, "total": 0}
    assert by["html-import"]["tested_cases"] == []
    assert by["md-import"]["tested_status"] == "not_tested"
    assert rep["report_digest"] == digest(_body_without(rep, "report_digest"))
    lst = _ok("list")
    assert {a["id"]: a["tested_status"] for a in lst["adapters"]} == EXPECTED_STATUS
    assert lst["summary"] == rep["summary"] and lst["counts"] == rep["counts"]
    q = _ok("query", "--format", "html", "--direction", "import")["adapters"][0]
    assert q["tested_status"] == "not_tested" and q["case_counts"]["total"] == 0
    q2 = _ok("query", "--format", "docx", "--direction", "export")["adapters"][0]
    assert q2["tested_status"] == "fail" and q2["case_counts"]["failed"] == 1
    for a in rep["adapters"]:
        if a["tested_status"] == "pass":
            assert a["case_counts"]["passed"] >= 1 and a["case_counts"]["failed"] == 0
        if a["tested_status"] == "fail":
            assert a["case_counts"]["failed"] >= 1


def test_t09_failed_dominates_and_pass_requires_passed_sample(tmp_path: Path) -> None:
    src = _matrix()
    original = (FX / "matrix.json").read_bytes()
    # 1) md-export: 2 passed -> 全部 not_tested（撤销 tested_at）→ 不得 pass
    o1 = copy.deepcopy(src)
    for c in o1["adapters"][0]["tested_cases"]:
        assert c["status"] == "passed"
        c["status"] = "not_tested"
        c.pop("tested_at", None)
    _reseal(o1)
    p1 = _write_matrix(tmp_path / "m1.json", o1)
    r1 = _ok("report", matrix=p1, samples=FX)
    b1 = {a["id"]: a for a in r1["adapters"]}
    assert b1["md-export"]["tested_status"] == "not_tested" and b1["md-export"]["case_counts"]["passed"] == 0
    assert r1["summary"] == {"pass": 3, "fail": 1, "not_tested": 3}
    assert r1["cases"] == {"total": 8, "passed": 4, "failed": 1, "not_tested": 3}
    assert _ok("verify", matrix=p1, samples=FX)["state"] == "current"
    # 2) md-import: 仅一个 not_tested -> passed 后才 pass（且有 tested_at）
    o2 = copy.deepcopy(src)
    c2 = o2["adapters"][1]["tested_cases"][0]
    assert c2["status"] == "not_tested"
    c2["status"] = "passed"
    c2["tested_at"] = "2026-12-19T17:00:00Z"
    _reseal(o2)
    p2 = _write_matrix(tmp_path / "m2.json", o2)
    r2 = _ok("report", matrix=p2, samples=FX)
    b2 = {a["id"]: a for a in r2["adapters"]}
    assert b2["md-import"]["tested_status"] == "pass"
    assert r2["summary"] == {"pass": 5, "fail": 1, "not_tested": 1}
    assert r2["cases"] == {"total": 8, "passed": 7, "failed": 1, "not_tested": 0}
    # 3) html-export: 已有 passed + 新增 failed → fail 主导
    o3 = copy.deepcopy(src)
    a3 = next(a for a in o3["adapters"] if a["id"] == "html-export")
    c3 = copy.deepcopy(a3["tested_cases"][0])
    c3["case_id"] = "html-export-regression"
    c3["status"] = "failed"
    c3["tested_at"] = "2026-12-19T17:10:00Z"
    a3["tested_cases"].append(c3)
    _reseal(o3)
    p3 = _write_matrix(tmp_path / "m3.json", o3)
    r3 = _ok("report", matrix=p3, samples=FX)
    b3 = {a["id"]: a for a in r3["adapters"]}
    assert b3["html-export"]["tested_status"] == "fail"
    assert b3["html-export"]["case_counts"] == {"passed": 1, "failed": 1, "not_tested": 0, "total": 2}
    assert r3["summary"] == {"pass": 3, "fail": 2, "not_tested": 2}
    assert r3["cases"]["total"] == 9
    # 4) html-import: 0 用例 + 新增一个 passed 样例（复用真实样例）→ pass
    o4 = copy.deepcopy(src)
    a4 = next(a for a in o4["adapters"] if a["id"] == "html-import")
    assert a4["tested_cases"] == []
    src_html_export = next(a for a in src["adapters"] if a["id"] == "html-export")
    c4 = copy.deepcopy(src_html_export["tested_cases"][0])
    c4["case_id"] = "html-import-basic"
    a4["tested_cases"].append(c4)
    _reseal(o4)
    p4 = _write_matrix(tmp_path / "m4.json", o4)
    r4 = _ok("report", matrix=p4, samples=FX)
    b4 = {a["id"]: a for a in r4["adapters"]}
    assert b4["html-import"]["tested_status"] == "pass"
    assert b4["html-import"]["case_counts"]["passed"] == 1
    assert (FX / "matrix.json").read_bytes() == original


def test_t10_counts_summary_case_counts_recompute(tmp_path: Path) -> None:
    m = _ok("show")
    adapters = m["adapters"]
    expected_counts = {"adapters": 7, "formats": 4, "import": 3, "export": 3, "both": 1,
                       "lossy_fields": 11, "cases": 8}
    assert m["counts"] == expected_counts == am._expected_counts(adapters)
    assert m["summary"] == {"pass": 4, "fail": 1, "not_tested": 2} == am._expected_summary(adapters)
    lst = _ok("list")
    assert lst["count"] == 7 and lst["counts"] == m["counts"] and lst["summary"] == m["summary"]
    assert lst["matrix_digest"] == m["matrix_digest"]
    rep = _ok("report")
    assert rep["counts"] == m["counts"] and rep["summary"] == m["summary"] and rep["count"] == 7
    assert rep["cases"] == {"total": 8, "passed": 6, "failed": 1, "not_tested": 1}
    totals = {"total": 0, "passed": 0, "failed": 0, "not_tested": 0}
    for a in rep["adapters"]:
        cc = am._case_counts(a)
        assert cc == a["case_counts"]
        assert cc["total"] == cc["passed"] + cc["failed"] + cc["not_tested"]
        for k in totals:
            totals[k] += cc[k]
    assert totals == rep["cases"]
    v = _ok("verify")
    assert v["counts"] == {"adapters": 7, "formats": 4, "cases": 8, "passed": 6, "failed": 1,
                           "not_tested": 1, "lossy_fields": 11, "issues": 0, "invalid": 0, "stale": 0}
    o = copy.deepcopy(m)
    o["counts"]["cases"] = 99
    o["matrix_digest"] = digest(_body_without(o, "matrix_digest"))
    p = _write_matrix(tmp_path / "counts_bad.json", o)
    env = _rej("NF-AMX-003", "verify", matrix=p, samples=FX, exit_code=3)
    _assert_issue(env, "counts_mismatch")


def test_t11_sample_digests_real_change_missing_stale_fail_closed(tmp_path: Path) -> None:
    m = _matrix()
    for a in m["adapters"]:
        for c in a["tested_cases"]:
            f = FX / c["sample"]
            assert f.is_file() and sha256_hex(f.read_bytes()) == c["sample_digest"]
    _ok("verify")
    okroot = tmp_path / "fx_ok"
    shutil.copytree(FX, okroot)
    assert _ok("verify", matrix=okroot / "matrix.json", samples=okroot)["state"] == "current"
    # changed sample -> stale + all commands fail closed
    changed = tmp_path / "fx_changed"
    shutil.copytree(FX, changed)
    sp = changed / "samples" / "md_export_basic.md"
    sp.write_bytes(sp.read_bytes() + b"\nchanged\n")
    before = sp.read_bytes()
    env = _rej("NF-AMX-004", "verify", matrix=changed / "matrix.json", samples=changed, exit_code=3)
    rep = env["result"]
    assert rep["state"] == "stale" and rep["verified"] is False
    assert rep["counts"]["invalid"] == 0 and rep["counts"]["stale"] >= 1
    _assert_issue(env, "sample_digest_mismatch")
    for cmd in (["show"], ["list"], ["query", "--format", "markdown"],
                ["loss-check", "--format", "markdown", "--fields", "title,comments"], ["report"]):
        _rej("NF-AMX-004", *cmd, matrix=changed / "matrix.json", samples=changed, exit_code=3)
    assert sp.read_bytes() == before, "verify/show 不得修复被改样例"
    # missing sample -> stale
    missing = tmp_path / "fx_missing"
    shutil.copytree(FX, missing)
    (missing / "samples" / "md_export_links.md").unlink()
    env = _rej("NF-AMX-004", "verify", matrix=missing / "matrix.json", samples=missing, exit_code=3)
    _assert_issue(env, "sample_missing")
    env = _rej("NF-AMX-004", "query", "--format", "markdown", "--direction", "export",
               matrix=missing / "matrix.json", samples=missing, exit_code=3)
    _assert_issue(env, "sample_missing")
    # sample path is a directory (unreadable / not plain file) -> stale
    dirlike = tmp_path / "fx_dir"
    shutil.copytree(FX, dirlike)
    target = dirlike / "samples" / "html_export_basic.html"
    target.unlink()
    target.mkdir()
    env = _rej("NF-AMX-004", "verify", matrix=dirlike / "matrix.json", samples=dirlike, exit_code=3)
    _assert_issue(env, "sample_unreadable")
    assert (FX / "matrix.json").read_bytes() == (FX / "matrix.json").read_bytes()
    _ok("verify")


def test_t12_tamper_matrix_fields_loss_reasons_tests_direction_version(tmp_path: Path) -> None:
    def raw_tamper(name: str, mutate) -> Path:
        obj = _matrix()
        mutate(obj)
        p = tmp_path / ("raw_" + name + ".json")
        p.write_bytes(canonical_bytes(obj) + NL)
        return p

    mutations = [
        ("matrix_id", lambda o: o.__setitem__("id", "admx_tampered")),
        ("matrix_version", lambda o: o.__setitem__("version", "9.9.9")),
        ("generated_at", lambda o: o.__setitem__("generated_at", "2026-12-19T16:31:00Z")),
        ("supported_fields", lambda o: o["adapters"][0]["supported_fields"].append("extra")),
        ("loss_reason", lambda o: o["adapters"][0]["lossy_fields"][0].__setitem__("reason", "故意改掉原因")),
        ("loss_impact", lambda o: o["adapters"][0]["lossy_fields"][0].__setitem__("impact", "tampered_impact")),
        ("loss_severity", lambda o: o["adapters"][0]["lossy_fields"][0].__setitem__("severity", "medium")),
        ("case_status", lambda o: o["adapters"][1]["tested_cases"][0].__setitem__("status", "passed")),
        ("sample_digest", lambda o: o["adapters"][0]["tested_cases"][0].__setitem__("sample_digest", "0" * 64)),
        ("direction", lambda o: o["adapters"][0].__setitem__("direction", "import")),
        ("adapter_version", lambda o: o["adapters"][0].__setitem__("adapter_version", "1.2.3")),
        ("adapter_id", lambda o: o["adapters"][0].__setitem__("id", "md-export-x")),
        ("counts", lambda o: o["counts"].__setitem__("cases", 1)),
        ("summary", lambda o: o["summary"].__setitem__("pass", 0)),
        ("matrix_digest", lambda o: o.__setitem__("matrix_digest", "f" * 64)),
        ("unknown_key", lambda o: o.__setitem__("extra", 1)),
    ]
    for name, fn in mutations:
        p = raw_tamper(name, fn)
        env = _rej("NF-AMX-003", "verify", matrix=p, samples=FX, exit_code=3)
        rep = env["result"]
        assert rep["state"] == "invalid" and rep["verified"] is False and rep["counts"]["invalid"] >= 1
        if name in ("loss_reason", "loss_impact", "loss_severity", "sample_digest", "matrix_id"):
            _assert_issue(env, "matrix_digest_mismatch")
    p_reason = raw_tamper("show_reason", lambda o: o["adapters"][0]["lossy_fields"][0].__setitem__("reason", "x"))
    _rej("NF-AMX-003", "show", matrix=p_reason, samples=FX, exit_code=3)
    _rej("NF-AMX-003", "query", "--format", "markdown", matrix=p_reason, samples=FX, exit_code=3)
    # noncanonical bytes: pretty JSON with same semantics
    obj = _matrix()
    pretty = tmp_path / "pretty.json"
    pretty.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    env = _rej("NF-AMX-003", "verify", matrix=pretty, samples=FX, exit_code=3)
    _assert_issue(env, "matrix_bytes_noncanonical")
    raw = canonical_bytes(obj) + NL
    crlf = tmp_path / "crlf.json"
    crlf.write_bytes(raw.replace(b"\n", b"\r\n"))
    env = _rej("NF-AMX-003", "verify", matrix=crlf, samples=FX, exit_code=3)
    _assert_issue(env, "matrix_encoding_invalid")
    bom = tmp_path / "bom.json"
    bom.write_bytes(BOM + raw)
    env = _rej("NF-AMX-003", "verify", matrix=bom, samples=FX, exit_code=3)
    _assert_issue(env, "matrix_encoding_invalid")
    bad_json = tmp_path / "bad.json"
    bad_json.write_bytes(b'{"schema":')
    env = _rej("NF-AMX-003", "verify", matrix=bad_json, samples=FX, exit_code=3)
    _assert_issue(env, "matrix_parse_error")
    _rej("NF-AMX-002", "verify", matrix=tmp_path / "absent.json", samples=FX, exit_code=3)

    def signed(name: str, mutate, *, reseal: bool = False) -> tuple[Path, dict]:
        o = _matrix()
        mutate(o)
        if reseal:
            _reseal(o)
        else:
            o["matrix_digest"] = digest(_body_without(o, "matrix_digest"))
        p = tmp_path / ("signed_" + name + ".json")
        p.write_bytes(canonical_bytes(o) + NL)
        return p, o

    cases = [
        ("overlap", lambda o: o["adapters"][0]["supported_fields"].append("comments")
         or o["adapters"][0]["supported_fields"].sort(), "supported_lossy_overlap"),
        ("remove_lossy", lambda o: o["adapters"][0]["lossy_fields"].pop(0), "counts_mismatch"),
        ("direction_sideways", lambda o: o["adapters"][0].__setitem__("direction", "sideways"), "direction_invalid"),
        ("version_bad", lambda o: o["adapters"][0].__setitem__("adapter_version", "1.2"), "adapter_version_invalid"),
        ("duplicate_id", lambda o: o["adapters"][1].__setitem__("id", "md-export"), "adapter_id_duplicate"),
        ("unsorted_fields", lambda o: o["adapters"][0]["supported_fields"].reverse(), "fields_unsorted"),
        ("not_tested_tested_at", lambda o: o["adapters"][1]["tested_cases"][0].__setitem__("tested_at", "2026-12-19T17:30:00Z"), "case_not_tested_has_tested_at"),
        ("sample_escape", lambda o: o["adapters"][0]["tested_cases"][0].__setitem__("sample", "../escape.md"), "sample_path_invalid"),
        ("formats_missing_primary", lambda o: o["adapters"][0].__setitem__("formats", ["xml"]), "formats_missing_primary"),
        ("summary_mismatch", lambda o: o["summary"].__setitem__("pass", 0), "summary_mismatch"),
        ("counts_mismatch", lambda o: o["counts"].__setitem__("cases", 99), "counts_mismatch"),
    ]
    for name, fn, code in cases:
        p, _ = signed(name, fn)
        env = _rej("NF-AMX-003", "verify", matrix=p, samples=FX, exit_code=3)
        assert env["result"]["state"] == "invalid"
        _assert_issue(env, code)
    # status changed + summary recomputed but case sample still valid is a valid self-consistent edit for md-import if edited consistently;
    # only raw tamper is claimed invalid.  Re-signed semantic mismatch (summary not updated) must fail:
    p, _ = signed("status_no_summary", lambda o: o["adapters"][1]["tested_cases"][0].__setitem__("status", "passed"))
    env = _rej("NF-AMX-003", "verify", matrix=p, samples=FX, exit_code=3)
    _assert_issue(env, "summary_mismatch")


def test_t13_expect_digest_unknown_format_and_digest_recompute(tmp_path: Path) -> None:
    v = _ok("verify")
    assert v["state"] == "current" and v["verified"] is True
    assert v["verify_digest"] == digest(_body_without(v, "verify_digest"))
    m = _ok("show")
    md = m["matrix_digest"]
    assert md == digest(_body_without(m, "matrix_digest"))
    good_cmds = (["show"], ["list"], ["query", "--format", "markdown"],
                 ["loss-check", "--format", "markdown", "--direction", "export", "--fields", "title,comments"],
                 ["report"], ["verify"])
    for cmd in good_cmds:
        r = _ok(*cmd, "--expect-digest", md)
        assert isinstance(r, dict)
    for cmd in good_cmds:
        env = _rej("NF-AMX-004", *cmd, "--expect-digest", "0" * 64, exit_code=3)
        rep = env["result"]
        assert rep["state"] == "stale" and rep["verified"] is False
        if cmd == ["verify"]:
            _assert_issue(env, "expected_digest_mismatch")
    for bad in ("abc", "g" * 64, "0" * 63, "0" * 65, "A" * 64):
        _rej("NF-AMX-001", "verify", "--expect-digest", bad, exit_code=2)
    lst = _ok("list")
    assert lst["list_digest"] == digest(_body_without(lst, "list_digest"))
    q = _ok("query", "--format", "json")
    assert q["query_digest"] == digest(_body_without(q, "query_digest"))
    lc = _ok("loss-check", "--format", "docx", "--direction", "export", "--fields", "title,code_blocks")
    assert lc["loss_check_digest"] == digest(_body_without(lc, "loss_check_digest"))
    rep = _ok("report")
    assert rep["report_digest"] == digest(_body_without(rep, "report_digest"))
    assert lst["matrix_digest"] == q["matrix_digest"] == lc["matrix_digest"] == rep["matrix_digest"] == v["matrix_digest"] == md
    _rej("NF-AMX-002", "query", "--format", "xml", exit_code=3)
    _rej("NF-AMX-002", "loss-check", "--format", "xml", "--fields", "title", exit_code=3)
    assert _ok("verify")["verify_digest"] == v["verify_digest"]
    # invalid takes precedence over expected digest mismatch
    o = _matrix()
    o["summary"]["pass"] = 0
    p = _write_matrix(tmp_path / "invalid_expected.json", o)
    env = _rej("NF-AMX-003", "verify", "--expect-digest", "0" * 64, matrix=p, samples=FX, exit_code=3)
    assert env["result"]["state"] == "invalid"
    # non-existent matrix -> not_found 002
    _rej("NF-AMX-002", "show", matrix=tmp_path / "missing.json", samples=FX, exit_code=3)


def test_t14_cli_human_help_readonly_perf_hygiene_regression_exactly_14() -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    def human(*args: str) -> _InProcResult:
        return _run_raw(["adapter-matrix", *args])

    h = human("verify")
    assert h.returncode == 0 and "adapter-matrix verify" in h.stdout and "state=current" in h.stdout
    h = human("loss-check", "--format", "markdown", "--direction", "export", "--fields", "title,comments,foo")
    assert h.returncode == 0 and "丢字段先告知" in h.stdout and "comments" in h.stdout
    assert "reason=" in h.stdout and "unknown_fields: foo" in h.stdout and "supported_fields: title" in h.stdout
    assert "lost_fields（先告知，将丢失）" in h.stdout
    h = human("query", "--format", "markdown", "--direction", "export")
    assert h.returncode == 0 and "adapter-matrix query" in h.stdout and "tested_status=pass" in h.stdout
    assert "supported_fields:" in h.stdout and "lossy:" in h.stdout and "adapter_version=1.2.0" in h.stdout
    h = human("list")
    assert h.returncode == 0 and "pass=4" in h.stdout and "not_tested=2" in h.stdout
    h = human("report")
    assert h.returncode == 0 and "docx-export" in h.stdout and "tested_status=fail" in h.stdout
    assert "sample_digest=" in h.stdout and "summary: pass=4 fail=1 not_tested=2" in h.stdout
    h = human("show")
    assert h.returncode == 0 and "adapter-matrix show" in h.stdout and "matrix_digest:" in h.stdout
    # subprocess path exercises real CLI entrypoint
    res = run_cli("--json", "adapter-matrix", "verify")
    envp = res.envelope()
    assert envp["ok"] is True and envp["result"]["schema"] == "nf-adapter-matrix-verify/1"
    _validate("nf-adapter-matrix-verify.schema.json", envp["result"])
    res_h = run_cli("adapter-matrix", "query", "--format", "html", "--direction", "import")
    assert res_h.returncode == 0 and "tested_status=not_tested" in res_h.stdout
    for argv in (["adapter-matrix", "--help"], ["adapter-matrix", "show", "--help"], ["adapter-matrix", "loss-check", "--help"],
                 ["adapter-matrix", "verify", "--help"]):
        r = _run_raw(argv)
        assert r.returncode == 0 and ("adapter-matrix" in r.stdout or "loss-check" in r.stdout), (argv, r.stderr)
    for old in ("adapter", "plugin-lifecycle", "multiform-export", "verify-only", "export-checksum",
                "compare-version", "context-action-bar", "adapter-matrix"):
        r = _run_raw([old, "--help"])
        assert r.returncode == 0 and old in r.stdout, (old, r.stderr)
    # read-only: no new/modified files under fixtures
    def snapshot() -> dict:
        return {str(p.relative_to(FX)): (sha256_hex(p.read_bytes()) if p.is_file() else "DIR")
                for p in sorted(FX.rglob("*")) if "__pycache__" not in p.parts}
    before = snapshot()
    for cmd in (["show"], ["list"], ["query", "--format", "markdown"], ["query", "--format", "docx", "--direction", "export"],
                ["loss-check", "--format", "markdown", "--fields", "title,comments"], ["report"], ["verify"]):
        _ok(*cmd)
    assert snapshot() == before
    # performance: 5 rounds of all six commands (in-process, schema validated) well under budget
    t0 = time.perf_counter()
    for _ in range(5):
        _ok("show")
        _ok("list")
        _ok("query", "--format", "markdown")
        _ok("loss-check", "--format", "docx", "--direction", "export", "--fields", "title,comments,code_blocks")
        _ok("report")
        _ok("verify")
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_78_e2e.elapsed.max", budget_ms=25000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # hygiene: all new/modified text files are UTF-8 no BOM + LF
    hygiene_files = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, PLAN_DOC, CODES_FILE]
    hygiene_files += sorted(SCHEMA_ROOT.glob("*.json"))
    hygiene_files += [p for p in sorted(FX.rglob("*")) if p.is_file()]
    for p in hygiene_files:
        data = p.read_bytes()
        assert not data.startswith(BOM), p
        assert b"\r" not in data, p
        data.decode("utf-8")
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert names == EXPECTED_TESTS and len(names) == 14
    perf_gate.enforce(perf_results)
