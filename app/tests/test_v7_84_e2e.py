"""V7-84 数据源适配器（nf-data-source/1）e2e（14 道）。

覆盖 S1–S5：10 份 closed schema + NF-DSA-001..007；本地 CSV/JSON/SQLite（表/只读 SELECT query）
离线 refresh/read 返回真实 typed rows/count/rows_digest（三种源 rows_digest 相同）；manual|on_open|ttl
刷新语义、TTL 过期 stale 不静默旧数据；row/field issues（required_missing/type_mismatch/
invalid_integer/invalid_number/invalid_boolean/unexpected_field）与 invalid_schema 不返回假数据；
配置非法/未知 kind/未知 type/重复字段/写查询拒绝；inline password/token/api_key/secret/dsn 拒绝，
credential_ref env:VAR 仅存引用名，fake env 值不出现在 config/cache/status/error/输出；
缺文件/坏 CSV/坏 JSON/DB 缺表/查询错误 disconnected+reason，修复后 refresh connected；
源文件变化/配置变化 stale；config/cache/rows/digest/refresh 时间/policy 篡改 fail-closed；
verify 全量/单源/expect-digest；CLI 子进程 JSON/human/help/退出码/性能/回归/hygiene。
全程 isolated tmp_path，无 sleep/重试/网络，总时长 < 3 分钟。
"""
from __future__ import annotations

import ast
import contextlib
import copy
import io
import json
import os
import shutil
import socket
import sqlite3
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import data_source as ds  # noqa: E402
from nf_app.canonical import digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "data_source"
SCHEMA_ROOT = SCHEMA_DIR / "data_source"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-84_DATA_SOURCE_ADAPTER_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "data_source.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "data_source_cmd.py"
TEST_FILE = Path(__file__).resolve()
CODES_FILE = SCHEMA_DIR / "error_codes.json"
NL = bytes([10])
BOM = bytes([0xEF, 0xBB, 0xBF])
AT1 = "2026-12-20T03:00:00Z"
AT30 = "2026-12-20T03:30:00Z"
AT3600 = "2026-12-20T04:00:00Z"
AT3601 = "2026-12-20T04:00:01Z"
CSV = "ds_release_plan_csv"
JSON_ID = "ds_release_plan_json"
SQLITE_ID = "ds_release_plan_sqlite"
QUERY_ID = "ds_release_plan_sqlite_query"
ALL_IDS = [CSV, JSON_ID, SQLITE_ID, QUERY_ID]

SCHEMA_FILES = [
    "nf-data-source.schema.json",
    "nf-data-source-cache.schema.json",
    "nf-data-source-add.schema.json",
    "nf-data-source-list.schema.json",
    "nf-data-source-show.schema.json",
    "nf-data-source-refresh.schema.json",
    "nf-data-source-read.schema.json",
    "nf-data-source-status.schema.json",
    "nf-data-source-verify.schema.json",
    "nf-data-source-remove.schema.json",
]
SUBCOMMANDS = ["add", "list", "show", "remove", "refresh", "read", "status", "verify"]
ERROR_CODES = {"NF-DSA-001": 2, "NF-DSA-002": 3, "NF-DSA-003": 3, "NF-DSA-004": 3,
               "NF-DSA-005": 3, "NF-DSA-006": 3, "NF-DSA-007": 3}
EXPECTED_TESTS = [
    "test_t01_schemas_errorcodes_cli_docs_pure_python_exactly_14",
    "test_t02_fixtures_lf_pins_examples_replay_content_and_diff",
    "test_t03_add_list_show_remove_idempotent_conflict_readonly",
    "test_t04_csv_json_sqlite_refresh_read_typed_rows_offline",
    "test_t05_schema_validation_issues_invalid_schema_no_fake_data",
    "test_t06_invalid_config_schema_kind_type_duplicates_query_rejected",
    "test_t07_refresh_policies_manual_on_open_ttl_stale_no_silent_old",
    "test_t08_inline_secret_rejected_env_value_never_leaks",
    "test_t09_disconnect_missing_badcsv_json_sqlite_then_recover",
    "test_t10_config_cache_rows_digest_time_policy_tamper_fail_closed",
    "test_t11_source_changed_stale_detected_refresh_renews",
    "test_t12_verify_clean_stale_invalid_expect_digest_all_and_single",
    "test_t13_cli_subprocess_json_human_help_exit_codes_no_secret",
    "test_t14_performance_regression_hygiene_scope",
]
VALIDATORS: dict = {}
PARSER = None


# ---------------------------------------------------------------- helpers
def _v(name: str):
    v = VALIDATORS.get(name)
    if v is None:
        v = Draft202012Validator(loads_strict((SCHEMA_ROOT / name).read_bytes()))
        VALIDATORS[name] = v
    return v


def _validate(name: str, value) -> None:
    errs = sorted(_v(name).iter_errors(value), key=lambda e: list(e.path))
    assert not errs, "%s 校验失败: %s" % (
        name, "; ".join(str(e.message) + " at /" + "/".join(str(p) for p in e.path) for e in errs[:5]))


def _invalid(name: str, value) -> None:
    assert not _v(name).is_valid(value), "schema %s 不应接受: %s" % (name, str(value)[:240])


def _examples() -> dict:
    # examples.json 含 number 类型的有限浮点样例（1.5/2.0），用允许有限浮点的数据解析
    return ds._loads_data((FX / "examples.json").read_bytes())


def _draft(sid: str = CSV) -> dict:
    return copy.deepcopy(loads_strict((FX / "configs" / (sid + ".json")).read_bytes()))


def _write_json(path: Path, obj) -> None:
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


def _seed(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(FX / "sources", root / "source-data")
    return root


def _add(root: Path, sid: str = CSV, at: str | None = AT1, by: str | None = "alice") -> dict:
    return ds.add_source(root, FX / "configs" / (sid + ".json"), at=at, by=by)


def _add_all(root: Path) -> None:
    for sid in _examples()["sources"]:
        r = _add(root, sid)
        assert r["already"] is False, sid


def _refresh_all(root: Path, at: str = AT1) -> None:
    for sid in ALL_IDS:
        r = ds.refresh_source(root, sid, at=at)
        assert r["state"] == "connected", (sid, r["state"], r["reason"], r["issues"])


def _fresh(base: Path, tmp_path: Path, name: str) -> Path:
    dst = tmp_path / name
    shutil.copytree(base, dst)
    return dst


def _rewrite_cache(root: Path, sid: str, fn, *, resign: bool = True) -> Path:
    p = root / ds.CACHE_DIR / (sid + ".json")
    c = json.loads(p.read_bytes())
    fn(c)
    if resign:
        c["cache_digest"] = ds._digest({k: v for k, v in c.items() if k != "cache_digest"})
    p.write_bytes(ds._json_bytes(c) + NL)
    return p


def _rewrite_config(root: Path, sid: str, fn, *, resign: bool = True) -> Path:
    p = root / ds.SOURCES_DIR / (sid + ".json")
    c = loads_strict(p.read_bytes())
    fn(c)
    if resign:
        c["config_digest"] = ds._digest({k: v for k, v in c.items() if k != "config_digest"})
    p.write_bytes(ds._json_bytes(c) + NL)
    return p


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def _expect(fn, code: str, msg: str = "") -> AppError:
    try:
        fn()
    except AppError as exc:
        assert exc.code == code, (exc.code, exc.message, msg)
        return exc
    raise AssertionError("期望 %s 但未抛错: %s" % (code, msg))


def _issue_set(issues: list) -> set:
    return {(i["row"], i["field"], i["code"]) for i in issues}


class _InProc:
    def __init__(self, code: int, out: str, err: str):
        self.returncode = code
        self.stdout = out
        self.stderr = err

    def envelope(self) -> dict:
        text = self.stdout.strip()
        assert text, "stdout 为空；stderr=%s" % self.stderr[:800]
        assert chr(10) not in text, "--json 必须单行: %r" % text[:200]
        env = json.loads(text)
        assert set(env) == {"ok", "exit", "result", "error"}, env
        assert env["exit"] == self.returncode, (env["exit"], self.returncode)
        assert env["ok"] is (env["exit"] == 0), env
        if env["exit"] != 0:
            assert env["error"] and env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env
        return env


def _run_inproc(argv: list) -> _InProc:
    global PARSER
    out, err = io.StringIO(), io.StringIO()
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
    return _InProc(int(code or 0), out.getvalue(), err.getvalue())


def _ok(*args: str) -> dict:
    env = _run_inproc(["--json", "data-source", *args]).envelope()
    assert env["exit"] == 0 and env["ok"] is True and env["error"] is None, env
    return env["result"]


def _cli_err(code: str, *args: str) -> dict:
    env = _run_inproc(["--json", "data-source", *args]).envelope()
    assert env["ok"] is False and env["exit"] != 0 and env["error"]["code"] == code, (args, env.get("error"), env.get("result"))
    return env


def _boom(*args, **kwargs):
    raise AssertionError("数据源适配器不得联网（socket 被调用）")


def _bad_add(root: Path, tmp_path: Path, label: str, cfg: dict) -> AppError:
    path = tmp_path / ("bad_" + label + ".json")
    _write_json(path, cfg)
    return _expect(lambda: ds.add_source(root, path), "NF-DSA-001", label)


# ---------------------------------------------------------------- T01
def test_t01_schemas_errorcodes_cli_docs_pure_python_exactly_14() -> None:
    files = sorted(p.name for p in SCHEMA_ROOT.glob("*.json"))
    assert files == sorted(SCHEMA_FILES), files
    for name in SCHEMA_FILES:
        raw = (SCHEMA_ROOT / name).read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), name
        obj = loads_strict(raw)
        assert obj.get("$schema") == "https://json-schema.org/draft/2020-12/schema", name
        assert obj.get("additionalProperties") is False, name
        Draft202012Validator.check_schema(obj)

        def _closed(node, path="/"):
            if isinstance(node, dict):
                if node.get("type") == "object" and "properties" in node:
                    assert "additionalProperties" in node, (name, path)
                for k, v in node.items():
                    _closed(v, path + "/" + str(k))
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    _closed(v, path + "/" + str(i))

        _closed(obj)
    _invalid("nf-data-source.schema.json", {"schema_version": "nf-data-source/1", "id": "ds_x", "extra": 1})
    _invalid("nf-data-source.schema.json", {**_draft(CSV), "kind": "xml"})
    _invalid("nf-data-source.schema.json", {**_draft(CSV), "credential_ref": "plain-value"})
    _invalid("nf-data-source.schema.json", {**_draft(CSV), "schema": {"fields": []}})
    _invalid("nf-data-source.schema.json", {**_draft(CSV), "schema": {"fields": [{"name": "x", "type": "date"}]}})
    _invalid("nf-data-source-cache.schema.json", {"schema": "nf-data-source-cache/1", "state": "weird"})
    _invalid("nf-data-source-read.schema.json", {"schema": "nf-data-source-read/1", "state": "stale"})
    _invalid("nf-data-source-verify.schema.json", {"schema": "nf-data-source-verify/1", "state": "weird"})
    _invalid("nf-data-source-refresh.schema.json", {"schema": "nf-data-source-refresh/1", "state": "stale"})

    codes = {row["code"]: row for row in loads_strict(CODES_FILE.read_bytes())["codes"]}
    for code, exit_code in ERROR_CODES.items():
        assert code in codes, code
        row = codes[code]
        assert row["exit"] == exit_code, (code, row["exit"])
        assert row["severity"] == "error" and row["message"] and row["fix"], code

    hp = _run_inproc(["data-source", "--help"])
    assert hp.returncode == 0, hp.stderr
    for sub in SUBCOMMANDS:
        assert sub in hp.stdout, sub
    top = _run_inproc(["--help"])
    assert "data-source" in top.stdout and "style-pack" in top.stdout and "schema-gen" in top.stdout

    for p, marker in ((CLI_DOC, "## 146."), (PLAN_DOC, "## 10.")):
        raw = p.read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), p.name
        text = raw.decode("utf-8")
        assert marker in text, (p.name, marker)
    dtext = CLI_DOC.read_text(encoding="utf-8")
    for token in ("nf data-source", "nf-data-source/1", "NF-DSA-001", "NF-DSA-007", "source_changed", "ttl_expired"):
        assert token in dtext, token
    ptext = PLAN_DOC.read_text(encoding="utf-8")
    for token in ("V7-84", "test_v7_84_e2e.py", "NF-DSA-007", "14 道"):
        assert token in ptext, token

    allowed = {"__future__", "csv", "datetime", "io", "json", "math", "os", "re", "sqlite3", "tempfile",
               "decimal", "pathlib", "typing", "canonical", "errors"}
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                mods.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                mods.add(node.module.split(".")[0])
    assert mods <= allowed, (mods - allowed)
    src = MODULE.read_text(encoding="utf-8")
    for bad in ("import socket", "import urllib", "import requests", "http.client", "import subprocess", "ftplib"):
        assert bad not in src, bad
    ctree = ast.parse(CMD_MODULE.read_text(encoding="utf-8"))
    cmods = set()
    for node in ast.walk(ctree):
        if isinstance(node, ast.Import):
            for a in node.names:
                cmods.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            cmods.add(node.module.split(".")[0])
    assert cmods <= {"__future__", "json", "data_source", "common"}, cmods

    ttree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    names = [n.name for n in ttree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert names == EXPECTED_TESTS, names
    assert len(names) == 14


# ---------------------------------------------------------------- T02
def test_t02_fixtures_lf_pins_examples_replay_content_and_diff(tmp_path) -> None:
    ex = _examples()
    assert ex["schema"] == "nf-data-source-examples/1"
    assert ex["row_count"] == 3 and len(ex["expected_rows"]) == 3
    for rel, pin in ex["files"].items():
        if rel.startswith("configs/"):
            p = FX / rel
        else:
            p = FX / "sources" / Path(rel).name
        raw = p.read_bytes()
        assert sha256_hex(raw) == pin["sha256"], rel
        assert len(raw) == pin["bytes"], rel
        if pin["text"]:
            assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), rel
            raw.decode("utf-8")
        else:
            assert rel == "source-data/release-plan.sqlite"
            assert raw[:16] == b"SQLite format 3\x00", rel
    exraw = (FX / "examples.json").read_bytes()
    assert not exraw.startswith(BOM) and b"\r" not in exraw and exraw.endswith(NL)

    root = _seed(tmp_path)
    _add_all(root)
    for sid in ALL_IDS:
        pin = ex["sources"][sid]
        rr = ds.refresh_source(root, sid, at=AT1)
        _validate("nf-data-source-refresh.schema.json", rr)
        assert rr["state"] == "connected" and rr["result_digest"] == pin["refresh_result_digest"], sid
        assert rr["rows_digest"] == ex["rows_digest"] and rr["rows_digest"] == pin["rows_digest"], sid
        rd = ds.read_source(root, sid, at=AT1)
        _validate("nf-data-source-read.schema.json", rd)
        assert rd["rows"] == ex["expected_rows"], sid
        assert rd["result_digest"] == pin["read_result_digest"], sid
        assert rd["row_count"] == 3
        cache_raw = (root / ds.CACHE_DIR / (sid + ".json")).read_bytes()
        assert len(cache_raw) == pin["cache_bytes"] and sha256_hex(cache_raw) == pin["cache_sha256"], sid
        assert pin["cache_digest"] == rr["cache_digest"]
        assert rr["expires_at"] == pin["expires_at"]
    rows = ex["expected_rows"]
    assert [type(r["priority"]) for r in rows] == [int, int, int]
    assert all(type(r["approved"]) is bool for r in rows)
    assert all(isinstance(r["weight"], float) for r in rows)


