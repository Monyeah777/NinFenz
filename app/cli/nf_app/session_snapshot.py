"""V7-68 会话快照（nf-session-snapshot/1）纯 Python 引擎。

保存/恢复整个工作现场 scene：tabs 顺序/id/title?/object_ref?/active?/selected_ids[]/scroll{top,left?,anchor?}，
active_tab，panels[{id,open,width?,collapsed?}]，expanded_nodes[]，selected_ids?；workspace_id?；
scene_digest=digest(scene)，snapshot_digest=digest(记录去 snapshot_digest)，id=ssn_+digest({schema,name,created_at,scene_digest})[:16]。
save 命名多份到 <root>/session-snapshots/<name>.json（安全名 ASCII 文件名）；重名且内容不同默认 NF-SSN-005 零写，
--overwrite 先把旧字节归档到 <root>/session-snapshot-history/<name>/ 再写新快照；同名同 scene_digest+workspace_id 幂等 already。
restore 独立复算后原样返回完整 scene；坏 JSON/坏 schema/摘要不符 → corrupt NF-SSN-003 且不返回半残 scene；
restore --fallback NAME|default 返回已知好快照或内建安全默认现场（fallback_used/fallback_for/warnings），原坏文件不删；
list 标 corrupt；verify/tamper；--expect-digest 不符 → stale NF-SSN-004。纯 Python，未接 Rust op / MCP / Studio / TUI。
"""
from __future__ import annotations

import copy
import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator

from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict
from .errors import AppError
from .io_utils import write_bytes_atomic
from .paths import schema_dir

RECORD_SCHEMA = "nf-session-snapshot/1"
OPERATION_SCHEMA = "nf-session-snapshot-operation/1"
SHOW_SCHEMA = "nf-session-snapshot-show/1"
RESTORE_SCHEMA = "nf-session-snapshot-restore/1"
LIST_SCHEMA = "nf-session-snapshot-list/1"
VERIFY_SCHEMA = "nf-session-snapshot-verify/1"
SNAPSHOTS_DIR = "session-snapshots"
HISTORY_DIR = "session-snapshot-history"
DEFAULT_NAME = "default"
DEFAULT_AT = "1970-01-01T00:00:00Z"
MAX_NAME = 64
MAX_WORKSPACE_ID = 200
MAX_AT = 64
MAX_SCROLL = 1_000_000_000
MAX_WIDTH = 100_000

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
ID_RE = re.compile(r"^ssn_[0-9a-f]{16}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$")
_WIN_RESERVED = {"con", "prn", "aux", "nul"} | {"com%d" % i for i in range(1, 10)} | {"lpt%d" % i for i in range(1, 10)}

SCHEMA_FILES = {
    "record": "nf-session-snapshot.schema.json",
    "operation": "nf-session-snapshot-operation.schema.json",
    "show": "nf-session-snapshot-show.schema.json",
    "restore": "nf-session-snapshot-restore.schema.json",
    "list": "nf-session-snapshot-list.schema.json",
    "verify": "nf-session-snapshot-verify.schema.json",
}

CHECK_KEYS = (
    "closed_schema", "name", "created_at", "version", "id", "scene_shape",
    "active_tab", "tab_ids_unique", "active_flag_consistent", "panel_ids_unique",
    "scene_digest", "snapshot_digest",
)

_FIX = {
    "NF-SSN-001": "按 nf session-snapshot --help 与 app/schema/session_snapshot/ closed schema 修正输入：NAME 为 [A-Za-z0-9][A-Za-z0-9_.-]{0,63}（不得以 . 结尾、含 ..、Windows 保留设备名或保留字 default）；--scene 为严格 JSON 对象 {tabs[1..64]{id,title?,object_ref?,active?,selected_ids[],scroll{top,left?,anchor?}},active_tab,panels[{id,open,width?,collapsed?}],expanded_nodes[],selected_ids?}（整数 top/left/width，禁浮点/未知键/重复 id）；active_tab 必须是某个 tab id；tab.active 若给出必须与 active_tab 一致；--at 为 ISO8601 <=64；--workspace-id 1..200 字符无控制符；--expect-digest 为 64 位小写 hex 且只能与 NAME 同用",
    "NF-SSN-002": "核对 --root 与 NAME：快照文件为 <root>/session-snapshots/<name>.json（目录由 save 创建）；restore/show/verify 指定的 NAME 或 --fallback 快照必须存在且为普通文件；不创建不编造；list 对空/缺失目录返回空清单",
    "NF-SSN-003": "快照损坏/被篡改（corrupt）：用 nf session-snapshot verify [NAME] 与 list 看 issues[].code/path（bad_json/schema_invalid/name_mismatch/name_invalid/created_at_invalid/scene_invalid/scene_digest_mismatch/id_mismatch/snapshot_digest_mismatch）；restore 不返回半残 scene、不删原文件；可用 restore NAME --fallback <good-name>|default 取已知好快照或内建安全默认现场；不要手改 session-snapshots/ 下的文件",
    "NF-SSN-004": "snapshot 已 stale：--expect-digest 与当前 snapshot_digest 不符（expected_digest_mismatch，零写）；用 nf session-snapshot show NAME 或 verify NAME 取最新 snapshot_digest 后重试",
    "NF-SSN-005": "同名快照已存在且内容不同（或已损坏）：默认拒绝覆盖且零写；换一个 NAME，或显式 save --overwrite（旧文件字节先归档到 <root>/session-snapshot-history/<name>/，再写新快照）",
}

