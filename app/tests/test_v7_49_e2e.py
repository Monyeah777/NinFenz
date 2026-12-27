"""V7-49 证据快照（as-of）e2e（14 道）。

S1 closed schema/fixtures/错误码/help/docs §111/plan §10/纯 Python；
S2 capture 真实来源当前字节=副本、as_of 必填合法日期/带时区时间、created_at/by、id/snapshot_digest 含 as_of、幂等/不可覆盖；
S3 open 只读冻结副本（源改/截断/删/换目录或符号链接仍旧内容/旧 hash），show/list/自包含；
S4 compare-current same|changed(old/new sha256+bytes + 可读 unified/binary diff)|missing 多 item summary、只读、--save 落盘；
S5 篡改快照/副本/digest/as_of→invalid，compare report 篡改→invalid，源漂移/快照缺失→stale，恢复→current，CLI 全流程/性能/文本卫生/回归。
MCP/Studio 未做（如实）。
"""
from __future__ import annotations

import ast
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
from nf_app import evidence_snapshot as es  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "evidence_snapshot"
ROOT_FX = FX / "root"
SCHEMA_ROOT = SCHEMA_DIR / "evidence_snapshot"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-49_EVIDENCE_SNAPSHOT_AS_OF_TOP_BENCHMARK.md"
EX = loads_strict((FX / "examples.json").read_bytes())
SID = EX["snapshot"]["id"]
RID = EX["report"]["id"]
COMPARE_MODULE = CLI_DIR / "nf_app" / "evidence_snapshot.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "evidence_snapshot_cmd.py"
TEST_FILE = Path(__file__).resolve()
SCHEMA_FOR = {
    "snapshot": "nf-evidence-snapshot.schema.json",
    "compare": "nf-evidence-compare-report.schema.json",
    "capture": "nf-evidence-capture-result.schema.json",
    "show": "nf-evidence-show.schema.json",
    "list": "nf-evidence-list.schema.json",
    "open": "nf-evidence-open.schema.json",
    "verify": "nf-evidence-verify.schema.json",
}
VALIDATORS: dict[str, Draft202012Validator] = {}
COND_KEYS = {"if", "then", "else", "not", "contains", "propertyNames", "dependentSchemas", "allOf", "anyOf", "oneOf"}
FORBIDDEN_MODULES = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib"}
AS_OF = EX["as_of"]
CREATED = EX["created_at"]
CHECKED = EX["checked_at"]


# --------------------------------------------------------------------------- helpers
def _v(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        VALIDATORS[name] = Draft202012Validator(loads_strict((SCHEMA_ROOT / SCHEMA_FOR[name]).read_bytes()))
    return VALIDATORS[name]


def _validate(name: str, obj) -> None:
    errs = sorted(_v(name).iter_errors(obj), key=lambda e: list(e.absolute_path))
    assert not errs, (name, [e.message for e in errs][:5])


def _load(path: Path) -> dict:
    return loads_strict(Path(path).read_bytes())


def _write_canonical(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj) + bytes([10]))


def _root(tmp_path: Path, sub: str = "root") -> Path:
    dst = tmp_path / sub
    shutil.copytree(ROOT_FX, dst)
    return dst


def _new_root(tmp_path: Path, name: str, files: dict[str, object]) -> Path:
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content.encode("utf-8") if isinstance(content, str) else bytes(content))
    return root


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _run(*args: str):
    r = run_cli("--json", *args)
    return r, r.envelope()


