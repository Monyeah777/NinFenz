"""V7-25 内容分叉与合并 e2e（14 道）。

覆盖 S1–S5：closed schema 16 个 / fixtures / help / 错误码 NF-CBM-001..005 / 文档 §87 + 方案 §10；
内容文档 blocks（id/type/text/attrs）与版本链；从真实基线快照创建支线（base_snapshot/base_digest/working/history）、
重复 branch 与坏/缺 base 拒绝；支线 update --confirm/--revision 乐观锁/history，base 与其他支线不变；
merge-preview 三路 base/ours/theirs：只读零写、基线快照与 changes、非重叠/单边自动合、同块/字段冲突（field attrs/text/type、
add-add、delete_modify、title）、确定 preview_digest；merge-apply 必须 --confirm+--by+--reason+逐冲突 choices
accept_theirs|keep_ours，缺失/未知/非法/过期/篡改 preview 全部拒零写，逐 path 结果正确、auto_merges 保留、新 revision+receipt、
父母/base/其他支线不改、旧版本保留；merge-undo 恢复合并前文档精确字节、receipt/undo 记录/归档版本保留可追、
重复/过期/冲突拒绝；tamper/stale 矩阵与 verify；CLI human/--json/--root/stdin/错误信封；确定性/性能/回归/完整 CLI 故事。
"""
from __future__ import annotations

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
from nf_app import content_branch as cb  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-25_CONTENT_BRANCH_MERGE_TOP_BENCHMARK.md"
CB_SCHEMA_DIR = SCHEMA_DIR / "content-branch"
FX_ROOT = REPO / "app" / "fixtures" / "content-branch" / "root"
FX_PREVIEW = REPO / "app" / "fixtures" / "content-branch" / "preview.json"
EXAMPLES = json.loads((REPO / "app" / "fixtures" / "content-branch" / "examples.json").read_text(encoding="utf-8"))
EXPECTED = EXAMPLES["expected"]
SCHEMA_FILES = sorted([
    "nf-content-doc.schema.json", "nf-content-branch.schema.json", "nf-content-merge-preview.schema.json",
    "nf-content-merge-receipt.schema.json", "nf-content-merge-undo.schema.json",
    "nf-content-doc-create.schema.json", "nf-content-doc-update.schema.json", "nf-content-doc-show.schema.json",
    "nf-content-branch-create.schema.json", "nf-content-branch-update.schema.json", "nf-content-branch-show.schema.json",
    "nf-content-merge-apply.schema.json", "nf-content-merge-undo-result.schema.json",
    "nf-content-merge-show.schema.json", "nf-content-branch-list.schema.json", "nf-content-branch-verify.schema.json",
])
CB_CODES = {"NF-CBM-001": 1, "NF-CBM-002": 2, "NF-CBM-003": 3, "NF-CBM-004": 1, "NF-CBM-005": 3}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
DID = EXPECTED["doc_id"]
BID = EXPECTED["branch_id"]
TITLE = EXAMPLES["doc"]["title"]
T0, T1, T2, T3 = EXAMPLES["at"]["doc_create"], EXAMPLES["at"]["branch_create"], EXAMPLES["at"]["branch_update"], EXAMPLES["at"]["doc_update"]
T4, T5 = EXAMPLES["at"]["apply"], EXAMPLES["at"]["undo"]
CHOICES = EXAMPLES["choices"]
SIMPLE = [
    {"id": "b1", "type": "heading", "text": "H1", "attrs": {"level": "1"}},
    {"id": "b2", "type": "para", "text": "base-b2"},
    {"id": "b3", "type": "para", "text": "base-b3"},
]
VALIDATORS: dict[str, Draft202012Validator] = {}


def _validator(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        schema = json.loads((CB_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:6]], json.dumps(obj, ensure_ascii=False)[:800])


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    prefix = ("content-branch", "--root", str(root)) if human else ("--json", "content-branch", "--root", str(root))
    return run_cli(*prefix, *args, stdin=stdin)


def _ok(res, schema: str | None = None) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200], res.stdout[:800])
    result = env["result"]
    if schema is not None:
        _schema(schema, result)
    return result


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:1200], res.stdout[:800])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CB_CODES[code], (code, res.returncode, CB_CODES[code])
    return env


def _app_err(fn, code: str) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    assert ei.value.message and ei.value.fix
    return ei.value


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _canonical_write(path: Path, obj) -> None:
    path.write_bytes(canonical_bytes(obj))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _state(root: Path) -> dict:
    out: dict[str, str] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = "<dir>" if p.is_dir() else _sha(p)
    return out


def _copy_fixture(tmp_path: Path, name: str = "fx") -> Path:
    root = tmp_path / name
    shutil.copytree(FX_ROOT, root)
    return root


def _new_doc(root: Path, title: str = "New Doc", blocks=None) -> tuple[str, dict]:
    res = cb.create_doc(root, {"title": title, "blocks": copy.deepcopy(blocks or SIMPLE)}, by="alice", at=T0)
    _schema("nf-content-doc-create.schema.json", res)
    _schema("nf-content-doc.schema.json", res["doc"])
    return res["doc"]["id"], res


def _new_branch(root: Path, doc_id: str, name: str = "feature", at: str = T1) -> str:
    res = cb.create_branch(root, doc_id, name=name, by="bob", at=at)
    _schema("nf-content-branch-create.schema.json", res)
    return res["branch"]["id"]


def _upd(root: Path, branch: str, blocks: list, *, rev: int, at: str = T2, by: str = "bob", reason: str | None = "edit") -> dict:
    return cb.update_branch(root, branch, {"blocks": blocks}, revision=rev, confirm=True, by=by, at=at, reason=reason)


def _doc_upd(root: Path, doc: str, *, blocks: list | None = None, title: str | None = None, rev: int, at: str = T3, by: str = "carol", reason: str | None = "main edit") -> dict:
    patch: dict = {}
    if blocks is not None:
        patch["blocks"] = blocks
    if title is not None:
        patch["title"] = title
    return cb.update_doc(root, doc, patch, revision=rev, confirm=True, by=by, at=at, reason=reason)


def _apply_fixture(root: Path, choices: dict | None = None, preview=None) -> dict:
    pv = cb.merge_preview(root, BID) if preview is None else preview
    res = cb.merge_apply(root, BID, preview=pv, choices=CHOICES if choices is None else choices, confirm=True,
                         by="dave", reason="合入 feature 支线", at=T4)
    _schema("nf-content-merge-apply.schema.json", res)
    _schema("nf-content-merge-receipt.schema.json", res["receipt"])
    _schema("nf-content-branch.schema.json", res["branch"])
    return res


