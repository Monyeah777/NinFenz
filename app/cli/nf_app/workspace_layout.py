"""V7-69 布局保存（nf-workspace-layout/1）纯 Python 引擎。

命名保存/切换面板布局：内置 writing / review / assembly 三套预设 + 自定义布局（不可变，自文件或预设复制保存）；
active 选择持久化到 <root>/workspace-layouts/current.json 并保留 history；resolve --viewport 按 flex/min/max
重算几何（rects 为整数、非负、在 viewport 内、互不重叠；空间不足时次要面板进 overflow 并带 reason，
editor 始终保留）；reset-default 恢复内置写作布局并持久化；verify 复算 layout / active / resolved 摘要与几何，
篡改 fail-closed（corrupt 003），--expect-digest 不符 stale 004。纯 Python；未接 Rust op / MCP / Studio / TUI。
"""
from __future__ import annotations

import copy
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator

from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict
from .errors import AppError
from .io_utils import write_bytes_atomic
from .paths import schema_dir

RECORD_SCHEMA = "nf-workspace-layout/1"
ACTIVE_SCHEMA = "nf-workspace-layout-active/1"
RESOLVED_SCHEMA = "nf-workspace-layout-resolved/1"
OPERATION_SCHEMA = "nf-workspace-layout-operation/1"
SHOW_SCHEMA = "nf-workspace-layout-show/1"
LIST_SCHEMA = "nf-workspace-layout-list/1"
CURRENT_SCHEMA = "nf-workspace-layout-current/1"
VERIFY_SCHEMA = "nf-workspace-layout-verify/1"

LAYOUTS_DIR = "workspace-layouts"
CUSTOM_DIR = "layouts"
CURRENT_FILE = "current.json"
DEFAULT_LAYOUT = "writing"
DEFAULT_AT = "1970-01-01T00:00:00Z"
DEFAULT_BY = "human:local"
BUILTIN_BY = "nf:builtin"
BUILTIN_NAMES = ("writing", "review", "assembly")
KNOWN_PANELS = ("outline", "editor", "inspector", "review", "preview", "assets", "timeline")
REGIONS = ("left", "center", "right", "bottom")
COLUMN_REGIONS = ("left", "center", "right")
REGION_RANK = {"left": 0, "center": 1, "right": 2, "bottom": 3}
COL_DROP_RANK = {"right": 0, "left": 1}
OVERFLOW_REASONS = ("hidden_in_layout", "insufficient_width", "insufficient_height")
MAX_HISTORY = 256
MIN_VIEW_W = 160
MAX_VIEW_W = 16384
MIN_VIEW_H = 120
MAX_VIEW_H = 16384
DEFAULT_VIEWPORT = "1440x900"

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
ID_RE = re.compile(r"^wlt_[0-9a-f]{16}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$")
VIEW_RE = re.compile(r"^([0-9]{1,5})x([0-9]{1,5})$")
_WIN_RESERVED = {"con", "prn", "aux", "nul"} | {"com%d" % i for i in range(1, 10)} | {"lpt%d" % i for i in range(1, 10)}

SCHEMA_FILES = {
    "record": "nf-workspace-layout.schema.json",
    "active": "nf-workspace-layout-active.schema.json",
    "resolved": "nf-workspace-layout-resolved.schema.json",
    "operation": "nf-workspace-layout-operation.schema.json",
    "show": "nf-workspace-layout-show.schema.json",
    "list": "nf-workspace-layout-list.schema.json",
    "current": "nf-workspace-layout-current.schema.json",
    "verify": "nf-workspace-layout-verify.schema.json",
}

CHECK_KEYS = (
    "closed_schema", "name", "builtin_flag", "created_at", "by", "panels", "editor", "panel_ids_unique",
    "order_unique_per_region", "min_le_max", "column_constraints", "id", "layout_digest",
    "active_schema", "history_chain", "state_digest", "active_layout_resolvable",
    "resolved_schema", "resolved_digest", "rects_in_bounds", "rects_no_overlap", "rects_positive_int",
    "panels_accounted", "overflow_reason", "editor_visible", "geometry_recompute",
)

_FIX = {
    "NF-WLT-001": "按 nf workspace-layout --help 与 app/schema/workspace_layout/ closed schema 修正输入：NAME 为 [a-z0-9][a-z0-9_-]{0,31} 的自定义名（不得为 writing/review/assembly/default/Windows 保留设备名）；panels 至少 1 项，id 只能取 " + "|".join(KNOWN_PANELS) + " 且唯一，region 取 left|center|right|bottom，order>=0 且同 region 不重复，flex 1..12；横向面板需 min_width>=1 且 max_width>=min_width，bottom 面板需 min_height>=1 且 max_height>=min_height；必须恰好有一个 visible=true、region=center、不可折叠的 editor；--viewport WxH（" + str(MIN_VIEW_W) + ".." + str(MAX_VIEW_W) + " x " + str(MIN_VIEW_H) + ".." + str(MAX_VIEW_H) + "）；--at 为 ISO8601；--by 为 1..120 字符无控制符；--expect-digest 为 64 位小写 hex",
    "NF-WLT-002": "核对 --root 与 NAME：自定义布局在 <root>/workspace-layouts/layouts/<name>.json，内置布局 writing/review/assembly 无需文件；current 在 <root>/workspace-layouts/current.json；show/switch/resolve/current/verify 引用的目标必须存在且为普通文件，不创建不编造；list/current 对缺失 root 返回隐式默认（writing），不建目录",
    "NF-WLT-003": "布局/current/几何已损坏或被篡改（corrupt）：用 nf workspace-layout verify [NAME] [--resolved FILE] 与 list 看 issues[].code/path；不要手改 workspace-layouts/ 下文件；从可信备份恢复或重新 save 一个不同 NAME 的布局；verify 不修复不重建；无效 current 下的 switch/reset-default 拒绝写入",
    "NF-WLT-004": "布局已 stale：--expect-digest 与当前 layout_digest 不符（expected_digest_mismatch，零写）；用 nf workspace-layout show NAME 或 verify NAME 取最新 layout_digest 后重试",
    "NF-WLT-005": "布局名冲突（零写）：writing/review/assembly/default 为内置/保留名，不可 save；同名自定义布局已存在且内容不同（或已损坏）默认拒绝覆盖，不写文件不改历史；同 panels 同 by 的重复 save 幂等 already；要改布局请换一个新 NAME 保存",
}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=fix or _FIX.get(code, "按 nf workspace-layout --help 使用"), path=path, result=result)


def _no_ctl(s: str) -> bool:
    return all(ord(c) >= 32 and ord(c) != 127 for c in s)


def _at_ok(at: Any) -> bool:
    if not isinstance(at, str) or not (0 < len(at) <= 64) or not _no_ctl(at) or not AT_RE.fullmatch(at):
        return False
    try:
        datetime.fromisoformat(at[:-1] + "+00:00" if at.endswith("Z") else at)
    except ValueError:
        return False
    return True


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_at(at: Any) -> str:
    if at is None:
        return now_iso()
    if not _at_ok(at):
        _err("NF-WLT-001", "--at 必须是合法 ISO8601 UTC/带偏移时间（<=64，无控制字符/换行），实际 " + repr(at), path="$.created_at")
    return at


def _name_problem(name: Any) -> str | None:
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        return "name 只允许 [a-z0-9][a-z0-9_-]{0,31}（小写安全名，<=32 字符）"
    if name.lower() in _WIN_RESERVED:
        return "name 不得为 Windows 保留设备名"
    return None


def _custom_name_problem(name: Any) -> str | None:
    prob = _name_problem(name)
    if prob:
        return prob
    if name in BUILTIN_NAMES:
        return "name " + repr(name) + " 为内置预设保留，不可保存自定义布局（可 switch 它）"
    if name == "default":
        return "name 'default' 保留给内置默认（reset-default 回到 writing），不可用作自定义布局名"
    return None


def _by_problem(by: Any) -> str | None:
    if not isinstance(by, str) or not (1 <= len(by) <= 120) or not _no_ctl(by):
        return "by 必须是 1..120 字符且不含控制字符的字符串"
    return None


