"""V7-73 上下文动作条（nf-context-action-bar/1）：按当前选中对象只给可用动作。

权威源（不手写动作列表）：
- 能力注册表 app/capability-registry.json（V6-04）：action id=registry entry name，
  description=registry summary，capability/consent_required/annotations.readOnlyHint/
  surfaces.cli.command 全来自注册表；整份 registry_digest 与原始字节 sha256 复算并 pin。
- 真实 CLI parser app/cli/nf_app/cli.py 的叶子命令：command_path 必须存在且与注册表
  surfaces.cli.command 一致；command_template 用真实 parse_args 验证；leaf meta
  （help/description/options/subcommands）digest 钉住，源变即 stale。
- 数据绑定 app/fixtures/context_action_bar/bindings.json：object_kinds 元数据、每个 action 的
  title/shortcut/command_template/command_path/object_kinds 与 registry/parser 摘要 pin。
- 选择状态 <root>/context-action-bar/selection.json（closed schema + selection_digest 防篡改）。

动作只展示 command_template（不执行）；纯 Python 标准库 + canonical/errors/paths。
未接 Rust op / MCP / Studio / TUI（如实未做）。"""
from __future__ import annotations

import argparse
import os
import re
import shlex
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .paths import repo_root

SCHEMA_FILES = {
    "bar": "nf-context-action-bar.schema.json",
    "search": "nf-context-action-bar-search.schema.json",
    "select": "nf-context-action-bar-select.schema.json",
    "selection": "nf-context-action-bar-selection.schema.json",
    "verify": "nf-context-action-bar-verify.schema.json",
    "list": "nf-context-action-bar-list.schema.json",
    "not_found": "nf-context-action-bar-not-found.schema.json",
    "bindings": "nf-context-action-bar-bindings.schema.json",
}
BINDINGS_REL = "app/fixtures/context_action_bar/bindings.json"
EXAMPLES_REL = "app/fixtures/context_action_bar/examples.json"
REGISTRY_REL = "app/capability-registry.json"
PARSER_REL = "app/cli/nf_app/cli.py"
STATE_REL = "context-action-bar/selection.json"
SAMPLE_ID = "cab_0123456789abcdef"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
KIND_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
ACTION_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
PATH_TOKEN_RE = re.compile(r"^[a-z][a-z0-9-]*$")
SHORTCUT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9+_-]{0,31}$")
PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")
BOM = b"\xef\xbb\xbf"

BINDINGS_KEYS = {"schema", "object_kinds", "actions", "registry_digest", "registry_sha256",
                 "registry_version", "bindings_digest"}
KIND_KEYS = {"kind", "title", "description"}
BINDING_ACTION_KEYS = {"id", "title", "command_path", "command_template", "shortcut",
                       "object_kinds", "registry_entry_digest", "parser_digest"}
REGISTRY_KEYS = {"schema", "version", "entries", "registry_digest"}
STATE_KEYS = {"schema", "selection", "updated_at", "selection_digest"}
SELECT_KEYS = {"schema", "action", "changed", "already", "state", "state_path", "select_digest"}
BAR_KEYS = {"schema", "selection", "actions", "count", "known_kind", "message", "registry_digest",
            "registry_version", "bindings_digest", "sources", "bar_digest"}
ACTION_KEYS = {"id", "title", "description", "shortcut", "command_template", "command_path",
               "object_kinds", "requires", "enabled", "read_only", "consent_required", "capability"}
SEARCH_KEYS = {"schema", "selection", "query", "matches", "count", "total_available",
               "bar_digest", "search_digest"}
SOURCE_KEYS = {"type", "path", "pointer", "digest"}
SOURCE_TYPES = ("bindings", "registry", "parser")
VERIFY_KEYS = {"schema", "state", "verified", "scope", "target", "counts", "issues",
               "bindings_digest", "registry_digest", "verify_digest"}
ISSUE_KEYS = {"code", "kind", "message", "path"}
LIST_KEYS = {"schema", "selection", "kinds", "bindings_digest", "registry_digest", "list_digest"}
NOT_FOUND_KEYS = {"schema", "state", "context", "found", "message", "searched", "not_found_digest"}


# ---------------------------------------------------------------- 基础工具

def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _valid_at(value: Any) -> bool:
    if not isinstance(value, str) or not value or len(value) > 40:
        return False
    if value != value.strip() or "\r" in value or "\x00" in value:
        return False
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return dt.tzinfo is not None


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64.match(value))


def _usage(message: str) -> AppError:
    return AppError("NF-CAB-001", message=message)


def _invalid(message: str, result: Any = None) -> AppError:
    return AppError("NF-CAB-003", message=message, result=result)


def _stale(message: str, result: Any = None) -> AppError:
    return AppError("NF-CAB-004", message=message, result=result)


def _issue(code: str, kind: str, message: str, path: str | None = None) -> dict:
    item: dict[str, Any] = {"code": code, "kind": kind, "message": message}
    if path is not None:
        item["path"] = path
    return item


