"""nf net-http/1: shared stdlib HTTP(S) transport for opt-in network sources.

用于 V7-82 HTTP 扩展源、V7-84 HTTP 数据源与 OpenAI-compatible provider 适配器。
特性：仅 http/https；受限重定向（跨 origin 剥离 Authorization/Cookie/Proxy-Authorization）；
总超时（连接/响应/读取共享 deadline）；响应字节上限（Content-Length 预检 + 流式截断）；
截断检测（Content-Length 与实际字节不符）；secret 值脱敏；不记录请求头/秘密。
仅标准库；不包含任何生产端点或默认外部地址。
"""
from __future__ import annotations

import codecs
import http.client
import socket
import ssl
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlsplit

SCHEMES = ("http", "https")
DEFAULT_TIMEOUT = 5.0
MAX_TIMEOUT = 60.0
DEFAULT_MAX_BYTES = 8 * 1024 * 1024
MAX_BYTES_LIMIT = 64 * 1024 * 1024
DEFAULT_MAX_REDIRECTS = 3
MAX_REDIRECTS_LIMIT = 10
REDIRECT_STATUS = (301, 302, 303, 307, 308)
CHUNK = 64 * 1024
SENSITIVE_HEADERS = ("authorization", "proxy-authorization", "cookie")


class HttpError(Exception):
    """带稳定 reason 的传输错误；message 已脱敏，可直接落入 disconnected/error。"""

    def __init__(self, reason: str, message: str, *, status: int | None = None):
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.status = status


@dataclass
class Response:
    status: int
    url: str
    headers: dict[str, str]
    body: bytes


def redact(text: Any, secrets: Any = ()) -> Any:
    if not isinstance(text, str):
        return text
    out = text
    for sec in secrets or ():
        if isinstance(sec, str) and sec:
            out = out.replace(sec, "***")
    return out


def validate_url(url: Any, *, allow_query: bool = True) -> str:
    if not isinstance(url, str) or not url or len(url) > 4096:
        raise HttpError("invalid_url", "URL 非法或为空（仅允许 http/https 绝对地址）")
    if any(ord(ch) < 32 or ch == " " or ord(ch) == 127 for ch in url):
        raise HttpError("invalid_url", "URL 含控制字符/空白（仅允许 http/https 绝对地址）")
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise HttpError("invalid_url", "URL 无法解析: %s" % type(exc).__name__)
    scheme = parts.scheme.lower()
    if scheme not in SCHEMES:
        raise HttpError("unsupported_scheme", "仅允许 http/https URL（实际 scheme=%r）" % (scheme or "(none)"))
    if parts.username is not None or parts.password is not None:
        raise HttpError("userinfo_forbidden", "URL 不允许内嵌用户名/密码，请使用 credential_ref/env 引用")
    if not parts.hostname:
        raise HttpError("invalid_url", "URL 缺少主机名")
    try:
        _ = parts.port
    except ValueError:
        raise HttpError("invalid_url", "URL 端口非法")
    if parts.fragment:
        raise HttpError("fragment_forbidden", "URL 不允许 fragment")
    if not allow_query and parts.query:
        raise HttpError("query_forbidden", "源基址 URL 不允许 query 字符串")
    return url


def join_base(base: str, rel: str) -> str:
    """把已登记的源基址与相对路径拼接（基址 query/fragment 由调用方在登记时禁止）。"""
    return base.rstrip("/") + "/" + rel.lstrip("/")


def _effective_port(parts) -> int:
    return parts.port or (443 if parts.scheme.lower() == "https" else 80)


def _origin(url: str) -> tuple:
    parts = urlsplit(url)
    return (parts.scheme.lower(), (parts.hostname or "").lower(), _effective_port(parts))


def _timeout_message(timeout: float) -> str:
    return "HTTP 请求超时（timeout=%ss）" % ("%g" % timeout)


