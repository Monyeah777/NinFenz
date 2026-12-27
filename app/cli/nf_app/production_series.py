"""V7-02 生产系列（nf-production-series/1）纯 Python 引擎。

系列 = 命名的一棵 order 关系树（append-only）：root/parent/seq/version/label，每个 order 至多属于一个系列。
series-next 从系列内任一订单继承可复用声明（title/intent(inputs)/recipe/parameters/targets/gates/tags），
按 --overrides 整字段替换，生成全新 nf-production-order/1 draft（新 id/revision=1/state=draft/runs=[]）；
绝不改写父单文件。series-tree/ancestors/diff 均可从系列记录复算；series_digest 被改即 fail-closed。

纯 Python 面：不新增 Rust op / capability-registry entry / MCP 工具 / Studio 页（偏差见方案 §10）。
"""
from __future__ import annotations

import copy
import datetime
import os
import re
import secrets
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from . import core
from .canonical import CanonicalError, canonical_bytes, digest
from .errors import AppError
from .io_utils import ensure_dir, read_json, write_json_atomic
from .paths import schema_dir

SCHEMA = "nf-production-series/1"
TREE_SCHEMA = "nf-production-series-tree/1"
ANCESTORS_SCHEMA = "nf-production-series-ancestors/1"
DIFF_SCHEMA = "nf-production-series-diff/1"
LIST_SCHEMA = "nf-production-series-list/1"
SHOW_SCHEMA = "nf-production-series-show/1"

SERIES_ID_RE = re.compile(r"^ps_[a-z0-9][a-z0-9-]{1,62}$")
ORDER_ID_RE = re.compile(r"^po_[a-z0-9][a-z0-9-]{1,62}$")
SERIES_FILE_RE = re.compile(r"^ps_[a-z0-9][a-z0-9-]{1,62}\.json$")
VER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+([-+].*)?$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
TOP_PATH_RE = re.compile(r"^\$\.([A-Za-z_][A-Za-z0-9_]*)")

# 续作继承的字段白名单（也是 series-diff 的比较范围）；顺序即输出顺序。
REUSABLE_FIELDS = ("title", "intent", "inputs", "recipe", "parameters", "targets", "gates", "tags")
# override 的键别名 -> 订单字段名（goal ↔ intent；params ↔ parameters）。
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
VALID_CODES = (
    "NF-PSR-001", "NF-PSR-002", "NF-PSR-003", "NF-PSR-004", "NF-PSR-005", "NF-PSR-006",
    "NF-PSR-007", "NF-PSR-008", "NF-PSR-009", "NF-PSR-010", "NF-PSR-011", "NF-PSR-012",
)


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")


def series_schema_path() -> Path:
    return schema_dir() / "production-series" / "nf-production-series.schema.json"


# --------------------------------------------------------------------------- digest / schema

def series_digest(doc: dict) -> str:
    """series_digest = sha256(canonical(系列去掉 series_digest))；任何字段改动摘要即不符。"""
    return digest({k: v for k, v in doc.items() if k != "series_digest"})


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _issue(code: str, path: str, message: str, fix: str = "") -> dict:
    return {"code": code, "path": path, "message": message,
            "fix": fix or "按 app/schema/production-series/nf-production-series.schema.json 修复；不要手改系列文件"}


def validate_series_schema(doc: Any) -> list[dict]:
    """用 app/schema/production-series/nf-production-series.schema.json 做闭合 schema 预检。"""
    if not isinstance(doc, dict):
        return [_issue("NF-PSR-001", "$", "系列顶层必须是 JSON object")]
    path = series_schema_path()
    if not path.is_file():
        return [_issue("NF-PSR-001", "$", f"系列 schema 缺失: {path}")]
    try:
        import json as _json
        schema = _json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [_issue("NF-PSR-001", "$", f"系列 schema 不可读: {exc}")]
    try:
        from jsonschema import Draft202012Validator  # noqa: PLC0415
    except ImportError:  # pragma: no cover - 运行环境有 jsonschema
        return []
    errs = sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    out = []
    for e in errs:
        p = "$" + "".join(f"[{x}]" if isinstance(x, int) else f".{x}" for x in e.absolute_path)
        out.append(_issue("NF-PSR-001", p, e.message))
    return out


