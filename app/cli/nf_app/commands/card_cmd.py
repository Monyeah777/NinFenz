"""V6-31 长文→图文卡片 CLI：nf card rule-list/rule-show/rule-validate/rule-save / project / show / list / history / diff / validate / reproject / tweak / reset。

- 读：rule-list/rule-show/rule-validate/validate/show/list/history/diff 只读（免 consent）；
  写：rule-save/project/reproject/tweak/reset 必须 --confirm（MCP consent=true）并走 capability edit。
- 输入是 V6-30 来源图（root/projections/<proj_id>.json）里的 point_unit sources；本模块只读写 root/card-rules、root/card-decks、root/card-deck-history。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError
from .common import Outcome


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    return Path.cwd().resolve()


def _read_json(path: str | None, what: str) -> Any:
    if path == "-":
        raw = sys.stdin.read()
    elif path:
        try:
            raw = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise AppError("NF-E-004", message=f"读不到{what}文件：{path}（{exc}）", fix="检查路径；或把 JSON 放文件用 - 表 stdin") from exc
    else:
        raise AppError("NF-E-003", message=f"缺少{what}文件", fix="给出 JSON 文件路径（- 表示 stdin）")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-E-002", message=f"{what} JSON 解析失败：{exc}", fix="检查 JSON 语法（UTF-8、无 BOM）") from exc


def _write(req: dict[str, Any], args) -> dict[str, Any]:
    req["confirm"] = bool(getattr(args, "confirm", False))
    for k in ("at", "by"):
        v = getattr(args, k, None)
        if v:
            req[k] = v
    return req


def _issues_lines(issues: list | None) -> list[str]:
    out: list[str] = []
    for it in issues or []:
        if not isinstance(it, dict):
            continue
        out.append("  ! [%s] path=%s: %s -> 修：%s" % (it.get("code"), it.get("path"), it.get("message"), it.get("fix")))
    return out


def _card_line(c: dict[str, Any]) -> list[str]:
    lines = ["  [%s] #%s %-7s title=%r" % (c.get("state", "-"), c.get("ordinal"), c.get("role"), c.get("title"))]
    if c.get("body") is not None:
        body = str(c.get("body"))
        if "\n" in body:
            for ln in body.splitlines():
                lines.append("      | " + ln)
        else:
            lines.append("      body: " + body)
    tw = c.get("tweak")
    if tw:
        lines.append("      tweak: %s  tweak_digest=%s" % (json.dumps(tw, ensure_ascii=False), str(c.get("tweak_digest"))[:12]))
    ra = c.get("rationale") or {}
    lines.append("      why: rule=%s basis=%s rule_id=%s %s" % (ra.get("rule"), ra.get("basis"), ra.get("rule_id"), ra.get("why")))
    for r in c.get("source_refs") or []:
        lines.append("      src: source_id=%s kind=%s ref=%s v%s digest=%s path=%s" % (
            r.get("source_id"), r.get("kind"), r.get("ref"), r.get("version"), str(r.get("digest"))[:16], r.get("path")))
    lines.append("      card_digest: render=%s base=%s source=%s id=%s" % (
        str(c.get("render_digest"))[:12], str(c.get("base_digest"))[:12], str(c.get("source_digest"))[:12], c.get("id")))
    return lines


def _diff_lines(diff: dict[str, Any], verbose: bool = False) -> list[str]:
    sm = diff.get("summary") or {}
    lines = ["diff %s (from) -> %s (to) · changed=%s added=%s removed=%s unchanged=%s" % (
        str((diff.get("from") or {}).get("deck_digest"))[:12], str((diff.get("to") or {}).get("deck_digest"))[:12],
        sm.get("changed"), sm.get("added"), sm.get("removed"), sm.get("unchanged"))]
    for c in diff.get("changed") or []:
        before = c.get("before") or {}
        after = c.get("after") or {}
        lines.append("  ~ %-28s role=%-7s before_digest=%s after_digest=%s path=%s" % (
            c.get("card_id"), c.get("role"), str(c.get("before_digest"))[:12], str(c.get("after_digest"))[:12], c.get("path")))
        lines.append("      before: title=%r body=%r tweak=%s" % (before.get("title"), before.get("body"), json.dumps(before.get("tweak"), ensure_ascii=False)))
        lines.append("      after : title=%r body=%r tweak=%s" % (after.get("title"), after.get("body"), json.dumps(after.get("tweak"), ensure_ascii=False)))
        for r in c.get("source_refs") or []:
            lines.append("      source: %s %s v%s digest=%s path=%s" % (r.get("source_id"), r.get("kind"), r.get("version"), r.get("digest"), r.get("path")))
    for a in diff.get("added") or []:
        lines.append("  + %-28s role=%-7s ordinal=%s" % (a.get("card_id"), a.get("role"), a.get("ordinal")))
    for r in diff.get("removed") or []:
        lines.append("  - %-28s role=%-7s ordinal=%s" % (r.get("card_id"), r.get("role"), r.get("ordinal")))
    lines.append("  unchanged: " + ", ".join(diff.get("unchanged") or []) if diff.get("unchanged") else "  unchanged: (none)")
    lines.append("  diff_digest: %s" % diff.get("diff_digest"))
    if verbose:
        for c in diff.get("changed") or []:
            lines.append("  card %s reason: source_refs / tweak / rendered text differs" % c.get("card_id"))
    return lines


# ------------------------------------------------------------------ rule


def cmd_rule_list(args) -> Outcome:
    req: dict[str, Any] = {}
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("card-rule-list", req)
    lines = ["card rules：%s（invalid=%s）" % (res.get("count"), len(res.get("invalid") or []))]
    for r in res.get("rules") or []:
        lines.append("  %-22s v%-8s builtin=%-5s order=%s max_cards=%s digest=%s  %s" % (
            r.get("id"), r.get("version"), r.get("builtin"), "->".join(r.get("order") or []), r.get("max_cards"), str(r.get("rule_digest"))[:12], r.get("title")))
    for iv in res.get("invalid") or []:
        lines.append("  INVALID %s [%s] %s" % (iv.get("id"), iv.get("code"), iv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_rule_show(args) -> Outcome:
    req: dict[str, Any] = {"id": args.id}
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("card-rule-show", req)
    r = res.get("rule") or {}
    lines = ["card rule %s · %s · v%s · %s · builtin=%s · rule_digest=%s · valid=%s" % (
        r.get("id"), r.get("title"), r.get("version"), r.get("target_form"), res.get("builtin"), r.get("rule_digest"), res.get("valid"))]
    lines.append("  cover: %s" % json.dumps(r.get("cover"), ensure_ascii=False))
    lines.append("  body: %s" % json.dumps(r.get("body"), ensure_ascii=False))
    lines.append("  source_footnote: %s" % json.dumps(r.get("source_footnote"), ensure_ascii=False))
    lines.append("  order: %s" % " -> ".join(r.get("order") or []))
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_rule_validate(args) -> Outcome:
    req: dict[str, Any] = {"rule": _read_json(args.file, "card rule")}
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("card-rule-validate", req)
    lines = ["card rule 校验：%s · issues=%s · rule_digest=%s" % ("合法" if res.get("valid") else "不合法", res.get("error_count"), res.get("rule_digest"))]
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_rule_save(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "rule": _read_json(args.file, "card rule")}
    res = core.call_ok("card-rule-save", _write(req, args))
    lines = ["card rule save：%s · rule=%s · digest=%s · path=%s" % (
        "already（幂等）" if res.get("already") else "saved", res.get("rule_id"), str(res.get("rule_digest"))[:16], res.get("path"))]
    return Outcome(result=res, human="\n".join(lines))


# ------------------------------------------------------------------ deck


def cmd_project(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "graph_id": args.graph_id}
    if getattr(args, "rule_id", None):
        req["rule_id"] = args.rule_id
    res = core.call_ok("card-project", _write(req, args))
    lines = ["card project：%s · deck=%s · deck_digest=%s · cards=%s · ready=%s · rule=%s@%s" % (
        "already（幂等）" if res.get("already") else "created", res.get("deck_id"), res.get("deck_digest"),
        len((res.get("deck") or {}).get("cards") or []), (res.get("deck") or {}).get("ready"), (res.get("deck") or {}).get("rule_id"), (res.get("deck") or {}).get("rule_version"))]
    lines.append("source_graph: %s@%s · source_version_digest=%s" % (
        ((res.get("deck") or {}).get("source_graph") or {}).get("id"), str(((res.get("deck") or {}).get("source_graph") or {}).get("digest"))[:12], str((res.get("deck") or {}).get("source_version_digest"))[:12]))
    for c in (res.get("deck") or {}).get("cards") or []:
        lines.extend(_card_line(c))
    lines.append("下一步：nf card show %s --root D；nf card tweak/reset；nf card reproject %s --confirm；nf card diff %s %s" % (res.get("deck_id"), res.get("deck_id"), res.get("deck_id"), res.get("deck_id")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    if getattr(args, "digest", None):
        req["digest"] = args.digest
    res = core.call_ok("card-show", req)
    d = res.get("deck") or {}
    lines = ["card deck %s · %s · state=%s · ready=%s · cards=%s · deck_digest=%s%s" % (
        res.get("id"), d.get("title"), res.get("state"), res.get("ready"), res.get("card_count"), res.get("deck_digest"), " · historical snapshot" if res.get("historical") else "")]
    lines.append("rule=%s@%s digest=%s rule_changed=%s · source_graph=%s@%s · source_version_digest=%s" % (
        d.get("rule_id"), d.get("rule_version"), str(d.get("rule_digest"))[:12], res.get("rule_changed"),
        (d.get("source_graph") or {}).get("id"), str((d.get("source_graph") or {}).get("digest"))[:12], str(d.get("source_version_digest"))[:12]))
    sm = res.get("pending_summary") or {}
    if res.get("state") != "fresh":
        lines.append("pending: changed=%s added=%s removed=%s unchanged=%s（card reproject 后应用）" % (sm.get("changed"), sm.get("added"), sm.get("removed"), sm.get("unchanged")))
    for c in res.get("cards") or []:
        lines.extend(_card_line(c))
    lines.extend(_issues_lines(res.get("issues")))
    hist = res.get("history") or []
    if hist:
        lines.append("history snapshots: " + ", ".join(str(h.get("digest"))[:12] for h in hist))
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = core.call_ok("card-list", {"root": str(_root(args))})
    lines = ["card decks：%s（invalid=%s）· root=%s" % (res.get("count"), len(res.get("invalid") or []), res.get("root"))]
    for it in res.get("decks") or []:
        p = it.get("pending") or {}
        lines.append("  %-24s %-8s state=%-8s ready=%s cards=%s rule=%-18s digest=%s pending(changed=%s added=%s removed=%s unchanged=%s)  %s" % (
            it.get("id"), it.get("updated_at"), it.get("state"), it.get("ready"), it.get("card_count"), it.get("rule_id"), str(it.get("deck_digest"))[:12],
            p.get("changed"), p.get("added"), p.get("removed"), p.get("unchanged"), it.get("title")))
    for iv in res.get("invalid") or []:
        lines.append("  INVALID %s [%s] %s" % (iv.get("id"), iv.get("code"), iv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_history(args) -> Outcome:
    res = core.call_ok("card-history", {"root": str(_root(args)), "id": args.id})
    lines = ["card deck %s history：%s 个旧快照" % (res.get("id"), res.get("count"))]
    for h in res.get("history") or []:
        lines.append("  %s  updated_at=%s  %s" % (h.get("digest"), h.get("updated_at"), h.get("path")))
    return Outcome(result=res, human="\n".join(lines))


def _split_deck(spec: str) -> tuple[str, str | None]:
    if "@" in spec:
        did, dg = spec.split("@", 1)
        return did, dg or None
    return spec, None


def cmd_diff(args) -> Outcome:
    fid, fdg = _split_deck(args.from_ref)
    tid, tdg = _split_deck(args.to_ref)
    req: dict[str, Any] = {"root": str(_root(args)), "from_id": fid, "to_id": tid}
    if fdg:
        req["from_digest"] = fdg
    if tdg:
        req["to_digest"] = tdg
    res = core.call_ok("card-diff", req)
    return Outcome(result=res, human="\n".join(_diff_lines(res)))


def cmd_validate(args) -> Outcome:
    req: dict[str, Any] = {"deck": _read_json(args.file, "card deck")}
    if getattr(args, "root", None):
        req["root"] = str(_root(args))
    res = core.call_ok("card-validate", req)
    lines = ["card deck 校验：%s · issues=%s · deck_digest=%s" % ("合法" if res.get("valid") else "不合法", res.get("error_count"), res.get("deck_digest"))]
    lines.extend(_issues_lines(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_reproject(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    if getattr(args, "rule_id", None):
        req["rule_id"] = args.rule_id
    if getattr(args, "expect_deck_digest", None):
        req["expect_deck_digest"] = args.expect_deck_digest
    res = core.call_ok("card-reproject", _write(req, args))
    d = res.get("deck") or {}
    lines = ["card reproject %s：%s · %s -> %s · changed=%s added=%s removed=%s untouched=%s · rule_changed=%s" % (
        res.get("deck_id"), "already（无 changed，未写盘）" if res.get("already") else "reprojected",
        str(res.get("previous_deck_digest"))[:12], str(res.get("deck_digest"))[:12], len(res.get("changed") or []), len(res.get("added") or []), len(res.get("removed") or []), res.get("untouched"), res.get("rule_changed"))]
    if res.get("diff"):
        lines.extend(_diff_lines(res.get("diff")))
    else:
        lines.append("  restored: %s" % ", ".join(str(c.get("id")) for c in d.get("cards") or []))
    if res.get("history"):
        lines.append("old snapshot: %s" % (res.get("history") or {}).get("path"))
    return Outcome(result=res, human="\n".join(lines))


def _tweak_from_args(args) -> Any:
    if getattr(args, "tweak", None):
        return _read_json(args.tweak, "tweak")
    t: dict[str, Any] = {}
    for k in ("title", "body", "prefix", "suffix", "emphasis"):
        v = getattr(args, k, None)
        if v is not None:
            t[k] = v
    return t


def cmd_tweak(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id, "card_id": args.card, "tweak": _tweak_from_args(args)}
    if getattr(args, "expect_deck_digest", None):
        req["expect_deck_digest"] = args.expect_deck_digest
    res = core.call_ok("card-tweak", _write(req, args))
    c = (res.get("changed") or [{}])[0]
    after = c.get("after") or {}
    lines = ["card tweak %s · card %s · %s -> %s" % (res.get("deck_id"), c.get("card_id", args.card), str(res.get("previous_deck_digest"))[:12], str(res.get("deck_digest"))[:12])]
    lines.append("  title=%r body=%r" % (after.get("title"), after.get("body")))
    lines.append("  source chain kept: source_digest=%s source_refs[0].digest=%s rule_id=%s tweak_digest=%s" % (
        after.get("source_digest"), ((after.get("source_refs") or [{}])[0]).get("digest"), (after.get("rationale") or {}).get("rule_id"), after.get("tweak_digest")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_reset(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id, "card_id": args.card}
    if getattr(args, "expect_deck_digest", None):
        req["expect_deck_digest"] = args.expect_deck_digest
    res = core.call_ok("card-reset", _write(req, args))
    c = (res.get("changed") or [{}])[0]
    lines = ["card reset %s · card %s · %s" % (res.get("deck_id"), args.card, "already（已是 canonical）" if res.get("already") else "reset")]
    if c.get("after"):
        after = c.get("after") or {}
        lines.append("  title=%r body=%r" % (after.get("title"), after.get("body")))
        lines.append("  source chain kept: source_digest=%s source_refs[0].digest=%s rule_id=%s tweak=%s" % (
            after.get("source_digest"), ((after.get("source_refs") or [{}])[0]).get("digest"), (after.get("rationale") or {}).get("rule_id"), after.get("tweak")))
    return Outcome(result=res, human="\n".join(lines))
