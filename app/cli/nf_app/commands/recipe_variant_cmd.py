"""V7-12 做法变体 CLI：nf recipe-variant create|list|show|effective|impact|decide|revert|verify。

引擎全在 app/cli/nf_app/recipe_variant.py（纯 Python；不新增 Rust op / MCP / Studio）。
create/decide/revert 必须 --confirm 且显式 --reason/--by；校验失败/冲突未解决一律零写。
list/show/effective/impact/verify 只读零写。不复制基础全文、不改任何 base recipe 或其它变体。
"""
from __future__ import annotations

import os
from pathlib import Path

from .. import recipe_variant as rv
from ..canonical import JsonParseError, loads_strict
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


def _parse_obj_arg(raw, flag: str) -> dict | None:
    """解析 --overrides/--choices：内联 JSON 对象、@文件 或 已存在文件路径；失败 NF-RV-006。"""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        raise AppError("NF-RV-006", message=f"--{flag} 为空；未写任何文件",
                       fix=f'传 JSON 对象（如 {{"..."}}）、@file.json 或文件路径', path="$")
    source = text
    if text.startswith("@"):
        p = Path(text[1:])
        if not p.is_file():
            raise AppError("NF-RV-006", message=f"--{flag} 的 @文件不存在: {p}；未写任何文件",
                           fix=f"检查 --{flag} @file.json 路径", path="$")
        try:
            data = p.read_bytes()
        except OSError as exc:
            raise AppError("NF-RV-006", message=f"--{flag} 的 @文件不可读: {p}: {exc}；未写任何文件", fix="检查文件权限", path="$") from exc
        source = str(p)
    elif text.startswith("{") or text.startswith("["):
        data = text.encode("utf-8")
    else:
        p = None
        try:
            p = Path(text)
            is_file = len(text) <= 240 and p.is_file()
        except OSError:
            is_file = False
        if is_file:
            try:
                data = p.read_bytes()
            except OSError as exc:
                raise AppError("NF-RV-006", message=f"--{flag} 文件不可读: {p}: {exc}；未写任何文件", fix="检查文件权限", path="$") from exc
            source = str(p)
        else:
            data = text.encode("utf-8")
    try:
        obj = loads_strict(data)
    except JsonParseError as exc:
        raise AppError("NF-RV-006", message=f"--{flag} 不是合法 JSON（或含浮点/重复键）: {source}: {exc}；未写任何文件",
                       fix=f'传 JSON 对象，例如 --{flag} \'{{"/title":"新标题"}}\' 或 --{flag} @file.json', path="$") from exc
    if not isinstance(obj, dict):
        raise AppError("NF-RV-006", message=f"--{flag} 必须是 JSON 对象（键是 JSON Pointer / 冲突路径）；未写任何文件",
                       fix=f"给对象；--{flag} 不接受数组/标量", path="$")
    return obj


def _issues_text(issues: list[dict]) -> list[str]:
    return [f"  [{i['code']}] {i['path']} · {i['reason']} · fix: {i['fix']}" for i in issues]


