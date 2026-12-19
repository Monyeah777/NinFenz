"""V7-56 重试与反馈 · nf-retry-run/1 纯 Python 引擎。

一个重试运行 = 任务目标（JSON Schema + 可选约束）+ 有界策略 max_attempts：
- start：登记 target{ schema_id, schema_digest, schema, constraints[] } 与现有策略 max_attempts，status=running；
- submit：对提交候选按嵌入的 JSON Schema（Draft 2020-12）+ 约束校验；通过 -> attempt valid、status=succeeded、
  不再接受新尝试；失败 -> attempt invalid、记录 issues（rule/path/expected/actual/message/hint 等）+ 可读 feedback_text；
  达到 max_attempts 仍失败 -> status=exhausted、needs_human=true、next_action=human_review，拒绝再 submit/run；
- run：一次自动顺序消费候选序列（或多次 run 续跑同一 run），自动按上一轮 feedback 重试直到 valid 或耗尽上限，
  上限之后绝不再调用/消费额外候选；
- 约束（长度/字数/必填/正则/枚举）在 schema 通过后单独判定，失败带 constraint_id/actual/limit/feedback；
- 每次写 canonical JSON+LF 到 <root>/ai-retry-runs/<rty_id>.json（run_digest 覆盖全文）；
- verify 只读复算 schema/run_digest/run_id/target/attempts/feedback/state（并对每份候选重新校验）；
- --expect-digest 为乐观并发前置条件：不匹配 -> stale（NF-RTY-004 exit3 零写）；
- 不调用真实 LLM/provider/外部工具；未接 MCP/Studio。
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator, schema_error

from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict
from .errors import AppError
from .io_utils import write_json_atomic
from .paths import schema_dir

RUN_SCHEMA = "nf-retry-run/1"
OPERATION_SCHEMA = "nf-retry-operation/1"
SHOW_SCHEMA = "nf-retry-show/1"
LIST_SCHEMA = "nf-retry-list/1"
VERIFY_SCHEMA = "nf-retry-verify/1"
RUNS_DIR = "ai-retry-runs"

RUN_ID_RE = re.compile(r"^rty_[0-9a-f]{16}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
CONSTRAINT_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
SIMPLE_FIELD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")

CONSTRAINT_KINDS = ("max_chars", "min_chars", "max_words", "min_words", "required_field", "pattern", "enum")
LENGTH_KINDS = ("max_chars", "min_chars", "max_words", "min_words")
STATUSES = ("running", "succeeded", "exhausted")
ATTEMPT_STATUSES = ("invalid", "valid")
NEXT_ACTIONS = ("submit", "retry_with_feedback", "stop", "human_review")
STOP_REASONS = ("valid_candidate", "max_attempts_reached")

MAX_TASK_REF = 200
MAX_SCHEMA_ID = 120
MAX_AT = 64
MAX_ATTEMPTS = 10
DEFAULT_ATTEMPTS = 3
MAX_CONSTRAINTS = 20
MAX_ISSUES = 50
MAX_MESSAGE = 500
MAX_HINT = 500
MAX_FEEDBACK = 12000
MAX_PATTERN = 200
MAX_LIMIT = 100000

STALE_CODES = {"expected_digest_mismatch"}
CHECK_KEYS = ("schema", "run_digest", "run_id", "target", "attempts", "feedback", "state", "expected_digest")
SCHEMA_FILES = {
    "run": "nf-retry-run.schema.json",
    "operation": "nf-retry-operation.schema.json",
    "show": "nf-retry-show.schema.json",
    "list": "nf-retry-list.schema.json",
    "verify": "nf-retry-verify.schema.json",
}

_FIX = {
    "NF-RTY-001": "按 nf ai-retry --help 与 app/schema/ai_retry/ closed schema 修正输入：--schema 给合法 JSON Schema（对象/布尔），--constraints 给合法约束数组（max_chars/min_chars/max_words/min_words/required_field/pattern/enum），--max-attempts 1..10；候选必须为严格 canonical JSON（禁浮点/重复键/BOM）；--expect-digest 为 64 位小写 hex",
    "NF-RTY-002": "核对 --root 与 RUN 引用：RUN 为 ai-retry-runs/ 下 rty_ id 或真实 JSON 路径；不存在/不可读/坏 JSON 不创建不编造；用 nf ai-retry list 查看已有运行",
    "NF-RTY-003": "不要手改 ai-retry-runs/*.json；用 nf ai-retry verify RUN 看 issues[].code/path 定位；run_digest/id/target/schema_digest/attempts/候选/feedback/状态被改都会失败；本工具不自动修复",
    "NF-RTY-004": "stale：--expect-digest 与当前存储 run_digest 不一致（读到的是旧版本，run 已被 submit/run 推进）；先重新 nf ai-retry show RUN 取最新 run_digest 再决定下一步；拒绝零写",
    "NF-RTY-005": "状态机/策略拒绝：仅 status=running 且 attempt_count<max_attempts 可 submit/run；succeeded 后不再尝试（valid 即停）；exhausted/needs_human 已达上限拒绝再试；零写",
}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=fix or _FIX.get(code, "按 nf ai-retry --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _at(at: Any) -> str:
    if at is None:
        return now_iso()
    if not isinstance(at, str) or not at.strip() or len(at.strip()) > MAX_AT:
        _err("NF-RTY-001", "--at 必须是非空字符串（<=" + str(MAX_AT) + "，如 2026-12-19T04:00:00Z）", path="$.at")
    return at.strip()


def _text(value: Any, what: str, *, max_len: int, path: str) -> str:
    if not isinstance(value, str):
        _err("NF-RTY-001", what + " 必须是非空字符串", path=path)
    s = value.strip()
    if not s:
        _err("NF-RTY-001", what + " 不能为空（拒绝空/纯空白）", path=path)
    if len(s) > max_len:
        _err("NF-RTY-001", what + " 过长（<=" + str(max_len) + " 字符，实际 " + str(len(s)) + "）", path=path)
    return s


def _task_ref(task_ref: Any) -> str | None:
    if task_ref is None:
        return None
    if not isinstance(task_ref, str):
        _err("NF-RTY-001", "--task-ref 必须是字符串", path="$.task_ref")
    s = task_ref.strip()
    if not s:
        return None
    if len(s) > MAX_TASK_REF:
        _err("NF-RTY-001", "--task-ref 过长（<=" + str(MAX_TASK_REF) + " 字符）", path="$.task_ref")
    return s


def _canon_value(value: Any, what: str, path: str) -> Any:
    try:
        canonical_bytes(value)
    except CanonicalError as exc:
        _err("NF-RTY-001", what + " 不是 canonical JSON 值（禁浮点/非字符串键/超深）：" + str(exc)[:200], path=path)
    return copy.deepcopy(value)


def _norm_expect(expect_digest: Any) -> str | None:
    if expect_digest is None:
        return None
    if not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest.strip()):
        _err("NF-RTY-001", "--expect-digest 必须是 64 位小写十六进制 sha256", path="$.expect_digest")
    return expect_digest.strip()


def _schema_root() -> Path:
    return schema_dir() / "ai_retry"


_VALIDATORS: dict[str, Draft202012Validator] = {}


def _validator(key: str) -> Draft202012Validator:
    if key not in _VALIDATORS:
        path = _schema_root() / SCHEMA_FILES[key]
        _VALIDATORS[key] = Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))
    return _VALIDATORS[key]


def _epath(err: Any) -> str:
    out = "$"
    for part in err.absolute_path:
        out += "[" + str(part) + "]" if isinstance(part, int) else "." + str(part)
    return out


def _run_schema_issues(doc: Any, limit: int = 30) -> list[dict]:
    errs = sorted(_validator("run").iter_errors(doc), key=lambda e: (_epath(e), e.message))
    return [{"code": "schema_invalid", "path": _epath(e), "reason": str(e.message)[:400]} for e in errs[:limit]]


# --------------------------------------------------------------------------- constraint input / normalisation

def _ptr(parts: list[Any]) -> str:
    if not parts:
        return "/"
    out = ""
    for part in parts:
        tok = str(part).replace("~", "~0").replace("/", "~1")
        out += "/" + tok
    return out


def _ptr_tokens(ptr: str) -> list[str] | None:
    if ptr == "/":
        return []
    if not ptr.startswith("/"):
        return None
    raw = ptr[1:].split("/")
    for tok in raw:
        if re.search(r"~(?![01])", tok):
            return None
    return [t.replace("~1", "/").replace("~0", "~") for t in raw]


def _normalize_field(field: Any) -> str:
    if not isinstance(field, str):
        _err("NF-RTY-001", "constraint.field 必须是字符串", path="$.constraints")
    s = field.strip()
    if not s or len(s) > 120 or any(ord(c) < 32 for c in s):
        _err("NF-RTY-001", "constraint.field 必须是非空且 <=120 字符的字段引用", path="$.constraints")
    if s.startswith("/"):
        if _ptr_tokens(s) is None:
            _err("NF-RTY-001", "constraint.field JSON Pointer 非法（~ 只允许 ~0/~1）：" + repr(field), path="$.constraints")
        return s
    if not SIMPLE_FIELD_RE.fullmatch(s):
        _err("NF-RTY-001", "constraint.field 只接受顶层键名（字母/数字/_/-）或 / 开头的 JSON Pointer，实际：" + repr(field), path="$.constraints")
    return "/" + s


def normalize_constraints(raw: Any) -> list[dict]:
    """校验并规范化约束数组；未知 kind/缺参/重复 id/坏正则 -> NF-RTY-001。输出按给定顺序（顺序影响 run id）。"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        _err("NF-RTY-001", "constraints 必须是数组", path="$.constraints")
    if len(raw) > MAX_CONSTRAINTS:
        _err("NF-RTY-001", "constraints 至多 " + str(MAX_CONSTRAINTS) + " 条，实际 " + str(len(raw)), path="$.constraints")
    out: list[dict] = []
    seen: set[str] = set()
    for i, item in enumerate(raw):
        base = "$.constraints[" + str(i) + "]"
        if not isinstance(item, dict):
            _err("NF-RTY-001", "constraint 必须是对象", path=base)
        allowed = {"id", "kind", "field", "limit", "pattern", "values"}
        extra = sorted(set(item) - allowed)
        if extra:
            _err("NF-RTY-001", "constraint 含未知字段：" + ", ".join(extra), path=base)
        cid = item.get("id")
        if not isinstance(cid, str) or not CONSTRAINT_ID_RE.fullmatch(cid):
            _err("NF-RTY-001", "constraint.id 必须匹配 ^[a-z][a-z0-9_]{0,31}$，实际：" + repr(cid), path=base + ".id")
        if cid in seen:
            _err("NF-RTY-001", "constraint.id 重复：" + cid, path=base + ".id")
        seen.add(cid)
        kind = item.get("kind")
        if kind not in CONSTRAINT_KINDS:
            _err("NF-RTY-001", "constraint.kind 必须为 " + "|".join(CONSTRAINT_KINDS) + "，实际：" + repr(kind), path=base + ".kind")
        field = _normalize_field(item.get("field"))
        row: dict = {"id": cid, "kind": kind, "field": field}
        if kind in LENGTH_KINDS:
            if set(item) - {"id", "kind", "field", "limit"}:
                _err("NF-RTY-001", kind + " 约束只允许 id/kind/field/limit", path=base)
            lim = item.get("limit")
            if isinstance(lim, bool) or not isinstance(lim, int) or lim < 0 or lim > MAX_LIMIT:
                _err("NF-RTY-001", kind + ".limit 必须是 0.." + str(MAX_LIMIT) + " 的整数", path=base + ".limit")
            row["limit"] = lim
        elif kind == "required_field":
            if set(item) != {"id", "kind", "field"}:
                _err("NF-RTY-001", "required_field 约束只允许 id/kind/field", path=base)
        elif kind == "pattern":
            if set(item) != {"id", "kind", "field", "pattern"}:
                _err("NF-RTY-001", "pattern 约束只允许 id/kind/field/pattern", path=base)
            pat = item.get("pattern")
            if not isinstance(pat, str) or not pat or len(pat) > MAX_PATTERN:
                _err("NF-RTY-001", "pattern.pattern 必须是 1.." + str(MAX_PATTERN) + " 字符字符串", path=base + ".pattern")
            try:
                re.compile(pat)
            except re.error as exc:
                _err("NF-RTY-001", "pattern 不是合法正则：" + str(exc)[:160], path=base + ".pattern")
            row["pattern"] = pat
        else:  # enum
            if set(item) != {"id", "kind", "field", "values"}:
                _err("NF-RTY-001", "enum 约束只允许 id/kind/field/values", path=base)
            vals = item.get("values")
            if not isinstance(vals, list) or not (1 <= len(vals) <= 50):
                _err("NF-RTY-001", "enum.values 必须是 1..50 项的数组", path=base + ".values")
            for v in vals:
                if not (v is None or isinstance(v, (bool, int, str))):
                    _err("NF-RTY-001", "enum.values 项只允许 null/bool/int/string", path=base + ".values")
                if isinstance(v, str) and len(v) > 200:
                    _err("NF-RTY-001", "enum.values 字符串 <=200 字符", path=base + ".values")
            _canon_value(vals, "enum.values", base + ".values")
            row["values"] = copy.deepcopy(vals)
        out.append(row)
    return out


