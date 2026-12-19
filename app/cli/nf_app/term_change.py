"""V7-29 术语替换影响预检（term change impact preflight）：nf-term-change-plan/1。

纯 Python：扫描真实文档库 term-docs/**/*.md|txt 中旧术语的每一处字面出现（非重叠、从左到右），
逐处给出 path/pointer/range(line/column/start/end)/context/before/after，并按
term-protection.json 的 protected_phrases/locked_terms 与代码围栏/行内代码/引用/ASCII 标识符
规则分类 replaceable|protected（带 reason）。preview 只读零写；apply 需 --confirm + 具名 --by +
非空 --reason + 逐处 decisions（replace|keep），protected 绝不改；写 receipt/pre_state；
undo 精确恢复字节；verify/stale/tamper fail-closed。
"""
from __future__ import annotations

import base64
import binascii
import bisect
import datetime
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, sha256_hex
from .errors import AppError

PLAN_SCHEMA = "nf-term-change-plan/1"
RECEIPT_SCHEMA = "nf-term-change-receipt/1"
UNDO_SCHEMA = "nf-term-change-undo/1"
APPLY_SCHEMA = "nf-term-change-apply-result/1"
UNDO_RESULT_SCHEMA = "nf-term-change-undo-result/1"
SHOW_SCHEMA = "nf-term-change-show/1"
LIST_SCHEMA = "nf-term-change-list/1"
VERIFY_SCHEMA = "nf-term-change-verify/1"
PROTECTION_SCHEMA = "nf-term-protection/1"

DOCS_DIR = "term-docs"
PROTECTION_FILE = "term-protection.json"
PLANS_DIR = "term-change-plans"
RECEIPTS_DIR = "term-change-receipts"
UNDOS_DIR = "term-change-undos"

DOC_SUFFIXES = (".md", ".txt")
PROTECTED_KINDS = ("proper_name", "locked_term", "code_block", "code_span", "reference", "identifier")
KIND_PRIORITY = {"proper_name": 0, "code_block": 1, "code_span": 2, "reference": 3, "locked_term": 4, "identifier": 5}
DECISIONS = ("replace", "keep")
TICK = chr(96)

PLAN_ID_RE = re.compile(r"^tcp_[0-9a-f]{16}$")
RECEIPT_ID_RE = re.compile(r"^tcr_[0-9a-f]{16}$")
UNDO_ID_RE = re.compile(r"^tcu_[0-9a-f]{16}$")
OCC_ID_RE = re.compile(r"^occ_[0-9]{4,}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")
FENCE_OPEN_RE = re.compile(r"^[ \t]{0,3}(" + TICK + r"{3,}|~{3,})")
WIKI_REF_RE = re.compile(r"\[\[[^\[\]\n]+\]\]")
WORD_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")

MAX_TERM = 120
MAX_LABEL = 80
MAX_REASON = 300
MAX_CONTEXT_LINE = 240

PLAN_KEYS = {"schema", "id", "old_term", "new_term", "root_digest", "inputs", "occurrences", "protected", "summary", "plan_digest"}
INPUTS_KEYS = {"docs", "protection"}
INPUT_DOC_KEYS = {"path", "sha256", "bytes"}
INPUT_PROT_KEYS = {"path", "sha256", "bytes"}
OCC_BASE_KEYS = {"id", "path", "pointer", "range", "context", "before", "after", "classification"}
OCC_PROT_KEYS = {"protected_kind", "reason"}
RANGE_KEYS = {"line", "column", "end_line", "end_column", "start", "end"}
SUMMARY_KEYS = {"docs", "occurrences", "replaceable", "protected", "protected_by_kind"}
PROTECTION_KEYS = {"schema", "protected_phrases", "locked_terms"}

RECEIPT_KEYS = {"schema", "id", "plan_id", "plan_digest", "old_term", "new_term", "root_digest", "decisions", "applied", "kept", "changes", "pre_state", "post_state", "by", "at", "reason", "receipt_digest"}
DECISION_KEYS = {"occurrence", "path", "range", "classification", "decision", "applied"}
DECISION_OPT_KEYS = {"protected_kind", "reason"}
DECISION_RANGE_KEYS = {"start", "end"}
CHANGE_KEYS = {"path", "before_sha256", "after_sha256", "replaced"}
PRE_KEYS = {"root_digest", "docs", "protection"}
PRE_DOC_KEYS = {"path", "sha256", "bytes", "content_b64"}
PRE_PROT_KEYS = {"path", "sha256", "bytes", "content_b64"}
POST_KEYS = {"root_digest", "docs"}
POST_DOC_KEYS = {"path", "sha256", "bytes"}
UNDO_KEYS = {"schema", "id", "receipt_id", "receipt_digest", "plan_id", "plan_digest", "restored_root_digest", "by", "at", "reason", "undo_digest"}


# --------------------------------------------------------------------------- errors / scalar helpers
def _tamper(msg: str):
    raise AppError("NF-TCP-004", message="术语替换计划/回执被篡改或结构非法：" + msg)


def _need(cond: Any, msg: str) -> None:
    if not cond:
        _tamper(msg)


