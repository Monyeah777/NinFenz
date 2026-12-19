"""V7-61 AI 交接续跑 · nf-handoff-pack/1 纯 Python 引擎。

- export：从真实未完成 nf-action-chain/1（paused、cursor 当前步 ready）只读导出便携交接包：
  handoff.json（pack id/created_at/by/source/task/sbar/files/manifest_digest/pack_digest）+ 原样 state 文件
  state/action-chains/<acl>.json + 可选 --attach ROLE=PATH 附加上下文（如 V7-54 clarification-context）；
  SBAR 由 state 自动派生：situation、background.completed（已完成步骤 step id/type/attempt/input_digest/
  output_digest/output_summary）、assessment（status/cursor/current_step/remaining/blockers/open_questions/
  blocking_questions/contexts）、recommendation（下一步动作，不重跑已完成前序）。
- import：把 pack 校验通过后导入另一个 root 的 handoffs/<hfp>/（pack 快照 + work 可续跑副本 + record.json），
  状态 awaiting_acceptance；原 root 零改动；同 id 同内容幂等，同 id 异内容 NF-HND-006 冲突零写；
  tamper/missing/坏文件/坏 JSON 在写入前 fail-closed，零写不 partial。
- accept：必须 --confirm + 具名人类 --by + 非空 --reason；history 追加 accept 事件（旧事件保留）。
- resume：仅 accepted 后可；调用 V7-55 action_chain.resume 从导入的 cursor 当前步继续只执行下一步，
  不重跑已完成前序；work chain history 原样保留并追加；record.history 追加 resume 事件；不清空日志。
- brief/show/list：看 source/之前做过什么（done steps+outputs）/当前 cursor/blockers/next/acceptance。
- verify：fail-closed 复算 pack_digest/manifest_digest/id/files sha256+bytes/state 语义/SBAR/task/source；
  导入 record_digest/history/acceptance/state_digests/work 文件；tamper→invalid NF-HND-003；
  --expect-digest 不符或 work state 相对 record 漂移→stale NF-HND-004；不修复不重建。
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

from . import action_chain as ac
from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict
from .errors import AppError
from .io_utils import write_bytes_atomic
from .paths import schema_dir

PACK_SCHEMA = "nf-handoff-pack/1"
IMPORT_RECORD_SCHEMA = "nf-handoff-import-record/1"
IMPORT_SCHEMA = "nf-handoff-import/1"
EXPORT_SCHEMA = "nf-handoff-export/1"
SHOW_SCHEMA = "nf-handoff-show/1"
BRIEF_SCHEMA = "nf-handoff-brief/1"
LIST_SCHEMA = "nf-handoff-list/1"
ACCEPT_SCHEMA = "nf-handoff-accept/1"
RESUME_SCHEMA = "nf-handoff-resume/1"
VERIFY_SCHEMA = "nf-handoff-verify/1"

HANDOFFS_DIR = "handoffs"
PACK_DIR = "pack"
WORK_DIR = "work"
RECORD_NAME = "record.json"
PACK_NAME = "handoff.json"

PACK_RE = re.compile(r"^hfp_[0-9a-f]{16}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
ROLE_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
BASE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
MACHINE_RE = re.compile(
    r"(^|[^a-z0-9])(ai|ai\.|a\.i\.|bot|model|gpt|llm|agent|machine|auto|system|robot|assistant|claude|deepseek)([^a-z0-9]|$)"
)

MAX_TEXT = 1000
MAX_BY = 120
MAX_FILES = 33
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_HISTORY = 4000
SUMMARY_LIMIT = 320

STALE_CODES = {"expected_digest_mismatch", "state_digest_mismatch"}

SCHEMA_FILES = {
    "pack": "nf-handoff-pack.schema.json",
    "record": "nf-handoff-import-record.schema.json",
    "export": "nf-handoff-export.schema.json",
    "import": "nf-handoff-import.schema.json",
    "accept": "nf-handoff-accept.schema.json",
    "resume": "nf-handoff-resume.schema.json",
    "show": "nf-handoff-show.schema.json",
    "brief": "nf-handoff-brief.schema.json",
    "list": "nf-handoff-list.schema.json",
    "verify": "nf-handoff-verify.schema.json",
}

_FIX = {
    "NF-HND-001": "按 nf handoff --help 与 app/schema/handoff/ closed schema 修正输入：export 需有效未完成 action chain 与 --out；--by 非空<=120；--attach ROLE=PATH 的 ROLE 为小写 [a-z][a-z0-9_]{0,31} 且 PATH 为可读普通文件；--at 为 UTC YYYY-MM-DDTHH:MM:SSZ；--expect-digest 为 64 位小写 hex；accept 需 --confirm + 具名人类 --by + 非空 --reason",
    "NF-HND-002": "核对 --root 与目标：pack 目录/handoff.json、handoff id（hfp_<16hex>）、handoffs/<id>/record.json、或来源 action chain 必须存在、是普通文件、可读且为严格 JSON（禁 BOM/重复键/浮点）；缺失/坏文件不创建不编造",
    "NF-HND-003": "不要手改交接包/record/work state；用 nf handoff verify 目标 看 issues[].code/path 定位：pack_digest/manifest_digest/id/files sha256+bytes/state 语义/SBAR/task/source/record_digest/history/acceptance/state_digests 任一被改都会检出；本工具不自动修复不重建",
    "NF-HND-004": "stale：--expect-digest 与当前 pack_digest/record_digest 不一致（读到旧版本），或导入的 work state 字节相对 record.state_digests 被改动（未记录的漂移）；重新 show/verify 取最新摘要；被改的 work state 不能直接续跑，需还原或重新 import 新包；零写",
    "NF-HND-005": "人工闸/状态机拒绝（零写）：accept 需显式 --confirm + 具名人类 --by（拒绝机器/模型/自动样身份）+ 非空 --reason；仅 awaiting_acceptance 可 accept；accept 之前 resume 一律拒绝；accepted 后 resume 仅从导入 cursor 当前步继续；已完成/非 paused 链无可续跑步",
    "NF-HND-006": "冲突（零写）：同一 handoff id 已存在且内容（pack_digest/work/record）不同，不覆盖不合并；export 目标已存在且不是同一有效交接包；用新目录/新 --at 重新导出并在新 root 导入",
    "NF-HND-007": "来源任务不是可交接的未完成任务（零写）：仅 paused 且 cursor 指向 ready 步、仍有剩余步骤的 action chain 可导出；completed/failed 链不在交接范围（failed 先在来源用 nf action-chain rollback 处理后再导出）",
}


def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=_FIX.get(code, "按 nf handoff --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _at(at: Any, what: str = "--at") -> str:
    if at is None:
        return now_iso()
    if not isinstance(at, str) or not AT_RE.fullmatch(at.strip()):
        _err("NF-HND-001", "%s 必须为 UTC ISO YYYY-MM-DDTHH:MM:SSZ（实际 %r）" % (what, at), path="$.at")
    return at.strip()


def _by(value: Any, what: str = "--by") -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > MAX_BY:
        _err("NF-HND-001", "%s 必须是非空字符串（<=%d）" % (what, MAX_BY), path="$.by")
    return value.strip()


def _norm_expect(expect_digest: Any) -> str | None:
    if expect_digest is None:
        return None
    if not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest.strip()):
        _err("NF-HND-001", "--expect-digest 必须是 64 位小写十六进制 sha256", path="$.expect_digest")
    return expect_digest.strip()


def _normalize_human(raw: Any, what: str = "by") -> dict:
    if isinstance(raw, str):
        text = raw.strip()
        if not text or len(text) > MAX_BY:
            _err("NF-HND-005", "%s 必须是非空具名人类标识（<=%d），缺/空/类型错拒绝；零写" % (what, MAX_BY), path="$.by")
        if MACHINE_RE.search(text.lower()):
            _err("NF-HND-005", "%s=%r 看起来是机器/模型/自动身份；accept 只接受具名人类 principal；零写" % (what, text), path="$.by")
        return {"id": text, "kind": "human", "name": text}
    if isinstance(raw, dict):
        allowed = {"id", "kind", "name", "role"}
        extra = set(raw) - allowed
        if extra:
            _err("NF-HND-005", "%s 含未知字段：%s；只允许 id/kind/name/role；零写" % (what, sorted(extra)), path="$.by")
        if raw.get("kind") != "human":
            _err("NF-HND-005", "%s.kind 必须是 human（实际 %r）；机器/模型/自动身份拒绝；零写" % (what, raw.get("kind")), path="$.by.kind")
        ident = raw.get("id")
        name = raw.get("name", ident)
        if not isinstance(ident, str) or not ident.strip() or len(ident) > MAX_BY:
            _err("NF-HND-005", "%s.id 必须是非空具名人类标识（<=%d）；零写" % (what, MAX_BY), path="$.by.id")
        if not isinstance(name, str) or not name.strip() or len(name) > MAX_BY:
            _err("NF-HND-005", "%s.name 必须是非空字符串（<=%d）；零写" % (what, MAX_BY), path="$.by.name")
        ident = ident.strip()
        name = name.strip()
        if MACHINE_RE.search((ident + " " + name).lower()):
            _err("NF-HND-005", "%s 持有机器/模型/自动身份特征；只接受具名人类 principal；零写" % what, path="$.by")
        out: dict[str, Any] = {"id": ident, "kind": "human", "name": name}
        role = raw.get("role")
        if role is not None:
            if not isinstance(role, str) or not role.strip() or len(role) > 80:
                _err("NF-HND-005", "%s.role 必须是非空字符串（<=80）；零写" % what, path="$.by.role")
            out["role"] = role.strip()
        return out
    _err("NF-HND-005", "%s 缺失或类型非法（需具名人类字符串或 {id,kind:'human',name} 对象）；零写" % what, path="$.by")
    return {}  # pragma: no cover


def _human_actor_ok(raw: Any) -> bool:
    try:
        a = _normalize_human(raw)
    except AppError:
        return False
    return isinstance(a, dict) and a.get("kind") == "human"


def _reason(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip() or len(raw.strip()) > MAX_TEXT:
        _err("NF-HND-005", "--reason 必须是非空原因（<=%d）；零写" % MAX_TEXT, path="$.reason")
    return raw.strip()


def _actor(raw: Any, *, default: str | None = None) -> dict:
    if raw is None:
        if default is None:
            _err("NF-HND-001", "--by 缺失", path="$.by")
        raw = default
    if isinstance(raw, str):
        text = raw.strip()
        if not text or len(text) > MAX_BY:
            _err("NF-HND-001", "--by 必须是非空字符串（<=%d）" % MAX_BY, path="$.by")
        return {"id": text, "kind": "agent", "name": text}
    if isinstance(raw, dict):
        ident = raw.get("id")
        name = raw.get("name", ident)
        kind = raw.get("kind", "agent")
        if not isinstance(ident, str) or not ident.strip() or len(ident) > MAX_BY:
            _err("NF-HND-001", "by.id 必须是非空字符串（<=%d）" % MAX_BY, path="$.by.id")
        if not isinstance(name, str) or not name.strip() or len(name) > MAX_BY:
            _err("NF-HND-001", "by.name 必须是非空字符串（<=%d）" % MAX_BY, path="$.by.name")
        if kind not in ("agent", "human", "system", "tool"):
            _err("NF-HND-001", "by.kind 必须为 agent|human|system|tool", path="$.by.kind")
        return {"id": ident.strip(), "kind": kind, "name": name.strip()}
    _err("NF-HND-001", "by 类型非法", path="$.by")
    return {}  # pragma: no cover


# --------------------------------------------------------------------------- schema validation

_VALIDATORS: dict[str, Draft202012Validator] = {}


def _validator(key: str) -> Draft202012Validator:
    v = _VALIDATORS.get(key)
    if v is None:
        path = schema_dir() / "handoff" / SCHEMA_FILES[key]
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
        _err("NF-HND-001", "%s 不符合 closed schema：%s %s" % (what, f["path"], f["reason"]), path=f["path"])


# --------------------------------------------------------------------------- SBAR derivation / ids

def _output_summary(step: dict) -> str:
    out = step.get("output")
    if out is None:
        return ""
    try:
        text = json.dumps(out, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return ""
    return text if len(text) <= SUMMARY_LIMIT else text[: SUMMARY_LIMIT - 1] + "…"


def _derive_task(chain: dict) -> dict:
    steps = [s for s in (chain.get("steps") or []) if isinstance(s, dict)]
    counts = {"pending": 0, "ready": 0, "done": 0, "failed": 0}
    for s in steps:
        st = s.get("status")
        if st in counts:
            counts[st] += 1
    title = chain.get("title") if isinstance(chain.get("title"), str) else ""
    tref = chain.get("task_ref") if isinstance(chain.get("task_ref"), str) else None
    cursor = chain.get("cursor") if _is_int(chain.get("cursor")) else 0
    hist = chain.get("history") if isinstance(chain.get("history"), list) else []
    return {
        "title": title,
        "task_ref": tref,
        "status": chain.get("status") if isinstance(chain.get("status"), str) else "",
        "cursor": cursor,
        "total_steps": len(steps),
        "done": counts["done"],
        "ready": counts["ready"],
        "pending": counts["pending"],
        "failed": counts["failed"],
        "history_count": len(hist),
        "created_at": chain.get("created_at") if isinstance(chain.get("created_at"), str) else "",
        "updated_at": chain.get("updated_at") if isinstance(chain.get("updated_at"), str) else "",
    }


def derive_sbar(chain: dict, attachments: Any = ()) -> dict:
    """由 action chain 当前状态 + 附加上下文原样字节自动派生结构化 SBAR（确定性；verify 复算同一函数）。"""
    steps = [s for s in (chain.get("steps") or []) if isinstance(s, dict)]
    cursor = chain.get("cursor") if _is_int(chain.get("cursor")) else 0
    status = chain.get("status") if isinstance(chain.get("status"), str) else ""
    title = chain.get("title") if isinstance(chain.get("title"), str) else ""
    tref = chain.get("task_ref") if isinstance(chain.get("task_ref"), str) else None
    completed: list[dict] = []
    failed: list[str] = []
    for s in steps:
        if s.get("status") == "done":
            completed.append({
                "seq": s.get("seq") if _is_int(s.get("seq")) else 0,
                "id": s.get("id") if isinstance(s.get("id"), str) else "",
                "name": s.get("name") if isinstance(s.get("name"), str) else "",
                "type": s.get("type") if isinstance(s.get("type"), str) else "",
                "attempt": s.get("attempt") if _is_int(s.get("attempt")) else 0,
                "input_digest": s.get("input_digest") if isinstance(s.get("input_digest"), str) else "",
                "output_digest": s.get("output_digest") if isinstance(s.get("output_digest"), str) else "",
                "output_summary": _output_summary(s),
            })
        elif s.get("status") == "failed":
            err = s.get("error") if isinstance(s.get("error"), dict) else {}
            failed.append("step #%s「%s」failed: %s" % (s.get("seq"), s.get("name"), err.get("reason", "unknown")))
    current = None
    if 0 <= cursor < len(steps) and status != "completed":
        s = steps[cursor]
        current = {
            "seq": s.get("seq") if _is_int(s.get("seq")) else 0,
            "id": s.get("id") if isinstance(s.get("id"), str) else "",
            "name": s.get("name") if isinstance(s.get("name"), str) else "",
            "type": s.get("type") if isinstance(s.get("type"), str) else "",
            "status": s.get("status") if isinstance(s.get("status"), str) else "",
        }
    remaining = sum(1 for s in steps if s.get("status") in ("ready", "pending", "failed"))
    open_q: list[str] = []
    block_q: list[str] = []
    contexts: list[dict] = []
    for path, role, raw in attachments:
        info = {"path": path, "role": role, "task_id": None, "complete": None, "open_count": 0, "blocking_count": 0}
        try:
            obj = loads_strict(raw)
        except (JsonParseError, TypeError, ValueError):
            obj = None
        if isinstance(obj, dict):
            if isinstance(obj.get("task_id"), str):
                info["task_id"] = obj["task_id"]
            if isinstance(obj.get("complete"), bool):
                info["complete"] = obj["complete"]
            oq = obj.get("open_questions") if isinstance(obj.get("open_questions"), list) else []
            bq = obj.get("blocking_questions") if isinstance(obj.get("blocking_questions"), list) else []
            oq = [q for q in oq if isinstance(q, str)]
            bq = [q for q in bq if isinstance(q, str)]
            info["open_count"] = len(oq)
            info["blocking_count"] = len(bq)
            for q in oq:
                if q not in open_q:
                    open_q.append(q)
            for q in bq:
                if q not in block_q:
                    block_q.append(q)
        contexts.append(info)
    blockers = list(failed)
    if block_q:
        blockers.append("clarification blocking: %d open blocking question(s): %s" % (len(block_q), ", ".join(block_q)))
    tref_part = (" (" + tref + ")") if tref else ""
    situation = "AI 任务「%s」%s：状态=%s，cursor=%d，已完成 %d/%d 步，剩余 %d 步。" % (
        title, tref_part, status, cursor, len(completed), len(steps), remaining)
    chain_hist = chain.get("history") if isinstance(chain.get("history"), list) else []
    background = {
        "completed": completed,
        "total_steps": len(steps),
        "done_count": len(completed),
        "history_count": len(chain_hist),
    }
    assessment = {
        "status": status,
        "cursor": cursor,
        "current_step": current,
        "remaining_count": remaining,
        "blockers": blockers,
        "open_questions": open_q,
        "blocking_questions": block_q,
        "contexts": contexts,
    }
    if status == "completed":
        rec = "任务已完成（%d/%d 步 done），无需继续；交接关闭。" % (len(completed), len(steps))
    elif current is None:
        rec = "无当前可执行步（状态=%s）；需人工检查。" % status
    else:
        cur_idx = cursor
        rest = [s for s in steps[cur_idx + 1:] if isinstance(s, dict)]
        rest_txt = "、".join("#%s %s [%s]" % (s.get("seq"), s.get("name"), s.get("type")) for s in rest)
        if block_q:
            prefix = "先向具名人类澄清阻塞问题（%s），并人工确认交接（accept --confirm --by <human> --reason <原因>）；" % ", ".join(block_q)
        else:
            prefix = "人工确认交接（accept --confirm --by <human> --reason <原因>）后，"
        tail = ("，随后依次执行 " + rest_txt) if rest_txt else "（这是最后一步）"
        rec = prefix + "resume 从第 %s 步「%s」[%s] 继续" % (current["seq"], current["name"], current["type"]) + tail + "；不要重跑已完成前序（%d 步 done）。" % len(completed)
    return {"situation": situation, "background": background, "assessment": assessment, "recommendation": rec}


def _manifest_digest(files: list[dict]) -> str:
    return digest({"schema": "nf-handoff-manifest/1", "files": files})


def _pack_id(source: dict, files: list[dict]) -> str:
    return "hfp_" + digest({"schema": "nf-handoff-pack-id/1", "source": source, "files": files})[:16]


def _seal_pack(doc: dict) -> dict:
    doc["manifest_digest"] = _manifest_digest(doc["files"])
    doc["pack_digest"] = digest({k: v for k, v in doc.items() if k != "pack_digest"})
    return doc


# --------------------------------------------------------------------------- path helpers

def _safe_join(base: Path, rel: Any) -> Path | None:
    if not isinstance(rel, str) or not rel or "\\" in rel or rel.startswith("/") or ":" in rel:
        return None
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    try:
        p = (base / rel).resolve()
        p.relative_to(base.resolve())
    except (ValueError, OSError):
        return None
    return p


def _read_strict_file(path: Path, code: str, what: str) -> Any:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err(code, "%s 不存在/不可读：%s（%s）" % (what, path, exc), path=str(path))
    try:
        return loads_strict(raw)
    except JsonParseError as exc:
        _err(code, "%s 不是合法严格 JSON（可能被改/坏文件）：%s：%s" % (what, path, exc), path=str(path))


def _pack_dir_of(target: Any) -> Path:
    p = Path(str(target)).expanduser()
    if p.is_dir():
        return p.resolve()
    if p.is_file() and p.name == PACK_NAME:
        return p.parent.resolve()
    _err("NF-HND-002", "交接包不存在或不是普通文件/目录：%s（需 pack 目录或 handoff.json）" % p, path=str(target))
    return p  # pragma: no cover


# --------------------------------------------------------------------------- verify

def _issue(issues: list[dict], code: str, path: str, reason: str) -> None:
    issues.append({"code": code, "path": path, "reason": str(reason)[:400]})


def render_verify(res: dict) -> str:
    kind = res.get("target_kind")
    head = "handoff verify %s %s state=%s pack_digest=%s" % (kind, res.get("handoff_id", ""), res.get("state"), res.get("pack_digest", ""))
    if res.get("record_digest"):
        head += " record_digest=%s" % res["record_digest"]
    if res.get("handoff_status"):
        head += " handoff_status=%s" % res["handoff_status"]
    lines = [head, "issues=%d errors=%d stale=%d" % (len(res.get("issues") or []), (res.get("counts") or {}).get("errors", 0), (res.get("counts") or {}).get("stale", 0))]
    for i in (res.get("issues") or [])[:40]:
        lines.append("issue %s @ %s: %s" % (i.get("code"), i.get("path"), i.get("reason")))
    return "\n".join(lines)


def _finish_verify(kind: str, handoff_id: str, pack_digest: str, record_digest: str | None, handoff_status: str | None, issues: list[dict], checks: dict) -> dict:
    hard = [i for i in issues if i["code"] not in STALE_CODES]
    stale = [i for i in issues if i["code"] in STALE_CODES]
    state = "invalid" if hard else ("stale" if stale else "valid")
    out = {
        "schema": VERIFY_SCHEMA,
        "target_kind": kind,
        "handoff_id": handoff_id,
        "pack_digest": pack_digest,
        "record_digest": record_digest,
        "handoff_status": handoff_status,
        "state": state,
        "valid": state == "valid",
        "stale": state == "stale",
        "counts": {"errors": len(hard), "stale": len(stale), "issues": len(issues)},
        "checks": checks,
        "issues": issues,
        "human": "",
    }
    out["human"] = render_verify(out)
    out["verify_digest"] = digest(out)
    return out


def _check_chain_doc(root: Path, raw: bytes, rel: str, *, require_unfinished: bool) -> tuple[bool, dict | None, list[dict]]:
    """返回 (ok, doc, issues)。用 V7-55 action_chain._verify_chain 复算语义。"""
    issues: list[dict] = []
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _issue(issues, "state_json_invalid", "$.files", "state 不是合法严格 JSON：%s" % exc)
        return False, None, issues
    if not isinstance(doc, dict):
        _issue(issues, "state_invalid", "$.files", "state 不是 JSON 对象")
        return False, None, issues
    rep = ac._verify_chain(root, doc, rel)
    if rep["state"] != "valid":
        first = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "invalid"}
        _issue(issues, "state_invalid", "$.files." + str(first.get("path")), "action chain 复算失败：%s %s" % (first.get("code"), first.get("reason")))
        return False, doc, issues
    if require_unfinished:
        steps = doc.get("steps") if isinstance(doc.get("steps"), list) else []
        cur = doc.get("cursor")
        if doc.get("status") != "paused" or not _is_int(cur) or not (0 <= cur < len(steps)) or steps[cur].get("status") != "ready":
            _issue(issues, "state_not_unfinished", "$.files", "来源 action chain 不是 paused 且 cursor 指向 ready 步的未完成任务（status=%r cursor=%r）" % (doc.get("status"), cur))
            return False, doc, issues
    return True, doc, issues


def _verify_pack_at(pack_dir: Path, expect_digest: str | None = None) -> dict:
    """只读复算 pack：返回 nf-handoff-verify/1（缺失/坏 JSON raise NF-HND-002；其余问题进 report）。"""
    base = _pack_dir_of(pack_dir)
    pack_path = base / PACK_NAME
    if not pack_path.is_file():
        _err("NF-HND-002", "交接包缺少 handoff.json：%s" % pack_path, path=str(pack_path))
    try:
        raw = pack_path.read_bytes()
    except OSError as exc:
        _err("NF-HND-002", "交接包 handoff.json 不可读：%s" % exc, path=str(pack_path))
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-HND-002", "交接包 handoff.json 不是合法严格 JSON：%s" % exc, path=str(pack_path))
    issues: list[dict] = []
    checks = {"schema": False, "pack_digest": False, "manifest_digest": False, "id": False, "files": False,
              "state": False, "sbar": False, "task": False, "source": False, "expected_digest": True}
    if not isinstance(doc, dict):
        _issue(issues, "schema_invalid", "$", "pack 不是 JSON 对象")
        return _finish_verify("pack", "", "", None, None, issues, checks)
    sch = _schema_issues("pack", doc)
    for i in sch:
        issues.append(i)
    checks["schema"] = not sch
    # digests
    try:
        calc_pack = digest({k: v for k, v in doc.items() if k != "pack_digest"})
    except CanonicalError:
        calc_pack = ""
    checks["pack_digest"] = bool(calc_pack) and doc.get("pack_digest") == calc_pack
    if not checks["pack_digest"]:
        _issue(issues, "pack_digest_mismatch", "$.pack_digest", "pack_digest 与重算不符：记录 %r 重算 %s" % (doc.get("pack_digest"), calc_pack))
    files = doc.get("files") if isinstance(doc.get("files"), list) else []
    manifest_ok = False
    if isinstance(doc.get("files"), list):
        try:
            manifest_ok = doc.get("manifest_digest") == _manifest_digest(files)
        except (CanonicalError, TypeError):
            manifest_ok = False
    checks["manifest_digest"] = manifest_ok
    if not manifest_ok:
        _issue(issues, "manifest_digest_mismatch", "$.manifest_digest", "manifest_digest 与 files 重算不符")
    src = doc.get("source") if isinstance(doc.get("source"), dict) else {}
    calc_id = ""
    try:
        if isinstance(src.get("chain_id"), str) and isinstance(src.get("chain_digest"), str) and isinstance(doc.get("files"), list):
            calc_id = _pack_id({"kind": "action_chain", "chain_id": src["chain_id"], "chain_digest": src["chain_digest"]}, files)
    except (CanonicalError, TypeError):
        calc_id = ""
    checks["id"] = bool(calc_id) and doc.get("id") == calc_id
    if not checks["id"]:
        _issue(issues, "id_mismatch", "$.id", "pack id 与 source+files 公式不符：记录 %r 重算 %r" % (doc.get("id"), calc_id))
    # files on disk
    files_ok = True
    actual_files: set[str] = set()
    symlink_files: set[str] = set()
    if base.is_dir():
        for p in base.rglob("*"):
            if p.is_file():
                r = p.relative_to(base).as_posix()
                if p.is_symlink():
                    symlink_files.add(r)
                if r != PACK_NAME:
                    actual_files.add(r)
    listed: list[str] = []
    entries: list[tuple[dict, str, bytes | None]] = []
    for i, f in enumerate(files):
        if not isinstance(f, dict):
            _issue(issues, "file_entry_invalid", "$.files[%d]" % i, "files 条目不是对象")
            files_ok = False
            continue
        rel = f.get("path")
        if not isinstance(rel, str) or _safe_join(base, rel) is None:
            _issue(issues, "file_path_invalid", "$.files[%d].path" % i, "非法/越界 path：%r" % (rel,))
            files_ok = False
            continue
        if rel in listed:
            _issue(issues, "file_duplicate", "$.files[%d].path" % i, "重复 path：%s" % rel)
            files_ok = False
            continue
        listed.append(rel)
        p = _safe_join(base, rel)
        assert p is not None
        data: bytes | None = None
        if p.is_symlink():
            _issue(issues, "file_symlink", "$.files[%d].path" % i, "不接受符号链接：%s" % rel)
            files_ok = False
        elif not p.is_file():
            _issue(issues, "file_missing", "$.files[%d].path" % i, "列出的文件缺失：%s" % rel)
            files_ok = False
        else:
            try:
                data = p.read_bytes()
            except OSError as exc:
                _issue(issues, "file_unreadable", "$.files[%d].path" % i, "文件不可读：%s：%s" % (rel, exc))
                files_ok = False
            if data is not None:
                import hashlib
                sha = hashlib.sha256(data).hexdigest()
                if sha != f.get("sha256"):
                    _issue(issues, "file_digest_mismatch", "$.files[%d].sha256" % i, "文件 sha256 不符：%s 记录 %r 实际 %s" % (rel, f.get("sha256"), sha))
                    files_ok = False
                if len(data) != f.get("bytes"):
                    _issue(issues, "file_bytes_mismatch", "$.files[%d].bytes" % i, "文件 bytes 不符：%s 记录 %r 实际 %d" % (rel, f.get("bytes"), len(data)))
                    files_ok = False
        entries.append((f, rel, data))
    extra = sorted(actual_files - set(listed))
    for r in extra:
        _issue(issues, "unexpected_file", "$.files", "未在 manifest 列出的文件：%s" % r)
        files_ok = False
    for r in sorted(symlink_files):
        _issue(issues, "file_symlink", "$.files", "pack 内不接受符号链接：%s" % r)
        files_ok = False
    expected_count = len(listed) + 1  # files + handoff.json
    actual_count = len(actual_files) + 1
    if actual_count != expected_count:
        _issue(issues, "file_count_mismatch", "$.files", "文件数量不符：manifest %d（含 handoff.json）实际 %d" % (expected_count, actual_count))
        files_ok = False
    if len(listed) > MAX_FILES:
        _issue(issues, "file_count_mismatch", "$.files", "files 超过 %d 上限" % MAX_FILES)
        files_ok = False
    checks["files"] = files_ok
    # action chain state + derived SBAR/task/source
    chain_entries = [e for e in entries if isinstance(e[0].get("role"), str) and e[0].get("role") == "action_chain"]
    attachments = [(rel, str(f.get("role")), data) for f, rel, data in entries if f.get("role") != "action_chain" and data is not None]
    if len(chain_entries) != 1:
        _issue(issues, "action_chain_missing", "$.files", "必须恰好有 1 个 role=action_chain 的 state 文件（实际 %d）" % len(chain_entries))
    else:
        f, rel, data = chain_entries[0]
        if rel != "state/action-chains/%s.json" % src.get("chain_id"):
            _issue(issues, "state_path_mismatch", "$.files", "action_chain 文件 path 应为 state/action-chains/<chain_id>.json（实际 %s）" % rel)
        if data is not None:
            ok, chain_doc, cissues = _check_chain_doc(base, data, rel, require_unfinished=True)
            issues.extend(cissues)
            if ok and chain_doc is not None:
                checks["state"] = True
                # source
                src_ok = (src.get("kind") == "action_chain" and src.get("chain_id") == chain_doc.get("id")
                          and src.get("chain_digest") == chain_doc.get("chain_digest"))
                checks["source"] = src_ok
                if not src_ok:
                    _issue(issues, "source_mismatch", "$.source", "source 与 state 的 chain id/digest 不符")
                task = _derive_task(chain_doc)
                checks["task"] = doc.get("task") == task
                if not checks["task"]:
                    _issue(issues, "task_mismatch", "$.task", "task 与 state 复算不符")
                sbar = derive_sbar(chain_doc, attachments)
                checks["sbar"] = doc.get("sbar") == sbar
                if not checks["sbar"]:
                    _issue(issues, "sbar_mismatch", "$.sbar", "SBAR 与 state/context 复算不符（不是由真实状态派生的）")
            elif chain_doc is not None:
                checks["state"] = False
    # expected digest
    if expect_digest is not None and doc.get("pack_digest") != expect_digest:
        _issue(issues, "expected_digest_mismatch", "$.pack_digest", "pack handle stale：--expect-digest=%s 当前 pack_digest=%r" % (expect_digest, doc.get("pack_digest")))
        checks["expected_digest"] = False
    hid = doc.get("id") if isinstance(doc.get("id"), str) else ""
    pd = doc.get("pack_digest") if isinstance(doc.get("pack_digest"), str) else ""
    return _finish_verify("pack", hid, pd, None, None, issues, checks)


def _load_record(root: Path, hid: Any) -> tuple[Path, dict, bytes]:
    root = Path(root).resolve()
    if not isinstance(hid, str) or not PACK_RE.fullmatch(hid):
        _err("NF-HND-002", "handoff id 非法/不存在：%r（需 hfp_<16hex>）" % (hid,), path=str(hid))
    base = root / HANDOFFS_DIR / hid
    rp = base / RECORD_NAME
    if not rp.is_file():
        _err("NF-HND-002", "导入记录不存在或不是普通文件：%s（先 nf handoff import PACK --root ROOT）" % rp, path=str(hid))
    try:
        raw = rp.read_bytes()
    except OSError as exc:
        _err("NF-HND-002", "导入记录不可读：%s：%s" % (rp, exc), path=str(hid))
    try:
        rec = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-HND-002", "导入记录不是合法严格 JSON（坏文件/被截断）：%s" % exc, path=str(hid))
    return rp, rec, raw


def _state_entry_by_path(items: Any, rel: Any) -> dict | None:
    if not isinstance(items, list) or not isinstance(rel, str):
        return None
    for it in items:
        if isinstance(it, dict) and it.get("path") == rel:
            return it
    return None


def _verify_imported(root: Path, hid: Any, expect_digest: str | None = None) -> dict:
    root = Path(root).resolve()
    rp, rec, raw = _load_record(root, hid)
    issues: list[dict] = []
    checks = {"schema": False, "record_digest": False, "pack": False, "files": False, "state": False,
              "state_digests": False, "history": False, "acceptance": False, "expected_digest": True}
    if not isinstance(rec, dict):
        _issue(issues, "schema_invalid", "$", "导入记录不是 JSON 对象")
        return _finish_verify("imported", str(hid), "", "", None, issues, checks)
    sch = _schema_issues("record", rec)
    for i in sch:
        issues.append(i)
    checks["schema"] = not sch
    base = root / HANDOFFS_DIR / str(hid)
    try:
        calc = digest({k: v for k, v in rec.items() if k != "record_digest"})
    except CanonicalError:
        calc = ""
    checks["record_digest"] = bool(calc) and rec.get("record_digest") == calc
    if not checks["record_digest"]:
        _issue(issues, "record_digest_mismatch", "$.record_digest", "record_digest 与重算不符：记录 %r 重算 %s" % (rec.get("record_digest"), calc))
    # pack snapshot
    pack_dir = base / PACK_DIR
    pack_doc: dict | None = None
    try:
        prep = _verify_pack_at(pack_dir, None)
    except AppError as exc:
        prep = None
        _issue(issues, "pack_missing", "$.pack", "pack 快照缺失/坏文件：%s" % exc.message)
    if prep is not None:
        if prep["state"] != "valid":
            for pi in prep["issues"]:
                _issue(issues, "pack_" + str(pi["code"]), "$.pack" + str(pi.get("path", "")), str(pi.get("reason", "")))
        checks["pack"] = prep["state"] == "valid"
        try:
            pp = pack_dir / PACK_NAME
            pdoc = loads_strict(pp.read_bytes())
            if isinstance(pdoc, dict):
                pack_doc = pdoc
        except (OSError, JsonParseError):
            pack_doc = None
    if pack_doc is not None:
        checks["state_digests"] = True  # provisional; refined below
        same = (rec.get("id") == pack_doc.get("id") and rec.get("pack_digest") == pack_doc.get("pack_digest")
                and rec.get("manifest_digest") == pack_doc.get("manifest_digest") and rec.get("files") == pack_doc.get("files")
                and rec.get("source") == pack_doc.get("source") and rec.get("task") == pack_doc.get("task")
                and rec.get("sbar") == pack_doc.get("sbar"))
        if not same:
            _issue(issues, "record_pack_mismatch", "$", "record 的 id/pack_digest/manifest_digest/files/source/task/sbar 与 pack 快照不一致")
        checks["files"] = same and pack_doc.get("id") == hid
        if not checks["files"]:
            _issue(issues, "id_mismatch", "$.id", "record id 与 pack id/目录名不一致")
    else:
        checks["files"] = False
        checks["state_digests"] = False
    # history / acceptance invariants
    hist = rec.get("history") if isinstance(rec.get("history"), list) else []
    hist_ok = True
    acc_ok = True
    if not isinstance(rec.get("history"), list) or not hist:
        _issue(issues, "history_empty", "$.history", "历史为空（至少应有 import 事件）")
        hist_ok = False
    else:
        for i, e in enumerate(hist):
            if not isinstance(e, dict):
                _issue(issues, "history_entry_invalid", "$.history[%d]" % i, "history 条目不是对象")
                hist_ok = False
                continue
            if e.get("seq") != i + 1 or not _is_int(e.get("seq")):
                _issue(issues, "history_seq_mismatch", "$.history[%d].seq" % i, "history seq 必须从 1 连续（实际 %r）" % e.get("seq"))
                hist_ok = False
            try:
                hcalc = digest({k: v for k, v in e.items() if k != "entry_digest"})
            except CanonicalError:
                hcalc = ""
            if e.get("entry_digest") != hcalc:
                _issue(issues, "history_entry_digest_mismatch", "$.history[%d].entry_digest" % i, "history entry_digest 与重算不符")
                hist_ok = False
        first = hist[0] if isinstance(hist[0], dict) else {}
        pack_files_sha = [{"path": f.get("path"), "sha256": f.get("sha256"), "bytes": f.get("bytes")} for f in (pack_doc.get("files") if pack_doc else []) if isinstance(f, dict)]
        pack_files_sha.sort(key=lambda x: str(x.get("path")))
        if (first.get("action") != "import" or first.get("at") != rec.get("imported_at") or first.get("by") != rec.get("imported_by")
                or first.get("status_after") != "awaiting_acceptance" or first.get("state_digests") != pack_files_sha):
            _issue(issues, "history_import_mismatch", "$.history[0]", "首条必须是由 imported_by 在 imported_at 的 import，status_after=awaiting_acceptance 且 state_digests=pack files")
            hist_ok = False
        init_chain = None
        if pack_doc:
            try:
                for f in pack_doc.get("files", []):
                    if isinstance(f, dict) and f.get("role") == "action_chain":
                        rawc = _safe_join(pack_dir, f.get("path"))
                        if rawc is not None and rawc.is_file():
                            cd = loads_strict(rawc.read_bytes())
                            if isinstance(cd, dict):
                                init_chain = cd
            except (OSError, JsonParseError, AttributeError):
                init_chain = None
        init_cursor = _derive_task(init_chain)["cursor"] if isinstance(init_chain, dict) else (rec.get("task") or {}).get("cursor")
        acc_entries = [i for i, e in enumerate(hist) if isinstance(e, dict) and e.get("action") == "accept"]
        res_entries = [i for i, e in enumerate(hist) if isinstance(e, dict) and e.get("action") == "resume"]
        other = [i for i, e in enumerate(hist) if isinstance(e, dict) and e.get("action") not in ("import", "accept", "resume")]
        if other:
            _issue(issues, "history_action_unknown", "$.history[%d]" % other[0], "未知 history action")
            hist_ok = False
        status = rec.get("status")
        if status == "awaiting_acceptance":
            if len(hist) != 1 or acc_entries or res_entries:
                _issue(issues, "history_acceptance_mismatch", "$.history", "awaiting_acceptance 只能有 import 事件（不能有 accept/resume）")
                hist_ok = False
            if rec.get("accepted_by") is not None or rec.get("accepted_at") is not None or rec.get("reason") is not None:
                _issue(issues, "acceptance_fields_unexpected", "$", "awaiting_acceptance 不得带 accepted_by/accepted_at/reason")
                acc_ok = False
        elif status == "accepted":
            if len(hist) < 2 or len(acc_entries) != 1 or acc_entries[0] != 1 or res_entries and min(res_entries) < 2:
                _issue(issues, "history_acceptance_mismatch", "$.history", "accepted 必须 history[1] 为唯一 accept，之后只能有 resume 事件")
                hist_ok = False
            else:
                a = hist[1]
                if (a.get("confirm") is not True or a.get("status_before") != "awaiting_acceptance" or a.get("status_after") != "accepted"
                        or a.get("by") != rec.get("accepted_by") or a.get("at") != rec.get("accepted_at") or a.get("reason") != rec.get("reason")
                        or not _human_actor_ok(a.get("by")) or not isinstance(a.get("reason"), str) or not a.get("reason", "").strip()):
                    _issue(issues, "acceptance_invalid", "$.history[1]", "accept 事件必须 confirm=true + 具名人类 by + 非空 reason，且与 record.accepted_by/accepted_at/reason 一致")
                    acc_ok = False
            if not _human_actor_ok(rec.get("accepted_by")) or not isinstance(rec.get("reason"), str) or not rec.get("reason", "").strip() or not isinstance(rec.get("accepted_at"), str) or not rec.get("accepted_at"):
                _issue(issues, "acceptance_invalid", "$", "accepted 记录必须带具名人类 accepted_by、accepted_at、非空 reason")
                acc_ok = False
        else:
            _issue(issues, "acceptance_invalid", "$.status", "未知 status：%r" % (status,))
            acc_ok = False
        # walk state digests / chain digest chain across history
        prev_state = first.get("state_digests")
        prev_chain = first.get("chain_digest_after")
        prev_cursor = init_cursor
        for i, e in enumerate(hist):
            if not isinstance(e, dict) or i == 0:
                continue
            if e.get("state_digests") != prev_state:
                if e.get("action") == "accept":
                    _issue(issues, "history_state_mismatch", "$.history[%d].state_digests" % i, "accept 不改 state，state_digests 必须与上一事件一致")
                    hist_ok = False
                elif e.get("action") == "resume":
                    new_sd = e.get("state_digests")
                    old = _state_entry_by_path(prev_state, rec.get("chain_rel"))
                    new = _state_entry_by_path(new_sd, rec.get("chain_rel"))
                    if not isinstance(prev_state, list) or not isinstance(new_sd, list) or len(new_sd) != len(prev_state) or old is None or new is None:
                        _issue(issues, "history_state_mismatch", "$.history[%d].state_digests" % i, "resume 只应更新 chain_rel 一项的 sha256/bytes")
                        hist_ok = False
                    else:
                        for it in prev_state:
                            if not isinstance(it, dict) or it.get("path") == rec.get("chain_rel"):
                                continue
                            if _state_entry_by_path(new_sd, it.get("path")) != it:
                                _issue(issues, "history_state_mismatch", "$.history[%d].state_digests" % i, "resume 不应改动非 chain 文件摘要：%r" % it.get("path"))
                                hist_ok = False
            if not isinstance(e.get("state_digests"), list):
                _issue(issues, "history_state_mismatch", "$.history[%d].state_digests" % i, "state_digests 必须为数组")
                hist_ok = False
            if e.get("action") == "resume":
                if e.get("chain_digest_before") != prev_chain:
                    _issue(issues, "history_chain_mismatch", "$.history[%d].chain_digest_before" % i, "chain_digest_before 与上一事件 chain_digest_after 不衔接")
                    hist_ok = False
                prev_chain = e.get("chain_digest_after")
            else:
                if e.get("chain_digest_after") != prev_chain:
                    _issue(issues, "history_chain_mismatch", "$.history[%d].chain_digest_after" % i, "accept 不改 chain，chain_digest_after 必须与上一事件一致")
                    hist_ok = False
            prev_state = e.get("state_digests")
            if e.get("action") == "resume":
                if (not _is_int(e.get("cursor_before")) or not _is_int(e.get("cursor_after")) or e.get("cursor_after") != e.get("cursor_before") + 1
                        or prev_cursor != e.get("cursor_before") or e.get("status_before") != "paused"
                        or e.get("status_after") not in ("paused", "completed")
                        or not isinstance(e.get("step"), dict) or e["step"].get("seq") != e.get("cursor_after")
                        or not isinstance(e.get("chain_digest_after"), str) or not HEX_RE.fullmatch(str(e.get("chain_digest_after")) or "")):
                    _issue(issues, "history_resume_mismatch", "$.history[%d]" % i, "resume 事件必须前进一步（cursor+1、上一状态 paused、step.seq=cursor_after）并记录 chain_digest_after")
                    hist_ok = False
                else:
                    prev_cursor = e.get("cursor_after")
                if isinstance(e.get("step"), dict) and isinstance(rec.get("chain_id"), str) and e["step"].get("id") not in [s.get("id") for s in (init_chain or {}).get("steps", []) if isinstance(s, dict)]:
                    _issue(issues, "history_resume_mismatch", "$.history[%d].step.id" % i, "resume step.id 不在导入 chain 的步骤中")
                    hist_ok = False
        if rec.get("chain_digest") is not None and prev_chain != rec.get("chain_digest"):
            _issue(issues, "history_chain_mismatch", "$.history", "末条 chain_digest_after 与 record.chain_digest 不符")
            hist_ok = False
        if prev_state != rec.get("state_digests"):
            _issue(issues, "history_state_mismatch", "$.history", "末条 state_digests 与 record.state_digests 不符")
            hist_ok = False
        pending_cursor = prev_cursor
    checks["history"] = hist_ok and bool(hist)
    checks["acceptance"] = acc_ok
    # work state
    work_dir = base / WORK_DIR
    sds = rec.get("state_digests") if isinstance(rec.get("state_digests"), list) else []
    sd_ok = bool(sds) and isinstance(rec.get("state_digests"), list)
    listed_work: set[str] = set()
    work_data: dict[str, bytes] = {}
    if not sds:
        _issue(issues, "state_digests_empty", "$.state_digests", "state_digests 不能为空")
    for i, sd in enumerate(sds):
        if not isinstance(sd, dict):
            _issue(issues, "state_digest_invalid", "$.state_digests[%d]" % i, "state_digests 条目不是对象")
            sd_ok = False
            continue
        rel = sd.get("path")
        p = _safe_join(work_dir, rel)
        if p is None:
            _issue(issues, "state_digest_invalid", "$.state_digests[%d].path" % i, "非法 path：%r" % (rel,))
            sd_ok = False
            continue
        if rel in listed_work:
            _issue(issues, "state_digest_invalid", "$.state_digests[%d].path" % i, "重复 path：%s" % rel)
            sd_ok = False
            continue
        listed_work.add(rel)
        if not p.is_file() or p.is_symlink():
            _issue(issues, "work_file_missing", "$.state_digests[%d]" % i, "work 文件缺失或非普通文件：%s" % rel)
            sd_ok = False
            continue
        try:
            data = p.read_bytes()
        except OSError as exc:
            _issue(issues, "work_file_unreadable", "$.state_digests[%d]" % i, "work 文件不可读：%s" % exc)
            sd_ok = False
            continue
        work_data[rel] = data
        import hashlib
        sha = hashlib.sha256(data).hexdigest()
        if sha != sd.get("sha256") or len(data) != sd.get("bytes"):
            _issue(issues, "state_digest_mismatch", "$.state_digests[%d]" % i, "导入的 work state 字节相对 record.state_digests 漂移：%s 记录 sha256=%s bytes=%r 实际 sha256=%s bytes=%d" % (rel, sd.get("sha256"), sd.get("bytes"), sha, len(data)))
            sd_ok = False
    # extra work files
    if work_dir.is_dir():
        actual_work: set[str] = set()
        work_symlinks: set[str] = set()
        for p in work_dir.rglob("*"):
            if p.is_file():
                r = p.relative_to(work_dir).as_posix()
                actual_work.add(r)
                if p.is_symlink():
                    work_symlinks.add(r)
        for r in sorted(actual_work - listed_work):
            _issue(issues, "work_unexpected_file", "$.state_digests", "work 目录存在未记录的额外文件：%s" % r)
            sd_ok = False
        for r in sorted(work_symlinks):
            _issue(issues, "work_file_missing", "$.state_digests", "work 不接受符号链接：%s" % r)
            sd_ok = False
    else:
        _issue(issues, "work_missing", "$.state_digests", "work 目录缺失")
        sd_ok = False
    checks["state_digests"] = sd_ok and not any(i["code"] in ("work_file_missing", "work_unexpected_file", "state_digests_empty", "work_missing") for i in issues)
    # chain semantic verify on work
    chain_rel = rec.get("chain_rel")
    data = work_data.get(chain_rel) if isinstance(chain_rel, str) else None
    work_chain: dict | None = None
    if data is None:
        _issue(issues, "state_invalid", "$.work", "work 中缺少 chain_rel 对应的 action chain：%r" % (chain_rel,))
    else:
        rel_root = HANDOFFS_DIR + "/" + str(hid) + "/" + WORK_DIR + "/" + str(chain_rel)
        ok, chain_doc, cissues = _check_chain_doc(root, data, rel_root, require_unfinished=False)
        issues.extend(cissues)
        checks["state"] = ok
        if ok and chain_doc is not None:
            work_chain = chain_doc
            if isinstance(chain_doc.get("steps"), list) and len(chain_doc.get("steps")) > 0:
                if not isinstance(chain_rel, str) or chain_rel != "state/action-chains/%s.json" % chain_doc.get("id"):
                    _issue(issues, "state_path_mismatch", "$.chain_rel", "chain_rel 与 work chain id 不符：%r" % (chain_rel,))
                    checks["state"] = False
            else:
                checks["state"] = False
            if rec.get("chain_path") != "handoffs/%s/work/%s" % (hid, chain_rel):
                _issue(issues, "state_path_mismatch", "$.chain_path", "chain_path 必须为 handoffs/<id>/work/<chain_rel>")
                checks["state"] = False
            if rec.get("chain_digest") != chain_doc.get("chain_digest"):
                _issue(issues, "state_chain_digest_mismatch", "$.chain_digest", "record.chain_digest 与 work chain.chain_digest 不符")
                checks["state"] = False
            if checks["history"]:
                last_after = hist[-1].get("chain_digest_after") if isinstance(hist[-1], dict) else None
                if last_after != chain_doc.get("chain_digest"):
                    _issue(issues, "state_chain_digest_mismatch", "$.chain_digest", "work chain.chain_digest 与末条 history.chain_digest_after 不符")
                    checks["state"] = False
                last_cursor = hist[-1].get("cursor_after") if isinstance(hist[-1], dict) and hist[-1].get("action") == "resume" else init_cursor
                if last_cursor != chain_doc.get("cursor"):
                    _issue(issues, "state_cursor_mismatch", "$.cursor", "work chain.cursor=%r 与 history 末态 cursor=%r 不符" % (chain_doc.get("cursor"), last_cursor))
                    checks["state"] = False
    # expected digest
    if expect_digest is not None and rec.get("record_digest") != expect_digest:
        _issue(issues, "expected_digest_mismatch", "$.record_digest", "handoff handle stale：--expect-digest=%s 当前 record_digest=%r" % (expect_digest, rec.get("record_digest")))
        checks["expected_digest"] = False
    pd = rec.get("pack_digest") if isinstance(rec.get("pack_digest"), str) else ""
    rd = rec.get("record_digest") if isinstance(rec.get("record_digest"), str) else ""
    return _finish_verify("imported", str(hid), pd, rd, rec.get("status") if isinstance(rec.get("status"), str) else None, issues, checks)


def _resolve_target(root: Any, target: Any) -> tuple[str, Any]:
    t = str(target or "").strip()
    p = Path(t).expanduser()
    try:
        exists = p.exists()
    except OSError:
        exists = False
    if exists:
        if p.is_file():
            if p.name == RECORD_NAME:
                return "imported", (p.parent.parent.parent.resolve(), p.parent.name)
            if p.name == PACK_NAME:
                return "pack", p.parent.resolve()
            if (p.parent / PACK_NAME).is_file():
                return "pack", p.parent.resolve()
        elif p.is_dir():
            if (p / PACK_NAME).is_file():
                return "pack", p.resolve()
            if (p / RECORD_NAME).is_file():
                return "imported", (p.parent.parent.resolve(), p.name)
    if PACK_RE.fullmatch(t):
        return "imported", (Path(root).resolve(), t)
    _err("NF-HND-002", "handoff 目标不存在或不可读：%r（用 hfp_<16hex> id、交接包目录、handoff.json 或 record.json）" % (t,), path=t)
    return "", None  # pragma: no cover


def verify(root: Any, target: Any = None, *, expect_digest: Any = None) -> dict:
    exp = _norm_expect(expect_digest)
    if target is None:
        target = root
    kind, obj = _resolve_target(root, target)
    if kind == "pack":
        return _verify_pack_at(obj, exp)
    r, hid = obj
    return _verify_imported(r, hid, exp)


# --------------------------------------------------------------------------- export

def _export_result(pack: dict, pack_dir: str, *, written: bool, already: bool) -> dict:
    files = pack.get("files") if isinstance(pack.get("files"), list) else []
    sbar = pack.get("sbar") if isinstance(pack.get("sbar"), dict) else {}
    human = ["handoff export %s -> %s written=%s already=%s pack_digest=%s manifest_digest=%s files=%d" % (
        pack.get("id"), pack_dir, str(written).lower(), str(already).lower(), pack.get("pack_digest"), pack.get("manifest_digest"), len(files))]
    human.append("situation: " + str(sbar.get("situation", "")))
    bg = sbar.get("background") if isinstance(sbar.get("background"), dict) else {}
    for c in bg.get("completed", []) or []:
        human.append("done #%s %s [%s] attempt=%s output_digest=%s output=%s" % (
            c.get("seq"), c.get("name"), c.get("type"), c.get("attempt"), c.get("output_digest"), c.get("output_summary")))
    human.append("next: " + str(sbar.get("recommendation", "")))
    res = {
        "schema": EXPORT_SCHEMA,
        "action": "export",
        "written": written,
        "already": already,
        "id": pack.get("id"),
        "pack_digest": pack.get("pack_digest"),
        "manifest_digest": pack.get("manifest_digest"),
        "created_at": pack.get("created_at"),
        "by": pack.get("by"),
        "source": pack.get("source"),
        "task": pack.get("task"),
        "sbar": sbar,
        "files": files,
        "pack": pack,
        "pack_dir": pack_dir,
        "human": "\n".join(human),
    }
    return res


def export_pack(root: Any, chain_ref: Any, out_dir: Any, *, by: Any = "agent:relay", at: Any = None, attachments: Any = None) -> dict:
    """从未完成 action chain 只读导出交接包到 out_dir（必须是新目录或同一有效包）。"""
    root = Path(root).resolve()
    out = Path(out_dir).expanduser().resolve()
    by_s = _by(by)
    at_s = _at(at)
    # load + verify source chain (read-only)
    try:
        rep = ac.verify(root, chain_ref)
    except AppError as exc:
        if exc.code == "NF-ACL-002":
            _err("NF-HND-002", "来源 action chain 不存在/不可读/坏 JSON：%s" % exc.message, path=str(chain_ref))
        raise
    if rep["state"] != "valid":
        _err("NF-HND-003", "来源 action chain 完整性校验失败，拒绝导出：%s" % (rep["issues"][0] if rep["issues"] else rep["state"]), result=rep)
    try:
        chain_p, chain_doc, _rel = ac._load_chain(root, chain_ref)
    except AppError as exc:
        if exc.code == "NF-ACL-002":
            _err("NF-HND-002", "来源 action chain 不存在/不可读/坏 JSON：%s" % exc.message, path=str(chain_ref))
        raise
    if not isinstance(chain_doc, dict):
        _err("NF-HND-003", "来源 action chain 不是对象", path=str(chain_ref))
    steps = chain_doc.get("steps") if isinstance(chain_doc.get("steps"), list) else []
    cur = chain_doc.get("cursor")
    if chain_doc.get("status") != "paused" or not _is_int(cur) or not (0 <= cur < len(steps)) or steps[cur].get("status") != "ready":
        _err("NF-HND-007", "来源任务不是可交接的未完成任务：仅 paused 且 cursor 指向 ready 步、仍有剩余步骤的 action chain 可导出（status=%r cursor=%r steps=%d）" % (chain_doc.get("status"), cur, len(steps)))
    chain_id = chain_doc.get("id")
    chain_digest = chain_doc.get("chain_digest")
    if not isinstance(chain_id, str) or not isinstance(chain_digest, str):
        _err("NF-HND-003", "来源 action chain 缺少 id/chain_digest")
    try:
        chain_raw = chain_p.read_bytes()
    except OSError as exc:
        _err("NF-HND-002", "来源 action chain 不可读：%s" % exc, path=str(chain_ref))
    if len(chain_raw) > MAX_FILE_BYTES:
        _err("NF-HND-001", "来源 action chain 超过 %d bytes 上限" % MAX_FILE_BYTES)
    entries: list[tuple[str, str, bytes]] = [("state/action-chains/%s.json" % chain_id, "action_chain", chain_raw)]
    seen = {entries[0][0]}
    n_attach = 0
    for item in attachments or []:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            _err("NF-HND-001", "--attach 必须形如 ROLE=PATH", path="$.attach")
        role, pth = item
        role = str(role).strip() if isinstance(role, str) else role
        if not isinstance(role, str) or not ROLE_RE.fullmatch(role) or role == "action_chain":
            _err("NF-HND-001", "--attach 的 ROLE 必须为小写 [a-z][a-z0-9_]{0,31} 且不能是保留的 action_chain（实际 %r）" % (role,), path="$.attach")
        if not isinstance(pth, (str, Path)):
            _err("NF-HND-001", "--attach 的 PATH 非法", path="$.attach")
        p = Path(pth).expanduser()
        if not p.is_absolute():
            cand = root / p
            if cand.is_file():
                p = cand
        p = p.resolve()
        if not p.is_file():
            _err("NF-HND-001", "附加文件不存在或不是普通文件：%s" % p, path=str(pth))
        try:
            raw = p.read_bytes()
        except OSError as exc:
            _err("NF-HND-002", "附加文件不可读：%s：%s" % (p, exc), path=str(pth))
        if len(raw) > MAX_FILE_BYTES:
            _err("NF-HND-001", "附加文件超过 %d bytes 上限：%s" % (MAX_FILE_BYTES, p), path=str(pth))
        if not BASE_RE.fullmatch(p.name):
            _err("NF-HND-001", "附加文件名必须为 [A-Za-z0-9][A-Za-z0-9._-]{0,127}：%r" % p.name, path=str(pth))
        ppath = "context/%s/%s" % (role, p.name)
        if ppath in seen:
            _err("NF-HND-001", "附加文件 path 重复：%s（同一 ROLE 下文件名冲突）" % ppath, path=str(pth))
        seen.add(ppath)
        entries.append((ppath, role, raw))
        n_attach += 1
    if len(entries) > MAX_FILES - 1:
        _err("NF-HND-001", "交接包文件过多（>%d 个 state/context 文件）" % (MAX_FILES - 1))
    entries[1:] = sorted(entries[1:], key=lambda e: e[0])
    files = [{"path": p, "role": r, "sha256": __import__("hashlib").sha256(raw).hexdigest(), "bytes": len(raw)} for p, r, raw in entries]
    source = {"kind": "action_chain", "chain_id": chain_id, "chain_digest": chain_digest}
    pack_id = _pack_id(source, files)
    attachments_view = [(p, r, raw) for p, r, raw in entries if r != "action_chain"]
    pack = {
        "schema": PACK_SCHEMA,
        "id": pack_id,
        "created_at": at_s,
        "by": by_s,
        "source": source,
        "task": _derive_task(chain_doc),
        "sbar": derive_sbar(chain_doc, attachments_view),
        "files": files,
        "manifest_digest": "",
        "pack_digest": "",
    }
    _seal_pack(pack)
    _schema_check("pack", pack, "handoff pack")
    # existing target: same valid pack -> already; otherwise conflict zero write
    if out.exists():
        if not out.is_dir():
            _err("NF-HND-006", "export 目标已存在且不是目录：%s" % out, path=str(out_dir))
        existing_pack = out / PACK_NAME
        if existing_pack.is_file():
            try:
                erep = _verify_pack_at(out, None)
            except AppError:
                erep = {"state": "invalid", "pack_digest": ""}
            if erep["state"] == "valid" and erep.get("pack_digest") == pack["pack_digest"]:
                try:
                    edoc = loads_strict(existing_pack.read_bytes())
                except (OSError, JsonParseError):
                    edoc = pack
                return _export_result(edoc if isinstance(edoc, dict) else pack, str(out), written=False, already=True)
            _err("NF-HND-006", "export 目标目录已存在且不是同一有效交接包（不覆盖已有文件）：%s" % out, path=str(out_dir))
        # empty directory allowed; non-empty directory without handoff.json -> conflict
        if any(out.iterdir()):
            _err("NF-HND-006", "export 目标目录已存在且非空（不是交接包，不覆盖）：%s" % out, path=str(out_dir))
    # write all files then handoff.json last
    for p, r, raw in entries:
        target = _safe_join(out, p)
        if target is None:  # pragma: no cover
            _err("NF-HND-001", "非法输出路径：%s" % p)
        write_bytes_atomic(target, raw)
    write_bytes_atomic(out / PACK_NAME, canonical_bytes(pack))
    return _export_result(pack, str(out), written=True, already=False)


# --------------------------------------------------------------------------- import

def _initial_state_digests(pack: dict) -> list[dict]:
    out = []
    for f in pack.get("files", []):
        if isinstance(f, dict):
            out.append({"path": f.get("path"), "sha256": f.get("sha256"), "bytes": f.get("bytes")})
    out.sort(key=lambda x: str(x.get("path")))
    return out


def _import_result(rec: dict, handoff_path: str, *, written: bool, already: bool) -> dict:
    hist = rec.get("history") if isinstance(rec.get("history"), list) else []
    human = "handoff import %s status=%s written=%s already=%s record_digest=%s history=%d" % (
        rec.get("id"), rec.get("status"), str(written).lower(), str(already).lower(), rec.get("record_digest"), len(hist))
    if rec.get("status") == "awaiting_acceptance":
        human += "\nawaiting_acceptance：需具名人类 accept --confirm --by <human> --reason <原因> 后才可 resume；resume 在 accept 前一律拒绝。"
    return {
        "schema": IMPORT_SCHEMA,
        "action": "import",
        "written": written,
        "already": already,
        "id": rec.get("id"),
        "pack_digest": rec.get("pack_digest"),
        "status": rec.get("status"),
        "handoff_path": handoff_path,
        "record": rec,
        "record_digest": rec.get("record_digest"),
        "human": human,
    }


def import_pack(pack_dir: Any, root: Any, *, at: Any = None, by: Any = None) -> dict:
    """校验整个交接包后导入 new root（只写 root/handoffs/<id>/）。awaiting_acceptance；幂等/冲突/零写。"""
    root = Path(root).resolve()
    at_s = _at(at)
    imp_by = _actor(by, default="nf handoff import")
    if imp_by["kind"] != "system":
        imp_by = {"id": imp_by["id"], "kind": "system", "name": imp_by["name"]}
    rep = _verify_pack_at(Path(pack_dir), None)
    if rep["state"] != "valid":
        _err("NF-HND-003", "交接包校验未通过（%s），拒绝导入且零写：%s" % (rep["state"], (rep["issues"][0] if rep["issues"] else {}).get("code", "invalid")), result=rep)
    pack_base = _pack_dir_of(pack_dir)
    pack = _read_strict_file(pack_base / PACK_NAME, "NF-HND-002", "handoff pack")
    if not isinstance(pack, dict):  # pragma: no cover
        _err("NF-HND-003", "交接包 handoff.json 不是对象")
    hid = pack["id"]
    base = root / HANDOFFS_DIR / hid
    record_path = base / RECORD_NAME
    handoff_path = "handoffs/%s/%s" % (hid, RECORD_NAME)
    if record_path.exists():
        rp, existing, _raw = _load_record(root, hid)
        erep = _verify_imported(root, hid, None)
        if existing.get("pack_digest") == pack["pack_digest"]:
            if erep["state"] == "valid":
                return _import_result(existing, handoff_path, written=False, already=True)
            _err("NF-HND-003", "已存在同 id 导入记录但完整性校验未通过（%s），不覆盖：%s" % (erep["state"], (erep["issues"][0] if erep["issues"] else {}).get("code", "invalid")), result=erep)
        _err("NF-HND-006", "冲突：handoff id=%s 已存在且内容不同（已有 pack_digest=%s，新包 pack_digest=%s），不覆盖不合并" % (hid, existing.get("pack_digest"), pack["pack_digest"]))
    if base.exists():
        _err("NF-HND-006", "冲突：目标 %s 已存在但缺少 record.json，不覆盖" % base, path=str(base))
    # read all pack file bytes in memory (verified above) before any write
    blobs: list[tuple[str, bytes]] = []
    for f in pack["files"]:
        p = _safe_join(pack_base, f["path"])
        if p is None:  # pragma: no cover - verify guarantees
            _err("NF-HND-003", "非法 pack file path：%r" % f.get("path"))
        try:
            raw = p.read_bytes()
        except OSError as exc:
            _err("NF-HND-002", "读取 pack 文件失败：%s：%s" % (f["path"], exc))
        blobs.append((f["path"], raw))
    chain_file = next((f for f in pack["files"] if f.get("role") == "action_chain"), None)
    if chain_file is None:  # pragma: no cover - verify guarantees
        _err("NF-HND-003", "pack 缺少 action_chain state 文件")
    chain_rel = chain_file["path"]
    chain_path = "handoffs/%s/%s/%s" % (hid, WORK_DIR, chain_rel)
    source = copy.deepcopy(pack["source"])
    task = copy.deepcopy(pack["task"])
    sbar = copy.deepcopy(pack["sbar"])
    files = copy.deepcopy(pack["files"])
    state_digests = _initial_state_digests(pack)
    rec: dict = {
        "schema": IMPORT_RECORD_SCHEMA,
        "id": hid,
        "pack_digest": pack["pack_digest"],
        "manifest_digest": pack["manifest_digest"],
        "imported_at": at_s,
        "imported_by": imp_by,
        "source": source,
        "task": task,
        "sbar": sbar,
        "files": files,
        "pack_path": "handoffs/%s/%s/%s" % (hid, PACK_DIR, PACK_NAME),
        "work_path": "handoffs/%s/%s" % (hid, WORK_DIR),
        "chain_rel": chain_rel,
        "chain_path": chain_path,
        "chain_id": source["chain_id"],
        "chain_digest": source["chain_digest"],
        "state_digests": state_digests,
        "status": "awaiting_acceptance",
        "accepted_by": None,
        "accepted_at": None,
        "reason": None,
        "history": [],
        "record_digest": "",
    }
    entry = {
        "seq": 1,
        "action": "import",
        "at": at_s,
        "by": imp_by,
        "pack_digest": pack["pack_digest"],
        "status_before": "pack",
        "status_after": "awaiting_acceptance",
        "state_digests": copy.deepcopy(state_digests),
        "chain_digest_after": source["chain_digest"],
    }
    entry["entry_digest"] = digest(entry)
    rec["history"] = [entry]
    rec["record_digest"] = digest({k: v for k, v in rec.items() if k != "record_digest"})
    _schema_check("record", rec, "handoff import record")
    # snapshot pack into <root>/handoffs/<id>/pack/ (immutable copy) + work copy + record last
    snap_dir = base / PACK_DIR
    snap_raw = (pack_base / PACK_NAME).read_bytes()
    write_bytes_atomic(snap_dir / PACK_NAME, snap_raw)
    for rel, raw in blobs:
        t = _safe_join(snap_dir, rel)
        assert t is not None
        write_bytes_atomic(t, raw)
        t2 = _safe_join(base / WORK_DIR, rel)
        assert t2 is not None
        write_bytes_atomic(t2, raw)
    write_bytes_atomic(record_path, canonical_bytes(rec))
    return _import_result(rec, handoff_path, written=True, already=False)


# --------------------------------------------------------------------------- accept / resume

def _accept_result(rec: dict, *, written: bool, already: bool) -> dict:
    hist = rec.get("history") if isinstance(rec.get("history"), list) else []
    human = "handoff accept %s status=%s written=%s already=%s accepted_by=%s accepted_at=%s history=%d\n已由具名人类确认交接；之后可 resume 从导入 cursor 继续下一步（不重跑已完成前序）。" % (
        rec.get("id"), rec.get("status"), str(written).lower(), str(already).lower(), (rec.get("accepted_by") or {}).get("id"), rec.get("accepted_at"), len(hist))
    return {
        "schema": ACCEPT_SCHEMA,
        "action": "accept",
        "written": written,
        "already": already,
        "id": rec.get("id"),
        "status": rec.get("status"),
        "accepted_by": rec.get("accepted_by"),
        "accepted_at": rec.get("accepted_at"),
        "reason": rec.get("reason"),
        "handoff_path": "handoffs/%s/%s" % (rec.get("id"), RECORD_NAME),
        "record": rec,
        "record_digest": rec.get("record_digest"),
        "history_count": len(hist),
        "human": human,
    }


def accept(root: Any, hid: Any, *, confirm: Any = False, by: Any = None, reason: Any = None, at: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    exp = _norm_expect(expect_digest)
    rp, rec, _raw = _load_record(root, hid)
    rep = _verify_imported(root, hid, exp)
    if rep["state"] == "invalid":
        _err("NF-HND-003", "导入记录完整性校验失败，拒绝 accept 且零写：%s" % (rep["issues"][0] if rep["issues"] else rep["state"]), result=rep)
    if rep["state"] == "stale":
        _err("NF-HND-004", "导入记录/状态已 stale（旧摘要或 work state 漂移），拒绝 accept 且零写：%s" % (rep["issues"][0] if rep["issues"] else rep["state"]), result=rep)
    if confirm is not True:
        _err("NF-HND-005", "accept 必须显式 --confirm（确认由具名人类接受并续跑此交接）；零写", path="$.confirm")
    by_h = _normalize_human(by)
    reason_s = _reason(reason)
    at_s = _at(at)
    if rec["status"] == "accepted":
        if rec.get("accepted_by") == by_h and rec.get("reason") == reason_s:
            return _accept_result(rec, written=False, already=True)
        _err("NF-HND-005", "该交接已被接受（accepted_by=%s）；不接受不同 human/reason 重复 accept，不覆盖历史；零写" % (rec.get("accepted_by") or {}).get("id"))
    if rec["status"] != "awaiting_acceptance":
        _err("NF-HND-005", "仅 awaiting_acceptance 可 accept（当前 %r）；零写" % rec.get("status"))
    rec2 = copy.deepcopy(rec)
    last_chain = rec2["history"][-1].get("chain_digest_after")
    entry = {
        "seq": len(rec2["history"]) + 1,
        "action": "accept",
        "at": at_s,
        "by": by_h,
        "confirm": True,
        "reason": reason_s,
        "status_before": "awaiting_acceptance",
        "status_after": "accepted",
        "state_digests": copy.deepcopy(rec2["state_digests"]),
        "chain_digest_after": last_chain,
    }
    entry["entry_digest"] = digest(entry)
    rec2["history"].append(entry)
    rec2["status"] = "accepted"
    rec2["accepted_by"] = by_h
    rec2["accepted_at"] = at_s
    rec2["reason"] = reason_s
    rec2["record_digest"] = digest({k: v for k, v in rec2.items() if k != "record_digest"})
    _schema_check("record", rec2, "handoff record after accept")
    write_bytes_atomic(rp, canonical_bytes(rec2))
    return _accept_result(rec2, written=True, already=False)


def _resume_result(rec: dict, op: dict, sbar: dict) -> dict:
    hist = rec["history"]
    chist = op["chain"].get("history") if isinstance(op["chain"], dict) else []
    step = op.get("step") or {}
    human = "handoff resume %s step #%s %s [%s] attempt=%s -> done; cursor %s -> %s; chain_status=%s; history chain=%d handoff=%d; next=%s" % (
        rec["id"], step.get("seq"), step.get("name"), step.get("type"), step.get("attempt"),
        hist[-1].get("cursor_before"), hist[-1].get("cursor_after"), op["chain"].get("status"),
        len(chist) if isinstance(chist, list) else 0, len(hist),
        ("#%s %s" % (op["next"].get("seq"), op["next"].get("name"))) if isinstance(op.get("next"), dict) else "none (completed)")
    return {
        "schema": RESUME_SCHEMA,
        "action": "resume",
        "written": bool(op.get("written")),
        "already": bool(op.get("already")),
        "id": rec["id"],
        "handoff_id": rec["id"],
        "status": rec["status"],
        "chain_path": rec["chain_path"],
        "chain_digest": op["chain"].get("chain_digest"),
        "chain_status": op["chain"].get("status"),
        "cursor": op["chain"].get("cursor"),
        "step": op.get("step"),
        "next": op.get("next"),
        "record": rec,
        "record_digest": rec["record_digest"],
        "history_count": len(hist),
        "chain_history_count": len(chist) if isinstance(chist, list) else 0,
        "sbar": sbar,
        "human": human,
    }


def resume(root: Any, hid: Any, *, step_ref: Any = None, at: Any = None, by: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    exp = _norm_expect(expect_digest)
    at_s = _at(at)
    actor = _actor(by, default="agent:handoff")
    rp, rec, _raw = _load_record(root, hid)
    rep = _verify_imported(root, hid, exp)
    if rep["state"] == "invalid":
        _err("NF-HND-003", "导入记录/state 完整性校验失败，拒绝 resume 且零写：%s" % (rep["issues"][0] if rep["issues"] else rep["state"]), result=rep)
    if rep["state"] == "stale":
        _err("NF-HND-004", "导入记录/状态已 stale（旧摘要或 work state 漂移），拒绝 resume 且零写：%s" % (rep["issues"][0] if rep["issues"] else rep["state"]), result=rep)
    if rec["status"] != "accepted":
        _err("NF-HND-005", "交接状态=%s，accept 之前禁止 resume/step（需具名人类 accept --confirm --by <human> --reason <原因> 后才可续跑）；零写" % rec.get("status"), path="$.status")
    # current work chain (verified valid) - read for status/cursor pre-check
    base = Path(root) / HANDOFFS_DIR / str(hid)
    chain_p = base / WORK_DIR / rec["chain_rel"]
    try:
        chain_doc = loads_strict(chain_p.read_bytes())
    except (OSError, JsonParseError) as exc:  # pragma: no cover - verify already passed
        _err("NF-HND-002", "导入的 work chain 不可读/坏 JSON：%s" % exc)
    if not isinstance(chain_doc, dict):  # pragma: no cover
        _err("NF-HND-003", "导入的 work chain 不是对象")
    if chain_doc.get("status") == "completed":
        _err("NF-HND-005", "交接任务已完成（completed），无下一步可续跑；不清空日志、不重跑前序；零写", path="$.status")
    if chain_doc.get("status") != "paused":
        _err("NF-HND-005", "导入的 work chain 状态=%r 不是 paused，无法 resume；零写" % chain_doc.get("status"), path="$.status")
    before_cursor = chain_doc.get("cursor")
    before_status = chain_doc.get("status")
    before_digest = chain_doc.get("chain_digest")
    try:
        op = ac.resume(root, rec["chain_path"], step_ref=step_ref, at=at_s)
    except AppError as exc:
        if exc.code in ("NF-ACL-004", "NF-ACL-005"):
            _err("NF-HND-005" if exc.code == "NF-ACL-005" else "NF-HND-004", "action-chain resume 拒绝（%s）：%s；零写" % (exc.code, exc.message), result=exc.result)
        raise
    chain_after = op["chain"]
    after_cursor = chain_after.get("cursor")
    after_status = chain_after.get("status")
    # re-hash recorded work files
    new_sds: list[dict] = []
    attachments: list[tuple[str, str, bytes]] = []
    send_digest = None
    import hashlib
    for sd in rec["state_digests"]:
        rel = sd["path"]
        p = _safe_join(base / WORK_DIR, rel)
        assert p is not None
        try:
            data = p.read_bytes()
        except OSError as exc:  # pragma: no cover
            _err("NF-HND-002", "resume 后读取 work state 失败：%s" % exc)
        if rel == rec["chain_rel"]:
            if data != canonical_bytes(chain_after):
                _err("NF-HND-003", "resume 写入后的 chain 字节与返回文档不符；不更新 record", path=rec["chain_path"])
            send_digest = hashlib.sha256(data).hexdigest()
        new_sds.append({"path": rel, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)})
    for f in rec["files"]:
        if f.get("role") == "action_chain":
            continue
        p = _safe_join(base / WORK_DIR, f["path"])
        if p is not None and p.is_file():
            attachments.append((f["path"], f["role"], p.read_bytes()))
    sbar = derive_sbar(chain_after, attachments)
    rec2 = copy.deepcopy(rec)
    step = op.get("step") or {}
    if len(rec2["history"]) >= MAX_HISTORY:
        _err("NF-HND-005", "handoff history 已达 %d 条上限，拒绝追加" % MAX_HISTORY)
    entry = {
        "seq": len(rec2["history"]) + 1,
        "action": "resume",
        "at": at_s,
        "by": actor,
        "step": {"seq": step.get("seq"), "id": step.get("id"), "name": step.get("name"), "type": step.get("type"), "attempt": step.get("attempt")},
        "cursor_before": before_cursor,
        "cursor_after": after_cursor,
        "status_before": before_status,
        "status_after": after_status,
        "chain_digest_before": before_digest,
        "chain_digest_after": chain_after.get("chain_digest"),
        "state_digests": copy.deepcopy(new_sds),
    }
    entry["entry_digest"] = digest(entry)
    rec2["history"].append(entry)
    rec2["state_digests"] = copy.deepcopy(new_sds)
    rec2["chain_digest"] = chain_after.get("chain_digest")
    rec2["record_digest"] = digest({k: v for k, v in rec2.items() if k != "record_digest"})
    _schema_check("record", rec2, "handoff record after resume")
    write_bytes_atomic(rp, canonical_bytes(rec2))
    return _resume_result(rec2, op, sbar)


# --------------------------------------------------------------------------- show / brief / list

def _step_summaries(chain: dict) -> list[dict]:
    out: list[dict] = []
    for s in chain.get("steps") or []:
        if not isinstance(s, dict):
            continue
        item: dict[str, Any] = {
            "seq": s.get("seq"),
            "id": s.get("id"),
            "name": s.get("name"),
            "type": s.get("type"),
            "status": s.get("status"),
            "attempt": s.get("attempt"),
        }
        if isinstance(s.get("input_digest"), str):
            item["input_digest"] = s["input_digest"]
        if isinstance(s.get("output_digest"), str):
            item["output_digest"] = s["output_digest"]
        if s.get("status") == "done":
            item["output_summary"] = _output_summary(s)
        if isinstance(s.get("error"), dict) and isinstance(s["error"].get("reason"), str):
            item["error_reason"] = s["error"]["reason"]
        out.append(item)
    return out


def _state_summary(chain: dict, chain_path: str) -> dict:
    steps = chain.get("steps") if isinstance(chain.get("steps"), list) else []
    done = sum(1 for s in steps if isinstance(s, dict) and s.get("status") == "done")
    hist = chain.get("history") if isinstance(chain.get("history"), list) else []
    return {
        "chain_id": chain.get("id"),
        "chain_status": chain.get("status"),
        "cursor": chain.get("cursor"),
        "total_steps": len(steps),
        "done": done,
        "remaining": len(steps) - done,
        "chain_digest": chain.get("chain_digest"),
        "chain_history_count": len(hist),
        "chain_path": chain_path,
    }


def _show_doc(*, kind: str, pack: dict, record: dict | None, chain: dict, attachments: Any, state: dict, steps: list[dict], chain_path: str, human: str) -> dict:
    sbar = derive_sbar(chain, attachments)
    task = _derive_task(chain)
    if record is not None:
        status = record.get("status")
        acceptance = {
            "status": status,
            "accepted_by": record.get("accepted_by"),
            "accepted_at": record.get("accepted_at"),
            "reason": record.get("reason"),
            "needs_human_acceptance": status == "awaiting_acceptance",
            "can_resume": status == "accepted" and chain.get("status") == "paused",
        }
        record_history = record.get("history") if isinstance(record.get("history"), list) else []
        recdig = record.get("record_digest")
    else:
        status = "pack"
        acceptance = {"status": "pack", "accepted_by": None, "accepted_at": None, "reason": None, "needs_human_acceptance": True, "can_resume": False}
        record_history = []
        recdig = None
    out = {
        "schema": SHOW_SCHEMA,
        "kind": kind,
        "id": pack.get("id"),
        "status": status,
        "pack_digest": pack.get("pack_digest"),
        "record_digest": recdig,
        "source": pack.get("source"),
        "task": task,
        "sbar": sbar,
        "files": pack.get("files"),
        "state": state,
        "steps": steps,
        "chain_history": chain.get("history") if isinstance(chain.get("history"), list) else [],
        "record_history": record_history,
        "acceptance": acceptance,
        "human": human,
    }
    out["show_digest"] = digest(out)
    return out


def render_brief(brief: dict) -> str:
    sbar = brief.get("sbar") or {}
    bg = sbar.get("background") or {}
    asm = sbar.get("assessment") or {}
    lines = ["handoff brief %s kind=%s status=%s pack_digest=%s" % (brief.get("id"), brief.get("kind"), brief.get("status"), brief.get("pack_digest") or "") ]
    task = brief.get("task") or {}
    lines.append("task: %s%s status=%s cursor=%s done=%s/%s" % (
        task.get("title"), (" (" + task.get("task_ref") + ")") if task.get("task_ref") else "", task.get("status"), task.get("cursor"), task.get("done"), task.get("total_steps")))
    lines.append("situation: " + str(sbar.get("situation", "")))
    lines.append("background (之前做过什么):")
    for c in bg.get("completed", []) or []:
        lines.append("  done #%s %s [%s] step_id=%s attempt=%s output_digest=%s output=%s" % (
            c.get("seq"), c.get("name"), c.get("type"), c.get("id"), c.get("attempt"), c.get("output_digest"), c.get("output_summary")))
    if not (bg.get("completed") or []):
        lines.append("  (no completed steps yet)")
    cur = asm.get("current_step")
    if cur:
        lines.append("current: #%s %s [%s] status=%s step_id=%s cursor=%s" % (cur.get("seq"), cur.get("name"), cur.get("type"), cur.get("status"), cur.get("id"), asm.get("cursor")))
    else:
        lines.append("current: (none) cursor=%s status=%s" % (asm.get("cursor"), asm.get("status")))
    lines.append("blockers: " + (("; ".join(asm.get("blockers") or [])) if asm.get("blockers") else "none"))
    lines.append("open_questions: %d / blocking_questions: %d" % (len(asm.get("open_questions") or []), len(asm.get("blocking_questions") or [])))
    lines.append("next: " + str(sbar.get("recommendation", "")))
    acc = brief.get("acceptance") or {}
    lines.append("acceptance: status=%s needs_human=%s can_resume=%s accepted_by=%s accepted_at=%s reason=%s" % (
        acc.get("status"), str(acc.get("needs_human_acceptance")).lower(), str(acc.get("can_resume")).lower(),
        (acc.get("accepted_by") or {}).get("id") if isinstance(acc.get("accepted_by"), dict) else None, acc.get("accepted_at"), acc.get("reason")))
    hc = brief.get("history_counts") or {}
    lines.append("history: chain=%s handoff=%s" % (hc.get("chain"), hc.get("handoff")))
    return "\n".join(lines)


def show(root: Any, target: Any = None, *, expect_digest: Any = None) -> dict:
    exp = _norm_expect(expect_digest)
    if target is None:
        target = root
    kind, obj = _resolve_target(root, target)
    if kind == "pack":
        base = obj
        rep = _verify_pack_at(base, exp)
        if rep["state"] == "invalid":
            _err("NF-HND-003", "交接包完整性校验失败（invalid），拒绝 show：%s" % (rep["issues"][0] if rep["issues"] else rep["state"]), result=rep)
        if rep["state"] == "stale":
            _err("NF-HND-004", "交接包已 stale，拒绝 show：%s" % (rep["issues"][0] if rep["issues"] else rep["state"]), result=rep)
        pack = _read_strict_file(base / PACK_NAME, "NF-HND-002", "handoff pack")
        chain_file = next(f for f in pack["files"] if f["role"] == "action_chain")
        chain_p = base / chain_file["path"]
        chain_doc = loads_strict(chain_p.read_bytes())
        attachments = []
        for f in pack["files"]:
            if f["role"] != "action_chain":
                attachments.append((f["path"], f["role"], (base / f["path"]).read_bytes()))
        state = _state_summary(chain_doc, chain_file["path"])
        steps = _step_summaries(chain_doc)
        out = _show_doc(kind="pack", pack=pack, record=None, chain=chain_doc, attachments=attachments, state=state, steps=steps, chain_path=chain_file["path"], human="")
        out["human"] = render_brief(_brief_from_show(out))
        out["show_digest"] = digest({k: v for k, v in out.items() if k != "show_digest"})
        return out
    rroot, hid = obj
    rep = _verify_imported(rroot, hid, exp)
    if rep["state"] == "invalid":
        _err("NF-HND-003", "导入记录/state 完整性校验失败（invalid），拒绝 show：%s" % (rep["issues"][0] if rep["issues"] else rep["state"]), result=rep)
    if rep["state"] == "stale":
        _err("NF-HND-004", "导入记录/state 已 stale，拒绝 show：%s" % (rep["issues"][0] if rep["issues"] else rep["state"]), result=rep)
    _rp, rec, _raw = _load_record(rroot, hid)
    base = rroot / HANDOFFS_DIR / hid
    pack = _read_strict_file(base / PACK_DIR / PACK_NAME, "NF-HND-002", "handoff pack snapshot")
    chain_p = rroot / rec["chain_path"]
    chain_doc = loads_strict(chain_p.read_bytes())
    attachments = []
    for f in rec["files"]:
        if f["role"] != "action_chain":
            attachments.append((f["path"], f["role"], (base / WORK_DIR / f["path"]).read_bytes()))
    state = _state_summary(chain_doc, rec["chain_path"])
    steps = _step_summaries(chain_doc)
    out = _show_doc(kind="imported", pack=pack, record=rec, chain=chain_doc, attachments=attachments, state=state, steps=steps, chain_path=rec["chain_path"], human="")
    out["human"] = render_brief(_brief_from_show(out))
    out["show_digest"] = digest({k: v for k, v in out.items() if k != "show_digest"})
    return out


def _brief_from_show(show_doc: dict) -> dict:
    state = show_doc.get("state") or {}
    brief = {
        "schema": BRIEF_SCHEMA,
        "kind": show_doc.get("kind"),
        "id": show_doc.get("id"),
        "status": show_doc.get("status"),
        "pack_digest": show_doc.get("pack_digest"),
        "record_digest": show_doc.get("record_digest"),
        "source": show_doc.get("source"),
        "task": show_doc.get("task"),
        "sbar": show_doc.get("sbar"),
        "progress": {
            "cursor": state.get("cursor"),
            "total_steps": state.get("total_steps"),
            "done": state.get("done"),
            "remaining": state.get("remaining"),
            "chain_status": state.get("chain_status"),
        },
        "steps": show_doc.get("steps"),
        "blockers": (show_doc.get("sbar") or {}).get("assessment", {}).get("blockers", []),
        "next": (show_doc.get("sbar") or {}).get("recommendation", ""),
        "acceptance": show_doc.get("acceptance"),
        "history_counts": {"chain": len(show_doc.get("chain_history") or []), "handoff": len(show_doc.get("record_history") or [])},
        "can_resume": (show_doc.get("acceptance") or {}).get("can_resume", False),
        "human": "",
    }
    brief["human"] = render_brief(brief)
    brief["brief_digest"] = digest(brief)
    return brief


def brief(root: Any, target: Any = None, *, expect_digest: Any = None) -> dict:
    """compact handoff brief：source/已完成步骤+outputs/当前 cursor/blockers/next/acceptance/history 计数。"""
    if target is None:
        target = root
    sd = show(root, target, expect_digest=expect_digest)
    return _brief_from_show(sd)


def list_handoffs(root: Any) -> dict:
    root = Path(root).resolve()
    d = root / HANDOFFS_DIR
    entries: list[dict] = []
    invalid: list[dict] = []
    dirs = sorted([p for p in d.iterdir() if p.is_dir()], key=lambda p: p.name) if d.is_dir() else []
    for p in dirs:
        rp = p / RECORD_NAME
        if not rp.is_file():
            invalid.append({"id": p.name, "path": "handoffs/%s" % p.name, "reason": "missing record.json"})
            continue
        try:
            rec = loads_strict(rp.read_bytes())
        except (OSError, JsonParseError) as exc:
            invalid.append({"id": p.name, "path": "handoffs/%s/%s" % (p.name, RECORD_NAME), "reason": str(exc)[:200]})
            continue
        if not isinstance(rec, dict):
            invalid.append({"id": p.name, "path": "handoffs/%s/%s" % (p.name, RECORD_NAME), "reason": "record is not object"})
            continue
        task = rec.get("task") if isinstance(rec.get("task"), dict) else {}
        hist = rec.get("history") if isinstance(rec.get("history"), list) else []
        entries.append({
            "id": rec.get("id") if isinstance(rec.get("id"), str) else p.name,
            "status": rec.get("status") if isinstance(rec.get("status"), str) else "",
            "source_kind": (rec.get("source") or {}).get("kind") if isinstance(rec.get("source"), dict) else None,
            "title": task.get("title", ""),
            "task_ref": task.get("task_ref"),
            "chain_status": task.get("status", ""),
            "cursor": task.get("cursor", 0),
            "total_steps": task.get("total_steps", 0),
            "done": task.get("done", 0),
            "pack_digest": rec.get("pack_digest") if isinstance(rec.get("pack_digest"), str) else "",
            "record_digest": rec.get("record_digest") if isinstance(rec.get("record_digest"), str) else "",
            "imported_at": rec.get("imported_at") if isinstance(rec.get("imported_at"), str) else "",
            "history_count": len(hist),
            "accepted_by": (rec.get("accepted_by") or {}).get("id") if isinstance(rec.get("accepted_by"), dict) else None,
        })
    entries.sort(key=lambda e: e["id"])
    invalid.sort(key=lambda e: e["id"])
    human_lines = ["handoff list count=%d invalid=%d" % (len(entries), len(invalid))]
    for e in entries:
        human_lines.append("  %s status=%s title=%s cursor=%s/%s done=%s pack_digest=%s" % (
            e["id"], e["status"], e["title"], e["cursor"], e["total_steps"], e["done"], e["pack_digest"]))
    for e in invalid:
        human_lines.append("  invalid %s: %s" % (e.get("id"), e.get("reason")))
    out = {"schema": LIST_SCHEMA, "handoffs": entries, "count": len(entries), "invalid": invalid, "human": "\n".join(human_lines)}
    out["list_digest"] = digest(out)
    return out
