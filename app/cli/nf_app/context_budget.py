"""V7-58 上下文预算分配 · nf-context-budget/1 纯 Python 引擎。

上下文预算分配 = 为任务的 context sections（constraints/evidence/instructions/slots/history/optional）
按 token 预算做确定性分配，并把每段 requested/allocated/used/dropped/status 与裁剪报告落成每任务一份预算表。

- 估算口径 nf_tokens_v1（明文、确定性）：空白不计；连续 ASCII [A-Za-z0-9_]+ 记 1 token；
  每个 CJK 统一表意文字（U+3400-U+4DBF / U+4E00-U+9FFF / U+F900-U+FAFF）记 1 token；
  其他每个非空白字符记 1 token。不是 provider tokenizer，不声称精确 token。
- 预算表 = plan：先为 constraints+evidence（受保护）预留 needed tokens；若 total_budget 连它们都容不下，
  抛 NF-CTB-005 budget_too_small，绝不硬塞、不假装 full、零写。
- 超预算裁剪顺序 = kind 等级 optional(0) < history(1) < slots(2) < instructions(3)，同等级按 priority 升序、id 升序；
  constraints/evidence 永不参与裁剪。被减到 0 → excluded；0 < used < requested → trimmed；全保留 → full。
- 手工调：adjust --budget N 改总预算；--section ID --tokens N 设该段额度上限（token_cap）；
  --section ID --priority N 改优先级；重新分配并追加 history（保留旧 settings）。
- 已落盘的 context 输入副本 <root>/context-inputs/<task_id>.json 由 input_digest 钉住：改/删 → stale；
  计划/预算/section/summary/history/digest 被改（即使重算 plan_digest）→ verify 重算比对判 invalid。
- 纯 Python；不调用 AI/LLM/provider；未接 Rust op / MCP / Studio / TUI。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator

from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import write_bytes_atomic, write_json_atomic
from .paths import schema_dir

PLAN_SCHEMA = "nf-context-budget/1"
INPUT_SCHEMA = "nf-context-input/1"
OPERATION_SCHEMA = "nf-context-budget-operation/1"
SHOW_SCHEMA = "nf-context-budget-show/1"
LIST_SCHEMA = "nf-context-budget-list/1"
VERIFY_SCHEMA = "nf-context-budget-verify/1"
REPORT_SCHEMA = "nf-context-budget-report/1"
BUDGETS_DIR = "context-budgets"
INPUTS_DIR = "context-inputs"
ESTIMATE_NAME = "nf_tokens_v1"
ESTIMATE_METHOD = (
    "nf_tokens_v1: whitespace ignored; contiguous ASCII [A-Za-z0-9_]+ = 1 token; "
    "each CJK ideograph (U+3400-U+4DBF, U+4E00-U+9FFF, U+F900-U+FAFF) = 1 token; "
    "every other non-whitespace character = 1 token; deterministic estimate, not a provider tokenizer"
)
ESTIMATE = {"name": ESTIMATE_NAME, "method": ESTIMATE_METHOD}

KINDS = ("constraints", "evidence", "instructions", "slots", "history", "optional")
PROTECTED = ("constraints", "evidence")
KIND_RANK = {"optional": 0, "history": 1, "slots": 2, "instructions": 3, "evidence": 4, "constraints": 5}
STATUSES = ("full", "trimmed", "excluded")

PLAN_ID_RE = re.compile(r"^ctb_[0-9a-f]{16}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
SID_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
TASK_RE = re.compile(r"^att_[0-9a-f]{16}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]|[^\s]")

DEFAULT_BUDGET = 200
MAX_BUDGET = 1_000_000
MAX_SECTIONS = 50
MAX_TEXT = 20000
MAX_PRIORITY = 1000
MAX_REF = 500
MAX_HISTORY = 1000
PREVIEW_CHARS = 60

RULES = [
    "estimate: nf_tokens_v1 deterministic (ASCII word run=1, CJK ideograph=1, other non-space=1, whitespace ignored); not a provider tokenizer",
    "protected: constraints and evidence are reserved first at min(tokens_requested, token_cap); budget < protected tokens -> budget_too_small (NF-CTB-005, zero write)",
    "trim_order: optional < history < slots < instructions (kind tier), then priority ascending, then section id ascending",
    "over_budget: reduce trim candidates in trim_order until used <= total_budget; constraints/evidence are never trimmed",
    "status: full = tokens_used == tokens_requested; trimmed = 0 < tokens_used < tokens_requested (kept prefix by token boundary); excluded = tokens_used == 0 and requested > 0",
    "reason: manual_cap if token_cap is the binding limit; else budget_exceeded_lowest_priority (trimmed) / excluded_budget_exhausted (excluded)",
    "manual: token_cap limits a section's effective request to min(tokens_requested, token_cap); adjust --budget / --section --tokens / --section --priority re-allocates and appends history keeping old settings",
    "summary: requested = sum(tokens_requested); used = sum(tokens_used) <= total_budget; dropped = requested - used; budget_remaining = total_budget - used",
]
STALE_CODES = {"input_missing", "input_invalid", "input_changed", "expected_digest_mismatch"}
CHECK_KEYS = ("schema", "plan_digest", "plan_id", "estimate", "input", "sections", "summary", "history", "rules", "expected_digest")

SCHEMA_FILES = {
    "plan": "nf-context-budget.schema.json",
    "input": "nf-context-input.schema.json",
    "operation": "nf-context-budget-operation.schema.json",
    "show": "nf-context-budget-show.schema.json",
    "list": "nf-context-budget-list.schema.json",
    "verify": "nf-context-budget-verify.schema.json",
    "report": "nf-context-budget-report.schema.json",
}

_FIX = {
    "NF-CTB-001": "按 nf context-budget --help 与 app/schema/context_budget/ closed schema 修正输入：输入 nf-context-input/1 sections[{id,kind,priority,text}] 唯一 id、kind∈constraints|evidence|instructions|slots|history|optional、priority 0..1000、text 非空；--budget 为 0..1000000 整数（不可负）；adjust --section 必须是已有 section id 且至少给 --budget 或 --tokens/--priority",
    "NF-CTB-002": "核对 --root 与 PLAN/INPUT 路径：用 nf context-budget list 查看已有 ctb_ id；计划/输入文件不存在、不可读或不是合法严格 JSON（坏 JSON/截断）不能继续",
    "NF-CTB-003": "不要手改 context-budgets/*.json；用 nf context-budget verify PLAN 看 issues[].code/path 定位；被改的预算表/摘要/section/规则/history 都会被重算检出；本工具不自动修复或重建",
    "NF-CTB-004": "预算表已 stale：--expect-digest 与当前 plan_digest 不符（读到旧版本），或 context-inputs/<task_id>.json 被改/缺失（input_digest 不符）；用 nf context-budget show PLAN 看最新 digest；输入端重新 plan 以当前输入重算，勿用旧 digest 覆盖",
    "NF-CTB-005": "budget_too_small：total_budget 连必须保留的 constraints+evidence tokens 都容不下（不硬塞、不假装 full、零写）；调大 --budget 或降低受保护段 token_cap 后重试；其他策略拒绝（无可调变更、adjust 无效变更）同样零写",
}

_VALIDATORS: dict[str, Draft202012Validator] = {}


def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=_FIX.get(code, "按 nf context-budget --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validator(key: str) -> Draft202012Validator:
    v = _VALIDATORS.get(key)
    if v is None:
        doc = json.loads((schema_dir() / "context_budget" / SCHEMA_FILES[key]).read_text(encoding="utf-8"))
        v = Draft202012Validator(doc)
        _VALIDATORS[key] = v
    return v


def _epath(err: Any) -> str:
    out = ""
    for part in list(err.absolute_path):
        out += "/" + str(part).replace("~", "~0").replace("/", "~1")
    return out


def _schema_issues(key: str, doc: Any, limit: int = 30) -> list[dict]:
    errs = sorted(_validator(key).iter_errors(doc), key=lambda e: (_epath(e), e.message))
    return [{"code": "schema_invalid", "path": "$" + _epath(e), "reason": str(e.message)[:300]} for e in errs[:limit]]


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def norm_at(value: Any) -> str:
    if value is None:
        return now_iso()
    if not isinstance(value, str) or not AT_RE.fullmatch(value.strip()):
        _err("NF-CTB-001", "--at 必须是 UTC ISO 时间 YYYY-MM-DDTHH:MM:SSZ", path="$.at")
    s = value.strip()
    try:
        datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        _err("NF-CTB-001", "--at 不是合法 UTC 时间：" + s, path="$.at")
    return s


# --------------------------------------------------------------------------- token estimator / trimming primitives
def estimate_tokens(text: Any) -> int:
    """nf_tokens_v1 deterministic token count (see ESTIMATE_METHOD)."""
    if not isinstance(text, str):
        return 0
    return sum(1 for _ in TOKEN_RE.finditer(text))


def take_tokens(text: str, n: int) -> str:
    """Return the longest prefix of text containing at most n nf_tokens_v1 tokens (token boundary)."""
    if n <= 0:
        return ""
    end = 0
    count = 0
    for m in TOKEN_RE.finditer(text):
        count += 1
        end = m.end()
        if count >= n:
            break
    return text[:end] if count >= n else text


def _preview(text: str) -> str:
    head = text.strip()
    return head[:PREVIEW_CHARS] + ("\u2026" if len(head) > PREVIEW_CHARS else "")


# --------------------------------------------------------------------------- input validation
def normalize_input(doc: Any) -> dict:
    if not isinstance(doc, dict):
        _err("NF-CTB-001", "context 输入顶层必须是 JSON 对象（nf-context-input/1）", path="$")
    issues = _schema_issues("input", doc)
    if issues:
        _err("NF-CTB-001", "context 输入不符合 nf-context-input/1 closed schema：" + issues[0]["path"] + " " + issues[0]["reason"], path=issues[0]["path"])
    seen: set[str] = set()
    for i, s in enumerate(doc["sections"]):
        sid = s["id"]
        if sid in seen:
            _err("NF-CTB-001", "context 输入 section id 重复：" + sid, path="$.sections[%d].id" % i)
        seen.add(sid)
        if estimate_tokens(s["text"]) <= 0:
            _err("NF-CTB-001", "section text 必须至少含 1 个 nf_tokens_v1 token：" + sid, path="$.sections[%d].text" % i)
    return doc


def plan_id_for(task_id: str, input_digest: str) -> str:
    return "ctb_" + digest({"schema": "nf-context-budget-id/1", "task_id": task_id, "input_digest": input_digest})[:16]


def _meta_from_input(input_doc: dict) -> list[dict]:
    out = []
    for s in input_doc["sections"]:
        m = {"id": s["id"], "kind": s["kind"], "priority": s["priority"], "text": s["text"], "ref": s.get("ref"), "cap": None}
        out.append(m)
    return out


def _meta_from_sections(sections: list[dict]) -> list[dict]:
    return [{"id": s.get("id"), "kind": s.get("kind"), "priority": s.get("priority"), "text": s.get("text"),
             "ref": s.get("ref"), "cap": s.get("token_cap")} for s in sections]


def settings_of(meta: list[dict], budget: int) -> dict:
    return {"budget": budget, "caps": {m["id"]: m["cap"] for m in meta if m["cap"] is not None},
            "priorities": {m["id"]: m["priority"] for m in meta}}


class TooSmall(Exception):
    def __init__(self, detail: dict) -> None:
        super().__init__("budget_too_small")
        self.detail = detail


def allocate(meta: list[dict], budget: int) -> tuple[list[dict], dict]:
    """Deterministic allocation. Raises TooSmall when budget cannot fit protected constraints+evidence."""
    reqs = [estimate_tokens(m["text"]) for m in meta]
    eff = [req if m.get("cap") is None else min(req, m["cap"]) for req, m in zip(reqs, meta)]
    core_idx = [i for i, m in enumerate(meta) if m["kind"] in PROTECTED]
    core_required = sum(eff[i] for i in core_idx)
    if budget < core_required:
        raise TooSmall({"error": "budget_too_small", "budget": budget, "required_core": core_required,
                        "deficit": core_required - budget,
                        "required_section_ids": [meta[i]["id"] for i in core_idx]})
    alloc = list(eff)
    deficit = sum(alloc) - budget
    order = sorted([i for i in range(len(meta)) if i not in core_idx],
                   key=lambda i: (KIND_RANK[meta[i]["kind"]], meta[i]["priority"], meta[i]["id"]))
    for i in order:
        if deficit <= 0:
            break
        take = min(alloc[i], deficit)
        alloc[i] -= take
        deficit -= take
    if deficit > 0:  # pragma: no cover - core<=budget implies all non-core can be zeroed
        raise TooSmall({"error": "budget_too_small", "budget": budget, "required_core": core_required,
                        "deficit": deficit, "required_section_ids": [meta[i]["id"] for i in core_idx]})
    out: list[dict] = []
    for i, m in enumerate(meta):
        req = reqs[i]
        a = alloc[i]
        cap = m.get("cap")
        used = a
        dropped = req - used
        cap_binding = cap is not None and eff[i] < req and a == eff[i]
        sec: dict[str, Any] = {"id": m["id"], "kind": m["kind"], "priority": m["priority"], "text": m["text"]}
        if m.get("ref") is not None:
            sec["ref"] = m["ref"]
        sec["token_cap"] = cap
        if dropped == 0:
            status, reason = "full", None
        elif used == 0:
            status, reason = "excluded", ("manual_cap" if cap_binding else "excluded_budget_exhausted")
        else:
            status, reason = "trimmed", ("manual_cap" if cap_binding else "budget_exceeded_lowest_priority")
        kept = ""
        if status == "trimmed":
            kept = take_tokens(m["text"], used)
            sec["trimmed_text"] = kept
        if dropped > 0:
            sec["trimmed_preview"] = _preview(m["text"][len(kept):] if kept else m["text"])
        sec.update({"tokens_requested": req, "allocated": a, "tokens_used": used,
                    "dropped_tokens": dropped, "status": status, "reason": reason})
        out.append(sec)
    summary = {
        "requested": sum(s["tokens_requested"] for s in out),
        "allocated": sum(s["allocated"] for s in out),
        "used": sum(s["tokens_used"] for s in out),
        "dropped": sum(s["dropped_tokens"] for s in out),
        "trimmed_ids": [s["id"] for s in out if s["status"] == "trimmed"],
        "excluded_ids": [s["id"] for s in out if s["status"] == "excluded"],
        "budget_remaining": budget - sum(s["tokens_used"] for s in out),
        "counts": {"full": sum(1 for s in out if s["status"] == "full"),
                   "trimmed": sum(1 for s in out if s["status"] == "trimmed"),
                   "excluded": sum(1 for s in out if s["status"] == "excluded")},
    }
    return out, summary


def _build_doc(plan_id: str, task_id: str, input_digest: str, input_ref: str, budget: int,
               sections: list[dict], summary: dict, history: list[dict]) -> dict:
    doc: dict[str, Any] = {
        "schema": PLAN_SCHEMA, "id": plan_id, "task_id": task_id, "total_budget": budget,
        "estimate": dict(ESTIMATE), "input_ref": input_ref, "input_digest": input_digest,
        "sections": sections, "summary": summary, "rules": list(RULES), "history": history,
    }
    doc["plan_digest"] = digest(doc)
    return doc


def report_of(doc: dict) -> dict:
    trimmed = []
    for s in doc.get("sections", []):
        if isinstance(s, dict) and s.get("dropped_tokens", 0) > 0:
            row = {"id": s.get("id"), "kind": s.get("kind"), "priority": s.get("priority"), "status": s.get("status"),
                   "reason": s.get("reason"), "tokens_requested": s.get("tokens_requested"), "allocated": s.get("allocated"),
                   "tokens_used": s.get("tokens_used"), "dropped_tokens": s.get("dropped_tokens")}
            if "trimmed_preview" in s:
                row["trimmed_preview"] = s["trimmed_preview"]
            trimmed.append(row)
    rep: dict[str, Any] = {
        "schema": REPORT_SCHEMA, "plan_id": doc.get("id"), "task_id": doc.get("task_id"),
        "total_budget": doc.get("total_budget"), "summary": doc.get("summary"),
        "dropped_ids": [r["id"] for r in trimmed], "dropped": trimmed, "rules": doc.get("rules", []),
    }
    rep["report_digest"] = digest(rep)
    return rep


def render_report(doc: dict) -> str:
    rep = report_of(doc)
    s = doc.get("summary", {})
    lines = ["预算表 %s 任务 %s：预算 %s / 已用 %s / 剩余 %s / 请求 %s / 裁剪 %s" % (
        doc.get("id"), doc.get("task_id"), doc.get("total_budget"), s.get("used"), s.get("budget_remaining"),
        s.get("requested"), s.get("dropped"))]
    for sec in doc.get("sections", []):
        line = "  [%s] %s %s p=%s used=%s/%s dropped=%s" % (
            sec.get("status"), sec.get("id"), sec.get("kind"), sec.get("priority"),
            sec.get("tokens_used"), sec.get("tokens_requested"), sec.get("dropped_tokens"))
        if sec.get("reason"):
            line += " reason=" + str(sec.get("reason"))
        if sec.get("trimmed_preview"):
            line += " preview=" + str(sec.get("trimmed_preview")).replace("\n", " ")
        lines.append(line)
    if rep["dropped"]:
        lines.append("裁剪报告：被裁 %d 段：" % len(rep["dropped"]) + "；".join(
            "%s(%s) dropped=%s/%s reason=%s" % (r["id"], r["status"], r["dropped_tokens"], r["tokens_requested"], r["reason"])
            for r in rep["dropped"]))
    else:
        lines.append("裁剪报告：无裁剪（全部 full）")
    lines.append("规则：" + " | ".join(doc.get("rules", [])))
    return "\n".join(lines)


# --------------------------------------------------------------------------- integrity verification
def _apply_changes(prev: dict, changes: Any) -> tuple[dict | None, str | None]:
    if not isinstance(prev, dict) or not isinstance(changes, list):
        return None, "settings/changes 结构非法"
    cur = {"budget": prev.get("budget"), "caps": dict(prev.get("caps") or {}), "priorities": dict(prev.get("priorities") or {})}
    for c in changes:
        if not isinstance(c, dict):
            return None, "change 必须为对象"
        fld, sid, fr, to = c.get("field"), c.get("section_id"), c.get("from"), c.get("to")
        if fld == "budget":
            if sid is not None or cur["budget"] != fr or not _is_int(to):
                return None, "budget 变更 from/to 不连续"
            cur["budget"] = to
        elif fld == "tokens":
            if sid not in cur["priorities"] or cur["caps"].get(sid) != fr or not (to is None or _is_int(to)):
                return None, "tokens 变更 from/to 不连续"
            if to is None:
                cur["caps"].pop(sid, None)
            else:
                cur["caps"][sid] = to
        elif fld == "priority":
            if sid not in cur["priorities"] or cur["priorities"][sid] != fr or not _is_int(to):
                return None, "priority 变更 from/to 不连续"
            cur["priorities"][sid] = to
        else:
            return None, "未知 change.field: " + str(fld)
    return cur, None


def _verify_doc(root: Path, doc: Any, rel: str) -> tuple[list[dict], dict]:
    issues: list[dict] = []
    checks = {k: True for k in CHECK_KEYS}

    def add(cat: str, code: str, path: str, reason: str) -> None:
        issues.append({"code": code, "path": path, "reason": reason[:300]})
        if cat in checks:
            checks[cat] = False

    if not isinstance(doc, dict):
        add("schema", "schema_invalid", "$", "预算表顶层必须是 JSON 对象")
        return issues, checks
    for it in _schema_issues("plan", doc):
        add("schema", it["code"], it["path"], it["reason"])
    try:
        calc = digest({k: v for k, v in doc.items() if k != "plan_digest"})
    except (CanonicalError, TypeError, ValueError):
        calc = None
    if calc != doc.get("plan_digest"):
        add("plan_digest", "plan_digest_mismatch", "$.plan_digest", "plan_digest 复算不符（内容被改）")
    task_id = doc.get("task_id")
    input_digest = doc.get("input_digest")
    if not isinstance(task_id, str) or not TASK_RE.fullmatch(task_id) or not isinstance(input_digest, str) or not HEX_RE.fullmatch(input_digest):
        add("plan_id", "plan_id_mismatch", "$.id", "task_id/input_digest 非法，无法复算 ctb_ id")
    elif doc.get("id") != plan_id_for(task_id, input_digest):
        add("plan_id", "plan_id_mismatch", "$.id", "id 与 ctb_+digest({task_id,input_digest})[:16] 不符")
    if doc.get("estimate") != ESTIMATE:
        add("estimate", "estimate_mismatch", "$.estimate", "estimate 必须为明文 nf_tokens_v1 口径 object")
    if doc.get("rules") != list(RULES):
        add("rules", "rules_mismatch", "$.rules", "rules 被改（必须与确定性裁剪规则逐字一致）")
    if isinstance(task_id, str) and doc.get("input_ref") != INPUTS_DIR + "/" + task_id + ".json":
        add("input", "input_ref_mismatch", "$.input_ref", "input_ref 必须为 context-inputs/<task_id>.json")
    budget = doc.get("total_budget")
    sections = doc.get("sections")
    expected_sections = expected_summary = meta = None
    if not _is_int(budget) or budget < 0 or not isinstance(sections, list):
        add("sections", "sections_unallocatable", "$.sections", "total_budget/sections 结构非法，无法复算分配")
    else:
        try:
            meta = _meta_from_sections(sections)
            expected_sections, expected_summary = allocate(meta, budget)
        except TooSmall as ts:
            add("sections", "budget_too_small_recorded", "$.total_budget", "存储的预算容不下 constraints+evidence：" + str(ts.detail))
            expected_sections = expected_summary = None
        except Exception as exc:  # schema 已报；结构不足时避免崩溃
            add("sections", "sections_unallocatable", "$.sections", "sections 无法复算：" + str(exc)[:120])
            expected_sections = expected_summary = None
    if expected_sections is not None:
        if len(sections) != len(expected_sections):  # type: ignore[arg-type]
            add("sections", "sections_count_mismatch", "$.sections", "sections 数量与复算不符")
        for i, (got, exp) in enumerate(zip(sections, expected_sections)):  # type: ignore[arg-type]
            if not isinstance(got, dict):
                add("sections", "section_mismatch", "$.sections/%d" % i, "section 必须为对象")
                continue
            for k in sorted(set(got) | set(exp)):
                if (k in got) != (k in exp) or got.get(k) != exp.get(k):
                    add("sections", "section_mismatch", "$.sections/%d/%s" % (i, k),
                        "复算不符（%s）：期望=%r 实际=%r" % (k, str(exp.get(k))[:60], str(got.get(k))[:60]))
        if doc.get("summary") != expected_summary:
            add("summary", "summary_mismatch", "$.summary", "summary 与 sections 复算总额不一致")
            got_s = doc.get("summary") if isinstance(doc.get("summary"), dict) else {}
            for k in sorted(set(got_s) | set(expected_summary)):
                if got_s.get(k) != expected_summary.get(k):
                    add("summary", "summary_field_mismatch", "$.summary/" + k,
                        "期望=%r 实际=%r" % (str(expected_summary.get(k))[:60], str(got_s.get(k))[:60]))
    # history: seq/action/changes/settings 状态链；末条 settings 必须等于当前设置
    hist = doc.get("history")
    if not isinstance(hist, list) or len(hist) == 0 or len(hist) > MAX_HISTORY:
        add("history", "history_invalid", "$.history", "history 必须为 1..%d 条" % MAX_HISTORY)
    else:
        for i, h in enumerate(hist):
            if not isinstance(h, dict):
                add("history", "history_entry_invalid", "$.history/%d" % i, "history entry 必须为对象")
                continue
            if h.get("seq") != i + 1:
                add("history", "history_seq_mismatch", "$.history/%d/seq" % i, "history seq 必须从 1 连续")
            want = "plan" if i == 0 else "adjust"
            if h.get("action") != want:
                add("history", "history_action_mismatch", "$.history/%d/action" % i, "首条 action=plan，其余 action=adjust")
            if not isinstance(h.get("at"), str) or not AT_RE.fullmatch(str(h.get("at"))):
                add("history", "history_at_invalid", "$.history/%d/at" % i, "history.at 必须为 UTC ISO")
            st, prev = h.get("settings"), (hist[i - 1].get("settings") if i > 0 and isinstance(hist[i - 1], dict) else None)
            changes = h.get("changes")
            if i == 0:
                if changes != []:
                    add("history", "history_changes_invalid", "$.history/0/changes", "首条 history.changes 必须为 []")
            else:
                if not isinstance(changes, list) or not changes:
                    add("history", "history_changes_invalid", "$.history/%d/changes" % i, "adjust history 必须有非空 changes")
                else:
                    cur, why = _apply_changes(prev if isinstance(prev, dict) else {}, changes)  # type: ignore[arg-type]
                    if why is not None:
                        add("history", "history_transition_mismatch", "$.history/%d/changes" % i, str(why))
                    elif cur != st:
                        add("history", "history_transition_mismatch", "$.history/%d/settings" % i, "changes 应用后的 settings 与记录不符")
            if isinstance(st, dict):
                if not _is_int(st.get("budget")) or h.get("total_budget") != st.get("budget"):
                    add("history", "history_total_budget_mismatch", "$.history/%d/total_budget" % i, "history.total_budget 必须等于 settings.budget")
                if not isinstance(st.get("caps"), dict) or not isinstance(st.get("priorities"), dict):
                    add("history", "history_settings_invalid", "$.history/%d/settings" % i, "settings 必须含 budget/caps/priorities")
                elif meta is not None and isinstance(sections, list) and all(isinstance(s, dict) for s in sections):
                    ids = [m["id"] for m in meta]
                    if sorted(st.get("priorities", {}).keys()) != sorted([x for x in ids if isinstance(x, str)]):
                        add("history", "history_settings_invalid", "$.history/%d/settings/priorities" % i, "settings.priorities 必须覆盖全部 section id")
                    if not set(st.get("caps", {}).keys()) <= set(ids):
                        add("history", "history_settings_invalid", "$.history/%d/settings/caps" % i, "settings.caps 含未知 section id")
        last = hist[-1] if isinstance(hist[-1], dict) else {}
        if meta is not None and _is_int(budget):
            cur_settings = settings_of(meta, budget)  # type: ignore[arg-type]
            if last.get("settings") != cur_settings:
                add("history", "history_settings_mismatch", "$.history/%d/settings" % (len(hist) - 1), "末条 history.settings 与当前预算/优先级/token_cap 不一致")
    # 已落盘的 context 输入副本：被改/缺失 -> stale；digest 对但内嵌 sections 不一致 -> invalid
    if isinstance(task_id, str) and TASK_RE.fullmatch(task_id) and isinstance(input_digest, str) and HEX_RE.fullmatch(input_digest):
        inp = root / INPUTS_DIR / (task_id + ".json")
        if inp.is_symlink() or not inp.is_file():
            add("input", "input_missing", "$.input_ref", "context 输入副本缺失：" + INPUTS_DIR + "/" + task_id + ".json")
        else:
            try:
                raw = inp.read_bytes()
            except OSError:
                add("input", "input_invalid", "$.input_ref", "context 输入副本不可读")
                raw = None
            if raw is not None:
                if sha256_hex(raw) != input_digest:
                    add("input", "input_changed", "$.input_digest", "context 输入副本字节 sha256 与 input_digest 不符（输入被改/漂移，stale）")
                else:
                    try:
                        idoc = loads_strict(raw)
                    except (JsonParseError, CanonicalError, ValueError):
                        idoc = None
                    if not isinstance(idoc, dict) or idoc.get("schema") != INPUT_SCHEMA or idoc.get("task_id") != task_id:
                        add("input", "input_invalid", "$.input_ref", "context 输入副本不是合法 nf-context-input/1 或 task_id 不符")
                    elif isinstance(sections, list):
                        # priority / token_cap 是 plan 内可手工调的设置，不参与输入一致性比对
                        a = [{k: s.get(k) for k in ("id", "kind", "text", "ref") if k in s} for s in sections if isinstance(s, dict)]
                        b = [{k: s.get(k) for k in ("id", "kind", "text", "ref") if k in s} for s in idoc.get("sections", []) if isinstance(s, dict)]
                        if a != b:
                            add("input", "input_sections_mismatch", "$.sections", "计划内嵌 sections 与 context-inputs 文件不一致（计划被改）")
    return issues, checks


def _report_state(issues: list[dict]) -> str:
    hard = sum(1 for i in issues if i["code"] not in STALE_CODES)
    stale = sum(1 for i in issues if i["code"] in STALE_CODES)
    return "invalid" if hard else ("stale" if stale else "valid")


# --------------------------------------------------------------------------- storage helpers
def _rel_inside(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def _plan_path(root: Path, ref: Any) -> Path:
    s = str(ref or "").strip()
    if PLAN_ID_RE.fullmatch(s):
        return root / BUDGETS_DIR / (s + ".json")
    p = Path(s).expanduser()
    if not p.is_absolute():
        cand = root / s
        if cand.exists():
            p = cand
    return p


def _load_plan(root: Path, ref: Any) -> tuple[Path, Any, str]:
    p = _plan_path(root, ref)
    if p.is_symlink() or not p.is_file():
        _err("NF-CTB-002", "预算表不存在或不是普通文件：" + str(p) + "（可用 nf context-budget list 查看已有 ctb_ id）", path=str(ref))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-CTB-002", "预算表不可读：" + str(p) + ": " + str(exc), path=str(ref))
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-CTB-002", "预算表不是合法严格 JSON（可能被改/坏文件）：" + str(exc)[:200], path=str(ref))
    rel = _rel_inside(root, p) or str(p.resolve())
    return p, doc, rel


def _summary_brief(doc: Any) -> dict:
    if isinstance(doc, dict) and isinstance(doc.get("summary"), dict):
        s = doc["summary"]
        return {"requested": s.get("requested", 0), "allocated": s.get("allocated", 0), "used": s.get("used", 0),
                "dropped": s.get("dropped", 0), "budget_remaining": s.get("budget_remaining", 0),
                "trimmed_ids": s.get("trimmed_ids", []), "excluded_ids": s.get("excluded_ids", [])}
    return {"requested": 0, "allocated": 0, "used": 0, "dropped": 0, "budget_remaining": 0, "trimmed_ids": [], "excluded_ids": []}


def _write_plan(root: Path, rel: str, doc: dict) -> None:
    path = root / rel
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(path, doc, canonical=True)
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-CTB-003", "写入预算表失败：" + str(exc)[:160], path=rel)
    if raw != canonical_bytes(doc):  # pragma: no cover
        _err("NF-CTB-003", "预算表写入后字节/canonical 自检不符：" + rel, path=rel)


def _write_input(root: Path, task_id: str, input_doc: dict) -> str:
    rel = INPUTS_DIR + "/" + task_id + ".json"
    path = root / rel
    data = canonical_bytes(input_doc)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file() or path.read_bytes() != data:
            write_bytes_atomic(path, data)
    except OSError as exc:
        _err("NF-CTB-001", "写入 context 输入副本失败：" + str(exc)[:160], path=rel)
    return rel


def _load_input(input_path: Any) -> tuple[dict, str]:
    p = Path(str(input_path)).expanduser()
    if p.is_symlink() or not p.is_file():
        _err("NF-CTB-002", "context 输入文件不存在或不是普通文件：" + str(p), path=str(input_path))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-CTB-002", "context 输入文件不可读：" + str(p) + ": " + str(exc), path=str(input_path))
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-CTB-002", "context 输入文件不是合法严格 JSON：" + str(exc)[:200], path=str(input_path))
    doc = normalize_input(doc)
    return doc, digest(doc)


# --------------------------------------------------------------------------- operation builders
def _operation(action: str, written: bool, already: bool, rel: str, doc: dict, changed: list[dict]) -> dict:
    res: dict[str, Any] = {
        "schema": OPERATION_SCHEMA, "action": action, "written": written, "already": already,
        "plan_path": rel, "plan_id": doc["id"], "plan_digest": doc["plan_digest"],
        "total_budget": doc["total_budget"], "changed": changed, "summary": doc["summary"],
        "plan": doc, "report": report_of(doc), "human": render_report(doc),
    }
    return res


# --------------------------------------------------------------------------- public verbs
def plan(root: Path, input_path: Any, budget: Any = None, *, at: Any = None) -> dict:
    root = Path(root)
    input_doc, input_digest = _load_input(input_path)
    task_id = input_doc["task_id"]
    if budget is None:
        budget = input_doc.get("budget", DEFAULT_BUDGET)
    if not _is_int(budget) or budget < 0 or budget > MAX_BUDGET:
        _err("NF-CTB-001", "--budget 必须是 0..%d 的整数（不可为负）" % MAX_BUDGET, path="$.total_budget")
    at_s = norm_at(at)
    pid = plan_id_for(task_id, input_digest)
    rel = BUDGETS_DIR + "/" + pid + ".json"
    path = root / rel
    input_ref = INPUTS_DIR + "/" + task_id + ".json"
    meta = _meta_from_input(input_doc)
    existing = None
    changes: list[dict] = []
    if path.exists():
        _p, existing, _r = _load_plan(root, str(path))
        issues, _checks = _verify_doc(root, existing, rel)
        hard = [i for i in issues if i["code"] not in STALE_CODES]
        if hard:
            _err("NF-CTB-003", "已存在同 id 预算表但完整性校验失败（" + hard[0]["code"] + " @ " + hard[0]["path"] + "）；拒绝覆盖、零写", path=rel)
        if _is_int(existing.get("total_budget")) and existing["total_budget"] == budget:
            _write_input(root, task_id, input_doc)
            return _operation("plan", False, True, rel, existing, [])
        # 已有预算表：保留其中的手工设置（priority/token_cap），只改总预算
        meta = _meta_from_sections(existing["sections"])
        changes = [{"section_id": None, "field": "budget", "from": existing.get("total_budget"), "to": budget}]
    try:
        sections, summary = allocate(meta, budget)
    except TooSmall as ts:
        _err("NF-CTB-005", "budget_too_small: total_budget=%s 连必须保留的 constraints+evidence 的 %s tokens 都容不下（deficit=%s；required_section_ids=%s）；不硬塞、不假装 full、零写" % (
            budget, ts.detail["required_core"], ts.detail["deficit"], ",".join(ts.detail["required_section_ids"])), path="$.total_budget", result=dict(ts.detail))
    if existing is not None:
        history = list(existing["history"])
        if len(history) >= MAX_HISTORY:
            _err("NF-CTB-005", "history 已达 %d 条上限，无法继续调整" % MAX_HISTORY, path="$.history")
        history.append({"seq": len(history) + 1, "at": at_s, "action": "adjust", "total_budget": budget,
                        "changes": changes, "settings": settings_of(meta, budget)})
        doc = _build_doc(pid, task_id, input_digest, input_ref, budget, sections, summary, history)
        _write_input(root, task_id, input_doc)
        _write_plan(root, rel, doc)
        _self_check(root, rel)
        return _operation("plan", True, False, rel, doc, changes)
    settings = settings_of(meta, budget)
    history = [{"seq": 1, "at": at_s, "action": "plan", "total_budget": budget, "changes": [], "settings": settings}]
    doc = _build_doc(pid, task_id, input_digest, input_ref, budget, sections, summary, history)
    _write_input(root, task_id, input_doc)
    _write_plan(root, rel, doc)
    _self_check(root, rel)
    return _operation("plan", True, False, rel, doc, [])


def _self_check(root: Path, rel: str) -> None:
    _p, doc, _r = _load_plan(root, str(root / rel))
    issues, _checks = _verify_doc(root, doc, rel)
    if issues:  # pragma: no cover - engine guard
        _err("NF-CTB-003", "写入后自检失败：" + issues[0]["code"] + " @ " + issues[0]["path"], path=rel)


def adjust(root: Path, ref: Any, *, budget: Any = None, section: Any = None, tokens: Any = None, priority: Any = None,
           at: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root)
    if budget is None and section is None:
        _err("NF-CTB-001", "adjust 至少给 --budget N 或 --section ID --tokens N / --priority N", path="$")
    if expect_digest is not None and (not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest)):
        _err("NF-CTB-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
    if budget is not None and (not _is_int(budget) or budget < 0 or budget > MAX_BUDGET):
        _err("NF-CTB-001", "--budget 必须是 0..%d 的整数（不可为负）" % MAX_BUDGET, path="$.total_budget")
    if section is not None:
        if not isinstance(section, str) or not SID_RE.fullmatch(section):
            _err("NF-CTB-001", "--section 必须是合法 section id", path="$.section")
        if tokens is None and priority is None:
            _err("NF-CTB-001", "adjust --section 必须同时给 --tokens N 或 --priority N", path="$.section")
        if tokens is not None and (not _is_int(tokens) or tokens < 0 or tokens > MAX_BUDGET):
            _err("NF-CTB-001", "--tokens 必须是 0..%d 的整数（不可为负；0=该段额度为 0）" % MAX_BUDGET, path="$.tokens")
        if priority is not None and (not _is_int(priority) or priority < 0 or priority > MAX_PRIORITY):
            _err("NF-CTB-001", "--priority 必须是 0..%d 的整数" % MAX_PRIORITY, path="$.priority")
    at_s = norm_at(at)
    path, doc, rel = _load_plan(root, ref)
    issues, _checks = _verify_doc(root, doc, rel)
    hard = [i for i in issues if i["code"] not in STALE_CODES]
    if hard:
        _err("NF-CTB-003", "预算表完整性校验失败（" + hard[0]["code"] + " @ " + hard[0]["path"] + "）；拒绝调整、零写", path=rel)
    stale = [i for i in issues if i["code"] in STALE_CODES]
    if stale:
        _err("NF-CTB-004", "预算表已 stale（" + stale[0]["code"] + " @ " + stale[0]["path"] + "）；请用最新输入重新 plan，拒绝调整、零写", path=rel)
    if expect_digest is not None and expect_digest != doc["plan_digest"]:
        _err("NF-CTB-004", "已 stale：--expect-digest 与当前 plan_digest 不一致（调用方旧版本）", path=rel)
    meta = _meta_from_sections(doc["sections"])
    by_id = {m["id"]: m for m in meta}
    old_budget = doc["total_budget"]
    old_settings = settings_of(meta, old_budget)
    changes: list[dict] = []
    new_budget = old_budget
    if budget is not None and budget != old_budget:
        changes.append({"section_id": None, "field": "budget", "from": old_budget, "to": budget})
        new_budget = budget
    if section is not None:
        if section not in by_id:
            _err("NF-CTB-001", "未知 section：" + section + "（现有：" + ",".join(m["id"] for m in meta) + "）", path="$.section")
        m = by_id[section]
        if tokens is not None and tokens != m["cap"]:
            changes.append({"section_id": section, "field": "tokens", "from": m["cap"], "to": tokens})
            m["cap"] = tokens
        if priority is not None and priority != m["priority"]:
            changes.append({"section_id": section, "field": "priority", "from": m["priority"], "to": priority})
            m["priority"] = priority
    if not changes:
        return _operation("adjust", False, True, rel, doc, [])
    try:
        sections, summary = allocate(meta, new_budget)
    except TooSmall as ts:
        _err("NF-CTB-005", "budget_too_small: total_budget=%s 连必须保留的 constraints+evidence 的 %s tokens 都容不下（deficit=%s；required_section_ids=%s）；零写" % (
            new_budget, ts.detail["required_core"], ts.detail["deficit"], ",".join(ts.detail["required_section_ids"])), path="$.total_budget", result=dict(ts.detail))
    history = list(doc["history"])
    if len(history) >= MAX_HISTORY:
        _err("NF-CTB-005", "history 已达 %d 条上限，无法继续调整" % MAX_HISTORY, path="$.history")
    history.append({"seq": len(history) + 1, "at": at_s, "action": "adjust", "total_budget": new_budget,
                    "changes": changes, "settings": settings_of(meta, new_budget)})
    new_doc = _build_doc(doc["id"], doc["task_id"], doc["input_digest"], doc["input_ref"], new_budget, sections, summary, history)
    _write_plan(root, rel, new_doc)
    _self_check(root, rel)
    return _operation("adjust", True, False, rel, new_doc, changes)


def _verify_report(root: Path, doc: Any, rel: str, expect_digest: Any = None) -> dict:
    exp = None
    if expect_digest is not None:
        if not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest):
            _err("NF-CTB-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
        exp = expect_digest
    issues, checks = _verify_doc(root, doc, rel)
    checks["expected_digest"] = True
    target_digest = doc.get("plan_digest") if isinstance(doc, dict) and isinstance(doc.get("plan_digest"), str) else ""
    if exp is not None and exp != target_digest:
        issues = list(issues) + [{"code": "expected_digest_mismatch", "path": "$.plan_digest", "reason": "--expect-digest 与当前存储 plan_digest 不一致（调用方旧版本，stale）"}]
        checks["expected_digest"] = False
    state = _report_state(issues)
    hard = sum(1 for i in issues if i["code"] not in STALE_CODES)
    rep: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "plan_path": rel,
        "plan_id": doc.get("id") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else None,
        "task_id": doc.get("task_id") if isinstance(doc, dict) and isinstance(doc.get("task_id"), str) else None,
        "plan_digest": target_digest, "state": state, "valid": state == "valid", "stale": state == "stale",
        "summary": _summary_brief(doc), "counts": {"errors": hard, "stale": len(issues) - hard, "issues": len(issues)},
        "checks": checks, "issues": issues,
    }
    rep["verify_digest"] = digest(rep)
    return rep


def verify(root: Path, ref: Any, *, expect_digest: Any = None) -> dict:
    root = Path(root)
    _p, doc, rel = _load_plan(root, ref)
    return _verify_report(root, doc, rel, expect_digest)


def show(root: Path, ref: Any) -> dict:
    root = Path(root)
    path, doc, rel = _load_plan(root, ref)
    rep = _verify_report(root, doc, rel)
    res: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "plan_path": rel, "plan_id": rep["plan_id"], "task_id": rep["task_id"],
        "state": rep["state"], "valid": rep["valid"], "stale": rep["stale"], "issues": rep["issues"],
        "checks": rep["checks"], "verify_digest": rep["verify_digest"],
    }
    if rep["state"] != "invalid" and isinstance(doc, dict):
        res.update({"plan_digest": doc.get("plan_digest"), "total_budget": doc.get("total_budget"),
                    "estimate": doc.get("estimate"), "input_ref": doc.get("input_ref"), "input_digest": doc.get("input_digest"),
                    "summary": doc.get("summary"), "sections": doc.get("sections"), "rules": doc.get("rules"),
                    "history": doc.get("history"), "plan": doc, "report": report_of(doc),
                    "human": render_report(doc) + ("\n[stale] " + rep["issues"][0]["reason"] if rep["stale"] else "")})
    else:
        res["human"] = "预算表 %s 完整性校验失败（invalid）：%s @ %s %s" % (
            rel, (rep["issues"][0]["code"] if rep["issues"] else "invalid"),
            (rep["issues"][0]["path"] if rep["issues"] else "$"), (rep["issues"][0]["reason"] if rep["issues"] else ""))
    res["show_digest"] = digest(res)
    return res


def list_plans(root: Path) -> dict:
    root = Path(root)
    base = root / BUDGETS_DIR
    rows: list[dict] = []
    if base.is_dir() and not base.is_symlink():
        for p in sorted(base.glob("*.json")):
            rel = BUDGETS_DIR + "/" + p.name
            row: dict[str, Any] = {"plan_id": p.stem, "plan_path": rel, "task_id": None, "total_budget": None,
                                   "state": "invalid", "valid": False, "summary": None, "issues_count": 0, "error": None}
            if p.is_symlink() or not p.is_file():
                row["error"] = "not_regular_file"; row["issues_count"] = 1
            else:
                try:
                    doc = loads_strict(p.read_bytes())
                except (OSError, JsonParseError, CanonicalError, ValueError) as exc:
                    row["error"] = ("unreadable: " if isinstance(exc, OSError) else "bad_json: ") + str(exc)[:120]
                    row["issues_count"] = 1
                else:
                    issues, _checks = _verify_doc(root, doc, rel)
                    state = _report_state(issues)
                    row.update({"state": state, "valid": state == "valid", "issues_count": len(issues)})
                    if isinstance(doc, dict):
                        row["task_id"] = doc.get("task_id") if isinstance(doc.get("task_id"), str) else None
                        row["total_budget"] = doc.get("total_budget") if _is_int(doc.get("total_budget")) else None
                        row["summary"] = _summary_brief(doc)
            rows.append(row)
    res: dict[str, Any] = {"schema": LIST_SCHEMA, "root": str(root), "count": len(rows), "plans": rows}
    res["list_digest"] = digest(res)
    return res


def render_list(res: dict) -> str:
    lines = ["预算表清单（%d 份，root=%s）" % (res.get("count", 0), res.get("root"))]
    for r in res.get("plans", []):
        s = r.get("summary") or {}
        lines.append("  %s [%s] task=%s budget=%s used=%s dropped=%s issues=%s%s" % (
            r.get("plan_id"), r.get("state"), r.get("task_id"), r.get("total_budget"), s.get("used"), s.get("dropped"),
            r.get("issues_count"), (" error=" + str(r.get("error"))) if r.get("error") else ""))
    if not res.get("plans"):
        lines.append("  （空）")
    return "\n".join(lines)


def parse_int_arg(raw: Any, what: str, lo: int, hi: int) -> int | None:
    if raw is None:
        return None
    try:
        v = int(str(raw).strip())
    except (TypeError, ValueError):
        _err("NF-CTB-001", what + " 必须是整数", path="$." + what.strip("-").replace("-", "_"))
    if v < lo or v > hi:
        _err("NF-CTB-001", what + " 越界：必须在 %d..%d（不可为负）" % (lo, hi), path="$." + what.strip("-").replace("-", "_"))
    return v
