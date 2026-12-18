"""V7-08 交付回执与再交付（nf-delivery-receipt/1 + nf-delivery-status/1）纯 Python 引擎。

每次交付按当前有效生产单（state=released|closed，通过 order-check）绑定 order_id/order_digest/
order_revision/order_state_at_delivery + 交付时订单快照（order_snapshot，digest 可复算）与真实交付文件
（path/digest(sha256)/bytes/role? + files_digest）、delivered_at、具名人类 delivered_by、reason、可选
receiver/note 生成 append-only 回执（receipt_digest 防篡改）。回执存于
<root>/delivery-receipts/<order_id>/<dr_id>.json，同一订单 seq 从 1 递增；最新回执指针由最大 seq 推导
（无独立可变索引文件）。

redeliver：对同一回执/订单版本重发——只新增 seq 更大的回执，redelivery_of=旧回执 id，
order_digest/order_revision/order_state_at_delivery/order_snapshot/files/files_digest/source_root 逐字段与
旧回执一致；delivered_at/delivered_by/reason 可不同；旧回执、文件、订单一律不修改。重发前校验
回执链与文件仍与旧回执 digest 相符（被改/缺失拒绝零写）。

delivery_status：取主线（含 V7-04 分支采纳后当前主线）最新回执绑定版本与当前稿比较——相同
up_to_date；不同 stale 并给出从交付版（回执 order_snapshot）到当前稿的字段级 diff（path/kind/old/new）；
无回执 not_delivered（不把未交付稿当已交付）。branch adoption 把主线指针移到支线订单后，
状态按当前主线比较（老主线/新主线查询都能看到最新交付）。

verify：回执摘要/文件摘要/链/交付文件实际 sha256+bytes/当前订单绑定；回执或文件被改、订单同 revision
内容被改写、历史 revision 快照被改 → fail-closed。纯 Python CLI/模块，不新增 Rust op / MCP / Studio。
"""
from __future__ import annotations

import copy
import datetime
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from . import core
from .canonical import CanonicalError, digest, sha256_hex
from .errors import AppError
from .io_utils import ensure_dir, read_json, write_json_atomic
from .paths import schema_dir

RECORD_SCHEMA = "nf-delivery-receipt/1"
STATUS_SCHEMA = "nf-delivery-status/1"
ACTION_SCHEMA = "nf-delivery-receipt-action/1"
SHOW_SCHEMA = "nf-delivery-receipt-show/1"
ORDER_SHOW_SCHEMA = "nf-delivery-receipt-order-show/1"
LIST_SCHEMA = "nf-delivery-receipt-list/1"
VERIFY_SCHEMA = "nf-delivery-receipt-verify/1"

RECEIPT_ID_RE = re.compile(r"^dr_[a-z0-9][a-z0-9-]{1,62}$")
ORDER_ID_RE = re.compile(r"^po_[a-z0-9][a-z0-9-]{1,62}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

# 可交付状态：实际 nf-production-order/1 状态机 draft → released → closed → archived。
# released=已审可交付；closed=交付关闭；draft/archived 拒绝交付。
ELIGIBLE_STATES = ("released", "closed")
VALID_CODES = tuple(f"NF-DLR-{i:03d}" for i in range(1, 12))
_NON_HUMAN_PREFIXES = ("ai:", "bot:", "agent:", "machine:", "service:", "robot:")
# 同一 revision 内允许的合法生命周期/执行漂移字段（交付版 → 当前稿）。
ALLOWED_DRIFT_FIELDS = ("state", "updated_at", "history", "release_digest", "runs", "last_error")
_STATE_FORWARD = {"released": ("closed", "archived"), "closed": ("archived",), "archived": ()}
_FIX_DEFAULT = "按 app/schema/delivery-receipt/ 与 nf delivery-receipt --help 修复；不要手改 delivery-receipts/ 回执"


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")


def record_schema_path() -> Path:
    return schema_dir() / "delivery-receipt" / "nf-delivery-receipt.schema.json"


def status_schema_path() -> Path:
    return schema_dir() / "delivery-receipt" / "nf-delivery-status.schema.json"


# --------------------------------------------------------------------------- digests

def record_digest(doc: dict) -> str:
    """receipt_digest = sha256(canonical(record 去掉 receipt_digest))。"""
    return digest({k: v for k, v in doc.items() if k != "receipt_digest"})


# --------------------------------------------------------------------------- issues / schema

def _issue(code: str, path: str, message: str, fix: str = "") -> dict:
    return {"code": code if code in VALID_CODES else "NF-DLR-001", "path": path, "message": message,
            "fix": fix or _FIX_DEFAULT}


def _error_from_issues(issues: list[dict], default_code: str = "NF-DLR-001") -> AppError:
    first = issues[0]
    code = first.get("code") if first.get("code") in VALID_CODES else default_code
    return AppError(code, message=f"{first.get('message', '交付回执不合法')}（共 {len(issues)} 条）",
                    fix=first.get("fix") or _FIX_DEFAULT, path=first.get("path"),
                    result={"issues": issues})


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
    except ImportError:  # pragma: no cover - 运行环境有 jsonschema
        return []
    out: list[dict] = []
    for e in sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda x: list(x.absolute_path)):
        p = "$" + "".join(f"[{x}]" if isinstance(x, int) else f".{x}" for x in e.absolute_path)
        out.append(_issue(code, p, e.message))
    return out


def validate_record_schema(doc: Any) -> list[dict]:
    return _schema_issues(record_schema_path(), doc, "NF-DLR-001")


