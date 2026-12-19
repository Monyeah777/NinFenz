"""V7-74 窗口间拖对象（nf-drag-drop-transfer/1）：跨窗口拖资产/块/槽位到另一窗口对象槽位。

纯 Python 标准库 + canonical/errors。工作区 <root>/drag-drop/workspace.json（canonical+LF）：
- windows 的 objects/assignments；objects registry（asset|block|slot，带内容 digest 与容器 accepts/capacity）；
- transfers 追加式放置记录（before/after 两窗口快照 + state digest + tx_digest）；history 追加式 drop/undo 事件；
- workspace_digest 绑定全文。预览只读零写；drop 合法才移动并写入；冲突需 --confirm --by 具名人类 --reason；
- undo 只恢复该次 placement 影响的目标/成员，若目标已被后来 transfer 改变/占用则拒绝且零写；历史保留；
- verify 复算一切摘要/语义，tamper→NF-DND-003，--digest/--expect-digest 过期→NF-DND-004。
未接 Rust op / capability-registry / MCP / Studio / TUI（如实未做）；不实现真实 GUI/OS 拖拽。"""
from __future__ import annotations

import copy
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, loads_strict
from .errors import AppError

WS_SCHEMA = "nf-dnd-workspace/1"
TX_SCHEMA = "nf-dnd-transfer/1"
STATE_SCHEMA = "nf-dnd-state/1"
OBJ_SCHEMA = "nf-dnd-object/1"
WORKSPACE_REL = "drag-drop/workspace.json"
KINDS = ("asset", "block", "slot")
TARGET_KINDS = ("slot", "block")
MAX_BYTES = 4 * 1024 * 1024
HEX64 = re.compile(r"^[0-9a-f]{64}$")
WIN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,31}$")
ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
TYPE_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
FIELD_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
WS_ID_RE = re.compile(r"^dnd_[a-z0-9_]{1,48}$")
META_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,47}$")
TX_ID_RE = re.compile(r"^dnt_[0-9a-f]{16}$")
BOM = b"\xef\xbb\xbf"
MACHINE_TOKENS = {"ai", "bot", "model", "gpt", "llm", "agent", "machine", "auto", "system",
                  "assistant", "claude", "openai", "chatgpt", "robot", "automation"}
WS_KEYS = {"schema", "id", "created_at", "updated_at", "windows", "objects", "transfers", "history", "workspace_digest"}
WIN_KEYS = {"objects", "assignments"}
OBJ_KEYS = {"kind", "type", "digest", "metadata"}
TX_KEYS = {"schema", "id", "seq", "from_window", "to_window", "source", "target", "conflict",
           "previous_occupant", "confirmed", "confirmation", "before_digest", "after_digest",
           "before", "after", "status", "created_at", "undo", "tx_digest"}
HIST_KEYS = {"seq", "action", "transfer_id", "at", "before_state_digest", "after_state_digest"}
SNAP_KEYS = {"objects", "assignments"}
PAIR_KEYS = {"from_window", "to_window"}
REASON_CODES = ("window_missing", "same_window", "unsupported_type", "source_missing", "source_not_in_window",
                "target_missing", "target_kind_mismatch", "target_not_in_window", "stale_digest")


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
    return AppError("NF-DND-001", message=message)


def _not_found(message: str) -> AppError:
    return AppError("NF-DND-002", message=message)


def _invalid(message: str, result: Any = None) -> AppError:
    return AppError("NF-DND-003", message=message, result=result)


def _stale(message: str, result: Any = None) -> AppError:
    return AppError("NF-DND-004", message=message, result=result)


def _denied(message: str, result: Any = None) -> AppError:
    return AppError("NF-DND-005", message=message, result=result)


def _issue(code: str, message: str, path: str | None = None, kind: str = "integrity") -> dict:
    item: dict[str, Any] = {"code": code, "kind": kind, "message": message}
    if path is not None:
        item["path"] = path
    return item


def state_path(root: Path | str) -> Path:
    return Path(root) / "drag-drop" / "workspace.json"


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
        raise _usage("写入 drag-drop workspace 失败（零写）：" + str(exc)) from exc