def _rel_label(repo: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _get_parser(parser: Any = None):
    if parser is not None:
        return parser
    from .cli import build_parser  # 延迟导入，避免循环
    return build_parser()


def _find_action(parser: Any, path: list[str]):
    cur = parser
    for name in path:
        found = None
        for action in cur._actions:
            if isinstance(action, argparse._SubParsersAction) and name in action.choices:
                found = action.choices[name]
                break
        if found is None:
            return None
        cur = found
    return cur


def _leaf_meta(action: Any) -> dict:
    subs: list[dict] = []
    seen: set[int] = set()
    for a in action._actions:
        if isinstance(a, argparse._SubParsersAction):
            helpmap: dict[str, str] = {}
            for pseudo in getattr(a, "_choices_actions", []):
                helpmap[getattr(pseudo, "dest", "")] = getattr(pseudo, "help", "") or ""
            for name in sorted(a.choices):
                sub = a.choices[name]
                if id(sub) in seen:
                    continue
                seen.add(id(sub))
                subs.append({"name": name, "help": getattr(sub, "help", None) or helpmap.get(name, "")})
    return {
        "help": getattr(action, "help", None) or "",
        "description": getattr(action, "description", None) or "",
        "options": sorted(o for a in action._actions if getattr(a, "option_strings", None) for o in a.option_strings),
        "subcommands": sorted(subs, key=lambda s: s["name"]),
    }


def _parse_template(parser: Any, template: str, command_path: list[str]) -> str | None:
    """用真实 parser 验证 command_template：只允许 {id} 占位；返回 None 或错误说明。"""
    rendered = template.replace("{id}", SAMPLE_ID)
    try:
        argv = shlex.split(rendered, posix=True)
    except ValueError as exc:
        return "shlex 解析失败：" + str(exc)
    if not argv or argv[0] != "nf":
        return "模板必须以 nf 开头"
    if any(x == "--root" or x.startswith("--root=") for x in argv):
        return "模板不得携带 --root"
    try:
        ns = parser.parse_args(argv[1:])
        cur = parser
        for name in command_path:
            sub_action = None
            for action in cur._actions:
                if isinstance(action, argparse._SubParsersAction):
                    sub_action = action
                    break
            if sub_action is None or name not in sub_action.choices:
                return "missing subcommand: " + name
            if getattr(ns, sub_action.dest, None) != name:
                return "argv 的子命令不是 " + name
            cur = sub_action.choices[name]
    except BaseException as exc:  # argparse 失败/SystemExit/AppError 一律视为模板失效
        if not isinstance(exc, (SystemExit, Exception)):
            raise
        reason = str(exc).strip() or type(exc).__name__
        return reason[:240]
    return None


# ---------------------------------------------------------------- selection 形状

def _selection_error(sel: Any) -> str | None:
    if not isinstance(sel, dict):
        return "selection 必须为对象"
    keys = set(sel)
    if not ({"kind", "id"} <= keys) or not (keys <= {"kind", "id", "digest"}):
        return "selection 字段必须为 {kind,id} 或 {kind,id,digest}"
    kind = sel.get("kind")
    if not isinstance(kind, str) or not KIND_RE.match(kind):
        return "selection.kind 必须匹配 ^[a-z][a-z0-9_]{0,63}$"
    ident = sel.get("id")
    if not isinstance(ident, str) or not ident or len(ident) > 160 or ident != ident.strip():
        return "selection.id 必须为 1..160 字符且无首尾空白"
    if any(ord(ch) < 32 for ch in ident):
        return "selection.id 不得含控制字符"
    if "digest" in sel and not _is_hex64(sel["digest"]):
        return "selection.digest 必须为 64 位小写 hex"
    return None


def _make_selection(kind: Any, ident: Any, digest_hex: Any = None) -> dict:
    sel: dict[str, Any] = {"kind": kind, "id": ident}
    if digest_hex is not None:
        sel["digest"] = digest_hex
    err = _selection_error(sel)
    if err is not None:
        raise _usage(err)
    return sel


def _validate_action_shape(a: Any) -> str | None:
    if not isinstance(a, dict) or set(a) != ACTION_KEYS:
        return "action 字段集合不符 closed schema"
    if not isinstance(a.get("id"), str) or not ACTION_ID_RE.match(a["id"]):
        return "action.id 非法"
    if not isinstance(a.get("title"), str) or not a["title"] or len(a["title"]) > 120:
        return "action.title 必须为 1..120 字符串"
    if not isinstance(a.get("description"), str) or not a["description"] or len(a["description"]) > 4000:
        return "action.description 必须为 1..4000 字符串"
    if not isinstance(a.get("shortcut"), str) or not SHORTCUT_RE.match(a["shortcut"]):
        return "action.shortcut 必须非空且匹配快捷键字符集"
    if not isinstance(a.get("command_template"), str) or not a["command_template"].startswith("nf "):
        return "action.command_template 必须以 nf 开头"
    cp = a.get("command_path")
    if not isinstance(cp, list) or not cp or any(not isinstance(x, str) or not PATH_TOKEN_RE.match(x) for x in cp):
        return "action.command_path 必须为非空子命令数组"
    ok = a.get("object_kinds")
    if not isinstance(ok, list) or not ok or any(not isinstance(x, str) or not KIND_RE.match(x) for x in ok):
        return "action.object_kinds 必须为非空 kind 数组"
    if sorted(set(ok)) != sorted(ok):
        return "action.object_kinds 不得重复且必须排序"
    req = a.get("requires")
    if not isinstance(req, list) or any(x not in ("consent",) for x in req) or sorted(set(req)) != sorted(req):
        return "action.requires 非法"
    if not isinstance(a.get("enabled"), bool) or not isinstance(a.get("read_only"), bool):
        return "action.enabled/read_only 必须为布尔"
    if not isinstance(a.get("consent_required"), bool):
        return "action.consent_required 必须为布尔"
    if a.get("capability") is not None and not isinstance(a.get("capability"), str):
        return "action.capability 必须为字符串或 null"
    return None


# ---------------------------------------------------------------- bindings（动作绑定数据）

def _load_bindings(bindings_path: Any, repo: Path) -> dict:
    if bindings_path:
        path = Path(bindings_path)
    else:
        path = repo / BINDINGS_REL
    if not path.is_absolute():
        path = repo / path
    label = _rel_label(repo, path)
    if not path.is_file():
        raise _invalid("上下文动作条 bindings 文件不存在：" + label)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise _invalid("上下文动作条 bindings 不可读：" + str(exc)) from exc
    if len(raw) > 1_048_576:
        raise _invalid("bindings 超过 1MiB：" + label)
    if raw.startswith(BOM):
        raise _invalid("bindings 带 BOM：" + label)
    try:
        doc = loads_strict(raw)
    except Exception as exc:
        raise _invalid("bindings 不是合法严格 JSON：" + str(exc)[:200]) from exc
    if not isinstance(doc, dict) or set(doc) != BINDINGS_KEYS:
        raise _invalid("bindings 顶层字段必须恰为 " + ", ".join(sorted(BINDINGS_KEYS)))
    if doc.get("schema") != "nf-context-action-bar-bindings/1":
        raise _invalid("bindings schema 必须为 nf-context-action-bar-bindings/1")
    for key in ("registry_digest", "registry_sha256", "bindings_digest"):
        if not _is_hex64(doc.get(key)):
            raise _invalid("bindings." + key + " 必须为 64 位小写 hex")
    if not isinstance(doc.get("registry_version"), str) or not doc["registry_version"]:
        raise _invalid("bindings.registry_version 必须为非空字符串")
    body = {k: v for k, v in doc.items() if k != "bindings_digest"}
    if digest(body) != doc["bindings_digest"]:
        raise _invalid("bindings_digest 不复算（bindings 被篡改）")
    if not isinstance(doc.get("object_kinds"), list) or not doc["object_kinds"]:
        raise _invalid("bindings.object_kinds 必须为非空数组")
    kinds: list[str] = []
    for i, k in enumerate(doc["object_kinds"]):
        if not isinstance(k, dict) or set(k) != KIND_KEYS:
            raise _invalid(f"bindings object_kinds[{i}] 字段必须恰为 {sorted(KIND_KEYS)}")
        if not isinstance(k["kind"], str) or not KIND_RE.match(k["kind"]):
            raise _invalid(f"bindings object_kinds[{i}].kind 非法")
        if k["kind"] in kinds:
            raise _invalid("bindings object_kinds kind 重复：" + k["kind"])
        kinds.append(k["kind"])
        for field in ("title", "description"):
            if not isinstance(k[field], str) or not k[field].strip() or len(k[field]) > 500:
                raise _invalid(f"bindings object_kinds[{i}].{field} 必须为非空字符串")
    if not isinstance(doc.get("actions"), list) or not doc["actions"]:
        raise _invalid("bindings.actions 必须为非空数组")
    seen_ids: set[str] = set()
    per_kind_shortcuts: dict[str, set[str]] = {k: set() for k in kinds}
    for i, a in enumerate(doc["actions"]):
        label_i = f"actions[{i}]"
        if not isinstance(a, dict) or set(a) != BINDING_ACTION_KEYS:
            raise _invalid(f"bindings {label_i} 字段必须恰为 {sorted(BINDING_ACTION_KEYS)}")
        if not isinstance(a["id"], str) or not ACTION_ID_RE.match(a["id"]):
            raise _invalid(f"bindings {label_i}.id 非法")
        if a["id"] in seen_ids:
            raise _invalid("bindings actions id 重复：" + a["id"])
        seen_ids.add(a["id"])
        if not isinstance(a["title"], str) or not a["title"] or len(a["title"]) > 120:
            raise _invalid(f"bindings {label_i}.title 必须为 1..120 字符串")
        if not isinstance(a["shortcut"], str) or not SHORTCUT_RE.match(a["shortcut"]):
            raise _invalid(f"bindings {label_i}.shortcut 必须非空且匹配快捷键字符集")
        cp = a["command_path"]
        if not isinstance(cp, list) or not cp or any(not isinstance(x, str) or not PATH_TOKEN_RE.match(x) for x in cp):
            raise _invalid(f"bindings {label_i}.command_path 非法")
        tmpl = a["command_template"]
        if not isinstance(tmpl, str) or not tmpl.startswith("nf ") or len(tmpl) > 500:
            raise _invalid(f"bindings {label_i}.command_template 必须以 nf 开头且非空")
        names = PLACEHOLDER_RE.findall(tmpl)
        if any(n != "id" for n in names):
            raise _invalid(f"bindings {label_i}.command_template 只允许 {{id}} 占位")
        if "{" in PLACEHOLDER_RE.sub("", tmpl) or "}" in PLACEHOLDER_RE.sub("", tmpl):
            raise _invalid(f"bindings {label_i}.command_template 含非法花括号占位")
        oks = a["object_kinds"]
        if not isinstance(oks, list) or not oks or any(not isinstance(x, str) or x not in kinds for x in oks):
            raise _invalid(f"bindings {label_i}.object_kinds 必须为非空且已登记 kind 数组")
        if sorted(set(oks)) != sorted(oks):
            raise _invalid(f"bindings {label_i}.object_kinds 不得重复")
        if not _is_hex64(a["registry_entry_digest"]) or not _is_hex64(a["parser_digest"]):
            raise _invalid(f"bindings {label_i} registry_entry_digest/parser_digest 必须为 hex64")
        for k in oks:
            if a["shortcut"] in per_kind_shortcuts[k]:
                raise _invalid(f"bindings {label_i}: object kind {k} 内 shortcut 重复：{a['shortcut']}（bar 内必须唯一）")
            per_kind_shortcuts[k].add(a["shortcut"])
    for k in kinds:
        if not per_kind_shortcuts[k]:
            raise _invalid("bindings object kind 没有登记任何动作：" + k)
    return {"doc": doc, "path": path, "label": label, "raw": raw, "sha256": sha256_hex(raw)}


# ---------------------------------------------------------------- registry（权威能力注册表，只读）

def _load_registry(registry_path: Any, repo: Path) -> dict:
    if registry_path:
        path = Path(registry_path)
    else:
        path = repo / REGISTRY_REL
    if not path.is_absolute():
        path = repo / path
    label = _rel_label(repo, path)
    if not path.is_file():
        raise _invalid("能力注册表文件不存在：" + label)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise _invalid("能力注册表不可读：" + str(exc)) from exc
    if len(raw) > 16_777_216:
        raise _invalid("能力注册表超过 16MiB：" + label)
    if raw.startswith(BOM):
        raise _invalid("能力注册表带 BOM：" + label)
    try:
        doc = loads_strict(raw)
    except Exception as exc:
        raise _invalid("能力注册表不是合法严格 JSON：" + str(exc)[:200]) from exc
    if not isinstance(doc, dict) or set(doc) != REGISTRY_KEYS:
        raise _invalid("能力注册表顶层字段必须恰为 " + ", ".join(sorted(REGISTRY_KEYS)))
    if doc.get("schema") != "nf-capability-registry/1":
        raise _invalid("能力注册表 schema 必须为 nf-capability-registry/1")
    if not isinstance(doc.get("version"), str) or not doc["version"]:
        raise _invalid("能力注册表 version 非法")
    if not isinstance(doc.get("entries"), list) or not doc["entries"]:
        raise _invalid("能力注册表 entries 必须为非空数组")
    if not _is_hex64(doc.get("registry_digest")):
        raise _invalid("能力注册表 registry_digest 必须为 64 位小写 hex")
    if digest({k: v for k, v in doc.items() if k != "registry_digest"}) != doc["registry_digest"]:
        raise _invalid("能力注册表 registry_digest 不复算（注册表被篡改）")
    by_name: dict[str, dict] = {}
    index: dict[str, int] = {}
    for i, entry in enumerate(doc["entries"]):
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) or not entry["name"]:
            raise _invalid(f"能力注册表 entries[{i}] 非法（缺 name）")
        name = entry["name"]
        if name in by_name:
            raise _invalid("能力注册表 entry 重名：" + name)
        by_name[name] = entry
        index[name] = i
    return {"doc": doc, "path": path, "label": label, "raw": raw, "sha256": sha256_hex(raw),
            "digest": doc["registry_digest"], "version": doc["version"], "entries": doc["entries"],
            "by_name": by_name, "index": index}


