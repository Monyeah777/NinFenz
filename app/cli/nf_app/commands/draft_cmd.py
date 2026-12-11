"""draft：草稿创建/块操作/索引重建（正文投影；不碰 Spec 结构）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from .. import core
from ..drafts import DraftIndex
from ..errors import AppError
from ..io_utils import read_json, read_text, write_json_atomic
from .common import Outcome, format_human


def _text_from_args(args) -> str | None:
    if getattr(args, "text", None) is not None:
        return args.text
    if getattr(args, "file", None):
        if args.file == "-":
            return sys.stdin.read()
        return read_text(Path(args.file))
    return None


def cmd_create(args) -> Outcome:
    req: dict = {}
    if args.title:
        req["title"] = args.title
    if args.project:
        req["project_id"] = args.project
    if args.lang:
        req["lang"] = args.lang
    text = _text_from_args(args)
    if text is not None:
        req["text"] = text
    if args.blocks:
        try:
            blocks = json.loads(args.blocks)
        except json.JSONDecodeError as exc:
            raise AppError("NF-E-003", message=f"--blocks 不是合法 JSON: {exc}", fix="传 JSON 数组") from exc
        if not isinstance(blocks, list):
            raise AppError("NF-E-003", message="--blocks 必须是 JSON 数组", fix="例如 '[{\"id\":\"b_01\",...}]'")
        req["blocks"] = blocks
    result = core.call_ok("draft-create", req)
    if args.out:
        write_json_atomic(Path(args.out), result)
    human = format_human(
        "草稿已创建",
        [("id", result.get("id")), ("blocks", len(result.get("blocks") or [])), ("digest", str(result.get("digest"))[:16] + "…")],
    )
    return Outcome(result=result, human=human)


def cmd_block(args) -> Outcome:
    draft = read_json(Path(args.draft))
    req = {"draft": draft, "op": args.op}
    if args.block:
        try:
            req["block"] = json.loads(args.block)
        except json.JSONDecodeError as exc:
            raise AppError("NF-E-003", message=f"--block 不是合法 JSON: {exc}", fix="传块对象") from exc
    if args.block_id:
        req["block_id"] = args.block_id
    if args.index is not None:
        req["index"] = args.index
    result = core.call_ok("draft-block-op", req)
    if args.out:
        write_json_atomic(Path(args.out), result)
    human = format_human(
        "块操作完成",
        [("op", args.op), ("blocks", len(result.get("blocks") or [])), ("digest", str(result.get("digest"))[:16] + "…")],
    )
    return Outcome(result=result, human=human)


def cmd_index(args) -> Outcome:
    idx = DraftIndex(Path(args.root))
    projects = idx.rebuild()
    result = {"schema": "nf-draft-index/1", "count": len(projects), "projects": projects}
    human = format_human("草稿索引已重建", [("项目数", len(projects)), ("索引", str(idx.path))])
    return Outcome(result=result, human=human)

def cmd_assemble(args) -> Outcome:
    draft = read_json(Path(args.draft))
    result = core.call_ok("quick-assemble", {"draft": draft})
    if args.out:
        Path(args.out).write_text(result.get("markdown") or "", encoding="utf-8", newline="\n")
    human = format_human(
        "草稿已装配",
        [("markdown", len(result.get("markdown") or "")), ("out", args.out or "(stdout JSON)")],
    )
    return Outcome(result=result, human=human)



def cmd_spec(args) -> Outcome:
    draft = read_json(Path(args.draft))
    result = core.call_ok("draft-to-spec", {"draft": draft})
    if args.out:
        write_json_atomic(Path(args.out), result)
    human = format_human("结构投影完成", [("spec", result.get("id")), ("sections", len(result.get("sections") or [])), ("slots", len(result.get("slots") or []))])
    return Outcome(result=result, human=human)
