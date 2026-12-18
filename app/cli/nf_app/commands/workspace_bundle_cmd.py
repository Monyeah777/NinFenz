"""V6-59 工作区可携带包 CLI：`nf workspace-bundle export/import/list/show/verify`。

- export（写 op，需 --confirm --reason）：按 --root + ORDER_ID 锚定生产单依赖闭包，收集 生产单/做法/可解析 spec/graph/template/输入/run/锁/历史报告，写 manifest.json + payload/… 确定性 zip；默认 <root>/workspace-bundles/<bundle_id>.zip。
- import（写 op，需 --confirm --reason）：校验另一机 zip（sha256/bytes/manifest_digest/逐文件/安全 zip）→ 按 root_path 恢复到目标 root；同内容幂等 already=true；不同内容冲突拒收零写；missing 非空 → status=incomplete、ready_for_continue=false（不冒充 ready）。
- show/verify/list（只读）：读 manifest / 逐文件复核（verify 对已导入 bundle_id 还复核恢复后的文件）；坏包/被改/缺件/无关文件都有可读 issues。
"""
from __future__ import annotations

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


def _missing_lines(missing: list, indent: str = "    ") -> list[str]:
    out: list[str] = []
    for m in missing or []:
        slot = f" slot={m.get('slot')}" if m.get("slot") else ""
        ref = f" ref={m.get('ref')}" if m.get("ref") else ""
        exp = f" expected={m.get('expected_digest')}" if m.get("expected_digest") else ""
        act = f" actual={m.get('actual_digest')}" if m.get("actual_digest") else ""
        out.append(f"{indent}[MISSING] kind={m.get('kind')}{ref}{slot} reason={m.get('reason')} needed_by={m.get('needed_by')}{exp}{act}")
    return out


def cmd_export(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "order_id": args.order_id, "confirm": bool(args.confirm),
                           "reason": args.reason, "by": args.by}
    if args.out:
        req["out"] = str(Path(args.out).expanduser().resolve())
    if args.project_id:
        req["project_id"] = args.project_id
    if args.project_name:
        req["project_name"] = args.project_name
    if args.at:
        req["at"] = args.at
    res = _call("workspace-bundle-export", req)
    roles = res.get("included_roles") or {}
    lines = [
        f"已导出工作区可携带包 {res.get('bundle_id')} · manifest_digest={res.get('manifest_digest')} · already={res.get('already')}",
        f"  project={((res.get('project') or {}).get('id'))} name={((res.get('project') or {}).get('name'))} · order={res.get('order_id')}",
        f"  zip={res.get('zip_path')} sha256={res.get('zip_sha256')} bytes={res.get('zip_bytes')} · files={res.get('file_count')}",
        "  included_roles: " + ", ".join(f"{k}={v}" for k, v in roles.items()),
        f"  complete={res.get('complete')} ready_for_continue={res.get('ready_for_continue')} · missing={res.get('missing_count')} external_refs={res.get('external_ref_count')}",
    ]
    lines += _missing_lines(res.get("missing") or [])
    if not res.get("complete"):
        lines.append("  注意：包不完整（missing 非空）；导入后 status=incomplete、ready_for_continue=false，不能冒充可续跑。")
    lines.append(f"  at={res.get('at')} by={res.get('by')} reason={res.get('reason')} · export_digest={res.get('export_digest')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_import(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "zip": str(Path(args.zip).expanduser().resolve()),
                           "confirm": bool(args.confirm), "reason": args.reason, "by": args.by}
    if args.at:
        req["at"] = args.at
    res = _call("workspace-bundle-import", req)
    lines = [
        f"已导入工作区可携带包 {res.get('bundle_id')} · accepted={res.get('accepted')} already={res.get('already')} · status={res.get('status')}",
        f"  complete={res.get('complete')} ready_for_continue={res.get('ready_for_continue')} continuable={res.get('continuable')} · manifest_digest={res.get('manifest_digest')}",
        f"  project={((res.get('project') or {}).get('id'))} · order={((res.get('order') or {}).get('id'))} digest={((res.get('order') or {}).get('digest'))}",
        f"  files total={res.get('files_total')} written={res.get('files_written')} already={res.get('files_already')} restored={res.get('files_restored')} · missing={res.get('missing_count')} conflict={len(res.get('conflicts') or [])}",
        f"  receipt={res.get('receipt_path')} · import_digest={res.get('import_digest')}",
    ]
    lines += _missing_lines(res.get("missing") or [])
    if res.get("status") != "ready":
        lines.append("  未就绪：包内 missing 非空 → 不声称 ready / 不可直接续跑；按 missing[] 补件后重新 export。")
    for s in res.get("next_steps") or []:
        lines.append(f"  next: {s}")
    return Outcome(result=res, human="\n".join(lines))


