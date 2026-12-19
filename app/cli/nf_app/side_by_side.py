"""V7-70 并排对比视图（Side-by-side compare view）：nf-side-by-side-view/1。

给定左右两个真实源（kind doc|version|form 的 UTF-8 文本文件，--root 相对路径），按行
SequenceMatcher 对齐为 rows（equal|changed|added|removed），每行带 highlight{kind,label,mark}
文本标签/符号（不只靠颜色）。记录落盘 <root>/side-by-side-views/<sbs_id>.json（canonical+LF）。
只读命令：show / view --offset --limit [--all] / scroll --to-row|--offset|--ratio / jump ROW --side /
verify / list。只读零写；verify 独立复算 schema/id/ref digest/view_digest/行语义/由当前源重算 rows：
篡改→invalid NF-SBS-003；源变/缺或 --expect-digest 不符→stale NF-SBS-004；jump 请求侧无源→NF-SBS-005。
纯 Python；未接 Rust op / capability-registry / MCP / Studio / TUI。
"""
from __future__ import annotations

import difflib
import copy as _copy
import os
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import Any

from .canonical import JsonParseError, canonical_bytes, canonical_text, digest, loads_strict, sha256_hex
from .errors import AppError
from .paths import schema_dir

NL = chr(10)
REF_SCHEMA = "nf-side-by-side-ref/1"
ID_SCHEMA = "nf-side-by-side-id/1"
SCHEMA = "nf-side-by-side-view/1"
OP_SCHEMA = "nf-side-by-side-operation/1"
SHOW_SCHEMA = "nf-side-by-side-show/1"
WINDOW_SCHEMA = "nf-side-by-side-window/1"
SCROLL_SCHEMA = "nf-side-by-side-scroll/1"
JUMP_SCHEMA = "nf-side-by-side-jump/1"
VERIFY_SCHEMA = "nf-side-by-side-verify/1"
LIST_SCHEMA = "nf-side-by-side-list/1"
SCHEMA_FILES = {
    "view": "nf-side-by-side-view.schema.json",
    "operation": "nf-side-by-side-operation.schema.json",
    "show": "nf-side-by-side-show.schema.json",
    "window": "nf-side-by-side-window.schema.json",
    "scroll": "nf-side-by-side-scroll.schema.json",
    "jump": "nf-side-by-side-jump.schema.json",
    "verify": "nf-side-by-side-verify.schema.json",
    "list": "nf-side-by-side-list.schema.json",
}
VIEWS_REL = "side-by-side-views"
GENERATOR = "nf-side-by-side"
KINDS = ("doc", "version", "form")
OPS = ("equal", "changed", "added", "removed")
HIGHLIGHTS = {
    "equal": {"kind": "equal", "label": "相同", "mark": "="},
    "changed": {"kind": "changed", "label": "改动", "mark": "~"},
    "added": {"kind": "added", "label": "新增", "mark": "+"},
    "removed": {"kind": "removed", "label": "删除", "mark": "-"},
}
LEGEND = [HIGHLIGHTS[op] for op in OPS]
MAX_SOURCE_BYTES = 1048576
MAX_VIEW_BYTES = 8 * 1024 * 1024
MAX_ROWS = 5000
MAX_LIMIT = 500
DEFAULT_LIMIT = 20
MAX_LINE_CHARS = 100000
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,3})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
ID_RE = re.compile(r"^sbs_[0-9a-f]{16}$")
RATIO_RE = re.compile(r"^(?:0(?:\.[0-9]{1,6})?|1(?:\.0{1,6})?)$")
INT_RE = re.compile(r"^-?[0-9]{1,9}$")
# 只读视图/滚动/jump 每次都会独立复算摘要；同进程同字节的重复读取可复用校验结果。
# 缓存键包含视图原始字节摘要 + 左右源文件当前字节摘要 + 根路径，任一字节变化都会失效。
_INSPECT_CACHE: dict[Any, Any] = {}
_INSPECT_CACHE_MAX = 128


# --------------------------------------------------------------------------- helpers
def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, path=path, result=result)


def _issue(code: str, kind: str, message: str, path: str | None = None) -> dict:
    out: dict[str, Any] = {"code": code, "kind": kind, "message": message}
    if path is not None:
        out["path"] = path
    return out


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _valid_at(value: Any) -> bool:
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
    if not _valid_at(at):
        _err("NF-SBS-001", f"--at 必须是合法 ISO8601 UTC 时间（如 2026-12-19T12:30:00Z）：{at!r}")
    return str(at)


def _actor(by: Any) -> str:
    if by is None:
        return GENERATOR
    if (not isinstance(by, str) or not (1 <= len(by) <= 80) or by.strip() != by
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in by)):
        _err("NF-SBS-001", f"--by 非法（须 1..80 字符、无控制字符/首尾空白）：{by!r}")
    return by


def _default_root() -> Path:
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
    return Path(root).expanduser().resolve() if root else _default_root()


def _schema_path(file_name: str) -> Path:
    return schema_dir() / "side_by_side" / file_name


@lru_cache(maxsize=None)
def _validator(key: str):
    from jsonschema import Draft202012Validator

    schema = loads_strict(_schema_path(SCHEMA_FILES[key]).read_bytes())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _fmt_err_path(err) -> str:
    parts = [str(x) for x in err.absolute_path]
    return "/" + "/".join(parts) if parts else "/"


def _schema_errors(obj: Any, key: str) -> list[dict]:
    errs = sorted(_validator(key).iter_errors(obj), key=lambda e: (_fmt_err_path(e), str(e.message)))
    return [{"path": _fmt_err_path(e), "message": str(e.message)[:400]} for e in errs]


def _display_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _has_sep(ref: str) -> bool:
    return ("/" in ref) or (os.sep in ref) or ((os.altsep or "/") in ref)


def _preview(value: Any, limit: int = 220) -> str:
    try:
        text = canonical_text(value)
    except Exception:
        text = repr(value)
    return text if len(text) <= limit else text[:limit] + "…"


def _text_preview(text: str, limit: int = 160) -> str:
    one = text.replace("\t", "\\t")
    return one if len(one) <= limit else one[:limit] + "…"