def _inspect_authority(doc: dict, reg: dict, parser_obj: Any, *, kinds_filter: set[str] | None = None) -> dict:
    """校验 bindings 的 registry/parser pin：任何漂移都是 stale 004。"""
    issues: list[dict] = []
    meta_by_path: dict[tuple, dict] = {}
    if doc["registry_digest"] != reg["digest"]:
        issues.append(_issue("NF-CAB-004", "stale",
                             "能力注册表已变化：registry_digest 不符（旧绑定过期）", "registry"))
    if doc["registry_sha256"] != reg["sha256"]:
        issues.append(_issue("NF-CAB-004", "stale",
                             "能力注册表原始字节已变化：registry_sha256 不符（旧绑定过期）", "registry"))
    if doc["registry_version"] != reg["version"]:
        issues.append(_issue("NF-CAB-004", "stale",
                             "能力注册表版本已变化：registry_version 不符（旧绑定过期）", "registry"))
    for spec in doc["actions"]:
        if kinds_filter is not None and not (set(spec["object_kinds"]) & kinds_filter):
            continue
        aid = spec["id"]
        label = "actions/" + aid
        entry = reg["by_name"].get(aid)
        if entry is None:
            issues.append(_issue("NF-CAB-004", "stale",
                                 f"{label}: 能力注册表中已不存在该 action（旧绑定过期）", label))
            continue
        cli_surf = entry.get("surfaces") if isinstance(entry.get("surfaces"), dict) else {}
        cli = cli_surf.get("cli") if isinstance(cli_surf.get("cli"), dict) else None
        cmd = cli.get("command") if isinstance(cli, dict) else None
        if not isinstance(cmd, str) or not cmd:
            issues.append(_issue("NF-CAB-004", "stale",
                                 f"{label}: 能力注册表条目没有 CLI 命令（registry 漂移）", label))
        elif cmd.replace("-", "") != "".join(spec["command_path"]).replace("-", ""):
            issues.append(_issue("NF-CAB-004", "stale",
                                 f"{label}: command_path 与能力注册表 CLI 命令 {cmd} 不一致", label))
        if digest(entry) != spec["registry_entry_digest"]:
            issues.append(_issue("NF-CAB-004", "stale",
                                 f"{label}: 能力注册表条目内容已变化（registry_entry_digest 不符，旧绑定过期）", label))
        if not isinstance(entry.get("summary"), str) or not entry["summary"].strip():
            issues.append(_issue("NF-CAB-003", "integrity",
                                 f"{label}: 能力注册表条目 summary 缺失/非法（不能生成 description）", label))
        meta_entry = _find_action(parser_obj, spec["command_path"])
        if meta_entry is None:
            issues.append(_issue("NF-CAB-004", "stale",
                                 f"{label}: parser 子命令已不存在：{' '.join(spec['command_path'])}", label))
            continue
        meta = _leaf_meta(meta_entry)
        meta_by_path[tuple(spec["command_path"])] = meta
        if digest(meta) != spec["parser_digest"]:
            issues.append(_issue("NF-CAB-004", "stale",
                                 f"{label}: parser 命令描述/参数已变化（parser_digest 不符，旧绑定过期）", label))
        err = _parse_template(parser_obj, spec["command_template"], spec["command_path"])
        if err is not None:
            issues.append(_issue("NF-CAB-004", "stale",
                                 f"{label}: 模板命令不被当前 parser 接受：{err}", label))
    return {"issues": issues, "meta_by_path": meta_by_path}


