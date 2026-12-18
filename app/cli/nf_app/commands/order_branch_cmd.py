"""V7-04 生产单分支 CLI：nf order-branch create/list/show/diff/adopt/discard/tree/lineage。

写操作（create/adopt/discard）必须显式 --confirm；adopt/discard 还必须非空 --reason 与具名 --by；
缺 → NF-OBR-006 exit 3 零写。读操作只读。全部走 app/cli/nf_app/order_branch.py 纯 Python 引擎
（不新增 Rust op / capability-registry entry / MCP 工具 / Studio 页面）。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from .. import order_branch as ob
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
    """--overrides：接受内联 JSON、@文件、"-" 或存在的 .json 文件路径；解析失败 → NF-OBR-008 零写。"""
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
        raise AppError("NF-OBR-008", message=f"{what} 不是合法 JSON: {exc}",
                       fix=f'{what} 传内联 JSON（如 {{"parameters": {{"tone": "formal"}}}}）、@文件 或存在的 .json 文件路径',
                       path=what, result={"order_written": False}) from exc


def _short(v: Any) -> str:
    s = json.dumps(v, ensure_ascii=False, sort_keys=True)
    return s if len(s) <= 120 else s[:117] + "..."


def cmd_create(args) -> Outcome:
    overrides = _json_arg(getattr(args, "overrides", None), "--overrides")
    if overrides is None:
        overrides = {}
    res = ob.create_branch(_root(args), args.from_order, overrides, order_id=getattr(args, "order_id", None),
                           branch_id=getattr(args, "branch_id", None), by=getattr(args, "by", None) or "user",
                           at=getattr(args, "at", None), confirm=bool(getattr(args, "confirm", False)))
    o = res["branch_order"]
    lines = [
        f"已建 what-if 支线 {res['branch_id']} · 主线根 {res['main']['main_order_id']} · 父单 {res['parent']['order_id']}（未改动）",
        f"新分支订单 {o['id']} · state={o['state']} revision={o['revision']} · canonical_digest={res['canonical_digest']}",
        f"继承字段: {', '.join(res['inherited_fields']) or '（无）'} · 显式整字段覆盖: {', '.join(res['override_fields']) or 'none（完全继承父单）'}",
        f"实际差异路径({len(res['changed_paths'])}): {', '.join(res['changed_paths']) or '（无，内容与父单一致）'}",
        f"main 当前指针: {res['main']['current_main_order_id']}（未变）· branch_digest={res['branch_digest']}",
        f"path: {res['order_path']}",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = ob.list_branches(_root(args), main=getattr(args, "main", None), state=getattr(args, "state", None))
    lines = []
    for b in res.get("branches") or []:
        extra = f" adopted={b['adopted_at']}/{b['adopted_by']}" if b["adopted_at"] else ""
        if b["discarded_at"]:
            extra += f" discarded={b['discarded_at']}/{b['discarded_by']}"
        lines.append(f"{b['id']} · {b['state']} · main={b['main_order_id']} · parent={b['parent_order_id']} → order={b['branch_order_id']} · idx={b['branch_index']}{extra} · digest={b['branch_digest'][:12]}…")
    for p in res.get("main_pointers") or []:
        lines.append(f"MAIN {p['main_order_id']} · current={p['current_main_order_id']} · branch={p['current_main_branch_id'] or '-'} · adoptions={p['adoptions_count']} · branches={p['branch_count']} · consistent={p['consistent']}")
    lines += [f"INVALID {i['kind']} {i['file']}: {i['error']['code']} {i['error']['message']}" for i in res.get("invalid") or []]
    if not lines:
        lines = ["（还没有生产单支线）"]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = ob.show_branch(_root(args), args.branch_id)
    b = res["branch"]
    bo = res["branch_order"]
    ba = res["base"]
    lines = [
        f"支线 {b['id']} · state={b['state']} · main={b['main_order_id']} · parent={b['parent_order_id']} → order={b['branch_order_id']} · idx={b['branch_index']}",
        f"source: base_digest={b['base_digest']} base_revision={b['base_revision']} · branch_order_digest={b['branch_order_digest']}",
        f"branch_order: exists={bo.get('exists')} state={bo.get('state')} revision={bo.get('revision')} digest_matches_created={bo.get('digest_matches_created')}",
        f"base: exists={ba.get('exists')} state={ba.get('state')} current_digest_matches_base={ba.get('digest_matches_base')}",
        f"overrides=[{','.join(res['branch']['delta']['override_fields']) or '-'}] changed={len(res['branch']['delta']['changed_paths'])} · branch_digest={res['branch_digest']}（复算={res['recomputed_digest']}）",
        f"main: initial={res['main']['initial_main_order_id']} current={res['main']['current_main_order_id']} current_branch={res['main']['current_main_branch_id'] or '-'} adoptions={res['main']['adoptions_count']}",
        f"is_current_main={res['lineage']['is_current_main']} is_mainline={res['lineage']['is_mainline']} · path: {res['path']}",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_diff(args) -> Outcome:
    res = ob.diff_branches(_root(args), args.left, getattr(args, "right", None))
    lines = [
        f"支线 diff · left={res['left']['ref']}（order={res['left']['order_id']}）→ right={res['right']['ref']}（order={res['right']['order_id']}）· against={res['against']}",
        f"identical={res['identical']} change_count={res['change_count']} changed_fields={res['changed_fields']} · left_digest={res['left']['canonical_digest']} right_digest={res['right']['canonical_digest']}",
    ]
    for c in res["changes"]:
        lines.append(f"  ~ {c['path']} [{c['kind']}; field={c['field']}] old={_short(c['old'])} new={_short(c['new'])}")
    if not res["changes"]:
        lines.append("  （无结构差异：inputs/recipe/parameters/intent/targets/gates/title/tags 完全一致）")
    if res.get("main"):
        lines.append(f"main: initial={res['main']['initial_main_order_id']} current={res['main']['current_main_order_id']} current_branch={res['main']['current_main_branch_id'] or '-'}")
    lines.append(f"diff_digest={res['diff_digest']}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_adopt(args) -> Outcome:
    res = ob.adopt_branch(_root(args), args.branch_id, confirm=bool(getattr(args, "confirm", False)),
                          reason=getattr(args, "reason", ""), by=getattr(args, "by", ""),
                          at=getattr(args, "at", None))
    m = res["main"]
    verb = "已是当前主线（幂等，无改写）" if res["action"] == "already" else "已采纳为当前主线"
    lines = [
        f"支线 {res['branch_id']} {verb} · state={res['state']}",
        f"main 指针: {m['current_main_order_id']} · current_main_branch_id={m['current_main_branch_id']} · adoptions={m['adoptions_count']} · branchset_digest={res['branchset_digest']}（复算={res['recomputed_branchset_digest']}）",
    ]
    if res.get("previous_main"):
        lines.append(f"上一任 main: {res['previous_main']['order_id']}（branch={res['previous_main']['branch_id'] or '-'}；旧订单文件保留不改）")
    if res.get("previous_branch"):
        lines.append(f"前任采纳支线 {res['previous_branch']['id']} → state=superseded（adoption 字段保留）")
    if res.get("adoption"):
        lines.append(f"adoption seq={res['adoption']['seq']} by={res['adoption']['adopted_by']} reason={res['adoption']['reason']} adoption_digest={res['adoption_digest']}")
    elif res.get("last_adoption"):
        lines.append(f"existing adoption seq={res['last_adoption']['seq']} adoption_digest={res['adoption_digest']}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_discard(args) -> Outcome:
    res = ob.discard_branch(_root(args), args.branch_id, confirm=bool(getattr(args, "confirm", False)),
                            reason=getattr(args, "reason", ""), by=getattr(args, "by", ""),
                            at=getattr(args, "at", None))
    m = res["main"]
    verb = "早已 discarded（幂等，无改写）" if res["action"] == "already" else "已丢弃（仅标支线；主线不变）"
    lines = [
        f"支线 {res['branch_id']} {verb} · state={res['state']} · previous_state={res['previous_state']}",
        f"main 指针未变: {m['current_main_order_id']} · current_main_branch_id={m['current_main_branch_id'] or '-'} · adoptions={m['adoptions_count']} · branchset_digest={res['branchset_digest']}",
        f"branch_digest={res['branch_digest']}（复算={res['recomputed_branch_digest']}）· main_unchanged={res['main_unchanged']} · branch_order_unchanged={res['branch_order_unchanged']}",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_tree(args) -> Outcome:
    res = ob.branch_tree(_root(args), getattr(args, "ref", None))
    lines = [f"主线分支树 · sets={res['set_count']} branches={res['branch_count']} · tree_digest={res['tree_digest']}"]
    for s in res["sets"]:
        lines.append(f"MAIN {s['main_order_id']} · current={s['current_main_order_id']} · current_branch={s['current_main_branch_id'] or '-'} · branches={s['branch_count']}")
        for i, n in enumerate(s["mainline"]):
            lines.append(f"  mainline[{i}] {n['order_id']} · {n['role']} · branch={n['branch_id'] or '-'} · adoption_seq={n['adoption_seq'] or '-'}")
        for b in s["branches"]:
            lines.append(f"  ├─ {b['branch_id']} · {b['state']}{' · CURRENT_MAIN' if b['is_current_main'] else ''} · {b['parent_order_id']} → {b['branch_order_id']} · idx={b['branch_index']}")
    if not res["sets"]:
        lines.append("（还没有生产单分支）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_lineage(args) -> Outcome:
    res = ob.branch_lineage(_root(args), args.ref)
    lines = [
        f"血缘 {res['ref']}（{res['ref_kind']}）· main={res['main_order_id']} · initial={res['initial_main_order_id']} · current={res['current_main_order_id']} · current_branch={res['current_main_branch_id'] or '-'}",
        f"adoptions={len(res['adoptions'])} · branches={len(res['branches'])} · branchset_digest={res['branchset_digest']}（复算={res['recomputed_branchset_digest']}）",
        "mainline: " + " → ".join(f"{n['order_id']}[{n['role']}{':' + str(n['branch_id']) if n['branch_id'] else ''}]" for n in res["mainline"]),
    ]
    for e in res["events"]:
        extra = f" branch={e.get('branch_id')}"
        if e["type"] == "branch_adopted":
            extra += f" seq={e.get('seq')} {e.get('from_main_order_id')} → {e.get('to_main_order_id')}"
        lines.append(f"  · {e['type']} at={e.get('at')} by={e.get('by')} reason={e.get('reason')}{extra}")
    for o in res["orders"]:
        lines.append(f"  order {o['order_id']}: exists={o.get('exists')} valid={o.get('valid')} state={o.get('state')} rev={o.get('revision')} digest={str(o.get('current_digest'))[:12]}…")
    lines.append(f"lineage_digest={res['lineage_digest']}")
    return Outcome(result=res, human="\n".join(lines))
