"""V7-77 插件生命周期（nf-plugin-lifecycle/1）纯 Python 引擎。

- bundle manifest nf-plugin-bundle/1：{schema,id,name,version SemVer,permissions[],capabilities?,entry?}（closed）。
- installed record nf-plugin-installed/1 落 <root>/plugin-lifecycle/store/<id>.json（canonical+LF）：
  id/active_version/status(installed|enabled|disabled|pending_permission|uninstalled)/config/config_digest/
  consent{permissions,granted_by,granted_at}/versions[{version,manifest_digest,manifest_sha256,installed_at,bundle_path}]/
  history[{seq,action,from,to,from_version,to_version,at,by,reason,permission_delta}]/pending_upgrade/tombstone/record_digest。
- install → enabled（config 缺省 {}）；disable 需 reason，保留 config 字节与摘要；enable 原样恢复同一 config；
  重复 enable/disable 幂等 already 零写。
- upgrade：目标版本较新；对比目标 manifest.permissions 与当前 consent.permissions：
  有 added/removed → 不静默生效：status=pending_permission，active_version/config/consent/versions 不变，
  返回 permission_notice；必须 ack --confirm + 具名人类 --by + --reason 才应用新版本并更新 consent/history；
  无权限变化 → 直接升级（不要求 confirm）。
- rollback：回退到已安装的较旧版本（SemVer 更小），config 保留；consent 收敛到旧版本 manifest.permissions
  （removed 权限记入 history.permission_delta，旧授权记录保留在 history）；重复 rollback 无更旧版本拒绝。
- uninstall：需 --confirm + 具名人类 --by + --reason；status=uninstalled、active_version=null、tombstone 保留
  history/config/versions 归档，不再可 enable/rollback/upgrade/ack。
- verify：复算 record_digest/config_digest/history 链/版本引入链/pending/tombstone/consent 与 active manifest 权限一致；
  bundle manifest 原始字节 sha256 / digest / id / version 与 pin 比对：缺失或字节变化→stale；
  record 或 bundle 语义不一致→invalid；verify 不修复不重建；写操作先验证（fail-closed 零写）。
- 纯 Python 标准库 + canonical/errors；未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）。
"""

from __future__ import annotations

import copy
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError

BUNDLE_SCHEMA = "nf-plugin-bundle/1"
INSTALLED_SCHEMA = "nf-plugin-installed/1"
ACTION_SCHEMA = "nf-plugin-lifecycle-action/1"
SHOW_SCHEMA = "nf-plugin-lifecycle-show/1"
LIST_SCHEMA = "nf-plugin-lifecycle-list/1"
HISTORY_SCHEMA = "nf-plugin-lifecycle-history/1"
VERIFY_SCHEMA = "nf-plugin-lifecycle-verify/1"

MAX_RECORD_BYTES = 4 * 1024 * 1024
MAX_BUNDLE_BYTES = 1024 * 1024
MAX_CONFIG_BYTES = 256 * 1024
MAX_HISTORY = 1000
MAX_VERSIONS = 64
MAX_PERMS = 64
MAX_TEXT = 500
MAX_BY = 120
NL = chr(10)
NLB = bytes([10])
BOM = bytes([0xEF, 0xBB, 0xBF])
CRB = bytes([13])
CTRL = (chr(13), chr(10), chr(0))
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
ID_PATTERN = r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$"
PERM_PATTERN = r"^[a-z][a-z0-9_-]{0,31}(?:\.[a-z0-9_-]{1,32}){0,3}$"
PORT_PATTERN = r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$"
CONTRACT_PATTERN = r"^nf\.[a-z0-9][a-z0-9._-]*@[1-9][0-9]*$"
ENTRY_PATTERN = r"^[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*$"
NAME_PATTERN = r"^[^\r\n\u0000]+$"
SEMVER_PATTERN = r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
ID_RE = re.compile(ID_PATTERN)
PERM_RE = re.compile(PERM_PATTERN)
ENTRY_RE = re.compile(ENTRY_PATTERN)
SEMVER_RE = re.compile(SEMVER_PATTERN)
PORT_RE = re.compile(PORT_PATTERN)
CONTRACT_RE = re.compile(CONTRACT_PATTERN)
MACHINE_RE = re.compile(
    r"(^|[^a-z0-9])(ai|ai\.|a\.i\.|bot|model|gpt|llm|agent|machine|auto|system|robot|assistant|claude|deepseek)([^a-z0-9]|$)"
)

STATUSES = ("installed", "enabled", "disabled", "pending_permission", "uninstalled")
ACTIONS = ("install", "enable", "disable", "upgrade", "upgrade_requested", "ack", "rollback", "uninstall")
BUNDLE_REQUIRED = {"schema", "id", "name", "version", "permissions"}
BUNDLE_OPTIONAL = {"capabilities", "entry", "ports"}
RECORD_KEYS = {"schema", "id", "active_version", "status", "config", "config_digest", "consent", "versions",
               "history", "pending_upgrade", "tombstone", "record_digest"}
CONSENT_KEYS = {"permissions", "granted_by", "granted_at"}
VERSION_KEYS = {"version", "manifest_digest", "manifest_sha256", "installed_at", "bundle_path"}
HIST_KEYS = {"seq", "action", "from", "to", "from_version", "to_version", "at", "by", "reason", "permission_delta"}
DELTA_KEYS = {"added", "removed", "changed"}
PENDING_KEYS = {"from_version", "to_version", "added", "removed", "requested_at", "requested_by", "reason",
                "manifest_digest", "manifest_sha256"}
TOMBSTONE_KEYS = {"previous_status", "previous_version", "reason", "by", "at"}


# ---------------------------------------------------------------- 基础
def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64_RE.fullmatch(value))


def _issue(code: str, kind: str, message: str, path: str = "/") -> dict:
    return {"code": code, "kind": kind, "message": message, "path": path}


def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, result=result, path=path)


def _at(at: Any, what: str = "--at") -> str:
    if at is None:
        return now_iso()
    if not isinstance(at, str) or not AT_RE.fullmatch(at):
        _err("NF-PLC-001", "%s 必须为 UTC ISO YYYY-MM-DDTHH:MM:SSZ（实际 %r）；零写" % (what, at), path="$.at")
    try:
        datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        _err("NF-PLC-001", "%s 不是合法 UTC 时间：%r；零写" % (what, at), path="$.at")
    return at


def _valid_at(value: Any) -> bool:
    if not isinstance(value, str) or not AT_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _text(value: Any, max_len: int = MAX_TEXT, *, allow_empty: bool = False) -> bool:
    if not isinstance(value, str) or len(value) > max_len:
        return False
    if not allow_empty and len(value) == 0:
        return False
    return not any(ch in value for ch in CTRL)


def _norm_expect(raw: Any) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not HEX64_RE.fullmatch(raw):
        _err("NF-PLC-001", "--expect-digest 必须是 64 位小写十六进制 sha256（实际 %r）；零写" % (raw,), path="$.expect_digest")
    return raw


def _norm_id(raw: Any) -> str:
    if not isinstance(raw, str) or len(raw) > 64 or not ID_RE.fullmatch(raw):
        _err("NF-PLC-001", "插件 id 非法：%r（要求小写字母开头，仅小写字母/数字/._-，分隔符后须有字符，<=64）" % (raw,), path="$.id")
    return raw


# ---------------------------------------------------------------- SemVer
def parse_semver(value: Any):
    if not isinstance(value, str) or len(value) > 64:
        return None
    m = SEMVER_RE.fullmatch(value)
    if m is None:
        return None
    pre = m.group(4)
    if pre is not None:
        for part in pre.split("."):
            if part.isdigit() and len(part) > 1 and part[0] == "0":
                return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), pre)


def _pre_cmp(a: str | None, b: str | None) -> int:
    if a is None and b is None:
        return 0
    if a is None:
        return 1
    if b is None:
        return -1
    ai = a.split(".")
    bi = b.split(".")
    for x, y in zip(ai, bi):
        xn, yn = x.isdigit(), y.isdigit()
        if xn and yn:
            if int(x) != int(y):
                return 1 if int(x) > int(y) else -1
        elif xn != yn:
            return -1 if xn else 1
        elif x != y:
            return 1 if x > y else -1
    return (len(ai) > len(bi)) - (len(ai) < len(bi))


def semver_cmp(a: str, b: str) -> int:
    pa, pb = parse_semver(a), parse_semver(b)
    if pa is None or pb is None:
        raise ValueError("invalid semver")
    for i in (0, 1, 2):
        if pa[i] != pb[i]:
            return 1 if pa[i] > pb[i] else -1
    return _pre_cmp(pa[3], pb[3])


def semver_key_sort(value: str) -> tuple:
    """可比较的升序 key（major,minor,patch,prerelease），供 sorted(reverse=True) 选最高旧版。"""
    p = parse_semver(value)
    if p is None:
        raise ValueError("invalid semver")
    pre = p[3]
    if pre is None:
        pre_key: tuple = (1,)
    else:
        pre_key = (0,) + tuple((0, int(x)) if x.isdigit() else (1, x) for x in pre.split("."))
    return (p[0], p[1], p[2], pre_key)


