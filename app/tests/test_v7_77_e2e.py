"""V7-77 插件生命周期（nf-plugin-lifecycle/1）e2e（14 道）。

T01 7 份 closed schema / NF-PLC-001..005 / 11 子命令 / 纯 Python / docs §139 / plan §10 / 恰好 14 道；
T02 fixtures 最终 LF 字节摘要 + examples 固定 13 步重放 + 末态 config 保留；
T03 install manifest/SemVer/初始状态/缺 bundle 零写；
T04 disable 必须 reason/保留 config 字节与摘要/enable 原样/幂等；
T05 upgrade 权限新增或移除→permission_notice + pending_permission 零生效/旧版本仍活动/重复动作拒；
T06 ack 缺 confirm/机器 by/缺 reason 拒零写 + 合法 ack 更新 consent/history；
T07 无权限 Δ 直接升级 + 非更新版本/缺 bundle 拒；
T08 rollback 保留 config/consent 收敛/重复 rollback 拒/rollback 后 disable 仍留 config/再升级需重新 ack；
T09 history seq/状态链/版本链/追加不覆盖/幂等不追加；
T10 uninstall 需 confirm+human+reason/tombstone/归档/终态拒/从 pending 卸载；
T11 非法转换/坏输入/坏 manifest/缺 bundle 零写；
T12 record 各字段 tamper（含重签语义不自洽/BOM/CRLF/非 canonical）→invalid 零写不修复；
T13 bundle 变/缺与 pending 目标变/缺→stale 零写 + --expect-digest 过期；
T14 CLI/human/help/只读不建 root/性能/hygiene/回归/恰好 14。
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
from nf_app import plugin_lifecycle as pl  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
import perf_gate

FX = FIXTURES / "plugin_lifecycle"
BUNDLES = FX / "bundles"
SCHEMA_ROOT = SCHEMA_DIR / "plugin_lifecycle"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-77_PLUGIN_LIFECYCLE_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "plugin_lifecycle.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "plugin_lifecycle_cmd.py"
TEST_FILE = Path(__file__).resolve()
BOM = bytes([0xEF, 0xBB, 0xBF])
NL = bytes([10])
EXPORT = "com.nf.export-assistant"
WORDS = "com.nf.word-count"
SCHEMA_NAMES = [
    "nf-plugin-bundle.schema.json", "nf-plugin-installed.schema.json",
    "nf-plugin-lifecycle-action.schema.json", "nf-plugin-lifecycle-show.schema.json",
    "nf-plugin-lifecycle-list.schema.json", "nf-plugin-lifecycle-history.schema.json",
    "nf-plugin-lifecycle-verify.schema.json",
]
EXPECTED_TESTS = [
    "test_t01_schemas_errorcodes_cli_docs_pure_python",
    "test_t02_fixtures_lf_bytes_examples_replay",
    "test_t03_install_manifest_semver_and_initial_state",
    "test_t04_disable_preserves_config_enable_restores_bytes",
    "test_t05_upgrade_permission_delta_pending_no_silent_change",
    "test_t06_ack_requires_confirm_named_human_and_reason",
    "test_t07_upgrade_without_permission_delta_is_direct",
    "test_t08_rollback_keeps_config_narrows_consent_and_repeat_rejects",
    "test_t09_history_sequence_chain_append_only",
    "test_t10_uninstall_requires_confirm_reason_tombstone_archive",
    "test_t11_invalid_transitions_and_bad_inputs_zero_write",
    "test_t12_tamper_record_all_fields_fail_invalid_zero_write",
    "test_t13_stale_bundle_changed_missing_and_expect_digest",
    "test_t14_cli_human_performance_hygiene_regression_exactly_14",
]
VALIDATORS = {}
PARSER = None
STD_MODULES = {"__future__", "argparse", "copy", "os", "re", "datetime", "pathlib", "typing"}
RESULT_SCHEMAS = {
    "nf-plugin-lifecycle-action/1": "nf-plugin-lifecycle-action.schema.json",
    "nf-plugin-lifecycle-show/1": "nf-plugin-lifecycle-show.schema.json",
    "nf-plugin-lifecycle-list/1": "nf-plugin-lifecycle-list.schema.json",
    "nf-plugin-lifecycle-history/1": "nf-plugin-lifecycle-history.schema.json",
    "nf-plugin-lifecycle-verify/1": "nf-plugin-lifecycle-verify.schema.json",
}


def _v(name: str):
    v = VALIDATORS.get(name)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8")))
        VALIDATORS[name] = v
    return v


def _validate(name: str, value: object) -> None:
    _v(name).validate(value)


def _at(i: int) -> str:
    return "2026-12-20T03:%02d:%02dZ" % divmod(i, 60)


def _bytes(root: Path, pid: str) -> bytes:
    return pl.record_path(root, pid).read_bytes()


def _rec(root: Path, pid: str) -> dict:
    return loads_strict(_bytes(root, pid))


def _copy_bundles(tmp_path: Path, name: str = "bundles") -> Path:
    dst = tmp_path / name
    shutil.copytree(BUNDLES, dst)
    return dst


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


def _pl(*args: str, root: Path | None = None, bundles: Path | None = None) -> _InProcResult:
    argv = ["--json", "plugin-lifecycle", *args]
    if root is not None:
        argv += ["--root", str(root)]
    if bundles is not None:
        argv += ["--bundles", str(bundles)]
    return _run_raw(argv)


def _do(root: Path, *args: str, bundles: Path | None = None) -> dict:
    env = _pl(*args, root=root, bundles=bundles).envelope()
    assert env["exit"] == 0 and env["ok"] is True and env["error"] is None, env
    r = env["result"]
    if isinstance(r, dict) and r.get("schema") in RESULT_SCHEMAS:
        _validate(RESULT_SCHEMAS[r["schema"]], r)
    return r


def _rej(root: Path, code: str, *args: str, bundles: Path | None = None, exit_code: int | None = None) -> dict:
    env = _pl(*args, root=root, bundles=bundles).envelope()
    assert env["ok"] is False and env["exit"] != 0, env
    assert env["error"]["code"] == code, (args, env["error"])
    assert env["error"]["message"] and env["error"]["fix"]
    if exit_code is not None:
        assert env["exit"] == exit_code, (args, env)
    return env


def _verify_fail(root: Path, pid: str, code: str, kind: str, bundles: Path | None = None) -> dict:
    env = _pl("verify", pid, root=root, bundles=bundles).envelope()
    assert env["ok"] is False and env["exit"] == 3, env
    assert env["error"]["code"] == code, env["error"]
    rep = env["result"]
    assert isinstance(rep, dict) and rep["schema"] == "nf-plugin-lifecycle-verify/1"
    assert rep["state"] == kind and rep["verified"] is False
    assert rep["counts"]["issues"] == len(rep["issues"]) >= 1
    assert rep["counts"][kind] >= 1
    assert all(i["kind"] in ("invalid", "stale") and i["code"] and i["message"] and i["path"] for i in rep["issues"])
    assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
    _validate("nf-plugin-lifecycle-verify.schema.json", rep)
    return rep


# ====================================================================== T01
def test_t01_schemas_errorcodes_cli_docs_pure_python() -> None:
    names = sorted(p.name for p in SCHEMA_ROOT.glob("*.schema.json"))
    assert names == sorted(SCHEMA_NAMES)
    open_props = []
    for name in SCHEMA_NAMES:
        s = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(s)
        assert s["$schema"] == "https://json-schema.org/draft/2020-12/schema", name
        assert s["$id"] == "https://ninfenz.local/schema/plugin_lifecycle/" + name, name
        assert s["type"] == "object" and s["additionalProperties"] is False, name
        assert s["properties"]["schema"]["const"] == s["title"], name
        if name == "nf-plugin-bundle.schema.json":
            assert set(s["required"]) == {"schema", "id", "name", "version", "permissions"}
            assert set(s["properties"]) == {"schema", "id", "name", "version", "permissions", "capabilities", "entry", "ports"}
        else:
            assert set(s["required"]) == set(s["properties"]), name
        stack = [s]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                if cur.get("additionalProperties") is True:
                    open_props.append((name, cur.get("description", "")[:20], "properties" in cur))
                if "properties" in cur:
                    assert cur.get("additionalProperties") is False, (name, sorted(cur["properties"])[:5])
                stack.extend(cur.values())
            elif isinstance(cur, list):
                stack.extend(cur)
    assert len(open_props) == 2, open_props
    assert all(p[0] in ("nf-plugin-installed.schema.json", "nf-plugin-lifecycle-show.schema.json") for p in open_props)
    assert all(p[1].startswith("初始 config") and p[2] is False for p in open_props), open_props
    installed = json.loads((SCHEMA_ROOT / "nf-plugin-installed.schema.json").read_text(encoding="utf-8"))
    assert set(installed["properties"]) == pl.RECORD_KEYS
    assert set(installed["properties"]["history"]["items"]["properties"]) == pl.HIST_KEYS
    assert set(installed["properties"]["versions"]["items"]["properties"]) == pl.VERSION_KEYS
    assert set(installed["properties"]["pending_upgrade"]["anyOf"][1]["properties"]) == pl.PENDING_KEYS
    assert set(installed["properties"]["tombstone"]["anyOf"][1]["properties"]) == pl.TOMBSTONE_KEYS
    codes = {row["code"]: row for row in json.loads(CODES_FILE.read_text(encoding="utf-8"))["codes"]}
    for code, exit_code in [("NF-PLC-001", 2), ("NF-PLC-002", 3), ("NF-PLC-003", 3), ("NF-PLC-004", 3), ("NF-PLC-005", 1)]:
        assert code in codes and codes[code]["exit"] == exit_code and codes[code]["severity"] == "error", code
        assert codes[code]["message"] and codes[code]["fix"], code
    for old in ["NF-PL-001", "NF-PLG-001", "NF-PLGM-001", "NF-AR-001", "NF-WM-001"]:
        assert old in codes
    parser = nf_cli.build_parser()
    top = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert "plugin-lifecycle" in top.choices
    for old in ["a11y-route", "work-mode", "plugin-permissions", "context-action-bar", "drag-drop",
                "session-snapshot", "undo-tree", "window-object", "inline-help", "reading-set"]:
        assert old in top.choices, old
    plp = top.choices["plugin-lifecycle"]
    plsub = [a for a in plp._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert set(plsub.choices) == {"install", "enable", "disable", "upgrade", "ack", "rollback",
                                  "uninstall", "show", "list", "history", "verify", "providers", "port-exec"}
    for nm in sorted(plsub.choices):
        opts = {o for a in plsub.choices[nm]._actions for o in a.option_strings}
        assert {"--root", "--bundles", "--json"} <= opts, nm
    for mod in (MODULE, CMD_MODULE):
        tree = ast.parse(mod.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] in STD_MODULES, (mod.name, alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0:
                    assert (node.module or "").split(".")[0] in STD_MODULES, (mod.name, node.module)
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    assert "## 139. " in cli_text and "nf plugin-lifecycle" in cli_text and "NF-PLC-003" in cli_text
    assert "S1 模型 / closed schema（7 份）" in cli_text and "S5 tamper / stale / CLI" in cli_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10. " in plan_text and "V7-77" in plan_text and "NF-PLC-004" in plan_text
    test_names = [n.name for n in ast.parse(TEST_FILE.read_text(encoding="utf-8")).body
                  if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert test_names == EXPECTED_TESTS and len(test_names) == 14
    src = TEST_FILE.read_text(encoding="utf-8")
    assert ("time." + "sleep") not in src
    assert not list(SCHEMA_ROOT.glob("*.tmp")) and not list((SCHEMA_ROOT / ("un" + "defined")).glob("*"))


# ====================================================================== T02
def test_t02_fixtures_lf_bytes_examples_replay(tmp_path: Path) -> None:
    ex = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
    assert ex["schema"] == "nf-plugin-lifecycle-examples/1"
    assert len(ex["bundles"]) == 6 and len(ex["sequence"]) == 13
    for row in ex["bundles"]:
        raw = (FX / "bundles" / row["path"]).read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(b"\n"), row["path"]
        assert sha256_hex(raw) == row["sha256"], row["path"]
        manifest = loads_strict(raw)
        _validate("nf-plugin-bundle.schema.json", manifest)
        assert digest(manifest) == row["manifest_digest"], row["path"]
        assert sorted(manifest["permissions"]) == row["permissions"]
        assert manifest["id"] == row["id"] and manifest["version"] == row["version"]
    cfg_raw = (FX / "initial_config.json").read_bytes()
    assert not cfg_raw.startswith(BOM) and b"\r" not in cfg_raw and cfg_raw.endswith(b"\n")
    assert sha256_hex(cfg_raw) == ex["config"]["sha256"]
    cfg = loads_strict(cfg_raw)
    assert cfg == ex["config"]["value"] and digest(cfg) == ex["config"]["config_digest"]
    assert cfg["template"] == "默认导出模板" and cfg["options"]["sheet"] == "Exports"
    for p in sorted(FX.rglob("*.json")):
        raw = p.read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw, p
    root = tmp_path / "root"
    results = []
    for i, step in enumerate(ex["sequence"], 1):
        argv = [str(FX / "initial_config.json") if a == "{CONFIG}" else a for a in step["argv"]]
        r = _do(root, *argv)
        results.append(r)
        assert r["action"] == step["action"], i
        for key in ("status", "active_version", "changed", "already", "written"):
            assert r[key] == step["expect_" + key], (i, key, r[key], step["expect_" + key])
        assert (r["permission_notice"] is not None) == step.get("expect_notice", False), i
        assert r["config_preserved"] is True, i
        if step.get("expect_notice", False):
            n = r["permission_notice"]
            assert n["required"] is True and n["status"] == "pending_permission"
            assert n["added"] == step["expect_delta_added"] and n["removed"] == step["expect_delta_removed"], i
            assert r["permission_delta"] == {"added": step["expect_delta_added"], "removed": step["expect_delta_removed"], "changed": True}
            assert r["status"] == "pending_permission" and r["active_version"] == r["from_version"]
        elif "expect_delta_added" in step:
            assert r["permission_delta"] == {"added": step["expect_delta_added"], "removed": step["expect_delta_removed"], "changed": True}
        if "expect_tombstone_reason" in step:
            assert r["tombstone"]["reason"] == step["expect_tombstone_reason"]
            assert r["tombstone"]["by"] == "human:carol"
    assert results[0]["config_digest"] == ex["config"]["config_digest"]
    for r in results:
        assert r["config_digest"] == ex["config"]["config_digest"], r["action"]
    show = _do(root, "show", EXPORT)
    plug = show["plugin"]
    assert plug["status"] == "uninstalled" and plug["active_version"] is None
    assert plug["config"] == ex["config"]["value"] and plug["config_digest"] == ex["config"]["config_digest"]
    assert canonical_bytes(plug["config"]) == canonical_bytes(ex["config"]["value"])
    assert plug["tombstone"]["reason"] == ex["sequence"][-1]["expect_tombstone_reason"]
    assert [v["version"] for v in plug["versions"]] == ["1.0.0", "1.1.0", "1.2.0", "2.0.0"]
    assert [e["action"] for e in plug["history"]] == ["install", "disable", "enable", "upgrade_requested", "ack",
                                                     "upgrade_requested", "ack", "rollback", "upgrade_requested", "ack", "uninstall"]
    assert _do(root, "verify", EXPORT)["state"] == "current"
    assert _do(root, "list")["count"] == 1


# ====================================================================== T03
def test_t03_install_manifest_semver_and_initial_state(tmp_path: Path) -> None:
    root = tmp_path / "root"
    cfg = json.loads((FX / "initial_config.json").read_text(encoding="utf-8"))
    r = _do(root, "install", EXPORT, "--version", "1.0.0", "--config", str(FX / "initial_config.json"),
            "--by", "human:alice", "--reason", "install for test", "--at", _at(0))
    assert r["action"] == "install" and r["from"] is None and r["to"] == "enabled" and r["status"] == "enabled"
    assert r["active_version"] == "1.0.0" and r["from_version"] is None and r["to_version"] == "1.0.0"
    assert r["changed"] and r["written"] and not r["already"] and r["config_preserved"]
    assert r["config_digest"] == digest(cfg)
    assert r["consent"] == {"permissions": ["workspace.read"], "granted_by": "human:alice", "granted_at": _at(0)}
    assert r["permission_notice"] is None and r["pending_upgrade"] is None and r["tombstone"] is None
    assert r["history_count"] == 1 and r["history_entry"]["seq"] == 1 and r["history_entry"]["action"] == "install"
    assert r["history_entry"]["permission_delta"] == {"added": ["workspace.read"], "removed": [], "changed": True}
    raw = _bytes(root, EXPORT)
    assert raw == canonical_bytes(_rec(root, EXPORT)) + NL and b"\r" not in raw and not raw.startswith(BOM)
    rec = _rec(root, EXPORT)
    _validate("nf-plugin-installed.schema.json", rec)
    assert rec["config"] == cfg and rec["config_digest"] == digest(cfg)
    assert rec["record_digest"] == digest({k: v for k, v in rec.items() if k != "record_digest"})
    store = pl.record_path(root, EXPORT).parent
    assert sorted(p.name for p in store.iterdir()) == [EXPORT + ".json"]
    mraw = (BUNDLES / EXPORT / "1.0.0" / "plugin.json").read_bytes()
    manifest = loads_strict(mraw)
    assert rec["versions"][0] == {"version": "1.0.0", "manifest_digest": digest(manifest),
                                  "manifest_sha256": sha256_hex(mraw), "installed_at": _at(0),
                                  "bundle_path": EXPORT + "/1.0.0/plugin.json"}
    r2 = _do(root, "install", WORDS, "--by", "human:bob", "--at", _at(1))
    assert r2["active_version"] == "1.1.0" and r2["status"] == "enabled" and r2["consent"]["granted_by"] == "human:bob"
    assert _rec(root, WORDS)["config"] == {} and _rec(root, WORDS)["config_digest"] == digest({})
    before = _bytes(root, EXPORT)
    _rej(root, "NF-PLC-005", "install", EXPORT, "--version", "1.1.0", "--at", _at(2), exit_code=1)
    assert _bytes(root, EXPORT) == before
    _rej(root, "NF-PLC-002", "install", "com.nf.unknown", "--version", "1.0.0", "--at", _at(2), exit_code=3)
    assert not pl.record_path(root, "com.nf.unknown").exists()
    root_fresh = tmp_path / "root-fresh"
    _rej(root_fresh, "NF-PLC-002", "install", EXPORT, "--version", "9.9.9", "--at", _at(2), exit_code=3)
    assert not root_fresh.exists()
    _rej(root, "NF-PLC-001", "install", "com.nf.unknown2", "--version", "1.2", exit_code=2)
    for p in sorted(BUNDLES.rglob("plugin.json")):
        _validate("nf-plugin-bundle.schema.json", json.loads(p.read_text(encoding="utf-8")))
    v = _do(root, "verify", EXPORT)
    assert v["state"] == "current" and v["verified"] is True and v["counts"]["history"] == 1 and v["counts"]["versions"] == 1


# ====================================================================== T04
def test_t04_disable_preserves_config_enable_restores_bytes(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _do(root, "install", EXPORT, "--version", "1.0.0", "--config", str(FX / "initial_config.json"),
        "--by", "human:alice", "--at", _at(0))
    rec0 = _rec(root, EXPORT)
    raw0 = _bytes(root, EXPORT)
    cfg_canon = canonical_bytes(rec0["config"])
    cd = rec0["config_digest"]
    _rej(root, "NF-PLC-005", "disable", EXPORT, "--at", _at(1), exit_code=1)
    _rej(root, "NF-PLC-005", "disable", EXPORT, "--reason", "   ", "--at", _at(1), exit_code=1)
    _rej(root, "NF-PLC-005", "disable", EXPORT, "--reason", "", "--at", _at(1), exit_code=1)
    assert _bytes(root, EXPORT) == raw0 and _rec(root, EXPORT)["status"] == "enabled"
    r = _do(root, "disable", EXPORT, "--reason", "pause during review", "--by", "human:bob", "--at", _at(2))
    assert r["from"] == "enabled" and r["to"] == "disabled" and r["status"] == "disabled"
    assert r["changed"] and r["written"] and not r["already"] and r["config_preserved"]
    assert r["config_digest"] == cd and r["reason"] == "pause during review" and r["by"] == "human:bob"
    assert r["history_entry"]["action"] == "disable" and r["history_entry"]["from"] == "enabled"
    assert r["history_entry"]["to"] == "disabled" and r["history_entry"]["reason"] == "pause during review"
    assert r["history_entry"]["permission_delta"] is None
    rec1 = _rec(root, EXPORT)
    raw1 = _bytes(root, EXPORT)
    assert rec1["status"] == "disabled" and rec1["active_version"] == "1.0.0"
    assert canonical_bytes(rec1["config"]) == cfg_canon and rec1["config_digest"] == cd and rec1["config"] == rec0["config"]
    assert rec1["versions"] == rec0["versions"] and rec1["consent"] == rec0["consent"]
    assert len(rec1["history"]) == 2 and rec1["history"][1] == r["history_entry"]
    r2 = _do(root, "disable", EXPORT, "--reason", "pause during review", "--at", _at(3))
    assert r2["already"] is True and r2["changed"] is False and r2["written"] is False and r2["history_entry"] is None
    assert r2["status"] == "disabled" and r2["from"] == "disabled" and r2["to"] == "disabled" and r2["config_digest"] == cd
    assert _bytes(root, EXPORT) == raw1
    _rej(root, "NF-PLC-004", "enable", EXPORT, "--expect-digest", "0" * 64, "--at", _at(4), exit_code=3)
    assert _bytes(root, EXPORT) == raw1
    r3 = _do(root, "enable", EXPORT, "--expect-digest", rec1["record_digest"], "--by", "human:alice", "--at", _at(5))
    assert r3["from"] == "disabled" and r3["to"] == "enabled" and r3["status"] == "enabled"
    assert r3["changed"] and r3["written"] and not r3["already"] and r3["config_preserved"] and r3["config_digest"] == cd
    rec3 = _rec(root, EXPORT)
    assert canonical_bytes(rec3["config"]) == cfg_canon and rec3["config_digest"] == cd and rec3["config"] == rec0["config"]
    assert rec3["active_version"] == "1.0.0" and rec3["versions"] == rec0["versions"]
    assert [e["action"] for e in rec3["history"]] == ["install", "disable", "enable"]
    assert rec3["history"][2]["from"] == "disabled" and rec3["history"][2]["to"] == "enabled"
    assert rec3["history"][2]["permission_delta"] is None
    raw3 = _bytes(root, EXPORT)
    r4 = _do(root, "enable", EXPORT, "--at", _at(6))
    assert r4["already"] is True and r4["changed"] is False and r4["written"] is False and r4["history_entry"] is None
    assert _bytes(root, EXPORT) == raw3
    v = _do(root, "verify", EXPORT)
    assert v["state"] == "current" and v["counts"]["history"] == 3 and v["record_digest"] == rec3["record_digest"]
    show = _do(root, "show", EXPORT)
    assert show["plugin"]["config"] == rec0["config"] and show["show_digest"] == digest({k: v2 for k, v2 in show.items() if k != "show_digest"})


# ====================================================================== T05
def test_t05_upgrade_permission_delta_pending_no_silent_change(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _do(root, "install", EXPORT, "--version", "1.0.0", "--config", str(FX / "initial_config.json"),
        "--by", "human:alice", "--at", _at(0))
    before = _rec(root, EXPORT)
    r = _do(root, "upgrade", EXPORT, "--to", "1.1.0", "--by", "human:alice", "--reason", "add batch export", "--at", _at(1))
    assert r["action"] == "upgrade" and r["status"] == "pending_permission"
    assert r["from"] == "enabled" and r["to"] == "pending_permission"
    assert r["from_version"] == "1.0.0" and r["to_version"] == "1.0.0" and r["active_version"] == "1.0.0"
    assert r["changed"] and r["written"] and not r["already"] and r["config_preserved"]
    assert r["permission_delta"] == {"added": ["workspace.write"], "removed": [], "changed": True}
    notice = r["permission_notice"]
    assert notice["required"] is True and notice["added"] == ["workspace.write"] and notice["removed"] == []
    assert notice["status"] == "pending_permission" and "ack" in notice["message"] and "human" in notice["message"]
    assert r["history_entry"]["action"] == "upgrade_requested" and r["history_entry"]["from"] == "enabled"
    assert r["history_entry"]["to"] == "pending_permission" and r["history_entry"]["reason"] == "add batch export"
    after = _rec(root, EXPORT)
    assert after["status"] == "pending_permission"
    assert after["active_version"] == before["active_version"] == "1.0.0"
    assert after["config"] == before["config"] and after["config_digest"] == before["config_digest"] == r["config_digest"]
    assert after["consent"] == before["consent"] and after["versions"] == before["versions"]
    pend = after["pending_upgrade"]
    assert pend["from_version"] == "1.0.0" and pend["to_version"] == "1.1.0"
    assert pend["added"] == ["workspace.write"] and pend["removed"] == []
    assert pend["requested_at"] == _at(1) and pend["requested_by"] == "human:alice" and pend["reason"] == "add batch export"
    mraw = (BUNDLES / EXPORT / "1.1.0" / "plugin.json").read_bytes()
    assert pend["manifest_sha256"] == sha256_hex(mraw) and pend["manifest_digest"] == digest(loads_strict(mraw))
    assert after["record_digest"] == r["record_digest"] == digest({k: v for k, v in after.items() if k != "record_digest"})
    assert [e["action"] for e in after["history"]] == ["install", "upgrade_requested"]
    assert after["history"][1]["permission_delta"] == r["permission_delta"]
    show = _do(root, "show", EXPORT)
    assert show["plugin"]["status"] == "pending_permission" and show["plugin"]["active_version"] == "1.0.0"
    assert show["plugin"]["config"] == before["config"]
    raw_pending = _bytes(root, EXPORT)
    for args in [("upgrade", EXPORT, "--to", "1.2.0", "--at", _at(2)), ("enable", EXPORT, "--at", _at(2)),
                 ("disable", EXPORT, "--reason", "x", "--at", _at(2)), ("rollback", EXPORT, "--at", _at(2))]:
        _rej(root, "NF-PLC-005", *args, exit_code=1)
        assert _bytes(root, EXPORT) == raw_pending, args
    v = _do(root, "verify", EXPORT)
    assert v["state"] == "current" and v["verified"] is True
    root2 = tmp_path / "root2"
    _do(root2, "install", EXPORT, "--version", "1.1.0", "--by", "human:alice", "--at", _at(3))
    before2 = _rec(root2, EXPORT)
    r2 = _do(root2, "upgrade", EXPORT, "--to", "2.0.0", "--by", "human:alice", "--reason", "major cleanup", "--at", _at(4))
    assert r2["status"] == "pending_permission" and r2["active_version"] == "1.1.0" and r2["to_version"] == "1.1.0"
    assert r2["permission_delta"] == {"added": [], "removed": ["workspace.write"], "changed": True}
    assert r2["permission_notice"]["added"] == [] and r2["permission_notice"]["removed"] == ["workspace.write"]
    rec2 = _rec(root2, EXPORT)
    assert rec2["consent"] == before2["consent"] and rec2["active_version"] == "1.1.0"
    assert rec2["config"] == before2["config"] and rec2["config_digest"] == before2["config_digest"]
    assert [v2["version"] for v2 in rec2["versions"]] == ["1.1.0"]
    assert _do(root2, "verify", EXPORT)["state"] == "current"


# ====================================================================== T06
def test_t06_ack_requires_confirm_named_human_and_reason(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _do(root, "install", EXPORT, "--version", "1.0.0", "--config", str(FX / "initial_config.json"),
        "--by", "human:alice", "--at", _at(0))
    _do(root, "upgrade", EXPORT, "--to", "1.1.0", "--by", "human:alice", "--reason", "add batch export", "--at", _at(1))
    raw_pending = _bytes(root, EXPORT)
    pend_rec = _rec(root, EXPORT)
    bad_cases = [
        ["ack", EXPORT, "--by", "human:alice", "--reason", "ok", "--at", _at(2)],
        ["ack", EXPORT, "--confirm", "--reason", "ok", "--at", _at(2)],
        ["ack", EXPORT, "--confirm", "--by", "agent:gpt-5", "--reason", "ok", "--at", _at(2)],
        ["ack", EXPORT, "--confirm", "--by", "system:auto", "--reason", "ok", "--at", _at(2)],
        ["ack", EXPORT, "--confirm", "--by", "ai-model", "--reason", "ok", "--at", _at(2)],
        ["ack", EXPORT, "--confirm", "--by", "human:alice", "--at", _at(2)],
        ["ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "  ", "--at", _at(2)],
    ]
    for args in bad_cases:
        _rej(root, "NF-PLC-005", *args, exit_code=1)
        assert _bytes(root, EXPORT) == raw_pending and _rec(root, EXPORT)["status"] == "pending_permission", args
    r = _do(root, "ack", EXPORT, "--confirm", "--by", "human:alice",
            "--reason", "approve workspace.write for batch export", "--at", _at(3))
    assert r["action"] == "ack" and r["from"] == "pending_permission" and r["to"] == "enabled" and r["status"] == "enabled"
    assert r["from_version"] == "1.0.0" and r["to_version"] == "1.1.0" and r["active_version"] == "1.1.0"
    assert r["changed"] and r["written"] and not r["already"]
    assert r["permission_delta"] == {"added": ["workspace.write"], "removed": [], "changed": True}
    assert r["permission_notice"] is None and r["pending_upgrade"] is None
    assert r["consent"] == {"permissions": ["workspace.read", "workspace.write"], "granted_by": "human:alice", "granted_at": _at(3)}
    assert r["history_entry"]["action"] == "ack" and r["history_entry"]["permission_delta"] == r["permission_delta"]
    assert r["history_entry"]["by"] == "human:alice"
    assert r["history_entry"]["reason"] == "approve workspace.write for batch export"
    rec = _rec(root, EXPORT)
    assert rec["consent"] == r["consent"] and rec["status"] == "enabled" and rec["active_version"] == "1.1.0"
    assert rec["pending_upgrade"] is None and rec["config_digest"] == pend_rec["config_digest"]
    assert rec["config"] == pend_rec["config"]
    assert [v["version"] for v in rec["versions"]] == ["1.0.0", "1.1.0"]
    mraw = (BUNDLES / EXPORT / "1.1.0" / "plugin.json").read_bytes()
    assert rec["versions"][1] == {"version": "1.1.0", "manifest_digest": digest(loads_strict(mraw)),
                                  "manifest_sha256": sha256_hex(mraw), "installed_at": _at(3),
                                  "bundle_path": EXPORT + "/1.1.0/plugin.json"}
    assert rec["history"][-1]["action"] == "ack" and rec["history"][-1]["seq"] == 3
    assert [e["action"] for e in rec["history"]] == ["install", "upgrade_requested", "ack"]
    assert _do(root, "verify", EXPORT)["state"] == "current"
    raw_after = _bytes(root, EXPORT)
    _rej(root, "NF-PLC-005", "ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "again", "--at", _at(4), exit_code=1)
    assert _bytes(root, EXPORT) == raw_after


# ====================================================================== T07
def test_t07_upgrade_without_permission_delta_is_direct(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _do(root, "install", WORDS, "--version", "1.0.0", "--by", "human:alice", "--at", _at(0))
    before = _rec(root, WORDS)
    r = _do(root, "upgrade", WORDS, "--to", "1.1.0", "--by", "human:alice", "--reason", "add report capability", "--at", _at(1))
    assert r["status"] == "enabled" and r["to"] == "enabled" and r["from"] == "enabled"
    assert r["from_version"] == "1.0.0" and r["to_version"] == "1.1.0" and r["active_version"] == "1.1.0"
    assert r["permission_delta"] is None and r["permission_notice"] is None and r["pending_upgrade"] is None
    assert r["changed"] and r["written"] and not r["already"]
    assert r["consent"] == before["consent"] and r["history_entry"]["action"] == "upgrade"
    assert r["history_entry"]["permission_delta"] is None and r["history_entry"]["reason"] == "add report capability"
    rec = _rec(root, WORDS)
    assert rec["status"] == "enabled" and rec["active_version"] == "1.1.0"
    assert [v["version"] for v in rec["versions"]] == ["1.0.0", "1.1.0"]
    assert rec["consent"] == before["consent"] and rec["config"] == before["config"] and rec["pending_upgrade"] is None
    assert [e["action"] for e in rec["history"]] == ["install", "upgrade"]
    assert _do(root, "verify", WORDS)["state"] == "current"
    raw = _bytes(root, WORDS)
    _rej(root, "NF-PLC-005", "upgrade", WORDS, "--to", "1.1.0", "--at", _at(2), exit_code=1)
    _rej(root, "NF-PLC-005", "upgrade", WORDS, "--to", "1.0.0", "--at", _at(2), exit_code=1)
    _rej(root, "NF-PLC-002", "upgrade", WORDS, "--to", "9.9.9", "--at", _at(2), exit_code=3)
    _rej(root, "NF-PLC-001", "upgrade", WORDS, "--to", "1.2", "--at", _at(2), exit_code=2)
    _rej(root, "NF-PLC-002", "upgrade", EXPORT, "--to", "1.1.0", "--at", _at(2), exit_code=3)
    assert _bytes(root, WORDS) == raw
    # the installed word-count 1.0.0 bundle is unchanged across the direct upgrade
    show = _do(root, "show", WORDS)
    assert show["plugin"]["config_digest"] == digest({})
    assert show["plugin"]["consent"]["granted_by"] == "human:alice" and show["plugin"]["consent"]["granted_at"] == _at(0)


# ====================================================================== T08
def test_t08_rollback_keeps_config_narrows_consent_and_repeat_rejects(tmp_path: Path) -> None:
    root = tmp_path / "root"
    cfg = json.loads((FX / "initial_config.json").read_text(encoding="utf-8"))
    _do(root, "install", EXPORT, "--version", "1.0.0", "--config", str(FX / "initial_config.json"),
        "--by", "human:alice", "--at", _at(0))
    _do(root, "upgrade", EXPORT, "--to", "1.1.0", "--by", "human:alice", "--at", _at(1))
    _do(root, "ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "approve write", "--at", _at(2))
    _do(root, "upgrade", EXPORT, "--to", "1.2.0", "--by", "human:alice", "--at", _at(3))
    _do(root, "ack", EXPORT, "--confirm", "--by", "human:bob", "--reason", "approve clipboard", "--at", _at(4))
    rec3 = _rec(root, EXPORT)
    assert rec3["active_version"] == "1.2.0"
    assert rec3["consent"]["permissions"] == ["clipboard.write", "workspace.read", "workspace.write"]
    r = _do(root, "rollback", EXPORT, "--to", "1.0.0", "--by", "human:alice", "--reason", "revert to base exporter", "--at", _at(5))
    assert r["action"] == "rollback" and r["from"] == "enabled" and r["to"] == "enabled" and r["status"] == "enabled"
    assert r["from_version"] == "1.2.0" and r["to_version"] == "1.0.0" and r["active_version"] == "1.0.0"
    assert r["config_preserved"] and r["config_digest"] == rec3["config_digest"]
    assert r["permission_delta"] == {"added": [], "removed": ["clipboard.write", "workspace.write"], "changed": True}
    assert r["consent"] == {"permissions": ["workspace.read"], "granted_by": "human:alice", "granted_at": _at(5)}
    assert r["history_entry"]["action"] == "rollback" and r["history_entry"]["permission_delta"] == r["permission_delta"]
    rec4 = _rec(root, EXPORT)
    assert rec4["active_version"] == "1.0.0" and rec4["consent"]["permissions"] == ["workspace.read"]
    assert rec4["config"] == cfg and canonical_bytes(rec4["config"]) == canonical_bytes(rec3["config"])
    assert [v["version"] for v in rec4["versions"]] == ["1.0.0", "1.1.0", "1.2.0"]
    assert rec4["versions"] == rec3["versions"] and rec4["history"][:-1] == rec3["history"]
    assert _do(root, "verify", EXPORT)["state"] == "current"
    raw4 = _bytes(root, EXPORT)
    _rej(root, "NF-PLC-005", "rollback", EXPORT, "--at", _at(6), exit_code=1)
    _rej(root, "NF-PLC-005", "rollback", EXPORT, "--to", "1.1.0", "--at", _at(6), exit_code=1)
    _rej(root, "NF-PLC-005", "rollback", EXPORT, "--to", "1.2.0", "--at", _at(6), exit_code=1)
    _rej(root, "NF-PLC-001", "rollback", EXPORT, "--to", "not-a-version", "--at", _at(6), exit_code=2)
    assert _bytes(root, EXPORT) == raw4
    rd = _do(root, "disable", EXPORT, "--reason", "pause after rollback", "--at", _at(7))
    assert rd["status"] == "disabled" and rd["config_digest"] == rec3["config_digest"]
    assert canonical_bytes(_rec(root, EXPORT)["config"]) == canonical_bytes(cfg)
    re_ = _do(root, "enable", EXPORT, "--at", _at(8))
    assert re_["status"] == "enabled" and re_["config_digest"] == rec3["config_digest"] and _rec(root, EXPORT)["config"] == cfg
    assert _do(root, "verify", EXPORT)["state"] == "current"
    ru = _do(root, "upgrade", EXPORT, "--to", "1.1.0", "--by", "human:alice", "--reason", "retry batch export", "--at", _at(9))
    assert ru["status"] == "pending_permission" and ru["active_version"] == "1.0.0"
    assert ru["permission_notice"]["added"] == ["workspace.write"] and ru["permission_notice"]["removed"] == []
    _rej(root, "NF-PLC-005", "rollback", EXPORT, "--at", _at(10), exit_code=1)
    _do(root, "ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "approve write again", "--at", _at(11))
    _do(root, "upgrade", EXPORT, "--to", "1.2.0", "--by", "human:alice", "--at", _at(12))
    _do(root, "ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "approve clipboard again", "--at", _at(13))
    assert _rec(root, EXPORT)["active_version"] == "1.2.0"
    rb = _do(root, "rollback", EXPORT, "--to", "1.1.0", "--at", _at(14))
    assert rb["active_version"] == "1.1.0" and rb["permission_delta"]["removed"] == ["clipboard.write"]
    assert [v["version"] for v in _rec(root, EXPORT)["versions"]] == ["1.0.0", "1.1.0", "1.2.0"]
    assert _rec(root, EXPORT)["config"] == cfg and _rec(root, EXPORT)["consent"]["permissions"] == ["workspace.read", "workspace.write"]
    assert _do(root, "verify", EXPORT)["state"] == "current"


# ====================================================================== T09
def test_t09_history_sequence_chain_append_only(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _do(root, "install", EXPORT, "--version", "1.0.0", "--config", str(FX / "initial_config.json"),
        "--by", "human:alice", "--at", _at(0))
    _do(root, "disable", EXPORT, "--reason", "pause", "--at", _at(1))
    _do(root, "enable", EXPORT, "--at", _at(2))
    _do(root, "enable", EXPORT, "--at", _at(3))
    _do(root, "upgrade", EXPORT, "--to", "1.1.0", "--by", "human:alice", "--reason", "add batch export", "--at", _at(4))
    _do(root, "ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "approve workspace.write", "--at", _at(5))
    h = _do(root, "history", EXPORT)
    rec = _rec(root, EXPORT)
    assert h["id"] == EXPORT and h["status"] == "enabled" and h["active_version"] == "1.1.0"
    assert h["count"] == len(h["history"]) == len(rec["history"]) == 5
    assert h["history"] == rec["history"] and h["record_digest"] == rec["record_digest"]
    assert [e["action"] for e in h["history"]] == ["install", "disable", "enable", "upgrade_requested", "ack"]
    assert [e["seq"] for e in h["history"]] == [1, 2, 3, 4, 5]
    assert h["history"][0]["from"] is None and h["history"][0]["to"] == "enabled"
    for a, b in zip(h["history"], h["history"][1:]):
        assert b["from"] == a["to"], (a["seq"], b["seq"])
    assert h["history"][-1]["to"] == rec["status"]
    assert [(e["from_version"], e["to_version"]) for e in h["history"]] == [
        (None, "1.0.0"), ("1.0.0", "1.0.0"), ("1.0.0", "1.0.0"), ("1.0.0", "1.0.0"), ("1.0.0", "1.1.0")]
    assert [e["at"] for e in h["history"]] == [_at(i) for i in (0, 1, 2, 4, 5)]
    assert all(e["reason"] and e["by"] and e["at"] for e in h["history"])
    assert h["history"][0]["by"] == "human:alice" and h["history"][1]["reason"] == "pause"
    assert h["history"][3]["permission_delta"] == {"added": ["workspace.write"], "removed": [], "changed": True}
    assert h["history"][4]["permission_delta"] == h["history"][3]["permission_delta"]
    assert h["history"][1]["permission_delta"] is None and h["history"][2]["permission_delta"] is None
    assert h["history_digest"] == digest({k: v for k, v in h.items() if k != "history_digest"})
    v = _do(root, "verify", EXPORT, "--expect-digest", rec["record_digest"])
    assert v["state"] == "current" and v["verify_digest"] == digest({k: v2 for k, v2 in v.items() if k != "verify_digest"})
    _do(root, "disable", EXPORT, "--reason", "final pause", "--at", _at(7))
    h2 = _do(root, "history", EXPORT)
    assert h2["count"] == 6 and h2["history"][:5] == h["history"]
    assert h2["history"][5]["action"] == "disable" and h2["history"][5]["from"] == "enabled" and h2["history"][5]["to"] == "disabled"
    # tampered history seq with a re-signed digest still fails semantic chain checks
    bad = copy.deepcopy(rec)
    bad["history"][2]["seq"] = 9
    bad["record_digest"] = digest({k: v2 for k, v2 in bad.items() if k != "record_digest"})
    pl.record_path(root, EXPORT).write_bytes(canonical_bytes(bad) + NL)
    _verify_fail(root, EXPORT, "NF-PLC-003", "invalid")


# ====================================================================== T10
def test_t10_uninstall_requires_confirm_reason_tombstone_archive(tmp_path: Path) -> None:
    root = tmp_path / "root"
    cfg = json.loads((FX / "initial_config.json").read_text(encoding="utf-8"))
    _do(root, "install", EXPORT, "--version", "1.1.0", "--config", str(FX / "initial_config.json"),
        "--by", "human:alice", "--at", _at(0))
    before = _rec(root, EXPORT)
    raw = _bytes(root, EXPORT)
    bad = [
        ["uninstall", EXPORT, "--by", "human:carol", "--reason", "retire", "--at", _at(1)],
        ["uninstall", EXPORT, "--confirm", "--reason", "retire", "--at", _at(1)],
        ["uninstall", EXPORT, "--confirm", "--by", "agent:robot", "--reason", "retire", "--at", _at(1)],
        ["uninstall", EXPORT, "--confirm", "--by", "human:carol", "--at", _at(1)],
        ["uninstall", EXPORT, "--confirm", "--by", "human:carol", "--reason", " ", "--at", _at(1)],
    ]
    for args in bad:
        _rej(root, "NF-PLC-005", *args, exit_code=1)
        assert _bytes(root, EXPORT) == raw and _rec(root, EXPORT)["status"] == "enabled", args
    r = _do(root, "uninstall", EXPORT, "--confirm", "--by", "human:carol",
            "--reason", "retire export assistant after migration", "--at", _at(2))
    assert r["action"] == "uninstall" and r["from"] == "enabled" and r["to"] == "uninstalled" and r["status"] == "uninstalled"
    assert r["from_version"] == "1.1.0" and r["to_version"] is None and r["active_version"] is None
    assert r["config_preserved"] and r["config_digest"] == before["config_digest"]
    assert r["tombstone"] == {"previous_status": "enabled", "previous_version": "1.1.0",
                              "reason": "retire export assistant after migration", "by": "human:carol", "at": _at(2)}
    assert r["history_entry"]["action"] == "uninstall" and r["history_entry"]["from"] == "enabled"
    assert r["history_entry"]["to"] == "uninstalled" and r["history_entry"]["from_version"] == "1.1.0"
    assert r["history_entry"]["to_version"] is None and r["history_entry"]["permission_delta"] is None
    rec = _rec(root, EXPORT)
    assert rec["status"] == "uninstalled" and rec["active_version"] is None and rec["pending_upgrade"] is None
    assert rec["config"] == cfg and rec["config_digest"] == before["config_digest"] and rec["consent"] == before["consent"]
    assert rec["versions"] == before["versions"] and rec["history"][:-1] == before["history"]
    assert rec["tombstone"] == r["tombstone"]
    show = _do(root, "show", EXPORT)
    assert show["plugin"]["config"] == cfg and show["plugin"]["config_digest"] == before["config_digest"]
    assert _do(root, "verify", EXPORT)["state"] == "current"
    raw_un = _bytes(root, EXPORT)
    for args in [
        ("enable", EXPORT, "--at", _at(3)),
        ("disable", EXPORT, "--reason", "x", "--at", _at(3)),
        ("rollback", EXPORT, "--at", _at(3)),
        ("upgrade", EXPORT, "--to", "1.2.0", "--at", _at(3)),
        ("ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "x", "--at", _at(3)),
        ("uninstall", EXPORT, "--confirm", "--by", "human:alice", "--reason", "again", "--at", _at(3)),
        ("install", EXPORT, "--version", "1.0.0", "--at", _at(3)),
    ]:
        _rej(root, "NF-PLC-005", *args, exit_code=1)
        assert _bytes(root, EXPORT) == raw_un, args
    root2 = tmp_path / "root2"
    _do(root2, "install", EXPORT, "--version", "1.0.0", "--by", "human:alice", "--at", _at(0))
    _do(root2, "upgrade", EXPORT, "--to", "1.1.0", "--by", "human:alice", "--at", _at(1))
    ru = _do(root2, "uninstall", EXPORT, "--confirm", "--by", "human:carol",
             "--reason", "abort pending upgrade and retire", "--at", _at(2))
    assert ru["status"] == "uninstalled" and ru["from"] == "pending_permission"
    assert ru["active_version"] is None and ru["pending_upgrade"] is None
    assert ru["tombstone"]["previous_status"] == "pending_permission" and ru["tombstone"]["previous_version"] == "1.0.0"
    rec2 = _rec(root2, EXPORT)
    assert rec2["pending_upgrade"] is None and rec2["active_version"] is None and rec2["tombstone"] == ru["tombstone"]
    assert _do(root2, "verify", EXPORT)["state"] == "current"


# ====================================================================== T11
def test_t11_invalid_transitions_and_bad_inputs_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "root"
    lst = _do(root, "list")
    assert lst["count"] == 0 and lst["plugins"] == []
    assert not root.exists()
    for args in [("show", EXPORT), ("history", EXPORT), ("verify", EXPORT), ("enable", EXPORT),
                 ("disable", EXPORT, "--reason", "x"), ("rollback", EXPORT), ("upgrade", EXPORT, "--to", "1.1.0"),
                 ("ack", EXPORT, "--confirm", "--by", "human:a", "--reason", "x"),
                 ("uninstall", EXPORT, "--confirm", "--by", "human:a", "--reason", "x")]:
        env = _pl(*args, root=root).envelope()
        assert env["error"]["code"] == "NF-PLC-002" and env["exit"] == 3, (args, env)
    assert not root.exists()
    _do(root, "install", EXPORT, "--version", "1.0.0", "--config", str(FX / "initial_config.json"),
        "--by", "human:alice", "--at", _at(0))
    raw = _bytes(root, EXPORT)
    rejs = [
        ("NF-PLC-005", 1, ["ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "nothing pending", "--at", _at(1)]),
        ("NF-PLC-005", 1, ["rollback", EXPORT, "--at", _at(1)]),
        ("NF-PLC-005", 1, ["rollback", EXPORT, "--to", "1.1.0", "--at", _at(1)]),
        ("NF-PLC-005", 1, ["upgrade", EXPORT, "--to", "1.0.0", "--at", _at(1)]),
        ("NF-PLC-005", 1, ["upgrade", EXPORT, "--to", "0.9.0", "--at", _at(1)]),
        ("NF-PLC-005", 1, ["disable", EXPORT, "--at", _at(1)]),
        ("NF-PLC-001", 2, ["install", "Bad ID", "--version", "1.0.0", "--at", _at(1)]),
        ("NF-PLC-001", 2, ["install", "com.nf.another", "--version", "1.2", "--at", _at(1)]),
        ("NF-PLC-001", 2, ["upgrade", EXPORT, "--to", "1.1", "--at", _at(1)]),
        ("NF-PLC-001", 2, ["enable", EXPORT, "--at", "2026-12-20 01:00:00"]),
        ("NF-PLC-001", 2, ["enable", EXPORT, "--at", _at(2), "--expect-digest", "abc"]),
        ("NF-PLC-001", 2, ["install", "com.nf.x", "--version", "1.0.0", "--config-json", "{\"a\": 1.5}", "--at", _at(1)]),
        ("NF-PLC-001", 2, ["install", "com.nf.x", "--version", "1.0.0", "--config-json", "[1,2]", "--at", _at(1)]),
        ("NF-PLC-001", 2, ["install", "com.nf.x", "--version", "1.0.0", "--config", str(tmp_path / "nope.json"), "--at", _at(1)]),
    ]
    for code, exit_code, args in rejs:
        _rej(root, code, *args, exit_code=exit_code)
        assert _bytes(root, EXPORT) == raw, args
    _do(root, "upgrade", EXPORT, "--to", "1.1.0", "--by", "human:alice", "--at", _at(2))
    rawp = _bytes(root, EXPORT)
    for args in [("enable", EXPORT, "--at", _at(3)), ("disable", EXPORT, "--reason", "x", "--at", _at(3)),
                 ("rollback", EXPORT, "--at", _at(3)), ("upgrade", EXPORT, "--to", "1.2.0", "--at", _at(3)),
                 ("uninstall", EXPORT, "--at", _at(3))]:
        _rej(root, "NF-PLC-005", *args, exit_code=1)
        assert _bytes(root, EXPORT) == rawp, args
    _do(root, "ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "approve", "--at", _at(4))
    bad_root = tmp_path / "bundles-bad"
    shutil.copytree(BUNDLES, bad_root)
    root3 = tmp_path / "root3"
    cases = [
        ("com.nf.bad-dup", "1.0.0", {"schema": "nf-plugin-bundle/1", "id": "com.nf.bad-dup", "name": "Bad Dup", "version": "1.0.0", "permissions": ["workspace.read", "workspace.read"]}),
        ("com.nf.bad-key", "1.0.0", {"schema": "nf-plugin-bundle/1", "id": "com.nf.bad-key", "name": "Bad Key", "version": "1.0.0", "permissions": ["workspace.read"], "unknown": True}),
        ("com.nf.bad-semver", "1.0.0", {"schema": "nf-plugin-bundle/1", "id": "com.nf.bad-semver", "name": "Bad Sem", "version": "01.0.0", "permissions": ["workspace.read"]}),
        ("com.nf.bad-entry", "1.0.0", {"schema": "nf-plugin-bundle/1", "id": "com.nf.bad-entry", "name": "Bad Entry", "version": "1.0.0", "permissions": ["workspace.read"], "entry": "../evil.py"}),
        ("com.nf.bad-schema", "1.0.0", {"schema": "nf-plugin-bundle/2", "id": "com.nf.bad-schema", "name": "Bad Schema", "version": "1.0.0", "permissions": ["workspace.read"]}),
        ("com.nf.bad-perm", "1.0.0", {"schema": "nf-plugin-bundle/1", "id": "com.nf.bad-perm", "name": "Bad Perm", "version": "1.0.0", "permissions": ["Workspace Read!"]}),
        ("com.nf.bad-id", "1.0.0", {"schema": "nf-plugin-bundle/1", "id": "Different.Id", "name": "Bad Id", "version": "1.0.0", "permissions": ["workspace.read"]}),
        ("com.nf.bad-ver", "1.0.0", {"schema": "nf-plugin-bundle/1", "id": "com.nf.bad-ver", "name": "Bad Ver", "version": "1.0.1", "permissions": ["workspace.read"]}),
    ]
    for pid, ver, manifest in cases:
        p = bad_root / pid / ver / "plugin.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes((json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        _rej(root3, "NF-PLC-003", "install", pid, "--version", ver, "--bundles", str(bad_root), "--at", _at(5), exit_code=3)
        assert not pl.record_path(root3, pid).exists(), pid
    (bad_root / "com.nf.nofile" / "1.0.0").mkdir(parents=True, exist_ok=True)
    _rej(root3, "NF-PLC-002", "install", "com.nf.nofile", "--version", "1.0.0", "--bundles", str(bad_root), "--at", _at(5), exit_code=3)
    assert not pl.record_path(root3, "com.nf.nofile").exists()
    cfgp = tmp_path / "float.json"
    cfgp.write_bytes(b"{\"ratio\": 1.5}\n")
    _rej(root3, "NF-PLC-001", "install", WORDS, "--version", "1.0.0", "--config", str(cfgp), "--at", _at(5), exit_code=2)
    assert not pl.record_path(root3, WORDS).exists()
    assert not root3.exists() or not any(pl.store_dir(root3).glob("*.tmp"))
    assert _do(root, "verify", EXPORT)["state"] == "current"


# ====================================================================== T12
def test_t12_tamper_record_all_fields_fail_invalid_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _do(root, "install", EXPORT, "--version", "1.0.0", "--config", str(FX / "initial_config.json"),
        "--by", "human:alice", "--at", _at(0))
    _do(root, "disable", EXPORT, "--reason", "pause", "--at", _at(1))
    _do(root, "enable", EXPORT, "--at", _at(2))
    _do(root, "upgrade", EXPORT, "--to", "1.1.0", "--by", "human:alice", "--at", _at(3))
    _do(root, "ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "approve write", "--at", _at(4))
    orig = _bytes(root, EXPORT)
    rec = _rec(root, EXPORT)
    pending_obj = {"from_version": "1.1.0", "to_version": "1.2.0", "added": ["clipboard.write"], "removed": [],
                   "requested_at": _at(39), "requested_by": "human:alice", "reason": "x",
                   "manifest_digest": "0" * 64, "manifest_sha256": "0" * 64}
    tomb_obj = {"previous_status": "enabled", "previous_version": "1.1.0", "reason": "x", "by": "human:alice", "at": _at(39)}

    def check(label: str, mut, resign: bool = True) -> None:
        r = copy.deepcopy(rec)
        mut(r)
        if resign:
            r["record_digest"] = digest({k: v for k, v in r.items() if k != "record_digest"})
        raw = canonical_bytes(r) + NL
        assert raw != orig, label
        pl.record_path(root, EXPORT).write_bytes(raw)
        rep = _verify_fail(root, EXPORT, "NF-PLC-003", "invalid")
        assert rep["counts"]["invalid"] >= 1, label
        assert pl.record_path(root, EXPORT).read_bytes() == raw, label
        for args in (("show", EXPORT), ("history", EXPORT), ("disable", EXPORT, "--reason", "try", "--at", _at(40))):
            env = _pl(*args, root=root).envelope()
            assert env["error"]["code"] == "NF-PLC-003", (label, args, env["error"])
            assert pl.record_path(root, EXPORT).read_bytes() == raw, label
        env = _pl("list", root=root).envelope()
        assert env["error"]["code"] == "NF-PLC-003", (label, env["error"])
        pl.record_path(root, EXPORT).write_bytes(orig)
        assert _do(root, "verify", EXPORT)["state"] == "current", label

    check("status_no_resign", lambda r: r.update(status="disabled"), False)
    check("config_no_resign", lambda r: r["config"].update(format="pdf"), False)
    check("config_resign_digest", lambda r: r["config"].update(format="pdf"), True)
    check("record_digest", lambda r: r.update(record_digest="0" * 64), False)
    check("consent_permissions", lambda r: r["consent"].update(permissions=["workspace.read", "clipboard.write"]), True)
    check("consent_granted_by", lambda r: r["consent"].update(granted_by="human:mallory"), True)
    check("consent_granted_at", lambda r: r["consent"].update(granted_at=_at(41)), True)
    check("active_version", lambda r: r.update(active_version="1.0.0"), True)
    check("history_status_to", lambda r: r["history"][-1].update(to="pending_permission"), True)
    check("history_seq", lambda r: r["history"][2].update(seq=7), True)
    check("history_version_chain", lambda r: r["history"][2].update(to_version="1.2.0"), True)
    check("history_pop", lambda r: r["history"].pop(), True)
    check("history_delta", lambda r: r["history"][-1]["permission_delta"].update(added=[]), True)
    check("versions_manifest_digest", lambda r: r["versions"][0].update(manifest_digest="0" * 64), True)
    check("versions_bundle_path", lambda r: r["versions"][0].update(bundle_path=EXPORT + "/9.9.9/plugin.json"), True)
    check("pending_unexpected", lambda r: r.update(pending_upgrade=copy.deepcopy(pending_obj)), True)
    check("tombstone_unexpected", lambda r: r.update(tombstone=copy.deepcopy(tomb_obj)), True)
    check("schema", lambda r: r.update(schema="nf-plugin-installed/2"), True)
    check("extra_key", lambda r: r.update(extra="x"), True)
    check("record_id", lambda r: r.update(id=WORDS), True)
    check("status_bad", lambda r: r.update(status="paused"), True)
    check("unknown_action", lambda r: r["history"][1].update(action="melt"), True)
    check("versions_duplicate", lambda r: r["versions"].append(copy.deepcopy(r["versions"][0])), True)
    check("reason_non_resigned", lambda r: r["history"][3].update(reason="rewritten"), False)
    raw_cases = [
        ("bom", BOM + orig),
        ("crlf", orig.replace(NL, b"\r\n")),
        ("indent", (json.dumps(rec, ensure_ascii=False, indent=2) + "\n").encode("utf-8")),
        ("extra_lf", orig + NL),
        ("truncated", orig[:-12]),
        ("not_json", b"{not json\n"),
        ("empty", b""),
    ]
    for label, raw in raw_cases:
        pl.record_path(root, EXPORT).write_bytes(raw)
        _verify_fail(root, EXPORT, "NF-PLC-003", "invalid")
        assert pl.record_path(root, EXPORT).read_bytes() == raw, label
        pl.record_path(root, EXPORT).write_bytes(orig)
        assert _do(root, "verify", EXPORT)["state"] == "current"
    bad_raw = canonical_bytes({**rec, "status": "disabled"}) + NL
    pl.record_path(root, EXPORT).write_bytes(bad_raw)
    _rej(root, "NF-PLC-003", "disable", EXPORT, "--reason", "try to disable tampered", "--at", _at(30), exit_code=3)
    _rej(root, "NF-PLC-003", "show", EXPORT, exit_code=3)
    _rej(root, "NF-PLC-003", "history", EXPORT, exit_code=3)
    _rej(root, "NF-PLC-003", "enable", EXPORT, "--at", _at(30), exit_code=3)
    _rej(root, "NF-PLC-003", "upgrade", EXPORT, "--to", "1.2.0", "--at", _at(30), exit_code=3)
    _rej(root, "NF-PLC-003", "rollback", EXPORT, "--at", _at(30), exit_code=3)
    _rej(root, "NF-PLC-003", "uninstall", EXPORT, "--confirm", "--by", "human:alice", "--reason", "x", "--at", _at(30), exit_code=3)
    assert pl.record_path(root, EXPORT).read_bytes() == bad_raw
    pl.record_path(root, EXPORT).write_bytes(orig)
    assert _do(root, "verify", EXPORT)["state"] == "current"
    # pending_permission record tamper variants (re-signed semantic inconsistencies)
    root2 = tmp_path / "root2"
    _do(root2, "install", EXPORT, "--version", "1.0.0", "--at", _at(0))
    _do(root2, "upgrade", EXPORT, "--to", "1.1.0", "--at", _at(1))
    prec = _rec(root2, EXPORT)
    praw = _bytes(root2, EXPORT)
    pending_muts = [
        ("pending_added_extra", lambda r: r["pending_upgrade"].update(added=["workspace.write", "clipboard.write"])),
        ("pending_removed_wrong", lambda r: r["pending_upgrade"].update(removed=["workspace.read"])),
        ("pending_requested_by", lambda r: r["pending_upgrade"].update(requested_by="human:mallory")),
        ("pending_to_not_newer", lambda r: r["pending_upgrade"].update(to_version="1.0.0")),
        ("pending_missing", lambda r: r.update(pending_upgrade=None)),
        ("pending_history_delta_null", lambda r: r["history"][-1].update(permission_delta=None)),
        ("pending_status_enabled", lambda r: r.update(status="enabled")),
        ("pending_target_manifest_digest", lambda r: r["pending_upgrade"].update(manifest_digest="0" * 64)),
    ]
    for label, mut in pending_muts:
        r = copy.deepcopy(prec)
        mut(r)
        r["record_digest"] = digest({k: v for k, v in r.items() if k != "record_digest"})
        raw = canonical_bytes(r) + NL
        pl.record_path(root2, EXPORT).write_bytes(raw)
        _verify_fail(root2, EXPORT, "NF-PLC-003", "invalid")
        assert pl.record_path(root2, EXPORT).read_bytes() == raw, label
        _rej(root2, "NF-PLC-003", "ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "approve", "--at", _at(2), exit_code=3)
        assert pl.record_path(root2, EXPORT).read_bytes() == raw, label
        pl.record_path(root2, EXPORT).write_bytes(praw)
        assert _do(root2, "verify", EXPORT)["state"] == "current", label


# ====================================================================== T13
def test_t13_stale_bundle_changed_missing_and_expect_digest(tmp_path: Path) -> None:
    broot = _copy_bundles(tmp_path, "bundles-work")
    root = tmp_path / "root"
    _do(root, "install", EXPORT, "--version", "1.0.0", "--config", str(FX / "initial_config.json"),
        "--by", "human:alice", "--at", _at(0), bundles=broot)
    orig_rec = _bytes(root, EXPORT)
    b10 = broot / EXPORT / "1.0.0" / "plugin.json"
    b10_orig = b10.read_bytes()
    assert _do(root, "verify", EXPORT, bundles=broot)["state"] == "current"
    m = loads_strict(b10_orig)
    m["name"] = m["name"] + " (edited)"
    b10.write_bytes((json.dumps(m, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    rep = _verify_fail(root, EXPORT, "NF-PLC-004", "stale", bundles=broot)
    assert rep["issues"][0]["code"] == "bundle_changed" and rep["counts"]["invalid"] == 0
    env = _pl("show", EXPORT, root=root, bundles=broot).envelope()
    assert env["error"]["code"] == "NF-PLC-004" and env["exit"] == 3
    _rej(root, "NF-PLC-004", "disable", EXPORT, "--reason", "pause", "--at", _at(1), bundles=broot, exit_code=3)
    _rej(root, "NF-PLC-004", "history", EXPORT, bundles=broot, exit_code=3)
    _rej(root, "NF-PLC-004", "list", bundles=broot, exit_code=3)
    assert _bytes(root, EXPORT) == orig_rec
    b10.write_bytes(b10_orig)
    assert _do(root, "verify", EXPORT, bundles=broot)["state"] == "current"
    b10.unlink()
    rep = _verify_fail(root, EXPORT, "NF-PLC-004", "stale", bundles=broot)
    assert rep["issues"][0]["code"] == "bundle_missing" and rep["counts"]["invalid"] == 0
    _rej(root, "NF-PLC-004", "enable", EXPORT, "--at", _at(1), bundles=broot, exit_code=3)
    assert _bytes(root, EXPORT) == orig_rec
    b10.write_bytes(b10_orig)
    assert _do(root, "verify", EXPORT, bundles=broot)["state"] == "current"
    _do(root, "upgrade", EXPORT, "--to", "1.1.0", "--by", "human:alice", "--at", _at(2), bundles=broot)
    praw = _bytes(root, EXPORT)
    b11 = broot / EXPORT / "1.1.0" / "plugin.json"
    b11_orig = b11.read_bytes()
    mm = loads_strict(b11_orig)
    mm["permissions"] = ["workspace.read", "workspace.write", "clipboard.write"]
    b11.write_bytes((json.dumps(mm, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    rep = _verify_fail(root, EXPORT, "NF-PLC-004", "stale", bundles=broot)
    assert any(i["code"] == "pending_bundle_changed" for i in rep["issues"])
    _rej(root, "NF-PLC-004", "ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "approve",
         "--at", _at(3), bundles=broot, exit_code=3)
    assert _bytes(root, EXPORT) == praw and _rec(root, EXPORT)["status"] == "pending_permission"
    b11.write_bytes(b11_orig)
    assert _do(root, "verify", EXPORT, bundles=broot)["state"] == "current"
    b11.unlink()
    rep = _verify_fail(root, EXPORT, "NF-PLC-004", "stale", bundles=broot)
    assert any(i["code"] == "pending_bundle_missing" for i in rep["issues"])
    _rej(root, "NF-PLC-004", "ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "approve",
         "--at", _at(3), bundles=broot, exit_code=3)
    assert _bytes(root, EXPORT) == praw
    b11.write_bytes(b11_orig)
    rec_p = _rec(root, EXPORT)
    ok = _do(root, "ack", EXPORT, "--confirm", "--by", "human:alice", "--reason", "approve workspace.write",
             "--at", _at(4), "--expect-digest", rec_p["record_digest"], bundles=broot)
    assert ok["status"] == "enabled" and ok["active_version"] == "1.1.0"
    cur_rec = _rec(root, EXPORT)
    cur_raw = _bytes(root, EXPORT)
    _rej(root, "NF-PLC-004", "disable", EXPORT, "--reason", "pause", "--at", _at(5),
         "--expect-digest", rec_p["record_digest"], bundles=broot, exit_code=3)
    assert _bytes(root, EXPORT) == cur_raw
    env = _pl("verify", EXPORT, "--expect-digest", rec_p["record_digest"], root=root, bundles=broot).envelope()
    assert env["error"]["code"] == "NF-PLC-004" and env["exit"] == 3
    rep = env["result"]
    assert rep["state"] == "stale" and any(i["code"] == "expected_digest_mismatch" for i in rep["issues"])
    assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
    env = _pl("show", EXPORT, "--expect-digest", rec_p["record_digest"], root=root, bundles=broot).envelope()
    assert env["error"]["code"] == "NF-PLC-004"
    env = _pl("list", root=root, bundles=broot).envelope()
    assert env["exit"] == 0 and env["result"]["count"] == 1
    assert _bytes(root, EXPORT) == cur_raw
    assert _do(root, "verify", EXPORT, "--expect-digest", cur_rec["record_digest"], bundles=broot)["state"] == "current"
    rd = _do(root, "disable", EXPORT, "--reason", "pause with fresh digest", "--at", _at(6),
             "--expect-digest", cur_rec["record_digest"], bundles=broot)
    assert rd["status"] == "disabled" and rd["config_digest"] == cur_rec["config_digest"]
    assert _do(root, "verify", EXPORT, bundles=broot)["state"] == "current"


# ====================================================================== T14
def test_t14_cli_human_performance_hygiene_regression_exactly_14(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    res = run_cli("--json", "plugin-lifecycle", "list", "--root", str(root))
    env = res.envelope()
    assert env["exit"] == 0 and env["result"]["count"] == 0 and not root.exists()
    broot = _copy_bundles(tmp_path, "bundles-cli")
    res = run_cli("--json", "plugin-lifecycle", "--bundles", str(broot), "install", WORDS, "--version", "1.0.0",
                  "--by", "human:alice", "--at", _at(0), "--root", str(root))
    env = res.envelope()
    assert env["exit"] == 0, env
    _validate("nf-plugin-lifecycle-action.schema.json", env["result"])
    h = run_cli("plugin-lifecycle", "show", WORDS, "--root", str(root), "--bundles", str(broot))
    assert h.returncode == 0 and "plugin-lifecycle show: " + WORDS in h.stdout
    assert "status=enabled" in h.stdout and "active_version=1.0.0" in h.stdout
    h2 = run_cli("plugin-lifecycle", "history", WORDS, "--root", str(root), "--bundles", str(broot))
    assert h2.returncode == 0 and "install" in h2.stdout and "#1" in h2.stdout and "history_digest:" in h2.stdout
    res = run_cli("--json", "plugin-lifecycle", "show", "com.nf.missing", "--root", str(root))
    env = res.envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-PLC-002" and env["error"]["message"] and env["error"]["fix"]
    res = run_cli("plugin-lifecycle", "show", "com.nf.missing", "--root", str(root))
    assert res.returncode == 3 and "NF-PLC-002" in res.stderr
    res = run_cli("--json", "plugin-lifecycle", "ack", WORDS, "--by", "human:alice", "--reason", "x", "--root", str(root))
    env = res.envelope()
    assert env["exit"] == 1 and env["error"]["code"] == "NF-PLC-005"
    hp = run_cli("plugin-lifecycle", "--help")
    assert hp.returncode == 0
    for word in ["install", "enable", "disable", "upgrade", "ack", "rollback", "uninstall", "show", "list", "history", "verify"]:
        assert word in hp.stdout, word
    leaf = run_cli("plugin-lifecycle", "ack", "--help")
    assert leaf.returncode == 0 and "--confirm" in leaf.stdout and "--by" in leaf.stdout and "--reason" in leaf.stdout
    parser = nf_cli.build_parser()
    top = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)][0]
    for old in ["a11y-route", "work-mode", "plugin-permissions", "context-action-bar", "drag-drop",
                "session-snapshot", "undo-tree", "window-object", "inline-help", "reading-set"]:
        assert old in top.choices, old
    start = time.perf_counter()
    for i in range(15):
        d = _do(root, "disable", WORDS, "--reason", "perf cycle", "--at", _at(10 + i * 2), bundles=broot)
        e = _do(root, "enable", WORDS, "--at", _at(11 + i * 2), bundles=broot)
        assert d["status"] == "disabled" and e["status"] == "enabled" and d["changed"] and e["changed"]
    v = _do(root, "verify", WORDS, bundles=broot)
    elapsed = time.perf_counter() - start
    assert v['state'] == 'current' and v['counts']['history'] == 1 + 30, elapsed
    perf_results.append(perf_gate.check_samples("v7_77_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    store = pl.store_dir(root)
    assert sorted(p.name for p in store.iterdir()) == [WORDS + ".json"]
    check_files = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, PLAN_DOC]
    check_files += sorted(SCHEMA_ROOT.glob("*.schema.json"))
    check_files += sorted((FX / "bundles").rglob("*.json")) + [FX / "examples.json", FX / "initial_config.json"]
    needle = "un" + "defined"
    for p in check_files:
        raw = p.read_bytes()
        assert not raw.startswith(BOM), p
        assert b"\r" not in raw, p
        raw.decode("utf-8")
    for p in check_files:
        if p == CLI_DOC:
            continue
        assert needle not in p.read_text(encoding="utf-8"), p
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert tests == EXPECTED_TESTS and len(tests) == 14
    perf_gate.enforce(perf_results)
