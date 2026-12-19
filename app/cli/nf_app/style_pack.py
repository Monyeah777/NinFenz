"""V7-83 样式包（nf-style-pack/1，纯 Python）。

可分享样式包：字体/字号/行高/段距/页边距/封面/颜色 tokens；三格式通用
（markdown / docx / html 文档模型与投影）；show/preview 输出真实 tokens + CSS + HTML 样张；
apply 把样式应用到文档只改 style_ref/tokens/CSS/render，正文内容摘要逐字节保持；
diff 只读列出 changed token paths old→new + 左右并排样张；export/import 校验摘要；
verify 全量/单样式 fail-closed 检出篡改/过期。标准库 + canonical/errors；未接 Rust/MCP/Studio。
"""
from __future__ import annotations

import datetime
import io
import os
import re
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from html import escape as _escape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .canonical import JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError

NL = chr(10)
NLB = bytes([10])
PACK_SCHEMA = "nf-style-pack/1"
DOC_SCHEMA = "nf-style-pack-doc/1"
STATE_SCHEMA = "nf-style-pack-doc-state/1"
SHOW_SCHEMA = "nf-style-pack-show/1"
PREVIEW_SCHEMA = "nf-style-pack-preview/1"
APPLY_SCHEMA = "nf-style-pack-apply/1"
DIFF_SCHEMA = "nf-style-pack-diff/1"
EXPORT_SCHEMA = "nf-style-pack-export/1"
IMPORT_SCHEMA = "nf-style-pack-import/1"
VERIFY_SCHEMA = "nf-style-pack-verify/1"
LIST_SCHEMA = "nf-style-pack-list/1"
FORMATS = ("markdown", "docx", "html")
PACKS_DIR = "style-packs"
STATE_DIR = "style-pack-state"
STATE_DOCS_DIR = "style-pack-state/docs"
MAX_DOC_BYTES = 4 * 1024 * 1024
MAX_BLOCKS = 2000
MAX_NAME = 120
MAX_DESC = 500
MAX_FONT = 128
MAX_HISTORY = 200

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
SEMVER_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
STYLE_ID_RE = re.compile(r"^sty_[a-z0-9][a-z0-9_-]{2,47}$")
DOC_ID_RE = re.compile(r"^doc_[0-9a-f]{16}$")
HUMAN_RE = re.compile(r"^human:[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
BARE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MACHINE_RE = re.compile(r"(^|[^a-z0-9])(ai|bot|assistant|auto|system|model|llm|machine|agent|robot|gpt|claude|deepseek)([^a-z0-9]|$)")
COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")

PACK_KEYS = {"schema", "id", "name", "version", "description", "formats", "tokens", "created_at", "created_by", "pack_digest"}
TOKEN_KEYS = {"font_family", "font_size_pt", "heading_sizes_pt", "line_height", "paragraph_spacing_pt", "margins_pt", "cover", "colors"}
MARGIN_KEYS = {"top", "right", "bottom", "left"}
COVER_KEYS = {"title_size_pt", "subtitle_size_pt", "footer_size_pt", "rule"}
COLOR_KEYS = {"text", "heading", "accent", "background"}
REF_KEYS = {"id", "version", "pack_digest"}
STATE_KEYS = {"schema", "doc_id", "doc_format", "doc_source", "source_sha256", "source_bytes", "content_digest",
              "style_ref", "previous_style_ref", "applied_at", "applied_by", "history", "state_digest"}
HIST_KEYS = {"seq", "style_id", "style_version", "pack_digest", "applied_at", "applied_by", "content_digest",
             "prev_history_digest", "history_digest"}
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


# ---------------------------------------------------------------- 基础
def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, fix=fix, path=path, result=result)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _valid_at(v: Any) -> bool:
    if not isinstance(v, str) or not AT_RE.fullmatch(v):
        return False
    try:
        datetime.datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_at(at: Any) -> str:
    if at is None:
        return _now()
    if not _valid_at(at):
        _err("NF-SPK-001", "--at 必须为 UTC ISO YYYY-MM-DDTHH:MM:SSZ（实际 %r）" % (at,), path="$.at")
    return at


def _norm_hex(value: Any, flag: str) -> str | None:
    if value is None:
        return None
    if not _hex64(value):
        _err("NF-SPK-001", "%s 必须为 64 位小写十六进制 sha256（实际 %r）" % (flag, value), path="$.expect_digest")
    return value


def _norm_by(by: Any) -> str:
    if by is None:
        return "human:local"
    if not isinstance(by, str):
        _err("NF-SPK-001", "--by 必须为具名人类（human:<name> 或 <name>）", path="$.by")
    v = by.strip()
    name = v[6:] if v.startswith("human:") else v
    if not BARE_RE.fullmatch(name):
        _err("NF-SPK-001", "--by 非具名人类: %r（须 human:<name> 或 <name>，仅字母数字 . _ -）" % (by,), path="$.by")
    if MACHINE_RE.search(name.lower()):
        _err("NF-SPK-001", "--by 拒绝机器/占位身份: %r；须具名人类" % (by,), path="$.by")
    return "human:" + name


def _norm_root(root: str | Path | None) -> Path:
    return Path(root if root is not None else ".").expanduser().resolve()


def _lf_bytes(obj: Any) -> bytes:
    return canonical_bytes(obj) + NLB


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".nf-style-pack-tmp-", dir=str(path.parent))
    tmp_path = Path(tmp)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(str(tmp_path), str(path))
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def _check_style_id(style_id: Any) -> str:
    if not isinstance(style_id, str) or not STYLE_ID_RE.fullmatch(style_id):
        _err("NF-SPK-001", "样式 id 非法: %r（须 ^sty_[a-z0-9][a-z0-9_-]{2,47}$）" % (style_id,), path="$.style")
    return style_id


# ---------------------------------------------------------------- 校验（pack）
def _check_int(value: Any, name: str, lo: int, hi: int) -> None:
    if not _is_int(value) or value < lo or value > hi:
        raise ValueError("%s 必须为 %d..%d 整数（实际 %r）" % (name, lo, hi, value))


def _check_hexcolor(value: Any, name: str) -> None:
    if not isinstance(value, str) or not COLOR_RE.fullmatch(value):
        raise ValueError("%s 必须为 6 位小写 hex RGB 颜色（如 #111111；实际 %r）" % (name, value))


def _check_font(value: Any) -> None:
    if not isinstance(value, str) or not (1 <= len(value) <= MAX_FONT):
        raise ValueError("tokens.font_family 必须为 1..%d 非空字符串" % MAX_FONT)
    if value != value.strip():
        raise ValueError("tokens.font_family 不能首尾带空白")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError("tokens.font_family 不能含控制字符/换行")
    for bad in ('"', "'", ";", ",", "{", "}", "<", ">", "\\"):
        if bad in value:
            raise ValueError("tokens.font_family 不能含 CSS 特殊字符 %r" % bad)


def _check_ref(ref: Any, name: str) -> None:
    if not isinstance(ref, dict) or set(ref) != REF_KEYS:
        raise ValueError(name + " 必须恰为 {id,version,pack_digest}")
    if not isinstance(ref["id"], str) or not STYLE_ID_RE.fullmatch(ref["id"]):
        raise ValueError(name + ".id 非法: %r" % (ref["id"],))
    if not isinstance(ref["version"], str) or not SEMVER_RE.fullmatch(ref["version"]):
        raise ValueError(name + ".version 不是合法 SemVer 2.0.0: %r" % (ref["version"],))
    if not _hex64(ref["pack_digest"]):
        raise ValueError(name + ".pack_digest 非 64 位小写十六进制")


