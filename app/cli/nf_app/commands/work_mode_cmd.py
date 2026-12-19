"""V7-75 work-mode CLI：nf work-mode init|switch|current|view|modes|history|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import work_mode as wm
from ..errors import AppError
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


def _render_view(v: dict) -> str:
    lines = [f"工作模式 view：{v['mode']}（{v['title']}） active={v['active_mode']}",
             "  可见面板 (" + str(v['counts']['panels_visible']) + "): " + ", ".join(v["visible_panels"]),
             "  可见动作 (" + str(v['counts']['actions_visible']) + "): " + ", ".join(v["visible_actions"]),
             "  隐藏面板 (" + str(v['counts']['panels_hidden']) + "): " + (", ".join(v["hidden_panels"]) or "（无）"),
             "  隐藏动作 (" + str(v['counts']['actions_hidden']) + "): " + (", ".join(v["hidden_actions"]) or "（无）"),
             "  必要入口始终可见: " + ("是" if v["essential_entries_visible"] else "否")
             + " panels=[" + ",".join(v["essential_entries"]["panels"]) + "] actions=[" + ",".join(v["essential_entries"]["actions"]) + "]",
             "  workspace_digest: " + v["workspace_digest"],
             "  state_digest: " + v["state_digest"],
             "view_digest: " + v["view_digest"]]
    return "\n".join(lines)


def _render_init(r: dict) -> str:
    return "\n".join([
        f"work-mode init: {r['action']} changed={r['changed']} already={r['already']} written={r['written']}",
        "  " + r["message"],
        f"  active_mode={r['active_mode']} workspace_digest={r['workspace_digest']}",
        f"  state_digest={r['state_digest']} history_count={r['history_count']}",
        "init_digest: " + r["init_digest"],
    ])


def _render_switch(r: dict) -> str:
    lines = [f"work-mode switch: {r['action']} {r['from_mode']} -> {r['to_mode']} changed={r['changed']} written={r['written']}",
             "  " + r["message"],
             f"  seq={r['seq']} history_count={r['history_count']} history_appended={r['history_appended']}",
             f"  workspace_preserved={r['workspace_preserved']} workspace_digest={r['workspace_digest']}",
             f"  state_digest={r['state_digest']}",
             _render_view(r["view"]),
             "switch_digest: " + r["switch_digest"]]
    return "\n".join(lines)


def _render_current(r: dict) -> str:
    lines = [f"work-mode current: active={r['active_mode']}（{r['title']}） initialized={r['initialized']}",
             f"  workspace_digest={r['workspace_digest']} history_count={r['history_count']}",
             f"  definitions_digest={r['definitions_digest']}",
             f"  state_digest={r['state_digest']}",
             "current_digest: " + r["current_digest"]]
    ws = r["state"]["workspace_state"]
    if isinstance(ws, dict):
        lines.insert(2, "  workspace_state keys: " + ",".join(sorted(ws.keys())))
    return "\n".join(lines)


def _render_modes(r: dict) -> str:
    lines = [f"work-mode modes：{r['count']} 个模式（定义源 definitions_digest={r['definitions_digest']}）",
             "  全集 panels=[" + ",".join(r["universe"]["panels"]) + "]",
             "  全集 actions=[" + ",".join(r["universe"]["actions"]) + "]",
             "  必要入口 panels=[" + ",".join(r["required_entries"]["panels"]) + "] actions=[" + ",".join(r["required_entries"]["actions"]) + "]"]
    for m in r["modes"]:
        lines.append(f"- {m['mode']} ({m['title']}): panels={len(m['visible_panels'])} actions={len(m['visible_actions'])} hidden_panels={len(m['hidden_panels'])} hidden_actions={len(m['hidden_actions'])}")
        lines.append("    visible_panels: " + ",".join(m["visible_panels"]))
        lines.append("    visible_actions: " + ",".join(m["visible_actions"]))
    lines.append("modes_digest: " + r["modes_digest"])
    return "\n".join(lines)


def _render_history(r: dict) -> str:
    lines = [f"work-mode history：active={r['active_mode']} count={r['count']}",
             f"  workspace_digest={r['workspace_digest']} state_digest={r['state_digest']}"]
    for h in r["history"]:
        lines.append(f"  #{h['seq']} {h['from']} -> {h['to']} at={h['at']} workspace_digest={h['workspace_digest'][:12]}…")
    lines.append("history_digest: " + r["history_digest"])
    return "\n".join(lines)


def _render_verify(r: dict) -> str:
    c = r["counts"]
    lines = [f"work-mode verify: state={r['state']} verified={r['verified']} scope={r['scope']}",
             f"counts: modes={c['modes']} panels={c['panels']} actions={c['actions']} history={c['history']} issues={c['issues']} invalid={c['invalid']} stale={c['stale']}",
             "issues:"]
    for i in r["issues"]:
        lines.append(f"  - [{i['kind']}] {i['code']}: {i['message']}" + (f" ({i['path']})" if i.get("path") else ""))
    lines.append("verify_digest: " + r["verify_digest"])
    return "\n".join(lines)


def cmd_init(args) -> Outcome:
    rec = wm.init(_root(args), getattr(args, "workspace"), mode=getattr(args, "mode", None) or "gathering",
                  at=getattr(args, "at", None), definitions_file=getattr(args, "definitions", None))
    return Outcome(result=rec, human=_render_init(rec))


def cmd_switch(args) -> Outcome:
    rec = wm.switch(_root(args), getattr(args, "mode"), at=getattr(args, "at", None),
                    expect_digest=getattr(args, "expect_digest", None),
                    definitions_file=getattr(args, "definitions", None))
    return Outcome(result=rec, human=_render_switch(rec))


def cmd_current(args) -> Outcome:
    rec = wm.current(_root(args), expect_digest=getattr(args, "expect_digest", None),
                     definitions_file=getattr(args, "definitions", None))
    return Outcome(result=rec, human=_render_current(rec))


def cmd_view(args) -> Outcome:
    pos = getattr(args, "mode_pos", None)
    opt = getattr(args, "mode_opt", None)
    if pos is not None and opt is not None and pos != opt:
        raise AppError("NF-WM-001", message="view 的 MODE 位置参数与 --mode 不能给不同值")
    rec = wm.view(_root(args), mode=opt if opt is not None else pos,
                  expect_digest=getattr(args, "expect_digest", None),
                  definitions_file=getattr(args, "definitions", None))
    return Outcome(result=rec, human=_render_view(rec))


def cmd_modes(args) -> Outcome:
    rec = wm.list_modes(definitions_file=getattr(args, "definitions", None),
                        expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=rec, human=_render_modes(rec))


def cmd_history(args) -> Outcome:
    rec = wm.history(_root(args), expect_digest=getattr(args, "expect_digest", None),
                     definitions_file=getattr(args, "definitions", None))
    return Outcome(result=rec, human=_render_history(rec))


def cmd_verify(args) -> Outcome:
    rec = wm.verify(_root(args), expect_digest=getattr(args, "expect_digest", None),
                    definitions_file=getattr(args, "definitions", None))
    return Outcome(result=rec, human=_render_verify(rec))
