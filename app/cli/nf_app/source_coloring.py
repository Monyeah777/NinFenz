"""V7-64 AI 来源着色 · nf-source-coloring/1 纯 Python 引擎。

- create：读 --root 内真实原文 source-coloring-docs/<doc> 与输入 source-coloring-inputs/<plan>.json，
  校验 spans 精确连续覆盖正文、四类 kind 的 actor/来源真实可定位，生成确定性记录
  source-colorings/<scl_id>.json（canonical JSON+LF；同内容幂等，不覆盖异内容）。
- show/view：fail-closed verify；--color on|off / --no-color 控制颜色，文字标签/符号/pattern/
  aria-label 始终保留；color=off 时输出不含颜色值/ANSI/内联 color，只读零写。
- jump：返回 span 的真实来源 path/pointer/quote/digest、actor/accepted_by 与定位到的原文节点/行。
- export --with-provenance（HTML 或 JSON，带可见标签+图例+provenance 元数据）/
  --without-provenance（纯正文，与原文逐字节一致）；两模式 text 相同，无丢字/漏 span。
- verify：独立复算 closed schema/id 公式/coloring_digest/text_digest/文档原文/spans 连续覆盖与逐 span
  切片/四类 legend 区分与可访问属性/actor 身份规则/quote_digest/真实来源 digest+pointer+quote；
  tamper→invalid NF-SCL-003；--expect-digest 不符或真实来源/文档变化→stale NF-SCL-004；不修复不重建。
- list：扫描 source-colorings/*.json，坏/被篡改/来源 stale 进 invalid/stale 不静默跳过。
- 纯 Python；未接 Rust op / capability-registry / MCP / Studio / TUI。
"""
from __future__ import annotations

import html as _html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator

from .canonical import JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import write_bytes_atomic
from .paths import schema_dir

RECORD_SCHEMA = "nf-source-coloring/1"
INPUT_SCHEMA = "nf-source-coloring-input/1"
VIEW_SCHEMA = "nf-source-coloring-view/1"
EXPORT_SCHEMA = "nf-source-coloring-export/1"
VERIFY_SCHEMA = "nf-source-coloring-verify/1"
LIST_SCHEMA = "nf-source-coloring-list/1"
JUMP_SCHEMA = "nf-source-coloring-jump/1"
CREATE_SCHEMA = "nf-source-coloring-create-result/1"

COLORINGS_DIR = "source-colorings"
KINDS = ("human_written", "ai_candidate", "ai_accepted", "source_quote")
PATTERNS = ("solid", "dashed", "dotted", "double")
LEGEND = [
    {"kind": "human_written", "label": "人写", "symbol": "✍", "color": "#2563EB", "pattern": "solid"},
    {"kind": "ai_candidate", "label": "AI 候选", "symbol": "◇", "color": "#B45309", "pattern": "dashed"},
    {"kind": "ai_accepted", "label": "AI 已接受", "symbol": "◆", "color": "#047857", "pattern": "double"},
    {"kind": "source_quote", "label": "源引用", "symbol": "❝", "color": "#7C3AED", "pattern": "dotted"},
]
LEGEND_BY_KIND = {e["kind"]: e for e in LEGEND}

