"""V7-22 人话日志（nf-human-log/1）纯 Python 引擎。

从真实技术记录只读生成人读条目：order timeline（V7-10，真实订单事件）或
debug session（V7-14，真实调试历史）。每条 {seq,at,who,kind,what,used[],next?,
details_ref,related_refs[]}：what 一句话、used 真实对象引用、next 基于真实状态的下一步；
details_ref/related_refs 指向真实来源文件的 path + JSON Pointer + canonical digest，可展开可复算。
默认对输出做脱敏（Authorization/Bearer/api_key/token/password/secret/查询串敏感值/敏感键），
源文件只读不改。生成确定性 id/human_log_digest；show 只读；export 生成诊断包
（manifest+log.json+README.md[+source-summary.json]）逐文件 sha256 + manifest_digest 可验；
tamper/stale fail-closed。
"""
from __future__ import annotations

import datetime
import io
import json
import os
import re
import shutil
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

from . import debug_session as dbg
from . import order_timeline as ot
from .canonical import CanonicalError, canonical_bytes, digest, sha256_hex
from .errors import AppError
from .paths import schema_dir

SCHEMA = "nf-human-log/1"
SHOW_SCHEMA = "nf-human-log-show/1"
VERIFY_SCHEMA = "nf-human-log-verify/1"
EXPORT_SCHEMA = "nf-human-log-export/1"
MANIFEST_SCHEMA = "nf-human-log-manifest/1"
LIST_SCHEMA = "nf-human-log-list/1"
SOURCE_SUMMARY_SCHEMA = "nf-human-log-source-summary/1"

DEBUG_KINDS = ("debug_started", "debug_step_done", "debug_step_failed", "debug_step_skipped",
               "debug_edited", "debug_aborted", "debug_other")
KINDS = tuple(ot.KINDS) + DEBUG_KINDS
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
POINTER_RE = re.compile(r"^(/([^~/]|~[01])*)*$")
ID_RE = re.compile(r"^hlg_[0-9a-f]{16}$")
PACK_ID_RE = re.compile(r"^hlp_[0-9a-f]{16}$")
DEBUG_ID_RE = re.compile(r"^dbg_[A-Za-z0-9._-]{1,80}$")
FIX_USE = "按 app/schema/human-log/ 与 nf human-log --help 使用；不要手改人话日志/诊断包，重新 show/export 生成"

REDACTION_PATTERNS = ("authorization", "bearer", "api_key", "token", "password", "secret",
                      "cookie", "credential", "sensitive_key", "url_userinfo")

# --------------------------------------------------------------------------- text helpers


def _parse_at(value: Any) -> datetime.datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    s = value.strip()
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _cut(value: Any, limit: int = 200) -> str:
    s = "" if value is None else str(value)
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) <= limit:
        return s
    return s[: max(0, limit - 1)].rstrip() + "…"


def _safe_rel(value: Any) -> bool:
    if not isinstance(value, str) or not value or "\\" in value or value.startswith("/"):
        return False
    if re.match(r"^[A-Za-z]:", value):
        return False
    return not any(seg in ("", ".", "..") for seg in value.split("/"))


def _ptr_get(doc: Any, pointer: str) -> Any:
    if pointer == "":
        return doc
    cur = doc
    for raw in pointer[1:].split("/"):
        seg = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, list):
            cur = cur[int(seg)]
        else:
            cur = cur[seg]
    return cur


# --------------------------------------------------------------------------- redaction

_SENSITIVE_WORDS = (r"(?:api[_-]?key|apikey|access[_-]?key|secret[_-]?key|client[_-]?secret|"
                    r"access[_-]?token|refresh[_-]?token|id[_-]?token|token|password|passwd|pwd|secret|"
                    r"authorization|credential|cookie)")
_SECRET_VALUE = (r"(?:\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|"
                 r"(?:Bearer|Basic|Token)\s+[^\s&,;)\]}\"']+|[^\s&,;)\]}\"']+)")
_KV_RE = re.compile(r"(?i)\b(" + _SENSITIVE_WORDS + r")\b(\s*[:=]\s*)(" + _SECRET_VALUE + r")")
_JSON_PAIR_RE = re.compile(r'(?i)("(?:[^"\\]|\\.)*?"\s*:\s*)"((?:\\.|[^"\\])*)"')
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{4,}")
_URL_USERINFO_RE = re.compile(r"(?i)(https?://)([^/\s:@]+):([^/\s@]+)@")


def _pattern_name(word: str) -> str:
    w = str(word).lower().replace("-", "_")
    if "api" in w:
        return "api_key"
    if "token" in w:
        return "token"
    if "pass" in w or w == "pwd":
        return "password"
    if "secret" in w:
        return "secret"
    if "authoriz" in w:
        return "authorization"
    if "cookie" in w:
        return "cookie"
    if "credential" in w:
        return "credential"
    return "sensitive_key"


def _is_sensitive_key(key: Any) -> bool:
    if not isinstance(key, str):
        return False
    k = key.lower().replace("-", "_")
    if k in ("authorization", "password", "passwd", "pwd", "secret", "token", "api_key", "apikey",
             "cookie", "credential", "credentials"):
        return True
    return any(x in k for x in ("password", "passwd", "secret", "token", "api_key", "apikey",
                                "authorization", "credential", "cookie"))


def _redact_string(s: str, path: str, report: list[dict]) -> str:
    def pair(m: re.Match) -> str:
        key = m.group(1)
        cand = key.split(":", 1)[0].strip().strip('"').strip()
        if not _is_sensitive_key(cand) or m.group(2) == "***":
            return m.group(0)
        report.append({"path": path, "pattern": _pattern_name(cand), "replacement": "***"})
        return key + '"***"'

    def kv(m: re.Match) -> str:
        if m.group(3).strip().strip('"').strip("'") == "***":
            return m.group(0)
        report.append({"path": path, "pattern": _pattern_name(m.group(1)), "replacement": "***"})
        return m.group(1) + m.group(2) + "***"

    def bearer(m: re.Match) -> str:
        report.append({"path": path, "pattern": "bearer", "replacement": "***"})
        return "Bearer ***"

    def userinfo(m: re.Match) -> str:
        report.append({"path": path, "pattern": "url_userinfo", "replacement": "***"})
        return m.group(1) + "***@"

    out = _JSON_PAIR_RE.sub(pair, s)
    out = _KV_RE.sub(kv, out)
    out = _BEARER_RE.sub(bearer, out)
    out = _URL_USERINFO_RE.sub(userinfo, out)
    return out


def _redact_obj(value: Any, path: str, report: list[dict]) -> Any:
    if isinstance(value, dict):
        out: dict = {}
        for k, v in value.items():
            kp = path + "." + str(k)
            if _is_sensitive_key(k) and v not in (None, "", [], {}, "***"):
                report.append({"path": kp, "pattern": "sensitive_key", "replacement": "***"})
                out[k] = "***"
            else:
                out[k] = _redact_obj(v, kp, report)
        return out
    if isinstance(value, list):
        return [_redact_obj(v, path + "[" + str(i) + "]", report) for i, v in enumerate(value)]
    if isinstance(value, str):
        return _redact_string(value, path, report)
    return value


def redact_value(value: Any) -> Any:
    """脱敏任意值（用于展开/列表输出），返回新对象，不改入参。"""
    return _redact_obj(value, "$", [])


def scan_leaks(value: Any, path: str = "$") -> list[dict]:
    """干跑脱敏找残留敏感值；空列表=干净。"""
    report: list[dict] = []
    _redact_obj(value, path, report)
    return report


def _scan_text(text: str) -> list[dict]:
    report: list[dict] = []
    _redact_string(text, "$text", report)
    return report


# --------------------------------------------------------------------------- refs


def _ref(kind: str, path: str, pointer: str, obj: Any, *, code: str | None = None,
         message: str | None = None) -> dict:
    return {"kind": kind, "path": path, "pointer": pointer, "digest": digest(obj),
            "code": code, "message": message}


def _file_ref(root: Path, kind: str, relpath: str, pointer: str = "") -> dict | None:
    if not _safe_rel(relpath):
        return None
    p = Path(root) / relpath
    if not p.is_file():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        obj = _ptr_get(raw, pointer)
        return _ref(kind, relpath, pointer, obj)
    except (OSError, ValueError, KeyError, IndexError, TypeError, CanonicalError):
        return None


