"""V7-51 长期复现档案（Preservation Archive）e2e（14 道）。

S1 closed schema / fixtures / 错误码 / help / docs §113 / plan §10 / 纯 Python；
S2 归档真实多版本 core/protocol/lock 原始字节（sha256/bytes/blob 逐字节相同、metadata、archive_digest）；
S3 lookup 命中返回 archive+item；缺 version/kind/name 明确 found:false + reason + available_versions；
open 只读归档副本，原源改/删后仍返回旧 text/bytes/sha256（读档可用）；
S4 add 新版本写全新 archive pack，旧 archive/blobs 字节不变；同版本同字节幂等、不同字节冲突拒绝；
verify 重读全部 blobs/manifest 校验 sha256/bytes/digest，检出篡改/缺失/多余；source_check 仅参考；
S5 CLI create|add|list|show|open|lookup|verify、错误码、性能、LF hygiene、V7-49/V7-50 回归。MCP/Studio 如实未做。
"""
from __future__ import annotations

import ast
import copy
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
from nf_app import assembly_report as ar  # noqa: E402
from nf_app import evidence_snapshot as es  # noqa: E402
from nf_app import preservation_archive as pa  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "preservation_archive"
ROOT_FX = FX / "root"
SCHEMA_ROOT = SCHEMA_DIR / "preservation_archive"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-51_LONG_TERM_PRESERVATION_ARCHIVE_TOP_BENCHMARK.md"
EX = loads_strict((FX / "examples.json").read_bytes())
P1 = EX["packs"]["1.0.0"]
P2 = EX["packs"]["2.0.0"]
P3 = EX["packs"]["2.1.0"]
A_ID = P1["id"]
B_ID = P2["id"]
C_ID = P3["id"]
MODULE = CLI_DIR / "nf_app" / "preservation_archive.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "preservation_archive_cmd.py"
TEST_FILE = Path(__file__).resolve()
SCHEMA_FOR = {
    "archive": "nf-preservation-archive.schema.json",
    "create": "nf-preservation-create-result.schema.json",
    "show": "nf-preservation-show.schema.json",
    "list": "nf-preservation-list.schema.json",
    "open": "nf-preservation-open.schema.json",
    "lookup": "nf-preservation-lookup.schema.json",
    "verify": "nf-preservation-verify.schema.json",
}
VALIDATORS: dict[str, Draft202012Validator] = {}
COND_KEYS = {"if", "then", "else", "not", "contains", "propertyNames", "dependentSchemas", "allOf", "anyOf", "oneOf"}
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


def _root(tmp_path: Path, sub: str) -> Path:
    dst = tmp_path / sub
    shutil.copytree(ROOT_FX, dst)
    return dst


def _tree(root: Path, sub: str = "preservation-archives") -> dict:
    d = root / sub
    out: dict = {}
    if d.is_dir():
        for f in sorted(d.rglob("*")):
            if f.is_file():
                out[f.relative_to(d).as_posix()] = f.read_bytes()
    return out


def _run(*args: str):
    r = run_cli(*args, "--json")
    return r, r.envelope()


def _codes(doc: dict) -> list[str]:
    return [i["code"] for e in doc.get("items", []) for i in e.get("issues", [])]


def _issue_codes(doc: dict) -> list[str]:
    if isinstance(doc.get("items"), list):
        return [i["code"] for it in doc["items"] for i in it.get("issues", [])]
    return [i["code"] for i in doc.get("issues", [])]


def _closed(node, path: str = "#", cond: bool = False) -> None:
    if isinstance(node, dict):
        if not cond and (node.get("type") == "object" or "properties" in node):
            ap = node.get("additionalProperties")
            assert ap is False or isinstance(ap, dict), "open object at " + path
        for k, v in node.items():
            _closed(v, path + "/" + str(k), cond or k in COND_KEYS)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _closed(v, path + "/" + str(i), cond)


def _src_items():
    return [
        {"kind": "core", "name": "nf-core", "version": "1.0.0", "source": "preservation-sources/core/nf_core_v1.py"},
        {"kind": "protocol", "name": "nf-protocol", "version": "1.0.0", "source": "preservation-sources/protocol/nf_protocol_v1.md"},
        {"kind": "lock", "name": "nf-lock", "version": "1.0.0", "source": "preservation-sources/locks/nf_lock_v1.json"},
    ]


