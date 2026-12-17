"""V6-13 录制为做法 CLI（nf record start/step/stop/cancel/status/show/list/edit/remove/restore/recompile/check/replay/save）。

薄控制面：全部动作走同一组 core recording-* op（nf-recipe-recording/1）。
start/step/stop/cancel/decide/recompile 由 core 写 <root>/recordings/<rec_id>.json（+ active.json）；
check/replay 是只读 core op（replay 更新后的草案由本 CLI 落盘，同 induction-check 惯例）；
save 走 --confirm，写新 recipes/specs/graphs + derived_from{kind:"recipe-recording"}，旧对象不变。
敏感字段只显示 [redacted]；任何错误/输出不含敏感值原文。
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError
from ..io_utils import read_json, write_json_atomic
from .common import Outcome, now_iso


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("NFSTUDIO_HOME")
    if env and env.strip():
        return Path(env).expanduser().resolve()
    local = os.environ.get("LOCALAPPDATA")
    if local and local.strip():
        return (Path(local) / "NFStudio").resolve()
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg and xdg.strip():
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _recordings_dir(root: Path) -> Path:
    return root / "recordings"


def _draft_path(root: Path, rec_id: str) -> Path:
    return _recordings_dir(root) / f"{rec_id}.json"


def _active_id(root: Path) -> str | None:
    p = _recordings_dir(root) / "active.json"
    if not p.is_file():
        return None
    try:
        d = read_json(p)
    except Exception:  # noqa: BLE001
        return None
    rid = d.get("recording_id") if isinstance(d, dict) else None
    return rid if isinstance(rid, str) and rid else None


def _show(root: Path, rec_id: str) -> dict:
    return core.call_ok("recording-show", {"root": str(root), "recording_id": rec_id})


def _parse_json_or_str(raw: str) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def _kv(items: list[str], what: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items or []:
        if "=" not in item:
            raise AppError("NF-REC-001", message=f"{what} 需要 NAME=VALUE 形式: {item[:40]!r}", fix=f"例：--{what.lower()} tone=formal")
        k, v = item.split("=", 1)
        k = k.strip()
        if not k:
            raise AppError("NF-REC-001", message=f"{what} 的 NAME 不能为空", fix=f"例：--{what.lower()} tone=formal")
        out[k] = v
    return out


def _short(h: Any, n: int = 10) -> str:
    x = str(h or "")
    return x[:n]


def _step_line(st: dict) -> str:
    ex = st.get("exposure", "public")
    pv = st.get("preview", "")
    tag = ""
    if st.get("status") == "removed":
        tag = " · REMOVED（不参与回放）"
    elif st.get("status") == "edited":
        tag = " · edited"
    mark = "🔒 " if ex != "public" else ""
    return (
        f"  #{st.get('seq')} [{st.get('action')}] {st.get('label')}{tag}\n"
        f"      target={st.get('target')}\n"
        f"      结果: {mark}{pv} · exposure={ex} · before={_short(st.get('before_digest'))}… → after={_short(st.get('after_digest'))}…"
    )


def _human_draft(d: dict, root: Path | None = None) -> str:
    st = str(d.get("state"))
    steps = d.get("steps") or []
    banner = f"● 录制中 · {len(steps)} 步" if st == "recording" else f"○ {st} · {len(steps)} 步（已停止/已冻结）" if st in ("stopped", "compiled", "replay_ok", "replay_failed") else f"✕ {st} · {len(steps)} 步"
    base = (d.get("source") or {}).get("base_snapshot") or {}
    slot_names = sorted((base.get("slots") or {}).keys())
    lines = [
        banner,
        f"录制 {d.get('id')} · {d.get('title')} · recording_digest={d.get('recording_digest')}",
        f"base_state_digest={(d.get('source') or {}).get('base_state_digest')} · 基准槽位 {len(slot_names)} 个"
        + (f"（{', '.join(slot_names)}）" if slot_names else "")
        + f" · 基准参数 {len(base.get('parameters') or {})} 个",
    ]
    orf = (d.get("source") or {}).get("order_ref")
    if isinstance(orf, dict):
        lines.append(f"order_ref: {orf.get('order_id')}@{orf.get('revision')} · canonical_digest={orf.get('canonical_digest')}")
    if not steps:
        lines.append("步骤: （还没有录到步骤——用 nf record step <rec_id> --action ... 记录语义动作）")
    else:
        lines.append("步骤:")
        for s in steps:
            lines.append(_step_line(s))
    red = d.get("redactions") or []
    if red:
        lines.append("敏感脱敏登记（原文不入录制/错误/recipe）: " + ", ".join(
            f"seq={r.get('seq')}:{r.get('field')}({r.get('exposure')})" for r in red))
    rep = d.get("replay")
    if isinstance(rep, dict):
        lines.append(
            "回放: ok=%s · fresh_root=%s · final=%s · expected=%s"
            % (rep.get("ok"), rep.get("fresh_root"), rep.get("final_digest"), rep.get("expected_final_digest"))
        )
        for row in rep.get("steps") or []:
            ok = "match" if row.get("match") else row.get("status", "mismatch")
            lines.append(f"  #{row.get('seq')} [{row.get('action')}] {ok} · actual_after={_short(row.get('actual_after'))}…")
        fail = rep.get("failure")
        if isinstance(fail, dict):
            lines.append(
                f"  失败 seq={fail.get('seq')} code={fail.get('code')} · expected={fail.get('expected')} · actual={fail.get('actual')}\n"
                f"  message: {fail.get('message')}\n  fix: {fail.get('fix')}"
            )
    if d.get("recipe"):
        r = d["recipe"]
        lines.append(f"已保存做法: {r.get('id')} v{r.get('version')} · digest={r.get('digest')}")
    if root is not None:
        lines.append(f"草案: {_draft_path(root, str(d.get('id')))}")
    if st == "recording":
        lines.append("提示: 录制中可继续 nf record step；停止用 nf record stop；取消/丢弃用 nf record cancel（已录不生效）。")
    elif st == "stopped":
        lines.append("提示: 审阅可用 edit/remove/restore；改后 recompile 重算期望 → replay；replay_ok 后 save --confirm。")
    lines.append("敏感字段（api_key/password/token/secret 等）只记 [redacted] + value_digest，不写原文。")
    return "\n".join(lines)


def _human_check(rep: dict) -> str:
    lines = [
        f"校验 {rep.get('recording_id')} · verdict={rep.get('verdict')} ok={rep.get('ok')} state={rep.get('state')}",
        f"recording_digest={rep.get('recording_digest')}",
        f"chain_ok={rep.get('chain_ok')} dependencies_ok={rep.get('dependencies_ok')} digest_ok={rep.get('digest_ok')} base_ok={rep.get('base_ok')}",
        "步骤统计: " + json.dumps(rep.get("summary"), ensure_ascii=False),
    ]
    for it in rep.get("issues") or []:
        lines.append(f"  issue {it.get('code')} · seq={it.get('seq', '-')} · {it.get('path')} · {it.get('message')} · fix: {it.get('fix')}")
    for dp in rep.get("dependencies") or []:
        lines.append(f"  dependency: 第 {dp.get('seq')} 步需要 {dp.get('what')}（缺失来源 seq={dp.get('needs_seq')}）")
    if rep.get("ok"):
        lines.append("完整性校验通过：下一步 nf record replay <rec_id>（或先 recompile 重算期望）。")
    return "\n".join(lines)


def _human_replay(report: dict, draft: dict, root: Path) -> str:
    lines = [
        f"回放 {report.get('recording_id')} · ok={report.get('ok')} · fresh_root={report.get('fresh_root')}",
        f"base_digest={report.get('base_digest')} · expected_final={report.get('expected_final_digest')} · final={report.get('final_digest')}",
        f"replay_digest={report.get('replay_digest')} · state={draft.get('state')} · recording_digest={draft.get('recording_digest')}",
    ]
    for row in report.get("steps") or []:
        mark = "match" if row.get("match") else row.get("status", "mismatch")
        lines.append(
            f"  #{row.get('seq')} [{row.get('action')}] {mark} · expected_after={row.get('expected_after')} · actual_after={row.get('actual_after')}"
        )
    fail = report.get("failure")
    if isinstance(fail, dict):
        lines.append(
            f"回放失败 seq={fail.get('seq')} code={fail.get('code')}\n"
            f"  expected={fail.get('expected')}\n  actual={fail.get('actual')}\n  message: {fail.get('message')}\n  fix: {fail.get('fix')}"
        )
    elif report.get("ok"):
        lines.append("回放通过：可 nf record save <rec_id> --confirm 保存为新做法；或继续 edit/remove 再审阅。")
    return "\n".join(lines)


# ---------------------------------------------------------------- commands


def cmd_record_start(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {
        "root": str(root),
        "at": getattr(args, "at", None) or now_iso(),
        "nonce": getattr(args, "nonce", None) or secrets.token_hex(6),
    }
    if getattr(args, "title", None):
        req["title"] = args.title
    oid = getattr(args, "order", None)
    if oid:
        # 从 <root>/orders 读生产单快照（可选 --revision 读 revisions/<id>/r<N>.json）
        rev = getattr(args, "revision", None)
        if rev is not None:
            op = root / "orders" / "revisions" / oid / f"r{rev}.json"
        else:
            op = root / "orders" / f"{oid}.json"
        if not op.is_file():
            raise AppError("NF-REC-014", message=f"order 不存在：{op}", fix="检查 --order / --revision / --root", path=str(op))
        try:
            order = read_json(op)
        except Exception as exc:  # noqa: BLE001
            raise AppError("NF-REC-014", message=f"order 不是合法 JSON：{exc}", fix="检查 order 文件", path=str(op)) from exc
        req["order"] = order
    if getattr(args, "recipe", None):
        from . import recipe_card_cmd

        recipe, _origin = recipe_card_cmd.load_recipe(root, args.recipe)
        req["recipe"] = recipe
    slots = _kv(getattr(args, "slot", None) or [], "SLOT")
    if slots:
        req["slots"] = slots
    params = _kv(getattr(args, "param", None) or [], "PARAM")
    if params:
        req["parameters"] = {k: _parse_json_or_str(v) for k, v in params.items()}
    draft = core.call_ok("recording-start", req)
    return Outcome(result=draft, human=_human_draft(draft, root))


def cmd_record_step(args) -> Outcome:
    root = _root(args)
    rid = args.recording_id
    action = args.action
    if action in ("slot.set", "slot.edit"):
        if not args.slot or args.value is None:
            raise AppError("NF-REC-001", message=f"{action} 需要 --slot 与 --value", fix="nf record step <rec_id> --action slot.set --slot audience --value '开发团队'")
        inp: dict[str, Any] = {"slot": args.slot, "value": args.value}
    elif action == "param.set":
        if not args.param or args.value is None:
            raise AppError("NF-REC-001", message="param.set 需要 --param 与 --value", fix="nf record step <rec_id> --action param.set --param tone --value formal")
        inp = {"param": args.param, "value": _parse_json_or_str(args.value)}
    elif action == "assemble":
        inp = {}
    elif action == "export":
        inp = {"format": args.format or "md"}
    else:
        raise AppError("NF-REC-002", message=f"动作不在白名单：{action!r}", fix="只允许 slot.set/slot.edit/param.set/assemble/export")
    req: dict[str, Any] = {"root": str(root), "recording_id": rid, "action": action, "input": inp}
    if getattr(args, "label", None):
        req["label"] = args.label
    draft = core.call_ok("recording-step", req)
    st = (draft.get("steps") or [])[-1]
    human = (
        f"已录制第 {st.get('seq')} 步 · [{st.get('action')}] {st.get('label')} · exposure={st.get('exposure')} · preview={st.get('preview')}\n"
        f"before={st.get('before_digest')} → after={st.get('after_digest')} · entry_digest={st.get('entry_digest')}"
        + ("\n（敏感字段：原文未写入录制；只记 value_digest 承诺）" if st.get("exposure") != "public" else "")
    )
    return Outcome(result=draft, human=human)


def _rec_id(args, root: Path) -> str:
    rid = getattr(args, "recording_id", None)
    if rid:
        return rid
    active = _active_id(root)
    if not active:
        raise AppError("NF-REC-014", message="没有进行中的录制（recording_id 未给且无 active）", fix="先 nf record start，或显式给 rec_id")
    return active


def cmd_record_stop(args) -> Outcome:
    root = _root(args)
    rid = args.recording_id
    draft = core.call_ok("recording-stop", {"root": str(root), "recording_id": rid, "at": getattr(args, "at", None) or now_iso()})
    return Outcome(result=draft, human=_human_draft(draft, root))


def cmd_record_cancel(args) -> Outcome:
    root = _root(args)
    draft = core.call_ok("recording-cancel", {"root": str(root), "recording_id": args.recording_id})
    return Outcome(result=draft, human=_human_draft(draft, root) + "\n已取消（rejected）：已录步骤保留审计、不参与回放/保存。")


def cmd_record_status(args) -> Outcome:
    root = _root(args)
    rid = _rec_id(args, root)
    draft = _show(root, rid)
    return Outcome(result=draft, human=_human_draft(draft, root))


def cmd_record_show(args) -> Outcome:
    root = _root(args)
    draft = _show(root, args.recording_id)
    return Outcome(result=draft, human=_human_draft(draft, root))


def cmd_record_list(args) -> Outcome:
    root = _root(args)
    rows = []
    ddir = _recordings_dir(root)
    if ddir.is_dir():
        for f in sorted(ddir.glob("rec_*.json")):
            try:
                d = read_json(f)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(d, dict) and d.get("schema") == "nf-recipe-recording/1":
                rows.append({"id": d.get("id"), "state": d.get("state"), "title": d.get("title"),
                             "steps": len(d.get("steps") or []), "recording_digest": d.get("recording_digest"),
                             "recipe": (d.get("recipe") or {}).get("id") if isinstance(d.get("recipe"), dict) else None,
                             "path": f.relative_to(root).as_posix()})
    res = {"schema": "nf-record-list/1", "root": str(root), "count": len(rows), "recordings": rows}
    human = "\n".join(
        f"{r['id']} · {r['state']} · {r['steps']} 步 · {r['title']} · recipe={r['recipe']} · {r['path']}" for r in rows
    ) or "没有录制草案"
    return Outcome(result=res, human=human)


def _decide(args, action: str, extra: dict[str, Any] | None = None) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "recording_id": args.recording_id, "seq": args.seq, "action": action}
    if extra:
        req.update(extra)
    draft = core.call_ok("recording-decide", req)
    st = next((s for s in (draft.get("steps") or []) if s.get("seq") == args.seq), {})
    human = _human_draft(draft, root) + f"\n已 {action} 第 {args.seq} 步 → status={st.get('status')}；回放结果已清空，需重新 check/replay。"
    return Outcome(result=draft, human=human)


def cmd_record_edit(args) -> Outcome:
    root = _root(args)
    draft = _show(root, args.recording_id)
    step = next((s for s in (draft.get("steps") or []) if s.get("seq") == args.seq), None)
    if step is None:
        raise AppError("NF-REC-004", message=f"步骤 seq={args.seq} 不存在", fix="先 nf record show 看 seq")
    extra: dict[str, Any] = {}
    if getattr(args, "label", None):
        extra["label"] = args.label
    if getattr(args, "value", None) is not None:
        # param 值先按 JSON 解析（与 param.set 一致），slot 值保持字符串
        val = getattr(args, "value")
        extra["value"] = _parse_json_or_str(val) if step.get("action") == "param.set" else val
    if getattr(args, "format", None):
        extra["format"] = args.format
    if not extra:
        raise AppError("NF-REC-004", message="edit 需要至少一个 --label/--value/--format", fix="如 nf record edit <rec_id> 2 --label '设置语气'")
    return _decide(args, "edit", extra)


def cmd_record_remove(args) -> Outcome:
    return _decide(args, "remove")


def cmd_record_restore(args) -> Outcome:
    return _decide(args, "restore")


def cmd_record_recompile(args) -> Outcome:
    root = _root(args)
    draft = core.call_ok("recording-recompile", {"root": str(root), "recording_id": args.recording_id})
    return Outcome(result=draft, human=_human_draft(draft, root) + "\n已按当前 kept 步骤重算期望（state=compiled）；下一步 nf record replay。")


def cmd_record_check(args) -> Outcome:
    root = _root(args)
    env = core.call("recording-check", {"root": str(root), "recording_id": args.recording_id})
    if env.get("ok") is not True:
        err = env.get("error") or {}
        raise AppError(err.get("code") or "NF-REC-012", message=err.get("message"), fix=err.get("fix"), path=err.get("path"), result=env.get("result"))
    report = env["result"]
    if not report.get("ok"):
        issues = report.get("issues") or []
        first = issues[0] if issues else {"code": "NF-REC-005", "message": "完整性校验未通过", "fix": "看 issues"}
        raise AppError(first.get("code") or "NF-REC-005", message=first.get("message"), fix=first.get("fix"),
                       path=first.get("path"), result=report)
    return Outcome(result=report, human=_human_check(report))


def cmd_record_replay(args) -> Outcome:
    root = _root(args)
    env = core.call("recording-replay", {"root": str(root), "recording_id": args.recording_id})
    if env.get("ok") is not True:
        err = env.get("error") or {}
        raise AppError(err.get("code") or "NF-REC-012", message=err.get("message"), fix=err.get("fix"), path=err.get("path"), result=env.get("result"))
    res = env["result"]
    report = res["report"]
    draft = res["draft"]
    # 落盘 replay 结果（同 check 惯例由控制面写；core replay 只读）
    write_json_atomic(_draft_path(root, str(draft["id"])), draft, canonical=True)
    if not report.get("ok"):
        fail = report.get("failure") or {}
        raise AppError(
            fail.get("code") or "NF-REC-011",
            message=fail.get("message") or "回放不一致",
            fix=fail.get("fix") or "看 report.failure",
            result=report,
        )
    return Outcome(result=report, human=_human_replay(report, draft, root))


def cmd_record_save(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "recording_id": args.recording_id, "confirm": bool(getattr(args, "confirm", False))}
    if getattr(args, "expect_digest", None):
        req["expect_digest"] = args.expect_digest
    res = core.call_ok("recording-save", req)
    lines = [
        f"已保存新做法：recipe={res['recipe']['id']} v{res['recipe']['version']} · digest={res['recipe']['digest']}",
        f"recording_id={res.get('recording_id')} · recording_digest={res.get('recording_digest')} · already_saved={res.get('already_saved')}",
        f"spec={res['spec']['id']} · graph={res['graph']['id']}",
        f"新对象：{res['recipe']['path']} · {res['spec']['path']} · {res['graph']['path']}",
        f"下一单：nf recipe start {res['recipe']['id']} --root <root> --spec <root>/{res['spec']['path']} [--at ISO] [--json]",
        f"做法卡：nf recipe card {res['recipe']['id']} --root <root> --json",
        "旧 order/recipe 未被改写；新 recipe.derived_from.kind=recipe-recording 指 recording_digest/base_state_digest。",
    ]
    return Outcome(result=res, human="\n".join(lines))
