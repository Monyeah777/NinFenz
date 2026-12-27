"""V7-04 生产单分支 what-if（nf-order-branch/1 + nf-order-branchset/1）纯 Python 引擎。

从任意主线生产单复制可复用字段并整字段套用 --overrides，生成全新独立 draft order（新 id）；
原主线/父单字节与 digest 永不改写。同一主线可并行多条支线；支线之间用结构化字段 diff 对比。
branch-adopt（显式 --confirm + 非空 --reason + 具名 --by）把选中支线标 adopted 并把主线指针
（<root>/order-branches/sets/<main_order_id>.json 的 current_main_order_id/current_main_branch_id）
移到支线订单；被替换的前任支线标 superseded；旧主线订单文件保留不改、adoptions[] 只追加。
branch-discard 只把 active 支线标 discarded + reason/by；主线指针/主线订单字节不变。
branch-show/list/tree/lineage 查来源/采纳/丢弃/追加历史；branch_digest / branchset_digest 被改即
fail-closed。纯 Python CLI/模块：不新增 Rust op / capability-registry entry / MCP 工具 / Studio 页。
"""
from __future__ import annotations

import copy
import datetime
import json as _json
import os
import re
import secrets
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from . import core
from .canonical import CanonicalError, canonical_bytes, digest
from .errors import AppError
from .io_utils import ensure_dir, read_json, write_bytes_atomic, write_json_atomic
from .paths import schema_dir

SCHEMA = "nf-order-branch/1"
BRANCHSET_SCHEMA = "nf-order-branchset/1"
SHOW_SCHEMA = "nf-order-branch-show/1"
LIST_SCHEMA = "nf-order-branch-list/1"
DIFF_SCHEMA = "nf-order-branch-diff/1"
TREE_SCHEMA = "nf-order-branch-tree/1"
LINEAGE_SCHEMA = "nf-order-branch-lineage/1"
CREATE_SCHEMA = "nf-order-branch-create/1"
ADOPT_SCHEMA = "nf-order-branch-adopt/1"
DISCARD_SCHEMA = "nf-order-branch-discard/1"

BRANCH_ID_RE = re.compile(r"^obr_[a-z0-9][a-z0-9-]{1,62}$")
ORDER_ID_RE = re.compile(r"^po_[a-z0-9][a-z0-9-]{1,62}$")
BRANCH_FILE_RE = re.compile(r"^obr_[a-z0-9][a-z0-9-]{1,62}\.json$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
TOP_PATH_RE = re.compile(r"^\$\.([A-Za-z_][A-Za-z0-9_]*)")

# 续作/分支复制与 diff 的字段白名单（也是 override 允许键，顺序即输出顺序）。
REUSABLE_FIELDS = ("title", "intent", "inputs", "recipe", "parameters", "targets", "gates", "tags")
# override 的键别名 -> 订单字段名（goal <-> intent；params <-> parameters）。
OVERRIDE_ALIASES = {
    "inputs": "inputs",
    "recipe": "recipe",
    "parameters": "parameters",
    "params": "parameters",
    "goal": "intent",
    "intent": "intent",
    "targets": "targets",
    "gates": "gates",
    "title": "title",
    "tags": "tags",
}
OVERRIDE_KEYS = ("inputs", "recipe", "parameters", "params", "goal", "intent", "targets", "gates", "title", "tags")
STATES = ("active", "adopted", "discarded", "superseded")
VALID_CODES = (
    "NF-OBR-001", "NF-OBR-002", "NF-OBR-003", "NF-OBR-004", "NF-OBR-005", "NF-OBR-006",
    "NF-OBR-007", "NF-OBR-008", "NF-OBR-009", "NF-OBR-010", "NF-OBR-011", "NF-OBR-012", "NF-OBR-013",
)


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")


def branch_schema_path() -> Path:
    return schema_dir() / "order-branch" / "nf-order-branch.schema.json"


def branchset_schema_path() -> Path:
    return schema_dir() / "order-branch" / "nf-order-branchset.schema.json"


# --------------------------------------------------------------------------- digests

def branch_digest(doc: dict) -> str:
    """branch_digest = sha256(canonical(记录去掉 branch_digest))。"""
    return digest({k: v for k, v in doc.items() if k != "branch_digest"})


def branchset_digest(doc: dict) -> str:
    """branchset_digest = sha256(canonical(记录去掉 branchset_digest))。"""
    return digest({k: v for k, v in doc.items() if k != "branchset_digest"})


def adoption_payload(branch_id: str, seq: int, from_main_order_id: str, to_main_order_id: str,
                     adopted_at: str, adopted_by: str, reason: str) -> dict:
    return {"branch_id": branch_id, "seq": seq, "from_main_order_id": from_main_order_id,
            "to_main_order_id": to_main_order_id, "adopted_at": adopted_at,
            "adopted_by": adopted_by, "reason": reason}


def adoption_digest(payload: dict) -> str:
    return digest(payload)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _issue(code: str, path: str, message: str, fix: str = "") -> dict:
    return {"code": code, "path": path, "message": message,
            "fix": fix or "按 app/schema/order-branch/ 的闭合 schema 修复；不要手改支线/台账文件"}


def _raise_issues(issues: list[dict]) -> None:
    first = issues[0]
    code = first.get("code") if first.get("code") in VALID_CODES else "NF-OBR-001"
    raise AppError(code, message=f"{first.get('message', '生产单分支不合法')}（共 {len(issues)} 条）",
                   fix=first.get("fix") or "按 issues[].path/fix 修复", path=first.get("path"),
                   result={"issues": issues})


# --------------------------------------------------------------------------- validation: branch

def validate_branch_schema(doc: Any) -> list[dict]:
    if not isinstance(doc, dict):
        return [_issue("NF-OBR-001", "$", "支线顶层必须是 JSON object")]
    path = branch_schema_path()
    if not path.is_file():
        return [_issue("NF-OBR-001", "$", f"支线 schema 缺失: {path}")]
    try:
        schema = _json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [_issue("NF-OBR-001", "$", f"支线 schema 不可读: {exc}")]
    try:
        from jsonschema import Draft202012Validator  # noqa: PLC0415
    except ImportError:  # pragma: no cover
        return []
    errs = sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    out = []
    for e in errs:
        p = "$" + "".join(f"[{x}]" if isinstance(x, int) else f".{x}" for x in e.absolute_path)
        out.append(_issue("NF-OBR-001", p, e.message))
    return out


def _nonempty_str(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip())


def validate_branch(doc: Any) -> list[dict]:
    """schema + 语义不变量 + branch_digest 复算。空列表 = 合法。"""
    issues = validate_branch_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    try:
        canonical_bytes(doc)
    except CanonicalError as exc:
        issues.append(_issue("NF-OBR-001", "$", f"支线不可 canonical（禁浮点/非字符串键）: {exc}"))
        return issues
    state = doc.get("state")
    ov = doc.get("overrides") or {}
    delta = doc.get("delta") or {}
    expected_fields = [f for f in REUSABLE_FIELDS if f in ov]
    got_fields = list(delta.get("override_fields") or [])
    if got_fields != expected_fields:
        issues.append(_issue("NF-OBR-001", "$.delta.override_fields",
                             f"override_fields 必须等于 overrides 的键（按白名单顺序）: 期望 {expected_fields}，实际 {got_fields}"))
    if delta.get("change_count") != len(delta.get("changed_paths") or []):
        issues.append(_issue("NF-OBR-001", "$.delta.change_count", "change_count 必须等于 changed_paths 的长度"))
    fields_set = set(expected_fields)
    for j, p in enumerate(delta.get("changed_paths") or []):
        m = TOP_PATH_RE.match(p) if isinstance(p, str) else None
        if not m or m.group(1) not in fields_set:
            issues.append(_issue("NF-OBR-001", f"$.delta.changed_paths[{j}]",
                                 f"changed_paths 路径非法或未在 overrides 中声明: {p!r}"))
    if doc.get("parent_order_id") == doc.get("branch_order_id"):
        issues.append(_issue("NF-OBR-001", "$.branch_order_id", "branch_order_id 不能等于 parent_order_id（支线必须是全新独立订单）"))
    adopt_keys = ("adopted_at", "adopted_by", "adopt_reason", "adoption_seq", "adoption_digest")
    sup_keys = ("superseded_at", "superseded_by", "superseded_reason")
    dis_keys = ("discarded_at", "discarded_by", "discard_reason")
    def _all_none(keys: tuple[str, ...], ctx: str) -> None:
        for k in keys:
            if doc.get(k) is not None:
                issues.append(_issue("NF-OBR-001", f"$.{k}", f"state={ctx} 要求 {k}=null"))
    if state == "active":
        _all_none(adopt_keys, "active")
        _all_none(sup_keys, "active")
        _all_none(dis_keys, "active")
    elif state == "adopted":
        for k in ("adopted_at", "adopted_by", "adopt_reason", "adoption_digest"):
            if doc.get(k) is None:
                issues.append(_issue("NF-OBR-001", f"$.{k}", f"state=adopted 必须记录 {k}"))
        if not _is_int(doc.get("adoption_seq")) or doc.get("adoption_seq", 0) < 1:
            issues.append(_issue("NF-OBR-001", "$.adoption_seq", "state=adopted 必须给 adoption_seq >= 1"))
        if not _nonempty_str(doc.get("adopt_reason")):
            issues.append(_issue("NF-OBR-001", "$.adopt_reason", "adopted 必须有非空 adopt_reason"))
        _all_none(sup_keys, "adopted")
        _all_none(dis_keys, "adopted")
    elif state == "superseded":
        for k in ("adopted_at", "adopted_by", "adopt_reason", "adoption_digest"):
            if doc.get(k) is None:
                issues.append(_issue("NF-OBR-001", f"$.{k}", f"state=superseded 必须保留 {k}（曾被采纳）"))
        if not _is_int(doc.get("adoption_seq")) or doc.get("adoption_seq", 0) < 1:
            issues.append(_issue("NF-OBR-001", "$.adoption_seq", "state=superseded 必须保留 adoption_seq >= 1"))
        for k in ("superseded_at", "superseded_by"):
            if doc.get(k) is None:
                issues.append(_issue("NF-OBR-001", f"$.{k}", f"state=superseded 必须记录 {k}"))
        _all_none(dis_keys, "superseded")
    elif state == "discarded":
        for k in ("discarded_at", "discarded_by"):
            if doc.get(k) is None:
                issues.append(_issue("NF-OBR-001", f"$.{k}", f"state=discarded 必须记录 {k}"))
        if not _nonempty_str(doc.get("discard_reason")):
            issues.append(_issue("NF-OBR-001", "$.discard_reason", "discarded 必须有非空 discard_reason"))
        _all_none(adopt_keys, "discarded")
        _all_none(sup_keys, "discarded")
    expected = branch_digest(doc)
    if doc.get("branch_digest") != expected:
        issues.append(_issue("NF-OBR-003", "$.branch_digest",
                             f"branch_digest 不符：声明={doc.get('branch_digest')} 复算={expected}（支线记录被改/损坏）",
                             "从可信备份恢复；不要手改支线记录或摘要"))
    return issues


# --------------------------------------------------------------------------- validation: branchset

def validate_branchset_schema(doc: Any) -> list[dict]:
    if not isinstance(doc, dict):
        return [_issue("NF-OBR-001", "$", "主线台账顶层必须是 JSON object")]
    path = branchset_schema_path()
    if not path.is_file():
        return [_issue("NF-OBR-001", "$", f"主线台账 schema 缺失: {path}")]
    try:
        schema = _json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [_issue("NF-OBR-001", "$", f"主线台账 schema 不可读: {exc}")]
    try:
        from jsonschema import Draft202012Validator  # noqa: PLC0415
    except ImportError:  # pragma: no cover
        return []
    errs = sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    out = []
    for e in errs:
        p = "$" + "".join(f"[{x}]" if isinstance(x, int) else f".{x}" for x in e.absolute_path)
        out.append(_issue("NF-OBR-001", p, e.message))
    return out


def validate_branchset(doc: Any) -> list[dict]:
    issues = validate_branchset_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    try:
        canonical_bytes(doc)
    except CanonicalError as exc:
        issues.append(_issue("NF-OBR-001", "$", f"主线台账不可 canonical: {exc}"))
        return issues
    if doc.get("main_order_id") != doc.get("initial_main_order_id"):
        issues.append(_issue("NF-OBR-001", "$.main_order_id", "main_order_id 必须等于 initial_main_order_id（台账以初始主线为根）"))
    ads = doc.get("adoptions") or []
    if not ads:
        if doc.get("current_main_branch_id") is not None:
            issues.append(_issue("NF-OBR-001", "$.current_main_branch_id", "尚无采纳记录时 current_main_branch_id 必须为 null"))
        if doc.get("current_main_order_id") != doc.get("initial_main_order_id"):
            issues.append(_issue("NF-OBR-001", "$.current_main_order_id", "尚无采纳记录时 current_main_order_id 必须等于 initial_main_order_id"))
    else:
        prev_to = doc.get("initial_main_order_id")
        for i, a in enumerate(ads):
            if a.get("seq") != i + 1:
                issues.append(_issue("NF-OBR-001", f"$.adoptions[{i}].seq", f"adoptions 必须按 seq=1..N 追加：期望 {i + 1}，实际 {a.get('seq')!r}"))
            if a.get("from_main_order_id") != prev_to:
                issues.append(_issue("NF-OBR-001", f"$.adoptions[{i}].from_main_order_id",
                                     f"第 {i + 1} 次采纳的 from_main_order_id 必须等于上一任 main（{prev_to!r}）"))
            if a.get("to_main_order_id") == a.get("from_main_order_id"):
                issues.append(_issue("NF-OBR-001", f"$.adoptions[{i}].to_main_order_id", "采纳不能把主线指向自己（to == from）"))
            payload = {k: a.get(k) for k in ("branch_id", "seq", "from_main_order_id", "to_main_order_id", "adopted_at", "adopted_by", "reason")}
            ed = adoption_digest(payload)
            if a.get("adoption_digest") != ed:
                issues.append(_issue("NF-OBR-003", f"$.adoptions[{i}].adoption_digest",
                                     f"adoption_digest 不符：声明={a.get('adoption_digest')} 复算={ed}（采纳记录被改）",
                                     "从可信备份恢复；不要手改 adoptions[]"))
            prev_to = a.get("to_main_order_id")
        last = ads[-1]
        if doc.get("current_main_branch_id") != last.get("branch_id"):
            issues.append(_issue("NF-OBR-001", "$.current_main_branch_id", "current_main_branch_id 必须等于最后一条采纳记录的 branch_id"))
        if doc.get("current_main_order_id") != last.get("to_main_order_id"):
            issues.append(_issue("NF-OBR-001", "$.current_main_order_id", "current_main_order_id 必须等于最后一条采纳记录的 to_main_order_id"))
    expected = branchset_digest(doc)
    if doc.get("branchset_digest") != expected:
        issues.append(_issue("NF-OBR-003", "$.branchset_digest",
                             f"branchset_digest 不符：声明={doc.get('branchset_digest')} 复算={expected}（主线台账被改/损坏）",
                             "从可信备份恢复；不要手改台账或摘要"))
    return issues


# --------------------------------------------------------------------------- paths / locks

def branches_root(root: Path) -> Path:
    return Path(root) / "order-branches"


def branch_path(root: Path, branch_id: str) -> Path:
    _check_branch_id(branch_id)
    return branches_root(root) / f"{branch_id}.json"


def sets_root(root: Path) -> Path:
    return branches_root(root) / "sets"


def set_path(root: Path, main_order_id: str) -> Path:
    _check_order_id(main_order_id)
    return sets_root(root) / f"{main_order_id}.json"


def _check_branch_id(branch_id: str) -> None:
    if not isinstance(branch_id, str) or not BRANCH_ID_RE.fullmatch(branch_id):
        raise AppError("NF-OBR-010", message=f"支线 id 不合法: {branch_id!r}（须匹配 ^obr_[a-z0-9][a-z0-9-]{{1,62}}$）",
                       fix="用 obr_... 形式，或省略 --id 自动生成", path="$.id")


def _check_order_id(order_id: str, *, what: str = "order_id") -> None:
    if not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id):
        raise AppError("NF-OBR-005" if what == "order_id" else "NF-OBR-010",
                       message=f"生产单 id 不合法: {order_id!r}", fix="给 po_...（^po_[a-z0-9][a-z0-9-]{1,62}$）",
                       path=f"$.{what}")