# ---------------------------------------------------------------- T03
def test_t03_add_list_show_remove_idempotent_conflict_readonly(tmp_path) -> None:
    root = tmp_path / "empty"
    empty = ds.list_sources(root)
    _validate("nf-data-source-list.schema.json", empty)
    assert empty["count"] == 0 and empty["invalid_count"] == 0 and empty["sources"] == []
    vf = ds.verify_sources(root, at=AT1)
    _validate("nf-data-source-verify.schema.json", vf)
    assert vf["state"] == "current" and vf["verified"] is True and vf["counts"]["configs"] == 0
    assert not root.exists(), "只读命令不得创建 root/目录"

    seeded = _seed(tmp_path)
    r = _add(seeded)
    _validate("nf-data-source-add.schema.json", r)
    assert r["id"] == CSV and r["already"] is False and r["action"] == "add"
    cfg_path = seeded / ds.SOURCES_DIR / (CSV + ".json")
    raw = cfg_path.read_bytes()
    assert raw == ds._json_bytes(r["config"]) + NL
    assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL)
    assert not (seeded / ds.CACHE_DIR).exists(), "add 不应写 cache"

    r2 = _add(seeded)
    assert r2["already"] is True and r2["config_digest"] == r["config_digest"]
    assert cfg_path.read_bytes() == raw

    conflict = _draft(CSV)
    conflict.pop("config_digest", None)
    conflict["name"] = "另一个名字"
    cpath = tmp_path / "conflict.json"
    _write_json(cpath, conflict)
    exc = _expect(lambda: ds.add_source(seeded, cpath), "NF-DSA-007")
    assert cfg_path.read_bytes() == raw, "冲突零写不覆盖"
    assert exc.message

    ls = ds.list_sources(seeded)
    _validate("nf-data-source-list.schema.json", ls)
    assert ls["count"] == 1 and ls["invalid_count"] == 0
    assert ls["sources"][0]["id"] == CSV and ls["sources"][0]["state"] == "not_refreshed"
    assert ls["sources"][0]["connected"] is False
    sh = ds.show_source(seeded, CSV)
    _validate("nf-data-source-show.schema.json", sh)
    assert sh["config"]["id"] == CSV and sh["status"]["state"] == "not_refreshed"
    st = ds.status_source(seeded, CSV, at=AT1)
    _validate("nf-data-source-status.schema.json", st)
    assert st["state"] == "not_refreshed" and st["connected"] is False and st["needs_refresh"] is True
    assert st["refreshed_at"] is None and st["cache_digest"] is None
    _expect(lambda: ds.read_source(seeded, CSV, at=AT1), "NF-DSA-004")
    _expect(lambda: ds.show_source(seeded, "ds_nope"), "NF-DSA-002")
    _expect(lambda: ds.refresh_source(seeded, "ds_nope"), "NF-DSA-002")
    _expect(lambda: ds.status_source(seeded, "ds_nope"), "NF-DSA-002")
    _expect(lambda: ds.remove_source(seeded, "ds_nope"), "NF-DSA-002")
    _expect(lambda: ds.add_source(seeded, tmp_path / "missing.json"), "NF-DSA-001")

    bad_json = tmp_path / "bad.json"
    bad_json.write_bytes(b"{not json\n")
    _expect(lambda: ds.add_source(seeded, bad_json), "NF-DSA-001")
    bad_draft = _draft(CSV)
    bad_draft.pop("config_digest", None)
    bad_draft["config_digest"] = "0" * 64
    _write_json(bad_json, bad_draft)
    _expect(lambda: ds.add_source(seeded, bad_json), "NF-DSA-001")

    # 默认 created_by=human:local；缺省 created_at=当前 UTC；--by 机器身份拒绝
    draft = _draft(CSV)
    for k in ("config_digest", "created_at", "created_by"):
        draft.pop(k, None)
    draft["id"] = "ds_default_by"
    dpath = tmp_path / "default.json"
    _write_json(dpath, draft)
    rd = ds.add_source(seeded, dpath)
    assert rd["config"]["created_by"] == "human:local"
    assert ds._valid_at(rd["config"]["created_at"])
    draft["id"] = "ds_machine_by"
    _write_json(dpath, draft)
    _expect(lambda: ds.add_source(seeded, dpath, by="ai"), "NF-DSA-001")
    _expect(lambda: ds.add_source(seeded, dpath, at="2026-12-20 03:00:00"), "NF-DSA-001")

    # refresh 后 remove：同时删 cache；再 remove → 002
    ds.refresh_source(seeded, CSV, at=AT1)
    assert (seeded / ds.CACHE_DIR / (CSV + ".json")).is_file()
    rm = ds.remove_source(seeded, CSV)
    _validate("nf-data-source-remove.schema.json", rm)
    assert rm["removed_config"] is True and rm["removed_cache"] is True
    assert not cfg_path.exists() and not (seeded / ds.CACHE_DIR / (CSV + ".json")).exists()
    _expect(lambda: ds.show_source(seeded, CSV), "NF-DSA-002")
    _expect(lambda: ds.remove_source(seeded, CSV), "NF-DSA-002")
    rm2 = ds.remove_source(seeded, "ds_default_by")
    assert rm2["removed_config"] is True and rm2["removed_cache"] is False


