"""V7-46 变更集（Change Set）：nf-change-set/1。

两版真实快照 nf-change-set-source/1（version + content 结构化文档）逐 JSON Pointer 差异：
added / removed / changed，精确 path + old/new + 稳定 chg_ id + 确定性 summary。
create 把差异作为待审 proposals(pending) 持久化到 <root>/change-set/sets/<chs_id>.json；
review 由具名审阅人对每条显式 accepted/rejected（记录 reviewed_by/reviewed_at/reason）；
accepted 必带 why/impact/category（Conventional Commits 风格 feat|fix|docs|refactor|perf|test|chore|build|ci|style|revert），
缺 why/impact/category 拒绝接受；rejected 保留审阅记录但永不进入导出/变更说明/检索/accepted 列表。
update 重读源核对差异并允许改标题；export 只列 accepted，JSON + Markdown 按 category 分组生成变更说明；
search 只搜 accepted（term/path/category/kind）；link-release 需显式 --confirm --by --version --release-id，记录关联并封存；
verify/show/list 重算 set_digest/id/counts/逐条 change id/summary、重算 diff、审阅/发布审计、重读源快照原始字节与 version：
tamper -> NF-CHS-003 exit3，stale -> NF-CHS-004 exit1；未决定/缺必填/未确认 -> NF-CHS-005 exit1。
只读快照本身绝不改写；摘要为本地 canonical sha256 链（非签名）。纯 Python CLI，未接 Rust op / MCP / Studio。
"""
from __future__ import annotations

import copy
import json
import os
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, JsonParseError, canonical_bytes, canonical_text, digest, loads_strict, sha256_hex
from .errors import AppError
from .paths import schema_dir

NL = chr(10)
BT = chr(96)

SET_SCHEMA = "nf-change-set/1"
SOURCE_SCHEMA = "nf-change-set-source/1"
DIFF_SCHEMA = "nf-change-set-diff/1"
WRITE_SCHEMA = "nf-change-set-write-result/1"
SHOW_SCHEMA = "nf-change-set-show/1"
LIST_SCHEMA = "nf-change-set-list/1"
SEARCH_SCHEMA = "nf-change-set-search/1"
EXPORT_SCHEMA = "nf-change-set-export/1"
EXPORT_DOC_SCHEMA = "nf-change-set-export-document/1"
VERIFY_SCHEMA = "nf-change-set-verify/1"

SOURCE_FILE = "nf-change-set-source.schema.json"
SET_FILE = "nf-change-set.schema.json"
DIFF_FILE = "nf-change-set-diff.schema.json"
WRITE_FILE = "nf-change-set-write-result.schema.json"
SHOW_FILE = "nf-change-set-show.schema.json"
LIST_FILE = "nf-change-set-list.schema.json"
SEARCH_FILE = "nf-change-set-search.schema.json"
EXPORT_FILE = "nf-change-set-export.schema.json"
VERIFY_FILE = "nf-change-set-verify.schema.json"
SCHEMA_FILES = (SOURCE_FILE, SET_FILE, DIFF_FILE, WRITE_FILE, SHOW_FILE, LIST_FILE, SEARCH_FILE, EXPORT_FILE, VERIFY_FILE)

STORE_DIR = "change-set"
SETS_REL = "change-set/sets"
SOURCES_REL = "change-set/sources"
EXPORT_MARK = "<!-- nf-change-set-export:"
TRAILER_RE = re.compile(r"^<!-- nf-change-set-export: digest=([0-9a-f]{64}) set=(chs_[0-9a-f]{16}) set_digest=([0-9a-f]{64}) -->$")
CATEGORIES = ("feat", "fix", "docs", "refactor", "perf", "test", "chore", "build", "ci", "style", "revert")
CATEGORY_LABELS = {
    "feat": "新功能", "fix": "修复", "docs": "文档", "refactor": "重构", "perf": "性能",
    "test": "测试", "chore": "维护", "build": "构建", "ci": "持续集成", "style": "样式", "revert": "回退",
}
KINDS = ("added", "removed", "changed")
DECISIONS = ("accepted", "rejected")
HISTORY_ACTIONS = ("created", "updated", "reviewed", "linked")
PLACEHOLDERS = {"ai", "agent", "bot", "system", "assistant", "anonymous", "nobody", "none", "-", "n/a", "auto"}
MAX_DOC_BYTES = 4 * 1024 * 1024
MAX_TEXT = 1000
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,3})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")

UNPARSEABLE = {"set_unreadable", "set_unparseable", "export_unreadable", "export_unparseable"}


# --------------------------------------------------------------------------- errors / small helpers
def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


def _issue(code: str, kind: str, message: str, path: str | None = None) -> dict:
    out: dict[str, Any] = {"code": code, "kind": kind, "message": message}
    if path is not None:
        out["path"] = path
    return out


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _norm_at(at: str | None) -> str:
    if at is None:
        return _now_iso()
    if not isinstance(at, str) or not AT_RE.fullmatch(at):
        _err("NF-CHS-001", f"--at 必须是 ISO8601（如 2026-12-19T12:30:00Z）：{at!r}")
    try:
        datetime.fromisoformat(at[:-1] + "+00:00" if at.endswith("Z") else at)
    except ValueError:
        _err("NF-CHS-001", f"--at 不是真实存在的 ISO8601 时间：{at!r}")
    return at