def _check_tokens(tokens: Any) -> None:
    if not isinstance(tokens, dict):
        raise ValueError("tokens 必须为对象")
    missing = TOKEN_KEYS - set(tokens)
    extra = set(tokens) - TOKEN_KEYS
    if missing:
        raise ValueError("tokens 缺少字段: " + ",".join(sorted(missing)))
    if extra:
        raise ValueError("tokens 含未知字段: " + ",".join(sorted(extra)))
    _check_font(tokens["font_family"])
    _check_int(tokens["font_size_pt"], "tokens.font_size_pt", 6, 72)
    hs = tokens["heading_sizes_pt"]
    if not isinstance(hs, list) or len(hs) != 3:
        raise ValueError("tokens.heading_sizes_pt 必须为恰好 3 个整数的数组 [h1,h2,h3]")
    for i, v in enumerate(hs):
        _check_int(v, "tokens.heading_sizes_pt[%d]" % i, 8, 144)
    if not (hs[0] > hs[1] > hs[2]):
        raise ValueError("tokens.heading_sizes_pt 必须严格递减（h1>h2>h3；实际 %r）" % (hs,))
    if hs[0] <= tokens["font_size_pt"]:
        raise ValueError("tokens.heading_sizes_pt[0] 必须大于 tokens.font_size_pt（标题应大于正文）")
    _check_int(tokens["line_height"], "tokens.line_height", 100, 300)
    _check_int(tokens["paragraph_spacing_pt"], "tokens.paragraph_spacing_pt", 0, 72)
    margins = tokens["margins_pt"]
    if not isinstance(margins, dict) or set(margins) != MARGIN_KEYS:
        raise ValueError("tokens.margins_pt 必须恰为 {top,right,bottom,left}")
    for k in ("top", "right", "bottom", "left"):
        _check_int(margins[k], "tokens.margins_pt." + k, 12, 200)
    cover = tokens["cover"]
    if not isinstance(cover, dict) or set(cover) != COVER_KEYS:
        raise ValueError("tokens.cover 必须恰为 {title_size_pt,subtitle_size_pt,footer_size_pt,rule}")
    _check_int(cover["title_size_pt"], "tokens.cover.title_size_pt", 16, 96)
    _check_int(cover["subtitle_size_pt"], "tokens.cover.subtitle_size_pt", 10, 72)
    _check_int(cover["footer_size_pt"], "tokens.cover.footer_size_pt", 6, 24)
    if not isinstance(cover["rule"], bool):
        raise ValueError("tokens.cover.rule 必须为布尔")
    if not (cover["title_size_pt"] > cover["subtitle_size_pt"] > cover["footer_size_pt"]):
        raise ValueError("tokens.cover 字号必须严格递减（title>subtitle>footer）")
    colors = tokens["colors"]
    if not isinstance(colors, dict) or set(colors) != COLOR_KEYS:
        raise ValueError("tokens.colors 必须恰为 {text,heading,accent,background}")
    for k in ("text", "heading", "accent", "background"):
        _check_hexcolor(colors[k], "tokens.colors." + k)


def validate_pack(obj: Any) -> dict:
    """nf-style-pack/1 语义 + closed 字段 + pack_digest 复算；非法抛 ValueError。"""
    if not isinstance(obj, dict):
        raise ValueError("pack 必须为 JSON 对象")
    keys = set(obj)
    missing = PACK_KEYS - keys
    extra = keys - PACK_KEYS
    if missing:
        raise ValueError("pack 缺少字段: " + ",".join(sorted(missing)))
    if extra:
        raise ValueError("pack 含未知字段: " + ",".join(sorted(extra)))
    if obj["schema"] != PACK_SCHEMA:
        raise ValueError("pack.schema 必须为 %r" % PACK_SCHEMA)
    if not isinstance(obj["id"], str) or not STYLE_ID_RE.fullmatch(obj["id"]):
        raise ValueError("pack.id 非法: %r（须 ^sty_[a-z0-9][a-z0-9_-]{2,47}$）" % (obj["id"],))
    name = obj["name"]
    if not isinstance(name, str) or not (1 <= len(name) <= MAX_NAME) or name != name.strip():
        raise ValueError("pack.name 必须为 1..%d 非空且首尾无空白字符串" % MAX_NAME)
    if CTRL_RE.search(name):
        raise ValueError("pack.name 不能含控制字符/换行")
    if "description" in obj:
        desc = obj["description"]
        if not isinstance(desc, str) or not (1 <= len(desc) <= MAX_DESC) or desc != desc.strip() or CTRL_RE.search(desc):
            raise ValueError("pack.description 必须为 1..%d 单行字符串" % MAX_DESC)
    version = obj["version"]
    if not isinstance(version, str) or len(version) > 100 or not SEMVER_RE.fullmatch(version):
        raise ValueError("pack.version 不是合法 SemVer 2.0.0: %r" % (version,))
    formats = obj["formats"]
    if not isinstance(formats, list) or tuple(formats) != FORMATS:
        raise ValueError("pack.formats 必须恰为 [\"markdown\",\"docx\",\"html\"]（三格式通用；实际 %r）" % (formats,))
    _check_tokens(obj["tokens"])
    if not _valid_at(obj["created_at"]):
        raise ValueError("pack.created_at 必须为 UTC YYYY-MM-DDTHH:MM:SSZ")
    if not isinstance(obj["created_by"], str) or not HUMAN_RE.fullmatch(obj["created_by"]):
        raise ValueError("pack.created_by 必须为 human:<name>（具名人类）")
    if not _hex64(obj["pack_digest"]):
        raise ValueError("pack.pack_digest 必须为 64 位小写十六进制")
    body = {k: v for k, v in obj.items() if k != "pack_digest"}
    expected = digest(body)
    if obj["pack_digest"] != expected:
        raise ValueError("pack_digest 不符（重算 %s）" % expected)
    return obj


def _parse_pack_bytes(raw: bytes, *, expected_id: str | None = None) -> dict:
    obj = loads_strict(raw)
    validate_pack(obj)
    if raw != canonical_bytes(obj) + NLB:
        raise ValueError("pack 文件必须为 canonical JSON + LF（UTF-8 无 BOM，sort_keys，无浮点，LF 结尾）")
    if expected_id is not None and obj["id"] != expected_id:
        raise ValueError("pack 文件名与 id 不符: 文件 %s / id %s" % (expected_id, obj["id"]))
    return obj


