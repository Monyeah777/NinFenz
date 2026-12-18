"""V7-01 生产模板（nf-production-template/1）纯 Python 引擎。

从一张"跑通"的生产单（released/closed 且最新已记录 run 为 completed 且 order_ref 对齐当前 revision）
按白名单捕获可复用的 recipe / goal / fixed_params / targets / gates / 可填槽位规格；绝不复制源单的
inputs uri/digest、runs、history、产物。模板按版本落盘、每版文件写入后不可变；lock/unlock 用独立
的带摘要回执留痕，不改版本文件。instantiate 只接受模板 slots 声明的槽位，缺必填/未知/类型错在
任何写盘之前失败（零写），成功时生成全新 nf-production-order/1 draft。

纯 Python 面：不新增 Rust op / capability-registry entry / MCP 工具 / Studio 页（偏差如实登记）。
"""
from __future__ import annotations

import copy
import datetime
import hashlib
import json
import os
import re
import secrets
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from . import core
from .canonical import CanonicalError, canonical_bytes, digest
from .errors import AppError
from .io_utils import ensure_dir, read_json, write_json_atomic
from .paths import schema_dir

SCHEMA = "nf-production-template/1"
LOCK_SCHEMA = "nf-production-template-lock/1"
UNLOCK_SCHEMA = "nf-production-template-unlock/1"

ID_RE = re.compile(r"^pt_[a-z0-9][a-z0-9-]{1,62}$")
ORDER_ID_RE = re.compile(r"^po_[a-z0-9][a-z0-9-]{1,62}$")
SLOT_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$")
DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
VER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+([-+].*)?$")

SLOT_TYPES = ("string", "file", "text", "dataset", "url")
ELIGIBLE_STATES = ("released", "closed")
DIGEST_EXCLUDE = ("template_digest", "status", "locked_at", "locked_by")
TOP_FIELDS = (
    "schema", "id", "name", "version", "status", "source", "recipe", "goal", "fixed_params",
    "slots", "targets", "gates", "previous_version", "template_digest", "created_at", "updated_at",
    "created_by", "updated_by", "locked_at", "locked_by", "history",
)
PATCH_FIELDS = ("name", "goal", "fixed_params", "slots", "targets", "gates")

MAX_GOAL_CHARS = 4000
MAX_FIXED_PARAM_STRING = 2000
MAX_FIXED_PARAMS_BYTES = 16384
MAX_TARGETS = 32
MAX_GATES = 64


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")


def template_schema_path() -> Path:
    return schema_dir() / "production-template" / "nf-production-template.schema.json"


def template_digest(doc: dict) -> str:
    """template_digest = sha256(canonical(模板去掉 template_digest/status/locked_at/locked_by))。

    锁状态与锁定人由独立的 lock/unlock 回执承载（各自带摘要），因此同一版本在 lock 前后内容摘要
    不变；但任何内容/历史改动都会使摘要不符。
    """
    body = {k: v for k, v in doc.items() if k not in DIGEST_EXCLUDE}
    return digest(body)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _issue(path: str, msg: str, fix: str = "") -> dict:
    return {"code": "NF-PTM-001", "path": path, "message": msg, "fix": fix or "按 app/schema/production-template/nf-production-template.schema.json 修复"}


def validate_template_schema(doc: Any) -> list[dict]:
    """用 app/schema/production-template/nf-production-template.schema.json 做闭合 schema 预检。"""
    if not isinstance(doc, dict):
        return [_issue("$", "模板顶层必须是 JSON object")]
    path = template_schema_path()
    if not path.is_file():
        return [_issue("$", f"模板 schema 缺失: {path}")]
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [_issue("$", f"模板 schema 不可读: {exc}")]
    try:
        from jsonschema import Draft202012Validator  # noqa: PLC0415
    except ImportError:  # pragma: no cover - 运行环境有 jsonschema
        return []
    errs = sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    out = []
    for e in errs:
        p = "$" + "".join(f"[{x}]" if isinstance(x, int) else f".{x}" for x in e.absolute_path)
        out.append(_issue(p, e.message))
    return out


def validate_template(doc: Any) -> list[dict]:
    """schema + 语义不变量；返回空列表 = 合法。"""
    issues = validate_template_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    try:
        canonical_bytes(doc)
    except CanonicalError as exc:
        issues.append(_issue("$", f"模板不可 canonical（禁浮点/非字符串键）: {exc}"))
        return issues
    # 唯一槽位名
    seen: set[str] = set()
    for i, slot in enumerate(doc.get("slots") or []):
        name = slot.get("name")
        if name in seen:
            issues.append(_issue(f"$.slots[{i}].name", f"槽位名重复: {name!r}"))
        seen.add(name)
        if slot.get("type") == "string" and "default" in slot:
            d = slot.get("default")
            if not isinstance(d, str) or not d.strip():
                issues.append(_issue(f"$.slots[{i}].default", "string 槽位的 default 必须是非空字符串"))
        else:
            if "default" in slot and slot.get("default") is not None:
                d = slot.get("default")
                if not isinstance(d, str) or not d.strip():
                    issues.append(_issue(f"$.slots[{i}].default", "default 必须是非空字符串或 null"))
    pv = doc.get("previous_version")
    if pv is not None and pv >= doc.get("version", 0):
        issues.append(_issue("$.previous_version", "previous_version 必须小于 version"))
    if doc.get("version") == 1 and pv is not None:
        issues.append(_issue("$.previous_version", "version=1 不能有 previous_version"))
    if (doc.get("locked_at") is None) != (doc.get("locked_by") is None):
        issues.append(_issue("$.locked_at", "locked_at 与 locked_by 必须同时为 null 或同时有值"))
    if doc.get("status") == "draft" and doc.get("locked_at") is not None:
        issues.append(_issue("$.status", "status=draft 不应带 locked_at/locked_by"))
    if doc.get("status") == "locked" and doc.get("locked_at") is None:
        issues.append(_issue("$.status", "status=locked 必须带 locked_at/locked_by"))
    hist = doc.get("history") or []
    if hist and hist[-1].get("version") != doc.get("version"):
        issues.append(_issue("$.history", "最后一条 history.version 应等于当前 version"))
    for i, ev in enumerate(hist):
        if ev.get("version", 0) > doc.get("version", 0):
            issues.append(_issue(f"$.history[{i}].version", "history.version 不得大于当前 version"))
    expected = template_digest(doc)
    if doc.get("template_digest") != expected:
        issues.append({
            "code": "NF-PTM-008", "path": "$.template_digest",
            "message": f"template_digest 不符：声明={doc.get('template_digest')} 复算={expected}（模板被改/损坏）",
            "fix": "从可信备份恢复；不要手改模板字段或摘要",
        })
    return issues


