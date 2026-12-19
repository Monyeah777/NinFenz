"""V7-73 context-action-bar CLI：nf context-action-bar select|bar|actions|search|show|verify|list（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import context_action_bar as cab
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


def _explicit(args) -> tuple[str | None, str | None, str | None]:
    kind = getattr(args, "kind_opt", None)
    ident = getattr(args, "id_opt", None)
    digest_hex = getattr(args, "digest_opt", None)
    if kind is None and ident is None and digest_hex is None:
        return None, None, None
    if kind is None or ident is None:
        raise AppError("NF-CAB-001", message="显式对象需同时给 --kind 与 --id（--digest 可选）")
    return kind, ident, digest_hex


def _check_expect(expect: str | None, actual: str, what: str) -> None:
    if expect is None:
        return
    if not cab._is_hex64(expect):
        raise AppError("NF-CAB-001", message="--expect-digest 必须为 64 位小写 hex")
    if expect != actual:
        raise AppError("NF-CAB-004", message=f"--expect-digest 与 {what} 不符（动作条/选择/注册表已变化）")


def _render_bar(rec: dict) -> str:
    sel = rec["selection"]
    lines = [f"上下文动作条 [{rec['message']}]",
             f"selection: kind={sel['kind']} id={sel['id']}" + (" digest=" + sel["digest"] if "digest" in sel else ""),
             f"actions: {rec['count']}；registry_digest={rec['registry_digest']} bindings_digest={rec['bindings_digest']}"]
    if not rec["known_kind"]:
        lines.append("（未知对象类型：没有可用动作；不显示其它对象专属动作）")
    for a in rec["actions"]:
        req = ("；requires=" + ",".join(a["requires"])) if a["requires"] else ""
        lines.append(f"- [{a['shortcut']}] {a['title']} ({a['id']}) -> {a['command_template']}{req}")
    lines.append("bar_digest: " + rec["bar_digest"])
    return "\n".join(lines)


def _render_select(rec: dict) -> str:
    st = rec["state"]
    sel = st["selection"]
    tail = "（已持久化）" if rec["changed"] else "（已是当前选择，未改写）"
    return (f"已选择对象 {sel['kind']} / {sel['id']}{tail}：{st['updated_at']}\n"
            f"selection 状态：{rec['state_path']}\nselect_digest: {rec['select_digest']}")


def _render_search(rec: dict) -> str:
    sel = rec["selection"]
    lines = [f"在当前对象 {sel['kind']} / {sel['id']} 的可用动作内搜索 {rec['query']!r}：{rec['count']} / {rec['total_available']} 命中"]
    for a in rec["matches"]:
        lines.append(f"- [{a['shortcut']}] {a['title']} ({a['id']}) -> {a['command_template']}")
    lines.append("search_digest: " + rec["search_digest"])
    return "\n".join(lines)


def _render_verify(rec: dict) -> str:
    lines = [f"context-action-bar verify: state={rec['state']} verified={rec['verified']} scope={rec['scope']} target={rec['target']}",
             f"counts: kinds={rec['counts']['kinds']} actions={rec['counts']['actions']} issues={rec['counts']['issues']}",
             "issues:"]
    lines.append(cab.render_issue_lines(rec["issues"]))
    lines.append("verify_digest: " + rec["verify_digest"])
    return "\n".join(lines)


def _render_list(rec: dict) -> str:
    sel = rec["selection"]
    sel_s = "无" if sel is None else f"{sel['kind']}/{sel['id']}"
    lines = [f"context-action-bar list: 当前选择={sel_s}；kinds={len(rec['kinds'])}"]
    for k in rec["kinds"]:
        lines.append(f"- {k['kind']}（{k['title']}）actions={k['action_count']}：")
        for a in k["actions"]:
            lines.append(f"    [{a['shortcut']}] {a['title']} ({a['id']})")
    lines.append("list_digest: " + rec["list_digest"])
    return "\n".join(lines)


def cmd_select(args) -> Outcome:
    rec = cab.select(getattr(args, "kind", None), getattr(args, "id", None), getattr(args, "digest", None),
                     root=_root(args), at=getattr(args, "at", None),
                     bindings_path=getattr(args, "bindings", None))
    return Outcome(result=rec, human=_render_select(rec))


def cmd_bar(args) -> Outcome:
    kind, ident, digest_hex = _explicit(args)
    rec = cab.bar(_root(args), kind=kind, ident=ident, digest_hex=digest_hex,
                  bindings_path=getattr(args, "bindings", None),
                  registry_path=getattr(args, "registry", None))
    _check_expect(getattr(args, "expect_digest", None), rec["bar_digest"], "bar_digest")
    return Outcome(result=rec, human=_render_bar(rec))


def cmd_actions(args) -> Outcome:
    return cmd_bar(args)


def cmd_show(args) -> Outcome:
    return cmd_bar(args)


def cmd_search(args) -> Outcome:
    q_pos = getattr(args, "query_pos", None)
    q_opt = getattr(args, "query_opt", None)
    if q_pos is not None and q_opt is not None and q_pos != q_opt:
        raise AppError("NF-CAB-001", message="search 的 QUERY 位置参数与 --query 不能给不同值")
    query = q_opt if q_opt is not None else q_pos
    if query is None:
        raise AppError("NF-CAB-001", message="search 需要 QUERY 位置参数或 --query QUERY")
    kind, ident, digest_hex = _explicit(args)
    rec = cab.search(_root(args), query, kind=kind, ident=ident, digest_hex=digest_hex,
                     bindings_path=getattr(args, "bindings", None),
                     registry_path=getattr(args, "registry", None))
    _check_expect(getattr(args, "expect_digest", None), rec["search_digest"], "search_digest")
    return Outcome(result=rec, human=_render_search(rec))


def cmd_verify(args) -> Outcome:
    rec = cab.verify(root=_root(args), target=getattr(args, "target", None),
                     bar_file=getattr(args, "bar_file", None),
                     expect_digest=getattr(args, "expect_digest", None),
                     bindings_path=getattr(args, "bindings", None),
                     registry_path=getattr(args, "registry", None))
    if rec["state"] == "invalid":
        first = next((i for i in rec["issues"] if i["kind"] == "integrity"), None)
        msg = "上下文动作条 verify 未通过（invalid/被篡改）：" + (first["message"] if first else "完整性校验失败")
        raise AppError("NF-CAB-003", message=msg[:900], result=rec)
    if rec["state"] == "stale":
        first = next((i for i in rec["issues"] if i["kind"] == "stale"), None)
        msg = "上下文动作条 verify 发现 stale（权威源已变化/绑定过期）：" + (first["message"] if first else "stale")
        raise AppError("NF-CAB-004", message=msg[:900], result=rec)
    return Outcome(result=rec, human=_render_verify(rec))


def cmd_list(args) -> Outcome:
    rec = cab.list_view(_root(args), bindings_path=getattr(args, "bindings", None),
                        registry_path=getattr(args, "registry", None))
    return Outcome(result=rec, human=_render_list(rec))