def _map_exception(exc: BaseException, timeout: float) -> HttpError:
    if isinstance(exc, HttpError):
        return exc
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return HttpError("timeout", _timeout_message(timeout))
    if isinstance(exc, ssl.SSLError):
        return HttpError("tls_error", "TLS 握手/证书校验失败: %s" % type(exc).__name__)
    if isinstance(exc, http.client.IncompleteRead):
        return HttpError("truncated", "HTTP 响应被截断（IncompleteRead）")
    if isinstance(exc, http.client.RemoteDisconnected):
        return HttpError("connection_closed", "对端在响应完成前关闭连接")
    if isinstance(exc, http.client.BadStatusLine):
        return HttpError("bad_status_line", "HTTP 响应状态行非法")
    if isinstance(exc, socket.gaierror):
        return HttpError("dns_error", "主机名解析失败")
    if isinstance(exc, ConnectionRefusedError):
        return HttpError("connection_refused", "连接被拒绝（对端未监听）")
    if isinstance(exc, http.client.HTTPException):
        return HttpError("http_protocol_error", "HTTP 协议错误: %s" % type(exc).__name__)
    if isinstance(exc, OSError):
        return HttpError("connection_error", "连接/读取失败: %s" % type(exc).__name__)
    return HttpError("http_error", "HTTP 传输失败: %s" % type(exc).__name__)


def _open(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = parts.hostname or ""
    port = _effective_port(parts)
    target = parts.path or "/"
    if parts.query:
        target += "?" + parts.query
    if scheme == "https":
        conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=ssl.create_default_context())
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request(method, target, body=body, headers=headers)
        resp = conn.getresponse()
    except BaseException:
        try:
            conn.close()
        except Exception:
            pass
        raise
    return resp, conn


def _read_body(resp, conn, max_bytes: int, deadline: float, timeout: float) -> bytes:
    declared: int | None = None
    raw_len = resp.getheader("Content-Length")
    if raw_len is not None:
        try:
            declared = int(raw_len.strip())
        except (TypeError, ValueError):
            raise HttpError("bad_content_length", "响应 Content-Length 非法")
        if declared < 0:
            raise HttpError("bad_content_length", "响应 Content-Length 为负")
        if declared > max_bytes:
            raise HttpError("response_too_large", "响应 Content-Length=%d 超过上限 %d 字节" % (declared, max_bytes))
    chunks: list[bytes] = []
    total = 0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise HttpError("timeout", _timeout_message(timeout))
        if conn.sock is not None:
            try:
                conn.sock.settimeout(max(0.001, remaining))
            except OSError:
                pass
        try:
            chunk = resp.read(min(CHUNK, max_bytes + 1 - total))
        except BaseException as exc:
            raise _map_exception(exc, timeout)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HttpError("response_too_large", "响应体超过上限 %d 字节" % max_bytes)
        chunks.append(chunk)
    if declared is not None and total != declared:
        raise HttpError("truncated", "响应实际字节数 %d 与 Content-Length %d 不符（截断）" % (total, declared))
    return b"".join(chunks)


