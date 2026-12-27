"""V7-85 域包脚手架 CLI（nf-domain-scaffold/1）e2e（14 道）。

覆盖 S1–S5：14 份 closed schema + NF-DSC-001..007；模板 nf-domain-basic 三个 distinct SemVer 版本
（1.0.0/1.1.0/1.2.0）；new 生成 manifest/schema/sample/tests/README 并 pin 模板，生成即 validate current、
test 实跑契约测试 pass；固定变量/摘要可复现；非法 name/缺模板/已有 out 零写；upgrade --dry-run 列 managed
changed/added/removed 零写，--confirm 只改 managed、重 pin、保留 authored 自定义文件、冲突零写，validate/test
current；dev-link 只写本地 <root>/dev-links.json（新进程 links 可见、unlink 只删链接、不伤其他 links、不动包
文件、不改全局环境）；被 link 包移走/篡改/变更/替换→stale+hint、注册表篡改 003；模板源改→stale；
CLI 子进程 JSON/human/help/退出码；性能/回归/hygiene。全程 isolated tmp_path，无 sleep/重试/网络，总时长 < 3 分钟。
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
from nf_app import domain_scaffold as dsc  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "domain_scaffold"
SCHEMA_ROOT = SCHEMA_DIR / "domain_scaffold"
TPL = FX / "templates"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-85_DOMAIN_PACKAGE_SCAFFOLD_CLI_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "domain_scaffold.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "domain_scaffold_cmd.py"
TEST_FILE = Path(__file__).resolve()
CODES_FILE = SCHEMA_DIR / "error_codes.json"
NL = bytes([10])
BOM = bytes([0xEF, 0xBB, 0xBF])
SCHEMA_FILES = [
    "nf-scaffold-template.schema.json",
    "nf-domain-package.schema.json",
    "nf-dev-links.schema.json",
    "nf-domain-scaffold-templates.schema.json",
    "nf-domain-scaffold-show-template.schema.json",
    "nf-domain-scaffold-diff.schema.json",
    "nf-domain-scaffold-new.schema.json",
    "nf-domain-scaffold-validate.schema.json",
    "nf-domain-scaffold-test.schema.json",
    "nf-domain-scaffold-upgrade.schema.json",
    "nf-domain-scaffold-dev-link.schema.json",
    "nf-domain-scaffold-unlink.schema.json",
    "nf-domain-scaffold-links.schema.json",
    "nf-domain-scaffold-verify.schema.json",
]
SUBCOMMANDS = ["templates", "show-template", "diff-template", "new", "validate", "test", "upgrade",
               "dev-link", "unlink", "links", "verify"]
ERROR_CODES = {"NF-DSC-001": 2, "NF-DSC-002": 3, "NF-DSC-003": 3, "NF-DSC-004": 3,
               "NF-DSC-005": 3, "NF-DSC-006": 1, "NF-DSC-007": 3}
EXPECTED_TESTS = [
    "test_t01_schemas_errorcodes_cli_docs_pure_python_exactly_14",
    "test_t02_fixtures_lf_pins_examples_replay_templates_distinct_and_diff",
    "test_t03_new_skeleton_validate_current_contract_test_pass_deterministic_zero_write",
    "test_t04_templates_list_show_diff_multi_version_and_template_tamper_007",
    "test_t05_contract_test_really_runs_tamper_detected_and_failure_is_006",
    "test_t06_validate_tamper_matrix_manifest_schema_sample_contracts_pin_digest_003",
    "test_t07_template_source_changed_stale_pin_mismatch_missing_invalid",
    "test_t08_upgrade_dry_run_diff_zero_write_plan_digest_flags",
    "test_t09_upgrade_confirm_applies_managed_repins_preserves_authored_current",
    "test_t10_upgrade_conflicts_locally_modified_authored_collision_zero_write",
    "test_t11_dev_link_local_registry_new_process_unlink_keeps_files_and_env",
    "test_t12_dev_link_stale_moved_tampered_changed_replaced_registry_tamper",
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
    env = _run_inproc(["--json", "domain-scaffold", *args]).envelope()
    assert env["exit"] == 0 and env["ok"] is True and env["error"] is None, env
    return env["result"]


def _err(code: str, *args: str) -> dict:
    env = _run_inproc(["--json", "domain-scaffold", *args]).envelope()
    assert env["ok"] is False and env["exit"] == ERROR_CODES[code] and env["error"]["code"] == code, (args, env.get("error"), env.get("exit"))
    return env


def _expect(fn, code: str) -> AppError:
    try:
        fn()
    except AppError as exc:
        assert exc.code == code, (exc.code, exc.message)
        return exc
    raise AssertionError("期望 %s 但未抛错" % code)


def _put(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)


def _snap(root: Path) -> dict:
    root = Path(root)
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _make(tmp_path: Path, version: str = "1.0.0", name: str = "release-ops", sub: str | None = None, templates=None) -> Path:
    out = tmp_path / (sub or (name + "-" + version))
    if out.exists():
        out = tmp_path / ((sub or name) + "-" + version + "-x")
    dsc.new_package(name, "nf-domain-basic@" + version, out, templates)
    return out


def _new_at(path: Path, name: str, version: str, templates=None) -> Path:
    dsc.new_package(name, "nf-domain-basic@" + version, path, templates)
    return path


def _template_copy(tmp_path: Path, name: str = "templates") -> Path:
    dst = tmp_path / name
    shutil.copytree(TPL, dst)
    return dst


def _resign_manifest(pkg: Path) -> None:
    mp = pkg / "manifest.json"
    m = loads_strict(mp.read_bytes())
    for e in m["files_manifest"]:
        fp = pkg / e["path"]
        raw = fp.read_bytes()
        e["sha256"] = sha256_hex(raw)
        e["bytes"] = len(raw)
    m["package_digest"] = digest({k: v for k, v in m.items() if k != "package_digest"})
    mp.write_bytes(canonical_bytes(m) + NL)


def _resign_template(tpl_dir: Path) -> dict:
    tp = tpl_dir / "template.json"
    rec = loads_strict(tp.read_bytes())
    files = []
    for e in rec["files"]:
        raw = (tpl_dir / "files" / e["path"]).read_bytes()
        files.append({"path": e["path"], "role": e["role"], "sha256": sha256_hex(raw), "bytes": len(raw)})
    files.sort(key=lambda e: e["path"])
    rec["files"] = files
    rec["managed_paths"] = sorted(e["path"] for e in files)
    rec["template_digest"] = digest({k: v for k, v in rec.items() if k != "template_digest"})
    tp.write_bytes(canonical_bytes(rec) + NL)
    return rec


def _render(tpl_version: str, name: str = "release-ops", pkg_version: str = "0.1.0") -> dict:
    tpl = dsc._load_template("nf-domain-basic", tpl_version)
    return {f["path"]: f["data"] for f in dsc._render_template(tpl, name, pkg_version)}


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
                for k, val in node.items():
                    _closed(val, path + "/" + str(k))
            elif isinstance(node, list):
                for i, val in enumerate(node):
                    _closed(val, path + "/" + str(i))

        _closed(obj)
    _invalid("nf-scaffold-template.schema.json", {"schema": "nf-scaffold-template/1"})
    _invalid("nf-domain-package.schema.json", {"schema": "nf-domain-package/1", "extra": 1})
    _invalid("nf-dev-links.schema.json", {"schema": "nf-dev-links/1", "links": []})
    _invalid("nf-domain-scaffold-validate.schema.json", {"schema": "nf-domain-scaffold-validate/1", "state": "weird"})
    _invalid("nf-domain-scaffold-verify.schema.json", {"schema": "nf-domain-scaffold-verify/1", "state": "ok"})
    _invalid("nf-domain-scaffold-new.schema.json", {"schema": "nf-domain-scaffold-new/1", "action": "new", "validation": {"state": "stale"}})

    codes = {row["code"]: row for row in loads_strict(CODES_FILE.read_bytes())["codes"]}
    for code, exit_code in ERROR_CODES.items():
        assert code in codes, code
        row = codes[code]
        assert row["exit"] == exit_code and row["severity"] == "error" and row["message"] and row["fix"], code

    hp = _run_inproc(["domain-scaffold", "--help"])
    assert hp.returncode == 0, hp.stderr
    for sub in SUBCOMMANDS:
        assert sub in hp.stdout, sub
    top = _run_inproc(["--help"])
    assert top.returncode == 0 and "domain-scaffold" in top.stdout and "data-source" in top.stdout and "style-pack" in top.stdout

    for p, marker in ((CLI_DOC, "## 147."), (PLAN_DOC, "## 10.")):
        raw = p.read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), p.name
        assert marker in raw.decode("utf-8"), (p.name, marker)
    dtext = CLI_DOC.read_text(encoding="utf-8")
    for token in ("nf domain-scaffold", "nf-domain-scaffold/1", "nf-scaffold-template/1", "nf-domain-package/1",
                  "nf-dev-links/1", "NF-DSC-001", "NF-DSC-007", "template_source_changed", "test_v7_85_e2e.py"):
        assert token in dtext, token
    ptext = PLAN_DOC.read_text(encoding="utf-8")
    for token in ("V7-85", "test_v7_85_e2e.py", "NF-DSC-007", "14 道", "task-153"):
        assert token in ptext, token

    allowed = {"__future__", "os", "re", "shutil", "subprocess", "sys", "pathlib", "typing", "canonical", "errors", "paths"}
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
    for bad in ("import socket", "import urllib", "import requests", "http.client", "ftplib"):
        assert bad not in src, bad
    ctree = ast.parse(CMD_MODULE.read_text(encoding="utf-8"))
    cmods = set()
    for node in ast.walk(ctree):
        if isinstance(node, ast.Import):
            for a in node.names:
                cmods.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            cmods.add(node.module.split(".")[0])
    assert cmods <= {"__future__", "json", "domain_scaffold", "common"}, cmods

    names = re.findall(r"^def (test_[a-z0-9_]+)\(", TEST_FILE.read_text(encoding="utf-8"), flags=re.M)
    assert names == EXPECTED_TESTS, names
    assert len(names) == 14


# ---------------------------------------------------------------- T02
def test_t02_fixtures_lf_pins_examples_replay_templates_distinct_and_diff(tmp_path: Path) -> None:
    for p in sorted(FX.rglob("*")):
        if not p.is_file():
            continue
        raw = p.read_bytes()
        assert not raw.startswith(BOM), p
        assert b"\r" not in raw, p
        assert raw.endswith(NL), p
        raw.decode("utf-8")
    ex = loads_strict((FX / "examples.json").read_bytes())
    assert ex["schema"] == "nf-domain-scaffold-examples/1"
    pins = {t["version"]: t for t in ex["templates"]}
    assert sorted(pins) == ["1.0.0", "1.1.0", "1.2.0"]
    listing = dsc.list_templates()
    assert listing["count"] == 1 and listing["version_count"] == 3
    group = listing["templates"][0]
    assert group["name"] == "nf-domain-basic" and group["latest_version"] == "1.2.0"
    assert [v["version"] for v in group["versions"]] == ["1.2.0", "1.1.0", "1.0.0"]
    digests = [v["digest"] for v in group["versions"]]
    assert len(set(digests)) == 3, digests
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        show = dsc.show_template("nf-domain-basic@" + v)
        t = show["template"]
        assert t["template_digest"] == pins[v]["digest"], v
        assert sorted(show["available_versions"]) == ["1.0.0", "1.1.0", "1.2.0"]
        assert show["latest_version"] == "1.2.0"
        assert {f["path"] for f in t["files"]} == set(pins[v]["files"])
        for f in t["files"]:
            raw = (TPL / "nf-domain-basic" / v / "files" / f["path"]).read_bytes()
            assert f["sha256"] == pins[v]["files"][f["path"]]["sha256"] == sha256_hex(raw), (v, f["path"])
            assert f["bytes"] == pins[v]["files"][f["path"]]["bytes"] == len(raw)
    d011 = dsc.diff_templates("nf-domain-basic", "1.0.0", "1.1.0")
    assert d011["identical"] is False
    assert d011["from"]["digest"] == pins["1.0.0"]["digest"] and d011["to"]["digest"] == pins["1.1.0"]["digest"]
    assert {c["path"] for c in d011["changes"]["changed"]} == {"README.md", "schema/domain.schema.json", "examples/sample.json", "tests/test_contract.py"}
    assert d011["changes"]["added"] == [] and d011["changes"]["removed"] == []
    d112 = dsc.diff_templates("nf-domain-basic", "1.1.0", "1.2.0")
    assert [a["path"] for a in d112["changes"]["added"]] == ["docs/fields.md"]
    assert d112["counts"]["changed"] == 4
    d012 = dsc.diff_templates("nf-domain-basic", "1.0.0", "1.2.0")
    assert [a["path"] for a in d012["changes"]["added"]] == ["docs/fields.md"] and d012["counts"]["changed"] == 4
    same = dsc.diff_templates("nf-domain-basic", "1.0.0", "1.0.0")
    assert same["identical"] is True and same["counts"] == {"changed": 0, "added": 0, "removed": 0, "unchanged": 4}
    assert len({d011["diff_digest"], d112["diff_digest"], d012["diff_digest"]}) == 3

    pkg_digests = []
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        out = tmp_path / ("release-ops-" + v)
        r = dsc.new_package("release-ops", "nf-domain-basic@" + v, out)
        pinned = ex["packages"]["versions"][v]
        assert r["package_digest"] == pinned["package_digest"], v
        assert r["template_ref"] == pinned["template_ref"] == {"name": "nf-domain-basic", "version": v, "digest": pins[v]["digest"]}
        m = loads_strict((out / "manifest.json").read_bytes())
        assert m["package_digest"] == pinned["package_digest"] and m["managed_paths"] == pinned["managed_paths"]
        assert {f["path"]: {"sha256": f["sha256"], "bytes": f["bytes"]} for f in m["files_manifest"]} == pinned["files"]
        pkg_digests.append(r["package_digest"])
        v2 = dsc.validate_package(out)
        assert v2["state"] == "current" and v2["template"]["checked"] is True
        t2 = dsc.test_package(out)
        assert t2["state"] == "passed" and t2["passed"] is True, (v, t2)
        readme = (out / "README.md").read_text(encoding="utf-8")
        assert "Release Ops" in readme and "release-ops" in readme and "{{" not in readme
        schema = loads_strict((out / "schema" / "domain.schema.json").read_bytes())
        assert schema["$id"] == "nf-domain:release-ops" and schema["properties"]["title"]["maxLength"] == 120
        if v == "1.0.0":
            assert "owner" not in schema["properties"]
        elif v == "1.1.0":
            assert "owner" in schema["properties"] and "owner" in schema["required"] and "labels" not in schema["properties"]
        else:
            assert "labels" in schema["properties"] and (out / "docs" / "fields.md").is_file()
    assert len(set(pkg_digests)) == 3, pkg_digests


# ---------------------------------------------------------------- T03
def test_t03_new_skeleton_validate_current_contract_test_pass_deterministic_zero_write(tmp_path: Path) -> None:
    out = tmp_path / "release-ops"
    r = _ok("new", "release-ops", "--template", "nf-domain-basic@1.0.0", "--out", str(out))
    _validate("nf-domain-scaffold-new.schema.json", r)
    assert r["name"] == "release-ops" and r["id"] == "dpkg_release_ops" and r["title"] == "Release Ops" and r["version"] == "0.1.0"
    assert r["template_ref"] == {"name": "nf-domain-basic", "version": "1.0.0", "digest": dsc.show_template("nf-domain-basic@1.0.0")["template"]["template_digest"]}
    assert r["validation"] == {"state": "current", "valid": True, "current": True}
    assert set(r["managed_paths"]) == {"README.md", "schema/domain.schema.json", "examples/sample.json", "tests/test_contract.py"}
    assert sorted(_snap(out)) == ["README.md", "examples/sample.json", "manifest.json", "schema/domain.schema.json", "tests/test_contract.py"]
    m = loads_strict((out / "manifest.json").read_bytes())
    _validate("nf-domain-package.schema.json", m)
    assert m["schema"] == "nf-domain-package/1" and m["id"] == "dpkg_release_ops" and m["name"] == "release-ops"
    assert m["template_ref"] == r["template_ref"] and m["package_digest"] == r["package_digest"]
    assert m["schema_file"] == "schema/domain.schema.json" and m["examples"] == ["examples/sample.json"] and m["contract_tests"] == ["tests/test_contract.py"]
    assert (out / "manifest.json").read_bytes() == canonical_bytes(m) + NL
    readme = (out / "README.md").read_text(encoding="utf-8")
    assert "Release Ops" in readme and "release-ops" in readme and "dpkg_release_ops" in readme and "nf-domain-basic@1.0.0" in readme
    assert "{{" not in readme
    sample = loads_strict((out / "examples" / "sample.json").read_bytes())
    assert sample == {"title": "Release Ops 样例", "status": "draft", "priority": 3}

    before = _snap(out)
    v = _ok("validate", str(out))
    _validate("nf-domain-scaffold-validate.schema.json", v)
    assert v["state"] == "current" and v["valid"] is True and v["current"] is True and v["issues"] == [] and v["issue_count"] == 0
    assert v["package"]["package_digest"] == r["package_digest"] and v["template"]["checked"] is True
    assert v["checks"] == {"manifest": True, "files_checked": 4, "files_ok": 4, "schema": True, "examples_checked": 1, "examples_ok": 1, "contract_tests": 1}
    assert _snap(out) == before, "validate 必须只读零写"

    t = _ok("test", str(out))
    _validate("nf-domain-scaffold-test.schema.json", t)
    assert t["state"] == "passed" and t["passed"] is True and t["passed_count"] == 1 and t["failed_count"] == 0
    assert t["tests"][0]["ok"] is True and t["tests"][0]["returncode"] == 0 and t["tests"][0]["path"] == "tests/test_contract.py"
    for chk in ("manifest_schema", "name_id", "template_pin", "package_digest", "files_manifest", "example_valid:examples/sample.json"):
        assert chk in t["tests"][0]["checks"], chk
    assert _snap(out) == before, "test 必须只读零写"
    direct = subprocess.run([sys.executable, str(out / "tests" / "test_contract.py")], cwd=str(out),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)
    assert direct.returncode == 0, direct.stderr.decode("utf-8", "replace")
    parsed = loads_strict(direct.stdout.decode("utf-8").strip().splitlines()[-1])
    assert parsed["ok"] is True and parsed["package"] == "release-ops" and "package_digest" in parsed["checks"]

    out2 = tmp_path / "release-ops-again"
    r2 = _ok("new", "release-ops", "--template", "nf-domain-basic@1.0.0", "--out", str(out2))
    assert r2["package_digest"] == r["package_digest"] and _snap(out2) == before, "同输入渲染必须逐字节可复现"

    for i, bad in enumerate(["Bad-Name", "1bad", "a", "bad_name", "release ops", "x" * 60, "UPPER"]):
        bad_out = tmp_path / ("bad-out-%d" % i)
        _err("NF-DSC-001", "new", bad, "--template", "nf-domain-basic@1.0.0", "--out", str(bad_out))
        assert not bad_out.exists(), (bad, "坏 name 必须零写")
    for code, tpl in (("NF-DSC-001", "nf-domain-basic@1.0"), ("NF-DSC-001", "Bad@1.0.0"), ("NF-DSC-001", "nf-domain-basic@1.0.0.0"), ("NF-DSC-002", "no-such-template@1.0.0"), ("NF-DSC-002", "nf-domain-basic@9.9.9")):
        bad_out = tmp_path / ("bad-tpl-" + code + "-" + str(abs(hash(tpl)) % 100000))
        _err(code, "new", "bad-tpl", "--template", tpl, "--out", str(bad_out))
        assert not bad_out.exists(), (tpl, "坏模板引用必须零写")
    _err("NF-DSC-002", "new", "missing-template", "--template", "no-such-template", "--out", str(tmp_path / "mt-out"))
    assert not (tmp_path / "mt-out").exists()

    existing = tmp_path / "already-there"
    existing.mkdir()
    sentinel = existing / "keep.txt"
    sentinel.write_bytes(b"mine\n")
    _err("NF-DSC-005", "new", "release-ops", "--template", "nf-domain-basic@1.0.0", "--out", str(existing))
    assert sentinel.read_bytes() == b"mine\n" and sorted(_snap(existing)) == ["keep.txt"]
    file_out = tmp_path / "plain-file"
    file_out.write_bytes(b"x")
    _err("NF-DSC-005", "new", "release-ops", "--template", "nf-domain-basic@1.0.0", "--out", str(file_out))
    assert file_out.read_bytes() == b"x"

    latest = _ok("new", "auto-latest", "--out", str(tmp_path / "auto-latest"))
    assert latest["template_ref"]["version"] == "1.2.0" and latest["template_ref"]["name"] == "nf-domain-basic"
    explicit11 = _ok("new", "pinned-eleven", "--template", "nf-domain-basic@1.1.0", "--out", str(tmp_path / "pinned-eleven"))
    assert explicit11["template_ref"]["version"] == "1.1.0"
    assert explicit11["package_digest"] != r["package_digest"]


# ---------------------------------------------------------------- T04
def test_t04_templates_list_show_diff_multi_version_and_template_tamper_007(tmp_path: Path) -> None:
    lst = _ok("templates")
    _validate("nf-domain-scaffold-templates.schema.json", lst)
    assert lst["count"] == 1 and lst["version_count"] == 3 and lst["names"] == ["nf-domain-basic"]
    g = lst["templates"][0]
    assert [v["version"] for v in g["versions"]] == ["1.2.0", "1.1.0", "1.0.0"] and g["latest_version"] == "1.2.0"
    assert [v["latest"] for v in g["versions"]] == [True, False, False] and len({v["digest"] for v in g["versions"]}) == 3
    assert all(v["change_summary"] for v in g["versions"])

    show0 = _ok("show-template", "nf-domain-basic@1.0.0")
    _validate("nf-domain-scaffold-show-template.schema.json", show0)
    assert show0["state"] == "current" and show0["template"]["version"] == "1.0.0" and show0["latest_version"] == "1.2.0"
    assert show0["available_versions"] == ["1.2.0", "1.1.0", "1.0.0"] and len(show0["template"]["files"]) == 4
    assert show0["template"]["files"][0]["path"] in show0["template"]["managed_paths"]
    show_latest = _ok("show-template", "nf-domain-basic")
    assert show_latest["template"]["version"] == "1.2.0" and len(show_latest["template"]["files"]) == 5
    assert "docs/fields.md" in show_latest["template"]["managed_paths"]
    assert show_latest["template"]["template_digest"] != show0["template"]["template_digest"]

    d = _ok("diff-template", "nf-domain-basic", "1.0.0", "1.1.0")
    _validate("nf-domain-scaffold-diff.schema.json", d)
    assert d["identical"] is False and d["counts"]["changed"] == 4 and d["changes"]["added"] == []
    assert d["from"]["digest"] == show0["template"]["template_digest"]
    d2 = _ok("diff-template", "nf-domain-basic", "1.0.0", "1.2.0")
    assert [a["path"] for a in d2["changes"]["added"]] == ["docs/fields.md"] and d2["diff_digest"] != d["diff_digest"]
    _err("NF-DSC-001", "show-template", "Bad Name@1.0.0")
    _err("NF-DSC-001", "show-template", "nf-domain-basic@1.x")
    _err("NF-DSC-002", "show-template", "no-such-template")
    _err("NF-DSC-002", "diff-template", "nf-domain-basic", "1.0.0", "9.9.9")
    _err("NF-DSC-001", "diff-template", "nf-domain-basic", "1.0.0", "x.y.z")

    copy = _template_copy(tmp_path)
    assert _ok("templates", "--templates", str(copy))["count"] == 1
    readme = copy / "nf-domain-basic" / "1.0.0" / "files" / "README.md"
    original = readme.read_bytes()
    readme.write_bytes(original + b"\nTAMPERED\n")
    env = _err("NF-DSC-007", "templates", "--templates", str(copy))
    assert env["error"]["code"] == "NF-DSC-007"
    _err("NF-DSC-007", "show-template", "nf-domain-basic@1.0.0", "--templates", str(copy))
    _err("NF-DSC-007", "new", "tamper-new", "--template", "nf-domain-basic@1.0.0", "--out", str(tmp_path / "tn-out"), "--templates", str(copy))
    assert not (tmp_path / "tn-out").exists()
    _err("NF-DSC-007", "diff-template", "nf-domain-basic", "1.0.0", "1.1.0", "--templates", str(copy))
    readme.write_bytes(original)
    assert _ok("show-template", "nf-domain-basic@1.0.0", "--templates", str(copy))["state"] == "current"

    tjson = copy / "nf-domain-basic" / "1.0.0" / "template.json"
    tj_orig = tjson.read_bytes()
    tjson.write_bytes((json.dumps(loads_strict(tj_orig), ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    _err("NF-DSC-007", "templates", "--templates", str(copy))
    tjson.write_bytes(tj_orig)
    rec = loads_strict(tj_orig)
    rec["template_digest"] = "0" * 64
    tjson.write_bytes(canonical_bytes(rec) + NL)
    _err("NF-DSC-007", "show-template", "nf-domain-basic@1.0.0", "--templates", str(copy))
    tjson.write_bytes(tj_orig)
    tjson.write_bytes(tj_orig.replace(b"nf-scaffold-template/1", b"nf-scaffold-template/2"))
    _err("NF-DSC-007", "templates", "--templates", str(copy))
    tjson.write_bytes(tj_orig)

    readme.write_bytes(original.replace("## 约定".encode("utf-8"), "{{unknown_var}}\n\n## 约定".encode("utf-8")))
    _resign_template(copy / "nf-domain-basic" / "1.0.0")
    assert _ok("templates", "--templates", str(copy))["version_count"] == 3
    _err("NF-DSC-007", "new", "placeholder-pkg", "--template", "nf-domain-basic@1.0.0", "--out", str(tmp_path / "ph-out"), "--templates", str(copy))
    assert not (tmp_path / "ph-out").exists(), "未知占位符必须零写失败"
    _err("NF-DSC-002", "templates", "--templates", str(tmp_path / "no-such-templates-dir"))


# ---------------------------------------------------------------- T05
def test_t05_contract_test_really_runs_tamper_detected_and_failure_is_006(tmp_path: Path) -> None:
    pkg = _make(tmp_path, "1.0.0")
    t = dsc.test_package(pkg)
    assert t["state"] == "passed" and len(t["tests"][0]["contract_digest"]) == 64
    direct = subprocess.run([sys.executable, "-I", str(pkg / "tests" / "test_contract.py")], cwd=str(pkg),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)
    assert direct.returncode == 0
    good = loads_strict(direct.stdout.decode("utf-8").strip().splitlines()[-1])
    assert good["ok"] is True and good["errors"] == []

    sample = pkg / "examples" / "sample.json"
    orig_sample = sample.read_bytes()
    sample.write_bytes(b'{"title": "x", "status": "bogus", "extra": 1}\n')
    bad = subprocess.run([sys.executable, "-I", str(pkg / "tests" / "test_contract.py")], cwd=str(pkg),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)
    assert bad.returncode == 1, "生成的契约测试必须真的校验样例/摘要，篡改时失败"
    parsed = loads_strict(bad.stdout.decode("utf-8").strip().splitlines()[-1])
    assert parsed["ok"] is False and parsed["errors"]
    sample.write_bytes(orig_sample)
    assert dsc.test_package(pkg)["passed"] is True

    contract = pkg / "tests" / "test_contract.py"
    orig_contract = contract.read_bytes()
    contract.write_bytes(orig_contract + b"\n# tampered\n")
    _err("NF-DSC-003", "validate", str(pkg))
    _err("NF-DSC-003", "test", str(pkg))
    contract.write_bytes(orig_contract)
    assert dsc.validate_package(pkg)["state"] == "current"

    copy = _template_copy(tmp_path)
    failing = copy / "nf-domain-basic" / "1.0.0" / "files" / "tests" / "test_contract.py"
    failing.write_bytes((
    "import sys\n"
    "print('{\"ok\": false, \"package\": \"release-ops\", \"checks\": [], \"errors\": [\"forced failure\"], \"contract_digest\": \"0\" * 64}')\n"
    "sys.exit(1)\n"
    ""
    ).encode("utf-8"))
    _resign_template(copy / "nf-domain-basic" / "1.0.0")
    fail_pkg = tmp_path / "forced-fail"
    _ok("new", "release-ops", "--template", "nf-domain-basic@1.0.0", "--out", str(fail_pkg), "--templates", str(copy))
    assert _ok("validate", str(fail_pkg), "--templates", str(copy))["state"] == "current"
    env = _err("NF-DSC-006", "test", str(fail_pkg), "--templates", str(copy))
    rr = env["result"]
    _validate("nf-domain-scaffold-test.schema.json", rr)
    assert rr["state"] == "failed" and rr["passed"] is False and rr["passed_count"] == 0 and rr["failed_count"] == 1
    assert rr["tests"][0]["ok"] is False and rr["tests"][0]["returncode"] == 1 and "forced failure" in rr["tests"][0]["error"]

    zero = copy / "nf-domain-basic" / "1.0.0" / "files" / "tests" / "test_contract.py"
    zero.write_bytes((
    "print('{\"ok\": false, \"package\": \"release-ops\", \"checks\": [], \"errors\": [\"silent false\"], \"contract_digest\": \"0\" * 64}')\n"
    ""
    ).encode("utf-8"))
    _resign_template(copy / "nf-domain-basic" / "1.0.0")
    zero_pkg = tmp_path / "silent-false"
    _ok("new", "release-ops", "--template", "nf-domain-basic@1.0.0", "--out", str(zero_pkg), "--templates", str(copy))
    env2 = _err("NF-DSC-006", "test", str(zero_pkg), "--templates", str(copy))
    assert env2["result"]["state"] == "failed" and env2["result"]["tests"][0]["returncode"] == 0 and env2["result"]["tests"][0]["ok"] is False


# ---------------------------------------------------------------- T06
def test_t06_validate_tamper_matrix_manifest_schema_sample_contracts_pin_digest_003(tmp_path: Path) -> None:
    pristine = _make(tmp_path, "1.0.0", sub="pristine")
    _err("NF-DSC-002", "validate", str(tmp_path / "does-not-exist"))

    def case(label: str) -> Path:
        dst = tmp_path / ("case-" + label)
        shutil.copytree(pristine, dst)
        return dst

    def expect_invalid(pkg: Path, label: str, issue_code: str | None = None) -> dict:
        env = _err("NF-DSC-003", "validate", str(pkg))
        rr = env["result"]
        _validate("nf-domain-scaffold-validate.schema.json", rr)
        assert rr["state"] == "invalid" and rr["valid"] is False and rr["current"] is False, (label, rr["state"], rr["issues"])
        if issue_code is not None:
            assert issue_code in [i["code"] for i in rr["issues"]], (label, rr["issues"])
        return rr

    p = case("schema"); _put(p / "schema" / "domain.schema.json", (p / "schema" / "domain.schema.json").read_bytes() + b"\n"); expect_invalid(p, "schema", "file_tampered")
    p = case("sample"); _put(p / "examples" / "sample.json", (p / "examples" / "sample.json").read_bytes() + b"\n"); expect_invalid(p, "sample", "file_tampered")
    p = case("contract"); _put(p / "tests" / "test_contract.py", (p / "tests" / "test_contract.py").read_bytes() + b"\n# x\n"); expect_invalid(p, "contract", "file_tampered")
    p = case("readme"); _put(p / "README.md", (p / "README.md").read_bytes() + b"\nedited\n"); expect_invalid(p, "readme", "file_tampered")
    p = case("missing"); (p / "README.md").unlink(); expect_invalid(p, "missing", "file_missing")
    p = case("nomanifest"); (p / "manifest.json").unlink(); expect_invalid(p, "nomanifest", "manifest_missing")
    p = case("pretty"); mp = p / "manifest.json"; m = loads_strict(mp.read_bytes()); mp.write_bytes((json.dumps(m, ensure_ascii=False, indent=2) + "\n").encode("utf-8")); expect_invalid(p, "pretty", "manifest_not_canonical")
    p = case("crlf"); mp = p / "manifest.json"; mp.write_bytes(mp.read_bytes().replace(NL, b"\r\n")); expect_invalid(p, "crlf", "manifest_not_canonical")
    p = case("bom"); mp = p / "manifest.json"; mp.write_bytes(BOM + mp.read_bytes()); expect_invalid(p, "bom", "manifest_not_canonical")
    p = case("pin"); mp = p / "manifest.json"; m = loads_strict(mp.read_bytes()); m["template_ref"]["digest"] = "0" * 64; mp.write_bytes(canonical_bytes(m) + NL); expect_invalid(p, "pin", "manifest_schema")
    p = case("pinver"); mp = p / "manifest.json"; m = loads_strict(mp.read_bytes()); m["template_ref"]["version"] = "1.1.0"; mp.write_bytes(canonical_bytes(m) + NL); expect_invalid(p, "pinver", "manifest_schema")
    p = case("digest"); mp = p / "manifest.json"; m = loads_strict(mp.read_bytes()); m["package_digest"] = "f" * 64; mp.write_bytes(canonical_bytes(m) + NL); expect_invalid(p, "digest", "manifest_schema")
    p = case("extra"); mp = p / "manifest.json"; m = loads_strict(mp.read_bytes()); m["extra"] = 1; mp.write_bytes(canonical_bytes(m) + NL); expect_invalid(p, "extra", "manifest_schema")
    p = case("resign-edit"); _put(p / "schema" / "domain.schema.json", (p / "schema" / "domain.schema.json").read_bytes() + b"\n"); _resign_manifest(p); expect_invalid(p, "resign-edit", "template_content_mismatch")
    p = case("resign-sample"); _put(p / "examples" / "sample.json", b'{"title": "edited", "status": "draft", "priority": 1}\n'); _resign_manifest(p); expect_invalid(p, "resign-sample", "template_content_mismatch")
    p = case("resign-test"); _put(p / "tests" / "test_contract.py", (p / "tests" / "test_contract.py").read_bytes() + b"\n# x\n"); _resign_manifest(p); expect_invalid(p, "resign-test", "template_content_mismatch")
    p = case("resign-pin"); mp = p / "manifest.json"; m = loads_strict(mp.read_bytes()); m["template_ref"]["version"] = "1.1.0"; m["template_ref"]["digest"] = dsc.show_template("nf-domain-basic@1.1.0")["template"]["template_digest"]; mp.write_bytes(canonical_bytes(m) + NL); _resign_manifest(p)
    env = _err("NF-DSC-003", "validate", str(p))
    assert env["result"]["state"] == "invalid" and "template_content_mismatch" in [i["code"] for i in env["result"]["issues"]]
    assert len(_snap(pristine)) == 5 and _snap(_make(tmp_path, "1.0.0", sub="pristine-same")) == _snap(pristine), "validate 失败不改包文件"


# ---------------------------------------------------------------- T07
def test_t07_template_source_changed_stale_pin_mismatch_missing_invalid(tmp_path: Path) -> None:
    pkg = _make(tmp_path, "1.0.0")
    copy = _template_copy(tmp_path)
    base = _snap(pkg)
    v = _ok("validate", str(pkg), "--templates", str(copy))
    assert v["state"] == "current" and v["template"]["checked"] is True
    assert v["template"]["digest"] == v["template"]["recorded_digest"] == v["template"]["actual_digest"]

    readme = copy / "nf-domain-basic" / "1.0.0" / "files" / "README.md"
    orig_readme = readme.read_bytes()
    readme.write_bytes(orig_readme + b"\nTEMPLATE SOURCE CHANGED\n")
    env = _err("NF-DSC-004", "validate", str(pkg), "--templates", str(copy))
    rr = env["result"]
    _validate("nf-domain-scaffold-validate.schema.json", rr)
    assert rr["state"] == "stale" and rr["valid"] is False and rr["current"] is False
    assert "template_source_changed" in [i["code"] for i in rr["issues"]], rr["issues"]
    assert rr["template"]["actual_digest"] != rr["template"]["digest"] and rr["template"]["present"] is True
    assert _snap(pkg) == base, "stale validate 不改域包"
    _err("NF-DSC-004", "test", str(pkg), "--templates", str(copy))
    _err("NF-DSC-004", "dev-link", str(pkg), "--root", str(tmp_path / "stale-root"), "--templates", str(copy))
    assert not (tmp_path / "stale-root" / "dev-links.json").exists()
    _err("NF-DSC-004", "upgrade", str(pkg), "--to-template", "1.1.0", "--confirm", "--templates", str(copy))
    assert _snap(pkg) == base
    readme.write_bytes(orig_readme)
    assert _ok("validate", str(pkg), "--templates", str(copy))["state"] == "current"

    readme.write_bytes(orig_readme + b"\nNEW SOURCE\n")
    rec = _resign_template(copy / "nf-domain-basic" / "1.0.0")
    assert _ok("templates", "--templates", str(copy))["templates"][0]["versions"][2]["digest"] == rec["template_digest"]
    env = _err("NF-DSC-004", "validate", str(pkg), "--templates", str(copy))
    assert env["result"]["state"] == "stale" and "template_pin_mismatch" in [i["code"] for i in env["result"]["issues"]]
    readme.write_bytes(orig_readme)
    _resign_template(copy / "nf-domain-basic" / "1.0.0")
    assert _ok("validate", str(pkg), "--templates", str(copy))["state"] == "current"

    tjson = copy / "nf-domain-basic" / "1.0.0" / "template.json"
    orig_tj = tjson.read_bytes()
    tjson.write_bytes(b"{not json\n")
    env = _err("NF-DSC-007", "validate", str(pkg), "--templates", str(copy))
    rr = env["result"]
    _validate("nf-domain-scaffold-validate.schema.json", rr)
    assert rr["state"] == "invalid" and "template_invalid" in [i["code"] for i in rr["issues"]]
    tjson.write_bytes(orig_tj)
    assert _ok("validate", str(pkg), "--templates", str(copy))["state"] == "current"

    (copy / "nf-domain-basic" / "1.0.0" / "files" / "tests" / "test_contract.py").unlink()
    env = _err("NF-DSC-007", "validate", str(pkg), "--templates", str(copy))
    assert env["result"]["state"] == "invalid" and "template_invalid" in [i["code"] for i in env["result"]["issues"]]
    shutil.rmtree(copy / "nf-domain-basic" / "1.0.0")
    env = _err("NF-DSC-004", "validate", str(pkg), "--templates", str(copy))
    assert env["result"]["state"] == "stale" and "template_missing" in [i["code"] for i in env["result"]["issues"]]
    assert _snap(pkg) == base

# ---------------------------------------------------------------- T08
def test_t08_upgrade_dry_run_diff_zero_write_plan_digest_flags(tmp_path: Path) -> None:
    pkg = _make(tmp_path, "1.0.0")
    _put(pkg / "notes.md", "my notes\n")
    _put(pkg / "src" / "custom.py", "VALUE = 1\n")
    snap = _snap(pkg)
    dry = _ok("upgrade", str(pkg), "--to-template", "1.1.0", "--dry-run")
    _validate("nf-domain-scaffold-upgrade.schema.json", dry)
    assert dry["mode"] == "dry-run" and dry["dry_run"] is True and dry["confirmed"] is False
    assert dry["applied"] is False and dry["changed"] is False and dry["written"] == [] and dry["removed"] == []
    assert dry["already_current"] is False and dry["state_before"] == "current" and dry["state_after"] == "current"
    assert dry["from"] == {"name": "nf-domain-basic", "version": "1.0.0", "digest": dsc.show_template("nf-domain-basic@1.0.0")["template"]["template_digest"]}
    assert dry["to"]["name"] == "nf-domain-basic" and dry["to"]["version"] == "1.1.0" and dry["to"]["digest"] == dsc.show_template("nf-domain-basic@1.1.0")["template"]["template_digest"]
    assert [c["path"] for c in dry["changes"]["changed"]] == ["README.md", "examples/sample.json", "schema/domain.schema.json", "tests/test_contract.py"]
    assert dry["changes"]["added"] == [] and dry["changes"]["removed"] == [] and dry["changes"]["unchanged"] == []
    for c in dry["changes"]["changed"]:
        assert c["old_sha256"] != c["new_sha256"] and len(c["old_sha256"]) == 64 and len(c["new_sha256"]) == 64
        assert c["old_bytes"] > 0 and c["new_bytes"] > 0 and c["role"] in ("readme", "schema", "example", "contract_test")
    assert dry["counts"] == {"changed": 4, "added": 0, "removed": 0, "unchanged": 0, "conflicts": 0, "authored": 2}
    assert dry["authored_preserved"] == ["notes.md", "src/custom.py"] and dry["conflicts"] == []
    assert dry["would_write"] == ["README.md", "examples/sample.json", "manifest.json", "schema/domain.schema.json", "tests/test_contract.py"]
    assert dry["would_remove"] == [] and len(dry["plan_digest"]) == 64
    assert _snap(pkg) == snap, "upgrade --dry-run 必须零写"

    dry_default = _ok("upgrade", str(pkg), "--to-template", "1.1.0")
    assert dry_default["mode"] == "dry-run" and dry_default["plan_digest"] == dry["plan_digest"] and _snap(pkg) == snap
    dry_again = _ok("upgrade", str(pkg), "--to-template", "1.1.0", "--dry-run")
    assert dry_again["plan_digest"] == dry["plan_digest"] and dry_again["result_digest"] == dry["result_digest"]

    dry12 = _ok("upgrade", str(pkg), "--to-template", "1.2.0", "--dry-run")
    _validate("nf-domain-scaffold-upgrade.schema.json", dry12)
    assert [a["path"] for a in dry12["changes"]["added"]] == ["docs/fields.md"] and dry12["changes"]["removed"] == []
    assert dry12["counts"] == {"changed": 4, "added": 1, "removed": 0, "unchanged": 0, "conflicts": 0, "authored": 2}
    assert "docs/fields.md" in dry12["would_write"] and len(dry12["would_write"]) == 6
    assert dry12["plan_digest"] != dry["plan_digest"] and _snap(pkg) == snap

    _err("NF-DSC-001", "upgrade", str(pkg), "--to-template", "1.1.0", "--dry-run", "--confirm")
    _err("NF-DSC-001", "upgrade", str(pkg), "--to-template", "1.x")
    _err("NF-DSC-001", "upgrade", str(pkg), "--to-template", "other-template@1.1.0")
    _err("NF-DSC-002", "upgrade", str(pkg), "--to-template", "9.9.9")
    _err("NF-DSC-002", "upgrade", str(tmp_path / "no-such-pkg"), "--to-template", "1.1.0")
    _err("NF-DSC-001", "upgrade", str(pkg), "--to-template", "nf-domain-basic@bad")
    assert _snap(pkg) == snap


# ---------------------------------------------------------------- T09
def test_t09_upgrade_confirm_applies_managed_repins_preserves_authored_current(tmp_path: Path) -> None:
    pkg = _make(tmp_path, "1.0.0")
    _put(pkg / "notes.md", "keep notes\n")
    _put(pkg / "src" / "custom.py", "VALUE = 1\n")
    authored_before = {rel: (pkg / rel).read_bytes() for rel in ("notes.md", "src/custom.py")}
    old_manifest = loads_strict((pkg / "manifest.json").read_bytes())
    old_snap = _snap(pkg)
    up = _ok("upgrade", str(pkg), "--to-template", "1.1.0", "--confirm")
    _validate("nf-domain-scaffold-upgrade.schema.json", up)
    assert up["mode"] == "confirm" and up["dry_run"] is False and up["confirmed"] is True
    assert up["applied"] is True and up["changed"] is True and up["already_current"] is False
    assert up["from"]["version"] == "1.0.0" and up["to"]["version"] == "1.1.0"
    assert up["to"]["digest"] == dsc.show_template("nf-domain-basic@1.1.0")["template"]["template_digest"]
    assert up["counts"] == {"changed": 4, "added": 0, "removed": 0, "unchanged": 0, "conflicts": 0, "authored": 2}
    assert up["authored_preserved"] == ["notes.md", "src/custom.py"] and up["conflicts"] == []
    assert up["written"] == ["README.md", "examples/sample.json", "manifest.json", "schema/domain.schema.json", "tests/test_contract.py"]
    assert up["removed"] == [] and up["state_after"] == "current"
    assert up["validation"] == {"state": "current", "valid": True, "current": True}
    for rel, raw in authored_before.items():
        assert (pkg / rel).read_bytes() == raw, ("自定义 authored 文件必须原样保留", rel)
    m = loads_strict((pkg / "manifest.json").read_bytes())
    _validate("nf-domain-package.schema.json", m)
    assert m["template_ref"]["version"] == "1.1.0" and m["template_ref"]["digest"] == up["to"]["digest"]
    assert m["package_digest"] != old_manifest["package_digest"]
    assert "owner" in loads_strict((pkg / "schema" / "domain.schema.json").read_bytes())["required"]
    v = _ok("validate", str(pkg))
    assert v["state"] == "current" and v["package"]["package_digest"] == m["package_digest"]
    t = _ok("test", str(pkg))
    assert t["passed"] is True and "owner_contract" in t["tests"][0]["checks"]
    fresh = _make(tmp_path, "1.1.0", sub="fresh-11")
    fresh_snap = _snap(fresh)
    assert fresh_snap["manifest.json"] == (pkg / "manifest.json").read_bytes(), "升级结果与同参数 fresh new 完全一致"
    for rel in m["managed_paths"]:
        assert (pkg / rel).read_bytes() == fresh_snap[rel], rel
    snap_after = _snap(pkg)
    again = _ok("upgrade", str(pkg), "--to-template", "1.1.0", "--confirm")
    assert again["already_current"] is True and again["applied"] is False and again["changed"] is False
    assert again["written"] == [] and again["removed"] == [] and _snap(pkg) == snap_after

    up12 = _ok("upgrade", str(pkg), "--to-template", "1.2.0", "--confirm")
    _validate("nf-domain-scaffold-upgrade.schema.json", up12)
    assert up12["applied"] is True and [a["path"] for a in up12["changes"]["added"]] == ["docs/fields.md"]
    assert "docs/fields.md" in up12["written"] and (pkg / "docs" / "fields.md").is_file()
    assert up12["authored_preserved"] == ["notes.md", "src/custom.py"]
    assert _ok("validate", str(pkg))["state"] == "current" and "labels_contract" in _ok("test", str(pkg))["tests"][0]["checks"]
    for rel, raw in authored_before.items():
        assert (pkg / rel).read_bytes() == raw
    fresh12 = _make(tmp_path, "1.2.0", sub="fresh-12")
    assert _snap(fresh12)["manifest.json"] == (pkg / "manifest.json").read_bytes()

    down = _ok("upgrade", str(pkg), "--to-template", "1.0.0", "--confirm")
    _validate("nf-domain-scaffold-upgrade.schema.json", down)
    assert down["applied"] is True and [r["path"] for r in down["changes"]["removed"]] == ["docs/fields.md"]
    assert down["removed"] == ["docs/fields.md"] and down["written"] == ["README.md", "examples/sample.json", "manifest.json", "schema/domain.schema.json", "tests/test_contract.py"]
    assert not (pkg / "docs" / "fields.md").exists() and not (pkg / "docs").exists()
    for rel, raw in authored_before.items():
        assert (pkg / rel).read_bytes() == raw
    v3 = _ok("validate", str(pkg))
    assert v3["state"] == "current" and v3["package"]["package_digest"] == old_manifest["package_digest"]
    assert v3["package"]["template_ref"] == old_manifest["template_ref"]
    assert _ok("test", str(pkg))["passed"] is True
    assert _snap(pkg)["README.md"] == old_snap["README.md"]


# ---------------------------------------------------------------- T10
def test_t10_upgrade_conflicts_locally_modified_authored_collision_zero_write(tmp_path: Path) -> None:
    pkg = _make(tmp_path, "1.0.0")
    schema = pkg / "schema" / "domain.schema.json"
    orig_schema = schema.read_bytes()
    schema.write_bytes(orig_schema + b" ")
    snap = _snap(pkg)
    dry = _ok("upgrade", str(pkg), "--to-template", "1.2.0", "--dry-run")
    _validate("nf-domain-scaffold-upgrade.schema.json", dry)
    assert dry["applied"] is False and dry["counts"]["conflicts"] == 1
    assert len(dry["conflicts"]) == 1 and dry["conflicts"][0]["code"] == "locally_modified_managed"
    assert dry["conflicts"][0]["path"] == "schema/domain.schema.json" and dry["conflicts"][0]["message"]
    assert dry["counts"]["changed"] == 4 and dry["counts"]["added"] == 1
    assert _snap(pkg) == snap
    env = _err("NF-DSC-005", "upgrade", str(pkg), "--to-template", "1.2.0", "--confirm")
    rr = env["result"]
    _validate("nf-domain-scaffold-upgrade.schema.json", rr)
    assert rr["mode"] == "confirm" and rr["applied"] is False and rr["changed"] is False and rr["written"] == []
    assert rr["conflicts"][0]["code"] == "locally_modified_managed" and rr["conflicts"][0]["path"] == "schema/domain.schema.json"
    assert _snap(pkg) == snap and loads_strict((pkg / "manifest.json").read_bytes())["template_ref"]["version"] == "1.0.0"
    schema.write_bytes(orig_schema)
    assert _ok("validate", str(pkg))["state"] == "current"

    _put(pkg / "docs" / "fields.md", "my own docs\n")
    _put(pkg / "tests" / "extra_test.py", "VALUE = 2\n")
    snap2 = _snap(pkg)
    dry2 = _ok("upgrade", str(pkg), "--to-template", "1.2.0", "--dry-run")
    assert len(dry2["conflicts"]) == 1 and dry2["conflicts"][0]["code"] == "authored_path_collision"
    assert dry2["conflicts"][0]["path"] == "docs/fields.md" and dry2["conflicts"][0]["message"]
    assert "docs/fields.md" not in dry2["authored_preserved"] and "tests/extra_test.py" in dry2["authored_preserved"]
    assert dry2["counts"]["conflicts"] == 1 and dry2["counts"]["authored"] == 1 and dry2["authored_preserved"] == ["tests/extra_test.py"]
    env = _err("NF-DSC-005", "upgrade", str(pkg), "--to-template", "1.2.0", "--confirm")
    rr = env["result"]
    assert rr["conflicts"][0]["code"] == "authored_path_collision" and rr["applied"] is False
    assert _snap(pkg) == snap2 and (pkg / "docs" / "fields.md").read_text(encoding="utf-8") == "my own docs\n"
    (pkg / "docs" / "fields.md").unlink()
    (pkg / "docs").rmdir()
    up = _ok("upgrade", str(pkg), "--to-template", "1.2.0", "--confirm")
    assert up["applied"] is True and "tests/extra_test.py" in up["authored_preserved"]
    assert (pkg / "tests" / "extra_test.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    assert _ok("validate", str(pkg))["state"] == "current"

    _put(pkg / "docs" / "fields.md", "customized fields doc\n")
    snap3 = _snap(pkg)
    dry3 = _ok("upgrade", str(pkg), "--to-template", "1.0.0", "--dry-run")
    assert len(dry3["conflicts"]) == 1 and dry3["conflicts"][0]["code"] == "locally_modified_managed"
    assert dry3["conflicts"][0]["path"] == "docs/fields.md"
    env = _err("NF-DSC-005", "upgrade", str(pkg), "--to-template", "1.0.0", "--confirm")
    assert env["result"]["applied"] is False and _snap(pkg) == snap3
    assert (pkg / "docs" / "fields.md").read_text(encoding="utf-8") == "customized fields doc\n"
    assert loads_strict((pkg / "manifest.json").read_bytes())["template_ref"]["version"] == "1.2.0"

    pkg2 = _make(tmp_path, "1.0.0", sub="coincide")
    target = _render("1.1.0")
    _put(pkg2 / "README.md", target["README.md"])
    dry4 = _ok("upgrade", str(pkg2), "--to-template", "1.1.0", "--dry-run")
    assert dry4["conflicts"] == [] and dry4["counts"]["changed"] == 4
    up4 = _ok("upgrade", str(pkg2), "--to-template", "1.1.0", "--confirm")
    _validate("nf-domain-scaffold-upgrade.schema.json", up4)
    assert up4["applied"] is True and "README.md" not in up4["written"], "本地已等于目标渲染的受管文件不算冲突也不重写"
    assert _ok("validate", str(pkg2))["state"] == "current" and _ok("test", str(pkg2))["passed"] is True


# ---------------------------------------------------------------- T11
def test_t11_dev_link_local_registry_new_process_unlink_keeps_files_and_env(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    pkg_a = _new_at(root / "release-ops", "release-ops", "1.0.0")
    pkg_b = _new_at(root / "notes-hub", "notes-hub", "1.1.0")
    outside = _new_at(tmp_path / "elsewhere" / "outside-pkg", "outside-pkg", "1.0.0")
    env_before = dict(os.environ)
    pypath_before = os.environ.get("PYTHONPATH")
    path_before = os.environ.get("PATH")
    syspath_before = list(sys.path)
    site_dirs = [Path(p) for p in site.getsitepackages() if Path(p).is_dir()]
    site_before = {str(p): sorted(x.name for x in p.iterdir()) for p in site_dirs}
    pkg_snaps = {str(p): _snap(p) for p in (pkg_a, pkg_b, outside)}
    root_top_before = sorted(p.name for p in root.iterdir())

    r = _ok("dev-link", str(pkg_a), "--root", str(root))
    _validate("nf-domain-scaffold-dev-link.schema.json", r)
    assert r["root"] == root.resolve().as_posix() and r["already"] is False and r["written"] is True
    assert r["link"] == {"name": "release-ops", "path": "release-ops", "package_id": "dpkg_release_ops",
                         "package_version": "0.1.0", "package_digest": loads_strict((pkg_a / "manifest.json").read_bytes())["package_digest"]}
    assert r["global_env_modified"] is False and r["link_count"] == 1 and r["target"] == pkg_a.resolve().as_posix()
    regp = root / "dev-links.json"
    assert regp.is_file()
    raw = regp.read_bytes()
    assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL)
    reg = loads_strict(raw)
    _validate("nf-dev-links.schema.json", reg)
    assert reg["schema"] == "nf-dev-links/1" and len(reg["links"]) == 1
    assert reg["registry_digest"] == digest({k: v for k, v in reg.items() if k != "registry_digest"}) == r["registry_digest"]
    assert {p.name for p in root.iterdir()} == set(root_top_before) | {"dev-links.json"}, "dev-link 只在 root 写 dev-links.json"
    r2 = _ok("dev-link", str(pkg_a), "--root", str(root))
    assert r2["already"] is True and r2["written"] is False and r2["link_count"] == 1 and regp.read_bytes() == raw

    proc = run_cli("--json", "domain-scaffold", "links", "--root", str(root))
    assert proc.returncode == 0, proc.stderr
    rr = proc.envelope()["result"]
    _validate("nf-domain-scaffold-links.schema.json", rr)
    assert rr["registry_present"] is True and rr["count"] == 1 and rr["current_count"] == 1 and rr["stale_count"] == 0
    assert rr["links"][0]["state"] == "current" and rr["links"][0]["target"] == pkg_a.resolve().as_posix()
    procv = run_cli("--json", "domain-scaffold", "verify", "--root", str(root))
    assert procv.returncode == 0, procv.stderr
    vr = procv.envelope()["result"]
    _validate("nf-domain-scaffold-verify.schema.json", vr)
    assert vr["state"] == "current" and vr["counts"] == {"links": 1, "current": 1, "stale": 0, "invalid": 0}

    rb = _ok("dev-link", str(pkg_b), "--root", str(root))
    assert rb["link_count"] == 2 and rb["link"]["path"] == "notes-hub"
    ro = _ok("dev-link", str(outside), "--root", str(root))
    assert ro["link"]["path"] == outside.resolve().as_posix() and Path(ro["link"]["path"]).is_absolute() and ro["link_count"] == 3
    alt = _new_at(tmp_path / "alt" / "release-ops", "release-ops", "1.1.0")
    reg_before = regp.read_bytes()
    _err("NF-DSC-005", "dev-link", str(alt), "--root", str(root))
    assert regp.read_bytes() == reg_before, "同名异目标 dev-link 冲突零写"
    links = _ok("links", "--root", str(root))
    assert links["count"] == 3 and links["current_count"] == 3 and links["stale_count"] == 0
    assert [i["name"] for i in links["links"]] == ["notes-hub", "outside-pkg", "release-ops"]

    assert dict(os.environ) == env_before, "dev-link 不得改进程环境"
    assert os.environ.get("PYTHONPATH") == pypath_before and os.environ.get("PATH") == path_before
    assert list(sys.path) == syspath_before and {str(p): sorted(x.name for x in p.iterdir()) for p in site_dirs} == site_before
    for p in (pkg_a, pkg_b, outside):
        assert _snap(p) == pkg_snaps[str(p)], "dev-link 不得修改域包文件"

    pkg_snap_before = _snap(pkg_a)
    u = _ok("unlink", "release-ops", "--root", str(root))
    _validate("nf-domain-scaffold-unlink.schema.json", u)
    assert u["name"] == "release-ops" and u["removed"]["path"] == "release-ops" and u["remaining"] == 2
    assert u["package_files_touched"] is False and u["registry_path"] == str(regp.resolve())
    assert _snap(pkg_a) == pkg_snap_before and pkg_a.is_dir() and (pkg_a / "manifest.json").is_file()
    reg2 = loads_strict(regp.read_bytes())
    _validate("nf-dev-links.schema.json", reg2)
    assert [e["name"] for e in reg2["links"]] == ["notes-hub", "outside-pkg"]
    links2 = _ok("links", "--root", str(root))
    assert links2["count"] == 2 and links2["current_count"] == 2 and [i["name"] for i in links2["links"]] == ["notes-hub", "outside-pkg"]
    assert _ok("verify", "--root", str(root))["state"] == "current"
    rbytes = regp.read_bytes()
    _err("NF-DSC-002", "unlink", "release-ops", "--root", str(root))
    assert regp.read_bytes() == rbytes, "unlink 未登记 name 零写"
    empty = tmp_path / "empty-root"
    empty.mkdir()
    _err("NF-DSC-002", "unlink", "release-ops", "--root", str(empty))
    assert not (empty / "dev-links.json").exists()
    _ok("unlink", "notes-hub", "--root", str(root))
    last = _ok("unlink", "outside-pkg", "--root", str(root))
    assert last["remaining"] == 0
    reg3 = loads_strict(regp.read_bytes())
    _validate("nf-dev-links.schema.json", reg3)
    assert reg3["links"] == [] and reg3["registry_digest"] == last["registry_digest"]
    v3 = _ok("verify", "--root", str(root))
    assert v3["state"] == "current" and v3["counts"] == {"links": 0, "current": 0, "stale": 0, "invalid": 0}
    assert _snap(pkg_a) == pkg_snap_before and _snap(pkg_b) == pkg_snaps[str(pkg_b)] and _snap(outside) == pkg_snaps[str(outside)]


# ---------------------------------------------------------------- T12
def test_t12_dev_link_stale_moved_tampered_changed_replaced_registry_tamper(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    pkg = _new_at(root / "release-ops", "release-ops", "1.0.0")
    other = _new_at(root / "notes-hub", "notes-hub", "1.0.0")
    _ok("dev-link", str(pkg), "--root", str(root))
    _ok("dev-link", str(other), "--root", str(root))

    def item_named(links: dict, name: str) -> dict:
        found = [i for i in links["links"] if i["name"] == name]
        assert len(found) == 1, links["links"]
        return found[0]

    readme = pkg / "README.md"
    orig = readme.read_bytes()
    readme.write_bytes(orig + b"\nTAMPER\n")
    links = _ok("links", "--root", str(root))
    _validate("nf-domain-scaffold-links.schema.json", links)
    assert links["count"] == 2 and links["current_count"] == 1 and links["stale_count"] == 1
    it = item_named(links, "release-ops")
    assert it["state"] == "stale" and it["reason"] == "target_invalid" and it["target_state"] == "invalid"
    assert "file_tampered" in it["issue_codes"] and it["hint"] and "unlink" in it["hint"]
    env = _err("NF-DSC-004", "verify", "--root", str(root))
    rr = env["result"]
    _validate("nf-domain-scaffold-verify.schema.json", rr)
    assert rr["state"] == "stale" and rr["valid"] is False and rr["current"] is False and rr["verified"] is True
    assert rr["counts"] == {"links": 2, "current": 1, "stale": 1, "invalid": 0}
    assert rr["issues"][0]["code"] == "link_target_invalid" and rr["issues"][0]["kind"] == "stale" and rr["issues"][0]["target"] == "release-ops"
    _err("NF-DSC-003", "validate", str(pkg))
    readme.write_bytes(orig)
    assert _ok("verify", "--root", str(root))["state"] == "current"

    moved = tmp_path / "moved-ops"
    shutil.move(str(pkg), str(moved))
    links = _ok("links", "--root", str(root))
    _validate("nf-domain-scaffold-links.schema.json", links)
    it = item_named(links, "release-ops")
    assert it["state"] == "stale" and it["reason"] == "target_missing" and it["target_state"] is None and it["hint"]
    env = _err("NF-DSC-004", "verify", "--root", str(root))
    assert env["result"]["issues"][0]["code"] == "link_target_missing" and env["result"]["counts"]["stale"] == 1
    assert item_named(links, "notes-hub")["state"] == "current" and other.is_dir()
    shutil.move(str(moved), str(pkg))
    assert _ok("verify", "--root", str(root))["state"] == "current"

    backup = tmp_path / "backup-ops"
    shutil.move(str(pkg), str(backup))
    newpkg = _new_at(root / "release-ops", "release-ops", "1.1.0")
    links = _ok("links", "--root", str(root))
    it = item_named(links, "release-ops")
    assert it["state"] == "stale" and it["reason"] == "package_changed" and it["target_state"] == "current"
    assert it["actual_package_digest"] == loads_strict((newpkg / "manifest.json").read_bytes())["package_digest"] != it["package_digest"]
    assert it["hint"] and "unlink" in it["hint"]
    env = _err("NF-DSC-004", "verify", "--root", str(root))
    assert env["result"]["issues"][0]["code"] == "link_package_changed"
    _ok("unlink", "release-ops", "--root", str(root))
    _ok("dev-link", str(newpkg), "--root", str(root))
    assert _ok("verify", "--root", str(root))["state"] == "current"

    regp = root / "dev-links.json"
    reg_raw = regp.read_bytes()
    reg = loads_strict(reg_raw)
    regp.write_bytes(reg_raw + b" ")
    _err("NF-DSC-003", "links", "--root", str(root))
    env = _err("NF-DSC-003", "verify", "--root", str(root))
    rr = env["result"]
    _validate("nf-domain-scaffold-verify.schema.json", rr)
    assert rr["state"] == "invalid" and rr["valid"] is False and rr["current"] is False and rr["verified"] is False
    assert rr["counts"]["invalid"] == 1 and rr["issues"][0]["kind"] == "invalid" and rr["issues"][0]["code"] == "registry_invalid"
    regp.write_bytes(reg_raw)
    regp.write_bytes((json.dumps(reg, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    _err("NF-DSC-003", "links", "--root", str(root))
    _err("NF-DSC-003", "verify", "--root", str(root))
    regp.write_bytes(reg_raw)
    bad = copy.deepcopy(reg)
    bad["links"][0]["package_digest"] = "0" * 64
    regp.write_bytes(canonical_bytes(bad) + NL)
    _err("NF-DSC-003", "links", "--root", str(root))
    _err("NF-DSC-003", "verify", "--root", str(root))
    regp.write_bytes(reg_raw)
    bad = copy.deepcopy(reg)
    bad["extra"] = 1
    bad["registry_digest"] = digest({k: v for k, v in bad.items() if k != "registry_digest"})
    regp.write_bytes(canonical_bytes(bad) + NL)
    _err("NF-DSC-003", "links", "--root", str(root))
    regp.write_bytes(reg_raw)
    bad = copy.deepcopy(reg)
    bad["links"][0]["path"] = "../escape"
    bad["registry_digest"] = digest({k: v for k, v in bad.items() if k != "registry_digest"})
    regp.write_bytes(canonical_bytes(bad) + NL)
    _err("NF-DSC-003", "links", "--root", str(root))
    _err("NF-DSC-003", "verify", "--root", str(root))
    regp.write_bytes(reg_raw)
    assert _ok("verify", "--root", str(root))["state"] == "current"

    replacement = _new_at(tmp_path / "elsewhere" / "other-pkg", "other-pkg", "1.0.0")
    repl_digest = loads_strict((replacement / "manifest.json").read_bytes())["package_digest"]
    shutil.rmtree(newpkg)
    shutil.copytree(replacement, newpkg)
    links = _ok("links", "--root", str(root))
    it = item_named(links, "release-ops")
    assert it["state"] == "stale" and it["reason"] == "target_replaced" and it["target_state"] == "current"
    assert it["actual_package_digest"] == repl_digest and it["hint"]
    env = _err("NF-DSC-004", "verify", "--root", str(root))
    assert env["result"]["issues"][0]["code"] == "link_target_replaced"
    assert item_named(links, "notes-hub")["state"] == "current"


# ---------------------------------------------------------------- T13
def test_t13_cli_subprocess_json_human_help_exit_codes_no_global_env(tmp_path: Path) -> None:
    env_before = dict(os.environ)
    site_dirs = [Path(p) for p in site.getsitepackages() if Path(p).is_dir()]
    site_before = {str(p): sorted(x.name for x in p.iterdir()) for p in site_dirs}
    w = tmp_path / "sub"
    p0 = run_cli("--json", "domain-scaffold", "templates")
    assert p0.returncode == 0, p0.stderr
    e = p0.envelope()
    _validate("nf-domain-scaffold-templates.schema.json", e["result"])
    assert e["result"]["version_count"] == 3
    out = w / "cli-pkg"
    p = run_cli("--json", "domain-scaffold", "new", "cli-pkg", "--template", "nf-domain-basic@1.0.0", "--out", str(out))
    assert p.returncode == 0, p.stderr
    e = p.envelope(); _validate("nf-domain-scaffold-new.schema.json", e["result"])
    p = run_cli("--json", "domain-scaffold", "validate", str(out))
    e = p.envelope(); _validate("nf-domain-scaffold-validate.schema.json", e["result"]); assert e["result"]["state"] == "current"
    p = run_cli("--json", "domain-scaffold", "test", str(out))
    e = p.envelope(); _validate("nf-domain-scaffold-test.schema.json", e["result"]); assert e["result"]["passed"] is True
    p = run_cli("--json", "domain-scaffold", "upgrade", str(out), "--to-template", "1.1.0", "--dry-run")
    e = p.envelope(); _validate("nf-domain-scaffold-upgrade.schema.json", e["result"]); assert e["result"]["applied"] is False and e["result"]["mode"] == "dry-run"
    p = run_cli("--json", "domain-scaffold", "upgrade", str(out), "--to-template", "1.1.0", "--confirm")
    e = p.envelope(); _validate("nf-domain-scaffold-upgrade.schema.json", e["result"]); assert e["result"]["applied"] is True
    root = tmp_path / "subroot"
    p = run_cli("--json", "domain-scaffold", "dev-link", str(out), "--root", str(root))
    e = p.envelope(); _validate("nf-domain-scaffold-dev-link.schema.json", e["result"]); assert e["result"]["global_env_modified"] is False
    p = run_cli("--json", "domain-scaffold", "links", "--root", str(root))
    e = p.envelope(); _validate("nf-domain-scaffold-links.schema.json", e["result"]); assert e["result"]["current_count"] == 1
    p = run_cli("--json", "domain-scaffold", "verify", "--root", str(root))
    e = p.envelope(); _validate("nf-domain-scaffold-verify.schema.json", e["result"]); assert e["result"]["state"] == "current"
    p = run_cli("--json", "domain-scaffold", "unlink", "cli-pkg", "--root", str(root))
    e = p.envelope(); _validate("nf-domain-scaffold-unlink.schema.json", e["result"]); assert e["result"]["remaining"] == 0

    pe = run_cli("--json", "domain-scaffold", "validate", str(tmp_path / "not-here"))
    assert pe.returncode == 3
    ee = pe.envelope()
    assert ee["error"]["code"] == "NF-DSC-002" and ee["result"] is None
    pe2 = run_cli("--json", "domain-scaffold", "new", "Bad Name", "--out", str(tmp_path / "x"))
    assert pe2.returncode == 2, pe2.stderr
    ee2 = pe2.envelope()
    assert ee2["error"]["code"] == "NF-DSC-001" and not (tmp_path / "x").exists()
    pe3 = run_cli("--json", "domain-scaffold", "new", "release-ops", "--template", "nf-domain-basic@1.0.0", "--out", str(out))
    assert pe3.returncode == 3 and pe3.envelope()["error"]["code"] == "NF-DSC-005"

    h = run_cli("domain-scaffold", "templates")
    assert h.returncode == 0 and "nf-domain-basic" in h.stdout and "1.2.0" in h.stdout and "Traceback" not in h.stderr
    h = run_cli("domain-scaffold", "validate", str(out))
    assert h.returncode == 0 and "state=current" in h.stdout and "package_digest=" in h.stdout
    h = run_cli("domain-scaffold", "test", str(out))
    assert h.returncode == 0 and "passed=1/1" in h.stdout and "PASS tests/test_contract.py" in h.stdout
    h = run_cli("domain-scaffold", "links", "--root", str(root))
    assert h.returncode == 0 and "count=0" in h.stdout
    h = run_cli("domain-scaffold", "validate", str(tmp_path / "not-here"))
    assert h.returncode == 3 and "NF-DSC-002" in h.stderr and "Traceback" not in h.stderr

    hp = run_cli("domain-scaffold", "--help")
    assert hp.returncode == 0
    for sub in SUBCOMMANDS:
        assert sub in hp.stdout, sub
    top = run_cli("--help")
    assert top.returncode == 0 and all(k in top.stdout for k in ("domain-scaffold", "data-source", "style-pack", "schema-gen"))
    nh = run_cli("domain-scaffold", "new", "--help")
    assert nh.returncode == 0 and "--template" in nh.stdout and "--out" in nh.stdout
    assert run_cli("domain-scaffold", "no-such-subcommand").returncode == 2
    assert run_cli("domain-scaffold", "new", "foo").returncode == 2
    ih = _run_inproc(["domain-scaffold", "new", "foo"])
    assert ih.returncode == 2 and "NF-E-003" in ih.stderr and "required" in ih.stderr

    assert dict(os.environ) == env_before, "CLI 子进程/进程内命令不得修改父进程环境"
    assert {str(p): sorted(x.name for x in p.iterdir()) for p in site_dirs} == site_before, "不得写 site-packages"
    assert sorted(_snap(out)) == ["README.md", "examples/sample.json", "manifest.json", "schema/domain.schema.json", "tests/test_contract.py"]


# ---------------------------------------------------------------- T14
def test_t14_performance_regression_hygiene_scope(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    t0 = time.perf_counter()
    pkg = _new_at(tmp_path / "perf-pkg", "release-ops", "1.0.0")
    t_new = time.perf_counter() - t0
    t0 = time.perf_counter()
    v = dsc.validate_package(pkg)
    t_val = time.perf_counter() - t0
    t0 = time.perf_counter()
    t = dsc.test_package(pkg)
    t_test = time.perf_counter() - t0
    t0 = time.perf_counter()
    dry = dsc.upgrade_package(pkg, "1.2.0", dry_run=True)
    t_dry = time.perf_counter() - t0
    t0 = time.perf_counter()
    up = dsc.upgrade_package(pkg, "1.2.0", confirm=True)
    t_up = time.perf_counter() - t0
    root = tmp_path / "perf-root"
    t0 = time.perf_counter()
    dsc.dev_link(pkg, root)
    lk = dsc.list_links(root)
    vf = dsc.verify_links(root)
    t_link = time.perf_counter() - t0
    v2 = dsc.validate_package(pkg)
    assert v["state"] == "current" and t["passed"] is True and dry["applied"] is False and up["applied"] is True
    assert v2["state"] == "current" and lk["current_count"] == 1 and vf["state"] == "current"
    perf_results.append(perf_gate.check_samples("v7_85_e2e.t_new.max", budget_ms=3000.0, metric="max", samples_ms=[(t_new) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_85_e2e.t_val.max", budget_ms=1500.0, metric="max", samples_ms=[(t_val) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_85_e2e.t_test.max", budget_ms=10000.0, metric="max", samples_ms=[(t_test) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_85_e2e.t_dry.max", budget_ms=1500.0, metric="max", samples_ms=[(t_dry) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_85_e2e.t_up.max", budget_ms=2500.0, metric="max", samples_ms=[(t_up) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_85_e2e.t_link.max", budget_ms=1500.0, metric="max", samples_ms=[(t_link) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    for _ in range(5):
        dsc.validate_package(pkg)
    avg = (time.perf_counter() - t0) / 5.0
    perf_results.append(perf_gate.check_samples("v7_85_e2e.avg.max", budget_ms=500.0, metric="max", samples_ms=[(avg) * 1000.0], environment=_perf_env))

    ds = run_cli("--json", "data-source", "list", "--root", str(tmp_path / "ds-root"))
    assert ds.returncode == 0, ds.stderr
    assert ds.envelope()["result"]["schema"] == "nf-data-source-list/1"
    sp = run_cli("--json", "style-pack", "list", "--root", str(tmp_path / "sp-root"))
    assert sp.returncode == 0, sp.stderr
    assert sp.envelope()["result"]["schema"] == "nf-style-pack-list/1"
    sg = run_cli("schema-gen", "--help")
    assert sg.returncode == 0 and "validate" in sg.stdout
    top = run_cli("--help")
    assert top.returncode == 0 and all(k in top.stdout for k in ("domain-scaffold", "data-source", "style-pack", "schema-gen", "recipe-pack"))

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
    assert not (REPO / "undefined").exists()
    for root_dir in (FX, SCHEMA_ROOT, CLI_DIR / "nf_app"):
        assert not list(root_dir.rglob("*.nf-tmp")), root_dir
        assert not list(root_dir.rglob("*.tmp")), root_dir
    fixture_files = {p.relative_to(FX).as_posix() for p in FX.rglob("*") if p.is_file()}
    expected = {"examples.json"} | {"templates/nf-domain-basic/%s/template.json" % v for v in ("1.0.0", "1.1.0", "1.2.0")}
    for v, extra in (("1.0.0", []), ("1.1.0", []), ("1.2.0", ["docs/fields.md"])):
        for rel in ["README.md", "schema/domain.schema.json", "examples/sample.json", "tests/test_contract.py"] + extra:
            expected.add("templates/nf-domain-basic/%s/files/%s" % (v, rel))
    assert fixture_files == expected, sorted(fixture_files ^ expected)
    assert MODULE.is_file() and CMD_MODULE.is_file() and TEST_FILE.is_file()
    perf_gate.enforce(perf_results)
