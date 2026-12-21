"""V7-52 导出校验清单（export checksum manifest）：nf-export-checksum/1 + detached digest + generate/verify/show。

对真实导出目录递归普通文件生成校验清单 checksums.nf-export-checksum.json（canonical JSON + LF）：
  files[{path,role?,sha256,bytes}] / exclude / counts{files,bytes} / manifest_digest / id(xcs_...)
detached 摘要文件 checksums.nf-export-checksum.digest 记录 manifest 文件名、manifest_digest、
manifest_sha256（manifest 原始字节 sha256）、bytes、algorithm=sha256。
verify 只读零写：重算 manifest_digest/id/canonical/counts，重读 detached 摘要，再逐项重读导出文件
比较 sha256/bytes，并扫描目录中未声明的额外普通文件；缺失 missing、篡改 mismatch、多余 unexpected、
manifest/detached 自校验问题全部列出（不短路）。receipt 模式独立读 V7-43 nf-build-receipt/1 的 outputs
（校验 receipt_digest/id 后）与真实导出文件比对；generate --from-receipt 仅在 outputs 与实际文件一致时
写出同结构清单（role 保留）。纯 Python；未接 Rust op / MCP / Studio / TUI。
摘要为本地 canonical sha256 链（非签名）；同时改写 manifest 与 detached 的拥有写权限者可重造自洽清单，
本工具没有外部信任锚/透明日志，不承诺识破这种全量重造。

可选增强（不影响旧无签行为/输出字节/verify_digest/list_digest）：
  * 若导出目录存在旁路签名 checksums.nf-export-checksum.json.sig（Ed25519，域 nf.export-checksum/1），
    verify/show/list 会用可信公钥（参数 trusted_public_keys 或环境变量 NF_INTEGRITY_TRUSTED_KEYS，
    os.pathsep 分隔的公钥 JSON 文件）验签；.sig 存在但不可信/缺 key/被改 → 明确 signature_check 问题并 invalid；
    没有 .sig 时完全不检查且输出保持不变（向后兼容）。签名用 `nf integrity sign --input <manifest> --key <seed>
    --domain nf.export-checksum/1` 或 xc.sign_manifest()。
  * generate 的 manifest+detached 双文件写入走 FileLock+FileTransaction（journal 位于导出目录外的兄弟隐藏目录
    .nf-export-checksum-txn/<hash>/，崩溃后下次 generate 自动恢复；不污染导出内容）。
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from .canonical import JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .file_lock import FileLock, LockError, LockTimeout
from .file_txn import FileTransaction, TxnError, recover_transactions
from .paths import schema_dir

NL = chr(10)
MANIFEST_SCHEMA = "nf-export-checksum/1"
DIGEST_SCHEMA = "nf-export-checksum-digest/1"
VERIFY_SCHEMA = "nf-export-checksum-verify/1"
GENERATE_SCHEMA = "nf-export-checksum-generate-result/1"
SHOW_SCHEMA = "nf-export-checksum-show/1"
LIST_SCHEMA = "nf-export-checksum-list/1"

MANIFEST_FILE = "nf-export-checksum.schema.json"
DIGEST_FILE = "nf-export-checksum-digest.schema.json"
VERIFY_FILE = "nf-export-checksum-verify.schema.json"
GENERATE_FILE = "nf-export-checksum-generate-result.schema.json"
SHOW_FILE = "nf-export-checksum-show.schema.json"
LIST_FILE = "nf-export-checksum-list.schema.json"
SCHEMA_FILES = (MANIFEST_FILE, DIGEST_FILE, VERIFY_FILE, GENERATE_FILE, SHOW_FILE, LIST_FILE)
SCHEMA_DIR_NAME = "export_checksum"

MANIFEST_NAME = "checksums.nf-export-checksum.json"
DIGEST_NAME = "checksums.nf-export-checksum.digest"
CHECKSUM_ARTIFACTS = (MANIFEST_NAME, DIGEST_NAME)
MANIFEST_SIG_NAME = MANIFEST_NAME + ".sig"
SIGNATURE_DOMAIN = "nf.export-checksum/1"
TRUSTED_KEYS_ENV = "NF_INTEGRITY_TRUSTED_KEYS"
TXN_DIR_NAME = ".nf-export-checksum-txn"
_txn_failpoint = None  # 仅测试/故障注入使用：callable(stage)；生产保持 None
TOOL = "nf export-checksum"
DEFAULT_ACTOR = "nf-export-checksum"
RECEIPT_SCHEMA = "nf-build-receipt/1"
MAX_MANIFEST_BYTES = 8 * 1024 * 1024
MAX_RECEIPT_BYTES = 8 * 1024 * 1024
MAX_FILE_BYTES = 1024 * 1024 * 1024

AT_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$"
)
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
ID_RE = re.compile(r"^xcs_[0-9a-f]{16}$")
PLACEHOLDERS = {
    "ai", "agent", "bot", "system", "assistant", "anonymous", "nobody", "none", "-", "n/a",
    "auto", "model", "llm", "todo", "tbd", "unknown", "placeholder",
}


def _err(code: str, message: str, *, path: str | None = None):
    raise AppError(code, message=message, path=path)


def _issue(code: str, message: str, path: str | None = None) -> dict:
    item: dict[str, Any] = {"code": code, "message": message}
    if path is not None:
        item["path"] = path
    return item


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _is_at(value: Any) -> bool:
    if not isinstance(value, str) or not AT_RE.fullmatch(value):
        return False
    try:
        dt = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        return dt.tzinfo is not None
    except ValueError:
        return False


def _norm_at(at: Any) -> str:
    if at is None:
        return _now_iso()
    if not _is_at(at):
        _err("NF-XCS-001", f"--at 必须是带时区的 ISO8601 时间（如 2026-12-19T12:30:00Z）：{at!r}")
    return str(at)


def _actor(by: Any) -> str:
    if by is None:
        return DEFAULT_ACTOR
    if not isinstance(by, str):
        _err("NF-XCS-001", f"--by 非法（须 1..80 字符的非占位名）：{by!r}")
    name = by.strip()
    if not name or name != by or len(name) > 80 or "\x00" in name or name.lower() in PLACEHOLDERS:
        _err("NF-XCS-001", f"--by 非法（须 1..80 字符且不能是占位名）：{by!r}")
    return name


def _schema_path(file_name: str) -> Path:
    return schema_dir() / SCHEMA_DIR_NAME / file_name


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


def _safe_rel(value: Any) -> bool:
    if not isinstance(value, str) or not value or len(value) > 400:
        return False
    if "\x00" in value or "\\" in value:
        return False
    if value.startswith("/") or re.match(r"^[A-Za-z]:", value):
        return False
    parts = value.split("/")
    return not any(p in ("", ".", "..") for p in parts)


def _join_under(root: Path, rel: Any) -> Path | None:
    if not _safe_rel(rel):
        return None
    target = root / rel
    try:
        target.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return None
    return target


def _is_regular_file(path: Path) -> bool:
    try:
        return path.is_file() and not path.is_symlink()
    except OSError:
        return False


def _resolve_dir(directory: Any) -> Path:
    if not isinstance(directory, (str, Path)) or str(directory) == "":
        _err("NF-XCS-001", "缺少导出目录（generate/verify/show 需要 DIR 或 --dir DIR）")
    p = Path(directory).expanduser()
    try:
        p = p.resolve()
    except OSError:
        pass
    if not p.is_dir():
        _err("NF-XCS-002", f"导出目录不存在或不是目录：{p}", path=p.as_posix())
    return p


def _scan_regular_files(rootp: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for cur, dirs, names in os.walk(rootp, followlinks=False):
        curp = Path(cur)
        dirs[:] = sorted(d for d in dirs if not (curp / d).is_symlink() and d != TXN_DIR_NAME)
        for n in sorted(names):
            p = curp / n
            if p.is_symlink() or not p.is_file():
                continue
            out[p.relative_to(rootp).as_posix()] = p
    return out


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".nf-tmp-" + str(os.getpid()))
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


# --------------------------------------------------------------------------- 签名（可选旁路 .sig）与事务辅助
def _trusted_key_sources(trusted_public_keys: Any) -> list[Any]:
    if trusted_public_keys is not None:
        if isinstance(trusted_public_keys, (str, Path)):
            return [trusted_public_keys]
        return list(trusted_public_keys)
    raw = os.environ.get(TRUSTED_KEYS_ENV, "")
    return [part for part in raw.split(os.pathsep) if part]


def _signature_check(dirp: Path, raw: bytes, trusted_public_keys: Any) -> dict | None:
    """可选旁路签名校验：目录无 .sig → 返回 None（调用方不添加字段，旧输出完全不变）。"""
    spath = dirp / MANIFEST_SIG_NAME
    if not (spath.exists() or spath.is_symlink()):
        return None
    from . import ed25519_sign as _es

    rel = "/" + MANIFEST_SIG_NAME
    issues: list[dict] = []

    def _fail(code: str, message: str) -> dict:
        issues.append(_issue(code, message, rel))
        return {"present": True, "valid": False, "status": "invalid", "path": rel, "issues": issues}

    if not _is_regular_file(spath):
        return _fail("sig_not_regular", "旁路签名文件存在但不是普通文件（拒绝跟符号链接/目录）: " + MANIFEST_SIG_NAME)
    try:
        sraw = spath.read_bytes()
    except OSError as exc:
        return _fail("sig_unreadable", f"旁路签名文件不可读：{exc}")
    try:
        env = loads_strict(sraw)
    except JsonParseError as exc:
        return _fail("sig_malformed", f"旁路签名信封不是合法 JSON：{exc}")
    if not isinstance(env, dict):
        return _fail("sig_malformed", "旁路签名信封必须是 JSON 对象")
    key_id = env.get("key_id") if isinstance(env.get("key_id"), str) else None
    domain = env.get("domain") if isinstance(env.get("domain"), str) else None
    sources = _trusted_key_sources(trusted_public_keys)
    if not sources:
        out = _fail("sig_trust_missing", "存在旁路签名 .sig 但未配置可信公钥（用 trusted_public_keys 或环境变量 " + TRUSTED_KEYS_ENV + " 提供公钥 JSON 文件）")
    else:
        keys: dict[str, bytes] = {}
        trust_errors: list[str] = []
        for source in sources:
            try:
                pub = _es.load_public_key(source)
            except Exception as exc:
                trust_errors.append(str(exc))
                continue
            keys[sha256_hex(pub)] = pub
        if not keys:
            out = _fail("sig_trust_invalid", "可信公钥全部加载失败：" + "; ".join(trust_errors[:3]))
        elif trust_errors:
            out = _fail("sig_trust_invalid", "存在无法加载的可信公钥：" + "; ".join(trust_errors[:3]))
        elif key_id not in keys:
            out = _fail("sig_untrusted_key", "签名 key_id=" + str(key_id) + " 不在可信公钥集合中（错 key / 未信任）")
        elif domain != SIGNATURE_DOMAIN:
            out = _fail("sig_domain_mismatch", "旁路签名 domain 必须为 " + SIGNATURE_DOMAIN + "（域分离拒绝）")
        elif env.get("payload_sha256") != sha256_hex(raw):
            out = _fail("sig_payload_mismatch", "旁路签名 payload_sha256 与清单原始字节不一致（清单被改）")
        elif not _es.verify_bytes(env, raw, keys[key_id], expected_domain=SIGNATURE_DOMAIN):
            out = _fail("sig_invalid", "旁路签名 Ed25519 验签失败（签名被改/错 key/内容不符）")
        else:
            out = {"present": True, "valid": True, "status": "valid", "path": rel, "issues": []}
    if key_id:
        out["key_id"] = key_id
    if domain:
        out["domain"] = domain
    return out


def sign_manifest(directory: Any, private_key: Any, *, out_path: Any = None) -> dict:
    """为导出目录的校验清单生成旁路 Ed25519 签名（默认 <dir>/checksums.nf-export-checksum.json.sig）。"""
    dirp = _resolve_dir(directory)
    mpath = dirp / MANIFEST_NAME
    if not _is_regular_file(mpath):
        _err("NF-XCS-002", f"导出目录缺少校验清单 {MANIFEST_NAME}（请先 generate）", path=mpath.as_posix())
    from . import ed25519_sign as _es
    target = Path(out_path) if out_path is not None else (dirp / MANIFEST_SIG_NAME)
    env = _es.sign_file(mpath, private_key, domain=SIGNATURE_DOMAIN, out_path=target)
    return {
        "schema": "nf-export-checksum-signature/1",
        "signature_path": target.as_posix(),
        "manifest_path": mpath.as_posix(),
        "domain": env["domain"],
        "key_id": env["key_id"],
        "payload_sha256": env["payload_sha256"],
        "algorithm": "Ed25519",
    }


def _txn_journal_root(dirp: Path) -> Path:
    key = sha256_hex(dirp.as_posix().encode("utf-8"))[:24]
    return dirp.parent / TXN_DIR_NAME / key


def _txn_relative_targets(dirp: Path) -> tuple[Path, str, str]:
    if dirp.parent == dirp:
        return dirp, MANIFEST_NAME, DIGEST_NAME
    prefix = dirp.name + "/"
    return dirp.parent, prefix + MANIFEST_NAME, prefix + DIGEST_NAME


def recover_generate(directory: Any) -> list[dict]:
    """恢复导出目录遗留的 generate 事务 journal（只动 .nf-export-checksum-txn，不改导出清单除非续做提交）。"""
    dirp = _resolve_dir(directory)
    try:
        return recover_transactions(_txn_journal_root(dirp))
    except (TxnError, LockError) as exc:
        _err("NF-XCS-001", f"generate 事务恢复失败：{exc}")


# --------------------------------------------------------------------------- ids / digests
def _manifest_id(doc: dict) -> str:
    core = {k: doc.get(k) for k in ("schema", "created_at", "by", "tool", "files", "exclude", "counts")}
    return "xcs_" + digest(core)[:16]


def _manifest_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "manifest_digest"})


def _result_digest(doc: dict, field: str) -> str:
    return digest({k: v for k, v in doc.items() if k != field})


def _norm_entry(entry: Any, *, require_role: bool = False) -> dict | None:
    if not isinstance(entry, dict):
        return None
    path = entry.get("path")
    sha = entry.get("sha256")
    nb = entry.get("bytes")
    if not _safe_rel(path) or not isinstance(sha, str) or not SHA_RE.fullmatch(sha):
        return None
    if isinstance(nb, bool) or not isinstance(nb, int) or nb < 0:
        return None
    out: dict[str, Any] = {"path": path, "sha256": sha, "bytes": nb}
    role = entry.get("role")
    if role is not None:
        if not isinstance(role, str) or not role or len(role) > 40:
            return None
        out["role"] = role
    elif require_role:
        return None
    return out


# --------------------------------------------------------------------------- receipt interop
def _receipt_path(ref: Any) -> Path:
    if not isinstance(ref, (str, Path)) or str(ref) == "":
        _err("NF-XCS-001", "--from-receipt/--receipt 需要 receipt 文件路径")
    p = Path(ref).expanduser()
    try:
        p = p.resolve()
    except OSError:
        pass
    if not _is_regular_file(p):
        _err("NF-XCS-002", f"V7-43 receipt 文件不存在或不是普通文件：{p}", path=p.as_posix())
    return p


def _read_receipt(ref: Any) -> tuple[dict, Path]:
    recp = _receipt_path(ref)
    try:
        raw = recp.read_bytes()
    except OSError as exc:
        _err("NF-XCS-002", f"receipt 不可读：{recp}（{exc}）", path=recp.as_posix())
    if len(raw) > MAX_RECEIPT_BYTES:
        _err("NF-XCS-002", "receipt 超过 8MB 上限", path=recp.as_posix())
    try:
        rec = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-XCS-002", f"receipt 不是合法 JSON：{exc}", path=recp.as_posix())
    if not isinstance(rec, dict) or rec.get("schema") != RECEIPT_SCHEMA:
        _err("NF-XCS-002", f"receipt 不是 {RECEIPT_SCHEMA}（V7-43 生产证明）", path=recp.as_posix())
    rd = rec.get("receipt_digest")
    if not isinstance(rd, str) or rd != digest({k: v for k, v in rec.items() if k != "receipt_digest"}):
        _err("NF-XCS-003", "receipt_digest 不复算（receipt 被改动或损坏），拒绝据其生成/核验校验清单", path=recp.as_posix())
    base = {k: v for k, v in rec.items() if k not in ("id", "human", "receipt_digest")}
    if rec.get("id") != "brc_" + digest(base)[:16]:
        _err("NF-XCS-003", "receipt id 不复算（receipt 被改动或损坏）", path=recp.as_posix())
    outs = rec.get("outputs")
    if not isinstance(outs, list):
        _err("NF-XCS-002", "receipt 缺少 outputs 列表", path=recp.as_posix())
    seen: set[str] = set()
    for i, e in enumerate(outs):
        ne = _norm_entry(e)
        if ne is None:
            _err("NF-XCS-002", f"receipt.outputs[{i}] 非法（需要 path/sha256/bytes，role 可选）", path=f"/outputs/{i}")
        if ne["path"] in seen:
            _err("NF-XCS-002", f"receipt.outputs 存在重复 path：{ne['path']}", path=f"/outputs/{i}")
        seen.add(ne["path"])
    return rec, recp


# --------------------------------------------------------------------------- manifest self-check
def _detached_check(dirp: Path, raw: bytes, doc: dict) -> dict:
    dpath = dirp / DIGEST_NAME
    if not _is_regular_file(dpath):
        return {"present": False, "valid": False, "doc": None,
                "issues": [_issue("detached_missing", "缺少 detached 摘要文件 " + DIGEST_NAME, "/" + DIGEST_NAME)]}
    try:
        draw = dpath.read_bytes()
    except OSError as exc:
        return {"present": True, "valid": False, "doc": None,
                "issues": [_issue("detached_unreadable", f"detached 摘要文件不可读：{exc}", "/" + DIGEST_NAME)]}
    try:
        dd = loads_strict(draw)
    except JsonParseError as exc:
        return {"present": True, "valid": False, "doc": None,
                "issues": [_issue("detached_invalid_json", f"detached 摘要不是合法 JSON：{exc}", "/" + DIGEST_NAME)]}
    if not isinstance(dd, dict):
        return {"present": True, "valid": False, "doc": None,
                "issues": [_issue("detached_schema_invalid", "detached 摘要不是 JSON 对象", "/" + DIGEST_NAME)]}
    errs = _schema_errors(dd, DIGEST_FILE)
    if errs:
        return {"present": True, "valid": False, "doc": dd,
                "issues": [_issue("detached_schema_invalid", "detached 摘要不符合 nf-export-checksum-digest/1：" + errs[0]["message"], errs[0]["path"])]}
    issues: list[dict] = []
    if draw != canonical_bytes(dd) + bytes([10]):
        issues.append(_issue("detached_not_canonical", "detached 摘要不是 canonical JSON + LF（字节被改动过）", "/" + DIGEST_NAME))
    if dd["manifest"] != MANIFEST_NAME:
        issues.append(_issue("detached_manifest_name_mismatch", "detached.manifest 与清单文件名不一致", "/manifest"))
    if isinstance(doc.get("manifest_digest"), str) and dd["manifest_digest"] != doc["manifest_digest"]:
        issues.append(_issue("detached_manifest_digest_mismatch", "detached.manifest_digest 与清单内 manifest_digest 不一致（清单被重签或摘要被改）", "/manifest_digest"))
    if dd["manifest_sha256"] != sha256_hex(raw):
        issues.append(_issue("detached_manifest_sha256_mismatch", "detached.manifest_sha256 与清单文件原始字节 sha256 不一致（清单文件被改动）", "/manifest_sha256"))
    if dd["bytes"] != len(raw):
        issues.append(_issue("detached_bytes_mismatch", "detached.bytes 与清单文件实际字节数不一致", "/bytes"))
    return {"present": True, "valid": not issues, "doc": dd, "issues": issues}


def _assess_manifest(dirp: Path) -> dict:
    mpath = dirp / MANIFEST_NAME
    if not _is_regular_file(mpath):
        _err("NF-XCS-002", f"导出目录缺少校验清单 {MANIFEST_NAME}（请先 generate，或用 verify --receipt）", path=mpath.as_posix())
    try:
        raw = mpath.read_bytes()
    except OSError as exc:
        _err("NF-XCS-002", f"校验清单不可读：{exc}", path=mpath.as_posix())
    if len(raw) > MAX_MANIFEST_BYTES:
        _err("NF-XCS-002", "校验清单超过 8MB 上限", path=mpath.as_posix())
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-XCS-002", f"校验清单不是合法 JSON：{exc}", path=mpath.as_posix())
    if not isinstance(doc, dict):
        return {"doc": doc, "raw": raw, "schema_ok": False, "detached": {"present": False, "valid": False, "doc": None, "issues": []},
                "manifest_issues": [_issue("manifest_not_object", "校验清单不是 JSON 对象", "/")],
                "issues": [_issue("manifest_not_object", "校验清单不是 JSON 对象", "/")]}
    schema_errs = _schema_errors(doc, MANIFEST_FILE)
    issues: list[dict] = []
    if schema_errs:
        issues.append(_issue("manifest_schema_invalid", "校验清单不符合 nf-export-checksum/1：" + schema_errs[0]["message"], schema_errs[0]["path"]))
        if isinstance(doc.get("manifest_digest"), str):
            try:
                if doc["manifest_digest"] != _manifest_digest(doc):
                    issues.append(_issue("manifest_digest_mismatch", "manifest_digest 与清单内容复算不一致（清单被篡改）", "/manifest_digest"))
            except Exception:
                pass
        detached = _detached_check(dirp, raw, doc)
        manifest_issues = list(issues)
        issues.extend(detached["issues"])
        return {"doc": doc, "raw": raw, "schema_ok": False, "detached": detached, "manifest_issues": manifest_issues, "issues": issues}
    detached = _detached_check(dirp, raw, doc)
    if raw != canonical_bytes(doc) + bytes([10]):
        issues.append(_issue("manifest_not_canonical", "校验清单文件不是 canonical JSON + LF（字节被改动过）", "/"))
    if doc["manifest_digest"] != _manifest_digest(doc):
        issues.append(_issue("manifest_digest_mismatch", "manifest_digest 与清单内容复算不一致（清单字段被篡改）", "/manifest_digest"))
    if doc["id"] != _manifest_id(doc):
        issues.append(_issue("manifest_id_mismatch", "清单 id 与内容复算不一致（清单字段被篡改）", "/id"))
    files = doc["files"]
    paths = [e["path"] for e in files]
    if len(paths) != len(set(paths)):
        issues.append(_issue("file_duplicate", "清单 files 存在重复 path", "/files"))
    if paths != sorted(paths):
        issues.append(_issue("files_unsorted", "清单 files 未按 path 升序排列", "/files"))
    if doc["counts"]["files"] != len(files):
        issues.append(_issue("counts_files_mismatch", "counts.files 与 files 数量不一致", "/counts/files"))
    total = sum(e["bytes"] for e in files)
    if doc["counts"]["bytes"] != total:
        issues.append(_issue("counts_bytes_mismatch", "counts.bytes 与 files 的 bytes 合计不一致", "/counts/bytes"))
    if set(doc["exclude"]) != set(CHECKSUM_ARTIFACTS) or len(doc["exclude"]) != len(CHECKSUM_ARTIFACTS):
        issues.append(_issue("exclude_mismatch", "exclude 必须恰好是清单自身与 detached 摘要两个文件名", "/exclude"))
    manifest_issues = list(issues)
    issues.extend(detached["issues"])
    return {"doc": doc, "raw": raw, "schema_ok": True, "detached": detached, "manifest_issues": manifest_issues, "issues": issues}

# --------------------------------------------------------------------------- generate
def generate(directory: Any, *, from_receipt: Any = None, at: Any = None, by: Any = None) -> dict:
    dirp = _resolve_dir(directory)
    at_s = _norm_at(at)
    by_s = _actor(by)
    receipt_path: str | None = None
    if from_receipt is not None:
        rec, recp = _read_receipt(from_receipt)
        receipt_path = recp.as_posix()
        entries: list[dict] = []
        for i, o in enumerate(rec["outputs"]):
            ne = _norm_entry(o)
            if ne is None:
                _err("NF-XCS-002", f"receipt.outputs[{i}] 非法", path=f"/outputs/{i}")
            p = _join_under(dirp, ne["path"])
            if p is None or not _is_regular_file(p):
                _err("NF-XCS-002", f"receipt 声明的导出文件不存在或不是普通文件：{ne['path']}", path=ne["path"])
            try:
                raw = p.read_bytes()
            except OSError as exc:
                _err("NF-XCS-002", f"导出文件不可读：{ne['path']}（{exc}）", path=ne["path"])
            actual_sha = sha256_hex(raw)
            if actual_sha != ne["sha256"] or len(raw) != ne["bytes"]:
                _err("NF-XCS-003", f"receipt 声明与实际导出文件不一致：{ne['path']} 声明 sha256={ne['sha256']} bytes={ne['bytes']}，实际 sha256={actual_sha} bytes={len(raw)}；拒绝生成不符的校验清单", path=ne["path"])
            entries.append(ne)
        entries.sort(key=lambda e: e["path"])
    else:
        scanned = _scan_regular_files(dirp)
        entries = []
        for rel in sorted(scanned):
            if rel in CHECKSUM_ARTIFACTS or rel == MANIFEST_SIG_NAME:
                continue
            p = scanned[rel]
            try:
                raw = p.read_bytes()
            except OSError as exc:
                _err("NF-XCS-002", f"导出文件不可读：{rel}（{exc}）", path=rel)
            if len(raw) > MAX_FILE_BYTES:
                _err("NF-XCS-001", f"导出文件超过 1GB 上限：{rel}", path=rel)
            entries.append({"path": rel, "sha256": sha256_hex(raw), "bytes": len(raw)})
    if not entries:
        _err("NF-XCS-001", "导出目录中没有可校验的普通文件（拒绝生成空清单）")
    doc: dict[str, Any] = {
        "schema": MANIFEST_SCHEMA,
        "created_at": at_s,
        "by": by_s,
        "tool": TOOL,
        "files": entries,
        "exclude": list(CHECKSUM_ARTIFACTS),
        "counts": {"files": len(entries), "bytes": sum(e["bytes"] for e in entries)},
    }
    doc["id"] = _manifest_id(doc)
    doc["manifest_digest"] = _manifest_digest(doc)
    errs = _schema_errors(doc, MANIFEST_FILE)
    if errs:
        _err("NF-XCS-001", f"生成的校验清单不符合 {MANIFEST_SCHEMA}：{errs[0]['path']} {errs[0]['message']}")
    mraw = canonical_bytes(doc) + bytes([10])
    dd = {
        "schema": DIGEST_SCHEMA,
        "manifest": MANIFEST_NAME,
        "manifest_digest": doc["manifest_digest"],
        "manifest_sha256": sha256_hex(mraw),
        "bytes": len(mraw),
        "algorithm": "sha256",
    }
    derrs = _schema_errors(dd, DIGEST_FILE)
    if derrs:
        _err("NF-XCS-001", f"生成的 detached 摘要不符合 {DIGEST_SCHEMA}：{derrs[0]['message']}")
    draw = canonical_bytes(dd) + bytes([10])
    mpath = dirp / MANIFEST_NAME
    dpath = dirp / DIGEST_NAME
    journal_root = _txn_journal_root(dirp)
    lock = FileLock(journal_root / "generate.lock", timeout=30.0, lease=60.0)
    try:
        lock.acquire()
    except (LockTimeout, LockError) as exc:
        _err("NF-XCS-001", f"generate 跨进程锁获取失败：{exc}")
    try:
        try:
            recover_transactions(journal_root, lock_timeout=30.0, lease=60.0)
        except (TxnError, LockError) as exc:
            _err("NF-XCS-001", f"generate 事务恢复失败：{exc}")
        old_m = mpath.read_bytes() if _is_regular_file(mpath) else None
        old_d = dpath.read_bytes() if _is_regular_file(dpath) else None
        unchanged = old_m == mraw and old_d == draw
        if unchanged:
            action = "unchanged"
        else:
            action = "created" if old_m is None and old_d is None else "updated"
            txn_base, rel_m, rel_d = _txn_relative_targets(dirp)
            try:
                tx = FileTransaction(txn_base, journal_root=journal_root, lock_timeout=30.0, lease=60.0)
                tx.stage(rel_m, mraw)
                tx.stage(rel_d, draw)
                tx.commit(failpoint=_txn_failpoint)
            except (TxnError, LockError, LockTimeout) as exc:
                _err("NF-XCS-001", f"generate 事务提交失败：{exc}")
    finally:
        lock.release()
    res: dict[str, Any] = {
        "schema": GENERATE_SCHEMA,
        "action": action,
        "changed": not unchanged,
        "dir": dirp.as_posix(),
        "manifest_path": mpath.as_posix(),
        "digest_path": dpath.as_posix(),
        "id": doc["id"],
        "created_at": doc["created_at"],
        "by": doc["by"],
        "tool": doc["tool"],
        "manifest_digest": doc["manifest_digest"],
        "manifest_sha256": dd["manifest_sha256"],
        "manifest_bytes": len(mraw),
        "counts": dict(doc["counts"]),
        "files": [dict(e) for e in entries],
        "digest": dict(dd),
    }
    if receipt_path is not None:
        res["receipt_path"] = receipt_path
    res["result_digest"] = _result_digest(res, "result_digest")
    errs = _schema_errors(res, GENERATE_FILE)
    if errs:
        _err("NF-XCS-001", f"generate 结果不符合 {GENERATE_SCHEMA}：{errs[0]['path']} {errs[0]['message']}")
    return res


# --------------------------------------------------------------------------- verify
def _check_entries(dirp: Path, entries: list[dict]) -> tuple[list[dict], dict]:
    items: list[dict] = []
    ok = missing = mismatch = 0
    for e in entries:
        rel = e["path"]
        base: dict[str, Any] = {
            "path": rel,
            "expected_sha256": e["sha256"],
            "expected_bytes": e["bytes"],
        }
        if "role" in e:
            base["role"] = e["role"]
        p = _join_under(dirp, rel)
        raw: bytes | None = None
        if p is not None and _is_regular_file(p):
            try:
                raw = p.read_bytes()
            except OSError:
                raw = None
        if raw is None:
            base.update({"state": "missing", "sha256_ok": False, "bytes_ok": False,
                         "issues": [_issue("missing", "校验清单声明的导出文件缺失或不是普通文件：" + rel, rel)]})
            items.append(base)
            missing += 1
            continue
        actual_sha = sha256_hex(raw)
        actual_bytes = len(raw)
        sha_ok = actual_sha == e["sha256"]
        bytes_ok = actual_bytes == e["bytes"]
        base.update({"actual_sha256": actual_sha, "actual_bytes": actual_bytes, "sha256_ok": sha_ok, "bytes_ok": bytes_ok})
        if sha_ok and bytes_ok:
            base.update({"state": "ok", "issues": []})
            ok += 1
        else:
            iss: list[dict] = []
            if not sha_ok:
                iss.append(_issue("sha256_mismatch", f"{rel} sha256 不一致：期望 {e['sha256']}，实际 {actual_sha}", rel))
            if not bytes_ok:
                iss.append(_issue("bytes_mismatch", f"{rel} bytes 不一致：期望 {e['bytes']}，实际 {actual_bytes}", rel))
            base.update({"state": "mismatch", "issues": iss})
            mismatch += 1
        items.append(base)
    return items, {"files": len(entries), "ok": ok, "missing": missing, "mismatch": mismatch}


def _unexpected_scan(dirp: Path, expected_paths: set[str]) -> tuple[list[dict], list[dict]]:
    unexpected: list[dict] = []
    issues: list[dict] = []
    scanned = _scan_regular_files(dirp)
    extras = sorted(rel for rel in scanned if rel not in CHECKSUM_ARTIFACTS and rel != MANIFEST_SIG_NAME and rel not in expected_paths)
    for rel in extras:
        try:
            raw = scanned[rel].read_bytes()
        except OSError:
            continue
        unexpected.append({"path": rel, "sha256": sha256_hex(raw), "bytes": len(raw)})
        issues.append(_issue("unexpected_file", f"导出目录中存在校验清单未声明的额外文件：{rel}", rel))
    return unexpected, issues


def verify(directory: Any, *, receipt: Any = None, trusted_public_keys: Any = None) -> dict:
    dirp = _resolve_dir(directory)
    if receipt is not None:
        rec, recp = _read_receipt(receipt)
        entries = [_norm_entry(o) for o in rec["outputs"]]
        entries = [e for e in entries if e is not None]
        entries.sort(key=lambda e: e["path"])
        items, cbase = _check_entries(dirp, entries)
        unexpected, top_issues = _unexpected_scan(dirp, {e["path"] for e in entries})
        counts = dict(cbase)
        counts["unexpected"] = len(unexpected)
        counts["issues"] = len(top_issues) + sum(len(it["issues"]) for it in items)
        out: dict[str, Any] = {
            "schema": VERIFY_SCHEMA,
            "mode": "receipt",
            "dir": dirp.as_posix(),
            "receipt_path": recp.as_posix(),
            "state": "valid" if counts["issues"] == 0 else "invalid",
            "valid": counts["issues"] == 0,
            "counts": counts,
            "items": items,
            "unexpected": unexpected,
            "issues": top_issues,
        }
    else:
        assessment = _assess_manifest(dirp)
        doc = assessment["doc"]
        det = assessment["detached"]
        m_issues = list(assessment["issues"])
        m_only = list(assessment.get("manifest_issues", m_issues))
        mpath = dirp / MANIFEST_NAME
        manifest_check: dict[str, Any] = {
            "present": True,
            "valid": not m_only,
            "detached_present": bool(det["present"]),
            "detached_valid": bool(det["valid"]),
            "issues": m_issues,
        }
        if assessment["schema_ok"]:
            entries = [dict(e) for e in doc["files"]]
            items, cbase = _check_entries(dirp, entries)
            unexpected, uissues = _unexpected_scan(dirp, {e["path"] for e in entries})
            top_issues = list(m_issues) + list(uissues)
        else:
            items = []
            unexpected = []
            cbase = {"files": 0, "ok": 0, "missing": 0, "mismatch": 0}
            top_issues = list(m_issues)
        raw_manifest = assessment.get("raw")
        if not isinstance(raw_manifest, bytes):
            try:
                raw_manifest = mpath.read_bytes()
            except OSError:
                raw_manifest = b""
        sig_check = _signature_check(dirp, raw_manifest, trusted_public_keys)
        if sig_check is not None:
            top_issues = list(top_issues) + list(sig_check["issues"])
        counts = dict(cbase)
        counts["unexpected"] = len(unexpected)
        counts["issues"] = len(top_issues) + sum(len(it["issues"]) for it in items)
        out = {
            "schema": VERIFY_SCHEMA,
            "mode": "manifest",
            "dir": dirp.as_posix(),
            "manifest_path": mpath.as_posix(),
            "state": "valid" if counts["issues"] == 0 and counts["files"] > 0 else "invalid",
            "valid": counts["issues"] == 0 and counts["files"] > 0,
            "counts": counts,
            "manifest_check": manifest_check,
            "items": items,
            "unexpected": unexpected,
            "issues": top_issues,
        }
        if sig_check is not None:
            out["signature_check"] = sig_check
    out["human"] = _render_verify_body(out)
    out["verify_digest"] = _result_digest(out, "verify_digest")
    errs = _schema_errors(out, VERIFY_FILE)
    if errs:
        _err("NF-XCS-001", f"verify 结果不符合 {VERIFY_SCHEMA}：{errs[0]['path']} {errs[0]['message']}")
    return out


# --------------------------------------------------------------------------- show
def show(directory: Any, *, trusted_public_keys: Any = None) -> dict:
    dirp = _resolve_dir(directory)
    a = _assess_manifest(dirp)
    doc = a["doc"]
    det = a["detached"]
    issues = list(a["issues"])
    raw_manifest = a.get("raw")
    if not isinstance(raw_manifest, bytes):
        try:
            raw_manifest = (dirp / MANIFEST_NAME).read_bytes()
        except OSError:
            raw_manifest = b""
    sig_check = _signature_check(dirp, raw_manifest, trusted_public_keys)
    if sig_check is not None:
        issues = issues + list(sig_check["issues"])
    valid = not issues and a["schema_ok"]
    mpath = dirp / MANIFEST_NAME
    out: dict[str, Any] = {
        "schema": SHOW_SCHEMA,
        "dir": dirp.as_posix(),
        "manifest_path": mpath.as_posix(),
        "state": "valid" if valid else "invalid",
        "valid": bool(valid),
        "issues": issues,
    }
    if sig_check is not None:
        out["signature_check"] = sig_check
    if isinstance(doc, dict):
        for k in ("id", "created_at", "by", "tool", "manifest_digest"):
            if isinstance(doc.get(k), str):
                out[k] = doc[k]
        if isinstance(doc.get("counts"), dict) and isinstance(doc["counts"].get("files"), int) and isinstance(doc["counts"].get("bytes"), int):
            out["counts"] = {"files": doc["counts"]["files"], "bytes": doc["counts"]["bytes"]}
        if isinstance(doc.get("files"), list):
            rows = [e for e in doc["files"] if _norm_entry(e) is not None]
            if len(rows) == len(doc["files"]):
                out["files"] = [dict(e) for e in rows]
    dd = det.get("doc") if isinstance(det, dict) else None
    detached: dict[str, Any] = {"present": bool(det["present"]), "valid": bool(det["valid"]),
                                "issues": list(det["issues"])}
    if isinstance(dd, dict):
        for k in ("manifest", "manifest_digest", "manifest_sha256", "bytes", "algorithm"):
            if k in dd:
                detached[k] = dd[k]
    out["detached"] = detached
    lines = [
        "导出校验清单 " + str(out.get("id", "?")) + " state=" + out["state"] + " valid=" + ("true" if out["valid"] else "false"),
        "manifest_path=" + out["manifest_path"] + " manifest_digest=" + str(out.get("manifest_digest", "?")),
    ]
    if "counts" in out:
        lines.append("files=" + str(out["counts"]["files"]) + " bytes=" + str(out["counts"]["bytes"]))
    for e in out.get("files", []):
        lines.append("- " + e["path"] + (" [" + e["role"] + "]" if "role" in e else "") + " sha256=" + e["sha256"] + " bytes=" + str(e["bytes"]))
    lines.append("detached present=" + ("true" if detached["present"] else "false") + " valid=" + ("true" if detached["valid"] else "false"))
    for i in issues:
        lines.append("  ! " + i["code"] + " " + i.get("path", "/") + " " + i["message"])
    out["human"] = NL.join(lines)
    out["show_digest"] = _result_digest(out, "show_digest")
    errs = _schema_errors(out, SHOW_FILE)
    if errs:
        _err("NF-XCS-001", f"show 结果不符合 {SHOW_SCHEMA}：{errs[0]['path']} {errs[0]['message']}")
    return out


# --------------------------------------------------------------------------- result helpers
def failure_code(doc: dict) -> str | None:
    if isinstance(doc, dict) and doc.get("valid") is False:
        return "NF-XCS-003"
    if isinstance(doc, dict) and doc.get("state") == "invalid":
        return "NF-XCS-003"
    return None


def first_problem(doc: dict) -> str:
    for i in doc.get("issues", []):
        if isinstance(i, dict) and i.get("message"):
            return str(i["message"])
    for e in doc.get("items", []):
        for i in e.get("issues", []):
            if i.get("message"):
                return str(i["message"])
    return "校验未通过"


# --------------------------------------------------------------------------- human renderers
def _render_verify_body(res: dict) -> str:
    c = res["counts"]
    lines = [
        "导出校验清单校验 mode=" + res["mode"] + " state=" + res["state"] + " valid=" + ("true" if res["valid"] else "false"),
        "dir=" + res["dir"],
    ]
    if "manifest_path" in res:
        lines.append("manifest_path=" + res["manifest_path"])
    if "receipt_path" in res:
        lines.append("receipt_path=" + res["receipt_path"])
    lines.append("files=" + str(c["files"]) + " ok=" + str(c["ok"]) + " missing=" + str(c["missing"])
                 + " mismatch=" + str(c["mismatch"]) + " unexpected=" + str(c["unexpected"]) + " issues=" + str(c["issues"]))
    for e in res["items"]:
        row = "- [" + e["state"] + "] " + e["path"] + (" [" + e["role"] + "]" if "role" in e else "")
        row += " sha256=" + e["expected_sha256"] + " bytes=" + str(e["expected_bytes"])
        if e["state"] == "mismatch":
            row += " actual_sha256=" + str(e.get("actual_sha256", "?")) + " actual_bytes=" + str(e.get("actual_bytes", "?"))
        lines.append(row)
        for i in e["issues"]:
            lines.append("  ! " + i["code"] + " " + i.get("path", "/") + " " + i["message"])
    for u in res["unexpected"]:
        lines.append("+ [unexpected] " + u["path"] + " sha256=" + u["sha256"] + " bytes=" + str(u["bytes"]))
    for i in res["issues"]:
        lines.append("  ! " + i["code"] + " " + i.get("path", "/") + " " + i["message"])
    return NL.join(lines)


def render_generate(res: dict) -> str:
    lines = [
        "导出校验清单 " + res["id"] + " action=" + res["action"] + " changed=" + ("true" if res["changed"] else "false"),
        "manifest_path=" + res["manifest_path"],
        "digest_path=" + res["digest_path"],
        "manifest_digest=" + res["manifest_digest"] + " manifest_sha256=" + res["manifest_sha256"] + " bytes=" + str(res["manifest_bytes"]),
        "files=" + str(res["counts"]["files"]) + " bytes=" + str(res["counts"]["bytes"]),
    ]
    for e in res["files"]:
        lines.append("- " + e["path"] + (" [" + e["role"] + "]" if "role" in e else "") + " sha256=" + e["sha256"] + " bytes=" + str(e["bytes"]))
    if "receipt_path" in res:
        lines.append("receipt_path=" + res["receipt_path"])
    if not res["changed"]:
        lines.append("未写入：清单与 detached 摘要字节已一致（幂等 changed=false）")
    lines.append("result_digest=" + res["result_digest"])
    return NL.join(lines)


def render_verify(res: dict) -> str:
    return res["human"] + NL + "verify_digest=" + res["verify_digest"]


def render_show(res: dict) -> str:
    return res["human"] + NL + "show_digest=" + res["show_digest"]


# --------------------------------------------------------------------------- list (只读清单发现)
def _manifest_dirs(rootp: Path) -> list[tuple[Path, Path]]:
    """递归找出 root 下所有含校验清单的导出目录（不跟随符号链接；确定性排序）。"""
    found: list[tuple[Path, Path]] = []
    for cur, dirs, names in os.walk(rootp, followlinks=False):
        curp = Path(cur)
        dirs[:] = sorted(d for d in dirs if not (curp / d).is_symlink() and d != TXN_DIR_NAME)
        mpath = curp / MANIFEST_NAME
        if MANIFEST_NAME in names and _is_regular_file(mpath):
            found.append((curp, mpath))
    found.sort(key=lambda pair: pair[0].relative_to(rootp).as_posix())
    return found


def list_manifests(directory: Any, *, trusted_public_keys: Any = None) -> dict:
    """只读零写：递归列出 root 下所有导出目录的校验清单自校验状态（不重读导出文件；坏清单列入不抛错）。"""
    dirp = _resolve_dir(directory)
    rows: list[dict] = []
    for curp, mpath in _manifest_dirs(dirp):
        row: dict[str, Any] = {
            "dir": curp.relative_to(dirp).as_posix(),
            "manifest_path": mpath.relative_to(dirp).as_posix(),
            "state": "invalid",
            "valid": False,
            "detached_valid": False,
            "issues": [],
        }
        try:
            a = _assess_manifest(curp)
        except AppError as exc:
            issue: dict[str, Any] = {"code": exc.code, "message": exc.message or str(exc)}
            raw_path = getattr(exc, "path", None)
            if isinstance(raw_path, str) and raw_path:
                issue["path"] = raw_path.replace(chr(92), "/")
            row["issues"] = [issue]
        else:
            doc = a.get("doc")
            if isinstance(doc, dict):
                if isinstance(doc.get("id"), str) and ID_RE.fullmatch(doc["id"]):
                    row["id"] = doc["id"]
                if isinstance(doc.get("manifest_digest"), str) and SHA_RE.fullmatch(doc["manifest_digest"]):
                    row["manifest_digest"] = doc["manifest_digest"]
                counts = doc.get("counts")
                if (isinstance(counts, dict) and isinstance(counts.get("files"), int)
                        and not isinstance(counts.get("files"), bool)
                        and isinstance(counts.get("bytes"), int) and not isinstance(counts.get("bytes"), bool)
                        and counts["files"] >= 0 and counts["bytes"] >= 0):
                    row["counts"] = {"files": counts["files"], "bytes": counts["bytes"]}
            issues = [dict(i) for i in a.get("issues", []) if isinstance(i, dict)]
            raw_manifest = a.get("raw")
            if not isinstance(raw_manifest, bytes):
                try:
                    raw_manifest = mpath.read_bytes()
                except OSError:
                    raw_manifest = b""
            sig_check = _signature_check(curp, raw_manifest, trusted_public_keys)
            if sig_check is not None:
                row["signature_check"] = sig_check
                issues = issues + list(sig_check["issues"])
            row["issues"] = issues
            row["detached_valid"] = bool(a["detached"]["valid"])
            row["valid"] = not issues and bool(a.get("schema_ok"))
            row["state"] = "valid" if row["valid"] else "invalid"
        rows.append(row)
    counts = {"manifests": len(rows), "valid": sum(1 for r in rows if r["valid"]),
              "invalid": sum(1 for r in rows if not r["valid"])}
    res: dict[str, Any] = {"schema": LIST_SCHEMA, "root": dirp.as_posix(), "manifests": rows, "counts": counts}
    res["list_digest"] = _result_digest(res, "list_digest")
    errs = _schema_errors(res, LIST_FILE)
    if errs:
        _err("NF-XCS-001", f"list 结果不符合 {LIST_SCHEMA}：{errs[0]['path']} {errs[0]['message']}")
    return res


def render_list(res: dict) -> str:
    c = res["counts"]
    lines = [
        "导出校验清单 list · root=" + res["root"] + " · manifests=" + str(c["manifests"])
        + " · valid=" + str(c["valid"]) + " · invalid=" + str(c["invalid"]),
    ]
    for r in res["manifests"]:
        line = "  [" + r["state"] + "] " + r["manifest_path"]
        if "id" in r:
            line += " · id=" + r["id"]
        if "counts" in r:
            line += " · files=" + str(r["counts"]["files"]) + " · bytes=" + str(r["counts"]["bytes"])
        line += " · detached_valid=" + ("true" if r["detached_valid"] else "false")
        lines.append(line)
        for i in r["issues"]:
            lines.append("    ! " + i["code"] + " " + i.get("path", "/") + " " + i["message"])
    lines.append("list_digest=" + res["list_digest"])
    return NL.join(lines)
