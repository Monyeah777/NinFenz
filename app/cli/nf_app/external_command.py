"""V6-67 外部命令步骤桥（nf-external-command/1）：声明 → 显式启用 → 受控运行 → 结果留痕。

纯 Python 标准库 + jsonschema（延迟导入）实现；不新增 Rust op / capability-registry entry / MCP 工具 / Studio 页。
- 清单 <root>/external-commands/<id>.json（闭合）；argv 数组直接 Popen(shell=False)，永不拼 shell 字符串；
- enabled=false 只能通过 enable 显式打开（--confirm + 非空 --reason + --by），状态独立存 <root>/external-command-state/<id>.json，
  绑定 command_digest；改 argv/cwd/schema/timeout/allowed_paths/confirmation_level → 旧启用失效，须重新 enable；
- run：enabled 检查 → confirmation_level 检查 → stdin JSON/schema → --path 白名单（traversal/绝对/越界先拒，不 spawn）→
  cwd 边界 → argv 直接 spawn → 超时 kill → stdout JSON/out schema → 结果记录 <root>/external-command-runs/<run_id>.json；
- 失败有可读 code/message/path/fix；每次真实 spawn 的成败都留 run 记录（预检拒绝零写零 spawn）。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, canonical_bytes, sha256_hex
from .plugin_permissions import PluginPermissionError, path_matches, validate_path_pattern

MANIFEST_SCHEMA = "nf-external-command/1"
STATE_SCHEMA = "nf-external-command-state/1"
RUN_SCHEMA = "nf-external-command-run/1"
LIST_SCHEMA = "nf-external-command-list/1"
SHOW_SCHEMA = "nf-external-command-show/1"
VALIDATE_SCHEMA = "nf-external-command-validate/1"
OPERATION_SCHEMA = "nf-external-command-operation/1"
ORDER_VIEW_SCHEMA = "nf-external-command-order-view/1"

COMMANDS_DIR = "external-commands"
STATE_DIR = "external-command-state"
RUNS_DIR = "external-command-runs"
TOP_KEYS = ("schema", "id", "name", "description", "argv", "cwd", "stdin_schema", "stdout_schema",
            "timeout_ms", "allowed_paths", "confirmation_level", "order_ids", "enabled", "command_digest")
REQUIRED_TOP = ("schema", "id", "name", "argv", "stdin_schema", "stdout_schema", "timeout_ms",
                "allowed_paths", "confirmation_level")
COMMAND_FIELDS = ("argv", "cwd", "stdin_schema", "stdout_schema", "timeout_ms", "allowed_paths", "confirmation_level")
CONFIRMATION_LEVELS = ("none", "explicit")
TIMEOUT_MIN_MS = 1
TIMEOUT_MAX_MS = 600000
MAX_ARGV = 64
MAX_ARG_LEN = 2048
MAX_ALLOWED_PATHS = 64
MAX_ORDER_IDS = 64
MAX_EXCERPT = 400

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
_ORDER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_BARE_EXE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.+-]*$")
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_RESERVED_DEVICE = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class ExternalCommandError(Exception):
    """外部命令域失败：登记错误码 + message + path + fix + 可选 result（如完整 run 记录）。"""

    def __init__(self, code: str, message: str, path: str = "$", fix: str = "", result: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path
        self.fix = fix or "按 nf external-command --help 与 app/schema/external-command/ 下的 schema 修正"
        self.result = result


# --------------------------------------------------------------------------- 基础工具

def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _jp(parts: Any) -> str:
    out = "$"
    for part in parts:
        if isinstance(part, int):
            out += "[%d]" % part
        else:
            out += "." + str(part)
    return out


def _canon_bytes(value: Any) -> bytes:
    try:
        return canonical_bytes(value)
    except (CanonicalError, TypeError, ValueError):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _safe_digest(value: Any) -> str:
    return sha256_hex(_canon_bytes(value))


def _digest_excl(doc: dict, exclude: list[str] | tuple[str, ...]) -> str:
    return _safe_digest({k: v for k, v in doc.items() if k not in exclude})


def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return path.as_posix()


def _root_res(root: Any) -> Path:
    try:
        return Path(root).expanduser().resolve()
    except OSError as exc:
        raise ExternalCommandError("NF-EXTC-002", "数据根不可解析：%r（%s）" % (root, exc), "$", "给存在的 --root 目录") from exc


def _clamp(text: Any, limit: int = MAX_EXCERPT) -> str:
    s = text if isinstance(text, str) else str(text)
    s = s.replace("\r\n", "\n").strip()
    return s if len(s) <= limit else s[: limit - 3] + "..."


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".nf-tmp-%d" % os.getpid())
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise ExternalCommandError("NF-EXTC-051", "写入失败：%s（%s）" % (path, exc), "$",
                                   "检查 --root 写权限与磁盘空间；缺 --confirm/--reason 时不写任何文件") from exc


def _schema_errors(schema: dict, value: Any) -> list[dict]:
    from jsonschema import Draft202012Validator

    out: list[dict] = []
    for e in Draft202012Validator(schema).iter_errors(value):
        parts = list(e.absolute_path)
        if e.validator == "required" and isinstance(e.instance, dict) and isinstance(e.validator_value, list):
            missing = [k for k in e.validator_value if k not in e.instance]
            if missing:
                parts = parts + [missing[0]]
        out.append({"parts": parts, "path": _jp(parts), "message": e.message, "validator": e.validator})
    out.sort(key=lambda x: (x["path"], x["message"]))
    return out


def _check_json_schema(schema: Any, path: str, name: str) -> None:
    from jsonschema import Draft202012Validator, SchemaError

    if not isinstance(schema, dict) or not schema:
        raise ExternalCommandError("NF-EXTC-001", "%s 必须是 JSON Schema 对象（不能为空）" % name, path,
                                   "写 JSON Schema Draft 2020-12，如 {\"type\":\"object\",\"required\":[\"x\"]}")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ExternalCommandError("NF-EXTC-001", "%s 不是合法的 JSON Schema Draft 2020-12：%s" % (name, exc.message),
                                   path, "按 JSON Schema 2020-12 修正 %s" % name) from exc


def validate_command_id(value: Any, path: str = "$.id") -> str:
    if not isinstance(value, str) or not _ID_RE.match(value) or value.lower() in _RESERVED_DEVICE:
        raise ExternalCommandError("NF-EXTC-001", "外部命令 id 非法：%r（要求 ^[a-z0-9][a-z0-9_.-]{0,63}$，且非保留设备名）" % (value,),
                                   path, "id 用小写字母/数字开头，只含小写字母、数字、_ . -（≤64 字符）")
    return value


def _check_rel_path(value: Any, path: str, what: str, code: str, allow_dot: bool) -> str:
    if not isinstance(value, str) or not value or len(value) > 512:
        raise ExternalCommandError(code, "%s 必须是非空相对路径字符串（≤512 字符），实际 %r" % (what, value), path,
                                   "用 root 相对 POSIX 路径（/ 分隔），如 tools 或 inputs/a.txt")
    if _CTRL_RE.search(value):
        raise ExternalCommandError(code, "%s 含控制字符：%r" % (what, value), path, "删除换行/控制字符")
    if "\\" in value:
        raise ExternalCommandError(code, "%s 不允许反斜杠（只允许 POSIX /）：%r" % (what, value), path, "改用 / 分隔的 root 相对路径")
    if value.startswith("/") or _DRIVE_RE.match(value) or value.startswith("//"):
        raise ExternalCommandError(code, "%s 不允许绝对路径/盘符/UNC：%r" % (what, value), path,
                                   "改成 root 相对路径（禁止 /abs、C:/x、//host/share）")
    parts = value.split("/")
    if any(part == "" for part in parts):
        raise ExternalCommandError(code, "%s 含空段（前导/尾随/连续斜杠）：%r" % (what, value), path, "删除多余斜杠，如 tools/step.py")
    if value != "." and any(part in ("..", ".") for part in parts):
        raise ExternalCommandError(code, "%s 不允许 traversal/点段（.. 或 .）：%r" % (what, value), path,
                                   "删除 .. 段；只写 root 内相对路径")
    if value == "." and not allow_dot:
        raise ExternalCommandError(code, "%s 不允许 .（根目录本身不在白名单路径内）：%r" % (what, value), path,
                                   "传具体文件/目录路径，如 inputs/a.txt")
    for part in parts:
        if part.split(".")[0].upper() in _RESERVED_DEVICE:
            raise ExternalCommandError(code, "%s 含 Windows 保留设备名：%r" % (what, part), path,
                                       "改名，避免 CON/PRN/AUX/NUL/COM1..9/LPT1..9")
        if any(ch in part for ch in '<>:"|?*'):
            raise ExternalCommandError(code, "%s 含非法字符（<>:\"|?*）：%r" % (what, part), path, "删除非法字符")
    return value


# --------------------------------------------------------------------------- manifest 校验 / 归一化

def compute_command_digest(normalized: dict) -> str:
    """command_digest = 摘要(command 字段)：改 argv/cwd/schema/timeout/allowed_paths/confirmation_level 即失效。"""
    return _safe_digest({k: normalized[k] for k in COMMAND_FIELDS})


def path_allowed(patterns: list[str], rel: str) -> bool:
    """allowed_paths 语义：glob 按 plugin_permissions.path_matches；不含通配的条目同时代表其子目录前缀。"""
    for pat in patterns:
        if path_matches(pat, rel):
            return True
        if not any(ch in pat for ch in "*?") and rel.startswith(pat + "/"):
            return True
    return False


def validate_manifest(doc: Any, root: Any = None) -> dict:
    """校验并归一化 nf-external-command/1；root 给定时顺带查 cwd 解析后是否仍在 root 内且匹配 allowed_paths。"""
    code = "NF-EXTC-001"
    if not isinstance(doc, dict):
        raise ExternalCommandError(code, "manifest 顶层必须是 JSON 对象，实际 %s" % type(doc).__name__, "$",
                                   "按 nf-external-command/1 写成闭合对象")
    extra = sorted(set(doc) - set(TOP_KEYS))
    if extra:
        raise ExternalCommandError(code, "manifest 含未知字段：%s" % ", ".join(extra), "$." + extra[0],
                                   "删除未知字段（闭合 schema，additionalProperties=false）；不允许 shell/script/eval 等后门字段")
    for key in REQUIRED_TOP:
        if key not in doc:
            raise ExternalCommandError(code, "manifest 缺少必填字段：%s" % key, "$." + key,
                                       "补上 %s（%s 必填）" % (key, "/".join(REQUIRED_TOP)))
    if doc["schema"] != MANIFEST_SCHEMA:
        raise ExternalCommandError(code, "schema 必须为 %s，实际 %r" % (MANIFEST_SCHEMA, doc["schema"]), "$.schema",
                                   "写成 \"schema\": \"%s\"" % MANIFEST_SCHEMA)
    cid = validate_command_id(doc["id"])
    name = doc["name"]
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ExternalCommandError(code, "name 必须是 1..120 字符的非空字符串", "$.name", "给可读名称，如 CSV check")
    description = doc.get("description", "")
    if not isinstance(description, str) or len(description) > 2000:
        raise ExternalCommandError(code, "description 必须是 ≤2000 字符的字符串", "$.description", "写简短说明或省略")
    argv = doc["argv"]
    if not isinstance(argv, list) or not argv:
        raise ExternalCommandError(code, "argv 必须是非空字符串数组（argv[0] 命令名 + 参数），不能是 shell 字符串：%r" % (type(argv).__name__,),
                                   "$.argv", "写成 [\"python\",\"tools/step.py\",\"--json\"]；不经 shell，不拼字符串")
    if len(argv) > MAX_ARGV:
        raise ExternalCommandError(code, "argv 元素过多（%d > %d）" % (len(argv), MAX_ARGV), "$.argv", "减少参数数")
    for i, arg in enumerate(argv):
        if not isinstance(arg, str) or not arg or len(arg) > MAX_ARG_LEN:
            raise ExternalCommandError(code, "argv[%d] 必须是 1..%d 字符的非空字符串" % (i, MAX_ARG_LEN), "$.argv[%d]" % i,
                                       "每个参数一个数组元素（字符串）")
        if _CTRL_RE.search(arg):
            raise ExternalCommandError(code, "argv[%d] 含控制字符（换行/NUL 等）：%r" % (i, arg), "$.argv[%d]" % i,
                                       "删除控制字符；shell 元字符（; & | $ 等）只按字面传递，不经 shell 解释")
    if not _BARE_EXE_RE.match(argv[0]):
        raise ExternalCommandError(code, "argv[0] 必须是 PATH 中的命令名（不含 / \\ : 或 ..），实际 %r" % (argv[0],), "$.argv[0]",
                                   "写裸命令名（如 python）；不得写绝对/相对可执行路径或 shell 字符串；脚本放 argv[1] 且 cwd/allowed_paths 在 root 内")
    cwd = doc.get("cwd", ".")
    _check_rel_path(cwd, "$.cwd", "cwd", "NF-EXTC-004", allow_dot=True)
    timeout_ms = doc["timeout_ms"]
    if type(timeout_ms) is not int or not (TIMEOUT_MIN_MS <= timeout_ms <= TIMEOUT_MAX_MS):
        raise ExternalCommandError(code, "timeout_ms 必须是 %d..%d 的整数（毫秒），实际 %r" % (TIMEOUT_MIN_MS, TIMEOUT_MAX_MS, timeout_ms),
                                   "$.timeout_ms", "写正整数毫秒，如 5000；禁止 0/负数/浮点/字符串")
    _check_json_schema(doc["stdin_schema"], "$.stdin_schema", "stdin_schema")
    _check_json_schema(doc["stdout_schema"], "$.stdout_schema", "stdout_schema")
    allowed = doc["allowed_paths"]
    if not isinstance(allowed, list):
        raise ExternalCommandError("NF-EXTC-004", "allowed_paths 必须是字符串数组", "$.allowed_paths",
                                   "写 root 相对目录/glob，如 [\"tools\",\"inputs\"]；空数组=不允许任何 --path")
    if len(allowed) > MAX_ALLOWED_PATHS:
        raise ExternalCommandError("NF-EXTC-004", "allowed_paths 条目过多（%d > %d）" % (len(allowed), MAX_ALLOWED_PATHS), "$.allowed_paths", "减少条目")
    for i, pat in enumerate(allowed):
        try:
            validate_path_pattern(pat, "$.allowed_paths[%d]" % i)
        except PluginPermissionError as exc:
            raise ExternalCommandError("NF-EXTC-004", "allowed_paths[%d] 非法：%s" % (i, exc.message), "$.allowed_paths[%d]" % i,
                                       "allowed_paths 只写 root 相对 POSIX 路径/glob（如 tools、inputs/**），禁止绝对路径/盘符/../反斜杠/全盘通配") from exc
    confirmation = doc["confirmation_level"]
    if confirmation not in CONFIRMATION_LEVELS:
        raise ExternalCommandError(code, "confirmation_level 必须是 %s，实际 %r" % ("|".join(CONFIRMATION_LEVELS), confirmation),
                                   "$.confirmation_level", "写 explicit（run 需 --confirm+--reason）或 none")
    order_ids = doc.get("order_ids", [])
    if not isinstance(order_ids, list) or len(order_ids) > MAX_ORDER_IDS:
        raise ExternalCommandError(code, "order_ids 必须是字符串数组（≤%d 项）" % MAX_ORDER_IDS, "$.order_ids", "写关联生产单 id 列表，如 [\"po_demo-0001\"] 或 []")
    seen_orders: set[str] = set()
    for i, oid in enumerate(order_ids):
        if not isinstance(oid, str) or not _ORDER_ID_RE.match(oid):
            raise ExternalCommandError(code, "order_ids[%d] 非法：%r" % (i, oid), "$.order_ids[%d]" % i, "用生产单 id（字母数字开头，只含字母数字 _ . -）")
        if oid in seen_orders:
            raise ExternalCommandError(code, "order_ids 重复：%s" % oid, "$.order_ids[%d]" % i, "删除重复项")
        seen_orders.add(oid)
    if "enabled" in doc:
        if not isinstance(doc["enabled"], bool):
            raise ExternalCommandError(code, "enabled 必须是布尔值", "$.enabled", "manifest 写 enabled=false（或省略）；只能用 enable 命令显式启用")
        if doc["enabled"] is not False:
            raise ExternalCommandError(code, "manifest 不得声明 enabled=true：默认关闭，启用只能走显式 enable（--confirm --reason --by）", "$.enabled",
                                       "把 enabled 写成 false/省略后 save，再 nf external-command enable --id <id> --by <who> --reason <why> --confirm")
    normalized = {"schema": MANIFEST_SCHEMA, "id": cid, "name": name.strip(), "description": description,
                  "argv": list(argv), "cwd": cwd, "stdin_schema": doc["stdin_schema"], "stdout_schema": doc["stdout_schema"],
                  "timeout_ms": timeout_ms, "allowed_paths": list(allowed), "confirmation_level": confirmation,
                  "order_ids": list(order_ids), "enabled": False}
    # cwd 解析后边界：必须在 root 内；非 "." 的 cwd 必须落在 allowed_paths 白名单内。
    root_res = _root_res(root) if root is not None else None
    if root_res is not None:
        cwd_res = (root_res / cwd).resolve()
        try:
            cwd_res.relative_to(root_res)
            inside = True
        except ValueError:
            inside = False
        if not inside:
            raise ExternalCommandError("NF-EXTC-004", "cwd 解析后越出 root（含符号链接逃逸）：%r → %s" % (cwd, cwd_res), "$.cwd",
                                       "cwd 只用 root 内相对目录，不用指向 root 外的符号链接")
        if cwd != "." and not path_allowed(allowed, cwd):
            raise ExternalCommandError("NF-EXTC-004", "cwd %r 不在 allowed_paths %r 白名单内" % (cwd, allowed), "$.cwd",
                                       "把 cwd（或其父目录）加入 allowed_paths，或把 cwd 改到白名单目录内")
    computed = compute_command_digest(normalized)
    if "command_digest" in doc:
        declared = doc["command_digest"]
        if not isinstance(declared, str) or not _HEX64.match(declared):
            raise ExternalCommandError(code, "command_digest 必须是 64 位小写十六进制字符串", "$.command_digest",
                                       "删除 command_digest 让 save 重算，或写 64hex 摘要")
        if declared != computed:
            raise ExternalCommandError("NF-EXTC-003", "command_digest 与复算不符（命令/参数/schema/allowed_paths 被改过）：declared=%s computed=%s" % (declared, computed),
                                       "$.command_digest", "重新 save 生成新摘要，并重新显式 enable（旧启用不继承）；不要手改命令后沿用旧摘要")
    normalized["command_digest"] = computed
    return normalized


def _read_manifest_file(path: Any) -> Any:
    p = Path(str(path)).expanduser()
    try:
        text = p.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ExternalCommandError("NF-EXTC-002", "读不到外部命令清单文件：%s（%s）" % (p, exc), "$.file",
                                   "给存在的 --file <manifest.json>（UTF-8 JSON）") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ExternalCommandError("NF-EXTC-001", "外部命令清单不是合法 JSON：%s" % exc, "$",
                                   "修正 JSON 语法（对象；见 app/schema/external-command/nf-external-command.schema.json）") from exc


def validate_manifest_file(path: Any, root: Any = None) -> dict:
    return validate_manifest(_read_manifest_file(path), root)


def manifest_path(root: Path, cid: str) -> Path:
    return root / COMMANDS_DIR / (cid + ".json")


def state_path(root: Path, cid: str) -> Path:
    return root / STATE_DIR / (cid + ".json")


def runs_dir(root: Path) -> Path:
    return root / RUNS_DIR


def load_manifest(root: Path, cid: Any) -> tuple[dict, Path]:
    cid = validate_command_id(cid, "$.id")
    p = manifest_path(root, cid)
    if not p.is_file():
        raise ExternalCommandError("NF-EXTC-002", "外部命令未声明：id=%r（找不到 %s）" % (cid, p), "$.id",
                                   "先 nf external-command save --file <manifest.json> --root <root> --confirm 声明")
    try:
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ExternalCommandError("NF-EXTC-001", "外部命令清单损坏（读/JSON 失败）：%s（%s）" % (p, exc), "$",
                                   "从备份恢复或重新 save 正确清单；坏清单不静默跳过") from exc
    norm = validate_manifest(raw, root)
    if norm["id"] != cid:
        raise ExternalCommandError("NF-EXTC-001", "清单 id=%r 与文件名 id=%r 不一致" % (norm["id"], cid), "$.id",
                                   "文件名必须是 <id>.json 且与 manifest.id 相同；重新 save")
    return norm, p


# --------------------------------------------------------------------------- save / enable / disable

def save_manifest(root: Any, file: Any) -> dict:
    root_res = _root_res(root)
    raw = _read_manifest_file(file)
    norm = validate_manifest(raw, root_res)
    dest = manifest_path(root_res, norm["id"])
    already = False
    saved = True
    if dest.is_file():
        try:
            existing = json.loads(dest.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            existing = None
        if existing is not None and _canon_bytes(existing) == _canon_bytes(norm):
            already = True
            saved = False
    if saved:
        _atomic_write(dest, _canon_bytes(norm).decode("utf-8"))
    body = {"schema": OPERATION_SCHEMA, "operation": "save", "command_id": norm["id"], "command_digest": norm["command_digest"],
            "saved": saved, "already": already, "path": _rel(dest, root_res), "manifest": norm}
    return body


def _load_state(root: Path, cid: str) -> dict | None:
    p = state_path(root, cid)
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ExternalCommandError("NF-EXTC-003", "启用状态文件损坏（读/JSON 失败）：%s（%s）" % (p, exc), "$.state",
                                   "重新运行 enable --id <id> --by <who> --reason <why> --confirm 生成新状态；坏状态 fail-closed") from exc
    if not isinstance(doc, dict) or doc.get("schema") != STATE_SCHEMA:
        raise ExternalCommandError("NF-EXTC-003", "启用状态文件形状非法（schema 必须 %s）：%s" % (STATE_SCHEMA, p), "$.state",
                                   "重新 enable 生成合法状态；缺省视为 disabled")
    sd = doc.get("state_digest")
    if not isinstance(sd, str) or sd != _digest_excl(doc, ["state_digest"]):
        raise ExternalCommandError("NF-EXTC-003", "启用状态 state_digest 不符（被改）：%s" % p, "$.state",
                                   "重新 enable --confirm --reason --by 生成新状态；被改状态 fail-closed 不放行")
    if doc.get("command_id") != cid or not isinstance(doc.get("enabled"), bool):
        raise ExternalCommandError("NF-EXTC-003", "启用状态 command_id/enabled 非法：%s" % p, "$.state",
                                   "重新 enable 生成合法状态；被改状态 fail-closed 不放行")
    return doc


def _write_state(root: Path, state: dict) -> dict:
    state = dict(state)
    state.pop("state_digest", None)
    state["state_digest"] = _digest_excl(state, ["state_digest"])
    dest = state_path(root, state["command_id"])
    _atomic_write(dest, _canon_bytes(state).decode("utf-8"))
    return state


def _require_write_gate(confirm: bool, reason: Any, by: Any) -> tuple[str, str]:
    if not confirm:
        raise ExternalCommandError("NF-EXTC-010", "enable/disable 是写操作，必须显式 --confirm（缺省零写：不写状态/不读改任何文件）",
                                   "$.confirm", "确认命令 id、argv/cwd/schemas/allowed_paths 后加 --confirm 重跑；缺 --confirm 不写状态")
    if not isinstance(reason, str) or not reason.strip():
        raise ExternalCommandError("NF-EXTC-011", "enable/disable 必须给非空 --reason（记录启用/停用原因），缺省零写",
                                   "$.reason", "加 --reason \"为什么启用/停用该外部命令\" 重跑；缺 --reason 不写状态")
    if not isinstance(by, str) or not by.strip():
        raise ExternalCommandError("NF-EXTC-012", "enable/disable 必须给非空 --by（记录启用/停用人），缺省零写",
                                   "$.by", "加 --by <人名/调用方标签> 重跑；缺 --by 不写状态")
    return by.strip(), reason.strip()


def _operation_feedback(root: Path, operation: str, state: dict, norm: dict, already: bool) -> dict:
    enabled = state.get("enabled") is True
    body = {"schema": OPERATION_SCHEMA, "operation": operation, "command_id": norm["id"], "command_digest": norm["command_digest"],
            "enabled": enabled, "enable_status": "enabled" if enabled else "disabled", "already": already,
            "enabled_by": state.get("enabled_by"), "enabled_at": state.get("enabled_at"), "enable_reason": state.get("enable_reason"),
            "disabled_by": state.get("disabled_by"), "disabled_at": state.get("disabled_at"), "disable_reason": state.get("disable_reason"),
            "state_digest": state["state_digest"], "state": state, "path": _rel(state_path(root, norm["id"]), root)}
    return body


def enable_command(root: Any, cid: Any, *, by: Any = "", reason: Any = "", at: str | None = None, confirm: bool = False) -> dict:
    by_s, reason_s = _require_write_gate(confirm, reason, by)
    root_res = _root_res(root)
    norm, _ = load_manifest(root_res, cid)
    existing = _load_state(root_res, norm["id"])
    atv = at or now_iso()
    already = False
    if (existing is not None and existing.get("enabled") is True and existing.get("command_digest") == norm["command_digest"]
            and existing.get("enabled_by") == by_s and existing.get("enable_reason") == reason_s):
        state = existing
        already = True
    else:
        state = {"schema": STATE_SCHEMA, "command_id": norm["id"], "command_digest": norm["command_digest"], "enabled": True,
                 "enabled_by": by_s, "enabled_at": atv, "enable_reason": reason_s}
        state = _write_state(root_res, state)
    return _operation_feedback(root_res, "enable", state, norm, already)


def disable_command(root: Any, cid: Any, *, by: Any = "", reason: Any = "", at: str | None = None, confirm: bool = False) -> dict:
    by_s, reason_s = _require_write_gate(confirm, reason, by)
    root_res = _root_res(root)
    norm, _ = load_manifest(root_res, cid)
    existing = _load_state(root_res, norm["id"])
    atv = at or now_iso()
    state = {"schema": STATE_SCHEMA, "command_id": norm["id"], "command_digest": norm["command_digest"], "enabled": False,
             "disabled_by": by_s, "disabled_at": atv, "disable_reason": reason_s}
    if existing is not None and existing.get("enabled") is True:
        for k in ("enabled_by", "enabled_at", "enable_reason"):
            if k in existing:
                state[k] = existing[k]
    state = _write_state(root_res, state)
    return _operation_feedback(root_res, "disable", state, norm, False)


def effective_state(root: Path, norm: dict) -> dict:
    state = _load_state(root, norm["id"])
    empty = {"enabled_by": None, "enabled_at": None, "enable_reason": None,
             "disabled_by": None, "disabled_at": None, "disable_reason": None}
    out: dict[str, Any] = {"enabled": False, "enable_status": "disabled", **empty,
                           "state_command_digest": None, "state": state}
    if state is None:
        return out
    out["state_command_digest"] = state.get("command_digest")
    for k in empty:
        if k in state:
            out[k] = state[k]
    if state.get("enabled") is True:
        if state.get("command_digest") == norm["command_digest"]:
            out["enabled"] = True
            out["enable_status"] = "enabled"
        else:
            out["enable_status"] = "command_changed_re_enable_required"
    else:
        out["enable_status"] = "disabled"
    return out


# --------------------------------------------------------------------------- list / show

def _summary(norm: dict, eff: dict, root: Path, path: Path) -> dict:
    return {"id": norm["id"], "name": norm["name"], "description": norm["description"], "argv": norm["argv"],
            "cwd": norm["cwd"], "timeout_ms": norm["timeout_ms"], "allowed_paths": norm["allowed_paths"],
            "confirmation_level": norm["confirmation_level"], "order_ids": norm["order_ids"],
            "enabled": eff["enabled"], "enable_status": eff["enable_status"],
            "enabled_by": eff["enabled_by"], "enabled_at": eff["enabled_at"], "enable_reason": eff["enable_reason"],
            "disabled_by": eff["disabled_by"], "disabled_at": eff["disabled_at"], "disable_reason": eff["disable_reason"],
            "state_command_digest": eff["state_command_digest"], "command_digest": norm["command_digest"],
            "path": _rel(path, root)}


def list_commands(root: Any, order_id: str | None = None) -> dict:
    root_res = _root_res(root)
    if order_id is not None and (not isinstance(order_id, str) or not _ORDER_ID_RE.match(order_id)):
        raise ExternalCommandError("NF-EXTC-050", "order_id 非法：%r" % (order_id,), "$.order_id",
                                   "用生产单 id（字母数字开头，只含字母数字 _ . -）")
    commands: list[dict] = []
    invalid: list[dict] = []
    cdir = root_res / COMMANDS_DIR
    files = sorted(cdir.glob("*.json"), key=lambda p: p.name) if cdir.is_dir() else []
    for f in files:
        try:
            raw = json.loads(f.read_text(encoding="utf-8-sig"))
            norm = validate_manifest(raw, root_res)
            if norm["id"] != f.stem:
                raise ExternalCommandError("NF-EXTC-001", "清单 id=%r 与文件名 id=%r 不一致" % (norm["id"], f.stem), "$.id",
                                           "文件名必须是 <id>.json 且与 manifest.id 相同；重新 save")
            eff = effective_state(root_res, norm)
            if order_id is not None and order_id not in norm["order_ids"]:
                continue
            commands.append(_summary(norm, eff, root_res, f))
        except ExternalCommandError as exc:
            invalid.append({"file": f.name, "error": {"code": exc.code, "path": exc.path, "message": exc.message, "fix": exc.fix}})
        except (OSError, ValueError) as exc:
            invalid.append({"file": f.name, "error": {"code": "NF-EXTC-001", "path": "$", "message": "清单读取/JSON 失败：%s" % exc,
                                                       "fix": "从备份恢复或重新 save 正确清单；坏清单不静默跳过"}})
    body: dict[str, Any] = {"schema": LIST_SCHEMA, "root": str(root_res), "filter": {"order_id": order_id},
                           "count": len(commands), "valid_count": len(commands), "invalid_count": len(invalid),
                           "commands": commands, "invalid": invalid}
    body["list_digest"] = _digest_excl(body, ["list_digest"])
    return body


def show_command(root: Any, cid: Any) -> dict:
    root_res = _root_res(root)
    norm, mpath = load_manifest(root_res, cid)
    eff = effective_state(root_res, norm)
    body: dict[str, Any] = {"schema": SHOW_SCHEMA, "command_id": norm["id"], "command_digest": norm["command_digest"],
                           "manifest": norm, "command_path": _rel(mpath, root_res),
                           "enabled": eff["enabled"], "enable_status": eff["enable_status"],
                           "enabled_by": eff["enabled_by"], "enabled_at": eff["enabled_at"], "enable_reason": eff["enable_reason"],
                           "disabled_by": eff["disabled_by"], "disabled_at": eff["disabled_at"], "disable_reason": eff["disable_reason"],
                           "state_command_digest": eff["state_command_digest"], "state": eff["state"]}
    body["show_digest"] = _digest_excl(body, ["show_digest"])
    return body


def order_view(root: Any, order_id: str) -> dict:
    """只读派生视图：把 order_ids 关联到该生产单的外部命令列出来（不改生产单 json）。"""
    lst = list_commands(root, order_id=order_id)
    commands = [{k: c[k] for k in ("id", "name", "enabled", "enable_status", "enabled_by", "enabled_at",
                                   "enable_reason", "confirmation_level", "order_ids", "command_digest", "timeout_ms")}
                for c in lst["commands"]]
    body: dict[str, Any] = {"schema": ORDER_VIEW_SCHEMA, "order_id": order_id, "count": len(commands), "commands": commands}
    body["view_digest"] = _digest_excl(body, ["view_digest"])
    return body


# --------------------------------------------------------------------------- run

def _error_obj(code: str, message: str, path: str, fix: str) -> dict:
    return {"code": code, "message": message, "path": path, "fix": fix}


def _record_and_digest(root: Path, rec: dict) -> dict:
    rd = _digest_excl(rec, ["run_id", "run_digest"])
    rec["run_id"] = "ecr_" + rd[:16]
    rec["run_digest"] = rd
    dest = runs_dir(root) / (rec["run_id"] + ".json")
    _atomic_write(dest, json.dumps(rec, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return rec


def run_command(root: Any, cid: Any, stdin_value: Any = None, path_args: list[str] | None = None, *,
                confirm: bool = False, reason: Any = "", by: Any = "", at: str | None = None) -> dict:
    """受控运行：预检全部通过才 spawn；真实 spawn 的成败都写 run 记录并回带完整结果。"""
    root_res = _root_res(root)
    norm, mpath = load_manifest(root_res, cid)
    eff = effective_state(root_res, norm)
    if not eff["enabled"]:
        status = eff["enable_status"]
        extra = "（命令/参数/schema 改过，旧启用已失效，须重新 enable）" if status == "command_changed_re_enable_required" else "（默认 disabled，须显式 enable）"
        raise ExternalCommandError("NF-EXTC-020", "外部命令 %s 当前不可运行：enable_status=%s%s" % (norm["id"], status, extra),
                                   "$.enabled", "显式启用：nf external-command enable --id %s --by <who> --reason <why> --confirm；"
                                   "若改过 argv/cwd/schema/timeout/allowed_paths/confirmation_level 须重新 enable" % norm["id"])
    reason_s = reason.strip() if isinstance(reason, str) else ""
    by_s = by.strip() if isinstance(by, str) and by.strip() else "cli"
    if norm["confirmation_level"] == "explicit":
        if not confirm:
            raise ExternalCommandError("NF-EXTC-021", "外部命令 %s 的 confirmation_level=explicit，run 必须显式 --confirm（未 spawn、零写）" % norm["id"],
                                       "$.confirm", "核对命令与 stdin 后加 --confirm --reason <原因> 重跑；缺 --confirm 不启动子进程")
        if not reason_s:
            raise ExternalCommandError("NF-EXTC-022", "外部命令 %s 的 confirmation_level=explicit，run 必须给非空 --reason（未 spawn、零写）" % norm["id"],
                                       "$.reason", "加 --reason \"本次运行目的\" 与 --confirm 重跑；缺 --reason 不启动子进程")
    # stdin JSON schema 预检（未过：零 spawn 零写）
    stdin_errs = _schema_errors(norm["stdin_schema"], stdin_value)
    if stdin_errs:
        first = stdin_errs[0]
        more = ("；其余 %d 处：%s" % (len(stdin_errs) - 1, ", ".join(e["path"] for e in stdin_errs[1:4]))) if len(stdin_errs) > 1 else ""
        raise ExternalCommandError("NF-EXTC-024", "stdin 不符合 stdin_schema：%s%s" % (first["message"], more), first["path"],
                                   "按 stdin_schema 修正输入（首错位置 %s：%s）；未 spawn 子进程" % (first["path"], first["message"]))
    # --path 参数边界：先静态拒 traversal/绝对/盘符，再 canonicalize 拒越 root / 不在 allowed_paths（未过：零 spawn 零写）
    paths = list(path_args or [])
    canonical_paths: list[str] = []
    for i, raw in enumerate(paths):
        ppath = "$.paths[%d]" % i
        try:
            _check_rel_path(raw, ppath, "path 参数", "NF-EXTC-030", allow_dot=False)
        except ExternalCommandError as exc:
            raise ExternalCommandError(exc.code, exc.message, exc.path, exc.fix + "；已拒绝，未 spawn") from exc
        cand = (root_res / raw).resolve()
        try:
            rel_canon = cand.relative_to(root_res).as_posix()
        except ValueError as exc:
            raise ExternalCommandError("NF-EXTC-030", "path 参数解析后越出 root（符号链接/绝对越界）：%r → %s" % (raw, cand), ppath,
                                       "只用 root 内相对 POSIX 路径，禁止 ..、绝对路径、盘符、指向 root 外的链接；已拒绝，未 spawn") from exc
        if not path_allowed(norm["allowed_paths"], rel_canon):
            raise ExternalCommandError("NF-EXTC-031", "path 参数 %r（canonical %s）不在 allowed_paths %r 内" % (raw, rel_canon, norm["allowed_paths"]), ppath,
                                       "改传 allowed_paths 白名单内的路径（如 %s），或修改 manifest.allowed_paths 后重新 save+enable；已拒绝，未 spawn" % (norm["allowed_paths"][:2] or ["<先声明 allowed_paths>"]))
        canonical_paths.append(rel_canon)
    # cwd 运行时边界
    cwd_res = (root_res / norm["cwd"]).resolve()
    try:
        cwd_rel = cwd_res.relative_to(root_res).as_posix()
    except ValueError as exc:
        raise ExternalCommandError("NF-EXTC-032", "cwd 解析后越出 root：%r → %s" % (norm["cwd"], cwd_res), "$.cwd",
                                   "cwd 只允许 root 内目录；已拒绝，未 spawn") from exc
    if not cwd_res.is_dir():
        raise ExternalCommandError("NF-EXTC-032", "cwd 不存在或不是目录：%s（root 相对 %r）" % (cwd_res, norm["cwd"]), "$.cwd",
                                   "在 root 内创建该目录，或修正 manifest.cwd 后重新 save+enable；已拒绝，未 spawn")
    if norm["cwd"] != "." and not path_allowed(norm["allowed_paths"], cwd_rel):
        raise ExternalCommandError("NF-EXTC-032", "cwd %r 解析后（%s）不在 allowed_paths %r 内" % (norm["cwd"], cwd_rel, norm["allowed_paths"]), "$.cwd",
                                   "把 cwd 加入 allowed_paths 或改用白名单内 cwd，重新 save+enable；已拒绝，未 spawn")
    # 可执行文件解析：argv[0] 裸命令名 → PATH 查找
    exe = shutil.which(norm["argv"][0])
    if exe is None:
        raise ExternalCommandError("NF-EXTC-040", "找不到可执行文件：argv[0]=%r 不在 PATH" % norm["argv"][0], "$.argv[0]",
                                   "安装该命令或把其目录加入 PATH；manifest.argv[0] 只写裸命令名（不含路径分隔符），未 spawn")
    argv = list(norm["argv"])
    stdin_bytes = json.dumps(stdin_value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    started_at = at or now_iso()
    started = time.perf_counter()
    timed_out = False
    try:
        proc = subprocess.Popen(argv, cwd=str(cwd_res), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False)
    except OSError as exc:
        raise ExternalCommandError("NF-EXTC-041", "启动外部命令失败：argv=%r cwd=%s（%s: %s）" % (argv, cwd_rel, type(exc).__name__, exc),
                                   "$.argv", "检查 argv/可执行权限/cwd；未 spawn 成功，无 run 记录") from exc
    try:
        stdout_b, stderr_b = proc.communicate(input=stdin_bytes, timeout=norm["timeout_ms"] / 1000.0)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            proc.kill()
        except OSError:
            pass
        stdout_b, stderr_b = proc.communicate()
    duration_ms = int(round((time.perf_counter() - started) * 1000))
    stdout_text = stdout_b.decode("utf-8", errors="replace")
    stderr_text = stderr_b.decode("utf-8", errors="replace")
    exit_code = None if timed_out else proc.returncode
    rec: dict[str, Any] = {
        "schema": RUN_SCHEMA, "command_id": norm["id"], "command_digest": norm["command_digest"],
        "argv": argv, "cwd": norm["cwd"], "paths": canonical_paths, "confirmation_level": norm["confirmation_level"],
        "confirmed": bool(confirm), "confirmation_reason": reason_s if norm["confirmation_level"] == "explicit" else (reason_s or ""),
        "by": by_s, "started_at": started_at, "duration_ms": duration_ms, "timeout_ms": norm["timeout_ms"],
        "exit_code": exit_code, "timed_out": timed_out, "ok": False, "status": "failed", "output": None, "error": None,
        "stdin_digest": sha256_hex(stdin_bytes), "stdout_digest": sha256_hex(stdout_b), "stderr_digest": sha256_hex(stderr_b),
        "stdout_bytes": len(stdout_b), "stderr_bytes": len(stderr_b), "stdout_excerpt": _clamp(stdout_text, 300), "stderr_excerpt": _clamp(stderr_text),
    }
    err: dict | None = None
    if timed_out:
        rec["status"] = "timeout"
        err = _error_obj("NF-EXTC-045", "外部命令超时：id=%s timeout_ms=%d elapsed_ms=%d，已 kill 子进程" % (norm["id"], norm["timeout_ms"], duration_ms),
                         "$.timeout_ms", "增大 manifest.timeout_ms（重新 save+enable）或优化命令；超时后 stdout/stderr 可能不完整")
    elif exit_code != 0:
        rec["status"] = "nonzero_exit"
        err = _error_obj("NF-EXTC-042", "外部命令非零退出：id=%s exit=%s；stderr: %s" % (norm["id"], exit_code, _clamp(stderr_text, 200) or "(空)"),
                         "$.exit_code", "按 exit_code 与 result.stderr_excerpt 排查命令；修正输入/命令后在 allowed_paths 内重试")
    else:
        try:
            parsed = json.loads(stdout_text)
        except (ValueError, TypeError) as exc:
            rec["status"] = "bad_stdout_json"
            err = _error_obj("NF-EXTC-043", "stdout 不是合法 JSON：%s；stdout_excerpt=%r（stdout_digest=%s）" % (exc, _clamp(stdout_text, 120), rec["stdout_digest"]),
                             "$.stdout", "让命令只向 stdout 输出单个 UTF-8 JSON 值（诊断写 stderr）；stdout 不得混入日志文本")
        else:
            out_errs = _schema_errors(norm["stdout_schema"], parsed)
            if out_errs:
                first = out_errs[0]
                more = ("；其余 %d 处：%s" % (len(out_errs) - 1, ", ".join(e["path"] for e in out_errs[1:4]))) if len(out_errs) > 1 else ""
                rec["status"] = "output_schema_invalid"
                rec["output"] = parsed
                err = _error_obj("NF-EXTC-044", "stdout 不符合 stdout_schema：%s%s（stdout_digest=%s）" % (first["message"], more, rec["stdout_digest"]),
                                 first["path"], "按 path 修正命令输出使其满足 stdout_schema（首错位置 %s：%s）" % (first["path"], first["message"]))
            else:
                rec["ok"] = True
                rec["status"] = "succeeded"
                rec["output"] = parsed
    if err is not None:
        rec["error"] = err
    rec = _record_and_digest(root_res, rec)
    if err is not None:
        raise ExternalCommandError(err["code"], err["message"], path=err["path"], fix=err["fix"], result=rec)
    return rec

