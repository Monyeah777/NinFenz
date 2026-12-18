"""V7-07 生产单冻结/解冻 CLI：nf order-freeze freeze|unfreeze|show|list|check-change|verify。

全部走 app/cli/nf_app/order_freeze.py 纯 Python 引擎（不新增 Rust op / MCP 工具 / Studio 页）。
freeze/unfreeze 必须 --confirm（unfreeze 还需 owner|release_manager 角色 + 具名人类 + 非空原因）；
show/list/check-change/verify 只读。guard 拒绝时 result 含 freeze_id/frozen_by/reason/alternatives。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from .. import order_freeze as of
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


def _json_arg(value: str | None, what: str) -> Any:
    """--fields：内联 JSON、@文件、-（stdin）或存在的 .json 文件路径；解析失败 → NF-FRZ-011 零写。"""
    if value is None:
        return None
    text = str(value)
    try:
        if text == "-":
            return json.loads(sys.stdin.read())
        if text.startswith("@"):
            return json.loads(Path(text[1:]).read_text(encoding="utf-8"))
        p = Path(text)
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
        return json.loads(text)
    except (OSError, ValueError) as exc:
        raise AppError("NF-FRZ-011", message=f"{what} 不是合法 JSON: {exc}",
                       fix="--fields 传 JSON object（如 {\"title\":\"新标题\"}）、@文件、-（stdin）或存在的 .json 文件路径",
                       path=what) from exc


def _short(v: Any, n: int = 120) -> str:
    try:
        s = json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        s = repr(v)
    return s if len(s) <= n else s[: n - 1] + "…"


def cmd_freeze(args) -> Outcome:
    res = of.freeze_order(_root(args), args.order_id, reason=getattr(args, "reason", ""),
                          by=getattr(args, "by", None), by_name=getattr(args, "principal_name", None),
                          role=getattr(args, "role", None), at=getattr(args, "at", None),
                          confirm=bool(getattr(args, "confirm", False)), freeze_id=getattr(args, "freeze_id", None))
    rec = res["record"]
    by = rec["frozen_by"]
    lines = [
        f"已冻结生产单 {res['order_id']} · 冻结 {res['freeze_id']} · status=active",
        f"order_digest={res['order_digest']} · revision={res['order_revision']} · state_at_freeze={res['order_state_at_freeze']}（冻结后原单未改）",
        f"artifacts={len(rec['artifacts'])} · artifacts_digest={res['artifacts_digest']}",
        f"frozen_by={by['name']}<{by['id']}>" + (f" role={by['role']}" if by.get("role") else "") + f" · frozen_at={rec['frozen_at']}",
        f"reason={res['record']['reason']!r} · freeze_digest={res['freeze_digest']}",
        f"previous_freeze_id={res['previous_freeze_id']} · path: {res['path']}",
        "冻结生效：改变该订单的写入会被拒绝并返回替代动作（nf order-branch create / nf production-series next）；解冻需 owner|release_manager + 具名人类 + 原因 + --confirm",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_unfreeze(args) -> Outcome:
    res = of.unfreeze_order(_root(args), args.freeze_id, reason=getattr(args, "reason", ""),
                            by=getattr(args, "by", None), by_name=getattr(args, "principal_name", None),
                            role=getattr(args, "role", None), at=getattr(args, "at", None),
                            confirm=bool(getattr(args, "confirm", False)))
    by = res["unfreeze"]["by"]
    lines = [
        f"已解冻冻结 {res['freeze_id']} · status=released · 冻结记录保留可查",
        f"unfrozen_by={by['name']}<{by['id']}> role={res['role']} · permission={res['permission']} · at={res['at']}",
        f"reason={res['unfreeze']['reason']!r} · action=unfrozen（旧 frozen 事件保留 → history[{len(res['history'])}]）",
        f"previous_freeze_digest={res['previous_freeze_digest']} → freeze_digest={res['freeze_digest']}",
        f"path: {res['path']} · 现在允许变更/再次冻结（历史留痕不删）",
    ]
    return Outcome(result=res, human="\n".join(lines))


def _show_of_lines(res: dict) -> list[str]:
    rec = res["record"]
    by = rec["frozen_by"]
    o = res.get("order") or {}
    lines = [
        f"冻结 {res['freeze_id']} · order={res['order_id']} · status={rec['status']} · verified={res['verified']}",
        f"frozen_by={by['name']}<{by['id']}>" + (f" role={by['role']}" if by.get("role") else "") + f" · frozen_at={rec['frozen_at']} · reason={rec['reason']!r}",
        f"基线 order_digest={rec['order_digest']} · revision={rec['order_revision']} · state_at_freeze={rec['order_state_at_freeze']} · artifacts_digest={rec['artifacts_digest']}",
        f"live order: exists={o.get('exists')} valid={o.get('valid')} state={o.get('state')} revision={o.get('revision')} current_digest={o.get('current_digest')}",
        f"checks: " + ", ".join(f"{k}={v}" for k, v in res["checks"].items()),
        f"previous={res.get('previous_freeze_id')} next={res.get('next_freeze_id')} chain_length={res.get('chain_length')} · freeze_digest={res['freeze_digest']}（复算={res['recomputed_freeze_digest']}）",
    ]
    if rec.get("unfreeze"):
        u = rec["unfreeze"]
        lines.append(f"unfreeze: by={u['by']['name']}<{u['by']['id']}> role={u['role']} permission={u['permission']} at={u['at']} reason={u['reason']!r}")
    for h in rec.get("history") or []:
        lines.append(f"  history[{h['seq']}] {h['event']} at={h['at']} by={h['by']['id']} reason={h['reason']!r}")
    lines.append(f"path: {res['path']}")
    return lines


def cmd_show(args) -> Outcome:
    res = of.show_freeze(_root(args), args.ref)
    if res["schema"] == of.SHOW_SCHEMA:
        return Outcome(result=res, human="\n".join(_show_of_lines(res)))
    o = res.get("order") or {}
    lines = [
        f"order {res['order_id']} 的冻结记录：total={res['total']} · active_freeze={res['active_freeze_id']} · verified={res['verified']}",
        f"live order: exists={o.get('exists')} valid={o.get('valid')} state={o.get('state')} revision={o.get('revision')} current_digest={o.get('current_digest')}",
    ]
    for s in res["freezes"]:
        extra = f" · unfreeze={s['unfreeze_at']}/{s['unfreeze_role']}" if s.get("unfreeze_at") else ""
        lines.append(f"  {s['freeze_id']} · {s['status']} · digest={s['order_digest'][:12]}… · by={s['frozen_by']['name']}<{s['frozen_by']['id']}> · at={s['frozen_at']} · reason={s['reason']!r}{extra}")
    if not res["freezes"]:
        lines.append("  （还没有冻结记录）")
    if res.get("active_drift"):
        lines.append(f"ACTIVE DRIFT: {res['active_drift']['freeze_id']} baseline={res['active_drift']['baseline_digest']} current={res['active_drift']['current_digest']}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = of.list_freezes(_root(args), order_id=getattr(args, "order", None), status=getattr(args, "status", None))
    lines = []
    for s in res["freezes"]:
        extra = f" · unfreeze={s['unfreeze_at']}/{s['unfreeze_role']}" if s.get("unfreeze_at") else ""
        lines.append(f"{s['freeze_id']} · {s['status']} · order={s['order_id']} · digest={s['order_digest'][:12]}… · by={s['frozen_by']['name']}<{s['frozen_by']['id']}> · at={s['frozen_at']} · prev={s['previous_freeze_id']}{extra}")
    for i in res.get("invalid") or []:
        lines.append(f"INVALID {i.get('file')}: {(i.get('error') or {}).get('code')} {(i.get('error') or {}).get('message')}")
    if not lines:
        lines = ["（还没有冻结记录）"]
    lines.append(f"total={res['total']} valid={res['valid_count']} invalid={res['invalid_count']} list_digest={res['list_digest']}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_check_change(args) -> Outcome:
    fields = _json_arg(getattr(args, "fields", None), "--fields")
    res = of.check_change(_root(args), args.order_id, proposed_digest=getattr(args, "proposed_digest", None), fields=fields)
    if res["frozen"]:
        head = f"冻结 {res['freeze_id']} 生效但拟议内容与基线完全相同：allowed=True（no-op 允许）"
    elif res["would_change"]:
        head = "未冻结：allowed=True（拟议变更不会触碰任何 active 冻结）"
    else:
        head = "未冻结且拟议内容无变化：allowed=True"
    lines = [head,
             f"order={res['order_id']} current_digest={res['current_digest']} proposed_digest={res['proposed_digest']} would_change={res['would_change']} · 只读零写"]
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = of.verify_freeze(_root(args), args.ref)
    if res.get("freeze_id"):
        o = res.get("order") or {}
        lines = [
            f"verify {res['freeze_id']} · verified={res['verified']} · status={res['status']} · order={res['order_id']}",
            f"freeze_digest={res['freeze_digest']}（复算={res['recomputed_freeze_digest']}）· chain_length={res['chain_length']}",
            f"live order: exists={o.get('exists')} valid={o.get('valid')} state={o.get('state')} revision={o.get('revision')} current_digest={o.get('current_digest')}",
            "checks: " + ", ".join(f"{k}={v}" for k, v in res["checks"].items()),
            f"lifecycle_changed_since_freeze={res.get('lifecycle_changed_since_freeze')} · path: {res['path']}",
        ]
        return Outcome(result=res, human="\n".join(lines))
    o = res.get("order") or {}
    lines = [
        f"verify order {res['order_id']} · verified={res['verified']} · total={res['total']} · chain_length={res['chain_length']} · active={res.get('active_freeze_id')}",
        f"live order: exists={o.get('exists')} valid={o.get('valid')} state={o.get('state')} revision={o.get('revision')} current_digest={o.get('current_digest')}",
        "checks: " + ", ".join(f"{k}={v}" for k, v in res["checks"].items()),
        "freezes: " + ", ".join(f"{r['freeze_id']}[{r['status']}]" for r in res["freezes"]),
    ]
    return Outcome(result=res, human="\n".join(lines))