# ---------------------------------------------------------------- 校验（state）
def validate_state(obj: Any) -> dict:
    if not isinstance(obj, dict):
        raise ValueError("state 必须为 JSON 对象")
    keys = set(obj)
    missing = STATE_KEYS - keys
    extra = keys - STATE_KEYS
    if missing:
        raise ValueError("state 缺少字段: " + ",".join(sorted(missing)))
    if extra:
        raise ValueError("state 含未知字段: " + ",".join(sorted(extra)))
    if obj["schema"] != STATE_SCHEMA:
        raise ValueError("state.schema 必须为 %r" % STATE_SCHEMA)
    if not isinstance(obj["doc_id"], str) or not DOC_ID_RE.fullmatch(obj["doc_id"]):
        raise ValueError("state.doc_id 非法: %r" % (obj["doc_id"],))
    if obj["doc_format"] not in FORMATS:
        raise ValueError("state.doc_format 非法: %r" % (obj["doc_format"],))
    ds = obj["doc_source"]
    if not isinstance(ds, str) or not (1 <= len(ds) <= 1000) or CTRL_RE.search(ds):
        raise ValueError("state.doc_source 非法")
    if not _hex64(obj["source_sha256"]):
        raise ValueError("state.source_sha256 非 64 位小写十六进制")
    _check_int(obj["source_bytes"], "state.source_bytes", 1, MAX_DOC_BYTES)
    if not _hex64(obj["content_digest"]):
        raise ValueError("state.content_digest 非 64 位小写十六进制")
    _check_ref(obj["style_ref"], "state.style_ref")
    if obj["previous_style_ref"] is not None:
        _check_ref(obj["previous_style_ref"], "state.previous_style_ref")
    if not _valid_at(obj["applied_at"]):
        raise ValueError("state.applied_at 非法")
    if not isinstance(obj["applied_by"], str) or not HUMAN_RE.fullmatch(obj["applied_by"]):
        raise ValueError("state.applied_by 非法")
    history = obj["history"]
    if not isinstance(history, list) or not (1 <= len(history) <= MAX_HISTORY):
        raise ValueError("state.history 必须为 1..%d 条" % MAX_HISTORY)
    prev_hd = None
    for i, h in enumerate(history):
        if not isinstance(h, dict) or set(h) != HIST_KEYS:
            raise ValueError("state.history[%d] 字段集合非法" % i)
        if not _is_int(h["seq"]) or h["seq"] != i + 1:
            raise ValueError("state.history[%d].seq 必须为 %d" % (i, i + 1))
        _check_ref({"id": h["style_id"], "version": h["style_version"], "pack_digest": h["pack_digest"]},
                   "state.history[%d]" % i)
        if not _valid_at(h["applied_at"]):
            raise ValueError("state.history[%d].applied_at 非法" % i)
        if not isinstance(h["applied_by"], str) or not HUMAN_RE.fullmatch(h["applied_by"]):
            raise ValueError("state.history[%d].applied_by 非法" % i)
        if not _hex64(h["content_digest"]):
            raise ValueError("state.history[%d].content_digest 非法" % i)
        if h["prev_history_digest"] != prev_hd:
            raise ValueError("state.history[%d].prev_history_digest 链断裂（期望 %r）" % (i, prev_hd))
        if not _hex64(h["history_digest"]):
            raise ValueError("state.history[%d].history_digest 非法" % i)
        hb = {k: v for k, v in h.items() if k != "history_digest"}
        if h["history_digest"] != digest(hb):
            raise ValueError("state.history[%d].history_digest 不符（重算 %s）" % (i, digest(hb)))
        if i > 0 and history[i - 1]["style_id"] == h["style_id"] and history[i - 1]["pack_digest"] == h["pack_digest"]:
            raise ValueError("state.history 相邻条目不应为同一 style_ref")
        prev_hd = h["history_digest"]
    last = history[-1]
    if last["style_id"] != obj["style_ref"]["id"] or last["style_version"] != obj["style_ref"]["version"] \
            or last["pack_digest"] != obj["style_ref"]["pack_digest"]:
        raise ValueError("state.history 末条与 style_ref 不一致")
    if last["applied_at"] != obj["applied_at"] or last["applied_by"] != obj["applied_by"]:
        raise ValueError("state.history 末条与 applied_at/applied_by 不一致")
    if last["content_digest"] != obj["content_digest"]:
        raise ValueError("state.history 末条与 content_digest 不一致")
    expected_prev = None if len(history) == 1 else {
        "id": history[-2]["style_id"], "version": history[-2]["style_version"],
        "pack_digest": history[-2]["pack_digest"]}
    if obj["previous_style_ref"] != expected_prev:
        raise ValueError("state.previous_style_ref 与 history 链不一致")
    body = {k: v for k, v in obj.items() if k != "state_digest"}
    if not _hex64(obj["state_digest"]) or obj["state_digest"] != digest(body):
        raise ValueError("state.state_digest 不符（重算 %s）" % digest(body))
    return obj


# ---------------------------------------------------------------- 存储读取
def _packs_dir(root: Path) -> Path:
    return root / PACKS_DIR


def _states_dir(root: Path) -> Path:
    return root / STATE_DOCS_DIR


def _pack_path(root: Path, style_id: str) -> Path:
    return _packs_dir(root) / (style_id + ".json")


def _state_path(root: Path, doc_id: str) -> Path:
    return _states_dir(root) / (doc_id + ".json")


def _load_pack(root: Path, style_id: Any) -> dict:
    sid = _check_style_id(style_id)
    path = _pack_path(root, sid)
    if not path.is_file():
        _err("NF-SPK-002", "样式包未找到: %s（store 中不存在 %s/%s.json）" % (sid, PACKS_DIR, sid), path="$.style")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-SPK-003", "样式包不可读: %s (%s)" % (sid, exc), path=PACKS_DIR + "/" + sid + ".json")
    try:
        return _parse_pack_bytes(raw, expected_id=sid)
    except (ValueError, OSError) as exc:
        _err("NF-SPK-003", "样式包无效/被篡改: %s（%s）" % (sid, exc), path=PACKS_DIR + "/" + sid + ".json")


def _load_state(root: Path, path: Path, expected_id: str) -> dict:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-SPK-003", "样式状态记录不可读: %s (%s)" % (expected_id, exc), path=STATE_DOCS_DIR + "/" + expected_id + ".json")
    try:
        obj = loads_strict(raw)
        validate_state(obj)
        if raw != canonical_bytes(obj) + NLB:
            raise ValueError("状态记录必须为 canonical JSON + LF")
        if obj["doc_id"] != expected_id:
            raise ValueError("状态记录文件名与 doc_id 不符: %s / %s" % (expected_id, obj["doc_id"]))
    except (ValueError, OSError) as exc:
        _err("NF-SPK-003", "样式状态记录无效/被篡改: %s（%s）" % (expected_id, exc),
             path=STATE_DOCS_DIR + "/" + expected_id + ".json")
    return obj