# --------------------------------------------------------------------------- candidate validation (schema + constraints)

def _safe_json(value: Any) -> Any:
    try:
        canonical_bytes(value)
        return value
    except CanonicalError:
        return str(value)[:300]


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _hint_for(rule: str, path: str, expected: Any, actual: Any) -> str:
    if rule == "type":
        return "字段 " + path + " 应为 " + str(expected) + " 类型，实际为 " + _type_name(actual)
    if rule == "maxLength":
        return "缩短 " + path + " 到不超过 " + str(expected) + " 个字符（当前 " + str(actual) + "）"
    if rule == "minLength":
        return "补足 " + path + " 到至少 " + str(expected) + " 个字符（当前 " + str(actual) + "）"
    if rule == "minimum" or rule == "exclusiveMinimum":
        return "调大 " + path + " 以满足下界 " + str(expected)
    if rule == "maximum" or rule == "exclusiveMaximum":
        return "调小 " + path + " 以满足上界 " + str(expected)
    if rule == "pattern":
        return "让 " + path + " 匹配正则 " + str(expected)
    if rule == "enum":
        return "让 " + path + " 取枚举值之一 " + str(expected)[:200]
    if rule == "minItems":
        return "为 " + path + " 至少提供 " + str(expected) + " 项（当前 " + str(actual) + "）"
    if rule == "maxItems":
        return "把 " + path + " 减到至多 " + str(expected) + " 项（当前 " + str(actual) + "）"
    if rule == "uniqueItems":
        return "去掉 " + path + " 中的重复项"
    if rule == "additionalProperties":
        return "删除 " + path + " 这个未声明字段（允许字段见 expected）"
    if rule == "required":
        return "补上必填字段 " + path
    return "按 schema 约束修正 " + path + "（expected=" + str(expected)[:120] + "）"


