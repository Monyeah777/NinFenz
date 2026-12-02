"""Quick CLI：素材 → 草稿 → Markdown。"""

from __future__ import annotations

from conftest import run_cli


def test_quick_text_to_markdown(tmp_path) -> None:
    out = tmp_path / "quick.md"
    env = run_cli("quick", "--title", "演示", "--text", "# 开篇\n\n正文", "--out", str(out), "--json").envelope()
    assert env["ok"] is True
    assert env["result"]["draft"]["schema"] == "nf-draft/1"
    assert out.is_file()
    assert "开篇" in out.read_text(encoding="utf-8")
