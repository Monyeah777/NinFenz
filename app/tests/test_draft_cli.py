"""draft CLI：create/block/index；正文投影不写 Spec 结构。"""

from __future__ import annotations

import json
from pathlib import Path

from conftest import run_cli


def test_draft_create_writes_file(tmp_path: Path) -> None:
    out = tmp_path / "draft.json"
    r = run_cli("draft", "create", "--title", "演示", "--project", "demo-project", "--text", "# 标题\n\n正文", "--out", str(out), "--json")
    env = r.envelope()
    assert env["ok"] is True
    assert env["result"]["schema"] == "nf-draft/1"
    assert env["result"]["blocks"][0]["type"] == "heading"
    assert out.is_file()
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["digest"] == env["result"]["digest"]


def test_draft_block_insert(tmp_path: Path) -> None:
    draft = run_cli("draft", "create", "--text", "甲", "--json").envelope()["result"]
    path = tmp_path / "draft.json"
    path.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "draft2.json"
    env = run_cli(
        "draft", "block", "--draft", str(path), "--op", "insert",
        "--block", json.dumps({"id": "b_02", "type": "paragraph", "text": "乙"}),
        "--out", str(out), "--json",
    ).envelope()
    assert env["ok"] is True
    assert len(env["result"]["blocks"]) == 2
    assert out.is_file()


def test_draft_index_rebuild(tmp_path: Path) -> None:
    d = tmp_path / "drafts" / "d_01"
    d.mkdir(parents=True)
    (d / "draft.json").write_text(json.dumps({
        "schema": "nf-draft/1", "id": "d_01", "project_id": "p_01", "title": "t",
        "lang": "zh", "blocks": [{"id": "b_01", "type": "paragraph", "text": "x"}],
        "digest": "0" * 64,
    }), encoding="utf-8")
    env = run_cli("draft", "index", "--root", str(tmp_path), "--json").envelope()
    assert env["ok"] is True
    assert env["result"]["projects"]["p_01"]["draft_id"] == "d_01"
    assert (tmp_path / "drafts" / "index.json").is_file()


def test_draft_assemble_quick_loop(tmp_path: Path) -> None:
    draft = run_cli("draft", "create", "--title", "演示", "--text", "# 开篇\n\n正文甲", "--json").envelope()["result"]
    path = tmp_path / "draft.json"
    path.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "result.md"
    env = run_cli("draft", "assemble", "--draft", str(path), "--out", str(out), "--json").envelope()
    assert env["ok"] is True
    assert out.is_file()
    assert "开篇" in out.read_text(encoding="utf-8")
    assert "正文甲" in out.read_text(encoding="utf-8")


def test_draft_spec_projection(tmp_path) -> None:
    draft = run_cli("draft", "create", "--title", "演示", "--text", "# 开篇\n\n正文", "--json").envelope()["result"]
    path = tmp_path / "draft.json"
    path.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "spec.json"
    env = run_cli("draft", "spec", "--draft", str(path), "--out", str(out), "--json").envelope()
    assert env["ok"] is True
    assert env["result"]["schema"] == "nf-md-spec/1"
    assert out.is_file()