def validate_status_schema(doc: Any) -> list[dict]:
    return _schema_issues(status_schema_path(), doc, "NF-DLR-001")


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _nonblank(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _principal_ok(p: Any) -> bool:
    return (isinstance(p, dict) and p.get("kind") == "human" and _nonblank(p.get("id")) and _nonblank(p.get("name"))
            and (p.get("role") is None or _nonblank(p.get("role")))
            and set(p.keys()) <= {"id", "kind", "name", "role"})


def validate_record(doc: Any) -> list[dict]:
    """schema + 语义不变量 + receipt_digest/files_digest/order_snapshot 复算。空列表 = 合法。"""
    issues = validate_record_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    try:
        digest(doc)
    except CanonicalError as exc:
        issues.append(_issue("NF-DLR-001", "$", f"回执不可 canonical（禁浮点/非字符串键）: {exc}"))
        return issues
    # tamper 优先：receipt_digest / files_digest / order_snapshot 不符一律 003 fail-closed。
    try:
        recomputed = record_digest(doc)
    except CanonicalError as exc:
        return [_issue("NF-DLR-003", "$.receipt_digest", f"receipt_digest 不可复算: {exc}")]
    if doc.get("receipt_digest") != recomputed:
        return [_issue("NF-DLR-003", "$.receipt_digest",
                       f"receipt_digest 不符：声明={doc.get('receipt_digest')} 复算={recomputed}（回执被改/损坏）",
                       "不要手改交付回执；从可信备份恢复；如记录损坏无法恢复，按 nf delivery-receipt --help 重新交付/重发并保留旧回执排查")]
    try:
        fd = digest(doc.get("files"))
    except CanonicalError as exc:
        return [_issue("NF-DLR-003", "$.files_digest", f"files_digest 不可复算: {exc}")]
    if doc.get("files_digest") != fd:
        return [_issue("NF-DLR-003", "$.files_digest", f"files_digest 不符：声明={doc.get('files_digest')} 复算={fd}（文件清单被改）")]
    snapshot = doc.get("order_snapshot")
    try:
        sd = digest(snapshot)
    except CanonicalError as exc:
        return [_issue("NF-DLR-003", "$.order_snapshot", f"order_snapshot 不可 canonical: {exc}")]
    if doc.get("order_digest") != sd:
        return [_issue("NF-DLR-003", "$.order_snapshot", f"order_snapshot 的 digest 与 order_digest 不符：声明={doc.get('order_digest')} 复算={sd}（订单快照被改）")]
    if isinstance(snapshot, dict):
        if snapshot.get("id") != doc.get("order_id") or snapshot.get("revision") != doc.get("order_revision") or snapshot.get("state") != doc.get("order_state_at_delivery"):
            issues.append(_issue("NF-DLR-001", "$.order_snapshot", "order_snapshot 的 id/revision/state 必须与 order_id/order_revision/order_state_at_delivery 一致"))
    if not _principal_ok(doc.get("delivered_by")):
        issues.append(_issue("NF-DLR-001", "$.delivered_by", "delivered_by 必须带非空 id/name 且 kind=human 的具名人类 principal（role 可选）"))
    if not _nonblank(doc.get("source_root")):
        issues.append(_issue("NF-DLR-001", "$.source_root", "source_root 必须是非空字符串（交付文件实际所在目录）"))
    files = doc.get("files") or []
    paths = [f.get("path") for f in files if isinstance(f, dict)]
    if paths != sorted(paths) or len(set(paths)) != len(paths):
        issues.append(_issue("NF-DLR-001", "$.files", "files 必须按 path 严格升序且 path 不得重复"))
    for i, f in enumerate(files):
        if isinstance(f, dict):
            p = f.get("path")
            if not isinstance(p, str) or p.startswith("/") or "\\" in p or "//" in p or any(seg in ("", ".", "..") for seg in p.split("/")):
                issues.append(_issue("NF-DLR-001", f"$.files[{i}].path", f"path 必须是安全的相对 POSIX 路径: {p!r}"))
            if "role" in f and not _nonblank(f.get("role")):
                issues.append(_issue("NF-DLR-001", f"$.files[{i}].role", "role 如出现必须是非空字符串"))
    for key in ("receiver", "note"):
        if doc.get(key) is not None and not _nonblank(doc.get(key)):
            issues.append(_issue("NF-DLR-001", f"$.{key}", f"{key} 必须是非空字符串或 null"))
    rid = doc.get("id")
    if doc.get("redelivery_of") is not None:
        if not isinstance(rid, str) or not RECEIPT_ID_RE.fullmatch(rid):
            issues.append(_issue("NF-DLR-001", "$.id", f"id 非法: {rid!r}"))
        if doc.get("redelivery_of") == rid:
            issues.append(_issue("NF-DLR-001", "$.redelivery_of", "redelivery_of 不能指向回执自身"))
    if not _hex64(doc.get("order_digest")):  # schema 已查，防御性
        issues.append(_issue("NF-DLR-001", "$.order_digest", "order_digest 必须是 64 位小写 hex"))
    return issues


def validate_status(doc: Any) -> list[dict]:
    """nf-delivery-status/1 语义校验（schema + state 与 latest/changes 一致性）。"""
    issues = validate_status_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    state = doc.get("state")
    latest = doc.get("latest_receipt")
    changes = doc.get("changes") or []
    if doc.get("changes_count") != len(changes):
        issues.append(_issue("NF-DLR-001", "$.changes_count", "changes_count 必须等于 len(changes)"))
    if state == "up_to_date":
        if latest is None or doc.get("up_to_date") is not True or doc.get("stale") is not False or changes:
            issues.append(_issue("NF-DLR-001", "$.state", "state=up_to_date 必须 latest!=null、up_to_date=true、stale=false、changes=[]"))
    elif state == "stale":
        if latest is None or doc.get("up_to_date") is not False or doc.get("stale") is not True or not changes:
            issues.append(_issue("NF-DLR-001", "$.state", "state=stale 必须 latest!=null、up_to_date=false、stale=true、changes 非空"))
    else:
        if latest is not None or doc.get("up_to_date") is not False or doc.get("stale") is not False or changes:
            issues.append(_issue("NF-DLR-001", "$.state", "state=not_delivered 必须 latest=null、up_to_date=false、stale=false、changes=[]"))
    return issues


# --------------------------------------------------------------------------- paths / lock

def receipts_root(root: Path) -> Path:
    return Path(root) / "delivery-receipts"


def order_dir(root: Path, order_id: str) -> Path:
    return receipts_root(root) / order_id


def receipt_path(root: Path, order_id: str, receipt_id: str) -> Path:
    return order_dir(root, order_id) / f"{receipt_id}.json"


def _receipt_files(root: Path, order_id: str | None = None) -> list[Path]:
    base = receipts_root(root)
    if not base.is_dir():
        return []
    if order_id is not None:
        d = order_dir(root, order_id)
        if not d.is_dir():
            return []
        return sorted(p for p in d.iterdir() if p.is_file() and p.suffix == ".json")
    return sorted(p for p in base.glob("*/*.json") if p.is_file())


@contextmanager
def _write_lock(lock: Path) -> Iterator[Path]:
    ensure_dir(lock.parent)
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise AppError("NF-DLR-007", message=f"写入锁被占用: {lock}",
                       fix="等另一个写入者完成；确认是残留锁后再删该 .write.lock", path=str(lock)) from exc
    except OSError as exc:
        raise AppError("NF-DLR-007", message=f"创建写锁失败: {lock}: {exc}", fix="检查数据根权限") from exc
    try:
        os.write(fd, ("{\"pid\": %d, \"at\": \"%s\"}" % (os.getpid(), now_iso())).encode("utf-8"))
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

def _read_receipt_file(path: Path) -> dict:
    if not path.is_file():
        raise AppError("NF-DLR-002", message=f"交付回执不存在: {path}", fix="用 nf delivery-receipt list 查看已有 dr_... 回执", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError("NF-DLR-003", message=f"交付回执不是合法 JSON（可能被篡改）: {path.name}: {exc.message}",
                       fix="从可信备份恢复；不要手改 delivery-receipts/ 文件", path=str(path)) from exc
    issues = validate_record(doc)
    if issues:
        raise _error_from_issues(issues)
    assert isinstance(doc, dict)
    if path.stem != doc.get("id"):
        raise AppError("NF-DLR-003", message=f"回执文件名与 id 不符: {path.name} vs {doc.get('id')!r}",
                       fix="文件名必须是 <dr_id>.json；不要改名/伪造", path=str(path))
    if path.parent.name != doc.get("order_id"):
        raise AppError("NF-DLR-003", message=f"回执所在目录与 order_id 不符: {path.parent.name} vs {doc.get('order_id')!r}",
                       fix="回执必须位于 delivery-receipts/<order_id>/<dr_id>.json；不要移动/伪造", path=str(path))
    return doc


def _find_receipt_path(root: Path, receipt_id: str) -> Path | None:
    for p in _receipt_files(root):
        if p.stem == receipt_id:
            return p
    return None


def _chain_issues(records: list[dict]) -> list[dict]:
    """同一订单回执链：seq 连续 1..N、redelivery_of 指向更早同版本旧回执且摘要一致。"""
    issues: list[dict] = []
    ordered = sorted(records, key=lambda r: (r.get("seq") if isinstance(r.get("seq"), int) else -1, str(r.get("id"))))
    seqs = [r.get("seq") for r in ordered]
    if seqs != list(range(1, len(ordered) + 1)):
        issues.append(_issue("NF-DLR-003", "$.seq", f"回执 seq 必须连续 1..N：实际 {seqs}（回执缺失/重复/被改）",
                             "不要删除/复制/重排 delivery-receipts/<order_id>/ 回执；从可信备份恢复整条链"))
    by_id = {r.get("id"): r for r in ordered}
    for r in ordered:
        prev = r.get("redelivery_of")
        if r.get("seq") == 1 and prev is not None:
            issues.append(_issue("NF-DLR-003", "$.redelivery_of", f"seq=1 的首份回执 redelivery_of 必须为 null（实际 {prev!r}）"))
        if prev is not None:
            src = by_id.get(prev)
            if src is None or not isinstance(src.get("seq"), int) or not isinstance(r.get("seq"), int) or src["seq"] >= r["seq"]:
                issues.append(_issue("NF-DLR-003", "$.redelivery_of", f"回执 {r.get('id')} 的 redelivery_of={prev!r} 必须指向同一订单更早的回执"))
                continue
            for key in ("order_id", "order_digest", "order_revision", "order_state_at_delivery", "files_digest", "order_snapshot"):
                if src.get(key) != r.get(key):
                    issues.append(_issue("NF-DLR-003", f"$.{key}", f"redelivery 回执 {r.get('id')} 的 {key} 必须与旧回执 {prev} 完全一致（同一版本/同一文件）"))
    return issues


def _load_order_receipts(root: Path, order_id: str) -> tuple[list[dict], list[Path]]:
    """读该订单全部回执并校验摘要/文件名/链；任何坏/被改 fail-closed。无回执返回 []（不建目录）。"""
    files = _receipt_files(root, order_id)
    recs = [_read_receipt_file(p) for p in files]
    recs.sort(key=lambda r: (r.get("seq"), str(r.get("id"))))
    issues = _chain_issues(recs)
    if issues:
        exc = _error_from_issues(issues)
        if isinstance(exc.result, dict):
            exc.result.update({"order_id": order_id, "verified": False})
        raise exc
    return recs, files


# --------------------------------------------------------------------------- order loading / branch context

def _load_order(root: Path, order_id: Any) -> tuple[dict, str, Path]:
    """读并校验真实生产单（存在/文件名=id/canonical/order-check）。不可用 → 004/005。"""
    if not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id):
        raise AppError("NF-DLR-004", message=f"生产单 id 不合法: {order_id!r}", fix="给现有 po_... 生产单 id（nf order list）", path="$.order_id")
    path = Path(root) / "orders" / f"{order_id}.json"
    if not path.is_file():
        raise AppError("NF-DLR-004", message=f"生产单不存在: {path}", fix="用 nf order list 查看已有 po_... 生产单 id", path=str(path))
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError("NF-DLR-004", message=f"生产单不是合法 JSON: {path.name}: {exc.message}", fix="从备份恢复该生产单", path=str(path)) from exc
    if not isinstance(doc, dict):
        raise AppError("NF-DLR-004", message=f"生产单顶层不是对象: {path.name}", fix="检查生产单文件", path=str(path))
    if doc.get("id") != order_id:
        raise AppError("NF-DLR-004", message=f"生产单文件名与 id 不符: {path.name} vs {doc.get('id')!r}", fix="不要改名冒充生产单", path=str(path))
    try:
        dgst = digest(doc)
    except CanonicalError as exc:
        raise AppError("NF-DLR-005", message=f"生产单不可 canonical: {path.name}: {exc}", fix="修复生产单字段（禁浮点/非字符串键）", path=str(path)) from exc
    try:
        chk = core.call_ok("order-check", {"order": doc})
    except AppError as exc:
        raise AppError("NF-DLR-005", message=f"生产单未通过 nf-production-order/1 校验: {exc.message}", fix="先按 nf order check 修好该单", path=exc.path) from exc
    if not chk.get("valid"):
        issue = (chk.get("issues") or [{}])[0]
        raise AppError("NF-DLR-005", message=f"生产单未通过 nf-production-order/1 校验: {issue.get('message', '未知 issue')}",
                       fix="先按 path 修复该生产单；交付不接受坏单", path=issue.get("path"), result={"issues": chk.get("issues")})
    return doc, dgst, path


def _branch_context(root: Path, order_id: str) -> dict | None:
    """V7-04 分支台账上下文：返回主线 ids / current_main；台账不一致→010 fail-closed。无分支→None。"""
    root = Path(root)
    if not (root / "order-branches").is_dir():
        return None
    from . import order_branch as ob  # noqa: PLC0415
    try:
        listing = ob.list_branches(root)
    except AppError as exc:
        raise AppError("NF-DLR-010", message=f"分支台账不可读，无法判定当前稿: {exc.message}", fix="先修复 order-branch 台账（nf order-branch list/tree）", path=str(root / "order-branches")) from exc
    pointers = listing.get("main_pointers") or []
    branches = listing.get("branches") or []
    target = None
    for pt in pointers:
        if pt.get("main_order_id") == order_id:
            target = pt
            break
    if target is None:
        for b in branches:
            if b.get("branch_order_id") == order_id:
                for pt in pointers:
                    if pt.get("main_order_id") == b.get("main_order_id"):
                        target = pt
                        break
                break
    if target is None:
        return None
    main_id = target.get("main_order_id")
    if not target.get("consistent", False):
        bad = [i for i in (listing.get("invalid") or []) if str(i.get("file", "")).startswith(str(main_id))]
        raise AppError("NF-DLR-010", message=f"分支台账 {main_id} 不一致，无法安全判定当前稿（不做猜测）",
                       fix="先按 nf order-branch tree/lineage 修复台账；本次只读不写", path=str(root / "order-branches" / "sets" / f"{main_id}.json"),
                       result={"order_id": order_id, "main_order_id": main_id, "invalid": bad or (listing.get("invalid") or [])})
    mine = [b for b in branches if b.get("main_order_id") == main_id]
    mainline_ids: list[str] = [main_id]
    adopted = [b for b in mine if b.get("state") in ("adopted", "superseded")]
    for b in sorted(adopted, key=lambda x: (str(x.get("adopted_at") or ""), str(x.get("id")))):
        bo = b.get("branch_order_id")
        if isinstance(bo, str) and bo not in mainline_ids:
            mainline_ids.append(bo)
    cur = target.get("current_main_order_id")
    if isinstance(cur, str) and cur not in mainline_ids:
        mainline_ids.append(cur)
    return {"pointer": target, "main_order_id": main_id, "mainline_order_ids": mainline_ids,
            "current_main_order_id": cur, "current_main_branch_id": target.get("current_main_branch_id")}


def _resolve_current_and_lineage(root: Path, order_id: str) -> tuple[str, list[str], bool, dict | None]:
    """返回 (current_order_id, 归属最新交付查询的 order ids, branch_adopted, ctx)。"""
    ctx = _branch_context(root, order_id)
    if ctx is None:
        return order_id, [order_id], False, None
    mainline = ctx["mainline_order_ids"]
    if order_id in mainline:
        cur = ctx["current_main_order_id"] or order_id
        adopted = bool(ctx.get("current_main_branch_id")) and cur in mainline
        return cur, list(mainline), adopted, ctx
    # 未被采纳/已丢弃的 what-if 支线：只看它自己的回执与当前稿，不继承主线交付。
    return order_id, [order_id], False, ctx


# --------------------------------------------------------------------------- files

def _hash_file(target: Path) -> dict:
    try:
        data = target.read_bytes()
    except OSError as exc:
        raise AppError("NF-DLR-008", message=f"交付文件不可读: {target}: {exc}", fix="确认文件存在且有读权限；交付文件必须真实存在且可读", path=str(target)) from exc
    return {"digest": sha256_hex(data), "bytes": len(data)}


def _norm_rel_path(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise AppError("NF-DLR-008", message=f"交付文件 path 必须是非空相对路径: {raw!r}", fix="path 形如 report.md / assets/chart.png", path="$.files")
    s = raw.strip().replace("\\", "/")
    if s.startswith("/") or re.match(r"^[A-Za-z]:", s):
        raise AppError("NF-DLR-008", message=f"交付文件 path 必须是相对路径（禁绝对路径/盘符）: {raw!r}", fix="用相对于 --dir/--base-dir 的相对 POSIX 路径", path="$.files")
    parts = [x for x in s.split("/") if x not in ("", ".")]
    if not parts or any(x == ".." for x in parts):
        raise AppError("NF-DLR-008", message=f"交付文件 path 不得包含 .. 或为空: {raw!r}", fix="交付文件必须位于 --dir/--base-dir 目录内", path="$.files")
    return "/".join(parts)


def _safe_target(base: Path, rel: str) -> Path:
    target = base.joinpath(*rel.split("/")).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise AppError("NF-DLR-008", message=f"交付文件路径逃出基准目录: {rel!r}", fix="交付文件必须位于 --dir/--base-dir 目录内", path="$.files") from exc
    return target


def _collect_dir_files(directory: Any) -> tuple[Path, list[dict]]:
    if not isinstance(directory, (str, Path)) or not str(directory).strip():
        raise AppError("NF-DLR-011", message="--dir 必须是非空目录路径", fix="给真实交付目录 --dir <目录>", path="$.dir")
    base = Path(directory).expanduser().resolve()
    if not base.is_dir():
        raise AppError("NF-DLR-008", message=f"交付目录不存在或不是目录: {base}", fix="给真实存在的交付文件目录 --dir <目录>；失败零写", path=str(base))
    try:
        entries = sorted((x for x in base.rglob("*") if x.is_file()), key=lambda x: x.relative_to(base).as_posix())
    except OSError as exc:
        raise AppError("NF-DLR-008", message=f"扫描交付目录失败: {base}: {exc}", fix="检查目录读权限", path=str(base)) from exc
    out: list[dict] = []
    for x in entries:
        rel = x.relative_to(base).as_posix()
        try:
            x.resolve().relative_to(base)
        except ValueError as exc:
            raise AppError("NF-DLR-008", message=f"交付目录内符号链接指向目录外: {rel}", fix="只把真实位于交付目录内的文件纳入交付", path=str(x)) from exc
        h = _hash_file(x)
        out.append({"path": rel, "digest": h["digest"], "bytes": h["bytes"]})
    if not out:
        raise AppError("NF-DLR-008", message=f"交付目录没有文件: {base}", fix="交付必须包含至少一个真实文件；空目录拒绝零写", path=str(base))
    return base, sorted(out, key=lambda f: f["path"])


def _collect_manifest_files(manifest: Any, base_dir: Any = None) -> tuple[Path, list[dict]]:
    if isinstance(manifest, dict) and set(manifest.keys()) == {"files"}:
        entries = manifest.get("files")
    elif isinstance(manifest, list):
        entries = manifest
    else:
        raise AppError("NF-DLR-011", message="交付清单必须是 files[] 数组或 {files: [...]} 对象", fix="--manifest 传 [{path,digest?,bytes?,role?}, ...] 或 @文件/-", path="$.manifest")
    if not isinstance(entries, list) or not entries:
        raise AppError("NF-DLR-008", message="交付清单 files[] 不能为空", fix="清单至少列一个真实交付文件；空清单拒绝零写", path="$.files")
    if base_dir is None or not str(base_dir).strip():
        raise AppError("NF-DLR-011", message="使用 --manifest 时必须给基准目录（文件路径 --manifest 默认同目录；@文件/-/内联须 --base-dir）", fix="补 --base-dir <交付文件目录>", path="$.base_dir")
    base = Path(base_dir).expanduser().resolve()
    if not base.is_dir():
        raise AppError("NF-DLR-008", message=f"交付基准目录不存在或不是目录: {base}", fix="给真实存在的 --base-dir <目录>；失败零写", path=str(base))
    seen: set[str] = set()
    out: list[dict] = []
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            raise AppError("NF-DLR-011", message=f"清单第 {i} 项必须是 object: {e!r}", fix="清单项形如 {path, role}（path 必需）", path=f"$.files[{i}]")
        unknown = set(e.keys()) - {"path", "digest", "bytes", "role"}
        if unknown:
            raise AppError("NF-DLR-011", message=f"清单第 {i} 项含未知字段: {sorted(unknown)}", fix="清单项只允许 path/digest/bytes/role", path=f"$.files[{i}]")
        if "path" not in e:
            raise AppError("NF-DLR-011", message=f"清单第 {i} 项缺 path", fix="每项必须有 path", path=f"$.files[{i}].path")
        rel = _norm_rel_path(e.get("path"))
        if rel in seen:
            raise AppError("NF-DLR-008", message=f"清单 path 重复: {rel}", fix="每个交付文件只列一次；重复拒绝零写", path=f"$.files[{i}].path")
        seen.add(rel)
        target = _safe_target(base, rel)
        if not target.is_file():
            raise AppError("NF-DLR-008", message=f"清单文件缺失: {rel}（基准目录 {base}）", fix="交付清单里的每个文件必须真实存在；缺失拒绝零写", path=f"$.files[{i}].path")
        h = _hash_file(target)
        if "digest" in e and e.get("digest") is not None:
            if not isinstance(e.get("digest"), str) or not HEX64_RE.fullmatch(e.get("digest")):
                raise AppError("NF-DLR-011", message=f"清单第 {i} 项 digest 必须是 64 位小写 hex", fix="digest 形如 sha256 的 64 位小写 hex；或省略由引擎现算", path=f"$.files[{i}].digest")
            if e.get("digest") != h["digest"]:
                raise AppError("NF-DLR-008", message=f"清单 digest 与真实文件不符: {rel} 声明={e.get('digest')} 实际={h['digest']}", fix="重新生成清单或恢复交付文件；digest 不符拒绝零写", path=f"$.files[{i}].digest", result={"path": rel, "expected_digest": e.get("digest"), "actual_digest": h["digest"], "receipt_written": False})
        if "bytes" in e and e.get("bytes") is not None:
            if type(e.get("bytes")) is not int or e.get("bytes") < 0:
                raise AppError("NF-DLR-011", message=f"清单第 {i} 项 bytes 必须是非负整数", fix="bytes 写真实字节数（或省略由引擎现算）", path=f"$.files[{i}].bytes")
            if e.get("bytes") != h["bytes"]:
                raise AppError("NF-DLR-008", message=f"清单 bytes 与真实文件不符: {rel} 声明={e.get('bytes')} 实际={h['bytes']}", fix="重新生成清单或恢复交付文件；bytes 不符拒绝零写", path=f"$.files[{i}].bytes", result={"path": rel, "expected_bytes": e.get("bytes"), "actual_bytes": h["bytes"], "receipt_written": False})
        item: dict[str, Any] = {"path": rel, "digest": h["digest"], "bytes": h["bytes"]}
        if "role" in e and e.get("role") is not None:
            if not isinstance(e.get("role"), str) or not e.get("role").strip():
                raise AppError("NF-DLR-011", message=f"清单第 {i} 项 role 必须是非空字符串", fix="role 写 primary/attachment 等非空标签或省略", path=f"$.files[{i}].role")
            item["role"] = e.get("role").strip()
        out.append(item)
    return base, sorted(out, key=lambda f: f["path"])


def _verify_files(root: Path, receipt: dict, base_dir: Any = None) -> dict:
    """按回执 files[] 重新计算实际文件 sha256/bytes；缺文件/被改 → mismatches。base_dir 可覆盖 source_root。"""
    raw_base = base_dir if base_dir is not None else receipt.get("source_root")
    result: dict[str, Any] = {"ok": True, "base": None, "checked": 0, "total": 0, "mismatches": []}
    files = receipt.get("files") if isinstance(receipt.get("files"), list) else []
    result["total"] = len(files)
    try:
        base = Path(str(raw_base)).expanduser().resolve()
    except (OSError, RuntimeError) as exc:
        result["ok"] = False
        result["mismatches"].append({"path": "$", "reason": "base_dir_invalid", "message": str(exc)})
        return result
    result["base"] = str(base)
    if not base.is_dir():
        result["ok"] = False
        result["mismatches"].append({"path": "$", "reason": "base_dir_missing", "message": f"交付文件目录不存在: {base}"})
        return result
    for f in files:
        if not isinstance(f, dict):
            continue
        rel = f.get("path")
        try:
            norm = _norm_rel_path(rel)
            target = _safe_target(base, norm)
        except AppError as exc:
            result["mismatches"].append({"path": rel, "reason": "unsafe_path", "message": exc.message})
            continue
        if not target.is_file():
            result["mismatches"].append({"path": norm, "reason": "missing", "expected_digest": f.get("digest"), "expected_bytes": f.get("bytes")})
            continue
        try:
            data = target.read_bytes()
        except OSError as exc:
            result["mismatches"].append({"path": norm, "reason": "unreadable", "message": str(exc)})
            continue
        actual = {"digest": sha256_hex(data), "bytes": len(data)}
        if actual["digest"] != f.get("digest"):
            result["mismatches"].append({"path": norm, "reason": "digest_mismatch", "expected_digest": f.get("digest"), "actual_digest": actual["digest"], "expected_bytes": f.get("bytes"), "actual_bytes": actual["bytes"]})
        elif actual["bytes"] != f.get("bytes"):
            result["mismatches"].append({"path": norm, "reason": "bytes_mismatch", "expected_digest": f.get("digest"), "actual_digest": actual["digest"], "expected_bytes": f.get("bytes"), "actual_bytes": actual["bytes"]})
        else:
            result["checked"] += 1
    result["ok"] = not result["mismatches"]
    return result


# --------------------------------------------------------------------------- diff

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
    return f"{base}[{json.dumps(key, ensure_ascii=False)}]"


def _diff_values(old: Any, new: Any, path: str, out: list[dict]) -> None:
    if _json_equal(old, new):
        return
    if isinstance(old, dict) and isinstance(new, dict):
        for k in sorted(set(old.keys()) | set(new.keys())):
            pk = _path_key(path, k)
            if k not in old:
                out.append({"path": pk, "kind": "added", "old": None, "new": copy.deepcopy(new[k])})
            elif k not in new:
                out.append({"path": pk, "kind": "removed", "old": copy.deepcopy(old[k]), "new": None})
            else:
                _diff_values(old[k], new[k], pk, out)
    elif isinstance(old, list) and isinstance(new, list):
        for i in range(max(len(old), len(new))):
            pk = f"{path}[{i}]"
            if i >= len(old):
                out.append({"path": pk, "kind": "added", "old": None, "new": copy.deepcopy(new[i])})
            elif i >= len(new):
                out.append({"path": pk, "kind": "removed", "old": copy.deepcopy(old[i]), "new": None})
            else:
                _diff_values(old[i], new[i], pk, out)
    else:
        out.append({"path": path, "kind": "changed", "old": copy.deepcopy(old), "new": copy.deepcopy(new)})


def _diff_documents(old_order: dict, new_order: dict) -> list[dict]:
    out: list[dict] = []
    for f in sorted(set(old_order.keys()) | set(new_order.keys())):
        path = _path_key("$", f)
        if f not in old_order:
            out.append({"path": path, "field": f, "kind": "added", "old": None, "new": copy.deepcopy(new_order[f])})
        elif f not in new_order:
            out.append({"path": path, "field": f, "kind": "removed", "old": copy.deepcopy(old_order[f]), "new": None})
        else:
            before = len(out)
            _diff_values(old_order[f], new_order[f], path, out)
            for d in out[before:]:
                d["field"] = f
    return out


# --------------------------------------------------------------------------- principal / gate

def build_principal(by: Any, name: Any = None, role: Any = None) -> tuple[dict | None, str | None]:
    if not isinstance(by, str) or not by.strip():
        return None, "缺具名人类 --by（如 human:alice / user:alice；省略 --name 时取 id 冒号后的名字）"
    pid = by.strip()
    low = pid.lower()
    if any(low.startswith(x) for x in _NON_HUMAN_PREFIXES):
        return None, f"--by={pid!r} 是机器/AI 身份；交付/重发只接受具名人类 principal（kind=human）"
    short = pid.split(":", 1)[1].strip() if ":" in pid else pid
    if not short:
        return None, f"--by={pid!r} 缺少可读人名部分"
    nm = (str(name).strip() if name is not None else "") or short
    principal: dict[str, Any] = {"id": pid, "kind": "human", "name": nm}
    if role is not None and str(role).strip():
        principal["role"] = str(role).strip()
    return principal, None


def _clean_at(at: Any) -> str | None:
    if at is None:
        return now_iso()
    if not isinstance(at, str) or not at.strip():
        return None
    return at.strip()


def _clean_opt(v: Any, what: str, maxlen: int) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str):
        raise AppError("NF-DLR-006", message=f"{what} 必须是字符串", fix=f"省略 {what} 或给非空字符串", path=f"$.{what}")
    s = v.strip()
    if not s:
        return None
    if len(s) > maxlen:
        raise AppError("NF-DLR-006", message=f"{what} 过长（>{maxlen} 字符）", fix=f"缩短 {what}", path=f"$.{what}")
    return s


def _gate(reason: Any, by: Any, by_name: Any, role: Any, at: Any, confirm: bool, what: str) -> tuple[dict, str, str]:
    """confirm + 非空 reason + 具名人类 by + 合法 at；失败 006 exit 3（调用方在写盘前调用）。"""
    if not confirm:
        raise AppError("NF-DLR-006", message=f"delivery-receipt {what} 必须显式 --confirm",
                       fix="加 --confirm、非空 --reason、具名人类 --by（如 human:alice）；失败零写", path="$.confirm",
                       result={"receipt_written": False, "order_written": False, "files_written": False})
    if not _nonblank(reason):
        raise AppError("NF-DLR-006", message=f"delivery-receipt {what} 必须给非空 --reason",
                       fix="补 --reason '交付/重发原因'；失败零写", path="$.reason",
                       result={"receipt_written": False, "order_written": False, "files_written": False})
    principal, perr = build_principal(by, by_name, role)
    if principal is None:
        raise AppError("NF-DLR-006", message=f"delivery-receipt {what} 需要具名人类 --by：{perr}",
                       fix="传 --by human:alice [--name Alice] [--role owner]；机器身份拒绝；失败零写", path="$.delivered_by",
                       result={"receipt_written": False, "order_written": False, "files_written": False})
    ts = _clean_at(at)
    if ts is None:
        raise AppError("NF-DLR-006", message="--at 必须是非空 ISO8601 字符串", fix="省略 --at 或给非空 ISO8601 时间", path="$.at",
                       result={"receipt_written": False, "order_written": False, "files_written": False})
    reason_clean = reason.strip()
    if len(reason_clean) > 4000:
        raise AppError("NF-DLR-006", message="--reason 过长（>4000 字符）", fix="缩短 --reason", path="$.reason")
    return principal, ts, reason_clean


# --------------------------------------------------------------------------- create receipt

def _creation_id(rec: dict) -> str:
    body = {k: rec.get(k) for k in ("seq", "order_id", "order_digest", "order_revision", "order_state_at_delivery",
                                     "files_digest", "delivered_at", "delivered_by", "reason", "receiver", "note",
                                     "redelivery_of", "source_root")}
    return "dr_" + digest(body)[:16]


def _validate_receipt_id(receipt_id: Any, flag: str = "--id") -> None:
    if not isinstance(receipt_id, str) or not RECEIPT_ID_RE.fullmatch(receipt_id):
        raise AppError("NF-DLR-011", message=f"{flag} 回执 id 不合法: {receipt_id!r}", fix="给 dr_...（^dr_[a-z0-9][a-z0-9-]{1,62}$）或省略自动生成 dr_<16hex>", path="$.id")


def _next_seq(records: list[dict]) -> int:
    return max((r.get("seq") for r in records if isinstance(r.get("seq"), int)), default=0) + 1


def deliver_receipt(root: Path, order_id: Any, *, directory: Any = None, manifest: Any = None, base_dir: Any = None,
                    reason: Any = "", by: Any = None, by_name: Any = None, role: Any = None,
                    receiver: Any = None, note: Any = None, at: Any = None, confirm: bool = False,
                    receipt_id: Any = None) -> dict:
    root = Path(root)
    # ---- 一切可失败校验先于任何写盘/建目录。
    principal, ts, reason_clean = _gate(reason, by, by_name, role, at, confirm, "deliver")
    if receipt_id is not None:
        _validate_receipt_id(receipt_id)
    receiver_clean = _clean_opt(receiver, "receiver", 500)
    note_clean = _clean_opt(note, "note", 4000)
    if directory is not None and manifest is not None:
        raise AppError("NF-DLR-011", message="--dir 与 --manifest 只能给一个", fix="用真实目录 --dir <目录> 或清单 --manifest <JSON|@file|-> 二选一", path="$.dir")
    if directory is None and manifest is None:
        raise AppError("NF-DLR-011", message="delivery-receipt deliver 需要 --dir <真实交付目录> 或 --manifest <清单>", fix="给 --dir（递归计算真实文件 sha256/bytes）或 --manifest（含 path[,digest,bytes,role]）+ --base-dir", path="$.dir")
    doc, odigest, opath = _load_order(root, order_id)
    state = doc.get("state")
    rev = doc.get("revision")
    if state not in ELIGIBLE_STATES:
        raise AppError("NF-DLR-005", message=f"生产单 {order_id} state={state!r} 不可交付：只允许 {list(ELIGIBLE_STATES)}（已审 released / 已交付关闭 closed）；draft/archived 拒绝",
                       fix="先走既有 nf order release / close 生命周期到 released|closed 再交付；draft 内容请继续编辑或派生", path="$.order_id",
                       result={"order_id": order_id, "state": state, "eligible_states": list(ELIGIBLE_STATES), "receipt_written": False})
    if type(rev) is not int or rev < 1:
        raise AppError("NF-DLR-005", message=f"生产单 {order_id} revision 非法: {rev!r}", fix="先按 nf order check 修复该单", path="$.order_revision")
    if directory is not None:
        base, files = _collect_dir_files(directory)
    else:
        base, files = _collect_manifest_files(manifest, base_dir)
    files = sorted(files, key=lambda f: f["path"])
    files_digest = digest(files)
    existing, _existing_files = _load_order_receipts(root, order_id)
    seq = _next_seq(existing)
    rec: dict[str, Any] = {
        "schema": RECORD_SCHEMA, "id": receipt_id or "dr_pending", "seq": seq, "order_id": order_id,
        "order_digest": odigest, "order_revision": rev, "order_state_at_delivery": state,
        "order_snapshot": copy.deepcopy(doc), "files": copy.deepcopy(files), "files_digest": files_digest,
        "source_root": str(base), "delivered_at": ts, "delivered_by": principal, "reason": reason_clean,
        "receiver": receiver_clean, "note": note_clean, "redelivery_of": None,
    }
    if not receipt_id:
        rec["id"] = _creation_id(rec)
    rec["receipt_digest"] = record_digest(rec)
    issues = validate_record(rec)
    if issues:
        raise _error_from_issues(issues)
    dest = receipt_path(root, order_id, rec["id"])
    if dest.exists():
        raise AppError("NF-DLR-007", message=f"回执 id 已存在: {rec['id']}（order={order_id}）", fix="不覆盖已有回执；换 --id 或省略自动生成；本次零写", path="$.id",
                       result={"receipt_written": False})
    with _write_lock(order_dir(root, order_id) / ".write.lock"):
        existing2, _ = _load_order_receipts(root, order_id)
        if _next_seq(existing2) != seq:
            raise AppError("NF-DLR-007", message=f"生产单 {order_id} 在写入前新增了回执（seq 冲突）；本次零写，请重新执行 deliver", fix="重新交付以取得新 seq", path="$.seq",
                           result={"receipt_written": False})
        doc2, odigest2, opath2 = _load_order(root, order_id)
        if odigest2 != odigest or doc2.get("state") not in ELIGIBLE_STATES:
            raise AppError("NF-DLR-007", message=f"生产单 {order_id} 在交付写入前发生变化；本次零写，请重新执行 deliver", fix="重新交付以绑定最新版本", path="$.order_digest",
                           result={"receipt_written": False})
        fc = _verify_files(root, rec)
        if not fc["ok"]:
            raise AppError("NF-DLR-007", message=f"交付文件在计算摘要后发生变化；本次零写: {fc['mismatches'][:1]}", fix="文件稳定后重新执行 deliver", path="$.files",
                           result={"receipt_written": False, "files_check": fc})
        if dest.exists():
            raise AppError("NF-DLR-007", message=f"回执 id 已存在: {rec['id']}", fix="换 --id 或省略自动生成；本次零写", path="$.id")
        write_json_atomic(dest, rec, canonical=True)
    return {"schema": ACTION_SCHEMA, "action": "delivered", "receipt": rec, "receipt_id": rec["id"], "seq": seq,
            "receipt_digest": rec["receipt_digest"], "order_id": order_id, "order_digest": odigest, "order_revision": rev,
            "order_state_at_delivery": state, "files": rec["files"], "files_digest": files_digest, "files_count": len(files),
            "total_bytes": sum(f["bytes"] for f in files), "delivered_at": ts, "delivered_by": principal,
            "redelivery_of": None, "path": str(dest), "order_path": str(opath), "order_written": False,
            "receipt_written": True, "files_written": False, "source_root": str(base)}


def redeliver_receipt(root: Path, receipt_id: Any, *, reason: Any = "", by: Any = None, by_name: Any = None,
                      role: Any = None, receiver: Any = None, note: Any = None, at: Any = None,
                      confirm: bool = False, new_receipt_id: Any = None) -> dict:
    root = Path(root)
    principal, ts, reason_clean = _gate(reason, by, by_name, role, at, confirm, "redeliver")
    if not isinstance(receipt_id, str) or not RECEIPT_ID_RE.fullmatch(receipt_id):
        raise AppError("NF-DLR-011", message=f"回执 id 不合法: {receipt_id!r}", fix="给已有 dr_... 回执 id（见 nf delivery-receipt list）", path="$.receipt_id")
    if new_receipt_id is not None:
        _validate_receipt_id(new_receipt_id)
        if new_receipt_id == receipt_id:
            raise AppError("NF-DLR-007", message=f"重发的新回执 id 不能与旧回执相同: {new_receipt_id}", fix="不覆盖旧回执；省略 --id 自动生成新的 dr_...；本次零写", path="$.id", result={"receipt_written": False})
    receiver_clean = _clean_opt(receiver, "receiver", 500)
    note_clean = _clean_opt(note, "note", 4000)
    src_path = _find_receipt_path(root, receipt_id)
    if src_path is None:
        raise AppError("NF-DLR-002", message=f"交付回执不存在: {receipt_id}", fix="用 nf delivery-receipt list 查看已有 dr_... 回执", path="$.receipt_id")
    src = _read_receipt_file(src_path)
    order_id = src["order_id"]
    existing, _ = _load_order_receipts(root, order_id)
    by_id = {r["id"]: r for r in existing}
    if receipt_id not in by_id:
        raise AppError("NF-DLR-002", message=f"交付回执 {receipt_id} 不在订单 {order_id} 的回执链中", fix="用 nf delivery-receipt list --order 查看", path="$.receipt_id")
    # 重发前校验交付文件仍与旧回执一致（不改内容）：缺失/被改拒绝零写。
    fc = _verify_files(root, src)
    if not fc["ok"]:
        raise AppError("NF-DLR-008", message=f"重发拒绝：交付文件已与回执 {receipt_id} 的摘要不符（缺失/被改）: {fc['mismatches'][:1]}",
                       fix="恢复原始交付文件到回执摘要（或从旧回执重新核对）；本次零写，不改旧回执/文件/订单", path="$.files",
                       result={"receipt_written": False, "files_check": fc, "old_receipt_unchanged": True})
    seq = _next_seq(existing)
    rec: dict[str, Any] = {
        "schema": RECORD_SCHEMA, "id": new_receipt_id or "dr_pending", "seq": seq,
        "order_id": order_id, "order_digest": src["order_digest"], "order_revision": src["order_revision"],
        "order_state_at_delivery": src["order_state_at_delivery"], "order_snapshot": copy.deepcopy(src["order_snapshot"]),
        "files": copy.deepcopy(src["files"]), "files_digest": src["files_digest"], "source_root": src["source_root"],
        "delivered_at": ts, "delivered_by": principal, "reason": reason_clean,
        "receiver": receiver_clean if receiver_clean is not None else src.get("receiver"),
        "note": note_clean, "redelivery_of": receipt_id,
    }
    if not new_receipt_id:
        rec["id"] = _creation_id(rec)
    rec["receipt_digest"] = record_digest(rec)
    issues = validate_record(rec)
    if issues:
        raise _error_from_issues(issues)
    dest = receipt_path(root, order_id, rec["id"])
    if dest.exists():
        raise AppError("NF-DLR-007", message=f"回执 id 已存在: {rec['id']}", fix="不覆盖已有回执；换 --id 或省略自动生成；本次零写", path="$.id",
                       result={"receipt_written": False})
    with _write_lock(order_dir(root, order_id) / ".write.lock"):
        src_path2 = _find_receipt_path(root, receipt_id)
        if src_path2 is None or src_path2 != src_path:
            raise AppError("NF-DLR-007", message=f"回执 {receipt_id} 在重发写入前发生变化；本次零写", fix="重新执行 redeliver", path="$.receipt_id")
        src2 = _read_receipt_file(src_path2)
        existing2, _ = _load_order_receipts(root, order_id)
        if _next_seq(existing2) != seq:
            raise AppError("NF-DLR-007", message=f"生产单 {order_id} 在写入前新增了回执（seq 冲突）；本次零写，请重新执行 redeliver", fix="重新重发以取得新 seq", path="$.seq")
        if src2.get("receipt_digest") != src.get("receipt_digest") or src2.get("files_digest") != src.get("files_digest"):
            raise AppError("NF-DLR-007", message=f"回执 {receipt_id} 在重发写入前发生变化；本次零写", fix="重新执行 redeliver", path="$.receipt_id")
        fc2 = _verify_files(root, rec)
        if not fc2["ok"]:
            raise AppError("NF-DLR-008", message="重发写入前交付文件已与回执摘要不符；本次零写", fix="恢复文件后重新 redeliver", path="$.files",
                           result={"receipt_written": False, "files_check": fc2})
        if dest.exists():
            raise AppError("NF-DLR-007", message=f"回执 id 已存在: {rec['id']}", fix="换 --id 或省略自动生成；本次零写", path="$.id")
        write_json_atomic(dest, rec, canonical=True)
    return {"schema": ACTION_SCHEMA, "action": "redelivered", "receipt": rec, "receipt_id": rec["id"], "seq": seq,
            "receipt_digest": rec["receipt_digest"], "order_id": order_id, "order_digest": rec["order_digest"],
            "order_revision": rec["order_revision"], "order_state_at_delivery": rec["order_state_at_delivery"],
            "files": rec["files"], "files_digest": rec["files_digest"], "files_count": len(rec["files"]),
            "total_bytes": sum(f["bytes"] for f in rec["files"]), "delivered_at": ts, "delivered_by": principal,
            "redelivery_of": receipt_id, "redelivered_from": receipt_id, "source_receipt_digest": src["receipt_digest"],
            "path": str(dest), "old_receipt_path": str(src_path), "order_written": False, "files_written": False,
            "old_receipt_written": False, "receipt_written": True, "source_root": rec["source_root"]}


# --------------------------------------------------------------------------- order binding checks

def _state_forward(old: Any, new: Any) -> bool:
    if old == new:
        return True
    return new in _STATE_FORWARD.get(str(old), ())


def _order_binding_checks(root: Path, receipt: dict) -> dict:
    """校验当前 orders/<order_id>.json 与回执绑定：exact / lifecycle-or-runtime drift / advanced / tamper。"""
    order_id = receipt.get("order_id")
    path = Path(root) / "orders" / f"{order_id}.json"
    out: dict[str, Any] = {"order_id": order_id, "order_path": str(path), "order_exists": path.is_file(),
                           "order_valid": False, "current_digest": None, "current_revision": None, "current_state": None,
                           "order_matches_binding": False, "order_drift_kind": None, "order_advanced": False,
                           "order_tampered": False, "issues": []}
    issues: list[dict] = out["issues"]

    def bad(message: str, path_: str = "$.order", fix: str = "") -> None:
        issues.append(_issue("NF-DLR-009", path_, message, fix or "订单当前文件被改/与回执绑定不符；从可信订单备份恢复，或按合法生命周期（order revise/edit/release/close/archive）推进；不要手工改写订单"))

    if not path.is_file():
        bad(f"回执绑定的生产单当前不存在: {path}", "$.order_id")
        out["ok"] = False
        return out
    try:
        doc = read_json(path)
    except AppError as exc:
        bad(f"生产单当前不是合法 JSON: {exc.message}")
        out["ok"] = False
        return out
    if not isinstance(doc, dict):
        bad("生产单顶层不是 JSON object")
        out["ok"] = False
        return out
    out["current_revision"] = doc.get("revision")
    out["current_state"] = doc.get("state")
    try:
        cur_digest = digest(doc)
    except CanonicalError as exc:
        bad(f"生产单当前不可 canonical: {exc}")
        out["ok"] = False
        return out
    out["current_digest"] = cur_digest
    if doc.get("id") != order_id:
        bad(f"生产单文件名与 id 不符: {path.name} vs {doc.get('id')!r}")
    try:
        chk = core.call_ok("order-check", {"order": doc})
        if not chk.get("valid"):
            issue = (chk.get("issues") or [{}])[0]
            bad(f"生产单当前未通过 nf-production-order/1 校验: {issue.get('message', '未知 issue')}", str(issue.get("path") or "$.order"))
        else:
            out["order_valid"] = True
    except AppError as exc:
        bad(f"生产单当前未通过 nf-production-order/1 校验: {exc.message}")
    if cur_digest == receipt.get("order_digest"):
        out["order_matches_binding"] = True
        out["order_valid"] = out["order_valid"] and not issues
        out["ok"] = not issues
        return out
    snap = receipt.get("order_snapshot") if isinstance(receipt.get("order_snapshot"), dict) else {}
    snap_rev = receipt.get("order_revision")
    cur_rev = doc.get("revision")
    if cur_rev == snap_rev:
        diffs = _diff_documents(snap, doc)
        bad_fields = [d for d in diffs if d.get("field") not in ALLOWED_DRIFT_FIELDS]
        forward = _state_forward(snap.get("state"), doc.get("state"))
        if bad_fields or not forward:
            out["order_tampered"] = True
            paths = ", ".join(f"{d.get('path')}({d.get('kind')})" for d in bad_fields[:6]) or "state 回退"
            bad(f"生产单 {order_id} 在同一 revision={snap_rev} 内被改写（非生命周期/执行字段变化：{paths}）；回执绑定 digest={receipt.get('order_digest')} 当前={cur_digest}")
        else:
            out["order_drift_kind"] = "runtime" if any(d.get("field") in ("runs", "last_error") for d in diffs) else "lifecycle"
    elif type(cur_rev) is int and type(snap_rev) is int and cur_rev > snap_rev:
        out["order_advanced"] = True
        out["order_drift_kind"] = "advanced"
        rp = Path(root) / "orders" / "revisions" / str(order_id) / f"r{snap_rev}.json"
        if rp.is_file():
            try:
                old = read_json(rp)
                if not isinstance(old, dict) or digest(old) != receipt.get("order_digest"):
                    out["order_tampered"] = True
                    bad(f"历史 revision 快照被改: {rp} 与回执 order_digest 不符", "$.order_digest", "恢复 orders/revisions/<order_id>/r<rev>.json 为交付时的订单版本（digest 必须等于回执 order_digest）")
            except (AppError, CanonicalError) as exc:
                out["order_tampered"] = True
                bad(f"历史 revision 快照不可读/不可 canonical: {rp}: {exc}")
    else:
        out["order_tampered"] = True
        bad(f"生产单 {order_id} 当前 revision={cur_rev!r} 落后于回执 revision={snap_rev!r}（或非法），且 digest 不同：无法用合法生命周期解释")
    out["order_valid"] = out["order_valid"] and not issues
    out["ok"] = not issues
    return out


# --------------------------------------------------------------------------- status

def _parse_ts(s: Any) -> float:
    if not isinstance(s, str) or not s.strip():
        return 0.0
    try:
        dt = datetime.datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.timestamp()
    except (ValueError, OverflowError, OSError):
        return 0.0


def _latest_receipt(records: list[dict]) -> dict | None:
    """同订单内取最大 seq；跨主线多个订单时取各自最新回执里 delivered_at 最新者（tie: seq,id）。"""
    per_order: dict[str, dict] = {}
    for r in records:
        oid = str(r.get("order_id"))
        cur = per_order.get(oid)
        key = (r.get("seq") if isinstance(r.get("seq"), int) else -1, str(r.get("id")))
        cur_key = (cur.get("seq") if isinstance(cur.get("seq"), int) else -1, str(cur.get("id"))) if cur is not None else None
        if cur is None or key > cur_key:
            per_order[oid] = r
    if not per_order:
        return None
    return max(per_order.values(), key=lambda r: (_parse_ts(r.get("delivered_at")), r.get("seq") if isinstance(r.get("seq"), int) else -1, str(r.get("id"))))


def _receipt_brief(rec: dict) -> dict:
    return {"id": rec["id"], "seq": rec["seq"], "order_id": rec["order_id"], "order_digest": rec["order_digest"],
            "order_revision": rec["order_revision"], "order_state_at_delivery": rec["order_state_at_delivery"],
            "delivered_at": rec["delivered_at"], "delivered_by": rec["delivered_by"], "files_digest": rec["files_digest"],
            "files_count": len(rec["files"]), "redelivery_of": rec["redelivery_of"]}


def delivery_status(root: Path, order_id: Any) -> dict:
    root = Path(root)
    if not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id):
        raise AppError("NF-DLR-004", message=f"生产单 id 不合法: {order_id!r}", fix="给现有 po_... 生产单 id（nf order list）", path="$.order_id")
    current_id, lineage_ids, branch_adopted, ctx = _resolve_current_and_lineage(root, order_id)
    all_recs: list[dict] = []
    for oid in lineage_ids:
        recs, _files = _load_order_receipts(root, oid)
        all_recs.extend(recs)
    doc, cur_digest, opath = _load_order(root, current_id)
    rev = doc.get("revision")
    state = doc.get("state")
    base: dict[str, Any] = {
        "schema": STATUS_SCHEMA, "order_id": order_id, "current_order_id": current_id,
        "current_order_digest": cur_digest, "current_order_revision": rev, "current_order_state": state,
        "branch_adopted": bool(branch_adopted), "latest_receipt": None, "state": "not_delivered",
        "up_to_date": False, "stale": False, "changes": [], "changes_count": 0, "explain": "",
    }
    latest = _latest_receipt(all_recs)
    if latest is None:
        base["explain"] = (f"生产单 {order_id}（当前稿 {current_id} revision={rev} digest={cur_digest}）还没有交付回执："
                           "not_delivered，不把未交付稿当已交付；用 nf delivery-receipt deliver 交付")
    else:
        base["latest_receipt"] = _receipt_brief(latest)
        if latest["order_digest"] == cur_digest:
            base["state"] = "up_to_date"
            base["up_to_date"] = True
            base["explain"] = (f"当前稿（订单 {current_id} revision={rev} digest={cur_digest}）已由最新回执 {latest['id']}（seq {latest['seq']}，"
                               f"{latest['delivered_at']} by {latest['delivered_by']['name']}）交付：up_to_date")
        else:
            base["state"] = "stale"
            base["stale"] = True
            changes = _diff_documents(latest["order_snapshot"], doc)
            base["changes"] = changes
            base["changes_count"] = len(changes)
            old_rev = latest["order_revision"]
            base["explain"] = (f"最新交付回执 {latest['id']}（seq {latest['seq']}）绑定订单 {latest['order_id']} revision={old_rev} digest={latest['order_digest']}；"
                               f"当前稿 {current_id} revision={rev} digest={cur_digest} 已变化：{len(changes)} 处字段差异（changes[] 从交付版 → 当前稿）——stale，请审阅后重新交付")
    issues = validate_status(base)
    if issues:
        raise _error_from_issues(issues)
    return base