# ---------------------------------------------------------------- 路径
def default_bundles_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "fixtures" / "plugin_lifecycle" / "bundles"


def resolve_bundles(override: str | Path | None = None) -> Path:
    if override:
        return Path(override).expanduser().resolve()
    return default_bundles_dir()


def store_dir(root: Path | str) -> Path:
    return Path(root) / "plugin-lifecycle" / "store"


def record_path(root: Path | str, plugin_id: str) -> Path:
    return store_dir(root) / (plugin_id + ".json")


def bundle_file(bundles_root: Path | str, plugin_id: str, version: str) -> Path:
    return Path(bundles_root) / plugin_id / version / "plugin.json"


# ---------------------------------------------------------------- bundle manifest
def validate_manifest(m: Any) -> list[dict]:
    issues: list[dict] = []
    if not isinstance(m, dict):
        return [_issue("manifest_shape_invalid", "invalid", "bundle manifest 必须是 JSON 对象")]
    keys = set(m)
    missing = sorted(BUNDLE_REQUIRED - keys)
    extra = sorted(keys - (BUNDLE_REQUIRED | BUNDLE_OPTIONAL))
    if missing or extra:
        issues.append(_issue("manifest_shape_invalid", "invalid",
                             "bundle manifest 字段不符：缺 %s，多 %s" % (missing, extra)))
        return issues
    if m.get("schema") != BUNDLE_SCHEMA:
        issues.append(_issue("manifest_schema_invalid", "invalid", "bundle manifest.schema 必须为 " + BUNDLE_SCHEMA, "/schema"))
    pid = m.get("id")
    if not isinstance(pid, str) or len(pid) > 64 or not ID_RE.fullmatch(pid):
        issues.append(_issue("manifest_id_invalid", "invalid", "bundle manifest.id 非法：%r" % (pid,), "/id"))
    name = m.get("name")
    if not isinstance(name, str) or not _text(name, 120) or not name.strip():
        issues.append(_issue("manifest_name_invalid", "invalid", "bundle manifest.name 必须为 1..120 字符可读名称", "/name"))
    if parse_semver(m.get("version")) is None:
        issues.append(_issue("manifest_semver_invalid", "invalid",
                             "bundle manifest.version 不是合法 SemVer：%r" % (m.get("version"),), "/version"))
    _validate_perm_list(m.get("permissions"), "manifest_permissions_invalid", "permission_invalid",
                        "permission_duplicate", "/permissions", issues)
    if "capabilities" in m:
        _validate_perm_list(m.get("capabilities"), "capabilities_invalid", "capability_invalid",
                            "capability_duplicate", "/capabilities", issues)
    if "ports" in m:
        _validate_ports(m.get("ports"), issues)
    if "entry" in m:
        entry = m.get("entry")
        bad = not isinstance(entry, str) or not (1 <= len(entry) <= 200) or not ENTRY_RE.fullmatch(entry)
        if not bad:
            bad = any(seg == ".." for seg in entry.split("/"))
        if bad:
            issues.append(_issue("manifest_entry_invalid", "invalid",
                                 "bundle manifest.entry 必须是安全相对路径（禁绝对/../反斜杠，<=200）", "/entry"))
    return issues


def _validate_ports(value: Any, issues: list[dict]) -> None:
    if not isinstance(value, dict) or set(value) != {"provides", "requires"}:
        issues.append(_issue("ports_invalid", "invalid", "ports must be {provides[], requires[]}", "/ports")); return
    for side in ("provides", "requires"):
        items = value.get(side)
        if not isinstance(items, list) or (side == "provides" and len(items) < 1):
            issues.append(_issue("ports_invalid", "invalid", f"ports.{side} must be an array" + (" with >=1 item" if side == "provides" else ""), f"/ports/{side}")); continue
        seen: set[str] = set()
        for i, item in enumerate(items):
            path = f"/ports/{side}/{i}"
            if not isinstance(item, dict) or not {"port", "contract"} <= set(item) or not set(item) <= {"port", "contract", "required", "cardinality"}:
                issues.append(_issue("port_invalid", "invalid", "port must {port,contract,required?,cardinality?}", path)); continue
            name = item.get("port"); contract = item.get("contract")
            if not isinstance(name, str) or not PORT_RE.fullmatch(name):
                issues.append(_issue("port_invalid", "invalid", f"invalid port name {name!r}", path + "/port"))
            elif name in seen:
                issues.append(_issue("port_duplicate", "invalid", f"duplicate port in {side}: {name}", path + "/port"))
            else: seen.add(name)
            if not isinstance(contract, str) or not CONTRACT_RE.fullmatch(contract):
                issues.append(_issue("port_contract_invalid", "invalid", f"invalid port contract id {contract!r}", path + "/contract"))
            if "required" in item and not isinstance(item.get("required"), bool):
                issues.append(_issue("port_invalid", "invalid", "port.required must be boolean", path + "/required"))
            if "cardinality" in item and item.get("cardinality") not in ("one", "many"):
                issues.append(_issue("port_invalid", "invalid", "port.cardinality must be one|many", path + "/cardinality"))


def _validate_perm_list(value: Any, list_code: str, item_code: str, dup_code: str, path: str,
                        issues: list[dict]) -> None:
    if not isinstance(value, list) or len(value) > MAX_PERMS:
        issues.append(_issue(list_code, "invalid", "%s 必须是最多 %d 项字符串数组" % (path, MAX_PERMS), path))
        return
    seen: set[str] = set()
    for i, item in enumerate(value):
        if not isinstance(item, str) or not PERM_RE.fullmatch(item):
            issues.append(_issue(item_code, "invalid", "权限/能力 token 非法：%r" % (item,), path + "/" + str(i)))
        elif item in seen:
            issues.append(_issue(dup_code, "invalid", "权限/能力 token 重复：%s" % item, path + "/" + str(i)))
        else:
            seen.add(item)


def _manifest_from_raw(raw: bytes) -> tuple[dict | None, list[dict]]:
    if len(raw) > MAX_BUNDLE_BYTES:
        return None, [_issue("bundle_too_large", "invalid", "bundle manifest 超过 1MiB", "/")]
    if raw.startswith(BOM) or CRB in raw:
        return None, [_issue("bundle_encoding_invalid", "invalid", "bundle manifest 必须 UTF-8 无 BOM 且 LF 换行", "/")]
    try:
        m = loads_strict(raw)
    except Exception as exc:
        return None, [_issue("bundle_parse_error", "invalid", "bundle manifest 不是严格 JSON: " + str(exc), "/")]
    issues = validate_manifest(m)
    if issues:
        return None, issues
    return m, []


def _bundle_for_install(bundles_root: Path, pid: str, version: str) -> tuple[bytes, dict]:
    bp = bundle_file(bundles_root, pid, version)
    if not bp.is_file():
        _err("NF-PLC-002", "找不到插件 bundle manifest：%s（bundle 缺失/版本不存在）；零写" % bp)
    try:
        raw = bp.read_bytes()
    except OSError as exc:
        _err("NF-PLC-002", "插件 bundle manifest 不可读：%s（%s）；零写" % (bp, exc))
    m, issues = _manifest_from_raw(raw)
    if issues or m is None:
        first = issues[0] if issues else {"code": "bundle_invalid", "message": "bundle manifest 无效"}
        _err("NF-PLC-003", "插件 bundle manifest 无效（%s：%s）；零写" % (first["code"], first["message"]))
    if m["id"] != pid:
        _err("NF-PLC-003", "bundle manifest.id=%r 与目标插件 id=%r 不符；零写" % (m["id"], pid))
    if m["version"] != version:
        _err("NF-PLC-003", "bundle manifest.version=%r 与目标版本 %r 不符；零写" % (m["version"], version))
    return raw, m


def discover_latest_version(bundles_root: Path, pid: str) -> str | None:
    d = bundles_root / pid
    if not d.is_dir():
        return None
    try:
        entries = list(d.iterdir())
    except OSError:
        return None
    found = [e.name for e in entries
             if e.is_dir() and parse_semver(e.name) is not None and (e / "plugin.json").is_file()]
    if not found:
        return None
    best = found[0]
    for v in found[1:]:
        if semver_cmp(v, best) > 0:
            best = v
    return best


# ---------------------------------------------------------------- record 校验
def _validate_delta_shape(value: Any, path: str, issues: list[dict]) -> None:
    def inv(msg: str) -> None:
        issues.append(_issue("permission_delta_invalid", "invalid", msg, path))
    if value is None:
        return
    if not isinstance(value, dict) or set(value) != DELTA_KEYS:
        inv("permission_delta 字段必须为 added,removed,changed")
        return
    for key in ("added", "removed"):
        items = value.get(key)
        if not isinstance(items, list) or len(items) > MAX_PERMS:
            inv("permission_delta.%s 必须是 <=%d 项数组" % (key, MAX_PERMS))
            continue
        seen: set[str] = set()
        for i, item in enumerate(items):
            if not isinstance(item, str) or not PERM_RE.fullmatch(item):
                inv("permission_delta.%s[%d] 权限 token 非法" % (key, i))
            elif item in seen:
                inv("permission_delta.%s 权限重复：%s" % (key, item))
            else:
                seen.add(item)
        if items != sorted(items):
            inv("permission_delta.%s 必须按字典序排序" % key)
    if not isinstance(value.get("changed"), bool):
        inv("permission_delta.changed 必须是 boolean")