def parse_viewport(text: Any) -> tuple[int, int]:
    if not isinstance(text, str):
        _err("NF-WLT-001", "--viewport 必须是 WxH 形式（如 1440x900）", path="$.viewport")
    m = VIEW_RE.fullmatch(text)
    if not m:
        _err("NF-WLT-001", "--viewport 必须是 WxH（纯整数，如 1440x900），实际 " + repr(text), path="$.viewport")
    w = int(m.group(1))
    h = int(m.group(2))
    if not (MIN_VIEW_W <= w <= MAX_VIEW_W and MIN_VIEW_H <= h <= MAX_VIEW_H):
        _err("NF-WLT-001", "--viewport 超出允许范围：" + str(MIN_VIEW_W) + ".." + str(MAX_VIEW_W) + " x " + str(MIN_VIEW_H) + ".." + str(MAX_VIEW_H) + "，实际 " + text, path="$.viewport")
    return w, h


def _schema_root() -> Path:
    return schema_dir() / "workspace_layout"


_SCHEMA_CACHE: dict[str, Draft202012Validator] = {}


def _validator(key: str) -> Draft202012Validator:
    v = _SCHEMA_CACHE.get(key)
    if v is None:
        path = _schema_root() / SCHEMA_FILES[key]
        v = Draft202012Validator(loads_strict(path.read_bytes()))
        _SCHEMA_CACHE[key] = v
    return v


def _json_path(parts: Any) -> str:
    out = "$"
    for p in parts:
        out += "/" + str(p)
    return out


def _schema_errors(key: str, doc: Any) -> list[tuple[str, str]]:
    errs = sorted(_validator(key).iter_errors(doc), key=lambda e: _json_path(e.absolute_path))
    return [(_json_path(e.absolute_path), str(e.message)[:240]) for e in errs[:20]]


def _assert_output(key: str, doc: Any) -> None:
    errs = _schema_errors(key, doc)
    if errs:
        _err("NF-WLT-001", "实现缺陷：输出不符合 closed schema " + SCHEMA_FILES[key] + "：" + errs[0][0] + " " + errs[0][1], path=errs[0][0])


def _issue(code: str, path: str, reason: str) -> dict:
    return {"code": code, "path": path, "reason": reason[:300]}


# --------------------------------------------------------------------------- records
def _make_record(name: str, panels: list, created_at: str, *, builtin: bool, by: str) -> dict:
    rec: dict = {
        "schema": RECORD_SCHEMA, "name": name, "builtin": builtin, "version": 1,
        "panels": copy.deepcopy(panels), "created_at": created_at, "by": by,
    }
    rec["id"] = "wlt_" + digest({
        "schema": "nf-workspace-layout-id/1", "name": name, "created_at": created_at,
        "builtin": builtin, "panels": rec["panels"],
    })[:16]
    rec["layout_digest"] = digest(rec)
    return rec


def _p(pid: str, region: str, order: int, *, flex: int = 1, min_w: int | None = None, max_w: int | None = None,
       min_h: int | None = None, max_h: int | None = None, width: int | None = None, height: int | None = None,
       visible: bool = True, collapsible: bool = False) -> dict:
    out: dict = {"id": pid, "region": region, "order": order, "visible": visible, "flex": flex, "collapsible": collapsible}
    if min_w is not None:
        out["min_width"] = min_w
    if max_w is not None:
        out["max_width"] = max_w
    if min_h is not None:
        out["min_height"] = min_h
    if max_h is not None:
        out["max_height"] = max_h
    if width is not None:
        out["width"] = width
    if height is not None:
        out["height"] = height
    return out


WRITING_PANELS: list = [
    _p("outline", "left", 0, flex=1, min_w=180, max_w=320, min_h=120, width=240, collapsible=True),
    _p("editor", "center", 0, flex=4, min_w=420, max_w=8192, min_h=240, collapsible=False),
    _p("inspector", "right", 0, flex=1, min_w=220, max_w=360, min_h=120, width=280, collapsible=True),
]
REVIEW_PANELS: list = [
    _p("outline", "left", 0, flex=1, min_w=200, max_w=300, min_h=120, width=220, collapsible=True),
    _p("editor", "center", 0, flex=3, min_w=380, min_h=240, collapsible=False),
    _p("review", "right", 0, flex=2, min_w=300, max_w=520, min_h=140, width=380, collapsible=True),
    _p("inspector", "bottom", 0, flex=1, min_h=80, max_h=180, height=100, collapsible=True),
]
ASSEMBLY_PANELS: list = [
    _p("assets", "left", 0, flex=1, min_w=200, max_w=340, min_h=120, width=240, collapsible=True),
    _p("preview", "center", 0, flex=3, min_w=360, min_h=140, collapsible=True),
    _p("inspector", "right", 0, flex=1, min_w=220, max_w=340, min_h=120, width=280, collapsible=True),
    _p("timeline", "bottom", 0, flex=2, min_h=80, max_h=200, height=110, collapsible=True),
    _p("editor", "center", 1, flex=2, min_w=320, min_h=160, collapsible=False),
]
BUILTIN_LAYOUTS: dict[str, dict] = {
    "writing": _make_record("writing", WRITING_PANELS, DEFAULT_AT, builtin=True, by=BUILTIN_BY),
    "review": _make_record("review", REVIEW_PANELS, DEFAULT_AT, builtin=True, by=BUILTIN_BY),
    "assembly": _make_record("assembly", ASSEMBLY_PANELS, DEFAULT_AT, builtin=True, by=BUILTIN_BY),
}


def _panel_problem(panels: Any) -> tuple[str, str] | None:
    if not isinstance(panels, list) or not panels:
        return "$.panels", "panels 必须是非空数组"
    seen: dict[str, int] = {}
    orders: dict[tuple, int] = {}
    for i, p in enumerate(panels):
        base = "$.panels[" + str(i) + "]"
        if not isinstance(p, dict):
            return base, "panel 必须是对象"
        pid = p.get("id")
        if pid not in KNOWN_PANELS:
            return base + ".id", "未知 panel id：" + repr(pid) + "（允许：" + "|".join(KNOWN_PANELS) + "）"
        if pid in seen:
            return base + ".id", "panel id 重复：" + str(pid) + "（首见下标 " + str(seen[pid]) + "）"
        seen[pid] = i
        region = p.get("region")
        if region not in REGIONS:
            return base + ".region", "未知 region：" + repr(region)
        key = (region, p.get("order"))
        if key in orders:
            return base + ".order", "同 region 的 order 重复：" + str(region) + "/" + str(p.get("order"))
        orders[key] = i
        if region in COLUMN_REGIONS:
            if "min_width" not in p:
                return base + ".min_width", "region=" + str(region) + " 的面板必须给出 min_width"
            if "max_width" in p and p["max_width"] < p["min_width"]:
                return base + ".max_width", "max_width 不得小于 min_width（" + str(p["max_width"]) + " < " + str(p["min_width"]) + "）"
        else:
            if "min_height" not in p:
                return base + ".min_height", "region=bottom 的面板必须给出 min_height"
            if "max_height" in p and p["max_height"] < p["min_height"]:
                return base + ".max_height", "max_height 不得小于 min_height（" + str(p["max_height"]) + " < " + str(p["min_height"]) + "）"
        if "min_width" in p and "max_width" in p and p["max_width"] < p["min_width"]:
            return base + ".max_width", "max_width 不得小于 min_width"
        if "min_height" in p and "max_height" in p and p["max_height"] < p["min_height"]:
            return base + ".max_height", "max_height 不得小于 min_height"
    editors = [p for p in panels if p.get("id") == "editor"]
    if len(editors) != 1:
        return "$.panels", "必须恰好有一个 id='editor' 的面板（当前 " + str(len(editors)) + " 个）"
    ed = editors[0]
    if ed.get("region") != "center":
        return "$.panels", "editor 必须在 region=center"
    if ed.get("visible") is not True:
        return "$.panels", "editor 必须 visible=true（必要编辑器不得隐藏）"
    if ed.get("collapsible") is True:
        return "$.panels", "editor 不得 collapsible=true（必要编辑器不可折叠）"
    for region in COLUMN_REGIONS:
        grp = [p for p in panels if p.get("region") == region]
        if not grp:
            continue
        col_min = max(p["min_width"] for p in grp)
        maxes = [p["max_width"] for p in grp if "max_width" in p]
        if maxes and col_min > min(maxes):
            return "$.panels", "同列（region=" + region + "）面板 min_width 最大值 " + str(col_min) + " 超过该列 max_width 最小值 " + str(min(maxes))
    for region in REGIONS:
        grp = [p for p in panels if p.get("region") == region]
        if not grp:
            continue
        if all("min_height" in p for p in grp) and all("max_height" in p for p in grp):
            lo = sum(p["min_height"] for p in grp)
            hi = sum(p["max_height"] for p in grp)
            if lo > hi:
                return "$.panels", "region=" + region + " 的高度约束冲突：min_height 合计 " + str(lo) + " > max_height 合计 " + str(hi)
    return None