def _raise_for_issues(issues: list[dict]) -> None:
    integrity = [i for i in issues if i["kind"] == "integrity"]
    if integrity:
        raise _invalid(integrity[0]["message"])
    stale = [i for i in issues if i["kind"] == "stale"]
    if stale:
        raise _stale(stale[0]["message"])


def _materialize_action(spec: dict, entry: dict) -> dict:
    summary = entry.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise _invalid("能力注册表条目 summary 缺失/非法：" + spec["id"])
    ann = entry.get("annotations") if isinstance(entry.get("annotations"), dict) else {}
    capability = entry.get("capability")
    if not isinstance(capability, str):
        capability = None
    consent = bool(entry.get("consent_required", False))
    return {
        "id": spec["id"],
        "title": spec["title"],
        "description": summary,
        "shortcut": spec["shortcut"],
        "command_template": spec["command_template"],
        "command_path": list(spec["command_path"]),
        "object_kinds": sorted(spec["object_kinds"]),
        "requires": ["consent"] if consent else [],
        "enabled": True,
        "read_only": bool(ann.get("readOnlyHint", False)),
        "consent_required": consent,
        "capability": capability,
    }


def _source(type_: str, path: str, pointer: str, digest_hex: str) -> dict:
    return {"type": type_, "path": path, "pointer": pointer, "digest": digest_hex}