# --------------------------------------------------------------------------- summaries / show / list

def _summary(rec: dict, path: Path | None = None) -> dict:
    out = {"receipt_id": rec["id"], "id": rec["id"], "seq": rec["seq"], "order_id": rec["order_id"],
           "order_digest": rec["order_digest"], "order_revision": rec["order_revision"],
           "order_state_at_delivery": rec["order_state_at_delivery"], "files_count": len(rec["files"]),
           "files_digest": rec["files_digest"], "total_bytes": sum(f["bytes"] for f in rec["files"]),
           "source_root": rec["source_root"], "delivered_at": rec["delivered_at"], "delivered_by": rec["delivered_by"],
           "reason": rec["reason"], "receiver": rec["receiver"], "note": rec["note"],
           "redelivery_of": rec["redelivery_of"], "receipt_digest": rec["receipt_digest"]}
    if path is not None:
        out["path"] = str(path)
    return out


def show_receipt(root: Path, ref: Any, *, base_dir: Any = None) -> dict:
    root = Path(root)
    if not isinstance(ref, str) or not (RECEIPT_ID_RE.fullmatch(ref) or ORDER_ID_RE.fullmatch(ref)):
        raise AppError("NF-DLR-011", message=f"引用不合法: {ref!r}", fix="给 dr_... 回执 id 或 po_... 订单 id", path="$.ref")
    if RECEIPT_ID_RE.fullmatch(ref):
        path = _find_receipt_path(root, ref)
        if path is None:
            raise AppError("NF-DLR-002", message=f"交付回执不存在: {ref}", fix="用 nf delivery-receipt list 查看已有 dr_... 回执", path="$.ref")
        rec = _read_receipt_file(path)
        order_id = rec["order_id"]
        recs, files = _load_order_receipts(root, order_id)
        ids = [r["id"] for r in recs]
        idx = ids.index(rec["id"])
        files_check = _verify_files(root, rec, base_dir)
        order_check = _order_binding_checks(root, rec)
        checks = {"receipt_digest": True, "files_digest": True, "order_snapshot_matches_order_digest": True,
                  "chain": True, "files": files_check["ok"], "order_binding": bool(order_check.get("ok"))}
        verified = all(bool(v) for v in checks.values())
        return {"schema": SHOW_SCHEMA, "receipt": rec, "receipt_id": rec["id"], "order_id": order_id, "seq": rec["seq"],
                "verified": verified, "checks": checks, "files_check": files_check, "order_check": order_check,
                "path": str(path), "previous_receipt_id": ids[idx - 1] if idx > 0 else None,
                "next_receipt_id": ids[idx + 1] if idx + 1 < len(ids) else None, "chain_length": len(recs),
                "order": {"order_id": order_id, "exists": Path(root).joinpath("orders", f"{order_id}.json").is_file(),
                          "current_digest": order_check.get("current_digest"), "current_revision": order_check.get("current_revision"),
                          "current_state": order_check.get("current_state")}}
    order_id = ref
    recs, files = _load_order_receipts(root, order_id)
    status = delivery_status(root, order_id)
    items = []
    for p, r in zip(files, recs):
        fc = _verify_files(root, r, base_dir)
        oc = _order_binding_checks(root, r)
        s = _summary(r, p)
        s["files_ok"] = fc["ok"]
        s["order_ok"] = bool(oc.get("ok"))
        items.append(s)
    verified = all(i["files_ok"] and i["order_ok"] for i in items)
    return {"schema": ORDER_SHOW_SCHEMA, "order_id": order_id, "total": len(recs),
            "latest_receipt_id": status["latest_receipt"]["id"] if status.get("latest_receipt") else None,
            "receipts": items, "status": status, "verified": verified,
            "files_all_ok": all(i["files_ok"] for i in items), "orders_tracked": sorted({r["order_id"] for r in recs})}