def validate_series(doc: Any) -> list[dict]:
    """schema + 语义不变量（节点唯一、parent 先前存在、防环、seq/version、继承记录）。空列表 = 合法。"""
    issues = validate_series_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    try:
        canonical_bytes(doc)
    except CanonicalError as exc:
        issues.append(_issue("NF-PSR-001", "$", f"系列不可 canonical（禁浮点/非字符串键）: {exc}"))
        return issues
    nodes = doc.get("nodes") or []
    ids = [n.get("order_id") for n in nodes]
    # 节点唯一
    seen: set[str] = set()
    for i, oid in enumerate(ids):
        if oid in seen:
            issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].order_id", f"order_id 重复: {oid!r}（同一订单在系列内至多一个节点）"))
        seen.add(oid)
    # 防环：沿 parent 指针上溯；环即便节点有重复也能报出
    parent_of: dict[str, Any] = {}
    for n in nodes:
        parent_of.setdefault(n["order_id"], n.get("parent_order_id"))
    reported: set[tuple[str, ...]] = set()
    for i, n in enumerate(nodes):
        start = n["order_id"]
        cur = start
        chain = [start]
        while True:
            p = parent_of.get(cur)
            if p is None or p not in parent_of:
                break
            if p in chain:
                loop = chain[chain.index(p):] + [p]
                key = tuple(sorted(set(loop[:-1])))
                if key not in reported:
                    reported.add(key)
                    issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].parent_order_id",
                                         "cycle detected: " + " -> ".join(loop) + "（前序链成环，拒绝）",
                                         "系列关系必须是一棵树（append-only）：删掉环上手工添加的 parent_order_id；改用 series-next 追加"))
                break
            chain.append(p)
            cur = p
    # 顺序 / parent 先前存在 / seq / version / 继承记录
    prior: list[dict] = []
    prior_ids: set[str] = set()
    for i, n in enumerate(nodes):
        oid = n["order_id"]
        parent = n.get("parent_order_id")
        if i == 0:
            if oid != doc.get("root_order_id"):
                issues.append(_issue("NF-PSR-001", "$.root_order_id", f"root_order_id={doc.get('root_order_id')!r} 必须等于 nodes[0].order_id={oid!r}"))
            if parent is not None:
                issues.append(_issue("NF-PSR-001", "$.nodes[0].parent_order_id", "根节点 parent_order_id 必须为 null"))
            if n.get("seq") != 1:
                issues.append(_issue("NF-PSR-001", "$.nodes[0].seq", "根节点 seq 必须为 1"))
            if n.get("version") != 1:
                issues.append(_issue("NF-PSR-001", "$.nodes[0].version", "根节点 version 必须为 1"))
            if n.get("inherits_from") is not None:
                issues.append(_issue("NF-PSR-001", "$.nodes[0].inherits_from", "根节点 inherits_from 必须为 null"))
            if n.get("delta_summary") is not None:
                issues.append(_issue("NF-PSR-001", "$.nodes[0].delta_summary", "根节点 delta_summary 必须为 null"))
        else:
            if parent is None:
                issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].parent_order_id", "根以外节点必须给出 parent_order_id"))
            elif parent not in prior_ids:
                if parent in ids:
                    msg = f"orphan: parent_order_id={parent!r} 必须指向先前已存在的节点（nodes 顺序 append-only）"
                else:
                    msg = f"orphan: parent_order_id={parent!r} 不在系列内（父单不存在）"
                issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].parent_order_id", msg))
            else:
                expected_seq = 2 + sum(1 for m in prior if m.get("parent_order_id") == parent)
                if n.get("seq") != expected_seq:
                    issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].seq", f"seq={n.get('seq')!r} 不符：同一父 {parent!r} 下这是第 {expected_seq - 1} 个孩子，seq 应为 {expected_seq}"))
            if n.get("version") != i + 1:
                issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].version", f"version={n.get('version')!r} 不符：append-only 全局期号应为 {i + 1}"))
            inh = n.get("inherits_from")
            ds = n.get("delta_summary")
            if not isinstance(inh, dict):
                issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].inherits_from", "非根节点必须记录 inherits_from{order_id,order_digest,parent_revision}"))
            else:
                if parent is not None and inh.get("order_id") != parent:
                    issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].inherits_from.order_id", f"inherits_from.order_id={inh.get('order_id')!r} 必须等于 parent_order_id={parent!r}"))
                if not _is_int(inh.get("parent_revision")) or inh.get("parent_revision", 0) < 1:
                    issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].inherits_from.parent_revision", "parent_revision 必须是 >=1 的整数"))
            if not isinstance(ds, dict):
                issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].delta_summary", "非根节点必须记录 delta_summary{base_order_digest,override_fields,changed_paths}"))
            else:
                if isinstance(inh, dict) and inh.get("order_digest") != ds.get("base_order_digest"):
                    issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].delta_summary.base_order_digest", "base_order_digest 必须等于 inherits_from.order_digest（继承源摘要）"))
                fields = set(ds.get("override_fields") or [])
                paths = ds.get("changed_paths") or []
                bad_fields = sorted(f for f in fields if f not in REUSABLE_FIELDS)
                if bad_fields:
                    issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].delta_summary.override_fields", f"override_fields 含不可继承/未知字段: {bad_fields}"))
                top_fields: set[str] = set()
                for j, p in enumerate(paths):
                    m = TOP_PATH_RE.match(p) if isinstance(p, str) else None
                    if not m or m.group(1) not in REUSABLE_FIELDS:
                        issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].delta_summary.changed_paths[{j}]", f"changed_paths 路径非法或不属于可复用字段: {p!r}"))
                    else:
                        top_fields.add(m.group(1))
                extra = sorted(top_fields - fields)
                if extra:
                    issues.append(_issue("NF-PSR-001", f"$.nodes[{i}].delta_summary.changed_paths", f"changed_paths 指向的字段 {extra} 未在 override_fields 中声明（继承字段不应变化）"))
        prior.append(n)
        prior_ids.add(oid)
    expected = series_digest(doc)
    if doc.get("series_digest") != expected:
        issues.append(_issue("NF-PSR-003", "$.series_digest",
                             f"series_digest 不符：声明={doc.get('series_digest')} 复算={expected}（系列记录被改/损坏）",
                             "从可信备份恢复；不要手改系列节点或摘要"))
    return issues


