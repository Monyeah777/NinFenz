"""V7-05 触发式重跑 CLI：nf watch add/list/show/pause/resume/scan/events/event-show/pending。

全部走 app/cli/nf_app/watch.py 纯 Python 引擎（不新增 Rust op / MCP 工具 / Studio 页）。
写操作 add/scan 必须 --confirm；pause/resume 必须 --confirm + 非空 --reason + 具名 --by；缺任一 → NF-WCH-006 exit 3 零写。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from .. import watch as wt
from ..errors import AppError
from ..io_utils import read_json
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


def _json_arg(value: str | None, what: str) -> Any:
    if value is None:
        return None
    text = str(value)
    try:
        if text == "-":
            return json.loads(sys.stdin.read())
        if text.startswith("@"):
            return read_json(Path(text[1:]))
        p = Path(text)
        if p.is_file():
            return read_json(p)
        return json.loads(text)
    except AppError:
        raise
    except (OSError, ValueError) as exc:
        raise AppError("NF-WCH-007", message=f"{what} 不是合法 JSON: {exc}",
                       fix=f"{what} 传 JSON 数组（每项 {{kind,path/ref}} 或 \"kind:value\"）、@文件 或 -（stdin）",
                       path=what) from exc


def _collect_watches(args) -> list[Any]:
    items: list[Any] = []
    raw = getattr(args, "watches", None)
    if raw is not None:
        loaded = _json_arg(raw, "--watches")
        if not isinstance(loaded, list):
            raise AppError("NF-WCH-007", message="--watches 顶层必须是 JSON 数组",
                           fix="每项为 {kind,path/ref} 或 \"kind:value\" 字符串；例如 [\"input_file:inputs/brief.md\"]", path="$.watches")
        items.extend(loaded)
    items.extend(getattr(args, "watch", None) or [])
    return items


def _short(s: Any, n: int = 64) -> str:
    t = s if isinstance(s, str) else json.dumps(s, ensure_ascii=False, sort_keys=True)
    return t if len(t) <= n else t[: n - 1] + "…"


def cmd_add(args) -> Outcome:
    res = wt.add_watch(_root(args), args.name, getattr(args, "action", None) or "mark_pending", _collect_watches(args),
                       watch_id=getattr(args, "id", None), by=getattr(args, "by", None) or "user",
                       at=getattr(args, "at", None), confirm=bool(getattr(args, "confirm", False)))
    w = res["watch"]
    lines = [f"watch 规则已创建：{w['id']} · {w['name']} · action={w['action']} · paused={w['paused']}",
             f"watch_digest={w['watch_digest']} · 已 capture {len(w['watches'])} 个 source baseline："]
    for key, entry in w["baseline"].items():
        lines.append(f"  - {key} · state={entry['state']} · digest={entry['digest']}")
    lines.append(f"path: {res['path']}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = wt.list_watches(_root(args))
    lines = []
    for r in res["watches"]:
        lines.append(f"{r['id']} · {r['name']} · action={r['action']} · paused={r['paused']} · sources={r['watch_count']} · "
                     f"scan_count={r['scan_count']} · last_scan={r['last_scanned_at']} · digest={r['watch_digest'][:12]}…")
    lines += [f"INVALID {i.get('file')}: {(i.get('error') or {}).get('code')} {(i.get('error') or {}).get('message')}" for i in res.get("invalid") or []]
    if not lines:
        lines = ["（还没有 watch 规则）"]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = wt.show_watch(_root(args), args.watch_id)
    w = res["watch"]
    lines = [f"watch {w['id']} · {w['name']} · action={w['action']} · paused={w['paused']} · scan_count={w['scan_count']} · last_scan={w['last_scanned_at']}",
             f"watch_digest={res['watch_digest']} · verified={res['verified']} · events={res['event_count']} · pending={res['pending_count']}"]
    for s in res["sources"]:
        lines.append(f"  source {s['source']} · baseline={s['baseline_state']} {s['baseline_digest']}")
    if w["paused"]:
        lines.append(f"  paused_at={w['paused_at']} by={w['paused_by']} reason={w['pause_reason']}")
    if w["activity"]:
        lines.append("  activity: " + " -> ".join(f"{a['action']}@{a['at']} by {a['by']}" for a in w["activity"]))
    for e in res["events"]:
        lines.append(f"  event {e['id']} · {e['source']} · {str(e['old_digest'])[:12]}… -> {str(e['new_digest'])[:12]}… · triggered={e['triggered_count']} · at={e['at']}")
    for p in res["pending"]:
        lines.append(f"  pending {p['order_id']} · event={p['event_id']} · source={p['source']} · {p['reason']}")
    lines.append(f"path: {res['path']}")
    return Outcome(result=res, human="\n".join(lines))


def _control(args, action: str) -> Outcome:
    fn = wt.pause_watch if action == "pause" else wt.resume_watch
    res = fn(_root(args), args.watch_id, reason=getattr(args, "reason", None) or "", by=getattr(args, "by", None) or "",
             at=getattr(args, "at", None), confirm=bool(getattr(args, "confirm", False)))
    w = res["watch"]
    if res["action"] == "already":
        human = f"watch {res['watch_id']} 已经 paused={res['paused']}（幂等：未改写规则文件）· watch_digest={res['watch_digest']}"
    elif action == "pause":
        human = (f"watch {res['watch_id']} 已暂停 · paused_at={w['paused_at']} · paused_by={w['paused_by']} · reason={w['pause_reason']} · "
                 f"watch_digest={res['watch_digest']}（paused 时 scan 跳过，不写事件，baseline 不变）")
    else:
        human = (f"watch {res['watch_id']} 已恢复 · resumed_by={w['activity'][-1]['by']} · reason={w['activity'][-1]['reason']} · "
                 f"watch_digest={res['watch_digest']}（下次 scan 会重新检测暂停期间的变化）")
    return Outcome(result=res, human=human)


def cmd_pause(args) -> Outcome:
    return _control(args, "pause")


def cmd_resume(args) -> Outcome:
    return _control(args, "resume")


def cmd_scan(args) -> Outcome:
    res = wt.scan_watch(_root(args), args.watch_id, confirm=bool(getattr(args, "confirm", False)),
                        by=getattr(args, "by", None) or "user", at=getattr(args, "at", None))
    if res.get("skipped"):
        human = f"watch {res['watch_id']} 已暂停（paused=true）→ scan skipped；未写事件、未派生单、baseline 不变（scan_count={res['scan_count']}）"
        return Outcome(result=res, human=human)
    lines = [f"watch {res['watch_id']} scan 完成 · at={res['scanned_at']} · changed={len(res['changed'])} · unchanged={len(res['unchanged'])} · events={len(res['events'])} · baseline_updated={res['baseline_updated']}"]
    for c in res["changed"]:
        lines.append(f"  CHANGED {c['source']} · {c['old_digest']} -> {c['new_digest']} · event={c['event_id']} · triggered={c['triggered_count']}")
    for e in res["events"]:
        for t in e["triggered"]:
            extra = f" · new_order_id={t['new_order_id']}" if t.get("new_order_id") else ""
            prot = f" · {t['protected_reason']}" if t.get("protected_reason") else ""
            lines.append(f"    -> {t['order_id']} [state={t['state']}] {t['action']} · {t['reason']}{extra}{prot}")
    if res.get("pending_orders"):
        lines.append("  pending_orders: " + ", ".join(res["pending_orders"]))
    if res.get("invalid_orders"):
        lines.append(f"  invalid_orders: {len(res['invalid_orders'])}（坏订单未参与引用解析）")
    lines.append(f"watch_digest={res['watch_digest']} · scan_count={res['scan_count']}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_events(args) -> Outcome:
    res = wt.list_events(_root(args), watch_id=getattr(args, "watch", None), order_id=getattr(args, "order", None),
                         source=getattr(args, "source", None), kind=getattr(args, "kind", None))
    lines = []
    for e in res["events"]:
        lines.append(f"{e['id']} · {e['at']} · {e['source']} · {str(e['old_digest'])[:12]}… -> {str(e['new_digest'])[:12]}… · triggered={len(e['triggered'])}")
        for t in e["triggered"]:
            extra = f" -> {t['new_order_id']}" if t.get("new_order_id") else ""
            lines.append(f"    {t['order_id']} [state={t['state']}] {t['action']} · {t['reason']}{extra}")
    lines += [f"INVALID {i.get('file')}: {(i.get('error') or {}).get('code')} {(i.get('error') or {}).get('message')}" for i in res.get("invalid") or []]
    if not lines:
        lines = ["（没有匹配的 watch 事件）"]
    return Outcome(result=res, human="\n".join(lines))


def cmd_event_show(args) -> Outcome:
    res = wt.show_event(_root(args), args.event_id)
    e = res["event"]
    lines = [f"event {e['id']} · {e['type']} · at={e['at']} · by={e['by']} · verified={res['verified']}",
             f"watch={e['watch_id']} · {e['watch_name']} · action={e['watch_action']}",
             f"source {e['source']} ({e['source_kind']}) · {e['old_state']}:{e['old_digest']} -> {e['new_state']}:{e['new_digest']}"]
    for t in e["triggered"]:
        extra = f" -> new_order_id={t['new_order_id']}" if t.get("new_order_id") else ""
        lines.append(f"  triggered {t['order_id']} [state={t['state']}] {t['action']}{extra} · reason={t['reason']} · evidence={t['evidence']}")
    w = res["watch"]
    lines.append("  watch: " + ("paused=true" if w.get("paused") else ("paused=false" if w.get("valid") else f"invalid/missing")))
    for o in res["orders"]:
        lines.append(f"  order {o['order_id']}: " + (f"state={o.get('state')} revision={o.get('revision')} digest={str(o.get('current_digest'))[:12]}…" if o.get("valid") else f"missing/invalid {o.get('error', '')}"))
    for p in res["pending"]:
        lines.append(f"  pending marker {p['order_id']} · {p['reason']} · protected={p.get('protected_reason')}")
    lines.append(f"event_digest={res['event_digest']} · path: {res['path']}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_pending(args) -> Outcome:
    res = wt.list_pending(_root(args), order_id=getattr(args, "order", None))
    lines = []
    for p in res["pending"]:
        for e in p["entries"]:
            lines.append(f"{p['order_id']} · event={e['event_id']} · watch={e['watch_id']} · {e['source']} · {e['reason']} · at={e['at']}")
    lines += [f"INVALID {i.get('file')}: {(i.get('error') or {}).get('code')} {(i.get('error') or {}).get('message')}" for i in res.get("invalid") or []]
    if not lines:
        lines = ["（没有 pending 标记）"]
    return Outcome(result=res, human="\n".join(lines))
