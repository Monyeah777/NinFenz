"""V7-11 做法组合器 CLI：nf recipe-composition save|list|show|validate|expand|upgrades|verify。

引擎全在 app/cli/nf_app/recipe_composition.py（纯 Python；不新增 Rust op / MCP / capability entry）。
save 必须 --confirm 且通过校验（失败按 issues 首个 code 拒绝并零写，零目录/零文件）。
其余命令只读零写；expand 只展开不执行；upgrades 只提示不自动升级。
"""
from __future__ import annotations

import os
from pathlib import Path

from .. import recipe_composition as rc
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


def _save_doc(args):
    ref = getattr(args, "ref", None)
    fp = getattr(args, "file", None)
    if bool(ref) == bool(fp):
        raise AppError("NF-RCP-011", message="save 需要且只能给一个组合 JSON 路径（位置参数或 --file）；未写任何文件",
                       fix="用 nf recipe-composition save <composition.json> --confirm", path="$")
    p = Path(str(fp or ref))
    if not p.is_file():
        raise AppError("NF-RCP-010", message=f"组合文件不存在: {p}；未写任何文件",
                       fix="检查路径后重试；先 nf recipe-composition validate --file <composition.json> 预检", path="$")
    try:
        return read_json(p)
    except Exception as exc:  # noqa: BLE001
        raise AppError("NF-RCP-001", message=f"组合文件不是合法 JSON: {p}: {exc}；未写任何文件",
                       fix="按 app/schema/recipe-composition/nf-recipe-composition.schema.json 修复 JSON 语法", path="$") from exc


def _issues_text(issues: list[dict]) -> list[str]:
    return [f"  [{i['code']}] {i['path']} · {i['reason']} · fix: {i['fix']}" for i in issues]


def cmd_save(args) -> Outcome:
    root = _root(args)
    doc = _save_doc(args)
    res = rc.save_composition(root, doc, confirm=bool(getattr(args, "confirm", False)))
    human = "\n".join([
        f"做法组合 {res['composition_id']} v{res['version']} {res['status']} · digest={res['composition_digest']}",
        f"path: {res['path']}",
        "未复制/未修改任何 recipe 文件；save 只写 recipe-compositions/<id>.json",
    ])
    return Outcome(result=res, human=human)


def cmd_list(args) -> Outcome:
    res = rc.list_compositions(_root(args))
    lines = [f"做法组合 {res['count']} 个 · list_digest={res['list_digest']}"]
    for e in res["compositions"]:
        lines.append(f"  {e['id']} v{e.get('version')} · valid={e['valid']} · components={e['component_count']} · edges={e['connection_count']} · digest={e.get('composition_digest')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = rc.show_composition(_root(args), getattr(args, "ref", None), getattr(args, "file", None))
    c = res["composition"]
    lines = [
        f"做法组合 {c['id']} v{c['version']} · {c['name']} · valid={res['valid']}",
        f"composition_digest={c['composition_digest']} · recomputed={res['recomputed_digest']} · source={res['source']['path']}",
    ]
    for comp in c["components"]:
        lines.append(f"  step {comp['step_id']} -> {comp['recipe_id']}@{comp['recipe_version']} digest={comp['recipe_digest'][:12]}…")
    for conn in c["connections"]:
        f = conn["from"]
        src = ("input:" + f["input"]) if "input" in f else f"{f['step']}.{f['port']}"
        lines.append(f"  edge {src} -> {conn['to']['step']}.{conn['to']['port']}")
    lines.extend(_issues_text(res.get("issues") or []))
    return Outcome(result=res, human="\n".join(lines))


def cmd_validate(args) -> Outcome:
    root = _root(args)
    doc, source = rc.load_target(root, getattr(args, "ref", None), getattr(args, "file", None))
    res = rc.build_validation(doc, root)
    lines = [f"做法组合校验 {res['composition_id']} · valid={res['valid']} · issues={len(res['issues'])} · source={source['path']}"]
    lines.extend(_issues_text(res["issues"]))
    if not res["valid"]:
        first = res["issues"][0]
        raise AppError(first["code"],
                       message=f"做法组合校验失败：{first['reason']}（共 {len(res['issues'])} 条）",
                       fix=first["fix"], path=first["path"], result=res)
    return Outcome(result=res, human="\n".join(lines), exit=0)


def cmd_expand(args) -> Outcome:
    root = _root(args)
    doc, _source = rc.load_target(root, getattr(args, "ref", None), getattr(args, "file", None))
    res = rc.build_expansion(doc, root)
    lines = [f"展开做法组合 {res['composition_id']} v{res['composition_version']} · steps={len(res['steps'])} · edges={len(res['edges'])} · executes=false",
             f"expanded_digest={res['expanded_digest']}"]
    for s in res["steps"]:
        r = s["recipe"]
        lines.append(f"  {s['ordinal']:>2}. {s['qualified_id']} -> {r['id']}@{r['version']} · {r['title']} · form={r['form']} · params={','.join(p['name'] for p in r['parameters']) or '无'}")
    for e in res["edges"]:
        f = e["from"]
        src = ("input:" + f["input"]) if "input" in f else f"{f['qualified_step']}.{f['port']}"
        lines.append(f"  edge {e['edge_id']}: {src} -> {e['to']['qualified_step']}.{e['to']['port']}")
    for o in res["outputs"]:
        lines.append(f"  output {o['name']} <- {o['from']['qualified_step']}.{o['from']['port']} ({o['type']})")
    return Outcome(result=res, human="\n".join(lines))


def cmd_upgrades(args) -> Outcome:
    root = _root(args)
    doc, _source = rc.load_target(root, getattr(args, "ref", None), getattr(args, "file", None))
    res = rc.build_upgrades(doc, root)
    sm = res["summary"]
    lines = [f"升级提示 {res['composition_id']} · up_to_date={res['up_to_date']} · upgrade_available={sm['upgrade_available']} · breaking={sm['breaking']} · auto_upgrade=false",
             f"upgrades_digest={res['upgrades_digest']}"]
    for c in res["components"]:
        lines.append(f"  step {c['step_id']} · {c['recipe_id']} · {c['pinned']['version']} -> latest {c['latest']['version']} · status={c['status']} · compatible={c['interface']['compatible']}")
        for ch in c["interface"]["changes"]:
            lines.append(f"      [{ch['impact']}] {ch['code']} · {ch['path']} · {ch['reason']}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    res = rc.verify_composition(root, getattr(args, "ref", None), getattr(args, "file", None))
    lines = [
        f"verify 做法组合：verified={res['verified']} · {res['composition_id']} · digest={res['composition_digest']}",
        f"pinned_recipes_checked={res['pinned_recipes_checked']} · checks: " + ", ".join(f"{k}={v}" for k, v in res["checks"].items()),
        f"verify_digest={res['verify_digest']}",
    ]
    return Outcome(result=res, human="\n".join(lines))