def verify_layout_doc(raw: bytes, *, expected_name: str | None = None, builtin_expected: bool | None = None) -> tuple[list[dict], dict | None]:
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        return [_issue("bad_json", "$", str(exc)[:200])], None
    if not isinstance(doc, dict):
        return [_issue("schema_invalid", "$", "布局必须是 JSON 对象")], None
    errs = _schema_errors("record", doc)
    if errs:
        return [_issue("schema_invalid", path, msg) for path, msg in errs], doc
    issues: list[dict] = []
    name = doc["name"]
    if expected_name is not None and name != expected_name:
        issues.append(_issue("name_mismatch", "$.name", "文件名为 " + repr(expected_name) + "，布局 name 为 " + repr(name)))
    if builtin_expected is True:
        if doc["builtin"] is not True:
            issues.append(_issue("builtin_flag_mismatch", "$.builtin", "内置预设 builtin 必须为 true"))
        if name not in BUILTIN_NAMES:
            issues.append(_issue("name_invalid", "$.name", "内置预设名必须为 writing|review|assembly"))
    elif builtin_expected is False:
        if doc["builtin"] is not False:
            issues.append(_issue("builtin_flag_mismatch", "$.builtin", "自定义布局 builtin 必须为 false"))
        nprob = _custom_name_problem(name)
        if nprob:
            issues.append(_issue("name_invalid", "$.name", nprob))
    else:
        nprob = _name_problem(name)
        if nprob:
            issues.append(_issue("name_invalid", "$.name", nprob))
    if not _at_ok(doc["created_at"]):
        issues.append(_issue("created_at_invalid", "$.created_at", "created_at 必须是合法 ISO8601（<=64，无控制字符）"))
    bprob = _by_problem(doc["by"])
    if bprob:
        issues.append(_issue("by_invalid", "$.by", bprob))
    pprob = _panel_problem(doc["panels"])
    if pprob:
        issues.append(_issue("panels_invalid", pprob[0], pprob[1]))
    try:
        want_id = "wlt_" + digest({
            "schema": "nf-workspace-layout-id/1", "name": doc["name"], "created_at": doc["created_at"],
            "builtin": doc["builtin"], "panels": doc["panels"],
        })[:16]
    except (CanonicalError, TypeError, ValueError) as exc:
        want_id = ""
        issues.append(_issue("panels_invalid", "$.panels", "panels 不可 canonical：" + str(exc)[:160]))
    if doc["id"] != want_id:
        issues.append(_issue("id_mismatch", "$.id", "id 应为 " + want_id))
    try:
        want_digest = digest({k: v for k, v in doc.items() if k != "layout_digest"})
    except (CanonicalError, TypeError, ValueError) as exc:
        want_digest = ""
        issues.append(_issue("panels_invalid", "$.panels", "记录不可 canonical：" + str(exc)[:160]))
    if doc["layout_digest"] != want_digest:
        issues.append(_issue("layout_digest_mismatch", "$.layout_digest", "layout_digest 与记录（去 layout_digest）复算不符"))
    return issues, doc


# --------------------------------------------------------------------------- active state
def _make_active(active: str, history: list) -> dict:
    doc: dict = {"schema": ACTIVE_SCHEMA, "active": active, "history": copy.deepcopy(history)}
    doc["state_digest"] = digest(doc)
    return doc


IMPLICIT_HISTORY: list = [{"seq": 0, "action": "init", "name": DEFAULT_LAYOUT, "from": None, "at": DEFAULT_AT}]
IMPLICIT_ACTIVE: dict = _make_active(DEFAULT_LAYOUT, IMPLICIT_HISTORY)


def verify_active_doc(raw: bytes) -> tuple[list[dict], dict | None]:
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        return [_issue("bad_json", "$", str(exc)[:200])], None
    if not isinstance(doc, dict):
        return [_issue("schema_invalid", "$", "current 必须是 JSON 对象")], None
    errs = _schema_errors("active", doc)
    if errs:
        return [_issue("schema_invalid", path, msg) for path, msg in errs], doc
    issues: list[dict] = []
    hist = doc["history"]
    active = doc["active"]
    if _name_problem(active):
        issues.append(_issue("name_invalid", "$.active", "active 不是合法布局名"))
    if hist[0]["action"] != "init" or hist[0]["name"] != DEFAULT_LAYOUT or hist[0]["from"] is not None:
        issues.append(_issue("history_invalid", "$.history[0]", "history[0] 必须为 init writing from=null"))
    for i, e in enumerate(hist):
        base = "$.history[" + str(i) + "]"
        if e["seq"] != i:
            issues.append(_issue("history_invalid", base + ".seq", "seq 必须等于下标 " + str(i)))
        if not _at_ok(e["at"]):
            issues.append(_issue("history_invalid", base + ".at", "at 必须是合法 ISO8601"))
        prev = hist[i - 1]["name"] if i > 0 else None
        if e["from"] != prev:
            issues.append(_issue("history_invalid", base + ".from", "from 必须等于上一条 name（首条为 null）"))
        if i > 0:
            if e["action"] not in ("switch", "reset"):
                issues.append(_issue("history_invalid", base + ".action", "后续事件 action 只允许 switch|reset"))
            if e["action"] == "switch" and e["name"] == e["from"]:
                issues.append(_issue("history_invalid", base + ".name", "switch 不得切到当前 active（重复切换幂等不入历史）"))
            if e["action"] == "reset" and e["name"] != DEFAULT_LAYOUT:
                issues.append(_issue("history_invalid", base + ".name", "reset 事件 name 必须为 " + DEFAULT_LAYOUT))
    if hist[-1]["name"] != active:
        issues.append(_issue("history_invalid", "$.active", "active 必须等于 history 末条的 name"))
    try:
        want = digest({k: v for k, v in doc.items() if k != "state_digest"})
    except (CanonicalError, TypeError, ValueError) as exc:
        want = ""
        issues.append(_issue("schema_invalid", "$", "current 不可 canonical：" + str(exc)[:160]))
    if doc["state_digest"] != want:
        issues.append(_issue("state_digest_mismatch", "$.state_digest", "state_digest 与 current（去 state_digest）复算不符"))
    return issues, doc


def _append_history(hist: list, action: str, name: str, at: str) -> list:
    out = copy.deepcopy(hist)
    out.append({"seq": len(out), "action": action, "name": name, "from": out[-1]["name"], "at": at})
    if len(out) > MAX_HISTORY:
        out = [out[0]] + out[-(MAX_HISTORY - 1):]
    for i, e in enumerate(out):
        e["seq"] = i
    return out


# --------------------------------------------------------------------------- geometry
def _alloc(total: int, items: list[dict]) -> list[int]:
    """整数一维分配：先满足 min，再按 weight 公平增加且不超过 max；sum(min) <= total。"""
    w = [it["min"] for it in items]
    rem = total - sum(w)
    if rem < 0:
        return w
    while rem > 0:
        best = -1
        for i, it in enumerate(items):
            if w[i] >= it["max"]:
                continue
            if best < 0 or w[i] * items[best]["weight"] < w[best] * it["weight"]:
                best = i
        if best < 0:
            break
        w[best] += 1
        rem -= 1
    return w


def _drop_key(p: dict) -> tuple:
    return (0 if p.get("collapsible") is True else 1, p.get("flex", 1), p["id"])


