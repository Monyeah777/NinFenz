"""V7-75 工作模式切换（nf-work-mode/1）：gathering|writing|review|delivery|all。

纯 Python 标准库 + canonical/errors。数据源 app/fixtures/work_mode/modes.json（可用 --definitions 覆盖）：
- universe.panels / universe.actions 是全集；每个模式可见集合必须是其子集且两两 distinct；
- required_entries 为必要入口，每个模式都必须包含，缺一个即定义无效（NF-WM-003 拒，零写）；
- mode all 必须是全集；其余模式必须是真子集（同时收窄面板与动作）；
- state <root>/work-mode/state.json：active_mode 指针 + workspace_state 任意 JSON（切换原样保留）+
  workspace_digest（=digest(workspace_state)）+ 追加式 history + definitions pin + state_digest；
- switch 只改 active_mode/updated_at 并追加 history；workspace_state/workspace_digest 不变；
- view 只读投影当前模式（或 --mode 预览），给 visible/hidden/essential；
- 定义源漂移（pin 不符）或 --expect-digest 过期→stale NF-WM-004；tamper→invalid NF-WM-003。
未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）；不做真实 UI 渲染。"""
from __future__ import annotations

import copy
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError

MODE_SCHEMA = "nf-work-mode/1"
DEFS_SCHEMA = "nf-work-mode-definitions/1"
STATE_SCHEMA = "nf-work-mode-state/1"
VIEW_SCHEMA = "nf-work-mode-view/1"
INIT_SCHEMA = "nf-work-mode-init/1"
SWITCH_SCHEMA = "nf-work-mode-switch/1"
CURRENT_SCHEMA = "nf-work-mode-current/1"
MODES_SCHEMA = "nf-work-mode-modes/1"
HISTORY_SCHEMA = "nf-work-mode-history/1"
VERIFY_SCHEMA = "nf-work-mode-verify/1"
STATE_REL = "work-mode/state.json"
BUILTIN_MODES = ("gathering", "writing", "review", "delivery", "all")
MAX_BYTES = 4 * 1024 * 1024
MAX_HISTORY = 1000
HEX64 = re.compile(r"^[0-9a-f]{64}$")
PANEL_ID_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,47}$")
ACTION_ID_RE = re.compile(r"^[a-z][a-z0-9_.:-]{0,63}$")
TEXT_RE = re.compile(r"^[^\r\x00]{1,500}$")
BOM = b"\xef\xbb\xbf"

DEFS_KEYS = {"schema", "version", "title", "description", "universe", "required_entries", "modes", "definitions_digest"}
UNIVERSE_KEYS = {"panels", "actions"}
REQ_KEYS = {"panels", "actions"}
MODE_KEYS = {"schema", "id", "mode", "title", "description", "visible_panels", "visible_actions",
             "required_entries", "mode_digest"}
STATE_KEYS = {"schema", "active_mode", "workspace_state", "workspace_digest", "history", "created_at",
              "updated_at", "definitions_digest", "definitions_sha256", "state_digest"}
HIST_KEYS = {"seq", "from", "to", "at", "workspace_digest"}


# ---------------------------------------------------------------- 基础
def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64.match(value))


def _valid_at(value: Any) -> bool:
    if not isinstance(value, str) or not value or len(value) > 40 or value != value.strip():
        return False
    if "\r" in value or "\x00" in value:
        return False
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return dt.tzinfo is not None


def _usage(message: str) -> AppError:
    return AppError("NF-WM-001", message=message)


def _not_found(message: str) -> AppError:
    return AppError("NF-WM-002", message=message)


def _invalid(message: str, result: Any = None) -> AppError:
    return AppError("NF-WM-003", message=message, result=result)


def _stale(message: str, result: Any = None) -> AppError:
    return AppError("NF-WM-004", message=message, result=result)


def _denied(message: str, result: Any = None) -> AppError:
    return AppError("NF-WM-005", message=message, result=result)


def _issue(code: str, message: str, path: str | None = None, kind: str = "integrity") -> dict:
    item: dict[str, Any] = {"code": code, "kind": kind, "message": message}
    if path is not None:
        item["path"] = path
    return item


def default_definitions_path() -> Path:
    return Path(__file__).resolve().parents[2] / "fixtures" / "work_mode" / "modes.json"


def resolve_definitions_path(override: str | Path | None = None) -> Path:
    if override:
        return Path(override).expanduser().resolve()
    return default_definitions_path()


def state_path(root: Path | str) -> Path:
    return Path(root) / "work-mode" / "state.json"


def _atomic_write(path: Path, data: bytes) -> None:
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
        raise _usage("写入 work-mode state 失败（零写）：" + str(exc)) from exc


def _text_ok(value: Any, max_len: int = 500) -> bool:
    return isinstance(value, str) and 0 < len(value) <= max_len and "\r" not in value and "\x00" not in value


# ---------------------------------------------------------------- 定义校验
def _check_id_list(value: Any, regex: re.Pattern, label: str, path: str, issues: list[dict],
                   *, allow_empty: bool = False, max_len: int = 256) -> list[str]:
    if not isinstance(value, list) or len(value) > max_len or (not allow_empty and not value):
        issues.append(_issue("definitions_shape_invalid", label + " 必须是数组（长度受限）", path))
        return []
    out: list[str] = []
    seen: set[str] = set()
    for i, item in enumerate(value):
        ip = path + "/" + str(i)
        if not isinstance(item, str) or not regex.match(item):
            issues.append(_issue("definitions_id_invalid", label + " 元素 id 非法", ip))
            continue
        if item in seen:
            issues.append(_issue("definitions_duplicate_id", label + " 有重复 id: " + item, ip))
            continue
        seen.add(item)
        out.append(item)
    return out


