"""nf-provider-http/1: real OpenAI-compatible chat completions adapter (opt-in network).

POST {base_url}/v1/chat/completions（或 base_url 已以 /v1 结尾时 append /chat/completions）。
api_key_ref 只允许 env:VAR 引用名；值仅从环境变量读入内存并放入 Authorization: Bearer 头，
绝不写入返回结果/异常消息/日志；错误消息统一脱敏。网络失败/非 2xx/坏 JSON/缺 choices 均抛出带
稳定 reason + status 的 ProviderHttpError；不包含任何生产端点或默认外部地址。
仅标准库 + net_http。
"""
from __future__ import annotations

import json
import os
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from . import net_http

SCHEMA = "nf-provider-http/1"
CRED_RE = re.compile(r"^env:[A-Z_][A-Z0-9_]{0,63}$")
DEFAULT_TIMEOUT = 10.0
DEFAULT_MAX_BYTES = 1_000_000
MAX_MESSAGE_CHARS = 1000
ROLES = ("system", "user", "assistant", "tool", "developer")


class ProviderHttpError(Exception):
    """脱敏后的 provider HTTP 错误；reason 稳定、message 可展示、provider_error 已清洗。"""

    def __init__(self, reason: str, message: str, *, status: int | None = None, provider_error: dict | None = None):
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.status = status
        self.provider_error = provider_error


def endpoint_for(base_url: str) -> str:
    """把 base_url 规范化为 chat completions endpoint（不发明 http 以外协议）。"""
    try:
        url = net_http.validate_url(base_url)
    except net_http.HttpError as exc:
        raise ProviderHttpError("invalid_base_url", "base_url 非法: " + exc.message)
    parts = urlsplit(url)
    if parts.query or parts.fragment:
        raise ProviderHttpError("invalid_base_url", "base_url 不允许 query/fragment")
    path = parts.path.rstrip("/")
    if path.endswith("/chat/completions") and "/v1/" in path:
        ep = path
    elif path.endswith("/v1"):
        ep = path + "/chat/completions"
    else:
        ep = path + "/v1/chat/completions"
    return urlunsplit((parts.scheme, parts.netloc, ep, "", ""))


def _as_int(v: Any) -> int | None:
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        return None
    return v


def normalize_usage(usage: Any) -> dict | None:
    if not isinstance(usage, dict):
        return None
    inp = _as_int(usage.get("prompt_tokens"))
    if inp is None:
        inp = _as_int(usage.get("input_tokens"))
    out = _as_int(usage.get("completion_tokens"))
    if out is None:
        out = _as_int(usage.get("output_tokens"))
    total = _as_int(usage.get("total_tokens"))
    if total is None and inp is not None and out is not None:
        total = inp + out
    return {"input_tokens": inp, "output_tokens": out, "total_tokens": total}


def _extract_text(choice: dict) -> str | None:
    msg = choice.get("message")
    if isinstance(msg, dict):
        content = msg.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            pieces = []
            for part in content:
                if isinstance(part, str):
                    pieces.append(part)
                elif isinstance(part, dict) and part.get("type") in (None, "text", "output_text") and isinstance(part.get("text"), str):
                    pieces.append(part["text"])
            if pieces:
                return "".join(pieces)
        if content is None:
            return ""
    legacy = choice.get("text")
    if isinstance(legacy, str):
        return legacy
    return None


def _clean_error(secrets: list[str], raw: Any) -> dict:
    """清洗 provider error 对象：脱敏 + 截断 + 仅保留常见标量字段。"""
    if not isinstance(raw, dict):
        msg = net_http.redact(str(raw), secrets)[:MAX_MESSAGE_CHARS] if raw is not None else "provider error"
        return {"message": msg, "type": None, "code": None}
    msg = raw.get("message")
    if not isinstance(msg, str):
        msg = json.dumps(raw, ensure_ascii=False, sort_keys=True)
    msg = net_http.redact(msg, secrets)[:MAX_MESSAGE_CHARS]
    typ = raw.get("type") if isinstance(raw.get("type"), str) else None
    code = raw.get("code") if isinstance(raw.get("code"), (str, int)) and not isinstance(raw.get("code"), bool) else None
    out = {"message": msg, "type": typ, "code": code}
    if isinstance(code, str):
        out["code"] = net_http.redact(code, secrets)[:200]
    return out


