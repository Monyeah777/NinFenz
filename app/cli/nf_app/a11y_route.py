"""V7-76 无障碍导航路由（nf-accessibility-route/1）。

纯 Python 标准库 + canonical/errors。为一张真实生产单（V7-53 order 夹具快照）定义
键盘/读屏用户全流程导航路由：
- landmarks(role banner/navigation/main/complementary/contentinfo + name)、skip_links(到 main 等关键区域)、
  nodes(role/label/description/shortcut/action/required)、focus_order、shortcuts 清单、steps 键盘状态机；
- init 写 <root>/a11y-route/state.json（pin route_digest/route 原始字节 sha256/order_digest/order 原始字节 sha256）；
- start 开始会话（focus=focus_order[0]，step=steps[0]）；press/run 只接受键盘键
  Tab/Shift+Tab/Enter/Escape/Alt+A..Z|0..9，按定义状态机推进 current/step，完整序列到 completed_order=true；
  每步 announcement 含读屏角色名+名称+说明+状态；invalid key / 错误激活 / 未 start 零进展零写；history 可追；
- view --theme default|high-contrast --zoom 100|200|400：节点/actions/shortcuts/landmarks/skip_links 全保留，
  clipped=false、wrap=true；WCAG 相对亮度对比公式算 palette 每对 fg/bg 的 ratio（两位小数字符串），
  default 全对达 AA(4.50)，high-contrast 全对达 AAA(7.00)；state_text/non_color_cues 不只靠颜色；
- verify 复算 route/order/state 与 pin；tamper→NF-AR-003 invalid，order/route 漂移或 --expect-digest 过期→NF-AR-004 stale。
未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）；不做真实浏览器/OS 读屏器集成。"""

from __future__ import annotations

import copy
import os
import re
import sys
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError

ROUTE_SCHEMA = "nf-accessibility-route/1"
STATE_SCHEMA = "nf-accessibility-route-state/1"
VIEW_SCHEMA = "nf-accessibility-route-view/1"
INIT_SCHEMA = "nf-accessibility-route-init/1"
START_SCHEMA = "nf-accessibility-route-start/1"
PRESS_SCHEMA = "nf-accessibility-route-press/1"
RUN_SCHEMA = "nf-accessibility-route-run/1"
STATUS_SCHEMA = "nf-accessibility-route-status/1"
SHOW_SCHEMA = "nf-accessibility-route-show/1"
LANDMARKS_SCHEMA = "nf-accessibility-route-landmarks/1"
SHORTCUTS_SCHEMA = "nf-accessibility-route-shortcuts/1"
VERIFY_SCHEMA = "nf-accessibility-route-verify/1"

STATE_REL = "a11y-route/state.json"
MAX_BYTES = 4 * 1024 * 1024
MAX_HISTORY = 1000
BOM = bytes([0xEF, 0xBB, 0xBF])
CR = bytes([13])
NL = chr(10)
HEX64 = re.compile(r"^[0-9a-f]{64}$")
ID_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
ROUTE_ID_RE = re.compile(r"^a11y_[a-z0-9][a-z0-9_.-]{0,63}$")
ORDER_ID_RE = re.compile(r"^po_[A-Za-z0-9_.-]{1,80}$")
SESSION_RE = re.compile(r"^ars_[0-9a-f]{16}$")
ACTION_RE = re.compile(r"^[a-z][a-z0-9_.:-]{0,63}$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")

LANDMARK_ROLES = ("banner", "navigation", "main", "complementary", "contentinfo")
ROLE_ZH = {
    "button": "按钮",
    "link": "链接",
    "textbox": "文本框",
    "searchbox": "搜索框",
    "combobox": "组合框",
    "checkbox": "复选框",
    "radio": "单选按钮",
    "spinbutton": "微调框",
    "switch": "开关",
    "slider": "滑块",
    "tab": "标签页",
    "menuitem": "菜单项",
}
ALLOWED_ROLES = tuple(ROLE_ZH)
ALLOWED_THEMES = ("default", "high-contrast")
ALLOWED_ZOOMS = (100, 200, 400)
FIXED_KEYS = ("Tab", "Shift+Tab", "Enter", "Escape")

ROUTE_KEYS = {"schema", "id", "title", "description", "order_id", "order_digest", "landmarks", "skip_links",
              "nodes", "focus_order", "shortcuts", "steps", "themes", "non_color_cues", "route_digest"}
LANDMARK_KEYS = {"id", "role", "name"}
SKIP_KEYS = {"id", "target", "label"}
NODE_REQUIRED = {"id", "role", "label"}
NODE_ALLOWED = {"id", "role", "label", "description", "shortcut", "action", "required", "aria_hidden"}
SHORTCUT_KEYS = {"key", "node_id", "description"}
STEP_KEYS = {"id", "node_id", "key", "announce", "next"}
THEME_KEYS = {"name", "fg", "bg", "accent_fg", "accent_bg", "focus", "muted_fg", "muted_bg"}
CUE_KEYS = {"focus", "required", "complete", "shortcut"}
STATE_KEYS = {"schema", "session", "route_id", "route_digest", "route_sha256", "order_id", "order_digest",
              "order_sha256", "started", "step", "step_index", "steps_total", "current", "focus_index",
              "complete", "completed_order", "history", "created_at", "updated_at", "state_digest"}
HIST_KEYS = {"seq", "key", "action", "from_current", "to_current", "from_step", "to_step", "from_step_index",
             "to_step_index", "advanced", "at", "announcement"}
SNAP_KEYS = {"current", "step", "step_index", "complete", "completed_order"}
PAIR_DEFS = (("body", "fg", "bg"), ("accent", "accent_fg", "accent_bg"), ("focus", "focus", "bg"),
             ("muted", "muted_fg", "muted_bg"))
CHECK_NAMES = ("route_schema", "order_schema", "landmarks", "skip_links", "nodes", "aria_hidden", "focus_order",
               "shortcuts", "steps", "announcements", "contrast", "non_color_cues", "state", "history", "pins")
THRESHOLD_AA = Decimal("4.50")
THRESHOLD_AAA = Decimal("7.00")
VIEWPORT_WIDTH = 360
VIEWPORT_HEIGHT = 640
INVALID_KEY_HINT = ("仅接受键盘键：Tab、Shift+Tab、Enter、Escape、Alt+A..Z 或 Alt+0..9；"
                    "不接受鼠标、指针或点击输入。")
READY_ANNOUNCEMENT = "无障碍导航路由尚未开始：请先运行 nf a11y-route start 开始键盘导航。"


# ---------------------------------------------------------------- 基础
def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64.match(value))


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _text_ok(value: Any, max_len: int = 500) -> bool:
    return isinstance(value, str) and 0 < len(value) <= max_len and chr(13) not in value and chr(0) not in value


def _valid_at(value: Any) -> bool:
    if not isinstance(value, str) or not value or len(value) > 40 or value != value.strip():
        return False
    if chr(13) in value or chr(0) in value:
        return False
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return dt.tzinfo is not None


def _usage(message: str) -> AppError:
    return AppError("NF-AR-001", message=message)


def _not_found(message: str) -> AppError:
    return AppError("NF-AR-002", message=message)


def _invalid(message: str, result: Any = None) -> AppError:
    return AppError("NF-AR-003", message=message, result=result)


def _stale(message: str, result: Any = None) -> AppError:
    return AppError("NF-AR-004", message=message, result=result)


def _denied(message: str, result: Any = None) -> AppError:
    return AppError("NF-AR-005", message=message, result=result)


def _issue(code: str, message: str, path: str | None = None, kind: str = "integrity") -> dict:
    item: dict[str, Any] = {"code": code, "kind": kind, "message": message}
    if path is not None:
        item["path"] = path
    return item


def default_route_path() -> Path:
    return Path(__file__).resolve().parents[2] / "fixtures" / "a11y_route" / "route.json"


def default_order_path() -> Path:
    return Path(__file__).resolve().parents[2] / "fixtures" / "a11y_route" / "order.json"


def resolve_route_path(override: str | Path | None = None) -> Path:
    if override:
        return Path(override).expanduser().resolve()
    return default_route_path()


def resolve_order_path(override: str | Path | None = None) -> Path:
    if override:
        return Path(override).expanduser().resolve()
    return default_order_path()


def state_path(root: Path | str) -> Path:
    return Path(root) / "a11y-route" / "state.json"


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
        raise _usage("写入 a11y-route state 失败（零写）：" + str(exc)) from exc


def _finalize(record: dict, digest_key: str) -> dict:
    body = {k: v for k, v in record.items() if k != digest_key}
    record[digest_key] = digest(body)
    return record


# ---------------------------------------------------------------- 键盘键与对比度
def canonical_key(raw: Any) -> str | None:
    """仅键盘键：Tab/Shift+Tab/Enter/Escape/Alt+单字母数字；其它一律 None（不接受鼠标/点击）。"""
    if not isinstance(raw, str):
        return None
    if raw in FIXED_KEYS:
        return raw
    if raw.startswith("Alt+") and len(raw) == 5:
        ch = raw[4]
        if ch.isascii() and ch.isalnum():
            return "Alt+" + ch.upper()
    return None


def _shortcut_key_ok(key: Any) -> bool:
    return isinstance(key, str) and key == canonical_key(key) and key.startswith("Alt+")


def _hex_to_channels(hex_color: str) -> tuple[int, int, int]:
    return int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16)


def _srgb_to_linear(channel: int) -> float:
    c = channel / 255.0
    if c <= 0.03928:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    r, g, b = _hex_to_channels(hex_color)
    return 0.2126 * _srgb_to_linear(r) + 0.7152 * _srgb_to_linear(g) + 0.0722 * _srgb_to_linear(b)