def solve_geometry(layout: dict, vw: int, vh: int) -> tuple[list[dict], list[dict]]:
    """把布局解成合法矩形：先宽度选列（不足则按优先级折叠次要列），再高度分配/折叠，bottom 先预留。"""
    panels = layout["panels"]
    pmap = {p["id"]: p for p in panels}
    editor = pmap["editor"]
    overflow_reason: dict[str, str] = {}
    visible = []
    for p in panels:
        if p.get("visible") is True:
            visible.append(p)
        else:
            overflow_reason[p["id"]] = "hidden_in_layout"
    by_region: dict[str, list] = {r: [] for r in REGIONS}
    for p in visible:
        by_region[p["region"]].append(p)
    for r in REGIONS:
        by_region[r].sort(key=lambda p: (p.get("order", 0), p["id"]))
    bottom = list(by_region["bottom"])
    bottom_h = 0
    if bottom:
        mins = [p["min_height"] for p in bottom]
        maxes = [p.get("max_height", vh) for p in bottom]
        desired = [p.get("height") or max(p["min_height"], 120) for p in bottom]
        lo = sum(mins)
        avail = vh - editor["min_height"]
        if lo <= avail:
            hi = min(avail, sum(maxes))
            bottom_h = max(lo, min(hi, max(lo, sum(desired))))
        else:
            for p in bottom:
                overflow_reason[p["id"]] = "insufficient_height"
            bottom = []
    row_h = vh - bottom_h
    cols: list[dict] = []
    for r in COLUMN_REGIONS:
        grp = by_region[r]
        if not grp:
            continue
        col_min = max(p["min_width"] for p in grp)
        maxes = [p["max_width"] for p in grp if "max_width" in p]
        col_max = min(maxes) if maxes else vw
        cols.append({"region": r, "panels": grp, "min": col_min, "max": max(col_min, col_max), "weight": max(p.get("flex", 1) for p in grp)})
    while sum(c["min"] for c in cols) > vw:
        cands = [c for c in cols if c["region"] != "center"]
        if not cands:
            c = cols[0]
            c["min"] = vw
            c["max"] = max(vw, min(c["max"], vw))
            break
        cands.sort(key=lambda c: (
            0 if all(p.get("collapsible") is True for p in c["panels"]) else 1,
            c["weight"], COL_DROP_RANK[c["region"]], c["panels"][0]["id"],
        ))
        c = cands[0]
        cols.remove(c)
        for p in c["panels"]:
            overflow_reason[p["id"]] = "insufficient_width"
    for c in cols:
        c["max"] = max(c["min"], min(c["max"], vw))
    widths = _alloc(vw, [{"min": c["min"], "max": c["max"], "weight": c["weight"]} for c in cols])
    rects: list[dict] = []
    x_cursor = 0
    for c, cw in zip(cols, widths):
        cx = x_cursor
        x_cursor += cw
        grp = list(c["panels"])
        while sum(p.get("min_height", 0) for p in grp) > row_h:
            cands = [p for p in grp if p["id"] != "editor"]
            if not cands:
                break
            cands.sort(key=_drop_key)
            dp = cands[0]
            grp.remove(dp)
            overflow_reason[dp["id"]] = "insufficient_height"
        if not grp:
            continue
        items = []
        for p in grp:
            mn = min(p.get("min_height", 0), row_h)
            mx = p.get("max_height", row_h)
            if mx < mn:
                mx = mn
            items.append({"min": mn, "max": mx, "weight": p.get("flex", 1)})
        heights = _alloc(row_h, items)
        y_cursor = 0
        for p, ph in zip(grp, heights):
            rects.append({"id": p["id"], "x": cx, "y": y_cursor, "w": cw, "h": ph, "visible": True})
            y_cursor += ph
    if bottom:
        items = []
        for p in bottom:
            mn = p["min_height"]
            mx = max(mn, p.get("max_height", bottom_h))
            items.append({"min": mn, "max": mx, "weight": p.get("flex", 1)})
        heights = _alloc(bottom_h, items)
        y_cursor = row_h
        for p, ph in zip(bottom, heights):
            rects.append({"id": p["id"], "x": 0, "y": y_cursor, "w": vw, "h": ph, "visible": True})
            y_cursor += ph
    rects.sort(key=lambda r: (REGION_RANK[pmap[r["id"]]["region"]], pmap[r["id"]].get("order", 0), r["id"]))
    overflow = [{"id": p["id"], "reason": overflow_reason[p["id"]]} for p in panels if p["id"] in overflow_reason]
    return rects, overflow


def _resolved_doc(layout: dict, vw: int, vh: int) -> dict:
    rects, overflow = solve_geometry(layout, vw, vh)
    res = {
        "schema": RESOLVED_SCHEMA, "name": layout["name"], "layout_digest": layout["layout_digest"],
        "viewport": {"width": vw, "height": vh}, "rects": rects, "overflow": overflow,
        "panel_count": len(layout["panels"]), "visible_count": len(rects),
    }
    res["resolved_digest"] = digest(res)
    _assert_output("resolved", res)
    return res


def _overlap(a: dict, b: dict) -> bool:
    return not (a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"] or a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"])


def _resolved_problems(doc: dict, layout: dict) -> list[dict]:
    probs: list[dict] = []
    vp = doc["viewport"]
    vw, vh = vp["width"], vp["height"]
    panels = layout["panels"]
    pmap = {p["id"]: p for p in panels}
    rects = doc["rects"]
    overflow = doc["overflow"]
    rids = [r["id"] for r in rects]
    oids = [o["id"] for o in overflow]
    if len(set(rids)) != len(rids):
        probs.append(_issue("rects_duplicate", "$.rects", "rects 中 panel id 重复"))
    if len(set(oids)) != len(oids):
        probs.append(_issue("overflow_duplicate", "$.overflow", "overflow 中 panel id 重复"))
    if set(rids) & set(oids):
        probs.append(_issue("panel_in_both", "$.rects", "同一 panel 同时出现在 rects 与 overflow：" + ",".join(sorted(set(rids) & set(oids)))))
    if set(rids) | set(oids) != set(pmap):
        probs.append(_issue("panels_unaccounted", "$", "rects+overflow 必须恰好覆盖布局的所有 panel"))
    if doc["panel_count"] != len(panels):
        probs.append(_issue("panel_count_mismatch", "$.panel_count", "panel_count 与布局不一致"))
    if doc["visible_count"] != len(rects):
        probs.append(_issue("visible_count_mismatch", "$.visible_count", "visible_count 与 rects 数量不一致"))
    if doc["layout_digest"] != layout["layout_digest"]:
        probs.append(_issue("layout_digest_mismatch", "$.layout_digest", "layout_digest 与布局不一致"))
    bottom_ys = [r["y"] for r in rects if pmap.get(r["id"], {}).get("region") == "bottom"]
    row_h = min(bottom_ys) if bottom_ys else vh
    for i, r in enumerate(rects):
        base = "$.rects[" + str(i) + "]"
        if not all(isinstance(r[k], int) and not isinstance(r[k], bool) for k in ("x", "y", "w", "h")):
            probs.append(_issue("rect_not_int", base, "x/y/w/h 必须是整数"))
            continue
        if r["x"] < 0 or r["y"] < 0 or r["w"] < 1 or r["h"] < 1:
            probs.append(_issue("rect_non_positive", base, "x/y 必须非负且 w/h 必须为正"))
        if r["x"] + r["w"] > vw or r["y"] + r["h"] > vh:
            probs.append(_issue("rect_out_of_bounds", base, "rect 越出 viewport"))
        p = pmap.get(r["id"])
        if p is None:
            continue
        if p.get("visible") is not True:
            probs.append(_issue("hidden_panel_has_rect", base, "布局声明 visible=false 的 panel 不应有 rect"))
        if p.get("region") == "bottom":
            if r["x"] != 0 or r["w"] != vw:
                probs.append(_issue("bottom_not_full_width", base, "bottom 面板必须 x=0,w=viewport.width"))
        else:
            if "min_width" in p and vw >= p["min_width"] and r["w"] < p["min_width"]:
                probs.append(_issue("below_min_width", base, "可见面板宽 " + str(r["w"]) + " 小于 min_width " + str(p["min_width"])))
            if "max_width" in p and r["w"] > p["max_width"]:
                probs.append(_issue("above_max_width", base, "可见面板宽 " + str(r["w"]) + " 大于 max_width " + str(p["max_width"])))
        area = row_h if p.get("region") != "bottom" else vh - row_h
        if "min_height" in p and area >= p["min_height"] and r["h"] < p["min_height"]:
            probs.append(_issue("below_min_height", base, "可见面板高 " + str(r["h"]) + " 小于 min_height " + str(p["min_height"])))
        if "max_height" in p and r["h"] > p["max_height"]:
            probs.append(_issue("above_max_height", base, "可见面板高 " + str(r["h"]) + " 大于 max_height " + str(p["max_height"])))
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            a, b = rects[i], rects[j]
            if all(isinstance(a[k], int) and isinstance(b[k], int) for k in ("x", "y", "w", "h")) and _overlap(a, b):
                probs.append(_issue("rects_overlap", "$.rects[" + str(i) + "]", "rects 与 " + str(a["id"]) + " / " + str(b["id"]) + " 重叠"))
    if "editor" not in rids:
        probs.append(_issue("editor_not_visible", "$.rects", "必要编辑器 editor 必须始终有可见 rect"))
    for i, o in enumerate(overflow):
        base = "$.overflow[" + str(i) + "]"
        p = pmap.get(o["id"])
        if p is None:
            continue
        if o["reason"] == "hidden_in_layout":
            if p.get("visible") is True:
                probs.append(_issue("overflow_reason_mismatch", base, "visible=true 的面板不能以 hidden_in_layout 进入 overflow"))
        else:
            if p.get("visible") is not True:
                probs.append(_issue("overflow_reason_mismatch", base, "布局声明隐藏的面板必须用 hidden_in_layout"))
    for p in panels:
        if p.get("visible") is False and p["id"] not in oids:
            probs.append(_issue("hidden_panel_unaccounted", "$.overflow", "隐藏面板 " + p["id"] + " 必须在 overflow 带原因"))
    return probs