DEFAULT_SCENE: dict = {
    "tabs": [
        {"id": "default-tab-1", "title": "开始", "selected_ids": [], "scroll": {"top": 0, "left": 0}},
        {"id": "default-tab-2", "title": "笔记", "selected_ids": [], "scroll": {"top": 0, "left": 0}},
        {"id": "default-tab-3", "title": "审阅", "selected_ids": [], "scroll": {"top": 0, "left": 0}},
    ],
    "active_tab": "default-tab-1",
    "panels": [
        {"id": "outline", "open": False, "width": 240, "collapsed": True},
        {"id": "review", "open": False, "width": 300, "collapsed": True},
    ],
    "expanded_nodes": ["root"],
    "selected_ids": [],
}

_SCHEMA_CACHE: dict[str, Draft202012Validator] = {}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=fix or _FIX.get(code, "按 nf session-snapshot --help 使用"), path=path, result=result)


def _no_ctl(s: str) -> bool:
    return all(ord(c) >= 32 and ord(c) != 127 for c in s)


def _at_ok(at: Any) -> bool:
    if not isinstance(at, str) or not (0 < len(at) <= MAX_AT) or not _no_ctl(at) or not AT_RE.fullmatch(at):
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
        _err("NF-SSN-001", "--at 必须是合法 ISO8601 UTC/带偏移时间（<=64，无控制字符/换行），实际 " + repr(at), path="$.created_at")
    return at


def _name_shape_problem(name: Any) -> str | None:
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        return "name 只允许 [A-Za-z0-9][A-Za-z0-9_.-]{0,63}（安全文件名，<=64 字符）"
    if name.endswith(".") or ".." in name:
        return "name 不得以 . 结尾或包含 .."
    if name.lower() in _WIN_RESERVED:
        return "name 不得为 Windows 保留设备名"
    return None


def _save_name_problem(name: Any) -> str | None:
    prob = _name_shape_problem(name)
    if prob:
        return prob
    if name.lower() == DEFAULT_NAME:
        return "name 'default' 保留给内建安全默认现场（--fallback default），不可用作已存快照名"
    return None


def _record_name_problem(name: Any, *, allow_reserved: bool = False) -> str | None:
    prob = _name_shape_problem(name)
    if prob:
        return prob
    if not allow_reserved and name.lower() == DEFAULT_NAME:
        return "name 'default' 保留给内建安全默认现场，不可用作已存快照名"
    return None


def _schema_root() -> Path:
    return schema_dir() / "session_snapshot"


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
        _err("NF-SSN-001", "实现缺陷：输出不符合 closed schema " + SCHEMA_FILES[key] + "：" + errs[0][0] + " " + errs[0][1], path=errs[0][0])


def _issue(code: str, path: str, reason: str) -> dict:
    return {"code": code, "path": path, "reason": reason[:300]}


def _scene_problem(scene: Any) -> tuple[str, str] | None:
    if not isinstance(scene, dict):
        return "$.scene", "scene 必须是对象"
    tabs = scene.get("tabs")
    if not isinstance(tabs, list) or not tabs:
        return "$.scene.tabs", "scene.tabs 必须是非空数组"
    ids: list[str] = []
    for i, tab in enumerate(tabs):
        if not isinstance(tab, dict) or not isinstance(tab.get("id"), str):
            return "$.scene.tabs[%d].id" % i, "tab 必须有字符串 id"
        if tab["id"] in ids:
            return "$.scene.tabs[%d].id" % i, "tab id 重复：" + tab["id"]
        ids.append(tab["id"])
    at = scene.get("active_tab")
    if at not in ids:
        return "$.scene.active_tab", "active_tab 必须是 tabs 中某个 tab id"
    for i, tab in enumerate(tabs):
        if "active" in tab and tab["active"] is not (tab["id"] == at):
            return "$.scene.tabs[%d].active" % i, "tab.active 若给出必须与 active_tab 一致（当前 active_tab=" + str(at) + "）"
    panels = scene.get("panels")
    if isinstance(panels, list):
        seen: set[str] = set()
        for i, panel in enumerate(panels):
            if isinstance(panel, dict) and isinstance(panel.get("id"), str):
                if panel["id"] in seen:
                    return "$.scene.panels[%d].id" % i, "panel id 重复：" + panel["id"]
                seen.add(panel["id"])
    return None


