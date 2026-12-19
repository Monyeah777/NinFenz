"""V7-74 drag-drop CLI：nf drag-drop init|windows|preview|drop|undo|transfers|show|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import drag_drop as dnd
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


def _check_expect(expect: str | None, actual: str, what: str) -> None:
    if expect is None:
        return
    if not dnd._is_hex64(expect):
        raise AppError("NF-DND-001", message="--expect-digest 必须为 64 位小写 hex")
    if expect != actual:
        raise AppError("NF-DND-004", message=f"--expect-digest 与 {what} 不符（已变化，零写）")


def _render_preview(p: dict) -> str:
    lines = ["拖放预览：允许" if p["allowed"] else "拖放预览：不允许"]
    if p["allowed"]:
        e = p["effect"]
        lines.append(f"  {e['source']['kind']}:{e['source']['id']} ({e['source']['type']})  {e['from_window']} -> {e['to_window']}  {e['target']['object']}[{e['target']['field']}]")
        lines.append(f"  effect={e['action']} assignment_key={e['assignment_key']} accepts={','.join(e['target']['accepts'])} capacity={e['target']['capacity']}")
        lines.append(f"  无冲突，可直接 drop" if not p["conflict"] else f"  目标已被 {e['previous_occupant']} 占用：冲突，需要 --confirm --by 具名人类 --reason 说明")
        if p["already"]:
            lines.append("  已在目标（already/noop）")
    else:
        for r in p["reasons"]:
            lines.append(f"  - {r['code']}: {r['message']}")
    lines.append("preview_digest: " + p["preview_digest"])
    return "\n".join(lines)


def _render_drop(r: dict) -> str:
    if r["action"] == "committed":
        t = r["transfer"]
        return "\n".join([
            "drop: committed（已写入）", "  tx: " + t["id"] + f"  seq={t['seq']}  {t['from_window']} -> {t['to_window']}",
            f"  {t['source']['kind']}:{t['source']['id']} -> {t['target']['object']}[{t['target']['field']}]",
            f"  conflict={t['conflict']} confirmed={t['confirmed']} previous_occupant={t['previous_occupant']}" + (f" by={t['confirmation']['by']} reason={t['confirmation']['reason']}" if t["confirmation"] else ""),
            "  before_digest: " + t["before_digest"], "  after_digest:  " + t["after_digest"], "  tx_digest:     " + t["tx_digest"],
            "drop_digest: " + r["drop_digest"]])
    return "\n".join(["drop: rejected（零写）", "  " + r["message"], _render_preview(r["preview"]), "drop_digest: " + r["drop_digest"]])


def _render_undo(r: dict) -> str:
    return "\n".join(["undo: undone（已撤销并写入）", "  tx: " + r["transfer_id"],
                      f"  restored_before={r['restored_before']} state_after={r['state_after_digest']}",
                      "  " + r["message"], "undo_digest: " + r["undo_digest"]])


def _render_windows(r: dict) -> str:
    lines = [f"drag-drop windows（workspace={r['workspace_id']}）：{r['counts']['windows']} 窗口 / {r['counts']['objects']} 对象 / {r['counts']['transfers']} transfers"]
    for w in r["windows"]:
        lines.append("- " + w["window"] + " objects=" + ",".join(w["objects"]))
        for k, v in sorted(w["assignments"].items()):
            lines.append(f"    {k} <- {v if v is not None else '（空）'}")
    lines.append("容器/对象注册表：")
    for o in r["objects"]:
        tag = (" accepts=" + ",".join(o["accepts"]) + f" capacity={o['capacity']}") if o.get("container") else ""
        lines.append(f"  {o['id']}  kind={o['kind']} type={o['type']}{tag}")
    lines.append("windows_digest: " + r["windows_digest"])
    return "\n".join(lines)


def _render_transfers(r: dict) -> str:
    lines = [f"drag-drop transfers（filter={r['status_filter']}，total={r['counts']['total']} committed={r['counts']['committed']} undone={r['counts']['undone']}）：{r['count']}"]
    for t in r["transfers"]:
        lines.append(f"- {t['id']} seq={t['seq']} {t['from_window']}->{t['to_window']} {t['source']['id']} -> {t['target']['object']}[{t['target']['field']}] status={t['status']} conflict={t['conflict']} prev={t['previous_occupant']}")
    lines.append("transfers_digest: " + r["transfers_digest"])
    return "\n".join(lines)


def _render_verify(r: dict) -> str:
    lines = [f"drag-drop verify: state={r['state']} verified={r['verified']} scope={r['scope']} target={r['target']}",
             f"counts: objects={r['counts']['objects']} windows={r['counts']['windows']} transfers={r['counts']['transfers']} undone={r['counts']['undone']} issues={r['counts']['issues']}",
             "issues:"]
    for i in r["issues"]:
        lines.append(f"  - [{i['kind']}] {i['code']}: {i['message']}" + (f" ({i['path']})" if i.get("path") else ""))
    lines.append("verify_digest: " + r["verify_digest"])
    return "\n".join(lines)


def _render_show(r: dict) -> str:
    w = r["workspace"]
    lines = [f"drag-drop show: workspace={w['id']} updated_at={w['updated_at']} transfers={len(w['transfers'])} history={len(w['history'])}"]
    for name in sorted(w["windows"]):
        win = w["windows"][name]
        lines.append(f"  {name}: objects=[{', '.join(win['objects'])}] assignments={win['assignments']}")
    if r["transfer"] is not None:
        t = r["transfer"]
        lines.append(f"  transfer {t['id']}: status={t['status']} tx_digest={t['tx_digest']}")
        lines.append(f"    before_digest={t['before_digest']} after_digest={t['after_digest']}")
    lines.append("workspace_digest: " + r["workspace_digest"])
    lines.append("show_digest: " + r["show_digest"])
    return "\n".join(lines)


def _render_init(r: dict) -> str:
    return "\n".join([f"drag-drop init: {r['action']} changed={r['changed']} already={r['already']} written={r['written']}",
                      "  " + r["message"], "  workspace_digest: " + r["workspace_digest"], "init_digest: " + r["init_digest"]])


def cmd_init(args) -> Outcome:
    rec = dnd.init_workspace(_root(args), getattr(args, "from_file", None))
    return Outcome(result=rec, human=_render_init(rec))


def cmd_windows(args) -> Outcome:
    rec = dnd.list_windows(_root(args))
    return Outcome(result=rec, human=_render_windows(rec))


def cmd_preview(args) -> Outcome:
    rec = dnd.preview(_root(args), from_window=getattr(args, "from_window", None),
                      object_ref=getattr(args, "object", None), to_window=getattr(args, "to_window", None),
                      target=getattr(args, "target", None), field=getattr(args, "field", None),
                      digest_hex=getattr(args, "digest", None))
    return Outcome(result=rec, human=_render_preview(rec))


def cmd_drop(args) -> Outcome:
    rec = dnd.drop(_root(args), from_window=getattr(args, "from_window", None),
                   object_ref=getattr(args, "object", None), to_window=getattr(args, "to_window", None),
                   target=getattr(args, "target", None), field=getattr(args, "field", None),
                   digest_hex=getattr(args, "digest", None), confirm=bool(getattr(args, "confirm", False)),
                   by=getattr(args, "by", None), reason=getattr(args, "reason", None), at=getattr(args, "at", None))
    return Outcome(result=rec, human=_render_drop(rec))


def cmd_undo(args) -> Outcome:
    rec = dnd.undo(_root(args), getattr(args, "tx", None), at=getattr(args, "at", None),
                   by=getattr(args, "by", None), reason=getattr(args, "reason", None))
    return Outcome(result=rec, human=_render_undo(rec))


def cmd_transfers(args) -> Outcome:
    rec = dnd.list_transfers(_root(args), getattr(args, "status", None) or "all")
    return Outcome(result=rec, human=_render_transfers(rec))


def cmd_show(args) -> Outcome:
    rec = dnd.show(_root(args), getattr(args, "tx", None))
    return Outcome(result=rec, human=_render_show(rec))


def cmd_verify(args) -> Outcome:
    rec = dnd.verify(root=_root(args), tx_id=getattr(args, "tx", None), expect_digest=getattr(args, "expect_digest", None))
    return Outcome(result=rec, human=_render_verify(rec))