# --------------------------------------------------------------------------- storage helpers
def _base(rootp: Path) -> Path:
    return rootp / LAYOUTS_DIR


def _layouts_dir(rootp: Path) -> Path:
    return _base(rootp) / CUSTOM_DIR


def _layout_path(rootp: Path, name: str) -> Path:
    return _layouts_dir(rootp) / (name + ".json")


def _current_path(rootp: Path) -> Path:
    return _base(rootp) / CURRENT_FILE


def _rel(rootp: Path, path: Path) -> str:
    return path.relative_to(rootp).as_posix()


def _load_current(rootp: Path) -> tuple[dict | None, bool, list[dict]]:
    p = _current_path(rootp)
    if not p.exists() and not p.is_symlink():
        return copy.deepcopy(IMPLICIT_ACTIVE), False, []
    if p.is_symlink() or not p.is_file():
        return None, True, [_issue("not_regular_file", "$", "current 不是普通文件（拒绝跟随符号链接/目录）")]
    try:
        raw = p.read_bytes()
    except OSError as exc:
        return None, True, [_issue("unreadable", "$", "current 读取失败：" + str(exc)[:160])]
    issues, doc = verify_active_doc(raw)
    if issues:
        return doc if isinstance(doc, dict) else None, True, issues
    return doc, True, []


def _read_raw(path: Path, what: str) -> bytes:
    if path.is_symlink() or not path.is_file():
        _err("NF-WLT-002", what + " 不存在或不是普通文件：" + str(path), path=what)
    try:
        return path.read_bytes()
    except OSError as exc:
        _err("NF-WLT-002", what + " 读取失败：" + str(exc)[:160], path=what)


def _inspect_custom(rootp: Path, name: str, path: Path) -> tuple[dict, dict | None]:
    item: dict = {
        "name": name, "kind": "custom", "path": _rel(rootp, path), "present": True, "state": "corrupt",
        "valid": False, "stale": False, "issues": [], "id": None, "layout_digest": None,
    }
    nprob = _custom_name_problem(name)
    if nprob:
        item["issues"] = [_issue("name_invalid", "$.name", "文件名不是合法自定义布局名：" + nprob)]
        return item, None
    if path.is_symlink() or not path.is_file():
        item["issues"] = [_issue("not_regular_file", "$", "不是普通文件（拒绝跟随符号链接/目录）")]
        return item, None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        item["issues"] = [_issue("unreadable", "$", "读取失败：" + str(exc)[:160])]
        return item, None
    issues, doc = verify_layout_doc(raw, expected_name=name, builtin_expected=False)
    if issues:
        item["issues"] = issues
        return item, doc if isinstance(doc, dict) else None
    assert doc is not None
    item.update({"state": "valid", "valid": True, "issues": [], "id": doc["id"], "layout_digest": doc["layout_digest"]})
    return item, doc


def _get_layout_or_report(rootp: Path, name: str) -> tuple[dict | None, list[dict]]:
    if name in BUILTIN_NAMES:
        return BUILTIN_LAYOUTS[name], []
    if _custom_name_problem(name):
        return None, [_issue("name_invalid", "$.name", "不是合法布局名")]
    p = _layout_path(rootp, name)
    if p.is_symlink() or not p.is_file():
        return None, [_issue("layout_missing", "$.name", "自定义布局不存在：" + LAYOUTS_DIR + "/" + CUSTOM_DIR + "/" + name + ".json")]
    item, doc = _inspect_custom(rootp, name, p)
    if not item["valid"] or doc is None:
        return None, item["issues"] or [_issue("layout_invalid", "$.name", "自定义布局无效")]
    return doc, []


def _operation(action: str, *, name: str, active: str, previous_active: str | None, layout: dict, state: dict) -> dict:
    res = {
        "schema": OPERATION_SCHEMA, "action": action, "written": action != "already", "already": action == "already",
        "name": name, "active": active, "previous_active": previous_active, "id": layout["id"],
        "layout_digest": layout["layout_digest"], "state_digest": state["state_digest"],
        "history_count": len(state["history"]),
    }
    res["result_digest"] = digest(res)
    _assert_output("operation", res)
    return res


def _write_current(rootp: Path, doc: dict) -> None:
    write_bytes_atomic(_current_path(rootp), canonical_bytes(doc))


# --------------------------------------------------------------------------- operations
def save_layout(root: Path | str, name: str, *, source: str | None = None, definition: Any = None, at: str | None = None, by: str | None = None) -> dict:
    nprob = _custom_name_problem(name)
    if nprob:
        _err("NF-WLT-001", "非法自定义布局名：" + nprob, path="$.name")
    if (source is None) == (definition is None):
        _err("NF-WLT-001", "save 需要且只能给出 --from PRESET 或 --layout FILE 之一", path="$.panels")
    created_at = _norm_at(at)
    by_val = DEFAULT_BY if by is None else by
    bprob = _by_problem(by_val)
    if bprob:
        _err("NF-WLT-001", "--by 非法：" + bprob, path="$.by")
    rootp = Path(root)
    cur, _persisted, cissues = _load_current(rootp)
    if cissues or cur is None:
        _err("NF-WLT-003", "current 状态损坏（corrupt），拒绝保存（零写）：" + cissues[0]["code"] + " " + cissues[0]["reason"] if cissues else "current 损坏")
    if source is not None:
        if not isinstance(source, str) or _name_problem(source):
            _err("NF-WLT-001", "--from 必须是合法布局名（writing|review|assembly 或已保存自定义名），实际 " + repr(source), path="$.panels")
        if source in BUILTIN_NAMES:
            panels = copy.deepcopy(BUILTIN_LAYOUTS[source]["panels"])
        else:
            sp = _layout_path(rootp, source)
            if sp.is_symlink() or not sp.is_file():
                _err("NF-WLT-002", "--from 引用的自定义布局不存在：" + source, path=CUSTOM_DIR + "/" + source + ".json")
            sitem, sdoc = _inspect_custom(rootp, source, sp)
            if not sitem["valid"] or sdoc is None:
                report = verify(rootp, source)
                _err("NF-WLT-003", "--from 引用的自定义布局 " + source + " 已损坏（corrupt），拒绝复制（零写）", result=report)
            panels = copy.deepcopy(sdoc["panels"])
    else:
        if not isinstance(definition, dict):
            _err("NF-WLT-001", "--layout 必须是 JSON 对象（布局定义，至少含 panels）", path="$.panels")
        allowed = {"schema", "id", "name", "builtin", "version", "created_at", "by", "panels", "layout_digest"}
        extra = sorted(set(definition) - allowed)
        if extra:
            _err("NF-WLT-001", "--layout 含未知键：" + ",".join(extra) + "（只接受布局记录/定义对象）", path="$." + extra[0])
        if "schema" in definition and definition["schema"] != RECORD_SCHEMA:
            _err("NF-WLT-001", "--layout.schema 必须为 " + RECORD_SCHEMA, path="$.schema")
        if "version" in definition and (definition["version"] != 1 or isinstance(definition["version"], bool)):
            _err("NF-WLT-001", "--layout.version 必须为 1", path="$.version")
        if "panels" not in definition:
            _err("NF-WLT-001", "--layout 缺少 panels", path="$.panels")
        panels = copy.deepcopy(definition["panels"])
        if not isinstance(panels, list):
            _err("NF-WLT-001", "--layout.panels 必须是数组", path="$.panels")
    try:
        record = _make_record(name, panels, created_at, builtin=False, by=by_val)
        raw = canonical_bytes(record)
    except (CanonicalError, TypeError, ValueError) as exc:
        _err("NF-WLT-001", "布局定义必须可 canonical（仅字符串键/整数/布尔，禁浮点/不支持类型）：" + str(exc)[:160], path="$.panels")
    issues, _doc = verify_layout_doc(raw, expected_name=name, builtin_expected=False)
    if issues:
        first = issues[0]
        _err("NF-WLT-001", "布局定义不符合 nf-workspace-layout/1：[" + first["code"] + "] " + first["path"] + " " + first["reason"] + ("（共 %d 项）" % len(issues)), path=first["path"])
    p = _layout_path(rootp, name)
    if p.exists() or p.is_symlink():
        if p.is_symlink() or not p.is_file():
            _err("NF-WLT-005", "同名目标不是普通文件，拒绝覆盖（零写）：" + str(p), path=LAYOUTS_DIR + "/" + CUSTOM_DIR + "/" + name + ".json")
        try:
            old_bytes = p.read_bytes()
        except OSError as exc:
            _err("NF-WLT-002", "读取已有布局失败（零写）：" + str(exc)[:160], path=LAYOUTS_DIR + "/" + CUSTOM_DIR + "/" + name + ".json")
        old_issues, old_doc = verify_layout_doc(old_bytes, expected_name=name, builtin_expected=False)
        if not old_issues and old_doc is not None and old_doc["panels"] == record["panels"] and old_doc["by"] == by_val:
            res = _operation("already", name=name, active=cur["active"], previous_active=cur["active"], layout=old_doc, state=cur)
            res["written"] = False
            res["already"] = True
            res.pop("result_digest", None)
            res["result_digest"] = digest(res)
            _assert_output("operation", res)
            return res
        state_txt = "已存在且内容不同" if not old_issues else "已存在但已损坏（" + old_issues[0]["code"] + "）"
        _err("NF-WLT-005", "自定义布局名 " + repr(name) + " " + state_txt + "；不覆盖不归档（零写）。请换一个新 NAME 保存", path=LAYOUTS_DIR + "/" + CUSTOM_DIR + "/" + name + ".json")
    write_bytes_atomic(p, raw)
    return _operation("saved", name=name, active=cur["active"], previous_active=cur["active"], layout=record, state=cur)