def _safe_rel(path: Any) -> bool:
    if not isinstance(path, str) or not path or len(path) > 400:
        return False
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in path) or "\\" in path or ":" in path:
        return False
    if path.startswith("/"):
        return False
    parts = path.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def _as_int(value: Any, name: str, *, allow_none: bool = False) -> int | None:
    if value is None:
        if allow_none:
            return None
        _err("NF-SBS-001", f"{name} 不能为空")
    if isinstance(value, bool):
        _err("NF-SBS-001", f"{name} 必须是整数：{value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and INT_RE.fullmatch(value.strip()):
        return int(value.strip())
    _err("NF-SBS-001", f"{name} 必须是整数：{value!r}")
    return None


def _norm_hex(value: Any, name: str = "--expect-digest") -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not HEX64_RE.fullmatch(value):
        _err("NF-SBS-001", f"{name} 必须是 64 位小写十六进制 sha256：{value!r}")
    return value


def _parse_ratio(value: Any) -> tuple[Fraction, str]:
    if isinstance(value, bool) or value is None:
        _err("NF-SBS-001", f"--ratio 必须是 0..1 的小数（最多 6 位小数）：{value!r}")
    if isinstance(value, (int, float)):
        text = repr(value)
    elif isinstance(value, str):
        text = value.strip()
    else:
        _err("NF-SBS-001", f"--ratio 必须是 0..1 的小数：{value!r}")
        return Fraction(0), "0"
    if not RATIO_RE.fullmatch(text):
        _err("NF-SBS-001", f"--ratio 必须在 0..1 之间且最多 6 位小数（如 0 / 0.5 / 1）：{value!r}")
    try:
        dec = Decimal(text)
    except InvalidOperation:
        _err("NF-SBS-001", f"--ratio 不是合法小数：{value!r}")
        return Fraction(0), "0"
    frac = Fraction(dec)
    shown = format(dec.normalize(), "f")
    if shown in ("-0", ""):
        shown = "0"
    return frac, shown


# --------------------------------------------------------------------------- refs / sources / rows
def _make_ref(label: str, kind: str, path: str, raw: bytes) -> dict:
    core = {
        "schema": REF_SCHEMA, "label": label, "kind": kind, "path": path,
        "sha256": sha256_hex(raw), "bytes": len(raw),
    }
    ref: dict[str, Any] = {k: core[k] for k in ("label", "kind", "path", "sha256", "bytes")}
    ref["digest"] = digest(core)
    return ref


def _ref_digest(ref: dict) -> str:
    return digest({
        "schema": REF_SCHEMA, "label": ref["label"], "kind": ref["kind"], "path": ref["path"],
        "sha256": ref["sha256"], "bytes": ref["bytes"],
    })


def _norm_label(label: Any, source_path: str, flag: str) -> str:
    if label is None:
        label = source_path.rsplit("/", 1)[-1]
    if (not isinstance(label, str) or not (1 <= len(label) <= 80) or label.strip() != label
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in label)):
        _err("NF-SBS-001", f"{flag} 须为 1..80 字符、无控制字符/首尾空白：{label!r}")
    return label


def _read_source(root: Path, path: Any, *, flag: str = "--left/--right") -> tuple[bytes, str]:
    if not _safe_rel(path):
        _err("NF-SBS-001", f"{flag} 源路径非法（须 --root 内相对 POSIX 路径，禁止绝对路径/../反斜杠/冒号/控制符）：{path!r}")
    assert isinstance(path, str)
    target = (root / path).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        _err("NF-SBS-001", f"{flag} 源路径越出 --root：{path!r}")
    if not target.is_file():
        _err("NF-SBS-002", f"源文件不存在或不是普通文件：{path}（须先放于 --root 内真实文件）", path=path)
    try:
        raw = target.read_bytes()
    except OSError as exc:
        _err("NF-SBS-002", f"源文件不可读：{path}：{exc}", path=path)
    if len(raw) > MAX_SOURCE_BYTES:
        _err("NF-SBS-001", f"源文件 {path} 超过 {MAX_SOURCE_BYTES} 字节上限", path=path)
    if raw.startswith(b"\xef\xbb\xbf"):
        _err("NF-SBS-001", f"源文件 {path} 禁止 UTF-8 BOM", path=path)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        _err("NF-SBS-001", f"源文件 {path} 不是 UTF-8：{exc}", path=path)
    if "\x00" in text:
        _err("NF-SBS-001", f"源文件 {path} 含 NUL 控制字符", path=path)
    return raw, text


def make_rows(left_text: str, right_text: str) -> tuple[list[dict], dict]:
    """按行对齐：SequenceMatcher opcodes；replace 先逐行配对为 changed，余下 removed/added。"""
    a, b = left_text.splitlines(), right_text.splitlines()
    rows: list[dict] = []
    counts = {"equal": 0, "changed": 0, "added": 0, "removed": 0, "total": 0}

    def emit(op: str, lno: int | None, rno: int | None) -> None:
        row: dict[str, Any] = {"index": len(rows), "op": op}
        if lno is not None:
            row["left"] = {"line": lno, "text": a[lno - 1]}
        if rno is not None:
            row["right"] = {"line": rno, "text": b[rno - 1]}
        row["highlight"] = dict(HIGHLIGHTS[op])
        rows.append(row)
        counts[op] += 1

    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                emit("equal", i1 + k + 1, j1 + k + 1)
        elif tag == "replace":
            paired = min(i2 - i1, j2 - j1)
            for k in range(paired):
                emit("changed", i1 + k + 1, j1 + k + 1)
            for k in range(paired, i2 - i1):
                emit("removed", i1 + k + 1, None)
            for k in range(paired, j2 - j1):
                emit("added", None, j1 + k + 1)
        elif tag == "delete":
            for k in range(i1, i2):
                emit("removed", k + 1, None)
        elif tag == "insert":
            for k in range(j1, j2):
                emit("added", None, k + 1)
    counts["total"] = len(rows)
    return rows, counts


def _count_rows(rows: list[dict]) -> dict:
    tally = {"equal": 0, "changed": 0, "added": 0, "removed": 0, "total": len(rows)}
    for row in rows:
        op = row.get("op") if isinstance(row, dict) else None
        if op in tally:
            tally[op] += 1
    return tally


