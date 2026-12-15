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
from ..io_utils import ensure_dir, read_json, write_bytes_atomic, write_json_atomic
from .common import Outcome, now_iso

_ID_RE = re.compile(r"^po_[a-z0-9][a-z0-9-]{1,62}$")
_STATES = ("draft", "released", "closed", "archived")


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("NFSTUDIO_HOME")
    if env.strip():
        return Path(env).expanduser().resolve()
    local = os.environ.get("LOCALAPPDATA")
    if local.strip():
        return (Path(local) / "NFStudio").resolve()
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg.strip():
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
    """独占锁：O_CREAT|O_EXCL 建 <id>.lock；拿不到就说明有另一个写者。"""
    ensure_dir(orders_dir)
    lock_path = orders_dir / f"{order_id}.lock"
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise AppError(
            "NF-ORD-008",
            message=f"生产单 {order_id} 正被另一个写入者锁住: {lock_path}",
            fix="等另一个写入者完成；若确认是残留锁，删除该 .lock 后重试",
            path=str(lock_path),
        ) from exc
    except OSError as exc:
        raise AppError("NF-E-004", message=f"创建生产单锁失败: {lock_path}: {exc}", fix="检查数据根权限") from exc
    try:
        payload = json.dumps({"pid": os.getpid(), "at": now_iso()}, ensure_ascii=False).encode("utf-8")
        os.write(fd, payload)
    finally:
        os.close(fd)
    try:
        yield lock_path
    finally:
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass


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
    return "\n".join([
        f"{prefix} {view.get('id')} · {view.get('state')} · revision {view.get('revision')}",
        f"title: {view.get('title')}",
        f"next_action: {view.get('next_action')}",
        f"latest_run: {view.get('latest_run')}",
    ])


def _outcome(res: dict) -> Outcome:
    return Outcome(result=res, human=_human(res))


def _mutate(root: Path, order_id: str, op: str, extra: dict[str, Any]) -> dict:
    """锁内完成：读 → 核心 op → 原子写。expected_revision 不一致时由核心报 NF-ORD-004。"""
    path = _order_path(root, order_id)
    orders_dir = _orders_dir(root)
    if not path.is_file():
        raise AppError("NF-ORD-006", message=f"生产单不存在: {path}", fix="用 nf_app order list 查看已有 id", path=str(path))
    with _locked(orders_dir, order_id):
        doc, _check = _load_order(path)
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
        req = {"id": order_id, "title": title, "at": _at(args), "actor": _actor(args)}
        if patch is not None:
            req["patch"] = patch
        result = core.call_ok("order-new", req)
        write_json_atomic(path, result["order"], canonical=True)
        result["path"] = str(path)
        return _outcome(result)


def _revision_path(root: Path, order_id: str, revision: int) -> Path:
    return _orders_dir(root) / "revisions" / order_id / f"r{revision}.json"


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
    return _outcome(_mutate(root, args.order_id, "order-edit", extra))


def _transition(args, op: str, extra: dict[str, Any] | None = None) -> Outcome:
    root = _root(args)
    req = {"at": _at(args), "actor": _actor(args), **(extra or {})}
    if getattr(args, "expected_revision", None) is not None:
        req["expected_revision"] = args.expected_revision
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
    compare = _compare_with_run(dry, Path(args.compare)) if getattr(args, "compare", None) else None
    if compare is not None:
        result = {"schema": "nf-dry-run-compare-view/1", "dry_run": dry, "compare": compare}
    else:
        result = dry
    return Outcome(result=result, human=_dry_run_human(dry, compare))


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


