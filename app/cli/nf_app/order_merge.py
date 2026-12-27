"""V7-06 生产单合并（nf-order-merge-plan/1 + nf-order-merge-receipt/1）纯 Python 引擎。

merge-plan 只读比较两张真实生产单的可复用字段（title/intent/inputs/recipe/parameters/
targets/gates/tags），可选共同 base（显式 --base 或 V7-02 系列祖先 LCA）三路判定；
changes 只列不同字段，单边改动 auto 取，两边不同值即 conflict（绝不静默选边）。
merge-apply 要求对每个 conflict 以 choices(path -> "left" | "right" | {"manual": value})
逐项显式选择；缺失/未知/重复/类型错/manual 套用后不合法一律 NF-OMG-006 零写零新单。
成功后创建全新 nf-production-order/1 draft（新 id/revision=1/state=draft/runs=[]），
父母单字节与 digest 永不变；持久化 plan + receipt（receipt_digest / plan_digest 防篡改）。
纯 Python CLI/模块：不新增 Rust op / capability-registry entry / MCP 工具 / Studio 页。
"""
from __future__ import annotations

import copy
import datetime
import json
import os
import re
import secrets
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from . import core
from .canonical import CanonicalError, JsonParseError, canonical_text, digest, loads_strict
from .errors import AppError
from .io_utils import ensure_dir, read_json, write_bytes_atomic, write_json_atomic
from .paths import schema_dir

PLAN_SCHEMA = "nf-order-merge-plan/1"
RECEIPT_SCHEMA = "nf-order-merge-receipt/1"
APPLY_SCHEMA = "nf-order-merge-apply/1"
SHOW_SCHEMA = "nf-order-merge-show/1"
PLAN_SHOW_SCHEMA = "nf-order-merge-plan-show/1"
LIST_SCHEMA = "nf-order-merge-list/1"
VERIFY_SCHEMA = "nf-order-merge-verify/1"

PLAN_ID_RE = re.compile(r"^omp_[a-z0-9][a-z0-9-]{1,62}$")
MERGE_ID_RE = re.compile(r"^om_[a-z0-9][a-z0-9-]{1,62}$")
ORDER_ID_RE = re.compile(r"^po_[a-z0-9][a-z0-9-]{1,62}$")
PLAN_FILE_RE = re.compile(r"^omp_[a-z0-9][a-z0-9-]{1,62}\.json$")
RECEIPT_FILE_RE = re.compile(r"^om_[a-z0-9][a-z0-9-]{1,62}\.json$")

# 可合并/可比较的可复用字段（与 V7-02/V7-04 一致）；顺序即输出顺序。
REUSABLE_FIELDS = ("title", "intent", "inputs", "recipe", "parameters", "targets", "gates", "tags")
FIELD_PATHS = tuple(f"$.{f}" for f in REUSABLE_FIELDS)
VALID_CODES = tuple(f"NF-OMG-{i:03d}" for i in range(1, 12))


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")


def plan_schema_path() -> Path:
    return schema_dir() / "order-merge" / "nf-order-merge-plan.schema.json"


def receipt_schema_path() -> Path:
    return schema_dir() / "order-merge" / "nf-order-merge-receipt.schema.json"


# --------------------------------------------------------------------------- digests

def plan_digest(doc: dict) -> str:
    """plan_digest = sha256(canonical(plan 去掉 plan_digest))。"""
    return digest({k: v for k, v in doc.items() if k != "plan_digest"})


def _plan_body_digest(doc: dict) -> str:
    """id 派生用：去掉 plan_digest 与 id 的 canonical digest。"""
    return digest({k: v for k, v in doc.items() if k not in ("plan_digest", "id")})


def receipt_digest(doc: dict) -> str:
    """receipt_digest = sha256(canonical(receipt 去掉 receipt_digest))。"""
    return digest({k: v for k, v in doc.items() if k != "receipt_digest"})


# --------------------------------------------------------------------------- issues / schema

def _issue(code: str, path: str, message: str, fix: str = "") -> dict:
    return {"code": code if code in VALID_CODES else "NF-OMG-001", "path": path, "message": message,
            "fix": fix or "按 app/schema/order-merge/ 的闭合 schema 与 nf order-merge --help 修复；不要手改 order-merges/ 文件"}


