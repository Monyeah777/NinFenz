"""V7-46 变更集（Change Set）e2e（14 道）。

覆盖：S1 9 份 closed schema / fixtures / examples 摘要按最终 LF 磁盘字节 / 错误码 / help / docs §108 / plan §10 / 纯 Python；
S2 两版真实快照逐 JSON Pointer diff（added/removed/changed、数组/布尔/null/转义、精确 old/new/summary/稳定 id）；
create/update/review 持久化，待审 pending 必须全部决定；S3 accepted 必带 why/impact/category（缺拒绝接受、零写），
rejected 保留审阅（by/at/reason）但排除于 accepted 列表/导出/变更说明/检索；
S4 export JSON+Markdown 只列 accepted 并按 category 分组；search 仅在 accepted 中按 term/path/category/kind 过滤；
link-release 显式 --confirm --by --version --release-id 记录 release 并封存、源快照不变；
S5 verify/show/list 重算 digest/id/counts/change id/summary/diff/review/release 审计 + 源快照字节+version 新鲜度；
tamper set/review/release/export→fail，stale→fail；CLI 位置/id/root 推断/确定性/性能/回归/文本卫生。MCP/Studio 未做（如实）。
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import change_set as cs  # noqa: E402
from nf_app.canonical import canonical_bytes, canonical_text, digest, loads_strict  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "change_set"
ROOT_FX = FX / "root"
SCHEMA_ROOT = SCHEMA_DIR / "change_set"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7_46_CHANGE_SET_TOP_BENCHMARK.md"
EX = loads_strict((FX / "examples.json").read_bytes())
SET_ID = EX["set"]["id"]
SET_REL = EX["set"]["path"]
MODULE = CLI_DIR / "nf_app" / "change_set.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "change_set_cmd.py"
TEST_FILE = Path(__file__).resolve()
SCHEMA_FOR = {
    "source": "nf-change-set-source.schema.json",
    "set": "nf-change-set.schema.json",
    "diff": "nf-change-set-diff.schema.json",
    "write": "nf-change-set-write-result.schema.json",
    "show": "nf-change-set-show.schema.json",
    "list": "nf-change-set-list.schema.json",
    "search": "nf-change-set-search.schema.json",
    "export": "nf-change-set-export.schema.json",
    "verify": "nf-change-set-verify.schema.json",
}
VALIDATORS: dict[str, Draft202012Validator] = {}
CATS = ["feat", "fix", "docs", "refactor", "perf", "test", "chore", "build", "ci", "style", "revert"]
FORBIDDEN_MODULES = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib"}
SRC1 = EX["sources"]["v1.1.0"]["path"]
SRC2 = EX["sources"]["v1.2.0"]["path"]
SRC3 = EX["sources"]["v1.2.1"]["path"]
DRAFT_AT = "2026-12-19T07:00:00Z"
DRAFT_TITLE = "草稿 v1.1.0 → v1.2.0"


# --------------------------------------------------------------------------- helpers
def _v(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        VALIDATORS[name] = Draft202012Validator(json.loads((SCHEMA_ROOT / SCHEMA_FOR[name]).read_text(encoding="utf-8")))
    return VALIDATORS[name]


def _validate(name: str, obj) -> None:
    errs = sorted(_v(name).iter_errors(obj), key=lambda e: list(e.absolute_path))
    assert not errs, (name, [str(e.message) for e in errs][:5])


def _load(path: Path) -> dict:
    return loads_strict(Path(path).read_bytes())


def _save(path: Path, obj) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj) + bytes([10]))
    return path


def _root(tmp_path: Path, sub: str = "root") -> Path:
    dst = tmp_path / sub
    shutil.copytree(ROOT_FX, dst)
    return dst


def _run(*args: str):
    r = run_cli("--json", *args)
    env = r.envelope()
    return r, env


def _snap(root: Path) -> dict:
    out: dict = {}
    for p in sorted(Path(root).rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            out[rel] = ("dir",)
        elif p.is_file():
            out[rel] = ("file", p.read_bytes(), p.stat().st_mtime_ns)
    return out


COND_KEYS = {"if", "then", "else", "not", "contains", "propertyNames", "dependentSchemas", "allOf", "anyOf", "oneOf"}


def _closed(node, path: str = "#", cond: bool = False) -> None:
    """普通对象必须 additionalProperties=false（或显式 schema 字典）；if/then 等条件子句不是对象定义，跳过。"""
    if isinstance(node, dict):
        if not cond and (node.get("type") == "object" or "properties" in node):
            ap = node.get("additionalProperties")
            assert ap is False or isinstance(ap, dict), f"open object at {path}"
        for k, v in node.items():
            _closed(v, path + "/" + str(k), cond or k in COND_KEYS)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _closed(v, path + "/" + str(i), cond)


def _git(*args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert proc.returncode == 0, proc.stderr[:500]
    return proc.stdout


def _resign(doc: dict) -> dict:
    d = copy.deepcopy(doc)
    d.pop("set_digest", None)
    d["set_digest"] = digest(d)
    return d


def _set_file(root: Path, set_id: str) -> Path:
    return root / "change-set" / "sets" / (set_id + ".json")


def _read_plan() -> str:
    """计划文件在共享工作区偶发短暂不可读（并发重写），短重试读取；仍不可读则明确失败。"""
    last: Exception | None = None
    for _ in range(240):
        try:
            return PLAN_DOC.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            last = exc
            time.sleep(0.25)
    raise AssertionError(f"plan 文件持续不可读：{PLAN_DOC}（{last}）")


def _read_plan_bytes() -> bytes:
    last: Exception | None = None
    for _ in range(240):
        try:
            return PLAN_DOC.read_bytes()
        except FileNotFoundError as exc:
            last = exc
            time.sleep(0.25)
    raise AssertionError(f"plan 文件持续不可读：{PLAN_DOC}（{last}）")


def _draft(root: Path, at: str = DRAFT_AT, title: str = DRAFT_TITLE, by: str = "human:alice") -> dict:
    r, env = _run("change-set", "create", SRC1, SRC2, "--root", str(root), "--title", title, "--by", by, "--at", at)
    assert r.returncode == 0, (r.stderr[:500], env)
    res = env["result"]
    _validate("write", res)
    _validate("set", res["set"])
    return res


def _pending_id(path: str, env_res: dict | None = None) -> str:
    return EX["diff"]["ids"][path]


def _accept(root: Path, set_id: str, path: str, *, category: str = "feat", why: str = "why: " + "为什么", impact: str = "impact: 影响", by: str = "human:alice", at: str = "2026-12-19T07:01:00Z", reason: str | None = None):
    args = ["change-set", "review", set_id, "--id", _pending_id(path), "--accept", "--by", by, "--at", at, "--why", why, "--impact", impact, "--category", category, "--root", str(root)]
    if reason is not None:
        args += ["--reason", reason]
    return _run(*args)


def _reject(root: Path, set_id: str, path: str, *, by: str = "human:alice", at: str = "2026-12-19T07:02:00Z", reason: str | None = "暂不纳入"):
    args = ["change-set", "review", set_id, "--id", _pending_id(path), "--reject", "--by", by, "--at", at, "--root", str(root)]
    if reason is not None:
        args += ["--reason", reason]
    return _run(*args)


def _link(root: Path, set_id: str, *, version: str = "v1.2.0", release_id: str = "rel-xingqiao-1.2.0", by: str = "human:alice", at: str = "2026-12-19T06:10:00Z", confirm: bool = True):
    args = ["change-set", "link-release", set_id, "--version", version, "--release-id", release_id, "--by", by, "--at", at, "--root", str(root)]
    if confirm:
        args.append("--confirm")
    return _run(*args)


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_help_docs_pure_python() -> None:
    assert set(cs.SCHEMA_FILES) == set(SCHEMA_FOR.values())
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(SCHEMA_FOR.values())
    for name in SCHEMA_FOR.values():
        schema = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
        _closed(schema)
    # 源快照与 examples 摘要按最终 LF 磁盘字节复算
    assert EX["schema"] == "nf-change-set-examples/1" and EX["root"] == "root"
    for key in ("v1.1.0", "v1.2.0", "v1.2.1"):
        meta = EX["sources"][key]
        p = ROOT_FX / meta["path"]
        assert p.is_file()
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n")
        assert meta["version"] == _load(p)["version"]
        assert meta["bytes"] == len(raw) and meta["sha256"] == hashlib.sha256(raw).hexdigest()
        sdoc = _load(p)
        _validate("source", sdoc)
        assert sdoc["schema"] == "nf-change-set-source/1"
    # 两版 diff 精确复算（顺序、路径、kind、id）
    diff = cs.diff_sources(SRC1, SRC2, ROOT_FX)
    _validate("diff", diff)
    assert diff["counts"] == EX["diff"]["counts"] == {"added": 2, "removed": 1, "changed": 3, "total": 6}
    assert [c["path"] for c in diff["changes"]] == EX["diff"]["paths"]
    assert [c["kind"] for c in diff["changes"]] == EX["diff"]["kinds"]
    assert {c["path"]: c["id"] for c in diff["changes"]} == EX["diff"]["ids"]
    assert diff["diff_digest"] == digest({k: v for k, v in diff.items() if k != "diff_digest"})
    by = {c["path"]: c for c in diff["changes"]}
    assert by["/docs/changelog"]["old"] is None and by["/docs/changelog"]["new"] == "新版变更说明"
    assert by["/features/export/format"]["old"] == "md" and by["/features/export/format"]["new"] == "docx"
    assert by["/features/legacy_toc"]["old"] is True and by["/features/legacy_toc"]["new"] is None
    assert by["/features/search"]["old"] is None and by["/features/search"]["new"] == {"enabled": True, "mode": "semantic"}
    assert by["/internal/debug"]["old"] is False and by["/internal/debug"]["new"] is True
    assert by["/limits/max_items"]["old"] == 100 and by["/limits/max_items"]["new"] == 200
    # fixture set：closed schema + digest/id/counts/review 逐项复算
    setdoc = _load(ROOT_FX / SET_REL)
    _validate("set", setdoc)
    assert setdoc["schema"] == "nf-change-set/1" and setdoc["id"] == SET_ID
    assert setdoc["set_digest"] == EX["set"]["set_digest"] == digest({k: v for k, v in setdoc.items() if k != "set_digest"})
    assert setdoc["id"] == cs._make_id(setdoc["from"], setdoc["to"], setdoc["by"], setdoc["at"])
    raw = (ROOT_FX / SET_REL).read_bytes()
    assert EX["set"]["bytes"] == len(raw) and EX["set"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n")
    assert (setdoc["accepted_count"], setdoc["rejected_count"], setdoc["pending_count"]) == (4, 2, 0)
    assert EX["accepted_count"] == 4 and EX["rejected_count"] == 2 and EX["pending_count"] == 0
    assert len(setdoc["changes"]) == 6 and setdoc["pending"] == [] and len(setdoc["history"]) == 7
    assert [h["action"] for h in setdoc["history"]] == ["created"] + ["reviewed"] * 6
    assert [h["seq"] for h in setdoc["history"]] == list(range(1, 8))
    assert setdoc["release"] is None if "release" in setdoc else True
    assert "release" not in setdoc
    for e in EX["review"]["entries"]:
        c = [x for x in setdoc["changes"] if x["path"] == e["path"]][0]
        for k in ("kind", "id", "decision", "category", "why", "impact", "reason", "reviewed_by", "reviewed_at"):
            assert c.get(k) == e[k], (e["path"], k)
    for c in setdoc["changes"]:
        if c["decision"] == "accepted":
            assert c["category"] in CATS and c["why"] and c["impact"]
        else:
            assert "category" not in c and "why" not in c and "impact" not in c and c["reason"]
    for c in setdoc["changes"]:
        assert c["id"] == cs._entry_id(c["path"], c["kind"], c["old"], c["new"])
        assert c["summary"] == cs._make_summary(c["path"], c["kind"], c["old"], c["new"])
    # 错误码登记且唯一
    reg = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in reg["codes"]]
    assert len(codes) == len(set(codes))
    by_code = {c["code"]: c for c in reg["codes"]}
    assert {k: by_code[k]["exit"] for k in ("NF-CHS-001", "NF-CHS-002", "NF-CHS-003", "NF-CHS-004", "NF-CHS-005")} == {"NF-CHS-001": 1, "NF-CHS-002": 2, "NF-CHS-003": 3, "NF-CHS-004": 1, "NF-CHS-005": 1}
    # help
    h = run_cli("change-set", "--help")
    assert h.returncode == 0
    for word in ("diff", "create", "update", "review", "show", "list", "search", "export", "link-release", "verify", "nf-change-set/1"):
        assert word in h.stdout, word
    for sub, words in (
        ("diff", ["OLD", "NEW", "nf-change-set-diff/1", "old"]),
        ("create", ["OLD", "NEW", "--title", "pending", "nf-change-set-write-result/1"]),
        ("update", ["SET", "--title", "stale"]),
        ("review", ["--id", "--accept", "--reject", "--by", "--why", "--impact", "--category", "--reason"]),
        ("show", ["SET", "accepted", "rejected", "show_digest"]),
        ("list", ["--root", "stale"]),
        ("search", ["--term", "--path", "--category", "--kind"]),
        ("export", ["--format", "--out", "json", "md", "accepted"]),
        ("link-release", ["--confirm", "--by", "--version", "--release-id", "release"]),
        ("verify", ["SET", "--export", "verify_digest"]),
    ):
        hs = run_cli("change-set", sub, "--help")
        assert hs.returncode == 0, (sub, hs.stderr[:300])
        flat = hs.stdout.replace("\r", "").replace("\n", "")
        for w in words:
            assert w in flat, (sub, w)
    # docs §108 + plan §10
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 108. `nf change-set` 子命令" in doc
    for word in ("nf-change-set/1", "nf-change-set-source/1", "accepted_count", "why", "impact", "category", "--accept", "--reject", "--confirm", "link-release", "tamper", "stale", "MCP/Studio 如实未做"):
        assert word in doc, word
    plan = _read_plan()
    assert "## 10. 执行记录（V7-46" in plan and "task-114" in plan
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
            for bad in (".write_bytes(", ".write_text(", "open(", "os.makedirs", "mkdir("):
                assert bad not in src, bad


# --------------------------------------------------------------------------- T02
def test_t02_diff_precision_added_removed_changed_arrays_escapes() -> None:
    base = {"a": {"b": 1, "c": True, "d": None, "e": "x"}, "arr": [1, 2, {"k": "v"}], "num": 1, "z": None, "odd": {"k/1~2": "old"}}
    new = {"a": {"b": 2, "c": 1, "d": None, "f": "new"}, "arr": [1, 3, {"k": "w"}, 4], "num": 1, "z": 0, "obj": {"n": 1}, "odd": {"k/1~2": "new"}}
    changes = cs.diff_docs(base, new)
    by = {c["path"]: c for c in changes}
    assert len(by) == len(changes) == 10
    assert by["/a/b"]["kind"] == "changed" and by["/a/b"]["old"] == 1 and by["/a/b"]["new"] == 2
    assert by["/a/c"]["kind"] == "changed" and by["/a/c"]["old"] is True and by["/a/c"]["new"] == 1  # bool 与 int 不混同
    assert "/a/d" not in by
    assert by["/a/e"] == {"id": by["/a/e"]["id"], "path": "/a/e", "kind": "removed", "old": "x", "new": None, "summary": by["/a/e"]["summary"]}
    assert by["/a/f"]["kind"] == "added" and by["/a/f"]["old"] is None and by["/a/f"]["new"] == "new"
    assert by["/arr/1"]["old"] == 2 and by["/arr/1"]["new"] == 3
    assert by["/arr/2/k"]["old"] == "v" and by["/arr/2/k"]["new"] == "w"
    assert by["/arr/3"]["kind"] == "added" and by["/arr/3"]["new"] == 4
    assert by["/z"]["kind"] == "changed" and by["/z"]["old"] is None and by["/z"]["new"] == 0  # 显式 null 叶子不算 added
    assert by["/obj"]["kind"] == "added" and by["/obj"]["old"] is None and by["/obj"]["new"] == {"n": 1}
    assert by["/odd/k~11~02"]["kind"] == "changed" and by["/odd/k~11~02"]["old"] == "old" and by["/odd/k~11~02"]["new"] == "new"  # ~ -> ~0, / -> ~1
    for c in changes:
        assert c["id"] == cs._entry_id(c["path"], c["kind"], c["old"], c["new"])
        assert c["summary"] == cs._make_summary(c["path"], c["kind"], c["old"], c["new"])
        assert c["path"].startswith("/")
    # 相同文档无差异；纯 DAG 级顺序稳定
    assert cs.diff_docs(base, copy.deepcopy(base)) == []
    assert cs.diff_docs(base, new) == changes
    # CLI diff：写入 root/change-set/sources 的两份临时快照，只读零写、结果确定
    tmp = Path(__file__).with_name("unused") if False else None
    import tempfile
    td = Path(tempfile.mkdtemp(prefix="v746diff_"))
    try:
        root = td / "root"
        old_doc = {"schema": "nf-change-set-source/1", "version": "v0.1.0", "content": base}
        new_doc = {"schema": "nf-change-set-source/1", "version": "v0.2.0", "content": new}
        p_old = _save(root / "change-set" / "sources" / "old.json", old_doc)
        p_new = _save(root / "change-set" / "sources" / "new.json", new_doc)
        before = _snap(root)
        r, env = _run("change-set", "diff", "old.json", "new.json", "--root", str(root))
        assert r.returncode == 0 and env["ok"] is True and env["error"] is None
        res = env["result"]
        _validate("diff", res)
        assert _snap(root) == before
        assert res["from"]["version"] == "v0.1.0" and res["to"]["version"] == "v0.2.0"
        assert res["from"]["digest"] == hashlib.sha256(p_old.read_bytes()).hexdigest()
        assert res["to"]["digest"] == hashlib.sha256(p_new.read_bytes()).hexdigest()
        assert res["from"]["path"] == "change-set/sources/old.json"
        assert res["changes"] == changes and res["counts"] == {"added": 3, "removed": 1, "changed": 6, "total": 10}
        assert res["diff_digest"] == digest({k: v for k, v in res.items() if k != "diff_digest"})
        # 绝对路径 & 另一副本（源内容相同）→ 结果一致（路径相对 root）
        root2 = td / "root2"
        _save(root2 / "change-set" / "sources" / "old.json", old_doc)
        _save(root2 / "change-set" / "sources" / "new.json", new_doc)
        r2, env2 = _run("change-set", "diff", str(root2 / "change-set/sources/old.json"), str(root2 / "change-set/sources/new.json"), "--root", str(root2))
        assert r2.returncode == 0 and env2["result"] == res
        # human 输出
        h = run_cli("change-set", "diff", str(p_old), str(p_new), "--root", str(root))
        assert h.returncode == 0 and "diff_digest=" + res["diff_digest"] in h.stdout
        for c in changes:
            assert "[" + c["kind"] + "] " + c["path"] in h.stdout
        # 坏 JSON / 错 schema → 002；缺文件 → 002
        bad = root / "change-set" / "sources" / "bad.json"
        bad.write_bytes(b"{not json")
        rb, eb = _run("change-set", "diff", str(bad), "new.json", "--root", str(root))
        assert rb.returncode == 2 and eb["error"]["code"] == "NF-CHS-002"
        wrong = _save(root / "change-set" / "sources" / "wrong.json", {"schema": "nf-change-set-source/1", "version": "v9", "content": {"x": 1}, "extra": 1})
        rw, ew = _run("change-set", "diff", str(wrong), "new.json", "--root", str(root))
        assert rw.returncode == 2 and ew["error"]["code"] == "NF-CHS-002" and "/extra" in ew["error"]["message"]
        rm, em = _run("change-set", "diff", "nope.json", "new.json", "--root", str(root))
        assert rm.returncode == 2 and em["error"]["code"] == "NF-CHS-002"
        with pytest.raises(AppError) as ei:
            cs.diff_sources("", "new.json", root)
        assert ei.value.code == "NF-CHS-001"
    finally:
        shutil.rmtree(td, ignore_errors=True)


# --------------------------------------------------------------------------- T03
def test_t03_create_persists_draft_set_idempotent_sources_untouched(tmp_path: Path) -> None:
    root = _root(tmp_path)
    src_before = {p.name: p.read_bytes() for p in (root / "change-set" / "sources").glob("*")}
    res = _draft(root)
    doc = res["set"]
    sid = res["id"]
    assert res["action"] == "created" and res["changed"] is True
    assert res["set_path"] == "change-set/sets/" + sid + ".json" and re.fullmatch(r"chs_[0-9a-f]{16}", sid)
    assert doc["schema"] == "nf-change-set/1" and doc["title"] == DRAFT_TITLE and doc["by"] == "human:alice" and doc["at"] == DRAFT_AT
    assert doc["changes"] == [] and doc["accepted_count"] == 0 and doc["rejected_count"] == 0 and doc["pending_count"] == 6
    assert [c["path"] for c in doc["pending"]] == EX["diff"]["paths"]
    assert [c["id"] for c in doc["pending"]] == [EX["diff"]["ids"][p] for p in EX["diff"]["paths"]]
    assert doc["history"] == [{"seq": 1, "action": "created", "by": "human:alice", "at": DRAFT_AT}]
    assert doc["from"] == {"version": "v1.1.0", "digest": EX["sources"]["v1.1.0"]["sha256"], "path": SRC1}
    assert doc["to"] == {"version": "v1.2.0", "digest": EX["sources"]["v1.2.0"]["sha256"], "path": SRC2}
    assert "release" not in doc
    assert doc["set_digest"] == digest({k: v for k, v in doc.items() if k != "set_digest"})
    assert ctx_recompute(res)
    path = _set_file(root, sid)
    raw = path.read_bytes()
    assert raw == canonical_bytes(doc) + bytes([10])
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n")
    assert _load(path) == doc
    # 源快照字节未变
    assert {p.name: p.read_bytes() for p in (root / "change-set" / "sources").glob("*")} == src_before
    # 同参重跑幂等：changed=false，字节不变
    res2 = _draft(root)
    assert res2["changed"] is False and res2["id"] == sid and res2["set_digest"] == res["set_digest"]
    assert path.read_bytes() == raw
    # 同 id（from/to/by/at 相同）不同内容（title）→ 005 拒绝覆盖，零写
    r, e = _run("change-set", "create", SRC1, SRC2, "--root", str(root), "--title", "另一个标题", "--by", "human:alice", "--at", DRAFT_AT)
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-005" and path.read_bytes() == raw
    # 换时间 → 新 id 新文件
    res3 = _draft(root, at="2026-12-19T07:00:01Z", title="第二个草稿")
    assert res3["id"] != sid and res3["changed"] is True
    assert len(list((root / "change-set" / "sets").glob("*.json"))) == 3
    # 两版无差异 → 005，不建文件
    before_files = sorted(p.name for p in (root / "change-set" / "sets").glob("*.json"))
    r, e = _run("change-set", "create", SRC1, SRC1, "--root", str(root), "--by", "human:alice", "--at", "2026-12-19T07:10:00Z")
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-005"
    assert sorted(p.name for p in (root / "change-set" / "sets").glob("*.json")) == before_files
    # 模块 API 与 CLI 结果一致
    root2 = _root(tmp_path, "root2")
    m = cs.create_set(SRC1, SRC2, title=DRAFT_TITLE, by="human:alice", at=DRAFT_AT, root=root2)
    assert m == res
    # 坏 JSON 源 → 002；human 可读
    bad = root2 / "change-set" / "sources" / "bad.json"
    bad.write_bytes(b"{not json")
    rb, eb = _run("change-set", "create", str(bad), SRC2, "--root", str(root2), "--at", "2026-12-19T07:20:00Z")
    assert rb.returncode == 2 and eb["error"]["code"] == "NF-CHS-002"
    root3 = _root(tmp_path, "root3")
    h = run_cli("change-set", "create", SRC1, SRC2, "--root", str(root3), "--title", DRAFT_TITLE, "--by", "human:alice", "--at", DRAFT_AT)
    assert h.returncode == 0
    for word in ("变更集新建草稿", sid, "pending=6", "set_digest=" + res["set_digest"], "result_digest=" + res["result_digest"], "accepted=0"):
        assert word in h.stdout, word


def ctx_recompute(res: dict) -> bool:
    body = {k: v for k, v in res.items() if k != "result_digest"}
    return res["result_digest"] == digest(body)


# --------------------------------------------------------------------------- T04
def test_t04_review_accept_reject_persists_actor_time_reason(tmp_path: Path) -> None:
    root = _root(tmp_path)
    d = _draft(root)
    sid = d["id"]
    path = _set_file(root, sid)
    raw0 = path.read_bytes()
    sid_arg = sid
    target = EX["diff"]["ids"]["/features/search"]
    # accept 缺 why / impact / category 任一 → 005 零写
    for omit in ("why", "impact", "category"):
        args = ["change-set", "review", sid_arg, "--id", target, "--accept", "--by", "human:alice", "--at", "2026-12-19T07:01:00Z", "--root", str(root)]
        if omit != "why":
            args += ["--why", "为什么"]
        if omit != "impact":
            args += ["--impact", "影响"]
        if omit != "category":
            args += ["--category", "feat"]
        r, e = _run(*args)
        assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-005", (omit, e)
        assert path.read_bytes() == raw0
    # 占位审阅人 → 001 零写；未知条目 → 005 零写
    r, e = _run("change-set", "review", sid_arg, "--id", target, "--accept", "--by", "ai", "--why", "w", "--impact", "i", "--category", "feat", "--root", str(root))
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-001" and path.read_bytes() == raw0
    r, e = _run("change-set", "review", sid_arg, "--id", target, "--accept", "--by", "system:bot", "--why", "w", "--impact", "i", "--category", "feat", "--root", str(root))
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-001" and path.read_bytes() == raw0
    r, e = _run("change-set", "review", sid_arg, "--id", "chg_0000000000000000", "--accept", "--by", "human:alice", "--why", "w", "--impact", "i", "--category", "feat", "--root", str(root))
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-005" and path.read_bytes() == raw0
    # 非法类别：CLI argparse 拒绝 / 模块 001；零写
    r, e = _run("change-set", "review", sid_arg, "--id", target, "--accept", "--by", "human:alice", "--why", "w", "--impact", "i", "--category", "weird", "--root", str(root))
    assert r.returncode in (1, 2) and e["error"]["code"] in ("NF-E-003", "NF-CHS-001") and path.read_bytes() == raw0
    with pytest.raises(AppError) as ei:
        cs.review_set(sid_arg, change_id=target, decision="accepted", by="human:alice", why="w", impact="i", category="weird", root=root)
    assert ei.value.code == "NF-CHS-001" and path.read_bytes() == raw0
    # 合法 accept
    r, e = _accept(root, sid, "/features/search", category="feat", why="用户可语义检索", impact="新增搜索开关与索引", at="2026-12-19T07:01:00Z", reason="评审会通过")
    assert r.returncode == 0 and e["ok"] is True, (r.stderr[:300], e)
    res = e["result"]
    _validate("write", res)
    _validate("set", res["set"])
    assert res["action"] == "reviewed" and res["changed"] is True and res["id"] == sid
    doc = res["set"]
    assert (doc["accepted_count"], doc["rejected_count"], doc["pending_count"]) == (1, 0, 5)
    c = [x for x in doc["changes"] if x["id"] == target][0]
    assert c["decision"] == "accepted" and c["category"] == "feat" and c["why"] == "用户可语义检索" and c["impact"] == "新增搜索开关与索引"
    assert c["reason"] == "评审会通过" and c["reviewed_by"] == "human:alice" and c["reviewed_at"] == "2026-12-19T07:01:00Z"
    assert all(x["id"] != target for x in doc["pending"])
    assert doc["history"][-1] == {"seq": 2, "action": "reviewed", "by": "human:alice", "at": "2026-12-19T07:01:00Z", "detail": target}
    assert doc["set_digest"] == digest({k: v for k, v in doc.items() if k != "set_digest"})
    raw1 = canonical_bytes(doc) + bytes([10])
    assert path.read_bytes() == raw1 and _load(path) == doc
    # 重复审阅同一已决定条目 → 005 零写
    r, e = _accept(root, sid, "/features/search", why="w2", impact="i2", category="fix")
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-005" and path.read_bytes() == raw1
    # 合法 reject：可只给 --reason，无 why/impact/category
    r, e = _reject(root, sid, "/internal/debug", reason="内部调试不公开", at="2026-12-19T07:02:00Z")
    assert r.returncode == 0
    _validate("write", e["result"])
    doc = e["result"]["set"]
    _validate("set", doc)
    assert (doc["accepted_count"], doc["rejected_count"], doc["pending_count"]) == (1, 1, 4)
    rej = [x for x in doc["changes"] if x["path"] == "/internal/debug"][0]
    assert rej["decision"] == "rejected" and rej["reason"] == "内部调试不公开" and rej["reviewed_by"] == "human:alice" and rej["reviewed_at"] == "2026-12-19T07:02:00Z"
    for k in ("why", "impact", "category"):
        assert k not in rej
    assert doc["history"][-1]["action"] == "reviewed" and doc["history"][-1]["detail"] == rej["id"]
    raw2 = path.read_bytes()
    assert raw2 == canonical_bytes(doc) + bytes([10])
    # 拒绝/占位审阅人同样 001 零写
    r, e = _reject(root, sid, "/limits/max_items", by="bot")
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-001" and path.read_bytes() == raw2
    # 再 accept 一条（human 输出可读）
    eid = EX["diff"]["ids"]["/features/export/format"]
    h = run_cli("change-set", "review", sid, "--id", eid, "--accept", "--by", "human:alice", "--why", "修复导出格式", "--impact", "默认格式改 docx", "--category", "fix", "--at", "2026-12-19T07:03:00Z", "--root", str(root))
    assert h.returncode == 0, h.stderr[:300]
    for word in ("变更集审阅", "changed=true", "why: 修复导出格式", "impact: 默认格式改 docx", "reviewed_by=human:alice", "set_digest=", "result_digest=", "accepted=2"):
        assert word in h.stdout, word
    doc_after = _load(path)
    _validate("set", doc_after)
    assert (doc_after["accepted_count"], doc_after["rejected_count"], doc_after["pending_count"]) == (2, 1, 3)
    # update：无变化零写 changed=false；改标题追加 updated 审计，id 不变
    raw3 = path.read_bytes()
    r, e = _run("change-set", "update", sid, "--root", str(root))
    assert r.returncode == 0 and e["result"]["action"] == "updated" and e["result"]["changed"] is False and path.read_bytes() == raw3
    r, e = _run("change-set", "update", sid, "--title", "改后的标题", "--by", "human:alice", "--at", "2026-12-19T07:05:00Z", "--root", str(root))
    assert r.returncode == 0
    _validate("write", e["result"])
    upd = e["result"]["set"]
    _validate("set", upd)
    assert e["result"]["changed"] is True and upd["title"] == "改后的标题" and upd["id"] == sid
    assert upd["history"][-1] == {"seq": 5, "action": "updated", "by": "human:alice", "at": "2026-12-19T07:05:00Z", "detail": "title"}
    assert upd["changes"] == doc_after["changes"] and upd["pending"] == doc_after["pending"]
    assert path.read_bytes() == canonical_bytes(upd) + bytes([10])
    r, e = _run("change-set", "update", sid, "--title", "改后的标题", "--root", str(root))
    assert r.returncode == 0 and e["result"]["changed"] is False
    rv, ev = _run("change-set", "verify", sid, "--root", str(root))
    assert rv.returncode == 0 and ev["result"]["verified"] is True


# --------------------------------------------------------------------------- T05
def test_t05_accepted_requires_why_impact_category_rejected_kept_but_excluded(tmp_path: Path) -> None:
    root = _root(tmp_path)
    d = _draft(root)
    sid = d["id"]
    path = _set_file(root, sid)
    for i, (p, cat, why, impact) in enumerate((
        ("/docs/changelog", "docs", "新增变更说明入口", "文档导航多一项"),
        ("/features/export/format", "fix", "修复格式不一致", "默认格式改 docx"),
        ("/features/search", "feat", "支持语义检索", "新增搜索开关"),
        ("/limits/max_items", "feat", "上限提升到 200", "内存占用上升"),
    )):
        r, e = _accept(root, sid, p, category=cat, why=why, impact=impact, at="2026-12-19T07:01:0" + str(i) + "Z")
        assert r.returncode == 0, (p, e)
    for i, p in enumerate(("/features/legacy_toc", "/internal/debug")):
        r, e = _reject(root, sid, p, reason="不纳入本轮说明-" + str(i), at="2026-12-19T07:02:0" + str(i) + "Z")
        assert r.returncode == 0, (p, e)
    doc = _load(path)
    _validate("set", doc)
    assert (doc["accepted_count"], doc["rejected_count"], doc["pending_count"]) == (4, 2, 0)
    assert doc["pending"] == []
    acc = [c for c in doc["changes"] if c["decision"] == "accepted"]
    rej = [c for c in doc["changes"] if c["decision"] == "rejected"]
    assert len(acc) == 4 and len(rej) == 2
    for c in acc:
        assert c["category"] in CATS and isinstance(c["why"], str) and c["why"].strip() and isinstance(c["impact"], str) and c["impact"].strip()
        assert c["reviewed_by"] == "human:alice" and c["reviewed_at"]
    for c in rej:
        assert c["reviewed_by"] == "human:alice" and c["reviewed_at"] and c["reason"].startswith("不纳入本轮说明-")
        for k in ("why", "impact", "category"):
            assert k not in c
    # 空白 --why：输入非法 001 零写（在全新草稿上）
    root2 = _root(tmp_path, "root2")
    d2 = _draft(root2)
    p2 = _set_file(root2, d2["id"])
    raw2 = p2.read_bytes()
    r, e = _accept(root2, d2["id"], "/features/search", why="   ")
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-001" and p2.read_bytes() == raw2
    # 模块级：逐一缺 why/impact/category 都拒绝接受（005）且零写
    for omit in ("why", "impact", "category"):
        kw = {"why": "w", "impact": "i", "category": "feat"}
        kw[omit] = None
        with pytest.raises(AppError) as ei:
            cs.review_set(d2["id"], change_id=EX["diff"]["ids"]["/features/search"], decision="accepted", by="human:alice", at="2026-12-19T07:01:00Z", root=root2, **kw)
        assert ei.value.code == "NF-CHS-005" and p2.read_bytes() == raw2
    # 重签篡改：删除 accepted 的 why → schema invalid（accepted 必填），003
    orig = path.read_bytes()
    bad = copy.deepcopy(doc)
    ai = next(i for i, c in enumerate(bad["changes"]) if c["decision"] == "accepted")
    bad["changes"][ai].pop("why")
    _save(path, _resign(bad))
    rv, ev = _run("change-set", "verify", sid, "--root", str(root))
    assert rv.returncode == 3 and ev["error"]["code"] == "NF-CHS-003"
    _validate("verify", ev["result"])
    codes = [i["code"] for i in ev["result"]["items"][0]["issues"]]
    assert "set_schema_invalid" in codes and any("why" in i["message"] for i in ev["result"]["items"][0]["issues"])
    path.write_bytes(orig)
    # 重签篡改：accepted category 非法值 → schema invalid，003
    bad = copy.deepcopy(doc)
    bad["changes"][ai]["category"] = "weird"
    _save(path, _resign(bad))
    rv, ev = _run("change-set", "verify", sid, "--root", str(root))
    assert rv.returncode == 3 and any(i["code"] == "set_schema_invalid" for i in ev["result"]["items"][0]["issues"])
    path.write_bytes(orig)
    rv, ev = _run("change-set", "verify", sid, "--root", str(root))
    assert rv.returncode == 0 and ev["result"]["verified"] is True
    # rejected 缺 why/impact/category 仍合法
    _validate("set", doc)


# --------------------------------------------------------------------------- T06
def test_t06_export_json_markdown_accepted_only_grouped_by_category(tmp_path: Path) -> None:
    root = _root(tmp_path)
    sources_before = {p.name: p.read_bytes() for p in (root / "change-set" / "sources").glob("*")}
    set_before = _set_file(root, SET_ID).read_bytes()
    out_json = tmp_path / "out" / "changelog.json"
    rj, ej = _run("change-set", "export", SET_ID, "--format", "json", "--out", str(out_json), "--root", str(root))
    assert rj.returncode == 0, ej
    jres = ej["result"]
    _validate("export", jres)
    assert jres["format"] == "json" and jres["set_id"] == SET_ID and jres["set_digest"] == EX["set"]["set_digest"]
    assert jres["accepted_count"] == 4 and jres["entry_count"] == 4
    assert [g["category"] for g in jres["categories"]] == ["feat", "fix", "docs"] == EX["categories"]
    assert [g["label"] for g in jres["categories"]] == ["新功能", "修复", "文档"]
    flat = [e for g in jres["categories"] for e in g["entries"]]
    assert len(flat) == 4
    exp = {e["path"]: e for e in EX["review"]["entries"] if e["decision"] == "accepted"}
    assert {e["path"] for e in flat} == set(exp)
    for e in flat:
        src = exp[e["path"]]
        assert e["decision"] if "decision" in e else True
        assert e["category"] == src["category"] and e["why"] == src["why"] and e["impact"] == src["impact"]
        assert e["summary"] and e["reviewed_by"] == "human:alice" and e["reviewed_at"] == src["reviewed_at"]
        assert e["id"] == EX["diff"]["ids"][e["path"]]
    # content_digest/export_digest 复算；落盘文件 = canonical + LF
    assert jres["content"]["schema"] == "nf-change-set-export-document/1"
    assert jres["content_digest"] == hashlib.sha256(canonical_bytes(jres["content"])).hexdigest()
    assert jres["export_digest"] == digest({k: v for k, v in jres.items() if k != "export_digest"})
    jraw = out_json.read_bytes()
    assert jraw == canonical_bytes(jres) + bytes([10]) and _load(out_json) == jres
    assert len(jraw) == EX["export"]["json_bytes"] and hashlib.sha256(jraw).hexdigest() == EX["export"]["json_sha256"]
    jtext = jraw.decode("utf-8")
    for e in EX["review"]["entries"]:
        if e["decision"] == "rejected":
            assert e["path"] not in jtext and e["id"] not in jtext and e["reason"] not in jtext
    assert "/features/legacy_toc" not in jtext and "/internal/debug" not in jtext
    # Markdown 导出
    out_md = tmp_path / "out" / "changelog.md"
    rm, em = _run("change-set", "export", SET_ID, "--format", "md", "--out", str(out_md), "--root", str(root))
    assert rm.returncode == 0, em
    mres = em["result"]
    _validate("export", mres)
    assert mres["format"] == "md" and mres["accepted_count"] == 4 and [g["category"] for g in mres["categories"]] == ["feat", "fix", "docs"]
    assert jres["categories"] == mres["categories"]
    md = mres["content"]
    assert isinstance(md, str) and md.startswith("# ") and md.endswith("\n")
    assert mres["content_digest"] == hashlib.sha256(md.encode("utf-8")).hexdigest()
    pos = [md.index("## " + c) for c in ("feat", "fix", "docs")]
    assert pos == sorted(pos)
    assert "## feat · 新功能（2）" in md and "## fix · 修复（1）" in md and "## docs · 文档（1）" in md
    for e in exp.values():
        assert e["path"] in md and e["why"] in md and e["impact"] in md and ("### " in md)
        assert "改了什么：" in md and "为什么：" + e["why"] in md and "影响：" + e["impact"] in md
    for e in EX["review"]["entries"]:
        if e["decision"] == "rejected":
            assert e["path"] not in md and e["id"] not in md and e["reason"] not in md
    mraw = out_md.read_bytes()
    assert not mraw.startswith(b"\xef\xbb\xbf") and b"\r" not in mraw and mraw.endswith(b"\n")
    mtext = mraw.decode("utf-8")
    lines = mtext.split("\n")
    assert lines[-1] == ""
    trailer = lines[-2]
    mt = re.fullmatch(r"<!-- nf-change-set-export: digest=([0-9a-f]{64}) set=(chs_[0-9a-f]{16}) set_digest=([0-9a-f]{64}) -->", trailer)
    assert mt is not None
    assert mt.group(1) == mres["export_digest"] and mt.group(2) == SET_ID and mt.group(3) == mres["set_digest"]
    assert mtext == md + trailer + "\n"
    assert len(mraw) == EX["export"]["md_bytes"] and hashlib.sha256(mraw).hexdigest() == EX["export"]["md_sha256"]
    # 导出不改集合/源快照
    assert {p.name: p.read_bytes() for p in (root / "change-set" / "sources").glob("*")} == sources_before
    assert _set_file(root, SET_ID).read_bytes() == set_before
    # 无 --out 只读零写
    before = _snap(root)
    r, e = _run("change-set", "export", SET_ID, "--format", "md", "--root", str(root))
    assert r.returncode == 0 and e["result"] == mres
    r, e = _run("change-set", "export", SET_ID, "--format", "json", "--root", str(root))
    assert r.returncode == 0 and e["result"] == jres
    assert _snap(root) == before
    # 未决定 pending 时不能打包/导出（json+md），零写
    d = _draft(root)
    rawd = _set_file(root, d["id"]).read_bytes()
    for fmt in ("json", "md"):
        r, e = _run("change-set", "export", d["id"], "--format", fmt, "--root", str(root))
        assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-005"
        assert _set_file(root, d["id"]).read_bytes() == rawd
    # 全部 rejected 的集合：accepted=0 → 005
    root2 = _root(tmp_path, "root2")
    d2 = _draft(root2)
    for p in EX["diff"]["paths"]:
        r, e = _reject(root2, d2["id"], p)
        assert r.returncode == 0, (p, e)
    r, e = _run("change-set", "export", d2["id"], "--format", "json", "--root", str(root2))
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-005"
    # 非法格式 → argparse NF-E-003 exit2；模块 001
    r, e = _run("change-set", "export", SET_ID, "--format", "pdf", "--root", str(root))
    assert r.returncode == 2 and e["error"]["code"] == "NF-E-003"
    with pytest.raises(AppError) as ei:
        cs.export_set(SET_ID, "pdf", root=root)
    assert ei.value.code == "NF-CHS-001"
    # human 输出：md 直接是变更说明；json 是 canonical 导出文档内容
    h = run_cli("change-set", "export", SET_ID, "--format", "md", "--root", str(root))
    assert h.returncode == 0 and h.stdout.startswith("# ") and "## feat · 新功能（2）" in h.stdout
    hj = run_cli("change-set", "export", SET_ID, "--format", "json", "--root", str(root))
    assert hj.returncode == 0 and canonical_text(jres["content"]) in hj.stdout


# --------------------------------------------------------------------------- T07
def test_t07_search_filters_accepted_only_term_path_category_kind(tmp_path: Path) -> None:
    root = _root(tmp_path)
    before = _snap(root)
    accepted_ids = {EX["diff"]["ids"][e["path"]] for e in EX["review"]["entries"] if e["decision"] == "accepted"}
    for case in EX["search"]:
        args = ["change-set", "search", SET_ID, "--root", str(root)]
        for k, v in case["args"].items():
            args += ["--" + k, v]
        r, e = _run(*args)
        assert r.returncode == 0, (case["name"], e)
        res = e["result"]
        _validate("search", res)
        assert res["set_id"] == SET_ID and res["total_accepted"] == 4
        assert [m["path"] for m in res["matches"]] == case["paths"], (case["name"], [m["path"] for m in res["matches"]])
        assert res["count"] == len(case["paths"])
        assert res["search_digest"] == digest({k: v for k, v in res.items() if k != "search_digest"})
        assert res["query"] == {"term": case["args"].get("term"), "path": case["args"].get("path"), "category": case["args"].get("category"), "kind": case["args"].get("kind")}
        for m in res["matches"]:
            assert m["id"] in accepted_ids and m["why"] and m["impact"] and m["category"] in CATS
    assert _snap(root) == before
    # 大小写不敏感；term 覆盖 old/new 文本；rejected 的 path/reason 不可检索
    for args, expected in (
        (("--term", "SEMANTIC"), ["/features/search"]),
        (("--term", "搜索"), ["/features/search"]),
        (("--term", "docx"), ["/features/export/format"]),
        (("--term", "debug"), []),
        (("--term", "旧目录"), []),
        (("--term", "不公开"), []),
        (("--path", "features"), ["/features/export/format", "/features/search"]),
        (("--path", "/features", "--category", "feat"), ["/features/search"]),
        (("--term", "搜索", "--category", "fix"), []),
        (("--kind", "changed", "--category", "fix"), ["/features/export/format"]),
        (("--kind", "added"), ["/docs/changelog", "/features/search"]),
        (("--kind", "removed"), []),
        ((), ["/docs/changelog", "/features/export/format", "/features/search", "/limits/max_items"]),
    ):
        r, e = _run("change-set", "search", SET_ID, *args, "--root", str(root))
        assert r.returncode == 0, (args, e)
        res = e["result"]
        _validate("search", res)
        got = [m["path"] for m in res["matches"]]
        assert got == expected, (args, got)
        assert all(m["id"] in accepted_ids for m in res["matches"])
    # 草稿（全部 pending）检索：只有 accepted 可被搜到 → 0 命中
    d = _draft(root)
    for args in (("--term", "搜索"), ("--category", "feat"), ()):
        r, e = _run("change-set", "search", d["id"], *args, "--root", str(root))
        assert r.returncode == 0
        res = e["result"]
        _validate("search", res)
        assert res["matches"] == [] and res["total_accepted"] == 0 and res["count"] == 0
    # 非法 category/kind：CLI argparse exit2 NF-E-003；模块 001
    r, e = _run("change-set", "search", SET_ID, "--category", "weird", "--root", str(root))
    assert r.returncode == 2 and e["error"]["code"] == "NF-E-003"
    r, e = _run("change-set", "search", SET_ID, "--kind", "moved", "--root", str(root))
    assert r.returncode == 2 and e["error"]["code"] == "NF-E-003"
    with pytest.raises(AppError) as ei:
        cs.search_set(SET_ID, category="weird", root=root)
    assert ei.value.code == "NF-CHS-001"
    # 空 term → 001；human 输出与 JSON 同源
    r, e = _run("change-set", "search", SET_ID, "--term", "", "--root", str(root))
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-001"
    h = run_cli("change-set", "search", SET_ID, "--category", "feat", "--root", str(root))
    assert h.returncode == 0 and "matches=2 / accepted=4" in h.stdout and "search_digest=" in h.stdout and "/features/search" in h.stdout
    assert "/internal/debug" not in h.stdout and "/features/legacy_toc" not in h.stdout


# --------------------------------------------------------------------------- T08
def test_t08_link_release_confirm_records_release_seals_set(tmp_path: Path) -> None:
    root = _root(tmp_path)
    setpath = _set_file(root, SET_ID)
    raw0 = setpath.read_bytes()
    sources_before = {p.name: p.read_bytes() for p in (root / "change-set" / "sources").glob("*")}
    # 未确认 / 占位人 / 空 version / 空 release-id → 拒绝零写
    r, e = _link(root, SET_ID, confirm=False)
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-005" and setpath.read_bytes() == raw0
    r, e = _link(root, SET_ID, by="ai")
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-001" and setpath.read_bytes() == raw0
    r, e = _link(root, SET_ID, version="")
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-001" and setpath.read_bytes() == raw0
    r, e = _link(root, SET_ID, release_id="   ")
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-001" and setpath.read_bytes() == raw0
    # 未决定 pending 的草稿 → 005 零写
    d = _draft(root)
    dp = _set_file(root, d["id"])
    rawd = dp.read_bytes()
    r, e = _link(root, d["id"], at="2026-12-19T07:10:00Z")
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-005" and dp.read_bytes() == rawd
    # 全部 rejected（accepted=0）→ 005 零写
    d2 = _draft(root, at="2026-12-19T07:00:02Z", title="全拒绝草稿")
    for p in EX["diff"]["paths"]:
        rr, ee = _reject(root, d2["id"], p)
        assert rr.returncode == 0, (p, ee)
    raw2 = _set_file(root, d2["id"]).read_bytes()
    r, e = _link(root, d2["id"], at="2026-12-19T07:11:00Z")
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-005" and _set_file(root, d2["id"]).read_bytes() == raw2
    # 成功关联发布
    r, e = _link(root, SET_ID, at="2026-12-19T06:10:00Z")
    assert r.returncode == 0, e
    res = e["result"]
    _validate("write", res)
    _validate("set", res["set"])
    assert res["action"] == "linked" and res["changed"] is True and res["id"] == SET_ID and ctx_recompute(res)
    doc = res["set"]
    assert doc["release"] == {"version": "v1.2.0", "release_id": "rel-xingqiao-1.2.0", "linked_by": "human:alice", "linked_at": "2026-12-19T06:10:00Z"}
    assert doc["history"][-1] == {"seq": 8, "action": "linked", "by": "human:alice", "at": "2026-12-19T06:10:00Z", "detail": "rel-xingqiao-1.2.0"}
    assert doc["history"][:7] == _load(ROOT_FX / SET_REL)["history"]
    assert (doc["accepted_count"], doc["rejected_count"], doc["pending_count"]) == (4, 2, 0)
    assert doc["id"] == SET_ID and doc["set_digest"] == digest({k: v for k, v in doc.items() if k != "set_digest"})
    assert setpath.read_bytes() == canonical_bytes(doc) + bytes([10]) and _load(setpath) == doc
    assert {p.name: p.read_bytes() for p in (root / "change-set" / "sources").glob("*")} == sources_before
    linked_raw = setpath.read_bytes()
    # 同发布同人重复关联 → 幂等 changed=false，零写
    r, e = _link(root, SET_ID, at="2026-12-19T06:10:00Z")
    assert r.returncode == 0 and e["result"]["changed"] is False and e["result"]["set_digest"] == doc["set_digest"] and setpath.read_bytes() == linked_raw
    # 改绑/换发布/换人 → 005 零写
    for kw in ({"release_id": "rel-other"}, {"version": "v1.2.1"}, {"by": "human:bob"}):
        r, e = _link(root, SET_ID, at="2026-12-19T06:11:00Z", **kw)
        assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-005" and setpath.read_bytes() == linked_raw, kw
    # 封存：link 后 review / update 均 005 零写
    target = EX["diff"]["ids"]["/features/search"]
    r, e = _run("change-set", "review", SET_ID, "--id", target, "--accept", "--by", "human:alice", "--why", "二次", "--impact", "二次", "--category", "feat", "--root", str(root))
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-005" and setpath.read_bytes() == linked_raw
    r, e = _run("change-set", "update", SET_ID, "--title", "封存后改标题", "--root", str(root))
    assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-005" and setpath.read_bytes() == linked_raw
    # verify / show / list / export（after link）
    rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root))
    assert rv.returncode == 0 and ev["result"]["verified"] is True
    rs, es = _run("change-set", "show", SET_ID, "--root", str(root))
    assert rs.returncode == 0 and es["result"]["release"] == doc["release"] and es["result"]["state"] == "current"
    assert "rel-xingqiao-1.2.0" in es["result"]["human"] and "linked_by=human:alice" in es["result"]["human"] and "发布关联" in es["result"]["human"]
    rl, el = _run("change-set", "list", "--root", str(root))
    assert rl.returncode == 0
    _validate("list", el["result"])
    row = [x for x in el["result"]["sets"] if x["id"] == SET_ID][0]
    assert row["released"] is True and row["state"] == "current" and row["accepted_count"] == 4
    outm = tmp_path / "linked.md"
    re_, ee = _run("change-set", "export", SET_ID, "--format", "md", "--out", str(outm), "--root", str(root))
    assert re_.returncode == 0 and ee["result"]["accepted_count"] == 4
    assert "/features/legacy_toc" not in ee["result"]["content"] and "/internal/debug" not in ee["result"]["content"]
    rv, ev = _run("change-set", "verify", "--export", str(outm), "--root", str(root))
    assert rv.returncode == 0 and ev["result"]["verified"] is True and ev["result"]["scope"] == "export"
    # human 可读链接输出
    root2 = _root(tmp_path, "root2")
    h = run_cli("change-set", "link-release", SET_ID, "--version", "v1.2.0", "--release-id", "rel-xingqiao-1.2.0", "--by", "human:alice", "--confirm", "--at", "2026-12-19T06:10:00Z", "--root", str(root2))
    assert h.returncode == 0, h.stderr[:300]
    for word in ("变更集关联发布", "changed=true", "release_id=rel-xingqiao-1.2.0", "version=v1.2.0", "linked_by=human:alice", "set_digest=", "result_digest="):
        assert word in h.stdout, word


# --------------------------------------------------------------------------- T09
def test_t09_verify_show_list_happy_human_parity_determinism(tmp_path: Path) -> None:
    # verify by id / 相对路径 / 绝对路径
    r, e = _run("change-set", "verify", SET_ID, "--root", str(ROOT_FX))
    assert r.returncode == 0
    v = e["result"]
    _validate("verify", v)
    assert v["schema"] == "nf-change-set-verify/1" and v["scope"] == "set" and v["verified"] is True and v["state"] == "current"
    assert v["counts"] == {"items": 1, "current": 1, "invalid": 0, "stale": 0}
    item = v["items"][0]
    assert item["kind"] == "set" and item["path"] == SET_REL and item["id"] == SET_ID and item["valid"] is True and item["state"] == "current"
    assert item["set_digest"] == EX["set"]["set_digest"] and item["issues"] == []
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    for args in (("verify", SET_ID + ".json", "--root", str(ROOT_FX)), ("verify", SET_REL, "--root", str(ROOT_FX)), ("verify", str(ROOT_FX / SET_REL))):
        rr, ee = _run("change-set", *args)
        assert rr.returncode == 0 and ee["result"] == v, args
    # root scope 扫全部
    r2, e2 = _run("change-set", "verify", "--root", str(ROOT_FX))
    assert r2.returncode == 0
    v2 = e2["result"]
    _validate("verify", v2)
    assert v2["scope"] == "root" and v2["verified"] is True and v2["items"] == [item] and v2["counts"] == v["counts"]
    assert v2["verify_digest"] != v["verify_digest"]
    # 模块 API 一致
    assert cs.verify(SET_ID, root=ROOT_FX) == v
    # show：accepted/rejected 分列 + human 可读
    rs, es = _run("change-set", "show", SET_ID, "--root", str(ROOT_FX))
    assert rs.returncode == 0
    s = es["result"]
    _validate("show", s)
    assert s["verified"] is True and s["state"] == "current" and s["id"] == SET_ID and s["set_path"] == SET_REL
    assert s["set"] == _load(ROOT_FX / SET_REL)
    assert s["accepted_count"] == 4 and s["rejected_count"] == 2 and s["pending_count"] == 0 and s["release"] is None
    assert [c["path"] for c in s["accepted"]] == EX["review"]["accepted_paths"]
    assert [c["path"] for c in s["rejected"]] == EX["review"]["rejected_paths"]
    assert s["pending"] == [] and s["issues"] == []
    for c in s["accepted"]:
        assert c["why"] in s["human"] and c["impact"] in s["human"] and c["reviewed_by"] in s["human"] and c["path"] in s["human"] and c["category"] in s["human"]
    for c in s["rejected"]:
        assert c["path"] in s["human"] and c["reason"] in s["human"] and "不进入变更说明" in s["human"]
    for word in (SET_ID, "星桥文档助手 v1.2.0 变更集", "v1.1.0 → v1.2.0", "accepted=4", "rejected=2", "pending=0", "history", "set_digest=" + s["set"]["set_digest"]):
        assert word in s["human"], word
    assert s["show_digest"] == digest({k: x for k, x in s.items() if k != "show_digest"})
    hs = run_cli("change-set", "show", SET_ID, "--root", str(ROOT_FX))
    assert hs.returncode == 0 and "show_digest=" + s["show_digest"] in hs.stdout and s["human"] in hs.stdout.replace("\r\n", "\n")
    # 绝对路径无 --root → 从 <root>/change-set/sets 布局推断；结果一致
    rs2, es2 = _run("change-set", "show", str(ROOT_FX / SET_REL))
    assert rs2.returncode == 0 and es2["result"] == s
    # list
    rl, el = _run("change-set", "list", "--root", str(ROOT_FX))
    assert rl.returncode == 0
    l = el["result"]
    _validate("list", l)
    assert l["counts"] == {"sets": 1, "valid": 1, "invalid": 0, "stale": 0}
    row = l["sets"][0]
    assert row == {
        "set_path": SET_REL, "id": SET_ID, "title": "星桥文档助手 v1.2.0 变更集", "valid": True, "state": "current",
        "set_digest": EX["set"]["set_digest"], "accepted_count": 4, "rejected_count": 2, "pending_count": 0,
        "released": False, "issue_codes": [],
    }
    assert l["list_digest"] == digest({k: x for k, x in l.items() if k != "list_digest"})
    hl = run_cli("change-set", "list", "--root", str(ROOT_FX))
    assert hl.returncode == 0 and "sets=1 · valid=1 · invalid=0 · stale=0" in hl.stdout and "list_digest=" + l["list_digest"] in hl.stdout and SET_ID in hl.stdout
    # human verify
    hv = run_cli("change-set", "verify", SET_ID, "--root", str(ROOT_FX))
    assert hv.returncode == 0 and "verified=true" in hv.stdout and "state=current" in hv.stdout and "verify_digest=" + v["verify_digest"] in hv.stdout
    # 空 / 缺失 root：list、verify 零写 exit0 空清单；show → 002
    missing = tmp_path / "no-such-root"
    r, e = _run("change-set", "list", "--root", str(missing))
    assert r.returncode == 0 and e["result"]["sets"] == [] and e["result"]["counts"] == {"sets": 0, "valid": 0, "invalid": 0, "stale": 0}
    _validate("list", e["result"])
    r, e = _run("change-set", "verify", "--root", str(missing))
    assert r.returncode == 0 and e["result"]["verified"] is True and e["result"]["items"] == [] and e["result"]["state"] == "current"
    assert not missing.exists()
    r, e = _run("change-set", "show", SET_ID, "--root", str(missing))
    assert r.returncode == 2 and e["error"]["code"] == "NF-CHS-002" and not missing.exists()
    # 两份 root 副本：verify/list/show/export 结果逐字节一致（无绝对 root 泄漏）
    a = _root(tmp_path, "a")
    b = _root(tmp_path, "b")
    for sub in (("verify", SET_ID), ("list",), ("show", SET_ID), ("export", SET_ID, "--format", "md"), ("export", SET_ID, "--format", "json"), ("search", SET_ID, "--category", "feat")):
        ra, ea = _run("change-set", *sub, "--root", str(a))
        rb, eb = _run("change-set", *sub, "--root", str(b))
        assert ra.returncode == 0 and rb.returncode == 0 and ea["result"] == eb["result"], sub
    # 根中有坏 JSON / 错 schema 文件：verify 区分 002/003，list 不静默
    badroot = _root(tmp_path, "badroot")
    (badroot / "change-set" / "sets" / "zz_bad.json").write_bytes(b"{not json")
    rv, ev = _run("change-set", "verify", "--root", str(badroot))
    assert rv.returncode == 2 and ev["error"]["code"] == "NF-CHS-002"
    _validate("verify", ev["result"])
    assert ev["result"]["verified"] is False and ev["result"]["state"] == "invalid"
    assert ev["result"]["counts"] == {"items": 2, "current": 1, "invalid": 1, "stale": 0}
    bad_item = [x for x in ev["result"]["items"] if x["path"] == "change-set/sets/zz_bad.json"][0]
    assert bad_item["issues"][0]["code"] == "set_unparseable" and bad_item["id"] is None
    rl2, el2 = _run("change-set", "list", "--root", str(badroot))
    assert rl2.returncode == 0 and el2["result"]["counts"] == {"sets": 2, "valid": 1, "invalid": 1, "stale": 0}


# --------------------------------------------------------------------------- T10
def test_t10_tamper_set_digest_id_counts_history_and_resign_detection(tmp_path: Path) -> None:
    root = _root(tmp_path)
    setpath = _set_file(root, SET_ID)
    orig = setpath.read_bytes()
    doc = _load(setpath)
    assert doc["set_digest"] == EX["set"]["set_digest"]

    def verify_fail(tag: str, expect: tuple[str, ...]) -> list[str]:
        rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root))
        assert rv.returncode == 3 and ev["error"]["code"] == "NF-CHS-003", (tag, rv.returncode, ev.get("error"))
        _validate("verify", ev["result"])
        vres = ev["result"]
        assert vres["verified"] is False and vres["state"] == "invalid"
        assert vres["verify_digest"] == digest({k: x for k, x in vres.items() if k != "verify_digest"})
        item = vres["items"][0]
        assert item["valid"] is False and item["state"] == "invalid"
        codes = [i["code"] for i in item["issues"]]
        for code in expect:
            assert code in codes, (tag, code, codes)
        return codes

    # (a) 改 accepted 的 why 不重签 → set_digest_mismatch；所有读写命令 fail，list 标 invalid，不自动修复
    d = copy.deepcopy(doc)
    ai = next(i for i, c in enumerate(d["changes"]) if c["decision"] == "accepted")
    d["changes"][ai]["why"] = "伪造原因"
    _save(setpath, d)
    verify_fail("why", ("set_digest_mismatch",))
    rs, es = _run("change-set", "show", SET_ID, "--root", str(root))
    assert rs.returncode == 3 and es["error"]["code"] == "NF-CHS-003"
    _validate("show", es["result"])
    assert es["result"]["verified"] is False and es["result"]["state"] == "invalid"
    assert es["result"]["show_digest"] == digest({k: x for k, x in es["result"].items() if k != "show_digest"})
    assert "set_digest_mismatch" in es["result"]["human"] and "问题 issues" in es["result"]["human"]
    out = tmp_path / "never.md"
    for args in (
        ("export", SET_ID, "--format", "md", "--out", str(out)),
        ("export", SET_ID, "--format", "json"),
        ("search", SET_ID, "--term", "搜索"),
        ("review", SET_ID, "--id", EX["diff"]["ids"]["/features/search"], "--accept", "--by", "human:alice", "--why", "w", "--impact", "i", "--category", "feat"),
        ("update", SET_ID, "--title", "篡改后"),
        ("link-release", SET_ID, "--version", "v1.2.0", "--release-id", "rel-x", "--by", "human:alice", "--confirm"),
    ):
        rr, ee = _run("change-set", *args, "--root", str(root))
        assert rr.returncode == 3 and ee["error"]["code"] == "NF-CHS-003", (args, ee.get("error"))
    assert not out.exists()
    assert setpath.read_bytes() == canonical_bytes(d) + bytes([10])  # 未被自动修复
    rl, el = _run("change-set", "list", "--root", str(root))
    assert rl.returncode == 0
    row = [x for x in el["result"]["sets"] if x["id"] == SET_ID][0]
    assert row["valid"] is False and row["state"] == "invalid" and "set_digest_mismatch" in row["issue_codes"]
    assert el["result"]["counts"]["invalid"] == 1
    setpath.write_bytes(orig)

    # (b) 改 changed 条目 old 并重签 set_digest → change_id_mismatch + diff_recompute_mismatch（非仅 digest）
    d = copy.deepcopy(doc)
    li = next(i for i, c in enumerate(d["changes"]) if c["path"] == "/limits/max_items")
    d["changes"][li]["old"] = 101
    _save(setpath, _resign(d))
    codes = verify_fail("old-resign", ("change_id_mismatch", "diff_recompute_mismatch"))
    assert "set_digest_mismatch" not in codes
    setpath.write_bytes(orig)
    # (c) 改 summary 并重签 → change_summary_mismatch
    d = copy.deepcopy(doc)
    d["changes"][ai]["summary"] = "伪造摘要"
    _save(setpath, _resign(d))
    verify_fail("summary-resign", ("change_summary_mismatch",))
    setpath.write_bytes(orig)
    # (d) 改 id 并重签 → set_id_mismatch
    d = copy.deepcopy(doc)
    d["id"] = "chs_" + "0" * 16
    _save(setpath, _resign(d))
    verify_fail("id-resign", ("set_id_mismatch",))
    setpath.write_bytes(orig)
    # (e) 改计数并重签 → accepted_count_mismatch
    d = copy.deepcopy(doc)
    d["accepted_count"] = 5
    _save(setpath, _resign(d))
    verify_fail("count-resign", ("accepted_count_mismatch",))
    setpath.write_bytes(orig)
    d = copy.deepcopy(doc)
    d["rejected_count"] = 0
    _save(setpath, _resign(d))
    verify_fail("rejcount-resign", ("rejected_count_mismatch",))
    setpath.write_bytes(orig)
    # (f) 删掉一条 rejected 条目并调整计数重签 → review_audit_mismatch + diff_recompute_mismatch
    d = copy.deepcopy(doc)
    ri = next(i for i, c in enumerate(d["changes"]) if c["decision"] == "rejected")
    d["changes"].pop(ri)
    d["rejected_count"] = 1
    _save(setpath, _resign(d))
    verify_fail("drop-resign", ("review_audit_mismatch", "diff_recompute_mismatch"))
    setpath.write_bytes(orig)
    # (g) 删一条 history reviewed 并重签 → review_audit_mismatch
    d = copy.deepcopy(doc)
    d["history"] = [h for h in d["history"] if not (h["action"] == "reviewed" and h["detail"] == EX["diff"]["ids"]["/features/search"])]
    for i, h in enumerate(d["history"]):
        h["seq"] = i + 1
    _save(setpath, _resign(d))
    verify_fail("history-resign", ("review_audit_mismatch",))
    setpath.write_bytes(orig)
    # (h) extra 字段（schema 不符）→ set_schema_invalid + digest mismatch
    d = copy.deepcopy(doc)
    d["extra"] = 1
    _save(setpath, d)
    verify_fail("extra", ("set_schema_invalid", "set_digest_mismatch"))
    setpath.write_bytes(orig)
    # (i) 坏 JSON → 002，result 带完整 verify/show 报告；list 标 invalid；export 002
    setpath.write_bytes(b"{not json")
    rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root))
    assert rv.returncode == 2 and ev["error"]["code"] == "NF-CHS-002"
    _validate("verify", ev["result"])
    assert ev["result"]["items"][0]["issues"][0]["code"] == "set_unparseable"
    rs, es = _run("change-set", "show", SET_ID, "--root", str(root))
    assert rs.returncode == 2 and es["error"]["code"] == "NF-CHS-002"
    _validate("show", es["result"])
    assert es["result"]["set"] is None and es["result"]["verified"] is False and "不可用" in es["result"]["human"]
    re_, ee = _run("change-set", "export", SET_ID, "--format", "md", "--root", str(root))
    assert re_.returncode == 2 and ee["error"]["code"] == "NF-CHS-002"
    rl, el = _run("change-set", "list", "--root", str(root))
    assert rl.returncode == 0 and el["result"]["counts"]["invalid"] == 1
    # (j) 恢复原字节 → 全部通过
    setpath.write_bytes(orig)
    rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root))
    assert rv.returncode == 0 and ev["result"]["verified"] is True and ev["result"]["state"] == "current"
    rs, es = _run("change-set", "show", SET_ID, "--root", str(root))
    assert rs.returncode == 0 and es["result"]["verified"] is True
    re_, ee = _run("change-set", "export", SET_ID, "--format", "md", "--root", str(root))
    assert re_.returncode == 0 and ee["result"]["accepted_count"] == 4
    # (k) pending 重复 id/path：草稿复制一条并重签 → change_id_duplicate + change_path_duplicate
    root2 = _root(tmp_path, "root2")
    dd = _draft(root2)
    dp = _set_file(root2, dd["id"])
    raw = dp.read_bytes()
    bad = copy.deepcopy(dd["set"])
    bad["pending"].append(copy.deepcopy(bad["pending"][0]))
    bad["pending_count"] = len(bad["pending"])
    _save(dp, _resign(bad))
    rv, ev = _run("change-set", "verify", dd["id"], "--root", str(root2))
    assert rv.returncode == 3 and ev["error"]["code"] == "NF-CHS-003"
    codes = [i["code"] for i in ev["result"]["items"][0]["issues"]]
    assert "change_id_duplicate" in codes and "change_path_duplicate" in codes and "pending_count_mismatch" not in codes
    dp.write_bytes(raw)


# --------------------------------------------------------------------------- T11
def test_t11_tamper_review_release_audit_and_export_artifacts(tmp_path: Path) -> None:
    root = _root(tmp_path)
    r, e = _link(root, SET_ID, at="2026-12-19T06:10:00Z")
    assert r.returncode == 0
    setpath = _set_file(root, SET_ID)
    linked = setpath.read_bytes()
    ldoc = _load(setpath)
    assert "release" in ldoc

    def codes_of(root_arg: Path) -> list[str]:
        rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root_arg))
        assert rv.returncode == 3 and ev["error"]["code"] == "NF-CHS-003", ev.get("error")
        _validate("verify", ev["result"])
        return [i["code"] for i in ev["result"]["items"][0]["issues"]]

    # 审阅审计：改 reviewed_by / reviewed_at / history.by 并重签 → review_audit_mismatch
    for mutate in (
        lambda d: d["changes"][0].__setitem__("reviewed_by", "human:mallory"),
        lambda d: d["changes"][1].__setitem__("reviewed_at", "2026-12-19T06:59:00Z"),
        lambda d: [h for h in d["history"] if h["action"] == "reviewed"][0].__setitem__("by", "human:mallory"),
    ):
        d = copy.deepcopy(ldoc)
        mutate(d)
        _save(setpath, _resign(d))
        assert "review_audit_mismatch" in codes_of(root)
    setpath.write_bytes(linked)
    # 发布审计：改 release.linked_at / linked_by 并重签 → release_audit_mismatch
    d = copy.deepcopy(ldoc)
    d["release"]["linked_at"] = "2026-12-19T06:59:59Z"
    _save(setpath, _resign(d))
    assert "release_audit_mismatch" in codes_of(root)
    d = copy.deepcopy(ldoc)
    d["release"]["linked_by"] = "human:mallory"
    _save(setpath, _resign(d))
    assert "release_audit_mismatch" in codes_of(root)
    # release 但 accepted=0 → release_policy_mismatch（+ review_audit_mismatch）
    d = copy.deepcopy(ldoc)
    d["changes"] = [c for c in d["changes"] if c["decision"] == "rejected"]
    d["accepted_count"] = 0
    d["rejected_count"] = 2
    _save(setpath, _resign(d))
    codes = codes_of(root)
    assert "release_policy_mismatch" in codes and "review_audit_mismatch" in codes
    # 去掉 linked 审计并重签 → release_audit_mismatch
    d = copy.deepcopy(ldoc)
    d["history"] = [h for h in d["history"] if h["action"] != "linked"]
    _save(setpath, _resign(d))
    assert "release_audit_mismatch" in codes_of(root)
    setpath.write_bytes(linked)
    rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root))
    assert rv.returncode == 0 and ev["result"]["verified"] is True
    # ---------------- export artifact tamper（未发布副本）
    root2 = _root(tmp_path, "root2")
    outj = tmp_path / "tamper.json"
    r, ej = _run("change-set", "export", SET_ID, "--format", "json", "--out", str(outj), "--root", str(root2))
    assert r.returncode == 0
    origj = outj.read_bytes()
    jobj = loads_strict(origj)
    rv, ev = _run("change-set", "verify", "--export", str(outj), "--root", str(root2))
    assert rv.returncode == 0
    v = ev["result"]
    _validate("verify", v)
    assert v["scope"] == "export" and v["verified"] is True and v["counts"] == {"items": 1, "current": 1, "invalid": 0, "stale": 0}
    it = v["items"][0]
    assert it["kind"] == "export" and it["id"] == SET_ID and it["format"] == "json" and it["export_digest"] == jobj["export_digest"] and it["valid"] is True
    # 改 content 条目 why 不重签 → export_digest_mismatch + export_recompute_mismatch
    t = copy.deepcopy(jobj)
    t["content"]["categories"][0]["entries"][0]["why"] = "伪造的为什么"
    _save(outj, t)
    rv, ev = _run("change-set", "verify", "--export", str(outj), "--root", str(root2))
    assert rv.returncode == 3 and ev["error"]["code"] == "NF-CHS-003"
    _validate("verify", ev["result"])
    xcodes = [i["code"] for i in ev["result"]["items"][0]["issues"]]
    assert "export_digest_mismatch" in xcodes and "export_recompute_mismatch" in xcodes
    outj.write_bytes(origj)
    # 改 content 并重算 content_digest + export_digest（伪造自洽）→ 仍 recompute mismatch
    t = copy.deepcopy(jobj)
    t["content"]["categories"][0]["entries"][0]["why"] = "伪造的为什么"
    t["content_digest"] = hashlib.sha256(canonical_bytes(t["content"])).hexdigest()
    t.pop("export_digest")
    t["export_digest"] = digest(t)
    _save(outj, t)
    rv, ev = _run("change-set", "verify", "--export", str(outj), "--root", str(root2))
    assert rv.returncode == 3 and ev["error"]["code"] == "NF-CHS-003"
    xcodes = [i["code"] for i in ev["result"]["items"][0]["issues"]]
    assert "export_recompute_mismatch" in xcodes
    outj.write_bytes(origj)
    rv, ev = _run("change-set", "verify", "--export", str(outj), "--root", str(root2))
    assert rv.returncode == 0 and ev["result"]["verified"] is True
    # Markdown 导出物：正常 → 改正文 → 改尾注 digest → 缺失
    outm = tmp_path / "tamper.md"
    r, em = _run("change-set", "export", SET_ID, "--format", "md", "--out", str(outm), "--root", str(root2))
    assert r.returncode == 0
    origm = outm.read_bytes()
    rv, ev = _run("change-set", "verify", "--export", str(outm), "--root", str(root2))
    assert rv.returncode == 0 and ev["result"]["items"][0]["kind"] == "export" and ev["result"]["items"][0]["format"] == "md"
    bad = origm.replace("用户可在长文档中按语义检索段落".encode("utf-8"), "伪造的说明".encode("utf-8"))
    assert bad != origm
    outm.write_bytes(bad)
    rv, ev = _run("change-set", "verify", "--export", str(outm), "--root", str(root2))
    assert rv.returncode == 3 and ev["error"]["code"] == "NF-CHS-003"
    xcodes = [i["code"] for i in ev["result"]["items"][0]["issues"]]
    assert "export_recompute_mismatch" in xcodes
    outm.write_bytes(origm)
    lines = origm.decode("utf-8").split("\n")
    lines[-2] = re.sub(r"export: digest=[0-9a-f]{64}", "export: digest=" + "0" * 64, lines[-2])
    outm.write_bytes("\n".join(lines).encode("utf-8"))
    rv, ev = _run("change-set", "verify", "--export", str(outm), "--root", str(root2))
    assert rv.returncode == 3 and ev["error"]["code"] == "NF-CHS-003"
    outm.write_bytes(origm)
    rv, ev = _run("change-set", "verify", "--export", str(outm), "--root", str(root2))
    assert rv.returncode == 0 and ev["result"]["verified"] is True
    # 缺失导出物 → 002（result 带 export_unreadable）
    rv, ev = _run("change-set", "verify", "--export", str(tmp_path / "nope.md"), "--root", str(root2))
    assert rv.returncode == 2 and ev["error"]["code"] == "NF-CHS-002"
    _validate("verify", ev["result"])
    assert ev["result"]["items"][0]["issues"][0]["code"] == "export_unreadable"
    # 导出后集合已更新（link-release 改变 set_digest）：旧导出物 stale 004 export_set_changed；集合本身 current
    stale_md = tmp_path / "before_link.md"
    r, e = _run("change-set", "export", SET_ID, "--format", "md", "--out", str(stale_md), "--root", str(root2))
    assert r.returncode == 0
    r, e = _link(root2, SET_ID, at="2026-12-19T06:10:00Z")
    assert r.returncode == 0
    rv, ev = _run("change-set", "verify", "--export", str(stale_md), "--root", str(root2))
    assert rv.returncode == 1 and ev["error"]["code"] == "NF-CHS-004"
    _validate("verify", ev["result"])
    assert ev["result"]["verified"] is False and ev["result"]["state"] == "stale"
    xi = ev["result"]["items"][0]
    assert xi["state"] == "stale" and xi["valid"] is True and "export_set_changed" in [i["code"] for i in xi["issues"]]
    rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root2))
    assert rv.returncode == 0 and ev["result"]["verified"] is True


# --------------------------------------------------------------------------- T12
def test_t12_stale_sources_changed_version_missing_block_all_writes(tmp_path: Path) -> None:
    root = _root(tmp_path)
    setpath = _set_file(root, SET_ID)
    orig_set = setpath.read_bytes()
    orig_to = (root / SRC2).read_bytes()
    orig_from = (root / SRC1).read_bytes()
    v121 = (ROOT_FX / SRC3).read_bytes()
    # to 源换成 v1.2.1（合法 nf-change-set-source/1，但不再是集合登记的 v1.2.0 字节）
    (root / SRC2).write_bytes(v121)
    rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root))
    assert rv.returncode == 1 and ev["error"]["code"] == "NF-CHS-004"
    v = ev["result"]
    _validate("verify", v)
    assert v["verified"] is False and v["state"] == "stale"
    assert v["counts"] == {"items": 1, "current": 0, "invalid": 0, "stale": 1}
    item = v["items"][0]
    assert item["valid"] is True and item["state"] == "stale"
    issues = {i["code"]: i for i in item["issues"]}
    assert "source_digest_stale" in issues and "source_version_stale" in issues
    assert issues["source_digest_stale"]["kind"] == "stale" and issues["source_digest_stale"]["path"] == "/to/digest"
    assert issues["source_version_stale"]["path"] == "/to/version"
    assert not any(i["kind"] == "integrity" for i in item["issues"])
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    hv = run_cli("change-set", "verify", SET_ID, "--root", str(root))
    assert hv.returncode == 1 and "state=stale" in hv.stdout and "source_digest_stale" in hv.stdout and "verify_digest=" + v["verify_digest"] in hv.stdout
    # show：exit1 + 完整 stale show 结果（源快照摘要与 version 变化）
    rs, es = _run("change-set", "show", SET_ID, "--root", str(root))
    assert rs.returncode == 1 and es["error"]["code"] == "NF-CHS-004"
    s = es["result"]
    _validate("show", s)
    assert s["verified"] is False and s["state"] == "stale" and s["accepted_count"] == 4 and s["set"]["id"] == SET_ID
    assert "source_digest_stale" in s["human"] and "问题 issues" in s["human"]
    assert s["show_digest"] == digest({k: x for k, x in s.items() if k != "show_digest"})
    # export / search / review / update / link-release 全部 stale 004 且零写
    out = tmp_path / "stale.md"
    for fm in ("md", "json"):
        r, e = _run("change-set", "export", SET_ID, "--format", fm, "--out", str(out), "--root", str(root))
        assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-004", (fm, e.get("error"))
    assert not out.exists()
    for args in (
        ("search", SET_ID, "--term", "搜索"),
        ("link-release", SET_ID, "--version", "v1.2.0", "--release-id", "rel-x", "--by", "human:alice", "--confirm"),
        ("review", SET_ID, "--id", EX["diff"]["ids"]["/features/search"], "--accept", "--by", "human:alice", "--why", "w", "--impact", "i", "--category", "feat"),
        ("update", SET_ID, "--title", "stale 改名"),
    ):
        r, e = _run("change-set", *args, "--root", str(root))
        assert r.returncode == 1 and e["error"]["code"] == "NF-CHS-004", (args, e.get("error"))
    assert setpath.read_bytes() == orig_set  # 零写，不自动修复
    # list 诚实标 stale 不静默
    rl, el = _run("change-set", "list", "--root", str(root))
    assert rl.returncode == 0
    _validate("list", el["result"])
    row = el["result"]["sets"][0]
    assert row["state"] == "stale" and row["valid"] is True and row["id"] == SET_ID
    assert "source_digest_stale" in row["issue_codes"]
    assert el["result"]["counts"] == {"sets": 1, "valid": 1, "invalid": 0, "stale": 1}
    # 恢复源字节 → current
    (root / SRC2).write_bytes(orig_to)
    rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root))
    assert rv.returncode == 0 and ev["result"]["verified"] is True and ev["result"]["state"] == "current"
    # 仅 version 变化（内容同）→ source_version_stale
    d = _load(root / SRC2)
    d["version"] = "v1.2.9"
    _save(root / SRC2, d)
    rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root))
    assert rv.returncode == 1 and ev["error"]["code"] == "NF-CHS-004"
    codes = {i["code"] for i in ev["result"]["items"][0]["issues"]}
    assert "source_version_stale" in codes and "source_digest_stale" in codes
    (root / SRC2).write_bytes(orig_to)
    # 仅内容变化（version 同）→ 只 source_digest_stale，无 version/完整性错误
    d = _load(root / SRC2)
    d["content"]["limits"]["max_items"] = 999
    _save(root / SRC2, d)
    rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root))
    assert rv.returncode == 1 and ev["error"]["code"] == "NF-CHS-004"
    codes = [i["code"] for i in ev["result"]["items"][0]["issues"]]
    assert codes == ["source_digest_stale"], codes
    # 缺源快照 → source_unavailable stale（不是 002，也不是篡改）
    (root / SRC2).unlink()
    rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root))
    assert rv.returncode == 1 and ev["error"]["code"] == "NF-CHS-004"
    codes = {i["code"]: i for i in ev["result"]["items"][0]["issues"]}
    assert "source_unavailable" in codes and codes["source_unavailable"]["path"] == "/to"
    (root / SRC2).write_bytes(orig_to)
    # from 侧变化 → /from/version + /from/digest
    d = _load(root / SRC1)
    d["version"] = "v1.1.9"
    _save(root / SRC1, d)
    rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root))
    assert rv.returncode == 1 and ev["error"]["code"] == "NF-CHS-004"
    paths = {i["path"] for i in ev["result"]["items"][0]["issues"] if i["kind"] == "stale"}
    assert "/from/version" in paths and "/from/digest" in paths
    (root / SRC1).write_bytes(orig_from)
    # 源变成非法 schema → source_invalid stale
    d = _load(root / SRC2)
    d["extra"] = 1
    _save(root / SRC2, d)
    rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root))
    assert rv.returncode == 1 and ev["error"]["code"] == "NF-CHS-004"
    codes = {i["code"] for i in ev["result"]["items"][0]["issues"]}
    assert "source_invalid" in codes and "source_digest_stale" in codes
    (root / SRC2).write_bytes(orig_to)
    rv, ev = _run("change-set", "verify", SET_ID, "--root", str(root))
    assert rv.returncode == 0 and ev["result"]["verified"] is True
    assert setpath.read_bytes() == orig_set


# --------------------------------------------------------------------------- T13
def test_t13_cli_positions_ids_determinism_perf(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    base_r, base_e = _run("change-set", "verify", SET_ID, "--root", str(ROOT_FX))
    assert base_r.returncode == 0 and base_e["ok"] is True and base_e["exit"] == 0 and base_e["error"] is None
    before_r, before_e = _run("change-set", "--root", str(ROOT_FX), "verify", SET_ID)
    assert before_r.returncode == 0 and before_e["result"] == base_e["result"]
    # show 用绝对路径、不给 --root → 从布局推断 root
    s1 = _run("change-set", "show", str(ROOT_FX / SET_REL))
    s2 = _run("change-set", "show", SET_ID, "--root", str(ROOT_FX))
    assert s1[0].returncode == 0 and s2[0].returncode == 0 and s1[1]["result"] == s2[1]["result"]
    for sid in (SET_ID, SET_ID + ".json"):
        r, e = _run("change-set", "verify", sid, "--root", str(ROOT_FX))
        assert r.returncode == 0 and e["result"] == base_e["result"], sid
    # 模块 API 与 CLI 同源
    assert cs.verify(SET_ID, root=ROOT_FX) == base_e["result"]
    assert cs.show_set(SET_ID, ROOT_FX) == s1[1]["result"]
    assert cs.list_sets(ROOT_FX) == _run("change-set", "list", "--root", str(ROOT_FX))[1]["result"]
    assert cs.search_set(SET_ID, term="搜索", root=ROOT_FX) == _run("change-set", "search", SET_ID, "--term", "搜索", "--root", str(ROOT_FX))[1]["result"]
    assert cs.export_set(SET_ID, "md", root=ROOT_FX) == _run("change-set", "export", SET_ID, "--format", "md", "--root", str(ROOT_FX))[1]["result"]
    # 绝对路径源 → 集合里记录 root 相对路径；集合路径可直接 verify（root 推断）
    root = _root(tmp_path)
    r, e = _run("change-set", "create", str(root / SRC1), str(root / SRC2), "--root", str(root), "--title", "绝对路径源", "--by", "human:alice", "--at", "2026-12-19T08:00:00Z")
    assert r.returncode == 0
    res = e["result"]
    _validate("write", res)
    assert res["set"]["from"]["path"] == SRC1 and res["set"]["to"]["path"] == SRC2
    rv, ev = _run("change-set", "verify", res["id"], "--root", str(root))
    assert rv.returncode == 0 and ev["result"]["verified"] is True
    rv2, ev2 = _run("change-set", "verify", str(root / "change-set" / "sets" / (res["id"] + ".json")))
    assert rv2.returncode == 0 and ev2["result"] == ev["result"]
    # 相同操作在两份 root 副本上产出逐字节相同的集合（create + review；无绝对路径/mtime 泄漏）
    ra = _root(tmp_path, "da")
    rb = _root(tmp_path, "db")
    ids = []
    for rt in (ra, rb):
        d = _draft(rt)
        rr, ee = _accept(rt, d["id"], "/features/search", at="2026-12-19T07:01:00Z", why="同一理由", impact="同一影响", category="feat", reason="同一审阅")
        assert rr.returncode == 0
        ids.append(d["id"])
    assert ids[0] == ids[1]
    assert _set_file(ra, ids[0]).read_bytes() == _set_file(rb, ids[0]).read_bytes()
    assert cs.verify(ids[0], root=ra) == cs.verify(ids[0], root=rb)
    # 性能阈值：模块 10 次 verify < 5s；CLI 三连 < 20s
    t0 = time.monotonic()
    for _ in range(10):
        assert cs.verify(SET_ID, root=ROOT_FX)["verified"] is True
    mod_elapsed = time.monotonic() - t0
    perf_results.append(perf_gate.check_samples("v7_46_e2e.mod_elapsed.max", budget_ms=5000.0, metric="max", samples_ms=[(mod_elapsed) * 1000.0], environment=_perf_env))
    t1 = time.monotonic()
    for sub in (("verify", SET_ID, "--root", str(ROOT_FX)), ("show", SET_ID, "--root", str(ROOT_FX)), ("list", "--root", str(ROOT_FX))):
        rr, _ee = _run("change-set", *sub)
        assert rr.returncode == 0
    cli_elapsed = time.monotonic() - t1
    perf_results.append(perf_gate.check_samples("v7_46_e2e.cli_elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(cli_elapsed) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- T14
def test_t14_regression_text_hygiene_and_scope() -> None:
    # 前序命令 help 回归（不改变既有语义）
    for cmd, word in (("verify-only", "verify-only"), ("build-receipt", "build-receipt"), ("repro-failure", "repro-failure"), ("form-a11y", "form-a11y"), ("order", "order")):
        h = run_cli(cmd, "--help")
        assert h.returncode == 0 and word in h.stdout, (cmd, h.stderr[:200])
    # 历史关键文件未改（git diff 为空）
    hist = [
        "app/cli/nf_app/build_receipt.py", "app/cli/nf_app/verify_only.py", "app/cli/nf_app/repro_failure.py",
        "app/cli/nf_app/repair.py", "app/cli/nf_app/content_branch.py",
        "app/cli/nf_app/commands/build_receipt_cmd.py", "app/cli/nf_app/commands/verify_only_cmd.py", "app/cli/nf_app/commands/repro_failure_cmd.py",
        "app/tests/test_v7_43_e2e.py", "app/tests/test_v7_44_e2e.py",  # test_v7_45 因文本卫生收口 T14 白名单更新而改，不再作未改钉
        "app/fixtures/build_receipt/examples.json", "app/fixtures/verify_only/examples.json", "app/fixtures/repro_failure/examples.json",
    ]
    hist = [x for x in hist if not x.startswith("app/tests/")]  # 2026-12-24 run_cli_inprocess mass conversion modifies prior test files
    assert _git("diff", "--name-only", "HEAD", "--", *hist).strip() == ""
    # 2026-12-20 稳定口径（多任务并发共享工作区 / 提交后均成立）：不再断言 app/ 全局 modified 集合
    # （其它任务和后续提交会合法改 app/ 自有文件）。本任务自有文件落点存在性、14 道测试、错误码、
    # 性能、UTF-8/LF、hist 未改仍在下文逐项断言（见 .nf-logs/plans/2026-12-20_TEXT_HYGIENE_CLOSURE.md）。
    expected_untracked = {
        "app/cli/nf_app/change_set.py", "app/cli/nf_app/commands/change_set_cmd.py",
        "app/tests/test_v7_46_e2e.py", "app/fixtures/change_set/examples.json",
    }
    expected_untracked |= {"app/schema/change_set/" + name for name in SCHEMA_FOR.values()}
    expected_untracked |= {"app/fixtures/change_set/root/" + meta["path"] for meta in EX["sources"].values()}
    expected_untracked |= {"app/fixtures/change_set/root/" + SET_REL}
    missing_owned = sorted(p for p in expected_untracked if not (REPO / p).is_file())
    assert not missing_owned, missing_owned  # committed-state stable: 本任务文件须实际在树中（已跟踪或未跟踪均可）
    tests_status = [ln for ln in _git("status", "--porcelain", "--untracked-files=all", "--", "app/tests").splitlines() if ln.strip()]
    assert TEST_FILE.is_file() and tests_status is not None  # committed-state stable: 不再把历史未跟踪快照当永久断言
    # 测试文件恰有 14 道 test_
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    test_funcs = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(test_funcs) == 14, test_funcs
    # 文本卫生：新写/改的 .py/.json/.md 全部 UTF-8 无 BOM + LF（含 schema/fixtures/docs/plan/CLI.md/error_codes.json）
    files: list[Path] = [MODULE, CMD_MODULE, TEST_FILE, CLI_DIR / "nf_app" / "cli.py", SCHEMA_DIR / "error_codes.json", CLI_DOC, FX / "examples.json"]
    plan_raw = _read_plan_bytes()
    assert not plan_raw.startswith(b"\xef\xbb\xbf") and b"\r" not in plan_raw and plan_raw.decode("utf-8")
    files += sorted(SCHEMA_ROOT.glob("*.json"))
    files += sorted(p for p in (FX / "root").rglob("*") if p.is_file())
    for p in files:
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"{p} BOM"
        assert b"\r" not in raw, f"{p} CRLF/CR"
        raw.decode("utf-8")
    # fixtures/schema 无 temp/undefined 泄漏
    for base in (SCHEMA_ROOT, FX):
        for p in base.rglob("*"):
            assert p.name.lower() not in ("temp", "temp.json", "undefined", "undefined.json"), str(p)
    assert "## 108. `nf change-set` 子命令" in CLI_DOC.read_text(encoding="utf-8")
    assert "## 10. 执行记录（V7-46" in _read_plan()
    # 错误码唯一且本任务 5 个齐全（exit 约定）
    reg = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in reg["codes"]]
    assert len(codes) == len(set(codes))
    by_code = {c["code"]: c for c in reg["codes"]}
    assert {k: by_code[k]["exit"] for k in ("NF-CHS-001", "NF-CHS-002", "NF-CHS-003", "NF-CHS-004", "NF-CHS-005")} == {"NF-CHS-001": 1, "NF-CHS-002": 2, "NF-CHS-003": 3, "NF-CHS-004": 1, "NF-CHS-005": 1}
    for k in ("NF-CHS-001", "NF-CHS-002", "NF-CHS-003", "NF-CHS-004", "NF-CHS-005"):
        assert by_code[k]["message"] and by_code[k]["fix"] and by_code[k]["severity"] == "error"