def _raise_issues(issues: list[dict], code: str | None = None) -> None:
    if not issues:
        return
    first = issues[0]
    primary = code or (first.get("code") if isinstance(first.get("code"), str) and first.get("code") in _registered_codes() else "NF-PTM-001")
    raise AppError(
        primary,
        message=f"{first.get('message', '生产模板不合法')}（共 {len(issues)} 条）",
        fix=first.get("fix") or "按 issues[].path/fix 修复",
        path=first.get("path"),
        result={"issues": issues},
    )


def _registered_codes() -> set[str]:
    try:
        data = json.loads((schema_dir() / "error_codes.json").read_text(encoding="utf-8"))
        return {c["code"] for c in data.get("codes", [])}
    except Exception:  # noqa: BLE001
        return set()


def _check_template_id(template_id: str) -> None:
    if not isinstance(template_id, str) or not ID_RE.fullmatch(template_id):
        raise AppError("NF-PTM-001", message=f"生产模板 id 不合法: {template_id!r}（须匹配 ^pt_[a-z0-9][a-z0-9-]{{1,62}}$）",
                       fix="用 nf production-template list 查看已有 id；save 省略 --id 可自动生成", path="$.id")


def _check_order_id(order_id: str) -> None:
    if not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id):
        raise AppError("NF-PTM-001", message=f"生产单 id 不合法: {order_id!r}（须匹配 ^po_[a-z0-9][a-z0-9-]{{1,62}}$）",
                       fix="给 po_... 形式的 id，或省略让 CLI 生成", path="$.source.order_id")


# --------------------------------------------------------------------------- paths / locks

def templates_root(root: Path) -> Path:
    return Path(root) / "production-templates"


def template_dir(root: Path, template_id: str) -> Path:
    _check_template_id(template_id)
    return templates_root(root) / template_id


def version_path(root: Path, template_id: str, version: int) -> Path:
    return template_dir(root, template_id) / f"v{version}.json"


def lock_path(root: Path, template_id: str, version: int) -> Path:
    return template_dir(root, template_id) / "locks" / f"v{version}.json"


def unlock_path(root: Path, template_id: str, version: int) -> Path:
    return template_dir(root, template_id) / "unlocks" / f"v{version}.json"


def _versions_on_disk(root: Path, template_id: str) -> list[int]:
    d = template_dir(root, template_id)
    if not d.is_dir():
        return []
    out = []
    for p in d.iterdir():
        m = re.fullmatch(r"v(\d+)\.json", p.name)
        if m and p.is_file():
            out.append(int(m.group(1)))
    return sorted(out)


@contextmanager
def _write_lock(root: Path, template_id: str) -> Iterator[Path]:
    _check_template_id(template_id)
    base = templates_root(root)
    ensure_dir(base)
    lock = base / f".write-{template_id}.lock"
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise AppError("NF-PTM-009", message=f"模板 {template_id} 正被另一个写入者锁住: {lock}",
                       fix="等另一个写入者完成；确认是残留锁后再删该 .lock", path=str(lock)) from exc
    except OSError as exc:
        raise AppError("NF-E-004", message=f"创建模板写锁失败: {lock}: {exc}", fix="检查数据根权限") from exc
    try:
        os.write(fd, json.dumps({"pid": os.getpid(), "at": now_iso()}).encode("utf-8"))
    finally:
        os.close(fd)
    try:
        yield lock
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass


@contextmanager
def _lock_order_file(root: Path, order_id: str) -> Iterator[Path]:
    orders = Path(root) / "orders"
    ensure_dir(orders)
    lock = orders / f"{order_id}.lock"
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise AppError("NF-ORD-008", message=f"生产单 {order_id} 正被另一个写入者锁住: {lock}",
                       fix="等另一个写入者完成；确认是残留锁后再删该 .lock", path=str(lock)) from exc
    except OSError as exc:
        raise AppError("NF-E-004", message=f"创建生产单锁失败: {lock}: {exc}", fix="检查数据根权限") from exc
    try:
        os.write(fd, json.dumps({"pid": os.getpid(), "at": now_iso()}).encode("utf-8"))
    finally:
        os.close(fd)
    try:
        yield lock
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass


# --------------------------------------------------------------------------- load / lock receipts

def _load_json_file(path: Path, code: str, what: str) -> Any:
    if not path.is_file():
        raise AppError("NF-PTM-004", message=f"{what}不存在: {path}", fix="用 nf production-template list/show 查看已有 id 与 version", path=str(path))
    try:
        return read_json(path)
    except AppError as exc:
        raise AppError("NF-PTM-008", message=f"{what}不是合法 JSON: {path.name}: {exc.message}",
                       fix="从可信备份恢复；坏文件不要改名冒充好模板", path=str(path)) from exc


def _validate_lock_record(rec: Any, template_id: str, version: int, tdigest: str, path: Path) -> dict:
    ok = isinstance(rec, dict)
    if ok:
        need = {"schema", "template_id", "version", "template_digest", "locked_at", "locked_by", "reason", "lock_digest"}
        ok = (set(rec.keys()) == need and rec.get("schema") == LOCK_SCHEMA and rec.get("template_id") == template_id
              and rec.get("version") == version and rec.get("template_digest") == tdigest
              and isinstance(rec.get("locked_at"), str) and rec["locked_at"].strip()
              and isinstance(rec.get("locked_by"), str) and rec["locked_by"].strip()
              and isinstance(rec.get("reason"), str) and isinstance(rec.get("lock_digest"), str))
    if ok:
        body = {k: v for k, v in rec.items() if k != "lock_digest"}
        ok = digest(body) == rec["lock_digest"]
    if not ok:
        raise AppError("NF-PTM-008", message=f"模板 {template_id} v{version} 的锁记录摘要/字段不符（被篡改）: {path}",
                       fix="从可信备份恢复锁记录；不要手改 locks/v*.json", path=str(path))
    return rec


