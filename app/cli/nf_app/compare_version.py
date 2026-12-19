"""V7-48 任意两版比较（Compare any two named versions）：nf-compare-report/1。

在命名版本目录 compare-versions/catalog.json 中任取两个命名版本 A/B（不要求相邻），
按四个维度比较：text 行级 diff、structure JSON Pointer diff、references targets、manifest files sha256/bytes。
每个差异行带 path/pointer/old/new 与两侧 source_ref（side/path/pointer/digest/value_digest，可 jump 回原值）。
默认 --only-changes 只列变化项（equal 行省略），counts 始终按全量单元统计；
缺维度如实标 available=false + reason，不伪造空对比。
报告 nf-compare-report/1 可 save 到 <root>/compare-reports/<cmp_id>.json，list/show/verify；
verify 独立重算 report_digest/id 并由当前源重算整份报告：源快照变/缺 -> stale，篡改 -> invalid。
纯 Python；摘要为本地 canonical sha256 链（非签名）；未接 MCP / Studio / Rust op。
"""
from __future__ import annotations

import difflib
import os
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from .canonical import JsonParseError, canonical_bytes, canonical_text, digest, loads_strict, sha256_hex
from .errors import AppError
from .paths import schema_dir

NL = chr(10)
CATALOG_SCHEMA = "nf-compare-catalog/1"
VERSION_REF_SCHEMA = "nf-version-ref/1"
REFERENCES_SCHEMA = "nf-version-references/1"
MANIFEST_SCHEMA = "nf-version-manifest/1"
REPORT_SCHEMA = "nf-compare-report/1"
WRITE_SCHEMA = "nf-compare-write-result/1"
SHOW_SCHEMA = "nf-compare-show/1"
LIST_SCHEMA = "nf-compare-list/1"
VERIFY_SCHEMA = "nf-compare-verify/1"
JUMP_SCHEMA = "nf-compare-jump/1"
VERSIONS_SCHEMA = "nf-compare-versions/1"

CATALOG_FILE = "nf-compare-catalog.schema.json"
VERSION_REF_FILE = "nf-version-ref.schema.json"
REFERENCES_FILE = "nf-version-references.schema.json"
MANIFEST_FILE = "nf-version-manifest.schema.json"
REPORT_FILE = "nf-compare-report.schema.json"
WRITE_FILE = "nf-compare-write-result.schema.json"
SHOW_FILE = "nf-compare-show.schema.json"
LIST_FILE = "nf-compare-list.schema.json"
VERIFY_FILE = "nf-compare-verify.schema.json"
JUMP_FILE = "nf-compare-jump.schema.json"
VERSIONS_FILE = "nf-compare-versions.schema.json"
SCHEMA_FILES = (
    CATALOG_FILE, VERSION_REF_FILE, REFERENCES_FILE, MANIFEST_FILE, REPORT_FILE, WRITE_FILE,
    SHOW_FILE, LIST_FILE, VERIFY_FILE, JUMP_FILE, VERSIONS_FILE,
)

DIMENSIONS = ("text", "structure", "references", "manifest")
DIM_FILES = {"text": "text.md", "structure": "structure.json", "references": "references.json", "manifest": "manifest.json"}
CATALOG_REL = "compare-versions/catalog.json"
VERSIONS_REL = "compare-versions"
REPORTS_REL = "compare-reports"
GENERATOR = "nf-compare-version"
PLACEHOLDERS = {
    "ai", "agent", "bot", "system", "assistant", "anonymous", "nobody", "none", "-", "n/a",
    "auto", "model", "llm", "todo", "tbd", "unknown", "placeholder",
}
MAX_DOC_BYTES = 4 * 1024 * 1024
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,3})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")
TEXT_PTR_RE = re.compile(r"^/lines/([1-9][0-9]*)$")
UNPARSEABLE = {"report_unreadable", "report_unparseable", "report_too_large"}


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


def _norm_at(at: Any) -> str:
    if at is None:
        return _now_iso()
    if not isinstance(at, str) or not AT_RE.fullmatch(at):
        _err("NF-CPV-001", f"--at 必须是 ISO8601（如 2026-12-19T12:30:00Z）：{at!r}")
    try:
        datetime.fromisoformat(at[:-1] + "+00:00" if at.endswith("Z") else at)
    except ValueError:
        _err("NF-CPV-001", f"--at 不是真实存在的 ISO8601 时间：{at!r}")
    return str(at)


def _actor(by: Any) -> str:
    if by is None:
        return GENERATOR
    if not isinstance(by, str):
        _err("NF-CPV-001", f"--by 非法（须 1..80 字符的非占位名）：{by!r}")
    name = by.strip()
    if not name or name != by or len(name) > 80 or "\x00" in name or name.lower() in PLACEHOLDERS:
        _err("NF-CPV-001", f"--by 非法（须 1..80 字符且不能是占位名）：{by!r}")
    return name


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
    return schema_dir() / "compare_version" / file_name


@lru_cache(maxsize=None)
def _validator(file_name: str):
    from jsonschema import Draft202012Validator

    schema = loads_strict(_schema_path(file_name).read_bytes())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _fmt_err_path(err) -> str:
    parts = [str(x) for x in err.absolute_path]
    if not parts:
        return "/"
    return "/" + "/".join(parts)


def _schema_errors(obj: Any, file_name: str) -> list[dict]:
    errs = sorted(_validator(file_name).iter_errors(obj), key=lambda e: (_fmt_err_path(e), str(e.message)))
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


def _canon_eq(a: Any, b: Any) -> bool:
    try:
        return canonical_bytes(a) == canonical_bytes(b)
    except Exception:
        return False


# --------------------------------------------------------------------------- JSON Pointer
def _ptr_escape(key: str) -> str:
    return key.replace("~", "~0").replace("/", "~1")


def _ptr_unescape(token: str) -> str:
    return token.replace("~1", "/").replace("~0", "~")


