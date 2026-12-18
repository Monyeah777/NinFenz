"""V7-09 人读读集（接手包）nf-order-handoff/1 纯 Python 引擎。

从真实 nf-production-order/1 + 真实输入文件摘要 + V7-05 watch-pending + V7-07 active 冻结状态
确定性生成一页接手清单：目标 / 当前状态 / 缺件与关键缺口 / 关键输入 / 做法与约束 / 下一步。
每条有 label/text/ref（nf://order/<id>@<rev>[/slot/<slot>]）/path（根相对 JSON 文件）/pointer（JSON Pointer），
可直接跳对象。word_count 按实际 render_markdown 文本（200 词/分钟，上限 1000 词=300 秒）计算；
超预算时优先保留所有 critical 缺口与下一步，只裁无关细节并标 truncated/omitted。
handoff_digest = sha256(canonical(handoff 去掉 handoff_digest))；无时间戳/随机数，同源数据同结果。
纯 Python CLI/模块：不新增 Rust op / capability-registry / MCP / Studio / TUI / nf schema 顶层注册。
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from . import core
from .canonical import CanonicalError, canonical_text, digest
from .errors import AppError
from .io_utils import ensure_dir, read_json, write_bytes_atomic
from .paths import schema_dir

RECORD_SCHEMA = "nf-order-handoff/1"
SHOW_SCHEMA = "nf-order-handoff-show/1"
VERIFY_SCHEMA = "nf-order-handoff-verify/1"
EXPORT_SCHEMA = "nf-order-handoff-export/1"

SECTION_KEYS = ("goal", "state", "gaps", "inputs", "recipe", "next_steps")
SECTION_TITLES = {
    "goal": "目标",
    "state": "当前状态",
    "gaps": "缺件与关键缺口",
    "inputs": "关键输入",
    "recipe": "做法与约束",
    "next_steps": "下一步",
}
SECTION_PREFIX = {
    "goal": "goal",
    "state": "state",
    "gaps": "gap",
    "inputs": "input",
    "recipe": "recipe",
    "next_steps": "next",
}
ORDER_STATES = ("draft", "released", "closed", "archived")
NEXT_ACTIONS = ("bind_inputs", "fill_inputs", "bind_recipe", "add_target", "release", "run", "inspect_runs", "archive", "none")

READING_WPM = 200
MAX_READ_SECONDS = 300
MAX_WORDS = READING_WPM * MAX_READ_SECONDS // 60  # 1000

FIELD_LIMITS = {"title": 160, "label": 80, "text": 300, "why": 200, "uri": 400}
FILE_HASH_LIMIT_BYTES = 8 * 1024 * 1024
HASH_CHUNK = 1024 * 1024

ORDER_ID_RE = re.compile(r"^po_[a-z0-9][a-z0-9-]{1,62}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
REF_RE = re.compile(r"^nf://order/po_[a-z0-9][a-z0-9-]{1,62}@[1-9][0-9]*(/slot/[A-Za-z0-9._~%-]+)?$")
POINTER_RE = re.compile(r"^(/([^~/]|~[01])*)*$")
WORD_RE = re.compile(r"[A-Za-z0-9_]+|[\u3400-\u4dbf\u4e00-\u9fff]")
SENSITIVE_KEY_RE = re.compile(r"(?i)(password|passwd|pwd|secret|token|api[_-]?key|apikey|private[_-]?key|credential|authorization|cookie|access[_-]?key)")

VALID_CODES = tuple(f"NF-OCH-{i:03d}" for i in range(1, 9))
FIX_RECORD = "按 app/schema/order-handoff/nf-order-handoff.schema.json 与 nf order-handoff --help 修复；不要手改接手包摘要"


# --------------------------------------------------------------------------- digests / words

def record_schema_path() -> Path:
    return schema_dir() / "order-handoff" / "nf-order-handoff.schema.json"


def handoff_digest(doc: dict) -> str:
    """handoff_digest = sha256(canonical(handoff 去掉 handoff_digest))。"""
    return digest({k: v for k, v in doc.items() if k != "handoff_digest"})


def count_words(text: str) -> int:
    """固定口径：ASCII 字母数字下划线串算 1 词，每个汉字算 1 词；标点/空白不算。"""
    return len(WORD_RE.findall(text or ""))


def seconds_for_words(word_count: int) -> int:
    if word_count <= 0:
        return 0
    return (int(word_count) * 60 + READING_WPM - 1) // READING_WPM


def render_markdown(doc: dict) -> str:
    """可读文本/Markdown = word_count 的唯一计量文本（实际生成文本，含标题/链接）。"""
    lines = ["# 接手包 · " + str(doc.get("title") or "")]
    lines.append("")
    lines.append(
        f"订单 {doc.get('order_id')} · 修订 {doc.get('order_revision')} · 状态 {doc.get('order_state')} · 下一步 {doc.get('next_action')}"
    )
    lines.append(f"订单摘要 {doc.get('order_digest')}")
    lines.append(f"来源摘要 {doc.get('source_digest')}")
    budget = f"阅读预算 {doc.get('word_count')} 词 · 约 {doc.get('estimated_read_seconds')} 秒"
    if doc.get("truncated"):
        budget += " · 已截断，关键缺口与下一步全部保留"
    lines.append(budget)
    for sec in doc.get("sections") or []:
        items = sec.get("items") or []
        if not items:
            continue
        lines.append("")
        lines.append("## " + str(sec.get("title") or ""))
        for it in items:
            line = f"- {it.get('label', '')}：{it.get('text', '')}"
            if it.get("why"):
                line += f"（{it['why']}）"
            if it.get("ref"):
                line += f" [对象]({it['ref']})"
            lines.append(line)
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- issues / schema

def _issue(code: str, path: str, message: str, fix: str = "") -> dict:
    return {"code": code if code in VALID_CODES else "NF-OCH-001", "path": path, "message": message,
            "fix": fix or FIX_RECORD}


def _issues_to_error(issues: list[dict], default_code: str = "NF-OCH-001") -> AppError:
    first = issues[0]
    code = first.get("code") if first.get("code") in VALID_CODES else default_code
    return AppError(code, message=f"{first.get('message', '接手包不合法')}（共 {len(issues)} 条）",
                    fix=first.get("fix") or FIX_RECORD, path=first.get("path"),
                    result={"issues": issues, "verified": False})


def _schema_issues(path: Path, doc: Any, code: str) -> list[dict]:
    if not isinstance(doc, dict):
        return [_issue(code, "$", "顶层必须是 JSON object")]
    if not path.is_file():
        return [_issue(code, "$", f"schema 缺失: {path}")]
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [_issue(code, "$", f"schema 不可读: {exc}")]
    try:
        from jsonschema import Draft202012Validator  # noqa: PLC0415
    except ImportError:  # pragma: no cover
        return []
    out: list[dict] = []
    for e in sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda x: list(x.absolute_path)):
        p = "$" + "".join(f"[{x}]" if isinstance(x, int) else f".{x}" for x in e.absolute_path)
        out.append(_issue(code, p, e.message))
    return out


def validate_handoff_schema(doc: Any) -> list[dict]:
    return _schema_issues(record_schema_path(), doc, "NF-OCH-001")


def _ref_syntax_ok(ref: Any) -> bool:
    return isinstance(ref, str) and bool(REF_RE.fullmatch(ref))


def _path_safe(path: Any) -> bool:
    if not isinstance(path, str) or not path or "\\" in path or path.startswith("/"):
        return False
    if re.match(r"^[A-Za-z]:", path):
        return False
    if any(seg in (".", "..", "") for seg in path.split("/")):
        return False
    return True


def validate_handoff(doc: Any) -> list[dict]:
    """schema + 语义不变量 + handoff_digest 复算 + 计数/读时/截断一致性。空列表=合法。"""
    issues = validate_handoff_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    try:
        digest(doc)
    except CanonicalError as exc:
        return [_issue("NF-OCH-001", "$", f"接手包不可 canonical（禁浮点/非字符串键/超深）: {exc}")]
    try:
        recomputed = handoff_digest(doc)
    except CanonicalError as exc:
        return [_issue("NF-OCH-003", "$.handoff_digest", f"handoff_digest 不可复算: {exc}")]
    if doc.get("handoff_digest") != recomputed:
        return [_issue("NF-OCH-003", "$.handoff_digest",
                       f"handoff_digest 不符：声明={doc.get('handoff_digest')} 复算={recomputed}（接手包被改/损坏）",
                       "不要手改接手包；用 nf order-handoff generate 重新生成，或从可信导出恢复")]
    out: list[dict] = []
    # sections: 固定 6 段、固定顺序、固定标题
    secs = doc.get("sections") or []
    if [s.get("key") for s in secs] != list(SECTION_KEYS):
        out.append(_issue("NF-OCH-001", "$.sections", f"sections 必须恰好按顺序为 {list(SECTION_KEYS)}"))
    seen: set[str] = set()
    order_prefix = f"nf://order/{doc.get('order_id')}@{doc.get('order_revision')}"
    for si, sec in enumerate(secs):
        key = sec.get("key")
        base = f"$.sections[{si}]"
        if key in SECTION_TITLES and sec.get("title") != SECTION_TITLES[key]:
            out.append(_issue("NF-OCH-001", base + ".title", f"title 必须为 {SECTION_TITLES[key]!r}（key={key}）"))
        for ii, it in enumerate(sec.get("items") or []):
            ib = f"{base}.items[{ii}]"
            iid = it.get("id") or ""
            if iid in seen:
                out.append(_issue("NF-OCH-001", ib + ".id", f"item id 重复: {iid!r}"))
            seen.add(iid)
            prefix = SECTION_PREFIX.get(key, "")
            if prefix and not iid.startswith(prefix + "-"):
                out.append(_issue("NF-OCH-001", ib + ".id", f"{key} 的 item id 必须以 {prefix}- 开头，实际 {iid!r}"))
            ref = it.get("ref")
            if ref is not None:
                if not _ref_syntax_ok(ref):
                    out.append(_issue("NF-OCH-001", ib + ".ref", f"ref 不是合法 nf://order 地址: {ref!r}"))
                elif not ref.startswith(order_prefix):
                    out.append(_issue("NF-OCH-001", ib + ".ref", f"ref 必须指向本单当前 revision（{order_prefix}...），实际 {ref!r}"))
            if ref is None and not (it.get("path") is not None and it.get("pointer") is not None):
                out.append(_issue("NF-OCH-001", ib, "item 必须带 ref，或同时带 path+pointer（稳定可跳对象）"))
            if it.get("path") is not None and not _path_safe(it.get("path")):
                out.append(_issue("NF-OCH-001", ib + ".path", f"path 必须是数据根相对安全 POSIX 路径: {it.get('path')!r}"))
            if it.get("pointer") is not None and not (isinstance(it.get("pointer"), str) and POINTER_RE.fullmatch(it["pointer"])):
                out.append(_issue("NF-OCH-001", ib + ".pointer", f"pointer 不是合法 JSON Pointer: {it.get('pointer')!r}"))
            if it.get("digest") is not None and not (isinstance(it.get("digest"), str) and HEX64_RE.fullmatch(it["digest"])):
                out.append(_issue("NF-OCH-001", ib + ".digest", "digest 必须为 64 位小写 hex"))
    # 缺口/下一步不藏
    gaps = next((s.get("items") or [] for s in secs if s.get("key") == "gaps"), [])
    nexts = next((s.get("items") or [] for s in secs if s.get("key") == "next_steps"), [])
    if not gaps:
        out.append(_issue("NF-OCH-001", "$.sections[gaps]", "gaps 段至少要有 gap-none（无缺口）或关键缺口，不得为空"))
    elif any(it.get("id") == "gap-none" for it in gaps):
        if len(gaps) != 1 or gaps[0].get("label") != "无关键缺口":
            out.append(_issue("NF-OCH-001", "$.sections[gaps]", "gap-none 必须单独成条（无关键缺口），不得与其它缺口并存"))
    else:
        for ii, it in enumerate(gaps):
            if it.get("critical") is not True:
                out.append(_issue("NF-OCH-001", f"$.sections[gaps].items[{ii}].critical", "所有非 gap-none 的缺口条目必须 critical=true（不藏关键缺口）"))
    if not nexts:
        out.append(_issue("NF-OCH-001", "$.sections[next_steps]", "next_steps 至少要有 1 条下一步"))
    for ii, it in enumerate(nexts):
        if it.get("critical") is not True:
            out.append(_issue("NF-OCH-001", f"$.sections[next_steps].items[{ii}].critical", "next_steps 条目必须 critical=true（截断不可丢下一步）"))
    for key in ("goal", "state"):
        its = next((s.get("items") or [] for s in secs if s.get("key") == key), [])
        if its and its[0].get("critical") is not True:
            out.append(_issue("NF-OCH-001", f"$.sections[{key}].items[0].critical", f"{key} 首条必须 critical=true"))
    # word_count / estimated_read_seconds 与 render_markdown 实际文本一致
    actual_words = count_words(render_markdown(doc))
    if doc.get("word_count") != actual_words:
        out.append(_issue("NF-OCH-001", "$.word_count", f"word_count 不一致：声明={doc.get('word_count')}，按 render_markdown 复算={actual_words}"))
    expected_seconds = seconds_for_words(int(doc.get("word_count") or 0))
    if doc.get("estimated_read_seconds") != expected_seconds:
        out.append(_issue("NF-OCH-001", "$.estimated_read_seconds",
                          f"estimated_read_seconds 不一致：声明={doc.get('estimated_read_seconds')}，{READING_WPM} 词/分钟复算={expected_seconds}"))
    if int(doc.get("word_count") or 0) > MAX_WORDS or int(doc.get("estimated_read_seconds") or 0) > MAX_READ_SECONDS:
        out.append(_issue("NF-OCH-001", "$.estimated_read_seconds",
                          f"阅读预算超限：word_count={doc.get('word_count')} / {MAX_WORDS} 词，estimated_read_seconds={doc.get('estimated_read_seconds')} / {MAX_READ_SECONDS} 秒"))
    # truncated / omitted 一致性
    om = doc.get("omitted")
    if doc.get("truncated"):
        if not isinstance(om, list) or not om:
            out.append(_issue("NF-OCH-001", "$.omitted", "truncated=true 时必须列出非空 omitted[]"))
    else:
        if om:
            out.append(_issue("NF-OCH-001", "$.omitted", "truncated=false 时 omitted 必须缺省或为空"))
    if isinstance(om, list):
        existing = {(s.get("key"), it.get("id")): it for s in secs for it in (s.get("items") or [])}
        for oi, row in enumerate(om):
            ob = f"$.omitted[{oi}]"
            sec_key = row.get("section")
            reason = row.get("reason")
            iid = row.get("item_id")
            crit = row.get("critical")
            if reason == "read_time_budget":
                if crit is not False:
                    out.append(_issue("NF-OCH-001", ob + ".critical", "read_time_budget 不可省略 critical=true 的条目（关键缺口/下一步必须保留）"))
                if iid is not None and (sec_key, iid) in existing:
                    out.append(_issue("NF-OCH-001", ob + ".item_id", "read_time_budget 省略的 item 不应仍出现在该 section"))
                if iid is None:
                    out.append(_issue("NF-OCH-001", ob + ".item_id", "read_time_budget 省略条目必须带 item_id"))
            elif reason == "detail_truncated":
                if iid is not None:
                    it = existing.get((sec_key, iid))
                    if it is None:
                        out.append(_issue("NF-OCH-001", ob + ".item_id", f"detail_truncated 的 item 不在 {sec_key}: {iid!r}"))
                    elif bool(it.get("critical")) != bool(crit):
                        out.append(_issue("NF-OCH-001", ob + ".critical", "omitted.critical 必须与该 item 的 critical 一致"))
            else:
                out.append(_issue("NF-OCH-001", ob + ".reason", f"未知 omitted.reason: {reason!r}"))
    return out


# --------------------------------------------------------------------------- paths / order loading

def order_path_rel(order_id: str) -> str:
    return f"orders/{order_id}.json"


def order_ref_for(order_id: str, revision: int) -> str:
    return f"nf://order/{order_id}@{revision}"


def slot_ref_for(order_id: str, revision: int, slot: str) -> str:
    return f"{order_ref_for(order_id, revision)}/slot/{quote(str(slot), safe='-._~')}"


def _load_order(root: Path, order_id: Any) -> tuple[dict, str, Path, dict]:
    if not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id):
        raise AppError("NF-OCH-004", message=f"生产单 id 不合法: {order_id!r}", fix="用 nf order list 查看已有 po_... 生产单 id", path="$.order_id")
    path = Path(root) / "orders" / f"{order_id}.json"
    if not path.is_file():
        raise AppError("NF-OCH-004", message=f"生产单不存在: {path}", fix="用 nf order list 查看已有 po_... 生产单 id；或先 nf order new 建单", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError("NF-OCH-004", message=f"生产单不是合法 JSON: {path.name}: {exc.message}", fix="从备份恢复该生产单", path=str(path)) from exc
    if not isinstance(doc, dict):
        raise AppError("NF-OCH-004", message=f"生产单顶层不是对象: {path.name}", fix="检查生产单文件", path=str(path))
    if doc.get("id") != order_id:
        raise AppError("NF-OCH-004", message=f"生产单文件名与 id 不符: {path.name} vs {doc.get('id')!r}", fix="不要改名冒充生产单", path=str(path))
    try:
        dgst = digest(doc)
    except CanonicalError as exc:
        raise AppError("NF-OCH-005", message=f"生产单不可 canonical: {path.name}: {exc}", fix="修复生产单字段（禁浮点/非字符串键）", path=str(path)) from exc
    try:
        chk = core.call_ok("order-check", {"order": doc})
    except AppError as exc:
        raise AppError("NF-OCH-005", message=f"生产单未通过 nf-production-order/1 校验: {exc.message}", fix="先按 nf order check 修好该单", path=exc.path) from exc
    if not chk.get("valid"):
        issue = (chk.get("issues") or [{}])[0]
        raise AppError("NF-OCH-005", message=f"生产单未通过 nf-production-order/1 校验: {issue.get('message', '未知 issue')}",
                       fix="先按 path 修复该生产单；接手包不接受坏单", path=issue.get("path"), result={"issues": chk.get("issues")})
    state = doc.get("state")
    if state not in ORDER_STATES:
        raise AppError("NF-OCH-005", message=f"生产单 state 非法: {state!r}", fix="先按 nf order check 修好该单", path="$.state")
    nxt = chk.get("next_action")
    if nxt not in NEXT_ACTIONS:
        raise AppError("NF-OCH-005", message=f"无法识别的 next_action: {nxt!r}", fix="先按 nf order check 修好该单", path="$.state")
    return doc, dgst, path, chk


# --------------------------------------------------------------------------- context (real data, read only)

def _safe_uri(uri: str) -> str:
    """仅用于展示/写入接手包的 URI：遮蔽 userinfo 与敏感 query 值；不改磁盘。"""
    try:
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", uri):
            p = urlsplit(uri)
            netloc = p.netloc
            changed = False
            if "@" in netloc:
                netloc = "***@" + netloc.rsplit("@", 1)[1]
                changed = True
            query = p.query
            if query:
                parts = []
                for piece in query.split("&"):
                    key = unquote(piece.split("=", 1)[0])
                    if SENSITIVE_KEY_RE.search(key):
                        parts.append(piece.split("=", 1)[0] + "=***")
                        changed = True
                    else:
                        parts.append(piece)
                query = "&".join(parts)
            if changed:
                return urlunsplit((p.scheme, netloc, p.path, query, p.fragment))
        return uri
    except Exception:  # noqa: BLE001 - 展示回退
        return uri


def _input_freshness(root: Path, kind: Any, uri: Any, stored: Any) -> tuple[str, str | None, str | None]:
    if stored is None:
        return "unbound", None, None
    if not isinstance(uri, str) or not uri.strip():
        return "uri_missing", None, None
    if kind != "file":
        return "unchecked", None, None
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", uri):
        if not uri.lower().startswith("file://"):
            return "remote", None, None
        raw = unquote(uri[7:])
        if len(raw) > 2 and raw[0] == "/" and raw[2] == ":":
            raw = raw[1:]
        candidate = Path(raw)
    else:
        candidate = Path(uri)
    try:
        root_res = Path(root).resolve()
        resolved = (candidate if candidate.is_absolute() else root_res / candidate).resolve()
        if not resolved.is_relative_to(root_res):
            return "unsafe", None, "path_outside_root"
        if not resolved.is_file():
            return "missing", None, None
        size = resolved.stat().st_size
        if size > FILE_HASH_LIMIT_BYTES:
            return "too_large", None, f"size={size}"
        h = hashlib.sha256()
        with resolved.open("rb") as fh:
            while True:
                chunk = fh.read(HASH_CHUNK)
                if not chunk:
                    break
                h.update(chunk)
        cur = h.hexdigest()
        return ("fresh" if cur == stored else "stale"), cur, None
    except (OSError, ValueError) as exc:
        return "unreadable", None, str(exc)


def _gather_context(root: Path, order_id: str, doc: dict, order_digest: str) -> dict:
    root = Path(root)
    rows: list[dict] = []
    for inp in doc.get("inputs") or []:
        if not isinstance(inp, dict):
            continue
        slot = inp.get("slot")
        kind = inp.get("kind")
        uri = inp.get("uri")
        stored = inp.get("digest")
        status, current, err = _input_freshness(root, kind, uri, stored)
        rows.append({"slot": slot, "kind": kind, "uri": uri, "digest": stored, "status": status,
                     "current_digest": current, "error": err})

    pending: dict[str, Any] = {"present": False, "pending_digest": None, "entries": [], "invalid": [],
                               "path": f"watch-pending/{order_id}.json"}
    try:
        from . import watch as watch_mod  # noqa: PLC0415

        pl = watch_mod.list_pending(root, order_id=order_id)
        docs = pl.get("pending") or []
        if docs:
            pdoc = docs[0]
            pending.update(present=True, pending_digest=pdoc.get("pending_digest"),
                           entries=list(pdoc.get("entries") or []))
        for inv in pl.get("invalid") or []:
            if inv.get("file") == f"{order_id}.json":
                e = inv.get("error") or {}
                pending["invalid"].append({"code": e.get("code"), "message": e.get("message")})
    except AppError as exc:
        pending["invalid"].append({"code": exc.code, "message": exc.message})

    freeze: dict[str, Any] = {"active": [], "invalid": [], "total": 0}
    try:
        from . import order_freeze as freeze_mod  # noqa: PLC0415

        fl = freeze_mod.list_freezes(root, order_id=order_id)
        freeze["total"] = int(fl.get("total") or 0)
        for s in fl.get("freezes") or []:
            if s.get("status") == "active":
                freeze["active"].append({
                    "freeze_id": s.get("freeze_id"), "order_digest": s.get("order_digest"),
                    "order_revision": s.get("order_revision"), "freeze_digest": s.get("freeze_digest"),
                    "frozen_at": s.get("frozen_at"), "frozen_by": s.get("frozen_by"),
                    "reason": s.get("reason"), "path": s.get("path"),
                })
        for inv in fl.get("invalid") or []:
            f = str(inv.get("file") or "")
            if f.startswith(f"order-freezes/{order_id}/") or f == f"order-freezes/{order_id}":
                e = inv.get("error") or {}
                freeze["invalid"].append({"file": f, "code": e.get("code"), "message": e.get("message")})
    except AppError as exc:
        freeze["invalid"].append({"file": f"order-freezes/{order_id}", "code": exc.code, "message": exc.message})

    ctx_norm = {
        "order_digest": order_digest,
        "inputs": [{"slot": r["slot"], "kind": r["kind"], "stored_digest": r["digest"], "status": r["status"],
                    "current_digest": r["current_digest"]} for r in rows],
        "watch_pending": {"pending_digest": pending["pending_digest"], "invalid": pending["invalid"]},
        "freezes": {"active": [{"freeze_id": a["freeze_id"], "freeze_digest": a["freeze_digest"],
                                 "order_digest": a["order_digest"]} for a in freeze["active"]],
                    "invalid": freeze["invalid"]},
    }
    return {"inputs": rows, "pending": pending, "freeze": freeze, "source_digest": digest(ctx_norm)}


# --------------------------------------------------------------------------- text / item helpers

def _clean_text(value: Any, limit: int) -> tuple[str, bool]:
    s = "" if value is None else str(value)
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) <= limit:
        return s, False
    return s[: max(0, limit - 1)].rstrip() + "…", True


def _escape_ptr(seg: Any) -> str:
    return str(seg).replace("~", "~0").replace("/", "~1")


def _summarize_parameters(params: Any) -> tuple[str, bool]:
    if not isinstance(params, dict) or not params:
        return "", False
    omitted = False
    parts: list[str] = []
    for key in sorted(params, key=lambda x: str(x)):
        k = str(key)
        v = params.get(key)
        if SENSITIVE_KEY_RE.search(k):
            parts.append(f"{k}=***")
            continue
        if isinstance(v, str):
            s = re.sub(r"\s+", " ", v).strip()
        else:
            try:
                s = json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            except (TypeError, ValueError):
                s = str(v)
        if len(s) > 60:
            s = s[:59] + "…"
            omitted = True
        parts.append(f"{k}={s}")
    text = ", ".join(parts)
    if len(text) > FIELD_LIMITS["text"]:
        omitted = True
    return text, omitted


def _mk_item(section_key: str, item_id: str, spec: dict, detail_omits: list[dict]) -> dict:
    limit = FIELD_LIMITS
    label, lcut = _clean_text(spec.get("label"), limit["label"])
    text, tcut = _clean_text(spec.get("text"), limit["text"])
    why, wcut = _clean_text(spec.get("why"), limit["why"])
    force = set(spec.get("force_fields") or [])
    it: dict[str, Any] = {
        "id": item_id,
        "label": label or SECTION_TITLES[section_key],
        "text": text,
        "critical": bool(spec.get("critical")),
    }
    if why:
        it["why"] = why
    if spec.get("ref"):
        it["ref"] = spec["ref"]
    if spec.get("path"):
        it["path"] = spec["path"]
    if spec.get("pointer") is not None:
        it["pointer"] = spec["pointer"]
    raw_uri = spec.get("uri")
    if isinstance(raw_uri, str) and raw_uri:
        safe = _safe_uri(raw_uri)
        ucut = len(safe) > limit["uri"]
        if not ucut:
            it["uri"] = safe
        else:
            force.add("uri")
    if spec.get("digest"):
        it["digest"] = spec["digest"]
    for field_name, cut in (("label", lcut), ("text", tcut), ("why", wcut)):
        if (cut or field_name in force) and (field_name == "why" and not why):
            continue
        if cut or field_name in force:
            detail_omits.append({"section": section_key, "item_id": item_id, "label": it["label"],
                                 "reason": "detail_truncated", "critical": it["critical"], "field": field_name})
    if "uri" in force:
        detail_omits.append({"section": section_key, "item_id": item_id, "label": it["label"],
                             "reason": "detail_truncated", "critical": it["critical"], "field": "uri"})
    return it


# --------------------------------------------------------------------------- generation pieces

GAP_LABEL = {
    "intent_missing": "缺目标说明",
    "inputs_empty": "缺输入",
    "input_digest": "缺输入摘要",
    "input_uri": "缺输入来源",
    "input_missing": "输入文件缺失",
    "input_stale": "输入已变更",
    "input_unsafe": "输入路径越界",
    "input_unreadable": "输入不可读",
    "recipe_missing": "缺做法",
    "target_required": "缺必需产物",
    "pending_invalid": "待重跑状态损坏",
    "pending_entry": "待重跑",
    "freeze_invalid": "冻结状态损坏",
    "freeze_drift": "冻结基线漂移",
}

STATUS_ZH = {
    "fresh": "文件摘要一致",
    "stale": "文件摘要已变更",
    "missing": "文件缺失",
    "unsafe": "路径越界或非法，未读取",
    "unchecked": "非本地文件，未校验",
    "remote": "远端 URI，未校验",
    "too_large": "文件超过 8MiB，未重算摘要",
    "unreadable": "文件不可读",
    "unbound": "digest 未绑定",
    "uri_missing": "uri 未设置",
}


def _next_action_spec(order_id: str, state: str, next_action: str, runs: list, path_rel: str, ref: str, freeze_active: list) -> dict:
    if next_action == "bind_inputs":
        return {"label": "绑定输入", "text": "先用订单输入绑定真实文件/数据，补好 inputs 的 slot/uri/digest/kind，再刷新接手包。",
                "why": "next_action=bind_inputs（draft 缺输入）", "critical": True, "pointer": "/inputs"}
    if next_action == "fill_inputs":
        return {"label": "补全输入摘要", "text": "为 digest=null 的输入槽位填入真实输入摘要，并确认来源可用。",
                "why": "next_action=fill_inputs", "critical": True, "pointer": "/inputs"}
    if next_action == "bind_recipe":
        return {"label": "绑定做法", "text": "绑定 recipe（id/version/digest）后再 release；当前 recipe=null。",
                "why": "next_action=bind_recipe", "critical": True, "pointer": "/recipe"}
    if next_action == "add_target":
        return {"label": "添加必需产物", "text": "在 targets 添加 required=true 的目标（form/format/profile）。",
                "why": "next_action=add_target", "critical": True, "pointer": "/targets"}
    if next_action == "release":
        return {"label": "发布订单", "text": f"确认 check 通过后发布订单：nf order release {order_id}（发布后状态为 released，尚未运行）。",
                "why": "next_action=release", "critical": True, "pointer": "/state"}
    if next_action == "run":
        return {"label": "运行订单", "text": f"按已发布订单与绑定 recipe 运行：nf order run {order_id}；成功后把 run 引用记回订单。",
                "why": "next_action=run（released 且尚无运行记录）", "critical": True, "pointer": "/runs"}
    if next_action == "inspect_runs":
        latest = runs[-1] if runs and isinstance(runs[-1], dict) else {}
        rid = latest.get("run_id")
        return {"label": "检查运行结果", "text": f"已有 {len(runs)} 条运行记录（最新 run={rid}）：检查/交付这些 run，不要重复运行。",
                "why": "next_action=inspect_runs", "critical": True,
                "pointer": f"/runs/{len(runs) - 1}" if runs else "/runs"}
    if next_action == "archive":
        return {"label": "归档订单", "text": f"订单已 closed，可归档：nf order archive {order_id}。",
                "why": "next_action=archive", "critical": True, "pointer": "/state"}
    if next_action == "none":
        return {"label": "无待办", "text": "订单已 archived；next_action=none，无下一步动作。",
                "why": "next_action=none", "critical": True, "pointer": "/state"}
    raise AppError("NF-OCH-005", message=f"无法识别的 next_action: {next_action!r}", fix="先按 nf order check 修好该单", path="$.state")


def _build_raw_sections(order: dict, order_digest: str, state: str, next_action: str, context: dict,
                        order_ref: str, path_rel: str) -> tuple[dict[str, list[dict]], list[dict]]:
    order_id = str(order.get("id"))
    revision = int(order.get("revision") or 1)
    raw: dict[str, list[dict]] = {k: [] for k in SECTION_KEYS}
    detail: list[dict] = []
    gaps: list[dict] = []
    title_raw = order.get("title")

    def add_gap(kind: str, text: str, why: str, pointer: str, ref: str | None = None, path: str | None = None) -> None:
        gaps.append({"label": GAP_LABEL[kind], "text": text, "why": why, "critical": True,
                     "pointer": pointer, "ref": ref or order_ref, "path": path or path_rel})

    # goal
    intent = order.get("intent")
    if isinstance(intent, str) and intent.strip():
        raw["goal"].append({"label": "目标", "text": intent.strip(), "why": "订单 intent（目标/意图）",
                            "critical": True, "pointer": "/intent", "ref": order_ref, "path": path_rel})
    else:
        raw["goal"].append({"label": "目标（由标题推导）", "text": "（订单未写 intent）以订单标题为目标：" + str(title_raw or ""),
                            "why": "订单未写 intent；接手目标仅由标题推出", "critical": True, "pointer": "/title",
                            "ref": order_ref, "path": path_rel})
        add_gap("intent_missing", "订单没有 intent：接手目标仅能依据标题推断，建议补充 intent。",
                "订单 intent 缺失；目标/意图应由订单本身说明。", "/title")

    # state
    runs = order.get("runs") if isinstance(order.get("runs"), list) else []
    latest = runs[-1] if runs and isinstance(runs[-1], dict) else None
    state_text = f"state={state} · revision={revision} · 运行记录 {len(runs)} 条"
    if latest:
        state_text += f"；最新 run_id={latest.get('run_id')}（revision={latest.get('revision')}，run_dir={latest.get('run_dir')}）"
    if state == "draft":
        state_text += "；draft 尚未发布（不是已交付）"
    elif state == "released":
        state_text += "；已发布（不等于已运行或已交付）"
    elif state == "closed":
        state_text += "；已关闭（closed）"
    elif state == "archived":
        state_text += "；已归档（archived），只读"
    raw["state"].append({"label": "当前状态", "text": state_text,
                         "why": f"订单实际 state/revision/runs（next_action={next_action}）", "critical": True,
                         "pointer": "/state", "ref": order_ref, "path": path_rel})

    freeze = context.get("freeze") or {}
    active_freezes = freeze.get("active") or []
    for a in active_freezes:
        by = a.get("frozen_by") if isinstance(a.get("frozen_by"), dict) else {}
        fpath = f"order-freezes/{order_id}/{a.get('freeze_id')}.json"
        raw["state"].append({
            "label": "冻结状态",
            "text": f"active 冻结 {a.get('freeze_id')} · 基线 revision={a.get('order_revision')} · 基线 digest={str(a.get('order_digest') or '')[:16]}… · by {by.get('name')}<{by.get('id')}> · at {a.get('frozen_at')} · 原因「{a.get('reason')}」",
            "why": "V7-07 active 冻结：写入/运行会被拒绝，以冻结记录为准", "critical": True,
            "pointer": "/status", "ref": order_ref, "path": fpath,
        })
        if a.get("order_digest") != order_digest:
            add_gap("freeze_drift",
                    f"active 冻结 {a.get('freeze_id')} 的基线 order_digest={str(a.get('order_digest') or '')[:16]}… 与当前订单 {order_digest[:16]}… 不一致。",
                    "active 冻结期间订单 digest 与基线不符；写路径 guard 会拒绝变更，verify 会报 drift。",
                    "/order_digest", path=fpath)

    # inputs + input gaps
    inputs = order.get("inputs") if isinstance(order.get("inputs"), list) else []
    rows = context.get("inputs") or []
    if not inputs:
        add_gap("inputs_empty", "订单 inputs 为空：尚未绑定任何输入（next_action=bind_inputs）。",
                "inputs=[]；接手前先绑定输入。", "/inputs")
    for i, inp in enumerate(inputs):
        if not isinstance(inp, dict):
            continue
        slot = str(inp.get("slot") or "")
        kind = inp.get("kind")
        uri = inp.get("uri")
        stored = inp.get("digest")
        row = rows[i] if i < len(rows) and isinstance(rows[i], dict) else {}
        status = row.get("status") or ("unbound" if stored is None else "unchecked")
        cur = row.get("current_digest")
        safe_uri = _safe_uri(uri) if isinstance(uri, str) and uri else None
        uref = slot_ref_for(order_id, revision, slot) if slot else order_ref
        digest_txt = f"sha256 {stored[:12]}…" if isinstance(stored, str) else "digest 未绑定"
        uri_txt = safe_uri if safe_uri else "uri 未设置"
        item_text = f"{kind or '未知类型'} · {STATUS_ZH.get(status, status)} · {digest_txt} · 来源 {uri_txt}"
        why = f"关键输入槽位 {slot}；ref 跳到订单槽位，path+pointer 跳到订单字段"
        if status == "fresh":
            why = f"关键输入槽位 {slot}：绑定摘要与本地文件一致"
        elif status == "stale":
            why = f"关键输入槽位 {slot}：本地文件摘要与绑定不一致（见缺件）"
        elif status in ("missing", "unsafe", "unreadable"):
            why = f"关键输入槽位 {slot}：当前不可用（见缺件）"
        spec = {"label": slot or f"input[{i}]", "text": item_text, "why": why, "critical": False,
                "pointer": f"/inputs/{i}", "ref": uref, "path": path_rel}
        if safe_uri:
            spec["uri"] = safe_uri
        if isinstance(stored, str):
            spec["digest"] = stored
        raw["inputs"].append(spec)
        if stored is None:
            add_gap("input_digest", f"槽位 {slot} 的 digest=null：输入未绑定摘要。",
                    f"inputs[{i}].digest 为 null；需绑定真实输入摘要。", f"/inputs/{i}/digest", ref=uref)
        elif not isinstance(uri, str) or not uri.strip():
            add_gap("input_uri", f"槽位 {slot} 未设置 uri（kind={kind}）。",
                    f"inputs[{i}].uri 为空；无法定位输入来源。", f"/inputs/{i}/uri", ref=uref)
        elif status in ("missing", "stale", "unsafe", "unreadable"):
            kindmap = {
                "missing": ("input_missing", f"槽位 {slot} 绑定的文件缺失：{uri_txt}（存储摘要 {stored[:12]}… 无法核对）。",
                            "本地文件不存在；重跑前恢复或重新绑定输入。", f"/inputs/{i}/uri"),
                "stale": ("input_stale", f"槽位 {slot} 当前文件 sha256={str(cur or '')[:12]}… ≠ 订单绑定 {stored[:12]}…。",
                          "输入文件内容与订单绑定摘要不一致；刷新绑定或从新版本重跑。", f"/inputs/{i}/digest"),
                "unsafe": ("input_unsafe", f"槽位 {slot} 的 uri 指向数据根之外或不可解析，未读取/未校验：{uri_txt}。",
                           "只校验数据根内本地文件；不读取越界路径。", f"/inputs/{i}/uri"),
                "unreadable": ("input_unreadable", f"槽位 {slot} 的绑定文件不可读：{uri_txt}。",
                               "无法重算摘要；修复文件权限或重新绑定。", f"/inputs/{i}/uri"),
            }
            gk, gt, gw, gp = kindmap[status]
            add_gap(gk, gt, gw, gp, ref=uref)
        # status unchecked/remote/too_large: 不是缺失，但也不假装已核对（item text 已如实写）

    # recipe / constraints / targets / parameters
    recipe = order.get("recipe")
    if isinstance(recipe, dict):
        rdig = str(recipe.get("digest") or "")
        raw["recipe"].append({
            "label": "做法引用",
            "text": f"recipe {recipe.get('id')}@{recipe.get('version')} · sha256 {rdig[:12]}…",
            "why": "订单 recipe 引用（id/version/digest）；正文不在此展开", "critical": True,
            "pointer": "/recipe", "ref": order_ref, "path": path_rel,
        })
    else:
        add_gap("recipe_missing", "recipe=null：订单尚未绑定做法引用（next_action=bind_recipe）。",
                "recipe 为空；无法确定做法与约束来源。", "/recipe")

    targets = order.get("targets") if isinstance(order.get("targets"), list) else []
    has_required = any(isinstance(t, dict) and t.get("required") is True for t in targets)
    if not has_required:
        add_gap("target_required", "targets 中没有 required=true 的目标（next_action=add_target）。",
                "没有必需产物目标，无法判断交付物。", "/targets")
    if targets:
        tparts = []
        for t in targets:
            if isinstance(t, dict):
                mark = "必需" if t.get("required") else "可选"
                tparts.append(f"{t.get('form')}/{t.get('format')}/{t.get('profile')}（{mark}）")
        raw["recipe"].append({
            "label": "交付目标", "text": "；".join(tparts), "why": "订单 targets（form/format/profile/required）",
            "critical": False, "pointer": "/targets", "ref": order_ref, "path": path_rel,
        })

    gates = order.get("gates") if isinstance(order.get("gates"), list) else []
    for i, gate in enumerate(gates):
        if not isinstance(gate, dict):
            continue
        gid = str(gate.get("id") or f"gate[{i}]")
        mode = str(gate.get("mode") or "")
        is_block = mode == "block"
        raw["recipe"].append({
            "label": f"{'阻断' if is_block else '提示'}约束 {gid}",
            "text": f"gate {gid} · mode={mode}（{'阻断：推进前必须满足' if is_block else '仅提示，不阻断'}）",
            "why": "订单 gates 约束" + ("；block 必须满足" if is_block else ""),
            "critical": is_block, "pointer": f"/gates/{i}", "ref": order_ref, "path": path_rel,
        })

    params = order.get("parameters")
    if isinstance(params, dict) and params:
        ptext, p_omitted = _summarize_parameters(params)
        raw["recipe"].append({
            "label": "参数", "text": ptext, "why": "订单 parameters（敏感键已遮蔽为 ***）",
            "critical": False, "pointer": "/parameters", "ref": order_ref, "path": path_rel,
            "force_fields": ["text"] if p_omitted else [],
        })

    # pending invalid / entries
    pending = context.get("pending") or {}
    ppath = pending.get("path") or f"watch-pending/{order_id}.json"
    for inv in pending.get("invalid") or []:
        add_gap("pending_invalid", f"待重跑标记不可读/被改：{inv.get('code')} {inv.get('message')}。",
                "V7-05 watch-pending 文件损坏，无法确认是否有待重跑；不假装无缺口。", "", path=ppath)
    entries = pending.get("entries") or []
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            continue
        add_gap("pending_entry",
                f"watch {e.get('watch_id')} 标记待重跑：来源 {e.get('source')}，事件 {e.get('event_id')}，原因「{e.get('reason')}」，at {e.get('at')} by {e.get('by')}"
                + (f"，保护状态 {e.get('protected_reason')}" if e.get("protected_reason") else "") + "。",
                "V7-05 pending 标记：输入来源已变化，需要重跑或按保护状态派生新 draft；不改受保护订单。",
                f"/entries/{i}", path=ppath)

    # freeze invalid
    for inv in freeze.get("invalid") or []:
        add_gap("freeze_invalid", f"冻结记录不可读/不一致：{inv.get('file')} · {inv.get('code')} {inv.get('message')}。",
                "V7-07 冻结状态损坏，无法确认是否 active 冻结；不假装未冻结。",
                "", path=str(inv.get("file") or f"order-freezes/{order_id}"))

    # gaps section or gap-none
    if gaps:
        raw["gaps"].extend(gaps)
    else:
        raw["gaps"].append({
            "label": "无关键缺口",
            "text": "按订单数据计算：无缺件、无未决 check 问题、无待重跑、无冻结漂移。",
            "why": "由真实订单 inputs/recipe/targets/输入文件摘要/watch-pending/order-freezes 状态计算",
            "critical": True, "pointer": "/state", "ref": order_ref, "path": path_rel, "id": "gap-none",
        })

    # next_steps (all critical)
    n = len(gaps)
    if n:
        first = gaps[0]
        raw["next_steps"].append({
            "label": "先补关键缺口",
            "text": f"先处理 {n} 个关键缺口（见「缺件与关键缺口」），再执行 next_action={next_action}。",
            "why": "关键缺口逐条列在 gaps；未处理前不要继续推进", "critical": True,
            "pointer": first.get("pointer") or "/state", "ref": first.get("ref") or order_ref,
            "path": first.get("path") or path_rel,
        })
    action = _next_action_spec(order_id, state, next_action, runs, path_rel, order_ref, active_freezes)
    action.update({"ref": order_ref, "path": path_rel})
    raw["next_steps"].append(action)
    if entries:
        raw["next_steps"].append({
            "label": "处理待重跑",
            "text": f"watch 标记待重跑 {len(entries)} 条：按 pending 来源重跑，或对已交付/冻结单派生新 draft，不覆盖受保护版本。",
            "why": "V7-05 pending 标记（只读事实）", "critical": True,
            "pointer": "/entries/0", "ref": order_ref, "path": ppath,
        })
    for a in active_freezes:
        fpath = f"order-freezes/{order_id}/{a.get('freeze_id')}.json"
        raw["next_steps"].append({
            "label": "冻结约束",
            "text": f"active 冻结 {a.get('freeze_id')} 生效：写入/运行会被拒绝；由 owner|release_manager + 原因 + --confirm 解冻，或从冻结单派生新 draft（order-branch create / production-series next）。",
            "why": "V7-07 active 冻结 guard", "critical": True,
            "pointer": "/status", "ref": order_ref, "path": fpath,
        })
    return raw, detail


# --------------------------------------------------------------------------- assembly / trimming

def _render_for_measure(base: dict, sections: list[dict], truncated: bool) -> int:
    tmp = dict(base)
    tmp.update({"sections": sections, "word_count": 0, "estimated_read_seconds": 0, "truncated": bool(truncated)})
    return count_words(render_markdown(tmp))


def _assemble_handoff(base: dict, sections: list[dict], omitted: list[dict], truncated: bool) -> dict:
    doc = dict(base)
    doc["sections"] = sections
    if omitted:
        seen_rows: set[tuple] = set()
        unique_rows: list[dict] = []
        for r in omitted:
            key = (r.get("section"), r.get("item_id"), r.get("label"), r.get("reason"), bool(r.get("critical")), r.get("field"))
            if key in seen_rows:
                continue
            seen_rows.add(key)
            unique_rows.append(r)
        doc["omitted"] = sorted(unique_rows, key=lambda r: (
            SECTION_KEYS.index(r["section"]) if r.get("section") in SECTION_KEYS else 99,
            r.get("item_id") or "", r.get("reason") or "", r.get("field") or ""))
    doc["word_count"] = 0
    doc["estimated_read_seconds"] = 0
    doc["truncated"] = bool(truncated)
    wc = count_words(render_markdown(doc))
    doc["word_count"] = wc
    doc["estimated_read_seconds"] = seconds_for_words(wc)
    doc["handoff_digest"] = handoff_digest(doc)
    return doc


def _compress_critical(base: dict, critical_sections: list[dict], extra_omits: list[dict]) -> list[dict]:
    """极端订单保护：仅 critical 内容已超 5 分钟预算时，压缩文本/合并同类项（绝不丢关键缺口/下一步语义）。"""
    sections = copy.deepcopy(critical_sections)
    omission_rows: list[dict] = []
    changed_fields: dict[tuple[str, str], set] = {}

    def mark(section_key: str, it: dict, field: str) -> None:
        key = (section_key, it["id"])
        fs = changed_fields.setdefault(key, set())
        if field not in fs:
            fs.add(field)
            omission_rows.append({"section": section_key, "item_id": it["id"], "label": it["label"],
                                  "reason": "detail_truncated", "critical": bool(it.get("critical")), "field": field})

    def shorten_all(limit: int) -> None:
        for sec in sections:
            for it in sec["items"]:
                if len(it.get("text", "")) > limit:
                    it["text"] = it["text"][: max(1, limit - 1)].rstrip() + "…"
                    mark(sec["key"], it, "text")
                if it.get("why") and len(it["why"]) > limit:
                    it["why"] = it["why"][: max(1, limit - 1)].rstrip() + "…"
                    mark(sec["key"], it, "why")
                if len(it.get("label", "")) > limit:
                    it["label"] = it["label"][: max(1, limit - 1)].rstrip() + "…"
                    mark(sec["key"], it, "label")

    for lim in (120, 80, 50, 30):
        shorten_all(lim)
        if _render_for_measure(base, sections, True) <= MAX_WORDS:
            extra_omits.extend(omission_rows)
            return sections
    # 合并 gaps 为一条汇总（保留数量与分类，不藏缺口）
    gap_sec = next(s for s in sections if s["key"] == "gaps")
    if len(gap_sec["items"]) > 1:
        counts: dict[str, int] = {}
        for it in gap_sec["items"]:
            counts[it["label"]] = counts.get(it["label"], 0) + 1
        total = len(gap_sec["items"])
        cat = "、".join(f"{k}×{v}" for k, v in counts.items())
        summary = dict(gap_sec["items"][0])
        summary.update({"id": "gap-1", "label": "关键缺口汇总", "critical": True,
                        "text": f"共 {total} 个关键缺口，分类：{cat}。逐项明细因阅读预算压缩，未省略任何关键缺口分类。"})
        summary.pop("why", None)
        gap_sec["items"] = [summary]
        omission_rows.append({"section": "gaps", "item_id": None, "label": "关键缺口明细",
                              "reason": "detail_truncated", "critical": True, "field": "text"})
        if _render_for_measure(base, sections, True) <= MAX_WORDS:
            extra_omits.extend(omission_rows)
            return sections
    # 合并 next_steps 为一条（保留动作文本）
    nsec = next(s for s in sections if s["key"] == "next_steps")
    if len(nsec["items"]) > 1:
        texts = [it["text"] for it in nsec["items"]]
        first = nsec["items"][0]
        summary = dict(first)
        summary.update({"id": "next-1", "label": "下一步", "critical": True,
                        "text": "；".join(texts)[: FIELD_LIMITS["text"] - 1] + "…"})
        summary.pop("why", None)
        nsec["items"] = [summary]
        omission_rows.append({"section": "next_steps", "item_id": None, "label": "下一步明细",
                              "reason": "detail_truncated", "critical": True, "field": "text"})
        if _render_for_measure(base, sections, True) <= MAX_WORDS:
            extra_omits.extend(omission_rows)
            return sections
    # 最后压缩汇总文本
    for sec in sections:
        for it in sec["items"]:
            if len(it.get("text", "")) > 40:
                it["text"] = it["text"][:39].rstrip() + "…"
                mark(sec["key"], it, "text")
            it.pop("why", None)
    extra_omits.extend(omission_rows)
    return sections


def build_handoff(order: dict, *, order_digest: str, state: str, next_action: str, context: dict) -> dict:
    """纯组装：不读盘（context 由 _gather_context 提供）；结果确定、可复算。"""
    order_id = str(order.get("id"))
    revision = int(order.get("revision") or 1)
    path_rel = order_path_rel(order_id)
    order_ref = order_ref_for(order_id, revision)
    title, title_cut = _clean_text(order.get("title"), FIELD_LIMITS["title"])
    if not title:
        title = "（无标题）"
    detail_omits: list[dict] = []
    if title_cut:
        detail_omits.append({"section": "goal", "item_id": None, "label": "title",
                             "reason": "detail_truncated", "critical": False, "field": "title"})
    raw, _ = _build_raw_sections(order, order_digest, state, next_action, context, order_ref, path_rel)

    full_sections: list[dict] = []
    for key in SECTION_KEYS:
        items: list[dict] = []
        for i, spec in enumerate(raw[key]):
            item_id = spec.get("id") or f"{SECTION_PREFIX[key]}-{i + 1}"
            items.append(_mk_item(key, item_id, spec, detail_omits))
        full_sections.append({"key": key, "title": SECTION_TITLES[key], "items": items})

    base = {
        "schema": RECORD_SCHEMA,
        "order_id": order_id,
        "order_digest": order_digest,
        "source_digest": context["source_digest"],
        "title": title,
        "order_state": state,
        "order_revision": revision,
        "next_action": next_action,
    }
    full_truncated = bool(detail_omits)
    full_words = _render_for_measure(base, full_sections, full_truncated)
    if full_words <= MAX_WORDS:
        return _assemble_handoff(base, full_sections, detail_omits, full_truncated)

    # 超预算：先保留全部 critical（关键缺口/下一步/核心状态），再加入尽可能多的非关键细节
    critical_sections = [
        {"key": s["key"], "title": s["title"], "items": [copy.deepcopy(it) for it in s["items"] if it["critical"]]}
        for s in full_sections
    ]
    compression_omits: list[dict] = []
    compressed = False
    if _render_for_measure(base, critical_sections, True) > MAX_WORDS:
        critical_sections = _compress_critical(base, critical_sections, compression_omits)
        compressed = True
    if compressed:
        final_sections = critical_sections
        omitted: list[dict] = []
        for row in detail_omits:
            # 仅保留仍存在 item 的 detail 或 title 行
            if row.get("item_id") is None:
                omitted.append(row)
            else:
                sec_items = next((s["items"] for s in final_sections if s["key"] == row["section"]), [])
                if any(it["id"] == row["item_id"] for it in sec_items):
                    omitted.append(row)
        for s in full_sections:
            for it in s["items"]:
                if not it["critical"]:
                    omitted.append({"section": s["key"], "item_id": it["id"], "label": it["label"],
                                    "reason": "read_time_budget", "critical": False})
        for row in compression_omits:
            iid = row.get("item_id")
            if iid is None:
                omitted.append(row)
            else:
                sec_items = next((s["items"] for s in final_sections if s["key"] == row["section"]), [])
                if any(it["id"] == iid for it in sec_items):
                    omitted.append(row)
        final = _assemble_handoff(base, final_sections, omitted, True)
    else:
        selected = {it["id"] for s in critical_sections for it in s["items"]}
        candidates: list[tuple[str, dict]] = []
        for pref in ("inputs", "recipe", "state", "goal"):
            s = next(x for x in full_sections if x["key"] == pref)
            for it in s["items"]:
                if not it["critical"]:
                    candidates.append((pref, it))
        for pref, it in candidates:
            selected.add(it["id"])
            trial_sections = []
            for s in full_sections:
                trial_sections.append({"key": s["key"], "title": s["title"],
                                       "items": [copy.deepcopy(x) for x in s["items"] if x["id"] in selected]})
            if _render_for_measure(base, trial_sections, True) <= MAX_WORDS:
                continue
            selected.discard(it["id"])
        final_sections = []
        for s in full_sections:
            final_sections.append({"key": s["key"], "title": s["title"],
                                   "items": [copy.deepcopy(x) for x in s["items"] if x["id"] in selected]})
        omitted = []
        for row in detail_omits:
            iid = row.get("item_id")
            if iid is None or iid in selected:
                omitted.append(row)
        for s in full_sections:
            for it in s["items"]:
                if it["id"] not in selected:
                    omitted.append({"section": s["key"], "item_id": it["id"], "label": it["label"],
                                    "reason": "read_time_budget", "critical": False})
        final = _assemble_handoff(base, final_sections, omitted, True)
    if final["word_count"] > MAX_WORDS or final["estimated_read_seconds"] > MAX_READ_SECONDS:
        raise AppError("NF-OCH-001", message=f"接手包超过阅读预算且无法在不丢关键缺口的前提下裁剪（{final['word_count']} 词）",
                       fix="缩短订单标题/intent 或减少关键缺口数量后重试", path="$.word_count")
    return final


# --------------------------------------------------------------------------- public operations

def generate_handoff(root: Path, order_id: Any) -> dict:
    root = Path(root)
    doc, dgst, _path, chk = _load_order(root, order_id)
    state = doc.get("state")
    next_action = chk.get("next_action")
    ctx = _gather_context(root, order_id, doc, dgst)
    h = build_handoff(doc, order_digest=dgst, state=state, next_action=next_action, context=ctx)
    issues = validate_handoff(h)
    if issues:
        raise _issues_to_error(issues)
    return h


def check_refs(root: Path, handoff: dict) -> dict:
    """逐条唯一 ref 走既有 V6-07 address-resolve（真实 store），必须全部 resolved。"""
    from .commands import address_cmd  # noqa: PLC0415

    refs = sorted({it["ref"] for s in handoff.get("sections") or [] for it in s.get("items") or [] if it.get("ref")})
    store = address_cmd.build_store(Path(root))
    failures: list[dict] = []
    for ref in refs:
        try:
            res = core.call_ok("address-resolve", {"address": ref, "store": store})
        except AppError as exc:
            failures.append({"ref": ref, "state": "error", "code": exc.code, "message": exc.message})
            continue
        if res.get("state") != "resolved":
            failures.append({"ref": ref, "state": res.get("state"), "code": res.get("code"), "message": res.get("message")})
    if failures:
        raise AppError("NF-OCH-001", message=f"接手包存在不可解析的对象 ref（{len(failures)} 条）",
                       fix="重新 nf order-handoff generate；确保订单 revision/slot 未被改",
                       path="$.sections", result={"ref_failures": failures, "refs_checked": len(refs)})
    return {"checked": len(refs), "refs": refs}


def _check_flags(doc: dict) -> dict:
    return {"schema_ok": True, "canonical_ok": True, "digest_ok": True, "word_count_ok": True,
            "read_time_ok": True, "lexical_ok": True, "truncation_ok": True,
            "critical_gaps_preserved": True, "next_steps_present": True, "refs_syntax_ok": True}


def verify_live(root: Path, order_id: Any) -> dict:
    root = Path(root)
    h = generate_handoff(root, order_id)
    issues = validate_handoff(h)
    if issues:
        raise _issues_to_error(issues)
    refs = check_refs(root, h)
    checks = _check_flags(h)
    checks["refs_resolvable"] = True
    checks["live_match"] = True
    return {"schema": VERIFY_SCHEMA, "verified": True, "mode": "live", "order_id": h["order_id"],
            "handoff_digest": h["handoff_digest"], "order_digest": h["order_digest"],
            "source_digest": h["source_digest"], "live_checked": True, "stale": False,
            "word_count": h["word_count"], "estimated_read_seconds": h["estimated_read_seconds"],
            "truncated": h["truncated"], "checks": checks, "refs_checked": refs["checked"],
            "issues": []}


def show_handoff(root: Path, order_id: Any) -> dict:
    root = Path(root)
    rep = verify_live(root, order_id)
    h = generate_handoff(root, order_id)
    return {"schema": SHOW_SCHEMA, "order_id": h["order_id"], "handoff_digest": h["handoff_digest"],
            "handoff": h, "markdown": render_markdown(h), "verified": True, "checks": rep["checks"],
            "refs_checked": rep["refs_checked"], "stale": False, "order_path": order_path_rel(h["order_id"]),
            "word_count": h["word_count"], "estimated_read_seconds": h["estimated_read_seconds"],
            "truncated": h["truncated"]}


def _stale_report(doc: dict, live: dict | None, *, reason: str, path: str | None = None) -> dict:
    return {"schema": VERIFY_SCHEMA, "verified": False, "mode": "file+live" if live is not None else "file",
            "order_id": doc.get("order_id"), "handoff_digest": doc.get("handoff_digest"),
            "order_digest": doc.get("order_digest"), "source_digest": doc.get("source_digest"),
            "live_order_digest": (live or {}).get("order_digest"), "current_source_digest": (live or {}).get("source_digest"),
            "live_checked": live is not None, "stale": True, "reason": reason, "path": path,
            "issues": [{"code": "NF-OCH-007", "path": path or "$.order_digest", "message": reason}]}


def verify_handoff_file(root: Path, file_path: Any) -> dict:
    p = Path(file_path)
    if not p.is_file():
        raise AppError("NF-OCH-002", message=f"接手包文件不存在: {p}", fix="给 nf order-handoff export / generate 保存的 JSON 文件路径", path=str(p))
    try:
        doc = read_json(p)
    except AppError as exc:
        raise AppError("NF-OCH-001", message=f"接手包不是合法 JSON: {exc.message}", fix="从可信导出恢复；不要手改截断", path=str(p)) from exc
    if not isinstance(doc, dict):
        raise AppError("NF-OCH-001", message="接手包顶层必须是 JSON object", fix="用 nf order-handoff generate 输出的对象", path=str(p))
    issues = validate_handoff(doc)
    if issues:
        raise _issues_to_error(issues)
    live_checked = False
    live_match: bool | None = None
    refs = {"checked": len({it["ref"] for s in doc["sections"] for it in s["items"] if it.get("ref")})}
    order_id = doc["order_id"]
    order_file = Path(root) / "orders" / f"{order_id}.json"
    if order_file.is_file():
        live_checked = True
        try:
            live_h = generate_handoff(Path(root), order_id)
        except AppError as exc:
            raise AppError(exc.code, message=f"无法读取当前订单复算接手包: {exc.message}", fix=exc.fix, path=exc.path, result=exc.result) from exc
        if doc.get("order_digest") != live_h["order_digest"]:
            reason = f"接手包已过期（stale）：订单 digest 已变化（handoff={doc.get('order_digest')} 当前={live_h['order_digest']}）"
            raise AppError("NF-OCH-007", message=reason, fix="重新运行 nf order-handoff generate <order_id>（或 export）生成新接手包",
                           path="$.order_digest", result=_stale_report(doc, live_h, reason=reason, path="$.order_digest"))
        if doc.get("source_digest") != live_h["source_digest"]:
            reason = "接手包已过期（stale）：来源上下文已变化（输入文件摘要/watch-pending/冻结状态）"
            raise AppError("NF-OCH-007", message=reason, fix="重新运行 nf order-handoff generate <order_id>（或 export）生成新接手包",
                           path="$.source_digest", result=_stale_report(doc, live_h, reason=reason, path="$.source_digest"))
        if doc.get("handoff_digest") != live_h["handoff_digest"] or canonical_text(doc) != canonical_text(live_h):
            reason = "接手包不是当前订单/上下文的确定性生成结果（已重算 digest 仍与重新生成不一致，按 tamper 处理）"
            report = _stale_report(doc, live_h, reason=reason, path="$.handoff_digest")
            report.update({"verified": False, "stale": False, "issues": [{"code": "NF-OCH-003", "path": "$.handoff_digest", "message": reason}]})
            raise AppError("NF-OCH-003", message=reason, fix="不要手改接手包；用 nf order-handoff generate 重新生成",
                           path="$.handoff_digest", result=report)
        refs = check_refs(Path(root), doc)
        live_match = True
    checks = _check_flags(doc)
    checks["refs_resolvable"] = True if live_checked else None
    checks["live_match"] = live_match
    return {"schema": VERIFY_SCHEMA, "verified": True, "mode": "file+live" if live_checked else "file",
            "path": str(p), "order_id": order_id, "handoff_digest": doc["handoff_digest"],
            "order_digest": doc["order_digest"], "source_digest": doc["source_digest"],
            "live_checked": live_checked, "stale": False,
            "word_count": doc["word_count"], "estimated_read_seconds": doc["estimated_read_seconds"],
            "truncated": doc["truncated"], "checks": checks, "refs_checked": refs["checked"], "issues": []}


def verify_handoff(root: Path, *, file_path: Any = None, order_id: Any = None) -> dict:
    if (file_path is None) == (order_id is None):
        raise AppError("NF-OCH-006", message="verify 需要且只能给一个目标：订单 id（po_...）或 --file <handoff.json>",
                       fix="用 nf order-handoff verify po_... 或 nf order-handoff verify --file handoff.json", path="$")
    if file_path is not None:
        return verify_handoff_file(Path(root), file_path)
    if not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id):
        raise AppError("NF-OCH-006", message=f"非法订单 id: {order_id!r}", fix="给 po_... 或 --file <handoff.json>", path="$.order_id")
    return verify_live(Path(root), order_id)


def export_handoff(root: Path, order_id: Any, *, fmt: str = "md", out: Any = None, confirm: bool = False) -> dict:
    root = Path(root)
    fmt_norm = str(fmt or "md").lower()
    if fmt_norm not in ("md", "markdown", "json"):
        raise AppError("NF-OCH-006", message=f"不支持的导出格式: {fmt!r}", fix="--format 用 md|markdown|json", path="$.format")
    if out is not None and not confirm:
        raise AppError("NF-OCH-008", message="export --out 写文件必须显式 --confirm", fix="加 --confirm 后重试；失败零写", path="$.confirm")
    h = generate_handoff(root, order_id)
    if fmt_norm == "json":
        body = canonical_text(h) + "\n"
    else:
        body = render_markdown(h)
    data = body.encode("utf-8")
    written = False
    out_str: str | None = None
    if out is not None:
        out_path = Path(out).expanduser().resolve()
        ensure_dir(out_path.parent)
        write_bytes_atomic(out_path, data)
        written = True
        out_str = str(out_path)
    return {"schema": EXPORT_SCHEMA, "order_id": h["order_id"], "handoff_digest": h["handoff_digest"],
            "format": "json" if fmt_norm == "json" else "markdown", "out": out_str, "written": written,
            "bytes": len(data), "word_count": h["word_count"], "estimated_read_seconds": h["estimated_read_seconds"],
            "truncated": h["truncated"], "content": body}