def switch_layout(root: Path | str, name: str, *, at: str | None = None) -> dict:
    if _name_problem(name):
        _err("NF-WLT-001", "非法布局名：" + str(_name_problem(name)), path="$.name")
    at_val = _norm_at(at)
    rootp = Path(root)
    cur, persisted, cissues = _load_current(rootp)
    if cissues or cur is None:
        report = verify(rootp)
        first = cissues[0] if cissues else _issue("corrupt", "$", "current 不可用")
        _err("NF-WLT-003", "current 状态损坏（corrupt），拒绝切换（零写）：" + first["code"] + " @ " + first["path"] + " " + first["reason"], result=report)
    if name in BUILTIN_NAMES:
        target = BUILTIN_LAYOUTS[name]
    else:
        p = _layout_path(rootp, name)
        if p.is_symlink() or not p.is_file():
            _err("NF-WLT-002", "要切换到的布局不存在：" + name + "（" + LAYOUTS_DIR + "/" + CUSTOM_DIR + "/" + name + ".json）", path=LAYOUTS_DIR + "/" + CUSTOM_DIR + "/" + name + ".json")
        item, target = _inspect_custom(rootp, name, p)
        if not item["valid"] or target is None:
            report = verify(rootp, name)
            first = item["issues"][0] if item["issues"] else _issue("corrupt", "$", "布局不可解析")
            _err("NF-WLT-003", "布局 " + name + " 已损坏（corrupt），拒绝切换（零写）：" + first["code"] + " @ " + first["path"] + " " + first["reason"], result=report)
    prev = cur["active"]
    if prev == name:
        if persisted:
            return _operation("already", name=name, active=name, previous_active=prev, layout=target, state=cur)
        _write_current(rootp, cur)
        return _operation("switched", name=name, active=name, previous_active=prev, layout=target, state=cur)
    hist = _append_history(cur["history"], "switch", name, at_val)
    new_state = _make_active(name, hist)
    issues, _d = verify_active_doc(canonical_bytes(new_state))
    if issues:
        _err("NF-WLT-001", "实现缺陷：新 current 不符合 schema：" + issues[0]["code"] + " " + issues[0]["reason"])
    _write_current(rootp, new_state)
    return _operation("switched", name=name, active=name, previous_active=prev, layout=target, state=new_state)


def reset_default(root: Path | str, *, at: str | None = None) -> dict:
    at_val = _norm_at(at)
    rootp = Path(root)
    cur, persisted, cissues = _load_current(rootp)
    if cissues or cur is None:
        report = verify(rootp)
        first = cissues[0] if cissues else _issue("corrupt", "$", "current 不可用")
        _err("NF-WLT-003", "current 状态损坏（corrupt），拒绝 reset-default（零写）：" + first["code"] + " @ " + first["path"] + " " + first["reason"], result=report)
    target = BUILTIN_LAYOUTS[DEFAULT_LAYOUT]
    prev = cur["active"]
    if persisted and prev == DEFAULT_LAYOUT:
        return _operation("already", name=DEFAULT_LAYOUT, active=DEFAULT_LAYOUT, previous_active=prev, layout=target, state=cur)
    if not persisted:
        _write_current(rootp, cur)
        return _operation("reset", name=DEFAULT_LAYOUT, active=DEFAULT_LAYOUT, previous_active=prev, layout=target, state=cur)
    hist = _append_history(cur["history"], "reset", DEFAULT_LAYOUT, at_val)
    new_state = _make_active(DEFAULT_LAYOUT, hist)
    issues, _d = verify_active_doc(canonical_bytes(new_state))
    if issues:
        _err("NF-WLT-001", "实现缺陷：reset 后 current 不符合 schema：" + issues[0]["code"] + " " + issues[0]["reason"])
    _write_current(rootp, new_state)
    return _operation("reset", name=DEFAULT_LAYOUT, active=DEFAULT_LAYOUT, previous_active=prev, layout=target, state=new_state)


def list_layouts(root: Path | str) -> dict:
    rootp = Path(root)
    layouts: list[dict] = []
    for name in BUILTIN_NAMES:
        doc = BUILTIN_LAYOUTS[name]
        issues, _d = verify_layout_doc(canonical_bytes(doc), expected_name=name, builtin_expected=True)
        layouts.append({
            "name": name, "kind": "builtin", "builtin": True, "state": "valid" if not issues else "corrupt",
            "valid": not issues, "issues": issues, "id": doc["id"], "layout_digest": doc["layout_digest"],
            "panel_count": len(doc["panels"]), "panel_ids": [p["id"] for p in doc["panels"]], "path": None,
        })
    ldir = _layouts_dir(rootp)
    if ldir.exists() or ldir.is_symlink():
        if ldir.is_symlink() or not ldir.is_dir():
            _err("NF-WLT-002", "布局目录不是普通目录：" + str(ldir), path=LAYOUTS_DIR + "/" + CUSTOM_DIR)
        for p in sorted(ldir.iterdir(), key=lambda x: x.name):
            if not p.name.endswith(".json"):
                continue
            nm = p.name[:-5]
            item, doc = _inspect_custom(rootp, nm, p)
            row: dict = {
                "name": nm, "kind": "custom", "builtin": False, "state": item["state"], "valid": item["valid"],
                "issues": item["issues"], "id": item["id"], "layout_digest": item["layout_digest"],
                "panel_count": len(doc["panels"]) if doc is not None and item["valid"] else None,
                "panel_ids": [x["id"] for x in doc["panels"]] if doc is not None and item["valid"] else None,
                "path": item["path"],
            }
            layouts.append(row)
    cur, persisted, cissues = _load_current(rootp)
    if cissues or cur is None:
        active: str | None = None
        active_state = "corrupt"
    else:
        active = cur["active"]
        active_state = "valid" if persisted else "default"
    valid = sum(1 for x in layouts if x["state"] == "valid")
    corrupt = [x["name"] for x in layouts if x["state"] == "corrupt"]
    res = {
        "schema": LIST_SCHEMA, "root": str(rootp), "active": active, "active_state": active_state,
        "layouts": layouts, "count": len(layouts),
        "counts": {"layouts": len(layouts), "builtin": len(BUILTIN_NAMES), "custom": len(layouts) - len(BUILTIN_NAMES), "valid": valid, "corrupt": len(corrupt)},
        "corrupt": corrupt,
    }
    res["list_digest"] = digest(res)
    _assert_output("list", res)
    return res