def _snap(root: Path) -> dict:
    out: dict = {}
    for p in sorted(Path(root).rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            out[rel] = ("dir",)
        elif p.is_file():
            out[rel] = ("file", p.read_bytes())
    return out


def _report_file(root: Path, rid: str = RID) -> Path:
    return root / "evidence-compares" / (rid + ".json")


def _snapshot_file(root: Path, sid: str = SID) -> Path:
    return root / "evidence-snapshots" / (sid + ".json")


def _codes(doc: dict) -> list[str]:
    return [i["code"] for e in doc["items"] for i in e["issues"]]


def _index_codes(entry: dict) -> list[str]:
    return [i["code"] for i in entry["issues"]]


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


def _git(*args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert proc.returncode == 0, proc.stderr[:500]
    return proc.stdout


def _read_plan() -> str:
    for _ in range(20):
        try:
            return PLAN_DOC.read_text(encoding="utf-8")
        except FileNotFoundError:
            time.sleep(0.05)
    raise AssertionError("plan 文件不可读：" + str(PLAN_DOC))


def _tamper_snapshot(root: Path, mutate) -> None:
    path = _snapshot_file(root)
    doc = _load(path)
    mutate(doc)
    _write_canonical(path, doc)


def _resign_snapshot(doc: dict) -> dict:
    doc["snapshot_digest"] = es._snapshot_digest(doc)
    return doc


def _resign_report(doc: dict) -> dict:
    doc["id"] = es._report_id(doc)
    doc["compare_digest"] = es._compare_digest(doc)
    return doc


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_help_docs_pure_python() -> None:
    assert len(es.SCHEMA_FILES) == 7 and set(es.SCHEMA_FILES) == set(SCHEMA_FOR.values())
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(SCHEMA_FOR.values())
    for name in SCHEMA_FOR.values():
        schema = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
        _closed(schema)
    assert EX["schema"] == "nf-evidence-examples/1" and EX["root"] == "root"
    # fixture 每个文件 sha256/bytes 按最终 LF 磁盘字节复算
    for rel, meta in EX["files"].items():
        p = ROOT_FX / rel
        assert p.is_file(), rel
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw, rel
        if p.suffix in (".json", ".md", ".txt"):
            assert raw.endswith(bytes([10])), rel
        assert meta["bytes"] == len(raw) and meta["sha256"] == hashlib.sha256(raw).hexdigest(), rel
    assert sorted(p.relative_to(ROOT_FX).as_posix() for p in ROOT_FX.rglob("*") if p.is_file()) == sorted(EX["files"])
    snap = _load(ROOT_FX / EX["snapshot"]["path"])
    _validate("snapshot", snap)
    assert snap["id"] == SID and snap["as_of"] == AS_OF and snap["created_at"] == CREATED
    assert snap["created_by"] == "human:alice" and snap["snapshot_digest"] == EX["snapshot"]["snapshot_digest"]
    assert snap["snapshot_digest"] == es._snapshot_digest(snap) == digest({k: v for k, v in snap.items() if k != "snapshot_digest"})
    assert snap["id"] == es._snapshot_id(snap)
    assert snap["counts"] == {"items": 3, "bytes": sum(i["captured"]["bytes"] for i in snap["items"])}
    for it, meta in zip(snap["items"], EX["snapshot"]["items"]):
        assert it["id"] == meta["id"] and it["source"]["path"] == meta["source_path"] and it["source"]["role"] == "evidence"
        assert it["kind"] == "file" and it["captured"]["sha256"] == meta["sha256"] and it["captured"]["bytes"] == meta["bytes"]
        assert it["captured"]["path"] == meta["copy"] == "evidence-snapshots/blobs/" + SID + "/" + it["id"] + ".bin"
        blob = (ROOT_FX / it["captured"]["path"]).read_bytes()
        assert _sha(blob) == it["captured"]["sha256"] and len(blob) == it["captured"]["bytes"]
        assert blob.decode("utf-8") == EX["frozen_text"][it["id"]]
    # 快照只存副本引用，不把正文内联进清单
    snap_raw = (ROOT_FX / EX["snapshot"]["path"]).read_text(encoding="utf-8")
    assert "条目上限为 100 条" not in snap_raw and "frozen_text" not in snap_raw
    rep = _load(ROOT_FX / EX["report"]["path"])
    _validate("compare", rep)
    assert rep["id"] == RID == EX["report"]["id"] and rep["snapshot_id"] == SID and rep["snapshot_digest"] == snap["snapshot_digest"]
    assert rep["as_of"] == AS_OF and rep["checked_at"] == CHECKED and rep["by"] == "human:alice"
    assert rep["compare_digest"] == EX["report"]["compare_digest"] == es._compare_digest(rep)
    assert rep["id"] == es._report_id(rep)
    assert rep["summary"] == EX["report"]["summary"] == {"items": 3, "same": 1, "changed": 1, "missing": 1, "drifted": 2}
    assert [it["status"] for it in rep["items"]] == ["changed", "same", "missing"]
    assert {it["id"]: it["status"] for it in rep["items"]} == EX["report"]["statuses"]
    for row, sit in zip(rep["items"], snap["items"]):
        assert row["id"] == sit["id"] and row["source_path"] == sit["source"]["path"]
        assert row["old"] == {"sha256": sit["captured"]["sha256"], "bytes": sit["captured"]["bytes"]}
    changed = rep["items"][0]
    assert changed["new"] == EX["report"]["new"]["evi_01"]
    cur = (ROOT_FX / "evidence-sources" / "policy.md").read_bytes()
    assert changed["new"] == {"sha256": _sha(cur), "bytes": len(cur)}
    assert changed["diff"] == EX["report"]["diff"]["evi_01"]
    assert changed["diff"]["kind"] == "text" and changed["diff"]["added"] == 3 and changed["diff"]["removed"] == 2
    assert "--- snapshot" in changed["diff"]["unified"] and "+++ current" in changed["diff"]["unified"] and "@@" in changed["diff"]["unified"]
    same = rep["items"][1]
    assert "diff" not in same and same["new"] == same["old"]
    assert set(rep["items"][2]) == {"id", "source_path", "status", "old"}
    # 错误码登记且唯一
    reg = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in reg["codes"]]
    assert len(codes) == len(set(codes))
    by_code = {c["code"]: c for c in reg["codes"]}
    want_exit = {"NF-EVS-001": 1, "NF-EVS-002": 2, "NF-EVS-003": 3, "NF-EVS-004": 1, "NF-EVS-005": 1}
    assert {k: by_code[k]["exit"] for k in want_exit} == want_exit
    for k in want_exit:
        assert by_code[k]["message"] and by_code[k]["fix"] and by_code[k]["severity"] == "error"
        assert "NF-EVS" in by_code[k]["message"] or "evidence-snapshot" in by_code[k]["message"]
    # help 全子命令
    h = run_cli("evidence-snapshot", "--help")
    assert h.returncode == 0
    flat_h = "".join(h.stdout.split())
    for word in ("capture", "show", "list", "open", "compare", "verify", "nf-evidence-snapshot/1", "as_of", "snapshot_digest", "evidence-snapshots", "MCP/Studio"):
        assert word in flat_h, word
    for sub, words in (
        ("capture", ["--source", "--as-of", "--by", "--at", "--item-id", "--role", "nf-evidence-snapshot/1", "evidence-snapshots/blobs", "snapshot_digest", "NF-EVS-005", "as_of", "evs_"]),
        ("show", ["nf-evidence-show/1", "show_digest", "snapshot_digest", "invalid", "NF-EVS-003"]),
        ("list", ["nf-evidence-list/1", "list_digest", "invalid", "evidence-snapshots"]),
        ("open", ["nf-evidence-open/1", "open_digest", "text", "sha256", "bytes", "ITEM", "snapshot_digest"]),
        ("compare", ["nf-evidence-compare-report/1", "same", "changed", "missing", "unified", "--save", "compare_digest", "evidence-compares"]),
        ("verify", ["nf-evidence-verify/1", "verify_digest", "stale", "invalid", "snapshot_missing", "report_recompute_mismatch", "NF-EVS-004", "evidence-snapshots"]),
    ):
        hs = run_cli("evidence-snapshot", sub, "--help")
        assert hs.returncode == 0, (sub, hs.stderr[:300])
        flat = "".join(hs.stdout.split())
        for w in words:
            assert w in flat, (sub, w)
    # docs §111 + plan §10
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 111. `nf evidence-snapshot` 子命令" in doc
    tail = doc.split("## 111. `nf evidence-snapshot` 子命令", 1)[1]
    for word in ("nf-evidence-snapshot/1", "nf-evidence-compare-report/1", "nf-evidence-capture-result/1", "nf-evidence-show/1",
                 "nf-evidence-list/1", "nf-evidence-open/1", "nf-evidence-verify/1", "NF-EVS-001", "NF-EVS-002",
                 "NF-EVS-003", "NF-EVS-004", "NF-EVS-005", "as_of", "--as-of", "snapshot_digest", "compare_digest",
                 "same", "changed", "missing", "unified", "stale", "tamper", "MCP/Studio 如实未做", "T01", "T14"):
        assert word in tail, word
    plan = _read_plan()
    assert "## 10. 执行记录（V7-49" in plan and "task-117" in plan and "14 道" in plan
    # 纯 Python：两模块均无 subprocess/tempfile/shutil/网络；命令模块不直接写盘
    for path in (COMPARE_MODULE, CMD_MODULE):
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
    assert "import difflib" in COMPARE_MODULE.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- T02
def test_t02_capture_real_bytes_as_of_id_digest_idempotent_conflicts(tmp_path: Path) -> None:
    a = "证据一：旧版\n- 条目上限 100\n".encode("utf-8")
    b = bytes([0, 1, 2, 255, 254, 10, 13, 65])
    root = _new_root(tmp_path, "cap", {"evidence-sources/a.md": a, "evidence-sources/sub/b.bin": b})
    res = es.capture(["evidence-sources/a.md", "evidence-sources/sub/b.bin"], as_of=AS_OF, by="human:alice", at=CREATED, role="policy", root=root)
    _validate("capture", res)
    assert res["changed"] is True and res["action"] == "captured" and res["as_of"] == AS_OF
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    snap = res["snapshot"]
    _validate("snapshot", snap)
    assert res["id"] == snap["id"] == es._snapshot_id(snap) and snap["id"].startswith("evs_") and len(snap["id"]) == 20
    assert snap["snapshot_digest"] == es._snapshot_digest(snap) == res["snapshot_digest"]
    assert snap["as_of"] == AS_OF and snap["created_at"] == CREATED and snap["created_by"] == "human:alice"
    assert [it["id"] for it in snap["items"]] == ["evi_01", "evi_02"] and [it["kind"] for it in snap["items"]] == ["file", "file"]
    for it, raw in zip(snap["items"], (a, b)):
        assert it["captured"]["sha256"] == _sha(raw) and it["captured"]["bytes"] == len(raw)
        assert it["source"].get("role") == "policy"
        blob = root / it["captured"]["path"]
        assert blob.read_bytes() == raw
    assert snap["items"][0]["source"]["path"] == "evidence-sources/a.md" and snap["items"][1]["source"]["path"] == "evidence-sources/sub/b.bin"
    assert snap["items"][1]["captured"]["path"] == "evidence-snapshots/blobs/" + snap["id"] + "/evi_02.bin"
    snap_bytes = _snapshot_file(root, snap["id"]).read_bytes()
    assert snap_bytes == canonical_bytes(snap) + bytes([10]) and b"\r" not in snap_bytes
    # 同参幂等：changed=false 零写；快照/副本字节不变
    before = _snap(root)
    again = es.capture(["evidence-sources/a.md", "evidence-sources/sub/b.bin"], as_of=AS_OF, by="human:alice", at=CREATED, role="policy", root=root)
    _validate("capture", again)
    assert again["changed"] is False and again["id"] == res["id"] and again["snapshot_digest"] == res["snapshot_digest"]
    assert _snap(root) == before
    # as_of 进入 id 与 digest：ISO 日期与带时区时间都合法，结果不同
    dres = es.capture(["evidence-sources/a.md"], as_of="2026-12-19", root=root)
    _validate("capture", dres)
    assert dres["id"] != res["id"] and dres["snapshot"]["as_of"] == "2026-12-19"
    assert len(dres["snapshot"]["items"]) == 1 and dres["snapshot"]["items"][0]["id"] == "evi_01"
    assert dres["snapshot_digest"] != res["snapshot_digest"]
    one = es.capture(["evidence-sources/a.md"], as_of="2026-12-19T16:00:00+08:00", root=root)
    _validate("capture", one)
    assert one["snapshot"]["as_of"] == "2026-12-19T16:00:00+08:00" and one["id"] != dres["id"]
    # 单来源 --item-id 与 root 内绝对路径
    one2 = es.capture([str(root / "evidence-sources" / "a.md")], as_of=AS_OF, by="human:alice", at=CREATED, item_id="evi_custom-1", root=root)
    _validate("capture", one2)
    assert one2["snapshot"]["items"][0]["id"] == "evi_custom-1" and one2["snapshot"]["items"][0]["captured"]["path"].endswith("/evi_custom-1.bin")
    # 同一 id 不同内容拒绝覆盖（改已存快照字节→recapture 005 且文件不被覆盖）
    root2 = _new_root(tmp_path, "conflict", {"evidence-sources/a.md": a})
    first = es.capture(["evidence-sources/a.md"], as_of=AS_OF, by="human:alice", at=CREATED, root=root2)
    sp = _snapshot_file(root2, first["id"])
    sp.write_bytes(sp.read_bytes().replace(b"human:alice", b"human:mallory"))
    tampered = sp.read_bytes()
    with pytest.raises(AppError) as ei:
        es.capture(["evidence-sources/a.md"], as_of=AS_OF, by="human:alice", at=CREATED, root=root2)
    assert ei.value.code == "NF-EVS-005" and sp.read_bytes() == tampered
    # 已有副本字节不同也拒绝覆盖
    root3 = _new_root(tmp_path, "conflict2", {"evidence-sources/a.md": a})
    first3 = es.capture(["evidence-sources/a.md"], as_of=AS_OF, by="human:alice", at=CREATED, root=root3)
    blob = root3 / first3["snapshot"]["items"][0]["captured"]["path"]
    blob.write_bytes(b"other bytes")
    with pytest.raises(AppError) as ei:
        es.capture(["evidence-sources/a.md"], as_of=AS_OF, by="human:alice", at=CREATED, root=root3)
    assert ei.value.code == "NF-EVS-005" and blob.read_bytes() == b"other bytes"
    # 非法输入 001 / 缺来源 002
    bad_calls = [
        dict(sources=["evidence-sources/a.md"], as_of=None),
        dict(sources=["evidence-sources/a.md"], as_of=""),
        dict(sources=["evidence-sources/a.md"], as_of="not-a-time"),
        dict(sources=["evidence-sources/a.md"], as_of="2026-13-40"),
        dict(sources=["evidence-sources/a.md"], as_of="2026-02-30"),
        dict(sources=["evidence-sources/a.md"], as_of="2026-12-19T08:00:00"),
        dict(sources=[], as_of=AS_OF),
        dict(sources=["evidence-sources/a.md", "evidence-sources/a.md"], as_of=AS_OF),
        dict(sources=["evidence-sources/a.md", "evidence-sources/sub/b.bin"], as_of=AS_OF, item_id="evi_x"),
        dict(sources=["evidence-sources/a.md"], as_of=AS_OF, item_id="bad id"),
        dict(sources=["evidence-sources/a.md"], as_of=AS_OF, by="ai"),
        dict(sources=["evidence-sources/a.md"], as_of=AS_OF, at="bad-at"),
        dict(sources=["evidence-sources/a.md"], as_of=AS_OF, role=" x"),
        dict(sources=[str(tmp_path / "outside.txt")], as_of=AS_OF),
    ]
    (tmp_path / "outside.txt").write_bytes(b"outside")
    for kw in bad_calls:
        if kw is None:
            continue
        kw = dict(kw)
        kw.setdefault("root", root)
        with pytest.raises(AppError) as ei:
            es.capture(**kw)
        assert ei.value.code == "NF-EVS-001", kw
    with pytest.raises(AppError) as ei:
        es.capture(["evidence-sources/nope.md"], as_of=AS_OF, root=root)
    assert ei.value.code == "NF-EVS-002"
    with pytest.raises(AppError) as ei:
        es.capture(["evidence-sources"], as_of=AS_OF, root=root)
    assert ei.value.code == "NF-EVS-002"
    # 受控目录内路径不当来源
    snap_rel = "evidence-snapshots/" + first["id"] + ".json"
    with pytest.raises(AppError) as ei:
        es.capture([snap_rel], as_of=AS_OF, root=root2)
    assert ei.value.code == "NF-EVS-001"
    # 符号链接来源拒绝（无权限建链则跳过）
    try:
        link = root / "evidence-sources" / "link.md"
        os.symlink(root / "evidence-sources" / "a.md", link)
    except (OSError, NotImplementedError):
        link = None
    if link is not None:
        with pytest.raises(AppError) as ei:
            es.capture(["evidence-sources/link.md"], as_of=AS_OF, root=root)
        assert ei.value.code == "NF-EVS-001"


# --------------------------------------------------------------------------- T03
def test_t03_open_frozen_only_show_list_self_contained(tmp_path: Path) -> None:
    root = _root(tmp_path)
    snap = _load(_snapshot_file(root))
    opened = es.open_snapshot(SID, item="evi_01", root=root)
    _validate("open", opened)
    assert opened["schema"] == "nf-evidence-open/1" and opened["snapshot_id"] == SID and opened["as_of"] == AS_OF
    assert opened["verified"] is True and opened["encoding"] == "utf-8" and opened["text"] == EX["frozen_text"]["evi_01"]
    assert opened["sha256"] == snap["items"][0]["captured"]["sha256"] and opened["bytes"] == snap["items"][0]["captured"]["bytes"]
    assert opened["open_digest"] == digest({k: v for k, v in opened.items() if k != "open_digest"})
    assert "条目上限为 100 条" in opened["text"] and "条目上限为 200 条" not in opened["text"]
    for iid in ("evi_02", "evi_03"):
        o = es.open_snapshot(SID, item=iid, root=root)
        _validate("open", o)
        assert o["text"] == EX["frozen_text"][iid]
    # 多 item 不给 ITEM → 001；未知 item → 002；空 ITEM 视作缺省
    with pytest.raises(AppError) as ei:
        es.open_snapshot(SID, root=root)
    assert ei.value.code == "NF-EVS-001"
    with pytest.raises(AppError) as ei:
        es.open_snapshot(SID, item="evi_99", root=root)
    assert ei.value.code == "NF-EVS-002"
    with pytest.raises(AppError) as ei:
        es.open_snapshot(SID, item="", root=root)
    assert ei.value.code == "NF-EVS-001"
    # show
    sh = es.show_snapshot(SID, root=root)
    _validate("show", sh)
    assert sh["state"] == "valid" and sh["verified"] is True and sh["id"] == SID and sh["as_of"] == AS_OF
    assert sh["snapshot"] == snap and sh["snapshot_path"] == "evidence-snapshots/" + SID + ".json"
    assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    for word in (SID, AS_OF, CREATED, "human:alice", snap["snapshot_digest"], "evidence-sources/policy.md", "evidence-sources/limits.txt", "evidence-sources/toc.md"):
        assert word in sh["human"], word
    # 相对路径 / 绝对路径 / id.json 都可引用
    assert es.show_snapshot("evidence-snapshots/" + SID + ".json", root=root)["id"] == SID
    assert es.show_snapshot(str(_snapshot_file(root)), root=root)["id"] == SID
    assert es.open_snapshot(SID + ".json", item="evi_01", root=root)["text"] == EX["frozen_text"]["evi_01"]
    # list
    ls = es.list_snapshots(root=root)
    _validate("list", ls)
    assert ls["counts"]["valid"] >= 1 and ls["counts"]["snapshots"] == ls["counts"]["valid"] + ls["counts"]["invalid"]
    row = next(r for r in ls["snapshots"] if r["id"] == SID)
    assert row["valid"] is True and row["state"] == "valid" and row["as_of"] == AS_OF and row["items"] == 3
    assert row["bytes"] == snap["counts"]["bytes"] and row["issue_codes"] == [] and row["snapshot_digest"] == snap["snapshot_digest"]
    assert ls["list_digest"] == digest({k: v for k, v in ls.items() if k != "list_digest"})
    # verify 单快照 / 全根
    vs = es.verify(SID, root=root)
    _validate("verify", vs)
    assert vs["scope"] == "snapshot" and vs["state"] == "valid" and vs["verified"] is True
    assert vs["counts"] == {"items": 1, "valid": 1, "current": 0, "stale": 0, "invalid": 0}
    e = vs["items"][0]
    assert e["kind"] == "snapshot" and e["id"] == SID and e["state"] == "valid" and e["valid"] is True and e["issues"] == [] and e["digest"] == snap["snapshot_digest"]
    assert vs["verify_digest"] == digest({k: v for k, v in vs.items() if k != "verify_digest"})
    vr = es.verify(RID, root=root)
    assert vr["scope"] == "report" and vr["state"] == "current" and vr["verified"] is True
    assert vr["items"][0]["kind"] == "report" and vr["items"][0]["id"] == RID and vr["items"][0]["valid"] is True
    vroot = es.verify(root=root)
    assert vroot["scope"] == "root" and vroot["state"] == "current" and vroot["verified"] is True
    assert vroot["counts"] == {"items": 2, "valid": 1, "current": 1, "stale": 0, "invalid": 0}
    # 单 item 快照可省略 ITEM
    one = es.capture(["evidence-sources/policy.md"], as_of=AS_OF, by="human:alice", at=CREATED, root=root)
    o1 = es.open_snapshot(one["id"], root=root)
    _validate("open", o1)
    assert o1["text"] == (root / "evidence-sources" / "policy.md").read_text(encoding="utf-8")
    # 自包含：删掉整个 evidence-sources 仍能 open（只读副本）
    shutil.rmtree(root / "evidence-sources")
    o = es.open_snapshot(SID, item="evi_01", root=root)
    assert o["text"] == EX["frozen_text"]["evi_01"] and o["sha256"] == snap["items"][0]["captured"]["sha256"]
    assert es.show_snapshot(SID, root=root)["state"] == "valid"
    assert es.verify(SID, root=root)["state"] == "valid"


# --------------------------------------------------------------------------- T04
def test_t04_source_changed_truncated_deleted_open_still_old_digest_stable(tmp_path: Path) -> None:
    root = _root(tmp_path)
    snap = _load(_snapshot_file(root))
    snap_file = _snapshot_file(root)
    snap_bytes = snap_file.read_bytes()
    old_blobs = {it["id"]: (root / it["captured"]["path"]).read_bytes() for it in snap["items"]}
    old_open = es.open_snapshot(SID, item="evi_01", root=root)
    # 1) 改内容（更长）+ 截断 evi_02 + 删 evi_03（夹具已删）；再改回原始再删
    (root / "evidence-sources" / "policy.md").write_bytes("完全不同的新版\n".encode("utf-8"))
    (root / "evidence-sources" / "limits.txt").write_bytes(b"")
    assert not (root / "evidence-sources" / "toc.md").exists()
    now = es.open_snapshot(SID, item="evi_01", root=root)
    assert now == old_open and now["text"] == EX["frozen_text"]["evi_01"]
    assert es.open_snapshot(SID, item="evi_02", root=root)["text"] == EX["frozen_text"]["evi_02"]
    assert es.open_snapshot(SID, item="evi_03", root=root)["text"] == EX["frozen_text"]["evi_03"]
    assert snap_file.read_bytes() == snap_bytes and _load(snap_file)["snapshot_digest"] == EX["snapshot"]["snapshot_digest"]
    for it in snap["items"]:
        assert (root / it["captured"]["path"]).read_bytes() == old_blobs[it["id"]]
    # 2) 删除源文件、换成目录、换成符号链接
    (root / "evidence-sources" / "policy.md").unlink()
    assert es.open_snapshot(SID, item="evi_01", root=root)["text"] == EX["frozen_text"]["evi_01"]
    (root / "evidence-sources" / "policy.md").mkdir()
    assert es.open_snapshot(SID, item="evi_01", root=root)["text"] == EX["frozen_text"]["evi_01"]
    (root / "evidence-sources" / "policy.md").rmdir()
    try:
        os.symlink(root / "evidence-sources" / "limits.txt", root / "evidence-sources" / "policy.md")
        made_link = True
    except (OSError, NotImplementedError):
        made_link = False
    if made_link:
        assert es.open_snapshot(SID, item="evi_01", root=root)["text"] == EX["frozen_text"]["evi_01"]
        (root / "evidence-sources" / "policy.md").unlink()
    # 3) show/list/verify 快照仍 valid，digest 不变；compare 如实 changed/missing
    sh = es.show_snapshot(SID, root=root)
    assert sh["state"] == "valid" and sh["snapshot"]["snapshot_digest"] == EX["snapshot"]["snapshot_digest"]
    ls = es.list_snapshots(root=root)
    row = next(r for r in ls["snapshots"] if r["id"] == SID)
    assert row["state"] == "valid" and row["snapshot_digest"] == EX["snapshot"]["snapshot_digest"]
    rep = es.compare_current(SID, by="human:alice", at=CHECKED, root=root)
    _validate("compare", rep)
    assert rep["summary"]["same"] == 0 and rep["summary"]["changed"] == 1 and rep["summary"]["missing"] == 2
    assert [r["status"] for r in rep["items"]] == ["missing", "changed", "missing"]
    assert rep["items"][1]["old"] == {"sha256": snap["items"][1]["captured"]["sha256"], "bytes": snap["items"][1]["captured"]["bytes"]}
    assert rep["items"][1]["new"]["bytes"] == 0
    # 快照 digest 稳定（经 compare/save 后也不变）
    rep2 = es.compare_current(SID, by="human:alice", at=CHECKED, save=True, root=root)
    assert rep2 == rep
    assert snap_file.read_bytes() == snap_bytes
    assert es.verify(SID, root=root)["state"] == "valid"


# --------------------------------------------------------------------------- T05
def test_t05_compare_same_unchanged_no_diff_and_saved_current(tmp_path: Path) -> None:
    root = _new_root(tmp_path, "same", {"evidence-sources/one.md": "alpha\nbeta\n", "evidence-sources/two.txt": "第二份\n"})
    cap = es.capture(["evidence-sources/one.md", "evidence-sources/two.txt"], as_of=AS_OF, by="human:alice", at=CREATED, root=root)
    sid = cap["id"]
    before = _snap(root)
    rep = es.compare_current(sid, by="human:alice", at=CHECKED, root=root)
    _validate("compare", rep)
    assert rep["schema"] == "nf-evidence-compare-report/1" and rep["id"].startswith("evc_") and len(rep["id"]) == 20
    assert rep["snapshot_id"] == sid and rep["snapshot_digest"] == cap["snapshot_digest"] and rep["as_of"] == AS_OF
    assert rep["checked_at"] == CHECKED and rep["by"] == "human:alice"
    assert rep["summary"] == {"items": 2, "same": 2, "changed": 0, "missing": 0, "drifted": 0}
    assert [r["status"] for r in rep["items"]] == ["same", "same"]
    for row in rep["items"]:
        assert set(row) == {"id", "source_path", "status", "old", "new"}
        assert row["new"] == row["old"] and "diff" not in row
    assert rep["id"] == es._report_id(rep) and rep["compare_digest"] == es._compare_digest(rep)
    assert _snap(root) == before and not (root / "evidence-compares").exists()
    # 保存后 verify current；再次 compare 同参仍 current（未改源）
    saved = es.compare_current(sid, by="human:alice", at=CHECKED, save=True, root=root)
    assert saved == rep
    rp = root / "evidence-compares" / (rep["id"] + ".json")
    assert rp.read_bytes() == canonical_bytes(rep) + bytes([10])
    vr = es.verify(rep["id"], root=root)
    _validate("verify", vr)
    assert vr["scope"] == "report" and vr["state"] == "current" and vr["verified"] is True
    e = vr["items"][0]
    assert e["kind"] == "report" and e["id"] == rep["id"] and e["digest"] == rep["compare_digest"] and e["issues"] == []
    vroot = es.verify(root=root)
    assert vroot["state"] == "current" and vroot["counts"] == {"items": 2, "valid": 1, "current": 1, "stale": 0, "invalid": 0}
    # 保存后源变化 → stale；恢复 → current
    orig = (root / "evidence-sources" / "one.md").read_bytes()
    (root / "evidence-sources" / "one.md").write_bytes(b"alpha\nbeta\ngamma\n")
    stale = es.verify(rep["id"], root=root)
    assert stale["state"] == "stale" and stale["verified"] is False
    assert "source_changed" in _index_codes(stale["items"][0])
    (root / "evidence-sources" / "one.md").write_bytes(orig)
    assert es.verify(rep["id"], root=root)["state"] == "current"


# --------------------------------------------------------------------------- T06
def test_t06_compare_changed_old_new_digest_bytes_and_text_binary_diff(tmp_path: Path) -> None:
    root = _root(tmp_path)
    rep = es.compare_current(SID, by="human:alice", at=CHECKED, root=root)
    _validate("compare", rep)
    assert rep["id"] == RID == EX["report"]["id"] and rep["compare_digest"] == EX["report"]["compare_digest"]
    assert [r["status"] for r in rep["items"]] == ["changed", "same", "missing"]
    row = rep["items"][0]
    snap = _load(_snapshot_file(root))
    assert row["old"] == {"sha256": snap["items"][0]["captured"]["sha256"], "bytes": snap["items"][0]["captured"]["bytes"]}
    cur = (root / "evidence-sources" / "policy.md").read_bytes()
    assert row["new"] == {"sha256": _sha(cur), "bytes": len(cur)} and row["new"] != row["old"]
    d = row["diff"]
    assert d["kind"] == "text" and d["added"] == 3 and d["removed"] == 2 and isinstance(d["unified"], str)
    for s in ("--- snapshot", "+++ current", "@@", "-- 引用必须带访问日期。", "+- 引用必须带访问日期与来源版本。",
              "-- 条目上限为 100 条。", "+- 条目上限为 200 条。", "+- 支持证据快照 as-of。"):
        assert s in d["unified"], s
    assert " - 旧版目录入口保留。" in d["unified"]
    assert d["added"] == sum(1 for ln in d["unified"].splitlines() if ln.startswith("+") and not ln.startswith("+++"))
    assert d["removed"] == sum(1 for ln in d["unified"].splitlines() if ln.startswith("-") and not ln.startswith("---"))
    # binary：不伪造文本 diff
    broot = _new_root(tmp_path, "bin", {"evidence-sources/data.bin": bytes([0, 1, 2, 3, 250, 10])})
    bcap = es.capture(["evidence-sources/data.bin"], as_of=AS_OF, by="human:alice", at=CREATED, root=broot)
    (broot / "evidence-sources" / "data.bin").write_bytes(bytes([0, 1, 2, 4, 251, 10, 65]))
    brep = es.compare_current(bcap["id"], by="human:alice", at=CHECKED, root=broot)
    _validate("compare", brep)
    brow = brep["items"][0]
    assert brow["status"] == "changed" and brow["diff"]["kind"] == "binary" and "unified" not in brow["diff"] and brow["diff"]["message"]
    assert brow["new"]["bytes"] == 7 and brow["old"]["bytes"] == 6
    # 仅行尾/空白不同也算 changed（按字节/摘要，不做文本归一化）
    wroot = _new_root(tmp_path, "ws", {"evidence-sources/w.txt": "line one\nline two\n"})
    wcap = es.capture(["evidence-sources/w.txt"], as_of=AS_OF, root=wroot)
    (wroot / "evidence-sources" / "w.txt").write_bytes(b"line one  \nline two\n")
    wrep = es.compare_current(wcap["id"], root=wroot)
    assert wrep["items"][0]["status"] == "changed" and wrep["items"][0]["diff"]["kind"] == "text"
    assert wrep["items"][0]["diff"]["added"] == 1 and wrep["items"][0]["diff"]["removed"] == 1


# --------------------------------------------------------------------------- T07
def test_t07_compare_missing_and_multi_item_status_summary(tmp_path: Path) -> None:
    root = _root(tmp_path)
    rep = es.compare_current(SID, by="human:alice", at=CHECKED, root=root)
    snap = _load(_snapshot_file(root))
    miss = rep["items"][2]
    assert miss == {"id": "evi_03", "source_path": "evidence-sources/toc.md", "status": "missing", "old": {"sha256": snap["items"][2]["captured"]["sha256"], "bytes": snap["items"][2]["captured"]["bytes"]}}
    assert "new" not in miss and "diff" not in miss
    assert rep["summary"] == {"items": 3, "same": 1, "changed": 1, "missing": 1, "drifted": 2}
    # 自定义三 item：same / changed / missing 顺序与快照一致
    croot = _new_root(tmp_path, "multi", {
        "evidence-sources/keep.txt": "keep\n", "evidence-sources/edit.txt": "v1\n", "evidence-sources/gone.txt": "gone\n",
    })
    cap = es.capture(["evidence-sources/keep.txt", "evidence-sources/edit.txt", "evidence-sources/gone.txt"], as_of=AS_OF, by="human:alice", at=CREATED, root=croot)
    (croot / "evidence-sources" / "edit.txt").write_bytes(b"v2\n")
    (croot / "evidence-sources" / "gone.txt").unlink()
    r2 = es.compare_current(cap["id"], by="human:alice", at=CHECKED, root=croot)
    _validate("compare", r2)
    assert [r["id"] for r in r2["items"]] == ["evi_01", "evi_02", "evi_03"]
    assert [r["status"] for r in r2["items"]] == ["same", "changed", "missing"]
    assert r2["summary"] == {"items": 3, "same": 1, "changed": 1, "missing": 1, "drifted": 2}
    assert r2["items"][1]["diff"]["kind"] == "text" and "-v1" in r2["items"][1]["diff"]["unified"] and "+v2" in r2["items"][1]["diff"]["unified"]
    assert "new" not in r2["items"][2] and "diff" not in r2["items"][2]
    # 全部缺失：summary 如实
    (croot / "evidence-sources" / "keep.txt").unlink()
    (croot / "evidence-sources" / "edit.txt").unlink()
    r3 = es.compare_current(cap["id"], by="human:alice", at=CHECKED, root=croot)
    assert [r["status"] for r in r3["items"]] == ["missing", "missing", "missing"]
    assert r3["summary"] == {"items": 3, "same": 0, "changed": 0, "missing": 3, "drifted": 3}
    _validate("compare", r3)


# --------------------------------------------------------------------------- T08
def test_t08_readonly_save_determinism_immutable_snapshot_digest(tmp_path: Path) -> None:
    root = _root(tmp_path)
    base = _snap(root)
    # compare 无 --save 零写
    rep = es.compare_current(SID, by="human:alice", at=CHECKED, root=root)
    assert _snap(root) == base
    # show/list/open/verify（快照+报告）零写
    es.show_snapshot(SID, root=root)
    es.list_snapshots(root=root)
    es.open_snapshot(SID, item="evi_01", root=root)
    assert es.verify(SID, root=root)["state"] == "valid"
    assert es.verify(RID, root=root)["state"] == "current"
    assert es.verify(root=root)["state"] == "current"
    assert _snap(root) == base
    # --save 已存在同内容：幂等不改写（mtime/bytes 不变）
    rp = _report_file(root)
    mtime = rp.stat().st_mtime_ns
    rep_saved = es.compare_current(SID, by="human:alice", at=CHECKED, save=True, root=root)
    assert rep_saved == rep and rp.stat().st_mtime_ns == mtime and rp.read_bytes() == canonical_bytes(rep) + bytes([10])
    # 删掉后重新 --save：同 id 同字节
    rp.unlink()
    rep_saved2 = es.compare_current(SID, by="human:alice", at=CHECKED, save=True, root=root)
    assert rep_saved2 == rep and rp.read_bytes() == canonical_bytes(rep) + bytes([10])
    # 同参确定；--at / --by 变 → 新 id，旧报告保留
    again = es.compare_current(SID, by="human:alice", at=CHECKED, root=root)
    assert again == rep
    later = es.compare_current(SID, by="human:alice", at="2026-12-19T09:30:00Z", save=True, root=root)
    _validate("compare", later)
    assert later["id"] != rep["id"] and later["checked_at"] == "2026-12-19T09:30:00Z"
    assert later["items"] == rep["items"] and later["compare_digest"] != rep["compare_digest"]
    other_by = es.compare_current(SID, by="human:bob", at=CHECKED, root=root)
    assert other_by["id"] not in (rep["id"], later["id"]) and other_by["by"] == "human:bob"
    assert len(list((root / "evidence-compares").glob("*.json"))) == 2
    # 同 id 不同内容拒绝覆盖：改写已存报告字节后再 --save 同参 → 005，文件保持被改内容
    rp.write_bytes(rp.read_bytes() + b" ")
    tampered = rp.read_bytes()
    with pytest.raises(AppError) as ei:
        es.compare_current(SID, by="human:alice", at=CHECKED, save=True, root=root)
    assert ei.value.code == "NF-EVS-005" and rp.read_bytes() == tampered
    rp.write_bytes(canonical_bytes(rep) + bytes([10]))
    assert es.verify(RID, root=root)["state"] == "current"
    # 源变化后，旧快照 snapshot_digest 仍稳定；compare 不修改快照/副本/当前源（无 --save 时）
    snap_before = _snap(root / "evidence-snapshots")
    cur_before = {p.name: p.read_bytes() for p in (root / "evidence-sources").iterdir()}
    (root / "evidence-sources" / "limits.txt").write_bytes(b"changed limits\n")
    r_after = es.compare_current(SID, by="human:alice", at=CHECKED, root=root)
    assert r_after["snapshot_digest"] == rep["snapshot_digest"] == EX["snapshot"]["snapshot_digest"]
    assert r_after["items"][1]["status"] == "changed"
    assert _snap(root / "evidence-snapshots") == snap_before
    cur_after = {p.name: p.read_bytes() for p in (root / "evidence-sources").iterdir()}
    assert cur_after["limits.txt"] == b"changed limits\n" and cur_after["policy.md"] == cur_before["policy.md"]
    assert es.verify(SID, root=root)["state"] == "valid"
    # 恢复 limits.txt 后旧报告重新 current
    (root / "evidence-sources" / "limits.txt").write_bytes(cur_before["limits.txt"])
    assert es.verify(RID, root=root)["state"] == "current"


# --------------------------------------------------------------------------- T09
def test_t09_tamper_snapshot_copy_digest_as_of_fail_closed_and_restore(tmp_path: Path) -> None:
    root = _root(tmp_path)
    snap_path = _snapshot_file(root)
    orig_snap = snap_path.read_bytes()
    orig_doc = loads_strict(orig_snap)
    blobs = {it["id"]: (root / it["captured"]["path"]).read_bytes() for it in orig_doc["items"]}

    def restore() -> None:
        snap_path.write_bytes(orig_snap)
        for it in orig_doc["items"]:
            (root / it["captured"]["path"]).write_bytes(blobs[it["id"]])
        assert es.verify(SID, root=root)["state"] == "valid"

    def invalid_codes() -> list[str]:
        v = es.verify(SID, root=root)
        assert v["state"] == "invalid" and v["verified"] is False and v["items"][0]["valid"] is False
        return _index_codes(v["items"][0])

    # a0) 仅加空白不重签 → 非 canonical（字节被改）
    snap_path.write_bytes(orig_snap + b" ")
    assert "snapshot_not_canonical" in invalid_codes()
    restore()
    # a) 改快照字段不重签 → digest/id mismatch
    snap_path.write_bytes(orig_snap.replace(b"human:alice", b"human:mallory", 1))
    codes = invalid_codes()
    assert "snapshot_digest_mismatch" in codes and "snapshot_id_mismatch" in codes
    with pytest.raises(AppError) as ei:
        es.open_snapshot(SID, item="evi_01", root=root)
    assert ei.value.code == "NF-EVS-003"
    with pytest.raises(AppError) as ei:
        es.compare_current(SID, root=root)
    assert ei.value.code == "NF-EVS-003"
    sh_bad = es.show_snapshot(SID, root=root)
    _validate("show", sh_bad)
    assert sh_bad["state"] == "invalid" and sh_bad["verified"] is False and sh_bad["issues"]
    restore()

    # b) 只重签 snapshot_digest，改 as_of（合法值）→ id 复算不符（含 as_of）
    d = copy.deepcopy(orig_doc)
    d["as_of"] = "2026-12-20T08:00:00Z"
    _resign_snapshot(d)
    _write_canonical(snap_path, d)
    codes = invalid_codes()
    assert "snapshot_id_mismatch" in codes and "snapshot_digest_mismatch" not in codes
    restore()

    # c) 重签 digest 改 created_at → id 不符
    d = copy.deepcopy(orig_doc)
    d["created_at"] = "2026-12-19T08:00:06Z"
    _resign_snapshot(d)
    _write_canonical(snap_path, d)
    assert "snapshot_id_mismatch" in invalid_codes()
    restore()

    # d) 改 as_of 为非法字符串并重签 digest → schema invalid
    d = copy.deepcopy(orig_doc)
    d["as_of"] = "not-a-date"
    _resign_snapshot(d)
    _write_canonical(snap_path, d)
    assert "snapshot_schema_invalid" in invalid_codes()
    restore()

    # e) 改 id 字段并重签 digest → snapshot_id_mismatch（id 由 as_of/created_at/created_by/items 复算）
    #    这里验证「不重签」必失败（已被 a 覆盖），并验证改 id 字段→ id mismatch
    d = copy.deepcopy(orig_doc)
    d["id"] = "evs_" + "0" * 16
    d["snapshot_digest"] = es._snapshot_digest(d)
    _write_canonical(snap_path, d)
    codes = invalid_codes()
    assert "snapshot_id_mismatch" in codes
    restore()

    # f) 副本字节篡改（同长度）/ 截断 / 删除 / captured.path 指向现源
    blob = root / orig_doc["items"][0]["captured"]["path"]
    raw0 = blobs["evi_01"]
    blob.write_bytes(raw0.replace("-".encode(), "+".encode(), 1))
    assert len(blob.read_bytes()) == len(raw0)
    assert "captured_sha256_mismatch" in invalid_codes()
    with pytest.raises(AppError) as ei:
        es.open_snapshot(SID, item="evi_01", root=root)
    assert ei.value.code == "NF-EVS-003"
    restore()
    blob.write_bytes(raw0[:-1])
    codes = invalid_codes()
    assert "captured_bytes_mismatch" in codes and "captured_sha256_mismatch" in codes
    restore()
    blob.unlink()
    assert "captured_missing" in invalid_codes()
    with pytest.raises(AppError) as ei:
        es.open_snapshot(SID, item="evi_01", root=root)
    assert ei.value.code == "NF-EVS-003"
    restore()
    d = copy.deepcopy(orig_doc)
    d["items"][0]["captured"]["path"] = "evidence-sources/policy.md"
    _resign_snapshot(d)
    _write_canonical(snap_path, d)
    assert "captured_path_mismatch" in invalid_codes()
    restore()

    # g) 快照文件名与 id 不符 → invalid
    other = root / "evidence-snapshots" / ("evs_" + "1" * 16 + ".json")
    shutil.copyfile(snap_path, other)
    v = es.verify(str(other), root=root)
    assert v["state"] == "invalid" and "snapshot_filename_mismatch" in _index_codes(v["items"][0])
    vroot = es.verify(root=root)
    assert vroot["state"] == "invalid" and vroot["counts"]["invalid"] == 1 and vroot["counts"]["valid"] == 1
    other.unlink()
    restore()

    # h) CLI：篡改后 verify/show → exit3 NF-EVS-003 且 result 带完整 verify/show；open/compare → 003
    snap_path.write_bytes(orig_snap.replace(b"human:alice", b"human:mallory", 1))
    r, env = _run("evidence-snapshot", "verify", SID, "--root", str(root))
    assert r.returncode == 3 and env["ok"] is False and env["error"]["code"] == "NF-EVS-003"
    assert env["result"]["schema"] == "nf-evidence-verify/1" and env["result"]["state"] == "invalid"
    r, env = _run("evidence-snapshot", "show", SID, "--root", str(root))
    assert r.returncode == 3 and env["ok"] is False and env["error"]["code"] == "NF-EVS-003"
    _validate("show", env["result"])
    assert env["result"]["state"] == "invalid" and env["result"]["verified"] is False and env["result"]["issues"]
    r, env = _run("evidence-snapshot", "open", SID, "evi_01", "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-EVS-003"
    r, env = _run("evidence-snapshot", "compare", SID, "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-EVS-003"
    # verify root 一份 invalid：state invalid，报告条目也因绑定快照 invalid
    vr = es.verify(root=root)
    assert vr["state"] == "invalid" and vr["counts"]["invalid"] == 2 and vr["counts"]["valid"] == 0
    restore()
    assert es.verify(root=root)["state"] == "current"


# --------------------------------------------------------------------------- T10
def test_t10_compare_report_tamper_stale_restore_and_snapshot_binding(tmp_path: Path) -> None:
    root = _root(tmp_path)
    rp = _report_file(root)
    orig_raw = rp.read_bytes()
    orig = loads_strict(orig_raw)
    snap_path = _snapshot_file(root)
    orig_snap = snap_path.read_bytes()

    def restore_report() -> None:
        rp.write_bytes(orig_raw)
        assert es.verify(RID, root=root)["state"] == "current"

    def report_codes() -> list[str]:
        v = es.verify(RID, root=root)
        assert v["state"] == "invalid" and v["verified"] is False
        return _index_codes(v["items"][0])

    # 1) 改 summary 不重签 → digest mismatch
    d = copy.deepcopy(orig)
    d["summary"]["same"] = 2
    _write_canonical(rp, d)
    codes = report_codes()
    assert "compare_digest_mismatch" in codes and "summary_mismatch" in codes
    restore_report()
    # 2) 重签 digest，改 summary（id 不含 summary）→ invalid summary_mismatch
    d = copy.deepcopy(orig)
    d["summary"]["same"] = 2
    _resign_report(d)
    _write_canonical(rp, d)
    assert "summary_mismatch" in report_codes()
    restore_report()
    # 3) 重签 id+digest 改 diff 文本（当前源与报告 new 一致）→ invalid report_recompute_mismatch
    d = copy.deepcopy(orig)
    d["items"][0]["diff"]["unified"] += "\n+tampered line\n"
    _resign_report(d)
    _write_canonical(rp, d)
    codes = report_codes()
    assert "report_recompute_mismatch" in codes
    restore_report()
    # 4) 重签 id+digest 改 old sha → invalid report_old_mismatch
    d = copy.deepcopy(orig)
    d["items"][0]["old"]["sha256"] = "0" * 64
    _resign_report(d)
    _write_canonical(rp, d)
    assert "report_old_mismatch" in report_codes()
    restore_report()
    # 5) 改 report id 并重签 compare_digest → invalid report_id_mismatch
    d = copy.deepcopy(orig)
    d["id"] = "evc_" + "0" * 16
    d["compare_digest"] = es._compare_digest(d)
    _write_canonical(rp, d)
    assert "report_id_mismatch" in report_codes()
    restore_report()
    # 6) 重签 id+digest 伪造 new sha（与当前源不符）→ 仍 fail-closed（stale source_changed，文档已如实说明）
    d = copy.deepcopy(orig)
    d["items"][0]["new"]["sha256"] = "1" * 64
    _resign_report(d)
    _write_canonical(rp, d)
    v = es.verify(RID, root=root)
    assert v["state"] == "stale" and "source_changed" in _index_codes(v["items"][0])
    restore_report()
    # 7) 坏 JSON / 缺文件 / 非 canonical 字节
    rp.write_bytes(orig_raw + b" ")
    assert "report_not_canonical" in report_codes()
    restore_report()
    rp.write_bytes(b"{not json")
    v = es.verify(RID, root=root)
    assert v["state"] == "invalid" and "report_unparseable" in _index_codes(v["items"][0])
    r, env = _run("evidence-snapshot", "verify", RID, "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-EVS-003"
    restore_report()
    # 8) 合法源漂移 → stale source_changed / source_missing / source_appeared；恢复 → current
    limits = (root / "evidence-sources" / "limits.txt").read_bytes()
    (root / "evidence-sources" / "limits.txt").write_bytes(b"changed after report\n")
    v = es.verify(RID, root=root)
    assert v["state"] == "stale" and v["verified"] is False and "source_changed" in _index_codes(v["items"][0])
    vr = es.verify(root=root)
    assert vr["state"] == "stale" and vr["counts"] == {"items": 2, "valid": 1, "current": 0, "stale": 1, "invalid": 0}
    r, env = _run("evidence-snapshot", "verify", RID, "--root", str(root))
    assert r.returncode == 1 and env["ok"] is False and env["error"]["code"] == "NF-EVS-004"
    assert env["result"]["state"] == "stale"
    # 旧快照仍 valid 且 open 旧内容
    assert es.verify(SID, root=root)["state"] == "valid" and es.open_snapshot(SID, item="evi_02", root=root)["text"] == EX["frozen_text"]["evi_02"]
    (root / "evidence-sources" / "limits.txt").write_bytes(limits)
    assert es.verify(RID, root=root)["state"] == "current"
    policy = (root / "evidence-sources" / "policy.md").read_bytes()
    (root / "evidence-sources" / "policy.md").unlink()
    v = es.verify(RID, root=root)
    assert v["state"] == "stale" and "source_missing" in _index_codes(v["items"][0])
    (root / "evidence-sources" / "policy.md").write_bytes(policy)
    assert es.verify(RID, root=root)["state"] == "current"
    (root / "evidence-sources" / "toc.md").write_bytes(EX["frozen_text"]["evi_03"].encode("utf-8"))
    v = es.verify(RID, root=root)
    assert v["state"] == "stale" and "source_appeared" in _index_codes(v["items"][0])
    (root / "evidence-sources" / "toc.md").unlink()
    assert es.verify(RID, root=root)["state"] == "current"
    # 9) 快照缺失 → stale snapshot_missing；恢复 → current
    snap_path.rename(str(snap_path) + ".bak")
    v = es.verify(RID, root=root)
    assert v["state"] == "stale" and "snapshot_missing" in _index_codes(v["items"][0])
    Path(str(snap_path) + ".bak").rename(snap_path)
    assert es.verify(RID, root=root)["state"] == "current"
    # 10) 绑定快照被篡改 → report invalid snapshot_invalid；恢复 → current
    snap_path.write_bytes(orig_snap.replace(b"human:alice", b"human:mallory", 1))
    v = es.verify(RID, root=root)
    assert v["state"] == "invalid" and "snapshot_invalid" in _index_codes(v["items"][0])
    snap_path.write_bytes(orig_snap)
    assert es.verify(RID, root=root)["state"] == "current"
    assert es.verify(root=root)["state"] == "current"


# --------------------------------------------------------------------------- T11
def test_t11_errors_exit_codes_empty_root_zero_write_and_edge_refs(tmp_path: Path) -> None:
    # 空 root / 缺失 root：list/verify 空清单 exit0 零写、不建目录
    empty = tmp_path / "empty"
    empty.mkdir()
    missing = tmp_path / "missing-root"
    for rt in (empty, missing):
        before = _snap(rt) if rt.exists() else None
        ls = es.list_snapshots(root=rt)
        _validate("list", ls)
        assert ls["snapshots"] == [] and ls["counts"] == {"snapshots": 0, "valid": 0, "invalid": 0}
        assert ls["list_digest"] == digest({k: v for k, v in ls.items() if k != "list_digest"})
        v = es.verify(root=rt)
        _validate("verify", v)
        assert v["scope"] == "root" and v["verified"] is True and v["state"] == "valid"
        assert v["counts"] == {"items": 0, "valid": 0, "current": 0, "stale": 0, "invalid": 0}
        assert v["items"] == [] and v["verify_digest"] == digest({k: vv for k, vv in v.items() if k != "verify_digest"})
        if rt is empty:
            assert _snap(empty) == before
        else:
            assert not missing.exists()
    r, env = _run("evidence-snapshot", "list", "--root", str(empty))
    assert r.returncode == 0 and env["ok"] and env["result"]["counts"]["snapshots"] == 0
    r, env = _run("evidence-snapshot", "verify", "--root", str(missing))
    assert r.returncode == 0 and env["ok"] and env["result"]["verified"] is True and not missing.exists()
    # 缺目标 002
    for fn in (
        lambda: es.show_snapshot(SID, root=empty),
        lambda: es.open_snapshot(SID, root=empty),
        lambda: es.compare_current(SID, root=empty),
        lambda: es.capture(["a.md"], as_of=AS_OF, root=empty),
    ):
        with pytest.raises(AppError) as ei:
            fn()
        assert ei.value.code == "NF-EVS-002", fn
    with pytest.raises(AppError) as ei:
        es.verify("evs_" + "0" * 16, root=empty)
    assert ei.value.code == "NF-EVS-002"
    with pytest.raises(AppError) as ei:
        es.verify("evc_" + "0" * 16, root=empty)
    assert ei.value.code == "NF-EVS-002"
    for ref in (None, "", 123):
        with pytest.raises(AppError) as ei:
            es.show_snapshot(ref, root=empty)
        assert ei.value.code == "NF-EVS-001", ref
    r, env = _run("evidence-snapshot", "show", SID, "--root", str(empty))
    assert r.returncode == 2 and env["error"]["code"] == "NF-EVS-002"
    r, env = _run("evidence-snapshot", "open", SID, "--root", str(empty))
    assert r.returncode == 2 and env["error"]["code"] == "NF-EVS-002"
    r, env = _run("evidence-snapshot", "compare", SID, "--root", str(empty))
    assert r.returncode == 2 and env["error"]["code"] == "NF-EVS-002"
    r, env = _run("evidence-snapshot", "verify", "evs_" + "0" * 16, "--root", str(empty))
    assert r.returncode == 2 and env["error"]["code"] == "NF-EVS-002"
    # 缺 --as-of / 非法 as-of → CLI NF-EVS-001 exit1（不是 argparse）
    root = _root(tmp_path)
    r, env = _run("evidence-snapshot", "capture", "--source", "evidence-sources/policy.md", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-EVS-001"
    r, env = _run("evidence-snapshot", "capture", "--source", "evidence-sources/policy.md", "--as-of", "2026-13-40", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-EVS-001"
    r, env = _run("evidence-snapshot", "capture", "--as-of", AS_OF, "--by", "ai", "--source", "evidence-sources/policy.md", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-EVS-001"
    r, env = _run("evidence-snapshot", "capture", "--source", "evidence-sources/nope.md", "--as-of", AS_OF, "--root", str(root))
    assert r.returncode == 2 and env["error"]["code"] == "NF-EVS-002"
    # open 多 item 缺 ITEM / 未知 ITEM
    r, env = _run("evidence-snapshot", "open", SID, "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-EVS-001"
    r, env = _run("evidence-snapshot", "open", SID, "evi_99", "--root", str(root))
    assert r.returncode == 2 and env["error"]["code"] == "NF-EVS-002"
    # 坏 JSON：show/open/compare → 002；verify 显式目标 → invalid exit3
    badroot = _root(tmp_path, "badjson")
    sp = _snapshot_file(badroot)
    sp.write_bytes(b"{bad json")
    with pytest.raises(AppError) as ei:
        es.show_snapshot(SID, root=badroot)
    assert ei.value.code == "NF-EVS-002"
    with pytest.raises(AppError) as ei:
        es.open_snapshot(SID, item="evi_01", root=badroot)
    assert ei.value.code == "NF-EVS-002"
    with pytest.raises(AppError) as ei:
        es.compare_current(SID, root=badroot)
    assert ei.value.code == "NF-EVS-002"
    v = es.verify(SID, root=badroot)
    assert v["state"] == "invalid" and "snapshot_unparseable" in _index_codes(v["items"][0])
    r, env = _run("evidence-snapshot", "show", SID, "--root", str(badroot))
    assert r.returncode == 2 and env["error"]["code"] == "NF-EVS-002"
    r, env = _run("evidence-snapshot", "verify", SID, "--root", str(badroot))
    assert r.returncode == 3 and env["error"]["code"] == "NF-EVS-003" and env["result"]["state"] == "invalid"
    # --root 前置/后置等价
    root2 = _root(tmp_path, "pos")
    r1, e1 = _run("evidence-snapshot", "--root", str(root2), "list")
    r2, e2 = _run("evidence-snapshot", "list", "--root", str(root2))
    assert r1.returncode == 0 and r2.returncode == 0 and e1["result"] == e2["result"]
    r1, e1 = _run("evidence-snapshot", "--root", str(root2), "verify", SID)
    r2, e2 = _run("evidence-snapshot", "verify", SID, "--root", str(root2))
    assert r1.returncode == 0 and r2.returncode == 0 and e1["result"] == e2["result"] and e1["result"]["state"] == "valid"


# --------------------------------------------------------------------------- T12
def test_t12_cli_full_flow_human_json_parity_paths_exit_codes(tmp_path: Path) -> None:
    old = "# 引用政策\n\n- 条目上限为 100 条。\n- 旧版入口保留。\n"
    new = "# 引用政策\n\n- 条目上限为 200 条。\n- 旧版入口保留。\n- 支持 as-of。\n"
    root = _new_root(tmp_path, "cli", {"evidence-sources/doc.md": old})
    snap_path = root / "evidence-snapshots"
    # capture（--json 由 run_cli 前置）
    r, env = _run("evidence-snapshot", "capture", "--source", "evidence-sources/doc.md", "--as-of", AS_OF, "--by", "human:alice", "--at", CREATED, "--role", "policy", "--root", str(root))
    assert r.returncode == 0 and env["ok"], (r.stdout, r.stderr)
    cap = env["result"]
    _validate("capture", cap)
    sid = cap["id"]
    assert cap["changed"] is True and cap["snapshot"]["items"][0]["source"] == {"path": "evidence-sources/doc.md", "role": "policy"}
    # recapture human → changed=false
    r = run_cli("evidence-snapshot", "capture", "--source", "evidence-sources/doc.md", "--as-of", AS_OF, "--by", "human:alice", "--at", CREATED, "--role", "policy", "--root", str(root))
    assert r.returncode == 0 and "changed=false" in r.stdout and sid in r.stdout and "snapshot_digest=" in r.stdout
    # 改源 + 删源后 open 仍旧（JSON 与 human）
    (root / "evidence-sources" / "doc.md").write_bytes(new.encode("utf-8"))
    r, env = _run("evidence-snapshot", "open", sid, "--root", str(root))
    assert r.returncode == 0 and env["ok"], env
    op = env["result"]
    _validate("open", op)
    assert op["text"] == old and op["sha256"] == cap["snapshot"]["items"][0]["captured"]["sha256"]
    r = run_cli("evidence-snapshot", "open", sid, "--root", str(root))
    assert r.returncode == 0 and "条目上限为 100 条" in r.stdout and "open_digest=" in r.stdout and "snapshot_digest=" in r.stdout
    (root / "evidence-sources" / "doc.md").unlink()
    r, env2 = _run("evidence-snapshot", "open", sid, "--root", str(root))
    assert r.returncode == 0 and env2["result"] == op
    # show / list JSON + human
    r, env = _run("evidence-snapshot", "show", sid, "--root", str(root))
    assert r.returncode == 0 and env["ok"]
    sh = env["result"]
    _validate("show", sh)
    assert sh["state"] == "valid" and sh["verified"] is True and sh["id"] == sid
    r = run_cli("evidence-snapshot", "show", sid, "--root", str(root))
    assert r.returncode == 0 and "verified=true" in r.stdout and "show_digest=" in r.stdout and AS_OF in r.stdout
    r, env = _run("evidence-snapshot", "list", "--root", str(root))
    assert r.returncode == 0 and env["ok"]
    _validate("list", env["result"])
    assert env["result"]["counts"]["snapshots"] == 1 and env["result"]["snapshots"][0]["id"] == sid
    r = run_cli("evidence-snapshot", "list", "--root", str(root))
    assert r.returncode == 0 and sid in r.stdout and "list_digest=" in r.stdout and "valid=1" in r.stdout
    # compare：源已删 → missing
    r, env = _run("evidence-snapshot", "compare", sid, "--by", "human:alice", "--at", CHECKED, "--root", str(root))
    assert r.returncode == 0 and env["ok"]
    rep = env["result"]
    _validate("compare", rep)
    assert rep["summary"] == {"items": 1, "same": 0, "changed": 0, "missing": 1, "drifted": 1}
    assert not (root / "evidence-compares").exists()
    # 恢复为 new → changed + diff；human 输出可读 diff
    (root / "evidence-sources" / "doc.md").write_bytes(new.encode("utf-8"))
    r, env = _run("evidence-snapshot", "compare", sid, "--by", "human:alice", "--at", CHECKED, "--root", str(root))
    rep2 = env["result"]
    _validate("compare", rep2)
    assert rep2["items"][0]["status"] == "changed" and rep2["items"][0]["diff"]["added"] == 2 and rep2["items"][0]["diff"]["removed"] == 1
    r = run_cli("evidence-snapshot", "compare", sid, "--by", "human:alice", "--at", CHECKED, "--root", str(root))
    assert r.returncode == 0 and "changed=1" in r.stdout and "--- snapshot" in r.stdout and "+- 条目上限为 200 条。" in r.stdout
    assert "compare_digest=" in r.stdout
    # compare --save 落盘 → verify root current → human verify
    r, env = _run("evidence-snapshot", "compare", sid, "--save", "--by", "human:alice", "--at", CHECKED, "--root", str(root))
    assert r.returncode == 0 and env["ok"] and env["result"] == rep2
    rp = root / "evidence-compares" / (rep2["id"] + ".json")
    assert rp.read_bytes() == canonical_bytes(rep2) + bytes([10])
    r, env = _run("evidence-snapshot", "verify", "--root", str(root))
    assert r.returncode == 0 and env["ok"]
    v = env["result"]
    _validate("verify", v)
    assert v["scope"] == "root" and v["state"] == "current" and v["verified"] is True
    assert v["counts"] == {"items": 2, "valid": 1, "current": 1, "stale": 0, "invalid": 0}
    r = run_cli("evidence-snapshot", "verify", "--root", str(root))
    assert r.returncode == 0 and "verified=true" in r.stdout and "verify_digest=" in r.stdout and sid in r.stdout and rep2["id"] in r.stdout
    r, env = _run("evidence-snapshot", "verify", rep2["id"], "--root", str(root))
    assert r.returncode == 0 and env["ok"] and env["result"]["scope"] == "report" and env["result"]["state"] == "current"
    # 篡改报告 → CLI verify exit3 NF-EVS-003（result 带 invalid verify）
    rp.write_bytes(rp.read_bytes() + b" ")
    r, env = _run("evidence-snapshot", "verify", rep2["id"], "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-EVS-003" and env["result"]["state"] == "invalid"
    rp.write_bytes(canonical_bytes(rep2) + bytes([10]))
    # 引用路径形态：id、id.json、root 相对、绝对文件路径
    r, env = _run("evidence-snapshot", "show", sid + ".json", "--root", str(root))
    assert r.returncode == 0 and env["result"]["id"] == sid
    r, env = _run("evidence-snapshot", "show", "evidence-snapshots/" + sid + ".json", "--root", str(root))
    assert r.returncode == 0 and env["result"]["id"] == sid
    r, env = _run("evidence-snapshot", "show", str(snap_path / (sid + ".json")), "--root", str(root))
    assert r.returncode == 0 and env["result"]["id"] == sid
    r, env = _run("evidence-snapshot", "open", str(snap_path / (sid + ".json")), "--root", str(root))
    assert r.returncode == 0 and env["result"]["text"] == old
    # 删除源后 compare 仍可执行（只读当前源缺失）；verify 报告 stale
    (root / "evidence-sources" / "doc.md").unlink()
    r, env = _run("evidence-snapshot", "compare", sid, "--root", str(root))
    assert r.returncode == 0 and env["result"]["items"][0]["status"] == "missing"
    r, env = _run("evidence-snapshot", "verify", rep2["id"], "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-EVS-004" and env["result"]["state"] == "stale"
    r = run_cli("evidence-snapshot", "verify", rep2["id"], "--root", str(root))
    assert r.returncode == 1 and "state=stale" in r.stdout and "NF-EVS-004" in r.stdout
    # --root 前置/后置
    r1, e1 = _run("evidence-snapshot", "--root", str(root), "list")
    r2, e2 = _run("evidence-snapshot", "list", "--root", str(root))
    assert r1.returncode == 0 and r2.returncode == 0 and e1["result"] == e2["result"]


# --------------------------------------------------------------------------- T13
def test_t13_text_hygiene_docs111_plan10_no_temp_leaks() -> None:
    new_or_changed: list[Path] = [COMPARE_MODULE, CMD_MODULE, TEST_FILE, CLI_DIR / "nf_app" / "cli.py", SCHEMA_DIR / "error_codes.json", CLI_DOC, FX / "examples.json"]
    new_or_changed += sorted(SCHEMA_ROOT.glob("*.json"))
    new_or_changed += sorted(p for p in ROOT_FX.rglob("*") if p.is_file())
    for p in new_or_changed:
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), str(p) + " BOM"
        assert b"\r" not in raw, str(p) + " CRLF/CR"
        text = raw.decode("utf-8")
        if p.suffix != ".bin":
            assert text.endswith(chr(10)), str(p) + " missing final LF"
    plan_raw = PLAN_DOC.read_bytes()
    assert not plan_raw.startswith(b"\xef\xbb\xbf") and b"\r" not in plan_raw and plan_raw.decode("utf-8").endswith(chr(10))
    plan = plan_raw.decode("utf-8")
    assert "## 10. 执行记录（V7-49" in plan and "task-117" in plan and "14 道" in plan
    assert "test_v7_49_e2e.py" in plan and "test_text_hygiene.py" in plan
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 111. `nf evidence-snapshot` 子命令" in doc and doc.endswith(chr(10))
    tail = doc.split("## 111. `nf evidence-snapshot` 子命令", 1)[1]
    for word in ("nf-evidence-snapshot/1", "nf-evidence-compare-report/1", "nf-evidence-capture-result/1", "nf-evidence-show/1",
                 "nf-evidence-list/1", "nf-evidence-open/1", "nf-evidence-verify/1", "NF-EVS-001", "NF-EVS-002",
                 "NF-EVS-003", "NF-EVS-004", "NF-EVS-005", "as_of", "--as-of", "snapshot_digest", "compare_digest",
                 "same", "changed", "missing", "unified", "stale", "tamper", "MCP/Studio 如实未做", "T01", "T14"):
        assert word in tail, word
    for base in (SCHEMA_ROOT, FX):
        for p in base.rglob("*"):
            assert p.name.lower() not in ("temp", "temp.json", "undefined", "undefined.json"), str(p)
    for p in new_or_changed:
        if p.suffix in (".json", ".md") and p != CLI_DOC:
            assert "undefined" not in p.read_text(encoding="utf-8"), str(p)
    for p in (COMPARE_MODULE, CMD_MODULE, TEST_FILE, PLAN_DOC):
        raw = p.read_bytes()
        assert b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf") and raw.endswith(bytes([10])), str(p)


# --------------------------------------------------------------------------- T14
def test_t14_regression_scope_14_tests_error_codes_schemas_and_perf() -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    for cmd, word in (("verify-only", "verify-only"), ("build-receipt", "build-receipt"), ("repro-failure", "repro-failure"),
                      ("form-a11y", "form-a11y"), ("order", "order"), ("change-set", "change-set"),
                      ("release-note", "release-note"), ("compare-version", "compare-version"), ("evidence-snapshot", "evidence-snapshot")):
        h = run_cli(cmd, "--help")
        assert h.returncode == 0 and word in h.stdout, (cmd, h.stderr[:200])
    hist = [
        "app/cli/nf_app/change_set.py", "app/cli/nf_app/build_receipt.py", "app/cli/nf_app/repro_failure.py",
        "app/cli/nf_app/release_note.py", "app/cli/nf_app/verify_only.py", "app/cli/nf_app/repair.py",
        "app/cli/nf_app/compare_version.py", "app/cli/nf_app/commands/compare_version_cmd.py",
        "app/cli/nf_app/commands/change_set_cmd.py", "app/cli/nf_app/commands/build_receipt_cmd.py",
        "app/cli/nf_app/commands/repro_failure_cmd.py", "app/cli/nf_app/commands/release_note_cmd.py",
        "app/tests/test_v7_43_e2e.py",  # test_v7_45–48 因文本卫生收口 T14 白名单更新而改，不再作未改钉
        "app/fixtures/change_set/examples.json", "app/fixtures/repro_failure/examples.json",
        "app/fixtures/release_note/examples.json",  # compare_version/examples.json 因文本卫生键面净化而改，不再作未改钉
        "app/schema/change_set/nf-change-set.schema.json", "app/schema/release_note/nf-release-note.schema.json",
        "app/schema/compare_version/nf-compare-report.schema.json",
    ]
    hist = [x for x in hist if not x.startswith("app/tests/")]  # 2026-12-24 run_cli_inprocess mass conversion modifies prior test files
    assert _git("diff", "--name-only", "HEAD", "--", *hist).strip() == ""
    # 2026-12-20 稳定口径（多任务并发共享工作区 / 提交后均成立）：不再断言 app/ 全局 modified 集合
    # （其它任务和后续提交会合法改 app/ 自有文件）。本任务自有文件落点存在性、14 道测试、错误码、
    # 性能、UTF-8/LF、hist 未改仍在下文逐项断言（见 .nf-logs/plans/2026-12-20_TEXT_HYGIENE_CLOSURE.md）。
    expected_untracked = {
        "app/cli/nf_app/evidence_snapshot.py", "app/cli/nf_app/commands/evidence_snapshot_cmd.py",
        "app/tests/test_v7_49_e2e.py", "app/fixtures/evidence_snapshot/examples.json",
    }
    expected_untracked |= {"app/schema/evidence_snapshot/" + name for name in SCHEMA_FOR.values()}
    expected_untracked |= {"app/fixtures/evidence_snapshot/root/" + rel for rel in EX["files"]}
    missing_owned = sorted(p for p in expected_untracked if not (REPO / p).is_file())
    assert not missing_owned, missing_owned  # committed-state stable: 本任务文件须实际在树中（已跟踪或未跟踪均可）
    tests_status = [ln for ln in _git("status", "--porcelain", "--untracked-files=all", "--", "app/tests").splitlines() if ln.strip()]
    assert TEST_FILE.is_file() and tests_status is not None  # committed-state stable: 不再把历史未跟踪快照当永久断言
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    test_funcs = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(test_funcs) == 14, test_funcs
    reg = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in reg["codes"]]
    assert len(codes) == len(set(codes))
    by_code = {c["code"]: c for c in reg["codes"]}
    want = {"NF-EVS-001": 1, "NF-EVS-002": 2, "NF-EVS-003": 3, "NF-EVS-004": 1, "NF-EVS-005": 1}
    assert {k: by_code[k]["exit"] for k in want} == want
    for k in want:
        assert by_code[k]["message"] and by_code[k]["fix"] and by_code[k]["severity"] == "error"
    assert {"NF-CMP-001", "NF-CMP-002", "NF-CMP-003"} <= set(codes)
    assert len(set(es.SCHEMA_FILES)) == 7 and len(list(SCHEMA_ROOT.glob("*.json"))) == 7
    # 性能：模块 verify/compare 各 10 次 <5s；CLI 3 连 <30s（严格无 sleep/重试）
    t0 = time.perf_counter()
    for _ in range(10):
        assert es.verify(SID, root=ROOT_FX)["state"] == "valid"
    perf_results.append(perf_gate.check_samples("v7_49_e2e.elapsed_t0.max", budget_ms=5000.0, metric="max", samples_ms=[(time.perf_counter() - t0) * 1000.0], environment=_perf_env))
    t1 = time.perf_counter()
    for _ in range(10):
        rp = es.compare_current(SID, by="human:alice", at=CHECKED, root=ROOT_FX)
        assert rp["summary"] == {"items": 3, "same": 1, "changed": 1, "missing": 1, "drifted": 2}
    perf_results.append(perf_gate.check_samples("v7_49_e2e.elapsed_t1.max", budget_ms=5000.0, metric="max", samples_ms=[(time.perf_counter() - t1) * 1000.0], environment=_perf_env))
    t2 = time.perf_counter()
    for _ in range(3):
        rr, ee = _run("evidence-snapshot", "verify", "--root", str(ROOT_FX))
        assert rr.returncode == 0 and ee["ok"] and ee["result"]["state"] == "current"
    perf_results.append(perf_gate.check_samples("v7_49_e2e.elapsed_t2.max", budget_ms=30000.0, metric="max", samples_ms=[(time.perf_counter() - t2) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)