def _validate_record_structure(rec: dict, pid: str) -> list[dict]:
    issues: list[dict] = []

    def inv(code: str, msg: str, path: str = "/") -> None:
        issues.append(_issue(code, "invalid", msg, path))

    if set(rec) != RECORD_KEYS:
        inv("record_shape_invalid", "record 字段不符：缺 %s，多 %s" % (sorted(RECORD_KEYS - set(rec)), sorted(set(rec) - RECORD_KEYS)))
        return issues
    if rec.get("schema") != INSTALLED_SCHEMA:
        inv("record_schema_invalid", "record.schema 必须为 " + INSTALLED_SCHEMA, "/schema")
    if rec.get("id") != pid or not isinstance(rec.get("id"), str) or not ID_RE.fullmatch(rec["id"]) or len(rec["id"]) > 64:
        inv("record_id_invalid", "record.id 非法或与文件名/目标 id 不符（文件 %r，record %r）" % (pid, rec.get("id")), "/id")
    status = rec.get("status")
    if status not in STATUSES:
        inv("record_status_invalid", "record.status 非法：%r" % (status,), "/status")
    av = rec.get("active_version")
    if av is not None and parse_semver(av) is None:
        inv("record_active_version_invalid", "record.active_version 必须为合法 SemVer 或 null", "/active_version")
    if not isinstance(rec.get("config"), dict):
        inv("record_config_invalid", "record.config 必须是 JSON 对象", "/config")
    if not _hex64(rec.get("config_digest")):
        inv("record_config_digest_invalid", "record.config_digest 必须是 64 位小写 hex", "/config_digest")
    if not _hex64(rec.get("record_digest")):
        inv("record_digest_invalid", "record.record_digest 必须是 64 位小写 hex", "/record_digest")
    consent = rec.get("consent")
    if not isinstance(consent, dict) or set(consent) != CONSENT_KEYS:
        inv("record_consent_invalid", "record.consent 字段必须为 permissions,granted_by,granted_at", "/consent")
    else:
        _validate_perm_list(consent.get("permissions"), "record_consent_invalid", "record_consent_invalid",
                            "record_consent_invalid", "/consent/permissions", issues)
        if not _text(consent.get("granted_by"), MAX_BY) or not str(consent.get("granted_by", "")).strip():
            inv("record_consent_invalid", "consent.granted_by 必须为 1..%d 字符具名人类" % MAX_BY, "/consent/granted_by")
        if not _valid_at(consent.get("granted_at")):
            inv("record_consent_invalid", "consent.granted_at 必须为 UTC ISO 时间", "/consent/granted_at")
    versions = rec.get("versions")
    if not isinstance(versions, list) or not (1 <= len(versions) <= MAX_VERSIONS):
        inv("record_versions_invalid", "record.versions 必须是 1..%d 项数组" % MAX_VERSIONS, "/versions")
    else:
        for i, v in enumerate(versions):
            p = "/versions/" + str(i)
            if not isinstance(v, dict) or set(v) != VERSION_KEYS:
                inv("record_version_entry_invalid", "version 项字段必须为 " + ",".join(sorted(VERSION_KEYS)), p)
                continue
            if parse_semver(v.get("version")) is None:
                inv("record_version_entry_invalid", "version 项 version 非合法 SemVer", p + "/version")
            if not _hex64(v.get("manifest_digest")):
                inv("record_version_entry_invalid", "version 项 manifest_digest 非 64 位小写 hex", p + "/manifest_digest")
            if not _hex64(v.get("manifest_sha256")):
                inv("record_version_entry_invalid", "version 项 manifest_sha256 非 64 位小写 hex", p + "/manifest_sha256")
            if not _valid_at(v.get("installed_at")):
                inv("record_version_entry_invalid", "version 项 installed_at 非 UTC ISO 时间", p + "/installed_at")
            if not isinstance(v.get("bundle_path"), str) or not v.get("bundle_path"):
                inv("record_version_entry_invalid", "version 项 bundle_path 非空字符串", p + "/bundle_path")
    history = rec.get("history")
    if not isinstance(history, list) or not (1 <= len(history) <= MAX_HISTORY):
        inv("record_history_invalid", "record.history 必须是 1..%d 项数组" % MAX_HISTORY, "/history")
    else:
        for i, e in enumerate(history):
            p = "/history/" + str(i)
            if not isinstance(e, dict) or set(e) != HIST_KEYS:
                inv("record_history_entry_invalid", "history 项字段必须为 " + ",".join(sorted(HIST_KEYS)), p)
                continue
            if not _is_int(e.get("seq")):
                inv("record_history_entry_invalid", "history.seq 必须是整数", p + "/seq")
            if e.get("action") not in ACTIONS:
                inv("record_history_entry_invalid", "history.action 非法：%r" % (e.get("action"),), p + "/action")
            if e.get("from") is not None and e.get("from") not in STATUSES:
                inv("record_history_entry_invalid", "history.from 非法", p + "/from")
            if e.get("to") not in STATUSES:
                inv("record_history_entry_invalid", "history.to 非法", p + "/to")
            for key in ("from_version", "to_version"):
                if e.get(key) is not None and parse_semver(e.get(key)) is None:
                    inv("record_history_entry_invalid", "history.%s 必须为合法 SemVer 或 null" % key, p + "/" + key)
            if not _valid_at(e.get("at")):
                inv("record_history_entry_invalid", "history.at 非 UTC ISO 时间", p + "/at")
            if not _text(e.get("by"), MAX_BY) or not str(e.get("by", "")).strip():
                inv("record_history_entry_invalid", "history.by 必须为 1..%d 字符具名人类" % MAX_BY, p + "/by")
            if not _text(e.get("reason"), MAX_TEXT):
                inv("record_history_entry_invalid", "history.reason 必须为 1..%d 字符" % MAX_TEXT, p + "/reason")
            _validate_delta_shape(e.get("permission_delta"), p + "/permission_delta", issues)
    pend = rec.get("pending_upgrade")
    if pend is not None:
        if not isinstance(pend, dict) or set(pend) != PENDING_KEYS:
            inv("record_pending_invalid", "pending_upgrade 字段必须为 " + ",".join(sorted(PENDING_KEYS)), "/pending_upgrade")
        else:
            if parse_semver(pend.get("from_version")) is None or parse_semver(pend.get("to_version")) is None:
                inv("record_pending_invalid", "pending_upgrade 版本必须为合法 SemVer", "/pending_upgrade")
            _validate_perm_list(pend.get("added"), "record_pending_invalid", "record_pending_invalid",
                                "record_pending_invalid", "/pending_upgrade/added", issues)
            _validate_perm_list(pend.get("removed"), "record_pending_invalid", "record_pending_invalid",
                                "record_pending_invalid", "/pending_upgrade/removed", issues)
            if isinstance(pend.get("added"), list) and pend["added"] != sorted(pend["added"]):
                inv("record_pending_invalid", "pending_upgrade.added 必须按字典序排序", "/pending_upgrade/added")
            if isinstance(pend.get("removed"), list) and pend["removed"] != sorted(pend["removed"]):
                inv("record_pending_invalid", "pending_upgrade.removed 必须按字典序排序", "/pending_upgrade/removed")
            if not _valid_at(pend.get("requested_at")):
                inv("record_pending_invalid", "pending_upgrade.requested_at 非 UTC ISO 时间", "/pending_upgrade/requested_at")
            if not _text(pend.get("requested_by"), MAX_BY):
                inv("record_pending_invalid", "pending_upgrade.requested_by 非法", "/pending_upgrade/requested_by")
            if not _text(pend.get("reason"), MAX_TEXT):
                inv("record_pending_invalid", "pending_upgrade.reason 非法", "/pending_upgrade/reason")
            if not _hex64(pend.get("manifest_digest")) or not _hex64(pend.get("manifest_sha256")):
                inv("record_pending_invalid", "pending_upgrade 摘要必须为 64 位小写 hex", "/pending_upgrade")
    tomb = rec.get("tombstone")
    if tomb is not None:
        if not isinstance(tomb, dict) or set(tomb) != TOMBSTONE_KEYS:
            inv("record_tombstone_invalid", "tombstone 字段必须为 " + ",".join(sorted(TOMBSTONE_KEYS)), "/tombstone")
        else:
            if tomb.get("previous_status") not in ("enabled", "disabled", "pending_permission"):
                inv("record_tombstone_invalid", "tombstone.previous_status 非法", "/tombstone/previous_status")
            if parse_semver(tomb.get("previous_version")) is None:
                inv("record_tombstone_invalid", "tombstone.previous_version 非合法 SemVer", "/tombstone/previous_version")
            if not _text(tomb.get("reason"), MAX_TEXT):
                inv("record_tombstone_invalid", "tombstone.reason 非法", "/tombstone/reason")
            if not _text(tomb.get("by"), MAX_BY):
                inv("record_tombstone_invalid", "tombstone.by 非法", "/tombstone/by")
            if not _valid_at(tomb.get("at")):
                inv("record_tombstone_invalid", "tombstone.at 非 UTC ISO 时间", "/tombstone/at")
    return issues