def _schema_issue_rows(schema: Any, candidate: Any) -> list[dict]:
    validator = Draft202012Validator(schema)
    out: list[dict] = []
    for err in validator.iter_errors(candidate):
        rule = str(err.validator) if err.validator else "schema"
        parts = list(err.absolute_path)
        msg = str(err.message)[:MAX_MESSAGE]
        if rule == "required":
            inst = err.instance
            missing = [k for k in err.validator_value if isinstance(inst, dict) and k not in inst]
            m = re.match(r"^'(.+)' is a required property$", str(err.message))
            if m and m.group(1) in missing:
                missing = [m.group(1)]
            if not missing:
                missing = ["?"]
            for key in missing:
                p = parts + [key]
                hint = _hint_for("required", _ptr(p), True, None)
                out.append({"rule": "required", "path": _ptr(p), "expected": True, "actual": None,
                            "message": "'" + str(key) + "' is a required property", "hint": hint})
            continue
        if rule == "additionalProperties":
            inst = err.instance if isinstance(err.instance, dict) else {}
            declared = err.schema.get("properties", {}) if isinstance(err.schema, dict) else {}
            allowed = sorted(declared) if isinstance(declared, dict) else []
            extras = sorted(k for k in inst if allowed and k not in allowed)
            if not extras:
                extras = ["?"]
            for key in extras:
                p = parts + [key]
                out.append({"rule": "additionalProperties", "path": _ptr(p), "expected": allowed, "actual": key,
                            "message": "Additional properties are not allowed ('" + str(key) + "' was unexpected)",
                            "hint": _hint_for("additionalProperties", _ptr(p), allowed, key)})
            continue
        actual = err.instance
        expected = err.validator_value
        if rule in ("maxLength", "minLength") and isinstance(actual, str):
            actual = len(actual)
        elif rule in ("maxItems", "minItems", "uniqueItems") and isinstance(actual, list):
            actual = len(actual)
        actual = _safe_json(actual)
        expected = _safe_json(expected)
        path = _ptr(parts)
        out.append({"rule": rule, "path": path, "expected": expected, "actual": actual, "message": msg,
                    "hint": _hint_for(rule, path, expected, actual)})
    out.sort(key=lambda it: (it["path"], it["rule"], it["message"],
                             json.dumps(it["expected"], ensure_ascii=False, sort_keys=True),
                             json.dumps(it["actual"], ensure_ascii=False, sort_keys=True)))
    return out


def _field_value(candidate: Any, ptr: str) -> tuple[bool, Any]:
    tokens = _ptr_tokens(ptr)
    if tokens is None:
        return False, None
    cur = candidate
    for tok in tokens:
        if isinstance(cur, dict):
            if tok not in cur:
                return False, None
            cur = cur[tok]
        elif isinstance(cur, list):
            if not re.fullmatch(r"0|[1-9][0-9]*", tok) or int(tok) >= len(cur):
                return False, None
            cur = cur[int(tok)]
        else:
            return False, None
    return True, cur


def _constraint_issue(row: dict, path: str, expected: Any, actual: Any, message: str, hint: str, *, include_limit: bool = False) -> dict:
    issue: dict = {"rule": row["kind"], "path": path, "expected": expected, "actual": actual,
                   "message": message[:MAX_MESSAGE], "hint": hint[:MAX_HINT], "constraint_id": row["id"],
                   "feedback": row["id"] + ": " + hint[:MAX_HINT]}
    if include_limit:
        issue["limit"] = row["limit"]
    return issue


def _constraint_issue_rows(constraints: list[dict], candidate: Any) -> list[dict]:
    out: list[dict] = []
    for row in constraints:
        kind = row["kind"]
        cid = row["id"]
        ptr = row["field"]
        present, val = _field_value(candidate, ptr)
        if kind == "required_field":
            bad = (not present) or val is None or (isinstance(val, str) and not val.strip()) or (isinstance(val, (list, dict)) and len(val) == 0)
            if bad:
                hint = "必填字段 " + ptr + " 缺失或为空；请提供非空值"
                msg = "必填约束 " + cid + " 未满足：字段 " + ptr + " 缺失或为空"
                out.append(_constraint_issue(row, ptr, "present", val if present else None, msg, hint))
            continue
        if kind in LENGTH_KINDS:
            lim = row["limit"]
            if not present or not isinstance(val, str):
                hint = "字段 " + ptr + " 应为字符串，才能检查 " + cid + "（" + kind + " <=/>= " + str(lim) + "）"
                msg = "约束 " + cid + " 未满足：" + ptr + " 不是可计数的字符串"
                out.append(_constraint_issue(row, ptr, lim, val if present else None, msg, hint, include_limit=True))
                continue
            if kind in ("max_chars", "min_chars"):
                actual: Any = len(val)
                unit = "字符"
            else:
                actual = len(val.split())
                unit = "词"
            bad = actual > lim if kind.startswith("max_") else actual < lim
            if bad:
                bound = "不超过" if kind.startswith("max_") else "至少"
                hint = "把 " + ptr + " 缩/补到" + bound + " " + str(lim) + " 个" + unit + "（当前 " + str(actual) + "）"
                msg = "约束 " + cid + "（" + kind + "）未满足：" + ptr + " 当前 " + str(actual) + " 个" + unit + "，" + bound + " " + str(lim)
                out.append(_constraint_issue(row, ptr, lim, actual, msg, hint, include_limit=True))
            continue
        if kind == "pattern":
            pat = row["pattern"]
            if not present or not isinstance(val, str) or re.search(pat, val) is None:
                hint = "让 " + ptr + " 匹配正则 " + pat + "（当前 " + repr(val)[:120] + "）"
                msg = "约束 " + cid + "（pattern）未满足：" + ptr + " 不匹配 " + pat
                out.append(_constraint_issue(row, ptr, pat, val if present else None, msg, hint))
            continue
        if kind == "enum":
            vals = row["values"]
            if not present or val not in vals:
                hint = "让 " + ptr + " 取枚举值之一 " + json.dumps(vals, ensure_ascii=False, sort_keys=True)[:200]
                msg = "约束 " + cid + "（enum）未满足：" + ptr + " 不在允许枚举内"
                out.append(_constraint_issue(row, ptr, vals, val if present else None, msg, hint))
            continue
    return out