def _show_result(name: str, kind: str, doc: dict) -> dict:
    res = {
        "schema": SHOW_SCHEMA, "name": name, "kind": kind, "layout": copy.deepcopy(doc),
        "layout_digest": doc["layout_digest"], "panel_count": len(doc["panels"]),
        "panel_ids": [p["id"] for p in doc["panels"]],
    }
    res["show_digest"] = digest(res)
    _assert_output("show", res)
    return res


def show_layout(root: Path | str, name: str, *, expect_digest: str | None = None) -> dict:
    if _name_problem(name):
        _err("NF-WLT-001", "非法布局名：" + str(_name_problem(name)), path="$.name")
    if expect_digest is not None and not (isinstance(expect_digest, str) and HEX64_RE.fullmatch(expect_digest)):
        _err("NF-WLT-001", "--expect-digest 必须是 64 位小写 hex", path="$.expect_digest")
    rootp = Path(root)
    if name in BUILTIN_NAMES:
        doc = BUILTIN_LAYOUTS[name]
        if expect_digest is not None and doc["layout_digest"] != expect_digest:
            _err("NF-WLT-004", "内置布局 " + name + " 已 stale：--expect-digest 与当前 layout_digest 不符（零写）", result=verify(rootp, name, expect_digest=expect_digest))
        return _show_result(name, "builtin", doc)
    p = _layout_path(rootp, name)
    if p.is_symlink() or not p.is_file():
        _err("NF-WLT-002", "布局不存在：" + name + "（" + LAYOUTS_DIR + "/" + CUSTOM_DIR + "/" + name + ".json）", path=LAYOUTS_DIR + "/" + CUSTOM_DIR + "/" + name + ".json")
    item, doc = _inspect_custom(rootp, name, p)
    if not item["valid"] or doc is None:
        report = verify(rootp, name)
        first = item["issues"][0] if item["issues"] else _issue("corrupt", "$", "布局不可解析")
        _err("NF-WLT-003", "布局 " + name + " 已损坏（corrupt）：" + first["code"] + " @ " + first["path"] + " " + first["reason"], result=report)
    if expect_digest is not None and doc["layout_digest"] != expect_digest:
        report = verify(rootp, name, expect_digest=expect_digest)
        _err("NF-WLT-004", "布局 " + name + " 已 stale：--expect-digest 与当前 layout_digest 不符（零写）", result=report)
    return _show_result(name, "custom", doc)


def current_layout(root: Path | str) -> dict:
    rootp = Path(root)
    cur, persisted, cissues = _load_current(rootp)
    if cissues or cur is None:
        report = verify(rootp)
        first = cissues[0] if cissues else _issue("corrupt", "$", "current 不可用")
        _err("NF-WLT-003", "current 状态损坏（corrupt）：" + first["code"] + " @ " + first["path"] + " " + first["reason"], result=report)
    active = cur["active"]
    doc, rissues = _get_layout_or_report(rootp, active)
    if doc is None or rissues:
        report = verify(rootp)
        first = rissues[0] if rissues else _issue("active_layout_invalid", "$.active", "active 指向的布局不可用")
        _err("NF-WLT-003", "current.active=" + active + " 指向的布局缺失或损坏（corrupt）：" + first["code"] + " " + first["reason"], result=report)
    res = {
        "schema": CURRENT_SCHEMA, "active": active, "source": "builtin" if active in BUILTIN_NAMES else "custom",
        "persisted": persisted, "layout": copy.deepcopy(doc), "layout_digest": doc["layout_digest"],
        "history": copy.deepcopy(cur["history"]), "state_digest": cur["state_digest"],
    }
    res["current_digest"] = digest(res)
    _assert_output("current", res)
    return res


def resolve_layout(root: Path | str, name: str | None = None, viewport: str | tuple[int, int] = DEFAULT_VIEWPORT) -> dict:
    if isinstance(viewport, str):
        vw, vh = parse_viewport(viewport)
    elif isinstance(viewport, tuple) and len(viewport) == 2:
        vw, vh = viewport
    else:
        _err("NF-WLT-001", "viewport 必须是 WxH 字符串或 (w,h)", path="$.viewport")
    rootp = Path(root)
    if name is None:
        cur, _persisted, cissues = _load_current(rootp)
        if cissues or cur is None:
            report = verify(rootp)
            first = cissues[0] if cissues else _issue("corrupt", "$", "current 不可用")
            _err("NF-WLT-003", "current 状态损坏（corrupt），无法解析当前布局：" + first["code"] + " " + first["reason"], result=report)
        name = cur["active"]
    else:
        if _name_problem(name):
            _err("NF-WLT-001", "非法布局名：" + str(_name_problem(name)), path="$.name")
    if name in BUILTIN_NAMES:
        doc = BUILTIN_LAYOUTS[name]
    else:
        p = _layout_path(rootp, name)
        if p.is_symlink() or not p.is_file():
            _err("NF-WLT-002", "布局不存在：" + name + "（" + LAYOUTS_DIR + "/" + CUSTOM_DIR + "/" + name + ".json）", path=LAYOUTS_DIR + "/" + CUSTOM_DIR + "/" + name + ".json")
        item, doc = _inspect_custom(rootp, name, p)
        if not item["valid"] or doc is None:
            report = verify(rootp, name)
            first = item["issues"][0] if item["issues"] else _issue("corrupt", "$", "布局不可解析")
            _err("NF-WLT-003", "布局 " + name + " 已损坏（corrupt），拒绝解析：" + first["code"] + " @ " + first["path"] + " " + first["reason"], result=report)
    return _resolved_doc(doc, vw, vh)


def _blank_item(name: str, kind: str, path: str | None, present: bool) -> dict:
    return {
        "name": name, "kind": kind, "path": path, "present": present, "state": "corrupt",
        "valid": False, "stale": False, "issues": [], "id": None, "layout_digest": None,
    }


def _apply_item(item: dict, issues: list[dict], doc: dict | None) -> None:
    if issues:
        item["issues"] = issues
        return
    if doc is not None:
        item.update({"state": "valid", "valid": True, "issues": [], "id": doc.get("id"), "layout_digest": doc.get("layout_digest")})
        return
    item.update({"state": "valid", "valid": True, "issues": []})


def _verify_resolved(rootp: Path, resolved: Any, label: str | None) -> list[dict]:
    items: list[dict] = []
    item = _blank_item("@resolved", "resolved", label, True)
    if not isinstance(resolved, dict):
        item["issues"] = [_issue("schema_invalid", "$", "resolved 必须是 JSON 对象")]
        items.append(item)
        return items
    errs = _schema_errors("resolved", resolved)
    if errs:
        item["issues"] = [_issue("schema_invalid", path, msg) for path, msg in errs]
        items.append(item)
        return items
    issues: list[dict] = []
    if isinstance(resolved.get("layout_digest"), str):
        item["layout_digest"] = resolved["layout_digest"]
    try:
        want_digest = digest({k: v for k, v in resolved.items() if k != "resolved_digest"})
    except (CanonicalError, TypeError, ValueError) as exc:
        want_digest = ""
        issues.append(_issue("schema_invalid", "$", "resolved 不可 canonical：" + str(exc)[:160]))
    if resolved["resolved_digest"] != want_digest:
        issues.append(_issue("resolved_digest_mismatch", "$.resolved_digest", "resolved_digest 与 resolved（去 resolved_digest）复算不符"))
    name = resolved["name"]
    layout, lissues = _get_layout_or_report(rootp, name)
    if layout is None:
        for li in lissues:
            issues.append(_issue(li["code"] if li["code"] in ("name_invalid", "layout_missing") else "layout_invalid", "$.name", "resolved 引用的布局 " + name + " 不可用：" + li["code"] + " " + li["reason"]))
    else:
        vw = resolved["viewport"]["width"]
        vh = resolved["viewport"]["height"]
        probs = _resolved_problems(resolved, layout)
        issues.extend(probs)
        expected = _resolved_doc(layout, vw, vh)
        for f in ("layout_digest", "rects", "overflow", "panel_count", "visible_count"):
            if resolved.get(f) != expected[f]:
                issues.append(_issue("geometry_mismatch", "$." + f, "resolved." + f + " 与按布局/viewport 复算的结果不一致"))
                break
    if issues:
        item["issues"] = issues
    else:
        item.update({"state": "valid", "valid": True, "issues": []})
    items.append(item)
    return items