def _error_from_issues(issues: list[dict], default_code: str = "NF-OMG-001") -> AppError:
    first = issues[0]
    code = first.get("code") if first.get("code") in VALID_CODES else default_code
    return AppError(code, message=f"{first.get('message', '生产单合并记录不合法')}（共 {len(issues)} 条）",
                    fix=first.get("fix") or "按 issues[].path/fix 修复；不要手改计划/回执", path=first.get("path"),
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


def validate_plan_schema(doc: Any) -> list[dict]:
    return _schema_issues(plan_schema_path(), doc, "NF-OMG-001")


def validate_receipt_schema(doc: Any) -> list[dict]:
    return _schema_issues(receipt_schema_path(), doc, "NF-OMG-001")


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(re.fullmatch(r"[0-9a-f]{64}", v))


def validate_plan(doc: Any) -> list[dict]:
    """schema + 语义不变量 + plan_digest/id 复算。空列表 = 合法。"""
    issues = validate_plan_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    try:
        canonical_text(doc)
    except CanonicalError as exc:
        issues.append(_issue("NF-OMG-001", "$", f"计划不可 canonical（禁浮点/非字符串键）: {exc}"))
        return issues
    base = doc.get("base")
    changes = doc.get("changes") or []
    seen: list[str] = []
    last_idx = -1
    for i, c in enumerate(changes):
        f = c.get("field")
        if c.get("path") != f"$.{f}" or f not in REUSABLE_FIELDS:
            issues.append(_issue("NF-OMG-001", f"$.changes[{i}].path", f"path 必须等于 $.field 且 field 属于可复用字段: {c.get('path')!r} / {f!r}"))
            continue
        idx = REUSABLE_FIELDS.index(f)
        if idx <= last_idx:
            issues.append(_issue("NF-OMG-001", f"$.changes[{i}].field", "changes 必须按可复用字段白名单顺序且同一字段至多一条"))
        last_idx = max(last_idx, idx)
        seen.append(f"$.{f}")
        has_base = ("base" in c) or ("base_present" in c)
        if base is None:
            if has_base:
                issues.append(_issue("NF-OMG-001", f"$.changes[{i}].base", "plan.base=null（两路）时 change 不得带 base/base_present"))
        else:
            if "base" not in c or "base_present" not in c:
                issues.append(_issue("NF-OMG-001", f"$.changes[{i}]", "三路计划（plan.base 非 null）的每条 change 必须带 base 与 base_present"))
    expected_conflicts = [c.get("path") for c in changes if c.get("state") == "conflict"]
    if doc.get("conflicts") != expected_conflicts:
        issues.append(_issue("NF-OMG-001", "$.conflicts", f"conflicts 必须等于 changes 中 state=conflict 的 path（按 changes 顺序）: 期望 {expected_conflicts}"))
    expected_unchanged = [f for f in REUSABLE_FIELDS if f"$.{f}" not in set(seen)]
    if doc.get("unchanged_fields") != expected_unchanged:
        issues.append(_issue("NF-OMG-001", "$.unchanged_fields", f"unchanged_fields 必须等于未出现在 changes 的字段（白名单顺序）: 期望 {expected_unchanged}"))
    summary = doc.get("summary") or {}
    n_left = sum(1 for c in changes if c.get("state") == "only_left")
    n_right = sum(1 for c in changes if c.get("state") == "only_right")
    expect_summary = {"total": len(changes), "conflict": len(expected_conflicts), "only_left": n_left,
                      "only_right": n_right, "auto_mergeable": n_left + n_right, "unchanged": len(expected_unchanged)}
    for k, want in expect_summary.items():
        if summary.get(k) != want:
            issues.append(_issue("NF-OMG-001", f"$.summary.{k}", f"summary.{k} 与 changes 不一致: 声明={summary.get(k)!r} 期望={want}"))
    try:
        recomputed = plan_digest(doc)
        body = _plan_body_digest(doc)
    except CanonicalError as exc:
        issues.append(_issue("NF-OMG-001", "$.plan_digest", f"计划摘要不可复算: {exc}"))
        return issues
    if doc.get("plan_digest") != recomputed:
        issues.append(_issue("NF-OMG-003", "$.plan_digest", f"plan_digest 不符：声明={doc.get('plan_digest')} 复算={recomputed}（计划被改/损坏）",
                             "不要手改计划文件；从可信备份恢复；用 nf order-merge plan 重新生成"))
    want_id = "omp_" + body[:16]
    if doc.get("id") != want_id:
        issues.append(_issue("NF-OMG-001", "$.id", f"plan id 必须等于 omp_<plan body digest 前16位>: 期望 {want_id}，实际 {doc.get('id')!r}"))
    return issues


def validate_receipt(doc: Any) -> list[dict]:
    """schema + 语义不变量 + receipt_digest 复算。空列表 = 合法。"""
    issues = validate_receipt_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    try:
        canonical_text(doc)
    except CanonicalError as exc:
        issues.append(_issue("NF-OMG-001", "$", f"回执不可 canonical（禁浮点/非字符串键）: {exc}"))
        return issues
    if (doc.get("base_order_id") is None) != (doc.get("base_digest") is None):
        issues.append(_issue("NF-OMG-001", "$.base_order_id", "base_order_id 与 base_digest 必须同时为 null 或同时非 null"))
    parents = {doc.get("left_order_id"), doc.get("right_order_id"), doc.get("base_order_id")}
    if doc.get("merged_order_id") in parents:
        issues.append(_issue("NF-OMG-001", "$.merged_order_id", "merged_order_id 不能等于任一父单/基准单 id（合并必须创建全新订单）"))
    choices = doc.get("choices") or {}
    auto_fields = doc.get("auto_fields") or []
    if not isinstance(choices, dict) or not isinstance(auto_fields, list):
        issues.append(_issue("NF-OMG-001", "$.choices", "choices 必须是 object，auto_fields 必须是数组"))
        return issues
    for p in auto_fields:
        if p in choices:
            issues.append(_issue("NF-OMG-001", "$.auto_fields", f"auto 字段 {p} 不应同时出现在 choices（choices 只记录显式冲突选择）"))
    try:
        recomputed = receipt_digest(doc)
    except CanonicalError as exc:
        issues.append(_issue("NF-OMG-001", "$.receipt_digest", f"回执摘要不可复算: {exc}"))
        return issues
    if doc.get("receipt_digest") != recomputed:
        issues.append(_issue("NF-OMG-003", "$.receipt_digest", f"receipt_digest 不符：声明={doc.get('receipt_digest')} 复算={recomputed}（回执被改/损坏）",
                             "不要手改回执文件；从可信备份恢复"))
    return issues


def _cross_issues(receipt: dict, plan: dict) -> list[dict]:
    issues: list[dict] = []
    if receipt.get("plan_id") != plan.get("id"):
        issues.append(_issue("NF-OMG-010", "$.plan_id", f"回执 plan_id={receipt.get('plan_id')!r} 与计划 id={plan.get('id')!r} 不一致"))
    if receipt.get("plan_digest") != plan.get("plan_digest"):
        issues.append(_issue("NF-OMG-010", "$.plan_digest", "回执 plan_digest 与计划文件 plan_digest 不一致（计划/回执被替换或损坏）"))
    for side in ("left", "right"):
        if receipt.get(f"{side}_order_id") != plan.get(side, {}).get("order_id") or receipt.get(f"{side}_digest") != plan.get(side, {}).get("digest"):
            issues.append(_issue("NF-OMG-010", f"$.{side}_digest", f"回执 {side} 订单 id/digest 与计划不一致"))
    pb = plan.get("base")
    if (pb is None) != (receipt.get("base_order_id") is None):
        issues.append(_issue("NF-OMG-010", "$.base_order_id", "回执 base 与计划 base 是否存在不一致（null 与非 null）"))
    elif pb is not None and (receipt.get("base_order_id") != pb.get("order_id") or receipt.get("base_digest") != pb.get("digest")):
        issues.append(_issue("NF-OMG-010", "$.base_digest", "回执 base 订单 id/digest 与计划不一致"))
    conflicts = list(plan.get("conflicts") or [])
    choices = receipt.get("choices") if isinstance(receipt.get("choices"), dict) else {}
    if set(choices.keys()) != set(conflicts):
        miss = [p for p in conflicts if p not in choices]
        extra = sorted(p for p in choices if p not in set(conflicts))
        issues.append(_issue("NF-OMG-010", "$.choices", f"回执 choices 必须与计划 conflicts 逐项一一对应：缺 {miss} / 多 {extra}"))
    expected_auto = [c.get("path") for c in (plan.get("changes") or []) if c.get("state") in ("only_left", "only_right")]
    if receipt.get("auto_fields") != expected_auto:
        issues.append(_issue("NF-OMG-010", "$.auto_fields", f"回执 auto_fields 必须等于计划中 only_left/only_right 的 path 列表: 期望 {expected_auto}"))
    return issues


# --------------------------------------------------------------------------- paths / lock

def merges_root(root: Path) -> Path:
    return Path(root) / "order-merges"


def plans_root(root: Path) -> Path:
    return merges_root(root) / "plans"


def receipt_path(root: Path, merge_id: str) -> Path:
    if not isinstance(merge_id, str) or not MERGE_ID_RE.fullmatch(merge_id):
        raise AppError("NF-OMG-009", message=f"合并回执 id 不合法: {merge_id!r}（须 ^om_[a-z0-9][a-z0-9-]{{1,62}}$）",
                       fix="给 om_... 或省略 --id 自动生成", path="$.merge_id")
    return merges_root(root) / f"{merge_id}.json"


def plan_path(root: Path, plan_id: str) -> Path:
    if not isinstance(plan_id, str) or not PLAN_ID_RE.fullmatch(plan_id):
        raise AppError("NF-OMG-009", message=f"合并计划 id 不合法: {plan_id!r}（须 ^omp_[a-z0-9][a-z0-9-]{{1,62}}$）",
                       fix="计划 id 由 nf order-merge plan 输出（omp_<plan_digest 前16位>）", path="$.plan_id")
    return plans_root(root) / f"{plan_id}.json"


def _receipt_files(root: Path) -> list[Path]:
    d = merges_root(root)
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_file() and RECEIPT_FILE_RE.fullmatch(p.name))


