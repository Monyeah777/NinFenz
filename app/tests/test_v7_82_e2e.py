"""V7-82 扩展源与更新通道（nf-extension-update/1）e2e（14 道）。

覆盖 S1–S5：source/registry/index/candidate/installed/scan/update-list/diff/upgrade/rollback/verify/source-result
12 份 closed schema + NF-EXTU-001..008；folder/真实 zip/intranet-mirror 三源登记与只读 scan/list-updates；
多源/同版异摘要/同源多版本冲突必须 --source（同源再加 --version）；diff-update 只读零写展示 version/metadata/
permissions/files added removed changed(path/sha256/bytes)/digest 与新增权限提醒；install/upgrade 写闸（--confirm +
具名人类 --by + 非空 --reason）与歧义/摘要/源重验、payload 复制、previous/history/state_digest；rollback 回上一已装
版本 exact 旧 files/permissions/digest、history 留、无 previous 拒、可再升级；tamper/stale/zip 路径逃逸/坏 index/
已装与快照与 history 篡改；CLI --json/human/性能/回归/hygiene。全程 isolated tmp_path，无 sleep/重试/网络。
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
import stat
import sys
import time
import zipfile
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import extension_update as eu  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "extension_update"
SCHEMA_ROOT = SCHEMA_DIR / "extension_update"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-82_EXTENSION_SOURCES_UPDATE_CHANNELS_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "extension_update.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "extension_update_cmd.py"
TEST_FILE = Path(__file__).resolve()
CODES_FILE = SCHEMA_DIR / "error_codes.json"
NL = bytes([10])
BOM = bytes([0xEF, 0xBB, 0xBF])
EXT = "com.nf.export"
AT1 = "2026-12-20T02:00:00Z"
AT2 = "2026-12-20T02:10:00Z"

SCHEMA_FILES = [
    "nf-extension-source.schema.json",
    "nf-extension-source-registry.schema.json",
    "nf-extension-index.schema.json",
    "nf-extension-candidate.schema.json",
    "nf-extension-installed.schema.json",
    "nf-extension-scan.schema.json",
    "nf-extension-update-list.schema.json",
    "nf-extension-diff.schema.json",
    "nf-extension-upgrade.schema.json",
    "nf-extension-rollback.schema.json",
    "nf-extension-verify.schema.json",
    "nf-extension-source-result.schema.json",
]
SUBCOMMANDS = ["add", "list", "remove", "scan", "list-updates", "diff-update", "install", "upgrade", "rollback", "show", "verify"]
ERROR_CODES = {
    "NF-EXTU-001": 2, "NF-EXTU-002": 3, "NF-EXTU-003": 3, "NF-EXTU-004": 3,
    "NF-EXTU-005": 1, "NF-EXTU-006": 3, "NF-EXTU-007": 3, "NF-EXTU-008": 3,
}
EXPECTED_TESTS = [
    "test_t01_schemas_errorcodes_cli_docs_pure_python_exactly_14",
    "test_t02_fixtures_lf_pins_examples_replay_and_diff_baseline",
    "test_t03_add_three_kinds_scan_list_updates_readonly_conflict_bad_source",
    "test_t04_zip_security_and_bad_index_payload_resilience",
    "test_t05_diff_update_readonly_metadata_permissions_files_plan",
    "test_t06_upgrade_write_gate_human_reason_zero_write",
    "test_t07_install_upgrade_confirm_applies_previous_history_verify",
    "test_t08_rollback_exact_previous_null_reject_reupgrade_and_target_tamper",
    "test_t09_conflicts_priority_same_version_diff_digest_same_source_versions",
    "test_t10_install_first_time_and_ambiguous_priority_selection",
    "test_t11_installed_record_history_store_tamper_matrix_verify_invalid",
    "test_t12_source_tamper_stale_plan_expect_digest_reseal_retry",
    "test_t13_registry_remove_show_verify_expect_digest_stale_registry_tamper",
    "test_t14_cli_subprocess_json_human_help_exit_perf_regression_hygiene",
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


def _seed(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(FX / "installed_store", root / "extension-store")
    return root


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def _build_zip(tmp_path: Path, name: str = "zip_source.zip", source_dir: Path | None = None) -> Path:
    src = source_dir or (FX / "zip_source")
    zp = tmp_path / name
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                zi = zipfile.ZipInfo(p.relative_to(src).as_posix(), date_time=(2026, 12, 20, 1, 30, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(zi, p.read_bytes())
    return zp


def _add_folder(root: Path, sid: str = "src_folder", priority: int = 100) -> dict:
    return eu.add_source(root, sid, "folder", str(FX / "folder_source"), priority=priority)


def _add_intranet(root: Path, sid: str = "src_intranet", priority: int = 100) -> dict:
    return eu.add_source(root, sid, "intranet-mirror", str(FX / "intranet_source"), priority=priority)


def _add_zip(root: Path, tmp_path: Path, sid: str = "src_zip", priority: int = 100, name: str = "zip_source.zip") -> dict:
    return eu.add_source(root, sid, "zip", str(_build_zip(tmp_path, name=name)), priority=priority)


def _expect(fn, code: str, msg: str = "") -> AppError:
    try:
        fn()
    except AppError as exc:
        assert exc.code == code, (exc.code, exc.message, msg)
        return exc
    raise AssertionError("期望 %s 但未抛错: %s" % (code, msg))


def _upgrade_folder(root: Path, alice: str = "alice", at: str = AT1) -> tuple:
    df = eu.diff_update(root, EXT, source="src_folder")
    up = eu.upgrade(root, EXT, source="src_folder", confirm=True, by=alice, reason="升级到 HTML 导出", at=at,
                    plan_digest=df["plan_digest"])
    return df, up


def _upgraded_root(tmp_path: Path, name: str = "root") -> tuple:
    root = _seed(tmp_path, name)
    _add_folder(root)
    df, up = _upgrade_folder(root)
    return root, df, up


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
    env = _run_inproc(["--json", "extension-source", *args]).envelope()
    assert env["exit"] == 0 and env["ok"] is True and env["error"] is None, env
    return env["result"]


def _reexpect(code: str, *args: str) -> dict:
    env = _run_inproc(["--json", "extension-source", *args]).envelope()
    assert env["ok"] is False and env["exit"] != 0 and env["error"]["code"] == code, (args, env.get("error"))
    return env


def _index_obj(candidates: list, source_dir: Path | None = None) -> dict:
    idx = {"schema": eu.INDEX_SCHEMA, "extensions": candidates}
    idx["index_digest"] = digest({"schema": eu.INDEX_SCHEMA, "extensions": candidates})
    return idx


def _reseal_candidate(c: dict, **overrides) -> dict:
    """按候选字段重算 manifest_digest/candidate_digest（用于构造合法变体）。"""
    c = copy.deepcopy(c)
    c.update(overrides)
    md = eu._manifest_digest(c["id"], c["version"], c["manifest"], c["permissions"], c["files"])
    c["manifest_digest"] = md
    c["candidate_digest"] = eu._candidate_digest(c["id"], c["version"], c["manifest"], c["permissions"], c["files"], md)
    return c


def _first_candidate(source_dir: Path) -> dict:
    idx = loads_strict((source_dir / "index.json").read_bytes())
    return idx["extensions"][0]


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _write_canon(path: Path, obj) -> None:
    _write_bytes(path, canonical_bytes(obj) + NL)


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
    # 坏形状被 closed schema 拒
    _invalid("nf-extension-source.schema.json", {"schema": "nf-extension-source/1", "id": "x", "kind": "ftp", "path": "p"})
    _invalid("nf-extension-index.schema.json", {"schema": "nf-extension-index/1", "extensions": [], "index_digest": "0" * 64, "extra": 1})
    _invalid("nf-extension-candidate.schema.json", {"id": EXT, "version": "1.0", "manifest": {"name": "x"}, "permissions": [], "files": [], "manifest_digest": "0" * 64, "candidate_digest": "0" * 64})

    codes = {row["code"]: row for row in loads_strict(CODES_FILE.read_bytes())["codes"]}
    for code, exit_code in ERROR_CODES.items():
        assert code in codes, code
        assert codes[code]["exit"] == exit_code, code
        assert codes[code]["message"] and codes[code]["fix"], code
    # 纯 Python：核心模块仅标准库 + canonical/errors
    allowed = {"__future__", "datetime", "json", "os", "re", "shutil", "stat", "tempfile", "zipfile", "pathlib", "typing", "canonical", "errors"}
    tree = ast.parse(MODULE.read_bytes())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in allowed, alias.name
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            assert root in allowed, node.module
    src_text = MODULE.read_text(encoding="utf-8")
    for banned in ("jsonschema", "pydantic", "yaml", "requests", "urllib", "http.client", "socket", "subprocess"):
        assert banned not in src_text, banned
    assert "urllib" not in CMD_MODULE.read_text(encoding="utf-8")
    # CLI 子命令与 docs §144 / plan §10
    parser = nf_cli.build_parser()
    sub = next(a for a in parser._actions if isinstance(a, __import__("argparse")._SubParsersAction))
    assert "extension-source" in sub.choices
    es = sub.choices["extension-source"]
    es_sub = next(a for a in es._actions if isinstance(a, __import__("argparse")._SubParsersAction))
    assert sorted(es_sub.choices) == sorted(SUBCOMMANDS), sorted(es_sub.choices)
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 144." in doc and "nf extension-source" in doc and "NF-EXTU-001" in doc and "intranet-mirror" in doc
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan or "§10" in plan
    assert "V7-82" in plan and "NF-EXTU-001" in plan
    names = [n.name for n in ast.parse(TEST_FILE.read_bytes()).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert names == EXPECTED_TESTS, names
    assert len(names) == 14


# ---------------------------------------------------------------- T02
def test_t02_fixtures_lf_pins_examples_replay_and_diff_baseline(tmp_path: Path) -> None:
    examples = loads_strict((FX / "examples.json").read_bytes())
    pins = examples["pins"]
    actual = {}
    for p in sorted(FX.rglob("*")):
        if p.is_file() and p.name != "examples.json":
            rel = p.relative_to(FX).as_posix()
            data = p.read_bytes()
            assert not data.startswith(BOM) and b"\r" not in data, rel
            data.decode("utf-8")
            if p.suffix == ".json":
                loads_strict(data)
            actual[rel] = {"bytes": len(data), "sha256": sha256_hex(data)}
    assert actual == pins, (set(actual) ^ set(pins))
    assert len(pins) == 17
    for name in ("examples.json",):
        raw = (FX / name).read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL)
    # index/installed fixtures 可加载且摘要与 examples 一致
    for d in ("folder_source", "intranet_source", "zip_source"):
        idx = loads_strict((FX / d / "index.json").read_bytes())
        _validate("nf-extension-index.schema.json", idx)
        assert idx["index_digest"] == examples["sources"][d]["index_digest"]
        assert idx["extensions"][0]["candidate_digest"] == examples["sources"][d]["candidate_digest"]
    rec = loads_strict((FX / "installed_store" / "com.nf.export.json").read_bytes())
    _validate("nf-extension-installed.schema.json", rec)
    assert rec["state_digest"] == examples["baseline"]["state_digest"]
    assert rec["versions"][0]["digest"] == examples["baseline"]["active_version_digest"]
    assert rec["history"][0]["history_digest"] == examples["baseline"]["history_digest"]
    # fixture store 复制后 show 重验：摘要/文件字节全对
    root = _seed(tmp_path)
    rec2 = eu.show(root, EXT)
    _validate("nf-extension-installed.schema.json", rec2)
    assert rec2 == rec
    vf = eu.verify(root)
    _validate("nf-extension-verify.schema.json", vf)
    assert vf["state"] == "current" and vf["counts"]["installed"] == 1
    # examples 记录 folder diff 预期与真实 diff 一致
    _add_folder(root)
    df = eu.diff_update(root, EXT, source="src_folder")
    exp = examples["expected_diff_folder_1_2_0"]
    assert df["from"]["version"] == exp["from"] and df["to"]["version"] == exp["to"]
    assert [x["key"] for x in df["metadata"]["added"]] == exp["metadata_added"]
    assert [x["key"] for x in df["metadata"]["removed"]] == exp["metadata_removed"]
    assert [x["key"] for x in df["metadata"]["changed"]] == exp["metadata_changed"]
    assert df["permissions"]["added"] == exp["permissions_added"]
    assert df["permissions"]["removed"] == exp["permissions_removed"]
    assert [x["path"] for x in df["files"]["added"]] == exp["files_added"]
    assert [x["path"] for x in df["files"]["removed"]] == exp["files_removed"]
    assert [x["path"] for x in df["files"]["changed"]] == exp["files_changed"]
    assert "README.txt" not in [x["path"] for k in ("added", "removed", "changed") for x in df["files"][k]]


# ---------------------------------------------------------------- T03
def test_t03_add_three_kinds_scan_list_updates_readonly_conflict_bad_source(tmp_path: Path) -> None:
    examples = loads_strict((FX / "examples.json").read_bytes())
    # 空 root：scan/list-updates 只读不创建任何目录
    empty = tmp_path / "empty"
    sc0 = eu.scan(empty)
    _validate("nf-extension-scan.schema.json", sc0)
    assert sc0["counts"] == {"sources": 0, "ok": 0, "invalid": 0, "candidates": 0, "indexes": 0}
    lu0 = eu.list_updates(empty)
    _validate("nf-extension-update-list.schema.json", lu0)
    assert lu0["updates"] == [] and lu0["counts"]["installed"] == 0
    assert not empty.exists(), "empty-root read commands must not create files/dirs"
    _expect(lambda: eu.show(empty, EXT), "NF-EXTU-002")
    assert not empty.exists()

    root = _seed(tmp_path)
    r1 = _add_folder(root, priority=10)
    r2 = _add_intranet(root, priority=20)
    r3 = _add_zip(root, tmp_path, priority=30)
    for r in (r1, r2, r3):
        _validate("nf-extension-source-result.schema.json", r)
        assert r["changed"] is True and r["count"] >= 1
    assert r1["source"]["kind"] == "folder" and r1["source"]["priority"] == 10
    assert r2["source"]["kind"] == "intranet-mirror"
    assert r3["source"]["kind"] == "zip" and r3["source"]["path"].endswith("zip_source.zip")
    # registry closed schema + canonical LF + digest
    reg_raw = (root / "extension-sources.json").read_bytes()
    assert reg_raw == canonical_bytes(loads_strict(reg_raw)) + NL and b"\r" not in reg_raw
    reg = loads_strict(reg_raw)
    _validate("nf-extension-source-registry.schema.json", reg)
    lst = eu.list_sources(root)
    _validate("nf-extension-source-result.schema.json", lst)
    assert [s["id"] for s in lst["sources"]] == ["src_folder", "src_intranet", "src_zip"]
    # 重复 id / 坏 kind / 不存在 / 类型不匹配 / priority 坏：001 零写
    before = _tree(tmp_path)
    _expect(lambda: eu.add_source(root, "src_folder", "folder", str(FX / "folder_source")), "NF-EXTU-001")
    _expect(lambda: eu.add_source(root, "src_bad", "ftp", str(FX / "folder_source")), "NF-EXTU-001")
    _expect(lambda: eu.add_source(root, "src_bad2", "folder", str(tmp_path / "missing")), "NF-EXTU-001")
    _expect(lambda: eu.add_source(root, "src_bad3", "zip", str(FX / "folder_source")), "NF-EXTU-001")
    _expect(lambda: eu.add_source(root, "src_bad4", "folder", str(FX / "folder_source"), priority=1000), "NF-EXTU-001")
    _expect(lambda: eu.add_source(root, "X", "folder", str(FX / "folder_source")), "NF-EXTU-001")
    assert before == _tree(tmp_path), "add rejects must be zero-write"

    # 三源 scan 只读：candidates/index_digest 来自三份 fixture
    installed_before = (root / "extension-store" / "com.nf.export.json").read_bytes()
    snapshot = _tree(root)
    sc = eu.scan(root)
    _validate("nf-extension-scan.schema.json", sc)
    assert sc["counts"] == {"sources": 3, "ok": 3, "invalid": 0, "candidates": 3, "indexes": 3}
    by_id = {s["id"]: s for s in sc["sources"]}
    for sid, d in (("src_folder", "folder_source"), ("src_intranet", "intranet_source"), ("src_zip", "zip_source")):
        assert by_id[sid]["state"] == "ok" and by_id[sid]["index_digest"] == examples["sources"][d]["index_digest"]
        assert by_id[sid]["candidates"][0]["candidate_digest"] == examples["sources"][d]["candidate_digest"]
    lu = eu.list_updates(root)
    _validate("nf-extension-update-list.schema.json", lu)
    assert lu["counts"]["installed"] == 1 and lu["counts"]["conflicts"] == 1 and lu["counts"]["updates"] == 3
    assert len(lu["updates"]) == 3 and all(u["conflict"] and not u["selected"] for u in lu["updates"])
    assert {(u["extension"], u["current_version"]) for u in lu["updates"]} == {(EXT, "1.1.0")}
    assert sorted(u["available_version"] for u in lu["updates"]) == ["1.2.0", "1.2.1", "1.3.0"]
    assert sorted(u["source"] for u in lu["updates"]) == ["src_folder", "src_intranet", "src_zip"]
    assert {u["source"]: u["candidate_digest"] for u in lu["updates"]} == {
        "src_folder": examples["sources"]["folder_source"]["candidate_digest"],
        "src_intranet": examples["sources"]["intranet_source"]["candidate_digest"],
        "src_zip": examples["sources"]["zip_source"]["candidate_digest"],
    }
    cf = lu["conflicts"][0]
    assert cf["extension"] == EXT and cf["reason"] == "multiple_candidates" and len(cf["candidates"]) == 3
    assert "source" in cf["message"] or "--source" in cf["message"]
    # scan + list-updates 不写 installed、不自动升级、不改 root 任何字节
    assert snapshot == _tree(root)
    assert (root / "extension-store" / "com.nf.export.json").read_bytes() == installed_before
    assert sorted(p.name for p in (root / "extension-store" / EXT).iterdir()) == ["1.1.0"]

    # 坏源（坏 JSON / 坏 zip）不崩：scan 与 list-updates 都如常返回 state invalid + reason，且仍列其他源更新
    bad_dir = tmp_path / "broken_folder"
    bad_dir.mkdir()
    (bad_dir / "index.json").write_bytes(b"{not json")
    bad_zip = tmp_path / "broken.zip"
    bad_zip.write_bytes(b"not a zip file")
    eu.add_source(root, "src_badfolder", "folder", str(bad_dir))
    eu.add_source(root, "src_badzip", "zip", str(bad_zip))
    sc2 = eu.scan(root)
    _validate("nf-extension-scan.schema.json", sc2)
    assert sc2["counts"]["sources"] == 5 and sc2["counts"]["ok"] == 3 and sc2["counts"]["invalid"] == 2
    bads = {s["id"]: s for s in sc2["sources"] if s["state"] == "invalid"}
    assert set(bads) == {"src_badfolder", "src_badzip"}
    assert bads["src_badfolder"]["reason"] == "index_invalid_json" and bads["src_badfolder"]["detail"]
    assert bads["src_badzip"]["reason"] == "zip_invalid"
    lu2 = eu.list_updates(root)
    _validate("nf-extension-update-list.schema.json", lu2)
    assert lu2["counts"]["invalid_sources"] == 2 and len(lu2["updates"]) == 3
    assert {s["id"] for s in lu2["sources"] if s["state"] == "invalid"} == {"src_badfolder", "src_badzip"}
    # remove 只改 registry，不删源文件/已装 store；去掉坏源后 list-updates 不含它们
    src_file = bad_dir / "index.json"
    r = eu.remove_source(root, "src_badfolder")
    _validate("nf-extension-source-result.schema.json", r)
    assert r["action"] == "remove" and r["count"] == 4 and src_file.exists()
    assert (root / "extension-store" / "com.nf.export.json").read_bytes() == installed_before
    _expect(lambda: eu.remove_source(root, "no_such_source"), "NF-EXTU-002")


# ---------------------------------------------------------------- T04
def test_t04_zip_security_and_bad_index_payload_resilience(tmp_path: Path) -> None:
    regroot = _seed(tmp_path, "regroot")
    # 合法 zip source 作为对照
    good_zip = _build_zip(tmp_path, name="good.zip")
    eu.add_source(regroot, "src_good", "zip", str(good_zip))
    sc = eu.scan(regroot)
    assert sc["counts"]["ok"] == 1 and sc["sources"][0]["state"] == "ok"

    def _zip_mutant(name: str, mutator) -> Path:
        zp = tmp_path / (name + ".zip")
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in sorted((FX / "zip_source").rglob("*")):
                if p.is_file():
                    zf.writestr(p.relative_to(FX / "zip_source").as_posix(), p.read_bytes())
            mutator(zf)
        return zp

    def add_traversal(zf):
        zf.writestr("../evil.txt", b"escape")

    def add_absolute(zf):
        zf.writestr("/abs_evil.txt", b"escape")

    def add_backslash(zf):
        zf.writestr("payloads\\..\\evil.txt", b"escape")

    def add_dotdot_inside(zf):
        zf.writestr("payloads/../../evil.txt", b"escape")

    def add_symlink(zf):
        zi = zipfile.ZipInfo("payloads/com.nf.export/1.3.0/link")
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(zi, "README.txt")

    def add_duplicate(zf):
        zi = zipfile.ZipInfo("index.json", date_time=(2026, 12, 20, 1, 31, 0))
        zf.writestr(zi, b"{}")

    cases = [
        ("trav", add_traversal, "zip_path_unsafe"),
        ("abs", add_absolute, "zip_path_unsafe"),
        ("backslash", add_backslash, "zip_path_unsafe"),
        ("dotdot", add_dotdot_inside, "zip_path_unsafe"),
        ("symlink", add_symlink, "zip_path_unsafe"),
        ("dup", add_duplicate, "zip_invalid"),
    ]
    for i, (name, mut, reason) in enumerate(cases):
        zp = _zip_mutant(name, mut)
        eu.add_source(regroot, "src_" + name, "zip", str(zp))
    sc = eu.scan(regroot)
    _validate("nf-extension-scan.schema.json", sc)
    for name, _mut, reason in cases:
        row = next(s for s in sc["sources"] if s["id"] == "src_" + name)
        assert row["state"] == "invalid", row
        assert row["reason"] == reason, (name, row["reason"], reason)
        assert row["candidates"] == [] and row["index_digest"] is None
    # 没有把任何条目解压到磁盘（尤其 ../evil.txt）
    assert not (tmp_path / "evil.txt").exists() and not (tmp_path.parent / "evil.txt").exists()
    assert not any(p.name == "abs_evil.txt" for p in tmp_path.rglob("*"))
    # 损坏 zip / 空 zip / zip 无 index
    corrupt = tmp_path / "corrupt.zip"
    corrupt.write_bytes(b"PK\x03\x04broken")
    eu.add_source(regroot, "src_corrupt", "zip", str(corrupt))
    emptyzip = tmp_path / "empty.zip"
    with zipfile.ZipFile(emptyzip, "w") as zf:
        zf.writestr("other.txt", b"x")
    eu.add_source(regroot, "src_emptyzip", "zip", str(emptyzip))
    sc = eu.scan(regroot)
    rmap = {s["id"]: s for s in sc["sources"]}
    assert rmap["src_corrupt"]["state"] == "invalid" and rmap["src_corrupt"]["reason"] in ("zip_invalid",)
    assert rmap["src_emptyzip"]["state"] == "invalid" and rmap["src_emptyzip"]["reason"] == "index_missing"

    # 目录源坏 index / payload 变体：每个坏源单独注册，scan 全列 invalid 不崩
    fsrc = FX / "folder_source"

    def _mk_bad_dir(name: str, mutate_fn) -> Path:
        d = tmp_path / name
        shutil.copytree(fsrc, d)
        mutate_fn(d)
        return d

    def m_badjson(d):
        (d / "index.json").write_bytes(b"{bad")

    def m_indexdigest(d):
        idx = loads_strict((d / "index.json").read_bytes())
        idx["index_digest"] = "0" * 64
        _write_canon(d / "index.json", idx)

    def m_extrakey(d):
        idx = loads_strict((d / "index.json").read_bytes())
        idx["extra"] = 1
        _write_canon(d / "index.json", idx)

    def m_candidate(d):
        idx = loads_strict((d / "index.json").read_bytes())
        idx["extensions"][0]["manifest_digest"] = "0" * 64
        _write_canon(d / "index.json", idx)

    def m_missing_payload(d):
        (d / "payloads" / EXT / "1.2.0" / "README.txt").unlink()

    def m_payload_bytes(d):
        p = d / "payloads" / EXT / "1.2.0" / "README.txt"
        p.write_bytes(p.read_bytes() + b"X")

    def m_no_index(d):
        (d / "index.json").unlink()

    bad_defs = [("bjson", m_badjson, "index_invalid_json"), ("bdigest", m_indexdigest, "index_digest_mismatch"),
                ("bextra", m_extrakey, "index_invalid_schema"), ("bcand", m_candidate, "index_invalid_candidate"),
                ("bmiss", m_missing_payload, "payload_missing"), ("bbytes", m_payload_bytes, "payload_bytes_mismatch"),
                ("bnoindex", m_no_index, "index_missing")]
    for name, mut, _reason in bad_defs:
        d = _mk_bad_dir("bad_" + name, mut)
        eu.add_source(regroot, "src_" + name, "folder", str(d))
    sc = eu.scan(regroot)
    _validate("nf-extension-scan.schema.json", sc)
    rmap = {s["id"]: s for s in sc["sources"]}
    for name, _mut, reason in bad_defs:
        row = rmap["src_" + name]
        assert row["state"] == "invalid", (name, row)
        assert row["reason"] == reason, (name, row["reason"], reason)
    # list-updates 仍能列出好 zip 的候选且不崩
    lu = eu.list_updates(regroot)
    _validate("nf-extension-update-list.schema.json", lu)
    assert len(lu["updates"]) == 1 and lu["updates"][0]["source"] == "src_good"
    assert lu["counts"]["invalid_sources"] == len(sc["sources"]) - 1


# ---------------------------------------------------------------- T05
def test_t05_diff_update_readonly_metadata_permissions_files_plan(tmp_path: Path) -> None:
    root = _seed(tmp_path)
    _add_folder(root)
    # 单源无歧义：list-updates selected 且无 conflicts
    lu = eu.list_updates(root)
    _validate("nf-extension-update-list.schema.json", lu)
    assert lu["conflicts"] == [] and len(lu["updates"]) == 1
    u = lu["updates"][0]
    assert u["selected"] is True and u["conflict"] is False and u["source"] == "src_folder"
    assert u["current_version"] == "1.1.0" and u["available_version"] == "1.2.0"
    ex = loads_strict((FX / "examples.json").read_bytes())
    assert u["candidate_digest"] == ex["sources"]["folder_source"]["candidate_digest"]
    before = _tree(root)
    df = eu.diff_update(root, EXT)
    _validate("nf-extension-diff.schema.json", df)
    assert before == _tree(root), "diff-update must be read-only zero-write"
    assert df["schema"] == "nf-extension-diff/1" and df["extension"] == EXT
    assert df["from"]["version"] == "1.1.0" and df["to"]["version"] == "1.2.0"
    assert df["version_change"] == {"from": "1.1.0", "to": "1.2.0", "direction": "upgrade"}
    # metadata added/removed/changed
    meta = df["metadata"]
    assert meta["added"] == [{"key": "homepage", "value": "https://example.invalid/export"}]
    assert {x["key"]: x["value"] for x in meta["removed"]} == {"author": "NF Labs", "license": "MIT"}
    assert meta["changed"] == [{"key": "description", "from": "把文稿导出为 Markdown", "to": "把文稿导出为 Markdown / HTML"}]
    # permissions added/removed
    assert df["permissions"] == {"added": ["clipboard:write"], "removed": []}
    # files added/removed/changed(path/sha256/bytes)
    assert [f["path"] for f in df["files"]["added"]] == ["templates/html.txt"]
    assert [f["path"] for f in df["files"]["removed"]] == ["templates/report.txt"]
    assert [f["path"] for f in df["files"]["changed"]] == ["payload.json"]
    added = df["files"]["added"][0]
    html_bytes = (FX / "folder_source" / "payloads" / EXT / "1.2.0" / "templates" / "html.txt").read_bytes()
    assert added["sha256"] == sha256_hex(html_bytes) and added["bytes"] == len(html_bytes)
    removed = df["files"]["removed"][0]
    report_bytes = (FX / "installed_store" / EXT / "1.1.0" / "templates" / "report.txt").read_bytes()
    assert removed["sha256"] == sha256_hex(report_bytes) and removed["bytes"] == len(report_bytes)
    changed = df["files"]["changed"][0]
    old_payload = (FX / "installed_store" / EXT / "1.1.0" / "payload.json").read_bytes()
    new_payload = (FX / "folder_source" / "payloads" / EXT / "1.2.0" / "payload.json").read_bytes()
    assert changed["from"] == {"sha256": sha256_hex(old_payload), "bytes": len(old_payload)}
    assert changed["to"] == {"sha256": sha256_hex(new_payload), "bytes": len(new_payload)}
    assert changed["sha256"] == {"from": sha256_hex(old_payload), "to": sha256_hex(new_payload)}
    assert changed["bytes"] == {"from": len(old_payload), "to": len(new_payload)}
    # digest / warnings / plan
    assert df["digest"]["from"] == df["from"]["digest"] and df["digest"]["to"] == df["to"]["candidate_digest"]
    assert df["digest"]["changed"] is True
    assert df["manifest_digest"] == {"from": df["from"]["manifest_digest"], "to": df["to"]["manifest_digest"]}
    kinds = {w["kind"]: w for w in df["warnings"]}
    assert kinds["new_permissions"]["permissions"] == ["clipboard:write"] and "clipboard:write" in kinds["new_permissions"]["message"]
    assert kinds["files_changed"] == {**kinds["files_changed"], "added": 1, "removed": 1, "changed": 1}
    plan = df["plan"]
    assert plan["schema"] == "nf-extension-update-plan/1" and plan["plan_digest"] == df["plan_digest"]
    assert plan["extension"] == EXT and plan["from_version"] == "1.1.0" and plan["to_version"] == "1.2.0"
    assert plan["source_id"] == "src_folder" and plan["candidate_digest"] == u["candidate_digest"]
    assert plan["installed_state_digest"] == ex["baseline"]["state_digest"] and plan["diff_digest"] == df["diff_digest"]
    assert digest({k: v for k, v in plan.items() if k != "plan_digest"}) == plan["plan_digest"]
    assert digest({k: v for k, v in df.items() if k not in ("diff_digest", "plan", "plan_digest", "result_digest")}) == df["diff_digest"]
    assert digest({k: v for k, v in df.items() if k != "result_digest"}) == df["result_digest"]
    # 确定性 + 显式 source/version 等价 + 仍零写
    df2 = eu.diff_update(root, EXT, source="src_folder", version="1.2.0")
    assert df2 == df
    assert before == _tree(root)
    # 加入第二源后无 --source → 006 冲突，error.result 列出候选；--source 解决
    _add_intranet(root)
    ex = _expect(lambda: eu.diff_update(root, EXT), "NF-EXTU-006")
    assert ex.exit == 3 and ex.result and len(ex.result["candidates"]) == 2
    dfi = eu.diff_update(root, EXT, source="src_intranet")
    _validate("nf-extension-diff.schema.json", dfi)
    assert dfi["to"]["version"] == "1.2.1" and dfi["source"]["id"] == "src_intranet"
    assert dfi["permissions"]["added"] == ["clipboard:read", "clipboard:write"]
    assert [f["path"] for f in dfi["files"]["added"]] == ["templates/html.txt"]
    assert [f["path"] for f in dfi["files"]["removed"]] == ["templates/report.txt"]
    assert [f["path"] for f in dfi["files"]["changed"]] == ["payload.json"]
    assert before != _tree(root)  # 只有新增的 registry 变了
    # 同源多候选：即使 --source 仍需 --version；无更新版本/不存在版本 → 008
    _expect(lambda: eu.diff_update(root, EXT, version="9.9.9"), "NF-EXTU-008")
    _add_zip(root, tmp_path)
    dfz = eu.diff_update(root, EXT, source="src_zip", version="1.3.0")
    _validate("nf-extension-diff.schema.json", dfz)
    assert dfz["permissions"]["added"] == ["clipboard:write", "network:download"]
    assert sorted(f["path"] for f in dfz["files"]["added"]) == ["templates/html.txt", "templates/pdf.txt"]
    assert before != _tree(root)


# ---------------------------------------------------------------- T06
def test_t06_upgrade_write_gate_human_reason_zero_write(tmp_path: Path) -> None:
    # 写闸先于读/建 root：空 root 缺 confirm 也 005 且不创建目录
    ghost = tmp_path / "ghost"
    e = _expect(lambda: eu.upgrade(ghost, EXT, confirm=False, by="alice", reason="x"), "NF-EXTU-005")
    assert e.exit == 1 and not ghost.exists()
    root = _seed(tmp_path)
    _add_folder(root)
    before = _tree(root)
    # 缺/假 confirm
    for kw in ({"confirm": False, "by": "alice", "reason": "x"}, {"confirm": None, "by": "alice", "reason": "x"}):
        _expect(lambda kw=kw: eu.upgrade(root, EXT, **kw), "NF-EXTU-005")
    # 缺/坏 --by（机器/占位/空/带冒号/超长）
    for by in (None, "", "   ", "bot", "auto", "AI", "system", "agent", "human:", "human:bot", "human:alice:bob", "x" * 121, "alice\n"):
        _expect(lambda by=by: eu.upgrade(root, EXT, confirm=True, by=by, reason="x"), "NF-EXTU-005", str(by))
    # 缺/空/超长/控制字符 reason
    for reason in (None, "", "   ", "x" * 1001, "ok\nnext"):
        e = _expect(lambda reason=reason: eu.upgrade(root, EXT, confirm=True, by="alice", reason=reason), "NF-EXTU-005", str(reason))
        assert e.exit == 1
    # --at / digest 参数非法 → 001
    _expect(lambda: eu.upgrade(root, EXT, confirm=True, by="alice", reason="x", at="2026-12-20 02:00"), "NF-EXTU-001")
    _expect(lambda: eu.upgrade(root, EXT, confirm=True, by="alice", reason="x", plan_digest="abc"), "NF-EXTU-001")
    _expect(lambda: eu.upgrade(root, EXT, confirm=True, by="alice", reason="x", expect_digest="Z" * 64), "NF-EXTU-001")
    # 源歧义缺 --source → 006（加第二源后）
    _add_intranet(root)
    before2 = _tree(root)
    e = _expect(lambda: eu.upgrade(root, EXT, confirm=True, by="alice", reason="x"), "NF-EXTU-006")
    assert e.exit == 3 and e.result and len(e.result["candidates"]) == 2
    assert before2 == _tree(root)
    # 参数合法但 expect-digest 过期 → 004 零写；同源多候选缺 version → 006 零写
    _expect(lambda: eu.upgrade(root, EXT, source="src_folder", confirm=True, by="alice", reason="x", expect_digest="0" * 64), "NF-EXTU-004")
    _expect(lambda: eu.upgrade(root, EXT, source="src_folder", confirm=True, by="alice", reason="x", plan_digest="0" * 64), "NF-EXTU-004")
    assert before2 == _tree(root)
    # 全程零写：已装仍在 1.1.0 且 history 只有 install
    rec = eu.show(root, EXT)
    assert rec["active_version"] == "1.1.0" and rec["previous_version"] is None and len(rec["history"]) == 1
    # rollback 不强制 confirm（恢复性写操作）；无 previous 时即使不带参数也明确 007 零写；显式坏 by/reason 仍 005
    _expect(lambda: eu.rollback(root, EXT), "NF-EXTU-007")
    _expect(lambda: eu.rollback(root, EXT, confirm=False, by="alice", reason="x"), "NF-EXTU-007")
    _expect(lambda: eu.rollback(root, EXT, confirm=True, by="bot", reason="x"), "NF-EXTU-005")
    _expect(lambda: eu.rollback(root, EXT, confirm=True, by="alice", reason="  "), "NF-EXTU-005")
    assert before2 == _tree(root)


# ---------------------------------------------------------------- T07
def test_t07_install_upgrade_confirm_applies_previous_history_verify(tmp_path: Path) -> None:
    root = _seed(tmp_path)
    _add_folder(root)
    ex = loads_strict((FX / "examples.json").read_bytes())
    df = eu.diff_update(root, EXT, source="src_folder")
    # 缺 confirm 零写（没有源改动已在上个测试覆盖，这里验证确认后才写）
    before = _tree(root)
    _expect(lambda: eu.upgrade(root, EXT, source="src_folder", reason="未确认", by="alice"), "NF-EXTU-005")
    assert before == _tree(root)
    up = eu.upgrade(root, EXT, source="src_folder", confirm=True, by="alice", reason="升级到 HTML 导出", at=AT1,
                    plan_digest=df["plan_digest"], expect_digest=df["candidate_digest"])
    _validate("nf-extension-upgrade.schema.json", up)
    assert up["action"] == "upgrade" and up["changed"] is True and up["written"] is True
    assert up["extension"] == EXT and up["previous_version"] == "1.1.0" and up["active_version"] == "1.2.0"
    assert up["by"] == "human:alice" and up["reason"] == "升级到 HTML 导出" and up["at"] == AT1
    assert up["source"] == {"id": "src_folder", "kind": "folder", "priority": 100}
    assert up["candidate_digest"] == ex["sources"]["folder_source"]["candidate_digest"]
    assert up["payload_dir"] == "extension-store/com.nf.export/1.2.0"
    assert digest({k: v for k, v in up.items() if k != "result_digest"}) == up["result_digest"]
    # 已装记录 + schema + 语义
    raw = (root / "extension-store" / "com.nf.export.json").read_bytes()
    assert raw == canonical_bytes(loads_strict(raw)) + NL and b"\r" not in raw
    rec = loads_strict(raw)
    _validate("nf-extension-installed.schema.json", rec)
    assert rec["active_version"] == "1.2.0" and rec["previous_version"] == "1.1.0"
    assert [v["version"] for v in rec["versions"]] == ["1.1.0", "1.2.0"]
    assert rec["state_digest"] == up["state_digest"] and digest({k: v for k, v in rec.items() if k != "state_digest"}) == rec["state_digest"]
    newv = rec["versions"][1]
    assert newv["version"] == "1.2.0" and newv["source_id"] == "src_folder"
    assert newv["installed_at"] == AT1 and newv["installed_by"] == "human:alice" and newv["reason"] == "升级到 HTML 导出"
    assert newv["digest"] == up["version_digest"]
    cand = _first_candidate(FX / "folder_source")
    for k in ("manifest", "permissions", "files", "manifest_digest", "candidate_digest"):
        assert newv[k] == cand[k], k
    # payload 复制到 store：新版本 bytes/sha 与候选一致；旧 1.1.0 快照保留 exact
    for f in newv["files"]:
        data = (root / "extension-store" / EXT / "1.2.0" / f["path"]).read_bytes()
        assert len(data) == f["bytes"] and sha256_hex(data) == f["sha256"]
        assert data == (FX / "folder_source" / "payloads" / EXT / "1.2.0" / f["path"]).read_bytes()
    for f in rec["versions"][0]["files"]:
        data = (root / "extension-store" / EXT / "1.1.0" / f["path"]).read_bytes()
        assert len(data) == f["bytes"] and sha256_hex(data) == f["sha256"]
    assert rec["versions"][0] == loads_strict((FX / "installed_store" / "com.nf.export.json").read_bytes())["versions"][0]
    # history 追加并链上
    assert len(rec["history"]) == 2
    h0, h1 = rec["history"]
    assert h1["seq"] == 2 and h1["action"] == "upgrade" and h1["from_version"] == "1.1.0" and h1["to_version"] == "1.2.0"
    assert h1["source_id"] == "src_folder" and h1["candidate_digest"] == newv["candidate_digest"]
    assert h1["at"] == AT1 and h1["by"] == "human:alice" and h1["reason"] == "升级到 HTML 导出"
    assert h1["prev_history_digest"] == h0["history_digest"]
    assert h1["history_digest"] == digest({k: v for k, v in h1.items() if k != "history_digest"}) == up["history_digest"]
    # show / verify current / list-updates 不再列 1.2.0（已装当前），也不自动做任何事
    shown = eu.show(root, EXT)
    assert shown == rec
    vf = eu.verify(root)
    _validate("nf-extension-verify.schema.json", vf)
    assert vf["state"] == "current" and vf["verified"] is True and vf["counts"]["issues"] == 0
    before_lu = _tree(root)
    lu = eu.list_updates(root)
    _validate("nf-extension-update-list.schema.json", lu)
    assert lu["updates"] == [] and lu["conflicts"] == [] and lu["up_to_date"] == [{"extension": EXT, "current_version": "1.2.0"}]
    assert before_lu == _tree(root)
    # 重复 upgrade 无更新 → 008 零写
    _expect(lambda: eu.upgrade(root, EXT, source="src_folder", confirm=True, by="alice", reason="再升"), "NF-EXTU-008")
    assert before_lu == _tree(root)


# ---------------------------------------------------------------- T08
def test_t08_rollback_exact_previous_null_reject_reupgrade_and_target_tamper(tmp_path: Path) -> None:
    root, _df, _up = _upgraded_root(tmp_path)
    ex = loads_strict((FX / "examples.json").read_bytes())
    base = ex["baseline"]
    before_rb = _tree(root)
    # 显式坏 by/reason → 005 零写；不强制 confirm（恢复性写操作）
    _expect(lambda: eu.rollback(root, EXT, confirm=True, by="bot", reason="x"), "NF-EXTU-005")
    _expect(lambda: eu.rollback(root, EXT, confirm=True, by="alice", reason=" "), "NF-EXTU-005")
    _expect(lambda: eu.rollback(root, EXT, by="human:"), "NF-EXTU-005")
    assert before_rb == _tree(root)
    rb = eu.rollback(root, EXT, confirm=True, by="bob", reason="HTML 导出有回退风险", at=AT2)
    _validate("nf-extension-rollback.schema.json", rb)
    assert rb["action"] == "rollback" and rb["extension"] == EXT and rb["from_version"] == "1.2.0" and rb["active_version"] == "1.1.0"
    assert rb["previous_version"] is None and rb["by"] == "human:bob" and rb["at"] == AT2 and rb["reason"] == "HTML 导出有回退风险"
    assert rb["changed"] is True and rb["written"] is True
    assert digest({k: v for k, v in rb.items() if k != "result_digest"}) == rb["result_digest"]
    rs = rb["restored"]
    assert rs["version"] == "1.1.0" and rs["digest"] == base["active_version_digest"]
    assert rs["candidate_digest"] == base["candidate_digest"] and rs["manifest_digest"] == base["manifest_digest"]
    assert rs["permissions"] == base["permissions"] and rs["files"] == base["files"] and rs["manifest"] == base["manifest"]
    rec = eu.show(root, EXT)
    assert rec["active_version"] == "1.1.0" and rec["previous_version"] is None
    assert [v["version"] for v in rec["versions"]] == ["1.1.0", "1.2.0"]  # 新版快照仍留
    v1 = rec["versions"][0]
    assert v1["digest"] == base["active_version_digest"] and v1["permissions"] == base["permissions"] and v1["files"] == base["files"]
    # 旧 payload 文件逐字节 exact
    for f in v1["files"]:
        data = (root / "extension-store" / EXT / "1.1.0" / f["path"]).read_bytes()
        assert len(data) == f["bytes"] and sha256_hex(data) == f["sha256"]
        assert data == (FX / "installed_store" / EXT / "1.1.0" / f["path"]).read_bytes()
    # history 留：install → upgrade → rollback
    assert len(rec["history"]) == 3 and [h["action"] for h in rec["history"]] == ["install", "upgrade", "rollback"]
    h = rec["history"][-1]
    assert h["from_version"] == "1.2.0" and h["to_version"] == "1.1.0" and h["source_id"] is None
    assert h["candidate_digest"] == base["candidate_digest"]
    assert h["prev_history_digest"] == rec["history"][1]["history_digest"] and h["history_digest"] == rb["history_digest"]
    assert rec["state_digest"] == rb["state_digest"] != _up["state_digest"]
    _validate("nf-extension-installed.schema.json", rec)
    vf = eu.verify(root)
    assert vf["state"] == "current"
    # 再次 rollback 无 previous → 007 零写
    before_again = _tree(root)
    e = _expect(lambda: eu.rollback(root, EXT, confirm=True, by="bob", reason="再来一次"), "NF-EXTU-007")
    assert e.exit == 3 and before_again == _tree(root)
    # rollback 后可再升级（新 diff/plan；旧 plan 已 stale → 004 零写）
    _expect(lambda: eu.upgrade(root, EXT, source="src_folder", confirm=True, by="bob", reason="re", plan_digest=_df["plan_digest"]), "NF-EXTU-004")
    assert before_again == _tree(root)
    df2 = eu.diff_update(root, EXT, source="src_folder")
    assert df2["plan_digest"] != _df["plan_digest"] and df2["plan"]["installed_state_digest"] == rec["state_digest"]
    up2 = eu.upgrade(root, EXT, source="src_folder", confirm=True, by="carol", reason="重新升级", at=AT2, plan_digest=df2["plan_digest"])
    _validate("nf-extension-upgrade.schema.json", up2)
    assert up2["previous_version"] == "1.1.0" and up2["active_version"] == "1.2.0" and up2["by"] == "human:carol"
    rec2 = eu.show(root, EXT)
    assert [v["version"] for v in rec2["versions"]] == ["1.1.0", "1.2.0"]  # 不重复版本条目
    assert [h["action"] for h in rec2["history"]] == ["install", "upgrade", "rollback", "upgrade"]
    assert rec2["previous_version"] == "1.1.0" and rec2["active_version"] == "1.2.0"
    assert (root / "extension-store" / EXT / "1.2.0" / "templates" / "html.txt").exists()
    # 目标旧版快照被篡改：rollback 003 零写且 show/list-updates 003
    target = root / "extension-store" / EXT / "1.1.0" / "payload.json"
    orig = target.read_bytes()
    target.write_bytes(orig + b"tamper")
    tampered_tree = _tree(root)
    _expect(lambda: eu.rollback(root, EXT, confirm=True, by="carol", reason="回退被改快照"), "NF-EXTU-003")
    assert tampered_tree == _tree(root), "rejected rollback must not write"
    _expect(lambda: eu.show(root, EXT), "NF-EXTU-003")
    _expect(lambda: eu.list_updates(root), "NF-EXTU-003")
    target.write_bytes(orig)
    assert eu.verify(root)["state"] == "current"


# ---------------------------------------------------------------- T09
def test_t09_conflicts_priority_same_version_diff_digest_same_source_versions(tmp_path: Path) -> None:
    ex = loads_strict((FX / "examples.json").read_bytes())
    # (a) 同内容多源：不冲突；未 --source 时按 priority 大者优先，再按 source id
    root = _seed(tmp_path, "root_same")
    _add_folder(root, "src_low", priority=5)
    _add_folder(root, "src_high", priority=50)
    lu = eu.list_updates(root)
    _validate("nf-extension-update-list.schema.json", lu)
    assert lu["conflicts"] == [] and len(lu["updates"]) == 2
    sel = [u for u in lu["updates"] if u["selected"]]
    assert len(sel) == 1 and sel[0]["source"] == "src_high" and all(not u["conflict"] for u in lu["updates"])
    df = eu.diff_update(root, EXT)
    assert df["source"]["id"] == "src_high" and df["plan"]["source_id"] == "src_high"
    up = eu.upgrade(root, EXT, confirm=True, by="alice", reason="同内容多源取高优先级", at=AT1)
    assert up["source"]["id"] == "src_high" and up["active_version"] == "1.2.0"
    # (b) 两源不同版本：冲突列出；无 --source 006；显式 --source 可 diff/upgrade
    root2 = _seed(tmp_path, "root_conflict")
    _add_folder(root2, priority=10)
    _add_intranet(root2, priority=20)
    lu2 = eu.list_updates(root2)
    _validate("nf-extension-update-list.schema.json", lu2)
    assert lu2["counts"]["conflicts"] == 1 and len(lu2["conflicts"][0]["candidates"]) == 2
    assert sorted(c["version"] for c in lu2["conflicts"][0]["candidates"]) == ["1.2.0", "1.2.1"]
    assert all(u["conflict"] and not u["selected"] for u in lu2["updates"])
    e = _expect(lambda: eu.diff_update(root2, EXT), "NF-EXTU-006")
    assert e.result and {c["source"] for c in e.result["candidates"]} == {"src_folder", "src_intranet"}
    _expect(lambda: eu.upgrade(root2, EXT, confirm=True, by="alice", reason="x"), "NF-EXTU-006")
    df2 = eu.diff_update(root2, EXT, source="src_folder")
    assert df2["source"]["id"] == "src_folder"
    up2 = eu.upgrade(root2, EXT, source="src_folder", confirm=True, by="alice", reason="显式选 folder", at=AT1)
    assert up2["source"]["id"] == "src_folder" and up2["active_version"] == "1.2.0"
    # (c) 同版本不同 candidate_digest（重签合法变体）：仍冲突；--source 选择具体内容
    root3 = _seed(tmp_path, "root_samever")
    variant = tmp_path / "folder_variant"
    shutil.copytree(FX / "folder_source", variant)
    idx = loads_strict((variant / "index.json").read_bytes())
    c = _reseal_candidate(idx["extensions"][0], manifest={**idx["extensions"][0]["manifest"], "description": "变体描述"})
    idx["extensions"] = [c]
    _write_canon(variant / "index.json", _index_obj(idx["extensions"]))
    _add_folder(root3, "src_orig", priority=20)
    eu.add_source(root3, "src_variant", "folder", str(variant), priority=10)
    lu3 = eu.list_updates(root3)
    _validate("nf-extension-update-list.schema.json", lu3)
    assert lu3["counts"]["conflicts"] == 1
    cands = lu3["conflicts"][0]["candidates"]
    assert {x["version"] for x in cands} == {"1.2.0"} and len({x["candidate_digest"] for x in cands}) == 2
    assert all(u["conflict"] and not u["selected"] for u in lu3["updates"])
    _expect(lambda: eu.diff_update(root3, EXT), "NF-EXTU-006")
    dvo = eu.diff_update(root3, EXT, source="src_variant")
    assert dvo["candidate_digest"] == c["candidate_digest"] != ex["sources"]["folder_source"]["candidate_digest"]
    assert dvo["metadata"]["changed"][0]["to"] == "变体描述"
    # 同源两个不同版本：--source 仍歧义（须 --version）；--version 选一个；无版本过滤歧义
    root4 = _seed(tmp_path, "root_same_src_versions")
    multi = tmp_path / "multi_source"
    shutil.copytree(FX / "folder_source", multi)
    zidx = loads_strict((FX / "zip_source" / "index.json").read_bytes())
    idxs = [loads_strict((multi / "index.json").read_bytes())["extensions"][0], zidx["extensions"][0]]
    _write_canon(multi / "index.json", _index_obj(idxs))
    for f in zidx["extensions"][0]["files"]:
        srcf = FX / "zip_source" / "payloads" / EXT / "1.3.0" / f["path"]
        _write_bytes(multi / "payloads" / EXT / "1.3.0" / f["path"], srcf.read_bytes())
    eu.add_source(root4, "src_multi", "folder", str(multi))
    lu4 = eu.list_updates(root4)
    _validate("nf-extension-update-list.schema.json", lu4)
    assert lu4["counts"]["conflicts"] == 1 and len(lu4["updates"]) == 2
    assert sorted(u["available_version"] for u in lu4["updates"]) == ["1.2.0", "1.3.0"]
    _expect(lambda: eu.diff_update(root4, EXT, source="src_multi"), "NF-EXTU-006")
    _expect(lambda: eu.upgrade(root4, EXT, source="src_multi", confirm=True, by="alice", reason="x"), "NF-EXTU-006")
    dm = eu.diff_update(root4, EXT, source="src_multi", version="1.3.0")
    assert dm["to"]["version"] == "1.3.0" and dm["source"]["id"] == "src_multi"
    dm2 = eu.diff_update(root4, EXT, version="1.2.0")
    assert dm2["to"]["version"] == "1.2.0"
    _expect(lambda: eu.diff_update(root4, EXT, source="src_multi", version="9.0.0"), "NF-EXTU-008")
    # 同源两个 SemVer 的 prerelease 排序/仅构建元数据不算更新
    assert eu.compare_semver("1.2.0", "1.2.0-alpha.1") > 0
    assert eu.compare_semver("1.2.0-alpha.2", "1.2.0-alpha.1") > 0
    assert eu.compare_semver("1.2.0-alpha.10", "1.2.0-alpha.2") > 0
    assert eu.compare_semver("1.2.0+build.1", "1.2.0+build.2") == 0
    assert eu.compare_semver("1.3.0", "1.2.9") > 0


# ---------------------------------------------------------------- T10
def test_t10_install_first_time_and_ambiguous_priority_selection(tmp_path: Path) -> None:
    root = tmp_path / "fresh"
    _add_folder(root, "src_folder", priority=10)
    # 首次安装 gate → 005 且不创建 store
    _expect(lambda: eu.install(root, EXT, source="src_folder", by="alice", reason="首装"), "NF-EXTU-005")
    assert not (root / "extension-store").exists()
    # 指定 version 1.2.0 首装；by 纯名归一 human:alice；confirm 后才写
    ins = eu.install(root, EXT, source="src_folder", version="1.2.0", confirm=True, by="alice", reason="首次安装 HTML 导出", at=AT1)
    _validate("nf-extension-upgrade.schema.json", ins)
    assert ins["action"] == "install" and ins["previous_version"] is None and ins["active_version"] == "1.2.0"
    assert ins["by"] == "human:alice" and ins["source"]["id"] == "src_folder"
    rec = eu.show(root, EXT)
    _validate("nf-extension-installed.schema.json", rec)
    assert rec["active_version"] == "1.2.0" and rec["previous_version"] is None and len(rec["versions"]) == 1
    assert [h["action"] for h in rec["history"]] == ["install"] and rec["history"][0]["from_version"] is None
    cand = _first_candidate(FX / "folder_source")
    assert rec["versions"][0]["candidate_digest"] == cand["candidate_digest"]
    assert rec["versions"][0]["source_id"] == "src_folder" and rec["versions"][0]["installed_by"] == "human:alice"
    assert eu.verify(root)["state"] == "current"
    # 已安装再 install → 006 零写
    before = _tree(root)
    _expect(lambda: eu.install(root, EXT, source="src_folder", version="1.2.0", confirm=True, by="alice", reason="重复"), "NF-EXTU-006")
    assert before == _tree(root)
    # 加入 zip 1.3.0 与 intranet 1.2.1 成为多候选：install 也须 --source
    _add_intranet(root)
    _add_zip(root, tmp_path)
    _expect(lambda: eu.install(root, EXT, confirm=True, by="alice", reason="x"), "NF-EXTU-006")
    # 升级：先列更新（1.2.1/1.3.0 冲突），显式 --source src_zip --version 1.3.0
    lu = eu.list_updates(root)
    _validate("nf-extension-update-list.schema.json", lu)
    assert {u["available_version"] for u in lu["updates"]} == {"1.2.1", "1.3.0"}
    df = eu.diff_update(root, EXT, source="src_zip", version="1.3.0")
    assert df["from"]["version"] == "1.2.0" and df["to"]["version"] == "1.3.0"
    up = eu.upgrade(root, EXT, source="src_zip", version="1.3.0", confirm=True, by="alice", reason="zip 离线包 1.3.0", at=AT2,
                    plan_digest=df["plan_digest"])
    assert up["previous_version"] == "1.2.0" and up["active_version"] == "1.3.0" and up["source"]["kind"] == "zip"
    rec2 = eu.show(root, EXT)
    assert [v["version"] for v in rec2["versions"]] == ["1.2.0", "1.3.0"]
    assert [h["action"] for h in rec2["history"]] == ["install", "upgrade"]
    assert eu.verify(root)["state"] == "current"
    # rollback 回首装 1.2.0，再 rollback 无 previous 拒
    rb = eu.rollback(root, EXT, at=AT2)  # 不强制 confirm/by/reason：缺省 human:local + 固定原因
    assert rb["active_version"] == "1.2.0" and rb["from_version"] == "1.3.0" and rb["by"] == "human:local" and rb["reason"]
    _validate("nf-extension-rollback.schema.json", rb)
    _expect(lambda: eu.rollback(root, EXT, confirm=True, by="alice", reason="再退"), "NF-EXTU-007")


# ---------------------------------------------------------------- T11
def test_t11_installed_record_history_store_tamper_matrix_verify_invalid(tmp_path: Path) -> None:
    root, _df, _up = _upgraded_root(tmp_path)
    rec_path = root / "extension-store" / f"{EXT}.json"
    orig_rec_raw = rec_path.read_bytes()
    orig_rec = loads_strict(orig_rec_raw)
    ex = loads_strict((FX / "examples.json").read_bytes())

    def reset():
        rec_path.write_bytes(orig_rec_raw)

    def expect_all_reject(label: str, code: str = "NF-EXTU-003") -> None:
        tree_now = _tree(root)
        for name, fn in (
            ("show", lambda: eu.show(root, EXT)),
            ("list-updates", lambda: eu.list_updates(root)),
            ("verify", lambda: eu.verify(root)),
            ("diff-update", lambda: eu.diff_update(root, EXT, source="src_folder")),
            ("upgrade", lambda: eu.upgrade(root, EXT, source="src_folder", confirm=True, by="alice", reason="x")),
            ("rollback", lambda: eu.rollback(root, EXT, confirm=True, by="alice", reason="x")),
        ):
            try:
                fn()
            except AppError as exc:
                assert exc.code == code, (label, name, exc.code, exc.message)
            else:
                raise AssertionError((label, name, "应当拒绝"))
        assert tree_now == _tree(root), (label, "拒绝必须零写")

    # 1. 改已装记录字段不重签：active_version/previous_version/state_digest/versions.digest/history
    variants = []
    r = copy.deepcopy(orig_rec); r["active_version"] = "1.1.0"; variants.append(("active-no-resign", r))
    r = copy.deepcopy(orig_rec); r["state_digest"] = "0" * 64; variants.append(("state-digest", r))
    r = copy.deepcopy(orig_rec); r["extra"] = 1; variants.append(("extra-key", r))
    r = copy.deepcopy(orig_rec); del r["previous_version"]; variants.append(("missing-key", r))
    r = copy.deepcopy(orig_rec); r["versions"][1]["digest"] = "0" * 64; variants.append(("version-digest", r))
    r = copy.deepcopy(orig_rec); r["versions"][1]["candidate_digest"] = "0" * 64; variants.append(("candidate-digest", r))
    r = copy.deepcopy(orig_rec); r["versions"][0]["permissions"] = ["filesystem:read"]; variants.append(("version-permissions", r))
    r = copy.deepcopy(orig_rec); r["history"][1]["reason"] = "被改的原因"; variants.append(("history-reason-no-resign", r))
    r = copy.deepcopy(orig_rec); r["history"][1]["history_digest"] = "0" * 64; variants.append(("history-digest", r))
    r = copy.deepcopy(orig_rec); r["history"][1]["prev_history_digest"] = "0" * 64; variants.append(("history-chain", r))
    r = copy.deepcopy(orig_rec); r["history"][0]["action"] = "upgrade"; variants.append(("history-action", r))
    r = copy.deepcopy(orig_rec); r["previous_version"] = "9.9.9"; variants.append(("previous-missing", r))
    r = copy.deepcopy(orig_rec); r["id"] = "com.nf.other"; variants.append(("id-mismatch", r))
    for label, obj in variants:
        _write_canon(rec_path, obj)
        expect_all_reject(label)
    reset()
    # 2. 非法 JSON / BOM / 截断
    rec_path.write_bytes(b"{not json")
    expect_all_reject("bad-json")
    rec_path.write_bytes(BOM + orig_rec_raw)
    expect_all_reject("bom")
    reset()
    # 3. store payload 篡改：active 新版本文件、旧版本文件、多文件、缺文件、符号链接?（普通文件）
    targets = [
        ("active-payload-bytes", root / "extension-store" / EXT / "1.2.0" / "payload.json", lambda p: p.write_bytes(p.read_bytes() + b"X")),
        ("old-payload-bytes", root / "extension-store" / EXT / "1.1.0" / "templates" / "report.txt", lambda p: p.write_bytes(b"changed")),
        ("missing-active-file", root / "extension-store" / EXT / "1.2.0" / "templates" / "html.txt", lambda p: p.unlink()),
        ("extra-file", root / "extension-store" / EXT / "1.1.0" / "extra.txt", lambda p: p.write_bytes(b"extra")),
    ]
    for label, p, mut in targets:
        if p.exists():
            saved = p.read_bytes()
        else:
            saved = None
            p.parent.mkdir(parents=True, exist_ok=True)
        mut(p)
        expect_all_reject(label)
        if saved is None:
            if p.exists():
                p.unlink()
        else:
            p.write_bytes(saved)
    # 4. verify 带完整报告（error.result）且 schema 合法，state=invalid verified=false，issues 有 installed_invalid
    rec_path.write_bytes(orig_rec_raw.replace(b'"state_digest":"', b'"state_digest":"0'))
    try:
        eu.verify(root)
        raise AssertionError("verify should fail")
    except AppError as exc:
        assert exc.code == "NF-EXTU-003" and exc.result is not None
        rep = exc.result
        _validate("nf-extension-verify.schema.json", rep)
        assert rep["state"] == "invalid" and rep["verified"] is False
        assert rep["counts"]["invalid_installed"] == 1 and rep["counts"]["issues"] >= 1
        assert any(i["code"] == "installed_invalid" for i in rep["issues"])
    reset()
    assert eu.verify(root)["state"] == "current"
    # 5. history 合法改因重签但 state_digest 未同步 → state 不符；全部重签成自洽新状态则视为新状态（不测）
    r = copy.deepcopy(orig_rec)
    r["history"][1]["reason"] = "合法重签原因"
    r["history"][1]["history_digest"] = digest({k: v for k, v in r["history"][1].items() if k != "history_digest"})
    _write_canon(rec_path, r)
    expect_all_reject("history-resign-state-mismatch")
    reset()


# ---------------------------------------------------------------- T12
def test_t12_source_tamper_stale_plan_expect_digest_reseal_retry(tmp_path: Path) -> None:
    root = _seed(tmp_path)
    # 用可写的源副本登记（不污染 fixtures）
    src = tmp_path / "folder_copy"
    shutil.copytree(FX / "folder_source", src)
    eu.add_source(root, "src_folder", "folder", str(src))
    ex = loads_strict((FX / "examples.json").read_bytes())
    orig_index = (src / "index.json").read_bytes()
    payload = src / "payloads" / EXT / "1.2.0" / "payload.json"
    orig_payload = payload.read_bytes()
    df = eu.diff_update(root, EXT, source="src_folder")
    installed_before = (root / "extension-store" / f"{EXT}.json").read_bytes()
    # (a) 改 payload 字节：scan/list-updates state invalid reason，不崩；diff/upgrade 003 零写
    payload.write_bytes(orig_payload + b"tamper")
    sc = eu.scan(root)
    _validate("nf-extension-scan.schema.json", sc)
    assert sc["sources"][0]["state"] == "invalid" and sc["sources"][0]["reason"] == "payload_bytes_mismatch"
    lu = eu.list_updates(root)
    _validate("nf-extension-update-list.schema.json", lu)
    assert lu["updates"] == [] and lu["counts"]["updates"] == 0 and lu["sources"][0]["state"] == "invalid"
    before = _tree(root)
    _expect(lambda: eu.diff_update(root, EXT), "NF-EXTU-008")  # 坏源不提供候选 → 无可用更新（不崩）
    _expect(lambda: eu.upgrade(root, EXT, confirm=True, by="alice", reason="x"), "NF-EXTU-008")
    assert before == _tree(root) and (root / "extension-store" / f"{EXT}.json").read_bytes() == installed_before
    # 指定坏源升级 → 明确 008（无可用更新）；源内 index 本身坏了在 update 时也不会静默用
    payload.write_bytes(orig_payload)
    # (b) 改 index 不加签：scan invalid index_digest_mismatch；upgrade 003/008? 无候选→008；显式 --source 也无候选
    idx = loads_strict(orig_index)
    idx["extensions"][0]["manifest"]["description"] = "未重签的篡改"
    _write_canon(src / "index.json", idx)
    sc = eu.scan(root)
    assert sc["sources"][0]["state"] == "invalid" and sc["sources"][0]["reason"] in ("index_invalid_candidate", "index_digest_mismatch")
    _expect(lambda: eu.diff_update(root, EXT), "NF-EXTU-008")
    assert _tree(root)["extension-store/com.nf.export.json"] == installed_before
    (src / "index.json").write_bytes(orig_index)
    assert eu.scan(root)["sources"][0]["state"] == "ok"
    # (c) 源在 diff 后合法改版（同版本 1.2.0 同 payload、manifest 改 + 重签）：旧 plan stale 004 零写；旧 expect 也 004
    idx = loads_strict(orig_index)
    c = idx["extensions"][0]
    c2 = _reseal_candidate(c, manifest={**c["manifest"], "description": "把文稿导出为 Markdown / HTML（新签）"})
    _write_canon(src / "index.json", _index_obj([c2]))
    lu = eu.list_updates(root)
    _validate("nf-extension-update-list.schema.json", lu)
    assert lu["updates"][0]["candidate_digest"] == c2["candidate_digest"] != c["candidate_digest"]
    before = _tree(root)
    _expect(lambda: eu.upgrade(root, EXT, source="src_folder", confirm=True, by="alice", reason="旧 plan", at=AT1, plan_digest=df["plan_digest"]), "NF-EXTU-004")
    _expect(lambda: eu.upgrade(root, EXT, source="src_folder", confirm=True, by="alice", reason="旧期望", at=AT1, expect_digest=c["candidate_digest"]), "NF-EXTU-004")
    _expect(lambda: eu.upgrade(root, EXT, source="src_folder", confirm=True, by="alice", reason="新期望旧plan", at=AT1, plan_digest=df["plan_digest"], expect_digest=c2["candidate_digest"]), "NF-EXTU-004")
    assert before == _tree(root) and (root / "extension-store" / f"{EXT}.json").read_bytes() == installed_before
    df2 = eu.diff_update(root, EXT, source="src_folder")
    assert df2["candidate_digest"] == c2["candidate_digest"] and df2["plan_digest"] != df["plan_digest"]
    up = eu.upgrade(root, EXT, source="src_folder", confirm=True, by="alice", reason="确认新版本", at=AT1, plan_digest=df2["plan_digest"], expect_digest=c2["candidate_digest"])
    assert up["candidate_digest"] == c2["candidate_digest"] and up["active_version"] == "1.2.0"
    assert eu.verify(root)["state"] == "current"
    # (d) 升级后源被删除/损坏：已装仍 verify current（已装 store 自包含），scan 标 invalid，rollback 仍可回退
    (src / "index.json").unlink()
    sc = eu.scan(root)
    assert sc["sources"][0]["state"] == "invalid" and sc["sources"][0]["reason"] == "index_missing"
    ex_bad = _expect(lambda: eu.verify(root), "NF-EXTU-003")  # verify 全量会报坏源（返回报告）
    assert ex_bad.result["state"] == "invalid" and ex_bad.result["counts"]["invalid_sources"] == 1
    _validate("nf-extension-verify.schema.json", ex_bad.result)
    assert eu.verify(root, EXT)["state"] == "current"  # 单扩展只看自包含已装记录
    _validate("nf-extension-installed.schema.json", eu.show(root, EXT))
    rb = eu.rollback(root, EXT, confirm=True, by="alice", reason="源丢失也可回退", at=AT2)
    assert rb["active_version"] == "1.1.0"
    assert eu.show(root, EXT)["active_version"] == "1.1.0"
    # (e) zip 登记后字节被破坏：scan invalid；diff/upgrade 不崩
    root2 = _seed(tmp_path, "root_zip")
    zp = _build_zip(tmp_path, name="mutable.zip")
    eu.add_source(root2, "src_zip", "zip", str(zp))
    zp.write_bytes(b"corrupt after registration")
    sc2 = eu.scan(root2)
    assert sc2["sources"][0]["state"] == "invalid" and sc2["sources"][0]["reason"] == "zip_invalid"
    _expect(lambda: eu.diff_update(root2, EXT), "NF-EXTU-008")


# ---------------------------------------------------------------- T13
def test_t13_registry_remove_show_verify_expect_digest_stale_registry_tamper(tmp_path: Path) -> None:
    root = _seed(tmp_path)
    _add_folder(root)
    _add_intranet(root)
    _add_zip(root, tmp_path)
    # show 只读零写、完整已装记录 + schema
    before = _tree(root)
    shown = eu.show(root, EXT)
    _validate("nf-extension-installed.schema.json", shown)
    assert before == _tree(root)
    assert shown["active_version"] == "1.1.0" and len(shown["versions"]) == 1 and len(shown["history"]) == 1
    # verify 全量 / 单扩展都只读 current，返回 state_digest；--expect-digest 正确→current；错→004 stale(带报告)
    v0 = eu.verify(root)
    _validate("nf-extension-verify.schema.json", v0)
    assert v0["state"] == "current" and v0["verified"] is True
    assert v0["scope"] == {"kind": "all", "target": None}
    assert v0["counts"]["sources"] == 3 and v0["counts"]["valid_sources"] == 3 and v0["counts"]["valid_installed"] == 1
    assert v0["counts"]["issues"] == 0 and v0["installed"][0]["state_digest"] == shown["state_digest"]
    assert before == _tree(root)
    v1 = eu.verify(root, expect_digest=v0["state_digest"])
    assert v1 == v0
    stale = _expect(lambda: eu.verify(root, expect_digest="0" * 64), "NF-EXTU-004")
    _validate("nf-extension-verify.schema.json", stale.result)
    assert stale.result["state"] == "stale" and stale.result["verified"] is False
    assert any(i["kind"] == "stale" and i["code"] == "expect_digest_mismatch" for i in stale.result["issues"])
    _expect(lambda: eu.verify(root, expect_digest="nothex"), "NF-EXTU-001")
    vx = eu.verify(root, EXT)
    assert vx["scope"] == {"kind": "extension", "target": EXT} and vx["state"] == "current"
    _expect(lambda: eu.verify(root, "com.nf.nope"), "NF-EXTU-003")
    _expect(lambda: eu.verify(root, "BAD ID"), "NF-EXTU-001")
    # 坏源时 verify → 003 + error.result 报告，schema 合法；修复后恢复 current
    fpath = FX / "folder_source" / "index.json"
    # 用可写副本免得碰 fixture：改为篡改已登记 folder 源 index.json 后恢复
    idx_path = Path(eu._load_registry(root)["sources"][0]["path"]) / "index.json"
    orig = idx_path.read_bytes()
    idx = loads_strict(orig)
    idx["index_digest"] = "0" * 64
    _write_canon(idx_path, idx)
    try:
        try:
            eu.verify(root)
            raise AssertionError("verify should reject bad source")
        except AppError as exc:
            assert exc.code == "NF-EXTU-003" and exc.result is not None
            _validate("nf-extension-verify.schema.json", exc.result)
            assert exc.result["state"] == "invalid"
            assert exc.result["counts"]["invalid_sources"] == 1 and exc.result["counts"]["valid_sources"] == 2
            assert any(i["code"] == "source_index_digest_mismatch" for i in exc.result["issues"])
        # list-updates/scan 对坏源不崩；verify 单扩展只看已装不受坏源影响
        assert eu.list_updates(root)["sources"][0]["state"] == "invalid"
        assert eu.verify(root, EXT)["state"] == "current"
    finally:
        idx_path.write_bytes(orig)
    assert eu.verify(root)["state"] == "current"
    # remove：注册表 registry_digest 重算；源目录与 store 不变；list-updates 只剩两源冲突
    src_dir_before = _tree(Path(eu._load_registry(root)["sources"][0]["path"]))
    store_before = (root / "extension-store" / f"{EXT}.json").read_bytes()
    rr = eu.remove_source(root, "src_zip")
    _validate("nf-extension-source-result.schema.json", rr)
    assert rr["removed"] == "src_zip" and rr["count"] == 2 and "src_zip" not in [s["id"] for s in rr["sources"]]
    reg = loads_strict((root / "extension-sources.json").read_bytes())
    _validate("nf-extension-source-registry.schema.json", reg)
    assert reg["registry_digest"] == rr["registry_digest"] == digest({"schema": reg["schema"], "sources": reg["sources"]})
    assert (tmp_path / "zip_source.zip").exists(), "remove 不应删除 zip 源文件"
    assert store_before == (root / "extension-store" / f"{EXT}.json").read_bytes()
    assert src_dir_before == _tree(Path(eu._load_registry(root)["sources"][0]["path"]))
    lu = eu.list_updates(root)
    assert lu["counts"]["sources"] == 2 and len(lu["updates"]) == 2 and lu["counts"]["conflicts"] == 1
    assert eu.verify(root)["state"] == "current"
    # registry 篡改：改 priority 不重签 → list/add/remove/scan/list-updates/verify 全 003 零写
    reg_raw = (root / "extension-sources.json").read_bytes()
    reg["sources"][0]["priority"] = 999
    _write_canon(root / "extension-sources.json", reg)
    bad_tree = _tree(root)
    for name, fn in (
        ("list", lambda: eu.list_sources(root)),
        ("scan", lambda: eu.scan(root)),
        ("list-updates", lambda: eu.list_updates(root)),
        ("verify", lambda: eu.verify(root)),
        ("add", lambda: eu.add_source(root, "src_new", "folder", str(FX / "folder_source"))),
        ("remove", lambda: eu.remove_source(root, "src_folder")),
    ):
        e = _expect(fn, "NF-EXTU-003", name)
        assert bad_tree == _tree(root), name
    (root / "extension-sources.json").write_bytes(reg_raw)
    assert eu.verify(root)["state"] == "current"
    # 坏 registry JSON 也 003；缺失 registry 视为空（空 root 已测）
    (root / "extension-sources.json").write_bytes(b"{bad")
    _expect(lambda: eu.list_sources(root), "NF-EXTU-003")


# ---------------------------------------------------------------- T14
def test_t14_cli_subprocess_json_human_help_exit_perf_regression_hygiene(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _seed(tmp_path)
    # 子进程 CLI：add 三源（folder/intranet/zip）
    zp = _build_zip(tmp_path, name="cli.zip")
    for args in (
        ("--json", "extension-source", "add", "src_folder", "--kind", "folder", "--path", str(FX / "folder_source"), "--priority", "10", "--root", str(root)),
        ("--json", "extension-source", "add", "src_intranet", "--kind", "intranet-mirror", "--path", str(FX / "intranet_source"), "--priority", "20", "--root", str(root)),
        ("--json", "extension-source", "add", "src_zip", "--kind", "zip", "--path", str(zp), "--priority", "30", "--root", str(root)),
    ):
        res = run_cli(*args)
        env = res.envelope()
        assert env["ok"] is True and env["exit"] == 0 and env["result"]["action"] == "add", (res.stdout, res.stderr)
    res = run_cli("--json", "extension-source", "list", "--root", str(root))
    env = res.envelope(); _validate("nf-extension-source-result.schema.json", env["result"])
    assert env["result"]["count"] == 3
    # human 输出（无 --json）：单行摘要/可读，含源与 digest；退出 0
    res_h = run_cli("extension-source", "list-updates", "--root", str(root))
    assert res_h.returncode == 0 and "extension-source list-updates" in res_h.stdout and "conflict" in res_h.stdout and "src_folder" in res_h.stdout
    res_s = run_cli("extension-source", "scan", "--root", str(root))
    assert res_s.returncode == 0 and "scan_digest" in res_s.stdout and "state=ok" in res_s.stdout
    res_d = run_cli("extension-source", "diff-update", EXT, "--source", "src_folder", "--root", str(root))
    assert res_d.returncode == 0 and "clipboard:write" in res_d.stdout and "plan_digest" in res_d.stdout and "payload.json" in res_d.stdout
    # JSON envelope single-line for diff-update + plan digest
    res_dj = run_cli("--json", "extension-source", "diff-update", EXT, "--source", "src_folder", "--root", str(root))
    env_d = res_dj.envelope(); _validate("nf-extension-diff.schema.json", env_d["result"])
    plan_digest = env_d["result"]["plan_digest"]
    # 退出码：005 exit1（缺 confirm）、001 exit2（坏 add）、003 exit3（show 未装）、006 exit3（歧义 diff）、004 exit3（stale plan）
    e1 = run_cli("--json", "extension-source", "upgrade", EXT, "--source", "src_folder", "--by", "alice", "--reason", "x", "--root", str(root))
    assert e1.envelope()["error"]["code"] == "NF-EXTU-005" and e1.returncode == 1 and "error" in e1.stdout
    e2 = run_cli("--json", "extension-source", "add", "src_folder", "--kind", "folder", "--path", str(FX / "folder_source"), "--root", str(root))
    assert e2.envelope()["error"]["code"] == "NF-EXTU-001" and e2.returncode == 2
    e3 = run_cli("--json", "extension-source", "show", "com.nf.none", "--root", str(root))
    assert e3.envelope()["error"]["code"] == "NF-EXTU-002" and e3.returncode == 3
    e4 = run_cli("--json", "extension-source", "diff-update", EXT, "--root", str(root))
    assert e4.envelope()["error"]["code"] == "NF-EXTU-006" and e4.returncode == 3
    e5 = run_cli("--json", "extension-source", "upgrade", EXT, "--source", "src_folder", "--confirm", "--by", "human:alice", "--reason", "stale", "--plan-digest", "0" * 64, "--root", str(root))
    assert e5.envelope()["error"]["code"] == "NF-EXTU-004" and e5.returncode == 3
    # 未确认/失败均零写：active 仍 1.1.0
    assert eu.show(root, EXT)["active_version"] == "1.1.0"
    # 子进程 upgrade 成功（plan digest + human by + reason）
    res_u = run_cli("--json", "extension-source", "upgrade", EXT, "--source", "src_folder", "--confirm", "--by", "human:alice",
                    "--reason", "CLI 显式确认升级", "--at", AT1, "--plan-digest", plan_digest, "--root", str(root))
    env_u = res_u.envelope(); _validate("nf-extension-upgrade.schema.json", env_u["result"])
    assert env_u["result"]["active_version"] == "1.2.0" and env_u["result"]["previous_version"] == "1.1.0"
    res_v = run_cli("--json", "extension-source", "verify", "--root", str(root))
    env_v = res_v.envelope(); _validate("nf-extension-verify.schema.json", env_v["result"])
    assert env_v["result"]["state"] == "current"
    res_rb = run_cli("--json", "extension-source", "rollback", EXT, "--confirm", "--by", "human:alice", "--reason", "CLI 回退", "--at", AT2, "--root", str(root))
    env_rb = res_rb.envelope(); _validate("nf-extension-rollback.schema.json", env_rb["result"])
    assert env_rb["result"]["active_version"] == "1.1.0"
    # help
    res_help = run_cli("extension-source", "--help")
    assert res_help.returncode == 0
    for word in ("add", "scan", "list-updates", "diff-update", "upgrade", "rollback", "show", "verify"):
        assert word in res_help.stdout
    # 性能：in-process 关键路径（scan/list-updates/diff/upgrade/rollback）不 sleep，预算宽裕
    perf_root = _seed(tmp_path, "perf_root")
    _add_folder(perf_root)
    _add_intranet(perf_root)
    _add_zip(perf_root, tmp_path, name="perf.zip")
    t0 = time.monotonic()
    for _ in range(3):
        eu.scan(perf_root)
        eu.list_updates(perf_root)
        df = eu.diff_update(perf_root, EXT, source="src_folder")
    eu.upgrade(perf_root, EXT, source="src_folder", confirm=True, by="alice", reason="perf", at=AT1, plan_digest=df["plan_digest"])
    eu.rollback(perf_root, EXT, confirm=True, by="alice", reason="perf", at=AT2)
    elapsed = time.monotonic() - t0
    perf_results.append(perf_gate.check_samples("v7_82_e2e.elapsed.max", budget_ms=15000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # 回归：既有 V7 CLI 帮助/只读仍可用（不涉及修改既有语义）
    for cmd in ("schema-gen", "review-pack", "plugin-lifecycle"):
        rh = run_cli(cmd, "--help")
        assert rh.returncode == 0 and cmd in rh.stdout, (cmd, rh.stderr[:200])
    # hygiene：本任务新增/修改的 app 文本文件 UTF-8 无 BOM + LF；fixtures 文本同样
    for p in [MODULE, CMD_MODULE, TEST_FILE, *SCHEMA_ROOT.glob("*.json"), *[q for q in FX.rglob("*") if q.is_file()]]:
        data = p.read_bytes()
        assert not data.startswith(BOM) and b"\r" not in data, str(p)
        data.decode("utf-8")
    # 本文件恰好 14 个 test_*（与 T01 一致）
    names = [n.name for n in ast.parse(TEST_FILE.read_bytes()).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert names == EXPECTED_TESTS and len(names) == 14
    perf_gate.enforce(perf_results)
