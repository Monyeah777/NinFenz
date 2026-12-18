"""V7-07 生产单冻结与解冻（nf-order-freeze/1）纯 Python 引擎。

已交付/已审（state=released|closed）的 nf-production-order/1 可由具名人类以原因冻结：
记录 order_digest / order_revision / order_state_at_freeze / 部分产物（targets+runs）摘要基线、
frozen_by/frozen_at/reason 与 status(active|released)；同一订单同时至多一个 active 冻结，
同一订单的多次冻结通过 previous_freeze_id/previous_freeze_digest 串成 append-only 链。
冻结生效后 guard 拒绝改变同一订单 digest 的写入并返回冻结 id/人/原因与派生替代动作
（V7-04 order-branch create / V7-02 production-series next）；未冻结、未变或无关订单允许。
解冻必须 owner/release_manager 角色 + 具名人类 + 非空原因 + confirm，追加 history 不覆盖旧事件，
旧 freeze 记录保留可查；解冻后可改/可再次冻结。记录 freeze_digest 防篡改。
纯 Python CLI/模块：不新增 Rust op / capability-registry entry / MCP 工具 / Studio 页。
"""
from __future__ import annotations

import copy
import datetime
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from . import core
from .canonical import CanonicalError, digest, loads_strict
from .errors import AppError
from .io_utils import ensure_dir, read_json, write_json_atomic
from .paths import schema_dir

RECORD_SCHEMA = "nf-order-freeze/1"
ACTION_SCHEMA = "nf-order-freeze-action/1"
SHOW_SCHEMA = "nf-order-freeze-show/1"
ORDER_SHOW_SCHEMA = "nf-order-freeze-order-show/1"
LIST_SCHEMA = "nf-order-freeze-list/1"
VERIFY_SCHEMA = "nf-order-freeze-verify/1"
GUARD_SCHEMA = "nf-order-freeze-check-change/1"

FREEZE_ID_RE = re.compile(r"^of_[a-z0-9][a-z0-9-]{1,62}$")
ORDER_ID_RE = re.compile(r"^po_[a-z0-9][a-z0-9-]{1,62}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

# 可冻结状态（实际 nf-production-order/1 状态机：draft → released → closed → archived）。
# 已审/已交付对应已 release（已审并冻结内容）或已 close（交付关闭）；draft/archived 拒绝冻结。
ELIGIBLE_STATES = ("released", "closed")
# 解冻授权角色显式允许表（声明式 principal.role，不是完整账号系统）。
UNFREEZE_ROLES = ("owner", "release_manager")
UNFREEZE_PERMISSION = "order-freeze.unfreeze"
VALID_CODES = tuple(f"NF-FRZ-{i:03d}" for i in range(1, 14))
_NON_HUMAN_PREFIXES = ("ai:", "bot:", "agent:", "machine:", "service:", "robot:")


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")


def record_schema_path() -> Path:
    return schema_dir() / "order-freeze" / "nf-order-freeze.schema.json"


# --------------------------------------------------------------------------- digests

def record_digest(doc: dict) -> str:
    """freeze_digest = sha256(canonical(record 去掉 freeze_digest))。"""
    return digest({k: v for k, v in doc.items() if k != "freeze_digest"})


# --------------------------------------------------------------------------- issues / schema

def _issue(code: str, path: str, message: str, fix: str = "") -> dict:
    return {"code": code if code in VALID_CODES else "NF-FRZ-001", "path": path, "message": message,
            "fix": fix or "按 app/schema/order-freeze/nf-order-freeze.schema.json 与 nf order-freeze --help 修复；不要手改 order-freezes/ 记录"}


def _error_from_issues(issues: list[dict], default_code: str = "NF-FRZ-001") -> AppError:
    first = issues[0]
    code = first.get("code") if first.get("code") in VALID_CODES else default_code
    return AppError(code, message=f"{first.get('message', '冻结记录不合法')}（共 {len(issues)} 条）",
                    fix=first.get("fix") or "按 issues[].path/fix 修复；不要手改冻结记录", path=first.get("path"),
                    result={"issues": issues})


def _schema_issues(path: Path, doc: Any, code: str) -> list[dict]:
    if not isinstance(doc, dict):
        return [_issue(code, "$", "顶层必须是 JSON object")]
    if not path.is_file():
        return [_issue(code, "$", f"schema 缺失: {path}")]
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [_issue(code, "$", f"schema 不可读: {exc}")]
    try:
        from jsonschema import Draft202012Validator  # noqa: PLC0415
    except ImportError:  # pragma: no cover - 运行环境有 jsonschema
        return []
    out: list[dict] = []
    for e in sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda x: list(x.absolute_path)):
        p = "$" + "".join(f"[{x}]" if isinstance(x, int) else f".{x}" for x in e.absolute_path)
        out.append(_issue(code, p, e.message))
    return out