def _validate_unlock_record(rec: Any, template_id: str, version: int, tdigest: str, path: Path) -> dict:
    ok = isinstance(rec, dict)
    if ok:
        need = {"schema", "template_id", "version", "template_digest", "unlocked_at", "unlocked_by", "reason", "original_lock_digest", "unlock_digest"}
        ok = (set(rec.keys()) == need and rec.get("schema") == UNLOCK_SCHEMA and rec.get("template_id") == template_id
              and rec.get("version") == version and rec.get("template_digest") == tdigest
              and isinstance(rec.get("unlocked_at"), str) and rec["unlocked_at"].strip()
              and isinstance(rec.get("unlocked_by"), str) and rec["unlocked_by"].strip()
              and isinstance(rec.get("reason"), str) and rec["reason"].strip()
              and isinstance(rec.get("original_lock_digest"), str) and isinstance(rec.get("unlock_digest"), str))
    if ok:
        body = {k: v for k, v in rec.items() if k != "unlock_digest"}
        ok = digest(body) == rec["unlock_digest"]
    if not ok:
        raise AppError("NF-PTM-008", message=f"模板 {template_id} v{version} 的解锁记录摘要/字段不符（被篡改）: {path}",
                       fix="从可信备份恢复解锁记录；不要手改 unlocks/v*.json", path=str(path))
    return rec


def _read_lock_state(root: Path, template_id: str, version: int, stored_doc: dict) -> tuple[dict | None, dict | None]:
    tdigest = stored_doc.get("template_digest", "")
    lp = lock_path(root, template_id, version)
    lock = None
    if lp.is_file():
        rec = _load_json_file(lp, "NF-PTM-008", "锁记录")
        lock = _validate_lock_record(rec, template_id, version, tdigest, lp)
    up = unlock_path(root, template_id, version)
    unlock = None
    if up.is_file():
        rec = _load_json_file(up, "NF-PTM-008", "解锁记录")
        unlock = _validate_unlock_record(rec, template_id, version, tdigest, up)
        if lock is None:
            raise AppError("NF-PTM-008", message=f"模板 {template_id} v{version} 有解锁记录但没有锁记录（存储不一致/被改）",
                           fix="从可信备份恢复；不要只删锁记录", path=str(up))
    return lock, unlock


def _load_stored_version(root: Path, template_id: str, version: int) -> dict:
    p = version_path(root, template_id, version)
    doc = _load_json_file(p, "NF-PTM-008", "生产模板版本")
    issues = validate_template(doc)
    if issues:
        # 摘要不符优先落 NF-PTM-008（tamper）；其它结构坏也按存储损坏 fail-closed。
        first = issues[0]
        code = "NF-PTM-008" if first.get("code") == "NF-PTM-008" or any(i.get("path") == "$.template_digest" for i in issues) else "NF-PTM-001"
        raise AppError(code, message=f"生产模板 {template_id} v{version} 校验失败: {first.get('message')}（共 {len(issues)} 条）",
                       fix="从可信备份恢复；不要手改模板文件", path=first.get("path"), result={"issues": issues})
    if doc.get("id") != template_id or doc.get("version") != version:
        raise AppError("NF-PTM-008", message=f"模板文件路径(id={template_id},v{version}) 与内容 id/version 不符",
                       fix="从可信备份恢复；不要改名冒充", path=str(p))
    return doc


def _effective(stored: dict, lock: dict | None, unlock: dict | None) -> dict:
    doc = copy.deepcopy(stored)
    locked = lock is not None and unlock is None
    doc["status"] = "locked" if locked else "draft"
    doc["locked_at"] = lock.get("locked_at") if locked else None
    doc["locked_by"] = lock.get("locked_by") if locked else None
    return doc


def _load_effective(root: Path, template_id: str, version: int | None = None) -> dict:
    _check_template_id(template_id)
    versions = _versions_on_disk(root, template_id)
    if not versions:
        raise AppError("NF-PTM-004", message=f"生产模板不存在: {template_id}",
                       fix="用 nf production-template list 查看已有模板", path=str(template_dir(root, template_id)))
    if version is None:
        version = max(versions)
    if version not in versions:
        raise AppError("NF-PTM-004", message=f"生产模板 {template_id} 没有版本 v{version}（已有: {', '.join('v'+str(v) for v in versions)}）",
                       fix="用 show 查看 versions 列表后指定存在的 --version", path="$.version")
    stored = _load_stored_version(root, template_id, version)
    lock, unlock = _read_lock_state(root, template_id, version, stored)
    eff = _effective(stored, lock, unlock)
    # 有效对象（status locked）也必须过校验；template_digest 排除 status/locked_*。
    issues = validate_template(eff)
    if issues:
        raise AppError("NF-PTM-008", message=f"生产模板 {template_id} v{version} 有效对象校验失败: {issues[0].get('message')}",
                       fix="从可信备份恢复", path=issues[0].get("path"), result={"issues": issues})
    return {"stored": stored, "template": eff, "lock": lock, "unlock": unlock,
            "version": version, "latest_version": max(versions), "versions": versions,
            "path": version_path(root, template_id, version)}


# --------------------------------------------------------------------------- capture

def _check_bounds(goal: str, fixed_params: dict, name: str) -> None:
    def fail(msg: str, path: str) -> None:
        raise AppError("NF-PTM-005", message=msg, fix="把变化内容声明为槽位；固定参数/goal 只保留短小可复用文本；源 inputs/outputs/history 不入模板",
                       path=path)
    if len(name) > 200:
        fail("模板 name 超过 200 字符", "$.name")
    if len(goal) > MAX_GOAL_CHARS:
        fail(f"goal 超过 {MAX_GOAL_CHARS} 字符（疑似大文本，不入模板）", "$.goal")
    try:
        size = len(canonical_bytes(fixed_params))
    except CanonicalError as exc:
        fail(f"fixed_params 不可 canonical: {exc}", "$.fixed_params")
        return
    if size > MAX_FIXED_PARAMS_BYTES:
        fail(f"fixed_params 序列化后 {size} 字节 > {MAX_FIXED_PARAMS_BYTES}（疑似大文本，不入模板）", "$.fixed_params")

    def walk(v: Any, path: str) -> None:
        if isinstance(v, str):
            if len(v) > MAX_FIXED_PARAM_STRING:
                fail(f"固定参数字符串超过 {MAX_FIXED_PARAM_STRING} 字符（疑似大文本，不入模板）", path)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, f"{path}[{i}]")
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(x, f"{path}.{k}")
    walk(fixed_params, "$.fixed_params")