def _resolve_pointer(doc: Any, pointer: str) -> tuple[bool, Any]:
    if not isinstance(pointer, str):
        return False, None
    if pointer == "":
        return True, doc
    if not pointer.startswith("/"):
        return False, None
    cur = doc
    for tok in pointer[1:].split("/"):
        key = _ptr_unescape(tok)
        if isinstance(cur, dict):
            if key not in cur:
                return False, None
            cur = cur[key]
        elif isinstance(cur, list):
            if not key.isdigit() or (len(key) > 1 and key[0] == "0"):
                return False, None
            idx = int(key)
            if idx >= len(cur):
                return False, None
            cur = cur[idx]
        else:
            return False, None
    return True, cur


# --------------------------------------------------------------------------- catalog / versions
def _load_catalog(root: Path) -> list[dict]:
    path = root / CATALOG_REL
    if not path.is_file():
        _err("NF-CPV-002", "缺少命名版本目录 compare-versions/catalog.json（先按 nf-compare-catalog/1 登记命名版本）", path=CATALOG_REL)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-CPV-002", "catalog 不可读：" + str(exc), path=CATALOG_REL)
    if len(raw) > MAX_DOC_BYTES:
        _err("NF-CPV-002", "catalog 超过大小上限", path=CATALOG_REL)
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-CPV-002", "catalog 坏 JSON：" + str(exc), path=CATALOG_REL)
    errs = _schema_errors(doc, CATALOG_FILE)
    if errs:
        _err("NF-CPV-002", "catalog 不符合 nf-compare-catalog/1：" + errs[0]["message"], path=errs[0]["path"])
    entries = doc["versions"]
    names = [e["name"] for e in entries]
    dups = sorted({n for n in names if names.count(n) > 1})
    if dups:
        _err("NF-CPV-002", "catalog 存在重复的命名版本 name：" + ",".join(dups), path="/versions")
    return entries


def _check_version_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip() or name != name.strip() or len(name) > 64 or "\x00" in name:
        _err("NF-CPV-001", f"命名版本引用非法（须 1..64 字符、无 NUL/首尾空白）：{name!r}")
    return name


def _load_version(root: Path, name: Any, *, catalog: list[dict] | None = None) -> tuple[dict, dict]:
    name = _check_version_name(name)
    entries = catalog if catalog is not None else _load_catalog(root)
    entry = next((e for e in entries if e["name"] == name), None)
    if entry is None:
        avail = ", ".join(e["name"] for e in entries) or "(空)"
        _err("NF-CPV-002", f"catalog 中没有命名版本 {name!r}；可用：{avail}", path=CATALOG_REL)
    vdir = (root / entry["path"])
    try:
        vdir.resolve().relative_to(root.resolve())
    except ValueError:
        _err("NF-CPV-002", "版本目录越出 --root：" + entry["path"], path="/versions")
    if not vdir.is_dir():
        _err("NF-CPV-002", f"命名版本 {name!r} 的目录不存在：{entry['path']}", path=entry["path"])
    dims: list[str] = []
    sources: dict[str, dict] = {}
    content: dict[str, Any] = {}
    for dim in DIMENSIONS:
        fname = DIM_FILES[dim]
        fpath = vdir / fname
        rel = entry["path"] + "/" + fname
        if not fpath.is_file():
            continue
        try:
            raw = fpath.read_bytes()
        except OSError as exc:
            _err("NF-CPV-002", f"版本源 {rel} 不可读：" + str(exc), path=rel)
        if len(raw) > MAX_DOC_BYTES:
            _err("NF-CPV-002", f"版本源 {rel} 超过大小上限", path=rel)
        sha = sha256_hex(raw)
        if dim == "text":
            if raw.startswith(b"\xef\xbb\xbf"):
                _err("NF-CPV-002", f"text 源 {rel} 禁止 UTF-8 BOM", path=rel)
            try:
                parsed: Any = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                _err("NF-CPV-002", f"text 源 {rel} 不是 UTF-8：" + str(exc), path=rel)
        else:
            try:
                parsed = loads_strict(raw)
            except JsonParseError as exc:
                _err("NF-CPV-002", f"{dim} 源 {rel} 坏 JSON：" + str(exc), path=rel)
            if dim == "references":
                errs = _schema_errors(parsed, REFERENCES_FILE)
                if errs:
                    _err("NF-CPV-002", f"references 源 {rel} 不符合 nf-version-references/1：" + errs[0]["message"], path=rel + "#" + errs[0]["path"])
                ids = [r["id"] for r in parsed["references"]]
                if len(ids) != len(set(ids)):
                    _err("NF-CPV-002", f"references 源 {rel} 存在重复引用 id", path=rel)
            elif dim == "manifest":
                errs = _schema_errors(parsed, MANIFEST_FILE)
                if errs:
                    _err("NF-CPV-002", f"manifest 源 {rel} 不符合 nf-version-manifest/1：" + errs[0]["message"], path=rel + "#" + errs[0]["path"])
                paths = [r["path"] for r in parsed["files"]]
                if len(paths) != len(set(paths)):
                    _err("NF-CPV-002", f"manifest 源 {rel} 存在重复文件 path", path=rel)
        dims.append(dim)
        sources[dim] = {"path": rel, "sha256": sha, "bytes": len(raw)}
        content[dim] = parsed
    core: dict[str, Any] = {
        "name": entry["name"], "version": entry["version"], "kind": entry["kind"], "path": entry["path"],
        "dimensions": dims, "sources": sources,
    }
    ref: dict[str, Any] = {"schema": VERSION_REF_SCHEMA, **core, "digest": digest(core)}
    return ref, content