def verify(root: Path | str, name: str | None = None, *, expect_digest: str | None = None,
           resolved: Any = None, resolved_label: str | None = None) -> dict:
    rootp = Path(root)
    if expect_digest is not None:
        if not (isinstance(expect_digest, str) and HEX64_RE.fullmatch(expect_digest)):
            _err("NF-WLT-001", "--expect-digest 必须是 64 位小写 hex", path="$.expect_digest")
        if name is None:
            _err("NF-WLT-001", "--expect-digest 只能与指定 NAME 同用", path="$.expect_digest")
    if resolved is not None and name is not None:
        _err("NF-WLT-001", "verify 的 NAME 与 --resolved 不能同时给出", path="$.name")
    items: list[dict] = []
    target: str | None = None
    if name is not None:
        scope = "one"
        target = name
        if _name_problem(name):
            _err("NF-WLT-001", "非法布局名：" + str(_name_problem(name)), path="$.name")
        if name in BUILTIN_NAMES:
            doc = BUILTIN_LAYOUTS[name]
            it = _blank_item(name, "builtin", None, True)
            issues, _d = verify_layout_doc(canonical_bytes(doc), expected_name=name, builtin_expected=True)
            _apply_item(it, issues, doc)
            items.append(it)
        else:
            p = _layout_path(rootp, name)
            if p.is_symlink() or not p.is_file():
                _err("NF-WLT-002", "布局不存在：" + name + "（" + LAYOUTS_DIR + "/" + CUSTOM_DIR + "/" + name + ".json）", path=LAYOUTS_DIR + "/" + CUSTOM_DIR + "/" + name + ".json")
            it, _doc = _inspect_custom(rootp, name, p)
            items.append(it)
        if expect_digest is not None and items and items[0]["state"] == "valid" and items[0]["layout_digest"] != expect_digest:
            it = items[0]
            it["state"] = "stale"
            it["valid"] = False
            it["stale"] = True
            it["issues"] = [_issue("expected_digest_mismatch", "$.layout_digest", "expected " + expect_digest + " != current " + str(it["layout_digest"]))]
    elif resolved is not None:
        scope = "resolved"
        items = _verify_resolved(rootp, resolved, resolved_label)
        if isinstance(resolved, dict) and isinstance(resolved.get("name"), str):
            target = resolved["name"]
    else:
        scope = "all"
        for nm in BUILTIN_NAMES:
            doc = BUILTIN_LAYOUTS[nm]
            it = _blank_item(nm, "builtin", None, True)
            issues, _d = verify_layout_doc(canonical_bytes(doc), expected_name=nm, builtin_expected=True)
            _apply_item(it, issues, doc)
            items.append(it)
        ldir = _layouts_dir(rootp)
        if ldir.exists() or ldir.is_symlink():
            if ldir.is_symlink() or not ldir.is_dir():
                _err("NF-WLT-002", "布局目录不是普通目录：" + str(ldir), path=LAYOUTS_DIR + "/" + CUSTOM_DIR)
            for p in sorted(ldir.iterdir(), key=lambda x: x.name):
                if not p.name.endswith(".json"):
                    continue
                nm = p.name[:-5]
                it, _doc = _inspect_custom(rootp, nm, p)
                items.append(it)
        cur, persisted, cissues = _load_current(rootp)
        ait = _blank_item("@current", "active", (LAYOUTS_DIR + "/" + CURRENT_FILE) if persisted else None, persisted)
        if cissues or cur is None:
            ait["issues"] = cissues or [_issue("corrupt", "$", "current 不可用")]
        else:
            ait.update({"state": "valid", "valid": True, "issues": []})
            an = cur["active"]
            if an not in BUILTIN_NAMES:
                ap = _layout_path(rootp, an)
                if ap.is_symlink() or not ap.is_file():
                    ait.update({"state": "corrupt", "valid": False, "issues": [_issue("active_layout_missing", "$.active", "active 指向的自定义布局不存在：" + an)]})
                else:
                    aitem, _adoc = _inspect_custom(rootp, an, ap)
                    if not aitem["valid"]:
                        first = aitem["issues"][0] if aitem["issues"] else _issue("layout_invalid", "$.active", "布局无效")
                        ait.update({"state": "corrupt", "valid": False, "issues": [_issue("active_layout_invalid", "$.active", "active 指向的自定义布局 " + an + " 无效：" + first["code"] + " " + first["reason"])]})
        items.append(ait)
    states = [it["state"] for it in items]
    state = "corrupt" if "corrupt" in states else ("stale" if "stale" in states else "valid")
    count_layouts = sum(1 for it in items if it["kind"] in ("builtin", "custom"))
    counts = {"items": len(items), "layouts": count_layouts, "valid": states.count("valid"), "corrupt": states.count("corrupt"), "stale": states.count("stale")}
    res = {
        "schema": VERIFY_SCHEMA, "scope": scope, "target": target, "state": state,
        "valid": state == "valid", "stale": state == "stale", "counts": counts, "items": items,
        "issues": [iss for it in items for iss in it["issues"]], "checks": list(CHECK_KEYS),
    }
    res["verify_digest"] = digest(res)
    _assert_output("verify", res)
    return res


# --------------------------------------------------------------------------- human render
def render_operation(res: dict) -> str:
    return "\n".join([
        "workspace-layout " + str(res.get("action")) + "：" + str(res.get("name")) + "（written=" + str(res.get("written")) + "）",
        "  active=" + str(res.get("active")) + " previous=" + str(res.get("previous_active")) + " history=" + str(res.get("history_count")),
        "  layout_digest=" + str(res.get("layout_digest")) + " state_digest=" + str(res.get("state_digest")),
    ])


def render_list(res: dict) -> str:
    lines = ["workspace-layout 列表：active=" + str(res.get("active")) + "（" + str(res.get("active_state")) + "）"]
    for it in res.get("layouts", []):
        lines.append("  " + str(it.get("name")) + " [" + str(it.get("kind")) + "] " + str(it.get("state")) + " panels=" + str(it.get("panel_count")) + (" issues=" + str(len(it.get("issues", []))) if it.get("issues") else ""))
    return "\n".join(lines)


def render_show(res: dict) -> str:
    lay = res.get("layout", {})
    lines = ["workspace-layout " + str(res.get("name")) + " [" + str(res.get("kind")) + "]"]
    lines.append("  layout_digest=" + str(res.get("layout_digest")))
    for p in lay.get("panels", []):
        lines.append("  " + str(p.get("region")) + "/" + str(p.get("id")) + " order=" + str(p.get("order")) + " visible=" + str(p.get("visible")) + " flex=" + str(p.get("flex")))
    return "\n".join(lines)


def render_current(res: dict) -> str:
    return "\n".join([
        "workspace-layout current：active=" + str(res.get("active")) + "（" + str(res.get("source")) + "，persisted=" + str(res.get("persisted")) + "）",
        "  layout_digest=" + str(res.get("layout_digest")) + " state_digest=" + str(res.get("state_digest")),
        "  history=" + " -> ".join(str(e.get("name")) for e in res.get("history", [])),
    ])


def render_resolve(res: dict) -> str:
    vp = res.get("viewport", {})
    lines = ["workspace-layout resolve " + str(res.get("name")) + " @ " + str(vp.get("width")) + "x" + str(vp.get("height"))]
    for r in res.get("rects", []):
        lines.append("  " + str(r.get("id")) + " (" + str(r.get("x")) + "," + str(r.get("y")) + ") " + str(r.get("w")) + "x" + str(r.get("h")))
    for o in res.get("overflow", []):
        lines.append("  overflow " + str(o.get("id")) + "：" + str(o.get("reason")))
    return "\n".join(lines)


def render_verify(res: dict) -> str:
    lines = ["workspace-layout verify：" + str(res.get("state")) + "（scope=" + str(res.get("scope")) + "）"]
    for it in res.get("items", []):
        lines.append("  " + str(it.get("name")) + " [" + str(it.get("kind")) + "] " + str(it.get("state")) + (" issues=" + str(len(it.get("issues", []))) if it.get("issues") else ""))
    return "\n".join(lines)