# ---------------------------------------------------------------- T04
def test_t04_csv_json_sqlite_refresh_read_typed_rows_offline(tmp_path, monkeypatch) -> None:
    root = _seed(tmp_path)
    _add_all(root)
    ex = _examples()
    before_sources = _tree(root / "source-data")
    src_before = {sid: (root / ds.SOURCES_DIR / (sid + ".json")).read_bytes() for sid in ALL_IDS}
    monkeypatch.setattr(socket, "socket", _boom)
    monkeypatch.setattr(socket, "create_connection", _boom)
    for sid in ALL_IDS:
        rr = ds.refresh_source(root, sid, at=AT1)
        _validate("nf-data-source-refresh.schema.json", rr)
        assert rr["state"] == "connected" and rr["connected"] is True, (sid, rr["reason"])
        assert rr["row_count"] == 3 and rr["rows_seen"] == 3 and rr["issue_count"] == 0 and rr["issues"] == []
        assert rr["rows_digest"] == ex["rows_digest"] and rr["reason"] is None
        assert rr["cache_path"] == "data-source-cache/" + sid + ".json"
        assert rr["credential_ref"] == ("env:NF_RELEASE_SOURCE_TOKEN" if sid == CSV else None)
        rd = ds.read_source(root, sid, at=AT1)
        _validate("nf-data-source-read.schema.json", rd)
        assert rd["state"] == "connected" and rd["connected"] is True
        assert rd["rows"] == ex["expected_rows"] and rd["row_count"] == 3
        assert rd["rows_digest"] == rr["rows_digest"] == ex["rows_digest"]
        cfg = _draft(sid)
        assert rd["fields"] == cfg["schema"]["fields"]
        assert rd["primary"] == "title"
        assert rd["name"] == cfg["name"] and rd["slot_id"] == cfg["slot_id"] and rd["kind"] == cfg["kind"]
        cache_raw = (root / ds.CACHE_DIR / (sid + ".json")).read_bytes()
        assert not cache_raw.startswith(BOM) and b"\r" not in cache_raw and cache_raw.endswith(NL)
        cache = json.loads(cache_raw)
        assert cache["state"] == "connected" and cache["rows"] == ex["expected_rows"]
        assert cache["rows_digest"] == rd["rows_digest"] and cache["row_count"] == 3
        assert cache["cache_digest"] == rd["cache_digest"] == rr["cache_digest"]
        assert cache["source_digest"] == cfg["config_digest"]
    assert {sid: _tree(root / "source-data") for sid in ALL_IDS}[CSV] == before_sources
    assert all((root / ds.SOURCES_DIR / (sid + ".json")).read_bytes() == src_before[sid] for sid in ALL_IDS)
    st = ds.status_source(root, CSV, at=AT1)
    _validate("nf-data-source-status.schema.json", st)
    assert st["state"] == "connected" and st["connected"] is True and st["needs_refresh"] is False
    assert st["row_count"] == 3 and st["rows_digest"] == ex["rows_digest"] and "rows" not in st
    vf = ds.verify_sources(root, at=AT1)
    _validate("nf-data-source-verify.schema.json", vf)
    assert vf["state"] == "current" and vf["verified"] is True and vf["counts"]["current"] == 4
    assert vf["counts"]["configs"] == 4 and vf["counts"]["caches"] == 4 and vf["issue_count"] == 0

    # SQLite 只读：连接 URI 带 mode=ro，写语句进不了 query 校验（T06 另测）；这里确认 READ 不改源 DB
    db = root / "source-data" / "release-plan.sqlite"
    assert sha256_hex(db.read_bytes()) == ex["files"]["source-data/release-plan.sqlite"]["sha256"]


# ---------------------------------------------------------------- T05
def test_t05_schema_validation_issues_invalid_schema_no_fake_data(tmp_path) -> None:
    root = _seed(tmp_path)
    _add_all(root)
    csvp = root / "source-data" / "release-plan.csv"
    csvp.write_bytes(("title,priority,owner,approved,weight\n"
                      ",abc,,true,1.5\n"
                      "离线数据适配,2,bob,maybe,2.0\n"
                      "本地源验收,3,carol,true,notnum\n").encode("utf-8"))
    rr = ds.refresh_source(root, CSV, at=AT1)
    _validate("nf-data-source-refresh.schema.json", rr)
    assert rr["state"] == "invalid_schema" and rr["connected"] is False
    assert rr["row_count"] == 0 and rr["rows_seen"] == 3 and len(rr["issues"]) == 5
    assert rr["issue_count"] == 5 and len(rr["issues"]) == 5
    assert rr["rows_digest"] == ds._digest([]) and rr["rows_digest"] == digest([])
    assert rr["reason"].startswith("schema_validation_failed:")
    assert _issue_set(rr["issues"]) == {
        (1, "title", "required_missing"), (1, "priority", "invalid_integer"), (1, "owner", "required_missing"),
        (2, "approved", "invalid_boolean"), (3, "weight", "invalid_number")}
    assert all(isinstance(i["message"], str) and i["message"] for i in rr["issues"])
    cache = json.loads((root / ds.CACHE_DIR / (CSV + ".json")).read_bytes())
    assert cache["state"] == "invalid_schema" and cache["rows"] == [] and cache["row_count"] == 0
    exc = _expect(lambda: ds.read_source(root, CSV, at=AT1), "NF-DSA-006")
    assert "rows" not in exc.result, "invalid_schema 不返回假 rows"
    assert exc.result["state"] == "invalid_schema" and exc.result["issue_count"] == 5
    _validate("nf-data-source-status.schema.json", exc.result)
    st = ds.status_source(root, CSV, at=AT1)
    assert st["state"] == "invalid_schema" and st["connected"] is False and st["needs_refresh"] is True
    assert _issue_set(st["issues"]) == _issue_set(rr["issues"])
    vexc = _expect(lambda: ds.verify_sources(root, at=AT1), "NF-DSA-004")
    assert vexc.result["state"] == "stale"
    assert any(i["code"] == "schema_validation_failed" and i["target"] == CSV for i in vexc.result["issues"])

    # CSV 多余列 → unexpected_field
    csvp.write_bytes(b"title,priority,owner,approved,weight,note\n\xe6\x9c\xac\xe5\x9c\xb0\xe6\xba\x90\xe9\xaa\x8c\xe6\x94\xb6,3,carol,true,3.25,x\n")
    rr = ds.refresh_source(root, CSV, at=AT1)
    assert rr["state"] == "invalid_schema" and rr["issue_count"] == 1
    assert _issue_set(rr["issues"]) == {(1, "note", "unexpected_field")}

    # 恢复 CSV → connected
    shutil.copyfile(FX / "sources" / "release-plan.csv", csvp)
    rr = ds.refresh_source(root, CSV, at=AT1)
    assert rr["state"] == "connected" and rr["row_count"] == 3 and rr["issues"] == []
    rd = ds.read_source(root, CSV, at=AT1)
    assert rd["rows"] == _examples()["expected_rows"]

    # JSON 原生类型校验
    jsonp = root / "source-data" / "release-plan.json"
    jsonp.write_bytes((json.dumps([
        {"title": None, "priority": "1", "owner": "alice", "approved": "true", "weight": 1.5},
        {"title": "离线数据适配", "priority": 2, "owner": "bob", "approved": False},
        {"title": "本地源验收", "priority": 3, "owner": "carol", "approved": True, "weight": 3.25, "note": 1},
    ], ensure_ascii=False) + "\n").encode("utf-8"))
    rrj = ds.refresh_source(root, JSON_ID, at=AT1)
    assert rrj["state"] == "invalid_schema" and rrj["connected"] is False and rrj["issue_count"] == 5
    assert _issue_set(rrj["issues"]) == {
        (1, "title", "required_missing"), (1, "priority", "type_mismatch"), (1, "approved", "type_mismatch"),
        (2, "weight", "required_missing"), (3, "note", "unexpected_field")}
    excj = _expect(lambda: ds.read_source(root, JSON_ID, at=AT1), "NF-DSA-006")
    assert "rows" not in excj.result and excj.result["state"] == "invalid_schema"
    shutil.copyfile(FX / "sources" / "release-plan.json", jsonp)
    assert ds.refresh_source(root, JSON_ID, at=AT1)["state"] == "connected"
    assert ds.read_source(root, JSON_ID, at=AT1)["rows"] == _examples()["expected_rows"]


# ---------------------------------------------------------------- T06
def test_t06_invalid_config_schema_kind_type_duplicates_query_rejected(tmp_path) -> None:
    root = tmp_path / "badroot"

    def bad(label: str, mutate, base: str = CSV) -> AppError:
        cfg = _draft(base)
        cfg.pop("config_digest", None)
        mutate(cfg)
        return _bad_add(root, tmp_path, label, cfg)

    bad("kind", lambda c: c.update(kind="xml"))
    bad("schema_not_obj", lambda c: c.update(schema="x"))
    bad("fields_empty", lambda c: c["schema"].update(fields=[]))
    bad("fields_missing", lambda c: c["schema"].pop("fields"))
    bad("unknown_type", lambda c: c["schema"]["fields"][0].update(type="date"))
    bad("unknown_type_int", lambda c: c["schema"]["fields"][1].update(type="float"))
    bad("dup_fields", lambda c: c["schema"]["fields"].append({"name": "title", "type": "string"}))
    bad("primary_unknown", lambda c: c["schema"].update(primary="nope"))
    bad("required_not_bool", lambda c: c["schema"]["fields"][0].update(required="yes"))
    bad("field_extra_key", lambda c: c["schema"]["fields"][0].update(format="x"))
    bad("field_bad_name", lambda c: c["schema"]["fields"][0].update(name="bad,name"))
    bad("policy", lambda c: c["refresh"].update(policy="auto"))
    bad("ttl_missing", lambda c: c.update(refresh={"policy": "ttl"}))
    bad("ttl_zero", lambda c: c.update(refresh={"policy": "ttl", "ttl_seconds": 0}))
    bad("ttl_str", lambda c: c.update(refresh={"policy": "ttl", "ttl_seconds": "3600"}))
    bad("ttl_bool", lambda c: c.update(refresh={"policy": "ttl", "ttl_seconds": True}))
    bad("manual_ttl", lambda c: c.update(refresh={"policy": "manual", "ttl_seconds": 60}))
    bad("refresh_extra", lambda c: c["refresh"].update(every=1))
    bad("locator_abs", lambda c: c.update(locator="/etc/passwd"))
    bad("locator_dotdot", lambda c: c.update(locator="../escape.csv"))
    bad("locator_inner_dotdot", lambda c: c.update(locator="source-data/../x.csv"))
    bad("locator_backslash", lambda c: c.update(locator="source-data\\release-plan.csv"))
    bad("locator_empty_seg", lambda c: c.update(locator="source-data//release-plan.csv"))
    bad("locator_scheme", lambda c: c.update(locator="file:release-plan.csv"))
    bad("id_bad", lambda c: c.update(id="bad"))
    bad("id_upper", lambda c: c.update(id="ds_Upper"))
    bad("name_empty", lambda c: c.update(name=""))
    bad("name_ctrl", lambda c: c.update(name="bad\nname"))
    bad("slot_bad", lambda c: c.update(slot_id=" bad slot"))
    bad("version", lambda c: c.update(schema_version="nf-data-source/2"))
    bad("unknown_key", lambda c: c.update(extra=1))
    bad("missing_name", lambda c: c.pop("name"))
    bad("csv_table", lambda c: c.update(table="plan"))
    bad("json_query", lambda c: c.update(query="SELECT 1"), JSON_ID)
    bad("cred_env_lower", lambda c: c.update(credential_ref="env:lower"))
    bad("cred_env_empty", lambda c: c.update(credential_ref="env:"))
    bad("cred_plain", lambda c: c.update(credential_ref="hunter2-not-a-ref"))
    bad("digest_wrong", lambda c: c.update(config_digest="0" * 64))
    bad("created_at", lambda c: c.update(created_at="2026-12-20T03:00:00"))
    bad("created_by", lambda c: c.update(created_by="ai:bot"))
    bad("sqlite_both", lambda c: c.update(table="plan"), QUERY_ID)
    bad("sqlite_neither", lambda c: c.pop("query", None), QUERY_ID)
    bad("query_delete", lambda c: c.update(query="DELETE FROM plan"), QUERY_ID)
    bad("query_update", lambda c: c.update(query="UPDATE plan SET priority=1"), QUERY_ID)
    bad("query_drop", lambda c: c.update(query="DROP TABLE plan"), QUERY_ID)
    bad("query_multi", lambda c: c.update(query="SELECT * FROM plan; DROP TABLE plan"), QUERY_ID)
    bad("query_with", lambda c: c.update(query="WITH x AS (SELECT 1) SELECT * FROM x"), QUERY_ID)
    bad("query_pragma", lambda c: c.update(query="PRAGMA table_info(plan)"), QUERY_ID)
    bad("query_insert", lambda c: c.update(query="INSERT INTO plan VALUES (1)"), QUERY_ID)
    bad("query_attach", lambda c: c.update(query="ATTACH DATABASE 'x' AS y"), QUERY_ID)
    bad("query_comment", lambda c: c.update(query="SELECT * FROM plan -- note"), QUERY_ID)
    bad("query_block_comment", lambda c: c.update(query="SELECT /* x */ * FROM plan"), QUERY_ID)
    bad("query_nonsense", lambda c: c.update(query="hello world"), QUERY_ID)
    bad("table_bad", lambda c: c.update(table="plan; DROP TABLE plan"), SQLITE_ID)
    bad("table_and_query", lambda c: c.update(query="SELECT * FROM plan"), SQLITE_ID)

    assert not (root / ds.SOURCES_DIR).exists(), "全部非法配置都应零写"
    assert not (root / ds.CACHE_DIR).exists()
    ls = ds.list_sources(root)
    assert ls["count"] == 0 and ls["invalid_count"] == 0
    assert not root.exists()


