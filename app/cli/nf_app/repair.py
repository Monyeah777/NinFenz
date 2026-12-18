"""V7-15 自动修复候选引擎（纯 Python）：nf-repair-session/1 + nf-repair-candidate/1。

流程：plan（目标 JSON 文档 + 门 issues → 确定性候选 + 预览，只写 <root>/repair-sessions/ 与会话内嵌快照/原字节快照，目标字节不变）
→ accept（逐条显式 --confirm，只替换 target_path 处值，写目标与 receipt）| reject（保留 reason，不改目标）
→ undo（全部 applied 恢复原快照字节，候选回到 proposed，历史保留）→ show/list/verify。
无来源/无匹配/无默认/无上限 → state=unapplicable（why/basis 说明，不编造，不可 accept）。
tamper→NF-RPR-003 exit 3；目标 stale→NF-RPR-004 exit 3；语义→NF-RPR-002 exit 1；结构→NF-RPR-001 exit 1。
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import JsonParseError, digest, loads_strict, sha256_hex
from .errors import AppError
from .paths import schema_dir

SESSION_SCHEMA = "nf-repair-session/1"
CANDIDATE_SCHEMA = "nf-repair-candidate/1"
VERIFY_SCHEMA = "nf-repair-verify/1"
SESSIONS_DIR = "repair-sessions"
KINDS = ("add_alt", "fix_link", "adjust_length", "fill_required")
ISSUE_KEYS = {"id", "kind", "code", "path", "message", "hint"}
HINT_KEYS = {"alt", "target_id", "max_length", "value"}
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
ID_RE = re.compile(r"^rps_[a-z0-9][a-z0-9_-]{3,63}$")
ISSUE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
_VALIDATORS: dict[str, Any] = {}


def _bad(code: str, message: str, fix: str, path: str | None = None, result: Any = None) -> AppError:
    return AppError(code, message=message, fix=fix, path=path, result=result)


def _validator(name: str):
    if name not in _VALIDATORS:
        from jsonschema import Draft202012Validator
        path = schema_dir() / "repair" / name
        _VALIDATORS[name] = Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))
    return _VALIDATORS[name]


def _schema_errors(name: str, doc: Any) -> list[dict]:
    out = []
    for err in _validator(name).iter_errors(doc):
        out.append({"path": "/" + "/".join(str(x).replace("~", "~0").replace("/", "~1") for x in err.absolute_path), "message": err.message})
    out.sort(key=lambda e: (e["path"], e["message"]))
    return out


def _without(obj: dict, keys: tuple[str, ...]) -> dict:
    return {k: v for k, v in obj.items() if k not in keys}


def _session_digest(session: dict) -> str:
    return digest(_without(session, ("session_digest",)))


# ------------------------------------------------------------------ JSON Pointer
def _esc(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def _parse_dollar(raw: str) -> list[str]:
    tokens: list[str] = []
    i = 1
    while i < len(raw):
        ch = raw[i]
        if ch == ".":
            m = re.match(r"\.([A-Za-z0-9_\-]+)", raw[i:])
            if not m:
                raise ValueError("$.路径 非法：%r" % raw)
            tokens.append(m.group(1))
            i += len(m.group(0))
        elif ch == "[":
            m = re.match(r"\[([0-9]+)\]", raw[i:])
            if not m:
                raise ValueError("$.路径 数组下标非法：%r" % raw)
            tokens.append(m.group(1))
            i += len(m.group(0))
        else:
            raise ValueError("$.路径 非法：%r" % raw)
    return tokens


def pointer_tokens(ptr: Any) -> list[str]:
    if not isinstance(ptr, str) or not ptr:
        raise ValueError("pointer 必须是非空字符串")
    if ptr == "$":
        return []
    if ptr.startswith("$"):
        return _parse_dollar(ptr)
    if not ptr.startswith("/"):
        raise ValueError("pointer 必须以 / 或 $. 开头：%r" % ptr)
    raw_tokens = ptr[1:].split("/")
    for raw in raw_tokens:
        if re.search(r"~(?![01])", raw):
            raise ValueError("pointer 中 ~ 只能作为 ~0/~1 转义：%r" % ptr)
    return [t.replace("~1", "/").replace("~0", "~") for t in raw_tokens]


def normalize_pointer(ptr: Any) -> str:
    tokens = pointer_tokens(ptr)
    if not tokens:
        raise ValueError("pointer 不能指向根（至少一个字段/下标）")
    return "/" + "/".join(_esc(t) for t in tokens)


def _tokens_to_pointer(tokens: list[str]) -> str:
    return "" if not tokens else "/" + "/".join(_esc(t) for t in tokens)


def _is_index(tok: str) -> bool:
    return bool(re.fullmatch(r"0|[1-9][0-9]*", tok))


def _get_at(doc: Any, ptr: str) -> tuple[bool, Any]:
    cur = doc
    for tok in pointer_tokens(ptr):
        if isinstance(cur, dict):
            if tok not in cur:
                return False, None
            cur = cur[tok]
        elif isinstance(cur, list):
            if not _is_index(tok) or int(tok) >= len(cur):
                return False, None
            cur = cur[int(tok)]
        else:
            return False, None
    return True, cur


def _parent_of(doc: Any, ptr: str) -> tuple[Any, str, str]:
    tokens = pointer_tokens(ptr)
    if not tokens:
        raise ValueError("pointer 不能指向根")
    cur = doc
    for tok in tokens[:-1]:
        if isinstance(cur, dict) and tok in cur:
            cur = cur[tok]
        elif isinstance(cur, list) and _is_index(tok) and int(tok) < len(cur):
            cur = cur[int(tok)]
        else:
            raise ValueError("pointer 父路径不存在：%s" % ptr)
    if not isinstance(cur, (dict, list)):
        raise ValueError("pointer 父级不是对象/数组：%s" % ptr)
    return cur, tokens[-1], _tokens_to_pointer(tokens[:-1])


def _apply_op(doc: dict, ptr: str, op: str, value: Any) -> dict:
    new = copy.deepcopy(doc)
    parent, key, _ = _parent_of(new, ptr)
    if op == "add":
        if not isinstance(parent, dict):
            raise ValueError("add 只能加到对象字段：%s" % ptr)
        if key in parent:
            raise ValueError("add 目标字段已存在：%s" % ptr)
        parent[key] = copy.deepcopy(value)
    elif op == "set":
        if isinstance(parent, dict):
            if key not in parent:
                raise ValueError("set 目标字段不存在：%s" % ptr)
            parent[key] = copy.deepcopy(value)
        elif isinstance(parent, list):
            if not _is_index(key) or int(key) >= len(parent):
                raise ValueError("set 数组下标不存在：%s" % ptr)
            parent[int(key)] = copy.deepcopy(value)
        else:  # pragma: no cover - _parent_of 已保证
            raise ValueError("set 父级非法：%s" % ptr)
    else:
        raise ValueError("未知操作 %r" % op)
    return new


def _diff_paths(a: Any, b: Any, prefix: str = "") -> set[str]:
    if a == b:
        return set()
    if isinstance(a, dict) and isinstance(b, dict):
        out: set[str] = set()
        for k in set(a) | set(b):
            p = prefix + "/" + _esc(k)
            if k not in a or k not in b:
                out.add(p)
            else:
                out |= _diff_paths(a[k], b[k], p)
        return out
    if isinstance(a, list) and isinstance(b, list):
        out = set()
        for i in range(max(len(a), len(b))):
            p = prefix + "/" + str(i)
            if i >= len(a) or i >= len(b):
                out.add(p)
            else:
                out |= _diff_paths(a[i], b[i], p)
        return out
    return {prefix}


# ------------------------------------------------------------------ inputs
def _clean_text(value: Any, flag: str, *, max_len: int = 100, required: bool = True) -> str | None:
    if value is None:
        if required:
            raise _bad("NF-RPR-006", "--%s 不能为空；未写任何文件" % flag, "给非空 --%s" % flag, path="$")
        return None
    if not isinstance(value, str):
        raise _bad("NF-RPR-006", "--%s 必须是字符串；未写任何文件" % flag, "检查 --%s" % flag, path="$")
    text = value.strip()
    if not text:
        if required:
            raise _bad("NF-RPR-006", "--%s 不能为空；未写任何文件" % flag, "给非空 --%s" % flag, path="$")
        return None
    if len(text) > max_len:
        raise _bad("NF-RPR-006", "--%s 超过 %d 字符；未写任何文件" % (flag, max_len), "缩短 --%s" % flag, path="$")
    return text


def _clean_at(at: Any) -> str:
    if at is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    text = _clean_text(at, "at", max_len=64)
    assert text is not None
    return text


def _clean_by(by: Any) -> str:
    text = _clean_text(by if by is not None else "local", "by", max_len=100)
    assert text is not None
    return text


def _normalize_issue_hint(hint: Any, base: str) -> dict | None:
    if hint is None:
        return None
    if not isinstance(hint, dict):
        raise _bad("NF-RPR-002", "%s.hint 必须是对象" % base, "hint 只允许 alt/target_id/max_length/value", path=base + ".hint")
    extra = set(hint) - HINT_KEYS
    if extra:
        raise _bad("NF-RPR-002", "%s.hint 含未知字段: %s" % (base, ", ".join(sorted(extra))), "删除未知 hint 字段", path=base + ".hint")
    if not hint:
        raise _bad("NF-RPR-002", "%s.hint 不能为空对象" % base, "省略 hint 或给 alt/target_id/max_length/value", path=base + ".hint")
    out: dict = {}
    if "alt" in hint:
        a = hint["alt"]
        if not isinstance(a, str) or not a.strip() or len(a) > 1000:
            raise _bad("NF-RPR-002", "%s.hint.alt 必须是非空 ≤1000 字符串" % base, "给非空显式 alt", path=base + ".hint.alt")
        out["alt"] = a.strip()
    if "target_id" in hint:
        t = hint["target_id"]
        if not isinstance(t, str) or not t.strip() or len(t) > 200:
            raise _bad("NF-RPR-002", "%s.hint.target_id 必须是非空 ≤200 字符串" % base, "给现有 id 或删除 hint", path=base + ".hint.target_id")
        out["target_id"] = t.strip()
    if "max_length" in hint:
        m = hint["max_length"]
        if isinstance(m, bool) or not isinstance(m, int) or m < 1:
            raise _bad("NF-RPR-002", "%s.hint.max_length 必须是 ≥1 整数" % base, "给正整数 max_length", path=base + ".hint.max_length")
        out["max_length"] = m
    if "value" in hint:
        if hint["value"] is None:
            raise _bad("NF-RPR-002", "%s.hint.value 不能是 null" % base, "给明确建议值（非 null）", path=base + ".hint.value")
        out["value"] = copy.deepcopy(hint["value"])
    return out


def normalize_issues(raw: Any) -> list[dict]:
    """归一化门 issues：自有 nf-repair-issues/1（数组或 {issues}）或 V6-49 constraint-report 的 details.repair 复用。"""
    items: Any
    origin = "$"
    if isinstance(raw, list):
        items = raw
        origin = "$"
    elif isinstance(raw, dict):
        if "schema" in raw and raw.get("schema") not in ("nf-repair-issues/1", "nf-constraint-report/1"):
            raise _bad("NF-RPR-002", "不支持的 issues schema: %r（允许 nf-repair-issues/1、nf-constraint-report/1 或数组）" % raw.get("schema"), "用 nf-repair-issues/1 或数组；constraint-report 违规须带 details.repair", path="$.schema")
        if raw.get("schema") == "nf-constraint-report/1":
            vs = raw.get("violations")
            if not isinstance(vs, list):
                raise _bad("NF-RPR-002", "constraint-report.violations 必须是数组", "检查报告", path="$.violations")
            items = []
            for i, v in enumerate(vs):
                base = "violations[%d]" % i
                if not isinstance(v, dict):
                    raise _bad("NF-RPR-002", "%s 必须是对象" % base, "检查报告", path=base)
                details = v.get("details") if isinstance(v.get("details"), dict) else {}
                rep = details.get("repair") if isinstance(details.get("repair"), dict) else None
                if rep is None:
                    raise _bad("NF-RPR-002", "%s 无 details.repair：V6-49 文本规则违规未映射到 JSON Pointer，不自动猜目标字段" % base, "为该 violation 提供 details.repair{kind,pointer|path,hint?}，或改用 nf-repair-issues/1", path=base + ".details.repair")
                it = {
                    "id": rep.get("issue_id") or "cr%03d" % (i + 1),
                    "kind": rep.get("kind"),
                    "code": rep.get("code") or v.get("rule_id") or v.get("code") or "constraint_violation",
                    "path": rep.get("pointer") if "pointer" in rep else rep.get("path"),
                    "message": rep.get("message") or v.get("message") or "constraint violation",
                }
                if isinstance(rep.get("hint"), dict):
                    it["hint"] = rep["hint"]
                items.append(it)
            origin = "$.violations"
        elif "issues" in raw:
            items = raw.get("issues")
            origin = "$.issues"
        else:
            raise _bad("NF-RPR-002", "issues 输入须是数组、{schema:nf-repair-issues/1,issues:[]} 或 V6-49 constraint-report", "检查 --issues JSON 结构", path="$")
    else:
        raise _bad("NF-RPR-002", "issues 输入必须是数组或对象", "检查 --issues JSON", path="$")
    if not isinstance(items, list) or not items:
        raise _bad("NF-RPR-002", "issues 为空：至少 1 条门 issue", "给至少一条带 kind/path 的 issue", path=origin)
    out: list[dict] = []
    seen: set[str] = set()
    for i, it in enumerate(items):
        base = "issues[%d]" % i
        if not isinstance(it, dict):
            raise _bad("NF-RPR-002", "%s 必须是对象" % base, "检查 issue 结构", path=base)
        extra = set(it) - ISSUE_KEYS
        if extra:
            raise _bad("NF-RPR-002", "%s 含未知字段: %s" % (base, ", ".join(sorted(extra))), "只允许 id/kind/code/path/message/hint", path=base)
        for req in ("id", "kind", "code", "path", "message"):
            if req not in it:
                raise _bad("NF-RPR-002", "%s 缺 %s" % (base, req), "补齐 issue 必填字段", path=base + "." + req)
        iid = it["id"]
        if not isinstance(iid, str) or not ISSUE_ID_RE.fullmatch(iid):
            raise _bad("NF-RPR-002", "%s.id 非法（^[a-z0-9][a-z0-9_.-]{0,63}$）" % base, "给小写字母/数字开头的 issue id", path=base + ".id")
        if iid in seen:
            raise _bad("NF-RPR-002", "重复 issue id: %s" % iid, "每个 issue 使用唯一 id", path=base + ".id")
        seen.add(iid)
        kind = it["kind"]
        if kind not in KINDS:
            raise _bad("NF-RPR-002", "%s.kind 非法: %r（允许 add_alt|fix_link|adjust_length|fill_required）" % (base, kind), "用四类 kind 之一", path=base + ".kind")
        code = it["code"]
        if not isinstance(code, str) or not code.strip() or len(code) > 100:
            raise _bad("NF-RPR-002", "%s.code 必须是非空 ≤100 字符串" % base, "给门错误码/标签", path=base + ".code")
        msg = it["message"]
        if not isinstance(msg, str) or not msg.strip() or len(msg) > 1000:
            raise _bad("NF-RPR-002", "%s.message 必须是非空 ≤1000 字符串" % base, "给可读问题消息", path=base + ".message")
        try:
            pointer = normalize_pointer(it["path"])
        except ValueError as exc:
            raise _bad("NF-RPR-002", "%s.path 非法: %s" % (base, exc), "用 RFC6901 JSON Pointer（如 /blocks/0/alt）或 $.blocks[0].alt", path=base + ".path") from exc
        norm: dict = {"id": iid, "kind": kind, "code": code.strip(), "path": pointer, "message": msg.strip()}
        hint = _normalize_issue_hint(it.get("hint"), base)
        if hint is not None:
            norm["hint"] = hint
        out.append(norm)
    return out


# ------------------------------------------------------------------ deterministic candidate generation
def _collect_ids(doc: Any) -> list[dict]:
    out: list[dict] = []

    def walk(value: Any, ptr: str) -> None:
        if isinstance(value, dict):
            if isinstance(value.get("id"), str) and value["id"].strip():
                out.append({"id": value["id"], "path": ptr + "/id"})
            for k, v in value.items():
                walk(v, ptr + "/" + _esc(k))
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, ptr + "/" + str(i))

    walk(doc, "")
    out.sort(key=lambda x: (x["id"], x["path"]))
    return out


def _lev(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _match_score(frag: str, ident: str) -> int:
    a = frag.strip().lower()
    b = ident.strip().lower()
    if not a or not b:
        return 0
    if a == b:
        return 100
    na = re.sub(r"[^a-z0-9]+", "", a)
    nb = re.sub(r"[^a-z0-9]+", "", b)
    if na and na == nb:
        return 95
    if min(len(na), len(nb)) >= 3 and (na in nb or nb in na):
        return 70 + int(20 * min(len(na), len(nb)) / max(len(na), len(nb)))
    d = _lev(a, b)
    m = max(len(a), len(b))
    if d <= 2 and m > 0 and 1 - d / m >= 0.6:
        return 60 + int(20 * (1 - d / m))
    return 0


def _core(cand: dict) -> dict:
    return {k: cand[k] for k in ("id", "session_id", "issue_ref", "kind", "target_path", "operation", "why", "basis", "preview")}


def _make_candidate(session_id: str, issue: dict, *, kind: str, target_path: str, op: str, value: Any, why: str,
                    basis: dict, preview: dict, state: str) -> dict:
    core = {
        "session_id": session_id,
        "issue_ref": {"issue_id": issue["id"], "code": issue["code"], "path": issue["path"], "message": issue["message"]},
        "kind": kind,
        "target_path": target_path,
        "operation": {"op": op, "value": copy.deepcopy(value)},
        "why": why,
        "basis": basis,
        "preview": preview,
    }
    cid = "rpc_" + digest(core)[:16]
    return {"id": cid, "session_id": session_id, "issue_ref": core["issue_ref"], "kind": kind, "target_path": target_path,
            "operation": core["operation"], "why": why, "basis": basis, "preview": preview, "state": state,
            "receipt": None, "rejection": None}


def _preview(ptr: str, exists: bool, before: Any, applicable: bool, op: str, value: Any) -> dict:
    b = None if not exists else copy.deepcopy(before)
    if not applicable:
        return {"before": b, "after": copy.deepcopy(b), "diff": [], "diff_digest": digest([]), "before_digest": digest(b), "after_digest": digest(b)}
    entry = {"op": "add" if op == "add" else "replace", "path": ptr, "before": copy.deepcopy(b), "after": copy.deepcopy(value)}
    return {"before": b, "after": copy.deepcopy(value), "diff": [entry], "diff_digest": digest([entry]),
            "before_digest": digest(b), "after_digest": digest(value)}


def _unapplicable(session_id: str, issue: dict, doc: dict, *, kind: str, ptr: str, op: str, why: str,
                  detail: str, seen_paths: dict[str, str] | None = None) -> dict:
    exists, cur = _get_at(doc, ptr)
    if seen_paths and ptr in seen_paths:
        why = "同一 target_path %s 已由此前候选 %s 覆盖；不重复生成（issue %s）" % (ptr, seen_paths[ptr], issue["id"])
        detail = "duplicate_target_path: 先到候选 %s" % seen_paths[ptr]
    preview = _preview(ptr, exists, cur, False, op, None)
    basis = {"kind": "none", "detail": detail, "ref": None}
    return _make_candidate(session_id, issue, kind=kind, target_path=ptr, op=op, value=None, why=why, basis=basis, preview=preview, state="unapplicable")


def generate_candidates(session_id: str, doc: dict, issues: list[dict]) -> list[dict]:
    """确定性生成候选：同一 snapshot + issues → 相同候选（id/preview/why/basis 全同）。"""
    out: list[dict] = []
    ids = _collect_ids(doc)
    id_values = {x["id"] for x in ids}
    seen_paths: dict[str, str] = {}
    for idx, issue in enumerate(issues):
        kind = issue["kind"]
        try:
            ptr = normalize_pointer(issue["path"])
            tokens = pointer_tokens(ptr)
            parent, key, parent_ptr = _parent_of(doc, ptr)
        except ValueError as exc:
            raise _bad("NF-RPR-002", "issue %s 的 path 与目标文档不匹配: %s" % (issue["id"], exc), "确认目标文档与 issue.path（RFC6901 pointer）", path="issues[%d].path" % idx) from exc
        exists, cur = _get_at(doc, ptr)
        hint = issue.get("hint") or {}
        if kind == "add_alt":
            if key != "alt" or not isinstance(parent, dict):
                raise _bad("NF-RPR-002", "issue %s add_alt 的 path 必须指向对象字段 alt（收到 %s）" % (issue["id"], ptr), "add_alt 用 /blocks/0/alt 这类 pointer", path="issues[%d].path" % idx)
            if exists and isinstance(cur, str) and cur.strip():
                cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="set", why="alt 已非空（无需补 alt）", detail="already_present: %s" % ptr)
            elif exists and cur is not None and not isinstance(cur, str):
                cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="set", why="alt 字段是非字符串（%s），不能按补 alt 覆盖" % type(cur).__name__, detail="alt_not_string")
            else:
                op = "set" if exists else "add"
                value: str | None = None
                basis: dict | None = None
                if "alt" in hint:
                    value = hint["alt"]
                    basis = {"kind": "explicit_hint", "detail": "issues[%d].hint.alt 显式提供" % idx, "ref": None}
                elif isinstance(parent.get("title"), str) and parent["title"].strip():
                    value = parent["title"].strip()
                    basis = {"kind": "object_title", "detail": "同一 image 对象 title 字段", "ref": parent_ptr + "/title"}
                elif isinstance(parent.get("caption"), str) and parent["caption"].strip():
                    value = parent["caption"].strip()
                    basis = {"kind": "object_caption", "detail": "同一 image 对象 caption 字段", "ref": parent_ptr + "/caption"}
                else:
                    for fk in ("filename", "src", "file", "path"):
                        raw_src = parent.get(fk)
                        if isinstance(raw_src, str) and raw_src.strip():
                            base = raw_src.replace("\\", "/").rsplit("/", 1)[-1].split("?", 1)[0].strip()
                            if base:
                                value = base
                                basis = {"kind": "filename", "detail": "同一对象 %s 的文件名 %r" % (fk, base), "ref": parent_ptr + "/" + _esc(fk)}
                                break
                if value is None or basis is None:
                    cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op=op, why="缺 alt 且无显式 hint/title/caption/filename 可作来源；不编造 alt", detail="no_source: 已查 hint.alt/object.title/object.caption/filename|src|file|path")
                else:
                    why = "%s 缺 alt；取 %s 作为替代文本: %r" % (ptr, basis["detail"], value)
                    preview = _preview(ptr, exists, cur, True, op, value)
                    cand = _make_candidate(session_id, issue, kind=kind, target_path=ptr, op=op, value=value, why=why, basis=basis, preview=preview, state="proposed")
        elif kind == "fix_link":
            if not isinstance(cur, str) or not cur.strip():
                cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="set", why="链接字段缺失/为空/非字符串，无可改写的断链片段", detail="no_link_value: %s" % ptr)
            else:
                link = cur.strip()
                chosen: dict | None = None
                basis = None
                if "target_id" in hint:
                    t = hint["target_id"]
                    match = next((x for x in ids if x["id"] == t), None)
                    if match is None:
                        cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="set", why="显式 hint.target_id=%r 不在目标现存 id 中；不编造链接目标" % t, detail="hint_target_missing: %s" % t)
                        chosen = None
                    else:
                        chosen = match
                        new_link = "#" + t if link.startswith("#") else (link.split("#", 1)[0] + "#" + t if ("#" in link) else t)
                        basis = {"kind": "explicit_hint", "detail": "issues[%d].hint.target_id=%r 显式指定且存在于目标" % (idx, t), "ref": None}
                        why = "断链 %r 按显式 hint.target_id 改为 %r" % (link, new_link)
                        preview = _preview(ptr, True, cur, True, "set", new_link)
                        cand = _make_candidate(session_id, issue, kind=kind, target_path=ptr, op="set", value=new_link, why=why, basis=basis, preview=preview, state="proposed")
                elif "#" in link and link.rsplit("#", 1)[1] == "":
                    cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="set", why="链接 %r 的 # 后片段为空，无法判定断链目标" % link, detail="empty_fragment")
                else:
                    if "#" in link:
                        prefix, frag = link.rsplit("#", 1)
                        prefix = prefix + "#"
                    else:
                        prefix, frag = "", link
                    existing_exact = next((x for x in ids if x["id"] == frag), None)
                    if existing_exact is not None:
                        cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="set", why="链接片段 %r 已命中现存 id（%s）；无需修复" % (frag, existing_exact["path"]), detail="link_already_resolves")
                    else:
                        scored = sorted((( _match_score(frag, x["id"]), x) for x in ids), key=lambda s: (-s[0], s[1]["id"], s[1]["path"]))
                        scored = [s for s in scored if s[0] > 0]
                        if not scored:
                            cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="set", why="断链片段 %r 在目标现存 id 中无相近匹配；不编造目标" % frag, detail="no_match: 已比较 %d 个现存 id，最高分 0" % len(ids))
                        elif len(scored) > 1 and scored[1][0] == scored[0][0]:
                            cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="set", why="断链片段 %r 有多个同分候选（%s / %s），不确定不自动选" % (frag, scored[0][1]["id"], scored[1][1]["id"]), detail="ambiguous_match")
                        else:
                            score, match = scored[0]
                            new_link = (prefix + match["id"]) if prefix else match["id"]
                            basis = {"kind": "existing_id", "detail": "现存 id %r（%s，匹配分 %d）" % (match["id"], match["path"], score), "ref": match["path"]}
                            why = "断链 %r 的片段 %r 未命中；指向目标现存最相近 id %r（score=%d）→ %r" % (link, frag, match["id"], score, new_link)
                            preview = _preview(ptr, True, cur, True, "set", new_link)
                            cand = _make_candidate(session_id, issue, kind=kind, target_path=ptr, op="set", value=new_link, why=why, basis=basis, preview=preview, state="proposed")
        elif kind == "adjust_length":
            if not exists or not isinstance(cur, str):
                cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="set", why="目标字段缺失或不是字符串，无法按超长裁剪", detail="no_text_value: %s" % ptr)
            else:
                maxlen = None
                basis = None
                if "max_length" in hint:
                    maxlen = hint["max_length"]
                    basis = {"kind": "issue_max_length", "detail": "issues[%d].hint.max_length=%d" % (idx, maxlen), "ref": None}
                elif isinstance(parent, dict):
                    for mk in ("max_length", "maxLength"):
                        mv = parent.get(mk)
                        if not isinstance(mv, bool) and isinstance(mv, int) and mv >= 1:
                            maxlen = mv
                            basis = {"kind": "object_max_length", "detail": "同一对象 %s=%d" % (mk, mv), "ref": parent_ptr + "/" + mk}
                            break
                if maxlen is None:
                    cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="set", why="文本字段未声明 max_length 且 issue 无 hint.max_length；不猜上限", detail="no_max_length: 已查 hint.max_length/object.max_length|maxLength")
                elif len(cur) <= maxlen:
                    cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="set", why="文本长度 %d 未超过上限 %d；无需裁剪" % (len(cur), maxlen), detail="within_limit")
                else:
                    cut = cur[:maxlen]
                    how = "按上限硬裁"
                    if len(cur) > maxlen and cur[maxlen].isspace():
                        cut = cut.rstrip()
                        how = "在边界空白前裁"
                    else:
                        ws = max((i for i, ch in enumerate(cut) if ch.isspace()), default=-1)
                        if ws > 0 and ws >= maxlen // 2:
                            cut = cut[:ws].rstrip()
                            how = "在词边界裁"
                        else:
                            cut = cut.rstrip()
                    if not cut:
                        cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="set", why="按上限 %d 裁剪后为空文本；不生成空文本候选" % maxlen, detail="empty_after_trim")
                    else:
                        why = "文本长度 %d 超过上限 %d；%s到 %d 字（未添加省略号）" % (len(cur), maxlen, how, len(cut))
                        preview = _preview(ptr, True, cur, True, "set", cut)
                        cand = _make_candidate(session_id, issue, kind=kind, target_path=ptr, op="set", value=cut, why=why, basis=basis, preview=preview, state="proposed")
        else:  # fill_required
            if exists:
                cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="set", why="必填字段已存在（%s）；不擅自覆盖" % ptr, detail="already_present: %s" % ptr)
            else:
                value = None
                basis = None
                if "value" in hint:
                    value = copy.deepcopy(hint["value"])
                    basis = {"kind": "explicit_hint", "detail": "issues[%d].hint.value 明确建议值" % idx, "ref": None}
                elif isinstance(parent, dict) and isinstance(parent.get("defaults"), dict) and key in parent["defaults"] and parent["defaults"][key] is not None:
                    value = copy.deepcopy(parent["defaults"][key])
                    basis = {"kind": "object_default", "detail": "所在对象 defaults[%r]" % key, "ref": parent_ptr + "/defaults/" + _esc(key)}
                if value is None:
                    cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op="add", why="缺必填 %s 且无 default/明确建议值；不编造" % ptr, detail="no_default: 已查 hint.value/所在对象 defaults[%r]" % key)
                else:
                    why = "缺必填 %s；使用 %s: %r" % (ptr, basis["detail"], value)
                    preview = _preview(ptr, False, None, True, "add", value)
                    cand = _make_candidate(session_id, issue, kind=kind, target_path=ptr, op="add", value=value, why=why, basis=basis, preview=preview, state="proposed")
        if cand["state"] == "proposed" or ptr in seen_paths:
            pass
        if ptr in seen_paths and cand["state"] == "proposed":
            # 同一路径的第二条 issue：已有候选覆盖则不再生成第二个修复
            cand = _unapplicable(session_id, issue, doc, kind=kind, ptr=ptr, op=cand["operation"]["op"], why="", detail="", seen_paths=seen_paths)
        if cand["state"] == "proposed" and ptr not in seen_paths:
            seen_paths[ptr] = cand["id"]
        out.append(cand)
    return out


# ------------------------------------------------------------------ storage / io
def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sessions_dir(root: Path) -> Path:
    return root / SESSIONS_DIR


def _session_path(root: Path, sid: str) -> Path:
    return _sessions_dir(root) / (sid + ".json")


def _snapshot_path(root: Path, sid: str) -> Path:
    return _sessions_dir(root) / "snapshots" / (sid + ".orig.json")


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _session_bytes(session: dict) -> bytes:
    return (json.dumps(session, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _target_bytes(doc: dict) -> bytes:
    return (json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _reseal(session: dict) -> dict:
    session["session_digest"] = _session_digest(session)
    return session


def _check_schema_session(session: dict) -> None:
    errs = _schema_errors("nf-repair-session.schema.json", session)
    if errs:
        raise _bad("NF-RPR-001", "修复会话违反 closed schema: %s" % errs[0]["message"], "用 nf repair verify 看 path；不要手改会话", path=errs[0]["path"])


def _gen_history(session_id_unused: str, candidates: list[dict], target_digest: str, at: str, by: str) -> list[dict]:
    history = []
    for i, c in enumerate(candidates):
        history.append({
            "seq": i + 1, "at": at, "by": by, "action": "generated", "candidate_id": c["id"], "reason": None,
            "target_digest_before": target_digest, "target_digest_after": target_digest,
            "candidate_digest": digest(_core(c)), "preview_digest": digest(c["preview"]), "receipt_digest": None, "note": None,
        })
    return history


# ------------------------------------------------------------------ plan
def plan_session(root: Path | str, target_path: str | Path, issues_raw: Any, *, session_id: str | None = None,
                 by: str | None = None, at: str | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise _bad("NF-RPR-006", "plan 缺 --confirm：未写任何文件（目标/会话均未写）", "加 --confirm 生成会话与候选预览（目标字节不变）", path="$")
    rootp = Path(root).expanduser().resolve()
    by_s = _clean_by(by)
    at_s = _clean_at(at)
    tpath = Path(target_path).expanduser()
    if not tpath.is_absolute():
        tpath = (Path.cwd() / tpath).resolve()
    else:
        tpath = tpath.resolve()
    if not tpath.is_file():
        raise _bad("NF-RPR-005", "目标文档不存在: %s；未写任何文件" % tpath, "检查目标 JSON 路径", path="$")
    try:
        raw = tpath.read_bytes()
    except OSError as exc:
        raise _bad("NF-RPR-005", "目标文档不可读: %s；未写任何文件" % exc, "检查目标路径/权限", path="$") from exc
    try:
        doc = loads_strict(raw)
    except (JsonParseError, OSError) as exc:
        raise _bad("NF-RPR-002", "目标文档不是合法严格 JSON（禁浮点/重复键/BOM）: %s；未写任何文件" % exc, "目标须为 nf-canonical/1 兼容的 JSON 对象", path="$") from exc
    if not isinstance(doc, dict):
        raise _bad("NF-RPR-002", "目标文档必须是 JSON 对象（当前 %s）；未写任何文件" % type(doc).__name__, "用对象文档（字段可用 JSON Pointer 定位）", path="$")
    tdigest = digest(doc)
    issues = normalize_issues(issues_raw)
    default_sid = "rps_" + digest({"target": {"path": str(tpath), "digest": tdigest}, "issues": issues})[:16]
    sid = session_id if session_id is not None else default_sid
    if not isinstance(sid, str) or not ID_RE.fullmatch(sid):
        raise _bad("NF-RPR-006", "会话 id 非法: %r（须 ^rps_[a-z0-9][a-z0-9_-]{3,63}$）；未写任何文件" % (sid,), "省略 --id 用默认 rps_<digest16>", path="$")
    candidates = generate_candidates(sid, doc, issues)
    history = _gen_history(sid, candidates, tdigest, at_s, by_s)
    session = {
        "schema": SESSION_SCHEMA, "id": sid, "revision": 1, "created_at": at_s, "created_by": by_s,
        "target": {"path": str(tpath), "digest": tdigest}, "issues": issues, "snapshot": copy.deepcopy(doc),
        "original_sha256": sha256_hex(raw), "candidates": candidates, "current_digest": tdigest,
        "history": history, "session_digest": "0" * 64,
    }
    _reseal(session)
    _check_schema_session(session)
    sfile = _session_path(rootp, sid)
    snap = _snapshot_path(rootp, sid)
    if sfile.exists():
        try:
            existing = loads_strict(sfile.read_bytes())
        except Exception:
            existing = None
        same = (isinstance(existing, dict) and existing.get("schema") == SESSION_SCHEMA and existing.get("id") == sid
                and isinstance(existing.get("target"), dict) and existing["target"].get("digest") == tdigest
                and existing.get("issues") == issues)
        if not same:
            raise _bad("NF-RPR-007", "会话 id 冲突：%s 已存在且 target digest/issues 不同；拒绝覆盖、未写任何文件" % sid, "换 --id 或省略 --id 用默认 id", path="$")
        if not snap.is_file() or sha256_hex(snap.read_bytes()) != existing.get("original_sha256"):
            raise _bad("NF-RPR-007", "会话 id 冲突：已有会话的快照文件缺失或字节不符；拒绝覆盖、未写任何文件", "用新 --id 或人工核对 repair-sessions/", path="$")
        return {"schema": "nf-repair-plan/1", "status": "already", "written": False, "session": existing, "candidate_ids": [c["id"] for c in existing["candidates"]], "target_unchanged": True}
    # 新会话：先写原字节快照，再原子写会话（都在 <root>/repair-sessions/ 内；目标文件不写）
    _write_atomic(snap, raw)
    _write_atomic(sfile, _session_bytes(session))
    return {"schema": "nf-repair-plan/1", "status": "created", "written": True, "session": session, "candidate_ids": [c["id"] for c in candidates], "target_unchanged": True}


# ------------------------------------------------------------------ loading
def _resolve_session_path(root: Path, ref: str | None, file_path: str | None) -> Path:
    if ref and file_path:
        raise _bad("NF-RPR-006", "ref 与 --file 只能二选一；未写任何文件", "只给会话 id 或 --file", path="$")
    if file_path:
        p = Path(file_path).expanduser()
        return p.resolve() if p.is_absolute() else (Path.cwd() / p).resolve()
    if ref:
        if not isinstance(ref, str) or not ref.strip():
            raise _bad("NF-RPR-006", "会话 ref 为空；未写任何文件", "给 rps_... id 或 --file", path="$")
        text = ref.strip()
        if text.endswith(".json") or "/" in text or "\\" in text:
            p = Path(text).expanduser()
            return p.resolve() if p.is_absolute() else (Path.cwd() / p).resolve()
        if not ID_RE.fullmatch(text):
            raise _bad("NF-RPR-006", "会话 id 非法: %r（须 rps_...）" % ref, "nf repair list 查看有效 id", path="$")
        return _session_path(root, text)
    raise _bad("NF-RPR-006", "缺少会话 ref 或 --file；未写任何文件", "给 rps_... 或 --file session.json", path="$")


def _effective_root(session_file: Path, root: Path) -> Path:
    if session_file.parent.name == SESSIONS_DIR:
        return session_file.parent.parent
    return root


def _check_generated(session: dict) -> list[dict]:
    regen = generate_candidates(session["id"], session["snapshot"], session["issues"])
    if len(regen) != len(session["candidates"]):
        raise _bad("NF-RPR-002", "候选数量与快照/issues 重算不一致（%d != %d；疑似重签篡改）" % (len(session["candidates"]), len(regen)), "不要手改会话；重新 nf repair plan", path="$.candidates")
    for i, (got, exp) in enumerate(zip(session["candidates"], regen)):
        if _core(got) != _core(exp):
            raise _bad("NF-RPR-002", "候选 #%d（%s）与快照/issues 确定性重算不一致（疑似重签篡改：id/operation/why/basis/preview 被改）" % (i, got.get("id")), "不要手改会话；重新 nf repair plan", path="candidates[%d]" % i)
    return regen


def _load_checked(root: Path | str, *, ref: str | None = None, file_path: str | None = None, check_semantics: bool = True):
    rootp = Path(root).expanduser().resolve()
    sfile = _resolve_session_path(rootp, ref, file_path)
    if not sfile.is_file():
        raise _bad("NF-RPR-005", "修复会话不存在: %s" % sfile, "nf repair list 查看已有会话；检查 --root/--file", path="$")
    try:
        raw = sfile.read_bytes()
        session = loads_strict(raw)
    except (OSError, JsonParseError, Exception) as exc:
        if isinstance(exc, AppError):
            raise
        raise _bad("NF-RPR-003", "修复会话不是合法严格 JSON（tamper/损坏）: %s" % exc, "不要手改 repair-sessions；从可信副本恢复或重新 plan", path="$") from exc
    errs = _schema_errors("nf-repair-session.schema.json", session)
    if errs:
        raise _bad("NF-RPR-001", "修复会话违反 closed schema: %s" % errs[0]["message"], "用 nf repair show/verify 看结构错误；不要手改会话", path=errs[0]["path"])
    stored = session["session_digest"]
    if _session_digest(session) != stored:
        raise _bad("NF-RPR-003", "session_digest 不符（tamper：会话/候选被外部修改后未重签）", "不要手改 repair-sessions；重新 nf repair plan", path="$.session_digest")
    rp = _effective_root(sfile, rootp)
    snap = _snapshot_path(rp, session["id"])
    if not snap.is_file():
        raise _bad("NF-RPR-003", "原快照文件缺失（tamper）: %s" % snap, "恢复快照或重新 plan", path="$")
    try:
        snap_bytes = snap.read_bytes()
    except OSError as exc:
        raise _bad("NF-RPR-003", "原快照不可读: %s" % exc, "恢复快照或重新 plan", path="$") from exc
    if sha256_hex(snap_bytes) != session["original_sha256"]:
        raise _bad("NF-RPR-003", "原快照原始字节 sha256 不符（tamper）", "不要改 snapshots/；重新 plan", path="$")
    try:
        snap_doc = loads_strict(snap_bytes)
    except Exception as exc:
        raise _bad("NF-RPR-003", "原快照不是合法 JSON: %s" % exc, "重新 plan", path="$") from exc
    if digest(snap_doc) != session["target"]["digest"] or digest(session["snapshot"]) != session["target"]["digest"] or snap_doc != session["snapshot"]:
        raise _bad("NF-RPR-003", "会话 snapshot/target.digest 与原快照不一致（tamper）", "不要手改会话/快照；重新 plan", path="$.snapshot")
    if check_semantics:
        _check_generated(session)
    tpath = Path(session["target"]["path"])
    if not tpath.is_file():
        raise _bad("NF-RPR-004", "目标文档缺失（stale）：%s" % tpath, "确认目标当前内容；用当前目标重新 nf repair plan", path="$")
    try:
        tdoc = loads_strict(tpath.read_bytes())
    except Exception as exc:
        raise _bad("NF-RPR-004", "目标文档不可解析（stale）: %s" % exc, "确认目标当前内容；重新 plan", path="$") from exc
    if digest(tdoc) != session["current_digest"]:
        raise _bad("NF-RPR-004", "目标文档 canonical digest 与会话 current_digest 不符（外部已改，stale）；fail-closed 零写", "用当前目标重新 nf repair plan 生成新会话；不要继续旧会话", path="$")
    return session, tdoc, {"root": rp, "session": sfile, "snapshot": snap}


# ------------------------------------------------------------------ recheck
def _issue_resolved(doc: dict, issue: dict) -> bool | None:
    ptr = issue["path"]
    kind = issue["kind"]
    hint = issue.get("hint") or {}
    exists, cur = _get_at(doc, ptr)
    if kind == "add_alt":
        return bool(exists and isinstance(cur, str) and cur.strip())
    if kind == "fix_link":
        if not exists or not isinstance(cur, str) or not cur.strip():
            return False
        link = cur.strip()
        if "target_id" in hint:
            return any(x["id"] == hint["target_id"] for x in _collect_ids(doc))
        frag = link.rsplit("#", 1)[1] if "#" in link else link
        return any(x["id"] == frag for x in _collect_ids(doc))
    if kind == "adjust_length":
        if not exists or not isinstance(cur, str):
            return False
        maxlen = hint.get("max_length")
        if maxlen is None:
            try:
                parent, _, _ = _parent_of(doc, ptr)
            except ValueError:
                parent = None
            if isinstance(parent, dict):
                for mk in ("max_length", "maxLength"):
                    mv = parent.get(mk)
                    if not isinstance(mv, bool) and isinstance(mv, int) and mv >= 1:
                        maxlen = mv
                        break
        if maxlen is None:
            return None
        return len(cur) <= maxlen
    if kind == "fill_required":
        return exists
    return None


def _recheck(session: dict, doc: dict) -> dict:
    resolved, unresolved, unknown = [], [], []
    for issue in session["issues"]:
        r = _issue_resolved(doc, issue)
        if r is True:
            resolved.append(issue["id"])
        elif r is False:
            unresolved.append(issue["id"])
        else:
            unknown.append(issue["id"])
    states: dict[str, list[str]] = {}
    for c in session["candidates"]:
        states.setdefault(c["state"], []).append(c["id"])
    recheck = {
        "after_digest": digest(doc), "resolved_issue_ids": resolved, "unresolved_issue_ids": unresolved, "unknown_issue_ids": unknown,
        "remaining_proposed": states.get("proposed", []), "applied": states.get("applied", []),
        "rejected": states.get("rejected", []), "unapplicable": states.get("unapplicable", []),
    }
    recheck["recheck_digest"] = digest(recheck)
    return recheck


# ------------------------------------------------------------------ accept / reject / undo
def _find_candidate(session: dict, cid: str) -> tuple[int, dict]:
    if not isinstance(cid, str) or not cid.strip():
        raise _bad("NF-RPR-006", "缺少候选 id；未写任何文件", "给 rpc_... 候选 id", path="$")
    for i, c in enumerate(session["candidates"]):
        if c["id"] == cid:
            return i, c
    raise _bad("NF-RPR-005", "候选不存在: %s（会话 %s）" % (cid, session["id"]), "nf repair show %s 查看候选 id" % session["id"], path="$.candidates")


def _check_expect(session: dict, expect_revision: Any) -> None:
    if expect_revision is None:
        return
    if isinstance(expect_revision, bool) or not isinstance(expect_revision, int) or expect_revision < 1:
        raise _bad("NF-RPR-006", "--expect-revision 必须是 ≥1 整数；未写任何文件", "传会话 revision 整数", path="$")
    if expect_revision != session["revision"]:
        raise _bad("NF-RPR-009", "--expect-revision=%d 与会话当前 revision=%d 不符；未写任何文件" % (expect_revision, session["revision"]), "nf repair show 读取最新 revision 后重试", path="$.revision")


def _event(seq: int, at: str, by: str, action: str, cid: str | None, reason: str | None,
           before: str, after: str, cand_digest: str | None, preview_digest: str | None,
           receipt_digest: str | None = None, note: str | None = None) -> dict:
    return {"seq": seq, "at": at, "by": by, "action": action, "candidate_id": cid, "reason": reason,
            "target_digest_before": before, "target_digest_after": after, "candidate_digest": cand_digest,
            "preview_digest": preview_digest, "receipt_digest": receipt_digest, "note": note}


def accept_candidate(root: Path | str, session_id: str, candidate_id: str, *, confirm: bool = False,
                     by: str | None = None, reason: str | None = None, at: str | None = None,
                     expect_revision: int | None = None) -> dict:
    if not confirm:
        raise _bad("NF-RPR-006", "accept 缺 --confirm：未写目标/会话；fail-closed 零写", "显式 --confirm 应用该候选（只改 target_path 一处）", path="$")
    by_s = _clean_by(by)
    at_s = _clean_at(at)
    reason_s = _clean_text(reason, "reason", max_len=500, required=False)
    rootp = Path(root).expanduser().resolve()
    session, doc, paths = _load_checked(rootp, ref=session_id, check_semantics=True)
    _check_expect(session, expect_revision)
    idx, cand = _find_candidate(session, candidate_id)
    state = cand["state"]
    if state == "applied":
        return {"schema": "nf-repair-accept/1", "status": "already", "written": False, "session": session,
                "candidate_id": candidate_id, "target": {"path": session["target"]["path"], "digest_before": session["current_digest"], "digest_after": session["current_digest"]},
                "receipt": cand["receipt"], "recheck": _recheck(session, doc), "target_unchanged": True}
    if state in ("unapplicable", "rejected"):
        raise _bad("NF-RPR-008", "候选 %s 状态为 %s，不能 accept（unapplicable/rejected 不可应用）；零写" % (candidate_id, state), "nf repair show 查看其他 proposed 候选，或重新 plan", path="candidates[%d].state" % idx)
    if state != "proposed":
        raise _bad("NF-RPR-008", "候选 %s 状态为 %s，不能 accept；零写" % (candidate_id, state), "重新 plan 生成新会话", path="candidates[%d].state" % idx)
    ptr = cand["target_path"]
    for other in session["candidates"]:
        if other["id"] != candidate_id and other["state"] == "applied":
            opath = other["target_path"]
            if ptr == opath or ptr.startswith(opath + "/") or opath.startswith(ptr + "/"):
                raise _bad("NF-RPR-008", "候选 %s 路径 %s 与已应用候选 %s 的路径 %s 重叠；不静默覆盖已应用修复" % (candidate_id, ptr, other["id"], opath), "先 undo 已应用候选，或为其生成独立 issue/候选", path="candidates[%d].target_path" % idx)
    op = cand["operation"]["op"]
    value = cand["operation"]["value"]
    if value is None:
        raise _bad("NF-RPR-010", "proposed 候选的 operation.value 为 null（语义异常）；零写", "重新 plan", path="candidates[%d].operation.value" % idx)
    exists, cur = _get_at(doc, ptr)
    before_now = cur if exists else None
    if digest(before_now) != cand["preview"]["before_digest"]:
        raise _bad("NF-RPR-010", "目标 %s 当前值与候选 preview.before 不一致；零写" % ptr, "重新 plan 生成候选", path="candidates[%d].preview.before" % idx)
    if op == "add" and exists:
        raise _bad("NF-RPR-010", "候选 op=add 但目标字段已存在：%s；零写" % ptr, "重新 plan", path="candidates[%d].operation" % idx)
    if op == "set" and not exists:
        raise _bad("NF-RPR-010", "候选 op=set 但目标字段不存在：%s；零写" % ptr, "重新 plan", path="candidates[%d].operation" % idx)
    try:
        new_doc = _apply_op(doc, ptr, op, value)
    except ValueError as exc:
        raise _bad("NF-RPR-010", "应用候选失败: %s；零写" % exc, "重新 plan", path="candidates[%d]" % idx) from exc
    changed = _diff_paths(doc, new_doc, "")
    if changed != {ptr}:
        raise _bad("NF-RPR-010", "应用后变更路径 %s 不等于候选 target_path {%s}；fail-closed 零写" % (sorted(changed), ptr), "重新 plan 生成单点候选", path="candidates[%d]" % idx)
    ex2, newval = _get_at(new_doc, ptr)
    if not ex2 or digest(newval) != digest(cand["preview"]["after"]):
        raise _bad("NF-RPR-010", "应用结果与 preview.after 不一致；fail-closed 零写", "重新 plan", path="candidates[%d].preview.after" % idx)
    old_digest = session["current_digest"]
    new_digest = digest(new_doc)
    receipt = {
        "at": at_s, "by": by_s, "reason": reason_s, "target_before_digest": old_digest, "target_after_digest": new_digest,
        "value_digest": digest(newval), "snapshot_path": str(paths["snapshot"]), "snapshot_sha256": session["original_sha256"],
        "receipt_digest": "0" * 64,
    }
    receipt["receipt_digest"] = digest(_without(receipt, ("receipt_digest",)))
    s2 = copy.deepcopy(session)
    c2 = s2["candidates"][idx]
    c2["state"] = "applied"
    c2["receipt"] = receipt
    c2["rejection"] = None
    cd = digest(_core(c2))
    pd = digest(c2["preview"])
    seq = len(s2["history"]) + 1
    s2["history"].append(_event(seq, at_s, by_s, "accepted", candidate_id, reason_s, old_digest, new_digest, cd, pd))
    s2["history"].append(_event(seq + 1, at_s, by_s, "applied", candidate_id, reason_s, old_digest, new_digest, cd, pd, receipt_digest=receipt["receipt_digest"]))
    s2["revision"] = s2["revision"] + 2
    s2["current_digest"] = new_digest
    _reseal(s2)
    _check_schema_session(s2)
    # 目标与候选预期一致后才写：先目标后会话（原子替换）
    _write_atomic(Path(s2["target"]["path"]), _target_bytes(new_doc))
    _write_atomic(paths["session"], _session_bytes(s2))
    recheck = _recheck(s2, new_doc)
    return {"schema": "nf-repair-accept/1", "status": "applied", "written": True, "session": s2,
            "candidate_id": candidate_id, "target": {"path": s2["target"]["path"], "digest_before": old_digest, "digest_after": new_digest},
            "receipt": receipt, "recheck": recheck, "target_unchanged": False}


def reject_candidate(root: Path | str, session_id: str, candidate_id: str, *, reason: str | None,
                     confirm: bool = False, by: str | None = None, at: str | None = None,
                     expect_revision: int | None = None) -> dict:
    if not confirm:
        raise _bad("NF-RPR-006", "reject 缺 --confirm：未写会话；fail-closed 零写", "显式 --confirm --reason 拒绝该候选", path="$")
    by_s = _clean_by(by)
    at_s = _clean_at(at)
    reason_s = _clean_text(reason, "reason", max_len=500, required=True)
    assert reason_s is not None
    rootp = Path(root).expanduser().resolve()
    session, doc, paths = _load_checked(rootp, ref=session_id, check_semantics=True)
    _check_expect(session, expect_revision)
    idx, cand = _find_candidate(session, candidate_id)
    state = cand["state"]
    if state == "unapplicable":
        raise _bad("NF-RPR-008", "候选 %s 为 unapplicable（不可修复说明，不是待决定候选），不能 reject；零写" % candidate_id, "无需决策；仅 proposed 可 accept/reject", path="candidates[%d].state" % idx)
    if state == "applied":
        raise _bad("NF-RPR-008", "候选 %s 已 applied，不能 reject（可先 undo）；零写" % candidate_id, "需要撤销用 nf repair undo；reject 只接受 proposed", path="candidates[%d].state" % idx)
    if state == "rejected":
        old = cand.get("rejection") or {}
        if old.get("reason") == reason_s and old.get("by") == by_s:
            return {"schema": "nf-repair-reject/1", "status": "already", "written": False, "session": session,
                    "candidate_id": candidate_id, "reason": reason_s, "target_unchanged": True}
        raise _bad("NF-RPR-008", "候选 %s 已 rejected（原因 %r），不能重复 reject 为不同原因；零写" % (candidate_id, old.get("reason")), "用 show 查看已有 rejection；保持原决定", path="candidates[%d].state" % idx)
    if state != "proposed":
        raise _bad("NF-RPR-008", "候选 %s 状态为 %s，不能 reject；零写" % (candidate_id, state), "重新 plan", path="candidates[%d].state" % idx)
    s2 = copy.deepcopy(session)
    c2 = s2["candidates"][idx]
    c2["state"] = "rejected"
    c2["rejection"] = {"at": at_s, "by": by_s, "reason": reason_s}
    c2["receipt"] = None
    cd = digest(_core(c2))
    pd = digest(c2["preview"])
    cur = s2["current_digest"]
    s2["history"].append(_event(len(s2["history"]) + 1, at_s, by_s, "rejected", candidate_id, reason_s, cur, cur, cd, pd))
    s2["revision"] = s2["revision"] + 1
    _reseal(s2)
    _check_schema_session(s2)
    _write_atomic(paths["session"], _session_bytes(s2))
    return {"schema": "nf-repair-reject/1", "status": "rejected", "written": True, "session": s2,
            "candidate_id": candidate_id, "reason": reason_s, "target_unchanged": True}


def undo_session(root: Path | str, session_id: str, *, confirm: bool = False, by: str | None = None,
                 reason: str | None = None, at: str | None = None, expect_revision: int | None = None) -> dict:
    if not confirm:
        raise _bad("NF-RPR-006", "undo 缺 --confirm：未写目标/会话；fail-closed 零写", "显式 --confirm 回退全部 applied 候选到原快照", path="$")
    by_s = _clean_by(by)
    at_s = _clean_at(at)
    reason_s = _clean_text(reason, "reason", max_len=500, required=False) or "undo"
    rootp = Path(root).expanduser().resolve()
    session, doc, paths = _load_checked(rootp, ref=session_id, check_semantics=True)
    _check_expect(session, expect_revision)
    applied = [c for c in session["candidates"] if c["state"] == "applied"]
    if not applied:
        raise _bad("NF-RPR-008", "会话 %s 没有 applied 候选可 undo；零写" % session["id"], "仅 applied 候选可 undo", path="$.candidates")
    try:
        orig_bytes = paths["snapshot"].read_bytes()
    except OSError as exc:
        raise _bad("NF-RPR-003", "原快照不可读: %s" % exc, "重新 plan", path="$") from exc
    if sha256_hex(orig_bytes) != session["original_sha256"]:
        raise _bad("NF-RPR-003", "原快照 sha256 不符（tamper）；零写", "重新 plan", path="$")
    # 撤销顺序：最近 applied 事件先回退（仅用于历史 undone 顺序；结果一次性恢复原快照字节）
    last_applied_seq: dict[str, int] = {}
    for h in session["history"]:
        if h["action"] == "applied" and h["candidate_id"] in {c["id"] for c in applied}:
            last_applied_seq[h["candidate_id"]] = h["seq"]
    order = sorted([c["id"] for c in applied], key=lambda cid: last_applied_seq.get(cid, -1), reverse=True)
    s2 = copy.deepcopy(session)
    old_digest = s2["current_digest"]
    cur_digest = s2["target"]["digest"]
    for cid in order:
        ci = next(i for i, c in enumerate(s2["candidates"]) if c["id"] == cid)
        c2 = s2["candidates"][ci]
        old_receipt = c2["receipt"] or {}
        cd = digest(_core(c2))
        pd = digest(c2["preview"])
        c2["state"] = "proposed"
        c2["receipt"] = None
        c2["rejection"] = None
        s2["history"].append(_event(len(s2["history"]) + 1, at_s, by_s, "undone", cid, reason_s, old_digest, cur_digest, cd, pd, receipt_digest=old_receipt.get("receipt_digest"), note="restore original snapshot bytes"))
        old_digest = cur_digest
        s2["revision"] = s2["revision"] + 1
    s2["current_digest"] = cur_digest
    _reseal(s2)
    _check_schema_session(s2)
    _write_atomic(Path(s2["target"]["path"]), orig_bytes)
    _write_atomic(paths["session"], _session_bytes(s2))
    return {"schema": "nf-repair-undo/1", "status": "undone", "written": True, "session": s2,
            "undone_candidate_ids": order, "restored": {"target_digest": cur_digest, "original_sha256": s2["original_sha256"], "matches_original": True},
            "target": {"path": s2["target"]["path"], "digest_before": session["current_digest"], "digest_after": cur_digest}, "target_unchanged": False}


# ------------------------------------------------------------------ show / list / verify
def show_session(root: Path | str, *, ref: str | None = None, file_path: str | None = None) -> dict:
    session, doc, paths = _load_checked(root, ref=ref, file_path=file_path, check_semantics=True)
    states: dict[str, int] = {"proposed": 0, "accepted": 0, "rejected": 0, "applied": 0, "unapplicable": 0}
    for c in session["candidates"]:
        states[c["state"]] = states.get(c["state"], 0) + 1
    result = {"schema": "nf-repair-show/1", "session_id": session["id"], "revision": session["revision"], "session": session,
              "target": {"path": session["target"]["path"], "original_digest": session["target"]["digest"], "current_digest": session["current_digest"], "fresh": True},
              "summary": {"candidates": len(session["candidates"]), "states": states, "history": len(session["history"])},
              "show_digest": ""}
    result["show_digest"] = digest(_without(result, ("show_digest",)))
    return result


def list_sessions(root: Path | str) -> dict:
    rootp = Path(root).expanduser().resolve()
    sdir = _sessions_dir(rootp)
    rows: list[dict] = []
    if sdir.is_dir():
        for p in sorted(sdir.glob("*.json")):
            row: dict = {"id": p.stem, "path": str(p), "valid": False, "issue_count": 0, "codes": [], "target": None,
                         "current_digest": None, "revision": None, "candidates_count": 0, "states": {}}
            try:
                s = loads_strict(p.read_bytes())
                errs = _schema_errors("nf-repair-session.schema.json", s)
                if errs:
                    row["codes"] = ["NF-RPR-001"]
                    row["issue_count"] = len(errs)
                elif _session_digest(s) != s["session_digest"]:
                    row["codes"] = ["NF-RPR-003"]
                    row["issue_count"] = 1
                else:
                    row.update({"id": s["id"], "valid": True, "target": s["target"], "current_digest": s["current_digest"],
                                "revision": s["revision"], "candidates_count": len(s["candidates"])})
                    states: dict[str, int] = {}
                    for c in s["candidates"]:
                        states[c["state"]] = states.get(c["state"], 0) + 1
                    row["states"] = states
            except Exception:
                row["codes"] = ["NF-RPR-003"]
                row["issue_count"] = 1
            rows.append(row)
    result = {"schema": "nf-repair-list/1", "root": str(rootp), "count": len(rows), "sessions": rows, "list_digest": ""}
    result["list_digest"] = digest(_without(result, ("list_digest",)))
    return result


def _verify_report(session_id: str, checks: dict, issues: list[dict], candidates_checked: int, applied_checked: int,
                   current_digest: str | None, session_digest: str | None) -> dict:
    report = {"schema": VERIFY_SCHEMA, "verified": bool(not issues and all(checks.values())), "session_id": session_id,
              "checks": checks, "issues": issues, "candidates_checked": candidates_checked, "applied_checked": applied_checked,
              "current_digest": current_digest, "session_digest": session_digest, "verify_digest": ""}
    report["verify_digest"] = digest(_without(report, ("verify_digest",)))
    return report


def _vi(issues: list[dict], code: str, path: str, reason: str, fix: str) -> None:
    issues.append({"code": code, "path": path, "reason": reason, "fix": fix})


def _failure_report(root: Path, ref: str | None, file_path: str | None, exc: AppError) -> dict:
    sid = "unknown"
    cur = None
    sd = None
    schema_ok = False
    digest_ok = False
    sfile: Path | None = None
    try:
        sfile = _resolve_session_path(root.resolve(), ref, file_path)
        raw = sfile.read_bytes()
        s = loads_strict(raw)
        if isinstance(s, dict):
            sid = s.get("id") if isinstance(s.get("id"), str) and s.get("id") else "unknown"
            cur = s.get("current_digest") if isinstance(s.get("current_digest"), str) and HEX_RE.fullmatch(s.get("current_digest")) else None
            sd = s.get("session_digest") if isinstance(s.get("session_digest"), str) and HEX_RE.fullmatch(s.get("session_digest")) else None
            schema_ok = not _schema_errors("nf-repair-session.schema.json", s)
            if schema_ok:
                digest_ok = _session_digest(s) == s.get("session_digest")
    except Exception:
        pass
    ok_after_schema = schema_ok and digest_ok and exc.code not in ("NF-RPR-001", "NF-RPR-003", "NF-RPR-005")
    checks = {"schema": schema_ok, "digest": digest_ok, "target_freshness": ok_after_schema and exc.code != "NF-RPR-004",
              "candidates": ok_after_schema and not (exc.code == "NF-RPR-002" and "候选" in (exc.message or "")),
              "previews": ok_after_schema and not (exc.code == "NF-RPR-002"),
              "history": ok_after_schema, "receipts": ok_after_schema, "states": ok_after_schema}
    issues = [{"code": exc.code, "path": exc.path or "$", "reason": exc.message or "verify failed", "fix": exc.fix or "see error"}]
    return _verify_report(sid, checks, issues, 0, 0, cur, sd)


def verify_session(root: Path | str, *, ref: str | None = None, file_path: str | None = None) -> dict:
    rootp = Path(root).expanduser().resolve()
    issues: list[dict] = []
    checks = {"schema": True, "digest": True, "target_freshness": True, "candidates": True, "previews": True, "history": True, "receipts": True, "states": True}
    try:
        session, doc, paths = _load_checked(rootp, ref=ref, file_path=file_path, check_semantics=False)
    except AppError as exc:
        report = _failure_report(rootp, ref, file_path, exc)
        raise _bad(exc.code, exc.message or "verify failed", exc.fix or "see report", path=exc.path, result=report) from exc
    sid = session["id"]
    # snapshot/target 已在 _load_checked 校验；这里逐面重算
    try:
        regen = _check_generated(session)
    except AppError as exc:
        checks["candidates"] = False
        _vi(issues, "NF-RPR-002", exc.path or "candidates", exc.message or "candidate mismatch", "不要手改会话；重新 nf repair plan")
        regen = []
    cands = session["candidates"]
    applied = [c for c in cands if c["state"] == "applied"]
    # previews / states / receipts
    for i, c in enumerate(cands):
        path = "candidates[%d]" % i
        pv = c["preview"]
        try:
            ex_v, cur_v = _get_at(session["snapshot"], c["target_path"])
            snap_before = cur_v if ex_v else None
            ok_dig = digest(pv["before"]) == pv["before_digest"] and digest(pv["after"]) == pv["after_digest"] and digest(pv["diff"]) == pv["diff_digest"]
            if c["state"] == "unapplicable":
                ok_pv = ok_dig and pv["before"] == snap_before and pv["after"] == snap_before and pv["diff"] == [] and c["operation"]["value"] is None
            else:
                after_doc = _apply_op(session["snapshot"], c["target_path"], c["operation"]["op"], c["operation"]["value"]) if c["operation"]["value"] is not None else None
                ok_pv = ok_dig and after_doc is not None and _diff_paths(session["snapshot"], after_doc, "") == {c["target_path"]} and digest(pv["before"]) == digest(snap_before)
                if ok_pv:
                    _, nv = _get_at(after_doc, c["target_path"])
                    ok_pv = digest(nv) == pv["after_digest"] and pv["diff"] == [{"op": "add" if c["operation"]["op"] == "add" else "replace", "path": c["target_path"], "before": snap_before, "after": pv["after"]}]
            if not ok_pv:
                checks["previews"] = False
                _vi(issues, "NF-RPR-002", path + ".preview", "候选 preview/digests/diff 与快照重算不一致", "重新 plan；不要手改 preview")
        except Exception as exc:
            checks["previews"] = False
            _vi(issues, "NF-RPR-002", path + ".preview", "preview 重算失败: %s" % exc, "重新 plan")
        st = c["state"]
        if st == "accepted":
            checks["states"] = False
            _vi(issues, "NF-RPR-002", path + ".state", "accepted 不是可持久状态（accept 必须落 applied 或回滚）", "重新 plan")
        elif st == "applied":
            rc = c.get("receipt")
            if not isinstance(rc, dict):
                checks["receipts"] = False
                _vi(issues, "NF-RPR-002", path + ".receipt", "applied 候选缺 receipt", "重新 plan")
            else:
                if digest(_without(rc, ("receipt_digest",))) != rc["receipt_digest"]:
                    checks["receipts"] = False
                    _vi(issues, "NF-RPR-002", path + ".receipt.receipt_digest", "receipt_digest 不可复算", "重新 plan")
                if rc["value_digest"] != pv["after_digest"] or rc["snapshot_sha256"] != session["original_sha256"] or rc["snapshot_path"] != str(paths["snapshot"]):
                    checks["receipts"] = False
                    _vi(issues, "NF-RPR-002", path + ".receipt", "receipt 的 value/snapshot 摘要与会话/快照不符", "重新 plan")
                ex_now, now_v = _get_at(doc, c["target_path"])
                if not ex_now or digest(now_v) != pv["after_digest"]:
                    checks["receipts"] = False
                    _vi(issues, "NF-RPR-002", path + ".receipt", "当前目标 %s 的值不等于已应用候选 preview.after" % c["target_path"], "重新 plan 或 undo")
            if st == "rejected" or c.get("rejection") is not None:
                checks["states"] = False
                _vi(issues, "NF-RPR-002", path, "applied 候选仍有 rejection 或 state 冲突", "重新 plan")
        elif st == "rejected":
            rj = c.get("rejection")
            if not isinstance(rj, dict) or not str(rj.get("reason", "")).strip():
                checks["states"] = False
                _vi(issues, "NF-RPR-002", path + ".rejection", "rejected 候选缺非空 rejection.reason/by/at", "重新 plan")
            if c.get("receipt") is not None:
                checks["states"] = False
                _vi(issues, "NF-RPR-002", path + ".receipt", "rejected 候选不应有 receipt", "重新 plan")
        elif st in ("proposed", "unapplicable"):
            if c.get("receipt") is not None or c.get("rejection") is not None:
                checks["states"] = False
                _vi(issues, "NF-RPR-002", path, "%s 候选不应有 receipt/rejection" % st, "重新 plan")
        else:
            checks["states"] = False
            _vi(issues, "NF-RPR-002", path + ".state", "未知 state %r" % st, "重新 plan")
    # applied 路径不得重叠（祖先/后代/相等）
    for a_i in range(len(applied)):
        for b_i in range(a_i + 1, len(applied)):
            pa, pb = applied[a_i]["target_path"], applied[b_i]["target_path"]
            if pa == pb or pa.startswith(pb + "/") or pb.startswith(pa + "/"):
                checks["states"] = False
                _vi(issues, "NF-RPR-002", "candidates", "已应用候选 %s 与 %s 的 target_path 重叠（%s / %s）" % (applied[a_i]["id"], applied[b_i]["id"], pa, pb), "undo 后逐条重新 plan")
    # history
    hist = session["history"]
    try:
        if len(hist) < len(cands) or [h["action"] for h in hist[:len(cands)]] != ["generated"] * len(cands):
            checks["history"] = False
            _vi(issues, "NF-RPR-002", "$.history", "history 前缀不是逐候选 generated", "重新 plan")
        for i, h in enumerate(hist):
            if h["seq"] != i + 1:
                checks["history"] = False
                _vi(issues, "NF-RPR-002", "history[%d].seq" % i, "history seq 不连续（应为 %d）" % (i + 1), "重新 plan")
        for i, c in enumerate(cands):
            if i < len(hist):
                h = hist[i]
                if h["action"] != "generated" or h["candidate_id"] != c["id"] or h["candidate_digest"] != digest(_core(c)) or h["preview_digest"] != digest(c["preview"]):
                    checks["history"] = False
                    _vi(issues, "NF-RPR-002", "history[%d]" % i, "generated 事件与候选 %s 的 digest 不一致" % c["id"], "重新 plan")
        non_gen = [h for h in hist if h["action"] != "generated"]
        if session["revision"] != 1 + len(non_gen):
            checks["history"] = False
            _vi(issues, "NF-RPR-002", "$.revision", "revision=%d != 1 + 非 generated 事件数 %d" % (session["revision"], len(non_gen)), "重新 plan")
        prev_after = session["target"]["digest"]
        for h in non_gen:
            if h["action"] == "accepted":
                continue
            if h["target_digest_before"] != prev_after:
                checks["history"] = False
                _vi(issues, "NF-RPR-002", "history[%d]" % (h["seq"] - 1), "history target digest 链断裂（before != 上一 after）", "重新 plan")
            if h["action"] in ("generated",):
                pass
            prev_after = h["target_digest_after"]
        if prev_after != session["current_digest"]:
            checks["history"] = False
            _vi(issues, "NF-RPR-002", "$.current_digest", "history 末尾 target digest 不等于 current_digest", "重新 plan")
        # 每个候选的事件状态机与 receipt/rejection 对应
        for i, c in enumerate(cands):
            evs = [h for h in non_gen if h["candidate_id"] == c["id"]]
            st = "unapplicable" if c["state"] == "unapplicable" else "proposed"
            last_pair: tuple[dict, dict] | None = None
            last_receipt: str | None = None
            for h in evs:
                a = h["action"]
                if a == "accepted":
                    if st != "proposed":
                        checks["history"] = False
                        _vi(issues, "NF-RPR-002", "history[%d]" % (h["seq"] - 1), "候选 %s 状态 %s 不允许 accepted" % (c["id"], st), "重新 plan")
                    st = "accepted_pending"
                    last_pair = (h, h)
                elif a == "applied":
                    if st != "accepted_pending":
                        checks["history"] = False
                        _vi(issues, "NF-RPR-002", "history[%d]" % (h["seq"] - 1), "候选 %s 状态 %s 不允许 applied（须先 accepted）" % (c["id"], st), "重新 plan")
                    st = "applied"
                    if last_pair is not None:
                        last_pair = (last_pair[0], h)
                    last_receipt = h.get("receipt_digest")
                elif a == "undone":
                    if st != "applied":
                        checks["history"] = False
                        _vi(issues, "NF-RPR-002", "history[%d]" % (h["seq"] - 1), "候选 %s 状态 %s 不允许 undone" % (c["id"], st), "重新 plan")
                    st = "proposed"
                    last_pair = None
                elif a == "rejected":
                    if st != "proposed":
                        checks["history"] = False
                        _vi(issues, "NF-RPR-002", "history[%d]" % (h["seq"] - 1), "候选 %s 状态 %s 不允许 rejected" % (c["id"], st), "重新 plan")
                    st = "rejected"
                    if not (h.get("reason") or "").strip():
                        checks["history"] = False
                        _vi(issues, "NF-RPR-002", "history[%d]" % (h["seq"] - 1), "rejected 事件缺 reason", "重新 plan")
                if st == "proposed" and a == "undone":
                    pass
            expected_state = {"proposed": "proposed", "applied": "applied", "rejected": "rejected", "unapplicable": "unapplicable"}.get(c["state"])
            if c["state"] == "accepted":
                expected_state = None
            if expected_state != st:
                checks["history"] = False
                _vi(issues, "NF-RPR-002", "candidates[%d].state" % i, "候选 %s state=%s 与 history 状态机结果 %s 不符" % (c["id"], c["state"], st), "重新 plan")
            if c["state"] == "applied" and last_pair is not None and c.get("receipt"):
                rc = c["receipt"]
                if last_pair[0]["target_digest_before"] != rc["target_before_digest"] or last_pair[0]["target_digest_after"] != rc["target_after_digest"] or last_receipt != rc["receipt_digest"]:
                    checks["receipts"] = False
                    _vi(issues, "NF-RPR-002", "candidates[%d].receipt" % i, "receipt 与 history accepted/applied 的 digest/receipt_digest 不一致", "重新 plan")
            if c["state"] == "rejected" and c.get("rejection"):
                rj = c["rejection"]
                rej_ev = [h for h in evs if h["action"] == "rejected"]
                if not rej_ev or rej_ev[-1].get("reason") != rj.get("reason") or rej_ev[-1].get("by") != rj.get("by") or rej_ev[-1].get("at") != rj.get("at"):
                    checks["history"] = False
                    _vi(issues, "NF-RPR-002", "candidates[%d].rejection" % i, "rejection 与 history rejected 事件的 reason/by/at 不一致", "重新 plan")
    except Exception as exc:
        checks["history"] = False
        _vi(issues, "NF-RPR-002", "$.history", "history 校验异常: %s" % exc, "重新 plan")
    report = _verify_report(sid, checks, issues, len(cands), len(applied), session["current_digest"], session["session_digest"])
    if issues:
        code = "NF-RPR-003" if any(x["code"] == "NF-RPR-003" for x in issues) else ("NF-RPR-004" if any(x["code"] == "NF-RPR-004" for x in issues) else "NF-RPR-002")
        raise _bad(code, "verify 失败: %d 个语义/一致性问题（checks=%s）" % (len(issues), json.dumps(checks, ensure_ascii=False)), "按 report.issues[] 的 path/fix 修复；不要手改会话；重新 plan", path=issues[0]["path"], result=report)
    return report