def _make_id(left_ref: dict, right_ref: dict, by: str, at: str) -> str:
    return "sbs_" + digest({
        "schema": ID_SCHEMA, "left_ref": left_ref["digest"], "right_ref": right_ref["digest"],
        "by": by, "created_at": at,
    })[:16]


def build_view(left_ref: dict, left_text: str, right_ref: dict, right_text: str, *, by: str, at: str) -> dict:
    rows, counts = make_rows(left_text, right_text)
    rec: dict[str, Any] = {
        "schema": SCHEMA, "id": _make_id(left_ref, right_ref, by, at), "version": 1,
        "created_at": at, "by": by, "left_ref": left_ref, "right_ref": right_ref,
        "rows": rows, "counts": counts, "row_count": len(rows),
    }
    rec["view_digest"] = digest(rec)
    return rec


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp." + str(os.getpid()))
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------- create
def create(root: Path | str | None, left: Any, right: Any, *, left_kind: Any = "doc", right_kind: Any = "doc",
           left_label: Any = None, right_label: Any = None, by: Any = None, at: Any = None) -> dict:
    rt = _root(root)
    at_ = _norm_at(at)
    by_ = _actor(by)
    if left_kind not in KINDS:
        _err("NF-SBS-001", f"--left-kind 只能是 doc|version|form：{left_kind!r}")
    if right_kind not in KINDS:
        _err("NF-SBS-001", f"--right-kind 只能是 doc|version|form：{right_kind!r}")
    raw_l, text_l = _read_source(rt, left, flag="--left")
    raw_r, text_r = _read_source(rt, right, flag="--right")
    assert isinstance(left, str) and isinstance(right, str)
    ll = _norm_label(left_label, left, "--left-label")
    rl = _norm_label(right_label, right, "--right-label")
    left_ref = _make_ref(ll, left_kind, left, raw_l)
    right_ref = _make_ref(rl, right_kind, right, raw_r)
    if len(text_l.splitlines()) + len(text_r.splitlines()) > MAX_ROWS:
        _err("NF-SBS-001", f"对齐行数超过上限 {MAX_ROWS}（两侧行数之和过大）")
    rec = build_view(left_ref, text_l, right_ref, text_r, by=by_, at=at_)
    if rec["row_count"] > MAX_ROWS:
        _err("NF-SBS-001", f"对齐行数 {rec['row_count']} 超过上限 {MAX_ROWS}")
    path = rt / VIEWS_REL / (rec["id"] + ".json")
    if path.exists() and not path.is_file():
        _err("NF-SBS-005", f"视图落点不是普通文件，拒绝覆盖：{path}")
    existed = path.is_file()
    if existed:
        try:
            existing = loads_strict(path.read_bytes())
        except (OSError, JsonParseError):
            existing = None
        if existing != rec:
            _err("NF-SBS-005", f"同 id 的并排视图已存在且内容不同或已损坏，拒绝覆盖：sid={rec['id']}（换 --at 或换源）", path=_display_path(path, rt))
        action, changed, written = "already", False, False
    else:
        _atomic_write(path, canonical_bytes(rec) + bytes([10]))
        action, changed, written = "created", True, True
    out: dict[str, Any] = {
        "schema": OP_SCHEMA, "action": action, "changed": changed, "written": written,
        "id": rec["id"], "view_path": _display_path(path, rt), "view_digest": rec["view_digest"],
        "left_ref": left_ref, "right_ref": right_ref, "counts": rec["counts"], "row_count": rec["row_count"],
        "view": rec, "operation_digest": "",
    }
    out["operation_digest"] = digest({k: v for k, v in out.items() if k != "operation_digest"})
    return out


# --------------------------------------------------------------------------- inspect / verify
def _source_check(root: Path, side: str, ref: dict, issues: list[dict]) -> str | None:
    base = "/" + side + "_ref"
    path = ref.get("path")
    if not _safe_rel(path):
        issues.append(_issue("source_path_invalid", "integrity", f"{side}_ref.path 不是 --root 内的安全相对路径：{path!r}", base + "/path"))
        return None
    target = (root / path).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        issues.append(_issue("source_path_invalid", "integrity", f"{side}_ref.path 越出 --root：{path!r}", base + "/path"))
        return None
    if not target.is_file():
        issues.append(_issue("source_missing", "stale", f"{side} 侧源文件缺失：{path}", base + "/path"))
        return None
    try:
        raw = target.read_bytes()
    except OSError as exc:
        issues.append(_issue("source_unreadable", "stale", f"{side} 侧源文件不可读：{path}：{exc}", base + "/path"))
        return None
    if len(raw) > MAX_SOURCE_BYTES:
        issues.append(_issue("source_too_large", "stale", f"{side} 侧源文件超过大小上限：{path}", base + "/path"))
        return None
    if sha256_hex(raw) != ref.get("sha256") or len(raw) != ref.get("bytes"):
        issues.append(_issue("source_changed", "stale", f"{side} 侧源文件 {path} 字节已变（sha256/bytes 与视图记录不符）；视图 stale，请重新 create", base + "/sha256"))
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        issues.append(_issue("source_text_invalid", "stale", f"{side} 侧源文件 {path} 不是 UTF-8", base + "/path"))
        return None
    if raw.startswith(b"\xef\xbb\xbf") or "\x00" in text:
        issues.append(_issue("source_text_invalid", "stale", f"{side} 侧源文件 {path} 带 BOM 或 NUL", base + "/path"))
        return None
    return text