def _validate_record_semantics(rec: dict) -> list[dict]:
    issues: list[dict] = []

    def inv(code: str, msg: str, path: str = "/") -> None:
        issues.append(_issue(code, "invalid", msg, path))

    body = {k: v for k, v in rec.items() if k != "record_digest"}
    try:
        actual = digest(body)
    except (CanonicalError, TypeError, ValueError) as exc:
        inv("record_digest_mismatch", "record 不可 canonical 化：%s" % exc, "/")
        return issues
    if actual != rec["record_digest"]:
        inv("record_digest_mismatch", "record_digest 复算不符（record 被改未重签或摘要错误）", "/record_digest")
    try:
        cd = digest(rec["config"])
    except (CanonicalError, TypeError, ValueError) as exc:
        inv("config_not_canonical", "config 不可 canonical 化（含浮点/非法类型）：%s" % exc, "/config")
    else:
        if cd != rec["config_digest"]:
            inv("config_digest_mismatch", "config_digest 与 config 内容不符（配置被改）", "/config_digest")
    versions = rec["versions"]
    vmap: dict[str, dict] = {}
    for i, v in enumerate(versions):
        if v["version"] in vmap:
            inv("versions_duplicate", "versions 中版本重复：%s" % v["version"], "/versions/" + str(i))
        vmap[v["version"]] = v
    history = rec["history"]
    introduced: list[str] = []
    cur: str | None = None
    prev_to: str | None = None
    last: dict | None = None
    for i, e in enumerate(history):
        p = "/history/" + str(i)
        a = e["action"]
        if e["seq"] != i + 1:
            inv("history_seq_invalid", "history.seq 必须从 1 连续递增（第 %d 项实际 %r）" % (i + 1, e["seq"]), p + "/seq")
        fv, tv, delta = e["from_version"], e["to_version"], e["permission_delta"]
        if i == 0:
            if a != "install":
                inv("history_first_not_install", "history 首项 action 必须是 install", p + "/action")
            if e["from"] is not None or fv is not None:
                inv("history_chain_broken", "install 的 from/from_version 必须为 null", p)
            if e["to"] != "enabled":
                inv("history_transition_invalid", "install 的 to 必须是 enabled", p + "/to")
            if delta is not None and (delta["removed"] != [] or delta["changed"] != bool(delta["added"])):
                inv("history_transition_invalid", "install 的 permission_delta 必须为 null 或仅 added", p + "/permission_delta")
            cur = tv
            if tv is not None and tv not in introduced:
                introduced.append(tv)
        else:
            if a == "install":
                inv("history_transition_invalid", "install 只能出现在 history 首项", p + "/action")
            if e["from"] != prev_to:
                inv("history_chain_broken", "history.from（%r）必须等于前一项 to（%r）" % (e["from"], prev_to), p + "/from")
            if a == "uninstall":
                if e["from"] not in ("enabled", "disabled", "pending_permission"):
                    inv("history_transition_invalid", "uninstall 的 from 必须是 enabled/disabled/pending_permission", p + "/from")
            elif a == "enable":
                if e["from"] != "disabled" or e["to"] != "enabled":
                    inv("history_transition_invalid", "enable 只允许 disabled→enabled", p)
            elif a == "disable":
                if e["from"] != "enabled" or e["to"] != "disabled":
                    inv("history_transition_invalid", "disable 只允许 enabled→disabled", p)
            elif a == "upgrade_requested":
                if e["from"] != "enabled" or e["to"] != "pending_permission":
                    inv("history_transition_invalid", "upgrade_requested 只允许 enabled→pending_permission", p)
            elif a == "ack":
                if e["from"] != "pending_permission" or e["to"] != "enabled":
                    inv("history_transition_invalid", "ack 只允许 pending_permission→enabled", p)
            elif a in ("upgrade", "rollback"):
                if e["from"] != "enabled" or e["to"] != "enabled":
                    inv("history_transition_invalid", "%s 只允许 enabled→enabled" % a, p)
            bad_ver = False
            if a in ("enable", "disable"):
                bad_ver = fv != cur or tv != cur
            elif a == "upgrade_requested":
                bad_ver = fv != cur or tv != cur
            elif a in ("upgrade", "ack"):
                bad_ver = fv != cur or tv is None or cur is None or parse_semver(tv) is None or semver_cmp(tv, cur) <= 0
            elif a == "rollback":
                bad_ver = fv != cur or tv is None or cur is None or parse_semver(tv) is None or tv not in vmap or semver_cmp(tv, cur) >= 0
            elif a == "uninstall":
                bad_ver = fv != cur or tv is not None
            if bad_ver:
                inv("history_version_chain_invalid", "history 版本链不合法（%s: %r -> %r，当前 %r）" % (a, fv, tv, cur), p)
            if a in ("enable", "disable", "upgrade", "uninstall") and delta is not None:
                inv("history_permission_delta_invalid", "%s 的 permission_delta 必须为 null" % a, p + "/permission_delta")
            if a in ("upgrade_requested", "ack"):
                if delta is None or delta["changed"] is not True or not (delta["added"] or delta["removed"]):
                    inv("history_permission_delta_invalid", "%s 必须带 changed=true 且 added/removed 非空的 permission_delta" % a, p + "/permission_delta")
                if a == "ack":
                    if history[i - 1]["action"] != "upgrade_requested":
                        inv("history_transition_invalid", "ack 的前一项必须是 upgrade_requested", p)
                    prev_delta = history[i - 1]["permission_delta"]
                    if isinstance(prev_delta, dict) and (prev_delta.get("added") != delta["added"] or prev_delta.get("removed") != delta["removed"]):
                        inv("history_permission_delta_invalid", "ack 的 permission_delta 必须与待确认的 upgrade_requested 一致", p + "/permission_delta")
            if a == "rollback" and delta is not None:
                if delta["added"] != [] or delta["changed"] != bool(delta["removed"]):
                    inv("history_permission_delta_invalid", "rollback 的 permission_delta 仅可记录被收回的 removed 权限", p + "/permission_delta")
            if a in ("install", "upgrade", "ack"):
                if tv is not None and tv not in introduced:
                    introduced.append(tv)
            if a == "uninstall":
                cur = None
            elif not bad_ver:
                cur = tv
        prev_to = e["to"]
        last = e
    if last is None:
        return issues
    grant = None
    for e in history:
        if e["action"] in ("install", "ack", "rollback"):
            grant = e
    if grant is not None and (rec["consent"]["granted_by"] != grant["by"] or rec["consent"]["granted_at"] != grant["at"]):
        inv("consent_grant_mismatch",
            "consent.granted_by/granted_at 必须等于最近一次授权动作（%s，#%d）的 by/at（授权记录被改/漂移）" % (grant["action"], grant["seq"]),
            "/consent")
    if last["to"] != rec["status"]:
        inv("history_status_mismatch", "history 末项 to（%r）与 record.status（%r）不符" % (last["to"], rec["status"]), "/status")
    if last["to_version"] != rec["active_version"]:
        inv("history_active_version_mismatch", "history 末项 to_version 与 record.active_version 不符", "/active_version")
    if [v["version"] for v in versions] != introduced:
        inv("versions_history_mismatch", "versions 列表（%s）必须与 history 引入的版本顺序（%s）一致" % ([v["version"] for v in versions], introduced), "/versions")
    if rec["status"] == "uninstalled":
        if rec["active_version"] is not None:
            inv("uninstalled_active_version", "status=uninstalled 时 active_version 必须为 null", "/active_version")
    elif rec["active_version"] not in vmap:
        inv("active_version_not_installed", "active_version（%r）不在 versions 中" % (rec["active_version"],), "/active_version")
    if rec["status"] == "pending_permission":
        pend = rec["pending_upgrade"]
        if pend is None:
            inv("pending_upgrade_missing", "status=pending_permission 必须有 pending_upgrade", "/pending_upgrade")
        else:
            av = rec["active_version"]
            if pend["from_version"] != av:
                inv("pending_upgrade_inconsistent", "pending_upgrade.from_version 必须等于 active_version", "/pending_upgrade/from_version")
            if av is not None and semver_cmp(pend["to_version"], av) <= 0:
                inv("pending_upgrade_inconsistent", "pending_upgrade.to_version 必须比 active_version 新", "/pending_upgrade/to_version")
            if not (pend["added"] or pend["removed"]):
                inv("pending_upgrade_inconsistent", "pending_upgrade 必须至少有一项 added 或 removed 权限", "/pending_upgrade")
            if last["action"] != "upgrade_requested":
                inv("pending_upgrade_inconsistent", "pending_permission 的 history 末项必须是 upgrade_requested", "/history")
            else:
                if last["permission_delta"] is None or last["permission_delta"]["added"] != pend["added"] or last["permission_delta"]["removed"] != pend["removed"]:
                    inv("pending_upgrade_inconsistent", "pending_upgrade 的 added/removed 与 history 末项 permission_delta 不符", "/pending_upgrade")
                if pend["requested_at"] != last["at"] or pend["requested_by"] != last["by"] or pend["reason"] != last["reason"]:
                    inv("pending_upgrade_inconsistent", "pending_upgrade 的 requested_at/requested_by/reason 必须与 history 末项一致", "/pending_upgrade")
            if pend["to_version"] in vmap and vmap[pend["to_version"]]["manifest_sha256"] != pend["manifest_sha256"]:
                inv("pending_upgrade_inconsistent", "pending_upgrade 目标版本已安装但其 manifest_sha256 与 pending pin 不符", "/pending_upgrade/manifest_sha256")
    elif rec["pending_upgrade"] is not None:
        inv("pending_upgrade_unexpected", "仅 status=pending_permission 可带 pending_upgrade", "/pending_upgrade")
    if rec["status"] == "uninstalled":
        tomb = rec["tombstone"]
        if tomb is None:
            inv("tombstone_missing", "status=uninstalled 必须有 tombstone", "/tombstone")
        else:
            if last["action"] != "uninstall":
                inv("tombstone_inconsistent", "uninstalled 的 history 末项必须是 uninstall", "/history")
            if tomb["previous_status"] != last["from"] or tomb["previous_version"] != last["from_version"]:
                inv("tombstone_inconsistent", "tombstone.previous_status/previous_version 必须与 history 末项 from/from_version 一致", "/tombstone")
            if tomb["reason"] != last["reason"] or tomb["by"] != last["by"] or tomb["at"] != last["at"]:
                inv("tombstone_inconsistent", "tombstone.reason/by/at 必须与 history 末项一致", "/tombstone")
    elif rec["tombstone"] is not None:
        inv("tombstone_unexpected", "非 uninstalled 记录不得带 tombstone", "/tombstone")
    return issues