def _plan_text() -> str:
    return PLAN_DOC.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_help_docs_pure_python() -> None:
    assert len(pa.SCHEMA_FILES) == 7 and set(pa.SCHEMA_FILES) == set(SCHEMA_FOR.values())
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(SCHEMA_FOR.values())
    for name in SCHEMA_FOR.values():
        schema = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
        _closed(schema)
    assert EX["schema"] == "nf-preservation-archive-examples/1" and EX["root"] == "root"
    # fixture 每个文件 sha256/bytes 按最终 LF 磁盘字节复算；全部 UTF-8 无 BOM + LF，清单与磁盘集合一致
    for rel, meta in EX["files"].items():
        p = ROOT_FX / rel
        assert p.is_file(), rel
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw, rel
        if rel.startswith("preservation-sources/"):
            assert raw.endswith(bytes([10])), rel
        assert meta["bytes"] == len(raw) and meta["sha256"] == _sha(raw), rel
    assert sorted(p.relative_to(ROOT_FX).as_posix() for p in ROOT_FX.rglob("*") if p.is_file()) == sorted(EX["files"])
    # 主 pack fixture：完整 metadata + 3 items + counts + archive_digest
    a = _load(ROOT_FX / P1["archive_path"])
    _validate("archive", a)
    assert a["schema"] == "nf-preservation-archive/1" and a["id"] == P1["id"] == A_ID
    assert a["title"] == P1["title"] == "release-1.0.0 preservation pack"
    assert a["created_at"] == EX["at"] == "2026-12-19T10:00:00Z" and a["by"] == "human:alice"
    assert [it["id"] for it in a["items"]] == ["pai_01", "pai_02", "pai_03"]
    assert [(it["kind"], it["name"], it["version"]) for it in a["items"]] == [
        ("core", "nf-core", "1.0.0"), ("protocol", "nf-protocol", "1.0.0"), ("lock", "nf-lock", "1.0.0")]
    assert a["counts"] == {"items": 3, "bytes": sum(it["bytes"] for it in a["items"])}
    assert a["archive_digest"] == P1["archive_digest"] == digest({k: v for k, v in a.items() if k != "archive_digest"})
    assert a["id"] == pa._archive_id(a)
    src_for = {
        "pai_01": "preservation-sources/core/nf_core_v1.py",
        "pai_02": "preservation-sources/protocol/nf_protocol_v1.md",
        "pai_03": "preservation-sources/locks/nf_lock_v1.json",
    }
    for it in a["items"]:
        raw = (ROOT_FX / src_for[it["id"]]).read_bytes()
        assert it["path"] == src_for[it["id"]] and it["sha256"] == _sha(raw) and it["bytes"] == len(raw)
        assert it["captured_at"] == EX["at"]
        assert it["blob"] == "preservation-archives/blobs/" + a["id"] + "/" + it["id"] + ".bin"
        assert (ROOT_FX / it["blob"]).read_bytes() == raw
    # pack 2 / pack 3：新版本分别在独立 pack（add 追加），旧 pack 不含新版本
    b = _load(ROOT_FX / P2["archive_path"])
    c = _load(ROOT_FX / P3["archive_path"])
    _validate("archive", b)
    _validate("archive", c)
    assert b["id"] == B_ID and [(it["kind"], it["name"], it["version"]) for it in b["items"]] == [
        ("core", "nf-core", "2.0.0"), ("protocol", "nf-protocol", "2.0.0")]
    assert c["id"] == C_ID and [(it["kind"], it["name"], it["version"]) for it in c["items"]] == [("core", "nf-core", "2.1.0")]
    assert len({A_ID, B_ID, C_ID}) == 3 and len({P1["archive_digest"], P2["archive_digest"], P3["archive_digest"]}) == 3
    assert b["created_at"] == "2026-12-19T10:05:00Z" and c["by"] == "human:bob" and c["created_at"] == "2026-12-19T10:10:00Z"
    # examples.json 的 lookup 期望
    assert EX["lookup"]["missing_version"]["reason"] == "missing_version"
    assert EX["lookup"]["missing_version"]["available_versions"] == ["1.0.0", "2.0.0", "2.1.0"]
    assert EX["lookup"]["missing_kind"]["reason"] == "missing_kind"
    assert EX["lookup"]["missing_kind"]["available_kinds"] == ["core", "lock", "protocol"]
    assert EX["lookup"]["no_version"]["reason"] == "version_not_specified"
    assert EX["lookup"]["found_core_1_0_0"]["found"] is True and EX["lookup"]["found_core_1_0_0"]["archive"]["id"] == A_ID
    # 错误码登记且唯一
    reg = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in reg["codes"]]
    assert len(codes) == len(set(codes))
    by_code = {c["code"]: c for c in reg["codes"]}
    want_exit = {"NF-PAR-001": 1, "NF-PAR-002": 2, "NF-PAR-003": 3, "NF-PAR-004": 1}
    assert {k: by_code[k]["exit"] for k in want_exit} == want_exit
    assert EX["errors"] == want_exit
    for k in want_exit:
        assert by_code[k]["message"] and by_code[k]["fix"] and by_code[k]["severity"] == "error"
        assert "preservation-archive" in by_code[k]["message"] or "NF-PAR" in by_code[k]["message"]
    # help 全部子命令
    h = run_cli("preservation-archive", "--help")
    assert h.returncode == 0, h.stderr[:300]
    flat_h = "".join(h.stdout.split())
    for word in ("create", "add", "list", "show", "open", "lookup", "verify", "nf-preservation-archive/1",
                 "archive_digest", "missing_version", "tamper", "stale", "MCP/Studio"):
        assert word in flat_h, word
    for sub, words in (
        ("create", ["--source", "--kind", "--name", "--version", "--title", "nf-preservation-archive/1",
                    "nf-preservation-create-result/1", "archive_digest", "NF-PAR-004", "pai_XX", "core|protocol|lock|other"]),
        ("add", ["--kind", "--name", "--version", "--source", "NF-PAR-004", "archivepack"]),
        ("list", ["nf-preservation-list/1", "list_digest", "preservation-archives", "invalid"]),
        ("show", ["nf-preservation-show/1", "show_digest", "NF-PAR-003", "NF-PAR-002", "tamper"]),
        ("open", ["nf-preservation-open/1", "open_digest", "text", "sha256", "bytes", "被改/删除",
                  "NF-PAR-001", "NF-PAR-002", "NF-PAR-003"]),
        ("lookup", ["nf-preservation-lookup/1", "found:false", "missing_kind", "missing_version",
                    "version_not_specified", "available_versions", "lookup_digest", "不编造"]),
        ("verify", ["nf-preservation-verify/1", "verify_digest", "source_check", "same|changed|missing",
                    "unexpected_blob", "tamper", "stale", "NF-PAR-003", "NF-PAR-002"]),
    ):
        hs = run_cli("preservation-archive", sub, "--help")
        assert hs.returncode == 0, (sub, hs.stderr[:300])
        flat = "".join(hs.stdout.split())
        for w in words:
            assert w in flat, (sub, w)
    # docs §113 + plan §10 + 未做声明
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 113. `nf preservation-archive` 子命令" in doc
    tail = doc.split("## 113. `nf preservation-archive` 子命令", 1)[1]
    for word in ("nf-preservation-archive/1", "nf-preservation-create-result/1", "nf-preservation-show/1",
                 "nf-preservation-list/1", "nf-preservation-open/1", "nf-preservation-lookup/1",
                 "nf-preservation-verify/1", "NF-PAR-001", "NF-PAR-002", "NF-PAR-003", "NF-PAR-004",
                 "--source", "--kind", "--name", "--version", "archive_digest", "missing_version", "missing_kind",
                 "available_versions", "open", "lookup", "verify", "stale", "tamper", "MCP/Studio 如实未做", "T01", "T14"):
        assert word in tail, word
    plan = _plan_text()
    assert "## 10. 执行记录（V7-51" in plan and "task-119" in plan and "14 道" in plan
    # 纯 Python：两模块均无 subprocess/tempfile/shutil/网络；命令模块不直接写盘
    for path in (MODULE, CMD_MODULE):
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        mods: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                mods.add((node.module or "").split(".")[0])
        assert not (mods & FORBIDDEN_MODULES), (path.name, mods & FORBIDDEN_MODULES)
        if path == CMD_MODULE:
            for bad in (".write_bytes(", ".write_text(", "builtins.open(", "io.open(", "os.makedirs", "mkdir("):
                assert bad not in src, bad


# --------------------------------------------------------------------------- T02
def test_t02_archive_multiple_versions_real_files_exact_bytes(tmp_path: Path) -> None:
    root = _root(tmp_path, "t02")
    # 既有 fixture：6 个条目覆盖 core v1/v2/v2.1、protocol v1/v2、lock v1
    seen: dict = {}
    for pack in (P1, P2, P3):
        doc = _load(root / pack["archive_path"])
        _validate("archive", doc)
        for it in doc["items"]:
            raw = (root / it["path"]).read_bytes()
            assert it["sha256"] == _sha(raw) and it["bytes"] == len(raw)
            assert (root / it["blob"]).read_bytes() == raw
            key = (it["kind"], it["name"], it["version"])
            assert key not in seen
            seen[key] = it["sha256"]
    assert set(seen) == {("core", "nf-core", "1.0.0"), ("protocol", "nf-protocol", "1.0.0"), ("lock", "nf-lock", "1.0.0"),
                         ("core", "nf-core", "2.0.0"), ("protocol", "nf-protocol", "2.0.0"), ("core", "nf-core", "2.1.0")}
    assert len(set(seen.values())) == 6
    # 从空档案库用真实多版本来源 create（core v1 + protocol v1 + lock v1），确定性 id/digest/字节
    fresh = tmp_path / "fresh"
    shutil.copytree(ROOT_FX / "preservation-sources", fresh / "preservation-sources")
    res = pa.archive(_src_items(), title=P1["title"], by="human:alice", at=EX["at"], root=fresh)
    _validate("create", res)
    assert res["action"] == "archived" and res["changed"] is True and res["id"] == A_ID
    assert res["archive_digest"] == P1["archive_digest"] and res["archive_path"] == P1["archive_path"]
    assert (fresh / P1["archive_path"]).read_bytes() == (ROOT_FX / P1["archive_path"]).read_bytes()
    assert [it["captured_at"] for it in res["archive"]["items"]] == [EX["at"]] * 3
    assert [it["path"] for it in res["archive"]["items"]] == [it["path"] for it in P1["items"]]
    assert [it["id"] for it in res["added"]] == ["pai_01", "pai_02", "pai_03"] and res["duplicates"] == []
    # 再建一次不同 root 同参数：确定性相同 id/digest/pack 字节
    fresh2 = tmp_path / "fresh2"
    shutil.copytree(ROOT_FX / "preservation-sources", fresh2 / "preservation-sources")
    res2 = pa.archive(_src_items(), title=P1["title"], by="human:alice", at=EX["at"], root=fresh2)
    assert res2["id"] == res["id"] and res2["archive_digest"] == res["archive_digest"]
    assert (fresh2 / P1["archive_path"]).read_bytes() == (fresh / P1["archive_path"]).read_bytes()
    # 每个 source 字节可逐字节复算 sha256/bytes
    for it in res["archive"]["items"]:
        raw = (fresh / it["path"]).read_bytes()
        assert _sha(raw) == it["sha256"] and len(raw) == it["bytes"]