def _make_record(name: str, scene: Any, created_at: str, workspace_id: str | None = None) -> dict:
    record: dict = {"schema": RECORD_SCHEMA, "name": name, "created_at": created_at, "version": 1}
    if workspace_id is not None:
        record["workspace_id"] = workspace_id
    record["scene"] = scene
    record["scene_digest"] = digest(scene)
    record["id"] = "ssn_" + digest({
        "schema": "nf-session-snapshot-id/1", "name": name, "created_at": created_at, "scene_digest": record["scene_digest"],
    })[:16]
    record["snapshot_digest"] = digest(record)
    return record


DEFAULT_SNAPSHOT: dict = _make_record(DEFAULT_NAME, copy.deepcopy(DEFAULT_SCENE), DEFAULT_AT)


def verify_doc(raw: bytes, *, expected_name: str | None = None, allow_reserved_name: bool = False) -> tuple[list[dict], dict | None]:
    """独立复算一份快照磁盘字节：closed schema + 语义 + id/scene_digest/snapshot_digest。"""
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        return [_issue("bad_json", "$", str(exc)[:200])], None
    if not isinstance(doc, dict):
        return [_issue("schema_invalid", "$", "快照必须是 JSON 对象")], None
    errs = _schema_errors("record", doc)
    if errs:
        return [_issue("schema_invalid", path, msg) for path, msg in errs], doc
    issues: list[dict] = []
    if expected_name is not None and doc["name"] != expected_name:
        issues.append(_issue("name_mismatch", "$.name", "文件名为 " + repr(expected_name) + "，快照 name 为 " + repr(doc["name"])))
    nprob = _record_name_problem(doc["name"], allow_reserved=allow_reserved_name)
    if nprob:
        issues.append(_issue("name_invalid", "$.name", nprob))
    if not _at_ok(doc["created_at"]):
        issues.append(_issue("created_at_invalid", "$.created_at", "created_at 必须是合法 ISO8601（<=64，无控制字符）"))
    sp = _scene_problem(doc["scene"])
    if sp:
        issues.append(_issue("scene_invalid", sp[0], sp[1]))
    try:
        scene_digest = digest(doc["scene"])
    except (CanonicalError, TypeError, ValueError) as exc:
        scene_digest = ""
        issues.append(_issue("scene_invalid", "$.scene", "scene 不可 canonical：" + str(exc)[:160]))
    if scene_digest != doc["scene_digest"]:
        issues.append(_issue("scene_digest_mismatch", "$.scene_digest", "scene_digest 与 scene 复算不符"))
    want_id = "ssn_" + digest({
        "schema": "nf-session-snapshot-id/1", "name": doc["name"], "created_at": doc["created_at"], "scene_digest": doc["scene_digest"],
    })[:16]
    if doc["id"] != want_id:
        issues.append(_issue("id_mismatch", "$.id", "id 应为 " + want_id))
    want_snap = digest({k: v for k, v in doc.items() if k != "snapshot_digest"})
    if doc["snapshot_digest"] != want_snap:
        issues.append(_issue("snapshot_digest_mismatch", "$.snapshot_digest", "snapshot_digest 与整份快照（去 snapshot_digest）复算不符"))
    return issues, doc


def _snap_dir(root: Path) -> Path:
    return Path(root) / SNAPSHOTS_DIR


def _snap_path(root: Path, name: str) -> Path:
    return _snap_dir(root) / (name + ".json")


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _history_files(root: Path, name: str) -> list[str]:
    hdir = Path(root) / HISTORY_DIR / name
    if not hdir.is_dir() or hdir.is_symlink():
        return []
    out = []
    for p in sorted(hdir.iterdir(), key=lambda x: x.name):
        if p.is_file() and not p.is_symlink():
            out.append(p.name)
    return out


def _inspect_path(rootp: Path, name: str, path: Path) -> tuple[dict, dict | None]:
    item: dict = {
        "name": name, "file": path.name, "path": _rel(rootp, path), "state": "corrupt", "valid": False,
        "stale": False, "issues": [], "snapshot_digest": None, "scene_digest": None, "id": None,
    }
    nprob = _save_name_problem(name)
    if nprob:
        item["issues"] = [_issue("name_invalid", "$.name", "文件名不是安全快照名：" + nprob)]
        return item, None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        item["issues"] = [_issue("unreadable", "$", "读取失败：" + str(exc)[:160])]
        return item, None
    issues, doc = verify_doc(raw, expected_name=name)
    if issues:
        item["issues"] = issues
        return item, doc if isinstance(doc, dict) else None
    item.update({
        "state": "valid", "valid": True, "issues": [],
        "snapshot_digest": doc["snapshot_digest"], "scene_digest": doc["scene_digest"], "id": doc["id"],
    })
    return item, doc