def default_root() -> Path:
    env = (os.environ.get("NFSTUDIO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        return (Path(local) / "NFStudio").resolve()
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _root(root: Path | str | None) -> Path:
    return Path(root).expanduser().resolve() if root else default_root()


def _schema_path(file_name: str) -> Path:
    return schema_dir() / "change_set" / file_name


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
        p = _fmt_err_path(e)
        if e.validator == "additionalProperties" and isinstance(e.instance, dict):
            allowed = set((e.schema or {}).get("properties", {}).keys())
            extra = sorted(k for k in e.instance if k not in allowed)
            for k in extra:
                out.append({"path": p.rstrip("/") + "/" + k, "message": str(e.message)[:400]})
        else:
            out.append({"path": p, "message": str(e.message)[:400]})
    out.sort(key=lambda x: (x["path"], x["message"]))
    return out


def _read_bytes(path: Path) -> bytes:
    try:
        data = path.read_bytes()
    except OSError as exc:
        _err("NF-CHS-002", f"无法读取文件：{path}（{exc}）", path=str(path))
    if len(data) > MAX_DOC_BYTES:
        _err("NF-CHS-001", f"文档超过 {MAX_DOC_BYTES} 字节上限：{path}", path=str(path))
    return data


def _safe_ref(ref: Any, what: str) -> str:
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-CHS-001", f"{what} 不能为空：需给文件路径或 id")
    if len(ref) > 4096 or chr(0) in ref:
        _err("NF-CHS-001", f"{what} 非法（过长或含 NUL）")
    return ref.strip()


def _text(value: Any, what: str, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str):
        _err("NF-CHS-001", f"{what} 必须是字符串")
    text = value.strip()
    if not text:
        _err("NF-CHS-001", f"{what} 不能为空")
    if len(text) > limit:
        _err("NF-CHS-001", f"{what} 超过 {limit} 字符上限")
    return text


def _human(by: Any, what: str) -> str:
    if not isinstance(by, str):
        _err("NF-CHS-001", f"{what} 必须给出具名人类（非空字符串）")
    name = by.strip()
    if not name or len(name) > 80:
        _err("NF-CHS-001", f"{what} 必须给出具名人类（1..80 字符）")
    short = name.lower().rsplit(":", 1)[-1].strip()
    if name.lower() in PLACEHOLDERS or short in PLACEHOLDERS:
        _err("NF-CHS-001", f"{what} 不能是占位名/非人类：{name!r}（需 human:<name> 或具名审阅人）")
    return name


def _actor(by: str | None, default: str) -> str:
    if by is None:
        return default
    name = by.strip() if isinstance(by, str) else by
    if not isinstance(name, str) or not name or len(name) > 80:
        _err("NF-CHS-001", f"--by 非法（1..80 字符）：{by!r}")
    short = name.lower().rsplit(":", 1)[-1].strip()
    if name.lower() in PLACEHOLDERS or short in PLACEHOLDERS:
        if name != "nf-change-set":
            _err("NF-CHS-001", f"--by 不能是占位名/非人类：{name!r}")
    return name


# --------------------------------------------------------------------------- paths
def _display_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _infer_root(path: Path) -> Path | None:
    p = Path(path).resolve()
    if p.parent.name == "sets" and p.parent.parent.name == "change-set":
        return p.parents[2]
    if p.parent.name == "exports" and p.parent.parent.name == "change-set":
        return p.parents[2]
    return None


def _has_sep(ref: str) -> bool:
    return ("/" in ref) or (os.sep in ref) or ((os.altsep or "/") in ref)


def _locate_set(ref: Any, root: Path | str | None = None) -> tuple[Path, Path]:
    r = _safe_ref(ref, "SET")
    root_arg = _root(root) if root else None
    p = Path(r).expanduser()
    candidates: list[Path] = []
    if p.is_absolute():
        candidates.append(p)
    else:
        if p.is_file():
            candidates.append(p.resolve())
        if root_arg is not None:
            candidates.append(root_arg / p)
    base = root_arg if root_arg is not None else default_root()
    if not _has_sep(r):
        nm = r if r.endswith(".json") else r + ".json"
        candidates.append(base / SETS_REL / nm)
    for c in candidates:
        cc = c.expanduser().resolve()
        if cc.is_file():
            rt = root_arg if root_arg is not None else (_infer_root(cc) or default_root())
            return cc, rt
    _err("NF-CHS-002", f"找不到变更集：{ref!r}（可给文件路径或 --root 下 change-set/sets 的 chs_ id）")


def _locate_source(ref: Any, root: Path) -> Path:
    r = _safe_ref(ref, "快照")
    p = Path(r).expanduser()
    cands: list[Path] = []
    if p.is_absolute():
        cands.append(p)
    else:
        if p.is_file():
            cands.append(p.resolve())
        cands.append(root / p)
    if not _has_sep(r):
        nm = r if r.endswith(".json") else r + ".json"
        cands.append(root / SOURCES_REL / nm)
    for c in cands:
        cc = c.expanduser().resolve()
        if cc.is_file():
            return cc
    _err("NF-CHS-002", f"找不到源快照：{ref!r}（可给文件路径或 --root 下 change-set/sources 的文件名）")


def _stored_source_path(rel: str, root: Path) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else (root / p)


def _resolve_out(out: Any) -> Path:
    r = _safe_ref(out, "--out")
    p = Path(r).expanduser()
    if not p.is_absolute():
        p = Path.cwd() / p
    return p.resolve()


# --------------------------------------------------------------------------- sources & diff
def _load_source(path: Path) -> tuple[dict, dict]:
    raw = _read_bytes(path)
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-CHS-002", f"源快照严格解析失败：{exc}", path=str(path))
    if not isinstance(doc, dict):
        _err("NF-CHS-002", f"源快照根必须是对象（{SOURCE_SCHEMA}）", path="/")
    errs = _schema_errors(doc, SOURCE_FILE)
    if errs:
        _err("NF-CHS-002", f"源快照不符合 {SOURCE_SCHEMA}：{errs[0]['path']} {errs[0]['message']}", path=errs[0]["path"])
    return doc, {"version": doc["version"], "digest": sha256_hex(raw)}


def _entry_id(path: str, kind: str, old: Any, new: Any) -> str:
    return "chg_" + digest({"path": path, "kind": kind, "old": old, "new": new})[:16]


def _make_id(frm: dict, to: dict, by: str, at: str) -> str:
    return "chs_" + digest({"from": frm, "to": to, "by": by, "at": at})[:16]


def _preview(value: Any) -> str:
    text = canonical_text(value)
    return text if len(text) <= 60 else text[:59] + chr(8230)


def _make_summary(path: str, kind: str, old: Any, new: Any) -> str:
    if kind == "added":
        return "新增 " + path + "：" + _preview(new)
    if kind == "removed":
        return "移除 " + path + "：" + _preview(old)
    return "修改 " + path + "：" + _preview(old) + " → " + _preview(new)


def _escape_token(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def _proposal(path: str, kind: str, old: Any, new: Any) -> dict:
    return {
        "id": _entry_id(path, kind, old, new),
        "path": path,
        "kind": kind,
        "old": old,
        "new": new,
        "summary": _make_summary(path, kind, old, new),
    }


def _same(a: Any, b: Any) -> bool:
    return canonical_bytes(a) == canonical_bytes(b)


def _diff_at(a: Any, b: Any, path: str, out: list) -> None:
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a.keys()) | set(b.keys())):
            child = path + "/" + _escape_token(key)
            if key not in a:
                out.append(_proposal(child, "added", None, b[key]))
            elif key not in b:
                out.append(_proposal(child, "removed", a[key], None))
            else:
                _diff_at(a[key], b[key], child, out)
        return
    if isinstance(a, list) and isinstance(b, list):
        for i in range(max(len(a), len(b))):
            child = path + "/" + str(i)
            if i >= len(a):
                out.append(_proposal(child, "added", None, b[i]))
            elif i >= len(b):
                out.append(_proposal(child, "removed", a[i], None))
            else:
                _diff_at(a[i], b[i], child, out)
        return
    if _same(a, b):
        return
    out.append(_proposal(path, "changed", a, b))


def diff_docs(old_content: dict, new_content: dict) -> list[dict]:
    out: list[dict] = []
    _diff_at(old_content, new_content, "", out)
    return out


def _counts(changes: list[dict]) -> dict:
    return {
        "added": sum(1 for c in changes if c["kind"] == "added"),
        "removed": sum(1 for c in changes if c["kind"] == "removed"),
        "changed": sum(1 for c in changes if c["kind"] == "changed"),
        "total": len(changes),
    }


def diff_sources(old_ref: Any, new_ref: Any, root: Path | str | None = None) -> dict:
    rt = _root(root)
    oldp = _locate_source(old_ref, rt)
    newp = _locate_source(new_ref, rt)
    od, om = _load_source(oldp)
    nd, nm = _load_source(newp)
    frm = {"version": om["version"], "digest": om["digest"], "path": _display_path(oldp, rt)}
    to = {"version": nm["version"], "digest": nm["digest"], "path": _display_path(newp, rt)}
    changes = diff_docs(od["content"], nd["content"])
    res = {"schema": DIFF_SCHEMA, "from": frm, "to": to, "changes": changes, "counts": _counts(changes), "diff_digest": ""}
    res["diff_digest"] = digest({k: v for k, v in res.items() if k != "diff_digest"})
    return res


# --------------------------------------------------------------------------- persistence
def _set_path(root: Path, set_id: str) -> Path:
    return root / SETS_REL / (set_id + ".json")


def _digest_of_set(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "set_digest"})


def _write_set(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(doc) + bytes([10]))


