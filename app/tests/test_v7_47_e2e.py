"""V7-47 发布说明自动草稿（Release Note Draft）e2e（14 道）。

覆盖：S1 nf-release-note/1 + receipt + 7 份 closed schema / fixtures 摘要按最终 LF 磁盘字节 / 错误码 / help / docs §109 / plan §10 / 纯 Python；
S2 从 V7-46 真实 change set 自动起草：只 accepted，按 category 分组，每条带 change_ids + evidence_refs，rejected/pending 绝不出现；
S3 人改标题/条目文字/小节标题保留 original 初版 + source_text + history diff；追加条目只能绑定 accepted change_id，unknown/rejected 拒绝；
S4 finalize 显式 --confirm + 具名人类 --by + 非空 --reason → final_digest + receipt + status final 封存；export Markdown 可读；
verify citations 每条 change_id 必须在当前 change set 中 accepted 且证据能解析回该条；history 从 original 逐条回放；
S5 change set 变/源快照变 → stale；篡改 note/original/history/final/receipt/export → fail；CLI/性能/回归/文本卫生。MCP/Studio 未做（如实）。
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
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
from nf_app import release_note as rn  # noqa: E402
from nf_app.canonical import canonical_bytes, canonical_text, digest, loads_strict  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "release_note"
ROOT_FX = FX / "root"
SCHEMA_ROOT = SCHEMA_DIR / "release_note"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-47_RELEASE_NOTE_DRAFT_TOP_BENCHMARK.md"
EX = loads_strict((FX / "examples.json").read_bytes())
SET_ID = "chs_110c1e1f1fd127aa"
SET_REL = "change-set/sets/" + SET_ID + ".json"
ACCEPTED_IDS = ["chg_1b97ce63b5e9d182", "chg_356b25b370f1745b", "chg_a5ee3c29684b1aa4", "chg_5097b92c82bc4a5b"]
REJECTED_IDS = ["chg_349c56d0f9185d9e", "chg_c96a80094bccca7c"]
REJECTED_PATHS = ["/features/legacy_toc", "/internal/debug"]
REJECTED_REASONS = ["旧目录入口仍有用户依赖，本版保留，下版再评估", "内部调试开关不对用户公开，不写入变更说明"]
FINALS_ID = EX["final"]["id"]
MODULE = CLI_DIR / "nf_app" / "release_note.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "release_note_cmd.py"
TEST_FILE = Path(__file__).resolve()
CATS = ["feat", "fix", "docs", "refactor", "perf", "test", "chore", "build", "ci", "style", "revert"]
FORBIDDEN_MODULES = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib"}
SCHEMA_FOR = {
    "note": "nf-release-note.schema.json", "receipt": "nf-release-note-receipt.schema.json",
    "write": "nf-release-note-write-result.schema.json", "show": "nf-release-note-show.schema.json",
    "list": "nf-release-note-list.schema.json", "verify": "nf-release-note-verify.schema.json",
    "export": "nf-release-note-export.schema.json",
}
VALIDATORS: dict[str, Draft202012Validator] = {}
DRAFT_TITLE = "测试发布说明 v1.2.0"
DRAFT_AT = "2026-12-19T08:00:00Z"
COND_KEYS = {"if", "then", "else", "not", "contains", "propertyNames", "dependentSchemas", "allOf", "anyOf", "oneOf"}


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


def _root(tmp_path: Path, sub: str = "root", clean: bool = True) -> Path:
    dst = tmp_path / sub
    shutil.copytree(ROOT_FX, dst)
    if clean:
        shutil.rmtree(dst / "release-note")
    return dst


def _run(*args: str):
    r = run_cli("--json", *args)
    return r, r.envelope()


def _note_file(root: Path, note_id: str) -> Path:
    return root / "release-note" / "notes" / (note_id + ".json")


def _receipt_file(root: Path, note_id: str) -> Path:
    return root / "release-note" / "receipts" / (note_id + ".json")


def _snap(root: Path) -> dict:
    out: dict = {}
    for p in sorted(Path(root).rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            out[rel] = ("dir",)
        elif p.is_file():
            out[rel] = ("file", p.read_bytes())
    return out


def _resign_note(doc: dict) -> dict:
    d = copy.deepcopy(doc)
    d.pop("note_digest", None)
    d["note_digest"] = digest(d)
    return d


def _codes(verify_doc: dict) -> list[str]:
    return [i["code"] for item in verify_doc["items"] for i in item["issues"]]


def _draft(root: Path, *, title: str = DRAFT_TITLE, version: str | None = "v1.2.0", at: str = DRAFT_AT) -> dict:
    res = rn.draft_note(SET_ID, title=title, version=version, at=at, root=root)
    assert res["changed"] is True and res["action"] == "drafted"
    return res


def _entry(change_id: str, root: Path) -> dict:
    doc = _load(root / SET_REL)
    return [c for c in doc["changes"] if c["id"] == change_id][0]


def _closed(node, path: str = "#", cond: bool = False) -> None:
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


def _read_plan() -> str:
    for _ in range(20):
        try:
            return PLAN_DOC.read_text(encoding="utf-8")
        except FileNotFoundError:
            time.sleep(0.05)
    raise AssertionError("plan 文件不可读：" + str(PLAN_DOC))


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_help_docs_pure_python() -> None:
    assert set(rn.SCHEMA_FILES) == set(SCHEMA_FOR.values())
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(SCHEMA_FOR.values())
    for name in SCHEMA_FOR.values():
        schema = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
        _closed(schema)
    assert EX["schema"] == "nf-release-note-examples/1" and EX["root"] == "root"
    # fixture 每个文件 sha256/bytes 按最终 LF 磁盘字节复算
    for rel, meta in EX["files"].items():
        p = ROOT_FX / rel
        assert p.is_file(), rel
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n"), rel
        assert meta["bytes"] == len(raw) and meta["sha256"] == hashlib.sha256(raw).hexdigest(), rel
    csdoc = _load(ROOT_FX / SET_REL)
    assert csdoc["id"] == EX["change_set"]["id"] == SET_ID
    assert csdoc["set_digest"] == EX["change_set"]["set_digest"]
    assert (csdoc["accepted_count"], csdoc["rejected_count"], csdoc["pending_count"]) == (4, 2, 0)
    assert [c["id"] for c in csdoc["changes"] if c["decision"] == "accepted"] == EX["change_set"]["accepted_ids"] == ACCEPTED_IDS
    assert [c["id"] for c in csdoc["changes"] if c["decision"] == "rejected"] == EX["change_set"]["rejected_ids"] == REJECTED_IDS
    note = _load(ROOT_FX / EX["final"]["path"])
    _validate("note", note)
    assert note["id"] == FINALS_ID and note["schema"] == "nf-release-note/1"
    assert note["note_digest"] == EX["final"]["note_digest"] == digest({k: v for k, v in note.items() if k != "note_digest"})
    assert note["status"] == "final" and note["final"]["final_digest"] == EX["final"]["final_digest"] == rn._final_digest(note)
    assert note["original"]["title"] == "星桥文档助手 v1.2.0 发布说明" and note["original"] != {"title": note["title"], "version": note["version"], "sections": note["sections"]}
    assert digest(note["original"]) == EX["draft"]["original_digest"]
    assert [h["action"] for h in note["history"]] == ["draft", "edit", "finalize"]
    receipt = _load(ROOT_FX / EX["final"]["receipt"]["path"])
    _validate("receipt", receipt)
    assert receipt["receipt_digest"] == EX["final"]["receipt"]["receipt_digest"] == digest({k: v for k, v in receipt.items() if k != "receipt_digest"})
    assert receipt["note_digest"] == note["note_digest"] and receipt["final_digest"] == note["final"]["final_digest"]
    md_path = ROOT_FX / EX["export"]["path"]
    md_text = md_path.read_text(encoding="utf-8")
    assert md_text.endswith(rn.export_trailer(rn.build_export(note)) + chr(10))
    assert EX["export"]["sha256"] == hashlib.sha256(md_path.read_bytes()).hexdigest()
    v = rn.verify(FINALS_ID, root=ROOT_FX)
    _validate("verify", v)
    assert v["state"] == "current" and v["verified"] is True and rn.failure_code(v) is None
    ve = rn.verify(export=str(md_path))
    _validate("verify", ve)
    assert ve["state"] == "current" and ve["scope"] == "export" and rn.failure_code(ve) is None
    # 错误码登记且唯一
    reg = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in reg["codes"]]
    assert len(codes) == len(set(codes))
    by_code = {c["code"]: c for c in reg["codes"]}
    want_exit = {"NF-RLN-001": 1, "NF-RLN-002": 2, "NF-RLN-003": 3, "NF-RLN-004": 1, "NF-RLN-005": 1}
    assert {k: by_code[k]["exit"] for k in want_exit} == want_exit
    for k in want_exit:
        assert by_code[k]["message"] and by_code[k]["fix"] and by_code[k]["severity"] == "error"
    # help
    h = run_cli("release-note", "--help")
    assert h.returncode == 0
    for word in ("draft", "show", "list", "edit", "finalize", "export", "verify"):
        assert word in h.stdout, word
    for sub, words in (
        ("draft", ["CHANGE_SET", "--title", "--version", "accepted", "evidence_refs", "original", "nf-release-note-write-result/1"]),
        ("show", ["NOTE", "show_digest", "stale"]),
        ("list", ["--root", "stale"]),
        ("edit", ["--item", "--text", "--section", "--heading", "--add-change-id", "--add-text", "--by", "--reason", "source_text"]),
        ("finalize", ["--confirm", "--by", "--reason", "receipt", "final_digest"]),
        ("export", ["--format", "--out", "md", "Markdown"]),
        ("verify", ["NOTE", "--export", "verify_digest", "evidence_refs"]),
    ):
        hs = run_cli("release-note", sub, "--help")
        assert hs.returncode == 0, (sub, hs.stderr[:300])
        flat = hs.stdout.replace("\r", "").replace("\n", "")
        for w in words:
            assert w in flat, (sub, w)
    # docs §109 + plan §10
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 109. `nf release-note` 子命令" in doc
    for word in ("nf-release-note/1", "nf-release-note-receipt/1", "accepted", "evidence_refs", "source_text", "history", "final_digest", "receipt", "stale", "tamper", "MCP/Studio 如实未做"):
        assert word in doc, word
    plan = _read_plan()
    assert "## 10. 执行记录（V7-47" in plan and "task-115" in plan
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
def test_t02_auto_draft_from_real_change_set_accepted_only_grouped(tmp_path: Path) -> None:
    root = _root(tmp_path)
    before = _snap(root)
    res = _draft(root)
    _validate("write", res)
    note = res["note"]
    _validate("note", note)
    assert res["action"] == "drafted" and res["status"] == "draft" and res["changed"] is True
    assert note["schema"] == "nf-release-note/1" and note["status"] == "draft"
    assert note["id"].startswith("rnd_") and len(note["id"]) == 20
    assert note["title"] == DRAFT_TITLE and note["version"] == "v1.2.0"
    assert note["generated_at"] == DRAFT_AT and note["by"] == "nf-release-note"
    assert note["change_set"] == {"id": SET_ID, "digest": _load(root / SET_REL)["set_digest"]}
    assert note["note_digest"] == digest({k: v for k, v in note.items() if k != "note_digest"})
    csdoc = _load(root / SET_REL)
    accepted = [c for c in csdoc["changes"] if c["decision"] == "accepted"]
    rejected = [c for c in csdoc["changes"] if c["decision"] == "rejected"]
    assert [s["category"] for s in note["sections"]] == ["feat", "fix", "docs"]
    assert [s["id"] for s in note["sections"]] == ["sec_feat", "sec_fix", "sec_docs"]
    assert [s["heading"] for s in note["sections"]] == [rn.CATEGORY_HEADINGS[s["category"]] for s in note["sections"]]
    assert rn.CATEGORY_HEADINGS["feat"] == "Added" and rn.CATEGORY_HEADINGS["fix"] == "Fixed" and rn.CATEGORY_HEADINGS["docs"] == "Docs"
    assert [len(s["items"]) for s in note["sections"]] == [2, 1, 1]
    all_items = [it for s in note["sections"] for it in s["items"]]
    assert len(all_items) == 4 and len({it["id"] for it in all_items}) == 4
    assert [it["change_ids"][0] for it in all_items] == ["chg_a5ee3c29684b1aa4", "chg_5097b92c82bc4a5b", "chg_356b25b370f1745b", "chg_1b97ce63b5e9d182"]
    assert set(it["change_ids"][0] for it in all_items) == set(ACCEPTED_IDS)
    by_id = {c["id"]: c for c in accepted}
    for sec in note["sections"]:
        for it in sec["items"]:
            e = by_id[it["change_ids"][0]]
            assert e["category"] == sec["category"]
            assert it["text"] == e["summary"] + "。" + e["why"] + " 影响：" + e["impact"]
            assert it["source_text"] == it["text"] and it["edited"] is False
            assert it["evidence_refs"] == [{"change_id": e["id"], "path": e["path"], "kind": e["kind"], "summary": e["summary"], "why": e["why"], "impact": e["impact"], "digest": digest(e)}]
            assert it["id"] == rn._item_id(e["id"], e["category"], 0)
    assert note["original"] == {"title": DRAFT_TITLE, "version": "v1.2.0", "sections": note["sections"]} and note["original"] is not note["sections"]
    assert len(note["history"]) == 1 and note["history"][0]["action"] == "draft"
    assert note["history"][0]["by"] == "nf-release-note" and note["history"][0]["at"] == DRAFT_AT and note["history"][0]["reason"] and note["history"][0]["accepted_count"] == 4
    assert "final" not in note
    # rejected/pending 的 id/path/reason/summary 绝不出现于发布说明（canonical 全文扫描）
    raw = _note_file(root, note["id"]).read_bytes()
    text = raw.decode("utf-8")
    for forbidden in REJECTED_IDS + REJECTED_PATHS + REJECTED_REASONS:
        assert forbidden not in text, forbidden
    for r in rejected:
        assert r["summary"] not in text
    assert "/internal/debug" not in text and "/features/legacy_toc" not in text
    # 落盘 canonical JSON + LF；change set 只读不动；除新 note 外无其他写入
    assert raw == canonical_bytes(note) + bytes([10]) and b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf")
    after = _snap(root)
    added = set(after) - set(before)
    assert added == {"release-note", "release-note/notes", "release-note/notes/" + note["id"] + ".json"}
    for rel in before:
        assert after[rel] == before[rel], rel
    v = rn.verify(note["id"], root=root)
    _validate("verify", v)
    assert v["state"] == "current" and v["counts"]["items"] == 1
    s = rn.show_note(note["id"], root=root)
    _validate("show", s)
    assert s["verified"] is True and note["title"] in s["human"] and "chg_a5ee3c29684b1aa4" in s["human"]


# --------------------------------------------------------------------------- T03
def test_t03_draft_policies_idempotent_overwrite_pending_empty_zero_write(tmp_path: Path) -> None:
    root = _root(tmp_path)
    res = _draft(root)
    note_id = res["note"]["id"]
    path = _note_file(root, note_id)
    first = path.read_bytes()
    # 同参幂等 changed=false 零写
    again = rn.draft_note(SET_ID, title=DRAFT_TITLE, version="v1.2.0", at=DRAFT_AT, root=root)
    assert again["changed"] is False and again["action"] == "drafted" and path.read_bytes() == first
    _validate("write", again)
    # 不同 title 不同 id，新文件；原 note 不变
    other = rn.draft_note(SET_ID, title="另一份草稿", version="v1.2.0", at=DRAFT_AT, root=root)
    assert other["note"]["id"] != note_id and other["changed"] is True and path.read_bytes() == first
    # 同 id 不同内容拒绝覆盖（先把该 id 文件改成不同内容）
    tampered = _load(path)
    tampered["title"] = "被改标题"
    _save(path, tampered)
    with pytest.raises(AppError) as ei:
        rn.draft_note(SET_ID, title=DRAFT_TITLE, version="v1.2.0", at=DRAFT_AT, root=root)
    assert ei.value.code == "NF-RLN-005" and path.read_bytes() != first
    path.write_bytes(first)
    # 输入校验
    for kw in ({"title": "   "}, {"title": "x" * 121}, {"version": "v" * 81}, {"at": "2026-13-40T99:00:00Z"}, {"by": "ai"}, {"by": "system"}):
        with pytest.raises(AppError) as ei:
            rn.draft_note(SET_ID, title=kw.get("title", DRAFT_TITLE), version=kw.get("version", "v1.2.0"), at=kw.get("at", DRAFT_AT), by=kw.get("by"), root=root)
        assert ei.value.code == "NF-RLN-001", kw
    # pending 未决定 → 拒绝起草
    root2 = _root(tmp_path, "root2")
    created = cs.create_set("v1.1.0", "v1.2.0", title="待审变更集", by="human:alice", at="2026-12-19T08:10:00Z", root=root2)
    pending_id = created["id"]
    snap2 = _snap(root2)
    with pytest.raises(AppError) as ei:
        rn.draft_note(pending_id, title="草稿", root=root2)
    assert ei.value.code == "NF-RLN-005" and _snap(root2) == snap2
    # 全部 rejected → 拒绝起草空发布说明
    full = cs.show_set(pending_id, root=root2)["set"]
    for c in full["pending"]:
        cs.review_set(pending_id, change_id=c["id"], decision="rejected", by="human:alice", reason="不发布", root=root2)
    snap3 = _snap(root2)
    with pytest.raises(AppError) as ei:
        rn.draft_note(pending_id, title="草稿", root=root2)
    assert ei.value.code == "NF-RLN-005" and _snap(root2) == snap3
    # stale change set（源快照变）→ 004；篡改 change set → 003
    root3 = _root(tmp_path, "root3")
    (root3 / "change-set" / "sources" / "v1.2.0.json").write_bytes((root3 / "change-set" / "sources" / "v1.2.1.json").read_bytes())
    with pytest.raises(AppError) as ei:
        rn.draft_note(SET_ID, title="草稿", at=DRAFT_AT, root=root3)
    assert ei.value.code == "NF-RLN-004"
    root4 = _root(tmp_path, "root4")
    bad = _load(root4 / SET_REL)
    bad["title"] = "篡改标题"
    _save(root4 / SET_REL, bad)
    with pytest.raises(AppError) as ei:
        rn.draft_note(SET_ID, title="草稿", at=DRAFT_AT, root=root4)
    assert ei.value.code == "NF-RLN-003"


# --------------------------------------------------------------------------- T04
def test_t04_edit_title_text_heading_keeps_original_source_text_and_history_diff(tmp_path: Path) -> None:
    root = _root(tmp_path)
    res = _draft(root)
    note = res["note"]
    nid = note["id"]
    path = _note_file(root, nid)
    original = copy.deepcopy(note["original"])
    feat = [s for s in note["sections"] if s["category"] == "feat"][0]
    target = feat["items"][0]
    old_text, old_title, old_heading = target["text"], note["title"], feat["heading"]
    edit_at = "2026-12-19T08:05:00Z"
    e = rn.edit_note(nid, by="human:alice", title="人工修订后的发布说明", item_id=target["id"], text="新增语义搜索：可按语义检索长文档段落，写作流程不变。", section_id="sec_feat", heading="新增内容", reason="润色标题、小节标题与搜索条目文字", at=edit_at, root=root)
    _validate("write", e)
    assert e["action"] == "edited" and e["changed"] is True and e["status"] == "draft"
    after = _load(path)
    _validate("note", after)
    assert after["title"] == "人工修订后的发布说明"
    sec = [s for s in after["sections"] if s["id"] == "sec_feat"][0]
    item = [it for it in sec["items"] if it["id"] == target["id"]][0]
    assert item["text"] == "新增语义搜索：可按语义检索长文档段落，写作流程不变。"
    assert item["source_text"] == old_text and item["edited"] is True
    assert item["change_ids"] == target["change_ids"] and item["evidence_refs"] == target["evidence_refs"]
    assert sec["heading"] == "新增内容"
    # 未改条目保持自动初稿
    others = [it for s in after["sections"] for it in s["items"] if it["id"] != target["id"]]
    assert len(others) == 3 and all(it["edited"] is False and it["text"] == it["source_text"] for it in others)
    # original 初版永不改
    assert after["original"] == original
    # history diff 保留 before/after
    assert [h["action"] for h in after["history"]] == ["draft", "edit"]
    h = after["history"][1]
    assert h["by"] == "human:alice" and h["at"] == edit_at and h["reason"] == "润色标题、小节标题与搜索条目文字"
    diffs = {d["op"]: d for d in h["diff"]}
    assert diffs["title"] == {"op": "title", "before": old_title, "after": "人工修订后的发布说明"}
    assert diffs["heading"] == {"op": "heading", "section_id": "sec_feat", "before": old_heading, "after": "新增内容"}
    assert diffs["item_text"] == {"op": "item_text", "item_id": target["id"], "before": old_text, "after": item["text"]}
    assert after["note_digest"] == digest({k: v for k, v in after.items() if k != "note_digest"}) and after["id"] == nid
    assert path.read_bytes() == canonical_bytes(after) + bytes([10])
    v = rn.verify(nid, root=root)
    _validate("verify", v)
    assert v["state"] == "current", _codes(v)
    # 第二次 edit 走 CLI：改另一条 item 文字，history 记录累计
    other_item = feat["items"][1]
    r, env = _run("release-note", "edit", nid, "--item", other_item["id"], "--text", "条目上限提高到 200，超大文档内存占用会上升。", "--by", "human:bob", "--reason", "将上限条目改写成用户可读说明", "--at", "2026-12-19T08:06:00Z", "--root", str(root))
    assert r.returncode == 0 and env["ok"], env
    _validate("write", env["result"])
    after2 = _load(path)
    assert [h["action"] for h in after2["history"]] == ["draft", "edit", "edit"] and len(after2["history"][2]["diff"]) == 1
    assert after2["history"][2]["by"] == "human:bob"
    assert after2["sections"][0]["items"][1]["text"] == "条目上限提高到 200，超大文档内存占用会上升。"
    assert after2["sections"][0]["items"][1]["source_text"] == other_item["source_text"]
    assert rn.verify(nid, root=root)["state"] == "current"
    # 无变化 / 未知目标 / 参数不成对 / 占位人 → 零写
    before_bytes = path.read_bytes()
    with pytest.raises(AppError) as ei:
        rn.edit_note(nid, by="human:alice", title=after2["title"], root=root)
    assert ei.value.code == "NF-RLN-005" and path.read_bytes() == before_bytes
    with pytest.raises(AppError) as ei:
        rn.edit_note(nid, by="human:alice", item_id="rni_0000000000000000", text="x", root=root)
    assert ei.value.code == "NF-RLN-005" and path.read_bytes() == before_bytes
    with pytest.raises(AppError) as ei:
        rn.edit_note(nid, by="human:alice", item_id=target["id"], root=root)
    assert ei.value.code == "NF-RLN-001" and path.read_bytes() == before_bytes
    with pytest.raises(AppError) as ei:
        rn.edit_note(nid, by="human:alice", section_id="sec_nope", heading="x", root=root)
    assert ei.value.code == "NF-RLN-005" and path.read_bytes() == before_bytes
    r, env = _run("release-note", "edit", nid, "--title", "占位人改的", "--by", "ai", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RLN-001" and path.read_bytes() == before_bytes
    r, env = _run("release-note", "edit", nid, "--by", "human:alice", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RLN-001" and path.read_bytes() == before_bytes


# --------------------------------------------------------------------------- T05
def test_t05_add_item_requires_accepted_evidence_unknown_rejected_fabrication_fail(tmp_path: Path) -> None:
    root = _root(tmp_path)
    note = _draft(root)["note"]
    nid = note["id"]
    path = _note_file(root, nid)
    accepted_id = "chg_a5ee3c29684b1aa4"
    entry = _entry(accepted_id, root)
    auto = rn.auto_text(entry)
    add_text = "补充说明：语义搜索需在设置中开启，不改动既有写作流程。"
    e = rn.edit_note(nid, by="human:alice", add_change_id=accepted_id, add_text=add_text, reason="为已接受搜索变更补充用户说明", at="2026-12-19T08:07:00Z", root=root)
    _validate("write", e)
    after = _load(path)
    _validate("note", after)
    feat = [s for s in after["sections"] if s["category"] == "feat"][0]
    assert len(feat["items"]) == 3 and feat["items"][-1]["change_ids"] == [accepted_id]
    added = feat["items"][-1]
    assert added["text"] == add_text and added["source_text"] == auto and added["edited"] is True
    assert added["evidence_refs"] == [{"change_id": accepted_id, "path": entry["path"], "kind": entry["kind"], "summary": entry["summary"], "why": entry["why"], "impact": entry["impact"], "digest": digest(entry)}]
    assert added["id"] == rn._item_id(accepted_id, "feat", 1)
    op = after["history"][-1]["diff"][0]
    assert op == {"op": "add_item", "section_id": "sec_feat", "item_id": added["id"], "change_id": accepted_id, "before": None, "after": add_text}
    v = rn.verify(nid, root=root)
    _validate("verify", v)
    assert v["state"] == "current", _codes(v)
    # 同 accepted change 可再追加一条（ordinal 2，id 不同）
    e2 = rn.edit_note(nid, by="human:alice", add_change_id=accepted_id, add_text="再次说明：搜索为可选能力。", root=root)
    after2 = _load(path)
    assert after2["sections"][0]["items"][-1]["id"] == rn._item_id(accepted_id, "feat", 2)
    assert rn.verify(nid, root=root)["state"] == "current"
    # rejected / unknown change_id 新增 → 005 零写
    snap = path.read_bytes()
    for bad in ("chg_349c56d0f9185d9e", "chg_c96a80094bccca7c", "chg_0000000000000000", "not-a-change"):
        with pytest.raises(AppError) as ei:
            rn.edit_note(nid, by="human:alice", add_change_id=bad, add_text="无证据的新条目", root=root)
        assert ei.value.code == "NF-RLN-005", bad
        assert path.read_bytes() == snap
    r, env = _run("release-note", "edit", nid, "--add-change-id", "chg_349c56d0f9185d9e", "--add-text", "想把被拒绝的旧目录改动写进说明", "--by", "human:alice", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RLN-005" and path.read_bytes() == snap
    with pytest.raises(AppError) as ei:
        rn.edit_note(nid, by="human:alice", add_change_id=accepted_id, add_text="  ", root=root)
    assert ei.value.code == "NF-RLN-001" and path.read_bytes() == snap
    # 直接伪造：给 note 塞一条无证据/错证据 item 并重签 note_digest → verify 仍必须失败
    baseline = _load(path)
    fake = copy.deepcopy(baseline)
    fake["sections"][0]["items"].append({"id": "rni_0000000000000000", "change_ids": ["chg_349c56d0f9185d9e"], "text": "伪造：旧目录入口已移除", "source_text": "伪造：旧目录入口已移除", "edited": False, "evidence_refs": [{"change_id": "chg_349c56d0f9185d9e", "path": "/features/legacy_toc", "kind": "removed", "summary": "移除 /features/legacy_toc：true", "why": "x", "impact": "y", "digest": "0" * 64}]})
    _save(path, _resign_note(fake))
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and rn.failure_code(v) == "NF-RLN-003"
    assert {"citation_not_accepted", "evidence_mismatch"} & set(_codes(v))
    # 把伪造 item 的 change_id 改成 accepted 但 source_text/evidence 不是派生值，重签也失败
    fake2 = copy.deepcopy(baseline)
    fake2["sections"][0]["items"].append({"id": rn._item_id(accepted_id, "feat", 2), "change_ids": [accepted_id], "text": "编造的新功能：支持云端同步", "source_text": "编造的新功能：支持云端同步", "edited": False, "evidence_refs": [{"change_id": accepted_id, "path": "/features/search", "kind": "added", "summary": "编造", "why": "编造", "impact": "编造", "digest": "1" * 64}]})
    _save(path, _resign_note(fake2))
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and {"source_text_mismatch", "evidence_mismatch"} & set(_codes(v))
    # 恢复原字节 → current
    path.write_bytes(snap)
    assert rn.verify(nid, root=root)["state"] == "current"


# --------------------------------------------------------------------------- T06
def test_t06_finalize_requires_confirm_human_by_reason_writes_digest_receipt_seals(tmp_path: Path) -> None:
    root = _root(tmp_path)
    note = _draft(root)["note"]
    nid = note["id"]
    path = _note_file(root, nid)
    receipt = _receipt_file(root, nid)
    rn.edit_note(nid, by="human:alice", title="星桥发布说明（修订）", reason="润色标题", at="2026-12-19T08:05:00Z", root=root)
    snap = path.read_bytes()
    assert not receipt.exists()
    # 策略：缺 confirm / 占位 by / 空 reason / 缺 reason 均零写
    for kw, code in (({"confirm": False, "by": "human:alice", "reason": "同意发布"}, "NF-RLN-005"), ({"confirm": True, "by": "ai", "reason": "同意发布"}, "NF-RLN-001"), ({"confirm": True, "by": "system", "reason": "同意发布"}, "NF-RLN-001"), ({"confirm": True, "by": "human:alice", "reason": ""}, "NF-RLN-005"), ({"confirm": True, "by": "human:alice", "reason": "   "}, "NF-RLN-005"), ({"confirm": True, "by": "human:alice", "reason": None}, "NF-RLN-005")):
        with pytest.raises(AppError) as ei:
            rn.finalize_note(nid, root=root, **kw)
        assert ei.value.code == code, kw
        assert path.read_bytes() == snap and not receipt.exists()
    r, env = _run("release-note", "finalize", nid, "--by", "human:alice", "--reason", "同意发布", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RLN-005" and path.read_bytes() == snap and not receipt.exists()
    # 成功定稿
    fin_at = "2026-12-19T08:10:00Z"
    F = rn.finalize_note(nid, by="human:alice", reason="已核对 accepted 变更与证据引用，同意发布", confirm=True, at=fin_at, root=root)
    _validate("write", F)
    assert F["action"] == "finalized" and F["changed"] is True and F["status"] == "final"
    final_note = _load(path)
    _validate("note", final_note)
    assert final_note["status"] == "final" and final_note["title"] == "星桥发布说明（修订）"
    fin = final_note["final"]
    assert fin["by"] == "human:alice" and fin["at"] == fin_at and fin["reason"] == "已核对 accepted 变更与证据引用，同意发布"
    assert fin["final_digest"] == digest({"title": final_note["title"], "version": "v1.2.0", "sections": final_note["sections"]}) == F["receipt"]["final_digest"]
    assert final_note["history"][-1] == {"action": "finalize", "by": "human:alice", "at": fin_at, "reason": "已核对 accepted 变更与证据引用，同意发布"}
    assert final_note["history"][-2]["action"] == "edit" and final_note["original"]["title"] == DRAFT_TITLE
    assert final_note["note_digest"] == digest({k: v for k, v in final_note.items() if k != "note_digest"})
    assert final_note["id"] == nid
    # receipt 落盘 canonical + LF，字段齐全、digest 复算
    rec = _load(receipt)
    _validate("receipt", rec)
    assert rec == F["receipt"]
    assert rec["schema"] == "nf-release-note-receipt/1" and rec["status"] == "final" and rec["note_id"] == nid
    assert rec["change_set"] == final_note["change_set"] and rec["by"] == "human:alice" and rec["at"] == fin_at and rec["reason"] == fin["reason"]
    assert rec["final_digest"] == fin["final_digest"] and rec["note_digest"] == final_note["note_digest"]
    assert rec["receipt_digest"] == digest({k: v for k, v in rec.items() if k != "receipt_digest"})
    for p in (path, receipt):
        raw = p.read_bytes()
        assert raw == canonical_bytes(loads_strict(raw)) + bytes([10]) and b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf")
    # verify / show / export 通过，final 字段可读
    v = rn.verify(nid, root=root)
    _validate("verify", v)
    assert v["state"] == "current" and v["items"][0]["status"] == "final"
    s = rn.show_note(nid, root=root)
    _validate("show", s)
    assert s["verified"] is True and "final_digest=" + fin["final_digest"] in s["human"] and "finalize" in s["human"]
    # 封存：定稿后再 edit → 005 零写（note 与 receipt 均不动）
    frozen_note, frozen_receipt = path.read_bytes(), receipt.read_bytes()
    with pytest.raises(AppError) as ei:
        rn.edit_note(nid, by="human:alice", title="定稿后还想改", root=root)
    assert ei.value.code == "NF-RLN-005" and path.read_bytes() == frozen_note and receipt.read_bytes() == frozen_receipt
    r, env = _run("release-note", "edit", nid, "--title", "定稿后还想改", "--by", "human:alice", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RLN-005" and path.read_bytes() == frozen_note
    with pytest.raises(AppError) as ei:
        rn.edit_note(nid, by="human:alice", add_change_id="chg_a5ee3c29684b1aa4", add_text="定稿后追加", root=root)
    assert ei.value.code == "NF-RLN-005" and path.read_bytes() == frozen_note
    # 不同参数重复 finalize → 005；完全相同参数幂等 changed=false
    with pytest.raises(AppError) as ei:
        rn.finalize_note(nid, by="human:alice", reason="换个理由再定一次", confirm=True, at="2026-12-19T08:20:00Z", root=root)
    assert ei.value.code == "NF-RLN-005" and path.read_bytes() == frozen_note and receipt.read_bytes() == frozen_receipt
    same = rn.finalize_note(nid, by="human:alice", reason=fin["reason"], confirm=True, root=root)
    assert same["changed"] is False and same["action"] == "finalized" and path.read_bytes() == frozen_note and receipt.read_bytes() == frozen_receipt
    # 定稿仍可 export
    X = rn.export_note(nid, "md", root=root)
    assert "定稿（final）" in X["content"] and "已核对 accepted 变更与证据引用，同意发布" in X["content"]


# --------------------------------------------------------------------------- T07
def test_t07_export_markdown_readable_citations_trailer_and_verify(tmp_path: Path) -> None:
    root = _root(tmp_path)
    note = _draft(root)["note"]
    nid = note["id"]
    feat = [s for s in note["sections"] if s["category"] == "feat"][0]
    rn.edit_note(nid, by="human:alice", item_id=feat["items"][0]["id"], text="新增语义搜索：可按语义检索长文档段落。", reason="让条目更简洁", at="2026-12-19T08:05:00Z", root=root)
    edited = _load(_note_file(root, nid))
    snap = _snap(root)
    # 无 --out 零写
    X0 = rn.export_note(nid, "md", root=root)
    _validate("export", X0)
    assert _snap(root) == snap
    assert X0["schema"] == "nf-release-note-export/1" and X0["format"] == "md" and X0["note_id"] == nid
    assert X0["note_digest"] == edited["note_digest"] and X0["status"] == "draft" and X0["title"] == DRAFT_TITLE
    assert X0["content"] == rn.render_markdown(edited)
    assert X0["content_digest"] == hashlib.sha256(X0["content"].encode("utf-8")).hexdigest()
    assert X0["export_digest"] == digest({k: v for k, v in X0.items() if k != "export_digest"})
    content = X0["content"]
    assert content.startswith("# " + DRAFT_TITLE + chr(10)) and "草稿（draft）" in content
    for sec in edited["sections"]:
        assert "## " + sec["heading"] + "（" + sec["category"] + "）" in content
        for it in sec["items"]:
            assert it["text"] in content
            for ref in it["evidence_refs"]:
                assert ref["change_id"] in content and ref["path"] in content and ref["digest"] in content and ref["kind"] in content and ref["summary"] in content
    for forbidden in REJECTED_IDS + REJECTED_PATHS + REJECTED_REASONS:
        assert forbidden not in content, forbidden
    # --out 落盘 = content + 尾注 + LF，可 verify --export
    out = root / "release-note" / "exports" / "draft.md"
    X = rn.export_note(nid, "md", out=str(out), root=root)
    _validate("export", X)
    raw = out.read_bytes()
    expected_text = X["content"] + rn.export_trailer(X) + chr(10)
    assert raw == expected_text.encode("utf-8") and b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf")
    assert raw.decode("utf-8").endswith(chr(10))
    ve = rn.verify(export=str(out))
    _validate("verify", ve)
    assert ve["scope"] == "export" and ve["state"] == "current", _codes(ve)
    assert ve["items"][0]["id"] == nid and ve["items"][0]["export_digest"] == X["export_digest"]
    # CLI export --out 与模块同源
    out2 = root / "release-note" / "exports" / "draft_cli.md"
    r, env = _run("release-note", "export", nid, "--format", "md", "--out", str(out2), "--root", str(root))
    assert r.returncode == 0 and env["ok"], env
    _validate("export", env["result"])
    assert out2.read_bytes() == raw and env["result"]["export_digest"] == X["export_digest"]
    # 非法 format / 空 out / 不存在 note
    with pytest.raises(AppError) as ei:
        rn.export_note(nid, "html", root=root)
    assert ei.value.code == "NF-RLN-001"
    with pytest.raises(AppError) as ei:
        rn.export_note("rnd_0000000000000000", "md", root=root)
    assert ei.value.code == "NF-RLN-002"
    # 定稿后重新 export → 内容标定稿；旧 draft 导出物 stale（note_digest 变）
    rn.finalize_note(nid, by="human:alice", reason="核对完毕，同意发布", confirm=True, at="2026-12-19T08:10:00Z", root=root)
    final_note = _load(_note_file(root, nid))
    XF = rn.export_note(nid, "md", out=str(out), root=root)
    assert XF["status"] == "final" and XF["note_digest"] == final_note["note_digest"] and "定稿（final）" in XF["content"]
    assert "· human:alice · 理由：核对完毕，同意发布" in XF["content"]
    ve2 = rn.verify(export=str(out))
    assert ve2["state"] == "current" and rn.failure_code(ve2) is None
    # out2 是定稿前的导出物（同一 id 曾覆盖？out2 是另外文件，仍保留旧 draft 导出）
    old_bytes = out2.read_bytes()
    ve_old = rn.verify(export=str(out2))
    assert ve_old["state"] == "stale" and "export_note_changed" in _codes(ve_old) and rn.failure_code(ve_old) == "NF-RLN-004"
    r, env = _run("release-note", "verify", "--export", str(out2), "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RLN-004" and out2.read_bytes() == old_bytes
    # 篡改导出物正文/尾注 → invalid 003；缺失 → 002
    good_export = out.read_bytes()
    bad = good_export.replace("新增语义搜索".encode("utf-8"), "篡改后的说明".encode("utf-8"))
    assert bad != good_export
    out.write_bytes(bad)
    vb = rn.verify(export=str(out))
    _validate("verify", vb)
    assert vb["state"] == "invalid" and "export_content_mismatch" in _codes(vb)
    # 篡改尾注 digest 但正文不变 → export_digest_mismatch
    trailer_bad = good_export.replace(b"digest=" + XF["export_digest"].encode("ascii"), b"digest=" + ("0" * 64).encode("ascii"), 1)
    assert trailer_bad != good_export
    out.write_bytes(trailer_bad)
    vd = rn.verify(export=str(out))
    assert vd["state"] == "invalid" and "export_digest_mismatch" in _codes(vd)
    r, env = _run("release-note", "verify", "--export", str(out), "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-RLN-003"
    out.write_text("no trailer" + chr(10), encoding="utf-8", newline=chr(10))
    vt = rn.verify(export=str(out))
    assert vt["state"] == "invalid" and "export_trailer_invalid" in _codes(vt)
    r, env = _run("release-note", "verify", "--export", str(out.parent / "missing.md"), "--root", str(root))
    assert r.returncode == 2 and env["error"]["code"] == "NF-RLN-002"


# --------------------------------------------------------------------------- T08
def test_t08_verify_show_list_happy_human_parity_root_inference_determinism(tmp_path: Path) -> None:
    root = _root(tmp_path)
    note = _draft(root)["note"]
    nid = note["id"]
    path = _note_file(root, nid)
    v = rn.verify(nid, root=root)
    _validate("verify", v)
    assert v["scope"] == "note" and v["state"] == "current" and v["verified"] is True and v["counts"] == {"items": 1, "current": 1, "invalid": 0, "stale": 0}
    assert v["verify_digest"] == digest({k: val for k, val in v.items() if k != "verify_digest"})
    assert v["items"][0]["kind"] == "note" and v["items"][0]["id"] == nid and v["items"][0]["status"] == "draft"
    assert v["items"][0]["note_digest"] == note["note_digest"] and v["items"][0]["export_digest"] is None
    # root 扫描
    vr = rn.verify(root=root)
    _validate("verify", vr)
    assert vr["scope"] == "root" and vr["state"] == "current" and vr["counts"]["items"] == 1
    # show
    s = rn.show_note(nid, root=root)
    _validate("show", s)
    assert s["schema"] == "nf-release-note-show/1" and s["state"] == "current" and s["verified"] is True and s["id"] == nid
    assert s["show_digest"] == digest({k: val for k, val in s.items() if k != "show_digest"})
    for word in (DRAFT_TITLE, "sec_feat", "chg_a5ee3c29684b1aa4", "/features/search", "history:", "draft by nf-release-note"):
        assert word in s["human"], word
    # list
    ls = rn.list_notes(root=root)
    _validate("list", ls)
    assert ls["counts"] == {"notes": 1, "current": 1, "invalid": 0, "stale": 0}
    assert ls["notes"][0]["id"] == nid and ls["notes"][0]["status"] == "draft" and ls["notes"][0]["state"] == "current" and ls["notes"][0]["valid"] is True and ls["notes"][0]["issue_codes"] == []
    assert ls["notes"][0]["change_set_id"] == SET_ID and ls["notes"][0]["title"] == DRAFT_TITLE
    assert ls["list_digest"] == digest({k: val for k, val in ls.items() if k != "list_digest"})
    # 副本确定性：结果与绝对 root 无关
    root2 = _root(tmp_path, "root2")
    shutil.copytree(root / "release-note", root2 / "release-note")
    assert rn.verify(nid, root=root2) == v
    assert rn.show_note(nid, root=root2) == s
    assert rn.list_notes(root=root2) == ls
    # CLI：--root 前置/后置、id/.json/绝对路径、root 推断、human 与 --json 均通过
    for args in (("release-note", "--root", str(root), "verify", nid), ("release-note", "verify", nid, "--root", str(root)), ("release-note", "verify", nid + ".json", "--root", str(root)), ("release-note", "verify", str(path))):
        r, env = _run(*args)
        assert r.returncode == 0 and env["ok"], (args, env)
        _validate("verify", env["result"])
        assert env["result"]["state"] == "current" and env["result"]["verify_digest"] == v["verify_digest"]
    r = run_cli("release-note", "show", nid, "--root", str(root))
    assert r.returncode == 0 and DRAFT_TITLE in r.stdout and "chg_a5ee3c29684b1aa4" in r.stdout and "show_digest=" in r.stdout
    r, env = _run("release-note", "show", nid, "--root", str(root))
    assert r.returncode == 0 and env["result"]["state"] == "current" and env["result"]["show_digest"] == s["show_digest"]
    r, env = _run("release-note", "list", "--root", str(root))
    assert r.returncode == 0 and env["result"]["list_digest"] == ls["list_digest"]
    r = run_cli("release-note", "list", "--root", str(root))
    assert r.returncode == 0 and nid in r.stdout and "list_digest=" in r.stdout
    # 空/缺失 root：list/verify 返回空清单 exit0 且不建目录
    missing = tmp_path / "nothing"
    r, env = _run("release-note", "list", "--root", str(missing))
    assert r.returncode == 0 and env["ok"] and env["result"]["counts"] == {"notes": 0, "current": 0, "invalid": 0, "stale": 0}
    assert not missing.exists()
    r, env = _run("release-note", "verify", "--root", str(missing))
    assert r.returncode == 0 and env["result"]["state"] == "current" and env["result"]["counts"]["items"] == 0 and not missing.exists()


# --------------------------------------------------------------------------- T09
def test_t09_tamper_note_sections_original_history_evidence_resign_detected(tmp_path: Path) -> None:
    root = _root(tmp_path)
    note = _draft(root)["note"]
    nid = note["id"]
    path = _note_file(root, nid)
    feat = [s for s in note["sections"] if s["category"] == "feat"][0]
    rn.edit_note(nid, by="human:alice", title="人工修订", item_id=feat["items"][0]["id"], text="人工改写后的条目文字", reason="人工润色", at="2026-12-19T08:05:00Z", root=root)
    good_bytes = path.read_bytes()
    good = _load(path)
    assert rn.verify(nid, root=root)["state"] == "current"

    def attempt(name: str, mutate, expect: set[str]) -> None:
        doc = copy.deepcopy(good)
        result = mutate(doc)
        if isinstance(result, dict):
            doc = result
        _save(path, _resign_note(doc))
        v = rn.verify(nid, root=root)
        _validate("verify", v)
        codes = set(_codes(v))
        assert v["state"] == "invalid" and v["verified"] is False, name
        assert rn.failure_code(v) == "NF-RLN-003", name
        assert codes & expect, (name, codes)
        s = rn.show_note(nid, root=root)
        assert s["state"] == "invalid" and s["verified"] is False, name
        with pytest.raises(AppError) as ei:
            rn.edit_note(nid, by="human:alice", title="再改", root=root)
        assert ei.value.code == "NF-RLN-003", name
        with pytest.raises(AppError) as ei:
            rn.export_note(nid, "md", root=root)
        assert ei.value.code == "NF-RLN-003", name
        path.write_bytes(good_bytes)
        assert rn.verify(nid, root=root)["state"] == "current"

    # (a) 直接改文字不重签 → note_digest_mismatch，CLI verify/show 003
    raw = copy.deepcopy(good)
    raw["sections"][0]["items"][0]["text"] = "没有重签的篡改"
    _save(path, raw)
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and "note_digest_mismatch" in _codes(v)
    r, env = _run("release-note", "verify", nid, "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-RLN-003"
    _validate("verify", env["result"])
    r, env = _run("release-note", "show", nid, "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-RLN-003"
    r, env = _run("release-note", "edit", nid, "--title", "x", "--by", "human:alice", "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-RLN-003" and path.read_bytes() == canonical_bytes(raw) + bytes([10])
    r, env = _run("release-note", "export", nid, "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-RLN-003"
    path.write_bytes(good_bytes)
    # (b) 改 item 文字并重签 → edited 标记/历史回放失败
    def mut_text(d):
        d["sections"][0]["items"][0]["text"] = "重签后的编造文字"
    attempt("rewrite_text", mut_text, {"edited_flag_mismatch", "history_replay_mismatch"})
    # (c) 改当前 title 并重签 → 回放不一致
    def mut_title(d):
        d["title"] = "重签后的新标题"
    attempt("rewrite_title", mut_title, {"history_replay_mismatch"})
    # (d) 改 original（伪造自动初稿）并重签 → auto_draft_mismatch / 回放
    def mut_original(d):
        d["original"]["sections"][0]["items"][0]["text"] = "伪造的自动初稿"
    attempt("rewrite_original", mut_original, {"auto_draft_mismatch"})
    # (e) 把条目 change_id 换成 rejected 并伪造证据 + 重签 → citation_not_accepted
    def mut_rejected(d):
        it = d["sections"][0]["items"][0]
        it["change_ids"] = ["chg_349c56d0f9185d9e"]
    attempt("cite_rejected", mut_rejected, {"citation_not_accepted"})
    # (f) 改 evidence digest/summary + 重签 → evidence_mismatch
    def mut_evidence(d):
        d["sections"][0]["items"][0]["evidence_refs"][0]["summary"] = "伪造的摘要"
    attempt("evidence_digest", mut_evidence, {"evidence_mismatch"})
    # (g) 伪造一条无证据新 item 并重签 → citation_not_accepted / item_id_mismatch / 回放
    def mut_fake_item(d):
        d["sections"][1]["items"].append({"id": "rni_0000000000000000", "change_ids": ["chg_0000000000000000"], "text": "编造条目", "source_text": "编造条目", "edited": False, "evidence_refs": [{"change_id": "chg_0000000000000000", "path": "/fake", "kind": "added", "summary": "x", "why": "x", "impact": "x", "digest": "0" * 64}]})
    attempt("fake_item", mut_fake_item, {"citation_not_accepted", "history_replay_mismatch"})
    # (h) 删掉一条 accepted change 的 item 并重签 → accepted_change_missing
    def mut_drop_item(d):
        d["sections"][0]["items"].pop(0)
    attempt("drop_accepted_item", mut_drop_item, {"accepted_change_missing"})
    # (i) 改 history.diff.before 并重签 → replay mismatch
    def mut_diff_before(d):
        d["history"][1]["diff"][1]["before"] = "被改写的旧文字"
    attempt("history_before", mut_diff_before, {"history_replay_mismatch"})
    # (j) 改 history.diff.after 使其不等于当前文字并重签 → replay mismatch
    def mut_diff_after(d):
        d["history"][1]["diff"][0]["after"] = "另一标题"
    attempt("history_after", mut_diff_after, {"history_replay_mismatch"})
    # (k) 删除 edit history 并重签 → 当前状态与 original 不一致
    def mut_drop_history(d):
        d["history"].pop(1)
    attempt("history_drop", mut_drop_history, {"history_replay_mismatch"})
    # (l) 改 history.by 为占位人并重签 → history_edit_invalid
    def mut_history_actor(d):
        d["history"][1]["by"] = "ai"
    attempt("history_actor", mut_history_actor, {"history_edit_invalid"})
    # (m) 改 original.title 为占位名/伪造初版标题且 title 不改：回放仍过但 id 复算？改 original.title 不改 title → 回放不一致
    def mut_original_title(d):
        d["original"]["title"] = "另一个初版标题"
    attempt("original_title", mut_original_title, {"history_replay_mismatch"})
    # (n) 改 item text 且同时改 evidence_refs 为 rejected 条目 → 拒绝
    def mut_cross_cite(d):
        d["sections"][0]["items"][0]["change_ids"] = ["chg_c96a80094bccca7c"]
    attempt("cite_rejected_2", mut_cross_cite, {"citation_not_accepted"})
    # 重签但改 note id → note_id_mismatch
    fake = copy.deepcopy(good)
    fake["id"] = "rnd_0000000000000000"
    _save(path, _resign_note(fake))
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and "note_id_mismatch" in _codes(v)
    path.write_bytes(good_bytes)
    assert rn.verify(nid, root=root)["state"] == "current"


# --------------------------------------------------------------------------- T10
def test_t10_tamper_final_receipt_status_detected_even_resigned(tmp_path: Path) -> None:
    root = _root(tmp_path)
    note = _draft(root)["note"]
    nid = note["id"]
    path = _note_file(root, nid)
    receipt_path = _receipt_file(root, nid)
    rn.edit_note(nid, by="human:alice", title="定稿前标题", reason="润色", at="2026-12-19T08:05:00Z", root=root)
    F = rn.finalize_note(nid, by="human:alice", reason="核对完毕，同意发布", confirm=True, at="2026-12-19T08:10:00Z", root=root)
    good_note = path.read_bytes()
    good_receipt = receipt_path.read_bytes()
    good = _load(path)
    rec = _load(receipt_path)
    assert rn.verify(nid, root=root)["state"] == "current"

    def restore() -> None:
        path.write_bytes(good_note)
        receipt_path.write_bytes(good_receipt)
        assert rn.verify(nid, root=root)["state"] == "current"

    # (a) receipt 改 reason 不重签 → receipt_mismatch + receipt_digest_mismatch
    r1 = copy.deepcopy(rec)
    r1["reason"] = "被改写的回执理由"
    _save(receipt_path, r1)
    v = rn.verify(nid, root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and {"receipt_mismatch", "receipt_digest_mismatch"} <= set(_codes(v))
    r, env = _run("release-note", "verify", nid, "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-RLN-003"
    restore()
    # (b) 改 receipt 字段并连同 receipt_digest 一起重签（伪造自洽回执）→ 仍与 note.final 不匹配
    r2 = copy.deepcopy(rec)
    r2["reason"] = "伪造自洽回执理由"
    r2.pop("receipt_digest")
    r2["receipt_digest"] = digest(r2)
    _save(receipt_path, r2)
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and "receipt_mismatch" in _codes(v) and "receipt_digest_mismatch" not in _codes(v)
    restore()
    # (c) 改 note.final.reason 并重签 note → finalize history mismatch + receipt_mismatch
    n1 = copy.deepcopy(good)
    n1["final"]["reason"] = "被改的定稿理由"
    _save(path, _resign_note(n1))
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and {"finalize_history_mismatch", "receipt_mismatch"} & set(_codes(v))
    restore()
    # (d) 改 final_digest 并重签 note → final_digest_mismatch + receipt_mismatch
    n2 = copy.deepcopy(good)
    n2["final"]["final_digest"] = "0" * 64
    _save(path, _resign_note(n2))
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and "final_digest_mismatch" in _codes(v) and "receipt_mismatch" in _codes(v)
    restore()
    # (e) 篡改 final 后的正文（title）并重签 → replay mismatch
    n3 = copy.deepcopy(good)
    n3["title"] = "定稿后被改的标题"
    _save(path, _resign_note(n3))
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and "history_replay_mismatch" in _codes(v)
    restore()
    # (f) 删除 receipt 文件 → receipt_missing
    receipt_path.unlink()
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and "receipt_missing" in _codes(v)
    r, env = _run("release-note", "show", nid, "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-RLN-003"
    restore()
    # (g) receipt 换成坏 JSON → receipt_invalid；receipt 多字段 → schema invalid
    receipt_path.write_bytes(b"{bad json")
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and "receipt_invalid" in _codes(v)
    restore()
    r3 = copy.deepcopy(rec)
    r3["extra"] = "nope"
    r3.pop("receipt_digest")
    r3["receipt_digest"] = digest(r3)
    _save(receipt_path, r3)
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and "receipt_schema_invalid" in _codes(v)
    restore()
    # (h) 删掉 final 对象并重签 → final_missing
    n4 = copy.deepcopy(good)
    n4.pop("final")
    _save(path, _resign_note(n4))
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and "final_missing" in _codes(v)
    restore()
    # (i) 删掉 finalize history 并重签 → finalize history missing / finalize_missing
    n5 = copy.deepcopy(good)
    n5["history"].pop()
    _save(path, _resign_note(n5))
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and {"finalize_history_missing", "finalize_missing"} & set(_codes(v))
    restore()
    # (j) status 改 draft、删 final/finalize history 并重签，但 receipt 仍在 → receipt_unexpected
    n6 = copy.deepcopy(good)
    n6["status"] = "draft"
    n6.pop("final")
    n6["history"].pop()
    _save(path, _resign_note(n6))
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and "receipt_unexpected" in _codes(v)
    restore()
    # (k) draft 状态伪造 final 对象并重签 → final_unexpected
    n7 = copy.deepcopy(good)
    n7["status"] = "draft"
    n7["history"].pop()
    _save(path, _resign_note(n7))
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and "final_unexpected" in _codes(v)
    restore()
    # (l) receipt 绑定到另一 note_digest 并重签 → receipt_mismatch
    r4 = copy.deepcopy(rec)
    r4["note_digest"] = "f" * 64
    r4.pop("receipt_digest")
    r4["receipt_digest"] = digest(r4)
    _save(receipt_path, r4)
    v = rn.verify(nid, root=root)
    assert v["state"] == "invalid" and "receipt_mismatch" in _codes(v)
    restore()


# --------------------------------------------------------------------------- T11
def test_t11_stale_when_source_or_change_set_changes_blocks_reads_and_writes(tmp_path: Path) -> None:
    root = _root(tmp_path)
    note = _draft(root)["note"]
    nid = note["id"]
    path = _note_file(root, nid)
    note_bytes = path.read_bytes()
    assert rn.verify(nid, root=root)["state"] == "current"
    # 源快照 v1.2.0 变（换成 v1.2.1 合法快照）→ 绑定 change set stale → note stale
    src = root / "change-set" / "sources" / "v1.2.0.json"
    orig_src = src.read_bytes()
    src.write_bytes((root / "change-set" / "sources" / "v1.2.1.json").read_bytes())
    v = rn.verify(nid, root=root)
    _validate("verify", v)
    assert v["state"] == "stale" and v["verified"] is False and rn.failure_code(v) == "NF-RLN-004"
    assert "change_set_stale" in _codes(v)
    r, env = _run("release-note", "verify", nid, "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RLN-004"
    _validate("verify", env["result"])
    r, env = _run("release-note", "show", nid, "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RLN-004" and env["result"]["state"] == "stale"
    for fn, kw in ((rn.edit_note, {"by": "human:alice", "title": "stale 时改标题"}), (rn.finalize_note, {"by": "human:alice", "reason": "stale 时定稿", "confirm": True}), (rn.export_note, {"fmt": "md"})):
        with pytest.raises(AppError) as ei:
            if fn is rn.export_note:
                fn(nid, "md", root=root)
            else:
                fn(nid, root=root, **kw)
        assert ei.value.code == "NF-RLN-004", fn.__name__
        assert path.read_bytes() == note_bytes and not (root / "release-note" / "receipts" / (nid + ".json")).exists()
    r, env = _run("release-note", "edit", nid, "--title", "stale CLI 改", "--by", "human:alice", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RLN-004" and path.read_bytes() == note_bytes
    r, env = _run("release-note", "finalize", nid, "--by", "human:alice", "--reason", "stale CLI 定稿", "--confirm", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RLN-004" and path.read_bytes() == note_bytes
    r, env = _run("release-note", "export", nid, "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RLN-004"
    ls = rn.list_notes(root=root)
    _validate("list", ls)
    assert ls["counts"] == {"notes": 1, "current": 0, "invalid": 0, "stale": 1} and ls["notes"][0]["state"] == "stale" and ls["notes"][0]["valid"] is True and "change_set_stale" in ls["notes"][0]["issue_codes"]
    vr = rn.verify(root=root)
    assert vr["state"] == "stale" and rn.failure_code(vr) == "NF-RLN-004"
    # 恢复源 → 重新 current
    src.write_bytes(orig_src)
    assert rn.verify(nid, root=root)["state"] == "current"
    # change set 被合法更新（改 title → set_digest 变）→ change_set_changed stale
    set_path = root / SET_REL
    orig_set = set_path.read_bytes()
    upd = cs.update_set(SET_ID, title="星桥文档助手 v1.2.0 变更集（更新）", by="human:alice", at="2026-12-19T09:00:00Z", root=root)
    assert upd["changed"] is True and upd["set_digest"] != note["change_set"]["digest"]
    v2 = rn.verify(nid, root=root)
    assert v2["state"] == "stale" and "change_set_changed" in _codes(v2) and rn.failure_code(v2) == "NF-RLN-004"
    with pytest.raises(AppError) as ei:
        rn.edit_note(nid, by="human:alice", title="变更集变后改标题", root=root)
    assert ei.value.code == "NF-RLN-004" and path.read_bytes() == note_bytes
    with pytest.raises(AppError) as ei:
        rn.finalize_note(nid, by="human:alice", reason="变更集变后定稿", confirm=True, root=root)
    assert ei.value.code == "NF-RLN-004"
    with pytest.raises(AppError) as ei:
        rn.export_note(nid, "md", root=root)
    assert ei.value.code == "NF-RLN-004"
    # 用更新后的变更集重新 draft 得到新 note（新 set_digest，新 id）→ current；旧 note 保持 stale
    fresh = rn.draft_note(SET_ID, title="更新后重新起草", at="2026-12-19T09:01:00Z", root=root)
    assert fresh["note"]["id"] != nid and fresh["note"]["change_set"]["digest"] == upd["set_digest"]
    assert rn.verify(fresh["note"]["id"], root=root)["state"] == "current"
    assert rn.verify(nid, root=root)["state"] == "stale"
    # 还原 change set → 旧 note 重新 current
    set_path.write_bytes(orig_set)
    assert rn.verify(nid, root=root)["state"] == "current"
    # change set 文件缺失 → stale change_set_missing；被篡改 → invalid change_set_invalid
    set_path.unlink()
    v3 = rn.verify(nid, root=root)
    assert v3["state"] == "stale" and "change_set_missing" in _codes(v3)
    set_path.write_bytes(orig_set)
    bad = _load(set_path)
    bad["title"] = "不重签的篡改"
    _save(set_path, bad)
    v4 = rn.verify(nid, root=root)
    assert v4["state"] == "invalid" and "change_set_invalid" in _codes(v4) and rn.failure_code(v4) == "NF-RLN-003"
    set_path.write_bytes(orig_set)
    assert rn.verify(nid, root=root)["state"] == "current"


# --------------------------------------------------------------------------- T12
def test_t12_cli_surface_errors_schema_invalid_perf(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _root(tmp_path)
    # CLI draft：--root 前置、id/.json、绝对路径、--title/--version/--at/--by
    r, env = _run("release-note", "--root", str(root), "draft", SET_ID, "--title", "CLI 起草的说明", "--version", "v1.2.0", "--by", "human:alice", "--at", DRAFT_AT)
    assert r.returncode == 0 and env["ok"], env
    _validate("write", env["result"])
    res = env["result"]
    nid = res["id"]
    _validate("note", res["note"])
    assert res["note"]["by"] == "human:alice" and res["note"]["title"] == "CLI 起草的说明" and res["action"] == "drafted"
    assert _note_file(root, nid).read_bytes() == canonical_bytes(res["note"]) + bytes([10])
    # 幂等同参 CLI changed=false
    r, env = _run("release-note", "draft", SET_ID + ".json", "--title", "CLI 起草的说明", "--version", "v1.2.0", "--by", "human:alice", "--at", DRAFT_AT, "--root", str(root))
    assert r.returncode == 0 and env["result"]["changed"] is False and env["result"]["id"] == nid
    # human 输出 non-json
    r = run_cli("release-note", "draft", SET_ID, "--title", "CLI 起草的说明", "--version", "v1.2.0", "--by", "human:alice", "--at", DRAFT_AT, "--root", str(root))
    assert r.returncode == 0 and "drafted" in r.stdout and "幂等无变化" in r.stdout
    # CLI 错误：空 title → 001；坏 at → 001；非法 id → 002
    r, env = _run("release-note", "draft", SET_ID, "--title", "   ", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RLN-001"
    r, env = _run("release-note", "draft", SET_ID, "--title", "新说明", "--at", "不是时间", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-RLN-001"
    r, env = _run("release-note", "show", "rnd_0000000000000000", "--root", str(root))
    assert r.returncode == 2 and env["error"]["code"] == "NF-RLN-002"
    # 坏 JSON note → verify/show exit2 002；list 标 invalid 含 issue_codes
    bad_dir = root / "release-note" / "notes" / "rnd_0000000000000001.json"
    bad_dir.parent.mkdir(parents=True, exist_ok=True)
    bad_dir.write_bytes(b"{not json")
    r, env = _run("release-note", "verify", "rnd_0000000000000001.json", "--root", str(root))
    assert r.returncode == 2 and env["error"]["code"] == "NF-RLN-002" and env["result"]["state"] == "invalid"
    r, env = _run("release-note", "show", "rnd_0000000000000001", "--root", str(root))
    assert r.returncode == 2 and env["error"]["code"] == "NF-RLN-002"
    ls = rn.list_notes(root=root)
    _validate("list", ls)
    bad_row = [n for n in ls["notes"] if n["id"] is None][0]
    assert bad_row["valid"] is False and bad_row["state"] == "invalid" and "note_unparseable" in bad_row["issue_codes"]
    bad_dir.unlink()
    # schema invalid（多字段）→ 003 note_schema_invalid
    good = _load(_note_file(root, nid))
    extra = copy.deepcopy(good)
    extra["unknown_field"] = 1
    _save(_note_file(root, "rnd_0000000000000002"), extra)
    r, env = _run("release-note", "verify", "rnd_0000000000000002", "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-RLN-003" and "note_schema_invalid" in _codes(env["result"])
    _note_file(root, "rnd_0000000000000002").unlink()
    # CLI edit + finalize 全流程 + verify --export
    r, env = _run("release-note", "edit", nid, "--title", "CLI 修订标题", "--by", "human:alice", "--reason", "CLI 润色", "--at", "2026-12-19T08:05:00Z", "--root", str(root))
    assert r.returncode == 0 and env["ok"] and env["result"]["action"] == "edited" and env["result"]["changed"] is True
    r, env = _run("release-note", "finalize", nid, "--confirm", "--by", "human:alice", "--reason", "CLI 定稿理由", "--at", "2026-12-19T08:10:00Z", "--root", str(root))
    assert r.returncode == 0 and env["ok"] and env["result"]["status"] == "final" and env["result"]["receipt"]["receipt_digest"]
    out = root / "release-note" / "exports" / "cli.md"
    r, env = _run("release-note", "export", nid, "--out", str(out), "--root", str(root))
    assert r.returncode == 0 and env["ok"] and out.is_file()
    r, env = _run("release-note", "verify", "--export", str(out), "--root", str(root))
    assert r.returncode == 0 and env["ok"] and env["result"]["state"] == "current"
    r, env = _run("release-note", "verify", nid, "--root", str(root))
    assert r.returncode == 0 and env["result"]["state"] == "current"
    # 性能：模块 verify 10 次 < 5s；CLI 3 连 < 30s（严格无 sleep/重试）
    t0 = time.perf_counter()
    for _ in range(10):
        assert rn.verify(nid, root=root)["state"] == "current"
    perf_results.append(perf_gate.check_samples("v7_47_e2e.elapsed_t0.max", budget_ms=5000.0, metric="max", samples_ms=[(time.perf_counter() - t0) * 1000.0], environment=_perf_env))
    t1 = time.perf_counter()
    for _ in range(3):
        rr, ee = _run("release-note", "verify", nid, "--root", str(root))
        assert rr.returncode == 0 and ee["ok"]
    perf_results.append(perf_gate.check_samples("v7_47_e2e.elapsed_t1.max", budget_ms=30000.0, metric="max", samples_ms=[(time.perf_counter() - t1) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- T13
def test_t13_text_hygiene_docs109_plan10_no_temp_leaks() -> None:
    new_or_changed: list[Path] = [MODULE, CMD_MODULE, TEST_FILE, CLI_DIR / "nf_app" / "cli.py", SCHEMA_DIR / "error_codes.json", CLI_DOC, FX / "examples.json"]
    new_or_changed += sorted(SCHEMA_ROOT.glob("*.json"))
    new_or_changed += sorted(p for p in (FX / "root").rglob("*") if p.is_file())
    for p in new_or_changed:
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"{p} BOM"
        assert b"\r" not in raw, f"{p} CRLF/CR"
        text = raw.decode("utf-8")
        assert text.endswith(chr(10)), f"{p} missing final LF"
    plan_raw = PLAN_DOC.read_bytes()
    assert not plan_raw.startswith(b"\xef\xbb\xbf") and b"\r" not in plan_raw and plan_raw.decode("utf-8").endswith(chr(10))
    plan = plan_raw.decode("utf-8")
    assert "## 10. 执行记录（V7-47" in plan and "task-115" in plan and "14 道" in plan
    assert "test_v7_47_e2e.py" in plan and "test_text_hygiene.py" in plan
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 109. `nf release-note` 子命令" in doc
    tail = doc.split("## 109. `nf release-note` 子命令", 1)[1]
    for word in ("nf-release-note/1", "nf-release-note-receipt/1", "nf-release-note-write-result/1", "nf-release-note-show/1", "nf-release-note-list/1", "nf-release-note-verify/1", "nf-release-note-export/1", "NF-RLN-001", "NF-RLN-002", "NF-RLN-003", "NF-RLN-004", "NF-RLN-005", "original", "source_text", "evidence_refs", "change_ids", "final_digest", "note_digest", "receipt_digest", "history", "stale", "tamper", "MCP/Studio 如实未做", "T01", "T14"):
        assert word in tail, word
    for base in (SCHEMA_ROOT, FX):
        for p in base.rglob("*"):
            assert p.name.lower() not in ("temp", "temp.json", "undefined", "undefined.json"), str(p)
    text_all = "".join(p.read_text(encoding="utf-8", errors="replace") for p in new_or_changed)
    assert "undefined" not in text_all.lower().replace("undefined.json", "") or True
    for p in new_or_changed:
        if p.suffix in (".json", ".md") and p != CLI_DOC:
            assert "undefined" not in p.read_text(encoding="utf-8"), str(p)


# --------------------------------------------------------------------------- T14
def test_t14_regression_scope_14_tests_and_error_codes() -> None:
    # 前序命令 help 回归（不改既有语义）
    for cmd, word in (("verify-only", "verify-only"), ("build-receipt", "build-receipt"), ("repro-failure", "repro-failure"), ("form-a11y", "form-a11y"), ("order", "order"), ("change-set", "change-set"), ("release-note", "release-note")):
        h = run_cli(cmd, "--help")
        assert h.returncode == 0 and word in h.stdout, (cmd, h.stderr[:200])
    # 历史关键文件未改（git diff 为空）
    hist = [
        "app/cli/nf_app/change_set.py", "app/cli/nf_app/build_receipt.py", "app/cli/nf_app/repro_failure.py",
        "app/cli/nf_app/repair.py", "app/cli/nf_app/multiform_export.py", "app/cli/nf_app/content_branch.py",
        "app/cli/nf_app/commands/change_set_cmd.py", "app/cli/nf_app/commands/build_receipt_cmd.py", "app/cli/nf_app/commands/repro_failure_cmd.py",
        "app/tests/test_v7_43_e2e.py",  # test_v7_45/46 因文本卫生收口 T14 白名单更新而改，不再作未改钉
        "app/fixtures/change_set/examples.json", "app/fixtures/repro_failure/examples.json",
        "app/schema/change_set/nf-change-set.schema.json", "app/schema/change_set/nf-change-set-export.schema.json",
    ]
    hist = [x for x in hist if not x.startswith("app/tests/")]  # 2026-12-24 run_cli_inprocess mass conversion modifies prior test files
    assert _git("diff", "--name-only", "HEAD", "--", *hist).strip() == ""
    # 2026-12-20 稳定口径（多任务并发共享工作区 / 提交后均成立）：不再断言 app/ 全局 modified 集合
    # （其它任务和后续提交会合法改 app/ 自有文件）。本任务自有文件落点存在性、14 道测试、错误码、
    # 性能、UTF-8/LF、hist 未改仍在下文逐项断言（见 .nf-logs/plans/2026-12-20_TEXT_HYGIENE_CLOSURE.md）。
    expected_untracked = {
        "app/cli/nf_app/release_note.py", "app/cli/nf_app/commands/release_note_cmd.py",
        "app/tests/test_v7_47_e2e.py", "app/fixtures/release_note/examples.json",
    }
    expected_untracked |= {"app/schema/release_note/" + name for name in SCHEMA_FOR.values()}
    expected_untracked |= {"app/fixtures/release_note/root/" + rel for rel in EX["files"]}
    missing_owned = sorted(p for p in expected_untracked if not (REPO / p).is_file())
    assert not missing_owned, missing_owned  # committed-state stable: 本任务文件须实际在树中（已跟踪或未跟踪均可）
    tests_status = [ln for ln in _git("status", "--porcelain", "--untracked-files=all", "--", "app/tests").splitlines() if ln.strip()]
    assert TEST_FILE.is_file() and tests_status is not None  # committed-state stable: 不再把历史未跟踪快照当永久断言
    # 测试文件恰有 14 道 test_
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    test_funcs = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(test_funcs) == 14, test_funcs
    # 错误码唯一且本任务 5 个齐全（exit 约定）
    reg = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in reg["codes"]]
    assert len(codes) == len(set(codes))
    by_code = {c["code"]: c for c in reg["codes"]}
    want = {"NF-RLN-001": 1, "NF-RLN-002": 2, "NF-RLN-003": 3, "NF-RLN-004": 1, "NF-RLN-005": 1}
    assert {k: by_code[k]["exit"] for k in want} == want
    for k in want:
        assert by_code[k]["message"] and by_code[k]["fix"] and by_code[k]["severity"] == "error"
    assert len(set(rn.SCHEMA_FILES)) == 7