def _read_source_order(root: Path, order_id: str) -> tuple[dict, str]:
    _check_order_id(order_id)
    path = Path(root) / "orders" / f"{order_id}.json"
    if not path.is_file():
        raise AppError("NF-PTM-003", message=f"源生产单不存在: {path}", fix="用 nf order list 查看已有生产单 id", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError("NF-PTM-003", message=f"源生产单不是合法 JSON: {path.name}: {exc.message}",
                       fix="从备份恢复源单；坏的 .json 不要改名冒充好单", path=str(path)) from exc
    if not isinstance(doc, dict):
        raise AppError("NF-PTM-003", message=f"源生产单顶层不是对象: {path.name}", fix="检查源生产单文件", path=str(path))
    try:
        check = core.call_ok("order-check", {"order": doc})
    except AppError as exc:
        raise AppError("NF-PTM-003", message=f"源生产单未通过 nf-production-order/1 校验: {exc.message}",
                       fix="按 nf order check 修复源单；模板不得从坏单捕获", path=exc.path) from exc
    if not check.get("valid"):
        issue = (check.get("issues") or [{}])[0]
        raise AppError("NF-PTM-003", message=f"源生产单未通过 nf-production-order/1 校验: {issue.get('message', '未知 issue')}",
                       fix="按 path 修复源单后重试", path=issue.get("path"), result={"issues": check.get("issues")})
    return doc, digest(doc)


def _verify_completed_run(root: Path, order: dict) -> dict:
    """只有最新已记录 run 真正 completed 且 order_ref 对齐当前 revision 才可捕获。"""
    state = order.get("state")
    if state not in ELIGIBLE_STATES:
        raise AppError("NF-PTM-002", message=f"源生产单 state={state} 不可另存为模板：只有 released/closed 可捕获（draft/archived 拒绝）",
                       fix="先把源单 release 并成功跑完 record_run，或对已交付单 close；草稿/失败/归档单不入模板", path="$.state")
    runs = order.get("runs") or []
    if not isinstance(runs, list) or not runs:
        raise AppError("NF-PTM-002", message="源生产单没有已记录的 run：未真正跑通，不可捕获为模板",
                       fix="先 nf order run 成功并由 order 记录 run_ref，再 save；仅 release 不等于跑通", path="$.runs")
    last = runs[-1]
    if not isinstance(last, dict):
        raise AppError("NF-PTM-002", message="源生产单 runs 最后一项不是对象", fix="修复源单 runs 后重试", path="$.runs")
    run_rel = last.get("run_dir")
    if not isinstance(run_rel, str) or not run_rel.strip() or run_rel.startswith("/") or "\\" in run_rel or ":" in run_rel:
        raise AppError("NF-PTM-002", message=f"最新 run 的 run_dir 非法或越界: {run_rel!r}",
                       fix="run_dir 必须是源单 root 内的相对 POSIX 路径", path="$.runs")
    root_resolved = Path(root).resolve()
    run_dir = (root_resolved / run_rel).resolve()
    try:
        run_dir.relative_to(root_resolved)
    except ValueError as exc:
        raise AppError("NF-PTM-002", message=f"最新 run 的 run_dir 越出数据根: {run_rel!r}",
                       fix="run_dir 必须是 root 内相对路径", path="$.runs") from exc
    run_json = run_dir / "run.json"
    if not run_json.is_file():
        raise AppError("NF-PTM-002", message=f"最新 run 缺少 run.json，无法证明跑通: {run_json}",
                       fix="保留真实 run 目录/run.json；未完成的 run 不能作为模板来源", path="$.runs")
    try:
        run_state = read_json(run_json)
    except AppError as exc:
        raise AppError("NF-PTM-002", message=f"最新 run 的 run.json 不可读/不是合法 JSON: {exc.message}",
                       fix="修复/恢复 run.json 后重试", path="$.runs") from exc
    if not isinstance(run_state, dict) or run_state.get("schema") != "nf-run/1":
        raise AppError("NF-PTM-002", message="最新 run 的 run.json 不是 nf-run/1", fix="保留真实 assemble-run 产物", path="$.runs")
    if run_state.get("status") != "completed":
        raise AppError("NF-PTM-002", message=f"最新 run status={run_state.get('status')!r} 未 completed（失败/停在 gate/未跑完不可另存）",
                       fix="把源单当前 revision 真正跑完（status=completed），再 save", path="$.runs")
    ref = run_state.get("order_ref") or {}
    rev = order.get("revision")
    if ref.get("order_id") != order.get("id") or ref.get("revision") != rev:
        raise AppError("NF-PTM-002", message=(f"最新 run 的 order_ref={ref} 未对齐源单 id/revision（当前 {order.get('id')} r{rev}）；"
                                              "修订后的旧 run 不算当前版本跑通"),
                       fix="对当前 revision 重新 release 并跑完 run，再 save", path="$.runs")
    if last.get("run_id") and run_state.get("run_id") != last.get("run_id"):
        raise AppError("NF-PTM-002", message="order.runs 的 run_id 与 run.json 不一致（来源不可追）",
                       fix="恢复真实 run 引用；不要手改 run 引用", path="$.runs")
    return last


def capture_template(root: Path, order_id: str, name: str, *, by: str = "user", at: str | None = None,
                     template_id: str | None = None) -> dict:
    """从跑通的源单按白名单构造 v1 草稿模板（不写盘）。"""
    if not isinstance(name, str) or not name.strip():
        raise AppError("NF-PTM-001", message="模板 name 必须是非空字符串", fix="传 --name <模板名>", path="$.name")
    root = Path(root)
    order, order_digest = _read_source_order(root, order_id)
    _verify_completed_run(root, order)
    recipe = order.get("recipe")
    if not isinstance(recipe, dict) or not recipe.get("id") or not recipe.get("version") or not recipe.get("digest"):
        raise AppError("NF-PTM-002", message="源生产单没有完整 recipe{id,version,digest}，不可另存为可复用模板",
                       fix="源单先绑定做法 recipe 并 release/run 成功", path="$.recipe")
    recipe_ref = {"id": recipe["id"], "version": recipe["version"], "digest": recipe["digest"]}
    intent = order.get("intent")
    goal = intent if isinstance(intent, str) and intent.strip() else order.get("title")
    if not isinstance(goal, str) or not goal.strip():
        raise AppError("NF-PTM-002", message="源生产单没有可用 goal（intent/title 均为空）", fix="给源单 intent 或非空 title", path="$.goal")
    fixed_params = order.get("parameters")
    if fixed_params is None:
        fixed_params = {}
    if not isinstance(fixed_params, dict):
        raise AppError("NF-PTM-001", message="源生产单 parameters 不是对象", fix="修复源单 parameters 为对象后重试", path="$.fixed_params")
    targets = order.get("targets") or []
    gates = order.get("gates") or []
    if not isinstance(targets, list) or not isinstance(gates, list):
        raise AppError("NF-PTM-001", message="源生产单 targets/gates 不是数组", fix="修复源单后重试", path="$.targets")
    if len(targets) > MAX_TARGETS or len(gates) > MAX_GATES:
        raise AppError("NF-PTM-005", message="源生产单 targets/gates 过多，超出模板上限", fix="缩小固定目标/门禁后重试", path="$.targets")
    inputs = order.get("inputs")
    if not isinstance(inputs, list) or not inputs:
        raise AppError("NF-PTM-002", message="源生产单 inputs 为空，无法推导可填槽位", fix="跑通的源单应有至少一个输入槽位", path="$.inputs")
    slots = []
    for i, inp in enumerate(inputs):
        if not isinstance(inp, dict) or not isinstance(inp.get("slot"), str) or not inp["slot"] or inp.get("kind") not in SLOT_TYPES:
            raise AppError("NF-PTM-002", message=f"源生产单 inputs[{i}] 槽位/kind 不可复用", fix="修复源单 inputs 后重试", path=f"$.inputs[{i}]")
        # 白名单：只取 slot 名与 kind；绝不取 uri/digest/原值
        slots.append({"name": inp["slot"], "required": True, "type": inp["kind"], "source_field": f"inputs.{inp['slot']}"})
    _check_bounds(goal, fixed_params, name)
    ts = at or now_iso()
    actor = (by or "user").strip() or "user"
    tid = template_id or ("pt_" + secrets.token_hex(8))
    _check_template_id(tid)
    doc = {
        "schema": SCHEMA,
        "id": tid,
        "name": name.strip(),
        "version": 1,
        "status": "draft",
        "source": {"order_id": order["id"], "order_digest": order_digest, "state_at_capture": order["state"]},
        "recipe": recipe_ref,
        "goal": goal,
        "fixed_params": copy.deepcopy(fixed_params),
        "slots": slots,
        "targets": copy.deepcopy(targets),
        "gates": copy.deepcopy(gates),
        "previous_version": None,
        "template_digest": "",
        "created_at": ts,
        "updated_at": ts,
        "created_by": actor,
        "updated_by": actor,
        "locked_at": None,
        "locked_by": None,
        "history": [{"at": ts, "by": actor, "action": "captured", "detail": f"from {order['id']} r{order.get('revision')} state={order['state']}", "version": 1}],
    }
    doc["template_digest"] = template_digest(doc)
    issues = validate_template(doc)
    if issues:
        _raise_issues(issues, "NF-PTM-001")
    return doc


def save_template(root: Path, order_id: str, name: str, *, by: str = "user", at: str | None = None,
                  template_id: str | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise AppError("NF-PTM-006", message="save 是写操作，必须显式 --confirm", fix="加 --confirm；失败不产生任何文件", path="$.confirm")
    root = Path(root)
    doc = capture_template(root, order_id, name, by=by, at=at, template_id=template_id)
    tid = doc["id"]
    with _write_lock(root, tid):
        vdir = template_dir(root, tid)
        if vdir.exists() and _versions_on_disk(root, tid):
            raise AppError("NF-PTM-009", message=f"生产模板 id 已存在: {tid}", fix="换 --id；要改已有模板请用 update（版本递增）", path="$.id")
        ensure_dir(vdir)
        p = version_path(root, tid, 1)
        write_json_atomic(p, doc, canonical=True)
    return {"action": "saved", "template": doc, "version": 1, "template_digest": doc["template_digest"],
            "path": str(p), "id": tid}


# --------------------------------------------------------------------------- list / show

def show_template(root: Path, template_id: str, version: int | None = None) -> dict:
    root = Path(root)
    loaded = _load_effective(root, template_id, version)
    versions_out = []
    for v in loaded["versions"]:
        try:
            st = _load_stored_version(root, template_id, v)
            lk, ul = _read_lock_state(root, template_id, v, st)
            versions_out.append({"version": v, "status": "locked" if lk is not None and ul is None else "draft",
                                 "template_digest": st.get("template_digest"), "created_at": st.get("created_at"),
                                 "previous_version": st.get("previous_version")})
        except AppError as exc:
            versions_out.append({"version": v, "status": "invalid", "error": {"code": exc.code, "message": exc.message}})
    eff = loaded["template"]
    return {
        "schema": "nf-production-template-show/1",
        "template": eff,
        "template_digest": eff["template_digest"],
        "recomputed_digest": template_digest(eff),
        "version": loaded["version"],
        "latest_version": loaded["latest_version"],
        "versions": versions_out,
        "lock": loaded["lock"],
        "unlock": loaded["unlock"],
        "path": str(loaded["path"]),
    }


def list_templates(root: Path, *, status: str | None = None, name: str | None = None) -> dict:
    root = Path(root)
    base = templates_root(root)
    rows: list[dict] = []
    invalid: list[dict] = []
    if base.is_dir():
        for d in sorted((p for p in base.iterdir() if p.is_dir()), key=lambda p: p.name):
            tid = d.name
            if not ID_RE.fullmatch(tid):
                continue
            vers = _versions_on_disk(root, tid)
            if not vers:
                continue
            vrows = []
            ok_versions = []
            for v in vers:
                try:
                    st = _load_stored_version(root, tid, v)
                    lk, ul = _read_lock_state(root, tid, v, st)
                    stt = "locked" if lk is not None and ul is None else "draft"
                    vrows.append({"version": v, "status": stt, "template_digest": st["template_digest"],
                                  "created_at": st["created_at"], "previous_version": st.get("previous_version")})
                    ok_versions.append(v)
                except AppError as exc:
                    invalid.append({"template_id": tid, "version": v, "path": str(version_path(root, tid, v)),
                                    "error": {"code": exc.code, "message": exc.message, "fix": exc.fix}})
            if not ok_versions:
                continue
            latest = max(ok_versions)
            try:
                loaded = _load_effective(root, tid, latest)
            except AppError as exc:
                invalid.append({"template_id": tid, "version": latest, "path": str(version_path(root, tid, latest)),
                                "error": {"code": exc.code, "message": exc.message, "fix": exc.fix}})
                continue
            eff = loaded["template"]
            row = {
                "id": tid, "name": eff["name"], "version": latest, "latest_version": latest,
                "status": eff["status"], "template_digest": eff["template_digest"],
                "source_order_id": eff["source"]["order_id"], "source_state": eff["source"]["state_at_capture"],
                "recipe": eff["recipe"], "goal": eff["goal"], "slot_count": len(eff.get("slots") or []),
                "created_at": eff["created_at"], "updated_at": eff["updated_at"],
                "locked_at": eff["locked_at"], "locked_by": eff["locked_by"],
                "versions": vrows, "path": str(loaded["path"]),
            }
            if status and row["status"] != status:
                continue
            if name and name.lower() not in row["name"].lower():
                continue
            rows.append(row)
    rows.sort(key=lambda r: (r["name"].lower(), r["id"], r["version"]))
    result = {"schema": "nf-production-template-list/1", "total": len(rows), "templates": rows, "invalid": invalid}
    result["list_digest"] = digest({"templates": rows, "invalid": invalid})
    return result


# --------------------------------------------------------------------------- update / lock / unlock

def _changed_patch(base: dict, patch: dict) -> dict:
    allowed = set(PATCH_FIELDS)
    for k in patch:
        if k not in allowed:
            raise AppError("NF-PTM-001", message=f"update 补丁字段不可改: {k}（只允许 {', '.join(PATCH_FIELDS)}）",
                           fix="id/schema/version/source/recipe/status/digest 由模型维护，不在补丁里改", path=f"$.{k}")
    if "name" in patch and (not isinstance(patch["name"], str) or not patch["name"].strip()):
        raise AppError("NF-PTM-001", message="update name 必须是非空字符串", fix="给非空 --name", path="$.name")
    if "goal" in patch and (not isinstance(patch["goal"], str) or not patch["goal"].strip()):
        raise AppError("NF-PTM-001", message="update goal 必须是非空字符串", fix="给非空 --goal", path="$.goal")
    if "fixed_params" in patch and not isinstance(patch["fixed_params"], dict):
        raise AppError("NF-PTM-001", message="update fixed_params 必须是 JSON object", fix="传 {key: value}", path="$.fixed_params")
    return dict(patch)


def update_template(root: Path, template_id: str, patch: dict, *, new_version: bool = False, by: str = "user",
                    at: str | None = None, expected_version: int | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise AppError("NF-PTM-006", message="update 是写操作，必须显式 --confirm", fix="加 --confirm；失败不产生新版本", path="$.confirm")
    root = Path(root)
    _check_template_id(template_id)
    if not isinstance(patch, dict):
        raise AppError("NF-PTM-001", message="update patch 必须是对象", fix="用 --name/--goal/--patch-file（JSON object）", path="$")
    patch = _changed_patch({}, patch)
    with _write_lock(root, template_id):
        loaded = _load_effective(root, template_id, None)
        latest = loaded["latest_version"]
        if expected_version is not None and expected_version != latest:
            raise AppError("NF-PTM-009", message=f"expected version={expected_version}，实际最新 version={latest}",
                           fix="用 show 读最新版后带正确的 --if-match-version 重试", path="$.version")
        cur = loaded["template"]
        if cur["status"] == "locked" and not new_version:
            raise AppError("NF-PTM-007", message=f"模板 {template_id} v{latest} 已锁定，不能静默修改",
                           fix="用 update --new-version 生成新草稿版本（保留锁版），或先 unlock --by --reason --confirm 留痕",
                           path="$.status")
        new_n = latest + 1
        np = version_path(root, template_id, new_n)
        if np.exists():
            raise AppError("NF-PTM-009", message=f"下一版本文件已存在，拒绝覆盖: {np}", fix="用 show 检查版本；不要手放版本文件", path=str(np))
        ts = at or now_iso()
        actor = (by or "user").strip() or "user"
        doc = copy.deepcopy(loaded["stored"])
        for k, v in patch.items():
            doc[k] = copy.deepcopy(v)
        if doc.get("name") is not None:
            doc["name"] = doc["name"].strip() if isinstance(doc["name"], str) else doc["name"]
        doc["version"] = new_n
        doc["status"] = "draft"
        doc["locked_at"] = None
        doc["locked_by"] = None
        doc["previous_version"] = latest
        doc["updated_at"] = ts
        doc["updated_by"] = actor
        changed = ", ".join(sorted(patch.keys())) if patch else "(no content change)"
        hist = list(doc.get("history") or [])
        hist.append({"at": ts, "by": actor,
                     "action": ("versioned_from_locked" if cur["status"] == "locked" else "updated"),
                     "detail": f"from v{latest} locked={cur['status'] == 'locked'}; changed={changed}", "version": new_n})
        doc["history"] = hist
        # 边界也在改版时生效（防止 update 塞大文本）
        _check_bounds(doc["goal"], doc.get("fixed_params") or {}, doc["name"])
        doc["template_digest"] = template_digest(doc)
        issues = validate_template(doc)
        if issues:
            _raise_issues(issues, "NF-PTM-001")
        write_json_atomic(np, doc, canonical=True)
        eff = copy.deepcopy(doc)
        return {"action": "versioned" if cur["status"] == "locked" else "updated", "template": eff,
                "version": new_n, "previous_version": latest, "template_digest": doc["template_digest"],
                "path": str(np), "template_id": template_id}


def lock_template(root: Path, template_id: str, *, version: int | None = None, by: str = "", reason: str = "",
                  at: str | None = None, expected_version: int | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise AppError("NF-PTM-006", message="lock 是写操作，必须显式 --confirm", fix="加 --confirm；失败不写锁记录", path="$.confirm")
    if not isinstance(by, str) or not by.strip():
        raise AppError("NF-PTM-006", message="lock 需要具名 --by（留痕）", fix="补 --by <who>；失败不写锁记录", path="$.by")
    if not isinstance(reason, str):
        raise AppError("NF-PTM-006", message="lock --reason 必须是字符串", fix="给 --reason <为什么锁定>", path="$.reason")
    root = Path(root)
    _check_template_id(template_id)
    with _write_lock(root, template_id):
        loaded = _load_effective(root, template_id, None)
        latest = loaded["latest_version"]
        if expected_version is not None and expected_version != latest:
            raise AppError("NF-PTM-009", message=f"expected version={expected_version}，实际最新 version={latest}",
                           fix="用 show 读最新版后带正确的 --if-match-version 重试", path="$.version")
        target = latest if version is None else version
        if target != latest:
            raise AppError("NF-PTM-014", message=f"只能锁定最新版（最新 v{latest}，请求 v{target}）",
                           fix="先 show 确认最新版；旧版已不可变无需再锁", path="$.version")
        stored = loaded["stored"]
        if loaded["lock"] is not None and loaded["unlock"] is None:
            rec = loaded["lock"]
            return {"action": "already", "lock": rec, "lock_digest": rec["lock_digest"], "template": loaded["template"],
                    "version": target, "template_id": template_id, "path": str(lock_path(root, template_id, target))}
        if loaded["unlock"] is not None:
            raise AppError("NF-PTM-014", message=f"模板 {template_id} v{target} 已显式解锁并有留痕；不能再次锁定同一草稿版本",
                           fix="用 update 生成新版本后再 lock", path="$.status")
        ts = at or now_iso()
        rec = {"schema": LOCK_SCHEMA, "template_id": template_id, "version": target,
               "template_digest": stored["template_digest"], "locked_at": ts, "locked_by": by.strip(),
               "reason": reason.strip()}
        rec["lock_digest"] = digest(rec)
        lp = lock_path(root, template_id, target)
        if lp.exists():
            raise AppError("NF-PTM-009", message=f"锁记录已存在: {lp}", fix="检查 show；不要覆盖锁记录", path=str(lp))
        write_json_atomic(lp, rec, canonical=True)
        eff = copy.deepcopy(loaded["template"])
        eff["status"] = "locked"
        eff["locked_at"] = rec["locked_at"]
        eff["locked_by"] = rec["locked_by"]
        return {"action": "locked", "lock": rec, "lock_digest": rec["lock_digest"], "template": eff,
                "version": target, "template_id": template_id, "path": str(lp)}


def unlock_template(root: Path, template_id: str, *, version: int | None = None, by: str = "", reason: str = "",
                    at: str | None = None, expected_version: int | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise AppError("NF-PTM-006", message="unlock 是写操作，必须显式 --confirm", fix="加 --confirm；失败不写解锁记录", path="$.confirm")
    if not isinstance(by, str) or not by.strip():
        raise AppError("NF-PTM-006", message="unlock 需要具名 --by（留痕）", fix="补 --by <who>", path="$.by")
    if not isinstance(reason, str) or not reason.strip():
        raise AppError("NF-PTM-006", message="unlock 需要非空 --reason（留痕）", fix="补 --reason <为什么要解除锁定>", path="$.reason")
    root = Path(root)
    _check_template_id(template_id)
    with _write_lock(root, template_id):
        loaded = _load_effective(root, template_id, None)
        latest = loaded["latest_version"]
        if expected_version is not None and expected_version != latest:
            raise AppError("NF-PTM-009", message=f"expected version={expected_version}，实际最新 version={latest}",
                           fix="用 show 读最新版后带正确的 --if-match-version 重试", path="$.version")
        target = latest if version is None else version
        if target != latest:
            raise AppError("NF-PTM-014", message=f"只能解锁最新版（最新 v{latest}，请求 v{target}）", fix="先 show 确认最新版", path="$.version")
        if loaded["lock"] is None or loaded["unlock"] is not None:
            raise AppError("NF-PTM-014", message=f"模板 {template_id} v{target} 当前不是 locked，不能 unlock",
                           fix="用 show 查看 status；只有已锁版可显式解锁", path="$.status")
        stored = loaded["stored"]
        ts = at or now_iso()
        rec = {"schema": UNLOCK_SCHEMA, "template_id": template_id, "version": target,
               "template_digest": stored["template_digest"], "unlocked_at": ts, "unlocked_by": by.strip(),
               "reason": reason.strip(), "original_lock_digest": loaded["lock"]["lock_digest"]}
        rec["unlock_digest"] = digest(rec)
        up = unlock_path(root, template_id, target)
        if up.exists():
            raise AppError("NF-PTM-009", message=f"解锁记录已存在: {up}", fix="不要覆盖解锁记录", path=str(up))
        write_json_atomic(up, rec, canonical=True)
        eff = copy.deepcopy(loaded["template"])
        eff["status"] = "draft"
        eff["locked_at"] = None
        eff["locked_by"] = None
        return {"action": "unlocked", "unlock": rec, "unlock_digest": rec["unlock_digest"], "lock": loaded["lock"],
                "template": eff, "version": target, "template_id": template_id, "path": str(up)}


# --------------------------------------------------------------------------- instantiate

def _new_order_id(root: Path) -> str:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    for _ in range(8):
        cand = f"po_{stamp}-{secrets.token_hex(3)}"
        if not (Path(root) / "orders" / f"{cand}.json").exists():
            return cand
    raise AppError("NF-E-004", message="生成唯一生产单 id 失败（重试 8 次）", fix="手工传 --order-id po_...")


def _input_digest(value: str, kind: str, root: Path) -> tuple[str | None, str]:
    """返回 (uri, digest)。text/string 只存摘要不存原文（uri=null）；file 能在本地解析时按文件字节摘要。"""
    if kind == "text":
        return None, hashlib.sha256(value.encode("utf-8")).hexdigest()
    if kind == "file":
        for base in (Path.cwd(), Path(root)):
            p = Path(value)
            if not p.is_absolute():
                p = base / p
            try:
                if p.is_file():
                    return value, hashlib.sha256(p.read_bytes()).hexdigest()
            except OSError:
                pass
        return value, hashlib.sha256(value.encode("utf-8")).hexdigest()
    return value, hashlib.sha256(value.encode("utf-8")).hexdigest()


def instantiate_template(root: Path, template_id: str, inputs: Any, *, version: int | None = None,
                         params: Any = None, title: str | None = None, order_id: str | None = None,
                         by: str = "user", at: str | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise AppError("NF-PTM-006", message="instantiate 会新建 order 文件，必须显式 --confirm", fix="加 --confirm；失败不产生任何 order 文件", path="$.confirm")
    root = Path(root)
    _check_template_id(template_id)
    loaded = _load_effective(root, template_id, version)
    tpl = loaded["template"]
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise AppError("NF-PTM-013", message="--params 必须是 JSON object", fix="传 {key: value} 或省略", path="$.params")
    if inputs is None:
        inputs = {}
    if not isinstance(inputs, dict):
        raise AppError("NF-PTM-012", message="--inputs 必须是 JSON object（{slot: 非空字符串}）", fix='传 {"brief": "..."}；--inputs 可给 JSON 文件或内联 JSON', path="$.inputs")

    slot_list = tpl.get("slots") or []
    declared = {s["name"]: s for s in slot_list}
    issues: list[dict] = []
    # unknown / extra
    unknown = [k for k in inputs.keys() if k not in declared]
    for k in unknown:
        issues.append({"code": "NF-PTM-011", "slot": k, "path": f"$.inputs.{k}",
                       "message": f"未知/多余输入槽位: {k!r}（模板未声明）",
                       "fix": f"删除 {k!r}；只传模板声明的槽位: {', '.join(sorted(declared))}"})
    # type errors
    bad_type = []
    for k in inputs.keys():
        if k not in declared:
            continue
        slot = declared[k]
        v = inputs[k]
        ok = isinstance(v, str) and bool(v.strip())
        if not ok:
            bad_type.append(k)
            actual = "null" if v is None else ("bool" if isinstance(v, bool) else type(v).__name__)
            issues.append({"code": "NF-PTM-012", "slot": k, "path": f"$.inputs.{k}",
                           "message": f"槽位 {k} 类型不符：type={slot.get('type')} 要求非空字符串，实际为 {actual}",
                           "fix": f'在 --inputs 传 "{k}": "<非空字符串>"（{slot.get("type")} 引用/文本）'})
    # missing / defaults
    missing: list[str] = []
    filled: list[str] = []
    defaulted: list[str] = []
    effective_values: dict[str, str] = {}
    for slot in slot_list:
        name = slot["name"]
        if name in inputs:
            # 提供了值：合法则生效；类型错已记 NF-PTM-012，不再同时当"缺失"报 010。
            if name not in bad_type and name in declared:
                effective_values[name] = inputs[name]
                filled.append(name)
        elif "default" in slot and slot.get("default") is not None:
            effective_values[name] = slot["default"]
            defaulted.append(name)
        elif slot.get("required"):
            missing.append(name)
            issues.append({"code": "NF-PTM-010", "slot": name, "path": f"$.inputs.{name}",
                           "message": f"缺少必填输入槽位: {name}（type={slot.get('type')}）",
                           "fix": f'在 --inputs 中提供 "{name}": "<非空字符串>"（type={slot.get("type")}）；或更新模板为该槽位声明 default'})
    if issues:
        primary = "NF-PTM-010" if missing else ("NF-PTM-011" if unknown else "NF-PTM-012")
        first = next((i for i in issues if i["code"] == primary), issues[0])
        raise AppError(primary, message=first["message"] + f"（共 {len(issues)} 条输入问题，未生成 order）",
                       fix=first["fix"], path=first["path"],
                       result={"issues": issues, "missing": missing, "unknown": unknown, "type_errors": bad_type, "order_written": False})
    # fixed params cannot be overridden
    fixed = tpl.get("fixed_params") or {}
    conflicts = [k for k in params.keys() if k in fixed]
    if conflicts:
        k = conflicts[0]
        issues = [{"code": "NF-PTM-013", "path": f"$.params.{k}",
                   "message": f"参数 {k!r} 是模板固定参数（fixed_params），不允许用 --params 覆盖",
                   "fix": "删掉该 key；固定参数由模板继承，只能在 --params 里加固定参数之外的新参数"} for k in conflicts]
        raise AppError("NF-PTM-013", message=issues[0]["message"], fix=issues[0]["fix"], path=issues[0]["path"], result={"issues": issues})
    merged_params = copy.deepcopy(fixed)
    for k, v in params.items():
        merged_params[k] = copy.deepcopy(v)
    try:
        canonical_bytes(merged_params)
    except CanonicalError as exc:
        raise AppError("NF-PTM-013", message=f"参数不可 canonical（禁浮点/非字符串键）: {exc}", fix="只传整数/字符串/布尔/null/数组/对象，不用浮点", path="$.params") from exc

    oid = order_id or _new_order_id(root)
    if not ORDER_ID_RE.fullmatch(oid):
        raise AppError("NF-PTM-001", message=f"新 order id 不合法: {oid!r}", fix="给 po_... 或省略让 CLI 生成", path="$.order_id")
    ts = at or now_iso()
    actor = (by or "user").strip() or "user"
    order_inputs = []
    for slot in slot_list:
        name = slot["name"]
        if name not in effective_values:
            continue
        value = effective_values[name]
        kind = "text" if slot.get("type") == "string" else slot.get("type")
        uri, dg = _input_digest(value, kind, root)
        order_inputs.append({"slot": name, "uri": uri, "digest": dg, "kind": kind})
    prov = {"id": tpl["id"], "version": loaded["version"], "template_digest": tpl["template_digest"], "status": tpl["status"]}
    title_final = title.strip() if isinstance(title, str) and title.strip() else tpl["name"]
    order = {
        "schema": "nf-production-order/1",
        "id": oid,
        "revision": 1,
        "title": title_final,
        "state": "draft",
        "intent": tpl["goal"],
        "inputs": order_inputs,
        "recipe": copy.deepcopy(tpl["recipe"]),
        "parameters": merged_params,
        "targets": copy.deepcopy(tpl.get("targets") or []),
        "gates": copy.deepcopy(tpl.get("gates") or []),
        "runs": [],
        "tags": [f"production-template:{tpl['id']}@v{loaded['version']}:{tpl['template_digest']}"],
        "release_digest": None,
        "created_at": ts,
        "updated_at": ts,
        "history": [{
            "at": ts, "actor": actor, "action": "created", "revision": 1,
            "detail": (f"from production-template {tpl['id']}@v{loaded['version']} "
                       f"template_digest={tpl['template_digest']} source_order={tpl['source']['order_id']} "
                       f"source_order_digest={tpl['source']['order_digest']}"),
        }],
    }
    try:
        canonical_bytes(order)
    except CanonicalError as exc:
        raise AppError("NF-PTM-015", message=f"生成的生产单不可 canonical: {exc}", fix="检查模板 fixed_params/targets 是否含浮点", path="$") from exc
    try:
        chk = core.call_ok("order-check", {"order": order})
    except AppError as exc:
        raise AppError("NF-PTM-015", message=f"生成的生产单未通过 nf-production-order/1 校验: {exc.message}",
                       fix="检查模板 recipe/targets/gates/fixed_params 与 schema", path=exc.path) from exc
    if not chk.get("valid"):
        issue = (chk.get("issues") or [{}])[0]
        raise AppError("NF-PTM-015", message=f"生成的生产单未通过 nf-production-order/1 校验: {issue.get('message', '未知 issue')}",
                       fix="修复模板字段后重试", path=issue.get("path"), result={"issues": chk.get("issues")})
    orders_dir = root / "orders"
    ensure_dir(orders_dir)
    op = orders_dir / f"{oid}.json"
    with _lock_order_file(root, oid):
        if op.exists():
            raise AppError("NF-ORD-009", message=f"生产单已存在: {op}", fix="换 --order-id；已有单请 order show/edit", path=str(op))
        write_json_atomic(op, order, canonical=True)
    return {
        "action": "instantiated",
        "order": order,
        "order_path": str(op),
        "order_id": oid,
        "canonical_digest": digest(order),
        "source_template": prov,
        "template": {"id": tpl["id"], "version": loaded["version"], "template_digest": tpl["template_digest"], "status": tpl["status"]},
        "filled_slots": sorted(filled),
        "defaulted_slots": sorted(defaulted),
        "order_written": True,
    }