def _archive_old(rootp: Path, name: str, old_bytes: bytes, old_doc: dict | None) -> str:
    if old_doc is not None:
        stem = old_doc["id"]
    else:
        stem = "corrupt-" + hashlib.sha256(old_bytes).hexdigest()[:16]
    hdir = rootp / HISTORY_DIR / name
    hp = hdir / (stem + ".json")
    if hp.exists():
        try:
            if hp.read_bytes() == old_bytes:
                return _rel(rootp, hp)
        except OSError:
            pass
        hp = hdir / (stem + "-" + hashlib.sha256(old_bytes).hexdigest()[:8] + ".json")
    write_bytes_atomic(hp, old_bytes)
    return _rel(rootp, hp)


def _save_result(doc: dict, *, action: str, written: bool, already: bool, overwrote: bool, history_archived: str | None) -> dict:
    sc = doc["scene"]
    res = {
        "schema": OPERATION_SCHEMA, "action": action, "written": written, "already": already, "overwrote": overwrote,
        "name": doc["name"], "id": doc["id"], "path": SNAPSHOTS_DIR + "/" + doc["name"] + ".json",
        "created_at": doc["created_at"], "version": doc["version"], "workspace_id": doc.get("workspace_id"),
        "scene": copy.deepcopy(sc), "scene_digest": doc["scene_digest"], "snapshot_digest": doc["snapshot_digest"],
        "tab_count": len(sc["tabs"]), "panel_count": len(sc["panels"]), "expanded_count": len(sc["expanded_nodes"]),
        "selected_total": sum(len(t["selected_ids"]) for t in sc["tabs"]),
        "history_archived": history_archived,
    }
    res["result_digest"] = digest(res)
    _assert_output("operation", res)
    return res


def save(root: Path | str, name: str, scene: Any, *, at: str | None = None, overwrite: bool = False, workspace_id: str | None = None) -> dict:
    nprob = _save_name_problem(name)
    if nprob:
        _err("NF-SSN-001", "非法快照名：" + nprob, path="$.name")
    created_at = _norm_at(at)
    if workspace_id is not None:
        if not isinstance(workspace_id, str) or not (1 <= len(workspace_id) <= MAX_WORKSPACE_ID) or not _no_ctl(workspace_id):
            _err("NF-SSN-001", "--workspace-id 必须是 1..200 字符且不含控制字符的字符串", path="$.workspace_id")
    if not isinstance(scene, dict):
        _err("NF-SSN-001", "scene 必须是 JSON 对象 {tabs,active_tab,panels,expanded_nodes,...}", path="$.scene")
    try:
        record = _make_record(name, copy.deepcopy(scene), created_at, workspace_id)
        raw = canonical_bytes(record)
    except (CanonicalError, TypeError, ValueError) as exc:
        _err("NF-SSN-001", "scene 必须可 canonical（仅字符串键/整数，禁浮点/不支持类型）：" + str(exc)[:160], path="$.scene")
    issues, _doc = verify_doc(raw, expected_name=name)
    if issues:
        first = issues[0]
        _err("NF-SSN-001", "scene 不符合 nf-session-snapshot/1：[" + first["code"] + "] " + first["path"] + " " + first["reason"] + ("（共 %d 项）" % len(issues)), path=first["path"])
    rootp = Path(root)
    p = _snap_path(rootp, name)
    history_rel: str | None = None
    if p.exists() or p.is_symlink():
        if p.is_symlink() or not p.is_file():
            _err("NF-SSN-005", "同名目标不是普通文件，拒绝覆盖（零写）：" + str(p), path=SNAPSHOTS_DIR + "/" + name + ".json")
        try:
            old_bytes = p.read_bytes()
        except OSError as exc:
            _err("NF-SSN-002", "读取已有快照失败（零写）：" + str(exc)[:160], path=SNAPSHOTS_DIR + "/" + name + ".json")
        old_issues, old_doc = verify_doc(old_bytes, expected_name=name)
        if not old_issues and old_doc is not None and old_doc["scene_digest"] == record["scene_digest"] and old_doc.get("workspace_id") == workspace_id:
            return _save_result(old_doc, action="already", written=False, already=True, overwrote=False, history_archived=None)
        if not overwrite:
            state_txt = "已存在且内容不同" if not old_issues else "已存在但已损坏（" + old_issues[0]["code"] + "）"
            _err("NF-SSN-005", "快照名 " + repr(name) + " " + state_txt + "；默认不覆盖（零写）。如确需覆盖请显式 --overwrite（旧文件字节会先归档到 " + HISTORY_DIR + "/" + name + "/）", path=SNAPSHOTS_DIR + "/" + name + ".json")
        history_rel = _archive_old(rootp, name, old_bytes, old_doc if not old_issues else None)
    write_bytes_atomic(p, raw)
    action = "overwritten" if history_rel is not None else "saved"
    return _save_result(record, action=action, written=True, already=False, overwrote=history_rel is not None, history_archived=history_rel)


