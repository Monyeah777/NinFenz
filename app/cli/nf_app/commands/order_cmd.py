"""V6-01 跨域生产单：文件 store（原子写 + 锁 + revision 冲突）+ nf-production-order/1 命令行。

store：<data_root>/orders/<po_id>.json（canonical JSON）；锁：<po_id>.lock（O_EXCL 独占）。
data_root：--root > NFSTUDIO_HOME > %LOCALAPPDATA%/NFStudio > $XDG_DATA_HOME/nfstudio > ~/.local/share/nfstudio。
命令：new / show / list / edit / release / revise / close / archive。核心只管纯变换，store 与锁在本层。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import secrets
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import unquote

from .. import core
from ..canonical import canonical_bytes
from ..errors import AppError
from ..file_lock import FileLock, LockError, LockTimeout, _pid_alive
from ..io_utils import ensure_dir, read_json, write_bytes_atomic, write_json_atomic
from .common import Outcome, now_iso

_ID_RE = re.compile(r"^po_[a-z0-9][a-z0-9-]{1,62}$")
_STATES = ("draft", "released", "closed", "archived")
_CONTRACT_RE = re.compile(r"^nf\.[a-z0-9][a-z0-9._-]*@[1-9][0-9]*$")


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = (os.environ.get("NFSTUDIO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        return (Path(local) / "NFStudio").resolve()
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _orders_dir(root: Path) -> Path:
    return root / "orders"


def _at(args) -> str:
    return getattr(args, "at", None) or now_iso()


def _actor(args) -> str:
    return getattr(args, "actor", None) or "user"


def _check_id(order_id: str) -> None:
    if not isinstance(order_id, str) or not _ID_RE.fullmatch(order_id):
        raise AppError(
            "NF-ORD-001",
            message=f"生产单 id 不合法: {order_id!r}（必须匹配 ^po_[a-z0-9][a-z0-9-]{{1,62}}$）",
            fix="用 --id po_... 这样的 id；也可省略 --id 让 CLI 生成",
            path="$.id",
        )


def _order_path(root: Path, order_id: str) -> Path:
    _check_id(order_id)
    return _orders_dir(root) / f"{order_id}.json"


def _new_order_id(root: Path) -> str:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    for _ in range(8):
        candidate = f"po_{stamp}-{secrets.token_hex(3)}"
        if not _order_path(root, candidate).exists():
            return candidate
    raise AppError("NF-E-004", message="生成唯一生产单 id 失败（重试 8 次）", fix="手工传 --id po_...")


@contextmanager
def _locked(orders_dir: Path, order_id: str) -> Iterator[Path]:
    """跨进程独占锁（复用 file_lock 的 nf-file-lock/1）：owner token + 死 PID 即时回收。

    崩溃（硬杀/断电）会留下锁文件；这里按「同机 pid 不存活或 lease 过期」安全回收，
    而活着的写者仍报 NF-ORD-008。释放只删 lock_id 属于自己的锁，避免误删新持有者。
    lease 取 24h：order run 可能执行很久；活进程不按时间被抢锁，死进程仍按 PID 立即回收。
    """
    ensure_dir(orders_dir)
    lock_path = orders_dir / f"{order_id}.lock"
    # 兼容旧版锁内容 {"pid": N, "at": "..."}（无 format）。FileLock 不识别旧格式，
    # 会在 5s 宽限期后当成损坏锁回收——旧进程可能仍在长 run 里，必须先按 pid 判活。
    if lock_path.is_file():
        try:
            legacy = json.loads(lock_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            legacy = None
        if (isinstance(legacy, dict) and legacy.get("format") is None
                and isinstance(legacy.get("pid"), int) and not isinstance(legacy.get("pid"), bool)):
            if _pid_alive(int(legacy["pid"])):
                raise AppError(
                    "NF-ORD-008",
                    message=f"生产单 {order_id} 正被另一个写入者锁住: {lock_path}",
                    fix="等另一个写入者完成；确认持有进程已退出后再重试（活锁不会被自动回收）",
                    path=str(lock_path),
                )
            try:
                lock_path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise AppError("NF-E-004", message=f"回收陈旧生产单锁失败: {lock_path}: {exc}",
                               fix="检查数据根权限；确认没有活写者后再处理该锁文件") from exc
    lock = FileLock(lock_path, timeout=0.0, lease=24 * 3600.0)
    try:
        lock.acquire()
    except LockTimeout as exc:
        raise AppError(
            "NF-ORD-008",
            message=f"生产单 {order_id} 正被另一个写入者锁住: {lock_path}",
            fix="等另一个写入者完成；崩溃进程留下的锁会按 PID 存活自动回收，不要手工删除活锁",
            path=str(lock_path),
        ) from exc
    except (LockError, OSError) as exc:
        raise AppError("NF-E-004", message=f"创建生产单锁失败: {lock_path}: {exc}", fix="检查数据根权限") from exc
    try:
        yield lock_path
    finally:
        lock.release()


def _read_patch(path_text: str) -> dict[str, Any]:
    path = Path(path_text)
    if not path.is_file():
        raise AppError("NF-E-004", message=f"补丁文件不存在: {path}", fix="给出存在的 JSON 文件")
    patch = read_json(path)
    if not isinstance(patch, dict):
        raise AppError("NF-E-003", message="--from 必须是 JSON object（字段补丁）", fix="传 {\"inputs\": [...], ...}")
    return patch


def _check_order(doc: Any) -> dict:
    return core.call_ok("order-check", {"order": doc})


def _load_order(path: Path) -> tuple[dict, dict]:
    if not path.is_file():
        raise AppError(
            "NF-ORD-006",
            message=f"生产单不存在: {path}",
            fix="用 nf_app order list 查看已有 id",
            path=str(path),
        )
    try:
        doc = read_json(path)
    except AppError as exc:
        raise AppError(
            "NF-ORD-007",
            message=f"生产单文件损坏（JSON 解析失败）: {path.name}: {exc.message}",
            fix="从备份恢复；坏的 .json 不要改名冒充好文件",
            path=str(path),
        ) from exc
    if not isinstance(doc, dict):
        raise AppError("NF-ORD-007", message=f"生产单文件顶层不是对象: {path.name}", path=str(path))
    check = _check_order(doc)
    if not check.get("valid"):
        issues = check.get("issues") or []
        first = issues[0] if issues else {}
        raise AppError(
            "NF-ORD-007",
            message=f"生产单不变量不合法: {first.get('message', '未知 issue')}",
            fix="按 path 修复或从备份恢复；不要手改后硬过",
            path=first.get("path"),
            result={"issues": issues},
        )
    return doc, check


def _view(doc: dict, check: dict) -> dict:
    view = dict(doc)
    view["latest_run"] = check.get("latest_run")
    view["next_action"] = check.get("next_action")
    # V6-16：order view 带最新 run 的 lock_digest（旧 run 无锁 → null，不冒充）
    view["lock_digest"] = check.get("lock_digest")
    view["input_lock_digest"] = check.get("input_lock_digest")
    return view


def _input_path(uri: str) -> Path:
    if uri.startswith("file://"):
        raw = unquote(uri[7:])
        if len(raw) > 2 and raw[0] == "/" and raw[2] == ":":
            raw = raw[1:]
        return Path(raw)
    return Path(uri)


def _input_freshness(doc: dict) -> dict:
    """绑定输入是否仍与存下的 sha256 一致。只对 kind=file + 本地 uri 可验；其它如实说 unverifiable。

    这是派生检查（不写单、不自动重跑）；stale 不由读取改写状态。
    """
    rows = []
    for inp in doc.get("inputs") or []:
        if not isinstance(inp, dict):
            continue
        slot = inp.get("slot") or ""
        kind = inp.get("kind") or ""
        uri = inp.get("uri")
        stored = inp.get("digest")
        current = None
        if stored is None:
            status = "pending"
        elif kind != "file":
            status = "unverifiable"
        elif not isinstance(uri, str) or not uri:
            status = "missing"
        else:
            try:
                data = _input_path(uri).read_bytes()
                current = hashlib.sha256(data).hexdigest()
                status = "fresh" if current == stored else "stale"
            except OSError:
                status = "missing"
        rows.append({"slot": slot, "kind": kind, "uri": uri, "stored_digest": stored,
                     "current_digest": current, "status": status})
    stale_slots = [r["slot"] for r in rows if r["status"] == "stale"]
    return {"stale": bool(stale_slots), "stale_slots": stale_slots, "input_status": rows}


def _result(doc: dict, check: dict, path: Path | None = None) -> dict:
    out = {
        "order": doc,
        "view": _view(doc, check),
        "canonical_digest": check.get("canonical_digest"),
        "frozen_digest": check.get("frozen_digest"),
    }
    if path is not None:
        out["path"] = str(path)
    return out


def _human(res: dict, prefix: str = "生产单") -> str:
    view = res.get("view") or res
    lines = [
        f"{prefix} {view.get('id')} · {view.get('state')} · revision {view.get('revision')}",
        f"title: {view.get('title')}",
        f"next_action: {view.get('next_action')}",
        f"latest_run: {view.get('latest_run')}",
    ]
    # V6-67：只读派生视图——声明 order_ids 关联本单的外部命令（不改生产单文件/摘要）。
    ext = res.get("external_commands")
    if isinstance(ext, dict) and "commands" in ext:
        cmds = ext.get("commands") or []
        lines.append("external_commands: count=%d%s" % (len(cmds), "".join(
            " [%s enabled=%s status=%s]" % (c.get("id"), "true" if c.get("enabled") else "false", c.get("enable_status"))
            for c in cmds)))
    return "\n".join(lines)


def _outcome(res: dict) -> Outcome:
    return Outcome(result=res, human=_human(res))


def _guard_expected_digest(check: dict, extra: dict[str, Any]) -> None:
    """`--if-match-digest`：以 order-check 的 canonical_digest 做内容 CAS（零写冲突）。

    revision 只在 revise 时递增；同 revision 的 edit/params set 必须用内容摘要当写版本，
    否则「读时旧摘要 + 写时已变」会静默丢更新。"""
    expected = extra.pop("expected_digest", None)
    if expected is None:
        return
    actual = check.get("canonical_digest")
    if expected != actual:
        raise AppError(
            "NF-ORD-004",
            message=f"expected canonical_digest={expected}，实际 canonical_digest={actual}（订单内容已被其它写入者改动）",
            fix="重新 order show 读最新 canonical_digest 后再改；旧快照不得静默覆盖新内容",
            path="$.canonical_digest",
        )


def _mutate(root: Path, order_id: str, op: str, extra: dict[str, Any], prepare: Any = None) -> dict:
    """锁内完成：读 → （可选 prepare 基于锁内最新 doc 生成 extra）→ 核心 op → 原子写。

    读-改-写的补丁必须在锁内基于最新 doc 生成（prepare），否则并发写会丢更新；
    expected_revision 只随 revise 递增，不能替代锁内重读。"""
    path = _order_path(root, order_id)
    orders_dir = _orders_dir(root)
    if not path.is_file():
        raise AppError("NF-ORD-006", message=f"生产单不存在: {path}", fix="用 nf_app order list 查看已有 id", path=str(path))
    with _locked(orders_dir, order_id):
        doc, _check = _load_order(path)
        # V7-07 冻结 guard：active 冻结时任何会改订单的写入门都 fail-closed 并给派生替代动作。
        from .. import order_freeze as _freeze
        _freeze.guard_order_write(root, order_id, doc, None, op=op)
        if prepare is not None:
            # 生成的补丁必须基于锁内刚读到的最新 doc；调用方不得在锁外读-算-写。
            extra = prepare(doc)
        extra = dict(extra)
        _guard_expected_digest(_check, extra)
        from . import param_cmd
        if op == "order-release":
            param_cmd.require_order_params(root, doc)
        elif op == "order-edit":
            patch = extra.get("patch")
            if isinstance(patch, dict) and "parameters" in patch:
                param_cmd.require_parameters_value(root, doc.get("recipe"), patch.get("parameters") or {})
        req = {"order": doc, **extra}
        result = core.call_ok(op, req)
        if op == "order-revise":
            # 被 revise 掉的那个 released revision 留成只读快照（orders/revisions/<id>/r<N>.json）。
            old_rev = doc.get("revision")
            snap_dir = orders_dir / "revisions" / order_id
            ensure_dir(snap_dir)
            snap = snap_dir / f"r{old_rev}.json"
            write_json_atomic(snap, doc, canonical=True)
        write_json_atomic(path, result["order"], canonical=True)
        result["path"] = str(path)
        return result


def cmd_new(args) -> Outcome:
    root = _root(args)
    orders_dir = _orders_dir(root)
    patch: dict[str, Any] | None = None
    if getattr(args, "from_file", None):
        patch = _read_patch(args.from_file)
    title = getattr(args, "title", None)
    if title is None and patch is not None:
        title = patch.get("title")
    if not isinstance(title, str) or not title.strip():
        raise AppError("NF-E-003", message="order new 需要 --title（或 --from 里给出 title）", fix="补 --title 标题")
    if getattr(args, "title", None) and patch is not None and patch.get("title") != title:
        patch = {**patch, "title": title}
    order_id = getattr(args, "order_id", None) or _new_order_id(root)
    _check_id(order_id)
    path = orders_dir / f"{order_id}.json"
    ensure_dir(orders_dir)
    with _locked(orders_dir, order_id):
        if path.exists():
            raise AppError("NF-ORD-009", message=f"生产单已存在: {path}", fix="换一个 id；已有单请 show/release/revise", path=str(path))
        req = {"id": order_id, "title": title, "at": _at(args), "actor": _actor(args), "root": str(root)}
        if patch is not None:
            req["patch"] = patch
        # V6-29：新建必须选已注册交付形态（--form id，可 --form-version）；只有显式 --legacy 才建旧式无形态单。
        df_id = getattr(args, "delivery_form", None)
        if df_id:
            df: dict[str, Any] = {"id": df_id}
            if getattr(args, "form_version", None):
                df["version"] = args.form_version
            req["delivery_form"] = df
        elif getattr(args, "legacy", False):
            req["legacy"] = True
        elif not hasattr(args, "delivery_form"):
            # 直接以旧 SimpleNamespace 调 cmd_new 的内部调用方（非 CLI 解析入口）：显式 legacy 兼容。
            req["legacy"] = True
        result = core.call_ok("order-new", req)
        write_json_atomic(path, result["order"], canonical=True)
        result["path"] = str(path)
        return _outcome(result)


def _revision_path(root: Path, order_id: str, revision: int) -> Path:
    return _orders_dir(root) / "revisions" / order_id / f"r{revision}.json"


def cmd_check(args) -> Outcome:
    """V6-29：只读校验生产单（schema + 不变量 + delivery_form 归档 digest）→ valid/issues/delivery_form 摘要。"""
    root = _root(args)
    doc, _check = _load_order(_order_path(root, args.order_id))
    chk = _check_order(doc)
    df = chk.get("delivery_form") or {}
    human = "\n".join([
        f"生产单 {doc.get('id')} · valid={chk.get('valid')}",
        f"delivery_form: present={df.get('present')} legacy={df.get('legacy')} id={df.get('id')} version={df.get('version')} digest={df.get('form_digest')}",
        f"canonical_digest: {chk.get('canonical_digest')}",
    ])
    return Outcome(result=chk, human=human)


def cmd_show(args) -> Outcome:
    root = _root(args)
    revision = getattr(args, "revision", None)
    if revision is not None:
        path = _revision_path(root, args.order_id, revision)
    else:
        path = _order_path(root, args.order_id)
    if not path.is_file():
        raise AppError("NF-ORD-006", message=f"生产单不存在: {path}", fix="用 nf_app order list 查看已有 id；旧版本需先 revise 产生快照", path=str(path))
    doc, check = _load_order(path)
    res = _result(doc, check, path)
    res.update(_input_freshness(doc))
    # V6-67：只读派生 external_commands（manifest.order_ids 关联本单）；外部命令存储坏不阻断 order show。
    try:
        from .. import external_command as _extcmd

        res["external_commands"] = _extcmd.order_view(root, str(doc.get("id") or args.order_id))
    except Exception as exc:  # noqa: BLE001 - 派生视图失败如实带错，不影响生产单本体
        res["external_commands"] = {"schema": "nf-external-command-order-view/1",
                                    "order_id": str(doc.get("id") or args.order_id), "count": 0, "commands": [],
                                    "error": {"code": "NF-EXTC-001", "message": str(exc)}}
    return _outcome(res)


def _orders_signature(orders_dir: Path) -> str | None:
    """目录里 *.json 的 name+mtime_ns+size 摘要；scandir stat 在 Windows 是 FindFirstFile 缓存（~5ms/10k）。"""
    if not orders_dir.is_dir():
        return None
    try:
        entries = sorted(os.scandir(orders_dir), key=lambda e: e.name)
        h = hashlib.sha256()
        for ent in entries:
            if not ent.name.endswith(".json") or not ent.is_file():
                continue
            st = ent.stat()
            h.update(ent.name.encode("utf-8"))
            h.update(b"\0" + str(st.st_mtime_ns).encode("ascii") + b"\0" + str(st.st_size).encode("ascii") + b"\n")
        return h.hexdigest()
    except OSError:
        return None


def _cached_list(orders_dir: Path, signature: str) -> dict | None:
    """缓存是派生视图，不是第二真相；签名不符/坏缓存一律回退全量 order-list。"""
    cache_path = orders_dir / ".list-cache"
    try:
        raw = read_json(cache_path)
    except AppError:
        return None
    if not isinstance(raw, dict) or raw.get("version") != 1 or raw.get("signature") != signature:
        return None
    listed = raw.get("listed")
    if not isinstance(listed, dict) or not isinstance(listed.get("orders"), list) or not isinstance(listed.get("invalid"), list):
        return None
    return listed


def cmd_list(args) -> Outcome:
    root = _root(args)
    orders_dir = _orders_dir(root)
    sig = _orders_signature(orders_dir)
    listed = _cached_list(orders_dir, sig) if sig is not None else None
    if listed is None:
        # 一次 Rust op 扫目录（不是 per-file 进程调用）——10k 首次列表 1.7s，热缓存 ~ms。
        listed = core.call_ok("order-list", {"dir": str(orders_dir)})
        if sig is not None:
            try:
                write_json_atomic(orders_dir / ".list-cache", {"version": 1, "signature": sig, "listed": listed})
            except AppError:
                pass  # 缓存写失败不影响本次读结果（下次再重建）
    orders: list[dict] = list(listed.get("orders") or [])
    invalid: list[dict] = list(listed.get("invalid") or [])
    state = getattr(args, "state", None)
    if state:
        orders = [o for o in orders if o.get("state") == state]
    result = {"total": len(orders), "orders": orders, "invalid": invalid}
    lines = [f"{o.get('id')}  {o.get('state')}  r{o.get('revision')}  {o.get('title')}  next={o.get('next_action')}" for o in orders]
    lines += [f"坏文件 {i.get('file')}: {i.get('error', {}).get('code')}" for i in invalid]
    if not lines:
        lines = ["（还没有生产单）"]
    return Outcome(result=result, human="\n".join(lines))


def cmd_stale(args) -> Outcome:
    root = _root(args)
    path = _order_path(root, args.order_id)
    doc, _check = _load_order(path)
    out = {"order_id": doc.get("id"), "revision": doc.get("revision"), "state": doc.get("state")}
    out.update(_input_freshness(doc))
    human = "stale: " + ("yes · " + ", ".join(out["stale_slots"]) if out["stale"] else "no")
    return Outcome(result=out, human=human)


def cmd_export(args) -> Outcome:
    root = _root(args)
    doc, check = _load_order(_order_path(root, args.order_id))
    out_path = Path(args.out).expanduser().resolve()
    write_bytes_atomic(out_path, canonical_bytes(doc))
    return Outcome(result={"order": doc, "canonical_digest": check.get("canonical_digest"),
                            "frozen_digest": check.get("frozen_digest"), "out": str(out_path)},
                   human="导出 " + str(doc.get("id")) + " → " + str(out_path))


def cmd_import(args) -> Outcome:
    root = _root(args)
    src = Path(args.file)
    if not src.is_file():
        raise AppError("NF-E-004", message=f"导入文件不存在: {src}", fix="给出 export 产生的 JSON 文件路径")
    try:
        doc = read_json(src)
    except AppError as exc:
        raise AppError("NF-ORD-007", message=f"导入文件不是合法 JSON: {exc.message}", fix="用 order export 产生的文件；不要手改截断") from exc
    if not isinstance(doc, dict):
        raise AppError("NF-ORD-007", message="导入文件顶层不是对象", fix="用 order export 产生的文件")
    check = _check_order(doc)
    if not check.get("valid"):
        first = (check.get("issues") or [{}])[0]
        raise AppError("NF-ORD-007", message=f"导入单不合法: {first.get('message','未知 issue')}",
                       fix="从原单重新 export；不要补字段猜版本", path=first.get("path"), result={"issues": check.get("issues") or []})
    oid = doc.get("id")
    if not isinstance(oid, str):
        raise AppError("NF-ORD-001", message="导入单缺 id", fix="从原单重新 export")
    _check_id(oid)
    path = _order_path(root, oid)
    orders_dir = _orders_dir(root)
    ensure_dir(orders_dir)
    with _locked(orders_dir, oid):
        if path.exists():
            raise AppError("NF-ORD-009", message=f"生产单已存在: {path}", fix="先换 id / 改名，或直接 show 原单", path=str(path))
        write_json_atomic(path, doc, canonical=True)
    return _outcome(_result(doc, check, path))


def cmd_edit(args) -> Outcome:
    root = _root(args)
    patch = _read_patch(args.from_file)
    extra: dict[str, Any] = {"patch": patch, "at": _at(args), "actor": _actor(args)}
    if getattr(args, "expected_revision", None) is not None:
        extra["expected_revision"] = args.expected_revision
    if getattr(args, "expected_digest", None) is not None:
        extra["expected_digest"] = args.expected_digest
    return _outcome(_mutate(root, args.order_id, "order-edit", extra))


def _transition(args, op: str, extra: dict[str, Any] | None = None) -> Outcome:
    root = _root(args)
    req = {"at": _at(args), "actor": _actor(args), **(extra or {})}
    if getattr(args, "expected_revision", None) is not None:
        req["expected_revision"] = args.expected_revision
    if getattr(args, "expected_digest", None) is not None:
        req["expected_digest"] = args.expected_digest
    return _outcome(_mutate(root, args.order_id, op, req))


def cmd_release(args) -> Outcome:
    return _transition(args, "order-release")


def cmd_revise(args) -> Outcome:
    return _transition(args, "order-revise")


def cmd_close(args) -> Outcome:
    return _transition(args, "order-close", {"reason": args.reason})


def cmd_archive(args) -> Outcome:
    return _transition(args, "order-archive")


def dry_run_for_payload(args, plan: Any) -> dict:
    """读当前生产单（不拿锁、不写盘）并调纯核心 assemble-dry-run。MCP 复用本函数保持同一真相。"""
    root = _root(args)
    doc, _check = _load_order(_order_path(root, args.order_id))
    from . import param_cmd
    param_cmd.require_order_params(root, doc)
    if not isinstance(plan, dict):
        raise AppError(
            "NF-DRY-006",
            message="装配计划顶层必须是 JSON object（nf-assembly-plan/2）",
            fix="给 --plan 指向 nf-assembly-plan/2 JSON（或 MCP 传 plan 对象）",
            path="$",
        )
    return core.call_ok("assemble-dry-run", {"order": doc, "plan": plan})


def _compare_with_run(dry: dict, run_dir: Path) -> dict:
    run_json = run_dir / "run.json"
    if not run_json.is_file():
        raise AppError(
            "NF-DRY-008",
            message=f"run_dir 里没有 run.json: {run_json}",
            fix="给 --compare 指向 order run 产生的 run 目录（里面有 run.json）",
            path=str(run_json),
        )
    try:
        state = read_json(run_json)
    except AppError as exc:
        raise AppError("NF-DRY-008", message=f"run.json 不是合法 JSON: {exc.message}",
                       fix="给真实 run 的 run.json；不要手改", path=str(run_json)) from exc
    return core.call_ok("dry-run-compare", {"dry_run": dry, "run": state})


def _dry_run_human(dry: dict, compare: dict | None = None) -> str:
    oref = dry.get("order_ref") or {}
    summary = dry.get("summary") or {}
    verdict = dry.get("verdict")
    lines = [
        f"装配干跑 {oref.get('order_id')} · revision {oref.get('revision')} → {verdict}"
        + ("（可开跑：这是预报，不是已成功）" if verdict == "ready" else "（有硬阻断：先按 blocking.fix 补齐）"),
        f"plan_digest: {dry.get('plan_digest')}",
        f"dry_run_digest: {dry.get('dry_run_digest')}",
        f"steps: {summary.get('steps_total')}（would_run {summary.get('would_run')} / would_gate {summary.get('would_gate')}）"
        f" · slots: {summary.get('slots_total')}（bound {summary.get('slots_bound')} / missing {summary.get('slots_missing')}）",
    ]
    for slot in dry.get("slots") or []:
        src = slot.get("source")
        src_desc = (f"来源 {src.get('kind')} {src.get('ref')} digest={str(src.get('digest'))[:12]}…"
                    if isinstance(src, dict) else "来源 —")
        prod = ",".join(slot.get("producers") or []) or "-"
        line = (f"槽 {slot.get('slot')} [{slot.get('status')}] {src_desc}"
                f" · 候选 {len(slot.get('candidates') or [])} · producers {prod}")
        if slot.get("reason"):
            line += " · " + str(slot.get("reason"))
        lines.append(line)
    for step in dry.get("steps") or []:
        gate = step.get("gate")
        gtxt = (f" gate: {gate.get('prompt')} block_on={gate.get('block_on')}" if isinstance(gate, dict) else "")
        lines.append(f"步 {step.get('id')} {step.get('executor')} → {step.get('decision')}{gtxt}")
    for b in dry.get("blocking") or []:
        lines.append(f"阻断 {b.get('code')} {b.get('path')} · {b.get('message')} → {b.get('fix')}")
    warnings = dry.get("warnings") or []
    if warnings:
        lines.append(f"警告 {len(warnings)} 条（不阻断，但不当已验证）：")
        for w in warnings[:5]:
            lines.append(f"  {w.get('code')} {w.get('path')} · {w.get('message')}")
        if len(warnings) > 5:
            lines.append(f"  … 另有 {len(warnings) - 5} 条")
    if compare is not None:
        lines.append(f"对照正式 run：match={compare.get('match')} · 比了 {compare.get('steps_compared')} 步 / "
                     f"{compare.get('gates_compared')} gate / {compare.get('artifacts_compared')} artifact"
                     + (f" · run_status={compare.get('run_status')}" if compare.get('run_status') else ""))
        for d in compare.get("divergences") or []:
            lines.append(f"  分歧 {d.get('kind')} {d.get('path')} · {d.get('message')}")
    return "\n".join(lines)


def cmd_dry_run(args) -> Outcome:
    """V6-02：只读计划预演——不拿锁、不建 run、不写产物、不改生产单。"""
    plan_path = Path(args.plan)
    if not plan_path.is_file():
        raise AppError("NF-E-004", message=f"计划文件不存在: {plan_path}",
                       fix="给 --plan 指向 nf-assembly-plan/2 JSON", path=str(plan_path))
    try:
        plan = read_json(plan_path)
    except AppError as exc:
        raise AppError("NF-DRY-006", message=f"计划文件不是合法 JSON: {exc.message}",
                       fix="按 path 修 nf-assembly-plan/2 后重试", path="$") from exc
    dry = dry_run_for_payload(args, plan)
    from_cb = getattr(args, "from_can_build", None)
    if from_cb is not None:
        cb = can_build_for_payload(args, plan, _load_inventory(args))
        _can_build_gate(cb, from_cb)
    compare = _compare_with_run(dry, Path(args.compare)) if getattr(args, "compare", None) else None
    if compare is not None:
        result = {"schema": "nf-dry-run-compare-view/1", "dry_run": dry, "compare": compare}
    else:
        result = dry
    return Outcome(result=result, human=_dry_run_human(dry, compare))


def _load_inventory(args) -> dict | None:
    """读 inventory 快照：--inventory 显式路径，否则 <root>/inventory.json；都没有 → None（预检 unknown）。"""
    root = _root(args)
    explicit = getattr(args, "inventory", None)
    if explicit:
        p = Path(explicit)
        if not p.is_file():
            raise AppError(
                "NF-CAN-007",
                message=f"inventory 快照文件不存在: {p}",
                fix="给 --inventory 指向存在的 nf-can-build-inventory/1 JSON；或省略它得到 verdict=unknown（不猜已装）",
                path=str(p),
            )
    else:
        p = root / "inventory.json"
        if not p.is_file():
            return None
    try:
        inv = read_json(p)
    except AppError as exc:
        raise AppError(
            "NF-CAN-001",
            message=f"inventory 快照不是合法 JSON: {exc.message}",
            fix="按 path 修 nf-can-build-inventory/1 后重试 order can-build",
            path="$",
        ) from exc
    if not isinstance(inv, dict):
        raise AppError(
            "NF-CAN-001",
            message="inventory 快照顶层必须是 JSON object",
            fix="按 nf-can-build-inventory/1 给 {schema,packs,modules,assets,gates,recipes}（candidates 可选）",
            path="$",
        )
    return inv


def can_build_for_payload(
    args, plan: Any, inventory: dict | None = None, max_nodes: int | None = None, stale: Any = None,
    length: Any = None,
) -> dict:
    """读当前生产单（不拿锁、不写盘）并调纯核心 order-can-build。MCP 复用本函数保持同一真相。

    V6-24：stale=True 或 args.stale 时从 --root 计算 nf-data-stale/1 报告并传给 core order-can-build；
    报告里的 stale/unknown 会变成 core 的 blockers（verdict=cannot_build），并写入结果 stale 统计。
    V6-25：length 参数或 args._length_payload / args.length / args.length_check 可提供长度检查/复核，
    计入 core order-can-build 的 length blockers（na 不拦；缺内容/超限/过期 → 阻断）。
    """
    root = _root(args)
    doc, _check = _load_order(_order_path(root, args.order_id))
    from . import param_cmd
    param_cmd.require_order_params(root, doc)
    if not isinstance(plan, dict):
        raise AppError(
            "NF-CAN-002",
            message="装配计划顶层必须是 JSON object（nf-assembly-plan/2）",
            fix="给 --plan 指向 nf-assembly-plan/2 JSON（或 MCP 传 plan 对象）",
            path="$",
        )
    req: dict[str, Any] = {"order": doc, "plan": plan, "root": str(root)}
    if inventory is not None:
        req["inventory"] = inventory
    # V6-29：订单已选 delivery_form 时，交付单元清单进预检；没有则 core 报 delivery_form_missing blocker（拦截）。
    delivery = getattr(args, "_delivery_payload", None)
    if delivery is None and getattr(args, "delivery", None):
        try:
            delivery = read_json(Path(args.delivery))
        except AppError as exc:
            raise AppError("NF-DF-006", message=f"delivery JSON 读不了：{exc.message}", fix="给 {units:[...], formats:[...]} JSON 文件") from exc
    if isinstance(delivery, (dict, list)):
        req["delivery"] = delivery
    n = max_nodes if max_nodes is not None else getattr(args, "max_nodes", None)
    if n is not None:
        req["max_nodes"] = int(n)
    if stale is True or (stale is None and getattr(args, "stale", False)):
        stale = core.call_ok("stale-check", {"root": str(root)})
    if isinstance(stale, dict):
        req["stale"] = stale
    # V6-25：可选长度预算检查/复核（--length / --length-check；或 MCP 传入的 _length_payload）。
    if length is None:
        payload = getattr(args, "_length_payload", None)
        if payload is not None:
            length = payload
    if length is None and getattr(args, "length_check", None):
        from . import length_cmd
        length = length_cmd.verify_from_args(
            args, args.length_check, budget_attr="length_budget", spec_attr="length_spec",
            template_attr="__none__", recipe_attr="__none__", contents_attr="contents",
        )
    elif length is None and getattr(args, "length", False):
        from . import length_cmd
        length = length_cmd.check_from_args(
            args, budget_attr="length_budget", spec_attr="length_spec",
            template_attr="__none__", recipe_attr="__none__", contents_attr="contents",
        )
    if isinstance(length, dict):
        req["length"] = length
    return core.call_ok("order-can-build", req)


def _can_build_human(cb: dict) -> str:
    verdict = cb.get("verdict")
    desc = {
        "can_build": "可满足：给了 witness（存在性，不是已成功，也不等于 dry-run ready）",
        "cannot_build": "不可满足：下面一次列出全部阻断与修法",
        "unknown": "未知：搜索未穷尽或缺 inventory —— 不能当可跑",
    }.get(str(verdict), str(verdict))
    oref = cb.get("order_ref") or {}
    sm = cb.get("summary") or {}
    sr = cb.get("search") or {}
    lines = [
        f"可满足性预检 {oref.get('order_id')} · revision {oref.get('revision')} → {verdict} · {desc}",
        f"can_build_digest: {cb.get('can_build_digest')}",
        f"plan_digest: {cb.get('plan_digest')} · inventory_digest: {cb.get('inventory_digest')}",
        f"requirements: {sm.get('met', 0)} met / {sm.get('unmet', 0)} unmet / {sm.get('unknown', 0)} unknown"
        f" · blockers: {sm.get('blockers', 0)}（可修 {sm.get('blockers_with_fix', 0)}）",
        f"search: engine={sr.get('engine')} nodes={sr.get('nodes')} limit={sr.get('limit')}"
        f" hit_limit={sr.get('hit_limit')} exhausted={sr.get('exhausted')}",
    ]
    ss = cb.get("stale")
    if isinstance(ss, dict):
        sm = ss.get("summary") or {}
        lines.append(
            "stale: counted=%s · state=%s · stale=%s fresh=%s unknown=%s · blocking=%s · report_digest=%s" % (
                ss.get("counted"), ss.get("state"), sm.get("stale"), sm.get("fresh"),
                sm.get("unknown"), ss.get("blocking"), ss.get("report_digest"),
            )
        )
    ls = cb.get("length")
    if isinstance(ls, dict):
        lsm = ls.get("summary") or {}
        lines.append(
            "length: counted=%s · applicable=%s · state=%s · freshness=%s · blocking=%s · can_deliver=%s"
            " · ok=%s over=%s under=%s unknown=%s · check_digest=%s" % (
                ls.get("counted"), ls.get("applicable"), ls.get("state"), ls.get("freshness"),
                ls.get("blocking"), ls.get("can_deliver"), lsm.get("ok"), lsm.get("over"),
                lsm.get("under"), lsm.get("unknown"), ls.get("check_digest"),
            )
        )
        for isu in ls.get("issues") or []:
            lines.append(
                "  长度 [%s] %s %s · path=%s · used=%s/%s %s · over_by=%s under_by=%s · 修复：%s" % (
                    isu.get("code"), isu.get("kind"), isu.get("id"), isu.get("path"),
                    isu.get("used"), isu.get("max"), isu.get("unit"), isu.get("over_by"),
                    isu.get("under_by"), isu.get("fix"),
                )
            )
    dfm = cb.get("delivery_form")
    if isinstance(dfm, dict):
        lines.append(
            "delivery_form: state=%s · blocking=%s · form=%s@%s · digest=%s · archived=%s · check_digest=%s" % (
                dfm.get("state"), dfm.get("blocking"), dfm.get("form_id"), dfm.get("form_version"),
                dfm.get("form_digest"), dfm.get("archived"), dfm.get("check_digest"),
            )
        )
        for isu in dfm.get("issues") or []:
            lines.append("  形态 [%s] path=%s unit=%s · %s · 修复：%s" % (
                isu.get("code"), isu.get("path"), isu.get("unit_id", "-"), isu.get("message"), isu.get("fix")))
    w = cb.get("witness")
    if isinstance(w, dict):
        fills = w.get("fills") or {}
        lines.append(
            f"witness: cost={w.get('cost')} · selection={w.get('selection')} · fills="
            + ", ".join(f"{k}→{v}" for k, v in fills.items())
        )
    for b in cb.get("blockers") or []:
        fixes = b.get("fix_options") or []
        fix_txt = "; ".join(f"{f.get('action')}→{f.get('target')}" for f in fixes[:4])
        if not fix_txt:
            fix_txt = b.get("fix_note") or "（无可行修法）"
        lines.append(
            f"阻断 {b.get('id')} [{b.get('kind')}] {b.get('path')} · {b.get('message')} · 修: {fix_txt}"
        )
    core_ids = cb.get("unsat_core") or []
    if core_ids:
        lines.append("unsat_core: " + ", ".join(str(x) for x in core_ids))
    for g in (cb.get("gaps") or [])[:6]:
        lines.append("gap: " + str(g.get("message")))
    return "\n".join(lines)


def cmd_can_build(args) -> Outcome:
    """V6-05 可满足性预检：只读（不拿锁/不建 run/不写盘）；不因已知缺件跑到中途才失败。"""
    plan_path = Path(args.plan)
    if not plan_path.is_file():
        raise AppError(
            "NF-E-004",
            message=f"计划文件不存在: {plan_path}",
            fix="给 --plan 指向 nf-assembly-plan/2 JSON",
            path=str(plan_path),
        )
    try:
        plan = read_json(plan_path)
    except AppError as exc:
        raise AppError(
            "NF-CAN-002",
            message=f"计划文件不是合法 JSON: {exc.message}",
            fix="按 path 修 nf-assembly-plan/2 后重试",
            path="$",
        ) from exc
    inventory = _load_inventory(args)
    cb = can_build_for_payload(args, plan, inventory)
    return Outcome(result=cb, human=_can_build_human(cb))


def _can_build_gate(cb: dict, digest: str | None) -> None:
    """V6-05 过期闸：重算当前预检后比对 digest（NF-CAN-004）与 verdict（NF-CAN-005）。"""
    if digest is not None and cb.get("can_build_digest") != digest:
        raise AppError(
            "NF-CAN-004",
            message=(
                f"可满足性预检已过期/不符：from_can_build={digest}，当前 "
                f"can_build_digest={cb.get('can_build_digest')}"
            ),
            fix="重跑 order can-build <id> --plan <plan> --inventory <file> 拿新 can_build_digest；旧预检不能授权 run/dry-run",
            path="$.can_build_digest",
        )
    if cb.get("verdict") != "can_build":
        blockers = cb.get("blockers") or []
        raise AppError(
            "NF-CAN-005",
            message=(
                f"可满足性预检 verdict={cb.get('verdict')}，有 {len(blockers)} 条阻断；"
                "不是 can_build 不能授权 run/dry-run"
            ),
            fix="按 blockers[].fix_options 补齐/换候选，重跑 order can-build 得到 can_build 的新 digest",
            path="$.verdict",
        )

def _next_run_dir(root: Path, order_id: str, revision: int) -> Path:
    base = root / "runs" / order_id
    ensure_dir(base)
    n = 1
    while True:
        candidate = base / f"r{revision}-{n:02d}"
        if not candidate.exists():
            return candidate
        n += 1


def _run_failure_note(run_dir: Path, run_id: str) -> str:
    return f"若 run 状态已创建而引用未入单：{run_dir}（run_id={run_id}）"


_RUN_ATTEMPT_SCHEMA = "nf-order-run-attempt/1"


def _attempt_file(root: Path, order_id: str, run_name: str) -> Path:
    """run 尝试 journal：放在 runs/<id>/.attempts/，不污染 run_dir（rebuild 清单只扫 run_dir）。"""
    return root / "runs" / order_id / ".attempts" / f"{run_name}.json"


def _new_attempt(order_id: str, revision: int, run_dir_rel: str, at: str, actor: str) -> dict[str, Any]:
    return {
        "schema": _RUN_ATTEMPT_SCHEMA, "order_id": order_id, "revision": revision,
        "run_dir": run_dir_rel, "state": "prepared", "started_at": at, "updated_at": at,
        "actor": actor,
    }


def _write_attempt(root: Path, order_id: str, run_name: str, attempt: dict[str, Any]) -> None:
    write_json_atomic(_attempt_file(root, order_id, run_name), attempt, canonical=True)


def _best_effort_attempt(root: Path, order_id: str, run_name: str, attempt: dict[str, Any]) -> None:
    """journal 是恢复辅助；记账失败不得把已成功的 order 写入报成失败（order.runs 仍是提交真相）。"""
    try:
        _write_attempt(root, order_id, run_name, attempt)
    except Exception:  # noqa: BLE001
        pass


def cmd_run(args) -> Outcome:
    """released 生产单 → 复用 assemble-run 跑一次；成功才把 run_ref 追加进 order。"""
    root = _root(args)
    path = _order_path(root, args.order_id)
    expected = getattr(args, "expected_revision", None)
    with _locked(_orders_dir(root), args.order_id):
        doc, check = _load_order(path)
        _guard_expected_digest(check, {"expected_digest": getattr(args, "expected_digest", None)})
        from .. import order_freeze as _freeze
        _freeze.guard_order_write(root, args.order_id, doc, None, op="order-run")
        state = check.get("state")
        if state != "released":
            raise AppError("NF-ORD-002", message=f"state={state} 不允许 run；先 release", fix="先 release，或在 draft 改完后 release 再 run", path="$.state")
        from . import param_cmd
        param_cmd.require_order_params(root, doc)
        rev = int(doc.get("revision", 1))
        if expected is not None and expected != rev:
            raise AppError("NF-ORD-004", message=f"expected revision={expected}，实际 revision={rev}", path="$.revision")
        plan_path = Path(args.plan)
        if not plan_path.is_file():
            raise AppError("NF-E-004", message=f"计划文件不存在: {plan_path}", fix="给 --plan 指向 nf-assembly-plan/2 JSON")
        plan = read_json(plan_path)
        if not isinstance(plan, dict):
            raise AppError("NF-E-003", message="--plan 顶层必须是 JSON object", fix="传 nf-assembly-plan/2 JSON")
        # V6-03：--spec + --inputs 时在构建时生成 markdown + provenance（无源 → 核心 NF-EXPL-001，先于任何写盘）
        spec_doc = None
        inputs_doc = None
        spec_path = getattr(args, "spec", None)
        inputs_path = getattr(args, "inputs", None)
        if spec_path:
            sp = Path(spec_path)
            if not sp.is_file():
                raise AppError("NF-E-004", message=f"spec 文件不存在: {sp}", fix="给 --spec 指向 nf-md-spec/1 JSON")
            spec_doc = read_json(sp)
            if not inputs_path:
                raise AppError("NF-E-004", message="带 --spec 时必须同时给 --inputs <json>（{slot: text}）", fix="--inputs 指向 {slot: text} JSON")
            ip = Path(inputs_path)
            if not ip.is_file():
                raise AppError("NF-E-004", message=f"inputs 文件不存在: {ip}", fix="--inputs 指向 {slot: text} JSON")
            inputs_doc = read_json(ip)
            if not isinstance(inputs_doc, dict):
                raise AppError("NF-E-003", message="--inputs 顶层必须是 JSON object（{slot: text}）", fix="传 {\"SLT-01\": \"...\"}")
        elif inputs_path:
            raise AppError("NF-E-003", message="--inputs 需要同时给 --spec", fix="加 --spec 指向 nf-md-spec/1 JSON")
        reenter_contract = getattr(args, "reenter_asset", None)
        reenter_from_order = bool(getattr(args, "reenter_from_order", False))
        if reenter_contract is not None and reenter_from_order:
            raise AppError("NF-E-003", message="--reenter-asset 与 --reenter-from-order 不能同时给出",
                           fix="二选一：显式 contract 或从订单 inputs 推导", path="$.reenter_asset")
        if reenter_from_order:
            contracts = sorted({inp.get("contract") for inp in (doc.get("inputs") or [])
                                if isinstance(inp, dict) and isinstance(inp.get("contract"), str) and inp.get("contract")})
            if not contracts:
                raise AppError("NF-E-003", message="--reenter-from-order：该单 inputs 没有声明任何 contract",
                               fix="给模板槽位/订单输入声明 contract，或显式 --reenter-asset <id>", path="$.inputs")
            if len(contracts) > 1:
                raise AppError("NF-E-003", message=f"--reenter-from-order：该单声明了多个不同 contract（{', '.join(contracts)}），无法唯一选择",
                               fix="显式给 --reenter-asset <id>", path="$.inputs")
            reenter_contract = contracts[0]
        if reenter_contract is not None:
            if not isinstance(reenter_contract, str) or not _CONTRACT_RE.fullmatch(reenter_contract):
                raise AppError("NF-E-003", message=f"--reenter-asset 需要显式合法 contract id: {reenter_contract!r}",
                               fix="例如 --reenter-asset nf.asset.text@1", path="$.reenter_asset")
            if spec_doc is None:
                raise AppError("NF-E-003", message=f"{'--reenter-from-order' if reenter_from_order else '--reenter-asset'} 需要同时给 --spec 与 --inputs（本次 run 没有 provenance 可回灌）",
                               fix="补 --spec/--inputs，或去掉回槽参数", path="$.reenter_asset")
        rendered = None
        if spec_doc is not None:
            rendered = core.call_ok("assemble", {
                "plan": plan, "spec": spec_doc, "inputs": inputs_doc or {},
                "with_spans": True, "with_provenance": True, "order": doc,
            })
        from_digest = getattr(args, "from_dry_run", None)
        if from_digest is not None:
            dry = core.call_ok("assemble-dry-run", {"order": doc, "plan": plan})
            if dry.get("dry_run_digest") != from_digest:
                raise AppError(
                    "NF-DRY-004",
                    message=(f"干跑预报已过期/不符：from_dry_run={from_digest}，当前 "
                             f"dry_run_digest={dry.get('dry_run_digest')}"),
                    fix="重跑 order dry-run <id> --plan <plan> 拿新 digest；旧预报不能授权新执行",
                    path="$.dry_run_digest",
                )
            if dry.get("verdict") != "ready":
                blocking = dry.get("blocking") or []
                raise AppError(
                    "NF-DRY-005",
                    message=(f"干跑 verdict={dry.get('verdict')}，有 {len(blocking)} 条阻断"
                             f"（{', '.join(str(b.get('code')) for b in blocking[:5])}）；"
                             "blocked 预报不能授权 run"),
                    fix="按 blocking[].fix 逐条补齐，重跑 order dry-run 得到 ready 的新 digest",
                    path="$.verdict",
                )
        from_cb = getattr(args, "from_can_build", None)
        require_cb = bool(getattr(args, "require_can_build", False))
        run_cb_digest = None
        if from_cb is not None or require_cb:
            inv = _load_inventory(args)
            cb = can_build_for_payload(args, plan, inv)
            if from_cb is not None:
                _can_build_gate(cb, from_cb)
            elif cb.get("verdict") != "can_build":
                blockers = cb.get("blockers") or []
                raise AppError(
                    "NF-CAN-006",
                    message=(f"order run --require-can-build：预检 verdict={cb.get('verdict')}，"
                             f"有 {len(blockers)} 条阻断，拒绝开跑"),
                    fix="按 blockers[].fix_options 补齐并重跑 order can-build；unknown 时先补 inventory 或提高 max_nodes",
                    path="$.verdict",
                )
            run_cb_digest = cb.get("can_build_digest")
        # V6-38 输入指纹锁：带 delivery_form 的新单默认强制；legacy 单仅在显式 --require-input-lock 时强制（保持 V6-01/16 旧语义）。
        # 在任何 run_dir/lock 写入之前构建：缺 digest/内容不符/文件缺失/坏路径/url 未抓取 → 直接失败，不自动填 digest。
        require_input_lock = bool(doc.get("delivery_form")) or bool(getattr(args, "require_input_lock", False))
        input_lock_doc = None
        if require_input_lock:
            il_req: dict[str, Any] = {"root": str(root), "order": doc, "at": _at(args)}
            if inputs_doc is not None:
                il_req["texts"] = inputs_doc
            input_lock_doc = core.call_ok("input-lock-build", il_req)
            if not isinstance(input_lock_doc, dict) or input_lock_doc.get("schema") != "nf-input-fingerprint-lock/1":
                raise AppError("NF-FPR-016", message="input-lock-build 未返回 nf-input-fingerprint-lock/1",
                               fix="升级/重建 nf-app-core")
        # V6-16：run 前生成/取回该单的 nf-run-lock/1（有显式换锁 head 则用 head，否则从当前声明构建）。
        # 失败（缺旧件/同版本异内容/篡改/目录冲突）在创建 run_dir 与写任何 run 文件之前 fail-closed。
        from . import lock_cmd
        # V6-41 环境指纹（最小接线）：run 前采集当前环境 → run-lock-build 的可选 environment → run_dir/lock.json.environment（进 lock_digest）。
        # 不 dump 完整环境变量/密钥；只记 OS/arch/core/locale/timezone/fonts[] 等环境项。
        env_fp = core.call_ok("environment-capture", {"at": _at(args)})
        if not isinstance(env_fp, dict) or env_fp.get("schema") != "nf-environment-fingerprint/1":
            raise AppError("NF-ENV-002", message="environment-capture 未返回 nf-environment-fingerprint/1", fix="升级/重建 nf-app-core")
        # V6-44 运行时变量（最小接线）：root 下存在已冻结的 runtime-variables/active.json → 作为本次 run 的可选 runtime_variables
        # （进 run-lock.runtime_variables → lock_digest；run.json 记 runtime_variables_digest/id）。无 active → 旧语义不变。
        rv_manifest = None
        rv_active_path = root / "runtime-variables" / "active.json"
        if rv_active_path.is_file():
            rv_manifest = core.call_ok("var-show", {"path": str(rv_active_path)})
            if not isinstance(rv_manifest, dict) or rv_manifest.get("schema") != "nf-runtime-variables/1":
                raise AppError("NF-VAR-002", message="var-show 未返回 nf-runtime-variables/1", fix="升级/重建 nf-app-core")
            if any(not bool(v.get("frozen")) for v in (rv_manifest.get("variables") or [])):
                raise AppError("NF-VAR-011", message="runtime-variables/active.json 含未冻结变量，拒绝作为确定性 run 的变量清单",
                               fix="先 nf var freeze --root D --confirm --reason <原因> 冻结当前值", path="$.variables")
        lock_doc = lock_cmd.build_lock_for_run(
            root, doc, check, plan, _at(args),
            used_extra=(["assemble"] if spec_doc is not None else []),
            input_lock=input_lock_doc,
            environment=env_fp,
            runtime_variables=rv_manifest,
        )
        run_dir = _next_run_dir(root, args.order_id, rev)
        run_name = run_dir.name
        run_rel = run_dir.relative_to(root).as_posix()
        ensure_dir(run_dir)
        # 预先记录执行意图：崩溃后只对 state=ready/recorded 的尝试补登记；prepared/failed 留待核。
        attempt = _new_attempt(args.order_id, rev, run_rel, _at(args), _actor(args))
        _write_attempt(root, args.order_id, run_name, attempt)
        # V6-39 重建源快照（最小接线）：把 run 前 order、--spec/--inputs 原样存进 run 目录，
        # 供 rebuild-verify 在隔离临时目录按同一输入真重建（不改既有锁/run 语义；旧 run 无快照由 rebuild-verify 如实 blocked）。
        rebuild_src = run_dir / "rebuild-source"
        ensure_dir(rebuild_src)
        write_json_atomic(rebuild_src / "order.json", doc, canonical=True)
        if spec_doc is not None:
            write_json_atomic(rebuild_src / "spec.json", spec_doc, canonical=True)
            write_json_atomic(rebuild_src / "inputs.json", inputs_doc or {}, canonical=True)
        req = {
            "plan": plan,
            "mode": args.mode,
            "run_dir": str(run_dir),
            "order_ref": {"order_id": args.order_id, "revision": rev},
            "lock": lock_doc,
        }
        if input_lock_doc is not None:
            req["input_lock"] = input_lock_doc
        if from_digest is not None:
            req["preflight_digest"] = from_digest
        if run_cb_digest is not None:
            req["can_build_digest"] = run_cb_digest
        if getattr(args, "until", None) is not None:
            req["until"] = args.until
        try:
            run_state = core.call_ok("assemble-run", req)
            if run_state.get("lock_digest") != lock_doc.get("lock_digest"):
                raise AppError(
                    "NF-LOCK-002",
                    message=(f"run 记录 lock_digest={run_state.get('lock_digest')} 与写入的锁 "
                             f"{lock_doc.get('lock_digest')} 不一致（锁在 run 期间被改或写盘失败）"),
                    fix="检查 run_dir/lock.json 与 run.json；旧单必须按同一旧锁重建",
                    path="$.lock_digest",
                )
            if input_lock_doc is not None and run_state.get("input_lock_digest") != input_lock_doc.get("lock_digest"):
                raise AppError(
                    "NF-FPR-022",
                    message=(f"run 记录 input_lock_digest={run_state.get('input_lock_digest')} 与输入指纹锁 "
                             f"{input_lock_doc.get('lock_digest')} 不一致（input-lock.json 缺失/被改或写盘失败）"),
                    fix="检查 run_dir/input-lock.json 与 run.json；旧 run 必须按原输入锁重建",
                    path="$.input_lock_digest",
                )
        except AppError as exc:
            # #2 last_error：失败的原因写回单，让详情能看到；不把失败当成 run 引用，也不改 state。
            now = _at(args)
            _best_effort_attempt(root, args.order_id, run_name, {
                **attempt, "state": "failed", "updated_at": now,
                "error": {"code": exc.code, "message": exc.message, "fix": exc.fix or ""},
            })
            failed = dict(doc)
            failed["last_error"] = {"code": exc.code, "message": exc.message, "fix": exc.fix or "", "at": now}
            failed["updated_at"] = now
            hist = list(doc.get("history") or [])
            hist.append({"at": now, "actor": _actor(args), "action": "run_failed", "detail": exc.code, "revision": rev})
            failed["history"] = hist
            try:
                if _check_order(failed).get("valid"):
                    write_json_atomic(path, failed, canonical=True)
            except Exception:
                pass  # 记错失败不能遮住原始错误
            raise
        if rendered is not None:
            if not isinstance(rendered.get("provenance"), dict):
                raise AppError("NF-EXPL-007", message="assemble 未返回 provenance（核心版本不同？）", fix="确认核心为 V6-03 版本")
            write_bytes_atomic(run_dir / "result.md", str(rendered.get("markdown", "")).encode("utf-8"))
            write_json_atomic(run_dir / "result.meta.json", rendered["meta"], canonical=True)
            write_json_atomic(run_dir / "provenance.json", rendered["provenance"], canonical=True)
        rel = run_dir.relative_to(root).as_posix()
        # 执行成功且全部产物已落盘，才把尝试标为 ready：这是 recovery 可安全补登记的唯一凭据。
        attempt = {**attempt, "state": "ready", "updated_at": _at(args),
                   "run_id": run_state.get("run_id"), "plan_digest": run_state.get("plan_digest"),
                   "lock_digest": run_state.get("lock_digest")}
        if input_lock_doc is not None:
            attempt["input_lock_digest"] = input_lock_doc.get("lock_digest")
        _best_effort_attempt(root, args.order_id, run_name, attempt)
        run_ref = {"run_id": run_state.get("run_id"), "revision": rev, "run_dir": rel,
                   "lock_digest": lock_doc.get("lock_digest")}
        if input_lock_doc is not None:
            run_ref["input_lock_digest"] = input_lock_doc.get("lock_digest")
            run_ref["input_lock_id"] = input_lock_doc.get("id")
        rec = {"order": doc, "run_ref": run_ref, "at": _at(args), "actor": _actor(args)}
        if expected is not None:
            rec["expected_revision"] = expected
        try:
            updated = core.call_ok("order-record-run", rec)
            write_json_atomic(path, updated["order"], canonical=True)
            _best_effort_attempt(root, args.order_id, run_name,
                                 {**attempt, "state": "recorded", "updated_at": _at(args)})
        except Exception as exc:
            raise AppError(
                "NF-ORD-001",
                message=f"run 已完成/已落盘，但写入生产单引用失败：{exc}。{_run_failure_note(run_dir, str(run_state.get('run_id')))}。",
                fix="保留该 run 目录；修复后跑 order recover-runs（ready 尝试幂等补登记一次）或从备份恢复生产单",
            ) from exc
        result = dict(updated)
        result["path"] = str(path)
        result["run"] = run_state
        result["run_ref"] = run_ref
        result["run_dir"] = str(run_dir)
        if reenter_contract is not None:
            content_len = len(str(rendered.get("markdown", "")).encode("utf-8"))
            try:
                reentry = core.call_ok("asset-ledger-reenter", {
                    "root": str(root), "provenance": rendered["provenance"],
                    "content_len": content_len, "contract": reenter_contract, "at": _at(args)})
            except AppError as exc:
                raise AppError(exc.code, message=f"run 已完成并登记，但把 provenance 回灌为候选资产失败：{exc.message}",
                               fix="保留该 run；修复后用 nf dev run --op asset-ledger-reenter 显式重试（同内容幂等）或换 contract",
                               path=exc.path) from exc
            result["reentry"] = reentry
        return _outcome(result)


def cmd_recover_runs(args) -> Outcome:
    """崩溃恢复：只把「执行+产物已就绪（journal state=ready/recorded）」的 run 登记回 released 订单。

    - 登记身份 = run_dir（attempt 目录）。run_id 由 plan_digest 派生，同一计划重跑会重复；
      不能因为 order.runs 已有同 run_id 就跳过新的 run_dir（否则崩溃重跑永远补不回）。
    - 无 journal 的旧 run 目录沿用旧语义（按 run.json 补登）。
    - journal=prepared/failed/损坏 → 进 uncertain，绝不自动写 order（留待人工核对）。
    - 已登记 run_dir 跳过；order 只写一次；重复调用零副作用（幂等）。
    """
    root = _root(args)
    oid = args.order_id
    path = _order_path(root, oid)
    at = _at(args)
    actor = _actor(args)
    with _locked(_orders_dir(root), oid):
        doc, check = _load_order(path)
        _guard_expected_digest(check, {"expected_digest": getattr(args, "expected_digest", None)})
        from .. import order_freeze as _freeze
        _freeze.guard_order_write(root, oid, doc, None, op="order-recover-runs")
        if doc.get("state") != "released":
            raise AppError("NF-ORD-002", message=f"state={doc.get('state')} 不允许 recovery；只对 released 的当前 revision 对账",
                           fix="先 release 当前 revision 再恢复未入单的 run", path="$.state")
        rev = int(doc.get("revision", 1))
        expected = getattr(args, "expected_revision", None)
        if expected is not None and expected != rev:
            raise AppError("NF-ORD-004", message=f"expected revision={expected}，实际 revision={rev}", path="$.revision")
        cur = doc
        known_dirs = {str(r.get("run_dir")) for r in (doc.get("runs") or []) if isinstance(r, dict)}
        recovered: list[dict] = []
        skipped: list[dict] = []
        uncertain: list[dict] = []
        recovered_names: list[str] = []
        base = root / "runs" / oid
        if base.is_dir():
            markers: dict[str, Path] = {}
            att_dir = base / ".attempts"
            if att_dir.is_dir():
                for ap in sorted(att_dir.glob("*.json")):
                    markers[ap.stem] = ap
            dir_names = {d.name for d in base.iterdir() if d.is_dir() and not d.name.startswith(".")}
            for name in sorted(dir_names | set(markers)):
                rundir = base / name
                rel = rundir.relative_to(root).as_posix()
                if rel in known_dirs:
                    continue
                rj = rundir / "run.json"
                attempt: dict[str, Any] | None = None
                ap = markers.get(name)
                if ap is not None:
                    try:
                        loaded = read_json(ap)
                    except AppError as exc:
                        uncertain.append({"run_dir": rel, "state": "unknown", "reason": "invalid attempt journal: " + exc.message})
                        continue
                    if not isinstance(loaded, dict) or loaded.get("schema") != _RUN_ATTEMPT_SCHEMA:
                        uncertain.append({"run_dir": rel, "state": "unknown", "reason": "invalid attempt journal schema"})
                        continue
                    attempt = loaded
                    if attempt.get("order_id") != oid:
                        skipped.append({"run_json": str(rj), "reason": "attempt journal belongs to another order"})
                        continue
                    if attempt.get("revision") != rev:
                        skipped.append({"run_json": str(rj), "reason": f"attempt revision={attempt.get('revision')} != current {rev}"})
                        continue
                    state = attempt.get("state")
                    if state not in ("ready", "recorded"):
                        uncertain.append({"run_dir": rel, "state": state,
                                          "reason": "run attempt is not committed to registration"})
                        continue
                if not rj.is_file():
                    if attempt is None:
                        continue  # 只有空 run 目录（无 journal、无 run.json）：没有可核对的东西
                    uncertain.append({"run_dir": rel, "state": attempt.get("state"), "reason": "run.json is missing"})
                    continue
                try:
                    rs = read_json(rj)
                except AppError as exc:
                    skipped.append({"run_json": str(rj), "reason": "invalid JSON: " + exc.message})
                    continue
                if not isinstance(rs, dict):
                    skipped.append({"run_json": str(rj), "reason": "not object"})
                    continue
                oref = rs.get("order_ref")
                if not isinstance(oref, dict) or oref.get("order_id") != oid:
                    skipped.append({"run_json": str(rj), "reason": "foreign/missing order_ref"})
                    continue
                if oref.get("revision") != rev:
                    skipped.append({"run_json": str(rj), "reason": f"order_ref revision={oref.get('revision')} != current {rev}"})
                    continue
                if attempt is not None and attempt.get("run_dir") not in (None, rel):
                    uncertain.append({"run_dir": rel, "state": attempt.get("state"), "reason": "attempt journal run_dir mismatch"})
                    continue
                rid = rs.get("run_id")
                if not isinstance(rid, str) or not rid:
                    skipped.append({"run_json": str(rj), "reason": "missing run_id"})
                    continue
                if attempt is None and "status" in rs and rs.get("status") not in ("completed", "stopped", "awaiting_gate"):
                    uncertain.append({"run_dir": rel, "state": "unknown", "reason": f"run status={rs.get('status')}"})
                    continue
                ref = {"run_id": rid, "revision": rev, "run_dir": rel}
                if isinstance(rs.get("lock_digest"), str) and rs.get("lock_digest"):
                    ref["lock_digest"] = rs.get("lock_digest")
                if isinstance(rs.get("input_lock_digest"), str) and rs.get("input_lock_digest"):
                    ref["input_lock_digest"] = rs.get("input_lock_digest")
                    if isinstance(rs.get("input_lock_id"), str) and rs.get("input_lock_id"):
                        ref["input_lock_id"] = rs.get("input_lock_id")
                try:
                    out = core.call_ok("order-record-run", {"order": cur, "run_ref": ref, "at": at, "actor": actor})
                except AppError as exc:
                    skipped.append({"run_json": str(rj), "reason": f"{exc.code}: {exc.message}"})
                    continue
                cur = out["order"]
                known_dirs.add(rel)
                recovered.append(ref)
                recovered_names.append(name)
        if recovered:
            write_json_atomic(path, cur, canonical=True)
            doc, check = cur, _check_order(cur)
            for name in recovered_names:
                ap = _attempt_file(root, oid, name)
                if not ap.is_file():
                    continue
                try:
                    obj = read_json(ap)
                except AppError:
                    continue
                if isinstance(obj, dict) and obj.get("schema") == _RUN_ATTEMPT_SCHEMA:
                    _best_effort_attempt(root, oid, name, {**obj, "state": "recorded", "updated_at": at})
        res = _result(doc, check, path)
        res["recovered"] = recovered
        res["skipped"] = skipped
        res["uncertain"] = uncertain
        return _outcome(res)


def cmd_resume(args) -> Outcome:
    """按订单最新 run 引用，复用 assemble-resume 继续（含 gate 确认）。"""
    root = _root(args)
    path = _order_path(root, args.order_id)
    with _locked(_orders_dir(root), args.order_id):
        doc, check = _load_order(path)
        _guard_expected_digest(check, {"expected_digest": getattr(args, "expected_digest", None)})
        state = check.get("state")
        if state != "released":
            raise AppError("NF-ORD-002", message=f"state={state} 不允许 resume；先 release", fix="先 release 当前 revision，再续 run", path="$.state")
        expected = getattr(args, "expected_revision", None)
        rev = int(doc.get("revision", 1))
        if expected is not None and expected != rev:
            raise AppError("NF-ORD-004", message=f"expected revision={expected}，实际 revision={rev}", path="$.revision")
        runs = doc.get("runs") or []
        if not runs:
            raise AppError("NF-ORD-007", message="生产单还没有 run 可续；先 order run", fix="先运行 python -m nf_app order run <id> --plan <plan.json>", path="$.runs")
        ref = runs[-1]
        run_dir = root / str(ref.get("run_dir"))
        run_json = run_dir / "run.json"
        if not run_json.is_file():
            raise AppError("NF-ORD-007", message=f"最新 run 的 run.json 不存在: {run_json}", fix="确认 run_dir 是否被移动；从备份恢复", path=str(run_json))
        try:
            rs = read_json(run_json)
        except AppError as exc:
            raise AppError("NF-ORD-007", message=f"run.json 不是合法 JSON: {run_json}: {exc.message}", path=str(run_json)) from exc
        oref = rs.get("order_ref") if isinstance(rs, dict) else None
        if not isinstance(oref, dict) or oref.get("order_id") != args.order_id or oref.get("revision") != ref.get("revision") or ref.get("run_id") != rs.get("run_id"):
            raise AppError("NF-ORD-007", message="最新 run 的 order_ref / run_id 与生产单引用不符（可能被移动/改写）", fix="核对 orders/<id>.json 的 run_ref 与 run_dir/run.json；不要混用另一单的 run", path=str(run_json))
        req: dict[str, Any] = {"run_dir": str(run_dir)}
        if getattr(args, "confirm_gate", False):
            req["confirm_gate"] = True
        if getattr(args, "recompute", False):
            req["recompute"] = True
        run_state = core.call_ok("assemble-resume", req)
        result = _result(doc, check, path)
        result["run"] = run_state
        result["run_ref"] = ref
        result["run_dir"] = str(run_dir)
        return _outcome(result)


def _find_run_ref(doc: dict, run_arg: str | None) -> dict:
    runs = [r for r in (doc.get("runs") or []) if isinstance(r, dict)]
    if not runs:
        raise AppError("NF-EXPL-008", message="生产单还没有 run 可解释；先 order run（带 --spec --inputs 生成 provenance）",
                       fix="用 order run <id> --plan ... --spec ... --inputs ... 生成带 provenance 的 run", path="$.runs")
    if not run_arg or run_arg == "latest":
        return runs[-1]
    if run_arg.isdigit():
        cand = [r for r in runs if str(r.get("revision")) == run_arg]
        if cand:
            return cand[-1]
    for r in runs:
        if r.get("run_id") == run_arg:
            return r
    raise AppError("NF-EXPL-008", message=f"找不到 run_id={run_arg} 的 run", fix="用 order show 看 runs[] 里的 run_id", path="$.runs")


def _source_card_human(card: dict) -> str:
    a = card.get("anchor") or {}
    mod = card.get("module")
    modtxt = (str(mod.get("id")) + "@" + str(mod.get("version"))) if isinstance(mod, dict) else "—"
    slots = ",".join(str(s.get("slot")) for s in (card.get("slots") or [])) or "—"
    assets = ",".join(str(x.get("key")) for x in (card.get("assets") or [])) or "—"
    variables = ",".join(str(v.get("name")) for v in (card.get("variables") or [])) or "—"
    steps = ",".join(str(t.get("step")) for t in (card.get("transforms") or [])) or "—"
    gate = card.get("gate")
    gtxt = (str(gate.get("step")) + " " + str(gate.get("prompt"))) if isinstance(gate, dict) else "—"
    lines = [
        f"来源卡 {card.get('fragment_id')} · {card.get('artifact')} [{a.get('start')},{a.get('end')}) · text_digest={str(a.get('text_digest'))[:12]}…",
        f"槽 {slots} · 模块 {modtxt} · 资产 {assets} · 变量 {variables} · 变换 {steps} · 门 {gtxt}",
        "quote: " + str(a.get("quote", "")).replace("\n", "\\n")[:160],
        f"provenance_digest: {card.get('provenance_digest')}",
    ]
    for g in (card.get("gaps") or []):
        lines.append(f"gap {g.get('code')}: {g.get('message')}")
    return "\n".join(lines)


def _coverage_human(cov: dict) -> str:
    total = cov.get("total", 0)
    explained = cov.get("explained", 0)
    pct = 100 if not total else round(100 * explained / total, 1)
    lines = [f"覆盖 {explained}/{total}（{pct}%） · unexplained {len(cov.get('unexplained') or [])} · provenance_digest {cov.get('provenance_digest')}"]
    for f in (cov.get("fragments") or []):
        lines.append(f"{f.get('fragment_id')} · {f.get('artifact')} [{f.get('start')},{f.get('end')}) · {f.get('slot') or '-'} · {f.get('generated_by')}")
    return "\n".join(lines)


def _state_human(st: dict) -> str:
    b = st.get("blocked_step") or {}
    gt = st.get("gate") or {}
    return "\n".join([
        f"run {st.get('run_id')} · status={st.get('status')} · next={st.get('next')}",
        f"卡在 {b.get('step') or '—'}（{b.get('executor') or '—'}） · gate prompt={b.get('prompt', gt.get('prompt'))} block_on={b.get('block_on', gt.get('block_on'))}",
        f"已产出步 {st.get('produced_steps')} · 未产出步 {st.get('not_produced_steps')}",
        str(st.get("note", "")),
    ])


def _run_dir_of(root: Path, ref: dict) -> Path:
    return root / str(ref.get("run_dir"))


def cmd_explain(args) -> Outcome:
    """V6-03：读 run_dir 的 provenance.json → 来源卡/覆盖清单/状态解释（只读）。"""
    root = _root(args)
    doc, _check = _load_order(_order_path(root, args.order_id))
    ref = _find_run_ref(doc, getattr(args, "run", None))
    run_dir = _run_dir_of(root, ref)
    run_json = run_dir / "run.json"
    if not run_json.is_file():
        raise AppError("NF-EXPL-008", message=f"run 的 run.json 不存在: {run_json}", fix="确认 run_dir 是否被移动；从备份恢复", path=str(run_json))
    run_state = read_json(run_json)
    plan_path = run_dir / "plan.json"
    plan = read_json(plan_path) if plan_path.is_file() else None
    if getattr(args, "state", False):
        if plan is None:
            raise AppError("NF-EXPL-007", message="run 目录缺 plan.json，无法解释状态", fix="确认 run_dir 完整", path=str(plan_path))
        res = core.call_ok("assemble-explain-state", {"run": run_state, "plan": plan})
        return Outcome(result=res, human=_state_human(res))
    prov_path = run_dir / "provenance.json"
    if not prov_path.is_file():
        raise AppError("NF-EXPL-007", message=f"该 run 没有 provenance: {prov_path}",
                       fix="order run 时带 --spec/--inputs 生成带 provenance 的产物（或用 --state 看门/失败解释）", path=str(prov_path))
    prov = read_json(prov_path)
    req: dict[str, Any] = {"provenance": prov, "order": doc, "run": run_state}
    if plan is not None:
        req["plan"] = plan
    art = prov.get("artifact") if isinstance(prov, dict) else None
    if isinstance(art, str) and (run_dir / art).is_file():
        req["artifact"] = (run_dir / art).read_text(encoding="utf-8")
    if getattr(args, "list", False):
        res = core.call_ok("assemble-explain", req)
        return Outcome(result=res, human=_coverage_human(res))
    fid = getattr(args, "fragment", None)
    if not fid:
        raise AppError("NF-E-003", message="order explain 需要 --fragment <id> 或 --list / --state", fix="先 --list 看 fragment_id")
    req["fragment_id"] = fid
    res = core.call_ok("assemble-explain", req)
    return Outcome(result=res, human=_source_card_human(res))


def cmd_explain_check(args) -> Outcome:
    root = _root(args)
    doc, _check = _load_order(_order_path(root, args.order_id))
    ref = _find_run_ref(doc, getattr(args, "run", None))
    run_dir = _run_dir_of(root, ref)
    prov_path = run_dir / "provenance.json"
    if not prov_path.is_file():
        raise AppError("NF-EXPL-007", message=f"该 run 没有 provenance: {prov_path}", fix="order run 时带 --spec/--inputs 生成", path=str(prov_path))
    prov = read_json(prov_path)
    req: dict[str, Any] = {"provenance": prov, "order": doc}
    if (run_dir / "run.json").is_file(): req["run"] = read_json(run_dir / "run.json")
    if (run_dir / "plan.json").is_file(): req["plan"] = read_json(run_dir / "plan.json")
    art = prov.get("artifact") if isinstance(prov, dict) else None
    if isinstance(art, str) and (run_dir / art).is_file():
        req["artifact"] = (run_dir / art).read_text(encoding="utf-8")
    res = core.call_ok("assemble-explain-check", req)
    if not res.get("ok"):
        issues = res.get("issues") or []
        first = issues[0] if issues else {}
        raise AppError(first.get("code") or "NF-EXPL-004",
                       message=str(first.get("message") or "explain-check 失败"),
                       fix=str(first.get("fix") or "按 path 修复 provenance 或重新生成"),
                       path=first.get("path"),
                       result=res)
    human = f"explain-check verdict={res.get('verdict')} · issues {len(res.get('issues') or [])} · coverage {res.get('coverage')}"
    return Outcome(result=res, human=human)


# ---- V6-06 从目标倒推：nf-order-proposal/1 ----

def _read_file_text(path_arg: str, what: str) -> str:
    p = Path(path_arg)
    if not p.is_file():
        raise AppError("NF-E-004", message=f"{what}文件不存在: {p}",
                       fix="给存在的文件路径", path=str(p))
    try:
        return p.read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-E-004", message=f"{what}读不到: {p}: {exc}",
                       fix="检查文件权限/编码（UTF-8）", path=str(p)) from exc


def _read_file_json(path_arg: str, what: str, code: str = "NF-GOAL-001") -> Any:
    p = Path(path_arg)
    if not p.is_file():
        raise AppError("NF-E-004", message=f"{what}文件不存在: {p}",
                       fix="给存在的文件路径", path=str(p))
    try:
        return read_json(p)
    except AppError as exc:
        raise AppError(code, message=f"{what}不是合法 JSON: {exc.message}",
                       fix="按 path 修 JSON 后重试", path=str(p)) from exc


def from_goal_for_payload(*, sample: str | None, spec: Any | None = None,
                          sample_name: str = "sample.md",
                          form: str | None = None, format: str | None = None,
                          profile: str | None = None, candidates: Any | None = None,
                          title: str | None = None) -> dict:
    """V6-06：sample/spec → nf-order-proposal/1（纯核心 op；不写 store）。MCP 复用本函数。"""
    req: dict[str, Any] = {"sample_name": sample_name}
    if sample is not None:
        req["sample"] = sample
    if spec is not None:
        req["spec"] = spec
    if form:
        req["form"] = form
    if format:
        req["format"] = format
    if profile:
        req["profile"] = profile
    if candidates is not None:
        req["candidates"] = candidates
    if title:
        req["title"] = title
    return core.call_ok("order-from-goal", req)


def _proposal_human(p: dict) -> str:
    goal = p.get("goal") or {}
    reqs = p.get("requirements") or []
    st = {"proposed": 0, "confirmed": 0, "rejected": 0, "unknown": 0}
    for r in reqs:
        k = str(r.get("status") or "")
        if k in st:
            st[k] += 1
    confirmed = st["confirmed"]
    head = "已确认，可建单" if confirmed and st["proposed"] == 0 and st["unknown"] == 0 else "未确认（还不能建单）"
    lines = [
        f"从目标倒推提案 · {head} · proposed {st['proposed']} / confirmed {st['confirmed']} / rejected {st['rejected']} / unknown {st['unknown']}",
        f"proposal_digest: {p.get('proposal_digest')}",
        f"目标：{goal.get('statement')}（origin={goal.get('origin')}）",
    ]
    inputs = p.get("inputs_needed") or []
    req_inputs = [i for i in inputs if i.get("required")]
    lines.append(f"要准备什么（{len(inputs)} 项；必填 {len(req_inputs)} 项）:")
    for i in inputs[:12]:
        flag = "必填" if i.get("required") else "可选"
        lines.append(f"  - [{flag}] {i.get('slot')} · {i.get('hint')} · digest={i.get('digest')} · 为什么：{i.get('why')}")
    if len(inputs) > 12:
        lines.append(f"  … 另有 {len(inputs) - 12} 项（看 --json）")
    for r in reqs[:12]:
        ev = r.get("evidence") or []
        lines.append(f"需求 {r.get('id')} [{r.get('status')}/{r.get('origin')}/{r.get('kind')}] {r.get('statement')} · evidence {len(ev)} · 怎么验：{r.get('verification')}")
    if len(reqs) > 12:
        lines.append(f"  … 另有 {len(reqs) - 12} 条 requirement（看 --json）")
    for c in p.get("candidate_paths") or []:
        lines.append(f"候选路径 {c.get('kind')}:{c.get('id')} fit={c.get('fit')} selected={c.get('selected')} · {c.get('why')} · 缺 {c.get('missing')}")
    for g in p.get("gaps") or []:
        lines.append(f"gap {g.get('id')} [{g.get('kind')}] {g.get('path')} · {g.get('message')} → {g.get('fix')}")
    lines.append("下一步：order proposal-edit <proposal.json> --accept <req> … / --confirm-all；再 order from-proposal <proposal.json> --id po_…")
    return "\n".join(lines)


def _write_json_out(path_arg: str, value: Any) -> str:
    p = Path(path_arg)
    try:
        write_bytes_atomic(p, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    except OSError as exc:
        raise AppError("NF-E-004", message=f"写不出 --out 文件: {p}: {exc}",
                       fix="给可写路径", path=str(p)) from exc
    return str(p)


def cmd_from_goal(args) -> Outcome:
    """V6-06 只读分析：目标样张 / nf-md-spec → nf-order-proposal/1（不写 store）。"""
    sample_path = getattr(args, "sample", None)
    spec_path = getattr(args, "spec", None)
    sample = None
    sample_name = "sample.md"
    if sample_path:
        sample = _read_file_text(sample_path, "样张")
        sample_name = Path(sample_path).name or "sample.md"
    spec = _read_file_json(spec_path, "交付规格 spec") if spec_path else None
    candidates = None
    candidates_path = getattr(args, "candidates", None)
    if candidates_path:
        candidates = _read_file_json(candidates_path, "候选路径 candidates")
        if not isinstance(candidates, list):
            raise AppError("NF-GOAL-001", message="candidates 文件必须是 JSON 数组",
                           fix="给 [{kind,id,version?,digest?,form?,why?,missing?}, …]", path="$")
    proposal = from_goal_for_payload(
        sample=sample, spec=spec, sample_name=sample_name,
        form=getattr(args, "form", None), format=getattr(args, "format", None),
        profile=getattr(args, "profile", None), candidates=candidates,
        title=getattr(args, "title", None),
    )
    out = getattr(args, "out", None)
    if out:
        _write_json_out(out, proposal)
    return Outcome(result=proposal, human=_proposal_human(proposal))


def cmd_proposal_edit(args) -> Outcome:
    """V6-06 逐条改/确认：读 proposal → edits → 重算 proposal_digest 的新 proposal。"""
    proposal = _read_file_json(args.proposal, "提案 proposal", "NF-GOAL-003")
    if not isinstance(proposal, dict):
        raise AppError("NF-GOAL-003", message="提案顶层必须是 JSON object", path="$")
    edits: list[dict] = []
    edits_path = getattr(args, "edits", None)
    if edits_path:
        more = _read_file_json(edits_path, "edits")
        if not isinstance(more, list):
            raise AppError("NF-GOAL-006", message="edits 文件必须是 JSON 数组", path="$")
        edits.extend(more)
    for rid in getattr(args, "accept", None) or []:
        edits.append({"op": "accept", "id": rid})
    for rid in getattr(args, "reject", None) or []:
        edits.append({"op": "reject", "id": rid})
    if getattr(args, "confirm_all", False):
        edits.append({"op": "confirm_all"})
    if getattr(args, "select_path", None) is not None:
        edits.append({"op": "select_path", "index": args.select_path})
    if getattr(args, "clear_path", False):
        edits.append({"op": "select_path", "index": None})
    if not edits:
        raise AppError("NF-E-003", message="没有编辑指令：至少给 --edits/--accept/--reject/--confirm-all/--select-path 之一",
                       fix="例：order proposal-edit p.json --confirm-all --out p.confirmed.json", path="$")
    new = core.call_ok("order-proposal-edit", {"proposal": proposal, "edits": edits})
    out = getattr(args, "out", None)
    if out:
        _write_json_out(out, new)
    return Outcome(result=new, human=_proposal_human(new))


def create_draft_from_proposal(root: Path, proposal: dict, *, order_id: str | None = None,
                               title: str | None = None, at: str | None = None,
                               actor: str = "user", sample: str | None = None,
                               spec: dict | None = None, delivery_form: str | None = None,
                               form_version: str | None = None) -> dict:
    """由已确认提案落一份 draft 到 order store（不 release、不 run）。CLI 与 MCP 共用。

    V6-29：delivery_form 给定时按注册表选择并归档；未给（旧调用方）走显式 legacy 兼容。
    """
    if not isinstance(proposal, dict):
        raise AppError("NF-GOAL-003", message="提案顶层必须是 JSON object", path="$")
    oid = order_id or _new_order_id(root)
    _check_id(oid)
    req: dict[str, Any] = {
        "proposal": proposal, "id": oid, "at": at or now_iso(), "actor": actor, "root": str(root),
    }
    if delivery_form:
        req["delivery_form"] = {"id": delivery_form, **({"version": form_version} if form_version else {})}
    else:
        req["legacy"] = True
    if title:
        req["title"] = title
    if sample is not None:
        req["sample"] = sample
    if spec is not None:
        req["spec"] = spec
    result = core.call_ok("order-from-proposal", req)
    doc = result.get("order")
    if not isinstance(doc, dict):
        raise AppError("NF-GOAL-007", message="order-from-proposal 未返回 order", fix="核对核心版本")
    path = _order_path(root, oid)
    orders_dir = _orders_dir(root)
    ensure_dir(orders_dir)
    with _locked(orders_dir, oid):
        if path.exists():
            raise AppError("NF-ORD-009", message=f"生产单已存在: {path}",
                           fix="换一个 --id，或用 order show 查看已有单", path=str(path))
        write_json_atomic(path, doc, canonical=True)
    check = _check_order(doc)
    if not check.get("valid"):
        first = (check.get("issues") or [{}])[0]
        raise AppError("NF-GOAL-007", message=f"建单结果不合法: {first.get('message')}",
                       fix="按 path 修 proposal 后重试", path=first.get("path"))
    out = _result(doc, check, path)
    out["proposal_digest"] = result.get("proposal_digest") or proposal.get("proposal_digest")
    return out


def cmd_from_proposal(args) -> Outcome:
    """V6-06 一键建单：已确认 proposal → nf-production-order/1 draft（不 release、不 run）。"""
    root = _root(args)
    proposal = _read_file_json(args.proposal, "提案 proposal", "NF-GOAL-003")
    if not isinstance(proposal, dict):
        raise AppError("NF-GOAL-003", message="提案顶层必须是 JSON object", path="$")
    sample = _read_file_text(args.sample, "样张") if getattr(args, "sample", None) else None
    spec = _read_file_json(args.spec, "交付规格 spec") if getattr(args, "spec", None) else None
    out = create_draft_from_proposal(
        root, proposal,
        order_id=getattr(args, "order_id", None),
        title=getattr(args, "title", None),
        at=_at(args), actor=_actor(args), sample=sample, spec=spec,
        delivery_form=getattr(args, "delivery_form", None), form_version=getattr(args, "form_version", None),
    )
    oid = out["order"]["id"]
    doc = out["order"]
    preflight_line = ""
    plan_arg = getattr(args, "plan", None)
    if plan_arg:
        plan_doc = _read_file_json(plan_arg, "装配计划 plan", "NF-CAN-002")
        if not isinstance(plan_doc, dict):
            raise AppError("NF-CAN-002", message="装配计划顶层必须是 JSON object", path="$")
        args.order_id = oid
        cb = can_build_for_payload(args, plan_doc, _load_inventory(args))
        dry = dry_run_for_payload(args, plan_doc)
        out["preflight"] = {"can_build": cb, "dry_run": dry}
        preflight_line = (f"\npreflight: can_build verdict={cb.get('verdict')} "
                          f"· dry_run verdict={dry.get('verdict')}（草稿预检，不授权 run）")
    human = "\n".join([
        f"已从提案建出 draft 生产单 {oid}（state=draft，未 release / 未 run）",
        f"path: {out.get('path')}",
        f"proposal_digest: {out['proposal_digest']}",
        f"inputs: {len(doc.get('inputs') or [])}（digest 均为 null：按「要准备什么」补）",
        f"recipe: {doc.get('recipe')}",
        "下一步：order edit 绑输入/digest → order release → order can-build / dry-run → order run",
    ]) + preflight_line
    return Outcome(result=out, human=human)
