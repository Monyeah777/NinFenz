"""V6-22 数据槽位（Dataset Slot）CLI：nf dataset ...。

只读面走 side_effect=none 的 core op（免 consent）；写面（contract save / import / slot save /
bind save / swap apply / output save）必须 --confirm（CLI）或 consent=true（MCP），走 capability edit。
CLI 不另造 schema/摘要规则：全部来自 nf-app-core，同一结果与 digest 与 MCP/Studio 一致。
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
    from . import order_cmd

    return order_cmd._root(args)


def _read_json_arg(path: str | None, what: str, default: Any = None) -> Any:
    if path == "-":
        raw = sys.stdin.read()
    elif path:
        try:
            raw = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise AppError("NF-DS-015", message=f"读不到{what}文件：{path}（{exc}）",
                           fix="检查路径；或把 JSON 放进文件再用参数指定") from exc
    elif default is not None:
        return default
    else:
        raise AppError("NF-DS-029", message=f"缺少{what} JSON 文件", fix="给出 JSON 文件路径（- 表示 stdin）")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-DS-015", message=f"{what} JSON 解析失败：{exc}",
                       fix="检查 JSON 语法（UTF-8、无 BOM）") from exc


def _read_text_arg(path: str | None, what: str = "源") -> str:
    if path == "-":
        return sys.stdin.read()
    if not path:
        raise AppError("NF-DS-029", message=f"缺少{what}文件", fix="给出 CSV/JSON 文件路径（- 表示 stdin）")
    try:
        # newline="" 保留 CRLF/LF 原始字节语义：source_digest 必须与文件字节 sha256 一致
        with open(path, "r", encoding="utf-8", newline="") as fh:
            return fh.read()
    except OSError as exc:
        raise AppError("NF-DS-015", message=f"读不到{what}文件：{path}（{exc}）",
                       fix="检查路径与编码（UTF-8）") from exc


def _issues(issues: list | None) -> list[str]:
    out: list[str] = []
    for it in issues or []:
        if not isinstance(it, dict):
            continue
        loc = it.get("path")
        col = it.get("column")
        row = it.get("row")
        line = it.get("line")
        extra = ""
        if col is not None:
            extra += f" column={col}"
        if row is not None:
            extra += f" row={row}"
        if line is not None:
            extra += f" line={line}"
        out.append("  ! [%s] %s%s: %s → %s" % (it.get("code"), loc, extra, it.get("message"), it.get("fix")))
    return out


def _call(op: str, req: dict, *, show_result: bool = True) -> tuple[dict, AppError | None]:
    """调用 core；失败时返回 AppError（保留 result 供人类输出 issues），由调用方决定是否 raise。"""
    env = core.call(op, req)
    if env.get("ok") is True:
        return env.get("result") or {}, None
    err = env.get("error") or {}
    exc = AppError(
        code=err.get("code") or "NF-E-005",
        message=err.get("message"),
        fix=err.get("fix"),
        path=err.get("path"),
        exit=int(env.get("exit", 1)),
        result=env.get("result"),
    )
    return env.get("result") or {}, exc


def _render_issues_and_raise(result: dict, exc: AppError | None, prefix: str = "") -> None:
    if exc is None:
        return
    raise exc


def _contract_from_args(args) -> tuple[dict, dict]:
    """返回 (core 请求公共字段, 供人类输出用 info)。支持 --contract id 或 --contract-file。"""
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "contract_file", None):
        req["contract"] = _read_json_arg(args.contract_file, "contract")
    elif getattr(args, "contract", None):
        req["contract_id"] = args.contract
        if getattr(args, "contract_version", None):
            req["contract_version"] = args.contract_version
    else:
        raise AppError("NF-DS-029", message="需要 --contract <id> 或 --contract-file <nf-dataset-contract JSON>",
                       fix="已注册契约给 --contract id；草稿用 --contract-file")
    return req, {}


# ------------------------------------------------------------------ contract

def cmd_contract_validate(args) -> Outcome:
    doc = _read_json_arg(args.file, "contract")
    res = core.call_ok("dataset-contract-validate", {"contract": doc})
    lines = ["valid=%s · contract=%s@%s · columns=%d" % (
        res.get("valid"), res.get("contract_id"), res.get("contract_version"), res.get("column_count", 0))]
    lines.append("contract_digest=%s" % res.get("contract_digest"))
    lines.append("schema_digest=%s" % res.get("schema_digest"))
    lines.extend(_issues(res.get("issues")))
    if res.get("valid"):
        lines.append("通过：列名唯一/类型/约束/主键合法；用 nf dataset contract save <file> --root D --confirm 注册。")
    return Outcome(result=res, human="\n".join(lines))


def cmd_contract_save(args) -> Outcome:
    doc = _read_json_arg(args.file, "contract")
    req: dict[str, Any] = {"root": str(_root(args)), "contract": doc, "confirm": bool(getattr(args, "confirm", False))}
    for key in ("at", "by"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    res, exc = _call("dataset-contract-register", req)
    if exc is not None:
        raise exc
    human = "已注册契约 %s@%s（already=%s）· contract_digest=%s · schema_digest=%s · path=%s" % (
        res.get("id"), res.get("version"), res.get("already"), res.get("contract_digest"),
        res.get("schema_digest"), res.get("path"))
    return Outcome(result=res, human=human)


def cmd_contract_list(args) -> Outcome:
    res = core.call_ok("dataset-contract-list", {"root": str(_root(args))})
    lines = ["数据契约（root=%s）· count=%d · invalid=%d" % (res.get("root"), res.get("count", 0), len(res.get("invalid") or []))]
    for c in res.get("contracts") or []:
        lines.append("- %s@%s · %s · columns=%s · contract_digest=%s · schema_digest=%s · path=%s" % (
            c.get("id"), c.get("version"), c.get("title"), c.get("column_count"),
            (c.get("contract_digest") or "")[:16], (c.get("schema_digest") or "")[:16], c.get("path")))
    if not res.get("contracts"):
        lines.append("（还没有契约：nf dataset contract save <contract.json> --root D --confirm）")
    for inv in res.get("invalid") or []:
        lines.append("  ! %s %s: %s" % (inv.get("code"), inv.get("path"), inv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_contract_show(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    if getattr(args, "version", None):
        req["version"] = args.version
    res = core.call_ok("dataset-contract-show", req)
    if not res.get("found"):
        return Outcome(result=res, human="未找到契约 %s（versions=%s）" % (args.id, res.get("versions") or []))
    c = res.get("contract") or {}
    lines = ["%s@%s · %s · contract_digest=%s · schema_digest=%s · path=%s" % (
        c.get("id"), c.get("version"), c.get("title"), res.get("contract_digest"), res.get("schema_digest"), res.get("path"))]
    for i, col in enumerate(c.get("columns") or []):
        bits = [col.get("type") or "?"]
        if col.get("required"):
            bits.append("required")
        if col.get("enum"):
            bits.append("enum=" + ",".join(col.get("enum") or []))
        for k in ("minimum", "maximum", "min_length", "max_length", "pattern"):
            if k in col:
                bits.append("%s=%s" % (k, col.get(k)))
        if col.get("unique"):
            bits.append("unique")
        lines.append("  [%d] %s (%s)" % (i, col.get("name"), " ".join(bits)))
    if c.get("primary_key"):
        lines.append("primary_key=" + ",".join(c.get("primary_key") or []))
    lines.append("versions: " + ", ".join(res.get("versions") or []))
    lines.extend(_issues(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


# ------------------------------------------------------------------ data

def cmd_validate(args) -> Outcome:
    req, _ = _contract_from_args(args)
    req["text"] = _read_text_arg(args.file)
    if getattr(args, "format", None):
        req["format"] = args.format
    src = getattr(args, "source_name", None) or (Path(args.file).name if args.file and args.file != "-" else None)
    if src:
        req["source_name"] = src
    if getattr(args, "slot", None):
        req["slot"] = args.slot
    res = core.call_ok("dataset-validate", req)
    lines = ["valid=%s · format=%s · rows=%s · source_digest=%s" % (
        res.get("valid"), res.get("format"), res.get("row_count"), res.get("source_digest"))]
    if res.get("dataset_digest"):
        lines.append("dataset_digest=%s · rows_digest=%s · schema_digest=%s" % (
            res.get("dataset_digest"), res.get("rows_digest"), res.get("schema_digest")))
    lines.extend(_issues(res.get("issues")))
    if res.get("warnings"):
        lines.append("warnings:")
        lines.extend(_issues(res.get("warnings")))
    if res.get("valid"):
        lines.append("通过：数据符合契约（列按名，不用下标）；用 nf dataset import 落盘。")
    elif res.get("issues_truncated"):
        lines.append("（issues 已截断：共 %s 条）" % res.get("issue_count"))
    return Outcome(result=res, human="\n".join(lines))


def cmd_import(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "contract_id": args.contract, "confirm": bool(getattr(args, "confirm", False))}
    req["text"] = _read_text_arg(args.file)
    req["slot"] = args.slot
    if getattr(args, "contract_version", None):
        req["contract_version"] = args.contract_version
    if getattr(args, "format", None):
        req["format"] = args.format
    src = getattr(args, "source_name", None) or (Path(args.file).name if args.file and args.file != "-" else None)
    if src:
        req["source_name"] = src
    for key in ("at", "by"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    res, exc = _call("dataset-import", req)
    if exc is not None:
        if exc.result and exc.result.get("issues"):
            human = "数据集未通过契约校验（未落盘）：valid=false\n" + "\n".join(_issues(exc.result.get("issues")))
            raise AppError(code=exc.code, message=exc.message, fix=exc.fix, path=exc.path, exit=exc.exit, result=exc.result) from None
        raise exc
    human = "已导入 %s · slot=%s · already=%s · rows=%s · dataset_digest=%s · rows_digest=%s · schema_digest=%s · source_digest=%s · path=%s" % (
        res.get("id"), res.get("slot"), res.get("already"), res.get("row_count"), res.get("dataset_digest"),
        res.get("rows_digest"), res.get("schema_digest"), res.get("source_digest"), res.get("path"))
    for w in res.get("warnings") or []:
        human += "\n  ! [%s] %s" % (w.get("code"), w.get("message"))
    return Outcome(result=res, human=human)


def cmd_show(args) -> Outcome:
    res = core.call_ok("dataset-show", {"root": str(_root(args)), "id": args.id})
    if not res.get("found"):
        return Outcome(result=res, human="未找到数据集 " + args.id)
    ds = res.get("dataset") or {}
    v = res.get("verify") or {}
    lines = ["数据集 %s · slot=%s · contract=%s@%s · format=%s · rows=%s" % (
        ds.get("id"), ds.get("slot"), ds.get("contract_id"), ds.get("contract_version"), ds.get("format"), ds.get("row_count"))]
    lines.append("dataset_digest=%s" % ds.get("dataset_digest"))
    lines.append("rows_digest=%s · schema_digest=%s · contract_digest=%s" % (
        ds.get("rows_digest"), ds.get("schema_digest"), ds.get("contract_digest")))
    lines.append("source_digest=%s · source_name=%s · path=%s" % (ds.get("source_digest"), ds.get("source_name"), res.get("path")))
    lines.append("verify: ok=%s · verdict=%s" % (v.get("ok"), v.get("verdict")))
    lines.extend(_issues(res.get("issues")) or _issues(v.get("issues")))
    for r in ds.get("rows") or []:
        lines.append("  " + json.dumps(r, ensure_ascii=False, sort_keys=True))
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "slot", None):
        req["slot"] = args.slot
    if getattr(args, "contract", None):
        req["contract_id"] = args.contract
    res = core.call_ok("dataset-list", req)
    lines = ["数据集（root=%s）· count=%d · invalid=%d" % (res.get("root"), res.get("count", 0), len(res.get("invalid") or []))]
    for d in res.get("datasets") or []:
        lines.append("- %s · slot=%s · contract=%s@%s · rows=%s · state=%s · dataset_digest=%s · rows_digest=%s · schema_digest=%s · path=%s" % (
            d.get("id"), d.get("slot"), d.get("contract_id"), d.get("contract_version"), d.get("row_count"), d.get("state"),
            (d.get("dataset_digest") or "")[:16], (d.get("rows_digest") or "")[:16], (d.get("schema_digest") or "")[:16], d.get("path")))
    if not res.get("datasets"):
        lines.append("（还没有数据集：nf dataset import <file.csv|json> --contract ID --slot S --root D --confirm）")
    for inv in res.get("invalid") or []:
        lines.append("  ! %s %s: %s" % (inv.get("code"), inv.get("path"), inv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "id": args.id}
    if getattr(args, "file", None):
        req["text"] = _read_text_arg(args.file, "source")
    res = core.call_ok("dataset-verify", req)
    lines = ["verify %s · ok=%s · verdict=%s" % (res.get("id"), res.get("ok"), res.get("verdict"))]
    for k, c in (res.get("checks") or {}).items():
        if isinstance(c, dict):
            lines.append("  %s: match=%s" % (k, c.get("match")))
    lines.extend(_issues(res.get("issues")))
    if res.get("verdict") == "pass":
        lines.append("通过：rows/dataset/contract/schema/id 摘要全部复算一致。")
    elif res.get("verdict") == "stale":
        lines.append("stale：源字节已变（source_digest 不符）；旧数据集不当作新数据，请重新导入。")
    return Outcome(result=res, human="\n".join(lines))


# ------------------------------------------------------------------ slot

def cmd_slot_list(args) -> Outcome:
    res = core.call_ok("dataset-slot-list", {"root": str(_root(args))})
    lines = ["数据槽位（root=%s）· count=%d · invalid=%d" % (res.get("root"), res.get("count", 0), len(res.get("invalid") or []))]
    for s in res.get("slots") or []:
        lines.append("- %s · contract=%s@%s · dataset=%s · rows=%s · bindings=%s · stale=%s · dataset_digest=%s" % (
            s.get("id"), s.get("contract_id"), s.get("contract_version"), s.get("dataset_id"), s.get("rows_digest", "")[:0] or "-",
            s.get("binding_count"), s.get("stale"), (s.get("dataset_digest") or "-")))
    if not res.get("slots"):
        lines.append("（还没有槽位：nf dataset slot save --slot S --contract ID --root D --confirm）")
    for inv in res.get("invalid") or []:
        lines.append("  ! %s %s: %s" % (inv.get("code"), inv.get("path"), inv.get("message")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_slot_show(args) -> Outcome:
    res = core.call_ok("dataset-slot-show", {"root": str(_root(args)), "slot": args.slot})
    if not res.get("found"):
        return Outcome(result=res, human="未找到槽位 " + args.slot)
    s = res.get("slot_doc") or {}
    lines = ["槽位 %s · title=%s · contract=%s@%s · dataset_id=%s · dataset_digest=%s · rows_digest=%s · path=%s" % (
        s.get("id"), s.get("title"), s.get("contract_id"), s.get("contract_version"), s.get("dataset_id"),
        s.get("dataset_digest"), s.get("rows_digest"), res.get("path"))]
    for b in res.get("bindings") or []:
        lines.append("  binding %s · %s · digest=%s" % (b.get("id"), json.dumps(b.get("target"), ensure_ascii=False), b.get("binding_digest")))
    if s.get("history"):
        lines.append("swap history: %d 条（旧 dataset 仍按 digest 保留在 datasets/）" % len(s.get("history") or []))
    return Outcome(result=res, human="\n".join(lines))


def cmd_slot_save(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "slot": args.slot, "contract_id": args.contract,
                           "confirm": bool(getattr(args, "confirm", False))}
    for key in ("dataset_id", "contract_version", "title", "at", "by"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    res, exc = _call("dataset-slot-save", req)
    if exc is not None:
        raise exc
    human = "已保存槽位 %s（already=%s）· contract_digest=%s · schema_digest=%s · dataset_id=%s · path=%s" % (
        res.get("slot"), res.get("already"), res.get("contract_digest"), res.get("schema_digest"), res.get("dataset_digest"), res.get("path"))
    return Outcome(result=res, human=human)


# ------------------------------------------------------------------ binding

def cmd_bind_validate(args) -> Outcome:
    binding = _read_json_arg(args.file, "binding")
    req: dict[str, Any] = {"root": str(_root(args)), "binding": binding}
    if getattr(args, "dataset_id", None):
        req["dataset_id"] = args.dataset_id
    res = core.call_ok("dataset-binding-validate", req)
    lines = ["valid=%s · slot=%s · binding=%s · digest=%s · rows=%s" % (
        res.get("valid"), res.get("slot"), res.get("binding_id"), res.get("binding_digest"), res.get("row_count"))]
    lines.extend(_issues(res.get("issues")))
    resolved = res.get("resolved") or {}
    if resolved:
        if resolved.get("text") is not None:
            lines.append("text=" + str(resolved.get("text")))
        if resolved.get("table") is not None:
            t = resolved.get("table") or {}
            lines.append("table columns=" + ",".join(t.get("columns") or []))
            for r in t.get("display_rows") or []:
                lines.append("  | " + " | ".join(r))
        if resolved.get("chart") is not None:
            lines.append("chart=" + json.dumps(resolved.get("chart"), ensure_ascii=False, sort_keys=True))
        lines.append("row identities: " + ", ".join(str(x.get("row_number")) + ":" + str(x.get("row_digest"))[:12] for x in resolved.get("row_identities") or []))
    return Outcome(result=res, human="\n".join(lines))


def cmd_bind_save(args) -> Outcome:
    binding = _read_json_arg(args.file, "binding")
    req: dict[str, Any] = {"root": str(_root(args)), "binding": binding, "confirm": bool(getattr(args, "confirm", False))}
    for key in ("at", "by"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    res, exc = _call("dataset-binding-save", req)
    if exc is not None:
        if exc.result and exc.result.get("issues"):
            raise AppError(code=exc.code, message=exc.message, fix=exc.fix, path=exc.path, exit=exc.exit, result=exc.result) from None
        raise exc
    human = "已保存绑定 %s（already=%s）· slot=%s · binding_digest=%s · rows=%s · path=%s" % (
        res.get("id"), res.get("already"), res.get("slot"), res.get("binding_digest"), res.get("row_count"), res.get("path"))
    return Outcome(result=res, human=human)


def cmd_bind_list(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args))}
    if getattr(args, "slot", None):
        req["slot"] = args.slot
    res = core.call_ok("dataset-binding-list", req)
    lines = ["绑定（root=%s）· count=%d" % (res.get("root"), res.get("count", 0))]
    for b in res.get("bindings") or []:
        lines.append("- %s · slot=%s · target=%s · digest=%s · path=%s" % (
            b.get("id"), b.get("slot"), json.dumps(b.get("target"), ensure_ascii=False), b.get("binding_digest"), b.get("path")))
    if not res.get("bindings"):
        lines.append("（还没有绑定：nf dataset bind save <binding.json> --root D --confirm）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_bind_show(args) -> Outcome:
    res = core.call_ok("dataset-binding-show", {"root": str(_root(args)), "id": args.id})
    if not res.get("found"):
        return Outcome(result=res, human="未找到绑定 " + args.id)
    b = res.get("binding") or {}
    lines = ["绑定 %s · slot=%s · target=%s · binding_digest=%s · path=%s" % (
        b.get("id"), b.get("slot"), json.dumps(b.get("target"), ensure_ascii=False), b.get("binding_digest"), res.get("path"))]
    lines.append("scope=" + json.dumps(b.get("scope"), ensure_ascii=False, sort_keys=True))
    if b.get("roles"):
        lines.append("roles=" + json.dumps(b.get("roles"), ensure_ascii=False, sort_keys=True))
    if b.get("template"):
        lines.append("template=" + str(b.get("template")))
    if b.get("sample_rendering"):
        lines.append("sample_rendering=" + json.dumps(b.get("sample_rendering"), ensure_ascii=False, sort_keys=True)[:1200])
    lines.extend(_issues(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


# ------------------------------------------------------------------ swap / reassemble / manifest

def cmd_swap_preview(args) -> Outcome:
    res = core.call_ok("dataset-swap-preview", {"root": str(_root(args)), "slot": args.slot, "dataset_id": args.dataset_id})
    lines = ["swap preview · slot=%s · can_swap=%s · contract_same=%s" % (res.get("slot"), res.get("can_swap"), res.get("contract_same"))]
    old = res.get("old") or {}
    new = res.get("new") or {}
    lines.append("old dataset=%s digest=%s" % (old.get("dataset_id"), old.get("dataset_digest")))
    lines.append("new dataset=%s digest=%s rows_digest=%s" % (new.get("dataset_id"), new.get("dataset_digest"), new.get("rows_digest")))
    for b in res.get("bindings") or []:
        lines.append("  binding %s: valid=%s" % (b.get("id"), b.get("valid")))
    lines.extend(_issues(res.get("issues")))
    if res.get("can_swap"):
        lines.append("可换数据：同 schema + 绑定在新数据上仍有效；用 nf dataset swap apply --slot %s --dataset %s --confirm" % (res.get("slot"), args.dataset_id))
    return Outcome(result=res, human="\n".join(lines))


def cmd_swap_apply(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "slot": args.slot, "dataset_id": args.dataset_id,
                           "confirm": bool(getattr(args, "confirm", False))}
    for key in ("at", "by"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    res, exc = _call("dataset-swap", req)
    if exc is not None:
        if exc.result and exc.result.get("issues"):
            raise AppError(code=exc.code, message=exc.message, fix=exc.fix, path=exc.path, exit=exc.exit, result=exc.result) from None
        raise exc
    human = "已换数据 %s（already=%s）· dataset_digest=%s · rows_digest=%s · schema_digest=%s · swap=%s · history=%s" % (
        res.get("slot"), res.get("already"), res.get("dataset_digest"), res.get("rows_digest"),
        res.get("schema_digest"), res.get("id"), res.get("path"))
    return Outcome(result=res, human=human)


def _reassemble_human(res: dict) -> str:
    lines = ["reassemble slot=%s · ok=%s · output_digest=%s" % (res.get("slot"), res.get("ok"), res.get("output_digest"))]
    ds = res.get("dataset") or {}
    lines.append("dataset_id=%s · dataset_digest=%s · rows_digest=%s · schema_digest=%s" % (
        ds.get("dataset_id"), ds.get("dataset_digest"), ds.get("rows_digest"), ds.get("schema_digest")))
    prev = res.get("previous")
    if prev:
        lines.append("previous dataset=%s digest=%s output_digest=%s · same_as_previous=%s" % (
            prev.get("dataset_id"), prev.get("dataset_digest"), prev.get("output_digest"), res.get("same_as_previous")))
    for k, v in (res.get("rendered") or {}).items():
        if isinstance(v, str):
            lines.append("rendered[%s] text:\n%s" % (k, v))
        elif isinstance(v, dict) and v.get("columns") is not None:
            lines.append("rendered[%s] table columns=%s" % (k, ",".join(v.get("columns") or [])))
            for row in v.get("display_rows") or []:
                lines.append("  | " + " | ".join(row))
        else:
            lines.append("rendered[%s]=%s" % (k, json.dumps(v, ensure_ascii=False, sort_keys=True)))
    lines.extend(_issues(res.get("issues")))
    return "\n".join(lines)


def cmd_reassemble(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "slot": args.slot}
    if getattr(args, "dataset_id", None):
        req["dataset_id"] = args.dataset_id
    if getattr(args, "binding_ids", None):
        req["binding_ids"] = [x for x in str(args.binding_ids).split(",") if x]
    if getattr(args, "compare_to", None):
        req["compare_to_dataset_id"] = args.compare_to
    res, exc = _call("dataset-reassemble", req)
    human = _reassemble_human(res)
    if exc is not None:
        if res.get("issues"):
            raise AppError(code=exc.code, message=exc.message, fix=exc.fix, path=exc.path, exit=exc.exit, result=res) from None
        raise exc
    return Outcome(result=res, human=human)


def cmd_output_save(args) -> Outcome:
    req: dict[str, Any] = {"root": str(_root(args)), "slot": args.slot, "confirm": bool(getattr(args, "confirm", False))}
    if getattr(args, "dataset_id", None):
        req["dataset_id"] = args.dataset_id
    if getattr(args, "binding_ids", None):
        req["binding_ids"] = [x for x in str(args.binding_ids).split(",") if x]
    if getattr(args, "out", None):
        req["out"] = args.out
    for key in ("at", "by"):
        val = getattr(args, key, None)
        if val:
            req[key] = val
    res, exc = _call("dataset-output-save", req)
    if exc is not None:
        if exc.result and exc.result.get("issues"):
            raise AppError(code=exc.code, message=exc.message, fix=exc.fix, path=exc.path, exit=exc.exit, result=exc.result) from None
        raise exc
    human = "已保存产物 output_digest=%s（already=%s）· dataset_digest=%s · rows_digest=%s · path=%s · out=%s" % (
        res.get("output_digest"), res.get("already"), res.get("dataset_digest"), res.get("rows_digest"), res.get("path"), res.get("out"))
    return Outcome(result=res, human=human)


def cmd_output_show(args) -> Outcome:
    res = core.call_ok("dataset-output-show", {"root": str(_root(args)), "output_digest": args.output_digest})
    if not res.get("found"):
        return Outcome(result=res, human="未找到产物 " + args.output_digest)
    o = res.get("output") or {}
    lines = ["产物 %s · slot=%s · dataset=%s · created=%s/%s · path=%s" % (
        o.get("output_digest"), o.get("slot"), (o.get("dataset") or {}).get("dataset_digest"), o.get("created_at"), o.get("created_by"), res.get("path"))]
    lines.append("rendered=" + json.dumps(o.get("rendered"), ensure_ascii=False, sort_keys=True)[:2000])
    lines.extend(_issues(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_manifest(args) -> Outcome:
    res = core.call_ok("dataset-manifest", {"root": str(_root(args))})
    lines = ["数据槽位清单（root=%s）· count=%s · manifest_digest=%s" % (res.get("root"), res.get("count"), res.get("manifest_digest"))]
    lines.append("contracts=%d datasets=%d slots=%d bindings=%d outputs=%d invalid=%d" % (
        len(res.get("contracts") or []), len(res.get("datasets") or []), len(res.get("slots") or []),
        len(res.get("bindings") or []), len(res.get("outputs") or []), len(res.get("invalid") or [])))
    for d in res.get("datasets") or []:
        lines.append("- dataset %s · slot=%s · state=%s · dataset_digest=%s · schema_digest=%s · rows_digest=%s · source_digest=%s" % (
            d.get("id"), d.get("slot"), d.get("state"), d.get("dataset_digest"), d.get("schema_digest"), d.get("rows_digest"), d.get("source_digest")))
    for s in res.get("slots") or []:
        lines.append("- slot %s · dataset_state=%s · bindings=%s(%s) · stale=%s · dataset_digest=%s" % (
            s.get("id"), s.get("dataset_state"), s.get("bindings"), s.get("binding_state"), s.get("stale"), s.get("dataset_digest")))
    for o in res.get("outputs") or []:
        lines.append("- output %s · slot=%s · dataset_digest=%s · rows_digest=%s" % (
            o.get("output_digest"), o.get("slot"), o.get("dataset_digest"), o.get("rows_digest")))
    lines.extend(_issues(res.get("invalid")))
    return Outcome(result=res, human="\n".join(lines))


def cmd_order_view(args) -> Outcome:
    order = _read_json_arg(args.file, "order")
    res = core.call_ok("dataset-order-view", {"root": str(_root(args)), "order": order})
    lines = ["order inputs（order=%s）· ok=%s · summary=%s" % (
        res.get("order_id"), res.get("ok"), json.dumps(res.get("summary"), ensure_ascii=False, sort_keys=True))]
    for e in res.get("inputs") or []:
        lines.append("- %s kind=%s status=%s dataset=%s dataset_digest=%s schema_digest=%s rows_digest=%s note=%s" % (
            e.get("slot"), e.get("kind"), e.get("status"), e.get("dataset_id"), e.get("dataset_digest"),
            e.get("schema_digest"), e.get("rows_digest"), e.get("note")))
    lines.extend(_issues(res.get("issues")))
    return Outcome(result=res, human="\n".join(lines))