def _series_error(issues: list[dict]) -> AppError:
    first = issues[0]
    code = first.get("code") if first.get("code") in VALID_CODES else "NF-PSR-001"
    return AppError(code, message=f"{first.get('message', '生产系列不合法')}（共 {len(issues)} 条）",
                    fix=first.get("fix") or "按 issues[].path/fix 修复", path=first.get("path"),
                    result={"issues": issues})


# --------------------------------------------------------------------------- paths / locks

def series_root(root: Path) -> Path:
    return Path(root) / "production-series"


def _check_series_id(series_id: str) -> None:
    if not isinstance(series_id, str) or not SERIES_ID_RE.fullmatch(series_id):
        raise AppError("NF-PSR-012", message=f"系列 id 不合法: {series_id!r}（须匹配 ^ps_[a-z0-9][a-z0-9-]{{1,62}}$）",
                       fix="用 ps_... 形式，或省略 --id 自动生成", path="$.id")


def series_path(root: Path, series_id: str) -> Path:
    _check_series_id(series_id)
    return series_root(root) / f"{series_id}.json"


def _series_files(root: Path) -> list[Path]:
    d = series_root(root)
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_file() and SERIES_FILE_RE.fullmatch(p.name))


@contextmanager
def _write_lock(lock: Path) -> Iterator[Path]:
    ensure_dir(lock.parent)
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise AppError("NF-PSR-007", message=f"写入锁被占用: {lock}",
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

def _try_read_series(path: Path) -> tuple[dict | None, AppError | None]:
    if not path.is_file():
        return None, AppError("NF-PSR-002", message=f"系列不存在: {path}", fix="用 nf production-series list 查看已有系列 id", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        return None, AppError("NF-PSR-003", message=f"系列文件不是合法 JSON（可能被篡改）: {path.name}: {exc.message}",
                              fix="从可信备份恢复；坏的 .json 不要改名冒充好系列", path=str(path))
    issues = validate_series(doc)
    if issues:
        return None, _series_error(issues)
    assert isinstance(doc, dict)
    if path.stem != doc.get("id"):
        return None, AppError("NF-PSR-003", message=f"系列文件名与 id 不符: {path.name} vs {doc.get('id')!r}",
                              fix="系列文件名必须是 <id>.json；不要改名/伪造", path=str(path))
    return doc, None


def _read_series_file(path: Path) -> dict:
    doc, err = _try_read_series(path)
    if err is not None:
        raise err
    assert doc is not None
    return doc


def _all_series_checked(root: Path) -> list[dict]:
    """读取全部系列；任一坏/被改 fail-closed（用于成员扫描、create/next/diff）。"""
    out = []
    for p in _series_files(root):
        out.append(_read_series_file(p))
    return out


def _find_series_for_order(root: Path, order_id: str) -> dict | None:
    for doc in _all_series_checked(root):
        if any(n["order_id"] == order_id for n in doc["nodes"]):
            return doc
    return None


def _load_order(root: Path, order_id: str, *, missing_code: str = "NF-PSR-005") -> tuple[dict, str, Path]:
    if not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id):
        raise AppError(missing_code, message=f"生产单 id 不合法或不存在: {order_id!r}", fix="用 nf order list 查看已有生产单 id", path="$.order_id")
    path = Path(root) / "orders" / f"{order_id}.json"
    if not path.is_file():
        raise AppError(missing_code, message=f"生产单不存在: {path}", fix="用 nf order list 查看已有生产单 id；或先 nf order new 建单", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError("NF-PSR-004", message=f"生产单不是合法 JSON: {path.name}: {exc.message}", fix="从备份恢复该生产单；坏文件不参与系列", path=str(path)) from exc
    if not isinstance(doc, dict):
        raise AppError("NF-PSR-004", message=f"生产单顶层不是对象: {path.name}", fix="检查生产单文件", path=str(path))
    try:
        chk = core.call_ok("order-check", {"order": doc})
    except AppError as exc:
        raise AppError("NF-PSR-004", message=f"生产单未通过 nf-production-order/1 校验: {exc.message}", fix="先按 nf order check 修好该单", path=exc.path) from exc
    if not chk.get("valid"):
        issue = (chk.get("issues") or [{}])[0]
        raise AppError("NF-PSR-004", message=f"生产单未通过 nf-production-order/1 校验: {issue.get('message', '未知 issue')}",
                       fix="先按 path 修复该生产单；系列不接受坏单", path=issue.get("path"), result={"issues": chk.get("issues")})
    return doc, digest(doc), path


def _resolve_ref(root: Path, ref: str) -> dict:
    if isinstance(ref, str) and ref.startswith("ps_"):
        _check_series_id(ref)
        return _read_series_file(series_path(root, ref))
    if isinstance(ref, str) and ref.startswith("po_"):
        if not ORDER_ID_RE.fullmatch(ref):
            raise AppError("NF-PSR-005", message=f"生产单 id 不合法: {ref!r}", fix="给 po_... 或 ps_...", path="$.order_id")
        doc = _find_series_for_order(root, ref)
        if doc is None:
            raise AppError("NF-PSR-002", message=f"生产单 {ref} 不属于任何系列", fix="先用 nf production-series create --from-order 建系列，或从系列内订单 next 追加", path="$.order_id")
        return doc
    raise AppError("NF-PSR-002", message=f"无法识别的系列/订单引用: {ref!r}", fix="传 ps_...（系列 id）或 po_...（系列内订单 id）", path="$.ref")


def _order_summary(order: dict, odigest: str) -> dict:
    return {"state": order.get("state"), "revision": order.get("revision"), "title": order.get("title"), "current_digest": odigest}


# --------------------------------------------------------------------------- S1/S2: create

def create_series(root: Path, order_id: str, name: str, *, series_id: str | None = None,
                  by: str = "user", at: str | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise AppError("NF-PSR-006", message="series-create 会写入系列记录，必须显式 --confirm", fix="加 --confirm；失败不产生任何系列文件", path="$.confirm")
    root = Path(root)
    if not isinstance(name, str) or not name.strip():
        raise AppError("NF-PSR-012", message="系列 name 必须是非空字符串", fix="给 --name 一个非空名字", path="$.name")
    name = name.strip()
    if len(name) > 200:
        raise AppError("NF-PSR-012", message="系列 name 过长（>200 字符）", fix="缩短 --name", path="$.name")
    if series_id is not None:
        _check_series_id(series_id)
    order, odigest, _opath = _load_order(root, order_id, missing_code="NF-PSR-005")
    ts = at or now_iso()
    actor = (by or "").strip() or "user"
    ensure_dir(series_root(root))
    sid = series_id or ("ps_" + secrets.token_hex(8))
    with _write_lock(series_root(root) / f".write-{sid}.lock"):
        if series_path(root, sid).exists():
            raise AppError("NF-PSR-007", message=f"系列已存在: {sid}", fix="换 --id；已有系列用 next 追加或 show/tree 查看", path="$.id")
        for other in _all_series_checked(root):
            if any(n["order_id"] == order_id for n in other["nodes"]):
                raise AppError("NF-PSR-007", message=f"生产单 {order_id} 已属于系列 {other['id']}（每个订单至多属于一个系列，根/父唯一）",
                               fix="从它所在的系列执行 next；不要重复建系列", path="$.root_order_id")
        node = {"order_id": order_id, "parent_order_id": None, "seq": 1, "version": 1, "label": "第1期",
                "inherits_from": None, "delta_summary": None, "created_at": ts, "by": actor}
        doc = {"schema": SCHEMA, "id": sid, "name": name, "root_order_id": order_id, "nodes": [node],
               "created_at": ts, "updated_at": ts, "by": actor}
        doc["series_digest"] = series_digest(doc)
        issues = validate_series(doc)
        if issues:
            raise _series_error(issues)
        path = series_path(root, sid)
        write_json_atomic(path, doc, canonical=True)
    return {"action": "created", "schema": SHOW_SCHEMA, "series": doc, "series_id": sid, "name": name,
            "series_digest": doc["series_digest"], "recomputed_digest": series_digest(doc),
            "root_order_id": order_id, "root_order_digest": odigest, "root_order_state": order.get("state"),
            "node_count": 1, "path": str(path)}


# --------------------------------------------------------------------------- S2: next (inherit + overrides)

def _normalize_overrides(overrides: Any) -> tuple[dict, list[str]]:
    if overrides is None:
        overrides = {}
    if not isinstance(overrides, dict):
        raise AppError("NF-PSR-008", message="--overrides 顶层必须是 JSON object（字段名 -> 整字段新值）",
                       fix='传 {"parameters": {"tone": "formal"}} 或省略；键只允许 ' + "/".join(OVERRIDE_KEYS), path="$.overrides")
    norm: dict[str, Any] = {}
    used: dict[str, str] = {}
    issues: list[dict] = []
    for k, v in overrides.items():
        if not isinstance(k, str) or k not in OVERRIDE_ALIASES:
            issues.append({"code": "NF-PSR-008", "path": f"$.overrides.{k}", "message": f"未知 override 键: {k!r}",
                           "fix": "只允许 " + "/".join(OVERRIDE_KEYS) + "；未知键零写拒绝"})
            continue
        f = OVERRIDE_ALIASES[k]
        if f in norm:
            issues.append({"code": "NF-PSR-008", "path": f"$.overrides.{k}",
                           "message": f"override 键冲突/重复: {k!r} 与 {used[f]!r} 都指向字段 {f!r}",
                           "fix": f"同一字段只给一个键（用 {f!r} 或只给一个别名）"})
            continue
        norm[f] = copy.deepcopy(v)
        used[f] = k
    if issues:
        first = issues[0]
        raise AppError("NF-PSR-008", message=first["message"] + f"（共 {len(issues)} 条 override 问题，未写入任何文件）",
                       fix=first["fix"], path=first["path"], result={"issues": issues, "order_written": False})
    return norm, [f for f in REUSABLE_FIELDS if f in norm]


def _build_child_order(parent_doc: dict, parent_digest: str, *, oid: str, sid: str, new_version: int,
                       ts: str, actor: str, norm: dict, override_fields: list[str]) -> dict:
    """复制父单可复用字段 → 整字段套用 overrides → 全新 draft 封套（新 id/revision=1/runs=[]/release_digest=null）。"""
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
        # 父单已过 order-check，理论上必带 title/inputs/recipe/targets；防御性给出
        order.setdefault("title", "")
        order.setdefault("inputs", [])
        order.setdefault("recipe", None)
        order.setdefault("targets", [])
    order["history"] = [{
        "at": ts, "actor": actor, "action": "created", "revision": 1,
        "detail": (f"from production-series {sid} v{new_version} parent_order_id={parent_doc['id']} "
                   f"parent_order_digest={parent_digest} parent_revision={parent_doc.get('revision')} "
                   f"overrides={','.join(override_fields) if override_fields else 'none'}"),
    }]
    return order


def _validate_child_order(order: dict) -> None:
    try:
        canonical_bytes(order)
    except CanonicalError as exc:
        raise AppError("NF-PSR-008", message=f"--overrides 生成的生产单不可 canonical（禁浮点/非字符串键）: {exc}",
                       fix="overrides 只使用整数/字符串/布尔/null/对象/数组；删掉浮点数后重试（零写）", path="$.overrides") from exc
    try:
        chk = core.call_ok("order-check", {"order": order})
    except AppError as exc:
        raise AppError("NF-PSR-008", message=f"--overrides 生成的生产单未通过原有 nf-production-order/1 校验: {exc.message}",
                       fix="按 path 修正 --overrides；未写入任何文件", path=exc.path, result={"order_written": False}) from exc
    if not chk.get("valid"):
        raw = chk.get("issues") or [{}]
        issues = [{"code": "NF-PSR-008", "path": i.get("path"), "message": i.get("message"),
                   "fix": "按 path 修正 --overrides；失败零写"} for i in raw]
        first = issues[0]
        raise AppError("NF-PSR-008", message=f"override 不合法: {first['message']}（共 {len(issues)} 条；未写入任何文件）",
                       fix=first["fix"], path=first.get("path"), result={"issues": issues, "order_written": False})


def _new_order_id(root: Path) -> str:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    for _ in range(8):
        cand = f"po_{stamp}-{secrets.token_hex(3)}"
        if not (Path(root) / "orders" / f"{cand}.json").exists():
            return cand
    raise AppError("NF-PSR-007", message="生成唯一生产单 id 失败（重试 8 次）", fix="手工传 --order-id po_...；未写入任何文件")


# --------------------------------------------------------------------------- JSON structural diff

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
    import json as _json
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


def _raw_field_changes(old_order: dict, new_order: dict) -> list[dict]:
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


# --------------------------------------------------------------------------- S2: next

def next_order(root: Path, from_order: str, overrides: Any = None, *, order_id: str | None = None,
               label: str | None = None, by: str = "user", at: str | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise AppError("NF-PSR-006", message="series-next 会新建生产单并追加系列节点，必须显式 --confirm", fix="加 --confirm；失败不产生任何 order/系列改动", path="$.confirm")
    root = Path(root)
    norm, override_fields = _normalize_overrides(overrides)
    if not isinstance(from_order, str) or not ORDER_ID_RE.fullmatch(from_order):
        raise AppError("NF-PSR-005", message=f"--from 生产单 id 不合法: {from_order!r}", fix="给系列内已有订单 po_...", path="$.from")
    if label is not None and (not isinstance(label, str) or not label.strip()):
        raise AppError("NF-PSR-001", message="--label 必须是非空字符串", fix="省略 --label（默认 第N期）或给非空标签", path="$.label")
    if order_id is not None and (not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id)):
        raise AppError("NF-PSR-010", message=f"新 --order-id 不合法: {order_id!r}", fix="给 po_...（^po_[a-z0-9][a-z0-9-]{1,62}$）或省略自动生成", path="$.order_id")
    # 先确认父单存在且是合格订单（未知→NF-PSR-005；坏单→NF-PSR-004），再找所属系列
    parent_doc, pdigest, _ = _load_order(root, from_order, missing_code="NF-PSR-005")
    series = _find_series_for_order(root, from_order)
    if series is None:
        raise AppError("NF-PSR-009", message=f"父单 {from_order} 不属于任何系列，无法 series-next", fix="先用 nf production-series create --from-order <po> 建系列；或从已有系列内的单续作", path="$.from")
    sid = series["id"]
    ts = at or now_iso()
    actor = (by or "").strip() or "user"
    label_final = label.strip() if isinstance(label, str) and label.strip() else None
    _validate_child_order(_build_child_order(parent_doc, pdigest, oid=order_id or "po_prevalidate", sid=sid,
                                             new_version=len(series["nodes"]) + 1, ts=ts, actor=actor,
                                             norm=norm, override_fields=override_fields))
    ensure_dir(root / "orders")
    with _write_lock(series_root(root) / f".write-{sid}.lock"):
        current = _read_series_file(series_path(root, sid))
        by_id = {n["order_id"]: n for n in current["nodes"]}
        if from_order not in by_id:
            raise AppError("NF-PSR-009", message=f"父单 {from_order} 已不在系列 {sid} 中（并发/损坏）", fix="重新 list/show 后从当前系列内订单续作", path="$.from")
        parent_doc, pdigest, _ = _load_order(root, from_order, missing_code="NF-PSR-005")
        nodes = current["nodes"]
        newver = len(nodes) + 1
        oid = order_id or _new_order_id(root)
        if order_id is not None and (root / "orders" / f"{oid}.json").exists():
            raise AppError("NF-PSR-007", message=f"生产单已存在: {oid}", fix="换 --order-id；已有单请 order show/edit", path="$.order_id")
        child = _build_child_order(parent_doc, pdigest, oid=oid, sid=sid, new_version=newver, ts=ts, actor=actor,
                                   norm=norm, override_fields=override_fields)
        _validate_child_order(child)
        raw_changes = _raw_field_changes(parent_doc, child)
        changed_paths = [d["path"] for d in raw_changes]
        seq = 2 + sum(1 for n in nodes if n.get("parent_order_id") == from_order)
        node = {
            "order_id": oid, "parent_order_id": from_order, "seq": seq, "version": newver,
            "label": label_final or f"第{newver}期",
            "inherits_from": {"order_id": from_order, "order_digest": pdigest, "parent_revision": parent_doc.get("revision")},
            "delta_summary": {"base_order_digest": pdigest, "override_fields": override_fields, "changed_paths": changed_paths},
            "created_at": ts, "by": actor,
        }
        newseries = copy.deepcopy(current)
        newseries["nodes"].append(node)
        newseries["updated_at"] = ts
        newseries["series_digest"] = series_digest(newseries)
        issues = validate_series(newseries)
        if issues:
            raise _series_error(issues)
        op = root / "orders" / f"{oid}.json"
        from .commands import order_cmd as _order_cmd
        with _order_cmd._locked(root / "orders", oid):
            if op.exists():
                raise AppError("NF-PSR-007", message=f"生产单已存在: {oid}", fix="换 --order-id；已有单请 order show/edit", path="$.order_id")
            write_json_atomic(op, child, canonical=True)
            try:
                write_json_atomic(series_path(root, sid), newseries, canonical=True)
            except Exception:
                # 系列追加失败：撤回刚写的新单，保持零半写（父单从未被触碰）
                try:
                    op.unlink()
                except OSError:
                    pass
                raise
    inherited_fields = [f for f in REUSABLE_FIELDS if f in parent_doc and f not in override_fields]
    return {
        "action": "created_next", "schema": SHOW_SCHEMA, "series": newseries, "series_id": sid,
        "series_digest": newseries["series_digest"], "recomputed_digest": series_digest(newseries),
        "order": child, "order_id": oid, "order_path": str(op), "canonical_digest": digest(child),
        "parent": {"order_id": from_order, "canonical_digest": pdigest, "revision": parent_doc.get("revision"),
                   "state": parent_doc.get("state")},
        "node": node, "version": newver, "seq": seq, "label": node["label"],
        "override_fields": override_fields, "changed_paths": changed_paths, "changed": raw_changes,
        "inherited_fields": inherited_fields, "order_written": True,
    }


# --------------------------------------------------------------------------- S3: list / show / tree / ancestors

def list_series(root: Path, *, name: str | None = None) -> dict:
    root = Path(root)
    valid: list[dict] = []
    invalid: list[dict] = []
    for p in _series_files(root):
        doc, err = _try_read_series(p)
        if err is not None:
            invalid.append({"file": p.name, "error": {"code": err.code, "message": err.message, "fix": err.fix, "path": err.path}})
            continue
        assert doc is not None
        summary = {"id": doc["id"], "name": doc["name"], "root_order_id": doc["root_order_id"],
                   "node_count": len(doc["nodes"]), "head_order_id": doc["nodes"][-1]["order_id"],
                   "created_at": doc["created_at"], "updated_at": doc["updated_at"], "by": doc["by"],
                   "series_digest": doc["series_digest"], "path": str(p)}
        if name is not None and name.lower() not in summary["name"].lower():
            continue
        valid.append(summary)
    list_digest = digest({
        "series": [{k: s[k] for k in ("id", "name", "root_order_id", "node_count", "head_order_id", "series_digest")} for s in valid],
        "invalid": [{"file": i["file"], "code": i["error"]["code"]} for i in invalid],
    })
    return {"schema": LIST_SCHEMA, "root": str(root), "filter": {"name": name}, "total": len(valid),
            "valid_count": len(valid), "invalid_count": len(invalid), "series": valid,
            "invalid": invalid, "list_digest": list_digest}


def show_series(root: Path, ref: str) -> dict:
    root = Path(root)
    doc = _resolve_ref(root, ref)
    orders = []
    for n in doc["nodes"]:
        o, od, _ = _load_order(root, n["order_id"], missing_code="NF-PSR-002")
        orders.append({"order_id": n["order_id"], "label": n["label"], "version": n["version"], "seq": n["seq"],
                       "parent_order_id": n["parent_order_id"], "order": _order_summary(o, od),
                       "inherits_from": n["inherits_from"], "delta_summary": n["delta_summary"]})
    return {"schema": SHOW_SCHEMA, "series": doc, "series_id": doc["id"], "name": doc["name"],
            "root_order_id": doc["root_order_id"], "series_digest": doc["series_digest"],
            "recomputed_digest": series_digest(doc), "head_order_id": doc["nodes"][-1]["order_id"],
            "node_count": len(doc["nodes"]), "orders": orders, "path": str(series_path(root, doc["id"]))}


def series_tree(root: Path, ref: str) -> dict:
    root = Path(root)
    doc = _resolve_ref(root, ref)
    nodes_doc = doc["nodes"]
    loaded: dict[str, tuple[dict, str]] = {}
    for n in nodes_doc:
        o, od, _ = _load_order(root, n["order_id"], missing_code="NF-PSR-002")
        loaded[n["order_id"]] = (o, od)
    children_map: dict[str, list[str]] = {n["order_id"]: [] for n in nodes_doc}
    for n in nodes_doc[1:]:
        children_map[n["parent_order_id"]].append(n["order_id"])
    depth: dict[str, int] = {}
    pathmap: dict[str, list[str]] = {}
    for n in nodes_doc:
        oid = n["order_id"]
        if oid == doc["root_order_id"]:
            depth[oid] = 0
            pathmap[oid] = [oid]
        else:
            p = n["parent_order_id"]
            if p not in depth:
                raise AppError("NF-PSR-001", message=f"orphan: 节点 {oid} 的父节点 {p} 未先出现（无法计算深度）", fix="系列关系必须是 append-only 树；用 series show 查看损坏记录", path="$.nodes")
            depth[oid] = depth[p] + 1
            pathmap[oid] = pathmap[p] + [oid]
    nodes_out = []
    for n in nodes_doc:
        oid = n["order_id"]
        o, od = loaded[oid]
        item = copy.deepcopy(n)
        item.update({"depth": depth[oid], "path": pathmap[oid], "children": list(children_map[oid]),
                     "child_count": len(children_map[oid]), "order": _order_summary(o, od)})
        nodes_out.append(item)
    edges = [{"from": n["parent_order_id"], "to": n["order_id"], "kind": "inherits_from",
              "source_order_digest": n["inherits_from"]["order_digest"],
              "parent_revision": n["inherits_from"]["parent_revision"]} for n in nodes_doc[1:]]
    branches = [{"parent_order_id": pid, "children": list(kids), "child_count": len(kids)}
                for pid, kids in children_map.items() if len(kids) > 1]
    leaves = [n["order_id"] for n in nodes_doc if not children_map[n["order_id"]]]
    core_view = {"series_id": doc["id"], "series_digest": doc["series_digest"], "nodes": nodes_out, "edges": edges}
    return {"schema": TREE_SCHEMA, "series_id": doc["id"], "name": doc["name"], "root_order_id": doc["root_order_id"],
            "series_digest": doc["series_digest"], "node_count": len(nodes_out), "edge_count": len(edges),
            "branch_count": len(branches), "nodes": nodes_out, "edges": edges, "branches": branches,
            "leaves": leaves, "tree_digest": digest(core_view)}


def series_ancestors(root: Path, order_id: str) -> dict:
    root = Path(root)
    if not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id):
        raise AppError("NF-PSR-005", message=f"生产单 id 不合法: {order_id!r}", fix="给 po_... 形式的系列内订单 id", path="$.order_id")
    _load_order(root, order_id, missing_code="NF-PSR-005")
    doc = _find_series_for_order(root, order_id)
    if doc is None:
        raise AppError("NF-PSR-002", message=f"生产单 {order_id} 不属于任何系列（无法追前序）", fix="确认订单 id；它必须已通过 series create 或 series next 进入某系列", path="$.order_id")
    by_id = {n["order_id"]: n for n in doc["nodes"]}
    chain: list[dict] = []
    guard: set[str] = set()
    cur: str | None = order_id
    while cur is not None:
        if cur in guard:
            raise AppError("NF-PSR-001", message=f"cycle detected: 前序链在 {cur} 处成环", fix="修复系列记录；不要手改 parent_order_id", path="$.nodes")
        guard.add(cur)
        node = by_id.get(cur)
        if node is None:
            raise AppError("NF-PSR-001", message=f"orphan: 节点 {cur} 的父节点不在系列内", fix="修复系列记录；不要手改 parent_order_id", path="$.nodes")
        chain.append(node)
        cur = node.get("parent_order_id")
    chain.reverse()
    for n in chain:
        _load_order(root, n["order_id"], missing_code="NF-PSR-002")
    chain_out = []
    for i, n in enumerate(chain):
        item = copy.deepcopy(n)
        item["depth"] = i
        chain_out.append(item)
    chain_ids = [n["order_id"] for n in chain_out]
    return {"schema": ANCESTORS_SCHEMA, "series_id": doc["id"], "series_digest": doc["series_digest"],
            "order_id": order_id, "root_order_id": doc["root_order_id"], "depth": len(chain_out) - 1,
            "chain": chain_out, "chain_ids": chain_ids,
            "ancestors": chain_out[:-1], "ancestor_ids": chain_ids[:-1]}


# --------------------------------------------------------------------------- S4: diff

def _ancestor_chain(by_id: dict[str, dict], oid: str) -> list[str]:
    out: list[str] = []
    cur: str | None = oid
    guard: set[str] = set()
    while cur is not None:
        if cur in guard:
            raise AppError("NF-PSR-001", message=f"cycle detected: 前序链在 {cur} 处成环", fix="修复系列记录；不要手改 parent_order_id", path="$.nodes")
        guard.add(cur)
        node = by_id.get(cur)
        if node is None:
            raise AppError("NF-PSR-001", message=f"orphan: 节点 {cur} 的父节点不在系列内", fix="修复系列记录", path="$.nodes")
        out.append(cur)
        cur = node.get("parent_order_id")
    return out  # self -> ... -> root


def diff_orders(root: Path, old_order_id: str, new_order_id: str) -> dict:
    root = Path(root)
    for oid in (old_order_id, new_order_id):
        if not isinstance(oid, str) or not ORDER_ID_RE.fullmatch(oid):
            raise AppError("NF-PSR-005", message=f"生产单 id 不合法: {oid!r}", fix="传两个 po_... 系列内订单 id（旧单在前、新单在后）", path="$.order_id")
    # 两个订单必须属于同一系列；任一坏系列 fail-closed
    all_series = _all_series_checked(root)
    doc = next((s for s in all_series if any(n["order_id"] == old_order_id for n in s["nodes"])), None)
    if doc is None:
        raise AppError("NF-PSR-002", message=f"旧单 {old_order_id} 不属于任何系列", fix="先 create 系列或从系列内订单 next 追加", path="$.old")
    if not any(n["order_id"] == new_order_id for n in doc["nodes"]):
        other = next((s for s in all_series if any(n["order_id"] == new_order_id for n in s["nodes"])), None)
        if other is None:
            raise AppError("NF-PSR-002", message=f"新单 {new_order_id} 不属于任何系列", fix="先 create 系列或从系列内订单 next 追加", path="$.new")
        raise AppError("NF-PSR-011", message=f"两单不在同一系列：{old_order_id} 在 {doc['id']}，{new_order_id} 在 {other['id']}（系列 diff 只比较同一系列内订单）",
                       fix="做系列内 diff 请传同一系列的两个订单；跨系列请分别 diff", path="$.new")
    by_id = {n["order_id"]: n for n in doc["nodes"]}
    old_doc, old_digest, _ = _load_order(root, old_order_id, missing_code="NF-PSR-002")
    new_doc, new_digest, _ = _load_order(root, new_order_id, missing_code="NF-PSR-002")
    a_node, b_node = by_id[old_order_id], by_id[new_order_id]
    b_fields = set((b_node.get("delta_summary") or {}).get("override_fields") or [])
    a_fields = set((a_node.get("delta_summary") or {}).get("override_fields") or [])
    direct = b_node.get("parent_order_id") == old_order_id
    changes = _raw_field_changes(old_doc, new_doc)
    for d in changes:
        f = d["field"]
        if direct and f in b_fields:
            origin = "override"
        elif direct:
            origin = "child_edited_after_creation"
        else:
            origin = "lineage_difference"
        d["override"] = origin == "override"
        d["origin"] = origin
    field_status = []
    for f in REUSABLE_FIELDS:
        in_a, in_b = f in old_doc, f in new_doc
        equal = (in_a == in_b) and (not in_a or _json_equal(old_doc[f], new_doc[f]))
        b_decl = "override" if f in b_fields else ("root" if b_node.get("parent_order_id") is None else "inherited")
        a_decl = "override" if f in a_fields else ("root" if a_node.get("parent_order_id") is None else "inherited")
        field_status.append({"field": f, "equal": equal, "b_declared": b_decl, "a_declared": a_decl})
    a_chain = _ancestor_chain(by_id, old_order_id)  # self -> root
    b_chain = _ancestor_chain(by_id, new_order_id)
    a_set = set(a_chain)
    if old_order_id == new_order_id:
        relation = "same"
    elif old_order_id in b_chain:
        relation = "a_ancestor_of_b"
    elif new_order_id in a_chain:
        relation = "b_ancestor_of_a"
    elif a_node.get("parent_order_id") == b_node.get("parent_order_id"):
        relation = "siblings"
    else:
        relation = "diverged"
    lca = next((x for x in b_chain if x in a_set), None)
    lineage = {
        "relation": relation, "direct_parent_child": direct,
        "a_is_ancestor_of_b": old_order_id in b_chain and old_order_id != new_order_id,
        "b_is_ancestor_of_a": new_order_id in a_chain and new_order_id != old_order_id,
        "merge_base_order_id": lca,
        "a_parent_order_id": a_node.get("parent_order_id"), "b_parent_order_id": b_node.get("parent_order_id"),
        "a_depth": len(a_chain) - 1, "b_depth": len(b_chain) - 1,
        "a_override_fields": [f for f in REUSABLE_FIELDS if f in a_fields],
        "b_override_fields": [f for f in REUSABLE_FIELDS if f in b_fields],
        "b_changed_paths_at_creation": list((b_node.get("delta_summary") or {}).get("changed_paths") or []),
    }
    report: dict[str, Any] = {
        "schema": DIFF_SCHEMA, "series_id": doc["id"], "series_digest": doc["series_digest"],
        "old": {"order_id": old_order_id, "canonical_digest": old_digest, "title": old_doc.get("title")},
        "new": {"order_id": new_order_id, "canonical_digest": new_digest, "title": new_doc.get("title")},
        "identical": len(changes) == 0, "change_count": len(changes), "changes": changes,
        "field_status": field_status, "lineage": lineage,
    }
    report["diff_digest"] = digest(report)
    return report