def _verify_bundles(rec: dict, bundles_root: Path) -> tuple[list[dict], dict[str, dict]]:
    issues: list[dict] = []
    pid = rec["id"]
    manifests: dict[str, dict] = {}

    def bad(code: str, msg: str, path: str) -> None:
        issues.append(_issue(code, "invalid", msg, path))

    def stale(code: str, msg: str, path: str) -> None:
        issues.append(_issue(code, "stale", msg, path))

    for i, v in enumerate(rec["versions"]):
        p = "/versions/" + str(i)
        ver = v["version"]
        expected_rel = "%s/%s/plugin.json" % (pid, ver)
        if v["bundle_path"] != expected_rel:
            bad("bundle_path_invalid", "bundle_path 必须为 %s（实际 %r）" % (expected_rel, v["bundle_path"]), p + "/bundle_path")
            continue
        bp = bundle_file(bundles_root, pid, ver)
        if not bp.is_file():
            stale("bundle_missing", "bundle manifest 缺失：%s（版本 %s 的源已不存在）" % (bp, ver), p)
            continue
        try:
            raw = bp.read_bytes()
        except OSError as exc:
            stale("bundle_unreadable", "bundle manifest 不可读：%s（%s）" % (bp, exc), p)
            continue
        if sha256_hex(raw) != v["manifest_sha256"]:
            stale("bundle_changed", "bundle manifest 原始字节 sha256 与 pin 不符（版本 %s 文件被改/替换）" % ver, p)
            continue
        m, mi = _manifest_from_raw(raw)
        if mi or m is None:
            first = mi[0] if mi else {"code": "bundle_invalid", "message": "bundle manifest 无效"}
            bad("bundle_manifest_invalid", "已 pin 的 bundle manifest 无效（%s：%s）" % (first["code"], first["message"]), p)
            continue
        if digest(m) != v["manifest_digest"]:
            bad("bundle_digest_mismatch", "bundle manifest digest 与 pin 不符（版本 %s）" % ver, p + "/manifest_digest")
            continue
        if m["id"] != pid or m["version"] != ver:
            bad("bundle_identity_mismatch", "bundle manifest id/version 与安装记录不符（版本 %s）" % ver, p)
            continue
        manifests[ver] = m
    check_ver = rec["active_version"]
    if check_ver is None and rec.get("tombstone") is not None:
        check_ver = rec["tombstone"]["previous_version"]
    if check_ver in manifests:
        granted = sorted(rec["consent"]["permissions"])
        actual = sorted(manifests[check_ver]["permissions"])
        if granted != actual:
            bad("consent_permissions_mismatch",
                "consent.permissions（%s）与版本 %s 的 manifest.permissions（%s）不一致（权限授权被改/漂移）" % (granted, check_ver, actual),
                "/consent/permissions")
    pend = rec["pending_upgrade"]
    if rec["status"] == "pending_permission" and pend is not None:
        tv = pend["to_version"]
        pp = bundle_file(bundles_root, pid, tv)
        if not pp.is_file():
            stale("pending_bundle_missing", "待确认的升级目标 bundle 缺失：%s（版本 %s）" % (pp, tv), "/pending_upgrade")
        else:
            try:
                raw = pp.read_bytes()
            except OSError as exc:
                stale("pending_bundle_unreadable", "待确认的升级目标 bundle 不可读：%s（%s）" % (pp, exc), "/pending_upgrade")
            else:
                if sha256_hex(raw) != pend["manifest_sha256"]:
                    stale("pending_bundle_changed", "待确认的升级目标 bundle 字节已变化（sha256 与 pin 不符）", "/pending_upgrade")
                else:
                    m, mi = _manifest_from_raw(raw)
                    if mi or m is None:
                        first = mi[0] if mi else {"code": "pending_bundle_invalid", "message": "bundle manifest 无效"}
                        bad("pending_bundle_invalid", "待确认的升级目标 manifest 无效（%s：%s）" % (first["code"], first["message"]), "/pending_upgrade")
                    elif digest(m) != pend["manifest_digest"]:
                        bad("pending_bundle_digest_mismatch", "待确认的升级目标 manifest digest 与 pending pin 不符", "/pending_upgrade/manifest_digest")
                    elif m["id"] != pid or m["version"] != tv:
                        bad("pending_bundle_identity_mismatch", "待确认的升级目标 manifest id/version 与 pending 不符", "/pending_upgrade")
                    else:
                        granted = set(rec["consent"]["permissions"])
                        target = set(m["permissions"])
                        expected_added = sorted(target - granted)
                        expected_removed = sorted(granted - target)
                        if expected_added != pend["added"] or expected_removed != pend["removed"]:
                            bad("pending_permission_delta_mismatch",
                                "pending_upgrade.added/removed 与目标 manifest 相对当前 consent 的实际权限差（+%s / -%s）不符" % (expected_added, expected_removed),
                                "/pending_upgrade")
    return issues, manifests


def inspect_record_bytes(pid: str, raw: bytes, bundles_root: Path) -> tuple[dict | None, list[dict]]:
    if len(raw) > MAX_RECORD_BYTES:
        return None, [_issue("record_too_large", "invalid", "record 超过 4MiB", "/")]
    if raw.startswith(BOM) or CRB in raw:
        return None, [_issue("record_encoding_invalid", "invalid", "record 必须 UTF-8 无 BOM 且 LF 换行", "/")]
    try:
        rec = loads_strict(raw)
    except Exception as exc:
        return None, [_issue("record_parse_error", "invalid", "record 不是严格 JSON: " + str(exc), "/")]
    if not isinstance(rec, dict):
        return None, [_issue("record_shape_invalid", "invalid", "record 顶层必须是 JSON 对象", "/")]
    issues = _validate_record_structure(rec, pid)
    if issues:
        return rec, issues
    try:
        canon = canonical_bytes(rec) + NLB
    except (CanonicalError, TypeError, ValueError) as exc:
        issues.append(_issue("record_noncanonical", "invalid", "record 不可 canonical 化：%s" % exc, "/"))
        return rec, issues
    if raw != canon:
        issues.append(_issue("record_bytes_noncanonical", "invalid",
                             "record 原始字节不是 canonical JSON + LF（被重排/改空白或非本工具写入）", "/"))
    issues.extend(_validate_record_semantics(rec))
    bundle_issues, _ = _verify_bundles(rec, bundles_root)
    issues.extend(bundle_issues)
    return rec, issues


def _report(pid: str, rec: Any, issues: list[dict]) -> dict:
    invalid = [i for i in issues if i["kind"] == "invalid"]
    stale = [i for i in issues if i["kind"] == "stale"]
    state = "invalid" if invalid else ("stale" if stale else "current")
    versions = rec.get("versions") if isinstance(rec, dict) and isinstance(rec.get("versions"), list) else []
    history = rec.get("history") if isinstance(rec, dict) and isinstance(rec.get("history"), list) else []
    rd = rec.get("record_digest") if isinstance(rec, dict) and _hex64(rec.get("record_digest")) else None
    body = {"schema": VERIFY_SCHEMA, "id": pid, "state": state, "verified": state == "current",
            "scope": "plugin-lifecycle",
            "counts": {"issues": len(issues), "invalid": len(invalid), "stale": len(stale),
                       "versions": len(versions), "history": len(history)},
            "issues": issues, "record_digest": rd}
    body["verify_digest"] = digest(body)
    return body