def list_versions(root: Path | str | None = None) -> dict:
    rt = _root(root)
    entries = _load_catalog(rt)
    versions: list[dict] = []
    for entry in entries:
        ref, _content = _load_version(rt, entry["name"], catalog=entries)
        versions.append(ref)
    out: dict[str, Any] = {"schema": VERSIONS_SCHEMA, "versions": versions, "counts": {"versions": len(versions)}, "versions_digest": ""}
    out["versions_digest"] = digest({k: v for k, v in out.items() if k != "versions_digest"})
    return out


# --------------------------------------------------------------------------- diff computation
def _src_ref(side: str, meta: dict, pointer: str, value: Any, line: int | None = None) -> dict:
    ref: dict[str, Any] = {
        "side": side, "path": meta["path"], "pointer": pointer, "digest": meta["sha256"], "value_digest": digest(value),
    }
    if line is not None:
        ref["line"] = line
    return ref


def _new_counts() -> dict:
    return {"added": 0, "removed": 0, "changed": 0, "equal": 0, "compared": 0, "total_changes": 0}


def _finish_counts(c: dict) -> dict:
    c["total_changes"] = c["added"] + c["removed"] + c["changed"]
    c["compared"] = c["total_changes"] + c["equal"]
    return c


def _row(dim: str, op: str, path: str, old: Any, new: Any, a_ref: dict | None, b_ref: dict | None, *, old_line: int | None = None, new_line: int | None = None) -> dict:
    anchor = a_ref if a_ref is not None else b_ref
    row: dict[str, Any] = {
        "dimension": dim, "op": op, "path": path, "pointer": anchor["pointer"], "old": old, "new": new,
        "a_ref": a_ref, "b_ref": b_ref,
    }
    if old_line is not None:
        row["old_line"] = old_line
    if new_line is not None:
        row["new_line"] = new_line
    return row