def _restore_result(doc: dict, *, requested: str, state: str, fallback_used: bool, fallback_for: str | None, fallback_source: str | None, warnings: list[str], primary_state: str, primary_issues: list[dict]) -> dict:
    res = {
        "schema": RESTORE_SCHEMA, "name": doc["name"], "requested": requested, "restored": True, "state": state,
        "fallback_used": fallback_used, "fallback_for": fallback_for, "fallback_source": fallback_source,
        "warnings": warnings, "primary_state": primary_state, "primary_issues": primary_issues,
        "id": doc["id"], "created_at": doc["created_at"], "version": doc["version"], "workspace_id": doc.get("workspace_id"),
        "scene": copy.deepcopy(doc["scene"]), "scene_digest": doc["scene_digest"], "snapshot_digest": doc["snapshot_digest"],
    }
    res["restore_digest"] = digest(res)
    _assert_output("restore", res)
    return res


def restore(root: Path | str, name: str, *, fallback: str | None = None, expect_digest: str | None = None) -> dict:
    if not isinstance(name, str):
        _err("NF-SSN-001", "NAME 必须是字符串", path="$.name")
    if name != DEFAULT_NAME:
        nprob = _save_name_problem(name)
        if nprob:
            _err("NF-SSN-001", "非法快照名：" + nprob, path="$.name")
    if fallback is not None:
        if not isinstance(fallback, str):
            _err("NF-SSN-001", "--fallback 必须是 NAME 或 default", path="$.fallback")
        if fallback != DEFAULT_NAME:
            fprob = _save_name_problem(fallback)
            if fprob:
                _err("NF-SSN-001", "--fallback 非法：" + fprob, path="$.fallback")
            if fallback == name:
                _err("NF-SSN-001", "--fallback 不得与要恢复的 NAME 相同", path="$.fallback")
    if expect_digest is not None and not (isinstance(expect_digest, str) and HEX64_RE.fullmatch(expect_digest)):
        _err("NF-SSN-001", "--expect-digest 必须是 64 位小写 hex", path="$.expect_digest")
    rootp = Path(root)
    doc: dict | None = None
    primary_state = "valid"
    primary_issues: list[dict] = []
    if name == DEFAULT_NAME:
        doc = DEFAULT_SNAPSHOT
    else:
        p = _snap_path(rootp, name)
        if p.is_symlink() or not p.is_file():
            primary_state = "missing"
            primary_issues = [_issue("not_found", "$", "快照不存在：" + SNAPSHOTS_DIR + "/" + name + ".json")]
        else:
            try:
                raw = p.read_bytes()
            except OSError as exc:
                primary_state = "missing"
                primary_issues = [_issue("unreadable", "$", "读取失败：" + str(exc)[:160])]
            else:
                issues, cand = verify_doc(raw, expected_name=name)
                if not issues and cand is not None:
                    doc = cand
                else:
                    primary_state = "corrupt"
                    primary_issues = issues or [_issue("corrupt", "$", "无法解析快照")]
    if doc is not None:
        if expect_digest is not None and expect_digest != doc["snapshot_digest"]:
            if name == DEFAULT_NAME:
                _err("NF-SSN-004", "内建 default 现场已 stale：--expect-digest 与 snapshot_digest 不符（零写）", path="$.expect_digest")
            report = verify(rootp, name, expect_digest=expect_digest)
            _err("NF-SSN-004", "快照 " + name + " 已 stale：--expect-digest 与当前 snapshot_digest 不符（零写）", result=report)
        return _restore_result(doc, requested=name, state="restored", fallback_used=False, fallback_for=None, fallback_source=None, warnings=[], primary_state="valid", primary_issues=[])
    first = primary_issues[0] if primary_issues else _issue("corrupt", "$", "快照不可用")
    if fallback is None:
        if primary_state == "missing":
            _err("NF-SSN-002", "快照不存在：" + name + "（" + SNAPSHOTS_DIR + "/" + name + ".json）", path=SNAPSHOTS_DIR + "/" + name + ".json")
        report = verify(rootp, name)
        _err("NF-SSN-003", "快照 " + name + " 已损坏（corrupt）：" + first["code"] + " @ " + first["path"] + " " + first["reason"] + "；不返回任何 scene，原文件保留未改动；可用 --fallback NAME|default 取安全现场", result=report)
    if expect_digest is not None and fallback == DEFAULT_NAME:
        if expect_digest != DEFAULT_SNAPSHOT["snapshot_digest"]:
            _err("NF-SSN-004", "--expect-digest 与 fallback 返回的快照 snapshot_digest 不符（零写）", path="$.expect_digest")
    fb_doc: dict | None = None
    if fallback == DEFAULT_NAME:
        fb_doc = DEFAULT_SNAPSHOT
    else:
        fpath = _snap_path(rootp, fallback)
        if fpath.is_symlink() or not fpath.is_file():
            _err("NF-SSN-002", "fallback 快照不存在：" + fallback + "（原快照 " + name + " 为 " + primary_state + "）", path=SNAPSHOTS_DIR + "/" + fallback + ".json")
        try:
            fraw = fpath.read_bytes()
        except OSError as exc:
            _err("NF-SSN-002", "fallback 快照读取失败：" + str(exc)[:160], path=SNAPSHOTS_DIR + "/" + fallback + ".json")
        fissues, fdoc = verify_doc(fraw, expected_name=fallback)
        if fissues or fdoc is None:
            freport = verify(rootp, fallback)
            ff = fissues[0] if fissues else _issue("corrupt", "$", "fallback 不可解析")
            _err("NF-SSN-003", "fallback 快照 " + fallback + " 也损坏（corrupt）：" + ff["code"] + " @ " + ff["path"] + " " + ff["reason"] + "；不返回任何 scene", result=freport)
        fb_doc = fdoc
    assert fb_doc is not None
    if expect_digest is not None and expect_digest != fb_doc["snapshot_digest"]:
        _err("NF-SSN-004", "--expect-digest 与 fallback 返回的快照 snapshot_digest 不符（零写）", path="$.expect_digest")
    target_txt = "内建安全默认现场 default" if fallback == DEFAULT_NAME else "快照 " + repr(fallback)
    why = "不存在（missing）" if primary_state == "missing" else "损坏（corrupt：" + first["code"] + " @ " + first["path"] + "）"
    warnings = [
        "原快照 " + repr(name) + " " + why + "，已回退到 " + target_txt + "；原文件/目录保留未删除",
        "回退结果含 fallback_used=true / fallback_for=" + repr(name) + " / fallback_source=" + repr(fallback),
    ]
    return _restore_result(fb_doc, requested=name, state="fallback", fallback_used=True, fallback_for=name, fallback_source=fallback, warnings=warnings, primary_state=primary_state, primary_issues=primary_issues)


