"""V7-72 就地帮助（nf-inline-help/1）：按对象/话题/错误码从权威数据生成小把手。

数据来源：真实 CLI parser 的 help/description/subcommands、schema 的 title/description、
error_codes.json 的 message/fix、app/fixtures/inline_help/bindings.json 的绑定（topic →
help_command / schema / error_codes / 安全只读 example_argv；source digest 钉住）。
不手写独立长帮助文案；未绑定或未登记一律 NF-IHL-002 not_found，不编造。
纯 Python（stdlib + canonical/errors/paths）；未接 Rust op / MCP / Studio / TUI。"""
from __future__ import annotations

import argparse
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .paths import cli_dir, fixtures_dir, repo_root, schema_dir

SCHEMA_FILES = {
    "help": "nf-inline-help.schema.json",
    "hidden": "nf-inline-help-hidden.schema.json",
    "not_found": "nf-inline-help-not-found.schema.json",
    "settings": "nf-inline-help-settings.schema.json",
    "toggle": "nf-inline-help-toggle.schema.json",
    "do": "nf-inline-help-do.schema.json",
    "list": "nf-inline-help-list.schema.json",
    "verify": "nf-inline-help-verify.schema.json",
}
KINDS = ("object", "error", "topic")
DEFAULT_TOPIC = "inline-help"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
TOPIC_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
CODE_RE = re.compile(r"^NF-[A-Z0-9]+-[0-9]{3}$")

# 安全白名单：do 只允许这些只读子命令（按 parser 子命令路径）。不信任绑定的任意 argv。
SAFE_READONLY: frozenset[tuple[str, ...]] = frozenset({
    ("window-object", "list"),
    ("window-object", "verify"),
    ("window-object", "conflicts"),
    ("side-by-side", "list"),
    ("workspace-layout", "list"),
    ("permission", "list"),
    ("inline-help", "list"),
    ("inline-help", "verify"),
    ("inline-help", "hint"),
    ("inline-help", "show"),
})
BINDINGS_REL = "app/fixtures/inline_help/bindings.json"
PARSER_REL = "app/cli/nf_app/cli.py"
CODES_REL = "app/schema/error_codes.json"
SETTINGS_REL = "inline-help/settings.json"
TOPIC_KEYS = {"topic", "kind", "help_command", "schema_path", "error_codes", "error_digests",
              "example_command_path", "example_argv", "parser_digest", "schema_digest"}
ERROR_KEYS = {"error_code", "topic", "example_command_path", "example_argv"}
BINDINGS_KEYS = {"schema", "topics", "errors", "bindings_digest"}
HELP_KEYS = {"schema", "context", "title", "what", "next_steps", "example_command", "example_argv",
             "example_available", "enabled", "hidden", "sources", "help_digest"}
SOURCE_KEYS = {"type", "path", "pointer", "digest"}
SOURCE_TYPES = ("bindings", "parser", "schema", "error_codes")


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


def _usage(message: str) -> AppError:
    return AppError("NF-IHL-001", message=message)


def _invalid(message: str, result: Any = None) -> AppError:
    return AppError("NF-IHL-003", message=message, result=result)


def _stale(message: str, result: Any = None) -> AppError:
    return AppError("NF-IHL-004", message=message, result=result)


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


def _error_rows() -> list[dict]:
    """每次从 error_codes.json 现读（不缓存），确保 message/fix 变化能被 stale 检出。"""
    data = loads_strict((schema_dir() / "error_codes.json").read_bytes())
    if not isinstance(data, dict) or not isinstance(data.get("codes"), list):
        raise _invalid("error_codes.json 结构异常")
    return data["codes"]


def _rows_index(rows: list[dict]) -> dict[str, tuple[int, dict]]:
    out: dict[str, tuple[int, dict]] = {}
    for i, row in enumerate(rows):
        if isinstance(row, dict) and isinstance(row.get("code"), str):
            out.setdefault(row["code"], (i, row))
    return out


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


def _meta_of_action(action: Any) -> dict:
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


def _lead(text: str) -> str:
    for sep in ("；", "。", "\n"):
        if sep in text:
            return text.split(sep, 1)[0].strip() or text.strip()
    return text.strip()


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64.match(value))


# ---------------------------------------------------------------- bindings（数据绑定）

