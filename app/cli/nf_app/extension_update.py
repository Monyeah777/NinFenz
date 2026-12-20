"""V7-82 扩展源与更新通道（nf-extension-update/1，纯 Python）。

本地多源（folder / zip / intranet-mirror）只读扫描 → 列更新 → 升级前 diff →
显式确认 upgrade（确认 + 具名人类 + 原因，歧义必须 --source）→ history 留痕 →
rollback 回上一已装版本。标准库 + canonical/errors；未接 Rust op/MCP/Studio。
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError

NL = b"\n"
MAX_BY = 120
MAX_REASON = 1000
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 32 * 1024 * 1024
MAX_FILES = 200
MAX_META = 32
MAX_PERMISSIONS = 64

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
SEMVER_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
SOURCE_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
EXT_ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")
PERM_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}(?:[.:][a-z0-9_-]{1,32}){0,3}$")
META_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
SEG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,79}$")
MACHINE_RE = re.compile(
    r"(^|[^a-z0-9])(ai|ai\.|a\.i\.|bot|model|gpt|llm|agent|machine|auto|system|robot|assistant|claude|deepseek)([^a-z0-9]|$)"
)
CTRL = ("\r", "\n", "\x00")
KINDS = ("folder", "zip", "intranet-mirror", "http-index", "intranet-http")
HTTP_KINDS = ("http-index", "intranet-http")
HTTP_TIMEOUT = 5.0
HTTP_MAX_REDIRECTS = 3
REGISTRY_FILE = "extension-sources.json"
STORE_DIR = "extension-store"

SOURCE_SCHEMA = "nf-extension-source/1"
REGISTRY_SCHEMA = "nf-extension-source-registry/1"
INDEX_SCHEMA = "nf-extension-index/1"
INSTALLED_SCHEMA = "nf-extension-installed/1"
SCAN_SCHEMA = "nf-extension-scan/1"
LIST_SCHEMA = "nf-extension-update-list/1"
DIFF_SCHEMA = "nf-extension-diff/1"
UPGRADE_SCHEMA = "nf-extension-upgrade/1"
ROLLBACK_SCHEMA = "nf-extension-rollback/1"
VERIFY_SCHEMA = "nf-extension-verify/1"
SOURCE_RESULT_SCHEMA = "nf-extension-source-result/1"


# ---------------------------------------------------------------- 基础
def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, fix=fix, path=path, result=result)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _valid_at(v: Any) -> bool:
    if not isinstance(v, str) or not AT_RE.fullmatch(v):
        return False
    try:
        datetime.datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_at(at: Any) -> str:
    if at is None:
        return _now()
    if not _valid_at(at):
        _err("NF-EXTU-001", "--at 必须为 UTC ISO YYYY-MM-DDTHH:MM:SSZ（实际 %r）；零写" % (at,), path="$.at")
    return at


def _norm_root(root: str | Path | None) -> Path:
    return Path(root if root is not None else ".").expanduser().resolve()


def _net_http():
    """延迟加载 opt-in HTTP 传输模块；本地 folder/zip 路径不触及它。"""
    return __import__((__package__ or "nf_app") + ".net_http", fromlist=["fetch"])


def _http_failure(exc: Exception, *, index: bool) -> "SourceInvalid":
    reason = getattr(exc, "reason", "http_error")
    status = getattr(exc, "status", None)
    message = getattr(exc, "message", str(exc))
    if isinstance(status, int) and 400 <= status < 500:
        return SourceInvalid("http_4xx", "GET %s 返回 HTTP %d" % ("index.json" if index else "payload", status))
    if isinstance(status, int) and status >= 500:
        return SourceInvalid("http_5xx", "GET %s 返回 HTTP %d" % ("index.json" if index else "payload", status))
    simple = {"timeout": "http_timeout", "truncated": "http_truncated",
              "unsafe_redirect": "http_unsafe_redirect", "too_many_redirects": "http_redirect_limit",
              "redirect_no_location": "http_redirect_invalid", "redirect_post_forbidden": "http_redirect_invalid"}
    if reason == "response_too_large":
        return SourceInvalid("index_too_large" if index else "payload_too_large", message)
    if reason in ("invalid_url", "unsupported_scheme", "userinfo_forbidden", "fragment_forbidden", "query_forbidden"):
        return SourceInvalid("http_url_invalid", "HTTP 源 URL 非法: " + message)
    return SourceInvalid(simple.get(reason, "http_connection"), "HTTP 源失败(%s): %s" % (reason, message))


def _http_status_check(resp: Any, *, index: bool) -> None:
    if 200 <= resp.status < 300:
        return
    what = "index.json" if index else "payload"
    if 400 <= resp.status < 500:
        raise SourceInvalid("http_4xx", "GET %s 返回 HTTP %d" % (what, resp.status))
    if resp.status >= 500:
        raise SourceInvalid("http_5xx", "GET %s 返回 HTTP %d" % (what, resp.status))
    raise SourceInvalid("http_status", "GET %s 返回非 2xx HTTP %d" % (what, resp.status))


def _lf_bytes(obj: Any) -> bytes:
    return canonical_bytes(obj) + NL


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".nf-extu-tmp-", dir=str(path.parent))
    tmp_path = Path(tmp)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(str(tmp_path), str(path))
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, obj: Any) -> None:
    _atomic_write_bytes(path, _lf_bytes(obj))


# ---------------------------------------------------------------- 语义校验
def _safe_rel_path(raw: Any) -> str:
    if not isinstance(raw, str) or not raw or len(raw) > 240 or raw.startswith("/"):
        raise ValueError("相对路径非法: %r" % (raw,))
    if "\\" in raw or ":" in raw or any(ord(ch) < 32 for ch in raw):
        raise ValueError("相对路径含禁用字符: %r" % (raw,))
    parts = raw.split("/")
    if len(parts) > 8:
        raise ValueError("相对路径层级过深: %r" % (raw,))
    for seg in parts:
        if seg in ("", ".", "..") or not SEG_RE.fullmatch(seg):
            raise ValueError("相对路径段非法: %r" % (raw,))
    return raw


def _validate_manifest(manifest: Any, where: str) -> None:
    if not isinstance(manifest, dict) or not (1 <= len(manifest) <= MAX_META):
        raise ValueError(where + ".manifest 必须为 1..%d 键对象" % MAX_META)
    if "name" not in manifest:
        raise ValueError(where + ".manifest 缺少 name")
    for k, v in manifest.items():
        if not isinstance(k, str) or not META_KEY_RE.fullmatch(k):
            raise ValueError(where + ".manifest 键非法: %r" % (k,))
        if not isinstance(v, str) or not (1 <= len(v) <= 500) or any(ch in v for ch in CTRL):
            raise ValueError(where + ".manifest.%s 必须为 1..500 字符串且无控制字符" % k)


def _validate_permissions(perms: Any, where: str) -> None:
    if not isinstance(perms, list) or len(perms) > MAX_PERMISSIONS:
        raise ValueError(where + ".permissions 必须为 <=%d 的数组" % MAX_PERMISSIONS)
    seen = set()
    for p in perms:
        if not isinstance(p, str) or not PERM_RE.fullmatch(p):
            raise ValueError(where + ".permissions 项非法: %r" % (p,))
        if p in seen:
            raise ValueError(where + ".permissions 重复: %r" % (p,))
        seen.add(p)


def _validate_files(files: Any, where: str) -> None:
    if not isinstance(files, list) or not (1 <= len(files) <= MAX_FILES):
        raise ValueError(where + ".files 必须为 1..%d 项数组" % MAX_FILES)
    seen = set()
    folded = set()
    total = 0
    paths = []
    for f in files:
        if not isinstance(f, dict) or set(f) != {"path", "sha256", "bytes"}:
            raise ValueError(where + ".files 项必须恰为 {path,sha256,bytes}")
        p = _safe_rel_path(f["path"])
        if p in seen or p.casefold() in folded:
            raise ValueError(where + ".files 路径重复: %r" % p)
        seen.add(p)
        folded.add(p.casefold())
        if not _hex64(f["sha256"]):
            raise ValueError(where + ".files[%s].sha256 非 64 位小写十六进制" % p)
        if not _is_int(f["bytes"]) or f["bytes"] < 0 or f["bytes"] > MAX_FILE_BYTES:
            raise ValueError(where + ".files[%s].bytes 非法" % p)
        total += f["bytes"]
        paths.append(p)
    if total > MAX_TOTAL_BYTES:
        raise ValueError(where + ".files 总字节超过上限")
    for p in paths:
        for other in paths:
            if p != other and other.startswith(p + "/"):
                raise ValueError(where + ".files 路径前缀冲突: %s / %s" % (p, other))


def _check_version(version: Any, where: str) -> str:
    if not isinstance(version, str) or len(version) > 100 or not SEMVER_RE.fullmatch(version):
        raise ValueError(where + ".version 不是合法 SemVer 2.0.0: %r" % (version,))
    return version


def _check_ext_id(ext_id: Any, where: str = "id") -> str:
    if not isinstance(ext_id, str) or len(ext_id) > 64 or not EXT_ID_RE.fullmatch(ext_id):
        raise ValueError(where + " 扩展 id 非法: %r" % (ext_id,))
    return ext_id


def _manifest_digest(ext_id: str, version: str, manifest: dict, permissions: list, files: list) -> str:
    return digest({"schema": "nf-extension-manifest/1", "id": ext_id, "version": version,
                   "manifest": manifest, "permissions": permissions, "files": files})


def _candidate_digest(ext_id: str, version: str, manifest: dict, permissions: list, files: list, md: str) -> str:
    return digest({"id": ext_id, "version": version, "manifest": manifest,
                   "permissions": permissions, "files": files, "manifest_digest": md})


def _version_digest(ext_id: str, version: str, manifest: dict, permissions: list, files: list, md: str, cd: str) -> str:
    return digest({"schema": "nf-extension-version/1", "id": ext_id, "version": version,
                   "manifest": manifest, "permissions": permissions, "files": files,
                   "manifest_digest": md, "candidate_digest": cd})


def _validate_candidate(c: Any, where: str) -> dict:
    keys = {"id", "version", "manifest", "permissions", "files", "manifest_digest", "candidate_digest"}
    if not isinstance(c, dict) or set(c) != keys:
        raise ValueError(where + " candidate 字段集合必须恰为 " + ",".join(sorted(keys)))
    ext_id = _check_ext_id(c["id"], where)
    version = _check_version(c["version"], where)
    _validate_manifest(c["manifest"], where)
    _validate_permissions(c["permissions"], where)
    _validate_files(c["files"], where)
    if not _hex64(c["manifest_digest"]) or not _hex64(c["candidate_digest"]):
        raise ValueError(where + " candidate 摘要必须为 64 位小写十六进制")
    md = _manifest_digest(ext_id, version, c["manifest"], c["permissions"], c["files"])
    if c["manifest_digest"] != md:
        raise ValueError(where + " manifest_digest 不符（重算 %s）" % md)
    cd = _candidate_digest(ext_id, version, c["manifest"], c["permissions"], c["files"], md)
    if c["candidate_digest"] != cd:
        raise ValueError(where + " candidate_digest 不符（重算 %s）" % cd)
    return c


# ---------------------------------------------------------------- SemVer 2.0.0 优先级
def parse_semver(version: str) -> tuple:
    if not isinstance(version, str):
        raise ValueError("SemVer 必须为字符串")
    m = SEMVER_RE.fullmatch(version)
    if not m:
        raise ValueError("非法 SemVer: %r" % (version,))
    pre = m.group(4)
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), (pre.split(".") if pre is not None else [])


def _pre_cmp(a: list, b: list) -> int:
    if not a and not b:
        return 0
    if not a:
        return 1
    if not b:
        return -1
    for x, y in zip(a, b):
        if x == y:
            continue
        xn, yn = x.isdigit(), y.isdigit()
        if xn and yn:
            return -1 if int(x) < int(y) else 1
        if xn != yn:
            return -1 if xn else 1
        return -1 if x < y else 1
    return -1 if len(a) < len(b) else (1 if len(a) > len(b) else 0)


def compare_semver(a: str, b: str) -> int:
    pa, pb = parse_semver(a), parse_semver(b)
    if pa[:3] != pb[:3]:
        return -1 if pa[:3] < pb[:3] else 1
    return _pre_cmp(pa[3], pb[3])


# ---------------------------------------------------------------- 源注册表
def _rpath(root: Path) -> Path:
    return root / REGISTRY_FILE


def _norm_priority(p: Any) -> int:
    if not _is_int(p) or p < 0 or p > 999:
        _err("NF-EXTU-001", "priority 必须为 0..999 的整数（实际 %r）" % (p,), path="$.priority")
    return p


def _norm_source_id(sid: Any) -> str:
    if not isinstance(sid, str) or not SOURCE_ID_RE.fullmatch(sid):
        _err("NF-EXTU-001", "源 id 非法：%r（小写字母开头，仅小写字母/数字/_/-，2..32）" % (sid,), path="$.id")
    return sid


def _validate_source_entry(entry: Any, where: str = "source") -> dict:
    if not isinstance(entry, dict) or not ({"schema", "id", "kind", "path"} <= set(entry) <= {"schema", "id", "kind", "path", "priority"}):
        raise ValueError(where + " 字段集合非法")
    if entry["schema"] != SOURCE_SCHEMA:
        raise ValueError(where + ".schema 必须为 " + SOURCE_SCHEMA)
    try:
        _norm_source_id(entry["id"])
    except AppError as exc:
        raise ValueError(where + ".id: " + str(exc.message))
    if entry["kind"] not in KINDS:
        raise ValueError(where + ".kind 必须为 " + "|".join(KINDS))
    if not isinstance(entry["path"], str) or not entry["path"] or len(entry["path"]) > 4096 or any(ch in entry["path"] for ch in CTRL):
        raise ValueError(where + ".path 非法")
    if entry["kind"] in HTTP_KINDS:
        try:
            _net_http().validate_url(entry["path"], allow_query=False)
        except Exception as exc:
            raise ValueError(where + ".path HTTP URL 非法: " + str(getattr(exc, "message", exc)))
    elif not Path(entry["path"]).is_absolute():
        raise ValueError(where + ".path 必须为登记时解析的绝对路径")
    if "priority" in entry:
        if not _is_int(entry["priority"]) or entry["priority"] < 0 or entry["priority"] > 999:
            raise ValueError(where + ".priority 必须为 0..999 整数")
    return dict(entry, priority=int(entry.get("priority", 100)))


def _load_registry(root: Path) -> dict:
    path = _rpath(root)
    if not path.exists():
        return {"schema": REGISTRY_SCHEMA, "sources": [], "registry_digest": digest({"schema": REGISTRY_SCHEMA, "sources": []})}
    if path.is_symlink() or not path.is_file():
        _err("NF-EXTU-003", "源注册表不是普通文件: %s" % path, path=str(path))
    try:
        raw = path.read_bytes()
        reg = loads_strict(raw)
    except (OSError, JsonParseError, CanonicalError) as exc:
        _err("NF-EXTU-003", "源注册表不可读/非法 JSON: %s" % exc, path=str(path))
    if not isinstance(reg, dict) or set(reg) != {"schema", "sources", "registry_digest"} or reg.get("schema") != REGISTRY_SCHEMA:
        _err("NF-EXTU-003", "源注册表形状非法（须 closed nf-extension-source-registry/1）", path=str(path))
    if not isinstance(reg["sources"], list) or not _hex64(reg["registry_digest"]):
        _err("NF-EXTU-003", "源注册表 sources/registry_digest 非法", path=str(path))
    seen = set()
    try:
        norm = []
        for i, entry in enumerate(reg["sources"]):
            e = _validate_source_entry(entry, "sources[%d]" % i)
            if e["id"] in seen:
                raise ValueError("重复源 id: " + e["id"])
            seen.add(e["id"])
            norm.append(e)
    except ValueError as exc:
        _err("NF-EXTU-003", "源注册表条目非法: %s" % exc, path=str(path))
    if digest({"schema": REGISTRY_SCHEMA, "sources": norm}) != reg["registry_digest"]:
        _err("NF-EXTU-003", "源注册表 registry_digest 不符（疑似篡改）", path=str(path))
    return {"schema": REGISTRY_SCHEMA, "sources": norm, "registry_digest": reg["registry_digest"]}


def _save_registry(root: Path, sources: list) -> str:
    sources = sorted(sources, key=lambda s: s["id"])
    regd = digest({"schema": REGISTRY_SCHEMA, "sources": sources})
    reg = {"schema": REGISTRY_SCHEMA, "sources": sources, "registry_digest": regd}
    _atomic_write_json(_rpath(root), reg)
    return regd


def _resolve_source_path(root: Path, kind: str, raw_path: Any) -> Path | str:
    if not isinstance(raw_path, str) or not raw_path.strip() or len(raw_path) > 4096 or any(ch in raw_path for ch in CTRL):
        _err("NF-EXTU-001", "--path 必须为非空路径", path="$.path")
    if kind in HTTP_KINDS:
        try:
            _net_http().validate_url(raw_path, allow_query=False)
        except Exception as exc:
            _err("NF-EXTU-001", "HTTP 源 --path 必须为 http/https 绝对 URL（禁 userinfo/query/fragment）: %s" % getattr(exc, "message", exc), path="$.path")
        return raw_path.rstrip("/")
    p = Path(raw_path).expanduser()
    if not p.is_absolute():
        p = root / p
    try:
        resolved = p.resolve(strict=True)
    except OSError:
        _err("NF-EXTU-001", "源路径不存在: %s" % raw_path, path=str(raw_path))
    if kind == "zip":
        if not resolved.is_file():
            _err("NF-EXTU-001", "kind=zip 的 --path 必须是 .zip 文件: %s" % resolved, path=str(resolved))
    else:
        if not resolved.is_dir():
            _err("NF-EXTU-001", "kind=%s 的 --path 必须是目录: %s" % (kind, resolved), path=str(resolved))
    return resolved


def add_source(root: str | Path | None, source_id: str, kind: str, path: str, priority: int = 100) -> dict:
    rt = _norm_root(root)
    sid = _norm_source_id(source_id)
    if kind not in KINDS:
        _err("NF-EXTU-001", "--kind 必须为 " + "|".join(KINDS), path="$.kind")
    pri = _norm_priority(priority)
    resolved = _resolve_source_path(rt, kind, path)
    reg = _load_registry(rt)
    if any(s["id"] == sid for s in reg["sources"]):
        _err("NF-EXTU-001", "源 id 已登记: %s（先 remove 或换 id；零写）" % sid, path="$.id")
    entry = {"schema": SOURCE_SCHEMA, "id": sid, "kind": kind, "path": str(resolved), "priority": pri}
    sources = reg["sources"] + [entry]
    regd = _save_registry(rt, sources)
    body = {"schema": SOURCE_RESULT_SCHEMA, "action": "add", "source": entry, "sources": reg["sources"] + [entry],
            "count": len(sources), "registry_digest": regd, "changed": True}
    body["result_digest"] = digest(body)
    return body


def remove_source(root: str | Path | None, source_id: str) -> dict:
    rt = _norm_root(root)
    sid = _norm_source_id(source_id)
    reg = _load_registry(rt)
    hit = [s for s in reg["sources"] if s["id"] == sid]
    if not hit:
        _err("NF-EXTU-002", "未登记源 id: %s" % sid, path="$.id")
    sources = [s for s in reg["sources"] if s["id"] != sid]
    regd = _save_registry(rt, sources)
    body = {"schema": SOURCE_RESULT_SCHEMA, "action": "remove", "removed": sid, "sources": sources,
            "count": len(sources), "registry_digest": regd, "changed": True}
    body["result_digest"] = digest(body)
    return body


def list_sources(root: str | Path | None) -> dict:
    rt = _norm_root(root)
    reg = _load_registry(rt)
    body = {"schema": SOURCE_RESULT_SCHEMA, "action": "list", "sources": reg["sources"],
            "count": len(reg["sources"]), "registry_digest": reg["registry_digest"], "changed": False}
    body["result_digest"] = digest(body)
    return body


# ---------------------------------------------------------------- 源读取（只读、坏源不崩）
class SourceInvalid(Exception):
    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason
        self.message = message


class LoadedSource:
    def __init__(self, entry: dict, index_digest: str, candidates: list):
        self.entry = entry
        self.index_digest = index_digest
        self.candidates = candidates
        self._payload_cache: dict = {}

    @property
    def id(self) -> str:
        return self.entry["id"]

    @property
    def kind(self) -> str:
        return self.entry["kind"]

    @property
    def priority(self) -> int:
        return self.entry.get("priority", 100)

    def read_payload(self, ext_id: str, version: str, rel: str) -> bytes:
        _safe_rel_path(rel)
        prefix = "payloads/%s/%s/" % (ext_id, version)
        full = prefix + rel
        if self.kind in HTTP_KINDS:
            if full in self._payload_cache:
                return self._payload_cache[full]
            net = _net_http()
            url = self.entry["path"].rstrip("/") + "/" + full
            try:
                resp = net.fetch("GET", url, timeout=HTTP_TIMEOUT, max_bytes=MAX_FILE_BYTES, max_redirects=HTTP_MAX_REDIRECTS)
            except Exception as exc:
                raise _http_failure(exc, index=False)
            _http_status_check(resp, index=False)
            self._payload_cache[full] = resp.body
            return resp.body
        if self.kind == "zip":
            try:
                with zipfile.ZipFile(self.entry["path"], "r") as zf:
                    info = zf.getinfo(full)
                    data = zf.read(info)
            except (OSError, KeyError, zipfile.BadZipFile, RuntimeError) as exc:
                raise SourceInvalid("payload_missing", "zip 内缺少/不可读 payload %s: %s" % (full, exc))
            return data
        base = Path(self.entry["path"]) / "payloads" / ext_id / version
        p = base.joinpath(*rel.split("/"))
        try:
            if p.is_symlink() or not p.is_file():
                raise SourceInvalid("payload_missing", "payload 不是普通文件: %s" % p)
            rp = p.resolve(strict=True)
            rb = base.resolve(strict=True)
            if rb != rp and rb not in rp.parents:
                raise SourceInvalid("payload_escape", "payload 越出来源目录: %s" % rel)
            return p.read_bytes()
        except OSError as exc:
            raise SourceInvalid("payload_missing", "payload 不可读: %s (%s)" % (p, exc))


def _zip_names(zf: zipfile.ZipFile) -> list:
    try:
        infos = zf.infolist()
    except Exception as exc:
        raise SourceInvalid("zip_invalid", "zip 目录不可读: %s" % exc)
    seen = set()
    total = 0
    names = []
    for zi in infos:
        name = zi.filename
        if not isinstance(name, str) or not name:
            raise SourceInvalid("zip_invalid", "zip 条目名为空")
        is_dir = name.endswith("/")
        key = name[:-1] if is_dir else name
        try:
            _safe_rel_path(key)
        except ValueError as exc:
            raise SourceInvalid("zip_path_unsafe", "zip 条目路径逃逸/非法: %r (%s)" % (name, exc))
        if key in seen:
            raise SourceInvalid("zip_invalid", "zip 条目重复: %r" % name)
        seen.add(key)
        mode = (zi.external_attr >> 16) & 0xFFFF
        if mode and stat.S_ISLNK(mode):
            raise SourceInvalid("zip_path_unsafe", "zip 含符号链接条目: %r" % name)
        if zi.flag_bits & 0x1:
            raise SourceInvalid("zip_invalid", "zip 条目加密不受支持: %r" % name)
        if zi.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise SourceInvalid("zip_invalid", "zip 压缩方式不受支持: %r" % name)
        if is_dir:
            continue
        if zi.file_size > MAX_FILE_BYTES:
            raise SourceInvalid("zip_too_large", "zip 条目超过单文件上限: %r" % name)
        total += zi.file_size
        if total > MAX_TOTAL_BYTES:
            raise SourceInvalid("zip_too_large", "zip 解压总量超过上限")
        names.append(name)
    return names


def _parse_index(raw: bytes) -> tuple:
    try:
        idx = loads_strict(raw)
    except (JsonParseError, CanonicalError, UnicodeDecodeError) as exc:
        raise SourceInvalid("index_invalid_json", "index.json 非法 JSON: %s" % exc)
    if not isinstance(idx, dict) or set(idx) != {"schema", "extensions", "index_digest"}:
        raise SourceInvalid("index_invalid_schema", "index.json 必须 closed {schema,extensions,index_digest}")
    if idx.get("schema") != INDEX_SCHEMA:
        raise SourceInvalid("index_invalid_schema", "index.schema 必须为 " + INDEX_SCHEMA)
    if not isinstance(idx["extensions"], list) or len(idx["extensions"]) > 500:
        raise SourceInvalid("index_invalid_schema", "index.extensions 必须为 <=500 数组")
    if not _hex64(idx["index_digest"]):
        raise SourceInvalid("index_invalid_digest", "index.index_digest 非 64 位小写十六进制")
    try:
        cands = [_validate_candidate(c, "extensions[%d]" % i) for i, c in enumerate(idx["extensions"])]
    except ValueError as exc:
        raise SourceInvalid("index_invalid_candidate", str(exc))
    seen = set()
    for c in cands:
        key = (c["id"], c["version"], c["candidate_digest"])
        if key in seen:
            raise SourceInvalid("index_duplicate_candidate", "index 重复候选: %s@%s" % (c["id"], c["version"]))
        seen.add(key)
    exp = digest({"schema": INDEX_SCHEMA, "extensions": idx["extensions"]})
    if exp != idx["index_digest"]:
        raise SourceInvalid("index_digest_mismatch", "index_digest 不符（重算 %s）" % exp)
    return idx, cands


def load_source(entry: dict) -> LoadedSource:
    sid = entry["id"]
    kind = entry["kind"]
    path = Path(entry["path"])
    if kind in HTTP_KINDS:
        net = _net_http()
        url = entry["path"].rstrip("/") + "/index.json"
        try:
            resp = net.fetch("GET", url, timeout=HTTP_TIMEOUT, max_bytes=MAX_FILE_BYTES, max_redirects=HTTP_MAX_REDIRECTS,
                             headers={"Accept": "application/json"})
        except Exception as exc:
            raise _http_failure(exc, index=True)
        _http_status_check(resp, index=True)
        raw = resp.body
    elif kind == "zip":
        if not path.is_file():
            raise SourceInvalid("zip_missing", "zip 源不存在或不是普通文件: %s" % path)
        try:
            with zipfile.ZipFile(path, "r") as zf:
                names = _zip_names(zf)
                if "index.json" not in names:
                    raise SourceInvalid("index_missing", "zip 内缺少 index.json")
                raw = zf.read("index.json")
        except SourceInvalid:
            raise
        except (OSError, zipfile.BadZipFile, RuntimeError, ValueError) as exc:
            raise SourceInvalid("zip_invalid", "无法读取 zip 源: %s" % exc)
    else:
        if not path.is_dir():
            raise SourceInvalid("source_missing", "源目录不存在: %s" % path)
        ip = path / "index.json"
        try:
            if ip.is_symlink() or not ip.is_file():
                raise SourceInvalid("index_missing", "源目录缺少普通文件 index.json: %s" % ip)
            rp = ip.resolve(strict=True)
            rb = path.resolve(strict=True)
            if rb != rp and rb not in rp.parents:
                raise SourceInvalid("index_escape", "index.json 越出来源目录")
            raw = ip.read_bytes()
        except SourceInvalid:
            raise
        except OSError as exc:
            raise SourceInvalid("index_missing", "index.json 不可读: %s" % exc)
    if len(raw) > MAX_FILE_BYTES:
        raise SourceInvalid("index_too_large", "index.json 超过大小上限")
    idx, cands = _parse_index(raw)
    loaded = LoadedSource(entry, idx["index_digest"], cands)
    # 只读重验所有 payload 字节与文件清单
    for c in cands:
        for f in c["files"]:
            try:
                data = loaded.read_payload(c["id"], c["version"], f["path"])
            except SourceInvalid:
                raise
            if len(data) != f["bytes"]:
                raise SourceInvalid("payload_bytes_mismatch", "payload 字节数不符: %s@%s %s（期望 %d 实际 %d）" % (c["id"], c["version"], f["path"], f["bytes"], len(data)))
            if sha256_hex(data) != f["sha256"]:
                raise SourceInvalid("payload_sha256_mismatch", "payload sha256 不符: %s@%s %s" % (c["id"], c["version"], f["path"]))
    return loaded


def _try_load_source(entry: dict) -> tuple:
    try:
        ls = load_source(entry)
        return ls, None
    except SourceInvalid as exc:
        return None, exc
    except Exception as exc:  # 坏源绝不让 scan/list 崩
        return None, SourceInvalid("source_unreadable", "%s: %s" % (type(exc).__name__, exc))


def _public_source(entry: dict, ls: LoadedSource | None, exc: SourceInvalid | None, *, detailed: bool = False) -> dict:
    base = {"id": entry["id"], "kind": entry["kind"], "path": entry["path"], "priority": entry.get("priority", 100)}
    if ls is None:
        base.update({"state": "invalid", "reason": exc.reason if exc else "invalid", "detail": exc.message if exc else "", "index_digest": None, "candidates": []})
        return base
    cands = []
    for c in sorted(ls.candidates, key=lambda x: (x["id"], x["version"], x["candidate_digest"])):
        row = {"id": c["id"], "version": c["version"], "manifest_digest": c["manifest_digest"], "candidate_digest": c["candidate_digest"]}
        if detailed:
            row.update({"manifest": c["manifest"], "permissions": c["permissions"], "files": c["files"]})
        cands.append(row)
    base.update({"state": "ok", "reason": None, "index_digest": ls.index_digest, "candidates": cands})
    return base


def _load_all_sources(root: Path) -> tuple:
    reg = _load_registry(root)
    loaded = []
    summary = []
    for entry in reg["sources"]:
        ls, exc = _try_load_source(entry)
        loaded.append((entry, ls, exc))
        summary.append(_public_source(entry, ls, exc))
    return reg, loaded, summary


def _scan_sources_record(root: Path) -> tuple:
    _reg, loaded, summary = _load_all_sources(root)
    public = []
    for entry, ls, exc in loaded:
        pub = _public_source(entry, ls, exc)
        public.append(pub)
    counts = {"sources": len(public), "ok": sum(1 for s in public if s["state"] == "ok"),
              "invalid": sum(1 for s in public if s["state"] != "ok"),
              "candidates": sum(len(s["candidates"]) for s in public),
              "indexes": sum(1 for s in public if s["state"] == "ok")}
    body = {"schema": SCAN_SCHEMA, "sources": public, "counts": counts}
    body["scan_digest"] = digest(body)
    return body, loaded


def scan(root: str | Path | None) -> dict:
    rt = _norm_root(root)
    body, _loaded = _scan_sources_record(rt)
    return body


# ---------------------------------------------------------------- 已安装记录
def _store_root(root: Path) -> Path:
    return root / STORE_DIR


def _record_path(root: Path, ext_id: str) -> Path:
    return _store_root(root) / (ext_id + ".json")


def _version_dir(root: Path, ext_id: str, version: str) -> Path:
    return _store_root(root) / ext_id / version


def _validate_history_entry(entry: Any, i: int, prev: str | None, ext_id: str, versions: dict) -> str:
    keys = {"seq", "action", "from_version", "to_version", "source_id", "candidate_digest",
            "at", "by", "reason", "prev_history_digest", "history_digest"}
    where = "history[%d]" % i
    if not isinstance(entry, dict) or set(entry) != keys:
        raise ValueError(where + " 字段集合非法")
    if entry["seq"] != i + 1:
        raise ValueError(where + ".seq 必须为 %d" % (i + 1))
    if entry["action"] not in ("install", "upgrade", "rollback"):
        raise ValueError(where + ".action 非法")
    if entry["from_version"] is not None:
        _check_version(entry["from_version"], where)
        if entry["from_version"] not in versions:
            raise ValueError(where + ".from_version 未安装")
    _check_version(entry["to_version"], where)
    if entry["to_version"] not in versions:
        raise ValueError(where + ".to_version 未安装")
    if entry["action"] in ("install", "upgrade") and entry["from_version"] is None and entry["action"] == "upgrade":
        raise ValueError(where + " upgrade 必须有 from_version")
    if entry["action"] == "install" and i != 0:
        raise ValueError(where + " install 只能作为第一条历史")
    if entry["source_id"] is not None and (not isinstance(entry["source_id"], str) or not SOURCE_ID_RE.fullmatch(entry["source_id"])):
        raise ValueError(where + ".source_id 非法")
    if not _hex64(entry["candidate_digest"]):
        raise ValueError(where + ".candidate_digest 非法")
    if entry["candidate_digest"] != versions[entry["to_version"]]["candidate_digest"]:
        raise ValueError(where + ".candidate_digest 与 to_version 不符")
    if not _valid_at(entry["at"]):
        raise ValueError(where + ".at 非法")
    if not _check_human(entry["by"]):
        raise ValueError(where + ".by 必须为具名人类标识（human:<name> 或 <name>）")
    if not isinstance(entry["reason"], str) or not entry["reason"].strip() or len(entry["reason"]) > MAX_REASON or any(ch in entry["reason"] for ch in CTRL):
        raise ValueError(where + ".reason 非法")
    if prev is None:
        if entry["prev_history_digest"] is not None:
            raise ValueError(where + ".prev_history_digest 首条必须为 null")
    elif entry["prev_history_digest"] != prev:
        raise ValueError(where + ".prev_history_digest 与上一条 history_digest 不符（链断）")
    if not _hex64(entry["history_digest"]):
        raise ValueError(where + ".history_digest 非法")
    body = {k: v for k, v in entry.items() if k != "history_digest"}
    if digest(body) != entry["history_digest"]:
        raise ValueError(where + ".history_digest 不符")
    return entry["history_digest"]


def _validate_record(rec: Any, where: str = "installed") -> dict:
    keys = {"schema", "id", "active_version", "previous_version", "versions", "history", "state_digest"}
    if not isinstance(rec, dict) or set(rec) != keys:
        raise ValueError(where + " 字段集合必须恰为 " + ",".join(sorted(keys)))
    if rec["schema"] != INSTALLED_SCHEMA:
        raise ValueError(where + ".schema 必须为 " + INSTALLED_SCHEMA)
    ext_id = _check_ext_id(rec["id"], where)
    _check_version(rec["active_version"], where)
    if rec["previous_version"] is not None:
        _check_version(rec["previous_version"], where)
    if not isinstance(rec["versions"], list) or not rec["versions"]:
        raise ValueError(where + ".versions 必须非空")
    vkeys = {"version", "manifest", "permissions", "files", "manifest_digest", "candidate_digest",
             "digest", "source_id", "installed_at", "installed_by", "reason"}
    versions = {}
    for i, v in enumerate(rec["versions"]):
        w = where + ".versions[%d]" % i
        if not isinstance(v, dict) or set(v) != vkeys:
            raise ValueError(w + " 字段集合非法")
        ver = _check_version(v["version"], w)
        if ver in versions:
            raise ValueError(w + ".version 重复: " + ver)
        _validate_manifest(v["manifest"], w)
        _validate_permissions(v["permissions"], w)
        _validate_files(v["files"], w)
        md = _manifest_digest(ext_id, ver, v["manifest"], v["permissions"], v["files"])
        cd = _candidate_digest(ext_id, ver, v["manifest"], v["permissions"], v["files"], md)
        vd = _version_digest(ext_id, ver, v["manifest"], v["permissions"], v["files"], md, cd)
        if v["manifest_digest"] != md or v["candidate_digest"] != cd or v["digest"] != vd:
            raise ValueError(w + " manifest/candidate/version digest 不符")
        if not isinstance(v["source_id"], str) or not v["source_id"] or len(v["source_id"]) > 64:
            raise ValueError(w + ".source_id 非法")
        if not _valid_at(v["installed_at"]):
            raise ValueError(w + ".installed_at 非法")
        if not _check_human(v["installed_by"]):
            raise ValueError(w + ".installed_by 必须为具名人类标识")
        if not isinstance(v["reason"], str) or not v["reason"].strip() or len(v["reason"]) > MAX_REASON or any(ch in v["reason"] for ch in CTRL):
            raise ValueError(w + ".reason 非法")
        versions[ver] = v
    if rec["active_version"] not in versions:
        raise ValueError(where + ".active_version 未出现在 versions")
    if rec["previous_version"] is not None:
        if rec["previous_version"] not in versions:
            raise ValueError(where + ".previous_version 未出现在 versions")
        if rec["previous_version"] == rec["active_version"]:
            raise ValueError(where + ".previous_version 不能等于 active_version")
    if not isinstance(rec["history"], list) or not rec["history"]:
        raise ValueError(where + ".history 必须非空")
    prev = None
    for i, h in enumerate(rec["history"]):
        prev = _validate_history_entry(h, i, prev, ext_id, versions)
    if rec["history"][-1]["to_version"] != rec["active_version"]:
        raise ValueError(where + " history 最后一条 to_version 必须等于 active_version")
    if not _hex64(rec["state_digest"]):
        raise ValueError(where + ".state_digest 非法")
    if digest({k: v for k, v in rec.items() if k != "state_digest"}) != rec["state_digest"]:
        raise ValueError(where + ".state_digest 不符")
    return rec


def _verify_version_tree(root: Path, ext_id: str, v: dict) -> list:
    """返回问题列表（空=完全一致）。只读。"""
    issues = []
    base = _version_dir(root, ext_id, v["version"])
    if base.is_symlink() or not base.is_dir():
        return [{"code": "installed_payload_missing", "path": str(base), "message": "版本快照目录缺失"}]
    expected = {f["path"]: f for f in v["files"]}
    actual = {}
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dp = Path(dirpath)
        for dn in dirnames:
            p = dp / dn
            if p.is_symlink():
                issues.append({"code": "installed_payload_unexpected", "path": p.relative_to(base).as_posix(), "message": "快照含符号链接目录"})
        for fn in filenames:
            p = dp / fn
            rel = p.relative_to(base).as_posix()
            actual[rel] = p
    for rel in sorted(set(actual) - set(expected)):
        issues.append({"code": "installed_payload_unexpected", "path": rel, "message": "快照含未登记文件"})
    for rel, f in sorted(expected.items()):
        p = actual.get(rel)
        if p is None:
            issues.append({"code": "installed_payload_missing", "path": rel, "message": "快照缺少文件"})
            continue
        if p.is_symlink() or not p.is_file():
            issues.append({"code": "installed_payload_type", "path": rel, "message": "快照文件不是普通文件"})
            continue
        try:
            data = p.read_bytes()
        except OSError as exc:
            issues.append({"code": "installed_payload_unreadable", "path": rel, "message": str(exc)})
            continue
        if len(data) != f["bytes"] or sha256_hex(data) != f["sha256"]:
            issues.append({"code": "installed_payload_tampered", "path": rel, "message": "快照文件字节/sha256 与记录不符"})
    return issues


def _read_installed(root: Path, ext_id: str) -> dict:
    path = _record_path(root, ext_id)
    if not path.exists():
        _err("NF-EXTU-002", "未安装扩展: %s（缺少 %s）" % (ext_id, path), path=str(path))
    if path.is_symlink() or not path.is_file():
        _err("NF-EXTU-003", "已安装记录不是普通文件: %s" % path, path=str(path))
    try:
        raw = path.read_bytes()
        rec = loads_strict(raw)
    except (OSError, JsonParseError, CanonicalError) as exc:
        _err("NF-EXTU-003", "已安装记录不可读/非法 JSON: %s" % exc, path=str(path))
    try:
        _validate_record(rec, "installed")
    except ValueError as exc:
        _err("NF-EXTU-003", "已安装记录完整性无效: %s" % exc, path=str(path))
    if rec["id"] != ext_id:
        _err("NF-EXTU-003", "已安装记录 id 与文件名不符: %s != %s" % (rec["id"], ext_id), path=str(path))
    problems = []
    for v in rec["versions"]:
        for p in _verify_version_tree(root, ext_id, v):
            p["version"] = v["version"]
            problems.append(p)
    if problems:
        _err("NF-EXTU-003", "已安装 payload 快照被篡改/缺失: %s" % "; ".join("%s:%s" % (p.get("version"), p["code"]) for p in problems[:6]), path=str(path))
    return rec


def _installed_ids(root: Path) -> list:
    sr = _store_root(root)
    if not sr.exists():
        return []
    if sr.is_symlink() or not sr.is_dir():
        _err("NF-EXTU-003", "extension-store 不是普通目录: %s" % sr, path=str(sr))
    ids = []
    for p in sorted(sr.iterdir()):
        if p.is_file() and p.suffix == ".json":
            ids.append(p.stem)
    return ids


def _new_version_entry(ext_id: str, c: dict, source_id: str, at: str, by: str, reason: str) -> dict:
    md = _manifest_digest(ext_id, c["version"], c["manifest"], c["permissions"], c["files"])
    cd = _candidate_digest(ext_id, c["version"], c["manifest"], c["permissions"], c["files"], md)
    vd = _version_digest(ext_id, c["version"], c["manifest"], c["permissions"], c["files"], md, cd)
    return {"version": c["version"], "manifest": c["manifest"], "permissions": c["permissions"], "files": c["files"],
            "manifest_digest": md, "candidate_digest": cd, "digest": vd,
            "source_id": source_id, "installed_at": at, "installed_by": by, "reason": reason}


def _append_history(rec: dict, action: str, from_version: str | None, to_version: str, source_id: str | None,
                    candidate_digest: str, at: str, by: str, reason: str) -> dict:
    prev = rec["history"][-1]["history_digest"] if rec["history"] else None
    entry = {"seq": len(rec["history"]) + 1, "action": action, "from_version": from_version,
             "to_version": to_version, "source_id": source_id, "candidate_digest": candidate_digest,
             "at": at, "by": by, "reason": reason, "prev_history_digest": prev}
    entry["history_digest"] = digest(entry)
    return entry


def _reseal_record(rec: dict) -> dict:
    rec.pop("state_digest", None)
    rec["state_digest"] = digest(rec)
    return rec


# ---------------------------------------------------------------- 人类写闸
def _check_human(raw: Any) -> bool:
    if not isinstance(raw, str):
        return False
    text = raw.strip()
    if not text or len(text) > MAX_BY or any(ch in raw for ch in CTRL):
        return False
    name = text[6:] if text.startswith("human:") else text
    if text.startswith("human:"):
        if not name or ":" in name or any(ch.isspace() for ch in name):
            return False
    if MACHINE_RE.search(name.lower()):
        return False
    return True


def _norm_human(raw: Any) -> str:
    if not _check_human(raw):
        _err("NF-EXTU-005", "--by 必须是具名人类标识（human:<name> 或 <name>，拒绝机器/自动身份）；零写", path="$.by")
    text = raw.strip()
    if text.startswith("human:"):
        return text
    return "human:" + text


def _gate(confirm: Any, by: Any, reason: Any) -> tuple:
    if confirm is not True:
        _err("NF-EXTU-005", "写操作必须显式 --confirm 表示人工确认；未确认零写")
    actor = _norm_human(by)
    if not isinstance(reason, str) or not reason.strip():
        _err("NF-EXTU-005", "--reason 必须为非空原因；零写", path="$.reason")
    rs = reason.strip()
    if len(rs) > MAX_REASON or any(ch in rs for ch in CTRL):
        _err("NF-EXTU-005", "--reason 长度必须 <=%d 且无控制字符；零写" % MAX_REASON, path="$.reason")
    return actor, rs


def _norm_sha_opt(raw: Any, what: str) -> str | None:
    if raw is None:
        return None
    if not _hex64(raw):
        _err("NF-EXTU-001", "%s 必须为 64 位小写十六进制 sha256（实际 %r）；零写" % (what, raw), path="$." + what.lstrip("-").replace("-", "_"))
    return raw


# ---------------------------------------------------------------- 选择候选
def _offers(loaded: list, ext_id: str, current: str) -> list:
    out = []
    for entry, ls, exc in loaded:
        if ls is None:
            continue
        for c in ls.candidates:
            if c["id"] != ext_id:
                continue
            try:
                cmp = compare_semver(c["version"], current)
            except ValueError:
                continue
            if cmp > 0:
                out.append({"entry": entry, "loaded": ls, "candidate": c})
    return out


def _offer_rows(offers: list) -> list:
    rows = []
    for o in offers:
        c = o["candidate"]
        rows.append({"source": o["entry"]["id"], "source_kind": o["entry"]["kind"],
                     "priority": o["entry"].get("priority", 100), "version": c["version"],
                     "candidate_digest": c["candidate_digest"], "manifest_digest": c["manifest_digest"]})
    return sorted(rows, key=lambda r: (r["version"], r["candidate_digest"], r["source"]))


def _distinct(offers: list) -> list:
    return sorted({(o["candidate"]["version"], o["candidate"]["candidate_digest"]) for o in offers})


def _select(offers: list, source: str | None, version: str | None, *, ext_id: str) -> dict:
    avail = [(o["candidate"]["version"], o["candidate"]["candidate_digest"]) for o in offers]
    if not offers:
        _err("NF-EXTU-008", "扩展 %s 没有可用更新（源中无更新于当前版本的候选）" % ext_id)
    pool = offers
    if source is not None:
        if not isinstance(source, str) or not source:
            _err("NF-EXTU-001", "--source 必须为非空源 id")
        pool = [o for o in pool if o["entry"]["id"] == source]
        if not pool:
            _err("NF-EXTU-008", "源 %s 未提供扩展 %s 的可用更新" % (source, ext_id))
    if version is not None:
        try:
            _check_version(version, "--version")
        except ValueError as exc:
            _err("NF-EXTU-001", "--version 非法: %s" % exc)
        pool = [o for o in pool if o["candidate"]["version"] == version]
        if not pool:
            _err("NF-EXTU-008", "没有扩展 %s 的候选版本 %s 可用更新" % (ext_id, version))
    distinct = _distinct(pool)
    if len(distinct) > 1:
        rows = [r for r in _offer_rows(pool)]
        detail = "; ".join("%s@%s[%s]" % (r["source"], r["version"], r["candidate_digest"][:12]) for r in rows)
        hint = "请用 --source 明确来源" + ("（同一来源仍有多个候选，还需 --version）" if source is not None else "；同源多版本时再加 --version")
        _err("NF-EXTU-006", "候选冲突/歧义（不静默选择）: %s；%s" % (detail, hint), result={"candidates": rows, "distinct": [{"version": v, "candidate_digest": d} for v, d in distinct]})
    # 同一内容可能由多个源提供：未指定 --source 时按 priority 大者优先、再按 source id 字典序最小
    chosen = sorted(pool, key=lambda o: (-o["entry"].get("priority", 100), o["entry"]["id"]))[0]
    return {"offer": chosen, "pool": pool, "distinct": distinct, "all_offers": offers}


def _source_info(entry: dict) -> dict:
    return {"id": entry["id"], "kind": entry["kind"], "priority": entry.get("priority", 100)}


def _build_diff(root: Path, rec: dict, sel: dict) -> dict:
    ext_id = rec["id"]
    offer = sel["offer"]
    entry = offer["entry"]
    c = offer["candidate"]
    old = next(v for v in rec["versions"] if v["version"] == rec["active_version"])
    new_ver = c["version"]
    # 元数据
    om, nm = old["manifest"], c["manifest"]
    meta_added = [{"key": k, "value": nm[k]} for k in sorted(set(nm) - set(om))]
    meta_removed = [{"key": k, "value": om[k]} for k in sorted(set(om) - set(nm))]
    meta_changed = [{"key": k, "from": om[k], "to": nm[k]} for k in sorted(set(om) & set(nm)) if om[k] != nm[k]]
    p_added = sorted(set(c["permissions"]) - set(old["permissions"]))
    p_removed = sorted(set(old["permissions"]) - set(c["permissions"]))
    of = {f["path"]: f for f in old["files"]}
    nf = {f["path"]: f for f in c["files"]}
    f_added = [{"path": p, **nf[p]} for p in sorted(set(nf) - set(of))]
    f_removed = [{"path": p, **of[p]} for p in sorted(set(of) - set(nf))]
    f_changed = []
    for p in sorted(set(of) & set(nf)):
        a, b = of[p], nf[p]
        if a["sha256"] != b["sha256"] or a["bytes"] != b["bytes"]:
            f_changed.append({"path": p, "from": {"sha256": a["sha256"], "bytes": a["bytes"]},
                              "to": {"sha256": b["sha256"], "bytes": b["bytes"]},
                              "sha256": {"from": a["sha256"], "to": b["sha256"]},
                              "bytes": {"from": a["bytes"], "to": b["bytes"]}})
    warnings = []
    if p_added:
        warnings.append({"kind": "new_permissions", "permissions": p_added,
                         "message": "新增权限提醒: " + ", ".join(p_added)})
    if f_added or f_removed or f_changed:
        warnings.append({"kind": "files_changed", "added": len(f_added), "removed": len(f_removed),
                         "changed": len(f_changed), "message": "文件清单变化: +%d -%d ~%d" % (len(f_added), len(f_removed), len(f_changed))})
    core = {
        "schema": DIFF_SCHEMA, "extension": ext_id,
        "from": {"version": old["version"], "manifest": om, "permissions": old["permissions"],
                 "files": old["files"], "manifest_digest": old["manifest_digest"], "digest": old["digest"]},
        "to": {"version": new_ver, "manifest": nm, "permissions": c["permissions"],
               "files": c["files"], "manifest_digest": c["manifest_digest"], "candidate_digest": c["candidate_digest"]},
        "version_change": {"from": old["version"], "to": new_ver, "direction": "upgrade"},
        "metadata": {"added": meta_added, "removed": meta_removed, "changed": meta_changed},
        "permissions": {"added": p_added, "removed": p_removed},
        "files": {"added": f_added, "removed": f_removed, "changed": f_changed},
        "digest": {"from": old["digest"], "to": c["candidate_digest"], "changed": old["digest"] != c["candidate_digest"]},
        "source": _source_info(entry), "candidate_digest": c["candidate_digest"],
        "manifest_digest": {"from": old["manifest_digest"], "to": c["manifest_digest"]},
        "warnings": warnings,
    }
    diff_digest = digest(core)
    plan = {"schema": "nf-extension-update-plan/1", "extension": ext_id,
            "from_version": old["version"], "to_version": new_ver, "source_id": entry["id"],
            "candidate_digest": c["candidate_digest"], "installed_state_digest": rec["state_digest"],
            "diff_digest": diff_digest}
    plan["plan_digest"] = digest(plan)
    body = dict(core)
    body["diff_digest"] = diff_digest
    body["plan"] = plan
    body["plan_digest"] = plan["plan_digest"]
    body["result_digest"] = digest(body)
    return body


def diff_update(root: str | Path | None, ext_id: str, source: str | None = None, version: str | None = None) -> dict:
    rt = _norm_root(root)
    try:
        _check_ext_id(ext_id)
    except ValueError as exc:
        _err("NF-EXTU-001", str(exc))
    rec = _read_installed(rt, ext_id)
    _reg, loaded, _summary = _load_all_sources(rt)
    offers = _offers(loaded, ext_id, rec["active_version"])
    sel = _select(offers, source, version, ext_id=ext_id)
    return _build_diff(rt, rec, sel)


# ---------------------------------------------------------------- list-updates / show / verify
def list_updates(root: str | Path | None) -> dict:
    rt = _norm_root(root)
    _reg, loaded, summary = _load_all_sources(rt)
    ids = _installed_ids(rt)
    updates = []
    conflicts = []
    up_to_date = []
    seen_ext = []
    for ext_id in ids:
        rec = _read_installed(rt, ext_id)
        seen_ext.append(ext_id)
        offers = _offers(loaded, ext_id, rec["active_version"])
        if not offers:
            up_to_date.append({"extension": ext_id, "current_version": rec["active_version"]})
            continue
        distinct = _distinct(offers)
        is_conflict = len(distinct) > 1
        best = sorted(offers, key=lambda o: (-o["entry"].get("priority", 100), o["entry"]["id"]))[0]
        for o in sorted(offers, key=lambda x: (x["candidate"]["version"], x["entry"]["id"])):
            c = o["candidate"]
            row = {"extension": ext_id, "current_version": rec["active_version"],
                   "available_version": c["version"], "source": o["entry"]["id"],
                   "source_kind": o["entry"]["kind"], "priority": o["entry"].get("priority", 100),
                   "candidate_digest": c["candidate_digest"], "manifest_digest": c["manifest_digest"],
                   "conflict": is_conflict, "selected": (not is_conflict and o is best)}
            updates.append(row)
        if is_conflict:
            conflicts.append({"extension": ext_id, "current_version": rec["active_version"],
                              "candidates": _offer_rows(offers), "reason": "multiple_candidates",
                              "message": "同 id 存在多个不同候选（版本或摘要不同），须 --source 明确选择"})
    counts = {"installed": len(ids), "updates": len(updates), "extensions_with_updates": len({u["extension"] for u in updates}),
              "conflicts": len(conflicts), "up_to_date": len(up_to_date),
              "invalid_sources": sum(1 for s in summary if s["state"] != "ok"), "sources": len(summary)}
    body = {"schema": LIST_SCHEMA, "sources": summary, "updates": updates, "conflicts": conflicts,
            "up_to_date": up_to_date, "counts": counts}
    body["list_digest"] = digest(body)
    return body


def show(root: str | Path | None, ext_id: str) -> dict:
    rt = _norm_root(root)
    try:
        _check_ext_id(ext_id)
    except ValueError as exc:
        _err("NF-EXTU-001", str(exc))
    return _read_installed(rt, ext_id)


def _issue(code: str, kind: str, message: str, **extra) -> dict:
    d = {"code": code, "kind": kind, "message": message}
    d.update(extra)
    return d


def verify(root: str | Path | None, ext_id: str | None = None, expect_digest: str | None = None) -> dict:
    rt = _norm_root(root)
    exp = _norm_sha_opt(expect_digest, "--expect-digest")
    if ext_id is not None:
        try:
            _check_ext_id(ext_id)
        except ValueError as exc:
            _err("NF-EXTU-001", str(exc))
    issues = []
    source_rows = []
    installed_rows = []
    # 指定 EXT 时只核验该扩展的已装记录（源是可选供给，已装 store 自包含）；无 EXT 时全量核验源+已装
    if ext_id is None:
        reg = None
        try:
            reg = _load_registry(rt)
        except AppError as exc:
            issues.append(_issue("registry_invalid", "invalid", exc.message or "registry invalid", target="registry"))
        if reg is not None:
            for entry in reg["sources"]:
                ls, exc = _try_load_source(entry)
                if ls is None:
                    source_rows.append({"id": entry["id"], "state": "invalid", "reason": exc.reason if exc else "invalid", "index_digest": None})
                    issues.append(_issue("source_" + (exc.reason if exc else "invalid"), "invalid",
                                         "源 %s 无效: %s" % (entry["id"], exc.message if exc else "invalid"),
                                         target="source:" + entry["id"]))
                else:
                    source_rows.append({"id": entry["id"], "state": "valid", "reason": None, "index_digest": ls.index_digest})
    ids = [ext_id] if ext_id is not None else _installed_ids(rt)
    ok_installed = 0
    for iid in ids:
        try:
            rec = _read_installed(rt, iid)
            installed_rows.append({"id": iid, "active_version": rec["active_version"],
                                   "previous_version": rec["previous_version"],
                                   "state": "valid", "state_digest": rec["state_digest"]})
            ok_installed += 1
        except AppError as exc:
            installed_rows.append({"id": iid, "active_version": None, "previous_version": None,
                                   "state": "invalid", "state_digest": None})
            issues.append(_issue("installed_invalid", "invalid", exc.message or "installed invalid", target="installed:" + iid))
    counts = {"sources": len(source_rows), "valid_sources": sum(1 for s in source_rows if s["state"] == "valid"),
              "invalid_sources": sum(1 for s in source_rows if s["state"] != "valid"),
              "installed": len(installed_rows), "valid_installed": ok_installed,
              "invalid_installed": len(installed_rows) - ok_installed, "issues": len(issues)}
    scope = {"kind": "extension" if ext_id is not None else "all", "target": ext_id}
    summary = {"schema": VERIFY_SCHEMA, "scope": scope, "sources": source_rows, "installed": installed_rows, "counts": counts, "issues": issues}
    state_digest = digest({"scope": scope, "sources": source_rows, "installed": installed_rows})
    state = "current"
    if issues:
        state = "invalid"
    elif exp is not None and exp != state_digest:
        state = "stale"
        issues.append(_issue("expect_digest_mismatch", "stale", "--expect-digest 与当前 state_digest 不符", target="verify"))
    elif exp is not None and exp == state_digest:
        state = "current"
    body = {"schema": VERIFY_SCHEMA, "scope": scope, "state": state, "verified": state == "current",
            "counts": counts, "sources": source_rows, "installed": installed_rows, "issues": issues,
            "state_digest": state_digest}
    body["result_digest"] = digest(body)
    if state == "invalid":
        raise AppError("NF-EXTU-003", message="verify 未通过：完整性/来源无效（%d issue）" % len(issues), result=body)
    if state == "stale":
        raise AppError("NF-EXTU-004", message="verify stale：--expect-digest 与当前 state_digest 不符", result=body)
    return body


# ---------------------------------------------------------------- 写操作（install / upgrade / rollback）
def _write_version_snapshot(root: Path, ext_id: str, version: str, candidate: dict, ls: LoadedSource) -> Path:
    """在全部校验通过后才调用：读取候选 payload 字节、重验 sha/bytes，写版本快照目录。"""
    target = _version_dir(root, ext_id, version)
    files = candidate["files"]
    for f in files:
        try:
            data = ls.read_payload(ext_id, version, f["path"])
        except SourceInvalid as exc:
            _err("NF-EXTU-003", "重验源 payload 失败: %s" % exc.message, path=f["path"])
        if len(data) != f["bytes"] or sha256_hex(data) != f["sha256"]:
            _err("NF-EXTU-003", "重验源 payload 不符（源在读取后被改/损坏）: %s" % f["path"], path=f["path"])
    # 目标版本已存在：只有完全相同才允许复用（由 installed 校验保证），不覆盖
    if target.exists():
        if target.is_symlink() or not target.is_dir():
            _err("NF-EXTU-003", "store 版本快照路径不是目录: %s" % target)
        existing = {}
        for dirpath, _dn, filenames in os.walk(target, followlinks=False):
            for fn in filenames:
                p = Path(dirpath) / fn
                existing[p.relative_to(target).as_posix()] = p
        exp = {f["path"]: f for f in files}
        if set(existing) != set(exp):
            _err("NF-EXTU-003", "store 已存在同版本快照但文件清单不同: %s" % target)
        for rel, f in exp.items():
            try:
                data = existing[rel].read_bytes()
            except OSError as exc:
                _err("NF-EXTU-003", "已有版本快照不可读: %s" % exc)
            if len(data) != f["bytes"] or sha256_hex(data) != f["sha256"]:
                _err("NF-EXTU-003", "已有版本快照内容与候选不符: %s" % rel)
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".nf-extu-stage-", dir=str(target.parent)))
    try:
        for f in files:
            try:
                data = ls.read_payload(ext_id, version, f["path"])
            except SourceInvalid as exc:
                _err("NF-EXTU-003", "重验源 payload 失败: %s" % exc.message, path=f["path"])
            if len(data) != f["bytes"] or sha256_hex(data) != f["sha256"]:
                _err("NF-EXTU-003", "重验源 payload 不符: %s" % f["path"], path=f["path"])
            dest = stage.joinpath(*f["path"].split("/"))
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        if target.exists():
            # 理论上前置检查已处理；不覆盖
            _err("NF-EXTU-003", "store 版本快照路径已存在: %s" % target)
        os.replace(str(stage), str(target))
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return target


def _apply_install(root: Path, ext_id: str, sel: dict, at: str, by: str, reason: str, *, check_plan: str | None, expect: str | None) -> dict:
    offer = sel["offer"]
    entry = offer["entry"]
    ls = offer["loaded"]
    c = offer["candidate"]
    md = _manifest_digest(ext_id, c["version"], c["manifest"], c["permissions"], c["files"])
    cd = _candidate_digest(ext_id, c["version"], c["manifest"], c["permissions"], c["files"], md)
    if expect is not None and expect != cd:
        _err("NF-EXTU-004", "--expect-digest 与候选 candidate_digest 不符（stale）；零写", path="$.expect_digest")
    # 写前最后重验源：重读 index 与 payload，digest 必须仍相同
    ls2, exc2 = _try_load_source(entry)
    if ls2 is None:
        _err("NF-EXTU-003", "写前重验源失败: %s" % (exc2.message if exc2 else "invalid"))
    cur = [x for x in ls2.candidates if x["id"] == ext_id and x["version"] == c["version"] and x["candidate_digest"] == cd]
    if len(cur) != 1:
        _err("NF-EXTU-003", "写前重验源：候选已变化/消失（stale）")
    ls = ls2
    offer = dict(offer, loaded=ls, candidate=cur[0])
    c = cur[0]

    rec_path = _record_path(root, ext_id)
    old = None
    if rec_path.exists():
        old = _read_installed(root, ext_id)
    if old is not None:
        if check_plan is not None:
            # 调用方已在外层校验，此处不重复
            pass
        existing = next((v for v in old["versions"] if v["version"] == c["version"]), None)
        if existing is not None and existing["candidate_digest"] != cd:
            _err("NF-EXTU-006", "store 已装同版本 %s 但摘要不同（不覆盖已装快照）：%s != %s" % (c["version"], existing["candidate_digest"], cd))
        if existing is None and old["active_version"] == c["version"]:
            _err("NF-EXTU-008", "扩展 %s 已处于版本 %s" % (ext_id, c["version"]))
    new_entry = _new_version_entry(ext_id, c, entry["id"], at, by, reason)
    # 先写版本快照（全部重验成功后才落盘）
    _write_version_snapshot(root, ext_id, c["version"], c, ls)
    if old is None:
        versions = [new_entry]
        history = []
        rec = {"schema": INSTALLED_SCHEMA, "id": ext_id, "active_version": c["version"],
               "previous_version": None, "versions": versions, "history": history}
        hist = _append_history(rec, "install", None, c["version"], entry["id"], cd, at, by, reason)
        rec["history"].append(hist)
        _reseal_record(rec)
        _atomic_write_json(rec_path, rec)
        body = {"schema": UPGRADE_SCHEMA, "action": "install", "extension": ext_id, "previous_version": None,
                "active_version": c["version"], "source": _source_info(entry), "candidate_digest": cd,
                "version_digest": new_entry["digest"], "state_digest": rec["state_digest"],
                "history_digest": hist["history_digest"], "changed": True, "written": True,
                "at": at, "by": by, "reason": reason, "payload_dir": "%s/%s/%s" % (STORE_DIR, ext_id, c["version"])}
        body["result_digest"] = digest(body)
        return body
    versions = list(old["versions"])
    if not any(v["version"] == c["version"] for v in versions):
        versions.append(new_entry)
    versions = sorted(versions, key=lambda v: v["version"])
    rec = {"schema": INSTALLED_SCHEMA, "id": ext_id, "active_version": c["version"],
           "previous_version": old["active_version"], "versions": versions, "history": list(old["history"])}
    hist = _append_history(rec, "upgrade", old["active_version"], c["version"], entry["id"], cd, at, by, reason)
    rec["history"].append(hist)
    _reseal_record(rec)
    _atomic_write_json(rec_path, rec)
    body = {"schema": UPGRADE_SCHEMA, "action": "upgrade", "extension": ext_id,
            "previous_version": old["active_version"], "active_version": c["version"],
            "source": _source_info(entry), "candidate_digest": cd, "version_digest": new_entry["digest"],
            "state_digest": rec["state_digest"], "history_digest": hist["history_digest"],
            "changed": True, "written": True, "at": at, "by": by, "reason": reason,
            "payload_dir": "%s/%s/%s" % (STORE_DIR, ext_id, c["version"])}
    body["result_digest"] = digest(body)
    return body


def install(root: str | Path | None, ext_id: str, source: str | None = None, version: str | None = None,
            *, confirm: bool = False, by: str | None = None, reason: str | None = None, at: str | None = None,
            expect_digest: str | None = None) -> dict:
    actor, rs = _gate(confirm, by, reason)
    ats = _norm_at(at)
    exp = _norm_sha_opt(expect_digest, "--expect-digest")
    rt = _norm_root(root)
    try:
        _check_ext_id(ext_id)
    except ValueError as exc:
        _err("NF-EXTU-001", str(exc))
    if _record_path(rt, ext_id).exists():
        _err("NF-EXTU-006", "扩展 %s 已安装；升级请用 upgrade" % ext_id)
    _reg, loaded, _summary = _load_all_sources(rt)
    offers = []
    for entry, ls, exc in loaded:
        if ls is None:
            continue
        for c in ls.candidates:
            if c["id"] == ext_id:
                offers.append({"entry": entry, "loaded": ls, "candidate": c})
    if not offers:
        _err("NF-EXTU-002", "源中没有扩展 %s 的任何候选" % ext_id)
    sel = _select(offers, source, version, ext_id=ext_id)
    return _apply_install(rt, ext_id, sel, ats, actor, rs, check_plan=None, expect=exp)


def upgrade(root: str | Path | None, ext_id: str, source: str | None = None, version: str | None = None,
            *, confirm: bool = False, by: str | None = None, reason: str | None = None, at: str | None = None,
            plan_digest: str | None = None, expect_digest: str | None = None) -> dict:
    actor, rs = _gate(confirm, by, reason)
    ats = _norm_at(at)
    plan_pin = _norm_sha_opt(plan_digest, "--plan-digest")
    exp = _norm_sha_opt(expect_digest, "--expect-digest")
    rt = _norm_root(root)
    try:
        _check_ext_id(ext_id)
    except ValueError as exc:
        _err("NF-EXTU-001", str(exc))
    rec = _read_installed(rt, ext_id)
    _reg, loaded, _summary = _load_all_sources(rt)
    offers = _offers(loaded, ext_id, rec["active_version"])
    sel = _select(offers, source, version, ext_id=ext_id)
    diff = _build_diff(rt, rec, sel)
    if plan_pin is not None and plan_pin != diff["plan_digest"]:
        _err("NF-EXTU-004", "update plan 已过期（源或已装状态在 diff-update 后变化）；请重新 diff-update；零写", path="$.plan_digest")
    if exp is not None and exp != sel["offer"]["candidate"]["candidate_digest"]:
        _err("NF-EXTU-004", "--expect-digest 与候选 candidate_digest 不符（stale）；零写", path="$.expect_digest")
    return _apply_install(rt, ext_id, sel, ats, actor, rs, check_plan=plan_pin, expect=exp)


def rollback(root: str | Path | None, ext_id: str, *, confirm: bool = False, by: str | None = None,
             reason: str | None = None, at: str | None = None) -> dict:
    # 回退是恢复性写操作：不强制 --confirm；--by/--reason 缺省取 human:local / 固定原因，显式给时仍严格校验
    actor = _norm_human(by) if by is not None else "human:local"
    if reason is None:
        rs = "rollback to previous version"
    else:
        if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > MAX_REASON or any(ch in reason for ch in CTRL):
            _err("NF-EXTU-005", "--reason 显式给出时必须为非空、<=%d 且无控制字符；零写" % MAX_REASON, path="$.reason")
        rs = reason.strip()
    ats = _norm_at(at)
    rt = _norm_root(root)
    try:
        _check_ext_id(ext_id)
    except ValueError as exc:
        _err("NF-EXTU-001", str(exc))
    rec = _read_installed(rt, ext_id)
    prev = rec.get("previous_version")
    if prev is None:
        _err("NF-EXTU-007", "扩展 %s 没有可回退的上一已装版本（previous_version=null）；零写" % ext_id)
    target = next((v for v in rec["versions"] if v["version"] == prev), None)
    if target is None:
        _err("NF-EXTU-003", "previous_version %s 不在 versions 中" % prev)
    problems = _verify_version_tree(rt, ext_id, target)
    if problems:
        _err("NF-EXTU-003", "回退目标快照被篡改/缺失: %s" % "; ".join(p["code"] for p in problems[:6]))
    old_active = rec["active_version"]
    new_rec = {"schema": INSTALLED_SCHEMA, "id": ext_id, "active_version": prev,
               "previous_version": None, "versions": list(rec["versions"]), "history": list(rec["history"])}
    hist = _append_history(new_rec, "rollback", old_active, prev, None, target["candidate_digest"], ats, actor, rs)
    new_rec["history"].append(hist)
    _reseal_record(new_rec)
    _atomic_write_json(_record_path(rt, ext_id), new_rec)
    restored = {"version": target["version"], "digest": target["digest"], "manifest_digest": target["manifest_digest"],
                "candidate_digest": target["candidate_digest"], "manifest": target["manifest"],
                "permissions": target["permissions"], "files": target["files"]}
    body = {"schema": ROLLBACK_SCHEMA, "action": "rollback", "extension": ext_id,
            "from_version": old_active, "active_version": prev, "previous_version": None,
            "restored": restored, "state_digest": new_rec["state_digest"],
            "history_digest": hist["history_digest"], "changed": True, "written": True,
            "at": ats, "by": actor, "reason": rs}
    body["result_digest"] = digest(body)
    return body
