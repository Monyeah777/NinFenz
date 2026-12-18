"""V7-25 内容分叉与合并（nf-content-doc/1 + nf-content-branch/1 + 三路 merge preview/receipt/undo，纯 Python CLI/模块）。

文档（blocks：id/type/text/attrs）存在 content-docs/<doc_id>.json，每个 revision 保留在
content-docs/versions/<doc_id>/v<N>.json。支线 content-branches/<brc_id>.json 从真实基线
快照创建（base_digest + base_snapshot + working + working_digest + history），支线可 update（--confirm /
--revision 乐观锁），base/其他支线不变。merge-preview 三路 base/ours/theirs 做块/字段级合并，只读零写，
输出 changes/conflicts/auto_merges 与确定 preview_digest。merge-apply 必须 --confirm + --by + --reason +
每个冲突 path 的 choices（accept_theirs|keep_ours）；缺失/未知/非法→NF-CBM-004 零写；写入新 doc revision、
receipt（content-merges/<mrg_id>.json）并把支线标 merged；父母/基线/其他支线不改。merge-undo 恢复合并前
文档精确字节（receipt/undo 记录/归档的合并版本保留可追）；重复/过期/冲突→NF-CBM-003 零写。
verify 全量/按目标校验：tamper→NF-CBM-005，stale→NF-CBM-003，缺失→NF-CBM-002，输入非法→NF-CBM-001。
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, sha256_hex
from .errors import AppError

DOC_SCHEMA = "nf-content-doc/1"
BRANCH_SCHEMA = "nf-content-branch/1"
PREVIEW_SCHEMA = "nf-content-merge-preview/1"
RECEIPT_SCHEMA = "nf-content-merge-receipt/1"
UNDO_SCHEMA = "nf-content-merge-undo/1"
DOC_CREATE_SCHEMA = "nf-content-doc-create/1"
DOC_UPDATE_SCHEMA = "nf-content-doc-update/1"
DOC_SHOW_SCHEMA = "nf-content-doc-show/1"
BRANCH_CREATE_SCHEMA = "nf-content-branch-create/1"
BRANCH_UPDATE_SCHEMA = "nf-content-branch-update/1"
BRANCH_SHOW_SCHEMA = "nf-content-branch-show/1"
APPLY_SCHEMA = "nf-content-merge-apply/1"
UNDO_RESULT_SCHEMA = "nf-content-merge-undo-result/1"
MERGE_SHOW_SCHEMA = "nf-content-merge-show/1"
LIST_SCHEMA = "nf-content-branch-list/1"
VERIFY_SCHEMA = "nf-content-branch-verify/1"

DOCS_DIR = "content-docs"
VERSIONS_DIR = "versions"
UNDONE_DIR = "undone"
BRANCHES_DIR = "content-branches"
MERGES_DIR = "content-merges"
UNDOS_DIR = "content-merge-undos"

DOC_ID_RE = re.compile(r"^doc_[0-9a-f]{16}$")
BRANCH_ID_RE = re.compile(r"^brc_[0-9a-f]{16}$")
MERGE_ID_RE = re.compile(r"^mrg_[0-9a-f]{16}$")
BLOCK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")
ATTR_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")

BLOCK_TYPES_MAX = 32
MAX_TITLE = 200
MAX_BLOCKS = 200
MAX_TEXT = 200000
MAX_ATTRS = 16
MAX_ATTR_VALUE = 500
MAX_LABEL = 80
MAX_REASON = 300
CHOICES = ("accept_theirs", "keep_ours")
CONFLICT_KINDS = ("field", "delete_modify")
AUTO_KINDS = ("modified", "added", "removed")
AUTO_SOURCES = ("ours", "theirs", "both")
CHANGE_KINDS = ("added", "removed", "modified")
STATUSES = ("open", "merged")

DOC_KEYS = {"schema", "id", "title", "revision", "blocks", "content_digest", "doc_digest", "history"}
DOC_HISTORY_KEYS = {"revision", "content_digest", "previous_digest", "by", "at", "changed", "reason", "merge_id"}
BRANCH_KEYS = {"schema", "id", "name", "doc_id", "base_revision", "base_digest", "base_snapshot", "working",
               "working_digest", "revision", "status", "merge_id", "created_by", "created_at", "history", "branch_digest"}
BRANCH_HISTORY_KEYS = {"revision", "digest", "previous_digest", "by", "at", "changed", "reason"}
PREVIEW_KEYS = {"schema", "doc_id", "branch_id", "base_revision", "ours_revision", "theirs_revision", "base_digest",
                "ours_digest", "theirs_digest", "base_snapshot", "ours_snapshot", "theirs_snapshot", "changes",
                "conflicts", "auto_merges", "summary", "preview_digest"}
SUMMARY_KEYS = {"changes", "conflicts", "auto_merges", "resolution_required"}
CHANGE_KEYS = {"path", "block_id", "kind", "base", "ours", "theirs", "ours_changed", "theirs_changed"}
CONFLICT_KEYS = {"path", "block_id", "kind", "base", "ours", "theirs"}
AUTO_KEYS = {"path", "block_id", "kind", "source", "value"}
RECEIPT_KEYS = {"schema", "merge_id", "branch_id", "doc_id", "base_revision", "base_digest", "ours_digest",
                "theirs_digest", "result_digest", "preview_digest", "preview", "choices", "auto_merges",
                "base_snapshot", "ours_snapshot", "theirs_snapshot", "merged_doc", "previous_revision",
                "previous_doc_digest", "previous_content_digest", "previous_file_sha256", "result_doc_digest",
                "by", "at", "reason", "receipt_digest"}
UNDO_KEYS = {"schema", "merge_id", "branch_id", "doc_id", "restored_revision", "restored_doc_digest",
             "restored_content_digest", "restored_file_sha256", "undone_revision", "undone_doc_digest",
             "archived_version", "archived_file_sha256", "by", "at", "reason", "undo_digest"}

_FIX_INPUT = "按 nf content-branch --help 与 app/schema/content-branch/*.schema.json 修正输入；本次未写任何文件"
_FIX_TAMPER = "不要手改 content-docs/、content-branches/、content-merges/、content-merge-undos/ 下文件；从可信副本恢复，或重新创建/更新"
_FIX_NEST = "检查 --root 与 id；nf content-branch list / show 查看已有文档、支线与合并回执"
_FIX_STALE = "先 nf content-branch show/preview 看当前 revision 与 preview_digest 再重试；本次未写任何文件"
_MISSING = object()


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, fix=fix or _FIX_INPUT, path=path, result=result)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _valid_label(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_LABEL and v == v.strip() and not any(
        ch in v for ch in "\r\n\t\x00")


def _valid_title(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_TITLE and v == v.strip() and "\x00" not in v


def _valid_reason(v: Any) -> bool:
    if v is None:
        return True
    return isinstance(v, str) and 1 <= len(v) <= MAX_REASON and v == v.strip() and not any(
        ch in v for ch in "\r\n\t\x00")


def _valid_at(v: Any) -> bool:
    if not isinstance(v, str) or not AT_RE.fullmatch(v):
        return False
    try:
        datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _at_arg(at: Any) -> str:
    if at is None:
        return _now()
    if not _valid_at(at):
        _err("NF-CBM-001", f"--at 必须是带时区的 ISO8601 时间（如 2026-12-19T04:10:00Z），实际 {at!r}", path="$.at")
    return at


def _by_arg(by: Any, *, default: str = "user", required: bool = False) -> str:
    if by is None:
        if required:
            _err("NF-CBM-004", "必须显式给出 --by（谁批准/执行本次写入；零写）")
        by = default
    if not _valid_label(by):
        _err("NF-CBM-001", f"--by 非法（1..80 字符、首尾无空白、无控制符），实际 {by!r}", path="$.by")
    return by


def _reason_arg(reason: Any, *, required: bool = False) -> str | None:
    if reason is None or reason == "":
        if required:
            _err("NF-CBM-004", "必须显式给出 --reason（本次写入的理由；零写）")
        return None
    if not _valid_reason(reason):
        _err("NF-CBM-001", f"--reason 非法（1..{MAX_REASON} 字符、首尾无空白、无控制符），实际 {reason!r}", path="$.reason")
    return reason


# --------------------------------------------------------------------------- ids / digests

def doc_id_for(title: str, blocks: list) -> str:
    return "doc_" + digest({"kind": DOC_SCHEMA, "title": title, "blocks": blocks})[:16]


def branch_id_for(doc_id: str, base_digest: str, name: str) -> str:
    return "brc_" + digest({"kind": BRANCH_SCHEMA, "doc_id": doc_id, "base_digest": base_digest, "name": name})[:16]


def merge_id_for(branch_id: str, preview_digest: str, choices: dict) -> str:
    return "mrg_" + digest({"kind": RECEIPT_SCHEMA, "branch_id": branch_id, "preview_digest": preview_digest,
                             "choices": choices})[:16]


def content_digest(content: dict) -> str:
    return digest(content)


def doc_digest_of(rec: dict) -> str:
    return digest({k: v for k, v in rec.items() if k != "doc_digest"})


def branch_digest_of(rec: dict) -> str:
    return digest({k: v for k, v in rec.items() if k != "branch_digest"})


def preview_digest_of(rec: dict) -> str:
    return digest({k: v for k, v in rec.items() if k != "preview_digest"})


def receipt_digest_of(rec: dict) -> str:
    return digest({k: v for k, v in rec.items() if k != "receipt_digest"})


def undo_digest_of(rec: dict) -> str:
    return digest({k: v for k, v in rec.items() if k != "undo_digest"})


# --------------------------------------------------------------------------- json / files

def _no_dup_pairs(pairs):
    obj: dict = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"重复键 {k!r}")
        obj[k] = v
    return obj


def _bad_const(token: str):
    raise ValueError(f"不允许的 JSON 常量 {token}")


def _parse_json_input(text: str, *, what: str) -> Any:
    try:
        value = json.loads(text, object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
    except (ValueError, TypeError) as exc:
        _err("NF-CBM-001", f"{what} 不是合法 JSON: {exc}", result={"invalid_json": str(exc)})
    try:
        canonical_bytes(value)
    except Exception as exc:
        _err("NF-CBM-001", f"{what} 含不可 canonical 的值（浮点/非法类型）: {exc}")
    return value


def read_input_json(source: Any, *, what: str = "--file") -> Any:
    """读取 JSON 参数：- 读 stdin；以 { 或 [ 开头按内联 JSON 解析；其余为文件路径（可带 @ 前缀）。"""
    if not isinstance(source, str) or not source:
        _err("NF-CBM-001", f"{what} 不能为空")
    if source == "-":
        import sys
        return _parse_json_input(sys.stdin.read(), what=what)
    raw = source[1:] if source.startswith("@") else source
    if raw.lstrip().startswith(("{", "[")):
        return _parse_json_input(source, what=what)
    p = Path(raw).expanduser()
    if not p.is_file():
        _err("NF-CBM-001", f"{what} 文件不存在: {raw}")
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _err("NF-CBM-001", f"{what} 读取失败: {exc}")
    return _parse_json_input(text, what=what)


def _rel(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _write_new_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def _read_stored_obj(path: Path, *, what: str) -> tuple[bytes, dict]:
    if path.is_symlink() or not path.is_file():
        _err("NF-CBM-005", f"{what} 缺失或不是普通文件: {path.name}", fix=_FIX_TAMPER, result={"tamper": what})
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-CBM-005", f"{what} 读取失败: {exc}", fix=_FIX_TAMPER, result={"tamper": what})
    try:
        rec = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
    except (UnicodeDecodeError, ValueError, TypeError) as exc:
        _err("NF-CBM-005", f"{what} 不是合法 JSON: {exc}", fix=_FIX_TAMPER, result={"tamper": what})
    try:
        if canonical_bytes(rec) != raw:
            _err("NF-CBM-005", f"{what} 不是 canonical JSON 字节（可能被重写/改动）", fix=_FIX_TAMPER,
                 result={"tamper": what})
    except AppError:
        raise
    except Exception as exc:
        _err("NF-CBM-005", f"{what} 不可 canonical: {exc}", fix=_FIX_TAMPER, result={"tamper": what})
    if not isinstance(rec, dict):
        _err("NF-CBM-005", f"{what} 必须是 JSON 对象", fix=_FIX_TAMPER, result={"tamper": what})
    return raw, rec


# --------------------------------------------------------------------------- content validation

def _check_title(title: Any, *, code: str, path: str = "$.title") -> None:
    if not _valid_title(title):
        _err(code, "title 必须是非空字符串（<=200 字符、首尾无空白、无 NUL）", path=path)


def _check_blocks(blocks: Any, *, code: str, path: str = "$.blocks") -> None:
    if not isinstance(blocks, list) or not (1 <= len(blocks) <= MAX_BLOCKS):
        _err(code, f"blocks 必须是 1..{MAX_BLOCKS} 个块的数组", path=path)
    seen: set[str] = set()
    for i, b in enumerate(blocks):
        bp = f"{path}/{i}"
        if not isinstance(b, dict):
            _err(code, "block 必须是对象 {id,type,text[,attrs]}", path=bp)
        extra = set(b) - {"id", "type", "text", "attrs"}
        if extra:
            _err(code, f"block 含未知字段: {sorted(extra)}（只允许 id/type/text/attrs）", path=bp)
        missing = {"id", "type", "text"} - set(b)
        if missing:
            _err(code, f"block 缺少必填字段: {sorted(missing)}", path=bp)
        bid = b.get("id")
        if not isinstance(bid, str) or not BLOCK_ID_RE.fullmatch(bid):
            _err(code, f"block.id 非法（1..40 字符，[A-Za-z0-9_.-]，首字符字母数字）: {bid!r}", path=bp + "/id")
        if bid in seen:
            _err(code, f"block.id 重复: {bid}", path=bp + "/id")
        seen.add(bid)
        typ = b.get("type")
        if not isinstance(typ, str) or not (1 <= len(typ) <= BLOCK_TYPES_MAX) or typ != typ.strip() or any(
                ch in typ for ch in "\r\n\t\x00"):
            _err(code, f"block.type 必须是 1..{BLOCK_TYPES_MAX} 字符的无控制符字符串", path=bp + "/type")
        txt = b.get("text")
        if not isinstance(txt, str) or not (1 <= len(txt) <= MAX_TEXT) or "\x00" in txt:
            _err(code, f"block.text 必须是非空字符串（<= {MAX_TEXT} 字符、无 NUL）", path=bp + "/text")
        if "attrs" in b:
            attrs = b["attrs"]
            if not isinstance(attrs, dict) or len(attrs) > MAX_ATTRS:
                _err(code, f"block.attrs 必须是 <= {MAX_ATTRS} 个键的对象", path=bp + "/attrs")
            for k, v in attrs.items():
                if not isinstance(k, str) or not ATTR_KEY_RE.fullmatch(k):
                    _err(code, f"attrs 键非法（[a-z][a-z0-9_]{{0,31}}）: {k!r}", path=bp + "/attrs")
                if not isinstance(v, str) or len(v) > MAX_ATTR_VALUE or "\x00" in v:
                    _err(code, f"attrs.{k} 必须是无 NUL 字符串（<= {MAX_ATTR_VALUE} 字符）", path=bp + "/attrs/" + k)


def _norm_content(content: Any, *, code: str = "NF-CBM-001") -> dict:
    if not isinstance(content, dict):
        _err(code, "内容必须是对象 {title, blocks}", path="$")
    extra = set(content) - {"title", "blocks"}
    if extra:
        _err(code, f"内容含未知字段: {sorted(extra)}（只允许 title/blocks）", path="$")
    if "title" not in content or "blocks" not in content:
        _err(code, "内容必须同时含 title 与 blocks", path="$")
    _check_title(content["title"], code=code)
    blocks = content["blocks"]
    _check_blocks(blocks, code=code)
    out_blocks = []
    for b in blocks:
        nb = {"id": b["id"], "type": b["type"], "text": b["text"]}
        if "attrs" in b and b["attrs"]:
            nb["attrs"] = {k: b["attrs"][k] for k in sorted(b["attrs"])}
        out_blocks.append(nb)
    return {"title": content["title"], "blocks": out_blocks}


def _parse_patch(patch: Any) -> dict:
    if not isinstance(patch, dict) or not patch:
        _err("NF-CBM-001", "patch 必须是非空 JSON 对象，只接受 title 和/或 blocks", path="$")
    extra = set(patch) - {"title", "blocks"}
    if extra:
        _err("NF-CBM-001", f"patch 含未知字段: {sorted(extra)}（只允许 title/blocks；id/revision/history 不可直接改）", path="$")
    out: dict = {}
    if "title" in patch:
        _check_title(patch["title"], code="NF-CBM-001")
        out["title"] = patch["title"]
    if "blocks" in patch:
        _check_blocks(patch["blocks"], code="NF-CBM-001")
        out["blocks"] = patch["blocks"]
    return out


def _content_from_doc(rec: dict) -> dict:
    return {"title": rec["title"], "blocks": rec["blocks"]}


def _apply_patch(content: dict, patch: dict) -> dict:
    new = {"title": patch.get("title", content["title"]), "blocks": patch.get("blocks", content["blocks"])}
    return _norm_content(new, code="NF-CBM-001")


# --------------------------------------------------------------------------- leaf diff helpers

def _block_fields(block: dict | None) -> dict:
    if block is None:
        return {}
    out: dict = {"type": block["type"], "text": block["text"]}
    for k, v in (block.get("attrs") or {}).items():
        out["attrs/" + k] = v
    return out


def _jval(v: Any) -> Any:
    return None if v is _MISSING else v


def _block_from_fields(bid: str, fields: dict) -> dict | None:
    typ = fields.get("type", _MISSING)
    text = fields.get("text", _MISSING)
    if typ is _MISSING or text is _MISSING:
        return None
    b = {"id": bid, "type": typ, "text": text}
    attrs = {k[len("attrs/"):]: v for k, v in fields.items() if k.startswith("attrs/") and v is not _MISSING}
    if attrs:
        b["attrs"] = {k: attrs[k] for k in sorted(attrs)}
    return b


def _diff_paths(old: dict, new: dict) -> list[str]:
    """两个 content 之间的字段/块级路径差（用于 history.changed）。"""
    paths: list[str] = []
    if old["title"] != new["title"]:
        paths.append("title")
    ob = {b["id"]: b for b in old["blocks"]}
    nb = {b["id"]: b for b in new["blocks"]}
    for bid in ob:
        if bid not in nb:
            paths.append("blocks/" + bid)
    for bid in nb:
        if bid not in ob:
            paths.append("blocks/" + bid)
            continue
        of, nf = _block_fields(ob[bid]), _block_fields(nb[bid])
        for f in sorted(set(of) | set(nf)):
            if of.get(f, _MISSING) != nf.get(f, _MISSING):
                paths.append("blocks/" + bid + "/" + f)
    return sorted(paths)


def _content_equal(a: dict, b: dict) -> bool:
    return canonical_bytes(a) == canonical_bytes(b)


# --------------------------------------------------------------------------- record validators

def _check_doc_history(history: Any, revision: Any, *, code: str) -> None:
    if not _is_int(revision) or revision < 1:
        _err(code, "revision 必须是 >=1 整数", path="$.revision")
    if not isinstance(history, list) or len(history) != revision:
        _err(code, f"history 长度必须等于 revision {revision}", path="$.history")
    for i, h in enumerate(history):
        hp = f"$.history/{i}"
        if not isinstance(h, dict) or set(h) != DOC_HISTORY_KEYS:
            _err(code, "history 条目字段不完整/有未知字段", path=hp)
        if h["revision"] != i + 1 or not _is_int(h["revision"]):
            _err(code, "history.revision 必须逐项为 1..N", path=hp + "/revision")
        if not _hex64(h["content_digest"]):
            _err(code, "history.content_digest 必须是 64 位小写 hex", path=hp)
        if i == 0:
            if h["previous_digest"] is not None:
                _err(code, "第 1 条 history.previous_digest 必须为 null", path=hp + "/previous_digest")
        elif not _hex64(h["previous_digest"]):
            _err(code, "history.previous_digest 必须是 64 位小写 hex", path=hp + "/previous_digest")
        if not _valid_label(h["by"]) or not _valid_at(h["at"]) or not _valid_reason(h["reason"]):
            _err(code, "history 的 by/at/reason 非法", path=hp)
        if not isinstance(h["changed"], list) or not all(isinstance(x, str) and x for x in h["changed"]):
            _err(code, "history.changed 必须是字符串数组", path=hp + "/changed")
        if h["merge_id"] is not None and not (isinstance(h["merge_id"], str) and MERGE_ID_RE.fullmatch(h["merge_id"])):
            _err(code, "history.merge_id 必须是 null 或 mrg_<16hex>", path=hp + "/merge_id")


def _check_doc_record(rec: Any, *, code: str, expected_id: str | None = None, expected_revision: int | None = None) -> None:
    if not isinstance(rec, dict) or set(rec) != DOC_KEYS:
        _err(code, "doc 记录字段不完整/有未知字段（closed）", path="$")
    if rec["schema"] != DOC_SCHEMA:
        _err(code, f"doc.schema 必须为 {DOC_SCHEMA}", path="$.schema")
    if not isinstance(rec["id"], str) or not DOC_ID_RE.fullmatch(rec["id"]):
        _err(code, "doc.id 必须是 doc_<16hex>", path="$.id")
    if expected_id is not None and rec["id"] != expected_id:
        _err(code, "doc.id 与文件名不一致", path="$.id")
    _check_doc_history(rec["history"], rec["revision"], code=code)
    if expected_revision is not None and rec["revision"] != expected_revision:
        _err(code, "doc.revision 与版本文件不一致", path="$.revision")
    content = {"title": rec["title"], "blocks": rec["blocks"]}
    norm = _norm_content(content, code=code)
    if rec["content_digest"] != content_digest(norm):
        _err(code, "doc.content_digest 与 title/blocks 不符", path="$.content_digest")
    last = rec["history"][-1]
    if last["content_digest"] != rec["content_digest"]:
        _err(code, "doc.history 末条 content_digest 与当前不符", path="$.history")
    if rec["doc_digest"] != doc_digest_of(rec):
        _err(code, "doc.doc_digest 复算不符（记录被改）", path="$.doc_digest")


def _check_branch_record(rec: Any, *, code: str) -> None:
    if not isinstance(rec, dict) or set(rec) != BRANCH_KEYS:
        _err(code, "branch 记录字段不完整/有未知字段（closed）", path="$")
    if rec["schema"] != BRANCH_SCHEMA:
        _err(code, f"branch.schema 必须为 {BRANCH_SCHEMA}", path="$.schema")
    if not isinstance(rec["id"], str) or not BRANCH_ID_RE.fullmatch(rec["id"]):
        _err(code, "branch.id 必须是 brc_<16hex>", path="$.id")
    if not _valid_label(rec["name"]) or not isinstance(rec["doc_id"], str) or not DOC_ID_RE.fullmatch(rec["doc_id"]):
        _err(code, "branch.name/doc_id 非法", path="$.doc_id")
    if not _is_int(rec["base_revision"]) or rec["base_revision"] < 1:
        _err(code, "branch.base_revision 必须是 >=1 整数", path="$.base_revision")
    base = _norm_content(rec["base_snapshot"], code=code)
    if rec["base_digest"] != content_digest(base):
        _err(code, "branch.base_digest 与 base_snapshot 不符", path="$.base_digest")
    if canonical_bytes(base) != canonical_bytes(rec["base_snapshot"]):
        _err(code, "branch.base_snapshot 未规范化", path="$.base_snapshot")
    working = _norm_content(rec["working"], code=code)
    if canonical_bytes(working) != canonical_bytes(rec["working"]):
        _err(code, "branch.working 未规范化", path="$.working")
    if rec["working_digest"] != content_digest(working):
        _err(code, "branch.working_digest 与 working 不符", path="$.working_digest")
    if not _is_int(rec["revision"]) or rec["revision"] < 1 or not isinstance(rec["history"], list) or len(rec["history"]) != rec["revision"]:
        _err(code, "branch.revision/history 长度不一致", path="$.history")
    for i, h in enumerate(rec["history"]):
        hp = f"$.history/{i}"
        if not isinstance(h, dict) or set(h) != BRANCH_HISTORY_KEYS:
            _err(code, "branch history 条目字段不完整/有未知字段", path=hp)
        if h["revision"] != i + 1 or not _is_int(h["revision"]):
            _err(code, "branch history.revision 必须逐项为 1..N", path=hp + "/revision")
        if not _hex64(h["digest"]):
            _err(code, "branch history.digest 必须是 64 位小写 hex", path=hp + "/digest")
        if i == 0:
            if h["previous_digest"] is not None:
                _err(code, "branch 第 1 条 history.previous_digest 必须为 null", path=hp + "/previous_digest")
        elif h["previous_digest"] != rec["history"][i - 1]["digest"]:
            _err(code, "branch history 链断", path=hp + "/previous_digest")
        if not _valid_label(h["by"]) or not _valid_at(h["at"]) or not _valid_reason(h["reason"]):
            _err(code, "branch history 的 by/at/reason 非法", path=hp)
        if not isinstance(h["changed"], list) or not all(isinstance(x, str) and x for x in h["changed"]):
            _err(code, "branch history.changed 必须是字符串数组", path=hp + "/changed")
    if rec["history"][-1]["digest"] != rec["working_digest"]:
        _err(code, "branch history 末条 digest 与 working_digest 不符", path="$.working_digest")
    if rec["status"] not in STATUSES:
        _err(code, f"branch.status 必须是 {STATUSES}", path="$.status")
    if rec["status"] == "open" and rec["merge_id"] is not None:
        _err(code, "open 支线的 merge_id 必须为 null", path="$.merge_id")
    if rec["status"] == "merged" and not (isinstance(rec["merge_id"], str) and MERGE_ID_RE.fullmatch(rec["merge_id"])):
        _err(code, "merged 支线必须有 mrg_<16hex> merge_id", path="$.merge_id")
    if not _valid_label(rec["created_by"]) or not _valid_at(rec["created_at"]):
        _err(code, "branch.created_by/created_at 非法", path="$.created_at")
    if rec["branch_digest"] != branch_digest_of(rec):
        _err(code, "branch.branch_digest 复算不符（记录被改）", path="$.branch_digest")


def _check_change_list(items: Any, *, code: str, what: str) -> list[dict]:
    if not isinstance(items, list):
        _err(code, f"{what} 必须是数组")
    out = []
    for i, c in enumerate(items):
        if not isinstance(c, dict) or set(c) != CHANGE_KEYS:
            _err(code, f"{what}[{i}] 字段不完整/有未知字段")
        if not isinstance(c["path"], str) or not c["path"] or c["kind"] not in CHANGE_KINDS:
            _err(code, f"{what}[{i}] path/kind 非法")
        if not isinstance(c["ours_changed"], bool) or not isinstance(c["theirs_changed"], bool):
            _err(code, f"{what}[{i}] ours_changed/theirs_changed 必须是 bool")
        out.append(c)
    return out


def _check_preview_fields(obj: Any, *, code: str) -> None:
    if not isinstance(obj, dict) or set(obj) != PREVIEW_KEYS:
        _err(code, "merge preview 字段不完整/有未知字段（closed）", path="$")
    if obj["schema"] != PREVIEW_SCHEMA:
        _err(code, f"preview.schema 必须为 {PREVIEW_SCHEMA}", path="$.schema")
    base = _norm_content(obj["base_snapshot"], code=code)
    ours = _norm_content(obj["ours_snapshot"], code=code)
    theirs = _norm_content(obj["theirs_snapshot"], code=code)
    for name, snap, digest_value in (("base_snapshot", base, obj["base_digest"]), ("ours_snapshot", ours, obj["ours_digest"]),
                                       ("theirs_snapshot", theirs, obj["theirs_digest"])):
        if canonical_bytes(snap) != canonical_bytes(obj[name]):
            _err(code, f"preview.{name} 未规范化", path="$." + name)
        if digest_value != content_digest(snap):
            _err(code, f"preview 的 {name} digest 与快照不符", path="$")
    computed = _three_way(base, ours, theirs)
    if computed["changes"] != obj["changes"] or computed["conflicts"] != obj["conflicts"] or computed["auto_merges"] != obj["auto_merges"]:
        _err(code, "preview 的 changes/conflicts/auto_merges 与三路复算不符", path="$")
    _check_change_list(obj["changes"], code=code, what="changes")
    for i, c in enumerate(obj["conflicts"]):
        if not isinstance(c, dict) or set(c) != CONFLICT_KEYS:
            _err(code, f"conflicts[{i}] 字段不完整/有未知字段")
        if c["kind"] not in CONFLICT_KINDS:
            _err(code, f"conflicts[{i}].kind 非法")
    for i, a in enumerate(obj["auto_merges"]):
        if not isinstance(a, dict) or set(a) != AUTO_KEYS:
            _err(code, f"auto_merges[{i}] 字段不完整/有未知字段")
        if a["kind"] not in AUTO_KINDS or a["source"] not in AUTO_SOURCES:
            _err(code, f"auto_merges[{i}] kind/source 非法")
    s = obj["summary"]
    if not isinstance(s, dict) or set(s) != SUMMARY_KEYS:
        _err(code, "preview.summary 字段不完整/有未知字段")
    if s != {"changes": len(obj["changes"]), "conflicts": len(obj["conflicts"]),
             "auto_merges": len(obj["auto_merges"]), "resolution_required": bool(obj["conflicts"])}:
        _err(code, "preview.summary 与明细计数不符")
    if obj["preview_digest"] != preview_digest_of(obj):
        _err(code, "preview.preview_digest 复算不符（预览被改或过期）", path="$.preview_digest")


# --------------------------------------------------------------------------- core three-way merge

def _auto_entry(path: str, block_id: str | None, kind: str, source: str, value: Any) -> dict:
    return {"path": path, "block_id": block_id, "kind": kind, "source": source, "value": value}


def _merge_field(path: str, block_id: str | None, b_val: Any, o_val: Any, t_val: Any,
                 conflicts: list, autos: list) -> Any:
    """三路字段合并：返回合并值（冲突时预览用 ours 占位）。"""
    if o_val == t_val:
        if o_val is not _MISSING and (b_val is _MISSING or o_val != b_val):
            autos.append(_auto_entry(path, block_id, "added" if b_val is _MISSING else "modified", "both", o_val))
        return o_val
    if o_val == b_val:
        if t_val is not _MISSING:
            autos.append(_auto_entry(path, block_id, "added" if b_val is _MISSING else "modified", "theirs", t_val))
        elif b_val is not _MISSING:
            autos.append(_auto_entry(path, block_id, "modified", "theirs", None))
        return t_val
    if t_val == b_val:
        if o_val is not _MISSING:
            autos.append(_auto_entry(path, block_id, "added" if b_val is _MISSING else "modified", "ours", o_val))
        elif b_val is not _MISSING:
            autos.append(_auto_entry(path, block_id, "modified", "ours", None))
        return o_val
    conflicts.append({"path": path, "block_id": block_id, "kind": "field",
                      "base": _jval(b_val), "ours": _jval(o_val), "theirs": _jval(t_val)})
    return o_val if o_val is not _MISSING else t_val


def _choose(choices: dict | None, path: str, ours: Any, theirs: Any) -> Any:
    if choices is None:
        return ours if ours is not _MISSING else theirs
    return ours if choices[path] == "keep_ours" else theirs


def _three_way(base: dict, ours: dict, theirs: dict, choices: dict | None = None) -> dict:
    """核心三路合并。choices=None 时仅用于预览（合并内容占位，不出现在 preview 中）。"""
    conflicts: list = []
    autos: list = []
    changes: list = []

    # ---- title (doc 级字段)
    b_t, o_t, t_t = base["title"], ours["title"], theirs["title"]
    title_val = _merge_field("title", None, b_t, o_t, t_t, conflicts, autos)
    if any(c["path"] == "title" for c in conflicts):
        title_val = _choose(choices, "title", o_t, t_t)
    if o_t != b_t or t_t != b_t:
        changes.append({"path": "title", "block_id": None, "kind": "modified", "base": b_t, "ours": o_t,
                        "theirs": t_t, "ours_changed": o_t != b_t, "theirs_changed": t_t != b_t})
    if title_val == b_t and conflicts and conflicts[-1]["path"] == "title":
        pass

    bmap = {b["id"]: b for b in base["blocks"]}
    omap = {b["id"]: b for b in ours["blocks"]}
    tmap = {b["id"]: b for b in theirs["blocks"]}
    all_ids = list(bmap) + [i for i in omap if i not in bmap] + [i for i in tmap if i not in bmap and i not in omap]
    state: dict[str, dict] = {}
    for bid in all_ids:
        B, O, T = bmap.get(bid), omap.get(bid), tmap.get(bid)
        if B is not None and O is not None and T is not None:
            bf, of, tf = _block_fields(B), _block_fields(O), _block_fields(T)
            merged_fields: dict = {}
            for f in sorted(set(bf) | set(of) | set(tf)):
                path = "blocks/" + bid + "/" + f
                bv, ov, tv = bf.get(f, _MISSING), of.get(f, _MISSING), tf.get(f, _MISSING)
                if ov != bv or tv != bv:
                    changes.append({"path": path, "block_id": bid, "kind": "modified", "base": _jval(bv),
                                    "ours": _jval(ov), "theirs": _jval(tv), "ours_changed": ov != bv,
                                    "theirs_changed": tv != bv})
                if ov != tv and ov != bv and tv != bv:
                    # 冲突：需要 choice
                    conflicts.append({"path": path, "block_id": bid, "kind": "field",
                                      "base": _jval(bv), "ours": _jval(ov), "theirs": _jval(tv)})
                    val = _choose(choices, path, ov, tv)
                    if val is not _MISSING:
                        merged_fields[f] = val
                else:
                    val = _merge_field(path, bid, bv, ov, tv, conflicts, autos)
                    if val is not _MISSING:
                        merged_fields[f] = val
            state[bid] = {"value": _block_from_fields(bid, merged_fields)}
        elif B is not None and (O is None or T is None):
            # 至少一方删除
            if O is None and T is not None:
                if T == B:
                    autos.append(_auto_entry("blocks/" + bid, bid, "removed", "ours", None))
                    changes.append({"path": "blocks/" + bid, "block_id": bid, "kind": "removed", "base": B,
                                    "ours": None, "theirs": T, "ours_changed": True, "theirs_changed": False})
                    state[bid] = {"value": None}
                else:
                    path = "blocks/" + bid
                    conflicts.append({"path": path, "block_id": bid, "kind": "delete_modify",
                                      "base": B, "ours": None, "theirs": T})
                    changes.append({"path": path, "block_id": bid, "kind": "removed", "base": B, "ours": None,
                                    "theirs": T, "ours_changed": True, "theirs_changed": True})
                    state[bid] = {"value": _choose(choices, path, None, T)}
            elif T is None and O is not None:
                if O == B:
                    autos.append(_auto_entry("blocks/" + bid, bid, "removed", "theirs", None))
                    changes.append({"path": "blocks/" + bid, "block_id": bid, "kind": "removed", "base": B,
                                    "ours": O, "theirs": None, "ours_changed": False, "theirs_changed": True})
                    state[bid] = {"value": None}
                else:
                    path = "blocks/" + bid
                    conflicts.append({"path": path, "block_id": bid, "kind": "delete_modify",
                                      "base": B, "ours": O, "theirs": None})
                    changes.append({"path": path, "block_id": bid, "kind": "removed", "base": B, "ours": O,
                                    "theirs": None, "ours_changed": True, "theirs_changed": True})
                    state[bid] = {"value": _choose(choices, path, O, None)}
            else:
                autos.append(_auto_entry("blocks/" + bid, bid, "removed", "both", None))
                changes.append({"path": "blocks/" + bid, "block_id": bid, "kind": "removed", "base": B,
                                "ours": None, "theirs": None, "ours_changed": True, "theirs_changed": True})
                state[bid] = {"value": None}
        elif B is None and O is not None and T is None:
            autos.append(_auto_entry("blocks/" + bid, bid, "added", "ours", O))
            changes.append({"path": "blocks/" + bid, "block_id": bid, "kind": "added", "base": None, "ours": O,
                            "theirs": None, "ours_changed": True, "theirs_changed": False})
            state[bid] = {"value": O}
        elif B is None and T is not None and O is None:
            autos.append(_auto_entry("blocks/" + bid, bid, "added", "theirs", T))
            changes.append({"path": "blocks/" + bid, "block_id": bid, "kind": "added", "base": None, "ours": None,
                            "theirs": T, "ours_changed": False, "theirs_changed": True})
            state[bid] = {"value": T}
        elif B is None and O is not None and T is not None:
            changes.append({"path": "blocks/" + bid, "block_id": bid, "kind": "added", "base": None, "ours": O,
                            "theirs": T, "ours_changed": True, "theirs_changed": True})
            if O == T:
                autos.append(_auto_entry("blocks/" + bid, bid, "added", "both", O))
                state[bid] = {"value": O}
            else:
                of, tf = _block_fields(O), _block_fields(T)
                merged_fields = {}
                for f in sorted(set(of) | set(tf)):
                    path = "blocks/" + bid + "/" + f
                    ov, tv = of.get(f, _MISSING), tf.get(f, _MISSING)
                    if ov != tv:
                        conflicts.append({"path": path, "block_id": bid, "kind": "field",
                                          "base": None, "ours": _jval(ov), "theirs": _jval(tv)})
                        val = _choose(choices, path, ov, tv)
                    else:
                        val = _merge_field(path, bid, _MISSING, ov, tv, conflicts, autos)
                    if val is not _MISSING:
                        merged_fields[f] = val
                state[bid] = {"value": _block_from_fields(bid, merged_fields)}
        else:
            state[bid] = {"value": None}

    merged_blocks = []
    for bid in all_ids:
        st = state.get(bid)
        if st and st["value"] is not None:
            merged_blocks.append(st["value"])
    merged = {"title": title_val if title_val is not _MISSING else b_t, "blocks": merged_blocks}
    merged = _norm_content(merged, code="NF-CBM-005")
    return {"content": merged, "changes": sorted(changes, key=lambda c: c["path"]),
            "conflicts": sorted(conflicts, key=lambda c: c["path"]),
            "auto_merges": sorted(autos, key=lambda a: a["path"])}


# --------------------------------------------------------------------------- paths

def _docs_root(root: Path) -> Path:
    return Path(root) / DOCS_DIR


def _doc_path(root: Path, doc_id: str) -> Path:
    return _docs_root(root) / (doc_id + ".json")


def _versions_dir(root: Path, doc_id: str) -> Path:
    return _docs_root(root) / VERSIONS_DIR / doc_id


def _version_path(root: Path, doc_id: str, revision: int) -> Path:
    return _versions_dir(root, doc_id) / f"v{revision}.json"


def _archived_version_path(root: Path, doc_id: str, merge_id: str) -> Path:
    return _versions_dir(root, doc_id) / UNDONE_DIR / (merge_id + ".json")


def _branch_path(root: Path, branch_id: str) -> Path:
    return Path(root) / BRANCHES_DIR / (branch_id + ".json")


def _receipt_path(root: Path, merge_id: str) -> Path:
    return Path(root) / MERGES_DIR / (merge_id + ".json")


def _undo_path(root: Path, merge_id: str) -> Path:
    return Path(root) / UNDOS_DIR / (merge_id + ".json")


# --------------------------------------------------------------------------- doc storage

def _verify_doc_disk(root: Path, doc_id: str, *, missing_code: str = "NF-CBM-002") -> dict:
    """完整校验文档当前记录 + 版本链；返回 {doc, versions:[...]}。任何不一致→005。"""
    cpath = _doc_path(root, doc_id)
    if not cpath.exists() and not cpath.is_symlink():
        _err(missing_code, f"文档不存在: {doc_id}", fix=_FIX_NEST)
    raw, rec = _read_stored_obj(cpath, what=doc_id + ".json")
    if cpath.name != doc_id + ".json":
        _err("NF-CBM-005", "文档文件名与 id 不一致", fix=_FIX_TAMPER)
    _check_doc_record(rec, code="NF-CBM-005", expected_id=doc_id)
    if rec["id"] != doc_id:
        _err("NF-CBM-005", "文档 id 与请求不一致", fix=_FIX_TAMPER)
    rev = rec["revision"]
    vdir = _versions_dir(root, doc_id)
    if vdir.is_symlink() or not vdir.is_dir():
        _err("NF-CBM-005", f"文档版本目录缺失/非法: {doc_id}", fix=_FIX_TAMPER)
    versions: list[dict] = []
    for i in range(1, rev + 1):
        vp = _version_path(root, doc_id, i)
        if not vp.exists():
            _err("NF-CBM-005", f"文档 {doc_id} 缺少版本 v{i}.json", fix=_FIX_TAMPER)
        vraw, vrec = _read_stored_obj(vp, what=f"{doc_id}/v{i}.json")
        _check_doc_record(vrec, code="NF-CBM-005", expected_id=doc_id, expected_revision=i)
        if vrec["history"] != rec["history"][:i]:
            _err("NF-CBM-005", f"文档 {doc_id} v{i} history 不是当前 history 的前缀", fix=_FIX_TAMPER)
        if vrec["content_digest"] != rec["history"][i - 1]["content_digest"]:
            _err("NF-CBM-005", f"文档 {doc_id} v{i} content_digest 与 history[{i - 1}] 不符", fix=_FIX_TAMPER)
        versions.append(vrec)
    for i in range(1, rev + 1):
        expected_prev = None if i == 1 else versions[i - 2]["doc_digest"]
        if rec["history"][i - 1]["previous_digest"] != expected_prev:
            _err("NF-CBM-005", f"文档 {doc_id} history[{i - 1}].previous_digest 与 v{i - 1} doc_digest 不符", fix=_FIX_TAMPER)
    if _version_path(root, doc_id, rev).read_bytes() != raw:
        _err("NF-CBM-005", f"文档 {doc_id} 当前文件字节与 v{rev}.json 不一致", fix=_FIX_TAMPER)
    # 版本目录根只允许 v1..vN；undone 目录允许（在全局交叉校验中核对）
    allowed = {f"v{i}.json" for i in range(1, rev + 1)} | {UNDONE_DIR}
    for p in sorted(vdir.iterdir()):
        if p.name not in allowed:
            _err("NF-CBM-005", f"文档 {doc_id} 版本目录有多余/非法条目: {p.name}", fix=_FIX_TAMPER)
    done = vdir / UNDONE_DIR
    if done.exists() and (done.is_symlink() or not done.is_dir()):
        _err("NF-CBM-005", f"文档 {doc_id} undone 归档不是普通目录", fix=_FIX_TAMPER)
    return {"doc": rec, "versions": versions, "raw": raw}


def _resolve_doc_id(root: Path, ref: Any) -> str:
    if isinstance(ref, str) and DOC_ID_RE.fullmatch(ref):
        return ref
    if not isinstance(ref, str) or not ref:
        _err("NF-CBM-001", "doc 引用必须是 doc_<16hex> 或 title", path="$.doc")
    matches = []
    ddir = _docs_root(root)
    if ddir.is_dir() and not ddir.is_symlink():
        for p in sorted(ddir.glob("*.json")):
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(obj, dict) and obj.get("title") == ref and isinstance(obj.get("id"), str):
                matches.append(obj["id"])
    if not matches:
        _err("NF-CBM-002", f"文档不存在: {ref}", fix=_FIX_NEST)
    if len(matches) > 1:
        _err("NF-CBM-001", f"文档 title 不唯一，请用 doc id: {ref}")
    return matches[0]


def _load_doc(root: Path, ref: Any) -> dict:
    doc_id = _resolve_doc_id(root, ref)
    return _verify_doc_disk(root, doc_id)["doc"]


def _resolve_branch_id(root: Path, ref: Any) -> str:
    if isinstance(ref, str) and BRANCH_ID_RE.fullmatch(ref):
        return ref
    if not isinstance(ref, str) or not ref:
        _err("NF-CBM-001", "branch 引用必须是 brc_<16hex> 或 name", path="$.branch")
    matches = []
    bdir = Path(root) / BRANCHES_DIR
    if bdir.is_dir() and not bdir.is_symlink():
        for p in sorted(bdir.glob("*.json")):
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(obj, dict) and obj.get("name") == ref and isinstance(obj.get("id"), str):
                matches.append(obj["id"])
    if not matches:
        _err("NF-CBM-002", f"支线不存在: {ref}", fix=_FIX_NEST)
    if len(matches) > 1:
        _err("NF-CBM-001", f"支线 name 不唯一，请用 brc id: {ref}")
    return matches[0]


def _verify_branch_disk(root: Path, branch_id: str, *, missing_code: str = "NF-CBM-002") -> dict:
    path = _branch_path(root, branch_id)
    if not path.exists() and not path.is_symlink():
        _err(missing_code, f"支线不存在: {branch_id}", fix=_FIX_NEST)
    raw, rec = _read_stored_obj(path, what=branch_id + ".json")
    _check_branch_record(rec, code="NF-CBM-005")
    if rec["id"] != branch_id:
        _err("NF-CBM-005", "支线 id 与文件名不一致", fix=_FIX_TAMPER)
    doc_store = _verify_doc_disk(root, rec["doc_id"])
    ver = rec["base_revision"]
    if ver > len(doc_store["versions"]):
        _err("NF-CBM-005", f"支线 {branch_id} base_revision {ver} 超出文档 {rec['doc_id']} 的版本范围", fix=_FIX_TAMPER)
    base_ver = doc_store["versions"][ver - 1]
    if base_ver["content_digest"] != rec["base_digest"] or _content_from_doc(base_ver) != rec["base_snapshot"]:
        _err("NF-CBM-005", f"支线 {branch_id} base_snapshot/base_digest 与文档基线 v{ver} 不符", fix=_FIX_TAMPER)
    return rec


def _load_branch(root: Path, ref: Any) -> dict:
    return _verify_branch_disk(root, _resolve_branch_id(root, ref))


# --------------------------------------------------------------------------- public: doc create/update/show

def create_doc(root: Path, doc: Any, *, by: Any = None, at: Any = None) -> dict:
    root = Path(root)
    by_v = _by_arg(by)
    at_v = _at_arg(at)
    if not isinstance(doc, dict):
        _err("NF-CBM-001", "doc-create 输入必须是 JSON 对象 {title,blocks[,schema,id]}", path="$")
    extra = set(doc) - {"schema", "id", "title", "blocks"}
    if extra:
        _err("NF-CBM-001", f"doc-create 输入含未知字段: {sorted(extra)}（只允许 schema/id/title/blocks）", path="$")
    if "schema" in doc and doc["schema"] != DOC_SCHEMA:
        _err("NF-CBM-001", f"schema 必须为 {DOC_SCHEMA}", path="$.schema")
    content = _norm_content({"title": doc.get("title"), "blocks": doc.get("blocks")}, code="NF-CBM-001")
    did = doc.get("id")
    if did is None:
        did = doc_id_for(content["title"], content["blocks"])
    elif not isinstance(did, str) or not DOC_ID_RE.fullmatch(did):
        _err("NF-CBM-001", "doc.id 必须是 doc_<16hex>", path="$.id")
    path = _doc_path(root, did)
    relpath = _rel(root, path)
    if path.exists() or path.is_symlink():
        existing = _verify_doc_disk(root, did)["doc"]
        if existing["content_digest"] == content_digest(content):
            out = {"schema": DOC_CREATE_SCHEMA, "doc": existing, "path": relpath, "written": False, "already": True,
                   "content_digest": existing["content_digest"], "doc_digest": existing["doc_digest"]}
            return out
        _err("NF-CBM-004", f"文档 id 已存在且内容不同（id={did}）；用 doc-update 修改现有文档", path="$.id",
             result={"conflict": True, "doc_id": did, "current_revision": existing["revision"]})
    cd = content_digest(content)
    entry = {"revision": 1, "content_digest": cd, "previous_digest": None, "by": by_v, "at": at_v,
             "changed": ["create"], "reason": None, "merge_id": None}
    rec = {"schema": DOC_SCHEMA, "id": did, "title": content["title"], "revision": 1, "blocks": content["blocks"],
           "content_digest": cd, "doc_digest": None, "history": [entry]}
    rec["doc_digest"] = doc_digest_of(rec)
    _check_doc_record(rec, code="NF-CBM-001", expected_id=did)
    _write_new_file(_version_path(root, did, 1), canonical_bytes(rec))
    _write_new_file(path, canonical_bytes(rec))
    out = {"schema": DOC_CREATE_SCHEMA, "doc": rec, "path": relpath, "written": True, "already": False,
           "content_digest": cd, "doc_digest": rec["doc_digest"]}
    return out


def update_doc(root: Path, ref: Any, patch: Any, *, revision: Any = None, confirm: bool = False, by: Any = None,
               at: Any = None, reason: Any = None) -> dict:
    root = Path(root)
    pp = _parse_patch(patch)
    store = None
    doc_id = _resolve_doc_id(root, ref)
    store = _verify_doc_disk(root, doc_id)
    doc = store["doc"]
    by_v = _by_arg(by)
    at_v = _at_arg(at)
    reason_v = _reason_arg(reason)
    if not confirm:
        _err("NF-CBM-004", "doc-update 必须显式 --confirm（写闸；未写任何文件）",
             fix="加 --confirm 后重试；可加 --revision <当前> 做乐观锁",
             result={"written": False, "doc_id": doc_id, "current_revision": doc["revision"]})
    if revision is not None:
        if not _is_int(revision) or revision < 1:
            _err("NF-CBM-001", "--revision 必须是 >=1 的整数", path="$.revision")
        if revision != doc["revision"]:
            _err("NF-CBM-003", f"doc-update stale：--revision {revision} 与文档当前 revision {doc['revision']} 不符（零写）",
                 fix=_FIX_STALE, result={"stale": True, "doc_id": doc_id, "requested_revision": revision,
                                         "current_revision": doc["revision"]})
    old_content = _content_from_doc(doc)
    new_content = _apply_patch(old_content, pp)
    path = _doc_path(root, doc_id)
    relpath = _rel(root, path)
    if _content_equal(old_content, new_content):
        out = {"schema": DOC_UPDATE_SCHEMA, "doc": doc, "revision": doc["revision"],
               "previous_revision": doc["revision"], "previous_digest": doc["doc_digest"], "changed": False,
               "changes": [], "already": True, "written": False, "path": relpath,
               "content_digest": doc["content_digest"], "doc_digest": doc["doc_digest"]}
        return out
    new_rev = doc["revision"] + 1
    vpath = _version_path(root, doc_id, new_rev)
    if vpath.exists() or vpath.is_symlink():
        _err("NF-CBM-005", f"文档目标版本文件已存在但当前 revision 为 {doc['revision']}（存储不一致）", fix=_FIX_TAMPER,
             result={"tamper": "target version exists"})
    changes = _diff_paths(old_content, new_content)
    cd = content_digest(new_content)
    history = [dict(h) for h in doc["history"]]
    entry = {"revision": new_rev, "content_digest": cd, "previous_digest": doc["doc_digest"],
             "by": by_v, "at": at_v, "changed": changes, "reason": reason_v, "merge_id": None}
    rec = {"schema": DOC_SCHEMA, "id": doc_id, "title": new_content["title"], "revision": new_rev,
           "blocks": new_content["blocks"], "content_digest": cd, "doc_digest": None, "history": history + [entry]}
    rec["doc_digest"] = doc_digest_of(rec)
    _check_doc_record(rec, code="NF-CBM-001", expected_id=doc_id)
    _write_new_file(vpath, canonical_bytes(rec))
    _write_new_file(path, canonical_bytes(rec))
    out = {"schema": DOC_UPDATE_SCHEMA, "doc": rec, "revision": new_rev, "previous_revision": doc["revision"],
           "previous_digest": doc["doc_digest"], "changed": True, "changes": changes, "already": False,
           "written": True, "path": relpath, "content_digest": cd, "doc_digest": rec["doc_digest"]}
    return out


def show_doc(root: Path, ref: Any, *, revision: Any = None) -> dict:
    root = Path(root)
    doc_id = _resolve_doc_id(root, ref)
    store = _verify_doc_disk(root, doc_id)
    doc = store["doc"]
    versions = store["versions"]
    if revision is not None:
        if not _is_int(revision) or revision < 1:
            _err("NF-CBM-001", "--revision 必须是 >=1 的整数", path="$.revision")
        if revision > doc["revision"]:
            _err("NF-CBM-002", f"文档 {doc_id} 不存在 revision {revision}（当前 {doc['revision']}）", fix=_FIX_NEST)
        rec = versions[revision - 1]
    else:
        rec = doc
        revision = doc["revision"]
    out = {"schema": DOC_SHOW_SCHEMA, "doc": rec, "requested_revision": revision,
           "current_revision": doc["revision"], "history": rec["history"],
           "versions": [{"revision": v["revision"], "doc_digest": v["doc_digest"],
                         "content_digest": v["content_digest"], "current": v["revision"] == doc["revision"]}
                        for v in versions],
           "checks": {"schema": True, "digest": True, "id": True, "history": True, "versions": True,
                      "canonical": True}}
    out["show_digest"] = digest(out)
    return out


# --------------------------------------------------------------------------- public: branch create/update/show

def create_branch(root: Path, doc_ref: Any, *, name: Any = "main", branch_id: Any = None, by: Any = None,
                  at: Any = None) -> dict:
    root = Path(root)
    if not _valid_label(name):
        _err("NF-CBM-001", "branch name 非法（1..80 字符无控制符）", path="$.name")
    by_v = _by_arg(by)
    at_v = _at_arg(at)
    doc_id = _resolve_doc_id(root, doc_ref)
    doc = _verify_doc_disk(root, doc_id)["doc"]
    base = _norm_content(_content_from_doc(doc), code="NF-CBM-005")
    base_digest = content_digest(base)
    bid = branch_id if branch_id is not None else branch_id_for(doc_id, base_digest, name)
    if not isinstance(bid, str) or not BRANCH_ID_RE.fullmatch(bid):
        _err("NF-CBM-001", "branch id 必须是 brc_<16hex>", path="$.branch_id")
    path = _branch_path(root, bid)
    relpath = _rel(root, path)
    if path.exists() or path.is_symlink():
        _err("NF-CBM-004", f"支线 id 已存在（重复 branch 拒绝；id={bid}）；请换 name 或显式 --branch-id",
             fix="用新的 name/--branch-id 创建不同支线；重复 branch 不能覆盖", result={"duplicate": True, "branch_id": bid})
    entry = {"revision": 1, "digest": base_digest, "previous_digest": None, "by": by_v, "at": at_v,
             "changed": ["branch"], "reason": None}
    rec = {"schema": BRANCH_SCHEMA, "id": bid, "name": name, "doc_id": doc_id, "base_revision": doc["revision"],
           "base_digest": base_digest, "base_snapshot": base, "working": base, "working_digest": base_digest,
           "revision": 1, "status": "open", "merge_id": None, "created_by": by_v, "created_at": at_v,
           "history": [entry], "branch_digest": None}
    rec["branch_digest"] = branch_digest_of(rec)
    _check_branch_record(rec, code="NF-CBM-001")
    _write_new_file(path, canonical_bytes(rec))
    out = {"schema": BRANCH_CREATE_SCHEMA, "branch": rec, "path": relpath, "written": True, "already": False,
           "branch_digest": rec["branch_digest"], "base_digest": base_digest, "base_revision": doc["revision"]}
    return out


def update_branch(root: Path, branch_ref: Any, patch: Any, *, revision: Any = None, confirm: bool = False,
                  by: Any = None, at: Any = None, reason: Any = None) -> dict:
    root = Path(root)
    pp = _parse_patch(patch)
    branch_id = _resolve_branch_id(root, branch_ref)
    branch = _verify_branch_disk(root, branch_id)
    by_v = _by_arg(by)
    at_v = _at_arg(at)
    reason_v = _reason_arg(reason)
    if branch["status"] != "open":
        _err("NF-CBM-003", f"支线 {branch_id} 状态为 {branch['status']}，不能继续 update（零写）", fix=_FIX_STALE,
             result={"written": False, "branch_id": branch_id, "status": branch["status"]})
    if not confirm:
        _err("NF-CBM-004", "update 必须显式 --confirm（写闸；未写任何文件）",
             fix="加 --confirm 后重试；可加 --revision <当前> 做乐观锁",
             result={"written": False, "branch_id": branch_id, "current_revision": branch["revision"]})
    if revision is not None:
        if not _is_int(revision) or revision < 1:
            _err("NF-CBM-001", "--revision 必须是 >=1 的整数", path="$.revision")
        if revision != branch["revision"]:
            _err("NF-CBM-003", f"update stale：--revision {revision} 与支线当前 revision {branch['revision']} 不符（零写）",
                 fix=_FIX_STALE, result={"stale": True, "branch_id": branch_id, "requested_revision": revision,
                                         "current_revision": branch["revision"]})
    old_working = branch["working"]
    new_working = _apply_patch(old_working, pp)
    path = _branch_path(root, branch_id)
    relpath = _rel(root, path)
    if _content_equal(old_working, new_working):
        out = {"schema": BRANCH_UPDATE_SCHEMA, "branch": branch, "revision": branch["revision"],
               "previous_revision": branch["revision"], "previous_digest": branch["working_digest"],
               "changed": False, "changes": [], "already": True, "written": False, "path": relpath,
               "working_digest": branch["working_digest"], "branch_digest": branch["branch_digest"]}
        return out
    changes = _diff_paths(old_working, new_working)
    wd = content_digest(new_working)
    new_rev = branch["revision"] + 1
    history = [dict(h) for h in branch["history"]]
    entry = {"revision": new_rev, "digest": wd, "previous_digest": branch["working_digest"], "by": by_v,
             "at": at_v, "changed": changes, "reason": reason_v}
    history.append(entry)
    rec = {"schema": BRANCH_SCHEMA, "id": branch_id, "name": branch["name"], "doc_id": branch["doc_id"],
           "base_revision": branch["base_revision"], "base_digest": branch["base_digest"],
           "base_snapshot": branch["base_snapshot"], "working": new_working, "working_digest": wd,
           "revision": new_rev, "status": "open", "merge_id": None, "created_by": branch["created_by"],
           "created_at": branch["created_at"], "history": history, "branch_digest": None}
    rec["branch_digest"] = branch_digest_of(rec)
    _check_branch_record(rec, code="NF-CBM-001")
    _write_new_file(path, canonical_bytes(rec))
    out = {"schema": BRANCH_UPDATE_SCHEMA, "branch": rec, "revision": new_rev,
           "previous_revision": branch["revision"], "previous_digest": branch["working_digest"],
           "changed": True, "changes": changes, "already": False, "written": True, "path": relpath,
           "working_digest": wd, "branch_digest": rec["branch_digest"]}
    return out


def show_branch(root: Path, branch_ref: Any) -> dict:
    root = Path(root)
    branch_id = _resolve_branch_id(root, branch_ref)
    branch = _verify_branch_disk(root, branch_id)
    doc = _verify_doc_disk(root, branch["doc_id"])["doc"]
    out = {"schema": BRANCH_SHOW_SCHEMA, "branch": branch, "doc_id": branch["doc_id"],
           "base_snapshot": branch["base_snapshot"], "base_digest": branch["base_digest"],
           "working": branch["working"], "working_digest": branch["working_digest"],
           "history": branch["history"], "current_doc_revision": doc["revision"],
           "current_doc_content_digest": doc["content_digest"],
           "base_still_in_doc_versions": True, "status": branch["status"], "merge_id": branch["merge_id"],
           "checks": {"schema": True, "digest": True, "id": True, "history": True, "base": True, "canonical": True}}
    out["show_digest"] = digest(out)
    return out


# --------------------------------------------------------------------------- public: merge preview

def merge_preview(root: Path, branch_ref: Any) -> dict:
    root = Path(root)
    branch_id = _resolve_branch_id(root, branch_ref)
    branch = _verify_branch_disk(root, branch_id)
    if branch["status"] != "open":
        _err("NF-CBM-003", f"支线 {branch_id} 状态为 {branch['status']}，不能生成 open 合并预览（零写）", fix=_FIX_STALE,
             result={"stale": True, "branch_id": branch_id, "status": branch["status"]})
    doc = _verify_doc_disk(root, branch["doc_id"])["doc"]
    base = branch["base_snapshot"]
    ours = branch["working"]
    theirs = _content_from_doc(doc)
    tw = _three_way(base, ours, theirs)
    summary = {"changes": len(tw["changes"]), "conflicts": len(tw["conflicts"]),
               "auto_merges": len(tw["auto_merges"]), "resolution_required": bool(tw["conflicts"])}
    out = {"schema": PREVIEW_SCHEMA, "doc_id": branch["doc_id"], "branch_id": branch_id,
           "base_revision": branch["base_revision"], "ours_revision": branch["revision"],
           "theirs_revision": doc["revision"], "base_digest": branch["base_digest"],
           "ours_digest": branch["working_digest"], "theirs_digest": doc["content_digest"],
           "base_snapshot": base, "ours_snapshot": ours, "theirs_snapshot": theirs,
           "changes": tw["changes"], "conflicts": tw["conflicts"], "auto_merges": tw["auto_merges"],
           "summary": summary, "preview_digest": None}
    out["preview_digest"] = preview_digest_of(out)
    _check_preview_fields(out, code="NF-CBM-005")
    return out

# --------------------------------------------------------------------------- merge-apply

def _validate_choices(choices: Any, conflicts: list) -> dict:
    if not isinstance(choices, dict):
        _err("NF-CBM-004", "merge-apply 必须给出 --choices JSON 对象 {path: accept_theirs|keep_ours}（零写）",
             result={"written": False})
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in choices.items()):
        _err("NF-CBM-004", "choices 的键和值都必须是字符串（零写）", result={"written": False})
    paths = {c["path"] for c in conflicts}
    missing = sorted(paths - set(choices))
    unknown = sorted(set(choices) - paths)
    illegal = sorted(k for k, v in choices.items() if v not in CHOICES)
    if missing or unknown or illegal:
        _err("NF-CBM-004", f"choices 未逐项覆盖全部冲突或含未知/非法值（missing={missing}, unknown={unknown}, illegal={illegal}；零写）",
             fix="对 preview.conflicts 的每个 path 恰好给一个 accept_theirs 或 keep_ours；不要多给/少给/给未知 path",
             result={"written": False, "missing": missing, "unknown": unknown, "illegal": illegal,
                     "conflict_paths": sorted(paths)})
    return {k: choices[k] for k in sorted(choices)}


def _check_receipt_record(rec: Any, *, code: str = "NF-CBM-005") -> None:
    if not isinstance(rec, dict) or set(rec) != RECEIPT_KEYS:
        _err(code, "receipt 字段不完整/有未知字段（closed）", path="$")
    if rec["schema"] != RECEIPT_SCHEMA:
        _err(code, f"receipt.schema 必须为 {RECEIPT_SCHEMA}", path="$.schema")
    if not isinstance(rec["merge_id"], str) or not MERGE_ID_RE.fullmatch(rec["merge_id"]):
        _err(code, "receipt.merge_id 必须是 mrg_<16hex>", path="$.merge_id")
    if not isinstance(rec["branch_id"], str) or not BRANCH_ID_RE.fullmatch(rec["branch_id"]):
        _err(code, "receipt.branch_id 必须是 brc_<16hex>", path="$.branch_id")
    if not isinstance(rec["doc_id"], str) or not DOC_ID_RE.fullmatch(rec["doc_id"]):
        _err(code, "receipt.doc_id 必须是 doc_<16hex>", path="$.doc_id")
    for k in ("base_digest", "ours_digest", "theirs_digest", "result_digest", "preview_digest",
              "previous_doc_digest", "previous_content_digest", "previous_file_sha256", "result_doc_digest", "receipt_digest"):
        if not _hex64(rec[k]):
            _err(code, f"receipt.{k} 必须是 64 位小写 hex", path="$." + k)
    if not _is_int(rec["base_revision"]) or rec["base_revision"] < 1 or not _is_int(rec["previous_revision"]) or rec["previous_revision"] < 1:
        _err(code, "receipt.base_revision/previous_revision 必须是 >=1 整数", path="$")
    if not _valid_label(rec["by"]) or not _valid_at(rec["at"]) or not (isinstance(rec["reason"], str) and _valid_reason(rec["reason"]) and rec["reason"]):
        _err(code, "receipt.by/at/reason 非法", path="$")
    pv = rec["preview"]
    _check_preview_fields(pv, code=code)
    if pv["doc_id"] != rec["doc_id"] or pv["branch_id"] != rec["branch_id"]:
        _err(code, "receipt.preview 的 doc_id/branch_id 与回执不符")
    if pv["base_revision"] != rec["base_revision"] or pv["base_digest"] != rec["base_digest"]:
        _err(code, "receipt.base_revision/base_digest 与 preview 不符")
    if pv["ours_digest"] != rec["ours_digest"] or pv["theirs_digest"] != rec["theirs_digest"]:
        _err(code, "receipt.ours_digest/theirs_digest 与 preview 不符")
    if pv["preview_digest"] != rec["preview_digest"]:
        _err(code, "receipt.preview_digest 与 preview 不符")
    if canonical_bytes(pv["base_snapshot"]) != canonical_bytes(rec["base_snapshot"]) or canonical_bytes(pv["ours_snapshot"]) != canonical_bytes(rec["ours_snapshot"]) or canonical_bytes(pv["theirs_snapshot"]) != canonical_bytes(rec["theirs_snapshot"]):
        _err(code, "receipt 的 base/ours/theirs 快照与 preview 不符")
    if rec["auto_merges"] != pv["auto_merges"]:
        _err(code, "receipt.auto_merges 与 preview 不符")
    choices = rec["choices"]
    conflicts = pv["conflicts"]
    if not isinstance(choices, dict) or not all(isinstance(k, str) and v in CHOICES for k, v in choices.items()):
        _err(code, "receipt.choices 非法")
    if sorted(choices) != sorted(c["path"] for c in conflicts):
        _err(code, "receipt.choices 与 conflicts 不一一对应")
    tw = _three_way(pv["base_snapshot"], pv["ours_snapshot"], pv["theirs_snapshot"], choices)
    if content_digest(tw["content"]) != rec["result_digest"]:
        _err(code, "receipt.result_digest 与按 choices 复算的合并结果不符")
    md = rec["merged_doc"]
    _check_doc_record(md, code=code, expected_id=rec["doc_id"])
    if md["revision"] != rec["previous_revision"] + 1:
        _err(code, "receipt.merged_doc.revision 必须等于 previous_revision+1")
    if md["doc_digest"] != rec["result_doc_digest"] or md["content_digest"] != rec["result_digest"]:
        _err(code, "receipt.merged_doc digest 与回执不符")
    if _content_from_doc(md) != tw["content"]:
        _err(code, "receipt.merged_doc 内容与按 choices 复算的合并结果不符")
    last = md["history"][-1]
    if last["merge_id"] != rec["merge_id"] or last["by"] != rec["by"] or last["at"] != rec["at"] or last["reason"] != rec["reason"]:
        _err(code, "receipt.merged_doc 末条 history 与回执 merge_id/by/at/reason 不符")
    if last["previous_digest"] != rec["previous_doc_digest"] or last["content_digest"] != rec["result_digest"]:
        _err(code, "receipt.merged_doc 末条 history.previous_digest/content_digest 不符")
    if rec["merge_id"] != merge_id_for(rec["branch_id"], rec["preview_digest"], choices):
        _err(code, "receipt.merge_id 派生不符（回执被改）")
    if rec["receipt_digest"] != receipt_digest_of(rec):
        _err(code, "receipt.receipt_digest 复算不符（回执被改）", path="$.receipt_digest")


def _load_receipt(root: Path, merge_id: Any, *, missing_code: str = "NF-CBM-002") -> dict:
    if not isinstance(merge_id, str) or not MERGE_ID_RE.fullmatch(merge_id):
        _err("NF-CBM-001", "merge id 必须是 mrg_<16hex>", path="$.merge_id")
    path = _receipt_path(root, merge_id)
    if not path.exists() and not path.is_symlink():
        _err(missing_code, f"合并回执不存在: {merge_id}", fix=_FIX_NEST)
    _raw, rec = _read_stored_obj(path, what=merge_id + ".json")
    _check_receipt_record(rec, code="NF-CBM-005")
    if rec["merge_id"] != merge_id:
        _err("NF-CBM-005", "回执 merge_id 与文件名不一致", fix=_FIX_TAMPER)
    return rec


def _check_undo_record(rec: Any, *, code: str = "NF-CBM-005") -> None:
    if not isinstance(rec, dict) or set(rec) != UNDO_KEYS:
        _err(code, "undo 记录字段不完整/有未知字段（closed）", path="$")
    if rec["schema"] != UNDO_SCHEMA:
        _err(code, f"undo.schema 必须为 {UNDO_SCHEMA}", path="$.schema")
    if not isinstance(rec["merge_id"], str) or not MERGE_ID_RE.fullmatch(rec["merge_id"]):
        _err(code, "undo.merge_id 必须是 mrg_<16hex>", path="$.merge_id")
    if not isinstance(rec["branch_id"], str) or not BRANCH_ID_RE.fullmatch(rec["branch_id"]):
        _err(code, "undo.branch_id 必须是 brc_<16hex>", path="$.branch_id")
    if not isinstance(rec["doc_id"], str) or not DOC_ID_RE.fullmatch(rec["doc_id"]):
        _err(code, "undo.doc_id 必须是 doc_<16hex>", path="$.doc_id")
    for k in ("restored_revision", "undone_revision"):
        if not _is_int(rec[k]) or rec[k] < 2:
            _err(code, f"undo.{k} 必须是 >=2 整数", path="$." + k)
    for k in ("restored_doc_digest", "restored_content_digest", "restored_file_sha256", "undone_doc_digest", "archived_file_sha256", "undo_digest"):
        if not _hex64(rec[k]):
            _err(code, f"undo.{k} 必须是 64 位小写 hex", path="$." + k)
    if not isinstance(rec["archived_version"], str) or not rec["archived_version"].startswith(DOCS_DIR + "/" + VERSIONS_DIR + "/"):
        _err(code, "undo.archived_version 非法", path="$.archived_version")
    if not _valid_label(rec["by"]) or not _valid_at(rec["at"]) or not _valid_reason(rec["reason"]):
        _err(code, "undo.by/at/reason 非法", path="$")
    if rec["undo_digest"] != undo_digest_of(rec):
        _err(code, "undo.undo_digest 复算不符（记录被改）", path="$.undo_digest")


def _load_undo(root: Path, merge_id: str) -> dict | None:
    path = _undo_path(root, merge_id)
    if not path.exists() and not path.is_symlink():
        return None
    _raw, rec = _read_stored_obj(path, what=merge_id + ".undo.json")
    _check_undo_record(rec, code="NF-CBM-005")
    if rec["merge_id"] != merge_id:
        _err("NF-CBM-005", "undo 记录 merge_id 与文件名不一致", fix=_FIX_TAMPER)
    return rec


def merge_apply(root: Path, branch_ref: Any, *, preview: Any = None, choices: Any = None, confirm: bool = False,
                by: Any = None, reason: Any = None, at: Any = None) -> dict:
    root = Path(root)
    if not confirm:
        _err("NF-CBM-004", "merge-apply 必须显式 --confirm（写闸；未写任何文件）",
             fix="核对预览与 choices 后加 --confirm --by <who> --reason <why> 重试", result={"written": False})
    by_v = _by_arg(by, required=True)
    reason_v = _reason_arg(reason, required=True)
    at_v = _at_arg(at)
    branch_id = _resolve_branch_id(root, branch_ref)
    branch = _verify_branch_disk(root, branch_id)
    if branch["status"] != "open":
        _err("NF-CBM-003", f"支线 {branch_id} 状态为 {branch['status']}（已合并/不可重复合并；零写）", fix=_FIX_STALE,
             result={"stale": True, "written": False, "branch_id": branch_id, "status": branch["status"],
                     "merge_id": branch["merge_id"]})
    current = merge_preview(root, branch_id)
    if preview is not None:
        if isinstance(preview, str) and HEX64_RE.fullmatch(preview):
            if preview != current["preview_digest"]:
                _err("NF-CBM-003", "preview_digest 已过期（当前文档/支线状态已变化；零写）", fix=_FIX_STALE,
                     result={"stale": True, "written": False, "expected_preview_digest": current["preview_digest"],
                             "given_preview_digest": preview})
        elif isinstance(preview, dict):
            _check_preview_fields(preview, code="NF-CBM-005")
            if preview["preview_digest"] != current["preview_digest"]:
                _err("NF-CBM-003", "preview 已过期（当前 preview_digest 与所给预览不同；零写）", fix=_FIX_STALE,
                     result={"stale": True, "written": False, "expected_preview_digest": current["preview_digest"],
                             "given_preview_digest": preview["preview_digest"]})
        else:
            _err("NF-CBM-001", "--preview 必须是预览 JSON 对象或 64 位 preview_digest hex", path="$.preview")
    norm_choices = _validate_choices(choices, current["conflicts"])
    tw = _three_way(current["base_snapshot"], current["ours_snapshot"], current["theirs_snapshot"], norm_choices)
    merged_content = _norm_content(tw["content"], code="NF-CBM-001")
    result_digest = content_digest(merged_content)
    merge_id = merge_id_for(branch_id, current["preview_digest"], norm_choices)
    rpath = _receipt_path(root, merge_id)
    if rpath.exists() or rpath.is_symlink():
        _err("NF-CBM-003", f"合并回执 {merge_id} 已存在（重复合并拒绝；零写）", fix=_FIX_STALE,
             result={"stale": True, "written": False, "merge_id": merge_id})
    doc_id = branch["doc_id"]
    store = _verify_doc_disk(root, doc_id)
    doc = store["doc"]
    if doc["content_digest"] != current["theirs_digest"] or doc["revision"] != current["theirs_revision"]:
        _err("NF-CBM-003", "文档在预览后已变化（stale；零写）", fix=_FIX_STALE,
             result={"stale": True, "written": False, "current_revision": doc["revision"]})
    new_rev = doc["revision"] + 1
    vpath = _version_path(root, doc_id, new_rev)
    if vpath.exists() or vpath.is_symlink():
        _err("NF-CBM-005", f"文档目标版本文件 v{new_rev}.json 已存在（存储不一致）", fix=_FIX_TAMPER,
             result={"tamper": "target version exists"})
    old_content = _content_from_doc(doc)
    changed_paths = _diff_paths(old_content, merged_content)
    prev_raw = store["raw"]
    prev_sha = sha256_hex(prev_raw)
    history = [dict(h) for h in doc["history"]]
    entry = {"revision": new_rev, "content_digest": result_digest,
             "previous_digest": doc["doc_digest"], "by": by_v, "at": at_v, "changed": changed_paths,
             "reason": reason_v, "merge_id": merge_id}
    merged_doc = {"schema": DOC_SCHEMA, "id": doc_id, "title": merged_content["title"], "revision": new_rev,
                  "blocks": merged_content["blocks"], "content_digest": result_digest, "doc_digest": None,
                  "history": history + [entry]}
    merged_doc["doc_digest"] = doc_digest_of(merged_doc)
    _check_doc_record(merged_doc, code="NF-CBM-001", expected_id=doc_id)
    receipt = {"schema": RECEIPT_SCHEMA, "merge_id": merge_id, "branch_id": branch_id, "doc_id": doc_id,
               "base_revision": current["base_revision"], "base_digest": current["base_digest"],
               "ours_digest": current["ours_digest"], "theirs_digest": current["theirs_digest"],
               "result_digest": result_digest, "preview_digest": current["preview_digest"], "preview": current,
               "choices": norm_choices, "auto_merges": current["auto_merges"],
               "base_snapshot": current["base_snapshot"], "ours_snapshot": current["ours_snapshot"],
               "theirs_snapshot": current["theirs_snapshot"], "merged_doc": merged_doc,
               "previous_revision": doc["revision"], "previous_doc_digest": doc["doc_digest"],
               "previous_content_digest": doc["content_digest"], "previous_file_sha256": prev_sha,
               "result_doc_digest": merged_doc["doc_digest"], "by": by_v, "at": at_v, "reason": reason_v,
               "receipt_digest": None}
    receipt["receipt_digest"] = receipt_digest_of(receipt)
    _check_receipt_record(receipt, code="NF-CBM-001")
    new_branch = dict(branch)
    new_branch["status"] = "merged"
    new_branch["merge_id"] = merge_id
    new_branch["branch_digest"] = branch_digest_of(new_branch)
    _check_branch_record(new_branch, code="NF-CBM-001")
    # 全部校验通过后才落盘：先新版本/回执/支线，最后替换当前文档
    _write_new_file(vpath, canonical_bytes(merged_doc))
    _write_new_file(rpath, canonical_bytes(receipt))
    _write_new_file(_branch_path(root, branch_id), canonical_bytes(new_branch))
    _write_new_file(_doc_path(root, doc_id), canonical_bytes(merged_doc))
    out = {"schema": APPLY_SCHEMA, "merge_id": merge_id, "receipt": receipt, "merged_doc": merged_doc,
           "branch": new_branch, "merged_doc_digest": merged_doc["doc_digest"], "result_digest": result_digest,
           "preview_digest": current["preview_digest"], "receipt_digest": receipt["receipt_digest"],
           "doc_path": _rel(root, _doc_path(root, doc_id)), "version_path": _rel(root, vpath),
           "receipt_path": _rel(root, rpath), "written": True, "already": False}
    return out


# --------------------------------------------------------------------------- merge-undo / show / list

def merge_undo(root: Path, merge_id: Any, *, confirm: bool = False, by: Any = None, at: Any = None,
               reason: Any = None, expect_receipt_digest: Any = None) -> dict:
    root = Path(root)
    if not confirm:
        _err("NF-CBM-004", "merge-undo 必须显式 --confirm（写闸；未写任何文件）",
             fix="核对 merge_id 后加 --confirm 重试", result={"written": False})
    by_v = _by_arg(by)
    at_v = _at_arg(at)
    reason_v = _reason_arg(reason)
    receipt = _load_receipt(root, merge_id)
    if expect_receipt_digest is not None and expect_receipt_digest != receipt["receipt_digest"]:
        _err("NF-CBM-003", "merge-undo stale：--expect-receipt-digest 与回执不符（零写）", fix=_FIX_STALE,
             result={"stale": True, "written": False, "receipt_digest": receipt["receipt_digest"]})
    existing = _load_undo(root, merge_id)
    if existing is not None:
        _err("NF-CBM-003", f"合并 {merge_id} 已经撤销（重复 undo 拒绝；零写）", fix=_FIX_STALE,
             result={"stale": True, "written": False, "already_undone": True, "merge_id": merge_id,
                     "undo_digest": existing["undo_digest"]})
    doc_id = receipt["doc_id"]
    branch_id = receipt["branch_id"]
    branch = _verify_branch_disk(root, branch_id)
    if branch["status"] != "merged" or branch["merge_id"] != merge_id:
        _err("NF-CBM-003", f"支线 {branch_id} 当前不是合并 {merge_id} 的 merged 状态（stale；零写）", fix=_FIX_STALE,
             result={"stale": True, "written": False, "branch_id": branch_id, "status": branch["status"]})
    store = _verify_doc_disk(root, doc_id)
    doc = store["doc"]
    merged_doc = receipt["merged_doc"]
    if doc["doc_digest"] != merged_doc["doc_digest"] or doc["revision"] != merged_doc["revision"] or store["raw"] != canonical_bytes(merged_doc):
        _err("NF-CBM-003", "merge-undo stale/冲突：当前文档已不是该合并写入的状态（合并后又有编辑或新合并；零写）", fix=_FIX_STALE,
             result={"stale": True, "written": False, "merge_id": merge_id, "current_revision": doc["revision"],
                     "merged_revision": merged_doc["revision"]})
    prev_rev = receipt["previous_revision"]
    if prev_rev < 1 or prev_rev > len(store["versions"]):
        _err("NF-CBM-005", "合并前的文档版本不存在，无法精确恢复", fix=_FIX_TAMPER)
    prev_doc = store["versions"][prev_rev - 1]
    prev_raw = canonical_bytes(prev_doc)
    if prev_doc["doc_digest"] != receipt["previous_doc_digest"] or prev_doc["content_digest"] != receipt["previous_content_digest"]:
        _err("NF-CBM-005", "合并前版本与回执 previous digest 不符（tamper）", fix=_FIX_TAMPER)
    if sha256_hex(prev_raw) != receipt["previous_file_sha256"]:
        _err("NF-CBM-005", "合并前文档字节 sha256 与回执不符（tamper）", fix=_FIX_TAMPER)
    vpath = _version_path(root, doc_id, merged_doc["revision"])
    arch = _archived_version_path(root, doc_id, merge_id)
    if not vpath.exists() or vpath.is_symlink() or vpath.read_bytes() != canonical_bytes(merged_doc):
        _err("NF-CBM-005", "合并版本文件缺失或与 receipt.merged_doc 不一致（tamper）", fix=_FIX_TAMPER)
    if arch.exists() or arch.is_symlink():
        _err("NF-CBM-005", "归档版本路径已存在（重复/篡改）", fix=_FIX_TAMPER)
    merged_raw = canonical_bytes(merged_doc)
    archived_rel = _rel(root, arch)
    undo_rec = {"schema": UNDO_SCHEMA, "merge_id": merge_id, "branch_id": branch_id, "doc_id": doc_id,
                "restored_revision": prev_rev, "restored_doc_digest": prev_doc["doc_digest"],
                "restored_content_digest": prev_doc["content_digest"], "restored_file_sha256": prev_rev and sha256_hex(prev_raw),
                "undone_revision": merged_doc["revision"], "undone_doc_digest": merged_doc["doc_digest"],
                "archived_version": archived_rel, "archived_file_sha256": sha256_hex(merged_raw),
                "by": by_v, "at": at_v, "reason": reason_v, "undo_digest": None}
    undo_rec["undo_digest"] = undo_digest_of(undo_rec)
    _check_undo_record(undo_rec, code="NF-CBM-001")
    # 归档合并版本（保留可追）→ 写 undo 记录 → 精确恢复合并前当前文档字节
    arch.parent.mkdir(parents=True, exist_ok=True)
    os.replace(vpath, arch)
    _write_new_file(_undo_path(root, merge_id), canonical_bytes(undo_rec))
    _write_new_file(_doc_path(root, doc_id), prev_raw)
    out = {"schema": UNDO_RESULT_SCHEMA, "merge_id": merge_id, "undo": undo_rec, "restored": True,
           "written": True, "already": False, "doc": prev_doc, "restored_doc_digest": prev_doc["doc_digest"],
           "restored_content_digest": prev_doc["content_digest"], "restored_file_sha256": undo_rec["restored_file_sha256"],
           "archived_version": archived_rel, "undo_path": _rel(root, _undo_path(root, merge_id)),
           "receipt_digest": receipt["receipt_digest"], "undo_digest": undo_rec["undo_digest"]}
    return out


def _doc_descends_from(store: dict, version_digest: str, revision: int) -> bool:
    """当前 doc 是否是该 revision/doc_digest 版本本身或其后续编辑（版本链保留每版 doc_digest）。"""
    versions = store["versions"]
    if revision < 1 or revision > len(versions):
        return False
    return versions[revision - 1]["doc_digest"] == version_digest


def show_merge(root: Path, merge_id: Any) -> dict:
    root = Path(root)
    receipt = _load_receipt(root, merge_id)
    undo = _load_undo(root, receipt["merge_id"])
    branch = _verify_branch_disk(root, receipt["branch_id"])
    store = _verify_doc_disk(root, receipt["doc_id"])
    doc = store["doc"]
    merged_doc = receipt["merged_doc"]
    if undo is None:
        status = "applied"
        current_ok = _doc_descends_from(store, merged_doc["doc_digest"], merged_doc["revision"])
        exact = doc["doc_digest"] == merged_doc["doc_digest"]
        if not current_ok:
            _err("NF-CBM-003", "merge-show stale：当前文档与该合并结果不再一致（合并后被改写/回退）", fix=_FIX_STALE,
                 result={"stale": True, "merge_id": receipt["merge_id"], "status": status})
    else:
        status = "undone"
        restored = store["versions"][undo["restored_revision"] - 1] if undo["restored_revision"] <= len(store["versions"]) else None
        if restored is None:
            _err("NF-CBM-005", "undo 记录指向的恢复版本不存在", fix=_FIX_TAMPER)
        current_ok = _doc_descends_from(store, undo["restored_doc_digest"], undo["restored_revision"])
        exact = doc["doc_digest"] == undo["restored_doc_digest"]
        if not current_ok:
            _err("NF-CBM-003", "merge-show stale：撤销后的文档又被改写为不一致状态", fix=_FIX_STALE,
                 result={"stale": True, "merge_id": receipt["merge_id"], "status": status})
    out = {"schema": MERGE_SHOW_SCHEMA, "receipt": receipt, "status": status, "undo": undo, "branch": branch,
           "current": {"doc_id": receipt["doc_id"], "revision": doc["revision"], "doc_digest": doc["doc_digest"],
                       "content_digest": doc["content_digest"], "exact": exact, "descends_from_result": current_ok},
           "checks": {"receipt": True, "branch": True, "current": True, "undo": undo is not None}}
    out["show_digest"] = digest(out)
    return out


def list_all(root: Path) -> dict:
    """只读零写：扫 docs/branches/merges/undos，坏对象进 invalid（不静默跳过）。"""
    root = Path(root)
    invalid: list[dict] = []
    docs: list[dict] = []
    branches: list[dict] = []
    merges: list[dict] = []
    undos: list[dict] = []
    ddir = _docs_root(root)
    if ddir.is_dir() and not ddir.is_symlink():
        for p in sorted(ddir.glob("*.json")):
            stem = p.name[:-5]
            try:
                store = _verify_doc_disk(root, stem)
            except AppError as exc:
                invalid.append({"kind": "doc", "file": _rel(root, p), "code": exc.code, "message": exc.message})
                continue
            d = store["doc"]
            docs.append({"id": d["id"], "title": d["title"], "revision": d["revision"], "doc_digest": d["doc_digest"],
                         "content_digest": d["content_digest"], "versions": len(store["versions"])})
    elif ddir.exists():
        invalid.append({"kind": "doc", "file": DOCS_DIR, "code": "NF-CBM-005", "message": "content-docs 不是普通目录"})
    bdir = Path(root) / BRANCHES_DIR
    if bdir.is_dir() and not bdir.is_symlink():
        for p in sorted(bdir.glob("*.json")):
            stem = p.name[:-5]
            try:
                b = _verify_branch_disk(root, stem)
            except AppError as exc:
                invalid.append({"kind": "branch", "file": _rel(root, p), "code": exc.code, "message": exc.message})
                continue
            branches.append({"id": b["id"], "name": b["name"], "doc_id": b["doc_id"], "base_digest": b["base_digest"],
                             "working_digest": b["working_digest"], "revision": b["revision"], "status": b["status"],
                             "merge_id": b["merge_id"]})
    elif bdir.exists():
        invalid.append({"kind": "branch", "file": BRANCHES_DIR, "code": "NF-CBM-005", "message": "content-branches 不是普通目录"})
    mdir = Path(root) / MERGES_DIR
    if mdir.is_dir() and not mdir.is_symlink():
        for p in sorted(mdir.glob("*.json")):
            stem = p.name[:-5]
            try:
                r = _load_receipt(root, stem, missing_code="NF-CBM-005")
            except AppError as exc:
                invalid.append({"kind": "merge", "file": _rel(root, p), "code": exc.code, "message": exc.message})
                continue
            undo = _load_undo(root, stem) if _undo_path(root, stem).exists() else None
            merges.append({"merge_id": r["merge_id"], "branch_id": r["branch_id"], "doc_id": r["doc_id"],
                           "base_digest": r["base_digest"], "ours_digest": r["ours_digest"],
                           "theirs_digest": r["theirs_digest"], "result_digest": r["result_digest"],
                           "preview_digest": r["preview_digest"], "receipt_digest": r["receipt_digest"],
                           "merged_revision": r["merged_doc"]["revision"], "by": r["by"], "at": r["at"],
                           "reason": r["reason"], "status": "undone" if undo else "applied",
                           "undo_digest": undo["undo_digest"] if undo else None})
    elif mdir.exists():
        invalid.append({"kind": "merge", "file": MERGES_DIR, "code": "NF-CBM-005", "message": "content-merges 不是普通目录"})
    udir = Path(root) / UNDOS_DIR
    if udir.is_dir() and not udir.is_symlink():
        for p in sorted(udir.glob("*.json")):
            stem = p.name[:-5]
            try:
                if not MERGE_ID_RE.fullmatch(stem):
                    _err("NF-CBM-005", "undo 文件名非法", fix=_FIX_TAMPER)
                u = _load_undo(root, stem)
            except AppError as exc:
                invalid.append({"kind": "undo", "file": _rel(root, p), "code": exc.code, "message": exc.message})
                continue
            undos.append({"merge_id": u["merge_id"], "doc_id": u["doc_id"], "restored_revision": u["restored_revision"],
                          "restored_doc_digest": u["restored_doc_digest"], "undo_digest": u["undo_digest"],
                          "archived_version": u["archived_version"]})
    elif udir.exists():
        invalid.append({"kind": "undo", "file": UNDOS_DIR, "code": "NF-CBM-005", "message": "content-merge-undos 不是普通目录"})
    out = {"schema": LIST_SCHEMA, "docs": docs, "branches": branches, "merges": merges, "undos": undos,
           "invalid": invalid, "counts": {"docs": len(docs), "branches": len(branches), "merges": len(merges),
                                          "undos": len(undos), "invalid": len(invalid)}}
    out["list_digest"] = digest(out)
    return out


# --------------------------------------------------------------------------- verify

def _verify_collect(root: Path) -> tuple[dict, list[dict], dict]:
    root = Path(root)
    issues: list[dict] = []
    counts = {"docs": 0, "versions": 0, "branches": 0, "merges": 0, "undos": 0}
    doc_stores: dict[str, dict] = {}
    branches: dict[str, dict] = {}
    receipts: dict[str, dict] = {}
    undos: dict[str, dict] = {}

    def issue(code: str, message: str, path: str) -> None:
        issues.append({"code": code, "message": message, "path": path})

    ddir = _docs_root(root)
    if ddir.exists():
        if ddir.is_symlink() or not ddir.is_dir():
            issue("NF-CBM-005", "content-docs 不是普通目录", DOCS_DIR)
        else:
            for p in sorted(ddir.iterdir()):
                if p.name == VERSIONS_DIR:
                    continue
                if p.is_dir() or p.is_symlink() or not p.name.endswith(".json"):
                    issue("NF-CBM-005", f"content-docs 下有多余/非法条目: {p.name}", _rel(root, p))
                    continue
                stem = p.name[:-5]
                try:
                    store = _verify_doc_disk(root, stem)
                except AppError as exc:
                    issue(exc.code if exc.code in ("NF-CBM-003", "NF-CBM-005") else "NF-CBM-005", exc.message, _rel(root, p))
                    continue
                doc_stores[stem] = store
                counts["docs"] += 1
                counts["versions"] += len(store["versions"])
            vroot = ddir / VERSIONS_DIR
            if vroot.exists() and (vroot.is_symlink() or not vroot.is_dir()):
                issue("NF-CBM-005", "content-docs/versions 不是普通目录", _rel(root, vroot))
            elif vroot.is_dir():
                stems = {p.name[:-5] for p in ddir.glob("*.json")}
                for vp in sorted(vroot.iterdir()):
                    if vp.name not in stems or vp.is_symlink() or not vp.is_dir():
                        issue("NF-CBM-005", f"versions 下有多余/非法条目: {vp.name}", _rel(root, vp))
    # receipts
    mdir = Path(root) / MERGES_DIR
    if mdir.exists():
        if mdir.is_symlink() or not mdir.is_dir():
            issue("NF-CBM-005", "content-merges 不是普通目录", MERGES_DIR)
        else:
            for p in sorted(mdir.iterdir()):
                if p.is_dir() or p.is_symlink() or not p.name.endswith(".json"):
                    issue("NF-CBM-005", f"content-merges 下有多余/非法条目: {p.name}", _rel(root, p))
                    continue
                stem = p.name[:-5]
                try:
                    receipts[stem] = _load_receipt(root, stem)
                    counts["merges"] += 1
                except AppError as exc:
                    issue(exc.code if exc.code in ("NF-CBM-003", "NF-CBM-005") else "NF-CBM-005", exc.message, _rel(root, p))
    # undo records
    udir = Path(root) / UNDOS_DIR
    if udir.exists():
        if udir.is_symlink() or not udir.is_dir():
            issue("NF-CBM-005", "content-merge-undos 不是普通目录", UNDOS_DIR)
        else:
            for p in sorted(udir.iterdir()):
                if p.is_dir() or p.is_symlink() or not p.name.endswith(".json"):
                    issue("NF-CBM-005", f"content-merge-undos 下有多余/非法条目: {p.name}", _rel(root, p))
                    continue
                stem = p.name[:-5]
                try:
                    if not MERGE_ID_RE.fullmatch(stem):
                        _err("NF-CBM-005", "undo 文件名不是 mrg_<16hex>.json", fix=_FIX_TAMPER)
                    rec = _load_undo(root, stem)
                    assert rec is not None
                    undos[stem] = rec
                    counts["undos"] += 1
                except AppError as exc:
                    issue("NF-CBM-005", exc.message, _rel(root, p))
    # branches
    bdir = Path(root) / BRANCHES_DIR
    if bdir.exists():
        if bdir.is_symlink() or not bdir.is_dir():
            issue("NF-CBM-005", "content-branches 不是普通目录", BRANCHES_DIR)
        else:
            for p in sorted(bdir.iterdir()):
                if p.is_dir() or p.is_symlink() or not p.name.endswith(".json"):
                    issue("NF-CBM-005", f"content-branches 下有多余/非法条目: {p.name}", _rel(root, p))
                    continue
                stem = p.name[:-5]
                try:
                    b = _verify_branch_disk(root, stem)
                except AppError as exc:
                    issue(exc.code if exc.code in ("NF-CBM-002", "NF-CBM-003", "NF-CBM-005") else "NF-CBM-005", exc.message, _rel(root, p))
                    continue
                branches[stem] = b
                counts["branches"] += 1

    # cross: receipts ↔ branch ↔ doc versions ↔ undo/archived version
    for mid, rec in sorted(receipts.items()):
        doc_id = rec["doc_id"]
        branch = branches.get(rec["branch_id"])
        store = doc_stores.get(doc_id)
        if branch is None:
            issue("NF-CBM-005", f"回执 {mid} 引用的支线 {rec['branch_id']} 缺失或无效", MERGES_DIR + "/" + mid + ".json")
        else:
            if branch["status"] != "merged" or branch["merge_id"] != mid:
                issue("NF-CBM-005", f"支线 {branch['id']} 状态/merge_id 与回执 {mid} 不一致", BRANCHES_DIR + "/" + branch["id"] + ".json")
            if branch["doc_id"] != doc_id or branch["working_digest"] != rec["ours_digest"] or branch["base_digest"] != rec["base_digest"] or branch["base_revision"] != rec["base_revision"]:
                issue("NF-CBM-005", f"支线 {branch['id']} 的 doc/base/ours 与回执 {mid} 不一致", BRANCHES_DIR + "/" + branch["id"] + ".json")
            if branch["base_snapshot"] != rec["base_snapshot"] or branch["working"] != rec["ours_snapshot"]:
                issue("NF-CBM-005", f"支线 {branch['id']} 的快照与回执 {mid} 不一致", BRANCHES_DIR + "/" + branch["id"] + ".json")
        if store is None:
            issue("NF-CBM-005", f"回执 {mid} 引用的文档 {doc_id} 缺失或无效", MERGES_DIR + "/" + mid + ".json")
            continue
        doc = store["doc"]
        merged_doc = rec["merged_doc"]
        prev_rev = rec["previous_revision"]
        versions = store["versions"]
        # 前一个版本必须仍在版本链中（当前 revision 可能更大：合并后又编辑）
        if prev_rev > len(versions):
            issue("NF-CBM-005", f"回执 {mid} 的 previous_revision {prev_rev} 超出文档版本链", MERGES_DIR + "/" + mid + ".json")
            continue
        prev_doc = versions[prev_rev - 1]
        if prev_doc["doc_digest"] != rec["previous_doc_digest"] or prev_doc["content_digest"] != rec["previous_content_digest"]:
            issue("NF-CBM-005", f"回执 {mid} 的 previous digest 与文档 v{prev_rev} 不符", MERGES_DIR + "/" + mid + ".json")
        if sha256_hex(canonical_bytes(prev_doc)) != rec["previous_file_sha256"]:
            issue("NF-CBM-005", f"回执 {mid} 的 previous_file_sha256 与文档 v{prev_rev} 不符", MERGES_DIR + "/" + mid + ".json")
        if merged_doc["history"][:-1] != prev_doc["history"]:
            issue("NF-CBM-005", f"回执 {mid} 的 merged_doc.history 前缀与合并前版本不符", MERGES_DIR + "/" + mid + ".json")
        if merged_doc["history"][-1]["changed"] != _diff_paths(_content_from_doc(prev_doc), _content_from_doc(merged_doc)):
            issue("NF-CBM-005", f"回执 {mid} 的 history.changed 与逐路径差异不符", MERGES_DIR + "/" + mid + ".json")
        undo = undos.get(mid)
        arch = _archived_version_path(root, doc_id, mid)
        vpath = _version_path(root, doc_id, merged_doc["revision"])
        if undo is not None:
            if undo["doc_id"] != doc_id or undo["branch_id"] != rec["branch_id"]:
                issue("NF-CBM-005", f"undo {mid} 的 doc/branch 与回执不符", UNDOS_DIR + "/" + mid + ".json")
            if undo["restored_revision"] != prev_rev or undo["restored_doc_digest"] != rec["previous_doc_digest"] or undo["restored_content_digest"] != rec["previous_content_digest"] or undo["restored_file_sha256"] != rec["previous_file_sha256"]:
                issue("NF-CBM-005", f"undo {mid} 的恢复字段与回执不符", UNDOS_DIR + "/" + mid + ".json")
            if undo["undone_revision"] != merged_doc["revision"] or undo["undone_doc_digest"] != merged_doc["doc_digest"]:
                issue("NF-CBM-005", f"undo {mid} 的 undone 字段与 merged_doc 不符", UNDOS_DIR + "/" + mid + ".json")
            if undo["archived_version"] != _rel(root, arch) or undo["archived_file_sha256"] != sha256_hex(canonical_bytes(merged_doc)):
                issue("NF-CBM-005", f"undo {mid} 的归档路径/sha 与预期不符", UNDOS_DIR + "/" + mid + ".json")
            if not arch.is_file() or arch.is_symlink() or arch.read_bytes() != canonical_bytes(merged_doc):
                issue("NF-CBM-005", f"undo {mid} 的归档合并版本缺失/内容不符", _rel(root, arch))
            if vpath.exists() or vpath.is_symlink():
                issue("NF-CBM-005", f"undo {mid} 后合并版本仍留在版本根: {_rel(root, vpath)}", _rel(root, vpath))
            if not _doc_descends_from(store, undo["restored_doc_digest"], undo["restored_revision"]):
                issue("NF-CBM-003", f"undo {mid} 后当前文档不再是恢复版本或其后续编辑（stale）", DOCS_DIR + "/" + doc_id + ".json")
        else:
            if not vpath.is_file() or vpath.is_symlink() or vpath.read_bytes() != canonical_bytes(merged_doc):
                issue("NF-CBM-005", f"回执 {mid} 的合并版本文件 v{merged_doc['revision']}.json 缺失/内容不符", _rel(root, vpath))
            if not _doc_descends_from(store, merged_doc["doc_digest"], merged_doc["revision"]):
                issue("NF-CBM-003", f"回执 {mid} 的合并结果不再是当前文档或其历史版本（stale）", DOCS_DIR + "/" + doc_id + ".json")
    # undo records must have receipts
    for mid, undo in sorted(undos.items()):
        if mid not in receipts:
            issue("NF-CBM-005", f"undo {mid} 没有对应合并回执", UNDOS_DIR + "/" + mid + ".json")
    # branches cross: merged ↔ receipt; open must have no receipt
    for bid, branch in sorted(branches.items()):
        if branch["status"] == "merged":
            if branch["merge_id"] not in receipts or receipts[branch["merge_id"]]["branch_id"] != bid:
                issue("NF-CBM-005", f"支线 {bid} 标 merged 但缺少匹配回执 {branch['merge_id']}", BRANCHES_DIR + "/" + bid + ".json")
        else:
            for mid, rec in receipts.items():
                if rec["branch_id"] == bid:
                    issue("NF-CBM-005", f"支线 {bid} 仍为 open 但存在回执 {mid}", BRANCHES_DIR + "/" + bid + ".json")
    # archived files must be referenced by an undo record
    for did, store in doc_stores.items():
        done = _versions_dir(root, did) / UNDONE_DIR
        if done.is_dir() and not done.is_symlink():
            for p in sorted(done.iterdir()):
                stem = p.stem
                if not p.is_file() or p.is_symlink() or not p.name.endswith(".json") or stem not in undos:
                    issue("NF-CBM-005", f"文档 {did} 的 undone 归档含无主/非法文件: {p.name}", _rel(root, p))
                    continue
                undo = undos[stem]
                if undo["doc_id"] != did or undo["archived_version"] != _rel(root, p):
                    issue("NF-CBM-005", f"归档 {p.name} 与 undo 记录不匹配", _rel(root, p))
                elif p.read_bytes() != canonical_bytes(receipts[stem]["merged_doc"]):
                    issue("NF-CBM-005", f"归档 {p.name} 字节与 merged_doc 不符", _rel(root, p))
    return counts, issues, {"docs": doc_stores, "branches": branches, "receipts": receipts, "undos": undos}


def verify(root: Path, target: Any = None) -> dict:
    root = Path(root)
    scope = {"kind": "all", "id": None}
    if target is not None:
        if not isinstance(target, str) or not target:
            _err("NF-CBM-001", "verify 目标必须是 doc_/brc_/mrg_ id 或名称")
        if DOC_ID_RE.fullmatch(target):
            scope = {"kind": "doc", "id": target}
            if not _doc_path(root, target).exists():
                _err("NF-CBM-002", f"verify 目标文档不存在: {target}", fix=_FIX_NEST)
        elif BRANCH_ID_RE.fullmatch(target):
            scope = {"kind": "branch", "id": target}
            if not _branch_path(root, target).exists():
                _err("NF-CBM-002", f"verify 目标支线不存在: {target}", fix=_FIX_NEST)
        elif MERGE_ID_RE.fullmatch(target):
            scope = {"kind": "merge", "id": target}
            if not _receipt_path(root, target).exists():
                _err("NF-CBM-002", f"verify 目标合并回执不存在: {target}", fix=_FIX_NEST)
        else:
            # 名称：先按 branch name 找，再按 doc title 找
            try:
                scope = {"kind": "branch", "id": _resolve_branch_id(root, target)}
            except AppError:
                try:
                    scope = {"kind": "doc", "id": _resolve_doc_id(root, target)}
                except AppError:
                    _err("NF-CBM-002", f"verify 目标不存在: {target}", fix=_FIX_NEST)
    counts, issues, _stores = _verify_collect(root)
    if issues:
        tamper = [i for i in issues if i["code"] == "NF-CBM-005"]
        stale = [i for i in issues if i["code"] == "NF-CBM-003"]
        first = tamper[0] if tamper else (stale[0] if stale else issues[0])
        code = first["code"] if first["code"] in ("NF-CBM-003", "NF-CBM-005") else "NF-CBM-005"
        _err(code, f"verify 失败：{len(issues)} 项问题；首项 {first['path']}: {first['message']}",
             fix=_FIX_TAMPER if code == "NF-CBM-005" else _FIX_STALE,
             result={"verified": False, "issues": issues, "issue_count": len(issues), "scope": scope,
                     "counts": counts})
    out = {"schema": VERIFY_SCHEMA, "verified": True, "scope": scope, "target": target, "counts": counts,
           "checks": {"docs": True, "branches": True, "receipts": True, "undos": True, "cross": True}}
    out["verify_digest"] = digest(out)
    return out