# ---------------------------------------------------------------- T07
def test_t07_refresh_policies_manual_on_open_ttl_stale_no_silent_old(tmp_path) -> None:
    root = _seed(tmp_path)
    _add_all(root)
    ex = _examples()
    # --- ttl (csv 3600)
    rr = ds.refresh_source(root, CSV, at=AT1)
    assert rr["state"] == "connected" and rr["expires_at"] == AT3600 and rr["policy"] == "ttl" and rr["ttl_seconds"] == 3600
    st = ds.status_source(root, CSV, at=AT30)
    _validate("nf-data-source-status.schema.json", st)
    assert st["state"] == "connected" and st["connected"] is True and st["needs_refresh"] is False
    st_edge = ds.status_source(root, CSV, at=AT3600)
    assert st_edge["state"] == "stale" and st_edge["connected"] is False and st_edge["needs_refresh"] is True
    assert st_edge["reason"].startswith("ttl_expired:") and st_edge["expires_at"] == AT3600
    exc = _expect(lambda: ds.read_source(root, CSV, at=AT3600), "NF-DSA-004")
    assert exc.result["state"] == "stale" and "rows" not in exc.result and exc.result["reason"].startswith("ttl_expired:")
    _validate("nf-data-source-status.schema.json", exc.result)
    exc2 = _expect(lambda: ds.read_source(root, CSV, at=AT3601), "NF-DSA-004")
    assert exc2.result["state"] == "stale"
    vf = _expect(lambda: ds.verify_sources(root, at=AT3600), "NF-DSA-004")
    assert vf.result["state"] == "stale" and any(i["code"] == "ttl_expired" and i["target"] == CSV for i in vf.result["issues"])
    # refresh renews
    rr2 = ds.refresh_source(root, CSV, at=AT3600)
    assert rr2["state"] == "connected" and rr2["expires_at"] == "2026-12-20T05:00:00Z"
    rd = ds.read_source(root, CSV, at=AT3601)
    assert rd["rows"] == ex["expected_rows"]
    assert ds.status_source(root, CSV, at="2026-12-20T05:00:00Z")["state"] == "stale"

    # --- ttl query (600s)
    rrq = ds.refresh_source(root, QUERY_ID, at=AT1)
    assert rrq["expires_at"] == "2026-12-20T03:10:00Z"
    assert ds.status_source(root, QUERY_ID, at="2026-12-20T03:09:59Z")["state"] == "connected"
    assert ds.status_source(root, QUERY_ID, at="2026-12-20T03:10:00Z")["state"] == "stale"
    _expect(lambda: ds.read_source(root, QUERY_ID, at="2026-12-20T03:10:00Z"), "NF-DSA-004")

    # --- manual sqlite：无 TTL，永不因时间过期；仍返回真实行
    rrm = ds.refresh_source(root, SQLITE_ID, at=AT1)
    assert rrm["policy"] == "manual" and rrm["expires_at"] is None
    stm = ds.status_source(root, SQLITE_ID, at="2030-01-01T00:00:00Z")
    assert stm["state"] == "connected" and stm["connected"] is True and stm["expires_at"] is None
    rdm = ds.read_source(root, SQLITE_ID, at="2030-01-01T00:00:00Z")
    assert rdm["rows"] == ex["expected_rows"] and rdm["policy"] == "manual" and rdm["expires_at"] is None
    cfgm = _draft(SQLITE_ID)
    assert cfgm["refresh"] == {"policy": "manual"}
    assert loads_strict((root / ds.SOURCES_DIR / (SQLITE_ID + ".json")).read_bytes())["refresh"] == {"policy": "manual"}

    # --- on_open json：没缓存 read 自动刷新；每次 read 重新解析源；源变无需手动 refresh 就返回新数据
    cfgj = _draft(JSON_ID)
    assert cfgj["refresh"] == {"policy": "on_open"}
    assert ds.status_source(root, JSON_ID, at=AT1)["state"] == "not_refreshed"
    assert not (root / ds.CACHE_DIR / (JSON_ID + ".json")).exists()
    rd1 = ds.read_source(root, JSON_ID, at=AT1)
    assert rd1["rows"] == ex["expected_rows"] and rd1["refreshed_at"] == AT1 and rd1["policy"] == "on_open"
    assert rd1["expires_at"] is None
    assert (root / ds.CACHE_DIR / (JSON_ID + ".json")).is_file()
    rd2 = ds.read_source(root, JSON_ID, at=AT30)
    assert rd2["refreshed_at"] == AT30 and rd2["rows"] == ex["expected_rows"]
    cache = json.loads((root / ds.CACHE_DIR / (JSON_ID + ".json")).read_bytes())
    assert cache["refreshed_at"] == AT30 and cache["policy"] == "on_open" and cache["expires_at"] is None
    jsonp = root / "source-data" / "release-plan.json"
    rows = copy.deepcopy(ex["expected_rows"])
    rows.append({"title": "新增验收项", "priority": 4, "owner": "dave", "approved": False, "weight": 4.5})
    jsonp.write_bytes((json.dumps(rows, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    rd3 = ds.read_source(root, JSON_ID, at=AT3600)
    assert rd3["row_count"] == 4 and rd3["rows"][-1]["title"] == "新增验收项" and rd3["rows"][-1]["priority"] == 4
    assert rd3["rows_digest"] != ex["rows_digest"] and rd3["refreshed_at"] == AT3600
    # 修回后 on_open read 仍可用
    shutil.copyfile(FX / "sources" / "release-plan.json", jsonp)
    assert ds.read_source(root, JSON_ID, at=AT3600)["rows"] == ex["expected_rows"]


# ---------------------------------------------------------------- T08
def test_t08_inline_secret_rejected_env_value_never_leaks(tmp_path, monkeypatch) -> None:
    sentinel = "NF_FAKE_SENTINEL_7f3a9c2b_token_value_do_not_leak"
    monkeypatch.setenv("NF_RELEASE_SOURCE_TOKEN", sentinel)
    root = _seed(tmp_path)
    _add_all(root)
    blobs: list = []

    def grab(x) -> None:
        blobs.append(json.dumps(x, ensure_ascii=False, sort_keys=True))

    for sid in ALL_IDS:
        grab(ds.refresh_source(root, sid, at=AT1))
        grab(ds.read_source(root, sid, at=AT1))
        grab(ds.status_source(root, sid, at=AT1))
    grab(ds.list_sources(root))
    grab(ds.show_source(root, CSV))
    grab(ds.verify_sources(root, at=AT1))
    for sid in ALL_IDS:
        blobs.append((root / ds.SOURCES_DIR / (sid + ".json")).read_text(encoding="utf-8"))
        blobs.append((root / ds.CACHE_DIR / (sid + ".json")).read_text(encoding="utf-8"))
    # in-process CLI JSON + human 输出
    for argv in (["--json", "data-source", "status", CSV, "--root", str(root), "--at", AT1],
                 ["--json", "data-source", "read", CSV, "--root", str(root), "--at", AT1],
                 ["--json", "data-source", "refresh", CSV, "--root", str(root), "--at", AT1],
                 ["--json", "data-source", "list", "--root", str(root)],
                 ["--json", "data-source", "show", CSV, "--root", str(root)],
                 ["data-source", "status", CSV, "--root", str(root), "--at", AT1],
                 ["data-source", "read", CSV, "--root", str(root), "--at", AT1],
                 ["data-source", "show", CSV, "--root", str(root)]):
        p = _run_inproc(argv)
        blobs.append(p.stdout + p.stderr)
    assert all(sentinel not in b for b in blobs), "环境变量 fake 值泄露到输出/文件"
    cfg = loads_strict((root / ds.SOURCES_DIR / (CSV + ".json")).read_bytes())
    assert cfg["credential_ref"] == "env:NF_RELEASE_SOURCE_TOKEN"
    cache = json.loads((root / ds.CACHE_DIR / (CSV + ".json")).read_bytes())
    assert cache["credential_ref"] == "env:NF_RELEASE_SOURCE_TOKEN"
    assert "NF_RELEASE_SOURCE_TOKEN" in json.dumps(ds.status_source(root, CSV, at=AT1))

    # 子进程环境值同样不出现
    proc = run_cli("--json", "data-source", "read", CSV, "--root", str(root), "--at", AT1,
                   env={"NF_RELEASE_SOURCE_TOKEN": sentinel})
    envl = proc.envelope()
    assert envl["result"]["state"] == "connected" and sentinel not in proc.stdout + proc.stderr

    # 断连/错误路径（env 仍设置）也不泄露
    root2 = _seed(tmp_path, "secroot")
    probe = _draft(CSV)
    probe.pop("config_digest", None)
    probe["id"] = "ds_secret_probe"
    probe["locator"] = "source-data/missing.csv"
    ppath = tmp_path / "probe.json"
    _write_json(ppath, probe)
    ds.add_source(root2, ppath)
    grab(ds.refresh_source(root2, "ds_secret_probe", at=AT1))
    exc = _expect(lambda: ds.read_source(root2, "ds_secret_probe", at=AT1), "NF-DSA-005")
    grab(exc.result)
    blobs.append(exc.message + exc.fix)
    grab(ds.status_source(root2, "ds_secret_probe", at=AT1))
    grab(ds.list_sources(root2))
    grab(ds.show_source(root2, "ds_secret_probe"))
    vx = _expect(lambda: ds.verify_sources(root2, at=AT1), "NF-DSA-004")
    grab(vx.result)
    blobs.append(vx.message)
    for argv in (["--json", "data-source", "read", "ds_secret_probe", "--root", str(root2), "--at", AT1],
                 ["data-source", "refresh", "ds_secret_probe", "--root", str(root2), "--at", AT1]):
        p = _run_inproc(argv)
        blobs.append(p.stdout + p.stderr)
    assert all(sentinel not in b for b in blobs), "错误/断连路径泄露 env 值"

    # inline 明文键全部拒绝，且报错不回显秘密值
    secroot = tmp_path / "inline_root"
    for key in ("password", "token", "api_key", "secret", "dsn"):
        cfg = _draft(CSV)
        cfg.pop("config_digest", None)
        secret_value = "hunter2-" + key + "-" + sentinel
        cfg[key] = secret_value
        p = tmp_path / ("inline_" + key + ".json")
        _write_json(p, cfg)
        ex_inline = _expect(lambda: ds.add_source(secroot, p), "NF-DSA-001", key)
        assert key in ex_inline.message and secret_value not in ex_inline.message, key
        assert not (secroot / ds.SOURCES_DIR).exists(), key
    cfg = _draft(CSV)
    cfg.pop("config_digest", None)
    cfg["refresh"]["api_key"] = "inline-nested-secret"
    p = tmp_path / "inline_nested.json"
    _write_json(p, cfg)
    exn = _expect(lambda: ds.add_source(secroot, p), "NF-DSA-001", "nested")
    assert "inline-nested-secret" not in exn.message
    assert not (secroot / ds.SOURCES_DIR).exists()

    # 环境变量不存在时本地源仍可用（仅引用名，不需要值）；fake 值仍不出现在任何输出
    monkeypatch.delenv("NF_RELEASE_SOURCE_TOKEN", raising=False)
    rr = ds.refresh_source(root, CSV, at=AT1)
    assert rr["state"] == "connected" and rr["credential_ref"] == "env:NF_RELEASE_SOURCE_TOKEN"
    assert ds.read_source(root, CSV, at=AT1)["row_count"] == 3
    assert sentinel not in json.dumps(ds.status_source(root, CSV, at=AT1))


# ---------------------------------------------------------------- T09
def test_t09_disconnect_missing_badcsv_json_sqlite_then_recover(tmp_path) -> None:
    root = _seed(tmp_path)
    _add_all(root)
    ex = _examples()
    csvp = root / "source-data" / "release-plan.csv"
    jsonp = root / "source-data" / "release-plan.json"
    dbp = root / "source-data" / "release-plan.sqlite"

    def disc(sid: str, prefix: str, at: str = AT1) -> dict:
        rr = ds.refresh_source(root, sid, at=at)
        _validate("nf-data-source-refresh.schema.json", rr)
        assert rr["state"] == "disconnected" and rr["connected"] is False, (sid, rr["state"], rr["reason"])
        assert rr["reason"] and rr["reason"].startswith(prefix + ":"), (sid, rr["reason"])
        assert rr["row_count"] == 0 and rr["rows_digest"] == ds._digest([]) and rr["issues"] == [] and rr["issue_count"] == 0
        exc = _expect(lambda: ds.read_source(root, sid, at=at), "NF-DSA-005", sid)
        assert "rows" not in exc.result, "断连不得返回 rows"
        assert exc.result["state"] == "disconnected" and exc.result["connected"] is False
        assert exc.result["reason"].startswith(prefix + ":")
        _validate("nf-data-source-status.schema.json", exc.result)
        st = ds.status_source(root, sid, at=at)
        assert st["state"] == "disconnected" and st["connected"] is False and st["needs_refresh"] is True
        _validate("nf-data-source-status.schema.json", st)
        cache = json.loads((root / ds.CACHE_DIR / (sid + ".json")).read_bytes())
        assert cache["state"] == "disconnected" and cache["connected"] is False and cache["rows"] == [] and cache["row_count"] == 0
        return rr

    def connected(sid: str, at: str = AT1, rows_n: int = 3) -> dict:
        rr = ds.refresh_source(root, sid, at=at)
        assert rr["state"] == "connected" and rr["connected"] is True, (sid, rr["state"], rr["reason"], rr["issues"])
        rd = ds.read_source(root, sid, at=at)
        assert rd["row_count"] == rows_n
        return rr

    # CSV 缺失 → source_missing；read 005；verify 004；恢复后 connected + 真实 rows
    csv_orig = csvp.read_bytes()
    csvp.unlink()
    disc(CSV, "source_missing")
    vx = _expect(lambda: ds.verify_sources(root, at=AT1), "NF-DSA-004")
    assert any(i["code"] == "source_missing" and i["target"] == CSV for i in vx.result["issues"])
    csvp.write_bytes(csv_orig)
    connected(CSV)
    assert ds.read_source(root, CSV, at=AT1)["rows"] == ex["expected_rows"]

    # CSV 结构错误 → disconnected（不是 issues）
    for label, data, prefix in [
        ("dup_header", b"title,title,owner,approved,weight\nx,y,alice,true,1.5\n", "csv_invalid"),
        ("row_width", b"title,priority,owner,approved,weight\na,b\n", "csv_invalid"),
        ("empty", b"", "csv_empty"),
        ("bad_utf8", b"title,priority,owner,approved,weight\n\xff\xfe,1,a,true,1.5\n", "source_encoding"),
    ]:
        csvp.write_bytes(data)
        disc(CSV, prefix)
    csvp.write_bytes(csv_orig)
    connected(CSV)

    # JSON 损坏/结构错误 → disconnected；恢复 connected
    json_orig = jsonp.read_bytes()
    for data, prefix in [(b"{not json\n", "json_invalid"), (b'{"title": "x"}\n', "json_not_array"),
                         (b"[1, 2]\n", "json_item_not_object"), (b'[{"title": "x", "x": }]\n', "json_invalid")]:
        jsonp.write_bytes(data)
        disc(JSON_ID, prefix)
    jsonp.write_bytes(json_orig)
    assert ds.refresh_source(root, JSON_ID, at=AT1)["state"] == "connected"
    assert ds.read_source(root, JSON_ID, at=AT1)["rows"] == ex["expected_rows"]

    # SQLite 缺文件 / 坏 DB / 缺表 / 缺列 / query 错误
    db_orig = dbp.read_bytes()
    dbp.unlink()
    disc(SQLITE_ID, "source_missing")
    disc(QUERY_ID, "source_missing")
    dbp.write_bytes(b"this is not a sqlite database at all")
    rbad = ds.refresh_source(root, SQLITE_ID, at=AT1)
    assert rbad["state"] == "disconnected" and rbad["reason"].split(":", 1)[0] in ("db_invalid", "query_error", "db_open_error")
    rbadq = ds.refresh_source(root, QUERY_ID, at=AT1)
    assert rbadq["state"] == "disconnected" and rbadq["reason"].split(":", 1)[0] in ("db_invalid", "query_error", "db_open_error")
    _expect(lambda: ds.read_source(root, SQLITE_ID, at=AT1), "NF-DSA-005")
    dbp.unlink()
    c = sqlite3.connect(str(dbp))
    c.execute("CREATE TABLE other (x INTEGER)")
    c.commit()
    c.close()
    disc(SQLITE_ID, "table_missing")
    rq = ds.refresh_source(root, QUERY_ID, at=AT1)
    assert rq["state"] == "disconnected" and rq["reason"].startswith("query_error:")
    _expect(lambda: ds.read_source(root, QUERY_ID, at=AT1), "NF-DSA-005")
    dbp.unlink()
    c = sqlite3.connect(str(dbp))
    c.execute("CREATE TABLE plan (title TEXT, priority INTEGER, owner TEXT, approved INTEGER)")
    c.commit()
    c.close()
    disc(SQLITE_ID, "table_column_missing")
    dbp.write_bytes(db_orig)
    connected(SQLITE_ID)
    connected(QUERY_ID)
    assert ds.read_source(root, SQLITE_ID, at=AT1)["rows"] == ex["expected_rows"]

    # 目录当源文件 → source_unreadable；换成真文件后 connected
    dir_cfg = _draft(CSV)
    dir_cfg.pop("config_digest", None)
    dir_cfg["id"] = "ds_dir_probe"
    dir_cfg["locator"] = "source-data/adir"
    dp = tmp_path / "dir_probe.json"
    _write_json(dp, dir_cfg)
    ds.add_source(root, dp)
    (root / "source-data" / "adir").mkdir()
    disc("ds_dir_probe", "source_unreadable")
    (root / "source-data" / "adir").rmdir()
    (root / "source-data" / "adir").write_bytes(csv_orig)
    connected("ds_dir_probe")

    # 只读查询错误（SELECT 不存在的列）→ query_error；修 query 需新配置
    bq = _draft(QUERY_ID)
    bq.pop("config_digest", None)
    bq["id"] = "ds_bad_query"
    bq["query"] = "SELECT title, nope FROM plan"
    bp = tmp_path / "bad_query.json"
    _write_json(bp, bq)
    ds.add_source(root, bp)
    disc("ds_bad_query", "query_error")


# ---------------------------------------------------------------- T10
def test_t10_config_cache_rows_digest_time_policy_tamper_fail_closed(tmp_path) -> None:
    base = _seed(tmp_path, "base")
    _add_all(base)
    _refresh_all(base)

    def fresh(name: str) -> Path:
        return _fresh(base, tmp_path, name)

    def vfail(root: Path, code: str, state: str) -> AppError:
        before = _tree(root)
        exc = _expect(lambda: ds.verify_sources(root, at=AT1), code)
        assert exc.result["state"] == state, (code, exc.result["state"], exc.result["issues"][:3])
        assert exc.result["verified"] is False
        assert _tree(root) == before, "verify 失败不得写/修"
        return exc

    # 1 config raw 追加换行（非 canonical+LF）
    r = fresh("t01")
    p = r / ds.SOURCES_DIR / (CSV + ".json")
    p.write_bytes(p.read_bytes() + NL)
    vfail(r, "NF-DSA-003", "invalid")
    _expect(lambda: ds.status_source(r, CSV, at=AT1), "NF-DSA-003")

    # 2 config 字段被改但没有重签 config_digest
    r = fresh("t02")
    p = r / ds.SOURCES_DIR / (CSV + ".json")
    txt = p.read_text(encoding="utf-8")
    assert txt.count("发布排期（CSV）") == 1
    p.write_bytes(txt.replace("发布排期（CSV）", "发布排期X（CSV）").encode("utf-8"))
    vfail(r, "NF-DSA-003", "invalid")

    # 3 config pretty（非 canonical）
    r = fresh("t03")
    p = r / ds.SOURCES_DIR / (CSV + ".json")
    p.write_bytes((json.dumps(loads_strict(p.read_bytes()), ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    vfail(r, "NF-DSA-003", "invalid")

    # 4 config 字段改类型并重签：旧缓存绑定失效 → stale config_changed
    r = fresh("t04")
    _rewrite_config(r, CSV, lambda c: c["schema"]["fields"][0].update(type="integer"), resign=True)
    v = vfail(r, "NF-DSA-004", "stale")
    assert any(i["code"] == "config_changed" and i["target"] == CSV for i in v.result["issues"])
    st = ds.status_source(r, CSV, at=AT1)
    assert st["state"] == "stale" and st["reason"].startswith("config_changed:")
    _expect(lambda: ds.read_source(r, CSV, at=AT1), "NF-DSA-004")

    # 5 cache raw 改 state 不重签
    r = fresh("t05")
    _rewrite_cache(r, CSV, lambda c: c.update(state="disconnected"), resign=False)
    vfail(r, "NF-DSA-003", "invalid")
    _expect(lambda: ds.status_source(r, CSV, at=AT1), "NF-DSA-003")
    _expect(lambda: ds.read_source(r, CSV, at=AT1), "NF-DSA-003")

    # 6 cache rows 改值不重签
    r = fresh("t06")
    _rewrite_cache(r, CSV, lambda c: c["rows"][0].update(priority=99), resign=False)
    vfail(r, "NF-DSA-003", "invalid")
    _expect(lambda: ds.read_source(r, CSV, at=AT1), "NF-DSA-003")

    # 7 rows 改成错类型 + rows_digest/row_count/cache_digest 全部重签 → 类型校验仍 invalid
    r = fresh("t07")

    def _bad_type(c):
        c["rows"][0]["priority"] = "x"
        c["rows_digest"] = ds._digest(c["rows"])
        c["row_count"] = len(c["rows"])
    _rewrite_cache(r, CSV, _bad_type, resign=True)
    vfail(r, "NF-DSA-003", "invalid")
    _expect(lambda: ds.read_source(r, CSV, at=AT1), "NF-DSA-003")

    # 8 rows_digest 被改（不重签 / 重签 cache_digest 但 rows_digest 与 rows 不符）
    r = fresh("t08")
    _rewrite_cache(r, CSV, lambda c: c.update(rows_digest="0" * 64), resign=False)
    vfail(r, "NF-DSA-003", "invalid")
    r = fresh("t08b")
    _rewrite_cache(r, CSV, lambda c: c.update(rows_digest="0" * 64), resign=True)
    vfail(r, "NF-DSA-003", "invalid")

    # 9 row_count 被改并重签 → 与 rows/rows_seen 不自洽
    r = fresh("t09")
    _rewrite_cache(r, CSV, lambda c: c.update(row_count=2), resign=True)
    vfail(r, "NF-DSA-003", "invalid")

    # 10 refreshed_at 被改（不重签 / 重签但 expires_at 未同步）
    r = fresh("t10")
    _rewrite_cache(r, CSV, lambda c: c.update(refreshed_at=AT30), resign=False)
    vfail(r, "NF-DSA-003", "invalid")
    r = fresh("t10b")
    _rewrite_cache(r, CSV, lambda c: c.update(refreshed_at=AT30), resign=True)
    vfail(r, "NF-DSA-003", "invalid")

    # 11 expires_at 被改（不重签 / 重签但 ≠ refreshed_at+ttl）
    r = fresh("t11")
    _rewrite_cache(r, CSV, lambda c: c.update(expires_at="2026-12-20T05:00:00Z"), resign=False)
    vfail(r, "NF-DSA-003", "invalid")
    r = fresh("t11b")
    _rewrite_cache(r, CSV, lambda c: c.update(expires_at="2026-12-20T05:00:00Z"), resign=True)
    vfail(r, "NF-DSA-003", "invalid")
    _expect(lambda: ds.status_source(r, CSV, at=AT1), "NF-DSA-003")

    # 12 policy 改成 manual + 重签 → 与配置绑定不符
    r = fresh("t12")
    _rewrite_cache(r, CSV, lambda c: c.update(policy="manual", ttl_seconds=None, expires_at=None), resign=True)
    vfail(r, "NF-DSA-003", "invalid")

    # 13 ttl_seconds 改成 7200 + expires 同步 + 重签 → 与配置绑定不符
    r = fresh("t13")
    _rewrite_cache(r, CSV, lambda c: c.update(ttl_seconds=7200, expires_at="2026-12-20T05:00:00Z"), resign=True)
    vfail(r, "NF-DSA-003", "invalid")

    # 14 source_digest 重签成别的值 → 配置绑定断开 → stale config_changed
    r = fresh("t14")
    _rewrite_cache(r, CSV, lambda c: c.update(source_digest="0" * 64), resign=True)
    v = vfail(r, "NF-DSA-004", "stale")
    assert any(i["code"] == "config_changed" for i in v.result["issues"])
    assert ds.status_source(r, CSV, at=AT1)["state"] == "stale"
    _expect(lambda: ds.read_source(r, CSV, at=AT1), "NF-DSA-004")

    # 15 source_sha256 重签成别的值 → 源文件指纹不符 → stale source_changed
    r = fresh("t15")
    _rewrite_cache(r, CSV, lambda c: c.update(source_sha256="0" * 64), resign=True)
    v = vfail(r, "NF-DSA-004", "stale")
    assert any(i["code"] == "source_changed" and i["target"] == CSV for i in v.result["issues"])
    _expect(lambda: ds.read_source(r, CSV, at=AT1), "NF-DSA-004")

    # 16 connected=false 与 state 不一致（重签）
    r = fresh("t16")
    _rewrite_cache(r, CSV, lambda c: c.update(connected=False), resign=True)
    vfail(r, "NF-DSA-003", "invalid")

    # 17 state=not_refreshed/stale 不应持久化（重签）
    r = fresh("t17")
    _rewrite_cache(r, CSV, lambda c: c.update(state="stale"), resign=True)
    vfail(r, "NF-DSA-003", "invalid")

    # 18 BOM / CRLF 缓存
    r = fresh("t18")
    p = r / ds.CACHE_DIR / (CSV + ".json")
    p.write_bytes(BOM + p.read_bytes())
    vfail(r, "NF-DSA-003", "invalid")
    r = fresh("t18b")
    p = r / ds.CACHE_DIR / (CSV + ".json")
    p.write_bytes(p.read_bytes().replace(NL, b"\r\n"))
    vfail(r, "NF-DSA-003", "invalid")

    # 19 invalid_schema 仍带 rows（重签）→ 语义 invalid
    r = fresh("t19")

    def _fake_invalid(c):
        c.update(state="invalid_schema", connected=False, reason="schema_validation_failed: x",
                 issue_count=1, issues=[{"row": 1, "field": "priority", "code": "invalid_integer", "message": "x"}],
                 rows_seen=3)
    _rewrite_cache(r, CSV, _fake_invalid, resign=True)
    vfail(r, "NF-DSA-003", "invalid")

    # 20 缓存被删除 → 未刷新 stale（不是 invalid），read 004
    r = fresh("t20")
    (r / ds.CACHE_DIR / (CSV + ".json")).unlink()
    v = vfail(r, "NF-DSA-004", "stale")
    assert any(i["code"] == "not_refreshed" and i["target"] == CSV for i in v.result["issues"])
    _expect(lambda: ds.read_source(r, CSV, at=AT1), "NF-DSA-004")

    # 原始 base 未受影响，仍 current
    assert ds.verify_sources(base, at=AT1)["state"] == "current"


# ---------------------------------------------------------------- T11
def test_t11_source_changed_stale_detected_refresh_renews(tmp_path) -> None:
    root = _seed(tmp_path)
    _add_all(root)
    _refresh_all(root)
    ex = _examples()
    csvp = root / "source-data" / "release-plan.csv"
    jsonp = root / "source-data" / "release-plan.json"
    dbp = root / "source-data" / "release-plan.sqlite"
    csv_orig = csvp.read_bytes()
    json_orig = jsonp.read_bytes()
    db_orig = dbp.read_bytes()

    # CSV 追加一行 → stale source_changed；stale 期间 read 拒绝旧 rows
    csvp.write_bytes(csv_orig + "新增验收项,4,dave,false,4.5\n".encode("utf-8"))
    st = ds.status_source(root, CSV, at=AT30)
    _validate("nf-data-source-status.schema.json", st)
    assert st["state"] == "stale" and st["connected"] is False and st["needs_refresh"] is True
    assert st["reason"].startswith("source_changed:") and st["row_count"] == 3  # 仍是旧缓存元数据，但不返回 rows
    exc = _expect(lambda: ds.read_source(root, CSV, at=AT30), "NF-DSA-004")
    assert exc.result["state"] == "stale" and "rows" not in exc.result
    _validate("nf-data-source-status.schema.json", exc.result)
    vx = _expect(lambda: ds.verify_sources(root, at=AT30), "NF-DSA-004")
    assert vx.result["state"] == "stale"
    assert any(i["code"] == "source_changed" and i["target"] == CSV for i in vx.result["issues"])
    # 恢复原字节 → 指纹吻合，旧缓存重新 current（无写）
    csvp.write_bytes(csv_orig)
    assert ds.status_source(root, CSV, at=AT30)["state"] == "connected"
    assert ds.verify_sources(root, at=AT1)["state"] == "current"  # AT30 时 ttl 600 的 query 源已到期，故用 AT1 查全量
    # 再改 → refresh 更新 rows/rows_digest
    csvp.write_bytes(csv_orig + "新增验收项,4,dave,false,4.5\n".encode("utf-8"))
    rr = ds.refresh_source(root, CSV, at=AT30)
    assert rr["state"] == "connected" and rr["row_count"] == 4 and rr["rows_digest"] != ex["rows_digest"]
    rd = ds.read_source(root, CSV, at=AT30)
    assert rd["row_count"] == 4 and rd["rows"][-1]["title"] == "新增验收项" and rd["rows"][-1]["priority"] == 4
    assert rd["rows"][-1]["approved"] is False and rd["rows"][-1]["weight"] == 4.5
    # 恢复原文件 → 又 source_changed；refresh 回到 3 行且 digest 与 fixture 一致
    csvp.write_bytes(csv_orig)
    assert ds.status_source(root, CSV, at=AT30)["state"] == "stale"
    rr = ds.refresh_source(root, CSV, at=AT30)
    assert rr["state"] == "connected" and rr["row_count"] == 3 and rr["rows_digest"] == ex["rows_digest"]
    assert ds.read_source(root, CSV, at=AT30)["rows"] == ex["expected_rows"]

    # JSON 改一个值（字节变）→ stale；refresh 返回新值；恢复 + refresh 回原值
    changed = json_orig.replace(b'"weight": 1.5', b'"weight": 9.5')
    assert changed != json_orig
    jsonp.write_bytes(changed)
    assert ds.status_source(root, JSON_ID, at=AT1)["state"] == "stale"
    # on_open：read 自动重读新源 → 返回新值（不是 stale）
    rd = ds.read_source(root, JSON_ID, at=AT1)
    assert rd["rows"][0]["weight"] == 9.5 and rd["rows_digest"] != ex["rows_digest"]
    jsonp.write_bytes(json_orig)
    rd = ds.read_source(root, JSON_ID, at=AT1)
    assert rd["rows"][0]["weight"] == 1.5 and rd["rows_digest"] == ex["rows_digest"]

    # SQLite 文件原地 UPDATE（字节变）→ manual 也 stale；refresh 返回新值；恢复 + refresh 回原值
    assert ds.verify_sources(root, at=AT1)["state"] == "current"
    c = sqlite3.connect(str(dbp))
    c.execute("UPDATE plan SET weight = 9.5 WHERE priority = 1")
    c.commit()
    c.close()
    stq = ds.status_source(root, SQLITE_ID, at=AT1)
    assert stq["state"] == "stale" and stq["reason"].startswith("source_changed:")
    _expect(lambda: ds.read_source(root, SQLITE_ID, at=AT1), "NF-DSA-004")
    vq = _expect(lambda: ds.verify_sources(root, at=AT1), "NF-DSA-004")
    assert any(i["code"] == "source_changed" and i["target"] == SQLITE_ID for i in vq.result["issues"])
    rr = ds.refresh_source(root, SQLITE_ID, at=AT1)
    assert rr["state"] == "connected"
    rd = ds.read_source(root, SQLITE_ID, at=AT1)
    assert rd["rows"][0]["weight"] == 9.5 and rd["rows_digest"] != ex["rows_digest"]
    dbp.write_bytes(db_orig)
    assert ds.status_source(root, SQLITE_ID, at=AT1)["state"] == "stale"
    rr = ds.refresh_source(root, SQLITE_ID, at=AT1)
    assert rr["state"] == "connected" and rr["rows_digest"] == ex["rows_digest"]
    assert ds.read_source(root, SQLITE_ID, at=AT1)["rows"] == ex["expected_rows"]

    # 源删除 → disconnected + source_missing；read 005；原字节放回后指纹吻合 → connected（无需 refresh）
    csvp.unlink()
    stm = ds.status_source(root, CSV, at=AT1)
    assert stm["state"] == "disconnected" and stm["reason"].startswith("source_missing:") and stm["connected"] is False
    excm = _expect(lambda: ds.read_source(root, CSV, at=AT1), "NF-DSA-005")
    assert excm.result["state"] == "disconnected" and "rows" not in excm.result
    vxm = _expect(lambda: ds.verify_sources(root, at=AT1), "NF-DSA-004")
    assert any(i["code"] == "source_missing" and i["target"] == CSV for i in vxm.result["issues"])
    csvp.write_bytes(csv_orig)
    assert ds.status_source(root, CSV, at=AT1)["state"] == "connected"
    assert ds.read_source(root, CSV, at=AT1)["rows"] == ex["expected_rows"]


# ---------------------------------------------------------------- T12
def test_t12_verify_clean_stale_invalid_expect_digest_all_and_single(tmp_path) -> None:
    root = _seed(tmp_path)
    _add_all(root)
    # 未 refresh：全部 stale not_refreshed
    vx = _expect(lambda: ds.verify_sources(root, at=AT1), "NF-DSA-004")
    _validate("nf-data-source-verify.schema.json", vx.result)
    assert vx.result["state"] == "stale" and vx.result["verified"] is False
    assert vx.result["counts"]["stale"] == 4 and vx.result["counts"]["current"] == 0
    assert vx.result["issue_count"] == 4
    assert {(i["code"], i["target"]) for i in vx.result["issues"]} == {("not_refreshed", sid) for sid in ALL_IDS}
    for sid in ALL_IDS:
        assert ds.status_source(root, sid, at=AT1)["state"] == "not_refreshed"

    _refresh_all(root)
    before = _tree(root)
    vf = ds.verify_sources(root, at=AT1)
    _validate("nf-data-source-verify.schema.json", vf)
    assert vf["state"] == "current" and vf["verified"] is True and vf["scope"] == {"kind": "all", "target": None}
    assert vf["counts"] == {"configs": 4, "valid_configs": 4, "invalid_configs": 0, "caches": 4, "valid_caches": 4,
                            "current": 4, "stale": 0, "invalid": 0, "issues": 0}
    assert [s["id"] for s in vf["sources"]] == ALL_IDS
    assert all(s["state"] == "current" and s["connected"] is True and s["reason"] is None for s in vf["sources"])
    assert _tree(root) == before, "verify 只读"
    vf2 = ds.verify_sources(root, at=AT1)
    assert vf2["state_digest"] == vf["state_digest"] and vf2["result_digest"] == vf["result_digest"]
    good_digest = vf["state_digest"]

    # 单源 verify
    one = ds.verify_sources(root, CSV, at=AT1)
    _validate("nf-data-source-verify.schema.json", one)
    assert one["scope"] == {"kind": "source", "target": CSV} and one["state"] == "current"
    assert one["counts"]["configs"] == 1 and one["counts"]["current"] == 1 and len(one["sources"]) == 1
    assert one["state_digest"] != good_digest and one["verified"] is True
    _expect(lambda: ds.verify_sources(root, "ds_nope", at=AT1), "NF-DSA-002")
    _expect(lambda: ds.verify_sources(root, "bad id", at=AT1), "NF-DSA-001")
    _expect(lambda: ds.verify_sources(root, expect_digest="abc", at=AT1), "NF-DSA-001")

    # --expect-digest
    same = ds.verify_sources(root, expect_digest=good_digest, at=AT1)
    assert same["state"] == "current" and same["state_digest"] == good_digest
    exd = _expect(lambda: ds.verify_sources(root, expect_digest="0" * 64, at=AT1), "NF-DSA-004")
    _validate("nf-data-source-verify.schema.json", exd.result)
    assert exd.result["state"] == "stale" and exd.result["verified"] is False
    assert exd.result["state_digest"] == good_digest
    assert exd.result["issues"][-1]["code"] == "expect_digest_mismatch"
    assert exd.result["issues"][-1]["kind"] == "stale"

    # TTL 到期：csv(3600) 与 query(600) stale，json(on_open)+sqlite(manual) 仍 current
    vt = _expect(lambda: ds.verify_sources(root, at=AT3600), "NF-DSA-004")
    assert vt.result["state"] == "stale" and vt.result["counts"]["stale"] == 2 and vt.result["counts"]["current"] == 2
    assert {(i["code"], i["target"]) for i in vt.result["issues"]} == {("ttl_expired", CSV), ("ttl_expired", QUERY_ID)}
    v30 = ds.verify_sources(root, at="2026-12-20T03:05:00Z")  # query ttl 600 在 03:10 才过期
    assert v30["state"] == "current" and v30["state_digest"] == good_digest, "state_digest 不依赖时间"

    # 孤儿缓存 → invalid（全量）；单源仍 current；list 不崩
    orphan = root / ds.CACHE_DIR / "ds_orphan.json"
    orphan.write_bytes(b"{}\n")
    vbad = _expect(lambda: ds.verify_sources(root, at=AT1), "NF-DSA-003")
    _validate("nf-data-source-verify.schema.json", vbad.result)
    assert vbad.result["state"] == "invalid"
    assert any(i["code"] == "orphan_cache" and i["kind"] == "invalid" and i["target"] == "ds_orphan" for i in vbad.result["issues"])
    assert ds.verify_sources(root, CSV, at=AT1)["state"] == "current"
    orphan.unlink()

    # 坏配置 → invalid（全量）；单源仍 current；list invalid 不崩
    broken = root / ds.SOURCES_DIR / "ds_broken.json"
    broken.write_bytes(b"not json\n")
    vbad2 = _expect(lambda: ds.verify_sources(root, at=AT1), "NF-DSA-003")
    assert vbad2.result["state"] == "invalid"
    assert any(i["code"] == "invalid_config" and i["target"] == "ds_broken" for i in vbad2.result["issues"])
    assert vbad2.result["counts"]["invalid_configs"] == 1 and vbad2.result["counts"]["valid_configs"] == 4
    assert ds.verify_sources(root, CSV, at=AT1)["state"] == "current"
    ls = ds.list_sources(root)
    _validate("nf-data-source-list.schema.json", ls)
    assert ls["count"] == 4 and ls["invalid_count"] == 1
    assert ls["invalid"][0]["file"] == "data-sources/ds_broken.json" and ls["invalid"][0]["code"] == "NF-DSA-003"
    broken.unlink()
    assert ds.verify_sources(root, at=AT1)["state"] == "current"

    # 空 root：current，零计数，不创建目录
    empty = tmp_path / "empty_verify"
    ve = ds.verify_sources(empty, at=AT1)
    assert ve["state"] == "current" and ve["verified"] is True and ve["counts"]["configs"] == 0
    assert ve["sources"] == [] and ve["issues"] == [] and ve["scope"] == {"kind": "all", "target": None}
    assert not empty.exists()


# ---------------------------------------------------------------- T13
def test_t13_cli_subprocess_json_human_help_exit_codes_no_secret(tmp_path) -> None:
    root = _seed(tmp_path)
    ex = _examples()
    sentinel = "NF_SUBPROC_SENTINEL_2a9e41_token"
    env = {"NF_RELEASE_SOURCE_TOKEN": sentinel}
    h = run_cli("data-source", "--help")
    assert h.returncode == 0
    for sub in SUBCOMMANDS:
        assert sub in h.stdout
    top = run_cli("--help")
    assert top.returncode == 0 and "data-source" in top.stdout

    cfg = FX / "configs" / (CSV + ".json")
    # human add
    a = run_cli("data-source", "add", "--config", str(cfg), "--root", str(root), "--at", AT1, "--by", "alice")
    assert a.returncode == 0, a.stderr
    assert "data-source add: id=" + CSV in a.stdout and "config_digest=" in a.stdout and "policy=ttl" in a.stdout
    assert (root / ds.SOURCES_DIR / (CSV + ".json")).is_file()
    assert sentinel not in a.stdout + a.stderr

    # JSON add idempotent + schema
    a2 = run_cli("--json", "data-source", "add", "--config", str(cfg), "--root", str(root))
    ea2 = a2.envelope()
    _validate("nf-data-source-add.schema.json", ea2["result"])
    assert ea2["result"]["already"] is True

    # JSON human refresh/read/status/verify
    r = run_cli("--json", "data-source", "refresh", CSV, "--root", str(root), "--at", AT1, env=env)
    er = r.envelope()
    _validate("nf-data-source-refresh.schema.json", er["result"])
    assert er["result"]["state"] == "connected" and er["result"]["row_count"] == 3
    assert sentinel not in r.stdout + r.stderr
    rd = run_cli("--json", "data-source", "read", CSV, "--root", str(root), "--at", AT1, env=env)
    erd = rd.envelope()
    _validate("nf-data-source-read.schema.json", erd["result"])
    assert erd["result"]["rows"] == ex["expected_rows"] and erd["result"]["row_count"] == 3
    assert sentinel not in rd.stdout + rd.stderr

    hr = run_cli("data-source", "read", CSV, "--root", str(root), "--at", AT1, env=env)
    assert hr.returncode == 0 and "data-source read:" in hr.stdout and "星桥 3.0 发布" in hr.stdout and "row_count=3" in hr.stdout
    assert sentinel not in hr.stdout + hr.stderr
    hs = run_cli("data-source", "status", CSV, "--root", str(root), "--at", AT1, env=env)
    assert hs.returncode == 0 and "state=connected" in hs.stdout and "connected=true" in hs.stdout

    # human status stale（exit0）; JSON read stale（exit3, NF-DSA-004, result=status 无 rows）
    st = run_cli("--json", "data-source", "status", CSV, "--root", str(root), "--at", AT3601)
    est = st.envelope()
    _validate("nf-data-source-status.schema.json", est["result"])
    assert est["result"]["state"] == "stale" and est["result"]["reason"].startswith("ttl_expired:")
    hst = run_cli("data-source", "status", CSV, "--root", str(root), "--at", AT3601, env=env)
    assert hst.returncode == 0 and "state=stale" in hst.stdout and "ttl_expired" in hst.stdout
    stale = run_cli("--json", "data-source", "read", CSV, "--root", str(root), "--at", AT3601, env=env)
    es = stale.envelope()
    assert stale.returncode == 3 and es["error"]["code"] == "NF-DSA-004"
    assert es["result"]["state"] == "stale" and "rows" not in es["result"]
    _validate("nf-data-source-status.schema.json", es["result"])
    assert sentinel not in stale.stdout + stale.stderr

    # verify JSON current / expect-digest mismatch / single
    v = run_cli("--json", "data-source", "verify", "--root", str(root), "--at", AT1, env=env)
    ev = v.envelope()
    _validate("nf-data-source-verify.schema.json", ev["result"])
    assert ev["result"]["state"] == "current" and ev["result"]["verified"] is True
    good = ev["result"]["state_digest"]
    vm = run_cli("--json", "data-source", "verify", "--root", str(root), "--at", AT1, "--expect-digest", "0" * 64)
    evm = vm.envelope()
    assert vm.returncode == 3 and evm["error"]["code"] == "NF-DSA-004" and evm["result"]["state"] == "stale"
    assert evm["result"]["issues"][-1]["code"] == "expect_digest_mismatch"
    vs = run_cli("--json", "data-source", "verify", CSV, "--root", str(root), "--at", AT1, "--expect-digest", good)
    assert vs.envelope()["error"]["code"] == "NF-DSA-004", "全量 state_digest 不适用于单源 scope"
    hv = run_cli("data-source", "verify", "--root", str(root), "--at", AT1)
    assert hv.returncode == 0 and "data-source verify: state=current" in hv.stdout

    # 非法 inline secret → exit2 + NF-DSA-001；missing → exit3 + NF-DSA-002
    badcfg = _draft(CSV)
    badcfg.pop("config_digest", None)
    badcfg["token"] = "inline-subprocess-secret"
    bp = tmp_path / "sub_bad.json"
    _write_json(bp, badcfg)
    bi = run_cli("--json", "data-source", "add", "--config", str(bp), "--root", str(root))
    ebi = bi.envelope()
    assert bi.returncode == 2 and ebi["error"]["code"] == "NF-DSA-001"
    assert "inline-subprocess-secret" not in bi.stdout + bi.stderr
    miss = run_cli("--json", "data-source", "show", "ds_nope", "--root", str(root))
    em = miss.envelope()
    assert miss.returncode == 3 and em["error"]["code"] == "NF-DSA-002"

    # 断连提示：删源 → refresh exit0 connected=false + reason；read exit3 NF-DSA-005 result 无 rows；恢复后 connected
    csvp = root / "source-data" / "release-plan.csv"
    orig = csvp.read_bytes()
    csvp.unlink()
    dr = run_cli("--json", "data-source", "refresh", CSV, "--root", str(root), "--at", AT1)
    edr = dr.envelope()
    assert dr.returncode == 0 and edr["result"]["state"] == "disconnected" and edr["result"]["connected"] is False
    assert edr["result"]["reason"].startswith("source_missing:")
    dhr = run_cli("data-source", "refresh", CSV, "--root", str(root), "--at", AT1)
    assert dhr.returncode == 0 and "state=disconnected" in dhr.stdout and "reason: source_missing:" in dhr.stdout
    drd = run_cli("--json", "data-source", "read", CSV, "--root", str(root), "--at", AT1)
    edrd = drd.envelope()
    assert drd.returncode == 3 and edrd["error"]["code"] == "NF-DSA-005" and "rows" not in edrd["result"]
    assert edrd["result"]["state"] == "disconnected" and edrd["result"]["reason"].startswith("source_missing:")
    csvp.write_bytes(orig)
    okr = run_cli("--json", "data-source", "refresh", CSV, "--root", str(root), "--at", AT1)
    assert okr.envelope()["result"]["state"] == "connected"

    # 篡改缓存 → verify exit3 NF-DSA-003 result state invalid；文件不被修复
    cp = root / ds.CACHE_DIR / (CSV + ".json")
    before = cp.read_bytes()
    _rewrite_cache(root, CSV, lambda c: c["rows"][0].update(priority=99), resign=False)
    tampered = cp.read_bytes()
    tv = run_cli("--json", "data-source", "verify", "--root", str(root), "--at", AT1)
    etv = tv.envelope()
    assert tv.returncode == 3 and etv["error"]["code"] == "NF-DSA-003" and etv["result"]["state"] == "invalid"
    assert cp.read_bytes() == tampered and tampered != before
    _validate("nf-data-source-verify.schema.json", etv["result"])
    # human 错误输出也带错误码（stderr）
    ht = run_cli("data-source", "status", CSV, "--root", str(root), "--at", AT1)
    assert ht.returncode == 3 and "NF-DSA-003" in ht.stderr

    # remove CLI
    rr = run_cli("--json", "data-source", "remove", CSV, "--root", str(root))
    assert rr.envelope()["result"]["removed_config"] is True
    assert not (root / ds.SOURCES_DIR / (CSV + ".json")).exists()


# ---------------------------------------------------------------- T14
def test_t14_performance_regression_hygiene_scope(tmp_path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _seed(tmp_path)
    _add_all(root)
    t0 = time.perf_counter()
    for _ in range(20):
        rr = ds.refresh_source(root, CSV, at=AT1)
        rd = ds.read_source(root, CSV, at=AT1)
        assert rr["state"] == "connected" and rd["row_count"] == 3
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_84_e2e.elapsed.max", budget_ms=8000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    for _ in range(10):
        assert ds.status_source(root, CSV, at=AT1)["state"] == "connected"
        assert ds.list_sources(root)["count"] == 4
    perf_results.append(perf_gate.check_samples("v7_84_e2e.elapsed_t0.max", budget_ms=8000.0, metric="max", samples_ms=[(time.perf_counter() - t0) * 1000.0], environment=_perf_env))
    _refresh_all(root)
    t0 = time.perf_counter()
    for _ in range(5):
        assert ds.verify_sources(root, at=AT1)["state"] == "current"
    perf_results.append(perf_gate.check_samples("v7_84_e2e.elapsed_t0.max_2", budget_ms=8000.0, metric="max", samples_ms=[(time.perf_counter() - t0) * 1000.0], environment=_perf_env))

    # 旧命令回归：同名 parser 仍可用；V7-83 style-pack list 空 root 仍 exit0
    top = _run_inproc(["--help"])
    for cmd in ("style-pack", "extension-source", "schema-gen", "data-source", "evidence-snapshot", "adapter-matrix"):
        assert cmd in top.stdout, cmd
    old = _run_inproc(["--json", "style-pack", "list", "--root", str(tmp_path / "empty_style")])
    eold = old.envelope()
    assert eold["exit"] == 0 and eold["result"]["count"] == 0
    unclaimed = tmp_path / "empty_ext"
    old2 = _run_inproc(["--json", "extension-source", "list", "--root", str(unclaimed)])
    assert old2.returncode == 0 and old2.envelope()["exit"] == 0

    # text hygiene：新写/修改的文本文件 UTF-8 无 BOM + LF（未经事后转换）
    text_files = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, PLAN_DOC, CODES_FILE,
                  FX / "examples.json", FX / "sources" / "release-plan.csv", FX / "sources" / "release-plan.json"]
    text_files += [SCHEMA_ROOT / name for name in SCHEMA_FILES]
    text_files += sorted((FX / "configs").glob("*.json"))
    for p in text_files:
        raw = p.read_bytes()
        assert not raw.startswith(BOM), "%s 带 BOM" % p
        assert b"\r" not in raw, "%s 含 CR/CRLF" % p
        assert raw.endswith(NL), "%s 缺尾 LF" % p
        raw.decode("utf-8")
    # 新文本全部可被 text_hygiene 口径接受（app/cli、app/tests、app/fixtures）
    for base_dir in (CLI_DIR, REPO / "app" / "tests", FIXTURES):
        for p in base_dir.rglob("*"):
            if not p.is_file():
                continue
            if "__pycache__" in p.parts or ".pytest_cache" in p.parts:
                continue
            if p.name in (MODULE.name, CMD_MODULE.name, TEST_FILE.name) or FX in p.parents:
                if p.suffix.lower() in {".py", ".json", ".md", ".txt", ".yaml", ".yml", ".toml", ".ini", ".cfg"}:
                    raw = p.read_bytes()
                    assert not raw.startswith(BOM) and b"\r" not in raw, str(p)

    # fixture 目录只含任务文件，无临时/垃圾文件
    got = sorted(p.relative_to(FX).as_posix() for p in FX.rglob("*") if p.is_file())
    expected = sorted(["examples.json"] + ["sources/release-plan.csv", "sources/release-plan.json", "sources/release-plan.sqlite"]
                      + ["configs/" + sid + ".json" for sid in ALL_IDS])
    assert got == expected, got
    assert list(FX.rglob(".nf-data-source-tmp-*")) == []
    assert list(root.rglob(".nf-data-source-tmp-*")) == []
    assert not (REPO / "undefined").exists() and not (REPO / "temp").exists()
    perf_gate.enforce(perf_results)

