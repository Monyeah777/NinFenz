"""V7-28 实时结构提示 CLI：nf live-lint check|explain|rules|verify|resolve（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import live_lint as ll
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


def _issue_line(iss: dict) -> str:
    mark = {"error": "✗ ERROR", "warn": "⚠ WARN", "info": "ℹ INFO"}[iss["severity"]]
    rng = iss.get("range")
    loc = ""
    if rng:
        loc = "L" + str(rng["line"]) + ":" + str(rng["column"]) + "-" + str(rng["end_line"]) + ":" + str(rng["end_column"]) + " "
    line = "  " + loc + mark + " [" + iss["rule_id"] + "] " + iss["message"]
    line += "\n      pointer=" + iss["pointer"] + " · why: " + iss["why"]
    fx = iss.get("fix")
    if fx:
        if "suggestion" in fx:
            line += " · fix: 替换为「" + fx["suggestion"] + "」"
        elif "description" in fx:
            line += " · fix: " + fx["description"]
    return line


def cmd_check(args) -> Outcome:
    root = _root(args)
    report = ll.check(root, getattr(args, "doc", None))
    limit = getattr(args, "limit", 3)
    show_all = bool(getattr(args, "show_all", False))
    if limit is None or limit < 0:
        raise ll.AppError("NF-LL-001", message="--limit 必须 >= 0")
    issues = report["issues"]
    c = report["counts"]
    lines = [
        "live-lint · " + report["doc"]["path"] + " · doc_id=" + report["doc"]["id"]
        + ((" · revision=" + str(report["doc"]["revision"])) if "revision" in report["doc"] else ""),
        "错误 error=" + str(c["error"]) + " · 提醒 warn=" + str(c["warn"]) + " · 提示 info=" + str(c["info"])
        + " · can_save=" + ("true" if report["can_save"] else "false")
        + " · save_blocked_by=[" + ", ".join(report["save_blocked_by"]) + "]",
        "摘要：" + report["summary"],
    ]
    shown = issues if show_all else issues[:limit]
    for iss in shown:
        lines.append(_issue_line(iss))
    hidden = len(issues) - len(shown)
    if hidden > 0:
        lines.append("  … 还有 " + str(hidden) + " 条未展开；加 --all 查看全部（或 --limit N）")
    if show_all and issues:
        lines.append("  共 " + str(len(issues)) + " 条 issue（--all 已展开）")
    lines.append("lint id=" + report["id"] + " · digest=" + report["digest"])
    lines.append("next: nf live-lint explain <rule_id|issue_id> --result <file|-> · nf live-lint resolve <doc_ref> · nf live-lint verify --result <file>")
    return Outcome(result=report, human="\n".join(lines))


def cmd_rules(args) -> Outcome:
    res = ll.rules(_root(args))
    lines = ["规范词/结构规则集 · " + res["ruleset"]["id"] + " v" + str(res["ruleset"]["version"])
             + " · rules=" + str(res["count"]) + " · terms=" + str(len(res["terms"]))
             + " · digest=" + res["ruleset"]["digest"]]
    for r in res["rules"]:
        lines.append("  " + (("✗" if r["blocking"] else "⚠") if r["severity"] != "info" else "ℹ") + " " + r["id"]
                     + " · severity=" + r["severity"] + " · blocking=" + ("true" if r["blocking"] else "false")
                     + " · " + r["title"])
    for t in res["terms"]:
        lines.append("  term: " + t["term"] + " → " + t["preferred"] + " · " + t["why"])
    lines.append("rules_digest=" + res["rules_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_explain(args) -> Outcome:
    raw = getattr(args, "result", None)
    result_obj = ll.read_input_json(raw, what="--result") if raw is not None else None
    res = ll.explain(_root(args), getattr(args, "target", None), result=result_obj)
    r = res["rule"]
    lines = [
        ("规则说明 " if res["target_kind"] == "rule" else "问题说明 ") + r["id"] + " · " + r["title"],
        "severity=" + r["severity"] + " · blocking=" + ("true" if r["blocking"] else "false")
        + " · category=" + r["category"],
        "说明：" + r["description"],
        "为什么：" + r["why"],
    ]
    for ex in r["examples"]:
        lines.append("  例 · 反例：" + ex["bad"])
        lines.append("       正例：" + ex["good"])
    if "issue" in res:
        iss = res["issue"]
        lines.append("命中位置：" + iss["path"] + " " + iss["pointer"]
                     + ((" " + str(iss["range"])) if iss.get("range") else ""))
        lines.append("消息：" + iss["message"])
        lines.append("现场为什么：" + iss["why"])
        if iss.get("fix"):
            lines.append("现场修复：" + str(iss["fix"]))
        lines.append("doc_ref=" + iss["doc_ref"] + " （nf live-lint resolve 可定位）")
    lines.append("explain_digest=" + res["explain_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    raw = getattr(args, "result", None)
    result_obj = ll.read_input_json(raw, what="--result") if raw is not None else None
    res = ll.verify(_root(args), getattr(args, "target", None), result=result_obj)
    c = res["counts"]
    lines = ["verify 通过 ✓ · scope=" + res["scope"]["kind"]
             + ((":" + res["scope"]["target"]) if res["scope"].get("target") else "")
             + " · docs=" + str(c["docs"]) + " · errors=" + str(c["errors"])
             + " · warnings=" + str(c["warnings"]) + " · infos=" + str(c["infos"]),
             "ruleset=" + res["ruleset"]["id"] + " v" + str(res["ruleset"]["version"])
             + " · ruleset_digest=" + res["ruleset"]["digest"],
             "checks: " + ", ".join(res["checks"])]
    for r in res["reports"]:
        lines.append("  " + r["doc_id"] + " · " + r["path"] + " · errors=" + str(r["errors"])
                     + " · warnings=" + str(r["warnings"]) + " · can_save=" + ("true" if r["can_save"] else "false")
                     + " · digest=" + r["report_digest"][:16])
    if res.get("result"):
        lines.append("result: id=" + res["result"]["id"] + " · digest=" + res["result"]["digest"])
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_resolve(args) -> Outcome:
    res = ll.resolve(_root(args), getattr(args, "ref", None), pointer=getattr(args, "pointer", None))
    val = res["value"]
    if isinstance(val, str):
        desc = "text=" + json_quote(val)
    else:
        desc = "value_type=" + type(val).__name__
    lines = ["定位成功 ✓ " + res["doc_ref"],
             "path=" + res["path"] + " · pointer=" + res["pointer"] + " · digest=" + res["digest"],
             desc]
    if res.get("block"):
        b = res["block"]
        lines.append("block[" + str(b["index"]) + "] id=" + str(b.get("id")) + " · type=" + str(b.get("type")))
    lines.append("resolve_digest=" + res["resolve_digest"])
    return Outcome(result=res, human="\n".join(lines))


def json_quote(v: str) -> str:
    import json
    return json.dumps(v, ensure_ascii=False)

