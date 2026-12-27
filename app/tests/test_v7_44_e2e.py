"""V7-44 只验不建（verify-only）e2e（14 道）。

S1 closed schema / fixtures / examples 摘要按最终 LF 磁盘字节 / errors / help / docs §106 / plan §10；
S2 现物完整→全部 ok、overall valid、exit0、逐项 sha256+bytes 与外部 hashlib 对账、root 推断；
S3 缺→missing、改→mismatch（同大小 sha 改 / 大小也改）、scope 内多出→unexpected、scope 外/exclude 忽略；
S4 多问题全部列出、路径越界/绝对/../→invalid 拒绝、符号链接拒绝、scope/exclude 非法 fail-closed；
S5 零写（树快照含 bytes/mtime 不变）、不构建不执行不创建缺失件、manifest tamper/digest/id/坏 JSON/schema/重复路径；
CLI human 与 --json parity（invalid 的 human 也逐项可读）、show/list、empty manifest/optional/缺 root/坏参数、性能/纯 Python/回归/LF hygiene；MCP/Studio 如实未做。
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

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import verify_only as vo  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "verify_only"
ROOT_FX = FX / "root"
SCHEMA_ROOT = SCHEMA_DIR / "verify_only"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-44_VERIFY_ONLY_TOP_BENCHMARK.md"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
MID = EX["manifest"]["id"]
MREL = EX["manifest"]["path"]
SCHEMA_FOR = {
    "manifest": "nf-verify-only-manifest.schema.json",
    "result": "nf-verify-only-result.schema.json",
    "show": "nf-verify-only-show.schema.json",
    "list": "nf-verify-only-list.schema.json",
}
ALL_CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}
ZERO_COUNTS = {"files": 0, "ok": 0, "missing": 0, "mismatch": 0, "unexpected": 0, "invalid": 0}


# --------------------------------------------------------------------------- helpers
def _v(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        schema = json.loads((SCHEMA_ROOT / SCHEMA_FOR[name]).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _validate(name: str, obj) -> None:
    errs = sorted(_v(name).iter_errors(obj), key=lambda e: list(e.absolute_path))
    assert not errs, (name, [str(e.message) for e in errs][:5])


def _load(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj) + b"\n")
    return path


def _root(tmp_path: Path, sub: str = "root") -> Path:
    root = tmp_path / sub
    shutil.copytree(ROOT_FX, root)
    return root


def _mpath(root: Path) -> Path:
    return root / MREL


def _m(root: Path) -> dict:
    return _load(_mpath(root))


def _run(*args: str):
    r = run_cli("--json", *args)
    return r, r.json()


def _code(env: dict) -> str:
    return ((env.get("error") or {}).get("code")) or ""


def _verify(root: Path, manifest=None, *extra: str):
    return _run("verify-only", "verify", str(manifest or _mpath(root)), "--root", str(root), *extra)


def _item(res: dict, path: str) -> dict:
    rows = [it for it in res["items"] if it["path"] == path]
    assert len(rows) == 1, (path, [it["path"] for it in res["items"]])
    return rows[0]


def _snap(root: Path) -> dict:
    out = {}
    if root.is_dir():
        for p in sorted(root.rglob("*")):
            if p.is_file() and not p.is_symlink():
                out[p.relative_to(root).as_posix()] = (p.read_bytes(), p.stat().st_mtime_ns)
    return out


def _dirs(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_dir()) if root.is_dir() else []


def _word_in(lines: list[str], word: str) -> bool:
    return any(word in ln for ln in lines)


# --------------------------------------------------------------------------- T01
def test_t01_schemas_fixtures_examples_errors_help_docs_and_pure_python():
    names = sorted(p.name for p in SCHEMA_ROOT.glob("*.json"))
    assert names == sorted(SCHEMA_FOR.values()) and len(names) == 4
    for name in names:
        schema = _load(SCHEMA_ROOT / name)
        Draft202012Validator.check_schema(schema)
        assert schema["additionalProperties"] is False and schema["type"] == "object"
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    ms = _load(SCHEMA_ROOT / SCHEMA_FOR["manifest"])
    assert set(ms["required"]) == {"schema", "id", "files", "manifest_digest"}
    assert ms["properties"]["files"]["items"]["additionalProperties"] is False
    assert "role" in ms["properties"]["files"]["items"]["properties"]
    assert "required" in ms["properties"]["files"]["items"]["properties"]
    assert "scope" in ms["properties"] and "exclude" in ms["properties"]
    rs = _load(SCHEMA_ROOT / SCHEMA_FOR["result"])
    assert rs["additionalProperties"] is False
    assert {"schema", "manifest", "root", "scope", "exclude", "items", "issues", "counts", "overall", "verify_digest"} <= set(rs["required"])
    assert rs["$defs"]["item"]["additionalProperties"] is False
    assert rs["$defs"]["item"]["properties"]["status"]["enum"] == ["ok", "missing", "mismatch", "unexpected", "invalid"]
    # fixture manifest / examples 摘要按最终 LF 磁盘字节复算
    mraw = (ROOT_FX / MREL).read_bytes()
    assert b"\r" not in mraw and not mraw.startswith(b"\xef\xbb\xbf") and mraw.endswith(b"\n")
    m = json.loads(mraw)
    _validate("manifest", m)
    assert m["id"] == MID == EX["manifest"]["id"]
    assert m["manifest_digest"] == EX["manifest"]["digest"] == digest({k: v for k, v in m.items() if k != "manifest_digest"})
    assert m["id"] == "vfy_" + digest({k: v for k, v in m.items() if k not in ("id", "manifest_digest")})[:16]
    assert len(mraw) == EX["manifest"]["bytes"] and sha256_hex(mraw) == EX["manifest"]["sha256"]
    assert m["scope"] == EX["scope"] == "bundle" and m["exclude"] == EX["exclude"] == ["bundle/.cache"]
    assert m["tool"] == {"name": "nf-verify-only", "version": "1"}
    assert len(m["files"]) == 3
    for ent, ex in zip(m["files"], EX["files"]):
        assert ent == ex
        data = (ROOT_FX / ent["path"]).read_bytes()
        assert ent["bytes"] == len(data) and ent["sha256"] == hashlib.sha256(data).hexdigest()
    for ignored in EX["ignored"]:
        assert (ROOT_FX / ignored).is_file()
    for p in sorted(FX.rglob("*")):
        if p.is_file() and p.suffix.lower() in (".json", ".md", ".txt", ".tmp"):
            data = p.read_bytes()
            assert data and not data.startswith(b"\xef\xbb\xbf") and b"\r\n" not in data, p
            data.decode("utf-8")
    # error codes
    for code, exit_n in (("NF-VFY-001", 1), ("NF-VFY-002", 2), ("NF-VFY-003", 3), ("NF-VFY-004", 1)):
        assert code in ALL_CODES and ALL_CODES[code]["exit"] == exit_n, code
    # help / docs / plan
    h = run_cli("verify-only", "--help")
    assert h.returncode == 0 and all(w in h.stdout for w in ("verify", "show", "list", "verify-only"))
    for sub in ("verify", "show", "list"):
        hs = run_cli("verify-only", sub, "--help")
        assert hs.returncode == 0 and "--root" in hs.stdout, (sub, hs.stderr)
    assert "verify-only" in run_cli("--help").stdout
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert doc.count("## 106.") == 1 and "nf verify-only" in doc and "NF-VFY-004" in doc and "MCP/Studio 如实未做" in doc
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "test_v7_44_e2e" in plan and "task-112" in plan
    # pure Python, no write/exec APIs in module
    src = (REPO / "app" / "cli" / "nf_app" / "verify_only.py").read_text(encoding="utf-8")
    for bad in ("subprocess", "requests", "urllib", "socket", "httpx", "tempfile", "zipfile", "tarfile", "shutil",
                "os.replace", "write_bytes", "write_text", "mkdir", "unlink", "\"wb\"", "\"w\"", "os.system", "eval("):
        assert bad not in src, bad
    assert "hashlib" in src and "os.walk" in src and "jsonschema" in src and "loads_strict" in src
    cmdsrc = (REPO / "app" / "cli" / "nf_app" / "commands" / "verify_only_cmd.py").read_text(encoding="utf-8")
    for bad in ("subprocess", "requests", "urllib", "socket", "httpx", "tempfile"):
        assert ("import " + bad) not in cmdsrc and ("from " + bad) not in cmdsrc, bad


# --------------------------------------------------------------------------- T02
def test_t02_intact_tree_all_ok_valid_exit0_and_digests(tmp_path):
    root = _root(tmp_path)
    before = _snap(root)
    r, env = _verify(root)
    assert r.returncode == 0 and env["ok"] is True and env["error"] is None
    res = env["result"]
    _validate("result", res)
    assert res["schema"] == "nf-verify-only-result/1" and res["overall"] == "valid"
    assert res["root"] == str(root.resolve())
    assert res["manifest"]["id"] == MID and res["manifest"]["digest"] == EX["manifest"]["digest"]
    assert res["manifest"]["computed_digest"] == EX["manifest"]["digest"] and res["manifest"]["path"] == MREL
    assert res["scope"] == "bundle" and res["exclude"] == ["bundle/.cache"] and res["issues"] == []
    assert res["counts"] == EX["expected"]["counts"]
    assert [it["path"] for it in res["items"]] == [e["path"] for e in EX["files"]]
    for it, e in zip(res["items"], EX["files"]):
        data = (root / e["path"]).read_bytes()
        assert it["status"] == "ok" and it["role"] == e["role"] and it["required"] is True
        assert it["expected"] == it["actual"] == {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
        assert it["reason_code"] is None and it["reason"] is None
    assert res["verify_digest"] == digest({k: v for k, v in res.items() if k != "verify_digest"})
    assert vo.verify(str(_mpath(root)), root) == res
    # id lookup and inferred root (no --root)
    ri, envi = _run("verify-only", "verify", MID, "--root", str(root))
    assert ri.returncode == 0 and envi["result"]["verify_digest"] == res["verify_digest"]
    rinf, envinf = _run("verify-only", "verify", str(_mpath(root)))
    assert rinf.returncode == 0 and envinf["result"]["root"] == str(root.resolve())
    assert _snap(root) == before


# --------------------------------------------------------------------------- T03
def test_t03_read_only_zero_write_tree_snapshot_and_no_residue(tmp_path):
    root = _root(tmp_path)
    before, dirs_before = _snap(root), _dirs(root)
    mraw = _mpath(root).read_bytes()
    for args in (("verify-only", "verify", str(_mpath(root)), "--root", str(root)),
                 ("verify-only", "show", str(_mpath(root)), "--root", str(root)),
                 ("verify-only", "list", "--root", str(root))):
        rr = run_cli(*args)
        assert rr.returncode == 0, (args, rr.stderr)
    vo.verify(str(_mpath(root)), root)
    vo.show(str(_mpath(root)), root)
    vo.list_manifests(root)
    assert _snap(root) == before and _dirs(root) == dirs_before
    assert _mpath(root).read_bytes() == mraw
    paths = [p.relative_to(root).as_posix() for p in root.rglob("*")]
    assert not [n for n in paths if (".tmp" in n and n != "bundle/.cache/keep.tmp") or n.endswith("undefined") or n in ("__pycache__", "temp")]
    assert not [n for n in paths if n.startswith("undefined") or "/temp/" in n or n.startswith("temp/")]
    # missing case also zero-write and does not create the missing file/dir
    guide = root / "bundle/notes/guide.md"
    guide.unlink()
    snap = _snap(root)
    r, env = _verify(root)
    assert r.returncode == 1 and env["result"]["overall"] == "invalid"
    assert _snap(root) == snap and not guide.exists()
    assert _dirs(root) == dirs_before


# --------------------------------------------------------------------------- T04
def test_t04_missing_listed_readable_and_restore(tmp_path):
    root = _root(tmp_path)
    guide = root / "bundle/notes/guide.md"
    orig = guide.read_bytes()
    guide.unlink()
    r, env = _verify(root)
    assert r.returncode == 1 and env["ok"] is False and _code(env) == "NF-VFY-004"
    res = env["result"]
    _validate("result", res)
    assert res["overall"] == "invalid" and res["issues"] == []
    it = _item(res, "bundle/notes/guide.md")
    assert it["status"] == "missing" and it["actual"] is None and it["required"] is True
    assert it["expected"] == {"sha256": EX["files"][1]["sha256"], "bytes": EX["files"][1]["bytes"]}
    assert it["reason_code"] == "missing" and "缺失" in it["reason"]
    assert _item(res, "bundle/README.md")["status"] == "ok"
    assert res["counts"] == {"files": 3, "ok": 2, "missing": 1, "mismatch": 0, "unexpected": 0, "invalid": 0}
    assert res["verify_digest"] == digest({k: v for k, v in res.items() if k != "verify_digest"})
    h = run_cli("verify-only", "verify", str(_mpath(root)), "--root", str(root))
    assert h.returncode == 1 and h.stderr == ""
    assert "overall=invalid" in h.stdout and "[missing] bundle/notes/guide.md" in h.stdout
    assert "expected bytes=182" in h.stdout and EX["files"][1]["sha256"] in h.stdout and "缺失" in h.stdout
    guide.write_bytes(orig)
    r2, env2 = _verify(root)
    assert r2.returncode == 0 and env2["result"]["overall"] == "valid" and env2["result"]["issues"] == []


# --------------------------------------------------------------------------- T05
def test_t05_mismatch_same_size_digest_and_size_change(tmp_path):
    root = _root(tmp_path)
    readme = root / "bundle/README.md"
    orig = readme.read_bytes()
    changed = bytearray(orig)
    changed[0] = ord("X") if changed[0] != ord("X") else ord("Y")
    readme.write_bytes(bytes(changed))
    r, env = _verify(root)
    assert r.returncode == 1 and _code(env) == "NF-VFY-004"
    res = env["result"]
    _validate("result", res)
    it = _item(res, "bundle/README.md")
    assert it["status"] == "mismatch" and it["reason_code"] == "sha256_mismatch"
    assert it["expected"]["bytes"] == it["actual"]["bytes"] == len(orig)
    assert it["actual"]["sha256"] == hashlib.sha256(bytes(changed)).hexdigest() != it["expected"]["sha256"]
    assert it["expected"] == {"sha256": EX["files"][0]["sha256"], "bytes": EX["files"][0]["bytes"]}
    assert res["counts"] == {"files": 3, "ok": 2, "missing": 0, "mismatch": 1, "unexpected": 0, "invalid": 0}
    assert res["overall"] == "invalid" and res["issues"] == []
    # append -> both bytes and sha256 differ
    guide = root / "bundle/notes/guide.md"
    g0 = guide.read_bytes()
    g1 = g0 + b"extra line\n"
    guide.write_bytes(g1)
    r, env = _verify(root)
    res = env["result"]
    itg = _item(res, "bundle/notes/guide.md")
    assert itg["status"] == "mismatch" and itg["reason_code"] == "sha256_and_bytes_mismatch"
    assert itg["actual"] == {"sha256": hashlib.sha256(g1).hexdigest(), "bytes": len(g1)}
    assert itg["expected"] == {"sha256": EX["files"][1]["sha256"], "bytes": EX["files"][1]["bytes"]}
    assert itg["actual"]["bytes"] != itg["expected"]["bytes"] and itg["actual"]["sha256"] != itg["expected"]["sha256"]
    assert res["counts"]["mismatch"] == 2
    # restore files, then re-sign manifest with wrong declared bytes but correct sha -> bytes_mismatch only
    readme.write_bytes(orig)
    guide.write_bytes(g0)
    m = _m(root)
    m["files"][0]["bytes"] = m["files"][0]["bytes"] + 1
    _write_json(_mpath(root), vo.seal_manifest(m))
    r, env = _verify(root)
    assert r.returncode == 1 and env["result"]["overall"] == "invalid"
    it3 = _item(env["result"], "bundle/README.md")
    assert it3["status"] == "mismatch" and it3["reason_code"] == "bytes_mismatch"
    assert it3["actual"]["sha256"] == it3["expected"]["sha256"]
    assert it3["actual"]["bytes"] == len(orig) != it3["expected"]["bytes"]
    assert env["result"]["issues"] == []


# --------------------------------------------------------------------------- T06
def test_t06_unexpected_in_scope_and_scope_exclude_ignored(tmp_path):
    root = _root(tmp_path)
    # outside scope and excluded are ignored
    (root / "outside/new.txt").write_bytes(b"outside\n")
    (root / "bundle/.cache/new.tmp").write_bytes(b"cache\n")
    r, env = _verify(root)
    assert r.returncode == 0 and env["result"]["overall"] == "valid"
    assert [it["status"] for it in env["result"]["items"]] == ["ok", "ok", "ok"]
    assert all("new.txt" not in it["path"] and "new.tmp" not in it["path"] for it in env["result"]["items"])
    # add unexpected file inside scope
    extra = root / "bundle/extra/added.md"
    extra.parent.mkdir()
    extra.write_bytes(b"extra\n")
    r, env = _verify(root)
    assert r.returncode == 1 and _code(env) == "NF-VFY-004"
    res = env["result"]
    _validate("result", res)
    it = _item(res, "bundle/extra/added.md")
    assert it["status"] == "unexpected" and it["expected"] is None and it["required"] is False and it["role"] is None
    assert it["actual"] == {"sha256": sha256_hex(b"extra\n"), "bytes": 6}
    assert it["reason_code"] == "unexpected_file" and "额外" in it["reason"]
    assert res["counts"] == {"files": 3, "ok": 3, "missing": 0, "mismatch": 0, "unexpected": 1, "invalid": 0}
    assert res["overall"] == "invalid" and res["issues"] == []
    assert [it["path"] for it in res["items"][:3]] == [e["path"] for e in EX["files"]]
    # top-level in-scope extra also listed, sorted after manifest items
    top = root / "bundle/top.txt"
    top.write_bytes(b"top\n")
    r2, env2 = _verify(root)
    extras = [it for it in env2["result"]["items"] if it["status"] == "unexpected"]
    assert [it["path"] for it in extras] == ["bundle/extra/added.md", "bundle/top.txt"]
    assert env2["result"]["counts"]["unexpected"] == 2
    extra.unlink()
    top.unlink()
    r3, env3 = _verify(root)
    assert r3.returncode == 0 and env3["result"]["overall"] == "valid" and len(env3["result"]["items"]) == 3


# --------------------------------------------------------------------------- T07
def test_t07_multiple_issues_all_listed_and_recover(tmp_path):
    root = _root(tmp_path)
    guide = root / "bundle/notes/guide.md"
    readme = root / "bundle/README.md"
    g0, orig = guide.read_bytes(), readme.read_bytes()
    guide.unlink()
    changed = bytearray(orig)
    changed[-1] = changed[-1] ^ 0x20
    readme.write_bytes(bytes(changed))
    (root / "bundle/zz_extra.txt").write_bytes(b"zz\n")
    r, env = _verify(root)
    assert r.returncode == 1 and _code(env) == "NF-VFY-004"
    res = env["result"]
    _validate("result", res)
    assert [it["status"] for it in res["items"]] == ["mismatch", "missing", "ok", "unexpected"]
    assert [it["path"] for it in res["items"]] == ["bundle/README.md", "bundle/notes/guide.md",
                                                 "bundle/assets/logo.bin", "bundle/zz_extra.txt"]
    assert res["counts"] == {"files": 3, "ok": 1, "missing": 1, "mismatch": 1, "unexpected": 1, "invalid": 0}
    assert res["overall"] == "invalid" and res["issues"] == []
    h = run_cli("verify-only", "verify", str(_mpath(root)), "--root", str(root))
    assert h.returncode == 1
    for frag in ("[mismatch] bundle/README.md", "[missing] bundle/notes/guide.md", "[ok] bundle/assets/logo.bin",
                 "[unexpected] bundle/zz_extra.txt", "missing=1", "mismatch=1", "unexpected=1", "overall=invalid"):
        assert frag in h.stdout, frag
    # restore all
    guide.write_bytes(g0)
    readme.write_bytes(orig)
    (root / "bundle/zz_extra.txt").unlink()
    r2, env2 = _verify(root)
    assert r2.returncode == 0 and env2["result"]["overall"] == "valid" and env2["result"]["counts"]["ok"] == 3


# --------------------------------------------------------------------------- T08
def test_t08_no_build_no_execution_no_creation(tmp_path):
    root = tmp_path / "fresh_root"
    root.mkdir()
    manifest = {"schema": "nf-verify-only-manifest/1", "tool": {"name": "nf-verify-only", "version": "1"},
                "files": [{"path": "out/a.md", "sha256": "a" * 64, "bytes": 10},
                          {"path": "out/b.md", "sha256": "b" * 64, "bytes": 20}],
                "scope": "out"}
    mp = tmp_path / "m.json"
    _write_json(mp, vo.seal_manifest(manifest))
    before = _snap(root)
    r, env = _verify(root, mp)
    assert r.returncode == 1 and _code(env) == "NF-VFY-004"
    res = env["result"]
    _validate("result", res)
    assert res["counts"] == {"files": 2, "ok": 0, "missing": 2, "mismatch": 0, "unexpected": 0, "invalid": 0}
    assert [it["status"] for it in res["items"]] == ["missing", "missing"]
    assert not (root / "out").exists() and _snap(root) == before == {} and list(root.iterdir()) == []
    assert sorted(p.name for p in tmp_path.iterdir()) == ["fresh_root", "m.json"]
    # a manifest may list an executable script as an artifact: verify reads bytes only, never runs it
    root2 = tmp_path / "root2"
    (root2 / "out").mkdir(parents=True)
    marker = tmp_path / "PWNED"
    gen = root2 / "out" / "generate.py"
    gen.write_bytes(("open(" + repr(str(marker)) + ", 'w').write('x')\n").encode("utf-8"))
    m2 = vo.seal_manifest({"schema": "nf-verify-only-manifest/1",
                           "files": [{"path": "out/generate.py", "sha256": sha256_hex(gen.read_bytes()), "bytes": gen.stat().st_size}],
                           "scope": "out"})
    mp2 = tmp_path / "m2.json"
    _write_json(mp2, m2)
    snap2 = _snap(root2)
    r2, env2 = _verify(root2, mp2)
    assert r2.returncode == 0 and env2["result"]["overall"] == "valid"
    assert not marker.exists() and _snap(root2) == snap2
    # missing output next to intact source is NOT rebuilt from source
    root3 = _root(tmp_path, "r3")
    guide = root3 / "bundle/notes/guide.md"
    guide.unlink()
    snap3 = _snap(root3)
    r3, env3 = _verify(root3)
    assert r3.returncode == 1 and _item(env3["result"], "bundle/notes/guide.md")["status"] == "missing"
    assert not guide.exists() and _snap(root3) == snap3


# --------------------------------------------------------------------------- T09
def test_t09_unsafe_paths_scope_exclude_duplicates_symlink_fail_closed(tmp_path):
    root = _root(tmp_path)
    cases = [("../escape.txt", "dot_segment"), ("/abs.txt", "absolute_path"),
             ("C:/Windows/win.ini", "drive_path"), ("bundle\\README.md", "backslash"),
             ("bundle//README.md", "empty_segment"), ("./bundle/README.md", "dot_segment"),
             ("bundle/notes/../../README.md", "dot_segment"), ("outside/keep.txt", "outside_scope")]
    base = _m(root)
    for i, (rel, rc) in enumerate(cases):
        want_code = "outside_scope" if rc == "outside_scope" else "unsafe_path"
        t = copy.deepcopy(base)
        t["files"] = [{"path": rel, "sha256": "0" * 64, "bytes": 1}]
        mp = tmp_path / f"bad_{i}.json"
        _write_json(mp, vo.seal_manifest(t))
        r, env = _verify(root, mp)
        assert r.returncode == 3 and _code(env) == "NF-VFY-003", (rel, r.returncode, env.get("error"))
        res = env["result"]
        _validate("result", res)
        assert res["overall"] == "invalid"
        it = res["items"][0]
        assert it["status"] == "invalid" and it["reason_code"] == want_code, (rel, it)
        if want_code == "unsafe_path":
            assert rc in it["reason"], (rel, it["reason"])
        assert it["expected"] == {"sha256": "0" * 64, "bytes": 1} and it["actual"] is None
        assert it["reason"] and res["counts"]["invalid"] == 1 and res["counts"]["files"] == 1
    # unsafe scope / exclude / duplicate path (validly signed by the attacker; still invalid)
    t = copy.deepcopy(base)
    t["scope"] = "../outside"
    mp = tmp_path / "bad_scope.json"
    _write_json(mp, vo.seal_manifest(t))
    r, env = _verify(root, mp)
    assert r.returncode == 3 and _code(env) == "NF-VFY-003"
    assert any(i["code"] == "unsafe_scope" and i.get("path") == "/scope" for i in env["result"]["issues"])
    t = copy.deepcopy(base)
    t["exclude"] = ["../outside"]
    mp = tmp_path / "bad_exclude.json"
    _write_json(mp, vo.seal_manifest(t))
    r, env = _verify(root, mp)
    assert r.returncode == 3 and _code(env) == "NF-VFY-003"
    assert any(i["code"] == "unsafe_exclude" and i.get("path") == "/exclude/0" for i in env["result"]["issues"])
    t = copy.deepcopy(base)
    t["files"].append(copy.deepcopy(t["files"][0]))
    mp = tmp_path / "dup_path.json"
    _write_json(mp, vo.seal_manifest(t))
    r, env = _verify(root, mp)
    assert r.returncode == 3 and _code(env) == "NF-VFY-003"
    assert any(i["code"] == "duplicate_path" for i in env["result"]["issues"])
    # declared symlink is invalid and is never followed/hashed
    target = tmp_path / "outside_secret.txt"
    target.write_bytes(b"secret\n")
    link = root / "bundle/link.md"
    try:
        os.symlink(str(target), str(link))
    except (OSError, NotImplementedError):
        link = None
    if link is not None:
        t = copy.deepcopy(base)
        t["files"] = [{"path": "bundle/link.md", "sha256": sha256_hex(target.read_bytes()), "bytes": target.stat().st_size}]
        mp = tmp_path / "symlink.json"
        _write_json(mp, vo.seal_manifest(t))
        r, env = _verify(root, mp)
        assert r.returncode == 3 and _code(env) == "NF-VFY-003"
        it = env["result"]["items"][0]
        assert it["status"] == "invalid" and it["reason_code"] == "symlink_not_allowed" and it["actual"] is None
        link.unlink()


# --------------------------------------------------------------------------- T10
def test_t10_manifest_tamper_digest_id_bad_json_schema_closed(tmp_path):
    root = _root(tmp_path)
    mp = _mpath(root)
    orig = mp.read_bytes()
    m = json.loads(orig)
    # mutate expected sha without re-signing -> digest mismatch + honest item report
    t = copy.deepcopy(m)
    t["files"][0]["sha256"] = "0" * 64
    _write_json(mp, t)
    r, env = _verify(root)
    assert r.returncode == 3 and _code(env) == "NF-VFY-003"
    res = env["result"]
    _validate("result", res)
    assert res["overall"] == "invalid" and res["manifest"]["digest"] == m["manifest_digest"]
    assert res["manifest"]["computed_digest"] == digest({k: v for k, v in t.items() if k != "manifest_digest"}) != m["manifest_digest"]
    assert any(i["code"] == "manifest_digest_mismatch" and i.get("path") == "/manifest_digest" for i in res["issues"])
    assert _item(res, "bundle/README.md")["status"] == "mismatch"
    # stale id with recomputed digest -> id mismatch
    t2 = copy.deepcopy(m)
    t2["id"] = "vfy_" + "0" * 16
    t2["manifest_digest"] = digest({k: v for k, v in t2.items() if k != "manifest_digest"})
    _write_json(mp, t2)
    r, env = _verify(root)
    assert r.returncode == 3 and _code(env) == "NF-VFY-003"
    assert any(i["code"] == "manifest_id_mismatch" and i.get("path") == "/id" for i in env["result"]["issues"])
    # bad JSON -> unparseable, full invalid report with empty items
    mp.write_bytes(b"{oops")
    r, env = _verify(root)
    assert r.returncode == 3 and _code(env) == "NF-VFY-003"
    res = env["result"]
    _validate("result", res)
    assert res["items"] == [] and res["counts"] == ZERO_COUNTS and res["overall"] == "invalid"
    assert res["issues"][0]["code"] == "manifest_unparseable" and res["manifest"]["id"] is None
    # BOM / duplicate keys / float -> unparseable
    for bad in (b"\xef\xbb\xbf" + orig,
                b'{"schema":"nf-verify-only-manifest/1","schema":"nf-verify-only-manifest/1"}',
                orig.replace(b'"bytes":202', b'"bytes":202.0')):
        mp.write_bytes(bad)
        r, env = _verify(root)
        assert r.returncode == 3 and _code(env) == "NF-VFY-003", bad[:60]
        assert env["result"]["issues"][0]["code"] == "manifest_unparseable", env["result"]["issues"][:2]
    # extra field -> closed schema invalid (not re-signed)
    t3 = copy.deepcopy(m)
    t3["extra"] = 1
    _write_json(mp, t3)
    r, env = _verify(root)
    assert r.returncode == 3 and _code(env) == "NF-VFY-003"
    res = env["result"]
    _validate("result", res)
    assert any(i["code"] == "manifest_schema_invalid" and i.get("path") == "/extra" for i in res["issues"])
    assert res["items"] == [] and res["overall"] == "invalid"
    # wrong schema const -> schema invalid
    t4 = copy.deepcopy(m)
    t4["schema"] = "nf-verify-only-manifest/2"
    _write_json(mp, t4)
    r, env = _verify(root)
    assert r.returncode == 3 and any(i["code"] == "manifest_schema_invalid" for i in env["result"]["issues"])
    # restore original -> valid again
    mp.write_bytes(orig)
    r, env = _verify(root)
    assert r.returncode == 0 and env["result"]["overall"] == "valid" and env["result"]["issues"] == []
    # missing manifest / manifest is a directory -> NF-VFY-002 exit2
    r, env = _run("verify-only", "verify", str(tmp_path / "nope.json"), "--root", str(root))
    assert r.returncode == 2 and _code(env) == "NF-VFY-002"
    d = tmp_path / "adir"
    d.mkdir()
    r, env = _run("verify-only", "verify", str(d), "--root", str(root))
    assert r.returncode == 2 and _code(env) == "NF-VFY-002"


# --------------------------------------------------------------------------- T11
def test_t11_empty_manifest_optional_missing_root_and_bad_args(tmp_path):
    # empty manifest, existing empty scope -> valid
    root = tmp_path / "empty_scope"
    (root / "out").mkdir(parents=True)
    mp = tmp_path / "empty.json"
    _write_json(mp, vo.seal_manifest({"schema": "nf-verify-only-manifest/1", "files": [], "scope": "out"}))
    r, env = _verify(root, mp)
    assert r.returncode == 0 and env["result"]["overall"] == "valid"
    _validate("result", env["result"])
    assert env["result"]["items"] == [] and env["result"]["counts"] == ZERO_COUNTS
    assert env["result"]["scope"] == "out" and env["result"]["exclude"] == [] and env["result"]["issues"] == []
    # empty manifest + default scope "." + stray file -> unexpected
    root2 = tmp_path / "root2"
    root2.mkdir()
    (root2 / "stray.txt").write_bytes(b"stray\n")
    mp2 = tmp_path / "empty2.json"
    _write_json(mp2, vo.seal_manifest({"schema": "nf-verify-only-manifest/1", "files": []}))
    r, env = _verify(root2, mp2)
    assert r.returncode == 1 and _code(env) == "NF-VFY-004"
    res = env["result"]
    assert res["scope"] == "." and res["counts"]["unexpected"] == 1
    assert _item(res, "stray.txt")["status"] == "unexpected"
    # empty manifest + empty root + "." -> valid
    root3 = tmp_path / "root3"
    root3.mkdir()
    r, env = _verify(root3, mp2)
    assert r.returncode == 0 and env["result"]["overall"] == "valid" and env["result"]["items"] == []
    # optional missing: listed as missing but overall stays valid
    root4 = _root(tmp_path, "root4")
    mo = copy.deepcopy(_m(root4))
    mo["files"].append({"path": "bundle/optional.txt", "role": "optional", "sha256": "0" * 64, "bytes": 0, "required": False})
    mpo = tmp_path / "opt.json"
    _write_json(mpo, vo.seal_manifest(mo))
    r, env = _verify(root4, mpo)
    assert r.returncode == 0 and env["result"]["overall"] == "valid" and env["result"]["issues"] == []
    it = _item(env["result"], "bundle/optional.txt")
    assert it["status"] == "missing" and it["required"] is False
    assert env["result"]["counts"] == {"files": 4, "ok": 3, "missing": 1, "mismatch": 0, "unexpected": 0, "invalid": 0}
    # optional present but wrong -> mismatch invalid
    (root4 / "bundle/optional.txt").write_bytes(b"nope\n")
    r, env = _verify(root4, mpo)
    assert r.returncode == 1 and _item(env["result"], "bundle/optional.txt")["status"] == "mismatch"
    # missing root / root is a file -> NF-VFY-002 exit2 and no directory created
    missing = tmp_path / "no_such_root"
    r, env = _verify(missing, mp)
    assert r.returncode == 2 and _code(env) == "NF-VFY-002" and not missing.exists()
    f = tmp_path / "afile"
    f.write_bytes(b"x")
    r, env = _verify(f, mp)
    assert r.returncode == 2 and _code(env) == "NF-VFY-002"
    # empty manifest reference -> NF-VFY-001 exit1
    r, env = _run("verify-only", "verify", "", "--root", str(root4))
    assert r.returncode == 1 and _code(env) == "NF-VFY-001"
    # missing positional / unknown subcommand -> argparse usage error exit2
    r = run_cli("--json", "verify-only", "verify")
    assert r.returncode == 2 and r.json()["error"]["code"] == "NF-E-003"
    r = run_cli("--json", "verify-only", "nope")
    assert r.returncode == 2 and r.json()["error"]["code"] == "NF-E-003"


# --------------------------------------------------------------------------- T12
def test_t12_human_json_parity_show_list_and_invalid_human(tmp_path):
    root = _root(tmp_path)
    mp = _mpath(root)
    h = run_cli("verify-only", "verify", str(mp), "--root", str(root))
    assert h.returncode == 0 and h.stderr == ""
    r, env = _verify(root)
    res = env["result"]
    lines = h.stdout.splitlines()
    assert lines[0].startswith("verify-only verify ✓") and "overall=valid" in lines[0]
    assert "files=3" in lines[0] and "ok=3" in lines[0] and "missing=0" in lines[0]
    assert "scope=bundle" in h.stdout and "exclude=bundle/.cache" in h.stdout
    assert ("verify_digest=" + res["verify_digest"]) in h.stdout
    for it in res["items"]:
        assert _word_in(lines, "[ok] " + it["path"]), it["path"]
        assert _word_in(lines, "expected bytes=" + str(it["expected"]["bytes"]) + " sha256=" + it["expected"]["sha256"])
        assert _word_in(lines, "actual bytes=" + str(it["actual"]["bytes"]) + " sha256=" + it["actual"]["sha256"])
    # invalid human is per-item readable and parity with JSON
    (root / "bundle/notes/guide.md").unlink()
    (root / "bundle/extra.txt").write_bytes(b"x\n")
    hi = run_cli("verify-only", "verify", str(mp), "--root", str(root))
    assert hi.returncode == 1 and hi.stderr == ""
    ri, envi = _verify(root)
    resi = envi["result"]
    assert resi["overall"] == "invalid"
    for it in resi["items"]:
        assert _word_in(hi.stdout.splitlines(), "[" + it["status"] + "] " + it["path"]), it
        if it["actual"] is not None:
            assert _word_in(hi.stdout.splitlines(), it["actual"]["sha256"])
    head = hi.stdout.splitlines()[0]
    for st in ("missing", "mismatch", "unexpected", "invalid"):
        assert ("· " + st + "=") in head, st
    assert "missing=1" in head and "unexpected=1" in head and "ok=2" in head
    assert ("verify_digest=" + resi["verify_digest"]) in hi.stdout
    # restore
    (root / "bundle/notes/guide.md").write_bytes((ROOT_FX / "bundle/notes/guide.md").read_bytes())
    (root / "bundle/extra.txt").unlink()
    # show JSON + human
    rs, envs = _run("verify-only", "show", str(mp), "--root", str(root))
    assert rs.returncode == 0
    show = envs["result"]
    _validate("show", show)
    assert show["schema"] == "nf-verify-only-show/1" and show["manifest_path"] == MREL and show["overall"] == "valid"
    assert show["verify"] == _verify(root)[1]["result"]
    assert show["show_digest"] == digest({k: v for k, v in show.items() if k != "show_digest"})
    hs = run_cli("verify-only", "show", str(mp), "--root", str(root))
    assert hs.returncode == 0 and "verify-only show" in hs.stdout and MREL in hs.stdout
    assert ("verify_digest=" + show["verify"]["verify_digest"]) in hs.stdout and ("show_digest=" + show["show_digest"]) in hs.stdout
    # show tampered -> exit3 JSON carries result; human exit3 readable
    m = _m(root)
    good = mp.read_bytes()
    m["files"][0]["sha256"] = "0" * 64
    _write_json(mp, m)
    rst, envst = _run("verify-only", "show", str(mp), "--root", str(root))
    assert rst.returncode == 3 and _code(envst) == "NF-VFY-003" and envst["result"]["overall"] == "invalid"
    hst = run_cli("verify-only", "show", str(mp), "--root", str(root))
    assert hst.returncode == 3 and "overall=invalid" in hst.stdout and "manifest_digest_mismatch" in hst.stdout
    mp.write_bytes(good)
    # list: valid row + digests
    rl, envl = _run("verify-only", "list", "--root", str(root))
    assert rl.returncode == 0
    lst = envl["result"]
    _validate("list", lst)
    assert lst["counts"] == {"manifests": 1, "valid": 1, "invalid": 0}
    assert lst["list_digest"] == digest({k: v for k, v in lst.items() if k != "list_digest"})
    row = lst["manifests"][0]
    assert row["id"] == MID and row["valid"] is True and row["overall"] == "valid"
    assert row["manifest_path"] == MREL and row["counts"] == EX["expected"]["counts"]
    hl = run_cli("verify-only", "list", "--root", str(root))
    assert hl.returncode == 0 and MID in hl.stdout and "valid=1" in hl.stdout and ("list_digest=" + lst["list_digest"]) in hl.stdout
    # list with tampered manifest: marked INVALID, exit0, not silent
    bad = _m(root)
    bad["files"][0]["sha256"] = "0" * 64
    _write_json(mp, bad)
    rl2, envl2 = _run("verify-only", "list", "--root", str(root))
    assert rl2.returncode == 0 and envl2["result"]["counts"] == {"manifests": 1, "valid": 0, "invalid": 1}
    assert envl2["result"]["manifests"][0]["overall"] == "invalid" and envl2["result"]["manifests"][0]["valid"] is False
    # list on missing/empty root -> empty counts exit0, zero write
    empty = tmp_path / "none_list"
    rl3, envl3 = _run("verify-only", "list", "--root", str(empty))
    assert rl3.returncode == 0 and envl3["result"]["counts"] == {"manifests": 0, "valid": 0, "invalid": 0}
    assert envl3["result"]["manifests"] == [] and not empty.exists()
    assert envl3["result"]["list_digest"] == digest({k: v for k, v in envl3["result"].items() if k != "list_digest"})


# --------------------------------------------------------------------------- T13
def test_t13_cli_placements_determinism_perf_and_pure_python(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _root(tmp_path)
    mp = _mpath(root)
    r1, e1 = _run("verify-only", "--root", str(root), "verify", MID)
    assert r1.returncode == 0 and e1["result"]["overall"] == "valid"
    rr = run_cli("verify-only", "verify", str(mp), "--root", str(root), "--json")
    assert rr.returncode == 0 and rr.json()["result"]["verify_digest"] == e1["result"]["verify_digest"]
    rinf, ein = _run("verify-only", "verify", str(mp))
    assert rinf.returncode == 0 and ein["result"]["root"] == str(root.resolve())
    # determinism: same root repeated -> same; two roots -> same except root-dependent fields
    a = _root(tmp_path, "a")
    b = _root(tmp_path, "b")
    ra = vo.verify(str(_mpath(a)), a)
    ra2 = vo.verify(str(_mpath(a)), a)
    rb = vo.verify(str(_mpath(b)), b)
    assert ra == ra2 and ra["verify_digest"] == ra2["verify_digest"]
    assert ra["root"] != rb["root"] and ra["verify_digest"] != rb["verify_digest"]
    strip = lambda x: {k: v for k, v in x.items() if k not in ("root", "verify_digest")}
    assert strip(ra) == strip(rb)
    # performance thresholds (fixture small; generous for cold subprocess startup)
    t0 = time.perf_counter()
    vp, ve = _verify(a)
    t1 = time.perf_counter()
    assert vp.returncode == 0, t1 - t0
    perf_results.append(perf_gate.check_samples("v7_44_e2e.t1_minus_t0.max", budget_ms=10000.0, metric="max", samples_ms=[(t1 - t0) * 1000.0], environment=_perf_env))
    vo.verify(str(_mpath(a)), a)
    vo.show(str(_mpath(a)), a)
    vo.list_manifests(a)
    t2 = time.perf_counter()
    perf_results.append(perf_gate.check_samples("v7_44_e2e.t2_minus_t1.max", budget_ms=5000.0, metric="max", samples_ms=[(t2 - t1) * 1000.0], environment=_perf_env))
    # pure python module assertions
    src = (REPO / "app" / "cli" / "nf_app" / "verify_only.py").read_text(encoding="utf-8")
    for bad in ("subprocess", "requests", "urllib", "socket", "httpx", "tempfile", "zipfile", "tarfile"):
        assert bad not in src, bad
    assert "html" not in src.lower() and "javascript" not in src.lower()
    # --json envelope parity: ok/exit/result/error exact keys; invalid keeps full report
    env = e1
    assert set(env) == {"ok", "exit", "result", "error"} and env["exit"] == 0 and env["ok"] is True and env["error"] is None
    (a / "bundle/notes/guide.md").unlink()
    rej, enve = _verify(a)
    assert rej.returncode == 1 and set(enve) == {"ok", "exit", "result", "error"} and enve["ok"] is False
    assert enve["error"]["code"] == "NF-VFY-004" and enve["error"]["message"] and enve["error"]["fix"]
    assert enve["result"]["overall"] == "invalid" and enve["result"]["counts"]["missing"] == 1
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- T14
def test_t14_regression_hygiene_docs_plan_and_no_temp_leaks():
    for cmd, words in [("multiform-export", ["run", "show", "verify"]),
                       ("form-a11y", ["check", "show", "verify", "fix-preview", "fix-apply"]),
                       ("build-receipt", ["generate", "show", "list", "verify", "render"]),
                       ("multiform", ["build", "show", "verify"]),
                       ("delivery-spec", ["generate", "outputs", "verify"]),
                       ("run-replay", ["replay", "verify"]),
                       ("order", ["new", "show", "list", "check", "release", "verify-receipt"])]:
        r = run_cli(cmd, "--help")
        assert r.returncode == 0, (cmd, r.stderr)
        for word in words:
            assert word in r.stdout, (cmd, word)
    root_help = run_cli("--help")
    assert root_help.returncode == 0 and "verify-only" in root_help.stdout and "build-receipt" in root_help.stdout
    git = shutil.which("git")
    if git:
        paths = ["app/cli/nf_app/build_receipt.py", "app/cli/nf_app/commands/build_receipt_cmd.py",
                 "app/cli/nf_app/multiform_export.py", "app/cli/nf_app/canonical.py", "app/cli/nf_app/errors.py",
                 "app/cli/nf_app/paths.py", "app/tests/test_text_hygiene.py", "app/cli/nf_app/commands/order_cmd.py"]
        p = subprocess.run([git, "-C", str(REPO), "diff", "--name-only", "--", *paths],
                           capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0 and p.stdout.strip() == "", p.stdout
    files = [
        REPO / "app/cli/nf_app/verify_only.py",
        REPO / "app/cli/nf_app/commands/verify_only_cmd.py",
        REPO / "app/cli/nf_app/cli.py",
        REPO / "app/schema/error_codes.json",
        REPO / "app/docs/CLI.md",
        REPO / "app/tests/test_v7_44_e2e.py",
        PLAN_DOC,
    ]
    files += sorted(SCHEMA_ROOT.glob("*.json")) + sorted(p for p in FX.rglob("*") if p.is_file())
    for f in files:
        data = f.read_bytes()
        assert data, f
        assert not data.startswith(b"\xef\xbb\xbf"), f
        if f.suffix.lower() in (".py", ".json", ".md", ".txt", ".tmp", ".yaml", ".yml", ".toml", ".ini", ".cfg"):
            assert b"\r" not in data, f
            data.decode("utf-8")
        if f.suffix == ".json":
            json.loads(data.decode("utf-8"))
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 4
    fx_files = sorted(p.relative_to(ROOT_FX).as_posix() for p in ROOT_FX.rglob("*") if p.is_file())
    assert fx_files == ["bundle/.cache/keep.tmp", "bundle/README.md", "bundle/assets/logo.bin",
                        "bundle/notes/guide.md", "outside/keep.txt", MREL], fx_files
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert doc.count("## 106.") == 1 and "nf verify-only" in doc and "NF-VFY-003" in doc and "MCP/Studio 如实未做" in doc
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "test_v7_44_e2e" in plan and "task-112" in plan
    ec = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in ec["codes"]]
    assert len(codes) == len(set(codes))
    for code in ("NF-VFY-001", "NF-VFY-002", "NF-VFY-003", "NF-VFY-004", "NF-BRC-003", "NF-FAA-006", "NF-ORD-001"):
        assert code in codes, code
    for base in (REPO / "app" / "cli" / "nf_app", REPO / "app" / "tests", FX, SCHEMA_ROOT):
        bad = [p.name for p in base.iterdir() if ".tmp-" in p.name or p.name.startswith("undefined") or p.name == "temp"]
        assert not bad, (base, bad)
    for scope in (REPO, REPO / "app", REPO / "app" / "cli", REPO / "app" / "cli" / "nf_app",
                  REPO / "app" / "tests", REPO / "app" / "fixtures", REPO / "app" / "schema", FX, SCHEMA_ROOT):
        leaked = [p.name for p in scope.iterdir() if p.name.startswith("undefined")]
        assert not leaked, (scope, leaked)
    for p in sorted((REPO / "app" / "tests").glob("*v7_44*")):
        assert p.name == "test_v7_44_e2e.py"
    assert not list((REPO / "app" / "cli" / "nf_app").glob("undefined*"))
