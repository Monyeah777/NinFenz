"""V7-02 生产系列 CLI：nf production-series create/next/list/show/tree/ancestors/diff。

写操作（create/next）必须 --confirm；缺 → NF-PSR-006 exit 3 零写。读操作只读。
全部走 app/cli/nf_app/production_series.py 纯 Python 引擎（不新增 Rust op / MCP / capability entry）。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from .. import production_series as ps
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
    """--overrides：接受内联 JSON、@文件、"-" 或存在的 .json 文件路径；解析失败 → NF-PSR-008 零写。"""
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
        raise AppError("NF-PSR-008", message=f"{what} 不是合法 JSON: {exc}",
                       fix=f'{what} 传内联 JSON（如 {{"parameters": {{"tone": "formal"}}}}）、@文件 或存在的 .json 文件路径',
                       path=what, result={"order_written": False}) from exc


def _override_text(fields: list[str]) -> str:
    return ", ".join(fields) if fields else "none（完全继承父单）"


def cmd_create(args) -> Outcome:
    res = ps.create_series(_root(args), args.from_order, args.name, series_id=getattr(args, "series_id", None),
                           by=getattr(args, "by", None) or "user", at=getattr(args, "at", None),
                           confirm=bool(getattr(args, "confirm", False)))
    d = res["series"]
    human = "\n".join([
        f"已建生产系列 {d['id']} · {d['name']} · root={d['root_order_id']} · nodes=1",
        f"series_digest={d['series_digest']}（复算={res['recomputed_digest']}）· root order_digest={res['root_order_digest']}",
        f"path: {res['path']}",
    ])
    return Outcome(result=res, human=human)


def cmd_next(args) -> Outcome:
    overrides = _json_arg(getattr(args, "overrides", None), "--overrides")
    if overrides is None:
        overrides = {}
    res = ps.next_order(_root(args), args.from_order, overrides, order_id=getattr(args, "order_id", None),
                        label=getattr(args, "label", None), by=getattr(args, "by", None) or "user",
                        at=getattr(args, "at", None), confirm=bool(getattr(args, "confirm", False)))
    o = res["order"]
    lines = [
        f"系列 {res['series_id']} 续作：新单 {o['id']} v{res['version']} seq={res['seq']} · {res['label']} · state={o['state']} revision={o['revision']}",
        f"父单 {res['parent']['order_id']}（revision={res['parent']['revision']} · digest={res['parent']['canonical_digest']}，未改动）",
        f"继承字段: {', '.join(res['inherited_fields']) or '（无）'} · 显式覆盖: {_override_text(res['override_fields'])}",
        f"实际差异路径({len(res['changed_paths'])}): {', '.join(res['changed_paths']) or '（无，内容与父单一致）'}",
        f"新单 canonical_digest={res['canonical_digest']} · series_digest={res['series_digest']}",
        f"path: {res['order_path']}",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = ps.list_series(_root(args), name=getattr(args, "name", None))
    lines = [f"{s['id']} · {s['name']} · root={s['root_order_id']} · nodes={s['node_count']} · head={s['head_order_id']} · digest={s['series_digest'][:12]}…"
             for s in res.get("series") or []]
    lines += [f"INVALID {i['file']}: {i['error']['code']} {i['error']['message']}" for i in res.get("invalid") or []]
    if not lines:
        lines = ["（还没有生产系列）"]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = ps.show_series(_root(args), args.ref)
    d = res["series"]
    lines = [
        f"系列 {d['id']} · {d['name']} · root={d['root_order_id']} · head={res['head_order_id']} · nodes={res['node_count']}",
        f"series_digest={d['series_digest']}（复算={res['recomputed_digest']}）· created_at={d['created_at']} by={d['by']} updated_at={d['updated_at']}",
    ]
    for o in res["orders"]:
        ds = o.get("delta_summary")
        extra = ""
        if ds:
            extra = f" overrides=[{','.join(ds['override_fields'])}] changed={len(ds['changed_paths'])}"
        lines.append(f"  - {o['label']} · {o['order_id']} v{o['version']} seq={o['seq']} parent={o['parent_order_id'] or '-'} · {o['order']['state']} rev{o['order']['revision']}{extra}")
    lines.append(f"path: {res['path']}")
    return Outcome(result=res, human="\n".join(lines))


def _tree_lines(res: dict) -> list[str]:
    by_id = {n["order_id"]: n for n in res["nodes"]}
    children: dict[str, list[str]] = {oid: [] for oid in by_id}
    for n in res["nodes"]:
        if n.get("parent_order_id"):
            children[n["parent_order_id"]].append(n["order_id"])
    lines = [f"系列 {res['series_id']} · {res['name']} · root={res['root_order_id']} · nodes={res['node_count']} edges={res['edge_count']} branches={res['branch_count']}"]

    def walk(oid: str, prefix: str, is_last: bool, top: bool) -> None:
        n = by_id[oid]
        conn = "" if top else ("└─ " if is_last else "├─ ")
        ds = n.get("delta_summary")
        extra = ""
        if ds is not None:
            extra = f" · overrides=[{','.join(ds['override_fields']) or '-'}] changed={len(ds['changed_paths'])}"
        lines.append(f"{prefix}{conn}{n['label']} · {oid} v{n['version']} seq={n['seq']} · {n['order']['state']} rev{n['order']['revision']}{extra}")
        kids = children[oid]
        for i, k in enumerate(kids):
            walk(k, prefix + ("" if top else ("   " if is_last else "│  ")), i == len(kids) - 1, False)

    walk(res["root_order_id"], "", True, True)
    if res["branches"]:
        lines.append("branches:")
        for b in res["branches"]:
            lines.append(f"  {b['parent_order_id']} → {', '.join(b['children'])}（{b['child_count']} 个分支）")
    lines.append(f"tree_digest={res['tree_digest']}")
    return lines


def cmd_tree(args) -> Outcome:
    res = ps.series_tree(_root(args), args.ref)
    return Outcome(result=res, human="\n".join(_tree_lines(res)))


def cmd_ancestors(args) -> Outcome:
    res = ps.series_ancestors(_root(args), args.order_id)
    lines = [f"系列 {res['series_id']} · 订单 {res['order_id']} 前序链（root → 自身，共 {len(res['chain'])} 个，depth={res['depth']}）:"]
    for n in res["chain"]:
        lines.append(f"  {n['depth']}. {n['order_id']} · {n['label']} · v{n['version']} seq={n['seq']} parent={n['parent_order_id'] or '-'}")
    return Outcome(result=res, human="\n".join(lines))


def _short(v: Any) -> str:
    s = json.dumps(v, ensure_ascii=False, sort_keys=True)
    return s if len(s) <= 120 else s[:117] + "..."


def cmd_diff(args) -> Outcome:
    res = ps.diff_orders(_root(args), args.old_order, args.new_order)
    lin = res["lineage"]
    lines = [
        f"系列内 diff · {res['old']['order_id']}（旧）→ {res['new']['order_id']}（新）· series={res['series_id']}",
        f"identical={res['identical']} change_count={res['change_count']} · relation={lin['relation']} direct_parent_child={lin['direct_parent_child']} merge_base={lin['merge_base_order_id']}",
        f"继承/覆盖（相对新单创建时父单）: new override_fields={lin['b_override_fields'] or []}（其余字段声明为 inherited）",
    ]
    for c in res["changes"]:
        lines.append(f"  ~ {c['path']} [{c['kind']}; origin={c['origin']}; override={c['override']}] old={_short(c['old'])} new={_short(c['new'])}")
    if not res["changes"]:
        lines.append("  （无结构差异：inputs/recipe/parameters/intent/targets/gates/title/tags 完全一致）")
    lines.append(f"diff_digest={res['diff_digest']}")
    return Outcome(result=res, human="\n".join(lines))
