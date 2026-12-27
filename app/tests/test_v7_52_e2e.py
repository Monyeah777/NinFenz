"""V7-52 导出校验清单（Export Checksum Manifest）e2e（14 道）。

S1 closed schema / fixtures / 错误码 / help / docs §114 / plan §10 / 纯 Python；
S2 真实导出目录 generate（canonical+LF 清单 + detached 摘要、真实 sha256/bytes、幂等）；
S3 intact verify / 改一字符 mismatch / 缺 missing / 多 unexpected / 多问题全列 / 只读零写；
S4 清单自校验：改字段不重算 manifest_digest→fail；重算 manifest_digest 但 detached 旧→fail；改 detached→fail；原样 pass；show；
S5 与 V7-43 receipt.outputs 互通（generate --from-receipt / verify --receipt）；CLI human/JSON/exit 码；性能；LF hygiene；V7-43/V7-44/V7-51 回归。MCP/Studio 如实未做。
"""
from __future__ import annotations

import ast
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import build_receipt as br  # noqa: E402
from nf_app import export_checksum as xc  # noqa: E402
from nf_app import preservation_archive as pa  # noqa: E402
from nf_app import verify_only as vo  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "export_checksum"
ROOT_FX = FX / "root"
SCHEMA_ROOT = SCHEMA_DIR / "export_checksum"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-52_EXPORT_CHECKSUM_MANIFEST_TOP_BENCHMARK.md"
EX = loads_strict((FX / "examples.json").read_bytes())
RECEIPT = REPO / EX["receipt"]
MANIFEST = xc.MANIFEST_NAME
DIGEST = xc.DIGEST_NAME
MODULE = CLI_DIR / "nf_app" / "export_checksum.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "export_checksum_cmd.py"
TEST_FILE = Path(__file__).resolve()
SCHEMA_FOR = {
    "manifest": "nf-export-checksum.schema.json",
    "digest": "nf-export-checksum-digest.schema.json",
    "verify": "nf-export-checksum-verify.schema.json",
    "generate": "nf-export-checksum-generate-result.schema.json",
    "show": "nf-export-checksum-show.schema.json",
    "list": "nf-export-checksum-list.schema.json",
}
VALIDATORS: dict[str, Draft202012Validator] = {}
FORBIDDEN_MODULES = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib"}


