"""nf integrity 桥：把主 nf_app CLI 的 \`nf integrity ...\` 转发到独立入口 nf_app.integrity_cli（保持独立入口不变）。"""
from __future__ import annotations

import contextlib
import io
import json

from .. import integrity_cli
from ..errors import AppError
from .common import Outcome


def cmd_integrity(args) -> Outcome:
    rest = list(getattr(args, "rest", []) or [])
    want_json = bool(getattr(args, "json", False))
    cleaned = []
    for tok in rest:
        if tok == "--json":
            want_json = True
        else:
            cleaned.append(tok)
    if want_json:
        args.json = True
    out = io.StringIO()
    err = io.StringIO()
    code = 0
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = int(integrity_cli.main(cleaned))
    except SystemExit as exc:
        c = exc.code
        code = 0 if c in (None, 0) else (int(c) if isinstance(c, int) else 2)
    raw = out.getvalue()
    err_text = err.getvalue()
    obj = None
    for line in reversed([x for x in raw.splitlines() if x.strip()]):
        try:
            obj = json.loads(line)
            break
        except ValueError:
            continue
    if code != 0:
        msg = None
        if isinstance(obj, dict) and obj.get("error"):
            msg = str(obj["error"])
        if not msg:
            msg = (err_text or raw or "integrity 操作失败").strip()[:1000]
        raise AppError("NF-E-003", message="integrity: " + msg,
                       fix="检查 nf integrity 参数/文件路径与完整性条件；独立入口 python -m nf_app.integrity_cli 仍可用",
                       exit=code, result=obj if obj is not None else {"ok": False, "output": raw.strip()[:2000]})
    if obj is None:
        obj = {"ok": True, "output": raw.strip()[:4000]}
    human = raw.strip() if raw.strip() else json.dumps(obj, ensure_ascii=False, sort_keys=True)
    return Outcome(result=obj, human=human, exit=0)
