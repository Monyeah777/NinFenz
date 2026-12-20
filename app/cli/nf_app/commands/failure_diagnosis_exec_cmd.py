"""V7-21 failure-diagnose execute/retry CLI：经诊断核验后真实调用 V7-14 debug_session edit/step（纯 Python）。"""
from __future__ import annotations

from .. import failure_diagnosis_exec as fde
from .common import Outcome
from .debug_session_cmd import _parse_json_arg, _parse_slots
from .failure_diagnosis_cmd import _root


def _lines(action: str, fd_id: str, res: dict) -> list[str]:
    s = res["session"]
    changes = res.get("edit") or {}
    lines = ["failure-diagnose " + action + " ✓ · diagnosis=" + fd_id + " · 真实调用 debug_session." + ("edit" if action == "execute" else "step")
             + " · session=" + res["session_id"] + " · action=" + res["action"]
             + " · revision=" + str(s["revision"]) + " · status=" + s["status"]
             + " · cursor=" + str(s["cursor"]) + " · ok=" + str(res.get("ok")).lower()]
    if action == "execute":
        lines.append("  at=" + str(changes.get("at_step_id")) + " · params_after=" + str(changes.get("params_after") is not None)
                     + " · edited_slots=" + ",".join(sorted((changes.get("slots_after") or {}).keys())))
    lines.append("  旧 attempt/步骤记录保留在 session.history；源计划未改。旧诊断因会话字节变化而 stale，需重新 failure-diagnose diagnose 才能再次执行/重试。")
    return lines


def cmd_execute(args) -> Outcome:
    params = _parse_json_arg(args.params, "params") if getattr(args, "params", None) is not None else None
    slots = _parse_slots(getattr(args, "slot", None))
    res = fde.execute_fix(_root(args), getattr(args, "diagnosis_id", None), params=params, slots=slots,
                          confirm=bool(getattr(args, "confirm", False)))
    return Outcome(result=res, human="\n".join(_lines("execute", str(getattr(args, "diagnosis_id", "")), res)))


def cmd_retry(args) -> Outcome:
    res = fde.retry_step(_root(args), getattr(args, "diagnosis_id", None),
                         confirm=bool(getattr(args, "confirm", False)))
    return Outcome(result=res, human="\n".join(_lines("retry", str(getattr(args, "diagnosis_id", "")), res)))