def _check_required(value: Any, universe: dict, path: str, issues: list[dict]) -> dict | None:
    if not isinstance(value, dict) or set(value) != REQ_KEYS:
        issues.append(_issue("definitions_required_invalid", "required_entries 必须是 {panels[],actions[]}", path))
        return None
    out: dict[str, list[str]] = {}
    for key, regex, label in (("panels", PANEL_ID_RE, "panels"), ("actions", ACTION_ID_RE, "actions")):
        arr = value.get(key)
        if not isinstance(arr, list) or len(arr) > 256 or (key == "actions" and not arr):
            issues.append(_issue("definitions_required_invalid", "required_entries." + key + " 必须是数组", path + "/" + key))
            out[key] = []
            continue
        seen: set[str] = set()
        good: list[str] = []
        for i, item in enumerate(arr):
            if not isinstance(item, str) or not regex.match(item):
                issues.append(_issue("definitions_required_invalid", "required_entries." + key + " 含非法 id", path + "/" + key + "/" + str(i)))
                continue
            if item in seen:
                issues.append(_issue("definitions_required_invalid", "required_entries." + key + " 含重复 id: " + item, path + "/" + key + "/" + str(i)))
                continue
            seen.add(item)
            if item not in universe.get(key, []):
                issues.append(_issue("definitions_required_unknown", "必要入口 " + item + " 不在 universe." + key + " 全集中", path + "/" + key + "/" + str(i)))
                continue
            good.append(item)
        out[key] = good
    return out


def _check_mode(mode_def: Any, idx: int, universe: dict, required: dict, issues: list[dict]) -> None:
    path = "/modes/" + str(idx)
    if not isinstance(mode_def, dict):
        issues.append(_issue("mode_shape_invalid", "模式定义必须是对象", path))
        return
    if set(mode_def) != MODE_KEYS:
        issues.append(_issue("mode_shape_invalid", "模式定义字段必须为 " + ",".join(sorted(MODE_KEYS)), path))
        return
    name = mode_def.get("mode")
    if name not in BUILTIN_MODES:
        issues.append(_issue("mode_name_invalid", "模式名必须是 " + "|".join(BUILTIN_MODES), path + "/mode"))
        return
    if mode_def.get("schema") != MODE_SCHEMA:
        issues.append(_issue("mode_schema_invalid", "模式 schema 必须是 " + MODE_SCHEMA, path + "/schema"))
    if mode_def.get("id") != "wmd_" + name:
        issues.append(_issue("mode_id_invalid", "模式 id 必须是 wmd_" + name, path + "/id"))
    if not _text_ok(mode_def.get("title"), 80):
        issues.append(_issue("mode_text_invalid", "模式 title 必须是 1..80 字符单行文本", path + "/title"))
    if not isinstance(mode_def.get("description"), str) or len(mode_def.get("description")) > 500 or "\r" in mode_def.get("description") or "\x00" in mode_def.get("description"):
        issues.append(_issue("mode_text_invalid", "模式 description 必须是 <=500 字符单行文本", path + "/description"))
    vp = _check_id_list(mode_def.get("visible_panels"), PANEL_ID_RE, "visible_panels", path + "/visible_panels", issues, allow_empty=False)
    va = _check_id_list(mode_def.get("visible_actions"), ACTION_ID_RE, "visible_actions", path + "/visible_actions", issues, allow_empty=False)
    for key, good in (("panels", vp), ("actions", va)):
        unknown = [x for x in good if x not in universe.get(key, [])]
        for x in unknown:
            issues.append(_issue("mode_unknown_id", "模式 " + name + " 的可见 " + key + " 含未声明 id: " + x, path + "/visible_" + key))
        missing = [x for x in required.get(key, []) if x not in good]
        for x in missing:
            issues.append(_issue("mode_missing_required", "模式 " + name + " 缺必要入口 " + x + "（不得隐藏必要入口）", path + "/visible_" + key))
    mr = mode_def.get("required_entries")
    if not isinstance(mr, dict) or mr != required:
        issues.append(_issue("mode_required_mismatch", "模式的 required_entries 必须等于 definitions.required_entries（不得单模式削弱必要入口保护）", path + "/required_entries"))
    if name == "all":
        if vp != universe.get("panels", []) or va != universe.get("actions", []):
            issues.append(_issue("mode_all_not_full", "all 模式必须完整包含 universe 全部面板与动作", path))
    else:
        if set(vp) == set(universe.get("panels", [])) and set(va) == set(universe.get("actions", [])):
            issues.append(_issue("mode_not_narrowed", "模式 " + name + " 必须真实收窄（不能等于 all 全集）", path))
    if isinstance(mode_def.get("mode_digest"), str) and _is_hex64(mode_def.get("mode_digest")):
        body = {k: v for k, v in mode_def.items() if k != "mode_digest"}
        if digest(body) != mode_def["mode_digest"]:
            issues.append(_issue("mode_digest_mismatch", "mode_digest 与模式定义内容复算不符（被篡改）", path + "/mode_digest"))
    else:
        issues.append(_issue("mode_digest_invalid", "mode_digest 必须为 64 位小写 hex", path + "/mode_digest"))


