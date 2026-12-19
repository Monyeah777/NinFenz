"""V7-47 发布说明自动草稿（Release Note Draft）核心：nf-release-note/1。

读取 V7-46 真实 change set（只允许 accepted changes）自动起草 release note；
edit 由具名人类改标题/条目文字/小节标题/追加绑定 accepted change 的条目，并保留初版 `original` + history diff；
finalize 需 --confirm + 具名人类 --by + 非空 --reason，写 final/note_digest 与 receipt 并封存；
export Markdown；verify 独立重算 digest / 证据引用 / 历史回放 / 回执；stale 与 tamper fail-closed。
纯 Python；不接 Rust op / MCP / Studio。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import change_set as cs
from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict
from .errors import AppError
from .paths import schema_dir

NL = chr(10)
NOTE_SCHEMA = "nf-release-note/1"
RECEIPT_SCHEMA = "nf-release-note-receipt/1"
WRITE_SCHEMA = "nf-release-note-write-result/1"
SHOW_SCHEMA = "nf-release-note-show/1"
LIST_SCHEMA = "nf-release-note-list/1"
VERIFY_SCHEMA = "nf-release-note-verify/1"
EXPORT_SCHEMA = "nf-release-note-export/1"

NOTE_FILE = "nf-release-note.schema.json"
RECEIPT_FILE = "nf-release-note-receipt.schema.json"
WRITE_FILE = "nf-release-note-write-result.schema.json"
SHOW_FILE = "nf-release-note-show.schema.json"
LIST_FILE = "nf-release-note-list.schema.json"
VERIFY_FILE = "nf-release-note-verify.schema.json"
EXPORT_FILE = "nf-release-note-export.schema.json"
SCHEMA_FILES = (NOTE_FILE, RECEIPT_FILE, WRITE_FILE, SHOW_FILE, LIST_FILE, VERIFY_FILE, EXPORT_FILE)

NOTES_REL = "release-note/notes"
RECEIPTS_REL = "release-note/receipts"
GENERATOR = "nf-release-note"
CATEGORIES = cs.CATEGORIES
CATEGORY_HEADINGS = {
    "feat": "Added",
    "fix": "Fixed",
    "docs": "Docs",
    "refactor": "Changed",
    "perf": "Performance",
    "test": "Tests",
    "chore": "Chores",
    "build": "Build",
    "ci": "CI",
    "style": "Style",
    "revert": "Reverts",
}
PLACEHOLDERS = set(cs.PLACEHOLDERS) | {"nf-release-note", "nf-change-set"}
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,3})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")
TRAILER_RE = re.compile(r"^<!-- nf-release-note-export: digest=([0-9a-f]{64}) note=(rnd_[0-9a-f]{16}) note_digest=([0-9a-f]{64}) -->$")
MAX_DOC_BYTES = 4 * 1024 * 1024
MAX_EDIT = 4000
UNPARSEABLE = {"note_unreadable", "note_unparseable", "note_too_large", "export_unreadable", "export_unparseable"}


# --------------------------------------------------------------------------- errors / helpers
def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


def _issue(code: str, kind: str, message: str, path: str | None = None) -> dict:
    out: dict[str, Any] = {"code": code, "kind": kind, "message": message}
    if path is not None:
        out["path"] = path
    return out


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _iso_ok(value: Any) -> bool:
    if not isinstance(value, str) or not AT_RE.fullmatch(value):
        return False
    try:
        datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return False
    return True


def _norm_at(at: Any) -> str:
    if at is None:
        return _now_iso()
    if not _iso_ok(at):
        _err("NF-RLN-001", f"--at 必须是真实存在的 ISO8601（如 2026-12-19T12:30:00Z）：{at!r}")
    return str(at)


def _text(value: Any, what: str, limit: int = 1000) -> str:
    if not isinstance(value, str):
        _err("NF-RLN-001", f"{what} 必须是字符串")
    text = value.strip()
    if not text:
        _err("NF-RLN-001", f"{what} 不能为空")
    if len(text) > limit:
        _err("NF-RLN-001", f"{what} 超过 {limit} 字符上限")
    return text


def _placeholder(name: str) -> bool:
    low = name.lower()
    short = low.rsplit(":", 1)[-1].strip()
    return low in PLACEHOLDERS or short in PLACEHOLDERS


def _is_human(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    name = value.strip()
    return 1 <= len(name) <= 80 and name == value and not _placeholder(name)


def _human(by: Any, what: str) -> str:
    if not _is_human(by):
        _err("NF-RLN-001", f"{what} 必须给出具名人类（human:<name> 或具名作者；占位名/非人类拒绝）：{by!r}")
    return str(by).strip()


def _actor(by: Any) -> str:
    if by is None:
        return GENERATOR
    if not isinstance(by, str) or not by.strip() or len(by.strip()) > 80 or _placeholder(by.strip()):
        _err("NF-RLN-001", f"--by 非法（1..80 字符且不能是占位名/非人类）：{by!r}")
    return by.strip()


def default_root() -> Path:
    return cs.default_root()


def _root(root: Path | str | None) -> Path:
    return Path(root).expanduser().resolve() if root else default_root()


def _schema_path(file_name: str) -> Path:
    return schema_dir() / "release_note" / file_name


@lru_cache(maxsize=None)
def _validator(file_name: str):
    from jsonschema import Draft202012Validator

    schema = json.loads(_schema_path(file_name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _fmt_err_path(err) -> str:
    parts = [str(x) for x in err.absolute_path]
    if not parts:
        return "/"
    return "/" + "/".join(parts)


def _schema_errors(obj: Any, file_name: str) -> list[dict]:
    errs = sorted(_validator(file_name).iter_errors(obj), key=lambda e: (_fmt_err_path(e), str(e.message)))
    out: list[dict] = []
    for e in errs:
        out.append({"path": _fmt_err_path(e), "message": str(e.message)[:400]})
    return out


def _display_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _infer_root(path: Path) -> Path | None:
    p = Path(path).resolve()
    for leaf in ("notes", "exports", "receipts"):
        if p.parent.name == leaf and p.parent.parent.name == "release-note":
            return p.parents[2]
    return None


def _has_sep(ref: str) -> bool:
    return ("/" in ref) or (os.sep in ref) or ((os.altsep or "/") in ref)


def _locate_note(ref: Any, root: Path | str | None = None) -> tuple[Path, Path]:
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-RLN-001", "NOTE 不能为空：需给文件路径或 rnd_ id")
    r = ref.strip()
    root_arg = _root(root) if root else None
    base = root_arg if root_arg is not None else default_root()
    p = Path(r).expanduser()
    candidates: list[Path] = []
    if p.is_absolute():
        candidates.append(p)
    else:
        if p.is_file():
            candidates.append(p.resolve())
        if root_arg is not None:
            candidates.append(root_arg / p)
    if not _has_sep(r):
        nm = r if r.endswith(".json") else r + ".json"
        candidates.append(base / NOTES_REL / nm)
    for c in candidates:
        cc = c.expanduser().resolve()
        if cc.is_file():
            rt = root_arg if root_arg is not None else (_infer_root(cc) or default_root())
            return cc, rt
    _err("NF-RLN-002", f"找不到发布说明：{ref!r}（可给文件路径或 --root 下 release-note/notes 的 rnd_ id）")


# --------------------------------------------------------------------------- ids / evidence / auto draft
def _item_id(change_id: str, category: str, ordinal: int) -> str:
    return "rni_" + digest({"change_id": change_id, "category": category, "ordinal": ordinal})[:16]


def _section_id(category: str) -> str:
    return "sec_" + category


def _make_id(change_set: dict, title: str, version: str | None, by: str, generated_at: str) -> str:
    payload: dict[str, Any] = {"change_set": change_set, "title": title, "by": by, "generated_at": generated_at}
    if version is not None:
        payload["version"] = version
    return "rnd_" + digest(payload)[:16]


def auto_text(entry: dict) -> str:
    return entry["summary"] + "。" + entry["why"] + " 影响：" + entry["impact"]


def evidence_ref(entry: dict) -> dict:
    return {
        "change_id": entry["id"],
        "path": entry["path"],
        "kind": entry["kind"],
        "summary": entry["summary"],
        "why": entry["why"],
        "impact": entry["impact"],
        "digest": digest(entry),
    }


def _auto_sections(accepted: list[dict]) -> list[dict]:
    sections: list[dict] = []
    for category in CATEGORIES:
        entries = [e for e in accepted if e.get("category") == category]
        if not entries:
            continue
        items: list[dict] = []
        for e in entries:
            text = auto_text(e)
            items.append({
                "id": _item_id(e["id"], category, 0),
                "change_ids": [e["id"]],
                "text": text,
                "source_text": text,
                "edited": False,
                "evidence_refs": [evidence_ref(e)],
            })
        sections.append({"id": _section_id(category), "heading": CATEGORY_HEADINGS[category], "category": category, "items": items})
    return sections


def _final_digest(note: dict) -> str:
    payload: dict[str, Any] = {"title": note["title"], "sections": note["sections"]}
    if "version" in note:
        payload["version"] = note["version"]
    return digest(payload)


def _resign(note: dict) -> dict:
    note.pop("note_digest", None)
    note["note_digest"] = digest(note)
    return note


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _write_note(path: Path, note: dict) -> None:
    _write_bytes(path, canonical_bytes(note) + bytes([10]))


def _receipt_path(root: Path, note_id: str) -> Path:
    return root / RECEIPTS_REL / (note_id + ".json")


def _write_result(action: str, changed: bool, path: Path, root: Path, note: dict, receipt: dict | None = None) -> dict:
    res: dict[str, Any] = {
        "schema": WRITE_SCHEMA, "action": action, "changed": changed, "note_path": _display_path(path, root),
        "id": note["id"], "status": note["status"], "note_digest": note["note_digest"], "note": note,
        "result_digest": "",
    }
    if receipt is not None:
        res["receipt"] = receipt
    res["result_digest"] = digest({k: v for k, v in res.items() if k != "result_digest"})
    return res


def _map_cs_error(exc: AppError) -> AppError:
    code = {"NF-CHS-001": "NF-RLN-001", "NF-CHS-002": "NF-RLN-002", "NF-CHS-003": "NF-RLN-003", "NF-CHS-004": "NF-RLN-004", "NF-CHS-005": "NF-RLN-005"}.get(exc.code, exc.code)
    return AppError(code, message="变更集不可用：" + str(exc.message), path=exc.path, result=exc.result)


# --------------------------------------------------------------------------- draft
def draft_note(ref: Any, *, title: Any = None, version: Any = None, by: Any = None, at: Any = None, root: Path | str | None = None) -> dict:
    try:
        doc, _spath, rt, _item = cs._current_set(ref, root)
    except AppError as exc:
        raise _map_cs_error(exc)
    if doc.get("pending"):
        _err("NF-RLN-005", "变更集仍有未决定 pending 条目；先全部 review 再起草发布说明")
    accepted = [c for c in doc["changes"] if c.get("decision") == "accepted"]
    if not accepted:
        _err("NF-RLN-005", "变更集没有 accepted changes；拒绝起草空发布说明")
    at_ = _norm_at(at)
    by_ = _actor(by)
    title_ = _text(title if title is not None else doc["from"]["version"] + " → " + doc["to"]["version"] + " 发布说明", "--title", 120)
    version_ = None if version is None else _text(version, "--version", 80)
    cs_ref = {"id": doc["id"], "digest": doc["set_digest"]}
    id_ = _make_id(cs_ref, title_, version_, by_, at_)
    sections = _auto_sections(accepted)
    original: dict[str, Any] = {"title": title_, "sections": copy.deepcopy(sections)}
    note_body: dict[str, Any] = {"title": title_, "sections": copy.deepcopy(sections)}
    if version_ is not None:
        original["version"] = version_
        note_body["version"] = version_
    note: dict[str, Any] = {
        "schema": NOTE_SCHEMA, "id": id_, "title": title_, **({"version": version_} if version_ is not None else {}),
        "change_set": cs_ref, "status": "draft", "generated_at": at_, "by": by_,
        "original": original, "sections": sections,
        "history": [{"action": "draft", "by": by_, "at": at_, "reason": "自动起草：仅 accepted changes，按 category 分组", "accepted_count": len(accepted)}],
    }
    _resign(note)
    path = rt / NOTES_REL / (id_ + ".json")
    if path.is_file():
        try:
            existing = loads_strict(path.read_bytes())
        except (OSError, JsonParseError):
            existing = None
        if existing == note:
            return _write_result("drafted", False, path, rt, note)
        _err("NF-RLN-005", "同 id 的发布说明已存在且内容不同，拒绝覆盖：" + str(path))
    _write_note(path, note)
    return _write_result("drafted", True, path, rt, note)


# --------------------------------------------------------------------------- inspect / verify core
def _apply_diffs(state: dict, diffs: list, entry_by_id: dict[str, dict], issues: list[dict], where: str) -> None:
    for di, op in enumerate(diffs):
        p = where + "/diff/" + str(di)
        if not isinstance(op, dict):
            issues.append(_issue("history_diff_invalid", "integrity", "history diff 条目不是对象", p))
            continue
        kind = op.get("op")
        before = op.get("before")
        after = op.get("after")
        if kind == "title":
            if before != state["title"]:
                issues.append(_issue("history_replay_mismatch", "integrity", "title 编辑 before 与重放前状态不一致", p + "/before"))
            if not isinstance(after, str) or not after.strip() or len(after) > 120:
                issues.append(_issue("history_replay_mismatch", "integrity", "title 编辑 after 非法", p + "/after"))
            else:
                state["title"] = after
        elif kind == "heading":
            sec = next((s for s in state["sections"] if s["id"] == op.get("section_id")), None)
            if sec is None:
                issues.append(_issue("history_replay_mismatch", "integrity", "heading 编辑目标小节不存在", p + "/section_id"))
                continue
            if before != sec["heading"]:
                issues.append(_issue("history_replay_mismatch", "integrity", "heading 编辑 before 与重放前状态不一致", p + "/before"))
            if not isinstance(after, str) or not after.strip() or len(after) > 80:
                issues.append(_issue("history_replay_mismatch", "integrity", "heading 编辑 after 非法", p + "/after"))
            else:
                sec["heading"] = after
        elif kind == "item_text":
            target = None
            for sec in state["sections"]:
                for it in sec["items"]:
                    if it["id"] == op.get("item_id"):
                        target = it
            if target is None:
                issues.append(_issue("history_replay_mismatch", "integrity", "item_text 编辑目标条目不存在", p + "/item_id"))
                continue
            if before != target["text"]:
                issues.append(_issue("history_replay_mismatch", "integrity", "item_text 编辑 before 与重放前状态不一致", p + "/before"))
            if not isinstance(after, str) or not after.strip() or len(after) > MAX_EDIT:
                issues.append(_issue("history_replay_mismatch", "integrity", "item_text 编辑 after 非法", p + "/after"))
            else:
                target["text"] = after
                target["edited"] = after != target["source_text"]
        elif kind == "add_item":
            entry = entry_by_id.get(op.get("change_id"))
            if entry is None:
                issues.append(_issue("history_add_item_unaccepted", "integrity", "add_item 未绑定当前变更集的 accepted change", p + "/change_id"))
                continue
            category = entry.get("category")
            if after is None or not isinstance(after, str) or not after.strip() or len(after) > MAX_EDIT:
                issues.append(_issue("history_replay_mismatch", "integrity", "add_item after 文本非法", p + "/after"))
                continue
            if before is not None:
                issues.append(_issue("history_replay_mismatch", "integrity", "add_item before 必须为 null", p + "/before"))
            sec = next((s for s in state["sections"] if s["id"] == _section_id(category)), None)
            if sec is None:
                issues.append(_issue("history_replay_mismatch", "integrity", "add_item 目标 category 小节不存在", p + "/section_id"))
                continue
            ordinal = sum(1 for s in state["sections"] for it in s["items"] if it["change_ids"][0] == entry["id"])
            expected_id = _item_id(entry["id"], category, ordinal)
            if op.get("item_id") != expected_id:
                issues.append(_issue("history_replay_mismatch", "integrity", "add_item item_id 不是按 accepted change 派生", p + "/item_id"))
                continue
            if any(it["id"] == expected_id for s in state["sections"] for it in s["items"]):
                issues.append(_issue("history_replay_mismatch", "integrity", "add_item item_id 重复", p + "/item_id"))
                continue
            sec["items"].append({
                "id": expected_id, "change_ids": [entry["id"]], "text": after, "source_text": auto_text(entry),
                "edited": after != auto_text(entry), "evidence_refs": [evidence_ref(entry)],
            })
        else:
            issues.append(_issue("history_diff_invalid", "integrity", "未知 history diff op：" + repr(kind), p + "/op"))


def _check_citations(doc: dict, accepted: list[dict], issues: list[dict]) -> None:
    entry_by_id = {e["id"]: e for e in accepted}
    seen: set[str] = set()
    counts: dict[str, int] = {}
    for si, sec in enumerate(doc["sections"]):
        sp = "/sections/" + str(si)
        category = sec.get("category")
        if sec.get("id") != _section_id(category):
            issues.append(_issue("section_id_mismatch", "integrity", "section id 必须为 sec_<category>", sp + "/id"))
        for ii, it in enumerate(sec["items"]):
            ip = sp + "/items/" + str(ii)
            cid = it["change_ids"][0]
            entry = entry_by_id.get(cid)
            if entry is None:
                issues.append(_issue("citation_not_accepted", "integrity", "item 引用的 change_id 不在当前 change set 的 accepted 条目中：" + cid, ip + "/change_ids/0"))
                continue
            seen.add(cid)
            ordinal = counts.get(cid, 0)
            counts[cid] = ordinal + 1
            if it["id"] != _item_id(cid, entry["category"], ordinal):
                issues.append(_issue("item_id_mismatch", "integrity", "item id 不是由 accepted change 确定性派生", ip + "/id"))
            if category != entry.get("category"):
                issues.append(_issue("citation_category_mismatch", "integrity", "item 所在 section category 与 accepted change category 不一致", ip))
            if it["source_text"] != auto_text(entry):
                issues.append(_issue("source_text_mismatch", "integrity", "source_text 不等于由 accepted change 自动生成的初稿文字", ip + "/source_text"))
            if it["edited"] is not (it["text"] != it["source_text"]):
                issues.append(_issue("edited_flag_mismatch", "integrity", "edited 必须等于 text != source_text", ip + "/edited"))
            if it["evidence_refs"] != [evidence_ref(entry)]:
                issues.append(_issue("evidence_mismatch", "integrity", "evidence_refs 不能解析回该 accepted change 的 path/kind/summary/why/impact/digest", ip + "/evidence_refs"))
    missing = sorted(set(entry_by_id) - seen)
    if missing:
        issues.append(_issue("accepted_change_missing", "integrity", "变更集中有 accepted change 未被发布说明覆盖：" + ",".join(missing), "/sections"))


def _check_final(doc: dict, root: Path, issues: list[dict]) -> None:
    path = _receipt_path(root, doc["id"])
    if doc["status"] == "draft":
        if "final" in doc:
            issues.append(_issue("final_unexpected", "integrity", "draft 状态不应带 final 对象", "/final"))
        if path.is_file():
            issues.append(_issue("receipt_unexpected", "integrity", "draft 状态不应存在 final receipt", _display_path(path, root)))
        return
    fin = doc.get("final")
    if not isinstance(fin, dict):
        issues.append(_issue("final_missing", "integrity", "final 状态必须带 final{by,at,reason,final_digest}", "/final"))
        return
    expected = _final_digest(doc)
    if fin.get("final_digest") != expected:
        issues.append(_issue("final_digest_mismatch", "integrity", "final_digest 不复算", "/final/final_digest"))
    if not _is_human(fin.get("by")) or not _iso_ok(fin.get("at")) or not str(fin.get("reason", "")).strip():
        issues.append(_issue("final_audit_invalid", "integrity", "final 必须带具名人类 by / ISO8601 at / 非空 reason", "/final"))
    last = doc["history"][-1] if doc["history"] else None
    if not isinstance(last, dict) or last.get("action") != "finalize":
        issues.append(_issue("finalize_history_missing", "integrity", "final 状态最后一条 history 必须是 finalize", "/history"))
    elif (last.get("by"), last.get("at"), last.get("reason")) != (fin.get("by"), fin.get("at"), fin.get("reason")):
        issues.append(_issue("finalize_history_mismatch", "integrity", "history finalize 的 by/at/reason 与 final 不一致", "/history"))
    if not path.is_file():
        issues.append(_issue("receipt_missing", "integrity", "final 状态缺少 final receipt：" + _display_path(path, root), "/final"))
        return
    try:
        receipt = loads_strict(path.read_bytes())
    except (OSError, JsonParseError) as exc:
        issues.append(_issue("receipt_invalid", "integrity", "receipt 不可读/坏 JSON：" + str(exc), _display_path(path, root)))
        return
    errs = _schema_errors(receipt, RECEIPT_FILE)
    if errs:
        issues.append(_issue("receipt_schema_invalid", "integrity", "receipt schema 不符：" + errs[0]["message"], _display_path(path, root)))
        return
    body = {k: v for k, v in receipt.items() if k != "receipt_digest"}
    if receipt["receipt_digest"] != digest(body):
        issues.append(_issue("receipt_digest_mismatch", "integrity", "receipt_digest 不复算", _display_path(path, root)))
    expected_pairs = {
        "note_id": doc["id"], "change_set": doc["change_set"], "status": "final",
        "by": fin.get("by"), "at": fin.get("at"), "reason": fin.get("reason"),
        "final_digest": fin.get("final_digest"), "note_digest": doc["note_digest"],
    }
    for key, want in expected_pairs.items():
        if receipt.get(key) != want:
            issues.append(_issue("receipt_mismatch", "integrity", "receipt 字段 " + key + " 与发布说明不一致", _display_path(path, root) + "/" + key))


def _check_note(doc: dict, root: Path, issues: list[dict]) -> None:
    computed = digest({k: v for k, v in doc.items() if k != "note_digest"})
    if computed != doc["note_digest"]:
        issues.append(_issue("note_digest_mismatch", "integrity", "note_digest 不复算：存储=" + repr(doc["note_digest"]) + " 计算=" + repr(computed), "/note_digest"))
    expected_id = _make_id(doc["change_set"], doc["original"]["title"], doc["original"].get("version"), doc["by"], doc["generated_at"])
    if doc["id"] != expected_id:
        issues.append(_issue("note_id_mismatch", "integrity", "note id 不复算", "/id"))
    if doc.get("version") != doc["original"].get("version"):
        issues.append(_issue("version_mismatch", "integrity", "version 不可编辑，必须与 original.version 一致", "/version"))
    cs_id = doc["change_set"]["id"]
    cs_path = root / "change-set" / "sets" / (cs_id + ".json")
    if not cs_path.is_file():
        issues.append(_issue("change_set_missing", "stale", "发布说明绑定的变更集文件不存在：" + cs_id, "/change_set/id"))
        return
    cs_item, cs_doc = cs._inspect_set(cs_path, root)
    if cs_item["state"] == "invalid":
        first = next((i for i in cs_item["issues"] if i["kind"] == "integrity"), cs_item["issues"][0] if cs_item["issues"] else None)
        issues.append(_issue("change_set_invalid", "integrity", "绑定的变更集被篡改/结构非法：" + ((first or {}).get("message") or "invalid"), "/change_set"))
        return
    if cs_item["state"] == "stale":
        first = next((i for i in cs_item["issues"] if i["kind"] == "stale"), cs_item["issues"][0] if cs_item["issues"] else None)
        issues.append(_issue("change_set_stale", "stale", "绑定的变更集 stale（源快照已变）：" + ((first or {}).get("message") or "stale"), "/change_set"))
        return
    if cs_doc is None or cs_doc.get("set_digest") != doc["change_set"]["digest"]:
        issues.append(_issue("change_set_changed", "stale", "绑定后变更集内容已变化（set_digest 不同），旧发布说明 stale", "/change_set/digest"))
        return
    accepted = [c for c in cs_doc["changes"] if c.get("decision") == "accepted"]
    entry_by_id = {e["id"]: e for e in accepted}
    if doc["original"]["sections"] != _auto_sections(accepted):
        issues.append(_issue("auto_draft_mismatch", "integrity", "original.sections 不等于按当前 accepted changes 自动生成的初稿", "/original/sections"))
    _check_citations(doc, accepted, issues)
    # 历史回放：从不可变 original 出发逐条应用 edit diff，最终必须等于当前 title/sections
    state: dict[str, Any] = {"title": doc["original"]["title"], "sections": copy.deepcopy(doc["original"]["sections"])}
    if "version" in doc["original"]:
        state["version"] = doc["original"]["version"]
    finalize_idx: list[int] = []
    for hi, h in enumerate(doc["history"]):
        hp = "/history/" + str(hi)
        if hi == 0:
            if h.get("action") != "draft" or h.get("by") != doc["by"] or h.get("at") != doc["generated_at"] or not _iso_ok(h.get("at")):
                issues.append(_issue("history_draft_mismatch", "integrity", "history[0] 必须是与 generated_at/by 一致的 draft", hp))
            if h.get("accepted_count") != len(accepted):
                issues.append(_issue("history_draft_mismatch", "integrity", "history[0].accepted_count 与变更集 accepted 数不一致", hp + "/accepted_count"))
            continue
        action = h.get("action")
        if action == "edit":
            if not _is_human(h.get("by")) or not _iso_ok(h.get("at")) or not str(h.get("reason", "")).strip():
                issues.append(_issue("history_edit_invalid", "integrity", "edit history 必须带具名人类 by / ISO8601 at / 非空 reason", hp))
            diffs = h.get("diff")
            if not isinstance(diffs, list) or not diffs:
                issues.append(_issue("history_diff_missing", "integrity", "edit history 必须带非空 diff（before/after）", hp + "/diff"))
                continue
            _apply_diffs(state, diffs, entry_by_id, issues, hp)
        elif action == "finalize":
            finalize_idx.append(hi)
            if not _is_human(h.get("by")) or not _iso_ok(h.get("at")) or not str(h.get("reason", "")).strip():
                issues.append(_issue("finalize_history_invalid", "integrity", "finalize history 必须带具名人类 by / ISO8601 at / 非空 reason", hp))
            if hi != len(doc["history"]) - 1:
                issues.append(_issue("finalize_not_last", "integrity", "finalize 必须是最后一条 history（定稿后禁止再改）", hp))
        else:
            issues.append(_issue("history_action_invalid", "integrity", "未知 history action：" + repr(action), hp + "/action"))
    if state["title"] != doc["title"] or state["sections"] != doc["sections"]:
        issues.append(_issue("history_replay_mismatch", "integrity", "由 original 逐条重放 history diff 的结果与当前 title/sections 不一致", "/history"))
    if doc["status"] == "draft" and finalize_idx:
        issues.append(_issue("finalize_unexpected", "integrity", "draft 状态不应有 finalize history", "/history"))
    if doc["status"] == "final" and not finalize_idx:
        issues.append(_issue("finalize_missing", "integrity", "final 状态必须有一条 finalize history", "/history"))
    _check_final(doc, root, issues)


def _inspect_note(path: Path, root: Path) -> tuple[dict, dict | None]:
    item: dict[str, Any] = {"kind": "note", "path": _display_path(path, root), "id": None, "valid": False, "state": "invalid", "status": None, "note_digest": None, "export_digest": None, "issues": []}
    issues: list[dict] = item["issues"]
    raw: bytes | None = None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        issues.append(_issue("note_unreadable", "integrity", "无法读取发布说明：" + str(exc)))
    doc: Any = None
    if raw is not None:
        if len(raw) > MAX_DOC_BYTES:
            issues.append(_issue("note_too_large", "integrity", "发布说明超过 " + str(MAX_DOC_BYTES) + " 字节上限"))
        else:
            try:
                doc = loads_strict(raw)
            except JsonParseError as exc:
                issues.append(_issue("note_unparseable", "integrity", "严格解析失败：" + str(exc)))
    if doc is not None and not isinstance(doc, dict):
        issues.append(_issue("note_schema_invalid", "integrity", "发布说明根必须是对象", "/"))
    schema_ok = False
    if isinstance(doc, dict):
        if isinstance(doc.get("id"), str):
            item["id"] = doc["id"]
        if isinstance(doc.get("status"), str):
            item["status"] = doc["status"]
        if isinstance(doc.get("note_digest"), str):
            item["note_digest"] = doc["note_digest"]
        errs = _schema_errors(doc, NOTE_FILE)
        for e in errs[:30]:
            issues.append(_issue("note_schema_invalid", "integrity", e["message"], e["path"]))
        schema_ok = not errs
        if schema_ok:
            _check_note(doc, root, issues)
    integrity = any(i["kind"] == "integrity" for i in issues)
    stale = any(i["kind"] == "stale" for i in issues)
    item["valid"] = not integrity
    item["state"] = "invalid" if integrity else ("stale" if stale else "current")
    return item, (doc if isinstance(doc, dict) else None)


def _current_note(ref: Any, root: Path | str | None = None) -> tuple[dict, Path, Path, dict]:
    path, rt = _locate_note(ref, root)
    item, doc = _inspect_note(path, rt)
    if not item["valid"]:
        first = item["issues"][0] if item["issues"] else None
        code = "NF-RLN-002" if any(i["code"] in UNPARSEABLE for i in item["issues"]) else "NF-RLN-003"
        _err(code, "发布说明不可用/被篡改：" + ((first or {}).get("message") or "校验失败"), path=(first or {}).get("path"), result=item)
    if item["state"] == "stale":
        first = next((i for i in item["issues"] if i["kind"] == "stale"), item["issues"][0] if item["issues"] else None)
        _err("NF-RLN-004", "发布说明已 stale：" + ((first or {}).get("message") or "change set changed"), path=(first or {}).get("path"), result=item)
    assert doc is not None
    return doc, path, rt, item


# --------------------------------------------------------------------------- edit
def edit_note(ref: Any, *, by: Any, title: Any = None, item_id: Any = None, text: Any = None, section_id: Any = None, heading: Any = None, add_change_id: Any = None, add_text: Any = None, reason: Any = None, at: Any = None, root: Path | str | None = None) -> dict:
    doc, path, rt, _item = _current_note(ref, root)
    if doc["status"] == "final":
        _err("NF-RLN-005", "发布说明已定稿封存（status=final），禁止再编辑")
    human = _human(by, "--by")
    at_ = _norm_at(at)
    reason_ = _text(reason if reason is not None else "人工编辑", "--reason", 500)
    ops: list[tuple[str, Any]] = []
    if title is not None:
        ops.append(("title", _text(title, "--title", 120)))
    if section_id is not None or heading is not None:
        if section_id is None or heading is None:
            _err("NF-RLN-001", "--section 与 --heading 必须同时给出")
        ops.append(("heading", (str(section_id), _text(heading, "--heading", 80))))
    if item_id is not None or text is not None:
        if item_id is None or text is None:
            _err("NF-RLN-001", "--item 与 --text 必须同时给出（修改已有条目文字）")
        ops.append(("item_text", (str(item_id), _text(text, "--text", MAX_EDIT))))
    if add_change_id is not None or add_text is not None:
        if add_change_id is None or add_text is None:
            _err("NF-RLN-001", "--add-change-id 与 --add-text 必须同时给出（追加绑定 accepted change 的条目）")
        ops.append(("add_item", (str(add_change_id), _text(add_text, "--add-text", MAX_EDIT))))
    if not ops:
        _err("NF-RLN-001", "edit 至少给一个改动：--title / --item+--text / --section+--heading / --add-change-id+--add-text")
    # accepted evidence 来自当前绑定的变更集（_current_note 已保证 current 且 set_digest 一致）
    cs_doc = loads_strict((rt / "change-set" / "sets" / (doc["change_set"]["id"] + ".json")).read_bytes())
    accepted = {c["id"]: c for c in cs_doc["changes"] if c.get("decision") == "accepted"}
    state = copy.deepcopy(doc)
    diffs: list[dict] = []
    changed = False
    for kind, arg in ops:
        if kind == "title":
            if state["title"] == arg:
                continue
            diffs.append({"op": "title", "before": state["title"], "after": arg})
            state["title"] = arg
            changed = True
        elif kind == "heading":
            sid, new_heading = arg
            sec = next((s for s in state["sections"] if s["id"] == sid), None)
            if sec is None:
                _err("NF-RLN-005", "要改标题的小节不存在：" + sid)
            if sec["heading"] == new_heading:
                continue
            diffs.append({"op": "heading", "section_id": sid, "before": sec["heading"], "after": new_heading})
            sec["heading"] = new_heading
            changed = True
        elif kind == "item_text":
            iid, new_text = arg
            target = next((it for s in state["sections"] for it in s["items"] if it["id"] == iid), None)
            if target is None:
                _err("NF-RLN-005", "要改文字的条目不存在：" + iid)
            if target["text"] == new_text:
                continue
            diffs.append({"op": "item_text", "item_id": iid, "before": target["text"], "after": new_text})
            target["text"] = new_text
            target["edited"] = new_text != target["source_text"]
            changed = True
        elif kind == "add_item":
            cid, new_text = arg
            entry = accepted.get(cid)
            if entry is None:
                _err("NF-RLN-005", "不能新增无 accepted change 证据的条目：change_id 不存在、已 rejected 或仍 pending：" + cid)
            category = entry["category"]
            sec = next((s for s in state["sections"] if s["id"] == _section_id(category)), None)
            if sec is None:
                _err("NF-RLN-005", "accepted change 的 category 小节不存在：" + _section_id(category))
            ordinal = sum(1 for s in state["sections"] for it in s["items"] if it["change_ids"][0] == cid)
            iid = _item_id(cid, category, ordinal)
            auto = auto_text(entry)
            sec["items"].append({"id": iid, "change_ids": [cid], "text": new_text, "source_text": auto, "edited": new_text != auto, "evidence_refs": [evidence_ref(entry)]})
            diffs.append({"op": "add_item", "section_id": _section_id(category), "item_id": iid, "change_id": cid, "before": None, "after": new_text})
            changed = True
    if not changed:
        _err("NF-RLN-005", "edit 没有产生任何变化（零写）")
    state["history"].append({"action": "edit", "by": human, "at": at_, "reason": reason_, "diff": diffs})
    _resign(state)
    _write_note(path, state)
    return _write_result("edited", True, path, rt, state)


# --------------------------------------------------------------------------- finalize
def finalize_note(ref: Any, *, by: Any, reason: Any, confirm: bool = False, at: Any = None, root: Path | str | None = None) -> dict:
    doc, path, rt, _item = _current_note(ref, root)
    if doc["status"] == "final":
        if confirm and doc.get("final", {}).get("by") == by and doc.get("final", {}).get("reason") == (reason.strip() if isinstance(reason, str) else reason):
            receipt = loads_strict(_receipt_path(rt, doc["id"]).read_bytes())
            return _write_result("finalized", False, path, rt, doc, receipt)
        _err("NF-RLN-005", "发布说明已定稿封存（status=final），不能重复定稿或改定稿信息")
    if not confirm:
        _err("NF-RLN-005", "finalize 必须显式给出 --confirm（确认定稿并封存）")
    human = _human(by, "--by")
    if reason is None or not isinstance(reason, str) or not reason.strip():
        _err("NF-RLN-005", "finalize 必须给非空 --reason（定稿理由）")
    reason_ = _text(reason, "--reason", 500)
    at_ = _norm_at(at)
    state = copy.deepcopy(doc)
    final_digest = _final_digest(state)
    state["status"] = "final"
    state["final"] = {"by": human, "at": at_, "reason": reason_, "final_digest": final_digest}
    state["history"].append({"action": "finalize", "by": human, "at": at_, "reason": reason_})
    _resign(state)
    receipt: dict[str, Any] = {
        "schema": RECEIPT_SCHEMA, "note_id": state["id"], "change_set": state["change_set"], "status": "final",
        "by": human, "at": at_, "reason": reason_, "final_digest": final_digest, "note_digest": state["note_digest"], "receipt_digest": "",
    }
    receipt["receipt_digest"] = digest({k: v for k, v in receipt.items() if k != "receipt_digest"})
    _write_bytes(_receipt_path(rt, state["id"]), canonical_bytes(receipt) + bytes([10]))
    _write_note(path, state)
    res = _write_result("finalized", True, path, rt, state, receipt)
    return res


# --------------------------------------------------------------------------- export / markdown
def _status_label(status: str) -> str:
    return "定稿（final）" if status == "final" else "草稿（draft）"


def render_markdown(note: dict) -> str:
    lines: list[str] = []
    lines.append("# " + note["title"])
    lines.append("")
    lines.append("- 状态：" + _status_label(note["status"]))
    if "version" in note:
        lines.append("- 版本：" + note["version"])
    lines.append("- 变更集：" + note["change_set"]["id"] + "（set_digest=" + note["change_set"]["digest"] + "）")
    lines.append("- 生成：" + note["generated_at"] + " · " + note["by"])
    if note["status"] == "final" and isinstance(note.get("final"), dict):
        fin = note["final"]
        lines.append("- 定稿：" + fin["at"] + " · " + fin["by"] + " · 理由：" + fin["reason"])
    lines.append("")
    for sec in note["sections"]:
        lines.append("## " + sec["heading"] + "（" + sec["category"] + "）")
        lines.append("")
        for it in sec["items"]:
            text = it["text"].replace(chr(13), " ").replace(chr(10), " ")
            lines.append("- " + text)
            for ref in it["evidence_refs"]:
                lines.append("  - 证据：`" + ref["change_id"] + "` · `" + ref["path"] + "` · " + ref["kind"] + " · " + ref["summary"] + " · digest=" + ref["digest"])
        lines.append("")
    return NL.join(lines).rstrip(NL) + NL


def build_export(note: dict) -> dict:
    content = render_markdown(note)
    export: dict[str, Any] = {
        "schema": EXPORT_SCHEMA, "format": "md", "note_id": note["id"], "note_digest": note["note_digest"],
        "status": note["status"], "title": note["title"], "content": content,
        "content_digest": hashlib.sha256(content.encode("utf-8")).hexdigest(), "export_digest": "",
    }
    export["export_digest"] = digest({k: v for k, v in export.items() if k != "export_digest"})
    return export


def export_trailer(export: dict) -> str:
    return "<!-- nf-release-note-export: digest=" + export["export_digest"] + " note=" + export["note_id"] + " note_digest=" + export["note_digest"] + " -->"


def export_file_text(export: dict) -> str:
    return export["content"] + export_trailer(export) + NL


def export_note(ref: Any, fmt: str = "md", *, out: Any = None, root: Path | str | None = None) -> dict:
    if fmt != "md":
        _err("NF-RLN-001", "release-note export 仅支持 --format md")
    doc, _path, rt, _item = _current_note(ref, root)
    export = build_export(doc)
    if out is not None:
        if not isinstance(out, str) or not out.strip():
            _err("NF-RLN-001", "--out 不能为空")
        out_path = Path(out).expanduser()
        if not out_path.is_absolute():
            out_path = (Path.cwd() / out_path).resolve()
        _write_bytes(out_path, export_file_text(export).encode("utf-8"))
    return export


# --------------------------------------------------------------------------- verify / show / list
def _base_verify_item(kind: str, path: Path, root: Path) -> dict:
    return {"kind": kind, "path": _display_path(path, root), "id": None, "valid": False, "state": "invalid", "status": None, "note_digest": None, "export_digest": None, "issues": []}


def _finish_item_state(item: dict) -> dict:
    issues = item["issues"]
    integrity = any(i["kind"] == "integrity" for i in issues)
    stale = any(i["kind"] == "stale" for i in issues)
    item["valid"] = not integrity
    item["state"] = "invalid" if integrity else ("stale" if stale else "current")
    return item


def _verify_export(path: Path, root: Path) -> dict:
    item = _base_verify_item("export", path, root)
    issues: list[dict] = item["issues"]
    raw: bytes | None = None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        issues.append(_issue("export_unreadable", "integrity", "无法读取导出物：" + str(exc)))
    if raw is None:
        return _finish_item_state(item)
    if len(raw) > MAX_DOC_BYTES:
        issues.append(_issue("export_unparseable", "integrity", "导出物超过大小上限"))
        return _finish_item_state(item)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        issues.append(_issue("export_unparseable", "integrity", "导出物不是 UTF-8：" + str(exc)))
        return _finish_item_state(item)
    if text.startswith(chr(0xFEFF)) or chr(13) in text or not text.endswith(NL):
        issues.append(_issue("export_unparseable", "integrity", "导出 Markdown 必须 UTF-8 无 BOM + LF 且以换行结尾"))
        return _finish_item_state(item)
    lines = text.split(NL)
    if len(lines) < 2:
        issues.append(_issue("export_trailer_invalid", "integrity", "导出物缺少尾注"))
        return _finish_item_state(item)
    m = TRAILER_RE.fullmatch(lines[-2])
    if not m:
        issues.append(_issue("export_trailer_invalid", "integrity", "导出 Markdown 尾注缺失或格式非法"))
        return _finish_item_state(item)
    trailer_digest, note_id, trailer_note_digest = m.groups()
    item["id"] = note_id
    item["export_digest"] = trailer_digest
    note_path = root / NOTES_REL / (note_id + ".json")
    if not note_path.is_file():
        issues.append(_issue("export_note_missing", "stale", "导出物对应的发布说明已不存在：" + note_id))
        return _finish_item_state(item)
    ninspect, ndoc = _inspect_note(note_path, root)
    if ninspect["state"] == "invalid":
        issues.append(_issue("export_note_invalid", "integrity", "导出物对应的发布说明校验未通过"))
        return _finish_item_state(item)
    if ninspect["state"] == "stale":
        issues.append(_issue("export_note_stale", "stale", "导出物对应的发布说明已 stale"))
        return _finish_item_state(item)
    assert ndoc is not None
    item["status"] = ndoc["status"]
    item["note_digest"] = ndoc["note_digest"]
    if trailer_note_digest != ndoc["note_digest"]:
        issues.append(_issue("export_note_changed", "stale", "导出后发布说明已变化（note_digest 不同），旧导出物 stale"))
        return _finish_item_state(item)
    body = NL.join(lines[:-2]) + NL
    expected = build_export(ndoc)
    if body != expected["content"]:
        issues.append(_issue("export_content_mismatch", "integrity", "导出 Markdown 正文与按当前发布说明重算不一致"))
    if trailer_digest != expected["export_digest"]:
        issues.append(_issue("export_digest_mismatch", "integrity", "导出尾注 digest 与重算 export_digest 不一致"))
    integrity = any(i["kind"] == "integrity" for i in issues)
    stale = any(i["kind"] == "stale" for i in issues)
    item["valid"] = not integrity
    item["state"] = "invalid" if integrity else ("stale" if stale else "current")
    return item


def verify(ref: Any = None, *, export: Any = None, root: Path | str | None = None) -> dict:
    if export is not None:
        if not isinstance(export, str) or not export.strip():
            _err("NF-RLN-001", "--export 不能为空")
        p = Path(export).expanduser()
        if not p.is_absolute():
            p = Path.cwd() / p
        p = p.resolve()
        rt = _root(root) if root else (_infer_root(p) or default_root())
        items = [_verify_export(p, rt)]
        scope = "export"
    elif ref is not None:
        path, rt = _locate_note(ref, root)
        item, _doc = _inspect_note(path, rt)
        items = [item]
        scope = "note"
    else:
        rt = _root(root)
        items = []
        scope = "root"
        d = rt / NOTES_REL
        if d.is_dir():
            for p in sorted(d.glob("*.json")):
                if p.is_file():
                    it, _doc = _inspect_note(p, rt)
                    items.append(it)
    counts = {"items": len(items), "current": sum(1 for i in items if i["state"] == "current"), "invalid": sum(1 for i in items if i["state"] == "invalid"), "stale": sum(1 for i in items if i["state"] == "stale")}
    state = "invalid" if counts["invalid"] else ("stale" if counts["stale"] else "current")
    doc: dict[str, Any] = {"schema": VERIFY_SCHEMA, "scope": scope, "verified": state == "current", "state": state, "counts": counts, "items": items, "verify_digest": ""}
    doc["verify_digest"] = digest({k: v for k, v in doc.items() if k != "verify_digest"})
    return doc


def failure_code(doc: dict) -> str | None:
    if doc.get("state") == "current":
        return None
    if doc.get("state") == "stale":
        return "NF-RLN-004"
    codes = [i.get("code") for item in doc.get("items", []) for i in item.get("issues", [])]
    codes += [i.get("code") for i in doc.get("issues", [])]
    if any(c in UNPARSEABLE for c in codes):
        return "NF-RLN-002"
    return "NF-RLN-003"


def first_problem(doc: dict) -> str:
    for item in doc.get("items", []):
        for i in item.get("issues", []):
            return "[" + str(i.get("code")) + "] " + str(i.get("message"))
    return "校验未通过"


def render_note_human(note: dict) -> str:
    lines = ["发布说明 " + note["id"] + " · " + _status_label(note["status"]), "标题：" + note["title"]]
    if "version" in note:
        lines.append("版本：" + note["version"])
    lines.append("变更集：" + note["change_set"]["id"] + " · set_digest=" + note["change_set"]["digest"])
    lines.append("生成：" + note["generated_at"] + " · " + note["by"] + " · note_digest=" + note["note_digest"])
    for sec in note["sections"]:
        lines.append("")
        lines.append("## " + sec["heading"] + " [" + sec["category"] + "] " + sec["id"])
        for it in sec["items"]:
            lines.append("- [" + it["id"] + "] " + it["text"] + ("（已编辑）" if it["edited"] else "（自动初稿）"))
            for ref in it["evidence_refs"]:
                lines.append("  证据：" + ref["change_id"] + " " + ref["path"] + " " + ref["kind"] + " " + ref["summary"])
    lines.append("")
    lines.append("history:")
    for hi, h in enumerate(note["history"]):
        lines.append("  " + str(hi) + ". " + h["action"] + " by " + h["by"] + " at " + h["at"] + " reason=" + h.get("reason", ""))
    if isinstance(note.get("final"), dict):
        fin = note["final"]
        lines.append("final: by=" + fin["by"] + " at=" + fin["at"] + " reason=" + fin["reason"] + " final_digest=" + fin["final_digest"])
    return NL.join(lines)


def show_note(ref: Any, root: Path | str | None = None) -> dict:
    path, rt = _locate_note(ref, root)
    item, doc = _inspect_note(path, rt)
    schema_valid = not any(i["code"] == "note_schema_invalid" for i in item["issues"])
    usable = bool(isinstance(doc, dict) and schema_valid and isinstance(doc.get("sections"), list) and isinstance(doc.get("history"), list))
    if usable:
        assert doc is not None
        human = render_note_human(doc)
        if item["issues"]:
            human += NL + "问题 issues："
            for i in item["issues"]:
                human += NL + "  - " + i["code"] + " [" + i["kind"] + "] " + (i.get("path") or "") + " " + i["message"]
    else:
        human = "发布说明不可用 · " + item["path"] + NL + "状态：" + item["state"] + NL + "问题："
        for i in item["issues"]:
            human += NL + "  - " + i["code"] + "：" + i["message"]
    out: dict[str, Any] = {"schema": SHOW_SCHEMA, "note_path": item["path"], "id": item["id"], "state": item["state"], "verified": item["state"] == "current" and item["valid"], "note": doc if isinstance(doc, dict) else None, "issues": item["issues"], "human": human, "show_digest": ""}
    out["show_digest"] = digest({k: v for k, v in out.items() if k != "show_digest"})
    return out


def list_notes(root: Path | str | None = None) -> dict:
    rt = _root(root)
    notes: list[dict] = []
    d = rt / NOTES_REL
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            if not p.is_file():
                continue
            item, doc = _inspect_note(p, rt)
            notes.append({
                "note_path": item["path"], "id": item["id"], "title": doc.get("title") if isinstance(doc, dict) and isinstance(doc.get("title"), str) else None,
                "status": item["status"], "valid": item["valid"], "state": item["state"], "note_digest": item["note_digest"],
                "change_set_id": doc["change_set"]["id"] if isinstance(doc, dict) and isinstance(doc.get("change_set"), dict) and isinstance(doc["change_set"].get("id"), str) else None,
                "issue_codes": [i["code"] for i in item["issues"]],
            })
    counts = {"notes": len(notes), "current": sum(1 for n in notes if n["state"] == "current"), "invalid": sum(1 for n in notes if n["state"] == "invalid"), "stale": sum(1 for n in notes if n["state"] == "stale")}
    out: dict[str, Any] = {"schema": LIST_SCHEMA, "notes": notes, "counts": counts, "list_digest": ""}
    out["list_digest"] = digest({k: v for k, v in out.items() if k != "list_digest"})
    return out


def render_write(res: dict) -> str:
    lines = [
        "发布说明 " + res["action"] + " · " + ("已写入" if res["changed"] else "幂等无变化") + " · " + res["note_path"],
        "id=" + res["id"] + " status=" + res["status"] + " note_digest=" + res["note_digest"],
    ]
    if res.get("receipt"):
        lines.append("receipt_digest=" + res["receipt"]["receipt_digest"] + " final_digest=" + res["receipt"]["final_digest"])
    return NL.join(lines)


def render_verify(doc: dict) -> str:
    lines = ["release-note verify · " + doc["scope"] + " · " + doc["state"] + " · verified=" + str(doc["verified"]).lower(),
             "items=" + str(doc["counts"]["items"]) + " current=" + str(doc["counts"]["current"]) + " invalid=" + str(doc["counts"]["invalid"]) + " stale=" + str(doc["counts"]["stale"])]
    for item in doc["items"]:
        lines.append("- " + item["path"] + " · " + item["state"] + (" · " + item["id"] if item["id"] else ""))
        for i in item["issues"]:
            lines.append("    " + i["code"] + " [" + i["kind"] + "] " + (i.get("path") or "") + " " + i["message"])
    lines.append("verify_digest=" + doc["verify_digest"])
    return NL.join(lines)


def render_list(res: dict) -> str:
    lines = ["发布说明清单 · notes=" + str(res["counts"]["notes"]) + " current=" + str(res["counts"]["current"]) + " invalid=" + str(res["counts"]["invalid"]) + " stale=" + str(res["counts"]["stale"])]
    for n in res["notes"]:
        lines.append("- " + (n["id"] or "?") + " · " + str(n["status"]) + " · " + n["state"] + " · " + n["note_path"] + (" · " + ",".join(n["issue_codes"]) if n["issue_codes"] else ""))
    lines.append("list_digest=" + res["list_digest"])
    return NL.join(lines)