# --------------------------------------------------------------------------- T03
def test_t03_sha256_bytes_exact_and_archive_digest_covers_metadata() -> None:
    a = _load(ROOT_FX / P1["archive_path"])
    base = a["archive_digest"]
    assert base == digest({k: v for k, v in a.items() if k != "archive_digest"})
    assert (ROOT_FX / P1["archive_path"]).read_bytes() == canonical_bytes(a) + bytes([10])
    for it in a["items"]:
        blob = (ROOT_FX / it["blob"]).read_bytes()
        assert _sha(blob) == it["sha256"] and len(blob) == it["bytes"]
        src = (ROOT_FX / it["path"]).read_bytes()
        assert src == blob
    muts = [
        ("title", lambda d: d.__setitem__("title", "other title")),
        ("created_at", lambda d: d.__setitem__("created_at", "2026-12-19T10:00:01Z")),
        ("by", lambda d: d.__setitem__("by", "human:mallory")),
        ("version", lambda d: d["items"][0].__setitem__("version", "1.0.1")),
        ("name", lambda d: d["items"][0].__setitem__("name", "nf-core-x")),
        ("kind", lambda d: d["items"][0].__setitem__("kind", "protocol")),
        ("path", lambda d: d["items"][0].__setitem__("path", "preservation-sources/core/other.py")),
        ("sha256", lambda d: d["items"][0].__setitem__("sha256", "0" * 64)),
        ("bytes", lambda d: d["items"][0].__setitem__("bytes", d["items"][0]["bytes"] + 1)),
        ("captured_at", lambda d: d["items"][0].__setitem__("captured_at", "2026-12-19T09:59:59Z")),
        ("blob", lambda d: d["items"][0].__setitem__("blob", d["items"][0]["blob"] + ".x")),
        ("counts.items", lambda d: d["counts"].__setitem__("items", 4)),
        ("counts.bytes", lambda d: d["counts"].__setitem__("bytes", d["counts"]["bytes"] + 1)),
    ]
    for label, fn in muts:
        d = copy.deepcopy(a)
        fn(d)
        assert digest({k: v for k, v in d.items() if k != "archive_digest"}) != base, label
    for label, fn in muts[:10]:
        d = copy.deepcopy(a)
        fn(d)
        assert pa._archive_id(d) != a["id"], label
    # blob 路径由 id+item id 决定，不参与 id 复算（避免循环）
    d = copy.deepcopy(a)
    d["items"][0]["blob"] = "preservation-archives/blobs/other/x.bin"
    assert pa._archive_id(d) == a["id"]
    # 三个 pack 的摘要/字节彼此独立，旧版本不被新版本改写
    for pack in (P1, P2, P3):
        raw = (ROOT_FX / pack["archive_path"]).read_bytes()
        doc = loads_strict(raw)
        assert raw == canonical_bytes(doc) + bytes([10])
        assert doc["archive_digest"] == pack["archive_digest"] == digest({k: v for k, v in doc.items() if k != "archive_digest"})


# --------------------------------------------------------------------------- T04
def test_t04_open_old_bytes_after_sources_changed_or_deleted(tmp_path: Path) -> None:
    root = _root(tmp_path, "t04")
    a = _load(root / P1["archive_path"])
    orig = {it["id"]: (root / it["path"]).read_bytes() for it in a["items"]}
    for it in a["items"]:
        res = pa.open_archive(A_ID, item=it["id"], root=root)
        _validate("open", res)
        assert res["archive_id"] == A_ID and res["archive_path"] == P1["archive_path"]
        assert res["archive_digest"] == P1["archive_digest"]
        assert res["item"] == it and res["blob"] == it["blob"] and res["verified"] is True
        assert res["sha256"] == it["sha256"] and res["bytes"] == it["bytes"]
        assert res["encoding"] == "utf-8" and res["text"].encode("utf-8") == orig[it["id"]]
        assert res["open_digest"] == digest({k: v for k, v in res.items() if k != "open_digest"})
    # 单 item 档案可省略 ITEM；多 item 必须给 ITEM（缺→001，未知→002）
    c = pa.open_archive(C_ID, root=root)
    _validate("open", c)
    assert c["item"]["version"] == "2.1.0"
    with pytest.raises(AppError) as ei:
        pa.open_archive(A_ID, root=root)
    assert ei.value.code == "NF-PAR-001"
    with pytest.raises(AppError) as ei2:
        pa.open_archive(A_ID, item="pai_99", root=root)
    assert ei2.value.code == "NF-PAR-002"
    # 改源 / 删源 / 删整个来源目录后：归档旧字节仍可用、verify 仍 valid、仅 source_check 记录漂移
    (root / a["items"][0]["path"]).write_bytes(b"# changed core after archiving\n")
    (root / a["items"][1]["path"]).unlink()
    shutil.rmtree(root / "preservation-sources/locks")
    res = pa.open_archive(A_ID, item="pai_01", root=root)
    assert res["text"].encode("utf-8") == orig["pai_01"] and res["sha256"] == a["items"][0]["sha256"]
    res = pa.open_archive(A_ID, item="pai_02", root=root)
    assert res["text"].encode("utf-8") == orig["pai_02"]
    res = pa.open_archive(A_ID, item="pai_03", root=root)
    assert res["text"].encode("utf-8") == orig["pai_03"]
    v = pa.verify(A_ID, root=root)
    _validate("verify", v)
    assert v["state"] == "valid" and v["verified"] is True
    assert v["source_check"]["changed"] == 1 and v["source_check"]["missing"] == 2 and v["source_check"]["same"] == 0
    # 所有 source 全部删除后：lookup 仍命中、root verify 仍 valid、open 仍返回旧内容
    shutil.rmtree(root / "preservation-sources")
    lk = pa.lookup_archive(kind="core", name="nf-core", version="1.0.0", root=root)
    _validate("lookup", lk)
    assert lk["found"] is True and lk["archive"]["id"] == A_ID and lk["item"] == a["items"][0]
    vr = pa.verify(root=root)
    _validate("verify", vr)
    assert vr["state"] == "valid" and vr["verified"] is True and vr["source_check"]["missing"] == 6
    assert vr["source_check"]["changed"] == 0 and vr["source_check"]["same"] == 0
    res = pa.open_archive(C_ID, root=root)
    assert res["item"]["version"] == "2.1.0"
    assert res["text"].encode("utf-8") == (ROOT_FX / P3["items"][0]["path"]).read_bytes()
    op = pa.open_archive(A_ID, item="pai_01", root=root)
    assert op["text"].encode("utf-8") == orig["pai_01"]


# --------------------------------------------------------------------------- T05
def test_t05_lookup_found_returns_archive_item_and_available_versions(tmp_path: Path) -> None:
    root = _root(tmp_path, "t05")
    lk = pa.lookup_archive(kind="core", name="nf-core", version="1.0.0", root=root)
    _validate("lookup", lk)
    assert lk["found"] is True and "reason" not in lk
    assert lk["query"] == {"kind": "core", "name": "nf-core", "version": "1.0.0"}
    assert lk["archive"] == {"id": A_ID, "archive_path": P1["archive_path"], "archive_digest": P1["archive_digest"]}
    assert lk["item"] == P1["items"][0]
    assert lk["available_versions"] == ["1.0.0", "2.0.0", "2.1.0"]
    assert lk["available_kinds"] == ["core", "lock", "protocol"] and lk["available_names"] == ["nf-core"]
    assert {a["version"] for a in lk["available"]} == {"1.0.0", "2.0.0", "2.1.0"} and lk["available_total"] == 3
    assert lk["invalid_archives"] == []
    for ver, pid, pdig in (("2.0.0", B_ID, P2["archive_digest"]), ("2.1.0", C_ID, P3["archive_digest"])):
        lk2 = pa.lookup_archive(kind="core", name="nf-core", version=ver, root=root)
        _validate("lookup", lk2)
        assert lk2["found"] and lk2["archive"]["id"] == pid and lk2["archive"]["archive_digest"] == pdig
        assert lk2["item"]["version"] == ver
    lp = pa.lookup_archive(kind="protocol", name="nf-protocol", version="1.0.0", root=root)
    assert lp["found"] and lp["archive"]["id"] == A_ID and lp["item"]["kind"] == "protocol" and lp["item"]["id"] == "pai_02"
    ll = pa.lookup_archive(kind="lock", name="nf-lock", version="1.0.0", root=root)
    assert ll["found"] and ll["item"]["id"] == "pai_03" and ll["archive"]["id"] == A_ID
    # kind+version 不带 name：fixture 内 nf-lock 1.0.0 唯一 → 命中
    lk3 = pa.lookup_archive(kind="lock", version="1.0.0", root=root)
    _validate("lookup", lk3)
    assert lk3["found"] and lk3["item"]["name"] == "nf-lock" and lk3["query"] == {"kind": "lock", "version": "1.0.0"}
    # available_versions 是真实可用列表：逐个都能命中且 sha256 对应
    lk_miss = pa.lookup_archive(kind="core", name="nf-core", version="9.9.9", root=root)
    for a in lk_miss["available"]:
        hit = pa.lookup_archive(kind=a["kind"], name=a["name"], version=a["version"], root=root)
        assert hit["found"] is True and hit["item"]["sha256"] == a["sha256"] and hit["archive"]["id"] == a["archive_id"]
    assert lk["lookup_digest"] == digest({k: v for k, v in lk.items() if k != "lookup_digest"})
    # 命中后可直接 open 该 item 读旧 bytes
    got = pa.open_archive(lk["archive"]["id"], item=lk["item"]["id"], root=root)
    assert got["sha256"] == lk["item"]["sha256"] and got["bytes"] == lk["item"]["bytes"]