# --------------------------------------------------------------------------- helpers
def _v(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        VALIDATORS[name] = Draft202012Validator(loads_strict((SCHEMA_ROOT / SCHEMA_FOR[name]).read_bytes()))
    return VALIDATORS[name]


def _validate(name: str, obj) -> None:
    errs = sorted(_v(name).iter_errors(obj), key=lambda e: list(e.absolute_path))
    assert not errs, (name, [(list(e.absolute_path), e.message[:200]) for e in errs][:5])


def _load(path: Path) -> dict:
    return loads_strict(Path(path).read_bytes())


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _run(*args: str):
    r = run_cli(*args, "--json")
    return r, r.envelope()


def _work(tmp_path: Path, name: str) -> Path:
    d = tmp_path / name
    shutil.copytree(ROOT_FX, d)
    return d


def _fresh(tmp_path: Path, name: str) -> Path:
    d = _work(tmp_path, name)
    (d / MANIFEST).unlink()
    (d / DIGEST).unlink()
    return d


def _receipt_fresh(tmp_path: Path, name: str) -> Path:
    d = tmp_path / name
    shutil.copytree(ROOT_FX / "build-receipt", d / "build-receipt")
    return d


def _snap(root: Path) -> dict:
    out: dict = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        st = p.stat()
        if p.is_dir():
            out[rel] = ("dir", st.st_mtime_ns)
        else:
            out[rel] = ("file", p.read_bytes(), st.st_mtime_ns, st.st_size)
    return out


def _codes(doc: dict) -> list[str]:
    out = [i["code"] for i in doc.get("issues", [])]
    out += [i["code"] for it in doc.get("items", []) for i in it.get("issues", [])]
    return out


def _mcheck_codes(doc: dict) -> list[str]:
    return [i["code"] for i in doc.get("manifest_check", {}).get("issues", [])]


def _write_canonical(path: Path, doc) -> bytes:
    raw = canonical_bytes(doc) + bytes([10])
    path.write_bytes(raw)
    return raw


def _flip_one(raw: bytes) -> bytes:
    """等长改一字符（字节级）：翻转第一个非换行字节的一位，保证 bytes 不变而 sha256 改变。"""
    i = next(k for k, b in enumerate(raw) if b not in (10, 13))
    b = raw[i] ^ 1
    if b in (10, 13):
        b = raw[i] ^ 2
    out = raw[:i] + bytes([b]) + raw[i + 1:]
    assert len(out) == len(raw) and out != raw
    return out


def _closed(node, path: str = "#", cond: bool = False) -> None:
    if isinstance(node, dict):
        if not cond and (node.get("type") == "object" or "properties" in node):
            ap = node.get("additionalProperties")
            assert ap is False or isinstance(ap, dict), "open object at " + path
        for k, v in node.items():
            _closed(v, path + "/" + str(k), cond or k in {"$defs"})
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _closed(v, path + "/" + str(i), cond)


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_help_docs_plan_pure_python() -> None:
    assert len(xc.SCHEMA_FILES) == 6 and set(xc.SCHEMA_FILES) == set(SCHEMA_FOR.values())
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(SCHEMA_FOR.values())
    for name in SCHEMA_FOR.values():
        schema = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
        _closed(schema)
    assert EX["schema"] == "nf-export-checksum-examples/1" and EX["root"] == "root"
    # fixture 每个文件 sha256/bytes 按最终 LF 磁盘字节复算；全部 UTF-8 无 BOM + LF；集合与磁盘一致
    for rel, meta in EX["files_all"].items():
        p = ROOT_FX / rel
        assert p.is_file(), rel
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw, rel
        assert raw.endswith(bytes([10])), rel
        assert meta["bytes"] == len(raw) and meta["sha256"] == _sha(raw), rel
    assert sorted(p.relative_to(ROOT_FX).as_posix() for p in ROOT_FX.rglob("*") if p.is_file()) == sorted(EX["files_all"])
    mraw = (ROOT_FX / MANIFEST).read_bytes()
    m = _load(ROOT_FX / MANIFEST)
    _validate("manifest", m)
    assert m["schema"] == "nf-export-checksum/1" and m["id"] == EX["id"] and m["id"].startswith("xcs_")
    assert m["created_at"] == EX["at"] == "2026-12-19T16:00:00Z" and m["by"] == EX["by"] == "human:checksum-fixture"
    assert m["tool"] == "nf export-checksum"
    assert m["files"] == EX["files"] and [e["path"] for e in m["files"]] == ["build-receipt/artifacts/final.md", "build-receipt/artifacts/outline.md"]
    assert [e["role"] for e in m["files"]] == ["final", "outline"]
    assert m["exclude"] == [MANIFEST, DIGEST] and m["counts"] == {"files": 2, "bytes": 346}
    assert mraw == canonical_bytes(m) + bytes([10]) and mraw.endswith(bytes([10]))
    assert m["manifest_digest"] == EX["manifest_digest"] == xc._manifest_digest(m)
    assert m["id"] == xc._manifest_id(m)
    assert EX["manifest_sha256"] == _sha(mraw) == EX["detached"]["manifest_sha256"] and EX["manifest_bytes"] == len(mraw)
    dd = _load(ROOT_FX / DIGEST)
    _validate("digest", dd)
    assert dd == EX["detached"] and dd["schema"] == "nf-export-checksum-digest/1"
    assert dd["manifest"] == MANIFEST and dd["algorithm"] == "sha256" and dd["manifest_digest"] == m["manifest_digest"]
    assert dd["bytes"] == len(mraw) and dd["manifest_sha256"] == _sha(mraw)
    # error codes registered
    ec = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    assert ec["NF-XCS-001"]["exit"] == 1 and ec["NF-XCS-002"]["exit"] == 2 and ec["NF-XCS-003"]["exit"] == 3
    for code in ("NF-XCS-001", "NF-XCS-002", "NF-XCS-003"):
        assert code in Path(CLI_DIR / "nf_app" / "export_checksum.py").read_text(encoding="utf-8") or code in Path(CLI_DIR / "nf_app" / "commands" / "export_checksum_cmd.py").read_text(encoding="utf-8")
    # help for all subcommands
    h = run_cli("export-checksum", "--help")
    assert h.returncode == 0 and "generate" in h.stdout and "verify" in h.stdout and "show" in h.stdout and "MCP/Studio" in h.stdout
    for sub in ("generate", "verify", "show"):
        h = run_cli("export-checksum", sub, "--help")
        assert h.returncode == 0 and sub in h.stdout
    # docs §114 / plan §10
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    assert "## 114. `nf export-checksum` 子命令" in cli_text and "nf-export-checksum/1" in cli_text
    assert "MCP/Studio 如实未做" in cli_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10. 进度" in plan_text and "task-120" in plan_text and "nf-export-checksum/1" in plan_text
    # pure Python: no subprocess/tempfile/shutil/network imports in module + command
    for mod in (MODULE, CMD_MODULE):
        tree = ast.parse(mod.read_text(encoding="utf-8"))
        mods: set[str] = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods.update(a.name.split(".")[0] for a in n.names)
            elif isinstance(n, ast.ImportFrom) and n.module:
                mods.add(n.module.split(".")[0])
        assert not (mods & FORBIDDEN_MODULES), mod.name
    assert "export_checksum_cmd" in Path(CLI_DIR / "nf_app" / "cli.py").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- T02
def test_t02_generate_real_export_dir_manifest_digest_and_verify(tmp_path: Path) -> None:
    d = _fresh(tmp_path, "t02")
    res = xc.generate(d, at=EX["at"], by=EX["by"])
    _validate("generate", res)
    assert res["action"] == "created" and res["changed"] is True
    assert res["counts"] == {"files": 2, "bytes": 346} and res["id"].startswith("xcs_")
    # 目录模式不编造 role，故摘要/id 与带 role 的 receipt 互通 fixture 不同；同一性由 re-read 与 verify 校验
    assert res["id"] != EX["id"] and res["manifest_digest"] != EX["manifest_digest"]
    assert res["manifest_sha256"] == _sha((d / MANIFEST).read_bytes()) and res["manifest_bytes"] == len((d / MANIFEST).read_bytes())
    assert [e["path"] for e in res["files"]] == ["build-receipt/artifacts/final.md", "build-receipt/artifacts/outline.md"]
    for e in res["files"]:
        raw = (d / e["path"]).read_bytes()
        assert e["sha256"] == _sha(raw) and e["bytes"] == len(raw), e["path"]
        assert "role" not in e  # 目录模式不编造 role
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    assert sorted(p.name for p in d.iterdir()) == sorted(["build-receipt", MANIFEST, DIGEST])  # 无临时残留
    mraw = (d / MANIFEST).read_bytes()
    m = _load(d / MANIFEST)
    _validate("manifest", m)
    assert mraw == canonical_bytes(m) + bytes([10]) and mraw.endswith(bytes([10])) and b"\r" not in mraw
    assert m["files"] == EX["files"] or [e["path"] for e in m["files"]] == ["build-receipt/artifacts/final.md", "build-receipt/artifacts/outline.md"]
    assert m["manifest_digest"] == xc._manifest_digest(m) and m["id"] == xc._manifest_id(m)
    assert m["counts"] == {"files": 2, "bytes": 346} and m["exclude"] == [MANIFEST, DIGEST]
    dd = _load(d / DIGEST)
    _validate("digest", dd)
    assert dd["manifest_digest"] == m["manifest_digest"] and dd["manifest"] == MANIFEST and dd["algorithm"] == "sha256"
    assert dd["manifest_sha256"] == _sha(mraw) and dd["bytes"] == len(mraw)
    assert (d / DIGEST).read_bytes() == canonical_bytes(dd) + bytes([10])
    v = xc.verify(d)
    _validate("verify", v)
    assert v["mode"] == "manifest" and v["state"] == "valid" and v["valid"] is True
    assert v["counts"] == EX["expected"]["counts"] == {"files": 2, "ok": 2, "missing": 0, "mismatch": 0, "unexpected": 0, "issues": 0}
    assert [it["state"] for it in v["items"]] == ["ok", "ok"] and v["unexpected"] == [] and v["issues"] == []
    assert all(it["sha256_ok"] and it["bytes_ok"] for it in v["items"])
    assert v["manifest_check"]["valid"] is True and v["manifest_check"]["detached_valid"] is True
    assert v["verify_digest"] == digest({k: val for k, val in v.items() if k != "verify_digest"})
    assert "verify_digest=" + v["verify_digest"] in xc.render_verify(v)


# --------------------------------------------------------------------------- T03
def test_t03_generate_idempotent_update_nested_binary_and_empty(tmp_path: Path) -> None:
    d = _fresh(tmp_path, "t03a")
    r1 = xc.generate(d, at=EX["at"], by=EX["by"])
    m1, d1 = (d / MANIFEST).read_bytes(), (d / DIGEST).read_bytes()
    snap = _snap(d)
    r2 = xc.generate(d, at=EX["at"], by=EX["by"])
    _validate("generate", r2)
    assert r2["action"] == "unchanged" and r2["changed"] is False and r2["id"] == r1["id"]
    assert (r2["manifest_digest"], r2["result_digest"]) != (None, None)
    assert (d / MANIFEST).read_bytes() == m1 and (d / DIGEST).read_bytes() == d1 and _snap(d) == snap
    r3 = xc.generate(d, at="2026-12-19T16:01:00Z", by="human:checksum-two")
    _validate("generate", r3)
    assert r3["action"] == "updated" and r3["changed"] is True and r3["id"] != r1["id"]
    assert (d / MANIFEST).read_bytes() != m1
    assert xc.verify(d)["state"] == "valid"
    # 嵌套目录 + 二进制 + 空文件 + 同名清单在子目录里仍作为普通导出文件纳入
    d2 = _fresh(tmp_path, "t03b")
    (d2 / "notes" / "deep").mkdir(parents=True)
    (d2 / "notes" / "deep" / "a.txt").write_bytes("嵌套文本\n".encode("utf-8"))
    (d2 / "notes" / "b.bin").write_bytes(bytes([0, 1, 2, 255, 13, 10]))
    (d2 / "empty.dat").write_bytes(b"")
    (d2 / "notes" / MANIFEST).write_bytes(b"subdir manifest is just data\n")
    res = xc.generate(d2, at=EX["at"], by="human:nested")
    _validate("generate", res)
    paths = [e["path"] for e in res["files"]]
    assert paths == sorted(paths) and "empty.dat" in paths and "notes/deep/a.txt" in paths and "notes/" + MANIFEST in paths
    empty = next(e for e in res["files"] if e["path"] == "empty.dat")
    assert empty["bytes"] == 0 and empty["sha256"] == _sha(b"")
    assert res["counts"]["files"] == len(paths) == 6
    v = xc.verify(d2)
    _validate("verify", v)
    assert v["state"] == "valid" and v["counts"]["ok"] == 6 and v["unexpected"] == []


# --------------------------------------------------------------------------- T04
def test_t04_intact_verify_valid_readonly_and_original_fixture_passes(tmp_path: Path) -> None:
    # 原样 fixture 直接通过（未改清单/detached）
    v0 = xc.verify(ROOT_FX)
    _validate("verify", v0)
    assert v0["state"] == "valid" and v0["valid"] is True and v0["counts"] == EX["expected"]["counts"]
    d = _work(tmp_path, "t04")
    snap = _snap(d)
    v = xc.verify(d)
    _validate("verify", v)
    assert v["state"] == "valid" and v["valid"] is True and v["mode"] == "manifest"
    assert v["counts"] == {"files": 2, "ok": 2, "missing": 0, "mismatch": 0, "unexpected": 0, "issues": 0}
    assert [it["path"] for it in v["items"]] == ["build-receipt/artifacts/final.md", "build-receipt/artifacts/outline.md"]
    assert all(it["state"] == "ok" and it["sha256_ok"] and it["bytes_ok"] and it["issues"] == [] for it in v["items"])
    assert v["manifest_check"] == {"present": True, "valid": True, "detached_present": True, "detached_valid": True, "issues": []}
    assert _snap(d) == snap  # verify 只读零写（含 mtime/字节）
    assert v["human"].count("state=valid") == 1 and "unexpected=0" in v["human"]
    # show 也只读零写
    s = xc.show(d)
    _validate("show", s)
    assert s["state"] == "valid" and s["valid"] is True and _snap(d) == snap
    assert s["show_digest"] == digest({k: val for k, val in s.items() if k != "show_digest"})


# --------------------------------------------------------------------------- T05
def test_t05_one_char_change_mismatch_sha_and_bytes(tmp_path: Path) -> None:
    d = _work(tmp_path, "t05")
    p = d / "build-receipt/artifacts/final.md"
    raw = p.read_bytes()
    changed = _flip_one(raw)
    p.write_bytes(changed)
    v = xc.verify(d)
    _validate("verify", v)
    assert v["state"] == "invalid" and v["valid"] is False
    assert v["counts"] == {"files": 2, "ok": 1, "missing": 0, "mismatch": 1, "unexpected": 0, "issues": 1}
    it = next(i for i in v["items"] if i["path"] == "build-receipt/artifacts/final.md")
    assert it["state"] == "mismatch" and it["sha256_ok"] is False and it["bytes_ok"] is True
    assert it["expected_sha256"] == _sha(raw) and it["actual_sha256"] == _sha(changed)
    assert it["expected_bytes"] == len(raw) == it["actual_bytes"]
    assert [i["code"] for i in it["issues"]] == ["sha256_mismatch"] and it["issues"][0]["path"] == it["path"]
    assert _mcheck_codes(v) == [] and v["manifest_check"]["valid"] is True
    assert "sha256_mismatch" in xc.render_verify(v) and it["path"] in xc.render_verify(v)
    # 追加字符：sha256 与 bytes 都 mismatch，两个都列出
    p.write_bytes(raw + b"!")
    v2 = xc.verify(d)
    _validate("verify", v2)
    it2 = next(i for i in v2["items"] if i["path"] == "build-receipt/artifacts/final.md")
    assert it2["state"] == "mismatch" and it2["sha256_ok"] is False and it2["bytes_ok"] is False
    assert {i["code"] for i in it2["issues"]} == {"sha256_mismatch", "bytes_mismatch"}
    assert it2["actual_bytes"] == len(raw) + 1 and v2["counts"]["issues"] == 2
    assert v2["state"] == "invalid"


# --------------------------------------------------------------------------- T06
def test_t06_deleted_file_reports_missing_at_path(tmp_path: Path) -> None:
    d = _work(tmp_path, "t06")
    (d / "build-receipt/artifacts/outline.md").unlink()
    v = xc.verify(d)
    _validate("verify", v)
    assert v["state"] == "invalid" and v["valid"] is False
    assert v["counts"] == {"files": 2, "ok": 1, "missing": 1, "mismatch": 0, "unexpected": 0, "issues": 1}
    it = next(i for i in v["items"] if i["path"] == "build-receipt/artifacts/outline.md")
    assert it["state"] == "missing" and it["sha256_ok"] is False and it["bytes_ok"] is False
    assert "actual_sha256" not in it and "actual_bytes" not in it
    assert [i["code"] for i in it["issues"]] == ["missing"] and it["issues"][0]["path"] == it["path"]
    assert v["unexpected"] == [] and _mcheck_codes(v) == []
    assert "missing=1" in xc.render_verify(v)


# --------------------------------------------------------------------------- T07
def test_t07_unexpected_extra_files_detected_not_checksum_artifacts(tmp_path: Path) -> None:
    d = _work(tmp_path, "t07")
    (d / "build-receipt/artifacts/extra.txt").write_bytes(b"extra bytes\n")
    (d / "notes").mkdir()
    (d / "notes" / "extra.bin").write_bytes(bytes([9, 8, 7]))
    v = xc.verify(d)
    _validate("verify", v)
    assert v["state"] == "invalid" and v["counts"]["unexpected"] == 2 and v["counts"]["ok"] == 2
    assert [u["path"] for u in v["unexpected"]] == ["build-receipt/artifacts/extra.txt", "notes/extra.bin"]
    for u in v["unexpected"]:
        raw = (d / u["path"]).read_bytes()
        assert u["sha256"] == _sha(raw) and u["bytes"] == len(raw)
    assert [i["code"] for i in v["issues"]] == ["unexpected_file", "unexpected_file"]
    assert [i["path"] for i in v["issues"]] == ["build-receipt/artifacts/extra.txt", "notes/extra.bin"]
    assert v["counts"]["issues"] == 2 and _mcheck_codes(v) == []
    assert "unexpected_file" in xc.render_verify(v) and "notes/extra.bin" in xc.render_verify(v)


# --------------------------------------------------------------------------- T08
def test_t08_manifest_field_tamper_without_recompute_fails(tmp_path: Path) -> None:
    # 改 files[].sha256（不重算 manifest_digest/id）
    d = _work(tmp_path, "t08a")
    m = _load(d / MANIFEST)
    m["files"][0]["sha256"] = "0" * 64
    _write_canonical(d / MANIFEST, m)
    v = xc.verify(d)
    _validate("verify", v)
    assert v["state"] == "invalid" and v["valid"] is False
    codes = _mcheck_codes(v)
    assert "manifest_digest_mismatch" in codes and "manifest_id_mismatch" in codes
    assert "detached_manifest_sha256_mismatch" in codes
    assert "detached_manifest_digest_mismatch" not in codes  # detached.manifest_digest 与旧 manifest_digest 仍相等
    assert v["manifest_check"]["valid"] is False and v["manifest_check"]["detached_valid"] is False
    it = next(i for i in v["items"] if i["path"] == "build-receipt/artifacts/final.md")
    assert it["state"] == "mismatch" and "sha256_mismatch" in [i["code"] for i in it["issues"]]
    # 改普通字段 by（列表/计数不动）也不重算 → manifest_digest_mismatch
    d2 = _work(tmp_path, "t08b")
    m2 = _load(d2 / MANIFEST)
    m2["by"] = "eve"
    _write_canonical(d2 / MANIFEST, m2)
    v2 = xc.verify(d2)
    _validate("verify", v2)
    assert v2["state"] == "invalid" and "manifest_digest_mismatch" in _mcheck_codes(v2)
    assert "manifest_id_mismatch" in _mcheck_codes(v2)  # id 摘要覆盖 by
    assert v2["counts"]["mismatch"] == 0 and v2["counts"]["ok"] == 2  # 文件本身未动，清单自校验单独失败
    assert "manifest_digest_mismatch" in _codes(v2)
    # show 同样失败
    s = xc.show(d2)
    _validate("show", s)
    assert s["state"] == "invalid" and s["valid"] is False and "manifest_digest_mismatch" in _codes(s)


# --------------------------------------------------------------------------- T09
def test_t09_recompute_manifest_digest_but_detached_old_fails(tmp_path: Path) -> None:
    d = _work(tmp_path, "t09")
    old_detached = _load(d / DIGEST)
    m = _load(d / MANIFEST)
    m["files"][0]["sha256"] = "0" * 64
    m["id"] = xc._manifest_id(m)
    m["manifest_digest"] = xc._manifest_digest(m)
    assert m["manifest_digest"] != old_detached["manifest_digest"]
    _write_canonical(d / MANIFEST, m)
    assert _load(d / DIGEST) == old_detached  # detached 未被重签
    v = xc.verify(d)
    _validate("verify", v)
    codes = _mcheck_codes(v)
    assert "detached_manifest_digest_mismatch" in codes and "detached_manifest_sha256_mismatch" in codes
    assert "manifest_digest_mismatch" not in codes and "manifest_id_mismatch" not in codes
    assert "manifest_not_canonical" not in codes
    assert v["manifest_check"]["valid"] is True and v["manifest_check"]["detached_present"] is True
    assert v["manifest_check"]["detached_valid"] is False
    assert v["state"] == "invalid" and v["valid"] is False
    assert v["counts"]["mismatch"] == 1  # 重签后的期望摘要与真实 final.md 不符
    s = xc.show(d)
    _validate("show", s)
    assert s["state"] == "invalid" and "detached_manifest_digest_mismatch" in _codes(s)
    # 重签 detached 让其与当前清单一致、但实际文件仍未改 → 文件 mismatch 仍失败（清单只能证文件，不能掩盖改动）
    dd = _load(d / DIGEST)
    rawm = (d / MANIFEST).read_bytes()
    dd["manifest_digest"] = m["manifest_digest"]
    dd["manifest_sha256"] = _sha(rawm)
    dd["bytes"] = len(rawm)
    _write_canonical(d / DIGEST, dd)
    v2 = xc.verify(d)
    _validate("verify", v2)
    assert _mcheck_codes(v2) == [] and v2["manifest_check"]["valid"] is True
    it = next(i for i in v2["items"] if i["path"] == "build-receipt/artifacts/final.md")
    assert it["state"] == "mismatch" and v2["state"] == "invalid"


# --------------------------------------------------------------------------- T10
def test_t10_detached_tamper_and_missing_fails(tmp_path: Path) -> None:
    # 改 detached.manifest_digest
    d = _work(tmp_path, "t10a")
    dd = _load(d / DIGEST)
    dd["manifest_digest"] = "f" * 64 if dd["manifest_digest"] != "f" * 64 else "0" * 64
    _write_canonical(d / DIGEST, dd)
    v = xc.verify(d)
    _validate("verify", v)
    assert v["state"] == "invalid" and "detached_manifest_digest_mismatch" in _mcheck_codes(v)
    assert v["manifest_check"]["valid"] is True and v["manifest_check"]["detached_valid"] is False
    # 改 detached.manifest_sha256 / bytes
    d2 = _work(tmp_path, "t10b")
    dd2 = _load(d2 / DIGEST)
    dd2["manifest_sha256"] = ("0" if dd2["manifest_sha256"][0] != "0" else "1") + dd2["manifest_sha256"][1:]
    dd2["bytes"] = dd2["bytes"] + 1
    _write_canonical(d2 / DIGEST, dd2)
    v2 = xc.verify(d2)
    _validate("verify", v2)
    codes2 = _mcheck_codes(v2)
    assert "detached_manifest_sha256_mismatch" in codes2 and "detached_bytes_mismatch" in codes2
    assert "detached_manifest_digest_mismatch" not in codes2
    assert v2["state"] == "invalid" and v2["counts"]["ok"] == 2
    # 改 detached 使其非 canonical（仅多空格）
    d3 = _work(tmp_path, "t10c")
    dp = d3 / DIGEST
    dp.write_bytes(b"{\n  " + dp.read_bytes().lstrip(b"{").lstrip())
    v3 = xc.verify(d3)
    _validate("verify", v3)
    assert v3["state"] == "invalid" and "detached_not_canonical" in _mcheck_codes(v3)
    # detached 缺失 → detached_missing
    d4 = _work(tmp_path, "t10d")
    (d4 / DIGEST).unlink()
    v4 = xc.verify(d4)
    _validate("verify", v4)
    assert v4["state"] == "invalid" and v4["manifest_check"]["detached_present"] is False
    assert "detached_missing" in _mcheck_codes(v4) and "detached_missing" in _codes(v4)
    s = xc.show(d4)
    _validate("show", s)
    assert s["state"] == "invalid" and s["detached"]["present"] is False and "detached_missing" in _codes(s)


# --------------------------------------------------------------------------- T11
def test_t11_manifest_canonical_counts_duplicate_unsorted_schema_selfchecks(tmp_path: Path) -> None:
    # 非 canonical（pretty 空格）→ manifest_not_canonical
    d = _work(tmp_path, "t11a")
    m = _load(d / MANIFEST)
    (d / MANIFEST).write_bytes((json.dumps(m, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    v = xc.verify(d)
    _validate("verify", v)
    assert v["state"] == "invalid" and "manifest_not_canonical" in _mcheck_codes(v)
    assert "manifest_digest_mismatch" not in _mcheck_codes(v)
    # counts.files / counts.bytes 改动（重写 canonical，但不重算 digest）
    d2 = _work(tmp_path, "t11b")
    m2 = _load(d2 / MANIFEST)
    m2["counts"]["files"] = 3
    m2["counts"]["bytes"] = m2["counts"]["bytes"] + 1
    _write_canonical(d2 / MANIFEST, m2)
    v2 = xc.verify(d2)
    _validate("verify", v2)
    c2 = _mcheck_codes(v2)
    assert "counts_files_mismatch" in c2 and "counts_bytes_mismatch" in c2 and "manifest_digest_mismatch" in c2
    # 重复 path → file_duplicate（同时计数/摘要不一致）
    d3 = _work(tmp_path, "t11c")
    m3 = _load(d3 / MANIFEST)
    m3["files"].append(dict(m3["files"][0]))
    m3["counts"]["files"] = 3
    m3["counts"]["bytes"] = sum(e["bytes"] for e in m3["files"])
    _write_canonical(d3 / MANIFEST, m3)
    v3 = xc.verify(d3)
    _validate("verify", v3)
    assert "file_duplicate" in _mcheck_codes(v3) and v3["state"] == "invalid"
    # 乱序 → files_unsorted
    d4 = _work(tmp_path, "t11d")
    m4 = _load(d4 / MANIFEST)
    m4["files"] = list(reversed(m4["files"]))
    _write_canonical(d4 / MANIFEST, m4)
    v4 = xc.verify(d4)
    _validate("verify", v4)
    assert "files_unsorted" in _mcheck_codes(v4) and v4["state"] == "invalid"
    # exclude 被改 → exclude_mismatch
    d5 = _work(tmp_path, "t11e")
    m5 = _load(d5 / MANIFEST)
    m5["exclude"] = [MANIFEST, "other.digest"]
    _write_canonical(d5 / MANIFEST, m5)
    v5 = xc.verify(d5)
    _validate("verify", v5)
    assert "exclude_mismatch" in _mcheck_codes(v5) and v5["state"] == "invalid"
    # schema 不符（删 manifest_digest）→ manifest_schema_invalid
    d6 = _work(tmp_path, "t11f")
    m6 = _load(d6 / MANIFEST)
    del m6["manifest_digest"]
    _write_canonical(d6 / MANIFEST, m6)
    v6 = xc.verify(d6)
    _validate("verify", v6)
    assert v6["state"] == "invalid" and "manifest_schema_invalid" in _mcheck_codes(v6)
    assert v6["items"] == [] and "detached_manifest_digest_mismatch" not in _mcheck_codes(v6)
    s6 = xc.show(d6)
    _validate("show", s6)
    assert s6["state"] == "invalid" and "manifest_schema_invalid" in _codes(s6)
    # 原样 fixture 仍 pass
    assert xc.verify(ROOT_FX)["state"] == "valid" and xc.show(ROOT_FX)["state"] == "valid"


# --------------------------------------------------------------------------- T12
def test_t12_multiple_problems_all_listed_no_short_circuit(tmp_path: Path) -> None:
    d = _work(tmp_path, "t12")
    p = d / "build-receipt/artifacts/final.md"
    raw = p.read_bytes()
    p.write_bytes(_flip_one(raw))
    (d / "build-receipt/artifacts/outline.md").unlink()
    (d / "extra.log").write_bytes(b"extra\n")
    v = xc.verify(d)
    _validate("verify", v)
    assert v["state"] == "invalid" and v["valid"] is False
    assert v["counts"] == {"files": 2, "ok": 0, "missing": 1, "mismatch": 1, "unexpected": 1, "issues": 3}
    codes = _codes(v)
    for code in ("sha256_mismatch", "missing", "unexpected_file"):
        assert code in codes, codes
    assert {it["path"]: it["state"] for it in v["items"]} == {
        "build-receipt/artifacts/final.md": "mismatch", "build-receipt/artifacts/outline.md": "missing"}
    assert [u["path"] for u in v["unexpected"]] == ["extra.log"]
    h = xc.render_verify(v)
    for token in ("sha256_mismatch", "missing", "unexpected_file", "extra.log", "build-receipt/artifacts/final.md", "build-receipt/artifacts/outline.md"):
        assert token in h, token


# --------------------------------------------------------------------------- T13
def test_t13_receipt_interop_generate_and_verify_match_mismatch(tmp_path: Path) -> None:
    assert RECEIPT.is_file() and _load(RECEIPT)["schema"] == "nf-build-receipt/1"
    d = _receipt_fresh(tmp_path, "t13a")
    g = xc.generate(d, from_receipt=RECEIPT, at=EX["at"], by=EX["by"])
    _validate("generate", g)
    assert g["action"] == "created" and g["changed"] is True and g["receipt_path"] == RECEIPT.as_posix()
    assert g["files"] == EX["files"] == _load(d / MANIFEST)["files"]  # 保留 role，逐项 sha256/bytes 与 receipt.outputs 相同
    receipt_outputs = _load(RECEIPT)["outputs"]
    assert [(e["path"], e["role"], e["sha256"], e["bytes"]) for e in g["files"]] == [
        (o["path"], o["role"], o["sha256"], o["bytes"]) for o in sorted(receipt_outputs, key=lambda o: o["path"])]
    v = xc.verify(d)
    _validate("verify", v)
    assert v["state"] == "valid" and v["counts"]["ok"] == 2
    assert {it["role"] for it in v["items"]} == {"final", "outline"}
    vr = xc.verify(d, receipt=RECEIPT)
    _validate("verify", vr)
    assert vr["mode"] == "receipt" and vr["state"] == "valid" and vr["valid"] is True
    assert vr["receipt_path"] == RECEIPT.as_posix() and vr["counts"]["ok"] == 2 and "manifest_check" not in vr
    assert {it["role"] for it in vr["items"]} == {"final", "outline"}
    # 改一字符 → manifest 模式与 receipt 模式都 mismatch 且定位 final.md，期望值来自各自来源
    p = d / "build-receipt/artifacts/final.md"
    raw = p.read_bytes()
    changed = _flip_one(raw)
    p.write_bytes(changed)
    for res in (xc.verify(d), xc.verify(d, receipt=RECEIPT)):
        _validate("verify", res)
        assert res["state"] == "invalid" and res["counts"]["mismatch"] == 1 and res["counts"]["ok"] == 1
        it = next(i for i in res["items"] if i["path"] == "build-receipt/artifacts/final.md")
        assert it["state"] == "mismatch" and it["actual_sha256"] == _sha(changed)
        assert it["expected_sha256"] == _sha(raw) and "sha256_mismatch" in [i["code"] for i in it["issues"]]
    # 恢复后删 outline → 两模式都 missing
    p.write_bytes(raw)
    (d / "build-receipt/artifacts/outline.md").unlink()
    for res in (xc.verify(d), xc.verify(d, receipt=RECEIPT)):
        _validate("verify", res)
        assert res["state"] == "invalid" and res["counts"]["missing"] == 1
        it = next(i for i in res["items"] if i["path"] == "build-receipt/artifacts/outline.md")
        assert it["state"] == "missing" and [i["code"] for i in it["issues"]] == ["missing"]
    # receipt 模式也检出额外文件
    d2 = _receipt_fresh(tmp_path, "t13b")
    xc.generate(d2, from_receipt=RECEIPT, at=EX["at"], by=EX["by"])
    (d2 / "build-receipt/artifacts/stray.txt").write_bytes(b"stray\n")
    for res in (xc.verify(d2), xc.verify(d2, receipt=RECEIPT)):
        _validate("verify", res)
        assert res["state"] == "invalid" and res["counts"]["unexpected"] == 1 and res["unexpected"][0]["path"] == "build-receipt/artifacts/stray.txt"
    # generate --from-receipt 时实际文件与声明不符 → NF-XCS-003 零写
    d3 = _receipt_fresh(tmp_path, "t13c")
    (d3 / "build-receipt/artifacts/final.md").write_bytes(b"not the receipt bytes\n")
    with pytest.raises(AppError) as ei:
        xc.generate(d3, from_receipt=RECEIPT, at=EX["at"], by=EX["by"])
    assert ei.value.code == "NF-XCS-003" and ei.value.path == "build-receipt/artifacts/final.md"
    assert not (d3 / MANIFEST).exists() and not (d3 / DIGEST).exists() and not list(d3.glob("*.nf-tmp-*"))
    # 被改的 receipt（未重签 receipt_digest）→ NF-XCS-003，拒用
    bad = _load(RECEIPT)
    bad["outputs"][0]["bytes"] = bad["outputs"][0]["bytes"] + 1
    badp = tmp_path / "bad-receipt.json"
    badp.write_bytes(canonical_bytes(bad) + bytes([10]))
    with pytest.raises(AppError) as ei2:
        xc.verify(d2, receipt=badp)
    assert ei2.value.code == "NF-XCS-003" and "receipt_digest" in str(ei2.value.message)
    # 非 receipt / 缺失 receipt → NF-XCS-002
    with pytest.raises(AppError) as ei3:
        xc.verify(d2, receipt=tmp_path / "missing-receipt.json")
    assert ei3.value.code == "NF-XCS-002"
    with pytest.raises(AppError) as ei4:
        xc.generate(d2, from_receipt=d2 / "build-receipt/artifacts/final.md")
    assert ei4.value.code == "NF-XCS-002"


# --------------------------------------------------------------------------- T14
def test_t14_cli_human_json_errors_show_perf_hygiene_and_regression(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    d = _fresh(tmp_path, "t14")
    h = run_cli("export-checksum", "generate", str(d), "--at", EX["at"], "--by", EX["by"])
    assert h.returncode == 0 and "action=created" in h.stdout and "changed=true" in h.stdout and "manifest_digest=" in h.stdout
    r, env = _run("export-checksum", "generate", "--dir", str(d), "--at", EX["at"], "--by", EX["by"])
    assert r.returncode == 0 and env["ok"] is True and env["result"]["action"] == "unchanged" and env["result"]["changed"] is False
    _validate("generate", env["result"])
    r, env = _run("export-checksum", "verify", str(d))
    assert r.returncode == 0 and env["ok"] is True and env["result"]["state"] == "valid"
    _validate("verify", env["result"])
    h = run_cli("export-checksum", "verify", "--dir", str(d))
    assert h.returncode == 0 and "state=valid" in h.stdout and "ok=2" in h.stdout and "verify_digest=" in h.stdout
    r, env = _run("export-checksum", "show", str(d))
    assert r.returncode == 0 and env["result"]["state"] == "valid" and env["result"]["id"].startswith("xcs_")
    _validate("show", env["result"])
    h = run_cli("export-checksum", "show", str(d))
    assert h.returncode == 0 and "导出校验清单 xcs_" in h.stdout and "show_digest=" in h.stdout
    # 改一字符：JSON 信封 exit3 + NF-XCS-003 + 完整 invalid 结果；human stdout 定位 path/code，stderr 错误码
    p = d / "build-receipt/artifacts/final.md"
    raw = p.read_bytes()
    p.write_bytes(_flip_one(raw))
    r, env = _run("export-checksum", "verify", str(d))
    assert r.returncode == 3 and env["ok"] is False and env["exit"] == 3 and env["error"]["code"] == "NF-XCS-003" and env["error"]["fix"]
    res = env["result"]
    _validate("verify", res)
    assert res["state"] == "invalid" and "sha256_mismatch" in _codes(res) and "build-receipt/artifacts/final.md" in _codes(res) or any(i.get("path") == "build-receipt/artifacts/final.md" for it in res["items"] for i in it["issues"])
    h = run_cli("export-checksum", "verify", str(d))
    assert h.returncode == 3 and "NF-XCS-003" in h.stdout and "sha256_mismatch" in h.stdout and "build-receipt/artifacts/final.md" in h.stdout
    # show 不重读导出文件：文件被改后清单自身仍 valid
    r, env = _run("export-checksum", "show", str(d))
    assert r.returncode == 0 and env["result"]["state"] == "valid"
    # 清单被改 → show exit3 NF-XCS-003 + 完整结果
    dm = _work(tmp_path, "t14m")
    mm = _load(dm / MANIFEST)
    mm["by"] = "mallory"
    _write_canonical(dm / MANIFEST, mm)
    r, env = _run("export-checksum", "show", str(dm))
    assert r.returncode == 3 and env["error"]["code"] == "NF-XCS-003" and env["result"]["state"] == "invalid"
    _validate("show", env["result"])
    assert "manifest_digest_mismatch" in _codes(env["result"])
    # 错误码/exit：缺目录(002/2)、缺清单(002/2)、无参数/坏 at/by/空目录(001/1)、缺 receipt(002/2)
    r, env = _run("export-checksum", "verify", str(tmp_path / "no-such-dir"))
    assert r.returncode == 2 and env["error"]["code"] == "NF-XCS-002"
    r, env = _run("export-checksum", "generate", str(tmp_path / "no-such-dir"))
    assert r.returncode == 2 and env["error"]["code"] == "NF-XCS-002"
    dnom = _receipt_fresh(tmp_path, "t14nom")
    r, env = _run("export-checksum", "verify", str(dnom))
    assert r.returncode == 2 and env["error"]["code"] == "NF-XCS-002"
    r, env = _run("export-checksum", "show", str(dnom))
    assert r.returncode == 2 and env["error"]["code"] == "NF-XCS-002"
    r, env = _run("export-checksum", "generate")
    assert r.returncode == 1 and env["error"]["code"] == "NF-XCS-001"
    r, env = _run("export-checksum", "generate", str(dnom), "--at", "yesterday")
    assert r.returncode == 1 and env["error"]["code"] == "NF-XCS-001"
    r, env = _run("export-checksum", "generate", str(dnom), "--by", "bot")
    assert r.returncode == 1 and env["error"]["code"] == "NF-XCS-001"
    dempty = tmp_path / "t14empty"
    dempty.mkdir()
    r, env = _run("export-checksum", "generate", str(dempty))
    assert r.returncode == 1 and env["error"]["code"] == "NF-XCS-001"
    r, env = _run("export-checksum", "verify", str(dnom), "--receipt", str(tmp_path / "no-receipt.json"))
    assert r.returncode == 2 and env["error"]["code"] == "NF-XCS-002"
    # --from-receipt / --receipt CLI 正常互通
    dr = _receipt_fresh(tmp_path, "t14r")
    r, env = _run("export-checksum", "generate", str(dr), "--from-receipt", str(RECEIPT), "--at", EX["at"], "--by", EX["by"])
    assert r.returncode == 0 and env["result"]["receipt_path"] == RECEIPT.as_posix() and len(env["result"]["files"]) == 2
    _validate("generate", env["result"])
    r, env = _run("export-checksum", "verify", str(dr), "--receipt", str(RECEIPT))
    assert r.returncode == 0 and env["result"]["mode"] == "receipt" and env["result"]["state"] == "valid"
    _validate("verify", env["result"])
    # 性能：generate + verify + show 多轮 < 20s
    dp = _fresh(tmp_path, "t14perf")
    t0 = time.perf_counter()
    for j in range(3):
        (dp / "build-receipt/artifacts" / ("perf_" + str(j) + ".bin")).write_bytes((bytes([j]) * 512) + b"\n")
        gg = xc.generate(dp, at=EX["at"], by="human:perf")
        vv = xc.verify(dp)
        ss = xc.show(dp)
        assert gg["counts"]["files"] == 3 + j and vv["state"] == "valid" and ss["state"] == "valid"
    for _ in range(3):
        assert xc.verify(dp)["state"] == "valid"
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_52_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # 新写/改的文本文件 + fixtures：无 BOM、无 CR、LF 结尾
    rels = ["app/cli/nf_app/export_checksum.py", "app/cli/nf_app/commands/export_checksum_cmd.py",
            "app/cli/nf_app/cli.py", "app/tests/test_v7_52_e2e.py", "app/docs/CLI.md", "app/schema/error_codes.json",
            ".nf-logs/plans/2026-12-15_V7-52_EXPORT_CHECKSUM_MANIFEST_TOP_BENCHMARK.md"]
    for rel in rels:
        data = (REPO / rel).read_bytes()
        assert not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data, rel
        assert data.endswith(bytes([10])), rel
    fixtures = list(SCHEMA_ROOT.glob("*.json")) + [FX / "examples.json"] + [q for q in ROOT_FX.rglob("*") if q.is_file()]
    assert len(fixtures) >= 10
    for pth in fixtures:
        data = pth.read_bytes()
        assert not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data, pth
        assert data.endswith(bytes([10])), pth
    # 回归：V7-43 生产证明 / V7-44 verify-only / V7-51 长期复现档案 fixture 仍通过
    br_res = br.verify(str(RECEIPT), root=REPO / "app/fixtures/build_receipt/root")
    assert br_res["state"] == "current" and br_res["verified"] is True
    vo_res = vo.verify("vfy_b620b212804feb09", root=REPO / "app/fixtures/verify_only/root")
    assert vo_res["overall"] == "valid"
    pa_res = pa.verify(root=REPO / "app/fixtures/preservation_archive/root")
    assert pa_res["state"] == "valid" and pa_res["verified"] is True
    # 本文件恰好 14 道 test_
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(names) == 14 and len(set(names)) == 14, names
    assert "MCP/Studio 如实未做" in CLI_DOC.read_text(encoding="utf-8")
    perf_gate.enforce(perf_results)
