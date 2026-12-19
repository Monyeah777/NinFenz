"""V7-44 只验不建（verify-only）：nf-verify-only-manifest/1。

读取一份证明清单（manifest），对当前根下的现物逐项只读比对 sha256 + bytes：
  ok         存在且 sha256/bytes 与清单一致
  missing    清单声明但现物不存在（required=false 的可选件缺失不拉低 overall）
  mismatch   sha256 / bytes 与清单不符（expected/actual 均给出）
  unexpected scope 内、exclude 外、清单未声明的额外文件
  invalid    路径不安全/越界、符号链接/非普通文件/不可读等
绝不运行生成器、不解压、不重建、不修复、不写任何文件（无缓存/temp），
只读清单与现物。摘要为本地 canonical sha256 链（manifest_digest / verify_digest）。
纯 Python CLI，未接 Rust op / MCP / Studio。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import stat
from functools import lru_cache
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, JsonParseError, digest, loads_strict
from .errors import AppError
from .paths import schema_dir

MANIFEST_SCHEMA = "nf-verify-only-manifest/1"
RESULT_SCHEMA = "nf-verify-only-result/1"
SHOW_SCHEMA = "nf-verify-only-show/1"
LIST_SCHEMA = "nf-verify-only-list/1"
STORE_DIR = "verify-only"
MANIFESTS_REL = "verify-only/manifests"
MANIFEST_FILE = "nf-verify-only-manifest.schema.json"
RESULT_FILE = "nf-verify-only-result.schema.json"
SHOW_FILE = "nf-verify-only-show.schema.json"
LIST_FILE = "nf-verify-only-list.schema.json"
SCHEMA_FILES = (MANIFEST_FILE, RESULT_FILE, SHOW_FILE, LIST_FILE)
STATUSES = ("ok", "missing", "mismatch", "unexpected", "invalid")
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_FILES = 10000
CHUNK = 1024 * 1024


# --------------------------------------------------------------------------- errors / small helpers
def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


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


def _schema_path(file_name: str) -> Path:
    return schema_dir() / "verify_only" / file_name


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


def _schema_errors(obj: Any) -> list[dict]:
    errs = sorted(_validator(MANIFEST_FILE).iter_errors(obj), key=lambda e: (_fmt_err_path(e), str(e.message)))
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


def _issue(code: str, message: str, path: str | None = None) -> dict:
    out: dict[str, Any] = {"code": code, "message": message}
    if path is not None:
        out["path"] = path
    return out


def _display_path(mpath: Path, root: Path) -> str:
    try:
        return mpath.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return mpath.resolve().as_posix()


def _infer_root(mpath: Path) -> Path | None:
    parts = mpath.resolve().parts
    if len(parts) >= 3 and parts[-3] == STORE_DIR and parts[-2] == "manifests":
        return mpath.resolve().parents[2]
    return None


def locate_manifest(ref: str, root_arg: Path | str | None = None) -> tuple[Path, Path]:
    """只读定位清单：ref 是文件路径或 root/verify-only/manifests 下的清单 id。"""
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-VFY-001", "manifest 引用不能为空：需给清单文件路径或 verify-only/manifests 下的 vfy_ id")
    if len(ref) > 4096 or "\x00" in ref:
        _err("NF-VFY-001", "manifest 引用非法（过长或含 NUL）")
    root = Path(root_arg).expanduser().resolve() if root_arg else default_root()
    p = Path(ref).expanduser()
    mpath: Path | None = None
    if p.is_file():
        mpath = p.resolve()
    elif p.exists():
        _err("NF-VFY-002", f"清单不是普通文件：{p}")
    else:
        name = ref if ref.endswith(".json") else ref + ".json"
        cand = root / MANIFESTS_REL / name
        if cand.is_file():
            mpath = cand.resolve()
        else:
            _err("NF-VFY-002", f"找不到 verify-only 清单：{ref}（既不是存在的文件，也不是 {root / MANIFESTS_REL} 下的 id）")
    if root_arg is None:
        inferred = _infer_root(mpath)
        if inferred is not None:
            root = inferred
    return root.resolve(), mpath


# --------------------------------------------------------------------------- manifest helpers
def manifest_id(manifest: dict) -> str:
    body = {k: v for k, v in manifest.items() if k not in ("id", "manifest_digest")}
    return "vfy_" + digest(body)[:16]


def manifest_digest(manifest: dict) -> str:
    return digest({k: v for k, v in manifest.items() if k != "manifest_digest"})


def seal_manifest(manifest: dict) -> dict:
    """补全/刷新 id 与 manifest_digest（纯函数，不写盘；供清单作者/测试复签）。"""
    out = {k: copy.deepcopy(v) for k, v in manifest.items() if k not in ("id", "manifest_digest")}
    out["id"] = "vfy_" + digest(out)[:16]
    out["manifest_digest"] = digest(out)
    return out


def _path_problem(rel: Any) -> str | None:
    """根相对 POSIX 路径的安全判据；返回问题码或 None。"""
    if not isinstance(rel, str) or not rel:
        return "empty_path"
    if "\x00" in rel:
        return "nul_byte"
    if "\\" in rel:
        return "backslash"
    if rel.startswith("/"):
        return "absolute_path"
    if len(rel) >= 2 and rel[1] == ":":
        return "drive_path"
    if ":" in rel:
        return "colon_in_path"
    parts = rel.split("/")
    if any(p == "" for p in parts):
        return "empty_segment"
    if any(p in (".", "..") for p in parts):
        return "dot_segment"
    if any(p != p.rstrip(" .") for p in parts):
        return "trailing_space_or_dot"
    return None


def _key(rel: str) -> str:
    return os.path.normcase(rel)


def _within_scope(rel: str, scope: str) -> bool:
    return scope == "." or rel.startswith(scope + "/")


def _is_excluded(rel: str, excludes: list[str]) -> bool:
    k = _key(rel)
    for ex in excludes:
        ek = _key(ex)
        if k == ek or k.startswith(ek + os.sep):
            return True
    return False


# --------------------------------------------------------------------------- read-only inspection
def _hash_regular(path: Path) -> tuple[dict | None, str | None]:
    h = hashlib.sha256()
    n = 0
    try:
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(CHUNK)
                if not chunk:
                    break
                h.update(chunk)
                n += len(chunk)
    except FileNotFoundError:
        return None, "missing"
    except OSError:
        return None, "unreadable"
    return {"sha256": h.hexdigest(), "bytes": n}, None


def _inspect_existing(root: Path, rel: str) -> tuple[str, dict | None, str | None, str | None]:
    """逐段 lstat（不跟随符号链接）后再只读哈希；返回 (kind, actual, reason_code, reason)。"""
    cur = root
    parts = rel.split("/")
    for i, part in enumerate(parts):
        cur = cur / part
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            return "missing", None, None, None
        except OSError:
            return "invalid", None, "unreadable", "路径不可读，无法确认现物"
        if stat.S_ISLNK(st.st_mode):
            return "invalid", None, "symlink_not_allowed", "拒绝符号链接（可能指向根外或非现物）"
        if i < len(parts) - 1:
            if not stat.S_ISDIR(st.st_mode):
                return "missing", None, None, None
        else:
            if stat.S_ISDIR(st.st_mode):
                return "invalid", None, "not_regular_file", "声明路径是目录，不是普通文件"
            if not stat.S_ISREG(st.st_mode):
                return "invalid", None, "not_regular_file", "声明路径不是普通文件"
    actual, problem = _hash_regular(cur)
    if actual is not None:
        return "file", actual, None, None
    if problem == "missing":
        return "missing", None, None, None
    return "invalid", None, "unreadable", "现物存在但不可读，无法复量 sha256"


def _scope_dir(root: Path, scope: str) -> tuple[Path | None, str | None]:
    if scope == ".":
        return root, None
    cur = root
    for part in scope.split("/"):
        cur = cur / part
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            return None, None
        except OSError:
            return None, "unreadable"
        if stat.S_ISLNK(st.st_mode):
            return None, "symlink_scope"
        if not stat.S_ISDIR(st.st_mode):
            return None, "scope_not_directory"
    return cur, None


def _scan_extras(root: Path, base: Path, excludes: list[str]) -> list[tuple[str, str]]:
    extras: list[tuple[str, str]] = []
    for dirpath, dirnames, filenames in os.walk(base, topdown=True, followlinks=False):
        cur = Path(dirpath)
        kept: list[str] = []
        for d in sorted(dirnames):
            full = cur / d
            rel = full.relative_to(root).as_posix()
            if _is_excluded(rel, excludes):
                continue
            if full.is_symlink():
                extras.append((rel, "symlink"))
                continue
            kept.append(d)
        dirnames[:] = kept
        for fn in sorted(filenames):
            full = cur / fn
            rel = full.relative_to(root).as_posix()
            if _is_excluded(rel, excludes):
                continue
            if full.is_symlink():
                extras.append((rel, "symlink"))
            else:
                extras.append((rel, "file"))
    extras.sort(key=lambda x: x[0])
    return extras


def _mk_item(path: str, status: str, role: str | None, required: bool, expected: dict | None,
             actual: dict | None, reason_code: str | None, reason: str | None) -> dict:
    return {
        "path": path, "status": status, "role": role, "required": bool(required),
        "expected": expected, "actual": actual, "reason_code": reason_code, "reason": reason,
    }


def _empty_counts() -> dict:
    return {"files": 0, "ok": 0, "missing": 0, "mismatch": 0, "unexpected": 0, "invalid": 0}


# --------------------------------------------------------------------------- verify (read-only)
def verify(manifest_ref: str, root: Path | str | None = None) -> dict:
    """只读逐项校验清单与现物；返回 nf-verify-only-result/1（失败不抛，由调用方按 overall 映射错误码）。"""
    rootp, mpath = locate_manifest(manifest_ref, root)
    if not rootp.is_dir():
        _err("NF-VFY-002", f"验证根不存在或不是目录：{rootp}（不会创建）")
    return _verify_at(mpath, rootp)


def _verify_at(mpath: Path, rootp: Path) -> dict:
    try:
        raw = mpath.read_bytes()
    except OSError as exc:
        _err("NF-VFY-002", f"清单不可读：{mpath}（{exc}）")
    if len(raw) > MAX_MANIFEST_BYTES:
        _err("NF-VFY-001", f"清单过大（{len(raw)} bytes > {MAX_MANIFEST_BYTES}）：{mpath}")
    issues: list[dict] = []
    items: list[dict] = []
    counts = _empty_counts()
    mdisplay = _display_path(mpath, rootp)
    manifest_info: dict[str, Any] = {"id": None, "digest": None, "computed_digest": None, "path": mdisplay}
    scope_out = "."
    exclude_out: list[str] = []
    obj: Any = None
    try:
        obj = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        issues.append(_issue("manifest_unparseable", f"清单 JSON 不可解析（禁 BOM/重复键/浮点）：{exc}"))
    if obj is not None and not isinstance(obj, dict):
        issues.append(_issue("manifest_schema_invalid", "清单顶层必须是对象"))
        obj = None
    if isinstance(obj, dict):
        if isinstance(obj.get("id"), str):
            manifest_info["id"] = obj["id"]
        if isinstance(obj.get("manifest_digest"), str):
            manifest_info["digest"] = obj["manifest_digest"]
        try:
            manifest_info["computed_digest"] = digest({k: v for k, v in obj.items() if k != "manifest_digest"})
        except CanonicalError:
            manifest_info["computed_digest"] = None
        if isinstance(obj.get("scope"), str):
            scope_out = obj["scope"]
        if isinstance(obj.get("exclude"), list) and all(isinstance(x, str) for x in obj["exclude"]):
            exclude_out = list(obj["exclude"])
        schema_errs = _schema_errors(obj)
        if schema_errs:
            for e in schema_errs:
                issues.append(_issue("manifest_schema_invalid", f"{e['path']}: {e['message']}", e["path"]))
        else:
            items, counts = _verify_manifest(obj, rootp, issues)
    ok_only = all(it["status"] == "ok" or (it["status"] == "missing" and it["required"] is False) for it in items)
    overall = "valid" if not issues and ok_only else "invalid"
    res = {
        "schema": RESULT_SCHEMA,
        "manifest": manifest_info,
        "root": str(rootp),
        "scope": scope_out,
        "exclude": exclude_out,
        "items": items,
        "issues": issues,
        "counts": counts,
        "overall": overall,
    }
    res["verify_digest"] = digest(res)
    return res


def _verify_manifest(obj: dict, rootp: Path, issues: list[dict]) -> tuple[list[dict], dict]:
    items: list[dict] = []
    counts = _empty_counts()
    files = obj["files"]
    counts["files"] = len(files)
    computed = digest({k: v for k, v in obj.items() if k != "manifest_digest"})
    if computed != obj["manifest_digest"]:
        issues.append(_issue("manifest_digest_mismatch",
                             f"manifest_digest 与复算不符（声明 {obj['manifest_digest']}，复算 {computed}）",
                             "/manifest_digest"))
    expected_id = manifest_id(obj)
    if obj["id"] != expected_id:
        issues.append(_issue("manifest_id_mismatch", f"id 与复算不符（声明 {obj['id']}，复算 {expected_id}）", "/id"))
    seen: dict[str, int] = {}
    for i, ent in enumerate(files):
        k = _key(ent["path"])
        if k in seen:
            issues.append(_issue("duplicate_path", f"重复声明路径 {ent['path']}（首次 /files/{seen[k]}/path）", f"/files/{i}/path"))
        else:
            seen[k] = i
    scope = obj.get("scope", ".")
    scope_ok = True
    if scope != ".":
        prob = _path_problem(scope)
        if prob:
            scope_ok = False
            issues.append(_issue("unsafe_scope", f"scope 不是安全的根相对 POSIX 路径（{prob}）：{scope!r}", "/scope"))
    safe_excludes: list[str] = []
    seen_ex: set[str] = set()
    for i, ex in enumerate(obj.get("exclude", [])):
        prob = _path_problem(ex)
        if prob or ex == ".":
            issues.append(_issue("unsafe_exclude", f"exclude[{i}] 不是安全的根相对 POSIX 路径（{prob or 'root'}）：{ex!r}", f"/exclude/{i}"))
            continue
        k = _key(ex)
        if k in seen_ex:
            issues.append(_issue("duplicate_exclude", f"exclude 重复：{ex}", f"/exclude/{i}"))
            continue
        seen_ex.add(k)
        safe_excludes.append(ex)
    for ent in files:
        rel = ent["path"]
        role = ent.get("role")
        required = ent.get("required", True)
        expected = {"sha256": ent["sha256"], "bytes": ent["bytes"]}
        prob = _path_problem(rel)
        if prob:
            items.append(_mk_item(rel, "invalid", role, required, expected, None, "unsafe_path",
                                  f"不安全/非法路径（{prob}），拒绝读取"))
            counts["invalid"] += 1
            continue
        if scope_ok and not _within_scope(rel, scope):
            items.append(_mk_item(rel, "invalid", role, required, expected, None, "outside_scope",
                                  f"声明路径不在 scope（{scope}）内"))
            counts["invalid"] += 1
            continue
        kind, actual, rcode, rmsg = _inspect_existing(rootp, rel)
        if kind == "missing":
            items.append(_mk_item(rel, "missing", role, required, expected, None, "missing",
                                  "文件缺失（不自动创建/不重建）"))
            counts["missing"] += 1
        elif kind == "invalid":
            items.append(_mk_item(rel, "invalid", role, required, expected, None, rcode, rmsg))
            counts["invalid"] += 1
        else:
            assert actual is not None
            same_sha = actual["sha256"] == expected["sha256"]
            same_bytes = actual["bytes"] == expected["bytes"]
            if same_sha and same_bytes:
                items.append(_mk_item(rel, "ok", role, required, expected, actual, None, None))
                counts["ok"] += 1
            else:
                if not same_sha and not same_bytes:
                    rcode = "sha256_and_bytes_mismatch"
                    rmsg = (f"内容被改：sha256 与 bytes 均不符（expected bytes={expected['bytes']}，actual bytes={actual['bytes']}）")
                elif not same_bytes:
                    rcode = "bytes_mismatch"
                    rmsg = f"大小不符：expected bytes={expected['bytes']}，actual bytes={actual['bytes']}（sha256 一致）"
                else:
                    rcode = "sha256_mismatch"
                    rmsg = "内容被改：bytes 相同但 sha256 不同"
                items.append(_mk_item(rel, "mismatch", role, required, expected, actual, rcode, rmsg))
                counts["mismatch"] += 1
    if scope_ok:
        base, scope_problem = _scope_dir(rootp, scope)
        if scope_problem:
            issues.append(_issue("scope_invalid", f"scope 目录不可扫描（{scope_problem}）：{scope!r}", "/scope"))
        elif base is not None:
            declared_keys = {_key(e["path"]) for e in files if _path_problem(e["path"]) is None}
            for rel, kind in _scan_extras(rootp, base, safe_excludes):
                if _key(rel) in declared_keys:
                    continue
                if kind == "file":
                    actual, problem = _hash_regular(rootp / rel)
                    if actual is None:
                        items.append(_mk_item(rel, "unexpected", None, False, None, None, "unexpected_unreadable",
                                              f"清单未声明的额外文件（不可读：{problem}）"))
                    else:
                        items.append(_mk_item(rel, "unexpected", None, False, None, actual, "unexpected_file",
                                              "scope 内清单未声明的额外文件"))
                    counts["unexpected"] += 1
                elif kind == "symlink":
                    items.append(_mk_item(rel, "unexpected", None, False, None, None, "unexpected_symlink",
                                          "scope 内清单未声明的符号链接"))
                    counts["unexpected"] += 1
    return items, counts


def failure_code(doc: dict) -> str | None:
    """overall=valid → None；清单问题/无效项 → NF-VFY-003(exit3)；仅缺/改/多 → NF-VFY-004(exit1)。"""
    res = doc.get("verify") if doc.get("schema") == SHOW_SCHEMA and isinstance(doc.get("verify"), dict) else doc
    if res.get("overall") == "valid":
        return None
    if res.get("issues") or any(it.get("status") == "invalid" for it in res.get("items", [])):
        return "NF-VFY-003"
    return "NF-VFY-004"


def first_problem(doc: dict) -> str:
    res = doc.get("verify") if doc.get("schema") == SHOW_SCHEMA and isinstance(doc.get("verify"), dict) else doc
    if res.get("issues"):
        iss = res["issues"][0]
        return f"{iss['code']} · {iss.get('path', '-')} · {iss['message']}"
    for it in res.get("items", []):
        if it["status"] != "ok" and not (it["status"] == "missing" and it["required"] is False):
            return f"{it['status']} · {it['path']} · {it.get('reason_code') or '-'} · {it.get('reason') or ''}"
    return "overall=" + str(res.get("overall"))


# --------------------------------------------------------------------------- show / list (read-only)
def show(manifest_ref: str, root: Path | str | None = None) -> dict:
    res = verify(manifest_ref, root)
    doc = {
        "schema": SHOW_SCHEMA,
        "manifest_path": res["manifest"]["path"],
        "root": res["root"],
        "overall": res["overall"],
        "verify": res,
    }
    doc["show_digest"] = digest(doc)
    return doc


def list_manifests(root: Path | str | None = None) -> dict:
    rootp = Path(root).expanduser().resolve() if root else default_root()
    mdir = rootp / MANIFESTS_REL
    files = sorted(p for p in mdir.glob("*.json") if p.is_file()) if mdir.is_dir() else []
    rows: list[dict] = []
    for f in files:
        try:
            res = _verify_at(f.resolve(), rootp)
        except AppError:
            rows.append({"manifest_path": _display_path(f, rootp), "id": None, "digest": None,
                         "overall": "invalid", "valid": False, "counts": _empty_counts()})
            continue
        rows.append({
            "manifest_path": res["manifest"]["path"],
            "id": res["manifest"]["id"],
            "digest": res["manifest"]["digest"],
            "overall": res["overall"],
            "valid": res["overall"] == "valid",
            "counts": res["counts"],
        })
    rows.sort(key=lambda r: r["manifest_path"])
    counts = {"manifests": len(rows), "valid": sum(1 for r in rows if r["valid"]),
              "invalid": sum(1 for r in rows if not r["valid"])}
    doc = {"schema": LIST_SCHEMA, "root": str(rootp), "manifests": rows, "counts": counts}
    doc["list_digest"] = digest(doc)
    return doc


# --------------------------------------------------------------------------- human rendering
def render_verify(res: dict) -> str:
    c = res["counts"]
    mark = "✓" if res["overall"] == "valid" else "✗"
    lines = [
        "verify-only verify " + mark + " · overall=" + res["overall"]
        + " · files=" + str(c["files"]) + " · ok=" + str(c["ok"]) + " · missing=" + str(c["missing"])
        + " · mismatch=" + str(c["mismatch"]) + " · unexpected=" + str(c["unexpected"]) + " · invalid=" + str(c["invalid"]),
        "  manifest=" + res["manifest"]["path"] + " · id=" + str(res["manifest"]["id"])
        + " · digest=" + str(res["manifest"]["digest"]),
        "  root=" + res["root"] + " · scope=" + res["scope"] + " · exclude="
        + (",".join(res["exclude"]) if res["exclude"] else "-"),
    ]
    for it in res["items"]:
        parts = ["  [" + it["status"] + "] " + it["path"]]
        if it.get("role") is not None:
            parts.append("role=" + str(it["role"]))
        if it["required"] is False:
            parts.append("required=false")
        if it.get("expected") is not None:
            parts.append("expected bytes=" + str(it["expected"]["bytes"]) + " sha256=" + it["expected"]["sha256"])
        if it.get("actual") is not None:
            parts.append("actual bytes=" + str(it["actual"]["bytes"]) + " sha256=" + it["actual"]["sha256"])
        if it.get("reason_code") is not None:
            parts.append("reason=" + str(it["reason_code"]))
        if it.get("reason") is not None:
            parts.append("(" + str(it["reason"]) + ")")
        lines.append(" · ".join(parts))
    for iss in res["issues"]:
        lines.append("  ! " + iss["code"] + " · " + str(iss.get("path", "-")) + " · " + iss["message"])
    lines.append("verify_digest=" + res["verify_digest"])
    return "\n".join(lines)


def render_show(doc: dict) -> str:
    lines = [
        "verify-only show · manifest=" + doc["manifest_path"] + " · root=" + doc["root"] + " · overall=" + doc["overall"],
    ]
    lines.extend(render_verify(doc["verify"]).split("\n"))
    lines.append("show_digest=" + doc["show_digest"])
    return "\n".join(lines)


def render_list(doc: dict) -> str:
    c = doc["counts"]
    lines = ["verify-only list · manifests=" + str(c["manifests"]) + " · valid=" + str(c["valid"])
             + " · invalid=" + str(c["invalid"])]
    for row in doc["manifests"]:
        cc = row["counts"]
        lines.append("  " + ("valid" if row["valid"] else "INVALID") + " · " + str(row["id"])
                     + " · files=" + str(cc["files"]) + " · ok=" + str(cc["ok"]) + " · missing=" + str(cc["missing"])
                     + " · mismatch=" + str(cc["mismatch"]) + " · unexpected=" + str(cc["unexpected"])
                     + " · invalid=" + str(cc["invalid"]) + " · " + row["manifest_path"])
    lines.append("list_digest=" + doc["list_digest"])
    return "\n".join(lines)