def _write_result(action: str, changed: bool, path: Path, root: Path, doc: dict) -> dict:
    res = {
        "schema": WRITE_SCHEMA,
        "action": action,
        "changed": changed,
        "set_path": _display_path(path, root),
        "id": doc["id"],
        "set_digest": doc["set_digest"],
        "set": doc,
    }
    res["result_digest"] = digest(res)
    return res


def _title(title: Any, fv: str, tv: str) -> str:
    if title is None:
        return fv + " → " + tv + " 变更集"
    return _text(title, "--title", 120)


# --------------------------------------------------------------------------- inspection / verify core
def _compare_derived(doc: dict, expected: list[dict], issues: list[dict]) -> None:
    exp = {c["id"]: c for c in expected}
    stored: dict[str, tuple[str, int, dict]] = {}
    for section in ("changes", "pending"):
        for i, e in enumerate(doc[section]):
            stored[e["id"]] = (section, i, e)
    for cid, e in exp.items():
        if cid not in stored:
            issues.append(_issue("diff_recompute_mismatch", "integrity", "重算差异含 " + e["path"] + "（" + e["kind"] + "）但集合中没有该条目", "/changes"))
            continue
        sec, i, s = stored[cid]
        if any(not _same(s[k], e[k]) for k in ("path", "kind", "old", "new", "summary")):
            issues.append(_issue("diff_recompute_mismatch", "integrity", "条目 " + cid + " 与两版重算差异不一致", "/" + sec + "/" + str(i)))
    for cid, (sec, i, s) in stored.items():
        if cid not in exp:
            issues.append(_issue("diff_recompute_mismatch", "integrity", "集合含 " + s["path"] + " 但不在两版重算差异中", "/" + sec + "/" + str(i)))


def _derive_issues(doc: dict, root: Path, issues: list[dict]) -> None:
    frm, to = doc["from"], doc["to"]
    if _make_id(frm, to, doc["by"], doc["at"]) != doc["id"]:
        issues.append(_issue("set_id_mismatch", "integrity", "id 与创建字段（from/to/by/at）复算不一致", "/id"))
    changes, pending = doc["changes"], doc["pending"]
    accepted = [c for c in changes if c["decision"] == "accepted"]
    rejected = [c for c in changes if c["decision"] == "rejected"]
    if doc["accepted_count"] != len(accepted):
        issues.append(_issue("accepted_count_mismatch", "integrity", "accepted_count 应为 " + str(len(accepted)), "/accepted_count"))
    if doc["rejected_count"] != len(rejected):
        issues.append(_issue("rejected_count_mismatch", "integrity", "rejected_count 应为 " + str(len(rejected)), "/rejected_count"))
    if doc["pending_count"] != len(pending):
        issues.append(_issue("pending_count_mismatch", "integrity", "pending_count 应为 " + str(len(pending)), "/pending_count"))
    seen_ids: dict[str, str] = {}
    seen_paths: dict[str, str] = {}
    for section in ("changes", "pending"):
        for i, c in enumerate(doc[section]):
            base = "/" + section + "/" + str(i)
            if c["id"] != _entry_id(c["path"], c["kind"], c["old"], c["new"]):
                issues.append(_issue("change_id_mismatch", "integrity", "change id 与 path/kind/old/new 复算不一致", base + "/id"))
            if c["summary"] != _make_summary(c["path"], c["kind"], c["old"], c["new"]):
                issues.append(_issue("change_summary_mismatch", "integrity", "summary 不是由 path/kind/old/new 确定性派生", base + "/summary"))
            if c["kind"] == "added" and c["old"] is not None:
                issues.append(_issue("change_kind_mismatch", "integrity", "added 条目 old 必须为 null", base + "/old"))
            if c["kind"] == "removed" and c["new"] is not None:
                issues.append(_issue("change_kind_mismatch", "integrity", "removed 条目 new 必须为 null", base + "/new"))
            if c["kind"] == "changed" and _same(c["old"], c["new"]):
                issues.append(_issue("change_kind_mismatch", "integrity", "changed 条目 old 与 new 不能相同", base + "/new"))
            if c["id"] in seen_ids:
                issues.append(_issue("change_id_duplicate", "integrity", "change id 重复：" + c["id"], base + "/id"))
            else:
                seen_ids[c["id"]] = section
            if c["path"] in seen_paths:
                issues.append(_issue("change_path_duplicate", "integrity", "change path 重复：" + c["path"], base + "/path"))
            else:
                seen_paths[c["path"]] = section
    for i, c in enumerate(changes):
        if c["decision"] == "accepted":
            for f in ("why", "impact", "category"):
                if not c.get(f):
                    issues.append(_issue("accepted_missing_field", "integrity", "accepted 条目缺必填 " + f, "/changes/" + str(i) + "/" + f))
    history = doc["history"]
    if history[0].get("action") != "created" or history[0].get("by") != doc["by"] or history[0].get("at") != doc["at"]:
        issues.append(_issue("history_created_mismatch", "integrity", "history[0] 必须是 created 且 by/at 与顶层 by/at 一致", "/history/0"))
    for i, h in enumerate(history):
        if h.get("seq") != i + 1:
            issues.append(_issue("history_sequence_mismatch", "integrity", "history[" + str(i) + "].seq 应为 " + str(i + 1), "/history/" + str(i) + "/seq"))
    reviewed_events = [h for h in history if h.get("action") == "reviewed"]
    change_by_id = {c["id"]: (i, c) for i, c in enumerate(changes)}
    used: set[str] = set()
    for h in reviewed_events:
        cid = h.get("detail")
        rec = change_by_id.get(cid)
        if rec is None:
            issues.append(_issue("review_audit_mismatch", "integrity", "history 中 reviewed 记录 " + repr(cid) + " 不在 changes 中", "/history"))
            continue
        i, c = rec
        if cid in used or h.get("by") != c["reviewed_by"] or h.get("at") != c["reviewed_at"]:
            issues.append(_issue("review_audit_mismatch", "integrity", "changes[" + str(i) + "] 的审阅记录与 history 不一致", "/changes/" + str(i)))
        used.add(cid)
    for i, c in enumerate(changes):
        if c["id"] not in used:
            issues.append(_issue("review_audit_mismatch", "integrity", "changes[" + str(i) + "] 缺 reviewed 审计记录", "/changes/" + str(i)))
    pending_ids = {c["id"] for c in pending}
    for h in reviewed_events:
        if h.get("detail") in pending_ids:
            issues.append(_issue("review_audit_mismatch", "integrity", "pending 条目 " + str(h.get("detail")) + " 不应有 reviewed 记录", "/history"))
    linked_events = [h for h in history if h.get("action") == "linked"]
    release = doc.get("release")
    if release is None:
        if linked_events:
            issues.append(_issue("release_audit_mismatch", "integrity", "未关联发布但 history 含 linked 记录", "/history"))
    else:
        if (len(linked_events) != 1 or linked_events[0].get("by") != release.get("linked_by")
                or linked_events[0].get("at") != release.get("linked_at") or linked_events[0].get("detail") != release.get("release_id")):
            issues.append(_issue("release_audit_mismatch", "integrity", "release 关联与 history linked 记录不一致", "/release"))
        if len(pending) != 0 or len(accepted) == 0:
            issues.append(_issue("release_policy_mismatch", "integrity", "已关联发布的集合必须 pending=0 且 accepted_count>=1", "/release"))
        for i, c in enumerate(accepted):
            for f in ("why", "impact", "category"):
                if not c.get(f):
                    issues.append(_issue("release_policy_mismatch", "integrity", "已关联发布的 accepted 条目缺 " + f, "/changes/" + str(i) + "/" + f))
    fresh: dict[str, dict] = {}
    ok_sides = True
    for side, meta in (("from", frm), ("to", to)):
        sp = _stored_source_path(meta["path"], root)
        try:
            raw = sp.read_bytes()
        except OSError as exc:
            issues.append(_issue("source_unavailable", "stale", side + " 源快照不可读：" + str(exc), "/" + side))
            ok_sides = False
            continue
        if len(raw) > MAX_DOC_BYTES:
            issues.append(_issue("source_unavailable", "stale", side + " 源快照超过大小上限", "/" + side))
            ok_sides = False
            continue
        if sha256_hex(raw) != meta["digest"]:
            issues.append(_issue("source_digest_stale", "stale", side + " 源快照字节摘要与登记 digest 不同（源已变化）", "/" + side + "/digest"))
            ok_sides = False
        try:
            sdoc = loads_strict(raw)
        except JsonParseError as exc:
            issues.append(_issue("source_invalid", "stale", side + " 源快照严格解析失败：" + str(exc), "/" + side))
            ok_sides = False
            continue
        if not isinstance(sdoc, dict):
            issues.append(_issue("source_invalid", "stale", side + " 源快照根必须是对象", "/" + side))
            ok_sides = False
            continue
        serrs = _schema_errors(sdoc, SOURCE_FILE)
        if serrs:
            issues.append(_issue("source_invalid", "stale", side + " 源快照不符合 " + SOURCE_SCHEMA + "：" + serrs[0]["path"] + " " + serrs[0]["message"], "/" + side))
            ok_sides = False
            continue
        if sdoc["version"] != meta["version"]:
            issues.append(_issue("source_version_stale", "stale", side + " 源快照 version 已变：登记=" + meta["version"] + " 当前=" + sdoc["version"], "/" + side + "/version"))
            ok_sides = False
        fresh[side] = sdoc["content"]
    if ok_sides and "from" in fresh and "to" in fresh:
        expected = diff_docs(fresh["from"], fresh["to"])
        _compare_derived(doc, expected, issues)