def _diff_text(a_ref: dict, a_text: str, b_ref: dict, b_text: str) -> tuple[list[dict], dict]:
    a_meta, b_meta = a_ref["sources"]["text"], b_ref["sources"]["text"]
    a_lines, b_lines = a_text.splitlines(), b_text.splitlines()
    rows: list[dict] = []
    c = _new_counts()
    matcher = difflib.SequenceMatcher(None, a_lines, b_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                ln_a, ln_b = i1 + k + 1, j1 + k + 1
                a_r = _src_ref("a", a_meta, "/lines/" + str(ln_a), a_lines[i1 + k], ln_a)
                b_r = _src_ref("b", b_meta, "/lines/" + str(ln_b), b_lines[j1 + k], ln_b)
                rows.append(_row("text", "equal", DIM_FILES["text"], a_lines[i1 + k], b_lines[j1 + k], a_r, b_r, old_line=ln_a, new_line=ln_b))
                c["equal"] += 1
        elif tag == "replace":
            paired = min(i2 - i1, j2 - j1)
            for k in range(paired):
                ln_a, ln_b = i1 + k + 1, j1 + k + 1
                a_r = _src_ref("a", a_meta, "/lines/" + str(ln_a), a_lines[i1 + k], ln_a)
                b_r = _src_ref("b", b_meta, "/lines/" + str(ln_b), b_lines[j1 + k], ln_b)
                rows.append(_row("text", "changed", DIM_FILES["text"], a_lines[i1 + k], b_lines[j1 + k], a_r, b_r, old_line=ln_a, new_line=ln_b))
                c["changed"] += 1
            for k in range(paired, i2 - i1):
                ln_a = i1 + k + 1
                a_r = _src_ref("a", a_meta, "/lines/" + str(ln_a), a_lines[i1 + k], ln_a)
                rows.append(_row("text", "removed", DIM_FILES["text"], a_lines[i1 + k], None, a_r, None, old_line=ln_a))
                c["removed"] += 1
            for k in range(paired, j2 - j1):
                ln_b = j1 + k + 1
                b_r = _src_ref("b", b_meta, "/lines/" + str(ln_b), b_lines[j1 + k], ln_b)
                rows.append(_row("text", "added", DIM_FILES["text"], None, b_lines[j1 + k], None, b_r, new_line=ln_b))
                c["added"] += 1
        elif tag == "delete":
            for k in range(i1, i2):
                ln_a = k + 1
                a_r = _src_ref("a", a_meta, "/lines/" + str(ln_a), a_lines[k], ln_a)
                rows.append(_row("text", "removed", DIM_FILES["text"], a_lines[k], None, a_r, None, old_line=ln_a))
                c["removed"] += 1
        elif tag == "insert":
            for k in range(j1, j2):
                ln_b = k + 1
                b_r = _src_ref("b", b_meta, "/lines/" + str(ln_b), b_lines[k], ln_b)
                rows.append(_row("text", "added", DIM_FILES["text"], None, b_lines[k], None, b_r, new_line=ln_b))
                c["added"] += 1
    return rows, _finish_counts(c)


def _diff_structure(a_ref: dict, a_doc: Any, b_ref: dict, b_doc: Any) -> tuple[list[dict], dict]:
    a_meta, b_meta = a_ref["sources"]["structure"], b_ref["sources"]["structure"]
    rows: list[dict] = []
    c = _new_counts()

    def walk(x: Any, y: Any, pointer: str) -> None:
        if isinstance(x, dict) and isinstance(y, dict):
            for key in sorted(set(x) | set(y)):
                cp = pointer + "/" + _ptr_escape(key)
                if key not in x:
                    v = y[key]
                    rows.append(_row("structure", "added", cp, None, v, None, _src_ref("b", b_meta, cp, v)))
                    c["added"] += 1
                elif key not in y:
                    v = x[key]
                    rows.append(_row("structure", "removed", cp, v, None, _src_ref("a", a_meta, cp, v), None))
                    c["removed"] += 1
                else:
                    walk(x[key], y[key], cp)
            return
        if isinstance(x, list) and isinstance(y, list):
            common = min(len(x), len(y))
            for i in range(common):
                walk(x[i], y[i], pointer + "/" + str(i))
            for i in range(common, len(x)):
                cp = pointer + "/" + str(i)
                rows.append(_row("structure", "removed", cp, x[i], None, _src_ref("a", a_meta, cp, x[i]), None))
                c["removed"] += 1
            for i in range(common, len(y)):
                cp = pointer + "/" + str(i)
                rows.append(_row("structure", "added", cp, None, y[i], None, _src_ref("b", b_meta, cp, y[i])))
                c["added"] += 1
            return
        a_r = _src_ref("a", a_meta, pointer, x)
        b_r = _src_ref("b", b_meta, pointer, y)
        if _canon_eq(x, y):
            rows.append(_row("structure", "equal", pointer, x, y, a_r, b_r))
            c["equal"] += 1
        else:
            rows.append(_row("structure", "changed", pointer, x, y, a_r, b_r))
            c["changed"] += 1

    walk(a_doc, b_doc, "")
    return rows, _finish_counts(c)


def _diff_references(a_ref: dict, a_doc: dict, b_ref: dict, b_doc: dict) -> tuple[list[dict], dict]:
    a_meta, b_meta = a_ref["sources"]["references"], b_ref["sources"]["references"]
    a_map = {r["id"]: (i, r["target"]) for i, r in enumerate(a_doc["references"])}
    b_map = {r["id"]: (i, r["target"]) for i, r in enumerate(b_doc["references"])}
    rows: list[dict] = []
    c = _new_counts()
    for rid in sorted(set(a_map) | set(b_map)):
        if rid not in a_map:
            bi, bt = b_map[rid]
            ptr = "/references/" + str(bi) + "/target"
            rows.append(_row("references", "added", rid, None, bt, None, _src_ref("b", b_meta, ptr, bt)))
            c["added"] += 1
        elif rid not in b_map:
            ai, at = a_map[rid]
            ptr = "/references/" + str(ai) + "/target"
            rows.append(_row("references", "removed", rid, at, None, _src_ref("a", a_meta, ptr, at), None))
            c["removed"] += 1
        else:
            ai, at = a_map[rid]
            bi, bt = b_map[rid]
            a_r = _src_ref("a", a_meta, "/references/" + str(ai) + "/target", at)
            b_r = _src_ref("b", b_meta, "/references/" + str(bi) + "/target", bt)
            if at == bt:
                rows.append(_row("references", "equal", rid, at, bt, a_r, b_r))
                c["equal"] += 1
            else:
                rows.append(_row("references", "changed", rid, at, bt, a_r, b_r))
                c["changed"] += 1
    return rows, _finish_counts(c)


def _diff_manifest(a_ref: dict, a_doc: dict, b_ref: dict, b_doc: dict) -> tuple[list[dict], dict]:
    a_meta, b_meta = a_ref["sources"]["manifest"], b_ref["sources"]["manifest"]
    a_map = {r["path"]: (i, r) for i, r in enumerate(a_doc["files"])}
    b_map = {r["path"]: (i, r) for i, r in enumerate(b_doc["files"])}
    rows: list[dict] = []
    c = _new_counts()
    for fpath in sorted(set(a_map) | set(b_map)):
        if fpath not in a_map:
            bi, be = b_map[fpath]
            ptr = "/files/" + str(bi)
            rows.append(_row("manifest", "added", fpath, None, be, None, _src_ref("b", b_meta, ptr, be)))
            c["added"] += 1
        elif fpath not in b_map:
            ai, ae = a_map[fpath]
            ptr = "/files/" + str(ai)
            rows.append(_row("manifest", "removed", fpath, ae, None, _src_ref("a", a_meta, ptr, ae), None))
            c["removed"] += 1
        else:
            ai, ae = a_map[fpath]
            bi, be = b_map[fpath]
            a_r = _src_ref("a", a_meta, "/files/" + str(ai), ae)
            b_r = _src_ref("b", b_meta, "/files/" + str(bi), be)
            if _canon_eq(ae, be):
                rows.append(_row("manifest", "equal", fpath, ae, be, a_r, b_r))
                c["equal"] += 1
            else:
                rows.append(_row("manifest", "changed", fpath, ae, be, a_r, b_r))
                c["changed"] += 1
    return rows, _finish_counts(c)


def _compute_dimension(dim: str, a_ref: dict, a_content: dict, b_ref: dict, b_content: dict, only_changes: bool) -> tuple[dict, dict | None]:
    in_a, in_b = dim in a_content, dim in b_content
    if not in_a and not in_b:
        return {"available": False, "reason": "missing_in_both"}, None
    if not in_a:
        return {"available": False, "reason": "missing_in_a"}, None
    if not in_b:
        return {"available": False, "reason": "missing_in_b"}, None
    if dim == "text":
        rows, counts = _diff_text(a_ref, a_content["text"], b_ref, b_content["text"])
    elif dim == "structure":
        rows, counts = _diff_structure(a_ref, a_content["structure"], b_ref, b_content["structure"])
    elif dim == "references":
        rows, counts = _diff_references(a_ref, a_content["references"], b_ref, b_content["references"])
    else:
        rows, counts = _diff_manifest(a_ref, a_content["manifest"], b_ref, b_content["manifest"])
    changed = counts["total_changes"] > 0
    out_rows = [r for r in rows if r["op"] != "equal"] if only_changes else rows
    return {"available": True, "changed": changed, "counts": counts, "rows": out_rows}, counts


def _make_id(a: dict, b: dict, view: dict, by: str, at: str) -> str:
    return "cmp_" + digest({"a": a, "b": b, "view": view, "by": by, "created_at": at})[:16]


def build_report(a_ref: dict, a_content: dict, b_ref: dict, b_content: dict, *, only_changes: bool = True, by: str = GENERATOR, at: str | None = None) -> dict:
    at_ = _norm_at(at)
    by_ = _actor(by)
    view = {"only_changes": bool(only_changes)}
    dimensions: dict[str, dict] = {}
    changes_by_dim: dict[str, int] = {}
    available: list[str] = []
    unavailable: list[str] = []
    changed_dims: list[str] = []
    for dim in DIMENSIONS:
        result, counts = _compute_dimension(dim, a_ref, a_content, b_ref, b_content, view["only_changes"])
        dimensions[dim] = result
        if counts is None:
            changes_by_dim[dim] = 0
            unavailable.append(dim)
        else:
            changes_by_dim[dim] = counts["total_changes"]
            available.append(dim)
            if counts["total_changes"] > 0:
                changed_dims.append(dim)
    total = sum(changes_by_dim.values())
    summary = {
        "changed": total > 0, "total_changes": total,
        "available_dimensions": available, "unavailable_dimensions": unavailable,
        "changed_dimensions": changed_dims, "changes_by_dimension": changes_by_dim,
    }
    report: dict[str, Any] = {
        "schema": REPORT_SCHEMA, "id": _make_id(a_ref, b_ref, view, by_, at_), "created_at": at_, "by": by_,
        "view": view, "a": a_ref, "b": b_ref, "dimensions": dimensions, "summary": summary,
    }
    report["report_digest"] = digest(report)
    return report


def compare(a: Any, b: Any, *, only_changes: bool = True, by: Any = None, at: Any = None, root: Path | str | None = None) -> dict:
    rt = _root(root)
    a_name, b_name = _check_version_name(a), _check_version_name(b)
    by_ = _actor(by)
    at_ = _norm_at(at)
    catalog = _load_catalog(rt)
    a_ref, a_content = _load_version(rt, a_name, catalog=catalog)
    b_ref, b_content = _load_version(rt, b_name, catalog=catalog)
    return build_report(a_ref, a_content, b_ref, b_content, only_changes=only_changes, by=by_, at=at_)


# --------------------------------------------------------------------------- save
def _write_result(report: dict, path: Path, root: Path, changed: bool) -> dict:
    res: dict[str, Any] = {
        "schema": WRITE_SCHEMA, "action": "saved", "changed": bool(changed), "report_path": _display_path(path, root),
        "id": report["id"], "report_digest": report["report_digest"], "report": report, "result_digest": "",
    }
    res["result_digest"] = digest({k: v for k, v in res.items() if k != "result_digest"})
    return res


def save_report(a: Any, b: Any, *, only_changes: bool = True, by: Any = None, at: Any = None, root: Path | str | None = None) -> dict:
    rt = _root(root)
    report = compare(a, b, only_changes=only_changes, by=by, at=at, root=rt)
    path = rt / REPORTS_REL / (report["id"] + ".json")
    if path.is_file():
        try:
            existing = loads_strict(path.read_bytes())
        except (OSError, JsonParseError):
            existing = None
        if existing == report:
            return _write_result(report, path, rt, False)
        _err("NF-CPV-005", "同 id 的比较报告已存在且内容不同，拒绝覆盖：" + str(path), result=None)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(report) + bytes([10]))
    return _write_result(report, path, rt, True)