def cmd_run(args) -> Outcome:
    """released 生产单 → 复用 assemble-run 跑一次；成功才把 run_ref 追加进 order。"""
    root = _root(args)
    path = _order_path(root, args.order_id)
    expected = getattr(args, "expected_revision", None)
    with _locked(_orders_dir(root), args.order_id):
        doc, check = _load_order(path)
        state = check.get("state")
        if state != "released":
            raise AppError("NF-ORD-002", message=f"state={state} 不允许 run；先 release", fix="先 release，或在 draft 改完后 release 再 run", path="$.state")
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
        run_dir = _next_run_dir(root, args.order_id, rev)
        req = {
            "plan": plan,
            "mode": args.mode,
            "run_dir": str(run_dir),
            "order_ref": {"order_id": args.order_id, "revision": rev},
        }
        if from_digest is not None:
            req["preflight_digest"] = from_digest
        if getattr(args, "until", None) is not None:
            req["until"] = args.until
        try:
            run_state = core.call_ok("assemble-run", req)
        except AppError as exc:
            # #2 last_error：失败的原因写回单，让详情能看到；不把失败当成 run 引用，也不改 state。
            now = _at(args)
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
        run_ref = {"run_id": run_state.get("run_id"), "revision": rev, "run_dir": rel}
        rec = {"order": doc, "run_ref": run_ref, "at": _at(args), "actor": _actor(args)}
        if expected is not None:
            rec["expected_revision"] = expected
        try:
            updated = core.call_ok("order-record-run", rec)
            write_json_atomic(path, updated["order"], canonical=True)
        except Exception as exc:
            raise AppError(
                "NF-ORD-001",
                message=f"run 已完成/已落盘，但写入生产单引用失败：{exc}。{_run_failure_note(run_dir, str(run_state.get('run_id')))}。",
                fix="保留该 run 目录；修复后重试 order-record-run 或从备份恢复生产单",
            ) from exc
        result = dict(updated)
        result["path"] = str(path)
        result["run"] = run_state
        result["run_ref"] = run_ref
        result["run_dir"] = str(run_dir)
        return _outcome(result)


def cmd_recover_runs(args) -> Outcome:
    """崩溃恢复：扫 runs/<id>/*/run.json 中带本单 order_ref 但未入 order.runs 的 run，逐条补齐。

    只在 released 且 order_ref.revision == 当前 revision 时入单；重复/别的单/revision 不符进 skipped。
    幂等：已登记 run_dir / run_id 不再加。
    """
    root = _root(args)
    oid = args.order_id
    path = _order_path(root, oid)
    at = _at(args)
    actor = _actor(args)
    with _locked(_orders_dir(root), oid):
        doc, check = _load_order(path)
        if doc.get("state") != "released":
            raise AppError("NF-ORD-002", message=f"state={doc.get('state')} 不允许 recovery；只对 released 的当前 revision 对账",
                           fix="先 release 当前 revision 再恢复未入单的 run", path="$.state")
        rev = int(doc.get("revision", 1))
        cur = doc
        known_dirs = {str(r.get("run_dir")) for r in (doc.get("runs") or []) if isinstance(r, dict)}
        known_ids = {str(r.get("run_id")) for r in (doc.get("runs") or []) if isinstance(r, dict)}
        recovered: list[dict] = []
        skipped: list[dict] = []
        base = root / "runs" / oid
        if base.is_dir():
            for rj in sorted(base.glob("*/run.json")):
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
                rel = rj.parent.relative_to(root).as_posix()
                if rel in known_dirs:
                    continue
                rid = rs.get("run_id")
                if rid in known_ids:
                    skipped.append({"run_json": str(rj), "reason": "duplicate run_id already in order.runs"})
                    continue
                if oref.get("revision") != rev:
                    skipped.append({"run_json": str(rj), "reason": f"order_ref revision={oref.get('revision')} != current {rev}"})
                    continue
                ref = {"run_id": rid, "revision": rev, "run_dir": rel}
                try:
                    out = core.call_ok("order-record-run", {"order": cur, "run_ref": ref, "at": at, "actor": actor})
                except AppError as exc:
                    skipped.append({"run_json": str(rj), "reason": f"{exc.code}: {exc.message}"})
                    continue
                cur = out["order"]
                known_dirs.add(rel)
                known_ids.add(str(rid))
                recovered.append(ref)
        if recovered:
            write_json_atomic(path, cur, canonical=True)
            doc, check = cur, _check_order(cur)
        res = _result(doc, check, path)
        res["recovered"] = recovered
        res["skipped"] = skipped
        return _outcome(res)


def cmd_resume(args) -> Outcome:
    """按订单最新 run 引用，复用 assemble-resume 继续（含 gate 确认）。"""
    root = _root(args)
    path = _order_path(root, args.order_id)
    with _locked(_orders_dir(root), args.order_id):
        doc, check = _load_order(path)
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