def _inspect_set(path: Path, root: Path) -> tuple[dict, dict | None]:
    item: dict[str, Any] = {"kind": "set", "path": _display_path(path, root), "id": None, "valid": False, "state": "invalid", "set_digest": None, "issues": []}
    issues: list[dict] = item["issues"]
    raw: bytes | None = None
    doc: Any = None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        issues.append(_issue("set_unreadable", "integrity", "无法读取变更集：" + str(exc)))
    if raw is not None:
        if len(raw) > MAX_DOC_BYTES:
            issues.append(_issue("set_too_large", "integrity", "变更集超过 " + str(MAX_DOC_BYTES) + " 字节上限"))
        else:
            try:
                doc = loads_strict(raw)
            except JsonParseError as exc:
                issues.append(_issue("set_unparseable", "integrity", "严格解析失败：" + str(exc)))
    if doc is not None and not isinstance(doc, dict):
        issues.append(_issue("set_schema_invalid", "integrity", "变更集根必须是对象", "/"))
    schema_ok = False
    if isinstance(doc, dict):
        errs = _schema_errors(doc, SET_FILE)
        for e in errs[:30]:
            issues.append(_issue("set_schema_invalid", "integrity", e["message"], e["path"]))
        schema_ok = not errs
        if isinstance(doc.get("id"), str):
            item["id"] = doc["id"]
        if isinstance(doc.get("set_digest"), str):
            item["set_digest"] = doc["set_digest"]
        try:
            computed = _digest_of_set(doc)
        except (CanonicalError, TypeError, ValueError):
            computed = None
        if not isinstance(doc.get("set_digest"), str) or computed != doc.get("set_digest"):
            issues.append(_issue("set_digest_mismatch", "integrity", "set_digest 不复算：存储=" + repr(doc.get("set_digest")) + " 计算=" + repr(computed), "/set_digest"))
        if schema_ok:
            _derive_issues(doc, root, issues)
    integrity = any(i["kind"] == "integrity" for i in issues)
    stale = any(i["kind"] == "stale" for i in issues)
    item["valid"] = not integrity
    item["state"] = "invalid" if integrity else ("stale" if stale else "current")
    return item, (doc if isinstance(doc, dict) else None)


def _first_issue(issues: list[dict], kind: str | None = None) -> dict | None:
    for i in issues:
        if kind is None or i["kind"] == kind:
            return i
    return None


def _current_set(ref: Any, root: Path | str | None = None) -> tuple[dict, Path, Path, dict]:
    path, rt = _locate_set(ref, root)
    item, doc = _inspect_set(path, rt)
    if not item["valid"]:
        issues = item["issues"]
        first = _first_issue(issues)
        code = "NF-CHS-002" if any(i["code"] in UNPARSEABLE for i in issues) else "NF-CHS-003"
        msg = "变更集不可用/被篡改：" + (first["message"] if first else "校验失败")
        raise AppError(code, message=msg, path=(first or {}).get("path"), result=item)
    if item["state"] == "stale":
        first = _first_issue(item["issues"], "stale")
        msg = "变更集已 stale（源快照已变化）：" + (first["message"] if first else "source stale")
        raise AppError("NF-CHS-004", message=msg, path=(first or {}).get("path"), result=item)
    assert doc is not None
    return doc, path, rt, item


# --------------------------------------------------------------------------- create / update / review / link-release
def create_set(old_ref: Any, new_ref: Any, *, title: Any = None, by: str | None = None, at: str | None = None,
               root: Path | str | None = None) -> dict:
    rt = _root(root)
    at_n = _norm_at(at)
    by_n = _actor(by, "nf-change-set")
    oldp = _locate_source(old_ref, rt)
    newp = _locate_source(new_ref, rt)
    od, om = _load_source(oldp)
    nd, nm = _load_source(newp)
    frm = {"version": om["version"], "digest": om["digest"], "path": _display_path(oldp, rt)}
    to = {"version": nm["version"], "digest": nm["digest"], "path": _display_path(newp, rt)}
    proposals = diff_docs(od["content"], nd["content"])
    if not proposals:
        _err("NF-CHS-005", "两版没有差异（" + frm["version"] + " 与 " + to["version"] + " 内容相同），拒绝创建空变更集")
    t = _title(title, frm["version"], to["version"])
    doc: dict[str, Any] = {
        "schema": SET_SCHEMA, "id": _make_id(frm, to, by_n, at_n), "title": t, "from": frm, "to": to,
        "changes": [], "pending": proposals, "accepted_count": 0, "rejected_count": 0, "pending_count": len(proposals),
        "by": by_n, "at": at_n, "history": [{"seq": 1, "action": "created", "by": by_n, "at": at_n}], "set_digest": "",
    }
    doc["set_digest"] = _digest_of_set(doc)
    path = _set_path(rt, doc["id"])
    if path.exists():
        existing: Any = None
        try:
            existing = loads_strict(path.read_bytes())
        except (OSError, JsonParseError):
            existing = None
        if existing == doc:
            return _write_result("created", False, path, rt, doc)
        _err("NF-CHS-003" if existing is None else "NF-CHS-005",
             "同 id 变更集已存在且内容不同：" + doc["id"] + "；不覆盖（可换 --title/--at 新建，或对已有集合 update/review）", path=str(path))
    _write_set(path, doc)
    return _write_result("created", True, path, rt, doc)