# --------------------------------------------------------------------------- inspect / verify
def _locate_report(ref: Any, root: Path | str | None = None) -> tuple[Path, Path]:
    if not isinstance(ref, str) or not ref.strip() or "\x00" in ref:
        _err("NF-CPV-001", "REPORT 不能为空：需给报告文件路径或 cmp_ id")
    r = ref.strip()
    root_arg = _root(root) if root else None
    base = root_arg if root_arg is not None else _default_root()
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
        candidates.append(base / REPORTS_REL / nm)
    for c in candidates:
        cc = c.expanduser().resolve()
        if cc.is_file():
            rt = root_arg if root_arg is not None else (_infer_root(cc) or _default_root())
            return cc, rt
    _err("NF-CPV-002", f"找不到比较报告：{ref!r}（可给文件路径或 --root 下 compare-reports 的 cmp_ id）")


def _infer_root(path: Path) -> Path | None:
    p = Path(path).resolve()
    if p.parent.name == REPORTS_REL:
        return p.parent.parent
    return None


def _check_report(doc: dict, root: Path, issues: list[dict]) -> None:
    body = {k: v for k, v in doc.items() if k != "report_digest"}
    if doc["report_digest"] != digest(body):
        issues.append(_issue("report_digest_mismatch", "integrity", "report_digest 不复算（报告内容被改）", "/report_digest"))
    expected_id = _make_id(doc["a"], doc["b"], doc["view"], doc["by"], doc["created_at"])
    if doc["id"] != expected_id:
        issues.append(_issue("report_id_mismatch", "integrity", "id 不是由 a/b/view/by/created_at 确定性派生", "/id"))
    try:
        catalog = _load_catalog(root)
    except AppError as exc:
        issues.append(_issue("catalog_unavailable", "stale", "无法读取当前命名版本 catalog：" + str(exc.message), "/"))
        return
    loaded: dict[str, tuple[dict, dict]] = {}
    for side in ("a", "b"):
        stored = doc[side]
        try:
            ref, content = _load_version(root, stored["name"], catalog=catalog)
        except AppError as exc:
            issues.append(_issue("source_unavailable", "stale", f"side {side} 命名版本 {stored['name']!r} 当前不可比：" + str(exc.message), "/" + side))
            continue
        if ref != stored:
            detail = "源快照 digest 已变" if ref["digest"] != stored["digest"] else "catalog 版本元数据或源文件清单已变"
            issues.append(_issue("source_changed", "stale", f"side {side} 命名版本 {stored['name']!r} 的{detail}（{stored['digest'][:12]}… → {ref['digest'][:12]}…）；旧报告 stale", "/" + side))
            continue
        loaded[side] = (ref, content)
    if len(loaded) == 2:
        recomputed = build_report(
            loaded["a"][0], loaded["a"][1], loaded["b"][0], loaded["b"][1],
            only_changes=doc["view"]["only_changes"], by=doc["by"], at=doc["created_at"],
        )
        if recomputed != doc:
            issues.append(_issue("report_recompute_mismatch", "integrity", "由当前源重算的完整报告与存储报告不一致（rows/counts/summary/id/digest 被改）", "/"))