def _read_record_raw(root: Path | str, pid: str) -> bytes:
    p = record_path(root, pid)
    try:
        if not p.exists():
            _err("NF-PLC-002", "插件 %s 未安装：找不到安装记录 %s（先 nf plugin-lifecycle install）" % (pid, p))
        if not p.is_file():
            _err("NF-PLC-003", "插件安装记录路径不是普通文件（被篡改）：%s" % p)
        return p.read_bytes()
    except AppError:
        raise
    except OSError as exc:
        _err("NF-PLC-003", "插件安装记录不可读：%s（%s）" % (p, exc))
    raise AssertionError("unreachable")


def _first_message(report: dict) -> str:
    issues = report.get("issues") or []
    if not issues:
        return "无 issue"
    return "%s：%s" % (issues[0].get("code"), issues[0].get("message"))


def _load_verified(root: Path | str, pid: str, bundles_root: Path, expect_digest: str | None) -> dict:
    raw = _read_record_raw(root, pid)
    rec, issues = inspect_record_bytes(pid, raw, bundles_root)
    report = _report(pid, rec, issues)
    if report["state"] == "invalid":
        _err("NF-PLC-003", "插件 %s 安装记录完整性无效（%s）；零写，不修复" % (pid, _first_message(report)), result=report)
    if report["state"] == "stale":
        _err("NF-PLC-004", "插件 %s 已 stale（%s）；零写，先 verify 查看" % (pid, _first_message(report)), result=report)
    if rec is None:
        _err("NF-PLC-003", "插件 %s 安装记录无效；零写" % pid, result=report)
    if expect_digest is not None and rec["record_digest"] != expect_digest:
        _err("NF-PLC-004", "--expect-digest 与插件 %s 当前 record_digest 不符（旧摘要/已变化，零写）" % pid, result=report)
    return rec


# ---------------------------------------------------------------- 写路径
def _write_record(root: Path | str, rec: dict) -> None:
    path = record_path(root, rec["id"])
    data = canonical_bytes(rec) + NLB
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        try:
            tmp.write_bytes(data)
            os.replace(tmp, path)
        except OSError:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            raise
    except OSError as exc:
        _err("NF-PLC-001", "写入 plugin-lifecycle store 失败（零写）：" + str(exc))


def _seal(rec: dict) -> dict:
    rec["record_digest"] = digest({k: v for k, v in rec.items() if k != "record_digest"})
    return rec


def _hist(seq: int, action: str, frm: str | None, to: str, from_version: str | None, to_version: str | None,
          at: str, by: str, reason: str, delta: dict | None) -> dict:
    return {"seq": seq, "action": action, "from": frm, "to": to, "from_version": from_version,
            "to_version": to_version, "at": at, "by": by, "reason": reason, "permission_delta": delta}


def _delta(added: list[str], removed: list[str]) -> dict:
    return {"added": sorted(added), "removed": sorted(removed), "changed": bool(added or removed)}


def _result(action: str, rec: dict, *, frm: str | None, to: str, from_version: str | None, to_version: str | None,
            changed: bool, already: bool, written: bool, reason: str, by: str, at: str,
            delta: dict | None, notice: dict | None, entry: dict | None) -> dict:
    body = {"schema": ACTION_SCHEMA, "action": action, "id": rec["id"], "changed": changed, "already": already,
            "written": written, "from": frm, "to": to, "status": rec["status"], "from_version": from_version,
            "to_version": to_version, "active_version": rec["active_version"], "reason": reason, "by": by,
            "at": at, "config_preserved": True, "config_digest": rec["config_digest"],
            "permission_delta": delta, "permission_notice": notice, "pending_upgrade": rec["pending_upgrade"],
            "tombstone": rec["tombstone"], "consent": rec["consent"], "history_entry": entry,
            "history_count": len(rec["history"]), "record_digest": rec["record_digest"]}
    body["result_digest"] = digest(body)
    return body


# ---------------------------------------------------------------- actor / reason / config
def _actor_human(raw: Any, *, default: str | None = None, what: str = "--by") -> str:
    if raw is None:
        if default is None:
            _err("NF-PLC-005", "%s 缺失：必须显式提供具名人类 --by（拒绝机器/自动身份）；零写" % what)
        raw = default
    if not isinstance(raw, str) or not raw.strip() or len(raw.strip()) > MAX_BY or any(ch in raw for ch in CTRL):
        _err("NF-PLC-005", "%s 必须为非空具名人类标识（<=%d 字符，无换行）；零写" % (what, MAX_BY))
    text = raw.strip()
    if MACHINE_RE.search(text.lower()):
        _err("NF-PLC-005", "%s=%r 看起来是机器/模型/自动身份；只接受具名人类 principal；零写" % (what, text))
    return text


def _reason_text(raw: Any, *, default: str | None = None, what: str = "--reason") -> str:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if default is not None:
            return default
        _err("NF-PLC-005", "%s 缺失/为空：该动作必须给出非空原因；零写" % what)
    if not isinstance(raw, str):
        _err("NF-PLC-005", "%s 必须是字符串；零写" % what)
    text = raw.strip()
    if not text or len(text) > MAX_TEXT or any(ch in text for ch in CTRL):
        _err("NF-PLC-005", "%s 必须为 1..%d 字符且无换行；零写" % (what, MAX_TEXT))
    return text


def _require_confirm(confirm: Any, action: str) -> None:
    if confirm is not True:
        _err("NF-PLC-005", "%s 必须显式给出 --confirm 表示人工确认；未确认零写" % action)


def _load_config(config_file: str | Path | None, config_json: str | None) -> dict:
    if config_file is not None and config_json is not None:
        _err("NF-PLC-001", "--config 与 --config-json 只能给一个")
    if config_json is not None:
        if not isinstance(config_json, str):
            _err("NF-PLC-001", "--config-json 必须是 JSON 字符串")
        raw = config_json.encode("utf-8")
    elif config_file is not None:
        p = Path(config_file)
        try:
            if not p.is_file():
                _err("NF-PLC-001", "--config 文件不存在或不是普通文件：%s" % p)
            raw = p.read_bytes()
        except AppError:
            raise
        except OSError as exc:
            _err("NF-PLC-001", "--config 文件不可读：%s（%s）" % (p, exc))
    else:
        return {}
    if len(raw) > MAX_CONFIG_BYTES:
        _err("NF-PLC-001", "初始 config 超过 256KiB")
    try:
        value = loads_strict(raw)
    except Exception as exc:
        _err("NF-PLC-001", "初始 config 不是严格 JSON（禁 BOM/重复键/浮点/NaN）：" + str(exc))
    if not isinstance(value, dict):
        _err("NF-PLC-001", "初始 config 顶层必须是 JSON 对象")
    try:
        canonical_bytes(value)
    except (CanonicalError, TypeError, ValueError) as exc:
        _err("NF-PLC-001", "初始 config 不可 canonical 化：" + str(exc))
    return value


# ---------------------------------------------------------------- 动作：install
def install(root: Path | str, plugin_id: str, *, version: str | None = None, bundles: str | Path | None = None,
            config_file: str | Path | None = None, config_json: str | None = None, by: str | None = None,
            reason: str | None = None, at: str | None = None, expect_digest: str | None = None) -> dict:
    pid = _norm_id(plugin_id)
    _norm_expect(expect_digest)
    when = _at(at)
    actor = _actor_human(by, default="human:local")
    why = _reason_text(reason, default="install_requested")
    config = _load_config(config_file, config_json)
    bundles_root = resolve_bundles(bundles)
    if record_path(root, pid).exists():
        status = "existing"
        try:
            parsed = loads_strict(record_path(root, pid).read_bytes())
            if isinstance(parsed, dict) and isinstance(parsed.get("status"), str):
                status = parsed["status"]
        except Exception:
            pass
        _err("NF-PLC-005", "插件 %s 已存在安装记录（status=%s）；重复 install 拒绝零写（uninstalled tombstone 亦保留，不自动重装）" % (pid, status))
    if version is None:
        version = discover_latest_version(bundles_root, pid)
        if version is None:
            _err("NF-PLC-002", "找不到插件 %s 的任何 bundle（%s）；零写" % (pid, bundles_root / pid))
    else:
        if not isinstance(version, str) or parse_semver(version) is None:
            _err("NF-PLC-001", "--version 不是合法 SemVer：%r；零写" % (version,))
    raw, manifest = _bundle_for_install(bundles_root, pid, version)
    perms = sorted(manifest["permissions"])
    delta = _delta(perms, [])
    entry = _hist(1, "install", None, "enabled", None, version, when, actor, why, delta)
    rec = {"schema": INSTALLED_SCHEMA, "id": pid, "active_version": version, "status": "enabled",
           "config": config, "config_digest": digest(config),
           "consent": {"permissions": perms, "granted_by": actor, "granted_at": when},
           "versions": [{"version": version, "manifest_digest": digest(manifest),
                         "manifest_sha256": sha256_hex(raw), "installed_at": when,
                         "bundle_path": "%s/%s/plugin.json" % (pid, version)}],
           "history": [entry], "pending_upgrade": None, "tombstone": None}
    _seal(rec)
    _write_record(root, rec)
    return _result("install", rec, frm=None, to="enabled", from_version=None, to_version=version,
                   changed=True, already=False, written=True, reason=why, by=actor, at=when,
                   delta=delta, notice=None, entry=entry)