def _load_bindings(bindings_path: Any, repo: Path) -> dict:
    path = Path(bindings_path) if bindings_path else (repo / BINDINGS_REL)
    if not path.is_absolute():
        path = repo / path
    label = _rel_label(repo, path)
    if not path.is_file():
        raise _invalid("就地帮助 bindings 文件不存在：" + label)
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise _invalid("bindings 带 BOM：" + label)
    try:
        doc = loads_strict(raw)
    except Exception as exc:
        raise _invalid("bindings 不是合法严格 JSON：" + str(exc)) from exc
    if not isinstance(doc, dict) or set(doc) != BINDINGS_KEYS:
        raise _invalid("bindings 顶层字段必须恰为 " + ", ".join(sorted(BINDINGS_KEYS)))
    if doc.get("schema") != "nf-inline-help-bindings/1":
        raise _invalid("bindings schema 必须为 nf-inline-help-bindings/1")
    if not isinstance(doc.get("topics"), list) or not isinstance(doc.get("errors"), list):
        raise _invalid("bindings.topics/errors 必须为数组")
    if not _is_hex64(doc.get("bindings_digest")):
        raise _invalid("bindings_digest 必须为 64 位小写 hex")
    body = {"schema": doc["schema"], "topics": doc["topics"], "errors": doc["errors"]}
    if digest(body) != doc["bindings_digest"]:
        raise _invalid("bindings_digest 不复算（bindings 被篡改）", None)
    seen_topics: set[str] = set()
    for i, t in enumerate(doc["topics"]):
        label_i = f"topics[{i}]"
        if not isinstance(t, dict) or set(t) != TOPIC_KEYS:
            raise _invalid(f"bindings {label_i} 字段必须恰为 {sorted(TOPIC_KEYS)}")
        if not isinstance(t["topic"], str) or not TOPIC_RE.match(t["topic"]):
            raise _invalid(f"bindings {label_i}.topic 非法")
        if t["topic"] in seen_topics:
            raise _invalid(f"bindings topic 重复：{t['topic']}")
        seen_topics.add(t["topic"])
        if t["kind"] not in ("object", "topic"):
            raise _invalid(f"bindings {label_i}.kind 必须为 object|topic")
        hc = t["help_command"]
        if not isinstance(hc, list) or not hc or any(not isinstance(x, str) or not x or x.startswith("-") for x in hc):
            raise _invalid(f"bindings {label_i}.help_command 非法")
        if not isinstance(t["schema_path"], str) or not t["schema_path"] or "\\" in t["schema_path"] or t["schema_path"].startswith("/"):
            raise _invalid(f"bindings {label_i}.schema_path 必须为仓库相对 POSIX 路径")
        ec = t["error_codes"]
        if not isinstance(ec, list) or any(not isinstance(c, str) or not CODE_RE.match(c) for c in ec) or len(set(ec)) != len(ec):
            raise _invalid(f"bindings {label_i}.error_codes 非法")
        ed = t["error_digests"]
        if not isinstance(ed, dict) or set(ed) != set(ec) or any(not _is_hex64(v) for v in ed.values()):
            raise _invalid(f"bindings {label_i}.error_digests 必须与 error_codes 一一对应且为 hex64")
        if not _is_hex64(t["parser_digest"]) or not _is_hex64(t["schema_digest"]):
            raise _invalid(f"bindings {label_i} parser_digest/schema_digest 必须为 hex64")
        _validate_binding_example_shape(t["example_command_path"], t["example_argv"], f"bindings {label_i}")
    for i, e in enumerate(doc["errors"]):
        label_i = f"errors[{i}]"
        if not isinstance(e, dict) or set(e) != ERROR_KEYS:
            raise _invalid(f"bindings {label_i} 字段必须恰为 {sorted(ERROR_KEYS)}")
        if not isinstance(e["error_code"], str) or not CODE_RE.match(e["error_code"]):
            raise _invalid(f"bindings {label_i}.error_code 非法")
        if e["topic"] not in seen_topics:
            raise _invalid(f"bindings {label_i}.topic 未指向已定义 topic")
        tb = next(t for t in doc["topics"] if t["topic"] == e["topic"])
        if e["error_code"] not in tb["error_codes"]:
            raise _invalid(f"bindings {label_i}.error_code 必须属于所指向 topic 的 error_codes")
        _validate_binding_example_shape(e["example_command_path"], e["example_argv"], f"bindings {label_i}")
    if len({e["error_code"] for e in doc["errors"]}) != len(doc["errors"]):
        raise _invalid("bindings.errors.error_code 重复")
    return {"doc": doc, "path": path, "label": label}


def _validate_binding_example_shape(cmd_path: Any, argv: Any, label: str) -> None:
    if cmd_path is None and argv is None:
        return
    if not isinstance(cmd_path, list) or not cmd_path or any(not isinstance(x, str) or not x for x in cmd_path):
        raise _invalid(f"{label}.example_command_path 与 example_argv 必须同为 null 或同为非空数组")
    if not isinstance(argv, list) or not argv or any(not isinstance(x, str) or not x for x in argv):
        raise _invalid(f"{label}.example_argv 必须为非空字符串数组")
    if any(x == "--root" or x.startswith("--root=") for x in argv):
        raise _invalid(f"{label}.example_argv 不得携带 --root（由 do 注入当前 root）")


def _find_topic(doc: dict, topic: str, kind: str | None = None) -> tuple[int, dict] | None:
    for i, t in enumerate(doc["topics"]):
        if t["topic"] == topic and (kind is None or t["kind"] == kind):
            return i, t
    return None


# ---------------------------------------------------------------- 来源校验 + 示例校验

def _parse_example(parser: Any, argv: list[str], command_path: list[str]):
    ns = parser.parse_args(list(argv))
    cur = parser
    for name in command_path:
        sub_action = None
        for action in cur._actions:
            if isinstance(action, argparse._SubParsersAction):
                sub_action = action
                break
        if sub_action is None or name not in sub_action.choices:
            raise ValueError("missing subcommand: " + name)
        if getattr(ns, sub_action.dest, None) != name:
            raise ValueError("argv 的子命令不是 " + name)
        cur = sub_action.choices[name]
    return ns