def _inspect_report(path: Path, root: Path) -> tuple[dict, dict | None]:
    item: dict[str, Any] = {"kind": "report", "path": _display_path(path, root), "id": None, "valid": False, "state": "invalid", "report_digest": None, "issues": []}
    issues: list[dict] = item["issues"]
    raw: bytes | None = None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        issues.append(_issue("report_unreadable", "integrity", "无法读取比较报告：" + str(exc)))
    doc: Any = None
    if raw is not None:
        if len(raw) > MAX_DOC_BYTES:
            issues.append(_issue("report_too_large", "integrity", "比较报告超过 " + str(MAX_DOC_BYTES) + " 字节上限"))
        else:
            try:
                doc = loads_strict(raw)
            except JsonParseError as exc:
                issues.append(_issue("report_unparseable", "integrity", "严格解析失败：" + str(exc)))
    if doc is not None and not isinstance(doc, dict):
        issues.append(_issue("report_schema_invalid", "integrity", "比较报告根必须是对象", "/"))
    if isinstance(doc, dict):
        if isinstance(doc.get("id"), str):
            item["id"] = doc["id"]
        if isinstance(doc.get("report_digest"), str):
            item["report_digest"] = doc["report_digest"]
        errs = _schema_errors(doc, REPORT_FILE)
        for e in errs[:30]:
            issues.append(_issue("report_schema_invalid", "integrity", e["message"], e["path"]))
        if not errs:
            _check_report(doc, root, issues)
    integrity = any(i["kind"] == "integrity" for i in issues)
    stale = any(i["kind"] == "stale" for i in issues)
    item["valid"] = not integrity
    item["state"] = "invalid" if integrity else ("stale" if stale else "current")
    return item, (doc if isinstance(doc, dict) else None)


def _finish_counts_state(items: list[dict]) -> tuple[dict, str]:
    counts = {
        "items": len(items),
        "current": sum(1 for i in items if i["state"] == "current"),
        "invalid": sum(1 for i in items if i["state"] == "invalid"),
        "stale": sum(1 for i in items if i["state"] == "stale"),
    }
    state = "invalid" if counts["invalid"] else ("stale" if counts["stale"] else "current")
    return counts, state


def verify(ref: Any = None, *, root: Path | str | None = None) -> dict:
    if ref is not None:
        path, rt = _locate_report(ref, root)
        item, _doc = _inspect_report(path, rt)
        items = [item]
        scope = "report"
    else:
        rt = _root(root)
        items = []
        scope = "root"
        d = rt / REPORTS_REL
        if d.is_dir():
            for p in sorted(d.glob("*.json")):
                if p.is_file():
                    it, _doc = _inspect_report(p, rt)
                    items.append(it)
    counts, state = _finish_counts_state(items)
    doc: dict[str, Any] = {"schema": VERIFY_SCHEMA, "scope": scope, "verified": state == "current", "state": state, "counts": counts, "items": items, "verify_digest": ""}
    doc["verify_digest"] = digest({k: v for k, v in doc.items() if k != "verify_digest"})
    return doc


def failure_code(doc: dict) -> str | None:
    if doc.get("state") == "current":
        return None
    if doc.get("state") == "stale":
        return "NF-CPV-004"
    codes = [i.get("code") for item in doc.get("items", []) for i in item.get("issues", [])]
    codes += [i.get("code") for i in doc.get("issues", [])]
    if any(c in UNPARSEABLE for c in codes):
        return "NF-CPV-002"
    return "NF-CPV-003"


def first_problem(doc: dict) -> str:
    for item in doc.get("items", []):
        for i in item.get("issues", []):
            return "[" + str(i.get("code")) + "] " + str(i.get("message"))
    return "校验未通过"


# --------------------------------------------------------------------------- jump
def _flatten_rows(report: dict) -> list[dict]:
    rows: list[dict] = []
    for dim in DIMENSIONS:
        d = report["dimensions"][dim]
        if d["available"]:
            rows.extend(d["rows"])
    return rows


def _human_jump(out: dict) -> str:
    return NL.join([
        "jump " + out["report_id"] + " · row #" + str(out["row_index"]) + " · " + out["dimension"] + " " + out["op"] + " · side " + out["side"],
        "path=" + out["path"] + " · pointer=" + out["pointer"],
        "source=" + out["ref"]["path"] + " · digest=" + out["ref"]["digest"] + " · value_digest=" + out["value_digest"],
        "value=" + _preview(out["value"], 600),
        "verified=true · state=current · jump_digest=" + out["jump_digest"],
    ])


