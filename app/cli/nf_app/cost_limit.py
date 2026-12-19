"""V7-60 单次成本上限 · nf-cost-ledger/1 纯 Python 引擎。

生产单(orders)级与任务级(token/amount)预算账本：
- create 声明 order 限额与/或具名 task 限额（同一账本一种 currency，微单位 amount_micro；至少一个非空限额）；
  声明了 limits.tasks 时只接受已声明任务；未声明任何任务时订单级账本接受任意合法 att_/st_ 任务。
- authorize 只读预检：已用 + 预计 <= 限额 → allowed；超过 → denied（逐条给 which/kind/limit/used/remaining/
  estimated/projected/over_by/reason）；账本非 active → 拒绝 already_stopped。
- record 记录实际 usage（含 failed provider/trial 的 tokens 与成本）：累计 totals/by_task；达到或超过任一适用限额 →
  state=limit_reached（恰好达到）|stopped（有超额）；之后 authorize/record 一律拒绝且零写（先 raise 提高限额）。
- raise 需 --confirm + 具名人类 --by + 非空 --reason，仅提高既有 order/task 限额（严格大于旧值；降低/不变拒绝），
  history 保留旧值与前后状态/totals 快照；提高后 used<新 limit 恢复 active，否则仍 halted。
- status/bill 只读回看：逐次 usage、per-task subtotal、totals、limits、remaining/overage、stop、history；
  bill 不含当前时间，同账本多次回看逐字节一致（确定性 bill_digest）。
- verify fail-closed 复算：closed schema / ledger_digest / id 公式 / limits / 逐 usage entry_digest+tokens+error 规则 /
  totals 重算 / state+stop 重算 / history seq+digest+limits 链+changes+totals_at 状态 / expected_digest(stale)。
- 纯 Python；不调用 provider/LLM/网络/支付网关；未接 Rust op / MCP / Studio / TUI。
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator

from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict
from .errors import AppError
from .io_utils import write_bytes_atomic
from .paths import schema_dir

DOC_SCHEMA = "nf-cost-ledger/1"
CREATE_SCHEMA = "nf-cost-create/1"
AUTHORIZE_SCHEMA = "nf-cost-authorize/1"
RECORD_SCHEMA = "nf-cost-record/1"
STATUS_SCHEMA = "nf-cost-status/1"
BILL_SCHEMA = "nf-cost-bill/1"
RAISE_SCHEMA = "nf-cost-raise/1"
VERIFY_SCHEMA = "nf-cost-verify/1"

LEDGERS_DIR = "cost-ledgers"

LEDGER_RE = re.compile(r"^cst_[0-9a-f]{16}$")
ORDER_RE = re.compile(r"^po_[a-z0-9][a-z0-9-]{1,62}$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
TASK_RE = re.compile(r"^(att|st)_[0-9a-f]{16}$")
USAGE_ID_RE = re.compile(r"^cus_[a-z0-9][a-z0-9_-]{0,31}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
MACHINE_RE = re.compile(
    r"(^|[^a-z0-9])(ai|ai\.|a\.i\.|bot|model|gpt|llm|agent|machine|auto|system|robot|assistant|claude|deepseek)([^a-z0-9]|$)"
)

KINDS = ("tokens", "amount_micro")
STATES = ("active", "limit_reached", "stopped")
STATUSES = ("succeeded", "failed")
MAX_TOKENS = 1000000000000000
MAX_AMOUNT_MICRO = 1000000000000000000
MAX_PURPOSE = 120
MAX_REF = 500
MAX_PROVIDER = 80
MAX_ERROR = 2000
MAX_REASON = 1000
MAX_HUMAN = 120
MAX_TASKS = 256
MAX_USAGE = 100000
MAX_HISTORY = 1000

SCHEMA_FILES = {
    "doc": "nf-cost-ledger.schema.json",
    "create": "nf-cost-create.schema.json",
    "authorize": "nf-cost-authorize.schema.json",
    "record": "nf-cost-record.schema.json",
    "status": "nf-cost-status.schema.json",
    "bill": "nf-cost-bill.schema.json",
    "raise": "nf-cost-raise.schema.json",
    "verify": "nf-cost-verify.schema.json",
}

CHECK_KEYS = (
    "schema", "ledger_digest", "id", "limits", "usage", "totals", "state", "stop", "history", "expected_digest",
)
STALE_CODES = {"expected_digest_mismatch"}

SYSTEM_ACTOR = {"id": "system", "kind": "system", "name": "nf cost-limit create"}

_FIX = {
    "NF-CST-001": "按 nf cost-limit --help 与 app/schema/cost_limit/ closed schema 修正输入：order_id=po_<小写字母数字->、currency=3 位大写、限额为非负整数（tokens<=1e15 / amount_micro<=1e18）且至少一个非空限额；task_id=att_|st_<16hex>；声明了任务级预算时只能使用 limits.tasks 中声明的任务；estimated/tokens_in/tokens_out/amount_micro 非负整数且 usage 不为零消耗；failed 必须带非空 --error；--at 为 UTC YYYY-MM-DDTHH:MM:SSZ；--expect-digest 为 64 位小写 hex",
    "NF-CST-002": "核对 --root 与 LEDGER 引用（cst_<16hex> id 或 cost-ledgers/<id>.json 路径）；账本不存在、不可读、不是普通文件、坏 JSON（禁 BOM/重复键/浮点）或写入失败时拒绝，不创建不编造",
    "NF-CST-003": "不要手改 cost-ledgers/*.json；用 nf cost-limit verify LEDGER 看 issues[].code/path 定位；ledger_digest/id/limits/usage entry_digest/totals/state/stop/history 任一被改都会被重算检出；本工具不自动修复",
    "NF-CST-004": "账本已 stale：--expect-digest 与当前 ledger_digest 不一致（调用方持旧版本）；用 status/bill/verify 取最新摘要后重试；零写",
    "NF-CST-005": "策略/人工闸拒绝（零写）：raise 需显式 --confirm + 具名人类 --by（拒绝机器/模型样身份）+ 非空 --reason；raise 只提高既有 order/task 限额且新值必须严格大于旧值（降低/不变/低于已用均拒绝）；history 上限 1000 条",
    "NF-CST-006": "预算拒绝（零写）：账本 state=limit_reached|stopped 时不再接受任何 authorize 放行或 record；或 authorize 预计用量超过剩余限额（projected_exceeds_limit）。看 result.limit/stop 的 which/kind/limit/used/remaining/projected/over_by/reason；需具名人类 raise 提高限额后恢复 active",
    "NF-CST-007": "冲突（零写）：同一 order/currency 已有账本且限额不同（不覆盖合并；用 raise 提高既有或换 currency 另建）；或 --usage-id 已存在但内容不同；或 usage id 重复",
}


def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=_FIX.get(code, "按 nf cost-limit --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _at(at: Any, what: str = "--at") -> str:
    if at is None:
        return now_iso()
    if not isinstance(at, str) or not AT_RE.fullmatch(at.strip()):
        _err("NF-CST-001", "%s 必须为 UTC ISO YYYY-MM-DDTHH:MM:SSZ" % what, path="$.at")
    return at.strip()


def _text(value: Any, what: str, *, max_len: int, path: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > max_len:
        _err("NF-CST-001", "%s 必须是非空字符串（<=%d）" % (what, max_len), path=path)
    return value.strip()


def _limit_value(value: Any, what: str, *, maximum: int, path: str, allow_zero: bool = True) -> int | None:
    if value is None:
        return None
    if not _is_int(value) or value < (0 if allow_zero else 1) or value > maximum:
        _err("NF-CST-001", "%s 必须为 %s整数（0..%d，实际 %r）" % (what, "非负" if allow_zero else "正", maximum, value), path=path)
    return int(value)


def _task_id(value: Any, what: str = "task_id", path: str = "$.task_id") -> str:
    if not isinstance(value, str) or not TASK_RE.fullmatch(value):
        _err("NF-CST-001", "%s 必须为 att_<16hex> 或 st_<16hex> 任务 id（实际 %r）" % (what, value), path=path)
    return value


def _order_id(value: Any) -> str:
    if not isinstance(value, str) or not ORDER_RE.fullmatch(value):
        _err("NF-CST-001", "order_id 必须符合生产单格式 po_[a-z0-9][a-z0-9-]{1,62}（实际 %r）" % (value,), path="$.order_id")
    return value


def _currency(value: Any) -> str:
    if not isinstance(value, str) or not CURRENCY_RE.fullmatch(value):
        _err("NF-CST-001", "currency 必须为 3 位大写币种码（如 USD；实际 %r）" % (value,), path="$.currency")
    return value


def _epath(err: Any) -> str:
    out = ""
    for part in list(err.absolute_path):
        out += "/" + str(part).replace("~", "~0").replace("/", "~1")
    return out


_VALIDATORS: dict[str, Draft202012Validator] = {}


def _validator(key: str) -> Draft202012Validator:
    doc = json.loads((schema_dir() / "cost_limit" / SCHEMA_FILES[key]).read_text(encoding="utf-8"))
    return Draft202012Validator(doc)


def _schema_issues(key: str, doc: Any, limit: int = 30) -> list[dict]:
    v = _VALIDATORS.get(key)
    if v is None:
        v = _validator(key)
        _VALIDATORS[key] = v
    errs = sorted(v.iter_errors(doc), key=lambda e: (_epath(e), e.message))
    return [{"code": "schema_invalid", "path": "$" + _epath(e), "reason": str(e.message)[:300]} for e in errs[:limit]]


def _schema_check(key: str, doc: Any, what: str) -> None:
    issues = _schema_issues(key, doc)
    if issues:
        f = issues[0]
        _err("NF-CST-001", "%s 不符合 closed schema：%s %s" % (what, f["path"], f["reason"]), path=f["path"])


def _normalize_human(raw: Any, what: str = "by") -> dict:
    if isinstance(raw, str):
        text = raw.strip()
        if not text or len(text) > MAX_HUMAN:
            _err("NF-CST-005", "%s 必须是非空具名人类标识（<=120），缺/空/类型错拒绝；零写" % what, path="$.by")
        if MACHINE_RE.search(text.lower()):
            _err("NF-CST-005", "%s=%r 看起来是机器/模型/自动身份；raise 只接受具名人类 principal；零写" % (what, text), path="$.by")
        return {"id": text, "kind": "human", "name": text}
    if isinstance(raw, dict):
        allowed = {"id", "kind", "name", "role"}
        extra = set(raw) - allowed
        if extra:
            _err("NF-CST-005", "%s 含未知字段：%s；只允许 id/kind/name/role；零写" % (what, sorted(extra)), path="$.by")
        if raw.get("kind") != "human":
            _err("NF-CST-005", "%s.kind 必须是 human（实际 %r）；机器/模型/自动身份拒绝；零写" % (what, raw.get("kind")), path="$.by.kind")
        ident = raw.get("id")
        name = raw.get("name", ident)
        if not isinstance(ident, str) or not ident.strip() or len(ident) > MAX_HUMAN:
            _err("NF-CST-005", "%s.id 必须是非空具名人类标识（<=120）；零写" % what, path="$.by.id")
        if not isinstance(name, str) or not name.strip() or len(name) > MAX_HUMAN:
            _err("NF-CST-005", "%s.name 必须是非空字符串（<=120）；零写" % what, path="$.by.name")
        ident = ident.strip()
        name = name.strip()
        if MACHINE_RE.search((ident + " " + name).lower()):
            _err("NF-CST-005", "%s 持有机器/模型/自动身份特征；只接受具名人类 principal；零写" % what, path="$.by")
        out: dict[str, Any] = {"id": ident, "kind": "human", "name": name}
        role = raw.get("role")
        if role is not None:
            if not isinstance(role, str) or not role.strip() or len(role) > 80:
                _err("NF-CST-005", "%s.role 必须是非空字符串（<=80）；零写" % what, path="$.by.role")
            out["role"] = role.strip()
        return out
    _err("NF-CST-005", "%s 缺失或类型非法（需具名人类字符串或 {id,kind:'human',name} 对象）；零写" % what, path="$.by")
    return {}  # pragma: no cover


# --------------------------------------------------------------------------- ids / totals / limits helpers

def ledger_id_for(order_id: str, currency: str) -> str:
    return "cst_" + digest({"schema": "nf-cost-ledger-id/1", "order_id": order_id, "currency": currency})[:16]


def _zero_account() -> dict:
    return {"tokens": 0, "amount_micro": 0, "tokens_in": 0, "tokens_out": 0, "usage_count": 0, "failed_count": 0}


def _compute_totals(usage: list[dict]) -> dict:
    order = _zero_account()
    by_task: dict[str, dict] = {}
    for u in usage:
        tid = u["task_id"]
        acct = by_task.setdefault(tid, _zero_account())
        for acct_i in (order, acct):
            acct_i["tokens_in"] += u["tokens_in"]
            acct_i["tokens_out"] += u["tokens_out"]
            acct_i["tokens"] += u["tokens"]
            acct_i["amount_micro"] += u["amount_micro"]
            acct_i["usage_count"] += 1
            if u["status"] == "failed":
                acct_i["failed_count"] += 1
    return {"order": order, "by_task": {k: by_task[k] for k in sorted(by_task)}}


def _empty_limits() -> dict:
    return {"order": {}, "tasks": {}}


def _which(scope: str, task_id: str | None, kind: str) -> str:
    return ("order." if scope == "order" else "task." + str(task_id) + ".") + kind


def _breach(scope: str, task_id: str | None, kind: str, limit: int, used: int) -> dict:
    return {
        "which": _which(scope, task_id, kind), "scope": scope, "task_id": task_id, "kind": kind,
        "limit": limit, "used": used, "remaining": max(0, limit - used), "over_by": max(0, used - limit),
    }


def _collect_breaches(limits: dict, totals: dict) -> list[dict]:
    out: list[dict] = []
    order_limits = limits.get("order") if isinstance(limits.get("order"), dict) else {}
    order_totals = totals.get("order") if isinstance(totals.get("order"), dict) else _zero_account()
    for kind in KINDS:
        if kind in order_limits and _is_int(order_totals.get(kind)) and order_totals[kind] >= order_limits[kind]:
            out.append(_breach("order", None, kind, order_limits[kind], order_totals[kind]))
    task_limits = limits.get("tasks") if isinstance(limits.get("tasks"), dict) else {}
    by_task = totals.get("by_task") if isinstance(totals.get("by_task"), dict) else {}
    for tid in sorted(task_limits):
        tl = task_limits[tid] if isinstance(task_limits[tid], dict) else {}
        tt = by_task.get(tid) if isinstance(by_task.get(tid), dict) else _zero_account()
        for kind in KINDS:
            if kind in tl and _is_int(tt.get(kind)) and tt[kind] >= tl[kind]:
                out.append(_breach("task", tid, kind, tl[kind], tt[kind]))
    return out


def _stop_message(b: dict, state: str) -> str:
    desc = ("订单 " if b["scope"] == "order" else "任务 " + str(b["task_id"]) + " ") + b["kind"]
    if b["over_by"] > 0:
        return "%s 已超限：used=%d limit=%d over_by=%d；已停止继续消耗，raise 提高限额后方可继续" % (
            desc, b["used"], b["limit"], b["over_by"])
    return "%s 已达上限：used=%d limit=%d over_by=0；已停止继续消耗，raise 提高限额后方可继续" % (
        desc, b["used"], b["limit"])


def _derive_state(limits: dict, totals: dict, at: str | None) -> tuple[str, dict | None]:
    breaches = _collect_breaches(limits, totals)
    if not breaches:
        return "active", None
    state = "stopped" if any(b["over_by"] > 0 for b in breaches) else "limit_reached"
    b = breaches[0]
    stop = {
        "which": b["which"], "scope": b["scope"], "task_id": b["task_id"], "kind": b["kind"],
        "limit": b["limit"], "used": b["used"], "over_by": b["over_by"],
        "at": at if at is not None else now_iso(), "breaches": copy.deepcopy(breaches),
        "message": _stop_message(b, state),
    }
    return state, stop


def _limits_diff(before: dict, after: dict) -> list[dict]:
    changes: list[dict] = []

    def add(scope: str, tid: str | None, kind: str, old: Any, new: Any) -> None:
        if old != new:
            changes.append({"scope": scope, "task_id": tid, "kind": kind, "from": old, "to": new})

    bo = before.get("order", {}) if isinstance(before.get("order"), dict) else {}
    ao = after.get("order", {}) if isinstance(after.get("order"), dict) else {}
    for kind in KINDS:
        add("order", None, kind, bo.get(kind), ao.get(kind))
    bt = before.get("tasks", {}) if isinstance(before.get("tasks"), dict) else {}
    at = after.get("tasks", {}) if isinstance(after.get("tasks"), dict) else {}
    for tid in sorted(set(bt) | set(at)):
        b = bt.get(tid) if isinstance(bt.get(tid), dict) else {}
        a = at.get(tid) if isinstance(at.get(tid), dict) else {}
        for kind in KINDS:
            add("task", tid, kind, b.get(kind), a.get(kind))
    return changes


def _all_task_ids(limits: dict, totals: dict) -> list[str]:
    declared = limits.get("tasks") if isinstance(limits.get("tasks"), dict) else {}
    used = totals.get("by_task") if isinstance(totals.get("by_task"), dict) else {}
    return sorted(set(declared) | set(used))


def _remaining_view(limits: dict, totals: dict) -> dict:
    order_limits = limits.get("order") if isinstance(limits.get("order"), dict) else {}
    order_totals = totals.get("order") if isinstance(totals.get("order"), dict) else _zero_account()
    order = {k: (max(0, order_limits[k] - order_totals.get(k, 0)) if k in order_limits else None) for k in KINDS}
    task_limits = limits.get("tasks") if isinstance(limits.get("tasks"), dict) else {}
    by_task_totals = totals.get("by_task") if isinstance(totals.get("by_task"), dict) else {}
    by_task: dict[str, dict] = {}
    for tid in _all_task_ids(limits, totals):
        tl = task_limits.get(tid) if isinstance(task_limits.get(tid), dict) else {}
        tt = by_task_totals.get(tid) if isinstance(by_task_totals.get(tid), dict) else _zero_account()
        by_task[tid] = {k: (max(0, tl[k] - tt.get(k, 0)) if k in tl else None) for k in KINDS}
    return {"order": order, "by_task": by_task}


def _overage_view(limits: dict, totals: dict) -> dict:
    order_limits = limits.get("order") if isinstance(limits.get("order"), dict) else {}
    order_totals = totals.get("order") if isinstance(totals.get("order"), dict) else _zero_account()
    order = {k: (max(0, order_totals.get(k, 0) - order_limits[k]) if k in order_limits else 0) for k in KINDS}
    task_limits = limits.get("tasks") if isinstance(limits.get("tasks"), dict) else {}
    by_task_totals = totals.get("by_task") if isinstance(totals.get("by_task"), dict) else {}
    by_task: dict[str, dict] = {}
    for tid in _all_task_ids(limits, totals):
        tl = task_limits.get(tid) if isinstance(task_limits.get(tid), dict) else {}
        tt = by_task_totals.get(tid) if isinstance(by_task_totals.get(tid), dict) else _zero_account()
        by_task[tid] = {k: (max(0, tt.get(k, 0) - tl[k]) if k in tl else 0) for k in KINDS}
    return {"order": order, "by_task": by_task}


def _task_views(doc: dict) -> dict:
    limits = doc["limits"]
    totals = doc["totals"]
    order_limits = limits.get("order", {})
    task_limits = limits.get("tasks", {})
    order_totals = totals["order"]
    by_task_totals = totals.get("by_task", {})
    out: dict[str, dict] = {}
    for tid in _all_task_ids(limits, totals):
        tt = by_task_totals.get(tid, _zero_account())
        own = task_limits.get(tid, {})
        own_breaches = _collect_breaches({"order": {}, "tasks": {tid: own}}, {"order": tt, "by_task": {tid: tt}})
        own_state = "active" if not own_breaches else ("stopped" if any(b["over_by"] > 0 for b in own_breaches) else "limit_reached")
        own_limits = {k: (own[k] if k in own else None) for k in KINDS}
        remaining = {k: (max(0, own[k] - tt[k]) if k in own else None) for k in KINDS}
        overage = {k: (max(0, tt[k] - own[k]) if k in own else 0) for k in KINDS}
        eff: dict[str, int | None] = {}
        for k in KINDS:
            cands: list[int] = []
            if k in order_limits:
                cands.append(max(0, order_limits[k] - order_totals[k]))
            if k in own:
                cands.append(max(0, own[k] - tt[k]))
            eff[k] = min(cands) if cands else None
        out[tid] = {
            "task_id": tid, "declared": tid in task_limits, "usage_count": tt["usage_count"],
            "failed_count": tt["failed_count"], "tokens_in": tt["tokens_in"], "tokens_out": tt["tokens_out"],
            "tokens": tt["tokens"], "amount_micro": tt["amount_micro"], "limits": own_limits,
            "remaining": remaining, "overage": overage, "effective_remaining": eff,
            "own_state": own_state, "can_spend": doc["state"] == "active" and own_state == "active",
        }
    return out


# --------------------------------------------------------------------------- load / write

def _rel_inside(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def _doc_path(root: Path, ref: Any) -> Path:
    s = str(ref or "").strip()
    if LEDGER_RE.fullmatch(s):
        return root / LEDGERS_DIR / (s + ".json")
    p = Path(s).expanduser()
    if not p.is_absolute():
        cand = root / s
        if cand.exists() or cand.is_symlink():
            p = cand
    return p


def _load_doc(root: Path, ref: Any) -> tuple[Path, Any, str]:
    p = _doc_path(root, ref)
    if p.is_symlink() or not p.is_file():
        _err("NF-CST-002", "cost ledger 不存在或不是普通文件：%s（可用 nf cost-limit status <cst_id> 查看）" % str(p), path=str(ref))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-CST-002", "cost ledger 不可读：%s: %s" % (str(p), str(exc)), path=str(ref))
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-CST-002", "cost ledger 不是合法严格 JSON（可能被改/坏文件）：%s" % str(exc)[:200], path=str(ref))
    rel = _rel_inside(root, p) or str(p.resolve())
    return p, doc, rel


def _write_doc(p: Path, doc: dict) -> None:
    data = canonical_bytes(doc)
    try:
        write_bytes_atomic(p, data)
        back = p.read_bytes()
    except OSError as exc:
        _err("NF-CST-002", "写入 cost ledger 失败：%s" % str(exc)[:160], path=str(p))
        return  # pragma: no cover
    if back != data:
        _err("NF-CST-002", "写入后字节/canonical 自检不符：" + str(p), path=str(p))


def _seal(doc: dict) -> dict:
    doc["ledger_digest"] = digest({k: v for k, v in doc.items() if k != "ledger_digest"})
    return doc


# --------------------------------------------------------------------------- verify

def _safe_derive(limits: Any, totals: Any, at: str | None) -> tuple[str, dict | None] | None:
    try:
        if not isinstance(limits, dict) or not isinstance(totals, dict):
            return None
        return _derive_state(limits, totals, at)
    except (KeyError, TypeError, ValueError):
        return None


def _verify_doc(doc: Any) -> tuple[list[dict], dict]:
    issues: list[dict] = []
    checks = {k: True for k in CHECK_KEYS}

    def add(cat: str, code: str, path: str, reason: str) -> None:
        issues.append({"code": code, "path": path, "reason": reason[:300]})
        if cat in checks:
            checks[cat] = False

    if not isinstance(doc, dict):
        add("schema", "schema_invalid", "$", "cost-ledger 顶层必须是 JSON 对象")
        return issues, checks
    for it in _schema_issues("doc", doc):
        add("schema", it["code"], it["path"], it["reason"])
    try:
        calc = digest({k: v for k, v in doc.items() if k != "ledger_digest"})
    except (CanonicalError, TypeError, ValueError):
        calc = None
    if calc != doc.get("ledger_digest"):
        add("ledger_digest", "ledger_digest_mismatch", "$.ledger_digest", "ledger_digest 复算不符（内容被改）")
    order_id = doc.get("order_id")
    currency = doc.get("currency")
    lid = doc.get("id")
    if (not isinstance(lid, str) or not LEDGER_RE.fullmatch(lid) or not isinstance(order_id, str)
            or not ORDER_RE.fullmatch(order_id) or not isinstance(currency, str) or not CURRENCY_RE.fullmatch(currency)):
        add("id", "id_mismatch", "$.id", "id/order_id/currency 形态非法，无法复算 cst_ id")
    elif lid != ledger_id_for(order_id, currency):
        add("id", "id_mismatch", "$.id", "id 与 cst_+digest({order_id,currency})[:16] 不符")

    limits = doc.get("limits")
    limits_ok = isinstance(limits, dict)
    if limits_ok:
        ol = limits.get("order") if isinstance(limits.get("order"), dict) else {}
        tl_map = limits.get("tasks") if isinstance(limits.get("tasks"), dict) else {}
        if not isinstance(limits.get("order"), dict) or not isinstance(limits.get("tasks"), dict):
            add("limits", "limits_invalid", "$.limits", "limits.order 必须对象、limits.tasks 必须对象")
            limits_ok = False
        else:
            if not ol and not any(isinstance(v, dict) and bool(v) for v in tl_map.values()):
                add("limits", "limits_empty", "$.limits", "至少需要一个非空限额（order 或 task 的 tokens/amount_micro）")
            if len(tl_map) > MAX_TASKS:
                add("limits", "limits_tasks_too_many", "$.limits.tasks", "limits.tasks 超过 %d 个上限" % MAX_TASKS)
            for tid, tl in tl_map.items():
                if not isinstance(tid, str) or not TASK_RE.fullmatch(tid):
                    add("limits", "limits_task_id_invalid", "$.limits.tasks", "limits.tasks 键必须为 att_|st_<16hex>：%r" % (tid,))
                if not isinstance(tl, dict) or (set(tl) - set(KINDS)):
                    add("limits", "limits_task_invalid", "$.limits.tasks." + str(tid), "任务限额只能是 {tokens?, amount_micro?} 对象")
                else:
                    for k, v in tl.items():
                        maxv = MAX_TOKENS if k == "tokens" else MAX_AMOUNT_MICRO
                        if not _is_int(v) or v < 0 or v > maxv:
                            add("limits", "limits_value_invalid", "$.limits.tasks.%s.%s" % (tid, k), "限额必须为 0..%d 整数" % maxv)

    usage = doc.get("usage")
    usage_list = usage if isinstance(usage, list) else []
    if not isinstance(usage, list):
        add("usage", "usage_invalid", "$.usage", "usage 必须是数组")
    if len(usage_list) > MAX_USAGE:
        add("usage", "usage_too_long", "$.usage", "usage 超过 %d 条上限" % MAX_USAGE)
    seen_ids: set[str] = set()
    for i, u in enumerate(usage_list):
        p = "$.usage[%d]" % i
        if not isinstance(u, dict):
            add("usage", "usage_entry_invalid", p, "usage entry 必须是对象")
            continue
        uid = u.get("id")
        if not isinstance(uid, str) or not USAGE_ID_RE.fullmatch(uid):
            add("usage", "usage_id_invalid", p + ".id", "usage.id 必须为 cus_<...>")
        elif uid in seen_ids:
            add("usage", "usage_id_duplicate", p + ".id", "usage.id 重复：" + uid)
        if isinstance(uid, str):
            seen_ids.add(uid)
        try:
            want = digest({k: v for k, v in u.items() if k != "entry_digest"})
        except (CanonicalError, TypeError, ValueError):
            want = None
        if want is None or u.get("entry_digest") != want:
            add("usage", "usage_entry_digest_mismatch", p + ".entry_digest", "usage.entry_digest 复算不符（usage 内容被改）")
        ti, to, tt, am = u.get("tokens_in"), u.get("tokens_out"), u.get("tokens"), u.get("amount_micro")
        if _is_int(ti) and _is_int(to):
            if not _is_int(tt) or tt != ti + to:
                add("usage", "usage_tokens_mismatch", p + ".tokens", "usage.tokens 必须等于 tokens_in+tokens_out")
        if not all(_is_int(x) and x >= 0 for x in (ti, to, tt, am)):
            add("usage", "usage_amount_invalid", p, "tokens_in/tokens_out/tokens/amount_micro 必须是非负整数")
        if u.get("status") == "failed" and not (isinstance(u.get("error"), str) and u["error"].strip()):
            add("usage", "usage_error_missing", p + ".error", "status=failed 的 usage 必须带非空 error（失败成本照记）")
        if u.get("status") == "succeeded" and "error" in u:
            add("usage", "usage_error_unexpected", p + ".error", "status=succeeded 的 usage 不得带 error")
    expected_totals: dict | None
    try:
        expected_totals = _compute_totals([u for u in usage_list if isinstance(u, dict) and all(
            _is_int(u.get(k)) and u.get(k) >= 0 for k in ("tokens_in", "tokens_out", "tokens", "amount_micro")
        ) and isinstance(u.get("task_id"), str) and u.get("status") in STATUSES])
    except Exception:
        expected_totals = None
    if expected_totals is None or doc.get("totals") != expected_totals:
        add("totals", "totals_mismatch", "$.totals", "totals 与 usage 复算不符（totals 被改或 usage 不完整）")

    # state / stop recompute
    if limits_ok and expected_totals is not None:
        cur_stop = doc.get("stop")
        stop_at = cur_stop.get("at") if isinstance(cur_stop, dict) and isinstance(cur_stop.get("at"), str) else "1970-01-01T00:00:00Z"
        derived = _safe_derive(limits, expected_totals, stop_at)
        if derived is None:
            add("state", "state_uncomputable", "$.state", "由 limits+totals 无法复算 state")
        else:
            exp_state, exp_stop = derived
            if doc.get("state") != exp_state:
                add("state", "state_mismatch", "$.state", "state 与 limits+totals 复算不符（应为 %s）" % exp_state)
            if cur_stop != exp_stop:
                add("stop", "stop_mismatch", "$.stop", "stop 与 limits+totals 复算不符（被改）")
            if exp_state != "active":
                last_usage_at = None
                if usage_list and isinstance(usage_list[-1], dict) and isinstance(usage_list[-1].get("at"), str):
                    last_usage_at = usage_list[-1]["at"]
                hist0 = doc.get("history") if isinstance(doc.get("history"), list) else []
                raise_ats = {h.get("at") for h in hist0 if isinstance(h, dict) and h.get("action") == "raise"}
                if isinstance(cur_stop, dict) and cur_stop.get("at") not in ({last_usage_at} | raise_ats):
                    add("stop", "stop_at_mismatch", "$.stop.at", "stop.at 必须等于触发停止的末条 usage.at 或某条 raise.at")

    # history chain
    hist = doc.get("history")
    prev_after: dict | None = None
    prev_state: str | None = None
    last_after: dict | None = None
    if not isinstance(hist, list) or not hist:
        add("history", "history_invalid", "$.history", "history 必须是非空数组（含 create 初条）")
    else:
        if len(hist) > MAX_HISTORY:
            add("history", "history_too_long", "$.history", "history 超过 %d 条上限" % MAX_HISTORY)
        for i, h in enumerate(hist):
            hp = "$.history[%d]" % i
            if not isinstance(h, dict):
                add("history", "history_entry_invalid", hp, "history entry 必须是对象")
                prev_after = None
                prev_state = None
                continue
            if h.get("seq") != i + 1:
                add("history", "history_seq_mismatch", hp + ".seq", "history.seq 必须从 1 连续")
            action = h.get("action")
            if i == 0 and action != "create":
                add("history", "history_action_mismatch", hp + ".action", "history 首条 action 必须为 create")
            if i > 0 and action != "raise":
                add("history", "history_action_mismatch", hp + ".action", "history 其余条 action 必须为 raise")
            try:
                want_h = digest({k: v for k, v in h.items() if k != "entry_digest"})
            except (CanonicalError, TypeError, ValueError):
                want_h = None
            if want_h is None or h.get("entry_digest") != want_h:
                add("history", "history_entry_digest_mismatch", hp + ".entry_digest", "history.entry_digest 复算不符（被改）")
            lb, la, tat = h.get("limits_before"), h.get("limits_after"), h.get("totals_at")
            if not isinstance(lb, dict) or not isinstance(la, dict) or not isinstance(tat, dict):
                add("history", "history_limits_invalid", hp, "history.limits_before/limits_after/totals_at 必须为对象")
                prev_after = None
                prev_state = None
                continue
            if i == 0:
                if lb != {"order": {}, "tasks": {}}:
                    add("history", "history_first_limits_mismatch", hp + ".limits_before", "create 的 limits_before 必须为空限额")
            elif prev_after is None or lb != prev_after:
                add("history", "history_limits_chain_mismatch", hp + ".limits_before", "history.limits_before 必须等于上一条 limits_after")
            changes = h.get("changes")
            if not isinstance(changes, list) or changes != _limits_diff(lb, la):
                add("history", "history_changes_mismatch", hp + ".changes", "history.changes 必须等于 limits_before→limits_after 的逐项差异")
            by = h.get("by")
            reason = h.get("reason")
            if action == "create":
                if not (isinstance(by, dict) and by.get("kind") in ("human", "system")):
                    add("history", "history_by_invalid", hp + ".by", "create 的 by 必须为 human|system actor")
                if not (isinstance(reason, str) and reason.strip() and len(reason) <= MAX_REASON):
                    add("history", "history_reason_invalid", hp + ".reason", "create 的 reason 必须非空字符串")
                if not isinstance(tat, dict) or tat.get("order") != _zero_account() or tat.get("by_task") != {}:
                    add("history", "history_totals_at_mismatch", hp + ".totals_at", "create 的 totals_at 必须为零账")
            elif action == "raise":
                if not (isinstance(by, dict) and by.get("kind") == "human"):
                    add("history", "history_by_not_human", hp + ".by", "raise 的 by 必须是具名人类 actor（kind=human）")
                if not (isinstance(reason, str) and reason.strip() and len(reason) <= MAX_REASON):
                    add("history", "history_reason_invalid", hp + ".reason", "raise 的 reason 必须非空字符串（<=1000）")
                if isinstance(changes, list) and changes:
                    for c in changes:
                        if not (isinstance(c, dict) and _is_int(c.get("from")) and _is_int(c.get("to")) and c["to"] > c["from"]):
                            add("history", "history_not_increase", hp + ".changes", "raise 的每条 change 必须 from<to（只提高既有额度）")
                            break
                elif isinstance(changes, list):
                    add("history", "history_changes_empty", hp + ".changes", "raise 的 changes 不得为空")
            if isinstance(tat, dict):
                db = _safe_derive(lb, tat, None)
                da = _safe_derive(la, tat, None)
                if db is None or da is None:
                    add("history", "history_state_uncomputable", hp, "history 的 limits/totals_at 不足以复算状态")
                else:
                    if h.get("state_before") != db[0]:
                        add("history", "history_state_before_mismatch", hp + ".state_before", "state_before 与 limits_before+totals_at 复算不符（应为 %s）" % db[0])
                    if h.get("state_after") != da[0]:
                        add("history", "history_state_after_mismatch", hp + ".state_after", "state_after 与 limits_after+totals_at 复算不符（应为 %s）" % da[0])
            prev_after = la
            prev_state = h.get("state_after")
            last_after = la
        if limits_ok and prev_after is not None and last_after != doc.get("limits"):
            add("history", "history_limits_mismatch", "$.limits", "history 末条 limits_after 必须等于当前 limits")
        if not isinstance(hist[-1], dict) or not isinstance(hist[-1].get("limits_after"), dict):
            add("history", "history_last_invalid", "$.history", "history 末条必须为合法 entry（含 limits_after）")
    return issues, checks


def _report_state(issues: list[dict]) -> str:
    hard = sum(1 for i in issues if i["code"] not in STALE_CODES)
    stale = sum(1 for i in issues if i["code"] in STALE_CODES)
    return "invalid" if hard else ("stale" if stale else "valid")


def _verify_report(root: Path, doc: Any, rel: str, expect_digest: Any = None) -> dict:
    exp = None
    if expect_digest is not None:
        if not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest):
            _err("NF-CST-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
        exp = expect_digest
    issues, checks = _verify_doc(doc)
    target_digest = doc.get("ledger_digest") if isinstance(doc, dict) and isinstance(doc.get("ledger_digest"), str) else ""
    if exp is not None and exp != target_digest:
        issues = list(issues) + [{
            "code": "expected_digest_mismatch", "path": "$.ledger_digest",
            "reason": "--expect-digest 与当前存储 ledger_digest 不一致（调用方旧版本，stale）",
        }]
        checks["expected_digest"] = False
    state = _report_state(issues)
    hard = sum(1 for i in issues if i["code"] not in STALE_CODES)
    rep: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "ledger_path": rel,
        "id": doc.get("id") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else None,
        "order_id": doc.get("order_id") if isinstance(doc, dict) and isinstance(doc.get("order_id"), str) else None,
        "currency": doc.get("currency") if isinstance(doc, dict) and isinstance(doc.get("currency"), str) else None,
        "ledger_digest": target_digest, "state": state, "valid": state == "valid", "stale": state == "stale",
        "ledger_state": doc.get("state") if isinstance(doc, dict) and doc.get("state") in STATES else None,
        "totals": copy.deepcopy(doc["totals"]) if isinstance(doc, dict) and isinstance(doc.get("totals"), dict) else {},
        "stop": copy.deepcopy(doc["stop"]) if isinstance(doc, dict) and isinstance(doc.get("stop"), (dict, type(None))) else None,
        "counts": {"errors": hard, "stale": len(issues) - hard, "issues": len(issues)},
        "checks": checks, "issues": issues,
    }
    rep["verify_digest"] = digest(rep)
    return rep


def verify(root: Path, ref: Any, *, expect_digest: Any = None) -> dict:
    root = Path(root)
    _p, doc, rel = _load_doc(root, ref)
    return _verify_report(root, doc, rel, expect_digest)


def _load_valid(root: Path, ref: Any, expect_digest: Any = None) -> tuple[Path, dict, str]:
    p, doc, rel = _load_doc(root, ref)
    rep = _verify_report(root, doc, rel, expect_digest)
    if rep["state"] == "invalid":
        f = rep["issues"][0] if rep["issues"] else {"path": "$", "reason": "完整性失败"}
        _err("NF-CST-003", "cost ledger 完整性校验失败（invalid）：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    if rep["state"] == "stale":
        f = rep["issues"][0] if rep["issues"] else {"path": "$", "reason": "stale"}
        _err("NF-CST-004", "cost ledger 已 stale：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    return p, doc, rel


def _check_task_known(doc: dict, task_id: str) -> None:
    tasks = doc["limits"].get("tasks", {})
    if tasks and task_id not in tasks:
        _err("NF-CST-001", "未知 task_id：%s（本账本声明了任务级预算，只接受 limits.tasks 中已声明的任务：%s；零写）" % (task_id, sorted(tasks)), path="$.task_id")


# --------------------------------------------------------------------------- create

def _actor_for_create(by: Any) -> dict:
    if by is None:
        return copy.deepcopy(SYSTEM_ACTOR)
    return _normalize_human(by, "by")


def _build_limits(order_tokens: Any, order_amount_micro: Any, task_limits: Any, declared_tasks: Any) -> dict:
    order: dict[str, int] = {}
    ot = _limit_value(order_tokens, "order tokens 限额", maximum=MAX_TOKENS, path="$.limits.order.tokens")
    if ot is not None:
        order["tokens"] = ot
    oa = _limit_value(order_amount_micro, "order amount_micro 限额", maximum=MAX_AMOUNT_MICRO, path="$.limits.order.amount_micro")
    if oa is not None:
        order["amount_micro"] = oa
    declared: set[str] = set()
    if declared_tasks is not None:
        if not isinstance(declared_tasks, (list, tuple, set)):
            _err("NF-CST-001", "declared_tasks 必须是任务 id 列表", path="$.limits.tasks")
        for i, t in enumerate(sorted(set(declared_tasks))):
            declared.add(_task_id(t, "task", "$.limits.tasks[%d]" % i))
    tl: dict[str, dict] = {}
    if task_limits is not None:
        if not isinstance(task_limits, dict):
            _err("NF-CST-001", "task_limits 必须是 {task_id: {tokens?, amount_micro?}} 对象", path="$.limits.tasks")
        for raw_tid, raw in task_limits.items():
            tid = _task_id(raw_tid, "task", "$.limits.tasks")
            if not isinstance(raw, dict):
                _err("NF-CST-001", "task %s 的限额必须是对象 {tokens?, amount_micro?}" % tid, path="$.limits.tasks." + tid)
            extra = set(raw) - set(KINDS)
            if extra:
                _err("NF-CST-001", "task %s 的限额含未知字段：%s（只允许 tokens/amount_micro）" % (tid, sorted(extra)), path="$.limits.tasks." + tid)
            entry: dict[str, int] = {}
            for k in KINDS:
                if k in raw and raw[k] is not None:
                    v = _limit_value(raw[k], "task %s %s 限额" % (tid, k), maximum=(MAX_TOKENS if k == "tokens" else MAX_AMOUNT_MICRO), path="$.limits.tasks.%s.%s" % (tid, k))
                    if v is not None:
                        entry[k] = v
            tl[tid] = entry
            declared.add(tid)
    for tid in declared:
        tl.setdefault(tid, {})
    tasks = {tid: tl[tid] for tid in sorted(tl)}
    if len(tasks) > MAX_TASKS:
        _err("NF-CST-001", "任务数超过上限 %d" % MAX_TASKS, path="$.limits.tasks")
    limits = {"order": order, "tasks": tasks}
    if not order and not any(tasks[t] for t in tasks):
        _err("NF-CST-001", "至少需要一个非空限额：--order-token-limit / --order-cost-limit / --task-token-limit / --task-cost-limit（非负整数）", path="$.limits")
    return limits


def _create_result(written: bool, already: bool, rel: str, doc: dict) -> dict:
    out: dict[str, Any] = {
        "schema": CREATE_SCHEMA, "action": "create", "written": written, "already": already, "changed": written,
        "id": doc["id"], "path": rel, "order_id": doc["order_id"], "currency": doc["currency"],
        "ledger_digest": doc["ledger_digest"], "state": doc["state"], "stop": copy.deepcopy(doc["stop"]),
        "limits": copy.deepcopy(doc["limits"]), "totals": copy.deepcopy(doc["totals"]),
        "history_count": len(doc["history"]), "doc": copy.deepcopy(doc),
    }
    out["human"] = render_create(out)
    out["create_digest"] = digest(out)
    return out


def create(
    root: Path, *, order_id: Any, currency: Any, order_tokens: Any = None, order_amount_micro: Any = None,
    task_limits: Any = None, declared_tasks: Any = None, by: Any = None, at: Any = None,
) -> dict:
    """创建（或幂等返回）订单成本账本；非法输入/负值/非法任务 id/无任何限额均零写拒绝。"""
    root = Path(root)
    order_id = _order_id(order_id)
    currency = _currency(currency)
    at = _at(at)
    limits = _build_limits(order_tokens, order_amount_micro, task_limits, declared_tasks)
    actor = _actor_for_create(by)
    lid = ledger_id_for(order_id, currency)
    target = root / LEDGERS_DIR / (lid + ".json")
    rel = LEDGERS_DIR + "/" + lid + ".json"
    if target.is_symlink():
        _err("NF-CST-002", "目标账本路径是 symlink，拒绝写入：" + rel, path=rel)
    if target.is_file():
        _p, existing, _rel = _load_doc(root, lid)
        rep = _verify_report(root, existing, rel)
        if rep["state"] == "invalid":
            f = rep["issues"][0] if rep["issues"] else {"path": "$", "reason": "完整性失败"}
            _err("NF-CST-003", "已存在的账本完整性校验失败（invalid）：%s @ %s %s；零写" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
        if existing.get("order_id") == order_id and existing.get("currency") == currency and existing.get("limits") == limits:
            return _create_result(False, True, rel, existing)
        _err("NF-CST-007", "同一 order/currency 已存在成本账本且限额不同：%s（不覆盖不合并；请用 raise 提高既有额度或另建币种账本；零写）" % rel, path=rel)
    zero = _zero_account()
    totals = {"order": zero, "by_task": {}}
    state, stop = _derive_state(limits, totals, at)
    entry: dict[str, Any] = {
        "seq": 1, "action": "create", "at": at, "by": actor, "reason": "initial limits",
        "changes": _limits_diff(_empty_limits(), limits), "limits_before": _empty_limits(),
        "limits_after": copy.deepcopy(limits), "totals_at": copy.deepcopy(totals),
        "state_before": "active", "state_after": state,
    }
    entry["entry_digest"] = digest(entry)
    doc: dict[str, Any] = {
        "schema": DOC_SCHEMA, "id": lid, "order_id": order_id, "currency": currency,
        "limits": limits, "usage": [], "totals": totals, "state": state, "stop": stop, "history": [entry],
    }
    _seal(doc)
    _schema_check("doc", doc, "create 生成的 cost-ledger")
    _write_doc(target, doc)
    rep = _verify_report(root, doc, rel)
    if rep["state"] != "valid":
        f = rep["issues"][0] if rep["issues"] else {"path": "$", "reason": "完整性失败"}
        _err("NF-CST-003", "create 写入后自检未通过：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    return _create_result(True, False, rel, doc)


# --------------------------------------------------------------------------- authorize

def _limit_detail(scope: str, task_id: str | None, kind: str, limit: int, used: int, estimated: int,
                  projected: int, over_by: int, reason: str) -> dict:
    return {
        "which": _which(scope, task_id, kind), "scope": scope, "task_id": task_id, "kind": kind,
        "limit": limit, "used": used, "remaining": max(0, limit - used), "estimated": estimated,
        "projected": projected, "over_by": over_by, "reason": reason,
    }


def _authorize_doc(doc: dict, *, task_id: str, est_tokens: int, est_amount: int, at: str) -> dict:
    limits = doc["limits"]
    totals = doc["totals"]
    zero = _zero_account()
    task_used = totals["by_task"].get(task_id, zero)
    est = {"tokens": est_tokens, "amount_micro": est_amount}
    proj_order = {k: totals["order"][k] + est[k] for k in KINDS}
    proj_task = {k: task_used[k] + est[k] for k in KINDS}
    rem_all = _remaining_view(limits, totals)
    rem_task = rem_all["by_task"].get(task_id, {"tokens": None, "amount_micro": None})
    breaches: list[dict] = []
    if doc["state"] != "active":
        allowed = False
        reason = "already_stopped"
        stop = copy.deepcopy(doc["stop"])
        for b in (stop.get("breaches") if isinstance(stop, dict) else []) or []:
            applies = b.get("scope") == "order" or b.get("task_id") == task_id
            e = est.get(b.get("kind"), 0) if applies else 0
            breaches.append(_limit_detail(
                b["scope"], b["task_id"], b["kind"], b["limit"], b["used"], e, b["used"] + e,
                b["over_by"], "already_stopped"))
        limit_detail = breaches[0] if breaches else None
    else:
        order_limits = limits.get("order", {})
        own = limits.get("tasks", {}).get(task_id, {})
        for k in KINDS:
            if k in order_limits and proj_order[k] > order_limits[k]:
                breaches.append(_limit_detail(
                    "order", None, k, order_limits[k], totals["order"][k], est[k], proj_order[k],
                    proj_order[k] - order_limits[k], "projected_exceeds_limit"))
        for k in KINDS:
            if k in own and proj_task[k] > own[k]:
                breaches.append(_limit_detail(
                    "task", task_id, k, own[k], task_used[k], est[k], proj_task[k],
                    proj_task[k] - own[k], "projected_exceeds_limit"))
        allowed = not breaches
        reason = "within_limits" if allowed else "projected_exceeds_limit"
        limit_detail = breaches[0] if breaches else None
        stop = copy.deepcopy(doc["stop"])
    out: dict[str, Any] = {
        "schema": AUTHORIZE_SCHEMA, "allowed": allowed, "decision": "allowed" if allowed else "denied",
        "reason": reason, "id": doc["id"], "order_id": doc["order_id"], "currency": doc["currency"],
        "ledger_digest": doc["ledger_digest"], "state": doc["state"], "task_id": task_id, "estimated": est,
        "used": {"order": copy.deepcopy(totals["order"]), "task": copy.deepcopy(task_used)},
        "remaining": {"order": rem_all["order"], "task": rem_task},
        "projected": {"order": proj_order, "task": proj_task},
        "limit": limit_detail, "breaches": breaches, "stop": stop, "checked_at": at,
    }
    out["human"] = render_authorize(out)
    out["authorize_digest"] = digest(out)
    return out


def _est_arg(value: Any, what: str, maximum: int) -> int:
    v = _limit_value(value, what, maximum=maximum, path="$." + what)
    return 0 if v is None else v


def authorize(
    root: Path, ref: Any, *, task_id: Any, estimated_tokens: Any = 0, estimated_cost_micro: Any = 0,
    at: Any = None, expect_digest: Any = None,
) -> dict:
    """只读预检：预计用量未超剩余额度 → allowed；超过或已停止 → denied（不写账本）。"""
    root = Path(root)
    task_id = _task_id(task_id)
    et = _est_arg(estimated_tokens, "estimated_tokens", MAX_TOKENS)
    ea = _est_arg(estimated_cost_micro, "estimated_cost_micro", MAX_AMOUNT_MICRO)
    at = _at(at)
    _p, doc, _rel = _load_valid(root, ref, expect_digest)
    _check_task_known(doc, task_id)
    return _authorize_doc(doc, task_id=task_id, est_tokens=et, est_amount=ea, at=at)


# --------------------------------------------------------------------------- record

def _record_result(doc: dict, rel: str, entry: dict, *, existing: bool, before: dict | None = None) -> dict:
    prev = before if before is not None else doc
    out: dict[str, Any] = {
        "schema": RECORD_SCHEMA, "action": "record",
        "written": not existing, "already": existing, "changed": not existing,
        "id": doc["id"], "path": rel,
        "ledger_digest_before": prev["ledger_digest"], "ledger_digest": doc["ledger_digest"],
        "usage_id": entry["id"], "usage": copy.deepcopy(entry),
        "state_before": prev["state"], "state": doc["state"],
        "stop_triggered": (not existing) and prev["state"] == "active" and doc["state"] != "active",
        "stop": copy.deepcopy(doc["stop"]), "limits": copy.deepcopy(doc["limits"]),
        "totals": copy.deepcopy(doc["totals"]),
        "remaining": _remaining_view(doc["limits"], doc["totals"]),
        "overage": _overage_view(doc["limits"], doc["totals"]),
        "usage_count": len(doc["usage"]), "doc": copy.deepcopy(doc),
    }
    out["human"] = render_record(out)
    out["record_digest"] = digest(out)
    return out


def record_usage(
    root: Path, ref: Any, *, task_id: Any, purpose: Any, tokens_in: Any = 0, tokens_out: Any = 0,
    amount_micro: Any = 0, status: Any = "succeeded", provider: Any = None, ref_text: Any = None,
    error: Any = None, at: Any = None, usage_id: Any = None, expect_digest: Any = None,
) -> dict:
    """记录一次实际消耗（含 failed 的 tokens/成本）；达线/超限 → halted；已 halted → NF-CST-006 零写。"""
    root = Path(root)
    task_id = _task_id(task_id)
    purpose = _text(purpose, "purpose", max_len=MAX_PURPOSE, path="$.purpose")
    ti = _limit_value(tokens_in, "tokens_in", maximum=MAX_TOKENS, path="$.tokens_in")
    to = _limit_value(tokens_out, "tokens_out", maximum=MAX_TOKENS, path="$.tokens_out")
    am = _limit_value(amount_micro, "amount_micro", maximum=MAX_AMOUNT_MICRO, path="$.amount_micro")
    ti = 0 if ti is None else ti
    to = 0 if to is None else to
    am = 0 if am is None else am
    if ti + to == 0 and am == 0:
        _err("NF-CST-001", "usage 至少要有一个非零消耗（tokens_in/tokens_out/amount_micro）；零消耗不入账", path="$.usage")
    if status not in STATUSES:
        _err("NF-CST-001", "status 必须为 succeeded|failed（实际 %r）" % (status,), path="$.status")
    provider_s = None
    if provider is not None:
        provider_s = _text(provider, "provider", max_len=MAX_PROVIDER, path="$.provider")
    ref_s = None
    if ref_text is not None:
        ref_s = _text(ref_text, "ref", max_len=MAX_REF, path="$.ref")
    error_s = None
    if status == "failed":
        if not isinstance(error, str) or not error.strip() or len(error.strip()) > MAX_ERROR:
            _err("NF-CST-001", "status=failed 必须带非空 error（<=%d）；失败调用的 tokens/成本照记" % MAX_ERROR, path="$.error")
        error_s = error.strip()
    elif error is not None:
        _err("NF-CST-001", "status=succeeded 不得带 error", path="$.error")
    at = _at(at)
    if usage_id is not None and (not isinstance(usage_id, str) or not USAGE_ID_RE.fullmatch(usage_id)):
        _err("NF-CST-001", "--usage-id 必须形如 cus_[a-z0-9][a-z0-9_-]{0,31}", path="$.usage_id")
    p, doc, rel = _load_valid(root, ref, expect_digest)
    _check_task_known(doc, task_id)
    entry: dict[str, Any] = {"id": usage_id or "", "task_id": task_id, "purpose": purpose}
    if ref_s is not None:
        entry["ref"] = ref_s
    if provider_s is not None:
        entry["provider"] = provider_s
    entry["status"] = status
    if error_s is not None:
        entry["error"] = error_s
    entry.update({"tokens_in": ti, "tokens_out": to, "tokens": ti + to, "amount_micro": am, "at": at})
    if doc["state"] != "active":
        denial = _authorize_doc(doc, task_id=task_id, est_tokens=ti + to, est_amount=am, at=at)
        _err("NF-CST-006", "cost ledger 已停止（state=%s）：%s；record 拒绝且零写（raise 提高限额后方可继续）" % (
            doc["state"], (doc.get("stop") or {}).get("message", "")), path="$.usage", result=denial)
    if usage_id is not None:
        existing_entry = next((u for u in doc["usage"] if isinstance(u, dict) and u.get("id") == usage_id), None)
        if existing_entry is not None:
            body = {k: v for k, v in existing_entry.items() if k != "entry_digest"}
            if body == entry:
                return _record_result(doc, rel, existing_entry, existing=True)
            _err("NF-CST-007", "usage id 已存在且内容不同：%s（不合并覆盖；零写）" % usage_id, path="$.usage_id")
    if len(doc["usage"]) >= MAX_USAGE:
        _err("NF-CST-001", "usage 条数已达上限 %d" % MAX_USAGE, path="$.usage")
    if usage_id is None:
        base = {"schema": "nf-cost-usage-id/1", "ledger_id": doc["id"], "index": len(doc["usage"]) + 1,
                "task_id": task_id, "purpose": purpose, "at": at, "tokens_in": ti, "tokens_out": to,
                "amount_micro": am, "status": status, "provider": provider_s, "ref": ref_s}
        new_id = "cus_" + digest(base)[:16]
        serial = 0
        while any(isinstance(u, dict) and u.get("id") == new_id for u in doc["usage"]):
            serial += 1
            base["collision"] = serial
            new_id = "cus_" + digest(base)[:16]
        entry["id"] = new_id
    entry["entry_digest"] = digest(entry)
    newdoc = copy.deepcopy(doc)
    newdoc["usage"].append(entry)
    newdoc["totals"] = _compute_totals(newdoc["usage"])
    state, stop = _derive_state(newdoc["limits"], newdoc["totals"], at)
    newdoc["state"] = state
    newdoc["stop"] = stop
    _seal(newdoc)
    _schema_check("doc", newdoc, "record 生成的 cost-ledger")
    _write_doc(p, newdoc)
    rep = _verify_report(root, newdoc, rel)
    if rep["state"] != "valid":
        f = rep["issues"][0] if rep["issues"] else {"path": "$", "reason": "完整性失败"}
        _err("NF-CST-003", "record 写入后自检未通过：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    return _record_result(newdoc, rel, entry, existing=False, before=doc)


# --------------------------------------------------------------------------- raise

def _raise_result(doc: dict, rel: str, before_doc: dict, entry: dict) -> dict:
    out: dict[str, Any] = {
        "schema": RAISE_SCHEMA, "action": "raise", "written": True, "already": False, "changed": True,
        "id": doc["id"], "path": rel,
        "ledger_digest_before": before_doc["ledger_digest"], "ledger_digest": doc["ledger_digest"],
        "state_before": before_doc["state"], "state": doc["state"],
        "resumed": before_doc["state"] != "active" and doc["state"] == "active",
        "still_stopped": doc["state"] != "active",
        "stop": copy.deepcopy(doc["stop"]), "changes": copy.deepcopy(entry["changes"]),
        "history_entry": copy.deepcopy(entry), "history_count": len(doc["history"]),
        "limits": copy.deepcopy(doc["limits"]), "totals": copy.deepcopy(doc["totals"]),
        "remaining": _remaining_view(doc["limits"], doc["totals"]),
        "overage": _overage_view(doc["limits"], doc["totals"]),
        "doc": copy.deepcopy(doc),
    }
    out["human"] = render_raise(out)
    out["raise_digest"] = digest(out)
    return out


def raise_limits(
    root: Path, ref: Any, *, order_tokens: Any = None, order_amount_micro: Any = None,
    task_tokens: Any = None, task_amounts: Any = None, confirm: Any = False, by: Any = None,
    reason: Any = None, at: Any = None, expect_digest: Any = None,
) -> dict:
    """具名人类显式提高既有 order/task 限额；history 保留旧值；提高后 used<新限额恢复 active，否则仍 halted。"""
    root = Path(root)
    if confirm is not True:
        _err("NF-CST-005", "raise 需要显式 --confirm（确认由具名人类提高成本限额）；零写")
    actor = _normalize_human(by, "by")
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > MAX_REASON:
        _err("NF-CST-005", "raise 需要非空 --reason（<=%d，说明为何提高限额）；零写" % MAX_REASON, path="$.reason")
    reason_s = reason.strip()
    at = _at(at)
    ot = _limit_value(order_tokens, "--order-token-limit", maximum=MAX_TOKENS, path="$.order_tokens") if order_tokens is not None else None
    oa = _limit_value(order_amount_micro, "--order-cost-limit", maximum=MAX_AMOUNT_MICRO, path="$.order_amount_micro") if order_amount_micro is not None else None
    tt_map: dict[str, int] = {}
    if task_tokens is not None:
        if not isinstance(task_tokens, dict):
            _err("NF-CST-001", "task_tokens 必须是 {task_id: int} 对象", path="$.task_tokens")
        for tid, v in task_tokens.items():
            tid_s = _task_id(tid, "task", "$.task_tokens")
            val = _limit_value(v, "task %s tokens 限额" % tid_s, maximum=MAX_TOKENS, path="$.task_tokens." + tid_s)
            if val is None:
                _err("NF-CST-001", "task %s tokens 新限额不得为空" % tid_s, path="$.task_tokens." + tid_s)
            tt_map[tid_s] = val
    ta_map: dict[str, int] = {}
    if task_amounts is not None:
        if not isinstance(task_amounts, dict):
            _err("NF-CST-001", "task_amounts 必须是 {task_id: int} 对象", path="$.task_amounts")
        for tid, v in task_amounts.items():
            tid_s = _task_id(tid, "task", "$.task_amounts")
            val = _limit_value(v, "task %s amount_micro 限额" % tid_s, maximum=MAX_AMOUNT_MICRO, path="$.task_amounts." + tid_s)
            if val is None:
                _err("NF-CST-001", "task %s amount_micro 新限额不得为空" % tid_s, path="$.task_amounts." + tid_s)
            ta_map[tid_s] = val
    if ot is None and oa is None and not tt_map and not ta_map:
        _err("NF-CST-001", "raise 至少指定一个要提高的既有限额：--order-token-limit / --order-cost-limit / --task-token-limit TASK=N / --task-cost-limit TASK=N", path="$.changes")
    p, doc, rel = _load_valid(root, ref, expect_digest)
    if len(doc["history"]) >= MAX_HISTORY:
        _err("NF-CST-005", "history 已达上限 %d 条，拒绝继续 raise；零写" % MAX_HISTORY)
    limits = doc["limits"]
    new_limits = copy.deepcopy(limits)
    targets: list[tuple[str, str | None, str, int]] = []
    if ot is not None:
        targets.append(("order", None, "tokens", ot))
    if oa is not None:
        targets.append(("order", None, "amount_micro", oa))
    for tid in sorted(set(tt_map) | set(ta_map)):
        if tid in tt_map:
            targets.append(("task", tid, "tokens", tt_map[tid]))
        if tid in ta_map:
            targets.append(("task", tid, "amount_micro", ta_map[tid]))
    for scope, tid, kind, value in targets:
        if scope == "order":
            container = new_limits.get("order")
            if not isinstance(container, dict) or kind not in container:
                _err("NF-CST-001", "order 未配置 %s 限额，raise 只能提高既有额度（不新增/不降低/不删除）；零写" % kind, path="$.limits.order." + kind)
            old = container[kind]
            if value <= old:
                _err("NF-CST-005", "raise 只提高既有限额：%s 由 %d 到 %d 非提高（降低/不变/低于已用均拒绝）；零写" % (_which("order", None, kind), old, value), path="$.limits.order." + kind)
            container[kind] = value
        else:
            tasks = new_limits.get("tasks")
            if not isinstance(tasks, dict) or tid not in tasks:
                _err("NF-CST-001", "未知 task_id：%s（raise 的 task 限额必须已在本账本 limits.tasks 中声明）；零写" % tid, path="$.limits.tasks")
            container = tasks[tid]
            if kind not in container:
                _err("NF-CST-001", "task %s 未配置 %s 限额，raise 只能提高既有额度（不新增/不降低/不删除）；零写" % (tid, kind), path="$.limits.tasks.%s.%s" % (tid, kind))
            old = container[kind]
            if value <= old:
                _err("NF-CST-005", "raise 只提高既有限额：%s 由 %d 到 %d 非提高（降低/不变/低于已用均拒绝）；零写" % (_which("task", tid, kind), old, value), path="$.limits.tasks.%s.%s" % (tid, kind))
            container[kind] = value
    changes = _limits_diff(limits, new_limits)
    totals = doc["totals"]
    state_after, stop_after = _derive_state(new_limits, totals, at)
    entry: dict[str, Any] = {
        "seq": len(doc["history"]) + 1, "action": "raise", "at": at, "by": actor, "reason": reason_s,
        "changes": changes, "limits_before": copy.deepcopy(limits), "limits_after": copy.deepcopy(new_limits),
        "totals_at": copy.deepcopy(totals), "state_before": doc["state"], "state_after": state_after,
    }
    entry["entry_digest"] = digest(entry)
    newdoc = copy.deepcopy(doc)
    newdoc["limits"] = new_limits
    newdoc["state"] = state_after
    newdoc["stop"] = stop_after
    newdoc["history"].append(entry)
    _seal(newdoc)
    _schema_check("doc", newdoc, "raise 生成的 cost-ledger")
    _write_doc(p, newdoc)
    rep = _verify_report(root, newdoc, rel)
    if rep["state"] != "valid":
        f = rep["issues"][0] if rep["issues"] else {"path": "$", "reason": "完整性失败"}
        _err("NF-CST-003", "raise 写入后自检未通过：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    return _raise_result(newdoc, rel, doc, entry)


# --------------------------------------------------------------------------- status / bill

def _status_doc(doc: dict, rel: str) -> dict:
    out: dict[str, Any] = {
        "schema": STATUS_SCHEMA, "id": doc["id"], "order_id": doc["order_id"], "currency": doc["currency"],
        "path": rel, "ledger_digest": doc["ledger_digest"], "integrity": "valid",
        "state": doc["state"], "active": doc["state"] == "active", "accepts_spend": doc["state"] == "active",
        "stop": copy.deepcopy(doc["stop"]), "limits": copy.deepcopy(doc["limits"]),
        "totals": copy.deepcopy(doc["totals"]), "remaining": _remaining_view(doc["limits"], doc["totals"]),
        "overage": _overage_view(doc["limits"], doc["totals"]), "by_task": _task_views(doc),
        "usage_count": len(doc["usage"]), "failed_usage_count": doc["totals"]["order"]["failed_count"],
        "history_count": len(doc["history"]), "history": copy.deepcopy(doc["history"]),
    }
    out["human"] = render_status(out)
    out["status_digest"] = digest(out)
    return out


def _bill_doc(doc: dict, rel: str) -> dict:
    out: dict[str, Any] = {
        "schema": BILL_SCHEMA, "id": doc["id"], "order_id": doc["order_id"], "currency": doc["currency"],
        "path": rel, "ledger_digest": doc["ledger_digest"], "integrity": "valid",
        "state": doc["state"], "active": doc["state"] == "active", "accepts_spend": doc["state"] == "active",
        "stop": copy.deepcopy(doc["stop"]), "limits": copy.deepcopy(doc["limits"]),
        "usage": copy.deepcopy(doc["usage"]), "by_task": _task_views(doc),
        "totals": copy.deepcopy(doc["totals"]), "remaining": _remaining_view(doc["limits"], doc["totals"]),
        "overage": _overage_view(doc["limits"], doc["totals"]),
        "usage_count": len(doc["usage"]), "failed_usage_count": doc["totals"]["order"]["failed_count"],
        "history_count": len(doc["history"]), "history": copy.deepcopy(doc["history"]),
    }
    out["human"] = render_bill(out)
    out["bill_digest"] = digest(out)
    return out


def status(root: Path, ref: Any, *, expect_digest: Any = None) -> dict:
    """只读回看账本状态/限额/汇总/剩余/超限/停止原因/history；invalid→003、stale→004。"""
    root = Path(root)
    _p, doc, rel = _load_valid(root, ref, expect_digest)
    return _status_doc(doc, rel)


def bill(root: Path, ref: Any, *, expect_digest: Any = None) -> dict:
    """只读回看逐次 usage 明细 + per-task subtotal + totals + remaining/overage + stop；确定性 bill_digest。"""
    root = Path(root)
    _p, doc, rel = _load_valid(root, ref, expect_digest)
    return _bill_doc(doc, rel)


# --------------------------------------------------------------------------- human renderers

def _fmt_limits(limits: dict) -> str:
    parts: list[str] = []
    for k in KINDS:
        if k in limits.get("order", {}):
            parts.append("order.%s=%d" % (k, limits["order"][k]))
    for tid in sorted(limits.get("tasks", {})):
        tl = limits["tasks"][tid]
        if not tl:
            parts.append("task %s=(declared,no task cap)" % tid)
        for k in KINDS:
            if k in tl and tl[k] is not None:
                parts.append("task %s.%s=%d" % (tid, k, tl[k]))
    return ", ".join(parts) if parts else "(none)"


def _fmt_rem(pair: dict) -> str:
    return "tokens=%s amount_micro=%s" % (
        "unlimited" if pair.get("tokens") is None else pair["tokens"],
        "unlimited" if pair.get("amount_micro") is None else pair["amount_micro"])


def _fmt_account(acct: dict) -> str:
    return "tokens=%d (in=%d out=%d) amount_micro=%d usage_count=%d failed_count=%d" % (
        acct.get("tokens", 0), acct.get("tokens_in", 0), acct.get("tokens_out", 0), acct.get("amount_micro", 0),
        acct.get("usage_count", 0), acct.get("failed_count", 0))


def _fmt_stop(stop: Any) -> str:
    if not isinstance(stop, dict):
        return "stop=none (state=active)"
    return "STOP which=%s kind=%s limit=%d used=%d over_by=%d at=%s message=%s" % (
        stop.get("which"), stop.get("kind"), stop.get("limit", 0), stop.get("used", 0), stop.get("over_by", 0),
        stop.get("at"), stop.get("message"))


def _opt(v: Any) -> str:
    return "unlimited" if v is None else str(v)


def render_create(res: dict) -> str:
    doc = res["doc"]
    head = "cost-ledger create already (idempotent, zero write)" if res.get("already") else "cost-ledger created"
    return "%s: %s order=%s currency=%s state=%s\nlimits: %s\ntotals: %s\n%s" % (
        head, res["id"], res["order_id"], res["currency"], res["state"], _fmt_limits(doc["limits"]),
        _fmt_account(doc["totals"]["order"]), _fmt_stop(doc["stop"]))


def render_authorize(res: dict) -> str:
    est = res["estimated"]
    head = "authorize allowed" if res["allowed"] else "authorize denied"
    line = "%s: reason=%s task=%s estimated tokens=%d amount_micro=%d state=%s" % (
        head, res["reason"], res["task_id"], est["tokens"], est["amount_micro"], res["state"])
    lim = res.get("limit")
    if isinstance(lim, dict):
        line += "\n  limit: which=%s kind=%s limit=%d used=%d remaining=%d estimated=%d projected=%d over_by=%d reason=%s" % (
            lim["which"], lim["kind"], lim["limit"], lim["used"], lim["remaining"], lim["estimated"],
            lim["projected"], lim["over_by"], lim["reason"])
    for b in res.get("breaches", [])[1:]:
        line += "\n  breach: which=%s kind=%s limit=%d used=%d remaining=%d projected=%d over_by=%d" % (
            b["which"], b["kind"], b["limit"], b["used"], b["remaining"], b["projected"], b["over_by"])
    line += "\n  remaining before: order %s" % _fmt_rem(res["remaining"]["order"])
    if isinstance(res["remaining"].get("task"), dict):
        line += "; task %s" % _fmt_rem(res["remaining"]["task"])
    if res.get("stop"):
        line += "\n  %s" % _fmt_stop(res["stop"])
    return line


def render_record(res: dict) -> str:
    u = res["usage"]
    head = "usage already recorded (idempotent, zero write)" if res.get("already") else "usage recorded"
    line = "%s: ledger=%s usage=%s task=%s purpose=%s status=%s tokens=%d (in=%d out=%d) amount_micro=%d at=%s" % (
        head, res["id"], u["id"], u["task_id"], u["purpose"], u["status"], u["tokens"],
        u["tokens_in"], u["tokens_out"], u["amount_micro"], u["at"])
    if u.get("provider"):
        line += " provider=%s" % u["provider"]
    if u.get("error"):
        line += " error=%s" % u["error"]
    line += "\n  state: %s -> %s; stop_triggered=%s" % (res["state_before"], res["state"], res["stop_triggered"])
    line += "\n  totals: order %s" % _fmt_account(res["totals"]["order"])
    for tid in sorted(res["totals"].get("by_task", {})):
        line += "\n  subtotal task %s: %s" % (tid, _fmt_account(res["totals"]["by_task"][tid]))
    line += "\n  state=%s" % res["state"]
    if res.get("stop"):
        line += "\n  %s" % _fmt_stop(res["stop"])
    return line


def render_raise(res: dict) -> str:
    line = "raise limits: ledger=%s state %s -> %s; resumed=%s still_stopped=%s" % (
        res["id"], res["state_before"], res["state"], res["resumed"], res["still_stopped"])
    for c in res["changes"]:
        line += "\n  change: %s.%s %s -> %s" % (
            c["scope"] if c["scope"] == "order" else "task." + str(c["task_id"]), c["kind"], c["from"], c["to"])
    h = res["history_entry"]
    line += "\n  history#%d by=%s at=%s reason=%s" % (h["seq"], h["by"].get("id"), h["at"], h["reason"])
    line += "\n  limits: %s" % _fmt_limits(res["limits"])
    line += "\n  totals: %s" % _fmt_account(res["totals"]["order"])
    line += "\n  %s" % _fmt_stop(res["stop"])
    return line


def _render_common_head(res: dict, label: str) -> str:
    line = "%s %s · order=%s · currency=%s · state=%s · accepts_spend=%s · ledger_digest=%s" % (
        label, res["id"], res["order_id"], res["currency"], res["state"], res["accepts_spend"], res["ledger_digest"])
    line += "\nlimits: %s" % _fmt_limits(res["limits"])
    line += "\ntotals: %s" % _fmt_account(res["totals"]["order"])
    line += "\nremaining: order %s" % _fmt_rem(res["remaining"]["order"])
    for tid in sorted(res["remaining"].get("by_task", {})):
        line += "; task %s %s" % (tid, _fmt_rem(res["remaining"]["by_task"][tid]))
    line += "\noverage: order tokens=%d amount_micro=%d" % (
        res["overage"]["order"]["tokens"], res["overage"]["order"]["amount_micro"])
    for tid in sorted(res["overage"].get("by_task", {})):
        ov = res["overage"]["by_task"][tid]
        line += "; task %s tokens=%d amount_micro=%d" % (tid, ov["tokens"], ov["amount_micro"])
    line += "\n%s" % _fmt_stop(res["stop"])
    for tid in sorted(res["by_task"]):
        tv = res["by_task"][tid]
        line += "\nsubtotal task %s: %s limits=%s remaining=%s overage=%s own_state=%s can_spend=%s" % (
            tid, _fmt_account(tv), _fmt_limits({"order": {}, "tasks": {tid: tv["limits"]}}),
            "tokens=%s amount_micro=%s" % (_opt(tv["remaining"]["tokens"]), _opt(tv["remaining"]["amount_micro"])),
            "tokens=%d amount_micro=%d" % (tv["overage"]["tokens"], tv["overage"]["amount_micro"]),
            tv["own_state"], tv["can_spend"])
    hist = res.get("history", [])
    line += "\nhistory (%d):" % len(hist)
    for h in hist:
        if h.get("action") == "raise":
            ch = " ".join("%s.%s:%s->%s" % (c["scope"] if c["scope"] == "order" else "task." + str(c["task_id"]), c["kind"], c["from"], c["to"]) for c in h.get("changes", []))
            line += "\n  #%d raise at=%s by=%s reason=%s %s state %s->%s" % (
                h["seq"], h["at"], h["by"].get("id"), h["reason"], ch, h["state_before"], h["state_after"])
        else:
            line += "\n  #%d create at=%s by=%s reason=%s state=%s" % (
                h["seq"], h["at"], h["by"].get("id"), h["reason"], h["state_after"])
    return line


def render_status(res: dict) -> str:
    return _render_common_head(res, "cost-ledger status")


def render_bill(res: dict) -> str:
    line = _render_common_head(res, "cost-ledger bill")
    line += "\nusage (%d):" % len(res["usage"])
    for i, u in enumerate(res["usage"]):
        line += "\n  %d. %s task=%s purpose=%s status=%s tokens=%d (in=%d out=%d) amount_micro=%d at=%s" % (
            i + 1, u["id"], u["task_id"], u["purpose"], u["status"], u["tokens"], u["tokens_in"],
            u["tokens_out"], u["amount_micro"], u["at"])
        if u.get("provider"):
            line += " provider=%s" % u["provider"]
        if u.get("ref"):
            line += " ref=%s" % u["ref"]
        if u.get("error"):
            line += " error=%s" % u["error"]
    return line


def render_verify(rep: dict) -> str:
    total = (rep.get("totals") or {}).get("order") or {}
    return "verify %s：%s ledger=%s ledger_digest=%s state=%s tokens=%s amount_micro=%s issues=%d" % (
        rep.get("state"), rep.get("id"), rep.get("ledger_state"), rep.get("ledger_digest"),
        rep.get("ledger_state"), total.get("tokens"), total.get("amount_micro"), (rep.get("counts") or {}).get("issues", 0))
