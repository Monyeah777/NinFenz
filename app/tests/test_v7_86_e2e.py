"""V7-86 插件调试台 CLI（nf-plugin-debug-trace/1）e2e（14 道）。

覆盖 S1-S5：14 份 closed schema + NF-PDBG-001..007；fixtures capture.json 草稿（含嵌套/字符串内敏感
测试值）脱敏捕获 → trace/index canonical JSON+LF 与摘要 pin；show/timeline 逐 seq 可见 capability/
脱敏入参/输出或错误/耗时，非敏感值仍可见，敏感值绝不出现在 trace/show/timeline/export/replay/human；
export JSON/JSONL 脱敏带 marker/count/export_digest 且 verify --export 独立校验 + 篡改矩阵；
replay 仅已注册只读纯函数 handler 在隔离 scratch 同入参执行、确定性 replay_digest、产品文件字节
before/after 相同（排除 plugin-debug）、写/未知/含 *** 入参拒绝零写、error 事件可重放；
trace/index 篡改与重签 stale、replay record 篡改（含重签 output）与 handler 复算；verify scopes /
空 root / 只读；CLI 子进程 JSON/human/help/退出码/无 --reveal/无全局环境改动；性能/回归/hygiene。
全程 isolated tmp_path，无 sleep/重试/网络，总时长 < 3 分钟。
"""
from __future__ import annotations

import ast
import contextlib
import copy
import io
import json
import os
import re
import shutil
import site
import subprocess
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import plugin_debug as pdbg  # noqa: E402
from nf_app.canonical import loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "plugin_debug"
SCHEMA_ROOT = SCHEMA_DIR / "plugin_debug"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-86_PLUGIN_DEBUG_CONSOLE_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "plugin_debug.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "plugin_debug_cmd.py"
TEST_FILE = Path(__file__).resolve()
CODES_FILE = SCHEMA_DIR / "error_codes.json"
SID = "pdbg_v786_demo"
P2 = "pdbg_v786_second"
NL = bytes([10])
BOM = bytes([0xEF, 0xBB, 0xBF])
DRAFT = "https://json-schema.org/draft/2020-12/schema"
SCHEMA_FILES = [
    "nf-plugin-debug-capabilities.schema.json",
    "nf-plugin-debug-event-view.schema.json",
    "nf-plugin-debug-export-line.schema.json",
    "nf-plugin-debug-export-log.schema.json",
    "nf-plugin-debug-export.schema.json",
    "nf-plugin-debug-index.schema.json",
    "nf-plugin-debug-record.schema.json",
    "nf-plugin-debug-replay-record.schema.json",
    "nf-plugin-debug-replay.schema.json",
    "nf-plugin-debug-sessions.schema.json",
    "nf-plugin-debug-timeline.schema.json",
    "nf-plugin-debug-trace.schema.json",
    "nf-plugin-debug-verify.schema.json",
    "nf-plugin-debug-view.schema.json",
]
SUBCOMMANDS = ["record", "capture", "timeline", "show", "export", "replay", "sessions", "verify", "capabilities"]
ERROR_CODES = {"NF-PDBG-001": 2, "NF-PDBG-002": 3, "NF-PDBG-003": 3, "NF-PDBG-004": 3,
               "NF-PDBG-005": 3, "NF-PDBG-006": 1, "NF-PDBG-007": 3}
EXPECTED_TESTS = [
    "test_t01_schemas_errorcodes_cli_docs_pure_python_exactly_14",
    "test_t02_fixtures_lf_capture_pins_events_and_visible_redacted",
    "test_t03_record_multi_events_append_and_validation_zero_write",
    "test_t04_default_redaction_nested_error_patterns_idempotent_no_reveal",
    "test_t05_export_json_jsonl_redacted_marker_digest_and_verify",
    "test_t06_export_tamper_matrix_fail_closed",
    "test_t07_replay_registered_readonly_deterministic_result_and_product_unchanged",
    "test_t08_replay_write_unknown_redacted_refused_zero_write_error_event_replay",
    "test_t09_tamper_trace_fields_canonical_seq_digest_fail_closed",
    "test_t10_stale_resigned_trace_index_missing_unregistered_index_tamper",
    "test_t11_tamper_replay_record_and_reexecution_check",
    "test_t12_verify_scope_mixed_counts_empty_root_readonly",
    "test_t13_cli_subprocess_json_human_help_exit_codes_no_global_env",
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
        else:
            assert env["error"] is None, env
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
    env = _run_inproc(["--json", "plugin-debug", *args]).envelope()
    assert env["exit"] == 0 and env["ok"] is True and env["error"] is None, env
    return env["result"]


def _err(code: str, *args: str) -> dict:
    env = _run_inproc(["--json", "plugin-debug", *args]).envelope()
    assert env["ok"] is False and env["exit"] == ERROR_CODES[code] and env["error"]["code"] == code, (
        args, env.get("error"), env.get("exit"))
    return env


def _snap(root: Path) -> dict:
    root = Path(root)
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _product_snap(root: Path) -> dict:
    return {k: v for k, v in _snap(root).items() if k != "plugin-debug" and not k.startswith("plugin-debug/")}


def _pins() -> dict:
    return json.loads((FX / "examples.json").read_bytes())


def _payload() -> dict:
    return json.loads((FX / "capture.json").read_bytes())


def _canon(v) -> bytes:
    return pdbg._json_bytes(v) + NL


def _trace_path(root: Path, sid: str = SID) -> Path:
    return Path(root) / "plugin-debug" / "traces" / (sid + ".json")


def _read_trace(root: Path, sid: str = SID) -> dict:
    return json.loads(_trace_path(root, sid).read_bytes())


def _write_trace(root: Path, doc: dict, sid: str | None = None) -> None:
    _trace_path(root, sid or doc["id"]).write_bytes(_canon(doc))


def _resign(doc: dict) -> dict:
    doc.pop("trace_digest", None)
    doc["trace_digest"] = pdbg._digest(doc)
    return doc


def _assert_no_secrets(text: str, pins: dict) -> None:
    for s in pins["redaction"]["forbidden"]:
        assert s not in text, "敏感测试值泄漏: %s" % s


def _assert_no_secrets_bytes(raw: bytes, pins: dict) -> None:
    for s in pins["redaction"]["forbidden"]:
        assert s.encode("utf-8") not in raw, "敏感测试值泄漏: %s" % s


def _capture_fixture(root: Path) -> dict:
    return pdbg.capture_session(root, _payload())


def _add_record(root: Path, **kw) -> dict:
    kw.setdefault("session_id", SID)
    kw.setdefault("capability", "text.stats")
    kw.setdefault("status", "ok")
    kw.setdefault("input_value", {"text": "abc"})
    if kw.get("status") == "error":
        kw.setdefault("output_value", pdbg._UNSET)
    else:
        kw.setdefault("output_value", {"chars": 3})
    kw.setdefault("duration_ms", 1)
    kw.setdefault("at", "2026-12-19T11:00:00Z")
    return pdbg.record_event(root, **kw)


# ---------------------------------------------------------------- T01
def test_t01_schemas_errorcodes_cli_docs_pure_python_exactly_14() -> None:
    files = sorted(p.name for p in SCHEMA_ROOT.glob("*.json"))
    assert files == sorted(SCHEMA_FILES), files
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*")) == sorted(SCHEMA_FILES)
    for name in SCHEMA_FILES:
        raw = (SCHEMA_ROOT / name).read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), name
        obj = loads_strict(raw)
        assert obj.get("$schema") == DRAFT, name
        assert obj.get("additionalProperties") is False, name
        Draft202012Validator.check_schema(obj)

        def _closed(node, path="/"):
            if isinstance(node, dict):
                if node.get("type") == "object" and "properties" in node:
                    assert "additionalProperties" in node, (name, path)
                for k, val in node.items():
                    _closed(val, path + "/" + str(k))
            elif isinstance(node, list):
                for i, val in enumerate(node):
                    _closed(val, path + "/" + str(i))

        _closed(obj)

    hex64 = "0" * 64
    ev_ok = {"id": "evt_0001", "seq": 1, "capability": "text.stats", "status": "ok", "input": {},
             "input_digest": pdbg._digest({}), "output": {"chars": 0}, "duration_ms": 1, "at": "2026-12-19T10:00:00Z"}
    ev_err = {"id": "evt_0002", "seq": 2, "capability": "text.stats", "status": "error", "input": {"text": 42},
              "input_digest": pdbg._digest({"text": 42}), "error": "bad", "duration_ms": 1}
    _validate("nf-plugin-debug-event-view.schema.json", ev_ok)
    _validate("nf-plugin-debug-event-view.schema.json", ev_err)
    _invalid("nf-plugin-debug-event-view.schema.json", {k: v for k, v in ev_ok.items() if k != "output"})
    _invalid("nf-plugin-debug-event-view.schema.json", dict(ev_err, output={}))
    _invalid("nf-plugin-debug-event-view.schema.json", dict(ev_ok, extra=1))
    _invalid("nf-plugin-debug-event-view.schema.json", dict(ev_ok, status="weird"))
    _invalid("nf-plugin-debug-event-view.schema.json", dict(ev_ok, duration_ms=-1))
    _invalid("nf-plugin-debug-event-view.schema.json", dict(ev_ok, seq=0))
    _invalid("nf-plugin-debug-event-view.schema.json", dict(ev_ok, id="bad"))
    _invalid("nf-plugin-debug-trace.schema.json", {"schema": "nf-plugin-debug-trace/1", "id": "bad"})
    _invalid("nf-plugin-debug-view.schema.json", {"schema": "nf-plugin-debug-view/1"})
    _invalid("nf-plugin-debug-timeline.schema.json", {"schema": "nf-plugin-debug-timeline/1"})
    _invalid("nf-plugin-debug-verify.schema.json", {"schema": "nf-plugin-debug-verify/1", "state": "weird"})
    _invalid("nf-plugin-debug-replay.schema.json", {"schema": "nf-plugin-debug-replay/1", "status": "ok"})
    _invalid("nf-plugin-debug-export.schema.json", {"schema": "nf-plugin-debug-export/1", "format": "xml"})
    _invalid("nf-plugin-debug-export-line.schema.json", {"record_type": "event", "event": ev_ok, "marker": "x"})
    _invalid("nf-plugin-debug-export-line.schema.json", {"record_type": "footer", "count": 1})
    _invalid("nf-plugin-debug-sessions.schema.json", {"schema": "nf-plugin-debug-sessions/1", "sessions": [{"id": "x"}]})

    codes = {row["code"]: row for row in loads_strict(CODES_FILE.read_bytes())["codes"]}
    for code, exit_code in ERROR_CODES.items():
        assert code in codes, code
        row = codes[code]
        assert row["exit"] == exit_code and row["severity"] == "error" and row["message"] and row["fix"], code

    hp = _run_inproc(["plugin-debug", "--help"])
    assert hp.returncode == 0, hp.stderr
    for sub in SUBCOMMANDS:
        assert sub in hp.stdout, sub
    top = _run_inproc(["--help"])
    assert top.returncode == 0 and all(k in top.stdout for k in ("plugin-debug", "data-source", "style-pack", "domain-scaffold"))

    for p, marker in ((CLI_DOC, "## 148."), (PLAN_DOC, "## 10.")):
        raw = p.read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), p.name
        assert marker in raw.decode("utf-8"), (p.name, marker)
    dtext = CLI_DOC.read_text(encoding="utf-8")
    for token in ("nf plugin-debug", "nf-plugin-debug-trace/1", "nf-plugin-debug-view/1", "nf-plugin-debug-export-line/1",
                  "nf-plugin-debug-replay/1", "nf-plugin-debug-verify/1", "NF-PDBG-001", "NF-PDBG-007",
                  "test_v7_86_e2e.py"):
        assert token in dtext, token
    ptext = PLAN_DOC.read_text(encoding="utf-8")
    for token in ("V7-86", "test_v7_86_e2e.py", "NF-PDBG-007", "14 道", "task-154"):
        assert token in ptext, token

    allowed = {"__future__", "datetime", "hashlib", "json", "os", "re", "shutil", "sys", "tempfile", "time",
               "pathlib", "typing", "canonical", "errors"}
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                mods.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    assert mods <= allowed, (mods - allowed)
    src = MODULE.read_text(encoding="utf-8")
    for bad in ("import socket", "import urllib", "import requests", "http.client", "ftplib", "import subprocess"):
        assert bad not in src, bad
    ctree = ast.parse(CMD_MODULE.read_text(encoding="utf-8"))
    cmods = set()
    for node in ast.walk(ctree):
        if isinstance(node, ast.Import):
            for a in node.names:
                cmods.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            cmods.add(node.module.split(".")[0])
    assert cmods <= {"__future__", "json", "pathlib", "plugin_debug", "errors", "common", "sys"}, cmods
    assert hex64  # noqa: B018

    names = re.findall(r"^def (test_[a-z0-9_]+)\(", TEST_FILE.read_text(encoding="utf-8"), flags=re.M)
    assert names == EXPECTED_TESTS, names
    assert len(names) == 14