def _err(code: str, message: str, *, path: str | None = None):
    raise AppError(code, message=message, path=path)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _valid_at(v: Any) -> bool:
    if not isinstance(v, str) or not AT_RE.fullmatch(v):
        return False
    try:
        datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _valid_label(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_LABEL and v == v.strip() and not any(ch in v for ch in "\r\n\t\x00")


def _valid_reason(v: Any, limit: int = MAX_REASON) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= limit and v == v.strip() and not any(ch in v for ch in "\r\n\t\x00")


def _at_arg(at: Any) -> str:
    if at is None:
        return _now()
    if not _valid_at(at):
        _err("NF-TCP-001", "--at 必须是带时区的 ISO8601 时间（如 2026-12-19T05:20:00Z），实际 " + repr(at), path="$.at")
    return at


def _valid_doc_path(p: Any) -> bool:
    if not isinstance(p, str) or not p.startswith(DOCS_DIR + "/") or "\\" in p or "\x00" in p:
        return False
    parts = p.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def _no_dup_pairs(pairs):
    obj: dict = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("重复键 " + repr(k))
        obj[k] = v
    return obj


def _bad_const(token: str):
    raise ValueError("不允许的 JSON 常量 " + token)


def _parse_json_input(text: str, *, what: str) -> Any:
    try:
        value = json.loads(text, object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
    except (ValueError, TypeError) as exc:
        _err("NF-TCP-001", what + " 不是合法 JSON：" + str(exc))
    try:
        canonical_bytes(value)
    except Exception as exc:  # noqa: BLE001
        _err("NF-TCP-001", what + " 含不可 canonical 的值（浮点/非法类型）：" + str(exc))
    return value


def read_input_json(source: Any, *, what: str = "--plan") -> Any:
    """读取 JSON 参数：- 读 stdin；以 { 或 [ 开头按内联 JSON；其余为文件路径（可带 @ 前缀）。"""
    if not isinstance(source, str) or not source:
        _err("NF-TCP-001", what + " 不能为空")
    if source == "-":
        return _parse_json_input(sys.stdin.read(), what=what)
    raw = source[1:] if source.startswith("@") else source
    if raw.lstrip().startswith(("{", "[")):
        return _parse_json_input(source, what=what)
    p = Path(raw).expanduser()
    if not p.is_file():
        _err("NF-TCP-002", what + " 文件不存在：" + raw)
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _err("NF-TCP-001", what + " 读取失败：" + str(exc))
    return _parse_json_input(text, what=what)


# --------------------------------------------------------------------------- protection config / source inputs
def _check_protection(obj: Any) -> dict:
    def bad(msg: str):
        _err("NF-TCP-001", "term-protection.json 非法：" + msg, path=PROTECTION_FILE)

    if not isinstance(obj, dict) or set(obj) != PROTECTION_KEYS:
        bad("字段集合必须为 {schema,protected_phrases,locked_terms}")
    if obj.get("schema") != PROTECTION_SCHEMA:
        bad("schema 必须为 " + PROTECTION_SCHEMA)
    for key, field in (("protected_phrases", "phrase"), ("locked_terms", "term")):
        items = obj.get(key)
        if not isinstance(items, list):
            bad(key + " 必须是数组")
        seen: set[str] = set()
        for i, it in enumerate(items):
            where = key + "[" + str(i) + "]"
            if not isinstance(it, dict) or set(it) != {field, "reason"}:
                bad(where + " 字段必须为 {" + field + ",reason}")
            v = it.get(field)
            r = it.get("reason")
            if not isinstance(v, str) or not (1 <= len(v) <= MAX_TERM) or not v.strip() or any(ch in v for ch in "\r\n\x00"):
                bad(where + "." + field + " 非法（1..120 单行非空字符串）")
            if not isinstance(r, str) or not (1 <= len(r) <= MAX_REASON) or not r.strip() or any(ch in r for ch in "\r\n\t\x00"):
                bad(where + ".reason 非法（1..300 单行非空字符串）")
            if v in seen:
                bad(key + " 重复：" + v)
            seen.add(v)
    return obj


def _load_inputs(root: Any) -> tuple[dict[str, bytes], bytes, dict]:
    root = Path(root)
    docs_dir = root / DOCS_DIR
    if not docs_dir.is_dir():
        _err("NF-TCP-002", "未找到术语文档目录 term-docs/（root=" + str(root) + "）")
    pp = root / PROTECTION_FILE
    if not pp.is_file():
        _err("NF-TCP-002", "未找到术语保护配置 term-protection.json（root=" + str(root) + "）")
    prot_raw = pp.read_bytes()
    try:
        obj = json.loads(prot_raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        _err("NF-TCP-001", "term-protection.json 不是合法 UTF-8 JSON：" + str(exc), path=PROTECTION_FILE)
    _check_protection(obj)
    docs: dict[str, bytes] = {}
    try:
        files = sorted(docs_dir.rglob("*"), key=lambda p: p.relative_to(root).as_posix())
    except OSError as exc:
        _err("NF-TCP-002", "term-docs/ 无法遍历：" + str(exc))
    for p in files:
        if not p.is_file() or p.suffix.lower() not in DOC_SUFFIXES:
            continue
        rel = p.relative_to(root).as_posix()
        try:
            docs[rel] = p.read_bytes()
        except OSError as exc:
            _err("NF-TCP-002", "文档读取失败：" + rel + "（" + str(exc) + "）")
    if not docs:
        _err("NF-TCP-002", "term-docs/ 下没有 .md/.txt 文档")
    return docs, prot_raw, obj


def _root_digest(docs: dict[str, bytes], prot_raw: bytes) -> str:
    return digest({
        "docs": [{"path": p, "sha256": sha256_hex(b), "bytes": len(b)} for p, b in sorted(docs.items())],
        "protection": {"path": PROTECTION_FILE, "sha256": sha256_hex(prot_raw), "bytes": len(prot_raw)},
    })


def _current_opt(root: Any):
    """返回 (root_digest|None, docs|None, prot|None, cfg|None)；仅 term-docs/protection 缺失时 None。"""
    try:
        docs, prot_raw, cfg = _load_inputs(root)
    except AppError as exc:
        if exc.code == "NF-TCP-002":
            return None, None, None, None
        raise
    return _root_digest(docs, prot_raw), docs, prot_raw, cfg


# --------------------------------------------------------------------------- span detection
def _code_block_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    fence: tuple[str, int, int] | None = None
    pos = 0
    for line in text.splitlines(keepends=True):
        if fence is None:
            m = FENCE_OPEN_RE.match(line)
            if m:
                run = m.group(1)
                fence = (run[0], len(run), pos)
        else:
            ch, n, start = fence
            m = re.match(r"^[ \t]{0,3}" + re.escape(ch) + "{" + str(n) + r",}[ \t]*\r?\n?$", line)
            if m:
                spans.append((start, pos + len(line)))
                fence = None
        pos += len(line)
    if fence is not None:
        spans.append((fence[2], len(text)))
    return spans


def _inline_code_spans(text: str, blocks: list[tuple[int, int]]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    pos = 0
    for line in text.splitlines(keepends=True):
        ls = pos
        pos += len(line)
        if any(a <= ls < b for a, b in blocks):
            continue
        i = 0
        n = len(line)
        while i < n:
            if line[i] != TICK:
                i += 1
                continue
            j = i
            while j < n and line[j] == TICK:
                j += 1
            run = j - i
            k = j
            end_at = -1
            while k < n:
                k = line.find(TICK * run, k)
                if k < 0:
                    break
                e = k
                while e < n and line[e] == TICK:
                    e += 1
                if e - k == run:
                    end_at = e
                    break
                k = e
            if end_at >= 0:
                spans.append((ls + i, ls + end_at))
                i = end_at
            else:
                i = j
    return spans


def _reference_spans(text: str, excluded: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for m in WIKI_REF_RE.finditer(text):
        s, e = m.span()
        if any(a < e and s < b for a, b in excluded):
            continue
        out.append((s, e))
    return out


def _config_spans(text: str, cfg: dict) -> list[dict]:
    out: list[dict] = []
    for item in cfg["protected_phrases"]:
        ph = item["phrase"]
        st = 0
        while True:
            i = text.find(ph, st)
            if i < 0:
                break
            out.append({"start": i, "end": i + len(ph), "kind": "proper_name", "detail": ph, "why": item["reason"]})
            st = i + len(ph)
    for item in cfg["locked_terms"]:
        tm = item["term"]
        st = 0
        while True:
            i = text.find(tm, st)
            if i < 0:
                break
            out.append({"start": i, "end": i + len(tm), "kind": "locked_term", "detail": tm, "why": item["reason"]})
            st = i + len(tm)
    return out


def _spans_for_text(text: str, cfg: dict) -> list[dict]:
    blocks = _code_block_spans(text)
    inlines = _inline_code_spans(text, blocks)
    refs = _reference_spans(text, blocks + inlines)
    spans = _config_spans(text, cfg)
    for a, b in blocks:
        spans.append({"start": a, "end": b, "kind": "code_block", "detail": "", "why": ""})
    for a, b in inlines:
        spans.append({"start": a, "end": b, "kind": "code_span", "detail": "", "why": ""})
    for a, b in refs:
        spans.append({"start": a, "end": b, "kind": "reference", "detail": "", "why": ""})
    return spans


def _reason_of(kind: str, detail: str, why: str) -> str:
    if kind == "proper_name":
        return "proper_name: 专有名称「" + detail + "」不可改写：" + why
    if kind == "locked_term":
        return "locked_term: 锁定术语「" + detail + "」：" + why
    if kind == "code_block":
        return "code_block: 位于围栏代码块（反引号或 ~~~ 围栏）内，逐字保留不改写"
    if kind == "code_span":
        return "code_span: 位于行内代码（反引号包裹）内，按字面保留不改写"
    if kind == "reference":
        return "reference: 位于引用/链接 [[...]] 内，是目标标识或标题，不是普通行文"
    return "identifier: 紧邻 ASCII 字母/数字/下划线（处于标识符内），替换会破坏标识符"


def _line_starts(text: str) -> list[int]:
    starts = [0]
    for m in re.finditer("\n", text):
        starts.append(m.end())
    return starts


def _context(text: str, idx: int, end: int, line_start: int, line_end: int) -> str:
    line = text[line_start:line_end]
    if line.endswith("\r"):
        line = line[:-1]
    a = idx - line_start
    b = end - line_start
    if len(line) <= MAX_CONTEXT_LINE:
        return line
    lo = max(0, a - 100)
    hi = min(len(line), b + 100)
    out = line[lo:hi]
    if lo > 0:
        out = "…" + out
    if hi < len(line):
        out = out + "…"
    return out


def _scan_doc(rel: str, text: str, old: str, new: str, cfg: dict, occ_no: int) -> tuple[list[dict], int]:
    out: list[dict] = []
    spans = _spans_for_text(text, cfg)
    starts = _line_starts(text)
    pos = 0
    length = len(old)
    while True:
        idx = text.find(old, pos)
        if idx < 0:
            break
        end = idx + length
        hits = [sp for sp in spans if sp["start"] < end and idx < sp["end"]]
        kind = None
        reason = None
        if hits:
            best = sorted(hits, key=lambda sp: (KIND_PRIORITY[sp["kind"]], -(sp["end"] - sp["start"])))[0]
            kind = best["kind"]
            reason = _reason_of(kind, best.get("detail", ""), best.get("why", ""))
        elif (idx > 0 and text[idx - 1] in WORD_CHARS) or (end < len(text) and text[end] in WORD_CHARS):
            kind = "identifier"
            reason = _reason_of(kind, "", "")
        li = bisect.bisect_right(starts, idx) - 1
        li2 = bisect.bisect_right(starts, end - 1) - 1
        line_start = starts[li]
        lf = text.find("\n", idx)
        line_end = len(text) if lf < 0 else lf
        occ = {
            "id": "occ_%04d" % occ_no,
            "path": rel,
            "pointer": "/text",
            "range": {
                "line": li + 1, "column": idx - line_start + 1,
                "end_line": li2 + 1, "end_column": end - starts[li2] + 1,
                "start": idx, "end": end,
            },
            "context": _context(text, idx, end, line_start, line_end),
            "before": old, "after": new,
            "classification": "protected" if kind else "replaceable",
        }
        if kind:
            occ["protected_kind"] = kind
            occ["reason"] = reason
        out.append(occ)
        occ_no += 1
        pos = end
    return out, occ_no


def _check_term_args(old: Any, new: Any) -> None:
    for name, v in (("old_term", old), ("new_term", new)):
        if not isinstance(v, str) or not v.strip():
            _err("NF-TCP-001", name + " 必须是非空字符串")
        if len(v) > MAX_TERM:
            _err("NF-TCP-001", name + " 过长（最多 " + str(MAX_TERM) + " 字符）")
        if any(ch in v for ch in "\r\n\x00"):
            _err("NF-TCP-001", name + " 必须是单行文本（不允许换行/NUL）")
    if old == new:
        _err("NF-TCP-001", "old_term 与 new_term 相同（" + repr(old) + "），无需替换；本次零写")


def _compute_plan(docs: dict[str, bytes], prot_raw: bytes, cfg: dict, old_term: str, new_term: str) -> dict:
    occs: list[dict] = []
    occ_no = 1
    for rel in sorted(docs):
        try:
            text = docs[rel].decode("utf-8")
        except UnicodeDecodeError:
            _err("NF-TCP-001", "文档不是合法 UTF-8：" + rel, path=rel)
        found, occ_no = _scan_doc(rel, text, old_term, new_term, cfg, occ_no)
        occs.extend(found)
    by_kind: dict[str, int] = {}
    for o in occs:
        if o["classification"] == "protected":
            k = o["protected_kind"]
            by_kind[k] = by_kind.get(k, 0) + 1
    protected = [o["id"] for o in occs if o["classification"] == "protected"]
    inputs = {
        "docs": [{"path": rel, "sha256": sha256_hex(docs[rel]), "bytes": len(docs[rel])} for rel in sorted(docs)],
        "protection": {"path": PROTECTION_FILE, "sha256": sha256_hex(prot_raw), "bytes": len(prot_raw)},
    }
    plan = {
        "schema": PLAN_SCHEMA,
        "id": "",
        "old_term": old_term,
        "new_term": new_term,
        "root_digest": _root_digest(docs, prot_raw),
        "inputs": inputs,
        "occurrences": occs,
        "protected": protected,
        "summary": {
            "docs": len(docs),
            "occurrences": len(occs),
            "replaceable": len(occs) - len(protected),
            "protected": len(protected),
            "protected_by_kind": {k: by_kind[k] for k in sorted(by_kind)},
        },
        "plan_digest": "",
    }
    plan["id"] = "tcp_" + digest({k: v for k, v in plan.items() if k not in ("id", "plan_digest")})[:16]
    plan["plan_digest"] = digest({k: v for k, v in plan.items() if k != "plan_digest"})
    return plan


def preview(root: Any, old_term: Any, new_term: Any) -> dict:
    """只读零写：扫描当前 term-docs 并生成 nf-term-change-plan/1。"""
    _check_term_args(old_term, new_term)
    docs, prot_raw, cfg = _load_inputs(root)
    return _compute_plan(docs, prot_raw, cfg, old_term, new_term)


# --------------------------------------------------------------------------- plan shape / integrity
def _check_plan_shape(plan: Any) -> None:
    _need(isinstance(plan, dict) and set(plan) == PLAN_KEYS, "计划字段集合不符")
    _need(plan.get("schema") == PLAN_SCHEMA, "计划 schema 不符")
    _need(isinstance(plan.get("id"), str) and PLAN_ID_RE.fullmatch(plan["id"]), "计划 id 非法")
    for k in ("old_term", "new_term"):
        v = plan.get(k)
        _need(isinstance(v, str) and 1 <= len(v) <= MAX_TERM and v.strip() and not any(ch in v for ch in "\r\n\x00"), "计划 " + k + " 非法")
    _need(plan["old_term"] != plan["new_term"], "计划 old_term == new_term")
    _need(_hex64(plan.get("root_digest")), "计划 root_digest 非法")
    inputs = plan.get("inputs")
    _need(isinstance(inputs, dict) and set(inputs) == INPUTS_KEYS, "计划 inputs 字段不符")
    docs = inputs.get("docs")
    _need(isinstance(docs, list) and len(docs) >= 1, "计划 inputs.docs 必须非空")
    docpaths: list[str] = []
    for d in docs:
        _need(isinstance(d, dict) and set(d) == INPUT_DOC_KEYS, "inputs.docs 元素字段不符")
        _need(_valid_doc_path(d.get("path")), "inputs.docs.path 非法")
        _need(_hex64(d.get("sha256")), "inputs.docs.sha256 非法")
        _need(_is_int(d.get("bytes")) and d["bytes"] >= 0, "inputs.docs.bytes 非法")
        docpaths.append(d["path"])
    _need(docpaths == sorted(docpaths) and len(set(docpaths)) == len(docpaths), "inputs.docs 未排序或有重复")
    prot = inputs.get("protection")
    _need(isinstance(prot, dict) and set(prot) == INPUT_PROT_KEYS, "inputs.protection 字段不符")
    _need(prot.get("path") == PROTECTION_FILE, "inputs.protection.path 必须为 term-protection.json")
    _need(_hex64(prot.get("sha256")) and _is_int(prot.get("bytes")) and prot["bytes"] >= 0, "inputs.protection 摘要非法")
    occs = plan.get("occurrences")
    _need(isinstance(occs, list), "occurrences 非数组")
    prot_ids: list[str] = []
    kindcounts: dict[str, int] = {}
    for i, o in enumerate(occs):
        _need(isinstance(o, dict), "occurrence 非对象")
        cls = o.get("classification")
        _need(cls in ("replaceable", "protected"), "occurrence.classification 非法")
        keys = set(o)
        if cls == "protected":
            _need(keys == OCC_BASE_KEYS | OCC_PROT_KEYS, "protected occurrence 字段集合不符")
            _need(o.get("protected_kind") in PROTECTED_KINDS, "protected_kind 非法")
            _need(isinstance(o.get("reason"), str) and 1 <= len(o["reason"]) <= 500, "protected reason 非法")
            kind = o["protected_kind"]
            kindcounts[kind] = kindcounts.get(kind, 0) + 1
            prot_ids.append(o.get("id"))
        else:
            _need(keys == OCC_BASE_KEYS, "replaceable occurrence 字段集合不符")
        _need(o.get("id") == "occ_%04d" % (i + 1), "occurrence id 未按顺序派生")
        _need(o.get("path") in docpaths, "occurrence.path 不在 inputs.docs")
        _need(o.get("pointer") == "/text", "occurrence.pointer 必须为 /text")
        rng = o.get("range")
        _need(isinstance(rng, dict) and set(rng) == RANGE_KEYS, "occurrence.range 字段不符")
        for k in RANGE_KEYS:
            _need(_is_int(rng.get(k)), "range." + k + " 非整数")
        _need(0 <= rng["start"] < rng["end"] and rng["line"] >= 1 and rng["column"] >= 1
              and rng["end_line"] >= rng["line"] and rng["end_column"] >= 1, "occurrence.range 取值非法")
        _need(o.get("before") == plan["old_term"], "occurrence.before 必须等于 old_term")
        _need(o.get("after") == plan["new_term"], "occurrence.after 必须等于 new_term")
        _need(isinstance(o.get("context"), str) and plan["old_term"] in o["context"], "occurrence.context 非法")
    _need(plan.get("protected") == prot_ids, "protected 列表与 occurrences 不一致")
    summary = plan.get("summary")
    _need(isinstance(summary, dict) and set(summary) == SUMMARY_KEYS, "summary 字段不符")
    _need(summary.get("docs") == len(docpaths) and summary.get("occurrences") == len(occs), "summary 计数不符")
    _need(summary.get("replaceable") == len(occs) - len(prot_ids) and summary.get("protected") == len(prot_ids), "summary 计数不符")
    pbk = summary.get("protected_by_kind")
    _need(isinstance(pbk, dict) and all(k in PROTECTED_KINDS and _is_int(v) and v >= 0 for k, v in pbk.items()),
          "summary.protected_by_kind 非法")
    _need(pbk == {k: kindcounts[k] for k in sorted(kindcounts)}, "summary.protected_by_kind 与 occurrences 不一致")
    _need(_hex64(plan.get("plan_digest")), "plan_digest 非法")


def _check_plan_digest(plan: dict) -> None:
    _need(digest({k: v for k, v in plan.items() if k != "plan_digest"}) == plan["plan_digest"], "plan_digest 复算不符")
    _need("tcp_" + digest({k: v for k, v in plan.items() if k not in ("id", "plan_digest")})[:16] == plan["id"], "计划 id 派生不符")


def _validate_plan(plan: Any) -> None:
    _check_plan_shape(plan)
    _check_plan_digest(plan)


# --------------------------------------------------------------------------- receipt / undo shapes
def _decode_b64(s: Any, msg: str) -> bytes:
    _need(isinstance(s, str), msg)
    try:
        return base64.b64decode(s.encode("ascii"), validate=True)
    except (binascii.Error, ValueError, UnicodeEncodeError):
        _tamper(msg)


def _pre_bytes(pre: Any) -> tuple[dict[str, bytes], bytes]:
    _need(isinstance(pre, dict) and set(pre) == PRE_KEYS, "pre_state 字段集合不符")
    _need(_hex64(pre.get("root_digest")), "pre_state.root_digest 非法")
    docs = pre.get("docs")
    _need(isinstance(docs, list) and len(docs) >= 1, "pre_state.docs 必须非空")
    out: dict[str, bytes] = {}
    for d in docs:
        _need(isinstance(d, dict) and set(d) == PRE_DOC_KEYS, "pre_state.docs 元素字段不符")
        p = d.get("path")
        _need(_valid_doc_path(p) and p not in out, "pre_state.docs.path 非法或重复")
        b = _decode_b64(d.get("content_b64"), "pre_state " + str(p) + " content_b64 非法")
        _need(_is_int(d.get("bytes")) and d["bytes"] == len(b), "pre_state " + str(p) + " bytes 不符")
        _need(_hex64(d.get("sha256")) and d["sha256"] == sha256_hex(b), "pre_state " + str(p) + " sha256 不符")
        out[p] = b
    _need(list(out) == sorted(out), "pre_state.docs 未排序")
    prot = pre.get("protection")
    _need(isinstance(prot, dict) and set(prot) == PRE_PROT_KEYS, "pre_state.protection 字段不符")
    _need(prot.get("path") == PROTECTION_FILE, "pre_state.protection.path 必须为 term-protection.json")
    pb = _decode_b64(prot.get("content_b64"), "pre_state protection content_b64 非法")
    _need(_is_int(prot.get("bytes")) and prot["bytes"] == len(pb), "pre_state protection bytes 不符")
    _need(_hex64(prot.get("sha256")) and prot["sha256"] == sha256_hex(pb), "pre_state protection sha256 不符")
    try:
        cfg = json.loads(pb.decode("utf-8"))
    except Exception:  # noqa: BLE001
        _tamper("pre_state 保护配置不是合法 UTF-8 JSON")
    try:
        _check_protection(cfg)
    except AppError:
        _tamper("pre_state 保护配置结构非法")
    _need(_root_digest(out, pb) == pre["root_digest"], "pre_state.root_digest 复算不符")
    return out, pb


def _check_post_shape(post: Any) -> None:
    _need(isinstance(post, dict) and set(post) == POST_KEYS, "post_state 字段不符")
    _need(_hex64(post.get("root_digest")), "post_state.root_digest 非法")
    docs = post.get("docs")
    _need(isinstance(docs, list) and len(docs) >= 1, "post_state.docs 必须非空")
    paths: list[str] = []
    for d in docs:
        _need(isinstance(d, dict) and set(d) == POST_DOC_KEYS, "post_state.docs 元素字段不符")
        _need(_valid_doc_path(d.get("path")), "post_state.docs.path 非法")
        _need(_hex64(d.get("sha256")) and _is_int(d.get("bytes")) and d["bytes"] >= 0, "post_state.docs 摘要非法")
        paths.append(d["path"])
    _need(paths == sorted(paths) and len(set(paths)) == len(paths), "post_state.docs 未排序或有重复")


def _check_receipt_shape(rec: Any) -> None:
    _need(isinstance(rec, dict) and set(rec) == RECEIPT_KEYS, "receipt 字段集合不符")
    _need(rec.get("schema") == RECEIPT_SCHEMA, "receipt schema 不符")
    _need(isinstance(rec.get("id"), str) and RECEIPT_ID_RE.fullmatch(rec["id"]), "receipt id 非法")
    _need(isinstance(rec.get("plan_id"), str) and PLAN_ID_RE.fullmatch(rec["plan_id"]), "receipt.plan_id 非法")
    _need(_hex64(rec.get("plan_digest")) and _hex64(rec.get("root_digest")) and _hex64(rec.get("receipt_digest")), "receipt 摘要非法")
    for k in ("old_term", "new_term"):
        v = rec.get(k)
        _need(isinstance(v, str) and 1 <= len(v) <= MAX_TERM and v.strip() and not any(ch in v for ch in "\r\n\x00"), "receipt." + k + " 非法")
    _need(rec["old_term"] != rec["new_term"], "receipt old_term == new_term")
    _need(_valid_label(rec.get("by")), "receipt.by 非法")
    _need(_valid_reason(rec.get("reason")), "receipt.reason 非法")
    _need(_valid_at(rec.get("at")), "receipt.at 非法")
    for k in ("decisions", "applied", "kept", "changes"):
        _need(isinstance(rec.get(k), list), "receipt." + k + " 非数组")
    for d in rec["decisions"]:
        _need(isinstance(d, dict) and DECISION_KEYS <= set(d) <= DECISION_KEYS | DECISION_OPT_KEYS, "decision 字段不符")
        _need(isinstance(d.get("occurrence"), str) and OCC_ID_RE.fullmatch(d["occurrence"]), "decision.occurrence 非法")
        _need(_valid_doc_path(d.get("path")), "decision.path 非法")
        rng = d.get("range")
        _need(isinstance(rng, dict) and set(rng) == DECISION_RANGE_KEYS and _is_int(rng.get("start")) and _is_int(rng.get("end"))
              and 0 <= rng["start"] < rng["end"], "decision.range 非法")
        _need(d.get("classification") in ("replaceable", "protected"), "decision.classification 非法")
        _need(d.get("decision") in DECISIONS, "decision.decision 非法")
        _need(isinstance(d.get("applied"), bool), "decision.applied 非布尔")
        if "protected_kind" in d:
            _need(d["protected_kind"] in PROTECTED_KINDS, "decision.protected_kind 非法")
        if "reason" in d:
            _need(isinstance(d["reason"], str) and 1 <= len(d["reason"]) <= 500, "decision.reason 非法")
    for k in ("applied", "kept"):
        _need(all(isinstance(x, str) and OCC_ID_RE.fullmatch(x) for x in rec[k]), "receipt." + k + " 含非法 occurrence id")
    _need(len(set(rec["applied"])) == len(rec["applied"]) and not (set(rec["applied"]) & set(rec["kept"])), "applied/kept 重复或相交")
    for c in rec["changes"]:
        _need(isinstance(c, dict) and set(c) == CHANGE_KEYS, "changes 元素字段不符")
        _need(_valid_doc_path(c.get("path")), "changes.path 非法")
        _need(_hex64(c.get("before_sha256")) and _hex64(c.get("after_sha256")), "changes 摘要非法")
        _need(isinstance(c.get("replaced"), list) and len(c["replaced"]) > 0
              and all(isinstance(x, str) and OCC_ID_RE.fullmatch(x) for x in c["replaced"]), "changes.replaced 非法")
    _pre_bytes(rec.get("pre_state"))
    _check_post_shape(rec.get("post_state"))


def _check_receipt_digest(rec: dict) -> None:
    _need(digest({k: v for k, v in rec.items() if k != "receipt_digest"}) == rec["receipt_digest"], "receipt_digest 复算不符")
    _need("tcr_" + digest({k: v for k, v in rec.items() if k not in ("id", "receipt_digest")})[:16] == rec["id"], "receipt id 派生不符")


def _check_receipt_evidence(rec: dict) -> None:
    """按 pre_state + decisions 重算计划/后态/变化文件，任何不一致 → NF-TCP-004。"""
    pre_docs, pre_prot = _pre_bytes(rec["pre_state"])
    _need(rec["pre_state"]["root_digest"] == rec["root_digest"], "receipt.root_digest 与 pre_state 不符")
    cfg = json.loads(pre_prot.decode("utf-8"))
    plan = _compute_plan(pre_docs, pre_prot, cfg, rec["old_term"], rec["new_term"])
    _need(plan["plan_digest"] == rec["plan_digest"] and plan["id"] == rec["plan_id"], "按 pre_state 重算计划与 receipt 不符")
    decs = rec["decisions"]
    _need([d.get("occurrence") for d in decs] == [o["id"] for o in plan["occurrences"]], "decisions 未按 occurrences 逐一覆盖")
    applied_ids: list[str] = []
    kept_ids: list[str] = []
    apply_by_path: dict[str, list[tuple[int, int, str]]] = {}
    for d, o in zip(decs, plan["occurrences"]):
        _need(d.get("path") == o["path"] and d.get("classification") == o["classification"], "decision 与计划 occurrence 不一致：" + o["id"])
        _need(d.get("range") == {"start": o["range"]["start"], "end": o["range"]["end"]}, "decision.range 与计划不一致：" + o["id"])
        _need(d.get("applied") is (d["decision"] == "replace"), "decision.applied 与 decision 不符：" + o["id"])
        if o["classification"] == "protected":
            _need(d.get("decision") == "keep", "protected 项被标记 replace：" + o["id"])
            _need(d.get("protected_kind") == o["protected_kind"] and d.get("reason") == o["reason"], "protected decision 证据不符：" + o["id"])
        else:
            _need("protected_kind" not in d, "replaceable decision 不应含 protected_kind：" + o["id"])
            if d["decision"] == "keep":
                _need("reason" in d, "keep decision 缺 reason：" + o["id"])
            else:
                _need("reason" not in d, "replace decision 不应含 reason：" + o["id"])
                applied_ids.append(o["id"])
                apply_by_path.setdefault(o["path"], []).append((o["range"]["start"], o["range"]["end"], o["id"]))
        if d["decision"] == "keep":
            kept_ids.append(o["id"])
    _need(rec["applied"] == applied_ids and rec["kept"] == kept_ids, "applied/kept 列表与 decisions 不一致")
    post_docs: dict[str, bytes] = {}
    for rel in sorted(pre_docs):
        text = pre_docs[rel].decode("utf-8")
        for s, e, oid in sorted(apply_by_path.get(rel, []), key=lambda t: t[0], reverse=True):
            _need(text[s:e] == rec["old_term"], "decision range 与 pre_state 原文不符：" + oid)
            text = text[:s] + rec["new_term"] + text[e:]
        post_docs[rel] = text.encode("utf-8")
    post = rec["post_state"]
    _check_post_shape(post)
    _need([d["path"] for d in post["docs"]] == sorted(post_docs), "post_state.docs 与 pre_state 文件集不符")
    for d in post["docs"]:
        rel = d["path"]
        _need(d["sha256"] == sha256_hex(post_docs[rel]) and d["bytes"] == len(post_docs[rel]), "post_state 与按 decisions 重算结果不符：" + rel)
    _need(post["root_digest"] == _root_digest(post_docs, pre_prot), "post_state.root_digest 复算不符")
    changes = rec["changes"]
    changed_paths = sorted(p for p in pre_docs if pre_docs[p] != post_docs[p])
    _need([c.get("path") for c in changes] == changed_paths, "changes 与重算有变化的文件不一致")
    for c in changes:
        p = c["path"]
        _need(c["before_sha256"] == sha256_hex(pre_docs[p]) and c["after_sha256"] == sha256_hex(post_docs[p]), "changes 摘要不符：" + str(p))
        _need(c["replaced"] == [oid for s, e, oid in sorted(apply_by_path.get(p, []))], "changes.replaced 与 decisions 不一致：" + str(p))


def _check_undo_shape(undo: Any) -> None:
    _need(isinstance(undo, dict) and set(undo) == UNDO_KEYS, "undo 字段集合不符")
    _need(undo.get("schema") == UNDO_SCHEMA, "undo schema 不符")
    _need(isinstance(undo.get("id"), str) and UNDO_ID_RE.fullmatch(undo["id"]), "undo id 非法")
    _need(isinstance(undo.get("receipt_id"), str) and RECEIPT_ID_RE.fullmatch(undo["receipt_id"]), "undo.receipt_id 非法")
    _need(isinstance(undo.get("plan_id"), str) and PLAN_ID_RE.fullmatch(undo["plan_id"]), "undo.plan_id 非法")
    for k in ("receipt_digest", "plan_digest", "restored_root_digest", "undo_digest"):
        _need(_hex64(undo.get(k)), "undo." + k + " 非法")
    _need(_valid_label(undo.get("by")), "undo.by 非法")
    _need(_valid_reason(undo.get("reason")), "undo.reason 非法")
    _need(_valid_at(undo.get("at")), "undo.at 非法")


def _check_undo_digest(undo: dict) -> None:
    _need(digest({k: v for k, v in undo.items() if k != "undo_digest"}) == undo["undo_digest"], "undo_digest 复算不符")
    _need("tcu_" + digest({k: v for k, v in undo.items() if k not in ("id", "undo_digest")})[:16] == undo["id"], "undo id 派生不符")


# --------------------------------------------------------------------------- storage / artifact loading
def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _write_new(path: Path, data: bytes) -> None:
    if path.exists():
        try:
            cur = path.read_bytes()
        except OSError as exc:
            _err("NF-TCP-004", "存档读取失败：" + str(exc))
        if cur == data:
            return
        _tamper("存档已存在且内容不同：" + path.name)
    _atomic_write(path, data)


def _archive_bytes(obj: Any) -> bytes:
    return canonical_bytes(obj) + b"\n"


def _load_stored_json(path: Path, what: str) -> Any:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-TCP-002", what + " 不存在或无法读取：" + path.name + "（" + str(exc) + "）")
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        _tamper(what + " 不是合法 UTF-8 JSON：" + path.name + "（" + str(exc) + "）")


def _kind_of(target: Any) -> tuple[str, str]:
    if not isinstance(target, str) or not target.strip():
        _err("NF-TCP-001", "缺少计划/回执/撤销 id")
    t = target.strip()
    for d in (PLANS_DIR, RECEIPTS_DIR, UNDOS_DIR):
        if t.startswith(d + "/") and t.endswith(".json") and "/" not in t[len(d) + 1:]:
            t = t[len(d) + 1:-5]
    if PLAN_ID_RE.fullmatch(t):
        return "plan", t
    if RECEIPT_ID_RE.fullmatch(t):
        return "receipt", t
    if UNDO_ID_RE.fullmatch(t):
        return "undo", t
    _err("NF-TCP-001", "无法识别的 id（需要 tcp_/tcr_/tcu_ 前缀的 16 位 hex）：" + repr(target))


def _validate_receipt_obj(rec: Any) -> None:
    _check_receipt_shape(rec)
    _check_receipt_digest(rec)
    _check_receipt_evidence(rec)


def _validate_undo_obj(undo: Any) -> None:
    _check_undo_shape(undo)
    _check_undo_digest(undo)


def _load_plan_by_id(root: Any, plan_id: str) -> tuple[dict, Path]:
    path = Path(root) / PLANS_DIR / (plan_id + ".json")
    if not path.is_file():
        _err("NF-TCP-002", "计划存档不存在：" + plan_id)
    plan = _load_stored_json(path, "计划")
    _validate_plan(plan)
    _need(plan["id"] == plan_id, "计划存档文件名与 id 不符")
    return plan, path


def _load_receipt_by_id(root: Any, receipt_id: str) -> tuple[dict, Path]:
    path = Path(root) / RECEIPTS_DIR / (receipt_id + ".json")
    if not path.is_file():
        _err("NF-TCP-002", "回执存档不存在：" + receipt_id)
    rec = _load_stored_json(path, "回执")
    _validate_receipt_obj(rec)
    _need(rec["id"] == receipt_id, "回执存档文件名与 id 不符")
    return rec, path


def _find_receipt_for_plan(root: Any, plan_id: str) -> Path | None:
    d = Path(root) / RECEIPTS_DIR
    if not d.is_dir():
        return None
    for p in sorted(d.glob("*.json")):
        try:
            obj = json.loads(p.read_bytes().decode("utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if isinstance(obj, dict) and obj.get("plan_id") == plan_id:
            return p
    return None


def _receipts_for_plan(root: Any, plan_id: str) -> list[dict]:
    d = Path(root) / RECEIPTS_DIR
    out: list[dict] = []
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        try:
            obj = json.loads(p.read_bytes().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            _tamper("回执存档不是合法 UTF-8 JSON：" + p.name + "（" + str(exc) + "）")
        if not isinstance(obj, dict):
            _tamper("回执存档非对象：" + p.name)
        if obj.get("plan_id") != plan_id:
            continue
        _validate_receipt_obj(obj)
        _need(obj.get("id") == p.stem, "回执存档文件名与 id 不符：" + p.name)
        out.append(obj)
    return out


def _undo_for_receipt(root: Any, receipt_id: str) -> dict | None:
    path = Path(root) / UNDOS_DIR / (receipt_id + ".json")
    if not path.is_file():
        return None
    undo = _load_stored_json(path, "撤销记录")
    _validate_undo_obj(undo)
    _need(undo["receipt_id"] == receipt_id, "撤销记录文件名与 receipt_id 不符")
    return undo


def _find_undo_by_id(root: Any, undo_id: str) -> tuple[dict | None, Path | None]:
    d = Path(root) / UNDOS_DIR
    if not d.is_dir():
        return None, None
    for p in sorted(d.glob("*.json")):
        try:
            obj = json.loads(p.read_bytes().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            _tamper("撤销记录不是合法 UTF-8 JSON：" + p.name + "（" + str(exc) + "）")
        if isinstance(obj, dict) and obj.get("id") == undo_id:
            _validate_undo_obj(obj)
            _need(obj.get("receipt_id") == p.stem, "撤销记录文件名与 receipt_id 不符：" + p.name)
            return obj, p
    return None, None


def _receipt_state(rec: dict, undo: dict | None, cur_root: str | None) -> str:
    if cur_root is None:
        return "stale"
    if undo is not None:
        return "undone" if cur_root == rec["pre_state"]["root_digest"] else "stale"
    return "applied" if cur_root == rec["post_state"]["root_digest"] else "stale"


# --------------------------------------------------------------------------- apply
def _post_docs(pre_docs: dict[str, bytes], plan: dict, chosen: dict[str, str]) -> dict[str, bytes]:
    edits_by_path: dict[str, list[tuple[int, int, str]]] = {}
    for o in plan["occurrences"]:
        if o["classification"] == "replaceable" and chosen[o["id"]] == "replace":
            edits_by_path.setdefault(o["path"], []).append((o["range"]["start"], o["range"]["end"], o["id"]))
    post: dict[str, bytes] = {}
    for rel in sorted(pre_docs):
        text = pre_docs[rel].decode("utf-8")
        for s, e, oid in sorted(edits_by_path.get(rel, []), key=lambda t: t[0], reverse=True):
            if text[s:e] != plan["old_term"]:
                _tamper("计划 range 与当前原文不符：" + oid)
            text = text[:s] + plan["new_term"] + text[e:]
        post[rel] = text.encode("utf-8")
    return post


def apply(root: Any, plan: Any = None, *, old: Any = None, new: Any = None, decisions: Any = None,
          confirm: bool = False, by: Any = None, at: Any = None, reason: Any = None,
          expect_plan_digest: Any = None) -> dict:
    """逐处 decisions 批量替换：仅 replaceable 且选择 replace 的项写入；写 receipt/pre_state。"""
    if not confirm:
        _err("NF-TCP-003", "apply 必须显式带 --confirm（确认已逐处审核 decisions 并允许批量替换）；本次零写")
    if by is None or by == "":
        _err("NF-TCP-003", "apply 必须显式给出具名 --by（谁批准本次术语替换）；本次零写")
    if not _valid_label(by):
        _err("NF-TCP-001", "--by 非法（1.." + str(MAX_LABEL) + " 字符、首尾无空白、无控制符），实际 " + repr(by), path="$.by")
    if reason is None or reason == "":
        _err("NF-TCP-003", "apply 必须显式给出非空 --reason（本次术语替换的理由）；本次零写")
    if not _valid_reason(reason):
        _err("NF-TCP-001", "--reason 非法（1.." + str(MAX_REASON) + " 字符、首尾无空白、无控制符），实际 " + repr(reason), path="$.reason")
    at_s = _at_arg(at)
    if expect_plan_digest is not None and not _hex64(expect_plan_digest):
        _err("NF-TCP-001", "--expect-plan-digest 必须是 64 位小写 hex")
    root = Path(root)
    if plan is not None:
        if old is not None or new is not None:
            _err("NF-TCP-001", "不能同时给 --plan 与 --old/--new")
        _validate_plan(plan)
        if expect_plan_digest is not None and plan["plan_digest"] != expect_plan_digest:
            _err("NF-TCP-005", "计划摘要与 --expect-plan-digest 不符（stale）：实际 " + plan["plan_digest"] + "；本次零写")
        plan_obj = plan
    else:
        if old is None or new is None:
            _err("NF-TCP-001", "apply 需要 --plan <JSON|FILE|-> 或同时给 --old 与 --new")
        _check_term_args(old, new)
        d0, p0, c0 = _load_inputs(root)
        plan_obj = _compute_plan(d0, p0, c0, old, new)
        if expect_plan_digest is not None and plan_obj["plan_digest"] != expect_plan_digest:
            _err("NF-TCP-005", "按当前文档重算的计划摘要与 --expect-plan-digest 不符（stale）；本次零写")
    prior = _find_receipt_for_plan(root, plan_obj["id"])
    if prior is not None:
        _err("NF-TCP-003", "该计划已应用过（回执 " + prior.stem + "）；拒绝重复 apply，请重新 preview 生成新计划或先 undo；本次零写")
    docs, prot_raw, cfg = _load_inputs(root)
    cur_root = _root_digest(docs, prot_raw)
    if cur_root != plan_obj["root_digest"]:
        _err("NF-TCP-005", "计划已过期（stale）：root_digest 与当前 term-docs/term-protection.json 不符（preview 后文档或保护配置已变化）；请重新 preview；本次零写")
    rederived = _compute_plan(docs, prot_raw, cfg, plan_obj["old_term"], plan_obj["new_term"])
    if rederived["plan_digest"] != plan_obj["plan_digest"] or rederived["id"] != plan_obj["id"]:
        _tamper("计划内容与当前文档重算结果不一致（伪造/篡改 occurrence 或摘要）")
    occs = plan_obj["occurrences"]
    occ_ids = [o["id"] for o in occs]
    protected_set = set(plan_obj["protected"])
    if decisions is None:
        _err("NF-TCP-003", "apply 缺少逐处 decisions（JSON 对象 {occurrence_id: replace|keep}）；本次零写")
    if not isinstance(decisions, dict):
        _err("NF-TCP-003", "decisions 必须是 JSON 对象 {occurrence_id: replace|keep}；本次零写")
    bad_keys = [k for k in decisions if not isinstance(k, str) or k not in occ_ids]
    if bad_keys:
        _err("NF-TCP-003", "decisions 含未知 occurrence id：" + ", ".join(str(k) for k in bad_keys[:6]) + "；本次零写")
    kind_by_id = {o["id"]: o.get("protected_kind", "") for o in occs}
    for k, v in decisions.items():
        if v not in DECISIONS:
            _err("NF-TCP-003", "decisions[" + k + "] 必须为 replace 或 keep，实际 " + repr(v) + "；本次零写")
        if k in protected_set and v == "replace":
            _err("NF-TCP-003", "decisions[" + k + "] 试图替换 protected 项（" + kind_by_id[k] + "）：受保护项绝不可改，请改 keep 或省略该键；本次零写")
    missing = [o["id"] for o in occs if o["classification"] == "replaceable" and o["id"] not in decisions]
    if missing:
        _err("NF-TCP-003", "decisions 缺少 replaceable 项的逐处决定：" + ", ".join(missing[:8])
             + (" 等共 " + str(len(missing)) + " 处" if len(missing) > 8 else "") + "；本次零写")
    if plan_obj["summary"]["replaceable"] == 0:
        _err("NF-TCP-003", "该计划没有可替换的 replaceable 项（全部 protected 或无命中），无需 apply；本次零写")
    chosen: dict[str, str] = {}
    for o in occs:
        chosen[o["id"]] = "keep" if o["classification"] == "protected" else decisions[o["id"]]
    rows: list[dict] = []
    applied_ids: list[str] = []
    kept_ids: list[str] = []
    for o in occs:
        dec = chosen[o["id"]]
        row = {"occurrence": o["id"], "path": o["path"], "range": {"start": o["range"]["start"], "end": o["range"]["end"]},
               "classification": o["classification"], "decision": dec, "applied": dec == "replace"}
        if o["classification"] == "protected":
            row["protected_kind"] = o["protected_kind"]
            row["reason"] = o["reason"]
        elif dec == "keep":
            row["reason"] = "user: keep"
        rows.append(row)
        if dec == "replace":
            applied_ids.append(o["id"])
        else:
            kept_ids.append(o["id"])
    post_docs = _post_docs(docs, plan_obj, chosen)
    pre_state = {
        "root_digest": cur_root,
        "docs": [{"path": rel, "sha256": sha256_hex(docs[rel]), "bytes": len(docs[rel]),
                  "content_b64": base64.b64encode(docs[rel]).decode("ascii")} for rel in sorted(docs)],
        "protection": {"path": PROTECTION_FILE, "sha256": sha256_hex(prot_raw), "bytes": len(prot_raw),
                       "content_b64": base64.b64encode(prot_raw).decode("ascii")},
    }
    post_state = {
        "root_digest": _root_digest(post_docs, prot_raw),
        "docs": [{"path": rel, "sha256": sha256_hex(post_docs[rel]), "bytes": len(post_docs[rel])} for rel in sorted(post_docs)],
    }
    apply_by_path: dict[str, list[str]] = {}
    for o in occs:
        if chosen[o["id"]] == "replace":
            apply_by_path.setdefault(o["path"], []).append(o["id"])
    changes: list[dict] = []
    for rel in sorted(post_docs):
        if docs[rel] == post_docs[rel]:
            continue
        changes.append({"path": rel, "before_sha256": sha256_hex(docs[rel]), "after_sha256": sha256_hex(post_docs[rel]),
                        "replaced": apply_by_path.get(rel, [])})
    rec = {
        "schema": RECEIPT_SCHEMA, "id": "", "plan_id": plan_obj["id"], "plan_digest": plan_obj["plan_digest"],
        "old_term": plan_obj["old_term"], "new_term": plan_obj["new_term"], "root_digest": cur_root,
        "decisions": rows, "applied": applied_ids, "kept": kept_ids, "changes": changes,
        "pre_state": pre_state, "post_state": post_state,
        "by": by, "at": at_s, "reason": reason, "receipt_digest": "",
    }
    rec["id"] = "tcr_" + digest({k: v for k, v in rec.items() if k not in ("id", "receipt_digest")})[:16]
    rec["receipt_digest"] = digest({k: v for k, v in rec.items() if k != "receipt_digest"})
    _validate_receipt_obj(rec)  # 自检：写前确认 receipt 结构/摘要/证据自洽
    plan_path = root / PLANS_DIR / (plan_obj["id"] + ".json")
    receipt_path = root / RECEIPTS_DIR / (rec["id"] + ".json")
    _write_new(plan_path, _archive_bytes(plan_obj))
    for rel in sorted(post_docs):
        if post_docs[rel] != docs[rel]:
            _atomic_write(root / rel, post_docs[rel])
    _write_new(receipt_path, _archive_bytes(rec))
    result = {
        "schema": APPLY_SCHEMA, "applied": True,
        "plan_id": plan_obj["id"], "plan_digest": plan_obj["plan_digest"],
        "receipt_id": rec["id"], "receipt_digest": rec["receipt_digest"],
        "plan_path": PLANS_DIR + "/" + plan_obj["id"] + ".json",
        "receipt_path": RECEIPTS_DIR + "/" + rec["id"] + ".json",
        "changes": [{"path": c["path"], "before_sha256": c["before_sha256"], "after_sha256": c["after_sha256"],
                     "replaced": len(c["replaced"])} for c in changes],
        "summary": {"occurrences": len(occs), "replaced": len(applied_ids), "kept": len(kept_ids),
                    "protected": len(protected_set), "files_changed": len(changes)},
        "post_root_digest": post_state["root_digest"], "apply_digest": "",
    }
    result["apply_digest"] = digest({k: v for k, v in result.items() if k != "apply_digest"})
    return result


# --------------------------------------------------------------------------- undo
def undo(root: Any, target: Any, *, confirm: bool = False, by: Any = None, at: Any = None, reason: Any = None) -> dict:
    """撤销一次 apply：当前字节必须仍等于 receipt.post_state；精确恢复 pre_state 全部文件字节。"""
    if not confirm:
        _err("NF-TCP-003", "undo 必须显式带 --confirm（确认恢复 receipt.pre_state 记录的字节）；本次零写")
    kind, rid = _kind_of(target)
    if kind != "receipt":
        _err("NF-TCP-001", "undo 需要回执 id（tcr_...），实际 " + repr(target))
    by_s = "user" if by is None or by == "" else by
    if not _valid_label(by_s):
        _err("NF-TCP-001", "--by 非法（1.." + str(MAX_LABEL) + " 字符、首尾无空白、无控制符），实际 " + repr(by), path="$.by")
    at_s = _at_arg(at)
    reason_s = ("undo " + rid) if reason is None or reason == "" else reason
    if not _valid_reason(reason_s):
        _err("NF-TCP-001", "--reason 非法（1.." + str(MAX_REASON) + " 字符、首尾无空白、无控制符），实际 " + repr(reason), path="$.reason")
    root = Path(root)
    rec, _rp = _load_receipt_by_id(root, rid)
    plan, _pp = _load_plan_by_id(root, rec["plan_id"])
    _need(plan["plan_digest"] == rec["plan_digest"] and plan["id"] == rec["plan_id"], "回执与计划存档摘要不符")
    undo_path = root / UNDOS_DIR / (rid + ".json")
    if undo_path.is_file():
        _err("NF-TCP-003", "该回执已撤销过（" + UNDOS_DIR + "/" + rid + ".json 已存在）；拒绝重复 undo；本次零写")
    cur_root, docs, _prot_raw, _cfg = _current_opt(root)
    if cur_root is None:
        _err("NF-TCP-002", "撤销需要现有 term-docs/ 与 term-protection.json；本次零写")
    if cur_root != rec["post_state"]["root_digest"]:
        _err("NF-TCP-005", "撤销已过期（stale）：当前 term-docs/保护配置摘要与 receipt.post_state 不符（apply 后又被修改）；拒绝 undo 以免覆盖后来改动；本次零写")
    pre_docs, pre_prot = _pre_bytes(rec["pre_state"])
    _need(_root_digest(pre_docs, pre_prot) == rec["root_digest"], "回执 pre_state.root_digest 与 root_digest 不符")
    _need(sorted(pre_docs) == sorted(docs), "回执 pre_state 文件集与当前不一致")
    for rel in sorted(pre_docs):
        if docs[rel] != pre_docs[rel]:
            _atomic_write(root / rel, pre_docs[rel])
    undo_rec = {
        "schema": UNDO_SCHEMA, "id": "", "receipt_id": rid, "receipt_digest": rec["receipt_digest"],
        "plan_id": rec["plan_id"], "plan_digest": rec["plan_digest"],
        "restored_root_digest": rec["root_digest"], "by": by_s, "at": at_s, "reason": reason_s, "undo_digest": "",
    }
    undo_rec["id"] = "tcu_" + digest({k: v for k, v in undo_rec.items() if k not in ("id", "undo_digest")})[:16]
    undo_rec["undo_digest"] = digest({k: v for k, v in undo_rec.items() if k != "undo_digest"})
    _validate_undo_obj(undo_rec)
    _write_new(undo_path, _archive_bytes(undo_rec))
    result = {
        "schema": UNDO_RESULT_SCHEMA, "undone": True,
        "receipt_id": rid, "receipt_digest": rec["receipt_digest"],
        "undo_id": undo_rec["id"], "undo_digest": undo_rec["undo_digest"],
        "undo_path": UNDOS_DIR + "/" + rid + ".json",
        "restored_root_digest": rec["root_digest"],
        "files": [{"path": rel, "sha256": sha256_hex(pre_docs[rel]), "bytes": len(pre_docs[rel])} for rel in sorted(pre_docs)],
        "undo_result_digest": "",
    }
    result["undo_result_digest"] = digest({k: v for k, v in result.items() if k != "undo_result_digest"})
    return result


# --------------------------------------------------------------------------- show / list
def show(root: Any, target: Any) -> dict:
    root = Path(root)
    kind, tid = _kind_of(target)
    cur_root, _docs, _prot, _cfg = _current_opt(root)
    out: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "target": tid, "target_kind": kind, "status": "",
        "plan": None, "receipt": None, "undo": None,
        "current_root_digest": cur_root, "show_digest": "",
    }
    if kind == "plan":
        plan, _p = _load_plan_by_id(root, tid)
        receipts = _receipts_for_plan(root, tid)
        out["plan"] = plan
        if receipts:
            rec = receipts[-1]
            undo_rec = _undo_for_receipt(root, rec["id"])
            out["receipt"] = rec
            out["undo"] = undo_rec
            out["status"] = _receipt_state(rec, undo_rec, cur_root)
        else:
            out["status"] = "preview" if cur_root is not None and cur_root == plan["root_digest"] else "stale"
    elif kind == "receipt":
        rec, _p = _load_receipt_by_id(root, tid)
        plan, _pp = _load_plan_by_id(root, rec["plan_id"])
        _need(plan["plan_digest"] == rec["plan_digest"] and plan["id"] == rec["plan_id"], "回执与计划存档摘要不符")
        undo_rec = _undo_for_receipt(root, tid)
        out["plan"] = plan
        out["receipt"] = rec
        out["undo"] = undo_rec
        out["status"] = _receipt_state(rec, undo_rec, cur_root)
    else:
        undo_rec, _up = _find_undo_by_id(root, tid)
        if undo_rec is None:
            _err("NF-TCP-002", "撤销记录不存在：" + tid)
        rec, _p = _load_receipt_by_id(root, undo_rec["receipt_id"])
        plan, _pp = _load_plan_by_id(root, rec["plan_id"])
        _need(undo_rec["receipt_digest"] == rec["receipt_digest"] and undo_rec["plan_id"] == rec["plan_id"]
              and undo_rec["plan_digest"] == rec["plan_digest"], "undo 与 receipt/plan 绑定不符")
        _need(undo_rec["restored_root_digest"] == rec["pre_state"]["root_digest"], "undo.restored_root_digest 与 receipt.pre_state 不符")
        out["plan"] = plan
        out["receipt"] = rec
        out["undo"] = undo_rec
        out["status"] = "undone" if cur_root is not None and cur_root == undo_rec["restored_root_digest"] else "stale"
    out["show_digest"] = digest({k: v for k, v in out.items() if k != "show_digest"})
    return out


def list_all(root: Any) -> dict:
    root = Path(root)
    cur_root, _d, _p, _c = _current_opt(root)
    invalid: list[dict] = []

    def _load_dir(d: Path, kind: str, validator, id_field: str = "id") -> list[dict]:
        out: list[dict] = []
        if not d.is_dir():
            return out
        for p in sorted(d.glob("*.json")):
            try:
                obj = json.loads(p.read_bytes().decode("utf-8"))
                validator(obj)
                _need(isinstance(obj, dict) and obj.get(id_field) == p.stem, "文件名与 " + id_field + " 不符：" + p.name)
                out.append(obj)
            except AppError as exc:
                invalid.append({"kind": kind, "file": p.name, "message": str(exc.message)})
            except Exception as exc:  # noqa: BLE001
                invalid.append({"kind": kind, "file": p.name, "message": "坏 JSON：" + str(exc)})
        return out

    plans = _load_dir(root / PLANS_DIR, "plan", _validate_plan)
    receipts = _load_dir(root / RECEIPTS_DIR, "receipt", _validate_receipt_obj)
    undos = _load_dir(root / UNDOS_DIR, "undo", _validate_undo_obj, "receipt_id")
    plan_by_id = {p["id"]: p for p in plans}
    good_receipts: list[dict] = []
    for r in sorted(receipts, key=lambda x: x["id"]):
        p = plan_by_id.get(r["plan_id"])
        if p is None:
            invalid.append({"kind": "receipt", "file": r["id"] + ".json", "message": "引用的计划存档不存在：" + r["plan_id"]})
        elif p["plan_digest"] != r["plan_digest"]:
            invalid.append({"kind": "receipt", "file": r["id"] + ".json", "message": "回执与计划存档摘要不符"})
        else:
            good_receipts.append(r)
    receipt_by_id = {r["id"]: r for r in good_receipts}
    good_undos: list[dict] = []
    for u in sorted(undos, key=lambda x: x["id"]):
        r = receipt_by_id.get(u["receipt_id"])
        if r is None:
            invalid.append({"kind": "undo", "file": u["receipt_id"] + ".json", "message": "引用的回执存档不存在：" + u["receipt_id"]})
        elif u["receipt_digest"] != r["receipt_digest"] or u["plan_id"] != r["plan_id"] or u["plan_digest"] != r["plan_digest"]:
            invalid.append({"kind": "undo", "file": u["receipt_id"] + ".json", "message": "撤销记录与回执/计划绑定不符"})
        elif u["restored_root_digest"] != r["pre_state"]["root_digest"]:
            invalid.append({"kind": "undo", "file": u["receipt_id"] + ".json", "message": "撤销记录 restored_root_digest 与回执 pre_state 不符"})
        else:
            good_undos.append(u)
    undo_by_receipt = {u["receipt_id"]: u for u in good_undos}
    recs_by_plan: dict[str, list[dict]] = {}
    for r in good_receipts:
        recs_by_plan.setdefault(r["plan_id"], []).append(r)

    def _plan_status(p: dict) -> str:
        recs = recs_by_plan.get(p["id"], [])
        if recs:
            rec = recs[-1]
            return _receipt_state(rec, undo_by_receipt.get(rec["id"]), cur_root)
        return "preview" if cur_root is not None and cur_root == p["root_digest"] else "stale"

    plan_rows = [{"id": p["id"], "plan_digest": p["plan_digest"], "old_term": p["old_term"], "new_term": p["new_term"],
                  "occurrences": p["summary"]["occurrences"], "replaceable": p["summary"]["replaceable"],
                  "protected": p["summary"]["protected"], "status": _plan_status(p)} for p in sorted(plans, key=lambda x: x["id"])]
    receipt_rows = [{"id": r["id"], "receipt_digest": r["receipt_digest"], "plan_id": r["plan_id"], "old_term": r["old_term"],
                     "new_term": r["new_term"], "by": r["by"], "at": r["at"], "replaced": len(r["applied"]),
                     "kept": len(r["kept"]), "status": _receipt_state(r, undo_by_receipt.get(r["id"]), cur_root)}
                    for r in sorted(good_receipts, key=lambda x: x["id"])]
    undo_rows = [{"id": u["id"], "undo_digest": u["undo_digest"], "receipt_id": u["receipt_id"], "by": u["by"], "at": u["at"]}
                 for u in sorted(good_undos, key=lambda x: x["id"])]
    invalid.sort(key=lambda x: (x["kind"], x["file"]))
    out = {
        "schema": LIST_SCHEMA, "plans": plan_rows, "receipts": receipt_rows, "undos": undo_rows, "invalid": invalid,
        "counts": {"plans": len(plan_rows), "receipts": len(receipt_rows), "undos": len(undo_rows), "invalid": len(invalid)},
        "list_digest": "",
    }
    out["list_digest"] = digest({k: v for k, v in out.items() if k != "list_digest"})
    return out


# --------------------------------------------------------------------------- verify
def verify(root: Any, target: Any = None, plan: Any = None) -> dict:
    """只读 fail-closed。target 指定单项时 stale→NF-TCP-005、tamper→NF-TCP-004；全量只校验完整性并把 stale 记入 counts。"""
    root = Path(root)
    cur_root, docs, prot_raw, cfg = _current_opt(root)
    if plan is not None and target is not None:
        _err("NF-TCP-001", "verify 不能同时给 TARGET 与 --plan")
    items: list[dict] = []
    checks: list[str] = []
    counts = {"plans": 0, "receipts": 0, "undos": 0, "stale": 0, "invalid": 0}
    if plan is not None:
        _validate_plan(plan)
        if cur_root is None:
            _err("NF-TCP-002", "verify --plan 需要现有 term-docs/ 与 term-protection.json")
        if cur_root != plan["root_digest"]:
            _err("NF-TCP-005", "计划已过期（stale）：root_digest 与当前 term-docs/term-protection.json 不符")
        rederived = _compute_plan(docs, prot_raw, cfg, plan["old_term"], plan["new_term"])
        if rederived["plan_digest"] != plan["plan_digest"] or rederived["id"] != plan["id"]:
            _tamper("传入计划与按当前文档重算结果不一致（伪造/篡改）")
        scope: dict[str, Any] = {"kind": "plan_input"}
        items = [{"kind": "plan", "id": plan["id"], "digest": plan["plan_digest"], "state": "current"}]
        counts["plans"] = 1
        checks = ["plan_closed", "plan_digest", "plan_id", "plan_matches_current_sources"]
    elif target is not None:
        kind, tid = _kind_of(target)
        if cur_root is None:
            _err("NF-TCP-002", "verify TARGET 需要现有 term-docs/ 与 term-protection.json")
        scope = {"kind": kind, "target": tid}
        if kind == "plan":
            p, _pp = _load_plan_by_id(root, tid)
            receipts = _receipts_for_plan(root, tid)
            if receipts:
                rec = receipts[-1]
                undo_rec = _undo_for_receipt(root, rec["id"])
                st = _receipt_state(rec, undo_rec, cur_root)
                if st == "stale":
                    _err("NF-TCP-005", "计划已过期（stale）：当前文档/保护配置与计划或其回执记录的状态（applied/undone）不符")
                items = [{"kind": "plan", "id": p["id"], "digest": p["plan_digest"], "state": st},
                         {"kind": "receipt", "id": rec["id"], "digest": rec["receipt_digest"], "state": st}]
                counts["plans"] = 1
                counts["receipts"] = 1
                if undo_rec is not None:
                    _need(undo_rec["receipt_digest"] == rec["receipt_digest"] and undo_rec["plan_digest"] == rec["plan_digest"],
                          "undo 与 receipt 绑定不符")
                    items.append({"kind": "undo", "id": undo_rec["id"], "digest": undo_rec["undo_digest"], "state": st})
                    counts["undos"] = 1
                checks = ["plan_closed", "plan_digest", "plan_id", "receipt_bound", "receipt_evidence", "state_matches_current"]
            else:
                if cur_root != p["root_digest"]:
                    _err("NF-TCP-005", "计划已过期（stale）：root_digest 与当前 term-docs/term-protection.json 不符")
                rederived = _compute_plan(docs, prot_raw, cfg, p["old_term"], p["new_term"])
                if rederived["plan_digest"] != p["plan_digest"]:
                    _tamper("存档计划与按当前文档重算结果不一致")
                items = [{"kind": "plan", "id": p["id"], "digest": p["plan_digest"], "state": "current"}]
                counts["plans"] = 1
                checks = ["plan_closed", "plan_digest", "plan_id", "plan_matches_current_sources"]
        elif kind == "receipt":
            rec, _rp = _load_receipt_by_id(root, tid)
            p, _pp = _load_plan_by_id(root, rec["plan_id"])
            _need(p["plan_digest"] == rec["plan_digest"] and p["id"] == rec["plan_id"], "回执与计划存档摘要不符")
            undo_rec = _undo_for_receipt(root, tid)
            st = _receipt_state(rec, undo_rec, cur_root)
            if st == "stale":
                _err("NF-TCP-005", "回执状态已过期（stale）：当前 term-docs/保护配置既不等于 post_state，也不等于 undo 后的 pre_state")
            items = [{"kind": "receipt", "id": rec["id"], "digest": rec["receipt_digest"], "state": st},
                     {"kind": "plan", "id": p["id"], "digest": p["plan_digest"], "state": st}]
            counts["receipts"] = 1
            counts["plans"] = 1
            if undo_rec is not None:
                _need(undo_rec["receipt_digest"] == rec["receipt_digest"] and undo_rec["plan_id"] == rec["plan_id"]
                      and undo_rec["plan_digest"] == rec["plan_digest"], "undo 与 receipt 绑定不符")
                _need(undo_rec["restored_root_digest"] == rec["pre_state"]["root_digest"], "undo.restored_root_digest 与 receipt.pre_state 不符")
                items.append({"kind": "undo", "id": undo_rec["id"], "digest": undo_rec["undo_digest"], "state": st})
                counts["undos"] = 1
            checks = ["receipt_closed", "receipt_digest", "receipt_evidence", "plan_archive_bound", "state_matches_current"]
        else:
            undo_rec, _up = _find_undo_by_id(root, tid)
            if undo_rec is None:
                _err("NF-TCP-002", "撤销记录不存在：" + tid)
            rec, _rp = _load_receipt_by_id(root, undo_rec["receipt_id"])
            p, _pp = _load_plan_by_id(root, rec["plan_id"])
            _need(undo_rec["receipt_digest"] == rec["receipt_digest"] and undo_rec["plan_id"] == rec["plan_id"]
                  and undo_rec["plan_digest"] == rec["plan_digest"], "undo 与 receipt/plan 绑定不符")
            _need(undo_rec["restored_root_digest"] == rec["pre_state"]["root_digest"], "undo.restored_root_digest 与 receipt.pre_state 不符")
            if cur_root != undo_rec["restored_root_digest"]:
                _err("NF-TCP-005", "撤销记录已过期（stale）：当前 term-docs/保护配置与恢复后的 root_digest 不符")
            items = [{"kind": "undo", "id": undo_rec["id"], "digest": undo_rec["undo_digest"], "state": "undone"},
                     {"kind": "receipt", "id": rec["id"], "digest": rec["receipt_digest"], "state": "undone"},
                     {"kind": "plan", "id": p["id"], "digest": p["plan_digest"], "state": "undone"}]
            counts["undos"] = 1
            counts["receipts"] = 1
            counts["plans"] = 1
            checks = ["undo_closed", "undo_digest", "undo_bound", "restored_root_matches_current"]
    else:
        scope = {"kind": "all"}
        plans: list[dict] = []
        d = root / PLANS_DIR
        for p in sorted(d.glob("*.json")) if d.is_dir() else []:
            obj = _load_stored_json(p, "计划")
            _validate_plan(obj)
            _need(obj["id"] == p.stem, "计划存档文件名与 id 不符：" + p.name)
            plans.append(obj)
        plan_by_id = {p["id"]: p for p in plans}
        recs: list[dict] = []
        d = root / RECEIPTS_DIR
        for p in sorted(d.glob("*.json")) if d.is_dir() else []:
            obj = _load_stored_json(p, "回执")
            _validate_receipt_obj(obj)
            _need(obj["id"] == p.stem, "回执存档文件名与 id 不符：" + p.name)
            _need(obj["plan_id"] in plan_by_id, "回执引用的计划存档不存在：" + obj["plan_id"])
            _need(plan_by_id[obj["plan_id"]]["plan_digest"] == obj["plan_digest"], "回执与计划存档摘要不符：" + obj["id"])
            recs.append(obj)
        rec_by_id = {r["id"]: r for r in recs}
        undos: list[dict] = []
        d = root / UNDOS_DIR
        for p in sorted(d.glob("*.json")) if d.is_dir() else []:
            obj = _load_stored_json(p, "撤销记录")
            _validate_undo_obj(obj)
            _need(obj["receipt_id"] == p.stem, "撤销记录文件名与 receipt_id 不符：" + p.name)
            _need(obj["receipt_id"] in rec_by_id, "撤销记录引用的回执存档不存在：" + obj["receipt_id"])
            r = rec_by_id[obj["receipt_id"]]
            _need(obj["receipt_digest"] == r["receipt_digest"] and obj["plan_id"] == r["plan_id"] and obj["plan_digest"] == r["plan_digest"],
                  "撤销记录与回执/计划绑定不符：" + obj["id"])
            _need(obj["restored_root_digest"] == r["pre_state"]["root_digest"], "撤销记录 restored_root_digest 与回执 pre_state 不符：" + obj["id"])
            undos.append(obj)
        undo_by_receipt = {u["receipt_id"]: u for u in undos}
        recs_by_plan: dict[str, list[dict]] = {}
        for r in recs:
            recs_by_plan.setdefault(r["plan_id"], []).append(r)
        for p in sorted(plans, key=lambda x: x["id"]):
            prs = recs_by_plan.get(p["id"], [])
            if prs:
                rec = prs[-1]
                st = _receipt_state(rec, undo_by_receipt.get(rec["id"]), cur_root)
            else:
                st = "current" if cur_root is not None and cur_root == p["root_digest"] else "stale"
            items.append({"kind": "plan", "id": p["id"], "digest": p["plan_digest"], "state": st})
        for r in sorted(recs, key=lambda x: x["id"]):
            items.append({"kind": "receipt", "id": r["id"], "digest": r["receipt_digest"], "state": _receipt_state(r, undo_by_receipt.get(r["id"]), cur_root)})
        for u in sorted(undos, key=lambda x: x["id"]):
            r = rec_by_id[u["receipt_id"]]
            st = "undone" if cur_root is not None and cur_root == r["pre_state"]["root_digest"] else "stale"
            items.append({"kind": "undo", "id": u["id"], "digest": u["undo_digest"], "state": st})
        counts["plans"] = len(plans)
        counts["receipts"] = len(recs)
        counts["undos"] = len(undos)
        counts["stale"] = sum(1 for it in items if it["state"] == "stale")
        checks = ["plans_closed", "receipts_closed", "receipts_evidence", "undos_closed", "cross_refs_bound"]
    out = {
        "schema": VERIFY_SCHEMA, "verified": True, "scope": scope, "counts": counts, "items": items,
        "checks": checks, "current_root_digest": cur_root, "verify_digest": "",
    }
    out["verify_digest"] = digest({k: v for k, v in out.items() if k != "verify_digest"})
    return out