def _provider_error_from_body(body: bytes, secrets: list[str]) -> dict:
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        text = body[:MAX_MESSAGE_CHARS].decode("utf-8", "replace")
        return {"message": net_http.redact(text, secrets)[:MAX_MESSAGE_CHARS], "type": None, "code": None}
    if isinstance(data, dict):
        err = data.get("error", data.get("detail", data))
        return _clean_error(secrets, err)
    return _clean_error(secrets, data)


def _validate_messages(messages: Any) -> list[dict]:
    if not isinstance(messages, list) or not (1 <= len(messages) <= 200):
        raise ProviderHttpError("invalid_request", "messages 必须为 1..200 项数组")
    out = []
    for i, m in enumerate(messages):
        if not isinstance(m, dict):
            raise ProviderHttpError("invalid_request", "messages[%d] 必须为对象" % i)
        extra = set(m) - {"role", "content", "name"}
        if extra:
            raise ProviderHttpError("invalid_request", "messages[%d] 含未知字段: %s" % (i, ", ".join(sorted(extra))))
        if m.get("role") not in ROLES:
            raise ProviderHttpError("invalid_request", "messages[%d].role 非法" % i)
        content = m.get("content")
        if not isinstance(content, str) and not isinstance(content, list):
            raise ProviderHttpError("invalid_request", "messages[%d].content 必须为字符串或片段数组" % i)
        out.append(dict(m))
    return out


def _resolve_key(api_key_ref: Any) -> tuple[str | None, str]:
    if api_key_ref is None:
        return None, "none"
    if not isinstance(api_key_ref, str) or not CRED_RE.fullmatch(api_key_ref):
        raise ProviderHttpError("invalid_api_key_ref", "api_key_ref 仅允许 env:VAR 引用名（不接收明文 key）")
    var = api_key_ref[4:]
    val = os.environ.get(var)
    if not val:
        raise ProviderHttpError("api_key_missing", "环境变量 %s 未设置（api_key_ref 仅为引用名，不发请求）" % var)
    return val, var