# ---------------------------------------------------------------- T02
def test_t02_fixtures_lf_capture_pins_events_and_visible_redacted(tmp_path: Path) -> None:
    fixture_files = sorted(p.relative_to(FX).as_posix() for p in FX.rglob("*") if p.is_file())
    assert fixture_files == ["capture.json", "examples.json"], fixture_files
    for p in sorted(FX.rglob("*")):
        if not p.is_file():
            continue
        raw = p.read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), p
        raw.decode("utf-8")
    pins = _pins()
    payload = _payload()
    assert pins["schema"] == "nf-plugin-debug-examples/1"
    cap_raw = (FX / "capture.json").read_bytes()
    assert pins["capture"] == {"file": "capture.json", "sha256": sha256_hex(cap_raw), "bytes": len(cap_raw)}
    assert pins["session"]["id"] == SID and pins["session"]["event_count"] == 6
    assert pins["session"]["ok_count"] == 4 and pins["session"]["error_count"] == 2
    assert pins["session"]["total_duration_ms"] == 62
    assert payload["id"] == SID and len(payload["events"]) == 6
    assert {e["capability"] for e in payload["events"]} == {
        "text.stats", "debug.echo", "json.canonicalize", "collection.filter", "data-source.read"}
    assert {e["status"] for e in payload["events"]} == {"ok", "error"}
    assert sorted({e["duration_ms"] for e in payload["events"]}) == [3, 4, 5, 7, 12, 31]
    assert pins["handlers"] == {n: pdbg._handler_digest(n) for n in sorted(pdbg.HANDLERS)}

    root = tmp_path / "root"
    root.mkdir()
    rec = _ok("capture", str(FX / "capture.json"), "--root", str(root))
    _validate("nf-plugin-debug-record.schema.json", rec)
    assert rec["action"] == "capture" and rec["session_id"] == SID and rec["written"] is True
    assert rec["trace_digest"] == pins["trace"]["trace_digest"]
    trace_raw = _trace_path(root).read_bytes()
    assert trace_raw == _canon(_read_trace(root))
    assert len(trace_raw) == pins["trace"]["bytes"] and sha256_hex(trace_raw) == pins["trace"]["sha256"]
    doc = _read_trace(root)
    _validate("nf-plugin-debug-trace.schema.json", doc)
    assert doc["plugin"] == payload["plugin"] and doc["created_at"] == payload["created_at"]
    assert doc["created_by"] == payload["created_by"] and doc["redaction"] == pdbg.REDACTION_POLICY
    assert doc["trace_digest"] == pdbg._digest({k: v for k, v in doc.items() if k != "trace_digest"})
    idx = json.loads((root / "plugin-debug" / "index.json").read_bytes())
    _validate("nf-plugin-debug-index.schema.json", idx)
    assert idx["index_digest"] == pdbg._digest({k: v for k, v in idx.items() if k != "index_digest"})
    assert idx["sessions"][0]["trace_digest"] == doc["trace_digest"]

    show = _ok("show", SID, "--root", str(root))
    _validate("nf-plugin-debug-view.schema.json", show)
    assert show["trace_id"] == SID and show["trace_digest"] == doc["trace_digest"]
    assert show["count"] == 6 and show["ok_count"] == 4 and show["error_count"] == 2 and show["total_duration_ms"] == 62
    assert show["redacted"] is True and show["redaction"] == pdbg.REDACTION_POLICY
    for i, pe in enumerate(pins["events"]):
        ev = show["events"][i]
        assert [ev[k] for k in ("id", "seq", "capability", "status", "duration_ms", "input_digest")] == [
            pe[k] for k in ("id", "seq", "capability", "status", "duration_ms", "input_digest")]
        _validate("nf-plugin-debug-event-view.schema.json", ev)
    assert show["result_digest"] == pdbg._digest({k: v for k, v in show.items() if k != "result_digest"})

    tl = _ok("timeline", SID, "--root", str(root))
    _validate("nf-plugin-debug-timeline.schema.json", tl)
    assert [e["seq"] for e in tl["entries"]] == [1, 2, 3, 4, 5, 6]
    assert [e["capability"] for e in tl["entries"]] == [e["capability"] for e in show["events"]]
    assert [e["duration_ms"] for e in tl["entries"]] == [12, 7, 5, 4, 31, 3]
    assert tl["total_duration_ms"] == 62 and tl["trace_digest"] == show["trace_digest"]

    show_text = pdbg._json_bytes(show).decode("utf-8")
    tl_text = pdbg._json_bytes(tl).decode("utf-8")
    _assert_no_secrets(show_text, pins)
    _assert_no_secrets(tl_text, pins)
    _assert_no_secrets_bytes(trace_raw, pins)
    _assert_no_secrets_bytes((root / "plugin-debug" / "index.json").read_bytes(), pins)
    for vis in pins["redaction"]["visible"]:
        assert vis in show_text, vis
    for vis in ("星桥 plugin debug", "safe-visible", "trace-visible-42", "visible-output-42", "zh-CN", "handle=svc-visible"):
        assert vis in tl_text, vis

    hs = _run_inproc(["plugin-debug", "show", SID, "--root", str(root)])
    assert hs.returncode == 0, hs.stderr
    _assert_no_secrets(hs.stdout, pins)
    assert "***" in hs.stdout and "capability=text.stats" in hs.stdout and "status=ok" in hs.stdout
    assert "status=error" in hs.stdout and "duration_ms=31" in hs.stdout and "error=" in hs.stdout
    ht = _run_inproc(["plugin-debug", "timeline", SID, "--root", str(root)])
    assert ht.returncode == 0, ht.stderr
    _assert_no_secrets(ht.stdout, pins)
    for tok in ("capability=text.stats", "capability=debug.echo", "capability=collection.filter",
                "duration_ms=12", "duration_ms=31", "input_digest=", "***"):
        assert tok in ht.stdout, tok

    ev2 = show["events"][1]
    assert ev2["input"]["Token"] == "***" and ev2["input"]["authorization"] == "***"
    assert ev2["input"]["credential"] == "***" and ev2["input"]["cookie"] == "***"
    assert ev2["input"]["headers"] == {"X-Api-Key": "***", "X-Trace-Id": "trace-visible-42"}
    assert ev2["input"]["value"]["nested"]["Password"] == "***"
    assert ev2["input"]["value"]["nested"]["items"][0]["api_key"] == "***"
    assert ev2["input"]["value"]["nested"]["items"][1]["note"] == "safe-visible"
    assert ev2["input"]["value"]["title"] == "导出"
    assert "password=***" in ev2["input"]["hint"] and "token=***" in ev2["input"]["hint"]
    assert ev2["output"]["debug_token"] == "***" and ev2["output"]["nested_output"][0]["cookie"] == "***"
    assert ev2["output"]["safe"] == "visible-output-42"
    ev5 = show["events"][4]
    assert ev5["status"] == "error" and "output" not in ev5
    assert ev5["input"]["api_key"] == "***" and ev5["input"]["cookie"] == "***"
    assert ev5["input"]["headers"]["Authorization"] == "Bearer ***" or ev5["input"]["headers"]["Authorization"] == "***"
    assert ev5["input"]["source"] == "ds_orders" and ev5["input"]["query"] == {"where": "status='paid'", "limit": 5}
    for tok in ("connect failed", "Bearer ***", "api_key=***", "password=***", "token=***",
                "https://svc:***@db.internal/x", "handle=svc-visible"):
        assert tok in ev5["error"], tok
    assert "sk-***" not in ev5["error"] or "***" in ev5["error"]
    ev6 = show["events"][5]
    assert ev6["status"] == "error" and ev6["error"] == "text.stats: input.text must be a string"
    assert ev6["input"] == {"text": 42}


# ---------------------------------------------------------------- T03
def test_t03_record_multi_events_append_and_validation_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "keep.txt").write_bytes(b"product data\n")
    r1 = _ok("record", "--plugin", "com.nf.demo", "--plugin-version", "1.0.0", "--capability", "text.stats",
             "--input", '{"text":"hello world"}', "--output", '{"chars":11}', "--duration-ms", "12",
             "--session", "pdbg_manual", "--at", "2026-12-20T01:00:00Z", "--created-at", "2026-12-20T01:00:00Z",
             "--by", "agent:debug", "--root", str(root))
    _validate("nf-plugin-debug-record.schema.json", r1)
    assert r1["action"] == "record" and r1["session_id"] == "pdbg_manual" and r1["written"] is True
    assert r1["event_count"] == 1 and r1["ok_count"] == 1 and r1["error_count"] == 0
    assert r1["event"]["id"] == "evt_0001" and r1["event"]["seq"] == 1 and r1["event"]["input_digest"] == pdbg._digest({"text": "hello world"})
    doc = _read_trace(root, "pdbg_manual")
    _validate("nf-plugin-debug-trace.schema.json", doc)
    assert doc["created_by"] == "agent:debug" and doc["created_at"] == "2026-12-20T01:00:00Z"
    assert doc["plugin"] == {"id": "com.nf.demo", "version": "1.0.0"}

    r2 = _ok("record", "--session", "pdbg_manual", "--capability", "data-source.read", "--status", "error",
             "--input", '{"source":"ds_orders","api_key":"RAW_RECORD_SECRET_1"}',
             "--error", "connection timeout: token=RAW_RECORD_SECRET_2", "--duration-ms", "31",
             "--at", "2026-12-20T01:00:01Z", "--root", str(root))
    _validate("nf-plugin-debug-record.schema.json", r2)
    assert r2["action"] == "append" and r2["event_count"] == 2 and r2["ok_count"] == 1 and r2["error_count"] == 1
    assert r2["event"]["id"] == "evt_0002" and r2["event"]["seq"] == 2
    assert r2["event"]["error"] == "connection timeout: token=***" and r2["event"]["input"]["api_key"] == "***"
    assert "RAW_RECORD_SECRET" not in pdbg._json_bytes(r2).decode("utf-8")
    assert "RAW_RECORD_SECRET" not in _trace_path(root, "pdbg_manual").read_text(encoding="utf-8")

    inp_file = tmp_path / "in.json"
    inp_file.write_bytes(b'{"text":"abc def ghi","flag":true}\n')
    r3 = _ok("record", "--session", "pdbg_manual", "--capability", "text.stats", "--input", "@" + str(inp_file),
             "--output", '{"chars":11}', "--duration-ms", "3", "--at", "2026-12-20T01:00:02Z",
             "--event-id", "evt_custom", "--root", str(root))
    assert r3["action"] == "append" and r3["event_count"] == 3 and r3["ok_count"] == 2 and r3["error_count"] == 1
    assert r3["event"]["id"] == "evt_custom" and r3["event"]["seq"] == 3 and r3["event"]["input"]["flag"] is True

    show = _ok("show", "pdbg_manual", "--root", str(root))
    _validate("nf-plugin-debug-view.schema.json", show)
    assert show["count"] == 3 and show["ok_count"] == 2 and show["error_count"] == 1 and show["total_duration_ms"] == 46
    assert [e["id"] for e in show["events"]] == ["evt_0001", "evt_0002", "evt_custom"]
    assert [e["capability"] for e in show["events"]] == ["text.stats", "data-source.read", "text.stats"]
    assert show["events"][0]["input"]["text"] == "hello world" and show["events"][0]["output"] == {"chars": 11}
    assert show["events"][1]["status"] == "error" and show["events"][1]["error"] == "connection timeout: token=***"
    assert show["events"][2]["input"]["text"] == "abc def ghi"
    tl = _ok("timeline", "--session", "pdbg_manual", "--root", str(root))
    _validate("nf-plugin-debug-timeline.schema.json", tl)
    assert [e["seq"] for e in tl["entries"]] == [1, 2, 3]
    ss = _ok("sessions", "--root", str(root))
    _validate("nf-plugin-debug-sessions.schema.json", ss)
    assert ss["count"] == 1 and ss["current_count"] == 1 and ss["index_present"] is True
    assert ss["sessions"][0]["id"] == "pdbg_manual" and ss["sessions"][0]["event_count"] == 3
    assert ss["sessions"][0]["plugin"] == {"id": "com.nf.demo", "version": "1.0.0"}
    assert ss["sessions"][0]["trace_digest"] == r3["trace_digest"]

    exist_payload = _payload()
    exist_payload["id"] = "pdbg_manual"
    exist_file = tmp_path / "existing-session.json"
    exist_file.write_bytes(_canon(exist_payload))
    before = _snap(root)
    base = ["--root", str(root)]
    cases = [
        ("NF-PDBG-001", ["record", "--plugin", "com.nf.x", "--plugin-version", "1.0.0", "--capability", "text.stats",
                         "--session", "pdbg_bad1", *base]),
        ("NF-PDBG-001", ["record", "--plugin", "com.nf.x", "--plugin-version", "1.0.0", "--capability", "text.stats",
                         "--status", "error", "--error", "boom", "--output", "1", "--session", "pdbg_bad2", *base]),
        ("NF-PDBG-001", ["record", "--plugin", "com.nf.x", "--plugin-version", "1.0.0", "--capability", "text.stats",
                         "--status", "error", "--session", "pdbg_bad3", *base]),
        ("NF-PDBG-001", ["record", "--plugin", "com.nf.x", "--plugin-version", "1.0.0", "--capability", "text.stats",
                         "--output", "1", "--duration-ms", "-1", "--session", "pdbg_bad4", *base]),
        ("NF-PDBG-001", ["record", "--plugin", "com.nf.x", "--plugin-version", "bad", "--capability", "text.stats",
                         "--output", "1", "--session", "pdbg_bad5", *base]),
        ("NF-PDBG-001", ["record", "--plugin", "com.nf.x", "--plugin-version", "1.0.0", "--capability", "text.stats",
                         "--output", "1", "--session", "bad_session", *base]),
        ("NF-PDBG-001", ["record", "--plugin", "com.nf.x", "--plugin-version", "1.0.0", "--capability", "text.stats",
                         "--input", "{bad", "--output", "1", "--session", "pdbg_bad7", *base]),
        ("NF-PDBG-001", ["record", "--capability", "text.stats", "--output", "1", "--session", "pdbg_bad8", *base]),
        ("NF-PDBG-007", ["record", "--session", "pdbg_manual", "--capability", "text.stats", "--event-id", "evt_0001",
                         "--output", "1", *base]),
        ("NF-PDBG-007", ["record", "--session", "pdbg_manual", "--plugin", "other.plug", "--plugin-version", "1.0.0",
                         "--capability", "text.stats", "--output", "1", *base]),
        ("NF-PDBG-007", ["record", "--session", "pdbg_manual", "--plugin", "com.nf.demo", "--plugin-version", "9.9.9",
                         "--capability", "text.stats", "--output", "1", *base]),
        ("NF-PDBG-007", ["record", "--payload", str(exist_file), *base]),
        ("NF-PDBG-001", ["record", "--capability", "text.stats", "--payload", str(FX / "capture.json"), *base]),
    ]
    for code, argv in cases:
        _err(code, *argv)
        assert _snap(root) == before, ("失败路径必须零写", code, argv)
    # capture 草稿校验（seq 重复 / 未知字段 / 缺 plugin / 事件缺 output）
    bad_payloads = {
        "seq": {"id": "pdbg_seq_bad", "plugin": {"id": "com.nf.x", "version": "1.0.0"},
                "events": [{"seq": 1, "capability": "text.stats", "status": "ok", "output": 1, "duration_ms": 1},
                           {"seq": 1, "capability": "text.stats", "status": "ok", "output": 1, "duration_ms": 1}]},
        "extra": {"id": "pdbg_extra_bad", "plugin": {"id": "com.nf.x", "version": "1.0.0"},
                  "events": [{"capability": "text.stats", "status": "ok", "output": 1, "duration_ms": 1, "x": 1}]},
        "noplugin": {"id": "pdbg_np_bad", "events": [{"capability": "text.stats", "status": "ok", "output": 1, "duration_ms": 1}]},
        "nooutput": {"id": "pdbg_no_bad", "plugin": {"id": "com.nf.x", "version": "1.0.0"},
                     "events": [{"capability": "text.stats", "status": "ok", "duration_ms": 1}]},
        "outonerror": {"id": "pdbg_oe_bad", "plugin": {"id": "com.nf.x", "version": "1.0.0"},
                       "events": [{"capability": "text.stats", "status": "error", "error": "x", "output": 1, "duration_ms": 1}]},
        "empty": {"id": "pdbg_empty_bad", "plugin": {"id": "com.nf.x", "version": "1.0.0"}, "events": []},
    }
    for label, pl in bad_payloads.items():
        pf = tmp_path / ("bad-%s.json" % label)
        pf.write_bytes(_canon(pl))
        _err("NF-PDBG-001", "capture", str(pf), "--root", str(root))
        assert _snap(root) == before, ("坏 capture 必须零写", label)
    _err("NF-PDBG-001", "record", "--capability", "text.stats", "--root", str(root))
    assert _snap(root) == before

    auto = _ok("record", "--plugin", "com.nf.auto", "--plugin-version", "0.1.0", "--capability", "debug.echo",
               "--input", '{"value":1}', "--output", '{"echo":1}', "--duration-ms", "1",
               "--at", "2026-12-20T02:00:00Z", "--root", str(root))
    assert re.fullmatch(r"pdbg_[a-z0-9]{12}", auto["session_id"]), auto["session_id"]
    assert auto["action"] == "record" and auto["event"]["id"] == "evt_0001"
    ss2 = _ok("sessions", "--root", str(root))
    assert ss2["count"] == 2 and ss2["current_count"] == 2
    assert (root / "keep.txt").read_bytes() == b"product data\n"