def _resolve_ref(root: Path, ref: dict, cache: dict | None = None) -> tuple[Any, str]:
    """解析 details ref：安全相对路径 → 文件 → JSON Pointer → canonical digest。
    返回 (对象, "ok") 或 (None, 原因)。"""
    if not isinstance(ref, dict):
        return None, "bad_ref"
    rel = ref.get("path")
    pointer = ref.get("pointer")
    if not _safe_rel(rel) or not isinstance(pointer, str) or not POINTER_RE.fullmatch(pointer):
        return None, "unsafe_path"
    rootr = Path(root).resolve()
    p = Path(root) / rel
    try:
        rp = p.resolve()
        rp.relative_to(rootr)
    except (OSError, ValueError):
        return None, "unsafe_path"
    if not rp.is_file():
        return None, "missing"
    cache = cache if cache is not None else {}
    key = rel
    if key not in cache:
        try:
            cache[key] = json.loads(rp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache[key] = False
    raw = cache[key]
    if raw is False:
        return None, "unreadable"
    try:
        obj = _ptr_get(raw, pointer)
    except (KeyError, IndexError, ValueError, TypeError):
        return None, "pointer_unresolved"
    try:
        dg = digest(obj)
    except CanonicalError:
        return None, "digest_uncomputable"
    if dg != ref.get("digest"):
        return None, "digest_mismatch"
    return obj, "ok"


# --------------------------------------------------------------------------- human wording


def _used_item(kind: str, ident: Any, label: str, acc: list[dict]) -> None:
    if not isinstance(ident, str) or not ident:
        return
    for it in acc:
        if it["kind"] == kind and it["id"] == ident:
            return
    acc.append({"kind": kind, "id": ident, "label": label})


def _timeline_used(e: dict, oid: str) -> list[dict]:
    d = e.get("details") or {}
    kind = e.get("kind")
    acc: list[dict] = []
    _used_item("order", oid, "生产单 " + oid, acc)
    if kind == "run":
        if not d.get("failed"):
            rd = d.get("run_dir")
            _used_item("run", rd, "运行 " + str(rd), acc)
    elif kind == "delivered":
        rid = d.get("receipt_id")
        _used_item("delivery_receipt", rid, "交付回执 " + str(rid), acc)
    elif kind in ("frozen", "unfrozen"):
        fid = d.get("freeze_id")
        _used_item("order_freeze", fid, "冻结记录 " + str(fid), acc)
    elif kind == "merged":
        mid = d.get("merge_id")
        _used_item("order_merge", mid, "合并回执 " + str(mid), acc)
        for key in ("left_order_id", "right_order_id", "base_order_id", "merged_order_id"):
            v = d.get(key)
            _used_item("order", v, "生产单 " + str(v), acc)
    elif kind in ("branched", "adopted", "superseded", "discarded"):
        bid = d.get("branch_id")
        _used_item("order_branch", bid, "支线 " + str(bid), acc)
        for key in ("parent_order_id", "branch_order_id", "from_main_order_id", "to_main_order_id"):
            v = d.get(key)
            _used_item("order", v, "生产单 " + str(v), acc)
    elif kind in ("watch_event", "watch_pending"):
        wid = d.get("watch_id")
        _used_item("watch", wid, "watch " + str(d.get("watch_name") or wid), acc)
        eid = d.get("event_id")
        _used_item("watch_event", eid, "watch 事件 " + str(eid), acc)
        if d.get("new_order_id"):
            _used_item("order", d.get("new_order_id"), "生产单 " + str(d.get("new_order_id")), acc)
    return acc


def _timeline_what(e: dict, oid: str, title: str | None) -> str:
    d = e.get("details") or {}
    kind = e.get("kind")
    detail = _cut(d.get("detail") or "", 200)
    rev = e.get("revision")
    if kind == "created":
        s = "创建了生产单 " + oid
        if title:
            s += "「" + _cut(title, 80) + "」"
        if detail:
            s += "：" + detail
        return s
    if kind == "edited":
        fields = d.get("changed_fields") or []
        if fields:
            return "编辑了生产单 " + oid + "：" + "、".join(str(x) for x in fields)
        return "编辑了生产单 " + oid + ("：" + detail if detail else "")
    if kind == "param_changed":
        fields = d.get("changed_fields") or d.get("param_fields") or []
        if fields:
            return "修改了生产单 " + oid + " 的参数/配方：" + "、".join(str(x) for x in fields)
        return "修改了生产单 " + oid + " 的参数/配方" + ("：" + detail if detail else "")
    if kind == "revised":
        return "把生产单 " + oid + (" 修订到 revision " + str(rev) if rev is not None else " 做了修订") + ("：" + detail if detail else "")
    if kind == "released":
        tail = "：" + detail if detail and not detail.startswith("revision ") else ""
        return "发布了生产单 " + oid + ("（revision " + str(rev) + "）" if rev is not None else "") + tail
    if kind == "closed":
        return "关闭了生产单 " + oid + ("：" + detail if detail else "")
    if kind == "archived":
        return "归档了生产单 " + oid + ("：" + detail if detail else "")
    if kind == "run":
        rd = str(d.get("run_dir") or "运行")
        if d.get("failed"):
            return "运行失败：" + _cut(d.get("error") or "原因未记录", 200)
        st = d.get("run_status")
        if st == "completed":
            return "运行 " + rd + " 完成（全部步骤完成，状态 completed）"
        if st == "awaiting_gate":
            return "运行 " + rd + " 停在 gate 步等待人工确认（状态 awaiting_gate）"
        if st == "stopped":
            return "运行 " + rd + " 未完成，仍有待执行步骤（状态 stopped）"
        return "记录了运行 " + rd + ("（状态 " + str(st) + "）" if st else "")
    if kind == "delivered":
        rid = d.get("receipt_id")
        s = "交付了 " + str(d.get("files_count") if d.get("files_count") is not None else "若干") + " 个文件（回执 " + str(rid) + "）"
        if d.get("receiver"):
            s += " → 接收方 " + _cut(d.get("receiver"), 80)
        if d.get("redelivery_of"):
            s += "（重发 " + str(d.get("redelivery_of")) + "）"
        if d.get("reason"):
            s += "：" + _cut(d.get("reason"), 160)
        return s
    if kind == "merged":
        mid = d.get("merge_id")
        if d.get("role") == "merged":
            return "合并 " + str(mid) + " 生成了生产单 " + oid
        return "作为 " + str(d.get("role")) + " 方参与了合并 " + str(mid) + "（产出 " + str(d.get("merged_order_id")) + "）"
    if kind == "frozen":
        return "冻结了生产单 " + oid + ("：" + _cut(d.get("reason") or "", 160) if d.get("reason") else "")
    if kind == "unfrozen":
        return "解冻了生产单 " + oid + ("：" + _cut(d.get("reason") or "", 160) if d.get("reason") else "")
    if kind == "branched":
        return ("从生产单 " + str(d.get("parent_order_id")) + " 创建了支线 " + str(d.get("branch_id"))
                + "（支线生产单 " + str(d.get("branch_order_id")) + "）")
    if kind == "adopted":
        return ("采纳了支线 " + str(d.get("branch_id")) + "：主线 " + str(d.get("from_main_order_id"))
                + " → " + str(d.get("to_main_order_id")))
    if kind == "superseded":
        return "支线 " + str(d.get("branch_id")) + " 被取代" + ("：" + _cut(d.get("reason") or "", 160) if d.get("reason") else "")
    if kind == "discarded":
        return "丢弃了支线 " + str(d.get("branch_id")) + ("：" + _cut(d.get("reason") or "", 160) if d.get("reason") else "")
    if kind == "watch_event":
        wn = d.get("watch_name") or d.get("watch_id")
        s = "watch " + str(wn) + " 检测到 " + str(d.get("source_kind")) + " " + str(d.get("source")) + " 变化"
        if d.get("new_order_id") and d.get("new_order_id") != oid:
            s += "，派生新生产单 " + str(d.get("new_order_id"))
        if d.get("reason"):
            s += "（" + str(d.get("action") or "触发") + "：" + _cut(d.get("reason"), 120) + "）"
        elif d.get("action"):
            s += "（" + str(d.get("action")) + "）"
        return s
    if kind == "watch_pending":
        return ("生产单 " + oid + " 有待处理的 watch 重跑：来源 " + str(d.get("source"))
                + " 变化（" + _cut(d.get("reason") or "", 120) + "）")
    return _cut(e.get("summary") or "", 240) or ("记录了事件 " + str(kind))


def _timeline_next(e: dict, oid: str) -> str | None:
    d = e.get("details") or {}
    kind = e.get("kind")
    if kind == "created":
        return "补全输入并发布：nf order release " + oid
    if kind in ("edited", "param_changed"):
        return "核对改动后发布：nf order release " + oid
    if kind == "revised":
        return "核对修订内容并发布：nf order release " + oid
    if kind == "released":
        return "运行生产单：nf order run " + oid
    if kind == "run":
        if d.get("failed"):
            return "查看失败原因并修复后重新运行"
        st = d.get("run_status")
        if st == "completed":
            return "检查产物并交付给接收方（交付回执）"
        if st == "awaiting_gate":
            return "人工确认 gate 后继续：nf order resume " + oid
        if st == "stopped":
            return "继续剩余步骤：nf order resume " + oid
        return "检查运行状态后决定是否继续"
    if kind == "delivered":
        return "接收方核对交付回执中的文件"
    if kind == "merged":
        target = d.get("merged_order_id") or oid
        return "检查合并后的生产单并运行：nf order run " + str(target)
    if kind == "frozen":
        return "冻结期间保持只读；需要修改时先解冻（nf order-freeze unfreeze）"
    if kind == "unfrozen":
        return "可以继续编辑或运行"
    if kind == "branched":
        return "检查支线生产单 " + str(d.get("branch_order_id")) + "：nf order show " + str(d.get("branch_order_id"))
    if kind == "adopted":
        return "以主线 " + str(d.get("to_main_order_id")) + " 为准继续"
    if kind == "watch_event":
        if d.get("new_order_id") and d.get("new_order_id") != oid:
            return "检查自动派生的新生产单 " + str(d.get("new_order_id"))
        if d.get("action") == "pending_rerun":
            return "按 pending_rerun 重新运行生产单 " + oid
        return "查看 watch 结果并决定下一步"
    if kind == "watch_pending":
        return "按 pending_rerun 重新运行生产单 " + oid
    return None


def _timeline_tech_kind(e: dict) -> str:
    kind = e.get("kind")
    if kind == "delivered":
        return "delivery_receipt"
    if kind in ("frozen", "unfrozen"):
        return "order_freeze"
    if kind in ("branched", "adopted", "superseded", "discarded"):
        return "order_branch"
    if kind == "merged":
        return "order_merge_receipt"
    if kind == "watch_event":
        return "watch_event"
    if kind == "watch_pending":
        return "watch_pending"
    return "order_history"


def _ptr_get_raw(root: Path, rel: str, pointer: str) -> Any:
    raw = json.loads((Path(root) / rel).read_text(encoding="utf-8"))
    return _ptr_get(raw, pointer)


def _timeline_entry(root: Path, e: dict, oid: str, title: str | None) -> dict:
    d = e.get("details") or {}
    kind = e.get("kind")
    code = None
    message = None
    if kind == "run" and d.get("failed"):
        message = _cut(d.get("error") or "", 400) or None
    ref = _ref(_timeline_tech_kind(e), e["path"], e["pointer"], _ptr_get_raw(root, e["path"], e["pointer"]),
               code=code, message=message)
    related: list[dict] = []
    if e["pointer"] != "":
        fr = _file_ref(root, _timeline_tech_kind(e), e["path"], "")
        if fr and not (fr["path"] == ref["path"] and fr["pointer"] == ref["pointer"]):
            related.append(fr)
    if kind == "run" and isinstance(d.get("run_dir"), str):
        fr = _file_ref(root, "run", str(d["run_dir"]) + "/run.json", "")
        if fr:
            related.append(fr)
    if kind in ("branched", "adopted"):
        bo = d.get("branch_order_id")
        if isinstance(bo, str):
            fr = _file_ref(root, "order", "orders/" + bo + ".json", "")
            if fr:
                related.append(fr)
    return {
        "seq": 0,
        "at": e.get("at"),
        "who": e.get("by"),
        "kind": kind,
        "what": _timeline_what(e, oid, title),
        "used": _timeline_used(e, oid),
        "next": _timeline_next(e, oid),
        "details_ref": ref,
        "related_refs": related,
    }


# --------------------------------------------------------------------------- debug source


def _debug_what(h: dict, s: dict) -> str:
    action = h.get("action")
    step = None
    idx = h.get("step_index")
    if isinstance(idx, int) and 0 <= idx < len(s.get("steps") or []):
        step = s["steps"][idx]
    sid = h.get("step_id") or (step or {}).get("step_id") or "?"
    name = (step or {}).get("name")
    nm = "「" + _cut(name, 60) + "」" if isinstance(name, str) and name.strip() else ""
    if action == "start":
        return "开始了调试会话 " + str(s.get("id"))
    if action == "step":
        if h.get("to_status") == "failed":
            err = h.get("error") or {}
            code = err.get("code") or ""
            msg = _cut(err.get("message") or "", 200)
            return "执行步骤 " + str(sid) + nm + " 失败" + ("：" + (str(code) + " " + msg).strip() if (code or msg) else "")
        if h.get("to_status") == "done":
            return ("执行了步骤 " + str(sid) + nm + "（第 " + str((idx or 0) + 1) + " 步，第 "
                    + str(h.get("attempt") or 1) + " 次尝试）成功")
        return "执行了步骤 " + str(sid) + nm + "（状态 " + str(h.get("to_status")) + "）"
    if action == "skip":
        reason = h.get("skip_reason") or (step or {}).get("skip_reason")
        return "跳过了步骤 " + str(sid) + nm + ("：" + _cut(reason, 120) if reason else "")
    if action == "edit":
        return "修改了调试会话的输入/参数" + ("，从步骤 " + str(sid) + " 重新开始" if h.get("step_id") else "")
    if action == "abort":
        return "中止了调试会话" + ("：" + _cut(h.get("note") or "", 120) if h.get("note") else "")
    return "调试会话记录了 " + str(action) + " 操作"


def _debug_next(h: dict, s: dict) -> str | None:
    sid = s.get("id")
    action = h.get("action")
    status = s.get("status")
    if action == "start":
        return "执行下一步：nf debug-session step " + str(sid) + " --confirm"
    if action == "step":
        if h.get("to_status") == "failed":
            return "查看失败诊断：nf failure-diagnose diagnose --session " + str(sid)
        if h.get("to_status") == "done" and status == "active":
            return "继续下一步：nf debug-session step " + str(sid) + " --confirm"
        if status == "completed":
            return "调试会话已完成，检查产物"
        return "查看会话状态：nf debug-session show " + str(sid)
    if action == "skip":
        return ("继续下一步：nf debug-session step " + str(sid) + " --confirm") if status == "active" else None
    if action == "edit":
        return "重新执行该步骤：nf debug-session step " + str(sid) + " --confirm"
    return None


def _debug_entry(root: Path, s: dict, j: int, h: dict, sid: str) -> dict:
    path = "debug-sessions/" + sid + ".json"
    action = h.get("action")
    if action == "start":
        kind = "debug_started"
    elif action == "step":
        kind = "debug_step_done" if h.get("to_status") == "done" else (
            "debug_step_failed" if h.get("to_status") == "failed" else "debug_other")
    elif action == "skip":
        kind = "debug_step_skipped"
    elif action == "edit":
        kind = "debug_edited"
    elif action == "abort":
        kind = "debug_aborted"
    else:
        kind = "debug_other"
    err = h.get("error") if isinstance(h.get("error"), dict) else {}
    code = err.get("code") if kind == "debug_step_failed" else None
    message = _cut(err.get("message") or "", 400) if kind == "debug_step_failed" else None
    ref = _ref("debug_history", path, "/history/" + str(j), h, code=code, message=message)
    related: list[dict] = []
    idx = h.get("step_index")
    if isinstance(idx, int) and 0 <= idx < len(s.get("steps") or []):
        related.append(_ref("debug_step", path, "/steps/" + str(idx), s["steps"][idx]))
        if kind == "debug_step_failed" and s["steps"][idx].get("error") is not None:
            related.append(_ref("debug_error", path, "/steps/" + str(idx) + "/error", s["steps"][idx]["error"]))
    if action == "start":
        related.append(_ref("debug_source", path, "/source", s["source"]))
    if action == "edit":
        related.append(_ref("debug_slots", path, "/slot_values", s["slot_values"]))
    used: list[dict] = []
    _used_item("debug_session", sid, "调试会话 " + sid, used)
    if action == "start":
        src = s.get("source") or {}
        pid = src.get("id") if isinstance(src.get("id"), str) and src.get("id") else src.get("path")
        if isinstance(pid, str) and pid:
            _used_item("plan", str(pid), "装配计划 " + str(pid), used)
    if h.get("step_id"):
        _used_item("step", str(h.get("step_id")), "步骤 " + str(h.get("step_id")), used)
    return {
        "seq": 0,
        "at": None,
        "who": None,
        "kind": kind,
        "what": _debug_what(h, s),
        "used": used,
        "next": _debug_next(h, s),
        "details_ref": ref,
        "related_refs": related,
    }


# --------------------------------------------------------------------------- assembling


def _render_copy_text(log_id: str, gf: dict, scope: str, flt: dict, entries: list[dict],
                      redaction_count: int) -> str:
    lines = ["人话日志 " + log_id + " · " + scope + " · 共 " + str(len(entries)) + " 条"]
    lines.append("来源: " + gf["kind"] + " " + gf["id"] + " · digest=" + gf["digest"])
    if flt.get("active"):
        parts = []
        if flt.get("kinds"):
            parts.append("kind=" + ",".join(flt["kinds"]))
        if flt.get("limit") is not None:
            parts.append("limit=" + str(flt["limit"]) + "（最近）")
        lines.append("过滤: " + " · ".join(parts))
    if not entries:
        lines.append("（无匹配条目）")
    for e in entries:
        when = e["at"] if e.get("at") else "时间未记录"
        who = e["who"] if e.get("who") else "执行者未记录"
        used = "、".join(u["label"] for u in e.get("used") or []) or "无记录"
        line = (str(e["seq"]) + ". " + when + " · " + who + " · " + e["what"] + " · 用了: " + used)
        if e.get("next"):
            line += " · 下一步: " + e["next"]
        lines.append(line)
    if redaction_count:
        lines.append("已脱敏 " + str(redaction_count) + " 处（敏感值替换为 ***）")
    return "\n".join(lines)


def _filter_obj(kinds: list[str], limit: int | None) -> dict:
    return {"kinds": sorted(kinds), "limit": limit, "active": bool(kinds or limit is not None)}


def _log_id(gf: dict, flt: dict) -> str:
    return "hlg_" + digest({"source_kind": gf["kind"], "source_id": gf["id"],
                           "source_digest": gf["digest"], "filter": flt})[:16]


def _assemble(gf: dict, scope: str, raw_entries: list[dict], flt: dict, issues: list[dict]) -> dict:
    report: list[dict] = []
    entries: list[dict] = []
    for i, e in enumerate(raw_entries):
        red = _redact_obj(e, "$.entries[" + str(i) + "]", report)
        red["seq"] = i + 1
        entries.append(red)
    red_issues = _redact_obj(issues, "$.issues", report)
    log_id = _log_id(gf, flt)
    counts = {"entries": len(entries),
              "by_kind": dict(sorted(Counter(e["kind"] for e in entries).items())),
              "redactions": len(report)}
    copy_text = _render_copy_text(log_id, gf, scope, flt, entries, counts["redactions"])
    before = len(report)
    copy_text = _redact_string(copy_text, "$.copy_text", report)
    if len(report) != before:
        counts["redactions"] = len(report)
    doc: dict[str, Any] = {
        "schema": SCHEMA,
        "id": log_id,
        "generated_from": gf,
        "scope": scope,
        "filter": flt,
        "entries": entries,
        "counts": counts,
        "redactions": report,
        "issues": red_issues,
        "copy_text": copy_text,
    }
    doc["human_log_digest"] = digest(doc)
    return doc


def human_log_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "human_log_digest"})


