"""V7-85 domain-scaffold CLI（纯 Python）：templates/show-template/diff-template/new/validate/test/upgrade/dev-link/unlink/links/verify。"""
from __future__ import annotations

import json

from .. import domain_scaffold as dsc
from .common import Outcome

NL = chr(10)


def _j(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def _tpl(args):
    return getattr(args, "templates", None)


def _root(args):
    return getattr(args, "root", None)


def cmd_templates(args) -> Outcome:
    r = dsc.list_templates(_tpl(args))
    lines = ["domain-scaffold templates: names=" + str(r["count"]) + " versions=" + str(r["version_count"])]
    for g in r["templates"]:
        lines.append("  " + g["name"] + " latest=" + g["latest_version"] + " versions=" + str(g["version_count"]))
        for v in g["versions"]:
            lines.append("    " + g["name"] + "@" + v["version"] + " digest=" + v["digest"]
                         + (" [latest]" if v["latest"] else "") + " files=" + str(v["file_count"])
                         + " — " + v["change_summary"])
    lines.append("list_digest: " + r["list_digest"] + " result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_show_template(args) -> Outcome:
    r = dsc.show_template(args.template, _tpl(args))
    t = r["template"]
    lines = ["domain-scaffold show-template: " + t["name"] + "@" + t["version"] + " digest=" + t["template_digest"],
             "  description: " + t["description"],
             "  available_versions: " + ", ".join(r["available_versions"]) + " (latest=" + r["latest_version"] + ")",
             "  managed_paths: " + ", ".join(t["managed_paths"])]
    for f in t["files"]:
        lines.append("  file " + f["path"] + " role=" + f["role"] + " sha256=" + f["sha256"] + " bytes=" + str(f["bytes"]))
    lines.append("result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_diff_template(args) -> Outcome:
    r = dsc.diff_templates(args.name, args.version_a, args.version_b, _tpl(args))
    c = r["changes"]
    lines = ["domain-scaffold diff-template: " + r["template"] + " " + r["from"]["version"] + " → " + r["to"]["version"]
             + " identical=" + ("true" if r["identical"] else "false"),
             "  changed=" + str(r["counts"]["changed"]) + " added=" + str(r["counts"]["added"])
             + " removed=" + str(r["counts"]["removed"]) + " unchanged=" + str(r["counts"]["unchanged"])]
    for x in c["changed"]:
        lines.append("  ~ " + x["path"] + " " + x["old_sha256"][:12] + " → " + x["new_sha256"][:12])
    for x in c["added"]:
        lines.append("  + " + x["path"] + " " + x["new_sha256"][:12])
    for x in c["removed"]:
        lines.append("  - " + x["path"] + " " + x["old_sha256"][:12])
    lines.append("diff_digest: " + r["diff_digest"] + " result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_new(args) -> Outcome:
    r = dsc.new_package(args.name, args.template, args.out, _tpl(args))
    lines = ["domain-scaffold new: " + r["name"] + " (id=" + r["id"] + ", version=" + r["version"] + ") → " + r["out"],
             "  template pin: " + r["template_ref"]["name"] + "@" + r["template_ref"]["version"] + " digest=" + r["template_ref"]["digest"],
             "  package_digest: " + r["package_digest"] + " validation=" + r["validation"]["state"]]
    for f in r["files"]:
        lines.append("  + " + f["path"] + " " + f["sha256"][:12] + " (" + f["role"] + ", " + str(f["bytes"]) + " bytes)")
    lines.append("  + manifest.json")
    lines.append("result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def _validate_lines(r: dict) -> list:
    p = r.get("package") or {}
    head = "domain-scaffold validate: state=" + r["state"] + " current=" + ("true" if r["current"] else "false")
    if p:
        head += " name=" + p["name"] + " package_digest=" + p["package_digest"]
    lines = [head]
    t = r.get("template")
    if t:
        lines.append("  template: " + str(t.get("name")) + "@" + str(t.get("version")) + " pin=" + str(t.get("digest"))
                     + " source=" + str(t.get("actual_digest")))
    for it in r["issues"]:
        lines.append("  [" + it["kind"] + "/" + it["code"] + "] " + it["message"] + ((" @ " + it["path"]) if it.get("path") else ""))
    lines.append("result_digest: " + r["result_digest"])
    return lines


def cmd_validate(args) -> Outcome:
    r = dsc.validate_package(args.package_dir, _tpl(args))
    return Outcome(result=r, human=NL.join(_validate_lines(r)))


def cmd_test(args) -> Outcome:
    r = dsc.test_package(args.package_dir, _tpl(args))
    lines = ["domain-scaffold test: " + r["state"] + " passed=" + str(r["passed_count"]) + "/" + str(len(r["tests"]))
             + " package=" + str(r["package"]["name"]) + " package_digest=" + str(r["package"]["package_digest"])]
    for t in r["tests"]:
        lines.append("  " + ("PASS " if t["ok"] else "FAIL ") + t["path"] + " returncode=" + str(t.get("returncode"))
                     + ((" contract_digest=" + t["contract_digest"]) if t.get("contract_digest") else "")
                     + ((" error=" + str(t.get("error"))[:160]) if t.get("error") else ""))
    lines.append("result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_upgrade(args) -> Outcome:
    r = dsc.upgrade_package(args.package_dir, args.to_template, confirm=bool(args.confirm),
                            dry_run=bool(args.dry_run), templates_dir=_tpl(args))
    ch = r["changes"]
    lines = ["domain-scaffold upgrade [" + r["mode"] + "]: " + r["package_dir"]
             + " template " + r["from"]["version"] + " → " + r["to"]["version"]
             + " already_current=" + ("true" if r["already_current"] else "false")
             + " applied=" + ("true" if r["applied"] else "false")]
    lines.append("  counts: changed=" + str(r["counts"]["changed"]) + " added=" + str(r["counts"]["added"])
                 + " removed=" + str(r["counts"]["removed"]) + " unchanged=" + str(r["counts"]["unchanged"])
                 + " conflicts=" + str(r["counts"]["conflicts"]) + " authored=" + str(r["counts"]["authored"]))
    for x in ch["changed"]:
        lines.append("  ~ " + x["path"] + " " + x["old_sha256"][:12] + " → " + x["new_sha256"][:12])
    for x in ch["added"]:
        lines.append("  + " + x["path"] + " " + x["new_sha256"][:12])
    for x in ch["removed"]:
        lines.append("  - " + x["path"] + " " + x["old_sha256"][:12])
    for p in r["authored_preserved"]:
        lines.append("  = preserved authored: " + p)
    for c in r["conflicts"]:
        lines.append("  ! conflict " + c["code"] + ": " + c["path"] + " — " + c["message"])
    if r["applied"]:
        lines.append("  written: " + (", ".join(r["written"]) or "-"))
        lines.append("  removed: " + (", ".join(r["removed"]) or "-"))
        lines.append("  state_after=" + r["state_after"])
    elif r["dry_run"]:
        lines.append("  dry-run: 未写任何文件；加 --confirm 应用")
    lines.append("plan_digest: " + r["plan_digest"] + " result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_dev_link(args) -> Outcome:
    r = dsc.dev_link(args.package_dir, _root(args), _tpl(args))
    e = r["link"]
    lines = ["domain-scaffold dev-link: " + e["name"] + " → " + e["path"] + " (root=" + r["root"] + ")"
             + " already=" + ("true" if r["already"] else "false"),
             "  package_id=" + e["package_id"] + " version=" + e["package_version"] + " digest=" + e["package_digest"],
             "  registry: " + r["registry_path"] + " links=" + str(r["link_count"]) + " registry_digest=" + r["registry_digest"],
             "  global_env_modified=false result_digest: " + r["result_digest"]]
    return Outcome(result=r, human=NL.join(lines))


def cmd_unlink(args) -> Outcome:
    r = dsc.unlink(args.name, _root(args))
    lines = ["domain-scaffold unlink: " + r["name"] + " removed → " + r["removed"]["path"]
             + " (package files untouched; remaining links=" + str(r["remaining"]) + ")",
             "  registry: " + r["registry_path"] + " registry_digest=" + r["registry_digest"],
             "result_digest: " + r["result_digest"]]
    return Outcome(result=r, human=NL.join(lines))


def cmd_links(args) -> Outcome:
    r = dsc.list_links(_root(args), _tpl(args))
    lines = ["domain-scaffold links: count=" + str(r["count"]) + " current=" + str(r["current_count"])
             + " stale=" + str(r["stale_count"]) + " registry=" + str(r["registry_path"])]
    for it in r["links"]:
        lines.append("  " + it["name"] + " → " + it["target"] + " state=" + it["state"]
                     + ((" reason=" + str(it["reason"])) if it.get("reason") else "")
                     + " digest=" + it["package_digest"])
        if it.get("hint"):
            lines.append("    hint: " + it["hint"])
    lines.append("list_digest: " + r["list_digest"] + " result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_verify(args) -> Outcome:
    r = dsc.verify_links(_root(args), _tpl(args))
    lines = ["domain-scaffold verify: state=" + r["state"] + " links=" + str(r["counts"]["links"])
             + " current=" + str(r["counts"]["current"]) + " stale=" + str(r["counts"]["stale"]),
             "  registry_present=" + ("true" if r["registry_present"] else "false") + " state_digest=" + r["state_digest"]]
    for it in r["links"]:
        lines.append("  " + it["name"] + " state=" + it["state"] + ((" reason=" + str(it["reason"])) if it.get("reason") else ""))
        if it.get("hint"):
            lines.append("    hint: " + it["hint"])
    lines.append("result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))