def _structural_issues(doc: dict, issues: list[dict]) -> None:
    rows = doc.get("rows")
    if not isinstance(rows, list):
        return
    rc = len(rows)
    if doc.get("row_count") != rc:
        issues.append(_issue("row_count_mismatch", "integrity", f"row_count={doc.get('row_count')!r} 与 rows 长度 {rc} 不符", "/row_count"))
    last = {"left": 0, "right": 0}
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        op = row.get("op")
        if row.get("index") != i:
            issues.append(_issue("row_index_invalid", "integrity", f"rows[{i}].index={row.get('index')!r} 必须等于位置 {i}", f"/rows/{i}/index"))
        if op in HIGHLIGHTS and row.get("highlight") != HIGHLIGHTS[op]:
            issues.append(_issue("highlight_mismatch", "integrity", f"row #{i} (op={op}) highlight 必须为固定文本标签 {HIGHLIGHTS[op]}", f"/rows/{i}/highlight"))
        has_l, has_r = "left" in row, "right" in row
        if op in ("equal", "changed") and not (has_l and has_r):
            issues.append(_issue("row_presence_invalid", "integrity", f"row #{i} op={op} 必须同时有 left 与 right", f"/rows/{i}"))
        elif op == "added" and not (has_r and not has_l):
            issues.append(_issue("row_presence_invalid", "integrity", f"row #{i} op=added 只能有 right（不得有 left）", f"/rows/{i}"))
        elif op == "removed" and not (has_l and not has_r):
            issues.append(_issue("row_presence_invalid", "integrity", f"row #{i} op=removed 只能有 left（不得有 right）", f"/rows/{i}"))
        if op == "equal" and has_l and has_r and isinstance(row.get("left"), dict) and isinstance(row.get("right"), dict):
            if row["left"].get("text") != row["right"].get("text"):
                issues.append(_issue("equal_row_mismatch", "integrity", f"row #{i} op=equal 的左右文本必须相同", f"/rows/{i}"))
        for side, present in (("left", has_l), ("right", has_r)):
            if present and isinstance(row.get(side), dict):
                ln = row[side].get("line")
                if isinstance(ln, int) and not isinstance(ln, bool):
                    if ln <= last[side]:
                        issues.append(_issue("row_order_invalid", "integrity", f"row #{i} {side}.line={ln} 未严格递增（上一行 {last[side]}）", f"/rows/{i}/{side}/line"))
                    last[side] = ln
    if doc.get("counts") != _count_rows(rows):
        issues.append(_issue("counts_mismatch", "integrity", f"counts 与 rows 实际统计不符：声明 {doc.get('counts')} 实际 {_count_rows(rows)}", "/counts"))


def _check_doc(doc: dict, root: Path, issues: list[dict]) -> None:
    if doc.get("view_digest") != digest({k: v for k, v in doc.items() if k != "view_digest"}):
        issues.append(_issue("view_digest_mismatch", "integrity", "view_digest 不复算（记录内容被改）", "/view_digest"))
    if not _valid_at(doc.get("created_at")):
        issues.append(_issue("created_at_invalid", "integrity", "created_at 不是合法 ISO8601 UTC 时间", "/created_at"))
    by = doc.get("by")
    if (not isinstance(by, str) or not (1 <= len(by) <= 80) or by.strip() != by
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in by)):
        issues.append(_issue("by_invalid", "integrity", "by 须为 1..80 字符、无控制字符/首尾空白", "/by"))
    for side in ("left_ref", "right_ref"):
        ref = doc[side]
        if ref.get("digest") != _ref_digest(ref):
            issues.append(_issue("ref_digest_mismatch", "integrity", f"{side}.digest 不复算（引用元数据 label/kind/path/sha256/bytes 被改）", "/" + side + "/digest"))
    try:
        expected_id = _make_id(doc["left_ref"], doc["right_ref"], doc["by"], doc["created_at"])
    except Exception:
        expected_id = None
    if expected_id != doc.get("id"):
        issues.append(_issue("view_id_mismatch", "integrity", "id 不是由 left_ref.digest/right_ref.digest/by/created_at 确定性派生", "/id"))
    texts: dict[str, str | None] = {}
    for side in ("left", "right"):
        texts[side] = _source_check(root, side, doc[side + "_ref"], issues)
    _structural_issues(doc, issues)
    if texts["left"] is not None and texts["right"] is not None:
        expected_rows, expected_counts = make_rows(texts["left"], texts["right"])
        if doc.get("rows") != expected_rows:
            first = None
            rows = doc.get("rows") if isinstance(doc.get("rows"), list) else []
            for i in range(max(len(rows), len(expected_rows))):
                got = rows[i] if i < len(rows) else None
                want = expected_rows[i] if i < len(expected_rows) else None
                if got != want:
                    first = i
                    break
            issues.append(_issue("view_recompute_mismatch", "integrity", f"由当前左右源重算的 rows 与记录不一致（首个不同 row #{first}）：rows/left/right/op/highlight 被改", "/rows"))
        if doc.get("counts") != expected_counts or doc.get("row_count") != len(expected_rows):
            issues.append(_issue("view_recompute_mismatch", "integrity", "由当前左右源重算的 counts/row_count 与记录不一致", "/counts"))


def _cache_source_token(root: Path, ref: Any) -> Any:
    """缓存失效令牌：反映该侧源文件当前真实字节；路径无效/缺失也各有确定令牌。"""
    if not isinstance(ref, dict):
        return ("no-ref", None)
    rel = ref.get("path")
    if not _safe_rel(rel):
        return ("invalid-path", rel if isinstance(rel, str) else None)
    try:
        target = (root / rel).resolve()
        target.relative_to(root.resolve())
    except (OSError, ValueError):
        return ("outside", rel)
    try:
        if not target.is_file():
            return ("missing", rel)
        raw = target.read_bytes()
    except OSError:
        return ("missing", rel)
    return ("bytes", rel, len(raw), sha256_hex(raw))