def _check_example(parser: Any, command_path: Any, argv: Any, label: str) -> tuple[list[dict], str | None]:
    issues: list[dict] = []
    if argv is None:
        if command_path is not None:
            issues.append(_issue("NF-IHL-003", "integrity", f"{label}: example_argv 为 null 但 example_command_path 非空", label))
        return issues, None
    cp = tuple(command_path or [])
    if cp not in SAFE_READONLY:
        issues.append(_issue("NF-IHL-003", "integrity", f"{label}: 示例不在安全只读白名单内：{list(cp)}", label))
    if any(x == "--root" or x.startswith("--root=") for x in argv):
        issues.append(_issue("NF-IHL-003", "integrity", f"{label}: 示例不得携带 --root", label))
    if _find_action(parser, list(cp)) is None:
        issues.append(_issue("NF-IHL-004", "stale", f"{label}: 示例子命令已不存在：{' '.join(cp)}", label))
        return issues, None
    try:
        _parse_example(parser, argv, list(cp))
    except BaseException as exc:  # argparse 失败/SystemExit 一律视为示例失效
        reason = str(exc).strip() or type(exc).__name__
        if not isinstance(exc, (SystemExit, Exception)):
            raise
        issues.append(_issue("NF-IHL-003", "integrity", f"{label}: 示例命令不被当前 parser 接受：{reason[:300]}", label))
        return issues, None
    return issues, "nf " + shlex.join(argv)


def _inspect_topic(t: dict, idx: int, parser: Any, rows_index: dict, repo: Path) -> dict:
    label = "topics/" + t["topic"]
    issues: list[dict] = []
    action = _find_action(parser, t["help_command"])
    meta = None
    if action is None:
        issues.append(_issue("NF-IHL-004", "stale", f"{label}: parser help 命令已不存在：{' '.join(t['help_command'])}", label))
    else:
        meta = _meta_of_action(action)
        if digest(meta) != t["parser_digest"]:
            issues.append(_issue("NF-IHL-004", "stale", f"{label}: parser help 已变化（parser_digest 不符，旧绑定过期）", label))
    schema_path = (repo / t["schema_path"])
    schema_doc = None
    schema_raw = b""
    try:
        resolved = schema_path.resolve()
        resolved.relative_to(repo.resolve())
    except (ValueError, OSError):
        issues.append(_issue("NF-IHL-003", "integrity", f"{label}: schema_path 越出仓库：{t['schema_path']}", label))
        resolved = None
    if resolved is not None:
        if not resolved.is_file():
            issues.append(_issue("NF-IHL-004", "stale", f"{label}: schema 文件缺失：{t['schema_path']}", label))
        else:
            schema_raw = resolved.read_bytes()
            if sha256_hex(schema_raw) != t["schema_digest"]:
                issues.append(_issue("NF-IHL-004", "stale", f"{label}: schema 内容已变化（schema_digest 不符）", label))
            try:
                parsed = loads_strict(schema_raw)
                if isinstance(parsed, dict):
                    schema_doc = parsed
            except Exception:
                issues.append(_issue("NF-IHL-003", "integrity", f"{label}: schema 不是合法严格 JSON", label))
    for code in t["error_codes"]:
        found = rows_index.get(code)
        if found is None:
            issues.append(_issue("NF-IHL-004", "stale", f"{label}: error_codes.json 已无错误码 {code}（旧绑定过期）", label))
        elif digest(found[1]) != t["error_digests"].get(code):
            issues.append(_issue("NF-IHL-004", "stale", f"{label}: 错误码 {code} 的 message/fix 已变化（旧绑定过期）", label))
    ex_issues, ex_cmd = _check_example(parser, t["example_command_path"], t["example_argv"], label)
    issues.extend(ex_issues)
    return {"issues": issues, "action": action, "meta": meta, "schema_doc": schema_doc,
            "schema_raw": schema_raw, "schema_rel": t["schema_path"], "example_command": ex_cmd}


def _inspect_error_binding(eb: dict, topic_index: dict[str, tuple[int, dict]], parser: Any, rows_index: dict, repo: Path) -> list[dict]:
    label = "errors/" + eb["error_code"]
    issues: list[dict] = []
    found_topic = topic_index.get(eb["topic"])
    if found_topic is None:
        issues.append(_issue("NF-IHL-003", "integrity", f"{label}: 指向的 topic 不存在：{eb['topic']}", label))
        return issues
    tidx, t = found_topic
    issues.extend(_inspect_topic(t, tidx, parser, rows_index, repo)["issues"])
    found_row = rows_index.get(eb["error_code"])
    if found_row is None:
        issues.append(_issue("NF-IHL-004", "stale", f"{label}: error_codes.json 已无此错误码", label))
    elif digest(found_row[1]) != t["error_digests"].get(eb["error_code"]):
        issues.append(_issue("NF-IHL-004", "stale", f"{label}: 错误码 message/fix 已变化（旧绑定过期）", label))
    ex_issues, _ = _check_example(parser, eb["example_command_path"], eb["example_argv"], label)
    issues.extend(ex_issues)
    return issues


def _raise_for_issues(issues: list[dict]) -> None:
    integrity = [i for i in issues if i["kind"] == "integrity"]
    if integrity:
        raise _invalid(integrity[0]["message"])
    stale = [i for i in issues if i["kind"] == "stale"]
    if stale:
        raise _stale(stale[0]["message"])


# ---------------------------------------------------------------- not_found / 来源

def _not_found(kind: str, key: str, searched: list[str]) -> AppError:
    if kind == "error":
        msg = f"未找到就地帮助：error_codes.json 无错误码 {key}（不编造帮助）"
    else:
        msg = f"未找到就地帮助：bindings.topics 无 {kind} 话题 {key}（不编造帮助）"
    rec: dict[str, Any] = {"schema": "nf-inline-help-not-found/1", "state": "not_found",
                           "context": {"kind": kind, "key": key}, "found": False,
                           "message": msg, "searched": searched}
    rec["not_found_digest"] = digest(rec)
    return AppError("NF-IHL-002", message=msg, result=rec)