def _plan_files(root: Path) -> list[Path]:
    d = plans_root(root)
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_file() and PLAN_FILE_RE.fullmatch(p.name))


@contextmanager
def _write_lock(lock: Path) -> Iterator[Path]:
    ensure_dir(lock.parent)
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise AppError("NF-OMG-008", message=f"写入锁被占用: {lock}",
                       fix="等另一个写入者完成；确认是残留锁后再删该 .lock", path=str(lock)) from exc
    except OSError as exc:
        raise AppError("NF-OMG-008", message=f"创建写锁失败: {lock}: {exc}", fix="检查数据根权限") from exc
    try:
        os.write(fd, ('{"pid": %d, "at": "%s"}' % (os.getpid(), now_iso())).encode("utf-8"))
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

def _read_plan_file(path: Path) -> dict:
    if not path.is_file():
        raise AppError("NF-OMG-002", message=f"合并计划不存在: {path}", fix="计划只在 apply 时持久化；先 nf order-merge plan 查看，再 apply", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError("NF-OMG-003", message=f"合并计划不是合法 JSON（可能被篡改）: {path.name}: {exc.message}",
                       fix="从可信备份恢复；不要手改 order-merges/plans/ 文件", path=str(path)) from exc
    issues = validate_plan(doc)
    if issues:
        raise _error_from_issues(issues)
    if path.stem != doc.get("id"):
        raise AppError("NF-OMG-003", message=f"计划文件名与 id 不符: {path.name} vs {doc.get('id')!r}",
                       fix="计划文件名必须是 <omp_id>.json；不要改名/伪造", path=str(path))
    return doc


def _read_receipt_file(path: Path) -> dict:
    if not path.is_file():
        raise AppError("NF-OMG-002", message=f"合并回执不存在: {path}", fix="用 nf order-merge list 查看已有 om_... 合并回执", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError("NF-OMG-003", message=f"合并回执不是合法 JSON（可能被篡改）: {path.name}: {exc.message}",
                       fix="从可信备份恢复；不要手改 order-merges/ 回执文件", path=str(path)) from exc
    if isinstance(doc, dict) and isinstance(doc.get("receipt_digest"), str):
        try:
            recomputed = receipt_digest(doc)
        except Exception:  # noqa: BLE001 - 不可 canonical 的坏记录按语义失败处理
            recomputed = None
        if recomputed is not None and doc.get("receipt_digest") != recomputed:
            raise AppError("NF-OMG-003", message=f"receipt_digest 不符：声明={doc.get('receipt_digest')} 复算={recomputed}（回执被改/损坏）",
                           fix="不要手改回执文件；从可信备份恢复", path=str(path))
    issues = validate_receipt(doc)
    if issues:
        raise _error_from_issues(issues)
    if path.stem != doc.get("merge_id"):
        raise AppError("NF-OMG-003", message=f"回执文件名与 merge_id 不符: {path.name} vs {doc.get('merge_id')!r}",
                       fix="回执文件名必须是 <merge_id>.json；不要改名/伪造", path=str(path))
    return doc


def _load_order(root: Path, order_id: Any, *, missing_code: str = "NF-OMG-004") -> tuple[dict, str, Path]:
    if not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id):
        raise AppError(missing_code, message=f"生产单 id 不合法或不存在: {order_id!r}", fix="用 nf order list 查看已有 po_... 生产单 id", path="$.order_id")
    path = Path(root) / "orders" / f"{order_id}.json"
    if not path.is_file():
        raise AppError(missing_code, message=f"生产单不存在: {path}", fix="用 nf order list 查看已有 po_... 生产单 id；或先 nf order new 建单", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError("NF-OMG-005", message=f"生产单不是合法 JSON: {path.name}: {exc.message}", fix="从备份恢复该生产单；坏单不参与合并", path=str(path)) from exc
    if not isinstance(doc, dict):
        raise AppError("NF-OMG-005", message=f"生产单顶层不是对象: {path.name}", fix="检查生产单文件", path=str(path))
    if doc.get("id") != order_id:
        raise AppError("NF-OMG-005", message=f"生产单文件名与 id 不符: {path.name} vs {doc.get('id')!r}", fix="检查生产单文件；不要改名冒充", path=str(path))
    try:
        dgst = digest(doc)
    except CanonicalError as exc:
        raise AppError("NF-OMG-005", message=f"生产单不可 canonical: {path.name}: {exc}", fix="修复生产单字段（禁浮点/非字符串键）", path=str(path)) from exc
    try:
        chk = core.call_ok("order-check", {"order": doc})
    except AppError as exc:
        raise AppError("NF-OMG-005", message=f"生产单未通过 nf-production-order/1 校验: {exc.message}", fix="先按 nf order check 修好该单", path=exc.path) from exc
    if not chk.get("valid"):
        issue = (chk.get("issues") or [{}])[0]
        raise AppError("NF-OMG-005", message=f"生产单未通过 nf-production-order/1 校验: {issue.get('message', '未知 issue')}",
                       fix="先按 path 修复该生产单；合并不接受坏单", path=issue.get("path"), result={"issues": chk.get("issues")})
    return doc, dgst, path


def _try_live_order(root: Path, order_id: str) -> tuple[dict, dict | None]:
    path = Path(root) / "orders" / f"{order_id}.json"
    out: dict[str, Any] = {"order_id": order_id, "exists": path.is_file(), "path": str(path)}
    if not path.is_file():
        out["valid"] = False
        return out, None
    try:
        doc = read_json(path)
    except AppError as exc:
        out.update({"valid": False, "error": exc.message})
        return out, None
    if not isinstance(doc, dict):
        out.update({"valid": False, "error": "顶层不是 JSON object"})
        return out, None
    try:
        chk = core.call_ok("order-check", {"order": doc})
    except AppError as exc:
        out.update({"valid": False, "error": exc.message})
        return out, doc
    out["valid"] = bool(chk.get("valid"))
    if not out["valid"]:
        out["issues"] = chk.get("issues") or []
    out["state"] = doc.get("state")
    out["revision"] = doc.get("revision")
    out["title"] = doc.get("title")
    try:
        out["current_digest"] = digest(doc)
    except CanonicalError as exc:
        out.update({"valid": False, "error": f"不可 canonical: {exc}"})
        out["current_digest"] = None
    return out, doc


# --------------------------------------------------------------------------- diff / plan

def _json_equal(a: Any, b: Any) -> bool:
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_json_equal(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_json_equal(x, y) for x, y in zip(a, b))
    return a == b


def _field_equal(a_present: bool, a: Any, b_present: bool, b: Any) -> bool:
    return a_present == b_present and (not a_present or _json_equal(a, b))


def _find_series_base(root: Path, left_id: str, right_id: str) -> str | None:
    """可选共同 base：两张单都在同一个 V7-02 系列时，取系列祖先链的 LCA。读失败/不在系列→None。"""
    try:
        from . import production_series as ps  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return None
    try:
        la = ps.series_ancestors(Path(root), left_id)
        ra = ps.series_ancestors(Path(root), right_id)
    except AppError:
        return None
    if la.get("series_id") != ra.get("series_id"):
        return None
    rids = set(ra.get("chain_ids") or [])
    for oid in reversed(la.get("chain_ids") or []):
        if oid in rids:
            return oid
    return None


def compute_plan(root: Path, left_order_id: Any, right_order_id: Any, *, base_id: Any = None,
                 auto_base: bool = True, base_source: str | None = None) -> dict:
    """只读计算合并计划（零写）。base_source 仅内部验证时保留原始来源（explicit|series_lca）。"""
    root = Path(root)
    left_doc, left_digest, _ = _load_order(root, left_order_id)
    right_doc, right_digest, _ = _load_order(root, right_order_id)
    base_doc: dict | None = None
    base_ref: dict | None = None
    if base_id is not None:
        base_doc, base_dig, _ = _load_order(root, base_id, missing_code="NF-OMG-004")
        base_ref = {"order_id": base_id, "digest": base_dig,
                    "source": base_source if base_source in ("explicit", "series_lca") else "explicit"}
    elif auto_base:
        found = _find_series_base(root, left_order_id, right_order_id)
        if found is not None:
            base_doc, base_dig, _ = _load_order(root, found)
            base_ref = {"order_id": found, "digest": base_dig, "source": "series_lca"}
    changes: list[dict] = []
    unchanged: list[str] = []
    for f in REUSABLE_FIELDS:
        in_l, in_r = f in left_doc, f in right_doc
        in_b = base_doc is not None and f in base_doc
        lv = left_doc.get(f)
        rv = right_doc.get(f)
        bv = base_doc.get(f) if base_doc is not None else None
        if _field_equal(in_l, lv, in_r, rv):
            unchanged.append(f)
            continue
        if base_doc is None:
            if in_l and not in_r:
                state = "only_left"
            elif in_r and not in_l:
                state = "only_right"
            else:
                state = "conflict"
        else:
            b_eq_l = _field_equal(in_b, bv, in_l, lv)
            b_eq_r = _field_equal(in_b, bv, in_r, rv)
            if b_eq_l and not b_eq_r:
                state = "only_right"
            elif b_eq_r and not b_eq_l:
                state = "only_left"
            else:
                state = "conflict"
        change: dict[str, Any] = {
            "path": f"$.{f}", "field": f, "state": state,
            "left": copy.deepcopy(lv) if in_l else None,
            "right": copy.deepcopy(rv) if in_r else None,
            "left_present": in_l, "right_present": in_r,
        }
        if base_doc is not None:
            change["base"] = copy.deepcopy(bv) if in_b else None
            change["base_present"] = in_b
        changes.append(change)
    paths_changed = {c["path"] for c in changes}
    conflicts = [c["path"] for c in changes if c["state"] == "conflict"]
    n_left = sum(1 for c in changes if c["state"] == "only_left")
    n_right = sum(1 for c in changes if c["state"] == "only_right")
    plan: dict[str, Any] = {
        "schema": PLAN_SCHEMA,
        "id": "",
        "left": {"order_id": left_order_id, "digest": left_digest},
        "right": {"order_id": right_order_id, "digest": right_digest},
        "base": base_ref,
        "changes": changes,
        "conflicts": conflicts,
        "unchanged_fields": [f for f in REUSABLE_FIELDS if f"$.{f}" not in paths_changed],
        "summary": {"total": len(changes), "conflict": len(conflicts), "only_left": n_left,
                    "only_right": n_right, "auto_mergeable": n_left + n_right,
                    "unchanged": len(REUSABLE_FIELDS) - len(changes)},
    }
    plan["id"] = "omp_" + _plan_body_digest(plan)[:16]
    plan["plan_digest"] = plan_digest(plan)
    issues = validate_plan(plan)
    if issues:  # pragma: no cover - 引擎自检
        raise _error_from_issues(issues)
    return plan


def plan_merge(root: Path, left_order_id: Any, right_order_id: Any, *, base_id: Any = None,
               auto_base: bool = True) -> dict:
    if base_id is not None and not auto_base:
        raise AppError("NF-OMG-009", message="--base 与 --no-base 互斥（显式 base 已指定三路，不能再禁用 base）",
                       fix="二选一：要么 --base po_...，要么 --no-base；失败零写", path="$.base")
    return compute_plan(root, left_order_id, right_order_id, base_id=base_id, auto_base=auto_base)


# --------------------------------------------------------------------------- choices

def _choices_error(plan: dict, *, missing: list[str], unknown: list[str], invalid: list[dict],
                   duplicate: list[str] | None = None, message: str = "") -> AppError:
    conflicts = list(plan.get("conflicts") or [])
    unresolved = [p for p in missing]
    for i in invalid:
        p = i.get("path")
        if p in conflicts and p not in unresolved:
            unresolved.append(p)
    parts: list[str] = []
    if missing:
        parts.append(f"缺少 {len(missing)} 个 conflict 的显式选择: {missing}")
    if unknown:
        parts.append(f"未知 choice 路径（不是本计划 conflict）: {unknown}")
    if invalid:
        parts.append("choice 类型/形状非法: " + ", ".join(str(i.get("path")) for i in invalid))
    if duplicate:
        parts.append(f"choices JSON 含重复键: {duplicate}")
    if not parts:
        parts = [message or "冲突选择非法"]
    result = {"conflicts": conflicts, "missing": missing, "unknown": unknown, "invalid": invalid,
              "duplicate": duplicate or [], "unresolved": unresolved, "choices": None,
              "plan_id": plan.get("id"), "plan_digest": plan.get("plan_digest"),
              "order_written": False, "receipt_written": False, "plan_written": False}
    return AppError("NF-OMG-006", message="合并冲突选择未解决：" + "；".join(parts) + "（未写入任何文件，未创建订单）",
                    fix="按 result.unresolved/missing/unknown/invalid/duplicate 为每个 conflict path 给 \"left\"、\"right\" 或 {\"manual\": <整字段新值>}；--choices 用无重复键 JSON",
                    path=(missing[0] if missing else (invalid[0].get("path") if invalid else (unknown[0] if unknown else None))),
                    result=result)


def parse_choices_text(text: Any, plan: dict) -> dict:
    """严格解析 choices JSON（禁重复键/浮点）；仅做语法与结构检查，不改写。返回原始 dict。"""
    if text is None:
        return {}
    if isinstance(text, dict):
        return copy.deepcopy(text)
    if not isinstance(text, str):
        raise _choices_error(plan, missing=list(plan.get("conflicts") or []), unknown=[], invalid=[],
                             message="choices 必须是 JSON object 文本")
    try:
        raw = loads_strict(text)
    except JsonParseError as exc:
        msg = str(exc)
        m = re.search(r"重复键: (.*)", msg)
        if m:
            key = m.group(1)
            raise _choices_error(plan, missing=[p for p in (plan.get("conflicts") or []) if p != key], unknown=[],
                                 invalid=[], duplicate=[key], message=f"choices JSON 含重复键: {key}") from exc
        raise _choices_error(plan, missing=list(plan.get("conflicts") or []), unknown=[], invalid=[],
                             message=f"choices 不是合法严格 JSON: {msg}") from exc
    if not isinstance(raw, dict):
        raise _choices_error(plan, missing=list(plan.get("conflicts") or []), unknown=[], invalid=[],
                             message="choices 顶层必须是 JSON object（path -> left|right|{manual:value}）")
    return raw


def normalize_choices(raw: Any, plan: dict) -> dict:
    """按计划校验 choices：每个 conflict 必须显式给 left|right|{"manual": value}；未知/缺失/类型错拒绝。"""
    conflicts = list(plan.get("conflicts") or [])
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise _choices_error(plan, missing=conflicts, unknown=[], invalid=[], message="choices 顶层必须是 object")
    missing = [p for p in conflicts if p not in raw]
    unknown = sorted(str(k) for k in raw if k not in set(conflicts))
    invalid: list[dict] = []
    norm: dict[str, Any] = {}
    for path in conflicts:  # 白名单顺序
        if path not in raw:
            continue
        val = raw[path]
        if isinstance(val, str) and val in ("left", "right"):
            norm[path] = val
        elif isinstance(val, dict) and set(val.keys()) == {"manual"}:
            norm[path] = {"manual": copy.deepcopy(val["manual"])}
        else:
            invalid.append({"path": path, "value": val,
                            "message": "必须是 \"left\" / \"right\" 或 {\"manual\": <整字段新值>}"})
    if missing or unknown or invalid:
        raise _choices_error(plan, missing=missing, unknown=unknown, invalid=invalid)
    return norm


# --------------------------------------------------------------------------- merged order build / apply

def _build_merged_order(plan: dict, left_doc: dict, right_doc: dict, choices: dict, *,
                        oid: str, merge_id: str, at: str, actor: str) -> dict:
    by_path = {c["path"]: c for c in plan["changes"]}
    auto_fields = [c["path"] for c in plan["changes"] if c["state"] in ("only_left", "only_right")]
    merged: dict[str, Any] = {
        "schema": "nf-production-order/1", "id": oid, "revision": 1, "title": "", "state": "draft",
        "runs": [], "release_digest": None, "created_at": at, "updated_at": at,
    }
    for f in REUSABLE_FIELDS:
        path = f"$.{f}"
        c = by_path.get(path)
        if c is None:
            if f in left_doc:
                merged[f] = copy.deepcopy(left_doc[f])
            elif f in right_doc:
                merged[f] = copy.deepcopy(right_doc[f])
            continue
        st = c["state"]
        if st == "only_left":
            merged[f] = copy.deepcopy(left_doc[f])
        elif st == "only_right":
            merged[f] = copy.deepcopy(right_doc[f])
        elif st == "conflict":
            ch = choices.get(path)
            if ch == "left":
                merged[f] = copy.deepcopy(left_doc[f])
            elif ch == "right":
                merged[f] = copy.deepcopy(right_doc[f])
            elif isinstance(ch, dict) and "manual" in ch:
                merged[f] = copy.deepcopy(ch["manual"])
            else:  # pragma: no cover - normalize_choices 已挡住
                raise _choices_error(plan, missing=[path], unknown=[], invalid=[])
        elif st == "same":
            if f in left_doc:
                merged[f] = copy.deepcopy(left_doc[f])
            elif f in right_doc:
                merged[f] = copy.deepcopy(right_doc[f])
    merged.setdefault("inputs", [])
    merged.setdefault("recipe", None)
    merged.setdefault("targets", [])
    base = plan.get("base")
    base_text = f"{base['order_id']}@{base['digest']}" if base else "none"
    detail = (
        f"order-merge {merge_id} plan={plan['id']} plan_digest={plan['plan_digest']} "
        f"left={plan['left']['order_id']}@{plan['left']['digest']} "
        f"right={plan['right']['order_id']}@{plan['right']['digest']} base={base_text} "
        f"auto_fields={','.join(auto_fields) or 'none'} choices={canonical_text(choices)}"
    )
    merged["history"] = [
        {"at": at, "actor": actor, "action": "created", "detail": f"created by order-merge {merge_id}", "revision": 1},
        {"at": at, "actor": actor, "action": "merged", "detail": detail, "revision": 1},
    ]
    return merged


def _validate_candidate(candidate: dict, plan: dict) -> str:
    try:
        canonical_text(candidate)
    except CanonicalError as exc:
        raise _choices_error(plan, missing=list(plan.get("conflicts") or []), unknown=[], invalid=[],
                             message=f"合并结果不可 canonical（manual 值含浮点等）: {exc}") from exc
    try:
        chk = core.call_ok("order-check", {"order": candidate})
    except AppError as exc:
        raise AppError("NF-OMG-011", message=f"合并生成的 draft 未通过原有 nf-production-order/1 校验: {exc.message}",
                       fix="检查 manual 值/父单字段；未写入任何文件", path=exc.path, result={"order_written": False}) from exc
    if not chk.get("valid"):
        raw = chk.get("issues") or [{}]
        invalid: list[dict] = []
        for i in raw:
            p = i.get("path")
            # order-check 的 path 是 $.intent 这类；映射回冲突路径
            if p in set(plan.get("conflicts") or []):
                invalid.append({"path": p, "value": None, "message": i.get("message")})
        if invalid:
            raise _choices_error(plan, missing=[], unknown=[], invalid=invalid,
                                 message="manual 值套用后未通过 order-check: " + "; ".join(f"{i['path']}: {i['message']}" for i in invalid))
        first = raw[0]
        fix = "按 issues[].path/fix 修正 manual 选择或父单字段；未写入任何文件"
        raise AppError("NF-OMG-011", message=f"合并生成的 draft 未通过原有 nf-production-order/1 校验: {first.get('message', '未知 issue')}",
                       fix=fix, path=first.get("path"), result={"issues": raw, "order_written": False})
    return digest(candidate)


def _new_order_id(root: Path) -> str:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    for _ in range(16):
        cand = f"po_{stamp}-{secrets.token_hex(3)}"
        if not (Path(root) / "orders" / f"{cand}.json").exists():
            return cand
    raise AppError("NF-OMG-008", message="生成唯一生产单 id 失败（重试 16 次）", fix="手工传 --order-id po_...；未写入任何文件")


def _new_merge_id(root: Path) -> str:
    for _ in range(16):
        cand = "om_" + secrets.token_hex(8)
        if not receipt_path(root, cand).exists():
            return cand
    raise AppError("NF-OMG-008", message="生成唯一合并 id 失败（重试 16 次）", fix="手工传 --id om_...；未写入任何文件")


def _make_receipt(plan: dict, choices: dict, *, merge_id: str, merged_order_id: str,
                  merged_order_digest: str, at: str, actor: str) -> dict:
    base = plan.get("base")
    auto_fields = [c["path"] for c in plan["changes"] if c["state"] in ("only_left", "only_right")]
    receipt: dict[str, Any] = {
        "schema": RECEIPT_SCHEMA,
        "merge_id": merge_id,
        "plan_id": plan["id"],
        "plan_digest": plan["plan_digest"],
        "left_order_id": plan["left"]["order_id"],
        "left_digest": plan["left"]["digest"],
        "right_order_id": plan["right"]["order_id"],
        "right_digest": plan["right"]["digest"],
        "base_order_id": base["order_id"] if base else None,
        "base_digest": base["digest"] if base else None,
        "choices": copy.deepcopy(choices),
        "auto_fields": auto_fields,
        "merged_order_id": merged_order_id,
        "merged_order_digest": merged_order_digest,
        "at": at,
        "by": actor,
        "receipt_digest": "",
    }
    receipt["receipt_digest"] = receipt_digest(receipt)
    return receipt


def apply_merge(root: Path, left_order_id: Any, right_order_id: Any, choices_text: Any = None, *,
                base_id: Any = None, auto_base: bool = True, order_id: Any = None, merge_id: Any = None,
                by: Any = None, at: Any = None, confirm: bool = False) -> dict:
    """按计划合并两单：必须 --confirm 且每个 conflict 显式 choices；成功创建全新 merged draft。"""
    root = Path(root)
    if not confirm:
        raise AppError("NF-OMG-007", message="order-merge apply 会新建合并订单、持久化计划与回执，必须显式 --confirm",
                       fix="先 nf order-merge plan 查看差异/冲突，再对每个 conflict 给 choices 并加 --confirm --by；失败零写",
                       path="$.confirm", result={"order_written": False, "receipt_written": False, "plan_written": False})
    actor = "user" if by is None else (by.strip() if isinstance(by, str) else "")
    if not actor:
        raise AppError("NF-OMG-007", message="order-merge apply 的 --by 不能为空白（具名操作人，默认 user）",
                       fix="加 --by human:alice 或省略（默认 user）；失败零写", path="$.by")
    if at is not None and (not isinstance(at, str) or not at.strip()):
        raise AppError("NF-OMG-007", message="--at 必须是非空 ISO8601 字符串或其他省略", fix="省略 --at 或给非空时间；失败零写", path="$.at")
    if order_id is not None and (not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id)):
        raise AppError("NF-OMG-009", message=f"新 --order-id 不合法: {order_id!r}", fix="给 po_... 或省略自动生成", path="$.order_id")
    if merge_id is not None and (not isinstance(merge_id, str) or not MERGE_ID_RE.fullmatch(merge_id)):
        raise AppError("NF-OMG-009", message=f"新 --id 不合法: {merge_id!r}", fix="给 om_... 或省略自动生成", path="$.id")
    if base_id is not None and not auto_base:
        raise AppError("NF-OMG-009", message="--base 与 --no-base 互斥（显式 base 已指定三路，不能再禁用 base）",
                       fix="二选一：要么 --base po_...，要么 --no-base；失败零写", path="$.base")
    ts = at or now_iso()

    # 1) 只读计划 + 严格解析/校验 choices（写盘前）
    plan0 = compute_plan(root, left_order_id, right_order_id, base_id=base_id, auto_base=auto_base)
    raw = parse_choices_text(choices_text, plan0)
    norm0 = normalize_choices(raw, plan0)
    # 预生成候选（用占位或指定 id）校验 manual 值/order-check，避免锁内才发现非法
    preview_mid = merge_id or ("om_" + "0" * 16)
    preview_oid = order_id or "po_prevalidate"
    left_doc0, _, _ = _load_order(root, left_order_id)
    right_doc0, _, _ = _load_order(root, right_order_id)
    candidate_preview = _build_merged_order(plan0, left_doc0, right_doc0, norm0, oid=preview_oid, merge_id=preview_mid, at=ts, actor=actor)
    _validate_candidate(candidate_preview, plan0)

    write_lock = merges_root(root) / ".write.lock"
    with _write_lock(write_lock):
        # 2) 锁内重读并复算计划（防并发/E 变化）
        plan = compute_plan(root, left_order_id, right_order_id, base_id=base_id, auto_base=auto_base)
        if plan["plan_digest"] != plan0["plan_digest"] or plan["id"] != plan0["id"]:
            raise AppError("NF-OMG-010", message="apply 期间合并计划已发生变化（父单/系列状态被并发修改）；未写入任何文件",
                           fix="重新运行 nf order-merge plan 查看最新差异后再 apply", path=plan["id"])
        raw2 = parse_choices_text(choices_text, plan)
        norm = normalize_choices(raw2, plan)
        left_doc, _, _ = _load_order(root, left_order_id)
        right_doc, _, _ = _load_order(root, right_order_id)
        oid = order_id or _new_order_id(root)
        op = root / "orders" / f"{oid}.json"
        if op.exists():
            raise AppError("NF-OMG-008", message=f"生产单已存在: {oid}", fix="换 --order-id；已有单请用 order show", path="$.order_id")
        parent_ids = {left_order_id, right_order_id, plan["base"]["order_id"] if plan.get("base") else None}
        if oid in parent_ids:
            raise AppError("NF-OMG-008", message=f"新 merged 订单 id 不能等于父单/基准单: {oid}",
                           fix="换 --order-id 或省略自动生成（必须创建全新订单，父母单不改）", path="$.order_id")
        mid = merge_id or _new_merge_id(root)
        rpath = receipt_path(root, mid)
        if rpath.exists():
            raise AppError("NF-OMG-008", message=f"合并回执 id 已存在: {mid}", fix="换 --id；已有合并用 show/list 查看", path="$.id")
        merged = _build_merged_order(plan, left_doc, right_doc, norm, oid=oid, merge_id=mid, at=ts, actor=actor)
        merged_dig = _validate_candidate(merged, plan)
        auto_fields = [c["path"] for c in plan["changes"] if c["state"] in ("only_left", "only_right")]
        receipt = _make_receipt(plan, norm, merge_id=mid, merged_order_id=oid, merged_order_digest=merged_dig, at=ts, actor=actor)
        r_issues = validate_receipt(receipt)
        if r_issues:
            raise _error_from_issues(r_issues)
        c_issues = _cross_issues(receipt, plan)
        if c_issues:
            raise _error_from_issues(c_issues)
        ppath = plan_path(root, plan["id"])
        plan_written = False
        order_written = False
        receipt_written = False
        try:
            if ppath.exists():
                existing = _read_plan_file(ppath)
                if existing.get("plan_digest") != plan["plan_digest"] or existing != plan:
                    raise AppError("NF-OMG-010", message=f"已持久化的计划 {ppath.name} 内容与本次计划不一致",
                                   fix="不要手改 order-merges/plans/；从可信备份恢复后重试", path=str(ppath))
            ensure_dir(root / "orders")
            ensure_dir(plans_root(root))
            from .commands import order_cmd as _order_cmd
            # Keep the per-order lock across plan/receipt writes AND rollback. Releasing it
            # before rollback lets another writer own the new order and then have it deleted.
            with _order_cmd._locked(root / "orders", oid):
                if op.exists():
                    raise AppError("NF-OMG-008", message=f"生产单已存在: {oid}", fix="换 --order-id；已有单请用 order show", path="$.order_id")
                try:
                    write_json_atomic(op, merged, canonical=True)
                    order_written = True
                    if not ppath.exists():
                        write_json_atomic(ppath, plan, canonical=True)
                        plan_written = True
                    write_json_atomic(rpath, receipt, canonical=True)
                    receipt_written = True
                except Exception:
                    # Rollback only files that still carry our own digest: never delete
                    # a later writer's version (also protected by the lock above).
                    if receipt_written:
                        try:
                            rdoc = json.loads(rpath.read_text(encoding="utf-8"))
                            if rdoc.get("receipt_digest") == receipt["receipt_digest"]:
                                rpath.unlink()
                        except (OSError, ValueError):
                            pass
                    if plan_written:
                        try:
                            pdoc = json.loads(ppath.read_text(encoding="utf-8"))
                            if pdoc.get("plan_digest") == plan["plan_digest"]:
                                ppath.unlink()
                        except (OSError, ValueError):
                            pass
                    if order_written:
                        try:
                            odoc = json.loads(op.read_text(encoding="utf-8"))
                            if digest(odoc) == merged_dig:
                                op.unlink()
                        except (OSError, ValueError):
                            pass
                    raise
        except Exception:
            raise
        return {
            "schema": APPLY_SCHEMA, "action": "merged",
            "merge_id": mid, "plan_id": plan["id"], "plan_digest": plan["plan_digest"],
            "plan": plan, "receipt": receipt, "receipt_digest": receipt["receipt_digest"],
            "choices": norm, "auto_fields": auto_fields,
            "merged_order": merged, "order": merged, "merged_order_id": oid,
            "merged_order_digest": merged_dig, "canonical_digest": merged_dig,
            "order_path": str(op), "plan_path": str(ppath), "receipt_path": str(rpath),
            "left": {"order_id": left_order_id, "digest": plan["left"]["digest"]},
            "right": {"order_id": right_order_id, "digest": plan["right"]["digest"]},
            "base": plan.get("base"),
            "parents_unchanged": True, "reused_plan": not plan_written,
            "order_written": True, "receipt_written": True, "plan_written": plan_written,
            "at": ts, "by": actor,
        }


# --------------------------------------------------------------------------- show / verify / list

def _merge_context(root: Path, merge_id: str) -> dict:
    root = Path(root)
    if not isinstance(merge_id, str) or not MERGE_ID_RE.fullmatch(merge_id):
        raise AppError("NF-OMG-002", message=f"合并回执 id 不合法或不存在: {merge_id!r}", fix="用 nf order-merge list 查看已有 om_... 合并回执", path="$.merge_id")
    rpath = receipt_path(root, merge_id)
    receipt = _read_receipt_file(rpath)
    ppath = plan_path(root, receipt["plan_id"])
    plan = _read_plan_file(ppath)
    cross = _cross_issues(receipt, plan)
    if cross:
        raise _error_from_issues(cross)
    left_live, _ = _try_live_order(root, receipt["left_order_id"])
    right_live, _ = _try_live_order(root, receipt["right_order_id"])
    base_live: dict | None = None
    if receipt.get("base_order_id") is not None:
        base_live, _ = _try_live_order(root, receipt["base_order_id"])
    merged_live, merged_doc = _try_live_order(root, receipt["merged_order_id"])
    for live, recorded in ((left_live, receipt["left_digest"]), (right_live, receipt["right_digest"]),
                           (base_live, receipt["base_digest"] if base_live is not None else None)):
        if live is None:
            continue
        live["recorded_digest"] = recorded
        live["unchanged"] = live.get("current_digest") == recorded
    merged_live["recorded_digest"] = receipt["merged_order_digest"]
    merged_live["digest_matches_created"] = merged_live.get("current_digest") == receipt["merged_order_digest"]
    parents_unchanged = bool(left_live.get("unchanged") and right_live.get("unchanged")
                             and (base_live is None or base_live.get("unchanged")))
    plan_current_match = False
    recomputed_current_plan_digest = None
    if parents_unchanged:
        try:
            if plan.get("base") is None:
                cur_plan = compute_plan(root, receipt["left_order_id"], receipt["right_order_id"], base_id=None, auto_base=False)
            else:
                cur_plan = compute_plan(root, receipt["left_order_id"], receipt["right_order_id"],
                                        base_id=plan["base"]["order_id"], auto_base=False, base_source=plan["base"]["source"])
            recomputed_current_plan_digest = cur_plan["plan_digest"]
            plan_current_match = recomputed_current_plan_digest == plan["plan_digest"]
        except AppError:
            plan_current_match = False
    choice_ok = set(receipt["choices"].keys()) == set(plan["conflicts"])
    merged_valid = bool(merged_live.get("valid"))
    checks = {
        "receipt_digest_ok": True,
        "plan_digest_ok": True,
        "cross_consistent": True,
        "choices_complete": choice_ok,
        "parents_unchanged": parents_unchanged,
        "plan_matches_parents": plan_current_match,
        "merged_order_exists": bool(merged_live.get("exists")),
        "merged_order_valid": merged_valid,
        "merged_order_digest_matches_record": bool(merged_live.get("digest_matches_created")),
    }
    return {"root": root, "receipt": receipt, "plan": plan, "receipt_path": rpath, "plan_path": ppath,
            "left_live": left_live, "right_live": right_live, "base_live": base_live,
            "merged_live": merged_live, "merged_doc": merged_doc, "checks": checks,
            "plan_current_match": plan_current_match,
            "recomputed_current_plan_digest": recomputed_current_plan_digest}


def show_merge(root: Path, ref: Any) -> dict:
    """只读：传 om_... 显示合并回执+计划+实时血缘；传 omp_... 显示已持久化计划。"""
    root = Path(root)
    if isinstance(ref, str) and PLAN_ID_RE.fullmatch(ref):
        ppath = plan_path(root, ref)
        plan = _read_plan_file(ppath)
        return {"schema": PLAN_SHOW_SCHEMA, "plan": plan, "plan_id": plan["id"],
                "plan_digest": plan["plan_digest"], "recomputed_digest": plan_digest(plan),
                "verified": True, "path": str(ppath)}
    ctx = _merge_context(root, ref)
    receipt = ctx["receipt"]
    plan = ctx["plan"]
    checks = ctx["checks"]
    merged_live = ctx["merged_live"]
    verified = bool(checks["plan_matches_parents"] and checks["merged_order_valid"] and checks["parents_unchanged"])
    return {
        "schema": SHOW_SCHEMA, "merge_id": receipt["merge_id"], "receipt": receipt, "plan": plan,
        "receipt_digest": receipt["receipt_digest"], "recomputed_receipt_digest": receipt_digest(receipt),
        "plan_digest": plan["plan_digest"], "recomputed_plan_digest": plan_digest(plan),
        "plan_id": plan["id"], "choices": receipt["choices"], "auto_fields": receipt["auto_fields"],
        "left": ctx["left_live"], "right": ctx["right_live"], "base": ctx["base_live"],
        "orders": {"left": ctx["left_live"], "right": ctx["right_live"], "base": ctx["base_live"], "merged": merged_live},
        "merged_order": merged_live, "merged_order_id": receipt["merged_order_id"],
        "merged_order_state": merged_live.get("state"), "merged_order_valid": merged_live.get("valid"),
        "checks": checks, "verified": verified,
        "parents_unchanged": checks["parents_unchanged"],
        "plan_current_match": ctx["plan_current_match"],
        "recomputed_current_plan_digest": ctx["recomputed_current_plan_digest"],
        "path": str(ctx["receipt_path"]), "plan_path": str(ctx["plan_path"]),
    }


def verify_merge(root: Path, merge_id: Any) -> dict:
    """只读验证：回执/计划摘要、交叉一致性、父母单未变、当前计划复算、merged 单 order-check 有效。"""
    root = Path(root)
    if not isinstance(merge_id, str) or not MERGE_ID_RE.fullmatch(merge_id):
        raise AppError("NF-OMG-002", message=f"合并回执 id 不合法或不存在: {merge_id!r}", fix="用 nf order-merge list 查看已有 om_... 合并回执", path="$.merge_id")
    ctx = _merge_context(root, merge_id)
    receipt = ctx["receipt"]
    plan = ctx["plan"]
    checks = ctx["checks"]
    merged_live = ctx["merged_live"]
    if not ctx["merged_live"].get("exists"):
        raise AppError("NF-OMG-011", message=f"合并订单 {receipt['merged_order_id']} 不存在（记录在回执中但文件缺失）",
                       fix="从可信备份恢复 merged 订单；不要伪造/覆盖回执", path=f"orders/{receipt['merged_order_id']}.json",
                       result={"checks": checks})
    if not merged_live.get("valid"):
        raise AppError("NF-OMG-011", message=f"合并订单 {receipt['merged_order_id']} 未通过 nf-production-order/1 校验",
                       fix="用 nf order check 定位并修复 merged 订单；verify 不可通过", path="$.merged_order", result={"checks": checks})
    verified = bool(checks["receipt_digest_ok"] and checks["plan_digest_ok"] and checks["cross_consistent"]
                    and checks["choices_complete"] and checks["parents_unchanged"] and checks["plan_matches_parents"]
                    and checks["merged_order_exists"] and checks["merged_order_valid"])
    if not verified:
        raise AppError("NF-OMG-010", message="合并验证未通过：父母单/当前计划与回执记录不一致或 merged 单无效",
                       fix="不要手改父单/回执/计划；重新 nf order-merge plan 查看当前差异，必要时重新合并",
                       result={"verified": False, "checks": checks})
    return {
        "schema": VERIFY_SCHEMA, "merge_id": receipt["merge_id"], "verified": True, "checks": checks,
        "receipt_digest": receipt["receipt_digest"], "plan_id": plan["id"], "plan_digest": plan["plan_digest"],
        "merged_order_id": receipt["merged_order_id"], "merged_order_digest": receipt["merged_order_digest"],
        "merged_order_current_digest": merged_live.get("current_digest"),
        "merged_order_state": merged_live.get("state"), "merged_order_revision": merged_live.get("revision"),
        "merged_order_valid": True, "lifecycle_changed_since_merge": not checks["merged_order_digest_matches_record"],
        "left": ctx["left_live"], "right": ctx["right_live"], "base": ctx["base_live"],
        "at": receipt["at"], "by": receipt["by"], "path": str(ctx["receipt_path"]),
    }


def _merge_summary(receipt: dict, path: Path) -> dict:
    return {"merge_id": receipt["merge_id"], "plan_id": receipt["plan_id"], "plan_digest": receipt["plan_digest"],
            "merged_order_id": receipt["merged_order_id"], "merged_order_digest": receipt["merged_order_digest"],
            "left_order_id": receipt["left_order_id"], "left_digest": receipt["left_digest"],
            "right_order_id": receipt["right_order_id"], "right_digest": receipt["right_digest"],
            "base_order_id": receipt["base_order_id"], "base_digest": receipt["base_digest"],
            "choices": receipt["choices"], "choice_count": len(receipt["choices"]),
            "auto_fields": receipt["auto_fields"], "at": receipt["at"], "by": receipt["by"],
            "receipt_digest": receipt["receipt_digest"], "path": str(path)}


def list_merges(root: Path) -> dict:
    """只读：列出 <root>/order-merges/om_*.json；坏/被改回执或计划进 invalid[] 不静默跳过。"""
    root = Path(root)
    rows: list[dict] = []
    invalid: list[dict] = []
    for p in _receipt_files(root):
        try:
            ctx = _merge_context(root, p.stem)
        except AppError as exc:
            invalid.append({"file": p.name, "path": str(p),
                            "error": {"code": exc.code, "message": exc.message, "fix": exc.fix, "path": exc.path}})
        else:
            rows.append(_merge_summary(ctx["receipt"], p))
    rows.sort(key=lambda r: r["merge_id"])
    digest_input = {"merges": rows, "invalid": [{"file": i["file"], "error": i["error"]} for i in invalid]}
    return {"schema": LIST_SCHEMA, "root": str(root), "total": len(rows) + len(invalid),
            "valid_count": len(rows), "invalid_count": len(invalid), "merges": rows, "invalid": invalid,
            "list_digest": digest(digest_input)}