def _inspect_view(path: Path, root: Path) -> tuple[dict, Any]:
    item: dict[str, Any] = {"kind": "view", "path": _display_path(path, root), "id": None, "valid": False, "state": "invalid", "view_digest": None, "issues": []}
    issues: list[dict] = item["issues"]
    raw: bytes | None = None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        issues.append(_issue("view_unreadable", "integrity", "无法读取并排视图记录：" + str(exc)))
    doc: Any = None
    if raw is not None:
        if len(raw) > MAX_VIEW_BYTES:
            issues.append(_issue("view_too_large", "integrity", "并排视图记录超过大小上限"))
        else:
            try:
                doc = loads_strict(raw)
            except JsonParseError as exc:
                issues.append(_issue("view_unparseable", "integrity", "严格解析失败：" + str(exc)))
    if doc is not None and not isinstance(doc, dict):
        issues.append(_issue("view_schema_invalid", "integrity", "并排视图记录根必须是对象", "/"))
        doc = None
    cache_key: Any = None
    if isinstance(doc, dict) and raw is not None:
        cache_key = (str(root.resolve()), str(path), sha256_hex(raw), _cache_source_token(root, doc.get("left_ref")), _cache_source_token(root, doc.get("right_ref")))
        cached = _INSPECT_CACHE.get(cache_key)
        if cached is not None:
            return _copy.deepcopy(cached[0]), _copy.deepcopy(cached[1])
    if isinstance(doc, dict):
        if isinstance(doc.get("id"), str):
            item["id"] = doc["id"]
        if isinstance(doc.get("view_digest"), str):
            item["view_digest"] = doc["view_digest"]
        errs = _schema_errors(doc, "view")
        for e in errs[:30]:
            issues.append(_issue("view_schema_invalid", "integrity", e["message"], e["path"]))
        if not errs:
            _check_doc(doc, root, issues)
            if path.parent == (root / VIEWS_REL) and path.stem != doc.get("id"):
                issues.append(_issue("view_filename_mismatch", "integrity", f"视图文件名 {path.name} 与记录 id {doc.get('id')} 不一致", "/id"))
    integrity = any(i["kind"] == "integrity" for i in issues)
    stale = any(i["kind"] == "stale" for i in issues)
    item["valid"] = not integrity
    item["state"] = "invalid" if integrity else ("stale" if stale else "current")
    if cache_key is not None:
        if len(_INSPECT_CACHE) >= _INSPECT_CACHE_MAX:
            _INSPECT_CACHE.pop(next(iter(_INSPECT_CACHE)))
        _INSPECT_CACHE[cache_key] = (_copy.deepcopy(item), _copy.deepcopy(doc))
    return item, doc


def _locate_view(root: Path, ref: Any) -> Path:
    if not isinstance(ref, str) or not ref.strip() or "\x00" in ref:
        _err("NF-SBS-001", "VIEW 不能为空：须给 sbs_<16hex> id 或 --root 内视图文件路径")
    r = ref.strip()
    rt = root.resolve()
    if _has_sep(r) or r.endswith(".json"):
        p = Path(r).expanduser()
        cand = (p if p.is_absolute() else (root / p)).resolve()
        try:
            cand.relative_to(rt)
        except ValueError:
            _err("NF-SBS-001", f"视图文件路径必须位于 --root 内：{ref!r}")
        return cand
    if not ID_RE.fullmatch(r):
        _err("NF-SBS-001", f"VIEW 须为 sbs_<16hex> id 或 --root 内视图文件路径：{ref!r}")
    return rt / VIEWS_REL / (r + ".json")


def _require_view(root: Path | str | None, ref: Any) -> tuple[Path, Path, dict, dict]:
    rt = _root(root)
    path = _locate_view(rt, ref)
    if not path.is_file():
        _err("NF-SBS-002", f"找不到并排视图：{ref!r}（给 sbs_ id 或 --root 内 side-by-side-views/<id>.json；先 create）")
    item, doc = _inspect_view(path, rt)
    if not item["valid"]:
        first = item["issues"][0] if item["issues"] else {}
        _err("NF-SBS-003", "并排视图校验失败/被篡改，拒绝读取：[" + str(first.get("code")) + "] " + str(first.get("message")), path=first.get("path"), result=item)
    if item["state"] == "stale":
        first = next(i for i in item["issues"] if i["kind"] == "stale")
        _err("NF-SBS-004", "并排视图已 stale（源文件变化/缺失），拒绝读取：[" + str(first.get("code")) + "] " + str(first.get("message")), path=first.get("path"), result=item)
    assert isinstance(doc, dict)
    return rt, path, doc, item


def _expect(expect: Any, doc: dict, item: dict) -> None:
    if expect is not None and doc.get("view_digest") != expect:
        _err("NF-SBS-004", f"--expect-digest {expect[:12]}… 与当前 view_digest {str(doc.get('view_digest'))[:12]}… 不符（stale，零写）", result=item)


# --------------------------------------------------------------------------- renderers
def _row_line(row: dict) -> str:
    left, right = row.get("left"), row.get("right")
    ls = ("L" + str(left["line"]) + ":" + _text_preview(left["text"])) if left else "L-:—"
    rs = ("R" + str(right["line"]) + ":" + _text_preview(right["text"])) if right else "R-:—"
    hl = row["highlight"]
    return "#" + str(row["index"]) + " [" + hl["mark"] + "] " + hl["label"] + "(" + hl["kind"] + ") | " + ls + " | " + rs


def _legend_line() -> str:
    return "图例 legend: " + " · ".join(h["mark"] + " " + h["label"] + "(" + h["kind"] + ")" for h in LEGEND)


def _counts_line(counts: dict) -> str:
    return ("counts: equal=" + str(counts["equal"]) + " changed=" + str(counts["changed"]) + " added=" + str(counts["added"])
            + " removed=" + str(counts["removed"]) + " total=" + str(counts["total"]))


def _refs_header(doc: dict) -> list[str]:
    l, r = doc["left_ref"], doc["right_ref"]
    return [
        "并排对比视图 " + doc["id"] + " · 左 " + l["label"] + "[" + l["kind"] + "] ↔ 右 " + r["label"] + "[" + r["kind"] + "] · " + str(doc["row_count"]) + " 行 · created_at=" + doc["created_at"] + " · by=" + doc["by"],
        "left_ref: path=" + l["path"] + " · sha256=" + l["sha256"] + " · bytes=" + str(l["bytes"]) + " · digest=" + l["digest"],
        "right_ref: path=" + r["path"] + " · sha256=" + r["sha256"] + " · bytes=" + str(r["bytes"]) + " · digest=" + r["digest"],
        _counts_line(doc["counts"]),
        _legend_line(),
    ]


def render_view(doc: dict) -> str:
    lines = _refs_header(doc)
    for row in doc["rows"]:
        lines.append(_row_line(row))
    lines.append("view_digest=" + doc["view_digest"])
    return NL.join(lines)


