"""V7-37 交付规格包 CLI：nf delivery-spec add|update|list|show|generate|outputs|check|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import delivery_spec as dsp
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


def _j(v) -> str:
    import json
    return json.dumps(v, ensure_ascii=False)


def _issue_lines(issues: list[dict], indent: str = "    ") -> list[str]:
    out = []
    for it in issues:
        out.append(indent + "! " + it["rule_id"] + " @ " + it["path"] + " · actual=" + _j(it["actual"])
                   + " · limit=" + _j(it["limit"]) + " · " + it["message"])
    return out


def cmd_add(args) -> Outcome:
    res = dsp.add(_root(args), getattr(args, "file", None), confirm=bool(getattr(args, "confirm", False)))
    spec = res["spec"]
    human = ("delivery-spec add ✓ · " + res["id"] + " v" + str(res["version"]) + " [" + spec["form"] + "] · "
             + spec["name"] + " · rules=" + str(len(spec["rules"])) + " · 已写 " + res["path"]
             + " · spec_digest=" + res["spec_digest"])
    return Outcome(result=res, human=human)


def cmd_update(args) -> Outcome:
    res = dsp.update(_root(args), getattr(args, "spec", None), getattr(args, "file", None),
                     confirm=bool(getattr(args, "confirm", False)))
    spec = res["spec"]
    human = ("delivery-spec update ✓ · " + res["id"] + " v" + str(res["previous_version"]) + " → v"
             + str(res["version"]) + " [" + spec["form"] + "] · " + spec["name"] + " · rules="
             + str(len(spec["rules"])) + " · 已写 " + res["path"] + "（旧版本与旧输出保留） · spec_digest="
             + res["spec_digest"])
    return Outcome(result=res, human=human)


def cmd_list(args) -> Outcome:
    res = dsp.list_specs(_root(args))
    c = res["counts"]
    lines = ["delivery-spec list · specs=" + str(c["specs"]) + " · versions=" + str(c["versions"])
             + " · sources=" + str(c["sources"]) + " · invalid=" + str(c["invalid"])]
    for s in res["specs"]:
        lines.append("  spec " + s["id"] + " v" + str(s["version"]) + " [" + s["form"] + "] · " + s["name"]
                     + " · rules=" + str(s["rules_count"]) + (" · latest" if s["latest"] else " · superseded")
                     + " · digest=" + s["spec_digest"][:16] + "…")
    for s in res["sources"]:
        lines.append("  source " + s["id"] + " · " + s["title"] + " · fields=" + str(s["fields_count"])
                     + " · digest=" + s["source_digest"][:16] + "…")
    for iv in res["invalid"]:
        lines.append("  invalid " + iv["path"] + " · " + iv["code"] + " · " + iv["message"][:120])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = dsp.show_spec(_root(args), getattr(args, "spec", None), getattr(args, "version", None))
    spec = res["spec"]
    lines = ["delivery-spec show · " + res["id"] + " v" + str(res["version"]) + " [" + spec["form"] + "] · "
             + spec["name"] + (" · latest" if res["is_latest"] else " · superseded (latest=" + str(res["latest_version"]) + ")")
             + " · versions=" + ",".join(str(v) for v in res["versions"]),
             "spec_digest=" + spec["spec_digest"]]
    for r in spec["rules"]:
        extra = ""
        if r["kind"] == "card_size":
            extra = " " + str(r["width"]) + "x" + str(r["height"])
        elif r["kind"] == "required_field":
            extra = " field=" + r["field"]
        else:
            extra = " field=" + r["field"] + " limit=" + str(r["limit"])
        lines.append("  rule " + r["rule_id"] + " · " + r["kind"] + extra + " · " + r["message"])
    lines.append("path=" + res["path"])
    lines.append("show_digest=" + res["show_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_generate(args) -> Outcome:
    res = dsp.generate(_root(args), getattr(args, "spec", None), getattr(args, "source", None),
                       confirm=bool(getattr(args, "confirm", False)))
    out = res["output"]
    lines = ["delivery-spec generate ✓ · " + res["output_id"] + " · " + out["spec_id"] + "@v"
             + str(out["spec_version"]) + " × " + out["source"]["id"] + " → " + out["status"]
             + " · issues=" + str(len(out["issues"]))
             + (" · idempotent（已存在且等价，未写）" if res["idempotent"] else " · 已写 " + res["path"])
             + " · output_digest=" + out["output_digest"]]
    lines += _issue_lines(out["issues"])
    lines.append("result_digest=" + res["result_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_outputs(args) -> Outcome:
    res = dsp.outputs(_root(args), getattr(args, "source", None))
    c = res["counts"]
    src = res["source"]
    lines = ["delivery-spec outputs · source=" + str(res["source_id"] or "ALL")
             + ((" · state=" + src["state"]) if src else "")
             + " · outputs=" + str(c["outputs"]) + " (current=" + str(c["current"]) + ",stale=" + str(c["stale"])
             + ",compliant=" + str(c["compliant"]) + ",violated=" + str(c["violated"]) + ") · specs=" + str(c["specs"])]
    for e in res["outputs"]:
        lines.append("  [" + e["status"] + "] " + e["output_id"] + " · spec=" + e["spec_id"] + "@v"
                     + str(e["spec_version"]) + " · " + e["form"] + " · state=" + e["state"]
                     + ((" stale_reasons=" + ",".join(e["stale_reasons"])) if e["stale_reasons"] else "")
                     + " · digest=" + e["output_digest"][:16] + "…")
        lines += _issue_lines(e["issues"], "      ")
    for s in res["specs"]:
        lines.append("  spec " + s["spec_id"] + " v" + str(s["spec_version"]) + " [" + s["form"] + "] · "
                     + str(s["name"]) + " · resolved=" + str(s["resolved"]).lower() + " · latest="
                     + str(s["latest_version"]) + " · outputs=" + ",".join(s["output_ids"]))
    lines.append("outputs_digest=" + res["outputs_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_check(args) -> Outcome:
    res = dsp.check(_root(args), getattr(args, "target", None), getattr(args, "source", None))
    lines = ["delivery-spec check ✓ · " + ("live preview " if res["mode"] == "live" else "output ")
             + res["output_id"] + " · " + res["status"] + " · state=" + res["state"]
             + " · issues=" + str(len(res["issues"])) + " · output_digest=" + res["output"]["output_digest"]]
    lines += _issue_lines(res["issues"])
    lines.append("check_digest=" + res["check_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = dsp.verify(_root(args), getattr(args, "output", None))
    c = res["counts"]
    lines = ["delivery-spec verify ✓ · scope=" + res["scope"]["kind"]
             + ((":" + str(res["scope"]["output_id"])) if res["scope"].get("output_id") else "")
             + " · sources=" + str(c["sources"]) + " · spec_ids=" + str(c["spec_ids"]) + " · spec_versions="
             + str(c["spec_versions"]) + " · outputs=" + str(c["outputs"]) + " · compliant=" + str(c["compliant"])
             + " · violated=" + str(c["violated"]) + " · stale=" + str(c["stale"]) + " · invalid=0"]
    for it in res["items"]:
        lines.append("  " + it["kind"] + " " + it["id"] + ((" v" + str(it["version"])) if it["version"] is not None else "")
                     + " · state=" + it["state"] + " · digest=" + it["digest"][:16] + "…")
    lines.append("checks: " + ", ".join(res["checks"]))
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))
