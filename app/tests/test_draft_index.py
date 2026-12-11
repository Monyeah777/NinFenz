"""drafts/index.json：Project↔Draft sidecar；可重建、不改 nf-project/1。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nf_app.drafts import DraftIndex, SCHEMA
from nf_app.errors import AppError


def _draft(project_id: str | None, draft_id: str = "d_01") -> dict:
    doc = {
        "schema": "nf-draft/1",
        "id": draft_id,
        "title": "演示",
        "lang": "zh",
        "blocks": [{"id": "b_01", "type": "paragraph", "text": "正文"}],
        "digest": "0" * 64,
    }
    if project_id is not None:
        doc["project_id"] = project_id
    return doc


def test_put_get_roundtrip(tmp_path: Path) -> None:
    idx = DraftIndex(tmp_path)
    idx.put("demo-project", "d_01", "a" * 64, "drafts/d_01/draft.json")
    got = idx.get("demo-project")
    assert got == {"draft_id": "d_01", "digest": "a" * 64, "path": "drafts/d_01/draft.json"}
    raw = json.loads((tmp_path / "drafts" / "index.json").read_text(encoding="utf-8"))
    assert raw["schema"] == SCHEMA
    assert raw["projects"]["demo-project"]["draft_id"] == "d_01"


def test_rebuild_scans_drafts(tmp_path: Path) -> None:
    path = tmp_path / "drafts" / "d_01" / "draft.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(_draft("project-a")), encoding="utf-8")
    idx = DraftIndex(tmp_path)
    projects = idx.rebuild()
    assert projects["project-a"]["draft_id"] == "d_01"
    assert projects["project-a"]["path"] == "drafts/d_01/draft.json"


def test_remove_and_missing_index(tmp_path: Path) -> None:
    idx = DraftIndex(tmp_path)
    assert idx.load() == {}
    assert idx.remove("none") is False
    idx.put("p", "d_01", "a" * 64, "drafts/d_01/draft.json")
    assert idx.remove("p") is True
    assert idx.load() == {}


def test_bad_schema_fails_closed(tmp_path: Path) -> None:
    p = tmp_path / "drafts" / "index.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"schema": "nf-draft-index/2", "projects": {}}), encoding="utf-8")
    with pytest.raises(AppError) as exc:
        DraftIndex(tmp_path).load()
    assert exc.value.code == "NF-E-001"