def _branch_files(root: Path) -> list[Path]:
    d = branches_root(root)
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_file() and BRANCH_FILE_RE.fullmatch(p.name))


def _set_files(root: Path) -> list[Path]:
    d = sets_root(root)
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_file() and p.suffix == ".json" and ORDER_ID_RE.fullmatch(p.stem))


@contextmanager
def _write_lock(lock: Path) -> Iterator[Path]:
    ensure_dir(lock.parent)
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise AppError("NF-OBR-007", message=f"写入锁被占用: {lock}",
                       fix="等另一个写入者完成；确认是残留锁后再删该 .lock", path=str(lock)) from exc
    except OSError as exc:
        raise AppError("NF-E-004", message=f"创建写锁失败: {lock}: {exc}", fix="检查数据根权限") from exc
    try:
        os.write(fd, ('{"pid": %d, "at": "%s"}' % (os.getpid(), now_iso())).encode("utf-8"))
    finally:
        os.close(fd)
    try:
        yield lock
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass


# --------------------------------------------------------------------------- read helpers

def _try_read_branch(path: Path) -> tuple[dict | None, AppError | None]:
    if not path.is_file():
        return None, AppError("NF-OBR-002", message=f"支线不存在: {path}", fix="用 nf order-branch list 查看已有支线 id", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        return None, AppError("NF-OBR-003", message=f"支线文件不是合法 JSON（可能被篡改）: {path.name}: {exc.message}",
                              fix="从可信备份恢复；坏的 .json 不要改名冒充好支线", path=str(path))
    if isinstance(doc, dict) and isinstance(doc.get("branch_digest"), str):
        try:
            recomputed = branch_digest(doc)
        except Exception:  # noqa: BLE001 - 不可 canonical 的坏记录按语义失败处理
            recomputed = None
        if recomputed is not None and doc.get("branch_digest") != recomputed:
            return None, AppError("NF-OBR-003", message=f"branch_digest 不符：声明={doc.get('branch_digest')} 复算={recomputed}（支线记录被改/损坏）",
                                  fix="从可信备份恢复；不要手改支线记录或摘要", path=str(path))
    issues = validate_branch(doc)
    if issues:
        return None, _branch_error(issues)
    assert isinstance(doc, dict)
    if path.stem != doc.get("id"):
        return None, AppError("NF-OBR-003", message=f"支线文件名与 id 不符: {path.name} vs {doc.get('id')!r}",
                              fix="支线文件名必须是 <id>.json；不要改名/伪造", path=str(path))
    return doc, None


def _branch_error(issues: list[dict]) -> AppError:
    first = issues[0]
    code = first.get("code") if first.get("code") in VALID_CODES else "NF-OBR-001"
    return AppError(code, message=f"{first.get('message', '生产单分支不合法')}（共 {len(issues)} 条）",
                    fix=first.get("fix") or "按 issues[].path/fix 修复", path=first.get("path"),
                    result={"issues": issues})


def _read_branch_file(path: Path) -> dict:
    doc, err = _try_read_branch(path)
    if err is not None:
        raise err
    assert doc is not None
    return doc


def _try_read_set(path: Path) -> tuple[dict | None, AppError | None]:
    if not path.is_file():
        return None, AppError("NF-OBR-002", message=f"主线台账不存在: {path}", fix="用 nf order-branch list 查看主线；或先 order-branch create 从主线派生", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        return None, AppError("NF-OBR-003", message=f"主线台账不是合法 JSON（可能被篡改）: {path.name}: {exc.message}",
                              fix="从可信备份恢复；坏的 .json 不要改名冒充好台账", path=str(path))
    if isinstance(doc, dict) and isinstance(doc.get("branchset_digest"), str):
        try:
            recomputed = branchset_digest(doc)
        except Exception:  # noqa: BLE001
            recomputed = None
        if recomputed is not None and doc.get("branchset_digest") != recomputed:
            return None, AppError("NF-OBR-003", message=f"branchset_digest 不符：声明={doc.get('branchset_digest')} 复算={recomputed}（主线台账被改/损坏）",
                                  fix="从可信备份恢复；不要手改台账或摘要", path=str(path))
    issues = validate_branchset(doc)
    if issues:
        return None, _branch_error(issues)
    assert isinstance(doc, dict)
    if path.stem != doc.get("main_order_id"):
        return None, AppError("NF-OBR-003", message=f"主线台账文件名与 main_order_id 不符: {path.name} vs {doc.get('main_order_id')!r}",
                              fix="台账文件名必须是 <main_order_id>.json；不要改名/伪造", path=str(path))
    return doc, None


def _read_set_file(path: Path) -> dict:
    doc, err = _try_read_set(path)
    if err is not None:
        raise err
    assert doc is not None
    return doc


def _all_sets_checked(root: Path) -> list[dict]:
    return [_read_set_file(p) for p in _set_files(root)]


def _all_branches_checked(root: Path) -> list[dict]:
    return [_read_branch_file(p) for p in _branch_files(root)]


def _load_order(root: Path, order_id: str, *, missing_code: str = "NF-OBR-005") -> tuple[dict, str, Path]:
    if not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id):
        raise AppError(missing_code, message=f"生产单 id 不合法或不存在: {order_id!r}", fix="用 nf order list 查看已有生产单 id", path="$.order_id")
    path = Path(root) / "orders" / f"{order_id}.json"
    if not path.is_file():
        raise AppError(missing_code, message=f"生产单不存在: {path}", fix="用 nf order list 查看已有生产单 id；或先 nf order new 建单", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError("NF-OBR-004", message=f"生产单不是合法 JSON: {path.name}: {exc.message}", fix="从备份恢复该生产单；坏文件不参与分支", path=str(path)) from exc
    if not isinstance(doc, dict):
        raise AppError("NF-OBR-004", message=f"生产单顶层不是对象: {path.name}", fix="检查生产单文件", path=str(path))
    try:
        chk = core.call_ok("order-check", {"order": doc})
    except AppError as exc:
        raise AppError("NF-OBR-004", message=f"生产单未通过 nf-production-order/1 校验: {exc.message}", fix="先按 nf order check 修好该单", path=exc.path) from exc
    if not chk.get("valid"):
        issue = (chk.get("issues") or [{}])[0]
        raise AppError("NF-OBR-004", message=f"生产单未通过 nf-production-order/1 校验: {issue.get('message', '未知 issue')}",
                       fix="先按 path 修复该生产单；分支不接受坏单", path=issue.get("path"), result={"issues": chk.get("issues")})
    return doc, digest(doc), path


def _order_status(root: Path, order_id: str) -> dict:
    path = Path(root) / "orders" / f"{order_id}.json"
    out: dict[str, Any] = {"order_id": order_id, "exists": path.is_file(), "path": str(path)}
    if not path.is_file():
        return out
    try:
        doc = read_json(path)
        chk = core.call_ok("order-check", {"order": doc}) if isinstance(doc, dict) else {"valid": False}
    except AppError as exc:
        out.update({"valid": False, "error": exc.message})
        return out
    out["valid"] = bool(chk.get("valid"))
    if isinstance(doc, dict):
        out["state"] = doc.get("state")
        out["revision"] = doc.get("revision")
        out["title"] = doc.get("title")
        try:
            out["current_digest"] = digest(doc)
        except Exception:  # noqa: BLE001 - 坏单摘要不可算
            out["current_digest"] = None
    return out


# --------------------------------------------------------------------------- cross-record consistency

def _cross_check(set_doc: dict, branches: list[dict]) -> list[dict]:
    """台账 adoptions[] 与支线记录（state/adoption_* 字段）交叉校验。返回 issues（空=一致）。"""
    issues: list[dict] = []
    main = set_doc["main_order_id"]
    mine = sorted([b for b in branches if b["main_order_id"] == main], key=lambda b: b["branch_index"])
    idxs = [b["branch_index"] for b in mine]
    if idxs != list(range(1, len(mine) + 1)):
        issues.append(_issue("NF-OBR-011", "$.branches", f"支线编号必须连续 1..N：实际 {idxs}（支线文件缺失/重复/被改）"))
    listed = list(set_doc.get("branch_ids") or [])
    actual_ids = [b["id"] for b in mine]
    if listed != actual_ids:
        issues.append(_issue("NF-OBR-011", "$.branch_ids", f"台账 branch_ids 与磁盘支线不一致（append-only 成员表）：台账 {listed} vs 实际 {actual_ids}"))
    by_id = {b["id"]: b for b in branches}
    ads = set_doc.get("adoptions") or []
    adopted_ids: set[str] = set()
    cur = set_doc.get("current_main_branch_id")
    last_index_by_bid: dict[str, int] = {}
    for i, a in enumerate(ads):
        last_index_by_bid[a.get("branch_id")] = i
    for i, a in enumerate(ads):
        bid = a.get("branch_id")
        b = by_id.get(bid)
        if b is None:
            issues.append(_issue("NF-OBR-011", f"$.adoptions[{i}].branch_id", f"采纳记录引用的支线不存在: {bid!r}"))
            continue
        adopted_ids.add(bid)
        if b["main_order_id"] != main:
            issues.append(_issue("NF-OBR-011", f"$.adoptions[{i}].branch_id", f"采纳记录引用的支线 {bid} 属于其它主线 {b['main_order_id']}"))
        # 同一支线可被再次采纳（superseded → adopted）：旧采纳条目是历史事件，只校验存在/归属；
        # adoption_* 字段与 state 以该支线最后一次采纳条目为准。
        if last_index_by_bid.get(bid) != i:
            continue
        pairs = [("adoption_seq", a.get("seq")), ("adopted_at", a.get("adopted_at")), ("adopted_by", a.get("adopted_by")),
                 ("adopt_reason", a.get("reason")), ("adoption_digest", a.get("adoption_digest")), ("branch_order_id", a.get("to_main_order_id"))]
        for key, want in pairs:
            if b.get(key) != want:
                issues.append(_issue("NF-OBR-011", f"$.adoptions[{i}].{key}",
                                     f"采纳记录与支线 {bid} 的 {key} 不一致：台账 {want!r} vs 支线 {b.get(key)!r}"))
        want_state = "adopted" if i == len(ads) - 1 else "superseded"
        if b.get("state") != want_state:
            issues.append(_issue("NF-OBR-011", f"$.adoptions[{i}].branch_id",
                                 f"支线 {bid} 在采纳序号 {a.get('seq')} 后应为 state={want_state}，实际 {b.get('state')!r}"))
    for b in mine:
        if b["state"] in ("adopted", "superseded"):
            if b["id"] not in adopted_ids:
                issues.append(_issue("NF-OBR-011", f"$.branches.{b['id']}", f"支线 {b['id']} 标 {b['state']} 但台账 adoptions[] 无对应采纳记录"))
            if (b["state"] == "adopted") != (b["id"] == cur):
                issues.append(_issue("NF-OBR-011", f"$.current_main_branch_id",
                                     f"state=adopted 的支线必须是 current_main_branch_id（当前 {cur!r}，支线 {b['id']} state={b['state']}）"))
    if cur is not None:
        cb = by_id.get(cur)
        if cb is None or cb["main_order_id"] != main or cb["state"] != "adopted" or cb["branch_order_id"] != set_doc["current_main_order_id"]:
            issues.append(_issue("NF-OBR-011", "$.current_main_branch_id", f"current_main_branch_id={cur!r} 不指向 state=adopted 且 branch_order_id==current_main_order_id 的支线"))
    return issues


def _load_branch_context(root: Path, branch_id: str) -> tuple[dict, dict, list[dict]]:
    """读支线 + 所属台账 + 该主线全部支线，并做交叉校验。任何坏/被改 fail-closed。"""
    branch = _read_branch_file(branch_path(root, branch_id))
    sp = set_path(root, branch["main_order_id"])
    if not sp.is_file():
        raise AppError("NF-OBR-011", message=f"支线 {branch_id} 引用的主线台账不存在: {sp.name}（血缘断裂/被删）",
                       fix="从可信备份恢复该主线台账；分支记录不能脱离台账", path=str(sp))
    set_doc = _read_set_file(sp)
    branches = _all_branches_checked(root)
    issues = _cross_check(set_doc, branches)
    if issues:
        _raise_issues(issues)
    return branch, set_doc, [b for b in branches if b["main_order_id"] == set_doc["main_order_id"]]


def _main_view(set_doc: dict) -> dict:
    return {"main_order_id": set_doc["main_order_id"], "initial_main_order_id": set_doc["initial_main_order_id"],
            "current_main_order_id": set_doc["current_main_order_id"],
            "current_main_branch_id": set_doc["current_main_branch_id"],
            "adoptions_count": len(set_doc.get("adoptions") or []),
            "branchset_digest": set_doc["branchset_digest"]}


def _mainline_view(set_doc: dict) -> list[dict]:
    out = [{"order_id": set_doc["initial_main_order_id"], "role": "initial_main", "branch_id": None,
            "adoption_seq": None, "at": set_doc["created_at"], "by": None, "reason": None, "adoption_digest": None}]
    for a in set_doc.get("adoptions") or []:
        out.append({"order_id": a["to_main_order_id"], "role": "adopted_main", "branch_id": a["branch_id"],
                    "adoption_seq": a["seq"], "at": a["adopted_at"], "by": a["adopted_by"], "reason": a["reason"],
                    "adoption_digest": a["adoption_digest"]})
    return out


def _lineage_events(set_doc: dict, branches: list[dict]) -> list[dict]:
    events: list[dict] = []
    for b in sorted(branches, key=lambda x: x["branch_index"]):
        events.append({"type": "branch_created", "at": b["created_at"], "by": b["created_by"], "branch_id": b["id"],
                       "branch_index": b["branch_index"], "parent_order_id": b["parent_order_id"],
                       "branch_order_id": b["branch_order_id"], "base_digest": b["base_digest"],
                       "branch_order_digest": b["branch_order_digest"], "branch_digest": b["branch_digest"],
                       "override_fields": list(b["delta"]["override_fields"])})
    for a in set_doc.get("adoptions") or []:
        events.append({"type": "branch_adopted", "at": a["adopted_at"], "by": a["adopted_by"], "reason": a["reason"],
                       "branch_id": a["branch_id"], "seq": a["seq"], "from_main_order_id": a["from_main_order_id"],
                       "to_main_order_id": a["to_main_order_id"], "adoption_digest": a["adoption_digest"]})
    for b in branches:
        if b["state"] == "superseded":
            events.append({"type": "branch_superseded", "at": b["superseded_at"], "by": b["superseded_by"],
                           "reason": b["superseded_reason"], "branch_id": b["id"], "branch_index": b["branch_index"]})
        if b["state"] == "discarded":
            events.append({"type": "branch_discarded", "at": b["discarded_at"], "by": b["discarded_by"],
                           "reason": b["discard_reason"], "branch_id": b["id"], "branch_index": b["branch_index"]})
    rank = {"branch_created": 0, "branch_adopted": 1, "branch_superseded": 2, "branch_discarded": 2}
    events.sort(key=lambda e: (e.get("at") or "", rank.get(e["type"], 9), e.get("seq") or e.get("branch_index") or 0))
    return events


# --------------------------------------------------------------------------- override / child building / JSON diff

def _normalize_overrides(overrides: Any) -> tuple[dict, list[str]]:
    if overrides is None:
        overrides = {}
    if not isinstance(overrides, dict):
        raise AppError("NF-OBR-008", message="--overrides 顶层必须是 JSON object（字段名 -> 整字段新值）",
                       fix='传 {"parameters": {"tone": "formal"}} 或省略；键只允许 ' + "/".join(OVERRIDE_KEYS), path="$.overrides")
    norm: dict[str, Any] = {}
    used: dict[str, str] = {}
    issues: list[dict] = []
    for k, v in overrides.items():
        if not isinstance(k, str) or k not in OVERRIDE_ALIASES:
            issues.append({"code": "NF-OBR-008", "path": f"$.overrides.{k}", "message": f"未知 override 键: {k!r}",
                           "fix": "只允许 " + "/".join(OVERRIDE_KEYS) + "；未知键零写拒绝"})
            continue
        f = OVERRIDE_ALIASES[k]
        if f in norm:
            issues.append({"code": "NF-OBR-008", "path": f"$.overrides.{k}",
                           "message": f"override 键冲突/重复: {k!r} 与 {used[f]!r} 都指向字段 {f!r}",
                           "fix": f"同一字段只给一个键（用 {f!r} 或只给一个别名）"})
            continue
        norm[f] = copy.deepcopy(v)
        used[f] = k
    if issues:
        first = issues[0]
        raise AppError("NF-OBR-008", message=first["message"] + f"（共 {len(issues)} 条 override 问题，未写入任何文件）",
                       fix=first["fix"], path=first["path"], result={"issues": issues, "order_written": False})
    return norm, [f for f in REUSABLE_FIELDS if f in norm]


def _build_child_order(parent_doc: dict, parent_digest: str, *, oid: str, bid: str, main_id: str,
                       ts: str, actor: str, norm: dict, override_fields: list[str]) -> dict:
    base: dict[str, Any] = {}
    for f in REUSABLE_FIELDS:
        if f in parent_doc:
            base[f] = copy.deepcopy(parent_doc[f])
    for f, v in norm.items():
        base[f] = copy.deepcopy(v)
    order: dict[str, Any] = {
        "schema": "nf-production-order/1", "id": oid, "revision": 1, "state": "draft",
        "runs": [], "release_digest": None, "created_at": ts, "updated_at": ts,
    }
    for f in REUSABLE_FIELDS:
        if f in base:
            order[f] = base[f]
    if "title" not in order or "inputs" not in order or "recipe" not in order or "targets" not in order:
        order.setdefault("title", "")
        order.setdefault("inputs", [])
        order.setdefault("recipe", None)
        order.setdefault("targets", [])
    order["history"] = [{
        "at": ts, "actor": actor, "action": "created", "revision": 1,
        "detail": (f"from order-branch {bid} main_order_id={main_id} parent_order_id={parent_doc['id']} "
                   f"base_digest={parent_digest} parent_revision={parent_doc.get('revision')} "
                   f"overrides={','.join(override_fields) if override_fields else 'none'}"),
    }]
    return order


def _validate_child_order(order: dict) -> None:
    try:
        canonical_bytes(order)
    except CanonicalError as exc:
        raise AppError("NF-OBR-008", message=f"--overrides 生成的生产单不可 canonical（禁浮点/非字符串键）: {exc}",
                       fix="overrides 只使用整数/字符串/布尔/null/对象/数组；删掉浮点数后重试（零写）", path="$.overrides") from exc
    try:
        chk = core.call_ok("order-check", {"order": order})
    except AppError as exc:
        raise AppError("NF-OBR-008", message=f"--overrides 生成的生产单未通过原有 nf-production-order/1 校验: {exc.message}",
                       fix="按 path 修正 --overrides；未写入任何文件", path=exc.path, result={"order_written": False}) from exc
    if not chk.get("valid"):
        raw = chk.get("issues") or [{}]
        issues = [{"code": "NF-OBR-008", "path": i.get("path"), "message": i.get("message"),
                   "fix": "按 path 修正 --overrides；失败零写"} for i in raw]
        first = issues[0]
        raise AppError("NF-OBR-008", message=f"override 不合法: {first['message']}（共 {len(issues)} 条；未写入任何文件）",
                       fix=first["fix"], path=first.get("path"), result={"issues": issues, "order_written": False})


def _new_order_id(root: Path) -> str:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    for _ in range(8):
        cand = f"po_{stamp}-{secrets.token_hex(3)}"
        if not (Path(root) / "orders" / f"{cand}.json").exists():
            return cand
    raise AppError("NF-OBR-007", message="生成唯一生产单 id 失败（重试 8 次）", fix="手工传 --order-id po_...；未写入任何文件")


_MISSING = object()


def _json_equal(a: Any, b: Any) -> bool:
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_json_equal(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_json_equal(x, y) for x, y in zip(a, b))
    return a == b


def _path_key(base: str, key: str) -> str:
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
        return f"{base}.{key}"
    return f"{base}[{_json.dumps(key, ensure_ascii=False)}]"


def _diff_values(old: Any, new: Any, path: str, out: list[dict]) -> None:
    if _json_equal(old, new):
        return
    if isinstance(old, dict) and isinstance(new, dict):
        for k in sorted(set(old.keys()) | set(new.keys())):
            p = _path_key(path, k)
            if k not in old:
                out.append({"path": p, "kind": "added", "old": None, "new": copy.deepcopy(new[k])})
            elif k not in new:
                out.append({"path": p, "kind": "removed", "old": copy.deepcopy(old[k]), "new": None})
            else:
                _diff_values(old[k], new[k], p, out)
    elif isinstance(old, list) and isinstance(new, list):
        for i in range(max(len(old), len(new))):
            p = f"{path}[{i}]"
            if i >= len(old):
                out.append({"path": p, "kind": "added", "old": None, "new": copy.deepcopy(new[i])})
            elif i >= len(new):
                out.append({"path": p, "kind": "removed", "old": copy.deepcopy(old[i]), "new": None})
            else:
                _diff_values(old[i], new[i], p, out)
    else:
        out.append({"path": path, "kind": "changed", "old": copy.deepcopy(old), "new": copy.deepcopy(new)})


def _field_changes(old_order: dict, new_order: dict) -> list[dict]:
    out: list[dict] = []
    for f in REUSABLE_FIELDS:
        in_old, in_new = f in old_order, f in new_order
        path = f"$.{f}"
        if in_old and in_new:
            before = len(out)
            _diff_values(old_order[f], new_order[f], path, out)
            for d in out[before:]:
                d["field"] = f
        elif in_old and not in_new:
            out.append({"path": path, "field": f, "kind": "removed", "old": copy.deepcopy(old_order[f]), "new": None})
        elif in_new and not in_old:
            out.append({"path": path, "field": f, "kind": "added", "old": None, "new": copy.deepcopy(new_order[f])})
    return out


# --------------------------------------------------------------------------- S2: create branch

def create_branch(root: Path, from_order: str, overrides: Any = None, *, order_id: str | None = None,
                  branch_id: str | None = None, by: str = "user", at: str | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise AppError("NF-OBR-006", message="order-branch create 会新建支线生产单与台账，必须显式 --confirm",
                       fix="加 --confirm；失败不产生任何 order/支线/台账写入", path="$.confirm")
    root = Path(root)
    norm, override_fields = _normalize_overrides(overrides)
    if not isinstance(from_order, str) or not ORDER_ID_RE.fullmatch(from_order):
        raise AppError("NF-OBR-005", message=f"--from 生产单 id 不合法: {from_order!r}", fix="给现有主线订单 po_...", path="$.from")
    if branch_id is not None:
        _check_branch_id(branch_id)
    if order_id is not None and (not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id)):
        raise AppError("NF-OBR-010", message=f"新 --order-id 不合法: {order_id!r}", fix="给 po_... 或省略自动生成", path="$.order_id")
    if at is not None and (not isinstance(at, str) or not at.strip()):
        raise AppError("NF-OBR-010", message="--at 必须是非空 ISO8601 字符串", fix="省略 --at 或用 ISO8601 时间", path="$.at")
    parent_doc, pdigest, _ = _load_order(root, from_order, missing_code="NF-OBR-005")
    ts = at or now_iso()
    actor = (by or "").strip() or "user"

    def _resolve(from_id: str, sets: list[dict], branches: list[dict]) -> tuple[dict | None, str]:
        """返回 (existing_set|None, main_order_id)。--from 必须是主线单（初始主线 / 当前主线 / 历史主线订单）。"""
        hit = next((b for b in branches if b["branch_order_id"] == from_id), None)
        if hit is not None:
            if hit["state"] in ("active", "discarded"):
                raise AppError("NF-OBR-013", message=f"--from {from_id} 是支线 {hit['id']} 的独立分支订单（state={hit['state']}），不是主线",
                               fix="从当前主线（order-branch list 的 main_pointers.current_main_order_id）或该支线来源的初始主线派生新支线；不要从支线候选继续拉支线",
                               path="$.from")
            s = next((x for x in sets if x["main_order_id"] == hit["main_order_id"]), None)
            if s is None:
                raise AppError("NF-OBR-011", message=f"--from {from_id} 的支线 {hit['id']} 缺少主线台账", fix="从可信备份恢复台账", path="$.from")
            return s, s["main_order_id"]
        s = next((x for x in sets if x["initial_main_order_id"] == from_id), None)
        return s, (s["main_order_id"] if s is not None else from_id)

    sets0 = _all_sets_checked(root)
    branches0 = _all_branches_checked(root)
    for s in sets0:
        issues = _cross_check(s, branches0)
        if issues:
            _raise_issues(issues)
    set0, main_id = _resolve(from_order, sets0, branches0)

    bid = branch_id or ("obr_" + secrets.token_hex(8))
    if branch_path(root, bid).exists():
        raise AppError("NF-OBR-007", message=f"支线 id 已存在: {bid}", fix="换 --id；已有支线用 show/lineage 查看", path="$.id")
    oid_preview = order_id or "po_prevalidate"
    child_preview = _build_child_order(parent_doc, pdigest, oid=oid_preview, bid=bid, main_id=main_id,
                                       ts=ts, actor=actor, norm=norm, override_fields=override_fields)
    _validate_child_order(child_preview)

    order_created = branch_created = set_created = False
    op = root / "orders" / f"{oid_preview}.json"
    with _write_lock(branches_root(root) / ".write.lock"):
        # under lock: re-read everything and re-resolve (avoid concurrent races)
        sets = _all_sets_checked(root)
        branches = _all_branches_checked(root)
        for s in sets:
            issues = _cross_check(s, branches)
            if issues:
                _raise_issues(issues)
        set_doc, main_id = _resolve(from_order, sets, branches)
        parent_doc, pdigest, _ = _load_order(root, from_order, missing_code="NF-OBR-005")
        if branch_path(root, bid).exists():
            raise AppError("NF-OBR-007", message=f"支线 id 已存在: {bid}", fix="换 --id；已有支线用 show/lineage 查看", path="$.id")
        oid = order_id or _new_order_id(root)
        op = root / "orders" / f"{oid}.json"
        if op.exists():
            raise AppError("NF-OBR-007", message=f"生产单已存在: {oid}", fix="换 --order-id；已有单请 order show/edit", path="$.order_id")
        mine = [b for b in branches if b["main_order_id"] == main_id]
        b_index = len(mine) + 1
        child = _build_child_order(parent_doc, pdigest, oid=oid, bid=bid, main_id=main_id,
                                   ts=ts, actor=actor, norm=norm, override_fields=override_fields)
        _validate_child_order(child)
        raw_changes = _field_changes(parent_doc, child)
        changed_paths = [d["path"] for d in raw_changes]
        child_digest = digest(child)
        branch: dict[str, Any] = {
            "schema": SCHEMA, "id": bid, "main_order_id": main_id, "parent_order_id": from_order,
            "branch_order_id": oid, "branch_index": b_index, "state": "active",
            "overrides": norm, "base_digest": pdigest, "base_revision": parent_doc.get("revision"),
            "branch_order_digest": child_digest,
            "delta": {"override_fields": override_fields, "changed_paths": changed_paths, "change_count": len(changed_paths)},
            "created_at": ts, "created_by": actor,
            "adopted_at": None, "adopted_by": None, "adopt_reason": None, "adoption_seq": None, "adoption_digest": None,
            "superseded_at": None, "superseded_by": None, "superseded_reason": None,
            "discarded_at": None, "discarded_by": None, "discard_reason": None,
        }
        branch["branch_digest"] = branch_digest(branch)
        b_issues = validate_branch(branch)
        if b_issues:
            _branch_error(b_issues)
        new_set: dict
        old_set_bytes: bytes | None = None
        if set_doc is None:
            new_set = {"schema": BRANCHSET_SCHEMA, "main_order_id": main_id, "initial_main_order_id": main_id,
                       "current_main_order_id": main_id, "current_main_branch_id": None, "adoptions": [],
                       "branch_ids": [bid], "created_at": ts, "updated_at": ts}
        else:
            old_set_bytes = set_path(root, main_id).read_bytes()
            new_set = copy.deepcopy(set_doc)
            new_set["branch_ids"] = list(set_doc.get("branch_ids") or []) + [bid]
            new_set["updated_at"] = ts
        new_set["branchset_digest"] = branchset_digest(new_set)
        s_issues = validate_branchset(new_set)
        if s_issues:
            _branch_error(s_issues)
        x_issues = _cross_check(new_set, branches + [branch])
        if x_issues:
            _raise_issues(x_issues)
        ensure_dir(root / "orders")
        ensure_dir(branches_root(root))
        ensure_dir(sets_root(root))
        bp = branch_path(root, bid)
        sp = set_path(root, main_id)
        from .commands import order_cmd as _order_cmd
        # 新建订单也走统一 order_cmd._locked（orders/<id>.lock nf-file-lock/1）并在锁内复核不存在。
        with _order_cmd._locked(root / "orders", oid):
            if op.exists():
                raise AppError("NF-OBR-007", message=f"生产单已存在: {oid}", fix="换 --order-id；已有单请 order show/edit", path="$.order_id")
            try:
                # 新 order 先写；随后支线记录；台账（追加 branch_ids）最后。任何失败撤回本次写入（父单从未被触碰）。
                write_json_atomic(op, child, canonical=True)
                order_created = True
                write_json_atomic(bp, branch, canonical=True)
                branch_created = True
                write_json_atomic(sp, new_set, canonical=True)
                set_created = True
            except Exception:
                if set_created:
                    try:
                        if old_set_bytes is not None:
                            write_bytes_atomic(sp, old_set_bytes)
                        else:
                            sp.unlink()
                    except OSError:
                        pass
                if branch_created:
                    try:
                        bp.unlink()
                    except OSError:
                        pass
                if order_created:
                    try:
                        op.unlink()
                    except OSError:
                        pass
                raise
        effective_set = new_set
        inherited_fields = [f for f in REUSABLE_FIELDS if f in parent_doc and f not in override_fields]
        return {
            "schema": CREATE_SCHEMA, "action": "created", "branch": branch, "branch_id": bid,
            "branch_path": str(bp), "state": "active",
            "branch_order": child, "order": child, "order_id": oid, "order_path": str(op),
            "canonical_digest": child_digest, "branch_order_digest": child_digest,
            "parent": {"order_id": from_order, "canonical_digest": pdigest, "revision": parent_doc.get("revision"),
                       "state": parent_doc.get("state")},
            "base_digest": pdigest, "overrides": norm, "override_fields": override_fields,
            "changed_paths": changed_paths, "changed": raw_changes, "delta": branch["delta"],
            "inherited_fields": inherited_fields, "branch_digest": branch["branch_digest"],
            "recomputed_digest": branch_digest(branch), "branchset": effective_set, "set": effective_set,
            "main": _main_view(effective_set), "order_written": True,
        }


# --------------------------------------------------------------------------- S4: adopt / discard

def _require_gate(confirm: bool, reason: Any, by: Any, what: str) -> tuple[str, str]:
    if not confirm:
        raise AppError("NF-OBR-006", message=f"order-branch {what} 必须显式 --confirm", fix=f"加 --confirm --reason <原因> --by <具名操作人>；失败零写", path="$.confirm")
    reason_clean = reason.strip() if isinstance(reason, str) else ""
    if not reason_clean:
        raise AppError("NF-OBR-006", message=f"order-branch {what} 必须有非空 --reason", fix="给 --reason 说明为什么采纳/丢弃；失败零写", path="$.reason")
    actor = by.strip() if isinstance(by, str) else ""
    if not actor:
        raise AppError("NF-OBR-006", message=f"order-branch {what} 必须有具名 --by", fix="给 --by human:<name> 或责任主体（不能省略/空白）；失败零写", path="$.by")
    if len(reason_clean) > 2000:
        raise AppError("NF-OBR-010", message="--reason 过长（>2000 字符）", fix="缩短 --reason", path="$.reason")
    return reason_clean, actor


def adopt_branch(root: Path, branch_id: str, *, confirm: bool = False, reason: Any = "", by: Any = "",
                 at: str | None = None) -> dict:
    reason_clean, actor = _require_gate(confirm, reason, by, "adopt")
    root = Path(root)
    _check_branch_id(branch_id)
    branch0, set0, _ = _load_branch_context(root, branch_id)
    if branch0["state"] == "discarded":
        raise AppError("NF-OBR-009", message=f"支线 {branch_id} 已 discarded，不能采纳", fix="从当前主线另建一条支线；已丢弃支线状态不可逆", path="$.branch_id")
    if branch0["state"] == "adopted" and set0["current_main_branch_id"] == branch_id:
        return _adopt_result(root, "already", True, branch0, set0, None, None, None)
    # 采纳前确认目标支线订单真实存在且仍过 order-check（读操作，不改）
    _load_order(root, branch0["branch_order_id"], missing_code="NF-OBR-005")
    ts = at or now_iso()
    if at is not None and (not isinstance(at, str) or not at.strip()):
        raise AppError("NF-OBR-010", message="--at 必须是非空 ISO8601 字符串", fix="省略 --at 或用 ISO8601 时间", path="$.at")
    lock = branches_root(root) / ".write.lock"
    with _write_lock(lock):
        branch, set_doc, mine = _load_branch_context(root, branch_id)
        if branch["state"] == "discarded":
            raise AppError("NF-OBR-009", message=f"支线 {branch_id} 已 discarded，不能采纳", fix="从当前主线另建一条支线", path="$.branch_id")
        if branch["state"] == "adopted" and set_doc["current_main_branch_id"] == branch_id:
            return _adopt_result(root, "already", True, branch, set_doc, None, None, None)
        _load_order(root, branch["branch_order_id"], missing_code="NF-OBR-005")
        seq = len(set_doc.get("adoptions") or []) + 1
        from_main = set_doc["current_main_order_id"]
        to_main = branch["branch_order_id"]
        payload = adoption_payload(branch_id, seq, from_main, to_main, ts, actor, reason_clean)
        adig = adoption_digest(payload)
        adoption = dict(payload)
        adoption["adoption_digest"] = adig
        prev_bid = set_doc.get("current_main_branch_id")
        original: dict[Path, bytes] = {}
        set_original = set_path(root, set_doc["main_order_id"])
        original[set_original] = set_original.read_bytes()
        prev_doc: dict | None = None
        by_id = {b["id"]: b for b in mine}
        if prev_bid is not None:
            prev_doc = copy.deepcopy(by_id[prev_bid])
            prev_doc.update({"state": "superseded", "superseded_at": ts, "superseded_by": actor,
                             "superseded_reason": f"superseded by {branch_id} adoption seq {seq}"})
            prev_doc["branch_digest"] = branch_digest(prev_doc)
            pv = validate_branch(prev_doc)
            if pv:
                _branch_error(pv)
            original[branch_path(root, prev_bid)] = branch_path(root, prev_bid).read_bytes()
        target = copy.deepcopy(branch)
        target.update({"state": "adopted", "adopted_at": ts, "adopted_by": actor, "adopt_reason": reason_clean,
                       "adoption_seq": seq, "adoption_digest": adig,
                       "superseded_at": None, "superseded_by": None, "superseded_reason": None})
        target["branch_digest"] = branch_digest(target)
        tv = validate_branch(target)
        if tv:
            _branch_error(tv)
        new_set = copy.deepcopy(set_doc)
        new_set["adoptions"].append(adoption)
        new_set["current_main_order_id"] = to_main
        new_set["current_main_branch_id"] = branch_id
        new_set["updated_at"] = ts
        new_set["branchset_digest"] = branchset_digest(new_set)
        sv = validate_branchset(new_set)
        if sv:
            _branch_error(sv)
        updated_mine = [prev_doc if (prev_doc is not None and b["id"] == prev_bid) else (target if b["id"] == branch_id else b) for b in mine]
        xv = _cross_check(new_set, updated_mine)
        if xv:
            _raise_issues(xv)
        tp = branch_path(root, branch_id)
        original[tp] = tp.read_bytes()
        try:
            if prev_doc is not None and prev_bid is not None:
                write_json_atomic(branch_path(root, prev_bid), prev_doc, canonical=True)
            write_json_atomic(tp, target, canonical=True)
            write_json_atomic(set_original, new_set, canonical=True)
        except Exception:
            for p, raw in original.items():
                try:
                    write_bytes_atomic(p, raw)
                except OSError:
                    pass
            raise
    return _adopt_result(root, "adopted", False, target, new_set, adoption, prev_doc, set_doc)


def _adopt_result(root: Path, action: str, idempotent: bool, branch: dict, set_doc: dict, adoption: dict | None,
                  previous_branch: dict | None, previous_set: dict | None) -> dict:
    last_adoption = None
    for a in reversed(set_doc.get("adoptions") or []):
        if a["branch_id"] == branch["id"]:
            last_adoption = a
            break
    return {
        "schema": ADOPT_SCHEMA, "action": action, "idempotent": idempotent,
        "branch": branch, "branch_id": branch["id"], "state": branch["state"],
        "branch_order_id": branch["branch_order_id"], "parent_order_id": branch["parent_order_id"],
        "main_order_id": set_doc["main_order_id"],
        "previous_main": ({"order_id": previous_set["current_main_order_id"], "branch_id": previous_set["current_main_branch_id"]}
                          if previous_set is not None else None),
        "previous_branch": previous_branch,
        "adoption": adoption, "last_adoption": last_adoption,
        "adoption_digest": (adoption or last_adoption or {}).get("adoption_digest"),
        "main": _main_view(set_doc), "branchset": set_doc,
        "branchset_digest": set_doc["branchset_digest"],
        "recomputed_branchset_digest": branchset_digest(set_doc),
        "branch_digest": branch["branch_digest"], "recomputed_branch_digest": branch_digest(branch),
        "path": str(branch_path(root, branch["id"])),
    }


def discard_branch(root: Path, branch_id: str, *, confirm: bool = False, reason: Any = "", by: Any = "",
                   at: str | None = None) -> dict:
    reason_clean, actor = _require_gate(confirm, reason, by, "discard")
    root = Path(root)
    _check_branch_id(branch_id)
    branch0, set0, _ = _load_branch_context(root, branch_id)
    if branch0["state"] == "discarded":
        return _discard_result("already", True, branch0, set0)
    if branch0["state"] in ("adopted", "superseded"):
        raise AppError("NF-OBR-009", message=f"支线 {branch_id} 当前 state={branch0['state']}（采纳过的主线），不能 discard",
                       fix="只能丢弃尚未采纳的 active 支线；主线不可被丢弃/删除", path="$.branch_id")
    if at is not None and (not isinstance(at, str) or not at.strip()):
        raise AppError("NF-OBR-010", message="--at 必须是非空 ISO8601 字符串", fix="省略 --at 或用 ISO8601 时间", path="$.at")
    ts = at or now_iso()
    with _write_lock(branches_root(root) / ".write.lock"):
        branch, set_doc, _mine = _load_branch_context(root, branch_id)
        if branch["state"] == "discarded":
            return _discard_result("already", True, branch, set_doc)
        if branch["state"] != "active":
            raise AppError("NF-OBR-009", message=f"支线 {branch_id} 当前 state={branch['state']}，不能 discard",
                           fix="只能丢弃尚未采纳的 active 支线；主线不可被丢弃/删除", path="$.branch_id")
        target = copy.deepcopy(branch)
        target.update({"state": "discarded", "discarded_at": ts, "discarded_by": actor, "discard_reason": reason_clean})
        target["branch_digest"] = branch_digest(target)
        tv = validate_branch(target)
        if tv:
            _branch_error(tv)
        write_json_atomic(branch_path(root, branch_id), target, canonical=True)
    return _discard_result("discarded", False, target, set_doc, branch)


def _discard_result(action: str, idempotent: bool, branch: dict, set_doc: dict, previous_branch: dict | None = None) -> dict:
    return {
        "schema": DISCARD_SCHEMA, "action": action, "idempotent": idempotent,
        "branch": branch, "branch_id": branch["id"], "state": branch["state"],
        "branch_order_id": branch["branch_order_id"], "main_order_id": set_doc["main_order_id"],
        "previous_state": previous_branch["state"] if previous_branch is not None else branch["state"],
        "main": _main_view(set_doc), "branchset": set_doc, "branchset_digest": set_doc["branchset_digest"],
        "recomputed_branchset_digest": branchset_digest(set_doc),
        "branch_digest": branch["branch_digest"], "recomputed_branch_digest": branch_digest(branch),
        "main_unchanged": True, "branch_order_unchanged": True,
    }


# --------------------------------------------------------------------------- S3/S5: show / list / diff / tree / lineage

def show_branch(root: Path, branch_id: str) -> dict:
    root = Path(root)
    _check_branch_id(branch_id)
    branch, set_doc, mine = _load_branch_context(root, branch_id)
    bo = _order_status(root, branch["branch_order_id"])
    bo["digest_matches_created"] = bo.get("current_digest") == branch["branch_order_digest"]
    ba = _order_status(root, branch["parent_order_id"])
    ba["digest_matches_base"] = ba.get("current_digest") == branch["base_digest"]
    return {
        "schema": SHOW_SCHEMA, "branch": branch, "branch_id": branch["id"], "state": branch["state"],
        "branch_digest": branch["branch_digest"], "recomputed_digest": branch_digest(branch),
        "branch_order": bo, "base": ba,
        "lineage": {"main_order_id": branch["main_order_id"], "initial_main_order_id": set_doc["initial_main_order_id"],
                    "parent_order_id": branch["parent_order_id"], "branch_order_id": branch["branch_order_id"],
                    "base_digest": branch["base_digest"], "base_revision": branch["base_revision"],
                    "branch_order_digest": branch["branch_order_digest"], "branch_index": branch["branch_index"],
                    "is_current_main": set_doc["current_main_branch_id"] == branch["id"],
                    "is_mainline": branch["state"] in ("adopted", "superseded")},
        "main": _main_view(set_doc), "branchset": set_doc,
        "events": _lineage_events(set_doc, mine),
        "path": str(branch_path(root, branch_id)),
    }


def list_branches(root: Path, *, main: str | None = None, state: str | None = None) -> dict:
    root = Path(root)
    if state is not None and state not in STATES:
        raise AppError("NF-OBR-010", message=f"--state 非法: {state!r}", fix="只允许 " + "|".join(STATES), path="$.state")
    if main is not None and (not isinstance(main, str) or not ORDER_ID_RE.fullmatch(main)):
        raise AppError("NF-OBR-010", message=f"--main 必须是主线订单 id（po_...）: {main!r}", fix="给 po_... 形式", path="$.main")
    valid: list[dict] = []
    invalid: list[dict] = []
    for p in _branch_files(root):
        doc, err = _try_read_branch(p)
        if err is not None:
            invalid.append({"kind": "branch", "file": p.name, "error": {"code": err.code, "message": err.message, "fix": err.fix, "path": err.path}})
            continue
        assert doc is not None
        valid.append(doc)
    sets: list[dict] = []
    invalid_set_ids: set[str] = set()
    for p in _set_files(root):
        doc, err = _try_read_set(p)
        if err is not None:
            invalid.append({"kind": "branchset", "file": p.name, "error": {"code": err.code, "message": err.message, "fix": err.fix, "path": err.path}})
            invalid_set_ids.add(p.stem)
            continue
        assert doc is not None
        sets.append(doc)
    set_ids = {s["main_order_id"] for s in sets}
    good_branches: list[dict] = []
    for b in valid:
        if b["main_order_id"] not in set_ids:
            if b["main_order_id"] not in invalid_set_ids:
                err = AppError("NF-OBR-011", message=f"支线 {b['id']} 的主线台账缺失: {b['main_order_id']}", fix="从可信备份恢复台账", path="$")
                invalid.append({"kind": "branch", "file": Path(branch_path(root, b["id"])).name,
                                "error": {"code": err.code, "message": err.message, "fix": err.fix, "path": err.path}})
            continue
        good_branches.append(b)
    pointers: list[dict] = []
    for s in sets:
        mine_all = [b for b in valid if b["main_order_id"] == s["main_order_id"]]
        issues = _cross_check(s, mine_all)
        if issues:
            first = issues[0]
            code = first.get("code") if first.get("code") in VALID_CODES else "NF-OBR-011"
            invalid.append({"kind": "branchset", "file": Path(set_path(root, s["main_order_id"])).name,
                            "error": {"code": code, "message": first.get("message"), "fix": first.get("fix"), "path": first.get("path")}})
        pointers.append({"main_order_id": s["main_order_id"], "initial_main_order_id": s["initial_main_order_id"],
                         "current_main_order_id": s["current_main_order_id"],
                         "current_main_branch_id": s["current_main_branch_id"],
                         "adoptions_count": len(s.get("adoptions") or []), "updated_at": s["updated_at"],
                         "branchset_digest": s["branchset_digest"], "consistent": not issues,
                         "branch_count": len(mine_all), "path": str(set_path(root, s["main_order_id"]))})
    summaries = []
    for b in sorted(good_branches, key=lambda x: (x["main_order_id"], x["branch_index"])):
        if main is not None and b["main_order_id"] != main:
            continue
        if state is not None and b["state"] != state:
            continue
        summaries.append({"id": b["id"], "main_order_id": b["main_order_id"], "parent_order_id": b["parent_order_id"],
                          "branch_order_id": b["branch_order_id"], "branch_index": b["branch_index"], "state": b["state"],
                          "base_digest": b["base_digest"], "overrides": b["overrides"],
                          "override_fields": b["delta"]["override_fields"],
                          "changed_paths": b["delta"]["changed_paths"],
                          "created_at": b["created_at"], "created_by": b["created_by"],
                          "adopted_at": b["adopted_at"], "adopted_by": b["adopted_by"],
                          "discarded_at": b["discarded_at"], "discarded_by": b["discarded_by"],
                          "branch_digest": b["branch_digest"], "path": str(branch_path(root, b["id"]))})
    list_digest = digest({
        "branches": [{k: s[k] for k in ("id", "main_order_id", "parent_order_id", "branch_order_id", "branch_index",
                                       "state", "base_digest", "created_at", "adopted_at", "adopted_by",
                                       "discarded_at", "discarded_by", "branch_digest")} for s in summaries],
        "main_pointers": [{k: p[k] for k in ("main_order_id", "initial_main_order_id", "current_main_order_id",
                                             "current_main_branch_id", "adoptions_count", "branchset_digest", "consistent")} for p in pointers],
        "invalid": [{"kind": i["kind"], "file": i["file"], "code": i["error"]["code"]} for i in invalid],
    })
    return {"schema": LIST_SCHEMA, "root": str(root), "filter": {"main": main, "state": state},
            "total": len(summaries), "valid_count": len(summaries), "invalid_count": len(invalid),
            "branches": summaries, "invalid": invalid, "main_pointers": pointers, "list_digest": list_digest}


def diff_branches(root: Path, left_ref: str, right_ref: str | None = None) -> dict:
    root = Path(root)

    def _resolve_ref(ref: str, side: str) -> dict:
        if not isinstance(ref, str) or not ref.strip():
            raise AppError("NF-OBR-010", message=f"{side} 引用为空", fix="传 obr_...（支线 id）或 po_...（生产单 id）", path=f"$.{side}")
        if ref.startswith("obr_"):
            _check_branch_id(ref)
            b, s, _ = _load_branch_context(root, ref)
            doc, dg, _ = _load_order(root, b["branch_order_id"], missing_code="NF-OBR-005")
            return {"ref": ref, "kind": "branch", "branch_id": b["id"], "order_id": b["branch_order_id"],
                    "order": doc, "canonical_digest": dg, "title": doc.get("title"), "state": b["state"],
                    "branch_index": b["branch_index"], "main_order_id": b["main_order_id"],
                    "parent_order_id": b["parent_order_id"], "_set": s}
        if ref.startswith("po_"):
            doc, dg, _ = _load_order(root, ref, missing_code="NF-OBR-005")
            b = next((x for x in _all_branches_checked(root) if x["branch_order_id"] == ref), None)
            return {"ref": ref, "kind": "order", "branch_id": (b["id"] if b else None), "order_id": ref,
                    "order": doc, "canonical_digest": dg, "title": doc.get("title"),
                    "state": (b["state"] if b else doc.get("state")), "branch_index": (b["branch_index"] if b else None),
                    "main_order_id": (b["main_order_id"] if b else None), "parent_order_id": None, "_set": None}
        raise AppError("NF-OBR-010", message=f"无法识别的引用: {ref!r}", fix="传 obr_...（支线 id）或 po_...（生产单 id）", path=f"$.{side}")

    left = _resolve_ref(left_ref, "left")
    against = "explicit"
    if right_ref is None:
        if left["kind"] != "branch":
            raise AppError("NF-OBR-010", message="只给一个引用时必须传 obr_...（支线 id），默认对比其主线集当前 main",
                           fix="order-branch diff <obr_...> [<obr_...|po_...>]；或显式给两个引用", path="$.right")
        s = left["_set"]
        if s is None:
            raise AppError("NF-OBR-011", message="支线缺少主线台账", fix="从可信备份恢复台账", path="$.left")
        right = _resolve_ref(s["current_main_order_id"], "right")
        against = "current_main"
    else:
        right = _resolve_ref(right_ref, "right")
    left_order = left.pop("order")
    right_order = right.pop("order")
    lset = left.pop("_set")
    rset = right.pop("_set")
    context_set = lset or rset
    changes = _field_changes(left_order, right_order)
    changed_fields = [f for f in REUSABLE_FIELDS if any(c["field"] == f for c in changes)]
    report: dict[str, Any] = {
        "schema": DIFF_SCHEMA, "left": left, "right": right, "against": against,
        "identical": len(changes) == 0, "change_count": len(changes), "changed_fields": changed_fields,
        "changes": changes,
        "main": (_main_view(context_set) if context_set is not None else None),
    }
    report["diff_digest"] = digest(report)
    return report


def branch_tree(root: Path, ref: str | None = None) -> dict:
    root = Path(root)
    sets = _all_sets_checked(root)
    branches = _all_branches_checked(root)
    for s in sets:
        issues = _cross_check(s, branches)
        if issues:
            _raise_issues(issues)
    if ref is not None:
        if not isinstance(ref, str) or not ref.strip():
            raise AppError("NF-OBR-010", message="tree 引用为空", fix="省略引用（全部主线）或传 po_.../obr_...", path="$.ref")
        if ref.startswith("obr_"):
            _check_branch_id(ref)
            b = next((x for x in branches if x["id"] == ref), None)
            if b is None:
                raise AppError("NF-OBR-002", message=f"支线不存在: {ref}", fix="用 nf order-branch list 查看已有支线 id", path="$.ref")
            target_main = b["main_order_id"]
            sets = [s for s in sets if s["main_order_id"] == target_main]
        elif ORDER_ID_RE.fullmatch(ref):
            hit = [s for s in sets if (s["main_order_id"] == ref or s["initial_main_order_id"] == ref
                                       or s["current_main_order_id"] == ref
                                       or any(b["main_order_id"] == s["main_order_id"]
                                              and (b["branch_order_id"] == ref or b["parent_order_id"] == ref) for b in branches))]
            if not hit:
                raise AppError("NF-OBR-002", message=f"订单 {ref} 不属于任何主线集（无支线血缘）", fix="用 nf order-branch list 查看 main_pointers；或省略引用看全部", path="$.ref")
            sets = hit
        else:
            raise AppError("NF-OBR-010", message=f"无法识别的引用: {ref!r}", fix="省略引用，或传 po_... / obr_...", path="$.ref")
    views: list[dict] = []
    for s in sets:
        mine = sorted([b for b in branches if b["main_order_id"] == s["main_order_id"]], key=lambda x: x["branch_index"])
        bsumm = []
        edges = []
        for b in mine:
            bsumm.append({"branch_id": b["id"], "parent_order_id": b["parent_order_id"], "branch_order_id": b["branch_order_id"],
                          "branch_index": b["branch_index"], "state": b["state"], "base_digest": b["base_digest"],
                          "branch_order_digest": b["branch_order_digest"], "created_at": b["created_at"],
                          "created_by": b["created_by"], "adopted_at": b["adopted_at"], "adopted_by": b["adopted_by"],
                          "adoption_seq": b["adoption_seq"], "adoption_digest": b["adoption_digest"],
                          "discarded_at": b["discarded_at"], "discarded_by": b["discarded_by"],
                          "branch_digest": b["branch_digest"],
                          "is_current_main": s["current_main_branch_id"] == b["id"],
                          "is_mainline": b["state"] in ("adopted", "superseded")})
            edges.append({"from": b["parent_order_id"], "to": b["branch_order_id"], "kind": "branch",
                          "branch_id": b["id"], "state": b["state"], "branch_index": b["branch_index"]})
        mainline = _mainline_view(s)
        mainline_edges = [{"from": a["from_main_order_id"], "to": a["to_main_order_id"], "branch_id": a["branch_id"],
                           "seq": a["seq"], "adoption_digest": a["adoption_digest"], "at": a["adopted_at"],
                           "by": a["adopted_by"], "reason": a["reason"]} for a in s.get("adoptions") or []]
        order_ids: list[str] = []
        for oid in [s["initial_main_order_id"], s["current_main_order_id"]] + [x["order_id"] for x in mainline] + \
                   [b["parent_order_id"] for b in mine] + [b["branch_order_id"] for b in mine]:
            if oid not in order_ids:
                order_ids.append(oid)
        views.append({"main_order_id": s["main_order_id"], "initial_main_order_id": s["initial_main_order_id"],
                      "current_main_order_id": s["current_main_order_id"],
                      "current_main_branch_id": s["current_main_branch_id"],
                      "branchset_digest": s["branchset_digest"], "recomputed_digest": branchset_digest(s),
                      "adoptions": s.get("adoptions") or [], "mainline": mainline,
                      "mainline_edges": mainline_edges, "branches": bsumm, "edges": edges,
                      "branch_count": len(bsumm), "order_ids": order_ids})
    core_view = {"sets": views}
    return {"schema": TREE_SCHEMA, "main_order_id": (views[0]["main_order_id"] if len(views) == 1 else None),
            "set_count": len(views), "branch_count": sum(v["branch_count"] for v in views),
            "sets": views, "tree_digest": digest(core_view)}


def branch_lineage(root: Path, ref: str) -> dict:
    root = Path(root)
    if not isinstance(ref, str) or not ref.strip():
        raise AppError("NF-OBR-010", message="lineage 引用为空", fix="传 obr_...（支线 id）或 po_...（主线/支线订单 id）", path="$.ref")
    sets = _all_sets_checked(root)
    branches_all = _all_branches_checked(root)
    for s in sets:
        issues = _cross_check(s, branches_all)
        if issues:
            _raise_issues(issues)
    branch: dict | None = None
    set_doc: dict | None = None
    ref_kind = ""
    if ref.startswith("obr_"):
        _check_branch_id(ref)
        branch = next((b for b in branches_all if b["id"] == ref), None)
        if branch is None:
            raise AppError("NF-OBR-002", message=f"支线不存在: {ref}", fix="用 nf order-branch list 查看已有支线 id", path="$.ref")
        set_doc = next((s for s in sets if s["main_order_id"] == branch["main_order_id"]), None)
        if set_doc is None:
            raise AppError("NF-OBR-011", message=f"支线 {ref} 的主线台账缺失: {branch['main_order_id']}", fix="从可信备份恢复台账", path="$.ref")
        ref_kind = "branch"
        ref_order_id = branch["branch_order_id"]
    elif ORDER_ID_RE.fullmatch(ref):
        branch = next((b for b in branches_all if b["branch_order_id"] == ref), None)
        if branch is not None:
            set_doc = next((s for s in sets if s["main_order_id"] == branch["main_order_id"]), None)
        if set_doc is None:
            set_doc = next((s for s in sets if (s["initial_main_order_id"] == ref or s["current_main_order_id"] == ref
                                                or any(a["from_main_order_id"] == ref or a["to_main_order_id"] == ref for a in s.get("adoptions") or [])
                                                or any(b["parent_order_id"] == ref and b["main_order_id"] == s["main_order_id"] for b in branches_all))), None)
        if set_doc is None:
            raise AppError("NF-OBR-002", message=f"订单 {ref} 不属于任何分支血缘（未派生支线/不在任何主线集）",
                           fix="用 nf order-branch list 查看 main_pointers；或从该单 order-branch create 建第一条支线", path="$.ref")
        if branch is None:
            branch = next((b for b in branches_all if b["branch_order_id"] == ref and b["main_order_id"] == set_doc["main_order_id"]), None)
        ref_kind = "order"
        ref_order_id = ref
    else:
        raise AppError("NF-OBR-010", message=f"无法识别的引用: {ref!r}", fix="传 obr_...（支线 id）或 po_...（订单 id）", path="$.ref")
    mine = [b for b in branches_all if b["main_order_id"] == set_doc["main_order_id"]]
    order_ids: list[str] = []
    for oid in [set_doc["initial_main_order_id"], set_doc["current_main_order_id"], ref_order_id] + \
               [a["from_main_order_id"] for a in set_doc.get("adoptions") or []] + \
               [a["to_main_order_id"] for a in set_doc.get("adoptions") or []] + \
               [b["parent_order_id"] for b in mine] + [b["branch_order_id"] for b in mine]:
        if oid and oid not in order_ids:
            order_ids.append(oid)
    orders = [_order_status(root, oid) for oid in order_ids]
    branch_records = []
    for b in sorted(mine, key=lambda x: x["branch_index"]):
        branch_records.append({"branch_id": b["id"], "branch_index": b["branch_index"], "state": b["state"],
                               "parent_order_id": b["parent_order_id"], "branch_order_id": b["branch_order_id"],
                               "main_order_id": b["main_order_id"], "base_digest": b["base_digest"],
                               "base_revision": b["base_revision"], "branch_order_digest": b["branch_order_digest"],
                               "overrides": b["overrides"], "delta": b["delta"],
                               "created_at": b["created_at"], "created_by": b["created_by"],
                               "adopted_at": b["adopted_at"], "adopted_by": b["adopted_by"], "adopt_reason": b["adopt_reason"],
                               "adoption_seq": b["adoption_seq"], "adoption_digest": b["adoption_digest"],
                               "superseded_at": b["superseded_at"], "superseded_by": b["superseded_by"],
                               "superseded_reason": b["superseded_reason"],
                               "discarded_at": b["discarded_at"], "discarded_by": b["discarded_by"],
                               "discard_reason": b["discard_reason"], "branch_digest": b["branch_digest"]})
    report: dict[str, Any] = {
        "schema": LINEAGE_SCHEMA, "ref": ref, "ref_kind": ref_kind,
        "branch_id": (branch["id"] if branch is not None else None), "order_id": ref_order_id,
        "main_order_id": set_doc["main_order_id"], "initial_main_order_id": set_doc["initial_main_order_id"],
        "current_main_order_id": set_doc["current_main_order_id"],
        "current_main_branch_id": set_doc["current_main_branch_id"],
        "branchset": set_doc, "branchset_digest": set_doc["branchset_digest"],
        "recomputed_branchset_digest": branchset_digest(set_doc),
        "mainline": _mainline_view(set_doc), "branches": branch_records,
        "adoptions": set_doc.get("adoptions") or [],
        "events": _lineage_events(set_doc, mine), "orders": orders,
        "verified": True,
    }
    report["lineage_digest"] = digest(report)
    return report
