"""V7-82 extension-source CLI（纯 Python）：add/list/remove/scan/list-updates/diff-update/install/upgrade/rollback/show/verify。"""
from __future__ import annotations

from .. import extension_update as eu
from .common import Outcome

NL = chr(10)


def _root(args):
    return getattr(args, "root", None)


def cmd_add(args) -> Outcome:
    r = eu.add_source(_root(args), args.id, args.kind, args.path, priority=args.priority)
    s = r["source"]
    human = NL.join(["extension-source add: " + s["id"] + " kind=" + s["kind"] + " priority=" + str(s["priority"]),
                     "  path: " + s["path"], "  sources: " + str(r["count"]) + " registry_digest=" + r["registry_digest"],
                     "result_digest: " + r["result_digest"]])
    return Outcome(result=r, human=human)


def cmd_list(args) -> Outcome:
    r = eu.list_sources(_root(args))
    lines = ["extension-source list: count=" + str(r["count"]) + " registry_digest=" + r["registry_digest"]]
    for s in r["sources"]:
        lines.append("  " + s["id"] + " kind=" + s["kind"] + " priority=" + str(s.get("priority", 100)) + " path=" + s["path"])
    lines.append("result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_remove(args) -> Outcome:
    r = eu.remove_source(_root(args), args.id)
    human = NL.join(["extension-source remove: " + r["removed"], "  sources: " + str(r["count"]) + " registry_digest=" + r["registry_digest"],
                     "result_digest: " + r["result_digest"]])
    return Outcome(result=r, human=human)


def cmd_scan(args) -> Outcome:
    r = eu.scan(_root(args))
    c = r["counts"]
    lines = ["extension-source scan: sources=" + str(c["sources"]) + " ok=" + str(c["ok"]) + " invalid=" + str(c["invalid"]) + " candidates=" + str(c["candidates"])]
    for s in r["sources"]:
        line = "  " + s["id"] + " kind=" + s["kind"] + " state=" + s["state"] + " priority=" + str(s["priority"])
        if s["state"] == "ok":
            line += " index_digest=" + str(s["index_digest"]) + " candidates=" + str(len(s["candidates"]))
            for cand in s["candidates"]:
                line += NL + "    - " + cand["id"] + "@" + cand["version"] + " candidate_digest=" + cand["candidate_digest"]
        else:
            line += " reason=" + str(s["reason"]) + " detail=" + str(s.get("detail", ""))
        lines.append(line)
    lines.append("scan_digest: " + r["scan_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_list_updates(args) -> Outcome:
    r = eu.list_updates(_root(args))
    c = r["counts"]
    lines = ["extension-source list-updates: installed=" + str(c["installed"]) + " updates=" + str(c["updates"])
             + " conflicts=" + str(c["conflicts"]) + " invalid_sources=" + str(c["invalid_sources"])]
    for u in r["updates"]:
        flag = " CONFLICT" if u["conflict"] else (" selected" if u["selected"] else "")
        lines.append("  " + u["extension"] + " " + u["current_version"] + " -> " + u["available_version"]
                     + " source=" + u["source"] + " candidate_digest=" + u["candidate_digest"] + flag)
    for cf in r["conflicts"]:
        lines.append("  conflict " + cf["extension"] + ": " + cf["message"] + " -> 须 --source 指定来源")
        for cd in cf["candidates"]:
            lines.append("    - source=" + cd["source"] + " version=" + cd["version"] + " candidate_digest=" + cd["candidate_digest"] + " priority=" + str(cd["priority"]))
    for s in r["sources"]:
        if s["state"] != "ok":
            lines.append("  bad source " + s["id"] + ": reason=" + str(s["reason"]) + " " + str(s.get("detail", "")))
    lines.append("list_digest: " + r["list_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_diff(args) -> Outcome:
    r = eu.diff_update(_root(args), args.extension, source=getattr(args, "source", None), version=getattr(args, "version", None))
    lines = ["extension-source diff-update: " + r["extension"] + " " + r["from"]["version"] + " -> " + r["to"]["version"]
             + " source=" + r["source"]["id"] + " candidate_digest=" + r["candidate_digest"],
             "  plan_digest: " + r["plan_digest"] + " diff_digest: " + r["diff_digest"],
             "  permissions added: " + (", ".join(r["permissions"]["added"]) or "(none)")
             + " removed: " + (", ".join(r["permissions"]["removed"]) or "(none)")]
    for a in r["metadata"]["added"]:
        lines.append("  metadata + " + a["key"] + "=" + a["value"])
    for d in r["metadata"]["removed"]:
        lines.append("  metadata - " + d["key"] + "=" + d["value"])
    for ch in r["metadata"]["changed"]:
        lines.append("  metadata ~ " + ch["key"] + ": " + ch["from"] + " -> " + ch["to"])
    for f in r["files"]["added"]:
        lines.append("  file + " + f["path"] + " sha256=" + f["sha256"] + " bytes=" + str(f["bytes"]))
    for f in r["files"]["removed"]:
        lines.append("  file - " + f["path"] + " sha256=" + f["sha256"] + " bytes=" + str(f["bytes"]))
    for f in r["files"]["changed"]:
        lines.append("  file ~ " + f["path"] + " " + f["from"]["sha256"][:12] + "/" + str(f["from"]["bytes"])
                     + " -> " + f["to"]["sha256"][:12] + "/" + str(f["to"]["bytes"]))
    for w in r["warnings"]:
        lines.append("  warning [" + w["kind"] + "] " + w["message"])
    lines.append("result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def _upgrade_human(r: dict) -> str:
    return NL.join(["extension-source " + r["action"] + ": " + r["extension"] + " "
                    + str(r["previous_version"]) + " -> " + r["active_version"]
                    + " source=" + r["source"]["id"] + " candidate_digest=" + r["candidate_digest"],
                    "  state_digest: " + r["state_digest"] + " history_digest: " + r["history_digest"],
                    "  by=" + r["by"] + " at=" + r["at"] + " reason=" + r["reason"],
                    "result_digest: " + r["result_digest"]])


def cmd_install(args) -> Outcome:
    r = eu.install(_root(args), args.extension, getattr(args, "source", None), getattr(args, "version", None),
                   confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                   reason=getattr(args, "reason", None), at=getattr(args, "at", None),
                   expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=r, human=_upgrade_human(r))


def cmd_upgrade(args) -> Outcome:
    r = eu.upgrade(_root(args), args.extension, getattr(args, "source", None), getattr(args, "version", None),
                   confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                   reason=getattr(args, "reason", None), at=getattr(args, "at", None),
                   plan_digest=getattr(args, "plan_digest", None), expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=r, human=_upgrade_human(r))


def cmd_rollback(args) -> Outcome:
    r = eu.rollback(_root(args), args.extension, confirm=bool(getattr(args, "confirm", False)),
                    by=getattr(args, "by", None), reason=getattr(args, "reason", None), at=getattr(args, "at", None))
    rs = r["restored"]
    lines = ["extension-source rollback: " + r["extension"] + " " + r["from_version"] + " -> " + r["active_version"],
             "  restored digest=" + rs["digest"] + " candidate_digest=" + rs["candidate_digest"]
             + " files=" + str(len(rs["files"])) + " permissions=" + str(len(rs["permissions"])),
             "  state_digest: " + r["state_digest"] + " history_digest: " + r["history_digest"],
             "  by=" + r["by"] + " at=" + r["at"] + " reason=" + r["reason"],
             "result_digest: " + r["result_digest"]]
    return Outcome(result=r, human=NL.join(lines))


def cmd_show(args) -> Outcome:
    r = eu.show(_root(args), args.extension)
    active = next(v for v in r["versions"] if v["version"] == r["active_version"])
    lines = ["extension-source show: " + r["id"] + " active_version=" + r["active_version"]
             + " previous_version=" + str(r["previous_version"]) + " versions=" + str(len(r["versions"]))]
    lines.append("  active: digest=" + active["digest"] + " candidate_digest=" + active["candidate_digest"]
                 + " manifest_digest=" + active["manifest_digest"] + " source=" + active["source_id"])
    lines.append("  permissions: " + (", ".join(active["permissions"]) or "(none)"))
    for f in active["files"]:
        lines.append("  file " + f["path"] + " sha256=" + f["sha256"] + " bytes=" + str(f["bytes"]))
    for h in r["history"]:
        lines.append("  history #" + str(h["seq"]) + " " + h["action"] + " " + str(h["from_version"]) + " -> " + h["to_version"]
                     + " by=" + h["by"] + " at=" + h["at"] + " source=" + str(h["source_id"]))
    lines.append("state_digest: " + r["state_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_verify(args) -> Outcome:
    r = eu.verify(_root(args), getattr(args, "extension", None), getattr(args, "expect_digest", None))
    c = r["counts"]
    lines = ["extension-source verify: state=" + r["state"] + " verified=" + ("true" if r["verified"] else "false")
             + " sources=" + str(c["valid_sources"]) + "/" + str(c["sources"]) + " installed=" + str(c["valid_installed"]) + "/" + str(c["installed"])
             + " issues=" + str(c["issues"])]
    for i in r["issues"]:
        lines.append("  issue [" + i["kind"] + "] " + i["code"] + ": " + i["message"])
    lines.append("state_digest: " + r["state_digest"] + " result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))