def _selector_req(args) -> dict:
    req: dict[str, Any] = {}
    z = getattr(args, "zip", None)
    b = getattr(args, "bundle_id", None)
    if z and b:
        raise AppError("NF-WSB-001", message="--zip 与 --bundle-id 只能给一个", fix="verify/show 外部 zip 用 --zip；复核已导入 root 的包用 --root + --bundle-id")
    if z:
        req["zip"] = str(Path(z).expanduser().resolve())
    elif b:
        req["root"] = str(_root(args))
        req["bundle_id"] = b
    else:
        raise AppError("NF-WSB-001", message="需要 --zip ZIP 或 --bundle-id ID（配 --root）", fix="看外部/已导出包用 --zip；复核导入后的包用 --root D --bundle-id wsb_…")
    return req


def cmd_verify(args) -> Outcome:
    res = _call("workspace-bundle-verify", _selector_req(args))
    lines = [
        f"工作区可携带包复核 ok={res.get('ok')} · source={res.get('source')} · bundle_id={res.get('bundle_id')} · order={res.get('order_id')}",
        f"  manifest_digest={res.get('manifest_digest')} recomputed={res.get('recomputed_manifest_digest')}",
        f"  zip={res.get('zip_path')} sha256={res.get('zip_sha256')} bytes={res.get('zip_bytes')}",
        f"  files_checked={res.get('files_checked')} restored_files_checked={res.get('restored_files_checked')} restored_ok={res.get('restored_ok')}",
        f"  complete={res.get('complete')} ready_for_continue={res.get('ready_for_continue')} missing={len(res.get('missing') or [])} issues={len(res.get('issues') or [])}",
    ]
    lines += _missing_lines(res.get("missing") or [])
    for i in res.get("issues") or []:
        lines.append(f"  [ISSUE] {i.get('code')} @ {i.get('path')}: {i.get('message')} · fix: {i.get('fix')}")
    lines.append(f"  verify_digest={res.get('verify_digest')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = _call("workspace-bundle-show", _selector_req(args))
    man = res.get("manifest") or {}
    sm = res.get("summary") or {}
    lines = [
        f"工作区可携带包 {res.get('bundle_id')} · source={res.get('source')} · import_status={res.get('import_status')}",
        f"  project={((sm.get('project') or {}).get('id'))} name={((sm.get('project') or {}).get('name'))} · order={sm.get('order_id')} digest={sm.get('order_digest')}",
        f"  manifest_digest={sm.get('manifest_digest')} · files={sm.get('file_count')} total_bytes={sm.get('total_bytes')} · missing={sm.get('missing_count')} external_refs={sm.get('external_ref_count')} deps={sm.get('dependencies_count')}",
        f"  complete={sm.get('complete')} ready_for_continue={sm.get('ready_for_continue')} · zip={res.get('zip_path')} sha256={res.get('zip_sha256')}",
        "  included_roles: " + ", ".join(f"{k}={v}" for k, v in (sm.get('included_roles') or {}).items()),
        "  files:",
    ]
    for f in man.get("files") or []:
        lines.append(f"    [{f.get('role')}] {f.get('root_path')} ← {f.get('path')} bytes={f.get('bytes')} sha256={f.get('digest')}")
    if man.get("missing"):
        lines.append("  missing:")
        lines += _missing_lines(man.get("missing") or [], "    ")
    ext = [d for d in (man.get("dependencies") or []) if d.get("status") == "external"]
    if ext:
        lines.append("  external dependencies（未随包复制，目的地需同域包/环境）:")
        for d in ext:
            lines.append(f"    {d.get('kind')} {d.get('ref')} digest={d.get('digest')} needed_by={d.get('needed_by')} reason={d.get('reason')}")
    hs = man.get("history_summary") or {}
    lines.append(f"  history: events={hs.get('order_history_events')} last={hs.get('last_action')}@{hs.get('last_event_at')} runs={len(hs.get('runs') or [])} input_locks={hs.get('input_locks')} run_locks={hs.get('run_locks')} impact={hs.get('impact_reports')} regression={hs.get('regression_reports')} rebuild={hs.get('rebuild_reports')} summary_digest={hs.get('summary_digest')}")
    lines.append(f"  show_digest={res.get('show_digest')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = _call("workspace-bundle-list", {"root": str(_root(args))})
    lines = [f"已存工作区可携带包 {res.get('count')} 个 · invalid {len(res.get('invalid') or [])} · list_digest={res.get('list_digest')}"]
    for b in res.get("bundles") or []:
        imp = f" imported={b.get('imported')} import_status={b.get('import_status')}" if b.get("imported") else " 未导入"
        lines.append(f"  {b.get('bundle_id')} · project={b.get('project_id')} order={b.get('order_id')} · digest={b.get('manifest_digest')} · files={b.get('file_count')} complete={b.get('complete')} ready={b.get('ready_for_continue')}{imp} · zip={b.get('zip_path')} sha256={b.get('zip_sha256')}")
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('path')} · {i.get('code')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))