def _walk_closed(node):
    if isinstance(node, dict):
        if "properties" in node and node.get("type") == "object":
            assert node.get("additionalProperties") is False, node.get("title", node)
        for v in node.values():
            yield from _walk_closed(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk_closed(v)


# --------------------------------------------------------------------------- Q01

def test_q01_schema_fixture_help_error_codes_and_docs():
    files = sorted(p.name for p in CB_SCHEMA_DIR.glob("*.schema.json"))
    assert files == SCHEMA_FILES and len(files) == 16
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383  # 子目录不改顶层计数
    for name in SCHEMA_FILES:
        schema = json.loads((CB_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema.get("additionalProperties") is False
        for _ in _walk_closed(schema):
            pass
    # 夹具：open 支线（base=v1，working r2）与主线 v2 在同一 attrs 字段/同一 text 字段冲突；只读不建不改
    before = _state(FX_ROOT)
    doc = _read(FX_ROOT / "content-docs" / (DID + ".json"))
    _schema("nf-content-doc.schema.json", doc)
    assert doc["revision"] == 2 and doc["history"][0]["previous_digest"] is None
    branch = _read(FX_ROOT / "content-branches" / (BID + ".json"))
    _schema("nf-content-branch.schema.json", branch)
    assert branch["status"] == "open" and branch["merge_id"] is None
    assert branch["base_revision"] == 1 and branch["revision"] == 2
    v1 = _read(FX_ROOT / "content-docs" / "versions" / DID / "v1.json")
    assert branch["base_snapshot"] == cb._content_from_doc(v1)
    assert branch["base_digest"] == v1["content_digest"] == EXPECTED["base_digest"]
    assert branch["working_digest"] == EXPECTED["ours_digest"] != branch["base_digest"]
    assert branch["base_snapshot"] != branch["working"]
    preview = _read(FX_PREVIEW)
    _schema("nf-content-merge-preview.schema.json", preview)
    assert preview["base_digest"] == branch["base_digest"]
    assert preview["ours_digest"] == branch["working_digest"]
    assert preview["theirs_digest"] == doc["content_digest"] == EXPECTED["theirs_digest"]
    assert preview["base_snapshot"] == branch["base_snapshot"] and preview["ours_snapshot"] == branch["working"]
    assert preview["theirs_snapshot"] == cb._content_from_doc(doc)
    assert preview["preview_digest"] == EXPECTED["preview_digest"] == digest(
        {k: v for k, v in preview.items() if k != "preview_digest"})
    assert [c["path"] for c in preview["conflicts"]] == EXPECTED["conflict_paths"] == [
        "blocks/b1/attrs/level", "blocks/b2/text"]
    assert [a["path"] for a in preview["auto_merges"]] == EXPECTED["auto_paths"] == [
        "blocks/b3/text", "blocks/b4", "blocks/b5"]
    assert [c["path"] for c in preview["changes"]] == EXPECTED["change_paths"]
    assert preview["summary"] == {"changes": 5, "conflicts": 2, "auto_merges": 3, "resolution_required": True}
    c0 = preview["conflicts"][0]
    assert c0 == {"path": "blocks/b1/attrs/level", "block_id": "b1", "kind": "field", "base": "1", "ours": "2", "theirs": "3"}
    c1 = preview["conflicts"][1]
    assert c1 == {"path": "blocks/b2/text", "block_id": "b2", "kind": "field", "base": "基线第二段",
                  "ours": "支线第二段", "theirs": "主线第二段"}
    res = cb.verify(FX_ROOT)
    _schema("nf-content-branch-verify.schema.json", res)
    assert res["verified"] is True and res["counts"] == EXPECTED["fixture_verify_counts"] == {
        "docs": 1, "versions": 2, "branches": 1, "merges": 0, "undos": 0}
    ls = cb.list_all(FX_ROOT)
    _schema("nf-content-branch-list.schema.json", ls)
    assert ls["invalid"] == [] and ls["counts"] == {"docs": 1, "branches": 1, "merges": 0, "undos": 0, "invalid": 0}
    assert _state(FX_ROOT) == before  # 只读不建不改
    # 示例输入
    assert CHOICES == {"blocks/b1/attrs/level": "keep_ours", "blocks/b2/text": "accept_theirs"}
    assert sorted(CHOICES) == EXPECTED["conflict_paths"]
    assert [b["id"] for b in EXPECTED["merged_blocks"]] == ["b1", "b2", "b3", "b4", "b5"]
    # help
    root = run_cli("content-branch", "--help")
    assert root.returncode == 0 and "nf-content-doc/1" in root.stdout and "nf-content-branch/1" in root.stdout
    for sub in ("doc-create", "doc-update", "doc-show", "create", "update", "show", "merge-preview", "merge-apply",
                "merge-show", "undo", "list", "verify"):
        assert sub in root.stdout
        r = run_cli("content-branch", sub, "--help")
        assert r.returncode == 0 and r.stdout.strip() and "Traceback" not in r.stderr, (sub, r.stderr[:500])
    # 错误码登记
    for code, exit_code in CB_CODES.items():
        assert code in CODES and CODES[code]["exit"] == exit_code and CODES[code]["severity"] == "error", code
        assert CODES[code]["message"] and CODES[code]["fix"]
    # 文档 §87 + 方案 §10
    cli_md = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 87." in cli_md and "content-branch" in cli_md and "nf-content-doc/1" in cli_md
    assert "NF-CBM-005" in cli_md and "test_v7_25_e2e.py" in cli_md and "MCP/Studio 如实未做" in cli_md
    plan_md = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_md and "V7-25" in plan_md and "task-92" in plan_md and "test_v7_25_e2e.py" in plan_md
    assert "content_branch.py" in plan_md and "14" in plan_md


# --------------------------------------------------------------------------- Q02

def test_q02_doc_create_update_versions_history_zero_write(tmp_path):
    root = tmp_path / "root"
    doc_in = {"title": "Doc A", "blocks": copy.deepcopy(SIMPLE)}
    res = cb.create_doc(root, doc_in, by="alice", at=T0)
    _schema("nf-content-doc-create.schema.json", res)
    _schema("nf-content-doc.schema.json", res["doc"])
    d = res["doc"]
    assert res["written"] is True and res["already"] is False and res["path"] == "content-docs/" + d["id"] + ".json"
    assert d["id"] == cb.doc_id_for("Doc A", SIMPLE)
    assert d["revision"] == 1 and d["content_digest"] == digest({"title": "Doc A", "blocks": SIMPLE})
    assert d["doc_digest"] == cb.doc_digest_of(d) and d["history"][0]["changed"] == ["create"]
    assert d["history"][0]["previous_digest"] is None and d["history"][0]["merge_id"] is None
    assert (root / "content-docs" / (d["id"] + ".json")).read_bytes() == canonical_bytes(d)
    assert (root / "content-docs" / "versions" / d["id"] / "v1.json").read_bytes() == canonical_bytes(d)
    did = d["id"]
    # 同内容幂等
    before = _state(root)
    r2 = cb.create_doc(root, doc_in, by="alice", at=T0)
    assert r2["already"] is True and r2["written"] is False and r2["doc_digest"] == res["doc_digest"]
    assert _state(root) == before
    # 同 id 异内容 → 004 零写
    _app_err(lambda: cb.create_doc(root, {"id": did, "title": "Doc A", "blocks": SIMPLE[:2]}, by="alice", at=T0), "NF-CBM-004")
    assert _state(root) == before
    # 非法输入 → 001 零写
    bads = [[], {"title": "x"}, {"title": "x", "blocks": []}, {"title": "x", "blocks": SIMPLE, "extra": 1},
            {"title": "x", "blocks": [SIMPLE[0], SIMPLE[0]]},
            {"title": "x", "blocks": [{"id": "bad id", "type": "para", "text": "x"}]},
            {"title": "x", "blocks": [{"id": "b1", "type": "", "text": "x"}]},
            {"title": "x", "blocks": [{"id": "b1", "type": "para", "text": ""}]},
            {"title": "x", "blocks": [{"id": "b1", "type": "para", "text": "x", "attrs": {"Bad": "v"}}]},
            {"title": "x", "blocks": [{"id": "b1", "type": "para", "text": "x", "extra": 1}]},
            {"id": "doc_zzz", "title": "x", "blocks": SIMPLE},
            {"schema": "wrong/1", "title": "x", "blocks": SIMPLE}]
    for bad in bads:
        _app_err(lambda b=bad: cb.create_doc(root, b, by="alice", at=T0), "NF-CBM-001")
    assert _state(root) == before
    # doc-update 写闸 / 乐观锁 / 旧版本 / history
    new_blocks = copy.deepcopy(SIMPLE)
    new_blocks[1]["text"] = "new-b2"
    new_blocks.append({"id": "b9", "type": "note", "text": "added"})
    _app_err(lambda: cb.update_doc(root, did, {"blocks": new_blocks}, revision=1, confirm=False, by="carol", at=T3), "NF-CBM-004")
    assert _state(root) == before
    _app_err(lambda: cb.update_doc(root, did, {"blocks": new_blocks}, revision=2, confirm=True, by="carol", at=T3), "NF-CBM-003")
    assert _state(root) == before
    _app_err(lambda: cb.update_doc(root, did, {"blocks": new_blocks, "id": "x"}, revision=1, confirm=True, by="carol", at=T3), "NF-CBM-001")
    _app_err(lambda: cb.update_doc(root, "doc_0000000000000000", {"blocks": new_blocks}, confirm=True, at=T3), "NF-CBM-002")
    assert _state(root) == before
    u = _doc_upd(root, did, blocks=new_blocks, rev=1)
    _schema("nf-content-doc-update.schema.json", u)
    _schema("nf-content-doc.schema.json", u["doc"])
    assert u["revision"] == 2 and u["previous_revision"] == 1 and u["previous_digest"] == res["doc_digest"]
    assert u["changed"] is True and u["already"] is False and u["written"] is True
    assert u["changes"] == ["blocks/b2/text", "blocks/b9"]
    assert u["doc"]["doc_digest"] == cb.doc_digest_of(u["doc"])
    assert len(u["doc"]["history"]) == 2 and u["doc"]["history"][1]["previous_digest"] == res["doc_digest"]
    assert u["doc"]["history"][1]["by"] == "carol" and u["doc"]["history"][1]["at"] == T3
    assert u["doc"]["history"][1]["reason"] == "main edit" and u["doc"]["history"][1]["merge_id"] is None
    v1_bytes = (root / "content-docs" / "versions" / did / "v1.json").read_bytes()
    assert v1_bytes == canonical_bytes(res["doc"])  # 旧版本字节保留
    assert (root / "content-docs" / "versions" / did / "v2.json").read_bytes() == canonical_bytes(u["doc"])
    # show 旧版本 / 当前 / 不存在
    s1 = cb.show_doc(root, did, revision=1)
    _schema("nf-content-doc-show.schema.json", s1)
    assert s1["doc"] == res["doc"] and s1["requested_revision"] == 1 and s1["current_revision"] == 2
    assert [v["revision"] for v in s1["versions"]] == [1, 2] and s1["versions"][1]["current"] is True
    sc = cb.show_doc(root, did)
    _schema("nf-content-doc-show.schema.json", sc)
    assert sc["doc"] == u["doc"] and sc["requested_revision"] == 2
    _app_err(lambda: cb.show_doc(root, did, revision=3), "NF-CBM-002")
    _app_err(lambda: cb.show_doc(root, did, revision=0), "NF-CBM-001")
    # 同内容更新幂等不涨版
    before2 = _state(root)
    same = _doc_upd(root, did, blocks=new_blocks, rev=2, at="2026-12-19T04:09:00Z")
    _schema("nf-content-doc-update.schema.json", same)
    assert same["already"] is True and same["written"] is False and same["changed"] is False
    assert same["revision"] == 2 and same["changes"] == [] and _state(root) == before2
    # 旧 revision 更新 stale 零写
    _app_err(lambda: _doc_upd(root, did, title="X", rev=1), "NF-CBM-003")
    assert _state(root) == before2
    v = cb.verify(root)
    assert v["verified"] is True and v["counts"]["docs"] == 1 and v["counts"]["versions"] == 2
    # 文档 title 也可用于引用；unknown title → 002
    assert cb.show_doc(root, "Doc A")["doc"]["id"] == did
    _app_err(lambda: cb.show_doc(root, "No Such Title"), "NF-CBM-002")


# --------------------------------------------------------------------------- Q03

def test_q03_branch_create_from_real_base_duplicate_and_bad_base(tmp_path):
    root = tmp_path / "root"
    did, c = _new_doc(root, "Branch Base")
    doc_before = _state(root)
    b1 = cb.create_branch(root, did, name="feature", by="bob", at=T1)
    _schema("nf-content-branch-create.schema.json", b1)
    _schema("nf-content-branch.schema.json", b1["branch"])
    br = b1["branch"]
    assert br["id"] == cb.branch_id_for(did, c["doc"]["content_digest"], "feature") and br["name"] == "feature"
    assert br["doc_id"] == did and br["status"] == "open" and br["merge_id"] is None and br["revision"] == 1
    assert br["base_revision"] == 1 and br["base_digest"] == c["doc"]["content_digest"]
    assert br["base_snapshot"] == {"title": "Branch Base", "blocks": SIMPLE}
    assert br["working"] == br["base_snapshot"] and br["working_digest"] == br["base_digest"]
    assert br["history"] == [{"revision": 1, "digest": br["working_digest"], "previous_digest": None, "by": "bob",
                              "at": T1, "changed": ["branch"], "reason": None}]
    assert br["branch_digest"] == cb.branch_digest_of(br)
    assert b1["branch_digest"] == br["branch_digest"] and b1["written"] is True and b1["already"] is False
    assert (root / "content-branches" / (br["id"] + ".json")).read_bytes() == canonical_bytes(br)
    new_files = set(_state(root)) - set(doc_before)
    assert new_files == {"content-branches", "content-branches/" + br["id"] + ".json"}
    assert {k: v for k, v in _state(root).items() if k != "content-branches" and not k.startswith("content-branches/")} == doc_before
    assert _read(root / "content-docs" / (did + ".json")) == c["doc"]  # base 文档不改
    # 重复 branch（默认 id 或显式 id）→ 004 零写
    before = _state(root)
    _app_err(lambda: cb.create_branch(root, did, name="feature", by="bob", at=T1), "NF-CBM-004")
    _app_err(lambda: cb.create_branch(root, did, name="other", branch_id=br["id"], by="bob", at=T1), "NF-CBM-004")
    assert _state(root) == before
    # 另一支线独立
    b2 = cb.create_branch(root, did, name="other", by="carol", at=T1)
    br2 = b2["branch"]
    assert br2["id"] != br["id"] and br2["base_digest"] == br["base_digest"] and br2["status"] == "open"
    assert _read(root / "content-branches" / (br["id"] + ".json")) == br
    # show
    sb = cb.show_branch(root, br["id"])
    _schema("nf-content-branch-show.schema.json", sb)
    assert sb["branch"] == br and sb["base_snapshot"] == br["base_snapshot"]
    assert sb["current_doc_revision"] == 1 and sb["base_still_in_doc_versions"] is True
    assert cb.show_branch(root, "feature")["branch"]["id"] == br["id"]
    # 缺文档 → 002；非法 name/branch-id → 001
    before3 = _state(root)
    _app_err(lambda: cb.create_branch(root, "doc_0000000000000000", name="x", by="bob", at=T1), "NF-CBM-002")
    _app_err(lambda: cb.create_branch(root, "No Such Doc", name="x", by="bob", at=T1), "NF-CBM-002")
    _app_err(lambda: cb.create_branch(root, did, name="", by="bob", at=T1), "NF-CBM-001")
    _app_err(lambda: cb.create_branch(root, did, name="x", branch_id="brc_bad", by="bob", at=T1), "NF-CBM-001")
    assert _state(root) == before3
    # 坏 base（文档被改非 canonical）→ 005 拒绝；版本缺失 → 005
    bad_root = tmp_path / "bad_doc"
    did2, _ = _new_doc(bad_root, "Bad Base")
    _write_json(bad_root / "content-docs" / (did2 + ".json"), _read(bad_root / "content-docs" / (did2 + ".json")))
    _app_err(lambda: cb.create_branch(bad_root, did2, name="f", by="bob", at=T1), "NF-CBM-005")
    bad2 = tmp_path / "missing_version"
    did3, _ = _new_doc(bad2, "Missing Version")
    (bad2 / "content-docs" / "versions" / did3 / "v1.json").unlink()
    _app_err(lambda: cb.create_branch(bad2, did3, name="f", by="bob", at=T1), "NF-CBM-005")
    # 非法 verify/verify target 缺失
    _app_err(lambda: cb.verify(root, "doc_0000000000000000"), "NF-CBM-002")
    _app_err(lambda: cb.verify(root, "brc_0000000000000000"), "NF-CBM-002")


# --------------------------------------------------------------------------- Q04

def test_q04_branch_update_confirm_revision_history_and_independence(tmp_path):
    root = tmp_path / "root"
    did, c = _new_doc(root, "Edit Base")
    b1 = _new_branch(root, did, "feature")
    b2 = _new_branch(root, did, "other")
    br1_before = _read(root / "content-branches" / (b1 + ".json"))
    br2_before = _read(root / "content-branches" / (b2 + ".json"))
    doc_before = _state(root / "content-docs")
    new_blocks = copy.deepcopy(SIMPLE)
    new_blocks[1]["text"] = "branch-b2"
    new_blocks.append({"id": "b4", "type": "note", "text": "branch added"})
    before = _state(root)
    _app_err(lambda: cb.update_branch(root, b1, {"blocks": new_blocks}, revision=1, confirm=False, by="bob", at=T2), "NF-CBM-004")
    assert _state(root) == before
    _app_err(lambda: cb.update_branch(root, b1, {"blocks": new_blocks}, revision=2, confirm=True, by="bob", at=T2), "NF-CBM-003")
    _app_err(lambda: cb.update_branch(root, "brc_0000000000000000", {"blocks": new_blocks}, confirm=True, by="bob", at=T2), "NF-CBM-002")
    _app_err(lambda: cb.update_branch(root, b1, {"blocks": new_blocks, "revision": 2}, confirm=True, by="bob", at=T2), "NF-CBM-001")
    _app_err(lambda: cb.update_branch(root, b1, {}, confirm=True, by="bob", at=T2), "NF-CBM-001")
    assert _state(root) == before
    u = _upd(root, b1, new_blocks, rev=1)
    _schema("nf-content-branch-update.schema.json", u)
    _schema("nf-content-branch.schema.json", u["branch"])
    nb = u["branch"]
    assert u["revision"] == 2 and u["previous_revision"] == 1 and u["changed"] is True and u["written"] is True
    assert u["already"] is False and u["changes"] == ["blocks/b2/text", "blocks/b4"]
    assert u["previous_digest"] == br1_before["working_digest"] and nb["working_digest"] != br1_before["working_digest"]
    assert nb["working_digest"] == digest({"title": "Edit Base", "blocks": new_blocks})
    assert nb["working"] == {"title": "Edit Base", "blocks": new_blocks}
    assert nb["base_snapshot"] == br1_before["base_snapshot"] and nb["base_digest"] == br1_before["base_digest"]
    assert nb["base_revision"] == 1 and nb["status"] == "open" and nb["merge_id"] is None
    assert nb["revision"] == 2 and len(nb["history"]) == 2
    h1 = nb["history"][1]
    assert h1 == {"revision": 2, "digest": nb["working_digest"], "previous_digest": br1_before["working_digest"],
                  "by": "bob", "at": T2, "changed": ["blocks/b2/text", "blocks/b4"], "reason": "edit"}
    assert nb["history"][0] == br1_before["history"][0]
    assert nb["branch_digest"] == cb.branch_digest_of(nb)
    assert (root / "content-branches" / (b1 + ".json")).read_bytes() == canonical_bytes(nb)
    # base 与其他支线不变
    assert _state(root / "content-docs") == doc_before
    assert _read(root / "content-branches" / (b2 + ".json")) == br2_before
    assert _read(root / "content-docs" / (did + ".json")) == c["doc"]
    # 幂等同内容不涨版
    before2 = _state(root)
    same = _upd(root, b1, new_blocks, rev=2, at="2026-12-19T04:20:00Z")
    _schema("nf-content-branch-update.schema.json", same)
    assert same["already"] is True and same["written"] is False and same["changed"] is False
    assert same["revision"] == 2 and same["previous_revision"] == 2 and same["changes"] == []
    assert _state(root) == before2
    # 再次编辑：title 变化，history 链继续
    u2 = cb.update_branch(root, b1, {"title": "Branch Title"}, revision=2, confirm=True, by="bob", at="2026-12-19T04:21:00Z", reason="retitle")
    _schema("nf-content-branch-update.schema.json", u2)
    assert u2["revision"] == 3 and u2["changes"] == ["title"] and u2["previous_digest"] == nb["working_digest"]
    nb2 = u2["branch"]
    assert [h["revision"] for h in nb2["history"]] == [1, 2, 3]
    assert nb2["history"][2]["previous_digest"] == nb2["history"][1]["digest"] == nb["working_digest"]
    assert nb2["working"]["title"] == "Branch Title" and nb2["base_snapshot"]["title"] == "Edit Base"
    assert len(cb.show_branch(root, b1)["history"]) == 3
    _schema("nf-content-branch-show.schema.json", cb.show_branch(root, b1))
    # other 支线仍可用同一基线独立编辑
    other_blocks = copy.deepcopy(SIMPLE)
    other_blocks[2]["text"] = "other-b3"
    ou = _upd(root, b2, other_blocks, rev=1, at="2026-12-19T04:22:00Z")
    assert ou["revision"] == 2 and ou["branch"]["base_digest"] == br2_before["base_digest"]
    assert cb.show_branch(root, b1)["branch"] == nb2  # 不受 other 影响
    v = cb.verify(root)
    assert v["verified"] is True and v["counts"]["docs"] == 1 and v["counts"]["branches"] == 2


# --------------------------------------------------------------------------- Q05

def test_q05_preview_baseline_changes_and_read_only_zero_write(tmp_path):
    root = _copy_fixture(tmp_path)
    before = _state(root)
    pv = cb.merge_preview(root, BID)
    _schema("nf-content-merge-preview.schema.json", pv)
    assert _state(root) == before  # 只读零写（不建目录不改字节）
    fixture_pv = _read(FX_PREVIEW)
    assert pv == fixture_pv  # 夹具预览完全可复现
    assert pv["preview_digest"] == EXPECTED["preview_digest"]
    assert pv["preview_digest"] == cb.preview_digest_of(pv)
    doc = _read(root / "content-docs" / (DID + ".json"))
    br = _read(root / "content-branches" / (BID + ".json"))
    assert pv["base_snapshot"] == br["base_snapshot"]
    assert pv["ours_snapshot"] == br["working"]
    assert pv["theirs_snapshot"] == cb._content_from_doc(doc)
    assert pv["base_digest"] == br["base_digest"] == digest(pv["base_snapshot"])
    assert pv["ours_digest"] == br["working_digest"] == digest(pv["ours_snapshot"])
    assert pv["theirs_digest"] == doc["content_digest"] == digest(pv["theirs_snapshot"])
    assert pv["base_revision"] == 1 and pv["ours_revision"] == 2 and pv["theirs_revision"] == 2
    # changes 展示 baseline 与两侧
    by_path = {c["path"]: c for c in pv["changes"]}
    assert set(by_path) == set(EXPECTED["change_paths"])
    assert by_path["blocks/b2/text"] == {"path": "blocks/b2/text", "block_id": "b2", "kind": "modified",
                                         "base": "基线第二段", "ours": "支线第二段", "theirs": "主线第二段",
                                         "ours_changed": True, "theirs_changed": True}
    assert by_path["blocks/b3/text"]["ours"] == "基线第三段" and by_path["blocks/b3/text"]["theirs"] == "主线第三段（已修订）"
    assert by_path["blocks/b3/text"]["ours_changed"] is False and by_path["blocks/b3/text"]["theirs_changed"] is True
    assert by_path["blocks/b4"] == {"path": "blocks/b4", "block_id": "b4", "kind": "added", "base": None,
                                    "ours": {"id": "b4", "type": "note", "text": "支线新增段落"}, "theirs": None,
                                    "ours_changed": True, "theirs_changed": False}
    assert by_path["blocks/b5"]["theirs"] == {"id": "b5", "type": "quote", "text": "主线新增引文"}
    assert by_path["blocks/b1/attrs/level"]["base"] == "1" and by_path["blocks/b1/attrs/level"]["ours"] == "2"
    # conflicts 与 auto_merges 互斥、summary 对账
    conflict_paths = {c["path"] for c in pv["conflicts"]}
    auto_paths = {a["path"] for a in pv["auto_merges"]}
    assert conflict_paths.isdisjoint(auto_paths) and conflict_paths <= set(by_path) and auto_paths <= set(by_path)
    assert pv["summary"] == {"changes": len(pv["changes"]), "conflicts": len(pv["conflicts"]),
                             "auto_merges": len(pv["auto_merges"]), "resolution_required": True}
    # 空 root / 未知分支：002 且不建目录
    empty = tmp_path / "empty"
    _app_err(lambda: cb.merge_preview(empty, BID), "NF-CBM-002")
    _app_err(lambda: cb.merge_preview(empty, "no-such-branch"), "NF-CBM-002")
    assert not empty.exists()
    _app_err(lambda: cb.merge_preview(root, "brc_0000000000000000"), "NF-CBM-002")
    assert _state(root) == before
    # 预览后主线无变化 → 再次预览完全相同（无时间戳）
    assert cb.merge_preview(root, "feature") == pv


# --------------------------------------------------------------------------- Q06

def test_q06_preview_auto_merge_single_side_same_change_non_overlapping(tmp_path):
    # A. 仅 ours 改动 → 自动取 ours
    ra = tmp_path / "a"
    did, _ = _new_doc(ra, "Auto A")
    b = _new_branch(ra, did)
    ours = copy.deepcopy(SIMPLE)
    ours[1]["text"] = "ours-b2"
    _upd(ra, b, ours, rev=1)
    pv = cb.merge_preview(ra, b)
    _schema("nf-content-merge-preview.schema.json", pv)
    assert pv["conflicts"] == [] and pv["summary"]["resolution_required"] is False
    assert pv["auto_merges"] == [{"path": "blocks/b2/text", "block_id": "b2", "kind": "modified",
                                  "source": "ours", "value": "ours-b2"}]
    assert pv["changes"] == [{"path": "blocks/b2/text", "block_id": "b2", "kind": "modified",
                              "base": "base-b2", "ours": "ours-b2", "theirs": "base-b2",
                              "ours_changed": True, "theirs_changed": False}]
    before = _state(ra)
    ap = cb.merge_apply(ra, b, preview=pv, choices={}, confirm=True, by="dave", reason="auto ours", at=T4)
    _schema("nf-content-merge-apply.schema.json", ap)
    assert ap["receipt"]["choices"] == {} and ap["receipt"]["auto_merges"] == pv["auto_merges"]
    assert ap["merged_doc"]["blocks"] == ours and ap["merged_doc"]["revision"] == 2
    assert ap["merged_doc"]["history"][-1]["changed"] == ["blocks/b2/text"]
    assert before != _state(ra)
    assert cb.verify(ra)["verified"] is True
    # B. 仅 theirs 改动（主线编辑 + 新增）→ 自动取 theirs
    rb = tmp_path / "b"
    did, _ = _new_doc(rb, "Auto B")
    b = _new_branch(rb, did)
    theirs = copy.deepcopy(SIMPLE)
    theirs[0]["text"] = "theirs-b1"
    theirs.append({"id": "b9", "type": "quote", "text": "theirs new"})
    _doc_upd(rb, did, blocks=theirs, rev=1)
    pv = cb.merge_preview(rb, b)
    assert pv["conflicts"] == []
    assert pv["auto_merges"] == [
        {"path": "blocks/b1/text", "block_id": "b1", "kind": "modified", "source": "theirs", "value": "theirs-b1"},
        {"path": "blocks/b9", "block_id": "b9", "kind": "added", "source": "theirs",
         "value": {"id": "b9", "type": "quote", "text": "theirs new"}},
    ]
    ap = cb.merge_apply(rb, b, preview=pv, choices={}, confirm=True, by="dave", reason="auto theirs", at=T4)
    assert ap["merged_doc"]["blocks"] == theirs and ap["merged_doc"]["revision"] == 3
    assert ap["merged_doc"]["title"] == "Auto B"
    assert ap["merged_doc"]["history"][-1]["changed"] == []  # 合并结果与当前主线一致，但仍写新 revision
    assert ap["receipt"]["result_digest"] == digest({"title": "Auto B", "blocks": theirs})
    assert cb.verify(rb)["verified"] is True
    # C. 两侧改成相同值 → source=both 自动合；另一块仅 theirs 改 → theirs
    rc = tmp_path / "c"
    did, _ = _new_doc(rc, "Auto C")
    b = _new_branch(rc, did)
    ours = copy.deepcopy(SIMPLE)
    ours[1]["text"] = "same-b2"
    _upd(rc, b, ours, rev=1)
    theirs = copy.deepcopy(SIMPLE)
    theirs[1]["text"] = "same-b2"
    theirs[2]["text"] = "theirs-b3"
    _doc_upd(rc, did, blocks=theirs, rev=1)
    pv = cb.merge_preview(rc, b)
    assert pv["conflicts"] == []
    assert {(a["path"], a["source"], a["value"]) for a in pv["auto_merges"]} == {
        ("blocks/b2/text", "both", "same-b2"), ("blocks/b3/text", "theirs", "theirs-b3")}
    ap = cb.merge_apply(rc, b, preview=pv, choices={}, confirm=True, by="dave", reason="same change", at=T4)
    assert ap["merged_doc"]["blocks"] == theirs
    assert cb.verify(rc)["verified"] is True
    # D. 不重叠块/不同新增 → 自动合，结果按 base 顺序 + ours 新块 + theirs 新块
    rd = tmp_path / "d"
    did, _ = _new_doc(rd, "Auto D")
    b = _new_branch(rd, did)
    ours = copy.deepcopy(SIMPLE)
    ours[1]["text"] = "ours-b2"
    ours.append({"id": "b4", "type": "note", "text": "ours-new"})
    _upd(rd, b, ours, rev=1)
    theirs = copy.deepcopy(SIMPLE)
    theirs[2]["text"] = "theirs-b3"
    theirs.append({"id": "b5", "type": "quote", "text": "theirs-new"})
    _doc_upd(rd, did, blocks=theirs, rev=1)
    pv = cb.merge_preview(rd, b)
    assert pv["conflicts"] == []
    assert [(a["path"], a["kind"], a["source"]) for a in pv["auto_merges"]] == [
        ("blocks/b2/text", "modified", "ours"), ("blocks/b3/text", "modified", "theirs"),
        ("blocks/b4", "added", "ours"), ("blocks/b5", "added", "theirs")]
    ap = cb.merge_apply(rd, b, preview=pv, choices={}, confirm=True, by="dave", reason="non overlap", at=T4)
    merged = ap["merged_doc"]["blocks"]
    assert [x["id"] for x in merged] == ["b1", "b2", "b3", "b4", "b5"]
    assert merged[1]["text"] == "ours-b2" and merged[2]["text"] == "theirs-b3"
    assert merged[3]["text"] == "ours-new" and merged[4]["text"] == "theirs-new"
    assert ap["merged_doc"]["history"][-1]["changed"] == ["blocks/b2/text", "blocks/b4"]
    assert cb.verify(rd)["verified"] is True
    # E. 两侧新增同 id 同内容 → 自动 added both，只出现一次
    re = tmp_path / "e"
    did, _ = _new_doc(re, "Auto E")
    b = _new_branch(re, did)
    shared_new = {"id": "b8", "type": "note", "text": "both add same"}
    ours = copy.deepcopy(SIMPLE) + [copy.deepcopy(shared_new)]
    theirs = copy.deepcopy(SIMPLE) + [copy.deepcopy(shared_new)]
    _upd(re, b, ours, rev=1)
    _doc_upd(re, did, blocks=theirs, rev=1)
    pv = cb.merge_preview(re, b)
    assert pv["conflicts"] == []
    assert pv["auto_merges"] == [{"path": "blocks/b8", "block_id": "b8", "kind": "added", "source": "both",
                                  "value": shared_new}]
    ap = cb.merge_apply(re, b, preview=pv, choices={}, confirm=True, by="dave", reason="both add same", at=T4)
    assert [x["id"] for x in ap["merged_doc"]["blocks"]].count("b8") == 1
    assert cb.verify(re)["verified"] is True


# --------------------------------------------------------------------------- Q07

def test_q07_conflicts_block_field_addadd_deletemodify_title(tmp_path):
    root = tmp_path / "root"
    did, c = _new_doc(root, "Conflict Base")
    b = _new_branch(root, did)
    ours = copy.deepcopy(SIMPLE)
    ours[0]["attrs"]["level"] = "2"
    ours[1]["type"] = "quote"
    ours[1]["text"] = "ours-b2"
    ours = [x for x in ours if x["id"] != "b3"]  # ours 删除 b3
    ours.append({"id": "b7", "type": "note", "text": "ours-b7"})
    _upd(root, b, ours, rev=1)
    theirs = copy.deepcopy(SIMPLE)
    theirs[0]["attrs"]["level"] = "3"
    theirs[1]["type"] = "callout"
    theirs[1]["text"] = "theirs-b2"
    theirs[2]["text"] = "theirs-b3-modified"  # theirs 修改了被 ours 删除的 b3
    theirs.append({"id": "b7", "type": "note", "text": "theirs-b7"})  # 两侧新增同 id 异内容
    _doc_upd(root, did, blocks=theirs, rev=1)
    pv = cb.merge_preview(root, b)
    _schema("nf-content-merge-preview.schema.json", pv)
    by = {x["path"]: x for x in pv["conflicts"]}
    assert set(by) == {"blocks/b1/attrs/level", "blocks/b2/text", "blocks/b2/type", "blocks/b3", "blocks/b7/text"}
    assert by["blocks/b1/attrs/level"] == {"path": "blocks/b1/attrs/level", "block_id": "b1", "kind": "field",
                                            "base": "1", "ours": "2", "theirs": "3"}
    assert by["blocks/b2/text"] == {"path": "blocks/b2/text", "block_id": "b2", "kind": "field",
                                    "base": "base-b2", "ours": "ours-b2", "theirs": "theirs-b2"}
    assert by["blocks/b2/type"] == {"path": "blocks/b2/type", "block_id": "b2", "kind": "field",
                                    "base": "para", "ours": "quote", "theirs": "callout"}
    assert by["blocks/b3"]["kind"] == "delete_modify" and by["blocks/b3"]["block_id"] == "b3"
    assert by["blocks/b3"]["base"] == SIMPLE[2] and by["blocks/b3"]["ours"] is None
    assert by["blocks/b3"]["theirs"] == {"id": "b3", "type": "para", "text": "theirs-b3-modified"}
    assert by["blocks/b7/text"] == {"path": "blocks/b7/text", "block_id": "b7", "kind": "field",
                                    "base": None, "ours": "ours-b7", "theirs": "theirs-b7"}
    assert [x["path"] for x in pv["conflicts"]] == sorted(by)
    assert pv["summary"] == {"changes": len(pv["changes"]), "conflicts": 5,
                             "auto_merges": len(pv["auto_merges"]), "resolution_required": True}
    # 同值字段自动合（b7.type both note）不进冲突
    assert {"path": "blocks/b7/type", "block_id": "b7", "kind": "added", "source": "both", "value": "note"} in pv["auto_merges"]
    auto_paths = {a["path"] for a in pv["auto_merges"]}
    assert auto_paths.isdisjoint(set(by))
    # changes 含全部冲突 path 与 baseline/两侧
    ch = {x["path"]: x for x in pv["changes"]}
    assert set(by) - {"blocks/b7/text"} <= set(ch)  # add-add 的 changes 记在块级 blocks/b7（冲突明细在 conflicts）
    assert "blocks/b7" in ch
    assert ch["blocks/b3"]["kind"] == "removed" and ch["blocks/b3"]["ours"] is None
    assert ch["blocks/b3"]["ours_changed"] is True and ch["blocks/b3"]["theirs_changed"] is True
    assert ch["blocks/b7"]["kind"] == "added" and ch["blocks/b7"]["base"] is None
    assert ch["blocks/b2/type"]["base"] == "para" and ch["blocks/b2/type"]["ours"] == "quote"
    # title 冲突
    r2 = tmp_path / "title"
    did2, _ = _new_doc(r2, "Orig Title")
    b2 = _new_branch(r2, did2)
    cb.update_branch(r2, b2, {"title": "Ours Title"}, revision=1, confirm=True, by="bob", at=T2)
    _doc_upd(r2, did2, title="Theirs Title", rev=1)
    pv2 = cb.merge_preview(r2, b2)
    assert pv2["conflicts"] == [{"path": "title", "block_id": None, "kind": "field",
                                 "base": "Orig Title", "ours": "Ours Title", "theirs": "Theirs Title"}]
    assert pv2["auto_merges"] == []
    assert pv2["changes"][0]["path"] == "title" and pv2["changes"][0]["kind"] == "modified"
    assert pv2["summary"]["resolution_required"] is True
    # 预览只读
    before = _state(root)
    assert cb.merge_preview(root, b) == pv
    assert _state(root) == before


# --------------------------------------------------------------------------- Q08

def test_q08_preview_digest_deterministic_and_two_copies_identical(tmp_path):
    ra = _copy_fixture(tmp_path, "a")
    rb = _copy_fixture(tmp_path, "b")
    pa = cb.merge_preview(ra, BID)
    pb = cb.merge_preview(rb, BID)
    assert pa == pb == _read(FX_PREVIEW)
    assert pa["preview_digest"] == cb.preview_digest_of(pa) == EXPECTED["preview_digest"]
    assert digest({k: v for k, v in pa.items() if k != "preview_digest"}) == pa["preview_digest"]
    # 与调用时间/root 无关
    time.sleep(0.01)
    assert cb.merge_preview(ra, BID)["preview_digest"] == pa["preview_digest"]
    # 两副本同参数 apply → 所有文件字节完全一致（含 receipt/merged_doc/branch）
    aa = _apply_fixture(ra)
    ab = _apply_fixture(rb)
    assert aa["merge_id"] == ab["merge_id"] == EXPECTED["merge_id"]
    assert aa["receipt_digest"] == ab["receipt_digest"] == EXPECTED["receipt_digest"]
    assert aa["merged_doc"] == ab["merged_doc"]
    assert aa["merged_doc"]["doc_digest"] == ab["merged_doc"]["doc_digest"]
    assert _state(ra) == _state(rb)
    # id 公式确定
    assert aa["merge_id"] == cb.merge_id_for(BID, EXPECTED["preview_digest"], CHOICES)
    assert aa["receipt"]["receipt_digest"] == cb.receipt_digest_of(aa["receipt"])
    assert (ra / "content-merges" / (aa["merge_id"] + ".json")).read_bytes() == canonical_bytes(aa["receipt"])
    # 同预览摘要下 choices 不同 → merge_id 不同
    rc = _copy_fixture(tmp_path, "c")
    other = _apply_fixture(rc, {"blocks/b1/attrs/level": "accept_theirs", "blocks/b2/text": "keep_ours"})
    assert other["merge_id"] != aa["merge_id"]
    assert other["preview_digest"] == pa["preview_digest"]
    # 预览保存为文件后 JSON 往返不改 digest
    saved = _write_json(tmp_path / "pv.json", pa)
    assert cb.merge_preview(_copy_fixture(tmp_path, "d"), BID)["preview_digest"] == _read(saved)["preview_digest"]


# --------------------------------------------------------------------------- Q09

def test_q09_apply_gates_missing_unknown_illegal_choices_and_stale_preview_zero_write(tmp_path):
    root = _copy_fixture(tmp_path)
    pv = cb.merge_preview(root, BID)
    assert [c["path"] for c in pv["conflicts"]] == EXPECTED["conflict_paths"]
    before = _state(root)

    def rejected(choices, **kw):
        args = dict(preview=pv, choices=choices, confirm=True, by="dave", reason="gate test", at=T4)
        args.update(kw)
        e = _app_err(lambda: cb.merge_apply(root, BID, **args), "NF-CBM-004")
        assert _state(root) == before
        return e

    # 缺 confirm / by / reason
    rejected(CHOICES, confirm=False)
    rejected(CHOICES, by=None)
    rejected(CHOICES, reason=None)
    rejected(CHOICES, reason="")
    # choices 形状/缺失/未知/非法值
    rejected(None)
    rejected([])
    rejected("blocks/b2/text=keep_ours")
    e = rejected({"blocks/b2/text": "keep_ours"})
    assert e.result["missing"] == ["blocks/b1/attrs/level"] and e.result["written"] is False
    e = rejected(dict(CHOICES, **{"blocks/zzz/text": "keep_ours"}))
    assert e.result["unknown"] == ["blocks/zzz/text"]
    e = rejected({"blocks/b1/attrs/level": "keep_ours", "blocks/b2/text": "accept_ours"})
    assert e.result["illegal"] == ["blocks/b2/text"]
    rejected({"blocks/b1/attrs/level": "keep_ours", "blocks/b2/text": "both"})
    rejected({"blocks/b1/attrs/level": "keep_ours", "blocks/b2/text": 1})
    rejected({"blocks/b1/attrs/level": "keep_ours", "blocks/b2/text": None})
    # 非法 --preview 类型 / 缺分支
    _app_err(lambda: cb.merge_apply(root, BID, preview="not-a-digest", choices=CHOICES, confirm=True, by="dave", reason="x", at=T4), "NF-CBM-001")
    _app_err(lambda: cb.merge_apply(root, "brc_0000000000000000", preview=pv, choices=CHOICES, confirm=True, by="dave", reason="x", at=T4), "NF-CBM-002")
    assert _state(root) == before
    # 篡改 preview 对象 → 005 零写
    tampered = copy.deepcopy(pv)
    tampered["conflicts"][0]["theirs"] = "9"
    _app_err(lambda: cb.merge_apply(root, BID, preview=tampered, choices=CHOICES, confirm=True, by="dave", reason="x", at=T4), "NF-CBM-005")
    assert _state(root) == before
    tampered2 = copy.deepcopy(pv)
    tampered2["summary"]["conflicts"] = 1
    _app_err(lambda: cb.merge_apply(root, BID, preview=tampered2, choices=CHOICES, confirm=True, by="dave", reason="x", at=T4), "NF-CBM-005")
    assert _state(root) == before
    # stale preview：主线在预览后又编辑 → 旧 preview 对象/旧 digest 都拒绝零写
    _doc_upd(root, DID, title="主线在预览后改名", rev=2, at="2026-12-19T04:31:00Z")
    after_edit = _state(root)
    e = _app_err(lambda: cb.merge_apply(root, BID, preview=pv, choices=CHOICES, confirm=True, by="dave", reason="stale", at=T4), "NF-CBM-003")
    assert e.result["stale"] is True and e.result["written"] is False
    assert _state(root) == after_edit
    e = _app_err(lambda: cb.merge_apply(root, BID, preview=pv["preview_digest"], choices=CHOICES, confirm=True, by="dave", reason="stale", at=T4), "NF-CBM-003")
    assert e.result["stale"] is True
    assert _state(root) == after_edit
    # 当前重新预览：title 是 theirs-only 改动（auto），冲突 path 不变
    pv_new = cb.merge_preview(root, BID)
    assert pv_new["preview_digest"] != pv["preview_digest"]
    assert [c["path"] for c in pv_new["conflicts"]] == EXPECTED["conflict_paths"]
    # 重复 JSON 键的 choices 输入解析拒绝 001
    _app_err(lambda: cb.read_input_json('{"blocks/b1/attrs/level":"keep_ours","blocks/b1/attrs/level":"accept_theirs"}', what="--choices"), "NF-CBM-001")
    # 用旧 choices 对新预览可以成功（随后清理不影响其他测试）
    ap = cb.merge_apply(root, BID, preview=pv_new, choices=CHOICES, confirm=True, by="dave", reason="fresh preview", at=T4)
    assert ap["merged_doc"]["title"] == "主线在预览后改名"


# --------------------------------------------------------------------------- Q10

def test_q10_apply_choices_correct_auto_kept_parents_unchanged_old_versions_kept(tmp_path):
    root = _copy_fixture(tmp_path)
    other = _new_branch(root, DID, "other")
    other_bytes = (root / "content-branches" / (other + ".json")).read_bytes()
    pre_branch = _read(root / "content-branches" / (BID + ".json"))
    pre_doc_bytes = (root / "content-docs" / (DID + ".json")).read_bytes()
    pre_doc = _read(root / "content-docs" / (DID + ".json"))
    v1_bytes = (root / "content-docs" / "versions" / DID / "v1.json").read_bytes()
    v2_bytes = (root / "content-docs" / "versions" / DID / "v2.json").read_bytes()
    pv = _read(FX_PREVIEW)
    ap = _apply_fixture(root, CHOICES, pv)
    md = ap["merged_doc"]
    _schema("nf-content-doc.schema.json", md)
    # 逐 path 结果：b1 attrs level keep_ours=2；b2 text accept_theirs=主线第二段；auto 保留 b3 theirs/b4 ours/b5 theirs
    assert md["blocks"] == EXPECTED["merged_blocks"]
    assert md["blocks"][0] == {"id": "b1", "type": "heading", "text": "发布说明", "attrs": {"level": "2"}}
    assert md["blocks"][1]["text"] == "主线第二段" and md["blocks"][2]["text"] == "主线第三段（已修订）"
    assert md["blocks"][3]["text"] == "支线新增段落" and md["blocks"][4]["text"] == "主线新增引文"
    assert md["revision"] == 3 and md["title"] == TITLE
    assert md["content_digest"] == ap["result_digest"] == digest({"title": TITLE, "blocks": md["blocks"]})
    assert md["doc_digest"] == ap["merged_doc_digest"] == cb.doc_digest_of(md)
    assert md["history"][:-1] == pre_doc["history"] and len(md["history"]) == 3
    h = md["history"][-1]
    assert h["revision"] == 3 and h["previous_digest"] == pre_doc["doc_digest"]
    assert h["merge_id"] == ap["merge_id"] == EXPECTED["merge_id"]
    assert h["by"] == "dave" and h["at"] == T4 and h["reason"] == "合入 feature 支线"
    assert h["changed"] == ["blocks/b1/attrs/level", "blocks/b4"]  # 相对主线父版本：b2 accept_theirs 未改变主线值
    r = ap["receipt"]
    _schema("nf-content-merge-receipt.schema.json", r)
    assert ap["receipt_digest"] == r["receipt_digest"] == cb.receipt_digest_of(r) == EXPECTED["receipt_digest"]
    assert r["merge_id"] == ap["merge_id"] and r["branch_id"] == BID and r["doc_id"] == DID
    assert r["choices"] == CHOICES and r["by"] == "dave" and r["at"] == T4 and r["reason"] == "合入 feature 支线"
    assert r["base_digest"] == EXPECTED["base_digest"] and r["ours_digest"] == EXPECTED["ours_digest"]
    assert r["theirs_digest"] == EXPECTED["theirs_digest"] and r["result_digest"] == ap["result_digest"]
    assert r["preview_digest"] == pv["preview_digest"] and r["preview"] == pv
    assert r["auto_merges"] == pv["auto_merges"] == [a for a in pv["auto_merges"]]
    assert r["merged_doc"] == md
    assert r["previous_revision"] == 2 and r["previous_doc_digest"] == pre_doc["doc_digest"]
    assert r["previous_content_digest"] == pre_doc["content_digest"]
    assert r["previous_file_sha256"] == sha256_hex(pre_doc_bytes)
    assert r["result_doc_digest"] == md["doc_digest"]
    assert ap["doc_path"] == "content-docs/" + DID + ".json"
    assert ap["version_path"] == "content-docs/versions/" + DID + "/v3.json"
    assert ap["receipt_path"] == "content-merges/" + ap["merge_id"] + ".json"
    assert ap["written"] is True and ap["already"] is False
    # 落盘字节
    assert (root / ap["receipt_path"]).read_bytes() == canonical_bytes(r)
    assert (root / ap["version_path"]).read_bytes() == canonical_bytes(md)
    assert (root / "content-docs" / (DID + ".json")).read_bytes() == canonical_bytes(md)
    # 父母文档旧版本 / base 快照 / 其他支线不改
    assert (root / "content-docs" / "versions" / DID / "v1.json").read_bytes() == v1_bytes
    assert (root / "content-docs" / "versions" / DID / "v2.json").read_bytes() == v2_bytes
    new_branch = _read(root / "content-branches" / (BID + ".json"))
    _schema("nf-content-branch.schema.json", new_branch)
    assert new_branch == ap["branch"]
    assert new_branch["status"] == "merged" and new_branch["merge_id"] == ap["merge_id"]
    for k in ("base_snapshot", "base_digest", "base_revision", "working", "working_digest", "history", "created_by", "created_at", "id", "name", "doc_id"):
        assert new_branch[k] == pre_branch[k], k
    assert new_branch["branch_digest"] == cb.branch_digest_of(new_branch)
    assert (root / "content-branches" / (other + ".json")).read_bytes() == other_bytes
    # show / merge-show / verify / list
    sm = cb.show_merge(root, ap["merge_id"])
    _schema("nf-content-merge-show.schema.json", sm)
    assert sm["status"] == "applied" and sm["undo"] is None and sm["receipt"] == r
    assert sm["current"]["revision"] == 3 and sm["current"]["exact"] is True and sm["current"]["descends_from_result"] is True
    v = cb.verify(root)
    _schema("nf-content-branch-verify.schema.json", v)
    assert v["verified"] is True and v["counts"] == {"docs": 1, "versions": 3, "branches": 2, "merges": 1, "undos": 0}
    ls = cb.list_all(root)
    _schema("nf-content-branch-list.schema.json", ls)
    assert ls["invalid"] == [] and ls["counts"] == {"docs": 1, "branches": 2, "merges": 1, "undos": 0, "invalid": 0}
    assert ls["merges"][0]["status"] == "applied" and ls["merges"][0]["merge_id"] == ap["merge_id"]
    assert {b["id"] for b in ls["branches"]} == {BID, other}
    # merged 后：update / preview / 重复 apply 都 003 零写
    snap = _state(root)
    _app_err(lambda: cb.update_branch(root, BID, {"title": "x"}, confirm=True, by="bob", at=T5), "NF-CBM-003")
    _app_err(lambda: cb.merge_preview(root, BID), "NF-CBM-003")
    _app_err(lambda: cb.merge_apply(root, BID, preview=pv, choices=CHOICES, confirm=True, by="dave", reason="again", at=T5), "NF-CBM-003")
    assert _state(root) == snap
    # 相反 choices：逐 path 反过来
    r2 = _copy_fixture(tmp_path, "opposite")
    pv2 = cb.merge_preview(r2, BID)
    other_choices = {"blocks/b1/attrs/level": "accept_theirs", "blocks/b2/text": "keep_ours"}
    ap2 = cb.merge_apply(r2, BID, preview=pv2, choices=other_choices, confirm=True, by="dave", reason="opposite", at=T4)
    md2 = ap2["merged_doc"]
    assert md2["blocks"][0]["attrs"] == {"level": "3"}
    assert md2["blocks"][1]["text"] == "支线第二段"
    assert md2["blocks"][2]["text"] == "主线第三段（已修订）" and md2["blocks"][3]["text"] == "支线新增段落"
    assert ap2["merge_id"] != ap["merge_id"] and ap2["result_digest"] != ap["result_digest"]
    assert ap2["receipt"]["choices"] == other_choices and ap2["receipt"]["auto_merges"] == pv2["auto_merges"]
    assert cb.verify(r2)["verified"] is True
    # delete_modify 逐 choice：keep_ours 保留 ours 修改；accept_theirs 按 theirs 删除/保留
    rr = tmp_path / "dm"
    did3, _ = _new_doc(rr, "DM Base")
    b3 = _new_branch(rr, did3)
    ours = copy.deepcopy(SIMPLE)
    ours[2]["text"] = "ours-modified-b3"
    _upd(rr, b3, ours, rev=1)
    theirs = copy.deepcopy(SIMPLE)
    theirs = [x for x in theirs if x["id"] != "b3"]  # theirs 删除 b3，ours 修改 b3 → delete_modify
    _doc_upd(rr, did3, blocks=theirs, rev=1)
    pv3 = cb.merge_preview(rr, b3)
    assert [c["path"] for c in pv3["conflicts"]] == ["blocks/b3"] and pv3["conflicts"][0]["kind"] == "delete_modify"
    ap3 = cb.merge_apply(rr, b3, preview=pv3, choices={"blocks/b3": "keep_ours"}, confirm=True, by="dave", reason="keep", at=T4)
    assert [x["id"] for x in ap3["merged_doc"]["blocks"]] == ["b1", "b2", "b3"]
    assert ap3["merged_doc"]["blocks"][2]["text"] == "ours-modified-b3"
    # 另一副本：accept_theirs → b3 保持删除；ours 独有的 b2? 这里只改 b3
    rr2 = tmp_path / "dm2"
    did4, _ = _new_doc(rr2, "DM Base 2")
    b4 = _new_branch(rr2, did4)
    _upd(rr2, b4, ours, rev=1)
    _doc_upd(rr2, did4, blocks=theirs, rev=1)
    ap4 = cb.merge_apply(rr2, b4, choices={"blocks/b3": "accept_theirs"}, confirm=True, by="dave", reason="drop", at=T4)
    assert [x["id"] for x in ap4["merged_doc"]["blocks"]] == ["b1", "b2"]
    assert cb.verify(rr)["verified"] is True and cb.verify(rr2)["verified"] is True


# --------------------------------------------------------------------------- Q11

def test_q11_undo_restores_exact_bytes_receipt_history_kept_repeat_stale_rejected(tmp_path):
    root = _copy_fixture(tmp_path)
    pre_bytes = (root / "content-docs" / (DID + ".json")).read_bytes()
    assert sha256_hex(pre_bytes) == EXPECTED["restored_file_sha256"]
    pre_doc = _read(root / "content-docs" / (DID + ".json"))
    v1_bytes = (root / "content-docs" / "versions" / DID / "v1.json").read_bytes()
    v2_bytes = (root / "content-docs" / "versions" / DID / "v2.json").read_bytes()
    ap = _apply_fixture(root)
    mid = ap["merge_id"]
    merged_bytes = (root / "content-docs" / (DID + ".json")).read_bytes()
    assert merged_bytes == canonical_bytes(ap["merged_doc"]) and merged_bytes != pre_bytes
    receipt_bytes = (root / "content-merges" / (mid + ".json")).read_bytes()
    branch_bytes = (root / "content-branches" / (BID + ".json")).read_bytes()
    snap = _state(root)
    _app_err(lambda: cb.merge_undo(root, mid, confirm=False, by="dave", at=T5), "NF-CBM-004")
    assert _state(root) == snap
    _app_err(lambda: cb.merge_undo(root, "mrg_0000000000000000", confirm=True, by="dave", at=T5), "NF-CBM-002")
    _app_err(lambda: cb.merge_undo(root, "bad-id", confirm=True, by="dave", at=T5), "NF-CBM-001")
    _app_err(lambda: cb.merge_undo(root, mid, confirm=True, by="dave", at=T5, expect_receipt_digest="0" * 64), "NF-CBM-003")
    assert _state(root) == snap
    un = cb.merge_undo(root, mid, confirm=True, by="dave", at=T5, reason="撤销合并", expect_receipt_digest=ap["receipt_digest"])
    _schema("nf-content-merge-undo-result.schema.json", un)
    _schema("nf-content-merge-undo.schema.json", un["undo"])
    assert un["restored"] is True and un["written"] is True and un["already"] is False
    assert (root / "content-docs" / (DID + ".json")).read_bytes() == pre_bytes
    assert _sha(root / "content-docs" / (DID + ".json")) == EXPECTED["restored_file_sha256"]
    assert un["doc"] == pre_doc and un["doc"]["revision"] == 2
    assert un["restored_doc_digest"] == pre_doc["doc_digest"] == EXPECTED["restored_doc_digest"]
    assert un["restored_file_sha256"] == EXPECTED["restored_file_sha256"]
    assert (root / "content-docs" / "versions" / DID / "v1.json").read_bytes() == v1_bytes
    assert (root / "content-docs" / "versions" / DID / "v2.json").read_bytes() == v2_bytes
    assert not (root / "content-docs" / "versions" / DID / "v3.json").exists()
    arch = root / "content-docs" / "versions" / DID / "undone" / (mid + ".json")
    assert arch.is_file() and arch.read_bytes() == canonical_bytes(ap["merged_doc"])
    assert un["archived_version"] == "content-docs/versions/" + DID + "/undone/" + mid + ".json"
    undo_path = root / "content-merge-undos" / (mid + ".json")
    assert undo_path.is_file() and undo_path.read_bytes() == canonical_bytes(un["undo"])
    assert un["undo"]["undo_digest"] == un["undo_digest"] == cb.undo_digest_of(un["undo"])
    assert un["undo"]["by"] == "dave" and un["undo"]["at"] == T5 and un["undo"]["reason"] == "撤销合并"
    assert un["undo"]["restored_revision"] == 2 and un["undo"]["undone_revision"] == 3
    assert un["undo"]["undone_doc_digest"] == ap["merged_doc"]["doc_digest"]
    # receipt / 支线 merged 审计标记 / 合并前 history 保留可追
    assert (root / "content-merges" / (mid + ".json")).read_bytes() == receipt_bytes
    assert (root / "content-branches" / (BID + ".json")).read_bytes() == branch_bytes
    assert _read(root / "content-docs" / (DID + ".json"))["history"] == pre_doc["history"]
    sm = cb.show_merge(root, mid)
    _schema("nf-content-merge-show.schema.json", sm)
    assert sm["status"] == "undone" and sm["current"]["exact"] is True and sm["current"]["revision"] == 2
    assert sm["receipt"]["merged_doc"] == ap["merged_doc"] and sm["undo"] == un["undo"]
    ls = cb.list_all(root)
    _schema("nf-content-branch-list.schema.json", ls)
    assert ls["invalid"] == [] and ls["counts"] == {"docs": 1, "branches": 1, "merges": 1, "undos": 1, "invalid": 0}
    assert ls["merges"][0]["status"] == "undone" and ls["undos"][0]["undo_digest"] == un["undo_digest"]
    v = cb.verify(root)
    _schema("nf-content-branch-verify.schema.json", v)
    assert v["verified"] is True and v["counts"] == EXPECTED["after_undo_verify_counts"] == {
        "docs": 1, "versions": 2, "branches": 1, "merges": 1, "undos": 1}
    # 重复 undo → 003 零写
    snap2 = _state(root)
    e = _app_err(lambda: cb.merge_undo(root, mid, confirm=True, by="dave", at=T5), "NF-CBM-003")
    assert e.result.get("already_undone") is True and e.result.get("written") is False
    assert _state(root) == snap2
    _app_err(lambda: cb.merge_apply(root, BID, choices={}, confirm=True, by="dave", reason="x", at=T5), "NF-CBM-003")
    _app_err(lambda: cb.update_branch(root, BID, {"title": "x"}, confirm=True, by="bob", at=T5), "NF-CBM-003")
    assert _state(root) == snap2
    # stale undo：合并后主线又编辑 → 003 零写
    rs = _copy_fixture(tmp_path, "stale")
    aps = _apply_fixture(rs)
    mids = aps["merge_id"]
    _doc_upd(rs, DID, title="合并后新标题", rev=3, at="2026-12-19T04:40:00Z", reason="later edit")
    after_edit = _state(rs)
    es = _app_err(lambda: cb.merge_undo(rs, mids, confirm=True, by="dave", at=T5, reason="late undo"), "NF-CBM-003")
    assert es.result["stale"] is True and es.result["written"] is False
    assert _state(rs) == after_edit
    assert _read(rs / "content-docs" / (DID + ".json"))["revision"] == 4
    sms = cb.show_merge(rs, mids)
    assert sms["status"] == "applied" and sms["current"]["exact"] is False and sms["current"]["descends_from_result"] is True
    assert cb.verify(rs)["verified"] is True  # 合并后的合法编辑不算篡改，receipt 仍为史


# --------------------------------------------------------------------------- Q12

def test_q12_tamper_stale_matrix_and_verify_scopes(tmp_path):
    r = _copy_fixture(tmp_path, "t_doc")
    p = r / "content-docs" / (DID + ".json")
    obj = _read(p)
    obj["blocks"][1]["text"] = "tampered"
    _canonical_write(p, obj)
    _app_err(lambda: cb.show_doc(r, DID), "NF-CBM-005")
    _app_err(lambda: cb.merge_preview(r, BID), "NF-CBM-005")
    _app_err(lambda: cb.verify(r), "NF-CBM-005")
    r = _copy_fixture(tmp_path, "t_fmt")
    _write_json(r / "content-docs" / (DID + ".json"), _read(r / "content-docs" / (DID + ".json")))
    _app_err(lambda: cb.verify(r), "NF-CBM-005")
    _app_err(lambda: cb.merge_preview(r, BID), "NF-CBM-005")
    r = _copy_fixture(tmp_path, "t_ver")
    vp = r / "content-docs" / "versions" / DID / "v1.json"
    vobj = _read(vp)
    vobj["blocks"][0]["text"] = "v1 tampered"
    _canonical_write(vp, vobj)
    _app_err(lambda: cb.verify(r), "NF-CBM-005")
    _app_err(lambda: cb.show_doc(r, DID), "NF-CBM-005")
    _app_err(lambda: cb.merge_preview(r, BID), "NF-CBM-005")
    r = _copy_fixture(tmp_path, "t_missing")
    (r / "content-docs" / "versions" / DID / "v2.json").unlink()
    _app_err(lambda: cb.verify(r), "NF-CBM-005")
    _app_err(lambda: cb.show_doc(r, DID), "NF-CBM-005")
    r = _copy_fixture(tmp_path, "t_extra")
    shutil.copyfile(r / "content-docs" / "versions" / DID / "v2.json", r / "content-docs" / "versions" / DID / "v99.json")
    _app_err(lambda: cb.verify(r), "NF-CBM-005")
    r = _copy_fixture(tmp_path, "t_branch")
    bp = r / "content-branches" / (BID + ".json")
    bobj = _read(bp)
    bobj["working"]["blocks"][1]["text"] = "branch tampered"
    _canonical_write(bp, bobj)
    _app_err(lambda: cb.show_branch(r, BID), "NF-CBM-005")
    _app_err(lambda: cb.merge_preview(r, BID), "NF-CBM-005")
    before = _state(r)
    _app_err(lambda: cb.merge_apply(r, BID, choices=CHOICES, confirm=True, by="dave", reason="x", at=T4), "NF-CBM-005")
    assert _state(r) == before
    _app_err(lambda: cb.verify(r), "NF-CBM-005")
    r = _copy_fixture(tmp_path, "t_preview")
    pv = _read(FX_PREVIEW)
    before = _state(r)
    bad = copy.deepcopy(pv)
    bad["conflicts"][1]["ours"] = "tampered"
    _app_err(lambda: cb.merge_apply(r, BID, preview=bad, choices=CHOICES, confirm=True, by="dave", reason="x", at=T4), "NF-CBM-005")
    bad2 = copy.deepcopy(pv)
    bad2["preview_digest"] = "0" * 64
    _app_err(lambda: cb.merge_apply(r, BID, preview=bad2, choices=CHOICES, confirm=True, by="dave", reason="x", at=T4), "NF-CBM-005")
    bad3 = copy.deepcopy(pv)
    bad3["auto_merges"] = bad3["auto_merges"][:-1]
    _app_err(lambda: cb.merge_apply(r, BID, preview=bad3, choices=CHOICES, confirm=True, by="dave", reason="x", at=T4), "NF-CBM-005")
    assert _state(r) == before
    r = _copy_fixture(tmp_path, "t_receipt")
    ap = _apply_fixture(r)
    mid = ap["merge_id"]
    rp = r / "content-merges" / (mid + ".json")
    rec = _read(rp)
    rec["choices"]["blocks/b2/text"] = "keep_ours"
    _canonical_write(rp, rec)
    _app_err(lambda: cb.show_merge(r, mid), "NF-CBM-005")
    _app_err(lambda: cb.verify(r), "NF-CBM-005")
    before = _state(r)
    _app_err(lambda: cb.merge_undo(r, mid, confirm=True, by="dave", at=T5), "NF-CBM-005")
    assert _state(r) == before
    r = _copy_fixture(tmp_path, "t_receipt2")
    ap = _apply_fixture(r)
    mid = ap["merge_id"]
    rp = r / "content-merges" / (mid + ".json")
    rec = _read(rp)
    rec["merged_doc"]["blocks"][3]["text"] = "evil merged"
    rec["merged_doc"]["doc_digest"] = cb.doc_digest_of(rec["merged_doc"])
    rec["result_doc_digest"] = rec["merged_doc"]["doc_digest"]
    rec["receipt_digest"] = cb.receipt_digest_of(rec)
    _canonical_write(rp, rec)
    _app_err(lambda: cb.verify(r), "NF-CBM-005")
    _app_err(lambda: cb.show_merge(r, mid), "NF-CBM-005")
    r = _copy_fixture(tmp_path, "t_undo")
    ap = _apply_fixture(r)
    mid = ap["merge_id"]
    cb.merge_undo(r, mid, confirm=True, by="dave", at=T5, reason="ok")
    up = r / "content-merge-undos" / (mid + ".json")
    uobj = _read(up)
    uobj["reason"] = "evil"
    _canonical_write(up, uobj)
    _app_err(lambda: cb.verify(r), "NF-CBM-005")
    _app_err(lambda: cb.show_merge(r, mid), "NF-CBM-005")
    r = _copy_fixture(tmp_path, "t_arch")
    ap = _apply_fixture(r)
    mid = ap["merge_id"]
    cb.merge_undo(r, mid, confirm=True, by="dave", at=T5, reason="ok")
    arch = r / "content-docs" / "versions" / DID / "undone" / (mid + ".json")
    aobj = _read(arch)
    aobj["blocks"][0]["text"] = "archived tampered"
    _canonical_write(arch, aobj)
    _app_err(lambda: cb.verify(r), "NF-CBM-005")
    arch.unlink()
    _app_err(lambda: cb.verify(r), "NF-CBM-005")
    r = _copy_fixture(tmp_path, "scopes")
    ap = _apply_fixture(r)
    mid = ap["merge_id"]
    for target, kind, ident in ((DID, "doc", DID), (BID, "branch", BID), (mid, "merge", mid),
                                ("feature", "branch", BID), (TITLE, "doc", DID)):
        res = cb.verify(r, target)
        _schema("nf-content-branch-verify.schema.json", res)
        assert res["verified"] is True and res["scope"] == {"kind": kind, "id": ident} and res["target"] == target
        assert res["counts"] == {"docs": 1, "versions": 3, "branches": 1, "merges": 1, "undos": 0}
    _app_err(lambda: cb.verify(r, "doc_0000000000000000"), "NF-CBM-002")
    _app_err(lambda: cb.verify(r, "mrg_0000000000000000"), "NF-CBM-002")
    _app_err(lambda: cb.verify(r, "no such target"), "NF-CBM-002")
    before = _state(r)
    cb.verify(r)
    cb.list_all(r)
    assert _state(r) == before


# --------------------------------------------------------------------------- Q13

def test_q13_cli_human_json_root_stdin_error_envelopes(tmp_path):
    root = _copy_fixture(tmp_path)
    r = _cli(root, "doc-show", DID, human=True)
    assert r.returncode == 0 and "内容文档" in r.stdout and DID in r.stdout and "revision 2" in r.stdout
    r = _cli(root, "merge-preview", BID, human=True)
    assert r.returncode == 0 and "CONFLICT blocks/b2/text" in r.stdout and "blocks/b1/attrs/level" in r.stdout
    assert "auto blocks/b3/text" in r.stdout and "preview_digest=" in r.stdout and "ours r2" in r.stdout
    pv = _ok(_cli(root, "merge-preview", BID), "nf-content-merge-preview.schema.json")
    assert pv == _read(FX_PREVIEW)
    ls = _ok(_cli(root, "list"), "nf-content-branch-list.schema.json")
    assert ls["counts"]["docs"] == 1 and ls["counts"]["merges"] == 0
    v = _ok(_cli(root, "verify"), "nf-content-branch-verify.schema.json")
    assert v["verified"] is True
    preview_file = _write_json(tmp_path / "preview.json", pv)
    choices_file = _write_json(tmp_path / "choices.json", CHOICES)
    ap = _ok(_cli(root, "merge-apply", BID, "--preview", str(preview_file), "--choices", str(choices_file),
                  "--confirm", "--by", "dave", "--reason", "合入 feature 支线", "--at", T4), "nf-content-merge-apply.schema.json")
    assert ap["merge_id"] == EXPECTED["merge_id"] and ap["merged_doc"]["blocks"] == EXPECTED["merged_blocks"]
    r = _cli(root, "merge-show", ap["merge_id"], human=True)
    assert r.returncode == 0 and "状态 applied" in r.stdout and "exact=true" in r.stdout and ap["merge_id"] in r.stdout
    r = _cli(root, "show", BID, human=True)
    assert r.returncode == 0 and "status=merged" in r.stdout and ap["merge_id"] in r.stdout
    r = _cli(root, "undo", ap["merge_id"], "--confirm", "--by", "dave", "--at", T5, "--reason", "回滚", human=True)
    assert r.returncode == 0 and "精确恢复" in r.stdout and "restored_file_sha256=" in r.stdout
    v2 = _ok(_cli(root, "verify"), "nf-content-branch-verify.schema.json")
    assert v2["counts"] == {"docs": 1, "versions": 2, "branches": 1, "merges": 1, "undos": 1}
    r = _cli(root, "merge-show", ap["merge_id"], human=True)
    assert r.returncode == 0 and "状态 undone" in r.stdout
    assert _ok(run_cli("--json", "content-branch", "verify", "--root", str(root)), "nf-content-branch-verify.schema.json")["verified"] is True
    assert _ok(run_cli("content-branch", "verify", "--root", str(root), "--json"), "nf-content-branch-verify.schema.json")["verified"] is True
    assert _ok(run_cli("content-branch", "list", "--json", "--root", str(root)), "nf-content-branch-list.schema.json")["counts"]["merges"] == 1
    r2 = _copy_fixture(tmp_path, "cli_err")
    before = _state(r2)
    e = _err(_cli(r2, "merge-apply", BID, "--choices", json.dumps(CHOICES), "--by", "dave", "--reason", "x", "--at", T4), "NF-CBM-004")
    assert e["exit"] == 1 and e["error"]["fix"]
    e = _err(_cli(r2, "merge-apply", BID, "--choices", json.dumps(CHOICES), "--confirm", "--reason", "x", "--at", T4), "NF-CBM-004")
    e = _err(_cli(r2, "merge-apply", BID, "--choices", json.dumps(CHOICES), "--confirm", "--by", "dave", "--at", T4), "NF-CBM-004")
    e = _err(_cli(r2, "merge-apply", BID, "--choices", '{"blocks/b2/text":"keep_ours"}', "--confirm", "--by", "dave", "--reason", "x", "--at", T4), "NF-CBM-004")
    assert e["exit"] == 1
    bad_prev = copy.deepcopy(pv)
    bad_prev["conflicts"][0]["ours"] = "2-evil"
    bad_prev_file = _write_json(tmp_path / "bad_preview.json", bad_prev)
    e = _err(_cli(r2, "merge-apply", BID, "--preview", str(bad_prev_file), "--choices", json.dumps(CHOICES), "--confirm", "--by", "dave", "--reason", "x", "--at", T4), "NF-CBM-005")
    assert e["exit"] == 3
    assert _state(r2) == before
    r3 = tmp_path / "cli_stdin"
    doc_res = _ok(_cli(r3, "doc-create", "--file", "-", "--by", "alice", "--at", T0, stdin=json.dumps({"title": "Stdin Doc", "blocks": SIMPLE}).encode()),
                  "nf-content-doc-create.schema.json")
    assert doc_res["doc"]["id"] == cb.doc_id_for("Stdin Doc", SIMPLE)
    r3fixture = _copy_fixture(tmp_path, "cli_stdin_fx")
    ap3 = _ok(_cli(r3fixture, "merge-apply", BID, "--choices", "-", "--confirm", "--by", "dave", "--reason", "stdin choices", "--at", T4,
                   stdin=json.dumps(CHOICES).encode()), "nf-content-merge-apply.schema.json")
    assert ap3["merge_id"] == EXPECTED["merge_id"]
    empty = tmp_path / "never_created"
    le = _ok(_cli(empty, "list"), "nf-content-branch-list.schema.json")
    assert le["counts"] == {"docs": 0, "branches": 0, "merges": 0, "undos": 0, "invalid": 0}
    assert not empty.exists()


# --------------------------------------------------------------------------- Q14

def test_q14_determinism_performance_regression_and_full_cli_story(tmp_path):
    # 确定性：两副本 apply 后整树字节相同；undo 后整树与返回值也相同
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    ra = _copy_fixture(tmp_path, "det_a")
    rb = _copy_fixture(tmp_path, "det_b")
    aa = _apply_fixture(ra)
    ab = _apply_fixture(rb)
    assert aa == ab and _state(ra) == _state(rb)
    ua = cb.merge_undo(ra, EXPECTED["merge_id"], confirm=True, by="dave", at=T5, reason="撤销演示")
    ub = cb.merge_undo(rb, EXPECTED["merge_id"], confirm=True, by="dave", at=T5, reason="撤销演示")
    assert ua == ub and _state(ra) == _state(rb)
    assert ua["restored_file_sha256"] == EXPECTED["restored_file_sha256"]
    # 性能：5 轮完整流程（create→branch→双方编辑→preview×2→apply→undo→verify）在宽松阈值内
    perf = tmp_path / "perf"
    t0 = time.perf_counter()
    for i in range(5):
        did, _ = _new_doc(perf, "Perf %d" % i)
        b = _new_branch(perf, did, "perf")
        ours = copy.deepcopy(SIMPLE)
        ours[1]["text"] = "ours-%d" % i
        _upd(perf, b, ours, rev=1)
        theirs = copy.deepcopy(SIMPLE)
        theirs[2]["text"] = "theirs-%d" % i
        _doc_upd(perf, did, blocks=theirs, rev=1)
        p1 = cb.merge_preview(perf, b)
        p2 = cb.merge_preview(perf, b)
        assert p1 == p2 and p1["conflicts"] == [] and len(p1["auto_merges"]) == 2
        ap = cb.merge_apply(perf, b, preview=p1, choices={}, confirm=True, by="dave", reason="round %d" % i, at=T4)
        cb.merge_undo(perf, ap["merge_id"], confirm=True, by="dave", at=T5, reason="rollback")
        assert cb.verify(perf)["verified"] is True
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_25_e2e.elapsed.max", budget_ms=60000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    ls = cb.list_all(perf)
    _schema("nf-content-branch-list.schema.json", ls)
    assert ls["invalid"] == [] and ls["counts"] == {"docs": 5, "branches": 5, "merges": 5, "undos": 5, "invalid": 0}
    # 既有面回归：顶层 schema 计数、shared-block fixture verify --current、既有 help
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    shared_root = REPO / "app" / "fixtures" / "shared-block" / "root"
    res = run_cli("--json", "shared-block", "--root", str(shared_root), "list")
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0 and env["result"]["schema"] == "nf-shared-block-list/1", env
    for args in (("shared-block", "--help"), ("order-merge", "--help"), ("param-snippet", "--help")):
        rr = run_cli(*args)
        assert rr.returncode == 0 and "Traceback" not in rr.stderr
    # 完整 CLI 故事（全新 root，结果与夹具期望一致）
    story = tmp_path / "story"
    in0 = _write_json(tmp_path / "story_doc.json", EXAMPLES["doc"])
    dres = _ok(_cli(story, "doc-create", "--file", str(in0), "--by", "alice", "--at", T0), "nf-content-doc-create.schema.json")
    sdid = dres["doc"]["id"]
    assert sdid == DID
    _ok(_cli(story, "create", "--doc", sdid, "--name", "feature", "--by", "bob", "--at", T1), "nf-content-branch-create.schema.json")
    sbid = _ok(_cli(story, "show", "feature"), "nf-content-branch-show.schema.json")["branch"]["id"]
    assert sbid == BID
    bp = _write_json(tmp_path / "story_branch_patch.json", EXAMPLES["branch_patch"])
    _ok(_cli(story, "update", sbid, "--file", str(bp), "--revision", "1", "--confirm", "--by", "bob", "--at", T2, "--reason", "支线修订"), "nf-content-branch-update.schema.json")
    mp = _write_json(tmp_path / "story_main_patch.json", EXAMPLES["main_patch"])
    _ok(_cli(story, "doc-update", sdid, "--file", str(mp), "--revision", "1", "--confirm", "--by", "carol", "--at", T3, "--reason", "主线修订"), "nf-content-doc-update.schema.json")
    pre_bytes = (story / "content-docs" / (sdid + ".json")).read_bytes()
    spv = _ok(_cli(story, "merge-preview", sbid), "nf-content-merge-preview.schema.json")
    assert spv["preview_digest"] == EXPECTED["preview_digest"]
    spvf = _write_json(tmp_path / "story_preview.json", spv)
    schf = _write_json(tmp_path / "story_choices.json", CHOICES)
    sap = _ok(_cli(story, "merge-apply", sbid, "--preview", str(spvf), "--choices", str(schf), "--confirm", "--by", "dave", "--reason", "合入 feature 支线", "--at", T4), "nf-content-merge-apply.schema.json")
    assert sap["merged_doc"]["blocks"] == EXPECTED["merged_blocks"] and sap["merge_id"] == EXPECTED["merge_id"]
    sv = _ok(_cli(story, "verify", sbid), "nf-content-branch-verify.schema.json")
    assert sv["counts"] == {"docs": 1, "versions": 3, "branches": 1, "merges": 1, "undos": 0}
    sh = _ok(_cli(story, "merge-show", sap["merge_id"]), "nf-content-merge-show.schema.json")
    assert sh["status"] == "applied"
    sun = _ok(_cli(story, "undo", sap["merge_id"], "--confirm", "--by", "dave", "--at", T5, "--reason", "撤销演示"), "nf-content-merge-undo-result.schema.json")
    assert (story / "content-docs" / (sdid + ".json")).read_bytes() == pre_bytes
    assert sun["restored_file_sha256"] == EXPECTED["restored_file_sha256"]
    sv2 = _ok(_cli(story, "verify", sdid), "nf-content-branch-verify.schema.json")
    assert sv2["counts"] == EXPECTED["after_undo_verify_counts"]
    sl = _ok(_cli(story, "list"), "nf-content-branch-list.schema.json")
    assert sl["merges"][0]["status"] == "undone" and sl["undos"][0]["undo_digest"] == EXPECTED["undo_digest"]
    sdoc = _ok(_cli(story, "doc-show", sdid), "nf-content-doc-show.schema.json")
    assert sdoc["doc"]["revision"] == 2 and [v["revision"] for v in sdoc["versions"]] == [1, 2]
    perf_gate.enforce(perf_results)