def contrast_ratio(fg: str, bg: str) -> Decimal:
    l1 = relative_luminance(fg)
    l2 = relative_luminance(bg)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    raw = (hi + 0.05) / (lo + 0.05)
    return Decimal(repr(raw)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def build_palette(route: dict, theme: str) -> dict:
    tokens = route["themes"][theme]
    pairs = []
    for pair_id, fg_token, bg_token in PAIR_DEFS:
        fg = tokens[fg_token]
        bg = tokens[bg_token]
        ratio = contrast_ratio(fg, bg)
        passes_aa = ratio >= THRESHOLD_AA
        passes_aaa = ratio >= THRESHOLD_AAA
        level = "AAA" if passes_aaa else ("AA" if passes_aa else "fail")
        pairs.append({
            "id": pair_id, "fg_token": fg_token, "bg_token": bg_token, "fg": fg, "bg": bg,
            "ratio": str(ratio), "threshold_aa": str(THRESHOLD_AA), "threshold_aaa": str(THRESHOLD_AAA),
            "passes_aa": passes_aa, "passes_aaa": passes_aaa, "level": level,
        })
    return {
        "theme": theme,
        "tokens": {k: tokens[k] for k in ("fg", "bg", "accent_fg", "accent_bg", "focus", "muted_fg", "muted_bg")},
        "pairs": pairs,
        "all_pass_aa": all(p["passes_aa"] for p in pairs),
        "all_pass_aaa": all(p["passes_aaa"] for p in pairs),
    }


# ---------------------------------------------------------------- route 校验
def _validate_landmarks(route: dict, issues: list[dict]) -> dict[str, dict]:
    lms = route.get("landmarks")
    ids: dict[str, dict] = {}
    roles: dict[str, dict] = {}
    if not isinstance(lms, list) or not (1 <= len(lms) <= 16):
        issues.append(_issue("landmarks_shape_invalid", "landmarks 必须是 1..16 项数组", "/landmarks"))
        return ids
    for i, lm in enumerate(lms):
        p = "/landmarks/" + str(i)
        if not isinstance(lm, dict) or set(lm) != LANDMARK_KEYS:
            issues.append(_issue("landmark_shape_invalid", "landmark 字段必须为 id,role,name", p))
            continue
        lid = lm.get("id")
        role = lm.get("role")
        name = lm.get("name")
        if not isinstance(lid, str) or not ID_RE.match(lid):
            issues.append(_issue("landmark_id_invalid", "landmark id 非法", p + "/id"))
        elif lid in ids:
            issues.append(_issue("landmark_duplicate_id", "landmark id 重复: " + lid, p + "/id"))
        else:
            ids[lid] = lm
        if role not in LANDMARK_ROLES:
            issues.append(_issue("landmark_role_invalid", "landmark role 必须是 " + "|".join(LANDMARK_ROLES), p + "/role"))
        elif role in roles:
            issues.append(_issue("landmark_duplicate_role", "landmark role 重复（每类 landmark 仅一个）: " + str(role), p + "/role"))
        else:
            roles[role] = lm
        if not _text_ok(name, 120):
            issues.append(_issue("landmark_name_invalid", "landmark 必须有 1..120 字符可读 name", p + "/name"))
    if "main" not in roles:
        issues.append(_issue("landmark_main_missing", "landmarks 必须恰有一个 main landmark", "/landmarks"))
    if "navigation" not in roles:
        issues.append(_issue("landmark_nav_missing", "landmarks 必须至少有一个 navigation landmark", "/landmarks"))
    return ids


def _validate_skip_links(route: dict, landmark_ids: dict[str, dict], issues: list[dict]) -> None:
    links = route.get("skip_links")
    if not isinstance(links, list) or not (1 <= len(links) <= 16):
        issues.append(_issue("skip_links_shape_invalid", "skip_links 必须是 1..16 项数组", "/skip_links"))
        return
    seen: set[str] = set()
    targets_main = False
    for i, sl in enumerate(links):
        p = "/skip_links/" + str(i)
        if not isinstance(sl, dict) or set(sl) != SKIP_KEYS:
            issues.append(_issue("skip_link_shape_invalid", "skip_link 字段必须为 id,target,label", p))
            continue
        sid = sl.get("id")
        target = sl.get("target")
        if not isinstance(sid, str) or not ID_RE.match(sid):
            issues.append(_issue("skip_link_id_invalid", "skip_link id 非法", p + "/id"))
        elif sid in seen:
            issues.append(_issue("skip_link_duplicate_id", "skip_link id 重复: " + sid, p + "/id"))
        else:
            seen.add(sid)
        if not _text_ok(sl.get("label"), 120):
            issues.append(_issue("skip_link_label_invalid", "skip_link 必须有 1..120 字符可读 label", p + "/label"))
        if not isinstance(target, str) or target not in landmark_ids:
            issues.append(_issue("skip_target_missing", "skip_link target 不存在: " + str(target), p + "/target"))
        elif landmark_ids[target].get("role") == "main":
            targets_main = True
    if not targets_main:
        issues.append(_issue("skip_main_missing", "skip_links 必须至少有一条跳转到 main landmark", "/skip_links"))


def _validate_nodes(route: dict, issues: list[dict]) -> dict[str, dict]:
    nodes = route.get("nodes")
    out: dict[str, dict] = {}
    if not isinstance(nodes, list) or not (1 <= len(nodes) <= 64):
        issues.append(_issue("nodes_shape_invalid", "nodes 必须是 1..64 项数组", "/nodes"))
        return out
    for i, nd in enumerate(nodes):
        p = "/nodes/" + str(i)
        if not isinstance(nd, dict) or not NODE_REQUIRED.issubset(set(nd)) or not set(nd).issubset(NODE_ALLOWED):
            issues.append(_issue("node_shape_invalid", "node 字段必须含 id,role,label 且仅为已声明可选字段", p))
            continue
        nid = nd.get("id")
        if not isinstance(nid, str) or not ID_RE.match(nid):
            issues.append(_issue("node_id_invalid", "node id 非法", p + "/id"))
        elif nid in out:
            issues.append(_issue("node_duplicate_id", "node id 重复: " + nid, p + "/id"))
        else:
            out[nid] = nd
        role = nd.get("role")
        if role not in ROLE_ZH:
            issues.append(_issue("node_role_invalid", "node role 必须是 " + "|".join(ALLOWED_ROLES), p + "/role"))
        if not _text_ok(nd.get("label"), 160):
            issues.append(_issue("node_label_invalid", "node 必须有 1..160 字符可读 label（aria-name）", p + "/label"))
        if "description" in nd and not _text_ok(nd.get("description"), 1000):
            issues.append(_issue("node_description_invalid", "node description 若给出必须为 1..1000 字符可读说明", p + "/description"))
        if "shortcut" in nd and not _shortcut_key_ok(nd.get("shortcut")):
            issues.append(_issue("node_shortcut_invalid", "node shortcut 必须规范为 Alt+大写字母或数字", p + "/shortcut"))
        if "action" in nd and not (isinstance(nd.get("action"), str) and ACTION_RE.match(nd.get("action"))):
            issues.append(_issue("node_action_invalid", "node action 非法", p + "/action"))
        if "required" in nd and not isinstance(nd.get("required"), bool):
            issues.append(_issue("node_required_invalid", "node required 必须是 boolean", p + "/required"))
        if "aria_hidden" in nd:
            if not isinstance(nd.get("aria_hidden"), bool):
                issues.append(_issue("node_aria_hidden_invalid", "node aria_hidden 必须是 boolean", p + "/aria_hidden"))
            elif nd.get("aria_hidden") is True:
                if nd.get("required") is True:
                    issues.append(_issue("required_node_aria_hidden", "required 节点不可 aria-hidden: " + str(nid), p + "/aria_hidden"))
                else:
                    issues.append(_issue("interactive_node_aria_hidden", "可交互节点不可 aria-hidden: " + str(nid), p + "/aria_hidden"))
    return out


def _validate_focus_order(route: dict, node_ids: dict[str, dict], issues: list[dict]) -> None:
    fo = route.get("focus_order")
    if not isinstance(fo, list) or not fo:
        issues.append(_issue("focus_order_shape_invalid", "focus_order 必须是非空数组", "/focus_order"))
        return
    seen: set[str] = set()
    for i, nid in enumerate(fo):
        p = "/focus_order/" + str(i)
        if not isinstance(nid, str) or nid not in node_ids:
            issues.append(_issue("focus_order_unknown", "focus_order 引用了未声明节点: " + str(nid), p))
            continue
        if nid in seen:
            issues.append(_issue("focus_order_duplicate", "focus_order 节点重复: " + nid, p))
            continue
        seen.add(nid)
    for nid in node_ids:
        if nid not in seen:
            issues.append(_issue("focus_order_missing", "交互节点未出现在 focus_order: " + nid, "/focus_order"))


def _validate_shortcuts(route: dict, node_ids: dict[str, dict], issues: list[dict]) -> None:
    scs = route.get("shortcuts")
    if not isinstance(scs, list) or len(scs) > 64:
        issues.append(_issue("shortcuts_shape_invalid", "shortcuts 必须是 <=64 项数组", "/shortcuts"))
        return
    keys: set[str] = set()
    nodes_seen: set[str] = set()
    listed: dict[str, str] = {}
    for i, sc in enumerate(scs):
        p = "/shortcuts/" + str(i)
        if not isinstance(sc, dict) or set(sc) != SHORTCUT_KEYS:
            issues.append(_issue("shortcut_shape_invalid", "shortcut 字段必须为 key,node_id,description", p))
            continue
        key = sc.get("key")
        nid = sc.get("node_id")
        if not _shortcut_key_ok(key):
            issues.append(_issue("shortcut_key_invalid", "shortcut.key 必须为 Alt+大写字母或数字", p + "/key"))
        elif key in keys:
            issues.append(_issue("shortcut_key_duplicate", "shortcut key 重复: " + str(key), p + "/key"))
        else:
            keys.add(key)
        if not _text_ok(sc.get("description"), 500):
            issues.append(_issue("shortcut_description_invalid", "shortcut 必须有 1..500 字符可读 description", p + "/description"))
        if not isinstance(nid, str) or nid not in node_ids:
            issues.append(_issue("shortcut_node_missing", "shortcut 指向未声明节点: " + str(nid), p + "/node_id"))
            continue
        if nid in nodes_seen:
            issues.append(_issue("shortcut_node_duplicate", "同一节点只能有一条 shortcut 清单项: " + nid, p + "/node_id"))
            continue
        nodes_seen.add(nid)
        listed[nid] = key if isinstance(key, str) else ""
        if node_ids[nid].get("shortcut") != key:
            issues.append(_issue("shortcut_node_mismatch", "shortcut 清单与节点 shortcut 不一致: " + nid, p + "/key"))
    for nid, nd in node_ids.items():
        if "shortcut" in nd and nid not in listed:
            issues.append(_issue("shortcut_unlisted", "节点 shortcut 未列入 shortcuts 清单: " + nid, "/shortcuts"))
    for nid in listed:
        if "shortcut" not in node_ids.get(nid, {}):
            issues.append(_issue("shortcut_node_mismatch", "清单项对应节点未声明 shortcut: " + nid, "/shortcuts"))


def compose_step_announce(route: dict, index: int) -> str:
    node_map = {n["id"]: n for n in route["nodes"] if isinstance(n, dict) and isinstance(n.get("id"), str)}
    step = route["steps"][index]
    node = node_map[step["node_id"]]
    desc = _desc(node)
    return (ROLE_ZH[node["role"]] + "「" + node["label"] + "」：" + desc + "。第 " + str(index + 1)
            + " 步，共 " + str(len(route["steps"])) + " 步；状态：进行中（尚未完成）。")


def _validate_steps(route: dict, node_ids: dict[str, dict], issues: list[dict]) -> None:
    steps = route.get("steps")
    if not isinstance(steps, list) or not (1 <= len(steps) <= 64):
        issues.append(_issue("steps_shape_invalid", "steps 必须是 1..64 项数组", "/steps"))
        return
    seen: set[str] = set()
    shaped = True
    for i, st in enumerate(steps):
        p = "/steps/" + str(i)
        if not isinstance(st, dict) or set(st) != STEP_KEYS:
            issues.append(_issue("step_shape_invalid", "step 字段必须为 id,node_id,key,announce,next", p))
            shaped = False
            continue
        sid = st.get("id")
        if not isinstance(sid, str) or not ID_RE.match(sid):
            issues.append(_issue("step_id_invalid", "step id 非法", p + "/id"))
        elif sid in seen:
            issues.append(_issue("step_duplicate_id", "step id 重复: " + sid, p + "/id"))
        else:
            seen.add(sid)
        nid = st.get("node_id")
        node = node_ids.get(nid) if isinstance(nid, str) else None
        if node is None:
            issues.append(_issue("step_node_missing", "step 指向未声明节点: " + str(nid), p + "/node_id"))
        key = st.get("key")
        valid_key = isinstance(key, str) and canonical_key(key) == key and (key == "Enter" or key.startswith("Alt+"))
        if not valid_key:
            issues.append(_issue("step_key_invalid", "step.key 必须是 Enter 或 Alt+大写字母/数字快捷键", p + "/key"))
        elif node is not None and key.startswith("Alt+") and node.get("shortcut") != key:
            issues.append(_issue("step_key_shortcut_mismatch", "Alt 步骤键必须等于该节点 shortcut: " + str(nid), p + "/key"))
        if not _text_ok(st.get("announce"), 2000):
            issues.append(_issue("step_announce_invalid", "step.announce 必须是非空播报文本", p + "/announce"))
        nxt = st.get("next")
        expected_next = steps[i + 1].get("id") if i + 1 < len(steps) and isinstance(steps[i + 1], dict) else None
        if i + 1 < len(steps):
            if nxt != expected_next:
                issues.append(_issue("step_next_invalid", "step.next 必须严格指向下一步 id", p + "/next"))
        elif nxt is not None:
            issues.append(_issue("step_next_invalid", "最后一步 step.next 必须为 null", p + "/next"))
    if not shaped:
        return
    for i in range(len(steps)):
        try:
            expected = compose_step_announce(route, i)
        except Exception:
            continue
        if steps[i].get("announce") != expected:
            issues.append(_issue("step_announce_mismatch", "step.announce 必须等于按节点 role/label/description/状态生成的读屏播报", "/steps/" + str(i) + "/announce"))


def _validate_themes(route: dict, issues: list[dict]) -> None:
    themes = route.get("themes")
    if not isinstance(themes, dict) or set(themes) != set(ALLOWED_THEMES):
        issues.append(_issue("themes_shape_invalid", "themes 必须恰有 default 与 high-contrast", "/themes"))
        return
    shaped = True
    for name in ALLOWED_THEMES:
        th = themes.get(name)
        if not isinstance(th, dict) or set(th) != THEME_KEYS:
            issues.append(_issue("theme_shape_invalid", "theme 字段必须为 " + ",".join(sorted(THEME_KEYS)), "/themes/" + name))
            shaped = False
            continue
        if not _text_ok(th.get("name"), 80):
            issues.append(_issue("theme_tokens_invalid", "theme.name 必须是非空可读名称", "/themes/" + name + "/name"))
        for tok in ("fg", "bg", "accent_fg", "accent_bg", "focus", "muted_fg", "muted_bg"):
            if not (isinstance(th.get(tok), str) and HEX_COLOR_RE.match(th[tok])):
                issues.append(_issue("theme_hex_invalid", "theme 颜色 token 必须是 #rrggbb 小写 hex: " + tok, "/themes/" + name + "/" + tok))
                shaped = False
    if not shaped:
        return
    for name in ALLOWED_THEMES:
        tokens = themes[name]
        threshold = THRESHOLD_AA if name == "default" else THRESHOLD_AAA
        code = "contrast_below_aa" if name == "default" else "contrast_below_aaa"
        for pair_id, fg_token, bg_token in PAIR_DEFS:
            ratio = contrast_ratio(tokens[fg_token], tokens[bg_token])
            if ratio < threshold:
                issues.append(_issue(code, name + " 对 " + pair_id + " 对比度 " + str(ratio) + " 低于 " + str(threshold),
                                     "/themes/" + name))


def _validate_non_color_cues(route: dict, issues: list[dict]) -> None:
    cues = route.get("non_color_cues")
    if not isinstance(cues, dict) or set(cues) != CUE_KEYS:
        issues.append(_issue("non_color_cues_invalid", "non_color_cues 必须含 focus/required/complete/shortcut 文本线索", "/non_color_cues"))
        return
    for key in ("focus", "required", "complete", "shortcut"):
        if not _text_ok(cues.get(key), 120):
            issues.append(_issue("non_color_cues_invalid", "non_color_cues." + key + " 必须是非空文本线索", "/non_color_cues/" + key))


def validate_route(payload: Any) -> list[dict]:
    issues: list[dict] = []
    if not isinstance(payload, dict) or set(payload) != ROUTE_KEYS:
        issues.append(_issue("route_shape_invalid", "route 顶层字段必须为 " + ",".join(sorted(ROUTE_KEYS)), "/"))
        return issues
    if payload.get("schema") != ROUTE_SCHEMA:
        issues.append(_issue("route_schema_invalid", "route schema 必须是 " + ROUTE_SCHEMA, "/schema"))
    rid = payload.get("id")
    if not isinstance(rid, str) or not ROUTE_ID_RE.match(rid):
        issues.append(_issue("route_id_invalid", "route id 必须形如 a11y_*", "/id"))
    if not _text_ok(payload.get("title"), 200):
        issues.append(_issue("route_text_invalid", "route title 必须是 1..200 字符单行文本", "/title"))
    if not _text_ok(payload.get("description"), 1000):
        issues.append(_issue("route_text_invalid", "route description 必须是 1..1000 字符单行文本", "/description"))
    oid = payload.get("order_id")
    if not isinstance(oid, str) or not ORDER_ID_RE.match(oid):
        issues.append(_issue("route_order_id_invalid", "route order_id 必须形如 po_*", "/order_id"))
    if not _is_hex64(payload.get("order_digest")):
        issues.append(_issue("route_order_digest_invalid", "route order_digest 必须为 64 位小写 hex", "/order_digest"))
    landmark_ids = _validate_landmarks(payload, issues)
    _validate_skip_links(payload, landmark_ids, issues)
    node_ids = _validate_nodes(payload, issues)
    _validate_focus_order(payload, node_ids, issues)
    _validate_shortcuts(payload, node_ids, issues)
    _validate_steps(payload, node_ids, issues)
    _validate_themes(payload, issues)
    _validate_non_color_cues(payload, issues)
    rd = payload.get("route_digest")
    if not _is_hex64(rd):
        issues.append(_issue("route_digest_invalid", "route_digest 必须为 64 位小写 hex", "/route_digest"))
    else:
        body = {k: v for k, v in payload.items() if k != "route_digest"}
        try:
            if digest(body) != rd:
                issues.append(_issue("route_digest_mismatch", "route_digest 与 route 内容复算不符（被篡改）", "/route_digest"))
        except Exception:
            issues.append(_issue("route_digest_mismatch", "route 不可 canonical 化", "/route_digest"))
    return issues


def validate_order(payload: Any) -> list[dict]:
    issues: list[dict] = []
    if not isinstance(payload, dict):
        issues.append(_issue("order_shape_invalid", "order 必须是 JSON 对象", "/"))
        return issues
    if payload.get("schema") != "nf-production-order/1":
        issues.append(_issue("order_schema_invalid", "order schema 必须是 nf-production-order/1", "/schema"))
    oid = payload.get("id")
    if not isinstance(oid, str) or not ORDER_ID_RE.match(oid):
        issues.append(_issue("order_id_invalid", "order id 必须形如 po_*", "/id"))
    return issues


def _inspect_json_file(path: Path, prefix: str, what: str) -> tuple[Any, bytes, list[dict]]:
    try:
        if not path.exists() or not path.is_file():
            return None, b"", [_issue(prefix + "_missing", what + " 不存在或不是普通文件: " + str(path), "/")]
        raw = path.read_bytes()
    except OSError as exc:
        return None, b"", [_issue(prefix + "_unreadable", what + " 不可读: " + str(exc), "/")]
    if len(raw) > MAX_BYTES:
        return None, raw, [_issue(prefix + "_too_large", what + " 超过 4MiB", "/")]
    if raw.startswith(BOM) or CR in raw:
        return None, raw, [_issue(prefix + "_encoding_invalid", what + " 必须 UTF-8 无 BOM 且 LF 换行", "/")]
    try:
        payload = loads_strict(raw)
    except Exception as exc:
        return None, raw, [_issue(prefix + "_parse_error", what + " 不是严格 JSON: " + str(exc), "/")]
    return payload, raw, []


def inspect_route(override: str | Path | None = None) -> tuple[dict | None, bytes, list[dict]]:
    p = resolve_route_path(override)
    payload, raw, issues = _inspect_json_file(p, "route", "无障碍导航路由 route")
    if issues:
        return None, raw, issues
    if not isinstance(payload, dict):
        return None, raw, [_issue("route_shape_invalid", "route 必须是 JSON 对象", "/")]
    return payload, raw, validate_route(payload)


def inspect_order(override: str | Path | None = None) -> tuple[dict | None, bytes, list[dict]]:
    p = resolve_order_path(override)
    payload, raw, issues = _inspect_json_file(p, "order", "生产单 order")
    if issues:
        return None, raw, issues
    if not isinstance(payload, dict):
        return None, raw, [_issue("order_shape_invalid", "order 必须是 JSON 对象", "/")]
    return payload, raw, validate_order(payload)


def load_route(override: str | Path | None = None) -> tuple[dict, bytes]:
    payload, raw, issues = inspect_route(override)
    if issues or payload is None:
        first = issues[0] if issues else {"code": "route_invalid", "message": "route 无效"}
        raise _invalid("无障碍导航路由 route 无效（" + str(first.get("code")) + "：" + str(first.get("message")) + "）零写")
    return payload, raw


# ---------------------------------------------------------------- state 校验
def validate_state(state: Any, route: dict | None = None) -> list[dict]:
    issues: list[dict] = []
    if not isinstance(state, dict):
        return [_issue("state_shape_invalid", "state 必须是 JSON 对象", "/")]
    if set(state) != STATE_KEYS:
        issues.append(_issue("state_shape_invalid", "state 顶层字段必须为 " + ",".join(sorted(STATE_KEYS)), "/"))
        return issues
    if state.get("schema") != STATE_SCHEMA:
        issues.append(_issue("state_schema_invalid", "state schema 必须是 " + STATE_SCHEMA, "/schema"))
    if not (isinstance(state.get("session"), str) and SESSION_RE.match(state["session"])):
        issues.append(_issue("state_session_invalid", "session 必须为 ars_+16 位小写 hex", "/session"))
    if not isinstance(state.get("route_id"), str) or not ROUTE_ID_RE.match(state["route_id"]):
        issues.append(_issue("state_route_id_invalid", "state route_id 非法", "/route_id"))
    if not isinstance(state.get("order_id"), str) or not ORDER_ID_RE.match(state["order_id"]):
        issues.append(_issue("state_order_id_invalid", "state order_id 非法", "/order_id"))
    for key in ("route_digest", "route_sha256", "order_digest", "order_sha256"):
        if not _is_hex64(state.get(key)):
            issues.append(_issue("state_pin_invalid", key + " 必须为 64 位小写 hex", "/" + key))
    started = state.get("started")
    if not isinstance(started, bool):
        issues.append(_issue("state_started_invalid", "started 必须是 boolean", "/started"))
    step = state.get("step")
    if step is not None and not isinstance(step, str):
        issues.append(_issue("state_step_invalid", "step 必须为 step id 或 null", "/step"))
    si = state.get("step_index")
    if not _is_int(si):
        issues.append(_issue("state_step_index_invalid", "step_index 必须是整数", "/step_index"))
    stotal = state.get("steps_total")
    if not _is_int(stotal):
        issues.append(_issue("state_steps_total_invalid", "steps_total 必须是整数", "/steps_total"))
    current = state.get("current")
    if current is not None and not isinstance(current, str):
        issues.append(_issue("state_current_invalid", "current 必须为 node id 或 null", "/current"))
    fi = state.get("focus_index")
    if not _is_int(fi):
        issues.append(_issue("state_focus_index_invalid", "focus_index 必须是整数", "/focus_index"))
    complete = state.get("complete")
    if not isinstance(complete, bool):
        issues.append(_issue("state_complete_invalid", "complete 必须是 boolean", "/complete"))
    corder = state.get("completed_order")
    if not isinstance(corder, bool):
        issues.append(_issue("state_completed_order_invalid", "completed_order 必须是 boolean", "/completed_order"))
    if isinstance(complete, bool) and isinstance(corder, bool) and complete != corder:
        issues.append(_issue("state_complete_inconsistent", "complete 与 completed_order 必须一致", "/completed_order"))
    history = state.get("history")
    if not isinstance(history, list) or len(history) > MAX_HISTORY:
        issues.append(_issue("state_history_invalid", "history 必须是 <=1000 项数组", "/history"))
    if not _valid_at(state.get("created_at")):
        issues.append(_issue("state_time_invalid", "created_at 必须是带时区 ISO8601", "/created_at"))
    if not _valid_at(state.get("updated_at")):
        issues.append(_issue("state_time_invalid", "updated_at 必须是带时区 ISO8601", "/updated_at"))
    sd = state.get("state_digest")
    if not _is_hex64(sd):
        issues.append(_issue("state_digest_invalid", "state_digest 必须为 64 位小写 hex", "/state_digest"))
    else:
        body = {k: v for k, v in state.items() if k != "state_digest"}
        try:
            if digest(body) != sd:
                issues.append(_issue("state_digest_mismatch", "state_digest 与 state 内容复算不符（被篡改）", "/state_digest"))
        except Exception:
            issues.append(_issue("state_digest_mismatch", "state 不可 canonical 化", "/state_digest"))
    if route is None:
        return issues
    nodes = route.get("nodes") if isinstance(route.get("nodes"), list) else []
    node_ids = {n["id"] for n in nodes if isinstance(n, dict) and isinstance(n.get("id"), str)}
    steps = route.get("steps") if isinstance(route.get("steps"), list) else []
    step_list = [s for s in steps if isinstance(s, dict) and isinstance(s.get("id"), str) and isinstance(s.get("node_id"), str)]
    order = route.get("focus_order") if isinstance(route.get("focus_order"), list) else []
    order = [x for x in order if isinstance(x, str)]
    if state.get("route_id") != route.get("id"):
        issues.append(_issue("state_route_mismatch", "state.route_id 与 route.id 不符", "/route_id"))
    if isinstance(stotal, int) and not isinstance(stotal, bool) and stotal != len(step_list):
        issues.append(_issue("state_steps_total_mismatch", "steps_total 必须等于 route.steps 数量", "/steps_total"))
    if isinstance(started, bool) and not step_list:
        return issues
    if started is False:
        if (step is not None or si != 0 or current is not None or fi != -1 or complete is not False
                or corder is not False or (isinstance(history, list) and history)):
            issues.append(_issue("state_not_started_inconsistent", "未 start 的 state 必须 current/steps 为空且无 history", "/started"))
        return issues
    if started is not True:
        return issues
    if not order or not step_list:
        return issues
    ok_focus = True
    if _is_int(fi) and 0 <= fi < len(order):
        if current != order[fi]:
            issues.append(_issue("state_current_invalid", "current 必须等于 focus_order[focus_index]", "/current"))
            ok_focus = False
    else:
        issues.append(_issue("state_focus_index_invalid", "focus_index 越界", "/focus_index"))
        ok_focus = False
    last_node = step_list[-1]["node_id"]
    if complete is True:
        if step is not None or si != len(step_list):
            issues.append(_issue("state_step_invalid", "完成态必须 step=null 且 step_index=steps 数", "/step"))
        if current != last_node:
            issues.append(_issue("state_current_invalid", "完成态 current 必须是最后一步节点", "/current"))
        if ok_focus and (last_node not in order or fi != order.index(last_node)):
            issues.append(_issue("state_focus_index_invalid", "完成态 focus_index 必须指向最后一步节点", "/focus_index"))
    elif complete is False:
        if not _is_int(si) or si < 0 or si >= len(step_list):
            issues.append(_issue("state_step_index_invalid", "进行态 step_index 必须 0..steps-1", "/step_index"))
        elif step != step_list[si]["id"]:
            issues.append(_issue("state_step_invalid", "进行态 step 必须等于 steps[step_index].id", "/step"))
    if not isinstance(history, list):
        return issues
    prev_cur = order[0]
    prev_step: str | None = step_list[0]["id"]
    prev_si = 0
    chain_ok = True
    for i, e in enumerate(history):
        hp = "/history/" + str(i)
        if not isinstance(e, dict) or set(e) != HIST_KEYS:
            issues.append(_issue("state_history_invalid", "history 项字段必须为 " + ",".join(sorted(HIST_KEYS)), hp))
            chain_ok = False
            break
        bad = False
        if e.get("seq") != i + 1 or isinstance(e.get("seq"), bool):
            bad = True
        key = e.get("key")
        if not (isinstance(key, str) and canonical_key(key) == key):
            bad = True
        if e.get("action") not in ("focus", "step"):
            bad = True
        if not isinstance(e.get("advanced"), bool):
            bad = True
        if not _valid_at(e.get("at")):
            bad = True
        if not _text_ok(e.get("announcement"), 4000):
            bad = True
        if e.get("from_current") != prev_cur or e.get("from_step") != prev_step or e.get("from_step_index") != prev_si:
            bad = True
        if not bad:
            if e.get("action") == "step":
                if e.get("advanced") is not True:
                    bad = True
                to_si = e.get("to_step_index")
                if not _is_int(to_si) or to_si != prev_si + 1 or to_si > len(step_list):
                    bad = True
                elif to_si < len(step_list):
                    if e.get("to_step") != step_list[to_si]["id"] or e.get("to_current") != step_list[to_si]["node_id"]:
                        bad = True
                else:
                    if e.get("to_step") is not None or e.get("to_current") != last_node:
                        bad = True
            else:
                if e.get("advanced") is not False:
                    bad = True
                if e.get("to_step_index") != prev_si or e.get("to_step") != prev_step:
                    bad = True
                if e.get("to_current") not in node_ids or e.get("to_current") not in order:
                    bad = True
        if bad:
            issues.append(_issue("state_history_invalid", "history 第 " + str(i + 1) + " 项不合法或与前后状态链不符", hp))
            chain_ok = False
            break
        prev_cur = e["to_current"]
        prev_step = e["to_step"]
        prev_si = e["to_step_index"]
    if chain_ok:
        if not history:
            if (current, step, si) != (order[0], step_list[0]["id"], 0):
                issues.append(_issue("state_history_missing", "已 start 但无 history 时状态必须停在初始焦点/首步", "/history"))
        elif (prev_cur, prev_step, prev_si) != (current, step, si):
            issues.append(_issue("state_history_tail_mismatch", "history 最后一项的 to 状态必须等于当前 state", "/history"))
    del node_ids
    return issues


def _inspect_state_bytes(raw: bytes, route: dict | None = None) -> tuple[dict | None, list[dict]]:
    if len(raw) > MAX_BYTES:
        return None, [_issue("state_too_large", "state 超过 4MiB", "/")]
    if raw.startswith(BOM) or CR in raw:
        return None, [_issue("state_encoding_invalid", "state 必须 UTF-8 无 BOM 且 LF 换行", "/")]
    try:
        payload = loads_strict(raw)
    except Exception as exc:
        return None, [_issue("state_parse_error", "state 不是严格 JSON: " + str(exc), "/")]
    if not isinstance(payload, dict):
        return None, [_issue("state_shape_invalid", "state 必须是 JSON 对象", "/")]
    return payload, validate_state(payload, route)


def _stale_issues(state: dict, route: dict, raw_route: bytes, order: dict, raw_order: bytes) -> list[dict]:
    issues: list[dict] = []
    if state.get("route_digest") != route.get("route_digest"):
        issues.append(_issue("route_drift", "route 定义源已漂移：当前 route_digest 与 state pin 不符", "/route_digest", "stale"))
    if state.get("route_sha256") != sha256_hex(raw_route):
        issues.append(_issue("route_source_drift", "route 源字节已漂移：当前 sha256 与 state pin 不符", "/route_sha256", "stale"))
    if state.get("order_digest") != digest(order):
        issues.append(_issue("order_pin_drift", "order 内容已漂移：当前 order_digest 与 state pin 不符", "/order_digest", "stale"))
    if state.get("order_sha256") != sha256_hex(raw_order):
        issues.append(_issue("order_source_drift", "order 源字节已漂移：当前 sha256 与 state pin 不符", "/order_sha256", "stale"))
    if state.get("order_id") != order.get("id"):
        issues.append(_issue("order_pin_drift", "order id 与 state pin 不符", "/order_id", "stale"))
    return issues


def _order_ref_stale(route: dict, order: dict) -> list[dict]:
    issues: list[dict] = []
    if order.get("id") != route.get("order_id"):
        issues.append(_issue("order_id_drift", "order.id 与 route.order_id 不符（订单漂移）", "/order_id", "stale"))
    try:
        if digest(order) != route.get("order_digest"):
            issues.append(_issue("order_digest_drift", "order 内容与 route.order_digest 不符（订单漂移）", "/order_digest", "stale"))
    except Exception:
        issues.append(_issue("order_digest_drift", "order 不可 canonical 化", "/order_digest", "stale"))
    return issues


def _read_state_or_raise(root: Path | str, route: dict) -> tuple[dict, bytes]:
    p = state_path(root)
    try:
        if not p.exists():
            raise _not_found("a11y-route 尚未初始化（缺少 " + str(p) + "）；先 nf a11y-route init")
        if not p.is_file():
            raise _invalid("a11y-route state 路径不是普通文件（被篡改）")
        raw = p.read_bytes()
    except AppError:
        raise
    except OSError as exc:
        raise _invalid("a11y-route state 不可读: " + str(exc)) from exc
    state, issues = _inspect_state_bytes(raw, route)
    if issues or state is None:
        first = issues[0] if issues else {"code": "state_invalid", "message": "state 无效"}
        raise _invalid("a11y-route state 完整性失败（" + str(first.get("code")) + "：" + str(first.get("message")) + "）零写，不修复")
    return state, raw


def _load_ctx(root: Path | str, route_file: str | None, order_file: str | None) -> tuple[dict, bytes, dict, bytes, dict, bytes]:
    route, raw_route, r_issues = inspect_route(route_file)
    if r_issues or route is None:
        first = r_issues[0] if r_issues else {"code": "route_invalid", "message": "route 无效"}
        raise _invalid("无障碍导航路由 route 无效（" + str(first.get("code")) + "：" + str(first.get("message")) + "）零写")
    order, raw_order, o_issues = inspect_order(order_file)
    if o_issues or order is None:
        first = o_issues[0] if o_issues else {"code": "order_invalid", "message": "order 无效"}
        raise _invalid("生产单 order 无效（" + str(first.get("code")) + "：" + str(first.get("message")) + "）零写")
    ref = _order_ref_stale(route, order)
    if ref:
        raise _stale("无障碍导航路由已 stale（" + str(ref[0]["code"]) + "：" + str(ref[0]["message"]) + "）零写", result=None)
    state, raw_state = _read_state_or_raise(root, route)
    stale = _stale_issues(state, route, raw_route, order, raw_order)
    if stale:
        raise _stale("无障碍导航路由已 stale（" + str(stale[0]["code"]) + "：" + str(stale[0]["message"]) + "）零写；"
                     "先 nf a11y-route verify 查看，再按需重新 init")
    return route, raw_route, order, raw_order, state, raw_state


def _check_expect(expect: str | None, actual: str, label: str, result: Any = None) -> None:
    if expect is None:
        return
    if not _is_hex64(expect):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    if expect != actual:
        raise _stale("--expect-digest 与当前 " + label + " 不符（已变化/过期，零写）", result=result)


# ---------------------------------------------------------------- 读屏播报
def _node_map(route: dict) -> dict[str, dict]:
    return {n["id"]: n for n in route["nodes"] if isinstance(n, dict) and isinstance(n.get("id"), str)}


def _desc(node: dict) -> str:
    text = node.get("description") or "（无说明）"
    if text.endswith("。"):
        return text[:-1]
    return text


def _complete_announce(route: dict, node: dict) -> str:
    return ("已完成本单（completed_order=true）：" + ROLE_ZH[node["role"]] + "「" + node["label"] + "」：" + _desc(node)
            + "。共 " + str(len(route["steps"])) + " 步全部完成；状态：已完成。")


def _focus_announce(route: dict, state: dict) -> str:
    node = _node_map(route)[state["current"]]
    step = route["steps"][state["step_index"]]
    step_node = _node_map(route)[step["node_id"]]
    return ("焦点：" + ROLE_ZH[node["role"]] + "「" + node["label"] + "」：" + _desc(node)
            + "。焦点位于第 " + str(state["focus_index"] + 1) + " 个，共 " + str(len(route["focus_order"]))
            + " 个可交互节点；当前第 " + str(state["step_index"] + 1) + " 步，共 " + str(len(route["steps"]))
            + " 步（进行中，尚未完成），下一步需在「" + step_node["label"] + "」上按 " + step["key"] + "。")


def _announce_for(route: dict, state: dict) -> str:
    if not state.get("started"):
        return READY_ANNOUNCEMENT
    nodes = _node_map(route)
    if state["complete"]:
        return _complete_announce(route, nodes[state["current"]])
    if state["current"] == route["steps"][state["step_index"]]["node_id"]:
        return compose_step_announce(route, state["step_index"])
    return _focus_announce(route, state)


def _hint_for(route: dict, state: dict) -> str:
    if not state.get("started"):
        return "先运行 nf a11y-route start 开始键盘导航。"
    if state["complete"]:
        return "本单已完成（completed_order=true），无需更多按键。"
    step = route["steps"][state["step_index"]]
    node = _node_map(route)[step["node_id"]]
    if state["current"] == step["node_id"]:
        return "按 " + step["key"] + " 完成第 " + str(state["step_index"] + 1) + " 步（" + step["id"] + "）。"
    return ("当前焦点不在本步节点「" + node["label"] + "」；可用 Tab / Shift+Tab / 快捷键 " + str(node.get("shortcut"))
            + " 移动焦点后再按 " + step["key"] + "。")


def _snapshot(state: dict) -> dict:
    return {
        "current": state["current"], "step": state["step"], "step_index": state["step_index"],
        "complete": state["complete"], "completed_order": state["completed_order"],
    }


# ---------------------------------------------------------------- 状态机
def _apply_key(route: dict, state: dict, key: str, at: str) -> tuple[dict, dict]:
    order = route["focus_order"]
    steps = route["steps"]
    shortcuts = {s["key"]: s["node_id"] for s in route["shortcuts"]}
    if state["complete"]:
        return copy.deepcopy(state), {
            "action": "already_complete", "advanced": False, "changed": False, "reason": "already_complete",
            "history_entry": None, "announcement": _complete_announce(route, _node_map(route)[state["current"]]),
            "hint": "本单已完成（completed_order=true），无需更多按键。",
        }
    cur = state["current"]
    step_index = state["step_index"]
    step = steps[step_index]
    step_node = step["node_id"]
    new = copy.deepcopy(state)
    activate = False
    target = cur
    fi = state["focus_index"]
    reason: str | None = None
    if key == "Tab":
        fi = (state["focus_index"] + 1) % len(order)
        target = order[fi]
    elif key == "Shift+Tab":
        fi = (state["focus_index"] - 1) % len(order)
        target = order[fi]
    elif key == "Escape":
        fi = 0
        target = order[0]
    elif key.startswith("Alt+"):
        if key in shortcuts:
            target = shortcuts[key]
            fi = order.index(target)
            if target == step_node and step["key"] == key:
                activate = True
        else:
            target = cur
            fi = state["focus_index"]
            reason = "shortcut_unknown"
    else:
        target = cur
        fi = state["focus_index"]
        if cur == step_node and step["key"] == "Enter":
            activate = True
        else:
            reason = "wrong_activation"
    advanced = False
    if activate:
        new["current"] = step_node
        new["focus_index"] = order.index(step_node)
        new["step_index"] = step_index + 1
        advanced = True
        if new["step_index"] >= len(steps):
            new["step"] = None
            new["complete"] = True
            new["completed_order"] = True
            action = "completed"
        else:
            nxt = steps[new["step_index"]]
            new["step"] = nxt["id"]
            new["current"] = nxt["node_id"]
            new["focus_index"] = order.index(nxt["node_id"])
            action = "step_advanced"
    elif target != cur:
        new["current"] = target
        new["focus_index"] = fi
        action = "focus_moved"
    else:
        action = "no_progress"
        reason = reason or "focus_unchanged"
    changed = (new["current"] != state["current"] or new["step"] != state["step"]
               or new["step_index"] != state["step_index"] or new["complete"] != state["complete"])
    announcement = _announce_for(route, new) if changed else _announce_for(route, state)
    hint = _hint_for(route, new)
    entry = None
    if changed:
        new["updated_at"] = at
        entry = {
            "seq": len(state["history"]) + 1,
            "key": key,
            "action": "step" if advanced else "focus",
            "from_current": state["current"],
            "to_current": new["current"],
            "from_step": state["step"],
            "to_step": new["step"],
            "from_step_index": state["step_index"],
            "to_step_index": new["step_index"],
            "advanced": advanced,
            "at": at,
            "announcement": announcement,
        }
        new["history"] = state["history"] + [entry]
        new.pop("state_digest", None)
        new["state_digest"] = digest(new)
    info = {
        "action": action, "advanced": advanced, "changed": changed, "reason": reason,
        "history_entry": entry, "announcement": announcement, "hint": hint,
    }
    return new, info


def _press_record(route: dict, state_before: dict, new_state: dict, key: str, info: dict,
                  *, accepted: bool, written: bool) -> dict:
    action = info["action"]
    entry = info.get("history_entry")
    rec = {
        "schema": PRESS_SCHEMA,
        "action": action,
        "key": key,
        "accepted": accepted,
        "advanced": bool(info.get("advanced")),
        "progress": action in ("step_advanced", "completed"),
        "changed": bool(info.get("changed")),
        "written": written,
        "reason": info.get("reason"),
        "session": new_state["session"],
        "route_id": new_state["route_id"],
        "route_digest": new_state["route_digest"],
        "order_id": new_state["order_id"],
        "step": new_state["step"],
        "step_index": new_state["step_index"],
        "steps_total": new_state["steps_total"],
        "current": new_state["current"],
        "focus_index": new_state["focus_index"],
        "complete": new_state["complete"],
        "completed_order": new_state["completed_order"],
        "announcement": info["announcement"],
        "hint": info["hint"],
        "history_count": len(new_state["history"]),
        "history_entry": copy.deepcopy(entry) if entry is not None else None,
        "state": copy.deepcopy(new_state),
        "state_digest": new_state["state_digest"],
        "message": _press_message(action, key, info),
    }
    return _finalize(rec, "press_digest")


def _press_message(action: str, key: str, info: dict) -> str:
    if action == "focus_moved":
        return "按键 " + key + " 只移动焦点，不推进步骤。"
    if action == "step_advanced":
        return "按键 " + key + " 推进步骤；焦点已移到下一步节点。"
    if action == "completed":
        return "按键 " + key + " 完成最后一步：completed_order=true。"
    if action == "already_complete":
        return "本单已完成，按键不再改变状态。"
    if action == "rejected":
        return "按键被拒绝（" + str(info.get("reason")) + "）：零进展、零写。"
    return "按键 " + key + " 未推进：" + str(info.get("reason")) + "；当前焦点与步骤保持不变。"


def _rejected_record(route: dict, state: dict, raw_key: str, reason: str) -> dict:
    info = {
        "action": "rejected", "advanced": False, "changed": False, "reason": reason,
        "history_entry": None, "announcement": _announce_for(route, state),
        "hint": INVALID_KEY_HINT if reason == "invalid_key" else _hint_for(route, state),
    }
    accepted = reason != "invalid_key"
    return _press_record(route, state, state, raw_key, info, accepted=accepted, written=False)


def _run_snapshot(state: dict | None) -> dict:
    if state is None:
        return {"current": None, "step": None, "step_index": 0, "complete": False, "completed_order": False}
    return _snapshot(state)


def _rejected_run(route: dict, state: dict, keys: list[str], reason: str, bad_key: str | None,
                  bad_index: int | None) -> dict:
    rec = {
        "schema": RUN_SCHEMA,
        "action": "rejected",
        "keys": list(keys),
        "count": len(keys),
        "accepted": 0,
        "advanced_count": 0,
        "focus_moves": 0,
        "completed_order": state["completed_order"],
        "completed_now": False,
        "partial": not state["complete"],
        "changed": False,
        "written": False,
        "reason": reason,
        "bad_key": bad_key,
        "bad_index": bad_index,
        "results": [],
        "initial": _run_snapshot(state),
        "final": _run_snapshot(state),
        "session": state["session"],
        "route_id": route["id"],
        "route_digest": route["route_digest"],
        "order_id": state["order_id"],
        "state": copy.deepcopy(state),
        "history_count": len(state["history"]),
        "state_digest": state["state_digest"],
        "announcement": _announce_for(route, state),
        "message": "run 被拒绝（" + reason + "）：全部键未应用、零写；请只用键盘键并在 start 后执行。",
    }
    return _finalize(rec, "run_digest")


# ---------------------------------------------------------------- 操作
def init(root: Path | str, at: str | None = None, route_file: str | None = None,
         order_file: str | None = None) -> dict:
    if at is not None and not _valid_at(at):
        raise _usage("--at 必须是带时区 ISO8601")
    route, raw_route, r_issues = inspect_route(route_file)
    if r_issues or route is None:
        first = r_issues[0] if r_issues else {"code": "route_invalid", "message": "route 无效"}
        raise _invalid("无障碍导航路由 route 无效（" + str(first.get("code")) + "：" + str(first.get("message")) + "）零写")
    order, raw_order, o_issues = inspect_order(order_file)
    if o_issues or order is None:
        first = o_issues[0] if o_issues else {"code": "order_invalid", "message": "order 无效"}
        raise _invalid("生产单 order 无效（" + str(first.get("code")) + "：" + str(first.get("message")) + "）零写")
    ref = _order_ref_stale(route, order)
    if ref:
        raise _stale("route 与 order 引用不符（" + str(ref[0]["code"]) + "：" + str(ref[0]["message"]) + "）零写")
    now = at or _utc_now()
    route_sha = sha256_hex(raw_route)
    order_sha = sha256_hex(raw_order)
    order_digest = digest(order)
    p = state_path(root)
    if p.exists():
        if not p.is_file():
            raise _invalid("a11y-route state 路径不是普通文件（被篡改）")
        try:
            existing_raw = p.read_bytes()
        except OSError as exc:
            raise _invalid("已有 state 不可读: " + str(exc)) from exc
        existing, issues = _inspect_state_bytes(existing_raw, route)
        if issues or existing is None:
            raise _invalid("已有 a11y-route state 损坏/被篡改，不覆盖（零写）；先用 verify 查看或换新 root")
        same = (existing["route_digest"] == route["route_digest"] and existing["route_sha256"] == route_sha
                and existing["order_digest"] == order_digest and existing["order_sha256"] == order_sha
                and existing["started"] is False and not existing["history"])
        if same:
            rec = {
                "schema": INIT_SCHEMA, "action": "already", "changed": False, "already": True, "written": False,
                "initialized": True, "session": existing["session"], "route_id": route["id"],
                "route_digest": route["route_digest"], "route_sha256": route_sha, "order_id": order["id"],
                "order_digest": order_digest, "order_sha256": order_sha, "state_digest": existing["state_digest"],
                "state": copy.deepcopy(existing), "message": "已是相同 a11y-route state（already，幂等零写）",
            }
            return _finalize(rec, "init_digest")
        raise _denied("a11y-route 已用不同内容或已开始/完成的 state 初始化（不覆盖，零写）；如需新会话请用新 root")
    session = "ars_" + digest({"schema": "nf-accessibility-route-session/1", "route_id": route["id"],
                               "order_id": order["id"], "at": now})[:16]
    state = {
        "schema": STATE_SCHEMA, "session": session, "route_id": route["id"],
        "route_digest": route["route_digest"], "route_sha256": route_sha,
        "order_id": order["id"], "order_digest": order_digest, "order_sha256": order_sha,
        "started": False, "step": None, "step_index": 0, "steps_total": len(route["steps"]),
        "current": None, "focus_index": -1, "complete": False, "completed_order": False,
        "history": [], "created_at": now, "updated_at": now,
    }
    state["state_digest"] = digest(state)
    issues = validate_state(state, route)
    if issues:
        raise _invalid("init 生成的 state 自校验失败（零写）: " + issues[0]["message"])
    _atomic_write(p, canonical_bytes(state) + bytes([10]))
    rec = {
        "schema": INIT_SCHEMA, "action": "init", "changed": True, "already": False, "written": True,
        "initialized": True, "session": session, "route_id": route["id"], "route_digest": route["route_digest"],
        "route_sha256": route_sha, "order_id": order["id"], "order_digest": order_digest,
        "order_sha256": order_sha, "state_digest": state["state_digest"], "state": copy.deepcopy(state),
        "message": "a11y-route 初始化完成：state 就绪（尚未 start）；下一步 nf a11y-route start",
    }
    return _finalize(rec, "init_digest")


def start(root: Path | str, at: str | None = None, expect_digest: str | None = None,
          route_file: str | None = None, order_file: str | None = None) -> dict:
    if at is not None and not _valid_at(at):
        raise _usage("--at 必须是带时区 ISO8601")
    route, raw_route, order, raw_order, state, raw_state = _load_ctx(root, route_file, order_file)
    _check_expect(expect_digest, state["state_digest"], "state_digest")
    now = at or _utc_now()
    if state["started"]:
        rec = {
            "schema": START_SCHEMA, "action": "already", "changed": False, "already": True, "written": False,
            "session": state["session"], "route_id": state["route_id"], "route_digest": state["route_digest"],
            "order_id": state["order_id"], "state_digest": state["state_digest"], "started": True,
            "step": state["step"], "step_index": state["step_index"], "steps_total": state["steps_total"],
            "current": state["current"], "focus_index": state["focus_index"],
            "next_key": route["steps"][state["step_index"]]["key"] if state["step_index"] < len(route["steps"]) else None,
            "complete": state["complete"], "completed_order": state["completed_order"],
            "announcement": _announce_for(route, state), "history_count": len(state["history"]),
            "state": copy.deepcopy(state), "message": "a11y-route 会话已开始（already，幂等零写，不重置进度）",
        }
        return _finalize(rec, "start_digest")
    new = copy.deepcopy(state)
    new["started"] = True
    new["step"] = route["steps"][0]["id"]
    new["step_index"] = 0
    new["current"] = route["focus_order"][0]
    new["focus_index"] = 0
    new["complete"] = False
    new["completed_order"] = False
    new["history"] = []
    new["updated_at"] = now
    new.pop("state_digest", None)
    new["state_digest"] = digest(new)
    issues = validate_state(new, route)
    if issues:
        raise _invalid("start 生成的 state 自校验失败（零写）: " + issues[0]["message"])
    _atomic_write(state_path(root), canonical_bytes(new) + bytes([10]))
    rec = {
        "schema": START_SCHEMA, "action": "started", "changed": True, "already": False, "written": True,
        "session": new["session"], "route_id": new["route_id"], "route_digest": new["route_digest"],
        "order_id": new["order_id"], "state_digest": new["state_digest"], "started": True,
        "step": new["step"], "step_index": new["step_index"], "steps_total": new["steps_total"],
        "current": new["current"], "focus_index": new["focus_index"],
        "next_key": route["steps"][0]["key"], "complete": False, "completed_order": False,
        "announcement": _announce_for(route, new), "history_count": 0, "state": copy.deepcopy(new),
        "message": "a11y-route 会话已开始：焦点在「" + _node_map(route)[new["current"]]["label"] + "」，按 "
                   + route["steps"][0]["key"] + " 完成第 1 步。",
    }
    return _finalize(rec, "start_digest")


def press(root: Path | str, key: str, at: str | None = None, expect_digest: str | None = None,
          route_file: str | None = None, order_file: str | None = None) -> dict:
    if at is not None and not _valid_at(at):
        raise _usage("--at 必须是带时区 ISO8601")
    route, raw_route, order, raw_order, state, raw_state = _load_ctx(root, route_file, order_file)
    _check_expect(expect_digest, state["state_digest"], "state_digest")
    now = at or _utc_now()
    k = canonical_key(key)
    if k is None:
        rec = _rejected_record(route, state, key if isinstance(key, str) else str(key), "invalid_key")
        raise _denied("按键被拒绝：仅接受键盘键（Tab/Shift+Tab/Enter/Escape/Alt+A..Z|0..9），不接受鼠标/点击；零进展零写",
                      result=rec)
    if not state["started"]:
        rec = _rejected_record(route, state, k, "not_started")
        raise _denied("a11y-route 尚未 start：先运行 nf a11y-route start；零进展零写", result=rec)
    new_state, info = _apply_key(route, state, k, now)
    written = bool(info["changed"])
    if written:
        issues = validate_state(new_state, route)
        if issues:
            raise _invalid("press 生成的新 state 自校验失败（零写）: " + issues[0]["message"])
        _atomic_write(state_path(root), canonical_bytes(new_state) + bytes([10]))
    rec = _press_record(route, state, new_state, k, info, accepted=True, written=written)
    return rec


def run(root: Path | str, keys: str | list[str] | tuple[str, ...], at: str | None = None,
        expect_digest: str | None = None, route_file: str | None = None,
        order_file: str | None = None) -> dict:
    if at is not None and not _valid_at(at):
        raise _usage("--at 必须是带时区 ISO8601")
    if isinstance(keys, str):
        parts = [p.strip() for p in keys.split(",")]
        parts = [p for p in parts if p]
    else:
        parts = [str(k).strip() for k in keys if str(k).strip()]
    if not parts:
        raise _usage("--keys 不能为空：用逗号分隔的键盘键序列，如 Enter,Enter,Enter,Alt+P,Enter")
    if len(parts) > 256:
        raise _usage("--keys 最多 256 个键盘键")
    route, raw_route, order, raw_order, state, raw_state = _load_ctx(root, route_file, order_file)
    _check_expect(expect_digest, state["state_digest"], "state_digest")
    if not state["started"]:
        rec = _rejected_run(route, state, parts, "not_started", None, None)
        raise _denied("a11y-route 尚未 start：先运行 nf a11y-route start；run 零写", result=rec)
    bad_index = None
    for i, raw in enumerate(parts):
        if canonical_key(raw) is None:
            bad_index = i
            break
    if bad_index is not None:
        rec = _rejected_run(route, state, parts, "invalid_key", parts[bad_index], bad_index)
        raise _denied("run 含非键盘键（第 " + str(bad_index + 1) + " 个：" + parts[bad_index]
                      + "）：整段拒绝、零写；仅接受 Tab/Shift+Tab/Enter/Escape/Alt+A..Z|0..9", result=rec)
    now = at or _utc_now()
    cur = copy.deepcopy(state)
    results: list[dict] = []
    changed_any = False
    completed_now = False
    for raw in parts:
        k = canonical_key(raw)
        assert k is not None
        new_state, info = _apply_key(route, cur, k, now)
        rec = _press_record(route, cur, new_state, k, info, accepted=True, written=bool(info["changed"]))
        results.append(rec)
        if new_state["complete"] and not cur["complete"]:
            completed_now = True
        if info["changed"]:
            changed_any = True
        cur = new_state
    if changed_any:
        issues = validate_state(cur, route)
        if issues:
            raise _invalid("run 生成的新 state 自校验失败（零写）: " + issues[0]["message"])
        _atomic_write(state_path(root), canonical_bytes(cur) + bytes([10]))
    rec = {
        "schema": RUN_SCHEMA,
        "action": "ran",
        "keys": list(parts),
        "count": len(parts),
        "accepted": len(parts),
        "advanced_count": sum(1 for r in results if r["advanced"]),
        "focus_moves": sum(1 for r in results if r["action"] == "focus_moved"),
        "completed_order": cur["completed_order"],
        "completed_now": completed_now,
        "partial": not cur["complete"],
        "changed": changed_any,
        "written": changed_any,
        "reason": None,
        "bad_key": None,
        "bad_index": None,
        "results": results,
        "initial": _run_snapshot(state),
        "final": _run_snapshot(cur),
        "session": cur["session"],
        "route_id": cur["route_id"],
        "route_digest": cur["route_digest"],
        "order_id": cur["order_id"],
        "state": copy.deepcopy(cur),
        "history_count": len(cur["history"]),
        "state_digest": cur["state_digest"],
        "announcement": _announce_for(route, cur),
        "message": ("run 完成键盘序列：按键 " + str(len(parts)) + " 个，推进 " + str(sum(1 for r in results if r["advanced"]))
                    + " 步；completed_order=" + str(cur["completed_order"]).lower()),
    }
    return _finalize(rec, "run_digest")


def status(root: Path | str, expect_digest: str | None = None, route_file: str | None = None,
           order_file: str | None = None) -> dict:
    route, raw_route, order, raw_order, state, raw_state = _load_ctx(root, route_file, order_file)
    if state["complete"]:
        st = "complete"
    elif state["started"]:
        st = "active"
    else:
        st = "ready"
    step_obj = None
    if state["started"] and not state["complete"]:
        step_obj = route["steps"][state["step_index"]]
    current_label = None
    if state["current"] is not None:
        nm = _node_map(route).get(state["current"])
        current_label = nm["label"] if nm else None
    rec = {
        "schema": STATUS_SCHEMA,
        "route_id": route["id"],
        "route_digest": route["route_digest"],
        "session": state["session"],
        "status": st,
        "started": state["started"],
        "step": state["step"],
        "step_index": state["step_index"],
        "steps_total": state["steps_total"],
        "steps_done": state["step_index"],
        "steps_remaining": state["steps_total"] - state["step_index"],
        "current": state["current"],
        "focus_index": state["focus_index"],
        "current_label": current_label,
        "next_key": step_obj["key"] if step_obj is not None else None,
        "complete": state["complete"],
        "completed_order": state["completed_order"],
        "history_count": len(state["history"]),
        "last_history": copy.deepcopy(state["history"][-1]) if state["history"] else None,
        "announcement": _announce_for(route, state),
        "hint": _hint_for(route, state),
        "state": copy.deepcopy(state),
        "state_digest": state["state_digest"],
    }
    _finalize(rec, "status_digest")
    if expect_digest is not None and not _is_hex64(expect_digest):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    _check_expect(expect_digest, rec["status_digest"], "status_digest", rec)
    return rec


def _build_view(route: dict, state: dict, theme: str, zoom: int) -> dict:
    nodes = _node_map(route)
    order = route["focus_order"]
    steps = route["steps"]
    step_node_id = None
    step_id = None
    if state["started"] and not state["complete"]:
        step_id = steps[state["step_index"]]["id"]
        step_node_id = steps[state["step_index"]]["node_id"]
    cues = route["non_color_cues"]
    font_px = (16 * zoom) // 100
    line_height_px = (24 * zoom) // 100
    columns = max(8, int(VIEWPORT_WIDTH // (font_px * 0.6)))
    if zoom == 100:
        columns = max(8, int(VIEWPORT_WIDTH // (font_px * 0.6)))
    view_nodes = []
    for n in route["nodes"]:
        nid = n["id"]
        label = n["label"]
        desc = n.get("description", "")
        focused = state["started"] and state["current"] == nid
        label_lines = max(1, -(-len(label) // columns))
        desc_lines = (-(-len(desc) // columns)) if desc else 0
        required_bool = bool(n.get("required", False))
        focus_text = (cues["focus"] + " 当前焦点") if focused else "非当前焦点"
        if required_bool:
            req_text = cues["required"] if cues["required"] == "必填" else (cues["required"] + " 必填")
        else:
            req_text = "可选"
        step_text = "当前步骤节点" if nid == step_node_id else "非当前步骤节点"
        if state["complete"]:
            done_text = cues["complete"] if "已完成" in cues["complete"] else (cues["complete"] + " 已完成")
        else:
            done_text = "未完成"
        parts = [focus_text, req_text, step_text, done_text]
        view_nodes.append({
            "id": nid,
            "role": n["role"],
            "role_label": ROLE_ZH[n["role"]],
            "label": label,
            "description": desc,
            "shortcut": n.get("shortcut"),
            "shortcut_text": ("快捷键 " + cues["shortcut"] + " " + n["shortcut"]) if n.get("shortcut") else "无快捷键",
            "action": n.get("action"),
            "required": required_bool,
            "aria_hidden": False,
            "visible": True,
            "focusable": True,
            "focused": focused,
            "in_focus_order": True,
            "step_id": step_id if nid == step_node_id else None,
            "tabindex": 0,
            "state_text": "；".join(parts),
            "rendered_label": label,
            "rendered_description": desc,
            "label_lines": label_lines,
            "description_lines": desc_lines,
            "wrap": True,
            "clipped": False,
            "truncated": False,
            "shortcut_preserved": True,
        })
    actions = []
    for n in route["nodes"]:
        if n.get("action"):
            actions.append({
                "node_id": n["id"], "action": n["action"], "label": n["label"],
                "shortcut": n.get("shortcut"), "required": bool(n.get("required", False)),
            })
    palette = build_palette(route, theme)
    shortcuts = [{"key": s["key"], "node_id": s["node_id"], "description": s["description"]} for s in route["shortcuts"]]
    landmarks = [{"id": lm["id"], "role": lm["role"], "name": lm["name"]} for lm in route["landmarks"]]
    skip_links = [{"id": s["id"], "target": s["target"], "label": s["label"]} for s in route["skip_links"]]
    view = {
        "schema": VIEW_SCHEMA,
        "route_id": route["id"],
        "route_digest": route["route_digest"],
        "order_id": route["order_id"],
        "title": route["title"],
        "theme": theme,
        "zoom": zoom,
        "viewport": {
            "width_px": VIEWPORT_WIDTH, "height_px": VIEWPORT_HEIGHT, "font_px": font_px,
            "line_height_px": line_height_px, "columns": columns, "reflow": True, "scroll": True,
        },
        "landmarks": landmarks,
        "skip_links": skip_links,
        "nodes": view_nodes,
        "focus_order": list(order),
        "shortcuts": shortcuts,
        "actions": actions,
        "current": state["current"],
        "step": state["step"],
        "step_index": state["step_index"],
        "steps_total": state["steps_total"],
        "complete": state["complete"],
        "completed_order": state["completed_order"],
        "non_color_cues": {k: cues[k] for k in ("focus", "required", "complete", "shortcut")},
        "palette": palette,
        "counts": {
            "nodes": len(view_nodes), "nodes_total": len(route["nodes"]),
            "landmarks": len(landmarks), "skip_links": len(skip_links),
            "shortcuts": len(shortcuts), "shortcuts_total": len(route["shortcuts"]),
            "actions": len(actions), "actions_total": len(actions),
            "steps": len(steps),
        },
        "preserved": {
            "nodes": len(view_nodes) == len(route["nodes"]),
            "actions": len(actions) == len([n for n in route["nodes"] if n.get("action")]),
            "shortcuts": len(shortcuts) == len(route["shortcuts"]) and shortcuts == [
                {"key": s["key"], "node_id": s["node_id"], "description": s["description"]} for s in route["shortcuts"]],
            "landmarks": len(landmarks) == len(route["landmarks"]),
            "skip_links": len(skip_links) == len(route["skip_links"]),
            "focus_order": list(order) == [n["id"] for n in view_nodes],
            "no_clipping": all((not vn["clipped"]) for vn in view_nodes),
            "no_truncation": all((not vn["truncated"]) and vn["rendered_label"] == vn["label"]
                                 and vn["rendered_description"] == vn["description"] for vn in view_nodes),
        },
        "clipped": False,
        "wrapped": True,
    }
    return view


def view(root: Path | str, theme: str = "default", zoom: int = 100, expect_digest: str | None = None,
         route_file: str | None = None, order_file: str | None = None) -> dict:
    if theme not in ALLOWED_THEMES:
        raise _usage("--theme 只能是 default 或 high-contrast")
    if zoom not in ALLOWED_ZOOMS:
        raise _usage("--zoom 只能是 100、200 或 400（整数百分比）")
    route, raw_route, order, raw_order, state, raw_state = _load_ctx(root, route_file, order_file)
    rec = _build_view(route, state, theme, zoom)
    _finalize(rec, "view_digest")
    if expect_digest is not None and not _is_hex64(expect_digest):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    _check_expect(expect_digest, rec["view_digest"], "view_digest", rec)
    return rec


def show(route_file: str | None = None) -> dict:
    route, raw_route = load_route(route_file)
    rec = {
        "schema": SHOW_SCHEMA,
        "route": copy.deepcopy(route),
        "route_digest": route["route_digest"],
        "route_sha256": sha256_hex(raw_route),
        "counts": {
            "nodes": len(route["nodes"]), "landmarks": len(route["landmarks"]),
            "skip_links": len(route["skip_links"]), "shortcuts": len(route["shortcuts"]),
            "steps": len(route["steps"]),
        },
    }
    return _finalize(rec, "show_digest")


def landmarks(route_file: str | None = None) -> dict:
    route, raw_route = load_route(route_file)
    rec = {
        "schema": LANDMARKS_SCHEMA,
        "route_id": route["id"],
        "route_digest": route["route_digest"],
        "landmarks": [{"id": lm["id"], "role": lm["role"], "name": lm["name"]} for lm in route["landmarks"]],
        "skip_links": [{"id": s["id"], "target": s["target"], "label": s["label"]} for s in route["skip_links"]],
        "counts": {"landmarks": len(route["landmarks"]), "skip_links": len(route["skip_links"])},
    }
    return _finalize(rec, "landmarks_digest")


def shortcuts(route_file: str | None = None) -> dict:
    route, raw_route = load_route(route_file)
    nm = _node_map(route)
    rows = [{"key": s["key"], "node_id": s["node_id"], "description": s["description"],
             "label": nm[s["node_id"]]["label"]} for s in route["shortcuts"]]
    with_shortcut = [n["id"] for n in route["nodes"] if n.get("shortcut")]
    covered = all(nid in {s["node_id"] for s in route["shortcuts"]} for nid in with_shortcut) and all(
        nm[s["node_id"]].get("shortcut") == s["key"] for s in route["shortcuts"])
    rec = {
        "schema": SHORTCUTS_SCHEMA,
        "route_id": route["id"],
        "route_digest": route["route_digest"],
        "count": len(rows),
        "shortcuts": rows,
        "focus_order": list(route["focus_order"]),
        "coverage": {
            "nodes_total": len(route["nodes"]), "nodes_with_shortcut": len(with_shortcut),
            "shortcuts_count": len(rows), "covered": covered,
        },
    }
    return _finalize(rec, "shortcuts_digest")


def _bucket(code: str) -> str:
    if "aria_hidden" in code:
        return "aria_hidden"
    if code in ("route_drift", "route_source_drift", "order_pin_drift", "order_source_drift",
                "order_id_drift", "order_digest_drift", "expected_digest_mismatch"):
        return "pins"
    if "landmark" in code:
        return "landmarks"
    if "skip" in code:
        return "skip_links"
    if "focus_order" in code:
        return "focus_order"
    if "shortcut" in code and not code.startswith("step_"):
        return "shortcuts"
    if code.startswith("step_"):
        return "announcements" if "announce" in code else "steps"
    if "node" in code:
        return "nodes"
    if "contrast" in code or "theme" in code:
        return "contrast"
    if "non_color" in code:
        return "non_color_cues"
    if "history" in code:
        return "history"
    if code.startswith("state_"):
        return "state"
    if code.startswith("order_"):
        return "order_schema"
    if code.startswith("route_"):
        return "route_schema"
    return "state"


def verify(root: Path | str, expect_digest: str | None = None, route_file: str | None = None,
           order_file: str | None = None) -> dict:
    if expect_digest is not None and not _is_hex64(expect_digest):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    p = state_path(root)
    if not p.exists():
        raise _not_found("a11y-route 尚未初始化（缺少 " + str(p) + "）；先 nf a11y-route init")
    route_payload, raw_route, r_issues = inspect_route(route_file)
    order_payload, raw_order, o_issues = inspect_order(order_file)
    issues: list[dict] = list(r_issues) + list(o_issues)
    state_payload: dict | None = None
    raw_state = b""
    try:
        if not p.is_file():
            issues.append(_issue("state_path_invalid", "a11y-route state 路径不是普通文件", "/"))
        else:
            raw_state = p.read_bytes()
            if len(raw_state) > MAX_BYTES:
                issues.append(_issue("state_too_large", "state 超过 4MiB", "/"))
            elif raw_state.startswith(BOM) or CR in raw_state:
                issues.append(_issue("state_encoding_invalid", "state 必须 UTF-8 无 BOM 且 LF 换行", "/"))
            else:
                try:
                    parsed = loads_strict(raw_state)
                except Exception as exc:
                    issues.append(_issue("state_parse_error", "state 不是严格 JSON: " + str(exc), "/"))
                    parsed = None
                if parsed is not None:
                    if not isinstance(parsed, dict):
                        issues.append(_issue("state_shape_invalid", "state 必须是 JSON 对象", "/"))
                    else:
                        state_payload = parsed
                        issues.extend(validate_state(state_payload, route_payload if not r_issues else None))
    except OSError as exc:
        issues.append(_issue("state_unreadable", "a11y-route state 不可读: " + str(exc), "/"))
    stale: list[dict] = []
    if not issues and state_payload is not None and route_payload is not None and order_payload is not None:
        stale.extend(_order_ref_stale(route_payload, order_payload))
        stale.extend(_stale_issues(state_payload, route_payload, raw_route, order_payload, raw_order))
    issues.extend(stale)

    def _counts() -> dict:
        n_invalid = sum(1 for i in issues if i["kind"] != "stale")
        n_stale = sum(1 for i in issues if i["kind"] == "stale")
        return {
            "nodes": len(route_payload["nodes"]) if isinstance(route_payload, dict) and isinstance(route_payload.get("nodes"), list) else 0,
            "landmarks": len(route_payload["landmarks"]) if isinstance(route_payload, dict) and isinstance(route_payload.get("landmarks"), list) else 0,
            "skip_links": len(route_payload["skip_links"]) if isinstance(route_payload, dict) and isinstance(route_payload.get("skip_links"), list) else 0,
            "shortcuts": len(route_payload["shortcuts"]) if isinstance(route_payload, dict) and isinstance(route_payload.get("shortcuts"), list) else 0,
            "steps": len(route_payload["steps"]) if isinstance(route_payload, dict) and isinstance(route_payload.get("steps"), list) else 0,
            "history": len(state_payload["history"]) if isinstance(state_payload, dict) and isinstance(state_payload.get("history"), list) else 0,
            "issues": len(issues), "invalid": n_invalid, "stale": n_stale,
        }

    def _checks() -> list[dict]:
        failed: dict[str, int] = {}
        for item in issues:
            b = _bucket(str(item.get("code")))
            failed[b] = failed.get(b, 0) + 1
        return [{"name": n, "pass": n not in failed, "issue_count": failed.get(n, 0)} for n in CHECK_NAMES]

    def _state_name() -> str:
        if any(i["kind"] != "stale" for i in issues):
            return "invalid"
        if issues:
            return "stale"
        return "current"

    def _safe(key: str, src: Any) -> Any:
        if isinstance(src, dict) and isinstance(src.get(key), str):
            return src[key]
        return None

    report = {
        "schema": VERIFY_SCHEMA,
        "state": _state_name(),
        "verified": not issues,
        "scope": "all",
        "counts": _counts(),
        "checks": _checks(),
        "issues": issues,
        "route_id": _safe("id", route_payload),
        "route_digest": _safe("route_digest", route_payload),
        "order_id": _safe("id", order_payload),
        "order_digest": digest(order_payload) if isinstance(order_payload, dict) and not o_issues else None,
        "state_digest": _safe("state_digest", state_payload),
        "session": _safe("session", state_payload),
    }
    _finalize(report, "verify_digest")
    if expect_digest is not None and expect_digest != report["verify_digest"]:
        issues.append(_issue("expected_digest_mismatch", "--expect-digest 与当前 verify_digest 不符（已变化/过期）", "/verify_digest", "stale"))
        report["counts"] = _counts()
        report["checks"] = _checks()
        report["state"] = _state_name()
        report["verified"] = False
        report.pop("verify_digest", None)
        _finalize(report, "verify_digest")
    if report["state"] == "invalid":
        raise _invalid("a11y-route 完整性失败（invalid，被篡改/损坏 fail-closed）："
                       + (issues[0]["message"] if issues else "invalid"), result=report)
    if report["state"] == "stale":
        raise _stale("a11y-route 已 stale（route/order 漂移或摘要过期，fail-closed 零写）："
                     + (issues[0]["message"] if issues else "stale"), result=report)
    return report