def validate_definitions(payload: Any) -> list[dict]:
    issues: list[dict] = []
    if not isinstance(payload, dict) or set(payload) != DEFS_KEYS:
        issues.append(_issue("definitions_shape_invalid", "定义源顶层字段必须为 " + ",".join(sorted(DEFS_KEYS)), "/"))
        return issues
    if payload.get("schema") != DEFS_SCHEMA:
        issues.append(_issue("definitions_schema_invalid", "定义源 schema 必须是 " + DEFS_SCHEMA, "/schema"))
    if payload.get("version") != "1":
        issues.append(_issue("definitions_version_invalid", "定义源 version 必须是字符串 \"1\"", "/version"))
    for key, limit in (("title", 120), ("description", 500)):
        v = payload.get(key)
        if not _text_ok(v, limit):
            issues.append(_issue("definitions_text_invalid", key + " 必须是 1.." + str(limit) + " 字符单行文本", "/" + key))
    universe = payload.get("universe")
    uni: dict[str, list[str]] = {"panels": [], "actions": []}
    if not isinstance(universe, dict) or set(universe) != UNIVERSE_KEYS:
        issues.append(_issue("definitions_universe_invalid", "universe 必须是 {panels[],actions[]}", "/universe"))
    else:
        uni["panels"] = _check_id_list(universe.get("panels"), PANEL_ID_RE, "universe.panels", "/universe/panels", issues, allow_empty=False, max_len=64)
        uni["actions"] = _check_id_list(universe.get("actions"), ACTION_ID_RE, "universe.actions", "/universe/actions", issues, allow_empty=False, max_len=256)
    required = _check_required(payload.get("required_entries"), uni, "/required_entries", issues)
    modes = payload.get("modes")
    mode_names: list[str] = []
    mode_ids: list[str] = []
    pairs: dict[tuple, list[str]] = {}
    seen_pairs: set[tuple] = set()
    if not isinstance(modes, list) or len(modes) != len(BUILTIN_MODES):
        issues.append(_issue("definitions_modes_invalid", "modes 必须恰好包含 " + "|".join(BUILTIN_MODES) + " 五个内置模式", "/modes"))
        modes = modes if isinstance(modes, list) else []
    if required is not None:
        for idx, md in enumerate(modes):
            _check_mode(md, idx, uni, required, issues)
            if isinstance(md, dict):
                if md.get("mode") in mode_names:
                    issues.append(_issue("definitions_duplicate_mode", "模式重复: " + str(md.get("mode")), "/modes/" + str(idx) + "/mode"))
                if isinstance(md.get("mode"), str):
                    mode_names.append(md["mode"])
                if isinstance(md.get("id"), str):
                    if md["id"] in mode_ids:
                        issues.append(_issue("definitions_duplicate_mode_id", "模式 id 重复: " + md["id"], "/modes/" + str(idx) + "/id"))
                    mode_ids.append(md["id"])
                if isinstance(md.get("visible_panels"), list) and isinstance(md.get("visible_actions"), list):
                    pair = (tuple(md["visible_panels"]), tuple(md["visible_actions"]))
                    if pair in seen_pairs:
                        issues.append(_issue("modes_not_distinct", "五个模式的可见面板/动作集合必须两两 distinct", "/modes/" + str(idx)))
                    seen_pairs.add(pair)
        missing = [m for m in BUILTIN_MODES if m not in mode_names]
        for m in missing:
            issues.append(_issue("definitions_mode_missing", "缺少内置模式: " + m, "/modes"))
    dg = payload.get("definitions_digest")
    if isinstance(dg, str) and _is_hex64(dg):
        body = {k: v for k, v in payload.items() if k != "definitions_digest"}
        try:
            if digest(body) != dg:
                issues.append(_issue("definitions_digest_mismatch", "definitions_digest 与定义源内容复算不符（被篡改）", "/definitions_digest"))
        except Exception:
            issues.append(_issue("definitions_digest_mismatch", "定义源不可 canonical 化", "/definitions_digest"))
    else:
        issues.append(_issue("definitions_digest_invalid", "definitions_digest 必须为 64 位小写 hex", "/definitions_digest"))
    return issues


def inspect_definitions(path: str | Path | None = None) -> tuple[dict | None, bytes, list[dict]]:
    p = resolve_definitions_path(path)
    try:
        if not p.exists() or not p.is_file():
            return None, b"", [_issue("definitions_missing", "模式定义源不存在或不是文件: " + str(p), "/")]
        raw = p.read_bytes()
    except OSError as exc:
        return None, b"", [_issue("definitions_unreadable", "模式定义源不可读: " + str(exc), "/")]
    if len(raw) > MAX_BYTES:
        return None, raw, [_issue("definitions_too_large", "模式定义源超过 4MiB", "/")]
    if raw.startswith(BOM) or b"\r" in raw:
        return None, raw, [_issue("definitions_encoding_invalid", "模式定义源必须 UTF-8 无 BOM 且 LF 换行", "/")]
    try:
        payload = loads_strict(raw)
    except Exception as exc:
        return None, raw, [_issue("definitions_parse_error", "模式定义源不是严格 JSON: " + str(exc), "/")]
    issues = validate_definitions(payload)
    return (payload if isinstance(payload, dict) else None), raw, issues


