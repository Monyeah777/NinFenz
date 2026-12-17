"""V6-34 形态模板与样例 CLI：nf form-template / nf form-sample。

- form-template list/show/validate（只读）、start（写：按模板开新 nf-production-order/1，需 --confirm）。
- form-sample list/show/validate/verify（只读；verify 在临时目录真实 export 并比对 expected）、
  open（写：把样例内嵌订单写入本机 store，需 --confirm，不覆盖不同内容的旧单）、
  export（写：真实走 V6-10 export 产出文件 + manifest，需 --confirm）。
- 数据源：builtin fixtures + <root>/domain_packs/installed/<pack>/{templates,samples}/*.json；
  模板/样例只读，起手/打开只复制生成新订单，不改模板/样例。所有逻辑/摘要/校验在 core form_templates.rs。
"""

from __future__ import annotations

from typing import Any

from .. import core
from ..errors import AppError
from .common import Outcome
from .form_cmd import _issues_lines, _read_json, _root


def _req_root(args) -> dict[str, Any]:
    return {"root": str(_root(args))}


def _src(f: dict) -> str:
    s = f.get("source") or {}
    return "%s%s%s" % (s.get("kind"), (":" + str(s.get("pack_id"))) if s.get("pack_id") not in (None, "builtin", "") else "", ("/" + str(s.get("path"))) if s.get("path") else "")


