"""edit：块级编辑的追加与重放（`nf-edit/1` 的命令面）。

设计取舍：
- 日志用 **JSONL**（一行一条 canonical JSON），因为它是 append-only 事实，不该被整体重写；
- 追加只走核心 `edit-append` 的校验（seq/prev/schema），CLI 不自己判链；
- 重放把结果写回 `--out`（缺省覆盖 `--doc`），并在 stderr 说明「改了哪些块」。
"""

from __future__ import annotations

import json
from pathlib import Path

from .. import core
from ..errors import AppError
from ..io_utils import read_json, read_text, write_json_atomic
from .common import Outcome, format_human


def _load_log(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    rows: list[dict] = []
    for line_no, line in enumerate(read_text(path).splitlines(), 1):
        text = line.strip()
        if not text:
            continue
        try:
            row = json.loads(text)
        except json.JSONDecodeError as exc:
            raise AppError(
                "NF-E-002",
                message=f"日志第 {line_no} 行不是合法 JSON：{exc}",
                fix="日志是 JSONL：一行一条 nf-edit/1",
            )
        if not isinstance(row, dict):
            raise AppError("NF-E-002", message=f"日志第 {line_no} 行不是对象", fix="按 nf-edit/1 写")
        rows.append(row)
    return rows


def _write_log(path: Path, rows: list[dict]) -> None:
    payload = "\n".join(json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":")) for r in rows)
    path.write_text(payload + ("\n" if payload else ""), encoding="utf-8", newline="\n")


def cmd_append(args) -> Outcome:
    log_path = Path(args.log)
    edit = read_json(Path(args.edit))
    rows = _load_log(log_path)
    result = core.call_ok("edit-append", {"log": rows, "edit": edit})
    new_rows = result.get("log") or []
    _write_log(log_path, new_rows)
    human = format_human(
        "编辑已追加",
        [
            ("op", edit.get("op_id")),
            ("seq", edit.get("seq")),
            ("op digest", str(result.get("op_digest"))[:16] + "…"),
            ("日志条数", len(new_rows)),
        ],
    )
    return Outcome(result=result, human=human)


def cmd_replay(args) -> Outcome:
    doc_path = Path(args.doc)
    doc = read_json(doc_path)
    rows = _load_log(Path(args.log))
    if not rows:
        raise AppError("NF-EDT-001", message="日志为空，没有可重放的编辑", fix="先 nf edit append")
    result = core.call_ok("edit-replay", {"doc": doc, "log": rows})
    applied = result.get("applied") or []
    if getattr(args, "dry_run", False):
        # 只验不写：用来在 CI/评审里确认这条日志还能重放，而不动工作区里的文档。
        human = format_human(
            "编辑可重放（dry-run，未写盘）",
            [
                ("条数", len(applied)),
                ("结果 digest", str(result.get("doc_digest"))[:16] + "…"),
                ("改动块", ", ".join(str(a.get("block")) for a in applied) or "（无）"),
            ],
        )
        return Outcome(result=result, human=human)
    out = Path(args.out) if args.out else doc_path
    write_json_atomic(out, result.get("doc"))
    human = format_human(
        "编辑已重放",
        [
            ("条数", len(applied)),
            ("文档", str(out)),
            ("digest", str(result.get("doc_digest"))[:16] + "…"),
            ("改动块", ", ".join(str(a.get("block")) for a in applied) or "（无）"),
        ],
    )
    return Outcome(result=result, human=human)
