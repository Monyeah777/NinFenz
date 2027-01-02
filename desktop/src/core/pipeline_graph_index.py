"""GraphSpec module identity index: canonical IDs, allowed aliases and ambiguity."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from core import json_doc
from core.models import fid_key

_MODULE_GLOBS = ("04_模块库/*/*.md", "community/*/modules/*.md")


def _module_files(root: str, parse_contract: Callable, parse_io_types: Callable) -> dict[str, dict[str, Any]]:
    """仓库模块索引：文件名即 id（全限定由类别限定补），机读契约在场则挂上。"""
    records: list[dict[str, Any]] = []
    r = Path(root)
    seen = set()
    for pat in _MODULE_GLOBS:
        for p in sorted(r.glob(pat)):
            rel = p.relative_to(r).as_posix()
            if rel in seen or p.name == "README.md":
                continue
            seen.add(rel)
            stem = p.stem.split("_", 1)[0]
            cat = p.parent.name.replace("类", "")
            rec = _module_record(p, rel, stem, cat, parse_contract, parse_io_types)
            records.append(rec)
    return _index_records(records)


class _ModuleIndex(dict[str, dict[str, Any]]):
    """Unique module keys with explicit evidence of rejected collisions."""

    def __init__(self) -> None:
        super().__init__()
        self.ambiguous: set[str] = set()


def _record_keys(rec: dict[str, Any]) -> set:
    """Canonical identity; only documented filename and core aliases."""
    mid = rec["cat_id"]
    keys = {mid, fid_key(mid)}
    path = Path(rec["path"])
    if ":" not in mid and path.parts[0] == "04_模块库":
        category = path.parent.name
        if category.endswith("类"):
            keys.add(category + ":" + mid)
    elif path.parts[0] == "community":
        # Community bare references are permitted only for actual bare stems.
        if ":" not in rec["id"] and rec["id"] == mid.rsplit(":", 1)[-1]:
            keys.add(rec["id"])
    return keys


def _index_records(records: list[dict[str, Any]]) -> _ModuleIndex:
    out = _ModuleIndex()
    by_identity: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        candidates = by_identity.setdefault(fid_key(rec["cat_id"]), [])
        if not any(old["path"] == rec["path"] for old in candidates):
            candidates.append(rec)
    for candidates in by_identity.values():
        if len(candidates) != 1:
            for rec in candidates:
                out.ambiguous.update(_record_keys(rec))
            continue
        rec = candidates[0]
        for key in sorted(_record_keys(rec)):
            if key in out and out[key]["path"] != rec["path"]:
                out.ambiguous.add(key)
            else:
                out[key] = rec
    for key in out.ambiguous:
        out.pop(key, None)
    return out


def _module_record(p: Path, rel: str, stem: str, cat: str,
                   parse_contract: Callable, parse_io_types: Callable) -> dict[str, Any]:
    """单个模块文件的索引记录（机读契约在场时挂摘要）。"""
    rec: dict[str, Any] = {"id": stem, "cat_id": f"{cat}:{stem}",
                           "path": rel, "has_contract": False,
                           "inputs": [], "outputs": [],
                           "publish": [], "subscribe": []}
    try:
        text = p.read_text(encoding="utf-8")
        parsed = parse_contract(text, "machine_contract")
        mc = parsed.get("machine_contract") if isinstance(parsed, dict) else None
        if isinstance(mc, dict):
            _apply_contract(rec, mc, text, parse_io_types)
    except OSError:  # 件不可读 ⇒ 该模块无契约摘要（跳过，不伪造）
        pass
    return rec


def _apply_contract(rec: dict[str, Any], mc: dict[str, Any], text: str, parse_io_types: Callable) -> None:
    """把机读契约摘要挂到索引记录上。"""
    rec["has_contract"] = True
    rec["inputs"] = _str_list(mc.get("inputs"))
    rec["outputs"] = _str_list(mc.get("outputs"))
    ev = mc.get("events") or {}
    rec["publish"] = _str_list(ev.get("publish"))
    rec["subscribe"] = _str_list(ev.get("subscribe"))
    if mc.get("id"):
        rec["cat_id"] = str(mc["id"])
    rec["io_types"] = parse_io_types(text) or {}


def _str_list(value) -> list[str]:
    """契约里的字符串列表字段（缺省空列表）。"""
    return [str(x) for x in (value or [])]


def _core_ids(root: str = ".") -> list[str]:
    """官方核心基座 id（registry.json modules[]）。"""
    path = Path(root) / "desktop" / "src" / "core" / "registry.json"
    try:
        reg = json_doc.load(path, dict, what=str(path))
    except (OSError, ValueError):  # 扫描失败 ⇒ 空集（下游按「无核心件」处理）
        return []
    return [str(m.get("id")) for m in (reg.get("modules") or []) if m.get("id")]


def _resolve(ref: str, index: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    ambiguous: set[str] = getattr(index, "ambiguous", set())
    if ref in ambiguous or fid_key(ref) in ambiguous:
        return None
    return index.get(ref) or index.get(fid_key(ref))