def update_set(ref: Any, *, title: Any = None, by: str | None = None, at: str | None = None,
               root: Path | str | None = None) -> dict:
    doc, path, rt, item = _current_set(ref, root)
    if doc.get("release") is not None:
        _err("NF-CHS-005", "变更集已关联发布（封存），拒绝 update")
    at_n = _norm_at(at)
    by_n = _actor(by, "nf-change-set")
    oldp = _stored_source_path(doc["from"]["path"], rt)
    newp = _stored_source_path(doc["to"]["path"], rt)
    od, om = _load_source(oldp)
    nd, nm = _load_source(newp)
    fresh = diff_docs(od["content"], nd["content"])
    decided = {c["id"] for c in doc["changes"]}
    existing_pending = {c["id"]: c for c in doc["pending"]}
    new_pending = [existing_pending.get(e["id"], e) for e in fresh if e["id"] not in decided]
    new_title = doc["title"] if title is None else _title(title, doc["from"]["version"], doc["to"]["version"])
    changed = (new_title != doc["title"]) or (new_pending != doc["pending"])
    if not changed:
        return _write_result("updated", False, path, rt, doc)
    newdoc = copy.deepcopy(doc)
    newdoc["title"] = new_title
    newdoc["pending"] = new_pending
    newdoc["pending_count"] = len(new_pending)
    newdoc["history"] = newdoc["history"] + [{"seq": len(newdoc["history"]) + 1, "action": "updated", "by": by_n, "at": at_n,
                                               "detail": "title" if new_title != doc["title"] else "pending"}]
    newdoc["set_digest"] = _digest_of_set(newdoc)
    _write_set(path, newdoc)
    return _write_result("updated", True, path, rt, newdoc)


def review_set(ref: Any, *, change_id: Any, decision: str, by: Any, at: str | None = None, why: Any = None,
               impact: Any = None, category: Any = None, reason: Any = None, root: Path | str | None = None) -> dict:
    doc, path, rt, item = _current_set(ref, root)
    if doc.get("release") is not None:
        _err("NF-CHS-005", "变更集已关联发布（封存），拒绝再审阅")
    decision = {"accept": "accepted", "accepted": "accepted", "reject": "rejected", "rejected": "rejected"}.get(decision, decision)
    if decision not in DECISIONS:
        _err("NF-CHS-001", "审阅决定必须是 accept 或 reject")
    by_n = _human(by, "审阅人 --by")
    at_n = _norm_at(at)
    cid = _safe_ref(change_id, "变更条目 --id")
    why_n = _text(why, "--why") if why is not None else None
    impact_n = _text(impact, "--impact") if impact is not None else None
    reason_n = _text(reason, "--reason") if reason is not None else None
    cat_n = None
    if category is not None:
        if not isinstance(category, str) or category.strip() not in CATEGORIES:
            _err("NF-CHS-001", "--category 必须是 " + "|".join(CATEGORIES) + " 之一：" + repr(category))
        cat_n = category.strip()
    if decision == "accepted":
        missing = [name for name, value in (("--why", why_n), ("--impact", impact_n), ("--category", cat_n)) if not value]
        if missing:
            _err("NF-CHS-005", "接受条目必须提供 " + "/".join(missing) + "（accepted 需写清为什么/影响/Conventional 类别）；本条未落盘")
    idx = next((i for i, e in enumerate(doc["pending"]) if e["id"] == cid), None)
    if idx is None:
        if any(c["id"] == cid for c in doc["changes"]):
            _err("NF-CHS-005", "条目 " + cid + " 已审阅（不重复覆盖）；如需改变结论请重建变更集")
        _err("NF-CHS-005", "待审列表 pending 中没有条目 " + cid)
    newdoc = copy.deepcopy(doc)
    entry = newdoc["pending"].pop(idx)
    entry["decision"] = decision
    entry["reviewed_by"] = by_n
    entry["reviewed_at"] = at_n
    if why_n is not None:
        entry["why"] = why_n
    if impact_n is not None:
        entry["impact"] = impact_n
    if cat_n is not None:
        entry["category"] = cat_n
    if reason_n is not None:
        entry["reason"] = reason_n
    newdoc["changes"].append(entry)
    newdoc["accepted_count"] = len([c for c in newdoc["changes"] if c["decision"] == "accepted"])
    newdoc["rejected_count"] = len([c for c in newdoc["changes"] if c["decision"] == "rejected"])
    newdoc["pending_count"] = len(newdoc["pending"])
    newdoc["history"].append({"seq": len(newdoc["history"]) + 1, "action": "reviewed", "by": by_n, "at": at_n, "detail": cid})
    newdoc["set_digest"] = _digest_of_set(newdoc)
    _write_set(path, newdoc)
    return _write_result("reviewed", True, path, rt, newdoc)


def link_release(ref: Any, *, version: Any, release_id: Any, by: Any, confirm: bool = False, at: str | None = None,
                 root: Path | str | None = None) -> dict:
    if not confirm:
        _err("NF-CHS-005", "link-release 必须显式给出 --confirm（确认把已审阅变更集关联到该发布记录）")
    v = _text(version, "--version", 120)
    rid = _text(release_id, "--release-id", 120)
    by_n = _human(by, "关联人 --by")
    at_n = _norm_at(at)
    doc, path, rt, item = _current_set(ref, root)
    if doc["pending_count"] or doc["pending"]:
        _err("NF-CHS-005", "仍有 " + str(len(doc["pending"])) + " 条待审差异未决定；未决定不能打包/关联发布")
    accepted = [c for c in doc["changes"] if c["decision"] == "accepted"]
    if not accepted:
        _err("NF-CHS-005", "没有被接受的变更（accepted=0），拒绝对空变更集关联发布")
    for i, c in enumerate(doc["changes"]):
        if c["decision"] == "accepted" and not (c.get("why") and c.get("impact") and c.get("category")):
            _err("NF-CHS-005", "accepted 条目 " + c["id"] + " 缺 why/impact/category，拒绝关联发布")
    rel = doc.get("release")
    if rel is not None:
        if rel.get("version") == v and rel.get("release_id") == rid and rel.get("linked_by") == by_n:
            return _write_result("linked", False, path, rt, doc)
        _err("NF-CHS-005", "变更集已关联发布 " + str(rel.get("release_id")) + "@" + str(rel.get("version")) + "，拒绝改绑（封存）")
    newdoc = copy.deepcopy(doc)
    newdoc["release"] = {"version": v, "release_id": rid, "linked_by": by_n, "linked_at": at_n}
    newdoc["history"].append({"seq": len(newdoc["history"]) + 1, "action": "linked", "by": by_n, "at": at_n, "detail": rid})
    newdoc["set_digest"] = _digest_of_set(newdoc)
    _write_set(path, newdoc)
    return _write_result("linked", True, path, rt, newdoc)


# --------------------------------------------------------------------------- export / search / link views
def _category_groups(doc: dict) -> list[dict]:
    accepted = [c for c in doc["changes"] if c["decision"] == "accepted"]
    groups: list[dict] = []
    for cat in CATEGORIES:
        items = [c for c in accepted if c.get("category") == cat]
        if not items:
            continue
        entries = []
        for c in items:
            e = {
                "id": c["id"], "path": c["path"], "kind": c["kind"], "category": c["category"], "summary": c["summary"],
                "why": c["why"], "impact": c["impact"], "reviewed_by": c["reviewed_by"], "reviewed_at": c["reviewed_at"],
            }
            if "reason" in c:
                e["reason"] = c["reason"]
            entries.append(e)
        groups.append({"category": cat, "label": CATEGORY_LABELS[cat], "entries": entries})
    return groups


