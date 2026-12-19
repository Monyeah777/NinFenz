"""V7-76 a11y-route CLI：nf a11y-route init|show|landmarks|shortcuts|start|press|run|status|view|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import a11y_route as ar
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


def _route(args):
    return getattr(args, "route", None)


def _order(args):
    return getattr(args, "order", None)


def _render_show(r: dict) -> str:
    route = r["route"]
    c = r["counts"]
    lines = [
        "a11y-route show：" + route["title"],
        "  route_id=" + route["id"] + " order_id=" + route["order_id"],
        "  landmarks=" + str(c["landmarks"]) + " skip_links=" + str(c["skip_links"]) + " nodes=" + str(c["nodes"])
        + " shortcuts=" + str(c["shortcuts"]) + " steps=" + str(c["steps"]),
        "  focus_order=" + " -> ".join(route["focus_order"]),
        "  route_digest=" + r["route_digest"],
        "  show_digest=" + r["show_digest"],
    ]
    return NL.join(lines)


def _render_landmarks(r: dict) -> str:
    lines = ["a11y-route landmarks：route=" + r["route_id"] + " landmarks=" + str(r["counts"]["landmarks"])
             + " skip_links=" + str(r["counts"]["skip_links"])]
    for lm in r["landmarks"]:
        lines.append("  landmark " + lm["id"] + " role=" + lm["role"] + " name=" + lm["name"])
    for s in r["skip_links"]:
        lines.append("  skip " + s["id"] + " -> " + s["target"] + " label=" + s["label"])
    lines.append("landmarks_digest: " + r["landmarks_digest"])
    return NL.join(lines)


def _render_shortcuts(r: dict) -> str:
    lines = ["a11y-route shortcuts：route=" + r["route_id"] + " count=" + str(r["count"])
             + " covered=" + str(r["coverage"]["covered"]).lower()]
    for s in r["shortcuts"]:
        lines.append("  " + s["key"] + " -> " + s["node_id"] + "（" + s["label"] + "） " + s["description"])
    lines.append("shortcuts_digest: " + r["shortcuts_digest"])
    return NL.join(lines)


def _render_init(r: dict) -> str:
    return NL.join([
        "a11y-route init: " + r["action"] + " changed=" + str(r["changed"]).lower() + " already="
        + str(r["already"]).lower() + " written=" + str(r["written"]).lower(),
        "  " + r["message"],
        "  session=" + r["session"] + " route_id=" + r["route_id"],
        "  state_digest=" + r["state_digest"],
        "init_digest: " + r["init_digest"],
    ])


def _render_start(r: dict) -> str:
    return NL.join([
        "a11y-route start: " + r["action"] + " changed=" + str(r["changed"]).lower() + " written="
        + str(r["written"]).lower(),
        "  current=" + str(r["current"]) + " step=" + str(r["step"]) + " (" + str(r["step_index"] + 1)
        + "/" + str(r["steps_total"]) + ") next_key=" + str(r["next_key"]),
        "  读屏播报: " + r["announcement"],
        "  state_digest=" + r["state_digest"],
        "start_digest: " + r["start_digest"],
    ])


def _render_press(r: dict) -> str:
    return NL.join([
        "a11y-route press: key=" + r["key"] + " action=" + r["action"] + " accepted=" + str(r["accepted"]).lower()
        + " advanced=" + str(r["advanced"]).lower() + " changed=" + str(r["changed"]).lower()
        + " written=" + str(r["written"]).lower(),
        "  current=" + str(r["current"]) + " step=" + str(r["step"]) + " step_index=" + str(r["step_index"])
        + " complete=" + str(r["complete"]).lower() + " completed_order=" + str(r["completed_order"]).lower(),
        "  读屏播报: " + r["announcement"],
        "  提示: " + r["hint"],
        "  " + r["message"],
        "  state_digest=" + r["state_digest"],
        "press_digest: " + r["press_digest"],
    ])


def _render_run(r: dict) -> str:
    lines = [
        "a11y-route run: " + r["action"] + " keys=" + str(r["count"]) + " accepted=" + str(r["accepted"])
        + " advanced=" + str(r["advanced_count"]) + " focus_moves=" + str(r["focus_moves"]),
        "  completed_order=" + str(r["completed_order"]).lower() + " completed_now=" + str(r["completed_now"]).lower()
        + " partial=" + str(r["partial"]).lower() + " written=" + str(r["written"]).lower(),
        "  initial: current=" + str(r["initial"]["current"]) + " step=" + str(r["initial"]["step"])
        + " step_index=" + str(r["initial"]["step_index"]),
        "  final: current=" + str(r["final"]["current"]) + " step=" + str(r["final"]["step"])
        + " step_index=" + str(r["final"]["step_index"]),
        "  读屏播报: " + r["announcement"],
        "  " + r["message"],
        "  state_digest=" + r["state_digest"],
        "run_digest: " + r["run_digest"],
    ]
    for i, step in enumerate(r["results"]):
        lines.append("  #" + str(i + 1) + " " + step["key"] + " -> " + step["action"]
                     + " advanced=" + str(step["advanced"]).lower() + " current=" + str(step["current"]))
    return NL.join(lines)


def _render_status(r: dict) -> str:
    return NL.join([
        "a11y-route status: status=" + r["status"] + " started=" + str(r["started"]).lower()
        + " complete=" + str(r["complete"]).lower() + " completed_order=" + str(r["completed_order"]).lower(),
        "  current=" + str(r["current"]) + "（" + str(r["current_label"]) + "） step=" + str(r["step"])
        + " step_index=" + str(r["step_index"]) + "/" + str(r["steps_total"]) + " next_key=" + str(r["next_key"]),
        "  history_count=" + str(r["history_count"]) + " session=" + r["session"],
        "  读屏播报: " + r["announcement"],
        "  提示: " + r["hint"],
        "  state_digest=" + r["state_digest"],
        "status_digest: " + r["status_digest"],
    ])


def _render_view(r: dict) -> str:
    lines = [
        "a11y-route view: theme=" + r["theme"] + " zoom=" + str(r["zoom"]) + "% route=" + r["route_id"],
        "  nodes=" + str(r["counts"]["nodes"]) + "/" + str(r["counts"]["nodes_total"])
        + " actions=" + str(r["counts"]["actions"]) + "/" + str(r["counts"]["actions_total"])
        + " shortcuts=" + str(r["counts"]["shortcuts"]) + "/" + str(r["counts"]["shortcuts_total"]),
        "  clipped=" + str(r["clipped"]).lower() + " wrapped=" + str(r["wrapped"]).lower(),
        "  palette: all_pass_aa=" + str(r["palette"]["all_pass_aa"]).lower()
        + " all_pass_aaa=" + str(r["palette"]["all_pass_aaa"]).lower(),
    ]
    for pair in r["palette"]["pairs"]:
        lines.append("    " + pair["id"] + ": " + pair["fg"] + " on " + pair["bg"] + " ratio=" + pair["ratio"]
                     + " level=" + pair["level"])
    for n in r["nodes"]:
        lines.append("  node " + n["id"] + " role=" + n["role"] + "（" + n["role_label"] + "） label=" + n["label"]
                     + " state_text=" + n["state_text"] + " clipped=" + str(n["clipped"]).lower()
                     + " wrap=" + str(n["wrap"]).lower())
    lines.append("view_digest: " + r["view_digest"])
    return NL.join(lines)


def _render_verify(r: dict) -> str:
    c = r["counts"]
    lines = ["a11y-route verify: state=" + r["state"] + " verified=" + str(r["verified"]).lower()
             + " scope=" + r["scope"],
             "counts: nodes=" + str(c["nodes"]) + " landmarks=" + str(c["landmarks"]) + " skip_links="
             + str(c["skip_links"]) + " shortcuts=" + str(c["shortcuts"]) + " steps=" + str(c["steps"])
             + " history=" + str(c["history"]) + " issues=" + str(c["issues"]) + " invalid=" + str(c["invalid"])
             + " stale=" + str(c["stale"]),
             "issues:"]
    for i in r["issues"]:
        lines.append("  - [" + i["kind"] + "] " + i["code"] + ": " + i["message"]
                     + ((" (" + i["path"] + ")") if i.get("path") else ""))
    lines.append("verify_digest: " + r["verify_digest"])
    return NL.join(lines)


def cmd_init(args) -> Outcome:
    rec = ar.init(_root(args), at=getattr(args, "at", None), route_file=_route(args), order_file=_order(args))
    return Outcome(result=rec, human=_render_init(rec))


def cmd_show(args) -> Outcome:
    rec = ar.show(route_file=_route(args))
    return Outcome(result=rec, human=_render_show(rec))


def cmd_landmarks(args) -> Outcome:
    rec = ar.landmarks(route_file=_route(args))
    return Outcome(result=rec, human=_render_landmarks(rec))


def cmd_shortcuts(args) -> Outcome:
    rec = ar.shortcuts(route_file=_route(args))
    return Outcome(result=rec, human=_render_shortcuts(rec))


def cmd_start(args) -> Outcome:
    rec = ar.start(_root(args), at=getattr(args, "at", None), expect_digest=getattr(args, "expect_digest", None),
                   route_file=_route(args), order_file=_order(args))
    return Outcome(result=rec, human=_render_start(rec))


def cmd_press(args) -> Outcome:
    rec = ar.press(_root(args), getattr(args, "key"), at=getattr(args, "at", None),
                   expect_digest=getattr(args, "expect_digest", None), route_file=_route(args), order_file=_order(args))
    return Outcome(result=rec, human=_render_press(rec))


def cmd_run(args) -> Outcome:
    rec = ar.run(_root(args), getattr(args, "keys"), at=getattr(args, "at", None),
                 expect_digest=getattr(args, "expect_digest", None), route_file=_route(args), order_file=_order(args))
    return Outcome(result=rec, human=_render_run(rec))


def cmd_status(args) -> Outcome:
    rec = ar.status(_root(args), expect_digest=getattr(args, "expect_digest", None),
                    route_file=_route(args), order_file=_order(args))
    return Outcome(result=rec, human=_render_status(rec))


def cmd_view(args) -> Outcome:
    rec = ar.view(_root(args), theme=getattr(args, "theme", None) or "default",
                  zoom=getattr(args, "zoom", 100) or 100, expect_digest=getattr(args, "expect_digest", None),
                  route_file=_route(args), order_file=_order(args))
    return Outcome(result=rec, human=_render_view(rec))


def cmd_verify(args) -> Outcome:
    rec = ar.verify(_root(args), expect_digest=getattr(args, "expect_digest", None),
                    route_file=_route(args), order_file=_order(args))
    return Outcome(result=rec, human=_render_verify(rec))
