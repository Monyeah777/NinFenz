"""V7-01 生产模板 CLI：nf production-template save/update/list/show/lock/unlock/instantiate。

全部走 app/cli/nf_app/production_template.py 纯 Python 引擎（不新增 Rust op / MCP / capability entry）。
写操作（save/update/lock/unlock/instantiate）必须 --confirm；lock/unlock 还要具名 --by，unlock 要非空
--reason；缺任一 → NF-PTM-006 exit 3 零写。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from .. import production_template as pt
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
    """--inputs/--params/--patch-file：接受内联 JSON、@文件 或存在的文件路径。"""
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
        raise AppError("NF-PTM-001", message=f"{what} 不是合法 JSON: {exc}",
                       fix=f'{what} 传内联 JSON（如 {{"brief": "..."}}）、@文件 或存在的 .json 文件路径', path=what) from exc


def _summary(t: dict) -> str:
    return (f"模板 {t.get('id')} v{t.get('version')} · {t.get('status')} · {t.get('name')} · "
            f"digest={t.get('template_digest')} · slots={len(t.get('slots') or [])} "
            f"· source={((t.get('source') or {}).get('order_id'))}")


def _human_show(res: dict) -> str:
    t = res.get("template") or {}
    lines = [
        _summary(t),
        f"goal: {t.get('goal')}",
        f"recipe: {json.dumps(t.get('recipe'), ensure_ascii=False)}",
        f"fixed_params: {json.dumps(t.get('fixed_params'), ensure_ascii=False)}",
        "slots: " + ", ".join(f"{s.get('name')}[{s.get('type')}{'' if s.get('required') else '?'}]" for s in (t.get("slots") or [])),
        f"versions: {', '.join('v'+str(v.get('version'))+'='+str(v.get('status')) for v in (res.get('versions') or []))}",
        f"lock: {json.dumps(res.get('lock'), ensure_ascii=False) if res.get('lock') else 'none'}",
    ]
    if res.get("unlock"):
        lines.append(f"unlock: {json.dumps(res.get('unlock'), ensure_ascii=False)}")
    return "\n".join(lines)


def cmd_save(args) -> Outcome:
    root = _root(args)
    res = pt.save_template(root, args.from_order, args.name, by=getattr(args, "by", None) or "user",
                           at=getattr(args, "at", None), template_id=getattr(args, "template_id", None),
                           confirm=bool(getattr(args, "confirm", False)))
    t = res["template"]
    human = ("\n".join([
        "生产模板已另存（白名单捕获；不含源 inputs 原文/uri、runs、history、产物）:",
        _summary(t),
        f"source order_digest: {t['source']['order_digest']} state_at_capture={t['source']['state_at_capture']}",
        f"goal: {t['goal']}",
        f"fixed_params: {json.dumps(t['fixed_params'], ensure_ascii=False)}",
        f"path: {res['path']}",
    ]))
    return Outcome(result=res, human=human)


def cmd_update(args) -> Outcome:
    root = _root(args)
    patch: dict[str, Any] = {}
    pf = getattr(args, "patch_file", None)
    if pf:
        loaded = _json_arg(pf, "--patch-file")
        if not isinstance(loaded, dict):
            raise AppError("NF-PTM-001", message="--patch-file 顶层必须是 JSON object", fix="只放 name/goal/fixed_params/slots/targets/gates", path="$")
        patch.update(loaded)
    if getattr(args, "name", None) is not None:
        patch["name"] = args.name
    if getattr(args, "goal", None) is not None:
        patch["goal"] = args.goal
    res = pt.update_template(root, args.template_id, patch, new_version=bool(getattr(args, "new_version", False)),
                             by=getattr(args, "by", None) or "user", at=getattr(args, "at", None),
                             expected_version=getattr(args, "expected_version", None),
                             confirm=bool(getattr(args, "confirm", False)))
    human = "\n".join([f"生产模板 {res['action']}: {res['template_id']} v{res['version']}（旧版 v{res['previous_version']} 保留不改）",
                       _summary(res["template"]), f"path: {res['path']}"])
    return Outcome(result=res, human=human)


def cmd_list(args) -> Outcome:
    res = pt.list_templates(_root(args), status=getattr(args, "status", None), name=getattr(args, "name", None))
    lines = [f"{r['id']} v{r['version']} [{r['status']}] {r['name']} slots={r['slot_count']} digest={r['template_digest'][:12]}…"
             for r in res.get("templates") or []]
    lines += [f"INVALID {i.get('template_id')} v{i.get('version')}: {(i.get('error') or {}).get('code')} {(i.get('error') or {}).get('message')}"
              for i in res.get("invalid") or []]
    if not lines:
        lines = ["（还没有生产模板）"]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = pt.show_template(_root(args), args.template_id, getattr(args, "version", None))
    return Outcome(result=res, human=_human_show(res))


def cmd_lock(args) -> Outcome:
    res = pt.lock_template(_root(args), args.template_id, version=getattr(args, "version", None),
                           by=getattr(args, "by", None) or "", reason=getattr(args, "reason", None) or "",
                           at=getattr(args, "at", None), expected_version=getattr(args, "expected_version", None),
                           confirm=bool(getattr(args, "confirm", False)))
    lock = res["lock"]
    return Outcome(result=res, human="\n".join([
        f"生产模板 lock：{res['action']} · {res['template_id']} v{res['version']} → status={res['template']['status']}",
        f"locked_by={lock['locked_by']} locked_at={lock['locked_at']} lock_digest={lock['lock_digest']}",
        f"path: {res['path']}（版本文件不改；锁回执单独留痕）",
    ]))


def cmd_unlock(args) -> Outcome:
    res = pt.unlock_template(_root(args), args.template_id, version=getattr(args, "version", None),
                             by=getattr(args, "by", None) or "", reason=getattr(args, "reason", None) or "",
                             at=getattr(args, "at", None), expected_version=getattr(args, "expected_version", None),
                             confirm=bool(getattr(args, "confirm", False)))
    u = res["unlock"]
    return Outcome(result=res, human="\n".join([
        f"生产模板 unlock：{res['template_id']} v{res['version']} → status={res['template']['status']}（显式解锁留痕）",
        f"unlocked_by={u['unlocked_by']} unlocked_at={u['unlocked_at']} reason={u['reason']} unlock_digest={u['unlock_digest']}",
        f"path: {res['path']}",
    ]))


def cmd_instantiate(args) -> Outcome:
    root = _root(args)
    inputs = _json_arg(getattr(args, "inputs", None), "--inputs")
    params = _json_arg(getattr(args, "params", None), "--params")
    if inputs is None:
        inputs = {}
    if params is None:
        params = {}
    res = pt.instantiate_template(root, args.template_id, inputs, version=getattr(args, "version", None),
                                  params=params, title=getattr(args, "title", None),
                                  order_id=getattr(args, "order_id", None), by=getattr(args, "by", None) or "user",
                                  at=getattr(args, "at", None), confirm=bool(getattr(args, "confirm", False)))
    o = res["order"]
    st = res["source_template"]
    human = "\n".join([
        f"已由模板 {st['id']} v{st['version']} 生成全新生产单 {o['id']} · state={o['state']} revision={o['revision']}",
        f"recipe={o['recipe']['id']}@{o['recipe']['version']} · goal={o['intent']}",
        f"inputs: " + ", ".join(f"{i['slot']}[{i['kind']}]" for i in o["inputs"]),
        f"parameters: {json.dumps(o['parameters'], ensure_ascii=False)}",
        f"source_template digest={st['template_digest']} · order canonical_digest={res['canonical_digest']}",
        f"path: {res['order_path']}",
    ])
    return Outcome(result=res, human=human)
