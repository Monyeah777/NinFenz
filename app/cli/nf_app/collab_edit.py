"""V7-63 人机协作编辑 · nf-collab-edit/1 纯 Python 引擎。

- create：真源 source（真实文档，按空行分段）作为 base；AI 候选 candidate 初始化 working；
  绝不写 source。记录写入 collab-edits/<ced_id>.json。
- show：先 fail-closed verify；并排 base/working 段落 + 段落 diff + 每段 attribution + revisions/history。
- edit：具名人类 --by human:<name> 可编辑 AI 候选段（任何段）；每次 revision 含 seq/id/paragraph_id/
  actor{kind,id}/at/reason/op/before/after/before_digest/after_digest/rollback_to；attribution 实时重算。
- ai-edit：--agent agent:<id> 编辑同留 revision，attribution last_actor=agent；AI 不能冒充 human。
- rollback：具名人类把整段回退到 base 或指定 prior revision（--to base|revision:<seq>），
  恢复整段精确文字/digest，只影响该段；追加 rollback revision + history，不删任何历史；可再编辑。
- accept：必须显式 confirm=true + 具名人类 by（拒机器/模型身份）+ 非空 reason；仅 editing；
  accept 前真源字节/digest 不变；成功才把 working 渲染写入真实 source 并记 accept{by,at,reason,confirm,accepted_digest}。
- 接受后编辑/回退/再次 accept 一律拒（NF-CED-006）；外部改 source → stale NF-CED-004 拒覆盖不自动 merge。
- verify：独立复算 closed schema/id 公式/edit_digest/base 摘要/revisions 链+rollback 目标/working/
  attribution/history 链/accept 人工闸/source 摘要；tamper→invalid 003；--expect-digest 不符→stale 004。
- 纯 Python；未接 Rust op / MCP / Studio / TUI。
"""
from __future__ import annotations

import copy
import difflib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator

from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import write_bytes_atomic
from .paths import schema_dir

COLLAB_SCHEMA = "nf-collab-edit/1"
RESULT_SCHEMA = "nf-collab-edit-result/1"
SHOW_SCHEMA = "nf-collab-edit-show/1"
LIST_SCHEMA = "nf-collab-edit-list/1"
VERIFY_SCHEMA = "nf-collab-edit-verify/1"

EDITS_DIR = "collab-edits"
ZERO = "0" * 64
CREATE_REASON = "初始 AI 候选载入工作副本"
COLLAB_ID_RE = re.compile(r"^ced_[0-9a-f]{16}$")
REV_ID_RE = re.compile(r"^rev_[0-9a-f]{16}$")
PARA_RE = re.compile(r"^p[1-9][0-9]*$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
REL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}(/[A-Za-z0-9][A-Za-z0-9._-]{0,62}){0,5}$")
AGENT_RE = re.compile(r"^agent:[a-z0-9][a-z0-9._-]{0,63}$")
MACHINE_RE = re.compile(
    r"(^|[^a-z0-9])(ai|ai\.|a\.i\.|bot|model|gpt|llm|agent|machine|auto|system|robot|assistant|claude|deepseek)([^a-z0-9]|$)"
)
MACHINE_PREFIX_RE = re.compile(r"^(ai|bot|model|gpt|llm|agent|machine|auto|system|robot|assistant|claude|deepseek)[:.\-_]", re.I)

MAX_PARAGRAPHS = 200
MAX_TEXT = 20000
MAX_REASON = 1000
MAX_BY = 120
MAX_REVISIONS = 10000
MAX_HISTORY = 10002

SCHEMA_FILES = {
    "collab": "nf-collab-edit.schema.json",
    "result": "nf-collab-edit-result.schema.json",
    "show": "nf-collab-edit-show.schema.json",
    "list": "nf-collab-edit-list.schema.json",
    "verify": "nf-collab-edit-verify.schema.json",
}

_FIX = {
    "NF-CED-001": "按 nf collab-edit --help 与 app/schema/collab_edit/ closed schema 修正输入：create 需 --source/--candidate 安全 root 相对路径 + --task/--slot 非空 + --agent agent:<id>；--text <=20000 且不含 CR/NUL/连续空行；--paragraph 形如 p1/p2；--reason 非空<=1000；--at 为 UTC YYYY-MM-DDTHH:MM:SSZ；--expect-digest 为 64 位小写 hex；rollback --to base|revision:<seq>；所有写操作失败零写",
    "NF-CED-002": "核对 --root 与路径：collab-edits/<ced_id>.json、source 文档（--source 相对 root）与 candidate 文档必须存在、是普通文件、可读且为严格 JSON（禁 BOM/重复键/浮点）；缺失/坏文件不创建不编造；写入失败零写",
    "NF-CED-003": "不要手改 collab-edits/*.json 或真源文件；用 nf collab-edit verify [COLLAB] 看 issues[].code/path 定位：schema/id 公式/edit_digest/base_digest/revisions before-after 链/rollback 目标/working/attribution/history 链/accept 人工闸/真实 source 摘要任一被改都会检出；本工具不自动修复不重建",
    "NF-CED-004": "stale：--expect-digest 与当前 edit_digest 不一致，或真源 source 在 accept 前被外部修改（source_changed/source_missing）；所有写操作零写，拒绝覆盖，不自动 merge；重新 show/verify 取最新摘要；外部改动请人工核对后重新 create",
    "NF-CED-005": "人工闸/身份拒绝（零写）：edit/rollback 的 --by 必须是具名人类（拒机器/模型/自动样身份与 agent:*/ai:*/bot:*/system:* 等）；ai-edit 的 --agent 必须是 agent:<id>，不能使用 human 身份；accept 必须显式 --confirm + 具名人类 --by + 非空 --reason；AI 不能自批",
    "NF-CED-006": "状态/冲突拒绝（零写）：仅 editing 可 edit/ai-edit/rollback/accept；已 accepted 后再编辑/回退/重复 accept 一律拒；同一 collab id 已存在但内容不同不覆盖不合并；revisions/history 达上限",
    "NF-CED-007": "引用不存在（零写）：--paragraph 必须是该记录 base 中存在的段落 p1..pN；rollback --to revision:<seq> 必须是已存在的 revision 序号且属于该段落；先 nf collab-edit show COLLAB 查看段落与 revisions",
}