# ---------------------------------------------------------------- T04
def test_t04_default_redaction_nested_error_patterns_idempotent_no_reveal(tmp_path: Path) -> None:
    patterns = [
        ("Authorization: Bearer RAW_PAT_BEARER_123456", ["RAW_PAT_BEARER_123456"], "Authorization: Bearer ***"),
        ("Authorization: Basic RAW_PAT_BASIC_123456", ["RAW_PAT_BASIC_123456"], "Authorization: Basic ***"),
        ("jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ2Nzg2In0.c2lnbmF0dXJlX3ZhbHVl", ["eyJhbGciOiJIUzI1NiJ9", "c2lnbmF0dXJlX3ZhbHVl"], "jwt ***"),
        ("api_key=RAW_PAT_APIKEY_1 password: RAW_PAT_PASS_2 secret=RAW_PAT_SECRET_3", ["RAW_PAT_APIKEY_1", "RAW_PAT_PASS_2", "RAW_PAT_SECRET_3"], "api_key=***"),
        ("https://svc:RAW_PAT_URLPASS_1@db.internal/x", ["RAW_PAT_URLPASS_1"], "https://svc:***@db.internal/x"),
        ("keys sk-" + "RAWPATKEY123456 and ghp_" + "RAWPATGITHUBTOKEN123", ["RAWPATKEY123456", "RAWPATGITHUBTOKEN123"], "***"),
        ("-----BEGIN " + "PRIVATE KEY-----\nRAWPATPRIVATEKEYBODY\n-----END " + "PRIVATE KEY-----", ["RAWPATPRIVATEKEYBODY"], "***"),
        ('embedded {"password": "RAW_PAT_JSONPASS_1", "token": "RAW_PAT_JSONTOKEN_2"}', ["RAW_PAT_JSONPASS_1", "RAW_PAT_JSONTOKEN_2"], '"password": "***"'),
    ]
    for raw, leaks, expect in patterns:
        red = pdbg.redact_text(raw)
        for leak in leaks:
            assert leak not in red, (raw, leak, red)
        assert "***" in red and expect in red, (raw, red)
        assert pdbg.redact_text(red) == red, ("redact 必须幂等", raw, red)

    nested = {
        "Token": "a", "PASSWORD": "b", "api_key": "c", "Authorization": "d", "credential": "e",
        "Cookie": "f", "headers": {"X-Api-Key": "g", "X-Trace-Id": "trace-ok"},
        "nested": {"secret": "h", "list": [{"client_secret": "i"}, {"author": "visible-author"},
                                            {"note": "visible-note"}, ["j"]]},
        "monkey": "still-visible", "path": "still/visible",
    }
    red = pdbg.redact_value(nested)
    for k in ("Token", "PASSWORD", "api_key", "Authorization", "credential", "Cookie"):
        assert red[k] == "***", k
    assert red["headers"] == {"X-Api-Key": "***", "X-Trace-Id": "trace-ok"}
    assert red["nested"]["secret"] == "***" and red["nested"]["list"][0]["client_secret"] == "***"
    assert red["nested"]["list"][1] == {"author": "visible-author"} and red["nested"]["list"][2] == {"note": "visible-note"}
    assert red["nested"]["list"][3] == ["j"]
    assert red["monkey"] == "still-visible" and red["path"] == "still/visible"

    root = tmp_path / "root"
    root.mkdir()
    rec = _ok("record", "--plugin", "com.nf.redact", "--plugin-version", "2.0.0", "--capability", "debug.echo",
              "--session", "pdbg_redact_demo", "--input",
              '{"Token":"RAW_CLI_TOKEN_1","PASSWORD":"RAW_CLI_PASS_2","value":{"api_key":"RAW_CLI_KEY_3","safe":"keep-me"},' +
              '"nested":{"list":[{"credential":"RAW_CLI_CRED_4"},{"cookie":"RAW_CLI_COOKIE_5"}]}}',
              "--output", '{"debug_token":"RAW_CLI_OUT_TOKEN_6","nested":[{"Authorization":"Bearer RAW_CLI_OUT_BEARER_7"}],"safe_out":"keep-out"}',
              "--duration-ms", "8", "--at", "2026-12-20T03:00:00Z", "--root", str(root))
    rec2 = _ok("record", "--session", "pdbg_redact_demo", "--capability", "data-source.read", "--status", "error",
               "--input", '{"api_key":"RAW_CLI_ERR_KEY_8","source":"ds_x"}',
               "--error", "upstream failed: Authorization: Bearer RAW_CLI_ERR_BEARER_9 token=RAW_CLI_ERR_TOKEN_10 "
                          "password=RAW_CLI_ERR_PASS_11 https://u:RAW_CLI_ERR_URL_12@host/x sk-RAWCLIERRKEY123456",
               "--duration-ms", "9", "--at", "2026-12-20T03:00:01Z", "--root", str(root))
    forbidden = ["RAW_CLI_TOKEN_1", "RAW_CLI_PASS_2", "RAW_CLI_KEY_3", "RAW_CLI_CRED_4", "RAW_CLI_COOKIE_5",
                 "RAW_CLI_OUT_TOKEN_6", "RAW_CLI_OUT_BEARER_7", "RAW_CLI_ERR_KEY_8", "RAW_CLI_ERR_BEARER_9",
                 "RAW_CLI_ERR_TOKEN_10", "RAW_CLI_ERR_PASS_11", "RAW_CLI_ERR_URL_12", "RAWCLIERRKEY123456"]
    show = _ok("show", "pdbg_redact_demo", "--root", str(root))
    tl = _ok("timeline", "pdbg_redact_demo", "--root", str(root))
    ex = _ok("export", "pdbg_redact_demo", "--root", str(root))
    texts = {"show": pdbg._json_bytes(show).decode(), "timeline": pdbg._json_bytes(tl).decode(),
             "export_result": pdbg._json_bytes(ex).decode(),
             "trace": _trace_path(root, "pdbg_redact_demo").read_text(encoding="utf-8"),
             "export_file": Path(ex["out"]).read_text(encoding="utf-8"),
             "show_human": _run_inproc(["plugin-debug", "show", "pdbg_redact_demo", "--root", str(root)]).stdout,
             "timeline_human": _run_inproc(["plugin-debug", "timeline", "pdbg_redact_demo", "--root", str(root)]).stdout}
    for label, text in texts.items():
        for s in forbidden:
            assert s not in text, (label, s)
        assert "***" in text, label
    ev = show["events"][0]
    assert ev["input"]["Token"] == "***" and ev["input"]["PASSWORD"] == "***"
    assert ev["input"]["value"] == {"api_key": "***", "safe": "keep-me"}
    assert ev["input"]["nested"]["list"] == [{"credential": "***"}, {"cookie": "***"}]
    assert ev["output"]["debug_token"] == "***" and ev["output"]["nested"][0]["Authorization"] == "***"
    assert ev["output"]["safe_out"] == "keep-out"
    err = show["events"][1]["error"]
    for tok in ("upstream failed", "Authorization: Bearer ***", "token=***", "password=***", "https://u:***@host/x"):
        assert tok in err, tok
    assert show["events"][1]["input"]["api_key"] == "***" and show["events"][1]["input"]["source"] == "ds_x"
    assert rec["event_count"] == 1 and rec2["event_count"] == 2

    # --reveal 不支持：argparse 用法错误 exit2，绝不回显明文
    env = _run_inproc(["--json", "plugin-debug", "show", "pdbg_redact_demo", "--reveal", "--root", str(root)])
    assert env.returncode == 2 and env.stdout.strip()
    ee = json.loads(env.stdout)
    assert ee["ok"] is False and ee["exit"] == 2 and ee["error"]["code"] == "NF-E-003"
    assert "RAW_CLI" not in env.stdout + env.stderr
    h = _run_inproc(["plugin-debug", "export", "pdbg_redact_demo", "--reveal", "--root", str(root)])
    assert h.returncode == 2 and "NF-E-003" in h.stderr and "Traceback" not in h.stderr
    assert "RAW_CLI" not in h.stdout + h.stderr
    for sub in ("show", "timeline", "export", "record"):
        hp = _run_inproc(["plugin-debug", sub, "--help"])
        assert hp.returncode == 0 and "--reveal" not in re.sub(r"不提供 --reveal|无 --reveal", "", hp.stdout)