def list_receipts(root: Path, *, order_id: str | None = None) -> dict:
    root = Path(root)
    if order_id is not None and (not isinstance(order_id, str) or not ORDER_ID_RE.fullmatch(order_id)):
        raise AppError("NF-DLR-011", message=f"--order 必须是 po_... 生产单 id: {order_id!r}", fix="给 po_... 形式", path="$.order")
    paths = _receipt_files(root, order_id)
    valid: list[tuple[Path, dict]] = []
    invalid: list[dict] = []
    for p in paths:
        try:
            rec = _read_receipt_file(p)
        except AppError as exc:
            invalid.append({"kind": "receipt", "file": p.name, "receipt_id": p.stem, "order_id": p.parent.name,
                            "error": {"code": exc.code, "message": exc.message, "fix": exc.fix, "path": exc.path}})
            continue
        valid.append((p, rec))
    by_order: dict[str, list[tuple[Path, dict]]] = {}
    for p, r in valid:
        by_order.setdefault(r["order_id"], []).append((p, r))
    for oid in sorted(by_order):
        recs = sorted([r for _p, r in by_order[oid]], key=lambda r: (r["seq"], r["id"]))
        for issue in _chain_issues(recs):
            invalid.append({"kind": "chain", "order_id": oid,
                            "error": {"code": issue["code"], "message": issue["message"], "fix": issue["fix"], "path": issue["path"]}})
    summaries = [_summary(r, p) for p, r in valid]
    summaries.sort(key=lambda s: (s["order_id"], s["seq"], s["receipt_id"]))
    list_digest = digest({"receipts": [{k: s[k] for k in ("receipt_id", "order_id", "seq", "receipt_digest", "redelivery_of")} for s in summaries],
                          "invalid": [{"kind": i["kind"], "file": i.get("file"), "order_id": i.get("order_id"), "code": i["error"]["code"]} for i in invalid]})
    return {"schema": LIST_SCHEMA, "root": str(root), "filter": {"order_id": order_id}, "total": len(summaries),
            "valid_count": len(summaries), "invalid_count": len(invalid), "receipts": summaries,
            "invalid": invalid, "list_digest": list_digest}