def load_definitions(path: str | Path | None = None) -> tuple[dict, bytes]:
    payload, raw, issues = inspect_definitions(path)
    if issues or payload is None:
        first = issues[0] if issues else {"code": "definitions_invalid", "message": "模式定义源无效"}
        raise _invalid("模式定义无效（" + first.get("code", "invalid") + "：" + first.get("message", "") + "）零写")
    return payload, raw


def _mode_map(defs: dict) -> dict[str, dict]:
    return {m["mode"]: m for m in defs["modes"] if isinstance(m, dict) and isinstance(m.get("mode"), str)}


# ---------------------------------------------------------------- state 校验
def validate_state(state: Any) -> list[dict]:
    issues: list[dict] = []
    if not isinstance(state, dict):
        return [_issue("state_shape_invalid", "state 必须是 JSON 对象", "/")]
    if set(state) != STATE_KEYS:
        issues.append(_issue("state_shape_invalid", "state 顶层字段必须为 " + ",".join(sorted(STATE_KEYS)), "/"))
        return issues
    if state.get("schema") != STATE_SCHEMA:
        issues.append(_issue("state_schema_invalid", "state schema 必须是 " + STATE_SCHEMA, "/schema"))
    active = state.get("active_mode")
    if active not in BUILTIN_MODES:
        issues.append(_issue("state_active_invalid", "active_mode 必须是 " + "|".join(BUILTIN_MODES), "/active_mode"))
    if not _valid_at(state.get("created_at")):
        issues.append(_issue("state_time_invalid", "created_at 必须是带时区 ISO8601", "/created_at"))
    if not _valid_at(state.get("updated_at")):
        issues.append(_issue("state_time_invalid", "updated_at 必须是带时区 ISO8601", "/updated_at"))
    ws = state.get("workspace_state", None)
    ws_digest_ok = False
    ws_digest = state.get("workspace_digest")
    if not _is_hex64(ws_digest):
        issues.append(_issue("state_workspace_digest_invalid", "workspace_digest 必须为 64 位小写 hex", "/workspace_digest"))
    else:
        try:
            actual = digest(ws)
        except Exception:
            issues.append(_issue("state_workspace_invalid", "workspace_state 不可 canonical 化（含浮点/非法类型）", "/workspace_state"))
            actual = None
        if actual is not None:
            if actual != ws_digest:
                issues.append(_issue("state_workspace_digest_mismatch", "workspace_digest 与 workspace_state 复算不符（被篡改）", "/workspace_digest"))
            else:
                ws_digest_ok = True
    history = state.get("history")
    if not isinstance(history, list) or len(history) > MAX_HISTORY:
        issues.append(_issue("state_history_invalid", "history 必须是 <=1000 项的数组", "/history"))
        history = []
    prev_to: Any = None
    for i, item in enumerate(history):
        hp = "/history/" + str(i)
        if not isinstance(item, dict) or set(item) != HIST_KEYS:
            issues.append(_issue("state_history_invalid", "history 项字段必须为 " + ",".join(sorted(HIST_KEYS)), hp))
            prev_to = None
            continue
        if item.get("seq") != i + 1 or isinstance(item.get("seq"), bool):
            issues.append(_issue("state_history_seq_invalid", "history seq 必须从 1 起连续递增", hp + "/seq"))
        if item.get("from") is not None and item.get("from") not in BUILTIN_MODES:
            issues.append(_issue("state_history_mode_invalid", "history.from 必须是内置模式或 null", hp + "/from"))
        if item.get("to") not in BUILTIN_MODES:
            issues.append(_issue("state_history_mode_invalid", "history.to 必须是内置模式", hp + "/to"))
        if item.get("from") == item.get("to"):
            issues.append(_issue("state_history_noop_invalid", "history 记录不能是 from==to（无变化 switch 不追加历史）", hp))
        if i > 0 and prev_to is not None and item.get("from") != prev_to:
            issues.append(_issue("state_history_chain_invalid", "history.from 必须等于上一条的 to", hp + "/from"))
        prev_to = item.get("to")
        if not _valid_at(item.get("at")):
            issues.append(_issue("state_history_time_invalid", "history.at 必须是带时区 ISO8601", hp + "/at"))
        if not _is_hex64(item.get("workspace_digest")):
            issues.append(_issue("state_history_digest_invalid", "history.workspace_digest 必须为 64 位小写 hex", hp + "/workspace_digest"))
        elif ws_digest_ok and item.get("workspace_digest") != ws_digest:
            issues.append(_issue("state_history_workspace_mismatch", "history 记录的 workspace_digest 必须与当前 workspace_digest 相同（切换不改工作现场）", hp + "/workspace_digest"))
    if history and isinstance(active, str) and prev_to != active:
        issues.append(_issue("state_history_tail_mismatch", "history 最后一条的 to 必须等于 active_mode", "/history"))
    for key in ("definitions_digest", "definitions_sha256"):
        if not _is_hex64(state.get(key)):
            issues.append(_issue("state_pin_invalid", key + " 必须为 64 位小写 hex", "/" + key))
    sd = state.get("state_digest")
    if isinstance(sd, str) and _is_hex64(sd):
        body = {k: v for k, v in state.items() if k != "state_digest"}
        try:
            if digest(body) != sd:
                issues.append(_issue("state_digest_mismatch", "state_digest 与 state 内容复算不符（被篡改）", "/state_digest"))
        except Exception:
            issues.append(_issue("state_digest_mismatch", "state 不可 canonical 化", "/state_digest"))
    else:
        issues.append(_issue("state_digest_invalid", "state_digest 必须为 64 位小写 hex", "/state_digest"))
    return issues


