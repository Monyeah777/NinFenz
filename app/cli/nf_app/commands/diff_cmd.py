"""V6-43 产物 diff / 两次装配对照 CLI：nf diff build/show/verify/list/save/accept/acceptances/acceptance/source。

- 输入 once：nf-assembly-diff/1（from/to 各 {kind:run|output|assembly, ref, form?, digest?}）。
- build 只读：不写 root、不改交付指针；--save 才走显式写 op（confirm + reason）。
- accept 必须显式 --side from|to + --confirm（写单独 nf-diff-accept/1 记录 + delivery-acceptances/current.json 指针）；
  stale/被改的报告拒绝；同 report+side 重复 accept 幂等；比较/保存本身绝不改指针。
- source：按报告 change id 把 before/after source_refs 回钉到当前产物/来源（fresh/stale/missing，不伪造链接）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError, envelope_from_core
from .common import Outcome

KINDS = ("run", "output", "assembly")


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    return Path.cwd().resolve()


def _call(op: str, req: dict) -> Any:
    env = core.call(op, req)
    err = envelope_from_core(env)
    if err is not None:
        raise err
    return env.get("result")


def _load_json_file(p: Path, what: str, code: str = "NF-AD-006") -> Any:
    try:
        raw = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError(code, message=f"读不到{what}文件：{p}（{exc}）", fix="检查路径；或先 nf diff list 查看", path=str(p)) from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError(code, message=f"{what}不是合法 JSON：{p}（{exc}）", fix="给合法 JSON 文件或 -（stdin）", path=str(p)) from exc


def _read_stdin_json(what: str) -> Any:
    try:
        return json.loads(sys.stdin.read())
    except json.JSONDecodeError as exc:
        raise AppError("NF-AD-001", message=f"stdin 的{what}不是合法 JSON：{exc}", fix="给合法 JSON", path="-") from exc


def _parse_spec(text: str, what: str) -> dict:
    """`kind:ref` → {kind,ref}；无 kind 前缀时按 ref 形状猜：runs/... → run，*.md/*.txt → output，其余 assembly。"""
    raw = (text or "").strip()
    if not raw:
        raise AppError("NF-AD-001", message=f"--{what} 不能为空（形如 run:runs/<order>/<run> / output:out/a.md / assembly:card-decks/x.json）", fix="看 nf diff build --help", path=f"$.{what}")
    kind, ref = None, raw
    for k in KINDS:
        if raw.startswith(k + ":"):
            kind, ref = k, raw[len(k) + 1:].strip()
            break
    if kind is None:
        low = raw.lower()
        if raw.replace("\\", "/").startswith("runs/") or "/runs/" in raw.replace("\\", "/"):
            kind = "run"
        elif low.endswith(".md") or low.endswith(".txt"):
            kind = "output"
        else:
            kind = "assembly"
    if not ref:
        raise AppError("NF-AD-001", message=f"--{what} 的 ref 为空：{text!r}", fix="给 kind:ref，如 run:runs/po_x/r1", path=f"$.{what}.ref")
    return {"kind": kind, "ref": ref}


def _fmt(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return json.dumps(v, ensure_ascii=False)


def _refs_brief(refs: list) -> str:
    out = []
    for r in refs or []:
        if not isinstance(r, dict):
            continue
        seg = f"{r.get('kind')}:{r.get('ref')}"
        p = r.get('path') or ''
        loc = r.get('locator') or ''
        if p:
            seg += f" @ {p}"
        if loc:
            seg += f" {loc}"
        out.append(seg)
    return " | ".join(out)


def _report_lines(rep: dict) -> list[str]:
    inp = rep.get("inputs") or {}
    f, t = inp.get("from") or {}, inp.get("to") or {}
    sm = rep.get("summary") or {}
    al = rep.get("align") or {}
    ls = sm.get("line_stats") or {}
    lines = [
        f"diff 报告 {rep.get('id')} · {rep.get('schema')} · report_digest={rep.get('report_digest')} · created_at={rep.get('created_at')}",
        f"  from {f.get('kind')}:{f.get('ref')} (form={f.get('form')} units={f.get('units')} digest={f.get('digest')})",
        f"  to   {t.get('kind')}:{t.get('ref')} (form={t.get('form')} units={t.get('units')} digest={t.get('digest')})",
        f"  align strategy={al.get('strategy')} key={al.get('key')} · {al.get('note', '')}",
        f"  summary: changed={sm.get('changed')} added={sm.get('added')} removed={sm.get('removed')} identical={_fmt(sm.get('identical'))} total_changes={sm.get('total_changes')} · line_stats +{ls.get('added')} -{ls.get('removed')} ={ls.get('equal')} · first_change={sm.get('first_change')}",
    ]
    if sm.get("identical") is True:
        lines.append("  [IDENTICAL] 两侧装配结果一致（0 changes，digest 相同）")
    for c in rep.get("changes") or []:
        tag = {"changed": "[CHANGED]", "added": "[ADDED]", "removed": "[REMOVED]"}.get(c.get("state"), "[?]")
        ld = c.get("line_diff") or {}
        st = ld.get("stats") or {}
        lines.append(f"  {tag} {c.get('kind')} {c.get('path')} · change_id={c.get('id')} · diff={ld.get('algorithm')}(exact={_fmt(ld.get('exact'))},context={ld.get('context')}) · +/-={st.get('added')}/{st.get('removed')}" + ("" if ld.get("exact", True) else " · exact=false(超过 Myers 上限退化)"))
        for h in ld.get("hunks") or []:
            lines.append(f"    @@ -{h.get('a_start')},{h.get('a_count')} +{h.get('b_start')},{h.get('b_count')} @@")
            for ln in h.get("lines") or []:
                lines.append(f"      {ln.get('op')} {ln.get('text')}")
        b = c.get("before") or {}
        a = c.get("after") or {}
        if b.get("source_refs"):
            lines.append(f"    [SOURCE before] {_refs_brief(b.get('source_refs'))}")
        if a.get("source_refs"):
            lines.append(f"    [SOURCE after]  {_refs_brief(a.get('source_refs'))}")
    return lines


def cmd_build(args) -> Outcome:
    root = _root(args)
    frm = _parse_spec(args.from_spec, "from")
    to = _parse_spec(args.to_spec, "to")
    if getattr(args, "from_form", None):
        frm["form"] = args.from_form
    if getattr(args, "to_form", None):
        to["form"] = args.to_form
    req: dict[str, Any] = {"root": str(root), "from": frm, "to": to}
    if getattr(args, "context", None) is not None:
        req["context"] = int(args.context)
    if getattr(args, "at", None):
        req["at"] = args.at
    save = bool(getattr(args, "save", False))
    reason = (getattr(args, "reason", None) or "").strip()
    if save:
        if not bool(getattr(args, "confirm", False)):
            raise AppError("NF-AD-007", message="保存 diff 报告被拒绝：缺少显式 --confirm", fix="先看 diff 的 summary/changes，再带 --save --confirm --reason <原因> 重试（比较本身不写盘）", path="$.confirm")
        if not reason:
            raise AppError("NF-AD-008", message="保存 diff 报告被拒绝：--reason 为空", fix="加 --reason <非空原因> 重试", path="$.reason")
    report = _call("diff-build", req)
    if not isinstance(report, dict) or report.get("schema") != "nf-assembly-diff/1":
        raise AppError("NF-AD-005", message="diff-build 未返回 nf-assembly-diff/1", fix="升级/重建 nf-app-core", path="$")
    lines = _report_lines(report)
    result: Any = report
    if save:
        sreq: dict[str, Any] = {"root": str(root), "report": report, "confirm": True, "reason": reason, "by": getattr(args, "by", None) or "user"}
        if getattr(args, "at", None):
            sreq["at"] = args.at
        saved = _call("diff-save", sreq)
        lines.append(f"已保存 diff 报告：{saved.get('path')}（report_id={saved.get('report_id')} already={saved.get('already')} by={saved.get('by')} reason={saved.get('reason')}；比较/保存未改交付指针）")
        result = {"report": report, "saved": saved}
    return Outcome(result=result, human="\n".join(lines))


def _target_req(args, root: Path) -> dict:
    target = args.target
    req: dict[str, Any] = {"root": str(root)}
    if target == "-":
        req["report"] = _read_stdin_json("report")
    else:
        p = Path(target)
        if p.is_file():
            req["report_path"] = str(p)
        else:
            req["id"] = target
    return req


def cmd_show(args) -> Outcome:
    root = _root(args)
    report = _call("diff-show", _target_req(args, root))
    return Outcome(result=report, human="\n".join(_report_lines(report)))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    out = _call("diff-verify", _target_req(args, root))
    lines = [
        f"diff 报告复核 {out.get('report_id')} · valid={_fmt(out.get('valid'))} · digest_match={out.get('report_digest') == out.get('recomputed_digest')} · recomputed={out.get('recomputed_digest')} · verify_digest={out.get('verify_digest')}",
        f"  current={_fmt(out.get('current'))} · stale={_fmt(out.get('stale'))}",
    ]
    for c in out.get("inputs_checked") or []:
        lines.append(f"  [INPUT {c.get('side')}] resolved={_fmt(c.get('resolved'))} match={_fmt(c.get('match'))} recorded={c.get('recorded')} current={c.get('current')} error={c.get('error')}")
    for it in out.get("issues") or []:
        lines.append(f"  [ISSUE] {it.get('path')} · {it.get('code')} · {it.get('message')}")
    if out.get("valid") and out.get("stale") is True:
        lines.append("  报告完整性通过，但 from/to 输入已变/缺失 → stale=true：旧报告仍是当时证据，不得冒充当前；重新 build 再对照")
    return Outcome(result=out, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    doc = _call("diff-list", {"root": str(root)})
    lines = [f"diff 报告清单（root={doc.get('root')}）：{doc.get('count')} 份 · invalid {len(doc.get('invalid') or [])} 个"]
    for r in doc.get("reports") or []:
        sm = r.get("summary") or {}
        f, t = r.get("from") or {}, r.get("to") or {}
        lines.append(f"  [DIFF] {r.get('id')} · valid={_fmt(r.get('valid'))} issues={r.get('issues_count')} · {f.get('form')}: {f.get('kind')}:{f.get('ref')} → {t.get('form')}: {t.get('kind')}:{t.get('ref')} · changed={sm.get('changed')} added={sm.get('added')} removed={sm.get('removed')} identical={_fmt(sm.get('identical'))} · digest={r.get('report_digest')} · {r.get('created_at')} · {r.get('path')}")
    if not doc.get("reports"):
        lines.append("  （暂无已保存 diff 报告；nf diff build --from ... --to ... --root <root> --save --confirm --reason <原因> 保存）")
    for inv in doc.get("invalid") or []:
        lines.append(f"  [INVALID] {inv.get('path')} · {inv.get('code')} · {inv.get('message')}")
    return Outcome(result=doc, human="\n".join(lines))


def cmd_save(args) -> Outcome:
    root = _root(args)
    target = args.file
    if target == "-":
        report = _read_stdin_json("report")
    else:
        report = _load_json_file(Path(target), "report")
    if not isinstance(report, dict):
        raise AppError("NF-AD-001", message="report 必须是 JSON object（nf-assembly-diff/1）", fix="给 diff-build 输出或已保存报告文件", path=target)
    req: dict[str, Any] = {"root": str(root), "report": report, "confirm": bool(getattr(args, "confirm", False)),
                           "reason": (getattr(args, "reason", None) or "").strip(), "by": getattr(args, "by", None) or "user"}
    if getattr(args, "at", None):
        req["at"] = args.at
    saved = _call("diff-save", req)
    lines = [f"已保存 diff 报告：{saved.get('path')}（report_id={saved.get('report_id')} report_digest={saved.get('report_digest')} already={saved.get('already')} by={saved.get('by')} reason={saved.get('reason')}；保存未改交付指针）"]
    return Outcome(result=saved, human="\n".join(lines))


def cmd_accept(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "id": (args.report_id or "").strip(), "side": (args.side or "").strip(),
                           "confirm": bool(getattr(args, "confirm", False)), "by": getattr(args, "by", None) or "user",
                           "reason": (getattr(args, "reason", None) or "").strip()}
    if getattr(args, "at", None):
        req["at"] = args.at
    rec = _call("diff-accept", req)
    lines = [
        f"已显式接受 diff 结果：side={rec.get('side')} · acceptance={rec.get('id')} · accept_digest={rec.get('accept_digest')} · report={rec.get('report_id')}@{rec.get('report_digest')}",
        f"  chosen: {rec.get('chosen', {}).get('kind')}:{rec.get('chosen', {}).get('ref')} (form={rec.get('chosen', {}).get('form')} digest={rec.get('chosen', {}).get('digest')})",
        f"  accepted_by={rec.get('accepted_by')} · at={rec.get('at')} · reason={rec.get('reason')!r} · 记录存于 <root>/delivery-acceptances/{rec.get('id')}.json（current.json 指针指向它）；比较/保存从未改指针",
    ]
    return Outcome(result=rec, human="\n".join(lines))


def cmd_acceptances(args) -> Outcome:
    root = _root(args)
    doc = _call("diff-acceptance-list", {"root": str(root)})
    lines = [f"接受记录清单（root={doc.get('root')}）：{doc.get('count')} 条 · invalid {len(doc.get('invalid') or [])} 个"]
    cur = doc.get("current")
    if isinstance(cur, dict):
        p = cur.get("pointer") or {}
        lines.append(f"  [CURRENT] valid={_fmt(cur.get('valid'))} · acceptance={p.get('acceptance_id')} · side={p.get('side')} · report={p.get('report_id')} · chosen={p.get('chosen', {}).get('kind')}:{p.get('chosen', {}).get('ref')} · at={p.get('at')} · accepted_by={p.get('accepted_by')}")
        for it in cur.get("issues") or []:
            lines.append(f"    [ISSUE] {it.get('path')} · {it.get('code')} · {it.get('message')}")
    else:
        lines.append("  [CURRENT] 无（还没有显式 accept；比较/保存不会自动产生交付版指针）")
    for a in doc.get("acceptances") or []:
        lines.append(f"  [ACCEPT] {a.get('id')} · valid={_fmt(a.get('valid'))} issues={a.get('issues_count')} · report={a.get('report_id')} · side={a.get('side')} · chosen={a.get('chosen', {}).get('kind') if isinstance(a.get('chosen'), dict) else None}:{a.get('chosen', {}).get('ref') if isinstance(a.get('chosen'), dict) else None} · by={a.get('accepted_by')} · at={a.get('at')} · {a.get('path')}")
    for inv in doc.get("invalid") or []:
        lines.append(f"  [INVALID] {inv.get('path')} · {inv.get('code')} · {inv.get('message')}")
    return Outcome(result=doc, human="\n".join(lines))


def cmd_acceptance(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    if getattr(args, "acceptance_id", None):
        req["id"] = args.acceptance_id
    rec = _call("diff-acceptance-show", req)
    lines = [
        f"接受记录 {rec.get('id')} · nf-diff-accept/1 · report={rec.get('report_id')}@{rec.get('report_digest')} · side={rec.get('side')}",
        f"  chosen: {rec.get('chosen', {}).get('kind')}:{rec.get('chosen', {}).get('ref')} (digest={rec.get('chosen', {}).get('digest')} form={rec.get('chosen', {}).get('form')})",
        f"  accepted_by={rec.get('accepted_by')} · at={rec.get('at')} · reason={rec.get('reason')!r} · accept_digest={rec.get('accept_digest')}",
    ]
    return Outcome(result=rec, human="\n".join(lines))


def cmd_source(args) -> Outcome:
    root = _root(args)
    req = _target_req(args, root)
    if getattr(args, "change", None):
        req["change_id"] = args.change
    if getattr(args, "change_path", None):
        req["change_path"] = args.change_path
    if getattr(args, "side", None):
        req["side"] = args.side
    out = _call("diff-source", req)
    sm = out.get("summary") or {}
    lines = [
        f"差异回源 {out.get('change_id')} · {out.get('kind')} {out.get('path')} ({out.get('state')}) · sources={sm.get('total')} fresh={sm.get('fresh')} stale={sm.get('stale')} missing={sm.get('missing')} · source_digest={out.get('source_digest')}",
    ]
    for s in out.get("sources") or []:
        lines.append(f"  [{s.get('state', '').upper()}] {s.get('side')} · {s.get('kind')}:{s.get('ref')} @ {s.get('path')} {s.get('locator') or ''} · digest={s.get('digest')} actual={s.get('actual')}" + (f" · excerpt={s.get('excerpt')!r}" if s.get("excerpt") else ""))
    for it in out.get("issues") or []:
        lines.append(f"  [ISSUE] {it.get('path')} · {it.get('code')} · {it.get('message')}")
    return Outcome(result=out, human="\n".join(lines))