# ---------------------------------------------------------------- 动作：enable / disable
def enable(root: Path | str, plugin_id: str, *, bundles: str | Path | None = None, by: str | None = None,
           reason: str | None = None, at: str | None = None, expect_digest: str | None = None) -> dict:
    pid = _norm_id(plugin_id)
    expect = _norm_expect(expect_digest)
    when = _at(at)
    actor = _actor_human(by, default="human:local")
    why = _reason_text(reason, default="enable_requested")
    bundles_root = resolve_bundles(bundles)
    rec = _load_verified(root, pid, bundles_root, expect)
    status = rec["status"]
    cur = rec["active_version"]
    if status == "enabled":
        return _result("enable", rec, frm="enabled", to="enabled", from_version=cur, to_version=cur,
                       changed=False, already=True, written=False, reason=why, by=actor, at=when,
                       delta=None, notice=None, entry=None)
    if status != "disabled":
        _err("NF-PLC-005", "不能 enable：插件 %s 当前 status=%s（只允许 disabled→enabled；pending_permission 需 ack；uninstalled 不可恢复）；零写" % (pid, status))
    new = copy.deepcopy(rec)
    entry = _hist(len(new["history"]) + 1, "enable", "disabled", "enabled", cur, cur, when, actor, why, None)
    new["status"] = "enabled"
    new["history"].append(entry)
    _seal(new)
    _write_record(root, new)
    return _result("enable", new, frm="disabled", to="enabled", from_version=cur, to_version=cur,
                   changed=True, already=False, written=True, reason=why, by=actor, at=when,
                   delta=None, notice=None, entry=entry)


def disable(root: Path | str, plugin_id: str, *, bundles: str | Path | None = None, by: str | None = None,
            reason: str | None = None, at: str | None = None, expect_digest: str | None = None) -> dict:
    pid = _norm_id(plugin_id)
    expect = _norm_expect(expect_digest)
    when = _at(at)
    actor = _actor_human(by, default="human:local")
    why = _reason_text(reason, default=None)
    bundles_root = resolve_bundles(bundles)
    rec = _load_verified(root, pid, bundles_root, expect)
    status = rec["status"]
    cur = rec["active_version"]
    if status == "disabled":
        return _result("disable", rec, frm="disabled", to="disabled", from_version=cur, to_version=cur,
                       changed=False, already=True, written=False, reason=why, by=actor, at=when,
                       delta=None, notice=None, entry=None)
    if status != "enabled":
        _err("NF-PLC-005", "不能 disable：插件 %s 当前 status=%s（只允许 enabled→disabled；pending_permission 请先 ack 或 uninstall）；零写" % (pid, status))
    new = copy.deepcopy(rec)
    entry = _hist(len(new["history"]) + 1, "disable", "enabled", "disabled", cur, cur, when, actor, why, None)
    new["status"] = "disabled"
    new["history"].append(entry)
    _seal(new)
    _write_record(root, new)
    return _result("disable", new, frm="enabled", to="disabled", from_version=cur, to_version=cur,
                   changed=True, already=False, written=True, reason=why, by=actor, at=when,
                   delta=None, notice=None, entry=entry)


# ---------------------------------------------------------------- 动作：upgrade / ack
def upgrade(root: Path | str, plugin_id: str, to_version: str, *, bundles: str | Path | None = None,
            by: str | None = None, reason: str | None = None, at: str | None = None,
            expect_digest: str | None = None) -> dict:
    pid = _norm_id(plugin_id)
    if not isinstance(to_version, str) or parse_semver(to_version) is None:
        _err("NF-PLC-001", "--to 不是合法 SemVer：%r；零写" % (to_version,))
    expect = _norm_expect(expect_digest)
    when = _at(at)
    actor = _actor_human(by, default="human:local")
    why = _reason_text(reason, default="upgrade_requested")
    bundles_root = resolve_bundles(bundles)
    rec = _load_verified(root, pid, bundles_root, expect)
    status = rec["status"]
    cur = rec["active_version"]
    if status == "pending_permission":
        _err("NF-PLC-005", "插件 %s 有待确认的权限升级（pending_permission）；先 ack --confirm --by <human> --reason，或 uninstall；零写" % pid)
    if status != "enabled":
        _err("NF-PLC-005", "不能 upgrade：插件 %s 当前 status=%s（只允许 enabled 升级；disabled 请先 enable；uninstalled 不可恢复）；零写" % (pid, status))
    if semver_cmp(to_version, cur) <= 0:
        _err("NF-PLC-005", "upgrade 目标版本 %s 必须比当前 active_version %s 新；降级请用 rollback；零写" % (to_version, cur))
    raw, manifest = _bundle_for_install(bundles_root, pid, to_version)
    new_perms = sorted(manifest["permissions"])
    granted = sorted(rec["consent"]["permissions"])
    added = sorted(set(new_perms) - set(granted))
    removed = sorted(set(granted) - set(new_perms))
    delta = _delta(added, removed)
    mdigest = digest(manifest)
    msha = sha256_hex(raw)
    if delta["changed"]:
        new = copy.deepcopy(rec)
        notice = {"required": True, "added": added, "removed": removed, "status": "pending_permission",
                  "message": ("新版本 %s 的权限与当前授权不同：新增 %s，移除 %s。已进入 pending_permission：active_version 仍为 %s，"
                              "权限/配置未生效；须由具名人类运行 nf plugin-lifecycle ack %s --confirm --by <human> --reason <reason> 后才升级。")
                  % (to_version, added, removed, cur, pid)}
        pending = {"from_version": cur, "to_version": to_version, "added": added, "removed": removed,
                   "requested_at": when, "requested_by": actor, "reason": why,
                   "manifest_digest": mdigest, "manifest_sha256": msha}
        entry = _hist(len(new["history"]) + 1, "upgrade_requested", "enabled", "pending_permission",
                      cur, cur, when, actor, why, delta)
        new["status"] = "pending_permission"
        new["pending_upgrade"] = pending
        new["history"].append(entry)
        _seal(new)
        _write_record(root, new)
        return _result("upgrade", new, frm="enabled", to="pending_permission", from_version=cur,
                       to_version=cur, changed=True, already=False, written=True, reason=why, by=actor,
                       at=when, delta=delta, notice=notice, entry=entry)
    new = copy.deepcopy(rec)
    if to_version not in [v["version"] for v in new["versions"]]:
        new["versions"].append({"version": to_version, "manifest_digest": mdigest, "manifest_sha256": msha,
                                "installed_at": when, "bundle_path": "%s/%s/plugin.json" % (pid, to_version)})
    entry = _hist(len(new["history"]) + 1, "upgrade", "enabled", "enabled", cur, to_version, when, actor, why, None)
    new["active_version"] = to_version
    new["history"].append(entry)
    _seal(new)
    _write_record(root, new)
    return _result("upgrade", new, frm="enabled", to="enabled", from_version=cur, to_version=to_version,
                   changed=True, already=False, written=True, reason=why, by=actor, at=when,
                   delta=None, notice=None, entry=entry)


def ack(root: Path | str, plugin_id: str, *, confirm: bool = False, by: str | None = None,
        reason: str | None = None, bundles: str | Path | None = None, at: str | None = None,
        expect_digest: str | None = None) -> dict:
    pid = _norm_id(plugin_id)
    expect = _norm_expect(expect_digest)
    _require_confirm(confirm, "ack")
    actor = _actor_human(by, default=None)
    why = _reason_text(reason, default=None)
    when = _at(at)
    bundles_root = resolve_bundles(bundles)
    rec = _load_verified(root, pid, bundles_root, expect)
    pending = rec["pending_upgrade"]
    if rec["status"] != "pending_permission" or pending is None:
        _err("NF-PLC-005", "插件 %s 当前 status=%s，没有待确认的权限升级；ack 拒绝零写" % (pid, rec["status"]))
    target = pending["to_version"]
    raw, manifest = _bundle_for_install(bundles_root, pid, target)
    if sha256_hex(raw) != pending["manifest_sha256"] or digest(manifest) != pending["manifest_digest"]:
        _err("NF-PLC-004", "待确认的升级目标 bundle 与 pending pin 不符（已变化/陈旧）；ack 拒绝零写，请重新 upgrade")
    old = rec["active_version"]
    delta = {"added": list(pending["added"]), "removed": list(pending["removed"]), "changed": True}
    new = copy.deepcopy(rec)
    if target not in [v["version"] for v in new["versions"]]:
        new["versions"].append({"version": target, "manifest_digest": pending["manifest_digest"],
                                "manifest_sha256": pending["manifest_sha256"], "installed_at": when,
                                "bundle_path": "%s/%s/plugin.json" % (pid, target)})
    entry = _hist(len(new["history"]) + 1, "ack", "pending_permission", "enabled", old, target,
                  when, actor, why, delta)
    new["active_version"] = target
    new["status"] = "enabled"
    new["consent"] = {"permissions": sorted(manifest["permissions"]), "granted_by": actor, "granted_at": when}
    new["pending_upgrade"] = None
    new["history"].append(entry)
    _seal(new)
    _write_record(root, new)
    return _result("ack", new, frm="pending_permission", to="enabled", from_version=old, to_version=target,
                   changed=True, already=False, written=True, reason=why, by=actor, at=when,
                   delta=delta, notice=None, entry=entry)