def _inspect_state_bytes(raw: bytes) -> tuple[dict | None, list[dict]]:
    if len(raw) > MAX_BYTES:
        return None, [_issue("state_too_large", "state 超过 4MiB", "/")]
    if raw.startswith(BOM) or b"\r" in raw:
        return None, [_issue("state_encoding_invalid", "state 必须 UTF-8 无 BOM 且 LF 换行", "/")]
    try:
        payload = loads_strict(raw)
    except Exception as exc:
        return None, [_issue("state_parse_error", "state 不是严格 JSON: " + str(exc), "/")]
    if not isinstance(payload, dict):
        return None, [_issue("state_shape_invalid", "state 必须是 JSON 对象", "/")]
    return payload, validate_state(payload)


def _read_state_or_raise(root: Path | str) -> tuple[dict, bytes]:
    p = state_path(root)
    try:
        if not p.exists():
            raise _not_found("work-mode 尚未初始化（缺少 " + str(p) + "）；先 nf work-mode init --workspace FILE")
        if not p.is_file():
            raise _invalid("work-mode state 路径不是普通文件（被篡改）")
        raw = p.read_bytes()
    except AppError:
        raise
    except OSError as exc:
        raise _invalid("work-mode state 不可读: " + str(exc)) from exc
    state, issues = _inspect_state_bytes(raw)
    if issues or state is None:
        first = issues[0] if issues else {"code": "state_invalid", "message": "state 无效"}
        raise _invalid("work-mode state 完整性失败（" + first.get("code", "invalid") + "：" + first.get("message", "") + "）零写，不修复")
    return state, raw


def _stale_issues(state: dict, defs: dict, raw_defs: bytes) -> list[dict]:
    issues: list[dict] = []
    if state.get("definitions_digest") != defs.get("definitions_digest"):
        issues.append(_issue("definitions_drift", "模式定义源已漂移：当前 definitions_digest 与 state pin 不符（旧模式视图过期，fail-closed）", "/definitions_digest", "stale"))
    if state.get("definitions_sha256") != sha256_hex(raw_defs):
        issues.append(_issue("definitions_source_drift", "模式定义源字节已漂移：当前 sha256 与 state pin 不符", "/definitions_sha256", "stale"))
    return issues


def _load_ctx(root: Path | str, definitions_file: str | None) -> tuple[dict, bytes, dict, bytes]:
    defs, raw_defs = load_definitions(definitions_file)
    state, raw_state = _read_state_or_raise(root)
    stale = _stale_issues(state, defs, raw_defs)
    if stale:
        raise _stale("work-mode 已 stale（" + stale[0]["code"] + "：" + stale[0]["message"] + "）零写；先 nf work-mode verify 查看，再按需重新 init")
    return defs, raw_defs, state, raw_state


def _check_expect(expect: str | None, actual: str, label: str, result: Any = None) -> None:
    if expect is None:
        return
    if not _is_hex64(expect):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    if expect != actual:
        raise _stale("--expect-digest 与当前 " + label + " 不符（已变化/过期，零写）", result=result)


def _finalize(record: dict, digest_key: str) -> dict:
    body = {k: v for k, v in record.items() if k != digest_key}
    record[digest_key] = digest(body)
    return record


def _compose_state(*, active_mode: str, workspace_state: Any, workspace_digest: str, history: list[dict],
                   created_at: str, updated_at: str, definitions_digest: str, definitions_sha256: str) -> dict:
    state = {
        "schema": STATE_SCHEMA,
        "active_mode": active_mode,
        "workspace_state": copy.deepcopy(workspace_state),
        "workspace_digest": workspace_digest,
        "history": copy.deepcopy(history),
        "created_at": created_at,
        "updated_at": updated_at,
        "definitions_digest": definitions_digest,
        "definitions_sha256": definitions_sha256,
    }
    state["state_digest"] = digest(state)
    return state


# ---------------------------------------------------------------- 视图
def build_view(state: dict, defs: dict, mode: str | None = None) -> dict:
    active = state["active_mode"]
    requested = mode if mode is not None else active
    modes = _mode_map(defs)
    if requested not in modes:
        raise _denied("未知模式: " + str(requested) + "（可选 " + "|".join(BUILTIN_MODES) + "）；零写")
    md = modes[requested]
    universe = defs["universe"]
    required = defs["required_entries"]
    visible_panels = list(md["visible_panels"])
    visible_actions = list(md["visible_actions"])
    hidden_panels = [x for x in universe["panels"] if x not in visible_panels]
    hidden_actions = [x for x in universe["actions"] if x not in visible_actions]
    ess_panels = list(required["panels"])
    ess_actions = list(required["actions"])
    ess_visible = all(x in visible_panels for x in ess_panels) and all(x in visible_actions for x in ess_actions)
    view = {
        "schema": VIEW_SCHEMA,
        "active_mode": active,
        "mode": requested,
        "title": md["title"],
        "description": md["description"],
        "universe": {"panels": list(universe["panels"]), "actions": list(universe["actions"])},
        "visible_panels": visible_panels,
        "visible_actions": visible_actions,
        "hidden_panels": hidden_panels,
        "hidden_actions": hidden_actions,
        "counts": {
            "panels_visible": len(visible_panels), "panels_hidden": len(hidden_panels),
            "actions_visible": len(visible_actions), "actions_hidden": len(hidden_actions),
            "panels_total": len(universe["panels"]), "actions_total": len(universe["actions"]),
        },
        "essential_entries": {"panels": ess_panels, "actions": ess_actions},
        "essential_entries_visible": bool(ess_visible),
        "mode_digest": md["mode_digest"],
        "definitions_digest": defs["definitions_digest"],
        "workspace_digest": state["workspace_digest"],
        "state_digest": state["state_digest"],
    }
    return _finalize(view, "view_digest")


