"""V7-67 全局撤销树（nf-undo-tree/1）纯 Python 引擎。

所有变更（manual 手工 / batch 多页原子批次 / ai / rerun 重跑）作为不可变节点接入一棵树：
节点 {id,seq,parent,children,kind,actor,at,label,changes[{path,pointer?,before,after,before_digest,after_digest}],state_digest,node_digest}；
root_state={pages,objects} 是共享状态起点，states 由 root_state 沿父链重放 changes 得出；
commit 从当前 head 建新子节点（precondition：before 必须等于当前值，否则 NF-UTR-005 零写）；
undo 回父节点只改 head+history；redo 进子节点（多子分支需 --child）；goto 跳任意节点/分支并恢复其完整多页状态；
undo 后 commit 新分支不删旧分支；节点不可变（只追加新节点与 history 事件）；verify 重算全树并重放状态；
tamper -> invalid NF-UTR-003；--expect-digest 不符 -> stale NF-UTR-004。纯 Python，未接 Rust op / MCP / Studio / TUI。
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

TREE_SCHEMA = "nf-undo-tree/1"
SHOW_SCHEMA = "nf-undo-tree-show/1"
TREE_VIEW_SCHEMA = "nf-undo-tree-tree/1"
BRANCHES_SCHEMA = "nf-undo-tree-branches/1"
LIST_SCHEMA = "nf-undo-tree-list/1"
OPERATION_SCHEMA = "nf-undo-tree-operation/1"
VERIFY_SCHEMA = "nf-undo-tree-verify/1"
TREES_DIR = "undo-trees"
NODE_KINDS = ("manual", "batch", "ai", "rerun")
ALL_NODE_KINDS = ("init", "manual", "batch", "ai", "rerun")
ACTOR_KINDS = ("human", "ai", "system")
ACTOR_POLICY = {"manual": ("human",), "batch": ("human", "system"), "ai": ("ai",), "rerun": ("human", "ai", "system")}
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
TREE_ID_RE = re.compile(r"^utr_[0-9a-f]{16}$")
NODE_ID_RE = re.compile(r"^un_[0-9a-f]{16}$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
PATH_RE = re.compile(r"^/(pages|objects)/([A-Za-z0-9][A-Za-z0-9_.-]{0,63})$")
POINTER_RE = re.compile(r"^(/[^\u0000-\u001f]*)+$")
MAX_TITLE = 200
MAX_LABEL = 200
MAX_AT = 64
MAX_NODES = 2000
MAX_CHANGES = 50
MAX_PAGES = 64
MAX_OBJECTS = 64
MAX_VALUE_CHARS = 200000
MAX_OBJECT_BYTES = 200000
CHANGE_KEYS = ("path", "pointer", "before", "after", "before_digest", "after_digest")
CHECK_KEYS = (
    "schema", "root_state", "title_at", "id", "tree_digest", "nodes", "seq", "parent",
    "children", "tree_shape", "kind", "actor_kind", "label", "node_digest",
    "changes_count", "change_digests", "state_replay", "state_digest", "head", "history", "history_actions",
)

SCHEMA_FILES = {
    "tree": "nf-undo-tree.schema.json",
    "show": "nf-undo-tree-show.schema.json",
    "tree_view": "nf-undo-tree-tree.schema.json",
    "branches": "nf-undo-tree-branches.schema.json",
    "list": "nf-undo-tree-list.schema.json",
    "operation": "nf-undo-tree-operation.schema.json",
    "verify": "nf-undo-tree-verify.schema.json",
}

_FIX = {
    "NF-UTR-001": "按 nf undo-tree --help 与 app/schema/undo_tree/ closed schema 修正输入：kind 只允许 manual|batch|ai|rerun；manual 恰好 1 条 change、batch 至少 2 条、ai/rerun 至少 1 条且单节点 <=50；change 只含 path|pointer?|before|after|before_digest?|after_digest?；path 形如 /pages/<name> 或 /objects/<name>（name 为 [A-Za-z0-9][A-Za-z0-9_.-]{0,63}），pointer 仅 objects 可用且指向已存在目标；pages 的 before/after 为字符串；--actor KIND:ID（human|ai|system）；--label 非空 <=200；--at 非空 <=64；--expect-digest 为 64 位小写 hex；redo 多子分支必须显式 --child",
    "NF-UTR-002": "核对 --root 与引用：TREE 为 utr_<16hex>（在 --root/undo-trees/<id>.json）或已有树文件路径；--state/--changes 为可读严格 JSON 文件（或 - 读 stdin）；不创建不编造；坏 JSON（BOM/重复键/浮点）视为不可读",
    "NF-UTR-003": "不要手改 undo-trees/ 下的树文件；用 nf undo-tree verify TREE 看 issues[].code/path；tamper（改 root_state/nodes/changes/before/after/kind/actor/label/parent/children/seq/head/history/id/state_digest/node_digest/tree_digest，含重签后语义不合法；node_digest 覆盖节点去 node_digest/children，children 由 tree_digest 与语义校验覆盖）均 invalid；本工具不自动修复不重建",
    "NF-UTR-004": "树的 --expect-digest 与当前 tree_digest 不符（调用方拿着旧版本或树已变）；用 nf undo-tree show/verify 取最新 tree_digest 后重试；本次零写",
    "NF-UTR-005": "操作冲突/前置条件不满足（零写）：commit 的 change.before 不等于当前值（precondition 冲突）；change 的 path/pointer 在当前状态不存在；head 已是根节点无父可 undo；head 无子节点不可 redo；redo --child 不是当前 head 的子节点；goto NODE 不在本树 nodes 中；不修改不重试",
    "NF-UTR-006": "策略/上限拒绝（零写）：kind 与 actor.kind 不匹配（manual 需 human；batch 需 human|system；ai 需 ai；rerun 任意 actor）；before==after 的无变化 change；同一节点内重复 target（同 path+pointer）；节点数已达 2000 上限；init 同 id 的树已存在但内容不同（改 --title/root_state/--at）",
}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=fix or _FIX.get(code, "按 nf undo-tree --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _no_ctl(s: str) -> bool:
    return all(ord(c) >= 32 for c in s)


def _at_ok(at: Any) -> bool:
    return isinstance(at, str) and 0 < len(at) <= MAX_AT and _no_ctl(at)


def _label_ok(label: Any) -> bool:
    return isinstance(label, str) and 0 < len(label) <= MAX_LABEL and _no_ctl(label)


def _title_ok(title: Any) -> bool:
    return isinstance(title, str) and 0 < len(title) <= MAX_TITLE and _no_ctl(title)


def _norm_at(at: Any, what: str = "--at") -> str:
    if at is None:
        return now_iso()
    if not _at_ok(at):
        _err("NF-UTR-001", what + " 必须是非空 <=64 且不含控制字符/换行的字符串", path="$.at")
    s = at.strip()
    if not _at_ok(s):
        _err("NF-UTR-001", what + " 必须是非空 <=64 且不含控制字符/换行的字符串", path="$.at")
    return s


def _norm_title(title: Any) -> str:
    if not isinstance(title, str):
        _err("NF-UTR-001", "--title 必填（非空 <=200，不含控制字符/换行）", path="$.title")
    s = title.strip()
    if not _title_ok(s):
        _err("NF-UTR-001", "--title 必填（非空 <=200，不含控制字符/换行）", path="$.title")
    return s


def _norm_label(label: Any) -> str:
    if not isinstance(label, str):
        _err("NF-UTR-001", "--label 必填（非空 <=200，不含控制字符/换行）", path="$.label")
    s = label.strip()
    if not _label_ok(s):
        _err("NF-UTR-001", "--label 必填（非空 <=200，不含控制字符/换行）", path="$.label")
    return s


def _parse_actor(raw: Any) -> dict:
    if isinstance(raw, dict):
        if set(raw) != {"kind", "id"}:
            _err("NF-UTR-001", "actor 对象只允许 kind 与 id", path="$.actor")
        kind, ident = raw.get("kind"), raw.get("id")
    elif isinstance(raw, str):
        s = raw.strip()
        if ":" not in s:
            _err("NF-UTR-001", "--actor 必须形如 KIND:ID（human:<id>|ai:<id>|system:<id>），实际 " + repr(raw), path="$.actor")
        kind, ident = s.split(":", 1)
    else:
        _err("NF-UTR-001", "--actor 必填，形如 KIND:ID（human:<id>|ai:<id>|system:<id>）", path="$.actor")
        return {}
    kind = kind.strip() if isinstance(kind, str) else ""
    ident = ident.strip() if isinstance(ident, str) else ""
    if kind not in ACTOR_KINDS:
        _err("NF-UTR-001", "--actor 的 kind 只允许 human|ai|system，实际 " + repr(kind), path="$.actor.kind")
    if not ident or len(ident) > 100 or not _no_ctl(ident):
        _err("NF-UTR-001", "--actor 的 id 必须非空 <=100（不含控制字符/换行）", path="$.actor.id")
    return {"kind": kind, "id": ident}


def _actor_problem(actor: Any) -> str | None:
    if not isinstance(actor, dict) or set(actor) != {"kind", "id"}:
        return "actor 必须是仅含 kind/id 的对象"
    if actor.get("kind") not in ACTOR_KINDS:
        return "actor.kind 只允许 human|ai|system"
    ident = actor.get("id")
    if not isinstance(ident, str) or not ident or len(ident) > 100 or not _no_ctl(ident):
        return "actor.id 必须非空 <=100 且不含控制字符"
    return None


def _actor_policy_problem(kind: Any, actor: Any) -> str | None:
    if kind not in ACTOR_POLICY:
        return "kind 不允许：" + repr(kind)
    if not isinstance(actor, dict) or actor.get("kind") not in ACTOR_POLICY[kind]:
        allowed = "|".join(ACTOR_POLICY[kind])
        return "kind=" + str(kind) + " 的 actor.kind 只允许 " + allowed + "，实际 " + repr(actor.get("kind") if isinstance(actor, dict) else actor)
    return None


_SCHEMA_CACHE: dict[str, Draft202012Validator] = {}


def _schema_root() -> Path:
    return schema_dir() / "undo_tree"


def _validator(key: str) -> Draft202012Validator:
    v = _SCHEMA_CACHE.get(key)
    if v is None:
        path = _schema_root() / SCHEMA_FILES[key]
        v = Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))
        _SCHEMA_CACHE[key] = v
    return v


def _json_path(parts: Any) -> str:
    out = "$"
    for p in parts:
        out += "/" + str(p)
    return out


def _schema_errors(key: str, doc: Any) -> list[tuple[str, str]]:
    errs = sorted(_validator(key).iter_errors(doc), key=lambda e: _json_path(e.absolute_path))
    return [(_json_path(e.absolute_path), str(e.message)[:240]) for e in errs[:20]]


def _check_schema(key: str, doc: Any, what: str, code: str = "NF-UTR-001") -> None:
    errs = _schema_errors(key, doc)
    if errs:
        _err(code, what + " 不符合 closed schema " + SCHEMA_FILES[key] + "：" + errs[0][0] + " " + errs[0][1], path=errs[0][0])


def _state_problem(state: Any) -> str | None:
    if not isinstance(state, dict):
        return "state 必须是对象"
    if set(state) != {"pages", "objects"}:
        return "state 必须且只能含 pages 与 objects"
    pages, objects = state.get("pages"), state.get("objects")
    if not isinstance(pages, dict) or not pages:
        return "state.pages 必须是非空对象"
    if len(pages) > MAX_PAGES:
        return "state.pages 不得超过 " + str(MAX_PAGES) + " 页"
    for k, v in pages.items():
        if not isinstance(k, str) or not NAME_RE.fullmatch(k):
            return "非法 page 名：" + repr(k) + "（只允许 [A-Za-z0-9][A-Za-z0-9_.-]{0,63}）"
        if not isinstance(v, str):
            return "page " + k + " 的值必须是字符串"
        if len(v) > MAX_VALUE_CHARS:
            return "page " + k + " 超过 " + str(MAX_VALUE_CHARS) + " 字符上限"
        if not _no_ctl(v.replace("\n", "").replace("\t", "")):
            return "page " + k + " 含不支持的控制字符（仅允许 LF/TAB）"
    if not isinstance(objects, dict):
        return "state.objects 必须是对象（可为空 {}）"
    if len(objects) > MAX_OBJECTS:
        return "state.objects 不得超过 " + str(MAX_OBJECTS) + " 项"
    for k, v in objects.items():
        if not isinstance(k, str) or not NAME_RE.fullmatch(k):
            return "非法 object 名：" + repr(k)
        try:
            raw = canonical_bytes(v)
        except (CanonicalError, TypeError, ValueError) as exc:
            return "object " + k + " 不可 canonical（禁浮点/不支持类型）：" + str(exc)[:120]
        if len(raw) > MAX_OBJECT_BYTES:
            return "object " + k + " 超过 " + str(MAX_OBJECT_BYTES) + " 字节上限"
    return None


def _norm_root_state(raw: Any) -> dict:
    if not isinstance(raw, dict):
        _err("NF-UTR-001", "--state 必须是 JSON 对象 {pages:{...},objects?:{...}}（pages 非空）", path="$.root_state")
    extra = set(raw) - {"pages", "objects"}
    if extra:
        _err("NF-UTR-001", "state 顶层只允许 pages 与 objects，多出：" + repr(sorted(extra)), path="$.root_state")
    if "pages" not in raw:
        _err("NF-UTR-001", "state 缺少 pages（至少一页）", path="$.root_state.pages")
    state = {"pages": raw.get("pages"), "objects": raw.get("objects", {})}
    prob = _state_problem(state)
    if prob:
        _err("NF-UTR-001", prob, path="$.root_state")
    return state


def _tree_id(title: str, root_state: dict, created_at: str) -> str:
    return "utr_" + digest({"schema": "nf-undo-tree-id/1", "title": title, "root_state": root_state, "created_at": created_at})[:16]


def _node_id(tree_id: str, parent: str | None, seq: int) -> str:
    return "un_" + digest({"schema": "nf-undo-tree-node-id/1", "tree": tree_id, "parent": parent, "seq": seq})[:16]


def _parse_path(path: Any) -> tuple[str, str] | None:
    if not isinstance(path, str):
        return None
    m = PATH_RE.fullmatch(path)
    if not m:
        return None
    return m.group(1), m.group(2)


def _pointer_tokens(ptr: Any) -> list[str]:
    if not isinstance(ptr, str) or not ptr or not ptr.startswith("/") or not POINTER_RE.fullmatch(ptr):
        raise ValueError("pointer 必须形如 /a/b（RFC 6901，非空且以 / 开头）")
    toks: list[str] = []
    for raw in ptr.split("/")[1:]:
        out: list[str] = []
        i = 0
        while i < len(raw):
            c = raw[i]
            if c == "~":
                if i + 1 >= len(raw) or raw[i + 1] not in "01":
                    raise ValueError("pointer 中的 ~ 必须转义为 ~0 或 ~1")
                out.append("~" if raw[i + 1] == "0" else "/")
                i += 2
            else:
                out.append(c)
                i += 1
        toks.append("".join(out))
    return toks


def _list_index(tok: str, length: int) -> int:
    if not re.fullmatch(r"0|[1-9][0-9]*", tok):
        raise KeyError(tok)
    idx = int(tok)
    if idx >= length:
        raise KeyError(tok)
    return idx


def _ptr_get(container: Any, tokens: list[str]) -> Any:
    cur = container
    for tok in tokens:
        if isinstance(cur, dict):
            if tok not in cur:
                raise KeyError(tok)
            cur = cur[tok]
        elif isinstance(cur, list):
            cur = cur[_list_index(tok, len(cur))]
        else:
            raise KeyError(tok)
    return cur


def _ptr_set(container: Any, tokens: list[str], value: Any) -> Any:
    if not tokens:
        return value
    cur = container
    for tok in tokens[:-1]:
        if isinstance(cur, dict):
            if tok not in cur:
                raise KeyError(tok)
            cur = cur[tok]
        elif isinstance(cur, list):
            cur = cur[_list_index(tok, len(cur))]
        else:
            raise KeyError(tok)
    last = tokens[-1]
    if isinstance(cur, dict):
        if last not in cur:
            raise KeyError(last)
        cur[last] = value
    elif isinstance(cur, list):
        cur[_list_index(last, len(cur))] = value
    else:
        raise KeyError(last)
    return container


def _json_eq(a: Any, b: Any) -> bool:
    try:
        return canonical_bytes(a) == canonical_bytes(b)
    except (CanonicalError, TypeError, ValueError):
        return False


def _node_digest_of(node: dict) -> str:
    """node_digest 覆盖节点身份/kind/actor/at/label/changes/state_digest；children 是树拓扑链接（父节点 children 随新分支追加），不纳入摘要，旧节点摘要因此保持稳定。"""
    return digest({k: v for k, v in node.items() if k not in ("node_digest", "children")})


def _change_ident(ch: dict) -> tuple[str, str]:
    return (str(ch.get("path")), str(ch.get("pointer", "")))


def _change_problem(raw: Any) -> tuple[str, str] | None:
    if not isinstance(raw, dict):
        return ("change_invalid", "change 必须是对象")
    extra = set(raw) - set(CHANGE_KEYS)
    if extra:
        return ("change_invalid", "change 只允许 " + "|".join(CHANGE_KEYS) + "，多出 " + repr(sorted(extra)))
    for key in ("path", "before", "after"):
        if key not in raw:
            return ("change_invalid", "change 缺少 " + key)
    p = _parse_path(raw.get("path"))
    if p is None:
        return ("change_invalid", "path 必须形如 /pages/<name> 或 /objects/<name>（name 合法），实际 " + repr(raw.get("path")))
    section, _name = p
    if "pointer" in raw:
        if section == "pages":
            return ("change_invalid", "pages 的 change 不允许 pointer")
        try:
            _pointer_tokens(raw["pointer"])
        except ValueError as exc:
            return ("change_invalid", str(exc))
    before, after = raw.get("before"), raw.get("after")
    if section == "pages":
        if not isinstance(before, str) or not isinstance(after, str):
            return ("change_invalid", "pages 的 before/after 必须是字符串")
        if len(before) > MAX_VALUE_CHARS or len(after) > MAX_VALUE_CHARS:
            return ("change_invalid", "page 文本超过 " + str(MAX_VALUE_CHARS) + " 字符上限")
    for label, val in (("before", before), ("after", after)):
        try:
            raw_b = canonical_bytes(val)
        except (CanonicalError, TypeError, ValueError) as exc:
            return ("change_invalid", label + " 不可 canonical（禁浮点）：" + str(exc)[:120])
        if section == "objects" and len(raw_b) > MAX_OBJECT_BYTES:
            return ("change_invalid", label + " 超过 " + str(MAX_OBJECT_BYTES) + " 字节上限")
    if _json_eq(before, after):
        return ("change_noop", "before 与 after 相同（无变化 change 不允许）")
    for field, val in (("before_digest", before), ("after_digest", after)):
        if field in raw:
            d = raw[field]
            if not isinstance(d, str) or not HEX_RE.fullmatch(d):
                return ("change_invalid", field + " 必须为 64 位小写 hex")
            if d != digest(val):
                return ("change_digest_mismatch", field + " 与对应值复算 digest 不符")
    return None


def _norm_change(raw: Any) -> dict:
    prob = _change_problem(raw)
    if prob is not None:
        code, msg = prob
        _err("NF-UTR-006" if code == "change_noop" else "NF-UTR-001", msg, path="$.changes")
    before, after = copy.deepcopy(raw["before"]), copy.deepcopy(raw["after"])
    out: dict[str, Any] = {"path": raw["path"]}
    if "pointer" in raw:
        out["pointer"] = raw["pointer"]
    out["before"] = before
    out["after"] = after
    out["before_digest"] = digest(before)
    out["after_digest"] = digest(after)
    return out


class _ChangeError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _apply_change(state: dict, ch: dict) -> None:
    p = _parse_path(ch.get("path"))
    if p is None:
        raise _ChangeError("change_invalid", "非法 path")
    section, name = p
    if section == "pages":
        if "pointer" in ch:
            raise _ChangeError("change_invalid", "pages 不允许 pointer")
        pages = state["pages"]
        if name not in pages:
            raise _ChangeError("change_path_missing", "path 不存在: " + str(ch.get("path")))
        before, after = ch.get("before"), ch.get("after")
        if not isinstance(before, str) or not isinstance(after, str):
            raise _ChangeError("change_invalid", "pages 的 before/after 必须是字符串")
        if not _json_eq(pages[name], before):
            raise _ChangeError("change_precondition_mismatch", "precondition 冲突 @ " + str(ch.get("path")) + "：当前值 != before")
        pages[name] = after
        return
    objects = state["objects"]
    if name not in objects:
        raise _ChangeError("change_path_missing", "path 不存在: " + str(ch.get("path")))
    ptr = ch.get("pointer")
    if ptr is not None:
        try:
            toks = _pointer_tokens(ptr)
            cur = _ptr_get(objects[name], toks)
        except (ValueError, KeyError):
            raise _ChangeError("change_path_missing", "pointer 不存在: " + str(ch.get("path")) + "#" + str(ptr)) from None
        if not _json_eq(cur, ch.get("before")):
            raise _ChangeError("change_precondition_mismatch", "precondition 冲突 @ " + str(ch.get("path")) + "#" + str(ptr) + "：当前值 != before")
        try:
            objects[name] = _ptr_set(objects[name], toks, copy.deepcopy(ch.get("after")))
        except (KeyError, ValueError):
            raise _ChangeError("change_path_missing", "pointer 不存在: " + str(ch.get("path")) + "#" + str(ptr)) from None
        return
    if not _json_eq(objects[name], ch.get("before")):
        raise _ChangeError("change_precondition_mismatch", "precondition 冲突 @ " + str(ch.get("path")) + "：当前值 != before")
    objects[name] = copy.deepcopy(ch.get("after"))


def _force_apply(state: dict, ch: Any) -> None:
    """verify 回放继续用：前置失败后仍尽量落实 after，避免只报一处就丢后续状态。"""
    if not isinstance(ch, dict):
        return
    p = _parse_path(ch.get("path"))
    if p is None or "after" not in ch:
        return
    section, name = p
    if section == "pages":
        if isinstance(ch["after"], str) and isinstance(state.get("pages"), dict) and name in state["pages"]:
            state["pages"][name] = ch["after"]
        return
    objs = state.get("objects")
    if not isinstance(objs, dict) or name not in objs:
        return
    if "pointer" in ch:
        try:
            toks = _pointer_tokens(ch["pointer"])
            objs[name] = _ptr_set(copy.deepcopy(objs[name]), toks, copy.deepcopy(ch["after"]))
        except Exception:
            pass
    else:
        objs[name] = copy.deepcopy(ch["after"])


def _changes_count_problem(kind: Any, n: int) -> str | None:
    if n < 1:
        return "至少需要 1 条 change"
    if n > MAX_CHANGES:
        return "单节点最多 " + str(MAX_CHANGES) + " 条 change"
    if kind == "manual" and n != 1:
        return "manual 必须恰好 1 条 change（多目标请用 batch/ai/rerun）"
    if kind == "batch" and n < 2:
        return "batch 至少 2 条 change（多页/多目标原子批次）"
    return None


def _rel(root: Path, path: Path) -> str:
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return Path(path).resolve().as_posix()


def _ref_path(root: Path, target: Any) -> Path:
    s = str(target).strip()
    if TREE_ID_RE.fullmatch(s):
        return (root / TREES_DIR / (s + ".json")).resolve()
    p = Path(s).expanduser()
    if not p.is_absolute():
        cand = root / s
        if cand.is_file():
            p = cand
    return p.resolve()


def _node_by_id(doc: dict, node_id: str) -> dict:
    for n in doc["nodes"]:
        if n.get("id") == node_id:
            return n
    raise KeyError(node_id)


def _index_by_id(doc: dict, node_id: str) -> int:
    for i, n in enumerate(doc["nodes"]):
        if n.get("id") == node_id:
            return i
    raise KeyError(node_id)


def _path_to(doc: dict, node_id: str) -> list[str]:
    by_id = {n["id"]: n for n in doc["nodes"]}
    path: list[str] = []
    cur: str | None = node_id
    while cur is not None:
        n = by_id.get(cur)
        if n is None:
            break
        path.append(cur)
        cur = n.get("parent")
    path.reverse()
    return path


def _head_state(doc: dict, node_id: str | None = None) -> dict:
    by_id = {n["id"]: n for n in doc["nodes"]}
    cur: str | None = node_id if node_id is not None else doc["head"]
    chain: list[dict] = []
    while cur is not None:
        n = by_id[cur]
        chain.append(n)
        cur = n.get("parent")
    state = copy.deepcopy(doc["root_state"])
    for n in reversed(chain):
        for ch in n["changes"]:
            _apply_change(state, ch)
    return state


def _branches(doc: dict) -> list[dict]:
    nodes = doc["nodes"]
    by_id = {n["id"]: n for n in nodes}
    depths: dict[str, int] = {}
    for n in nodes:
        if n.get("parent") is None:
            depths[n["id"]] = 0
        else:
            depths[n["id"]] = depths.get(n["parent"], 0) + 1
    head = doc["head"]
    head_path = _path_to(doc, head)
    out: list[dict] = []
    for n in nodes:
        if n.get("children"):
            continue
        path = _path_to(doc, n["id"])
        fork = path[0]
        for a, b in zip(path, head_path):
            if a == b:
                fork = a
            else:
                break
        out.append({"tip": n["id"], "fork": fork, "fork_seq": by_id[fork]["seq"], "path": path, "depth": len(path) - 1, "is_head": n["id"] == head, "kind": n["kind"], "label": n["label"]})
    return out


def _depths(doc: dict) -> dict[str, int]:
    depths: dict[str, int] = {}
    for n in doc["nodes"]:
        if n.get("parent") is None:
            depths[n["id"]] = 0
        else:
            depths[n["id"]] = depths.get(n["parent"], 0) + 1
    return depths


def _evaluate(doc: Any, validate_schema: bool = True) -> dict:
    issues: list[dict] = []

    def add(code: str, path: str, reason: Any) -> None:
        issues.append({"code": code, "path": path, "reason": str(reason)[:300]})

    if not isinstance(doc, dict):
        add("schema_invalid", "$", "树记录必须是 JSON 对象")
        return {"issues": issues, "checks": list(CHECK_KEYS)}
    if validate_schema:
        for path, msg in _schema_errors("tree", doc):
            add("schema_invalid", path, msg)
    rs = doc.get("root_state")
    rs_prob = _state_problem(rs)
    if rs_prob:
        add("root_state_invalid", "$.root_state", rs_prob)
    title, created, stored_id = doc.get("title"), doc.get("created_at"), doc.get("id")
    if not _title_ok(title):
        add("title_invalid", "$.title", "title 必须为 1..200 无控制字符字符串")
    if not _at_ok(created):
        add("created_at_invalid", "$.created_at", "created_at 必须为 1..64 无控制字符字符串")
    if not rs_prob and _title_ok(title) and _at_ok(created):
        exp = _tree_id(title, rs, created)
        if stored_id != exp:
            add("id_mismatch", "$.id", "id 应为 " + exp + "（由 title/root_state/created_at 派生）")
    try:
        td_ok = doc.get("tree_digest") == digest({k: v for k, v in doc.items() if k != "tree_digest"})
    except (CanonicalError, TypeError, ValueError) as exc:
        td_ok = False
        add("tree_digest_mismatch", "$.tree_digest", "tree_digest 无法复算：" + str(exc)[:120])
    if not td_ok and not any(i["code"] == "tree_digest_mismatch" for i in issues):
        add("tree_digest_mismatch", "$.tree_digest", "tree_digest 与全文（去 tree_digest）复算不符")

    nodes_raw = doc.get("nodes")
    nodes = nodes_raw if isinstance(nodes_raw, list) else []
    id_to_idx: dict[str, int] = {}
    for i, n in enumerate(nodes):
        if isinstance(n, dict) and isinstance(n.get("id"), str) and n["id"] not in id_to_idx:
            id_to_idx[n["id"]] = i
    by_id = {nid: nodes[idx] for nid, idx in id_to_idx.items()}
    tree_id = stored_id if isinstance(stored_id, str) else ""
    seen_ids: set[str] = set()
    if not nodes:
        add("nodes_empty", "$.nodes", "nodes 至少包含 root init 节点")
    for i, n in enumerate(nodes):
        base = "$.nodes[" + str(i) + "]"
        if not isinstance(n, dict):
            add("node_invalid", base, "node 必须是对象")
            continue
        nid, parent, kind = n.get("id"), n.get("parent"), n.get("kind")
        if not isinstance(nid, str) or not NODE_ID_RE.fullmatch(nid):
            add("node_id_invalid", base + ".id", "node id 必须形如 un_<16hex>")
        elif nid in seen_ids:
            add("node_id_duplicate", base + ".id", "重复 node id " + nid)
        else:
            seen_ids.add(nid)
        if n.get("seq") != i:
            add("seq_mismatch", base + ".seq", "seq 应为 " + str(i) + "（nodes 按创建顺序）")
        if i == 0:
            if parent is not None:
                add("root_parent_invalid", base + ".parent", "root parent 必须为 null")
            if kind != "init":
                add("root_kind_invalid", base + ".kind", "root kind 必须为 init")
            if n.get("changes") != []:
                add("root_changes_invalid", base + ".changes", "root changes 必须为空数组")
        else:
            if not isinstance(parent, str) or parent not in by_id:
                add("parent_missing", base + ".parent", "parent 不存在：" + repr(parent))
            elif id_to_idx[parent] >= i:
                add("parent_not_ancestor", base + ".parent", "parent 必须早于当前节点（seq 更小）")
            if kind not in NODE_KINDS:
                add("kind_invalid", base + ".kind", "commit kind 只允许 " + "|".join(NODE_KINDS))
        aprob = _actor_problem(n.get("actor"))
        if aprob:
            add("actor_invalid", base + ".actor", aprob)
        elif i > 0 and kind in ACTOR_POLICY:
            pol = _actor_policy_problem(kind, n["actor"])
            if pol:
                add("actor_kind_mismatch", base + ".actor", pol)
        if not _at_ok(n.get("at")):
            add("at_invalid", base + ".at", "at 必须为 1..64 无控制字符字符串")
        if not _label_ok(n.get("label")):
            add("label_invalid", base + ".label", "label 必须为 1..200 无控制字符字符串")
        if isinstance(nid, str) and isinstance(kind, str) and (parent is None or isinstance(parent, str)) and tree_id:
            try:
                exp_nid = _node_id(tree_id, parent, i)
            except (CanonicalError, TypeError, ValueError):
                exp_nid = None
            if exp_nid is not None and nid != exp_nid:
                add("node_id_mismatch", base + ".id", "node id 应为 " + exp_nid)
        try:
            nd_ok = n.get("node_digest") == _node_digest_of(n)
        except (CanonicalError, TypeError, ValueError):
            nd_ok = False
        if not nd_ok:
            add("node_digest_mismatch", base + ".node_digest", "node_digest 与节点（去 node_digest/children）复算不符")

    expected_children: dict[str, list[str]] = {}
    for n in nodes:
        if isinstance(n, dict) and isinstance(n.get("parent"), str):
            expected_children.setdefault(n["parent"], []).append(n.get("id"))
    for i, n in enumerate(nodes):
        if not isinstance(n, dict):
            continue
        nid = n.get("id")
        exp_children = expected_children.get(nid, []) if isinstance(nid, str) else []
        if n.get("children") != exp_children:
            add("children_mismatch", "$.nodes[" + str(i) + "].children", "children 应为 " + repr(exp_children))
    shape_ok = bool(nodes)
    for i in range(1, len(nodes)):
        n = nodes[i]
        if not isinstance(n, dict):
            shape_ok = False
            continue
        p = n.get("parent")
        if not isinstance(p, str) or p not in id_to_idx or id_to_idx[p] >= i:
            shape_ok = False
    if nodes and isinstance(nodes[0], dict) and nodes[0].get("parent") is not None:
        shape_ok = False
    if not shape_ok:
        add("tree_shape_invalid", "$.nodes", "nodes 必须构成以 root 为根、parent 先于子节点的树")

    head = doc.get("head")
    if not isinstance(head, str) or head not in by_id:
        add("head_missing", "$.head", "head 不在 nodes 中：" + repr(head))

    states: dict[str, dict] = {}
    replay_ok = True
    if nodes and isinstance(nodes[0], dict) and not rs_prob:
        rid = nodes[0].get("id")
        if isinstance(rid, str):
            states[rid] = copy.deepcopy(rs)
        try:
            sd_ok = nodes[0].get("state_digest") == digest(rs)
        except (CanonicalError, TypeError, ValueError):
            sd_ok = False
        if not sd_ok:
            add("state_digest_mismatch", "$.nodes[0].state_digest", "root state_digest 与 root_state 复算不符")
            replay_ok = False
    for i in range(1, len(nodes)):
        n = nodes[i]
        if not isinstance(n, dict):
            continue
        base = "$.nodes[" + str(i) + "]"
        p = n.get("parent")
        pst = states.get(p) if isinstance(p, str) else None
        if pst is None:
            add("replay_parent_missing", base, "无法回放：parent " + repr(p) + " 无已计算状态")
            replay_ok = False
            continue
        tmp = copy.deepcopy(pst)
        changes = n.get("changes") if isinstance(n.get("changes"), list) else []
        kind = n.get("kind")
        cnt_prob = _changes_count_problem(kind, len(changes))
        if kind in NODE_KINDS and cnt_prob:
            add("changes_count_policy", base + ".changes", cnt_prob)
            replay_ok = False
        seen_targets: set[tuple[str, str]] = set()
        for j, ch in enumerate(changes):
            cpath = base + ".changes[" + str(j) + "]"
            if not isinstance(ch, dict):
                add("change_invalid", cpath, "change 必须是对象")
                replay_ok = False
                continue
            problem = _change_problem(ch)
            if problem is not None:
                code, msg = problem
                add(code if code in ("change_digest_mismatch", "change_noop") else "change_invalid", cpath, msg)
                replay_ok = False
            ident = _change_ident(ch)
            if ident in seen_targets:
                add("duplicate_change_target", cpath, "同一节点重复 target：" + repr(ident))
                replay_ok = False
            seen_targets.add(ident)
            trial = copy.deepcopy(tmp)
            try:
                _apply_change(trial, ch)
                tmp = trial
            except _ChangeError as ce:
                if ce.code != "change_invalid":
                    add(ce.code, cpath, ce.message)
                replay_ok = False
                try:
                    _force_apply(tmp, ch)
                except Exception:
                    pass
            except (CanonicalError, TypeError, ValueError, KeyError) as exc:
                add("change_invalid", cpath, "无法应用 change：" + str(exc)[:120])
                replay_ok = False
        nid = n.get("id")
        if isinstance(nid, str):
            states[nid] = tmp
        try:
            sd_ok = n.get("state_digest") == digest(tmp)
        except (CanonicalError, TypeError, ValueError):
            sd_ok = False
        if not sd_ok:
            add("state_digest_mismatch", base + ".state_digest", "state_digest 与回放状态复算不符")
            replay_ok = False
    if not replay_ok:
        add("state_replay_failed", "$.nodes", "状态回放未全部通过（见前述 change/state_digest 问题）")

    hist = doc.get("history") if isinstance(doc.get("history"), list) else []
    cursor: Any = nodes[0].get("id") if nodes and isinstance(nodes[0], dict) else None
    commit_no = 0
    hist_ok = True
    for k, h in enumerate(hist):
        hp = "$.history[" + str(k) + "]"
        if not isinstance(h, dict):
            add("history_invalid", hp, "history 条目必须是对象")
            hist_ok = False
            continue
        if h.get("seq") != k + 1:
            add("history_seq_mismatch", hp + ".seq", "history seq 应为 " + str(k + 1))
            hist_ok = False
        if not _at_ok(h.get("at")):
            add("history_at_invalid", hp + ".at", "history.at 必须为 1..64 无控制字符字符串")
            hist_ok = False
        if h.get("from") != cursor:
            add("history_chain_broken", hp + ".from", "history.from 应为 " + repr(cursor))
            hist_ok = False
        action, to = h.get("action"), h.get("to")
        if not isinstance(to, str) or to not in by_id:
            add("history_to_missing", hp + ".to", "history.to 不在 nodes 中：" + repr(to))
            hist_ok = False
            if isinstance(to, str):
                cursor = to
            continue
        frm = by_id.get(h.get("from")) if isinstance(h.get("from"), str) else None
        if action == "commit":
            commit_no += 1
            exp_node = nodes[commit_no].get("id") if commit_no < len(nodes) and isinstance(nodes[commit_no], dict) else None
            if to != exp_node:
                add("history_commit_order", hp + ".to", "第 " + str(commit_no) + " 个 commit 必须创建 nodes[" + str(commit_no) + "]（" + repr(exp_node) + "）")
                hist_ok = False
            target = by_id.get(to)
            if not isinstance(target, dict) or target.get("parent") != h.get("from"):
                add("history_commit_parent", hp + ".to", "commit 的 to.parent 必须等于 history.from")
                hist_ok = False
        elif action == "undo":
            if not isinstance(frm, dict) or frm.get("parent") != to:
                add("history_undo_target", hp + ".to", "undo 的 to 必须是 history.from 的 parent")
                hist_ok = False
        elif action == "redo":
            if not isinstance(frm, dict) or to not in (frm.get("children") or []):
                add("history_redo_target", hp + ".to", "redo 的 to 必须是 history.from 的 children 之一")
                hist_ok = False
        elif action == "goto":
            if h.get("from") == to:
                add("history_goto_noop", hp + ".to", "goto 的 from 与 to 不得相同（同点不记 history）")
                hist_ok = False
        else:
            add("history_action_invalid", hp + ".action", "未知 history.action：" + repr(action))
            hist_ok = False
        cursor = to
    if cursor != head:
        add("history_head_mismatch", "$.head", "history 末尾节点 " + repr(cursor) + " != head " + repr(head))
        hist_ok = False
    if commit_no != max(0, len(nodes) - 1):
        add("history_commit_count", "$.history", "history 中 commit 事件数 " + str(commit_no) + " != 非根节点数 " + str(max(0, len(nodes) - 1)))
        hist_ok = False
    return {"issues": issues, "checks": list(CHECK_KEYS)}


def _seal(doc: dict) -> dict:
    doc.pop("tree_digest", None)
    doc["tree_digest"] = digest(doc)
    return doc


def _write_doc(path: Path, doc: dict) -> None:
    # 读路径的 _evaluate(validate_schema=True) 已对旧记录做 closed schema 校验；新记录先在内存由 _self_verify
    # 做语义自检（含全部字段/策略/重放），operation 输出再经 closed schema 校验后落盘。
    write_bytes_atomic(path, canonical_bytes(doc))


def _self_verify(doc: dict) -> None:
    ev = _evaluate(doc, validate_schema=False)
    if ev["issues"]:
        first = ev["issues"][0]
        _err("NF-UTR-003", "内部自检失败：写入前复算不通过 " + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:200], result=ev)


def _verify_item(root: Path, p: Path, expect_digest: str | None = None) -> tuple[dict, Any]:
    stem = p.stem
    rel = _rel(root, p)
    try:
        doc = loads_strict(p.read_bytes())
    except (OSError, JsonParseError, CanonicalError, ValueError) as exc:
        issues = [{"code": "bad_json", "path": "$", "reason": "树文件不是合法严格 JSON（可能被改/坏文件）：" + str(exc)[:160]}]
        item = {"id": stem, "path": rel, "state": "invalid", "valid": False, "stale": False, "issues": issues, "tree_digest": "", "head": "", "node_count": 0, "title": ""}
        return item, None
    if not isinstance(doc, dict):
        issues = [{"code": "not_object", "path": "$", "reason": "树记录必须是 JSON 对象"}]
        item = {"id": stem, "path": rel, "state": "invalid", "valid": False, "stale": False, "issues": issues, "tree_digest": "", "head": "", "node_count": 0, "title": ""}
        return item, doc
    ev = _evaluate(doc)
    issues = list(ev["issues"])
    if expect_digest is not None and doc.get("tree_digest") != expect_digest:
        issues.append({"code": "expected_digest_mismatch", "path": "$.tree_digest", "reason": "--expect-digest 与当前 tree_digest 不符（调用方旧版本/树已变）"})
    nonstale = [i for i in issues if i.get("code") != "expected_digest_mismatch"]
    state = "invalid" if nonstale else ("stale" if issues else "valid")
    doc_id = doc.get("id") if isinstance(doc.get("id"), str) else ""
    tdig = doc.get("tree_digest") if isinstance(doc.get("tree_digest"), str) else ""
    head = doc.get("head") if isinstance(doc.get("head"), str) else ""
    title = doc.get("title") if isinstance(doc.get("title"), str) else ""
    node_count = len(doc.get("nodes")) if isinstance(doc.get("nodes"), list) else 0
    item = {"id": doc_id or stem, "path": rel, "state": state, "valid": state == "valid", "stale": state == "stale", "issues": issues, "tree_digest": tdig, "head": head, "node_count": node_count, "title": title}
    return item, doc


def verify(root: Any, target: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    if expect_digest is not None and (not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest)):
        _err("NF-UTR-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
    if expect_digest is not None and target is None:
        _err("NF-UTR-001", "verify 的 --expect-digest 只能与具体 TREE 同用", path="$.expect_digest")
    if target is not None:
        p = _ref_path(root, target)
        if p.is_symlink() or not p.is_file():
            _err("NF-UTR-002", "撤销树不存在或不是普通文件：" + str(p) + "（可用 nf undo-tree list 查看）", path=str(target))
        item, doc = _verify_item(root, p, expect_digest)
        state = item["state"]
        report: dict[str, Any] = {
            "schema": VERIFY_SCHEMA,
            "scope": "tree",
            "target": str(target),
            "state": state,
            "valid": state == "valid",
            "stale": state == "stale",
            "id": item["id"],
            "tree_path": item["path"],
            "tree_digest": item["tree_digest"],
            "head": item["head"],
            "node_count": item["node_count"],
            "counts": {"trees": 1, "nodes": item["node_count"], "valid": 1 if state == "valid" else 0, "invalid": 1 if state == "invalid" else 0, "stale": 1 if state == "stale" else 0},
            "issues": item["issues"],
            "checks": list(CHECK_KEYS) if isinstance(doc, dict) else [],
            "items": [item],
            "verify_digest": "",
        }
        report["verify_digest"] = digest({k: v for k, v in report.items() if k != "verify_digest"})
        _check_schema("verify", report, "verify 报告")
        return report
    items: list[dict] = []
    all_issues: list[dict] = []
    base = root / TREES_DIR
    if base.is_dir() and not base.is_symlink():
        for p in sorted(base.glob("*.json")):
            if p.is_symlink() or not p.is_file():
                continue
            item, _doc = _verify_item(root, p, None)
            items.append(item)
            all_issues.extend(item["issues"])
    counts = {
        "trees": len(items),
        "nodes": sum(i["node_count"] for i in items),
        "valid": sum(1 for i in items if i["state"] == "valid"),
        "invalid": sum(1 for i in items if i["state"] == "invalid"),
        "stale": sum(1 for i in items if i["state"] == "stale"),
    }
    state = "invalid" if counts["invalid"] else ("stale" if counts["stale"] else "valid")
    report = {
        "schema": VERIFY_SCHEMA, "scope": "all", "target": None, "state": state, "valid": state == "valid", "stale": state == "stale",
        "id": "", "tree_path": "", "tree_digest": "", "head": "", "node_count": counts["nodes"],
        "counts": counts, "issues": all_issues, "checks": [], "items": items, "verify_digest": "",
    }
    report["verify_digest"] = digest({k: v for k, v in report.items() if k != "verify_digest"})
    _check_schema("verify", report, "verify 报告")
    return report


def _load_verified(root: Path, target: Any, expect_digest: Any = None) -> tuple[dict, Path, dict]:
    if expect_digest is not None and (not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest)):
        _err("NF-UTR-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
    p = _ref_path(root, target)
    if p.is_symlink() or not p.is_file():
        _err("NF-UTR-002", "撤销树不存在或不是普通文件：" + str(p) + "（可用 nf undo-tree list 查看）", path=str(target))
    item, _doc = _verify_item(root, p, expect_digest)
    if item["state"] == "invalid":
        first = (item["issues"] or [{}])[0]
        _err("NF-UTR-003", "全局撤销树完整性校验失败（invalid）：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:240], path=first.get("path"), result=item)
    if item["state"] == "stale":
        first = (item["issues"] or [{}])[0]
        _err("NF-UTR-004", "全局撤销树已 stale：" + str(first.get("code")) + " @ " + str(first.get("path")) + " " + str(first.get("reason"))[:240], path=first.get("path"), result=item)
    try:
        doc = loads_strict(p.read_bytes())
    except (OSError, JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-UTR-002", "树文件不可读/坏 JSON：" + str(exc)[:200], path=str(target))
    return doc, p, item


def _operation_doc(action: str, written: bool, already: bool, doc: dict, path: Path, root: Path, from_head: str | None, node: dict, head_state: dict) -> dict:
    hnode = _node_by_id(doc, doc["head"])
    res = {
        "schema": OPERATION_SCHEMA, "action": action, "written": bool(written), "already": bool(already),
        "id": doc["id"], "title": doc["title"], "tree_path": _rel(root, path), "from_head": from_head,
        "head": doc["head"], "head_seq": hnode["seq"], "head_state": head_state, "node": copy.deepcopy(node),
        "node_count": len(doc["nodes"]), "history_count": len(doc["history"]), "tree_digest": doc["tree_digest"],
    }
    _check_schema("operation", res, "operation 结果")
    return res


def init(root: Any, title: Any, state: Any, at: Any = None) -> dict:
    root = Path(root).resolve()
    title_n = _norm_title(title)
    created_at = _norm_at(at, "--at")
    rs = _norm_root_state(state)
    tree_id = _tree_id(title_n, rs, created_at)
    p = root / TREES_DIR / (tree_id + ".json")
    rid = _node_id(tree_id, None, 0)
    root_node: dict[str, Any] = {
        "id": rid, "seq": 0, "parent": None, "children": [], "kind": "init", "actor": {"kind": "system", "id": "init"},
        "at": created_at, "label": "initial state", "changes": [], "state_digest": digest(rs), "node_digest": "",
    }
    root_node["node_digest"] = _node_digest_of(root_node)
    doc = {"schema": TREE_SCHEMA, "id": tree_id, "title": title_n, "root_state": rs, "nodes": [root_node], "head": rid, "created_at": created_at, "history": [], "tree_digest": ""}
    _seal(doc)
    _check_schema("tree", doc, "撤销树记录")
    if p.exists() or p.is_symlink():
        if p.is_symlink() or not p.is_file():
            _err("NF-UTR-002", "目标路径已存在但不是普通文件：" + str(p), path=str(p))
        try:
            existing = loads_strict(p.read_bytes())
        except (OSError, JsonParseError, CanonicalError, ValueError) as exc:
            _err("NF-UTR-006", "同一 id 的树文件已存在但不可解析（拒绝覆盖）：" + str(exc)[:160], path=str(p))
        if existing != doc:
            _err("NF-UTR-006", "同一 title/root_state/--at 派生的树 id 已存在但内容不同（拒绝覆盖；改 --title 或 --at）", path=str(p))
        return _operation_doc("init", False, True, existing, p, root, None, existing["nodes"][0], _head_state(existing, rid))
    _self_verify(doc)
    _write_doc(p, doc)
    return _operation_doc("init", True, False, doc, p, root, None, root_node, copy.deepcopy(rs))


def commit(root: Any, target: Any, kind: Any, actor: Any, label: Any, changes: Any, at: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    if not isinstance(kind, str) or kind not in NODE_KINDS:
        _err("NF-UTR-001", "--kind 只允许 manual|batch|ai|rerun，实际 " + repr(kind), path="$.kind")
    actor_n = _parse_actor(actor)
    pol = _actor_policy_problem(kind, actor_n)
    if pol:
        _err("NF-UTR-006", pol, path="$.actor")
    label_n = _norm_label(label)
    event_at = _norm_at(at, "--at")
    if not isinstance(changes, list) or not changes:
        _err("NF-UTR-001", "--changes 必须是非空数组（每项 {path,before,after[,pointer,before_digest,after_digest]}）", path="$.changes")
    if len(changes) > MAX_CHANGES:
        _err("NF-UTR-006", "单节点 change 数不得超过 " + str(MAX_CHANGES), path="$.changes")
    if expect_digest is not None and (not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest)):
        _err("NF-UTR-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
    doc, p, _item = _load_verified(root, target, expect_digest)
    nodes = doc["nodes"]
    if len(nodes) >= MAX_NODES:
        _err("NF-UTR-006", "节点数已达 " + str(MAX_NODES) + " 上限，不能再 commit", path="$.nodes")
    old_head = doc["head"]
    current = _head_state(doc)
    normalized: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for i, raw in enumerate(changes):
        ch = _norm_change(raw)
        ident = _change_ident(ch)
        if ident in seen:
            _err("NF-UTR-006", "同一节点内 change target 重复：" + repr(ident), path="$.changes[" + str(i) + "]")
        seen.add(ident)
        normalized.append(ch)
    cnt_prob = _changes_count_problem(kind, len(normalized))
    if cnt_prob:
        _err("NF-UTR-006", cnt_prob, path="$.changes")
    working = copy.deepcopy(current)
    for i, ch in enumerate(normalized):
        try:
            _apply_change(working, ch)
        except _ChangeError as ce:
            _err("NF-UTR-005", "commit 拒绝（零写）：change[" + str(i) + "] " + ce.code + ": " + ce.message, path="$.changes[" + str(i) + "]")
    seq = len(nodes)
    nid = _node_id(doc["id"], old_head, seq)
    new_node: dict[str, Any] = {"id": nid, "seq": seq, "parent": old_head, "children": [], "kind": kind, "actor": actor_n, "at": event_at, "label": label_n, "changes": normalized, "state_digest": digest(working), "node_digest": ""}
    new_node["node_digest"] = _node_digest_of(new_node)
    new_doc = copy.deepcopy(doc)
    new_doc["nodes"].append(new_node)
    new_doc["nodes"][_index_by_id(new_doc, old_head)]["children"].append(nid)
    new_doc["head"] = nid
    new_doc["history"].append({"seq": len(new_doc["history"]) + 1, "action": "commit", "at": event_at, "from": old_head, "to": nid})
    _seal(new_doc)
    _self_verify(new_doc)
    _write_doc(p, new_doc)
    return _operation_doc("commit", True, False, new_doc, p, root, old_head, new_node, working)


def undo(root: Any, target: Any, at: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    event_at = _norm_at(at, "--at")
    doc, p, _item = _load_verified(root, target, expect_digest)
    old = doc["head"]
    parent = _node_by_id(doc, old).get("parent")
    if parent is None:
        _err("NF-UTR-005", "已在根节点（head=" + str(old) + "），无父节点可 undo", path="$.head")
    new_doc = copy.deepcopy(doc)
    new_doc["head"] = parent
    new_doc["history"].append({"seq": len(new_doc["history"]) + 1, "action": "undo", "at": event_at, "from": old, "to": parent})
    _seal(new_doc)
    _self_verify(new_doc)
    _write_doc(p, new_doc)
    return _operation_doc("undo", True, False, new_doc, p, root, old, _node_by_id(new_doc, parent), _head_state(new_doc))


def redo(root: Any, target: Any, child: Any = None, at: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    event_at = _norm_at(at, "--at")
    doc, p, _item = _load_verified(root, target, expect_digest)
    old = doc["head"]
    children = list(_node_by_id(doc, old)["children"])
    if not children:
        _err("NF-UTR-005", "当前 head " + str(old) + " 没有子节点，无法 redo", path="$.head")
    if child is None:
        if len(children) != 1:
            _err("NF-UTR-001", "当前 head 有多个子分支，redo 必须显式 --child NODE（候选：" + ",".join(children) + "）", path="$.child")
        child_id = children[0]
    else:
        if not isinstance(child, str) or not child.strip():
            _err("NF-UTR-001", "--child 必须为 un_<16hex> 节点 id", path="$.child")
        child_id = child.strip()
        if child_id not in children:
            _err("NF-UTR-005", "redo 目标 " + repr(child_id) + " 不是当前 head 的子节点（children=" + ",".join(children) + "）", path="$.child")
    new_doc = copy.deepcopy(doc)
    new_doc["head"] = child_id
    new_doc["history"].append({"seq": len(new_doc["history"]) + 1, "action": "redo", "at": event_at, "from": old, "to": child_id})
    _seal(new_doc)
    _self_verify(new_doc)
    _write_doc(p, new_doc)
    return _operation_doc("redo", True, False, new_doc, p, root, old, _node_by_id(new_doc, child_id), _head_state(new_doc))


def goto(root: Any, target: Any, node_id: Any, at: Any = None, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    event_at = _norm_at(at, "--at")
    if not isinstance(node_id, str) or not NODE_ID_RE.fullmatch(node_id.strip()):
        _err("NF-UTR-001", "--node 必须为 un_<16hex> 节点 id，实际 " + repr(node_id), path="$.node")
    nid = node_id.strip()
    doc, p, _item = _load_verified(root, target, expect_digest)
    by_id = {n["id"]: n for n in doc["nodes"]}
    if nid not in by_id:
        _err("NF-UTR-005", "节点不存在：" + nid + "（用 nf undo-tree tree TREE 查看全部节点）", path="$.node")
    old = doc["head"]
    if nid == old:
        return _operation_doc("goto", False, True, doc, p, root, old, by_id[nid], _head_state(doc))
    new_doc = copy.deepcopy(doc)
    new_doc["head"] = nid
    new_doc["history"].append({"seq": len(new_doc["history"]) + 1, "action": "goto", "at": event_at, "from": old, "to": nid})
    _seal(new_doc)
    _self_verify(new_doc)
    _write_doc(p, new_doc)
    return _operation_doc("goto", True, False, new_doc, p, root, old, by_id[nid], _head_state(new_doc))


def _show_doc(doc: dict) -> dict:
    nodes = doc["nodes"]
    head = doc["head"]
    depths = _depths(doc)
    tips = [{"node_id": n["id"], "seq": n["seq"], "kind": n["kind"], "label": n["label"], "depth": depths[n["id"]], "is_head": n["id"] == head} for n in nodes if not n["children"]]
    out = {
        "schema": SHOW_SCHEMA, "id": doc["id"], "title": doc["title"], "state": "valid", "created_at": doc["created_at"],
        "head": head, "head_seq": _node_by_id(doc, head)["seq"], "head_state": _head_state(doc),
        "head_path": _path_to(doc, head), "root_state": copy.deepcopy(doc["root_state"]),
        "node_count": len(nodes), "commit_count": len(nodes) - 1, "branch_count": len(tips), "history_count": len(doc["history"]),
        "tips": tips, "nodes": copy.deepcopy(nodes), "history": copy.deepcopy(doc["history"]),
        "tree_digest": doc["tree_digest"], "show_digest": "",
    }
    out["show_digest"] = digest({k: v for k, v in out.items() if k != "show_digest"})
    return out


def show(root: Any, target: Any, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    doc, _p, _item = _load_verified(root, target, expect_digest)
    out = _show_doc(doc)
    _check_schema("show", out, "show 结果")
    return out


def _tree_view_doc(doc: dict) -> dict:
    nodes = doc["nodes"]
    head = doc["head"]
    depths = _depths(doc)
    head_path = _path_to(doc, head)
    head_set = set(head_path)
    branches = _branches(doc)
    tips = [{"node_id": n["id"], "seq": n["seq"], "kind": n["kind"], "label": n["label"], "depth": depths[n["id"]], "is_head": n["id"] == head} for n in nodes if not n["children"]]
    summary = [{"id": n["id"], "seq": n["seq"], "parent": n["parent"], "children": list(n["children"]), "kind": n["kind"], "actor": copy.deepcopy(n["actor"]), "at": n["at"], "label": n["label"], "change_count": len(n["changes"]), "depth": depths[n["id"]], "is_head": n["id"] == head, "on_head_path": n["id"] in head_set} for n in nodes]
    out = {
        "schema": TREE_VIEW_SCHEMA, "id": doc["id"], "title": doc["title"], "state": "valid", "head": head, "head_seq": _node_by_id(doc, head)["seq"],
        "root": nodes[0]["id"], "node_count": len(nodes), "commit_count": len(nodes) - 1, "branch_count": len(branches), "max_depth": max(depths.values()) if depths else 0,
        "head_path": head_path, "tips": tips, "branches": branches, "nodes": summary, "head_state": _head_state(doc),
        "tree_digest": doc["tree_digest"], "view_digest": "",
    }
    out["view_digest"] = digest({k: v for k, v in out.items() if k != "view_digest"})
    return out


def tree(root: Any, target: Any, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    doc, _p, _item = _load_verified(root, target, expect_digest)
    out = _tree_view_doc(doc)
    _check_schema("tree_view", out, "tree 结果")
    return out


def branches(root: Any, target: Any, expect_digest: Any = None) -> dict:
    root = Path(root).resolve()
    doc, _p, _item = _load_verified(root, target, expect_digest)
    head = doc["head"]
    br = _branches(doc)
    out = {
        "schema": BRANCHES_SCHEMA, "id": doc["id"], "title": doc["title"], "state": "valid", "head": head, "head_seq": _node_by_id(doc, head)["seq"],
        "head_path": _path_to(doc, head), "branches": br, "children": {n["id"]: list(n["children"]) for n in doc["nodes"]},
        "count": len(br), "node_count": len(doc["nodes"]), "tree_digest": doc["tree_digest"], "view_digest": "",
    }
    out["view_digest"] = digest({k: v for k, v in out.items() if k != "view_digest"})
    _check_schema("branches", out, "branches 结果")
    return out


def list_trees(root: Any) -> dict:
    root = Path(root).resolve()
    items: list[dict] = []
    base = root / TREES_DIR
    if base.is_dir() and not base.is_symlink():
        for p in sorted(base.glob("*.json")):
            if p.is_symlink() or not p.is_file():
                continue
            item, _doc = _verify_item(root, p, None)
            items.append(item)
    counts = {"valid": sum(1 for i in items if i["state"] == "valid"), "invalid": sum(1 for i in items if i["state"] == "invalid"), "stale": sum(1 for i in items if i["state"] == "stale")}
    out = {
        "schema": LIST_SCHEMA, "root": str(root), "trees": items, "count": len(items), "counts": counts,
        "invalid": [i["id"] or i["path"] for i in items if i["state"] == "invalid"],
        "stale": [i["id"] or i["path"] for i in items if i["state"] == "stale"],
        "list_digest": "",
    }
    out["list_digest"] = digest({k: v for k, v in out.items() if k != "list_digest"})
    _check_schema("list", out, "list 结果")
    return out


def render_operation(res: dict) -> str:
    node = res.get("node") or {}
    return ("undo-tree " + str(res.get("action")) + " written=" + ("true" if res.get("written") else "false") + " already=" + ("true" if res.get("already") else "false")
            + " id=" + str(res.get("id")) + " head=" + str(res.get("head")) + " seq=" + str(res.get("head_seq")) + " node=" + str(node.get("id")) + " tree_digest=" + str(res.get("tree_digest")))


def render_show(res: dict) -> str:
    lines = ["undo-tree show id=" + str(res.get("id")) + " title=" + str(res.get("title")),
             "head=" + str(res.get("head")) + " seq=" + str(res.get("head_seq")) + " nodes=" + str(res.get("node_count")) + " branches=" + str(res.get("branch_count")),
             "head_path=" + " -> ".join(res.get("head_path") or [])]
    for page, text in (res.get("head_state") or {}).get("pages", {}).items():
        lines.append("  page " + page + ": " + str(len(text)) + " chars digest=" + digest(text)[:12])
    for name, val in (res.get("head_state") or {}).get("objects", {}).items():
        lines.append("  object " + name + ": digest=" + digest(val)[:12])
    return "\n".join(lines)


def render_tree(res: dict) -> str:
    lines = ["undo-tree tree id=" + str(res.get("id")) + " head=" + str(res.get("head")) + " seq=" + str(res.get("head_seq")) + " nodes=" + str(res.get("node_count")) + " branches=" + str(res.get("branch_count"))]
    for n in res.get("nodes") or []:
        mark = "*" if n.get("id") == res.get("head") else " "
        lines.append("  " * int(n.get("depth") or 0) + mark + " " + str(n.get("id")) + " seq=" + str(n.get("seq")) + " kind=" + str(n.get("kind")) + " label=" + str(n.get("label")))
    for b in res.get("branches") or []:
        lines.append("  branch tip=" + str(b.get("tip")) + " fork=" + str(b.get("fork")) + " depth=" + str(b.get("depth")) + (" [HEAD]" if b.get("is_head") else ""))
    return "\n".join(lines)


def render_branches(res: dict) -> str:
    lines = ["undo-tree branches id=" + str(res.get("id")) + " head=" + str(res.get("head")) + " count=" + str(res.get("count"))]
    for b in res.get("branches") or []:
        lines.append(("HEAD " if b.get("is_head") else "     ") + "tip=" + str(b.get("tip")) + " fork=" + str(b.get("fork")) + " depth=" + str(b.get("depth")) + " kind=" + str(b.get("kind")) + " label=" + str(b.get("label")))
    return "\n".join(lines)


def render_list(res: dict) -> str:
    c = res.get("counts") or {}
    lines = ["undo-tree list trees=" + str(res.get("count")) + " valid=" + str(c.get("valid")) + " invalid=" + str(c.get("invalid")) + " stale=" + str(c.get("stale"))]
    for t in res.get("trees") or []:
        lines.append("  " + str(t.get("state")) + " " + str(t.get("id")) + " title=" + str(t.get("title")) + " head=" + str(t.get("head")) + " nodes=" + str(t.get("node_count")))
    return "\n".join(lines)


def render_verify(res: dict) -> str:
    c = res.get("counts") or {}
    lines = ["undo-tree verify scope=" + str(res.get("scope")) + " state=" + str(res.get("state")) + " trees=" + str(c.get("trees")) + " nodes=" + str(c.get("nodes")) + " valid=" + str(c.get("valid")) + " invalid=" + str(c.get("invalid")) + " stale=" + str(c.get("stale"))]
    for issue in (res.get("issues") or [])[:10]:
        lines.append("  issue " + str(issue.get("code")) + " @ " + str(issue.get("path")) + " " + str(issue.get("reason")))
    return "\n".join(lines)
