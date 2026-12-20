"""V7-81 schema-gen form-html CLI：生成静态 HTML 表单（纯 Python；不含提交后端）。"""
from __future__ import annotations

from .. import schema_gen_html as sgh
from .common import Outcome


def cmd_form_html(args) -> Outcome:
    r = sgh.form_html(project=getattr(args, "project", None), source=getattr(args, "source", None),
                      out=getattr(args, "html_out", None))
    lines = [
        "schema-gen form-html: " + r["id"] + " title=" + r["title"] + " version=" + r["version"]
        + " fields_html bytes=" + str(r["html_bytes"]) + " sha256=" + r["html_sha256"],
        "  source_digest: " + r["source_digest"],
    ]
    if "out" in r:
        lines.append("  wrote: " + r["out"])
    lines.append("  (静态 HTML，无提交后端；--out FILE 落盘或 --json 取 html)")
    lines.append("result_digest: " + r["result_digest"])
    return Outcome(result=r, human="\n".join(lines))