# ---------------------------------------------------------------- 操作
def _read_workspace_seed(workspace_file: str) -> Any:
    if workspace_file == "-":
        try:
            raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        except Exception as exc:
            raise _usage("读取 stdin workspace 失败: " + str(exc)) from exc
    else:
        p = Path(workspace_file).expanduser()
        try:
            if not p.exists() or not p.is_file():
                raise _usage("workspace 种子文件不存在或不是普通文件: " + str(workspace_file))
            raw = p.read_bytes()
        except AppError:
            raise
        except OSError as exc:
            raise _usage("workspace 种子文件不可读: " + str(exc)) from exc
    if len(raw) > MAX_BYTES:
        raise _usage("workspace 种子超过 4MiB")
    if raw.startswith(BOM):
        raise _usage("workspace 种子禁止 UTF-8 BOM")
    try:
        return loads_strict(raw)
    except Exception as exc:
        raise _usage("workspace 种子不是严格 JSON（禁重复键/浮点/NaN）: " + str(exc)) from exc


def init(root: Path | str, workspace_file: str, mode: str = "gathering", at: str | None = None,
         definitions_file: str | None = None) -> dict:
    defs, raw_defs = load_definitions(definitions_file)
    if mode not in BUILTIN_MODES:
        raise _denied("未知模式: " + str(mode) + "（可选 " + "|".join(BUILTIN_MODES) + "）；init 零写")
    if at is not None and not _valid_at(at):
        raise _usage("--at 必须是带时区 ISO8601")
    ws = _read_workspace_seed(workspace_file)
    try:
        ws_digest = digest(ws)
    except Exception as exc:
        raise _usage("workspace_state 不可 canonical 化（只允许 JSON 无浮点）: " + str(exc)) from exc
    now = at or _utc_now()
    defs_digest = defs["definitions_digest"]
    defs_sha = sha256_hex(raw_defs)
    p = state_path(root)
    existing_raw: bytes | None = None
    if p.exists():
        if not p.is_file():
            raise _invalid("work-mode state 路径不是普通文件（被篡改）")
        try:
            existing_raw = p.read_bytes()
        except OSError as exc:
            raise _invalid("已有 state 不可读: " + str(exc)) from exc
        existing, issues = _inspect_state_bytes(existing_raw)
        if issues or existing is None:
            raise _invalid("已有 work-mode state 损坏/被篡改，不覆盖（零写）；先用 verify 查看或换新 root")
        if existing["active_mode"] == mode and existing["workspace_digest"] == ws_digest and \
                digest(existing["workspace_state"]) == ws_digest and existing["definitions_digest"] == defs_digest and \
                existing["definitions_sha256"] == defs_sha and not existing["history"]:
            rec = {
                "schema": INIT_SCHEMA, "action": "already", "changed": False, "already": True, "written": False,
                "mode": mode, "active_mode": mode, "workspace_digest": ws_digest,
                "workspace_state_keys": sorted(ws.keys()) if isinstance(ws, dict) else [],
                "history_count": 0, "definitions_digest": defs_digest, "definitions_sha256": defs_sha,
                "state_digest": existing["state_digest"],
                "message": "已是相同 work-mode state（already，幂等零写）",
            }
            return _finalize(rec, "init_digest")
        raise _denied("work-mode 已用不同内容初始化（不覆盖，零写）；如需换现场请用新 root 或先人工确认后移除旧 state")
    state = _compose_state(active_mode=mode, workspace_state=ws, workspace_digest=ws_digest, history=[],
                           created_at=now, updated_at=now, definitions_digest=defs_digest, definitions_sha256=defs_sha)
    _atomic_write(p, canonical_bytes(state) + b"\n")
    rec = {
        "schema": INIT_SCHEMA, "action": "init", "changed": True, "already": False, "written": True,
        "mode": mode, "active_mode": mode, "workspace_digest": ws_digest,
        "workspace_state_keys": sorted(ws.keys()) if isinstance(ws, dict) else [],
        "history_count": 0, "definitions_digest": defs_digest, "definitions_sha256": defs_sha,
        "state_digest": state["state_digest"],
        "message": "work-mode 初始化完成：active=" + mode + "，workspace_state 原样保存",
    }
    return _finalize(rec, "init_digest")


