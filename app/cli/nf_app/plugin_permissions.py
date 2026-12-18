"""V6-66 插件权限清单（nf-plugin-manifest/1）：声明 → 校验 → 统一 guard → append-only 审计。

纯 Python 标准库实现（不新增 Rust op / registry entry / MCP 工具 / Studio 页）。
- manifest：<root>/plugins/<id>.json；闭合字段；permissions 缺省 = 四类全 []（默认全拒）。
- 权限：read/write 为 root 相对路径 glob（禁盘符/绝对/traversal/全盘通配 '*'）；exec 为精确
  command + 精确 args（缺省 args 等价 []；目标必须是 argv 数组，绝不经过 shell 解析）；
  network 为精确 host:port（小写宿主，1..65535 端口，无通配/子域规则）。
- guard：check_permission() 每次判定（allow/deny）都 append 一条链式审计记录；
  allow 也有 matched_rule；deny 带 reason_code / reason / fix / 需要的权限 / 请求 target。
- 审计：<root>/plugin-audit/events.jsonl；seq 连续、prev_digest 链接、record_digest 可复算；
  被改/断链/坏记录 fail-closed（verify 报 issues；check 不写入且不判 allow）。
- digest：manifest_digest = sha256(canonical(归一化后 manifest 去掉 manifest_digest))。
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, canonical_text, digest, digest_excluding

MANIFEST_SCHEMA = "nf-plugin-manifest/1"
DECISION_SCHEMA = "nf-plugin-permission-decision/1"
AUDIT_RECORD_SCHEMA = "nf-plugin-audit-record/1"
AUDIT_VERIFY_SCHEMA = "nf-plugin-audit-verify/1"
AUDIT_LIST_SCHEMA = "nf-plugin-audit-list/1"
LIST_SCHEMA = "nf-plugin-permission-list/1"
SHOW_SCHEMA = "nf-plugin-permission-show/1"
VALIDATE_SCHEMA = "nf-plugin-permission-validate/1"
SAVE_SCHEMA = "nf-plugin-permission-save/1"

ACTIONS = ("read", "write", "exec", "network")
PERMISSION_KEYS = ("read", "write", "exec", "network")
DEFAULT_POLICY = "deny_by_default"
TOP_KEYS = ("schema", "id", "name", "version", "kind", "description", "permissions", "default_policy", "manifest_digest")
REQUIRED_TOP = ("schema", "id", "name", "version", "default_policy")
EXEC_RULE_KEYS = ("command", "args")
GENESIS = "0" * 64
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_PATTERN_LEN = 512
MAX_TARGET_LEN = 4096
MAX_ARGV = 64
MAX_ARG_LEN = 1024
MAX_ARGV_TEXT = 8192

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
_KIND_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_SEMVER_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
_COMMAND_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.+/-]*$")
_RESERVED_DEVICE = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_AUDIT_RECORD_KEYS = {
    "schema", "seq", "prev_digest", "plugin", "plugin_id", "manifest_digest", "action", "target",
    "target_argv", "decision", "matched_rule", "reason_code", "reason", "fix", "by", "at",
    "decision_digest", "record_digest",
}


class PluginPermissionError(Exception):
    """插件权限域失败：登记错误码 + 消息 + 位置(path) + 修复建议(fix) + 可选结果(result)。"""

    def __init__(self, code: str, message: str, path: str = "$", fix: str = "", result: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path
        self.fix = fix or "按 nf plugin-permissions --help 与 app/schema/plugin-permissions/ 下的 schema 修正"
        self.result = result


# --------------------------------------------------------------------------- 时间 / 小工具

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


def _hidden_extra(obj: dict, allowed: Any, path: str, what: str, code: str = "NF-PLGM-001") -> None:
    extra = sorted(set(obj) - set(allowed))
    if extra:
        raise PluginPermissionError(code, "%s 含未知字段：%s" % (what, ", ".join(extra)), path + "." + extra[0],
                                    "删除未知字段（闭合清单 schema，additionalProperties=false）")


def _root(root: Any) -> Path:
    try:
        return Path(root).expanduser().resolve()
    except OSError as exc:
        raise PluginPermissionError("NF-PLGM-002", "数据根不可解析：%r（%s）" % (root, exc), "$",
                                    "给存在的 --root 目录") from exc


def validate_plugin_id(plugin_id: Any, path: str = "$.id") -> str:
    if not isinstance(plugin_id, str) or not _ID_RE.match(plugin_id) or plugin_id.lower() in _RESERVED_DEVICE:
        raise PluginPermissionError("NF-PLGM-001", "插件 id 非法：%r（要求 ^[a-z0-9][a-z0-9_.-]{0,63}$，且不是保留设备名）" % (plugin_id,),
                                    path, "id 用小写字母/数字开头，只含小写字母、数字、_ . -（不超过 64 字符）")
    return plugin_id


# --------------------------------------------------------------------------- 权限 pattern 校验 / 匹配

def validate_path_pattern(pattern: Any, path: str) -> str:
    if not isinstance(pattern, str):
        raise PluginPermissionError("NF-PLGM-004", "路径权限 pattern 必须是字符串，实际 %r" % (pattern,), path,
                                    "写成 root 相对 glob，如 inputs/** 或 outputs/report.md")
    if pattern == "" or len(pattern) > MAX_PATTERN_LEN:
        raise PluginPermissionError("NF-PLGM-004", "路径权限 pattern 为空或超过 %d 字符" % MAX_PATTERN_LEN, path,
                                    "写成 1..%d 字符的相对路径/glob" % MAX_PATTERN_LEN)
    if _CTRL_RE.search(pattern):
        raise PluginPermissionError("NF-PLGM-004", "路径权限 pattern 含控制字符：%r" % pattern, path, "删除控制字符")
    if "\\" in pattern:
        raise PluginPermissionError("NF-PLGM-004", "路径权限 pattern 不允许反斜杠（只允许 POSIX /）：%r" % pattern, path,
                                    "改用 / 分隔的相对路径")
    if pattern.startswith("/") or _DRIVE_RE.match(pattern) or pattern.startswith("//"):
        raise PluginPermissionError("NF-PLGM-004", "路径权限 pattern 不允许绝对路径/盘符：%r" % pattern, path,
                                    "改成 root 相对路径，如 inputs/**")
    if any(ch in pattern for ch in '<>:"|'):
        raise PluginPermissionError("NF-PLGM-004", "路径权限 pattern 含非法字符（<>:\"|）：%r" % pattern, path,
                                    "删除非法字符，使用常规相对路径")
    parts = pattern.split("/")
    if any(part == "" for part in parts):
        raise PluginPermissionError("NF-PLGM-004", "路径权限 pattern 含空段（前导/尾随/连续斜杠）：%r" % pattern, path,
                                    "删除多余斜杠，如 inputs/**")
    if any(part == ".." for part in parts):
        raise PluginPermissionError("NF-PLGM-004", "路径权限 pattern 不允许 traversal（..）：%r" % pattern, path,
                                    "删除 .. 段；只声明 root 内相对路径")
    if all(set(seg) <= set("*?") for seg in parts):
        raise PluginPermissionError("NF-PLGM-004", "路径权限 pattern 不允许全盘通配（'*'/'**' 等覆盖整个 root）：%r" % pattern, path,
                                    "收窄到具体目录，如 inputs/**；不允许 '*'、'**'、'*/*' 这类全盘规则")
    for part in parts:
        if part.split(".")[0].upper() in _RESERVED_DEVICE:
            raise PluginPermissionError("NF-PLGM-004", "路径权限 pattern 含 Windows 保留设备名：%r" % part, path,
                                        "改名，避免 CON/PRN/AUX/NUL/COM1..9/LPT1..9")
    return pattern


def _segment_regex(seg: str) -> str:
    out = ""
    for ch in seg:
        if ch == "*":
            out += "[^/]*"
        elif ch == "?":
            out += "[^/]"
        else:
            out += re.escape(ch)
    return out


def _compile_pattern(pattern: str) -> re.Pattern:
    flags = re.IGNORECASE if os.name == "nt" else 0
    parts = pattern.split("/")
    reg = ""
    for i, seg in enumerate(parts):
        last = i == len(parts) - 1
        if seg == "**":
            if last:
                reg += ".*"
            else:
                reg += "(?:[^/]+/)*"
        else:
            reg += _segment_regex(seg)
            if not last:
                reg += "/"
    return re.compile("^" + reg + "$", flags)


def path_matches(pattern: str, rel: str) -> bool:
    return _compile_pattern(pattern).match(rel) is not None


def _parse_host_port(text: Any) -> str | None:
    """严格 host:port → 归一化 host 小写 + 去前导零端口；非法返回 None。支持 [IPv6]:port。"""
    if not isinstance(text, str) or not text or len(text) > 300 or _CTRL_RE.search(text) or any(ch.isspace() for ch in text):
        return None
    m = re.match(r"^\[([0-9A-Fa-f:]+)\]:([0-9]{1,5})$", text)
    if m:
        try:
            host = str(ipaddress.IPv6Address(m.group(1))).lower()
        except ValueError:
            return None
        port = int(m.group(2))
        if not 1 <= port <= 65535:
            return None
        return "[%s]:%d" % (host, port)
    m = re.match(r"^([A-Za-z0-9.-]+):([0-9]{1,5})$", text)
    if not m:
        return None
    host = m.group(1).lower()
    if host.startswith(".") or host.endswith(".") or ".." in host or len(host) > 253:
        return None
    for label in host.split("."):
        if not re.match(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$", label):
            return None
    port = int(m.group(2))
    if not 1 <= port <= 65535:
        return None
    return "%s:%d" % (host, port)


# --------------------------------------------------------------------------- manifest 校验 / 归一化

def compute_manifest_digest(normalized_body: dict) -> str:
    """manifest_digest = sha256(canonical(归一化清单去掉 manifest_digest))。"""
    return digest_excluding(normalized_body, ["manifest_digest"])


def _validate_body(doc: Any) -> dict:
    if not isinstance(doc, dict):
        raise PluginPermissionError("NF-PLGM-001", "manifest 顶层必须是 JSON 对象，实际 %s" % type(doc).__name__, "$",
                                    "按 nf-plugin-manifest/1 写成闭合对象")
    _hidden_extra(doc, TOP_KEYS, "$", "manifest")
    for key in REQUIRED_TOP:
        if key not in doc:
            raise PluginPermissionError("NF-PLGM-001", "manifest 缺少必填字段：%s" % key, "$." + key,
                                        "补上 %s（schema/id/name/version/default_policy 必填；permissions 可缺省=全拒）" % key)
    if doc["schema"] != MANIFEST_SCHEMA:
        raise PluginPermissionError("NF-PLGM-001", "schema 必须为 %s，实际 %r" % (MANIFEST_SCHEMA, doc["schema"]), "$.schema",
                                    "写成 \"schema\": \"%s\"" % MANIFEST_SCHEMA)
    plugin_id = doc["id"]
    if not isinstance(plugin_id, str) or not _ID_RE.match(plugin_id) or plugin_id.lower() in _RESERVED_DEVICE:
        raise PluginPermissionError("NF-PLGM-001", "id 非法：%r（要求 ^[a-z0-9][a-z0-9_.-]{0,63}$）" % (plugin_id,), "$.id",
                                    "id 用小写字母/数字开头，只含小写字母、数字、_ . -")
    name = doc["name"]
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise PluginPermissionError("NF-PLGM-001", "name 必须是非空字符串（≤200 字符）", "$.name", "填写插件名称")
    version = doc["version"]
    if not isinstance(version, str) or not _SEMVER_RE.match(version):
        raise PluginPermissionError("NF-PLGM-001", "version 必须是严格 SemVer 2.0.0（MAJOR.MINOR.PATCH[-pre][+build]）：%r" % (version,),
                                    "$.version", "写成如 1.0.0")
    if doc["default_policy"] != DEFAULT_POLICY:
        raise PluginPermissionError("NF-PLGM-001", "default_policy 必须为 %s（不接受默认允许）：%r" % (DEFAULT_POLICY, doc["default_policy"]),
                                    "$.default_policy", "写成 \"default_policy\": \"deny_by_default\"")
    out: dict = {"schema": MANIFEST_SCHEMA, "id": plugin_id, "name": name, "version": version, "default_policy": DEFAULT_POLICY}
    if "kind" in doc:
        kind = doc["kind"]
        if not isinstance(kind, str) or not _KIND_RE.match(kind):
            raise PluginPermissionError("NF-PLGM-001", "kind 非法：%r（要求 ^[a-z][a-z0-9_-]{0,31}$）" % (kind,), "$.kind",
                                        "省略 kind 或写成小写字母开头的短标识（如 tool/plugin）")
        out["kind"] = kind
    if "description" in doc:
        desc = doc["description"]
        if not isinstance(desc, str) or len(desc) > 2000:
            raise PluginPermissionError("NF-PLGM-001", "description 必须是不超过 2000 字符的字符串", "$.description", "缩短或删除 description")
        out["description"] = desc
    perms = doc.get("permissions", {})
    if not isinstance(perms, dict):
        raise PluginPermissionError("NF-PLGM-001", "permissions 必须是对象（缺省等价于四类权限全空）", "$.permissions",
                                    "写成 {read:[],write:[],exec:[],network:[]}，或省略 permissions = 全拒")
    extra = sorted(set(perms) - set(PERMISSION_KEYS))
    if extra:
        raise PluginPermissionError("NF-PLGM-001", "permissions 含未知权限类别：%s" % ", ".join(extra), "$.permissions." + extra[0],
                                    "只允许 read / write / exec / network 四类；未知权限不静默忽略")
    norm: dict = {}
    for cat in ("read", "write"):
        raw = perms.get(cat, [])
        if not isinstance(raw, list):
            raise PluginPermissionError("NF-PLGM-001", "permissions.%s 必须是字符串数组" % cat, "$.permissions." + cat,
                                        "写成路径/glob 字符串数组，如 [\"inputs/**\"]；无权限写 []")
        items = []
        for i, pat in enumerate(raw):
            items.append(validate_path_pattern(pat, "$.permissions.%s[%d]" % (cat, i)))
        norm[cat] = items
    raw_exec = perms.get("exec", [])
    if not isinstance(raw_exec, list):
        raise PluginPermissionError("NF-PLGM-001", "permissions.exec 必须是规则对象数组（{command,args?}）", "$.permissions.exec",
                                    "写成 [{\"command\":\"python\",\"args\":[\"tools/x.py\"]}]；无 exec 权限写 []")
    exec_rules = []
    for i, rule in enumerate(raw_exec):
        p = "$.permissions.exec[%d]" % i
        if not isinstance(rule, dict):
            raise PluginPermissionError("NF-PLGM-001", "exec 规则必须是对象 {command,args?}", p, "写成 {\"command\":\"python\",\"args\":[\"tools/x.py\"]}")
        extra = sorted(set(rule) - set(EXEC_RULE_KEYS))
        if extra:
            raise PluginPermissionError("NF-PLGM-001", "exec 规则含未知字段：%s（不支持 max_args/shell 等扩展）" % ", ".join(extra), p + "." + extra[0],
                                        "只允许 command 与可选 args；精确命令+精确参数（args 缺省等价 []）")
        if "command" not in rule:
            raise PluginPermissionError("NF-PLGM-001", "exec 规则缺少 command", p + ".command", "补上精确可执行命令 token")
        cmd = rule["command"]
        if not isinstance(cmd, str) or not cmd or len(cmd) > 200 or not _COMMAND_RE.match(cmd):
            raise PluginPermissionError("NF-PLGM-004", "exec rule.command 非法：%r（不允许空白/shell 元字符/通配）" % (cmd,), p + ".command",
                                        "只写精确命令 token，如 python 或 tools/x.exe；不写 shell 字符串、不写 *")
        args = rule.get("args", [])
        if not isinstance(args, list):
            raise PluginPermissionError("NF-PLGM-001", "exec rule.args 必须是字符串数组", p + ".args", "写成精确参数数组；无参数写 [] 或省略")
        if len(args) > MAX_ARGV:
            raise PluginPermissionError("NF-PLGM-001", "exec rule.args 超过 %d 项" % MAX_ARGV, p + ".args", "减少参数个数")
        for j, arg in enumerate(args):
            if not isinstance(arg, str) or len(arg) > MAX_ARG_LEN or "\x00" in arg:
                raise PluginPermissionError("NF-PLGM-001", "exec rule.args[%d] 必须是不含 NUL、≤%d 字符的字符串" % (j, MAX_ARG_LEN),
                                            "%s.args[%d]" % (p, j), "参数按 argv 精确字面量书写")
        if len(json.dumps([cmd] + args, ensure_ascii=False)) > MAX_ARGV_TEXT:
            raise PluginPermissionError("NF-PLGM-001", "exec 规则 argv 过长", p, "缩短命令/参数")
        exec_rules.append({"command": cmd, "args": list(args)})
    norm["exec"] = exec_rules
    raw_net = perms.get("network", [])
    if not isinstance(raw_net, list):
        raise PluginPermissionError("NF-PLGM-001", "permissions.network 必须是 host:port 字符串数组", "$.permissions.network",
                                    "写成 [\"127.0.0.1:11434\"]；无网络权限写 []")
    net_rules = []
    for i, item in enumerate(raw_net):
        p = "$.permissions.network[%d]" % i
        canon = _parse_host_port(item)
        if canon is None:
            raise PluginPermissionError("NF-PLGM-004", "network 规则非法：%r（要求精确 host:port，端口 1..65535，禁止 * / 子域通配 / URL scheme）" % (item,), p,
                                        "写成精确 host:port，如 127.0.0.1:11434 或 api.example.com:443")
        net_rules.append(canon)
    norm["network"] = net_rules
    out["permissions"] = norm
    if "manifest_digest" in doc:
        md = doc["manifest_digest"]
        if not isinstance(md, str) or not _HEX64.match(md):
            raise PluginPermissionError("NF-PLGM-001", "manifest_digest 必须是 64 位小写 hex 字符串", "$.manifest_digest",
                                        "用 seal_manifest/save 重新计算 manifest_digest")
    return out


def seal_manifest(doc: Any) -> dict:
    """校验 + 归一化（缺省 permissions 展开为四类 []；exec.args 缺省 []）+ 计算/核对 digest。"""
    body = _validate_body(doc)
    expected = compute_manifest_digest(body)
    if "manifest_digest" in doc and doc["manifest_digest"] != expected:
        raise PluginPermissionError("NF-PLGM-003", "manifest_digest 不符：声明 %s，复算 %s（清单被改或摘要过期）" % (doc["manifest_digest"], expected),
                                    "$.manifest_digest", "用 nf plugin-permissions validate/save 复算摘要并重新 seal；不要手改已声明摘要的清单")
    sealed = dict(body)
    sealed["manifest_digest"] = expected
    return sealed


def validate_manifest(doc: Any) -> dict:
    """严格校验已声明 digest 的清单；返回归一化 manifest（permissions 四类显式，exec args 显式）。"""
    body = _validate_body(doc)
    if "manifest_digest" not in doc:
        raise PluginPermissionError("NF-PLGM-001", "manifest 缺少必填字段：manifest_digest", "$.manifest_digest",
                                    "用 nf plugin-permissions save --file <manifest> --root <root> --confirm 计算并写入 digest")
    expected = compute_manifest_digest(body)
    if doc["manifest_digest"] != expected:
        raise PluginPermissionError("NF-PLGM-003", "manifest_digest 不符：声明 %s，复算 %s（清单被改或摘要过期）" % (doc["manifest_digest"], expected),
                                    "$.manifest_digest", "用 nf plugin-permissions validate/save 复算摘要并重新 seal；不要手改已声明摘要的清单")
    out = dict(body)
    out["manifest_digest"] = expected
    return out


# --------------------------------------------------------------------------- 路径 canonicalize

class _TargetDenied(Exception):
    def __init__(self, code: str, reason: str, fix: str):
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.fix = fix


def canonicalize_target(root: Path, target: Any) -> str:
    """把 read/write 目标归一化为 root 内相对 POSIX 路径；越界/traversal/目录/非普通文件拒绝。"""
    if not isinstance(target, str) or target == "" or len(target) > MAX_TARGET_LEN:
        raise _TargetDenied("invalid_target", "路径目标必须是非空字符串（≤%d 字符）" % MAX_TARGET_LEN, "传入 root 内文件路径（相对或 root 内绝对路径）")
    if _CTRL_RE.search(target):
        raise _TargetDenied("invalid_target", "路径目标含控制字符", "删除控制字符，传入普通文件路径")
    seps = target.replace("\\", "/")
    if any(part == ".." for part in seps.split("/")):
        raise _TargetDenied("path_traversal", "路径目标含 .. traversal 段，一律拒绝：%s" % target,
                            "改用 root 内规范相对路径（不要包含 ..）；把目标放进清单声明的目录再请求")
    if target.endswith("/") or target.endswith("\\"):
        raise _TargetDenied("target_is_directory", "路径目标以分隔符结尾（目录目标），只允许普通文件：%s" % target,
                            "传入具体文件路径，而不是目录")
    root = root.resolve()
    try:
        absolute = bool(os.path.isabs(target)) or bool(_DRIVE_RE.match(target)) or target.startswith("\\\\")
        joined = Path(target) if absolute else (root / target)
        resolved = joined.resolve(strict=False)
    except (OSError, ValueError) as exc:
        raise _TargetDenied("invalid_target", "路径目标无法 canonicalize：%s（%s）" % (target, exc), "改用合法 root 内相对文件路径") from exc
    if resolved != root and root not in resolved.parents:
        raise _TargetDenied("outside_root", "路径目标 canonicalize 后越出数据根 root：%s" % target,
                            "目标必须在 --root 内；越界/绝对外部路径一律拒绝")
    rel = resolved.relative_to(root).as_posix()
    if rel == "" or rel == ".":
        raise _TargetDenied("target_is_directory", "路径目标是数据根目录本身，只允许普通文件：%s" % target,
                            "传入 root 内的具体文件路径")
    if resolved.exists():
        if resolved.is_dir():
            raise _TargetDenied("target_is_directory", "路径目标是目录（%s），只允许普通文件：%s" % (rel, target),
                                "传入目录内的具体文件路径，并在清单中声明对应文件 glob")
        if not resolved.is_file():
            raise _TargetDenied("not_regular_file", "路径目标不是普通文件（%s）：%s" % (rel, target), "只访问普通文件")
    return rel


# --------------------------------------------------------------------------- argv 归一化

def _normalize_argv(target: Any) -> list[str] | None:
    raw: Any = target
    if isinstance(target, str):
        try:
            raw = json.loads(target)
        except (json.JSONDecodeError, ValueError):
            return None
    elif isinstance(target, dict):
        raw = [target.get("command")] + list(target.get("args", []))
    if not isinstance(raw, (list, tuple)) or len(raw) == 0 or len(raw) > MAX_ARGV + 1:
        return None
    argv = []
    for item in raw:
        if not isinstance(item, str) or "\x00" in item or len(item) > MAX_ARG_LEN:
            return None
        argv.append(item)
    if not argv[0]:
        return None
    if len(json.dumps(argv, ensure_ascii=False)) > MAX_ARGV_TEXT:
        return None
    return argv


# --------------------------------------------------------------------------- 审计链

_CHAIN_CACHE: dict[str, tuple[int, int, int, str]] = {}


def audit_path(root: Path) -> Path:
    return root / "plugin-audit" / "events.jsonl"


def _shape_errors(rec: Any) -> list[tuple[str, str]]:
    """审计记录闭合形状校验：返回 [(path,message)]；不检查链值。"""
    out: list[tuple[str, str]] = []
    if not isinstance(rec, dict):
        return [("$", "审计记录必须是 JSON 对象")]
    extra = sorted(set(rec) - _AUDIT_RECORD_KEYS)
    if extra:
        out.append(("$." + extra[0], "审计记录含未知字段：%s" % ", ".join(extra)))
    missing = sorted(_AUDIT_RECORD_KEYS - set(rec))
    if missing:
        out.append(("$." + missing[0], "审计记录缺少字段：%s" % ", ".join(missing)))
    if rec.get("schema") != AUDIT_RECORD_SCHEMA:
        out.append(("$.schema", "schema 必须为 %s" % AUDIT_RECORD_SCHEMA))
    seq = rec.get("seq")
    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
        out.append(("$.seq", "seq 必须是 ≥1 的整数"))
    for key in ("prev_digest", "record_digest", "decision_digest"):
        if not isinstance(rec.get(key), str) or not _HEX64.match(str(rec.get(key, ""))):
            out.append(("$." + key, "%s 必须是 64 位小写 hex" % key))
    if not isinstance(rec.get("plugin"), str) or not isinstance(rec.get("plugin_id"), str):
        out.append(("$.plugin_id", "plugin/plugin_id 必须是字符串"))
    if rec.get("manifest_digest") is not None and (not isinstance(rec.get("manifest_digest"), str) or not _HEX64.match(rec.get("manifest_digest", ""))):
        out.append(("$.manifest_digest", "manifest_digest 必须是 64 位 hex 或 null"))
    if not isinstance(rec.get("action"), str):
        out.append(("$.action", "action 必须是字符串"))
    if not isinstance(rec.get("target"), str):
        out.append(("$.target", "target 必须是字符串"))
    if rec.get("target_argv") is not None and not (isinstance(rec.get("target_argv"), list) and all(isinstance(x, str) for x in rec.get("target_argv", []))):
        out.append(("$.target_argv", "target_argv 必须是字符串数组或 null"))
    if rec.get("decision") not in ("allow", "deny"):
        out.append(("$.decision", "decision 必须是 allow|deny"))
    if rec.get("matched_rule") is not None and not isinstance(rec.get("matched_rule"), str):
        out.append(("$.matched_rule", "matched_rule 必须是字符串或 null"))
    for key in ("reason_code", "reason", "fix", "by", "at"):
        if not isinstance(rec.get(key), str):
            out.append(("$." + key, "%s 必须是字符串" % key))
    return out


def _verify_file(path: Path) -> tuple[dict, list[dict]]:
    """完整读 events.jsonl 校验链；返回 (report, 解析出的记录列表)。空/不存在 = ok。"""
    issues: list[dict] = []
    records: list[dict] = []
    if not path.exists():
        report = {"schema": AUDIT_VERIFY_SCHEMA, "audit_path": str(path), "ok": True, "records": 0, "head_digest": GENESIS, "issues": []}
        report["verify_digest"] = digest(report)
        return report, records
    try:
        raw = path.read_bytes()
    except OSError as exc:
        issue = {"line": 0, "seq": None, "code": "AUDIT_UNREADABLE", "path": "$", "message": "审计文件不可读：%s" % exc, "fix": "检查 --root 与 plugin-audit/events.jsonl 权限"}
        report = {"schema": AUDIT_VERIFY_SCHEMA, "audit_path": str(path), "ok": False, "records": 0, "head_digest": GENESIS, "issues": [issue]}
        report["verify_digest"] = digest(report)
        return report, records
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        issue = {"line": 1, "seq": None, "code": "AUDIT_BAD_UTF8", "path": "$", "message": "审计文件不是合法 UTF-8：%s" % exc, "fix": "恢复审计文件的原始 UTF-8 内容；无法恢复时重建审计并说明"}
        report = {"schema": AUDIT_VERIFY_SCHEMA, "audit_path": str(path), "ok": False, "records": 0, "head_digest": GENESIS, "issues": [issue]}
        report["verify_digest"] = digest(report)
        return report, records
    if raw and not raw.endswith(b"\n"):
        issues.append({"line": max(1, len(text.splitlines())), "seq": None, "code": "AUDIT_TRUNCATED", "path": "$", "message": "审计文件末行缺少换行符（可能被截断）", "fix": "从可信备份恢复 events.jsonl；不要截断/手工编辑审计"})
    lines = text.splitlines()
    prev = GENESIS
    for i, line in enumerate(lines, start=1):
        expected_seq = i
        if line.strip() == "":
            issues.append({"line": i, "seq": expected_seq, "code": "AUDIT_BAD_RECORD", "path": "$", "message": "空行不是合法审计记录", "fix": "删除空行或从备份恢复 events.jsonl"})
            continue
        try:
            rec = json.loads(line)
        except (json.JSONDecodeError, ValueError) as exc:
            issues.append({"line": i, "seq": expected_seq, "code": "AUDIT_BAD_JSON", "path": "$", "message": "审计行不是合法 JSON：%s" % exc, "fix": "从备份恢复 events.jsonl；不要手工编辑审计"})
            prev = ""
            continue
        if not isinstance(rec, dict):
            issues.append({"line": i, "seq": expected_seq, "code": "AUDIT_BAD_RECORD", "path": "$", "message": "审计记录必须是 JSON 对象", "fix": "从备份恢复 events.jsonl"})
            prev = ""
            continue
        shape = _shape_errors(rec)
        if shape:
            issues.append({"line": i, "seq": expected_seq, "code": "AUDIT_BAD_RECORD", "path": shape[0][0], "message": "; ".join(m for _, m in shape[:4]), "fix": "从备份恢复 events.jsonl；不要手工编辑审计"})
        records.append(rec)
        if rec.get("seq") != expected_seq:
            issues.append({"line": i, "seq": expected_seq, "code": "AUDIT_SEQ_GAP", "path": "$.seq", "message": "seq 不连续：期望 %d，实际 %r" % (expected_seq, rec.get("seq")), "fix": "从备份恢复 events.jsonl；删除/插入记录会断链"})
        if rec.get("prev_digest") != prev:
            issues.append({"line": i, "seq": expected_seq, "code": "AUDIT_CHAIN_BREAK", "path": "$.prev_digest", "message": "prev_digest 与上一条 record_digest 不一致（断链）", "fix": "从备份恢复 events.jsonl；不要重排/删除记录"})
        try:
            computed = digest_excluding(rec, ["record_digest"])
        except (CanonicalError, TypeError, ValueError) as exc:
            computed = None
            issues.append({"line": i, "seq": expected_seq, "code": "AUDIT_BAD_RECORD", "path": "$", "message": "记录不可 canonical 摘要：%s" % exc, "fix": "从备份恢复 events.jsonl"})
        if rec.get("record_digest") != computed:
            issues.append({"line": i, "seq": expected_seq, "code": "AUDIT_DIGEST_MISMATCH", "path": "$.record_digest", "message": "record_digest 与记录内容复算不符（记录被改）", "fix": "从备份恢复 events.jsonl；审计记录只追加不可改"})
        prev = rec.get("record_digest") if isinstance(rec.get("record_digest"), str) else ""
    report = {"schema": AUDIT_VERIFY_SCHEMA, "audit_path": str(path), "ok": len(issues) == 0, "records": len(lines), "head_digest": prev, "issues": issues}
    report["verify_digest"] = digest(report)
    return report, records


def _verified_state(path: Path) -> tuple[int, str]:
    """check 追加前取已验证链头：同 size/mtime 走缓存并复核末条 record_digest；否则全量验证（坏→NF-PLGM-030）。"""
    if not path.exists():
        _CHAIN_CACHE.pop(str(path), None)
        return 0, GENESIS
    try:
        st = path.stat()
    except OSError as exc:
        raise PluginPermissionError("NF-PLGM-031", "审计文件不可 stat：%s（%s）" % (path, exc), "$", "检查 --root 与 plugin-audit 权限") from exc
    if st.st_size == 0:
        _CHAIN_CACHE.pop(str(path), None)
        return 0, GENESIS
    cached = _CHAIN_CACHE.get(str(path))
    if cached is not None and cached[0] == st.st_size and cached[1] == st.st_mtime_ns:
        count, head = cached[2], cached[3]
        try:
            with open(path, "rb") as fh:
                fh.seek(max(0, st.st_size - 65536))
                tail = fh.read().decode("utf-8", errors="replace").splitlines()
            last = json.loads(tail[-1]) if tail else None
            if isinstance(last, dict) and last.get("record_digest") == head and last.get("seq") == count:
                return count, head
        except (OSError, ValueError):
            pass
    report, records = _verify_file(path)
    if not report["ok"]:
        _CHAIN_CACHE.pop(str(path), None)
        raise PluginPermissionError("NF-PLGM-030", "审计链校验失败，fail-closed 拒绝本次判定：%s" % "; ".join("%s %s" % (i["code"], i["message"]) for i in report["issues"][:3]),
                                    "$", "先用 nf plugin-permissions verify --root <root> 定位；从可信备份恢复 plugin-audit/events.jsonl 后再 check", result=report)
    count = report["records"]
    head = report["head_digest"]
    _CHAIN_CACHE[str(path)] = (st.st_size, st.st_mtime_ns, count, head)
    return count, head


def _append_audit(root: Path, decision: dict) -> dict:
    path = audit_path(root)
    count, head = _verified_state(path)
    if path.exists():
        try:
            with open(path, "rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                if size > 0:
                    fh.seek(-1, os.SEEK_END)
                    if fh.read(1) != b"\n":
                        raise PluginPermissionError("NF-PLGM-030", "审计文件末行缺少换行符（可能被截断），fail-closed 拒绝写入与放行", "$",
                                                    "先用 nf plugin-permissions verify 定位并从可信备份恢复")
        except OSError as exc:
            raise PluginPermissionError("NF-PLGM-031", "审计文件不可读，无法追加：%s" % exc, "$", "检查 plugin-audit/events.jsonl 权限") from exc
    rec = {
        "schema": AUDIT_RECORD_SCHEMA,
        "seq": count + 1,
        "prev_digest": head,
        "plugin": decision["plugin_id"],
        "plugin_id": decision["plugin_id"],
        "manifest_digest": decision["manifest_digest"],
        "action": decision["action"],
        "target": decision["target"],
        "target_argv": decision.get("target_argv"),
        "decision": decision["decision"],
        "matched_rule": decision["matched_rule"],
        "reason_code": decision["reason_code"],
        "reason": decision["reason"],
        "fix": decision["fix"],
        "by": decision["by"],
        "at": decision["at"],
        "decision_digest": decision["decision_digest"],
    }
    try:
        rec["record_digest"] = digest_excluding(rec, ["record_digest"])
        line = canonical_text(rec) + "\n"
    except (CanonicalError, TypeError, ValueError) as exc:
        raise PluginPermissionError("NF-PLGM-031", "审计记录不可 canonical 序列化：%s" % exc, "$", "检查 target/plugin_id 是否含非法字符") from exc
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "ab") as fh:
            fh.write(line.encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())
        st = path.stat()
    except OSError as exc:
        _CHAIN_CACHE.pop(str(path), None)
        raise PluginPermissionError("NF-PLGM-031", "审计记录写入失败：%s（%s）" % (path, exc), "$", "检查 --root 与 plugin-audit 目录写权限/磁盘空间") from exc
    _CHAIN_CACHE[str(path)] = (st.st_size, st.st_mtime_ns, rec["seq"], rec["record_digest"])
    return rec


def verify_audit(root: Any) -> dict:
    root_path = _root(root)
    report, _records = _verify_file(audit_path(root_path))
    return report


# --------------------------------------------------------------------------- 判定 / guard

def _decision_shell(plugin_id: str, action: str, manifest_digest: str | None, target: str, target_argv, canonical_target,
                    at: str, by: str) -> dict:
    return {
        "schema": DECISION_SCHEMA,
        "plugin_id": plugin_id,
        "manifest_digest": manifest_digest,
        "action": action,
        "target": target,
        "target_argv": target_argv,
        "canonical_target": canonical_target,
        "decision": "deny",
        "matched_rule": None,
        "reason_code": "",
        "reason": "",
        "fix": "",
        "at": at,
        "by": by,
        "audit_seq": None,
        "audit_record_digest": None,
    }


def _finalize(decision: dict, decision_value: str, matched_rule: str | None, reason_code: str, reason: str, fix: str) -> dict:
    decision["decision"] = decision_value
    decision["matched_rule"] = matched_rule
    decision["reason_code"] = reason_code
    decision["reason"] = reason
    decision["fix"] = fix
    decision["decision_digest"] = digest_excluding(decision, ["decision_digest", "audit_seq", "audit_record_digest"])
    return decision


def decision_digest(decision: dict) -> str:
    return digest_excluding(decision, ["decision_digest", "audit_seq", "audit_record_digest"])


def _target_display(action: str, target: Any) -> str:
    if isinstance(target, str):
        return target if len(target) <= MAX_TARGET_LEN else target[:MAX_TARGET_LEN] + "..."
    try:
        text = canonical_text(target)
    except (CanonicalError, TypeError, ValueError):
        text = repr(target)
    return text if len(text) <= MAX_TARGET_LEN else text[:MAX_TARGET_LEN] + "..."


def check_permission(root: Any, plugin_id: Any, action: Any, target: Any, *, at: str | None = None, by: str | None = None,
                     record: bool = True) -> dict:
    """统一 guard：按 <root>/plugins/<plugin_id>.json 判定 read|write|exec|network 并写审计。

    返回 decision（allow|deny）。deny 也写审计并返回（CLI 层转 NF-PLGM-020 拒绝）。
    任何异常路径（未知插件/缺清单/坏清单/摘要不符/未知 action/坏 target/越权）都是 deny。
    审计链被改/断链 → 抛 NF-PLGM-030（fail-closed，不写、不判 allow）。
    """
    root_path = _root(root)
    at = at or now_iso()
    by = by if isinstance(by, str) and by else "local-cli"
    pid_text = plugin_id if isinstance(plugin_id, str) else _target_display("", plugin_id)
    action_text = action if isinstance(action, str) else _target_display("", action)
    target_text = _target_display(action_text, target)
    target_argv = None
    canonical_target = None
    decision = _decision_shell(pid_text, action_text, None, target_text, target_argv, canonical_target, at, by)

    def finish(value: str, rule: str | None, code: str, reason: str, fix: str) -> dict:
        _finalize(decision, value, rule, code, reason, fix)
        if record:
            rec = _append_audit(root_path, decision)
            decision["audit_seq"] = rec["seq"]
            decision["audit_record_digest"] = rec["record_digest"]
        return decision

    # 插件 id / 清单
    if not isinstance(plugin_id, str) or not _ID_RE.match(plugin_id) or plugin_id.lower() in _RESERVED_DEVICE:
        return finish("deny", None, "invalid_plugin_id",
                      "插件 id 非法或缺失：%r（无法定位 <root>/plugins/<id>.json）" % (plugin_id,),
                      "传入合法插件 id（^[a-z0-9][a-z0-9_.-]{0,63}$）；未知插件一律拒绝")
    mpath = root_path / "plugins" / (plugin_id + ".json")
    if not mpath.is_file():
        return finish("deny", None, "manifest_missing",
                      "插件 %s 未安装清单（缺 %s）；默认最小权限，无清单一律拒绝" % (plugin_id, "plugins/" + plugin_id + ".json"),
                      "先在清单声明所需权限，再运行 nf plugin-permissions save --file <manifest.json> --root <root> --confirm")
    try:
        size = mpath.stat().st_size
        if size > MAX_MANIFEST_BYTES:
            return finish("deny", None, "manifest_invalid", "插件 %s 的清单超过 %d 字节上限（%d）" % (plugin_id, MAX_MANIFEST_BYTES, size),
                          "精简清单后重新 save")
        doc = json.loads(mpath.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        return finish("deny", None, "manifest_invalid", "插件 %s 的清单不可读或不是合法 JSON：%s" % (plugin_id, exc),
                      "修复 plugins/%s.json（合法 UTF-8 JSON）后重新 save" % plugin_id)
    try:
        manifest = validate_manifest(doc)
    except PluginPermissionError as exc:
        if exc.code == "NF-PLGM-003":
            return finish("deny", None, "manifest_digest_mismatch",
                          "插件 %s 的清单摘要不符（%s）；清单被改或摘要过期，拒绝按不可信清单放行" % (plugin_id, exc.message),
                          "用 nf plugin-permissions validate --file <manifest> 复算并重新 save；不要手改清单")
        return finish("deny", None, "manifest_invalid",
                      "插件 %s 的清单非法：[%s] %s（%s）" % (plugin_id, exc.code, exc.message, exc.path),
                      "修复 %s 后重新 save：%s" % (exc.path, exc.fix))
    manifest_digest = manifest["manifest_digest"]
    decision["manifest_digest"] = manifest_digest
    perms = manifest["permissions"]

    if action not in ACTIONS:
        return finish("deny", None, "unknown_action",
                      "未知权限动作 %r：仅支持 read | write | exec | network；不认识的 action 一律拒绝" % (action,),
                      "把 --action 改成 read、write、exec 或 network 之一")

    if action in ("read", "write"):
        try:
            rel = canonicalize_target(root_path, target)
        except _TargetDenied as exc:
            return finish("deny", None, exc.code, exc.reason + "（需要权限：%s；请求 target=%s）" % (action, target_text), exc.fix)
        decision["canonical_target"] = rel
        patterns = perms[action]
        matched = next((p for p in patterns if path_matches(p, rel)), None)
        if matched is not None:
            return finish("allow", "%s:%s" % (action, matched), "matched",
                          "插件 %s 的 %s 权限白名单命中规则 %r（canonical target=%s）" % (plugin_id, action, matched, rel), "")
        return finish("deny", None, "not_granted",
                      "越权：插件 %s 未声明覆盖目标 %s 的 %s 权限（清单 %s 白名单=%s 无匹配）" % (plugin_id, rel, action, action, json.dumps(patterns, ensure_ascii=False)),
                      "如确需该权限：在清单 permissions.%s 增加匹配 %s 的规则，经确认后运行 nf plugin-permissions save --file <manifest.json> --root <root> --confirm；否则不要访问该目标" % (action, rel))

    if action == "exec":
        argv = _normalize_argv(target)
        if argv is None:
            return finish("deny", None, "invalid_target",
                          "exec 目标必须是 argv 字符串数组（如 [\"python\",\"tools/x.py\"] 或其 JSON 文本）；不经过 shell 解析，不接受命令字符串",
                          "用 --argv '[\"python\",\"tools/x.py\"]' 传精确 argv 数组；不要传带空格的 shell 命令字符串")
        decision["target"] = canonical_text(argv)
        decision["target_argv"] = argv
        for rule in perms["exec"]:
            if rule["command"] == argv[0] and rule["args"] == argv[1:]:
                return finish("allow", "exec:" + canonical_text([rule["command"]] + rule["args"]), "matched",
                              "插件 %s 的 exec 权限白名单精确命中命令 %s 与参数 %s（不经过 shell）" % (plugin_id, rule["command"], json.dumps(rule["args"], ensure_ascii=False)), "")
        declared = [{"command": r["command"], "args": r["args"]} for r in perms["exec"]]
        return finish("deny", None, "not_granted",
                      "越权：插件 %s 未声明精确 exec 规则覆盖 argv=%s（清单 exec=%s）；参数/命令必须与某条规则完全一致，缺省 args 等价 []" % (plugin_id, json.dumps(argv, ensure_ascii=False), json.dumps(declared, ensure_ascii=False)),
                      "如确需执行：在清单 permissions.exec 增加 {\"command\":%s,\"args\":%s} 这一精确规则并重新 save；不得用 shell 包装或追加未声明参数" % (json.dumps(argv[0], ensure_ascii=False), json.dumps(argv[1:], ensure_ascii=False)))

    # network
    canon = _parse_host_port(target) if isinstance(target, str) else None
    if canon is None:
        return finish("deny", None, "invalid_target",
                      "network 目标非法：%r；只接受精确 host:port（端口 1..65535；禁止 scheme/路径/通配/子域规则）" % (target,),
                      "把 target 写成精确 host:port，如 127.0.0.1:11434 或 api.example.com:443")
    decision["target"] = canon
    decision["canonical_target"] = canon
    if canon in perms["network"]:
        return finish("allow", "network:" + canon, "matched",
                      "插件 %s 的 network 权限白名单精确命中 host:port %s" % (plugin_id, canon), "")
    return finish("deny", None, "not_granted",
                  "越权：插件 %s 未声明 network 权限 %s（清单 network=%s 无精确匹配；无通配/子域放行）" % (plugin_id, canon, json.dumps(perms["network"], ensure_ascii=False)),
                  "如确需联网：在清单 permissions.network 增加精确 %r 并重新 save；不得放宽为通配或其他端口/主机" % canon)


# --------------------------------------------------------------------------- 查询 / 校验 / 保存

def _load_manifest_file(path: Any) -> tuple[Path, Any]:
    p = Path(path).expanduser()
    if not p.is_file():
        raise PluginPermissionError("NF-PLGM-002", "清单文件不存在或不是普通文件：%s" % p, "$", "传入存在的 manifest JSON 文件路径")
    try:
        size = p.stat().st_size
        if size > MAX_MANIFEST_BYTES:
            raise PluginPermissionError("NF-PLGM-001", "清单文件超过 %d 字节上限（%d）" % (MAX_MANIFEST_BYTES, size), "$", "精简清单文件")
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PluginPermissionError("NF-PLGM-002", "清单文件不可读或非 UTF-8：%s（%s）" % (p, exc), "$", "确认文件路径与 UTF-8 编码") from exc
    try:
        return p, json.loads(text)
    except (json.JSONDecodeError, ValueError) as exc:
        line = getattr(exc, "lineno", "?")
        col = getattr(exc, "colno", "?")
        raise PluginPermissionError("NF-PLGM-001", "清单不是合法 JSON：%s（第 %s 行第 %s 列）" % (exc, line, col), "$", "修正 JSON 语法后重试") from exc


def validate_manifest_file(path: Any) -> dict:
    p, doc = _load_manifest_file(path)
    manifest = validate_manifest(doc)
    return {"schema": VALIDATE_SCHEMA, "valid": True, "path": str(p), "plugin_id": manifest["id"], "manifest_digest": manifest["manifest_digest"],
            "permissions": manifest["permissions"], "manifest": manifest}


def list_plugins(root: Any) -> dict:
    root_path = _root(root)
    pdir = root_path / "plugins"
    entries: list[dict] = []
    files = sorted(pdir.glob("*.json"), key=lambda p: p.name) if pdir.is_dir() else []
    for p in files:
        rel = "plugins/" + p.name
        try:
            size = p.stat().st_size
            if size > MAX_MANIFEST_BYTES:
                raise PluginPermissionError("NF-PLGM-001", "清单文件超过 %d 字节上限（%d）" % (MAX_MANIFEST_BYTES, size), "$", "精简清单")
            doc = json.loads(p.read_text(encoding="utf-8"))
            manifest = validate_manifest(doc)
        except PluginPermissionError as exc:
            entries.append({"file": p.name, "path": rel, "valid": False, "error": {"code": exc.code, "path": exc.path, "message": exc.message, "fix": exc.fix}})
            continue
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            entries.append({"file": p.name, "path": rel, "valid": False, "error": {"code": "NF-PLGM-001", "path": "$", "message": "清单不可读或不是合法 JSON：%s" % exc, "fix": "修复合法的 UTF-8 JSON 清单"}})
            continue
        entries.append({"file": p.name, "path": rel, "valid": True, "id": manifest["id"], "name": manifest["name"], "version": manifest["version"],
                        "manifest_digest": manifest["manifest_digest"], "permissions": manifest["permissions"]})
    doc_out = {"schema": LIST_SCHEMA, "root": str(root_path), "count": len(entries),
               "valid_count": sum(1 for e in entries if e["valid"]), "invalid_count": sum(1 for e in entries if not e["valid"]),
               "plugins": entries}
    doc_out["list_digest"] = digest(doc_out)
    return doc_out


def show_plugin(root: Any, plugin_id: Any) -> dict:
    root_path = _root(root)
    if not isinstance(plugin_id, str) or not _ID_RE.match(plugin_id) or plugin_id.lower() in _RESERVED_DEVICE:
        raise PluginPermissionError("NF-PLGM-002", "插件 id 非法：%r（不允许路径字符）" % (plugin_id,), "$.id", "传入 ^[a-z0-9][a-z0-9_.-]{0,63}$ 的插件 id")
    p = root_path / "plugins" / (plugin_id + ".json")
    if not p.is_file():
        raise PluginPermissionError("NF-PLGM-002", "插件 %s 的清单不存在：plugins/%s.json" % (plugin_id, plugin_id), "$.id",
                                    "用 nf plugin-permissions list --root <root> 查看已安装插件；先 save 清单")
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise PluginPermissionError("NF-PLGM-001", "插件 %s 的清单不可读或不是合法 JSON：%s" % (plugin_id, exc), "$", "修复 plugins/%s.json" % plugin_id) from exc
    manifest = validate_manifest(doc)
    if manifest["id"] != plugin_id:
        raise PluginPermissionError("NF-PLGM-001", "清单 id %r 与文件名/请求 id %r 不一致" % (manifest["id"], plugin_id), "$.id",
                                    "把清单保存为与 id 同名的 plugins/<id>.json")
    return {"schema": SHOW_SCHEMA, "root": str(root_path), "path": "plugins/%s.json" % plugin_id, "plugin_id": plugin_id,
            "manifest_digest": manifest["manifest_digest"], "permissions": manifest["permissions"], "manifest": manifest}


def save_manifest(root: Any, path: Any) -> dict:
    """读输入清单 → seal（校验/归一化/算 digest）→ 写 <root>/plugins/<id>.json（确定性、原子、幂等）。"""
    root_path = _root(root)
    p, doc = _load_manifest_file(path)
    manifest = seal_manifest(doc)
    plugin_id = manifest["id"]
    target = root_path / "plugins" / (plugin_id + ".json")
    # 路径安全：id 已经过正则（无分隔符/..），再确认 target 的父目录就是 root/plugins
    if target.parent != (root_path / "plugins"):
        raise PluginPermissionError("NF-PLGM-002", "清单目标路径越界：%s" % target, "$.id", "使用合法插件 id")
    already = False
    if target.is_file():
        try:
            existing = json.loads(target.read_text(encoding="utf-8"))
            existing_digest = existing.get("manifest_digest") if isinstance(existing, dict) else None
            if existing_digest == manifest["manifest_digest"] and target.read_bytes() == (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"):
                already = True
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
            already = False
    if not already:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            data = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
            fd, tmp_name = tempfile.mkstemp(prefix=".nfplugin-", suffix=".tmp", dir=str(target.parent))
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_name, target)
            except BaseException:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
        except OSError as exc:
            raise PluginPermissionError("NF-PLGM-002", "保存插件清单失败：%s（%s）" % (target, exc), "$", "检查 --root 与 plugins 目录写权限/磁盘空间") from exc
    return {"schema": SAVE_SCHEMA, "plugin_id": plugin_id, "saved": not already, "already": already, "manifest_digest": manifest["manifest_digest"],
            "path": "plugins/%s.json" % plugin_id, "permissions": manifest["permissions"], "manifest": manifest}


def audit_records(root: Any, *, plugin: str | None = None, action: str | None = None, decision: str | None = None,
                  seq: int | None = None, limit: int | None = None, offset: int = 0) -> dict:
    root_path = _root(root)
    if decision is not None and decision not in ("allow", "deny"):
        raise PluginPermissionError("NF-PLGM-040", "audit --decision 只能是 allow|deny：%r" % (decision,), "$.decision", "用 --decision allow 或 --decision deny")
    if seq is not None and (not isinstance(seq, int) or isinstance(seq, bool) or seq < 1):
        raise PluginPermissionError("NF-PLGM-040", "audit --seq 必须是 ≥1 的整数：%r" % (seq,), "$.seq", "传入审计记录 seq（从 1 开始）")
    if offset is None or offset < 0 or (limit is not None and (limit < 0)):
        raise PluginPermissionError("NF-PLGM-040", "audit --limit/--offset 不能为负：limit=%r offset=%r" % (limit, offset), "$", "传入非负整数")
    if action is not None and (not isinstance(action, str) or not action or len(action) > 64):
        raise PluginPermissionError("NF-PLGM-040", "audit --action 非法：%r" % (action,), "$.action", "传入 check 时使用的 action 标签（read/write/exec/network 等）")
    if plugin is not None and (not isinstance(plugin, str) or not plugin):
        raise PluginPermissionError("NF-PLGM-040", "audit --plugin 不能为空", "$.plugin", "传入插件 id")
    report, records = _verify_file(audit_path(root_path))
    if not report["ok"]:
        raise PluginPermissionError("NF-PLGM-030", "审计链校验失败（被改/断链/坏记录），拒绝读取：%s" % "; ".join("%s %s" % (i["code"], i["message"]) for i in report["issues"][:3]),
                                    "$", "用 nf plugin-permissions verify --root <root> 查看 issues；从可信备份恢复 plugin-audit/events.jsonl", result=report)
    matched = []
    for rec in records:
        if plugin is not None and rec.get("plugin_id") != plugin:
            continue
        if action is not None and rec.get("action") != action:
            continue
        if decision is not None and rec.get("decision") != decision:
            continue
        matched.append(rec)
    if seq is not None:
        matched = [r for r in matched if r.get("seq") == seq]
        if not matched:
            raise PluginPermissionError("NF-PLGM-040", "找不到 seq=%d 的审计记录（或与过滤条件不符）" % seq, "$.seq",
                                        "用 nf plugin-permissions audit --root <root> 查看现有记录 seq", result=None)
        offset = 0
    total = len(matched)
    page = matched[offset:] if limit is None or limit == 0 else matched[offset:offset + limit]
    out = {"schema": AUDIT_LIST_SCHEMA, "root": str(root_path), "total": total, "count": len(page), "offset": offset,
           "limit": limit if limit is not None else 0, "truncated": offset + len(page) < total,
           "filters": {"plugin": plugin, "action": action, "decision": decision, "seq": seq},
           "head_digest": report["head_digest"], "records": page}
    out["audit_digest"] = digest(out)
    return out
