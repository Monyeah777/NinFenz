"""V7-59/60 provider_http 正式 CLI：nf provider-http chat（真实 OpenAI-compatible HTTP 请求，key 仅 env:VAR 引用，输出脱敏）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .. import provider_http as ph
from ..errors import AppError
from .common import Outcome


def _fail(exc: ph.ProviderHttpError) -> None:
    code = "NF-E-003" if exc.reason.startswith("invalid_") or exc.reason == "api_key_missing" else "NF-E-004"
    result = {"schema": ph.SCHEMA, "ok": False, "status": exc.status,
              "error": {"reason": exc.reason, "message": exc.message, "provider_error": exc.provider_error}}
    raise AppError(code, message="provider-http chat 失败：" + exc.message,
                   fix="检查 --base-url/--model/--messages/--api-key-ref（仅 env:VAR）与本地端点状态；错误已脱敏",
                   path="$", result=result)


def _parse_messages(args) -> list[dict]:
    raw = getattr(args, "messages", None)
    shortcuts = getattr(args, "message", None)
    if raw is not None and shortcuts:
        raise ph.ProviderHttpError("invalid_request", "--messages 与 --message 只能二选一")
    if raw is None:
        if not shortcuts:
            raise ph.ProviderHttpError("invalid_request", "需要 --messages JSON 或至少一个 --message ROLE:TEXT")
        msgs = []
        for item in shortcuts:
            if not isinstance(item, str) or not item:
                raise ph.ProviderHttpError("invalid_request", "--message 不能为空")
            role, text = "user", item
            if ":" in item:
                head, tail = item.split(":", 1)
                if head in ph.ROLES:
                    role, text = head, tail
            msgs.append({"role": role, "content": text})
        return msgs
    try:
        if raw == "-":
            data = sys.stdin.read()
        elif raw.startswith("@") or Path(raw).is_file():
            p = Path(raw[1:] if raw.startswith("@") else raw)
            data = p.read_text(encoding="utf-8")
        else:
            data = raw
        obj = json.loads(data)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ph.ProviderHttpError("invalid_request", "--messages 不是合法 JSON/文件不可读: %s" % str(exc)[:160])
    if not isinstance(obj, list):
        raise ph.ProviderHttpError("invalid_request", "--messages 必须是 JSON 数组")
    return obj


def cmd_chat(args) -> Outcome:
    want = getattr(args, "json", False)
    if "--json" in (getattr(args, "_argv", []) or []):
        want = True
    try:
        messages = _parse_messages(args)
        kwargs: dict[str, Any] = {"api_key_ref": getattr(args, "api_key_ref", None)}
        if getattr(args, "timeout", None) is not None:
            kwargs["timeout"] = args.timeout
        if getattr(args, "max_bytes", None) is not None:
            kwargs["max_bytes"] = args.max_bytes
        if getattr(args, "max_tokens", None) is not None:
            kwargs["max_tokens"] = args.max_tokens
        if getattr(args, "temperature", None) is not None:
            kwargs["temperature"] = args.temperature
        res = ph.chat_completion(getattr(args, "base_url", ""), getattr(args, "model", ""), messages, **kwargs)
    except ph.ProviderHttpError as exc:
        _fail(exc)
    u = res.get("usage") or {}
    human = ("provider-http chat ✓ · status=" + str(res["status"]) + " · model=" + str(res["model"])
             + (" → " + str(res["response_model"]) if res.get("response_model") else "")
             + " · finish=" + str(res.get("finish_reason"))
             + " · usage(in/out/total)=" + str(u.get("input_tokens")) + "/" + str(u.get("output_tokens")) + "/" + str(u.get("total_tokens"))
             + "\n" + str(res["text"]))
    return Outcome(result=res, human=human)