def render_window(win: dict) -> str:
    l, r = win["left_ref"], win["right_ref"]
    total = win["total_rows"]
    if win["row_count"]:
        span = "#" + str(win["offset"]) + ".." + str(win["offset"] + win["row_count"] - 1)
    else:
        span = "(空)"
    lines = [
        "并排对比视图 " + win["id"] + " · 左 " + l["label"] + "[" + l["kind"] + "] ↔ 右 " + r["label"] + "[" + r["kind"] + "] · 窗口 " + span + " / 共 " + str(total) + " 行 · rows " + str(win["row_count"]) + " 条",
        "offset=" + str(win["offset"]) + " · limit=" + str(win["limit"]) + " · all=" + str(win["all"]).lower() + " · has_prev=" + str(win["has_prev"]).lower() + " · has_next=" + str(win["has_next"]).lower(),
        _counts_line(win["counts"]),
        _legend_line(),
    ]
    if not win["rows"]:
        lines.append("(窗口无行)")
    for row in win["rows"]:
        lines.append(_row_line(row))
    lines.append("view_digest=" + win["view_digest"] + " · window_digest=" + win["window_digest"])
    return NL.join(lines)


def render_scroll(doc: dict) -> str:
    lines = [
        "scroll " + doc["id"] + " · mode=" + doc["mode"] + " → row #" + str(doc["row_index"]) + " / " + str(doc["row_count"]) + " 行 · percent=" + str(doc["percent"]) + "% · at_top=" + str(doc["at_top"]).lower() + " · at_bottom=" + str(doc["at_bottom"]).lower(),
        "row: " + _row_line(doc["row"]),
    ]
    for name in ("left", "right"):
        a = doc[name + "_anchor"]
        text = _text_preview(a["text"]) if a["text"] is not None else "—"
        lines.append(name + "_anchor: row=" + str(a["row"]) + " · line=" + (str(a["line"]) if a["line"] is not None else "null") + " · pointer=" + (a["pointer"] if a["pointer"] is not None else "null") + " · percent=" + str(a["percent"]) + "% · present=" + str(a["present"]).lower() + " · label=" + a["label"] + " · text=" + text)
    lines.append("same_row=" + str(doc["same_row"]).lower() + " · view_digest=" + doc["view_digest"] + " · scroll_digest=" + doc["scroll_digest"])
    return NL.join(lines)


def render_operation(res: dict) -> str:
    return NL.join([
        "side-by-side " + res["action"] + " · id=" + res["id"] + " · view_path=" + res["view_path"] + " · changed=" + str(res["changed"]).lower() + " · written=" + str(res["written"]).lower(),
        _counts_line(res["counts"]) + " · view_digest=" + res["view_digest"] + " · operation_digest=" + res["operation_digest"],
    ])


def render_verify(doc: dict) -> str:
    c = doc["counts"]
    lines = ["side-by-side verify · " + doc["scope"] + " · " + doc["state"] + " · verified=" + str(doc["verified"]).lower()
             + " · items=" + str(c["items"]) + " current=" + str(c["current"]) + " stale=" + str(c["stale"]) + " invalid=" + str(c["invalid"])
             + " · verify_digest=" + doc["verify_digest"]]
    for it in doc["items"]:
        lines.append("- " + str(it["path"]) + " · id=" + str(it["id"]) + " · state=" + it["state"] + " · valid=" + str(it["valid"]).lower() + " · view_digest=" + str(it["view_digest"]))
        for i in it["issues"]:
            lines.append("    - " + i["code"] + " [" + i["kind"] + "] " + (i.get("path") or "") + " " + i["message"])
    return NL.join(lines)


def render_list(doc: dict) -> str:
    c = doc["counts"]
    lines = ["并排对比视图 " + str(c["views"]) + " 份 · current=" + str(c["current"]) + " stale=" + str(c["stale"]) + " invalid=" + str(c["invalid"]) + " · list_digest=" + doc["list_digest"]]
    for e in doc["views"]:
        text = "- " + str(e["id"]) + " · " + str(e["left_label"]) + "[" + str(e["left_kind"]) + "] ↔ " + str(e["right_label"]) + "[" + str(e["right_kind"]) + "] · " + str(e["row_count"]) + " 行 · state=" + e["state"] + " · " + e["view_path"]
        if e["issue_codes"]:
            text += " · issues=" + ",".join(e["issue_codes"])
        lines.append(text)
    return NL.join(lines)


# --------------------------------------------------------------------------- show / view / scroll
def show(root: Path | str | None, ref: Any, *, expect_digest: Any = None) -> dict:
    expect = _norm_hex(expect_digest)
    _rt, path, doc, item = _require_view(root, ref)
    _expect(expect, doc, item)
    rt = _root(root)
    out: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "id": doc["id"], "view_path": _display_path(path, rt), "state": "current",
        "verified": True, "view": doc, "human": render_view(doc), "show_digest": "",
    }
    out["show_digest"] = digest({k: v for k, v in out.items() if k != "show_digest"})
    return out


def view(root: Path | str | None, ref: Any, *, offset: Any = None, limit: Any = None, all_rows: bool = False,
         expect_digest: Any = None) -> dict:
    expect = _norm_hex(expect_digest)
    rt, path, doc, item = _require_view(root, ref)
    _expect(expect, doc, item)
    total = doc["row_count"]
    off_arg = _as_int(offset, "--offset", allow_none=True)
    lim_arg = _as_int(limit, "--limit", allow_none=True)
    if all_rows:
        if off_arg is not None or lim_arg is not None:
            _err("NF-SBS-001", "--all 不能与 --offset/--limit 同用（全量窗口 offset=0, limit=total_rows）")
        off, lim = 0, total
    else:
        off = 0 if off_arg is None else off_arg
        lim = DEFAULT_LIMIT if lim_arg is None else lim_arg
        if lim < 1 or lim > MAX_LIMIT:
            _err("NF-SBS-001", f"--limit 必须在 1..{MAX_LIMIT}：{lim}")
        if off < 0:
            _err("NF-SBS-001", f"--offset 不能为负：{off}")
        if total == 0:
            if off != 0:
                _err("NF-SBS-001", f"--offset={off} 越界：视图共 0 行（合法 offset 只有 0）")
        elif off >= total:
            _err("NF-SBS-001", f"--offset={off} 越界：视图共 {total} 行，合法 offset 0..{total - 1}")
    rows = [dict(r) for r in doc["rows"][off:off + lim]] if lim > 0 else []
    out: dict[str, Any] = {
        "schema": WINDOW_SCHEMA, "id": doc["id"], "view_path": _display_path(path, rt), "view_digest": doc["view_digest"],
        "left_ref": doc["left_ref"], "right_ref": doc["right_ref"], "offset": off, "limit": lim, "all": bool(all_rows),
        "total_rows": total, "row_count": len(rows), "has_prev": off > 0, "has_next": off + len(rows) < total,
        "counts": doc["counts"], "legend": [dict(h) for h in LEGEND], "rows": rows, "human": "", "window_digest": "",
    }
    out["window_digest"] = digest({k: v for k, v in out.items() if k not in ("window_digest", "human")})
    out["human"] = render_window(out)
    return out


