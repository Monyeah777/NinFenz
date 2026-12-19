"""V7-84 data-source CLI（纯 Python）：add/list/show/remove/refresh/read/status/verify。"""
from __future__ import annotations

import json

from .. import data_source as ds
from .common import Outcome

NL = chr(10)


def _root(args):
    return getattr(args, "root", None)


def _j(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def _issue_lines(issues: list) -> list:
    out = []
    for it in issues or []:
        out.append("  issue row=%s field=%s [%s] %s" % (
            it.get("row"), it.get("field") if it.get("field") is not None else "-", it.get("code"), it.get("message")))
    return out


def _policy_text(r: dict) -> str:
    p = r.get("policy")
    if p == "ttl":
        return "ttl(ttl_seconds=%s)" % (r.get("ttl_seconds"),)
    return str(p)


def _status_line(st: dict) -> str:
    line = ("state=" + st["state"] + " connected=" + ("true" if st["connected"] else "false")
            + " needs_refresh=" + ("true" if st["needs_refresh"] else "false"))
    if st.get("reason"):
        line += " reason=" + st["reason"]
    line += (" row_count=" + str(st.get("row_count", 0)) + " rows_digest=" + str(st.get("rows_digest"))
             + " refreshed_at=" + str(st.get("refreshed_at")) + " expires_at=" + str(st.get("expires_at")))
    return line


def cmd_add(args) -> Outcome:
    r = ds.add_source(_root(args), args.config, at=getattr(args, "at", None), by=getattr(args, "by", None))
    c = r["config"]
    lines = ["data-source add: id=" + r["id"] + " name=\"" + c["name"] + "\" slot_id=" + c["slot_id"]
             + " kind=" + c["kind"] + " policy=" + _policy_text(c["refresh"]) + " already=" + ("true" if r["already"] else "false"),
             "  locator: " + c["locator"],
             "  schema: fields=" + str(len(c["schema"]["fields"])) + " primary=" + str(c["schema"].get("primary"))
             + " types=" + ",".join(f["name"] + ":" + f["type"] for f in c["schema"]["fields"]),
             "  created_at=" + c["created_at"] + " created_by=" + c["created_by"],
             "  config_path: " + r["config_path"] + " config_digest=" + r["config_digest"],
             "result_digest: " + r["result_digest"]]
    if c.get("credential_ref"):
        lines.insert(3, "  credential_ref: " + c["credential_ref"] + "（仅引用名，不存值）")
    return Outcome(result=r, human=NL.join(lines))


def cmd_list(args) -> Outcome:
    r = ds.list_sources(_root(args))
    lines = ["data-source list: count=" + str(r["count"]) + " invalid=" + str(r["invalid_count"])]
    for s in r["sources"]:
        lines.append("  " + s["id"] + " \"" + s["name"] + "\" slot_id=" + s["slot_id"] + " kind=" + s["kind"]
                     + " policy=" + _policy_text(s) + " state=" + s["state"]
                     + " connected=" + ("true" if s["connected"] else "false")
                     + " rows=" + str(s["row_count"]) + ((" reason=" + s["reason"]) if s.get("reason") else ""))
    for bad in r["invalid"]:
        lines.append("  invalid " + bad["file"] + " [" + bad["code"] + "]: " + bad["message"])
    lines.append("list_digest: " + r["list_digest"] + " result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_show(args) -> Outcome:
    r = ds.show_source(_root(args), args.source_id)
    c = r["config"]
    st = r["status"]
    lines = ["data-source show: " + c["id"] + " name=\"" + c["name"] + "\" slot_id=" + c["slot_id"]
             + " kind=" + c["kind"] + " locator=" + c["locator"] + " policy=" + _policy_text(c["refresh"])
             + " config_digest=" + c["config_digest"],
             "  schema: fields=" + str(len(c["schema"]["fields"])) + " primary=" + str(c["schema"].get("primary"))
             + " types=" + ",".join(f["name"] + ":" + f["type"] for f in c["schema"]["fields"]),
             "  refresh: " + _policy_text(c),
             "  credential_ref: " + str(c.get("credential_ref") or "(none)") + "（仅引用名，不存值）",
             "  status: " + _status_line(st)]
    if st.get("issues"):
        lines.extend(_issue_lines(st["issues"]))
    lines.append("result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_remove(args) -> Outcome:
    r = ds.remove_source(_root(args), args.source_id)
    lines = ["data-source remove: id=" + r["id"] + " removed_config=" + ("true" if r["removed_config"] else "false")
             + " removed_cache=" + ("true" if r["removed_cache"] else "false"),
             "result_digest: " + r["result_digest"]]
    return Outcome(result=r, human=NL.join(lines))


def cmd_refresh(args) -> Outcome:
    r = ds.refresh_source(_root(args), args.source_id, at=getattr(args, "at", None))
    lines = ["data-source refresh: " + r["source_id"] + " state=" + r["state"] + " connected=" + ("true" if r["connected"] else "false")
             + " row_count=" + str(r["row_count"]) + " rows_digest=" + r["rows_digest"],
             "  policy=" + _policy_text(r) + " refreshed_at=" + r["refreshed_at"] + " expires_at=" + str(r["expires_at"])
             + " rows_seen=" + str(r["rows_seen"]) + " issues=" + str(r["issue_count"]),
             "  source_sha256=" + str(r["source_sha256"]) + " source_bytes=" + str(r["source_bytes"]),
             "  cache: " + r["cache_path"] + " cache_digest=" + r["cache_digest"]]
    if r.get("reason"):
        lines.append("  reason: " + r["reason"])
    lines.extend(_issue_lines(r["issues"]))
    lines.append("result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_read(args) -> Outcome:
    r = ds.read_source(_root(args), args.source_id, at=getattr(args, "at", None))
    lines = ["data-source read: " + r["source_id"] + " state=connected row_count=" + str(r["row_count"])
             + " rows_digest=" + r["rows_digest"],
             "  policy=" + _policy_text(r) + " refreshed_at=" + r["refreshed_at"] + " expires_at=" + str(r["expires_at"]),
             "  fields: " + ",".join(f["name"] + ":" + f["type"] for f in r["fields"]) + " primary=" + str(r.get("primary"))]
    for i, row in enumerate(r["rows"]):
        lines.append("  row " + str(i + 1) + ": " + _j(row))
    lines.append("result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_status(args) -> Outcome:
    r = ds.status_source(_root(args), args.source_id, at=getattr(args, "at", None))
    lines = ["data-source status: " + r["source_id"] + " name=\"" + r["name"] + "\" kind=" + r["kind"]
             + " policy=" + _policy_text(r) + " " + _status_line(r),
             "  config_digest=" + r["config_digest"] + " cache_digest=" + str(r["cache_digest"])
             + " evaluated_at=" + r["evaluated_at"],
             "  credential_ref=" + str(r.get("credential_ref") or "(none)")]
    if r.get("issues"):
        lines.extend(_issue_lines(r["issues"]))
    lines.append("result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))


def cmd_verify(args) -> Outcome:
    r = ds.verify_sources(_root(args), getattr(args, "source_id", None),
                          expect_digest=getattr(args, "expect_digest", None), at=getattr(args, "at", None))
    c = r["counts"]
    lines = ["data-source verify: state=" + r["state"] + " verified=" + ("true" if r["verified"] else "false")
             + " configs=" + str(c["valid_configs"]) + "/" + str(c["configs"])
             + " caches=" + str(c["valid_caches"]) + "/" + str(c["caches"])
             + " current=" + str(c["current"]) + " stale=" + str(c["stale"]) + " invalid=" + str(c["invalid"])
             + " issues=" + str(r["issue_count"])]
    for s in r["sources"]:
        lines.append("  source " + str(s["id"]) + " state=" + s["state"]
                     + " connected=" + ("true" if s["connected"] else "false")
                     + ((" reason=" + s["reason"]) if s.get("reason") else ""))
    for i in r["issues"]:
        lines.append("  issue [" + i["kind"] + "] " + i["code"] + " (" + str(i["target"]) + "): " + i["message"])
    lines.append("state_digest: " + r["state_digest"] + " result_digest: " + r["result_digest"])
    return Outcome(result=r, human=NL.join(lines))