def jump(report_ref: Any, row_index: Any, side: Any, *, root: Path | str | None = None) -> dict:
    if side not in ("a", "b"):
        _err("NF-CPV-001", f"--side 只能是 a 或 b：{side!r}")
    if isinstance(row_index, bool) or not isinstance(row_index, int) or row_index < 0:
        _err("NF-CPV-001", f"ROW 必须是非负整数（0-based，报告按维度 text→structure→references→manifest 展平）：{row_index!r}")
    path, rt = _locate_report(report_ref, root)
    item, doc = _inspect_report(path, rt)
    if not item["valid"]:
        first = item["issues"][0] if item["issues"] else None
        _err("NF-CPV-003", "比较报告校验失败/被篡改，不能跳转：" + ((first or {}).get("message") or "校验失败"), path=(first or {}).get("path"), result=item)
    assert doc is not None
    rows = _flatten_rows(doc)
    if row_index >= len(rows):
        _err("NF-CPV-001", f"ROW={row_index} 超出报告行范围（当前视图共 {len(rows)} 行；row 为 0-based）")
    row = rows[row_index]
    ref = row["a_ref"] if side == "a" else row["b_ref"]
    if ref is None:
        _err("NF-CPV-005", f"第 {row_index} 行（{row['dimension']} {row['op']} {row['path']}）在 side {side} 无源值（added 只有 b / removed 只有 a）；不能跳转")
    if ref["side"] != side:
        _err("NF-CPV-003", "行 source_ref.side 与请求 side 不一致", path="/" + side)
    target = (rt / ref["path"]).resolve()
    try:
        target.relative_to(rt.resolve())
    except ValueError:
        _err("NF-CPV-003", "source_ref.path 越出 --root：" + ref["path"], path="/" + side)
    if not target.is_file():
        _err("NF-CPV-004", f"跳转目标源文件已不存在（stale）：{ref['path']}", path="/" + side)
    try:
        raw = target.read_bytes()
    except OSError as exc:
        _err("NF-CPV-004", f"跳转目标源文件不可读（stale）：{ref['path']}：{exc}", path="/" + side)
    sha = sha256_hex(raw)
    if sha != ref["digest"]:
        _err("NF-CPV-004", f"跳转目标源文件摘要已变（stale）：{ref['path']}（source_ref digest {ref['digest'][:12]}… 当前 {sha[:12]}…）", path="/" + side)
    dim = row["dimension"]
    if dim == "text":
        if "line" not in ref:
            _err("NF-CPV-003", "text 行 source_ref 缺少 line", path="/" + side)
        m = TEXT_PTR_RE.fullmatch(ref["pointer"])
        if not m or int(m.group(1)) != ref["line"]:
            _err("NF-CPV-003", "text 行 source_ref.pointer/line 非法或不一致：" + ref["pointer"], path="/" + side)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            _err("NF-CPV-003", "text 源不是 UTF-8：" + str(exc), path=ref["path"])
        lines = text.splitlines()
        n = ref["line"]
        if n < 1 or n > len(lines):
            _err("NF-CPV-003", f"text pointer {ref['pointer']} 无法解析（源共 {len(lines)} 行）", path="/" + side)
        value: Any = lines[n - 1]
    else:
        try:
            src = loads_strict(raw)
        except JsonParseError as exc:
            _err("NF-CPV-003", "跳转目标 JSON 不可解析：" + str(exc), path=ref["path"])
        ok, value = _resolve_pointer(src, ref["pointer"])
        if not ok:
            _err("NF-CPV-003", f"pointer 无法解析回原值：{ref['pointer']} @ {ref['path']}", path="/" + side)
    if digest(value) != ref["value_digest"]:
        _err("NF-CPV-003", "解析出的原值摘要与 source_ref.value_digest 不符", path="/" + side)
    expected = row["old"] if side == "a" else row["new"]
    if not _canon_eq(value, expected):
        _err("NF-CPV-003", f"解析出的原值与报告行 {side} 侧 old/new 不一致", path="/" + side)
    out: dict[str, Any] = {
        "schema": JUMP_SCHEMA, "report_id": doc["id"], "report_digest": doc["report_digest"], "row_index": row_index,
        "dimension": dim, "op": row["op"], "path": row["path"], "pointer": ref["pointer"], "side": side,
        "ref": ref, "value": value, "value_digest": digest(value), "verified": True, "state": "current", "human": "", "jump_digest": "",
    }
    out["human"] = _human_jump(out)
    out["jump_digest"] = digest({k: v for k, v in out.items() if k != "jump_digest"})
    return out


# --------------------------------------------------------------------------- show / list
def _extract(report: Any, path: list[str]) -> Any:
    cur: Any = report
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def render_report(report: dict) -> str:
    lines: list[str] = []
    a, b = report["a"], report["b"]
    mode = "只列变化项 --only-changes（equal 省略）" if report["view"]["only_changes"] else "完整视图（含 equal）"
    lines.append("比较报告 " + report["id"] + " · " + a["name"] + " → " + b["name"] + " · " + mode)
    lines.append("a=" + a["name"] + " version=" + a["version"] + " kind=" + a["kind"] + " digest=" + a["digest"])
    lines.append("b=" + b["name"] + " version=" + b["version"] + " kind=" + b["kind"] + " digest=" + b["digest"])
    lines.append("created_at=" + report["created_at"] + " · by=" + report["by"] + " · report_digest=" + report["report_digest"])
    s = report["summary"]
    lines.append("summary: changed=" + str(s["changed"]).lower() + " total_changes=" + str(s["total_changes"])
                 + " changed_dimensions=" + (",".join(s["changed_dimensions"]) or "-")
                 + " available=" + (",".join(s["available_dimensions"]) or "-")
                 + " unavailable=" + (",".join(s["unavailable_dimensions"]) or "-"))
    idx = 0
    for dim in DIMENSIONS:
        d = report["dimensions"][dim]
        if not d["available"]:
            lines.append("")
            lines.append("[" + dim + "] unavailable · reason=" + d["reason"] + "（缺维度如实，不伪造空对比）")
            continue
        c = d["counts"]
        lines.append("")
        lines.append("[" + dim + "] changed=" + str(d["changed"]).lower() + " added=" + str(c["added"]) + " removed=" + str(c["removed"])
                     + " changed_count=" + str(c["changed"]) + " equal=" + str(c["equal"]) + " compared=" + str(c["compared"])
                     + " total_changes=" + str(c["total_changes"]) + " rows=" + str(len(d["rows"])))
        for row in d["rows"]:
            parts = ["  #" + str(idx), row["op"], row["path"], "pointer=" + row["pointer"], "old=" + _preview(row["old"]), "new=" + _preview(row["new"])]
            if "old_line" in row:
                parts.append("old_line=" + str(row["old_line"]))
            if "new_line" in row:
                parts.append("new_line=" + str(row["new_line"]))
            lines.append(" ".join(parts))
            refs: list[str] = []
            if row["a_ref"] is not None:
                refs.append("a:" + row["a_ref"]["path"] + "#" + row["a_ref"]["pointer"] + " digest=" + row["a_ref"]["digest"])
            if row["b_ref"] is not None:
                refs.append("b:" + row["b_ref"]["path"] + "#" + row["b_ref"]["pointer"] + " digest=" + row["b_ref"]["digest"])
            lines.append("      refs " + " | ".join(refs))
            idx += 1
    return NL.join(lines)