def _anchor(side: str, label: str, cell: dict | None, row: int, count: int, percent: int) -> dict:
    present = cell is not None
    return {
        "side": side, "label": label, "row": row, "row_count": count, "present": present,
        "line": cell["line"] if present else None,
        "pointer": ("/lines/" + str(cell["line"])) if present else None,
        "percent": percent, "text": cell["text"] if present else None,
    }


def scroll(root: Path | str | None, ref: Any, *, to_row: Any = None, offset: Any = None, ratio: Any = None,
           expect_digest: Any = None) -> dict:
    expect = _norm_hex(expect_digest)
    rt, path, doc, item = _require_view(root, ref)
    _expect(expect, doc, item)
    given = [x is not None for x in (to_row, offset, ratio)]
    if sum(given) != 1:
        _err("NF-SBS-001", "scroll 必须且只能给 --to-row ROW / --offset ROW / --ratio R 之一")
    total = doc["row_count"]
    if total < 1:
        _err("NF-SBS-001", "视图没有任何对齐行，无法滚动")
    requested: dict[str, Any]
    if ratio is not None:
        frac, shown = _parse_ratio(ratio)
        row = (frac.numerator * (total - 1) * 2 + frac.denominator) // (2 * frac.denominator) if total > 1 else 0
        mode, requested = "ratio", {"mode": "ratio", "ratio": shown}
    else:
        name, value = ("--to-row", to_row) if to_row is not None else ("--offset", offset)
        n = _as_int(value, name)
        assert n is not None
        if n < 0 or n >= total:
            _err("NF-SBS-001", f"{name}={n} 越界：视图共 {total} 行，合法 row 0..{total - 1}（0-based）")
        row = n
        if to_row is not None:
            mode, requested = "to-row", {"mode": "to-row", "to_row": n}
        else:
            mode, requested = "offset", {"mode": "offset", "offset": n}
    if total == 1:
        percent = 100
    else:
        percent = (row * 200 + (total - 1)) // (2 * (total - 1))
    target = doc["rows"][row]
    left_anchor = _anchor("left", doc["left_ref"]["label"], target.get("left"), row, total, percent)
    right_anchor = _anchor("right", doc["right_ref"]["label"], target.get("right"), row, total, percent)
    out: dict[str, Any] = {
        "schema": SCROLL_SCHEMA, "id": doc["id"], "view_path": _display_path(path, rt), "view_digest": doc["view_digest"],
        "mode": mode, "requested": requested, "row_index": row, "row_count": total, "percent": percent,
        "same_row": left_anchor["row"] == right_anchor["row"] == row,
        "at_top": row == 0, "at_bottom": row == total - 1,
        "row": target, "left_anchor": left_anchor, "right_anchor": right_anchor,
        "left_ref": doc["left_ref"], "right_ref": doc["right_ref"],
        "legend": [dict(h) for h in LEGEND], "human": "", "scroll_digest": "",
    }
    out["scroll_digest"] = digest({k: v for k, v in out.items() if k not in ("scroll_digest", "human")})
    out["human"] = render_scroll(out)
    return out


# --------------------------------------------------------------------------- jump
def _human_jump(out: dict) -> str:
    return NL.join([
        "jump " + out["view_id"] + " · row #" + str(out["row_index"]) + " " + out["op"] + " · side " + out["side"],
        "path=" + out["path"] + " · pointer=" + out["pointer"] + " · line=" + str(out["line"]),
        "source=" + out["source"]["label"] + "[" + out["source"]["kind"] + "] · sha256=" + out["source"]["sha256"] + " · bytes=" + str(out["source"]["bytes"]) + " · ref_digest=" + out["ref_digest"],
        "quote=" + _text_preview(out["quote"], 600) + " · quote_digest=" + out["quote_digest"],
        "verified=true · state=current · source_status=ok · jump_digest=" + out["jump_digest"],
    ])


