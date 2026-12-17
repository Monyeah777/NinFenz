"""V6-53 CCOS 离线任务包 CLI：`nf task-package export/inspect/verify/list/run-result/import-result/confirm/result-show/result-verify/result-list`。

- export（写 op，需 --confirm --reason）：从已复核的 V6-45 任务 + V6-48 上下文 + 画像 + 输入文件生成确定性 zip（manifest.json + payload/… + manifest.files sha256）；默认 <root>/task-packages/<package_id>.zip。
- inspect/verify/list（只读）：查看 manifest/entries；verify 逐项复算 package_digest/files/task/profile/context/inputs（ok=false 仍 exit 0 + issues）；list 扫 <root>/task-packages。
- run-result（只读）：把已复核 V6-51 local-run 转成 nf-task-result/1（status=completed、human_confirm=null；不写盘）。
- import-result（写 op，需 --confirm --reason）：读取 zip + 外部 result，校验包/任务/上下文摘要与 output_schema/constraints/acceptance/约束包；不符拒收零写；通过存 <root>/task-results/<result_id>.json，status=pending_confirmation（不是 confirmed）。
- confirm（写 op，需 --confirm --reason 且 --by 必填）：独立人工确认；写 <root>/task-confirmations/<result_id>.json + 结果 status=confirmed/human_confirm；机器/模型/自动身份被拒；确认永久保留，不可改签。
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


def _opt_root(args) -> str | None:
    explicit = getattr(args, "root", None)
    return str(Path(explicit).expanduser().resolve()) if explicit else None


def _call(op: str, req: dict) -> Any:
    env = core.call(op, req)
    err = envelope_from_core(env)
    if err is not None:
        raise err
    return env.get("result")


def _read_json_file(path: str, what: str) -> Any:
    try:
        raw = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-OTP-001", message=f"{what} 文件读不到：{path}（{exc}）", fix=f"给存在的 JSON 文件路径（{what}），或 - 表示 stdin") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-OTP-001", message=f"{what} 不是合法 JSON：{exc}", fix=f"给合法 JSON（{what}）") from exc


def _zip_req(args, req: dict) -> None:
    if getattr(args, "zip", None):
        req["zip"] = args.zip
    if getattr(args, "package_id", None):
        req["package_id"] = args.package_id


def _export_lines(r: dict) -> list[str]:
    m = r.get("manifest") or {}
    return [
        f"离线任务包 {r.get('package_id')} · package_digest={r.get('package_digest')} · version={m.get('version')} · already={r.get('already')}",
        f"  task={r.get('task_id')} digest={r.get('task_digest')}",
        f"  context={r.get('context_id')} digest={r.get('context_digest')} · profile={r.get('profile_id')} digest={r.get('profile_digest')}",
        f"  zip={r.get('zip_path')} sha256={r.get('zip_sha256')} bytes={r.get('zip_bytes')} · files={r.get('file_count')} inputs={r.get('input_count')}",
        f"  files: {', '.join(f.get('path', '') + '[' + f.get('role', '') + ']' for f in m.get('files') or [])}",
        f"  at={r.get('at')} by={r.get('by')} reason={r.get('reason')} · export_digest={r.get('export_digest')}",
    ]


def cmd_export(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "task_id": args.task_id, "call_id": args.call_id, "confirm": bool(args.confirm), "reason": args.reason, "by": args.by}
    if args.at:
        req["at"] = args.at
    if args.profile:
        req["profile"] = _read_json_file(args.profile, "profile")
    inputs = list(args.input or [])
    if args.input_name:
        if len(inputs) != 1:
            raise AppError("NF-OTP-001", message="--input-name 只能和恰好一个 --input 一起用", fix="给一个 --input FILE --input-name NAME；多个输入用默认文件名")
        inputs = [{"path": inputs[0], "name": args.input_name}]
    if inputs:
        req["inputs"] = inputs
    if args.out:
        req["out"] = args.out
    res = _call("task-package-export", req)
    return Outcome(result=res, human="\n".join(["已导出可携带离线任务包（zip）："] + _export_lines(res)))


def _inspect_req(args) -> dict:
    req: dict[str, Any] = {}
    rt = _opt_root(args)
    if rt:
        req["root"] = rt
    _zip_req(args, req)
    return req


def cmd_inspect(args) -> Outcome:
    res = _call("task-package-inspect", _inspect_req(args))
    s = res.get("summary") or {}
    lines = [
        f"离线任务包检查 ok=True · zip={res.get('zip_path')} sha256={res.get('zip_sha256')} bytes={res.get('zip_bytes')}",
        f"  {s.get('package_id')} · package_digest={s.get('package_digest')} · version={s.get('version')} · created_at={s.get('created_at')}",
        f"  task={s.get('task_id')} digest={s.get('task_digest')} · context={s.get('context_id')} call_id={s.get('context_call_id')} digest={s.get('context_digest')}",
        f"  profile={s.get('profile_id')} digest={s.get('profile_digest')} · files={s.get('file_count')} inputs={s.get('input_count')} total_bytes={s.get('total_bytes')}",
        "  manifest.files:",
    ]
    for f in (res.get("manifest") or {}).get("files") or []:
        lines.append(f"    {f.get('role')}: {f.get('path')} bytes={f.get('bytes')} sha256={f.get('digest')}")
    lines.append("  zip entries:")
    for e in res.get("entries") or []:
        lines.append(f"    {e.get('role') or 'UNEXPECTED'}: {e.get('path')} bytes={e.get('bytes')}")
    lines.append(f"  inspect_digest={res.get('inspect_digest')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = _call("task-package-verify", _inspect_req(args))
    lines = [
        f"离线任务包复核 ok={res.get('ok')} · zip={res.get('zip_path')} sha256={res.get('zip_sha256')} bytes={res.get('zip_bytes')}",
        f"  package_id={res.get('package_id')} package_digest={res.get('package_digest')} recomputed={res.get('recomputed_package_digest')}",
        f"  task_digest={res.get('task_digest')} recomputed={res.get('recomputed_task_digest')}",
        f"  context_digest={res.get('context_digest')} recomputed={res.get('recomputed_context_digest')} · profile_digest={res.get('profile_digest')} recomputed={res.get('recomputed_profile_digest')}",
        f"  files_checked={res.get('files_checked')} inputs_checked={res.get('inputs_checked')} · verify_digest={res.get('verify_digest')}",
    ]
    for i in res.get("inputs") or []:
        lines.append(f"    input {i.get('name')}: {i.get('path')} bytes={i.get('bytes')} sha256={i.get('digest')} ok={i.get('ok')}")
    for i in res.get("issues") or []:
        lines.append(f"  [ISSUE] {i.get('code')} @ {i.get('path')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = _call("task-package-list", {"root": str(_root(args))})
    lines = [f"已存离线任务包 {res.get('count')} 个 · invalid {len(res.get('invalid') or [])} · list_digest={res.get('list_digest')}"]
    for p in res.get("packages") or []:
        lines.append(f"  {p.get('package_id')} · digest={p.get('package_digest')} · task={p.get('task_id')} · context={p.get('context_id')} · zip={p.get('zip_path')} bytes={p.get('zip_bytes')} sha256={p.get('zip_sha256')} files={p.get('file_count')}")
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('path')} · {i.get('code')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_run_result(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "run_id": args.run_id}
    _zip_req(args, req)
    res = _call("task-package-run-result", req)
    lines = [
        f"由本地运行生成机器结果（未写盘、未人工确认）：{res.get('id')} · status={res.get('status')} · human_confirm=null",
        f"  result_digest={res.get('result_digest')} · output_digest={res.get('output_digest')}",
        f"  package={res.get('package_id')} digest={res.get('package_digest')} · task_digest={res.get('task_digest')} · context_digest={res.get('context_digest')}",
        f"  provider={res.get('provider')} model={res.get('model')} usage={json.dumps(res.get('usage') or {}, ensure_ascii=False, sort_keys=True)}",
        f"  output={json.dumps(res.get('output'), ensure_ascii=False, sort_keys=True)}",
        "  说明：status=completed 是外部机器结果；只有显式 `nf task-package confirm` 才能把它变成 confirmed。",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_import_result(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "confirm": bool(args.confirm), "reason": args.reason, "by": args.by}
    if args.at:
        req["at"] = args.at
    _zip_req(args, req)
    if args.result_file:
        req["result"] = _read_json_file(args.result_file, "result")
    elif args.result:
        try:
            req["result"] = json.loads(args.result)
        except json.JSONDecodeError as exc:
            raise AppError("NF-OTP-040", message=f"--result 不是合法 JSON：{exc}", fix="给 nf-task-result/1 JSON 字符串或文件（ --result-file FILE|- ）") from exc
    else:
        raise AppError("NF-OTP-001", message="import-result 需要 --result-file（外部 runner 写出的 JSON）或 --result（JSON 字符串）", fix="加 --result-file result.json（- 从 stdin 读）")
    res = _call("task-package-import-result", req)
    lines = [
        f"已导入离线任务结果 {res.get('result_id')} · accepted={res.get('accepted')} · already={res.get('already')} · status={res.get('status')}",
        f"  human_confirmed={res.get('human_confirmed')} · human_confirm={json.dumps(res.get('human_confirm'), ensure_ascii=False)}",
        f"  result_digest={res.get('result_digest')} · output_digest={res.get('output_digest')} · package_digest={res.get('package_digest')}",
        f"  task_digest={res.get('task_digest')} · context_digest={res.get('context_digest')} · path={res.get('result_path')}",
        "  注意：accepted=true 只表示摘要/包/输出校验通过并已保存；未人工确认前 status=pending_confirmation、human_confirmed=false，不能当作 confirmed。",
        f"  import_digest={res.get('import_digest')}",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_confirm(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "result_id": args.result_id, "by": args.by, "reason": args.reason, "confirm": bool(args.confirm)}
    if args.at:
        req["at"] = args.at
    res = _call("task-package-confirm", req)
    hc = res.get("human_confirm") or {}
    lines = [
        f"已人工确认结果 {res.get('result_id')} · status={res.get('status')} · already={res.get('already')}",
        f"  confirmed_by={hc.get('confirmed_by')} · at={hc.get('at')} · reason={hc.get('reason')} · confirm_digest={hc.get('confirm_digest')}",
        f"  confirmation_path={res.get('confirmation_path')} · result_digest={res.get('result_digest')} · receipt_digest={res.get('receipt_digest')}",
        "  人的确认永久保留：重复 import 不会降级，改签/覆盖被拒（NF-OTP-047）。",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_result_show(args) -> Outcome:
    res = _call("task-package-result-show", {"root": str(_root(args)), "result_id": args.result_id})
    lines = [
        f"结果 {res.get('id')} · status={res.get('status')} · result_digest={res.get('result_digest')}",
        f"  package={res.get('package_id')} digest={res.get('package_digest')} · task={res.get('task_id')} digest={res.get('task_digest')} · context={res.get('context_id')} digest={res.get('context_digest')}",
        f"  provider={res.get('provider')} model={res.get('model')} usage={json.dumps(res.get('usage') or {}, ensure_ascii=False, sort_keys=True)}",
        f"  output_digest={res.get('output_digest')} · output={json.dumps(res.get('output'), ensure_ascii=False, sort_keys=True)}",
        f"  human_confirm={json.dumps(res.get('human_confirm'), ensure_ascii=False)}",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_result_verify(args) -> Outcome:
    req: dict[str, Any] = {}
    if args.result_file:
        req["result"] = _read_json_file(args.result_file, "result")
    elif args.result:
        try:
            req["result"] = json.loads(args.result)
        except json.JSONDecodeError as exc:
            raise AppError("NF-OTP-040", message=f"--result 不是合法 JSON：{exc}") from exc
    else:
        req["root"] = str(_root(args))
        if not args.result_id:
            raise AppError("NF-OTP-001", message="result-verify 需要 --result-id 或 --result-file/--result", fix="加 --result-id otr_… 或 --result-file result.json")
        req["result_id"] = args.result_id
    res = _call("task-package-result-verify", req)
    lines = [
        f"结果复核 ok={res.get('ok')} · source={res.get('source')} · result_id={res.get('result_id')} · status={res.get('status')} · human_confirmed={res.get('human_confirmed')}",
        f"  result_digest={res.get('result_digest')} recomputed={res.get('recomputed_result_digest')}",
        f"  output_digest={res.get('output_digest')} recomputed={res.get('recomputed_output_digest')}",
        f"  confirm_digest={res.get('confirm_digest')} recomputed={res.get('recomputed_confirm_digest')} · confirmation_path={res.get('confirmation_path')}",
        f"  verify_digest={res.get('verify_digest')}",
    ]
    for i in res.get("issues") or []:
        lines.append(f"  [ISSUE] {i.get('code')} @ {i.get('path')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_result_list(args) -> Outcome:
    res = _call("task-package-result-list", {"root": str(_root(args))})
    lines = [f"已导入任务结果 {res.get('count')} 条 · invalid {len(res.get('invalid') or [])} · list_digest={res.get('list_digest')}"]
    for r in res.get("results") or []:
        c = f" confirmed_by={r.get('confirmed_by')} confirmed_at={r.get('confirmed_at')}" if r.get("human_confirmed") else " 待人工确认"
        lines.append(f"  {r.get('result_id')} · status={r.get('status')}{c} · package={r.get('package_id')} · task={r.get('task_id')} · output_digest={r.get('output_digest')} · path={r.get('path')}")
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('path')} · {i.get('code')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))
