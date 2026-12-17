"""V6-36 按形态起步 CLI：nf start options/new/choose/start/show/resume/back。

- 首问 = 交付形态（选项来自 V6-29 registry：builtin + 已装域包自定义 forms；不是写死三形，无 persona/行业）。
- 三步（step_count 真实）：new(1) → choose(2，展示该形态 templates/samples/blank/missing) → start(3，真实订单)。
- sample 走 form-sample-open + 真实 order-can-build；template 走 form-template-start；blank 走 order-new + delivery_form。
- 写面（new/choose/start/back）全部需 --confirm；读面 options/show/resume 免确认、零写入。
- state 存 <root>/start-states/<id>.json；resume 即 show（按当前 state 的 next[] 继续）；重复 start 幂等同 order_id。
"""

from __future__ import annotations

from typing import Any

from .. import core
from .common import Outcome
from .form_cmd import _root


def _req_root(args) -> dict[str, Any]:
    return {"root": str(_root(args))}


def _src(o: dict) -> str:
    s = o.get("source") or {}
    kind = s.get("kind") or "?"
    extra = ""
    if s.get("pack_id") not in (None, "", "builtin", "local"):
        extra = ":" + str(s.get("pack_id"))
    return "%s%s" % (kind, extra)


def cmd_options(args) -> Outcome:
    res = core.call_ok("start-options", _req_root(args))
    counts = res.get("counts") or {}
    lines = [
        "按形态起步 · 首问：这次要产出什么形态？（来自 V6-29 registry，含已装域包自定义 forms；不按人群/行业分组）",
        "forms=%s templates=%s samples=%s · options_digest=%s · registry_digest=%s" % (
            counts.get("forms"), counts.get("templates"), counts.get("samples"), res.get("options_digest"), res.get("registry_digest")),
    ]
    for o in res.get("options") or []:
        lines.append("  %-18s %-10s v%-8s templates=%s samples=%s [%s] form_digest=%s" % (
            o.get("form_id"), o.get("title"), o.get("version"), o.get("template_count"), o.get("sample_count"),
            _src(o), str(o.get("form_digest"))[:16]))
        if o.get("has_template"):
            lines.append("      templates: " + ", ".join(o.get("template_ids") or []))
        else:
            lines.append("      MISSING template（显式缺模板；仍可 blank 开单，域包可按形态带 templates/*.json）")
        if o.get("has_sample"):
            lines.append("      samples: " + ", ".join(o.get("sample_ids") or []))
        else:
            lines.append("      MISSING sample（显式缺样例；仍可 template/blank）")
    lines.append("下一步：nf start new --root <root> --confirm → nf start choose <state_id> --form <form_id> --confirm → nf start start <state_id> --kind sample|template|blank ... --confirm")
    return Outcome(result=res, human="\n".join(lines))


def cmd_new(args) -> Outcome:
    req = _req_root(args)
    req["confirm"] = bool(args.confirm)
    for k in ("id", "at"):
        if getattr(args, k, None):
            req[k] = getattr(args, k)
    if getattr(args, "actor", None):
        req["actor"] = args.actor
    res = core.call_ok("start-new", req)
    st = res.get("state") or {}
    lines = [
        "按形态起步 state 已建：%s · step %s/%s（step_count=%s，status=%s）" % (
            st.get("id"), res.get("step"), res.get("step_total", 3), res.get("step_count"), st.get("status")),
        "  state_digest: %s · options=%s · registry_digest=%s" % (
            res.get("state_digest"), len(st.get("options") or []), st.get("registry_digest")),
        "  首问形态 options（来自 registry；无 persona/行业）：" + " · ".join(
            "%s(t=%s,s=%s)" % (o.get("form_id"), o.get("template_count"), o.get("sample_count")) for o in st.get("options") or []),
    ]
    for n in res.get("next") or []:
        lines.append("  next: " + n)
    return Outcome(result=res, human="\n".join(lines))


def _choices_lines(choices: dict) -> list[str]:
    lines: list[str] = []
    for t in choices.get("templates") or []:
        lines.append("  template %s@%s · %s · units=%s · formats=%s · digest=%s" % (
            t.get("id"), t.get("version"), t.get("title"), t.get("unit_count"),
            ",".join(t.get("target_formats") or []), str(t.get("template_digest"))[:16]))
    for s in choices.get("samples") or []:
        lines.append("  sample   %s · %s · order_id=%s · formats=%s · digest=%s" % (
            s.get("id"), s.get("title"), s.get("order_id"), ",".join(s.get("export_formats") or []),
            str(s.get("sample_digest"))[:16]))
    blank = choices.get("blank") or {}
    lines.append("  blank    空白开单：available=%s requires=%s（nf start start <id> --kind blank --title <标题> --confirm）" % (
        blank.get("available"), ",".join(blank.get("requires") or [])))
    for m in choices.get("missing") or []:
        lines.append("  MISSING %s [%s] %s → %s" % (m.get("kind"), m.get("code"), m.get("message"), m.get("fix")))
    return lines