# --------------------------------------------------------------------------- T06
def test_t06_lookup_missing_version_explains_available_versions(tmp_path: Path) -> None:
    root = _root(tmp_path, "t06")
    lk = pa.lookup_archive(kind="core", name="nf-core", version="9.9.9", root=root)
    _validate("lookup", lk)
    assert lk["found"] is False and lk["reason"] == "missing_version"
    assert "archive" not in lk and "item" not in lk
    assert lk["available_versions"] == ["1.0.0", "2.0.0", "2.1.0"]
    assert [a["version"] for a in lk["available"]] == ["1.0.0", "2.0.0", "2.1.0"]
    assert all(a["kind"] == "core" and a["name"] == "nf-core" for a in lk["available"])
    assert [a["archive_id"] for a in lk["available"]] == [A_ID, B_ID, C_ID]
    assert lk["available_total"] == 3 and lk["available_names"] == ["nf-core"]
    assert lk["lookup_digest"] == digest({k: v for k, v in lk.items() if k != "lookup_digest"})
    lp = pa.lookup_archive(kind="protocol", name="nf-protocol", version="3.0.0", root=root)
    _validate("lookup", lp)
    assert lp["found"] is False and lp["reason"] == "missing_version" and lp["available_versions"] == ["1.0.0", "2.0.0"]
    assert len(lp["available"]) == 2 and lp["available_total"] == 2
    assert [a["archive_id"] for a in lp["available"]] == [A_ID, B_ID]
    # 没给 version：found=false reason=version_not_specified + available_versions，不乱选一个
    ln = pa.lookup_archive(kind="core", name="nf-core", root=root)
    _validate("lookup", ln)
    assert ln["found"] is False and ln["reason"] == "version_not_specified"
    assert ln["available_versions"] == ["1.0.0", "2.0.0", "2.1.0"] and "archive" not in ln and "item" not in ln
    # 没给 name 但有多个 name 版本（这里 core 仅 nf-core，仍按版本唯一性）
    nm = pa.lookup_archive(kind="core", name="nf-nope", version="1.0.0", root=root)
    _validate("lookup", nm)
    assert nm["found"] is False and nm["reason"] == "missing_name"
    assert nm["available_versions"] == [] and nm["available_names"] == ["nf-core"]
    assert nm["available_kinds"] == ["core", "lock", "protocol"]
    assert [a["name"] for a in nm["available"]] == ["nf-core", "nf-core", "nf-core"]
    # 不编造：available 每一条都能真正命中，且 sha256 与 item 对得上
    for a in lk["available"]:
        hit = pa.lookup_archive(kind=a["kind"], name=a["name"], version=a["version"], root=root)
        assert hit["found"] is True and hit["item"]["sha256"] == a["sha256"] and hit["archive"]["id"] == a["archive_id"]
    # 空 store：missing_kind，一切列表为空，不创建目录
    empty = tmp_path / "empty"
    empty.mkdir()
    lk0 = pa.lookup_archive(kind="core", root=empty)
    _validate("lookup", lk0)
    assert lk0["found"] is False and lk0["reason"] == "missing_kind"
    assert lk0["available"] == [] and lk0["available_versions"] == [] and lk0["available_kinds"] == []
    assert lk0["invalid_archives"] == [] and lk0["available_total"] == 0
    assert list(empty.iterdir()) == []


# --------------------------------------------------------------------------- T07
def test_t07_lookup_missing_kind_and_tampered_archives_not_used(tmp_path: Path) -> None:
    root = _root(tmp_path, "t07")
    lk = pa.lookup_archive(kind="dataset", name="nf-core", version="1.0.0", root=root)
    _validate("lookup", lk)
    assert lk["found"] is False and lk["reason"] == "missing_kind"
    assert "archive" not in lk and "item" not in lk and "reason" in lk
    assert lk["available_kinds"] == ["core", "lock", "protocol"]
    assert lk["available_versions"] == [] and lk["available_total"] == 6
    assert sorted((a["kind"], a["name"], a["version"]) for a in lk["available"]) == [
        ("core", "nf-core", "1.0.0"), ("core", "nf-core", "2.0.0"), ("core", "nf-core", "2.1.0"),
        ("lock", "nf-lock", "1.0.0"), ("protocol", "nf-protocol", "1.0.0"), ("protocol", "nf-protocol", "2.0.0")]
    assert lk["invalid_archives"] == []
    # 篡改 pack1 的 blob：该档案不再被 lookup 信任，列入 invalid_archives；其他 pack 仍可用
    blob = root / P1["items"][0]["blob"]
    blob.write_bytes(blob.read_bytes() + b"!")
    lk = pa.lookup_archive(kind="core", name="nf-core", version="1.0.0", root=root)
    _validate("lookup", lk)
    assert lk["found"] is False and lk["reason"] == "archive_invalid"
    assert "archive" not in lk and "item" not in lk
    assert lk["available_versions"] == ["2.0.0", "2.1.0"]
    assert [a["version"] for a in lk["available"]] == ["2.0.0", "2.1.0"]
    assert len(lk["invalid_archives"]) == 1
    ir = lk["invalid_archives"][0]
    assert ir["archive_path"] == P1["archive_path"] and ir["id"] == A_ID
    assert set(ir["issue_codes"]) >= {"blob_bytes_mismatch", "blob_sha256_mismatch"}
    # 其他版本仍命中
    lk2 = pa.lookup_archive(kind="core", name="nf-core", version="2.0.0", root=root)
    _validate("lookup", lk2)
    assert lk2["found"] is True and lk2["archive"]["id"] == B_ID
    # pack1 内的 protocol 1.0.0 / lock 1.0.0 只剩损坏档案可依：archive_invalid，不编造
    for kind, name in (("protocol", "nf-protocol"), ("lock", "nf-lock")):
        lm = pa.lookup_archive(kind=kind, name=name, version="1.0.0", root=root)
        _validate("lookup", lm)
        assert lm["found"] is False and lm["reason"] == "archive_invalid" and "archive" not in lm
    # 未受影响的 protocol 2.0.0 仍命中
    lp2 = pa.lookup_archive(kind="protocol", name="nf-protocol", version="2.0.0", root=root)
    assert lp2["found"] is True and lp2["archive"]["id"] == B_ID