def validate_record_schema(doc: Any) -> list[dict]:
    return _schema_issues(record_schema_path(), doc, "NF-FRZ-001")


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _nonblank(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _principal_ok(p: Any) -> bool:
    return (isinstance(p, dict) and p.get("kind") == "human" and _nonblank(p.get("id")) and _nonblank(p.get("name"))
            and (p.get("role") is None or _nonblank(p.get("role"))))


def validate_record(doc: Any) -> list[dict]:
    """schema + 语义不变量 + freeze_digest 复算。空列表 = 合法。"""
    issues = validate_record_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    try:
        canonical_text = digest(doc)
    except CanonicalError as exc:
        issues.append(_issue("NF-FRZ-001", "$", f"冻结记录不可 canonical（禁浮点/非字符串键）: {exc}"))
        return issues
    # tamper 优先：只要 freeze_digest 不符就按 003 fail-closed（exit 3），不再报告下游语义噪音。
    try:
        recomputed = record_digest(doc)
    except CanonicalError as exc:
        return [_issue("NF-FRZ-003", "$.freeze_digest", f"freeze_digest 不可复算: {exc}")]
    if doc.get("freeze_digest") != recomputed:
        return [_issue("NF-FRZ-003", "$.freeze_digest",
                       f"freeze_digest 不符：声明={doc.get('freeze_digest')} 复算={recomputed}（冻结记录被改/损坏）",
                       "不要手改冻结记录；从可信备份恢复；如记录损坏无法恢复，按 nf order-freeze --help 重新冻结/解冻留痕")]
    try:
        ad = digest(doc.get("artifacts"))
    except CanonicalError as exc:
        issues.append(_issue("NF-FRZ-001", "$.artifacts", f"artifacts 不可 canonical: {exc}"))
    else:
        if doc.get("artifacts_digest") != ad:
            issues.append(_issue("NF-FRZ-001", "$.artifacts_digest", f"artifacts_digest 与 artifacts 不一致：声明={doc.get('artifacts_digest')} 复算={ad}"))
    if not _principal_ok(doc.get("frozen_by")):
        issues.append(_issue("NF-FRZ-001", "$.frozen_by", "frozen_by 必须带非空 id/name 且 kind=human 的具名人类 principal"))
    prev_id = doc.get("previous_freeze_id")
    prev_digest = doc.get("previous_freeze_digest")
    if (prev_id is None) != (prev_digest is None):
        issues.append(_issue("NF-FRZ-001", "$.previous_freeze_id", "previous_freeze_id 与 previous_freeze_digest 必须同时为 null 或同时非 null"))
    if prev_id is not None and (not isinstance(prev_id, str) or not FREEZE_ID_RE.fullmatch(prev_id)):
        issues.append(_issue("NF-FRZ-001", "$.previous_freeze_id", f"previous_freeze_id 非法: {prev_id!r}"))
    if prev_digest is not None and not _hex64(prev_digest):
        issues.append(_issue("NF-FRZ-001", "$.previous_freeze_digest", "previous_freeze_digest 必须是 64 位小写 hex"))
    history = doc.get("history") or []
    h0 = history[0]
    if (h0.get("event") != "frozen" or h0.get("seq") != 1 or h0.get("at") != doc.get("frozen_at")
            or h0.get("by") != doc.get("frozen_by") or h0.get("reason") != doc.get("reason")
            or h0.get("order_digest") != doc.get("order_digest") or "permission" in h0 or "role" in h0):
        issues.append(_issue("NF-FRZ-001", "$.history[0]", "history[0] 必须是 frozen 事件且与 frozen_at/frozen_by/reason/order_digest 完全一致（不得含 permission/role）"))
    if doc.get("status") == "active":
        if doc.get("unfreeze") is not None:
            issues.append(_issue("NF-FRZ-001", "$.unfreeze", "status=active 时 unfreeze 必须为 null"))
        if len(history) != 1:
            issues.append(_issue("NF-FRZ-001", "$.history", "status=active 时 history 必须只有 1 条 frozen 事件"))
    else:
        u = doc.get("unfreeze")
        if not isinstance(u, dict):
            issues.append(_issue("NF-FRZ-001", "$.unfreeze", "status=released 时 unfreeze 必须是非空对象（by/at/reason/permission/role）"))
        else:
            if u.get("permission") != UNFREEZE_PERMISSION:
                issues.append(_issue("NF-FRZ-001", "$.unfreeze.permission", f"permission 必须为 {UNFREEZE_PERMISSION!r}"))
            if u.get("role") not in UNFREEZE_ROLES:
                issues.append(_issue("NF-FRZ-001", "$.unfreeze.role", f"解冻 role 必须在允许表 {list(UNFREEZE_ROLES)} 内，实际 {u.get('role')!r}"))
            if not _nonblank(u.get("reason")) or not _nonblank(u.get("at")):
                issues.append(_issue("NF-FRZ-001", "$.unfreeze", "unfreeze.at/reason 必须非空"))
            if len(history) != 2:
                issues.append(_issue("NF-FRZ-001", "$.history", "status=released 时 history 必须恰为 2 条 [frozen, unfrozen]（旧事件不得删改）"))
            else:
                h1 = history[1]
                for key in ("at", "by", "reason", "permission", "role"):
                    if h1.get(key) != u.get(key):
                        issues.append(_issue("NF-FRZ-001", f"$.history[1].{key}", f"history[1].{key} 与 unfreeze.{key} 不一致"))
                if (h1.get("event") != "unfrozen" or h1.get("seq") != 2 or h1.get("order_digest") != doc.get("order_digest")):
                    issues.append(_issue("NF-FRZ-001", "$.history[1]", "history[1] 必须是 seq=2 的 unfrozen 事件且 order_digest 等于基线"))
                if not _principal_ok(h1.get("by")) or h1.get("by") != u.get("by"):
                    issues.append(_issue("NF-FRZ-001", "$.history[1].by", "history[1].by 必须是与 unfreeze.by 一致的具名人类 principal"))
    return issues


# --------------------------------------------------------------------------- paths / lock

def freezes_root(root: Path) -> Path:
    return Path(root) / "order-freezes"


def order_dir(root: Path, order_id: str) -> Path:
    return freezes_root(root) / order_id


def freeze_path(root: Path, order_id: str, freeze_id: str) -> Path:
    return order_dir(root, order_id) / f"{freeze_id}.json"


def _freeze_files(root: Path, order_id: str | None = None) -> list[Path]:
    if order_id is not None:
        d = order_dir(root, order_id)
        if not d.is_dir():
            return []
        return sorted(p for p in d.iterdir() if p.is_file() and p.suffix == ".json")
    base = freezes_root(root)
    if not base.is_dir():
        return []
    return sorted(p for p in base.glob("*/*.json") if p.is_file())


@contextmanager
def _write_lock(lock: Path) -> Iterator[Path]:
    ensure_dir(lock.parent)
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise AppError("NF-FRZ-007", message=f"写入锁被占用: {lock}",
                       fix="等另一个写入者完成；确认是残留锁后再删该 .write.lock", path=str(lock)) from exc
    except OSError as exc:
        raise AppError("NF-FRZ-007", message=f"创建写锁失败: {lock}: {exc}", fix="检查数据根权限") from exc
    try:
        os.write(fd, ("{\"pid\": %d, \"at\": \"%s\"}" % (os.getpid(), now_iso())).encode("utf-8"))
    finally:
        os.close(fd)
    try:
        yield lock
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass


# --------------------------------------------------------------------------- read helpers

def _read_freeze_file(path: Path) -> dict:
    if not path.is_file():
        raise AppError("NF-FRZ-002", message=f"冻结记录不存在: {path}", fix="用 nf order-freeze list 查看已有 of_... 冻结记录", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError("NF-FRZ-003", message=f"冻结记录不是合法 JSON（可能被篡改）: {path.name}: {exc.message}",
                       fix="从可信备份恢复；不要手改 order-freezes/ 文件", path=str(path)) from exc
    issues = validate_record(doc)
    if issues:
        raise _error_from_issues(issues)
    assert isinstance(doc, dict)
    if path.stem != doc.get("id"):
        raise AppError("NF-FRZ-003", message=f"冻结记录文件名与 id 不符: {path.name} vs {doc.get('id')!r}",
                       fix="文件名必须是 <of_id>.json；不要改名/伪造", path=str(path))
    if path.parent.name != doc.get("order_id"):
        raise AppError("NF-FRZ-003", message=f"冻结记录所在目录与 order_id 不符: {path.parent.name} vs {doc.get('order_id')!r}",
                       fix="记录必须位于 order-freezes/<order_id>/<of_id>.json；不要移动/伪造", path=str(path))
    return doc


def _chain_records(records: list[dict]) -> list[dict]:
    """按 previous_freeze_id 链接成 root→…→latest 的链；断链/环/多 active 前移一律 NF-FRZ-013。"""
    if not records:
        return []
    by_id: dict[str, dict] = {}
    for r in records:
        if r["id"] in by_id:
            raise AppError("NF-FRZ-013", message=f"同一订单存在重复 freeze id: {r['id']}", fix="从可信备份恢复冻结记录；不要复制/覆盖", path="$")
        by_id[r["id"]] = r
    roots: list[dict] = []
    next_by_prev: dict[str, dict] = {}
    for r in records:
        pid = r.get("previous_freeze_id")
        pd = r.get("previous_freeze_digest")
        if pid is None:
            roots.append(r)
            continue
        prev = by_id.get(pid)
        if prev is None:
            raise AppError("NF-FRZ-013", message=f"冻结链断裂：{r['id']} 的 previous_freeze_id={pid!r} 不存在（旧记录缺失/被删）",
                           fix="从可信备份恢复被删的旧冻结记录；不要断开/重建链", path="$.previous_freeze_id")
        if prev.get("freeze_digest") != pd:
            raise AppError("NF-FRZ-013", message=f"冻结链摘要不符：{r['id']} 指向 {pid} 的 previous_freeze_digest 不等于其 freeze_digest",
                           fix="冻结记录被替换/损坏；从可信备份恢复", path="$.previous_freeze_digest")
        if pid in next_by_prev:
            raise AppError("NF-FRZ-013", message=f"冻结链分叉：{pid} 被 {next_by_prev[pid]['id']} 与 {r['id']} 同时作为前序",
                           fix="同一订单同一时刻只能有一个后续冻结；从可信备份恢复", path="$")
        next_by_prev[pid] = r
    if len(roots) != 1:
        raise AppError("NF-FRZ-013", message=f"冻结链必须有且仅有一个根（previous_freeze_id=null），实际 {len(roots)} 个（环/孤儿）",
                       fix="从可信备份恢复；不要手改 previous_freeze_id", path="$")
    chain: list[dict] = []
    seen: set[str] = set()
    cur: dict | None = roots[0]
    while cur is not None:
        if cur["id"] in seen:
            raise AppError("NF-FRZ-013", message=f"冻结链成环: {cur['id']}", fix="从可信备份恢复", path="$")
        seen.add(cur["id"])
        chain.append(cur)
        cur = next_by_prev.get(cur["id"])
    if len(chain) != len(records):
        raise AppError("NF-FRZ-013", message=f"冻结链未覆盖全部记录：链上 {len(chain)} 条 / 磁盘 {len(records)} 条（环/孤儿）",
                       fix="从可信备份恢复；不要手改 previous_freeze_id", path="$")
    for i, r in enumerate(chain):
        if r.get("status") == "active" and i != len(chain) - 1:
            raise AppError("NF-FRZ-013", message=f"同一订单存在多个 active 冻结或 active 后仍有后续记录：{r['id']} 不是链尾",
                           fix="同一订单一次只能有一个 active 冻结；从可信备份恢复", path="$")
    return chain


def _strict_chain_for_order(root: Path, order_id: str) -> list[dict]:
    if not ORDER_ID_RE.fullmatch(order_id or ""):
        raise AppError("NF-FRZ-011", message=f"生产单 id 不合法: {order_id!r}", fix="给 po_... 生产单 id", path="$.order_id")
    records: list[dict] = []
    for p in _freeze_files(Path(root), order_id):
        records.append(_read_freeze_file(p))
    return _chain_records(records)


def _load_order(root: Path, order_id: Any) -> tuple[dict, str, Path]:
    if not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id):
        raise AppError("NF-FRZ-004", message=f"生产单 id 不合法或不存在: {order_id!r}", fix="用 nf order list 查看已有 po_... 生产单 id", path="$.order_id")
    path = Path(root) / "orders" / f"{order_id}.json"
    if not path.is_file():
        raise AppError("NF-FRZ-004", message=f"生产单不存在: {path}", fix="用 nf order list 查看已有 po_... 生产单 id；或先 nf order new 建单", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError("NF-FRZ-004", message=f"生产单不是合法 JSON: {path.name}: {exc.message}", fix="从备份恢复该生产单", path=str(path)) from exc
    if not isinstance(doc, dict):
        raise AppError("NF-FRZ-004", message=f"生产单顶层不是对象: {path.name}", fix="检查生产单文件", path=str(path))
    if doc.get("id") != order_id:
        raise AppError("NF-FRZ-004", message=f"生产单文件名与 id 不符: {path.name} vs {doc.get('id')!r}", fix="不要改名冒充生产单", path=str(path))
    try:
        dgst = digest(doc)
    except CanonicalError as exc:
        raise AppError("NF-FRZ-005", message=f"生产单不可 canonical: {path.name}: {exc}", fix="修复生产单字段（禁浮点/非字符串键）", path=str(path)) from exc
    try:
        chk = core.call_ok("order-check", {"order": doc})
    except AppError as exc:
        raise AppError("NF-FRZ-005", message=f"生产单未通过 nf-production-order/1 校验: {exc.message}", fix="先按 nf order check 修好该单", path=exc.path) from exc
    if not chk.get("valid"):
        issue = (chk.get("issues") or [{}])[0]
        raise AppError("NF-FRZ-005", message=f"生产单未通过 nf-production-order/1 校验: {issue.get('message', '未知 issue')}",
                       fix="先按 path 修复该生产单；冻结不接受坏单", path=issue.get("path"), result={"issues": chk.get("issues")})
    return doc, dgst, path


def _try_live_order(root: Path, order_id: str) -> dict:
    path = Path(root) / "orders" / f"{order_id}.json"
    out: dict[str, Any] = {"order_id": order_id, "exists": path.is_file(), "path": str(path)}
    if not path.is_file():
        out["valid"] = False
        out["current_digest"] = None
        return out
    try:
        doc = read_json(path)
    except AppError as exc:
        out.update({"valid": False, "current_digest": None, "error": exc.message})
        return out
    if not isinstance(doc, dict):
        out.update({"valid": False, "current_digest": None, "error": "顶层不是 JSON object"})
        return out
    out["state"] = doc.get("state")
    out["revision"] = doc.get("revision")
    out["title"] = doc.get("title")
    try:
        out["current_digest"] = digest(doc)
    except CanonicalError as exc:
        out.update({"valid": False, "current_digest": None, "error": f"不可 canonical: {exc}"})
        return out
    try:
        chk = core.call_ok("order-check", {"order": doc})
    except AppError as exc:
        out.update({"valid": False, "error": exc.message})
        return out
    out["valid"] = bool(chk.get("valid"))
    if not out["valid"]:
        out["issues"] = chk.get("issues") or []
    return out


# --------------------------------------------------------------------------- artifacts / principal

def snapshot_artifacts(doc: dict) -> dict:
    """产物/目标引用基线：订单内 targets 与 runs 的逐项 canonical 摘要（不改订单/不读外部文件）。"""
    items: list[dict] = []
    for i, t in enumerate(doc.get("targets") or []):
        ref = str(t.get("form") or t.get("format") or f"targets[{i}]") if isinstance(t, dict) else f"targets[{i}]"
        items.append({"kind": "target", "ref": ref, "digest": digest(t)})
    for i, r in enumerate(doc.get("runs") or []):
        ref = str(r.get("run_id") or r.get("run_dir") or f"runs[{i}]") if isinstance(r, dict) else f"runs[{i}]"
        items.append({"kind": "run", "ref": ref, "digest": digest(r)})
    return {"artifacts": items, "artifacts_digest": digest(items), "count": len(items)}


def build_principal(by: Any, name: Any = None, role: Any = None) -> tuple[dict | None, str | None]:
    if not isinstance(by, str) or not by.strip():
        return None, "缺具名人类 --by（如 human:alice / user:alice；接受省略 --name 时取 id 冒号后的名字）"
    pid = by.strip()
    low = pid.lower()
    if any(low.startswith(p) for p in _NON_HUMAN_PREFIXES):
        return None, f"--by={pid!r} 是机器/AI 身份；冻结/解冻只接受具名人类 principal（kind=human）"
    short = pid.split(":", 1)[1].strip() if ":" in pid else pid
    if not short:
        return None, f"--by={pid!r} 缺少可读人名部分"
    nm = (str(name).strip() if name is not None else "") or short
    p: dict[str, Any] = {"id": pid, "kind": "human", "name": nm}
    if role is not None and str(role).strip():
        p["role"] = str(role).strip()
    return p, None


def _clean_at(at: Any) -> str | None:
    if at is None:
        return now_iso()
    if not isinstance(at, str) or not at.strip():
        return None
    return at.strip()


def update_alternatives(order_id: str, freeze_id: str | None = None) -> list[dict]:
    return [
        {"action": "order-branch create", "engine": "V7-04", "idempotent_source": True,
         "command": f"nf order-branch create --from {order_id} --overrides '<JSON整字段替换>' --confirm",
         "effect": "从冻结单派生全新独立 draft 支线订单（新 po_ id/revision=1/runs=[]），冻结原单字节与 digest 永不变"},
        {"action": "production-series next", "engine": "V7-02", "idempotent_source": True,
         "command": f"nf production-series next --from {order_id} --overrides '<JSON整字段替换>' --confirm",
         "effect": "在所属系列中继承冻结单并只改差异，生成全新 draft 下一版；冻结原单字节与 digest 永不变",
         "prerequisite": f"若 {order_id} 尚未入系列：先 nf production-series create --from-order {order_id} --name '<系列名>' --confirm（只写系列台账，不改原单）"},
    ]


def _unfreeze_alt(order_id: str, freeze_id: str) -> dict:
    return {"action": "order-freeze unfreeze", "allowed_roles": list(UNFREEZE_ROLES),
            "command": f"nf order-freeze unfreeze {freeze_id} --by <human:...> --role owner --reason '<原因>' --confirm",
            "effect": "owner/release_manager 显式解冻并追加 history（旧事件保留），之后才可原地修改"}


def _frozen_message(action: str, order_id: str, rec: dict, extra: str = "") -> str:
    by = rec["frozen_by"]
    by_text = f"{by.get('name')}<{by.get('id')}>"
    msg = (f"生产单 {order_id} 处于 active 冻结 {rec['id']}（frozen_by={by_text}，frozen_at={rec['frozen_at']}，"
           f"reason={rec['reason']!r}）：{action} 会改变冻结基线 {rec['order_digest']}，已拒绝且零写。{extra}")
    return msg


def _frozen_denial_result(order_id: str, rec: dict, current_digest: str | None, proposed_digest: str | None, *, op: str, extra: dict | None = None) -> dict:
    out = {"schema": GUARD_SCHEMA, "allowed": False, "denied": True, "code": "NF-FRZ-008",
           "order_id": order_id, "op": op, "freeze_id": rec["id"], "frozen_by": rec["frozen_by"],
           "frozen_at": rec["frozen_at"], "reason": rec["reason"], "freeze_digest": rec["freeze_digest"],
           "baseline_digest": rec["order_digest"], "current_digest": current_digest, "proposed_digest": proposed_digest,
           "alternatives": update_alternatives(order_id, rec["id"]),
           "unfreeze": _unfreeze_alt(order_id, rec["id"]), "order_written": False}
    if extra:
        out.update(extra)
    return out


def _raise_frozen_change(order_id: str, rec: dict, current_digest: str | None, proposed_digest: str | None, *, op: str, extra: dict | None = None) -> None:
    res = _frozen_denial_result(order_id, rec, current_digest, proposed_digest, op=op, extra=extra)
    msg = _frozen_message(op, order_id, rec,
                          f"要改请派生新版本：nf order-branch create --from {order_id} … 或 nf production-series next --from {order_id} …（原冻结单不变）；或由 owner/release_manager 显式解冻。")
    raise AppError("NF-FRZ-008", message=msg,
                   fix=f"派生新版本：nf order-branch create --from {order_id} --overrides '<JSON>' --confirm 或 nf production-series next --from {order_id} --overrides '<JSON>' --confirm；解冻：nf order-freeze unfreeze {rec['id']} --by <human> --role owner --reason '<原因>' --confirm",
                   path="$.order_id", result=res)


def _raise_drift(order_id: str, rec: dict, current_digest: str | None, *, what: str, live_error: str | None = None) -> None:
    by = rec["frozen_by"]
    msg = (f"生产单 {order_id} 在 active 冻结 {rec['id']}（frozen_by={by.get('name')}<{by.get('id')}>，reason={rec['reason']!r}）期间内容基线不一致："
           f"冻结时 order_digest={rec['order_digest']}，当前 digest={current_digest}" + (f"（{live_error}）" if live_error else "") + f"；{what} 按 tamper fail-closed。")
    res = {"schema": GUARD_SCHEMA, "allowed": False, "denied": True, "code": "NF-FRZ-012", "order_id": order_id,
           "freeze_id": rec["id"], "frozen_by": rec["frozen_by"], "frozen_at": rec["frozen_at"], "reason": rec["reason"],
           "baseline_digest": rec["order_digest"], "current_digest": current_digest, "proposed_digest": None,
           "alternatives": update_alternatives(order_id, rec["id"]), "order_written": False}
    raise AppError("NF-FRZ-012", message=msg,
                   fix="不要原地改已冻结订单；从可信备份恢复订单到冻结基线（恢复前不能解冻）；确需变更请先恢复再走派生新版本或合规解冻",
                   path="$.order_digest", result=res)


# --------------------------------------------------------------------------- S2 freeze

def _creation_id(rec: dict) -> str:
    body = {k: rec[k] for k in ("order_id", "order_digest", "order_revision", "order_state_at_freeze", "frozen_at",
                                "frozen_by", "reason", "previous_freeze_id", "previous_freeze_digest", "artifacts_digest")}
    return "of_" + digest(body)[:16]


def freeze_order(root: Path, order_id: Any, *, reason: Any, by: Any, by_name: Any = None, role: Any = None,
                 at: Any = None, confirm: bool = False, freeze_id: Any = None) -> dict:
    root = Path(root)
    if not confirm:
        raise AppError("NF-FRZ-006", message="order-freeze freeze 必须显式 --confirm",
                       fix="加 --confirm、非空 --reason、具名人类 --by（如 human:alice）；失败零写", path="$.confirm",
                       result={"order_written": False, "freeze_written": False})
    if not _nonblank(reason):
        raise AppError("NF-FRZ-006", message="order-freeze freeze 必须给非空 --reason",
                       fix="补 --reason '冻结原因'；失败零写", path="$.reason", result={"order_written": False, "freeze_written": False})
    principal, perr = build_principal(by, by_name, role)
    if principal is None:
        raise AppError("NF-FRZ-006", message=f"order-freeze freeze 需要具名人类 --by：{perr}",
                       fix="传 --by human:alice [--name Alice] [--role owner]；机器身份拒绝；失败零写", path="$.frozen_by",
                       result={"order_written": False, "freeze_written": False})
    ts = _clean_at(at)
    if ts is None:
        raise AppError("NF-FRZ-006", message="--at 必须是非空 ISO8601 字符串", fix="省略 --at 或给非空 ISO8601 时间", path="$.at",
                       result={"order_written": False, "freeze_written": False})
    if freeze_id is not None and (not isinstance(freeze_id, str) or not FREEZE_ID_RE.fullmatch(freeze_id)):
        raise AppError("NF-FRZ-011", message=f"--id 冻结 id 不合法: {freeze_id!r}", fix="给 of_... 或省略（自动生成 of_<16hex>）", path="$.id")
    # 先完成一切可失败校验（零写）。
    doc, odigest, opath = _load_order(root, order_id)
    state = doc.get("state")
    if state not in ELIGIBLE_STATES:
        raise AppError("NF-FRZ-005", message=f"生产单 {order_id} state={state!r} 不可冻结：只允许 {list(ELIGIBLE_STATES)}（已审 released/已交付 closed）；draft/archived 拒绝",
                       fix="先走既有 nf order release / close 生命周期到 released|closed 再冻结；draft 内容请继续编辑或派生", path="$.order_id",
                       result={"order_id": order_id, "state": state, "eligible_states": list(ELIGIBLE_STATES), "order_written": False, "freeze_written": False})
    chain = _strict_chain_for_order(root, order_id)
    if chain and chain[-1].get("status") == "active":
        active = chain[-1]
        raise AppError("NF-FRZ-007", message=f"生产单 {order_id} 已有 active 冻结 {active['id']}（frozen_by={active['frozen_by']['name']}，reason={active['reason']!r}）；同一订单一次只允许一个 active 冻结",
                       fix=f"先由 owner/release_manager 执行 nf order-freeze unfreeze {active['id']} --by <human> --role owner --reason '<原因>' --confirm，再重新冻结", path="$.order_id",
                       result={"order_id": order_id, "active_freeze_id": active["id"], "order_written": False, "freeze_written": False})
    prev = chain[-1] if chain else None
    arts = snapshot_artifacts(doc)
    rec: dict[str, Any] = {
        "schema": RECORD_SCHEMA,
        "id": freeze_id or "of_pending",
        "order_id": order_id,
        "order_digest": odigest,
        "order_revision": doc.get("revision"),
        "order_state_at_freeze": state,
        "artifacts": arts["artifacts"],
        "artifacts_digest": arts["artifacts_digest"],
        "status": "active",
        "frozen_by": principal,
        "frozen_at": ts,
        "reason": reason.strip() if isinstance(reason, str) else reason,
        "unfreeze": None,
        "history": [{"seq": 1, "event": "frozen", "at": ts, "by": principal, "reason": reason.strip() if isinstance(reason, str) else reason, "order_digest": odigest}],
        "previous_freeze_id": prev["id"] if prev else None,
        "previous_freeze_digest": prev["freeze_digest"] if prev else None,
    }
    if not freeze_id:
        rec["id"] = _creation_id(rec)
    rec["freeze_digest"] = record_digest(rec)
    issues = validate_record(rec)
    if issues:
        raise _error_from_issues(issues)
    dest = freeze_path(root, order_id, rec["id"])
    ensure_dir(order_dir(root, order_id))
    with _write_lock(order_dir(root, order_id) / ".write.lock"):
        doc2, odigest2, opath2 = _load_order(root, order_id)
        if doc2.get("state") not in ELIGIBLE_STATES:
            raise AppError("NF-FRZ-005", message=f"生产单 {order_id} state={doc2.get('state')!r} 在写入前变为不可冻结", fix="重新查看状态后再冻结", path="$.order_id")
        chain2 = _strict_chain_for_order(root, order_id)
        if chain2 and chain2[-1].get("status") == "active":
            raise AppError("NF-FRZ-007", message=f"生产单 {order_id} 在写入前已有 active 冻结 {chain2[-1]['id']}", fix="先解冻再重新冻结；本次零写", path="$.order_id")
        if dest.exists():
            raise AppError("NF-FRZ-007", message=f"冻结 id 已存在: {rec['id']}", fix="换 --id 或省略自动生成；本次零写", path="$.id")
        if odigest2 != rec["order_digest"]:
            raise AppError("NF-FRZ-007", message=f"生产单 {order_id} 在冻结写入前发生变化；本次零写，请重新执行 freeze", fix="重新冻结以记录最新基线", path="$.order_digest")
        write_json_atomic(dest, rec, canonical=True)
    return {"schema": ACTION_SCHEMA, "action": "frozen", "record": rec, "freeze_id": rec["id"],
            "freeze_digest": rec["freeze_digest"], "order_id": order_id, "order_digest": odigest,
            "order_revision": doc.get("revision"), "order_state_at_freeze": state,
            "artifacts": rec["artifacts"], "artifacts_digest": rec["artifacts_digest"],
            "previous_freeze_id": rec["previous_freeze_id"], "previous_freeze_digest": rec["previous_freeze_digest"],
            "path": str(dest), "order_path": str(opath), "at": ts, "by": principal,
            "order_written": False, "freeze_written": True}


# --------------------------------------------------------------------------- S4 unfreeze

def unfreeze_order(root: Path, freeze_id: Any, *, reason: Any, by: Any, by_name: Any = None, role: Any = None,
                   at: Any = None, confirm: bool = False) -> dict:
    root = Path(root)
    if not isinstance(freeze_id, str) or not FREEZE_ID_RE.fullmatch(freeze_id):
        raise AppError("NF-FRZ-011", message=f"冻结记录 id 不合法: {freeze_id!r}", fix="给 of_...（见 nf order-freeze list）", path="$.freeze_id")
    if not confirm:
        raise AppError("NF-FRZ-006", message="order-freeze unfreeze 必须显式 --confirm（解冻会解除写入保护）",
                       fix="加 --confirm、非空 --reason、具名人类 --by 与授权 --role owner|release_manager；失败零写", path="$.confirm",
                       result={"freeze_written": False, "status": "unchanged"})
    if not _nonblank(reason):
        raise AppError("NF-FRZ-006", message="order-freeze unfreeze 必须给非空 --reason", fix="补 --reason '解冻原因'；失败零写", path="$.reason", result={"freeze_written": False})
    if not isinstance(by, str) or not by.strip():
        raise AppError("NF-FRZ-006", message="order-freeze unfreeze 必须给具名人类 --by", fix="补 --by human:alice [--name Alice]；失败零写", path="$.by", result={"freeze_written": False})
    principal, perr = build_principal(by, by_name, role)
    if principal is None:
        raise AppError("NF-FRZ-009", message=f"解冻拒绝：{perr}",
                       fix="解冻只允许具名人类且 role 在允许表 owner|release_manager；失败零写", path="$.unfreeze.by",
                       result={"allowed_roles": list(UNFREEZE_ROLES), "freeze_written": False, "status": "unchanged"})
    role_text = str(role).strip() if role is not None else ""
    if role_text not in UNFREEZE_ROLES:
        raise AppError("NF-FRZ-009", message=f"解冻未授权：--role={role_text or '<未给>'!r} 不在允许表 {list(UNFREEZE_ROLES)} 内（解冻需要 owner 或 release_manager 角色）",
                       fix="由 owner/release_manager 具名人类带 --role owner|release_manager --confirm --reason 解冻；缺权限/缺字段零写", path="$.unfreeze.role",
                       result={"allowed_roles": list(UNFREEZE_ROLES), "role": role_text or None, "freeze_written": False, "status": "unchanged"})
    ts = _clean_at(at)
    if ts is None:
        raise AppError("NF-FRZ-006", message="--at 必须是非空 ISO8601 字符串", fix="省略 --at 或给非空 ISO8601 时间", path="$.at",
                       result={"freeze_written": False, "status": "unchanged"})
    # 先定位记录并做全量校验（零写）。
    # 用 list 目录扫描找 id（防止路径穿越；id 已过正则）
    candidates = [p for p in _freeze_files(root) if p.stem == freeze_id]
    if not candidates:
        raise AppError("NF-FRZ-002", message=f"冻结记录不存在: {freeze_id}", fix="用 nf order-freeze list 查看已有 of_... 冻结记录", path="$.freeze_id")
    path = candidates[0]
    rec = _read_freeze_file(path)
    order_id = rec["order_id"]
    chain = _strict_chain_for_order(root, order_id)
    if rec["status"] != "active":
        raise AppError("NF-FRZ-010", message=f"冻结 {freeze_id} 已是 released（已解冻于 {rec.get('unfreeze', {}).get('at')}，by={rec.get('unfreeze', {}).get('by', {}).get('id')}），不能重复解冻",
                       fix="用 nf order-freeze show <of_...> 查看历史；需要再次写入请重新 freeze 或直接派生新版本", path="$.status",
                       result={"freeze_id": freeze_id, "status": "released", "freeze_written": False})
    live = _try_live_order(root, order_id)
    cur = live.get("current_digest")
    if not live.get("exists") or not live.get("valid") or cur != rec["order_digest"]:
        _raise_drift(order_id, rec, cur, what="解冻前校验", live_error=live.get("error"))
    history = copy.deepcopy(rec["history"])
    assert len(history) == 1
    unfreeze_obj = {"by": principal, "at": ts, "reason": reason.strip() if isinstance(reason, str) else reason,
                    "permission": UNFREEZE_PERMISSION, "role": role_text}
    history.append({"seq": 2, "event": "unfrozen", "at": ts, "by": principal, "reason": unfreeze_obj["reason"],
                    "order_digest": rec["order_digest"], "permission": UNFREEZE_PERMISSION, "role": role_text})
    newrec = copy.deepcopy(rec)
    newrec["status"] = "released"
    newrec["unfreeze"] = unfreeze_obj
    newrec["history"] = history
    newrec["freeze_digest"] = record_digest(newrec)
    issues = validate_record(newrec)
    if issues:
        raise _error_from_issues(issues)
    with _write_lock(order_dir(root, order_id) / ".write.lock"):
        rec2 = _read_freeze_file(path)
        if rec2["status"] != "active":
            raise AppError("NF-FRZ-010", message=f"冻结 {freeze_id} 在写入前已不是 active", fix="用 show 查看最新状态；本次零写", path="$.status")
        _strict_chain_for_order(root, order_id)
        live2 = _try_live_order(root, order_id)
        if not live2.get("valid") or live2.get("current_digest") != rec2["order_digest"]:
            _raise_drift(order_id, rec2, live2.get("current_digest"), what="解冻前校验", live_error=live2.get("error"))
        write_json_atomic(path, newrec, canonical=True)
    return {"schema": ACTION_SCHEMA, "action": "unfrozen", "record": newrec, "freeze_id": newrec["id"],
            "freeze_digest": newrec["freeze_digest"], "previous_freeze_digest": rec["freeze_digest"],
            "order_id": order_id, "status": "released", "unfreeze": unfreeze_obj, "history": history,
            "permission": UNFREEZE_PERMISSION, "role": role_text, "path": str(path), "at": ts, "by": principal,
            "freeze_written": True, "order_written": False}


# --------------------------------------------------------------------------- S3 guard

def guard_order_write(root: Path, order_id: str, current_doc: dict, proposed_doc: dict | None, *, op: str = "order-mutation") -> dict:
    """订单写入前 guard：active 冻结且改变 digest → NF-FRZ-008（含冻结 id/人/reason + 替代动作）；未冻结/未变允许；tamper/drift fail-closed。

    proposed_doc=None 表示调用方要执行会产生写入的操作（run/recover/生命周期），active 冻结时一律拒绝。
    本函数只读，不写任何文件。"""
    root = Path(root)
    chain = _strict_chain_for_order(root, order_id)
    active = chain[-1] if chain and chain[-1].get("status") == "active" else None
    if active is None:
        return {"allowed": True, "denied": False, "frozen": False, "would_change": proposed_doc is not None,
                "order_id": order_id, "op": op}
    cur = digest(current_doc) if current_doc is not None else None
    if cur != active["order_digest"]:
        _raise_drift(order_id, active, cur, what=f"guard({op})")
    if proposed_doc is None:
        _raise_frozen_change(order_id, active, cur, None, op=op)
    prop = digest(proposed_doc)
    if prop == active["order_digest"]:
        return {"allowed": True, "denied": False, "frozen": True, "would_change": False, "order_id": order_id,
                "op": op, "freeze_id": active["id"], "current_digest": cur, "proposed_digest": prop, "decision": "unchanged"}
    _raise_frozen_change(order_id, active, cur, prop, op=op)
    raise AssertionError("unreachable")  # pragma: no cover


def check_change(root: Path, order_id: Any, *, proposed_digest: Any = None, fields: Any = None, op: str = "proposed-change") -> dict:
    root = Path(root)
    if not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id):
        raise AppError("NF-FRZ-004", message=f"生产单 id 不合法: {order_id!r}", fix="给 po_... 生产单 id", path="$.order_id")
    if proposed_digest is not None and fields is not None:
        raise AppError("NF-FRZ-011", message="--proposed-digest 与 --fields 不能同时给", fix="二选一：--proposed-digest <64hex> 或 --fields '<JSON object>'", path="$")
    if proposed_digest is None and fields is None:
        raise AppError("NF-FRZ-011", message="check-change 需要 --proposed-digest <64hex> 或 --fields '<JSON object>'", fix="给其中且仅给一个；本命令只读零写", path="$")
    chain = _strict_chain_for_order(root, order_id)
    active = chain[-1] if chain and chain[-1].get("status") == "active" else None
    try:
        doc, cur, _opath = _load_order(root, order_id)
    except AppError as exc:
        if active is not None:
            _raise_drift(order_id, active, None, what="guard(check-change) 读取订单", live_error=exc.message)
        raise
    if active is not None and cur != active["order_digest"]:
        _raise_drift(order_id, active, cur, what="guard(check-change)")
    if proposed_digest is not None:
        if not isinstance(proposed_digest, str) or not HEX64_RE.fullmatch(proposed_digest):
            raise AppError("NF-FRZ-011", message=f"--proposed-digest 必须是 64 位小写 hex: {proposed_digest!r}", fix="给订单 canonical digest（见 nf order-freeze show / nf order show canonical_digest）", path="$.proposed_digest")
        prop = proposed_digest
    else:
        if not isinstance(fields, dict):
            raise AppError("NF-FRZ-011", message="--fields 必须是 JSON object（整字段替换）", fix="如 {\"title\":\"新标题\",\"parameters\":{...}}（JSON object）、@file 或存在的 .json 路径", path="$.fields")
        cand = copy.deepcopy(doc)
        for k, v in fields.items():
            if not isinstance(k, str):
                raise AppError("NF-FRZ-011", message="--fields 的键必须是字符串", fix="传 JSON object", path="$.fields")
            cand[k] = copy.deepcopy(v)
        try:
            prop = digest(cand)
        except CanonicalError as exc:
            raise AppError("NF-FRZ-011", message=f"--fields 套用后候选订单不可 canonical: {exc}", fix="字段只能含 JSON 字符串键/整数/布尔/null 等 canonical 值，禁浮点", path="$.fields") from exc
    if active is not None:
        if prop != active["order_digest"]:
            _raise_frozen_change(order_id, active, cur, prop, op=op)
        return {"schema": GUARD_SCHEMA, "allowed": True, "denied": False, "code": None, "frozen": True,
                "would_change": False, "decision": "unchanged", "order_id": order_id, "op": op,
                "current_digest": cur, "proposed_digest": prop, "baseline_digest": active["order_digest"],
                "freeze_id": active["id"], "alternatives": [], "order_written": False}
    return {"schema": GUARD_SCHEMA, "allowed": True, "denied": False, "code": None, "frozen": False,
            "would_change": prop != cur, "decision": "allowed_not_frozen", "order_id": order_id, "op": op,
            "current_digest": cur, "proposed_digest": prop, "baseline_digest": None, "freeze_id": None,
            "alternatives": [], "order_written": False}


# --------------------------------------------------------------------------- read / audit

def _summary(rec: dict, path: Path) -> dict:
    u = rec.get("unfreeze") or {}
    return {"freeze_id": rec["id"], "order_id": rec["order_id"], "status": rec["status"],
            "order_digest": rec["order_digest"], "order_revision": rec["order_revision"],
            "order_state_at_freeze": rec["order_state_at_freeze"], "artifacts_digest": rec["artifacts_digest"],
            "frozen_at": rec["frozen_at"], "frozen_by": rec["frozen_by"], "reason": rec["reason"],
            "unfreeze_at": (u.get("at") if isinstance(u, dict) else None),
            "unfreeze_by": (u.get("by") if isinstance(u, dict) else None),
            "unfreeze_reason": (u.get("reason") if isinstance(u, dict) else None),
            "unfreeze_role": (u.get("role") if isinstance(u, dict) else None),
            "previous_freeze_id": rec["previous_freeze_id"], "previous_freeze_digest": rec["previous_freeze_digest"],
            "freeze_digest": rec["freeze_digest"], "history_count": len(rec["history"]), "path": str(path)}


def _record_checks(rec: dict, live: dict) -> dict:
    matches = bool(live.get("exists") and live.get("valid") and live.get("current_digest") == rec["order_digest"])
    active = rec["status"] == "active"
    return {"record_digest_ok": True, "chain_ok": True, "history_ok": True, "artifacts_digest_ok": True,
            "order_exists": bool(live.get("exists")), "order_valid": bool(live.get("valid")),
            "order_digest_matches_baseline": matches, "order_unchanged_since_freeze": matches,
            "active": active, "active_baseline_ok": (not active) or matches}


def show_freeze(root: Path, ref: Any) -> dict:
    root = Path(root)
    if isinstance(ref, str) and FREEZE_ID_RE.fullmatch(ref):
        candidates = [p for p in _freeze_files(root) if p.stem == ref]
        if not candidates:
            raise AppError("NF-FRZ-002", message=f"冻结记录不存在: {ref}", fix="用 nf order-freeze list 查看已有 of_...", path="$.freeze_id")
        path = candidates[0]
        rec = _read_freeze_file(path)
        chain = _strict_chain_for_order(root, rec["order_id"])
        live = _try_live_order(root, rec["order_id"])
        checks = _record_checks(rec, live)
        verified = bool(checks["chain_ok"] and checks["record_digest_ok"] and (checks["active_baseline_ok"] if rec["status"] == "active" else True))
        return {"schema": SHOW_SCHEMA, "freeze_id": rec["id"], "record": rec, "freeze_digest": rec["freeze_digest"],
                "recomputed_freeze_digest": record_digest(rec), "order_id": rec["order_id"], "status": rec["status"],
                "active": rec["status"] == "active", "order": live, "checks": checks, "verified": verified,
                "chain_length": len(chain), "previous_freeze_id": rec["previous_freeze_id"],
                "next_freeze_id": (chain[chain.index(rec) + 1]["id"] if chain.index(rec) + 1 < len(chain) else None),
                "path": str(path)}
    if isinstance(ref, str) and ORDER_ID_RE.fullmatch(ref):
        chain = _strict_chain_for_order(root, ref)
        live = _try_live_order(root, ref)
        freezes = [_summary(r, freeze_path(root, ref, r["id"])) for r in chain]
        active = chain[-1] if chain and chain[-1]["status"] == "active" else None
        out = {"schema": ORDER_SHOW_SCHEMA, "order_id": ref, "order": live, "total": len(freezes),
               "freezes": freezes, "active_freeze_id": active["id"] if active else None,
               "active_freeze": _summary(active, freeze_path(root, ref, active["id"])) if active else None,
               "checks": {"chain_ok": True, "history_ok": True,
                          "active_baseline_ok": (live.get("valid") and live.get("current_digest") == active["order_digest"]) if active else True},
               "verified": True}
        if active is not None and not out["checks"]["active_baseline_ok"]:
            out["verified"] = False
            out["active_drift"] = {"freeze_id": active["id"], "baseline_digest": active["order_digest"], "current_digest": live.get("current_digest")}
        return out
    raise AppError("NF-FRZ-011", message=f"show 引用不合法: {ref!r}（须 of_... 或 po_...）", fix="给 of_... 或 po_...", path="$.ref")


def list_freezes(root: Path, *, order_id: str | None = None, status: str | None = None) -> dict:
    root = Path(root)
    if order_id is not None and (not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id)):
        raise AppError("NF-FRZ-011", message=f"--order 生产单 id 不合法: {order_id!r}", fix="给 po_... 或省略", path="$.order_id")
    if status is not None and status not in ("active", "released"):
        raise AppError("NF-FRZ-011", message=f"--status 非法: {status!r}", fix="给 active 或 released，或省略", path="$.status")
    files = _freeze_files(root, order_id) if order_id is not None else _freeze_files(root)
    valid: list[tuple[dict, Path]] = []
    invalid: list[dict] = []
    for p in files:
        try:
            rec = _read_freeze_file(p)
        except AppError as exc:
            invalid.append({"file": p.relative_to(root).as_posix(), "path": str(p),
                            "error": {"code": exc.code, "message": exc.message, "fix": exc.fix, "path": exc.path}})
            continue
        valid.append((rec, p))
    by_order: dict[str, list[tuple[dict, Path]]] = {}
    for rec, p in valid:
        by_order.setdefault(rec["order_id"], []).append((rec, p))
    chosen: list[dict] = []
    for oid in sorted(by_order):
        recs = [r for r, _ in by_order[oid]]
        pmap = {r["id"]: p for r, p in by_order[oid]}
        try:
            chain = _chain_records(recs)
        except AppError as exc:
            invalid.append({"file": order_dir(root, oid).relative_to(root).as_posix(), "path": str(order_dir(root, oid)),
                            "error": {"code": exc.code, "message": exc.message, "fix": exc.fix, "path": exc.path}})
            continue
        for rec in chain:
            if status is not None and rec["status"] != status:
                continue
            chosen.append(_summary(rec, pmap[rec["id"]]))
    chosen.sort(key=lambda s: (s["order_id"], s["frozen_at"], s["freeze_id"]))
    invalid.sort(key=lambda i: str(i.get("file")))
    digest_freezes = [{k: v for k, v in s.items() if k != "path"} for s in chosen]
    digest_invalid = [{"file": i["file"], "error": {k: i["error"].get(k) for k in ("code", "message", "fix", "path")}} for i in invalid]
    return {"schema": LIST_SCHEMA, "root": str(root), "total": len(chosen), "valid_count": len(chosen),
            "invalid_count": len(invalid), "freezes": chosen, "invalid": invalid,
            "list_digest": digest({"freezes": digest_freezes, "invalid": digest_invalid})}


