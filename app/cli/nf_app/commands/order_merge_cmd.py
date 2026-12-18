"""V7-06 生产单合并 CLI：nf order-merge plan|apply|show|list|verify。

全部走 app/cli/nf_app/order_merge.py 纯 Python 引擎（不新增 Rust op / MCP 工具 / Studio 页）。
plan/show/list/verify 只读；apply 必须 --confirm（并建议具名 --by）；每个 conflict 必须在
--choices 中显式逐项选择（"left" | "right" | {"manual": <value>}）；失败零写零新单。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from .. import order_merge as om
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


def _choices_text(value: str | None) -> str:
    """--choices：缺省 {}；内联 JSON、@文件、-（stdin）或存在的 .json 文件路径。原样返回文本（重复键检测在引擎）。"""
    if value is None:
        return "{}"
    text = str(value)
    if text == "-":
        return sys.stdin.read()
    if text.startswith("@"):
        p = Path(text[1:])
        try:
            return p.read_text(encoding="utf-8")
        except OSError as exc:
            raise AppError("NF-OMG-006", message=f"--choices 文件不可读: {p}: {exc}",
                           fix="检查 @文件 路径；--choices 可给内联 JSON、@文件、-（stdin）或存在的 .json 路径",
                           path="$.choices") from exc
    p = Path(text)
    if p.is_file():
        try:
            return p.read_text(encoding="utf-8")
        except OSError as exc:
            raise AppError("NF-OMG-006", message=f"--choices 文件不可读: {p}: {exc}",
                           fix="检查 --choices 文件路径/权限", path="$.choices") from exc
    return text


def _short(v: Any, n: int = 96) -> str:
    try:
        s = json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        s = repr(v)
    return s if len(s) <= n else s[: n - 1] + "…"


def _plan_lines(res: dict) -> list[str]:
    base = res.get("base")
    base_text = f"{base['order_id']}@{base['digest'][:12]}…（{base['source']}）" if base else "none（两路 diff）"
    lines = [
        f"order-merge plan {res['id']} · plan_digest={res['plan_digest']}（只读零写）",
        f"left={res['left']['order_id']}@{res['left']['digest'][:12]}… · right={res['right']['order_id']}@{res['right']['digest'][:12]}… · base={base_text}",
    ]
    marks = {"conflict": "CONFLICT（必须显式选择）", "only_left": "AUTO→left", "only_right": "AUTO→right", "same": "same"}
    for c in res["changes"]:
        extra = f" · base={_short(c.get('base'))}" if "base" in c else ""
        lines.append(f"  {marks.get(c['state'], c['state'])} {c['path']} · left={_short(c['left'])} · right={_short(c['right'])}{extra}")
    if not res["changes"]:
        lines.append("  （两单可复用字段完全相同，changes=[]，conflicts=[]）")
    lines.append(f"conflicts({len(res['conflicts'])}): {', '.join(res['conflicts']) or '（无）'}")
    lines.append(f"auto_mergeable={res['summary']['auto_mergeable']} unchanged={res['summary']['unchanged']} total={res['summary']['total']} conflict={res['summary']['conflict']}")
    lines.append("apply 时对每个 conflict 用 --choices '{\"$.字段\":\"left\"|\"right\"|{\"manual\":值}}' 逐项显式选择；缺任一/未知/重复/类型错→零写")
    return lines


def cmd_plan(args) -> Outcome:
    res = om.plan_merge(_root(args), args.left, args.right, base_id=getattr(args, "base", None),
                        auto_base=not bool(getattr(args, "no_base", False)))
    return Outcome(result=res, human="\n".join(_plan_lines(res)))


def cmd_apply(args) -> Outcome:
    res = om.apply_merge(_root(args), args.left, args.right, _choices_text(getattr(args, "choices", None)),
                         base_id=getattr(args, "base", None), auto_base=not bool(getattr(args, "no_base", False)),
                         order_id=getattr(args, "order_id", None), merge_id=getattr(args, "merge_id", None),
                         by=getattr(args, "by", None), at=getattr(args, "at", None),
                         confirm=bool(getattr(args, "confirm", False)))
    lines = [
        f"order-merge 完成：{res['merge_id']} · plan={res['plan_id']} · plan_digest={res['plan_digest']}",
        f"新 merged draft订单：{res['merged_order_id']} · revision=1 · state=draft · runs=[] · digest={res['merged_order_digest']}",
        f"left={res['left']['order_id']}@{res['left']['digest'][:12]}…（未改） · right={res['right']['order_id']}@{res['right']['digest'][:12]}…（未改）"
        + (f" · base={res['base']['order_id']}@{res['base']['digest'][:12]}…（{res['base']['source']}，未改）" if res.get("base") else " · base=none"),
        f"choices={_short(res['choices'])} · auto_fields={res['auto_fields'] or []}",
        f"receipt: {res['receipt_path']}",
        f"plan: {res['plan_path']}（新写={res['plan_written']}，复用同摘要计划={res['reused_plan']}）",
        f"order: {res['order_path']}",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = om.show_merge(_root(args), args.ref)
    if res["schema"] == om.PLAN_SHOW_SCHEMA:
        plan = res["plan"]
        lines = [f"plan {plan['id']} · plan_digest={plan['plan_digest']} · verified={res['verified']} · path={res['path']}"]
        lines += ["  " + x for x in _plan_lines(plan)[1:]]
        return Outcome(result=res, human="\n".join(lines))
    receipt = res["receipt"]
    merged = res["merged_order"]
    lines = [
        f"merge {res['merge_id']} · verified={res['verified']} · plan={res['plan_id']} · plan_digest={res['plan_digest']}",
        f"receipt_digest={res['receipt_digest']}（复算={res['recomputed_receipt_digest']}）",
        f"merged订单 {res['merged_order_id']} · exists={merged.get('exists')} · valid={merged.get('valid')} · state={merged.get('state')} · revision={merged.get('revision')} · digest_matches_created={merged.get('digest_matches_created')}",
        f"left={res['left']['order_id']} · unchanged={res['left'].get('unchanged')} · right={res['right']['order_id']} · unchanged={res['right'].get('unchanged')}"
        + (f" · base={res['base']['order_id']} · unchanged={res['base'].get('unchanged')}" if res.get("base") else " · base=none"),
        f"choices={_short(res['choices'])} · auto_fields={res['auto_fields'] or []}",
        f"plan_current_match={res['plan_current_match']} · parents_unchanged={res['parents_unchanged']} · at={receipt['at']} · by={receipt['by']}",
        "checks: " + ", ".join(f"{k}={v}" for k, v in res["checks"].items()),
        f"path: {res['path']} · plan_path: {res['plan_path']}",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = om.list_merges(_root(args))
    lines = []
    for m in res["merges"]:
        lines.append(f"{m['merge_id']} · {m['left_order_id']} + {m['right_order_id']} -> {m['merged_order_id']}"
                     + (f"（base={m['base_order_id']}）" if m.get("base_order_id") else "")
                     + f" · choices={m['choice_count']} · at={m['at']} by={m['by']} · plan={m['plan_id']} · receipt={m['receipt_digest'][:12]}…")
    lines += [f"INVALID {i.get('file')}: {(i.get('error') or {}).get('code')} {(i.get('error') or {}).get('message')}" for i in res.get("invalid") or []]
    if not lines:
        lines = ["（还没有合并回执）"]
    lines.append(f"total={res['total']} valid={res['valid_count']} invalid={res['invalid_count']} list_digest={res['list_digest']}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = om.verify_merge(_root(args), args.merge_id)
    lines = [
        f"merge {res['merge_id']} · verified={res['verified']} · plan={res['plan_id']} · plan_digest={res['plan_digest']}",
        f"receipt_digest={res['receipt_digest']} · merged={res['merged_order_id']} · state={res['merged_order_state']} revision={res['merged_order_revision']} · valid={res['merged_order_valid']}",
        f"merged_digest_recorded={res['merged_order_digest']} · current={res['merged_order_current_digest']} · lifecycle_changed_since_merge={res['lifecycle_changed_since_merge']}",
        f"left_unchanged={res['left'].get('unchanged')} · right_unchanged={res['right'].get('unchanged')}"
        + (f" · base_unchanged={res['base'].get('unchanged')}" if res.get("base") else ""),
        "checks: " + ", ".join(f"{k}={v}" for k, v in res["checks"].items()),
        f"path: {res['path']}",
    ]
    return Outcome(result=res, human="\n".join(lines))