def render_markdown(doc: dict, groups: list[dict]) -> str:
    total = sum(len(g["entries"]) for g in groups)
    lines = [
        "# " + doc["title"],
        "",
        "> 变更说明 · " + doc["from"]["version"] + " → " + doc["to"]["version"] + " · 变更集 " + doc["id"],
        ">",
        "> 仅列已接受的变更（accepted=" + str(total) + "）；按 Conventional 类别分组。",
        "",
    ]
    for g in groups:
        lines.append("## " + g["category"] + " · " + g["label"] + "（" + str(len(g["entries"])) + "）")
        lines.append("")
        for i, e in enumerate(g["entries"], 1):
            lines.append("### " + str(i) + ". " + e["summary"])
            lines.append("")
            lines.append("- 路径：" + BT + e["path"] + BT + "（" + e["kind"] + "）")
            lines.append("- 改了什么：" + e["summary"])
            lines.append("- 为什么：" + e["why"])
            lines.append("- 影响：" + e["impact"])
            lines.append("- 类别：" + e["category"])
            lines.append("- 审阅：" + e["reviewed_by"] + " @ " + e["reviewed_at"])
            lines.append("- 条目：" + BT + e["id"] + BT)
            lines.append("")
    return NL.join(lines).rstrip(NL) + NL


def build_export(doc: dict, fmt: str) -> dict:
    groups = _category_groups(doc)
    accepted_count = sum(len(g["entries"]) for g in groups)
    frm = {"version": doc["from"]["version"], "digest": doc["from"]["digest"]}
    to = {"version": doc["to"]["version"], "digest": doc["to"]["digest"]}
    if fmt == "md":
        content: Any = render_markdown(doc, groups)
        cbytes = content.encode("utf-8")
    else:
        content = {"schema": EXPORT_DOC_SCHEMA, "title": doc["title"], "from": frm, "to": to, "accepted_count": accepted_count, "categories": groups}
        cbytes = canonical_bytes(content)
    env: dict[str, Any] = {
        "schema": EXPORT_SCHEMA, "format": fmt, "set_id": doc["id"], "set_digest": doc["set_digest"], "title": doc["title"],
        "from": frm, "to": to, "accepted_count": accepted_count, "entry_count": accepted_count, "categories": groups,
        "content": content, "content_digest": sha256_hex(cbytes), "export_digest": "",
    }
    env["export_digest"] = digest({k: v for k, v in env.items() if k != "export_digest"})
    return env


def _markdown_file_bytes(env: dict) -> bytes:
    trailer = "<!-- nf-change-set-export: digest=" + env["export_digest"] + " set=" + env["set_id"] + " set_digest=" + env["set_digest"] + " -->"
    return (env["content"] + trailer + NL).encode("utf-8")


def export_set(ref: Any, fmt: str, *, out: Any = None, root: Path | str | None = None) -> dict:
    if fmt not in ("json", "md"):
        _err("NF-CHS-001", "--format 必须是 json 或 md：" + repr(fmt))
    doc, path, rt, item = _current_set(ref, root)
    if doc["pending_count"] or doc["pending"]:
        _err("NF-CHS-005", "仍有 " + str(len(doc["pending"])) + " 条待审差异未决定；未决定不能打包/导出")
    accepted = [c for c in doc["changes"] if c["decision"] == "accepted"]
    if not accepted:
        _err("NF-CHS-005", "没有被接受的变更（accepted=0），拒绝导出空变更说明")
    env = build_export(doc, fmt)
    if out is not None:
        out_path = _resolve_out(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        data = (canonical_bytes(env) + bytes([10])) if fmt == "json" else _markdown_file_bytes(env)
        out_path.write_bytes(data)
    return env


def search_set(ref: Any, *, term: Any = None, path: Any = None, category: Any = None, kind: Any = None,
               root: Path | str | None = None) -> dict:
    term_n = _text(term, "--term", 200) if term is not None else None
    path_n = _text(path, "--path", 200) if path is not None else None
    cat_n = None
    if category is not None:
        if not isinstance(category, str) or category.strip() not in CATEGORIES:
            _err("NF-CHS-001", "--category 必须是 " + "|".join(CATEGORIES) + " 之一：" + repr(category))
        cat_n = category.strip()
    kind_n = None
    if kind is not None:
        if kind not in KINDS:
            _err("NF-CHS-001", "--kind 必须是 " + "|".join(KINDS) + " 之一：" + repr(kind))
        kind_n = kind
    doc, sp, rt, item = _current_set(ref, root)
    accepted = [c for c in doc["changes"] if c["decision"] == "accepted"]
    matches: list[dict] = []
    for c in accepted:
        hay = NL.join([c["path"], c["summary"], c["why"], c["impact"], c["category"], canonical_text(c["old"]), canonical_text(c["new"])]).lower()
        if term_n is not None and term_n.lower() not in hay:
            continue
        if path_n is not None and path_n.lower() not in c["path"].lower():
            continue
        if cat_n is not None and c["category"] != cat_n:
            continue
        if kind_n is not None and c["kind"] != kind_n:
            continue
        m = {
            "id": c["id"], "path": c["path"], "kind": c["kind"], "category": c["category"], "summary": c["summary"],
            "why": c["why"], "impact": c["impact"], "reviewed_by": c["reviewed_by"], "reviewed_at": c["reviewed_at"],
        }
        if "reason" in c:
            m["reason"] = c["reason"]
        matches.append(m)
    res: dict[str, Any] = {
        "schema": SEARCH_SCHEMA, "set_id": doc["id"], "set_digest": doc["set_digest"],
        "query": {"term": term_n, "path": path_n, "category": cat_n, "kind": kind_n},
        "total_accepted": len(accepted), "count": len(matches), "matches": matches, "search_digest": "",
    }
    res["search_digest"] = digest({k: v for k, v in res.items() if k != "search_digest"})
    return res


# --------------------------------------------------------------------------- export artifact inspection / verify
def _inspect_export_file(path: Path, root: Path) -> dict:
    item: dict[str, Any] = {"kind": "export", "path": _display_path(path, root), "id": None, "valid": False, "state": "invalid", "set_digest": None, "issues": []}
    issues: list[dict] = item["issues"]
    raw: bytes | None = None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        issues.append(_issue("export_unreadable", "integrity", "无法读取导出物：" + str(exc)))
    if raw is None:
        return _finish_item(item)
    if len(raw) > MAX_DOC_BYTES:
        issues.append(_issue("export_too_large", "integrity", "导出物超过大小上限"))
        return _finish_item(item)
    fmt = None
    set_id = None
    stored_digest = None
    stored_set_digest = None
    content_text = None
    stored_obj = None
    text = None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    if text is not None:
        trimmed = text.rstrip()
        idx = trimmed.rfind(NL)
        last_line = trimmed[idx + 1:] if idx >= 0 else trimmed
        m = TRAILER_RE.fullmatch(last_line)
        if m is not None:
            fmt = "md"
            stored_digest = m.group(1)
            set_id = m.group(2)
            stored_set_digest = m.group(3)
            content_text = trimmed[:idx] + NL
            item["format"] = "md"
            item["export_digest"] = stored_digest
            item["id"] = set_id
            item["set_digest"] = stored_set_digest
    if fmt is None:
        try:
            obj = loads_strict(raw)
        except JsonParseError as exc:
            issues.append(_issue("export_unparseable", "integrity", "导出物既不是带尾注的 Markdown 也不是严格 JSON：" + str(exc)))
            return _finish_item(item)
        errs = _schema_errors(obj, EXPORT_FILE) if isinstance(obj, dict) else [{"path": "/", "message": "根必须是对象"}]
        if errs:
            for e in errs[:20]:
                issues.append(_issue("export_schema_invalid", "integrity", e["message"], e["path"]))
            return _finish_item(item)
        stored_obj = obj
        fmt = obj["format"]
        set_id = obj["set_id"]
        stored_digest = obj["export_digest"]
        stored_set_digest = obj["set_digest"]
        item["format"] = fmt
        item["export_digest"] = stored_digest
        item["id"] = set_id
        item["set_digest"] = stored_set_digest
        try:
            selfd = digest({k: v for k, v in stored_obj.items() if k != "export_digest"})
        except (CanonicalError, TypeError, ValueError):
            selfd = None
        if selfd != stored_digest:
            issues.append(_issue("export_digest_mismatch", "integrity", "导出 JSON 自身 export_digest 不复算", "/export_digest"))
    sp = root / SETS_REL / (set_id + ".json")
    sitem, sdoc = _inspect_set(sp, root)
    for i in sitem["issues"]:
        issues.append(dict(i))
    if sdoc is not None and sitem["valid"]:
        try:
            env = build_export(sdoc, fmt)
        except (KeyError, TypeError, ValueError):
            env = None
        if env is not None:
            if fmt == "md":
                same_content = content_text == env["content"]
            else:
                same_content = stored_obj.get("content") == env["content"]
            if stored_digest != env["export_digest"]:
                if same_content and stored_set_digest != env["set_digest"]:
                    issues.append(_issue("export_set_changed", "stale", "导出物生成后变更集已更新（set_digest 不同）；请重新导出", "/export"))
                elif not any(i["code"] == "export_digest_mismatch" for i in issues):
                    issues.append(_issue("export_digest_mismatch", "integrity", "export_digest 与按当前集合重算不一致", "/export_digest"))
            if not same_content:
                issues.append(_issue("export_recompute_mismatch", "integrity", "导出内容与按当前集合重算的 accepted-only 内容不一致", "/content"))
    return _finish_item(item)


def _finish_item(item: dict) -> dict:
    issues = item["issues"]
    integrity = any(i["kind"] == "integrity" for i in issues)
    stale = any(i["kind"] == "stale" for i in issues)
    item["valid"] = not integrity
    item["state"] = "invalid" if integrity else ("stale" if stale else "current")
    return item


def verify(ref: Any = None, *, export: Any = None, root: Path | str | None = None) -> dict:
    if export is not None:
        p = Path(_safe_ref(export, "--export")).expanduser()
        if not p.is_absolute():
            p = Path.cwd() / p
        p = p.resolve()
        rt = _root(root) if root else (_infer_root(p) or default_root())
        items = [_inspect_export_file(p, rt)]
        scope = "export"
    elif ref is not None:
        path, rt = _locate_set(ref, root)
        item, _doc = _inspect_set(path, rt)
        items = [item]
        scope = "set"
    else:
        rt = _root(root)
        items = []
        scope = "root"
        d = rt / SETS_REL
        if d.is_dir():
            for p in sorted(d.glob("*.json")):
                if p.is_file():
                    it, _doc = _inspect_set(p, rt)
                    items.append(it)
    counts = {
        "items": len(items),
        "current": sum(1 for i in items if i["state"] == "current"),
        "invalid": sum(1 for i in items if i["state"] == "invalid"),
        "stale": sum(1 for i in items if i["state"] == "stale"),
    }
    state = "invalid" if counts["invalid"] else ("stale" if counts["stale"] else "current")
    doc: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "scope": scope, "verified": state == "current", "state": state, "counts": counts,
        "items": items, "verify_digest": "",
    }
    doc["verify_digest"] = digest({k: v for k, v in doc.items() if k != "verify_digest"})
    return doc