def _norm_kinds(kinds: Any) -> list[str]:
    if kinds is None:
        return []
    if isinstance(kinds, str):
        raw = kinds.split(",")
    elif isinstance(kinds, (list, tuple, set)):
        raw = []
        for k in kinds:
            raw.extend(str(k).split(","))
    else:
        raise AppError("NF-HL-001", message="--kind 必须是字符串或列表: " + repr(kinds),
                       fix="例如 --kind run --kind delivered", path="$.kind")
    out: list[str] = []
    for k in raw:
        name = str(k).strip()
        if not name:
            continue
        if name not in KINDS:
            raise AppError("NF-HL-001", message="未知事件 kind: " + repr(name) + "（允许：" + "|".join(KINDS) + "）",
                           fix="用 nf human-log show --help 查看；kind 只取真实来源事件类型，不编造", path="$.kind")
        if name not in out:
            out.append(name)
    return sorted(out)


def _norm_limit(limit: Any) -> int | None:
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise AppError("NF-HL-001", message="--limit 必须是 >=1 的整数: " + repr(limit),
                       fix="例如 --limit 5 只保留最近 5 条（过滤后从后取）", path="$.limit")
    return limit


def _map_source_error(exc: AppError) -> AppError:
    code = exc.code or ""
    if code in ("NF-OTL-004", "NF-OTL-002", "NF-DBG-005", "NF-DBG-006"):
        return AppError("NF-HL-005", message=exc.message, fix=exc.fix, path=exc.path)
    if code in ("NF-OTL-003", "NF-DBG-003"):
        return AppError("NF-HL-003", message=exc.message, fix=exc.fix, path=exc.path, result=exc.result)
    if code in ("NF-OTL-007", "NF-DBG-004"):
        return AppError("NF-HL-004", message=exc.message, fix=exc.fix, path=exc.path, result=exc.result)
    return AppError("NF-HL-002", message=exc.message or "来源不可读", fix=exc.fix, path=exc.path, result=exc.result)


