"""quick：一句话/一段素材 → 草稿 → Markdown（无 AI，离线）。"""

from __future__ import annotations

import sys
from pathlib import Path

from .. import core
from ..errors import AppError
from ..io_utils import read_text
from .common import Outcome, format_human


def cmd_quick(args) -> Outcome:
    if args.text is not None:
        text = args.text
    elif args.file:
        text = sys.stdin.read() if args.file == "-" else read_text(Path(args.file))
    else:
        raise AppError("NF-E-003", message="需要 --text 或 --file", fix="给一段素材")
    draft = core.call_ok("draft-create", {"title": args.title or "未命名草稿", "text": text})
    out = core.call_ok("quick-assemble", {"draft": draft})
    if args.out:
        Path(args.out).write_text(out.get("markdown") or "", encoding="utf-8", newline="\n")
    human = format_human("Quick 完成", [("draft", draft.get("id")), ("markdown", len(out.get("markdown") or ""))])
    return Outcome(result={"draft": draft, "result": out}, human=human)
