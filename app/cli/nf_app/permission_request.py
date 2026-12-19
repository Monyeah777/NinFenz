"""V7-62 权限升级请求 · nf-permission-request/1 纯 Python 引擎。

- request：AI/agent 对未授予的写操作只能发明确申请：requester(agent id)、op=write、action class、
  明确 targets（安全 root 相对引用，非空）、reason、requested_scope once|class，可选 payload_digest；
  状态 pending，只写 permission-requests/<id>.json 与追加审计；绝不触碰受保护资源。
- approve/deny：人类闸：必须 --confirm + 具名人类 --by（拒绝机器/模型/自动样身份，拒绝 requester 自批）
  + 非空 --reason；approve 只能 pending，可缩窄 requested scope/targets（禁止 once→class、换 class、
  目标超出请求范围），class grant 必须有 expires_at；deny 只记 decision + 审计，不产生任何 grant。
- revoke：撤销 approved 的 grant（记录 by/at/reason + 审计）。
- execute：受保护写操作前检查有效 grant（class + target + scope + payload_digest + 时间窗）；
  pending/denied/used/expired/revoked/越界/无请求→拒绝且受保护资源零写，但 execute_denied 审计留痕；
  once grant 第一次成功即消耗（status=used），第二次拒绝；class grant 在 allowed_targets + expires_at 内可多次。
- show/list/audit/verify：只读；verify 独立复算 request/grant/resource/audit/history 摘要链，
  tamper→invalid，--expect-digest 不符→stale；不修复不重建。
- 纯 Python；未接 Rust op / MCP / Studio / TUI。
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

REQUEST_SCHEMA = "nf-permission-request/1"
GRANT_SCHEMA = "nf-permission-grant/1"
RESOURCE_SCHEMA = "nf-permission-resource/1"
AUDIT_SCHEMA = "nf-permission-audit/1"
REQUEST_RESULT_SCHEMA = "nf-permission-request-result/1"
DECISION_SCHEMA = "nf-permission-decision/1"
EXECUTE_SCHEMA = "nf-permission-execute/1"
SHOW_SCHEMA = "nf-permission-show/1"
LIST_SCHEMA = "nf-permission-list/1"
VERIFY_SCHEMA = "nf-permission-verify/1"
AUDIT_VIEW_SCHEMA = "nf-permission-audit-view/1"

REQUESTS_DIR = "permission-requests"
GRANTS_DIR = "permission-grants"
PROTECTED_DIR = "permission-protected"
AUDIT_DIR = "permission-audit"
AUDIT_NAME = "log.json"

ZERO = "0" * 64
REQUEST_ID_RE = re.compile(r"^prq_[0-9a-f]{16}$")
GRANT_ID_RE = re.compile(r"^pgr_[0-9a-f]{16}$")
TARGET_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}(/[a-z0-9][a-z0-9._-]{0,62}){0,3}$")
CLASS_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
MACHINE_RE = re.compile(
    r"(^|[^a-z0-9])(ai|ai\.|a\.i\.|bot|model|gpt|llm|agent|machine|auto|system|robot|assistant|claude|deepseek)([^a-z0-9]|$)"
)

MAX_TEXT = 1000
MAX_BY = 120
MAX_TARGETS = 32
MAX_USES = 1000
MAX_HISTORY = 10000
MAX_AUDIT = 10000

SCHEMA_FILES = {
    "request": "nf-permission-request.schema.json",
    "grant": "nf-permission-grant.schema.json",
    "resource": "nf-permission-resource.schema.json",
    "audit": "nf-permission-audit.schema.json",
    "request_result": "nf-permission-request-result.schema.json",
    "decision": "nf-permission-decision.schema.json",
    "execute": "nf-permission-execute.schema.json",
    "show": "nf-permission-show.schema.json",
    "list": "nf-permission-list.schema.json",
    "verify": "nf-permission-verify.schema.json",
    "audit_view": "nf-permission-audit-view.schema.json",
}

_FIX = {
    "NF-PRM-001": "按 nf permission --help 与 app/schema/permission/ closed schema 修正输入：request 需 --agent 非空 --op write --class 小写 [a-z][a-z0-9_]{1,63} --target 至少一个安全 root 相对引用（小写字母数字 . _ -，/ 分段，禁绝对/..）--reason 非空 --scope once|class；--at/--expires-at 为 UTC YYYY-MM-DDTHH:MM:SSZ；--payload-digest/--expect-digest 为 64 位小写 hex；approve class 必须 --expires-at 且晚于 --at；execute --value 必须是严格 JSON（禁浮点）；所有写操作零写",
    "NF-PRM-002": "核对 --root 与目标：permission-requests/<prq_id>.json、permission-grants/<pgr_id>.json、permission-protected/<target>.json、permission-audit/log.json 必须存在、是普通文件、可读且为严格 JSON（禁 BOM/重复键/浮点）；缺失/坏文件不创建不编造",
    "NF-PRM-003": "不要手改 permission-requests/permission-grants/permission-protected/permission-audit；用 nf permission verify [REQUEST] 看 issues[].code/path 定位：request_digest/id 公式/decision/grant 绑定/uses+history 链/audit 链与快照/resource content_digest 任一被改都会检出；本工具不自动修复不重建",
    "NF-PRM-004": "stale：--expect-digest 与当前 request_digest 不一致（读到旧版本）；重新 show/verify 取最新摘要后重试；写操作零写（保护资源与审计都不动）",
    "NF-PRM-005": "人工闸拒绝（零写）：approve/deny 必须显式 --confirm + 具名人类 --by（拒绝机器/模型/自动样身份与 agent:*/system:* 身份）+ 非空 --reason；--by 不能是 requester 本人（AI 不得自批）；具名人类才能批准/拒绝",
    "NF-PRM-006": "状态/范围拒绝（零写）：仅 pending 可 approve/deny；仅 approved 可 revoke；批准范围不得宽于请求（requested once 不可批为 class；allowed_class 必须等于请求 class；allowed_targets 必须是请求 targets 的非空子集，不支持通配符）；同一 request id 已存在但内容不同不覆盖不合并",
    "NF-PRM-007": "未获有效授权，execute 拒绝且受保护资源零写（但 execute_denied 审计留存）：无请求/pending/denied/used/expired/revoked、target 不在 allowed_targets、操作 class 不匹配、payload_digest 不匹配、执行时间早于批准或晚于 expires_at；先 nf permission show REQUEST 看 status/decision/grant/expires_at，或由具名人类 approve 新请求",
}


def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=_FIX.get(code, "按 nf permission --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _at(at: Any, what: str = "--at") -> str:
    if at is None:
        return now_iso()
    if not isinstance(at, str) or not AT_RE.fullmatch(at.strip()):
        _err("NF-PRM-001", "%s 必须为 UTC ISO YYYY-MM-DDTHH:MM:SSZ（实际 %r）" % (what, at), path="$.at")
    return at.strip()


def _norm_expect(expect_digest: Any) -> str | None:
    if expect_digest is None:
        return None
    if not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest.strip()):
        _err("NF-PRM-001", "--expect-digest 必须是 64 位小写十六进制 sha256", path="$.expect_digest")
    return expect_digest.strip()


def _normalize_human(raw: Any, what: str = "by") -> dict:
    if isinstance(raw, str):
        text = raw.strip()
        if not text or len(text) > MAX_BY:
            _err("NF-PRM-005", "%s 必须是非空具名人类标识（<=%d），缺/空/类型错拒绝；零写" % (what, MAX_BY), path="$.by")
        if MACHINE_RE.search(text.lower()):
            _err("NF-PRM-005", "%s=%r 看起来是机器/模型/自动身份；只接受具名人类 principal；零写" % (what, text), path="$.by")
        return {"id": text, "kind": "human", "name": text}
    if isinstance(raw, dict):
        allowed = {"id", "kind", "name"}
        extra = set(raw) - allowed
        if extra:
            _err("NF-PRM-005", "%s 含未知字段：%s；只允许 id/kind/name；零写" % (what, sorted(extra)), path="$.by")
        if raw.get("kind") != "human":
            _err("NF-PRM-005", "%s.kind 必须是 human（实际 %r）；机器/模型/自动身份拒绝；零写" % (what, raw.get("kind")), path="$.by.kind")
        ident = raw.get("id")
        name = raw.get("name", ident)
        if not isinstance(ident, str) or not ident.strip() or len(ident) > MAX_BY:
            _err("NF-PRM-005", "%s.id 必须是非空具名人类标识（<=%d）；零写" % (what, MAX_BY), path="$.by.id")
        if not isinstance(name, str) or not name.strip() or len(name) > MAX_BY:
            _err("NF-PRM-005", "%s.name 必须是非空字符串（<=%d）；零写" % (what, MAX_BY), path="$.by.name")
        ident = ident.strip()
        name = name.strip()
        if MACHINE_RE.search((ident + " " + name).lower()):
            _err("NF-PRM-005", "%s 持有机器/模型/自动身份特征；只接受具名人类 principal；零写" % what, path="$.by")
        return {"id": ident, "kind": "human", "name": name}
    _err("NF-PRM-005", "%s 缺失或类型非法（需具名人类字符串或 {id,kind:'human',name} 对象）；零写" % what, path="$.by")
    return {}  # pragma: no cover


def _actor(raw: Any, *, default: str | None = None, what: str = "--by") -> dict:
    if raw is None:
        if default is None:
            _err("NF-PRM-001", "%s 缺失" % what, path="$.by")
        raw = default
    if isinstance(raw, str):
        text = raw.strip()
        if not text or len(text) > MAX_BY:
            _err("NF-PRM-001", "%s 必须是非空字符串（<=%d）" % (what, MAX_BY), path="$.by")
        return {"id": text, "kind": "agent", "name": text}
    if isinstance(raw, dict):
        ident = raw.get("id")
        name = raw.get("name", ident)
        kind = raw.get("kind", "agent")
        if not isinstance(ident, str) or not ident.strip() or len(ident) > MAX_BY:
            _err("NF-PRM-001", "%s.id 必须是非空字符串（<=%d）" % (what, MAX_BY), path="$.by.id")
        if not isinstance(name, str) or not name.strip() or len(name) > MAX_BY:
            _err("NF-PRM-001", "%s.name 必须是非空字符串（<=%d）" % (what, MAX_BY), path="$.by.name")
        if kind not in ("agent", "human", "tool", "system"):
            _err("NF-PRM-001", "%s.kind 必须为 agent|human|tool|system" % what, path="$.by.kind")
        return {"id": ident.strip(), "kind": kind, "name": name.strip()}
    _err("NF-PRM-001", "%s 类型非法" % what, path="$.by")
    return {}  # pragma: no cover


def _reason_gate(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip() or len(raw.strip()) > MAX_TEXT:
        _err("NF-PRM-005", "--reason 必须是非空原因（<=%d）；零写" % MAX_TEXT, path="$.reason")
    return raw.strip()


def _reason_input(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip() or len(raw.strip()) > MAX_TEXT:
        _err("NF-PRM-001", "--reason 必须是非空原因（<=%d）" % MAX_TEXT, path="$.reason")
    return raw.strip()


def _class_arg(raw: Any, what: str = "--class") -> str:
    if not isinstance(raw, str) or not CLASS_RE.fullmatch(raw):
        _err("NF-PRM-001", "%s 必须匹配 ^[a-z][a-z0-9_]{1,63}$（实际 %r）" % (what, raw), path="$.class")
    return raw


def _target_arg(raw: Any, what: str = "--target") -> str:
    if not isinstance(raw, str) or not raw.strip() or not TARGET_RE.fullmatch(raw.strip()):
        _err("NF-PRM-001", "%s 必须是安全 root 相对引用（小写字母数字 . _ -，/ 分段，禁绝对路径/../空段；实际 %r）" % (what, raw), path="$.target")
    return raw.strip()


def _targets_arg(raw: Any) -> list[str]:
    if not isinstance(raw, (list, tuple)) or len(raw) == 0:
        _err("NF-PRM-001", "request 必须给出至少一个非空 --target（碰哪些对象必须明确）", path="$.action.targets")
    if len(raw) > MAX_TARGETS:
        _err("NF-PRM-001", "--target 最多 %d 个" % MAX_TARGETS, path="$.action.targets")
    out: list[str] = []
    for item in raw:
        t = _target_arg(item)
        if t in out:
            _err("NF-PRM-001", "重复的 --target：%r" % t, path="$.action.targets")
        out.append(t)
    return sorted(out)


def _opt_digest(raw: Any, what: str) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not HEX_RE.fullmatch(raw.strip()):
        _err("NF-PRM-001", "%s 必须是 64 位小写十六进制 sha256" % what, path="$.payload_digest")
    return raw.strip()


def _req_id_arg(raw: Any) -> str:
    if not isinstance(raw, str) or not REQUEST_ID_RE.fullmatch(raw.strip()):
        _err("NF-PRM-001", "request id 必须形如 prq_<16hex>（实际 %r）" % (raw,), path="$.request")
    return raw.strip()


# --------------------------------------------------------------------------- schema validation

_VALIDATORS: dict[str, Draft202012Validator] = {}


def _validator(key: str) -> Draft202012Validator:
    v = _VALIDATORS.get(key)
    if v is None:
        path = schema_dir() / "permission" / SCHEMA_FILES[key]
        v = Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))
        _VALIDATORS[key] = v
    return v


def _epath(err: Any) -> str:
    out = "$"
    for part in list(err.absolute_path):
        out += "[" + str(part) + "]" if isinstance(part, int) else "." + str(part)
    return out


def _schema_issues(key: str, doc: Any, limit: int = 30) -> list[dict]:
    errs = sorted(_validator(key).iter_errors(doc), key=lambda e: (_epath(e), e.message))
    return [{"code": "schema_invalid", "path": _epath(e), "reason": str(e.message)[:300]} for e in errs[:limit]]


def _schema_check(key: str, doc: Any, what: str) -> None:
    issues = _schema_issues(key, doc)
    if issues:
        f = issues[0]
        _err("NF-PRM-001", "%s 不符合 closed schema：%s %s" % (what, f["path"], f["reason"]), path=f["path"])


# --------------------------------------------------------------------------- paths / read helpers

def _request_path(root: Path, rid: str) -> Path:
    return root / REQUESTS_DIR / (rid + ".json")


def _grant_path(root: Path, gid: str) -> Path:
    return root / GRANTS_DIR / (gid + ".json")


def _resource_path(root: Path, target: str) -> Path:
    return root / PROTECTED_DIR / (target + ".json")


def _audit_path(root: Path) -> Path:
    return root / AUDIT_DIR / AUDIT_NAME


def _read_json(path: Path, code: str, what: str) -> Any:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        _err(code, "%s不存在: %s" % (what, path), path=str(path))
    except OSError as exc:
        _err(code, "%s不可读: %s" % (what, exc), path=str(path))
    try:
        return loads_strict(raw)
    except JsonParseError as exc:
        _err(code, "%s坏 JSON: %s" % (what, exc), path=str(path))


def _sign_request(req: dict) -> dict:
    req["request_digest"] = digest({k: v for k, v in req.items() if k != "request_digest"})
    return req


def _sign_grant(grant: dict) -> dict:
    grant["grant_digest"] = digest({k: v for k, v in grant.items() if k != "grant_digest"})
    return grant


def _sign_audit(doc: dict) -> dict:
    doc["audit_digest"] = digest({k: v for k, v in doc.items() if k != "audit_digest"})
    return doc


def _request_fingerprint(req: dict) -> str:
    return digest({
        "schema": "nf-permission-request-fingerprint/1",
        "id": req["id"],
        "requester": req["requester"],
        "action": req["action"],
        "reason": req["reason"],
        "requested_scope": req["requested_scope"],
    })


def _request_id_formula(created_at: str, requester: dict, action: dict, reason: str, scope: str) -> str:
    return "prq_" + digest({
        "schema": "nf-permission-request-id/1",
        "created_at": created_at,
        "requester": requester,
        "action": action,
        "reason": reason,
        "requested_scope": scope,
    })[:16]


def _grant_id_formula(request_id: str, fingerprint: str, scope: str, action_class: str, allowed_targets: list, expires_at: Any, created_at: str) -> str:
    return "pgr_" + digest({
        "schema": "nf-permission-grant-id/1",
        "request_id": request_id,
        "request_fingerprint": fingerprint,
        "scope": scope,
        "action_class": action_class,
        "allowed_targets": allowed_targets,
        "expires_at": expires_at,
        "created_at": created_at,
    })[:16]


def _append_history(req: dict, *, action: str, at: str, actor: dict, reason: str, grant_id: str | None = None, target: str | None = None, detail: str | None = None, use_digest: str | None = None) -> dict:
    if len(req["history"]) >= MAX_HISTORY:
        _err("NF-PRM-006", "request history 已达 %d 条上限，拒绝追加" % MAX_HISTORY)
    entry: dict[str, Any] = {
        "seq": len(req["history"]) + 1,
        "action": action,
        "at": at,
        "actor": actor,
        "reason": reason,
        "grant_id": grant_id,
        "target": target,
        "detail": detail,
        "use_digest": use_digest,
    }
    entry["entry_digest"] = digest(entry)
    req["history"].append(entry)
    return entry


def _append_audit(entries: list, *, action: str, at: str, actor: dict, request_id: str, request_digest: str | None, grant_id: str | None = None, grant_digest: str | None = None, action_class: str | None = None, targets: list | None = None, reason: str = "", detail: str | None = None) -> dict:
    if len(entries) >= MAX_AUDIT:
        _err("NF-PRM-006", "permission audit 已达 %d 条上限，拒绝追加" % MAX_AUDIT)
    entry: dict[str, Any] = {
        "seq": len(entries) + 1,
        "action": action,
        "at": at,
        "actor": actor,
        "request_id": request_id,
        "request_digest": request_digest,
        "grant_id": grant_id,
        "grant_digest": grant_digest,
        "action_class": action_class,
        "targets": list(targets or []),
        "reason": reason,
        "detail": detail,
        "prev_digest": entries[-1]["entry_digest"] if entries else ZERO,
    }
    entry["entry_digest"] = digest(entry)
    entries.append(entry)
    return entry


def _audit_doc_from(entries: list) -> dict:
    doc: dict[str, Any] = {
        "schema": AUDIT_SCHEMA,
        "entries": entries,
        "count": len(entries),
        "head_digest": entries[-1]["entry_digest"] if entries else ZERO,
    }
    return _sign_audit(doc)


def _load_entries_for_write(root: Path) -> tuple[list, dict | None]:
    p = _audit_path(root)
    if not p.exists():
        return [], None
    doc = _read_json(p, "NF-PRM-002", "permission audit log")
    if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list):  # pragma: no cover - verify precedes
        _err("NF-PRM-003", "permission audit log 结构非法", path=str(p))
    return list(doc["entries"]), doc


def _load_entries(root: Path) -> tuple[list, dict | None]:
    p = _audit_path(root)
    if not p.exists():
        return [], None
    doc = _read_json(p, "NF-PRM-002", "permission audit log")
    return list(doc.get("entries") or []), doc if isinstance(doc, dict) else None


# --------------------------------------------------------------------------- verification

def _issue(issues: list, code: str, path: str, reason: str) -> None:
    issues.append({"code": code, "path": path, "reason": str(reason)[:300]})


def _check_grant_doc(gid: str, grant: Any, issues: list) -> bool:
    before = len(issues)
    if not isinstance(grant, dict):
        _issue(issues, "grant_schema_invalid", "grant", "grant is not an object")
        return False
    for it in _schema_issues("grant", grant):
        _issue(issues, "grant_schema_invalid", "grant." + it["path"], it["reason"])
    if len(issues) > before:
        return False
    try:
        if grant.get("id") != gid:
            _issue(issues, "grant_id_mismatch", "grant.id", "grant id %r does not match file name %r" % (grant.get("id"), gid))
        exp_id = _grant_id_formula(grant["request_id"], grant["request_fingerprint"], grant["scope"], grant["action_class"], grant["allowed_targets"], grant["expires_at"], grant["created_at"])
        if grant["id"] != exp_id:
            _issue(issues, "grant_id_mismatch", "grant.id", "grant id formula mismatch")
        if grant.get("grant_digest") != digest({k: v for k, v in grant.items() if k != "grant_digest"}):
            _issue(issues, "grant_digest_mismatch", "grant.grant_digest", "grant_digest does not match grant contents")
    except (KeyError, TypeError, CanonicalError) as exc:
        _issue(issues, "grant_schema_invalid", "grant", "cannot recompute grant: %s" % exc)
        return False
    return len(issues) == before


def _validate_request_against_grants(rid: str, req: Any, grants: dict, issues: list) -> None:
    before = len(issues)
    if not isinstance(req, dict):
        _issue(issues, "request_schema_invalid", "request", "request is not an object")
        return
    for it in _schema_issues("request", req):
        _issue(issues, "request_schema_invalid", "request." + it["path"], it["reason"])
    if len(issues) > before:
        return
    try:
        action = req["action"]
        if req.get("id") != rid:
            _issue(issues, "request_id_mismatch", "request.id", "request id %r does not match file name %r" % (req.get("id"), rid))
        exp_id = _request_id_formula(req["created_at"], req["requester"], action, req["reason"], req["requested_scope"])
        if req["id"] != exp_id:
            _issue(issues, "request_id_mismatch", "request.id", "request id formula mismatch")
        if req.get("request_digest") != digest({k: v for k, v in req.items() if k != "request_digest"}):
            _issue(issues, "request_digest_mismatch", "request.request_digest", "request_digest does not match request contents")
        fp = _request_fingerprint(req)
        history = req["history"]
        for i, h in enumerate(history):
            if h.get("seq") != i + 1:
                _issue(issues, "history_bad_seq", "request.history[%d].seq" % i, "history seq must be %d" % (i + 1))
            if h.get("entry_digest") != digest({k: v for k, v in h.items() if k != "entry_digest"}):
                _issue(issues, "history_entry_digest_mismatch", "request.history[%d].entry_digest" % i, "history entry digest mismatch")
        if history[0].get("action") != "request" or history[0].get("at") != req["created_at"] or history[0].get("actor") != req["requester"]:
            _issue(issues, "history_first_invalid", "request.history[0]", "first history entry must be the request by requester at created_at")
        status = req["status"]
        acts = [h.get("action") for h in history]
        sig = [a for a in acts if a != "execute_denied"]
        if not sig:
            _issue(issues, "history_status_mismatch", "request.history", "history must begin with a request event")
        elif status == "pending":
            if sig != ["request"]:
                _issue(issues, "history_status_mismatch", "request.history", "pending request history may only contain request + execute_denied entries")
        elif status == "denied":
            if sig[-1] != "deny":
                _issue(issues, "history_status_mismatch", "request.history", "denied request latest non-denial history must be deny")
        elif status == "revoked":
            if sig[-1] != "revoke":
                _issue(issues, "history_status_mismatch", "request.history", "revoked request latest non-denial history must be revoke")
        elif status == "used":
            if sig[-1] != "execute_success":
                _issue(issues, "history_status_mismatch", "request.history", "used request latest non-denial history must be execute_success")
        elif status == "expired":
            if acts[-1] != "execute_denied" or sig[-1] not in ("approve", "execute_success"):
                _issue(issues, "history_status_mismatch", "request.history", "expired request latest history must be execute_denied after approval/use")
        elif status == "approved":
            if sig[-1] not in ("approve", "execute_success"):
                _issue(issues, "history_status_mismatch", "request.history", "approved request latest non-denial history must be approve/execute_success")
        decision = req.get("decision")
        uses = req.get("uses") or []
        revoked = req.get("revoked")
        if status == "pending":
            if decision is not None or uses or revoked is not None:
                _issue(issues, "request_decision_state_mismatch", "request", "pending request must have null decision/no uses/no revocation")
            return
        if decision is None:
            _issue(issues, "request_decision_state_mismatch", "request.decision", "non-pending request requires decision")
            return
        by = decision["by"]
        if decision.get("confirm") is not True:
            _issue(issues, "decision_not_confirmed", "request.decision.confirm", "decision.confirm must be true")
        if by.get("kind") != "human":
            _issue(issues, "decision_not_human", "request.decision.by.kind", "decision must be made by a named human")
        if by.get("id") == req["requester"].get("id"):
            _issue(issues, "self_approval", "request.decision.by.id", "requester cannot approve/deny own request")
        if MACHINE_RE.search((by.get("id", "") + " " + by.get("name", "")).lower()):
            _issue(issues, "machine_approver", "request.decision.by", "machine/model/auto-like identity cannot decide")
        if decision.get("at", "") < req["created_at"]:
            _issue(issues, "decision_before_request", "request.decision.at", "decision time precedes request creation")
        if status == "denied":
            if decision.get("outcome") != "denied":
                _issue(issues, "decision_outcome_mismatch", "request.decision.outcome", "denied status requires outcome=denied")
            if decision.get("grant_id") is not None or decision.get("scope") is not None or decision.get("class") is not None or decision.get("expires_at") is not None or decision.get("allowed_targets"):
                _issue(issues, "denied_with_scope", "request.decision", "denied decision must carry no grant/scope")
            if uses or revoked is not None:
                _issue(issues, "denied_with_uses", "request", "denied request cannot have uses/revocation")
            return
        if decision.get("outcome") != "approved":
            _issue(issues, "decision_outcome_mismatch", "request.decision.outcome", "%s status requires outcome=approved" % status)
            return
        allowed = decision.get("allowed_targets") or []
        if decision.get("class") != action["class"]:
            _issue(issues, "grant_class_mismatch", "request.decision.class", "allowed class must equal requested action class")
        if not allowed or any(t not in action["targets"] for t in allowed) or len(set(allowed)) != len(allowed):
            _issue(issues, "grant_widened_targets", "request.decision.allowed_targets", "allowed targets must be a non-empty subset of requested targets")
        ex = decision.get("expires_at")
        if decision.get("scope") == "class" and ex is None:
            _issue(issues, "grant_expiry_invalid", "request.decision.expires_at", "class grants require expires_at")
        if ex is not None and ex <= decision.get("at", ""):
            _issue(issues, "grant_expiry_invalid", "request.decision.expires_at", "expires_at must be after approval time")
        gid = decision.get("grant_id")
        grant = grants.get(gid) if isinstance(gid, str) else None
        if not isinstance(grant, dict):
            _issue(issues, "grant_missing", "request.decision.grant_id", "approved request requires its grant %r" % (gid,))
            return
        gb = len(issues)
        _check_grant_doc(gid, grant, issues)
        if len(issues) > gb:
            # still check bindings where possible
            pass
        try:
            pairs = (
                ("request_id", rid),
                ("request_fingerprint", fp),
                ("scope", decision.get("scope")),
                ("action_class", decision.get("class")),
                ("allowed_targets", decision.get("allowed_targets")),
                ("expires_at", decision.get("expires_at")),
                ("created_at", decision.get("at")),
                ("approved_by", decision.get("by")),
                ("decision_reason", decision.get("reason")),
            )
            for field, want in pairs:
                if grant.get(field) != want:
                    _issue(issues, "grant_binding_mismatch", "grant." + field, "grant.%s does not match request decision" % field)
            if any(t not in action["targets"] for t in (grant.get("allowed_targets") or [])):
                _issue(issues, "grant_widened_targets", "grant.allowed_targets", "grant allowed_targets exceed requested targets")
            if grant.get("action_class") != action["class"]:
                _issue(issues, "grant_class_mismatch", "grant.action_class", "grant class must equal requested class")
            gex = grant.get("expires_at")
            if grant.get("scope") == "class" and gex is None:
                _issue(issues, "grant_expiry_invalid", "grant.expires_at", "class grant requires expires_at")
            if gex is not None and gex <= grant.get("created_at", ""):
                _issue(issues, "grant_expiry_invalid", "grant.expires_at", "expires_at must be after grant creation")
            if grant.get("uses_count") != len(uses):
                _issue(issues, "uses_count_mismatch", "grant.uses_count", "uses_count %r != len(request.uses)=%d" % (grant.get("uses_count"), len(uses)))
            lu = uses[-1]["at"] if uses else None
            if grant.get("last_used_at") != lu:
                _issue(issues, "grant_last_used_mismatch", "grant.last_used_at", "last_used_at does not equal latest use time")
            prev: dict[str, Any] = {}
            for i, u in enumerate(uses):
                p = "request.uses[%d]" % i
                if u.get("seq") != i + 1:
                    _issue(issues, "uses_bad_seq", p + ".seq", "use seq must be %d" % (i + 1))
                if u.get("use_digest") != digest({k: v for k, v in u.items() if k != "use_digest"}):
                    _issue(issues, "use_digest_mismatch", p + ".use_digest", "use digest mismatch")
                if u.get("grant_id") != grant.get("id"):
                    _issue(issues, "use_grant_mismatch", p + ".grant_id", "use grant_id does not match grant")
                if u.get("action_class") != grant.get("action_class"):
                    _issue(issues, "use_class_mismatch", p + ".action_class", "use class not allowed by grant")
                if u.get("target") not in (grant.get("allowed_targets") or []):
                    _issue(issues, "use_target_not_allowed", p + ".target", "use target not in grant allowed_targets")
                if u.get("at", "") < decision.get("at", ""):
                    _issue(issues, "use_outside_grant_window", p + ".at", "use precedes approval")
                if gex is not None and u.get("at", "") >= gex:
                    _issue(issues, "use_outside_grant_window", p + ".at", "use at/after expiry")
                if i > 0 and u.get("at", "") < uses[i - 1].get("at", ""):
                    _issue(issues, "uses_bad_seq", p + ".at", "uses must be time ordered")
                t = u.get("target")
                if i > 0 and u.get("resource_digest_before") != prev.get(t):
                    _issue(issues, "use_resource_chain_mismatch", p + ".resource_digest_before", "resource_digest_before does not chain to previous use in the same request")
                if u.get("resource_digest_after") == u.get("resource_digest_before"):
                    _issue(issues, "use_resource_chain_mismatch", p + ".resource_digest_after", "write must change resource digest")
                prev[t] = u.get("resource_digest_after")
            gst = grant.get("status")
            gscope = grant.get("scope")
            if status == "approved":
                if gst != "active":
                    _issue(issues, "grant_status_mismatch", "grant.status", "approved request requires active grant")
                if gscope == "once" and len(uses) != 0:
                    _issue(issues, "grant_status_mismatch", "grant.status", "approved once grant cannot already have uses")
            elif status == "used":
                if gscope != "once" or len(uses) != 1 or gst != "used":
                    _issue(issues, "grant_status_mismatch", "grant.status", "used request requires consumed once grant with exactly one use")
            elif status == "expired":
                if gst != "expired":
                    _issue(issues, "grant_status_mismatch", "grant.status", "expired request requires expired grant")
                if gex is None or not any(h.get("action") == "execute_denied" and h.get("detail") == "expired" and h.get("at", "") >= gex for h in history):
                    _issue(issues, "expired_transition_mismatch", "request.history", "expired transition requires an execute_denied(expired) entry at/after expiry")
            if status == "revoked":
                if gst != "revoked":
                    _issue(issues, "grant_status_mismatch", "grant.status", "revoked request requires revoked grant")
                if not isinstance(revoked, dict):
                    _issue(issues, "revoked_missing", "request.revoked", "revoked request requires revocation record")
                else:
                    last = [h for h in history if h.get("action") != "execute_denied"][-1]
                    if last.get("action") != "revoke" or last.get("at") != revoked.get("at") or last.get("actor") != revoked.get("by") or last.get("reason") != revoked.get("reason"):
                        _issue(issues, "revoked_history_mismatch", "request.revoked", "revocation does not match latest history entry")
                    if revoked.get("at", "") < decision.get("at", ""):
                        _issue(issues, "revoked_history_mismatch", "request.revoked.at", "revocation precedes decision")
                    for i, u in enumerate(uses):
                        if u.get("at", "") > revoked.get("at", ""):
                            _issue(issues, "use_after_revoke", "request.uses[%d].at" % i, "use occurs after revocation")
            elif revoked is not None:
                _issue(issues, "request_revoked_unexpected", "request.revoked", "revoked record only allowed when status=revoked")
        except (KeyError, TypeError, CanonicalError) as exc:
            _issue(issues, "request_semantics_invalid", "request", "semantic check failed: %s" % exc)
    except (KeyError, TypeError, CanonicalError) as exc:
        _issue(issues, "request_semantics_invalid", "request", "semantic check failed: %s" % exc)


def _verify_internal(root: Path, target: str | None = None, expect_digest: str | None = None) -> dict:
    root = Path(root)
    issues: list[dict] = []

    # ---- audit log
    audit_doc: Any = None
    entries: list = []
    audit_ok = False
    ap = _audit_path(root)
    if ap.exists():
        try:
            audit_doc = loads_strict(ap.read_bytes())
        except (OSError, JsonParseError) as exc:
            _issue(issues, "audit_bad_json", "audit", "audit log unreadable/bad JSON: %s" % exc)
        else:
            for it in _schema_issues("audit", audit_doc):
                _issue(issues, "audit_schema_invalid", "audit." + it["path"], it["reason"])
            if isinstance(audit_doc, dict) and isinstance(audit_doc.get("entries"), list):
                entries = audit_doc["entries"]
                try:
                    if audit_doc.get("audit_digest") != digest({k: v for k, v in audit_doc.items() if k != "audit_digest"}):
                        _issue(issues, "audit_digest_mismatch", "audit.audit_digest", "audit_digest does not match audit log contents")
                    if audit_doc.get("count") != len(entries):
                        _issue(issues, "audit_count_mismatch", "audit.count", "audit count != len(entries)")
                    prev = ZERO
                    for i, e in enumerate(entries):
                        if not isinstance(e, dict):
                            _issue(issues, "audit_schema_invalid", "audit.entries[%d]" % i, "audit entry is not an object")
                            continue
                        if e.get("seq") != i + 1:
                            _issue(issues, "audit_seq_mismatch", "audit.entries[%d].seq" % i, "audit seq must be %d" % (i + 1))
                        if e.get("prev_digest") != prev:
                            _issue(issues, "audit_prev_mismatch", "audit.entries[%d].prev_digest" % i, "audit prev_digest does not chain")
                        if e.get("entry_digest") != digest({k: v for k, v in e.items() if k != "entry_digest"}):
                            _issue(issues, "audit_entry_digest_mismatch", "audit.entries[%d].entry_digest" % i, "audit entry_digest mismatch")
                        ed = e.get("entry_digest")
                        prev = ed if isinstance(ed, str) else prev
                    last_ed = entries[-1].get("entry_digest") if entries and isinstance(entries[-1], dict) else ZERO
                    if audit_doc.get("head_digest") != last_ed:
                        _issue(issues, "audit_head_mismatch", "audit.head_digest", "audit head_digest does not equal latest entry_digest")
                    audit_ok = True
                except CanonicalError as exc:
                    _issue(issues, "audit_digest_mismatch", "audit", "cannot canonicalize audit: %s" % exc)
            else:
                _issue(issues, "audit_schema_invalid", "audit", "audit entries must be an array")
    elif ap.exists():
        _issue(issues, "audit_bad_json", "audit", "audit path is not a readable file")

    # ---- grants raw
    grants: dict[str, Any] = {}
    gdir = root / GRANTS_DIR
    if gdir.is_dir():
        for gp in sorted(gdir.glob("*.json")):
            gid = gp.stem
            if not GRANT_ID_RE.fullmatch(gid):
                _issue(issues, "grant_bad_filename", "permission-grants/" + gp.name, "grant filename must be pgr_<16hex>.json")
                continue
            try:
                grants[gid] = loads_strict(gp.read_bytes())
            except (OSError, JsonParseError) as exc:
                _issue(issues, "grant_bad_json", "permission-grants/" + gp.name, "grant unreadable/bad JSON: %s" % exc)
            else:
                _check_grant_doc(gid, grants[gid], issues)
    elif gdir.exists():
        _issue(issues, "grant_bad_json", "permission-grants", "permission-grants is not a directory")

    # ---- requests raw
    requests: dict[str, Any] = {}
    request_files: set[str] = set()
    rdir = root / REQUESTS_DIR
    if rdir.is_dir():
        for rp in sorted(rdir.glob("*.json")):
            rid = rp.stem
            request_files.add(rid)
            if not REQUEST_ID_RE.fullmatch(rid):
                _issue(issues, "request_bad_filename", "permission-requests/" + rp.name, "request filename must be prq_<16hex>.json")
                continue
            try:
                requests[rid] = loads_strict(rp.read_bytes())
            except (OSError, JsonParseError) as exc:
                _issue(issues, "request_bad_json", "permission-requests/" + rp.name, "request unreadable/bad JSON: %s" % exc)
    elif rdir.exists():
        _issue(issues, "request_bad_json", "permission-requests", "permission-requests is not a directory")

    # ---- validate each request (schema, digests, decision/grant/uses/history)
    valid_requests: set[str] = set()
    for rid, req in requests.items():
        before = len(issues)
        _validate_request_against_grants(rid, req, grants, issues)
        if len(issues) == before:
            valid_requests.add(rid)

    # ---- audit cross checks
    if not ap.exists() and (request_files or grants or (root / PROTECTED_DIR).exists()):
        _issue(issues, "audit_missing", "audit", "audit log missing while permission artifacts exist")
    last_req_digest: dict[str, str] = {}
    last_grant_digest: dict[str, str] = {}
    hist_by_req: dict[str, list] = {}
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            continue
        rid = e.get("request_id")
        rd = e.get("request_digest")
        gid = e.get("grant_id")
        gd = e.get("grant_digest")
        act = e.get("action")
        if rd is not None:
            last_req_digest[rid] = rd
            hist_by_req.setdefault(rid, []).append(e)
            if rid not in request_files:
                _issue(issues, "audit_dangling_request", "audit.entries[%d].request_id" % i, "audit references unknown request %r" % (rid,))
        elif act != "execute_denied":
            _issue(issues, "audit_action_invalid", "audit.entries[%d]" % i, "only execute_denied may have null request_digest")
        if act == "execute_success" and (gd is None or gid is None):
            _issue(issues, "audit_action_invalid", "audit.entries[%d]" % i, "execute_success requires grant id and grant digest")
        if gd is not None:
            last_grant_digest[gid] = gd
            if gid not in grants:
                _issue(issues, "audit_dangling_grant", "audit.entries[%d].grant_id" % i, "audit references unknown grant %r" % (gid,))
    for rid in sorted(valid_requests):
        req = requests[rid]
        if rid not in last_req_digest:
            _issue(issues, "audit_missing_request", "request", "no audit entry with request_digest for %s" % rid)
        elif last_req_digest[rid] != req.get("request_digest"):
            _issue(issues, "audit_request_digest_mismatch", "audit", "latest audit request_digest != request.request_digest for %s" % rid)
        es = hist_by_req.get(rid, [])
        hs = req.get("history") or []
        if len(es) != len(hs):
            _issue(issues, "audit_history_mismatch", "audit", "audit entries count %d != request history count %d for %s" % (len(es), len(hs), rid))
        else:
            for i, (e, h) in enumerate(zip(es, hs)):
                if not isinstance(h, dict) or e.get("action") != h.get("action") or e.get("at") != h.get("at") or e.get("actor") != h.get("actor") or e.get("reason") != h.get("reason") or e.get("grant_id") != h.get("grant_id"):
                    _issue(issues, "audit_history_mismatch", "audit.entries[%d]" % i, "audit entry does not match request history for %s" % rid)
                    break
    for gid in sorted(grants):
        grant = grants[gid]
        if not isinstance(grant, dict):
            continue
        if gid not in last_grant_digest:
            _issue(issues, "audit_missing_grant", "grant", "no audit entry with grant_digest for %s" % gid)
        elif last_grant_digest[gid] != grant.get("grant_digest"):
            _issue(issues, "audit_grant_digest_mismatch", "audit", "latest audit grant_digest != grant.grant_digest for %s" % gid)

    # ---- resources
    res_docs: dict[str, Any] = {}
    pdir = root / PROTECTED_DIR
    if pdir.is_dir():
        for pp in sorted(pdir.rglob("*")):
            if pp.is_dir():
                continue
            rel = pp.relative_to(pdir).as_posix()
            if not rel.endswith(".json"):
                _issue(issues, "unexpected_resource_file", "permission-protected/" + rel, "protected store only accepts <target>.json resources")
                continue
            tgt = rel[:-5]
            if not TARGET_RE.fullmatch(tgt):
                _issue(issues, "resource_bad_target", "permission-protected/" + rel, "resource path is not a valid target")
                continue
            try:
                rd = loads_strict(pp.read_bytes())
            except (OSError, JsonParseError) as exc:
                _issue(issues, "resource_bad_json", "resource:" + tgt, "resource unreadable/bad JSON: %s" % exc)
                continue
            before = len(issues)
            for it in _schema_issues("resource", rd):
                _issue(issues, "resource_schema_invalid", "resource:" + tgt + "." + it["path"], it["reason"])
            if len(issues) == before and isinstance(rd, dict):
                if rd.get("target") != tgt:
                    _issue(issues, "resource_target_mismatch", "resource:" + tgt + ".target", "resource.target does not match its path")
                try:
                    body_digest = digest({
                        "schema": "nf-permission-resource-content/1",
                        "target": rd["target"],
                        "value": rd["value"],
                        "revision": rd["revision"],
                        "updated_at": rd["updated_at"],
                        "request_id": rd["request_id"],
                        "grant_id": rd["grant_id"],
                    })
                    if rd.get("content_digest") != body_digest:
                        _issue(issues, "resource_digest_mismatch", "resource:" + tgt + ".content_digest", "resource content_digest mismatch (value/metadata tampered)")
                except (KeyError, TypeError, CanonicalError) as exc:
                    _issue(issues, "resource_schema_invalid", "resource:" + tgt, "cannot recompute resource digest: %s" % exc)
            res_docs[tgt] = rd
    elif pdir.exists():
        _issue(issues, "resource_bad_json", "permission-protected", "permission-protected is not a directory")

    # ---- resource use chains
    uses_by_target: dict[str, list] = {}
    for rid in sorted(valid_requests):
        req = requests[rid]
        for u in req.get("uses") or []:
            uses_by_target.setdefault(u["target"], []).append((u["at"], rid, u["seq"], u))
    for tgt, lst in uses_by_target.items():
        lst.sort(key=lambda x: (x[0], x[1], x[2]))
        prev_after = None
        for i, (atu, ridu, sequ, u) in enumerate(lst):
            if u.get("resource_digest_before") != prev_after:
                _issue(issues, "use_resource_chain_mismatch", "resource:" + tgt, "use #%d resource_digest_before does not chain" % (i + 1))
            prev_after = u.get("resource_digest_after")
        rd = res_docs.get(tgt)
        if rd is None:
            _issue(issues, "resource_missing", "resource:" + tgt, "resource file missing for target with recorded uses")
        elif isinstance(rd, dict):
            if rd.get("revision") != len(lst):
                _issue(issues, "resource_revision_mismatch", "resource:" + tgt + ".revision", "resource revision %r != use count %d" % (rd.get("revision"), len(lst)))
            if rd.get("content_digest") != prev_after:
                _issue(issues, "resource_use_link_mismatch", "resource:" + tgt + ".content_digest", "current resource content_digest does not equal latest use resource_digest_after")
            lastu = lst[-1][3]
            if rd.get("request_id") != lst[-1][1] or rd.get("grant_id") != lastu.get("grant_id"):
                _issue(issues, "resource_use_link_mismatch", "resource:" + tgt, "resource request_id/grant_id do not match latest use")
    for tgt in sorted(res_docs):
        if tgt not in uses_by_target:
            _issue(issues, "unexpected_resource", "resource:" + tgt, "resource exists without any approved use")

    # ---- target / expect
    exp = expect_digest
    target_doc = requests.get(target) if target is not None else None
    if issues:
        state = "invalid"
    elif target is not None and exp is not None and isinstance(target_doc, dict) and exp != target_doc.get("request_digest"):
        _issue(issues, "expected_digest_mismatch", "request.request_digest", "expected_digest %s != current request_digest %s" % (exp, target_doc.get("request_digest")))
        state = "stale"
    else:
        state = "valid"

    audit_digest = audit_doc.get("audit_digest") if isinstance(audit_doc, dict) else None
    req_digest = None
    grant_digest = None
    eff = None
    if target is not None and isinstance(target_doc, dict) and target in valid_requests:
        req_digest = target_doc.get("request_digest")
        eff = target_doc.get("status")
        dec = target_doc.get("decision")
        if isinstance(dec, dict) and isinstance(dec.get("grant_id"), str):
            g = grants.get(dec["grant_id"])
            if isinstance(g, dict):
                grant_digest = g.get("grant_digest")
    report: dict[str, Any] = {
        "schema": VERIFY_SCHEMA,
        "target": target,
        "state": state,
        "valid": state == "valid",
        "stale": state == "stale",
        "issues": issues,
        "checks": {
            "requests": len(requests),
            "grants": len(grants),
            "resources": len(res_docs),
            "audit_entries": len(entries),
        },
        "request_digest": req_digest,
        "grant_digest": grant_digest,
        "audit_digest": audit_digest,
        "effective_status": eff,
    }
    report["verify_digest"] = digest(report)
    return report


def _verify_before_write(root: Path, *, target: str | None = None, expect_digest: Any = None) -> dict:
    exp = _norm_expect(expect_digest)
    rep = _verify_internal(root, target=target, expect_digest=exp)
    if rep["state"] == "invalid":
        f = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "invalid"}
        _err("NF-PRM-003", "权限状态完整性校验失败（invalid），拒绝且零写：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    if rep["state"] == "stale":
        f = rep["issues"][0] if rep["issues"] else {"code": "expected_digest_mismatch", "path": "$", "reason": "stale"}
        _err("NF-PRM-004", "权限状态已 stale（旧 --expect-digest），拒绝且零写：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    return rep


def verify(root: Any, target: Any = None, *, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    exp = _norm_expect(expect_digest)
    tgt = _req_id_arg(target) if target is not None else None
    if tgt is None and exp is not None:
        _err("NF-PRM-001", "--expect-digest 需同时给出 TARGET（prq_ id）", path="$.expect_digest")
    if tgt is not None and not _request_path(root, tgt).exists():
        _err("NF-PRM-002", "permission request 不存在：%s" % tgt, path=str(_request_path(root, tgt)))
    rep = _verify_internal(root, target=tgt, expect_digest=exp)
    _schema_check("verify", rep, "permission verify report")
    return rep


# --------------------------------------------------------------------------- request / approve / deny / revoke

def _request_result(req: dict, *, written: bool, already: bool, audit_digest: str | None) -> dict:
    human = "permission request %s status=%s scope=%s class=%s targets=%s written=%s already=%s\n待人类审批：nf permission approve %s --confirm --by <具名人类> --reason <原因>；若请求 scope=class 还需 --expires-at <UTC>。" % (
        req["id"], req["status"], req["requested_scope"], req["action"]["class"], ",".join(req["action"]["targets"]), str(written).lower(), str(already).lower(), req["id"])
    doc: dict[str, Any] = {
        "schema": REQUEST_RESULT_SCHEMA,
        "action": "request",
        "written": written,
        "already": already,
        "id": req["id"],
        "status": req["status"],
        "request": req,
        "request_digest": req["request_digest"],
        "audit_digest": audit_digest,
        "protected_touched": False,
        "human": human,
    }
    _schema_check("request_result", doc, "permission request result")
    return doc


def request(root: Any, *, agent: Any = None, op: Any = "write", action_class: Any = None, targets: Any = None, reason: Any = None, scope: Any = None, payload_digest: Any = None, at: Any = None) -> dict:
    root = Path(root).resolve()
    at_s = _at(at)
    actor = _actor(agent, what="--agent")
    if op != "write":
        _err("NF-PRM-001", "仅支持 op=write（实际 %r）；未知操作不得申请" % (op,), path="$.action.op")
    cls = _class_arg(action_class)
    tlist = _targets_arg(targets)
    rsn = _reason_input(reason)
    if scope not in ("once", "class"):
        _err("NF-PRM-001", "--scope 必须为 once|class（实际 %r）" % (scope,), path="$.requested_scope")
    pd = _opt_digest(payload_digest, "--payload-digest")
    action = {"op": "write", "class": cls, "targets": tlist, "payload_digest": pd}
    rid = _request_id_formula(at_s, actor, action, rsn, scope)
    req: dict[str, Any] = {
        "schema": REQUEST_SCHEMA,
        "id": rid,
        "created_at": at_s,
        "requester": actor,
        "action": action,
        "reason": rsn,
        "requested_scope": scope,
        "status": "pending",
        "decision": None,
        "uses": [],
        "revoked": None,
        "history": [],
    }
    _append_history(req, action="request", at=at_s, actor=actor, reason=rsn)
    _sign_request(req)
    _schema_check("request", req, "permission request")
    _verify_before_write(root)
    rpath = _request_path(root, rid)
    if rpath.exists():
        existing = _read_json(rpath, "NF-PRM-002", "permission request")
        if existing == req:
            audit_doc = _read_json(_audit_path(root), "NF-PRM-002", "permission audit log")
            return _request_result(req, written=False, already=True, audit_digest=audit_doc.get("audit_digest"))
        _err("NF-PRM-006", "同一 request id 已存在且内容不同；不覆盖不合并（零写）", path=str(rpath))
    entries, _ = _load_entries_for_write(root)
    _append_audit(entries, action="request", at=at_s, actor=actor, request_id=rid, request_digest=req["request_digest"], action_class=cls, targets=tlist, reason=rsn, detail="pending")
    audit_doc = _audit_doc_from(entries)
    _schema_check("audit", audit_doc, "permission audit after request")
    write_bytes_atomic(rpath, canonical_bytes(req))
    write_bytes_atomic(_audit_path(root), canonical_bytes(audit_doc))
    return _request_result(req, written=True, already=False, audit_digest=audit_doc["audit_digest"])


def _decision_result(action: str, req: dict, grant: dict | None, audit_doc: dict, human: str) -> dict:
    doc: dict[str, Any] = {
        "schema": DECISION_SCHEMA,
        "action": action,
        "written": True,
        "id": req["id"],
        "status": req["status"],
        "decision": req.get("decision"),
        "request": req,
        "grant": grant,
        "request_digest": req["request_digest"],
        "grant_digest": grant.get("grant_digest") if isinstance(grant, dict) else None,
        "audit_digest": audit_doc["audit_digest"],
        "human": human,
    }
    _schema_check("decision", doc, "permission %s result" % action)
    return doc


def approve(root: Any, rid: Any, *, confirm: Any = False, by: Any = None, reason: Any = None, scope: Any = None, allowed_class: Any = None, allowed_targets: Any = None, expires_at: Any = None, at: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    rid = _req_id_arg(rid)
    _verify_before_write(root, target=rid, expect_digest=expect_digest)
    if confirm is not True:
        _err("NF-PRM-005", "approve 必须显式 --confirm（由具名人类确认授予权限）；零写", path="$.confirm")
    human = _normalize_human(by)
    rsn = _reason_gate(reason)
    at_s = _at(at)
    req = _read_json(_request_path(root, rid), "NF-PRM-002", "permission request")
    if human["id"] == req["requester"]["id"]:
        _err("NF-PRM-005", "自批拒绝：--by=%r 与 requester=%r 相同；AI/agent 不得批准自己的权限申请；零写" % (human["id"], req["requester"]["id"]), path="$.by")
    if req["status"] != "pending":
        _err("NF-PRM-006", "仅 pending 可 approve（当前 %r）；零写" % req["status"], path="$.status")
    req_scope = req["requested_scope"]
    sc = scope if scope is not None else req_scope
    if sc not in ("once", "class"):
        _err("NF-PRM-001", "--scope 必须为 once|class（实际 %r）" % (sc,), path="$.scope")
    if req_scope == "once" and sc == "class":
        _err("NF-PRM-006", "批准范围不能宽于请求：requested_scope=once 不能批准为 class（只能 once，class 请求可缩窄为 once）；零写", path="$.scope")
    acls = req["action"]["class"]
    if allowed_class is not None and allowed_class != acls:
        _err("NF-PRM-006", "批准范围不能宽于/改变请求：allowed_class=%r 必须等于请求 class=%r；零写" % (allowed_class, acls), path="$.allowed_class")
    req_targets = list(req["action"]["targets"])
    if allowed_targets is None:
        ats = req_targets
    else:
        if not isinstance(allowed_targets, (list, tuple)) or len(allowed_targets) == 0:
            _err("NF-PRM-001", "approve 至少指定一个 --allow-target（或省略=请求全部 targets）", path="$.allowed_targets")
        out: list[str] = []
        for item in allowed_targets:
            t = _target_arg(item, "--allow-target")
            if t not in req_targets:
                _err("NF-PRM-006", "批准范围不能宽于请求：allowed_target %r 不在请求 targets %r 内（不支持通配符）；零写" % (t, req_targets), path="$.allowed_targets")
            if t in out:
                _err("NF-PRM-001", "重复的 --allow-target：%r" % t, path="$.allowed_targets")
            out.append(t)
        ats = sorted(out)
    if expires_at is not None:
        exp_s = _at(expires_at, "--expires-at")
        if exp_s <= at_s:
            _err("NF-PRM-001", "--expires-at 必须晚于批准时间 --at（实际 %r <= %r）" % (exp_s, at_s), path="$.expires_at")
    else:
        exp_s = None
    if sc == "class" and exp_s is None:
        _err("NF-PRM-001", "scope=class 的批准必须有 --expires-at（UTC YYYY-MM-DDTHH:MM:SSZ，晚于 --at）", path="$.expires_at")
    fp = _request_fingerprint(req)
    gid = _grant_id_formula(rid, fp, sc, acls, ats, exp_s, at_s)
    grant: dict[str, Any] = {
        "schema": GRANT_SCHEMA,
        "id": gid,
        "request_id": rid,
        "request_fingerprint": fp,
        "scope": sc,
        "action_class": acls,
        "allowed_targets": ats,
        "expires_at": exp_s,
        "created_at": at_s,
        "approved_by": human,
        "decision_reason": rsn,
        "status": "active",
        "uses_count": 0,
        "last_used_at": None,
    }
    _sign_grant(grant)
    decision = {
        "outcome": "approved",
        "confirm": True,
        "by": human,
        "at": at_s,
        "reason": rsn,
        "scope": sc,
        "class": acls,
        "allowed_targets": ats,
        "expires_at": exp_s,
        "grant_id": gid,
    }
    req2 = copy.deepcopy(req)
    req2["status"] = "approved"
    req2["decision"] = decision
    _append_history(req2, action="approve", at=at_s, actor=human, reason=rsn, grant_id=gid)
    _sign_request(req2)
    entries, _ = _load_entries_for_write(root)
    _append_audit(entries, action="approve", at=at_s, actor=human, request_id=rid, request_digest=req2["request_digest"], grant_id=gid, grant_digest=grant["grant_digest"], action_class=acls, targets=ats, reason=rsn, detail="approved:" + sc)
    audit_doc = _audit_doc_from(entries)
    _schema_check("grant", grant, "permission grant")
    _schema_check("request", req2, "permission request after approve")
    _schema_check("audit", audit_doc, "permission audit after approve")
    if _grant_path(root, gid).exists():
        _err("NF-PRM-006", "grant id %s 已存在；不覆盖不合并（零写）" % gid)
    write_bytes_atomic(_grant_path(root, gid), canonical_bytes(grant))
    write_bytes_atomic(_request_path(root, rid), canonical_bytes(req2))
    write_bytes_atomic(_audit_path(root), canonical_bytes(audit_doc))
    human_text = "permission approve %s by=%s at=%s -> status=approved grant=%s scope=%s class=%s allowed_targets=%s expires_at=%s\n人类已批准；仅该 class/%s 在 grants 允许的 targets%s 内可 execute；每次执行仍留审计。" % (
        rid, human["id"], at_s, gid, sc, acls, ",".join(ats), exp_s or "none", sc,
        (" 且早于 " + exp_s) if exp_s else "")
    return _decision_result("approve", req2, grant, audit_doc, human_text)


def deny(root: Any, rid: Any, *, confirm: Any = False, by: Any = None, reason: Any = None, at: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    rid = _req_id_arg(rid)
    _verify_before_write(root, target=rid, expect_digest=expect_digest)
    if confirm is not True:
        _err("NF-PRM-005", "deny 必须显式 --confirm（由具名人类确认驳回）；零写", path="$.confirm")
    human = _normalize_human(by)
    rsn = _reason_gate(reason)
    at_s = _at(at)
    req = _read_json(_request_path(root, rid), "NF-PRM-002", "permission request")
    if human["id"] == req["requester"]["id"]:
        _err("NF-PRM-005", "自决拒绝：--by=%r 与 requester=%r 相同；不得处理自己的申请；零写" % (human["id"], req["requester"]["id"]), path="$.by")
    if req["status"] != "pending":
        _err("NF-PRM-006", "仅 pending 可 deny（当前 %r）；零写" % req["status"], path="$.status")
    decision = {
        "outcome": "denied",
        "confirm": True,
        "by": human,
        "at": at_s,
        "reason": rsn,
        "scope": None,
        "class": None,
        "allowed_targets": [],
        "expires_at": None,
        "grant_id": None,
    }
    req2 = copy.deepcopy(req)
    req2["status"] = "denied"
    req2["decision"] = decision
    _append_history(req2, action="deny", at=at_s, actor=human, reason=rsn)
    _sign_request(req2)
    entries, _ = _load_entries_for_write(root)
    _append_audit(entries, action="deny", at=at_s, actor=human, request_id=rid, request_digest=req2["request_digest"], action_class=req["action"]["class"], targets=req["action"]["targets"], reason=rsn, detail="denied")
    audit_doc = _audit_doc_from(entries)
    _schema_check("request", req2, "permission request after deny")
    _schema_check("audit", audit_doc, "permission audit after deny")
    write_bytes_atomic(_request_path(root, rid), canonical_bytes(req2))
    write_bytes_atomic(_audit_path(root), canonical_bytes(audit_doc))
    human_text = "permission deny %s by=%s at=%s -> status=denied; 无 grant 生成；reason=%s" % (rid, human["id"], at_s, rsn)
    return _decision_result("deny", req2, None, audit_doc, human_text)


def revoke(root: Any, rid: Any, *, by: Any = None, reason: Any = None, at: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    rid = _req_id_arg(rid)
    _verify_before_write(root, target=rid, expect_digest=expect_digest)
    actor = _actor(by, default="agent:permission")
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > MAX_TEXT:
        _err("NF-PRM-001", "--reason 必须是非空撤销原因（<=%d）" % MAX_TEXT, path="$.reason")
    rsn = reason.strip()
    at_s = _at(at)
    req = _read_json(_request_path(root, rid), "NF-PRM-002", "permission request")
    if req["status"] != "approved":
        _err("NF-PRM-006", "仅 approved 可 revoke（当前 %r）；零写" % req["status"], path="$.status")
    dec = req["decision"]
    gid = dec["grant_id"]
    grant = _read_json(_grant_path(root, gid), "NF-PRM-002", "permission grant")
    if grant.get("status") != "active":
        _err("NF-PRM-006", "grant 状态=%r 不是 active，无法 revoke；零写" % grant.get("status"))
    if at_s < dec["at"]:
        _err("NF-PRM-001", "revoke --at 不能早于批准时间 %s" % dec["at"], path="$.at")
    grant2 = copy.deepcopy(grant)
    grant2["status"] = "revoked"
    _sign_grant(grant2)
    req2 = copy.deepcopy(req)
    req2["status"] = "revoked"
    req2["revoked"] = {"by": actor, "at": at_s, "reason": rsn}
    _append_history(req2, action="revoke", at=at_s, actor=actor, reason=rsn, grant_id=gid)
    _sign_request(req2)
    entries, _ = _load_entries_for_write(root)
    _append_audit(entries, action="revoke", at=at_s, actor=actor, request_id=rid, request_digest=req2["request_digest"], grant_id=gid, grant_digest=grant2["grant_digest"], action_class=grant2["action_class"], targets=grant2["allowed_targets"], reason=rsn, detail="revoked")
    audit_doc = _audit_doc_from(entries)
    _schema_check("request", req2, "permission request after revoke")
    _schema_check("grant", grant2, "permission grant after revoke")
    _schema_check("audit", audit_doc, "permission audit after revoke")
    write_bytes_atomic(_grant_path(root, gid), canonical_bytes(grant2))
    write_bytes_atomic(_request_path(root, rid), canonical_bytes(req2))
    write_bytes_atomic(_audit_path(root), canonical_bytes(audit_doc))
    human_text = "permission revoke %s by=%s at=%s grant=%s -> status=revoked; 之后 execute 一律拒绝；历史保留。reason=%s" % (rid, actor["id"], at_s, gid, rsn)
    return _decision_result("revoke", req2, grant2, audit_doc, human_text)


# --------------------------------------------------------------------------- execute

_MISSING = object()


def execute(root: Any, rid: Any, *, target: Any = None, value: Any = _MISSING, by: Any = None, action_class: Any = None, at: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    at_s = _at(at)
    actor = _actor(by, default="agent:executor")
    tgt = _target_arg(target)
    if value is _MISSING:
        _err("NF-PRM-001", "execute 必须给出 --value <严格 JSON>（受保护写入的 payload）", path="$.value")
    try:
        payload_digest = digest(value)
    except CanonicalError as exc:
        _err("NF-PRM-001", "--value 必须可 canonical（禁浮点/非法类型）：%s" % exc, path="$.value")
    cls: str | None = None
    if action_class is not None:
        cls = _class_arg(action_class, "--class")
    rid = _req_id_arg(rid)
    exp = _norm_expect(expect_digest)
    rep = _verify_internal(root, target=None, expect_digest=None)
    if rep["state"] == "invalid":
        f = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "invalid"}
        _err("NF-PRM-003", "权限状态完整性校验失败（invalid），拒绝 execute 且零写：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    rpath = _request_path(root, rid)
    entries, _ = _load_entries_for_write(root)

    if not rpath.exists():
        if exp is not None:
            _err("NF-PRM-004", "request %s 不存在，--expect-digest 无法匹配；拒绝且零写" % rid, result=rep)
        e = _append_audit(entries, action="execute_denied", at=at_s, actor=actor, request_id=rid, request_digest=None, action_class=cls, targets=[tgt], reason="request not found: no permission request or grant exists", detail="request_not_found")
        audit_doc = _audit_doc_from(entries)
        _schema_check("audit", audit_doc, "permission audit after unknown execute_denied")
        write_bytes_atomic(_audit_path(root), canonical_bytes(audit_doc))
        _err("NF-PRM-007", "execute 拒绝：request %s 不存在（无请求=无授权）；受保护资源零写；已追加 execute_denied 审计" % rid, path="$.request",
             result={"action": "execute_denied", "written": False, "detail": "request_not_found", "request_id": rid, "grant_id": None, "target": tgt, "audit_entry": e, "audit_digest": audit_doc["audit_digest"], "human": "execute denied request=%s detail=request_not_found target=%s" % (rid, tgt)})

    req = _read_json(rpath, "NF-PRM-002", "permission request")
    if exp is not None and req.get("request_digest") != exp:
        _err("NF-PRM-004", "execute stale：--expect-digest %s != 当前 request_digest %s；拒绝且零写" % (exp, req.get("request_digest")), result={"expected_digest": exp, "actual_digest": req.get("request_digest")})
    dec = req.get("decision")
    grant = None
    if isinstance(dec, dict) and isinstance(dec.get("grant_id"), str):
        grant = _read_json(_grant_path(root, dec["grant_id"]), "NF-PRM-002", "permission grant")

    def deny(detail: str, reason: str, *, expire: bool = False) -> None:
        nonlocal req, grant
        req2 = copy.deepcopy(req)
        grant2 = copy.deepcopy(grant) if isinstance(grant, dict) else None
        if expire and grant2 is not None:
            grant2["status"] = "expired"
            _sign_grant(grant2)
            req2["status"] = "expired"
        gid = grant2["id"] if grant2 is not None else None
        gd = grant2["grant_digest"] if grant2 is not None else None
        _append_history(req2, action="execute_denied", at=at_s, actor=actor, reason=reason, grant_id=gid, target=tgt, detail=detail)
        _sign_request(req2)
        e = _append_audit(entries, action="execute_denied", at=at_s, actor=actor, request_id=rid, request_digest=req2["request_digest"], grant_id=gid, grant_digest=gd, action_class=req2["action"]["class"], targets=[tgt], reason=reason, detail=detail)
        audit_doc2 = _audit_doc_from(entries)
        _schema_check("request", req2, "permission request after execute_denied")
        if grant2 is not None:
            _schema_check("grant", grant2, "permission grant after expiry")
        _schema_check("audit", audit_doc2, "permission audit after execute_denied")
        if grant2 is not None and expire:
            write_bytes_atomic(_grant_path(root, gid), canonical_bytes(grant2))
        write_bytes_atomic(rpath, canonical_bytes(req2))
        write_bytes_atomic(_audit_path(root), canonical_bytes(audit_doc2))
        _err("NF-PRM-007", "execute 拒绝（%s）：%s；受保护资源零写；已追加 execute_denied 审计 request=%s" % (detail, reason, rid), path="$.grant",
             result={"action": "execute_denied", "written": False, "detail": detail, "reason": reason, "request_id": rid, "grant_id": gid, "grant_digest": gd, "request_digest": req2["request_digest"], "target": tgt, "audit_entry": e, "audit_digest": audit_doc2["audit_digest"], "human": "execute denied request=%s detail=%s target=%s" % (rid, detail, tgt)})

    status = req.get("status")
    if status == "pending":
        deny("pending", "request is pending; no human approval/grant exists yet")
    if status == "denied":
        deny("denied", "request was denied by a human; no grant exists")
    if status == "used":
        deny("used", "grant was already consumed (once scope allows exactly one successful execute)")
    if status == "expired":
        deny("expired", "grant has expired; no write allowed")
    if status == "revoked":
        deny("revoked", "grant was revoked; no write allowed")
    if status != "approved" or not isinstance(dec, dict) or not isinstance(grant, dict):
        _err("NF-PRM-003", "request 状态/grant 不一致（内部校验应已拦截）", result=rep)
    if at_s < dec["at"]:
        deny("before_approval", "execution time %s precedes approval time %s" % (at_s, dec["at"]))
    ex = grant.get("expires_at")
    if ex is not None and at_s >= ex:
        deny("expired", "grant expired at %s; execute at %s is not allowed" % (ex, at_s), expire=True)
    op_class = cls if cls is not None else req["action"]["class"]
    if op_class != grant.get("action_class"):
        deny("class_mismatch", "operation class %r is not allowed; grant class is %r" % (op_class, grant.get("action_class")))
    if tgt not in (grant.get("allowed_targets") or []):
        deny("target_not_allowed", "target %r is not in grant allowed_targets %r" % (tgt, grant.get("allowed_targets")))
    req_pd = req["action"].get("payload_digest")
    if req_pd is not None and req_pd != payload_digest:
        deny("payload_digest_mismatch", "payload digest %s does not match requested payload_digest %s" % (payload_digest, req_pd))
    if grant.get("scope") == "once" and len(req["uses"]) >= 1:
        deny("used", "once grant already has a recorded use")

    # ---- success: check current resource (already verified) and write
    res_path = _resource_path(root, tgt)
    before: str | None = None
    rev = 1
    if res_path.exists():
        old = _read_json(res_path, "NF-PRM-002", "protected resource")
        before = old.get("content_digest")
        rev = int(old.get("revision", 0)) + 1
    res: dict[str, Any] = {
        "schema": RESOURCE_SCHEMA,
        "target": tgt,
        "value": value,
        "revision": rev,
        "updated_at": at_s,
        "request_id": rid,
        "grant_id": grant["id"],
    }
    res["content_digest"] = digest({
        "schema": "nf-permission-resource-content/1",
        "target": tgt,
        "value": value,
        "revision": rev,
        "updated_at": at_s,
        "request_id": rid,
        "grant_id": grant["id"],
    })
    req2 = copy.deepcopy(req)
    grant2 = copy.deepcopy(grant)
    use: dict[str, Any] = {
        "seq": len(req2["uses"]) + 1,
        "at": at_s,
        "by": actor,
        "target": tgt,
        "action_class": grant2["action_class"],
        "payload_digest": payload_digest,
        "resource_digest_before": before,
        "resource_digest_after": res["content_digest"],
        "grant_id": grant2["id"],
    }
    use["use_digest"] = digest(use)
    req2["uses"].append(use)
    if grant2["scope"] == "once":
        req2["status"] = "used"
        grant2["status"] = "used"
    grant2["uses_count"] = len(req2["uses"])
    grant2["last_used_at"] = at_s
    _sign_grant(grant2)
    _append_history(req2, action="execute_success", at=at_s, actor=actor, reason="approved grant executed the protected write", grant_id=grant2["id"], target=tgt, detail="allowed", use_digest=use["use_digest"])
    _sign_request(req2)
    e = _append_audit(entries, action="execute_success", at=at_s, actor=actor, request_id=rid, request_digest=req2["request_digest"], grant_id=grant2["id"], grant_digest=grant2["grant_digest"], action_class=grant2["action_class"], targets=[tgt], reason="approved grant executed the protected write", detail=use["use_digest"])
    audit_doc = _audit_doc_from(entries)
    _schema_check("resource", res, "permission protected resource")
    _schema_check("grant", grant2, "permission grant after use")
    _schema_check("request", req2, "permission request after execute")
    _schema_check("audit", audit_doc, "permission audit after execute")
    write_bytes_atomic(res_path, canonical_bytes(res))
    write_bytes_atomic(_grant_path(root, grant2["id"]), canonical_bytes(grant2))
    write_bytes_atomic(rpath, canonical_bytes(req2))
    write_bytes_atomic(_audit_path(root), canonical_bytes(audit_doc))
    human_text = "permission execute %s target=%s class=%s -> written; scope=%s uses=%d grant=%s grant_status=%s request_status=%s resource_revision=%d payload_digest=%s" % (
        rid, tgt, grant2["action_class"], grant2["scope"], grant2["uses_count"], grant2["id"], grant2["status"], req2["status"], rev, payload_digest)
    doc: dict[str, Any] = {
        "schema": EXECUTE_SCHEMA,
        "action": "execute",
        "executed": True,
        "request_id": rid,
        "grant_id": grant2["id"],
        "target": tgt,
        "action_class": grant2["action_class"],
        "status": req2["status"],
        "grant_status": grant2["status"],
        "use": use,
        "use_digest": use["use_digest"],
        "payload_digest": payload_digest,
        "resource": res,
        "resource_digest": res["content_digest"],
        "request": req2,
        "grant": grant2,
        "request_digest": req2["request_digest"],
        "grant_digest": grant2["grant_digest"],
        "audit_digest": audit_doc["audit_digest"],
        "human": human_text,
    }
    _schema_check("execute", doc, "permission execute result")
    return doc


# --------------------------------------------------------------------------- show / list / audit

def _effective_status(req: dict, at_s: str) -> str:
    st = req.get("status")
    if st == "approved":
        dec = req.get("decision")
        ex = dec.get("expires_at") if isinstance(dec, dict) else None
        if ex is not None and at_s >= ex:
            return "expired"
    return st


def show(root: Any, rid: Any, *, at: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    rid = _req_id_arg(rid)
    rep = _verify_internal(root, target=rid, expect_digest=_norm_expect(expect_digest))
    if rep["state"] == "invalid":
        f = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "invalid"}
        _err("NF-PRM-003", "权限状态完整性校验失败（invalid），拒绝 show：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    if rep["state"] == "stale":
        f = rep["issues"][0] if rep["issues"] else {"code": "expected_digest_mismatch", "path": "$", "reason": "stale"}
        _err("NF-PRM-004", "权限状态已 stale（旧 --expect-digest），拒绝 show：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    req = _read_json(_request_path(root, rid), "NF-PRM-002", "permission request")
    grant = None
    dec = req.get("decision")
    if isinstance(dec, dict) and isinstance(dec.get("grant_id"), str):
        gpath = _grant_path(root, dec["grant_id"])
        if gpath.exists():
            grant = _read_json(gpath, "NF-PRM-002", "permission grant")
    at_s = _at(at, "--at") if at is not None else now_iso()
    eff = _effective_status(req, at_s)
    entries, audit_doc = _load_entries(root)
    aent = [e for e in entries if isinstance(e, dict) and e.get("request_id") == rid]
    human = "permission show %s status=%s effective_status=%s scope=%s class=%s targets=%s grant=%s uses=%d expires_at=%s audit=%d\nrequester=%s reason=%s" % (
        rid, req.get("status"), eff, req.get("requested_scope"), req["action"]["class"], ",".join(req["action"]["targets"]),
        (grant or {}).get("id"), len(req.get("uses") or []), ((grant or {}).get("expires_at")), len(aent), req["requester"]["id"], req["reason"])
    doc: dict[str, Any] = {
        "schema": SHOW_SCHEMA,
        "id": rid,
        "request": req,
        "grant": grant,
        "uses": req.get("uses") or [],
        "history": req.get("history") or [],
        "decision": dec,
        "effective_status": eff,
        "expires_at": (grant or {}).get("expires_at") if isinstance(grant, dict) else None,
        "audit_entries": aent,
        "audit_entries_count": len(aent),
        "audit_digest": audit_doc.get("audit_digest") if isinstance(audit_doc, dict) else None,
        "request_digest": req.get("request_digest"),
        "grant_digest": grant.get("grant_digest") if isinstance(grant, dict) else None,
        "human": human,
    }
    doc["show_digest"] = digest(doc)
    _schema_check("show", doc, "permission show result")
    return doc


def list_requests(root: Any, *, at: Any = None) -> dict:
    root = Path(root).resolve()
    at_s = _at(at, "--at") if at is not None else now_iso()
    grants: dict[str, Any] = {}
    gdir = root / GRANTS_DIR
    if gdir.is_dir():
        for gp in sorted(gdir.glob("*.json")):
            try:
                grants[gp.stem] = loads_strict(gp.read_bytes())
            except (OSError, JsonParseError):
                pass
    items: list[dict] = []
    invalid: list[dict] = []
    rdir = root / REQUESTS_DIR
    if rdir.is_dir():
        for rp in sorted(rdir.glob("*.json")):
            rid = rp.stem
            rel = REQUESTS_DIR + "/" + rp.name
            if not REQUEST_ID_RE.fullmatch(rid):
                invalid.append({"id": rid, "path": rel, "reason": "request_bad_filename"})
                continue
            try:
                req = loads_strict(rp.read_bytes())
            except (OSError, JsonParseError) as exc:
                invalid.append({"id": rid, "path": rel, "reason": "request_bad_json: %s" % str(exc)[:160]})
                continue
            iss: list[dict] = []
            try:
                _validate_request_against_grants(rid, req, grants, iss)
            except Exception as exc:  # pragma: no cover - defensive
                _issue(iss, "request_semantics_invalid", "request", "validation failed: %s" % exc)
            if iss:
                invalid.append({"id": rid, "path": rel, "reason": iss[0]["code"] + ": " + iss[0]["reason"]})
                continue
            dec = req.get("decision")
            grant = grants.get(dec.get("grant_id")) if isinstance(dec, dict) and isinstance(dec.get("grant_id"), str) else None
            items.append({
                "id": rid,
                "requester": req["requester"],
                "action_class": req["action"]["class"],
                "targets": req["action"]["targets"],
                "requested_scope": req["requested_scope"],
                "status": req["status"],
                "effective_status": _effective_status(req, at_s),
                "grant_id": grant.get("id") if isinstance(grant, dict) else None,
                "grant_status": grant.get("status") if isinstance(grant, dict) else None,
                "uses_count": len(req.get("uses") or []),
                "created_at": req["created_at"],
                "request_digest": req["request_digest"],
            })
    lines = ["permission list count=%d invalid=%d" % (len(items), len(invalid))]
    for it in items:
        lines.append("- %s status=%s effective=%s class=%s targets=%s uses=%d scope=%s" % (
            it["id"], it["status"], it["effective_status"], it["action_class"], ",".join(it["targets"]), it["uses_count"], it["requested_scope"]))
    for it in invalid:
        lines.append("- INVALID %s: %s" % (it["id"], it["reason"]))
    doc: dict[str, Any] = {
        "schema": LIST_SCHEMA,
        "requests": items,
        "count": len(items),
        "invalid": invalid,
        "human": "\n".join(lines),
    }
    doc["list_digest"] = digest(doc)
    _schema_check("list", doc, "permission list result")
    return doc


def audit_log(root: Any, *, request_id: Any = None) -> dict:
    root = Path(root).resolve()
    filt = _req_id_arg(request_id) if request_id is not None else None
    rep = _verify_internal(root)
    if rep["state"] == "invalid":
        f = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "invalid"}
        _err("NF-PRM-003", "权限审计/记录完整性校验失败（invalid），拒绝 audit：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    entries, audit_doc = _load_entries(root)
    filtered = [e for e in entries if isinstance(e, dict) and (filt is None or e.get("request_id") == filt)]
    head = entries[-1]["entry_digest"] if entries and isinstance(entries[-1], dict) else ZERO
    lines = ["permission audit entries=%d total=%d filter=%s" % (len(filtered), len(entries), filt or "none")]
    for e in filtered:
        lines.append("#%d %s at=%s actor=%s request=%s grant=%s reason=%s" % (
            e.get("seq"), e.get("action"), e.get("at"), (e.get("actor") or {}).get("id"), e.get("request_id"), e.get("grant_id"), e.get("detail")))
    doc: dict[str, Any] = {
        "schema": AUDIT_VIEW_SCHEMA,
        "filter_request": filt,
        "entries": filtered,
        "count": len(filtered),
        "total_count": len(entries),
        "head_digest": head,
        "audit_digest": audit_doc.get("audit_digest") if isinstance(audit_doc, dict) else None,
        "human": "\n".join(lines),
    }
    doc["view_digest"] = digest(doc)
    _schema_check("audit_view", doc, "permission audit view")
    return doc