def _build_from_timeline(root: Path, oid: str, kinds: list[str], limit: int | None) -> dict:
    try:
        tl = ot.build_timeline(root, oid)
    except AppError as exc:
        raise _map_source_error(exc) from exc
    title = None
    try:
        od = json.loads((root / "orders" / (oid + ".json")).read_text(encoding="utf-8"))
        if isinstance(od.get("title"), str):
            title = od["title"]
    except (OSError, ValueError, AttributeError):
        title = None
    raw = [_timeline_entry(root, e, oid, title) for e in tl.get("entries") or []]
    if kinds:
        raw = [e for e in raw if e["kind"] in kinds]
    if limit is not None:
        raw = raw[-limit:]
    gf = {"kind": "order_timeline", "id": oid, "digest": tl["timeline_digest"], "schema": tl["schema"]}
    issues = [{"source": _cut(i.get("source"), 60), "path": _cut(i.get("path"), 200),
               "code": _cut(i.get("code"), 80), "message": _cut(i.get("message"), 400)}
              for i in tl.get("issues") or []]
    return _assemble(gf, "order:" + oid, raw, _filter_obj(kinds, limit), issues)


def _build_from_debug(root: Path, sid: str, kinds: list[str], limit: int | None) -> dict:
    try:
        s = dbg.load_session(root, ref=sid)
    except AppError as exc:
        raise _map_source_error(exc) from exc
    path = root / "debug-sessions" / (sid + ".json")
    try:
        file_bytes = path.read_bytes()
    except OSError as exc:
        raise AppError("NF-HL-005", message="调试会话文件不可读: " + str(exc), fix=FIX_USE) from exc
    raw = [_debug_entry(root, s, j, h, sid) for j, h in enumerate(s.get("history") or [])]
    if kinds:
        raw = [e for e in raw if e["kind"] in kinds]
    if limit is not None:
        raw = raw[-limit:]
    gf = {"kind": "debug_session", "id": sid, "digest": sha256_hex(file_bytes),
          "schema": s.get("schema") or "nf-debug-session/1"}
    return _assemble(gf, "session:" + sid, raw, _filter_obj(kinds, limit), [])


