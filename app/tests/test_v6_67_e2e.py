"""V6-67 外部命令步骤桥（nf-external-command/1）e2e：14 道。

运行：python -X utf8 -m pytest app/tests/test_v6_67_e2e.py -q
覆盖：schema/夹具/validate；默认 disabled 拒绝；显式 enable/disable 零写与按人按 at 留痕、改命令须重新 enable；
有效 run（stdin/stdout 过 schema、直接 argv spawn）；坏 stdin 零 spawn；坏 stdout JSON；输出 schema 不符路径；
非零退出定位；超时 kill；路径边界（声明 + --path traversal/绝对/白名单 + cwd）；无 shell 元字符字面传递；
缺失可执行/摘要篡改/状态篡改/未知 id 定位；生产单 order show 只读可见与 list --order-id；性能/文档 §61/§10/回归。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import jsonschema
import pytest
import perf_gate

REPO = Path(__file__).resolve().parents[2]
CLI_DIR = REPO / "app" / "cli"
SCHEMA_DIR = REPO / "app" / "schema" / "external-command"
FX = REPO / "app" / "fixtures" / "external-command"
sys.path.insert(0, str(CLI_DIR))

from nf_app import external_command as ec  # noqa: E402
from nf_app.canonical import digest_excluding  # noqa: E402
from nf_app.errors import error_info  # noqa: E402


# --------------------------------------------------------------------------- helpers

def fixture(name: str, kind: str = "valid") -> dict:
    return json.loads((FX / kind / (name + ".json")).read_text(encoding="utf-8"))


def schema(stem: str) -> dict:
    return json.loads((SCHEMA_DIR / (stem + ".schema.json")).read_text(encoding="utf-8"))


def assert_schema(stem: str, doc: dict) -> None:
    s = schema(stem)
    jsonschema.Draft202012Validator.check_schema(s)
    errs = list(jsonschema.Draft202012Validator(s).iter_errors(doc))
    assert errs == [], (stem, [(list(e.absolute_path), e.message) for e in errs][:5])


def mutate(doc: dict, **kw) -> dict:
    d = copy.deepcopy(doc)
    d.pop("command_digest", None)
    d.update(kw)
    return d


def make_root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    (root / "tools").mkdir(parents=True)
    (root / "inputs").mkdir()
    (root / "outputs").mkdir()
    (root / "docs").mkdir()
    shutil.copy(FX / "tools" / "step_tool.py", root / "tools" / "step_tool.py")
    (root / "inputs" / "a.txt").write_text("alpha", encoding="utf-8")
    (root / "docs" / "notes.txt").write_text("not allowed", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("outside", encoding="utf-8")
    return root


def install(root: Path, doc: dict) -> dict:
    norm = ec.validate_manifest(doc, root)
    dest = root / "external-commands" / (norm["id"] + ".json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(norm, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return norm


def enable(root: Path, cid: str, *, by: str = "alice", reason: str = "e2e fixture", at: str | None = "2026-12-18T08:00:00Z") -> dict:
    return ec.enable_command(root, cid, by=by, reason=reason, at=at, confirm=True)


def install_enabled(root: Path, doc: dict, **kw) -> dict:
    norm = install(root, doc)
    enable(root, norm["id"], **kw)
    return norm


def run_cli(root: Path, *args: str, json_mode: bool = True):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(CLI_DIR)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = [sys.executable, "-X", "utf8", "-m", "nf_app", "external-command", *args] + (["--json"] if json_mode else [])
    proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", env=env)
    envl = None
    if json_mode and proc.stdout.strip():
        lines = proc.stdout.strip().splitlines()
        assert len(lines) == 1, "external-command --json 必须是单行信封: %r" % proc.stdout[:400]
        envl = json.loads(lines[0])
        assert set(envl) == {"ok", "exit", "result", "error"}, envl
        assert envl["exit"] == proc.returncode, (envl["exit"], proc.returncode)
        assert envl["ok"] is (proc.returncode == 0), envl
    return proc, envl


def run_nf(root: Path, *args: str, json_mode: bool = True):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(CLI_DIR)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = [sys.executable, "-X", "utf8", "-m", "nf_app", *args] + (["--json"] if json_mode else [])
    proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", env=env)
    envl = json.loads(proc.stdout.strip()) if json_mode and proc.stdout.strip() else None
    return proc, envl


def assert_err(envl, code: str, path: str | None = None, exit_code: int | None = None) -> dict:
    assert envl is not None and envl["ok"] is False and envl["error"], envl
    err = envl["error"]
    assert err["code"] == code, (err, code)
    assert err.get("message") and err.get("fix"), err
    if path is not None:
        assert err.get("path") == path, (err.get("path"), path)
    if exit_code is not None:
        assert envl["exit"] == exit_code, envl["exit"]
    return err


def snapshot(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def run_files(root: Path) -> list[Path]:
    d = root / "external-command-runs"
    return sorted(d.glob("*.json")) if d.is_dir() else []


SENTINEL_DOC = fixture("sentinel")


# 1 manifest schema：闭合 + 夹具 + validate 路径/错误码 + help
def test_q01_manifest_schema_closed_fixtures_validate(tmp_path):
    for stem in ("nf-external-command", "nf-external-command-state", "nf-external-command-run", "nf-external-command-list"):
        s = schema(stem)
        jsonschema.Draft202012Validator.check_schema(s)
        assert s["$schema"].endswith("2020-12/schema"), stem
        assert s["additionalProperties"] is False, stem
    ms = schema("nf-external-command")
    assert ms["properties"]["schema"] == {"const": "nf-external-command/1"}
    assert ms["properties"]["enabled"] == {"const": False}
    assert ms["properties"]["confirmation_level"]["enum"] == ["none", "explicit"]
    assert set(ms["required"]) == {"schema", "id", "name", "argv", "cwd", "stdin_schema", "stdout_schema", "timeout_ms",
                                   "allowed_paths", "confirmation_level", "order_ids", "enabled", "command_digest"}
    assert "description" not in ms["required"]
    for name in ("basic", "full", "sentinel"):
        raw = fixture(name)
        norm = ec.validate_manifest(raw, tmp_path)
        assert norm == raw, name
        assert_schema("nf-external-command", raw)
    # validate CLI：valid 夹具通过，digest 确定性
    root = make_root(tmp_path)
    for name in ("basic", "full", "sentinel"):
        proc, envl = run_cli(root, "validate", "--file", str(FX / "valid" / (name + ".json")))
        assert proc.returncode == 0 and envl["ok"] is True, proc.stderr
        res = envl["result"]
        assert res["schema"] == "nf-external-command-validate/1" and res["valid"] is True
        assert res["command_digest"] == res["manifest"]["command_digest"] == fixture(name)["command_digest"]
        assert_schema("nf-external-command", res["manifest"])
    # invalid 夹具逐项给 code+path；EXPECTED.json 是期望真源
    expected = json.loads((FX / "invalid" / "EXPECTED.json").read_text(encoding="utf-8"))
    assert len(expected) >= 12
    for fname, want in expected.items():
        with pytest.raises(ec.ExternalCommandError) as ei:
            ec.validate_manifest_file(FX / "invalid" / fname, root)
        exc = ei.value
        assert (exc.code, exc.path) == (want["code"], want["path"]), (fname, exc.code, exc.path, want)
        assert exc.message and exc.fix
    proc, envl = run_cli(root, "validate", "--file", str(FX / "invalid" / "argv_string.json"))
    assert_err(envl, "NF-EXTC-001", "$.argv", exit_code=1)
    proc, envl = run_cli(root, "validate", "--file", str(FX / "invalid" / "cwd_traversal.json"))
    assert_err(envl, "NF-EXTC-004", "$.cwd", exit_code=1)
    # help 列全 7 个子命令；run help 有 --stdin/--path/--confirm/--reason
    env = dict(os.environ, PYTHONPATH=str(CLI_DIR), PYTHONUTF8="1")
    proc = subprocess.run([sys.executable, "-X", "utf8", "-m", "nf_app", "external-command", "--help"],
                          capture_output=True, text=True, encoding="utf-8", env=env)
    for word in ("validate", "save", "enable", "disable", "list", "show", "run"):
        assert word in proc.stdout, word
    proc = subprocess.run([sys.executable, "-X", "utf8", "-m", "nf_app", "external-command", "run", "--help"],
                          capture_output=True, text=True, encoding="utf-8", env=env)
    for word in ("--stdin", "--path", "--confirm", "--reason", "--id"):
        assert word in proc.stdout, word


# 2 默认 disabled：run 拒绝、零 spawn 零写；manifest 不得 enabled=true
def test_q02_default_disabled_denies_without_spawn(tmp_path):
    root = make_root(tmp_path)
    install(root, fixture("basic"))
    before = snapshot(root)
    proc, envl = run_cli(root, "run", "--id", "ec_echo", "--stdin", '{"value":"hi"}', "--confirm", "--reason", "try")
    err = assert_err(envl, "NF-EXTC-020", "$.enabled", exit_code=3)
    assert "disabled" in err["message"] and "enable" in err["fix"]
    assert snapshot(root) == before, "disabled 拒绝必须零写"
    assert not run_files(root) and not (root / "tools" / "ran.txt").exists()
    # 清单 enabled=true 被拒（只能走 enable 命令）
    with pytest.raises(ec.ExternalCommandError) as ei:
        ec.validate_manifest(mutate(fixture("basic"), enabled=True), root)
    assert ei.value.code == "NF-EXTC-001" and ei.value.path == "$.enabled"
    # list/show 显示默认关闭
    proc, envl = run_cli(root, "list")
    assert proc.returncode == 0 and envl["result"]["count"] == 1
    c = envl["result"]["commands"][0]
    assert c["id"] == "ec_echo" and c["enabled"] is False and c["enable_status"] == "disabled"
    assert c["enabled_by"] is None and c["order_ids"] == []
    assert_schema("nf-external-command-list", envl["result"])
    proc, envl = run_cli(root, "show", "--id", "ec_echo")
    assert proc.returncode == 0 and envl["result"]["enabled"] is False and envl["result"]["enable_status"] == "disabled"


# 3 enable/disable 显式：缺 confirm/reason/by 零写；记启用人与 at；改命令须重新 enable
def test_q03_enable_disable_explicit_and_command_change_requires_reenable(tmp_path):
    root = make_root(tmp_path)
    install(root, fixture("basic"))
    snap0 = snapshot(root)
    proc, envl = run_cli(root, "enable", "--id", "ec_echo", "--by", "alice", "--reason", "r")
    assert_err(envl, "NF-EXTC-010", exit_code=3)
    proc, envl = run_cli(root, "enable", "--id", "ec_echo", "--by", "alice", "--confirm")
    assert_err(envl, "NF-EXTC-011", exit_code=3)
    proc, envl = run_cli(root, "enable", "--id", "ec_echo", "--reason", "r", "--confirm")
    assert_err(envl, "NF-EXTC-012", exit_code=3)
    assert snapshot(root) == snap0, "缺 confirm/reason/by 的 enable 必须零写"
    assert not (root / "external-command-state").exists()
    proc, envl = run_cli(root, "enable", "--id", "ec_echo", "--by", "alice", "--reason", "run fixture", "--at", "2026-12-18T08:01:02Z", "--confirm")
    assert proc.returncode == 0 and envl["ok"] is True, proc.stderr
    res = envl["result"]
    assert res["enabled"] is True and res["enable_status"] == "enabled" and res["already"] is False
    assert res["enabled_by"] == "alice" and res["enabled_at"] == "2026-12-18T08:01:02Z" and res["enable_reason"] == "run fixture"
    state = json.loads((root / "external-command-state" / "ec_echo.json").read_text(encoding="utf-8"))
    assert_schema("nf-external-command-state", state)
    assert state["state_digest"] == digest_excluding(state, ["state_digest"])
    assert state == res["state"]
    # 同参数重复 enable 幂等 already=true
    proc, envl = run_cli(root, "enable", "--id", "ec_echo", "--by", "alice", "--reason", "run fixture", "--at", "2026-12-18T08:01:02Z", "--confirm")
    assert proc.returncode == 0 and envl["result"]["already"] is True
    # list/show 可见启用人与 at
    proc, envl = run_cli(root, "list")
    c = envl["result"]["commands"][0]
    assert c["enabled"] is True and c["enabled_by"] == "alice" and c["enabled_at"] == "2026-12-18T08:01:02Z"
    proc, envl = run_cli(root, "show", "--id", "ec_echo")
    assert envl["result"]["enabled"] is True and envl["result"]["enabled_by"] == "alice"
    # disable 也须 confirm/reason/by；缺则零写
    snap1 = snapshot(root)
    proc, envl = run_cli(root, "disable", "--id", "ec_echo", "--by", "bob", "--reason", "done")
    assert_err(envl, "NF-EXTC-010", exit_code=3)
    proc, envl = run_cli(root, "disable", "--id", "ec_echo", "--by", "bob", "--confirm")
    assert_err(envl, "NF-EXTC-011", exit_code=3)
    assert snapshot(root) == snap1
    proc, envl = run_cli(root, "disable", "--id", "ec_echo", "--by", "bob", "--reason", "pause", "--at", "2026-12-18T08:02:00Z", "--confirm")
    assert proc.returncode == 0 and envl["result"]["enabled"] is False and envl["result"]["disabled_by"] == "bob"
    assert envl["result"]["disabled_at"] == "2026-12-18T08:02:00Z"
    assert envl["result"]["enabled_by"] == "alice", "disable 保留原启用人/at 审计字段"
    proc, envl = run_cli(root, "run", "--id", "ec_echo", "--stdin", '{"value":"hi"}', "--confirm", "--reason", "try")
    assert_err(envl, "NF-EXTC-020", "$.enabled", exit_code=3)
    # 重新 enable；改 argv（参数）→ command_digest 变 → 旧启用失效 → 必须重新 enable
    enable(root, "ec_echo")
    basic = fixture("basic")
    install(root, mutate(basic, argv=["python", "step_tool.py", "echo", "extra"]))
    proc, envl = run_cli(root, "show", "--id", "ec_echo")
    assert envl["result"]["enabled"] is False and envl["result"]["enable_status"] == "command_changed_re_enable_required"
    proc, envl = run_cli(root, "run", "--id", "ec_echo", "--stdin", '{"value":"hi"}', "--confirm", "--reason", "try")
    err = assert_err(envl, "NF-EXTC-020", "$.enabled", exit_code=3)
    assert "重新 enable" in err["message"] + err["fix"] or "re-enable" in err["message"] or "command_changed" in err["message"]
    assert not run_files(root)
    enable(root, "ec_echo", reason="re-enable after argv change")
    proc, envl = run_cli(root, "run", "--id", "ec_echo", "--stdin", '{"value":"hi"}', "--confirm", "--reason", "try")
    assert proc.returncode == 0 and envl["result"]["output"]["args"] == ["extra"]
    # 仅改 order_ids 不改 command_digest → 不使旧启用失效
    install(root, mutate(basic, argv=["python", "step_tool.py", "echo", "extra"], order_ids=["po_demo-0001"]))
    proc, envl = run_cli(root, "show", "--id", "ec_echo")
    assert envl["result"]["enabled"] is True and envl["result"]["enable_status"] == "enabled"
    assert envl["result"]["manifest"]["order_ids"] == ["po_demo-0001"]


# 4 有效 run：stdin/stdout 过 schema；直接 argv spawn；结果字段/run 记录/digest
def test_q04_valid_run_schema_roundtrip_and_run_record(tmp_path):
    root = make_root(tmp_path)
    norm = install_enabled(root, fixture("basic"))
    proc, envl = run_cli(root, "run", "--id", "ec_echo", "--stdin", '{"value":"hello"}', "--confirm", "--reason", "e2e",
                         "--by", "tester", "--at", "2026-12-18T08:03:04Z", "--path", "tools/step_tool.py")
    assert proc.returncode == 0 and envl["ok"] is True, proc.stderr
    rec = envl["result"]
    assert_schema("nf-external-command-run", rec)
    assert rec["schema"] == "nf-external-command-run/1" and rec["command_id"] == "ec_echo"
    assert rec["command_digest"] == norm["command_digest"] and rec["argv"] == norm["argv"]
    assert rec["exit_code"] == 0 and rec["timed_out"] is False and rec["ok"] is True and rec["status"] == "succeeded"
    assert isinstance(rec["duration_ms"], int) and rec["duration_ms"] >= 0
    assert rec["output"] == {"ok": True, "echo": {"value": "hello"}, "args": [], "cwd_name": "tools"}
    raw_stdout = json.dumps(rec["output"], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    assert rec["stdout_digest"] == hashlib.sha256(raw_stdout).hexdigest()
    assert rec["stderr_excerpt"] == "" and rec["stderr_digest"] == hashlib.sha256(b"").hexdigest()
    assert rec["paths"] == ["tools/step_tool.py"] and rec["cwd"] == "tools"
    assert rec["confirmed"] is True and rec["confirmation_reason"] == "e2e" and rec["by"] == "tester"
    assert rec["started_at"] == "2026-12-18T08:03:04Z" and rec["error"] is None
    assert rec["run_digest"] == digest_excluding(rec, ["run_id", "run_digest"])
    assert rec["run_id"] == "ecr_" + rec["run_digest"][:16]
    files = run_files(root)
    assert len(files) == 1 and files[0].name == rec["run_id"] + ".json"
    stored = json.loads(files[0].read_text(encoding="utf-8"))
    assert stored == rec
    # human 输出可读
    proc, _ = run_cli(root, "run", "--id", "ec_echo", "--stdin", '{"value":"again"}', "--confirm", "--reason", "human", json_mode=False)
    assert proc.returncode == 0 and "external command run OK" in proc.stdout and "stdout_digest=" in proc.stdout and "output=" in proc.stdout
    # 缺 confirm / reason 的 explicit 运行：拒绝、零写
    snap = snapshot(root)
    proc, envl = run_cli(root, "run", "--id", "ec_echo", "--stdin", '{"value":"x"}', "--reason", "no confirm")
    assert_err(envl, "NF-EXTC-021", "$.confirm", exit_code=3)
    proc, envl = run_cli(root, "run", "--id", "ec_echo", "--stdin", '{"value":"x"}', "--confirm")
    assert_err(envl, "NF-EXTC-022", "$.reason", exit_code=3)
    assert snapshot(root) == snap and len(run_files(root)) == 2


# 5 坏 stdin：非法 JSON / 不符 stdin_schema → 零 spawn、零写，path 定位
def test_q05_bad_stdin_json_or_schema_no_spawn(tmp_path):
    root = make_root(tmp_path)
    doc = mutate(SENTINEL_DOC, id="ec_sentinel_in", name="Sentinel with stdin schema",
                 stdin_schema=fixture("basic")["stdin_schema"])
    install_enabled(root, doc)
    before = snapshot(root)
    assert not (root / "tools" / "ran.txt").exists()
    proc, envl = run_cli(root, "run", "--id", "ec_sentinel_in", "--stdin", '{"value":7}', "--confirm", "--reason", "bad schema")
    err = assert_err(envl, "NF-EXTC-024", "$.value", exit_code=1)
    assert "stdin_schema" in err["message"] and "$.value" in err["fix"] and "未 spawn" in err["fix"]
    assert not (root / "tools" / "ran.txt").exists() and snapshot(root) == before, "stdin schema 失败必须零 spawn 零写"
    proc, envl = run_cli(root, "run", "--id", "ec_sentinel_in", "--stdin", "{}", "--confirm", "--reason", "missing value")
    err = assert_err(envl, "NF-EXTC-024", "$.value", exit_code=1)
    assert not (root / "tools" / "ran.txt").exists() and snapshot(root) == before
    proc, envl = run_cli(root, "run", "--id", "ec_sentinel_in", "--stdin", "not-json{", "--confirm", "--reason", "bad json")
    assert_err(envl, "NF-EXTC-023", "$", exit_code=1)
    assert not (root / "tools" / "ran.txt").exists() and snapshot(root) == before
    assert run_files(root) == []
    # 模块直调同样拒绝（零 spawn）
    with pytest.raises(ec.ExternalCommandError) as ei:
        ec.run_command(root, "ec_sentinel_in", {"value": 7}, confirm=True, reason="x")
    assert ei.value.code == "NF-EXTC-024" and ei.value.path == "$.value" and ei.value.result is None
    assert not (root / "tools" / "ran.txt").exists() and snapshot(root) == before


# 6 坏 stdout JSON：失败可定位（code/path/fix）、stdout_digest、run 记录落盘
def test_q06_bad_stdout_json_failure_localized(tmp_path):
    root = make_root(tmp_path)
    install_enabled(root, mutate(fixture("basic"), id="ec_badjson", name="Bad JSON stdout",
                                 argv=["python", "step_tool.py", "badjson"]))
    proc, envl = run_cli(root, "run", "--id", "ec_badjson", "--stdin", '{"value":"x"}', "--confirm", "--reason", "bad stdout")
    err = assert_err(envl, "NF-EXTC-043", "$.stdout", exit_code=1)
    assert "stdout" in err["message"] and "JSON" in err["message"]
    rec = envl["result"]
    assert_schema("nf-external-command-run", rec)
    assert rec["status"] == "bad_stdout_json" and rec["ok"] is False and rec["exit_code"] == 0
    assert rec["stdout_digest"] == hashlib.sha256(b"not-json{").hexdigest()
    assert "not-json{" in rec["stdout_excerpt"]
    assert rec["error"]["code"] == "NF-EXTC-043" and rec["error"]["path"] == "$.stdout" and rec["error"]["fix"]
    files = run_files(root)
    assert len(files) == 1
    stored = json.loads(files[0].read_text(encoding="utf-8"))
    assert stored == rec and stored["run_digest"] == digest_excluding(stored, ["run_id", "run_digest"])


# 7 输出 schema 不符：error.path 给首个失败位置，result 带 output 与 digest
def test_q07_output_schema_invalid_reports_path(tmp_path):
    root = make_root(tmp_path)
    install_enabled(root, mutate(fixture("basic"), id="ec_badschema", name="Bad schema stdout",
                                 argv=["python", "step_tool.py", "badschema"]))
    proc, envl = run_cli(root, "run", "--id", "ec_badschema", "--stdin", '{"value":"x"}', "--confirm", "--reason", "bad schema")
    err = assert_err(envl, "NF-EXTC-044", "$.echo.value", exit_code=1)
    assert "stdout_schema" in err["message"] and "$.echo.value" in err["fix"]
    rec = envl["result"]
    assert_schema("nf-external-command-run", rec)
    assert rec["status"] == "output_schema_invalid" and rec["ok"] is False
    assert rec["output"]["echo"]["value"] == 123
    assert rec["error"]["code"] == "NF-EXTC-044" and rec["error"]["path"] == "$.echo.value"
    assert rec["stdout_digest"] == hashlib.sha256(
        json.dumps(rec["output"], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    assert len(run_files(root)) == 1


# 8 非零退出：exit_code/stderr_excerpt/run 记录 + NF-EXTC-042 定位
def test_q08_nonzero_exit_failure_localized(tmp_path):
    root = make_root(tmp_path)
    install_enabled(root, mutate(fixture("basic"), id="ec_fail", name="Failing step",
                                 argv=["python", "step_tool.py", "fail", "7", "disk full"],
                                 stdin_schema={"type": "object"},
                                 stdout_schema={"type": "object"}, timeout_ms=5000))
    proc, envl = run_cli(root, "run", "--id", "ec_fail", "--stdin", '{"value":"x"}', "--confirm", "--reason", "fail case")
    err = assert_err(envl, "NF-EXTC-042", "$.exit_code", exit_code=1)
    assert "exit=7" in err["message"] and "disk full" in err["message"]
    rec = envl["result"]
    assert_schema("nf-external-command-run", rec)
    assert rec["status"] == "nonzero_exit" and rec["ok"] is False and rec["exit_code"] == 7
    assert rec["stderr_excerpt"] == "boom: disk full"
    assert rec["stderr_digest"] == hashlib.sha256(b"boom: disk full\n").hexdigest()
    assert rec["error"]["code"] == "NF-EXTC-042" and rec["error"]["path"] == "$.exit_code" and rec["error"]["fix"]
    files = run_files(root)
    assert len(files) == 1 and json.loads(files[0].read_text(encoding="utf-8")) == rec


# 9 超时：kill 子进程、有界时长、NF-EXTC-045 + 记录 timed_out
def test_q09_timeout_kills_process_and_records(tmp_path):
    root = make_root(tmp_path)
    install_enabled(root, mutate(fixture("basic"), id="ec_slow", name="Slow step",
                                 argv=["python", "step_tool.py", "sleep", "5"],
                                 stdin_schema={"type": "object"}, stdout_schema={"type": "object"}, timeout_ms=300))
    t0 = time.perf_counter()
    proc, envl = run_cli(root, "run", "--id", "ec_slow", "--stdin", '{"value":"x"}', "--confirm", "--reason", "timeout case")
    elapsed = time.perf_counter() - t0
    err = assert_err(envl, "NF-EXTC-045", "$.timeout_ms", exit_code=1)
    assert "timeout_ms=300" in err["message"] and "kill" in err["message"]
    timeout_check = perf_gate.measure(lambda: [elapsed], [
        {"id": "v6_67.timeout_kill.elapsed", "budget_ms": 3500.0, "metric": "sum"},
    ], unit="s", max_rounds=1)[0]
    perf_gate.enforce([timeout_check])
    rec = envl["result"]
    assert_schema("nf-external-command-run", rec)
    assert rec["status"] == "timeout" and rec["timed_out"] is True and rec["ok"] is False
    assert rec["timeout_ms"] == 300 and 250 <= rec["duration_ms"] < 3000
    assert rec["error"]["code"] == "NF-EXTC-045" and rec["error"]["path"] == "$.timeout_ms"
    assert len(run_files(root)) == 1


# 10 路径边界：声明拒绝 traversal/绝对/越界；--path 在 allowed_paths 前拒 traversal/绝对，越 root/未授权都零 spawn
def test_q10_path_boundaries_and_traversal_denied_before_spawn(tmp_path):
    root = make_root(tmp_path)
    basic = fixture("basic")
    for bad in ("cwd_traversal", "cwd_not_in_allowed", "allowed_absolute", "allowed_allwild"):
        with pytest.raises(ec.ExternalCommandError) as ei:
            ec.validate_manifest(fixture(bad, "invalid"), root)
        assert ei.value.code == "NF-EXTC-004" and ei.value.path in ("$.cwd", "$.allowed_paths[0]")
    for kw in ({"cwd": "C:/Windows"}, {"cwd": "/etc"}, {"cwd": "tools\\..\\inputs"},
               {"allowed_paths": ["tools/../../etc"]}, {"allowed_paths": ["/abs"]}):
        with pytest.raises(ec.ExternalCommandError) as ei:
            ec.validate_manifest(mutate(basic, **kw), root)
        assert ei.value.code == "NF-EXTC-004", (kw, ei.value.code)
    # 不存在的白名单内 cwd 可声明（运行时拒），确保 cwd 检查在 save/validate 阶段只做边界
    ok_missing_cwd = ec.validate_manifest(mutate(basic, cwd="tools/sub"), root)
    assert ok_missing_cwd["cwd"] == "tools/sub"
    install_enabled(root, fixture("full"))
    before = snapshot(root)
    common = ["--id", "ec_full", "--stdin", '{"value":"x"}', "--confirm", "--reason", "paths"]
    for bad_path in ("../outside.txt", "tools/../../outside.txt", "/etc/passwd", "C:/Windows/win.ini",
                     "//host/share/x", "tools\\step_tool.py", "", "tools//step_tool.py"):
        proc, envl = run_cli(root, "run", *common, "--path", bad_path)
        err = assert_err(envl, "NF-EXTC-030", "$.paths[0]", exit_code=3)
        assert "未 spawn" in err["fix"], (bad_path, err)
    # 越权但合法相对路径：在 allowed_paths 后拒绝
    proc, envl = run_cli(root, "run", *common, "--path", "docs/notes.txt")
    err = assert_err(envl, "NF-EXTC-031", "$.paths[0]", exit_code=3)
    assert "allowed_paths" in err["message"] and "未 spawn" in err["fix"]
    assert snapshot(root) == before and run_files(root) == [] and not (root / "tools" / "ran.txt").exists()
    # 白名单内相对路径通过（含不存在但被授权的 outputs/report.json）
    proc, envl = run_cli(root, "run", *common, "--path", "inputs/a.txt", "--path", "outputs/report.json", "--path", "tools/step_tool.py")
    assert proc.returncode == 0, proc.stdout
    assert envl["result"]["paths"] == ["inputs/a.txt", "outputs/report.json", "tools/step_tool.py"]
    # 运行时 cwd 不存在 → NF-EXTC-032，未 spawn 零写
    install_enabled(root, mutate(basic, id="ec_missing_cwd", cwd="tools/sub"))
    before2 = snapshot(root)
    runs_before = len(run_files(root))
    proc, envl = run_cli(root, "run", "--id", "ec_missing_cwd", "--stdin", '{"value":"x"}', "--confirm", "--reason", "cwd")
    err = assert_err(envl, "NF-EXTC-032", "$.cwd", exit_code=3)
    assert "未 spawn" in err["fix"]
    assert snapshot(root) == before2 and len(run_files(root)) == runs_before
    # 符号链接逃逸（平台允许时）：tools/link -> outside dir，--path 解析后越 root → 030
    try:
        (root / "tools" / "link").symlink_to(tmp_path, target_is_directory=True)
    except (OSError, NotImplementedError):
        pass
    else:
        proc, envl = run_cli(root, "run", "--id", "ec_full", "--stdin", '{"value":"x"}', "--confirm", "--reason", "symlink",
                             "--path", "tools/link/outside.txt")
        assert_err(envl, "NF-EXTC-030", "$.paths[0]", exit_code=3)


# 11 不经 shell：元字符按字面传递不产生注入文件；argv 字符串/shell 字段被拒；Popen 实参 shell=False
def test_q11_no_shell_metachar_literal_and_argv_only(tmp_path):
    root = make_root(tmp_path)
    meta = ["a; echo PWNED > pwned.txt", "$(whoami)", "x|y&z>out", '`id` & "quoted" %PATH%']
    doc = mutate(fixture("basic"), id="ec_meta", name="Metachar literal",
                 argv=["python", "step_tool.py", "echo", *meta])
    install_enabled(root, doc)
    proc, envl = run_cli(root, "run", "--id", "ec_meta", "--stdin", '{"value":"literal"}', "--confirm", "--reason", "no shell")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert envl["result"]["output"]["args"] == meta, "元字符必须原样作为 argv 字面量传给子进程"
    for leaked in ("pwned.txt", "out"):
        assert not list(root.rglob(leaked)), "shell 元字符不得被解释并落盘: %s" % leaked
    # manifest 声明层：argv 字符串 / shell 字段都拒
    with pytest.raises(ec.ExternalCommandError) as ei:
        ec.validate_manifest(fixture("argv_string", "invalid"), root)
    assert ei.value.code == "NF-EXTC-001" and ei.value.path == "$.argv"
    with pytest.raises(ec.ExternalCommandError) as ei:
        ec.validate_manifest(fixture("shell_field", "invalid"), root)
    assert ei.value.code == "NF-EXTC-001" and ei.value.path == "$.shell"
    with pytest.raises(ec.ExternalCommandError) as ei:
        ec.validate_manifest(fixture("argv0_path", "invalid"), root)
    assert ei.value.code == "NF-EXTC-001" and ei.value.path == "$.argv[0]"
    # 进入子进程边界：捕获真实 Popen 调用，argv 为列表且 shell=False
    calls = []
    real_popen = ec.subprocess.Popen

    def spy(*a, **kw):
        calls.append((a, kw))
        return real_popen(*a, **kw)

    ec.subprocess.Popen = spy
    try:
        rec = ec.run_command(root, "ec_meta", {"value": "spy"}, confirm=True, reason="spy")
    finally:
        ec.subprocess.Popen = real_popen
    assert rec["ok"] is True and len(calls) == 1
    a, kw = calls[0]
    assert kw.get("shell") is False and "shell" in kw
    assert isinstance(a[0], list) and a[0] == doc["argv"]
    assert kw.get("cwd") == str((root / "tools").resolve())
    src = (CLI_DIR / "nf_app" / "external_command.py").read_text(encoding="utf-8")
    assert "shell=False" in src and "shell=True" not in src
    assert "os.system" not in src and "shell=True" not in src


# 12 失败可定位：缺可执行 / 摘要篡改 / 状态篡改 / 未知或非法 id / 超时非法 / save 同意闸
def test_q12_failure_localization_digest_and_tamper(tmp_path):
    root = make_root(tmp_path)
    # 缺可执行 → NF-EXTC-040 exit 4，零 spawn 零写
    install_enabled(root, mutate(fixture("basic"), id="ec_nobin", argv=["definitely_no_such_cmd_v667", "x"]))
    before = snapshot(root)
    proc, envl = run_cli(root, "run", "--id", "ec_nobin", "--stdin", '{"value":"x"}', "--confirm", "--reason", "missing exe")
    err = assert_err(envl, "NF-EXTC-040", "$.argv[0]", exit_code=4)
    assert "PATH" in err["message"] and "argv[0]" in err["fix"]
    assert snapshot(root) == before and run_files(root) == []
    # 未知 id / 非法 id：不读任意文件
    proc, envl = run_cli(root, "show", "--id", "ec_nope")
    assert_err(envl, "NF-EXTC-002", exit_code=2)
    proc, envl = run_cli(root, "show", "--id", "../outside")
    assert_err(envl, "NF-EXTC-001", "$.id", exit_code=1)
    proc, envl = run_cli(root, "run", "--id", "ec_nope", "--stdin", "{}", "--confirm", "--reason", "x")
    assert_err(envl, "NF-EXTC-002", exit_code=2)
    # 清单摘要篡改：argv 改了但 command_digest 还是旧的 → NF-EXTC-003 exit 3
    install(root, fixture("basic"))
    p = root / "external-commands" / "ec_echo.json"
    raw = json.loads(p.read_text(encoding="utf-8"))
    raw["argv"] = ["python", "step_tool.py", "echo", "tampered"]
    p.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    before_t = snapshot(root)
    proc, envl = run_cli(root, "run", "--id", "ec_echo", "--stdin", '{"value":"x"}', "--confirm", "--reason", "tamper")
    assert_err(envl, "NF-EXTC-003", "$.command_digest", exit_code=3)
    assert snapshot(root) == before_t and run_files(root) == []
    # 恢复合法清单并 enable；篡改 state（改 enable_reason 不重算 state_digest）→ fail-closed NF-EXTC-003
    install(root, fixture("basic"))
    enable(root, "ec_echo")
    sp = root / "external-command-state" / "ec_echo.json"
    st = json.loads(sp.read_text(encoding="utf-8"))
    st["enable_reason"] = "tampered"
    sp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    before_s = snapshot(root)
    proc, envl = run_cli(root, "run", "--id", "ec_echo", "--stdin", '{"value":"x"}', "--confirm", "--reason", "tamper state")
    assert_err(envl, "NF-EXTC-003", "$.state", exit_code=3)
    proc, envl = run_cli(root, "show", "--id", "ec_echo")
    assert_err(envl, "NF-EXTC-003", "$.state", exit_code=3)
    assert snapshot(root) == before_s and run_files(root) == []
    # 重新 enable 生成新状态（同 by/reason 也重写，因 existing 读取前会先 fail-closed？——先删坏状态才能恢复）
    sp.unlink()
    enable(root, "ec_echo", reason="recover from tampered state")
    proc, envl = run_cli(root, "run", "--id", "ec_echo", "--stdin", '{"value":"x"}', "--confirm", "--reason", "after recover")
    assert proc.returncode == 0
    # save 缺 --confirm → 010 exit 3 零写
    before_save = snapshot(root)
    proc, envl = run_cli(root, "save", "--file", str(FX / "valid" / "full.json"))
    assert_err(envl, "NF-EXTC-010", exit_code=3)
    assert snapshot(root) == before_save
    # 非法 timeout（0/负数/浮点/字符串）→ 001 at $.timeout_ms
    for bad in (0, -5, 1.5, "5000", True):
        with pytest.raises(ec.ExternalCommandError) as ei:
            ec.validate_manifest(mutate(fixture("basic"), timeout_ms=bad), root)
        assert ei.value.code == "NF-EXTC-001" and ei.value.path == "$.timeout_ms", (bad, ei.value.code)
    # 清单不是合法 JSON → 001；读不到文件 → 002
    badjson = tmp_path / "bad.json"
    badjson.write_text("{oops", encoding="utf-8")
    with pytest.raises(ec.ExternalCommandError) as ei:
        ec.validate_manifest_file(badjson, root)
    assert ei.value.code == "NF-EXTC-001"
    with pytest.raises(ec.ExternalCommandError) as ei:
        ec.validate_manifest_file(tmp_path / "missing.json", root)
    assert ei.value.code == "NF-EXTC-002"


# 13 生产单/步骤可见：list --order-id、order show 只读派生 external_commands、invalid 列出不跳过、不改单
def test_q13_visible_in_production_order_and_step_list(tmp_path):
    root = make_root(tmp_path)
    proc, envl = run_nf(root, "order", "new", "--id", "po_demo-0001", "--title", "V6-67 demo", "--legacy", "--root", str(root))
    assert proc.returncode == 0 and envl["ok"] is True, proc.stderr
    order_path = root / "orders" / "po_demo-0001.json"
    order_bytes = order_path.read_bytes()
    install(root, fixture("full"))
    proc, envl = run_cli(root, "list", "--order-id", "po_demo-0001")
    assert proc.returncode == 0 and envl["result"]["count"] == 1
    c = envl["result"]["commands"][0]
    assert c["id"] == "ec_full" and c["order_ids"] == ["po_demo-0001"] and c["enabled"] is False
    assert envl["result"]["filter"] == {"order_id": "po_demo-0001"}
    assert_schema("nf-external-command-list", envl["result"])
    proc, envl = run_cli(root, "list", "--order-id", "po_other-0001")
    assert proc.returncode == 0 and envl["result"]["count"] == 0
    # 启用后 list/order show 都可见启用状态
    enable(root, "ec_full", by="carol", reason="prod order step", at="2026-12-18T08:05:00Z")
    proc, envl = run_cli(root, "show", "--id", "ec_full")
    assert envl["result"]["enabled"] is True and envl["result"]["enabled_by"] == "carol"
    proc, envl = run_nf(root, "order", "show", "po_demo-0001", "--root", str(root))
    assert proc.returncode == 0 and envl["ok"] is True, proc.stderr
    res = envl["result"]
    ext = res["external_commands"]
    assert ext["schema"] == "nf-external-command-order-view/1" and ext["order_id"] == "po_demo-0001"
    assert ext["count"] == 1 and ext["commands"][0]["id"] == "ec_full"
    assert ext["commands"][0]["enabled"] is True and ext["commands"][0]["enable_status"] == "enabled"
    assert ext["commands"][0]["enabled_by"] == "carol" and "po_demo-0001" in ext["commands"][0]["order_ids"]
    assert ext["view_digest"] == digest_excluding(ext, ["view_digest"])
    assert order_path.read_bytes() == order_bytes, "order show 派生视图不得修改生产单文件"
    proc, envl2 = run_nf(root, "order", "show", "po_demo-0001", "--root", str(root))
    assert envl2["result"]["canonical_digest"] == res["canonical_digest"] and envl2["result"]["view"] == res["view"]
    proc, _ = run_nf(root, "order", "show", "po_demo-0001", "--root", str(root), json_mode=False)
    assert proc.returncode == 0 and "external_commands: count=1" in proc.stdout and "ec_full" in proc.stdout
    # 坏清单列入 invalid[] 不静默跳过，不影响 order show
    (root / "external-commands" / "broken.json").write_text("{bad", encoding="utf-8")
    proc, envl = run_cli(root, "list", "--order-id", "po_demo-0001")
    assert proc.returncode == 0 and envl["result"]["count"] == 1 and envl["result"]["invalid_count"] == 1
    assert envl["result"]["invalid"][0]["file"] == "broken.json"
    assert envl["result"]["invalid"][0]["error"]["code"] == "NF-EXTC-001" and envl["result"]["invalid"][0]["error"]["fix"]
    proc, envl = run_nf(root, "order", "show", "po_demo-0001", "--root", str(root))
    assert proc.returncode == 0 and envl["result"]["external_commands"]["count"] == 1
    # 如实边界：未注册为 capability op，my-action 步骤不能用它
    registry_text = (REPO / "app" / "capability-registry.json").read_text(encoding="utf-8")
    assert "external-command" not in registry_text, "本项按方案不改 capability-registry"
    # run 结果作为独立 step 记录留痕（<root>/external-command-runs/）
    proc, envl = run_cli(root, "run", "--id", "ec_full", "--stdin", '{"value":"order"}', "--confirm", "--reason", "step run")
    assert proc.returncode == 0 and envl["result"]["command_id"] == "ec_full"
    rec = envl["result"]
    assert (root / "external-command-runs" / (rec["run_id"] + ".json")).is_file()
    assert rec["command_digest"] == fixture("full")["command_digest"]


# 14 性能/文档 §61/§10/回归与边界
def test_q14_performance_docs_and_regression(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = make_root(tmp_path)
    full = fixture("full")
    t0 = time.perf_counter()
    for _ in range(200):
        assert ec.validate_manifest(full, root)["command_digest"] == full["command_digest"]
    v_elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v6_67.manifest_validate_200.max", budget_ms=10000.0, metric="max", samples_ms=[(v_elapsed) * 1000.0], environment=_perf_env))
    install_enabled(root, fixture("basic"))
    t1 = time.perf_counter()
    for i in range(8):
        rec = ec.run_command(root, "ec_echo", {"value": "perf-%d" % i}, ["tools/step_tool.py"], confirm=True, reason="perf")
        assert rec["ok"] is True and rec["output"]["echo"]["value"] == "perf-%d" % i
    run_elapsed = time.perf_counter() - t1
    perf_results.append(perf_gate.check_samples("v6_67.run_8_spawns.max", budget_ms=15000.0, metric="max", samples_ms=[(run_elapsed) * 1000.0], environment=_perf_env))
    t2 = time.perf_counter()
    for _ in range(30):
        lst = ec.list_commands(root)
        assert lst["count"] == 1
    perf_results.append(perf_gate.check_samples("v6_67.list_30_calls.max", budget_ms=5000.0, metric="max", samples_ms=[(time.perf_counter() - t2) * 1000.0], environment=_perf_env))
    assert len(run_files(root)) == 8
    # 文档：CLI.md §61 与方案 §10
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 61." in cli_doc and "external-command" in cli_doc and "V6-67" in cli_doc
    plan = (REPO / ".nf-logs" / "plans" / "2026-12-15_V6-67_EXTERNAL_COMMAND_STEP_BRIDGE_TOP_BENCHMARK.md").read_text(encoding="utf-8")
    assert "## 10" in plan and "V6-67" in plan and "test_v6_67_e2e.py" in plan and "NF-EXTC" in plan
    # schema 放子目录：不改顶层 schema 计数；4 件闭合 schema 均在子目录
    assert len(sorted(SCHEMA_DIR.glob("*.schema.json"))) == 4
    assert not (REPO / "app" / "schema" / "nf-external-command.schema.json").exists()
    # 既有模块入口仍在（未改 V6-58/60/64/66 语义）
    from nf_app import adapter, compat, plugin_permissions
    assert callable(adapter.validate_package) and callable(compat.parse_semver) and callable(plugin_permissions.validate_manifest)
    assert callable(plugin_permissions.check_permission) and callable(plugin_permissions.verify_audit)
    # 错误码真源可查：缺可执行 exit 4，超时/输入 schema exit 1，缺 confirm exit 3
    assert error_info("NF-EXTC-040")["exit"] == 4
    assert error_info("NF-EXTC-045")["exit"] == 1 and error_info("NF-EXTC-024")["exit"] == 1
    assert error_info("NF-EXTC-010")["exit"] == 3 and error_info("NF-EXTC-020")["exit"] == 3
    # 夹具脚本真实存在且不依赖网络
    tool_text = (FX / "tools" / "step_tool.py").read_text(encoding="utf-8")
    assert "socket" not in tool_text and "urllib" not in tool_text and "requests" not in tool_text
    assert (FX / "invalid" / "EXPECTED.json").is_file()
    perf_gate.enforce(perf_results)
