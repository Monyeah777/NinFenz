"""V6-47 AI 动作 = 类型化操作 CLI：nf action kinds / preview / show / journal / sessions / replay / verify / apply / undo / redo / reject / session-undo。

- 只读（side_effect=none）：kinds / show / journal / sessions / replay / verify。
- 写（core fs_write + capability edit + consent）：preview（只写 journal preview 事件，不写 target；
  query/validate 只读 kind 零写） / apply（需 --confirm；校验 before_digest、重算 after_digest 契约、原子写 target） /
  undo / redo / session-undo（均需 --confirm） / reject（需 --reason，不改 target）。
- 白名单：kind 只有 slot-edit / block-rewrite / suggestion-insert / query / validate；append-text 等未注册 kind 被拒（NF-ACT-002）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError, envelope_from_core
from .common import Outcome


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


def _args_obj(args) -> Any:
    raw = getattr(args, "args", None)
    af = getattr(args, "args_file", None)
    if raw and af:
        raise AppError("NF-ACT-001", message="--args 与 --args-file 只能给一个", fix="二选一；也可以只给 --args-file -（stdin）")
    if af:
        try:
            raw = sys.stdin.read() if af == "-" else Path(af).read_text(encoding="utf-8")
        except OSError as exc:
            raise AppError("NF-ACT-001", message=f"args 文件读不到：{af}（{exc}）", fix="给存在的 JSON 文件路径，或 - 表示 stdin") from exc
    if raw is None:
        raise AppError("NF-ACT-001", message="缺 --args / --args-file（kind 的类型化参数 JSON）", fix='例：--args "{\"slot\":\"SLT-01\",\"text\":\"新文本\"}"')
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-ACT-001", message=f"args 不是合法 JSON：{exc}", fix="给合法 JSON 对象（如 {\"slot\":\"SLT-01\",\"text\":\"...\"}）") from exc
    if not isinstance(obj, dict):
        raise AppError("NF-ACT-001", message="args 必须是 JSON object", fix="给对象而非数组/标量")
    return obj


def _actor(args) -> dict:
    agent = (getattr(args, "actor", None) or "").strip()
    actor: dict[str, Any] = {"agent": agent}
    model = (getattr(args, "model", None) or "").strip()
    if model:
        actor["model"] = model
    provider = (getattr(args, "provider", None) or "").strip()
    if provider:
        actor["provider"] = provider
    return actor


def _diff_lines(diff: Any, limit: int = 60) -> list[str]:
    if not isinstance(diff, dict):
        return ["  diff: (无)"]
    stats = diff.get("stats") or {}
    lines = [
        f"  diff: algorithm={diff.get('algorithm')} exact={diff.get('exact')} changed={diff.get('changed')} "
        f"+{stats.get('added')} -{stats.get('removed')} ={stats.get('equal')} before_digest={diff.get('before_digest')} after_digest={diff.get('after_digest')}"
    ]
    n = 0
    for h in diff.get("hunks") or []:
        lines.append(f"  @@ -{h.get('a_start')},{h.get('a_count')} +{h.get('b_start')},{h.get('b_count')} @@")
        for ln in h.get("lines") or []:
            n += 1
            if n > limit:
                lines.append("  …（仅显示前 %d 行；完整见 --json）" % limit)
                return lines
            lines.append(f"  {ln.get('op')}{ln.get('text')}")
    return lines


def cmd_kinds(args) -> Outcome:
    res = _call("action-kinds", {})
    lines = [f"已注册 AI 动作 kind {res.get('count')} 个（白名单；其他 kind 一律 NF-ACT-002 拒）：kinds_digest={res.get('kinds_digest')}"]
    for k in res.get("kinds") or []:
        lines.append(f"  {k.get('kind')} [{'mutating' if k.get('mutating') else '只读'}] args: {k.get('required_args')} / optional {k.get('optional_args')}")
        lines.append(f"    {k.get('description')}")
    lines.append("  没有 append-text / 直接写文本 op：写文本只能走 slot-edit / block-rewrite / suggestion-insert 的 preview→apply。")
    return Outcome(result=res, human="\n".join(lines))


def _action_lines(res: dict) -> list[str]:
    lines = [
        f"AI 动作 kind={res.get('kind')} status={res.get('status')} action_id={res.get('action_id')} session_id={res.get('session_id')} seq={res.get('seq')} journaled={res.get('journaled')} read_only={res.get('read_only')}",
        f"  target={(res.get('target') or {}).get('path')} actor={(res.get('actor') or {}).get('agent')} model={(res.get('actor') or {}).get('model')} by={res.get('by')} at={res.get('created_at')}",
        f"  preview: before_digest={(res.get('preview') or {}).get('before_digest')} after_digest={(res.get('preview') or {}).get('after_digest')} changed={(res.get('preview') or {}).get('changed')}",
        f"  summary: {(res.get('preview') or {}).get('summary')}",
        f"  result_digest={res.get('result_digest')} redo_count={res.get('redo_count')} already={res.get('already')}",
    ]
    for a in (res.get("preview") or {}).get("affected") or []:
        lines.append(f"  affected: {a.get('kind')} {a.get('id')} {a.get('op')} @ {a.get('path')} before={a.get('before_digest')} after={a.get('after_digest')}")
    lines.extend(_diff_lines((res.get("preview") or {}).get("diff")))
    for ev in res.get("events") or []:
        lines.append(f"  event seq={ev.get('seq')} {ev.get('event')} at={ev.get('at')} by={ev.get('by')}")
    if res.get("rejection_reason"):
        lines.append(f"  rejected: {res.get('rejection_reason')} (at {res.get('rejected_at')})")
    return lines


def cmd_preview(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "kind": args.kind, "target": args.target, "args": _args_obj(args), "actor": _actor(args)}
    if getattr(args, "session", None):
        req["session_id"] = args.session
    if getattr(args, "goal", None):
        req["goal"] = args.goal
    if getattr(args, "at", None):
        req["at"] = args.at
    if getattr(args, "by", None):
        req["by"] = args.by
    res = _call("action-preview", req)
    lines = _action_lines(res)
    if res.get("read_only"):
        lines.append("  只读 kind：不写 journal、不建目录、不写 target（root 零变化）。")
        r = res.get("result") or {}
        if res.get("kind") == "query":
            lines.append(f"  query hits: count={r.get('count')} total={r.get('total')} truncated={r.get('truncated')}")
            for h in r.get("hits") or []:
                lines.append(f"    [{h.get('kind')}] {h.get('id')} @ {h.get('path')}: {h.get('excerpt')}")
        else:
            lines.append(f"  validate: valid={r.get('valid')} summary={json.dumps(r.get('summary'), ensure_ascii=False)}")
            for i in r.get("issues") or []:
                lines.append(f"    [{i.get('code')}] {i.get('path')}: {i.get('message')} · fix: {i.get('fix')}")
    elif res.get("status") == "previewed":
        lines.append(f"  下一步：nf action apply {res.get('action_id')} --root {root} --confirm  （target 尚未改动）")
        lines.append(f"  取消：  nf action reject {res.get('action_id')} --root {root} --reason ...")
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    if getattr(args, "action_id", None):
        req["action_id"] = args.action_id
    if getattr(args, "session", None):
        req["session_id"] = args.session
    if getattr(args, "seq", None) is not None:
        req["seq"] = args.seq
    res = _call("action-show", req)
    return Outcome(result=res, human="\n".join(_action_lines(res)))


def cmd_journal(args) -> Outcome:
    root = _root(args)
    res = _call("action-journal", {"root": str(root), "session_id": args.session_id})
    lines = [
        f"动作 journal session_id={res.get('session_id')} entries={len(res.get('entries') or [])} head_digest={res.get('head_digest')} journal_digest={res.get('journal_digest')}",
        f"  actor={(res.get('actor') or {}).get('agent')} goal={res.get('goal')} created_at={res.get('created_at')} updated_at={res.get('updated_at')}",
    ]
    for e in res.get("entries") or []:
        lines.append(f"  #{e.get('seq')} {e.get('event')} {e.get('action_id')} at={e.get('at')} by={e.get('by')} entry_digest={str(e.get('entry_digest'))[:16]}…")
    return Outcome(result=res, human="\n".join(lines))


def cmd_sessions(args) -> Outcome:
    root = _root(args)
    res = _call("action-sessions", {"root": str(root)})
    lines = [f"动作会话 {res.get('count')} 个 · invalid {len(res.get('invalid') or [])} · sessions_digest={res.get('sessions_digest')}"]
    for s in res.get("sessions") or []:
        lines.append(f"  {s.get('session_id')} entries={s.get('entry_count')} actions={s.get('action_count')} previewed={s.get('previewed')} applied={s.get('applied')} undone={s.get('undone')} rejected={s.get('rejected')} updated_at={s.get('updated_at')}")
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('path')} {i.get('code')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_replay(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "session_id": args.session_id}
    if getattr(args, "to_seq", None) is not None:
        req["to_seq"] = args.to_seq
    res = _call("action-replay", req)
    lines = [f"动作回放 session_id={res.get('session_id')} to_seq={res.get('to_seq')}/{res.get('total_seq')} ok={res.get('ok')} replay_digest={res.get('replay_digest')}"]
    for st in res.get("steps") or []:
        lines.append(f"  seq={st.get('seq')} {st.get('event')} {st.get('action_id')} target={st.get('target_path')} state_digest={st.get('state_digest')}")
    for s in res.get("states") or []:
        lines.append(f"  state {s.get('path')} replayed_digest={s.get('replayed_digest')} live_digest={s.get('live_digest')} matches_live={s.get('matches_live')} matches_journal={s.get('matches_journal')}")
    for i in res.get("issues") or []:
        lines.append(f"  [{i.get('code')}] {i.get('path')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root)}
    if getattr(args, "session", None):
        req["session_id"] = args.session
    res = _call("action-verify", req)
    lines = [f"动作账本核验 ok={res.get('ok')} checked_sessions={res.get('checked_sessions')} checked_entries={res.get('checked_entries')} verify_digest={res.get('verify_digest')}"]
    for i in res.get("issues") or []:
        lines.append(f"  [{i.get('code')}] {i.get('path')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def _write_req(args) -> dict:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "confirm": bool(getattr(args, "confirm", False))}
    if getattr(args, "action_id", None):
        req["action_id"] = args.action_id
    if getattr(args, "session", None):
        req["session_id"] = args.session
    if getattr(args, "reason", None):
        req["reason"] = args.reason
    if getattr(args, "by", None):
        req["by"] = args.by
    if getattr(args, "at", None):
        req["at"] = args.at
    return req


def cmd_apply(args) -> Outcome:
    req = _write_req(args); req["action_id"] = args.action_id
    res = _call("action-apply", req)
    lines = [f"动作已应用（target 已写，journal 已追加 apply）：{res.get('action_id')} status={res.get('status')} result_digest={res.get('result_digest')} already={res.get('already')}"]
    lines.extend(_action_lines(res))
    lines.append(f"  撤销：nf action undo {res.get('action_id')} --root {req['root']} --confirm")
    return Outcome(result=res, human="\n".join(lines))


def cmd_undo(args) -> Outcome:
    res = _call("action-undo", _write_req(args))
    lines = [f"动作已撤销（target 恢复到 before_digest，journal 追加 undo）：{res.get('action_id')} status={res.get('status')} already={res.get('already')}"]
    lines.extend(_action_lines(res))
    return Outcome(result=res, human="\n".join(lines))


def cmd_redo(args) -> Outcome:
    res = _call("action-redo", _write_req(args))
    lines = [f"动作已重做（target 回到 after_digest，journal 追加 redo）：{res.get('action_id')} status={res.get('status')} redo_count={res.get('redo_count')} already={res.get('already')}"]
    lines.extend(_action_lines(res))
    return Outcome(result=res, human="\n".join(lines))


def cmd_reject(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "action_id": args.action_id, "reason": args.reason or "", "by": args.by or "user"}
    if getattr(args, "session", None):
        req["session_id"] = args.session
    if getattr(args, "at", None):
        req["at"] = args.at
    res = _call("action-reject", req)
    lines = [f"preview 已拒绝（不改 target）：{res.get('action_id')} status={res.get('status')} reason={res.get('rejection_reason')} already={res.get('already')}"]
    lines.extend(_action_lines(res))
    return Outcome(result=res, human="\n".join(lines))


def cmd_session_undo(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {
        "root": str(root), "session_id": args.session_id, "to_seq": int(getattr(args, "to_seq", 0) or 0),
        "confirm": bool(getattr(args, "confirm", False)), "by": getattr(args, "by", None) or "user",
    }
    if getattr(args, "at", None):
        req["at"] = args.at
    res = _call("action-session-undo", req)
    lines = [
        f"会话已撤销到 seq={res.get('to_seq')}：changed={res.get('changed')} already={res.get('already')} entries_appended={res.get('entries_appended')} (before={res.get('total_seq_before')} after={res.get('total_seq_after')})",
        f"  session_id={res.get('session_id')} undone_action_ids={','.join(res.get('undone_action_ids') or []) or '(无)'} receipt_digest={res.get('receipt_digest')}",
    ]
    for s in res.get("restored_states") or []:
        lines.append(f"  restored {s.get('path')} digest={s.get('digest')}")
    return Outcome(result=res, human="\n".join(lines))