def _source(type_: str, path: str, pointer: str, digest_hex: str) -> dict:
    return {"type": type_, "path": path, "pointer": pointer, "digest": digest_hex}


def _topic_sources(t: dict, idx: int, bindings_label: str, rows_index: dict, meta: dict | None, schema_rel: str, schema_raw: bytes) -> list[dict]:
    sources = [
        _source("bindings", bindings_label, f"/topics/{idx}", digest(t)),
        _source("parser", PARSER_REL, "/subcommands/" + "/".join(t["help_command"]),
                digest(meta) if meta is not None else t["parser_digest"]),
        _source("schema", schema_rel, "", sha256_hex(schema_raw) if schema_raw else t["schema_digest"]),
    ]
    for code in t["error_codes"]:
        hit = rows_index.get(code)
        if hit is not None:
            sources.append(_source("error_codes", CODES_REL, f"/codes/{hit[0]}", digest(hit[1])))
    # 去重 + 固定顺序
    uniq: dict[tuple, dict] = {}
    for s in sources:
        uniq[(s["type"], s["path"], s["pointer"], s["digest"])] = s
    return [uniq[k] for k in sorted(uniq)]


# ---------------------------------------------------------------- 生成 help

def build_help(kind: str, key: str, *, bindings_path: Any = None, parser: Any = None, repo: Path | None = None,
               settings: dict | None = None) -> dict:
    """从当前 parser / schema / error_codes / bindings 生成 nf-inline-help/1 记录（不看开关）。"""
    if kind not in KINDS:
        raise _usage("就地帮助上下文 kind 必须为 object|error|topic")
    if not isinstance(key, str) or not key or key != key.strip() or len(key) > 160:
        raise _usage("就地帮助上下文 key 必须为 1..160 字符且无首尾空白")
    repo = Path(repo or repo_root()).resolve()
    loaded = _load_bindings(bindings_path, repo)
    doc = loaded["doc"]
    label = loaded["label"]
    parser_obj = _get_parser(parser)
    rows = _error_rows()
    rows_index = _rows_index(rows)
    if kind == "error":
        hit = rows_index.get(key)
        if hit is None:
            raise _not_found("error", key, ["error_codes"])
        row_idx, row = hit
        sources = [_source("error_codes", CODES_REL, f"/codes/{row_idx}", digest(row))]
        title = key
        what = str(row.get("message", ""))
        next_steps = [str(row.get("fix", ""))]
        example_cmd: str | None = None
        eb = next((e for e in doc["errors"] if e["error_code"] == key), None)
        if eb is not None:
            tinfo = _find_topic(doc, eb["topic"])
            assert tinfo is not None
            tidx, t = tinfo
            info = _inspect_topic(t, tidx, parser_obj, rows_index, repo)
            ex_issues, ex_cmd = _check_example(parser_obj, eb["example_command_path"], eb["example_argv"], "errors/" + key)
            _raise_for_issues(info["issues"] + ex_issues)
            sources = _topic_sources(t, tidx, label, rows_index, info["meta"], info["schema_rel"], info["schema_raw"]) + sources
            title = f"{key} · {t['topic']}"
            next_steps.append("查看相关命令的完整帮助：nf " + shlex.join(t["help_command"]) + " --help")
            example_cmd = ex_cmd
            if example_cmd:
                next_steps.append(f"一键执行只读示例：nf --json inline-help do --error {key}")
        else:
            next_steps.append("该错误码暂未绑定安全只读示例（无 example）；请先按上面的修复建议操作。")
        uniq: dict[tuple, dict] = {}
        for s in sources:
            uniq[(s["type"], s["path"], s["pointer"], s["digest"])] = s
        sources = [uniq[k] for k in sorted(uniq)]
        title_s, what_s, steps = title, what, next_steps
        argv_out: list[str] = list(eb["example_argv"]) if (eb is not None and example_cmd is not None) else []
    else:
        tinfo = _find_topic(doc, key, kind)
        if tinfo is None:
            raise _not_found(kind, key, ["topics"])
        tidx, t = tinfo
        info = _inspect_topic(t, tidx, parser_obj, rows_index, repo)
        _raise_for_issues(info["issues"])
        action = info["action"]
        schema_doc = info["schema_doc"] or {}
        help_text = str((getattr(action, "help", None) if action is not None else "") or getattr(action, "description", None) or "")
        schema_title = schema_doc.get("title") if isinstance(schema_doc.get("title"), str) else ""
        schema_desc = schema_doc.get("description") if isinstance(schema_doc.get("description"), str) else ""
        title_s = schema_title or _lead(help_text) or key
        what_s = schema_desc.strip() or help_text.strip() or schema_title or key
        sources = _topic_sources(t, tidx, label, rows_index, info["meta"], info["schema_rel"], info["schema_raw"])
        example_cmd = info["example_command"]
        steps = ["查看完整命令帮助：nf " + shlex.join(t["help_command"]) + " --help"]
        if example_cmd:
            steps.append(f"一键执行只读示例：nf --json inline-help do --{kind} {key}")
        else:
            steps.append("该话题未绑定安全只读示例（无 example）；请按完整帮助手动操作。")
        argv_out = list(t["example_argv"]) if example_cmd is not None else []
    rec: dict[str, Any] = {
        "schema": "nf-inline-help/1",
        "context": {"kind": kind, "key": key},
        "title": title_s,
        "what": what_s,
        "next_steps": steps,
        "example_command": example_cmd,
        "example_argv": argv_out,
        "example_available": example_cmd is not None,
        "enabled": True,
        "hidden": False,
        "sources": sources,
    }
    rec["help_digest"] = digest(rec)
    return rec