def jump(root: Path | str | None, ref: Any, row_index: Any, side: Any, *, expect_digest: Any = None) -> dict:
    expect = _norm_hex(expect_digest)
    if side not in ("left", "right"):
        _err("NF-SBS-001", f"--side 只能是 left 或 right：{side!r}")
    n = _as_int(row_index, "ROW")
    assert n is not None
    if n < 0:
        _err("NF-SBS-001", f"ROW 必须是非负整数（0-based）：{row_index!r}")
    rt, _path, doc, item = _require_view(root, ref)
    _expect(expect, doc, item)
    rows = doc["rows"]
    if n >= len(rows):
        _err("NF-SBS-001", f"ROW={n} 超出视图行范围（共 {len(rows)} 行；row 为 0-based）")
    row = rows[n]
    cell = row.get(side)
    if cell is None:
        other = "right" if side == "left" else "left"
        _err("NF-SBS-005", f"第 {n} 行（op={row['op']}）在 side {side} 无源块（仅 {other} 有；added 只有 right / removed 只有 left）；不能跳转", path=f"/rows/{n}/{side}")
    source = doc[side + "_ref"]
    path = source["path"]
    target = (rt / path).resolve()
    try:
        target.relative_to(rt.resolve())
    except ValueError:
        _err("NF-SBS-003", "source.path 越出 --root：" + path, path="/" + side + "_ref/path")
    if not target.is_file():
        _err("NF-SBS-004", f"跳转目标源文件已不存在（stale）：{path}", path="/" + side + "_ref/path")
    try:
        raw = target.read_bytes()
    except OSError as exc:
        _err("NF-SBS-004", f"跳转目标源文件不可读（stale）：{path}：{exc}", path="/" + side + "_ref/path")
    if sha256_hex(raw) != source["sha256"] or len(raw) != source["bytes"]:
        _err("NF-SBS-004", f"跳转目标源文件摘要已变（stale）：{path}（sha256 {source['sha256'][:12]}… / bytes {source['bytes']}）", path="/" + side + "_ref/sha256")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        _err("NF-SBS-003", "跳转目标源文件不是 UTF-8：" + str(exc), path=path)
    lines_ = text.splitlines()
    ln = cell["line"]
    if ln < 1 or ln > len(lines_):
        _err("NF-SBS-003", f"第 {n} 行 {side} 的 line={ln} 无法解析（源共 {len(lines_)} 行）", path=f"/rows/{n}/{side}/line")
    quote = lines_[ln - 1]
    if quote != cell["text"]:
        _err("NF-SBS-003", f"第 {n} 行 {side} 的视图文本与源文件第 {ln} 行不一致（视图被改）", path=f"/rows/{n}/{side}/text")
    pointer = "/lines/" + str(ln)
    out: dict[str, Any] = {
        "schema": JUMP_SCHEMA, "view_id": doc["id"], "view_digest": doc["view_digest"],
        "row_index": n, "op": row["op"], "side": side, "source": source,
        "path": path, "pointer": pointer, "line": ln, "quote": quote,
        "quote_digest": digest(quote), "digest": source["sha256"], "source_digest": source["sha256"], "ref_digest": source["digest"],
        "located": {"path": path, "pointer": pointer, "line": ln, "quote": quote},
        "source_status": "ok", "state": "current", "verified": True, "human": "", "jump_digest": "",
    }
    out["jump_digest"] = digest({k: v for k, v in out.items() if k not in ("jump_digest", "human")})
    out["human"] = _human_jump(out)
    return out


# --------------------------------------------------------------------------- verify / list
def _finish_state(items: list[dict]) -> tuple[dict, str]:
    counts = {
        "items": len(items),
        "current": sum(1 for i in items if i["state"] == "current"),
        "stale": sum(1 for i in items if i["state"] == "stale"),
        "invalid": sum(1 for i in items if i["state"] == "invalid"),
    }
    state = "invalid" if counts["invalid"] else ("stale" if counts["stale"] else "current")
    return counts, state


def verify(root: Path | str | None, ref: Any = None, *, expect_digest: Any = None) -> dict:
    rt = _root(root)
    if expect_digest is not None:
        expect = _norm_hex(expect_digest)
        if ref is None:
            _err("NF-SBS-001", "--expect-digest 只能与指定 VIEW 同用")
        assert expect is not None
    else:
        expect = None
    if ref is not None:
        path = _locate_view(rt, ref)
        if not path.is_file():
            _err("NF-SBS-002", f"找不到并排视图：{ref!r}（给 sbs_ id 或 --root 内 side-by-side-views/<id>.json）")
        item, doc = _inspect_view(path, rt)
        if expect is not None and isinstance(doc, dict) and doc.get("view_digest") != expect:
            item["issues"].append(_issue("expected_digest_mismatch", "stale", f"--expect-digest {expect[:12]}… 与当前 view_digest {str(doc.get('view_digest'))[:12]}… 不符", "/view_digest"))
            if item["state"] == "current":
                item["state"] = "stale"
        items = [item]
        scope, target = "one", item["path"]
    else:
        items = []
        scope, target = "all", None
        d = rt / VIEWS_REL
        if d.is_dir():
            for p in sorted(d.glob("*.json")):
                if p.is_file():
                    it, _doc = _inspect_view(p, rt)
                    items.append(it)
    counts, state = _finish_state(items)
    out: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "scope": scope, "target": target, "state": state, "verified": state == "current",
        "counts": counts, "items": items, "verify_digest": "",
    }
    out["verify_digest"] = digest({k: v for k, v in out.items() if k != "verify_digest"})
    return out


def _extract(doc: Any, path: list[str]) -> Any:
    cur = doc
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def list_views(root: Path | str | None = None) -> dict:
    rt = _root(root)
    entries: list[dict] = []
    d = rt / VIEWS_REL
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            if not p.is_file():
                continue
            item, doc = _inspect_view(p, rt)
            rows = _extract(doc, ["row_count"])
            row_count = rows if isinstance(rows, int) and not isinstance(rows, bool) else None
            changes = _extract(doc, ["counts"])
            change_count = None
            if isinstance(changes, dict) and isinstance(changes.get("total"), int):
                change_count = int(changes["changed"]) + int(changes["added"]) + int(changes["removed"]) if all(isinstance(changes.get(k), int) for k in ("changed", "added", "removed")) else None
            entries.append({
                "id": item["id"], "view_path": item["path"], "state": item["state"], "valid": item["valid"],
                "view_digest": item["view_digest"], "left_label": _extract(doc, ["left_ref", "label"]),
                "left_kind": _extract(doc, ["left_ref", "kind"]), "right_label": _extract(doc, ["right_ref", "label"]),
                "right_kind": _extract(doc, ["right_ref", "kind"]), "row_count": row_count, "change_count": change_count,
                "issue_codes": [i["code"] for i in item["issues"]], "issues": item["issues"],
            })
    counts = {
        "views": len(entries),
        "current": sum(1 for e in entries if e["state"] == "current"),
        "stale": sum(1 for e in entries if e["state"] == "stale"),
        "invalid": sum(1 for e in entries if e["state"] == "invalid"),
    }
    out: dict[str, Any] = {"schema": LIST_SCHEMA, "root": rt.as_posix(), "count": len(entries), "counts": counts, "views": entries, "list_digest": ""}
    out["list_digest"] = digest({k: v for k, v in out.items() if k != "list_digest"})
    return out