RECORD_ID_RE = re.compile(r"^scl_[0-9a-f]{16}$")
SPAN_ID_RE = re.compile(r"^sp[1-9][0-9]{0,3}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
LINES_POINTER_RE = re.compile(r"^/lines/(0|[1-9][0-9]{0,5})$")
DOC_PATH_RE = re.compile(r"^source-coloring-docs/[A-Za-z0-9][A-Za-z0-9._-]{0,62}(?:/[A-Za-z0-9][A-Za-z0-9._-]{0,62}){0,3}\.(?:md|txt|json)$")
SRC_PATH_RE = re.compile(r"^source-coloring-(?:docs|sources|candidates)/[A-Za-z0-9][A-Za-z0-9._-]{0,62}(?:/[A-Za-z0-9][A-Za-z0-9._-]{0,62}){0,3}\.(?:md|txt|json)$")
INPUT_PATH_RE = re.compile(r"^source-coloring-inputs/[A-Za-z0-9][A-Za-z0-9._-]{0,62}(?:/[A-Za-z0-9][A-Za-z0-9._-]{0,62}){0,3}\.json$")
HUMAN_ID_RE = re.compile(r"^human:[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
AGENT_ID_RE = re.compile(r"^agent:[a-z0-9][a-z0-9._-]{0,63}$")
SOURCE_ID_RE = re.compile(r"^source:[a-z0-9][a-z0-9._-]{0,63}$")

MAX_TEXT = 20000
MAX_SPANS = 200
MAX_TITLE = 200
MAX_QUOTE = 2000
ARIA_TEXT_MAX = 220

SCHEMA_FILES = {
    "record": "nf-source-coloring.schema.json",
    "input": "nf-source-coloring-input.schema.json",
    "view": "nf-source-coloring-view.schema.json",
    "export": "nf-source-coloring-export.schema.json",
    "verify": "nf-source-coloring-verify.schema.json",
    "list": "nf-source-coloring-list.schema.json",
    "jump": "nf-source-coloring-jump.schema.json",
    "create": "nf-source-coloring-create-result.schema.json",
}

_FIX = {
    "NF-SCL-001": "按 nf source-coloring --help 与 app/schema/source_coloring/ closed schema 修正输入：doc_id=[a-z][a-z0-9._-]{0,63}；title 非空<=200；document 位于 source-coloring-docs/；spans 为 sp1..spN 且 start/end 从 0 连续覆盖全文、text 精确切片；kind=human_written|ai_candidate|ai_accepted|source_quote 各自的 actor（human_written→human:<name>；AI 两类→agent:<id>；source_quote→source:<slug>；ai_accepted 另需 accepted_by human:<name>+accepted_at UTC）；source.path 位于 source-coloring-docs|sources|candidates/、pointer=/lines/N 或 JSON Pointer、quote 切自正文并能在来源定位；--color on|off 与 --no-color 不冲突；--format 与模式匹配；--expect-digest 为 64 位小写 hex",
    "NF-SCL-002": "核对 --root 与 --root 相对路径：source-coloring-inputs/<plan>.json、source-colorings/<scl_id>.json、source-coloring-docs/sources/candidates 内文件必须存在、是普通文件且可读；严格 JSON（禁 BOM/重复键/浮点）；缺失/坏文件不创建不编造；读取失败零写",
    "NF-SCL-003": "不要手改 source-colorings/*.json、原文或来源文件；用 nf source-coloring verify [ID] 看 issues[].code/path 定位：schema/id 公式/coloring_digest/text_digest/文档原文摘要/span 连续覆盖与 text 切片/legend 与逐 span label symbol style(aria_label/color/pattern)/counts/actor 身份/quote_digest/来源字段任一被改都会 invalid；本工具不自动修复不重建",
    "NF-SCL-004": "stale：--expect-digest 与当前 coloring_digest 不符，或原文 source-coloring-docs 被外部改动/缺失（document_changed/document_missing），或来源文件被外部改动/缺失/pointer/quote 已定位不到（source_digest_mismatch/source_missing/source_pointer_not_found/source_quote_not_found）；show/view/jump/export 与写操作拒绝并零写；重新 create 新记录，不自动重试不修复",
    "NF-SCL-005": "span 引用不存在：jump 的 SPAN_ID 必须在该记录 spans 中（sp1..spN）；先 nf source-coloring show ID --json 查看 segments[].span_id",
    "NF-SCL-006": "冲突/覆盖拒绝（零写）：同一 scl_ id 记录文件已存在但内容不同/损坏，不覆盖不合并；请用新输入/新原文重新 create 得到新 id",
}


def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=_FIX.get(code, "按 nf source-coloring --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _aria(label: str, text: str) -> str:
    body = text if len(text) <= ARIA_TEXT_MAX else text[: ARIA_TEXT_MAX - 1] + "…"
    return label + "：" + body


def _safe_rel(root: Path, raw: Any, what: str, pattern: re.Pattern[str], code: str = "NF-SCL-001") -> tuple[str, Path]:
    if not isinstance(raw, str) or not pattern.fullmatch(raw) or ".." in raw.split("/"):
        _err(code, "%s 必须是安全 root 相对路径（实际 %r）" % (what, raw), path="$." + what)
    rootr = Path(root).resolve()
    target = (rootr / raw).resolve()
    try:
        target.relative_to(rootr)
    except ValueError:
        _err(code, "%s 解析后越出 --root：%r" % (what, raw), path="$." + what)
    return raw, target


def _read_file(path: Path, what: str, code: str = "NF-SCL-002") -> bytes:
    p = Path(path)
    try:
        if p.is_symlink() or not p.is_file():
            _err(code, "%s 不存在或不是普通文件: %s" % (what, p), path=str(p))
        return p.read_bytes()
    except OSError as exc:
        _err(code, "%s 不可读: %s" % (what, exc), path=str(p))
    return b""  # pragma: no cover


def _parse_strict(raw: bytes, what: str, code: str = "NF-SCL-002") -> Any:
    if raw.startswith(b"\xef\xbb\xbf"):
        _err(code, "%s 禁止 UTF-8 BOM" % what)
    try:
        return loads_strict(raw)
    except JsonParseError as exc:
        _err(code, "%s 坏 JSON（严格模式禁 BOM/重复键/浮点）: %s" % (what, exc))
    return None  # pragma: no cover


# --------------------------------------------------------------------------- schema validation

_VALIDATORS: dict[str, Draft202012Validator] = {}


def _validator(key: str) -> Draft202012Validator:
    v = _VALIDATORS.get(key)
    if v is None:
        path = schema_dir() / "source_coloring" / SCHEMA_FILES[key]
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


def _schema_check(key: str, doc: Any, what: str, code: str = "NF-SCL-001") -> None:
    issues = _schema_issues(key, doc)
    if issues:
        f = issues[0]
        _err(code, "%s 不符合 closed schema：%s %s" % (what, f["path"], f["reason"]), path=f["path"])


# --------------------------------------------------------------------------- source location

def _no_dup_pairs(pairs: list[tuple[str, Any]]) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate key %r" % (k,))
        out[k] = v
    return out


def _bad_constant(value: str) -> Any:
    raise ValueError("invalid JSON constant %s" % value)


def _json_pointer_get(doc: Any, pointer: str) -> tuple[bool, Any]:
    if pointer == "":
        return True, doc
    cur = doc
    for raw_tok in pointer[1:].split("/"):
        tok = raw_tok.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if tok not in cur:
                return False, None
            cur = cur[tok]
        elif isinstance(cur, list):
            if not tok.isdigit() or (len(tok) > 1 and tok[0] == "0"):
                return False, None
            i = int(tok)
            if i >= len(cur):
                return False, None
            cur = cur[i]
        else:
            return False, None
    return True, cur


def _locate_raw(rel_path: str, raw: bytes, pointer: str, quote: str) -> tuple[str, str | None, int | None]:
    """在真实来源原始字节中按 pointer 定位节点/行，并确认 quote 是其中原文子串。
    返回 (ok|<失败原因>, 节点或整行文本 | None, quote 偏移 | None)。"""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return "invalid_utf8", None, None
    if rel_path.endswith(".json"):
        try:
            doc = json.loads(text, object_pairs_hook=_no_dup_pairs, parse_constant=_bad_constant)
        except Exception:  # noqa: BLE001
            return "invalid_json", None, None
        ok, node = _json_pointer_get(doc, pointer)
        if not ok:
            return "pointer_not_found", None, None
        if not isinstance(node, str):
            return "not_text", None, None
        idx = node.find(quote)
        if idx < 0:
            return "quote_not_found", None, None
        return "ok", node, idx
    m = LINES_POINTER_RE.fullmatch(pointer)
    if not m:
        return "pointer_not_found", None, None
    lines = text.split("\n")
    i = int(m.group(1))
    if i >= len(lines):
        return "pointer_not_found", None, None
    node = lines[i]
    if "\n" in quote:
        return "quote_not_found", None, None
    idx = node.find(quote)
    if idx < 0:
        return "quote_not_found", None, None
    return "ok", node, idx


def _actor_ok(actor: Any, kind: str) -> bool:
    if not isinstance(actor, dict) or set(actor) != {"kind", "id"}:
        return False
    ident = actor.get("id")
    if not isinstance(ident, str):
        return False
    if kind == "human_written":
        return actor.get("kind") == "human" and bool(HUMAN_ID_RE.fullmatch(ident))
    if kind in ("ai_candidate", "ai_accepted"):
        return actor.get("kind") == "ai" and bool(AGENT_ID_RE.fullmatch(ident))
    if kind == "source_quote":
        return actor.get("kind") == "source" and bool(SOURCE_ID_RE.fullmatch(ident))
    return False


def _human_actor_ok(actor: Any) -> bool:
    return isinstance(actor, dict) and set(actor) == {"kind", "id"} and actor.get("kind") == "human" and isinstance(actor.get("id"), str) and bool(HUMAN_ID_RE.fullmatch(actor["id"]))


# --------------------------------------------------------------------------- build / create

def _record_path(root: Path, cid: str) -> Path:
    return Path(root) / COLORINGS_DIR / (cid + ".json")


def _core(rec: dict) -> dict:
    return {k: v for k, v in rec.items() if k not in ("id", "coloring_digest")}


def _read_record(root: Path, cid: str) -> dict:
    if not isinstance(cid, str) or not RECORD_ID_RE.fullmatch(cid):
        _err("NF-SCL-001", "coloring id 必须形如 scl_<16hex>（实际 %r）" % (cid,), path="$.coloring")
    raw = _read_file(_record_path(root, cid), "source-coloring 记录")
    rec = _parse_strict(raw, "source-coloring 记录")
    if not isinstance(rec, dict):
        _err("NF-SCL-002", "source-coloring 记录不是 JSON 对象", path="$.coloring")
    return rec


def _read_text_doc(target: Path, what: str, *, doc: bool = True) -> bytes:
    raw = _read_file(target, what)
    if raw.startswith(b"\xef\xbb\xbf"):
        _err("NF-SCL-001", "%s 禁止 UTF-8 BOM" % what)
    if doc and b"\r" in raw:
        _err("NF-SCL-001", "%s 禁止 CR（必须 LF）" % what)
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        _err("NF-SCL-001", "%s 必须是 UTF-8: %s" % (what, exc))
    return raw


def _build_record(root: Path, inp: Any) -> dict:
    _schema_check("input", inp, "source-coloring input")
    doc_rel, doc_path = _safe_rel(root, inp["document"], "document", DOC_PATH_RE)
    raw = _read_text_doc(doc_path, "原文文档")
    if not raw:
        _err("NF-SCL-001", "原文文档为空，至少 1 个 span", path="$.document")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:  # pragma: no cover - guarded above
        _err("NF-SCL-001", "原文文档必须是 UTF-8: %s" % exc, path="$.document")
    if "\x00" in text:
        _err("NF-SCL-001", "原文文档禁止 NUL", path="$.document")
    if len(text) > MAX_TEXT:
        _err("NF-SCL-001", "原文文档超过 %d 字符" % MAX_TEXT, path="$.document")
    text_digest = sha256_hex(raw)
    spans_in = inp["spans"]
    if not (1 <= len(spans_in) <= MAX_SPANS):
        _err("NF-SCL-001", "spans 数量必须 1..%d" % MAX_SPANS, path="$.spans")
    spans: list[dict] = []
    cursor = 0
    seen: set[str] = set()
    for i, s in enumerate(spans_in):
        where = "$.spans[%d]" % i
        want_id = "sp%d" % (i + 1)
        if s["id"] != want_id:
            _err("NF-SCL-001", "%s.id 必须按顺序为 %s（实际 %r）" % (where, want_id, s["id"]), path=where + ".id")
        if s["id"] in seen:
            _err("NF-SCL-001", "%s.id 重复: %r" % (where, s["id"]), path=where + ".id")
        seen.add(s["id"])
        start, end, kind = s["start"], s["end"], s["kind"]
        if start != cursor:
            _err("NF-SCL-001", "%s.start=%d 必须等于上一 span 末尾 %d（spans 从 0 连续覆盖全文，无空隙无重叠）" % (where, start, cursor), path=where + ".start")
        if end <= start or end > len(text):
            _err("NF-SCL-001", "%s.end=%d 必须在 start 之后且不超过正文长度 %d" % (where, end, len(text)), path=where + ".end")
        span_text = text[start:end]
        if not span_text:
            _err("NF-SCL-001", "%s 为空 span（不允许）" % where, path=where + ".text")
        if len(span_text) > MAX_QUOTE:
            _err("NF-SCL-001", "%s 文本超过 %d 字符" % (where, MAX_QUOTE), path=where + ".text")
        if "\r" in span_text or "\x00" in span_text:
            _err("NF-SCL-001", "%s 文本禁 CR/NUL" % where, path=where + ".text")
        if not _actor_ok(s["actor"], kind):
            rules = {"human_written": "human:<name>", "ai_candidate": "agent:<id>", "ai_accepted": "agent:<id>", "source_quote": "source:<slug>"}
            _err("NF-SCL-001", "%s actor 与 kind=%s 不符：须为 {kind,id} 且 id 形如 %s" % (where, kind, rules[kind]), path=where + ".actor")
        if kind == "ai_accepted":
            if not _human_actor_ok(s.get("accepted_by")):
                _err("NF-SCL-001", "%s kind=ai_accepted 必须带 accepted_by human:<name>（人类接受者）" % where, path=where + ".accepted_by")
            if not isinstance(s.get("accepted_at"), str) or not AT_RE.fullmatch(s["accepted_at"]):
                _err("NF-SCL-001", "%s kind=ai_accepted 必须带 accepted_at UTC YYYY-MM-DDTHH:MM:SSZ" % where, path=where + ".accepted_at")
        else:
            if "accepted_by" in s or "accepted_at" in s:
                _err("NF-SCL-001", "%s 仅 ai_accepted 可带 accepted_by/accepted_at" % where, path=where)
        src_in = s["source"]
        src_rel, src_path = _safe_rel(root, src_in["path"], where + ".source.path", SRC_PATH_RE)
        if kind in ("ai_candidate", "source_quote") and src_rel == doc_rel:
            _err("NF-SCL-001", "%s kind=%s 的 source.path 不能等于原文文档（须指向独立候选/来源文件）" % (where, kind), path=where + ".source.path")
        src_raw = _read_text_doc(src_path, "来源文件 %s" % src_rel, doc=False)
        quote = span_text
        status, node, offset = _locate_raw(src_rel, src_raw, src_in["pointer"], quote)
        if status != "ok":
            _err("NF-SCL-001", "%s 来源 %s 在 pointer=%r 处定位 quote 失败（%s）；quote 必须是该节点/行的原文子串" % (where, src_rel, src_in["pointer"], status), path=where + ".source")
        legend = LEGEND_BY_KIND[kind]
        span = {
            "id": s["id"], "start": start, "end": end, "text": span_text, "kind": kind,
            "label": legend["label"], "symbol": legend["symbol"],
            "style": {"color": legend["color"], "pattern": legend["pattern"], "aria_label": _aria(legend["label"], span_text)},
            "actor": {"kind": s["actor"]["kind"], "id": s["actor"]["id"]},
            "source": {"path": src_rel, "pointer": src_in["pointer"], "quote": quote, "digest": sha256_hex(src_raw)},
            "quote_digest": sha256_hex(quote.encode("utf-8")),
        }
        if kind == "ai_accepted":
            span["accepted_by"] = {"kind": "human", "id": s["accepted_by"]["id"]}
            span["accepted_at"] = s["accepted_at"]
        spans.append(span)
        cursor = end
    if cursor != len(text):
        _err("NF-SCL-001", "spans 未覆盖全文：末尾游标 %d != 正文长度 %d（无空隙无遗漏）" % (cursor, len(text)), path="$.spans")
    counts: dict[str, int] = {"total": len(spans), "chars": len(text)}
    for k in KINDS:
        counts[k] = sum(1 for sp in spans if sp["kind"] == k)
        if counts[k] == 0:
            _err("NF-SCL-001", "四类来源须都出现：缺少 kind=%s 的 span" % k, path="$.spans")
    legend_out = [dict(e) for e in LEGEND]
    core = {
        "schema": RECORD_SCHEMA, "doc_id": inp["doc_id"], "title": inp["title"],
        "document": {"path": doc_rel, "digest": text_digest},
        "text": text, "text_digest": text_digest, "spans": spans, "legend": legend_out, "counts": counts,
    }
    cd = digest(core)
    rec = {"schema": RECORD_SCHEMA, "id": "scl_" + cd[:16]}
    for k, v in core.items():
        if k != "schema":
            rec[k] = v
    rec["coloring_digest"] = cd
    _schema_check("record", rec, "source-coloring 记录（内部生成）")
    return rec


def create(root: Any, *, input: Any = None) -> dict:
    rootp = Path(root)
    if not isinstance(input, str):
        _err("NF-SCL-001", "create 需要 --input <source-coloring-inputs/...json>", path="$.input")
    _rel, target = _safe_rel(rootp, input, "input", INPUT_PATH_RE)
    raw = _read_text_doc(target, "source-coloring 输入", doc=False)
    inp = _parse_strict(raw, "source-coloring 输入")
    if not isinstance(inp, dict):
        _err("NF-SCL-002", "source-coloring 输入不是 JSON 对象")
    rec = _build_record(rootp, inp)
    rp = _record_path(rootp, rec["id"])
    relpath = COLORINGS_DIR + "/" + rec["id"] + ".json"
    already = False
    if rp.exists() or rp.is_symlink():
        old = _read_file(rp, "已存在的 source-coloring 记录")
        try:
            old_obj = loads_strict(old)
        except JsonParseError:
            old_obj = None
        if old_obj != rec:
            _err("NF-SCL-006", "同一 id 记录已存在但内容不同/损坏，拒绝覆盖: %s" % relpath, path=relpath)
        already = True
    else:
        try:
            write_bytes_atomic(rp, canonical_bytes(rec))
        except AppError as exc:
            _err("NF-SCL-002", "写入 source-coloring 记录失败: %s" % exc.message, path=relpath)
    res = {
        "schema": CREATE_SCHEMA, "action": "already" if already else "created", "already": already,
        "id": rec["id"], "path": relpath, "coloring_digest": rec["coloring_digest"], "record": rec,
    }
    res["result_digest"] = digest(res)
    return res


# --------------------------------------------------------------------------- verification

def _locate_issue_code(status: str) -> str:
    return {"invalid_utf8": "source_invalid_utf8", "invalid_json": "source_invalid_json", "pointer_not_found": "source_pointer_not_found", "not_text": "source_not_text", "quote_not_found": "source_quote_not_found"}.get(status, "source_locate_failed")


def _record_issues(root: Path, rec: Any) -> list[dict]:
    out: list[dict] = []

    def add(state: str, code: str, path: str, reason: Any) -> None:
        out.append({"state": state, "code": code, "path": path, "reason": str(reason)[:300]})

    if not isinstance(rec, dict):
        add("invalid", "schema_invalid", "$", "record is not an object")
        return out
    for it in _schema_issues("record", rec):
        add("invalid", "schema_invalid", it["path"], it["reason"])
    if out:
        return out
    rootp = Path(root)
    try:
        spans = rec["spans"]
        text = rec["text"]
        if rec["text_digest"] != sha256_hex(text.encode("utf-8")):
            add("invalid", "text_digest_mismatch", "$.text_digest", "text_digest 与 text UTF-8 摘要不符")
        want_cd = digest(_core(rec))
        if rec["coloring_digest"] != want_cd:
            add("invalid", "coloring_digest_mismatch", "$.coloring_digest", "coloring_digest 与记录内容（除 id/coloring_digest 外）不符")
        if rec["id"] != "scl_" + want_cd[:16]:
            add("invalid", "id_mismatch", "$.id", "id 公式不符（应为 scl_+digest(core)[:16]）")
        # 原文文档真实性与摘要：外部改/删 → stale
        doc = rec["document"]
        doc_rel = doc["path"]
        _, doc_path = _safe_rel(rootp, doc_rel, "document.path", DOC_PATH_RE, "NF-SCL-003")
        if doc_path.is_symlink() or not doc_path.is_file():
            add("stale", "document_missing", "$.document.path", "原文文档缺失或不是普通文件: %s" % doc_rel)
        else:
            try:
                doc_raw = doc_path.read_bytes()
                doc_text = doc_raw.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                doc_raw = b""
                doc_text = None
            if sha256_hex(doc_raw) != rec["text_digest"] or doc_text != text:
                add("stale", "document_changed", "$.document.digest", "原文文档字节/文本与记录 text_digest 不符（原文被外部改动）")
        # 四类 legend 固定且可区分
        if rec["legend"] != [dict(e) for e in LEGEND]:
            add("invalid", "legend_mismatch", "$.legend", "legend 必须为四类固定条目（label/symbol/color/pattern 各异）")
        for field in ("label", "symbol", "color", "pattern"):
            vals = [e[field] for e in rec["legend"]]
            if len(set(vals)) != len(KINDS):
                add("invalid", "legend_not_distinct", "$.legend", "legend.%s 四类必须互不相同（颜色不是唯一编码）" % field)
        # span 连续覆盖、精确切片、四类可访问属性/身份/来源字段
        cursor = 0
        kind_counts = {k: 0 for k in KINDS}
        for i, sp in enumerate(spans):
            pth = "$.spans[%d]" % i
            want_id = "sp%d" % (i + 1)
            kind = sp["kind"]
            kind_counts[kind] = kind_counts.get(kind, 0) + 1
            if sp["id"] != want_id:
                add("invalid", "span_id_mismatch", pth + ".id", "span id 必须按顺序为 %s" % want_id)
            if sp["start"] != cursor:
                add("invalid", "span_coverage", pth + ".start", "start=%d 必须等于上一 span 末尾 %d（无空隙无重叠）" % (sp["start"], cursor))
            if sp["end"] <= sp["start"] or sp["end"] > len(text):
                add("invalid", "span_coverage", pth + ".end", "end=%d 越界或非正长度（正文长度 %d）" % (sp["end"], len(text)))
            else:
                if text[sp["start"]: sp["end"]] != sp["text"]:
                    add("invalid", "span_text_mismatch", pth + ".text", "span.text 不等于 text[start:end] 的精确切片")
            cursor = sp["end"] if isinstance(sp["end"], int) else cursor
            lg = LEGEND_BY_KIND[kind]
            if sp["label"] != lg["label"]:
                add("invalid", "span_label_mismatch", pth + ".label", "label 必须等于 legend[%s].label=%r" % (kind, lg["label"]))
            if sp["symbol"] != lg["symbol"]:
                add("invalid", "span_symbol_mismatch", pth + ".symbol", "symbol 必须等于 legend[%s].symbol=%r" % (kind, lg["symbol"]))
            if sp["style"]["color"] != lg["color"]:
                add("invalid", "span_color_mismatch", pth + ".style.color", "颜色必须等于 legend[%s].color=%s" % (kind, lg["color"]))
            if sp["style"]["pattern"] != lg["pattern"]:
                add("invalid", "span_pattern_mismatch", pth + ".style.pattern", "pattern 必须等于 legend[%s].pattern=%r（不只靠颜色）" % (kind, lg["pattern"]))
            want_aria = _aria(lg["label"], sp["text"])
            if sp["style"]["aria_label"] != want_aria or not sp["style"]["aria_label"]:
                add("invalid", "span_aria_mismatch", pth + ".style.aria_label", "aria_label 必须为 %r（含可见文字标签+正文）" % want_aria)
            if not _actor_ok(sp.get("actor"), kind):
                add("invalid", "actor_invalid", pth + ".actor", "actor 与 kind=%s 的身份规则不符" % kind)
            if kind == "ai_accepted":
                if not _human_actor_ok(sp.get("accepted_by")):
                    add("invalid", "accepted_by_invalid", pth + ".accepted_by", "ai_accepted 必须带具名 human accepted_by")
                if not isinstance(sp.get("accepted_at"), str) or not AT_RE.fullmatch(sp["accepted_at"]):
                    add("invalid", "accepted_at_invalid", pth + ".accepted_at", "ai_accepted 必须带 UTC accepted_at")
            else:
                if "accepted_by" in sp or "accepted_at" in sp:
                    add("invalid", "accepted_field_invalid", pth, "仅 ai_accepted 可带 accepted_by/accepted_at")
            src = sp["source"]
            quote = src["quote"]
            if quote != sp["text"]:
                add("invalid", "quote_mismatch", pth + ".source.quote", "source.quote 必须等于 span.text（记录内 quote=所选正文）")
            if sp["quote_digest"] != sha256_hex(quote.encode("utf-8")):
                add("invalid", "quote_digest_mismatch", pth + ".quote_digest", "quote_digest 必须等于 sha256(source.quote UTF-8)")
            if kind in ("ai_candidate", "source_quote") and src["path"] == doc_rel:
                add("invalid", "source_kind_mismatch", pth + ".source.path", "kind=%s 的来源不能是原文文档本身（须独立候选/来源文件）" % kind)
            # 真实来源：缺失/摘要不符/pointer/quote 定位失败 → stale（外部来源变）
            _, src_path = _safe_rel(rootp, src["path"], pth + ".source.path", SRC_PATH_RE, "NF-SCL-003")
            if src_path.is_symlink() or not src_path.is_file():
                add("stale", "source_missing", pth + ".source.path", "来源文件缺失或不是普通文件: %s" % src["path"])
            else:
                try:
                    src_raw = src_path.read_bytes()
                except OSError:
                    add("stale", "source_missing", pth + ".source.path", "来源文件不可读: %s" % src["path"])
                    src_raw = None
                if src_raw is not None:
                    if sha256_hex(src_raw) != src["digest"]:
                        add("stale", "source_digest_mismatch", pth + ".source.digest", "来源文件 sha256 与 source.digest 不符（来源被外部改动 → stale）")
                    else:
                        status, _node, _off = _locate_raw(src["path"], src_raw, src["pointer"], quote)
                        if status != "ok":
                            add("stale", _locate_issue_code(status), pth + ".source", "来源 pointer/quote 定位失败（%s）" % status)
        if cursor != len(text):
            add("invalid", "span_coverage", "$.spans", "spans 未覆盖全文：末尾 %d != 正文长度 %d" % (cursor, len(text)))
        want_counts: dict[str, int] = {"total": len(spans), "chars": len(text)}
        for k in KINDS:
            want_counts[k] = kind_counts[k]
            if kind_counts[k] == 0:
                add("invalid", "kind_missing", "$.spans", "四类来源须都出现：缺少 kind=%s" % k)
        if rec["counts"] != want_counts:
            add("invalid", "counts_mismatch", "$.counts", "counts 与 spans/正文重算不符")
    except AppError as exc:
        add("invalid", "record_invalid_reference", "$", exc.message)
    except Exception as exc:  # noqa: BLE001 - verify 必须 fail-closed 不崩溃
        add("invalid", "record_malformed", "$", "%s: %s" % (type(exc).__name__, exc))
    return out


def _state_of(issues: list[dict]) -> str:
    if any(i.get("state") == "invalid" for i in issues):
        return "invalid"
    if any(i.get("state") == "stale" for i in issues):
        return "stale"
    return "valid"


def _expect_arg(raw: Any) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not HEX_RE.fullmatch(raw.strip()):
        _err("NF-SCL-001", "--expect-digest 必须是 64 位小写十六进制 sha256（实际 %r）" % (raw,), path="$.expect_digest")
    return raw.strip()


def _verify_result(root: Path, target: str | None, expect_digest: str | None) -> dict:
    rootp = Path(root)
    items: list[dict] = []
    issues_all: list[dict] = []
    if target is not None:
        if not isinstance(target, str) or not RECORD_ID_RE.fullmatch(target):
            _err("NF-SCL-001", "coloring id 必须形如 scl_<16hex>（实际 %r）" % (target,), path="$.coloring")
        paths = [(_record_path(rootp, target), target)]
    else:
        cdir = rootp / COLORINGS_DIR
        paths = [(p, p.stem) for p in sorted(cdir.glob("*.json")) if p.is_file()] if cdir.is_dir() else []
    total_spans = 0
    for path, cid in paths:
        relpath = COLORINGS_DIR + "/" + path.name
        if target is not None:
            rec = _read_record(rootp, target)  # 指定目标缺失/坏 JSON → 002
            issues = _record_issues(rootp, rec)
            if isinstance(rec, dict) and rec.get("id") != target:
                issues.append({"state": "invalid", "code": "id_file_mismatch", "path": "$.id", "reason": "记录 id 与文件名/目标 id %r 不一致" % target})
        else:
            try:
                rec = _read_record(rootp, cid)
                issues = _record_issues(rootp, rec)
            except AppError as exc:
                rec = None
                issues = [{"state": "invalid", "code": "record_unreadable", "path": "$", "reason": str(exc.message)[:300]}]
        state = _state_of(issues)
        cd = rec.get("coloring_digest") if isinstance(rec, dict) and isinstance(rec.get("coloring_digest"), str) else None
        if isinstance(rec, dict) and isinstance(rec.get("spans"), list):
            total_spans += len(rec["spans"])
        items.append({"id": cid, "path": relpath, "state": state, "issues": issues, "coloring_digest": cd})
        issues_all.extend(issues)
    if target is not None and expect_digest is not None:
        rec_for_expect = _read_record(rootp, target)
        if rec_for_expect.get("coloring_digest") != expect_digest:
            ex_issue = {"state": "stale", "code": "expected_digest_mismatch", "path": "$.expect_digest", "reason": "--expect-digest 与当前 coloring_digest 不符"}
            items[0]["issues"].append(ex_issue)
            items[0]["state"] = _state_of(items[0]["issues"])
            issues_all.append(ex_issue)
    state = _state_of(issues_all)
    res = {
        "schema": VERIFY_SCHEMA, "scope": "record" if target is not None else "all", "target": target,
        "state": state, "valid": state == "valid",
        "counts": {"records": len(items), "valid": sum(1 for i in items if i["state"] == "valid"),
                   "invalid": sum(1 for i in items if i["state"] == "invalid"), "stale": sum(1 for i in items if i["state"] == "stale"),
                   "spans": total_spans},
        "items": items, "issues": issues_all,
    }
    res["verify_digest"] = digest(res)
    return res


def verify(root: Any, target: Any = None, *, expect_digest: Any = None) -> dict:
    exp = _expect_arg(expect_digest)
    if target is None and exp is not None:
        _err("NF-SCL-001", "--expect-digest 只能与指定目标 id 一起使用", path="$.expect_digest")
    return _verify_result(Path(root), target, exp)


def _verified_record(root: Path, cid: Any, expect_digest: Any) -> dict:
    exp = _expect_arg(expect_digest)
    res = _verify_result(root, cid, exp)
    first = (res.get("issues") or [{}])[0]
    if res["state"] == "invalid":
        _err("NF-SCL-003", "source-coloring 完整性校验未通过（invalid）：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), result=res)
    if res["state"] == "stale":
        _err("NF-SCL-004", "source-coloring 已 stale：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), result=res)
    return _read_record(root, cid)


# --------------------------------------------------------------------------- view / show

def _resolve_color(color: Any, no_color: bool) -> str:
    if color is not None and color not in ("on", "off"):
        _err("NF-SCL-001", "--color 只能是 on|off（实际 %r）" % (color,), path="$.color")
    if no_color and color == "on":
        _err("NF-SCL-001", "--no-color 与 --color on 冲突，不能同时指定", path="$.color")
    if no_color or color == "off":
        return "off"
    return "on"


def _ansi_rgb(color_hex: str) -> str:
    return "%d;%d;%d" % (int(color_hex[1:3], 16), int(color_hex[3:5], 16), int(color_hex[5:7], 16))


def _seg_style(kind: str, span_text: str, mode: str) -> dict:
    lg = LEGEND_BY_KIND[kind]
    st: dict[str, str] = {"pattern": lg["pattern"], "aria_label": _aria(lg["label"], span_text)}
    if mode == "on":
        st["color"] = lg["color"]
    return st


def _span_html_view(sp: dict, mode: str) -> str:
    esc = _html.escape
    cls = "nf-span kind-" + sp["kind"]
    attrs = ' class="%s" data-span-id="%s" data-kind="%s" data-pattern="%s" aria-label="%s"' % (
        cls, esc(sp["id"]), esc(sp["kind"]), esc(sp["style"]["pattern"]), esc(sp["style"]["aria_label"]))
    if mode == "on":
        attrs += ' style="color:%s"' % sp["style"]["color"]
    return '<span%s><span class="nf-mark" aria-hidden="true">%s %s</span><span class="nf-text">%s</span></span>' % (
        attrs, esc(sp["symbol"]), esc(sp["label"]), esc(sp["text"]))


def _legend_html(entries: list[dict], mode: str) -> str:
    esc = _html.escape
    parts = ['<div class="nf-legend" role="list" aria-label="来源着色图例">']
    for e in entries:
        style = ' style="color:%s"' % e.get("color") if mode == "on" and "color" in e else ""
        parts.append('<span class="nf-legend-item" role="listitem" data-kind="%s" data-pattern="%s"%s><span class="nf-legend-symbol" aria-hidden="true">%s</span> <span class="nf-legend-label">%s</span></span>' % (
            esc(e["kind"]), esc(e["pattern"]), style, esc(e["symbol"]), esc(e["label"])))
    parts.append("</div>")
    return "".join(parts)


def build_view(rec: dict, mode: str) -> dict:
    spans = rec["spans"]
    segments: list[dict] = []
    annotated_parts: list[str] = []
    rendered_parts: list[str] = []
    for sp in spans:
        kind = sp["kind"]
        lg = LEGEND_BY_KIND[kind]
        annotated = sp["symbol"] + "[" + sp["label"] + "]{" + sp["text"] + "}"
        annotated_parts.append(annotated)
        rendered_parts.append(("\x1b[38;2;%sm" % _ansi_rgb(lg["color"]) + annotated + "\x1b[0m") if mode == "on" else annotated)
        segments.append({
            "span_id": sp["id"], "kind": kind, "label": sp["label"], "symbol": sp["symbol"],
            "start": sp["start"], "end": sp["end"], "text": sp["text"],
            "pattern": lg["pattern"], "aria_label": sp["style"]["aria_label"],
            "css_class": "nf-kind-" + kind, "style": _seg_style(kind, sp["text"], mode),
            "actor": dict(sp["actor"]),
        })
        if "accepted_by" in sp:
            segments[-1]["accepted_by"] = dict(sp["accepted_by"])
            segments[-1]["accepted_at"] = sp["accepted_at"]
    legend: list[dict] = []
    for e in rec["legend"]:
        le = {"kind": e["kind"], "label": e["label"], "symbol": e["symbol"], "pattern": e["pattern"]}
        if mode == "on":
            le["color"] = e["color"]
        legend.append(le)
    body = "".join(_span_html_view(sp, mode) for sp in spans)
    html_out = '<div class="nf-source-coloring" data-coloring-id="%s" data-color-mode="%s" data-coloring-digest="%s"><div class="nf-document">%s</div>%s</div>' % (
        _html.escape(rec["id"], quote=True), mode, _html.escape(rec["coloring_digest"], quote=True), body, _legend_html(rec["legend"], mode))
    res = {
        "schema": VIEW_SCHEMA, "id": rec["id"], "doc_id": rec["doc_id"], "title": rec["title"],
        "color_mode": mode, "uses_color": mode == "on",
        "text": rec["text"], "segments": segments, "legend": legend,
        "annotated_text": "".join(annotated_parts), "rendered_text": "".join(rendered_parts),
        "html": html_out, "coloring_digest": rec["coloring_digest"],
    }
    res["view_digest"] = digest(res)
    return res


def show(root: Any, cid: Any, *, color: Any = None, no_color: bool = False, expect_digest: Any = None) -> dict:
    mode = _resolve_color(color, no_color)
    rec = _verified_record(Path(root), cid, expect_digest)
    res = build_view(rec, mode)
    _schema_check("view", res, "source-coloring view（内部生成）")
    return res


# --------------------------------------------------------------------------- jump

def jump(root: Any, cid: Any, span_id: Any, *, expect_digest: Any = None) -> dict:
    rootp = Path(root)
    rec = _verified_record(rootp, cid, expect_digest)
    if not isinstance(span_id, str) or not SPAN_ID_RE.fullmatch(span_id):
        _err("NF-SCL-005", "SPAN_ID 非法或不在记录中（形如 sp1..spN；实际 %r）" % (span_id,), path="$.span_id")
    found = None
    for sp in rec["spans"]:
        if sp["id"] == span_id:
            found = sp
            break
    if found is None:
        _err("NF-SCL-005", "SPAN_ID=%r 不在记录 %s 的 spans 中（只有 %s）" % (span_id, rec["id"], ",".join(s["id"] for s in rec["spans"])), path="$.span_id")
    src = found["source"]
    _, src_path = _safe_rel(rootp, src["path"], "source.path", SRC_PATH_RE, "NF-SCL-003")
    raw = _read_file(src_path, "来源文件")
    status, node, offset = _locate_raw(src["path"], raw, src["pointer"], src["quote"])
    if status != "ok" or sha256_hex(raw) != src["digest"]:
        _err("NF-SCL-004", "来源已变化，无法定位：%s" % (status if status != "ok" else "digest_mismatch"), path="$.source")
    res = {
        "schema": JUMP_SCHEMA, "span_id": found["id"], "coloring_id": rec["id"], "doc_id": rec["doc_id"],
        "kind": found["kind"], "label": found["label"], "symbol": found["symbol"],
        "text": found["text"], "start": found["start"], "end": found["end"],
        "actor": dict(found["actor"]), "source": dict(src), "quote_digest": found["quote_digest"],
        "source_status": "ok", "located": {"path": src["path"], "pointer": src["pointer"], "node": node, "quote_offset": offset},
        "trace": {"kind": found["kind"], "actor": dict(found["actor"]), "source": dict(src), "quote_digest": found["quote_digest"]},
    }
    if "accepted_by" in found:
        res["accepted_by"] = dict(found["accepted_by"])
        res["accepted_at"] = found["accepted_at"]
    res["jump_digest"] = digest(res)
    _schema_check("jump", res, "source-coloring jump（内部生成）")
    return res


# --------------------------------------------------------------------------- export

def _export_span(sp: dict) -> dict:
    out = {
        "id": sp["id"], "kind": sp["kind"], "label": sp["label"], "symbol": sp["symbol"],
        "aria_label": sp["style"]["aria_label"], "start": sp["start"], "end": sp["end"], "text": sp["text"],
        "actor": dict(sp["actor"]), "source": dict(sp["source"]), "quote_digest": sp["quote_digest"],
    }
    if "accepted_by" in sp:
        out["accepted_by"] = dict(sp["accepted_by"])
        out["accepted_at"] = sp["accepted_at"]
    return out


def _provenance_html(rec: dict, span_outs: list[dict]) -> str:
    esc = lambda v: _html.escape(str(v), quote=True)  # noqa: E731
    parts: list[str] = ['<article class="nf-export" data-mode="with-provenance" data-coloring-id="%s" data-doc-id="%s" data-coloring-digest="%s">' % (esc(rec["id"]), esc(rec["doc_id"]), esc(rec["coloring_digest"]))]
    parts.append('<div class="nf-export-body" role="document" aria-label="%s">' % esc(rec["title"]))
    for sp, so in zip(rec["spans"], span_outs):
        attrs = ' class="nf-span kind-%s" data-span-id="%s" data-kind="%s" data-label="%s" data-symbol="%s" data-pattern="%s" data-actor="%s" data-accepted-by="%s" data-source-path="%s" data-source-pointer="%s" data-source-digest="%s" data-quote-digest="%s" data-aria-label="%s" style="color:%s"' % (
            esc(sp["kind"]), esc(sp["id"]), esc(sp["kind"]), esc(sp["label"]), esc(sp["symbol"]), esc(sp["style"]["pattern"]),
            esc(sp["actor"]["id"]), esc(sp.get("accepted_by", {}).get("id", "")), esc(so["source"]["path"]), esc(so["source"]["pointer"]),
            esc(so["source"]["digest"]), esc(so["quote_digest"]), esc(so["aria_label"]), esc(sp["style"]["color"]))
        parts.append('<span%s><span class="nf-mark" aria-hidden="true">%s %s</span><span class="nf-text">%s</span></span>' % (attrs, esc(sp["symbol"]), esc(sp["label"]), esc(sp["text"])))
    parts.append("</div>")
    parts.append('<aside class="nf-provenance" aria-label="来源与图例">')
    parts.append(_legend_html(rec["legend"], "on"))
    parts.append('<ol class="nf-provenance-list">')
    for so in span_outs:
        parts.append('<li class="nf-provenance-item" data-span-id="%s" data-kind="%s"><span class="nf-prov-label">%s %s</span> <span class="nf-prov-text">%s</span> <span class="nf-prov-actor">actor:%s</span>%s <span class="nf-prov-source">source:%s %s</span> <span class="nf-prov-quote">quote:%s</span> <span class="nf-prov-digest">digest:%s</span> <span class="nf-prov-quote-digest">quote_digest:%s</span></li>' % (
            esc(so["id"]), esc(so["kind"]), esc(so["symbol"]), esc(so["label"]), esc(so["text"]), esc(so["actor"]["id"]),
            (' <span class="nf-prov-accepted-by">accepted_by:%s</span>' % esc(so["accepted_by"]["id"])) if "accepted_by" in so else "",
            esc(so["source"]["path"]), esc(so["source"]["pointer"]), esc(so["source"]["quote"]), esc(so["source"]["digest"]), esc(so["quote_digest"])))
    parts.append("</ol></aside></article>")
    return "".join(parts)


def export(root: Any, cid: Any, *, with_provenance: bool, without_provenance: bool, fmt: Any = None, expect_digest: Any = None) -> dict:
    rootp = Path(root)
    if bool(with_provenance) == bool(without_provenance):
        _err("NF-SCL-001", "export 必须且只能给 --with-provenance 或 --without-provenance 之一", path="$.mode")
    mode = "with-provenance" if with_provenance else "without-provenance"
    if fmt is None:
        fmt = "html" if with_provenance else "text"
    if fmt not in ("html", "json", "text"):
        _err("NF-SCL-001", "--format 只能是 html|json|text（实际 %r）" % (fmt,), path="$.format")
    if with_provenance and fmt == "text":
        _err("NF-SCL-001", "--with-provenance 只能用 --format html 或 json（纯 text 不携带 provenance 标注）", path="$.format")
    if without_provenance and fmt == "html":
        _err("NF-SCL-001", "--without-provenance 只能用 --format text 或 json（html 会带标注，不是纯正文）", path="$.format")
    rec = _verified_record(rootp, cid, expect_digest)
    base = {
        "schema": EXPORT_SCHEMA, "id": rec["id"], "mode": mode, "format": fmt,
        "text": rec["text"], "text_digest": rec["text_digest"],
    }
    if without_provenance:
        base["export_digest"] = digest(base)
        _schema_check("export", base, "source-coloring export（内部生成）")
        return base
    legend_out = [dict(e) for e in rec["legend"]]
    span_outs = [_export_span(sp) for sp in rec["spans"]]
    base["legend"] = legend_out
    base["spans"] = span_outs
    base["metadata"] = {"doc_id": rec["doc_id"], "title": rec["title"], "coloring_digest": rec["coloring_digest"]}
    base["html"] = _provenance_html(rec, span_outs)
    base["export_digest"] = digest(base)
    _schema_check("export", base, "source-coloring export（内部生成）")
    return base


# --------------------------------------------------------------------------- list

def list_colorings(root: Any) -> dict:
    rootp = Path(root)
    cdir = rootp / COLORINGS_DIR
    paths = [p for p in sorted(cdir.glob("*.json")) if p.is_file()] if cdir.is_dir() else []
    colorings: list[dict] = []
    invalid_ids: list[str] = []
    stale_ids: list[str] = []
    for p in paths:
        cid = p.stem
        relpath = COLORINGS_DIR + "/" + p.name
        try:
            rec = _read_record(rootp, cid)
        except AppError as exc:
            rec = None
            issues = [{"state": "invalid", "code": "record_unreadable", "path": "$", "reason": str(exc.message)[:300]}]
        else:
            issues = _record_issues(rootp, rec)
            if isinstance(rec, dict) and rec.get("id") != cid:
                issues.append({"state": "invalid", "code": "id_file_mismatch", "path": "$.id", "reason": "记录 id 与文件名 %r 不一致" % cid})
        state = _state_of(issues)
        entry: dict[str, Any] = {"id": cid, "path": relpath, "state": state, "valid": state == "valid", "issues": issues}
        if isinstance(rec, dict):
            for k in ("doc_id", "title", "coloring_digest"):
                if isinstance(rec.get(k), str):
                    entry[k] = rec[k]
            if isinstance(rec.get("spans"), list):
                entry["spans"] = len(rec["spans"])
        colorings.append(entry)
        if state == "invalid":
            invalid_ids.append(cid)
        elif state == "stale":
            stale_ids.append(cid)
    res = {
        "schema": LIST_SCHEMA, "colorings": colorings, "count": len(colorings),
        "counts": {"valid": sum(1 for c in colorings if c["state"] == "valid"), "invalid": len(invalid_ids), "stale": len(stale_ids)},
        "invalid": invalid_ids, "stale": stale_ids,
    }
    res["list_digest"] = digest(res)
    _schema_check("list", res, "source-coloring list（内部生成）")
    return res


def human_view(res: dict) -> str:
    lines = ["来源着色 %s  [%s]  doc_id=%s  title=%s" % (res["id"], res["color_mode"], res["doc_id"], res["title"]),
             "legend: " + "  ".join("%s%s=%s(%s)" % (e["symbol"], e["kind"], e["label"], e["pattern"]) for e in res["legend"]),
             res["rendered_text"]]
    for seg in res["segments"]:
        extra = (" accepted_by=" + seg["accepted_by"]["id"] + " accepted_at=" + seg["accepted_at"]) if "accepted_by" in seg else ""
        lines.append("  %s kind=%s actor=%s%s" % (seg["span_id"], seg["kind"], seg["actor"]["id"], extra))
    lines.extend(["coloring_digest=" + res["coloring_digest"], "view_digest=" + res["view_digest"]])
    return "\n".join(lines)


def human_jump(res: dict) -> str:
    lines = ["jump %s kind=%s label=%s%s symbol=%s actor=%s" % (res["span_id"], res["kind"], res["symbol"], res["label"], res["symbol"], res["actor"]["id"]),
             "source=" + res["source"]["path"] + " pointer=" + res["source"]["pointer"],
             "quote=" + res["source"]["quote"], "quote_digest=" + res["quote_digest"], "source_digest=" + res["source"]["digest"],
             "located_offset=%s jump_digest=%s" % (res["located"]["quote_offset"], res["jump_digest"])]
    if "accepted_by" in res:
        lines.insert(2, "accepted_by=%s accepted_at=%s" % (res["accepted_by"]["id"], res["accepted_at"]))
    return "\n".join(lines)


def human_verify(res: dict) -> str:
    lines = ["source-coloring verify scope=%s target=%s state=%s valid=%s records=%d spans=%d" % (
        res["scope"], res["target"] or "all", res["state"], str(res["valid"]).lower(), res["counts"]["records"], res["counts"]["spans"])]
    for it in res["items"]:
        lines.append("- %s state=%s path=%s" % (it["id"], it["state"], it["path"]))
        for iss in it["issues"]:
            lines.append("  ! [%s] %s @ %s %s" % (iss["state"], iss["code"], iss["path"], iss["reason"]))
    lines.append("verify_digest=" + res["verify_digest"])
    return "\n".join(lines)


def human_list(res: dict) -> str:
    lines = ["source-coloring list count=%d valid=%d invalid=%d stale=%d" % (res["count"], res["counts"]["valid"], res["counts"]["invalid"], res["counts"]["stale"])]
    for c in res["colorings"]:
        lines.append("- %s state=%s spans=%s doc_id=%s path=%s" % (c["id"], c["state"], c.get("spans", "?"), c.get("doc_id", "?"), c["path"]))
    lines.append("list_digest=" + res["list_digest"])
    return "\n".join(lines)