# ---------------------------------------------------------------- 文档解析
class _DocHTMLParser(HTMLParser):
    """只抽取 h1/h2/h3/p 的文本块（忽略 head/style/script），保持块顺序。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list = []
        self._cur: str | None = None
        self._buf: list = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        low = tag.lower()
        if low in ("script", "style"):
            self._skip += 1
        elif low in ("h1", "h2", "h3", "p"):
            self._cur = low
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low in ("script", "style") and self._skip > 0:
            self._skip -= 1
            return
        if self._cur == low:
            text = " ".join("".join(self._buf).split())
            if text:
                if low == "p":
                    self.blocks.append({"kind": "paragraph", "text": text})
                else:
                    self.blocks.append({"kind": "heading", "level": int(low[1]), "text": text})
            self._cur = None
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._skip == 0 and self._cur is not None:
            self._buf.append(data)


def _parse_md(raw: bytes) -> list:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("markdown 文档不是 UTF-8: %s" % exc)
    if text.startswith("\ufeff"):
        raise ValueError("markdown 文档不能带 UTF-8 BOM")
    blocks: list = []
    para: list = []

    def flush() -> None:
        if para:
            joined = " ".join(x.strip() for x in para).strip()
            para.clear()
            if joined:
                blocks.append({"kind": "paragraph", "text": joined})

    for line in text.splitlines():
        s = line.strip()
        if not s:
            flush()
            continue
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", s)
        if m:
            flush()
            level = len(m.group(1))
            body = m.group(2).strip()
            if level > 3:
                raise ValueError("markdown 标题层级仅支持 1..3（实际 %d）" % level)
            if not body:
                raise ValueError("markdown 标题文本为空")
            blocks.append({"kind": "heading", "level": level, "text": body})
        else:
            para.append(s)
    flush()
    return blocks


def _parse_html(raw: bytes) -> list:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("html 文档不是 UTF-8: %s" % exc)
    if text.startswith("\ufeff"):
        raise ValueError("html 文档不能带 UTF-8 BOM")
    parser = _DocHTMLParser()
    try:
        parser.feed(text)
        parser.close()
    except Exception as exc:  # noqa: BLE001 - HTMLParser 解析异常统一归为输入非法
        raise ValueError("html 文档解析失败: %s" % exc)
    return parser.blocks


def _parse_docx(raw: bytes) -> list:
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError("docx 不是合法 zip: %s" % exc)
    with zf:
        try:
            info = zf.getinfo("word/document.xml")
        except KeyError:
            raise ValueError("docx 缺少 word/document.xml")
        if info.file_size > MAX_DOC_BYTES:
            raise ValueError("docx word/document.xml 过大")
        try:
            xml = zf.read(info)
        except Exception as exc:  # noqa: BLE001
            raise ValueError("docx word/document.xml 读取失败: %s" % exc)
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ValueError("docx word/document.xml 非法 XML: %s" % exc)
    body = root.find(W_NS + "body")
    if body is None:
        raise ValueError("docx 缺少 w:body")
    blocks: list = []
    for p in body.findall(W_NS + "p"):
        ppr = p.find(W_NS + "pPr")
        style = ppr.find(W_NS + "pStyle") if ppr is not None else None
        val = style.get(W_NS + "val") if style is not None else ""
        text = "".join(t.text or "" for t in p.iter(W_NS + "t")).strip()
        if not text:
            continue
        if val in ("Heading1", "Heading2", "Heading3"):
            blocks.append({"kind": "heading", "level": int(val[-1]), "text": text})
        else:
            blocks.append({"kind": "paragraph", "text": text})
    return blocks


def _validate_doc_model(obj: Any) -> tuple:
    if not isinstance(obj, dict) or set(obj) != {"schema", "format", "blocks"}:
        raise ValueError("文档模型必须恰为 {schema,format,blocks}（nf-style-pack-doc/1）")
    if obj["schema"] != DOC_SCHEMA:
        raise ValueError("文档模型 schema 必须为 %r" % DOC_SCHEMA)
    fmt = obj["format"]
    if fmt not in FORMATS:
        raise ValueError("文档模型 format 必须为 markdown|docx|html")
    blocks = obj["blocks"]
    if not isinstance(blocks, list) or not (1 <= len(blocks) <= MAX_BLOCKS):
        raise ValueError("文档模型 blocks 必须为 1..%d 项数组" % MAX_BLOCKS)
    out = []
    for i, b in enumerate(blocks):
        if not isinstance(b, dict):
            raise ValueError("blocks[%d] 必须为对象" % i)
        kind = b.get("kind")
        if kind == "heading":
            if set(b) != {"kind", "level", "text"}:
                raise ValueError("blocks[%d] heading 字段必须恰为 {kind,level,text}" % i)
            if not _is_int(b["level"]) or b["level"] not in (1, 2, 3):
                raise ValueError("blocks[%d].level 必须为 1..3" % i)
        elif kind == "paragraph":
            if set(b) != {"kind", "text"}:
                raise ValueError("blocks[%d] paragraph 字段必须恰为 {kind,text}" % i)
        else:
            raise ValueError("blocks[%d].kind 必须为 heading|paragraph" % i)
        t = b["text"]
        if not isinstance(t, str) or not t.strip() or "\n" in t or "\r" in t:
            raise ValueError("blocks[%d].text 必须为非空单行字符串" % i)
        if kind == "heading":
            out.append({"kind": "heading", "level": b["level"], "text": t.strip()})
        else:
            out.append({"kind": "paragraph", "text": t.strip()})
    return fmt, out


def _parse_document(path: Path, raw: bytes) -> tuple:
    if len(raw) == 0:
        raise ValueError("文档为空")
    if len(raw) > MAX_DOC_BYTES:
        raise ValueError("文档超过 %d 字节上限" % MAX_DOC_BYTES)
    suffix = path.suffix.lower()
    if suffix == ".json":
        obj = loads_strict(raw)
        fmt, blocks = _validate_doc_model(obj)
    elif suffix in (".md", ".markdown"):
        fmt, blocks = "markdown", _parse_md(raw)
    elif suffix in (".html", ".htm"):
        fmt, blocks = "html", _parse_html(raw)
    elif suffix == ".docx":
        fmt, blocks = "docx", _parse_docx(raw)
    else:
        raise ValueError("不支持的文档后缀 %r（支持 .md/.markdown/.html/.htm/.docx/.json 文档模型）" % suffix)
    if not blocks:
        raise ValueError("文档未解析到任何标题/段落内容")
    if len(blocks) > MAX_BLOCKS:
        raise ValueError("文档块数超过上限 %d" % MAX_BLOCKS)
    return fmt, blocks


def _content_from_blocks(blocks: list) -> dict:
    plain = NL.join(b["text"] for b in blocks)
    headings = [b for b in blocks if b["kind"] == "heading"]
    title = headings[0]["text"] if headings else ""
    structure = {
        "blocks": len(blocks),
        "headings": len(headings),
        "heading_levels": [b["level"] for b in headings],
        "paragraphs": len(blocks) - len(headings),
        "words": len(plain.split()),
        "chars": len(plain),
        "non_space_chars": sum(1 for ch in plain if not ch.isspace()),
    }
    body = {"schema": "nf-style-pack-content/1", "title": title, "blocks": blocks,
            "plain_text": plain, "structure": structure}
    content_digest = digest(body)
    return {"title": title, "blocks": blocks, "plain_text": plain, "structure": structure,
            "content_digest": content_digest, "words": structure["words"], "chars": structure["chars"],
            "blocks_count": structure["blocks"], "headings_count": structure["headings"]}


# ---------------------------------------------------------------- 渲染
def _line_height_css(lh: int) -> str:
    whole, frac = divmod(lh, 100)
    if frac == 0:
        return str(whole)
    return (str(whole) + "." + ("%02d" % frac).rstrip("0"))


def render_css(tokens: dict) -> str:
    font = tokens["font_family"]
    lh = _line_height_css(tokens["line_height"])
    m = tokens["margins_pt"]
    hs = tokens["heading_sizes_pt"]
    cov = tokens["cover"]
    col = tokens["colors"]
    lines = [
        "/* nf-style-pack/1 deterministic stylesheet (generated from tokens) */",
        "@page { size: A4; margin: %dpt %dpt %dpt %dpt; }" % (m["top"], m["right"], m["bottom"], m["left"]),
        "html { background: %s; }" % col["background"],
        "body { margin: 0; font-family: \"%s\", serif; font-size: %dpt; line-height: %s; color: %s; background: %s; }"
        % (font, tokens["font_size_pt"], lh, col["text"], col["background"]),
        "h1, h2, h3 { font-family: \"%s\", serif; color: %s; font-weight: 700; margin: 0 0 %dpt 0; line-height: %s; }"
        % (font, col["heading"], tokens["paragraph_spacing_pt"], lh),
        "h1 { font-size: %dpt; }" % hs[0],
        "h2 { font-size: %dpt; }" % hs[1],
        "h3 { font-size: %dpt; }" % hs[2],
        "p { font-size: %dpt; color: %s; line-height: %s; margin: 0 0 %dpt 0; }"
        % (tokens["font_size_pt"], col["text"], lh, tokens["paragraph_spacing_pt"]),
        ".nf-cover-title { font-family: \"%s\", serif; font-size: %dpt; color: %s; line-height: %s; margin: 0 0 %dpt 0; }"
        % (font, cov["title_size_pt"], col["heading"], lh, tokens["paragraph_spacing_pt"]),
        ".nf-cover-subtitle { font-family: \"%s\", serif; font-size: %dpt; color: %s; line-height: %s; margin: 0 0 %dpt 0; }"
        % (font, cov["subtitle_size_pt"], col["accent"], lh, tokens["paragraph_spacing_pt"]),
        ".nf-cover-footer { font-family: \"%s\", serif; font-size: %dpt; color: %s; line-height: %s; margin: 0; }"
        % (font, cov["footer_size_pt"], col["text"], lh),
    ]
    if cov["rule"]:
        lines.append(".nf-cover-rule { border: 0; border-top: 1.5pt solid %s; margin: %dpt 0; }"
                     % (col["accent"], tokens["paragraph_spacing_pt"]))
    else:
        lines.append(".nf-cover-rule { display: none; }")
    lines.append(".nf-accent { color: %s; }" % col["accent"])
    return NL.join(lines) + NL


def _sample_texts(pack: dict) -> dict:
    tokens = pack["tokens"]
    font = tokens["font_family"]
    hs = tokens["heading_sizes_pt"]
    cov = tokens["cover"]
    col = tokens["colors"]
    lh = _line_height_css(tokens["line_height"])
    return {
        "cover_title": "样式样张 · 封面标题",
        "cover_subtitle": "副标题 · " + pack["name"],
        "cover_footer": pack["name"] + " " + pack["version"] + " · 页脚",
        "headings": [
            "一级标题 · 字号 %dpt" % hs[0],
            "二级标题 · 字号 %dpt" % hs[1],
            "三级标题 · 字号 %dpt" % hs[2],
        ],
        "paragraphs": [
            "正文示例：字体 " + font + "，字号 %dpt，行高 %s，段后距 %dpt。"
            % (tokens["font_size_pt"], lh, tokens["paragraph_spacing_pt"]),
            "第二段正文：用于对照段间距、行高与正文颜色 " + col["text"] + " 的样张文字。",
            "第三段正文：强调色 " + col["accent"] + " 与标题色 " + col["heading"] + " 共同构成本样式。",
        ],
    }


def _preview_for_pack(pack: dict) -> dict:
    tokens = pack["tokens"]
    hs = tokens["heading_sizes_pt"]
    cov = tokens["cover"]
    col = tokens["colors"]
    css = render_css(tokens)
    txt = _sample_texts(pack)
    e = _escape
    html = NL.join([
        "<!doctype html>",
        "<html lang=\"zh-CN\">",
        "<head>",
        "<meta charset=\"utf-8\">",
        "<title>%s · 样式样张</title>" % e(pack["name"]),
        "<style>",
        css.rstrip(NL),
        "</style>",
        "</head>",
        "<body>",
        "<article class=\"nf-document nf-sample\" data-style-id=\"%s\" data-style-version=\"%s\" data-pack-digest=\"%s\">"
        % (pack["id"], pack["version"], pack["pack_digest"]),
        "<header class=\"nf-cover\">",
        "<h1 class=\"nf-cover-title\">%s</h1>" % e(txt["cover_title"]),
        "<p class=\"nf-cover-subtitle\">%s</p>" % e(txt["cover_subtitle"]),
        "<hr class=\"nf-cover-rule\">",
        "<footer class=\"nf-cover-footer\">%s</footer>" % e(txt["cover_footer"]),
        "</header>",
        "<section class=\"nf-body\">",
        "<h1>%s</h1>" % e(txt["headings"][0]),
        "<p>%s</p>" % e(txt["paragraphs"][0]),
        "<h2>%s</h2>" % e(txt["headings"][1]),
        "<p>%s</p>" % e(txt["paragraphs"][1]),
        "<h3>%s</h3>" % e(txt["headings"][2]),
        "<p>%s <span class=\"nf-accent\">%s</span></p>" % (e(txt["paragraphs"][2]), e(col["accent"])),
        "</section>",
        "</article>",
        "</body>",
        "</html>",
    ]) + NL
    samples = {
        "cover": {
            "title": {"text": txt["cover_title"], "font_size_pt": cov["title_size_pt"], "color": col["heading"]},
            "subtitle": {"text": txt["cover_subtitle"], "font_size_pt": cov["subtitle_size_pt"], "color": col["accent"]},
            "footer": {"text": txt["cover_footer"], "font_size_pt": cov["footer_size_pt"], "color": col["text"]},
            "rule": cov["rule"],
        },
        "headings": [
            {"level": 1, "text": txt["headings"][0], "font_size_pt": hs[0], "color": col["heading"]},
            {"level": 2, "text": txt["headings"][1], "font_size_pt": hs[1], "color": col["heading"]},
            {"level": 3, "text": txt["headings"][2], "font_size_pt": hs[2], "color": col["heading"]},
        ],
        "body": {"text": txt["paragraphs"][0], "font_family": tokens["font_family"],
                 "font_size_pt": tokens["font_size_pt"], "line_height": tokens["line_height"],
                 "line_height_css": _line_height_css(tokens["line_height"]), "color": col["text"],
                 "background": col["background"]},
        "paragraphs": [
            {"index": i + 1, "text": txt["paragraphs"][i], "font_size_pt": tokens["font_size_pt"],
             "paragraph_spacing_pt": tokens["paragraph_spacing_pt"], "line_height": tokens["line_height"]}
            for i in range(3)
        ],
    }
    style = {"id": pack["id"], "name": pack["name"], "version": pack["version"], "pack_digest": pack["pack_digest"]}
    body = {"schema": PREVIEW_SCHEMA, "style": style, "tokens": tokens, "formats": list(pack["formats"]),
            "css": css, "html": html, "samples": samples}
    preview_digest = digest(body)
    body["preview_digest"] = preview_digest
    body["result_digest"] = digest(body)
    return body


def _pack_ref(pack: dict) -> dict:
    return {"id": pack["id"], "version": pack["version"], "pack_digest": pack["pack_digest"]}


def _style_ref(pack: dict) -> dict:
    return {"id": pack["id"], "version": pack["version"], "pack_digest": pack["pack_digest"]}


def _render_doc_html(pack: dict, content: dict, css: str) -> str:
    tokens = pack["tokens"]
    bits = [
        "<!doctype html>",
        "<html lang=\"zh-CN\">",
        "<head>",
        "<meta charset=\"utf-8\">",
        "<title>%s</title>" % _escape(content["title"] or pack["name"]),
        "<style>",
        css.rstrip(NL),
        "</style>",
        "</head>",
        "<body>",
        "<article class=\"nf-document\" data-style-id=\"%s\" data-style-version=\"%s\" data-pack-digest=\"%s\" data-content-digest=\"%s\">"
        % (pack["id"], pack["version"], pack["pack_digest"], content["content_digest"]),
    ]
    for b in content["blocks"]:
        if b["kind"] == "heading":
            lv = b["level"]
            bits.append("<h%d>%s</h%d>" % (lv, _escape(b["text"]), lv))
        else:
            bits.append("<p>%s</p>" % _escape(b["text"]))
    bits += ["</article>", "</body>", "</html>"]
    return NL.join(bits) + NL


def _render_doc_markdown(pack: dict, content: dict) -> str:
    lines = ["<!-- nf-style-pack style_id=%s style_version=%s pack_digest=%s content_digest=%s -->"
             % (pack["id"], pack["version"], pack["pack_digest"], content["content_digest"]), ""]
    for b in content["blocks"]:
        if b["kind"] == "heading":
            lines.append("#" * b["level"] + " " + b["text"])
        else:
            lines.append(b["text"])
        lines.append("")
    return NL.join(lines).rstrip(NL) + NL


def _docx_projection(pack: dict, content: dict) -> dict:
    tokens = pack["tokens"]
    hs = tokens["heading_sizes_pt"]
    col = tokens["colors"]
    paras = []
    for i, b in enumerate(content["blocks"]):
        if b["kind"] == "heading":
            lv = b["level"]
            paras.append({"index": i, "kind": "heading", "level": lv, "style": "Heading%d" % lv,
                          "text": b["text"], "font_family": tokens["font_family"], "font_size_pt": hs[lv - 1],
                          "color": col["heading"], "line_height": tokens["line_height"],
                          "space_after_pt": tokens["paragraph_spacing_pt"]})
        else:
            paras.append({"index": i, "kind": "paragraph", "level": None, "style": "Normal",
                          "text": b["text"], "font_family": tokens["font_family"],
                          "font_size_pt": tokens["font_size_pt"], "color": col["text"],
                          "line_height": tokens["line_height"],
                          "space_after_pt": tokens["paragraph_spacing_pt"]})
    return {
        "format": "docx",
        "style_ref": _style_ref(pack),
        "page": {"size": "A4", "margins_pt": dict(tokens["margins_pt"])},
        "defaults": {"font_family": tokens["font_family"], "font_size_pt": tokens["font_size_pt"],
                     "line_height": tokens["line_height"], "color": col["text"]},
        "colors": dict(col),
        "cover": dict(tokens["cover"]),
        "paragraphs": paras,
    }


def _render_digest(css: str, styled_html: str, styled_markdown: str, docx_projection: dict) -> str:
    return digest({"schema": "nf-style-pack-render/1", "css": css, "styled_html": styled_html,
                   "styled_markdown": styled_markdown, "docx_projection": docx_projection})


# ---------------------------------------------------------------- 只读：list / show / preview / diff
def list_packs(root: str | Path | None = None) -> dict:
    rt = _norm_root(root)
    packs = []
    invalid = []
    pdir = _packs_dir(rt)
    if pdir.is_dir():
        for path in sorted(pdir.glob("*.json")):
            sid = path.stem
            try:
                pack = _load_pack_file(rt, path, sid)
            except (ValueError, OSError) as exc:
                invalid.append({"file": PACKS_DIR + "/" + path.name, "code": "NF-SPK-003", "message": str(exc)})
                continue
            t = pack["tokens"]
            packs.append({"id": pack["id"], "name": pack["name"], "version": pack["version"],
                          "pack_digest": pack["pack_digest"], "formats": list(pack["formats"]),
                          "font_family": t["font_family"], "font_size_pt": t["font_size_pt"],
                          "heading_sizes_pt": list(t["heading_sizes_pt"]), "line_height": t["line_height"],
                          "paragraph_spacing_pt": t["paragraph_spacing_pt"],
                          "created_at": pack["created_at"], "created_by": pack["created_by"],
                          "state": "current"})
    body = {"schema": LIST_SCHEMA, "packs": packs, "invalid": invalid, "count": len(packs),
            "invalid_count": len(invalid)}
    body["list_digest"] = digest({"packs": packs, "invalid": invalid})
    body["result_digest"] = digest(body)
    return body


def _load_pack_file(root: Path, path: Path, sid: str) -> dict:
    raw = path.read_bytes()
    return _parse_pack_bytes(raw, expected_id=sid)


def show(root: str | Path | None, style_id: Any) -> dict:
    rt = _norm_root(root)
    pack = _load_pack(rt, style_id)
    preview = _preview_for_pack(pack)
    body = {"schema": SHOW_SCHEMA, "state": "current", "pack": pack, "tokens": pack["tokens"],
            "formats": list(pack["formats"]), "preview": preview}
    body["result_digest"] = digest(body)
    return body


def preview(root: str | Path | None, style_id: Any) -> dict:
    rt = _norm_root(root)
    pack = _load_pack(rt, style_id)
    return _preview_for_pack(pack)


def _flatten_tokens(tokens: dict) -> dict:
    out: dict = {}
    for k in ("font_family", "font_size_pt", "heading_sizes_pt", "line_height", "paragraph_spacing_pt"):
        out["tokens." + k] = tokens[k]
    for k in ("top", "right", "bottom", "left"):
        out["tokens.margins_pt." + k] = tokens["margins_pt"][k]
    for k in ("title_size_pt", "subtitle_size_pt", "footer_size_pt", "rule"):
        out["tokens.cover." + k] = tokens["cover"][k]
    for k in ("text", "heading", "accent", "background"):
        out["tokens.colors." + k] = tokens["colors"][k]
    return out


def diff(root: str | Path | None, style_a: Any, style_b: Any) -> dict:
    rt = _norm_root(root)
    pa = _load_pack(rt, style_a)
    pb = _load_pack(rt, style_b)
    fa = _flatten_tokens(pa["tokens"])
    fb = _flatten_tokens(pb["tokens"])
    changed = []
    for path in sorted(fa):
        if fa[path] != fb[path]:
            changed.append({"path": path, "old": fa[path], "new": fb[path]})
    meta = []
    for key in ("name", "version"):
        if pa[key] != pb[key]:
            meta.append({"path": key, "old": pa[key], "new": pb[key]})
    preview_a = _preview_for_pack(pa)
    preview_b = _preview_for_pack(pb)
    body = {
        "schema": DIFF_SCHEMA,
        "left": {"id": pa["id"], "name": pa["name"], "version": pa["version"], "pack_digest": pa["pack_digest"]},
        "right": {"id": pb["id"], "name": pb["name"], "version": pb["version"], "pack_digest": pb["pack_digest"]},
        "no_changes": (not changed) and (not meta),
        "changed": changed,
        "changed_count": len(changed),
        "meta_changes": meta,
        "preview": {"left": preview_a, "right": preview_b},
    }
    body["diff_digest"] = digest({"left": body["left"], "right": body["right"], "changed": changed,
                                  "meta_changes": meta})
    body["result_digest"] = digest(body)
    return body


# ---------------------------------------------------------------- apply
def _doc_id(doc_format: str, raw: bytes) -> str:
    return "doc_" + sha256_hex(doc_format.encode("utf-8") + NLB + raw)[:16]


def _doc_source_display(root: Path, doc_path: Path) -> str:
    resolved = doc_path.resolve()
    try:
        rel = resolved.relative_to(root)
        return rel.as_posix()
    except ValueError:
        return resolved.as_posix()


def _resolve_source_path(root: Path, doc_source: str) -> Path:
    p = Path(doc_source)
    if p.is_absolute() or re.match(r"^[A-Za-z]:/", doc_source):
        return Path(p)
    return root / p


def _history_entry(seq: int, style_ref: dict, applied_at: str, applied_by: str, content_digest: str,
                   prev_hd: str | None) -> dict:
    h = {"seq": seq, "style_id": style_ref["id"], "style_version": style_ref["version"],
         "pack_digest": style_ref["pack_digest"], "applied_at": applied_at, "applied_by": applied_by,
         "content_digest": content_digest, "prev_history_digest": prev_hd}
    h["history_digest"] = digest(h)
    return h


def apply(root: str | Path | None, doc_path: Any, style_id: Any, *, at: str | None = None,
          by: str | None = None, expect_digest: str | None = None) -> dict:
    rt = _norm_root(root)
    sid = _check_style_id(style_id)
    exp = _norm_hex(expect_digest, "--expect-digest")
    ats = _norm_at(at)
    actor = _norm_by(by)
    if not isinstance(doc_path, (str, Path)) or str(doc_path) == "":
        _err("NF-SPK-001", "--doc 必须为文档路径", path="$.doc")
    dp = Path(doc_path).expanduser()
    if not dp.exists():
        _err("NF-SPK-002", "文档未找到: %s" % dp, path="$.doc")
    if not dp.is_file():
        _err("NF-SPK-001", "--doc 不是普通文件: %s" % dp, path="$.doc")
    try:
        raw = dp.read_bytes()
    except OSError as exc:
        _err("NF-SPK-001", "文档不可读: %s (%s)" % (dp, exc), path="$.doc")
    try:
        doc_format, blocks = _parse_document(dp, raw)
    except JsonParseError as exc:
        _err("NF-SPK-001", "文档模型 JSON 非法: %s" % exc, path="$.doc")
    except ValueError as exc:
        _err("NF-SPK-001", "文档解析失败: %s" % exc, path="$.doc")
    source_sha = sha256_hex(raw)
    doc_id = _doc_id(doc_format, raw)
    content = _content_from_blocks(blocks)
    pack = _load_pack(rt, sid)
    if exp is not None and exp != pack["pack_digest"]:
        _err("NF-SPK-004", "--expect-digest 与当前样式包 pack_digest 不符（stale）；零写", path="$.expect_digest")
    doc_source = _doc_source_display(rt, dp)
    style_ref = _style_ref(pack)
    spath = _state_path(rt, doc_id)
    old = None
    if spath.exists():
        old = _load_state(rt, spath, doc_id)
        if old["doc_format"] != doc_format or old["source_sha256"] != source_sha or old["source_bytes"] != len(raw) \
                or old["content_digest"] != content["content_digest"]:
            _err("NF-SPK-003", "已存样式状态记录与当前文档不一致（被篡改或摘要不符）: %s" % doc_id,
                 path=STATE_DOCS_DIR + "/" + doc_id + ".json")

    # 渲染（纯函数，基于 tokens + 内容块）
    tokens = pack["tokens"]
    css = render_css(tokens)
    styled_html = _render_doc_html(pack, content, css)
    styled_markdown = _render_doc_markdown(pack, content)
    docx_proj = _docx_projection(pack, content)
    render_digest = _render_digest(css, styled_html, styled_markdown, docx_proj)
    preserved = (
        all(_escape(b["text"]) in styled_html for b in content["blocks"])
        and all(b["text"] in styled_markdown for b in content["blocks"])
        and [p["text"] for p in docx_proj["paragraphs"]] == [b["text"] for b in content["blocks"]]
    )
    if not preserved:
        _err("NF-SPK-003", "内部不变量失败：渲染输出未完整保留正文内容；零写")

    same_style = old is not None and old["style_ref"] == style_ref
    same_source = old is not None and old["doc_source"] == doc_source
    already = bool(same_style and same_source)
    changed = not already
    if not already:
        history = list(old["history"]) if old is not None else []
        if old is None or not same_style:
            prev_ref = old["style_ref"] if old is not None else None
            prev_hd = history[-1]["history_digest"] if history else None
            history.append(_history_entry(len(history) + 1, style_ref, ats, actor, content["content_digest"], prev_hd))
        else:
            prev_ref = old["previous_style_ref"]
        rec = {"schema": STATE_SCHEMA, "doc_id": doc_id, "doc_format": doc_format, "doc_source": doc_source,
               "source_sha256": source_sha, "source_bytes": len(raw), "content_digest": content["content_digest"],
               "style_ref": style_ref, "previous_style_ref": prev_ref, "applied_at": ats, "applied_by": actor,
               "history": history}
        rec["state_digest"] = digest(rec)
        _atomic_write_bytes(spath, _lf_bytes(rec))
    else:
        rec = old
    last_h = rec["history"][-1]
    body = {
        "schema": APPLY_SCHEMA,
        "doc_id": doc_id,
        "doc_format": doc_format,
        "doc_source": rec["doc_source"],
        "source_sha256": rec["source_sha256"],
        "source_bytes": rec["source_bytes"],
        "content_digest": rec["content_digest"],
        "content_preserved": True,
        "source_modified": False,
        "title": content["title"],
        "words": content["words"],
        "chars": content["chars"],
        "blocks_count": content["blocks_count"],
        "headings_count": content["headings_count"],
        "style_ref": style_ref,
        "previous_style_ref": rec["previous_style_ref"],
        "style_changed": (old is None) or (old["style_ref"] != style_ref),
        "tokens": tokens,
        "css": css,
        "styled_html": styled_html,
        "styled_markdown": styled_markdown,
        "docx_projection": docx_proj,
        "render_digest": render_digest,
        "applied_at": rec["applied_at"],
        "applied_by": rec["applied_by"],
        "already": already,
        "changed": changed,
        "state_path": STATE_DOCS_DIR + "/" + doc_id + ".json",
        "state_digest": rec["state_digest"],
        "history_digest": last_h["history_digest"],
        "history_count": len(rec["history"]),
    }
    body["result_digest"] = digest(body)
    return body


# ---------------------------------------------------------------- export / import
def export(root: str | Path | None, style_id: Any, out_path: Any) -> dict:
    rt = _norm_root(root)
    pack = _load_pack(rt, style_id)
    if not isinstance(out_path, (str, Path)) or str(out_path) == "":
        _err("NF-SPK-001", "--out 必须为输出文件路径", path="$.out")
    out = Path(out_path).expanduser()
    if out.exists():
        if out.is_dir():
            _err("NF-SPK-001", "--out 指向目录，必须为文件路径: %s" % out, path="$.out")
        _err("NF-SPK-005", "导出目标已存在，拒绝覆盖: %s（请换新路径）" % out, path="$.out")
    data = _lf_bytes(pack)
    try:
        _atomic_write_bytes(out, data)
    except OSError as exc:
        _err("NF-SPK-001", "导出写入失败: %s (%s)" % (out, exc), path="$.out")
    ps = sha256_hex(data)
    body = {"schema": EXPORT_SCHEMA, "style_id": pack["id"], "style_version": pack["version"],
            "pack_digest": pack["pack_digest"], "pack_sha256": ps, "bytes": len(data),
            "out": out.resolve().as_posix()}
    body["export_digest"] = digest({"style_id": pack["id"], "style_version": pack["version"],
                                    "pack_digest": pack["pack_digest"], "pack_sha256": ps, "bytes": len(data)})
    body["result_digest"] = digest(body)
    return body


def import_pack(root: str | Path | None, src_path: Any, *, expect_digest: str | None = None) -> dict:
    rt = _norm_root(root)
    exp = _norm_hex(expect_digest, "--expect-digest")
    if not isinstance(src_path, (str, Path)) or str(src_path) == "":
        _err("NF-SPK-001", "--import 必须为 pack 文件路径", path="$.file")
    sp = Path(src_path).expanduser()
    if not sp.exists():
        _err("NF-SPK-002", "待导入样式包文件未找到: %s" % sp, path="$.file")
    if not sp.is_file():
        _err("NF-SPK-001", "待导入路径不是普通文件: %s" % sp, path="$.file")
    try:
        raw = sp.read_bytes()
    except OSError as exc:
        _err("NF-SPK-001", "待导入样式包不可读: %s (%s)" % (sp, exc), path="$.file")
    try:
        pack = _parse_pack_bytes(raw)
    except (ValueError, JsonParseError) as exc:
        _err("NF-SPK-003", "待导入样式包无效/被篡改: %s" % exc, path="$.file")
    ps = sha256_hex(raw)
    if exp is not None and exp != pack["pack_digest"]:
        _err("NF-SPK-004", "--expect-digest 与待导入 pack_digest 不符（stale）；零写", path="$.expect_digest")
    dest = _pack_path(rt, pack["id"])
    already = False
    if dest.exists():
        try:
            existing = _parse_pack_bytes(dest.read_bytes(), expected_id=pack["id"])
        except (ValueError, JsonParseError) as exc:
            _err("NF-SPK-003", "store 中同 id 样式包已损坏: %s（%s）；拒绝导入覆盖" % (pack["id"], exc),
                 path=PACKS_DIR + "/" + pack["id"] + ".json")
        if existing["pack_digest"] == pack["pack_digest"] and existing == pack:
            already = True
        else:
            _err("NF-SPK-005", "样式包冲突：store 已存在同 id %s 但内容/摘要不同（已有 %s / 待导入 %s）；零写"
                 % (pack["id"], existing["pack_digest"], pack["pack_digest"]), path=PACKS_DIR + "/" + pack["id"] + ".json")
    written = []
    if not already:
        _atomic_write_bytes(dest, _lf_bytes(pack))
        written.append(PACKS_DIR + "/" + pack["id"] + ".json")
    body = {"schema": IMPORT_SCHEMA, "action": "import", "style_id": pack["id"], "style_version": pack["version"],
            "pack_digest": pack["pack_digest"], "pack_sha256": ps, "bytes": len(raw),
            "source_file": sp.resolve().as_posix(), "source_sha256": ps,
            "already": already, "written": written}
    body["result_digest"] = digest(body)
    return body


# ---------------------------------------------------------------- verify
def _issue(code: str, kind: str, message: str, target: str) -> dict:
    return {"code": code, "kind": kind, "message": message, "target": target}


def verify(root: str | Path | None, style_id: Any = None, expect_digest: str | None = None) -> dict:
    rt = _norm_root(root)
    exp = _norm_hex(expect_digest, "--expect-digest")
    scope: dict
    if style_id is not None:
        sid = _check_style_id(style_id)
    issues: list = []
    pack_rows: list = []
    doc_rows: list = []
    pack_map: dict = {}
    pdir = _packs_dir(rt)
    sdir = _states_dir(rt)
    if style_id is not None:
        path = _pack_path(rt, sid)
        if not path.is_file():
            _err("NF-SPK-002", "verify 目标样式包未找到: %s" % sid, path="$.style")
        scope = {"kind": "style", "target": sid}
        try:
            pack = _load_pack_file(rt, path, sid)
            pack_map[sid] = pack
            pack_rows.append({"id": pack["id"], "version": pack["version"], "pack_digest": pack["pack_digest"], "state": "valid"})
        except (ValueError, OSError) as exc:
            pack_rows.append({"id": sid, "version": None, "pack_digest": None, "state": "invalid"})
            issues.append(_issue("pack_invalid", "invalid", "样式包 %s 无效: %s" % (sid, exc), "pack:" + sid))
    else:
        scope = {"kind": "all", "target": None}
        if pdir.is_dir():
            for path in sorted(pdir.glob("*.json")):
                sid = path.stem
                try:
                    pack = _load_pack_file(rt, path, sid)
                    pack_map[sid] = pack
                    pack_rows.append({"id": pack["id"], "version": pack["version"], "pack_digest": pack["pack_digest"], "state": "valid"})
                except (ValueError, OSError) as exc:
                    pack_rows.append({"id": sid, "version": None, "pack_digest": None, "state": "invalid"})
                    issues.append(_issue("pack_invalid", "invalid", "样式包 %s 无效: %s" % (sid, exc), "pack:" + sid))
        if sdir.is_dir():
            for path in sorted(sdir.glob("*.json")):
                did = path.stem
                try:
                    rec = _load_state(rt, path, did)
                except AppError as exc:
                    doc_rows.append({"doc_id": did, "doc_format": None, "style_id": None, "style_version": None,
                                     "pack_digest": None, "state": "invalid", "state_digest": None})
                    issues.append(_issue("doc_state_invalid", "invalid", "样式状态记录 %s 无效: %s" % (did, exc.message), "doc:" + did))
                    continue
                sref = rec["style_ref"]
                row = {"doc_id": did, "doc_format": rec["doc_format"], "style_id": sref["id"],
                       "style_version": sref["version"], "pack_digest": sref["pack_digest"],
                       "state": "valid", "state_digest": rec["state_digest"]}
                pack = pack_map.get(sref["id"])
                stale_msg = None
                stale_code = None
                if pack is None:
                    stale_code, stale_msg = "style_missing", "样式包 %s 不在 store 中（旧绑定过期）" % sref["id"]
                elif pack["pack_digest"] != sref["pack_digest"] or pack["version"] != sref["version"]:
                    stale_code, stale_msg = "style_binding_stale", "文档绑定 %s@%s(%s) 与 store 当前 %s@%s(%s) 不一致（stale）" % (
                        sref["id"], sref["version"], sref["pack_digest"][:12], pack["id"], pack["version"], pack["pack_digest"][:12])
                else:
                    src = _resolve_source_path(rt, rec["doc_source"])
                    try:
                        data = src.read_bytes()
                    except OSError:
                        stale_code, stale_msg = "doc_source_missing", "文档源缺失: %s（stale）" % rec["doc_source"]
                    else:
                        if len(data) != rec["source_bytes"] or sha256_hex(data) != rec["source_sha256"]:
                            stale_code, stale_msg = "doc_source_changed", "文档源字节已变: %s（stale，需重新 apply）" % rec["doc_source"]
                if stale_code is not None:
                    row["state"] = "stale"
                    issues.append(_issue(stale_code, "stale", stale_msg, "doc:" + did))
                doc_rows.append(row)
    counts = {
        "packs": len(pack_rows),
        "valid_packs": sum(1 for r in pack_rows if r["state"] == "valid"),
        "invalid_packs": sum(1 for r in pack_rows if r["state"] != "valid"),
        "docs": len(doc_rows),
        "valid_docs": sum(1 for r in doc_rows if r["state"] == "valid"),
        "stale_docs": sum(1 for r in doc_rows if r["state"] == "stale"),
        "invalid_docs": sum(1 for r in doc_rows if r["state"] == "invalid"),
        "issues": len(issues),
    }
    state_digest = digest({"schema": "nf-style-pack-verify-state/1", "scope": scope, "packs": pack_rows, "docs": doc_rows})
    state = "current"
    if any(i["kind"] == "invalid" for i in issues):
        state = "invalid"
    elif any(i["kind"] == "stale" for i in issues):
        state = "stale"
    if exp is not None and exp != state_digest:
        issues.append(_issue("expect_digest_mismatch", "stale", "--expect-digest 与当前 state_digest 不符", "verify"))
        counts["issues"] = len(issues)
        if state == "current":
            state = "stale"
    body = {"schema": VERIFY_SCHEMA, "scope": scope, "state": state, "verified": state == "current",
            "counts": counts, "packs": pack_rows, "docs": doc_rows, "issues": issues,
            "state_digest": state_digest}
    body["result_digest"] = digest(body)
    if state == "invalid":
        raise AppError("NF-SPK-003", message="verify 未通过：完整性无效/被篡改（%d issue）" % len(issues), result=body)
    if state == "stale":
        raise AppError("NF-SPK-004", message="verify stale：存在过期绑定/源变化或 --expect-digest 不符（%d issue）" % len(issues), result=body)
    return body