def cmd_create(args) -> Outcome:
    root = _root(args)
    overrides = _parse_obj_arg(getattr(args, "overrides", None), "overrides")
    res = rv.create_variant(
        root,
        base_recipe_id=getattr(args, "base_recipe_id", None),
        base_version=getattr(args, "base_version", None),
        name=getattr(args, "name", None),
        overrides=overrides,
        variant_id=getattr(args, "variant_id", None),
        notes=getattr(args, "notes", None),
        by=getattr(args, "by", None),
        reason=getattr(args, "reason", None),
        at=getattr(args, "at", None),
        confirm=bool(getattr(args, "confirm", False)),
    )
    ov = ", ".join(res["override_paths"]) or "无（零 override → 有效=base）"
    lines = [
        f"做法变体 {res['variant_id']} {res['status']} · base {res['base']['recipe_id']}@{res['base']['version']} digest={res['base']['digest']}",
        f"variant_digest={res['variant_digest']} · overrides {len(res['override_paths'])} 项: {ov}",
        f"effective_digest={res['effective_digest']} · equals_base={res['equals_base']}",
        f"path: {res['path']}",
        "只写 recipe-variants/<id>.json（base 引用+差异 overrides+history）；未复制基础全文、未修改任何 base recipe/其它变体",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = rv.list_variants(_root(args))
    lines = [f"做法变体 {res['count']} 个 · list_digest={res['list_digest']}"]
    for e in res["variants"]:
        b = e.get("base") or {}
        lines.append(
            f"  {e['id']} · {e.get('name')} · base={b.get('recipe_id')}@{b.get('version')} · overrides={e['override_count']} · "
            f"upgrade_available={e['upgrade_available']} · valid={e['valid']} · issues={e['issue_count']} · digest={e.get('variant_digest')}"
        )
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = rv.show_variant(_root(args), getattr(args, "ref", None), getattr(args, "file", None))
    v = res["variant"]
    b = v["base"]
    lines = [
        f"做法变体 {v['id']} · {v['name']} · valid={res['valid']}",
        f"base={b['recipe_id']}@{b['version']} digest={b['digest']} · overrides={len(v['overrides'])} 项 · history={len(v['history'])} 条",
        f"variant_digest={v['variant_digest']} · recomputed={res['recomputed_digest']} · source={res['source']['path']}",
    ]
    for p in sorted(v["overrides"]):
        lines.append(f"  override {p} = {v['overrides'][p]!r}")
    for e in v["history"]:
        extra = f" decision={e.get('decision_id')}" if e.get("decision_id") else ""
        lines.append(f"  history#{e['seq']} {e['action']} at={e['at']} by={e['by']}{extra} base={e['base_after']['version']} overrides={len(e['overrides_after'])}")
    lines.extend(_issues_text(res.get("issues") or []))
    return Outcome(result=res, human="\n".join(lines))


def cmd_effective(args) -> Outcome:
    res = rv.effective_variant(_root(args), getattr(args, "ref", None), getattr(args, "file", None))
    eff = res["effective_recipe"]
    lines = [
        f"有效做法（变体 {res['variant_id']}）· base {res['base']['recipe_id']}@{res['base']['version']} · effective_digest={res['effective_digest']} · equals_base={res['equals_base']}",
        f"overrides {len(res['override_paths'])} 项 · applied {len(res['applied'])} 项 · effective recipe: {eff.get('schema')} {eff.get('id')}@{eff.get('version')} · {eff.get('title')} · form={eff.get('form')}",
    ]
    for a in res["applied"]:
        lines.append(f"  {a['path']}: {a['old']!r} -> {a['new']!r}")
    lines.append(f"只读派生视图（不写回 recipe store）· source={res['source']['path']} · effective_report_digest={res['effective_report_digest']}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_impact(args) -> Outcome:
    res = rv.impact_variant(_root(args), getattr(args, "ref", None), getattr(args, "file", None))
    p, l = res["pinned"], res["latest"]
    lines = [
        f"基础升级影响 {res['variant_id']} · status={res['status']} · upgrade_available={res['upgrade_available']} · auto_applied={res['auto_applied']}",
        f"pinned {p['recipe_id']}@{p['version']} digest={p['digest']} → latest {l['version']} digest={l['digest']} · version_changed={res['version_changed']} · digest_changed={res['digest_changed']}",
        f"changed_paths={len(res['changed_paths'])} · conflicts={len(res['conflicts'])} · unaffected_overrides={len(res['unaffected_overrides'])} · impact_digest={res['impact_digest']}",
    ]
    for c in res["changed_paths"]:
        lines.append(f"  [{c['kind']}] {c['path']}")
    for cf in res["conflicts"]:
        lines.append(f"  CONFLICT {cf['path']} · override={cf['override_value']!r} · base_changes={len(cf['base_changes'])} 条 · 显式选择: keep_variant|take_base")
    lines.append("只读提示：不自动改变体/base；用 nf recipe-variant decide <id> --action adopt --choices ... --confirm --reason ... --by ... 显式决定")
    return Outcome(result=res, human="\n".join(lines))


def _decision_human(res: dict) -> str:
    b, a = res["base_before"], res["base_after"]
    lines = [
        f"决定 {res['decision_id']} · action={res['action']} · status={res['status']} · by={res['by']} · at={res['at']}",
        f"base {b['version']} digest={b['digest'][:16]}… → {a['version']} digest={a['digest'][:16]}…",
        f"overrides {len(res['overrides_before'])} → {len(res['overrides_after'])} 项 · removed={', '.join(res['removed_overrides']) or '无'} · choices={', '.join(c['path'] + '=' + c['choice'] for c in res['choices']) or '无'}",
        f"variant_digest {res['variant_digest_before']} → {res['variant_digest_after']} · effective_digest {res['effective_digest_before']} → {res['effective_digest_after']}",
        f"history_seq={res['history_seq']} · fallback_to_base={res['fallback_to_base']} · reason: {res['reason']} · decision_digest={res['decision_digest']}",
        "只写 recipe-variants/<id>.json（history append-only 留痕）；base recipe 未改、其它变体未改",
    ]
    return "\n".join(lines)


def cmd_decide(args) -> Outcome:
    root = _root(args)
    choices = _parse_obj_arg(getattr(args, "choices", None), "choices")
    res = rv.decide_variant(
        root,
        getattr(args, "ref", None),
        action=getattr(args, "action", None),
        choices=choices,
        confirm=bool(getattr(args, "confirm", False)),
        reason=getattr(args, "reason", None),
        by=getattr(args, "by", None),
        at=getattr(args, "at", None),
    )
    return Outcome(result=res, human=_decision_human(res))


def cmd_revert(args) -> Outcome:
    root = _root(args)
    res = rv.revert_variant(
        root,
        getattr(args, "ref", None),
        confirm=bool(getattr(args, "confirm", False)),
        reason=getattr(args, "reason", None),
        by=getattr(args, "by", None),
        at=getattr(args, "at", None),
    )
    return Outcome(result=res, human=_decision_human(res))


def cmd_verify(args) -> Outcome:
    res = rv.verify_variant(_root(args), getattr(args, "ref", None), getattr(args, "file", None))
    lines = [
        f"verify 做法变体：verified={res['verified']} · {res['variant_id']} · digest={res['variant_digest']}",
        f"checks: " + ", ".join(f"{k}={v}" for k, v in res["checks"].items()),
        f"verify_digest={res['verify_digest']}",
    ]
    return Outcome(result=res, human="\n".join(lines))