def _summary(doc: dict, history_count: int) -> dict:
    sc = doc["scene"]
    return {
        "tab_count": len(sc["tabs"]),
        "selected_total": sum(len(t["selected_ids"]) for t in sc["tabs"]),
        "panel_count": len(sc["panels"]),
        "open_panel_count": sum(1 for p in sc["panels"] if p["open"]),
        "expanded_count": len(sc["expanded_nodes"]),
        "history_count": history_count,
    }


def verify(root: Path | str, name: str | None = None, *, expect_digest: str | None = None) -> dict:
    if expect_digest is not None:
        if not (isinstance(expect_digest, str) and HEX64_RE.fullmatch(expect_digest)):
            _err("NF-SSN-001", "--expect-digest 必须是 64 位小写 hex", path="$.expect_digest")
        if name is None:
            _err("NF-SSN-001", "--expect-digest 只能与指定 NAME 同用", path="$.expect_digest")
    rootp = Path(root)
    items: list[dict] = []
    target: str | None = None
    scope = "all"
    if name is not None:
        if not isinstance(name, str) or _save_name_problem(name):
            _err("NF-SSN-001", "非法快照名：" + (_save_name_problem(name) or "NAME 必须是字符串"), path="$.name")
        scope = "one"
        target = name
        p = _snap_path(rootp, name)
        if p.is_symlink() or not p.is_file():
            _err("NF-SSN-002", "快照不存在：" + name + "（" + SNAPSHOTS_DIR + "/" + name + ".json）", path=SNAPSHOTS_DIR + "/" + name + ".json")
        item, _doc = _inspect_path(rootp, name, p)
        if expect_digest is not None and item["state"] == "valid" and item["snapshot_digest"] != expect_digest:
            item["state"] = "stale"
            item["valid"] = False
            item["stale"] = True
            item["issues"] = [_issue("expected_digest_mismatch", "$.snapshot_digest", "expected " + expect_digest + " != current " + str(item["snapshot_digest"]))]
        items.append(item)
    else:
        sdir = _snap_dir(rootp)
        if sdir.exists() or sdir.is_symlink():
            if sdir.is_symlink() or not sdir.is_dir():
                _err("NF-SSN-002", "存储路径不是普通目录：" + str(sdir), path=SNAPSHOTS_DIR)
            for p in sorted(sdir.iterdir(), key=lambda x: x.name):
                if not p.name.endswith(".json"):
                    continue
                nm = p.name[:-5]
                if p.is_symlink() or not p.is_file():
                    items.append({
                        "name": nm, "file": p.name, "path": _rel(rootp, p), "state": "corrupt", "valid": False,
                        "stale": False, "issues": [_issue("not_regular_file", "$", "不是普通文件（拒绝跟随符号链接/目录）")],
                        "snapshot_digest": None, "scene_digest": None, "id": None,
                    })
                    continue
                item, _doc = _inspect_path(rootp, nm, p)
                items.append(item)
    states = [it["state"] for it in items]
    if "corrupt" in states:
        state = "corrupt"
    elif "stale" in states:
        state = "stale"
    else:
        state = "valid"
    counts = {"snapshots": len(items), "valid": states.count("valid"), "corrupt": states.count("corrupt"), "stale": states.count("stale")}
    res = {
        "schema": VERIFY_SCHEMA, "scope": scope, "target": target, "state": state,
        "valid": state == "valid", "stale": state == "stale", "counts": counts, "items": items,
        "issues": [iss for it in items for iss in it["issues"]], "checks": list(CHECK_KEYS),
    }
    res["verify_digest"] = digest(res)
    _assert_output("verify", res)
    return res