def switch(root: Path | str, target_mode: str, at: str | None = None, expect_digest: str | None = None,
           definitions_file: str | None = None) -> dict:
    defs, raw_defs, state, raw_state = _load_ctx(root, definitions_file)
    if target_mode not in BUILTIN_MODES:
        raise _denied("未知模式: " + str(target_mode) + "（可选 " + "|".join(BUILTIN_MODES) + "）；switch 零写")
    if at is not None and not _valid_at(at):
        raise _usage("--at 必须是带时区 ISO8601")
    if expect_digest is not None and not _is_hex64(expect_digest):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    _check_expect(expect_digest, state["state_digest"], "state_digest")
    old_mode = state["active_mode"]
    old_digest = state["state_digest"]
    if target_mode == old_mode:
        view = build_view(state, defs, target_mode)
        rec = {
            "schema": SWITCH_SCHEMA, "action": "already", "changed": False, "already": True, "written": False,
            "from_mode": old_mode, "previous_mode": old_mode, "to_mode": target_mode, "active_mode": old_mode,
            "mode": old_mode, "seq": len(state["history"]), "history_count": len(state["history"]),
            "history_appended": False, "workspace_preserved": True, "workspace_digest": state["workspace_digest"],
            "definitions_digest": defs["definitions_digest"], "state_digest": old_digest,
            "previous_state_digest": old_digest, "view": view,
            "message": "已是 " + old_mode + " 模式（already，无变化零写，不追加 history）",
        }
        return _finalize(rec, "switch_digest")
    now = at or _utc_now()
    new_state = copy.deepcopy(state)
    new_state["active_mode"] = target_mode
    new_state["updated_at"] = now
    new_state["history"] = copy.deepcopy(state["history"]) + [{
        "seq": len(state["history"]) + 1, "from": old_mode, "to": target_mode, "at": now,
        "workspace_digest": state["workspace_digest"],
    }]
    new_state.pop("state_digest", None)
    new_state["state_digest"] = digest(new_state)
    # 写入前自校验：只允许 active_mode/updated_at/history/state_digest 变化
    if new_state["workspace_state"] != state["workspace_state"] or new_state["workspace_digest"] != state["workspace_digest"]:
        raise _invalid("内部不变量失败：switch 不得改动 workspace_state/workspace_digest（零写）")
    issues = validate_state(new_state)
    if issues:
        raise _invalid("switch 生成的新 state 校验失败（零写）: " + issues[0]["message"])
    _atomic_write(state_path(root), canonical_bytes(new_state) + b"\n")
    view = build_view(new_state, defs, target_mode)
    rec = {
        "schema": SWITCH_SCHEMA, "action": "switched", "changed": True, "already": False, "written": True,
        "from_mode": old_mode, "previous_mode": old_mode, "to_mode": target_mode, "active_mode": target_mode,
        "mode": target_mode, "seq": len(new_state["history"]), "history_count": len(new_state["history"]),
        "history_appended": True, "workspace_preserved": True, "workspace_digest": new_state["workspace_digest"],
        "definitions_digest": defs["definitions_digest"], "state_digest": new_state["state_digest"],
        "previous_state_digest": old_digest, "view": view,
        "message": "工作模式已切换：" + old_mode + " -> " + target_mode + "；workspace_state 原样保留（digest 不变）",
    }
    return _finalize(rec, "switch_digest")


def current(root: Path | str, expect_digest: str | None = None, definitions_file: str | None = None) -> dict:
    defs, raw_defs, state, raw_state = _load_ctx(root, definitions_file)
    md = _mode_map(defs)[state["active_mode"]]
    rec = {
        "schema": CURRENT_SCHEMA, "initialized": True,
        "active_mode": state["active_mode"], "mode": state["active_mode"], "title": md["title"],
        "state": copy.deepcopy(state),
        "workspace_digest": state["workspace_digest"],
        "history_count": len(state["history"]),
        "last_switch": copy.deepcopy(state["history"][-1]) if state["history"] else None,
        "definitions_digest": defs["definitions_digest"],
        "definitions_sha256": sha256_hex(raw_defs),
        "state_digest": state["state_digest"],
    }
    _finalize(rec, "current_digest")
    if expect_digest is not None and not _is_hex64(expect_digest):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    _check_expect(expect_digest, rec["current_digest"], "current_digest", rec)
    return rec


def view(root: Path | str, mode: str | None = None, expect_digest: str | None = None,
         definitions_file: str | None = None) -> dict:
    defs, raw_defs, state, raw_state = _load_ctx(root, definitions_file)
    if expect_digest is not None and not _is_hex64(expect_digest):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    rec = build_view(state, defs, mode)
    _check_expect(expect_digest, rec["view_digest"], "view_digest", rec)
    return rec


def list_modes(definitions_file: str | None = None, expect_digest: str | None = None) -> dict:
    defs, raw_defs = load_definitions(definitions_file)
    modes = _mode_map(defs)
    universe = defs["universe"]
    required = defs["required_entries"]
    rows = []
    for name in BUILTIN_MODES:
        md = modes[name]
        hidden_panels = [x for x in universe["panels"] if x not in md["visible_panels"]]
        hidden_actions = [x for x in universe["actions"] if x not in md["visible_actions"]]
        rows.append({
            "id": md["id"], "mode": md["mode"], "title": md["title"], "description": md["description"],
            "visible_panels": list(md["visible_panels"]), "visible_actions": list(md["visible_actions"]),
            "hidden_panels": hidden_panels, "hidden_actions": hidden_actions,
            "counts": {"panels_visible": len(md["visible_panels"]), "panels_hidden": len(hidden_panels),
                       "actions_visible": len(md["visible_actions"]), "actions_hidden": len(hidden_actions)},
            "mode_digest": md["mode_digest"],
        })
    rec = {
        "schema": MODES_SCHEMA, "count": len(rows),
        "universe": {"panels": list(universe["panels"]), "actions": list(universe["actions"])},
        "required_entries": {"panels": list(required["panels"]), "actions": list(required["actions"])},
        "modes": rows,
        "definitions_digest": defs["definitions_digest"], "definitions_sha256": sha256_hex(raw_defs),
    }
    _finalize(rec, "modes_digest")
    if expect_digest is not None and not _is_hex64(expect_digest):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    _check_expect(expect_digest, rec["modes_digest"], "modes_digest", rec)
    return rec