# --------------------------------------------------------------------------- T08
def test_t08_add_new_version_as_new_pack_old_archive_blobs_unchanged(tmp_path: Path) -> None:
    root = _root(tmp_path, "t08")
    before = _tree(root)
    new_src = root / "preservation-sources/core/nf_core_v3.py"
    new_bytes = b'"""NF Core v3.0.0 (added fixture bytes)."""\nVERSION = "3.0.0"\n'
    new_src.write_bytes(new_bytes)
    # CLI add：新版本作为新 archive pack 追加
    r, env = _run("preservation-archive", "add", "--kind", "core", "--name", "nf-core", "--version", "3.0.0",
                  "--source", "preservation-sources/core/nf_core_v3.py",
                  "--title", "release-3.0.0 core preservation pack", "--by", "human:bob",
                  "--at", "2026-12-19T11:00:00Z", "--root", str(root))
    assert r.returncode == 0, (r.stderr[:500], r.stdout[:500])
    res = env["result"]
    _validate("create", res)
    assert env["ok"] is True and env["exit"] == 0
    assert res["action"] == "archived" and res["changed"] is True
    nid = res["id"]
    assert nid not in (A_ID, B_ID, C_ID) and pa.ID_RE.fullmatch(nid)
    assert res["archive_path"] == "preservation-archives/" + nid + ".json"
    assert res["archive"]["title"] == "release-3.0.0 core preservation pack" and res["archive"]["by"] == "human:bob"
    assert res["archive"]["created_at"] == "2026-12-19T11:00:00Z"
    assert len(res["added"]) == 1 and res["added"][0]["version"] == "3.0.0" and res["duplicates"] == []
    assert res["archive"]["counts"] == {"items": 1, "bytes": len(new_bytes)}
    # 旧 archive / 旧 blobs 字节完全不变
    after = _tree(root)
    assert all(after[k] == v for k, v in before.items())
    assert set(after) - set(before) == {nid + ".json", "blobs/" + nid + "/pai_01.bin"}
    assert (root / res["archive"]["items"][0]["blob"]).read_bytes() == new_bytes
    assert res["archive"]["items"][0]["sha256"] == _sha(new_bytes) and res["archive"]["items"][0]["bytes"] == len(new_bytes)
    assert (root / res["archive_path"]).read_bytes() == canonical_bytes(res["archive"]) + bytes([10])
    # lookup：新版本命中新 pack；旧版本仍在旧 pack；可用版本列表增加 3.0.0
    lk = pa.lookup_archive(kind="core", name="nf-core", version="3.0.0", root=root)
    _validate("lookup", lk)
    assert lk["found"] and lk["archive"]["id"] == nid and lk["item"]["sha256"] == _sha(new_bytes)
    lk1 = pa.lookup_archive(kind="core", name="nf-core", version="1.0.0", root=root)
    assert lk1["found"] and lk1["archive"]["id"] == A_ID and lk1["available_versions"] == ["1.0.0", "2.0.0", "2.1.0", "3.0.0"]
    # open 旧版本仍返回旧字节
    old = pa.open_archive(A_ID, item="pai_01", root=root)
    assert old["sha256"] == P1["items"][0]["sha256"] and old["text"].encode("utf-8") == (ROOT_FX / P1["items"][0]["path"]).read_bytes()
    # verify 全库通过：4 archives / 7 items，source_check same
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "valid" and v["counts"]["archives"] == 4 and v["counts"]["items"] == 7
    assert v["source_check"]["same"] == 7 and v["source_check"]["changed"] == 0


# --------------------------------------------------------------------------- T09
def test_t09_duplicate_same_bytes_idempotent_conflict_rejected_zero_write(tmp_path: Path) -> None:
    root = _root(tmp_path, "t09")
    tree0 = _tree(root)
    # add 已存在的 1.0.0 同字节（换 title/by/at 也不新建）：幂等 unchanged 返回原档案
    res = pa.archive([{"kind": "core", "name": "nf-core", "version": "1.0.0",
                       "source": "preservation-sources/core/nf_core_v1.py"}],
                     title="ignored title", by="human:carol", at="2026-12-20T00:00:00Z", root=root)
    _validate("create", res)
    assert res["action"] == "unchanged" and res["changed"] is False
    assert res["id"] == A_ID and res["archive_digest"] == P1["archive_digest"] and res["archive"] == _load(root / P1["archive_path"])
    assert res["added"] == [] and len(res["duplicates"]) == 1
    it0 = P1["items"][0]
    assert res["duplicates"][0] == {"kind": "core", "name": "nf-core", "version": "1.0.0", "sha256": it0["sha256"],
                                   "archive_id": A_ID, "archive_path": P1["archive_path"], "item_id": "pai_01"}
    assert _tree(root) == tree0
    # create 与 pack1 完全同三 source 同参：幂等 unchanged，3 个 duplicates
    res = pa.archive(_src_items(), title=P1["title"], by="human:alice", at=EX["at"], root=root)
    _validate("create", res)
    assert res["action"] == "unchanged" and res["changed"] is False and res["id"] == A_ID
    assert res["added"] == [] and [d["item_id"] for d in res["duplicates"]] == ["pai_01", "pai_02", "pai_03"]
    assert _tree(root) == tree0
    # 同 kind/name/version 不同 sha256：冲突拒绝 NF-PAR-004 零写（旧 archive/旧 blobs 不变）
    alt = root / "preservation-sources/core/nf_core_alt.py"
    alt.write_bytes(b'VERSION = "1.0.0-alt"\n')
    with pytest.raises(AppError) as ei:
        pa.archive([{"kind": "core", "name": "nf-core", "version": "1.0.0",
                     "source": "preservation-sources/core/nf_core_alt.py"}], root=root)
    assert ei.value.code == "NF-PAR-004"
    assert _tree(root) == tree0
    r, env = _run("preservation-archive", "add", "--kind", "core", "--name", "nf-core", "--version", "1.0.0",
                  "--source", "preservation-sources/core/nf_core_alt.py", "--root", str(root))
    assert r.returncode == 1 and env["ok"] is False and env["error"]["code"] == "NF-PAR-004"
    assert env["error"]["fix"] and env["error"]["message"]
    assert _tree(root) == tree0
    # 混合请求：已有 core1.0.0 同字节 + 全新 other → 新 pack 只含新项，duplicates 记录旧档案
    newp = root / "preservation-sources/other/release-note-1.0.0.md"
    newp.parent.mkdir(parents=True, exist_ok=True)
    newp.write_bytes(b"# Release 1.0.0\n\nOld release note bytes.\n")
    res = pa.archive([
        {"kind": "core", "name": "nf-core", "version": "1.0.0", "source": "preservation-sources/core/nf_core_v1.py"},
        {"kind": "other", "name": "nf-release-notes", "version": "1.0.0", "source": "preservation-sources/other/release-note-1.0.0.md"},
    ], title="mixed pack", by="human:alice", at="2026-12-19T12:00:00Z", root=root)
    _validate("create", res)
    assert res["action"] == "archived" and res["changed"] is True
    assert [(it["kind"], it["name"], it["version"]) for it in res["archive"]["items"]] == [("other", "nf-release-notes", "1.0.0")]
    assert [it["id"] for it in res["archive"]["items"]] == ["pai_01"] and len(res["added"]) == 1
    assert len(res["duplicates"]) == 1 and res["duplicates"][0]["archive_id"] == A_ID and res["duplicates"][0]["item_id"] == "pai_01"
    after = _tree(root)
    assert all(after[k] == v for k, v in tree0.items())
    assert pa.verify(root=root)["state"] == "valid"