def show(root: Path | str, name: str, *, expect_digest: str | None = None) -> dict:
    nprob = _save_name_problem(name)
    if nprob:
        _err("NF-SSN-001", "非法快照名：" + nprob, path="$.name")
    if expect_digest is not None and not (isinstance(expect_digest, str) and HEX64_RE.fullmatch(expect_digest)):
        _err("NF-SSN-001", "--expect-digest 必须是 64 位小写 hex", path="$.expect_digest")
    rootp = Path(root)
    p = _snap_path(rootp, name)
    if p.is_symlink() or not p.is_file():
        _err("NF-SSN-002", "快照不存在：" + name + "（" + SNAPSHOTS_DIR + "/" + name + ".json）", path=SNAPSHOTS_DIR + "/" + name + ".json")
    item, doc = _inspect_path(rootp, name, p)
    if item["state"] != "valid" or doc is None:
        report = verify(rootp, name)
        first = item["issues"][0] if item["issues"] else _issue("corrupt", "$", "无法解析快照")
        _err("NF-SSN-003", "快照 " + name + " 已损坏（corrupt）：" + first["code"] + " @ " + first["path"] + " " + first["reason"], result=report)
    if expect_digest is not None and doc["snapshot_digest"] != expect_digest:
        report = verify(rootp, name, expect_digest=expect_digest)
        _err("NF-SSN-004", "快照 " + name + " 已 stale：--expect-digest 与当前 snapshot_digest 不符（零写）", result=report)
    hfiles = _history_files(rootp, name)
    res = {
        "schema": SHOW_SCHEMA, "name": doc["name"], "id": doc["id"], "created_at": doc["created_at"],
        "version": doc["version"], "workspace_id": doc.get("workspace_id"),
        "snapshot_digest": doc["snapshot_digest"], "scene_digest": doc["scene_digest"],
        "summary": _summary(doc, len(hfiles)), "snapshot": doc, "history_files": hfiles,
    }
    res["show_digest"] = digest(res)
    _assert_output("show", res)
    return res


def list_snapshots(root: Path | str) -> dict:
    rootp = Path(root)
    sdir = _snap_dir(rootp)
    snapshots: list[dict] = []
    if sdir.exists() or sdir.is_symlink():
        if sdir.is_symlink() or not sdir.is_dir():
            _err("NF-SSN-002", "存储路径不是普通目录：" + str(sdir), path=SNAPSHOTS_DIR)
        for p in sorted(sdir.iterdir(), key=lambda x: x.name):
            if not p.name.endswith(".json"):
                continue
            nm = p.name[:-5]
            hcount = len(_history_files(rootp, nm)) if _save_name_problem(nm) is None else 0
            item: dict = {
                "name": nm, "file": p.name, "path": _rel(rootp, p), "state": "corrupt", "valid": False,
                "issues": [], "id": None, "created_at": None, "version": None, "workspace_id": None,
                "snapshot_digest": None, "scene_digest": None, "tab_count": None, "panel_count": None,
                "expanded_count": None, "history_count": hcount,
            }
            if p.is_symlink() or not p.is_file():
                item["issues"] = [_issue("not_regular_file", "$", "不是普通文件（拒绝跟随符号链接/目录）")]
                snapshots.append(item)
                continue
            it, doc = _inspect_path(rootp, nm, p)
            if it["state"] == "valid" and doc is not None:
                sc = doc["scene"]
                item.update({
                    "state": "valid", "valid": True, "issues": [], "id": doc["id"], "created_at": doc["created_at"],
                    "version": doc["version"], "workspace_id": doc.get("workspace_id"),
                    "snapshot_digest": doc["snapshot_digest"], "scene_digest": doc["scene_digest"],
                    "tab_count": len(sc["tabs"]), "panel_count": len(sc["panels"]), "expanded_count": len(sc["expanded_nodes"]),
                })
            else:
                item["issues"] = it["issues"]
            snapshots.append(item)
    valid = sum(1 for s in snapshots if s["state"] == "valid")
    corrupt = sorted(s["name"] for s in snapshots if s["state"] == "corrupt")
    res = {
        "schema": LIST_SCHEMA, "root": str(rootp), "snapshots": snapshots, "count": len(snapshots),
        "counts": {"snapshots": len(snapshots), "valid": valid, "corrupt": len(corrupt)},
        "corrupt": corrupt,
    }
    res["list_digest"] = digest(res)
    _assert_output("list", res)
    return res