def validate_candidate(schema: Any, constraints: list[dict], candidate: Any) -> tuple[str, list[dict]]:
    """校验候选：先 JSON Schema（Draft 2020-12），仅 schema 通过后才检查 constraints。返回 (invalid|valid, issues)。"""
    schema_issues = _schema_issue_rows(schema, candidate)
    if schema_issues:
        return "invalid", schema_issues[:MAX_ISSUES]
    constraint_issues = _constraint_issue_rows(constraints, candidate)
    if constraint_issues:
        return "invalid", constraint_issues[:MAX_ISSUES]
    return "valid", []


def _short_json(value: Any, limit: int = 120) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):  # pragma: no cover
        text = str(value)
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text


def render_feedback(issues: list[dict]) -> str:
    """由 issues 确定性生成给下一次重试的可读反馈（verify 会复算比对 feedback_text）。"""
    lines = ["候选校验未通过（" + str(len(issues)) + " 个问题），请按以下反馈修正后重试："]
    for i, it in enumerate(issues, 1):
        line = str(i) + ". [" + str(it.get("rule")) + "] " + str(it.get("path"))
        if it.get("constraint_id"):
            line += " (constraint=" + str(it.get("constraint_id")) + ")"
        line += "：" + str(it.get("message"))
        line += "（expected=" + _short_json(it.get("expected")) + "，actual=" + _short_json(it.get("actual")) + "）"
        lines.append(line)
        hint = it.get("hint")
        if isinstance(hint, str) and hint:
            lines.append("   建议：" + hint)
    text = chr(10).join(lines)
    if len(text) > MAX_FEEDBACK:
        text = text[: MAX_FEEDBACK - 3] + "..."
    return text


# --------------------------------------------------------------------------- ids / target / storage

def run_id_for(task_ref: str | None, schema_id: str, schema_digest: str, constraints: list[dict], max_attempts: int) -> str:
    seed = {"task_ref": task_ref if task_ref is not None else None, "schema_id": schema_id,
            "schema_digest": schema_digest, "constraints": constraints, "max_attempts": max_attempts}
    return "rty_" + digest(seed)[:16]


def _build_target(schema_id: Any, schema: Any, constraints: Any) -> dict:
    sid = _text(schema_id, "schema_id", max_len=MAX_SCHEMA_ID, path="$.schema_id")
    if not isinstance(schema, (dict, bool)):
        _err("NF-RTY-001", "目标 JSON Schema 必须是对象或布尔", path="$.schema")
    schema_c = _canon_value(schema, "目标 JSON Schema", "$.schema")
    try:
        Draft202012Validator.check_schema(schema_c)
    except schema_error() as exc:
        _err("NF-RTY-001", "目标 JSON Schema 不合法：" + str(exc.message)[:300], path="$.schema")
    cs = normalize_constraints(constraints)
    return {"schema_id": sid, "schema_digest": digest(schema_c), "schema": schema_c, "constraints": cs}


def _run_ref_path(root: Path, ref: Any) -> Path:
    s = str(ref or "").strip()
    if RUN_ID_RE.fullmatch(s):
        return root / RUNS_DIR / (s + ".json")
    p = Path(s).expanduser()
    if not p.is_absolute():
        cand = root / s
        if cand.is_file():
            p = cand
    return p.resolve()


