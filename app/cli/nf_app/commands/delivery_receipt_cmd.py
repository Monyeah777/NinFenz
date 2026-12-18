"""V7-08 交付回执/再交付 CLI：nf delivery-receipt deliver|redeliver|list|show|status|verify。

全部走 app/cli/nf_app/delivery_receipt.py 纯 Python 引擎（不新增 Rust op / MCP 工具 / Studio 页）。
deliver/redeliver 必须 --confirm + 非空 --reason + 具名人类 --by；show/list/status/verify 只读。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from .. import delivery_receipt as dr
from ..errors import AppError
from .common import Outcome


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


def _manifest_arg(value: str | None) -> tuple[Any, str | None]:
    """--manifest：内联 JSON、@文件、-（stdin）或存在的 .json 文件路径；返回 (obj, 默认 base_dir)。"""
    if value is None:
        return None, None
    text = str(value)
    try:
        if text == "-":
            return json.loads(sys.stdin.read()), None
        if text.startswith("@"):
            mp = Path(text[1:])
            return json.loads(mp.read_text(encoding="utf-8")), str(mp.resolve().parent)
        mp = Path(text)
        if mp.is_file():
            return json.loads(mp.read_text(encoding="utf-8")), str(mp.resolve().parent)
        return json.loads(text), None
    except (OSError, ValueError) as exc:
        raise AppError("NF-DLR-011", message=f"--manifest 不是合法交付清单 JSON: {exc}",
                       fix="--manifest 传 [{path,digest?,bytes?,role?}, ...] 或 {\"files\": [...]}：内联 JSON、@文件、-（stdin）或存在的清单文件路径（@文件/-/内联须另给 --base-dir）",
                       path="$.manifest") from exc


def _short(v: Any, n: int = 140) -> str:
    try:
        s = json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        s = repr(v)
    return s if len(s) <= n else s[: n - 1] + "…"


def _by(p: dict) -> str:
    return f"{p.get('name')}<{p.get('id')}>" + (f" role={p.get('role')}" if p.get("role") else "")


def cmd_deliver(args) -> Outcome:
    manifest_obj, manifest_base = _manifest_arg(getattr(args, "manifest", None))
    base_dir = getattr(args, "base_dir", None) or manifest_base
    res = dr.deliver_receipt(_root(args), args.order_id, directory=getattr(args, "dir", None), manifest=manifest_obj,
                             base_dir=base_dir, reason=getattr(args, "reason", ""), by=getattr(args, "by", None),
                             by_name=getattr(args, "principal_name", None), role=getattr(args, "role", None),
                             receiver=getattr(args, "receiver", None), note=getattr(args, "note", None),
                             at=getattr(args, "at", None), confirm=bool(getattr(args, "confirm", False)),
                             receipt_id=getattr(args, "receipt_id", None))
    rec = res["receipt"]
    by = res["delivered_by"]
    lines = [
        f"已交付生产单 {res['order_id']} · 回执 {res['receipt_id']} · seq={res['seq']} · action=delivered（receipt_written=True，order_written=False，files_written=False）",
        f"绑定订单版本：state={res['order_state_at_delivery']} revision={res['order_revision']} order_digest={res['order_digest']}",
        f"交付文件 files={res['files_count']} total_bytes={res['total_bytes']} files_digest={res['files_digest']}",
        f"delivered_at={res['delivered_at']} · delivered_by={_by(by)} · reason={rec['reason']!r} · receiver={rec['receiver']!r}",
        f"receipt_digest={res['receipt_digest']} · path: {res['path']}",
    ]
    for f in rec["files"]:
        lines.append(f"  file {f['path']} · bytes={f['bytes']} · sha256={f['digest']}" + (f" · role={f['role']}" if f.get("role") else ""))
    return Outcome(result=res, human="\n".join(lines))


def cmd_redeliver(args) -> Outcome:
    res = dr.redeliver_receipt(_root(args), args.receipt_id, reason=getattr(args, "reason", ""),
                               by=getattr(args, "by", None), by_name=getattr(args, "principal_name", None),
                               role=getattr(args, "role", None), receiver=getattr(args, "receiver", None),
                               note=getattr(args, "note", None), at=getattr(args, "at", None),
                               confirm=bool(getattr(args, "confirm", False)),
                               new_receipt_id=getattr(args, "new_receipt_id", None))
    rec = res["receipt"]
    lines = [
        f"已重发交付回执 {res['receipt_id']} · seq={res['seq']} · redelivery_of={res['redelivery_of']} · action=redelivered",
        f"同一订单版本/同一文件内容：order={res['order_id']} revision={res['order_revision']} order_digest={res['order_digest']} files_digest={res['files_digest']}",
        f"delivered_at={res['delivered_at']} · delivered_by={_by(res['delivered_by'])} · reason={rec['reason']!r} · receiver={rec['receiver']!r}",
        f"旧回执/订单/文件未改：old_receipt_written=False order_written=False files_written=False · 旧回执 {res['redelivery_of']} 仍可查",
        f"receipt_digest={res['receipt_digest']} · path: {res['path']}",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = dr.list_receipts(_root(args), order_id=getattr(args, "order", None))
    lines = []
    for s in res["receipts"]:
        lines.append(f"{s['receipt_id']} · seq={s['seq']} · order={s['order_id']} · rev={s['order_revision']}/{s['order_state_at_delivery']} · "
                     f"files={s['files_count']} bytes={s['total_bytes']} · digest={s['order_digest'][:12]}… · by={_by(s['delivered_by'])} · at={s['delivered_at']} · redelivery_of={s['redelivery_of']}")
    for i in res.get("invalid") or []:
        lines.append(f"INVALID {i.get('file') or i.get('order_id')}: {(i.get('error') or {}).get('code')} {(i.get('error') or {}).get('message')}")
    if not lines:
        lines = ["（还没有交付回执）"]
    lines.append(f"total={res['total']} valid={res['valid_count']} invalid={res['invalid_count']} list_digest={res['list_digest']}")
    return Outcome(result=res, human="\n".join(lines))


def _status_lines(status: dict) -> list[str]:
    latest = status.get("latest_receipt")
    head = (f"status: order={status['order_id']} → {status['state']} · 当前稿={status['current_order_id']} revision={status['current_order_revision']} "
            f"state={status['current_order_state']} digest={status['current_order_digest']} branch_adopted={status['branch_adopted']}")
    lines = [head]
    if latest:
        lines.append(f"latest_receipt={latest['id']} seq={latest['seq']} order={latest['order_id']} revision={latest['order_revision']} "
                     f"digest={latest['order_digest']} at={latest['delivered_at']} by={_by(latest['delivered_by'])} redelivery_of={latest['redelivery_of']}")
    lines.append(status["explain"])
    for c in status.get("changes") or []:
        lines.append(f"  change {c['path']} ({c['kind']}): old={_short(c.get('old'), 90)} → new={_short(c.get('new'), 90)}")
    return lines


def cmd_status(args) -> Outcome:
    res = dr.delivery_status(_root(args), args.order_id)
    return Outcome(result=res, human="\n".join(_status_lines(res)))


def cmd_show(args) -> Outcome:
    res = dr.show_receipt(_root(args), args.ref, base_dir=getattr(args, "base_dir", None))
    if res["schema"] == dr.SHOW_SCHEMA:
        rec = res["receipt"]
        lines = [
            f"交付回执 {res['receipt_id']} · order={res['order_id']} · seq={res['seq']} · verified={res['verified']}",
            f"绑定订单版本：revision={rec['order_revision']} state={rec['order_state_at_delivery']} order_digest={rec['order_digest']}",
            f"delivered_at={rec['delivered_at']} · delivered_by={_by(rec['delivered_by'])} · reason={rec['reason']!r} · receiver={rec['receiver']!r} · note={rec['note']!r}",
            f"files={len(rec['files'])} files_digest={rec['files_digest']} · source_root={rec['source_root']}",
            f"redelivery_of={rec['redelivery_of']} · receipt_digest={rec['receipt_digest']}（复算一致）",
            "checks: " + ", ".join(f"{k}={v}" for k, v in res["checks"].items()),
        ]
        for f in rec["files"]:
            lines.append(f"  file {f['path']} · bytes={f['bytes']} · sha256={f['digest']}" + (f" · role={f['role']}" if f.get("role") else ""))
        for m in res["files_check"].get("mismatches") or []:
            lines.append(f"  FILES MISMATCH {m.get('path')}: {m.get('reason')} expected={m.get('expected_digest')} actual={m.get('actual_digest')}")
        for i in res["order_check"].get("issues") or []:
            lines.append(f"  ORDER ISSUE {i.get('code')} {i.get('path')}: {i.get('message')}")
        lines.append(f"previous_receipt_id={res['previous_receipt_id']} next_receipt_id={res['next_receipt_id']} chain_length={res['chain_length']} · path: {res['path']}")
        return Outcome(result=res, human="\n".join(lines))
    lines = [f"order {res['order_id']} 的交付回执：total={res['total']} · latest_receipt_id={res['latest_receipt_id']} · verified={res['verified']} files_all_ok={res['files_all_ok']}"]
    for s in res["receipts"]:
        lines.append(f"  {s['receipt_id']} · seq={s['seq']} · rev={s['order_revision']}/{s['order_state_at_delivery']} · files={s['files_count']} · by={_by(s['delivered_by'])} · at={s['delivered_at']} · redelivery_of={s['redelivery_of']} · files_ok={s['files_ok']} order_ok={s['order_ok']}")
    if not res["receipts"]:
        lines.append("  （还没有交付回执）")
    lines.extend("  " + x for x in _status_lines(res["status"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = dr.verify_receipts(_root(args), getattr(args, "ref", None), base_dir=getattr(args, "base_dir", None))
    lines = [f"verify 交付回执：verified={res['verified']} · total={res['total']} valid={res['valid_count']} invalid={res['invalid_count']} · ref={res.get('ref')}"]
    for e in res["receipts"]:
        lines.append(f"  {e['receipt_id']} · order={e['order_id']} · seq={e['seq']} · verified={e['verified']} · " +
                     ", ".join(f"{k}={v}" for k, v in e["checks"].items()))
    for i in res.get("issues") or []:
        lines.append(f"  ISSUE {i.get('code')} {i.get('path')}: {i.get('message')}")
    return Outcome(result=res, human="\n".join(lines))