def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=_FIX.get(code, "按 nf collab-edit --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _at(raw: Any, what: str = "--at") -> str:
    if raw is None:
        return now_iso()
    if not isinstance(raw, str) or not AT_RE.fullmatch(raw.strip()):
        _err("NF-CED-001", "%s 必须为 UTC ISO YYYY-MM-DDTHH:MM:SSZ（实际 %r）" % (what, raw), path="$.at")
    return raw.strip()


def _expect_arg(raw: Any) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not HEX_RE.fullmatch(raw.strip()):
        _err("NF-CED-001", "--expect-digest 必须是 64 位小写十六进制 sha256", path="$.expect_digest")
    return raw.strip()


def _collab_id_arg(raw: Any) -> str:
    if not isinstance(raw, str) or not COLLAB_ID_RE.fullmatch(raw.strip()):
        _err("NF-CED-001", "collab id 必须形如 ced_<16hex>（实际 %r）" % (raw,), path="$.collab")
    return raw.strip()


def _label(raw: Any, what: str) -> str:
    if not isinstance(raw, str) or not raw.strip() or len(raw.strip()) > MAX_BY or any(ord(c) < 32 for c in raw.strip()):
        _err("NF-CED-001", "%s 必须是非空字符串（<=%d，无控制字符）" % (what, MAX_BY), path="$." + what)
    return raw.strip()


def _human_principal(raw: Any, what: str = "--by") -> dict:
    if not isinstance(raw, str):
        _err("NF-CED-005", "%s 缺失或类型非法：必须是具名人类标识（human:<name> 或 <name>）" % what, path="$.by")
    text = raw.strip()
    if not text or len(text) > MAX_BY:
        _err("NF-CED-005", "%s 必须是非空具名人类标识（<=%d）；机器/模型身份无效" % (what, MAX_BY), path="$.by")
    low = text.lower()
    if MACHINE_RE.search(low) or MACHINE_PREFIX_RE.match(low):
        _err("NF-CED-005", "%s=%r 看起来是机器/模型/自动身份；只接受具名人类 principal" % (what, text), path="$.by")
    suffix = text[6:].strip() if low.startswith("human:") else text
    if not suffix or len(suffix) > MAX_BY or ":" in suffix or any(ord(c) < 32 for c in suffix):
        _err("NF-CED-005", "%s 必须形如 human:<具名> 或 <具名>（不允许空名/冒号/控制字符）" % what, path="$.by")
    if MACHINE_RE.search(suffix.lower()):
        _err("NF-CED-005", "%s 名称含机器/模型/自动样身份特征；只接受具名人类 principal" % what, path="$.by")
    return {"kind": "human", "id": "human:" + suffix, "name": suffix}


def _human_edit_actor(raw: Any, what: str = "--by") -> dict:
    p = _human_principal(raw, what)
    return {"kind": "human", "id": p["id"]}


def _agent_actor(raw: Any, missing_code: str = "NF-CED-001") -> dict:
    if not isinstance(raw, str) or not raw.strip():
        _err(missing_code, "--agent 缺失：AI 编辑/起草必须声明 agent:<id>", path="$.agent")
    text = raw.strip()
    low = text.lower()
    if len(text) > MAX_BY:
        _err("NF-CED-001", "--agent 最长 %d" % MAX_BY, path="$.agent")
    if low.startswith("human") or "human:" in low or low.startswith("human@"):
        _err("NF-CED-005", "agent=%r 试图使用人类身份；AI 不能冒充 human" % text, path="$.agent")
    if not AGENT_RE.fullmatch(text):
        _err("NF-CED-001", "agent 必须形如 agent:<小写字母数字._->（实际 %r）" % text, path="$.agent")
    return {"kind": "ai", "id": text}


def _reason_arg(raw: Any, code: str = "NF-CED-001") -> str:
    if not isinstance(raw, str) or not raw.strip() or len(raw.strip()) > MAX_REASON:
        _err(code, "--reason 必须是非空原因（<=%d）" % MAX_REASON, path="$.reason")
    return raw.strip()


def _text_arg(raw: Any) -> str:
    if not isinstance(raw, str):
        _err("NF-CED-001", "--text 缺失或类型非法（空字符串是允许的显式清空段落）", path="$.text")
    if len(raw) > MAX_TEXT:
        _err("NF-CED-001", "--text 超过上限 %d" % MAX_TEXT, path="$.text")
    if "\r" in raw or "\x00" in raw or "\n\n" in raw:
        _err("NF-CED-001", "--text 不能含 CR/NUL/连续空行（段落用单个换行分行；空字符串允许）", path="$.text")
    return raw


def _text_digest(text: str) -> str:
    return sha256_hex(text.encode("utf-8"))


def _render(texts: list[str]) -> bytes:
    return "\n\n".join(texts).encode("utf-8")


def _paragraphs(texts: list[str]) -> list[dict]:
    return [{"paragraph_id": "p%d" % (i + 1), "text": t} for i, t in enumerate(texts)]


def _safe_rel(root: Path, raw: Any, what: str) -> tuple[str, Path]:
    if not isinstance(raw, str):
        _err("NF-CED-001", "%s 必须是 string 类型的安全 root 相对路径" % what, path="$." + what)
    rel = raw.strip()
    if not rel or len(rel) > 256 or not REL_RE.fullmatch(rel):
        _err("NF-CED-001", "%s 必须是安全 root 相对路径（字母数字 . _ -，/ 分段，禁绝对路径/../空段；实际 %r）" % (what, raw), path="$." + what)
    parts = rel.split("/")
    if ".." in parts or parts[0] == EDITS_DIR:
        _err("NF-CED-001", "%s 不能指向 %s 或越界（实际 %r）" % (what, EDITS_DIR, raw), path="$." + what)
    rootr = Path(root).resolve()
    target = (rootr / rel).resolve()
    try:
        target.relative_to(rootr)
    except ValueError:
        _err("NF-CED-001", "%s 解析后越出 --root：%r" % (what, raw), path="$." + what)
    return rel, target


def _read_bytes(path: Path, what: str, code: str = "NF-CED-002") -> bytes:
    p = Path(path)
    if not p.exists():
        _err(code, "%s 不存在: %s" % (what, p), path=str(p))
    if not p.is_file():
        _err(code, "%s 不是普通文件: %s" % (what, p), path=str(p))
    try:
        return p.read_bytes()
    except OSError as exc:
        _err(code, "%s 不可读: %s" % (what, exc), path=str(p))
    return b""  # pragma: no cover


def _parse_document(raw: bytes, what: str) -> list[str]:
    if raw.startswith(b"\xef\xbb\xbf"):
        _err("NF-CED-001", "%s 禁止 UTF-8 BOM" % what)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        _err("NF-CED-001", "%s 必须是 UTF-8: %s" % (what, exc))
    if "\r" in text or "\x00" in text:
        _err("NF-CED-001", "%s 禁止 CR/NUL（必须 LF）" % what)
    if not text:
        _err("NF-CED-001", "%s 为空文档，至少 1 段" % what)
    parts = text.split("\n\n")
    if len(parts) > MAX_PARAGRAPHS:
        _err("NF-CED-001", "%s 段落数 %d 超过上限 %d" % (what, len(parts), MAX_PARAGRAPHS))
    for i, t in enumerate(parts):
        if t == "" or t.strip() == "" or t.startswith("\n") or t.endswith("\n"):
            _err("NF-CED-001", "%s 段落 p%d 为空或含首尾空行（不允许首尾空行/连续空行/纯空白段）" % (what, i + 1))
        if len(t) > MAX_TEXT:
            _err("NF-CED-001", "%s 段落 p%d 超过 %d 字符" % (what, i + 1, MAX_TEXT))
    return parts


def _record_path(root: Path, cid: str) -> Path:
    return Path(root) / EDITS_DIR / (cid + ".json")


def _read_record(root: Path, cid: str) -> dict:
    p = _record_path(root, cid)
    raw = _read_bytes(p, "collab 记录")
    try:
        rec = loads_strict(raw)
    except JsonParseError as exc:
        _err("NF-CED-002", "collab 记录坏 JSON: %s" % exc, path=str(p))
    if not isinstance(rec, dict):
        _err("NF-CED-002", "collab 记录不是 JSON 对象", path=str(p))
    return rec


def _write_record(root: Path, rec: dict) -> None:
    p = _record_path(root, rec["id"])
    try:
        write_bytes_atomic(p, canonical_bytes(rec))
    except AppError as exc:
        _err("NF-CED-002", "写入 collab 记录失败: %s" % exc.message, path=str(p))


# --------------------------------------------------------------------------- schema validation

_VALIDATORS: dict[str, Draft202012Validator] = {}


def _validator(key: str) -> Draft202012Validator:
    v = _VALIDATORS.get(key)
    if v is None:
        path = schema_dir() / "collab_edit" / SCHEMA_FILES[key]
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
        _err("NF-CED-001", "%s 不符合 closed schema：%s %s" % (what, f["path"], f["reason"]), path=f["path"])


# --------------------------------------------------------------------------- digests / attribution

def _collab_id_formula(task_id: str, slot_id: str, source_path: str, base_digest: str, candidate_digest: str, initial_actor: dict, created_at: str) -> str:
    return "ced_" + digest({
        "schema": "nf-collab-edit-id/1",
        "task_id": task_id, "slot_id": slot_id, "source_path": source_path,
        "base_digest": base_digest, "candidate_digest": candidate_digest,
        "initial_actor": initial_actor, "created_at": created_at,
    })[:16]


def _rev_id_formula(cid: str, seq: int, para_id: str, actor: dict, at: str, reason: str, op: str, before_digest: str, after_digest: str) -> str:
    return "rev_" + digest({
        "schema": "nf-collab-edit-revision-id/1",
        "collab_id": cid, "seq": seq, "paragraph_id": para_id, "actor": actor,
        "at": at, "reason": reason, "op": op,
        "before_digest": before_digest, "after_digest": after_digest,
    })[:16]


def _seal(rec: dict) -> dict:
    rec["edit_digest"] = digest({k: v for k, v in rec.items() if k != "edit_digest"})
    return rec


def _build_attribution(base: list[dict], working: list[dict], initial_actor: dict, revisions: list[dict]) -> dict:
    base_by = {p["paragraph_id"]: p["text"] for p in base}
    work_by = {p["paragraph_id"]: p["text"] for p in working}
    out: dict = {}
    for p in base:
        pid = p["paragraph_id"]
        first = {"kind": initial_actor["kind"], "id": initial_actor["id"]}
        contributors = [first]
        last_actor = first
        last_seq = 0
        last_op = "draft"
        human_edited = False
        ai_edited = False
        for rev in revisions:
            if rev.get("paragraph_id") != pid:
                continue
            a = {"kind": rev["actor"]["kind"], "id": rev["actor"]["id"]}
            if a not in contributors:
                contributors.append(a)
            last_actor = a
            last_seq = rev["seq"]
            last_op = rev["op"]
            if a["kind"] == "human":
                human_edited = True
            else:
                ai_edited = True
        cur = work_by.get(pid, "")
        out[pid] = {
            "paragraph_id": pid,
            "last_actor": dict(last_actor),
            "last_seq": last_seq,
            "last_op": last_op,
            "contributors": [dict(c) for c in contributors],
            "human_edited": human_edited,
            "ai_edited": ai_edited,
            "changed_from_base": cur != base_by[pid],
            "base_digest": _text_digest(base_by[pid]),
            "current_digest": _text_digest(cur),
        }
    return out


def _history_entry(rec: dict, action: str, at: str, actor: dict, reason: str, paragraph_id: str | None, revision_id: str | None, detail: str | None) -> dict:
    hist = rec["history"]
    prev = hist[-1]["entry_digest"] if hist else ZERO
    entry = {
        "seq": len(hist) + 1, "action": action, "at": at,
        "actor": {"kind": actor["kind"], "id": actor["id"]},
        "reason": reason, "paragraph_id": paragraph_id, "revision_id": revision_id,
        "detail": detail, "prev_digest": prev,
    }
    entry["entry_digest"] = digest(entry)
    return entry


def _append_revision(rec: dict, para_id: str, actor: dict, at: str, reason: str, op: str, after: str, rollback_to: Any) -> dict:
    revs = rec["revisions"]
    if len(revs) >= MAX_REVISIONS or len(rec["history"]) >= MAX_HISTORY:
        _err("NF-CED-006", "revisions/history 已达上限，拒绝追加")
    idx = _para_index(rec, para_id)
    before = rec["working"][idx]["text"]
    bd = _text_digest(before)
    ad = _text_digest(after)
    seq = len(revs) + 1
    rid = _rev_id_formula(rec["id"], seq, para_id, actor, at, reason, op, bd, ad)
    rev = {
        "seq": seq, "id": rid, "paragraph_id": para_id, "actor": actor, "at": at,
        "reason": reason, "op": op, "before": before, "after": after,
        "before_digest": bd, "after_digest": ad, "rollback_to": copy.deepcopy(rollback_to),
    }
    revs.append(rev)
    rec["working"][idx]["text"] = after
    rec["history"].append(_history_entry(rec, op, at, actor, reason, para_id, rid, None))
    rec["attribution"] = _build_attribution(rec["base"], rec["working"], rec["initial_actor"], revs)
    return rev


def _para_index(rec: dict, para_id: str) -> int:
    for i, p in enumerate(rec.get("base") or []):
        if isinstance(p, dict) and p.get("paragraph_id") == para_id:
            return i
    _err("NF-CED-007", "未知段落 %r：该记录只含 %s" % (para_id, ",".join(str(p.get("paragraph_id")) for p in rec.get("base") or [] if isinstance(p, dict))), path="$.paragraph")
    return -1  # pragma: no cover


def _paragraph_arg(raw: Any, rec: dict) -> str:
    if not isinstance(raw, str) or not PARA_RE.fullmatch(raw.strip()):
        _err("NF-CED-001", "--paragraph 必须形如 p1/p2/...（实际 %r）" % (raw,), path="$.paragraph")
    pid = raw.strip()
    _para_index(rec, pid)
    return pid


# --------------------------------------------------------------------------- verification

def _actor_problem(actor: Any, expect_kind: str | None = None) -> str | None:
    if not isinstance(actor, dict):
        return "actor is not an object"
    kind = actor.get("kind")
    ident = actor.get("id")
    if expect_kind is not None and kind != expect_kind:
        return "actor.kind must be %s" % expect_kind
    if kind == "human":
        try:
            p = _human_principal(ident)
        except AppError as exc:
            return exc.message
        if p["id"] != ident:
            return "human actor id must be canonical human:<name>"
        return None
    if kind == "ai":
        if not isinstance(ident, str) or not AGENT_RE.fullmatch(ident):
            return "ai actor id must match agent:<id>"
        return None
    return "actor.kind must be ai|human"


def _record_issues(root: Path, cid: str, rec: Any) -> list[tuple]:
    out: list[tuple] = []

    def add(kind: str, code: str, path: str, reason: Any) -> None:
        out.append((kind, code, path, str(reason)[:300]))

    if not isinstance(rec, dict):
        add("invalid", "schema_invalid", "$", "record is not an object")
        return out
    for it in _schema_issues("collab", rec):
        add("invalid", "schema_invalid", it["path"], it["reason"])
    if any(k == "invalid" for k, _, _, _ in out):
        return out
    try:
        base = rec["base"]
        draft = rec["draft"]
        working = rec["working"]
        revs = rec["revisions"]
        hist = rec["history"]
        acc = rec["accept"]
        initial = rec["initial_actor"]
        status = rec["status"]
        if rec["id"] != cid:
            add("invalid", "id_mismatch", "$.id", "record id %r does not match file name %r" % (rec["id"], cid))
        want_id = _collab_id_formula(rec["task_id"], rec["slot_id"], rec["source_path"], rec["base_digest"], rec["candidate_digest"], initial, rec["created_at"])
        if rec["id"] != want_id:
            add("invalid", "id_mismatch", "$.id", "collab id formula mismatch")
        if rec["edit_digest"] != digest({k: v for k, v in rec.items() if k != "edit_digest"}):
            add("invalid", "edit_digest_mismatch", "$.edit_digest", "edit_digest does not match record contents")
        prob = _actor_problem(initial, "ai")
        if prob:
            add("invalid", "actor_invalid", "$.initial_actor", prob)
        base_texts = [p["text"] for p in base]
        draft_texts = [p["text"] for p in draft]
        work_texts = [p["text"] for p in working]
        if len(working) != len(base) or len(draft) != len(base):
            add("invalid", "paragraph_shape_invalid", "$.working", "working/draft/base paragraph counts differ")
        for i, p in enumerate(base):
            if p["paragraph_id"] != "p%d" % (i + 1):
                add("invalid", "paragraph_shape_invalid", "$.base[%d].paragraph_id" % i, "paragraph ids must be p1..pN in order")
        for i, p in enumerate(draft):
            if p["paragraph_id"] != "p%d" % (i + 1):
                add("invalid", "paragraph_shape_invalid", "$.draft[%d].paragraph_id" % i, "paragraph ids must be p1..pN in order")
        for i, p in enumerate(working):
            if p["paragraph_id"] != "p%d" % (i + 1):
                add("invalid", "paragraph_shape_invalid", "$.working[%d].paragraph_id" % i, "paragraph ids must be p1..pN in order")
        if sha256_hex(_render(base_texts)) != rec["base_digest"]:
            add("invalid", "base_digest_mismatch", "$.base_digest", "base_digest does not match base paragraphs (or source digest)")
        if sha256_hex(_render(draft_texts)) != rec["candidate_digest"]:
            add("invalid", "draft_digest_mismatch", "$.draft", "candidate_digest does not match initial AI draft paragraphs")
        base_by = {p["paragraph_id"]: p["text"] for p in base}
        state = {p["paragraph_id"]: p["text"] for p in draft}
        seen_ids: set = set()
        for i, r in enumerate(revs):
            pth = "$.revisions[%d]" % i
            if r.get("seq") != i + 1:
                add("invalid", "revision_seq_mismatch", pth + ".seq", "revision seq must be %d" % (i + 1))
            pid = r.get("paragraph_id")
            if pid not in state:
                add("invalid", "revision_unknown_paragraph", pth + ".paragraph_id", "revision paragraph %r is not a paragraph of this record" % (pid,))
                continue
            rp = _actor_problem(r.get("actor"))
            if rp:
                add("invalid", "actor_invalid", pth + ".actor", rp)
            if r.get("before") != state[pid]:
                add("invalid", "revision_before_mismatch", pth + ".before", "revision before text does not chain to previous paragraph state")
            if r.get("before_digest") != _text_digest(r.get("before", "")):
                add("invalid", "revision_digest_mismatch", pth + ".before_digest", "before_digest does not match before text")
            if r.get("after_digest") != _text_digest(r.get("after", "")):
                add("invalid", "revision_digest_mismatch", pth + ".after_digest", "after_digest does not match after text")
            try:
                want_rid = _rev_id_formula(cid, r.get("seq", 0), pid, r.get("actor", {}), r.get("at", ""), r.get("reason", ""), r.get("op", ""), r.get("before_digest", ""), r.get("after_digest", ""))
            except (TypeError, KeyError, CanonicalError):
                want_rid = None
            if want_rid is not None and r.get("id") != want_rid:
                add("invalid", "revision_id_mismatch", pth + ".id", "revision id formula mismatch")
            if r.get("id") in seen_ids:
                add("invalid", "revision_id_mismatch", pth + ".id", "duplicate revision id")
            seen_ids.add(r.get("id"))
            rt = r.get("rollback_to")
            if r.get("op") == "edit":
                if rt is not None:
                    add("invalid", "revision_rollback_invalid", pth + ".rollback_to", "edit revision must have rollback_to=null")
            else:
                if not isinstance(rt, dict):
                    add("invalid", "revision_rollback_invalid", pth + ".rollback_to", "rollback revision requires rollback_to")
                elif rt.get("kind") == "base":
                    if r.get("after") != base_by[pid] or r.get("after_digest") != _text_digest(base_by[pid]):
                        add("invalid", "rollback_target_mismatch", pth + ".after", "rollback to base must restore the exact base paragraph text/digest")
                elif rt.get("kind") == "revision":
                    tseq = rt.get("seq")
                    ref = None
                    if isinstance(tseq, int) and 1 <= tseq < r.get("seq", 0):
                        ref = revs[tseq - 1]
                    if ref is None or ref.get("paragraph_id") != pid:
                        add("invalid", "rollback_target_mismatch", pth + ".rollback_to", "rollback target revision must be a prior revision of the same paragraph")
                    elif r.get("after") != ref.get("after") or r.get("after_digest") != ref.get("after_digest"):
                        add("invalid", "rollback_target_mismatch", pth + ".after", "rollback to revision must restore that revision after text/digest exactly")
            state[pid] = r.get("after", state[pid])
        for i, w in enumerate(working):
            pid = w["paragraph_id"]
            if state.get(pid) != w["text"]:
                add("invalid", "working_chain_mismatch", "$.working[%d].text" % i, "working paragraph does not equal AI draft + revisions final state")
        try:
            want_attr = _build_attribution(base, working, initial, revs)
        except (KeyError, TypeError, CanonicalError) as exc:
            add("invalid", "attribution_mismatch", "$.attribution", "cannot recompute attribution: %s" % exc)
        else:
            if rec["attribution"] != want_attr:
                add("invalid", "attribution_mismatch", "$.attribution", "attribution does not equal base + revisions derived attribution")
        expected: list[dict] = [{
            "action": "create", "at": rec["created_at"],
            "actor": {"kind": initial["kind"], "id": initial["id"]},
            "reason": CREATE_REASON, "paragraph_id": None, "revision_id": None,
            "detail": rec["candidate_path"],
        }]
        for r in revs:
            expected.append({
                "action": r["op"], "at": r["at"],
                "actor": {"kind": r["actor"]["kind"], "id": r["actor"]["id"]},
                "reason": r["reason"], "paragraph_id": r["paragraph_id"],
                "revision_id": r["id"], "detail": None,
            })
        accepted = status == "accepted"
        if accepted and isinstance(acc, dict):
            by = acc.get("by") or {}
            expected.append({
                "action": "accept", "at": acc.get("at"),
                "actor": {"kind": by.get("kind"), "id": by.get("id")},
                "reason": acc.get("reason"), "paragraph_id": None, "revision_id": None,
                "detail": acc.get("accepted_digest"),
            })
        if len(hist) != len(expected):
            add("invalid", "history_mismatch", "$.history", "history length %d != expected %d (create + revisions + accept)" % (len(hist), len(expected)))
        prev = ZERO
        for i, h in enumerate(hist):
            pth = "$.history[%d]" % i
            if h.get("seq") != i + 1:
                add("invalid", "history_seq_mismatch", pth + ".seq", "history seq must be %d" % (i + 1))
            if h.get("prev_digest") != prev:
                add("invalid", "history_prev_mismatch", pth + ".prev_digest", "history prev_digest does not chain")
            if h.get("entry_digest") != digest({k: v for k, v in h.items() if k != "entry_digest"}):
                add("invalid", "history_entry_digest_mismatch", pth + ".entry_digest", "history entry digest mismatch")
            prev = h.get("entry_digest") if isinstance(h.get("entry_digest"), str) else prev
            if i < len(expected):
                exp = expected[i]
                for key in ("action", "actor", "at", "reason", "paragraph_id", "revision_id", "detail"):
                    if h.get(key) != exp[key]:
                        add("invalid", "history_mismatch", pth + "." + key, "history entry %s does not match derived state" % key)
        if status == "editing":
            if acc is not None:
                add("invalid", "accept_unexpected", "$.accept", "editing record must have accept=null")
        else:
            if not isinstance(acc, dict):
                add("invalid", "accept_missing", "$.accept", "accepted record requires accept object")
            else:
                by = acc.get("by")
                if not isinstance(by, dict) or by.get("kind") != "human":
                    add("invalid", "accept_identity_invalid", "$.accept.by", "accept.by must be a named human principal")
                else:
                    try:
                        hp = _human_principal(by.get("id"))
                    except AppError as exc:
                        add("invalid", "accept_identity_invalid", "$.accept.by", exc.message)
                    else:
                        if hp["id"] != by.get("id") or hp["name"] != by.get("name"):
                            add("invalid", "accept_identity_invalid", "$.accept.by", "accept.by must be canonical named human {kind:human,id:human:<name>,name:<name>}")
                if acc.get("confirm") is not True:
                    add("invalid", "accept_confirm_invalid", "$.accept.confirm", "accept.confirm must be true")
                if not isinstance(acc.get("reason"), str) or not acc["reason"].strip():
                    add("invalid", "accept_reason_invalid", "$.accept.reason", "accept reason must be non-empty")
                if isinstance(acc.get("at"), str) and acc["at"] < rec["created_at"]:
                    add("invalid", "accept_at_invalid", "$.accept.at", "accept.at precedes created_at")
                want_acc = sha256_hex(_render(work_texts))
                if acc.get("accepted_digest") != want_acc:
                    add("invalid", "accept_digest_mismatch", "$.accept.accepted_digest", "accepted_digest does not match working document bytes")
    except (KeyError, TypeError, CanonicalError) as exc:
        add("invalid", "semantics_invalid", "$", "semantic check failed: %s" % exc)
    # ---- real source checks (disk)
    try:
        sp = rec.get("source_path")
        if not isinstance(sp, str) or not REL_RE.fullmatch(sp) or ".." in sp.split("/") or sp.split("/")[0] == EDITS_DIR:
            add("invalid", "source_path_invalid", "$.source_path", "source_path is not a safe root relative path")
        else:
            rootr = Path(root).resolve()
            spath = (rootr / sp).resolve()
            try:
                spath.relative_to(rootr)
            except ValueError:
                add("invalid", "source_path_invalid", "$.source_path", "source_path escapes root")
            else:
                raw = None
                if spath.is_file():
                    try:
                        raw = spath.read_bytes()
                    except OSError:
                        raw = None
                if status == "accepted":
                    want = acc.get("accepted_digest") if isinstance(acc, dict) else None
                    if raw is None:
                        add("invalid", "accepted_source_missing", "$.source_path", "accepted source file missing/unreadable: %s" % sp)
                    elif sha256_hex(raw) != want:
                        add("invalid", "accepted_source_mismatch", "$.source_path", "accepted source bytes do not match accepted_digest")
                else:
                    if raw is None:
                        add("stale", "source_missing", "$.source_path", "source file missing/unreadable before accept: %s" % sp)
                    elif sha256_hex(raw) != rec.get("base_digest"):
                        add("stale", "source_changed", "$.source_path", "source changed externally before accept (base_digest mismatch); refuse overwrite, no auto merge")
    except (KeyError, TypeError, OSError) as exc:
        add("invalid", "semantics_invalid", "$.source_path", "source check failed: %s" % exc)
    return out


def _ipath(target: str | None, cid: str, path: str) -> str:
    return path if target is not None else "%s/%s.json:%s" % (EDITS_DIR, cid, path)


def _verify_internal(root: Path, target: str | None = None, expect_digest: str | None = None) -> dict:
    root = Path(root)
    raw_issues: list[tuple] = []
    files: dict[str, Path] = {}
    records: dict[str, Any] = {}
    if target is not None:
        p = _record_path(root, target)
        if not p.exists():
            _err("NF-CED-002", "collab 记录不存在：%s" % target, path=str(p))
        files[target] = p
    else:
        d = root / EDITS_DIR
        if d.is_dir():
            for p in sorted(d.glob("*.json")):
                cid = p.stem
                if not COLLAB_ID_RE.fullmatch(cid):
                    raw_issues.append(("invalid", "bad_filename", EDITS_DIR + "/" + p.name, "filename must be ced_<16hex>.json"))
                    continue
                files[cid] = p
        elif d.exists():
            raw_issues.append(("invalid", "edits_dir_invalid", EDITS_DIR, "collab-edits is not a directory"))
    for cid, p in files.items():
        try:
            rec = loads_strict(p.read_bytes())
        except (OSError, JsonParseError) as exc:
            raw_issues.append(("invalid", "bad_json", _ipath(target, cid, "$"), "unreadable/bad JSON: %s" % exc))
            continue
        records[cid] = rec
        for kind, code, path, reason in _record_issues(root, cid, rec):
            raw_issues.append((kind, code, _ipath(target, cid, path), reason))
    if target is not None and isinstance(records.get(target), dict):
        rec = records[target]
        if not any(k == "invalid" for k, _, _, _ in raw_issues) and expect_digest is not None and rec.get("edit_digest") != expect_digest:
            raw_issues.append(("stale", "expected_digest_mismatch", "$.edit_digest", "expected_digest %s != current edit_digest %s" % (expect_digest, rec.get("edit_digest"))))
    invalid = [x for x in raw_issues if x[0] == "invalid"]
    stale = [x for x in raw_issues if x[0] == "stale"]
    state = "invalid" if invalid else ("stale" if stale else "valid")
    issues = [{"code": code, "path": path, "reason": reason} for _, code, path, reason in raw_issues]
    checks = {"collabs": len(files), "paragraphs": 0, "revisions": 0, "history": 0}
    for rec in records.values():
        if isinstance(rec, dict):
            if isinstance(rec.get("base"), list):
                checks["paragraphs"] += len(rec["base"])
            if isinstance(rec.get("revisions"), list):
                checks["revisions"] += len(rec["revisions"])
            if isinstance(rec.get("history"), list):
                checks["history"] += len(rec["history"])
    edit_digest = base_digest = accepted_digest = source_digest = None
    if target is not None and isinstance(records.get(target), dict):
        rec = records[target]
        if isinstance(rec.get("edit_digest"), str):
            edit_digest = rec["edit_digest"]
        if isinstance(rec.get("base_digest"), str):
            base_digest = rec["base_digest"]
        acc = rec.get("accept")
        if isinstance(acc, dict) and isinstance(acc.get("accepted_digest"), str):
            accepted_digest = acc["accepted_digest"]
        sp = rec.get("source_path")
        if isinstance(sp, str) and REL_RE.fullmatch(sp):
            try:
                spath = (root.resolve() / sp).resolve()
                if spath.is_file():
                    source_digest = sha256_hex(spath.read_bytes())
            except OSError:
                source_digest = None
    report: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "target": target, "state": state,
        "valid": state == "valid", "stale": state == "stale",
        "issues": issues, "checks": checks,
        "edit_digest": edit_digest, "base_digest": base_digest,
        "accepted_digest": accepted_digest, "source_digest": source_digest,
    }
    report["verify_digest"] = digest(report)
    return report