def build_human_log(root: Path, ref: Any, *, kinds: Any = None, limit: Any = None) -> dict:
    """从真实来源只读生成 nf-human-log/1（不写任何文件）。"""
    root = Path(root)
    k = _norm_kinds(kinds)
    lim = _norm_limit(limit)
    if not isinstance(ref, str) or not ref.strip():
        raise AppError("NF-HL-005", message="需要真实来源 id（po_... 生产单 或 dbg_... 调试会话）",
                       fix="用 nf human-log list 查看可用来源", path="$.target")
    ref = ref.strip()
    if ot.ORDER_ID_RE.fullmatch(ref):
        return _build_from_timeline(root, ref, k, lim)
    if DEBUG_ID_RE.fullmatch(ref):
        return _build_from_debug(root, ref, k, lim)
    raise AppError("NF-HL-005", message="来源 id 不合法或不存在: " + repr(ref),
                   fix="用 nf human-log list 查看可用来源（po_... 生产单 / dbg_... 调试会话）", path="$.target")


# --------------------------------------------------------------------------- validation


def _schema_dir() -> Path:
    return schema_dir() / "human-log"


def _schema_issues(name: str, doc: Any) -> list[str]:
    try:
        from jsonschema import Draft202012Validator  # noqa: PLC0415
    except ImportError:  # pragma: no cover
        return []
    path = _schema_dir() / name
    if not path.is_file():
        return ["schema 缺失: " + str(path)]
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
        errors = sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda x: list(x.absolute_path))
    except Exception as exc:  # noqa: BLE001
        return ["schema 校验异常: " + str(exc)]
    out: list[str] = []
    for e in errors:
        p = "$" + "".join(("[" + str(x) + "]") if isinstance(x, int) else ("." + str(x)) for x in e.absolute_path)
        out.append(p + ": " + e.message)
    return out


def validate_human_log(doc: Any) -> list[dict]:
    """纯记录自洽校验（不读来源）：schema/digest/id/seq/counts/filter/copy_text/脱敏残留。空=合法。"""
    out: list[dict] = []

    def add(path: str, message: str) -> None:
        out.append({"code": "NF-HL-003", "path": path, "message": message})

    if not isinstance(doc, dict):
        add("$", "顶层必须是 JSON object")
        return out
    for m in _schema_issues("nf-human-log.schema.json", doc):
        add("$", m)
    if out:
        return out
    try:
        digest(doc)
    except CanonicalError as exc:
        add("$", "记录不可 canonical: " + str(exc))
        return out
    if doc.get("human_log_digest") != human_log_digest(doc):
        add("$.human_log_digest", "human_log_digest 不符：记录被改或损坏（声明 " + str(doc.get("human_log_digest"))
            + "，复算 " + human_log_digest(doc) + "）")
        return out
    gf = doc["generated_from"]
    flt = doc["filter"]
    if doc.get("id") != _log_id(gf, flt):
        add("$.id", "id 不是按 generated_from + filter 确定性派生")
    entries = doc["entries"]
    if [e["seq"] for e in entries] != list(range(1, len(entries) + 1)):
        add("$.entries", "seq 必须为 1 基连续序号")
    prev = None
    for i, e in enumerate(entries):
        at = e.get("at")
        if at is not None:
            dt = _parse_at(at)
            if dt is None:
                add("$.entries[" + str(i) + "].at", "at 不是可解析 ISO8601 时间: " + repr(at))
            elif prev is not None and dt < prev:
                add("$.entries[" + str(i) + "].at", "entries 未按时间升序")
            else:
                prev = dt
    counts = doc["counts"]
    kinds = dict(sorted(Counter(e["kind"] for e in entries).items()))
    if counts["entries"] != len(entries):
        add("$.counts.entries", "counts.entries 与 entries 数量不一致")
    if counts["by_kind"] != kinds:
        add("$.counts.by_kind", "counts.by_kind 与 entries 重算不一致")
    if counts["redactions"] != len(doc["redactions"]):
        add("$.counts.redactions", "counts.redactions 与 redactions 列表长度不一致")
    if flt["active"] is not bool(flt["kinds"] or flt["limit"] is not None):
        add("$.filter.active", "filter.active 与 kinds/limit 不一致")
    if flt["kinds"] and any(e["kind"] not in flt["kinds"] for e in entries):
        add("$.entries", "过滤后的 entries 含未选 kind")
    if flt["limit"] is not None and len(entries) > flt["limit"]:
        add("$.entries", "entries 数量超过 filter.limit")
    expect_copy = _render_copy_text(doc["id"], gf, doc["scope"], flt, entries, len(doc["redactions"]))
    if doc["copy_text"] != expect_copy:
        add("$.copy_text", "copy_text 与 entries 重算不一致")
    leaks = scan_leaks(doc)
    if leaks:
        add("$", "输出仍含未脱敏敏感值（" + str(len(leaks)) + " 处），首处 path=" + str(leaks[0].get("path")))
    for i, e in enumerate(entries):
        r = e["details_ref"]
        if not _safe_rel(r["path"]) or not POINTER_RE.fullmatch(r["pointer"]):
            add("$.entries[" + str(i) + "].details_ref", "ref path/pointer 不安全")
        for j, rr in enumerate(e.get("related_refs") or []):
            if not _safe_rel(rr["path"]) or not POINTER_RE.fullmatch(rr["pointer"]):
                add("$.entries[" + str(i) + "].related_refs[" + str(j) + "]", "ref path/pointer 不安全")
    return out


def _count_refs(doc: dict) -> int:
    return sum(1 + len(e.get("related_refs") or []) for e in doc.get("entries") or [])


def _resolve_all_refs(root: Path, doc: dict) -> tuple[int, list[dict]]:
    cache: dict = {}
    bad: list[dict] = []
    n = 0
    for e in doc["entries"]:
        refs = [("primary", e["details_ref"])] + [("related", r) for r in e.get("related_refs") or []]
        for role, r in refs:
            n += 1
            obj, why = _resolve_ref(root, r, cache)
            if why != "ok":
                bad.append({"seq": e["seq"], "role": role, "path": r.get("path"), "pointer": r.get("pointer"),
                            "reason": why})
    return n, bad


# --------------------------------------------------------------------------- show


def _expand_entries(root: Path, doc: dict) -> list[dict]:
    cache: dict = {}
    expanded: list[dict] = []
    for e in doc["entries"]:
        items: list[dict] = []
        refs = [("primary", e["details_ref"])] + [("related", r) for r in e.get("related_refs") or []]
        for role, r in refs:
            obj, why = _resolve_ref(root, r, cache)
            items.append({"role": role, "kind": r["kind"], "path": r["path"], "pointer": r["pointer"],
                          "digest": r["digest"], "code": r["code"], "message": r["message"],
                          "verified": why == "ok", "resolved": redact_value(obj) if obj is not None else None})
        expanded.append({"seq": e["seq"], "refs": items})
    return expanded


def show_human_log(root: Path, ref: Any, *, kinds: Any = None, limit: Any = None, expand: bool = False) -> dict:
    root = Path(root)
    doc = build_human_log(root, ref, kinds=kinds, limit=limit)
    issues = validate_human_log(doc)
    if issues:
        raise AppError("NF-HL-002", message="人话日志自检失败：" + issues[0]["message"], fix=FIX_USE,
                       path=issues[0].get("path"), result={"issues": issues})
    n, bad = _resolve_all_refs(root, doc)
    if bad:
        raise AppError("NF-HL-002", message="来源引用无法解析（" + str(len(bad)) + " 条）：" + str(bad[0]),
                       fix="来源已变或损坏；重新生成前先检查来源", result={"issues": bad})
    expanded = _expand_entries(root, doc) if expand else []
    checks = {"schema": True, "human_log_digest": True, "id": True, "counts": True,
              "copy_text": True, "redaction_clean": True, "refs_resolve": True}
    view: dict[str, Any] = {
        "schema": SHOW_SCHEMA,
        "id": doc["id"],
        "human_log_digest": doc["human_log_digest"],
        "document": doc,
        "expand": bool(expand),
        "expanded": expanded,
        "checks": checks,
        "refs_checked": n,
    }
    view["show_digest"] = digest(view)
    return view