# ---------------------------------------------------------------- bar / search / select / list

def build_bar(selection: dict, *, bindings_path: Any = None, registry_path: Any = None,
              parser: Any = None, repo: Path | None = None) -> dict:
    """从当前能力注册表/parser/bindings 生成 nf-context-action-bar/1（只含该 kind 的可用动作）。"""
    err = _selection_error(selection)
    if err is not None:
        raise _usage(err)
    repo_path = Path(repo or repo_root()).resolve()
    loaded = _load_bindings(bindings_path, repo_path)
    doc = loaded["doc"]
    reg = _load_registry(registry_path, repo_path)
    parser_obj = _get_parser(parser)
    info = _inspect_authority(doc, reg, parser_obj)
    _raise_for_issues(info["issues"])
    kind = selection["kind"]
    defined = {k["kind"]: k for k in doc["object_kinds"]}
    known = kind in defined
    actions: list[dict] = []
    sources: dict[tuple, dict] = {}
    sources[("bindings", loaded["label"], "", loaded["sha256"])] = _source(
        "bindings", loaded["label"], "", loaded["sha256"])
    sources[("registry", reg["label"], "", reg["sha256"])] = _source(
        "registry", reg["label"], "", reg["sha256"])
    for spec in doc["actions"]:
        if kind not in spec["object_kinds"]:
            continue
        entry = reg["by_name"][spec["id"]]
        actions.append(_materialize_action(spec, entry))
        idx = reg["index"][spec["id"]]
        reg_source = _source("registry", reg["label"], f"/entries/{idx}", digest(entry))
        sources[(reg_source["type"], reg_source["path"], reg_source["pointer"], reg_source["digest"])] = reg_source
        meta = info["meta_by_path"][tuple(spec["command_path"])]
        par_source = _source("parser", PARSER_REL,
                             "/subcommands/" + "/".join(spec["command_path"]), digest(meta))
        sources[(par_source["type"], par_source["path"], par_source["pointer"], par_source["digest"])] = par_source
    if known:
        message = f"对象 kind={kind}（id={selection['id']}）有 {len(actions)} 个可用动作"
    else:
        message = f"未知对象类型 kind={kind}：没有登记可用动作（不显示其它对象专属动作）"
    rec: dict[str, Any] = {
        "schema": "nf-context-action-bar/1",
        "selection": dict(selection),
        "actions": actions,
        "count": len(actions),
        "known_kind": known,
        "message": message,
        "registry_digest": reg["digest"],
        "registry_version": reg["version"],
        "bindings_digest": doc["bindings_digest"],
        "sources": [sources[k] for k in sorted(sources)],
    }
    rec["bar_digest"] = digest(rec)
    return rec


