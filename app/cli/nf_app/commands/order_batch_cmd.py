"""V7-03 数据驱动批量生产单 CLI：nf order-batch plan/run/show/list/retry/export。

全部走 app/cli/nf_app/order_batch.py 纯 Python 引擎（不新增 Rust op / MCP / capability entry）。
plan/show/list 只读；run/retry/export 必须 --confirm，缺 → NF-OBD-006 exit 3 零写。
逐行业务失败（plan invalid / run/retry 仍有 failed 行）不是命令异常，exit 1 且 code=NF-OBD-015，
完整报告在 result（JSON 信封 error.code=NF-OBD-015；result.summary/rows 原样保留）。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .. import order_batch as ob
from ..errors import AppError
from ..io_utils import read_json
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


def _json_arg(value: str | None, what: str, code: str, fix: str) -> Any:
    """--mapping/--schema/--params：内联 JSON、@文件 或存在的文件路径；坏 JSON → 域错误码。"""
    if value is None:
        return None
    text = str(value)
    try:
        if text == "-":
            import sys
            return json.loads(sys.stdin.read())
        if text.startswith("@"):
            return read_json(Path(text[1:]))
        p = Path(text)
        if p.is_file():
            return read_json(p)
        return json.loads(text)
    except AppError as exc:
        raise AppError(code, message=f"{what} 读取/JSON 失败: {exc.message}", fix=fix, path=what) from exc
    except (OSError, ValueError) as exc:
        raise AppError(code, message=f"{what} 不是合法 JSON: {exc}", fix=fix, path=what) from exc


def _row_line(r: dict) -> str:
    if r.get("status") == "succeeded":
        return (f"row {r['row']} key={r['key']} [succeeded] order={r['order_id']} "
                f"path={r['order_path']} digest={r['order_digest']} attempts={r['attempts']}")
    if r.get("status") == "failed":
        e = r.get("error") or {}
        return (f"row {r['row']} key={r['key']} [failed] attempts={r['attempts']} "
                f"{e.get('code')} at {e.get('path')}: {e.get('message')}")
    return f"row {r['row']} key={r['key']} [{r.get('status')}] attempts={r.get('attempts')}"


def _plan_human(res: dict) -> str:
    s = res["summary"]
    lines = [f"批次 plan（只读，未写任何文件）：valid={res['valid']} total={s['total']} valid={s['valid']} invalid={s['invalid']}",
             f"template {res['template']['id']}@v{res['template']['version']} digest={res['template']['digest']}",
             f"source {res['source']['path']} [{res['source']['format']}] digest={res['source']['digest']} columns={res['source']['columns']}",
             "mapping " + ", ".join(f"{m['column']}→{m['slot']}" for m in res["mapping"]),
             f"plan_digest={res.get('plan_digest')}"]
    for r in res["rows"]:
        if r["valid"]:
            lines.append(f"row {r['row']} key={r['key']} [ok] slots={','.join(sorted(r['inputs']))} input_digest={r['input_digest'][:12]}…")
        else:
            for i in r["issues"]:
                lines.append(f"row {r['row']} key={r['key']} [error] {i['code']} at {i['path']}: {i['message']}")
    return "\n".join(lines)


def cmd_plan(args) -> Outcome:
    root = _root(args)
    mapping = _json_arg(getattr(args, "mapping", None), "--mapping", "NF-OBD-004",
                        "传 [{column,slot}, ...] 内联 JSON、@文件 或 .json 路径")
    schema = _json_arg(getattr(args, "schema", None), "--schema", "NF-OBD-003",
                       "传 {fields:[{name,type,required}]} 内联 JSON、@文件 或 .json 路径")
    params = _json_arg(getattr(args, "params", None), "--params", "NF-OBD-014", "传 {key: value} 内联 JSON、@文件 或 .json 路径")
    res = ob.plan_batch(root, args.template_id, args.source, mapping, version=getattr(args, "version", None),
                        schema=schema, fmt=getattr(args, "format", None), key_column=getattr(args, "key_column", None),
                        params=params)
    if not res["valid"]:
        first = next((i for r in res["rows"] for i in r["issues"]), None) or {"path": "$.rows"}
        raise AppError("NF-OBD-015",
                       message=f"plan 预检未通过：{res['summary']['invalid']}/{res['summary']['total']} 行有错（只读，未写任何文件）",
                       fix="按 result.rows[].issues[].path/fix 修正源表或映射后重新 plan；逐行失败不阻断其它行",
                       path=first.get("path"), result=res)
    return Outcome(result=res, human=_plan_human(res))


def _run_result_or_error(res: dict) -> Outcome:
    s = res["summary"]
    lines = [f"批次 {res['batch_id']} 写入 {res['batch_path']}",
             f"summary: total={s['total']} succeeded={s['succeeded']} failed={s['failed']} queued={s['queued']} batch_digest={res['batch_digest']}"]
    lines += [_row_line(r) for r in res["batch"]["rows"]]
    if s["failed"] or s["queued"]:
        raise AppError("NF-OBD-015",
                       message=f"批次 {res['batch_id']} 完成但有 {s['failed']} 行失败（结果已持久化；其余行已建单，可 batch-retry --row N）",
                       fix="看 result.batch.rows[].error(code/path) 修正该行后 nf order-batch retry --id <id> --row N --confirm；失败行零订单",
                       path="$.rows", result=res)
    return Outcome(result=res, human="\n".join(lines))


def cmd_run(args) -> Outcome:
    root = _root(args)
    mapping = _json_arg(getattr(args, "mapping", None), "--mapping", "NF-OBD-004",
                        "传 [{column,slot}, ...] 内联 JSON、@文件 或 .json 路径")
    schema = _json_arg(getattr(args, "schema", None), "--schema", "NF-OBD-003",
                       "传 {fields:[{name,type,required}]} 内联 JSON、@文件 或 .json 路径")
    params = _json_arg(getattr(args, "params", None), "--params", "NF-OBD-014", "传 {key: value} 内联 JSON、@文件 或 .json 路径")
    res = ob.run_batch(root, args.template_id, args.source, mapping, version=getattr(args, "version", None),
                       schema=schema, fmt=getattr(args, "format", None), key_column=getattr(args, "key_column", None),
                       params=params, batch_id=getattr(args, "batch_id", None), by=getattr(args, "by", None) or "user",
                       at=getattr(args, "at", None), confirm=bool(getattr(args, "confirm", False)))
    return _run_result_or_error(res)


def _show_human(res: dict) -> str:
    b = res["batch"]
    s = b["summary"]
    lines = [f"批次 {b['id']} · template {b['template']['id']}@v{b['template']['version']} · source [{b['source']['format']}] {b['source']['path']}",
             f"summary: total={s['total']} succeeded={s['succeeded']} failed={s['failed']} queued={s['queued']} batch_digest={res['batch_digest']} recomputed={res['recomputed_digest']}",
             f"batch_path={res['batch_path']}"]
    lines += [_row_line(r) for r in b["rows"]]
    for o in res.get("orders") or []:
        lines.append(f"link row {o['row']} key={o['key']} → {o['order_id']} exists={o['exists']} digest_matches={o['digest_matches']} path={o['order_path']}")
    return "\n".join(lines)


def cmd_show(args) -> Outcome:
    res = ob.show_batch(_root(args), args.batch_id)
    return Outcome(result=res, human=_show_human(res))


def cmd_list(args) -> Outcome:
    res = ob.list_batches(_root(args))
    lines = []
    for b in res.get("batches") or []:
        s = b["summary"]
        lines.append(f"{b['id']} [{b['source']['format']}] total={s['total']} succeeded={s['succeeded']} failed={s['failed']} queued={s['queued']} template={b['template']['id']}@v{b['template']['version']} created_at={b['created_at']} digest={b['batch_digest'][:12]}…")
    for i in res.get("invalid") or []:
        e = i.get("error") or {}
        lines.append(f"INVALID {i.get('file')}: {e.get('code')} {e.get('message')}")
    if not lines:
        lines = ["（还没有批量生产单批次）"]
    return Outcome(result=res, human="\n".join(lines))


def cmd_retry(args) -> Outcome:
    res = ob.retry_batch(_root(args), args.batch_id, args.row, source=getattr(args, "source", None),
                        by=getattr(args, "by", None) or "user", at=getattr(args, "at", None),
                        confirm=bool(getattr(args, "confirm", False)))
    b = res["before"]
    a = res["after"]
    row = res["batch"]["rows"][res["row"] - 1]
    lines = [f"批次 {res['batch_id']} retry row {res['row']}: {b['status']}(attempts={b['attempts']}) → {a['status']}(attempts={a['attempts']})",
             _row_line(row),
             f"summary: total={res['summary']['total']} succeeded={res['summary']['succeeded']} failed={res['summary']['failed']} queued={res['summary']['queued']} batch_digest={res['batch_digest']}",
             f"batch_path={res['batch_path']}"]
    if a["status"] == "failed":
        raise AppError("NF-OBD-015",
                       message=f"批次 {res['batch_id']} 第 {res['row']} 行重试后仍失败（attempts={a['attempts']}，已持久化；其他行未动）",
                       fix="看 result.after.error(code/path) 修正该行后再次 retry；或只修该行 --source <修正表>",
                       path=(a.get("error") or {}).get("path", "$.row"), result=res)
    return Outcome(result=res, human="\n".join(lines))


def cmd_export(args) -> Outcome:
    res = ob.export_batch(_root(args), args.batch_id, args.format, args.out, status=getattr(args, "status", None),
                          by=getattr(args, "by", None) or "user", at=getattr(args, "at", None),
                          confirm=bool(getattr(args, "confirm", False)))
    human = "\n".join([f"已导出批次 {res['batch_id']} → {res['path']} [{res['format']}] filter={res['filter']['status']} rows={res['exported_count']}",
                        f"file_digest={res['file_digest']} export_digest={res['export_digest']} batch_digest={res['batch_digest']}",
                        f"summary: total={res['summary']['total']} succeeded={res['summary']['succeeded']} failed={res['summary']['failed']} queued={res['summary']['queued']}"])
    return Outcome(result=res, human=human)