def _valid_human(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    v = value.strip()
    if v != value or not v or len(v) > 80 or any(ord(c) < 32 for c in v):
        return False
    tokens = [t for t in re.split(r"[^a-z0-9]+", v.lower()) if t]
    return bool(tokens) and not any(t in MACHINE_TOKENS for t in tokens)


# ---------------------------------------------------------------- 摘要公式
def object_body(ident: str, kind: str, type_: str, metadata: dict, accepts: list | None = None,
                capacity: int | None = None) -> dict:
    body: dict[str, Any] = {"schema": OBJ_SCHEMA, "id": ident, "kind": kind, "type": type_, "metadata": metadata}
    if accepts is not None:
        body["accepts"] = accepts
    if capacity is not None:
        body["capacity"] = capacity
    return body


def object_digest(obj: dict, ident: str | None = None) -> str:
    return digest(object_body(ident or "", obj.get("kind"), obj.get("type"), obj.get("metadata"),
                              obj.get("accepts"), obj.get("capacity")))


def state_digest(windows: dict, objects: dict) -> str:
    return digest({"schema": STATE_SCHEMA, "windows": windows, "objects": objects})


def tx_id_for(seq: int, from_window: str, to_window: str, source: dict, target: dict,
              before_digest: str, after_digest: str, created_at: str) -> str:
    return "dnt_" + digest({"schema": "nf-dnd-transfer-id/1", "seq": seq, "from_window": from_window,
                            "to_window": to_window, "source": {"id": source.get("id"), "digest": source.get("digest")},
                            "target": {"object": target.get("object"), "field": target.get("field")},
                            "before_digest": before_digest, "after_digest": after_digest,
                            "created_at": created_at})[:16]


def target_key(object_id: str, field: str = "slot") -> str:
    return object_id if field == "slot" else object_id + "#" + field


def _is_container(obj: Any) -> bool:
    return isinstance(obj, dict) and obj.get("kind") in TARGET_KINDS and isinstance(obj.get("accepts"), list) \
        and len(obj.get("accepts") or []) > 0


# ---------------------------------------------------------------- 校验
def _check_metadata(meta: Any, path: str, issues: list[dict]) -> None:
    if not isinstance(meta, dict) or len(meta) > 32:
        issues.append(_issue("object_metadata_invalid", "metadata 必须为 <=32 键的对象", path))
        return
    for k, v in meta.items():
        if not isinstance(k, str) or not META_KEY_RE.match(k):
            issues.append(_issue("object_metadata_invalid", "metadata 键非法", path))
            continue
        if isinstance(v, str):
            if len(v) > 2000 or "\r" in v or "\x00" in v:
                issues.append(_issue("object_metadata_invalid", "metadata 字符串值超长或含 CR/NUL", path + "/" + k))
        elif v is not None and not isinstance(v, (bool, int)):
            issues.append(_issue("object_metadata_invalid", "metadata 值只允许 string|int|bool|null", path + "/" + k))


def _check_objects(objects: Any, issues: list[dict]) -> None:
    if not isinstance(objects, dict) or not objects or len(objects) > 64:
        issues.append(_issue("objects_invalid", "objects 必须为 1..64 项的注册表对象", "/objects"))
        return
    for ident, obj in objects.items():
        path = "/objects/" + str(ident)
        if not isinstance(ident, str) or not ID_RE.match(ident):
            issues.append(_issue("object_id_invalid", "对象 id 非法", path))
            continue
        if not isinstance(obj, dict):
            issues.append(_issue("object_shape_invalid", "对象必须为 JSON 对象", path))
            continue
        allowed = OBJ_KEYS | {"accepts", "capacity"}
        if not (OBJ_KEYS <= set(obj)) or not (set(obj) <= allowed):
            issues.append(_issue("object_shape_invalid", "对象字段必须为 kind/type/digest/metadata 及可选 accepts/capacity", path))
            continue
        if obj.get("kind") not in KINDS:
            issues.append(_issue("object_kind_invalid", "对象 kind 必须为 asset|block|slot", path + "/kind"))
        if not isinstance(obj.get("type"), str) or not TYPE_RE.match(obj["type"]):
            issues.append(_issue("object_type_invalid", "对象 type 非法", path + "/type"))
        if not _is_hex64(obj.get("digest")):
            issues.append(_issue("object_digest_invalid", "对象 digest 必须为 64 位小写 hex", path + "/digest"))
        _check_metadata(obj.get("metadata"), path + "/metadata", issues)
        accepts = obj.get("accepts")
        if accepts is not None:
            if obj.get("kind") == "asset":
                issues.append(_issue("object_accepts_invalid", "asset 不能声明 accepts（不能作容器）", path + "/accepts"))
            if not isinstance(accepts, list) or not (1 <= len(accepts) <= 16) or \
                    any(not isinstance(a, str) or not TYPE_RE.match(a) for a in accepts) or len(set(accepts)) != len(accepts):
                issues.append(_issue("object_accepts_invalid", "accepts 必须为 1..16 个唯一 type token", path + "/accepts"))
        elif obj.get("kind") == "slot":
            issues.append(_issue("object_accepts_invalid", "slot 必须声明 accepts", path + "/accepts"))
        cap = obj.get("capacity")
        if cap is not None:
            if "accepts" not in obj:
                issues.append(_issue("object_capacity_invalid", "capacity 只允许出现在容器(有 accepts)", path + "/capacity"))
            if not isinstance(cap, int) or isinstance(cap, bool) or cap != 1:
                issues.append(_issue("object_capacity_invalid", "本版本槽位 capacity 只支持 1（单占位；不做多容量）", path + "/capacity"))
        if isinstance(obj.get("digest"), str) and _is_hex64(obj.get("digest")) and isinstance(obj.get("type"), str) \
                and obj.get("kind") in KINDS and isinstance(obj.get("metadata"), dict):
            if object_digest(obj, ident) != obj["digest"]:
                issues.append(_issue("object_digest_mismatch", "对象内容 digest 与 kind/type/metadata/accepts/capacity 复算不符", path + "/digest"))


def _parse_key(key: Any) -> tuple[str, str] | None:
    if not isinstance(key, str) or not key or len(key) > 100:
        return None
    if "#" in key:
        parts = key.split("#")
        if len(parts) != 2:
            return None
        obj, field = parts
    else:
        obj, field = key, "slot"
    if not ID_RE.match(obj) or not FIELD_RE.match(field) or target_key(obj, field) != key:
        return None
    return obj, field


def _check_window_body(win: Any, objects: dict, path: str, issues: list[dict]) -> dict[str, str]:
    """返回 member->window 映射；校验单个窗口的 objects/assignments。"""
    owned: dict[str, str] = {}
    if not isinstance(win, dict) or set(win) != WIN_KEYS:
        issues.append(_issue("window_shape_invalid", "窗口字段必须为 objects/assignments", path))
        return owned
    objs = win.get("objects")
    assigns = win.get("assignments")
    if not isinstance(objs, list) or len(objs) > 64 or any(not isinstance(x, str) for x in objs):
        issues.append(_issue("window_objects_invalid", "窗口 objects 必须为 id 数组", path + "/objects"))
        return owned
    if len(set(objs)) != len(objs):
        issues.append(_issue("window_objects_invalid", "窗口 objects 有重复成员", path + "/objects"))
    for x in objs:
        if x not in objects:
            issues.append(_issue("window_member_missing", "窗口成员不在对象注册表：" + str(x), path + "/objects"))
    if not isinstance(assigns, dict):
        issues.append(_issue("assignments_invalid", "assignments 必须为对象", path + "/assignments"))
        return owned
    occupants: set[str] = set()
    for key, val in assigns.items():
        kp = _parse_key(key)
        if kp is None:
            issues.append(_issue("assignment_key_invalid", "assignment 键必须为 TARGET 或 TARGET#field", path + "/assignments"))
            continue
        target_id, field = kp
        tgt = objects.get(target_id)
        if tgt is None:
            issues.append(_issue("assignment_target_missing", "assignment 目标对象不存在：" + target_id, path + "/assignments/" + key))
        else:
            if not _is_container(tgt):
                issues.append(_issue("assignment_target_not_container", "assignment 目标不是容器（slot/block+accepts）：" + target_id, path + "/assignments/" + key))
            if target_id not in objs:
                issues.append(_issue("assignment_target_not_in_window", "assignment 目标不在该窗口：" + target_id, path + "/assignments/" + key))
        if val is not None:
            if not isinstance(val, str) or val not in objects:
                issues.append(_issue("assignment_occupant_missing", "assignment 占位对象不存在", path + "/assignments/" + key))
            elif val not in objs:
                issues.append(_issue("assignment_occupant_not_in_window", "assignment 占位对象不在该窗口 objects：" + val, path + "/assignments/" + key))
            elif val in occupants:
                issues.append(_issue("assignment_duplicate_occupant", "同一对象在窗口内被多个 assignment 占用：" + val, path + "/assignments/" + key))
            else:
                occupants.add(val)
    for x in objs:
        if x in objects:
            owned.setdefault(x, path)
    return owned


def _check_snapshot(snap: Any, objects: dict, path: str, issues: list[dict]) -> None:
    if not isinstance(snap, dict) or set(snap) != SNAP_KEYS:
        issues.append(_issue("snapshot_invalid", "快照字段必须为 objects/assignments", path))
        return
    _check_window_body(snap, objects, path, issues)


def _check_confirmation(tx: dict, path: str, issues: list[dict]) -> None:
    confirmed = tx.get("confirmed")
    conf = tx.get("confirmation")
    if not isinstance(confirmed, bool):
        issues.append(_issue("confirmation_invalid", "confirmed 必须为布尔", path + "/confirmed"))
        return
    if conf is None:
        if confirmed:
            issues.append(_issue("confirmation_invalid", "confirmed=true 必须有 confirmation{by,reason,at}", path + "/confirmation"))
        return
    if not confirmed:
        issues.append(_issue("confirmation_invalid", "confirmed=false 时 confirmation 必须为 null", path + "/confirmation"))
    if not isinstance(conf, dict) or set(conf) != {"by", "reason", "at"}:
        issues.append(_issue("confirmation_invalid", "confirmation 字段必须为 by/reason/at", path + "/confirmation"))
        return
    if not _valid_human(conf.get("by")):
        issues.append(_issue("confirmation_invalid", "confirmation.by 必须为具名人类（机器/模型样 token 被拒）", path + "/confirmation/by"))
    reason = conf.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500 or "\r" in reason or "\x00" in reason:
        issues.append(_issue("confirmation_invalid", "confirmation.reason 必须非空 <=500 且无 CR/NUL", path + "/confirmation/reason"))
    if not _valid_at(conf.get("at")):
        issues.append(_issue("confirmation_invalid", "confirmation.at 必须为带时区 ISO8601", path + "/confirmation/at"))
    if tx.get("conflict") is True and not confirmed:
        issues.append(_issue("confirmation_invalid", "冲突覆盖的 transfer 必须 confirmed=true", path + "/confirmed"))
    if tx.get("conflict") is True and conf == tx.get("confirmation") and conf.get("at") != tx.get("created_at"):
        issues.append(_issue("confirmation_invalid", "confirmation.at 必须等于 transfer.created_at", path + "/confirmation/at"))


def _apply_move(before: dict, source_id: str, source_kind: str, key: str, target_id: str,
                previous_occupant: str | None) -> dict:
    after = copy.deepcopy(before)
    fw = after["from_window"]
    tw = after["to_window"]
    if source_id in fw["objects"]:
        fw["objects"].remove(source_id)
    for k in [k for k, v in fw["assignments"].items() if v == source_id]:
        del fw["assignments"][k]
    if source_id not in tw["objects"]:
        tw["objects"].append(source_id)
    tw["assignments"][key] = source_id
    return after


def _check_transfer(tx: Any, idx: int, objects: dict, issues: list[dict]) -> None:
    path = "/transfers/" + str(idx)
    if not isinstance(tx, dict) or set(tx) != TX_KEYS:
        issues.append(_issue("transfer_shape_invalid", "transfer 字段集合不符 closed schema", path))
        return
    if tx.get("schema") != TX_SCHEMA:
        issues.append(_issue("transfer_schema_invalid", "transfer.schema 必须为 nf-dnd-transfer/1", path + "/schema"))
    tid = tx.get("id")
    if not isinstance(tid, str) or not TX_ID_RE.match(tid):
        issues.append(_issue("transfer_id_invalid", "transfer.id 必须为 dnt_<16hex>", path + "/id"))
    if tx.get("seq") != idx + 1 or isinstance(tx.get("seq"), bool):
        issues.append(_issue("transfer_seq_invalid", "transfer.seq 必须等于数组下标+1", path + "/seq"))
    fw_name, tw_name = tx.get("from_window"), tx.get("to_window")
    if not isinstance(fw_name, str) or not WIN_RE.match(fw_name) or not isinstance(tw_name, str) or not WIN_RE.match(tw_name):
        issues.append(_issue("transfer_window_invalid", "transfer 窗口名非法", path))
        return
    if fw_name == tw_name:
        issues.append(_issue("transfer_same_window", "transfer 不能是同窗", path))
    src = tx.get("source")
    if not isinstance(src, dict) or set(src) != {"kind", "id", "type", "digest"}:
        issues.append(_issue("transfer_source_invalid", "transfer.source 字段必须为 kind/id/type/digest", path + "/source"))
        return
    if src.get("kind") not in KINDS or not isinstance(src.get("id"), str) or not ID_RE.match(src["id"]) \
            or not isinstance(src.get("type"), str) or not TYPE_RE.match(src["type"]) or not _is_hex64(src.get("digest")):
        issues.append(_issue("transfer_source_invalid", "transfer.source 形状非法", path + "/source"))
    obj = objects.get(src.get("id"))
    if obj is None:
        issues.append(_issue("source_missing", "transfer.source 不在对象注册表", path + "/source/id"))
    else:
        if src.get("digest") != obj.get("digest") or src.get("kind") != obj.get("kind") or src.get("type") != obj.get("type"):
            issues.append(_issue("source_digest_mismatch", "transfer.source 与注册表对象 kind/type/digest 不符", path + "/source"))
    tgt = tx.get("target")
    TK = {"object", "kind", "field", "accepts", "capacity"}
    if not isinstance(tgt, dict) or set(tgt) != TK:
        issues.append(_issue("transfer_target_invalid", "transfer.target 字段必须为 object/kind/field/accepts/capacity", path + "/target"))
        return
    tobj = objects.get(tgt.get("object"))
    if not isinstance(tgt.get("object"), str) or tobj is None:
        issues.append(_issue("target_missing", "transfer.target.object 不在注册表", path + "/target/object"))
    else:
        if not _is_container(tobj) or tobj.get("kind") != tgt.get("kind") or tobj.get("accepts") != tgt.get("accepts") \
                or tobj.get("capacity", 1) != tgt.get("capacity") or not isinstance(tgt.get("field"), str) \
                or not FIELD_RE.match(tgt["field"]):
            issues.append(_issue("target_descriptor_invalid", "transfer.target 与注册表容器/accepts/capacity/field 不符", path + "/target"))
        if src.get("type") not in (tgt.get("accepts") or []):
            issues.append(_issue("transfer_type_unsupported", "transfer.source.type 不被 target.accepts 接受", path + "/target/accepts"))
    key = target_key(tgt.get("object"), tgt.get("field")) if isinstance(tgt.get("object"), str) and isinstance(tgt.get("field"), str) else None
    if tx.get("conflict") is not True and tx.get("conflict") is not False:
        issues.append(_issue("transfer_conflict_invalid", "conflict 必须为布尔", path + "/conflict"))
    prev = tx.get("previous_occupant")
    if prev is not None and (not isinstance(prev, str) or prev not in objects):
        issues.append(_issue("previous_occupant_invalid", "previous_occupant 必须为 null 或注册表对象 id", path + "/previous_occupant"))
    if tx.get("conflict") is True and prev is None:
        issues.append(_issue("conflict_previous_missing", "conflict=true 必须记录 previous_occupant", path + "/previous_occupant"))
    if tx.get("conflict") is False and prev is not None:
        issues.append(_issue("conflict_previous_unexpected", "conflict=false 时 previous_occupant 必须为 null", path + "/previous_occupant"))
    _check_confirmation(tx, path, issues)
    before, after = tx.get("before"), tx.get("after")
    if not isinstance(before, dict) or set(before) != PAIR_KEYS:
        issues.append(_issue("transfer_before_invalid", "before 必须为 {from_window,to_window} 快照", path + "/before"))
        return
    if not isinstance(after, dict) or set(after) != PAIR_KEYS:
        issues.append(_issue("transfer_after_invalid", "after 必须为 {from_window,to_window} 快照", path + "/after"))
        return
    _check_snapshot(before.get("from_window"), objects, path + "/before/from_window", issues)
    _check_snapshot(before.get("to_window"), objects, path + "/before/to_window", issues)
    _check_snapshot(after.get("from_window"), objects, path + "/after/from_window", issues)
    _check_snapshot(after.get("to_window"), objects, path + "/after/to_window", issues)
    bfw, btw = before.get("from_window"), before.get("to_window")
    if isinstance(bfw, dict) and isinstance(btw, dict) and isinstance(bfw.get("objects"), list) and isinstance(btw.get("objects"), list):
        if src.get("id") not in bfw.get("objects", []):
            issues.append(_issue("transfer_source_not_in_from", "before.from_window 不包含 source（拖放前源须在源窗口）", path + "/before/from_window/objects"))
        if src.get("id") in btw.get("objects", []):
            issues.append(_issue("transfer_source_already_in_to", "before.to_window 已包含 source", path + "/before/to_window/objects"))
        actual_prev = (btw.get("assignments") or {}).get(key) if key else None
        if actual_prev != prev:
            issues.append(_issue("previous_occupant_mismatch", "previous_occupant 与 before.to_window 目标槽当前占位不符", path + "/previous_occupant"))
    # before/after 摘要（用当前 objects 注册表）
    if isinstance(fw_name, str) and isinstance(tw_name, str):
        derived_before_digest = None
        derived_after_digest = None
        try:
            wb = copy.deepcopy(before)
            wa = copy.deepcopy(after)
            wb_d = {"schema": WS_SCHEMA, "windows": {fw_name: wb["from_window"], tw_name: wb["to_window"]}}
            wa_d = {"schema": WS_SCHEMA, "windows": {fw_name: wa["from_window"], tw_name: wa["to_window"]}}
            # state digest 只覆盖 windows+objects，构造临时 windows 映射
            b_windows = {fw_name: wb["from_window"], tw_name: wb["to_window"]}
            a_windows = {fw_name: wa["from_window"], tw_name: wa["to_window"]}
            derived_before_digest = state_digest(b_windows, objects)
            derived_after_digest = state_digest(a_windows, objects)
        except Exception:
            pass
        if tx.get("before_digest") != derived_before_digest:
            issues.append(_issue("before_digest_mismatch", "before_digest 与 before 快照/注册表复算不符", path + "/before_digest"))
        if tx.get("after_digest") != derived_after_digest:
            issues.append(_issue("after_digest_mismatch", "after_digest 与 after 快照/注册表复算不符", path + "/after_digest"))
        if key and isinstance(bfw.get("objects"), list) and isinstance(bfw.get("assignments"), dict) \
                and isinstance(btw.get("objects"), list) and isinstance(btw.get("assignments"), dict):
            expected = _apply_move(before, src.get("id", ""), src.get("kind", ""), key, tgt.get("object", ""), prev)
            if expected != after:
                issues.append(_issue("after_snapshot_mismatch", "after 快照不等于 before 按 source/target/prev 执行移动后的精确结果", path + "/after"))
    # id / tx_digest
    try:
        if _is_hex64(tx.get("before_digest")) and _is_hex64(tx.get("after_digest")) and isinstance(tx.get("created_at"), str) \
                and isinstance(src.get("id"), str) and isinstance(tgt.get("object"), str):
            exp_id = tx_id_for(tx.get("seq"), fw_name, tw_name, src, tgt, tx["before_digest"], tx["after_digest"], tx["created_at"])
            if tid != exp_id:
                issues.append(_issue("transfer_id_mismatch", "transfer.id 与公式复算不符", path + "/id"))
    except Exception:
        issues.append(_issue("transfer_id_mismatch", "transfer.id 无法复算", path + "/id"))
    if _is_hex64(tx.get("tx_digest")):
        if digest({k: v for k, v in tx.items() if k != "tx_digest"}) != tx["tx_digest"]:
            issues.append(_issue("tx_digest_mismatch", "tx_digest 与 transfer 全文复算不符", path + "/tx_digest"))
    else:
        issues.append(_issue("tx_digest_invalid", "tx_digest 必须为 hex64", path + "/tx_digest"))
    if not _valid_at(tx.get("created_at")):
        issues.append(_issue("transfer_created_at_invalid", "transfer.created_at 非法", path + "/created_at"))
    status, undo = tx.get("status"), tx.get("undo")
    if status not in ("committed", "undone"):
        issues.append(_issue("transfer_status_invalid", "transfer.status 必须为 committed|undone", path + "/status"))
    if status == "committed":
        if undo is not None:
            issues.append(_issue("transfer_undo_invalid", "committed transfer 的 undo 必须为 null", path + "/undo"))
    elif status == "undone":
        UK = {"at", "before_state_digest", "after_state_digest"}
        if not isinstance(undo, dict) or not (UK <= set(undo)) or not (set(undo) <= UK | {"by", "reason"}):
            issues.append(_issue("transfer_undo_invalid", "undone transfer 必须有 undo{at,before_state_digest,after_state_digest}", path + "/undo"))
        else:
            if not _valid_at(undo.get("at")):
                issues.append(_issue("transfer_undo_invalid", "undo.at 非法", path + "/undo/at"))
            if not _is_hex64(undo.get("before_state_digest")) or not _is_hex64(undo.get("after_state_digest")):
                issues.append(_issue("transfer_undo_invalid", "undo 状态 digest 必须为 hex64", path + "/undo"))
            if "by" in undo and not _valid_human(undo.get("by")):
                issues.append(_issue("transfer_undo_invalid", "undo.by 非法", path + "/undo/by"))


def _check_history(doc: dict, issues: list[dict]) -> None:
    history = doc.get("history")
    transfers = doc.get("transfers")
    windows = doc.get("windows")
    objects = doc.get("objects")
    if not isinstance(history, list) or len(history) > 200:
        issues.append(_issue("history_invalid", "history 必须为 <=200 条的数组", "/history"))
        return
    tx_by_id = {t.get("id"): (i, t) for i, t in enumerate(transfers) if isinstance(t, dict)}
    drop_seen: dict[str, int] = {}
    undo_seen: dict[str, int] = {}
    last_after = None
    for i, entry in enumerate(history):
        path = "/history/" + str(i)
        if not isinstance(entry, dict) or set(entry) != HIST_KEYS:
            issues.append(_issue("history_entry_invalid", "history 条目字段集合不符", path))
            continue
        if entry.get("seq") != i + 1 or isinstance(entry.get("seq"), bool):
            issues.append(_issue("history_seq_invalid", "history.seq 必须从 1 连续", path + "/seq"))
        if not _valid_at(entry.get("at")):
            issues.append(_issue("history_entry_invalid", "history.at 非法", path + "/at"))
        tid = entry.get("transfer_id")
        found = tx_by_id.get(tid)
        if found is None:
            issues.append(_issue("history_transfer_missing", "history 引用的 transfer 不存在", path + "/transfer_id"))
            continue
        ti, tx = found
        action = entry.get("action")
        if action == "drop":
            if tid in drop_seen:
                issues.append(_issue("history_duplicate_drop", "同一 transfer 有多个 drop 历史条目", path))
            drop_seen[tid] = i
            if entry.get("before_state_digest") != tx.get("before_digest") or entry.get("after_state_digest") != tx.get("after_digest"):
                issues.append(_issue("history_digest_mismatch", "drop 历史状态 digest 与 transfer before/after 不符", path))
            if entry.get("at") != tx.get("created_at"):
                issues.append(_issue("history_at_mismatch", "drop 历史 at 与 transfer.created_at 不符", path))
        elif action == "undo":
            if tid in undo_seen:
                issues.append(_issue("history_duplicate_undo", "同一 transfer 有多个 undo 历史条目", path))
            undo_seen[tid] = i
            undo = tx.get("undo") if isinstance(tx.get("undo"), dict) else {}
            if tx.get("status") != "undone" or entry.get("at") != undo.get("at") \
                    or entry.get("before_state_digest") != undo.get("before_state_digest") \
                    or entry.get("after_state_digest") != undo.get("after_state_digest"):
                issues.append(_issue("history_undo_mismatch", "undo 历史条目与 transfer.undo 不符或 transfer 非 undone", path))
            if tid not in drop_seen:
                issues.append(_issue("history_order_invalid", "undo 历史出现在该 transfer 的 drop 之前", path))
        else:
            issues.append(_issue("history_entry_invalid", "history.action 必须为 drop|undo", path + "/action"))
        last_after = entry.get("after_state_digest")
    # 每个 transfer 恰好一个 drop 条目，顺序与 transfer 数组一致
    drop_order = [entry.get("transfer_id") for entry in history if isinstance(entry, dict) and entry.get("action") == "drop"]
    expected_order = [t.get("id") for t in transfers if isinstance(t, dict)]
    if drop_order != expected_order:
        issues.append(_issue("history_drop_order_mismatch", "drop 历史必须按 transfer.seq 顺序各出现一次", "/history"))
    for tid, (i, tx) in tx_by_id.items():
        if tid not in drop_seen:
            issues.append(_issue("history_drop_missing", "transfer 缺少 drop 历史条目", "/transfers/" + str(i)))
        if tx.get("status") == "undone" and tid not in undo_seen:
            issues.append(_issue("history_undo_missing", "undone transfer 缺少 undo 历史条目", "/transfers/" + str(i)))
        if tx.get("status") == "committed" and tid in undo_seen:
            issues.append(_issue("history_undo_unexpected", "committed transfer 却有 undo 历史条目", "/transfers/" + str(i)))
    try:
        current = state_digest(windows, objects)
    except Exception:
        current = None
    if history and last_after != current:
        issues.append(_issue("history_tail_mismatch", "history 末条 after_state_digest 不等于当前 workspace state_digest", "/history"))
    if not history and transfers:
        issues.append(_issue("history_missing", "transfers 非空但 history 为空", "/history"))
    if history and isinstance(history[-1], dict) and doc.get("updated_at") != history[-1].get("at"):
        issues.append(_issue("updated_at_mismatch", "workspace.updated_at 必须等于末条 history.at", "/updated_at"))
    if not history and doc.get("updated_at") != doc.get("created_at"):
        issues.append(_issue("updated_at_mismatch", "无历史时 workspace.updated_at 必须等于 created_at", "/updated_at"))


def validate_workspace(doc: Any) -> list[dict]:
    """复算并返回全部 integrity issues（空 = 完整）。"""
    issues: list[dict] = []
    if not isinstance(doc, dict):
        return [_issue("workspace_shape_invalid", "workspace 顶层必须为对象")]
    if set(doc) != WS_KEYS:
        issues.append(_issue("workspace_shape_invalid", "workspace 字段集合不符 closed schema"))
        return issues
    if doc.get("schema") != WS_SCHEMA:
        issues.append(_issue("workspace_schema_invalid", "workspace.schema 必须为 nf-dnd-workspace/1", "/schema"))
    if not isinstance(doc.get("id"), str) or not WS_ID_RE.match(doc["id"]):
        issues.append(_issue("workspace_id_invalid", "workspace.id 必须为 dnd_<安全名>", "/id"))
    if not _valid_at(doc.get("created_at")):
        issues.append(_issue("workspace_time_invalid", "created_at 非法", "/created_at"))
    if not _valid_at(doc.get("updated_at")):
        issues.append(_issue("workspace_time_invalid", "updated_at 非法", "/updated_at"))
    objects = doc.get("objects")
    _check_objects(objects, issues)
    if not isinstance(objects, dict):
        return issues
    windows = doc.get("windows")
    if not isinstance(windows, dict) or not (1 <= len(windows) <= 16):
        issues.append(_issue("windows_invalid", "windows 必须为 1..16 个窗口的映射", "/windows"))
    else:
        owners: dict[str, str] = {}
        for name, win in windows.items():
            path = "/windows/" + str(name)
            if not isinstance(name, str) or not WIN_RE.match(name):
                issues.append(_issue("window_name_invalid", "窗口名非法", path))
                continue
            owned = _check_window_body(win, objects, path, issues)
            for member in owned:
                if member in owners:
                    issues.append(_issue("window_membership_duplicate", "对象同时属于多个窗口：" + member, path + "/objects"))
                owners[member] = name
    transfers = doc.get("transfers")
    if not isinstance(transfers, list) or len(transfers) > 100:
        issues.append(_issue("transfers_invalid", "transfers 必须为 <=100 条的数组", "/transfers"))
    else:
        for i, tx in enumerate(transfers):
            _check_transfer(tx, i, objects, issues)
        _check_history(doc, issues)
    if not _is_hex64(doc.get("workspace_digest")):
        issues.append(_issue("workspace_digest_invalid", "workspace_digest 必须为 hex64", "/workspace_digest"))
    elif digest({k: v for k, v in doc.items() if k != "workspace_digest"}) != doc["workspace_digest"]:
        issues.append(_issue("workspace_digest_mismatch", "workspace_digest 与 workspace 全文复算不符（被篡改）", "/workspace_digest"))
    return issues


def _read_workspace_doc(root: Path | str | None) -> tuple[Path, bytes, Any]:
    if root is None:
        raise _usage("需要 --root 或 NFSTUDIO_HOME/默认数据根")
    sp = state_path(root)
    if not sp.exists():
        raise _not_found("drag-drop workspace 不存在：" + str(sp) + "；先运行 nf drag-drop init --from FILE")
    if sp.is_symlink() or not sp.is_file():
        raise _invalid("drag-drop workspace 不是普通文件：" + str(sp))
    try:
        raw = sp.read_bytes()
    except OSError as exc:
        raise _invalid("drag-drop workspace 不可读：" + str(exc)) from exc
    if len(raw) > MAX_BYTES:
        raise _invalid("drag-drop workspace 超过 4MiB")
    if raw.startswith(BOM):
        raise _invalid("drag-drop workspace 带 BOM")
    if b"\r" in raw:
        raise _invalid("drag-drop workspace 必须使用 LF 换行")
    try:
        doc = loads_strict(raw)
    except Exception as exc:
        raise _invalid("drag-drop workspace 不是合法严格 JSON：" + str(exc)[:200]) from exc
    for issue in validate_workspace(doc):
        raise _invalid("drag-drop workspace invalid：" + issue["message"], result=None)
    return sp, raw, doc


def load_workspace(root: Path | str | None) -> dict:
    return _read_workspace_doc(root)[2]


def _verify_report(doc: Any, raw_ok: bool, issues: list[dict], scope: str, target: Any) -> dict:
    invalid = [i for i in issues if i.get("kind") != "stale"]
    stale = [i for i in issues if i.get("kind") == "stale"]
    state = "invalid" if invalid else ("stale" if stale else "current")
    counts = {"objects": 0, "windows": 0, "transfers": 0, "undone": 0,
              "issues": len(issues), "invalid": len(invalid), "stale": len(stale)}
    ws_digest = None
    st_digest = None
    if isinstance(doc, dict):
        if isinstance(doc.get("objects"), dict):
            counts["objects"] = len(doc["objects"])
        if isinstance(doc.get("windows"), dict):
            counts["windows"] = len(doc["windows"])
        if isinstance(doc.get("transfers"), list):
            counts["transfers"] = len(doc["transfers"])
            counts["undone"] = sum(1 for t in doc["transfers"] if isinstance(t, dict) and t.get("status") == "undone")
        ws_digest = doc.get("workspace_digest") if _is_hex64(doc.get("workspace_digest")) else None
        try:
            st_digest = state_digest(doc.get("windows"), doc.get("objects"))
        except Exception:
            st_digest = None
    rec: dict[str, Any] = {
        "schema": "nf-dnd-verify/1", "state": state, "verified": state == "current",
        "scope": scope, "target": target, "counts": counts, "issues": issues,
        "workspace_digest": ws_digest, "state_digest": st_digest,
    }
    rec["verify_digest"] = digest(rec)
    return rec


def verify(*, root: Path | str | None = None, tx_id: str | None = None, expect_digest: str | None = None) -> dict:
    """只读 fail-closed 验证；invalid→NF-DND-003，stale→NF-DND-004（result 为完整报告）。"""
    if expect_digest is not None and not _is_hex64(expect_digest):
        raise _usage("--expect-digest 必须为 64 位小写 hex")
    if tx_id is not None and not (isinstance(tx_id, str) and TX_ID_RE.match(tx_id)):
        raise _usage("TX 必须为 dnt_<16hex>")
    scope = "transfer" if tx_id else "workspace"
    target = tx_id
    if root is None:
        raise _usage("verify 需要 --root 或默认数据根")
    sp = state_path(root)
    if not sp.exists():
        raise _not_found("drag-drop workspace 不存在：" + str(sp))
    if sp.is_symlink() or not sp.is_file():
        raise _invalid("drag-drop workspace 不是普通文件：" + str(sp))
    try:
        raw = sp.read_bytes()
    except OSError as exc:
        raise _invalid("drag-drop workspace 不可读：" + str(exc)) from exc
    doc: Any = None
    issues: list[dict] = []
    if len(raw) > MAX_BYTES:
        issues.append(_issue("workspace_too_large", "drag-drop workspace 超过 4MiB"))
    elif raw.startswith(BOM):
        issues.append(_issue("workspace_bom", "drag-drop workspace 带 BOM"))
    elif b"\r" in raw:
        issues.append(_issue("workspace_crlf", "drag-drop workspace 必须使用 LF 换行"))
    else:
        try:
            doc = loads_strict(raw)
        except Exception as exc:
            issues.append(_issue("workspace_bad_json", "drag-drop workspace 不是合法严格 JSON：" + str(exc)[:160]))
        if doc is not None:
            issues.extend(validate_workspace(doc))
    target_tx = None
    if tx_id and isinstance(doc, dict) and isinstance(doc.get("transfers"), list):
        target_tx = next((t for t in doc["transfers"] if isinstance(t, dict) and t.get("id") == tx_id), None)
    if tx_id and target_tx is None and not issues:
        raise _not_found("verify 未找到 transfer：" + tx_id)
    actual_digest = None
    if target_tx is not None and _is_hex64(target_tx.get("tx_digest")):
        actual_digest = target_tx["tx_digest"]
    elif not tx_id and isinstance(doc, dict) and _is_hex64(doc.get("workspace_digest")):
        actual_digest = doc["workspace_digest"]
    if expect_digest is not None and actual_digest != expect_digest:
        issues.append(_issue("expected_digest_mismatch", "--expect-digest 与当前 " + ("tx_digest" if tx_id else "workspace_digest") + " 不符（旧摘要 stale）", None, "stale"))
    rec = _verify_report(doc, True, issues, scope, target)
    if rec["state"] == "invalid":
        raise _invalid("drag-drop verify invalid（被篡改/损坏 fail-closed）：" + issues[0]["message"], result=rec)
    if rec["state"] == "stale":
        raise _stale("drag-drop stale：--expect-digest 与当前摘要不符（零写）", result=rec)
    return rec


# ---------------------------------------------------------------- 预览
def parse_object_ref(ref: Any) -> tuple[str, str] | None:
    if not isinstance(ref, str) or ":" not in ref:
        return None
    kind, ident = ref.split(":", 1)
    if not kind or not ID_RE.match(kind) or not ident or not ID_RE.match(ident):
        return None
    return kind, ident


def _build_preview(doc: dict, from_window: str, source_kind: str, source_id: str, to_window: str,
                   target_id: str, field: str, digest_hex: str | None) -> dict:
    objects = doc["objects"]
    windows = doc["windows"]
    reasons: list[dict[str, str]] = []

    def reason(code: str, message: str) -> None:
        reasons.append({"code": code, "message": message})

    for label, name in (("from_window", from_window), ("to_window", to_window)):
        if name not in windows:
            reason("window_missing", f"{label} 窗口 {name!r} 不存在于 workspace")
    if from_window == to_window:
        reason("same_window", f"源与目标是同一窗口 {from_window}；窗口间拖对象要求 from_window != to_window")
    src_obj = objects.get(source_id)
    src_type = src_obj.get("type") if isinstance(src_obj, dict) else None
    src_digest = src_obj.get("digest") if isinstance(src_obj, dict) else None
    if source_kind not in KINDS:
        reason("unsupported_type", f"源对象 kind {source_kind!r} 不支持；仅 asset|block|slot")
    elif src_obj is None:
        reason("source_missing", f"源对象 {source_kind}:{source_id} 不在对象注册表")
    else:
        if src_obj.get("kind") != source_kind:
            reason("source_missing", f"源对象 {source_id} 的注册 kind 是 {src_obj.get('kind')}，与请求的 {source_kind} 不符")
        if from_window in windows and source_id not in windows[from_window]["objects"]:
            reason("source_not_in_window", f"源对象 {source_id} 不在 from_window {from_window} 中")
        if digest_hex is not None and digest_hex != src_digest:
            reason("stale_digest", f"源对象摘要过期/不符：请求 {digest_hex[:12]}… != 当前注册表 {str(src_digest)[:12]}…；请重新 preview")
    tgt_obj = objects.get(target_id)
    tgt_container = _is_container(tgt_obj)
    if tgt_obj is None:
        reason("target_missing", f"目标对象 {target_id!r} 不在对象注册表")
    elif not tgt_container:
        reason("target_kind_mismatch", f"目标对象 {target_id} 不是可落位容器（需要 kind slot/block 且声明 accepts；实际 kind={tgt_obj.get('kind')}）")
    elif to_window in windows and target_id not in windows[to_window]["objects"]:
        reason("target_not_in_window", f"目标对象 {target_id} 不在 to_window {to_window} 中")
    if tgt_container and src_obj is not None and src_obj.get("kind") == source_kind and src_type not in tgt_obj.get("accepts", []):
        reason("unsupported_type", f"类型不兼容：源 type {src_type!r} 不在目标 {target_id} 的 accepts {tgt_obj.get('accepts')} 中")

    allowed = not reasons
    key = target_key(target_id, field)
    conflict = False
    already = False
    effect = None
    previous = None
    if allowed:
        prev = windows[to_window]["assignments"].get(key)
        if prev == source_id:
            already = True
            effect = {"action": "noop", "from_window": from_window, "to_window": to_window,
                      "source": {"kind": source_kind, "id": source_id, "type": src_type, "digest": src_digest},
                      "target": {"object": target_id, "kind": tgt_obj["kind"], "field": field,
                                 "accepts": list(tgt_obj["accepts"]), "capacity": tgt_obj.get("capacity", 1)},
                      "assignment_key": key, "previous_occupant": source_id,
                      "unassign_from": [], "add_to_window": False, "remove_from_window": False}
        else:
            previous = prev
            conflict = prev is not None
            unassign_from = sorted(k for k, v in windows[from_window]["assignments"].items() if v == source_id)
            effect = {"action": "assign", "from_window": from_window, "to_window": to_window,
                      "source": {"kind": source_kind, "id": source_id, "type": src_type, "digest": src_digest},
                      "target": {"object": target_id, "kind": tgt_obj["kind"], "field": field,
                                 "accepts": list(tgt_obj["accepts"]), "capacity": tgt_obj.get("capacity", 1)},
                      "assignment_key": key, "previous_occupant": previous,
                      "unassign_from": unassign_from, "add_to_window": True, "remove_from_window": True}
    rec: dict[str, Any] = {
        "schema": "nf-dnd-preview/1", "preview": True, "allowed": allowed, "conflict": conflict,
        "requires_confirmation": conflict, "already": already, "reasons": reasons, "effect": effect,
        "from_window": from_window, "to_window": to_window, "target_key": key if ID_RE.match(target_id or "") else None,
        "workspace_digest": doc["workspace_digest"], "state_digest": state_digest(windows, objects),
    }
    rec["preview_digest"] = digest(rec)
    return rec


def preview(root: Path | str | None, *, from_window: Any, object_ref: Any, to_window: Any, target: Any,
            field: Any = None, digest_hex: Any = None) -> dict:
    if not isinstance(from_window, str) or not WIN_RE.match(from_window):
        raise _usage("--from-window 必须为合法窗口名")
    if not isinstance(to_window, str) or not WIN_RE.match(to_window):
        raise _usage("--to-window 必须为合法窗口名")
    parsed = parse_object_ref(object_ref)
    if parsed is None:
        raise _usage("--object 必须为 KIND:ID（kind asset|block|slot，id 小写安全名）")
    if not isinstance(target, str) or not ID_RE.match(target):
        raise _usage("--target 必须为目标对象 id（小写安全名）")
    field_s = "slot" if field is None else field
    if not isinstance(field_s, str) or not FIELD_RE.match(field_s):
        raise _usage("--field 必须匹配 ^[a-z][a-z0-9_-]{0,31}$")
    if digest_hex is not None and not _is_hex64(digest_hex):
        raise _usage("--digest 必须为 64 位小写 hex")
    doc = load_workspace(root)
    return _build_preview(doc, from_window, parsed[0], parsed[1], to_window, target, field_s, digest_hex)


# ---------------------------------------------------------------- init
def init_workspace(root: Path | str | None, seed: Any, *, repo: Path | None = None) -> dict:
    if root is None:
        raise _usage("init 需要 --root 或 NFSTUDIO_HOME/默认数据根")
    if not isinstance(seed, str) or not seed:
        raise _usage("init 需要 --from FILE|-")
    if seed == "-":
        import sys
        raw = sys.stdin.buffer.read()
    else:
        p = Path(seed).expanduser()
        if p.is_symlink() or not p.is_file():
            raise _usage("--from 文件不存在或不是普通文件：" + str(seed))
        try:
            raw = p.read_bytes()
        except OSError as exc:
            raise _usage("--from 文件不可读：" + str(exc)) from exc
    if len(raw) > MAX_BYTES:
        raise _invalid("init seed 超过 4MiB")
    if raw.startswith(BOM) or b"\r" in raw:
        raise _invalid("init seed 必须为 UTF-8 无 BOM + LF")
    try:
        doc = loads_strict(raw)
    except Exception as exc:
        raise _invalid("init seed 不是合法严格 JSON：" + str(exc)[:200]) from exc
    issues = validate_workspace(doc)
    if issues:
        raise _invalid("init seed invalid：" + issues[0]["message"], result=_verify_report(doc if isinstance(doc, dict) else None, False, issues, "init", None))
    sp = state_path(root)
    existing = None
    if sp.exists() or sp.is_symlink():
        if sp.is_symlink() or not sp.is_file():
            raise _invalid("已有 drag-drop workspace 不是普通文件：" + str(sp))
        existing = _read_workspace_doc(root)[2]
        if existing == doc:
            rec = {"schema": "nf-dnd-init/1", "action": "already", "changed": False, "already": True,
                   "written": False, "workspace": existing, "workspace_digest": existing["workspace_digest"],
                   "state_digest": state_digest(existing["windows"], existing["objects"]),
                   "message": "workspace 已是同一份种子（幂等 already，零写）"}
            rec["init_digest"] = digest(rec)
            return rec
        raise _denied("已有不同内容的 drag-drop workspace；init 不覆盖（零写）")
    _atomic_write(sp, canonical_bytes(doc) + b"\n")
    rec = {"schema": "nf-dnd-init/1", "action": "init", "changed": True, "already": False,
           "written": True, "workspace": doc, "workspace_digest": doc["workspace_digest"],
           "state_digest": state_digest(doc["windows"], doc["objects"]),
           "message": "已初始化 drag-drop workspace（对象注册表 + 两窗口状态）"}
    rec["init_digest"] = digest(rec)
    return rec


# ---------------------------------------------------------------- drop
def _rejection(preview_rec: dict, doc: dict, message: str) -> dict:
    rec: dict[str, Any] = {
        "schema": "nf-dnd-drop/1", "action": "rejected", "changed": False, "written": False,
        "preview": preview_rec, "transfer": None, "workspace_digest": doc["workspace_digest"],
        "state_digest": state_digest(doc["windows"], doc["objects"]), "message": message,
    }
    rec["drop_digest"] = digest(rec)
    return rec


def _preview_human_text(p: dict) -> str:
    if p["allowed"]:
        e = p["effect"]
        if p["already"]:
            return "允许：源对象已在该目标（幂等 noop）"
        t = e["target"]
        tail = ("；目标已占用，需要 --confirm --by 具名人类 --reason 说明才覆盖（旧占位 " + str(e["previous_occupant"]) + "）") if p["conflict"] else "；无冲突，可直接 drop"
        return f"允许：把 {e['source']['id']}({e['source']['type']}) 从 {e['from_window']} 拖到 {e['to_window']} 的 {t['object']}[{t['field']}]（accepts={','.join(t['accepts'])}）" + tail
    return "不允许：" + "；".join(r["code"] + " — " + r["message"] for r in p["reasons"])


def drop(root: Path | str | None, *, from_window: Any, object_ref: Any, to_window: Any, target: Any,
         field: Any = None, digest_hex: Any = None, confirm: bool = False, by: Any = None, reason: Any = None,
         at: Any = None) -> dict:
    if not isinstance(from_window, str) or not WIN_RE.match(from_window):
        raise _usage("--from-window 必须为合法窗口名")
    if not isinstance(to_window, str) or not WIN_RE.match(to_window):
        raise _usage("--to-window 必须为合法窗口名")
    parsed = parse_object_ref(object_ref)
    if parsed is None:
        raise _usage("--object 必须为 KIND:ID（kind asset|block|slot，id 小写安全名）")
    if not isinstance(target, str) or not ID_RE.match(target):
        raise _usage("--target 必须为目标对象 id（小写安全名）")
    field_s = "slot" if field is None else field
    if not isinstance(field_s, str) or not FIELD_RE.match(field_s):
        raise _usage("--field 必须匹配 ^[a-z][a-z0-9_-]{0,31}$")
    if digest_hex is not None and not _is_hex64(digest_hex):
        raise _usage("--digest 必须为 64 位小写 hex")
    if at is not None and not _valid_at(at):
        raise _usage("--at 必须为带时区 ISO8601")
    if confirm:
        if by is None or reason is None:
            raise _usage("--confirm 覆盖冲突必须同时给 --by 具名人类 与 --reason 非空原因（零写）")
        if not _valid_human(by):
            raise _usage("--by 必须是具名人类（空格/空/控制字符/机器或模型样 token 被拒）")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 500 or "\r" in reason or "\x00" in reason:
            raise _usage("--reason 必须非空、<=500 字符且不含 CR/NUL")
    elif by is not None or reason is not None:
        raise _usage("--by/--reason 只能与 --confirm 同用")
    created_at = at if at is not None else _utc_now()
    doc = load_workspace(root)
    source_kind, source_id = parsed
    p = _build_preview(doc, from_window, source_kind, source_id, to_window, target, field_s, digest_hex)
    message = _preview_human_text(p)
    if not p["allowed"]:
        rec = _rejection(p, doc, "drop 被拒绝（零写）：" + message)
        if any(r["code"] == "stale_digest" for r in p["reasons"]):
            raise _stale(rec["message"], result=rec)
        raise _denied(rec["message"], result=rec)
    if p["conflict"] and not confirm:
        rec = _rejection(p, doc, "drop 被拒绝（零写）：目标槽位已被占用，冲突需要确认 —— 重新运行并加 --confirm --by 具名人类 --reason \"为何覆盖\"；当前占位=" + str(p["effect"]["previous_occupant"]))
        raise _denied(rec["message"], result=rec)
    if p["already"]:
        rec = _rejection(p, doc, "drop 无变化（幂等 already，零写）：源对象已在该目标（本次不生成新 transfer）")
        rec["already"] = True
        rec["drop_digest"] = digest({k: v for k, v in rec.items() if k != "drop_digest"})
        return rec
    objects = doc["objects"]
    windows = doc["windows"]
    before = {"from_window": copy.deepcopy(windows[from_window]), "to_window": copy.deepcopy(windows[to_window])}
    before_digest = state_digest(windows, objects)
    key = p["effect"]["assignment_key"]
    prev = p["effect"]["previous_occupant"]
    after_windows = copy.deepcopy(windows)
    fw = after_windows[from_window]
    tw = after_windows[to_window]
    fw["objects"].remove(source_id)
    for k in [k for k, v in fw["assignments"].items() if v == source_id]:
        del fw["assignments"][k]
    tw["objects"].append(source_id)
    tw["assignments"][key] = source_id
    after = {"from_window": copy.deepcopy(after_windows[from_window]), "to_window": copy.deepcopy(after_windows[to_window])}
    after_digest = state_digest(after_windows, objects)
    seq = len(doc["transfers"]) + 1
    src = {"kind": source_kind, "id": source_id, "type": objects[source_id]["type"], "digest": objects[source_id]["digest"]}
    tgt = p["effect"]["target"]
    confirmation = {"by": by, "reason": reason, "at": created_at} if confirm else None
    tid = tx_id_for(seq, from_window, to_window, src, tgt, before_digest, after_digest, created_at)
    tx: dict[str, Any] = {
        "schema": TX_SCHEMA, "id": tid, "seq": seq, "from_window": from_window, "to_window": to_window,
        "source": src, "target": tgt, "conflict": bool(prev is not None), "previous_occupant": prev,
        "confirmed": bool(confirm), "confirmation": confirmation,
        "before_digest": before_digest, "after_digest": after_digest, "before": before, "after": after,
        "status": "committed", "created_at": created_at, "undo": None,
    }
    tx["tx_digest"] = digest(tx)
    newdoc = copy.deepcopy(doc)
    newdoc["windows"] = after_windows
    newdoc["transfers"].append(tx)
    newdoc["history"].append({"seq": len(newdoc["history"]) + 1, "action": "drop", "transfer_id": tid,
                              "at": created_at, "before_state_digest": before_digest, "after_state_digest": after_digest})
    newdoc["updated_at"] = created_at
    newdoc["workspace_digest"] = digest({k: v for k, v in newdoc.items() if k != "workspace_digest"})
    issues = validate_workspace(newdoc)
    if issues:
        raise _invalid("drop 未通过写入前自校验（零写）：" + issues[0]["message"])
    _atomic_write(state_path(root), canonical_bytes(newdoc) + b"\n")
    rec: dict[str, Any] = {
        "schema": "nf-dnd-drop/1", "action": "committed", "changed": True, "written": True,
        "preview": p, "transfer": tx, "workspace_digest": newdoc["workspace_digest"],
        "state_digest": after_digest, "message": ("已落位（" + ("冲突已确认覆盖，旧占位 " + str(prev) if prev is not None else "无冲突") + "）：" + message),
    }
    rec["drop_digest"] = digest(rec)
    return rec


# ---------------------------------------------------------------- undo
def undo(root: Path | str | None, tx_id: Any, *, at: Any = None, by: Any = None, reason: Any = None) -> dict:
    if not isinstance(tx_id, str) or not TX_ID_RE.match(tx_id):
        raise _usage("undo 的 TX 必须为 dnt_<16hex>")
    if at is not None and not _valid_at(at):
        raise _usage("--at 必须为带时区 ISO8601")
    if by is not None and not _valid_human(by):
        raise _usage("--by 必须为具名人类（若给出）")
    if reason is not None and (not isinstance(reason, str) or not reason.strip() or len(reason) > 500 or "\r" in reason or "\x00" in reason):
        raise _usage("--reason 必须非空 <=500 且无 CR/NUL（若给出）")
    undo_at = at if at is not None else _utc_now()
    doc = load_workspace(root)
    objects = doc["objects"]
    windows = doc["windows"]
    tx = next((t for t in doc["transfers"] if t["id"] == tx_id), None)
    if tx is None:
        raise _not_found("undo 未找到 transfer：" + tx_id)
    if tx["status"] != "committed":
        raise _denied("transfer " + tx_id + " 已经是 undone；重复 undo 拒绝（零写，不改变历史/其他 transfer）")
    fw_name, tw_name = tx["from_window"], tx["to_window"]
    fw, tw = windows[fw_name], windows[tw_name]
    src_id = tx["source"]["id"]
    key = target_key(tx["target"]["object"], tx["target"]["field"])
    prev = tx["previous_occupant"]
    before = tx["before"]
    def reject(why: str) -> AppError:
        return _denied("undo 被拒绝（零写，状态/其他 transfer 未动）：" + why)
    if tw["assignments"].get(key) != src_id:
        raise reject(f"目标 {tw_name}/{key} 的当前占位已不是本次 source {src_id}（已被后续 transfer 改变）")
    if src_id not in tw["objects"] or src_id in fw["objects"]:
        raise reject(f"source {src_id} 当前窗口归属已变（不在 {tw_name} 或已在 {fw_name}）")
    other = [k for wname, w in windows.items() for k, v in w["assignments"].items() if v == src_id and not (wname == tw_name and k == key)]
    if other:
        raise reject("source 当前还被其他槽位占用：" + ",".join(other))
    if prev is not None:
        if prev not in tw["objects"]:
            raise reject("旧占位 " + prev + " 已不在目标窗口，无法精确恢复")
        if any(v == prev for v in tw["assignments"].values()):
            raise reject("旧占位 " + prev + " 在后续 transfer 中已被占用，恢复会冲突")
    origin_keys = [k for k, v in before["from_window"]["assignments"].items() if v == src_id]
    for k in origin_keys:
        cur = fw["assignments"].get(k)
        if cur is not None:
            raise reject(f"源窗口原占位 {fw_name}/{k} 已被后续占位 {cur} 占用")
    current_before = state_digest(windows, objects)
    new_windows = copy.deepcopy(windows)
    nfw, ntw = new_windows[fw_name], new_windows[tw_name]
    # 只回退本次 transfer 影响的切片
    if prev is None:
        if key in before["to_window"]["assignments"]:
            ntw["assignments"][key] = None
        else:
            ntw["assignments"].pop(key, None)
    else:
        ntw["assignments"][key] = prev
    ntw["objects"].remove(src_id)
    orig_index = before["from_window"]["objects"].index(src_id)
    nfw["objects"].insert(min(orig_index, len(nfw["objects"])), src_id)
    for k in origin_keys:
        nfw["assignments"][k] = src_id
    new_state = state_digest(new_windows, objects)
    newdoc = copy.deepcopy(doc)
    newdoc["windows"] = new_windows
    undo_info: dict[str, Any] = {"at": undo_at, "before_state_digest": current_before, "after_state_digest": new_state}
    if by is not None:
        undo_info["by"] = by
    if reason is not None:
        undo_info["reason"] = reason
    ntx = newdoc["transfers"][tx["seq"] - 1]
    ntx["status"] = "undone"
    ntx["undo"] = undo_info
    ntx["tx_digest"] = digest({k: v for k, v in ntx.items() if k != "tx_digest"})
    newdoc["history"].append({"seq": len(newdoc["history"]) + 1, "action": "undo", "transfer_id": tx_id,
                              "at": undo_at, "before_state_digest": current_before, "after_state_digest": new_state})
    newdoc["updated_at"] = undo_at
    newdoc["workspace_digest"] = digest({k: v for k, v in newdoc.items() if k != "workspace_digest"})
    issues = validate_workspace(newdoc)
    if issues:
        raise _denied("undo 未通过写入前自校验（零写）：" + issues[0]["message"])
    _atomic_write(state_path(root), canonical_bytes(newdoc) + b"\n")
    restored_exact = new_state == tx["before_digest"]
    rec: dict[str, Any] = {
        "schema": "nf-dnd-undo/1", "action": "undone", "changed": True, "written": True,
        "transfer_id": tx_id, "tx_digest": ntx["tx_digest"], "status": "undone",
        "restored_before": restored_exact, "restored_before_digest": tx["before_digest"],
        "state_before_digest": current_before, "state_after_digest": new_state,
        "workspace_digest": newdoc["workspace_digest"], "undo": undo_info,
        "message": ("已撤销 " + tx_id + "：精确恢复 before 状态（两窗口成员/占位与 before 快照一致），transfer/history 保留，status=undone"
                    if restored_exact else "已撤销 " + tx_id + " 的切片（存在其他 transfer，未影响它们；非整态等于 before）"),
    }
    rec["undo_digest"] = digest(rec)
    return rec


# ---------------------------------------------------------------- 只读视图
def list_windows(root: Path | str | None) -> dict:
    doc = load_workspace(root)
    wins = []
    for name in sorted(doc["windows"]):
        w = doc["windows"][name]
        wins.append({"window": name, "objects": list(w["objects"]), "assignments": dict(w["assignments"])})
    objs = []
    for ident in sorted(doc["objects"]):
        o = doc["objects"][ident]
        item: dict[str, Any] = {"id": ident, "kind": o["kind"], "type": o["type"], "digest": o["digest"],
                                "metadata": o["metadata"], "container": _is_container(o)}
        if "accepts" in o:
            item["accepts"] = list(o["accepts"])
            item["capacity"] = o.get("capacity", 1)
        objs.append(item)
    rec: dict[str, Any] = {
        "schema": "nf-dnd-windows/1", "workspace_id": doc["id"], "windows": wins, "objects": objs,
        "counts": {"windows": len(wins), "objects": len(objs), "transfers": len(doc["transfers"])},
        "workspace_digest": doc["workspace_digest"], "state_digest": state_digest(doc["windows"], doc["objects"]),
    }
    rec["windows_digest"] = digest(rec)
    return rec


def list_transfers(root: Path | str | None, status_filter: str = "all") -> dict:
    if status_filter not in ("all", "committed", "undone"):
        raise _usage("--status 必须为 all|committed|undone")
    doc = load_workspace(root)
    items = [t for t in doc["transfers"] if status_filter == "all" or t["status"] == status_filter]
    counts = {"total": len(doc["transfers"]),
              "committed": sum(1 for t in doc["transfers"] if t["status"] == "committed"),
              "undone": sum(1 for t in doc["transfers"] if t["status"] == "undone")}
    rec: dict[str, Any] = {
        "schema": "nf-dnd-transfers/1", "workspace_id": doc["id"], "status_filter": status_filter,
        "count": len(items), "counts": counts, "transfers": copy.deepcopy(items),
        "workspace_digest": doc["workspace_digest"],
    }
    rec["transfers_digest"] = digest(rec)
    return rec


def show(root: Path | str | None, tx_id: str | None = None) -> dict:
    if tx_id is not None and not TX_ID_RE.match(tx_id):
        raise _usage("show 的 TX 必须为 dnt_<16hex>")
    doc = load_workspace(root)
    tx = None
    if tx_id is not None:
        tx = next((t for t in doc["transfers"] if t["id"] == tx_id), None)
        if tx is None:
            raise _not_found("show 未找到 transfer：" + tx_id)
    rec: dict[str, Any] = {
        "schema": "nf-dnd-show/1", "workspace_id": doc["id"], "workspace": copy.deepcopy(doc),
        "transfer": copy.deepcopy(tx), "workspace_digest": doc["workspace_digest"],
        "state_digest": state_digest(doc["windows"], doc["objects"]),
    }
    rec["show_digest"] = digest(rec)
    return rec