def show_set(ref: Any, root: Path | str | None = None) -> dict:
    path, rt = _locate_set(ref, root)
    item, doc = _inspect_set(path, rt)
    schema_valid = not any(i["code"] == "set_schema_invalid" for i in item["issues"])
    usable = (isinstance(doc, dict) and schema_valid and isinstance(doc.get("changes"), list)
              and isinstance(doc.get("pending"), list) and isinstance(doc.get("history"), list))
    accepted: list[dict] = []
    rejected: list[dict] = []
    pending: list[dict] = []
    if usable:
        accepted = [c for c in doc["changes"] if isinstance(c, dict) and c.get("decision") == "accepted"]
        rejected = [c for c in doc["changes"] if isinstance(c, dict) and c.get("decision") == "rejected"]
        pending = [c for c in doc["pending"] if isinstance(c, dict)]
    release = doc.get("release") if isinstance(doc, dict) and isinstance(doc.get("release"), dict) else None
    verified = bool(item["valid"] and item["state"] == "current")
    if usable:
        human = render_show_human(doc, accepted, rejected, pending)
        if item["issues"]:
            human += NL + "问题 issues："
            for i in item["issues"]:
                human += NL + "  - " + i["code"] + " [" + i["kind"] + "] " + (i.get("path") or "") + " " + i["message"]
    else:
        human = "变更集不可用 · " + item["path"] + NL + "状态：" + item["state"] + NL + "问题："
        for i in item["issues"]:
            human += NL + "  - " + i["code"] + "：" + i["message"]
    out: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "set_path": item["path"], "id": item["id"], "state": item["state"], "verified": verified,
        "set": doc if isinstance(doc, dict) else None, "accepted": accepted, "rejected": rejected, "pending": pending,
        "accepted_count": len(accepted), "rejected_count": len(rejected), "pending_count": len(pending),
        "release": release, "issues": item["issues"], "human": human, "show_digest": "",
    }
    out["show_digest"] = digest({k: v for k, v in out.items() if k != "show_digest"})
    return out


def list_sets(root: Path | str | None = None) -> dict:
    rt = _root(root)
    rows: list[dict] = []
    d = rt / SETS_REL
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            if not p.is_file():
                continue
            item, doc = _inspect_set(p, rt)

            def _cnt(key: str):
                if isinstance(doc, dict):
                    v = doc.get(key)
                    if isinstance(v, int) and not isinstance(v, bool):
                        return v
                return None

            rows.append({
                "set_path": item["path"], "id": item["id"],
                "title": doc.get("title") if isinstance(doc, dict) and isinstance(doc.get("title"), str) else None,
                "valid": item["valid"], "state": item["state"], "set_digest": item["set_digest"],
                "accepted_count": _cnt("accepted_count"), "rejected_count": _cnt("rejected_count"), "pending_count": _cnt("pending_count"),
                "released": bool(isinstance(doc, dict) and "release" in doc),
                "issue_codes": sorted({i["code"] for i in item["issues"]}),
            })
    res: dict[str, Any] = {
        "schema": LIST_SCHEMA, "sets": rows,
        "counts": {
            "sets": len(rows), "valid": sum(1 for r in rows if r["valid"]),
            "invalid": sum(1 for r in rows if r["state"] == "invalid"), "stale": sum(1 for r in rows if r["state"] == "stale"),
        },
        "list_digest": "",
    }
    res["list_digest"] = digest({k: v for k, v in res.items() if k != "list_digest"})
    return res


# --------------------------------------------------------------------------- human rendering
def render_diff(res: dict) -> str:
    c = res["counts"]
    lines = [
        "变更集差异 · " + res["from"]["version"] + " → " + res["to"]["version"] + " · " + str(c["total"]) + " 条"
        "（新增 " + str(c["added"]) + " · 移除 " + str(c["removed"]) + " · 修改 " + str(c["changed"]) + "）",
    ]
    for ch in res["changes"]:
        lines.append("  [" + ch["kind"] + "] " + ch["path"] + " — " + ch["summary"] + " · id=" + ch["id"])
    if not res["changes"]:
        lines.append("  (无差异)")
    lines.append("diff_digest=" + res["diff_digest"])
    return NL.join(lines)