# --------------------------------------------------------------------------- T10
def test_t10_verify_show_list_digests_and_empty_root(tmp_path: Path) -> None:
    root = _root(tmp_path, "t10")
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["verified"] is True and v["state"] == "valid" and v["scope"] == {"kind": "root"}
    assert v["counts"] == {"archives": 3, "valid": 3, "invalid": 0, "items": 6, "issues": 0}
    assert len(v["items"]) == 3
    assert all(e["kind"] == "archive" and e["state"] == "valid" and e["issues"] == [] and e["valid"] is True for e in v["items"])
    assert [e["id"] for e in v["items"]] == [A_ID, B_ID, C_ID]
    assert [e["archive_digest"] for e in v["items"]] == [P1["archive_digest"], P2["archive_digest"], P3["archive_digest"]]
    assert v["source_check"]["same"] == 6 and v["source_check"]["changed"] == 0 and v["source_check"]["missing"] == 0
    assert len(v["source_check"]["items"]) == 6 and all(r["status"] == "same" for r in v["source_check"]["items"])
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    vt = pa.verify(A_ID, root=root)
    _validate("verify", vt)
    assert vt["scope"] == {"kind": "archive", "archive_path": P1["archive_path"]}
    assert vt["counts"]["archives"] == 1 and vt["counts"]["items"] == 3 and vt["counts"]["valid"] == 1 and vt["state"] == "valid"
    assert len(vt["items"]) == 1 and vt["items"][0]["id"] == A_ID
    vt2 = pa.verify(P1["archive_path"], root=root)
    assert vt2["verify_digest"] == vt["verify_digest"]
    # show
    s = pa.show_archive(A_ID, root=root)
    _validate("show", s)
    assert s["state"] == "valid" and s["verified"] is True and s["issues"] == []
    assert s["id"] == A_ID and s["archive_digest"] == P1["archive_digest"] and s["archive"] == _load(root / P1["archive_path"])
    assert s["archive_path"] == P1["archive_path"]
    assert s["show_digest"] == digest({k: x for k, x in s.items() if k != "show_digest"})
    for w in (A_ID, "release-1.0.0 preservation pack", "human:alice", "core/nf-core@1.0.0",
              "protocol/nf-protocol@1.0.0", "lock/nf-lock@1.0.0", P1["archive_digest"], "verified=true"):
        assert w in s["human"], w
    # list
    l = pa.list_archives(root=root)
    _validate("list", l)
    total_bytes = sum(it["bytes"] for p in (P1, P2, P3) for it in p["items"])
    assert l["counts"] == {"archives": 3, "valid": 3, "invalid": 0, "items": 6, "bytes": total_bytes}
    rows = {r["id"]: r for r in l["archives"]}
    assert set(rows) == {A_ID, B_ID, C_ID} and all(r["valid"] and r["state"] == "valid" and r["issue_codes"] == [] for r in rows.values())
    assert rows[A_ID]["title"] == P1["title"] and rows[A_ID]["by"] == "human:alice" and rows[A_ID]["items"] == 3
    assert rows[A_ID]["bytes"] == sum(it["bytes"] for it in P1["items"]) and rows[A_ID]["archive_digest"] == P1["archive_digest"]
    assert rows[A_ID]["archive_path"] == P1["archive_path"]
    assert l["list_digest"] == digest({k: x for k, x in l.items() if k != "list_digest"})
    # 空 root：verify/list 合法空清单 exit0，不创建任何目录；缺目标→NF-PAR-002
    empty = tmp_path / "empty"
    empty.mkdir()
    ve = pa.verify(root=empty)
    _validate("verify", ve)
    assert ve["state"] == "valid" and ve["verified"] is True and ve["counts"] == {
        "archives": 0, "valid": 0, "invalid": 0, "items": 0, "issues": 0} and ve["items"] == []
    assert ve["source_check"] == {"items": [], "same": 0, "changed": 0, "missing": 0}
    le = pa.list_archives(root=empty)
    _validate("list", le)
    assert le["counts"] == {"archives": 0, "valid": 0, "invalid": 0, "items": 0, "bytes": 0} and le["archives"] == []
    assert list(empty.iterdir()) == []
    with pytest.raises(AppError) as ei:
        pa.show_archive("par_0000000000000000", root=empty)
    assert ei.value.code == "NF-PAR-002"
    with pytest.raises(AppError) as ei2:
        pa.verify("par_0000000000000000", root=empty)
    assert ei2.value.code == "NF-PAR-002"
    assert list(empty.iterdir()) == []


# --------------------------------------------------------------------------- T11
def test_t11_tampered_blob_manifest_missing_extra_bad_json_detected(tmp_path: Path) -> None:
    # a) blob 内容被改 → sha256/bytes 不符，verify invalid / show invalid / open 拒绝 / lookup 不信任
    root = _root(tmp_path, "a")
    a = _load(root / P1["archive_path"])
    blob = root / a["items"][0]["blob"]
    blob.write_bytes(blob.read_bytes() + b"X")
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["verified"] is False and v["state"] == "invalid" and v["counts"]["valid"] == 2 and v["counts"]["invalid"] == 1
    codes = _codes(v)
    assert "blob_bytes_mismatch" in codes and "blob_sha256_mismatch" in codes
    assert pa.failure_code(v) == "NF-PAR-003"
    s = pa.show_archive(A_ID, root=root)
    _validate("show", s)
    assert s["state"] == "invalid" and s["verified"] is False and s["issues"]
    assert {"blob_bytes_mismatch", "blob_sha256_mismatch"} <= set(_issue_codes(s))
    assert pa.failure_code(s) == "NF-PAR-003"
    with pytest.raises(AppError) as ei:
        pa.open_archive(A_ID, item="pai_01", root=root)
    assert ei.value.code == "NF-PAR-003"
    # b) manifest 字段被改（不重签）：archive_digest_mismatch + archive_id_mismatch
    root = _root(tmp_path, "b")
    p = root / P1["archive_path"]
    d = _load(p)
    d["title"] = "tampered title"
    p.write_bytes(canonical_bytes(d) + bytes([10]))
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and v["counts"]["invalid"] == 1
    assert {"archive_digest_mismatch", "archive_id_mismatch"} <= set(_codes(v))
    s = pa.show_archive(A_ID, root=root)
    _validate("show", s)
    assert s["state"] == "invalid" and s["verified"] is False and s["archive"]["title"] == "tampered title"
    assert {"archive_digest_mismatch", "archive_id_mismatch"} <= set(_issue_codes(s))
    # c) 删除 blob → blob_missing
    root = _root(tmp_path, "c")
    (root / P1["items"][1]["blob"]).unlink()
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and "blob_missing" in _codes(v)
    with pytest.raises(AppError) as ei:
        pa.open_archive(A_ID, item="pai_02", root=root)
    assert ei.value.code == "NF-PAR-003"
    # d) 档案 blob 目录里多出未引用文件 → unexpected_blob
    root = _root(tmp_path, "d")
    extra = root / "preservation-archives/blobs" / A_ID / "pai_99.bin"
    extra.write_bytes(b"extra bytes not in manifest")
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and "unexpected_blob" in _codes(v)
    s = pa.show_archive(A_ID, root=root)
    assert s["state"] == "invalid" and "unexpected_blob" in _issue_codes(s)
    # e) 非 canonical 字节（尾部多换行）→ archive_not_canonical
    root = _root(tmp_path, "e")
    p = root / P2["archive_path"]
    p.write_bytes(p.read_bytes() + bytes([10]))
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and _codes(v) == ["archive_not_canonical"]
    # f) 改 counts 并重写 canonical → counts 不一致 + digest 不一致
    root = _root(tmp_path, "f")
    p = root / P1["archive_path"]
    d = _load(p)
    d["counts"]["bytes"] = d["counts"]["bytes"] + 1
    p.write_bytes(canonical_bytes(d) + bytes([10]))
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and {"counts_bytes_mismatch", "archive_digest_mismatch"} <= set(_codes(v))
    # g) 文件名与 id 不符 → archive_filename_mismatch
    root = _root(tmp_path, "g")
    shutil.copy2(root / P1["archive_path"], root / "preservation-archives/par_0000000000000000.json")
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and "archive_filename_mismatch" in _codes(v)
    assert v["counts"]["archives"] == 4 and v["counts"]["valid"] == 3 and v["counts"]["invalid"] == 1
    # h) manifest 坏 JSON → root verify invalid archive_unparseable；list 标 invalid；show/verify 目标→NF-PAR-002/invalid
    root = _root(tmp_path, "h")
    p = root / P2["archive_path"]
    p.write_bytes(b"{not-json")
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and "archive_unparseable" in _codes(v) and v["counts"]["invalid"] == 1
    l = pa.list_archives(root=root)
    _validate("list", l)
    bad_row = next(r for r in l["archives"] if r["archive_path"] == P2["archive_path"])
    assert bad_row["id"] == "" and bad_row["state"] == "invalid" and bad_row["valid"] is False
    assert bad_row["issue_codes"] == ["archive_unparseable"]
    with pytest.raises(AppError) as ei:
        pa.show_archive(B_ID, root=root)
    assert ei.value.code == "NF-PAR-002"
    vt = pa.verify(B_ID, root=root)
    _validate("verify", vt)
    assert vt["state"] == "invalid" and "archive_unparseable" in _codes(vt)
    # i) schema 不符（多出未声明字段）：archive_schema_invalid；show 仍合法（archive 字段省略）
    root = _root(tmp_path, "i")
    p = root / P1["archive_path"]
    d = _load(p)
    d["unexpected"] = True
    p.write_bytes(canonical_bytes(d) + bytes([10]))
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and _codes(v) == ["archive_schema_invalid"]
    s = pa.show_archive(A_ID, root=root)
    _validate("show", s)
    assert s["state"] == "invalid" and "archive" not in s and _issue_codes(s) == ["archive_schema_invalid"]
    # 干净副本仍全部通过（无粘滞状态）
    root = _root(tmp_path, "clean")
    v = pa.verify(root=root)
    assert v["state"] == "valid" and v["verified"] is True


