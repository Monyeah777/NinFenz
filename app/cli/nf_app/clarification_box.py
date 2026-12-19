"""V7-54 澄清问题箱（nf-clarification-box/1）纯 Python 引擎。

为 V7-53 ai-task-board 的真实任务/槽位登记结构化澄清问题（choice|fill）：
ask 只收 choice（>=2 唯一非空 options）或 fill（非空 prompt/合理长度），任务与槽位必须是
<root>/ai-task-boards/*.json 中真实存在且完整性 valid 的任务；
open 的 blocking 问题未答时 context.complete=false 且 blocking_questions 列 id（不猜默认值）；
answer 由具名 human（human:<name>）给 option 之一或非空填空 -> status=answered + answer{value,by,at,answer_digest}
+ history，并写 clarification-answers/ 与 clarification-context/ 档案（source_ref 可追 question→answer→task→slot）；
只有 open 可答；close：answered→closed（resolved，保留 answer），open→withdrawn（必须给 reason）；
closed/withdrawn 不可再答、不可重关。verify 复算 closed schema/digest/id/questions/history/上下文/
答案档案/V7-53 任务槽位引用（board 或 slot 变更 -> stale）。本工具不调用 AI/LLM/provider；未接 MCP/Studio。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator

from . import ai_task_board as atb
from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import write_json_atomic
from .paths import schema_dir

BOX_SCHEMA = "nf-clarification-box/1"
ANSWER_SCHEMA = "nf-clarification-answer/1"
CONTEXT_SCHEMA = "nf-clarification-context/1"
OPERATION_SCHEMA = "nf-clarification-box-operation/1"
SHOW_SCHEMA = "nf-clarification-box-show/1"
LIST_SCHEMA = "nf-clarification-box-list/1"
VERIFY_SCHEMA = "nf-clarification-box-verify/1"
BOXES_DIR = "clarification-boxes"
CONTEXT_DIR = "clarification-context"
ANSWERS_DIR = "clarification-answers"

BOX_RE = re.compile(r"^clb_[0-9a-f]{16}$")
QUESTION_RE = re.compile(r"^clq_[0-9a-f]{16}$")
ITEM_RE = re.compile(r"^cci_[0-9a-f]{16}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
HUMAN_RE = re.compile(r"^human:[^\s].{0,62}$")
KINDS = ("choice", "fill")
STATUSES = ("open", "answered", "closed", "withdrawn")
ACTIONS = ("ask", "answer", "close")
PROMPT_MAX = 1000
OPTION_MAX = 100
OPTIONS_MIN = 2
OPTIONS_MAX = 20
FILL_MAX = 4000
REASON_MAX = 1000
BY_MAX = 64
AT_MAX = 64
HUMAN_RESERVED = {"ai", "bot", "assistant", "auto", "system", "model", "llm", "machine"}

SCHEMA_FILES = {
    "box": "nf-clarification-box.schema.json",
    "answer": "nf-clarification-answer.schema.json",
    "context": "nf-clarification-context.schema.json",
    "operation": "nf-clarification-box-operation.schema.json",
    "show": "nf-clarification-box-show.schema.json",
    "list": "nf-clarification-box-list.schema.json",
    "verify": "nf-clarification-box-verify.schema.json",
}
STALE_CODES = {"board_missing", "board_invalid", "board_changed", "task_missing", "task_mismatch", "slot_mismatch"}
CHECK_KEYS = ("schema", "box_digest", "box_id", "questions", "history", "task_ref", "context", "answers")

_FIX = {
    "NF-CLB-001": "按 nf clarification-box --help 与 app/schema/clarification_box/ closed schema 修正输入：kind=choice 需 2..20 个唯一非空 --option；fill 不可带 option；prompt 非空 <=1000；--by 必须是具名 human（human:<name> 或 <name>，拒绝 ai/bot/auto 等）；--reason 非空 <=1000；--at <=64 字符",
    "NF-CLB-002": "核对 --root 与引用：任务必须是 <root>/ai-task-boards/*.json 中真实存在且有效的 V7-53 任务（att_ id 或唯一 slot_id）；box 用 clb_ id 或文件路径；question 用 box 内 clq_ id；不存在/不可读/坏 JSON 不创建不编造",
    "NF-CLB-003": "不要手改 clarification-boxes/ clarification-context/ clarification-answers/；用 nf clarification-box verify BOX 看 issues[].code/path 定位；box/context/answer 摘要被改或档案缺失/不符都会失败；本工具不自动修复",
    "NF-CLB-004": "V7-53 任务/槽位引用已 stale（ai-task-board 文件缺失/非法/摘要不符/任务或槽位已变）：写操作拒绝零写，context/verify fail-closed；从当前有效 ai-task-board 重新 ask 新 box；不要手改旧 box 的 task_ref",
    "NF-CLB-005": "状态机拒绝：仅 status=open 可 answer；仅 open|answered 可 close（answered→closed，open→withdrawn 需 reason）；answered/closed/withdrawn 不可再答，closed/withdrawn 不可重关；零写",
}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=fix or _FIX.get(code, "按 nf clarification-box --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _at(at: Any) -> str:
    if at is None:
        return now_iso()
    if not isinstance(at, str) or not at.strip() or len(at.strip()) > AT_MAX:
        _err("NF-CLB-001", "--at 必须是非空字符串（<=" + str(AT_MAX) + "，如 2026-12-19T02:20:00Z）", path="$.at")
    return at.strip()


def _schema_root() -> Path:
    return schema_dir() / "clarification_box"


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


def _schema_issues(key: str, doc: Any, limit: int = 20) -> list[dict]:
    errs = sorted(_validator(key).iter_errors(doc), key=lambda e: (_epath(e), e.message))
    return [{"code": "schema_invalid", "path": _epath(e), "reason": str(e.message)[:400]} for e in errs[:limit]]


def _check_schema(key: str, doc: Any, what: str) -> None:
    issues = _schema_issues(key, doc)
    if issues:
        first = issues[0]
        _err("NF-CLB-001", what + "不符合 closed schema：" + first["path"] + " " + first["reason"], path=first["path"])


def _rel_inside(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def _norm_human(by: Any) -> str:
    """具名人类：human:<name> 或 <name> -> human:<name>；拒绝空、占位/机器名、ai:/bot: 等。"""
    if not isinstance(by, str) or not by.strip():
        _err("NF-CLB-001", "--by 必填：回答/关闭必须具名 human（如 --by alice 或 --by human:alice）", path="$.by")
    raw = by.strip()
    if len(raw) > BY_MAX + 6:
        _err("NF-CLB-001", "--by 过长（<=" + str(BY_MAX) + " 字符）", path="$.by")
    low = raw.lower()
    if low.startswith("human:"):
        name = raw[6:].strip()
    else:
        for prefix in ("ai:", "bot:", "assistant:", "model:", "system:", "machine:", "llm:", "agent:"):
            if low.startswith(prefix):
                _err("NF-CLB-001", "回答/关闭必须由具名人类给出，拒绝机器身份：" + raw[:40], path="$.by")
        name = raw
    if not name or len(name) > BY_MAX:
        _err("NF-CLB-001", "--by 的具名人物为空或过长（1.." + str(BY_MAX) + "）", path="$.by")
    if any(ord(ch) < 32 for ch in name):
        _err("NF-CLB-001", "--by 不得含控制字符", path="$.by")
    if name.lower() in HUMAN_RESERVED:
        _err("NF-CLB-001", "--by 必须是具名人类，拒绝占位名/机器名：" + name, path="$.by")
    out = "human:" + name
    if not HUMAN_RE.match(out):
        _err("NF-CLB-001", "--by 不是合法具名 human：" + raw[:40], path="$.by")
    return out


def _is_human_token(value: Any) -> bool:
    return isinstance(value, str) and bool(HUMAN_RE.match(value)) and value[6:].strip().lower() not in HUMAN_RESERVED


def _text(value: Any, what: str, *, max_len: int, path: str) -> str:
    if not isinstance(value, str):
        _err("NF-CLB-001", what + " 必须是非空字符串", path=path)
    s = value.strip()
    if not s:
        _err("NF-CLB-001", what + " 不能为空（拒绝空/纯空白）", path=path)
    if len(s) > max_len:
        _err("NF-CLB-001", what + " 过长（<=" + str(max_len) + " 字符，实际 " + str(len(s)) + "）", path=path)
    return s


def _validate_input(kind: Any, prompt: Any, options: Any, blocking: Any) -> tuple[str, str, list[str] | None, bool]:
    if kind not in KINDS:
        _err("NF-CLB-001", "--kind 必须是 choice 或 fill，实际：" + repr(kind), path="$.kind")
    if not isinstance(blocking, bool):
        _err("NF-CLB-001", "blocking 必须是 bool", path="$.blocking")
    p = _text(prompt, "prompt", max_len=PROMPT_MAX, path="$.prompt")
    if kind == "fill":
        if options:
            _err("NF-CLB-001", "fill 题不得带 options（填空直接 --answer/--value 文本）", path="$.options")
        return kind, p, None, blocking
    opts_in = list(options or [])
    if len(opts_in) < OPTIONS_MIN:
        _err("NF-CLB-001", "choice 至少需要 " + str(OPTIONS_MIN) + " 个 options（用 --option 重复给）", path="$.options")
    if len(opts_in) > OPTIONS_MAX:
        _err("NF-CLB-001", "choice 至多 " + str(OPTIONS_MAX) + " 个 options", path="$.options")
    opts: list[str] = []
    seen: set[str] = set()
    for i, o in enumerate(opts_in):
        if not isinstance(o, str):
            _err("NF-CLB-001", "option 必须是字符串", path="$.options[" + str(i) + "]")
        s = o.strip()
        if not s:
            _err("NF-CLB-001", "option 不能为空/纯空白", path="$.options[" + str(i) + "]")
        if len(s) > OPTION_MAX:
            _err("NF-CLB-001", "option 过长（<=" + str(OPTION_MAX) + " 字符）", path="$.options[" + str(i) + "]")
        if s in seen:
            _err("NF-CLB-001", "choice options 必须唯一，重复：" + repr(s), path="$.options[" + str(i) + "]")
        seen.add(s)
        opts.append(s)
    return kind, p, opts, blocking


# --------------------------------------------------------------------------- ids / context projection

def _box_seed(task_ref: dict) -> dict:
    return {"task_ref": task_ref, "task_id": task_ref["task_id"], "slot_id": task_ref["slot_id"]}


def box_id_for(task_ref: dict) -> str:
    return "clb_" + digest(_box_seed(task_ref))[:16]


def question_id_for(box_id: str, kind: str, prompt: str, options: list[str] | None) -> str:
    return "clq_" + digest({"box_id": box_id, "kind": kind, "prompt": prompt, "options": options or []})[:16]


def context_item_id(task_id: str, question_id: str) -> str:
    return "cci_" + digest({"task_id": task_id, "question_id": question_id})[:16]


def answer_digest(answer: dict) -> str:
    return digest({k: v for k, v in answer.items() if k != "answer_digest"})


def answer_source_ref(task_id: str, question_id: str) -> str:
    return ANSWERS_DIR + "/" + task_id + "/" + question_id + ".json"


def context_path_for(task_id: str) -> str:
    return CONTEXT_DIR + "/" + task_id + ".json"


def build_context(box: dict, box_path: str) -> dict:
    """由 box 纯函数投影出上下文档案（不读时钟）：只有已确认 answer 的题进 items；open 列 id；blocking 阻塞。"""
    items: list[dict] = []
    open_ids: list[str] = []
    blocking: list[str] = []
    tref = box["task_ref"]
    for q in box["questions"]:
        if q["status"] == "open":
            open_ids.append(q["id"])
            if q["blocking"]:
                blocking.append(q["id"])
        if q["status"] in ("answered", "closed") and isinstance(q.get("answer"), dict):
            a = q["answer"]
            items.append({
                "id": context_item_id(box["task_id"], q["id"]),
                "question_id": q["id"],
                "question_kind": q["kind"],
                "prompt": q["prompt"],
                "answer_digest": a["answer_digest"],
                "value": a["value"],
                "by": a["by"],
                "at": a["at"],
                "task_id": box["task_id"],
                "slot_id": box["slot_id"],
                "board_id": tref["board_id"],
                "board_digest": tref["board_digest"],
                "source_ref": answer_source_ref(box["task_id"], q["id"]),
            })
    ctx: dict = {
        "schema": CONTEXT_SCHEMA,
        "task_id": box["task_id"],
        "slot_id": box["slot_id"],
        "task_ref": tref,
        "box_id": box["id"],
        "box_path": box_path,
        "box_digest": box["box_digest"],
        "items": items,
        "open_questions": open_ids,
        "blocking_questions": blocking,
        "complete": len(blocking) == 0,
    }
    ctx["context_digest"] = digest(ctx)
    return ctx


def build_answer_record(box: dict, q: dict, at: str) -> dict:
    a = q["answer"]
    rec: dict = {
        "schema": ANSWER_SCHEMA,
        "task_id": box["task_id"],
        "slot_id": box["slot_id"],
        "board_id": box["task_ref"]["board_id"],
        "board_digest": box["task_ref"]["board_digest"],
        "box_id": box["id"],
        "question_id": q["id"],
        "kind": q["kind"],
        "prompt": q["prompt"],
        "answer": {"value": a["value"], "by": a["by"], "at": a["at"], "answer_digest": a["answer_digest"]},
        "recorded_at": at,
    }
    rec["record_digest"] = digest(rec)
    return rec


def _seal_box(doc: dict) -> dict:
    doc["box_digest"] = digest({k: v for k, v in doc.items() if k != "box_digest"})
    issues = _schema_issues("box", doc)
    if issues:  # pragma: no cover - engine guard
        _err("NF-CLB-001", "box 自检 closed schema 失败：" + issues[0]["path"] + " " + issues[0]["reason"], path=issues[0]["path"])
    return doc


def _append_history(history: list[dict], at: str, action: str, question_id: str, frm: str | None, to: str, by: str | None, detail: str | None) -> dict:
    if len(history) >= 4000:
        _err("NF-CLB-005", "history 已达 4000 条上限；拒绝继续追加（不丢旧历史）", path="$.history")
    entry = {"seq": len(history) + 1, "at": at, "action": action, "question_id": question_id, "from": frm, "to": to, "by": by, "detail": detail}
    history.append(entry)
    return entry


# --------------------------------------------------------------------------- storage / loading

def _box_ref_path(root: Path, ref: Any) -> Path:
    s = str(ref or "").strip()
    if BOX_RE.fullmatch(s):
        return root / BOXES_DIR / (s + ".json")
    p = Path(s).expanduser()
    if not p.is_absolute():
        cand = root / s
        if cand.is_file():
            p = cand
    return p.resolve()


def _load_box(root: Path, target: Any) -> tuple[Path, Any, str]:
    p = _box_ref_path(root, target)
    if not p.is_file():
        _err("NF-CLB-002", "box 不存在或不是普通文件：" + str(p) + "（可用 nf clarification-box list 查看已有 box）", path=str(target))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-CLB-002", "box 不可读：" + str(p) + ": " + str(exc), path=str(target))
    try:
        doc = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-CLB-002", "box 不是合法严格 JSON（可能被改/坏文件）：" + str(exc), path=str(target))
    rel = _rel_inside(root, p) or str(p)
    return p, doc, rel


def _read_rel_json(root: Path, rel: str) -> tuple[Any, str | None]:
    """返回 (doc, error)；error in missing|unreadable|invalid|None。"""
    p = root / rel
    if not p.is_file():
        return None, "missing"
    try:
        raw = p.read_bytes()
    except OSError:
        return None, "unreadable"
    try:
        return loads_strict(raw), None
    except JsonParseError:
        return None, "invalid"


def _save_checked(root: Path, path: Path, doc: dict, what: str) -> None:
    try:
        write_json_atomic(path, doc, canonical=True)
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-CLB-003", "写入 " + what + " 失败：" + str(exc), path=str(path))
    if raw != canonical_bytes(doc):  # pragma: no cover
        _err("NF-CLB-003", what + " 写入后字节/canonical 自检不符：" + str(path), path=str(path))


# --------------------------------------------------------------------------- verify

def _finish_report(doc: Any, box_path: str, issues: list[dict], checks: dict, counts: dict, summary: dict) -> dict:
    hard = [i for i in issues if i["code"] not in STALE_CODES]
    stale = [i for i in issues if i["code"] in STALE_CODES]
    state = "invalid" if hard else ("stale" if stale else "valid")
    rep: dict = {
        "schema": VERIFY_SCHEMA,
        "box_path": box_path,
        "box_id": doc.get("id") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else "",
        "box_digest": doc.get("box_digest") if isinstance(doc, dict) and isinstance(doc.get("box_digest"), str) else "",
        "task_id": doc.get("task_id") if isinstance(doc, dict) and isinstance(doc.get("task_id"), str) else "",
        "slot_id": doc.get("slot_id") if isinstance(doc, dict) and isinstance(doc.get("slot_id"), str) else "",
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


def _zero_summary() -> dict:
    return {"questions": 0, "open": 0, "blocking_open": 0, "answered": 0, "closed": 0, "withdrawn": 0, "context_items": 0}


def _summary_of(doc: Any) -> dict:
    s = _zero_summary()
    if isinstance(doc, dict) and isinstance(doc.get("questions"), list):
        for q in doc["questions"]:
            if not isinstance(q, dict):
                continue
            s["questions"] += 1
            st = q.get("status")
            if st in STATUSES:
                s[st] += 1
            if st == "open" and q.get("blocking") is True:
                s["blocking_open"] += 1
    return s


def _check_task_ref(root: Path, doc: dict, issues: list[dict]) -> bool:
    tref = doc["task_ref"]
    ok = True
    expect_path = atb.BOARDS_DIR + "/" + tref["board_id"] + ".json"
    if tref["board_path"] != expect_path:
        ok = False
        issues.append({"code": "board_changed", "path": "$.task_ref.board_path", "reason": "task_ref.board_path 必须等于 " + expect_path})
    if tref["task_id"] != doc["task_id"] or tref["slot_id"] != doc["slot_id"]:
        ok = False
        issues.append({"code": "task_mismatch", "path": "$.task_ref", "reason": "task_ref.task_id/slot_id 与 box.task_id/slot_id 不一致"})
    p = root / expect_path
    if not p.is_file():
        issues.append({"code": "board_missing", "path": "$.task_ref.board_path", "reason": "引用的 V7-53 ai-task-board 文件缺失：" + expect_path})
        return False
    try:
        bdoc = loads_strict(p.read_bytes())
    except (OSError, JsonParseError) as exc:
        issues.append({"code": "board_invalid", "path": "$.task_ref.board_path", "reason": "引用的 ai-task-board 不可读/坏 JSON：" + str(exc)[:200]})
        return False
    try:
        brep = atb._integrity(root, bdoc, expect_path)
    except Exception as exc:  # pragma: no cover - defensive
        issues.append({"code": "board_invalid", "path": "$.task_ref.board_path", "reason": "ai-task-board 完整性复算异常：" + str(exc)[:200]})
        return False
    if brep.get("state") != "valid":
        first = (brep.get("issues") or [{"code": "invalid", "path": "$", "reason": "invalid"}])[0]
        issues.append({"code": "board_changed", "path": "$.task_ref.board_path", "reason": "V7-53 ai-task-board 已 " + str(brep.get("state")) + "（" + str(first.get("code")) + " @ " + str(first.get("path")) + "）：" + str(first.get("reason"))[:240]})
        return False
    if bdoc.get("id") != tref["board_id"] or bdoc.get("board_digest") != tref["board_digest"]:
        issues.append({"code": "board_changed", "path": "$.task_ref.board_digest", "reason": "ai-task-board id/board_digest 与 task_ref 不一致（board 已变）"})
        return False
    task = next((t for t in bdoc["tasks"] if isinstance(t, dict) and t.get("id") == doc["task_id"]), None)
    if task is None:
        issues.append({"code": "task_missing", "path": "$.task_ref.task_id", "reason": "task_ref.task_id 不在引用的 ai-task-board 中：" + str(doc["task_id"])})
        return False
    slot = task.get("slot") if isinstance(task.get("slot"), dict) else {}
    if slot.get("slot_id") != doc["slot_id"]:
        ok = False
        issues.append({"code": "slot_mismatch", "path": "$.slot_id", "reason": "box.slot_id 与 V7-53 任务 slot.slot_id 不一致"})
    if slot.get("slot_id") != tref["slot_id"] or slot.get("path") != tref["slot_path"] or slot.get("pointer") != tref["slot_pointer"]:
        ok = False
        issues.append({"code": "task_mismatch", "path": "$.task_ref", "reason": "task_ref 的 slot_id/slot_path/slot_pointer 与 V7-53 任务 slot 不一致"})
    return ok


def _check_question(q: Any, box_id: str, i: int, issues: list[dict]) -> tuple[bool, list[str]]:
    qp = "$.questions[" + str(i) + "]"
    bad: list[str] = []
    if not isinstance(q, dict):
        return False, bad
    qid = q.get("id")
    if not isinstance(qid, str) or not QUESTION_RE.fullmatch(qid):
        bad.append(qp + ".id")
        issues.append({"code": "question_id_invalid", "path": qp + ".id", "reason": "question id 必须为 clq_<16hex>"})
    kind = q.get("kind")
    if kind == "choice":
        opts = q.get("options")
        if not isinstance(opts, list) or len(opts) < OPTIONS_MIN or len(set(opts)) != len(opts) or any(not isinstance(o, str) or not o.strip() for o in opts):
            bad.append(qp + ".options")
            issues.append({"code": "question_options_invalid", "path": qp + ".options", "reason": "choice 必须带 >=2 个唯一非空 options"})
    elif kind == "fill":
        if "options" in q:
            bad.append(qp + ".options")
            issues.append({"code": "question_options_invalid", "path": qp + ".options", "reason": "fill 题不得带 options"})
    else:
        bad.append(qp + ".kind")
        issues.append({"code": "question_kind_invalid", "path": qp + ".kind", "reason": "kind 必须为 choice|fill"})
    want = question_id_for(box_id, q.get("kind"), q.get("prompt"), q.get("options"))
    if qid != want:
        bad.append(qp + ".id")
        issues.append({"code": "question_id_mismatch", "path": qp + ".id", "reason": "question id 与 box/kind/prompt/options 复算不符"})
    st = q.get("status")
    ans = q.get("answer")
    closed = q.get("closed")
    if st not in STATUSES:
        bad.append(qp + ".status")
        issues.append({"code": "question_status_invalid", "path": qp + ".status", "reason": "status 必须为 open|answered|closed|withdrawn"})
        return False, bad
    if st == "open":
        if "answer" in q:
            bad.append(qp + ".answer")
            issues.append({"code": "unexpected_answer", "path": qp + ".answer", "reason": "open 问题不能带 answer"})
        if "closed" in q:
            bad.append(qp + ".closed")
            issues.append({"code": "unexpected_closed", "path": qp + ".closed", "reason": "open 问题不能带 closed"})
    else:
        if st == "withdrawn":
            if "answer" in q:
                bad.append(qp + ".answer")
                issues.append({"code": "unexpected_answer", "path": qp + ".answer", "reason": "withdrawn（未答直接关闭）问题不能带 answer"})
        else:
            if not isinstance(ans, dict):
                bad.append(qp + ".answer")
                issues.append({"code": "answer_missing", "path": qp + ".answer", "reason": st + " 问题必须带 answer"})
            else:
                ad = ans.get("answer_digest")
                try:
                    want_ad = answer_digest(ans)
                except CanonicalError:
                    want_ad = None
                if ad != want_ad:
                    bad.append(qp + ".answer.answer_digest")
                    issues.append({"code": "answer_digest_mismatch", "path": qp + ".answer.answer_digest", "reason": "answer_digest 复算不符（answer.value/by/at 被改）"})
                if not _is_human_token(ans.get("by")):
                    bad.append(qp + ".answer.by")
                    issues.append({"code": "answer_by_invalid", "path": qp + ".answer.by", "reason": "answer.by 必须是具名 human:<name>"})
                val = ans.get("value")
                if not isinstance(val, str) or not val:
                    bad.append(qp + ".answer.value")
                    issues.append({"code": "answer_value_invalid", "path": qp + ".answer.value", "reason": "answer.value 必须非空字符串"})
                elif q.get("kind") == "choice" and val not in (q.get("options") or []):
                    bad.append(qp + ".answer.value")
                    issues.append({"code": "answer_not_option", "path": qp + ".answer.value", "reason": "choice answer.value 不在 options 中"})
        if st in ("closed", "withdrawn"):
            if not isinstance(closed, dict):
                bad.append(qp + ".closed")
                issues.append({"code": "closed_missing", "path": qp + ".closed", "reason": st + " 问题必须带 closed{by,at,reason}"})
            else:
                if not _is_human_token(closed.get("by")):
                    bad.append(qp + ".closed.by")
                    issues.append({"code": "closed_by_invalid", "path": qp + ".closed.by", "reason": "closed.by 必须是具名 human:<name>"})
                if not isinstance(closed.get("reason"), str) or not closed.get("reason").strip():
                    bad.append(qp + ".closed.reason")
                    issues.append({"code": "closed_reason_missing", "path": qp + ".closed.reason", "reason": "closed.reason 必须非空"})
        else:
            if "closed" in q:
                bad.append(qp + ".closed")
                issues.append({"code": "unexpected_closed", "path": qp + ".closed", "reason": st + " 问题不能带 closed"})
    return not bad, bad


def _check_history(doc: dict, issues: list[dict]) -> bool:
    ok = True
    by_q: dict[str, dict] = {q["id"]: q for q in doc["questions"]}
    last: dict[str, dict] = {}
    seen: dict[str, bool] = {}
    for i, e in enumerate(doc["history"]):
        hp = "$.history[" + str(i) + "]"
        if e.get("seq") != i + 1:
            ok = False
            issues.append({"code": "history_seq_mismatch", "path": hp + ".seq", "reason": "history.seq 必须从 1 连续递增"})
        qid = e.get("question_id")
        if qid not in by_q:
            ok = False
            issues.append({"code": "history_unknown_question", "path": hp + ".question_id", "reason": "history 指向不存在的 question：" + str(qid)})
            continue
        action = e.get("action")
        frm = e.get("from")
        to = e.get("to")
        legal = (
            action == "ask" and frm is None and to == "open" and not seen.get(qid)
            or action == "answer" and frm == "open" and to == "answered"
            or action == "close" and ((frm == "open" and to == "withdrawn") or (frm == "answered" and to == "closed"))
        )
        if not legal:
            ok = False
            issues.append({"code": "history_transition_invalid", "path": hp, "reason": "非法动作/状态转移：" + str(action) + " " + str(frm) + "->" + str(to)})
        if action in ("answer", "close"):
            if not _is_human_token(e.get("by")):
                ok = False
                issues.append({"code": "history_by_invalid", "path": hp + ".by", "reason": action + " history 必须带具名 human by"})
            if action == "close" and (not isinstance(e.get("detail"), str) or not e.get("detail").strip()):
                ok = False
                issues.append({"code": "history_reason_missing", "path": hp + ".detail", "reason": "close history 必须带 reason（detail）"})
        if action == "ask":
            seen[qid] = True
        last[qid] = e
    for q in doc["questions"]:
        qid = q["id"]
        if qid not in seen:
            ok = False
            issues.append({"code": "history_missing_question", "path": "$.history", "reason": "问题缺少 ask history：" + qid})
        elif last[qid].get("to") != q.get("status"):
            ok = False
            issues.append({"code": "history_state_mismatch", "path": "$.history", "reason": "问题当前 status 与 history 末条 to 不一致：" + qid})
    return ok


def _verify_box(root: Path, doc: Any, box_path: str) -> dict:
    """只读复算：closed schema/digest/id/questions/history/answer archive/context/task_ref；返回 verify 报告（不抛）。"""
    root = Path(root)
    issues: list[dict] = []
    checks = {k: False for k in CHECK_KEYS}
    counts = {"questions": 0, "history": 0, "context_items": 0, "answers_checked": 0}
    summary = _zero_summary()
    if not isinstance(doc, dict):
        issues.append({"code": "schema_invalid", "path": "$", "reason": "box 不是 JSON 对象"})
        return _finish_report(doc, box_path, issues, checks, counts, summary)
    summary = _summary_of(doc)
    schema_issues = _schema_issues("box", doc)
    checks["schema"] = not schema_issues
    if schema_issues:
        issues.extend(schema_issues)
        return _finish_report(doc, box_path, issues, checks, counts, summary)
    questions: list[dict] = doc["questions"]
    history: list[dict] = doc["history"]
    counts["questions"] = len(questions)
    counts["history"] = len(history)

    # box_digest
    try:
        want = digest({k: v for k, v in doc.items() if k != "box_digest"})
    except CanonicalError as exc:
        want = None
        issues.append({"code": "box_not_canonical", "path": "$", "reason": "box 不可 canonical：" + str(exc)})
    checks["box_digest"] = want == doc["box_digest"]
    if not checks["box_digest"]:
        issues.append({"code": "box_digest_mismatch", "path": "$.box_digest", "reason": "box_digest 复算不符：box/questions/history/task_ref 任一字段被改"})
    # box id
    try:
        want_id = box_id_for(doc["task_ref"])
    except (CanonicalError, KeyError):
        want_id = None
    checks["box_id"] = want_id == doc["id"]
    if not checks["box_id"]:
        issues.append({"code": "box_id_mismatch", "path": "$.id", "reason": "box id 与 task_ref 静态种子复算不符"})

    # questions
    q_ok = True
    seen_ids: set[str] = set()
    for i, q in enumerate(questions):
        good, _bad = _check_question(q, doc["id"], i, issues)
        q_ok = q_ok and good
        if isinstance(q, dict) and isinstance(q.get("id"), str):
            if q["id"] in seen_ids:
                q_ok = False
                issues.append({"code": "duplicate_question", "path": "$.questions[" + str(i) + "].id", "reason": "question id 重复：" + q["id"]})
            seen_ids.add(q["id"])
    checks["questions"] = q_ok
    checks["history"] = _check_history(doc, issues)

    # task_ref -> V7-53 board/task/slot (stale)
    checks["task_ref"] = _check_task_ref(root, doc, issues)

    # context archive (must equal pure projection of box)
    ctx_ok = True
    expect_rel = context_path_for(doc["task_id"])
    stored, cerr = _read_rel_json(root, expect_rel)
    if cerr is not None:
        ctx_ok = False
        issues.append({"code": "context_missing" if cerr == "missing" else "context_invalid", "path": expect_rel, "reason": "上下文档案缺失/不可读/坏 JSON：" + str(cerr)})
    else:
        cissues = _schema_issues("context", stored)
        if cissues:
            ctx_ok = False
            issues.extend(cissues)
        else:
            try:
                want_ctx = build_context(doc, box_path)
            except (CanonicalError, KeyError) as exc:
                want_ctx = None
                ctx_ok = False
                issues.append({"code": "context_invalid", "path": expect_rel, "reason": "无法从 box 投影期望上下文：" + str(exc)})
            if want_ctx is not None:
                counts["context_items"] = len(stored.get("items", []))
                summary["context_items"] = len(stored.get("items", []))
                stored_dig = stored.get("context_digest")
                try:
                    want_dig = digest({k: v for k, v in stored.items() if k != "context_digest"})
                except CanonicalError:
                    want_dig = None
                if stored_dig != want_dig:
                    ctx_ok = False
                    issues.append({"code": "context_digest_mismatch", "path": expect_rel + "#context_digest", "reason": "context_digest 复算不符（上下文档案被改）"})
                stored_body = {k: v for k, v in stored.items() if k != "context_digest"}
                want_body = {k: v for k, v in want_ctx.items() if k != "context_digest"}
                if stored_body != want_body:
                    ctx_ok = False
                    issues.append({"code": "context_mismatch", "path": expect_rel, "reason": "上下文档案与 box 当前投影不一致（items/open_questions/blocking_questions/complete/box_digest 等）"})
    checks["context"] = ctx_ok

    # answer archive records (trace: answer -> question -> task -> slot)
    ans_ok = True
    for q in questions:
        if q.get("status") not in ("answered", "closed"):
            continue
        if not isinstance(q.get("answer"), dict):
            ans_ok = False
            continue
        counts["answers_checked"] += 1
        rel = answer_source_ref(doc["task_id"], q["id"])
        rec, rerr = _read_rel_json(root, rel)
        if rerr is not None:
            ans_ok = False
            issues.append({"code": "answer_archive_missing" if rerr == "missing" else "answer_archive_invalid", "path": rel, "reason": "答案档案缺失/不可读/坏 JSON：" + str(rerr)})
            continue
        arises = _schema_issues("answer", rec)
        if arises:
            ans_ok = False
            issues.extend(arises)
            continue
        try:
            want_rec_digest = digest({k: v for k, v in rec.items() if k != "record_digest"})
        except CanonicalError:
            want_rec_digest = None
        if rec.get("record_digest") != want_rec_digest:
            ans_ok = False
            issues.append({"code": "answer_record_digest_mismatch", "path": rel + "#record_digest", "reason": "答案档案 record_digest 复算不符（档案被改）"})
        expect = {
            "task_id": doc["task_id"], "slot_id": doc["slot_id"], "board_id": doc["task_ref"]["board_id"],
            "board_digest": doc["task_ref"]["board_digest"], "box_id": doc["id"],
            "question_id": q["id"], "kind": q.get("kind"), "prompt": q.get("prompt"), "answer": q["answer"],
        }
        for k, v in expect.items():
            if rec.get(k) != v:
                ans_ok = False
                issues.append({"code": "answer_archive_mismatch", "path": rel + "#" + k, "reason": "答案档案字段 " + k + " 与 box 当前 question/answer/task_ref 不一致"})
    checks["answers"] = ans_ok
    return _finish_report(doc, box_path, issues, checks, counts, summary)


# --------------------------------------------------------------------------- ask / answer / close

def _resolve_task(root: Path, ref: Any, board: Any = None) -> tuple[dict, Path, dict, dict, dict]:
    """在 <root>/ai-task-boards/*.json 解析真实 V7-53 任务；返回 (task_ref, box_path, task, board_doc, board_rep)。"""
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-CLB-001", "缺任务引用（att_ id 或 slot_id）", path="$.task")
    ref = ref.strip()
    if board is not None:
        bp = atb._board_ref_path(root, board)
        files = [bp] if bp.is_file() else []
        if not files:
            _err("NF-CLB-002", "指定的 --board 不存在：" + str(board), path="$.board")
    else:
        bdir = root / atb.BOARDS_DIR
        files = sorted(bdir.glob("*.json")) if bdir.is_dir() else []
    matches: list[tuple[Path, dict, dict, dict]] = []
    invalid_boards = 0
    for p in files:
        try:
            doc = loads_strict(p.read_bytes())
        except (OSError, JsonParseError):
            invalid_boards += 1
            continue
        if not isinstance(doc, dict) or not isinstance(doc.get("tasks"), list):
            invalid_boards += 1
            continue
        task = None
        for t in doc["tasks"]:
            if not isinstance(t, dict):
                continue
            ts = t.get("slot") if isinstance(t.get("slot"), dict) else {}
            if t.get("id") == ref or ts.get("slot_id") == ref:
                task = t
                break
        if task is None:
            continue
        rel = _rel_inside(root, p) or str(p)
        rep = atb._integrity(root, doc, rel)
        matches.append((p, doc, rep, task))
    if not matches:
        _err("NF-CLB-002", "V7-53 任务不存在：" + repr(ref) + "（必须在 <root>/ai-task-boards/*.json 中真实存在；可用 nf ai-task-board show/list 查看）", path="$.task")
    valid = [m for m in matches if m[2].get("state") == "valid"]
    if len(valid) > 1:
        _err("NF-CLB-001", "slot_id/任务同时出现在多个有效 board 中，请用 --board 指定：" + ", ".join(str(m[1].get("id")) for m in valid), path="$.task")
    if not valid:
        first_rep = matches[0][2]
        first = (first_rep.get("issues") or [{"code": "invalid", "path": "$", "reason": "invalid"}])[0]
        if first_rep.get("state") == "stale":
            _err("NF-CLB-004", "引用的 V7-53 任务所在 board 已 stale，拒绝引用：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:300], path=str(first.get("path")), result=first_rep)
        _err("NF-CLB-003", "引用的 V7-53 任务所在 board 完整性失败，拒绝引用：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:300], path=str(first.get("path")), result=first_rep)
    p, bdoc, brep, task = valid[0]
    rel = _rel_inside(root, p) or str(p)
    slot = task["slot"]
    task_ref = {
        "board_id": bdoc["id"],
        "board_path": rel,
        "board_digest": bdoc["board_digest"],
        "task_id": task["id"],
        "slot_id": slot["slot_id"],
        "slot_path": slot["path"],
        "slot_pointer": slot["pointer"],
    }
    return task_ref, root / BOXES_DIR / (box_id_for(task_ref) + ".json"), task, bdoc, brep


def _mutation_context(root: Any, target: Any) -> tuple[Path, Path, str, dict, dict]:
    root = Path(root).resolve()
    p, doc, rel = _load_box(root, target)
    rep = _verify_box(root, doc, rel)
    if not rep["valid"]:
        first = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "integrity fail"}
        if rep["state"] == "stale":
            _err("NF-CLB-004", "box 已 stale（V7-53 任务/槽位引用已变），拒绝写入：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:300], path=str(first.get("path")), result=rep)
        _err("NF-CLB-003", "box 完整性校验失败，拒绝写入：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:300], path=str(first.get("path")), result=rep)
    return root, p, rel, doc, rep


def _op(action: str, written: bool, already: bool, root: Path, box: dict, box_path: str, question: dict, human: str) -> dict:
    ctx = build_context(box, box_path)
    res: dict = {
        "schema": OPERATION_SCHEMA,
        "action": action,
        "written": written,
        "already": already,
        "box_path": box_path,
        "box_id": box["id"],
        "box_digest": box["box_digest"],
        "task_id": box["task_id"],
        "slot_id": box["slot_id"],
        "question": question,
        "box": box,
        "context": ctx,
        "human": human,
    }
    return res


def render_operation(res: dict) -> str:
    q = res.get("question") or {}
    ctx = res.get("context") or {}
    verb = "already（幂等未重写）" if res.get("already") else "已写入"
    lines = [
        "澄清问题箱 " + str(res.get("box_id")) + " · " + str(res.get("action")) + " " + verb + " · " + str(res.get("box_path")),
        "- [" + str(q.get("status")) + "] " + str(q.get("id")) + " (" + str(q.get("kind")) + ", " + ("blocking" if q.get("blocking") else "optional") + ") " + str(q.get("prompt")),
        "上下文：" + str(ctx.get("task_id")) + " @ " + str(ctx.get("slot_id")) + " · items=" + str(len(ctx.get("items") or []))
        + " open=" + str(len(ctx.get("open_questions") or [])) + " blocking=" + str(len(ctx.get("blocking_questions") or []))
        + " complete=" + ("true" if ctx.get("complete") else "false"),
    ]
    if ctx.get("blocking_questions"):
        lines.append("仍阻塞（不猜值，需人类回答）：" + ", ".join(str(x) for x in ctx["blocking_questions"]))
    return chr(10).join(lines)


def ask(root: Path, task_ref: Any, kind: Any, prompt: Any, *, options: Any = None, blocking: bool = True, at: str | None = None, board: Any = None) -> dict:
    root = Path(root).resolve()
    at_s = _at(at)
    kind_c, prompt_c, opts, blocking_c = _validate_input(kind, prompt, options, blocking)
    tref, target, task, _bdoc, _brep = _resolve_task(root, task_ref, board)
    bid = box_id_for(tref)
    rel = BOXES_DIR + "/" + bid + ".json"
    qid = question_id_for(bid, kind_c, prompt_c, opts)
    if target.is_file():
        root, p, rel, doc, _rep = _mutation_context(root, bid)
        existing = next((q for q in doc["questions"] if q["id"] == qid), None)
        if existing is not None:
            if existing.get("blocking") != blocking_c:
                _err("NF-CLB-001", "同一问题已存在但 blocking 不同（已有 " + str(existing.get("blocking")) + "）；拒绝改写已有问题的 blocking", path="$.questions")
            res = _op("ask", False, True, root, doc, rel, existing, "")
            res["human"] = render_operation(res)
            return res
        question: dict = {"id": qid, "kind": kind_c, "prompt": prompt_c, "blocking": blocking_c, "status": "open"}
        if kind_c == "choice":
            question["options"] = opts
        doc["questions"].append(question)
        _append_history(doc["history"], at_s, "ask", qid, None, "open", None, "blocking" if blocking_c else "optional")
        _seal_box(doc)
    else:
        if kind_c == "choice":
            question = {"id": qid, "kind": kind_c, "prompt": prompt_c, "options": opts, "blocking": blocking_c, "status": "open"}
        else:
            question = {"id": qid, "kind": kind_c, "prompt": prompt_c, "blocking": blocking_c, "status": "open"}
        doc = {
            "schema": BOX_SCHEMA,
            "id": bid,
            "task_id": tref["task_id"],
            "slot_id": tref["slot_id"],
            "task_ref": tref,
            "created_at": at_s,
            "questions": [question],
            "history": [],
            "box_digest": "",
        }
        _append_history(doc["history"], at_s, "ask", qid, None, "open", None, "blocking" if blocking_c else "optional")
        _seal_box(doc)
        p = target
    ctx = build_context(doc, rel)
    _save_checked(root, p, doc, "clarification box")
    _save_checked(root, root / context_path_for(doc["task_id"]), ctx, "clarification context")
    res = _op("ask", True, False, root, doc, rel, question, "")
    res["human"] = render_operation(res)
    return res


def _find_question(doc: dict, question_id: Any) -> tuple[int, dict]:
    if not isinstance(question_id, str) or not question_id.strip():
        _err("NF-CLB-001", "缺 question 引用（clq_ id）", path="$.question")
    qref = question_id.strip()
    for i, q in enumerate(doc["questions"]):
        if q.get("id") == qref:
            return i, q
    _err("NF-CLB-002", "问题不存在：" + repr(qref) + "（用 nf clarification-box show BOX 查看本箱 clq_ id）", path="$.questions")
    raise AssertionError  # pragma: no cover


def answer(root: Path, box_ref: Any, question_id: Any, *, by: Any, value: Any = None, text: Any = None, at: str | None = None) -> dict:
    root = Path(root).resolve()
    at_s = _at(at)
    by_c = _norm_human(by)
    if value is not None and text is not None:
        _err("NF-CLB-001", "--value 与 --text 只能给一个", path="$.value")
    raw_value = value if value is not None else text
    if raw_value is None or not isinstance(raw_value, str) or not raw_value.strip():
        _err("NF-CLB-001", "answer 必须带非空 --value（choice 为 option 之一；fill 为文本，也可用 --text）", path="$.value")
    root, p, rel, doc, _rep = _mutation_context(root, box_ref)
    idx, q = _find_question(doc, question_id)
    if q.get("status") != "open":
        _err("NF-CLB-005", "只能回答 status=open 的问题：" + str(q.get("id")) + " 当前 status=" + str(q.get("status")) + "；已答/已关闭不可再答", path="$.questions[" + str(idx) + "].status")
    if q.get("kind") == "choice":
        val = raw_value.strip()
        if val not in (q.get("options") or []):
            _err("NF-CLB-001", "choice 答案必须是 options 之一：" + repr(raw_value) + "；可选=" + repr(q.get("options")), path="$.value")
    else:
        val = _text(raw_value, "fill answer", max_len=FILL_MAX, path="$.value")
    ans: dict = {"value": val, "by": by_c, "at": at_s}
    ans["answer_digest"] = digest(ans)
    q["answer"] = ans
    q["status"] = "answered"
    _append_history(doc["history"], at_s, "answer", q["id"], "open", "answered", by_c, None)
    _seal_box(doc)
    ctx = build_context(doc, rel)
    rec = build_answer_record(doc, q, at_s)
    rec_rel = answer_source_ref(doc["task_id"], q["id"])
    recurs = _schema_issues("answer", rec)
    if recurs:  # pragma: no cover - engine guard
        _err("NF-CLB-001", "answer record 自检 closed schema 失败：" + recurs[0]["path"] + " " + recurs[0]["reason"], path=recurs[0]["path"])
    _save_checked(root, root / rec_rel, rec, "clarification answer archive")
    _save_checked(root, root / context_path_for(doc["task_id"]), ctx, "clarification context")
    _save_checked(root, p, doc, "clarification box")
    res = _op("answer", True, False, root, doc, rel, q, "")
    res["human"] = render_operation(res)
    return res


def close(root: Path, box_ref: Any, question_id: Any, *, by: Any, reason: Any, at: str | None = None) -> dict:
    root = Path(root).resolve()
    at_s = _at(at)
    by_c = _norm_human(by)
    reason_c = _text(reason, "--reason", max_len=REASON_MAX, path="$.reason")
    root, p, rel, doc, _rep = _mutation_context(root, box_ref)
    idx, q = _find_question(doc, question_id)
    old = q.get("status")
    if old not in ("open", "answered"):
        _err("NF-CLB-005", "只能关闭 status=open|answered 的问题：" + str(q.get("id")) + " 当前 status=" + str(old) + "（closed/withdrawn 不可重关）", path="$.questions[" + str(idx) + "].status")
    new = "closed" if old == "answered" else "withdrawn"
    q["status"] = new
    q["closed"] = {"by": by_c, "at": at_s, "reason": reason_c}
    _append_history(doc["history"], at_s, "close", q["id"], old, new, by_c, reason_c)
    _seal_box(doc)
    ctx = build_context(doc, rel)
    _save_checked(root, root / context_path_for(doc["task_id"]), ctx, "clarification context")
    _save_checked(root, p, doc, "clarification box")
    res = _op("close", True, False, root, doc, rel, q, "")
    res["human"] = render_operation(res)
    return res


# --------------------------------------------------------------------------- read ops: show / list / context / verify

def render_show(show_doc: dict) -> str:
    s = show_doc.get("summary") or _zero_summary()
    lines = [
        "澄清问题箱 " + str(show_doc.get("box_id") or "") + " · 状态 " + str(show_doc.get("state")),
        "任务 " + str(show_doc.get("task_id")) + " @ 槽位 " + str(show_doc.get("slot_id"))
        + " · 问题=" + str(s.get("questions", 0)) + " open=" + str(s.get("open", 0)) + " blocking_open=" + str(s.get("blocking_open", 0))
        + " answered=" + str(s.get("answered", 0)) + " closed=" + str(s.get("closed", 0)) + " withdrawn=" + str(s.get("withdrawn", 0)),
    ]
    for q in show_doc.get("questions") or []:
        if not isinstance(q, dict):
            continue
        tail = ""
        if isinstance(q.get("answer"), dict):
            tail += " 答=" + str(q["answer"].get("value")) + " by=" + str(q["answer"].get("by")) + " at=" + str(q["answer"].get("at"))
        if isinstance(q.get("closed"), dict):
            tail += " 关=" + str(q["closed"].get("reason")) + " by=" + str(q["closed"].get("by"))
        opt = (" 选项=" + "/".join(str(o) for o in q.get("options") or [])) if q.get("kind") == "choice" else ""
        lines.append("- [" + str(q.get("status")) + "] " + str(q.get("id")) + " (" + str(q.get("kind")) + ", " + ("blocking" if q.get("blocking") else "optional") + ") " + str(q.get("prompt")) + opt + tail)
    ctx = show_doc.get("context")
    if isinstance(ctx, dict):
        lines.append("上下文：items=" + str(len(ctx.get("items") or [])) + " open=" + str(len(ctx.get("open_questions") or []))
                     + " blocking=" + str(len(ctx.get("blocking_questions") or [])) + " complete=" + ("true" if ctx.get("complete") else "false"))
        if ctx.get("blocking_questions") and not ctx.get("complete"):
            lines.append("  阻塞（不猜值）：" + ", ".join(str(x) for x in ctx["blocking_questions"]))
    else:
        lines.append("上下文：缺失（先完成 ask/answer/close 生成，或 context 命令）")
    issues = show_doc.get("issues") or []
    if issues:
        lines.append("问题 " + str(len(issues)) + " 条：")
        for it in issues[:20]:
            lines.append("  - " + str(it.get("code")) + " @ " + str(it.get("path")) + " " + str(it.get("reason")))
    return chr(10).join(lines)


def show(root: Path, target: Any) -> dict:
    root = Path(root).resolve()
    _p, doc, rel = _load_box(root, target)
    rep = _verify_box(root, doc, rel)
    ctx_doc = None
    if isinstance(doc, dict) and isinstance(doc.get("task_id"), str):
        ctx_doc, cerr = _read_rel_json(root, context_path_for(doc["task_id"]))
        if cerr is not None:
            ctx_doc = None
    out: dict = {
        "schema": SHOW_SCHEMA,
        "box_path": rel,
        "box_id": rep["box_id"],
        "box_digest": rep["box_digest"],
        "task_id": rep["task_id"],
        "slot_id": rep["slot_id"],
        "task_ref": doc.get("task_ref") if isinstance(doc, dict) and isinstance(doc.get("task_ref"), dict) else {},
        "state": rep["state"],
        "valid": rep["valid"],
        "stale": rep["stale"],
        "summary": rep["summary"],
        "questions": doc.get("questions") if isinstance(doc, dict) and isinstance(doc.get("questions"), list) else [],
        "history": doc.get("history") if isinstance(doc, dict) and isinstance(doc.get("history"), list) else [],
        "context": ctx_doc,
        "issues": rep["issues"],
    }
    out["human"] = render_show(out)
    out["show_digest"] = digest(out)
    return out


def list_boxes(root: Path) -> dict:
    root = Path(root).resolve()
    d = root / BOXES_DIR
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    entries: list[dict] = []
    for p in files:
        rel = _rel_inside(root, p) or str(p)
        try:
            raw = p.read_bytes()
            doc = loads_strict(raw)
        except (OSError, JsonParseError) as exc:
            entries.append({"box_id": p.stem, "box_path": rel, "task_id": "", "slot_id": "", "state": "invalid", "valid": False, "stale": False,
                            "summary": _zero_summary(), "issues_count": 1, "error": str(exc)[:200]})
            continue
        rep = _verify_box(root, doc, rel)
        entries.append({
            "box_id": rep["box_id"] or p.stem,
            "box_path": rel,
            "task_id": rep["task_id"],
            "slot_id": rep["slot_id"],
            "state": rep["state"],
            "valid": rep["valid"],
            "stale": rep["stale"],
            "summary": rep["summary"],
            "issues_count": len(rep["issues"]),
            "error": "",
        })
    out: dict = {"schema": LIST_SCHEMA, "root": str(root), "count": len(entries), "boxes": entries}
    out["list_digest"] = digest(out)
    return out


def render_list(res: dict) -> str:
    lines = ["澄清问题箱列表 · count=" + str(res.get("count", 0)) + " · root=" + str(res.get("root"))]
    for b in res.get("boxes") or []:
        s = b.get("summary") or {}
        tail = (" · error=" + str(b.get("error"))) if b.get("error") else ""
        lines.append("- " + str(b.get("box_id")) + " [" + str(b.get("state")) + "] task=" + str(b.get("task_id")) + " slot=" + str(b.get("slot_id"))
                     + " questions=" + str(s.get("questions", 0)) + " open=" + str(s.get("open", 0)) + " blocking=" + str(s.get("blocking_open", 0))
                     + " issues=" + str(b.get("issues_count", 0)) + tail)
    if not res.get("boxes"):
        lines.append("（空：尚无 clarification-boxes/*.json）")
    return chr(10).join(lines)


def _resolve_box_for_context(root: Path, task_ref: Any) -> tuple[Path, str]:
    """context --task：接受 clb_ id / box 路径 / V7-53 任务 att_ id 或唯一 slot_id。"""
    s = str(task_ref or "").strip()
    if not s:
        _err("NF-CLB-001", "context 缺 --task（att_ id / slot_id / clb_ id）", path="$.task")
    if BOX_RE.fullmatch(s):
        p = root / BOXES_DIR / (s + ".json")
        if not p.is_file():
            _err("NF-CLB-002", "box 不存在：" + str(s), path="$.task")
        return p, _rel_inside(root, p) or str(p)
    p = Path(s).expanduser()
    if not p.is_absolute():
        cand = root / s
        if cand.is_file():
            p = cand
    if p.is_file():
        p = p.resolve()
        return p, _rel_inside(root, p) or str(p)
    d = root / BOXES_DIR
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    hits: list[Path] = []
    for bp in files:
        try:
            doc = loads_strict(bp.read_bytes())
        except (OSError, JsonParseError):
            continue
        if isinstance(doc, dict) and (doc.get("task_id") == s or doc.get("slot_id") == s):
            hits.append(bp)
    if not hits:
        _err("NF-CLB-002", "该任务/槽位尚无澄清问题箱：" + repr(s) + "（先 nf clarification-box ask TASK ...）", path="$.task")
    if len(hits) > 1:
        _err("NF-CLB-001", "该任务/槽位有多个 ask 过的 box（例如 board 重派生后），请改用 clb_ id 或 box 路径", path="$.task")
    p = hits[0]
    return p, _rel_inside(root, p) or str(p)


def context(root: Path, task_ref: Any) -> dict:
    """只读零写：读取并校验上下文档案（box 投影一致、digest、V7-53 任务引用）；返回 nf-clarification-context/1。"""
    root = Path(root).resolve()
    p, rel = _resolve_box_for_context(root, task_ref)
    _p, doc, brel = _load_box(root, rel)
    rep = _verify_box(root, doc, brel)
    if not rep["valid"]:
        first = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "integrity fail"}
        if rep["state"] == "stale":
            _err("NF-CLB-004", "上下文已 stale（V7-53 任务/槽位引用已变）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:300], path=str(first.get("path")), result=rep)
        _err("NF-CLB-003", "上下文校验失败（box/context/answer 被改或不一致）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:300], path=str(first.get("path")), result=rep)
    ctx, cerr = _read_rel_json(root, context_path_for(doc["task_id"]))
    if cerr is not None or not isinstance(ctx, dict):  # pragma: no cover - verify guarantees
        _err("NF-CLB-003", "上下文档案读取失败：" + str(cerr), path=context_path_for(doc["task_id"]))
    return ctx


def render_context(ctx: dict) -> str:
    lines = [
        "澄清上下文 " + str(ctx.get("task_id")) + " @ " + str(ctx.get("slot_id")) + " · box " + str(ctx.get("box_id")) + " " + str(ctx.get("box_digest", ""))[:16],
        "complete=" + ("true" if ctx.get("complete") else "false") + " · items=" + str(len(ctx.get("items") or [])) + " · open=" + str(len(ctx.get("open_questions") or [])) + " · blocking=" + str(len(ctx.get("blocking_questions") or [])),
    ]
    if ctx.get("blocking_questions"):
        lines.append("阻塞（open blocking 未答，不猜默认值；AI 不得继续推进）：" + ", ".join(str(x) for x in ctx["blocking_questions"]))
    if ctx.get("open_questions"):
        lines.append("open 问题：" + ", ".join(str(x) for x in ctx["open_questions"]))
    for it in ctx.get("items") or []:
        lines.append("- [answered] " + str(it.get("question_id")) + " " + str(it.get("prompt")) + " => " + str(it.get("value")) + "（" + str(it.get("by")) + " @ " + str(it.get("at")) + "，source_ref=" + str(it.get("source_ref")) + "）")
    if not ctx.get("items"):
        lines.append("（尚无 confirmed answers；未回答的问题不提供任何默认值/猜测值）")
    return chr(10).join(lines)


def render_verify(res: dict) -> str:
    s = res.get("summary") or _zero_summary()
    lines = [
        "澄清问题箱 verify " + str(res.get("box_path") or "") + " · state=" + str(res.get("state")) + " · valid=" + ("true" if res.get("valid") else "false"),
        "summary: questions=%d open=%d blocking_open=%d answered=%d closed=%d withdrawn=%d context_items=%d" % (s.get("questions", 0), s.get("open", 0), s.get("blocking_open", 0), s.get("answered", 0), s.get("closed", 0), s.get("withdrawn", 0), s.get("context_items", 0)),
        "checks: " + ", ".join(k + "=" + ("ok" if v else "fail") for k, v in (res.get("checks") or {}).items()),
        "counts: questions=%d history=%d context_items=%d answers_checked=%d" % (res.get("counts", {}).get("questions", 0), res.get("counts", {}).get("history", 0), res.get("counts", {}).get("context_items", 0), res.get("counts", {}).get("answers_checked", 0)),
    ]
    issues = res.get("issues") or []
    if issues:
        lines.append("issues " + str(len(issues)) + " 条：")
        for it in issues[:30]:
            lines.append("  - " + str(it.get("code")) + " @ " + str(it.get("path")) + " " + str(it.get("reason")))
    else:
        lines.append("box/问题/回答/上下文档案/V7-53 任务槽位引用全部一致。")
    return chr(10).join(lines)


def verify(root: Path, target: Any) -> dict:
    root = Path(root).resolve()
    _p, doc, rel = _load_box(root, target)
    return _verify_box(root, doc, rel)