def state_path(root: Path | str) -> Path:
    return Path(root) / "context-action-bar" / "selection.json"


def load_state(root: Path | str | None) -> dict | None:
    if root is None:
        return None
    sp = state_path(root)
    if not sp.exists():
        return None
    if not sp.is_file():
        raise _invalid("selection 状态不是普通文件：" + str(sp))
    try:
        raw = sp.read_bytes()
    except OSError as exc:
        raise _invalid("selection 状态不可读：" + str(exc)) from exc
    if len(raw) > 65536:
        raise _invalid("selection 状态超过 64KiB")
    if raw.startswith(BOM):
        raise _invalid("selection 状态带 BOM")
    if b"\r\n" in raw or b"\r" in raw:
        raise _invalid("selection 状态必须使用 LF 换行（不得 CRLF/CR）")
    try:
        state = loads_strict(raw)
    except Exception as exc:
        raise _invalid("selection 状态不是合法严格 JSON：" + str(exc)[:200]) from exc
    if not isinstance(state, dict) or set(state) != STATE_KEYS:
        raise _invalid("selection 状态字段集合不符 closed schema")
    if state.get("schema") != "nf-context-action-bar-selection/1":
        raise _invalid("selection 状态 schema 必须为 nf-context-action-bar-selection/1")
    err = _selection_error(state.get("selection"))
    if err is not None:
        raise _invalid("selection 状态非法：" + err)
    if not _valid_at(state.get("updated_at")):
        raise _invalid("selection 状态 updated_at 非法")
    if not _is_hex64(state.get("selection_digest")):
        raise _invalid("selection 状态 selection_digest 必须为 hex64")
    if digest({k: v for k, v in state.items() if k != "selection_digest"}) != state["selection_digest"]:
        raise _invalid("selection 状态 selection_digest 不复算（被篡改）")
    return state


def _not_found(kind: str, key: str, searched: list[str]) -> AppError:
    if kind == "selection":
        msg = "尚未选择对象（无持久 selection）：先运行 nf context-action-bar select --kind KIND --id ID"
    else:
        msg = f"verify 未找到对象 kind：{key}（未登记，不编造动作）"
    rec: dict[str, Any] = {
        "schema": "nf-context-action-bar-not-found/1",
        "state": "not_found",
        "context": {"kind": kind, "key": key},
        "found": False,
        "message": msg,
        "searched": searched,
    }
    rec["not_found_digest"] = digest(rec)
    return AppError("NF-CAB-002", message=msg, result=rec)


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise _usage("写入 selection 状态失败：" + str(exc)) from exc


def select(kind: Any, ident: Any, digest_hex: Any = None, *, root: Path | str | None = None,
           at: str | None = None, bindings_path: Any = None, repo: Path | None = None) -> dict:
    selection = _make_selection(kind, ident, digest_hex)
    if at is not None and not _valid_at(at):
        raise _usage("--at 必须为带时区的 ISO8601")
    if root is None:
        raise _usage("select 需要数据根（--root 或 NFSTUDIO_HOME）")
    repo_path = Path(repo or repo_root()).resolve()
    _load_bindings(bindings_path, repo_path)  # bindings 无效 fail-closed，不写状态
    sp = state_path(root)
    existing = load_state(root)  # 损坏/被篡改 -> 003，不覆盖
    if existing is not None and existing["selection"] == selection:
        rec: dict[str, Any] = {
            "schema": "nf-context-action-bar-select/1", "action": "select",
            "changed": False, "already": True, "state": existing, "state_path": str(sp),
        }
        rec["select_digest"] = digest(rec)
        return rec
    state: dict[str, Any] = {
        "schema": "nf-context-action-bar-selection/1",
        "selection": selection,
        "updated_at": at if at is not None else _utc_now(),
    }
    state["selection_digest"] = digest(state)
    _atomic_write(sp, canonical_bytes(state) + b"\n")
    rec = {
        "schema": "nf-context-action-bar-select/1", "action": "select",
        "changed": True, "already": False, "state": state, "state_path": str(sp),
    }
    rec["select_digest"] = digest(rec)
    return rec


def _resolve_selection(root: Path | str | None, kind: str | None, ident: str | None,
                       digest_hex: str | None) -> dict:
    if kind is not None or ident is not None or digest_hex is not None:
        if kind is None or ident is None:
            raise _usage("显式对象需同时给 --kind 与 --id（--digest 可选）")
        return _make_selection(kind, ident, digest_hex)
    state = load_state(root)
    if state is None:
        raise _not_found("selection", "current", [STATE_REL])
    return state["selection"]


def bar(root: Path | str | None = None, *, kind: str | None = None, ident: str | None = None,
        digest_hex: str | None = None, bindings_path: Any = None, registry_path: Any = None,
        parser: Any = None, repo: Path | None = None) -> dict:
    selection = _resolve_selection(root, kind, ident, digest_hex)
    return build_bar(selection, bindings_path=bindings_path, registry_path=registry_path,
                     parser=parser, repo=repo)