def render_show_human(view: dict) -> str:
    doc = view["document"]
    gf = doc["generated_from"]
    lines = [
        "人话日志 " + doc["id"] + " · " + doc["scope"] + " · " + str(doc["counts"]["entries"]) + " 条",
        "来源: " + gf["kind"] + " " + gf["id"] + " · digest=" + gf["digest"],
        "human_log_digest=" + doc["human_log_digest"] + " · show_digest=" + view["show_digest"],
        "",
        doc["copy_text"],
    ]
    if view.get("expand"):
        lines.append("")
        lines.append("技术细节（--expand，原始对象已脱敏）：")
        for ex in view.get("expanded") or []:
            for r in ex["refs"]:
                head = ("  [" + str(ex["seq"]) + "] " + r["role"] + " " + r["kind"] + " "
                        + r["path"] + "#" + r["pointer"] + " · digest=" + str(r["digest"])
                        + " · verified=" + str(r["verified"]).lower())
                if r.get("code") is not None:
                    head += " · code=" + str(r["code"])
                if r.get("message") is not None:
                    head += " · message=" + str(r["message"])
                lines.append(head)
                lines.append("      " + json.dumps(r["resolved"], ensure_ascii=False, sort_keys=True))
    if doc.get("issues"):
        lines.append("")
        lines.append("来源问题 " + str(len(doc["issues"])) + " 条（详见 --json issues[]）")
    return "\n".join(lines)


# --------------------------------------------------------------------------- verify


def _verify_result(mode: str, doc: dict, checks: dict, refs_checked: int) -> dict:
    res: dict[str, Any] = {
        "schema": VERIFY_SCHEMA,
        "verified": True,
        "issues": [],
        "id": doc["id"],
        "mode": mode,
        "human_log_digest": doc["human_log_digest"],
        "source_digest": doc["generated_from"]["digest"],
        "entries_checked": len(doc["entries"]),
        "refs_checked": refs_checked,
        "redaction_count": doc["counts"]["redactions"],
        "checks": checks,
    }
    res["verify_digest"] = digest(res)
    return res


def _issues_error(issues: list[dict], message: str, *, result_extra: dict | None = None) -> AppError:
    res: dict[str, Any] = {"verified": False, "issues": issues}
    if result_extra:
        res.update(result_extra)
    return AppError("NF-HL-003", message=message + "（" + str(issues[0].get("message") if issues else "") + "）",
                    fix="不要手改人话日志/诊断包；重新用 nf human-log show/export 生成",
                    path=issues[0].get("path") if issues else None, result=res)


def _check_live(root: Path, doc: dict, gf: dict, flt: dict) -> dict:
    try:
        live = build_human_log(root, gf["id"], kinds=flt["kinds"] or None, limit=flt["limit"])
    except AppError as exc:
        if exc.code in ("NF-HL-005", "NF-HL-004", "NF-HL-003"):
            raise AppError("NF-HL-004", message="人话日志 stale：来源已变化/缺失（" + (exc.message or "") + "）",
                           fix="重新运行 nf human-log show 生成当前人话日志；旧快照保留为 stale 证据，不自动修复",
                           path="$.generated_from", result={"verified": False, "stale": True}) from exc
        raise
    if live["human_log_digest"] != doc["human_log_digest"] or live["generated_from"]["digest"] != gf["digest"]:
        raise AppError("NF-HL-004",
                       message="人话日志 stale：来源已变化（快照 digest=" + str(gf["digest"]) + "，当前=" + str(live["generated_from"]["digest"]) + "）",
                       fix="重新运行 nf human-log show 生成当前人话日志；旧快照保留为 stale 证据，不自动修复",
                       path="$.generated_from.digest",
                       result={"verified": False, "stale": True, "snapshot_digest": doc["human_log_digest"],
                               "live_digest": live["human_log_digest"]})
    return live


def verify_live(root: Path, ref: Any, *, kinds: Any = None, limit: Any = None) -> dict:
    root = Path(root)
    doc = build_human_log(root, ref, kinds=kinds, limit=limit)
    issues = validate_human_log(doc)
    if issues:
        raise _issues_error(issues, "人话日志自检失败")
    n, bad = _resolve_all_refs(root, doc)
    if bad:
        raise AppError("NF-HL-002", message="来源引用无法解析：" + str(bad[0]), fix="检查来源文件", result={"issues": bad})
    checks = {"schema": True, "human_log_digest": True, "id": True, "counts": True, "copy_text": True,
              "redaction_clean": True, "refs_resolve": True, "live_digest_matches": True}
    return _verify_result("live", doc, checks, n)


def _read_json_file_strict(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AppError("NF-HL-003", message="人话日志文件不是合法 JSON（可能被改）: " + path.name + ": " + str(exc),
                       fix="重新用 nf human-log show 保存快照；不要手改快照", path=str(path)) from exc


def verify_snapshot(root: Path, path: Any) -> dict:
    root = Path(root)
    p = Path(str(path)).expanduser()
    if not p.is_file():
        raise AppError("NF-HL-005", message="人话日志快照不存在: " + str(p),
                       fix="给 nf human-log show --json 保存的真实 JSON 路径", path=str(p))
    doc = _read_json_file_strict(p)
    issues = validate_human_log(doc)
    if issues:
        raise _issues_error(issues, "人话日志快照 tamper/结构不符")
    gf = doc["generated_from"]
    flt = doc["filter"]
    _check_live(root, doc, gf, flt)
    n, bad = _resolve_all_refs(root, doc)
    if bad:
        raise AppError("NF-HL-003", message="人话日志 ref 校验失败（" + str(len(bad)) + " 条）：" + str(bad[0]),
                       fix="来源对象与快照引用不符；重新生成快照", path=bad[0].get("path"),
                       result={"verified": False, "issues": bad})
    checks = {"schema": True, "human_log_digest": True, "id": True, "counts": True, "copy_text": True,
              "redaction_clean": True, "refs_resolve": True, "live_digest_matches": True}
    return _verify_result("snapshot", doc, checks, n)


# --------------------------------------------------------------------------- pack


def _role_for(name: str) -> str:
    if name == "log.json":
        return "human_log"
    if name == "README.md":
        return "readme"
    if name == "source-summary.json":
        return "source_summary"
    return "other"


def _source_summary(doc: dict) -> dict:
    return {
        "schema": SOURCE_SUMMARY_SCHEMA,
        "generated_from": doc["generated_from"],
        "scope": doc["scope"],
        "filter": doc["filter"],
        "entries": [{"seq": e["seq"], "kind": e["kind"], "what": e["what"], "next": e["next"]} for e in doc["entries"]],
        "issues": doc["issues"],
    }


def render_readme(doc: dict) -> str:
    gf = doc["generated_from"]
    lines = [
        "# 人话日志诊断包 · " + doc["id"],
        "",
        "- 来源：" + gf["kind"] + " | " + gf["id"],
        "- 来源摘要：" + gf["digest"],
        "- human_log_digest：" + doc["human_log_digest"],
        "- 条目：" + str(doc["counts"]["entries"]) + " · 已脱敏：" + str(doc["counts"]["redactions"]) + " 处（敏感值替换为 ***）",
        "- 范围：" + doc["scope"],
        "",
        "## 人话日志",
        "",
        doc["copy_text"],
        "",
    ]
    if doc.get("issues"):
        lines += ["## 来源问题", ""]
        for it in doc["issues"]:
            lines.append("- [" + str(it.get("code")) + "] " + str(it.get("path")) + " " + str(it.get("message")))
        lines.append("")
    lines += ["## 如何验证", "",
              "把本目录（或 .zip 解压后的目录）交给 nf human-log verify --pack <目录或 zip>：",
              "逐文件 sha256、manifest_digest、log.json 的 human_log_digest、脱敏残留都会被复核；",
              "任何文件被改会失败（NF-HL-003）。show --expand 可展开 log.json 中每个 details_ref 的",
              "path/pointer/digest（对原始来源只读解析，不改源）。", ""]
    return "\n".join(lines)


def _pack_files(doc: dict, with_source_summary: bool) -> dict[str, bytes]:
    files: dict[str, bytes] = {
        "log.json": canonical_bytes(doc),
        "README.md": render_readme(doc).encode("utf-8"),
    }
    if with_source_summary:
        files["source-summary.json"] = canonical_bytes(_source_summary(doc))
    return files


def _manifest_for(doc: dict, files: dict[str, bytes]) -> dict:
    rows = []
    for name in sorted(files):
        data = files[name]
        rows.append({"path": name, "role": _role_for(name), "sha256": sha256_hex(data), "bytes": len(data)})
    findings = 0
    for name, data in files.items():
        findings += len(_scan_text(data.decode("utf-8", errors="ignore")))
    if findings:
        raise AppError("NF-HL-003", message="诊断包脱敏自检失败：仍含未脱敏敏感值（" + str(findings) + " 处），拒绝导出",
                       fix="不要导出含密钥的内容；这是实现缺陷，请修复脱敏规则后再导出", result={"leak_findings": findings})
    m: dict[str, Any] = {
        "schema": MANIFEST_SCHEMA,
        "pack_id": "hlp_" + digest({"human_log_digest": doc["human_log_digest"], "files": rows})[:16],
        "human_log_digest": doc["human_log_digest"],
        "log_id": doc["id"],
        "source": {"kind": doc["generated_from"]["kind"], "id": doc["generated_from"]["id"],
                   "digest": doc["generated_from"]["digest"]},
        "files": rows,
        "redactions": {"count": doc["counts"]["redactions"], "report": doc["redactions"],
                       "leak_scan": {"checked": True, "files_scanned": len(files), "findings": 0}},
    }
    m["manifest_digest"] = digest(m)
    return m


def _zip_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, files[name])
    return buf.getvalue()


