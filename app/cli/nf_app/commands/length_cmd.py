"""V6-25 长度预算槽位（nf-length-budget/1 + nf-length-check/1）CLI：nf length ...

只读（免 consent）：budget show/validate、check、verify —— 全部调同一 Rust core op。
写（需 --confirm，capability edit + consent）：budget save / budget set（改 spec 的 slot.budget，同步 template 哈希）。
CLI 不另造计数/摘要/差值：used/remaining/over_by/under_by/issues/path 都来自 nf-app-core。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError
from .common import Outcome


def _root(args):
    from . import order_cmd

    return order_cmd._root(args)


def _read_json(path_text: str, label: str) -> Any:
    p = Path(path_text)
    if not p.is_file():
        raise AppError(
            "NF-LEN-013",
            message=f"{label} 文件不存在: {p}",
            fix="给出存在的 JSON 文件（--budget/--spec/--contents 或 --template 目录）",
            path=str(p),
        )
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AppError(
            "NF-LEN-013",
            message=f"{label} 不是合法 UTF-8 JSON: {p}: {exc}",
            fix="按 nf-length-budget/1 / nf-md-spec/1 / {slot_id:text} JSON 修复后重试",
            path=str(p),
        ) from exc


def _spec_from_template(template_arg: str) -> Any:
    p = Path(template_arg)
    if p.is_dir():
        template_path = p / "template.json"
        base = p
    elif p.is_file():
        template_path = p
        base = p.parent
    else:
        raise AppError("NF-LEN-013", message=f"模板路径不存在: {p}", fix="给 nf-template/1 JSON 文件或模板包目录", path=str(p))
    tpl = _read_json(template_path, "--template")
    if not isinstance(tpl, dict) or tpl.get("schema") != "nf-template/1":
        raise AppError("NF-LEN-013", message="--template 不是 nf-template/1 模板包", fix="给模板包目录或含 schema=nf-template/1 的 template.json", path=str(template_path))
    sp = ((tpl.get("spec") or {}).get("path")) if isinstance(tpl.get("spec"), dict) else None
    if not isinstance(sp, str) or not sp:
        raise AppError("NF-LEN-013", message="模板包 template.spec.path 缺失", fix="修模板包（spec.path 指向内嵌 nf-md-spec/1）", path=str(template_path))
    spec_path = (base / sp).resolve()
    spec = _read_json(spec_path, "template.spec")
    if not isinstance(spec, dict) or spec.get("schema") != "nf-md-spec/1":
        raise AppError("NF-LEN-013", message=f"模板内嵌 spec 不是 nf-md-spec/1: {spec_path}", fix="修模板包内 spec 文件", path=str(spec_path))
    return spec


def _spec_from_recipe(recipe_arg: str, spec_hint: str | None) -> Any:
    rp = Path(recipe_arg)
    rec = _read_json(recipe_arg, "--recipe")
    if not isinstance(rec, dict) or rec.get("schema") != "nf-recipe/1":
        raise AppError("NF-LEN-013", message="--recipe 不是 nf-recipe/1", fix="给 nf-recipe/1 JSON", path=str(rp))
    if spec_hint:
        return _read_json(spec_hint, "--spec")
    ref = ((rec.get("refs") or {}).get("spec")) if isinstance(rec.get("refs"), dict) else None
    sp = ref.get("path") if isinstance(ref, dict) else None
    if not isinstance(sp, str) or not sp:
        raise AppError(
            "NF-LEN-013",
            message="recipe.refs.spec 没有 path，无法定位 spec 文件",
            fix="加 --spec <nf-md-spec/1 JSON> 与 --recipe 一起用（recipe 只存引用）",
            path=str(rp),
        )
    spec_path = (rp.parent / sp).resolve()
    spec = _read_json(spec_path, "recipe.refs.spec")
    if not isinstance(spec, dict) or spec.get("schema") != "nf-md-spec/1":
        raise AppError("NF-LEN-013", message=f"recipe.refs.spec 指向的不是 nf-md-spec/1: {spec_path}", fix="修 recipe.refs.spec.path 或给 --spec", path=str(spec_path))
    return spec


def source_request(
    args,
    *,
    budget_attr: str = "budget",
    spec_attr: str = "spec",
    template_attr: str = "template",
    recipe_attr: str = "recipe",
) -> dict[str, Any]:
    budget = getattr(args, budget_attr, None)
    spec = getattr(args, spec_attr, None)
    template = getattr(args, template_attr, None)
    recipe = getattr(args, recipe_attr, None)
    if budget:
        return {"budget": _read_json(budget, "--budget")}
    if recipe:
        return {"spec": _spec_from_recipe(recipe, spec)}
    if spec:
        return {"spec": _read_json(spec, "--spec")}
    if template:
        return {"spec": _spec_from_template(template)}
    raise AppError(
        "NF-LEN-013",
        message="缺预算来源：给 --budget / --spec / --template / --recipe 之一",
        fix="nf length check --spec spec.json --contents contents.json（或 --budget/--template/--recipe）",
    )


def contents_from_args(args, *, contents_attr: str = "contents") -> dict[str, str]:
    contents: dict[str, str] = {}
    path_text = getattr(args, contents_attr, None)
    if path_text:
        doc = _read_json(path_text, "--contents")
        if not isinstance(doc, dict):
            raise AppError("NF-LEN-013", message="--contents 必须是 {slot_id: text} JSON 对象", fix="传 {\"SLT-01\": \"正文…\"}", path=str(path_text))
        for k, v in doc.items():
            if not isinstance(v, str):
                raise AppError("NF-LEN-013", message=f"--contents 的槽位 {k} 值不是字符串", fix="槽位内容必须是字符串（不要把正文包在对象里）", path=f"$.{k}")
            contents[k] = v
    for item in getattr(args, "text", None) or []:
        if "=" not in item:
            raise AppError("NF-LEN-013", message=f"--text 需要 SLOT=PATH 形式: {item!r}", fix="形如 --text SLT-01=slot01.txt（文件按 UTF-8 读取，保留换行原字节）")
        sid, pth = item.split("=", 1)
        if not sid or not pth:
            raise AppError("NF-LEN-013", message=f"--text 需要 SLOT=PATH 形式: {item!r}", fix="形如 --text SLT-01=slot01.txt")
        p = Path(pth)
        if not p.is_file():
            raise AppError("NF-LEN-013", message=f"--text 的内容文件不存在: {p}", fix="给存在的 UTF-8 文本文件", path=str(p))
        try:
            contents[sid] = p.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise AppError("NF-LEN-013", message=f"--text 内容文件不是 UTF-8 文本: {p}: {exc}", fix="改用 UTF-8 文本文件", path=str(p)) from exc
    return contents


def target_from_args(args) -> dict[str, Any] | None:
    kind = getattr(args, "target_kind", None)
    ref = getattr(args, "target_ref", None)
    if not kind and not ref:
        return None
    t: dict[str, Any] = {}
    if kind:
        t["kind"] = kind
    if ref:
        t["ref"] = ref
    return t


def unwrap_envelope(doc: Any) -> Any:
    """CLI --json 落盘的报告是 {ok,exit,result,error} 信封：verify 自动取 result 再验。"""
    if isinstance(doc, dict) and "schema" not in doc and isinstance(doc.get("result"), dict) and "ok" in doc and "exit" in doc:
        return doc["result"]
    return doc


# ------------------------------------------------------------------ human formatting


def _bounds(minv: Any, maxv: Any, unit: str) -> str:
    lo = "-" if minv is None else str(minv)
    hi = "-" if maxv is None else str(maxv)
    return f"{lo}–{hi} {unit}"


def budget_human(b: dict) -> str:
    lines = [
        f"长度预算 {b.get('id')} · budget_digest={b.get('budget_digest')}",
        "units: chars=unicode_scalar_lf · words=whitespace_tokens · tokens=ascii_runs_cjk_v1（primary=chars）",
        f"槽位预算 {len(b.get('slots') or [])} 条 · 章节预算 {len(b.get('sections') or [])} 条 · 全篇预算 {len(b.get('totals') or [])} 条",
    ]
    for s in b.get("slots") or []:
        bits = [f"槽位 {s.get('slot_id')}"]
        if s.get("section_id"):
            bits.append(f"section={s.get('section_id')}")
        if s.get("name"):
            bits.append(str(s.get("name")))
        lines.append("  " + " · ".join(bits) + f" · {_bounds(s.get('min'), s.get('max'), str(s.get('unit')))}")
    for s in b.get("sections") or []:
        lines.append(f"  章节 {s.get('section_id')} · {_bounds(s.get('min'), s.get('max'), str(s.get('unit')))}")
    for t in b.get("totals") or []:
        lines.append(f"  全篇 · {_bounds(t.get('min'), t.get('max'), str(t.get('unit')))}")
    if not (b.get("slots") or b.get("sections") or b.get("totals")):
        lines.append("  （未声明任何长度约束：check 将给 state=na，无预算不等于通过）")
    return "\n".join(lines)


def check_human(r: dict) -> str:
    sm = r.get("summary") or {}
    lines = [
        "长度检查 · state=%s · applicable=%s · ok=%s over=%s under=%s unknown=%s total=%s"
        % (r.get("state"), r.get("applicable"), sm.get("ok"), sm.get("over"), sm.get("under"), sm.get("unknown"), sm.get("total")),
        "check_digest=%s · budget_digest=%s · content_digest=%s · id=%s"
        % (r.get("check_digest"), r.get("budget_digest"), (r.get("target") or {}).get("content_digest"), r.get("id")),
    ]
    if r.get("state") == "na":
        lines.append("未声明任何长度预算：n/a（无预算不冒充通过，不误拦预检）。")
    for it in r.get("items") or []:
        kind = it.get("kind")
        who = f"槽位 {it.get('slot_id')}" if kind == "slot" else (f"章节 {it.get('section_id')}" if kind == "section" else f"全篇 {it.get('id')}")
        used = "-" if it.get("used") is None else it.get("used")
        lines.append(
            "  [%s] %s · used=%s %s · min=%s max=%s · remaining=%s over_by=%s under_by=%s · path=%s · 修复：%s"
            % (it.get("status"), who, used, it.get("unit"), it.get("min"), it.get("max"), it.get("remaining"),
               it.get("over_by"), it.get("under_by"), it.get("path"), it.get("fix"))
        )
    if r.get("state") == "ok":
        lines.append("全部长度预算满足。")
    elif r.get("state") == "violations":
        lines.append("有超限/不足：交付前预检会阻断；按每项 fix 调整内容或预算后重跑，不会自动截断原文。")
    elif r.get("state") == "unknown":
        lines.append("有预算的槽位缺内容（unknown 不等于 ok）：补内容后重跑；预检会阻断。")
    return "\n".join(lines)


def verify_human(v: dict) -> str:
    rec = v.get("recorded") or {}
    cur = v.get("current") or {}
    lines = [
        f"长度检查复核 · state={v.get('state')} · applicable={v.get('applicable')} · reasons={','.join(v.get('reasons') or []) or '-'}",
        f"recorded: check={rec.get('check_digest')} budget={rec.get('budget_digest')} content={rec.get('content_digest')} state={rec.get('state')}",
        f"current:  check={cur.get('check_digest')} budget={cur.get('budget_digest')} content={cur.get('content_digest')} state={cur.get('state')}",
        f"verify_digest={v.get('verify_digest')} · id={v.get('id')}",
    ]
    for isu in v.get("issues") or []:
        lines.append(f"  [{isu.get('code')}] {isu.get('path')} · {isu.get('message')} · 修复：{isu.get('fix')}")
    if v.get("state") == "fresh":
        lines.append("fresh：预算与内容摘要都与记录一致，旧报告可作凭据。")
    elif v.get("state") == "stale":
        lines.append("stale：预算或内容已变，旧检查已过期，不得当通过；重新 nf length check。")
    else:
        lines.append("invalid：报告 schema/check_digest 被改或损坏；重新 nf length check。")
    return "\n".join(lines)


# ------------------------------------------------------------------ shared helpers for order can-build


def check_from_args(
    args,
    *,
    budget_attr: str = "budget",
    spec_attr: str = "spec",
    template_attr: str = "template",
    recipe_attr: str = "recipe",
    contents_attr: str = "contents",
) -> dict[str, Any]:
    req = source_request(args, budget_attr=budget_attr, spec_attr=spec_attr, template_attr=template_attr, recipe_attr=recipe_attr)
    req["contents"] = contents_from_args(args, contents_attr=contents_attr)
    t = target_from_args(args)
    if t:
        req["target"] = t
    return core.call_ok("length-check", req)


def verify_from_args(
    args,
    report_path: str,
    *,
    budget_attr: str = "budget",
    spec_attr: str = "spec",
    template_attr: str = "template",
    recipe_attr: str = "recipe",
    contents_attr: str = "contents",
) -> dict[str, Any]:
    report = unwrap_envelope(_read_json(report_path, "--length-check"))
    req = source_request(args, budget_attr=budget_attr, spec_attr=spec_attr, template_attr=template_attr, recipe_attr=recipe_attr)
    req["report"] = report
    req["contents"] = contents_from_args(args, contents_attr=contents_attr)
    t = target_from_args(args)
    if t:
        req["target"] = t
    return core.call_ok("length-verify", req)


# ------------------------------------------------------------------ commands


def cmd_budget_show(args) -> Outcome:
    req = source_request(args)
    res = core.call_ok("length-budget-build", req)
    return Outcome(result=res, human=budget_human(res))


def cmd_budget_validate(args) -> Outcome:
    req = source_request(args)
    env = core.call("length-budget-build", req)
    if env.get("ok"):
        b = env.get("result") or {}
        res = {
            "schema": "nf-length-budget-validate/1",
            "valid": True,
            "issues": [],
            "budget_id": b.get("id"),
            "budget_digest": b.get("budget_digest"),
        }
        return Outcome(result=res, human=f"长度预算合法：{b.get('id')} · budget_digest={b.get('budget_digest')}")
    err = env.get("error") or {}
    res = {
        "schema": "nf-length-budget-validate/1",
        "valid": False,
        "issues": [{"code": err.get("code"), "path": err.get("path") or "$", "message": err.get("message"), "fix": err.get("fix")}],
        "budget_id": None,
        "budget_digest": None,
    }
    human = f"长度预算不合法：{err.get('code')} · {err.get('message')} · path={err.get('path')} · 修复：{err.get('fix')}"
    return Outcome(result=res, human=human)


def cmd_check(args) -> Outcome:
    req = source_request(args)
    req["contents"] = contents_from_args(args)
    t = target_from_args(args)
    if t:
        req["target"] = t
    res = core.call_ok("length-check", req)
    return Outcome(result=res, human=check_human(res))


def cmd_verify(args) -> Outcome:
    report = unwrap_envelope(_read_json(args.report, "报告"))
    req = source_request(args)
    req["report"] = report
    req["contents"] = contents_from_args(args)
    t = target_from_args(args)
    if t:
        req["target"] = t
    res = core.call_ok("length-verify", req)
    return Outcome(result=res, human=verify_human(res))


def cmd_budget_save(args) -> Outcome:
    req = source_request(args)
    req["root"] = str(_root(args))
    req["confirm"] = bool(getattr(args, "confirm", False))
    if getattr(args, "at", None):
        req["at"] = args.at
    if getattr(args, "by", None):
        req["by"] = args.by
    res = core.call_ok("length-budget-save", req)
    human = (
        f"已保存长度预算 {res.get('budget_id')} · budget_digest={res.get('budget_digest')} · path={res.get('path')} · already={res.get('already')}"
    )
    return Outcome(result=res, human=human)


def cmd_budget_set(args) -> Outcome:
    entry: dict[str, Any] = {"slot_id": args.slot, "unit": args.unit or "chars"}
    if getattr(args, "clear", False):
        entry["clear"] = True
    else:
        if getattr(args, "min", None) is None and getattr(args, "max", None) is None:
            raise AppError("NF-LEN-012", message="budget set 至少要给 --min 或 --max（或用 --clear 清除该单位预算）", fix="例：--slot SLT-01 --min 120 --max 280 --unit chars --confirm", path="$.patch[0]")
        if getattr(args, "min", None) is not None:
            entry["min"] = args.min
        if getattr(args, "max", None) is not None:
            entry["max"] = args.max
    req: dict[str, Any] = {
        "root": str(_root(args)),
        "spec_path": args.spec_path,
        "patch": [entry],
        "confirm": bool(getattr(args, "confirm", False)),
    }
    if getattr(args, "at", None):
        req["at"] = args.at
    if getattr(args, "by", None):
        req["by"] = args.by
    res = core.call_ok("length-spec-budget-set", req)
    human = (
        f"已改槽位预算 {','.join(res.get('changed_slots') or []) or '(无变化)'} · path={res.get('path')} · template={res.get('template_path')}"
        f" · budget_digest={res.get('budget_digest')} · before={res.get('before_digest')} → after={res.get('after_digest')} · already={res.get('already')}"
    )
    return Outcome(result=res, human=human)