# ---------------------------------------------------------------- T05
def test_t05_export_json_jsonl_redacted_marker_digest_and_verify(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    pins = _pins()
    _capture_fixture(root)
    trace_before = _snap(root)

    exj = _ok("export", SID, "--root", str(root))
    _validate("nf-plugin-debug-export.schema.json", exj)
    assert exj["format"] == "json" and exj["marker"] == "NF-PLUGIN-DEBUG-EXPORT/1"
    assert exj["trace_id"] == SID and exj["trace_digest"] == pins["trace"]["trace_digest"]
    assert exj["count"] == 6 and exj["ok_count"] == 4 and exj["error_count"] == 2 and exj["total_duration_ms"] == 62
    assert exj["export_digest"] == pins["export"]["json"]["export_digest"]
    assert exj["redacted"] is True and exj["redaction"] == pdbg.REDACTION_POLICY
    assert exj["out"] == (root / "plugin-debug" / "exports" / (SID + ".json")).as_posix()
    outj = Path(exj["out"])
    rawj = outj.read_bytes()
    assert len(rawj) == exj["bytes"] == pins["export"]["json"]["bytes"]
    assert sha256_hex(rawj) == pins["export"]["json"]["sha256"]
    assert rawj == _canon(json.loads(rawj)) and b"\r" not in rawj
    log = json.loads(rawj)
    _validate("nf-plugin-debug-export-log.schema.json", log)
    assert log["marker"] == "NF-PLUGIN-DEBUG-EXPORT/1" and log["count"] == 6 and log["redacted"] is True
    assert log["export_digest"] == pdbg._digest({"trace_digest": log["trace_digest"], "count": log["count"], "events": log["events"]})
    for ev in log["events"]:
        _validate("nf-plugin-debug-event-view.schema.json", ev)
    txtj = rawj.decode("utf-8")
    _assert_no_secrets(txtj, pins)
    _assert_no_secrets(pdbg._json_bytes(exj).decode("utf-8"), pins)
    for vis in ("星桥 plugin debug", "safe-visible", "trace-visible-42", "visible-output-42", "handle=svc-visible"):
        assert vis in txtj, vis
    assert '"***"' in txtj

    vj = _ok("verify", "--export", str(outj), "--root", str(root))
    _validate("nf-plugin-debug-verify.schema.json", vj)
    assert vj["state"] == "current" and vj["valid"] is True and vj["current"] is True and vj["verified"] is True
    assert vj["scope"] == {"kind": "export", "target": str(outj)}
    assert vj["counts"]["exports"] == 1 and vj["counts"]["current_exports"] == 1
    assert vj["exports"][0]["state"] == "current" and vj["exports"][0]["export_digest"] == exj["export_digest"]
    assert vj["exports"][0]["trace_id"] == SID and vj["exports"][0]["count"] == 6

    outl = tmp_path / "custom.jsonl"
    exl = _ok("export", SID, "--root", str(root), "--out", str(outl), "--format", "jsonl")
    _validate("nf-plugin-debug-export.schema.json", exl)
    assert exl["format"] == "jsonl" and exl["out"] == outl.resolve().as_posix() and exl["marker"] == "NF-PLUGIN-DEBUG-EXPORT/1"
    assert exl["export_digest"] == pins["export"]["jsonl"]["export_digest"] and exl["count"] == 6
    rawl = outl.read_bytes()
    assert len(rawl) == exl["bytes"] == pins["export"]["jsonl"]["bytes"]
    assert sha256_hex(rawl) == pins["export"]["jsonl"]["sha256"]
    assert b"\r" not in rawl and rawl.endswith(NL)
    lines = rawl.decode("utf-8").splitlines()
    assert len(lines) == 8
    objs = [json.loads(line) for line in lines]
    for obj, line in zip(objs, lines):
        _validate("nf-plugin-debug-export-line.schema.json", obj)
        assert line == pdbg._json_bytes(obj).decode("utf-8")
    assert [o["record_type"] for o in objs] == ["header"] + ["event"] * 6 + ["footer"]
    assert objs[0]["marker"] == "NF-PLUGIN-DEBUG-EXPORT/1" and objs[0]["count"] == 6 and objs[0]["schema"] == "nf-plugin-debug-export-line/1"
    assert objs[0]["redacted"] is True and objs[0]["trace_digest"] == pins["trace"]["trace_digest"]
    assert [o["event"]["seq"] for o in objs[1:-1]] == [1, 2, 3, 4, 5, 6]
    assert objs[-1] == {"record_type": "footer", "export_digest": pins["export"]["jsonl"]["export_digest"], "count": 6,
                        "trace_digest": pins["trace"]["trace_digest"]}
    _assert_no_secrets(rawl.decode("utf-8"), pins)
    for vis in ("星桥 plugin debug", "safe-visible", "visible-output-42", "handle=svc-visible"):
        assert vis in rawl.decode("utf-8"), vis
    vl = _ok("verify", "--export", str(outl), "--root", str(root))
    _validate("nf-plugin-debug-verify.schema.json", vl)
    assert vl["state"] == "current" and vl["counts"]["exports"] == 1 and vl["exports"][0]["export_digest"] == exl["export_digest"]

    # --jsonl 别名 + 缺省导出路径 <root>/plugin-debug/exports/<sid>.jsonl
    exd = _ok("export", SID, "--root", str(root), "--jsonl")
    assert exd["format"] == "jsonl" and exd["out"] == (root / "plugin-debug" / "exports" / (SID + ".jsonl")).as_posix()
    assert Path(exd["out"]).read_bytes() == rawl

    # 导出确定性 + 只读 trace/index
    exj2 = _ok("export", SID, "--root", str(root), "--out", str(tmp_path / "again.json"))
    assert exj2["export_digest"] == exj["export_digest"] and exj2["bytes"] == exj["bytes"]
    assert Path(exj2["out"]).read_bytes() == rawj
    assert len({exj["export_digest"], exl["export_digest"]}) == 1
    now = _snap(root)
    for rel in ("plugin-debug/traces/%s.json" % SID, "plugin-debug/index.json"):
        assert now[rel] == trace_before[rel]
    _err("NF-PDBG-002", "verify", "--export", str(tmp_path / "missing.json"), "--root", str(root))


# ---------------------------------------------------------------- T06
def test_t06_export_tamper_matrix_fail_closed(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    _capture_fixture(root)
    exj = _ok("export", SID, "--root", str(root))
    exl = _ok("export", SID, "--root", str(root), "--format", "jsonl")
    base_json = Path(exj["out"]).read_bytes()
    base_jsonl = Path(exl["out"]).read_bytes()
    work = tmp_path / "tamper"
    work.mkdir()

    def check_export(name: str, data: bytes, expect_code: str) -> None:
        p = work / name
        p.write_bytes(data)
        env = _err("NF-PDBG-003", "verify", "--export", str(p), "--root", str(root))
        rep = env["result"]
        _validate("nf-plugin-debug-verify.schema.json", rep)
        assert rep["state"] == "invalid" and rep["valid"] is False and rep["verified"] is False
        assert rep["counts"]["exports"] == 1 and rep["counts"]["invalid_exports"] == 1
        codes = [i["code"] for i in rep["issues"]]
        assert expect_code in codes, (name, expect_code, codes)
        assert all(i["kind"] == "invalid" for i in rep["issues"]), (name, rep["issues"])

    def modj(fn) -> bytes:
        doc = json.loads(base_json)
        fn(doc)
        return _canon(doc)

    check_export("append-space.json", base_json + b" ", "export_not_canonical")
    check_export("crlf.json", base_json.replace(NL, b"\r\n"), "export_not_canonical")
    check_export("bom.json", BOM + base_json, "export_invalid")
    check_export("no-final-nl.json", base_json[:-1], "export_not_canonical")
    check_export("pretty.json", (json.dumps(json.loads(base_json), ensure_ascii=False, indent=2) + "\n").encode("utf-8"), "export_not_canonical")
    check_export("marker.json", modj(lambda d: d.__setitem__("marker", "NF-PLUGIN-DEBUG-EXPORT/2")), "export_invalid")
    check_export("schema.json", modj(lambda d: d.__setitem__("schema", "nf-plugin-debug-export-log/2")), "export_invalid")
    check_export("drop-field.json", modj(lambda d: d.pop("ok_count")), "export_invalid")
    check_export("extra-field.json", modj(lambda d: d.__setitem__("extra", 1)), "export_invalid")
    check_export("count.json", modj(lambda d: d.__setitem__("count", 7)), "export_invalid")
    check_export("ok-count.json", modj(lambda d: d.__setitem__("ok_count", 5)), "export_invalid")
    check_export("duration-total.json", modj(lambda d: d.__setitem__("total_duration_ms", 63)), "export_invalid")
    check_export("redacted.json", modj(lambda d: d.__setitem__("redacted", False)), "export_invalid")
    check_export("input.json", modj(lambda d: d["events"][0]["input"].__setitem__("text", "tampered")), "export_digest_mismatch")
    check_export("output.json", modj(lambda d: d["events"][0].__setitem__("output", {"chars": 0})), "export_digest_mismatch")
    check_export("error.json", modj(lambda d: d["events"][4].__setitem__("error", "tampered error")), "export_digest_mismatch")
    check_export("status.json", modj(lambda d: d["events"][0].__setitem__("status", "error")), "export_invalid")
    check_export("duration.json", modj(lambda d: d["events"][0].__setitem__("duration_ms", 999)), "export_digest_mismatch")
    check_export("seq.json", modj(lambda d: d["events"][1].__setitem__("seq", 99)), "export_invalid")
    check_export("trace-digest.json", modj(lambda d: d.__setitem__("trace_digest", "0" * 64)), "export_digest_mismatch")
    check_export("export-digest.json", modj(lambda d: d.__setitem__("export_digest", "0" * 64)), "export_digest_mismatch")
    check_export("drop-event.json", modj(lambda d: d["events"].pop()), "export_invalid")

    lines = base_jsonl.decode("utf-8").splitlines()

    def modl(fn) -> bytes:
        objs = [json.loads(x) for x in lines]
        out = fn(objs)
        return (chr(10).join(out if out is not None else [pdbg._json_bytes(o).decode("utf-8") for o in objs]) + chr(10)).encode("utf-8")

    check_export("append-space.jsonl", base_jsonl + b" ", "export_not_canonical")
    check_export("crlf.jsonl", base_jsonl.replace(NL, b"\r\n"), "export_not_canonical")
    check_export("event-line-noncanon.jsonl", modl(lambda objs: [lines[0], lines[1] + " ", *lines[2:]]), "export_not_canonical")
    check_export("event-line.jsonl", modl(lambda objs: (objs[2]["event"].__setitem__("duration_ms", 99), None)[1]), "export_digest_mismatch")
    check_export("footer-count.jsonl", modl(lambda objs: (objs[-1].__setitem__("count", 5), None)[1]), "export_invalid")
    check_export("footer-digest.jsonl", modl(lambda objs: (objs[-1].__setitem__("export_digest", "0" * 64), None)[1]), "export_digest_mismatch")
    check_export("header-marker.jsonl", modl(lambda objs: (objs[0].__setitem__("marker", "X"), None)[1]), "export_invalid")
    check_export("missing-footer.jsonl", modl(lambda objs: [pdbg._json_bytes(o).decode("utf-8") for o in objs[:-1]]), "export_invalid")
    check_export("missing-header.jsonl", modl(lambda objs: [pdbg._json_bytes(o).decode("utf-8") for o in objs[1:]]), "export_invalid")
    check_export("event-extra.jsonl", modl(lambda objs: (objs[2]["event"].__setitem__("extra", 1), None)[1]), "export_invalid")
    check_export("empty.jsonl", b"\n", "export_invalid")

    # 原始导出仍 current；verify all 也 current
    _ok("verify", "--export", exj["out"], "--root", str(root))
    _ok("verify", "--export", exl["out"], "--root", str(root))
    allr = _ok("verify", "--root", str(root))
    assert allr["state"] == "current" and allr["counts"]["exports"] == 2 and allr["counts"]["current_exports"] == 2


# ---------------------------------------------------------------- T07
def test_t07_replay_registered_readonly_deterministic_result_and_product_unchanged(tmp_path: Path) -> None:
    root = tmp_path / "prod"
    root.mkdir()
    (root / "stores").mkdir()
    (root / "stores" / "notes.json").write_bytes(b'{"title":"keep","n":3}\n')
    (root / "stores" / "blob.bin").write_bytes(bytes([0, 1, 2, 255, 10, 13, 65]))
    (root / "README.md").write_bytes(b"# product root\n")
    pins = _pins()
    _capture_fixture(root)
    product_before = _product_snap(root)
    pd_before = pdbg.product_digest(root)
    trace_before = _trace_path(root).read_bytes()
    index_before = (root / "plugin-debug" / "index.json").read_bytes()

    r1 = _ok("replay", "evt_0001", "--root", str(root), "--by", "agent:replay", "--at", "2026-12-20T04:00:00Z")
    _validate("nf-plugin-debug-replay.schema.json", r1)
    assert r1["schema"] == "nf-plugin-debug-replay/1" and r1["status"] == "ok"
    pin1 = pins["replay"]["evt_0001"]
    assert r1["output"] == pin1["output"] and r1["capability"] == "text.stats"
    assert r1["replay_digest"] == pin1["replay_digest"] and len(r1["replay_digest"]) == 64
    assert r1["event_id"] == "evt_0001" and r1["trace_id"] == SID and r1["trace_digest"] == pins["trace"]["trace_digest"]
    assert r1["input"] == {"text": "星桥 plugin debug" + chr(10) + "second line", "locale": "zh-CN"}
    assert r1["input_digest"] == pdbg._digest(r1["input"])
    assert r1["output"]["chars"] == len("星桥 plugin debug\nsecond line")
    assert r1["output"]["words"] == 5 and r1["output"]["lines"] == 2
    assert r1["output"]["sha256"] == sha256_hex("星桥 plugin debug\nsecond line".encode("utf-8"))
    assert isinstance(r1["duration_ms"], int) and not isinstance(r1["duration_ms"], bool) and 0 <= r1["duration_ms"] <= 86400000
    assert r1["at"] == "2026-12-20T04:00:00Z" and r1["by"] == "agent:replay"
    assert r1["product_digest_before"] == pd_before and r1["product_digest_after"] == pd_before
    assert r1["product_unchanged"] is True and r1["redacted"] is True and r1["redaction"] == pdbg.REDACTION_POLICY
    assert r1["handler"] == {"name": "text.stats", "read_only": True, "handler_digest": pins["handlers"]["text.stats"],
                             "version": "1"}
    assert r1["written"] is True and r1["root"] == root.resolve().as_posix()
    assert re.fullmatch(r"pdr_[a-z0-9]{12}", r1["id"]), r1["id"]
    rp = Path(r1["record_path"])
    assert rp == root / "plugin-debug" / "replays" / (r1["id"] + ".json") and rp.is_file()
    assert r1["result_digest"] == pdbg._digest({k: v for k, v in r1.items() if k != "result_digest"})
    rec = json.loads(rp.read_bytes())
    _validate("nf-plugin-debug-replay-record.schema.json", rec)
    assert rec["schema"] == "nf-plugin-debug-replay-record/1"
    assert rp.read_bytes() == _canon(rec)
    assert rec["record_digest"] == pdbg._digest({k: v for k, v in rec.items() if k != "record_digest"}) == r1["record_digest"]
    for k, v in rec.items():
        if k == "schema":
            continue
        assert r1[k] == v, k
    assert rec["schema"] == "nf-plugin-debug-replay-record/1" and r1["schema"] == "nf-plugin-debug-replay/1"
    _assert_no_secrets_bytes(rp.read_bytes(), pins)

    assert _product_snap(root) == product_before, "replay 不得改产品文件"
    assert pdbg.product_digest(root) == pd_before
    assert _trace_path(root).read_bytes() == trace_before and (root / "plugin-debug" / "index.json").read_bytes() == index_before

    a = _ok("replay", SID, "evt_0003", "--root", str(root))
    b = _ok("replay", "evt_0004", "--session", SID, "--root", str(root))
    c = _ok("replay", SID + ":evt_0003", "--root", str(root))
    d = _ok("replay", SID, "--event", "evt_0004", "--root", str(root))
    for got, eid in ((a, "evt_0003"), (b, "evt_0004"), (c, "evt_0003"), (d, "evt_0004")):
        _validate("nf-plugin-debug-replay.schema.json", got)
        assert got["status"] == "ok" and got["output"] == pins["replay"][eid]["output"]
        assert got["replay_digest"] == pins["replay"][eid]["replay_digest"]
        assert got["product_digest_before"] == got["product_digest_after"] == pd_before
        assert got["handler"]["handler_digest"] == pins["handlers"][got["capability"]]
    assert a["replay_digest"] == c["replay_digest"] and a["id"] != c["id"]
    assert b["replay_digest"] == d["replay_digest"] and b["id"] != d["id"]

    again = _ok("replay", "evt_0001", "--root", str(root))
    assert again["replay_digest"] == r1["replay_digest"] == pin1["replay_digest"]
    assert again["id"] != r1["id"] and Path(again["record_path"]).is_file()
    records = sorted((root / "plugin-debug" / "replays").glob("*.json"))
    assert len(records) == 6
    vr = _ok("verify", "--replays", "--root", str(root))
    _validate("nf-plugin-debug-verify.schema.json", vr)
    assert vr["state"] == "current" and vr["counts"]["replays"] == 6 and vr["counts"]["current_replays"] == 6
    assert vr["counts"]["sessions"] == 0 and vr["counts"]["exports"] == 0
    assert {it["id"] for it in vr["replays"]} == {r1["id"], a["id"], b["id"], c["id"], d["id"], again["id"]}
    vr1 = _ok("verify", "--replay", r1["id"], "--root", str(root))
    assert vr1["state"] == "current" and vr1["scope"] == {"kind": "replay", "target": r1["id"]}
    assert vr1["counts"]["replays"] == 1 and vr1["replays"][0]["replay_digest"] == r1["replay_digest"]
    allr = _ok("verify", "--root", str(root))
    assert allr["state"] == "current" and allr["counts"]["sessions"] == 1 and allr["counts"]["replays"] == 6
    assert allr["counts"]["exports"] == 0

    caps = _ok("capabilities")
    _validate("nf-plugin-debug-capabilities.schema.json", caps)
    names = [c["capability"] for c in caps["capabilities"]]
    assert names == ["adapter.validate-package", "collection.filter", "debug.echo", "json.canonicalize", "schema-gen.validate", "text.stats"]
    assert caps["count"] == 6
    for c in caps["capabilities"]:
        assert c["read_only"] is True and c["handler_digest"] == pins["handlers"][c["capability"]] and c["description"]
        assert c["capability"] not in pdbg.WRITE_CAPABILITIES and pdbg.capability_kind(c["capability"]) == "read_only"
    assert pdbg.capability_kind("doc.write") == "write" and pdbg.capability_kind("file.delete") == "write"
    assert pdbg.capability_kind("workspace-layout.save") == "write" and pdbg.capability_kind("weird.unknown") == "unknown"
    _err("NF-PDBG-002", "replay", "evt_9999", "--root", str(root))
    assert _product_snap(root) == product_before and pdbg.product_digest(root) == pd_before


# ---------------------------------------------------------------- T08
def test_t08_replay_write_unknown_redacted_refused_zero_write_error_event_replay(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "product.dat").write_bytes(b"product-bytes-keep")
    _capture_fixture(root)
    pins = _pins()
    product_before = _product_snap(root)
    for cap in ("doc.write", "file.write", "workspace-layout.save", "custom.mystery"):
        _add_record(root, capability=cap, input_value={"path": "notes.md", "content": "x"},
                    output_value={"ok": True}, duration_ms=2, at="2026-12-19T11:00:00Z")
    snapshot = _snap(root)
    pd_now = pdbg.product_digest(root)
    assert [e["id"] for e in _read_trace(root)["events"][-4:]] == ["evt_0007", "evt_0008", "evt_0009", "evt_0010"]
    refusals = [("evt_0007", "写", "doc.write"), ("evt_0008", "写", "file.write"), ("evt_0009", "写", "workspace-layout.save"),
                ("evt_0010", "未注册", "custom.mystery"), ("evt_0002", "脱敏", "debug.echo"), ("evt_0005", "未注册", "data-source.read")]
    for eid, needle, cap in refusals:
        env = _err("NF-PDBG-005", "replay", eid, "--root", str(root))
        assert needle in env["error"]["message"], (eid, env["error"]["message"])
        assert cap in env["error"]["message"] and env["error"]["fix"], eid
        assert env["result"] is None
        assert _snap(root) == snapshot, ("拒绝 replay 必须零写", eid)
    assert not (root / "plugin-debug" / "replays").exists(), "全部拒绝时不得创建 replay 记录"
    assert pdbg.product_digest(root) == pd_now and _product_snap(root) == product_before

    # error 事件（capability 已注册只读）可重放：确定性入参错误 → status=error 并记录
    r6 = _ok("replay", "evt_0006", "--root", str(root))
    _validate("nf-plugin-debug-replay.schema.json", r6)
    assert r6["status"] == "error" and "output" not in r6 and r6["error"] == pins["replay"]["evt_0006"]["error"]
    assert r6["replay_digest"] == pins["replay"]["evt_0006"]["replay_digest"]
    assert r6["product_digest_before"] == r6["product_digest_after"] == pd_now and r6["product_unchanged"] is True
    assert r6["capability"] == "text.stats" and r6["handler"]["read_only"] is True
    rec6 = json.loads(Path(r6["record_path"]).read_bytes())
    _validate("nf-plugin-debug-replay-record.schema.json", rec6)
    assert "output" not in rec6 and rec6["status"] == "error"
    assert _trace_path(root).read_bytes() == snapshot["plugin-debug/traces/%s.json" % SID]

    # 原 error 事件若现逻辑可成功（输入合法）→ replay status=ok；说明 error 事件按设计可重放
    _add_record(root, capability="text.stats", status="error", input_value={"text": "abc"}, error="transient boom",
                duration_ms=2, at="2026-12-19T11:00:01Z")
    ev11 = _read_trace(root)["events"][-1]
    assert ev11["id"] == "evt_0011" and ev11["status"] == "error"
    ok11 = _ok("replay", "evt_0011", "--root", str(root))
    _validate("nf-plugin-debug-replay.schema.json", ok11)
    assert ok11["status"] == "ok" and "error" not in ok11
    assert ok11["output"] == {"chars": 3, "words": 1, "lines": 1, "sha256": sha256_hex(b"abc")}
    assert ok11["product_digest_before"] == ok11["product_digest_after"] == pd_now
    ver = _ok("verify", "--replays", "--root", str(root))
    _validate("nf-plugin-debug-verify.schema.json", ver)
    assert ver["state"] == "current" and ver["counts"]["replays"] == 2 and ver["counts"]["current_replays"] == 2
    allr = _ok("verify", "--root", str(root))
    assert allr["state"] == "current" and allr["counts"]["sessions"] == 1
    assert _product_snap(root) == product_before and pdbg.product_digest(root) == pd_now


# ---------------------------------------------------------------- T09
def test_t09_tamper_trace_fields_canonical_seq_digest_fail_closed(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "product.bin").write_bytes(bytes([0, 1, 2, 7, 255]))
    _capture_fixture(root)
    tp = _trace_path(root)
    idxp = root / "plugin-debug" / "index.json"
    orig = tp.read_bytes()
    idx_orig = idxp.read_bytes()
    orig_doc = json.loads(orig)
    product = _product_snap(root)

    def restore() -> None:
        tp.write_bytes(orig)
        idxp.write_bytes(idx_orig)

    def expect_invalid_all() -> None:
        env = _err("NF-PDBG-003", "show", SID, "--root", str(root))
        assert env["result"] is None
        _err("NF-PDBG-003", "timeline", SID, "--root", str(root))
        _err("NF-PDBG-003", "export", SID, "--root", str(root))
        _err("NF-PDBG-003", "replay", "evt_0003", "--root", str(root))
        env = _err("NF-PDBG-003", "verify", "--root", str(root))
        rep = env["result"]
        _validate("nf-plugin-debug-verify.schema.json", rep)
        assert rep["state"] == "invalid" and rep["valid"] is False and rep["current"] is False and rep["verified"] is False
        assert rep["counts"]["sessions"] == 1 and rep["counts"]["invalid_sessions"] == 1
        assert any(i["target"] == SID and i["kind"] == "invalid" for i in rep["issues"]), rep["issues"]
        ss = _ok("sessions", "--root", str(root))
        _validate("nf-plugin-debug-sessions.schema.json", ss)
        assert ss["count"] == 1 and ss["current_count"] == 0 and ss["invalid_count"] == 1 and ss["stale_count"] == 0
        it = ss["sessions"][0]
        assert it["id"] == SID and it["state"] == "invalid" and it["reason"]
        assert not (root / "plugin-debug" / "exports" / (SID + ".json")).exists(), "坏 trace 不得导出"
        assert _product_snap(root) == product

    raw_variants = [
        ("append-space", orig + b" "),
        ("crlf", orig.replace(NL, b"\r\n")),
        ("bom", BOM + orig),
        ("no-final-nl", orig[:-1]),
        ("pretty", (json.dumps(orig_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")),
        ("bad-json", b"{not json\n"),
    ]
    for label, data in raw_variants:
        tp.write_bytes(data)
        expect_invalid_all()
        restore()
    assert tp.read_bytes() == orig

    def m(fn) -> bytes:
        d = json.loads(orig)
        fn(d)
        return _canon(d)

    field_variants = [
        ("input", m(lambda d: d["events"][0]["input"].__setitem__("text", "tampered"))),
        ("output", m(lambda d: d["events"][0]["output"].__setitem__("chars", 0))),
        ("error", m(lambda d: d["events"][4].__setitem__("error", "tampered error"))),
        ("status", m(lambda d: d["events"][0].__setitem__("status", "error"))),
        ("duration", m(lambda d: d["events"][0].__setitem__("duration_ms", 999))),
        ("seq", m(lambda d: d["events"][1].__setitem__("seq", 99))),
        ("seq-gap", m(lambda d: d["events"][1].__setitem__("seq", 5))),
        ("capability", m(lambda d: d["events"][0].__setitem__("capability", "text.stat"))),
        ("trace_digest", m(lambda d: d.__setitem__("trace_digest", "0" * 64))),
        ("trace_digest-format", m(lambda d: d.__setitem__("trace_digest", "not-a-digest"))),
        ("extra", m(lambda d: d.__setitem__("extra", 1))),
        ("created_by", m(lambda d: d.__setitem__("created_by", "tampered"))),
        ("plugin", m(lambda d: d["plugin"].__setitem__("version", "9.9.9"))),
        ("drop-event", m(lambda d: d["events"].pop())),
        ("id-mismatch", m(lambda d: d.__setitem__("id", "pdbg_other_demo"))),
        ("redaction", m(lambda d: d.__setitem__("redaction", "none"))),
        ("event-extra", m(lambda d: d["events"][0].__setitem__("extra", 1))),
        ("event-id", m(lambda d: d["events"][0].__setitem__("id", "bad"))),
        ("event-output-on-error", m(lambda d: d["events"][4].__setitem__("output", {}))),
        ("event-missing-output", m(lambda d: d["events"][0].pop("output"))),
        ("input-digest", m(lambda d: d["events"][0].__setitem__("input_digest", "0" * 64))),
    ]
    for label, data in field_variants:
        tp.write_bytes(data)
        expect_invalid_all()
        restore()
    assert tp.read_bytes() == orig
    cur = _ok("verify", "--root", str(root))
    assert cur["state"] == "current"

    def expect_stale_all() -> None:
        env = _err("NF-PDBG-004", "show", SID, "--root", str(root))
        assert env["result"] is None
        _err("NF-PDBG-004", "timeline", SID, "--root", str(root))
        _err("NF-PDBG-004", "export", SID, "--root", str(root))
        _err("NF-PDBG-004", "replay", "evt_0003", "--root", str(root))
        env = _err("NF-PDBG-004", "verify", "--root", str(root))
        rep = env["result"]
        _validate("nf-plugin-debug-verify.schema.json", rep)
        assert rep["state"] == "stale" and rep["valid"] is False and rep["current"] is False and rep["verified"] is True
        assert any(i["code"] == "trace_stale" and i["kind"] == "stale" and i["target"] == SID for i in rep["issues"]), rep["issues"]
        assert rep["counts"]["sessions"] == 1 and rep["counts"]["stale_sessions"] == 1
        ss = _ok("sessions", "--root", str(root))
        _validate("nf-plugin-debug-sessions.schema.json", ss)
        assert ss["stale_count"] == 1 and ss["current_count"] == 0 and ss["invalid_count"] == 0
        assert ss["sessions"][0]["state"] == "stale" and ss["sessions"][0]["reason"] == "trace_stale"
        assert _product_snap(root) == product

    def stale_case(label: str, fn) -> None:
        d = json.loads(orig)
        fn(d)
        _resign(d)
        tp.write_bytes(_canon(d))
        assert tp.read_bytes() != orig, label
        expect_stale_all()
        restore()

    def mut_input(d):
        d["events"][0]["input"]["text"] = "tampered"
        d["events"][0]["input_digest"] = pdbg._digest(d["events"][0]["input"])

    def mut_error(d):
        d["events"][4]["error"] = "tampered error"

    def mut_status(d):
        ev = d["events"][0]
        ev["status"] = "error"
        ev["error"] = "changed"
        ev.pop("output", None)

    stale_case("input", mut_input)
    stale_case("output", lambda d: d["events"][0]["output"].__setitem__("chars", 0))
    stale_case("error", mut_error)
    stale_case("status", mut_status)
    stale_case("duration", lambda d: d["events"][0].__setitem__("duration_ms", 999))
    stale_case("drop-event", lambda d: d["events"].pop())
    stale_case("capability", lambda d: d["events"][0].__setitem__("capability", "text.stat"))

    # 重签后 seq 不连续仍 schema/语义 invalid（不能靠 index stale 掩盖）
    d = json.loads(orig)
    d["events"][1]["seq"] = 99
    _resign(d)
    tp.write_bytes(_canon(d))
    env = _err("NF-PDBG-003", "verify", "--root", str(root))
    rep = env["result"]
    assert rep["state"] == "invalid" and any(i["code"] == "trace_seq_invalid" for i in rep["issues"]), rep["issues"]
    _err("NF-PDBG-003", "show", SID, "--root", str(root))
    ss = _ok("sessions", "--root", str(root))
    assert ss["invalid_count"] == 1 and ss["sessions"][0]["reason"] == "trace_seq_invalid"
    restore()

    final = _ok("verify", "--root", str(root))
    assert final["state"] == "current" and final["counts"]["sessions"] == 1 and final["counts"]["current_sessions"] == 1
    assert _ok("show", SID, "--root", str(root))["trace_digest"] == orig_doc["trace_digest"]
    assert tp.read_bytes() == orig and idxp.read_bytes() == idx_orig


# ---------------------------------------------------------------- T10
def test_t10_stale_resigned_trace_index_missing_unregistered_index_tamper(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "product.txt").write_bytes(b"keep")
    _capture_fixture(root)
    tp = _trace_path(root)
    idxp = root / "plugin-debug" / "index.json"
    orig = tp.read_bytes()
    idx_orig = idxp.read_bytes()
    orig_doc = json.loads(orig)
    idx_doc = json.loads(idx_orig)

    def restore() -> None:
        tp.write_bytes(orig)
        idxp.write_bytes(idx_orig)

    pretty_idx = (json.dumps(idx_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    bad_extra = json.loads(idx_orig)
    bad_extra["extra"] = 1
    bad_digest = json.loads(idx_orig)
    bad_digest["index_digest"] = "0" * 64
    idx_bad_variants = [
        ("append-space", idx_orig + b" "),
        ("crlf", idx_orig.replace(NL, b"\r\n")),
        ("bom", BOM + idx_orig),
        ("pretty", pretty_idx),
        ("bad-json", b"{not json\n"),
        ("extra-no-resign", _canon(bad_extra)),
        ("digest", _canon(bad_digest)),
    ]
    for label, data in idx_bad_variants:
        idxp.write_bytes(data)
        env = _err("NF-PDBG-003", "verify", "--root", str(root))
        rep = env["result"]
        _validate("nf-plugin-debug-verify.schema.json", rep)
        assert rep["state"] == "invalid" and any(i["code"] == "index_invalid" for i in rep["issues"]), (label, rep["issues"])
        _err("NF-PDBG-003", "show", SID, "--root", str(root))
        _err("NF-PDBG-003", "timeline", SID, "--root", str(root))
        _err("NF-PDBG-003", "export", SID, "--root", str(root))
        _err("NF-PDBG-003", "sessions", "--root", str(root))
        assert tp.read_bytes() == orig
        restore()
    assert _ok("verify", "--root", str(root))["state"] == "current"

    def resign_index(doc: dict) -> dict:
        doc.pop("index_digest", None)
        doc["index_digest"] = pdbg._digest(doc)
        return doc

    bad = json.loads(idx_orig)
    bad["sessions"][0]["trace_digest"] = "0" * 64
    idxp.write_bytes(_canon(resign_index(bad)))
    env = _err("NF-PDBG-004", "verify", "--root", str(root))
    rep = env["result"]
    _validate("nf-plugin-debug-verify.schema.json", rep)
    assert rep["state"] == "stale" and rep["verified"] is True and rep["valid"] is False
    assert any(i["code"] == "trace_stale" and i["target"] == SID for i in rep["issues"]), rep["issues"]
    _err("NF-PDBG-004", "show", SID, "--root", str(root))
    _err("NF-PDBG-004", "export", SID, "--root", str(root))
    _err("NF-PDBG-004", "replay", "evt_0003", "--root", str(root))
    ss = _ok("sessions", "--root", str(root))
    _validate("nf-plugin-debug-sessions.schema.json", ss)
    assert ss["stale_count"] == 1 and ss["sessions"][0]["state"] == "stale" and ss["sessions"][0]["reason"] == "trace_stale"
    restore()

    bad = json.loads(idx_orig)
    bad["sessions"][0]["event_count"] = 5
    bad["sessions"][0]["ok_count"] = 3
    idxp.write_bytes(_canon(resign_index(bad)))
    env = _err("NF-PDBG-004", "verify", "--root", str(root))
    assert env["result"]["state"] == "stale"
    _err("NF-PDBG-004", "show", SID, "--root", str(root))
    restore()

    # index 缺失：孤立 trace stale，不自动信任
    idxp.unlink()
    env = _err("NF-PDBG-004", "verify", "--root", str(root))
    rep = env["result"]
    _validate("nf-plugin-debug-verify.schema.json", rep)
    assert rep["state"] == "stale" and any(i["code"] == "index_missing" and i["target"] == SID for i in rep["issues"]), rep["issues"]
    _err("NF-PDBG-004", "show", SID, "--root", str(root))
    _err("NF-PDBG-004", "timeline", SID, "--root", str(root))
    _err("NF-PDBG-004", "export", SID, "--root", str(root))
    ss = _ok("sessions", "--root", str(root))
    _validate("nf-plugin-debug-sessions.schema.json", ss)
    assert ss["index_present"] is False and ss["index_digest"] is None and ss["stale_count"] == 1
    assert ss["sessions"][0]["state"] == "stale" and ss["sessions"][0]["reason"] == "index_missing"
    assert not idxp.exists(), "只读命令不得重建 index"
    idxp.write_bytes(idx_orig)
    assert _ok("verify", "--root", str(root))["state"] == "current"

    # trace 缺失（index 仍登记）→ stale
    tp.unlink()
    env = _err("NF-PDBG-004", "verify", "--root", str(root))
    rep = env["result"]
    assert rep["state"] == "stale" and any(i["code"] == "trace_missing" and i["target"] == SID for i in rep["issues"]), rep["issues"]
    _err("NF-PDBG-002", "show", SID, "--root", str(root))
    _err("NF-PDBG-002", "timeline", SID, "--root", str(root))
    _err("NF-PDBG-002", "export", SID, "--root", str(root))
    _err("NF-PDBG-002", "replay", "evt_0003", "--root", str(root))
    ss = _ok("sessions", "--root", str(root))
    _validate("nf-plugin-debug-sessions.schema.json", ss)
    assert ss["stale_count"] == 1 and ss["sessions"][0]["state"] == "stale" and ss["sessions"][0]["reason"] == "trace_missing"
    assert ss["sessions"][0]["trace_digest"] == orig_doc["trace_digest"] and ss["sessions"][0]["event_count"] == 6
    assert ss["sessions"][0]["plugin"] == orig_doc["plugin"]
    tp.write_bytes(orig)
    assert _ok("verify", "--root", str(root))["state"] == "current"

    # 孤立且自洽的未登记 trace → stale unregistered
    orphan = json.loads(orig)
    orphan["id"] = "pdbg_orphan_demo"
    _resign(orphan)
    op = _trace_path(root, "pdbg_orphan_demo")
    op.write_bytes(_canon(orphan))
    env = _err("NF-PDBG-004", "show", "pdbg_orphan_demo", "--root", str(root))
    assert env["error"]["code"] == "NF-PDBG-004"
    env = _err("NF-PDBG-004", "verify", "--root", str(root))
    rep = env["result"]
    assert rep["state"] == "stale" and any(i["code"] == "trace_unregistered" and i["target"] == "pdbg_orphan_demo" for i in rep["issues"]), rep["issues"]
    ss = _ok("sessions", "--root", str(root))
    _validate("nf-plugin-debug-sessions.schema.json", ss)
    assert ss["count"] == 2 and ss["current_count"] == 1 and ss["stale_count"] == 1 and ss["invalid_count"] == 0
    orph = [i for i in ss["sessions"] if i["id"] == "pdbg_orphan_demo"][0]
    assert orph["state"] == "stale" and orph["reason"] == "trace_unregistered" and orph["trace_digest"] == orphan["trace_digest"]
    op.unlink()
    assert _ok("verify", "--root", str(root))["state"] == "current"
    assert _ok("sessions", "--root", str(root))["count"] == 1
    assert tp.read_bytes() == orig and idxp.read_bytes() == idx_orig


# ---------------------------------------------------------------- T11
def test_t11_tamper_replay_record_and_reexecution_check(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "product.txt").write_bytes(b"keep product")
    _capture_fixture(root)
    tp = _trace_path(root)
    trace_orig = tp.read_bytes()
    r = _ok("replay", "evt_0001", "--root", str(root))
    _validate("nf-plugin-debug-replay.schema.json", r)
    rp = Path(r["record_path"])
    rid = r["id"]
    raw = rp.read_bytes()
    doc0 = json.loads(raw)
    assert _ok("verify", "--replay", rid, "--root", str(root))["state"] == "current"

    def restore() -> None:
        rp.write_bytes(raw)
        tp.write_bytes(trace_orig)

    def expect_invalid(label: str, data: bytes, code: str = "replay_record_invalid") -> None:
        rp.write_bytes(data)
        env = _err("NF-PDBG-003", "verify", "--replay", rid, "--root", str(root))
        rep = env["result"]
        _validate("nf-plugin-debug-verify.schema.json", rep)
        assert rep["state"] == "invalid" and rep["valid"] is False and rep["verified"] is False, (label, rep["state"], rep["issues"])
        assert rep["counts"]["replays"] == 1 and rep["counts"]["invalid_replays"] == 1
        codes = [i["code"] for i in rep["issues"]]
        assert code in codes, (label, code, codes)
        env2 = _err("NF-PDBG-003", "verify", "--replays", "--root", str(root))
        assert env2["result"]["state"] == "invalid"
        env3 = _err("NF-PDBG-003", "verify", "--root", str(root))
        assert env3["result"]["state"] == "invalid"
        restore()

    raw_cases = [
        ("append-space", raw + b" "),
        ("crlf", raw.replace(NL, b"\r\n")),
        ("bom", BOM + raw),
        ("pretty", (json.dumps(doc0, ensure_ascii=False, indent=2) + "\n").encode("utf-8")),
        ("bad-json", b"{not json\n"),
    ]
    for label, data in raw_cases:
        rp.write_bytes(data)
        env = _err("NF-PDBG-003", "verify", "--replay", rid, "--root", str(root))
        rep = env["result"]
        _validate("nf-plugin-debug-verify.schema.json", rep)
        assert rep["state"] == "invalid"
        restore()
    # 非 canonical 变体应报 replay_record_not_canonical
    rp.write_bytes(raw + b" ")
    env = _err("NF-PDBG-003", "verify", "--replay", rid, "--root", str(root))
    assert "replay_record_not_canonical" in [i["code"] for i in env["result"]["issues"]]
    restore()

    def m(fn) -> bytes:
        d = json.loads(raw)
        fn(d)
        return _canon(d)

    field_cases = [
        ("output", lambda d: d["output"].__setitem__("chars", 999)),
        ("status", lambda d: (d.__setitem__("status", "error"), d.__setitem__("error", "x"), d.pop("output"))),
        ("duration_ms", lambda d: d.__setitem__("duration_ms", d["duration_ms"] + 5)),
        ("replay_digest", lambda d: d.__setitem__("replay_digest", "0" * 64)),
        ("record_digest", lambda d: d.__setitem__("record_digest", "0" * 64)),
        ("handler-read-only", lambda d: d["handler"].__setitem__("read_only", False)),
        ("handler-digest", lambda d: d["handler"].__setitem__("handler_digest", "0" * 64)),
        ("handler-name", lambda d: d["handler"].__setitem__("name", "debug.echo")),
        ("product-before", lambda d: d.__setitem__("product_digest_before", "0" * 64)),
        ("product-after", lambda d: d.__setitem__("product_digest_after", "0" * 64)),
        ("product-unchanged", lambda d: d.__setitem__("product_unchanged", False)),
        ("input", lambda d: d["input"].__setitem__("injected", "x")),
        ("capability", lambda d: d.__setitem__("capability", "debug.echo")),
        ("trace-id", lambda d: d.__setitem__("trace_id", "pdbg_other_demo")),
        ("event-id", lambda d: d.__setitem__("event_id", "evt_9999")),
        ("redacted", lambda d: d.__setitem__("redacted", False)),
        ("by", lambda d: d.__setitem__("by", "someone-else")),
        ("at", lambda d: d.__setitem__("at", "2026-12-20T04:00:00Z")),
        ("extra", lambda d: d.__setitem__("extra", 1)),
        ("drop-output", lambda d: d.pop("output")),
        ("input-digest", lambda d: d.__setitem__("input_digest", "0" * 64)),
        ("invalid-json-type", lambda d: d.__setitem__("status", "weird")),
    ]
    for label, fn in field_cases:
        expect_invalid(label, m(fn))
    assert rp.read_bytes() == raw and _ok("verify", "--replay", rid, "--root", str(root))["state"] == "current"

    # 重签 output + replay_digest + record_digest 仍被只读 handler 复算检出
    def resign_full(d: dict) -> None:
        d["replay_digest"] = pdbg._digest({"capability": d["capability"], "input": d["input"], "status": d["status"],
                                           "output": d["output"]})
        d.pop("record_digest", None)
        d["record_digest"] = pdbg._digest(d)

    d = json.loads(raw)
    d["output"]["chars"] = 999
    resign_full(d)
    expect_invalid("resigned-output", _canon(d), "replay_result_mismatch")

    d = json.loads(raw)
    d["output"]["chars"] = 999
    d["replay_digest"] = pdbg._digest({"capability": d["capability"], "input": d["input"], "status": d["status"], "output": d["output"]})
    d.pop("record_digest", None)
    d["record_digest"] = pdbg._digest(d)
    assert d["replay_digest"] != doc0["replay_digest"]
    expect_invalid("resigned-output-2", _canon(d), "replay_result_mismatch")

    # 重签 handler_digest（旧 handler 摘要）→ handler_changed stale
    d = json.loads(raw)
    d["handler"]["handler_digest"] = "0" * 64
    d.pop("record_digest", None)
    d["record_digest"] = pdbg._digest(d)
    rp.write_bytes(_canon(d))
    env = _err("NF-PDBG-004", "verify", "--replay", rid, "--root", str(root))
    rep = env["result"]
    _validate("nf-plugin-debug-verify.schema.json", rep)
    assert rep["state"] == "stale" and any(i["code"] == "handler_changed" for i in rep["issues"]), rep["issues"]
    restore()

    # 引用 trace 被篡改 → invalid；trace 缺失 → stale
    tp.write_bytes(trace_orig + b" ")
    env = _err("NF-PDBG-003", "verify", "--replay", rid, "--root", str(root))
    assert any(i["code"] == "replay_trace_invalid" for i in env["result"]["issues"]), env["result"]["issues"]
    restore()
    tp.unlink()
    env = _err("NF-PDBG-004", "verify", "--replay", rid, "--root", str(root))
    rep = env["result"]
    assert rep["state"] == "stale" and any(i["code"] == "replay_trace_missing" for i in rep["issues"]), rep["issues"]
    restore()
    cur = _ok("verify", "--replay", rid, "--root", str(root))
    assert cur["state"] == "current" and cur["replays"][0]["replay_digest"] == r["replay_digest"]
    assert _ok("verify", "--root", str(root))["state"] == "current"


# ---------------------------------------------------------------- T12
def test_t12_verify_scope_mixed_counts_empty_root_readonly(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    rep = _ok("verify", "--root", str(empty))
    _validate("nf-plugin-debug-verify.schema.json", rep)
    assert rep["schema"] == "nf-plugin-debug-verify/1"
    assert rep["state"] == "current" and rep["valid"] is True and rep["current"] is True and rep["verified"] is True
    assert rep["scope"] == {"kind": "all", "target": None}
    assert rep["sessions"] == [] and rep["replays"] == [] and rep["exports"] == [] and rep["issues"] == []
    assert rep["issue_count"] == 0
    assert all(v == 0 for v in rep["counts"].values()), rep["counts"]
    assert len(rep["state_digest"]) == 64 and rep["result_digest"] == pdbg._digest({k: v for k, v in rep.items() if k != "result_digest"})
    assert list(empty.iterdir()) == [], "空 root verify 不得建目录/文件"
    ss = _ok("sessions", "--root", str(empty))
    _validate("nf-plugin-debug-sessions.schema.json", ss)
    assert ss["count"] == 0 and ss["current_count"] == 0 and ss["index_present"] is False and ss["index_digest"] is None
    assert len(ss["list_digest"]) == 64 and ss["result_digest"] == pdbg._digest({k: v for k, v in ss.items() if k != "result_digest"})
    assert list(empty.iterdir()) == []
    for extra in (("--all",), ("--replays",)):
        r = _ok("verify", "--root", str(empty), *extra)
        assert r["state"] == "current" and all(v == 0 for v in r["counts"].values())
    assert list(empty.iterdir()) == []

    _err("NF-PDBG-002", "verify", "pdbg_notfound", "--root", str(empty))
    _err("NF-PDBG-002", "verify", "--replay", "pdr_notfound", "--root", str(empty))
    _err("NF-PDBG-002", "verify", "--export", str(empty / "none.json"), "--root", str(empty))
    _err("NF-PDBG-001", "verify", "pdbg_v786_demo", "--replays", "--root", str(empty))
    _err("NF-PDBG-001", "verify", "--all", "--replays", "--root", str(empty))
    _err("NF-PDBG-001", "verify", "--replay", "not-a-replay-id", "--root", str(empty))
    _err("NF-PDBG-002", "show", "pdbg_notfound", "--root", str(empty))
    assert list(empty.iterdir()) == []

    root = tmp_path / "mixed"
    root.mkdir()
    (root / "stores").mkdir()
    (root / "stores" / "x.txt").write_bytes(b"x=1\n")
    _capture_fixture(root)
    p2 = _payload()
    p2["id"] = P2
    p2["plugin"] = {"id": "com.nf.export-assistant", "version": "1.3.0"}
    p2["created_at"] = "2026-12-19T10:05:00Z"
    pdbg.capture_session(root, p2)
    ex = _ok("export", SID, "--root", str(root))
    rA = _ok("replay", SID, "evt_0001", "--root", str(root))
    rB = _ok("replay", "evt_0006", "--session", P2, "--root", str(root))
    rep = _ok("verify", "--root", str(root))
    _validate("nf-plugin-debug-verify.schema.json", rep)
    c = rep["counts"]
    assert rep["state"] == "current" and rep["verified"] is True
    assert (c["sessions"], c["current_sessions"], c["stale_sessions"], c["invalid_sessions"]) == (2, 2, 0, 0)
    assert (c["replays"], c["current_replays"], c["stale_replays"], c["invalid_replays"]) == (2, 2, 0, 0)
    assert (c["exports"], c["current_exports"], c["stale_exports"], c["invalid_exports"]) == (1, 1, 0, 0)
    assert {it["id"] for it in rep["sessions"]} == {SID, P2}
    assert {it["id"] for it in rep["replays"]} == {rA["id"], rB["id"]}
    assert rep["exports"][0]["export_digest"] == ex["export_digest"] and rep["exports"][0]["trace_id"] == SID
    assert rep["issue_count"] == 0 and rep["issues"] == []
    assert rep["result_digest"] == pdbg._digest({k: v for k, v in rep.items() if k != "result_digest"})

    snap0 = _snap(root)
    for cmd in (("verify", "--root", str(root)), ("sessions", "--root", str(root)),
                ("show", SID, "--root", str(root)), ("timeline", SID, "--root", str(root)),
                ("verify", SID, "--root", str(root)), ("verify", "--replays", "--root", str(root)),
                ("verify", "--replay", rA["id"], "--root", str(root)), ("verify", "--export", ex["out"], "--root", str(root)),
                ("capabilities",)):
        _ok(*cmd)
    assert _snap(root) == snap0, "只读命令不得改任何文件"

    r_sess = _ok("verify", SID, "--root", str(root))
    _validate("nf-plugin-debug-verify.schema.json", r_sess)
    assert r_sess["scope"] == {"kind": "session", "target": SID}
    assert r_sess["counts"]["sessions"] == 1 and r_sess["counts"]["current_sessions"] == 1
    assert r_sess["counts"]["replays"] == 0 and r_sess["counts"]["exports"] == 0
    assert [it["id"] for it in r_sess["sessions"]] == [SID]
    r_rep = _ok("verify", "--replay", rA["id"], "--root", str(root))
    assert r_rep["scope"] == {"kind": "replay", "target": rA["id"]}
    assert r_rep["counts"]["replays"] == 1 and r_rep["counts"]["current_replays"] == 1
    assert r_rep["counts"]["sessions"] == 0 and r_rep["counts"]["exports"] == 0
    r_reps = _ok("verify", "--replays", "--root", str(root))
    assert r_reps["scope"] == {"kind": "replays", "target": None}
    assert r_reps["counts"]["replays"] == 2 and r_reps["counts"]["sessions"] == 0 and r_reps["counts"]["exports"] == 0
    r_exp = _ok("verify", "--export", ex["out"], "--root", str(root))
    assert r_exp["scope"] == {"kind": "export", "target": ex["out"]}
    assert r_exp["counts"]["exports"] == 1 and r_exp["counts"]["sessions"] == 0 and r_exp["counts"]["replays"] == 0
    assert len({rep["state_digest"], r_sess["state_digest"], r_rep["state_digest"], r_reps["state_digest"], r_exp["state_digest"]}) == 5
    assert _ok("verify", "--all", "--root", str(root))["state"] == "current"
    ex_raw = Path(ex["out"]).read_bytes()

    # 损坏 P2 trace → all invalid；其他 scope 不受影响
    p2_tp = _trace_path(root, P2)
    p2_orig = p2_tp.read_bytes()
    p2_tp.write_bytes(p2_orig + b" ")
    env = _err("NF-PDBG-003", "verify", "--root", str(root))
    rep2 = env["result"]
    _validate("nf-plugin-debug-verify.schema.json", rep2)
    assert rep2["state"] == "invalid" and rep2["counts"]["invalid_sessions"] == 1 and rep2["counts"]["current_sessions"] == 1
    assert any(i["kind"] == "invalid" and i["target"] == P2 for i in rep2["issues"]), rep2["issues"]
    _err("NF-PDBG-003", "verify", P2, "--root", str(root))
    assert _ok("verify", SID, "--root", str(root))["state"] == "current"
    # replay record 引用被篡改的 trace → replay 校验也 invalid（不信任坏 trace）
    envr = _err("NF-PDBG-003", "verify", "--replays", "--root", str(root))
    assert any(i["code"] == "replay_trace_invalid" for i in envr["result"]["issues"]), envr["result"]["issues"]
    assert _ok("verify", "--export", ex["out"], "--root", str(root))["state"] == "current"
    p2_tp.write_bytes(p2_orig)
    assert _ok("verify", "--root", str(root))["state"] == "current"

    # 损坏 export → all invalid exports；sessions/replays scope 不受影响
    exp_path = Path(ex["out"])
    exp_path.write_bytes(ex_raw + b" ")
    env = _err("NF-PDBG-003", "verify", "--root", str(root))
    rep3 = env["result"]
    assert rep3["state"] == "invalid" and rep3["counts"]["invalid_exports"] == 1 and rep3["counts"]["current_exports"] == 0
    assert any(i["kind"] == "invalid" and i["code"] == "export_not_canonical" for i in rep3["issues"]), rep3["issues"]
    _err("NF-PDBG-003", "verify", "--export", ex["out"], "--root", str(root))
    assert _ok("verify", SID, "--root", str(root))["state"] == "current"
    assert _ok("verify", "--replays", "--root", str(root))["state"] == "current"
    exp_path.write_bytes(ex_raw)
    assert _ok("verify", "--root", str(root))["state"] == "current"

    # 损坏 replay record → all invalid replays；session/export scope 不受影响
    rpB = Path(rB["record_path"])
    rpB_orig = rpB.read_bytes()
    rpB.write_bytes(rpB_orig + b" ")
    env = _err("NF-PDBG-003", "verify", "--root", str(root))
    rep4 = env["result"]
    assert rep4["state"] == "invalid" and rep4["counts"]["invalid_replays"] == 1 and rep4["counts"]["current_replays"] == 1
    _err("NF-PDBG-003", "verify", "--replays", "--root", str(root))
    _err("NF-PDBG-003", "verify", "--replay", rB["id"], "--root", str(root))
    assert _ok("verify", SID, "--root", str(root))["state"] == "current"
    assert _ok("verify", "--export", ex["out"], "--root", str(root))["state"] == "current"
    rpB.write_bytes(rpB_orig)
    final = _ok("verify", "--root", str(root))
    assert final["state"] == "current" and final["counts"]["current_sessions"] == 2 and final["counts"]["current_replays"] == 2
    assert _snap(root) == snap0


# ---------------------------------------------------------------- T13
def test_t13_cli_subprocess_json_human_help_exit_codes_no_global_env(tmp_path: Path) -> None:
    pins = _pins()
    env_before = dict(os.environ)
    site_dirs = [Path(p) for p in site.getsitepackages() if Path(p).is_dir()]
    site_before = {str(p): sorted(x.name for x in p.iterdir()) for p in site_dirs}
    root = tmp_path / "cli"
    root.mkdir()

    def sub(*args: str) -> dict:
        p = run_cli("--json", "plugin-debug", *args)
        assert p.returncode == 0, (args, p.stderr[:1000])
        e = p.envelope()
        _assert_no_secrets(p.stdout, pins)
        return e["result"]

    rec = sub("capture", str(FX / "capture.json"), "--root", str(root))
    _validate("nf-plugin-debug-record.schema.json", rec)
    assert rec["action"] == "capture" and rec["trace_digest"] == pins["trace"]["trace_digest"]
    show = sub("show", SID, "--root", str(root))
    _validate("nf-plugin-debug-view.schema.json", show)
    assert show["count"] == 6 and show["ok_count"] == 4
    tl = _ok("timeline", SID, "--root", str(root))
    _validate("nf-plugin-debug-timeline.schema.json", tl)
    assert [e["seq"] for e in tl["entries"]] == [1, 2, 3, 4, 5, 6]
    ss = _ok("sessions", "--root", str(root))
    _validate("nf-plugin-debug-sessions.schema.json", ss)
    assert ss["count"] == 1 and ss["current_count"] == 1
    ex = sub("export", SID, "--root", str(root), "--format", "json")
    _validate("nf-plugin-debug-export.schema.json", ex)
    assert ex["export_digest"] == pins["export"]["json"]["export_digest"] and Path(ex["out"]).is_file()
    vex = sub("verify", "--export", ex["out"], "--root", str(root))
    _validate("nf-plugin-debug-verify.schema.json", vex)
    assert vex["state"] == "current"
    rp = sub("replay", "evt_0001", "--root", str(root))
    _validate("nf-plugin-debug-replay.schema.json", rp)
    assert rp["status"] == "ok" and rp["replay_digest"] == pins["replay"]["evt_0001"]["replay_digest"]
    vr = sub("verify", "--root", str(root))
    _validate("nf-plugin-debug-verify.schema.json", vr)
    assert vr["state"] == "current" and vr["counts"]["sessions"] == 1 and vr["counts"]["replays"] == 1 and vr["counts"]["exports"] == 1
    caps = _ok("capabilities")
    _validate("nf-plugin-debug-capabilities.schema.json", caps)
    assert caps["count"] == 6
    # --root 放在子命令之前也可用
    p = _run_inproc(["--json", "plugin-debug", "--root", str(root), "sessions"])
    assert p.returncode == 0 and p.envelope()["result"]["count"] == 1

    rnew = sub("record", "--plugin", "com.nf.sub", "--plugin-version", "1.0.0", "--capability", "debug.echo",
               "--input", '{"value":"hi","token":"RAW_SUB_SECRET_1"}', "--output", '{"echo":"hi"}',
               "--duration-ms", "5", "--session", "pdbg_sub_demo", "--at", "2026-12-20T05:00:00Z", "--root", str(root))
    _validate("nf-plugin-debug-record.schema.json", rnew)
    assert rnew["action"] == "record" and rnew["event"]["input"] == {"value": "hi", "token": "***"}
    assert "RAW_SUB_SECRET_1" not in pdbg._json_bytes(rnew).decode("utf-8")
    rapp = sub("record", "--session", "pdbg_sub_demo", "--capability", "debug.echo", "--output", '{"echo":2}',
               "--duration-ms", "1", "--at", "2026-12-20T05:00:01Z", "--root", str(root))
    assert rapp["action"] == "append" and rapp["event"]["seq"] == 2 and rapp["event"]["id"] == "evt_0002"
    assert _ok("verify", "--root", str(root))["state"] == "current"

    h = run_cli("plugin-debug", "show", SID, "--root", str(root))
    assert h.returncode == 0, h.stderr
    _assert_no_secrets(h.stdout + h.stderr, pins)
    for tok in ("plugin-debug show", "capability=text.stats", "status=ok", "duration_ms=12", "***", "safe-visible",
                "status=error", "error=", "view_digest:", "result_digest:"):
        assert tok in h.stdout, tok
    h = run_cli("plugin-debug", "timeline", SID, "--root", str(root))
    assert h.returncode == 0, h.stderr
    _assert_no_secrets(h.stdout + h.stderr, pins)
    for tok in ("plugin-debug timeline", "capability=collection.filter", "duration_ms=31", "input_digest=", "***"):
        assert tok in h.stdout, tok
    h = run_cli("plugin-debug", "export", SID, "--root", str(root), "--out", str(tmp_path / "human.json"))
    assert h.returncode == 0, h.stderr
    _assert_no_secrets(h.stdout + h.stderr, pins)
    for tok in ("plugin-debug export", "export_digest:", "NF-PLUGIN-DEBUG-EXPORT/1", "out: "):
        assert tok in h.stdout, tok
    _ok("verify", "--export", str(tmp_path / "human.json"), "--root", str(root))
    h = run_cli("plugin-debug", "replay", SID, "evt_0001", "--root", str(root))
    assert h.returncode == 0, h.stderr
    _assert_no_secrets(h.stdout + h.stderr, pins)
    for tok in ("plugin-debug replay", "status=ok", "replay_digest=", "product_unchanged=true", "handler=text.stats",
                "read_only=true", "record_digest="):
        assert tok in h.stdout, tok
    h = run_cli("plugin-debug", "verify", "--root", str(root))
    assert h.returncode == 0, h.stderr
    for tok in ("plugin-debug verify [all]", "state=current", "valid=true", "verified=true", "state_digest:"):
        assert tok in h.stdout, tok
    h = _run_inproc(["plugin-debug", "sessions", "--root", str(root)])
    assert h.returncode == 0 and "state=current" in h.stdout and "pdbg_v786_demo" in h.stdout and "count=2" in h.stdout
    h = _run_inproc(["plugin-debug", "capabilities"])
    assert h.returncode == 0
    for name in ("debug.echo", "text.stats", "json.canonicalize", "collection.filter"):
        assert name in h.stdout and "read_only=true" in h.stdout
    h = _run_inproc(["plugin-debug", "record", "--plugin", "com.nf.sub.h", "--plugin-version", "1.0.0",
                     "--capability", "text.stats", "--input", '{"text":"hi"}', "--output", '{"chars":2}',
                     "--duration-ms", "2", "--session", "pdbg_sub_human", "--root", str(root)])
    assert h.returncode == 0 and "plugin-debug record:" in h.stdout and "action=record" in h.stdout

    hp = run_cli("plugin-debug", "--help")
    assert hp.returncode == 0
    for s in SUBCOMMANDS:
        assert s in hp.stdout, s
    needles = {"record": ("--capability", "--input", "--output", "--duration-ms", "--session", "--event-id", "--payload"),
               "capture": ("--session",), "timeline": ("--session",), "show": (),
               "export": ("--out", "--format", "--jsonl"),
               "replay": ("--session", "--event", "--by"), "verify": ("--export", "--replay", "--replays", "--all"),
               "sessions": (), "capabilities": ()}
    for s, toks in needles.items():
        hh = run_cli("plugin-debug", s, "--help") if s in ("record", "export", "verify", "replay") \
            else _run_inproc(["plugin-debug", s, "--help"])
        assert hh.returncode == 0, (s, hh.stderr)
        for t in toks:
            assert t in hh.stdout, (s, t)
    top = run_cli("--help")
    assert top.returncode == 0 and all(k in top.stdout for k in (
        "plugin-debug", "data-source", "style-pack", "domain-scaffold", "schema-gen", "recipe-pack", "extension-update"))

    assert _run_inproc(["plugin-debug"]).returncode == 2
    assert _run_inproc(["plugin-debug", "no-such-subcommand"]).returncode == 2
    assert _run_inproc(["plugin-debug", "show"]).returncode == 2
    pe = run_cli("--json", "plugin-debug", "show", "pdbg_notfound", "--root", str(root))
    assert pe.returncode == 3
    ee = pe.envelope()
    assert ee["error"]["code"] == "NF-PDBG-002" and ee["result"] is None, ee
    pe = run_cli("--json", "plugin-debug", "record", "--plugin", "com.nf.sub", "--plugin-version", "1.0.0",
                 "--capability", "text.stats", "--status", "error", "--session", "pdbg_sub_err", "--root", str(root))
    assert pe.returncode == 2, pe.stderr
    ee = pe.envelope()
    assert ee["error"]["code"] == "NF-PDBG-001" and ee["result"] is None
    assert not _trace_path(root, "pdbg_sub_err").exists(), "缺 error 文本的 record 必须零写"
    pe = run_cli("--json", "plugin-debug", "show", SID, "--root", str(root), "--reveal")
    assert pe.returncode == 2
    ee = pe.envelope()
    assert ee["error"]["code"] == "NF-E-003" and ee["result"] is None
    _assert_no_secrets(pe.stdout + pe.stderr, pins)
    hp2 = run_cli("plugin-debug", "show", SID, "--root", str(root), "--reveal")
    assert hp2.returncode == 2 and "NF-E-003" in hp2.stderr and "Traceback" not in hp2.stderr
    _assert_no_secrets(hp2.stdout + hp2.stderr, pins)

    # 篡改 trace：human 报错码清晰、无 Traceback；JSON error.result 为 verify 报告
    tpath = _trace_path(root)
    t_orig = tpath.read_bytes()
    tpath.write_bytes(t_orig + b" ")
    ph = run_cli("plugin-debug", "show", SID, "--root", str(root))
    assert ph.returncode == 3 and "NF-PDBG-003" in ph.stderr and "Traceback" not in ph.stderr
    pj = run_cli("--json", "plugin-debug", "verify", "--root", str(root))
    assert pj.returncode == 3
    ej = pj.envelope()
    assert ej["error"]["code"] == "NF-PDBG-003"
    _validate("nf-plugin-debug-verify.schema.json", ej["result"])
    assert ej["result"]["state"] == "invalid"
    tpath.write_bytes(t_orig)
    assert _run_inproc(["plugin-debug", "verify", "--root", str(root)]).returncode == 0

    assert dict(os.environ) == env_before, "CLI 子进程/进程内命令不得修改父进程环境"
    assert {str(p): sorted(x.name for x in p.iterdir()) for p in site_dirs} == site_before, "不得写 site-packages"
    assert _product_snap(root) == {}


# ---------------------------------------------------------------- T14
def test_t14_performance_regression_hygiene_scope(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "perf"
    root.mkdir()
    (root / "product.dat").write_bytes(b"x" * 1024)
    pins = _pins()
    t0 = time.perf_counter()
    rec = _capture_fixture(root)
    t_capture = time.perf_counter() - t0
    t0 = time.perf_counter()
    show = _ok("show", SID, "--root", str(root))
    t_show = time.perf_counter() - t0
    t0 = time.perf_counter()
    ex = _ok("export", SID, "--root", str(root), "--format", "jsonl")
    t_export = time.perf_counter() - t0
    t0 = time.perf_counter()
    rp = _ok("replay", "evt_0001", "--root", str(root))
    t_replay = time.perf_counter() - t0
    t0 = time.perf_counter()
    vr = _ok("verify", "--root", str(root))
    t_verify = time.perf_counter() - t0
    assert rec["event_count"] == 6 and show["count"] == 6 and ex["count"] == 6 and ex["format"] == "jsonl"
    assert rp["status"] == "ok" and rp["replay_digest"] == pins["replay"]["evt_0001"]["replay_digest"]
    assert vr["state"] == "current" and vr["counts"]["sessions"] == 1 and vr["counts"]["replays"] == 1
    perf_results.append(perf_gate.check_samples("v7_86_e2e.t_capture.max", budget_ms=2000.0, metric="max", samples_ms=[(t_capture) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_86_e2e.t_show.max", budget_ms=1000.0, metric="max", samples_ms=[(t_show) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_86_e2e.t_export.max", budget_ms=1000.0, metric="max", samples_ms=[(t_export) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_86_e2e.t_replay.max", budget_ms=1500.0, metric="max", samples_ms=[(t_replay) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_86_e2e.t_verify.max", budget_ms=1500.0, metric="max", samples_ms=[(t_verify) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    for _ in range(10):
        _ok("show", SID, "--root", str(root))
    avg = (time.perf_counter() - t0) / 10.0
    perf_results.append(perf_gate.check_samples("v7_86_e2e.avg.max", budget_ms=300.0, metric="max", samples_ms=[(avg) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    for _ in range(10):
        pdbg.verify_store(root)
    avg_v = (time.perf_counter() - t0) / 10.0
    perf_results.append(perf_gate.check_samples("v7_86_e2e.avg_v.max", budget_ms=500.0, metric="max", samples_ms=[(avg_v) * 1000.0], environment=_perf_env))

    ds = run_cli("--json", "data-source", "list", "--root", str(tmp_path / "ds-root"))
    assert ds.returncode == 0, ds.stderr
    assert ds.envelope()["result"]["schema"] == "nf-data-source-list/1"
    sp = run_cli("--json", "style-pack", "list", "--root", str(tmp_path / "sp-root"))
    assert sp.returncode == 0, sp.stderr
    assert sp.envelope()["result"]["schema"] == "nf-style-pack-list/1"
    dsc = run_cli("--json", "domain-scaffold", "templates")
    assert dsc.returncode == 0, dsc.stderr
    assert dsc.envelope()["result"]["schema"] == "nf-domain-scaffold-templates/1"
    sg = run_cli("schema-gen", "--help")
    assert sg.returncode == 0 and "validate" in sg.stdout
    top = run_cli("--help")
    assert top.returncode == 0 and all(k in top.stdout for k in (
        "plugin-debug", "data-source", "style-pack", "schema-gen", "domain-scaffold"))

    texts = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, PLAN_DOC, CODES_FILE]
    texts += sorted(SCHEMA_ROOT.glob("*.json"))
    texts += sorted(p for p in FX.rglob("*") if p.is_file())
    for p in texts:
        raw = p.read_bytes()
        assert not raw.startswith(BOM), p
        assert b"\r" not in raw, p
        raw.decode("utf-8")
        assert raw.endswith(NL), p
    hyg = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "app/tests/test_text_hygiene.py", "-q"],
                         cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, check=False)
    assert hyg.returncode == 0, (hyg.stdout.decode("utf-8", "replace")[-1500:], hyg.stderr.decode("utf-8", "replace")[-600:])

    assert sorted(p.name for p in SCHEMA_ROOT.glob("*")) == sorted(SCHEMA_FILES)
    assert sorted(p.relative_to(FX).as_posix() for p in FX.rglob("*") if p.is_file()) == ["capture.json", "examples.json"]
    assert not (REPO / "undefined").exists()
    for root_dir in (FX, SCHEMA_ROOT, CLI_DIR / "nf_app"):
        assert not list(root_dir.rglob("*.nf-tmp")), root_dir
        assert not list(root_dir.rglob("*.tmp")), root_dir
    assert not list((CLI_DIR / "nf_app").rglob(".nf-pdbg-*"))
    assert MODULE.is_file() and CMD_MODULE.is_file() and TEST_FILE.is_file()
    perf_gate.enforce(perf_results)