def _hidden_record(kind: str, key: str) -> dict:
    rec: dict[str, Any] = {"schema": "nf-inline-help-hidden/1", "context": {"kind": kind, "key": key},
                           "enabled": False, "hidden": True}
    rec["hidden_digest"] = digest(rec)
    return rec


def hint(kind: str, key: str | None = None, *, root: Path | str | None = None, bindings_path: Any = None,
         parser: Any = None, repo: Path | None = None, expect_digest: str | None = None) -> dict:
    key_in = key if key is not None else DEFAULT_TOPIC
    if kind not in KINDS and kind != "auto":
        raise _usage("就地帮助上下文 kind 必须为 object|error|topic")
    if not isinstance(key_in, str) or not key_in or key_in != key_in.strip() or len(key_in) > 160:
        raise _usage("就地帮助上下文 key 必须为 1..160 字符且无首尾空白")
    root_path = Path(root) if root is not None else None
    settings_rec, _persisted = load_settings(root_path)
    if not settings_rec["enabled"]:
        # 关闭即隐藏：不加载 bindings、不校验、不报错、不泄露帮助内容。
        hidden_kind = "error" if key_in.startswith("NF-") else "topic"
        if kind in KINDS:
            hidden_kind = kind
        return _hidden_record(hidden_kind, key_in)
    if kind == "auto":
        repo_path = Path(repo or repo_root()).resolve()
        loaded = _load_bindings(bindings_path, repo_path)
        tinfo = _find_topic(loaded["doc"], key_in)
        if tinfo is not None:
            kind = tinfo[1]["kind"]
        elif key_in.startswith("NF-"):
            kind = "error"
        else:
            raise _not_found("topic", key_in, ["topics"])
    rec = build_help(kind, key_in, bindings_path=bindings_path, parser=parser, repo=repo)
    if expect_digest is not None:
        if not _is_hex64(expect_digest):
            raise _usage("--expect-digest 必须为 64 位小写 hex")
        if rec["help_digest"] != expect_digest:
            raise _stale("就地帮助已变化：--expect-digest 与 help_digest 不符")
    return rec


# ---------------------------------------------------------------- settings（持久开关）

def _settings_path(root: Path | None) -> Path | None:
    if root is None:
        return None
    return Path(root) / "inline-help" / "settings.json"


def _default_settings() -> dict:
    rec: dict[str, Any] = {"schema": "nf-inline-help-settings/1", "enabled": True, "updated_at": None}
    rec["digest"] = digest(rec)
    return rec


def _validate_settings(rec: Any) -> None:
    if not isinstance(rec, dict) or set(rec) != {"schema", "enabled", "updated_at", "digest"}:
        raise _invalid("inline-help settings 字段非法（closed schema）")
    if rec["schema"] != "nf-inline-help-settings/1":
        raise _invalid("inline-help settings schema 非法")
    if not isinstance(rec["enabled"], bool):
        raise _invalid("inline-help settings.enabled 必须为布尔值")
    if rec["updated_at"] is not None and not _valid_at(rec["updated_at"]):
        raise _invalid("inline-help settings.updated_at 必须为 iso8601（或 null）")
    if not _is_hex64(rec["digest"]):
        raise _invalid("inline-help settings.digest 必须为 64 位小写 hex")
    body = {k: v for k, v in rec.items() if k != "digest"}
    if digest(body) != rec["digest"]:
        raise _invalid("inline-help settings.digest 不复算（settings 被篡改或损坏）")


def load_settings(root: Path | str | None) -> tuple[dict, bool]:
    path = _settings_path(Path(root) if root is not None else None)
    if path is None or not path.exists():
        return _default_settings(), False
    if not path.is_file():
        raise _invalid("inline-help settings 不是普通文件")
    try:
        if path.stat().st_size > 65536:
            raise _invalid("inline-help settings 超过 64KiB")
        raw = path.read_bytes()
    except OSError as exc:
        raise _invalid("inline-help settings 读取失败：" + str(exc)) from exc
    if raw.startswith(b"\xef\xbb\xbf"):
        raise _invalid("inline-help settings 带 BOM（损坏）")
    try:
        rec = loads_strict(raw)
    except Exception as exc:
        raise _invalid("inline-help settings 不是合法严格 JSON（损坏）：" + str(exc)[:200]) from exc
    _validate_settings(rec)
    return rec, True