def verify_freeze(root: Path, ref: Any) -> dict:
    root = Path(root)
    if isinstance(ref, str) and FREEZE_ID_RE.fullmatch(ref):
        candidates = [p for p in _freeze_files(root) if p.stem == ref]
        if not candidates:
            raise AppError("NF-FRZ-002", message=f"冻结记录不存在: {ref}", fix="用 nf order-freeze list 查看已有 of_...", path="$.freeze_id")
        path = candidates[0]
        rec = _read_freeze_file(path)
        chain = _strict_chain_for_order(root, rec["order_id"])
        live = _try_live_order(root, rec["order_id"])
        checks = _record_checks(rec, live)
        if rec["status"] == "active" and not (live.get("exists") and live.get("valid") and live.get("current_digest") == rec["order_digest"]):
            _raise_drift(rec["order_id"], rec, live.get("current_digest"), what="verify", live_error=live.get("error"))
        return {"schema": VERIFY_SCHEMA, "freeze_id": rec["id"], "order_id": rec["order_id"], "status": rec["status"],
                "verified": True, "checks": checks, "order": live, "freeze_digest": rec["freeze_digest"],
                "recomputed_freeze_digest": record_digest(rec), "chain_length": len(chain),
                "previous_freeze_id": rec["previous_freeze_id"], "next_freeze_id": (chain[chain.index(rec) + 1]["id"] if chain.index(rec) + 1 < len(chain) else None),
                "lifecycle_changed_since_freeze": (rec["status"] == "released" and not checks["order_digest_matches_baseline"]),
                "path": str(path)}
    if isinstance(ref, str) and ORDER_ID_RE.fullmatch(ref):
        chain = _strict_chain_for_order(root, ref)
        if not chain:
            raise AppError("NF-FRZ-002", message=f"生产单 {ref} 没有任何冻结记录", fix="用 nf order-freeze list 查看；需要冻结先 nf order-freeze freeze", path="$.order_id")
        live = _try_live_order(root, ref)
        active = chain[-1] if chain[-1]["status"] == "active" else None
        if active is not None and not (live.get("exists") and live.get("valid") and live.get("current_digest") == active["order_digest"]):
            _raise_drift(ref, active, live.get("current_digest"), what="verify(po_)", live_error=live.get("error"))
        rows = []
        for r in chain:
            rows.append({"freeze_id": r["id"], "status": r["status"], "freeze_digest": r["freeze_digest"],
                         "previous_freeze_id": r["previous_freeze_id"], "frozen_at": r["frozen_at"],
                         "frozen_by": r["frozen_by"], "history_count": len(r["history"]),
                         "verified": True})
        checks = {"chain_ok": True, "history_ok": True, "record_digest_ok": True,
                  "active_baseline_ok": True, "order_exists": bool(live.get("exists")), "order_valid": bool(live.get("valid")),
                  "order_digest_matches_baseline": bool(live.get("valid") and live.get("current_digest") == (active or chain[-1])["order_digest"])}
        return {"schema": VERIFY_SCHEMA, "freeze_id": None, "order_id": ref, "verified": True, "checks": checks,
                "order": live, "total": len(rows), "freezes": rows, "chain_length": len(chain),
                "active_freeze_id": active["id"] if active else None, "active_freeze_digest": active["freeze_digest"] if active else None,
                "latest_freeze_id": chain[-1]["id"],
                "lifecycle_changed_since_freeze": (active is None and bool(live.get("valid") and live.get("current_digest") != chain[-1]["order_digest"]))}
    raise AppError("NF-FRZ-011", message=f"verify 引用不合法: {ref!r}（须 of_... 或 po_...）", fix="给 of_... 或 po_...", path="$.ref")


def freeze_files_for_order(root: Path, order_id: str) -> list[Path]:
    return _freeze_files(Path(root), order_id)