def render_operation(res: dict) -> str:
    lines = [
        "session-snapshot save name=%s action=%s id=%s written=%s already=%s overwrote=%s" % (
            res["name"], res["action"], res["id"], str(res["written"]).lower(), str(res["already"]).lower(), str(res["overwrote"]).lower()),
        "  tabs=%d selected_total=%d panels=%d expanded=%d" % (res["tab_count"], res["selected_total"], res["panel_count"], res["expanded_count"]),
        "  scene_digest=%s snapshot_digest=%s" % (res["scene_digest"], res["snapshot_digest"]),
        "  path=%s" % res["path"],
    ]
    if res.get("history_archived"):
        lines.append("  history_archived=%s" % res["history_archived"])
    return "\n".join(lines)


def render_restore(res: dict) -> str:
    lines = [
        "session-snapshot restore name=%s requested=%s state=%s restored=%s fallback_used=%s" % (
            res["name"], res["requested"], res["state"], str(res["restored"]).lower(), str(res["fallback_used"]).lower()),
        "  tabs=%d active_tab=%s panels=%d expanded=%d" % (
            len(res["scene"]["tabs"]), res["scene"]["active_tab"], len(res["scene"]["panels"]), len(res["scene"]["expanded_nodes"])),
        "  scene_digest=%s snapshot_digest=%s" % (res["scene_digest"], res["snapshot_digest"]),
    ]
    if res["fallback_used"]:
        lines.append("  fallback_for=%s fallback_source=%s" % (res["fallback_for"], res["fallback_source"]))
    for w in res["warnings"]:
        lines.append("  WARNING: " + w)
    return "\n".join(lines)


def render_show(res: dict) -> str:
    s = res["summary"]
    lines = [
        "session-snapshot show name=%s id=%s state=valid" % (res["name"], res["id"]),
        "  created_at=%s version=%d workspace_id=%s" % (res["created_at"], res["version"], res["workspace_id"]),
        "  tabs=%d selected_total=%d open_panels=%d/%d expanded=%d history=%d" % (
            s["tab_count"], s["selected_total"], s["open_panel_count"], s["panel_count"], s["expanded_count"], s["history_count"]),
        "  scene_digest=%s snapshot_digest=%s" % (res["scene_digest"], res["snapshot_digest"]),
    ]
    for tab in res["snapshot"]["scene"]["tabs"]:
        lines.append("  tab id=%s selected=%d scroll.top=%d active=%s" % (
            tab["id"], len(tab["selected_ids"]), tab["scroll"]["top"], str(tab["id"] == res["snapshot"]["scene"]["active_tab"]).lower()))
    return "\n".join(lines)


def render_list(res: dict) -> str:
    c = res["counts"]
    lines = ["session-snapshot list count=%d valid=%d corrupt=%d" % (res["count"], c["valid"], c["corrupt"])]
    for s in res["snapshots"]:
        if s["state"] == "valid":
            lines.append("  name=%s state=valid tabs=%s selected_total?=%s id=%s snapshot_digest=%s history=%d" % (
                s["name"], s["tab_count"], "yes", s["id"], s["snapshot_digest"], s["history_count"]))
        else:
            codes = ",".join(i["code"] for i in s["issues"][:4])
            lines.append("  name=%s state=corrupt issues=%s" % (s["name"], codes))
    if res["corrupt"]:
        lines.append("  corrupt: " + ", ".join(res["corrupt"]))
    return "\n".join(lines)


def render_verify(res: dict) -> str:
    lines = ["session-snapshot verify scope=%s target=%s state=%s snapshots=%d valid=%d corrupt=%d stale=%d" % (
        res["scope"], res["target"], res["state"], res["counts"]["snapshots"], res["counts"]["valid"], res["counts"]["corrupt"], res["counts"]["stale"])]
    for it in res["items"]:
        codes = ",".join(i["code"] for i in it["issues"][:4])
        lines.append("  name=%s state=%s id=%s%s" % (it["name"], it["state"], it["id"], (" issues=" + codes) if codes else ""))
    return "\n".join(lines)