def fetch(method: str, url: str, *, timeout: float = DEFAULT_TIMEOUT, max_bytes: int = DEFAULT_MAX_BYTES,
          headers: dict[str, str] | None = None, body: bytes | None = None,
          max_redirects: int = DEFAULT_MAX_REDIRECTS, follow_redirects: bool = True,
          secret_values: Any = ()) -> Response:
    """执行一次 HTTP(S) 请求并返回 Response；任何网络/策略失败抛脱敏的 HttpError。"""
    secrets = list(secret_values or ())
    if method not in ("GET", "POST"):
        raise HttpError("invalid_method", "仅支持 GET/POST")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not (0 < float(timeout) <= MAX_TIMEOUT):
        raise HttpError("invalid_timeout", "timeout 必须为 (0, %g] 秒" % MAX_TIMEOUT)
    timeout = float(timeout)
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not (1 <= max_bytes <= MAX_BYTES_LIMIT):
        raise HttpError("invalid_max_bytes", "max_bytes 必须为 1..%d 的整数" % MAX_BYTES_LIMIT)
    if isinstance(max_redirects, bool) or not isinstance(max_redirects, int) or not (0 <= max_redirects <= MAX_REDIRECTS_LIMIT):
        raise HttpError("invalid_max_redirects", "max_redirects 必须为 0..%d 的整数" % MAX_REDIRECTS_LIMIT)
    hdrs: dict[str, str] = {"Accept-Encoding": "identity", "Connection": "close", "User-Agent": "nfstudio-net-http/1"}
    for k, v in (headers or {}).items():
        if isinstance(k, str) and isinstance(v, str) and k and not any(ch in k + v for ch in "\r\n\x00"):
            hdrs[k] = v
    try:
        if body is not None and "Content-Length" not in {k.title(): k for k in hdrs}:
            hdrs["Content-Length"] = str(len(body))
        current = validate_url(url)
        deadline = time.monotonic() + timeout
        hops = 0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise HttpError("timeout", _timeout_message(timeout))
            try:
                resp, conn = _open(method, current, hdrs, body, max(0.001, remaining))
            except BaseException as exc:
                raise _map_exception(exc, timeout)
            try:
                status = int(resp.status)
                if follow_redirects and status in REDIRECT_STATUS:
                    loc = resp.getheader("Location")
                    if loc is None or not loc.strip():
                        raise HttpError("redirect_no_location", "HTTP %d 重定向缺少 Location" % status, status=status)
                    nxt = urljoin(current, loc.strip())
                    try:
                        nxt = validate_url(nxt)
                    except HttpError as exc:
                        if exc.reason == "unsupported_scheme":
                            raise HttpError("unsafe_redirect", "拒绝重定向到非 http/https 目标: %s" % (urlsplit(nxt).scheme or "(none)"), status=status)
                        raise HttpError("unsafe_redirect", "重定向目标非法（%s）" % exc.reason, status=status)
                    if method == "POST" and status in (301, 302, 303):
                        raise HttpError("redirect_post_forbidden", "POST 遇到 HTTP %d 重定向，拒绝自动改写为 GET" % status, status=status)
                    hops += 1
                    if hops > max_redirects:
                        raise HttpError("too_many_redirects", "重定向次数超过上限 %d" % max_redirects, status=status)
                    if _origin(nxt) != _origin(current):
                        for k in list(hdrs):
                            if k.lower() in SENSITIVE_HEADERS:
                                del hdrs[k]
                    current = nxt
                    continue
                payload = _read_body(resp, conn, max_bytes, deadline, timeout)
                out_headers = {str(k).lower(): str(v) for k, v in resp.getheaders()}
                return Response(status=status, url=current, headers=out_headers, body=payload)
            except HttpError:
                raise
            except BaseException as exc:
                raise _map_exception(exc, timeout)
            finally:
                try:
                    resp.close()
                except Exception:
                    pass
                try:
                    conn.close()
                except Exception:
                    pass
    except HttpError as exc:
        msg = redact(exc.message, secrets)
        raise HttpError(exc.reason, msg, status=exc.status)


def parse_content_type(value: str | None) -> tuple[str, str | None]:
    """返回 (小写 media type, charset 或 None)。缺失/非法时 media type 为空串。"""
    if not isinstance(value, str):
        return "", None
    parts = value.split(";")
    media = parts[0].strip().lower()
    charset: str | None = None
    for piece in parts[1:]:
        if "=" in piece:
            key, val = piece.split("=", 1)
            if key.strip().lower() == "charset":
                charset = val.strip().strip(chr(34)).strip(chr(39)).strip() or None
    return media, charset


def decode_text(body: bytes, content_type: str | None, *, default_encoding: str = "utf-8") -> str:
    """按 Content-Type charset（缺省 utf-8）解码；未知编码/坏字节抛 HttpError。"""
    _media, charset = parse_content_type(content_type)
    enc = charset or default_encoding
    try:
        codecs.lookup(enc)
    except (LookupError, TypeError):
        raise HttpError("unsupported_encoding", "不支持的响应字符集: %r" % (enc,))
    try:
        text = body.decode(enc)
    except (UnicodeDecodeError, LookupError, ValueError):
        raise HttpError("invalid_encoding", "响应字节无法按字符集 %r 解码" % (enc,))
    if text.startswith(chr(0xFEFF)):
        text = text[1:]
    return text
