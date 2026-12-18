"""V6-64 adapter CLI：nf adapter list / show / add / run / test / verify / remove。

读命令（list/show/run/test/verify）只读 store；写命令（add/remove）必须显式 --confirm，
且只写 <root>/adapters/<id>/（id 白名单正则，拒绝路径穿越）。所有失败带 code/path/fix。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .. import adapter
from ..errors import AppError
from .common import Outcome


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    return Path(explicit).expanduser().resolve() if explicit else Path.cwd().resolve()


def _convert(exc: adapter.AdapterError) -> AppError:
    return AppError(exc.code, message=exc.message, fix=exc.fix, path=exc.path)


def _confirm(args, what: str):
    if not getattr(args, "confirm", False):
        raise AppError("NF-ADP-010", message="%s 是写操作，必须显式 --confirm（缺省零写）" % what,
                       fix="确认目标 root 与来源后加 --confirm --root <root> 重跑")


def _read_input(args):
    if getattr(args, "input_json", None) is not None:
        text = args.input_json
    elif getattr(args, "input", None):
        if args.input == "-":
            text = sys.stdin.read()
        else:
            p = Path(args.input)
            try:
                text = p.read_text(encoding="utf-8")
            except FileNotFoundError as exc:
                raise AppError("NF-ADP-012", message="输入文件不存在：%s" % p, fix="给存在的 JSON 输入文件路径，或 - 从 stdin 读；CSV 文本要作为 JSON 字符串传入", path="$") from exc
            except OSError as exc:
                raise AppError("NF-ADP-012", message="输入文件不可读：%s（%s）" % (p, exc), fix="确认路径与读权限", path="$") from exc
    else:
        raise AppError("NF-ADP-012", message="adapter run 需要 --input <file|-> 或 --input-json <json>", fix="例：--input-json '\"id,name,age\\n1,Ada,30\\n\"'")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise AppError("NF-ADP-012", message="输入不是合法 JSON：%s（第 %d 行第 %d 列）" % (exc.msg, exc.lineno, exc.colno), fix="输入必须是单个 JSON 值；CSV 文本请写成 JSON 字符串（带引号与 \\n 转义）", path="$") from exc


def _list_lines(body: dict) -> list[str]:
    lines = ["adapters @ %s · count=%d valid=%d invalid=%d · list_digest=%s" % (
        body["root"], body["count"], body["valid_count"], body["invalid_count"], body["list_digest"])]
    for e in body["adapters"]:
        if e["valid"]:
            lines.append("  %-20s valid  format=%-12s direction=%-6s contract=%s examples=%d digest=%s" % (
                e["id"], e["format"], e["direction"], e["contract_version"], e["examples"], e["adapter_digest"][:16]))
        else:
            err = e["error"]
            lines.append("  %-20s INVALID %s at %s: %s" % (e["id"], err["code"], err["path"], err["message"]))
            lines.append("       fix: %s" % err["fix"])
    if not body["adapters"]:
        lines.append("  (无适配器：nf adapter add --from <目录或zip> --root <root> --confirm)")
    return lines


def cmd_list(args) -> Outcome:
    try:
        body = adapter.list_packages(_root(args))
    except adapter.AdapterError as exc:
        raise _convert(exc) from exc
    return Outcome(result=body, human="\n".join(_list_lines(body)))


def cmd_show(args) -> Outcome:
    try:
        body = adapter.show_package(_root(args), args.id)
    except adapter.AdapterError as exc:
        raise _convert(exc) from exc
    a = body["adapter"]
    lines = ["adapter %s · format=%s · direction=%s · contract=%s · digest=%s · path=%s" % (
        a["id"], a["format"], a["direction"], a["contract_version"], body["adapter_digest"], body["path"]),
        "  schemas: input=%s output=%s" % (",".join(a["input_schema"].keys()), ",".join(a["output_schema"].keys())),
        "  transform: %s" % ", ".join("%s=%s" % (d, s["op"]) for d, s in a["transform"].items()),
        "  examples: %s" % ", ".join("%s(%s)" % (e["name"], e["direction"]) for e in a["examples"]),
        "  round_trip: %s" % json.dumps(a["round_trip"], ensure_ascii=False)]
    return Outcome(result=body, human="\n".join(lines))


def cmd_add(args) -> Outcome:
    _confirm(args, "nf adapter add")
    try:
        body = adapter.add_adapter(_root(args), Path(args.source))
    except adapter.AdapterError as exc:
        raise _convert(exc) from exc
    human = ("adapter add %s · added=%s already=%s · digest=%s · path=%s" % (
             body["adapter_id"], body["added"], body["already"], body["adapter_digest"], body["path"]))
    return Outcome(result=body, human=human)


def cmd_run(args) -> Outcome:
    value = _read_input(args)
    try:
        body = adapter.run_adapter(_root(args), args.id, args.direction, value)
    except adapter.AdapterError as exc:
        raise _convert(exc) from exc
    lines = ["adapter run %s [%s] ok=true · output_digest=%s · run_digest=%s" % (
        body["adapter_id"], body["direction"], body["output_digest"], body["run_digest"]),
        "  output: %s" % json.dumps(body["output"], ensure_ascii=False, sort_keys=True)]
    return Outcome(result=body, human="\n".join(lines))


def _test_lines(report: dict) -> list[str]:
    lines = ["adapter test %s · ok=%s · examples=%d round_trips=%d checks=%d passed=%d failed=%d · digest=%s" % (
        report["adapter_id"], "true" if report["ok"] else "false", report["examples_checked"], report["round_trips_checked"],
        report["checks_count"], report["passed"], report["failed"], report["report_digest"])]
    for c in report["checks"]:
        lines.append("  %s %s" % ("PASS" if c["ok"] else "FAIL", c["id"]))
    for it in report["issues"]:
        lines.append("  FAIL [%s] stage=%s example=%s path=%s reason=%s" % (
            it["check_id"], it["stage"], it["example"], it["path"], it["reason"]))
        lines.append("       fix: %s" % it["fix"])
    return lines


def cmd_test(args) -> Outcome:
    try:
        report = adapter.test_adapter(_root(args), args.id)
    except adapter.AdapterError as exc:
        raise _convert(exc) from exc
    if not report["ok"]:
        first = report["issues"][0] if report["issues"] else {}
        raise AppError("NF-ADP-009",
                       message="adapter %s 测试失败：failed=%d/%d；首错 [%s] stage=%s at %s：%s" % (
                           report["adapter_id"], report["failed"], report["checks_count"], first.get("check_id"),
                           first.get("stage"), first.get("path"), first.get("reason")),
                       fix="按 report.issues 的 check_id/example/stage/path/reason/fix 修复适配器包（%s）" % first.get("fix", ""),
                       path=first.get("path"), result=report)
    return Outcome(result=report, human="\n".join(_test_lines(report)))


def cmd_verify(args) -> Outcome:
    try:
        body = adapter.verify_package(_root(args), args.id)
    except adapter.AdapterError as exc:
        raise _convert(exc) from exc
    lines = ["adapter verify %s · ok=true · contract=%s · digest=%s · verify_digest=%s" % (
        body["adapter_id"], body["contract_version"], body["adapter_digest"], body["verify_digest"])]
    for c in body["checks"]:
        lines.append("  PASS %s: %s" % (c["id"], c["detail"]))
    return Outcome(result=body, human="\n".join(lines))


def cmd_remove(args) -> Outcome:
    _confirm(args, "nf adapter remove")
    try:
        body = adapter.remove_adapter(_root(args), args.id)
    except adapter.AdapterError as exc:
        raise _convert(exc) from exc
    return Outcome(result=body, human="adapter remove %s · removed=true · path=%s · digest=%s" % (
                   body["adapter_id"], body["path"], body["remove_digest"]))