def chat_completion(base_url: str, model: str, messages: list[dict], *, api_key_ref: str | None = None,
                    timeout: float = DEFAULT_TIMEOUT, max_bytes: int = DEFAULT_MAX_BYTES,
                    max_tokens: int | None = None, temperature: float | None = None,
                    extra: dict | None = None, max_redirects: int = 0,
                    secret_values: Any = ()) -> dict:
    """真实执行一次 OpenAI-compatible POST /v1/chat/completions；失败抛 ProviderHttpError。"""
    if not isinstance(model, str) or not model.strip() or len(model) > 200:
        raise ProviderHttpError("invalid_request", "model 必须为非空字符串")
    msgs = _validate_messages(messages)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not (0 < float(timeout) <= net_http.MAX_TIMEOUT):
        raise ProviderHttpError("invalid_timeout", "timeout 必须为 (0, %g] 秒" % net_http.MAX_TIMEOUT)
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not (1 <= max_bytes <= net_http.MAX_BYTES_LIMIT):
        raise ProviderHttpError("invalid_max_bytes", "max_bytes 必须为正整数")
    key, _var = _resolve_key(api_key_ref)
    endpoint = endpoint_for(base_url)
    payload: dict[str, Any] = {"model": model, "messages": msgs}
    if max_tokens is not None:
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 1:
            raise ProviderHttpError("invalid_request", "max_tokens 必须为正整数")
        payload["max_tokens"] = max_tokens
    if temperature is not None:
        if isinstance(temperature, bool) or not isinstance(temperature, (int, float)) or not (0 <= float(temperature) <= 2):
            raise ProviderHttpError("invalid_request", "temperature 必须为 0..2")
        payload["temperature"] = float(temperature)
    if extra is not None:
        if not isinstance(extra, dict):
            raise ProviderHttpError("invalid_request", "extra 必须为对象")
        for k, v in extra.items():
            if k not in payload:
                payload[k] = v
    try:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProviderHttpError("invalid_request", "请求体无法序列化为 JSON: %s" % type(exc).__name__)
    secrets = [s for s in ([key] if key else []) + list(secret_values or ()) if isinstance(s, str) and s]
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    try:
        resp = net_http.fetch("POST", endpoint, timeout=float(timeout), max_bytes=max_bytes, headers=headers,
                              body=body, max_redirects=max_redirects, follow_redirects=bool(max_redirects > 0),
                              secret_values=secrets)
    except net_http.HttpError as exc:
        mapping = {"timeout": "http_timeout", "response_too_large": "response_too_large",
                   "truncated": "http_truncated", "unsafe_redirect": "unsafe_redirect",
                   "too_many_redirects": "redirect_limit", "invalid_url": "invalid_base_url",
                   "unsupported_scheme": "invalid_base_url", "userinfo_forbidden": "invalid_base_url"}
        reason = mapping.get(exc.reason, "http_error")
        raise ProviderHttpError(reason, net_http.redact(exc.message, secrets), status=exc.status)
    if not (200 <= resp.status < 300):
        pe = _provider_error_from_body(resp.body, secrets)
        msg = pe["message"] or ("provider 返回 HTTP %d" % resp.status)
        reason = "http_4xx" if 400 <= resp.status < 500 else ("http_5xx" if resp.status >= 500 else "http_error")
        raise ProviderHttpError(reason, "provider HTTP %d: %s" % (resp.status, msg), status=resp.status, provider_error=pe)
    try:
        data = json.loads(resp.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ProviderHttpError("invalid_json", "provider 响应不是合法 UTF-8 JSON: %s" % type(exc).__name__, status=resp.status)
    if not isinstance(data, dict):
        raise ProviderHttpError("invalid_response", "provider 响应顶层必须为对象", status=resp.status)
    if "error" in data and data.get("error") and not data.get("choices"):
        pe = _clean_error(secrets, data.get("error"))
        raise ProviderHttpError("provider_error", "provider 返回 error: %s" % pe["message"], status=resp.status, provider_error=pe)
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ProviderHttpError("invalid_response", "provider 响应缺少非空 choices 数组", status=resp.status)
    choice = choices[0]
    text = _extract_text(choice)
    if text is None:
        raise ProviderHttpError("invalid_response", "provider choice 缺少 message.content/text", status=resp.status)
    usage = normalize_usage(data.get("usage"))
    finish = choice.get("finish_reason") if isinstance(choice.get("finish_reason"), str) else None
    return {
        "schema": SCHEMA,
        "ok": True,
        "status": resp.status,
        "endpoint": endpoint,
        "model": model,
        "response_model": data.get("model") if isinstance(data.get("model"), str) else None,
        "response_id": data.get("id") if isinstance(data.get("id"), str) else None,
        "text": text,
        "finish_reason": finish,
        "usage": usage,
        "error": None,
    }


def try_chat_completion(base_url: str, model: str, messages: list[dict], **kwargs: Any) -> dict:
    """不抛错版本：失败返回 {ok:false,error:{reason,message,provider_error}}（同样脱敏）。"""
    try:
        return chat_completion(base_url, model, messages, **kwargs)
    except ProviderHttpError as exc:
        return {"schema": SCHEMA, "ok": False, "status": exc.status, "endpoint": None, "text": None,
                "usage": None, "error": {"reason": exc.reason, "message": exc.message, "provider_error": exc.provider_error}}
