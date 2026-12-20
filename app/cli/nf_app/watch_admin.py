"""V7-05 watch 管理：编辑/删除 watch 规则（审计 activity=edited；删除归档到 watches/archive/，事件/pending/订单不动）。"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from . import watch as w
from .errors import AppError
from .io_utils import ensure_dir, write_json_atomic

EDIT_SCHEMA = "nf-watch-edit/1"
DELETE_SCHEMA = "nf-watch-delete/1"


def _edit_gate(action: str, reason: Any, by: Any, at: Any, confirm: bool) -> None:
    if not confirm:
        raise AppError("NF-WCH-006", message=f"watch {action} 会改写/移动规则文件，必须显式 --confirm",
                       fix="加 --confirm --reason <非空> --by <具名>；失败零写", path="$.confirm")
    if not w._nonempty_str(reason):
        raise AppError("NF-WCH-006", message=f"watch {action} 必须给非空 --reason", fix="加 --reason <原因>；失败零写", path="$.reason")
    if not w._nonempty_str(by):
        raise AppError("NF-WCH-006", message=f"watch {action} 必须给具名 --by", fix="加 --by <具名，如 human:alice>；失败零写", path="$.by")
    if at is not None and not w._nonempty_str(at):
        raise AppError("NF-WCH-007", message="--at 不能为空字符串", fix="省略 --at 用当前时间", path="$.at")


def edit_watch(root: Any, watch_id: Any, *, name: Any = None, action: Any = None, watches: Any = None,
               by: Any = "", reason: Any = "", at: str | None = None, confirm: bool = False) -> dict:
    root = Path(root)
    _edit_gate("edit", reason, by, at, confirm)
    doc, path = w._load_watch(root, watch_id)
    new_doc = copy.deepcopy(doc)
    changed: list[str] = []
    if name is not None:
        if not w._nonempty_str(name):
            raise AppError("NF-WCH-007", message="watch --name 必须是非空字符串", fix="给一个可读名称", path="$.name")
        nm = str(name).strip()
        if nm != doc["name"]:
            new_doc["name"] = nm
            changed.append("name")
    if action is not None:
        if action not in w.ACTIONS:
            raise AppError("NF-WCH-007", message=f"未知 action: {action!r}", fix="action 用 mark_pending 或 auto_rerun", path="$.action")
        if action != doc["action"]:
            new_doc["action"] = action
            changed.append("action")
    if watches is not None:
        specs = w.normalize_watch_items(root, watches)
        baseline: dict[str, dict] = {}
        for spec in specs:
            entry = w.snapshot_source(root, spec)
            if entry["state"] != "present":
                raise AppError("NF-WCH-005", message=f"受 watch 的 source 不存在或不可用: {entry['source']}",
                               fix="先创建/修复该输入文件、模板、数据集或订单，再 watch edit 更换 sources（失败零写）", path=f"$.watches[{entry['source']}]")
            baseline[entry["source"]] = entry
        if specs != doc["watches"] or baseline != doc["baseline"]:
            new_doc["watches"] = specs
            new_doc["baseline"] = baseline
            changed.append("watches")
            changed.append("baseline")
    if not changed:
        return {"schema": EDIT_SCHEMA, "action": "already", "watch_id": doc["id"], "changed_fields": [],
                "written": False, "idempotent": True, "watch": doc, "watch_digest": doc["watch_digest"],
                "recomputed_digest": w.watch_digest(doc), "path": str(path)}
    ts = at or w.now_iso()
    new_doc["updated_at"] = ts
    new_doc["activity"].append({"action": "edited", "at": ts, "by": str(by).strip(), "reason": str(reason).strip()})
    new_doc["watch_digest"] = w.watch_digest(new_doc)
    issues = w.validate_watch(new_doc)
    if issues:
        w._raise_issues(issues)
    with w._write_lock(w.watches_root(root) / ".write.lock"):
        write_json_atomic(path, new_doc, canonical=True)
    return {"schema": EDIT_SCHEMA, "action": "edited", "watch_id": new_doc["id"], "changed_fields": changed,
            "written": True, "idempotent": False, "watch": new_doc, "watch_digest": new_doc["watch_digest"],
            "recomputed_digest": w.watch_digest(new_doc), "path": str(path)}


def delete_watch(root: Any, watch_id: Any, *, by: Any = "", reason: Any = "", at: str | None = None,
                 confirm: bool = False) -> dict:
    root = Path(root)
    _edit_gate("delete", reason, by, at, confirm)
    doc, path = w._load_watch(root, watch_id)
    ts = at or w.now_iso()
    archive_dir = w.watches_root(root) / "archive"
    archive = archive_dir / (doc["id"] + "." + doc["watch_digest"][:8] + ".json")
    with w._write_lock(w.watches_root(root) / ".write.lock"):
        if archive.exists():
            try:
                existing = w._read_watch_file(archive)
            except AppError:
                raise AppError("NF-WCH-004", message="归档路径已存在且不是合法 watch 文件：" + str(archive),
                               fix="检查 watches/archive/ 下的冲突文件，不自动覆盖", path=str(archive))
            if existing != doc:
                raise AppError("NF-WCH-004", message="归档路径已存在且内容不同：" + str(archive),
                               fix="检查 watches/archive/ 下的冲突文件，不自动覆盖", path=str(archive))
        else:
            ensure_dir(archive_dir)
            write_json_atomic(archive, doc, canonical=True)
        try:
            path.unlink()
        except OSError as exc:
            raise AppError("NF-WCH-004", message="归档已写入但删除活动规则失败：" + str(exc)[:160],
                           fix="检查 watches/<id>.json 权限后重试 delete（幂等，不会重复归档）", path=str(path))
    return {"schema": DELETE_SCHEMA, "action": "deleted", "watch_id": doc["id"], "watch_digest": doc["watch_digest"],
            "archived_path": str(archive), "path": str(path), "deleted_at": ts, "by": str(by).strip(),
            "reason": str(reason).strip()}
