"""V7-81 schema-gen CLI：nf schema-gen init|generate|check|verify|show|validate（纯 Python）。"""
from __future__ import annotations

import sys
from pathlib import Path

from .. import schema_gen as sg
from ..errors import AppError
from .common import Outcome

NL = chr(10)


def _paths(args):
    return (getattr(args, "project", None), getattr(args, "source", None), getattr(args, "out", None))


def _render_generate(r: dict) -> str:
    s = r["source"]
    lines = [
        "schema-gen generate: " + s["id"] + " version=" + s["version"] + " fields=" + str(s["field_count"])
        + " dry_run=" + ("true" if r["dry_run"] else "false") + " changed=" + ("true" if r["changed"] else "false")
        + " already=" + ("true" if r["already"] else "false"),
        "  source: " + s["path"] + " sha256=" + s["sha256"] + " digest=" + s["digest"],
    ]
    for a in r["artifacts"]:
        lines.append("  artifact " + a["kind"] + " " + a["path"] + " status=" + a["status"]
                     + " bytes=" + str(a["bytes"]) + " sha256=" + a["sha256"])
    lines.append("  manifest: " + r["manifest"]["path"] + " manifest_digest=" + r["manifest"]["manifest_digest"])
    lines.append("  written: " + (", ".join(r["written"]) if r["written"] else "(none)"))
    lines.append("result_digest: " + r["result_digest"])
    return NL.join(lines)


def _render_init(r: dict) -> str:
    lines = [
        "schema-gen init: " + r["id"] + " title=" + r["title"] + " version=" + r["version"],
        "  wrote: " + r["source_path"] + " sha256=" + r["source_sha256"],
        "  next: nf schema-gen generate --write --project " + r["project_dir"],
        "result_digest: " + r["result_digest"],
    ]
    return NL.join(lines)


def _render_report(r: dict) -> str:
    name = "verify" if r["schema"] == "nf-schema-gen-verify/1" else "check"
    sm = r["summary"]
    lines = [
        "schema-gen " + name + ": state=" + r["state"] + " verified=" + ("true" if r["verified"] else "false")
        + " current=" + str(sm["current"]) + "/" + str(sm["artifacts"]) + " drift=" + str(sm["drift"])
        + " missing=" + str(sm["missing"]) + " extra=" + str(sm["extra"]) + " issues=" + str(sm["issues"]),
        "  source: " + r["source"]["path"] + " sha256=" + r["source"]["sha256"] + " digest=" + r["source"]["digest"],
        "  manifest: status=" + r["manifest"]["status"] + " digest=" + str(r["manifest"]["manifest_digest"]),
    ]
    for a in r["artifacts"]:
        lines.append("  artifact " + a["kind"] + " " + a["path"] + " status=" + a["status"]
                     + " expected=" + a["expected_sha256"] + " actual=" + str(a["actual_sha256"]))
    if r["issues"]:
        lines.append("  issues:")
        for i in r["issues"]:
            extra = " line=" + str(i["line"]) if "line" in i else ""
            lines.append("    - [" + i["kind"] + "] " + i["code"] + " artifact=" + i["artifact"]
                         + " path=" + i["path"] + " mismatch=" + i["mismatch"] + extra + ": " + i["message"])
    lines.append("result_digest: " + r["result_digest"])
    return NL.join(lines)


def _render_show(r: dict) -> str:
    lines = [
        "schema-gen show: " + r["id"] + " title=" + r["title"] + " version=" + r["version"]
        + " state=" + r["state"] + " fields=" + str(len(r["fields"])),
        "  source_digest: " + r["source"]["digest"],
    ]
    for f in r["fields"]:
        req = "required" if f["required"] else "optional"
        opts = ""
        if f["options"]:
            opts = " options=" + ",".join(str(o["value"]) + ":" + o["label"] for o in f["options"])
        lines.append("  " + str(f["order"]) + ". " + f["name"] + " [" + f["type"] + " " + req + "] label=" + f["label"]
                     + " widget=" + f["widget"] + " section=" + f["section"] + opts)
    lines.append("  generated: present=" + ("true" if r["generated"]["present"] else "false")
                 + " artifact_status=" + str(r["generated"]["artifact_status"]))
    if r["issues"]:
        for i in r["issues"]:
            lines.append("  issue [" + i["kind"] + "] " + i["code"] + " artifact=" + i["artifact"] + " mismatch=" + i["mismatch"])
    lines.append("show_digest: " + r["show_digest"])
    return NL.join(lines)


def _render_validate(r: dict) -> str:
    lines = [
        "schema-gen validate: valid=" + ("true" if r["valid"] else "false") + " errors=" + str(r["error_count"])
        + " data_sha256=" + r["data_sha256"],
    ]
    for e in r["errors"]:
        lines.append("  - " + e["keyword"] + " @ " + (e["path"] or "/") + ": " + e["message"])
    lines.append("result_digest: " + r["result_digest"])
    return NL.join(lines)


def cmd_init(args) -> Outcome:
    r = sg.init_project(getattr(args, "name"), project=getattr(args, "project", None), title=getattr(args, "title", None))
    return Outcome(result=r, human=_render_init(r))


def cmd_generate(args) -> Outcome:
    project, source, out = _paths(args)
    r = sg.generate(project=project, source=source, out=out, write=bool(getattr(args, "write", False)))
    return Outcome(result=r, human=_render_generate(r))


def cmd_check(args) -> Outcome:
    project, source, out = _paths(args)
    r = sg.check(project=project, source=source, out=out, expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=r, human=_render_report(r))


def cmd_verify(args) -> Outcome:
    project, source, out = _paths(args)
    r = sg.verify(project=project, source=source, out=out, expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=r, human=_render_report(r))


def cmd_show(args) -> Outcome:
    project, source, out = _paths(args)
    r = sg.show(project=project, source=source, out=out)
    return Outcome(result=r, human=_render_show(r))


def cmd_validate(args) -> Outcome:
    project, source, _out = _paths(args)
    data_path = getattr(args, "data")
    if data_path == "-":
        data = sys.stdin.buffer.read()
        name = "<stdin>"
    else:
        p = Path(data_path)
        if not p.is_file():
            raise AppError("NF-SCG-002", message="待校验数据文件不存在: %s" % p, path=str(p),
                           fix="用 --data FILE 提供待校验的 JSON 对象文件（或 --data - 从 stdin 读取）")
        data = p.read_bytes()
        name = str(p)
    r = sg.validate_data(project=project, source=source, data=data, data_name=name)
    return Outcome(result=r, human=_render_validate(r))