def _atomic_write_file(out: Path, data: bytes) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".hlpack-", dir=str(out.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, out)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _atomic_write_dir(out: Path, files: dict[str, bytes]) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=".hlpack-", dir=str(out.parent))
    try:
        for name, data in files.items():
            (Path(tmp) / name).write_bytes(data)
        os.replace(tmp, out)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def _validate_out(root: Path, out: Any) -> Path:
    if out is None or not str(out).strip():
        raise AppError("NF-HL-006", message="export 需要显式 --out <目录|.zip>（未写任何文件）",
                       fix="例如 nf human-log --root <root> export po_... --out ./hl-pack --confirm", path="$.out")
    raw = str(out).strip()
    p = Path(raw).expanduser()
    if any(part == ".." for part in p.parts):
        raise AppError("NF-HL-006", message="--out 不允许 .. 路径穿越: " + repr(raw), fix="给一个明确的新目录/zip 路径；未写任何文件", path="$.out")
    try:
        rp = p.resolve()
    except OSError as exc:
        raise AppError("NF-HL-006", message="--out 路径无法解析: " + str(exc), fix="给一个明确的新目录/zip 路径", path="$.out") from exc
    rootr = Path(root).resolve()
    if rp == rootr or rootr in rp.parents:
        raise AppError("NF-HL-006", message="--out 不能位于来源数据根内（保证源区不被写）: " + str(rp),
                       fix="把诊断包导出到数据根之外的新目录/zip；未写任何文件", path="$.out")
    if rp == Path(rp.anchor) or rp.parent == rp:
        raise AppError("NF-HL-006", message="--out 不能是盘符/文件系统根: " + str(rp), fix="给一个明确的新目录/zip 路径", path="$.out")
    if rp.exists():
        raise AppError("NF-HL-006", message="--out 已存在，拒绝覆盖: " + str(rp),
                       fix="换一个新的 --out 目录/zip 路径；已有包用 nf human-log verify --pack 校验；未写任何文件", path="$.out")
    return rp


def export_human_log(root: Path, ref: Any, out: Any, *, kinds: Any = None, limit: Any = None,
                     confirm: bool = False, with_source_summary: bool = False) -> dict:
    root = Path(root)
    if not confirm:
        raise AppError("NF-HL-006", message="export 写诊断包需要显式 --confirm（未写任何文件）",
                       fix="确认 --out 位置后加 --confirm；只写新目录/zip，不改来源", path="$.confirm")
    rp = _validate_out(root, out)
    doc = build_human_log(root, ref, kinds=kinds, limit=limit)
    issues = validate_human_log(doc)
    if issues:
        raise _issues_error(issues, "人话日志生成结果自检失败")
    n, bad = _resolve_all_refs(root, doc)
    if bad:
        raise AppError("NF-HL-002", message="来源引用无法解析：" + str(bad[0]), fix="检查来源文件", result={"issues": bad})
    files = _pack_files(doc, with_source_summary)
    manifest = _manifest_for(doc, files)
    members = dict(files)
    members["manifest.json"] = canonical_bytes(manifest)
    is_zip = rp.name.lower().endswith(".zip")
    try:
        if is_zip:
            _atomic_write_file(rp, _zip_bytes(members))
        else:
            _atomic_write_dir(rp, members)
    except OSError as exc:
        raise AppError("NF-HL-006", message="写入诊断包失败（已清理临时文件）: " + str(exc),
                       fix="检查 --out 路径权限/磁盘后换新路径重试", path="$.out") from exc
    try:
        v = verify_pack(rp)
    except AppError:
        try:
            if rp.is_dir():
                shutil.rmtree(rp, ignore_errors=True)
            elif rp.exists():
                rp.unlink()
        except OSError:
            pass
        raise
    res: dict[str, Any] = {
        "schema": EXPORT_SCHEMA,
        "id": doc["id"],
        "pack_id": manifest["pack_id"],
        "out": str(rp),
        "format": "zip" if is_zip else "directory",
        "written": True,
        "files": manifest["files"],
        "manifest_digest": manifest["manifest_digest"],
        "human_log_digest": doc["human_log_digest"],
        "entry_count": len(doc["entries"]),
        "redaction_count": doc["counts"]["redactions"],
        "verified": True,
        "verify": {"verified": v["verified"], "checks": v["checks"], "verify_digest": v["verify_digest"]},
    }
    res["export_digest"] = digest(res)
    return res


def _safe_member(name: str) -> bool:
    if not isinstance(name, str) or not name or "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return False
    return not any(seg in ("", ".", "..") for seg in name.split("/"))