def cmd_choose(args) -> Outcome:
    req = _req_root(args)
    req["id"] = args.state_id
    req["form_id"] = args.form
    req["confirm"] = bool(args.confirm)
    if getattr(args, "form_version", None):
        req["form_version"] = args.form_version
    for k in ("at",):
        if getattr(args, k, None):
            req[k] = getattr(args, k)
    if getattr(args, "actor", None):
        req["actor"] = args.actor
    res = core.call_ok("start-choose", req)
    st = res.get("state") or {}
    cf = res.get("chosen_form") or st.get("chosen_form") or {}
    lines = [
        "已选形态：%s@%s %s · step %s/%s（step_count=%s）%s" % (
            cf.get("form_id"), cf.get("version"), cf.get("title"), res.get("step"), res.get("step_total", 3),
            res.get("step_count"), " · already（重复选择幂等）" if res.get("already") else ""),
        "  chosen_form.form_digest: %s · state_digest=%s" % (cf.get("form_digest"), res.get("state_digest")),
    ]
    lines.extend(_choices_lines(res.get("choices") or {}))
    for n in (res.get("next") or [])[:3]:
        lines.append("  next: " + n)
    return Outcome(result=res, human="\n".join(lines))


def cmd_back(args) -> Outcome:
    req = _req_root(args)
    req["id"] = args.state_id
    req["confirm"] = bool(args.confirm)
    if getattr(args, "at", None):
        req["at"] = args.at
    if getattr(args, "actor", None):
        req["actor"] = args.actor
    res = core.call_ok("start-back", req)
    st = res.get("state") or {}
    lines = ["已后退到 step %s/%s（step_count=%s，status=%s）%s" % (
        res.get("step"), res.get("step_total", 3), res.get("step_count"), st.get("status"),
        " · already（已在 step1）" if res.get("already") else " · 原选择已 replaced 并记入 history")]
    lines.append("  state_digest: %s · 未创建可重选形态；已创建则 back 拒绝" % res.get("state_digest"))
    return Outcome(result=res, human="\n".join(lines))


def cmd_start(args) -> Outcome:
    req = _req_root(args)
    req["id"] = args.state_id
    req["kind"] = args.kind
    req["confirm"] = bool(args.confirm)
    for attr, key in (("sample_id", "sample_id"), ("template_id", "template_id"), ("title", "title"), ("at", "at")):
        v = getattr(args, attr, None)
        if v:
            req[key] = v
    if getattr(args, "actor", None):
        req["actor"] = args.actor
    res = core.call_ok("start-start", req)
    cb = res.get("can_build") or {}
    lines = [
        "按形态起步完成：kind=%s · order_id=%s · step %s/%s（step_count=%s，status=%s）%s" % (
            res.get("start_kind"), res.get("order_id"), res.get("step"), res.get("step_total", 3),
            res.get("step_count"), res.get("status"), " · already（幂等：同一 order_id，不重复建单）" if res.get("already") else ""),
        "  order_path: %s · order_digest=%s · state_digest=%s" % (
            res.get("order_path"), res.get("order_digest"), res.get("state_digest")),
        "  can_build: evaluated=%s verdict=%s passed=%s blockers=%s digest=%s" % (
            cb.get("evaluated"), cb.get("verdict"), cb.get("passed"), cb.get("blocker_count"), cb.get("can_build_digest")),
    ]
    if cb.get("evaluated") is not True:
        lines.append("  说明：该起点是真实 draft 订单（delivery_form 已归档），但没有内嵌装配计划 → 未评估，不宣称可装配。")
    for b in cb.get("blockers") or []:
        lines.append("    blocker [%s] %s %s → fix: %s" % (b.get("code"), b.get("path"), b.get("message"), b.get("fix")))
    if cb.get("fix"):
        lines.append("  fix: " + str(cb.get("fix")))
    for n in res.get("next") or []:
        lines.append("  next: " + n)
    return Outcome(result=res, human="\n".join(lines))


def _show(args, resume: bool) -> Outcome:
    req = _req_root(args)
    req["id"] = args.state_id
    res = core.call_ok("start-show", req)
    st = res.get("state") or {}
    title = "恢复按形态起步（resume=show，按当前 state 继续）" if resume else "按形态起步 state"
    lines = [
        "%s：%s · step %s/%s（step_count=%s，status=%s）" % (
            title, st.get("id"), res.get("step"), res.get("step_total", 3), res.get("step_count"), res.get("status")),
        "  state_digest: %s · chosen_form=%s · start_kind=%s · order_id=%s" % (
            res.get("state_digest"), (st.get("chosen_form") or {}).get("form_id"),
            st.get("start_kind"), res.get("order_id")),
    ]
    if st.get("chosen_form") is None and res.get("status") == "open":
        lines.append("  首问形态：" + " · ".join("%s(t=%s,s=%s)" % (o.get("form_id"), o.get("template_count"), o.get("sample_count")) for o in st.get("options") or []))
    if st.get("choices"):
        lines.extend(_choices_lines(st.get("choices") or {}))
    cb = res.get("can_build") or {}
    if cb:
        lines.append("  can_build: evaluated=%s verdict=%s passed=%s blockers=%s" % (
            cb.get("evaluated"), cb.get("verdict"), cb.get("passed"), cb.get("blocker_count")))
        for b in cb.get("blockers") or []:
            lines.append("    blocker [%s] %s %s → fix: %s" % (b.get("code"), b.get("path"), b.get("message"), b.get("fix")))
    for n in res.get("next") or []:
        lines.append("  next: " + n)
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    return _show(args, resume=False)


def cmd_resume(args) -> Outcome:
    return _show(args, resume=True)
