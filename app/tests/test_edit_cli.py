"""`nf edit` 命令面：JSONL 日志追加 + 重放（`nf-edit/1` 的第一个真实调用方）。

判据：追加必须由核心校验 seq/prev（CLI 不自己判链）；重放后文档真的变了、并且能过 sdir 校验。
"""

from __future__ import annotations

import json
from pathlib import Path

from conftest import run_cli, run_core_raw


def _doc() -> dict:
    src = "b" * 64
    return {
        "schema": "nf-sdir/1",
        "meta": {"title": "编辑样例", "created_at": "2026-12-02T00:00:00Z", "lang": "zh"},
        "sources": [{"id": "src-1", "name": "a.md", "mime": "text/markdown", "bytes_sha": src}],
        "relations": [],
        "provenance": [
            {"block": b, "source_id": "src-1", "input_hashes": [src], "transform": ["import"]}
            for b in ("b0000", "b0001")
        ],
        "accessibility": [
            {"block": "b0000", "lang": "zh", "missing": [], "reading_order": 0, "role": "document"},
            {"block": "b0001", "lang": "zh", "missing": [], "reading_order": 1, "role": "paragraph"},
        ],
        "blocks": [{
            "id": "b0000", "type": "document", "text": "", "attrs": {},
            "children": [{"id": "b0001", "type": "paragraph", "text": "旧正文", "attrs": {}}],
        }],
    }


def _digest(core: Path, value: dict) -> str:
    code, out, _ = run_core_raw(core, "canonical", {"value": value})
    env = json.loads(out.decode("utf-8"))
    assert code == 0, env
    return env["result"]["digest"]


def _edit(basis: str, seq: int, prev: str, text: str) -> dict:
    return {
        "schema": "nf-edit/1",
        "op_id": f"edit-{seq + 1:04d}",
        "seq": seq,
        "prev": prev,
        "actor": {"kind": "human", "id": "author", "session": "s-1"},
        "target": {"doc": basis, "block": "b0001", "layer": "block"},
        "basis": {"digest": basis, "ops": []},
        "patch": {"kind": "replace", "value": {"text": text}},
        "approval": {"required": False, "by": None, "at": None},
    }


def test_append_then_replay_roundtrip(core, tmp_path: Path) -> None:
    doc = _doc()
    doc_path = tmp_path / "doc.json"
    doc_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    log_path = tmp_path / "edits.jsonl"
    edit_path = tmp_path / "edit.json"
    basis = _digest(core, doc)
    edit_path.write_text(json.dumps(_edit(basis, 0, "", "新正文"), ensure_ascii=False), encoding="utf-8")

    res = run_cli("edit", "append", "--log", str(log_path), "--edit", str(edit_path), "--json")
    env = res.envelope()
    assert env["exit"] == 0, env
    assert log_path.is_file()
    assert len([l for l in log_path.read_text(encoding="utf-8").splitlines() if l.strip()]) == 1

    res = run_cli("edit", "replay", "--doc", str(doc_path), "--log", str(log_path), "--json")
    env = res.envelope()
    assert env["exit"] == 0, env
    replayed = json.loads(doc_path.read_text(encoding="utf-8"))
    assert replayed["blocks"][0]["children"][0]["text"] == "新正文"

    # 重放产物必须仍能过 sdir 校验（hash 已按同口径重算）
    code, out, _ = run_core_raw(core, "sdir-validate", {"sdir": replayed})
    report = json.loads(out.decode("utf-8"))
    assert code == 0, report
    assert report["result"]["summary"]["error"] == 0


def test_append_rejects_broken_prev(core, tmp_path: Path) -> None:
    doc = _doc()
    basis = _digest(core, doc)
    log_path = tmp_path / "edits.jsonl"
    first = tmp_path / "e1.json"
    second = tmp_path / "e2.json"
    first.write_text(json.dumps(_edit(basis, 0, "", "一"), ensure_ascii=False), encoding="utf-8")
    run_cli("edit", "append", "--log", str(log_path), "--edit", str(first), "--json").envelope()

    # prev 写错 → 链断，核心必须拒（NF-EDT-001 exit 1）
    second.write_text(json.dumps(_edit(basis, 1, "0" * 64, "二"), ensure_ascii=False), encoding="utf-8")
    res = run_cli("edit", "append", "--log", str(log_path), "--edit", str(second), "--json")
    assert res.returncode == 1
    assert res.json()["error"]["code"] == "NF-EDT-001"
    # 失败的追加不得写脏日志
    assert len([l for l in log_path.read_text(encoding="utf-8").splitlines() if l.strip()]) == 1


def test_replay_with_empty_log_is_rejected(core, tmp_path: Path) -> None:
    doc = _doc()
    doc_path = tmp_path / "doc.json"
    doc_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    log_path = tmp_path / "empty.jsonl"
    log_path.write_text("", encoding="utf-8")
    res = run_cli("edit", "replay", "--doc", str(doc_path), "--log", str(log_path), "--json")
    assert res.returncode == 1
    assert res.json()["error"]["code"] == "NF-EDT-001"


def test_replay_dry_run_verifies_without_writing(core, tmp_path: Path) -> None:
    """dry-run 用来在 CI/评审里确认日志还能重放，而不动工作区里的文档。"""
    doc = _doc()
    doc_path = tmp_path / "doc.json"
    doc_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    before = doc_path.read_bytes()
    log_path = tmp_path / "edits.jsonl"
    edit_path = tmp_path / "edit.json"
    basis = _digest(core, doc)
    edit_path.write_text(json.dumps(_edit(basis, 0, "", "新正文"), ensure_ascii=False), encoding="utf-8")
    assert run_cli("edit", "append", "--log", str(log_path), "--edit", str(edit_path), "--json").envelope()["exit"] == 0

    res = run_cli("edit", "replay", "--doc", str(doc_path), "--log", str(log_path), "--dry-run", "--json")
    env = res.envelope()
    assert env["exit"] == 0, env
    assert env["result"]["applied"], "dry-run 应给出会改哪些块"
    assert doc_path.read_bytes() == before, "dry-run 不得改文档"