def search(root: Path | str | None = None, query: Any = None, *, kind: str | None = None,
           ident: str | None = None, digest_hex: str | None = None, bindings_path: Any = None,
           registry_path: Any = None, parser: Any = None, repo: Path | None = None) -> dict:
    if not isinstance(query, str) or len(query) > 200 or "\n" in query or "\r" in query or "\x00" in query:
        raise _usage("--query 必须为 0..200 字符且不含换行/NUL")
    rec_bar = bar(root, kind=kind, ident=ident, digest_hex=digest_hex, bindings_path=bindings_path,
                  registry_path=registry_path, parser=parser, repo=repo)
    needle = query.strip().lower()
    if needle == "":
        matches: list[dict] = []
    else:
        fields = ("id", "title", "description", "shortcut")
        matches = [a for a in rec_bar["actions"] if any(needle in str(a[f]).lower() for f in fields)]
    rec: dict[str, Any] = {
        "schema": "nf-context-action-bar-search/1",
        "selection": rec_bar["selection"],
        "query": query,
        "matches": matches,
        "count": len(matches),
        "total_available": rec_bar["count"],
        "bar_digest": rec_bar["bar_digest"],
    }
    rec["search_digest"] = digest(rec)
    return rec


def list_view(root: Path | str | None = None, *, bindings_path: Any = None, registry_path: Any = None,
              parser: Any = None, repo: Path | None = None) -> dict:
    repo_path = Path(repo or repo_root()).resolve()
    loaded = _load_bindings(bindings_path, repo_path)
    doc = loaded["doc"]
    reg = _load_registry(registry_path, repo_path)
    parser_obj = _get_parser(parser)
    info = _inspect_authority(doc, reg, parser_obj)
    _raise_for_issues(info["issues"])
    state = load_state(root)
    kinds_out: list[dict] = []
    for k in doc["object_kinds"]:
        acts = []
        for spec in doc["actions"]:
            if k["kind"] in spec["object_kinds"]:
                acts.append({"id": spec["id"], "title": spec["title"], "shortcut": spec["shortcut"]})
        kinds_out.append({
            "kind": k["kind"], "title": k["title"], "description": k["description"],
            "action_count": len(acts), "actions": acts,
        })
    rec: dict[str, Any] = {
        "schema": "nf-context-action-bar-list/1",
        "selection": state["selection"] if state is not None else None,
        "kinds": kinds_out,
        "bindings_digest": doc["bindings_digest"],
        "registry_digest": reg["digest"],
    }
    rec["list_digest"] = digest(rec)
    return rec


# ---------------------------------------------------------------- verify

def _validate_bar_shape(doc: Any) -> str | None:
    if not isinstance(doc, dict) or set(doc) != BAR_KEYS:
        return "bar 记录字段集合不符 closed schema"
    if doc.get("schema") != "nf-context-action-bar/1":
        return "bar.schema 必须为 nf-context-action-bar/1"
    err = _selection_error(doc.get("selection"))
    if err is not None:
        return "bar.selection 非法：" + err
    actions = doc.get("actions")
    if not isinstance(actions, list) or len(actions) > 256:
        return "bar.actions 必须为数组"
    for a in actions:
        aerr = _validate_action_shape(a)
        if aerr is not None:
            return "bar." + aerr
    if not isinstance(doc.get("count"), int) or isinstance(doc.get("count"), bool) or doc["count"] != len(actions):
        return "bar.count 必须等于 actions 数量"
    if not isinstance(doc.get("known_kind"), bool):
        return "bar.known_kind 必须为布尔"
    if not isinstance(doc.get("message"), str) or not doc["message"]:
        return "bar.message 必须为非空字符串"
    if not _is_hex64(doc.get("registry_digest")) or not _is_hex64(doc.get("bindings_digest")):
        return "bar.registry_digest/bindings_digest 必须为 hex64"
    if not isinstance(doc.get("registry_version"), str) or not doc["registry_version"]:
        return "bar.registry_version 必须为非空字符串"
    sources = doc.get("sources")
    if not isinstance(sources, list) or not sources:
        return "bar.sources 必须为非空数组"
    for s in sources:
        if not isinstance(s, dict) or set(s) != SOURCE_KEYS or s.get("type") not in SOURCE_TYPES:
            return "bar.sources 条目非法"
        if not isinstance(s.get("path"), str) or not s["path"] or not isinstance(s.get("pointer"), str):
            return "bar.sources path/pointer 非法"
        if not _is_hex64(s.get("digest")):
            return "bar.sources digest 必须为 hex64"
    if not _is_hex64(doc.get("bar_digest")):
        return "bar.bar_digest 必须为 hex64"
    if digest({k: v for k, v in doc.items() if k != "bar_digest"}) != doc["bar_digest"]:
        return "bar.bar_digest 不复算（bar 记录被篡改）"
    if doc["known_kind"] is False and doc["count"] != 0:
        return "bar.known_kind=false 时 actions 必须为空"
    return None


def render_issue_lines(issues: list[dict]) -> str:
    if not issues:
        return "(无 issues)"
    return "\n".join("  - [" + i["code"] + "/" + i["kind"] + "] " + i["message"] for i in issues)


