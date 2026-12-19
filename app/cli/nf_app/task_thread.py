"""V7-66 任务线程（nf-task-thread/1）纯 Python 引擎。

每个真实 V7-53 槽位任务（board task）绑定唯一线程：task_ref{board_id,board_path,board_digest,task_id,slot_id}。
entries append-only 按 seq 1..N 记 instruction|question|answer|candidate|result|decision，每条含
actor{kind ai|human|system,id}、at、可选 text/refs/by/reason、prev_digest 与 entry_digest 串链；
thread_digest 覆盖全文。candidate/result/decision 的 refs 必须指向真实 V7-17 slot-candidate-set
候选且 slot 与线程任务槽位匹配；ai-task-board 来源必须是本 board:task，外 task 候选拒。
result/decision 只能引用本线程已记录的候选；answer 必须引用本线程更早的 question。
decision 必须具名人类 by + 非空 reason，选本线程已有候选，不删其他候选/记录；相同 decision
（同候选+同 by.id+同 reason）重复提交幂等 already，不同决定追加新 entry（旧决定/候选保留）。
verify 复算 schema/id/thread_digest/逐条 entry_digest/prev 链/seq/kind 语义/actor/by/reason/refs/
counts/真实 board 与候选集合；tamper -> invalid；board 漂移/候选漂移/--expect-digest 不符 -> stale。
无全局不绑定 post/feed；show/context/search 全部以 thread 为作用域。纯 Python，不调用 LLM；
未接 Rust op / MCP / Studio / TUI。
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator

from . import ai_task_board as atb
from . import slot_candidates as sc
from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict
from .errors import AppError
from .io_utils import write_bytes_atomic
from .paths import schema_dir

THREAD_SCHEMA = "nf-task-thread/1"
SHOW_SCHEMA = "nf-task-thread-show/1"
CONTEXT_SCHEMA = "nf-task-thread-context/1"
LIST_SCHEMA = "nf-task-thread-list/1"
OPERATION_SCHEMA = "nf-task-thread-operation/1"
VERIFY_SCHEMA = "nf-task-thread-verify/1"
SEARCH_SCHEMA = "nf-task-thread-search/1"
THREADS_DIR = "task-threads"
KINDS = ("instruction", "question", "answer", "candidate", "result", "decision")
ACTOR_KINDS = ("ai", "human", "system")
THREAD_ID_RE = re.compile(r"^thr_[0-9a-f]{16}$")
ENTRY_ID_RE = re.compile(r"^the_[0-9a-f]{16}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
CAND_KEYS = ("candidate_id", "candidate_set_id", "candidate_digest")
MAX_ENTRIES = 2000
MAX_TEXT = 4000
MAX_REASON = 1000

SCHEMA_FILES = {
    "thread": "nf-task-thread.schema.json",
    "show": "nf-task-thread-show.schema.json",
    "context": "nf-task-thread-context.schema.json",
    "list": "nf-task-thread-list.schema.json",
    "operation": "nf-task-thread-operation.schema.json",
    "verify": "nf-task-thread-verify.schema.json",
    "search": "nf-task-thread-search.schema.json",
}

# 外部依赖漂移类 issue code：verify/append 判 stale；其余 hard issue 判 invalid。
STALE_CODES = {
    "expected_digest_mismatch",
    "board_missing", "board_unreadable", "board_invalid", "board_stale", "board_digest_changed",
    "board_id_mismatch", "board_task_missing", "board_slot_changed",
    "candidate_set_missing", "candidate_set_invalid", "candidate_missing",
    "candidate_digest_changed", "candidate_slot_changed",
}

CHECK_KEYS = (
    "schema", "id", "thread_digest", "task_ref", "entries", "entry_digest", "chain", "seq",
    "actor", "refs", "by_reason", "counts", "board", "candidates", "links",
)

_FIX = {
    "NF-THR-001": "按 nf task-thread --help 与 app/schema/task_thread/ closed schema 修正输入：kind 只允许 instruction|question|answer|candidate|result|decision；--actor KIND:ID（ai|human|system）；instruction/question/answer 必填 --text；answer 必填 --question-id（本线程更早的 question 条目）；candidate 必填 --candidate 与 --set；result/decision 的候选必须已作为 candidate 条目记在本线程；--at 非空 <=64；--by 为非机器样具名人类；--reason 非空 <=1000；--expect-digest 为 64 位小写 hex",
    "NF-THR-002": "核对 --root 与线程引用：THREAD 为 thr_<16hex>（在 --root/task-threads/<id>.json）或已有线程文件路径；board 为 --root/ai-task-boards/ 内真实 atb_ id；不创建不编造；用 nf task-thread list 查看线程",
    "NF-THR-003": "不要手改 task-threads/、ai-task-boards/ 或 slot-candidate-sets/；用 nf task-thread verify THREAD 看 issues[].code/path 定位；tamper（改 entries/seq/kind/actor/text/refs/by/reason/prev 链/digest/counts/id/board ref）或重签后语义不合法均 invalid；本工具不自动修复不重建",
    "NF-THR-004": "线程绑定的外部对象已漂移：board 文件缺失/被改/坏/其 order 或 done 候选已变，或引用的 V7-17 候选集合缺失/完整性失败/槽位变化/候选缺失或被改，或 --expect-digest 与当前 thread_digest 不符；用 nf task-thread verify 取最新状态/thread_digest；不要手改旧线程；必要时从可信备份恢复或新建线程",
    "NF-THR-005": "线程引用拒绝（零写）：board task 不存在/slot 不匹配；candidate 不在 --root/slot-candidate-sets/ 真实有效集合中；候选集合 slot.slot_id/path/object_ref 与线程任务槽位不匹配；候选 source.ref 指向其它 ai-task-board 任务（外 task）；result 引用的候选尚未作为 candidate 条目记在本线程；decision 候选不在本线程候选；question/answer 引用非法；--candidate-digest 与真实 digest 不符（伪造）",
    "NF-THR-006": "任务线程策略/冲突拒绝（零写）：同一任务只允许一个线程（重复 create 不同内容或已有另一线程文件）；decision 必须具名人类 --by（拒 ai/bot/model/auto 等机器/模型样身份）且 actor 必须是同一人；重复/歧义：候选出现在多个有效候选集合时请显式 --set；精确相同的 decision 幂等 already 不追加；entries 已达 2000 上限",
}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=fix or _FIX.get(code, "按 nf task-thread --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _at_text(at: Any, what: str = "--at") -> str:
    if at is None:
        return now_iso()
    if not isinstance(at, str):
        _err("NF-THR-001", what + " 必须是非空字符串（<=64，如 2026-12-19T03:00:00Z）", path="$.at")
    s = at.strip()
    if not s or len(s) > 64 or any(c in s for c in ("\r", "\n", "\x00")):
        _err("NF-THR-001", what + " 必须是非空字符串（<=64，不含换行/NUL）", path="$.at")
    return s


def _norm_kinds(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = [raw]
    elif isinstance(raw, (list, tuple)):
        parts = list(raw)
    else:
        _err("NF-THR-001", "kind 过滤必须是 KIND 或 KIND,KIND 列表", path="$.kind")
    out: list[str] = []
    for item in parts:
        if not isinstance(item, str):
            _err("NF-THR-001", "kind 过滤项必须是字符串", path="$.kind")
        for part in item.split(","):
            k = part.strip()
            if not k:
                continue
            if k not in KINDS:
                _err("NF-THR-001", "未知 kind：" + k + "（只允许 " + "|".join(KINDS) + "）", path="$.kind")
            if k not in out:
                out.append(k)
    return [k for k in KINDS if k in out]


def _norm_text(text: Any, *, required: bool, what: str = "--text", max_len: int = MAX_TEXT) -> str | None:
    if text is None:
        if required:
            _err("NF-THR-001", what + " 必填（此 kind 需要非空文本）", path="$.text")
        return None
    if not isinstance(text, str):
        _err("NF-THR-001", what + " 必须是字符串", path="$.text")
    s = text.strip()
    if not s:
        if required:
            _err("NF-THR-001", what + " 不能为空", path="$.text")
        return None
    if len(s) > max_len:
        _err("NF-THR-001", what + " 超过 " + str(max_len) + " 字符上限", path="$.text")
    if "\x00" in s or "\r" in s:
        _err("NF-THR-001", what + " 不得含 NUL 或 CR（统一 LF）", path="$.text")
    return s


def _text_bad(text: Any, *, required: bool, max_len: int = MAX_TEXT) -> bool:
    if text is None:
        return bool(required)
    if not isinstance(text, str) or not text.strip() or len(text) > max_len:
        return True
    return ("\x00" in text) or ("\r" in text)


def _parse_actor(raw: Any) -> dict:
    if isinstance(raw, dict):
        if set(raw) != {"kind", "id"}:
            _err("NF-THR-001", "actor 对象只允许 kind 与 id", path="$.actor")
        kind, ident = raw.get("kind"), raw.get("id")
    elif isinstance(raw, str):
        s = raw.strip()
        if ":" not in s:
            _err("NF-THR-001", "--actor 必须形如 KIND:ID（ai:<id>|human:<id>|system:<id>），实际 " + repr(raw), path="$.actor")
        kind, ident = s.split(":", 1)
    else:
        _err("NF-THR-001", "--actor 必填，形如 KIND:ID（ai:<id>|human:<id>|system:<id>）", path="$.actor")
        return {}
    kind = kind.strip() if isinstance(kind, str) else ""
    ident = ident.strip() if isinstance(ident, str) else ""
    if kind not in ACTOR_KINDS:
        _err("NF-THR-001", "--actor 的 kind 只允许 ai|human|system，实际 " + repr(kind), path="$.actor.kind")
    if not ident or len(ident) > 100 or any(c in ident for c in ("\r", "\n", "\x00")):
        _err("NF-THR-001", "--actor 的 id 必须非空 <=100（不含换行/NUL）", path="$.actor.id")
    return {"kind": kind, "id": ident}


def _actor_problem(actor: Any) -> str | None:
    if not isinstance(actor, dict) or set(actor) != {"kind", "id"}:
        return "actor 必须是仅含 kind/id 的对象"
    if actor.get("kind") not in ACTOR_KINDS:
        return "actor.kind 只允许 ai|human|system"
    ident = actor.get("id")
    if not isinstance(ident, str) or not ident.strip() or len(ident) > 100 or any(c in ident for c in ("\r", "\n", "\x00")):
        return "actor.id 必须非空 <=100（不含换行/NUL）"
    return None


def _normalize_human(raw: Any, *, what: str = "by") -> dict:
    if isinstance(raw, str):
        s = raw.strip()
        if s.startswith("human:"):
            s = s[6:].strip()
        elif s.startswith("ai:") or s.startswith("system:"):
            _err("NF-THR-006", what + "=" + repr(raw) + " 不是具名人类；decision 只接受人类 principal", path="$.by")
        if not s or len(s) > 120 or any(c in s for c in ("\r", "\n", "\x00")):
            _err("NF-THR-006", what + " 必须是非空具名人类标识（<=120）", path="$.by")
        if sc.MACHINE_RE.search(s.lower()):
            _err("NF-THR-006", what + "=" + repr(s) + " 看起来是机器/模型/自动身份；decision 只接受具名人类", path="$.by")
        return {"id": s, "kind": "human", "name": s}
    if isinstance(raw, dict):
        allowed = {"id", "kind", "name", "role"}
        extra = set(raw) - allowed
        if extra:
            _err("NF-THR-006", what + " 含未知字段：" + str(sorted(extra)) + "；只允许 id/kind/name/role", path="$.by")
        if raw.get("kind") != "human":
            _err("NF-THR-006", what + ".kind 必须是 human（实际 " + repr(raw.get("kind")) + "）", path="$.by.kind")
        ident = raw.get("id")
        name = raw.get("name", ident)
        if not isinstance(ident, str) or not ident.strip() or len(ident) > 120:
            _err("NF-THR-006", what + ".id 必须是非空具名人类标识（<=120）", path="$.by.id")
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            _err("NF-THR-006", what + ".name 必须是非空字符串（<=120）", path="$.by.name")
        ident = ident.strip()
        name = name.strip()
        if sc.MACHINE_RE.search((ident + " " + name).lower()):
            _err("NF-THR-006", what + " 持有机器/模型/自动身份特征；只接受具名人类", path="$.by")
        out: dict[str, Any] = {"id": ident, "kind": "human", "name": name}
        role = raw.get("role")
        if role is not None:
            if not isinstance(role, str) or not role.strip() or len(role) > 80:
                _err("NF-THR-006", what + ".role 必须是非空字符串（<=80）", path="$.by.role")
            out["role"] = role.strip()
        return out
    _err("NF-THR-006", what + " 缺失或类型非法（需具名人类字符串或 {id,kind:'human',name} 对象）", path="$.by")
    return {}  # pragma: no cover


def _principal_problem(p: Any) -> str | None:
    if not isinstance(p, dict):
        return "by 缺失或不是对象"
    extra = set(p) - {"id", "kind", "name", "role"}
    if extra:
        return "by 含未知字段：" + str(sorted(extra))
    if p.get("kind") != "human":
        return "by.kind 必须是 human"
    ident, name = p.get("id"), p.get("name")
    if not isinstance(ident, str) or not ident.strip() or len(ident) > 120 or any(c in ident for c in ("\r", "\n", "\x00")):
        return "by.id 必须是非空具名人类标识（<=120）"
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        return "by.name 必须是非空字符串（<=120）"
    role = p.get("role")
    if role is not None and (not isinstance(role, str) or not role.strip() or len(role) > 80):
        return "by.role 非法"
    if sc.MACHINE_RE.search((ident + " " + name).lower()):
        return "by 持有机器/模型/自动身份特征"
    return None


# --------------------------------------------------------------------------- schema helpers

def _schema_root() -> Path:
    return schema_dir() / "task_thread"


_VALIDATORS: dict[str, Draft202012Validator] = {}


def _validator(key: str) -> Draft202012Validator:
    if key not in _VALIDATORS:
        data = json.loads((_schema_root() / SCHEMA_FILES[key]).read_text(encoding="utf-8"))
        _VALIDATORS[key] = Draft202012Validator(data)
    return _VALIDATORS[key]


def _epath(err: Any) -> str:
    out = "$"
    for part in err.absolute_path:
        out += "[" + str(part) + "]" if isinstance(part, int) else "." + str(part)
    return out


def _schema_issues(key: str, doc: Any, limit: int = 30) -> list[dict]:
    errs = sorted(_validator(key).iter_errors(doc), key=lambda e: (_epath(e), e.message))
    return [{"code": "schema_invalid", "path": _epath(e), "reason": str(e.message)[:400]} for e in errs[:limit]]


def _check_schema(key: str, doc: Any, what: str, code: str = "NF-THR-001") -> None:
    issues = _schema_issues(key, doc, 10)
    if issues:
        first = issues[0]
        _err(code, what + " 不符合 closed schema：" + first["path"] + " " + first["reason"], path=first["path"])


def _rel_inside(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


# --------------------------------------------------------------------------- ids / digests

def thread_id_for(task_ref: dict) -> str:
    seed = {
        "schema": "nf-task-thread-id/1",
        "board_id": task_ref["board_id"],
        "task_id": task_ref["task_id"],
        "slot_id": task_ref["slot_id"],
    }
    return "thr_" + digest(seed)[:16]


def _zero_counts() -> dict:
    return {k: 0 for k in KINDS}


def _counts(entries: list[Any]) -> dict:
    out = _zero_counts()
    for e in entries:
        if isinstance(e, dict) and e.get("kind") in out:
            out[e["kind"]] += 1
    return out


def _entry_digest(entry: dict) -> str:
    return digest({k: v for k, v in entry.items() if k != "entry_digest"})


def _entry_id(thread_id: str, seq: int, prev_digest: str | None) -> str:
    return "the_" + digest({"schema": "nf-task-thread-entry-id/1", "thread_id": thread_id, "seq": seq, "prev_digest": prev_digest})[:16]


def _seal_thread(doc: dict) -> dict:
    doc["counts"] = _counts(doc.get("entries") or [])
    doc["thread_digest"] = digest({k: v for k, v in doc.items() if k != "thread_digest"})
    return doc


def _state_of(issues: list[dict]) -> str:
    hard = [i for i in issues if i.get("code") not in STALE_CODES]
    if hard:
        return "invalid"
    return "stale" if issues else "valid"


# --------------------------------------------------------------------------- candidate / slot helpers

def _board_slot_ok(task: dict, slot: Any, board_doc: dict) -> bool:
    if not isinstance(slot, dict):
        return False
    if slot.get("slot_id") != task["slot"]["slot_id"]:
        return False
    if slot.get("path") != task["slot"]["path"]:
        return False
    if "object_ref" in slot:
        oref = slot.get("object_ref") if isinstance(slot.get("object_ref"), dict) else {}
        want_ref_id = board_doc["order"]["id"] + "#" + task["slot"]["pointer"]
        if oref.get("kind") != "production-order-input" or oref.get("id") != want_ref_id or oref.get("digest") != board_doc["order"]["digest"]:
            return False
    return True


def _provenance_ok(board_doc: dict, task: dict, cand: dict) -> bool:
    """同槽位候选：显式指向其它 ai-task-board 任务的来源一律 foreign 拒。"""
    src = cand.get("source") if isinstance(cand.get("source"), dict) else {}
    ref = src.get("ref") if isinstance(src.get("ref"), str) else ""
    want = atb.provenance(board_doc["id"], task["id"])
    if "ai-task-board:" in ref or ref.startswith("ai-task-board"):
        return ref == want
    return True


def _inspect_candidate(root: Path, board_doc: dict, task: dict, set_id: Any, cid: Any, want_digest: str | None = None) -> dict:
    """检查 V7-17 候选真实性/槽位/来源。返回 {ok, code?, reason?, candidate?, set?, candidate_digest?}。"""
    if not isinstance(set_id, str) or not sc.ID_RE.fullmatch(set_id):
        return {"ok": False, "code": "candidate_set_missing", "reason": "候选集合 id 非法：" + repr(set_id)}
    if not isinstance(cid, str) or not sc.CAND_RE.fullmatch(cid):
        return {"ok": False, "code": "candidate_missing", "reason": "候选 id 非法：" + repr(cid)}
    sp = root / sc.SETS_DIR / (set_id + ".json")
    if sp.is_symlink() or not sp.is_file():
        return {"ok": False, "code": "candidate_set_missing", "reason": "候选集合不存在：" + sc.SETS_DIR + "/" + set_id + ".json"}
    try:
        sd = loads_strict(sp.read_bytes())
    except (OSError, JsonParseError, CanonicalError, ValueError) as exc:
        return {"ok": False, "code": "candidate_set_invalid", "reason": "候选集合不是合法严格 JSON：" + str(exc)[:160]}
    if not isinstance(sd, dict) or sd.get("id") != set_id:
        return {"ok": False, "code": "candidate_set_invalid", "reason": "候选集合 id 与文件名不符"}
    try:
        srep = sc._integrity_report(root, sd)
    except Exception as exc:  # pragma: no cover
        return {"ok": False, "code": "candidate_set_invalid", "reason": "候选集合完整性校验异常：" + str(exc)[:160]}
    if not srep.get("verified"):
        first = (srep.get("issues") or [{}])[0]
        return {"ok": False, "code": "candidate_set_invalid", "reason": "候选集合完整性校验失败：" + str(first.get("path")) + " " + str(first.get("reason"))[:200]}
    if not _board_slot_ok(task, sd.get("slot"), board_doc):
        return {"ok": False, "code": "candidate_slot_changed", "reason": "候选集合 slot 与本线程任务槽位不匹配（slot_id/path/object_ref）"}
    cand = next((c for c in sd.get("candidates", []) if isinstance(c, dict) and c.get("id") == cid), None)
    if cand is None:
        return {"ok": False, "code": "candidate_missing", "reason": "候选 " + cid + " 不在候选集合 " + set_id + " 中"}
    actual = digest(cand)
    if want_digest is not None and actual != want_digest:
        return {"ok": False, "code": "candidate_digest_changed", "reason": "候选 digest 与线程记录不符（实际 " + actual[:12] + "…，记录 " + str(want_digest)[:12] + "…）"}
    if not _provenance_ok(board_doc, task, cand):
        return {"ok": False, "code": "candidate_foreign", "reason": "候选 source.ref 指向其它 ai-task-board 任务（外 task）：" + str((cand.get("source") or {}).get("ref"))}
    return {"ok": True, "candidate": cand, "set": sd, "candidate_digest": actual}


def _discover_candidate(root: Path, board_doc: dict, task: dict, cid: Any, want_digest: str | None = None) -> dict:
    if not isinstance(cid, str) or not sc.CAND_RE.fullmatch(cid):
        _err("NF-THR-001", "candidate id 必须形如 sc_...：" + repr(cid), path="$.candidate_id")
    base = root / sc.SETS_DIR
    matches: list[tuple[str, dict, dict]] = []
    if base.is_dir() and not base.is_symlink():
        for p in sorted(base.glob("*.json")):
            if p.is_symlink() or not p.is_file() or not sc.ID_RE.fullmatch(p.stem):
                continue
            try:
                sd = loads_strict(p.read_bytes())
            except (OSError, JsonParseError, CanonicalError, ValueError):
                continue
            if not isinstance(sd, dict) or sd.get("id") != p.stem:
                continue
            try:
                rp = sc._integrity_report(root, sd)
            except Exception:  # pragma: no cover
                continue
            if not rp.get("verified"):
                continue
            if not _board_slot_ok(task, sd.get("slot"), board_doc):
                continue
            cand = next((c for c in sd.get("candidates", []) if isinstance(c, dict) and c.get("id") == cid), None)
            if cand is None:
                continue
            if not _provenance_ok(board_doc, task, cand):
                continue
            matches.append((p.stem, sd, cand))
    if not matches:
        _err("NF-THR-005", "未在 --root/slot-candidate-sets/ 找到与线程任务槽位匹配、完整性通过且含候选 " + cid + " 的真实 V7-17 候选集合；请显式 --set 或用 nf slot-candidates 建候选", path="$.candidate_id")
    if len(matches) > 1:
        _err("NF-THR-006", "候选 " + cid + " 同时出现在多个有效候选集合：" + ", ".join(m[0] for m in matches) + "；请显式 --set 指定（零写）", path="$.set")
    set_id, sd, cand = matches[0]
    actual = digest(cand)
    if want_digest is not None and actual != want_digest:
        _err("NF-THR-005", "伪造 digest：--candidate-digest 与真实候选 digest 不符（实际 " + actual[:12] + "…）", path="$.candidate_digest")
    return {"candidate": cand, "set": sd, "candidate_set_id": set_id, "candidate_digest": actual}


def _resolve_candidate(root: Path, board_doc: dict, task: dict, set_id: Any, cid: Any, expected_digest: str | None) -> dict:
    if expected_digest is not None and (not isinstance(expected_digest, str) or not HEX_RE.fullmatch(expected_digest)):
        _err("NF-THR-001", "--candidate-digest 必须为 64 位小写 hex", path="$.candidate_digest")
    if set_id is None:
        return _discover_candidate(root, board_doc, task, cid, expected_digest)
    if not isinstance(set_id, str) or not sc.ID_RE.fullmatch(set_id):
        _err("NF-THR-001", "--set 必须是 scs_<16hex> id：" + repr(set_id), path="$.set")
    r = _inspect_candidate(root, board_doc, task, set_id, cid, expected_digest)
    if not r["ok"]:
        code = r["code"]
        if code == "candidate_set_invalid":
            _err("NF-THR-004", "V7-17 候选集合完整性校验失败（tamper/stale）：" + r["reason"] + "；零写", path="$.set")
        if code == "candidate_set_missing":
            _err("NF-THR-005", "V7-17 候选集合不存在：" + sc.SETS_DIR + "/" + str(set_id) + ".json；零写", path="$.set")
        if code == "candidate_digest_changed":
            _err("NF-THR-005", "伪造 digest：--candidate-digest 与真实候选 digest 不符；零写", path="$.candidate_digest")
        if code == "candidate_foreign":
            _err("NF-THR-005", "外 task 候选拒绝：" + r["reason"] + "；零写", path="$.candidate_id")
        if code == "candidate_slot_changed":
            _err("NF-THR-005", "候选集合槽位与线程任务不匹配（slot_id/path/object_ref）：" + r["reason"] + "；零写", path="$.set")
        _err("NF-THR-005", "候选不存在于真实候选集合：" + r["reason"] + "；零写", path="$.candidate_id")
    return {"candidate": r["candidate"], "set": r["set"], "candidate_set_id": set_id, "candidate_digest": r["candidate_digest"]}


# --------------------------------------------------------------------------- board loading

def _task_from_board(board_doc: dict, task_ref: dict) -> dict | None:
    for t in board_doc.get("tasks", []) if isinstance(board_doc.get("tasks"), list) else []:
        if isinstance(t, dict) and t.get("id") == task_ref.get("task_id"):
            return t
    return None


def _load_board_for_create(root: Path, board: Any) -> tuple[Path, dict, str]:
    try:
        bp, bdoc, brel = atb._load_board(root, board)
    except AppError as exc:
        if exc.code == "NF-ATB-002":
            _err("NF-THR-002", "board 不存在或不可读：" + str(board), path="$.board")
        _err("NF-THR-003" if exc.code == "NF-ATB-003" else "NF-THR-001", "board 不可用：" + (exc.message or "")[:300], path="$.board")
    if _rel_inside(root, bp) is None:
        _err("NF-THR-001", "board 必须位于 --root 内（binding 按 root 相对路径存储）：" + str(bp), path="$.board")
    if not isinstance(bdoc, dict):
        _err("NF-THR-003", "board 不是 JSON 对象", path="$.board")
    rep = atb._integrity(root, bdoc, brel)
    if rep["state"] == "invalid":
        first = (rep.get("issues") or [{}])[0]
        _err("NF-THR-003", "V7-53 board 完整性校验失败（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:200] + "；拒绝绑定（零写）", path="$.board", result=rep)
    if rep["state"] == "stale":
        first = (rep.get("issues") or [{}])[0]
        _err("NF-THR-004", "V7-53 board 已 stale（order/slot/候选漂移）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:200] + "；拒绝绑定（零写）", path="$.board", result=rep)
    return bp, bdoc, brel


def _find_task_for_create(board_doc: dict, task: Any) -> dict:
    try:
        t = atb._find_task(board_doc, task)
    except AppError as exc:
        _err("NF-THR-005", "board 中不存在任务 " + repr(task) + "（" + str(exc.message)[:160] + "）；零写", path="$.task")
    return t


def _task_ref_from(board_doc: dict, brel: str, task: dict) -> dict:
    return {
        "board_id": board_doc["id"],
        "board_path": brel,
        "board_digest": board_doc["board_digest"],
        "task_id": task["id"],
        "slot_id": task["slot"]["slot_id"],
    }


# --------------------------------------------------------------------------- create

def create(root: Any, board: Any, task: Any, at: Any = None) -> dict:
    root = Path(root).resolve()
    at_s = _at_text(at)
    _bp, bdoc, brel = _load_board_for_create(root, board)
    t = _find_task_for_create(bdoc, task)
    task_ref = _task_ref_from(bdoc, brel, t)
    tid = thread_id_for(task_ref)
    doc: dict = {
        "schema": THREAD_SCHEMA,
        "id": tid,
        "task_ref": task_ref,
        "created_at": at_s,
        "updated_at": at_s,
        "entries": [],
        "counts": _zero_counts(),
        "thread_digest": "",
    }
    _seal_thread(doc)
    _check_schema("thread", doc, "新建任务线程", code="NF-THR-003")
    target = root / THREADS_DIR / (tid + ".json")
    rel = THREADS_DIR + "/" + tid + ".json"
    # 同一任务只允许一个线程：扫描已有 task-threads/*.json 的 task_ref.board_id+task_id
    if (root / THREADS_DIR).is_dir():
        for p in sorted((root / THREADS_DIR).glob("*.json")):
            if p.is_symlink() or not p.is_file():
                continue
            if p.resolve() == target.resolve():
                continue
            try:
                existing = loads_strict(p.read_bytes())
            except (OSError, JsonParseError, CanonicalError, ValueError):
                continue
            etr = existing.get("task_ref") if isinstance(existing, dict) else None
            if isinstance(etr, dict) and etr.get("board_id") == task_ref["board_id"] and etr.get("task_id") == task_ref["task_id"]:
                _err("NF-THR-006", "该任务已存在另一个线程文件（每任务只允许一个线程）：" + THREADS_DIR + "/" + p.name + "；拒绝重复创建（零写）", path="$.task_ref", result=None)
    if target.exists():
        if target.is_symlink() or not target.is_file():
            _err("NF-THR-006", "线程目标路径已存在但不是普通文件：" + rel + "；拒绝覆盖（零写）", path="$.id")
        try:
            existing = loads_strict(target.read_bytes())
        except (OSError, JsonParseError, CanonicalError, ValueError) as exc:
            _err("NF-THR-006", "线程目标文件已存在但不可读/坏 JSON（冲突，不覆盖；零写）：" + rel + ": " + str(exc)[:160], path="$.id")
        if isinstance(existing, dict) and existing.get("task_ref") == task_ref and existing == doc:
            return _finish_operation("create", doc, rel, None, written=False, already=True)
        _err("NF-THR-006", "该任务线程已存在且内容不同（同 board/task/at 才幂等）：" + rel + "；拒绝覆盖（零写）", path="$.id")
    write_bytes_atomic(target, canonical_bytes(doc))
    try:
        back_raw = target.read_bytes()
        back = loads_strict(back_raw)
    except (OSError, JsonParseError, CanonicalError) as exc:  # pragma: no cover
        _err("NF-THR-003", "create 写入后读回自检失败：" + rel + ": " + str(exc)[:160], path=rel)
    if back != doc or back_raw != canonical_bytes(doc):  # pragma: no cover
        _err("NF-THR-003", "create 写入后字节/digest 自检不符：" + rel, path=rel)
    return _finish_operation("create", doc, rel, None, written=True, already=False)


# --------------------------------------------------------------------------- verify / evaluate

def _blank_checks() -> dict:
    return {k: False for k in CHECK_KEYS}


def _evaluate(root: Path, doc: Any, path: Path | None, rel: str) -> dict:
    """只读复算线程（不抛），返回 issues/checks/counts/state/live。"""
    issues: list[dict] = []
    checks = _blank_checks()
    live: dict[str, Any] = {}
    counts_out = {"entries": 0}
    if not isinstance(doc, dict):
        issues.append({"code": "schema_invalid", "path": "$", "reason": "thread 不是 JSON 对象"})
        return {"issues": issues, "checks": checks, "counts": counts_out, "state": "invalid", "live": live}

    def add(code: str, path_s: str, reason: str) -> None:
        issues.append({"code": code, "path": path_s, "reason": reason[:400]})

    sch = _schema_issues("thread", doc, 40)
    checks["schema"] = not sch
    for i in sch:
        add("schema_invalid", i["path"], i["reason"])

    # thread_digest
    td = doc.get("thread_digest")
    try:
        want_td = digest({k: v for k, v in doc.items() if k != "thread_digest"})
    except (CanonicalError, ValueError, TypeError) as exc:
        want_td = None
        add("thread_digest_mismatch", "$.thread_digest", "无法 canonical 编码：" + str(exc)[:120])
    if isinstance(td, str) and want_td is not None and td == want_td:
        checks["thread_digest"] = True
    else:
        add("thread_digest_mismatch", "$.thread_digest", "thread_digest 与全文复算不符（被改）")

    entries = doc.get("entries") if isinstance(doc.get("entries"), list) else []
    counts_out["entries"] = len(entries)

    # id / task_ref
    tr = doc.get("task_ref")
    tr_ok = False
    if isinstance(tr, dict) and all(isinstance(tr.get(k), str) for k in ("board_id", "board_path", "board_digest", "task_id", "slot_id")):
        try:
            wid = thread_id_for(tr)
        except (CanonicalError, ValueError, TypeError):
            wid = None
        if wid == doc.get("id"):
            checks["id"] = True
        else:
            add("id_mismatch", "$.id", "id 应为 " + str(wid) + "（thr_+digest(board_id,task_id,slot_id)[:16]），实际 " + repr(doc.get("id")))
        if isinstance(doc.get("id"), str) and doc.get("id") != doc.get("id").strip():
            add("id_mismatch", "$.id", "id 含空白")
        tr_ok = True
        checks["task_ref"] = True
    else:
        add("task_ref_invalid", "$.task_ref", "task_ref 缺字段或类型非法")

    if path is not None and path.parent.resolve() == (root / THREADS_DIR).resolve():
        if path.stem != doc.get("id"):
            add("path_id_mismatch", "$.id", "文件名 " + path.name + " 与线程 id " + repr(doc.get("id")) + " 不一致")

    # board 绑定与实时复核
    board_doc: dict | None = None
    task: dict | None = None
    if tr_ok:
        if not tr["board_path"].startswith("ai-task-boards/") or ".." in tr["board_path"].split("/") or "\\" in tr["board_path"]:
            add("board_path_invalid", "$.task_ref.board_path", "board_path 必须是 root 相对 ai-task-boards/<board_id>.json")
        else:
            bp = root / tr["board_path"]
            if bp.is_symlink() or not bp.is_file():
                add("board_missing", "$.task_ref.board_path", "绑定的 board 文件不存在：" + tr["board_path"])
            else:
                try:
                    bdoc = loads_strict(bp.read_bytes())
                except (OSError, JsonParseError, CanonicalError, ValueError) as exc:
                    bdoc = None
                    add("board_unreadable", "$.task_ref.board_path", "绑定 board 不是合法严格 JSON：" + str(exc)[:160])
                if isinstance(bdoc, dict):
                    if bdoc.get("id") != tr["board_id"]:
                        add("board_id_mismatch", "$.task_ref.board_id", "board 文件 id " + repr(bdoc.get("id")) + " 与线程 board_id " + repr(tr["board_id"]) + " 不符")
                    if bdoc.get("board_digest") != tr["board_digest"]:
                        add("board_digest_changed", "$.task_ref.board_digest", "board 文件 board_digest 与线程绑定值不符（board 已变）")
                    try:
                        brep = atb._integrity(root, bdoc, tr["board_path"])
                    except Exception as exc:  # pragma: no cover
                        brep = {"state": "invalid", "issues": [{"code": "board_check_error", "path": "$", "reason": str(exc)[:160]}]}
                    if brep.get("state") == "invalid":
                        f = (brep.get("issues") or [{}])[0]
                        add("board_invalid", "$.task_ref.board_id", "V7-53 board 完整性校验失败：" + str(f.get("code")) + " @ " + str(f.get("path")) + " " + str(f.get("reason"))[:180])
                    elif brep.get("state") == "stale":
                        f = (brep.get("issues") or [{}])[0]
                        add("board_stale", "$.task_ref.board_id", "V7-53 board 已 stale：" + str(f.get("code")) + " @ " + str(f.get("path")) + " " + str(f.get("reason"))[:180])
                    else:
                        t = _task_from_board(bdoc, tr)
                        if t is None:
                            add("board_task_missing", "$.task_ref.task_id", "board 中已无任务 " + tr["task_id"])
                        else:
                            bslot = t.get("slot") if isinstance(t.get("slot"), dict) else {}
                            if bslot.get("slot_id") != tr["slot_id"] or bslot.get("path") != bdoc.get("order", {}).get("path"):
                                add("board_slot_changed", "$.task_ref.slot_id", "board 任务槽位与线程绑定不符（slot_id/path 已变）")
                            else:
                                board_doc = bdoc
                                task = t
                                live = {"board": bdoc, "task": t}
                                checks["board"] = True

    # 逐条 entry
    questions: set[str] = set()
    answers: set[str] = set()
    cand_triples: set[tuple] = set()
    seen_ids: set[str] = set()
    counters = {k: 0 for k in KINDS}
    prev_expected: str | None = None
    sub = {"seq": True, "entry_digest": True, "chain": True, "actor": True, "refs": True, "by_reason": True, "links": True}
    for i, e in enumerate(entries):
        ep = "$.entries[" + str(i) + "]"
        if not isinstance(e, dict):
            add("schema_invalid", ep, "entry 不是对象")
            prev_expected = None
            continue
        kind = e.get("kind")
        if kind in counters:
            counters[kind] += 1
        # seq
        if e.get("seq") != i + 1 or isinstance(e.get("seq"), bool):
            sub["seq"] = False
            add("seq_mismatch", ep + ".seq", "seq 必须为 " + str(i + 1) + "，实际 " + repr(e.get("seq")))
        # prev chain
        if e.get("prev_digest") != prev_expected:
            sub["chain"] = False
            add("chain_break", ep + ".prev_digest", "prev_digest 应为 " + repr(prev_expected) + "，实际 " + repr(e.get("prev_digest")))
        # entry digest
        try:
            actual_ed = _entry_digest(e)
        except (CanonicalError, ValueError, TypeError) as exc:
            actual_ed = None
            add("entry_digest_mismatch", ep + ".entry_digest", "无法 canonical 编码：" + str(exc)[:120])
        if not isinstance(e.get("entry_digest"), str) or actual_ed != e.get("entry_digest"):
            sub["entry_digest"] = False
            add("entry_digest_mismatch", ep + ".entry_digest", "entry_digest 与条目内容复算不符（被改）")
        prev_expected = e.get("entry_digest") if isinstance(e.get("entry_digest"), str) else None
        # id
        eid = e.get("id")
        if not isinstance(eid, str) or not ENTRY_ID_RE.fullmatch(eid):
            sub["refs"] = False
            add("entry_id_invalid", ep + ".id", "entry id 必须形如 the_<16hex>")
        elif eid in seen_ids:
            add("entry_id_duplicate", ep + ".id", "entry id 重复：" + eid)
        else:
            seen_ids.add(eid)
        # actor
        aprob = _actor_problem(e.get("actor"))
        if aprob:
            sub["actor"] = False
            add("actor_invalid", ep + ".actor", aprob)
        if kind not in KINDS:
            add("kind_invalid", ep + ".kind", "未知 kind：" + repr(kind))
            continue
        # at
        atv = e.get("at")
        if not isinstance(atv, str) or not atv.strip() or len(atv) > 64 or any(c in atv for c in ("\r", "\n", "\x00")):
            add("at_invalid", ep + ".at", "at 必须非空 <=64（不含换行/NUL）")
        text = e.get("text")
        refs = e.get("refs") if isinstance(e.get("refs"), dict) else None
        has_by = "by" in e
        has_reason = "reason" in e
        if kind in ("instruction", "question", "answer"):
            if _text_bad(text, required=True):
                add("text_invalid", ep + ".text", kind + " 必须有非空 text（<=4000，无 NUL/CR）")
            if refs is not None:
                if any(k in refs for k in CAND_KEYS):
                    sub["refs"] = False
                    add("refs_kind_mismatch", ep + ".refs", kind + " 不能引用候选")
                if kind == "instruction" and refs:
                    sub["refs"] = False
                    add("refs_kind_mismatch", ep + ".refs", "instruction 不应带 refs")
                if kind == "question" and refs:
                    sub["refs"] = False
                    add("refs_kind_mismatch", ep + ".refs", "question 不应带 refs")
                if kind == "answer":
                    extra_r = set(refs) - {"question_id"}
                    if extra_r:
                        sub["refs"] = False
                        add("refs_kind_mismatch", ep + ".refs", "answer 的 refs 只允许 question_id，多出 " + str(sorted(extra_r)))
            if has_by or has_reason:
                sub["by_reason"] = False
                add("unexpected_decision_fields", ep, kind + " 不应带 by/reason")
            if kind == "answer":
                qid = refs.get("question_id") if refs is not None else None
                if not isinstance(qid, str) or not ENTRY_ID_RE.fullmatch(qid) or qid not in questions:
                    sub["links"] = False
                    add("answer_question_invalid", ep + ".refs.question_id", "answer 必须引用本线程更早的 question entry（实际 " + repr(qid) + "）")
                if isinstance(eid, str) and ENTRY_ID_RE.fullmatch(eid):
                    answers.add(eid)
            elif kind == "question" and isinstance(eid, str) and ENTRY_ID_RE.fullmatch(eid):
                questions.add(eid)
        else:
            # candidate / result / decision
            if kind != "decision" and (has_by or has_reason):
                sub["by_reason"] = False
                add("unexpected_decision_fields", ep, kind + " 不应带 by/reason")
            triple = None
            if refs is None:
                sub["refs"] = False
                add("candidate_refs_missing", ep + ".refs", kind + " 必须带 refs{candidate_id,candidate_set_id,candidate_digest}")
            else:
                missing = [k for k in CAND_KEYS if not isinstance(refs.get(k), str) or not refs.get(k)]
                extra_r = set(refs) - set(CAND_KEYS)
                if extra_r:
                    sub["refs"] = False
                    add("refs_kind_mismatch", ep + ".refs", kind + " 的 refs 只允许 candidate_id/candidate_set_id/candidate_digest，多出 " + str(sorted(extra_r)))
                if missing:
                    sub["refs"] = False
                    add("candidate_refs_missing", ep + ".refs", kind + " 缺少 " + ",".join(missing))
                else:
                    triple = (refs["candidate_id"], refs["candidate_set_id"], refs["candidate_digest"])
                    if not sc.CAND_RE.fullmatch(refs["candidate_id"]) or not sc.ID_RE.fullmatch(refs["candidate_set_id"]) or not HEX_RE.fullmatch(refs["candidate_digest"]):
                        sub["refs"] = False
                        add("refs_invalid_shape", ep + ".refs", "候选引用形状非法（candidate_id=sc_...，candidate_set_id=scs_<16hex>，candidate_digest=<64hex>）")
                        triple = None
            if kind == "decision":
                by = e.get("by")
                bprob = _principal_problem(by)
                if bprob:
                    sub["by_reason"] = False
                    add("decision_human_invalid", ep + ".by", "decision 需具名人类 by：" + bprob)
                reason = e.get("reason")
                if not isinstance(reason, str) or not reason.strip() or len(reason) > MAX_REASON or any(c in reason for c in ("\r", "\x00")):
                    if not isinstance(reason, str) or not reason.strip():
                        sub["by_reason"] = False
                    add("decision_reason_invalid", ep + ".reason", "decision 必须有非空 reason（<=1000，无 NUL/CR）")
                actor = e.get("actor") if isinstance(e.get("actor"), dict) else {}
                if isinstance(by, dict) and (actor.get("kind") != "human" or actor.get("id") != by.get("id")):
                    sub["by_reason"] = False
                    add("decision_actor_mismatch", ep + ".actor", "decision 的 actor 必须是同一具名人类（actor.kind=human 且 actor.id==by.id）")
            if triple is not None:
                cid, sid, cdig = triple
                if kind == "candidate":
                    cand_triples.add(triple)
                elif kind == "result":
                    if triple not in cand_triples:
                        sub["links"] = False
                        add("result_without_candidate", ep + ".refs", "result 引用的候选尚未作为 candidate 条目记在本线程：" + cid)
                elif kind == "decision":
                    if triple not in cand_triples:
                        sub["links"] = False
                        add("decision_candidate_not_in_thread", ep + ".refs", "decision 所选候选不在本线程候选记录中：" + cid)
                if board_doc is not None and task is not None:
                    # 直接按 (set,cid,digest) 实时检验真实 V7-17 候选
                    r = _inspect_candidate(root, board_doc, task, sid, cid, cdig)
                    if not r["ok"]:
                        if r["code"] == "candidate_foreign":
                            sub["refs"] = False
                            add("candidate_foreign", ep + ".refs.candidate_id", r["reason"])
                        else:
                            add(r["code"], ep + ".refs.candidate_digest", r["reason"])
                            sub["refs"] = False

    checks["entries"] = not any(i["path"].startswith("$.entries") and i["code"] == "schema_invalid" for i in issues)
    checks["seq"] = sub["seq"]
    checks["entry_digest"] = sub["entry_digest"]
    checks["chain"] = sub["chain"]
    checks["actor"] = sub["actor"]
    checks["refs"] = sub["refs"]
    checks["by_reason"] = sub["by_reason"]
    checks["links"] = sub["links"]
    checks["candidates"] = sub["refs"] and sub["links"]

    # counts
    dc = doc.get("counts")
    if isinstance(dc, dict) and dc == counters:
        checks["counts"] = True
    else:
        add("counts_mismatch", "$.counts", "counts 与实际 entries 重算不符（应为 " + json.dumps(counters, ensure_ascii=False, sort_keys=True) + "）")

    state = _state_of(issues)
    return {"issues": issues, "checks": checks, "counts": {"entries": len(entries), "kinds": counters}, "state": state, "live": live}


def _verify_item(root: Path, path: Path, expect_digest: str | None = None) -> tuple[dict, Any, dict]:
    rel = _rel_inside(root, path) or str(path)
    stem_id = path.stem if THREAD_ID_RE.fullmatch(path.stem) else ""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        issues = [{"code": "unreadable", "path": "$", "reason": "线程文件不可读：" + str(exc)[:160]}]
        item = {"id": stem_id, "path": rel, "state": "invalid", "valid": False, "stale": False, "issues": issues, "thread_digest": "", "entry_count": 0}
        return item, None, {"issues": issues, "checks": _blank_checks(), "counts": {"entries": 0}, "state": "invalid", "live": {}}
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        issues = [{"code": "bad_json", "path": "$", "reason": "线程文件不是合法严格 JSON（可能被改/坏文件）：" + str(exc)[:200]}]
        item = {"id": stem_id, "path": rel, "state": "invalid", "valid": False, "stale": False, "issues": issues, "thread_digest": "", "entry_count": 0}
        return item, None, {"issues": issues, "checks": _blank_checks(), "counts": {"entries": 0}, "state": "invalid", "live": {}}
    ev = _evaluate(root, doc, path, rel)
    issues = list(ev["issues"])
    if expect_digest is not None and (not isinstance(doc, dict) or doc.get("thread_digest") != expect_digest):
        issues.append({"code": "expected_digest_mismatch", "path": "$.thread_digest", "reason": "--expect-digest 与当前 thread_digest 不符（调用方旧版本/线程已变）"})
    state = _state_of(issues)
    doc_id = doc.get("id") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else ""
    tdig = doc.get("thread_digest") if isinstance(doc, dict) and isinstance(doc.get("thread_digest"), str) else ""
    item = {
        "id": doc_id or stem_id,
        "path": rel,
        "state": state,
        "valid": state == "valid",
        "stale": state == "stale",
        "issues": issues,
        "thread_digest": tdig,
        "entry_count": ev["counts"]["entries"],
    }
    ev2 = dict(ev)
    ev2["issues"] = issues
    ev2["state"] = state
    return item, doc, ev2


def _thread_ref_path(root: Path, target: Any) -> Path:
    s = str(target).strip()
    if THREAD_ID_RE.fullmatch(s):
        return (root / THREADS_DIR / (s + ".json")).resolve()
    p = Path(s).expanduser()
    if not p.is_absolute():
        cand = root / s
        if cand.is_file():
            p = cand
    return p.resolve()


def verify(root: Any, target: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    if expect_digest is not None and (not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest)):
        _err("NF-THR-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
    if expect_digest is not None and target is None:
        _err("NF-THR-001", "verify 的 --expect-digest 只能与具体 THREAD 同用", path="$.expect_digest")
    if target is not None:
        p = _thread_ref_path(root, target)
        if p.is_symlink() or not p.is_file():
            _err("NF-THR-002", "线程不存在或不是普通文件：" + str(p) + "（可用 nf task-thread list 查看）", path=str(target))
        item, _doc, _ev = _verify_item(root, p, expect_digest)
        state = item["state"]
        report: dict[str, Any] = {
            "schema": VERIFY_SCHEMA,
            "scope": "thread",
            "target": str(target),
            "state": state,
            "valid": state == "valid",
            "stale": state == "stale",
            "id": item["id"],
            "thread_path": item["path"],
            "thread_digest": item["thread_digest"],
            "counts": {"threads": 1, "entries": item["entry_count"], "valid": 1 if state == "valid" else 0, "invalid": 1 if state == "invalid" else 0, "stale": 1 if state == "stale" else 0},
            "issues": item["issues"],
            "checks": _ev.get("checks", {}),
            "items": [item],
            "verify_digest": "",
        }
        report["verify_digest"] = digest({k: v for k, v in report.items() if k != "verify_digest"})
        _check_schema("verify", report, "verify 报告")
        return report
    # all
    items: list[dict] = []
    all_issues: list[dict] = []
    base = root / THREADS_DIR
    if base.is_dir() and not base.is_symlink():
        for p in sorted(base.glob("*.json")):
            if p.is_symlink() or not p.is_file():
                continue
            item, _d, _e = _verify_item(root, p, None)
            items.append(item)
            all_issues.extend(item["issues"])
    counts = {
        "threads": len(items),
        "entries": sum(i["entry_count"] for i in items),
        "valid": sum(1 for i in items if i["state"] == "valid"),
        "invalid": sum(1 for i in items if i["state"] == "invalid"),
        "stale": sum(1 for i in items if i["state"] == "stale"),
    }
    state = "invalid" if counts["invalid"] else ("stale" if counts["stale"] else "valid")
    report = {
        "schema": VERIFY_SCHEMA,
        "scope": "all",
        "target": None,
        "state": state,
        "valid": state == "valid",
        "stale": state == "stale",
        "id": "",
        "thread_path": "",
        "thread_digest": "",
        "counts": counts,
        "issues": all_issues,
        "checks": {},
        "items": items,
        "verify_digest": "",
    }
    report["verify_digest"] = digest({k: v for k, v in report.items() if k != "verify_digest"})
    _check_schema("verify", report, "verify 报告")
    return report


def _require_valid(root: Path, target: Any, expect_digest: Any = None) -> tuple[dict, str, dict]:
    report = verify(root, target, expect_digest)
    if report["state"] == "invalid":
        first = (report.get("issues") or [{}])[0]
        _err("NF-THR-003", "任务线程完整性校验失败（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:240], path=first.get("path"), result=report)
    if report["state"] == "stale":
        first = (report.get("issues") or [{}])[0]
        _err("NF-THR-004", "任务线程已 stale：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:240], path=first.get("path"), result=report)
    p = _thread_ref_path(root, target)
    doc = loads_strict(p.read_bytes())
    rel = _rel_inside(root, p) or str(p)
    ev = _evaluate(root, doc, p, rel)
    return doc, rel, ev


# --------------------------------------------------------------------------- views

def _questions_view(entries: list[dict]) -> list[dict]:
    rows: dict[str, dict] = {}
    order: list[str] = []
    for e in entries:
        if e.get("kind") == "question":
            qid = e.get("id")
            if qid not in rows:
                rows[qid] = {
                    "question_id": qid, "seq": e.get("seq"), "text": e.get("text", ""),
                    "asked_by": copy.deepcopy(e.get("actor")), "asked_at": e.get("at"),
                    "answer_ids": [], "answer_count": 0, "answered": False,
                }
                order.append(qid)
    for e in entries:
        if e.get("kind") == "answer":
            qid = (e.get("refs") or {}).get("question_id")
            if qid in rows:
                rows[qid]["answer_ids"].append(e.get("id"))
                rows[qid]["answer_count"] += 1
                rows[qid]["answered"] = True
    return [rows[q] for q in order]


def _decisions_view(entries: list[dict]) -> list[dict]:
    out: list[dict] = []
    for e in entries:
        if e.get("kind") != "decision":
            continue
        refs = e.get("refs") or {}
        out.append({
            "entry_id": e.get("id"), "seq": e.get("seq"),
            "candidate_id": refs.get("candidate_id"), "candidate_set_id": refs.get("candidate_set_id"),
            "candidate_digest": refs.get("candidate_digest"),
            "by": copy.deepcopy(e.get("by")), "reason": e.get("reason"), "at": e.get("at"),
        })
    return out


def _filtered(entries: list[dict], kinds: list[str]) -> list[dict]:
    if not kinds:
        return list(entries)
    return [e for e in entries if e.get("kind") in kinds]


def show(root: Any, thread: Any, kinds: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    norm_kinds = _norm_kinds(kinds)
    if expect_digest is not None and (not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest)):
        _err("NF-THR-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
    doc, rel, _ev = _require_valid(root, thread, expect_digest)
    entries = doc["entries"]
    shown = _filtered(entries, norm_kinds)
    questions = _questions_view(entries)
    decisions = _decisions_view(entries)
    res: dict[str, Any] = {
        "schema": SHOW_SCHEMA,
        "id": doc["id"],
        "state": "valid",
        "task_ref": copy.deepcopy(doc["task_ref"]),
        "created_at": doc["created_at"],
        "updated_at": doc["updated_at"],
        "entries": copy.deepcopy(shown),
        "shown": len(shown),
        "kinds": norm_kinds,
        "counts": copy.deepcopy(doc["counts"]),
        "questions": questions,
        "decisions": decisions,
        "current_decision": copy.deepcopy(decisions[-1]) if decisions else None,
        "thread_digest": doc["thread_digest"],
        "show_digest": "",
    }
    res["show_digest"] = digest({k: v for k, v in res.items() if k != "show_digest"})
    _check_schema("show", res, "show 结果")
    return res


def _board_task_view(board_doc: dict, task: dict) -> dict:
    result = task.get("result")
    error = task.get("error")
    out: dict[str, Any] = {
        "task_id": task["id"],
        "slot_id": task["slot"]["slot_id"],
        "slot": {"slot_id": task["slot"]["slot_id"], "path": task["slot"]["path"], "pointer": task["slot"]["pointer"]},
        "instruction": task.get("instruction", ""),
        "status": task.get("status"),
        "attempt": task.get("attempt"),
        "max_attempts": task.get("max_attempts"),
        "blocked_by": list(task.get("blocked_by") or []),
        "result": copy.deepcopy(result) if isinstance(result, dict) else None,
        "error": copy.deepcopy(error) if isinstance(error, dict) else None,
    }
    return out


def context(root: Any, thread: Any, kinds: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    norm_kinds = _norm_kinds(kinds)
    if expect_digest is not None and (not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest)):
        _err("NF-THR-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
    doc, rel, ev = _require_valid(root, thread, expect_digest)
    entries = doc["entries"]
    shown = _filtered(entries, norm_kinds)
    live = ev.get("live") or {}
    board_doc = live.get("board")
    task = live.get("task")
    if not isinstance(board_doc, dict) or not isinstance(task, dict):  # pragma: no cover - _require_valid ensures
        _err("NF-THR-004", "上下文不可用：board 绑定未能复核", path="$.task_ref")
    questions = _questions_view(entries)
    decisions = _decisions_view(entries)
    by_kind = {k: [copy.deepcopy(e) for e in entries if e.get("kind") == k] for k in KINDS}
    res: dict[str, Any] = {
        "schema": CONTEXT_SCHEMA,
        "id": doc["id"],
        "state": "valid",
        "task_ref": copy.deepcopy(doc["task_ref"]),
        "board_task": _board_task_view(board_doc, task),
        "entries": copy.deepcopy(shown),
        "shown": len(shown),
        "kinds": norm_kinds,
        "counts": copy.deepcopy(doc["counts"]),
        "instructions": by_kind["instruction"],
        "questions": questions,
        "answers": by_kind["answer"],
        "candidates": by_kind["candidate"],
        "results": by_kind["result"],
        "decisions": decisions,
        "current_decision": copy.deepcopy(decisions[-1]) if decisions else None,
        "open_questions": [q for q in questions if not q["answered"]],
        "thread_digest": doc["thread_digest"],
        "context_digest": "",
    }
    res["context_digest"] = digest({k: v for k, v in res.items() if k != "context_digest"})
    _check_schema("context", res, "context 结果")
    return res


def list_threads(root: Any) -> dict:
    root = Path(root).resolve()
    base = root / THREADS_DIR
    items: list[dict] = []
    if base.is_dir() and not base.is_symlink():
        for p in sorted(base.glob("*.json")):
            if p.is_symlink() or not p.is_file():
                continue
            item, doc, _ev = _verify_item(root, p, None)
            rec: dict[str, Any] = {
                "id": item["id"] or p.stem,
                "path": item["path"],
                "state": item["state"],
                "valid": item["valid"],
                "issues": item["issues"],
                "thread_digest": item["thread_digest"],
                "entry_count": item["entry_count"],
            }
            if isinstance(doc, dict) and isinstance(doc.get("task_ref"), dict) and all(isinstance(doc["task_ref"].get(k), str) for k in ("board_id", "board_path", "board_digest", "task_id", "slot_id")):
                rec["task_ref"] = copy.deepcopy(doc["task_ref"])
            items.append(rec)
    counts = {
        "valid": sum(1 for i in items if i["state"] == "valid"),
        "invalid": sum(1 for i in items if i["state"] == "invalid"),
        "stale": sum(1 for i in items if i["state"] == "stale"),
    }
    res: dict[str, Any] = {
        "schema": LIST_SCHEMA,
        "root": str(root),
        "threads": items,
        "count": len(items),
        "counts": counts,
        "invalid": [i["id"] or i["path"] for i in items if i["state"] == "invalid"],
        "stale": [i["id"] or i["path"] for i in items if i["state"] == "stale"],
        "list_digest": "",
    }
    res["list_digest"] = digest({k: v for k, v in res.items() if k != "list_digest"})
    _check_schema("list", res, "list 结果")
    return res


def _semantic_entry(entry: dict) -> dict:
    return {k: v for k, v in entry.items() if k not in ("seq", "id", "prev_digest", "entry_digest")}


def _find_prior_candidate_trio(entries: list[dict], candidate_id: Any, candidate_set: Any, what: str) -> tuple[str, str, str]:
    if not isinstance(candidate_id, str) or not sc.CAND_RE.fullmatch(candidate_id):
        _err("NF-THR-001", "--candidate 必须是 sc_... id：" + repr(candidate_id), path="$.candidate_id")
    trios: list[tuple[str, str, str]] = []
    for e in entries:
        if e.get("kind") != "candidate":
            continue
        refs = e.get("refs") or {}
        if refs.get("candidate_id") != candidate_id:
            continue
        if candidate_set is not None and refs.get("candidate_set_id") != candidate_set:
            continue
        t = (refs["candidate_id"], refs["candidate_set_id"], refs["candidate_digest"])
        if t not in trios:
            trios.append(t)
    if not trios:
        _err("NF-THR-005", what + " 只能引用本线程已记录的 candidate 条目；候选 " + candidate_id + (("（--set " + str(candidate_set) + "）") if candidate_set else "") + " 尚未作为 candidate append 到本线程；零写", path="$.candidate_id")
    if len(trios) > 1:
        _err("NF-THR-006", "候选 " + candidate_id + " 在本线程出现在多个候选集合：" + ", ".join(t[1] for t in trios) + "；请显式 --set 指定（零写）", path="$.candidate_id")
    return trios[0]


def _finish_operation(action: str, doc: dict, rel: str, entry: dict | None, *, written: bool, already: bool) -> dict:
    res: dict[str, Any] = {
        "schema": OPERATION_SCHEMA,
        "action": action,
        "written": bool(written),
        "already": bool(already),
        "id": doc["id"],
        "path": rel,
        "thread_digest": doc["thread_digest"],
        "counts": copy.deepcopy(doc["counts"]),
        "thread": copy.deepcopy(doc),
        "operation_digest": "",
    }
    if entry is not None:
        res["entry"] = copy.deepcopy(entry)
    res["operation_digest"] = digest({k: v for k, v in res.items() if k != "operation_digest"})
    _check_schema("operation", res, action + " 结果")
    return res


# --------------------------------------------------------------------------- append / decide

def _append_core(root: Path, thread: Any, kind: Any, actor: Any, *, at: Any, text: Any,
                 candidate_set: Any, candidate_id: Any, candidate_digest: Any,
                 question_id: Any, answer_id: Any, by: Any, reason: Any,
                 expect_digest: Any, action: str) -> dict:
    if not isinstance(kind, str) or kind not in KINDS:
        _err("NF-THR-001", "--kind 只允许 " + "|".join(KINDS) + "，实际 " + repr(kind), path="$.kind")
    if expect_digest is not None and (not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest)):
        _err("NF-THR-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
    if candidate_digest is not None and (not isinstance(candidate_digest, str) or not HEX_RE.fullmatch(candidate_digest)):
        _err("NF-THR-001", "--candidate-digest 必须为 64 位小写 hex", path="$.candidate_digest")
    doc, rel, ev = _require_valid(root, thread, expect_digest)
    entries = doc["entries"]
    if len(entries) >= MAX_ENTRIES:
        _err("NF-THR-006", "线程 entries 已达 " + str(MAX_ENTRIES) + " 条上限；拒绝继续追加（不丢旧条目）", path="$.entries")
    live = ev.get("live") or {}
    board_doc = live.get("board")
    task = live.get("task")
    if not isinstance(board_doc, dict) or not isinstance(task, dict):  # pragma: no cover
        _err("NF-THR-004", "线程 board 绑定未能复核", path="$.task_ref")
    at_s = _at_text(at)
    text_s = _norm_text(text, required=(kind in ("instruction", "question", "answer")), what="--text")
    refs_out: dict[str, str] | None = None
    by_out: dict | None = None
    reason_out: str | None = None
    actor_out: dict
    has_cand_args = candidate_id is not None or candidate_set is not None or candidate_digest is not None
    has_qa_args = question_id is not None or answer_id is not None

    if kind in ("instruction", "question", "answer"):
        if has_cand_args:
            _err("NF-THR-001", kind + " 不接受 --candidate/--set/--candidate-digest", path="$.refs")
        if by is not None or reason is not None:
            _err("NF-THR-001", kind + " 不接受 --by/--reason（仅 decision 使用）", path="$.by")
        if actor is None:
            _err("NF-THR-001", "--actor 必填（形如 ai:writer / human:alice / system:validator）", path="$.actor")
        actor_out = _parse_actor(actor)
        if kind == "answer":
            if answer_id is not None:
                _err("NF-THR-001", "answer 的 --answer-id 不允许；answer 自身即回答条目，只需 --question-id", path="$.answer_id")
            if not isinstance(question_id, str) or not ENTRY_ID_RE.fullmatch(question_id):
                _err("NF-THR-001", "answer 必填 --question-id（本线程更早的 the_<16hex> question 条目，可用 nf task-thread show 查看）", path="$.question_id")
            q = next((e for e in entries if e.get("kind") == "question" and e.get("id") == question_id), None)
            if q is None:
                _err("NF-THR-005", "answer 引用的 question 不在本线程：" + question_id + "；零写", path="$.question_id")
            refs_out = {"question_id": question_id}
        else:
            if has_qa_args:
                _err("NF-THR-001", kind + " 不接受 --question-id/--answer-id", path="$.refs")
    elif kind == "candidate":
        if by is not None or reason is not None:
            _err("NF-THR-001", "candidate 不接受 --by/--reason（仅 decision 使用）", path="$.by")
        if has_qa_args:
            _err("NF-THR-001", "candidate 不接受 --question-id/--answer-id", path="$.refs")
        if actor is None:
            _err("NF-THR-001", "--actor 必填（形如 ai:writer / human:alice / system:validator）", path="$.actor")
        actor_out = _parse_actor(actor)
        if candidate_id is None:
            _err("NF-THR-001", "candidate 必填 --candidate sc_... 与 --set scs_...（真实 V7-17 候选）", path="$.candidate_id")
        r = _resolve_candidate(root, board_doc, task, candidate_set, candidate_id, candidate_digest)
        refs_out = {"candidate_id": candidate_id, "candidate_set_id": r["candidate_set_id"], "candidate_digest": r["candidate_digest"]}
    elif kind == "result":
        if by is not None or reason is not None:
            _err("NF-THR-001", "result 不接受 --by/--reason（仅 decision 使用）", path="$.by")
        if has_qa_args:
            _err("NF-THR-001", "result 不接受 --question-id/--answer-id", path="$.refs")
        if actor is None:
            _err("NF-THR-001", "--actor 必填（形如 ai:writer / human:alice / system:validator）", path="$.actor")
        actor_out = _parse_actor(actor)
        if candidate_set is not None and (not isinstance(candidate_set, str) or not sc.ID_RE.fullmatch(candidate_set)):
            _err("NF-THR-001", "--set 必须是 scs_<16hex> id", path="$.set")
        trio = _find_prior_candidate_trio(entries, candidate_id, candidate_set, "result")
        if candidate_digest is not None and candidate_digest != trio[2]:
            _err("NF-THR-005", "伪造 digest：--candidate-digest 与本线程候选真实 digest 不符；零写", path="$.candidate_digest")
        # 再次实时复核该候选真实存在且槽位匹配（防线程有效但外部已变；_require_valid 已验，保留显式核对）
        r = _resolve_candidate(root, board_doc, task, trio[1], trio[0], trio[2])
        refs_out = {"candidate_id": trio[0], "candidate_set_id": trio[1], "candidate_digest": r["candidate_digest"]}
    else:  # decision
        if has_qa_args:
            _err("NF-THR-001", "decision 不接受 --question-id/--answer-id", path="$.refs")
        if by is None:
            _err("NF-THR-006", "decision 必须具名人类 --by（如 --by alice 或 --by human:alice）；零写", path="$.by")
        principal = _normalize_human(by, what="by")
        if not isinstance(reason, str) or not reason.strip():
            _err("NF-THR-006", "decision 必须给非空 --reason（为什么选它，<=1000）；零写", path="$.reason")
        reason_out = reason.strip()
        if len(reason_out) > MAX_REASON or any(c in reason_out for c in ("\r", "\x00")):
            _err("NF-THR-006", "decision --reason 必须 <=1000 字符且不含 NUL/CR；零写", path="$.reason")
        by_out = principal
        if actor is None:
            actor_out = {"kind": "human", "id": principal["id"]}
        else:
            actor_out = _parse_actor(actor)
            if actor_out.get("kind") != "human" or actor_out.get("id") != principal["id"]:
                _err("NF-THR-006", "decision 的 --actor 必须是同一具名人类 human:" + principal["id"] + "（与 --by 一致）；零写", path="$.actor")
        if candidate_set is not None and (not isinstance(candidate_set, str) or not sc.ID_RE.fullmatch(candidate_set)):
            _err("NF-THR-001", "--set 必须是 scs_<16hex> id", path="$.set")
        trio = _find_prior_candidate_trio(entries, candidate_id, candidate_set, "decision")
        if candidate_digest is not None and candidate_digest != trio[2]:
            _err("NF-THR-005", "伪造 digest：--candidate-digest 与本线程候选真实 digest 不符；零写", path="$.candidate_digest")
        r = _resolve_candidate(root, board_doc, task, trio[1], trio[0], trio[2])
        refs_out = {"candidate_id": trio[0], "candidate_set_id": trio[1], "candidate_digest": r["candidate_digest"]}

    # 幂等：decision 精确相同（候选+by.id+reason）无论 at 都幂等；其它 kind 仅最后一条完全相同（含 at/text/refs/by）幂等。
    if kind == "decision":
        for e in entries:
            if e.get("kind") != "decision":
                continue
            refs = e.get("refs") or {}
            b = e.get("by") or {}
            if (refs.get("candidate_id"), refs.get("candidate_set_id"), refs.get("candidate_digest")) == (refs_out["candidate_id"], refs_out["candidate_set_id"], refs_out["candidate_digest"]) \
                    and b.get("id") == by_out["id"] and e.get("reason") == reason_out:
                return _finish_operation(action, doc, rel, e, written=False, already=True)
    else:
        if entries:
            last = entries[-1]
            if (last.get("kind") == kind and last.get("actor") == actor_out and last.get("at") == at_s
                    and last.get("text") == text_s and last.get("refs") == refs_out):
                return _finish_operation(action, doc, rel, last, written=False, already=True)

    seq = len(entries) + 1
    prev_digest = entries[-1]["entry_digest"] if entries else None
    entry: dict[str, Any] = {
        "seq": seq,
        "id": _entry_id(doc["id"], seq, prev_digest),
        "kind": kind,
        "actor": actor_out,
        "at": at_s,
        "prev_digest": prev_digest,
    }
    if text_s is not None:
        entry["text"] = text_s
    if refs_out is not None:
        entry["refs"] = refs_out
    if by_out is not None:
        entry["by"] = by_out
    if reason_out is not None:
        entry["reason"] = reason_out
    entry["entry_digest"] = _entry_digest(entry)
    doc["entries"].append(entry)
    doc["updated_at"] = at_s
    _seal_thread(doc)
    _check_schema("thread", doc, "追加后的任务线程", code="NF-THR-003")
    # 写入前自检：复算应 valid
    ev_new = _evaluate(root, doc, root / THREADS_DIR / (doc["id"] + ".json"), rel)
    if ev_new["state"] != "valid":
        first = (ev_new.get("issues") or [{}])[0]
        code = "NF-THR-004" if ev_new["state"] == "stale" else "NF-THR-003"
        _err(code, "追加写入前自检未通过：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:200], path=first.get("path"))
    target = root / THREADS_DIR / (doc["id"] + ".json")
    write_bytes_atomic(target, canonical_bytes(doc))
    try:
        back_raw = target.read_bytes()
        back = loads_strict(back_raw)
    except (OSError, JsonParseError, CanonicalError) as exc:  # pragma: no cover
        _err("NF-THR-003", "append 写入后读回自检失败：" + rel + ": " + str(exc)[:160], path=rel)
    if back != doc or back_raw != canonical_bytes(doc):  # pragma: no cover
        _err("NF-THR-003", "append 写入后字节/digest 自检不符：" + rel, path=rel)
    return _finish_operation(action, doc, rel, entry, written=True, already=False)


def append(root: Any, thread: Any, kind: Any, actor: Any = None, *, at: Any = None, text: Any = None,
           candidate_set: Any = None, candidate_id: Any = None, candidate_digest: Any = None,
           question_id: Any = None, answer_id: Any = None, by: Any = None, reason: Any = None,
           expect_digest: Any = None) -> dict:
    return _append_core(Path(root).resolve(), thread, kind, actor, at=at, text=text, candidate_set=candidate_set,
                        candidate_id=candidate_id, candidate_digest=candidate_digest,
                        question_id=question_id, answer_id=answer_id, by=by, reason=reason,
                        expect_digest=expect_digest, action="append")


def decide(root: Any, thread: Any, candidate_id: Any, by: Any, reason: Any, *, candidate_set: Any = None,
           at: Any = None, text: Any = None, expect_digest: Any = None, actor: Any = None,
           candidate_digest: Any = None) -> dict:
    return _append_core(Path(root).resolve(), thread, "decision", actor, at=at, text=text,
                        candidate_set=candidate_set, candidate_id=candidate_id, candidate_digest=candidate_digest,
                        question_id=None, answer_id=None, by=by, reason=reason,
                        expect_digest=expect_digest, action="decide")


# --------------------------------------------------------------------------- search

def search(root: Any, thread: Any, query: Any, kinds: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    norm_kinds = _norm_kinds(kinds)
    if not isinstance(query, str) or not query.strip():
        _err("NF-THR-001", "search 需要非空 QUERY（只在指定线程内搜索，无全局搜索）", path="$.query")
    q = query.strip()
    if len(q) > 200 or any(c in q for c in ("\r", "\n", "\x00")):
        _err("NF-THR-001", "QUERY 必须 <=200 字符且不含换行/NUL", path="$.query")
    if expect_digest is not None and (not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest)):
        _err("NF-THR-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
    doc, rel, _ev = _require_valid(root, thread, expect_digest)
    entries = _filtered(doc["entries"], norm_kinds)
    needle = q.casefold()
    matches: list[dict] = []
    for e in entries:
        fields: list[tuple[str, Any]] = [
            ("text", e.get("text")), ("kind", e.get("kind")), ("at", e.get("at")), ("id", e.get("id")),
            ("actor.id", (e.get("actor") or {}).get("id")),
        ]
        refs = e.get("refs") or {}
        for rk in ("candidate_id", "candidate_set_id", "candidate_digest", "question_id", "answer_id"):
            fields.append(("refs." + rk, refs.get(rk)))
        by = e.get("by") or {}
        fields.append(("by.id", by.get("id")))
        fields.append(("by.name", by.get("name")))
        fields.append(("reason", e.get("reason")))
        hit: list[str] = []
        for fname, val in fields:
            if isinstance(val, str) and needle in val.casefold():
                if fname not in hit:
                    hit.append(fname)
        if hit:
            m = copy.deepcopy(e)
            m["matched_fields"] = hit
            matches.append(m)
    res: dict[str, Any] = {
        "schema": SEARCH_SCHEMA,
        "scope": "thread",
        "thread_id": doc["id"],
        "query": q,
        "kinds": norm_kinds,
        "matches": matches,
        "match_count": len(matches),
        "scanned": len(entries),
        "thread_digest": doc["thread_digest"],
        "search_digest": "",
    }
    res["search_digest"] = digest({k: v for k, v in res.items() if k != "search_digest"})
    _check_schema("search", res, "search 结果")
    return res


# --------------------------------------------------------------------------- human renderers

def _refs_brief(refs: Any) -> str:
    if not isinstance(refs, dict) or not refs:
        return ""
    return " refs=" + json.dumps(refs, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def render_show(res: dict) -> str:
    tr = res.get("task_ref") or {}
    lines = [
        "任务线程 " + str(res.get("id")) + " · 状态 " + str(res.get("state")),
        "绑定 board=" + str(tr.get("board_id")) + " path=" + str(tr.get("board_path")) + " task=" + str(tr.get("task_id")) + " slot=" + str(tr.get("slot_id")),
        "计数 " + " ".join(k + "=" + str((res.get("counts") or {}).get(k, 0)) for k in KINDS) + " · 显示 " + str(res.get("shown")) + "/" + str(len(res.get("entries") or [])) + " · thread_digest=" + str(res.get("thread_digest")),
    ]
    for e in res.get("entries") or []:
        actor = e.get("actor") or {}
        text = e.get("text")
        line = "#" + str(e.get("seq")) + " [" + str(e.get("kind")) + "] " + str(actor.get("kind")) + ":" + str(actor.get("id")) + " @" + str(e.get("at"))
        if text:
            line += " · " + str(text)
        line += _refs_brief(e.get("refs"))
        if e.get("by"):
            line += " by=" + str((e.get("by") or {}).get("id")) + " reason=" + str(e.get("reason"))
        lines.append(line)
    cd = res.get("current_decision")
    if cd:
        lines.append("当前决定：候选 " + str(cd.get("candidate_id")) + " set=" + str(cd.get("candidate_set_id")) + " digest=" + str(cd.get("candidate_digest")) + " by=" + str((cd.get("by") or {}).get("id")) + " reason=" + str(cd.get("reason")))
    else:
        lines.append("当前决定：尚无（未 decision）")
    return "\n".join(lines)


def render_context(res: dict) -> str:
    tr = res.get("task_ref") or {}
    bt = res.get("board_task") or {}
    lines = [
        "任务上下文 " + str(res.get("id")) + " · board=" + str(tr.get("board_id")) + " task=" + str(tr.get("task_id")) + " slot=" + str(tr.get("slot_id")),
        "V7-53 任务：status=" + str(bt.get("status")) + " attempt=" + str(bt.get("attempt")) + "/" + str(bt.get("max_attempts")) + " · 指令：" + str(bt.get("instruction")),
    ]
    for e in res.get("entries") or []:
        actor = e.get("actor") or {}
        line = "#" + str(e.get("seq")) + " [" + str(e.get("kind")) + "] " + str(actor.get("kind")) + ":" + str(actor.get("id")) + " @" + str(e.get("at"))
        if e.get("text"):
            line += " · " + str(e.get("text"))
        line += _refs_brief(e.get("refs"))
        if e.get("by"):
            line += " by=" + str((e.get("by") or {}).get("id")) + " reason=" + str(e.get("reason"))
        lines.append(line)
    for q in res.get("questions") or []:
        lines.append("问题 " + str(q.get("question_id")) + " 回答数=" + str(q.get("answer_count")) + " " + str(q.get("text")))
    cd = res.get("current_decision")
    lines.append("当前决定：" + (str(cd.get("candidate_id")) + " by=" + str((cd.get("by") or {}).get("id")) + " reason=" + str(cd.get("reason")) if cd else "尚无"))
    return "\n".join(lines)


def render_list(res: dict) -> str:
    lines = ["任务线程清单：count=" + str(res.get("count")) + " valid=" + str((res.get("counts") or {}).get("valid", 0)) + " invalid=" + str((res.get("counts") or {}).get("invalid", 0)) + " stale=" + str((res.get("counts") or {}).get("stale", 0))]
    for t in res.get("threads") or []:
        tr = t.get("task_ref") or {}
        lines.append(str(t.get("id")) + " · " + str(t.get("state")) + " · " + str(t.get("path")) + " · task=" + str(tr.get("task_id")) + " slot=" + str(tr.get("slot_id")) + " · entries=" + str(t.get("entry_count")))
    return "\n".join(lines)


def render_operation(res: dict) -> str:
    e = res.get("entry") or {}
    return ("task-thread " + str(res.get("action")) + " written=" + ("true" if res.get("written") else "false") + " already=" + ("true" if res.get("already") else "false")
            + " id=" + str(res.get("id")) + " path=" + str(res.get("path"))
            + (" seq=" + str(e.get("seq")) + " entry=" + str(e.get("id")) + " kind=" + str(e.get("kind")) if e else "")
            + " thread_digest=" + str(res.get("thread_digest")))


def render_search(res: dict) -> str:
    lines = ["线程内搜索 " + str(res.get("thread_id")) + " · query=" + str(res.get("query")) + " · 命中 " + str(res.get("match_count")) + "/" + str(res.get("scanned")) + "（scope=thread，不含其它线程）"]
    for m in res.get("matches") or []:
        lines.append("#" + str(m.get("seq")) + " [" + str(m.get("kind")) + "] " + str((m.get("actor") or {}).get("id")) + " · " + str(m.get("text") or "")[:160] + " · matched=" + ",".join(m.get("matched_fields") or []))
    return "\n".join(lines)


def render_verify(res: dict) -> str:
    c = res.get("counts") or {}
    lines = ["task-thread verify scope=" + str(res.get("scope")) + " state=" + str(res.get("state")) + " threads=" + str(c.get("threads")) + " entries=" + str(c.get("entries")) + " valid=" + str(c.get("valid")) + " invalid=" + str(c.get("invalid")) + " stale=" + str(c.get("stale"))]
    for i in res.get("issues") or []:
        lines.append(" - " + str(i.get("code")) + " @ " + str(i.get("path")) + " " + str(i.get("reason")))
    for it in res.get("items") or []:
        if res.get("scope") == "all":
            lines.append(str(it.get("id")) + " · " + str(it.get("state")) + " · " + str(it.get("path")))
    return "\n".join(lines)
