"""草稿索引（ADR-APP-012）：Project ↔ Draft 的本地 sidecar，不是项目 schema。

`drafts/index.json` 只做映射：project_id → {draft_id, digest, path}。
索引可重建（扫描 drafts/*/draft.json 的 project_id/digest），丢失不丢正文。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .errors import AppError
from .io_utils import read_json, write_json_atomic

INDEX_REL = Path("drafts") / "index.json"
SCHEMA = "nf-draft-index/1"


def _check_id(value: str, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise AppError("NF-E-003", message=f"{field} 必须是非空字符串", fix="给出 project_id/draft_id")
    return value


class DraftIndex:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.path = self.root / INDEX_REL

    def load(self) -> dict[str, dict[str, str]]:
        if not self.path.is_file():
            return {}
        raw: Any = read_json(self.path)
        if not isinstance(raw, dict):
            raise AppError("NF-E-002", message="drafts/index.json 必须是对象", fix="重建索引：nf draft index --root <data>")
        if raw.get("schema") != SCHEMA:
            raise AppError("NF-E-001", message=f"未知 draft index schema: {raw.get('schema')}", fix=f"期望 {SCHEMA}；重建索引")
        projects = raw.get("projects")
        if not isinstance(projects, dict):
            raise AppError("NF-E-002", message="drafts/index.json.projects 必须是对象", fix="重建索引")
        out: dict[str, dict[str, str]] = {}
        for project_id, entry in projects.items():
            if not isinstance(project_id, str) or not isinstance(entry, dict):
                raise AppError("NF-E-002", message="draft index 条目形状非法", fix="重建索引")
            out[project_id] = {
                "draft_id": _check_id(entry.get("draft_id"), "draft_id"),
                "digest": str(entry.get("digest") or ""),
                "path": str(entry.get("path") or ""),
            }
        return out

    def save(self, projects: dict[str, dict[str, str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(self.path, {"schema": SCHEMA, "projects": projects})

    def get(self, project_id: str) -> dict[str, str] | None:
        return self.load().get(_check_id(project_id, "project_id"))

    def put(self, project_id: str, draft_id: str, digest: str, path: str) -> None:
        projects = self.load()
        projects[_check_id(project_id, "project_id")] = {
            "draft_id": _check_id(draft_id, "draft_id"),
            "digest": _check_id(digest, "digest"),
            "path": _check_id(path, "path"),
        }
        self.save(projects)

    def remove(self, project_id: str) -> bool:
        projects = self.load()
        existed = projects.pop(_check_id(project_id, "project_id"), None) is not None
        if existed:
            self.save(projects)
        return existed

    def rebuild(self) -> dict[str, dict[str, str]]:
        drafts_dir = self.root / "drafts"
        projects: dict[str, dict[str, str]] = {}
        if drafts_dir.is_dir():
            for draft_file in sorted(drafts_dir.glob("*/draft.json")):
                try:
                    draft = read_json(draft_file)
                except AppError:
                    continue
                if not isinstance(draft, dict) or draft.get("schema") != "nf-draft/1":
                    continue
                project_id = draft.get("project_id")
                draft_id = draft.get("id")
                if not isinstance(project_id, str) or not isinstance(draft_id, str):
                    continue
                projects[project_id] = {
                    "draft_id": draft_id,
                    "digest": str(draft.get("digest") or ""),
                    "path": draft_file.relative_to(self.root).as_posix(),
                }
        self.save(projects)
        return projects


def parse_index_file(path: Path) -> DraftIndex:
    """从 index 文件反推 data root（测试/诊断用）。"""
    return DraftIndex(Path(path).resolve().parent.parent)