# --------------------------------------------------------------------------- T12
def test_t12_root_missing_manifest_orphan_blob_and_cross_archive_conflict(tmp_path: Path) -> None:
    # 删除 pack3 manifest 留下 blobs → root verify 报无法归属的 unexpected_blob，不静默
    root = _root(tmp_path, "orphan1")
    (root / P3["archive_path"]).unlink()
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and v["verified"] is False
    assert v["counts"]["archives"] == 2 and v["counts"]["valid"] == 2 and v["counts"]["invalid"] == 0
    assert v["counts"]["items"] == 5
    assert len(v["items"]) == 3 and v["items"][-1]["kind"] == "unexpected_blob"
    orphan = v["items"][-1]
    assert orphan["state"] == "invalid" and orphan["valid"] is False and orphan["path"] == "preservation-archives/blobs"
    assert orphan["issues"] and all(i["code"] == "unexpected_blob" for i in orphan["issues"])
    assert orphan["issues"][0]["path"] == P3["items"][0]["blob"]
    assert v["counts"]["issues"] == len(orphan["issues"])
    l = pa.list_archives(root=root)
    _validate("list", l)
    assert l["counts"]["archives"] == 2 and {r["id"] for r in l["archives"]} == {A_ID, B_ID}
    # 未知目录的游离 blob → 同样 unexpected_blob
    root = _root(tmp_path, "orphan2")
    stray = root / "preservation-archives/blobs/par_0000000000000000/stray.bin"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(b"stray")
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and len(v["items"]) == 4 and v["items"][-1]["kind"] == "unexpected_blob"
    assert [i["path"] for i in v["items"][-1]["issues"]] == ["preservation-archives/blobs/par_0000000000000000/stray.bin"]
    # 跨档案同 kind/name/version 不同 sha256（手工构造一份自洽的有效档案）→ version_digest_conflict
    root = _root(tmp_path, "conflict")
    conf = _load(root / P3["archive_path"])
    data = b"conflicting nf-core 2.1.0 bytes\n"
    conf["title"] = "conflicting duplicate version"
    conf["items"][0]["sha256"] = _sha(data)
    conf["items"][0]["bytes"] = len(data)
    conf["counts"]["bytes"] = len(data)
    nid = pa._archive_id(conf)
    assert nid != C_ID
    conf["id"] = nid
    conf["items"][0]["blob"] = pa._blob_rel(nid, "pai_01")
    conf["archive_digest"] = pa._archive_digest(conf)
    blob = root / conf["items"][0]["blob"]
    blob.parent.mkdir(parents=True, exist_ok=True)
    blob.write_bytes(data)
    newp = root / "preservation-archives" / (nid + ".json")
    newp.write_bytes(canonical_bytes(conf) + bytes([10]))
    # 两份档案各自文件级都自洽（没有单档 blob/digest 错误）
    assert pa._verify_archive_doc(root, conf, raw=newp.read_bytes(), filename_id=nid, check_extra=True) == []
    single = pa.verify(C_ID, root=root)
    assert single["state"] == "valid"
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and v["verified"] is False
    assert v["counts"]["archives"] == 4 and v["counts"]["valid"] == 2 and v["counts"]["invalid"] == 2
    clash = [e for e in v["items"] if any(i["code"] == "version_digest_conflict" for i in e["issues"])]
    assert len(clash) == 2 and {e["id"] for e in clash} == {C_ID, nid}
    assert all(e["state"] == "invalid" and e["valid"] is False for e in clash)
    # 改源只影响 source_check，不使有效档案 invalid
    root = _root(tmp_path, "drift")
    (root / P1["items"][0]["path"]).write_bytes(b"drifted source bytes\n")
    v = pa.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "valid" and v["verified"] is True
    assert v["source_check"]["changed"] == 1 and v["source_check"]["same"] == 5 and v["source_check"]["missing"] == 0
    drifted = [r for r in v["source_check"]["items"] if r["status"] == "changed"]
    assert len(drifted) == 1 and drifted[0]["item_id"] == "pai_01" and drifted[0]["current_sha256"] == _sha(b"drifted source bytes\n")
    assert drifted[0]["current_bytes"] == len(b"drifted source bytes\n")


