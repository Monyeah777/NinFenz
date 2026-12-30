"""nf meta：v5 元能力的定义/编译/预览/安装/回滚/运行面。

所有命令只经本仓 Python 编译器与真实 core op；不联网、不执行任意代码。
Studio/CLI 用它定义能力；Android 只消费导出的 nf-meta-pack/1。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import core as nf_core
from ..errors import AppError
from ..io_utils import read_json, read_text, write_bytes_atomic, write_json_atomic
from ..meta import block as block_mod
from ..meta import eval as eval_mod
from ..meta import layout as layout_mod
from ..meta import outline as outline_mod
from ..meta import policy as policy_mod
from ..meta import recipe as recipe_mod
from ..meta import skill as skill_mod
from ..meta import tool as tool_mod
from ..meta import transform as transform_mod
from ..meta.core import compile_meta, canonical_kind, preview_meta
from ..meta.registry import MetaRegistry
from .common import Outcome, format_human


def _spec(path: str) -> dict[str, Any]:
    doc = read_json(Path(path))
    if not isinstance(doc, dict):
        raise AppError("NF-E-002", message=f"对象必须是 JSON object: {path}", fix="按 app/schema 修正")
    return doc


def _draft(path: str) -> dict[str, Any]:
    return _spec(path)


def _registry(args) -> MetaRegistry:
    return MetaRegistry(getattr(args, "root", None))


def _json_arg(raw: str | None, path: str | None, what: str) -> dict[str, Any]:
    if path:
        doc = _spec(path)
    elif raw:
        try:
            doc = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AppError("NF-E-003", message=f"{what} 不是合法 JSON: {exc}", fix="给 JSON object") from exc
    else:
        doc = {}
    if not isinstance(doc, dict):
        raise AppError("NF-E-003", message=f"{what} 必须是 JSON object", fix="给 object")
    return doc


def cmd_validate(args) -> Outcome:
    env = compile_meta(args.kind, _spec(args.spec))
    result = {"schema": "nf-meta-validate/1", "ok": True, "kind": env["kind"], "id": env["id"], "version": env["version"], "digest": env["digest"]}
    return Outcome(result=result, human=format_human("元对象校验", [("kind", env["kind"]), ("id", env["id"]), ("digest", env["digest"][:12])]))


def cmd_compile(args) -> Outcome:
    env = compile_meta(args.kind, _spec(args.spec))
    if getattr(args, "out", None):
        write_json_atomic(Path(args.out), env, canonical=False)
    return Outcome(result=env, human=format_human("元对象编译", [("kind", env["kind"]), ("compiled", env["compiled_digest"][:12])]))


def cmd_preview(args) -> Outcome:
    env = compile_meta(args.kind, _spec(args.spec))
    result = preview_meta(args.kind, env)
    if getattr(args, "out", None):
        write_json_atomic(Path(args.out), result, canonical=False)
    return Outcome(result=result, human=format_human("元对象预览", [("kind", args.kind), ("id", env["id"])]))


def cmd_install(args) -> Outcome:
    reg = _registry(args)
    env = reg.install(args.kind, _spec(args.spec), source="local")
    return Outcome(result=env, human=format_human("元对象已安装", [("kind", env["kind"]), ("id", env["id"]), ("version", env["version"])]))


def cmd_list(args) -> Outcome:
    result = _registry(args).list(getattr(args, "kind", None))
    return Outcome(result=result, human=format_human("元对象 registry", [("count", result["count"]), ("root", result["root"])]))


def cmd_show(args) -> Outcome:
    result = _registry(args).show(args.kind, args.id, getattr(args, "version", None))
    return Outcome(result=result, human=format_human("元对象", [("id", result["id"]), ("version", result["version"]), ("active", result.get("active"))]))


def cmd_rollback(args) -> Outcome:
    result = _registry(args).rollback(args.kind, args.id, getattr(args, "to", None))
    return Outcome(result=result, human=format_human("已回滚", [("id", result["id"]), ("version", result["version"])]))


def cmd_remove(args) -> Outcome:
    result = _registry(args).remove(args.kind, args.id, getattr(args, "version", None))
    return Outcome(result=result, human=format_human("已删除", [("id", result["id"]), ("version", result["version"])]))


def cmd_verify(args) -> Outcome:
    result = _registry(args).verify()
    return Outcome(result=result, human=format_human("registry 校验", [("ok", result["ok"]), ("problems", len(result["problems"]))]))


def cmd_rebuild(args) -> Outcome:
    result = _registry(args).rebuild_index()
    return Outcome(result=result, human=format_human("registry 重建", [("rebuilt", result["rebuilt"])]))


def cmd_pack(args) -> Outcome:
    pack = _registry(args).export_pack(args.id, args.version, ids=args.only or [])
    if args.out:
        write_json_atomic(Path(args.out), pack, canonical=False)
    return Outcome(result=pack, human=format_human("meta pack", [("items", len(pack["items"])), ("out", args.out or "stdout")]))


def cmd_import(args) -> Outcome:
    pack = _spec(args.pack)
    result = _registry(args).import_pack(pack, source=f"pack:{pack.get('id')}@{pack.get('version')}", activate=not args.no_activate)
    return Outcome(result=result, human=format_human("meta pack 已导入", [("count", result["count"])]))


def cmd_block_render(args) -> Outcome:
    spec = _spec(args.spec)
    values = _json_arg(args.values, args.values_file, "values")
    if args.blocks:
        result = {"schema": "nf-block-blocks/1", "blocks": block_mod.to_blocks(spec, values)}
    else:
        result = block_mod.render(spec, values)
    if args.out:
        if isinstance(result, dict) and "html" in result and args.out.endswith((".html", ".htm")):
            write_bytes_atomic(Path(args.out), str(result["html"]).encode("utf-8"))
        else:
            write_json_atomic(Path(args.out), result, canonical=False)
    return Outcome(result=result, human=format_human("块渲染", [("type", result.get("type")), ("out", args.out or "stdout")]))


def cmd_block_expand(args) -> Outcome:
    draft = _draft(args.draft)
    reg = _registry(args)
    specs: dict[str, dict[str, Any]] = {}
    for row in reg.list("block")["objects"]:
        if row.get("active"):
            env = reg.resolve("block", str(row["id"]))
            spec = env.get("spec") or {}
            specs[str(spec.get("type"))] = spec
            specs[str(spec.get("id"))] = spec
    expanded = block_mod.expand_draft(draft, specs)
    if args.out:
        write_json_atomic(Path(args.out), expanded, canonical=False)
    return Outcome(result=expanded, human=format_human("草稿已展开", [("blocks", len(expanded.get("blocks") or []))]))


def cmd_transform_apply(args) -> Outcome:
    spec = _spec(args.spec)
    draft = _draft(args.draft)
    result = transform_mod.apply_to_draft(spec, draft, args.block, registry=_registry(args), apply=args.apply)
    if args.out:
        write_json_atomic(Path(args.out), result, canonical=False)
    return Outcome(result=result, human=format_human("变换建议" if not args.apply else "变换已应用", [("ok", result["result"]["ok"]), ("changed", result["result"]["changed"])]))


def cmd_recipe_preview(args) -> Outcome:
    spec = _spec(args.spec)
    graph = _spec(args.graph)
    spec_doc = _spec(args.artifact) if getattr(args, "artifact", None) else None
    result = recipe_mod.preview(spec, graph, spec_doc)
    if not args.plan:
        result.pop("plan", None)
    if args.out:
        write_json_atomic(Path(args.out), result, canonical=False)
    return Outcome(result=result, human=format_human("配方预览", [("plan", result["plan_digest"][:12]), ("steps", len(result["steps"]))]))


def cmd_recipe_ab(args) -> Outcome:
    graph = _spec(args.graph)
    spec_doc = _spec(args.artifact) if getattr(args, "artifact", None) else None
    result = recipe_mod.ab(_spec(args.a), _spec(args.b), graph, spec_doc)
    if args.out:
        write_json_atomic(Path(args.out), result, canonical=False)
    return Outcome(result=result, human=format_human("配方 A/B", [("same_plan", result["same_plan"])]))


def cmd_outline_solve(args) -> Outcome:
    grammar = _spec(args.spec)
    draft = _draft(args.draft)
    result = outline_mod.solve(grammar, draft, max_candidates=args.max_candidates)
    if args.apply is not None:
        idx = max(1, args.apply) - 1
        candidate = result["candidates"][idx]
        applied = outline_mod.apply(grammar, draft, candidate)
        if args.out:
            write_json_atomic(Path(args.out), applied, canonical=False)
        return Outcome(result={"schema": "nf-outline-applied/1", "draft": applied, "candidate": candidate}, human=format_human("大纲已应用", [("chapters", len(candidate["chapters"]))]))
    if args.out:
        write_json_atomic(Path(args.out), result, canonical=False)
    return Outcome(result=result, human=format_human("大纲候选", [("best", result["best"]), ("pass", result["pass"])]))


def cmd_layout_render(args) -> Outcome:
    env = compile_meta("layout", _spec(args.spec))
    draft = _draft(args.draft)
    tree = layout_mod.tree(env, list(draft.get("blocks") or []), title=str(draft.get("title") or ""))
    if args.format == "html":
        result: Any = {"schema": "nf-layout-html/1", "html": layout_mod.html(tree), "tree_digest": tree["tree_digest"]}
    elif args.format == "print":
        result = layout_mod.print_plan(tree)
    else:
        result = tree
    if args.out:
        if args.format == "html":
            write_bytes_atomic(Path(args.out), str(result["html"]).encode("utf-8"))
        else:
            write_json_atomic(Path(args.out), result, canonical=False)
    return Outcome(result=result, human=format_human("布局渲染", [("format", args.format), ("tree", tree["tree_digest"][:12])]))


def cmd_eval_run(args) -> Outcome:
    spec = _spec(args.spec)
    if args.target:
        target = _spec(args.target)
        result = eval_mod.run_transform(spec, target, registry=_registry(args))
    elif args.outputs:
        outputs = _spec(args.outputs)
        result = eval_mod.run(spec, {str(k): str(v) for k, v in outputs.items()})
    else:
        raise AppError("NF-E-003", message="需要 --target（transform）或 --outputs（task_id→文本）", fix="给评测输入")
    if args.baseline:
        result = {"result": result, "compare": eval_mod.compare(result, _spec(args.baseline))}
    if args.out:
        write_json_atomic(Path(args.out), result, canonical=False)
    return Outcome(result=result, human=format_human("评估完成", [("score", (result.get("result") or result).get("score"))]))


def cmd_policy_check(args) -> Outcome:
    pol = _spec(args.spec)
    ops = [x for x in (args.ops or "").split(",") if x]
    scopes = [x for x in (args.scopes or "").split(",") if x]
    result = policy_mod.apply_policy(args.base, pol, tool=args.tool, ops=ops, scopes=scopes, risk=args.risk)
    if args.log:
        policy_mod.log(args.log, result)
    if args.out:
        write_json_atomic(Path(args.out), result, canonical=False)
    return Outcome(result=result, human=format_human("策略判定", [("decision", result["decision"]), ("rule", result.get("rule_id"))]))


def cmd_skill_check(args) -> Outcome:
    spec = _spec(args.spec)
    output = _json_arg(args.output, args.output_file, "output")
    result = skill_mod.check_output(spec, output)
    return Outcome(result=result, human=format_human("Skill 输出校验", [("ok", result["ok"])]))


def cmd_tool_dry_run(args) -> Outcome:
    result = tool_mod.dry_run(_spec(args.spec), _json_arg(args.input, args.input_file, "input"), approved=args.approve)
    if args.out:
        write_json_atomic(Path(args.out), result, canonical=False)
    return Outcome(result=result, human=format_human("工具 dry-run", [("allow", result["allow"]), ("asks", result["needs_approval"])]))


def cmd_tool_run(args) -> Outcome:
    result = tool_mod.run(_spec(args.spec), _json_arg(args.input, args.input_file, "input"), approved=args.approve)
    if args.out:
        write_json_atomic(Path(args.out), result, canonical=False)
    return Outcome(result=result, human=format_human("工具执行", [("steps", len(result["steps"]))]))


__all__ = [
    "cmd_validate",
    "cmd_compile",
    "cmd_preview",
    "cmd_install",
    "cmd_list",
    "cmd_show",
    "cmd_rollback",
    "cmd_remove",
    "cmd_verify",
    "cmd_rebuild",
    "cmd_pack",
    "cmd_import",
    "cmd_block_render",
    "cmd_block_expand",
    "cmd_transform_apply",
    "cmd_recipe_preview",
    "cmd_recipe_ab",
    "cmd_outline_solve",
    "cmd_layout_render",
    "cmd_eval_run",
    "cmd_policy_check",
    "cmd_skill_check",
    "cmd_tool_dry_run",
    "cmd_tool_run",
]


def cmd_skill_port_route(args) -> Outcome:
    """Route a contract through the provider + contracts embedded in an exported skill pack."""
    import zipfile
    from ..canonical import loads_strict
    pack = Path(args.pack)
    if not pack.is_file():
        raise AppError("NF-E-004", message="skill 包不存在: " + str(pack), fix="给 export format=skill 生成的 result.skill.zip")
    try:
        with zipfile.ZipFile(pack) as z:
            raw = z.read("nf-provider.json").decode("utf-8")
    except (KeyError, OSError, UnicodeDecodeError, zipfile.BadZipFile) as exc:
        raise AppError("NF-E-003", message="skill 包缺 nf-provider.json 或 zip 非法: " + str(exc),
                       fix="先 export format=skill 生成含 nf-provider.json 的 skill 包") from exc
    try:
        bundle = loads_strict(raw)
    except Exception as exc:
        raise AppError("NF-E-003", message="nf-provider.json 不是合法 canonical JSON: " + str(exc)) from exc
    if not isinstance(bundle, dict) or bundle.get("schema") != "nf-skill-port-bundle/1" \
            or not isinstance(bundle.get("contracts"), list) or not isinstance(bundle.get("provider"), dict):
        raise AppError("NF-E-003", message="nf-provider.json 不是 nf-skill-port-bundle/1（contracts+provider）")
    requirement = {"contract": args.contract}
    raw_available = getattr(args, "available", None)
    available = [x.strip() for x in raw_available.split(",") if x.strip()] if raw_available else []
    if available:
        requirement["available"] = available
    env = nf_core.call("port-route", {"requirements": [requirement], "contracts": bundle["contracts"],
                                      "providers": [bundle["provider"]]})
    if not env.get("ok"):
        raise AppError("NF-PTR-020", message="port-route 调用失败: " + str((env.get("error") or {}).get("message", "unknown")))
    plan = env.get("result")
    if not isinstance(plan, dict) or plan.get("routable") is not True:
        raise AppError("NF-PTR-021", message="skill 包 provider 不能满足 contract " + str(args.contract),
                       fix="核对 --contract / --available 与 skill 包内 nf-provider.json 的 ports", result=plan)
    chosen = ((plan.get("requirements") or [{}])[0]).get("chosen") or {}
    lines = ["skill port route: routable=true",
             "  provider=" + str(chosen.get("provider_id")),
             "  kind=" + str(chosen.get("kind")),
             "  plan_digest=" + str(plan.get("plan_digest"))]
    return Outcome(result=plan, human="\n".join(lines))