def _read_zip_members(p: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    try:
        zf = zipfile.ZipFile(p, "r")
    except (OSError, zipfile.BadZipFile) as exc:
        raise AppError("NF-HL-003", message="诊断包 zip 无法读取（坏包或被改）: " + str(exc),
                       fix="重新用 nf human-log export 导出；不要手改 zip", path=str(p)) from exc
    with zf:
        for info in zf.infolist():
            name = info.filename
            if name.endswith("/"):
                continue
            if not _safe_member(name):
                raise AppError("NF-HL-007", message="诊断包 zip 含不安全成员路径: " + repr(name),
                               fix="拒绝校验该包；重新 export 生成干净诊断包", path=str(p))
            if info.flag_bits & 0x1:
                raise AppError("NF-HL-003", message="诊断包 zip 含加密成员，拒绝校验: " + name, fix="重新 export", path=str(p))
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                raise AppError("NF-HL-007", message="诊断包 zip 含符号链接成员: " + name, fix="拒绝校验该包；重新 export", path=str(p))
            if name in out:
                raise AppError("NF-HL-003", message="诊断包 zip 含重名成员: " + name, fix="重新 export", path=str(p))
            if info.file_size > 64 * 1024 * 1024:
                raise AppError("NF-HL-003", message="诊断包 zip 成员过大，拒绝校验: " + name, fix="重新 export", path=str(p))
            try:
                out[name] = zf.read(info)
            except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
                raise AppError("NF-HL-003", message="诊断包 zip 成员损坏: " + name + ": " + str(exc),
                               fix="重新 export", path=str(p)) from exc
    return out


def _read_pack_members(p: Path) -> dict[str, bytes]:
    if p.is_dir():
        if p.is_symlink():
            raise AppError("NF-HL-007", message="诊断包目录是符号链接，拒绝校验: " + str(p), fix="给真实目录", path=str(p))
        members: dict[str, bytes] = {}
        for child in sorted(p.rglob("*")):
            rel = child.relative_to(p).as_posix()
            if child.is_symlink():
                raise AppError("NF-HL-007", message="诊断包含符号链接，拒绝校验: " + rel,
                               fix="拒绝校验该包；重新 export 生成干净诊断包", path=str(p))
            if child.is_dir():
                continue
            if not _safe_member(rel):
                raise AppError("NF-HL-007", message="诊断包含不安全路径: " + repr(rel), fix="重新 export", path=str(p))
            members[rel] = child.read_bytes()
        return members
    if p.is_file() and p.name.lower().endswith(".zip"):
        return _read_zip_members(p)
    raise AppError("NF-HL-005", message="诊断包不存在或不是目录/.zip: " + str(p),
                   fix="给 nf human-log export 生成的目录或 .zip 路径", path=str(p))


def verify_pack(pack_path: Any) -> dict:
    """自包含强校验诊断包（不依赖来源数据根）：manifest/文件 sha256/文件集合/记录自洽/脱敏残留/README parity。"""
    p = Path(str(pack_path)).expanduser()
    if not p.exists():
        raise AppError("NF-HL-005", message="诊断包不存在: " + str(p), fix="给 export 生成的目录或 .zip 路径", path=str(p))
    members = _read_pack_members(p)
    if "manifest.json" not in members:
        raise AppError("NF-HL-003", message="诊断包缺 manifest.json（包被改/不完整）", fix="重新 export", path=str(p))
    try:
        manifest = json.loads(members["manifest.json"].decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise AppError("NF-HL-003", message="诊断包 manifest.json 不是合法 JSON: " + str(exc), fix="重新 export", path=str(p)) from exc
    ms = _schema_issues("nf-human-log-manifest.schema.json", manifest)
    if ms:
        raise _issues_error([{"code": "NF-HL-003", "path": "$.manifest", "message": m} for m in ms],
                            "诊断包 manifest 结构不符（tamper/损坏）")
    if manifest.get("manifest_digest") != digest({k: v for k, v in manifest.items() if k != "manifest_digest"}):
        raise _issues_error([{"code": "NF-HL-003", "path": "$.manifest.manifest_digest", "message": "manifest_digest 不符（manifest 被改）"}],
                            "诊断包 manifest tamper")
    files = manifest["files"]
    names = [f["path"] for f in files]
    if len(set(names)) != len(names):
        raise _issues_error([{"code": "NF-HL-003", "path": "$.manifest.files", "message": "manifest files 路径重复"}], "诊断包 manifest tamper")
    actual = set(members) - {"manifest.json"}
    if set(names) != actual:
        missing_ = sorted(set(names) - actual)
        extra = sorted(actual - set(names))
        raise _issues_error([{"code": "NF-HL-003", "path": "$.manifest.files",
                              "message": "诊断包文件集合不符：缺少=" + str(missing_) + " 多出=" + str(extra)}],
                            "诊断包文件缺失/多出（tamper）")
    for f in files:
        data = members[f["path"]]
        if sha256_hex(data) != f["sha256"] or len(data) != f["bytes"]:
            raise _issues_error([{"code": "NF-HL-003", "path": "$.files." + f["path"],
                                  "message": "文件 sha256/bytes 与 manifest 不符: " + f["path"]}],
                                "诊断包文件被改（tamper）")
    roles = {f["path"]: f["role"] for f in files}
    if roles.get("log.json") != "human_log" or roles.get("README.md") != "readme":
        raise _issues_error([{"code": "NF-HL-003", "path": "$.manifest.files", "message": "缺少 human_log/readme 角色"}], "诊断包 manifest tamper")
    try:
        doc = json.loads(members["log.json"].decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise AppError("NF-HL-003", message="诊断包 log.json 不是合法 JSON: " + str(exc), fix="重新 export", path=str(p)) from exc
    issues = validate_human_log(doc)
    if issues:
        raise _issues_error(issues, "诊断包 log.json tamper/结构不符")
    gf = doc["generated_from"]
    if manifest["human_log_digest"] != doc["human_log_digest"] or manifest["log_id"] != doc["id"]:
        raise _issues_error([{"code": "NF-HL-003", "path": "$.manifest.human_log_digest", "message": "manifest 与 log.json 的 digest/id 不符"}],
                            "诊断包 manifest 与日志不一致（tamper）")
    if manifest["source"] != {"kind": gf["kind"], "id": gf["id"], "digest": gf["digest"]}:
        raise _issues_error([{"code": "NF-HL-003", "path": "$.manifest.source", "message": "manifest.source 与 log.json.generated_from 不符"}],
                            "诊断包 manifest 来源不符（tamper）")
    if manifest["redactions"]["count"] != doc["counts"]["redactions"] or manifest["redactions"]["report"] != doc["redactions"]:
        raise _issues_error([{"code": "NF-HL-003", "path": "$.manifest.redactions", "message": "manifest 脱敏报告与 log.json 不一致"}],
                            "诊断包脱敏报告 tamper")
    expect_pack = "hlp_" + digest({"human_log_digest": doc["human_log_digest"],
                                   "files": manifest["files"]})[:16]
    if manifest["pack_id"] != expect_pack:
        raise _issues_error([{"code": "NF-HL-003", "path": "$.manifest.pack_id", "message": "pack_id 不是确定性派生"}], "诊断包 manifest tamper")
    leak_rows: list[dict] = []
    for name, data in members.items():
        for hit in _scan_text(data.decode("utf-8", errors="ignore")):
            leak_rows.append({"path": name, "pattern": hit["pattern"], "at": hit["path"]})
    if leak_rows:
        raise _issues_error([{"code": "NF-HL-003", "path": "$.pack", "message": "诊断包仍含未脱敏敏感值: "
                              + json.dumps(leak_rows[:3], ensure_ascii=False)}], "诊断包脱敏校验失败")
    readme = members["README.md"].decode("utf-8", errors="replace")
    if doc["copy_text"] not in readme or doc["human_log_digest"] not in readme:
        raise _issues_error([{"code": "NF-HL-003", "path": "$.README.md", "message": "README 未包含与 log.json 一致的人话日志"}],
                            "诊断包 README parity 不符（tamper）")
    if not manifest["redactions"]["leak_scan"]["checked"] or manifest["redactions"]["leak_scan"]["findings"] != 0:
        raise _issues_error([{"code": "NF-HL-003", "path": "$.manifest.redactions.leak_scan", "message": "manifest leak_scan 未标记 0 findings"}],
                            "诊断包 manifest tamper")
    if "source-summary.json" in members and roles.get("source-summary.json") != "source_summary":
        raise _issues_error([{"code": "NF-HL-003", "path": "$.manifest.files", "message": "source-summary 角色不符"}], "诊断包 manifest tamper")
    checks = {"schema": True, "human_log_digest": True, "manifest_digest": True, "files_sha256": True,
              "file_set": True, "redaction_clean": True, "log_record": True, "log_matches_manifest": True,
              "readme_parity": True}
    return _verify_result("pack", doc, checks, _count_refs(doc))


# --------------------------------------------------------------------------- list


def list_sources(root: Path) -> dict:
    root = Path(root)
    orders: list[dict] = []
    sessions: list[dict] = []
    od = root / "orders"
    if od.is_dir():
        for p in sorted(od.glob("po_*.json")):
            if not p.is_file() or not ot.ORDER_ID_RE.fullmatch(p.stem):
                continue
            title = None
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(raw.get("title"), str):
                    title = redact_value(raw["title"])
            except (OSError, ValueError, AttributeError):
                title = None
            orders.append({"id": p.stem, "title": title})
    sd = root / "debug-sessions"
    if sd.is_dir():
        for p in sorted(sd.glob("dbg_*.json")):
            if not p.is_file() or not DEBUG_ID_RE.fullmatch(p.stem):
                continue
            status = None
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(raw.get("status"), str):
                    status = raw["status"]
            except (OSError, ValueError, AttributeError):
                status = None
            sessions.append({"id": p.stem, "status": status})
    res: dict[str, Any] = {"schema": LIST_SCHEMA, "orders": orders, "sessions": sessions,
                           "count": len(orders) + len(sessions)}
    res["list_digest"] = digest(res)
    return res