def verify(*, root: Path | str | None = None, target: str | None = None, bar_file: str | None = None,
           expect_digest: str | None = None, bindings_path: Any = None, registry_path: Any = None,
           parser: Any = None, repo: Path | None = None) -> dict:
    repo_path = Path(repo or repo_root()).resolve()
    if expect_digest is not None and not _is_hex64(expect_digest):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    if bar_file is not None and target is not None:
        raise _usage("verify 的 TARGET 与 --bar 不能同时给出")
    issues: list[dict] = []
    bindings_digest: str | None = None
    registry_digest: str | None = None
    kinds_count = 0
    actions_count = 0
    scope = "all"
    target_out: str | None = target
    parser_obj = _get_parser(parser)
    doc: dict | None = None
    reg: dict | None = None
    loaded = None
    try:
        loaded = _load_bindings(bindings_path, repo_path)
        doc = loaded["doc"]
        bindings_digest = doc["bindings_digest"]
    except AppError as exc:
        issues.append(_issue("NF-CAB-003", "integrity", "bindings 无效/被篡改：" + exc.message, "bindings"))
    try:
        reg = _load_registry(registry_path, repo_path)
        registry_digest = reg["digest"]
    except AppError as exc:
        issues.append(_issue("NF-CAB-003", "integrity", "能力注册表无效/被篡改：" + exc.message, "registry"))
    if bar_file is not None:
        scope = "bar"
        target_out = "stdin" if bar_file == "-" else str(bar_file)
        try:
            raw = sys.stdin.buffer.read() if bar_file == "-" else Path(bar_file).read_bytes()
        except OSError as exc:
            raise _usage("读取 --bar 文件失败：" + str(exc)) from exc
        bar_doc: Any = None
        if len(raw) > 2_000_000:
            issues.append(_issue("NF-CAB-003", "integrity", "bar 文件超过 2MiB", "bar"))
        elif raw.startswith(BOM):
            issues.append(_issue("NF-CAB-003", "integrity", "bar 文件带 BOM", "bar"))
        else:
            try:
                bar_doc = loads_strict(raw)
            except Exception as exc:
                issues.append(_issue("NF-CAB-003", "integrity",
                                     "bar 文件不是合法严格 JSON：" + str(exc)[:200], "bar"))
        if bar_doc is not None:
            berr = _validate_bar_shape(bar_doc)
            if berr is not None:
                issues.append(_issue("NF-CAB-003", "integrity", "bar 记录非法：" + berr, "bar"))
            else:
                kinds_count = 1
                actions_count = len(bar_doc["actions"])
                if doc is not None and reg is not None:
                    try:
                        expected = build_bar(bar_doc["selection"], bindings_path=str(loaded["path"]),
                                             registry_path=str(reg["path"]), parser=parser_obj, repo=repo_path)
                        if canonical_bytes(expected) != canonical_bytes(bar_doc):
                            issues.append(_issue("NF-CAB-003", "integrity",
                                                 "bar 内容与当前权威源重建结果不一致（被篡改/重签）", "bar"))
                    except AppError as exc:
                        if exc.code == "NF-CAB-004":
                            issues.append(_issue("NF-CAB-004", "stale",
                                                 "bar 的权威源已过期：" + exc.message, "bar"))
                        elif exc.code == "NF-CAB-002":
                            issues.append(_issue("NF-CAB-004", "stale",
                                                 "bar 引用的对象/来源已不存在：" + exc.message, "bar"))
                        else:
                            issues.append(_issue("NF-CAB-003", "integrity",
                                                 "bar 无法由当前权威源重建：" + exc.message, "bar"))
    else:
        if target is not None:
            scope = "one"
            if doc is not None and target not in {k["kind"] for k in doc["object_kinds"]}:
                raise _not_found("verify_target", target, ["object_kinds"])
        if doc is not None and reg is not None:
            kf = {target} if target is not None else None
            info = _inspect_authority(doc, reg, parser_obj, kinds_filter=kf)
            issues.extend(info["issues"])
            for k in doc["object_kinds"]:
                if kf is None or k["kind"] in kf:
                    kinds_count += 1
            for spec in doc["actions"]:
                if kf is None or (set(spec["object_kinds"]) & kf):
                    actions_count += 1
        try:
            state = load_state(root)
            if state is not None and doc is not None:
                if state["selection"]["kind"] not in {k["kind"] for k in doc["object_kinds"]}:
                    pass  # 未知 kind 是合法选择（bar 空动作诚实说明），不是损坏
        except AppError as exc:
            issues.append(_issue("NF-CAB-003", "integrity", "selection 状态无效/被篡改：" + exc.message, "selection"))

    def make_report() -> dict:
        invalid_n = sum(1 for i in issues if i["kind"] == "integrity")
        stale_n = sum(1 for i in issues if i["kind"] == "stale")
        state_s = "invalid" if invalid_n else ("stale" if stale_n else "current")
        rec: dict[str, Any] = {
            "schema": "nf-context-action-bar-verify/1",
            "state": state_s,
            "verified": state_s == "current",
            "scope": scope,
            "target": target_out,
            "counts": {"kinds": kinds_count, "actions": actions_count, "issues": len(issues),
                       "invalid": invalid_n, "stale": stale_n},
            "issues": list(issues),
            "bindings_digest": bindings_digest,
            "registry_digest": registry_digest,
        }
        rec["verify_digest"] = digest(rec)
        return rec

    report = make_report()
    if expect_digest is not None and report["verify_digest"] != expect_digest:
        issues.append(_issue("NF-CAB-004", "stale",
                             "--expect-digest 与 verify_digest 不符（动作条/绑定/注册表已变化）", "verify"))
        report = make_report()
    return report