# --------------------------------------------------------------------------- T13
def test_t13_cli_errors_codes_human_json_and_root_placement(tmp_path: Path) -> None:
    fresh = tmp_path / "cli"
    shutil.copytree(ROOT_FX / "preservation-sources", fresh / "preservation-sources")
    create_args = ["preservation-archive", "create",
                   "--source", "preservation-sources/core/nf_core_v1.py", "--kind", "core", "--name", "nf-core", "--version", "1.0.0",
                   "--source", "preservation-sources/protocol/nf_protocol_v1.md", "--kind", "protocol", "--name", "nf-protocol", "--version", "1.0.0",
                   "--source", "preservation-sources/locks/nf_lock_v1.json", "--kind", "lock", "--name", "nf-lock", "--version", "1.0.0",
                   "--title", P1["title"], "--by", "human:alice", "--at", EX["at"], "--root", str(fresh)]
    r, env = _run(*create_args)
    assert r.returncode == 0, (r.stderr[:500], r.stdout[:500])
    res = env["result"]
    _validate("create", res)
    assert env["ok"] is True and env["exit"] == 0 and res["id"] == A_ID and res["changed"] is True
    assert (fresh / P1["archive_path"]).read_bytes() == (ROOT_FX / P1["archive_path"]).read_bytes()
    tree1 = _tree(fresh)
    # 同参重复 create → exit0 unchanged，零写
    r, env = _run(*create_args)
    assert r.returncode == 0 and env["result"]["changed"] is False and env["result"]["action"] == "unchanged"
    assert env["result"]["id"] == A_ID and _tree(fresh) == tree1
    # CLI 冲突 → exit1 NF-PAR-004 零写
    alt = fresh / "preservation-sources/core/nf_core_bad.py"
    alt.write_bytes(b'VERSION = "1.0.0-bad"\n')
    r, env = _run("preservation-archive", "add", "--kind", "core", "--name", "nf-core", "--version", "1.0.0",
                  "--source", "preservation-sources/core/nf_core_bad.py", "--root", str(fresh))
    assert r.returncode == 1 and env["exit"] == 1 and env["ok"] is False and env["error"]["code"] == "NF-PAR-004"
    assert _tree(fresh) == tree1
    # lookup 命中 / 缺失均 exit0；缺失带 reason + available_versions
    r, env = _run("preservation-archive", "lookup", "--kind", "core", "--name", "nf-core", "--version", "1.0.0", "--root", str(fresh))
    assert r.returncode == 0 and env["result"]["found"] is True and env["result"]["archive"]["id"] == A_ID
    _validate("lookup", env["result"])
    r, env = _run("preservation-archive", "lookup", "--kind", "core", "--name", "nf-core", "--version", "9.9.9", "--root", str(fresh))
    assert r.returncode == 0 and env["ok"] is True and env["exit"] == 0
    lk = env["result"]
    _validate("lookup", lk)
    assert lk["found"] is False and lk["reason"] == "missing_version" and lk["available_versions"] == ["1.0.0"]
    h = run_cli("preservation-archive", "lookup", "--kind", "core", "--name", "nf-core", "--version", "9.9.9", "--root", str(fresh))
    assert h.returncode == 0 and "reason=missing_version" in h.stdout and "available_versions=1.0.0" in h.stdout
    h = run_cli("preservation-archive", "lookup", "--kind", "dataset", "--root", str(fresh))
    assert h.returncode == 0 and "reason=missing_kind" in h.stdout and "available_kinds=core, lock, protocol" in h.stdout
    # open：JSON 与 human 同源，返回归档旧内容/bytes/hash
    r, env = _run("preservation-archive", "open", A_ID, "pai_01", "--root", str(fresh))
    assert r.returncode == 0 and env["result"]["text"].encode("utf-8") == (ROOT_FX / P1["items"][0]["path"]).read_bytes()
    assert env["result"]["sha256"] == P1["items"][0]["sha256"] and env["result"]["bytes"] == P1["items"][0]["bytes"]
    _validate("open", env["result"])
    h = run_cli("preservation-archive", "open", A_ID, "pai_01", "--root", str(fresh))
    assert h.returncode == 0 and "NF Core v1.0.0" in h.stdout and "归档内容开始" in h.stdout and "open_digest=" in h.stdout
    # show / list / verify：human + JSON envelope；--root 可放在子命令前或后
    r, env = _run("preservation-archive", "show", A_ID, "--root", str(fresh))
    assert r.returncode == 0 and env["result"]["state"] == "valid" and env["result"]["verified"] is True
    _validate("show", env["result"])
    h = run_cli("preservation-archive", "show", A_ID, "--root", str(fresh))
    assert h.returncode == 0 and "长期复现档案 " + A_ID in h.stdout and "show_digest=" in h.stdout and "verified=true" in h.stdout
    r = run_cli("preservation-archive", "--root", str(fresh), "list", "--json")
    env = r.envelope()
    assert r.returncode == 0 and env["result"]["counts"]["archives"] == 1 and env["result"]["counts"]["items"] == 3
    _validate("list", env["result"])
    r, env = _run("preservation-archive", "verify", "--root", str(fresh))
    assert r.returncode == 0 and env["result"]["state"] == "valid" and env["result"]["verified"] is True
    _validate("verify", env["result"])
    # 错误码与 human 错误输出
    r, env = _run("preservation-archive", "show", "par_0000000000000000", "--root", str(fresh))
    assert r.returncode == 2 and env["error"]["code"] == "NF-PAR-002" and env["error"]["fix"]
    h = run_cli("preservation-archive", "show", "par_0000000000000000", "--root", str(fresh))
    assert h.returncode == 2 and "NF-PAR-002" in h.stderr
    r, env = _run("preservation-archive", "open", A_ID, "--root", str(fresh))
    assert r.returncode == 1 and env["error"]["code"] == "NF-PAR-001"
    r, env = _run("preservation-archive", "open", A_ID, "pai_99", "--root", str(fresh))
    assert r.returncode == 2 and env["error"]["code"] == "NF-PAR-002"
    r, env = _run("preservation-archive", "lookup", "--root", str(fresh))
    assert r.returncode == 1 and env["error"]["code"] == "NF-PAR-001"
    r, env = _run("preservation-archive", "verify", "par_0000000000000000", "--root", str(fresh))
    assert r.returncode == 2 and env["error"]["code"] == "NF-PAR-002"
    r, env = _run("preservation-archive", "add", "--kind", "core", "--name", "nf-core", "--version", "1.0.0",
                  "--source", "preservation-sources/core/missing.py", "--root", str(fresh))
    assert r.returncode == 2 and env["error"]["code"] == "NF-PAR-002"
    r, env = _run("preservation-archive", "create", "--source", "preservation-sources/core/nf_core_v1.py",
                  "--kind", "bogus", "--name", "nf-core", "--version", "9.0.0", "--root", str(fresh))
    assert r.returncode == 1 and env["error"]["code"] == "NF-PAR-001"
    # CLI verify 发现篡改 → exit3 NF-PAR-003，envelope 带完整 invalid 报告
    blob = fresh / P1["items"][0]["blob"]
    blob.write_bytes(blob.read_bytes() + b"tamper")
    r, env = _run("preservation-archive", "verify", "--root", str(fresh))
    assert r.returncode == 3 and env["ok"] is False and env["error"]["code"] == "NF-PAR-003"
    assert env["result"]["state"] == "invalid" and "blob_sha256_mismatch" in _codes(env["result"])
    _validate("verify", env["result"])
    r, env = _run("preservation-archive", "show", A_ID, "--root", str(fresh))
    assert r.returncode == 3 and env["error"]["code"] == "NF-PAR-003" and env["result"]["state"] == "invalid"


# --------------------------------------------------------------------------- T14
def test_t14_perf_hygiene_regression_and_fourteen_tests(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _root(tmp_path, "t14")
    t0 = time.perf_counter()
    for i in range(3):
        name = "nf_core_v9" + str(i) + ".py"
        src = root / "preservation-sources/core" / name
        body = ("VERSION = \"9.0." + str(i) + "\"\n").encode("utf-8")
        src.write_bytes(body)
        res = pa.archive([{"kind": "core", "name": "nf-core", "version": "9.0." + str(i),
                           "source": "preservation-sources/core/" + name}],
                         title="perf pack " + str(i), by="human:perf",
                         at="2026-12-19T13:0" + str(i) + ":00Z", root=root)
        assert res["changed"] is True and len(res["added"]) == 1
        lk = pa.lookup_archive(kind="core", name="nf-core", version="9.0." + str(i), root=root)
        assert lk["found"] is True and lk["archive"]["id"] == res["id"]
        op = pa.open_archive(res["id"], root=root)
        assert op["bytes"] == len(body) and op["text"].encode("utf-8") == body
    for _ in range(2):
        v = pa.verify(root=root)
        assert v["state"] == "valid" and v["counts"]["archives"] == 6 and v["counts"]["items"] == 9
        l = pa.list_archives(root=root)
        assert l["counts"]["archives"] == 6 and l["counts"]["valid"] == 6
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_51_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # 新写/改的文本文件：无 BOM、无 CR、LF 结尾
    rels = ["app/cli/nf_app/preservation_archive.py", "app/cli/nf_app/commands/preservation_archive_cmd.py",
            "app/tests/test_v7_51_e2e.py", "app/docs/CLI.md", "app/schema/error_codes.json",
            ".nf-logs/plans/2026-12-15_V7-51_LONG_TERM_PRESERVATION_ARCHIVE_TOP_BENCHMARK.md"]
    for rel in rels:
        data = (REPO / rel).read_bytes()
        assert not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data, rel
        assert data.endswith(bytes([10])), rel
    fixtures = list(SCHEMA_ROOT.glob("*.json")) + [FX / "examples.json"] + [q for q in ROOT_FX.rglob("*") if q.is_file()]
    assert len(fixtures) > 15
    for p in fixtures:
        data = p.read_bytes()
        assert not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data, p
        assert data.endswith(bytes([10])), p
    # 回归：V7-49 证据快照与 V7-50 装配说明报告 fixture 仍通过各自校验
    es_root = REPO / "app" / "fixtures" / "evidence_snapshot" / "root"
    ss = es.show_snapshot("evs_7b85ed8bb065941f", root=es_root)
    assert ss["state"] == "valid" and ss["verified"] is True
    vr = ar.verify(root=REPO / "app" / "fixtures" / "assembly_report" / "root")
    assert vr["state"] == "current" and vr["verified"] is True
    # 本文件恰好 14 道 test_
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(names) == 14 and len(set(names)) == 14
    assert "MCP/Studio 如实未做" in CLI_DOC.read_text(encoding="utf-8")
    perf_gate.enforce(perf_results)