def _verify_or_raise(root: Path, cid: str, expect_digest: str | None) -> dict:
    rep = _verify_internal(root, target=cid, expect_digest=expect_digest)
    if rep["state"] == "invalid":
        f = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "invalid"}
        _err("NF-CED-003", "collab 记录完整性校验失败（invalid），拒绝且零写：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    if rep["state"] == "stale":
        f = rep["issues"][0] if rep["issues"] else {"code": "stale", "path": "$", "reason": "stale"}
        _err("NF-CED-004", "collab 状态 stale（旧 --expect-digest 或真源被外部修改），拒绝且不覆盖、不自动 merge：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    return rep


def verify(root: Any, target: Any = None, *, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    exp = _expect_arg(expect_digest)
    tgt = _collab_id_arg(target) if target is not None else None
    if tgt is None and exp is not None:
        _err("NF-CED-001", "--expect-digest 需同时给出 COLLAB（ced_ id）", path="$.expect_digest")
    if tgt is not None and not _record_path(root, tgt).exists():
        _err("NF-CED-002", "collab 记录不存在：%s" % tgt, path=str(_record_path(root, tgt)))
    rep = _verify_internal(root, target=tgt, expect_digest=exp)
    _schema_check("verify", rep, "collab-edit verify report")
    return rep


# --------------------------------------------------------------------------- result builders

def _current_source_digest(root: Path, rec: dict) -> str | None:
    try:
        sp = rec.get("source_path")
        if not isinstance(sp, str):
            return None
        p = (Path(root).resolve() / sp).resolve()
        p.relative_to(Path(root).resolve())
        if not p.is_file():
            return None
        return sha256_hex(p.read_bytes())
    except (OSError, ValueError):
        return None


def _result(root: Path, rec: dict, *, action: str, already: bool, revision: dict | None, source_written: bool, human: str) -> dict:
    rec = copy.deepcopy(rec)
    acc = rec.get("accept")
    res: dict[str, Any] = {
        "schema": RESULT_SCHEMA, "action": action, "already": bool(already),
        "collab": rec, "revision": copy.deepcopy(revision),
        "accepted_digest": acc["accepted_digest"] if isinstance(acc, dict) else None,
        "source_written": bool(source_written),
        "source_digest": _current_source_digest(root, rec),
        "human": human,
    }
    res["result_digest"] = digest(res)
    _schema_check("result", res, "collab-edit result")
    return res


# --------------------------------------------------------------------------- create

def create(root: Any, *, source: Any = None, candidate: Any = None, task_id: Any = None, slot_id: Any = None, agent: Any = None, at: Any = None) -> dict:
    root = Path(root).resolve()
    task = _label(task_id, "task_id")
    slot = _label(slot_id, "slot_id")
    source_rel, source_path = _safe_rel(root, source, "--source")
    cand_rel, cand_path = _safe_rel(root, candidate, "--candidate")
    if source_rel == cand_rel:
        _err("NF-CED-001", "--source 与 --candidate 不能是同一文件", path="$.candidate")
    initial = _agent_actor(agent)
    created_at = _at(at)
    src_bytes = _read_bytes(source_path, "真源 source")
    cand_bytes = _read_bytes(cand_path, "AI 候选 candidate")
    base_texts = _parse_document(src_bytes, "真源 source")
    cand_texts = _parse_document(cand_bytes, "AI 候选 candidate")
    if len(cand_texts) != len(base_texts):
        _err("NF-CED-001", "AI 候选段落数 %d 必须等于真源段落数 %d（按空行分段，段落 id p1..pN 对齐）" % (len(cand_texts), len(base_texts)))
    base_digest = sha256_hex(src_bytes)
    candidate_digest = sha256_hex(cand_bytes)
    cid = _collab_id_formula(task, slot, source_rel, base_digest, candidate_digest, initial, created_at)
    base = _paragraphs(base_texts)
    working = _paragraphs(cand_texts)
    rec: dict[str, Any] = {
        "schema": COLLAB_SCHEMA, "id": cid, "task_id": task, "slot_id": slot,
        "source_path": source_rel, "candidate_path": cand_rel, "candidate_digest": candidate_digest,
        "created_at": created_at, "base_digest": base_digest,
        "draft": _paragraphs(cand_texts), "base": base, "working": working, "initial_actor": initial,
        "status": "editing", "revisions": [],
        "attribution": _build_attribution(base, working, initial, []),
        "history": [], "accept": None,
    }
    rec["history"].append(_history_entry(rec, "create", created_at, initial, CREATE_REASON, None, None, cand_rel))
    _seal(rec)
    p = _record_path(root, cid)
    already = False
    if p.exists():
        try:
            old = loads_strict(p.read_bytes())
        except (OSError, JsonParseError):
            old = None
        if old == rec:
            already = True
        else:
            _err("NF-CED-006", "collab id %s 已存在但内容不同，不覆盖不合并" % cid, path=str(p))
    else:
        _write_record(root, rec)
    _verify_or_raise(root, cid, None)
    human = "collab-edit create id=%s status=editing task=%s slot=%s paragraphs=%d revisions=0 already=%s source_unchanged=true base_digest=%s" % (cid, task, slot, len(base), str(already).lower(), base_digest)
    return _result(root, rec, action="create", already=already, revision=None, source_written=False, human=human)


# --------------------------------------------------------------------------- edit / ai-edit / rollback

def _edit_common(root: Any, cid_raw: Any, *, paragraph: Any, actor: dict, text: Any, reason: Any, at: Any, expect_digest: Any, action: str) -> dict:
    root = Path(root).resolve()
    cid = _collab_id_arg(cid_raw)
    txt = _text_arg(text)
    rsn = _reason_arg(reason, "NF-CED-001")
    atv = _at(at)
    exp = _expect_arg(expect_digest)
    _verify_or_raise(root, cid, exp)
    rec = _read_record(root, cid)
    if rec.get("status") == "accepted":
        _err("NF-CED-006", "collab %s 已 accepted：接受后拒绝编辑（零写）" % cid, path="$.status")
    pid = _paragraph_arg(paragraph, rec)
    rev = _append_revision(rec, pid, actor, atv, rsn, "edit", txt, None)
    _seal(rec)
    _write_record(root, rec)
    _verify_or_raise(root, cid, None)
    human = "collab-edit %s id=%s rev=%d paragraph=%s actor=%s op=edit before_digest=%s after_digest=%s source_written=false" % (action, cid, rev["seq"], pid, actor["id"], rev["before_digest"], rev["after_digest"])
    return _result(root, rec, action=action, already=False, revision=rev, source_written=False, human=human)


def edit(root: Any, cid: Any, *, paragraph: Any = None, by: Any = None, text: Any = None, reason: Any = None, at: Any = None, expect_digest: Any = None) -> dict:
    actor = _human_edit_actor(by, "--by")
    return _edit_common(root, cid, paragraph=paragraph, actor=actor, text=text, reason=reason, at=at, expect_digest=expect_digest, action="edit")


def ai_edit(root: Any, cid: Any, *, paragraph: Any = None, agent: Any = None, text: Any = None, reason: Any = None, at: Any = None, expect_digest: Any = None) -> dict:
    actor = _agent_actor(agent, "NF-CED-005")
    return _edit_common(root, cid, paragraph=paragraph, actor=actor, text=text, reason=reason, at=at, expect_digest=expect_digest, action="ai-edit")


def _parse_to(raw: Any) -> tuple[dict, int | None, str]:
    if not isinstance(raw, str):
        _err("NF-CED-001", "--to 必须是 base 或 revision:<seq>（实际 %r）" % (raw,), path="$.to")
    text = raw.strip()
    if text == "base":
        return {"kind": "base"}, None, "base"
    m = re.fullmatch(r"revision:([1-9][0-9]*)", text)
    if not m:
        _err("NF-CED-001", "--to 必须是 base 或 revision:<seq>（实际 %r）" % (raw,), path="$.to")
    seq = int(m.group(1))
    return {"kind": "revision", "seq": seq}, seq, "revision:%d" % seq


def rollback(root: Any, cid: Any, *, paragraph: Any = None, to: Any = None, by: Any = None, reason: Any = None, at: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    cid_s = _collab_id_arg(cid)
    actor = _human_edit_actor(by, "--by")
    rsn = _reason_arg(reason, "NF-CED-001")
    atv = _at(at)
    exp = _expect_arg(expect_digest)
    target, target_seq, to_label = _parse_to(to)
    _verify_or_raise(root, cid_s, exp)
    rec = _read_record(root, cid_s)
    if rec.get("status") == "accepted":
        _err("NF-CED-006", "collab %s 已 accepted：接受后拒绝回退（零写）" % cid_s, path="$.status")
    pid = _paragraph_arg(paragraph, rec)
    if target["kind"] == "base":
        idx = _para_index(rec, pid)
        after_text = rec["base"][idx]["text"]
    else:
        seq = int(target_seq or 0)
        revs = rec["revisions"]
        if seq < 1 or seq > len(revs):
            _err("NF-CED-007", "rollback 目标 revision:%d 不存在（当前 revisions=%d）" % (seq, len(revs)), path="$.to")
        ref = revs[seq - 1]
        if ref.get("paragraph_id") != pid:
            _err("NF-CED-007", "rollback 目标 revision:%d 属于段落 %s，不属于 %s" % (seq, ref.get("paragraph_id"), pid), path="$.to")
        after_text = ref["after"]
    rev = _append_revision(rec, pid, actor, atv, rsn, "rollback", after_text, target)
    _seal(rec)
    _write_record(root, rec)
    _verify_or_raise(root, cid_s, None)
    human = "collab-edit rollback id=%s rev=%d paragraph=%s actor=%s to=%s after_digest=%s source_written=false" % (cid_s, rev["seq"], pid, actor["id"], to_label, rev["after_digest"])
    return _result(root, rec, action="rollback", already=False, revision=rev, source_written=False, human=human)


# --------------------------------------------------------------------------- accept

def accept(root: Any, cid: Any, *, confirm: Any = False, by: Any = None, reason: Any = None, at: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    cid_s = _collab_id_arg(cid)
    if confirm is not True:
        _err("NF-CED-005", "accept 必须显式 --confirm（缺 confirm 拒绝且零写）", path="$.confirm")
    principal = _human_principal(by, "--by")
    rsn = _reason_arg(reason, "NF-CED-005")
    atv = _at(at)
    exp = _expect_arg(expect_digest)
    _verify_or_raise(root, cid_s, exp)
    rec = _read_record(root, cid_s)
    if rec.get("status") != "editing":
        _err("NF-CED-006", "collab %s 已 accepted：拒绝重复 accept（零写）" % cid_s, path="$.status")
    work_texts = [p["text"] for p in rec["working"]]
    doc_bytes = _render(work_texts)
    accepted_digest = sha256_hex(doc_bytes)
    src_path = (root / rec["source_path"]).resolve()
    try:
        src_path.relative_to(root)
    except ValueError:
        _err("NF-CED-003", "source_path 越出 root，拒绝写入", path="$.source_path")
    try:
        current = src_path.read_bytes()
    except OSError as exc:
        _err("NF-CED-004", "accept 前真源不可读（stale），拒绝覆盖: %s" % exc, path=str(src_path))
    if sha256_hex(current) != rec["base_digest"]:
        _err("NF-CED-004", "accept 前真源已被外部修改（stale），拒绝覆盖，不自动 merge", path=str(src_path))
    rec["status"] = "accepted"
    rec["accept"] = {"by": principal, "at": atv, "reason": rsn, "confirm": True, "accepted_digest": accepted_digest}
    rec["history"].append(_history_entry(rec, "accept", atv, {"kind": "human", "id": principal["id"]}, rsn, None, None, accepted_digest))
    _seal(rec)
    try:
        write_bytes_atomic(src_path, doc_bytes)
    except AppError as exc:
        _err("NF-CED-002", "写入真源失败: %s" % exc.message, path=str(src_path))
    _write_record(root, rec)
    _verify_or_raise(root, cid_s, None)
    human = "collab-edit accept id=%s status=accepted accepted_digest=%s by=%s source_written=true working_paragraphs=%d revisions=%d" % (cid_s, accepted_digest, principal["id"], len(work_texts), len(rec["revisions"]))
    return _result(root, rec, action="accept", already=False, revision=None, source_written=True, human=human)


# --------------------------------------------------------------------------- show / list

def _unified(a: str, b: str) -> list[str]:
    alines = a.split("\n") if a != "" else []
    blines = b.split("\n") if b != "" else []
    if a == b:
        return [" " + x for x in alines] or [" "]
    sm = difflib.SequenceMatcher(a=alines, b=blines, autojunk=False)
    out: list[str] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            out.extend(" " + x for x in alines[i1:i2])
        elif tag == "delete":
            out.extend("-" + x for x in alines[i1:i2])
        elif tag == "insert":
            out.extend("+" + x for x in blines[j1:j2])
        else:
            out.extend("-" + x for x in alines[i1:i2])
            out.extend("+" + x for x in blines[j1:j2])
    return out or [" "]


def show(root: Any, cid: Any, *, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    cid_s = _collab_id_arg(cid)
    exp = _expect_arg(expect_digest)
    rep = _verify_or_raise(root, cid_s, exp)
    rec = _read_record(root, cid_s)
    base = [{"paragraph_id": p["paragraph_id"], "text": p["text"]} for p in rec["base"]]
    working = [{"paragraph_id": p["paragraph_id"], "text": p["text"]} for p in rec["working"]]
    paragraphs: list[dict] = []
    entries: list[dict] = []
    changed: list[str] = []
    unchanged: list[str] = []
    for b, w in zip(base, working):
        pid = b["paragraph_id"]
        is_changed = b["text"] != w["text"]
        paragraphs.append({
            "paragraph_id": pid, "base": b["text"], "working": w["text"], "changed": is_changed,
            "base_digest": _text_digest(b["text"]), "current_digest": _text_digest(w["text"]),
        })
        (changed if is_changed else unchanged).append(pid)
        entries.append({"paragraph_id": pid, "changed": is_changed, "unified": _unified(b["text"], w["text"])})
    acc = rec["accept"]
    lines = ["collab-edit show id=%s status=%s task=%s slot=%s source=%s" % (rec["id"], rec["status"], rec["task_id"], rec["slot_id"], rec["source_path"])]
    lines.append("  base_digest=%s edit_digest=%s accepted_digest=%s source_digest=%s" % (rec["base_digest"], rec["edit_digest"], acc["accepted_digest"] if isinstance(acc, dict) else "-", rep.get("source_digest") or "-"))
    for p in paragraphs:
        a = rec["attribution"].get(p["paragraph_id"], {})
        la = a.get("last_actor", {})
        contrib = ",".join(c.get("id", "?") for c in a.get("contributors") or [])
        lines.append("  [%s] %s" % (p["paragraph_id"], "CHANGED" if p["changed"] else "unchanged"))
        lines.append("    base    | " + p["base"].replace("\n", "\\n"))
        lines.append("    working | " + p["working"].replace("\n", "\\n"))
        lines.append("    who     | last=%s(%s/%s) contributors=%s human_edited=%s ai_edited=%s" % (la.get("id", "?"), la.get("kind", "?"), a.get("last_op", "?"), contrib, str(a.get("human_edited")).lower(), str(a.get("ai_edited")).lower()))
    lines.append("  diff changed=%s unchanged=%s" % (",".join(changed) or "-", ",".join(unchanged) or "-"))
    for e in entries:
        for dline in e["unified"]:
            lines.append("    %s %s" % (e["paragraph_id"], dline))
    lines.append("  revisions=%d history=%d accept=%s" % (len(rec["revisions"]), len(rec["history"]), json.dumps(acc, ensure_ascii=False, sort_keys=True) if acc is not None else "null"))
    out: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "id": rec["id"], "task_id": rec["task_id"], "slot_id": rec["slot_id"],
        "status": rec["status"], "source_path": rec["source_path"],
        "source_digest": rep.get("source_digest"), "base_digest": rec["base_digest"],
        "accepted_digest": acc["accepted_digest"] if isinstance(acc, dict) else None,
        "edit_digest": rec["edit_digest"],
        "base": base, "working": working, "paragraphs": paragraphs,
        "diff": {"changed": changed, "unchanged": unchanged, "entries": entries},
        "attribution": copy.deepcopy(rec["attribution"]),
        "revisions": copy.deepcopy(rec["revisions"]), "history": copy.deepcopy(rec["history"]),
        "accept": copy.deepcopy(acc),
        "human": "\n".join(lines),
    }
    out["show_digest"] = digest(out)
    _schema_check("show", out, "collab-edit show")
    return out


def list_collabs(root: Any) -> dict:
    root = Path(root).resolve()
    items: list[dict] = []
    invalid: list[dict] = []
    stale: list[dict] = []
    d = root / EDITS_DIR
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            cid = p.stem
            rel = EDITS_DIR + "/" + p.name
            if not COLLAB_ID_RE.fullmatch(cid):
                invalid.append({"id": cid, "path": rel, "reason": "filename must be ced_<16hex>.json"})
                continue
            try:
                rec = loads_strict(p.read_bytes())
            except (OSError, JsonParseError) as exc:
                invalid.append({"id": cid, "path": rel, "reason": "bad JSON: %s" % str(exc)[:160]})
                continue
            iss = _record_issues(root, cid, rec)
            inv = [x for x in iss if x[0] == "invalid"]
            st = [x for x in iss if x[0] == "stale"]
            if inv:
                f = inv[0]
                invalid.append({"id": cid, "path": rel, "reason": "%s @ %s" % (f[1], f[2])})
                continue
            if st:
                f = st[0]
                stale.append({"id": cid, "path": rel, "reason": "%s @ %s" % (f[1], f[2])})
                continue
            if not isinstance(rec, dict):
                continue
            attr = rec.get("attribution") or {}
            items.append({
                "id": rec["id"], "task_id": rec["task_id"], "slot_id": rec["slot_id"], "source_path": rec["source_path"],
                "status": rec["status"], "base_digest": rec["base_digest"], "edit_digest": rec["edit_digest"],
                "paragraphs": len(rec["base"]), "revisions": len(rec["revisions"]),
                "changed_paragraphs": [p["paragraph_id"] for p in rec["working"] if p["text"] != next((b["text"] for b in rec["base"] if b["paragraph_id"] == p["paragraph_id"]), None)],
                "human_edited": sorted(pid for pid, a in attr.items() if a.get("human_edited")),
                "ai_edited": sorted(pid for pid, a in attr.items() if a.get("ai_edited")),
                "acceptance": copy.deepcopy(rec["accept"]),
            })
    elif d.exists():
        invalid.append({"id": "", "path": EDITS_DIR, "reason": "collab-edits is not a directory"})
    human = "collab-edit list collabs=%d invalid=%d stale=%d" % (len(items), len(invalid), len(stale))
    for it in items:
        human += "\n  %s status=%s task=%s slot=%s revisions=%d changed=%s" % (it["id"], it["status"], it["task_id"], it["slot_id"], it["revisions"], ",".join(it["changed_paragraphs"]) or "-")
    out: dict[str, Any] = {
        "schema": LIST_SCHEMA, "collabs": items, "count": len(items),
        "invalid": invalid, "stale": stale, "human": human,
    }
    out["list_digest"] = digest(out)
    _schema_check("list", out, "collab-edit list")
    return out