def history(root: Path | str, expect_digest: str | None = None, definitions_file: str | None = None) -> dict:
    defs, raw_defs, state, raw_state = _load_ctx(root, definitions_file)
    rec = {
        "schema": HISTORY_SCHEMA, "active_mode": state["active_mode"], "count": len(state["history"]),
        "history": copy.deepcopy(state["history"]),
        "workspace_digest": state["workspace_digest"], "state_digest": state["state_digest"],
        "definitions_digest": defs["definitions_digest"],
    }
    _finalize(rec, "history_digest")
    if expect_digest is not None and not _is_hex64(expect_digest):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    _check_expect(expect_digest, rec["history_digest"], "history_digest", rec)
    return rec


def verify(root: Path | str, expect_digest: str | None = None, definitions_file: str | None = None) -> dict:
    if expect_digest is not None and not _is_hex64(expect_digest):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    p = state_path(root)
    if not p.exists():
        raise _not_found("work-mode 尚未初始化（缺少 " + str(p) + "）；先 nf work-mode init --workspace FILE")
    defs_payload, raw_defs, def_issues = inspect_definitions(definitions_file)
    issues: list[dict] = list(def_issues)
    counts: dict[str, int] = {"modes": 0, "panels": 0, "actions": 0, "history": 0, "issues": 0, "invalid": 0, "stale": 0}
    if isinstance(defs_payload, dict):
        modes = defs_payload.get("modes")
        counts["modes"] = len(modes) if isinstance(modes, list) else 0
        uni = defs_payload.get("universe")
        if isinstance(uni, dict):
            counts["panels"] = len(uni.get("panels")) if isinstance(uni.get("panels"), list) else 0
            counts["actions"] = len(uni.get("actions")) if isinstance(uni.get("actions"), list) else 0
    state_payload: dict | None = None
    try:
        if not p.is_file():
            issues.append(_issue("state_path_invalid", "work-mode state 路径不是普通文件", "/"))
        else:
            raw_state = p.read_bytes()
            state_payload, state_issues = _inspect_state_bytes(raw_state)
            issues.extend(state_issues)
    except OSError as exc:
        issues.append(_issue("state_unreadable", "work-mode state 不可读: " + str(exc), "/"))
    if state_payload is not None:
        hist = state_payload.get("history")
        counts["history"] = len(hist) if isinstance(hist, list) else 0
    if not issues and state_payload is not None and defs_payload is not None:
        for si in _stale_issues(state_payload, defs_payload, raw_defs):
            issues.append(si)
    for item in issues:
        counts["stale" if item["kind"] == "stale" else "invalid"] += 1
    counts["issues"] = len(issues)
    has_invalid = counts["invalid"] > 0
    has_stale = counts["stale"] > 0
    report = {
        "schema": VERIFY_SCHEMA,
        "state": "invalid" if has_invalid else ("stale" if has_stale else "current"),
        "verified": not issues,
        "scope": "all",
        "counts": counts,
        "issues": issues,
        "active_mode": state_payload.get("active_mode") if isinstance(state_payload, dict) and state_payload.get("active_mode") in BUILTIN_MODES else None,
        "workspace_digest": state_payload.get("workspace_digest") if isinstance(state_payload, dict) and _is_hex64(state_payload.get("workspace_digest")) else None,
        "definitions_digest": defs_payload.get("definitions_digest") if isinstance(defs_payload, dict) and _is_hex64(defs_payload.get("definitions_digest")) else None,
        "definitions_sha256": sha256_hex(raw_defs) if raw_defs else None,
        "state_digest": state_payload.get("state_digest") if isinstance(state_payload, dict) and _is_hex64(state_payload.get("state_digest")) else None,
    }
    _finalize(report, "verify_digest")
    if expect_digest is not None and expect_digest != report["verify_digest"]:
        issues.append(_issue("expected_digest_mismatch", "--expect-digest 与当前 verify_digest 不符（已变化/过期）", "/verify_digest", "stale"))
        counts["stale"] += 1
        counts["issues"] = len(issues)
        report["state"] = "invalid" if has_invalid else "stale"
        report["verified"] = False
        report.pop("verify_digest", None)
        _finalize(report, "verify_digest")
    if report["state"] == "invalid":
        raise _invalid("work-mode 完整性失败（invalid，被篡改/损坏 fail-closed）：" + (issues[0]["message"] if issues else "invalid"), result=report)
    if report["state"] == "stale":
        raise _stale("work-mode 已 stale（定义源漂移或摘要过期，fail-closed 零写）：" + (issues[0]["message"] if issues else "stale"), result=report)
    return report