def _human_show(item: dict, doc: dict | None) -> str:
    if isinstance(doc, dict) and not any(i["code"] == "report_schema_invalid" for i in item["issues"]):
        try:
            human = render_report(doc)
        except Exception:
            human = "比较报告不可用 · " + item["path"] + NL + "状态：" + item["state"]
    else:
        human = "比较报告不可用 · " + item["path"] + NL + "状态：" + item["state"]
    if item["issues"]:
        human += NL + "问题 issues："
        for i in item["issues"]:
            human += NL + "  - " + i["code"] + " [" + i["kind"] + "] " + (i.get("path") or "") + " " + i["message"]
    return human


def show_report(ref: Any, root: Path | str | None = None) -> dict:
    path, rt = _locate_report(ref, root)
    item, doc = _inspect_report(path, rt)
    out: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "report_path": item["path"], "id": item["id"], "state": item["state"],
        "verified": item["state"] == "current" and item["valid"], "report": doc if isinstance(doc, dict) else None,
        "issues": item["issues"], "human": _human_show(item, doc), "show_digest": "",
    }
    out["show_digest"] = digest({k: v for k, v in out.items() if k != "show_digest"})
    return out


def list_reports(root: Path | str | None = None) -> dict:
    rt = _root(root)
    entries: list[dict] = []
    d = rt / REPORTS_REL
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            if not p.is_file():
                continue
            item, doc = _inspect_report(p, rt)
            a_name = _extract(doc, ["a", "name"])
            b_name = _extract(doc, ["b", "name"])
            created_at = _extract(doc, ["created_at"])
            only_changes = _extract(doc, ["view", "only_changes"])
            changed = _extract(doc, ["summary", "changed"])
            total_changes = _extract(doc, ["summary", "total_changes"])
            entries.append({
                "report_path": item["path"], "id": item["id"],
                "a_name": a_name if isinstance(a_name, str) else None,
                "b_name": b_name if isinstance(b_name, str) else None,
                "created_at": created_at if isinstance(created_at, str) else None,
                "only_changes": only_changes if isinstance(only_changes, bool) else None,
                "changed": changed if isinstance(changed, bool) else None,
                "total_changes": total_changes if isinstance(total_changes, int) and not isinstance(total_changes, bool) else None,
                "valid": item["valid"], "state": item["state"], "report_digest": item["report_digest"],
                "issue_codes": [i["code"] for i in item["issues"]],
            })
    counts = {
        "reports": len(entries),
        "current": sum(1 for e in entries if e["state"] == "current"),
        "invalid": sum(1 for e in entries if e["state"] == "invalid"),
        "stale": sum(1 for e in entries if e["state"] == "stale"),
    }
    out: dict[str, Any] = {"schema": LIST_SCHEMA, "reports": entries, "counts": counts, "list_digest": ""}
    out["list_digest"] = digest({k: v for k, v in out.items() if k != "list_digest"})
    return out


# --------------------------------------------------------------------------- human renderers
def render_versions(doc: dict) -> str:
    lines = ["命名版本 " + str(doc["counts"]["versions"]) + " 个 · versions_digest=" + doc["versions_digest"]]
    for v in doc["versions"]:
        lines.append("- " + v["name"] + " · version=" + v["version"] + " · kind=" + v["kind"] + " · path=" + v["path"]
                     + " · dims=" + (",".join(v["dimensions"]) or "-") + " · digest=" + v["digest"])
    return NL.join(lines)


def render_write(res: dict) -> str:
    return NL.join([
        "compare-version " + res["action"] + " · changed=" + str(res["changed"]).lower() + " · id=" + res["id"],
        "report_path=" + res["report_path"] + " · report_digest=" + res["report_digest"] + " · result_digest=" + res["result_digest"],
    ])


def render_list(doc: dict) -> str:
    c = doc["counts"]
    lines = ["比较报告 " + str(c["reports"]) + " 份 · current=" + str(c["current"]) + " stale=" + str(c["stale"]) + " invalid=" + str(c["invalid"]) + " · list_digest=" + doc["list_digest"]]
    for r in doc["reports"]:
        lines.append("- " + str(r["id"]) + " · " + str(r["a_name"]) + " → " + str(r["b_name"]) + " · state=" + r["state"]
                     + " · total_changes=" + str(r["total_changes"]) + " · created_at=" + str(r["created_at"])
                     + ((" · issues=" + ",".join(r["issue_codes"])) if r["issue_codes"] else ""))
    return NL.join(lines)


def render_verify(doc: dict) -> str:
    lines = ["compare-version verify · " + doc["scope"] + " · " + doc["state"] + " · verified=" + str(doc["verified"]).lower()
             + " · items=" + str(doc["counts"]["items"]) + " current=" + str(doc["counts"]["current"]) + " stale=" + str(doc["counts"]["stale"]) + " invalid=" + str(doc["counts"]["invalid"])
             + " · verify_digest=" + doc["verify_digest"]]
    for it in doc["items"]:
        lines.append("- " + str(it["path"]) + " · id=" + str(it["id"]) + " · state=" + it["state"] + " · valid=" + str(it["valid"]).lower() + " · report_digest=" + str(it["report_digest"]))
        for i in it["issues"]:
            lines.append("    - " + i["code"] + " [" + i["kind"] + "] " + (i.get("path") or "") + " " + i["message"])
    return NL.join(lines)