def cmd_template_list(args) -> Outcome:
    res = core.call_ok("form-template-list", _req_root(args))
    counts = res.get("counts") or {}
    lines = ["形态模板注册表：templates=%s conflicts=%s invalid=%s · registry_digest=%s" % (
        counts.get("templates"), counts.get("conflicts"), counts.get("invalid"), res.get("registry_digest"))]
    for s in res.get("summaries") or []:
        lines.append("  %-26s v%-8s form=%s@%s units=%s formats=%s [%s] digest=%s" % (
            s.get("id"), s.get("version"), s.get("form_id"), s.get("form_version"), s.get("unit_count"),
            ",".join(s.get("target_formats") or []), _src({"source": s.get("source")}), str(s.get("template_digest"))[:16]))
    for m in res.get("forms_without_template") or []:
        lines.append("  MISSING template for form %s@%s (form_digest=%s) — 显式缺模板，不崩；域包可带 templates/*.json" % (
            m.get("form_id"), m.get("form_version"), str(m.get("form_digest"))[:16]))
    for c in res.get("conflicts") or []:
        lines.append("  CONFLICT %s [%s] %s -> %s" % (c.get("id"), c.get("kind"), c.get("message"), c.get("fix")))
    for iv in res.get("invalid") or []:
        lines.append("  INVALID %s path=%s [%s] %s -> %s" % (iv.get("id"), iv.get("path"), iv.get("code"), iv.get("message"), iv.get("fix")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_template_show(args) -> Outcome:
    req = _req_root(args)
    req["id"] = args.template_id
    if getattr(args, "version", None):
        req["version"] = args.version
    res = core.call_ok("form-template-show", req)
    t = res.get("template") or {}
    lines = ["模板 %s@%s · %s" % (t.get("id"), t.get("version"), t.get("title")),
             "  form: %s@%s · form_digest=%s" % (t.get("form_id"), t.get("form_version"), t.get("form_digest")),
             "  template_digest: %s" % t.get("template_digest"),
             "  source: %s" % _src(t),
             "  description: %s" % t.get("description", "")]
    st = t.get("starter") or {}
    lines.append("  starter: title=%s · target_formats=%s · recipe=%s@%s" % (
        st.get("title"), ",".join(st.get("target_formats") or []), st.get("recipe_id", "-"), st.get("recipe_version", "-")))
    lines.append("  units (填写提示；按形态顺序):")
    for u in t.get("units") or []:
        lines.append("    - %s (required=%s): %s" % (u.get("unit_id"), u.get("required"), u.get("prompt")))
    fc = res.get("form_check") or {}
    lines.append("  form_check: passed=%s check_digest=%s" % (fc.get("passed"), fc.get("check_digest")))
    for sm in res.get("samples") or []:
        lines.append("  sample: %s digest=%s · %s" % (sm.get("id"), str(sm.get("sample_digest"))[:16], sm.get("title")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_template_validate(args) -> Outcome:
    doc = _read_json(args.file, "form template 草稿")
    req = _req_root(args)
    req["template"] = doc
    res = core.call_ok("form-template-validate", req)
    lines = ["form template %s@%s：%s" % (res.get("id"), res.get("version"), "合法" if res.get("valid") else "不合法")]
    if res.get("template_digest"):
        lines.append("  template_digest: %s" % res.get("template_digest"))
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_template_start(args) -> Outcome:
    req = _req_root(args)
    req["template_id"] = args.template_id
    req["confirm"] = bool(args.confirm)
    for k in ("id", "title", "at"):
        if getattr(args, k, None):
            req[k] = getattr(args, k)
    if getattr(args, "actor", None):
        req["actor"] = args.actor
    res = core.call_ok("form-template-start", req)
    lines = ["已按模板开单：%s → %s（%s）" % (res.get("template_id"), res.get("order_id"), res.get("rel_path")),
             "  delivery_form: %s@%s form_digest=%s · units=%s" % (res.get("form_id"), res.get("form_version"), str(res.get("form_digest"))[:16], ",".join(res.get("delivery_units") or [])),
             "  template_digest: %s（模板只读，未修改）" % res.get("template_digest"),
             "  path: %s" % res.get("path")]
    return Outcome(result=res, human="\n".join(lines))


def cmd_sample_list(args) -> Outcome:
    res = core.call_ok("form-sample-list", _req_root(args))
    counts = res.get("counts") or {}
    lines = ["形态样例注册表：samples=%s conflicts=%s invalid=%s · registry_digest=%s" % (
        counts.get("samples"), counts.get("conflicts"), counts.get("invalid"), res.get("registry_digest"))]
    for s in res.get("summaries") or []:
        lines.append("  %-28s form=%s@%s template=%s order=%s formats=%s [%s] digest=%s" % (
            s.get("id"), s.get("form_id"), s.get("form_version"), s.get("template_id"), s.get("order_id"),
            ",".join(s.get("export_formats") or []), _src({"source": s.get("source")}), str(s.get("sample_digest"))[:16]))
    for m in res.get("forms_without_sample") or []:
        lines.append("  MISSING sample for form %s@%s (form_digest=%s) — 显式缺样例，不崩" % (
            m.get("form_id"), m.get("form_version"), str(m.get("form_digest"))[:16]))
    for m in res.get("templates_without_sample") or []:
        lines.append("  MISSING sample for template %s@%s (template_digest=%s)" % (
            m.get("template_id"), m.get("version"), str(m.get("template_digest"))[:16]))
    for c in res.get("conflicts") or []:
        lines.append("  CONFLICT %s [%s] %s -> %s" % (c.get("id"), c.get("kind"), c.get("message"), c.get("fix")))
    for iv in res.get("invalid") or []:
        lines.append("  INVALID %s path=%s [%s] %s -> %s" % (iv.get("id"), iv.get("path"), iv.get("code"), iv.get("message"), iv.get("fix")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_sample_show(args) -> Outcome:
    req = _req_root(args)
    req["id"] = args.sample_id
    res = core.call_ok("form-sample-show", req)
    s = res.get("sample") or {}
    order = s.get("order") or {}
    lines = ["样例 %s · %s" % (s.get("id"), s.get("title")),
             "  form=%s@%s form_digest=%s · template=%s template_digest=%s" % (
                 s.get("form_id"), s.get("form_version"), str(s.get("form_digest"))[:16], s.get("template_id"), str(s.get("template_digest"))[:16]),
             "  sample_digest: %s · source: %s" % (s.get("sample_digest"), _src(s)),
             "  order: %s · state=%s · title=%s · inputs=%s" % (order.get("id"), order.get("state"), order.get("title"), len(order.get("inputs") or [])),
             "  form_origin: kind=%s template=%s@%s digest=%s" % ((order.get("form_origin") or {}).get("kind"), (order.get("form_origin") or {}).get("template_id"), (order.get("form_origin") or {}).get("template_version"), str((order.get("form_origin") or {}).get("template_digest"))[:16]),
             "  document: %s 字" % len((s.get("document") or {}).get("markdown") or ""),
             "  expected: form_check=%s can_build=%s formats=%s" % ((s.get("expected") or {}).get("form_check"), (s.get("expected") or {}).get("can_build"), ",".join((s.get("expected") or {}).get("export_formats") or []))]
    for o in ((s.get("expected") or {}).get("outputs") or []):
        lines.append("    output %s name=%s bytes=%s sha256=%s" % (o.get("format"), o.get("name"), o.get("bytes"), str(o.get("sha256"))[:16]))
    lines.append("  next: " + " · ".join(res.get("next") or []))
    return Outcome(result=res, human="\n".join(lines))


def cmd_sample_validate(args) -> Outcome:
    doc = _read_json(args.file, "form sample 草稿")
    req = _req_root(args)
    req["sample"] = doc
    res = core.call_ok("form-sample-validate", req)
    lines = ["form sample %s：%s" % (res.get("id"), "合法" if res.get("valid") else "不合法")]
    if res.get("sample_digest"):
        lines.append("  sample_digest: %s" % res.get("sample_digest"))
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_sample_verify(args) -> Outcome:
    req = _req_root(args)
    req["id"] = args.sample_id
    res = core.call_ok("form-sample-verify", req)
    op = res.get("open") or {}
    fc = res.get("form_check") or {}
    cb = res.get("can_build") or {}
    ex = res.get("export") or {}
    lines = ["样例验证 %s：%s · verify_digest=%s" % (res.get("sample_id"), "通过" if res.get("passed") else "不通过", res.get("verify_digest")),
             "  open: valid=%s order=%s title=%s state=%s form=%s" % (op.get("valid"), op.get("order_id"), op.get("title"), op.get("state"), (op.get("delivery_form") or {}).get("id")),
             "  form_check: passed=%s check_digest=%s" % (fc.get("passed"), fc.get("check_digest")),
             "  can_build: verdict=%s passed=%s witness=%s digest=%s" % (cb.get("verdict"), cb.get("passed"), cb.get("witness_present"), cb.get("can_build_digest")),
             "  export: passed=%s formats=%s" % (ex.get("passed"), ",".join(f.get("format", "") for f in (ex.get("formats") or [])))]
    for f in ex.get("formats") or []:
        lines.append("    %s ok=%s actual_sha=%s bytes=%s manifest_sha=%s expected_matches=%s" % (
            f.get("format"), f.get("ok"), str(f.get("actual_sha256", ""))[:16], f.get("actual_bytes"), str(f.get("manifest_sha256", ""))[:16], f.get("expected_matches")))
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_sample_open(args) -> Outcome:
    req = _req_root(args)
    req["id"] = args.sample_id
    req["confirm"] = bool(args.confirm)
    res = core.call_ok("form-sample-open", req)
    lines = ["样例订单已%s：%s → %s（%s）" % ("存在（already，幂等）" if res.get("already") else "写入 store", res.get("sample_id"), res.get("order_id"), res.get("rel_path")),
             "  sample_digest: %s · path: %s" % (res.get("sample_digest"), res.get("path")),
             "  下一步：nf order show %s --root <root>" % res.get("order_id")]
    return Outcome(result=res, human="\n".join(lines))


def cmd_sample_export(args) -> Outcome:
    req: dict[str, Any] = {"id": args.sample_id, "format": args.format, "confirm": bool(args.confirm)}
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    for k in ("out_dir", "title", "at", "by"):
        v = getattr(args, k, None)
        if v:
            req[k] = v
    res = core.call_ok("form-sample-export", req)
    lines = ["样例导出成功：%s → %s · format=%s · export_digest=%s" % (res.get("sample_id"), res.get("out_dir"), res.get("format"), res.get("export_digest")),
             "  manifest: %s · sha256=%s · expected_matches=%s" % (res.get("manifest_path"), res.get("manifest_sha256"), res.get("expected_matches"))]
    for f in res.get("files") or []:
        lines.append("    %s sha256=%s bytes=%s path=%s" % (f.get("name"), f.get("sha256"), f.get("bytes"), f.get("path")))
    lines.append("  chain: sample_digest=%s → markdown_digest=%s → output_sha256=%s" % (
        str((res.get("chain") or {}).get("sample_digest"))[:16], str((res.get("chain") or {}).get("markdown_digest"))[:16], str((res.get("chain") or {}).get("output_sha256"))[:16]))
    return Outcome(result=res, human="\n".join(lines))