def render_write(res: dict) -> str:
    doc = res["set"]
    verb = {"created": "新建草稿", "updated": "更新", "reviewed": "审阅", "linked": "关联发布"}.get(res["action"], res["action"])
    lines = [
        "变更集" + verb + " · " + doc["id"] + " · changed=" + ("true" if res["changed"] else "false"),
        "标题：" + doc["title"],
        "版本：" + doc["from"]["version"] + " → " + doc["to"]["version"],
        "accepted=" + str(doc["accepted_count"]) + " · rejected=" + str(doc["rejected_count"]) + " · pending=" + str(doc["pending_count"]),
    ]
    for c in doc["changes"]:
        lines.append("  [" + c["decision"] + "] " + str(c.get("category", "-")) + " " + c["path"] + " — " + c["summary"])
        if c["decision"] == "accepted":
            lines.append("      why: " + c.get("why", ""))
            lines.append("      impact: " + c.get("impact", ""))
        if c.get("reason"):
            lines.append("      reason: " + c["reason"])
        lines.append("      reviewed_by=" + c["reviewed_by"] + " reviewed_at=" + c["reviewed_at"] + " id=" + c["id"])
    for c in doc["pending"]:
        lines.append("  [pending] " + c["path"] + " — " + c["summary"] + " · id=" + c["id"])
    rel = doc.get("release")
    if isinstance(rel, dict):
        lines.append("发布关联 release_id=" + rel["release_id"] + " version=" + rel["version"] + " linked_by=" + rel["linked_by"] + " linked_at=" + rel["linked_at"])
    lines.append("set_path=" + res["set_path"])
    lines.append("set_digest=" + res["set_digest"])
    lines.append("result_digest=" + res["result_digest"])
    return NL.join(lines)


def render_show_human(doc: dict, accepted: list[dict], rejected: list[dict], pending: list[dict]) -> str:
    lines = [
        "变更集 · " + doc["id"] + " · " + doc["from"]["version"] + " → " + doc["to"]["version"],
        "标题：" + doc["title"],
        "accepted=" + str(doc["accepted_count"]) + " · rejected=" + str(doc["rejected_count"]) + " · pending=" + str(doc["pending_count"]),
    ]
    rel = doc.get("release")
    if isinstance(rel, dict):
        lines.append("发布关联 release_id=" + rel["release_id"] + " · version=" + rel["version"] + " · linked_by=" + rel["linked_by"] + " · linked_at=" + rel["linked_at"])
    else:
        lines.append("发布关联 release：未关联")
    lines.append("已接受变更 accepted（进入变更说明/检索）：")
    if not accepted:
        lines.append("  (无)")
    for c in accepted:
        lines.append("  [accepted] " + str(c.get("category", "-")) + " · " + c["path"] + " · " + c["kind"] + " — " + c["summary"])
        lines.append("      why: " + str(c.get("why", "")))
        lines.append("      impact: " + str(c.get("impact", "")))
        if c.get("reason"):
            lines.append("      reason: " + str(c["reason"]))
        lines.append("      reviewed_by=" + str(c["reviewed_by"]) + " reviewed_at=" + str(c["reviewed_at"]) + " id=" + c["id"])
    lines.append("已拒绝变更 rejected（保留审阅，不进入变更说明/accepted 列表）：")
    if not rejected:
        lines.append("  (无)")
    for c in rejected:
        lines.append("  [rejected] " + c["path"] + " · " + c["kind"] + " — " + c["summary"])
        if c.get("reason"):
            lines.append("      reason: " + str(c["reason"]))
        lines.append("      reviewed_by=" + str(c["reviewed_by"]) + " reviewed_at=" + str(c["reviewed_at"]) + " id=" + c["id"])
    lines.append("待审 pending（未决定；有 pending 时不能导出/关联发布）：")
    if not pending:
        lines.append("  (无)")
    for c in pending:
        lines.append("  [pending] " + c["path"] + " · " + c["kind"] + " — " + c["summary"] + " · id=" + c["id"])
    lines.append("history（审计）：")
    for h in doc["history"]:
        lines.append("  " + str(h["seq"]) + ". " + h["action"] + " by=" + str(h["by"]) + " at=" + str(h["at"]) + ((" detail=" + h["detail"]) if h.get("detail") else ""))
    lines.append("set_digest=" + doc["set_digest"])
    return NL.join(lines)


def render_verify(doc: dict) -> str:
    c = doc["counts"]
    lines = [
        "变更集校验 · verified=" + ("true" if doc["verified"] else "false") + " · state=" + doc["state"] + " · scope=" + doc["scope"]
        + " · items=" + str(c["items"]) + " · current=" + str(c["current"]) + " · invalid=" + str(c["invalid"]) + " · stale=" + str(c["stale"]),
    ]
    for it in doc["items"]:
        lines.append("  [" + it["state"] + "] " + it["kind"] + " " + it["path"] + " id=" + str(it["id"]) + " set_digest=" + str(it["set_digest"]))
        for i in it["issues"]:
            lines.append("      - " + i["code"] + " [" + i["kind"] + "] " + (i.get("path") or "") + " " + i["message"])
    lines.append("verify_digest=" + doc["verify_digest"])
    return NL.join(lines)


def render_list(res: dict) -> str:
    c = res["counts"]
    lines = ["变更集清单 · sets=" + str(c["sets"]) + " · valid=" + str(c["valid"]) + " · invalid=" + str(c["invalid"]) + " · stale=" + str(c["stale"])]
    for r in res["sets"]:
        lines.append("  [" + r["state"] + "] " + str(r["id"]) + " · accepted=" + str(r["accepted_count"]) + " · rejected=" + str(r["rejected_count"])
                     + " · pending=" + str(r["pending_count"]) + " · released=" + ("true" if r["released"] else "false") + " · " + r["set_path"])
    lines.append("list_digest=" + res["list_digest"])
    return NL.join(lines)


def render_search(res: dict) -> str:
    lines = ["变更集检索 · set=" + res["set_id"] + " · matches=" + str(res["count"]) + " / accepted=" + str(res["total_accepted"])]
    for m in res["matches"]:
        lines.append("  [" + m["category"] + "] " + m["path"] + " · " + m["kind"] + " — " + m["summary"] + " · id=" + m["id"])
        lines.append("      why: " + m["why"])
        lines.append("      impact: " + m["impact"])
    if not res["matches"]:
        lines.append("  (无匹配)")
    lines.append("search_digest=" + res["search_digest"])
    return NL.join(lines)


def first_problem(doc: dict) -> str:
    issues = doc.get("issues")
    if issues is None:
        issues = [i for it in doc.get("items", []) for i in it.get("issues", [])]
    if not issues:
        return "校验未通过"
    i = issues[0]
    return i["code"] + " " + i["message"]


def failure_code(doc: dict) -> str | None:
    issues = doc.get("issues")
    if issues is None:
        issues = [i for it in doc.get("items", []) for i in it.get("issues", [])]
    if any(i["code"] in UNPARSEABLE for i in issues):
        return "NF-CHS-002"
    if any(i["kind"] == "integrity" for i in issues):
        return "NF-CHS-003"
    if any(i["kind"] == "stale" for i in issues):
        return "NF-CHS-004"
    if doc.get("verified"):
        return None
    return "NF-CHS-003"
