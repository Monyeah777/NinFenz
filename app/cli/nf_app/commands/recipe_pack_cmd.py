"""V7-79 recipe-pack CLI：nf recipe-pack install|list|show|search|run|uninstall|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import recipe_pack as rp
from .common import Outcome

NL = chr(10)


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


def _b(flag) -> str:
    return "true" if flag else "false"


def _render_install(r: dict) -> str:
    lines = [
        "recipe-pack install: " + r["pack"] + "@" + r["version"] + " changed=" + _b(r["changed"])
        + " already=" + _b(r["already"]) + " written=" + _b(r["written"]),
        "  new_packs: " + (", ".join(p["id"] + "@" + p["version"] + "(" + p["role"] + ")" for p in r["new_packs"]) or "(none)"),
        "  already_installed: " + (", ".join(p["id"] + "@" + p["version"] for p in r["already_installed"]) or "(none)"),
        "  items added=" + str(len(r["items"]["added"])) + " shared=" + str(len(r["items"]["shared"]))
        + " installed_total=" + str(r["installed_total"]) + " items_total=" + str(r["items_total"])
        + " history_count=" + str(r["history_count"]),
        "state_digest: " + r["state_digest"],
        "result_digest: " + r["result_digest"],
    ]
    return NL.join(lines)


def _render_list(r: dict) -> str:
    lines = ["recipe-pack list: packs=" + str(r["count"]) + " items=" + str(r["item_count"])]
    for p in r["packs"]:
        lines.append("  pack " + p["id"] + "@" + p["version"] + " name=" + p["name"] + " items=" + str(p["item_count"])
                     + " pack_digest=" + p["pack_digest"])
        if p["dependencies"]:
            lines.append("    dependencies: " + ", ".join(d["pack"] + " " + d["range"] for d in p["dependencies"]))
    for it in r["items"]:
        lines.append("  item " + it["id"] + " [" + it["kind"] + "] " + it["name"] + "@" + it["version"]
                     + " digest=" + it["digest"] + " providers=" + ", ".join(p["pack"] + "@" + p["version"] for p in it["providers"]))
    lines.append("state_digest: " + str(r["state_digest"]))
    lines.append("result_digest: " + r["result_digest"])
    return NL.join(lines)


def _render_show(r: dict) -> str:
    if r["target_kind"] == "pack":
        p = r["pack"]
        lines = ["recipe-pack show pack: " + p["id"] + "@" + p["version"] + " name=" + p["name"] + " pack_digest=" + p["pack_digest"],
                 "  installed_at=" + p["installed_at"] + " by=" + p["by"] + " source=" + p["source"],
                 "  dependencies: " + (", ".join(d["pack"] + " " + d["range"] for d in p["dependencies"]) or "(none)")]
        for it in r["items"]:
            lines.append("  item " + it["id"] + " [" + it["kind"] + "] " + it["name"] + "@" + it["version"] + " digest=" + it["digest"]
                         + " providers=" + ", ".join(x["pack"] + "@" + x["version"] for x in it["providers"]))
    else:
        it = r["item"]
        lines = ["recipe-pack show item: " + it["id"] + " [" + it["kind"] + "] " + it["name"] + "@" + it["version"] + " digest=" + it["digest"],
                 "  providers: " + ", ".join(p["pack"] + "@" + p["version"] for p in it["providers"]),
                 "  requires: " + (", ".join(it["requires"]) or "(none)"),
                 "  payload: " + rp.canonical_bytes(it["payload"]).decode("utf-8")]
    lines.append("state_digest: " + str(r["state_digest"]))
    lines.append("result_digest: " + r["result_digest"])
    return NL.join(lines)


def _render_search(r: dict) -> str:
    lines = ["recipe-pack search: query=" + r["query"] + " kind=" + str(r["kind"] or "(any)") + " count=" + str(r["count"])]
    for m in r["matches"]:
        it = m["item"]
        lines.append("  " + it["id"] + " [" + it["kind"] + "] " + it["name"] + "@" + it["version"] + " matched=" + ",".join(m["matched_fields"])
                     + " providers=" + ", ".join(p["pack"] + "@" + p["version"] for p in it["providers"]))
    lines.append("state_digest: " + str(r["state_digest"]))
    lines.append("result_digest: " + r["result_digest"])
    return NL.join(lines)


def _render_run(r: dict) -> str:
    lines = ["recipe-pack run: " + r["item"]["id"] + " [" + r["item"]["kind"] + "] mode=" + r["mode"] + " status=" + r["status"]
             + " dry_run=" + _b(r["dry_run"]) + " real_ai=" + _b(r["real_ai"]) + " real_conversion=" + _b(r["real_conversion"]),
             "  summary: " + r["summary"]]
    if "passed" in r:
        lines.append("  passed: " + _b(r["passed"]))
    lines.append("  providers: " + ", ".join(p["pack"] + "@" + p["version"] for p in r["providers"]))
    lines.append("result_digest: " + r["result_digest"])
    return NL.join(lines)


def _render_uninstall(r: dict) -> str:
    lines = ["recipe-pack uninstall: " + r["pack"] + "@" + r["version"] + " changed=" + _b(r["changed"]) + " written=" + _b(r["written"]),
             "  removed_items: " + (", ".join(r["removed_items"]) or "(none)"),
             "  retained_shared_items: " + (", ".join(x["item"] + " -> " + ",".join(p["pack"] for p in x["remaining_providers"]) for x in r["retained_shared_items"]) or "(none)"),
             "  remaining_packs: " + (", ".join(r["remaining_packs"]) or "(none)"),
             "state_digest: " + r["state_digest"],
             "result_digest: " + r["result_digest"]]
    return NL.join(lines)


def _render_verify(r: dict) -> str:
    c = r["counts"]
    lines = ["recipe-pack verify: state=" + r["state"] + " verified=" + _b(r["verified"]) + " scope=" + r["scope"],
             "  counts: packs=" + str(c["packs"]) + " items=" + str(c["items"]) + " history=" + str(c["history"])
             + " issues=" + str(c["issues"]) + " invalid=" + str(c["invalid"]) + " stale=" + str(c["stale"]),
             "  state_digest: " + str(r["state_digest"])]
    for i in r["issues"]:
        lines.append("    - [" + i["kind"] + "] " + i["code"] + ": " + i["message"] + " (" + i["path"] + ")")
    lines.append("result_digest: " + r["result_digest"])
    return NL.join(lines)


def cmd_install(args) -> Outcome:
    rec = rp.install(_root(args), getattr(args, "pack"), getattr(args, "source"), version=getattr(args, "version", None),
                     at=getattr(args, "at", None), by=getattr(args, "by", None))
    return Outcome(result=rec, human=_render_install(rec))


def cmd_list(args) -> Outcome:
    rec = rp.list_packs(_root(args), pack=getattr(args, "pack", None), kind=getattr(args, "kind", None))
    return Outcome(result=rec, human=_render_list(rec))


def cmd_show(args) -> Outcome:
    rec = rp.show(_root(args), getattr(args, "target"))
    return Outcome(result=rec, human=_render_show(rec))


def cmd_search(args) -> Outcome:
    rec = rp.search(_root(args), getattr(args, "query"), kind=getattr(args, "kind", None))
    return Outcome(result=rec, human=_render_search(rec))


def cmd_run(args) -> Outcome:
    rec = rp.run(_root(args), getattr(args, "item"), text=getattr(args, "text", None), vars_path=getattr(args, "vars", None))
    return Outcome(result=rec, human=_render_run(rec))


def cmd_uninstall(args) -> Outcome:
    rec = rp.uninstall(_root(args), getattr(args, "pack"), at=getattr(args, "at", None), by=getattr(args, "by", None))
    return Outcome(result=rec, human=_render_uninstall(rec))


def cmd_verify(args) -> Outcome:
    rec = rp.verify(_root(args), expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=rec, human=_render_verify(rec))