# --------------------------------------------------------------------------- verify

def _add_issue(tag: dict, issue: dict) -> dict:
    out = dict(issue)
    if "receipt_id" not in out and tag.get("receipt_id") is not None:
        out["receipt_id"] = tag["receipt_id"]
    if "order_id" not in out and tag.get("order_id") is not None:
        out["order_id"] = tag["order_id"]
    return out


def verify_receipts(root: Path, ref: Any = None, *, base_dir: Any = None) -> dict:
    """校验回执链/文件/订单绑定。ref=None 全部；dr_...=该回执所在订单全部（含链）；po_...=该订单全部。"""
    root = Path(root)
    if ref is None:
        paths = _receipt_files(root)
    elif isinstance(ref, str) and RECEIPT_ID_RE.fullmatch(ref):
        pth = _find_receipt_path(root, ref)
        if pth is None:
            raise AppError("NF-DLR-002", message=f"交付回执不存在: {ref}", fix="用 nf delivery-receipt list 查看已有 dr_... 回执", path="$.ref")
        paths = _receipt_files(root, pth.parent.name)
    elif isinstance(ref, str) and ORDER_ID_RE.fullmatch(ref):
        paths = _receipt_files(root, ref)
        if not paths:
            raise AppError("NF-DLR-002", message=f"生产单 {ref} 还没有交付回执，无法 verify", fix="用 nf delivery-receipt status <po_...> 看 not_delivered；先 deliver", path="$.ref")
    else:
        raise AppError("NF-DLR-011", message=f"引用不合法: {ref!r}", fix="省略 ref 校验全部，或给 dr_... 回执 id / po_... 订单 id", path="$.ref")
    groups: dict[str, dict] = {}
    read_entries: list[dict] = []
    for pth in sorted(paths):
        oid_hint = pth.parent.name
        try:
            rec = _read_receipt_file(pth)
        except AppError as exc:
            issue = {"code": exc.code if exc.code in VALID_CODES else "NF-DLR-003", "path": exc.path or str(pth),
                     "message": exc.message, "fix": exc.fix or _FIX_DEFAULT, "receipt_id": pth.stem, "order_id": oid_hint}
            entry = {"receipt_id": pth.stem, "order_id": oid_hint, "seq": None, "path": str(pth), "verified": False,
                     "checks": {"receipt_digest": False, "files_digest": False, "order_snapshot_matches_order_digest": False,
                                "chain": False, "files": False, "order_binding": False},
                     "files_check": None, "order_check": None, "issues": [issue]}
            read_entries.append(entry)
            continue
        oid = rec["order_id"]
        grp = groups.setdefault(oid, {"records": [], "files": []})
        grp["records"].append(rec)
        grp["files"].append(pth)
    global_issues: list[dict] = [dict(i) for e in read_entries for i in e["issues"]]
    entries: list[dict] = list(read_entries)
    for oid in sorted(groups):
        grp = groups[oid]
        recs = sorted(grp["records"], key=lambda r: (r["seq"], r["id"]))
        chain_issues = _chain_issues(recs)
        for ci in chain_issues:
            global_issues.append(_add_issue({"order_id": oid}, ci))
        chain_ok = not chain_issues
        for rec in recs:
            rid = rec["id"]
            fc = _verify_files(root, rec, base_dir)
            oc = _order_binding_checks(root, rec)
            e_issues: list[dict] = []
            for m in fc.get("mismatches", []):
                msg = (f"交付文件与回执 {rid} 不符: path={m.get('path')} reason={m.get('reason')}"
                       + (f" 声明 digest={m.get('expected_digest')} 实际={m.get('actual_digest')}" if m.get("expected_digest") is not None and m.get("actual_digest") is not None else ""))
                e_issues.append(_issue("NF-DLR-008", f"$.files[{m.get('path')}]", msg,
                                       "恢复被改/缺失的交付文件为回执 files[].digest/bytes 所述内容，或重新交付新版本（旧回执保留排查）；不要手改回执"))
            e_issues.extend([dict(i) for i in (oc.get("issues") or [])])
            for ci in chain_issues:
                e_issues.append(dict(ci))
            for ei in e_issues:
                ei.setdefault("receipt_id", rid)
                ei.setdefault("order_id", oid)
            global_issues.extend(e_issues)
            checks = {"receipt_digest": True, "files_digest": True, "order_snapshot_matches_order_digest": True,
                      "chain": chain_ok, "files": bool(fc["ok"]), "order_binding": bool(oc.get("ok"))}
            entry = {"receipt_id": rid, "order_id": oid, "seq": rec["seq"], "path": str(Path(root) / "delivery-receipts" / oid / f"{rid}.json"),
                     "verified": all(bool(v) for v in checks.values()), "checks": checks,
                     "files_check": fc, "order_check": oc, "issues": e_issues}
            entries.append(entry)
    entries.sort(key=lambda e: (str(e.get("order_id")), e.get("seq") if isinstance(e.get("seq"), int) else -1, str(e.get("receipt_id"))))
    uniq: list[dict] = []
    seen_keys: set[str] = set()
    for gi in global_issues:
        key = json.dumps({k: gi.get(k) for k in ("code", "path", "message", "receipt_id", "order_id")}, ensure_ascii=False, sort_keys=True)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        uniq.append(gi)
    valid_count = sum(1 for e in entries if e["verified"])
    report: dict[str, Any] = {"schema": VERIFY_SCHEMA, "ref": ref, "verified": len(uniq) == 0 and valid_count == len(entries),
                              "total": len(entries), "valid_count": valid_count, "invalid_count": len(entries) - valid_count,
                              "receipts": entries, "issues": uniq, "base_dir_override": str(base_dir) if base_dir is not None else None,
                              "scanned_receipts": len(paths)}
    if not report["verified"]:
        first = uniq[0] if uniq else _issue("NF-DLR-003", "$", "交付回执校验失败")
        code = first.get("code") if first.get("code") in VALID_CODES else "NF-DLR-003"
        raise AppError(code, message=f"{first.get('message', '交付回执校验失败')}（共 {len(uniq)} 条 issue；total={len(entries)} invalid={report['invalid_count']}）",
                       fix=first.get("fix") or _FIX_DEFAULT, path=first.get("path"), result=report)
    return report