def _atomic_write(path: Path, record: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = canonical_bytes(record) + b"\n"
        tmp = path.with_name("." + path.name + f".tmp-{os.getpid()}-{int(time.time() * 1000)}")
        try:
            with open(tmp, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
    except OSError as exc:
        raise AppError("NF-IHL-001", message="inline-help 写入失败：" + str(exc)) from exc


def toggle(root: Path | str | None, enable: bool, *, at: str | None = None) -> dict:
    if not isinstance(enable, bool):
        raise _usage("toggle enable 必须为 bool")
    if at is not None and not _valid_at(at):
        raise _usage("--at 必须为合法 ISO8601（带时区）")
    root_path = Path(root) if root is not None else None
    if root_path is None:
        raise _usage("inline-help 开关需要数据根（--root 或 NFSTUDIO_HOME）")
    current, persisted = load_settings(root_path)
    action = "enable" if enable else "disable"
    if persisted and current["enabled"] is enable:
        already = True
        changed = False
        settings_rec = current
    else:
        settings_rec = {"schema": "nf-inline-help-settings/1", "enabled": enable, "updated_at": at or _utc_now()}
        settings_rec["digest"] = digest(settings_rec)
        _atomic_write(root_path / "inline-help" / "settings.json", settings_rec)
        already = False
        changed = True
    rec: dict[str, Any] = {"schema": "nf-inline-help-toggle/1", "action": action, "changed": changed,
                           "already": already, "enabled": enable, "settings": settings_rec}
    rec["toggle_digest"] = digest(rec)
    return rec


# ---------------------------------------------------------------- list / verify

def _final_state(issues: list[dict]) -> str:
    if any(i["kind"] == "integrity" for i in issues):
        return "invalid"
    if any(i["kind"] == "stale" for i in issues):
        return "stale"
    return "current"


def _topic_title(info: dict) -> str | None:
    schema_doc = info.get("schema_doc") or {}
    t = schema_doc.get("title")
    if isinstance(t, str) and t:
        return t
    action = info.get("action")
    if action is not None and (getattr(action, "help", None) or getattr(action, "description", None)):
        return _lead(str(getattr(action, "help", None) or getattr(action, "description", None)))
    return None


def list_view(*, root: Path | str | None = None, bindings_path: Any = None, parser: Any = None, repo: Path | None = None) -> dict:
    repo_path = Path(repo or repo_root()).resolve()
    settings_rec, _persisted = load_settings(Path(root) if root is not None else None)
    loaded = _load_bindings(bindings_path, repo_path)
    doc = loaded["doc"]
    parser_obj = _get_parser(parser)
    rows_index = _rows_index(_error_rows())
    topic_index = {t["topic"]: (i, t) for i, t in enumerate(doc["topics"])}
    topics_out: list[dict] = []
    for i, t in enumerate(doc["topics"]):
        info = _inspect_topic(t, i, parser_obj, rows_index, repo_path)
        issues = info["issues"]
        state = _final_state(issues)
        ex_ok = info["example_command"] is not None and not issues
        topics_out.append({
            "topic": t["topic"], "kind": t["kind"], "title": _topic_title(info),
            "help_command": list(t["help_command"]), "schema_path": t["schema_path"],
            "error_codes": list(t["error_codes"]),
            "example_available": ex_ok,
            "example_command": info["example_command"] if ex_ok else None,
            "state": state, "issues": issues,
        })
    errors_out: list[dict] = []
    for eb in doc["errors"]:
        issues = _inspect_error_binding(eb, topic_index, parser_obj, rows_index, repo_path)
        state = _final_state(issues)
        _ex_issues, ex_cmd = _check_example(parser_obj, eb["example_command_path"], eb["example_argv"], "errors/" + eb["error_code"])
        ex_ok = ex_cmd is not None and not issues
        errors_out.append({
            "error_code": eb["error_code"], "topic": eb["topic"],
            "example_available": ex_ok, "example_command": ex_cmd if ex_ok else None,
            "state": state, "issues": issues,
        })
    rec: dict[str, Any] = {"schema": "nf-inline-help-list/1", "enabled": settings_rec["enabled"],
                           "count": len(topics_out), "topics": topics_out, "errors": errors_out}
    rec["list_digest"] = digest(rec)
    return rec


def _validate_help_structure(doc: Any) -> str | None:
    if not isinstance(doc, dict) or set(doc) != HELP_KEYS:
        return "help 记录字段集合不符 closed schema"
    if doc.get("schema") != "nf-inline-help/1":
        return "help.schema 必须为 nf-inline-help/1"
    ctx = doc.get("context")
    if not isinstance(ctx, dict) or set(ctx) != {"kind", "key"} or ctx.get("kind") not in KINDS or not isinstance(ctx.get("key"), str) or not ctx.get("key"):
        return "help.context 非法"
    if not isinstance(doc.get("title"), str) or not doc.get("title"):
        return "help.title 必须为非空字符串"
    if not isinstance(doc.get("what"), str) or not doc.get("what"):
        return "help.what 必须为非空字符串"
    steps = doc.get("next_steps")
    if not isinstance(steps, list) or not steps or any(not isinstance(s, str) or not s for s in steps):
        return "help.next_steps 必须为非空字符串数组"
    argv = doc.get("example_argv")
    if not isinstance(argv, list) or any(not isinstance(x, str) or not x for x in argv):
        return "help.example_argv 必须为字符串数组"
    if doc.get("example_command") is not None and not isinstance(doc.get("example_command"), str):
        return "help.example_command 必须为字符串或 null"
    if not isinstance(doc.get("example_available"), bool) or (doc["example_available"] is not (doc.get("example_command") is not None)):
        return "help.example_available 与 example_command 不一致"
    if doc.get("enabled") is not True or doc.get("hidden") is not False:
        return "help.enabled/hidden 非法"
    sources = doc.get("sources")
    if not isinstance(sources, list) or not sources:
        return "help.sources 必须为非空数组"
    for s in sources:
        if not isinstance(s, dict) or set(s) != SOURCE_KEYS or s.get("type") not in SOURCE_TYPES:
            return "help.sources 条目非法"
        if not isinstance(s.get("path"), str) or not isinstance(s.get("pointer"), str) or not _is_hex64(s.get("digest")):
            return "help.sources path/pointer/digest 非法"
    if not _is_hex64(doc.get("help_digest")):
        return "help.help_digest 必须为 hex64"
    body = {k: v for k, v in doc.items() if k != "help_digest"}
    if digest(body) != doc["help_digest"]:
        return "help_digest 不复算（help 记录被篡改）"
    return None


def _verify_help_doc(doc: Any, *, bindings_path: Any, parser: Any, repo: Path) -> list[dict]:
    issues: list[dict] = []
    err = _validate_help_structure(doc)
    if err is not None:
        issues.append(_issue("NF-IHL-003", "integrity", err, "help"))
        return issues
    ctx = doc["context"]
    try:
        regen = build_help(ctx["kind"], ctx["key"], bindings_path=bindings_path, parser=parser, repo=repo)
    except AppError as exc:
        if exc.code in ("NF-IHL-004",):
            issues.append(_issue("NF-IHL-004", "stale", "help 的权威源已过期：" + exc.message, "help"))
        elif exc.code == "NF-IHL-002":
            issues.append(_issue("NF-IHL-004", "stale", "help 引用的上下文已不存在：" + exc.message, "help"))
        else:
            issues.append(_issue("NF-IHL-003", "integrity", "help 无法由当前权威源重建：" + exc.message, "help"))
        return issues
    if canonical_bytes(regen) != canonical_bytes(doc):
        issues.append(_issue("NF-IHL-003", "integrity", "help 内容与当前权威源重建结果不一致（被篡改）", "help"))
    return issues


def verify(*, root: Path | str | None = None, target: str | None = None, help_file: str | None = None,
           expect_digest: str | None = None, bindings_path: Any = None, parser: Any = None, repo: Path | None = None) -> dict:
    repo_path = Path(repo or repo_root()).resolve()
    if expect_digest is not None and not _is_hex64(expect_digest):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    if help_file is not None and target is not None:
        raise _usage("verify 的 TARGET 与 --help-file 不能同时给出")
    issues: list[dict] = []
    enabled: bool | None = None
    settings_digest: str | None = None
    bindings_digest: str | None = None
    topics_count = 0
    errors_count = 0
    scope = "all"
    target_out: str | None = target
    parser_obj = _get_parser(parser)
    if help_file is not None:
        scope = "help"
        target_out = "stdin" if help_file == "-" else help_file
        try:
            raw = sys.stdin.buffer.read() if help_file == "-" else Path(help_file).read_bytes()
        except OSError as exc:
            raise AppError("NF-IHL-001", message="读取 --help-file 失败：" + str(exc)) from exc
        try:
            doc = loads_strict(raw)
        except Exception as exc:
            issues.append(_issue("NF-IHL-003", "integrity", "help-file 不是合法严格 JSON：" + str(exc)[:200], target_out))
            doc = None
        if doc is not None:
            issues.extend(_verify_help_doc(doc, bindings_path=bindings_path, parser=parser_obj, repo=repo_path))
    else:
        # settings
        try:
            srec, _persisted = load_settings(Path(root) if root is not None else None)
            enabled = srec["enabled"]
            settings_digest = srec["digest"]
        except AppError as exc:
            issues.append(_issue("NF-IHL-003", "integrity", "settings 损坏/被篡改：" + exc.message, SETTINGS_REL))
        # bindings
        doc = None
        loaded_label = BINDINGS_REL
        try:
            loaded = _load_bindings(bindings_path, repo_path)
            doc = loaded["doc"]
            loaded_label = loaded["label"]
            bindings_digest = doc["bindings_digest"]
        except AppError as exc:
            issues.append(_issue("NF-IHL-003", "integrity", "bindings 无效：" + exc.message, loaded_label))
        rows_index = _rows_index(_error_rows())
        if doc is not None:
            topic_index = {t["topic"]: (i, t) for i, t in enumerate(doc["topics"])}
            if target is None:
                for i, t in enumerate(doc["topics"]):
                    issues.extend(_inspect_topic(t, i, parser_obj, rows_index, repo_path)["issues"])
                    topics_count += 1
                for eb in doc["errors"]:
                    issues.extend(_inspect_error_binding(eb, topic_index, parser_obj, rows_index, repo_path))
                    errors_count += 1
            elif target.startswith("NF-"):
                scope = "one"
                if target not in rows_index:
                    raise _not_found("error", target, ["error_codes"])
                ebs = [e for e in doc["errors"] if e["error_code"] == target]
                for eb in ebs:
                    issues.extend(_inspect_error_binding(eb, topic_index, parser_obj, rows_index, repo_path))
                    errors_count += 1
                target_out = target
            else:
                scope = "one"
                hit = _find_topic(doc, target)
                if hit is None:
                    raise _not_found("topic", target, ["topics"])
                tidx, t = hit
                issues.extend(_inspect_topic(t, tidx, parser_obj, rows_index, repo_path)["issues"])
                topics_count += 1
                target_out = target
        elif target is not None:
            raise _invalid("bindings 无效，无法校验指定 TARGET：" + target)
    def make_report() -> dict:
        invalid_n = sum(1 for i in issues if i["kind"] == "integrity")
        stale_n = sum(1 for i in issues if i["kind"] == "stale")
        state = "invalid" if invalid_n else ("stale" if stale_n else "current")
        rec: dict[str, Any] = {
            "schema": "nf-inline-help-verify/1",
            "state": state,
            "verified": state == "current",
            "enabled": enabled,
            "scope": scope,
            "target": target_out,
            "counts": {"topics": topics_count, "errors": errors_count, "issues": len(issues),
                       "invalid": invalid_n, "stale": stale_n},
            "issues": list(issues),
            "bindings_digest": bindings_digest,
            "settings_digest": settings_digest,
        }
        rec["verify_digest"] = digest(rec)
        return rec
    report = make_report()
    if expect_digest is not None and report["verify_digest"] != expect_digest:
        issues.append(_issue("NF-IHL-004", "stale", "--expect-digest 与 verify_digest 不符（帮助/设置/绑定已变化）", "verify"))
        report = make_report()
    return report


# ---------------------------------------------------------------- do（一键只读示例）

def _make_do_record(**fields: Any) -> dict:
    base: dict[str, Any] = {
        "schema": "nf-inline-help-do/1", "executed": False, "enabled": True, "hidden": False,
        "reason": "ok", "context": {"kind": "topic", "key": DEFAULT_TOPIC}, "title": None,
        "example_command": None, "example_argv": [], "executed_argv": [], "exit_code": None,
        "ok": None, "result_summary": None, "result_digest": None, "stdout_digest": None,
    }
    base.update(fields)
    base["do_digest"] = digest(base)
    return base


def _result_summary(result: Any) -> dict:
    if isinstance(result, dict):
        schema_v = result.get("schema") if isinstance(result.get("schema"), str) else None
        return {"schema": schema_v, "kind": "object", "keys": sorted(str(k) for k in result.keys()), "digest": digest(result)}
    return {"schema": None, "kind": "other", "keys": [], "digest": digest(result)}


def do(kind: str, key: str | None = None, *, root: Path | str | None = None, bindings_path: Any = None,
       parser: Any = None, repo: Path | None = None) -> dict:
    key_in = key if key is not None else DEFAULT_TOPIC
    if kind not in KINDS and kind != "auto":
        raise _usage("就地帮助上下文 kind 必须为 object|error|topic")
    if not isinstance(key_in, str) or not key_in or key_in != key_in.strip() or len(key_in) > 160:
        raise _usage("就地帮助上下文 key 必须为 1..160 字符且无首尾空白")
    root_path = Path(root) if root is not None else None
    settings_rec, _persisted = load_settings(root_path)
    if not settings_rec["enabled"]:
        hidden_kind = "error" if key_in.startswith("NF-") else "topic"
        if kind in KINDS:
            hidden_kind = kind
        rec = _make_do_record(executed=False, enabled=False, hidden=True, reason="disabled",
                              context={"kind": hidden_kind, "key": key_in})
        return rec
    if kind == "auto":
        loaded = _load_bindings(bindings_path, Path(repo or repo_root()).resolve())
        tinfo = _find_topic(loaded["doc"], key_in)
        if tinfo is not None:
            kind = tinfo[1]["kind"]
        elif key_in.startswith("NF-"):
            kind = "error"
        else:
            raise _not_found("topic", key_in, ["topics"])
    rec_help = build_help(kind, key_in, bindings_path=bindings_path, parser=parser, repo=repo)
    ctx = dict(rec_help["context"])
    if not rec_help["example_available"]:
        rec = _make_do_record(executed=False, enabled=True, hidden=False, reason="no_example",
                              context=ctx, title=rec_help["title"])
        raise AppError("NF-IHL-006", message="该就地帮助上下文没有绑定安全只读示例（no_example）；未执行任何命令", result=rec)
    if root_path is None:
        raise _usage("do 需要数据根（--root 或 NFSTUDIO_HOME）")
    actual_argv = list(rec_help["example_argv"]) + ["--root", str(root_path)]
    repo_path = Path(repo or repo_root()).resolve()
    env = os.environ.copy()
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(cli_dir()) + (os.pathsep + existing if existing else "")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    try:
        proc = subprocess.run([sys.executable, "-m", "nf_app", *actual_argv], cwd=str(repo_path),
                              input=b"", stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60, env=env, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        rec = _make_do_record(executed=False, enabled=True, hidden=False, reason="ok", context=ctx,
                              title=rec_help["title"], example_command=rec_help["example_command"],
                              example_argv=list(rec_help["example_argv"]), executed_argv=actual_argv)
        raise AppError("NF-IHL-005", message="就地帮助示例执行失败：" + str(exc), result=rec) from exc
    raw_out = proc.stdout
    stdout_digest = sha256_hex(raw_out)
    parsed_env = None
    result = None
    result_ok = False
    try:
        parsed_env = loads_strict(raw_out.decode("utf-8", errors="strict").strip())
        if isinstance(parsed_env, dict) and set(parsed_env) == {"ok", "exit", "result", "error"}:
            result = parsed_env.get("result")
            result_ok = parsed_env.get("ok") is True and parsed_env.get("exit") == 0 and proc.returncode == 0
    except Exception:
        parsed_env = None
    summary = _result_summary(result) if result is not None else None
    rec = _make_do_record(executed=True, enabled=True, hidden=False, reason="ok", context=ctx,
                          title=rec_help["title"], example_command=rec_help["example_command"],
                          example_argv=list(rec_help["example_argv"]), executed_argv=actual_argv,
                          exit_code=proc.returncode, ok=bool(result_ok), result_summary=summary,
                          result_digest=digest(result) if result is not None else None,
                          stdout_digest=stdout_digest)
    if not result_ok:
        msg = "就地帮助只读示例执行失败（exit=" + str(proc.returncode) + "）"
        if isinstance(parsed_env, dict) and isinstance(parsed_env.get("error"), dict):
            err = parsed_env["error"]
            msg += "：" + str(err.get("code") or "") + " " + str(err.get("message") or "")
        raise AppError("NF-IHL-005", message=msg[:900], result=rec)
    return rec


def render_issue_lines(issues: list[dict]) -> str:
    if not issues:
        return "(无 issues)"
    return "\n".join("  - [" + i["code"] + "/" + i["kind"] + "] " + i["message"] for i in issues)

