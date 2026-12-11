"""A11/C4 同源 + B10 可复现交付：屏幕/打印同源、两次导出逐字节一致。"""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

from nf_app import core


def _draft() -> dict:
    payload = {
        "schema": "nf-draft/1",
        "id": "d_l5",
        "title": "L5 样例",
        "lang": "zh",
        "blocks": [
            {"id": "b_1", "type": "heading", "level": 1, "text": "第一章 排版"},
            {"id": "b_2", "type": "paragraph", "text": "屏幕与打印应当来自同一份文档模型。"},
            {"id": "b_3", "type": "paragraph", "text": "第二段用于验证同源与确定性。"},
        ],
    }
    digest = core.call_ok("canonical", {"value": payload})["digest"]
    payload["digest"] = digest
    return payload


def _sha_map(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_reader_and_export_share_the_same_blocks() -> None:
    draft = _draft()
    reader = core.call_ok("reader-render", {"draft": draft})
    assert reader["schema"] == "nf-reader/1"
    reader_texts = [b.get("text") for b in reader["blocks"] if isinstance(b, dict)]
    for block in draft["blocks"]:
        assert block["text"] in reader_texts

    assembled = core.call_ok("quick-assemble", {"draft": draft})
    for block in draft["blocks"]:
        assert block["text"] in assembled["markdown"]


def _names(result: dict) -> list[str]:
    return sorted(name for row in result["files"] for name in row.get("files") or [])


def test_export_preset_is_byte_reproducible() -> None:
    draft = _draft()
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        first = core.call_ok("export-preset", {"draft": draft, "preset": "longform", "out_dir": a})
        second = core.call_ok("export-preset", {"draft": draft, "preset": "longform", "out_dir": b})
        assert _names(first), "导出至少要有一个文件"
        assert _names(first) == _names(second)
        assert _sha_map(Path(a)) == _sha_map(Path(b)), "同一输入两次导出必须逐字节一致"


def test_manifest_records_content_hash() -> None:
    draft = _draft()
    with tempfile.TemporaryDirectory() as out:
        result = core.call_ok("export-preset", {"draft": draft, "preset": "report", "out_dir": out})
        rows = result.get("files") or []
        assert rows, "manifest 必须列出产物"
        hashed = [row for row in rows if row.get("status") == "ok"]
        assert hashed
        for row in hashed:
            assert row.get("sha256"), row
            for name in row["files"]:
                digest = row["sha256"].get(name)
                assert isinstance(digest, str) and len(digest) == 64
                actual = hashlib.sha256(Path(out, name).read_bytes()).hexdigest()
                assert digest == actual