def _rel_inside(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def _load_run(root: Path, target: Any) -> tuple[Path, Any, str]:
    p = _run_ref_path(root, target)
    if not p.is_file():
        _err("NF-RTY-002", "重试运行不存在或不是普通文件：" + str(p) + "（可用 nf ai-retry list 查看已有运行）", path=str(target))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-RTY-002", "重试运行不可读：" + str(p) + ": " + str(exc), path=str(target))
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-RTY-002", "重试运行不是合法严格 JSON（可能被改/坏文件）：" + str(exc), path=str(target))
    rel = _rel_inside(root, p) or str(p)
    return p, doc, rel


def _save_checked(root: Path, path: Path, doc: dict, what: str) -> None:
    try:
        write_json_atomic(path, doc, canonical=True)
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-RTY-003", "写入 " + what + " 失败：" + str(exc), path=str(path))
    if raw != canonical_bytes(doc):  # pragma: no cover
        _err("NF-RTY-003", what + " 写入后字节/canonical 自检不符：" + str(path), path=str(path))


def _seal(doc: dict) -> dict:
    doc["run_digest"] = digest({k: v for k, v in doc.items() if k != "run_digest"})
    issues = _run_schema_issues(doc)
    if issues:  # pragma: no cover - engine guard
        _err("NF-RTY-001", "run 自检 closed schema 失败：" + issues[0]["path"] + " " + issues[0]["reason"], path=issues[0]["path"])
    return doc


# --------------------------------------------------------------------------- verify

def _zero_summary() -> dict:
    return {"attempts": 0, "invalid": 0, "valid": 0}


def _summary_of(doc: Any) -> dict:
    s = _zero_summary()
    if isinstance(doc, dict) and isinstance(doc.get("attempts"), list):
        for at in doc["attempts"]:
            if not isinstance(at, dict):
                continue
            s["attempts"] += 1
            if at.get("status") in ATTEMPT_STATUSES:
                s[at["status"]] += 1
    return s


def _finish_report(doc: Any, run_path: str, issues: list[dict], checks: dict, counts: dict, summary: dict) -> dict:
    hard = [i for i in issues if i["code"] not in STALE_CODES]
    stale = [i for i in issues if i["code"] in STALE_CODES]
    state = "invalid" if hard else ("stale" if stale else "valid")
    rep: dict = {
        "schema": VERIFY_SCHEMA,
        "run_path": run_path,
        "run_id": doc.get("id") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else "",
        "run_digest": doc.get("run_digest") if isinstance(doc, dict) and isinstance(doc.get("run_digest"), str) else "",
        "state": state,
        "valid": state == "valid",
        "stale": state == "stale",
        "summary": summary,
        "counts": counts,
        "checks": checks,
        "issues": issues,
    }
    rep["verify_digest"] = digest(rep)
    return rep


def _verify_run(root: Path, doc: Any, run_path: str, expect_digest: str | None = None) -> dict:
    """只读复算（不抛）：closed schema/run_digest/run_id/target/attempts/feedback/state/expect。"""
    issues: list[dict] = []
    checks: dict[str, bool] = {k: False for k in CHECK_KEYS}
    checks["expected_digest"] = True
    counts = {"attempts": 0, "invalid": 0, "valid": 0, "issues": 0}
    summary = _zero_summary()
    if not isinstance(doc, dict):
        issues.append({"code": "schema_invalid", "path": "$", "reason": "run 不是 JSON 对象"})
        return _finish_report(doc, run_path, issues, checks, counts, summary)
    summary = _summary_of(doc)
    schema_issues = _run_schema_issues(doc)
    checks["schema"] = not schema_issues
    if schema_issues:
        issues.extend(schema_issues)
        return _finish_report(doc, run_path, issues, checks, counts, summary)
    target = doc["target"]
    attempts: list[dict] = doc["attempts"]
    counts["attempts"] = len(attempts)
    counts["invalid"] = sum(1 for a in attempts if a["status"] == "invalid")
    counts["valid"] = sum(1 for a in attempts if a["status"] == "valid")
    counts["issues"] = sum(len(a["issues"]) for a in attempts)

    # run_digest
    try:
        want = digest({k: v for k, v in doc.items() if k != "run_digest"})
        checks["run_digest"] = want == doc["run_digest"]
    except CanonicalError as exc:
        issues.append({"code": "run_not_canonical", "path": "$", "reason": "run 不可 canonical：" + str(exc)[:200]})
    if not checks["run_digest"]:
        issues.append({"code": "run_digest_mismatch", "path": "$.run_digest", "reason": "run_digest 复算不符：run/target/attempts/policy/feedback 任一字段被改"})

    # run id（确定性种子：task_ref/schema_id/schema_digest/constraints/max_attempts）
    try:
        want_id = run_id_for(doc["task_ref"], target["schema_id"], target["schema_digest"], target["constraints"], doc["policy"]["max_attempts"])
    except CanonicalError:
        want_id = None
    checks["run_id"] = want_id is not None and want_id == doc["id"]
    if not checks["run_id"]:
        issues.append({"code": "run_id_mismatch", "path": "$.id", "reason": "run id 与 task_ref/schema_id/schema_digest/constraints/max_attempts 的确定性种子复算不符"})

    # target
    target_ok = True
    try:
        sd_ok = digest(target["schema"]) == target["schema_digest"]
    except CanonicalError:
        sd_ok = False
    if not sd_ok:
        target_ok = False
        issues.append({"code": "target_schema_digest_mismatch", "path": "$.target.schema_digest", "reason": "target.schema_digest 与嵌入 target.schema 的 canonical digest 不符（目标 schema 被改）"})
    try:
        Draft202012Validator.check_schema(target["schema"])
    except schema_error() as exc:
        target_ok = False
        issues.append({"code": "target_schema_invalid", "path": "$.target.schema", "reason": "嵌入的目标 JSON Schema 不合法：" + str(exc.message)[:240]})
    try:
        norm = normalize_constraints(target["constraints"])
        if norm != target["constraints"]:
            target_ok = False
            issues.append({"code": "target_constraints_invalid", "path": "$.target.constraints", "reason": "target.constraints 不是规范化形式（字段/limit/pattern/values 被改或顺序异常）"})
    except AppError as exc:
        target_ok = False
        issues.append({"code": "target_constraints_invalid", "path": "$.target.constraints", "reason": "target.constraints 非法：" + str(exc.message)[:240]})
    checks["target"] = target_ok

    # attempts 逐条重新校验候选（schema + constraints）并比对记录
    attempts_ok = True
    feedback_ok = True
    seen_valid = False
    for i, at in enumerate(attempts):
        ap = "$.attempts[" + str(i) + "]"
        if at["seq"] != i + 1:
            attempts_ok = False
            issues.append({"code": "attempt_seq_mismatch", "path": ap + ".seq", "reason": "attempt.seq 必须从 1 连续递增，实际 " + str(at["seq"])})
        try:
            od_ok = digest(at["candidate"]) == at["output_digest"]
        except CanonicalError:
            od_ok = False
        if not od_ok:
            attempts_ok = False
            issues.append({"code": "attempt_output_digest_mismatch", "path": ap + ".output_digest", "reason": "output_digest 与 candidate 的 canonical digest 不符（candidate 被改）"})
        try:
            want_status, want_issues = validate_candidate(target["schema"], target["constraints"], at["candidate"])
        except Exception as exc:  # pragma: no cover - defensive
            want_status, want_issues = "invalid", []
            attempts_ok = False
            issues.append({"code": "attempt_revalidation_failed", "path": ap, "reason": "重新校验候选失败：" + str(exc)[:200]})
        if at["status"] != want_status:
            attempts_ok = False
            issues.append({"code": "attempt_status_mismatch", "path": ap + ".status", "reason": "attempt.status=" + str(at["status"]) + " 与按 target 重新校验候选得到的 " + str(want_status) + " 不符（不能把不合规标通过）"})
        if at["issues"] != want_issues:
            attempts_ok = False
            issues.append({"code": "attempt_issues_mismatch", "path": ap + ".issues", "reason": "attempt.issues 与按 target 重新校验候选得到的确定性 issues 不符（issues 被改/删/增）"})
        if seen_valid:
            attempts_ok = False
            issues.append({"code": "attempt_after_valid", "path": ap, "reason": "valid 之后不得再有 attempt（valid 即停）"})
        if want_status == "invalid":
            want_fb = render_feedback(want_issues)
            if at.get("feedback_text") != want_fb:
                feedback_ok = False
                issues.append({"code": "feedback_mismatch", "path": ap + ".feedback_text", "reason": "feedback_text 与由重新校验 issues 确定性生成的反馈不符（feedback 被改）"})
        else:
            if "feedback_text" in at:
                feedback_ok = False
                issues.append({"code": "feedback_mismatch", "path": ap + ".feedback_text", "reason": "valid attempt 不得带 feedback_text"})
            seen_valid = True
        if at["status"] == "invalid" and "feedback_text" not in at:  # pragma: no cover - schema 已拦
            feedback_ok = False
    checks["attempts"] = attempts_ok
    checks["feedback"] = feedback_ok

    # state / counts / next_action / stop_reason / needs_human
    state_ok = True
    n = len(attempts)
    mx = doc["max_attempts"]
    pol = doc["policy"]["max_attempts"]
    if doc["attempt_count"] != n:
        state_ok = False
        issues.append({"code": "attempt_count_mismatch", "path": "$.attempt_count", "reason": "attempt_count 必须等于 attempts 数量（" + str(n) + "），实际 " + str(doc["attempt_count"])})
    if mx != pol:
        state_ok = False
        issues.append({"code": "max_attempts_mismatch", "path": "$.max_attempts", "reason": "顶层 max_attempts 必须等于 policy.max_attempts"})
    if n > mx:
        state_ok = False
        issues.append({"code": "attempts_exceed_max", "path": "$.attempts", "reason": "attempts 数量 " + str(n) + " 超过 max_attempts " + str(mx) + "（超过上限的尝试非法）"})
    last_at = attempts[-1]["at"] if attempts else doc["created_at"]
    if doc["updated_at"] != last_at:
        state_ok = False
        issues.append({"code": "updated_at_mismatch", "path": "$.updated_at", "reason": "updated_at 必须等于末次 attempt.at（无 attempt 则 created_at）"})
    st = doc["status"]
    if st == "running":
        want_next = "submit" if n == 0 else "retry_with_feedback"
        if doc["needs_human"] is not False:
            state_ok = False
            issues.append({"code": "state_mismatch", "path": "$.needs_human", "reason": "running 时 needs_human 必须为 false"})
        if doc["stop_reason"] is not None:
            state_ok = False
            issues.append({"code": "state_mismatch", "path": "$.stop_reason", "reason": "running 时 stop_reason 必须为 null"})
        if n >= mx:
            state_ok = False
            issues.append({"code": "state_mismatch", "path": "$.status", "reason": "attempts 已达 max_attempts，status 不得仍为 running（应 exhausted/needs_human）"})
        if any(a["status"] == "valid" for a in attempts):
            state_ok = False
            issues.append({"code": "state_mismatch", "path": "$.status", "reason": "已存在 valid attempt，status 不得仍为 running（应 succeeded 停止）"})
        if doc["next_action"] != want_next:
            state_ok = False
            issues.append({"code": "next_action_mismatch", "path": "$.next_action", "reason": "running 且 attempt_count=" + str(n) + " 时 next_action 必须为 " + want_next})
    elif st == "succeeded":
        if doc["needs_human"] is not False:
            state_ok = False
            issues.append({"code": "state_mismatch", "path": "$.needs_human", "reason": "succeeded 时 needs_human 必须为 false"})
        if doc["stop_reason"] != "valid_candidate":
            state_ok = False
            issues.append({"code": "state_mismatch", "path": "$.stop_reason", "reason": "succeeded 时 stop_reason 必须为 valid_candidate"})
        if doc["next_action"] != "stop":
            state_ok = False
            issues.append({"code": "next_action_mismatch", "path": "$.next_action", "reason": "succeeded 时 next_action 必须为 stop"})
        if n < 1 or attempts[-1]["status"] != "valid":
            state_ok = False
            issues.append({"code": "state_mismatch", "path": "$.status", "reason": "succeeded 时末尾 attempt 必须为 valid"})
        if any(a["status"] == "valid" for a in attempts[:-1]):
            state_ok = False
            issues.append({"code": "state_mismatch", "path": "$.status", "reason": "succeeded 时仅末尾 attempt 可为 valid（valid 即停）"})
        if n > mx:
            state_ok = False
    else:  # exhausted
        if doc["needs_human"] is not True:
            state_ok = False
            issues.append({"code": "state_mismatch", "path": "$.needs_human", "reason": "exhausted 时 needs_human 必须为 true（转人工）"})
        if doc["stop_reason"] != "max_attempts_reached":
            state_ok = False
            issues.append({"code": "state_mismatch", "path": "$.stop_reason", "reason": "exhausted 时 stop_reason 必须为 max_attempts_reached"})
        if doc["next_action"] != "human_review":
            state_ok = False
            issues.append({"code": "next_action_mismatch", "path": "$.next_action", "reason": "exhausted 时 next_action 必须为 human_review"})
        if n != mx:
            state_ok = False
            issues.append({"code": "state_mismatch", "path": "$.status", "reason": "exhausted 必须恰好用满 max_attempts 次（" + str(mx) + "），实际 " + str(n)})
        if any(a["status"] == "valid" for a in attempts):
            state_ok = False
            issues.append({"code": "state_mismatch", "path": "$.status", "reason": "存在 valid attempt 时不得为 exhausted"})
    checks["state"] = state_ok

    if expect_digest is not None:
        exp_ok = doc["run_digest"] == expect_digest
        checks["expected_digest"] = exp_ok
        if not exp_ok:
            issues.append({"code": "expected_digest_mismatch", "path": "$.run_digest", "reason": "调用方 --expect-digest 与当前存储 run_digest 不一致（stale：读到的是旧版本，run 已被 submit/run 推进）"})
    return _finish_report(doc, run_path, issues, checks, counts, summary)


# --------------------------------------------------------------------------- render

def _issue_line(it: dict) -> str:
    line = "[" + str(it.get("rule")) + "] " + str(it.get("path"))
    if it.get("constraint_id"):
        line += " (constraint=" + str(it.get("constraint_id")) + ")"
    line += " expected=" + _short_json(it.get("expected"), 60) + " actual=" + _short_json(it.get("actual"), 60)
    line += " · " + str(it.get("message"))[:240]
    if it.get("hint"):
        line += " · 建议：" + str(it.get("hint"))[:200]
    return line


def _attempt_line(at: dict, *, full: bool = True) -> str:
    line = "  #" + str(at.get("seq")) + " [" + str(at.get("status")) + "] output=" + str(at.get("output_digest", ""))[:16] + " @" + str(at.get("at"))
    issues = at.get("issues") or []
    if at.get("status") == "invalid":
        line += " · 原因=" + str(len(issues)) + " 条"
        for it in issues[: (3 if full else 1)]:
            line += chr(10) + "      - " + _issue_line(it)
        if full and len(issues) > 3:
            line += chr(10) + "      - … 其余 " + str(len(issues) - 3) + " 条见 run JSON/feedback_text"
        if full and at.get("feedback_text"):
            line += chr(10) + "      feedback_text: " + str(at["feedback_text"]).split(chr(10))[0]
    return line


def render_operation(res: dict) -> str:
    run = res.get("run") or {}
    verb = "already（幂等未重写）" if res.get("already") else "已写入"
    lines = [
        "重试运行 " + str(res.get("run_id")) + " · " + str(res.get("action")) + " " + verb + " · " + str(res.get("run_path")),
        "任务 task_ref=" + str(run.get("task_ref")) + " · 状态 " + str(run.get("status")) + " · 尝试 attempts " + str(run.get("attempt_count")) + "/" + str(run.get("max_attempts"))
        + " · next_action=" + str(run.get("next_action")) + " · needs_human=" + ("true" if run.get("needs_human") else "false")
        + " · stop_reason=" + str(run.get("stop_reason")) + " · digest=" + str(res.get("run_digest", ""))[:16],
    ]
    if res.get("action") == "run":
        lines.append("本次自动消费候选 " + str(res.get("consumed", 0)) + " 个 · 新增 attempt " + str(res.get("attempts_added", 0)) + " 个 · 未消费 " + str(res.get("unused_candidates", 0)) + " 个（停止/上限后不再调用）")
    at = res.get("attempt")
    if isinstance(at, dict):
        lines.append("本次 attempt：" + _attempt_line(at).strip())
    run_d = run
    if run_d.get("status") == "running":
        lines.append("下一步：" + ("submit 首个候选" if run_d.get("attempt_count") == 0 else "带 feedback 重试（submit 或 run 下一个候选）") + "；剩余 " + str(int(run_d.get("max_attempts", 0)) - int(run_d.get("attempt_count", 0))) + " 次机会")
    elif run_d.get("status") == "succeeded":
        lines.append("下一步：停止（候选通过，不再重试）")
    else:
        lines.append("下一步：转人工（已达 max_attempts=" + str(run_d.get("max_attempts")) + " 仍失败，不再自动调用）")
    return chr(10).join(lines)


def render_show(show_doc: dict) -> str:
    lines = [
        "重试运行 " + str(show_doc.get("run_id") or "") + " · state=" + str(show_doc.get("state") or "") + " · 状态 " + str(show_doc.get("status") or "")
        + " · 尝试 " + str(show_doc.get("attempt_count")) + "/" + str(show_doc.get("max_attempts")),
        "task_ref=" + str(show_doc.get("task_ref")) + " · next_action=" + str(show_doc.get("next_action")) + " · needs_human=" + ("true" if show_doc.get("needs_human") else "false") + " · stop_reason=" + str(show_doc.get("stop_reason")) + " · digest=" + str(show_doc.get("run_digest") or "")[:16],
    ]
    for at in show_doc.get("attempts") or []:
        if isinstance(at, dict):
            lines.append(_attempt_line(at))
    if not show_doc.get("attempts"):
        lines.append("（尚无 attempt：等待首个候选 submit）")
    issues = show_doc.get("issues") or []
    if issues:
        lines.append("完整性问题 " + str(len(issues)) + " 条：")
        for it in issues[:20]:
            lines.append("  - " + str(it.get("code")) + " @ " + str(it.get("path")) + " " + str(it.get("reason")))
    return chr(10).join(lines)


def render_list(res: dict) -> str:
    lines = ["重试运行列表 · count=" + str(res.get("count", 0)) + " · root=" + str(res.get("root"))]
    for r in res.get("runs") or []:
        s = r.get("summary") or {}
        tail = (" · error=" + str(r.get("error"))) if r.get("error") else ""
        lines.append("- " + str(r.get("run_id")) + " [" + str(r.get("state")) + "] status=" + str(r.get("status"))
                     + " attempts=" + str(r.get("attempt_count")) + "/" + str(r.get("max_attempts")) + " invalid=" + str(s.get("invalid", 0)) + " valid=" + str(s.get("valid", 0))
                     + " next_action=" + str(r.get("next_action")) + " needs_human=" + ("true" if r.get("needs_human") else "false")
                     + " issues=" + str(r.get("issues_count", 0)) + tail)
    if not res.get("runs"):
        lines.append("（空：尚无 ai-retry-runs/*.json）")
    return chr(10).join(lines)


def render_verify(res: dict) -> str:
    s = res.get("summary") or _zero_summary()
    lines = [
        "重试运行 verify " + str(res.get("run_path") or "") + " · state=" + str(res.get("state")) + " · valid=" + ("true" if res.get("valid") else "false"),
        "summary: attempts=%d invalid=%d valid=%d" % (s.get("attempts", 0), s.get("invalid", 0), s.get("valid", 0)),
        "checks: " + ", ".join(k + "=" + ("ok" if v else "fail") for k, v in (res.get("checks") or {}).items()),
        "counts: attempts=%d invalid=%d valid=%d issues=%d" % (res.get("counts", {}).get("attempts", 0), res.get("counts", {}).get("invalid", 0), res.get("counts", {}).get("valid", 0), res.get("counts", {}).get("issues", 0)),
    ]
    issues = res.get("issues") or []
    if issues:
        lines.append("issues " + str(len(issues)) + " 条：")
        for it in issues[:30]:
            lines.append("  - " + str(it.get("code")) + " @ " + str(it.get("path")) + " " + str(it.get("reason")))
    else:
        lines.append("schema/run_digest/run_id/target/attempts/feedback/状态机全部一致。")
    return chr(10).join(lines)


# --------------------------------------------------------------------------- mutation context / op

def _mutation_context(root: Any, target: Any, expect_digest: str | None = None) -> tuple[Path, Path, str, dict, dict]:
    root = Path(root).resolve()
    p, doc, rel = _load_run(root, target)
    rep = _verify_run(root, doc, rel, expect_digest=expect_digest)
    if rep["state"] == "invalid":
        first = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "integrity fail"}
        _err("NF-RTY-003", "重试运行完整性校验失败，拒绝写入：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:300], path=str(first.get("path")), result=rep)
    if rep["state"] == "stale":
        first = rep["issues"][0] if rep["issues"] else {"code": "expected_digest_mismatch", "path": "$.run_digest", "reason": "stale"}
        _err("NF-RTY-004", "重试运行已 stale（--expect-digest 与当前存储 run_digest 不一致，读到的是旧版本），拒绝写入：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:300], path=str(first.get("path")), result=rep)
    return root, p, rel, doc, rep


def _op(action: str, written: bool, already: bool, doc: dict, rel: str, attempt: dict | None, attempts_added: int, consumed: int, unused: int) -> dict:
    res: dict = {
        "schema": OPERATION_SCHEMA,
        "action": action,
        "written": written,
        "already": already,
        "run_path": rel,
        "run_id": doc["id"],
        "run_digest": doc["run_digest"],
        "run": doc,
        "attempt": attempt,
        "attempts_added": attempts_added,
        "consumed": consumed,
        "unused_candidates": unused,
        "next_action": doc["next_action"],
        "human": "",
    }
    res["human"] = render_operation(res)
    return res


# --------------------------------------------------------------------------- state helpers

def _guard_running(doc: dict) -> None:
    if doc["status"] == "succeeded":
        _err("NF-RTY-005", "重试运行已 succeeded（候选已通过，valid 即停），拒绝继续 submit/run：不再增加 attempt", path="$.status")
    if doc["status"] == "exhausted":
        _err("NF-RTY-005", "重试运行已 exhausted/needs_human（max_attempts=" + str(doc["max_attempts"]) + " 已用尽），拒绝继续 submit/run：不再自动调用，需人工处理", path="$.status")
    if doc["attempt_count"] >= doc["max_attempts"]:  # pragma: no cover - verify guarantees exhausted
        _err("NF-RTY-005", "attempt_count 已达 max_attempts，拒绝继续尝试", path="$.attempt_count")


def _make_attempt(doc: dict, candidate: Any, at_s: str) -> dict:
    cand = _canon_value(candidate, "候选", "$.candidate")
    status, issues = validate_candidate(doc["target"]["schema"], doc["target"]["constraints"], cand)
    attempt: dict = {"seq": len(doc["attempts"]) + 1, "status": status, "candidate": cand,
                     "output_digest": digest(cand), "issues": issues}
    if status == "invalid":
        attempt["feedback_text"] = render_feedback(issues)
    attempt["at"] = at_s
    return attempt


def _refresh_state(doc: dict, at_s: str) -> None:
    attempts = doc["attempts"]
    n = len(attempts)
    doc["attempt_count"] = n
    doc["updated_at"] = at_s
    last = attempts[-1]
    if last["status"] == "valid":
        doc["status"] = "succeeded"
        doc["needs_human"] = False
        doc["stop_reason"] = "valid_candidate"
        doc["next_action"] = "stop"
    elif n >= doc["max_attempts"]:
        doc["status"] = "exhausted"
        doc["needs_human"] = True
        doc["stop_reason"] = "max_attempts_reached"
        doc["next_action"] = "human_review"
    else:
        doc["status"] = "running"
        doc["needs_human"] = False
        doc["stop_reason"] = None
        doc["next_action"] = "retry_with_feedback" if n > 0 else "submit"


# --------------------------------------------------------------------------- start / submit / run

def start(root: Path, schema_id: Any, schema: Any, constraints: Any = None, *, task_ref: Any = None,
          max_attempts: Any = DEFAULT_ATTEMPTS, at: str | None = None) -> dict:
    """登记重试运行（目标 schema+约束+max_attempts）；同种子已存在 valid -> 幂等 already。"""
    root = Path(root).resolve()
    at_s = _at(at)
    tref = _task_ref(task_ref)
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not (1 <= max_attempts <= MAX_ATTEMPTS):
        _err("NF-RTY-001", "--max-attempts 必须是 1.." + str(MAX_ATTEMPTS) + " 的整数，实际：" + repr(max_attempts), path="$.max_attempts")
    target = _build_target(schema_id, schema, constraints)
    rid = run_id_for(tref, target["schema_id"], target["schema_digest"], target["constraints"], max_attempts)
    rel = RUNS_DIR + "/" + rid + ".json"
    path = root / rel
    if path.is_file():
        _r, _p, rel2, doc, _rep = _mutation_context(root, rid)
        return _op("start", False, True, doc, rel2, None, 0, 0, 0)
    doc: dict = {
        "schema": RUN_SCHEMA,
        "id": rid,
        "task_ref": tref,
        "target": target,
        "policy": {"max_attempts": max_attempts},
        "status": "running",
        "needs_human": False,
        "attempts": [],
        "attempt_count": 0,
        "max_attempts": max_attempts,
        "next_action": "submit",
        "stop_reason": None,
        "created_at": at_s,
        "updated_at": at_s,
        "run_digest": "",
    }
    _seal(doc)
    _save_checked(root, path, doc, "ai retry run")
    return _op("start", True, False, doc, rel, None, 0, 0, 0)


def submit(root: Path, run_ref: Any, candidate: Any, *, at: str | None = None, expect_digest: str | None = None) -> dict:
    """提交一个候选：校验 -> 追加 attempt（invalid 带 feedback / valid 即停 / 到上限 exhausted/needs_human）。"""
    exp = _norm_expect(expect_digest)
    root2, p, rel, doc, _rep = _mutation_context(root, run_ref, exp)
    at_s = _at(at)
    _guard_running(doc)
    attempt = _make_attempt(doc, candidate, at_s)
    doc["attempts"].append(attempt)
    _refresh_state(doc, at_s)
    _seal(doc)
    _save_checked(root2, p, doc, "ai retry run")
    return _op("submit", True, False, doc, rel, attempt, 1, 1, 0)


def run(root: Path, run_ref: Any, candidates: list[Any], *, at: str | None = None, expect_digest: str | None = None) -> dict:
    """自动顺序消费候选序列：逐次校验并按 feedback 循环直到 valid 或耗尽上限；上限后绝不再消费。"""
    exp = _norm_expect(expect_digest)
    root2, p, rel, doc, _rep = _mutation_context(root, run_ref, exp)
    at_s = _at(at)
    _guard_running(doc)
    if not isinstance(candidates, list) or not candidates:
        _err("NF-RTY-001", "run 需要至少 1 个候选（--candidates FILE... 或 --candidates-file SEQ）", path="$.candidates")
    clean = [_canon_value(c, "候选[" + str(i) + "]", "$.candidates[" + str(i) + "]") for i, c in enumerate(candidates)]
    added = 0
    consumed = 0
    last: dict | None = None
    for cand in clean:
        if doc["status"] != "running" or doc["attempt_count"] >= doc["max_attempts"]:
            break
        attempt = _make_attempt(doc, cand, at_s)
        doc["attempts"].append(attempt)
        _refresh_state(doc, at_s)
        added += 1
        consumed += 1
        last = attempt
    unused = len(clean) - consumed
    _seal(doc)
    _save_checked(root2, p, doc, "ai retry run")
    return _op("run", True, False, doc, rel, last, added, consumed, unused)


# --------------------------------------------------------------------------- read ops: show / list / verify

def show(root: Path, target: Any) -> dict:
    root = Path(root).resolve()
    _p, doc, rel = _load_run(root, target)
    rep = _verify_run(root, doc, rel)
    out: dict = {
        "schema": SHOW_SCHEMA,
        "run_path": rel,
        "run_id": rep["run_id"],
        "run_digest": rep["run_digest"],
        "task_ref": doc.get("task_ref") if isinstance(doc, dict) and (doc.get("task_ref") is None or isinstance(doc.get("task_ref"), str)) else None,
        "state": rep["state"],
        "valid": rep["valid"],
        "status": doc.get("status") if isinstance(doc, dict) and isinstance(doc.get("status"), str) else "",
        "attempt_count": doc.get("attempt_count") if isinstance(doc, dict) and isinstance(doc.get("attempt_count"), int) and not isinstance(doc.get("attempt_count"), bool) else 0,
        "max_attempts": doc.get("max_attempts") if isinstance(doc, dict) and isinstance(doc.get("max_attempts"), int) and not isinstance(doc.get("max_attempts"), bool) else 0,
        "next_action": doc.get("next_action") if isinstance(doc, dict) and isinstance(doc.get("next_action"), str) else "",
        "needs_human": bool(doc.get("needs_human")) if isinstance(doc, dict) else False,
        "stop_reason": doc.get("stop_reason") if isinstance(doc, dict) and isinstance(doc.get("stop_reason"), str) else None,
        "attempts": doc.get("attempts") if isinstance(doc, dict) and isinstance(doc.get("attempts"), list) else [],
        "summary": rep["summary"],
        "issues": rep["issues"],
        "run": doc if isinstance(doc, dict) else {},
    }
    out["human"] = render_show(out)
    out["show_digest"] = digest(out)
    return out


def list_runs(root: Path) -> dict:
    root = Path(root).resolve()
    d = root / RUNS_DIR
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    entries: list[dict] = []
    for p in files:
        rel = _rel_inside(root, p) or str(p)
        try:
            raw = p.read_bytes()
            doc = loads_strict(raw)
        except (OSError, JsonParseError) as exc:
            entries.append({"run_id": p.stem, "run_path": rel, "task_ref": None, "state": "invalid", "valid": False, "status": "",
                            "attempt_count": 0, "max_attempts": 0, "next_action": "", "needs_human": False, "stop_reason": None,
                            "summary": _zero_summary(), "issues_count": 1, "error": str(exc)[:200]})
            continue
        rep = _verify_run(root, doc, rel)
        entries.append({
            "run_id": rep["run_id"] or p.stem,
            "run_path": rel,
            "task_ref": doc.get("task_ref") if isinstance(doc, dict) and (doc.get("task_ref") is None or isinstance(doc.get("task_ref"), str)) else None,
            "state": rep["state"],
            "valid": rep["valid"],
            "status": doc.get("status") if isinstance(doc, dict) and isinstance(doc.get("status"), str) else "",
            "attempt_count": doc.get("attempt_count") if isinstance(doc, dict) and isinstance(doc.get("attempt_count"), int) and not isinstance(doc.get("attempt_count"), bool) else 0,
            "max_attempts": doc.get("max_attempts") if isinstance(doc, dict) and isinstance(doc.get("max_attempts"), int) and not isinstance(doc.get("max_attempts"), bool) else 0,
            "next_action": doc.get("next_action") if isinstance(doc, dict) and isinstance(doc.get("next_action"), str) else "",
            "needs_human": bool(doc.get("needs_human")) if isinstance(doc, dict) else False,
            "stop_reason": doc.get("stop_reason") if isinstance(doc, dict) and isinstance(doc.get("stop_reason"), str) else None,
            "summary": rep["summary"],
            "issues_count": len(rep["issues"]),
            "error": "",
        })
    out: dict = {"schema": LIST_SCHEMA, "root": str(root), "count": len(entries), "runs": entries}
    out["list_digest"] = digest(out)
    return out


def verify(root: Path, target: Any, *, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    exp = _norm_expect(expect_digest)
    _p, doc, rel = _load_run(root, target)
    return _verify_run(root, doc, rel, expect_digest=exp)