# ---------------------------------------------------------------- 动作：rollback
def rollback(root: Path | str, plugin_id: str, *, to_version: str | None = None,
             bundles: str | Path | None = None, by: str | None = None, reason: str | None = None,
             at: str | None = None, expect_digest: str | None = None) -> dict:
    pid = _norm_id(plugin_id)
    if to_version is not None and (not isinstance(to_version, str) or parse_semver(to_version) is None):
        _err("NF-PLC-001", "--to 不是合法 SemVer：%r；零写" % (to_version,))
    expect = _norm_expect(expect_digest)
    when = _at(at)
    actor = _actor_human(by, default="human:local")
    why = _reason_text(reason, default="rollback_requested")
    bundles_root = resolve_bundles(bundles)
    rec = _load_verified(root, pid, bundles_root, expect)
    status = rec["status"]
    cur = rec["active_version"]
    if status != "enabled":
        _err("NF-PLC-005", "不能 rollback：插件 %s 当前 status=%s（仅 enabled 可回退；uninstalled 不可恢复，pending_permission 请先 ack/uninstall）；零写" % (pid, status))
    older = [v["version"] for v in rec["versions"] if semver_cmp(v["version"], cur) < 0]
    older.sort(key=lambda v: semver_key_sort(v), reverse=True)
    if not older:
        _err("NF-PLC-005", "插件 %s 当前版本 %s 没有更旧的已安装版本可 rollback（重复 rollback 拒绝）；零写" % (pid, cur))
    if to_version is not None:
        if to_version not in older:
            _err("NF-PLC-005", "rollback 目标 %s 不是已安装的较旧版本（可回退：%s）；零写" % (to_version, older))
        chosen = to_version
    else:
        chosen = older[0]
    raw, manifest = _bundle_for_install(bundles_root, pid, chosen)
    old_perms = sorted(manifest["permissions"])
    prev_granted = sorted(rec["consent"]["permissions"])
    removed = sorted(set(prev_granted) - set(old_perms))
    delta = {"added": [], "removed": removed, "changed": bool(removed)} if removed else None
    new = copy.deepcopy(rec)
    entry = _hist(len(new["history"]) + 1, "rollback", "enabled", "enabled", cur, chosen, when, actor, why, delta)
    new["active_version"] = chosen
    new["consent"] = {"permissions": old_perms, "granted_by": actor, "granted_at": when}
    new["history"].append(entry)
    _seal(new)
    _write_record(root, new)
    return _result("rollback", new, frm="enabled", to="enabled", from_version=cur, to_version=chosen,
                   changed=True, already=False, written=True, reason=why, by=actor, at=when,
                   delta=delta, notice=None, entry=entry)


# ---------------------------------------------------------------- 动作：uninstall
def uninstall(root: Path | str, plugin_id: str, *, confirm: bool = False, by: str | None = None,
              reason: str | None = None, bundles: str | Path | None = None, at: str | None = None,
              expect_digest: str | None = None) -> dict:
    pid = _norm_id(plugin_id)
    expect = _norm_expect(expect_digest)
    _require_confirm(confirm, "uninstall")
    actor = _actor_human(by, default=None)
    why = _reason_text(reason, default=None)
    when = _at(at)
    bundles_root = resolve_bundles(bundles)
    rec = _load_verified(root, pid, bundles_root, expect)
    status = rec["status"]
    if status == "uninstalled":
        _err("NF-PLC-005", "插件 %s 已 uninstalled（tombstone 已存在）；重复 uninstall 拒绝零写" % pid)
    cur = rec["active_version"]
    new = copy.deepcopy(rec)
    entry = _hist(len(new["history"]) + 1, "uninstall", status, "uninstalled", cur, None, when, actor, why, None)
    new["status"] = "uninstalled"
    new["active_version"] = None
    new["pending_upgrade"] = None
    new["tombstone"] = {"previous_status": status, "previous_version": cur, "reason": why, "by": actor, "at": when}
    new["history"].append(entry)
    _seal(new)
    _write_record(root, new)
    return _result("uninstall", new, frm=status, to="uninstalled", from_version=cur, to_version=None,
                   changed=True, already=False, written=True, reason=why, by=actor, at=when,
                   delta=None, notice=None, entry=entry)


# ---------------------------------------------------------------- 只读：show / list / history / verify
def show(root: Path | str, plugin_id: str, *, bundles: str | Path | None = None,
         expect_digest: str | None = None) -> dict:
    pid = _norm_id(plugin_id)
    expect = _norm_expect(expect_digest)
    bundles_root = resolve_bundles(bundles)
    rec = _load_verified(root, pid, bundles_root, expect)
    body = {"schema": SHOW_SCHEMA, "plugin": rec}
    body["show_digest"] = digest(body)
    return body


def history(root: Path | str, plugin_id: str, *, bundles: str | Path | None = None,
            expect_digest: str | None = None) -> dict:
    pid = _norm_id(plugin_id)
    expect = _norm_expect(expect_digest)
    bundles_root = resolve_bundles(bundles)
    rec = _load_verified(root, pid, bundles_root, expect)
    body = {"schema": HISTORY_SCHEMA, "id": rec["id"], "status": rec["status"],
            "active_version": rec["active_version"], "count": len(rec["history"]),
            "history": rec["history"], "record_digest": rec["record_digest"]}
    body["history_digest"] = digest(body)
    return body


def list_plugins(root: Path | str, *, bundles: str | Path | None = None) -> dict:
    bundles_root = resolve_bundles(bundles)
    d = store_dir(root)
    if not d.exists():
        body = {"schema": LIST_SCHEMA, "count": 0, "plugins": []}
        body["list_digest"] = digest(body)
        return body
    if not d.is_dir():
        _err("NF-PLC-003", "plugin-lifecycle store 路径不是目录（被篡改）：%s" % d)
    try:
        entries = sorted(p for p in d.iterdir() if p.is_file() and p.name.endswith(".json"))
    except OSError as exc:
        _err("NF-PLC-001", "plugin-lifecycle store 不可读：%s（%s）" % (d, exc))
    plugins = []
    for p in entries:
        pid = p.name[:-5]
        try:
            raw = p.read_bytes()
        except OSError as exc:
            _err("NF-PLC-003", "安装记录不可读：%s（%s）" % (p, exc))
        rec, issues = inspect_record_bytes(pid, raw, bundles_root)
        report = _report(pid, rec, issues)
        if report["state"] == "invalid":
            _err("NF-PLC-003", "插件 %s 安装记录完整性无效（%s）；list fail-closed" % (pid, _first_message(report)), result=report)
        if report["state"] == "stale":
            _err("NF-PLC-004", "插件 %s 已 stale（%s）；list fail-closed，先 verify" % (pid, _first_message(report)), result=report)
        pend = rec["pending_upgrade"]
        plugins.append({"id": rec["id"], "status": rec["status"], "active_version": rec["active_version"],
                        "pending_to_version": pend["to_version"] if pend is not None else None,
                        "config_digest": rec["config_digest"], "history_count": len(rec["history"]),
                        "record_digest": rec["record_digest"]})
    body = {"schema": LIST_SCHEMA, "count": len(plugins), "plugins": plugins}
    body["list_digest"] = digest(body)
    return body


def verify(root: Path | str, plugin_id: str, *, bundles: str | Path | None = None,
           expect_digest: str | None = None) -> dict:
    pid = _norm_id(plugin_id)
    expect = _norm_expect(expect_digest)
    bundles_root = resolve_bundles(bundles)
    raw = _read_record_raw(root, pid)
    rec, issues = inspect_record_bytes(pid, raw, bundles_root)
    report = _report(pid, rec, issues)
    if expect is not None and report["state"] == "current" and report["record_digest"] != expect:
        report = _report(pid, rec, issues + [_issue("expected_digest_mismatch", "stale",
                                                     "--expect-digest 与当前 record_digest 不符（旧摘要/已变化）", "/record_digest")])
    if report["state"] == "invalid":
        _err("NF-PLC-003", "插件 %s verify 失败：完整性无效（%s）；零写不修复" % (pid, _first_message(report)), result=report)
    if report["state"] == "stale":
        _err("NF-PLC-004", "插件 %s verify 失败：已 stale（%s）；零写不修复" % (pid, _first_message(report)), result=report)
    return report
