"""V6-51 本地模型接入 CLI：`nf local-model config/show/list/check/run/runs/run-show/verify`。

- config（写 op，capability edit + consent）：归一化 nf-local-provider/1 + config_digest，存 <root>/local-providers/<id>.json；
  只接受 mode=command（command+args，stdio JSON）或 mode=ollama_http（localhost/127.0.0.1/[::1]）；拒绝远端 URL/密钥字段。
- check（只读、零写）：command 跑 --version；ollama_http GET 本地 /api/tags 并检查模型已拉取；失败 fail-closed 给 reason/fix。
- run（写 op，需 --confirm --reason）：读取 V6-45 任务 + V6-48 context manifest（精确 context_text/digest）→ 本地 provider →
  校验 output_schema/constraints/acceptance/挂接约束包；全过才写 <root>/local-runs/<run_id>.json，否则零写不入稿。
- show/list（只读）：provider 配置 / 运行记录；run-show/verify 复核运行记录摘要与篡改。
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


def _read_json_file(path: str, what: str) -> Any:
    try:
        raw = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-LMP-001", message=f"{what} 文件读不到：{path}（{exc}）", fix=f"给存在的 JSON 文件路径（{what}），或 - 表示 stdin") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-LMP-001", message=f"{what} 不是合法 JSON：{exc}", fix=f"给合法 JSON（{what}）") from exc


def _config_lines(c: dict) -> list[str]:
    where = f"command={c.get('command')} args={c.get('args')}" if c.get("mode") == "command" else f"endpoint={c.get('endpoint')}"
    return [
        f"本地 provider {c.get('id')} · {c.get('name')} · mode={c.get('mode')} · model={c.get('model')} · {where}",
        f"  timeout_ms={c.get('timeout_ms')} · env_allowlist={c.get('env_allowlist')} · network_policy={c.get('network_policy')} · provider_card_id={c.get('provider_card_id')}",
        f"  config_digest={c.get('config_digest')}",
    ]


def cmd_config(args) -> Outcome:
    root = _root(args)
    cfg = _read_json_file(args.config, "config")
    req: dict[str, Any] = {"root": str(root), "config": cfg, "confirm": bool(args.confirm), "reason": args.reason, "by": args.by}
    if args.at:
        req["at"] = args.at
    res = _call("local-provider-save", req)
    return Outcome(result=res, human="\n".join([f"已保存本地 provider 配置（<root>/local-providers/{res.get('id')}.json）："] + _config_lines(res)))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = _call("local-provider-show", {"root": str(root), "provider_id": args.id})
    return Outcome(result=res, human="\n".join(_config_lines(res)))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = _call("local-provider-list", {"root": str(root)})
    lines = [f"本地 provider 配置 {res.get('count')} 个 · invalid {len(res.get('invalid') or [])} · list_digest={res.get('list_digest')}"]
    for p in res.get("providers") or []:
        lines.extend(_config_lines(p))
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('provider_id')} · {i.get('path')} · {i.get('code')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_check(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {"root": str(root), "provider_id": args.id}
    if args.at:
        req["at"] = args.at
    res = _call("local-model-check", req)
    lines = [
        f"本地 provider {res.get('provider_id')} 连通检查 ok={res.get('ok')} status={res.get('status')} · mode={res.get('mode')} · model={res.get('model')} · transport={res.get('transport')}",
        f"  version={res.get('version')} · latency_ms={res.get('latency_ms')} · checked_at={res.get('checked_at')}",
        f"  detail={res.get('detail')} · config_digest={res.get('config_digest')} · provider_card_digest={res.get('provider_card_digest')}",
        f"  check_digest={res.get('check_digest')} · 不外发：核心自身不发任何外部网络请求",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_run(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {
        "root": str(root), "provider_id": args.provider, "task_id": args.task_id, "call_id": args.call_id,
        "confirm": bool(args.confirm), "reason": args.reason, "by": args.by,
    }
    if getattr(args, "reading_set_id", None):
        req["reading_set_id"] = args.reading_set_id
    if args.at:
        req["at"] = args.at
    res = _call("local-model-run", req)
    lines = [
        f"本地模型运行 {res.get('run_id')} · status={res.get('status')} · accepted（已通过 output_schema/constraints/acceptance/constraint_packs；只写 run 记录，未写 acceptance）",
        f"  provider_id={res.get('provider_id')} · mode={res.get('mode')} · model={res.get('model')} · config_digest={res.get('config_digest')}",
        f"  task_id={res.get('task_id')} · task_digest={res.get('task_digest')}",
        f"  context_call_id={res.get('context_call_id')} · context_digest={res.get('context_digest')} · context_chars={res.get('context_chars')}",
        f"  output_digest={res.get('output_digest')} · duration_ms={res.get('duration_ms')} · run_digest={res.get('run_digest')}",
        f"  usage={json.dumps(res.get('usage') or {}, ensure_ascii=False, sort_keys=True)}",
        f"  network={json.dumps(res.get('network') or {}, ensure_ascii=False, sort_keys=True)}",
        f"  output={json.dumps(res.get('output'), ensure_ascii=False, sort_keys=True)}",
    ]
    if res.get("reading_set_id"):
        lines.insert(3, f"  reading_set_id={res.get('reading_set_id')} · reading_set_digest={res.get('reading_set_digest')}（V6-54 gate 已放行）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_run_show(args) -> Outcome:
    root = _root(args)
    res = _call("local-model-show", {"root": str(root), "run_id": args.run_id})
    lines = [
        f"本地模型运行记录 {res.get('run_id')} · status={res.get('status')} · provider_id={res.get('provider_id')} · model={res.get('model')}",
        f"  task_id={res.get('task_id')} · task_digest={res.get('task_digest')} · context_call_id={res.get('context_call_id')} · context_digest={res.get('context_digest')}",
        f"  output_digest={res.get('output_digest')} · run_digest={res.get('run_digest')} · at={res.get('at')} · by={res.get('by')} · reason={res.get('reason')}",
        f"  output={json.dumps(res.get('output'), ensure_ascii=False, sort_keys=True)}",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_runs(args) -> Outcome:
    root = _root(args)
    res = _call("local-model-list", {"root": str(root)})
    lines = [f"本地模型运行记录 {res.get('count')} 条 · invalid {len(res.get('invalid') or [])} · list_digest={res.get('list_digest')}"]
    for r in res.get("runs") or []:
        lines.append(f"  {r.get('run_id')} · {r.get('provider_id')} · {r.get('model')} · task={r.get('task_id')} · context={r.get('context_digest')} · output={r.get('output_digest')} · status={r.get('status')} · run_digest={r.get('run_digest')}")
    for i in res.get("invalid") or []:
        lines.append(f"  [INVALID] {i.get('run_id')} · {i.get('path')} · {i.get('code')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    if getattr(args, "run_file", None):
        req: dict[str, Any] = {"run": _read_json_file(args.run_file, "run")}
    elif getattr(args, "run_id", None):
        req = {"root": str(root), "run_id": args.run_id}
    else:
        raise AppError("NF-LMP-001", message="local-model verify 需要 --run-id 或 --run-file", fix="给 --root D --run-id lr_… 复核已存记录，或 --run-file file.json 复核内联记录")
    res = _call("local-model-verify", req)
    lines = [
        f"运行记录复核 ok={res.get('ok')} source={res.get('source')} run_id={res.get('run_id')}",
        f"  run_digest={res.get('run_digest')} · recomputed_run_digest={res.get('recomputed_run_digest')} · verify_digest={res.get('verify_digest')}",
    ]
    for i in res.get("issues") or []:
        lines.append(f"  [ISSUE] {i.get('code')} @ {i.get('path')}: {i.get('message')} · fix: {i.get('fix')}")
    return Outcome(result=res, human="\n".join(lines))
