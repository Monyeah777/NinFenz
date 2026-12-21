"""V7-41 一次性多形导出（one-shot multiform export）：nf-multiform-export/1。

同一真实源（nf-multiform-export-source/1）按 targets 一次导出 long|card|qa × md|json|html|docx|pdf|epub
到受控目录（--root/multiform-exports/<id>/），并写一份清单 manifest 列出全部产出：
- manifest 条目逐项 {target_id,form,format,path,status,bytes,sha256,output_digest,attempt,error?}；
- 任一项失败只标该 entry failed（bytes=0, sha256/output_digest=null, error{code,message}），
  其他项照常 done；整体 status=complete|partial|failed 诚实；
- manifest.manifest_digest=digest(去 manifest_digest)；history 追加 attempt；
- retry --failed-only --confirm 仅重试 failed 项，成功项文件/条目字节/attempt 原样不动；
- verify/show/list fail-closed：tamper→NF-MFX-003，源变→NF-MFX-006 stale，零写。

纯 Python（stdlib + 仓库内 jsonschema 结构校验 + 软依赖 reportlab 仅用于真实 PDF）；
docx 是真实 OOXML zip 包（zipfile + WordprocessingML），pdf 是真实分页 PDF（reportlab，
嵌入可用 CJK TrueType 字体，invariant 无时间戳/ID 随机），epub 是真实 EPUB3 zip
（mimetype stored first + container.xml + content.opf + nav.xhtml + 章节 XHTML + CSS），
docx/epub 固定 ZIP 元数据、全部字节确定；其他合法格式（如 odt/rtf）仍诚实 unsupported_format。
不接 Rust op / MCP / Studio。不读写其它 V7/V6 store。
"""
from __future__ import annotations

import copy
import io
import json
import os
import re
import tempfile
import zipfile
from datetime import datetime, timezone
from functools import lru_cache
from html import escape as _esc
from pathlib import Path, PurePosixPath
from typing import Any

from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .paths import schema_dir

MANIFEST_SCHEMA = "nf-multiform-export/1"
SOURCE_SCHEMA = "nf-multiform-export-source/1"
REQUEST_SCHEMA = "nf-multiform-export-request/1"
RUN_RESULT_SCHEMA = "nf-multiform-export-run-result/1"
RETRY_RESULT_SCHEMA = "nf-multiform-export-retry-result/1"
SHOW_SCHEMA = "nf-multiform-export-show/1"
LIST_SCHEMA = "nf-multiform-export-list/1"
VERIFY_SCHEMA = "nf-multiform-export-verify/1"

STORE_DIR = "multiform-exports"
MANIFESTS_DIR = "multiform-exports/manifests"
FORMS = ("long", "card", "qa")
SUPPORTED_FORMATS = ("md", "json", "html", "docx", "pdf", "epub")
MAX_TARGETS = 32
MAX_TEXT = 500

DOCX_ZIP_DT = (1980, 1, 1, 0, 0, 0)
DOCX_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
DOCX_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
DOCX_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
DOCX_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
DOCX_XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
DOCX_PARTS = (
    "[Content_Types].xml",
    "_rels/.rels",
    "word/document.xml",
    "word/_rels/document.xml.rels",
    "word/styles.xml",
    "word/numbering.xml",
    "word/header1.xml",
    "word/footer1.xml",
)

PDF_FONT_ENV = "NF_PDF_FONT"
EPUB_ZIP_DT = (1980, 1, 1, 0, 0, 0)
EPUB_MIMETYPE = b"application/epub+zip"
EPUB_MODIFIED = "1980-01-01T00:00:00Z"
EPUB_LANG = "zh-CN"

MANIFEST_FILE = "nf-multiform-export.schema.json"
SOURCE_FILE = "nf-multiform-export-source.schema.json"
REQUEST_FILE = "nf-multiform-export-request.schema.json"
RUN_RESULT_FILE = "nf-multiform-export-run-result.schema.json"
RETRY_RESULT_FILE = "nf-multiform-export-retry-result.schema.json"
SHOW_FILE = "nf-multiform-export-show.schema.json"
LIST_FILE = "nf-multiform-export-list.schema.json"
VERIFY_FILE = "nf-multiform-export-verify.schema.json"
SCHEMA_FILES = (
    MANIFEST_FILE, SOURCE_FILE, REQUEST_FILE, RUN_RESULT_FILE, RETRY_RESULT_FILE,
    SHOW_FILE, LIST_FILE, VERIFY_FILE,
)

AT_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,3})?(?:Z|[+-][0-9]{2}:[0-9]{2})$"
)
EXPORT_ID_RE = re.compile(r"^mfx_[0-9a-f]{16}$")
ORDER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")
WIN_ABS_RE = re.compile(r"^[A-Za-z]:/")

VERIFY_CHECKS = [
    "manifest_closed", "manifest_digest", "export_id", "manifest_location",
    "targets_aligned", "counts_status", "history_attempt", "entry_paths",
    "source_fresh", "outputs_present", "output_bytes_sha256", "output_digests_rerender",
]


class MissingFormContent(Exception):
    """源缺少该形态的可选内容（cards/qa 为空或未提供）。"""


# --------------------------------------------------------------------------- errors / small helpers
def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _norm_at(at: str | None) -> str:
    if at is None:
        return _now_iso()
    if not isinstance(at, str) or not AT_RE.fullmatch(at):
        _err("NF-MFX-001", f"--at 必须是 ISO8601（如 2026-12-19T12:00:00Z）：{at!r}")
    try:
        datetime.fromisoformat(at[:-1] + "+00:00" if at.endswith("Z") else at)
    except ValueError:
        _err("NF-MFX-001", f"--at 不是真实存在的 ISO8601 时间：{at!r}")
    return at


def default_root() -> Path:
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


@lru_cache(maxsize=None)
def _validator(file_name: str):
    from jsonschema import Draft202012Validator

    schema = json.loads((schema_dir() / "multiform_export" / file_name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _schema_errors(file_name: str, obj: Any) -> list[dict]:
    errs = sorted(_validator(file_name).iter_errors(obj), key=lambda e: list(e.absolute_path))
    out = []
    for e in errs:
        out.append({"path": "/".join(str(x) for x in e.absolute_path) or "$", "message": str(e.message)[:400]})
    return out


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _read_file(path: Path | str, what: str) -> bytes:
    p = Path(path)
    if not p.exists():
        _err("NF-MFX-002", f"{what}不存在：{p}")
    if not p.is_file():
        _err("NF-MFX-002", f"{what}不是普通文件：{p}")
    try:
        return p.read_bytes()
    except OSError as exc:
        _err("NF-MFX-002", f"{what}读取失败：{exc}")


def _display_path(mpath: Path, root: Path) -> str:
    try:
        return mpath.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return mpath.resolve().as_posix()


def _infer_root(mpath: Path) -> Path | None:
    parts = mpath.resolve().parts
    if len(parts) >= 3 and parts[-3] == STORE_DIR and parts[-2] == "manifests":
        return mpath.resolve().parents[2]
    return None


def locate_manifest(root_arg, ref: str) -> tuple[Path, Path]:
    root = Path(root_arg).expanduser().resolve() if root_arg else default_root()
    p = Path(ref).expanduser()
    mpath: Path | None = None
    if p.is_file():
        mpath = p.resolve()
    elif p.exists():
        _err("NF-MFX-002", f"导出清单不是普通文件：{p}")
    else:
        name = ref if ref.endswith(".json") else ref + ".json"
        cand = root / STORE_DIR / "manifests" / name
        if cand.is_file():
            mpath = cand.resolve()
        else:
            _err("NF-MFX-002", f"找不到导出清单：{ref}（既不是文件，也不是 {root / MANIFESTS_DIR} 下的 id）")
    if not root_arg:
        inferred = _infer_root(mpath)
        if inferred is not None:
            root = inferred
    return root.resolve(), mpath


def _style_identity_ref(style_rec: dict | None) -> dict | None:
    if not style_rec:
        return None
    return {"id": style_rec["id"], "version": style_rec["version"], "pack_digest": style_rec["pack_digest"]}


def _docx_style_record(style: Any) -> dict | None:
    """把 V7-83 样式包/tokens 归一为 manifest.style 记录；非法抛 ValueError。"""
    if style is None:
        return None
    if isinstance(style, dict) and isinstance(style.get("tokens"), dict):
        tokens = _docx_style_values(style["tokens"])
        sid = str(style.get("id") or "inline")
        ver = str(style.get("version") or "0")
        pd = str(style.get("pack_digest") or digest(tokens))
    elif isinstance(style, dict):
        tokens = _docx_style_values(style)
        sid, ver, pd = "inline", "0", digest(tokens)
    else:
        raise ValueError("style 必须是 nf-style-pack/1 包对象或 tokens 对象")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", sid):
        raise ValueError(f"style.id 非法：{sid!r}")
    if not re.fullmatch(r"[0-9a-f]{64}", pd):
        raise ValueError(f"style.pack_digest 非法：{pd!r}")
    return {"id": sid, "version": ver, "pack_digest": pd, "tokens": copy.deepcopy(tokens)}


def _identity_body(source_id: str, source_digest: str, order_id: str | None, targets: list[dict],
                   style_ref: dict | None = None) -> dict:
    body: dict[str, Any] = {
        "schema": MANIFEST_SCHEMA,
        "source": {"id": source_id, "digest": source_digest},
        "targets": targets,
    }
    if order_id is not None:
        body["order_id"] = order_id
    if style_ref is not None:
        body["style"] = style_ref
    return body


def expected_export_id(source_id: str, source_digest: str, order_id: str | None, targets: list[dict],
                       style_ref: dict | None = None) -> str:
    return "mfx_" + digest(_identity_body(source_id, source_digest, order_id, targets, style_ref))[:16]


def _expected_rel_path(export_id: str, target: dict) -> str:
    return f"{STORE_DIR}/{export_id}/{target['form']}-{target['id']}.{target['format']}"


def _manifest_digest(m: dict) -> str:
    return digest({k: v for k, v in m.items() if k != "manifest_digest"})


def _status_for(done: int, failed: int) -> str:
    if failed == 0:
        return "complete"
    if done == 0:
        return "failed"
    return "partial"


# --------------------------------------------------------------------------- source / request
def _parse_source_obj(raw: bytes) -> dict:
    """严格解析并校验 source（不做 raw 摘要比较）；坏输入抛 ValueError。"""
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        raise ValueError(f"source JSON 不可解析：{exc}") from exc
    errs = _schema_errors(SOURCE_FILE, doc)
    if errs:
        raise ValueError(f"source 不符合 {SOURCE_SCHEMA}：{errs[0]['path']} {errs[0]['message']}")
    body = {k: v for k, v in doc.items() if k != "source_digest"}
    if digest(body) != doc["source_digest"]:
        raise ValueError("source.source_digest 不等于 digest(去 source_digest)")
    return doc


def load_source(source_path: Path | str) -> tuple[bytes, dict]:
    p = Path(source_path)
    raw = _read_file(p, "源文档")
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-MFX-001", f"源文档 JSON 不可解析：{exc}", path=str(p))
    if not isinstance(doc, dict):
        _err("NF-MFX-001", "源文档顶层必须是对象", path=str(p))
    errs = _schema_errors(SOURCE_FILE, doc)
    if errs:
        _err("NF-MFX-001", f"源文档不符合 {SOURCE_SCHEMA}：{errs[0]['path']} {errs[0]['message']}", path=str(p))
    body = {k: v for k, v in doc.items() if k != "source_digest"}
    if digest(body) != doc["source_digest"]:
        _err("NF-MFX-003", "源文档 source_digest 与内容不符（源被改动或损坏）", path=str(p))
    return raw, doc


def load_request(targets_path: Path | str) -> dict:
    p = Path(targets_path)
    raw = _read_file(p, "targets 请求文件")
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-MFX-001", f"targets 请求 JSON 不可解析：{exc}", path=str(p))
    errs = _schema_errors(REQUEST_FILE, doc)
    if errs:
        _err("NF-MFX-001", f"targets 请求不符合 {REQUEST_SCHEMA}：{errs[0]['path']} {errs[0]['message']}", path=str(p))
    ids = [t["id"] for t in doc["targets"]]
    if len(set(ids)) != len(ids):
        _err("NF-MFX-001", "targets 中 id 重复（每个目标产物路径必须唯一）", path=str(p))
    return doc


# --------------------------------------------------------------------------- deterministic projections / renderers
def project(src: dict, form: str) -> dict:
    if form == "long":
        return {
            "form": "long",
            "id": src["id"],
            "title": src["title"],
            "summary": src.get("summary", ""),
            "sections": [
                {"id": u["id"], "heading": u["heading"], "paragraphs": [u["text"]]}
                for u in src["units"]
            ],
        }
    if form == "card":
        cards = src.get("cards") or []
        if not cards:
            raise MissingFormContent("源缺少 card 内容（cards 未提供或为空），无法投射卡片形态")
        return {
            "form": "card",
            "id": src["id"],
            "title": src["title"],
            "cards": [{"id": c["id"], "front": c["front"], "back": c["back"]} for c in cards],
        }
    if form == "qa":
        qa = src.get("qa") or []
        if not qa:
            raise MissingFormContent("源缺少 qa 内容（qa 未提供或为空），无法投射问答形态")
        return {
            "form": "qa",
            "id": src["id"],
            "title": src["title"],
            "items": [{"id": q["id"], "question": q["question"], "answer": q["answer"]} for q in qa],
        }
    raise ValueError(f"未知形态：{form!r}")


def _md(proj: dict) -> str:
    form = proj["form"]
    if form == "long":
        parts = [f"# {proj['title']}"]
        if proj.get("summary"):
            parts.append(f"> {proj['summary']}")
        for sec in proj["sections"]:
            parts.append(f"## {sec['heading']}")
            parts.extend(sec["paragraphs"])
        return "\n\n".join(parts) + "\n"
    if form == "card":
        parts = [f"# {proj['title']} · 卡片"]
        for card in proj["cards"]:
            parts.append(f"## {card['front']}")
            parts.append(card["back"])
        return "\n\n".join(parts) + "\n"
    parts = [f"# {proj['title']} · 问答"]
    for i, q in enumerate(proj["items"], 1):
        parts.append(f"## Q{i}. {q['question']}")
        parts.append(q["answer"])
    return "\n\n".join(parts) + "\n"


def _html(proj: dict) -> str:
    form = proj["form"]
    kind = {"long": "长文", "card": "卡片", "qa": "问答"}[form]
    lines = [
        "<!doctype html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        f"<title>{_esc(proj['title'])} · {kind}</title>",
        "</head>",
        "<body>",
        f'<article data-form="{form}" data-source-id="{_esc(proj["id"], quote=True)}">',
        f"<h1>{_esc(proj['title'])}</h1>",
    ]
    if form == "long":
        if proj.get("summary"):
            lines.append(f'<p class="summary">{_esc(proj["summary"])}</p>')
        for sec in proj["sections"]:
            lines.append(f'<section id="{_esc(sec["id"], quote=True)}">')
            lines.append(f"<h2>{_esc(sec['heading'])}</h2>")
            for para in sec["paragraphs"]:
                lines.append(f"<p>{_esc(para)}</p>")
            lines.append("</section>")
    elif form == "card":
        for card in proj["cards"]:
            lines.append(f'<section id="{_esc(card["id"], quote=True)}">')
            lines.append(f"<h2>{_esc(card['front'])}</h2>")
            lines.append(f"<p>{_esc(card['back'])}</p>")
            lines.append("</section>")
    else:
        for i, q in enumerate(proj["items"], 1):
            lines.append(f'<section id="{_esc(q["id"], quote=True)}">')
            label = f"Q{i}. {q['question']}"
            lines.append(f"<h2>{_esc(label)}</h2>")
            lines.append(f"<p>{_esc(q['answer'])}</p>")
            lines.append("</section>")
    lines.extend(["</article>", "</body>", "</html>"])
    return "\n".join(lines) + "\n"


def render_bytes(proj: dict, fmt: str, *, style: dict | None = None, pdf_password: str | None = None,
                 embed_font: Any = None) -> bytes:
    if fmt == "json":
        return canonical_bytes(proj) + b"\n"
    if fmt == "md":
        return _md(proj).encode("utf-8")
    if fmt == "html":
        return _html(proj).encode("utf-8")
    if fmt == "docx":
        return _docx(proj, style=style, embed_font=embed_font)
    if fmt == "pdf":
        return _pdf(proj, user_password=pdf_password)
    if fmt == "epub":
        return _epub(proj)
    raise ValueError(f"格式 {fmt!r} 无可用 renderer（支持：{', '.join(SUPPORTED_FORMATS)}）")


def docx_blocks(proj: dict) -> list[dict]:
    """把现有形态投射对象映射为 docx 语义块（只来自投影内容，确定性）。

    块类型：title / heading(level 1..3) / paragraph(style?) / list(ordered, items)。
    当前 long|card|qa 投影映射为标题、章节标题与段落；list 块由块级 API 提供
    （写真实 numbering.xml + w:numPr），当前三种投影没有列表来源，不凭空造列表。
    """
    form = proj["form"]
    blocks: list[dict] = [{"kind": "title", "text": proj["title"]}]
    if form == "long":
        if proj.get("summary"):
            blocks.append({"kind": "paragraph", "text": proj["summary"], "style": "Subtitle"})
        for sec in proj["sections"]:
            blocks.append({"kind": "heading", "level": 1, "text": sec["heading"]})
            for para in sec["paragraphs"]:
                blocks.append({"kind": "paragraph", "text": para})
        return blocks
    if form == "card":
        for card in proj["cards"]:
            blocks.append({"kind": "heading", "level": 1, "text": card["front"]})
            blocks.append({"kind": "paragraph", "text": card["back"]})
        return blocks
    if form == "qa":
        for i, item in enumerate(proj["items"], 1):
            blocks.append({"kind": "heading", "level": 1, "text": f"Q{i}. {item['question']}"})
            blocks.append({"kind": "paragraph", "text": item["answer"]})
        return blocks
    raise ValueError(f"未知形态：{form!r}")


_DOCX_BAD_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _docx_xml_clean(text: str) -> str:
    """XML 1.0 不允许的字符替换为 U+FFFD；统一换行（CRLF/CR → LF）。"""
    clean = _DOCX_BAD_XML_RE.sub("\ufffd", text).replace("\r\n", "\n").replace("\r", "\n")
    return clean


def _docx_run(text: str, *, bold: bool = False, italic: bool = False) -> str:
    clean = _docx_xml_clean(text)
    bits = ("<w:b/><w:bCs/>" if bold else "") + ("<w:i/><w:iCs/>" if italic else "")
    rpr = ("<w:rPr>" + bits + "</w:rPr>") if bits else ""
    chunks: list[str] = []
    lines = clean.split("\n")
    for li, line in enumerate(lines):
        if li:
            chunks.append("<w:br/>")
        for ci, seg in enumerate(line.split("\t")):
            if ci:
                chunks.append("<w:tab/>")
            if seg:
                chunks.append('<w:t xml:space="preserve">' + _esc(seg, quote=False) + "</w:t>")
            elif len(lines) == 1 and line == "":
                chunks.append('<w:t xml:space="preserve"></w:t>')
    if not chunks:
        chunks.append('<w:t xml:space="preserve"></w:t>')
    return "<w:r>" + rpr + "".join(chunks) + "</w:r>"


def _docx_paragraph(style: str, run_xml: str, *, num_id: int | None = None) -> str:
    ppr = f'<w:pStyle w:val="{style}"/>'
    if num_id is not None:
        ppr += f'<w:numPr><w:ilvl w:val="0"/><w:numId w:val="{num_id}"/></w:numPr>'
    return "<w:p><w:pPr>" + ppr + "</w:pPr>" + run_xml + "</w:p>"


_DOCX_REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
_DOCX_REL_HYPERLINK = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
_DOCX_REL_COMMENTS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
_DOCX_REL_COMMENTS_EXT = "http://schemas.microsoft.com/office/2011/relationships/commentsExtended"
_DOCX_REL_COMMENTS_IDS = "http://schemas.microsoft.com/office/2016/09/relationships/commentsIds"
_DOCX_REL_FONT_TABLE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/fontTable"
_DOCX_REL_FONT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"
_DOCX_REL_SETTINGS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings"
_DOCX_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _hex6(color: str) -> str:
    s = str(color)
    return s[1:] if s.startswith("#") else s


def _docx_style_values(style: Any) -> dict:
    """校验 V7-83 tokens 结构（也接受整个 style pack：取 tokens）；非法抛 ValueError。"""
    if isinstance(style, dict) and isinstance(style.get("tokens"), dict) and "font_family" not in style:
        style = style["tokens"]
    if not isinstance(style, dict):
        raise ValueError("docx style 必须是 tokens 对象（nf-style-pack/1 tokens）")
    fam = style.get("font_family")
    if not isinstance(fam, str) or not fam.strip() or any(c in fam for c in "\r\n\0<>\"'&"):
        raise ValueError("docx style.font_family 非法")
    hs = style.get("heading_sizes_pt")
    if not isinstance(hs, list) or len(hs) != 3 or not all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in hs):
        raise ValueError("docx style.heading_sizes_pt 必须是 3 个正整数")
    for k in ("font_size_pt", "line_height", "paragraph_spacing_pt"):
        v = style.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            raise ValueError(f"docx style.{k} 必须是正整数")
    margins = style.get("margins_pt")
    if not isinstance(margins, dict) or any(not isinstance(margins.get(k), int) or isinstance(margins.get(k), bool) or margins.get(k) < 0 for k in ("top", "right", "bottom", "left")):
        raise ValueError("docx style.margins_pt 必须含 top/right/bottom/left 非负整数")
    colors = style.get("colors")
    if not isinstance(colors, dict) or any(not isinstance(colors.get(k), str) or not _DOCX_HEX_RE.fullmatch(colors.get(k)) for k in ("text", "heading", "accent", "background")):
        raise ValueError("docx style.colors 必须含 text/heading/accent/background 的 #rrggbb")
    cover = style.get("cover")
    if not isinstance(cover, dict) or any(not isinstance(cover.get(k), int) or isinstance(cover.get(k), bool) or cover.get(k) <= 0 for k in ("title_size_pt", "subtitle_size_pt", "footer_size_pt")) or not isinstance(cover.get("rule"), bool):
        raise ValueError("docx style.cover 非法（title/subtitle/footer 正整数 + rule bool）")
    return style


def _docx_twips(pt: int) -> int:
    return int(pt) * 20


def _docx_half_pt(pt: int) -> int:
    return int(pt) * 2


def _docx_line_units(line_height: int) -> int:
    return (int(line_height) * 240 + 50) // 100


def _docx_rpr_t(tokens: dict, *, size_pt: int, color: str, bold: bool = False, italic: bool = False,
                lang: bool = False) -> str:
    f = _esc(str(tokens["font_family"]), quote=True)
    bits = [f'<w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:eastAsia="{f}" w:cs="{f}"/>']
    if bold:
        bits.append("<w:b/><w:bCs/>")
    if italic:
        bits.append("<w:i/><w:iCs/>")
    bits.append(f'<w:color w:val="{_hex6(color)}"/>')
    hp = _docx_half_pt(size_pt)
    bits.append(f'<w:sz w:val="{hp}"/><w:szCs w:val="{hp}"/>')
    if lang:
        bits.append('<w:lang w:val="en-US" w:eastAsia="zh-CN"/>')
    return "".join(bits)


def _docx_ppr_t(tokens: dict, *, after_pt: int | None = None, keep_next: bool = False,
                outline: int | None = None, border_color: str | None = None,
                ind: tuple | None = None) -> str:
    if after_pt is None:
        after_pt = tokens["paragraph_spacing_pt"]
    bits: list[str] = []
    if keep_next:
        bits.append("<w:keepNext/>")
    if border_color is not None:
        bits.append('<w:pBdr><w:bottom w:val="single" w:sz="12" w:space="4" w:color="%s"/></w:pBdr>' % _hex6(border_color))
    bits.append('<w:shd w:val="clear" w:color="auto" w:fill="%s"/>' % _hex6(tokens["colors"]["background"]))
    bits.append('<w:spacing w:before="0" w:after="%d" w:line="%d" w:lineRule="auto"/>'
                % (_docx_twips(after_pt), _docx_line_units(tokens["line_height"])))
    if ind is not None:
        bits.append('<w:ind w:left="%d" w:hanging="%d"/>' % (int(ind[0]), int(ind[1])))
    if outline is not None:
        bits.append('<w:outlineLvl w:val="%d"/>' % int(outline))
    return "".join(bits)


def _docx_style(style_id: str, name: str, *, based: str | None = "Normal", nxt: str | None = "Normal",
                default: bool = False, ppr: str = "", rpr: str = "") -> str:
    attrs = f'w:type="paragraph" w:styleId="{style_id}"' + (' w:default="1"' if default else "")
    inner = [f'<w:name w:val="{name}"/>']
    if based:
        inner.append(f'<w:basedOn w:val="{based}"/>')
    if nxt:
        inner.append(f'<w:next w:val="{nxt}"/>')
    inner.append("<w:qFormat/>")
    if ppr:
        inner.append("<w:pPr>" + ppr + "</w:pPr>")
    if rpr:
        inner.append("<w:rPr>" + rpr + "</w:rPr>")
    return f"<w:style {attrs}>" + "".join(inner) + "</w:style>"


def _docx_styled_styles_xml(tokens: dict) -> str:
    col = tokens["colors"]
    cov = tokens["cover"]
    hs = tokens["heading_sizes_pt"]
    base_ppr = _docx_ppr_t(tokens)
    normal_rpr = _docx_rpr_t(tokens, size_pt=tokens["font_size_pt"], color=col["text"])
    styles = [
        _docx_style("Normal", "Normal", based=None, nxt=None, default=True, ppr=base_ppr, rpr=normal_rpr),
        _docx_style("Title", "Title", ppr=_docx_ppr_t(tokens, keep_next=True, border_color=(col["accent"] if cov["rule"] else None)),
                    rpr=_docx_rpr_t(tokens, size_pt=cov["title_size_pt"], color=col["heading"], bold=True)),
        _docx_style("Subtitle", "Subtitle", ppr=_docx_ppr_t(tokens),
                    rpr=_docx_rpr_t(tokens, size_pt=cov["subtitle_size_pt"], color=col["accent"])),
        _docx_style("Heading1", "heading 1", ppr=_docx_ppr_t(tokens, keep_next=True, outline=0),
                    rpr=_docx_rpr_t(tokens, size_pt=hs[0], color=col["heading"], bold=True)),
        _docx_style("Heading2", "heading 2", ppr=_docx_ppr_t(tokens, keep_next=True, outline=1),
                    rpr=_docx_rpr_t(tokens, size_pt=hs[1], color=col["heading"], bold=True)),
        _docx_style("Heading3", "heading 3", ppr=_docx_ppr_t(tokens, keep_next=True, outline=2),
                    rpr=_docx_rpr_t(tokens, size_pt=hs[2], color=col["heading"], bold=True)),
        _docx_style("ListParagraph", "List Paragraph", ppr=_docx_ppr_t(tokens, ind=(720, 360)), rpr=normal_rpr),
        _docx_style("Header", "header", ppr=_docx_ppr_t(tokens, after_pt=0),
                    rpr=_docx_rpr_t(tokens, size_pt=cov["footer_size_pt"], color=col["text"])),
        _docx_style("Footer", "footer", ppr=_docx_ppr_t(tokens, after_pt=0),
                    rpr=_docx_rpr_t(tokens, size_pt=cov["footer_size_pt"], color=col["text"])),
        '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders>'
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="' + _hex6(col["accent"]) + '"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="' + _hex6(col["accent"]) + '"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="' + _hex6(col["accent"]) + '"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="' + _hex6(col["accent"]) + '"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="' + _hex6(col["accent"]) + '"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="' + _hex6(col["accent"]) + '"/>'
        '</w:tblBorders><w:tblCellMar><w:top w:w="60" w:type="dxa"/><w:left w:w="100" w:type="dxa"/>'
        '<w:bottom w:w="60" w:type="dxa"/><w:right w:w="100" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>',
    ]
    defaults = (
        "<w:docDefaults><w:rPrDefault><w:rPr>"
        + _docx_rpr_t(tokens, size_pt=tokens["font_size_pt"], color=col["text"], lang=True)
        + "</w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>" + base_ppr + "</w:pPr></w:pPrDefault></w:docDefaults>"
    )
    return "\n".join([
        DOCX_XML_DECL,
        f'<w:styles xmlns:w="{DOCX_W_NS}">',
        defaults,
        *styles,
        "</w:styles>",
        "",
    ])


def _docx_run_image_info(data: bytes) -> tuple[str, str, int, int]:
    """返回 (ext, content_type, width_px, height_px)；只支持真实 PNG/JPEG，其余显式 ValueError。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        if len(data) < 24 or data[12:16] != b"IHDR":
            raise ValueError("docx image PNG 缺少 IHDR")
        w = int.from_bytes(data[16:20], "big")
        h = int.from_bytes(data[20:24], "big")
        if w <= 0 or h <= 0:
            raise ValueError("docx image PNG 尺寸非法")
        return "png", "image/png", w, h
    if data.startswith(b"\xff\xd8"):
        i = 2
        while i + 4 <= len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            while i < len(data) and data[i] == 0xFF:
                i += 1
            if i >= len(data):
                break
            marker = data[i]
            i += 1
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                continue
            if i + 2 > len(data):
                break
            seg_len = int.from_bytes(data[i:i + 2], "big")
            if seg_len < 2:
                break
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if i + 7 > len(data):
                    break
                h = int.from_bytes(data[i + 3:i + 5], "big")
                w = int.from_bytes(data[i + 5:i + 7], "big")
                if w > 0 and h > 0:
                    return "jpeg", "image/jpeg", w, h
                break
            i += seg_len
        raise ValueError("docx image JPEG 缺少 SOF 尺寸")
    raise ValueError("docx image 仅支持有效 PNG/JPEG 字节")


def _docx_image_bytes(block: dict) -> bytes:
    if isinstance(block.get("data"), (bytes, bytearray)):
        return bytes(block["data"])
    hx = block.get("data_hex")
    if hx is None:
        hx = block.get("hex") or block.get("png_hex") or block.get("jpeg_hex")
    if isinstance(hx, str):
        try:
            return bytes.fromhex(hx.replace(" ", "").replace("\n", ""))
        except ValueError as exc:
            raise ValueError("docx image 块 data_hex 不是合法十六进制") from exc
    import base64

    b64 = block.get("data_b64") or block.get("base64")
    if isinstance(b64, str):
        try:
            return base64.b64decode(b64, validate=True)
        except Exception as exc:  # noqa: BLE001
            raise ValueError("docx image 块 data_b64 不是合法 base64") from exc
    raise ValueError("docx image 块需要 data_hex（或 data_b64/data bytes）")


class _DocxCtx:
    def __init__(self, style_tokens: dict | None = None) -> None:
        self.style_tokens = style_tokens
        self.next_rid = 5
        self.extra_rels: list[tuple[str, str, str, bool]] = []
        self.media: list[tuple[str, bytes]] = []
        self.comments: list[dict] = []
        self.comments_done = False
        self.image_count = 0
        self.fonts: list[dict] = []
        self.font_table_rel_done = False
        self.settings_rel_done = False
        self.revisions = 0
        self.bookmarks: list[dict] = []


def _docx_ensure_settings(ctx: _DocxCtx) -> None:
    if ctx.settings_rel_done:
        return
    ctx.settings_rel_done = True
    _docx_new_rel(ctx, _DOCX_REL_SETTINGS, "settings.xml")


_DOCX_FONT_NAME_MAP = {"simhei": "SimHei", "msyh": "Microsoft YaHei", "simsun": "SimSun",
                       "deng": "DengXian", "dengb": "DengXian", "arial": "Arial", "arialn": "Arial Narrow"}


def _docx_font_guid(name: str, data: bytes) -> str:
    h = sha256_hex(name.encode("utf-8") + b"\x00" + data)
    return "{" + f"{h[0:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}".upper() + "}"


def _docx_font_key_bytes(guid: str) -> bytes:
    return bytes.fromhex(guid.strip("{}").replace("-", ""))[::-1]


def _docx_obfuscate_font(data: bytes, guid: str) -> bytes:
    key = _docx_font_key_bytes(guid)
    out = bytearray(data)
    for i in range(32):
        out[i] ^= key[i % 16]
    return bytes(out)


def _docx_font_spec(spec: Any) -> tuple[str, bytes]:
    explicit = None
    path_name = None
    data = None
    if isinstance(spec, dict):
        explicit = spec.get("name") or spec.get("font_name")
        p = spec.get("path") or spec.get("file")
        if p is not None:
            pp = Path(str(p)).expanduser()
            path_name = pp.name
            if not pp.is_file():
                raise ValueError(f"docx embed_font 字体文件不存在：{pp}")
            try:
                data = pp.read_bytes()
            except OSError as exc:
                raise ValueError(f"docx embed_font 字体文件不可读：{pp}: {exc}") from exc
        elif any(k in spec for k in ("data_hex", "hex", "data_b64", "base64", "data")):
            data = _docx_image_bytes(spec)
        else:
            raise ValueError("docx embed_font 需要 path 或 data_hex/data_b64/data bytes")
    elif isinstance(spec, (str, Path)):
        pp = Path(spec).expanduser()
        path_name = pp.name
        if not pp.is_file():
            raise ValueError(f"docx embed_font 字体文件不存在：{pp}")
        try:
            data = pp.read_bytes()
        except OSError as exc:
            raise ValueError(f"docx embed_font 字体文件不可读：{pp}: {exc}") from exc
    else:
        raise ValueError("docx embed_font 必须是字体路径或 {path|data_hex|data_b64|data, name}")
    if not data or len(data) < 32:
        raise ValueError("docx embed_font 字体数据为空/过短")
    if data[:4] not in (b"\x00\x01\x00\x00", b"true"):
        raise ValueError("docx embed_font 仅支持 TrueType .ttf（TTC/OTF/CFF/已混淆 .odttf 不支持）")
    if not explicit and path_name:
        stem = Path(path_name).stem.lower()
        explicit = _DOCX_FONT_NAME_MAP.get(stem, Path(path_name).stem)
    name = _docx_xml_clean(str(explicit or "NFEmbeddedFont"))
    if not name.strip() or any(c in name for c in '<>"&\r\n\t'):
        raise ValueError(f"docx 字体名非法：{name!r}")
    return name, data


def _docx_register_font(ctx: _DocxCtx, spec: Any) -> dict:
    name, data = _docx_font_spec(spec)
    for f in ctx.fonts:
        if f["name"] == name:
            if f["bytes"] != data:
                raise ValueError(f"docx 同名字体 {name!r} 有不同字节")
            return f
    to_font = {"name": name, "bytes": data}
    guid = _docx_font_guid(name, data)
    to_font["font_key"] = guid
    to_font["obfuscated"] = _docx_obfuscate_font(data, guid)
    ctx.fonts.append(to_font)
    if not ctx.font_table_rel_done:
        ctx.font_table_rel_done = True
        _docx_new_rel(ctx, _DOCX_REL_FONT_TABLE, "fontTable.xml")
    _docx_ensure_settings(ctx)
    return to_font


def _docx_font_table_xml(fonts: list[dict]) -> str:
    lines = [DOCX_XML_DECL, f'<w:fonts xmlns:w="{DOCX_W_NS}" xmlns:r="{DOCX_R_NS}">']
    for i, f in enumerate(fonts, 1):
        n = _esc(f["name"], quote=True)
        lines.append(f'<w:font w:name="{n}"><w:altName w:val="{n}"/>'
                     f'<w:embedRegular r:id="rId{i}" w:fontKey="{f["font_key"]}" w:subsetted="0"/></w:font>')
    lines += ["</w:fonts>", ""]
    return "\n".join(lines)


def _docx_font_table_rels_xml(fonts: list[dict]) -> str:
    lines = [DOCX_XML_DECL, f'<Relationships xmlns="{DOCX_REL_NS}">']
    for i, _f in enumerate(fonts, 1):
        lines.append(f'<Relationship Id="rId{i}" Type="{_DOCX_REL_FONT}" Target="fonts/font{i}.odttf"/>')
    lines += ["</Relationships>", ""]
    return "\n".join(lines)


def _docx_settings_xml(ctx: _DocxCtx) -> str:
    bits = []
    if ctx.revisions:
        bits.append("<w:trackRevisions/>")
    if ctx.fonts:
        bits.append("<w:embedTrueTypeFonts/>")
    return "\n".join([DOCX_XML_DECL, f'<w:settings xmlns:w="{DOCX_W_NS}">', *bits,
                       "</w:settings>", ""])


def _docx_del_run(text: str) -> str:
    clean = _docx_xml_clean(str(text))
    chunks: list[str] = []
    for li, line in enumerate(clean.split("\n")):
        if li:
            chunks.append("<w:br/>")
        for ci, seg in enumerate(line.split("\t")):
            if ci:
                chunks.append("<w:tab/>")
            if seg or (li == 0 and ci == 0 and clean == ""):
                chunks.append('<w:delText xml:space="preserve">' + _esc(seg, quote=False) + "</w:delText>")
    if not chunks:
        chunks.append('<w:delText xml:space="preserve"></w:delText>')
    return "<w:r>" + "".join(chunks) + "</w:r>"


def _docx_new_rel(ctx: _DocxCtx, rel_type: str, target: str, *, external: bool = False) -> str:
    rid = f"rId{ctx.next_rid}"
    ctx.next_rid += 1
    ctx.extra_rels.append((rid, rel_type, target, external))
    return rid


def _docx_ensure_comments(ctx: _DocxCtx) -> None:
    if ctx.comments_done:
        return
    ctx.comments_done = True
    _docx_new_rel(ctx, _DOCX_REL_COMMENTS, "comments.xml")
    _docx_new_rel(ctx, _DOCX_REL_COMMENTS_EXT, "commentsExtended.xml")
    _docx_new_rel(ctx, _DOCX_REL_COMMENTS_IDS, "commentsIds.xml")


def _docx_sect_pr(ctx: _DocxCtx, *, orientation: str = "portrait", break_type: str | None = None) -> str:
    tokens = ctx.style_tokens
    if tokens is None:
        m = {"top": 72, "right": 72, "bottom": 72, "left": 72}
    else:
        m = tokens["margins_pt"]
    if orientation == "portrait":
        w, h, orient = 11906, 16838, ""
    elif orientation == "landscape":
        w, h, orient = 16838, 11906, ' w:orient="landscape"'
    else:
        raise ValueError(f"docx section orientation 必须为 portrait|landscape：{orientation!r}")
    type_el = f'<w:type w:val="{break_type}"/>' if break_type else ""
    return ("<w:sectPr>" + type_el
            + '<w:headerReference w:type="default" r:id="rId3"/>'
              '<w:footerReference w:type="default" r:id="rId4"/>'
            + f'<w:pgSz w:w="{w}" w:h="{h}"{orient}/>'
            + f'<w:pgMar w:top="{_docx_twips(m["top"])}" w:right="{_docx_twips(m["right"])}" '
              f'w:bottom="{_docx_twips(m["bottom"])}" w:left="{_docx_twips(m["left"])}" '
              'w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>')


def _docx_table_cell(cell: Any) -> dict:
    if isinstance(cell, dict):
        text = str(cell.get("text", ""))
        cs = cell.get("colspan", 1)
        rs = cell.get("rowspan", 1)
        if not isinstance(cs, int) or isinstance(cs, bool) or cs < 1:
            raise ValueError("docx table colspan 必须是 >=1 的整数")
        if not isinstance(rs, int) or isinstance(rs, bool) or rs < 1:
            raise ValueError("docx table rowspan 必须是 >=1 的整数")
        return {"text": text, "colspan": cs, "rowspan": rs}
    return {"text": str(cell), "colspan": 1, "rowspan": 1}


def _docx_table(header: list, rows: list) -> str:
    raw_rows = ([header] if header else []) + list(rows)
    norm = [[_docx_table_cell(c) for c in row] for row in raw_rows]
    occupied: dict[tuple[int, int], tuple[int, int]] = {}
    placements: list[list[tuple[int, dict]]] = []
    for r, row in enumerate(norm):
        placed: list[tuple[int, dict]] = []
        c = 0
        for cell in row:
            while (r, c) in occupied:
                c += 1
            cs, rs = cell["colspan"], cell["rowspan"]
            if rs > 1 and cs > 1:
                raise ValueError("docx table 暂不支持 rowspan 与 colspan 同时 >1 的单元格")
            for rr in range(r, r + rs):
                for cc in range(c, c + cs):
                    if (rr, cc) in occupied:
                        raise ValueError("docx table 单元格跨度重叠")
                    occupied[(rr, cc)] = (r, c)
            placed.append((c, cell))
            c += cs
        placements.append(placed)
    ncols = (max(cc for _r, cc in occupied) + 1) if occupied else 1
    total = 10000
    colw = total // ncols
    parts = [
        '<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="5000" w:type="pct"/></w:tblPr>',
        "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{colw}"/>' for _ in range(ncols)) + "</w:tblGrid>",
    ]
    starts = {r: {c: cell for c, cell in placed} for r, placed in enumerate(placements)}
    for r in range(len(norm)):
        is_header = bool(header) and r == 0
        row_xml = ["<w:tr>" + ("<w:trPr><w:tblHeader/></w:trPr>" if is_header else "")]
        c = 0
        while c < ncols:
            if c in starts[r]:
                cell = starts[r][c]
                cs, rs = cell["colspan"], cell["rowspan"]
                tcpr = f'<w:tcW w:w="{colw * cs}" w:type="dxa"/>'
                if cs > 1:
                    tcpr += f'<w:gridSpan w:val="{cs}"/>'
                if rs > 1:
                    tcpr += '<w:vMerge w:val="restart"/>'
                row_xml.append("<w:tc><w:tcPr>" + tcpr + "</w:tcPr>"
                               + _docx_paragraph("Normal", _docx_run(cell["text"], bold=is_header)) + "</w:tc>")
                c += cs
            elif (r, c) in occupied:
                row_xml.append('<w:tc><w:tcPr><w:tcW w:w="' + str(colw) + '" w:type="dxa"/><w:vMerge/></w:tcPr><w:p/></w:tc>')
                c += 1
            else:
                row_xml.append('<w:tc><w:tcPr><w:tcW w:w="' + str(colw) + '" w:type="dxa"/></w:tcPr>'
                               + _docx_paragraph("Normal", _docx_run("")) + "</w:tc>")
                c += 1
        row_xml.append("</w:tr>")
        parts.extend(row_xml)
    parts.append("</w:tbl>")
    return "".join(parts)


def _docx_image_block(block: dict, ctx: _DocxCtx) -> str:
    raw = _docx_image_bytes(block)
    ext, ctype, wpx, hpx = _docx_run_image_info(raw)
    mt = block.get("media_type")
    if mt is not None and str(mt) not in (ctype, "image/jpg" if ext == "jpeg" else ctype):
        raise ValueError(f"docx image media_type 与字节不一致：{mt!r} vs {ctype}")
    ctx.image_count += 1
    n = ctx.image_count
    fname = f"image{n}.{ext}"
    rid = _docx_new_rel(ctx, _DOCX_REL_IMAGE, "media/" + fname)
    ctx.media.append(("word/media/" + fname, raw))
    alt = _esc(_docx_xml_clean(str(block.get("alt") or "")), quote=True)
    wi, hi = block.get("width_in"), block.get("height_in")
    max_emu = int(5.5 * 914400)
    if wi is not None:
        if not isinstance(wi, (int, float)) or isinstance(wi, bool) or wi <= 0:
            raise ValueError("docx image width_in 必须为正数")
        cx = int(float(wi) * 914400)
    else:
        cx = min(int(wpx) * 9525, max_emu)
    if hi is not None:
        if not isinstance(hi, (int, float)) or isinstance(hi, bool) or hi <= 0:
            raise ValueError("docx image height_in 必须为正数")
        cy = int(float(hi) * 914400)
    else:
        cy = int(cx * hpx / wpx) if wpx else cx
    drawing = ('<w:p><w:pPr><w:pStyle w:val="Normal"/><w:jc w:val="center"/></w:pPr><w:r><w:drawing>'
               '<wp:inline distT="0" distB="0" distL="0" distR="0" xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
               f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{n}" name="Picture {n}" descr="{alt}"/>'
               '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
               '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
               '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
               f'<pic:nvPicPr><pic:cNvPr id="{n}" name="{fname}"/><pic:cNvPicPr/></pic:nvPicPr>'
               f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
               f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
               '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
               '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>')
    cap = block.get("caption")
    if cap:
        drawing += ('<w:p><w:pPr><w:pStyle w:val="Normal"/><w:jc w:val="center"/></w:pPr>'
                    + _docx_run(str(cap), italic=True) + "</w:p>")
    return drawing


def _docx_body_xml(blocks: list[dict], ctx: _DocxCtx) -> str:
    out: list[str] = []
    for block in blocks:
        kind = block.get("kind")
        if kind == "title":
            out.append(_docx_paragraph("Title", _docx_run(str(block["text"]))))
        elif kind == "heading":
            level = block.get("level", 1)
            if level not in (1, 2, 3):
                raise ValueError(f"docx heading level 必须为 1..3：{level!r}")
            out.append(_docx_paragraph(f"Heading{level}", _docx_run(str(block["text"]))))
        elif kind == "paragraph":
            style = block.get("style") or "Normal"
            if style not in ("Normal", "Subtitle"):
                raise ValueError(f"未知 docx paragraph style：{style!r}")
            out.append(_docx_paragraph(style, _docx_run(str(block["text"]))))
        elif kind == "list":
            items = block.get("items")
            if not isinstance(items, list) or not items:
                raise ValueError("docx list 块需要非空 items")
            num_id = 2 if block.get("ordered") else 1
            for item in items:
                out.append(_docx_paragraph("ListParagraph", _docx_run(str(item)), num_id=num_id))
        elif kind == "table":
            header = block.get("header") or []
            rows = block.get("rows") or []
            if not isinstance(header, list) or not isinstance(rows, list):
                raise ValueError("docx table 块 header/rows 必须都是数组")
            for row in ([header] if header else []) + list(rows):
                if not isinstance(row, list):
                    raise ValueError("docx table 的每一行必须是数组")
            if not header and not rows:
                raise ValueError("docx table 块需要 header 或 rows 非空")
            out.append(_docx_table(header, rows))
        elif kind == "image":
            out.append(_docx_image_block(block, ctx))
        elif kind == "hyperlink":
            text = block.get("text")
            url = block.get("url")
            anchor = block.get("anchor")
            if not isinstance(text, str) or not text:
                raise ValueError("docx hyperlink 块需要非空 text")
            if url is not None and anchor is not None:
                raise ValueError("docx hyperlink 不能同时给 url 与 anchor")
            run_inner = ('<w:r><w:rPr><w:color w:val="0563C1"/><w:u w:val="single"/></w:rPr>'
                         '<w:t xml:space="preserve">' + _esc(_docx_xml_clean(text), quote=False) + '</w:t></w:r>')
            if anchor is not None:
                if not isinstance(anchor, str) or anchor not in {b["name"] for b in ctx.bookmarks}:
                    raise ValueError(f"docx hyperlink anchor 指向未定义 bookmark：{anchor!r}")
                run = f'<w:hyperlink w:anchor="{_esc(anchor, quote=True)}" w:history="1">' + run_inner + "</w:hyperlink>"
            else:
                if not isinstance(url, str) or not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", url) or any(c in url for c in "\r\n\x00"):
                    raise ValueError("docx hyperlink url 必须是带协议的绝对 URI（如 https://）或 anchor")
                rid = _docx_new_rel(ctx, _DOCX_REL_HYPERLINK, url, external=True)
                run = '<w:hyperlink r:id="' + rid + '" w:history="1">' + run_inner + "</w:hyperlink>"
            out.append('<w:p><w:pPr><w:pStyle w:val="Normal"/></w:pPr>' + run + "</w:p>")
        elif kind == "bookmark":
            bname = block.get("name")
            btext = block.get("text")
            if not isinstance(bname, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,39}", bname):
                raise ValueError("docx bookmark name 必须匹配 [A-Za-z_][A-Za-z0-9_.-]{0,39}")
            if not isinstance(btext, str) or not btext:
                raise ValueError("docx bookmark 块需要非空 text")
            if any(b["name"] == bname for b in ctx.bookmarks):
                raise ValueError(f"docx bookmark 名称重复：{bname}")
            bid = len(ctx.bookmarks) + 1
            ctx.bookmarks.append({"name": bname, "id": bid})
            out.append('<w:p><w:pPr><w:pStyle w:val="Normal"/></w:pPr>'
                       f'<w:bookmarkStart w:id="{bid}" w:name="{bname}"/>' + _docx_run(btext)
                       + f'<w:bookmarkEnd w:id="{bid}"/></w:p>')
        elif kind in ("comment", "comment_reply"):
            anchor = block.get("anchor")
            ctext = block.get("text")
            parent = block.get("reply_to", block.get("parent", block.get("parent_id")))
            if parent is not None:
                if not isinstance(parent, int) or isinstance(parent, bool) or parent < 0 or parent >= len(ctx.comments):
                    raise ValueError("docx comment 的 reply_to/parent 必须是此前已定义的评论 id（0 基）")
            elif kind == "comment_reply":
                raise ValueError("docx comment_reply 块需要 reply_to/parent")
            if parent is None and (not isinstance(anchor, str) or not anchor):
                raise ValueError("docx 顶层 comment 块需要非空 anchor 与 text")
            if anchor is not None and not isinstance(anchor, str):
                raise ValueError("docx comment anchor 必须是字符串")
            if not isinstance(ctext, str) or not ctext:
                raise ValueError("docx comment 块需要非空 text")
            resolved = block.get("resolved", False)
            if not isinstance(resolved, bool):
                raise ValueError("docx comment resolved 必须是布尔值")
            _docx_ensure_comments(ctx)
            cid = len(ctx.comments)
            parent_para = ctx.comments[parent]["para_id"] if parent is not None else None
            ctx.comments.append({
                "id": cid, "text": ctext,
                "author": str(block.get("author") or "NF multiform-export"),
                "initials": str(block.get("initials") or "NF"),
                "para_id": f"{cid + 1:08X}",
                "parent": parent, "parent_para_id": parent_para,
                "done": 1 if resolved else 0,
            })
            body = _docx_run(anchor) if (isinstance(anchor, str) and anchor) else ""
            out.append('<w:p><w:pPr><w:pStyle w:val="Normal"/></w:pPr>'
                       f'<w:commentRangeStart w:id="{cid}"/>' + body
                       + f'<w:commentRangeEnd w:id="{cid}"/>'
                       f'<w:r><w:rPr><w:vertAlign w:val="superscript"/><w:color w:val="C00000"/></w:rPr>'
                       f'<w:commentReference w:id="{cid}"/></w:r></w:p>')
        elif kind in ("embed_font", "embedded_font"):
            _docx_register_font(ctx, block)
        elif kind in ("insert", "delete", "tracked_insert", "tracked_delete", "revision"):
            if kind in ("insert", "tracked_insert"):
                op = "ins"
            elif kind in ("delete", "tracked_delete"):
                op = "del"
            else:
                op = block.get("op")
            if op not in ("ins", "del"):
                raise ValueError("docx revision op 必须是 ins|del")
            rtext = block.get("text")
            if not isinstance(rtext, str) or not rtext:
                raise ValueError("docx revision 块需要非空 text")
            author = block.get("author") or "NF multiform-export"
            if not isinstance(author, str) or not author.strip() or any(c in author for c in "\r\n\x00"):
                raise ValueError("docx revision author 非法")
            rdate = block.get("date") or "1980-01-01T00:00:00Z"
            if not isinstance(rdate, str) or not AT_RE.fullmatch(rdate):
                raise ValueError("docx revision date 必须是 ISO8601（如 2026-12-21T10:00:00Z）")
            _docx_ensure_settings(ctx)
            ctx.revisions += 1
            r_id_num = ctx.revisions
            tag = "ins" if op == "ins" else "del"
            open_tag = (f'<w:{tag} w:id="{r_id_num}" w:author="{_esc(author, quote=True)}" w:date="{rdate}">')
            run_xml = _docx_run(rtext) if op == "ins" else _docx_del_run(rtext)
            out.append('<w:p><w:pPr><w:pStyle w:val="Normal"/></w:pPr>' + open_tag + run_xml + f"</w:{tag}></w:p>")
        elif kind == "page_break":
            out.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        elif kind == "section_break":
            orient = block.get("orientation") or "portrait"
            br = block.get("break") or "nextPage"
            if br not in ("nextPage", "continuous", "evenPage", "oddPage"):
                raise ValueError(f"docx section_break break 非法：{br!r}")
            out.append("<w:p><w:pPr>" + _docx_sect_pr(ctx, orientation=orient, break_type=br) + "</w:pPr></w:p>")
        else:
            raise ValueError(f"未知 docx block kind：{kind!r}")
    return "\n".join(out)


def _docx_styles_xml_with_default_font(font_name: str) -> str:
    xml = _docx_styles_xml(None)
    old = '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Microsoft YaHei" w:cs="Calibri"/>'
    f = _esc(font_name, quote=True)
    new = f'<w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:eastAsia="{f}" w:cs="{f}"/>'
    if old not in xml:
        raise ValueError("内部错误：默认 styles.xml 缺少 rFonts 映射锚点")
    return xml.replace(old, new, 1)


def _docx_styles_xml(style: dict | None = None) -> str:
    if style is not None:
        return _docx_styled_styles_xml(style)
    styles = [
        _docx_style("Normal", "Normal", based=None, nxt=None, default=True),
        _docx_style(
            "Title", "Title",
            ppr='<w:keepNext/><w:spacing w:before="240" w:after="240"/>',
            rpr='<w:b/><w:bCs/><w:color w:val="1F3864"/><w:sz w:val="44"/><w:szCs w:val="44"/>',
        ),
        _docx_style(
            "Subtitle", "Subtitle",
            ppr='<w:spacing w:before="0" w:after="240"/>',
            rpr='<w:i/><w:iCs/><w:color w:val="404040"/><w:sz w:val="24"/><w:szCs w:val="24"/>',
        ),
        _docx_style(
            "Heading1", "heading 1",
            ppr='<w:keepNext/><w:spacing w:before="320" w:after="120"/><w:outlineLvl w:val="0"/>',
            rpr='<w:b/><w:bCs/><w:color w:val="1F3864"/><w:sz w:val="32"/><w:szCs w:val="32"/>',
        ),
        _docx_style(
            "Heading2", "heading 2",
            ppr='<w:keepNext/><w:spacing w:before="240" w:after="100"/><w:outlineLvl w:val="1"/>',
            rpr='<w:b/><w:bCs/><w:color w:val="2E5496"/><w:sz w:val="28"/><w:szCs w:val="28"/>',
        ),
        _docx_style(
            "Heading3", "heading 3",
            ppr='<w:keepNext/><w:spacing w:before="200" w:after="80"/><w:outlineLvl w:val="2"/>',
            rpr='<w:b/><w:bCs/><w:color w:val="2E5496"/><w:sz w:val="24"/><w:szCs w:val="24"/>',
        ),
        _docx_style("ListParagraph", "List Paragraph", ppr='<w:spacing w:after="80"/>'),
        _docx_style("Header", "header", ppr='<w:spacing w:after="0"/>',
                    rpr='<w:color w:val="6B7280"/><w:sz w:val="18"/><w:szCs w:val="18"/>'),
        _docx_style("Footer", "footer", ppr='<w:spacing w:after="0"/>',
                    rpr='<w:color w:val="6B7280"/><w:sz w:val="18"/><w:szCs w:val="18"/>'),
        '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr>'
        '<w:tblBorders><w:top w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
        '</w:tblBorders><w:tblCellMar><w:top w:w="60" w:type="dxa"/><w:left w:w="100" w:type="dxa"/>'
        '<w:bottom w:w="60" w:type="dxa"/><w:right w:w="100" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>',
    ]
    return "\n".join([
        DOCX_XML_DECL,
        f'<w:styles xmlns:w="{DOCX_W_NS}">',
        "<w:docDefaults><w:rPrDefault><w:rPr>"
        '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Microsoft YaHei" w:cs="Calibri"/>'
        '<w:sz w:val="22"/><w:szCs w:val="22"/><w:lang w:val="en-US" w:eastAsia="zh-CN"/>'
        "</w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>"
        '<w:spacing w:after="120" w:line="300" w:lineRule="auto"/>'
        "</w:pPr></w:pPrDefault></w:docDefaults>",
        *styles,
        "</w:styles>",
        "",
    ])


def _docx_document_xml(blocks: list[dict], ctx: _DocxCtx) -> str:
    body = _docx_body_xml(blocks, ctx)
    return "\n".join([
        DOCX_XML_DECL,
        f'<w:document xmlns:w="{DOCX_W_NS}" xmlns:r="{DOCX_R_NS}">',
        "<w:body>",
        body,
        _docx_sect_pr(ctx),
        "</w:body>",
        "</w:document>",
        "",
    ])


def _docx_comments_xml(comments: list[dict]) -> str:
    lines = [DOCX_XML_DECL,
             f'<w:comments xmlns:w="{DOCX_W_NS}" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml">']
    for c in comments:
        lines.append(f'<w:comment w:id="{c["id"]}" w:author="{_esc(c["author"], quote=True)}" '
                     f'w:date="1980-01-01T00:00:00Z" w:initials="{_esc(c["initials"], quote=True)}">'
                     f'<w:p w14:paraId="{c["para_id"]}" w14:textId="{c["para_id"]}"><w:r><w:annotationRef/></w:r>'
                     + _docx_run(c["text"]) + "</w:p></w:comment>")
    lines += ["</w:comments>", ""]
    return "\n".join(lines)


def _docx_comments_extended_xml(comments: list[dict]) -> str:
    lines = [DOCX_XML_DECL, '<w15:commentsEx xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">']
    for c in comments:
        parent = c.get("parent_para_id")
        pattr = f' w15:paraIdParent="{parent}"' if parent else ""
        lines.append(f'<w15:commentEx w15:paraId="{c["para_id"]}"{pattr} w15:done="{c.get("done", 0)}"/>')
    lines += ["</w15:commentsEx>", ""]
    return "\n".join(lines)


def _docx_comments_ids_xml(comments: list[dict]) -> str:
    lines = [DOCX_XML_DECL, '<w16cid:commentsIds xmlns:w16cid="http://schemas.microsoft.com/office/word/2016/wordml/cid">']
    for c in comments:
        lines.append(f'<w16cid:commentId w16cid:paraId="{c["para_id"]}" w16cid:durableId="{c["para_id"]}"/>')
    lines += ["</w16cid:commentsIds>", ""]
    return "\n".join(lines)


def _docx_content_types_xml(ctx: _DocxCtx) -> str:
    lines = [
        DOCX_XML_DECL,
        f'<Types xmlns="{DOCX_CT_NS}">',
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
    ]
    if any(name.endswith(".png") for name, _data in ctx.media):
        lines.append('<Default Extension="png" ContentType="image/png"/>')
    if any(name.endswith(".jpeg") for name, _data in ctx.media):
        lines.append('<Default Extension="jpeg" ContentType="image/jpeg"/>')
    if ctx.fonts:
        lines.append('<Default Extension="odttf" ContentType="application/vnd.openxmlformats-officedocument.obfuscatedFont"/>')
    lines += [
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>',
        '<Override PartName="/word/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>',
        '<Override PartName="/word/numbering.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>',
        '<Override PartName="/word/header1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>',
        '<Override PartName="/word/footer1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>',
    ]
    if ctx.fonts:
        lines.append('<Override PartName="/word/fontTable.xml" '
                     'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.fontTable+xml"/>')
    if ctx.fonts or ctx.revisions:
        lines.append('<Override PartName="/word/settings.xml" '
                     'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>')
    if ctx.comments:
        lines += [
            '<Override PartName="/word/comments.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>',
            '<Override PartName="/word/commentsExtended.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtended+xml"/>',
            '<Override PartName="/word/commentsIds.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.commentsIds+xml"/>',
        ]
    lines += ["</Types>", ""]
    return "\n".join(lines)


def _docx_document_rels_xml(ctx: _DocxCtx) -> str:
    lines = [
        DOCX_XML_DECL,
        f'<Relationships xmlns="{DOCX_REL_NS}">',
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>',
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>',
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>',
        '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>',
    ]
    for rid, rel_type, target, external in ctx.extra_rels:
        mode = ' TargetMode="External"' if external else ""
        lines.append(f'<Relationship Id="{rid}" Type="{rel_type}" Target="{_esc(target, quote=True)}"{mode}/>')
    lines += ["</Relationships>", ""]
    return "\n".join(lines)


_DOCX_CONTENT_TYPES = "\n".join([
    DOCX_XML_DECL,
    f'<Types xmlns="{DOCX_CT_NS}">',
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
    '<Default Extension="xml" ContentType="application/xml"/>',
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>',
    '<Override PartName="/word/styles.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>',
    '<Override PartName="/word/numbering.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>',
    '<Override PartName="/word/header1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>',
    '<Override PartName="/word/footer1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>',
    "</Types>",
    "",
])

_DOCX_ROOT_RELS = "\n".join([
    DOCX_XML_DECL,
    f'<Relationships xmlns="{DOCX_REL_NS}">',
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/>',
    "</Relationships>",
    "",
])

_DOCX_DOCUMENT_RELS = "\n".join([
    DOCX_XML_DECL,
    f'<Relationships xmlns="{DOCX_REL_NS}">',
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
    'Target="styles.xml"/>',
    '<Relationship Id="rId2" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" '
    'Target="numbering.xml"/>',
    '<Relationship Id="rId3" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" '
    'Target="header1.xml"/>',
    '<Relationship Id="rId4" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" '
    'Target="footer1.xml"/>',
    "</Relationships>",
    "",
])

_DOCX_NUMBERING_XML = "\n".join([
    DOCX_XML_DECL,
    f'<w:numbering xmlns:w="{DOCX_W_NS}">',
    '<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>'
    '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/>'
    '<w:lvlText w:val="\u2022"/><w:lvlJc w:val="left"/>'
    '<w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr>'
    '<w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/></w:rPr></w:lvl></w:abstractNum>',
    '<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/>'
    '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
    '<w:lvlText w:val="%1."/><w:lvlJc w:val="left"/>'
    '<w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl></w:abstractNum>',
    '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>',
    '<w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>',
    "</w:numbering>",
    "",
])


def _docx_header_xml(title: str) -> str:
    return "\n".join([
        DOCX_XML_DECL,
        f'<w:hdr xmlns:w="{DOCX_W_NS}" xmlns:r="{DOCX_R_NS}">',
        '<w:p><w:pPr><w:pStyle w:val="Header"/><w:jc w:val="right"/></w:pPr>'
        + _docx_run(title or "NF multiform-export") + "</w:p>",
        "</w:hdr>",
        "",
    ])


def _docx_footer_xml() -> str:
    page_field = '<w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple>'
    pages_field = '<w:fldSimple w:instr=" NUMPAGES "><w:r><w:t>1</w:t></w:r></w:fldSimple>'
    runs = ('<w:r><w:t xml:space="preserve">第 </w:t></w:r>' + page_field
            + '<w:r><w:t xml:space="preserve"> / </w:t></w:r>' + pages_field
            + '<w:r><w:t xml:space="preserve"> 页</w:t></w:r>')
    return "\n".join([
        DOCX_XML_DECL,
        f'<w:ftr xmlns:w="{DOCX_W_NS}" xmlns:r="{DOCX_R_NS}">',
        '<w:p><w:pPr><w:pStyle w:val="Footer"/><w:jc w:val="center"/></w:pPr>' + runs + "</w:p>",
        "</w:ftr>",
        "",
    ])


def _docx_zip_parts(parts: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name, data in parts:
            zi = zipfile.ZipInfo(name, date_time=DOCX_ZIP_DT)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.create_system = 0
            zi.create_version = 20
            zi.extract_version = 20
            zi.external_attr = 0
            zi.internal_attr = 0
            zi.flag_bits = 0
            zi.extra = b""
            zi.comment = b""
            zf.writestr(zi, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return buf.getvalue()


def render_docx_blocks(blocks: list[dict], *, style: dict | None = None, embed_font: Any = None) -> bytes:
    """由语义块列表渲染真实 .docx（OOXML zip）字节；确定性、无时间戳。

    支持：title/heading/paragraph/list/table(colspan,rowspan)/image(PNG/JPEG)/hyperlink/comment(+reply/resolved)/
    insert/delete/revision(track changes)/embed_font/page_break/section_break；style 为 V7-83 tokens 时真实改写
    word/styles.xml 与页面边距；embed_font 真实嵌入 TrueType（fontTable.xml + odttf 混淆 + settings）。
    """
    tokens = _docx_style_values(style) if style is not None else None
    ctx = _DocxCtx(tokens)
    if embed_font is not None:
        _docx_register_font(ctx, embed_font)
    doc_xml = _docx_document_xml(blocks, ctx)
    title_block = next((b for b in blocks if b.get("kind") == "title"), None)
    doc_title = str(title_block["text"]) if title_block is not None else "NF multiform-export"
    ct_xml = (_docx_content_types_xml(ctx) if (ctx.media or ctx.comments or ctx.fonts or ctx.revisions)
              else _DOCX_CONTENT_TYPES)
    rels_xml = _docx_document_rels_xml(ctx) if ctx.extra_rels else _DOCX_DOCUMENT_RELS
    if ctx.fonts:
        if tokens is None:
            styles_xml = _docx_styles_xml_with_default_font(ctx.fonts[0]["name"])
        else:
            mapped = dict(tokens)
            mapped["font_family"] = ctx.fonts[0]["name"]
            styles_xml = _docx_styled_styles_xml(_docx_style_values(mapped))
    else:
        styles_xml = _docx_styles_xml(tokens)
    parts: list[tuple[str, bytes]] = [
        ("[Content_Types].xml", ct_xml.encode("utf-8")),
        ("_rels/.rels", _DOCX_ROOT_RELS.encode("utf-8")),
        ("word/document.xml", doc_xml.encode("utf-8")),
        ("word/_rels/document.xml.rels", rels_xml.encode("utf-8")),
        ("word/styles.xml", styles_xml.encode("utf-8")),
        ("word/numbering.xml", _DOCX_NUMBERING_XML.encode("utf-8")),
        ("word/header1.xml", _docx_header_xml(doc_title).encode("utf-8")),
        ("word/footer1.xml", _docx_footer_xml().encode("utf-8")),
    ]
    if ctx.fonts or ctx.revisions:
        parts.append(("word/settings.xml", _docx_settings_xml(ctx).encode("utf-8")))
    if ctx.fonts:
        parts += [
            ("word/fontTable.xml", _docx_font_table_xml(ctx.fonts).encode("utf-8")),
            ("word/_rels/fontTable.xml.rels", _docx_font_table_rels_xml(ctx.fonts).encode("utf-8")),
            *[(f"word/fonts/font{i}.odttf", font["obfuscated"]) for i, font in enumerate(ctx.fonts, 1)],
        ]
    if ctx.comments:
        parts += [
            ("word/comments.xml", _docx_comments_xml(ctx.comments).encode("utf-8")),
            ("word/commentsExtended.xml", _docx_comments_extended_xml(ctx.comments).encode("utf-8")),
            ("word/commentsIds.xml", _docx_comments_ids_xml(ctx.comments).encode("utf-8")),
        ]
    parts += ctx.media
    return _docx_zip_parts(parts)


def _docx(proj: dict, *, style: dict | None = None, embed_font: Any = None) -> bytes:
    return render_docx_blocks(docx_blocks(proj), style=style, embed_font=embed_font)


# --------------------------------------------------------------------------- PDF (reportlab soft dependency, real paginated output)
_PDF_FONT_CANDIDATES = (
    (r"C:\Windows\Fonts\simhei.ttf", 0),
    (r"C:\Windows\Fonts\msyh.ttc", 0),
    (r"C:\Windows\Fonts\simsun.ttc", 0),
    (r"C:\Windows\Fonts\Deng.ttf", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", 0),
    ("/System/Library/Fonts/PingFang.ttc", 0),
    ("/System/Library/Fonts/STHeiti Light.ttc", 0),
    ("/Library/Fonts/Arial Unicode.ttf", 0),
)
_PDF_FONT: str | None = None
_PDF_FONT_SOURCE: str | None = None


def _pdf_font() -> str:
    """注册一个可嵌入的 CJK TrueType/TTC 字体；找不到时退回 reportlab 内置 STSong-Light CID。"""
    global _PDF_FONT, _PDF_FONT_SOURCE
    if _PDF_FONT:
        return _PDF_FONT
    from reportlab import rl_config

    rl_config.invariant = 1
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont

    cands: list[tuple[str, int]] = []
    env_font = (os.environ.get(PDF_FONT_ENV) or "").strip()
    if env_font:
        cands.append((env_font, 0))
    cands.extend(_PDF_FONT_CANDIDATES)
    for i, (path, idx) in enumerate(cands):
        if not path or not os.path.isfile(path):
            continue
        name = f"NFPDFFont{i}"
        try:
            pdfmetrics.registerFont(TTFont(name, path, subfontIndex=idx))
        except Exception:  # noqa: BLE001 - 换下一个候选字体
            continue
        _PDF_FONT, _PDF_FONT_SOURCE = name, path
        return name
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    _PDF_FONT, _PDF_FONT_SOURCE = "STSong-Light", "reportlab:STSong-Light"
    return _PDF_FONT


def _pdf_bullet_char(font_name: str) -> str:
    try:
        from reportlab.pdfbase import pdfmetrics

        chars = getattr(pdfmetrics.getFont(font_name).face, "charToGlyph", None)
        if chars:
            for ch in ("•", "●", "·"):
                if ord(ch) in chars:
                    return ch
    except Exception:  # noqa: BLE001 - 字体无 charToGlyph 或 CID 字体时用默认 bullet
        pass
    return "•"


def _pdf_markup(text: str) -> str:
    """reportlab Paragraph 的迷你 XML 转义：& < > + 控制字符清理 + 换行→<br/>。"""
    clean = _docx_xml_clean(str(text))
    return _esc(clean, quote=False).replace("\n", "<br/>").replace("\t", "    ")


def _pdf_story(blocks: list[dict], font_name: str) -> list[Any]:
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Image as RLImage, ListFlowable, ListItem, Paragraph

    def ps(name: str, **kw):
        kw.setdefault("fontName", font_name)
        kw.setdefault("wordWrap", "CJK")
        return ParagraphStyle(name, **kw)

    title_st = ps("NFpdfTitle", fontSize=22, leading=30, textColor=colors.HexColor("#1F3864"),
                  spaceAfter=10, keepWithNext=1)
    subtitle_st = ps("NFpdfSubtitle", fontSize=11, leading=17, textColor=colors.HexColor("#404040"),
                     spaceAfter=12)
    body_st = ps("NFpdfBody", fontSize=10.5, leading=17, textColor=colors.HexColor("#222222"), spaceAfter=7)
    h1_st = ps("NFpdfHeading1", fontSize=16, leading=22, textColor=colors.HexColor("#1F3864"),
               spaceBefore=12, spaceAfter=6, keepWithNext=1)
    h2_st = ps("NFpdfHeading2", fontSize=13.5, leading=19, textColor=colors.HexColor("#2E5496"),
               spaceBefore=10, spaceAfter=5, keepWithNext=1)
    h3_st = ps("NFpdfHeading3", fontSize=11.5, leading=17, textColor=colors.HexColor("#2E5496"),
               spaceBefore=8, spaceAfter=4, keepWithNext=1)
    heading_styles = {1: h1_st, 2: h2_st, 3: h3_st}

    story: list[Any] = []
    for block in blocks:
        kind = block.get("kind")
        if kind == "title":
            para = Paragraph(_pdf_markup(str(block["text"])), title_st)
            para._nf_outline_level = 0
            para._nf_outline_title = _docx_xml_clean(str(block["text"])).replace("\n", " ")[:120]
            story.append(para)
        elif kind == "heading":
            level = block.get("level", 1)
            if level not in heading_styles:
                raise ValueError(f"pdf heading level 必须为 1..3：{level!r}")
            para = Paragraph(_pdf_markup(str(block["text"])), heading_styles[level])
            para._nf_outline_level = level
            para._nf_outline_title = _docx_xml_clean(str(block["text"])).replace("\n", " ")[:120]
            story.append(para)
        elif kind == "paragraph":
            style = block.get("style") or "Normal"
            if style not in ("Normal", "Subtitle"):
                raise ValueError(f"未知 pdf paragraph style：{style!r}")
            story.append(Paragraph(_pdf_markup(str(block["text"])), subtitle_st if style == "Subtitle" else body_st))
        elif kind == "list":
            items = block.get("items")
            if not isinstance(items, list) or not items:
                raise ValueError("pdf list 块需要非空 items")
            flowables = [ListItem(Paragraph(_pdf_markup(str(item)), body_st)) for item in items]
            if block.get("ordered"):
                story.append(ListFlowable(flowables, bulletType="1", start="1", leftIndent=18,
                                          bulletFontName=font_name, bulletFontSize=10.5))
            else:
                story.append(ListFlowable(flowables, bulletType="bullet", start=_pdf_bullet_char(font_name), leftIndent=18,
                                          bulletFontName=font_name, bulletFontSize=10.5))
        elif kind == "hyperlink":
            text = block.get("text")
            url = block.get("url")
            if not isinstance(text, str) or not text:
                raise ValueError("pdf hyperlink 块需要非空 text")
            if not isinstance(url, str) or not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", url) or any(c in url for c in "\r\n\x00"):
                raise ValueError("pdf hyperlink url 必须是带协议的绝对 URI（如 https://）")
            link = f'<a href="{_esc(url, quote=True)}" color="#0B5D4B">{_esc(_docx_xml_clean(text), quote=False)}</a>'
            story.append(Paragraph(link, body_st))
        elif kind == "image":
            raw = _docx_image_bytes(block)
            ext, ctype, wpx, hpx = _docx_run_image_info(raw)
            mt = block.get("media_type")
            if mt is not None and str(mt) not in (ctype, "image/jpg" if ext == "jpeg" else ctype):
                raise ValueError(f"pdf image media_type 与字节不一致：{mt!r} vs {ctype}")
            wi, hi = block.get("width_in"), block.get("height_in")
            if wi is not None:
                if not isinstance(wi, (int, float)) or isinstance(wi, bool) or wi <= 0:
                    raise ValueError("pdf image width_in 必须为正数")
                width_pt = float(wi) * 72.0
            else:
                width_pt = min(wpx * 72.0 / 96.0, 396.0)
            if hi is not None:
                if not isinstance(hi, (int, float)) or isinstance(hi, bool) or hi <= 0:
                    raise ValueError("pdf image height_in 必须为正数")
                height_pt = float(hi) * 72.0
            else:
                height_pt = width_pt * hpx / wpx if wpx else width_pt
            story.append(RLImage(io.BytesIO(raw), width=width_pt, height=height_pt))
            if block.get("caption"):
                story.append(Paragraph(_pdf_markup(str(block["caption"])), subtitle_st))
        else:
            raise ValueError(f"未知 pdf block kind：{kind!r}")
    return story


def render_pdf_blocks(blocks: list[dict], *, title: str | None = None, subject: str = "",
                      user_password: str | None = None, owner_password: str | None = None) -> bytes:
    """由语义块列表渲染真实分页 PDF：书签 outline、超链接、图片、元数据；可选 StandardEncryption。"""
    from reportlab import rl_config

    rl_config.invariant = 1
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate

    font_name = _pdf_font()
    if title is None:
        first = next((b for b in blocks if b.get("kind") == "title"), None)
        title = str(first["text"]) if first is not None else "NF export"
    meta_title = _docx_xml_clean(str(title)).replace("\n", " ")[:200] or "NF export"
    meta_subject = _docx_xml_clean(str(subject)).replace("\n", " ")[:200]
    story = _pdf_story(blocks, font_name)
    if not story:
        raise ValueError("pdf 没有可渲染的块")

    def _footer(canv, _doc):
        canv.saveState()
        canv.setFont(font_name, 8.5)
        canv.setFillColor(colors.HexColor("#6B7280"))
        canv.drawCentredString(A4[0] / 2.0, 28, str(canv.getPageNumber()))
        canv.restoreState()

    if user_password is not None:
        if not isinstance(user_password, str) or not user_password:
            raise ValueError("pdf user_password 必须是非空字符串")
        owner = owner_password if owner_password is not None else user_password
        if not isinstance(owner, str) or not owner:
            raise ValueError("pdf owner_password 必须是非空字符串")
        from reportlab.lib.pdfencrypt import StandardEncryption

        encrypt = StandardEncryption(user_password, owner, canPrint=1, canModify=0, canCopy=1,
                                     canAnnotate=0, strength=128)
    else:
        if owner_password is not None:
            raise ValueError("pdf owner_password 需要同时提供 user_password")
        encrypt = None
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=56.7, rightMargin=56.7, topMargin=56.7, bottomMargin=56.7,
        title=meta_title, author="NF multiform-export", subject=meta_subject,
        creator="nf-multiform-export/1", invariant=1, encrypt=encrypt,
    )
    outline_state = {"prev": -1, "n": 0}

    def _after_flowable(flowable):
        lvl = getattr(flowable, "_nf_outline_level", None)
        if lvl is None:
            return
        lvl = int(lvl)
        if lvl > outline_state["prev"] + 1:
            lvl = outline_state["prev"] + 1
        if lvl < 0:
            lvl = 0
        key = f"nf_outline_{outline_state['n']}"
        outline_state["n"] += 1
        title_txt = getattr(flowable, "_nf_outline_title", "") or "section"
        doc.canv.bookmarkPage(key)
        doc.canv.addOutlineEntry(title_txt, key, level=lvl, closed=False)
        outline_state["prev"] = lvl

    doc.afterFlowable = _after_flowable
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()


def _pdf(proj: dict, *, user_password: str | None = None, owner_password: str | None = None) -> bytes:
    return render_pdf_blocks(docx_blocks(proj), title=str(proj.get("title") or ""),
                             subject=f"nf-multiform-export form={proj.get('form', '')}",
                             user_password=user_password, owner_password=owner_password)


# --------------------------------------------------------------------------- EPUB 3 (stdlib zip + XHTML)
EPUB_CONTAINER_XML = "\n".join([
    '<?xml version="1.0" encoding="utf-8"?>',
    '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">',
    "<rootfiles>",
    '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>',
    "</rootfiles>",
    "</container>",
    "",
])

EPUB_STYLES_CSS = "\n".join([
    '@charset "UTF-8";',
    "html, body { margin: 0; padding: 0; }",
    "body { font-family: serif; line-height: 1.7; margin: 1.2em; color: #222222; }",
    "h1 { font-size: 1.6em; color: #1F3864; margin: 1.2em 0 0.5em; }",
    "h2 { font-size: 1.3em; color: #2E5496; margin: 1em 0 0.4em; }",
    "h3 { font-size: 1.1em; color: #2E5496; margin: 0.8em 0 0.3em; }",
    "p { margin: 0 0 0.7em; }",
    "p.subtitle { color: #404040; font-style: italic; }",
    "h1.doc-title { font-size: 1.9em; margin-top: 0.8em; }",
    "ul, ol { margin: 0 0 0.8em 1.4em; padding: 0; }",
    "li { margin: 0 0 0.3em; }",
    "",
])


def _epub_text(text: str) -> str:
    return _esc(_docx_xml_clean(str(text)), quote=False).replace("\n", "<br/>").replace("\t", " ")


def _epub_plain(text: str) -> str:
    return _esc(_docx_xml_clean(str(text)).replace("\n", " ").replace("\t", " "), quote=False).strip()


def _epub_attr(text: str) -> str:
    return _esc(_docx_xml_clean(str(text)).replace("\n", " ").replace("\t", " "), quote=True)


def _epub_list_html(block: dict) -> str:
    items = block.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("epub list 块需要非空 items")
    tag = "ol" if block.get("ordered") else "ul"
    return f"<{tag}>" + "".join(f"<li>{_epub_text(item)}</li>" for item in items) + f"</{tag}>"


class _EpubCtx:
    def __init__(self) -> None:
        self.images: list[dict] = []
        self.image_count = 0


def _epub_image_html(block: dict, ctx: _EpubCtx) -> str:
    raw = _docx_image_bytes(block)
    ext, ctype, wpx, hpx = _docx_run_image_info(raw)
    mt = block.get("media_type")
    if mt is not None and str(mt) not in (ctype, "image/jpg" if ext == "jpeg" else ctype):
        raise ValueError(f"epub image media_type 与字节不一致：{mt!r} vs {ctype}")
    ctx.image_count += 1
    n = ctx.image_count
    filename = f"images/image{n}.{ext}"
    ctx.images.append({"id": f"image-{n:02d}", "href": filename, "media_type": ctype, "bytes": raw})
    alt = _epub_attr(block.get("alt") or "")
    fig = f'<figure class="image"><img src="../{filename}" alt="{alt}"/>'
    if block.get("caption"):
        fig += f"<figcaption>{_epub_text(block['caption'])}</figcaption>"
    fig += "</figure>"
    return fig


def _epub_section_html(blocks: list[dict], *, cover: bool, ctx: _EpubCtx) -> str:
    parts: list[str] = []
    for block in blocks:
        kind = block.get("kind")
        if kind == "title":
            cls = ' class="doc-title"' if cover else ""
            parts.append(f"<h1{cls}>{_epub_text(block['text'])}</h1>")
        elif kind == "heading":
            level = block.get("level", 1)
            if level not in (1, 2, 3):
                raise ValueError(f"epub heading level 必须为 1..3：{level!r}")
            parts.append(f"<h{level}>{_epub_text(block['text'])}</h{level}>")
        elif kind == "paragraph":
            style = block.get("style") or "Normal"
            if style not in ("Normal", "Subtitle"):
                raise ValueError(f"未知 epub paragraph style：{style!r}")
            cls = ' class="subtitle"' if style == "Subtitle" else ""
            parts.append(f"<p{cls}>{_epub_text(block['text'])}</p>")
        elif kind == "list":
            parts.append(_epub_list_html(block))
        elif kind == "image":
            parts.append(_epub_image_html(block, ctx))
        elif kind == "hyperlink":
            text = block.get("text")
            url = block.get("url")
            if not isinstance(text, str) or not text:
                raise ValueError("epub hyperlink 块需要非空 text")
            if not isinstance(url, str) or not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", url) or any(c in url for c in "\r\n\x00"):
                raise ValueError("epub hyperlink url 必须是带协议的绝对 URI（如 https://）")
            parts.append(f'<p class="link"><a href="{_epub_attr(url)}">{_epub_text(text)}</a></p>')
        else:
            raise ValueError(f"未知 epub block kind：{kind!r}")
    return "\n".join(parts)


def _epub_xhtml(title: str, section_html: str, epub_type: str | None, css_href: str) -> str:
    attr = f' epub:type="{epub_type}"' if epub_type else ""
    return "\n".join([
        '<?xml version="1.0" encoding="utf-8"?>',
        "<!DOCTYPE html>",
        f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{EPUB_LANG}" lang="{EPUB_LANG}">',
        "<head>",
        '<meta charset="utf-8"/>',
        f"<title>{_epub_plain(title)}</title>",
        f'<link rel="stylesheet" type="text/css" href="{css_href}"/>',
        "</head>",
        "<body>",
        f"<section{attr}>",
        section_html,
        "</section>",
        "</body>",
        "</html>",
        "",
    ])


def _epub_split(blocks: list[dict]) -> tuple[list[dict], list[tuple[str, list[dict]]]]:
    cover: list[dict] = []
    chapters: list[tuple[str, list[dict]]] = []
    for block in blocks:
        if block.get("kind") == "heading":
            title = _epub_plain(block.get("text", "")) or "章节"
            chapters.append((title, [block]))
        elif chapters:
            chapters[-1][1].append(block)
        else:
            cover.append(block)
    if not cover and not chapters:
        raise ValueError("epub 没有可渲染的块")
    return cover, chapters


def _epub_zip(parts: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name, data in parts:
            stored = name == "mimetype"
            zi = zipfile.ZipInfo(name, date_time=EPUB_ZIP_DT)
            zi.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
            zi.create_system = 0
            zi.create_version = 20
            zi.extract_version = 20
            zi.external_attr = 0
            zi.internal_attr = 0
            zi.flag_bits = 0
            zi.extra = b""
            zi.comment = b""
            zf.writestr(zi, data, compress_type=zi.compress_type,
                        compresslevel=None if stored else 9)
    return buf.getvalue()


def render_epub_blocks(blocks: list[dict], *, title: str | None = None, identifier: str | None = None) -> bytes:
    """由语义块列表渲染真实 EPUB3（mimetype stored first + container + OPF + NAV + 章节 XHTML/CSS）。"""
    cover, chapters = _epub_split(blocks)
    if title is None:
        first = next((b for b in blocks if b.get("kind") == "title"), None)
        title = str(first["text"]) if first is not None else "NF export"
    plain_title = _epub_plain(title) or "NF export"
    ident = identifier or ("urn:nf:multiform-export:" + digest({"title": plain_title, "blocks": blocks})[:32])

    ctx = _EpubCtx()
    docs: list[tuple[str, str, str, str]] = []  # (id, href, xhtml, nav_title)
    if cover:
        docs.append(("cover", "text/cover.xhtml",
                     _epub_xhtml(plain_title, _epub_section_html(cover, cover=True, ctx=ctx), "titlepage", "../styles.css"),
                     plain_title))
    for i, (nav_title, cblocks) in enumerate(chapters, 1):
        cid = f"chapter-{i:02d}"
        href = f"text/{cid}.xhtml"
        docs.append((cid, href,
                     _epub_xhtml(nav_title, _epub_section_html(cblocks, cover=False, ctx=ctx), "chapter", "../styles.css"),
                     nav_title))
    if not docs:
        raise ValueError("epub 没有可渲染的块")

    nav_xhtml = "\n".join([
        '<?xml version="1.0" encoding="utf-8"?>',
        "<!DOCTYPE html>",
        f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{EPUB_LANG}" lang="{EPUB_LANG}">',
        "<head>",
        '<meta charset="utf-8"/>',
        "<title>目录</title>",
        '<link rel="stylesheet" type="text/css" href="styles.css"/>',
        "</head>",
        "<body>",
        '<nav epub:type="toc" id="toc">',
        "<h1>目录</h1>",
        "<ol>",
        *[f'<li><a href="{href}">{_epub_plain(nav_title)}</a></li>' for _id, href, _x, nav_title in docs],
        "</ol>",
        "</nav>",
        "</body>",
        "</html>",
        "",
    ])

    manifest_items = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="css" href="styles.css" media-type="text/css"/>',
        *[f'<item id="{doc_id}" href="{href}" media-type="application/xhtml+xml"/>' for doc_id, href, _x, _n in docs],
        *[f'<item id="{img["id"]}" href="{img["href"]}" media-type="{img["media_type"]}"/>' for img in ctx.images],
    ]
    spine_items = [f'<itemref idref="{doc_id}"/>' for doc_id, _h, _x, _n in docs]
    opf = "\n".join([
        '<?xml version="1.0" encoding="utf-8"?>',
        f'<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id" xml:lang="{EPUB_LANG}">',
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">',
        f'<dc:identifier id="pub-id">{_epub_attr(ident)}</dc:identifier>',
        f"<dc:title>{plain_title}</dc:title>",
        f"<dc:language>{EPUB_LANG}</dc:language>",
        "<dc:creator>NF multiform-export</dc:creator>",
        f'<meta property="dcterms:modified">{EPUB_MODIFIED}</meta>',
        "</metadata>",
        "<manifest>",
        *manifest_items,
        "</manifest>",
        "<spine>",
        *spine_items,
        "</spine>",
        "</package>",
        "",
    ])

    extra_css = ""
    if ctx.images:
        extra_css = ("\nfigure.image { margin: 0 0 0.8em; }\nfigure.image img { max-width: 100%; height: auto; }\n"
                     "figcaption { font-size: 0.9em; color: #404040; margin-top: 0.3em; }\n"
                     "p.link a { color: #0B5D4B; text-decoration: underline; }\n")
    parts: list[tuple[str, bytes]] = [
        ("mimetype", EPUB_MIMETYPE),
        ("META-INF/container.xml", EPUB_CONTAINER_XML.encode("utf-8")),
        ("OEBPS/content.opf", opf.encode("utf-8")),
        ("OEBPS/nav.xhtml", nav_xhtml.encode("utf-8")),
        ("OEBPS/styles.css", (EPUB_STYLES_CSS + extra_css).encode("utf-8")),
        *[("OEBPS/" + href, xhtml.encode("utf-8")) for _id, href, xhtml, _n in docs],
        *[("OEBPS/" + img["href"], img["bytes"]) for img in ctx.images],
    ]
    return _epub_zip(parts)


def _epub(proj: dict) -> bytes:
    return render_epub_blocks(docx_blocks(proj), title=str(proj.get("title") or ""),
                              identifier="urn:nf-multiform-export:" + digest(proj)[:32])








# --------------------------------------------------------------------------- run
def _failed_entry(target: dict, rel: str, attempt: int, code: str, message: str) -> dict:
    return {
        "target_id": target["id"],
        "form": target["form"],
        "format": target["format"],
        "path": rel,
        "status": "failed",
        "error": {"code": code, "message": str(message)[:MAX_TEXT]},
        "bytes": 0,
        "sha256": None,
        "output_digest": None,
        "attempt": attempt,
    }


def _export_one(root: Path, export_id: str, src: dict, target: dict, attempt: int, *,
                style: dict | None = None) -> dict:
    rel = _expected_rel_path(export_id, target)
    fmt = target["format"]
    if fmt not in SUPPORTED_FORMATS:
        return _failed_entry(
            target, rel, attempt, "unsupported_format",
            f"格式 {fmt!r} 无可用 renderer（未实现，不依赖外部排版引擎；支持：{', '.join(SUPPORTED_FORMATS)}）",
        )
    try:
        proj = project(src, target["form"])
    except MissingFormContent as exc:
        return _failed_entry(target, rel, attempt, "missing_form_content", str(exc))
    except Exception as exc:  # noqa: BLE001 - 单目标隔离：任何投射异常只标该目标失败
        return _failed_entry(target, rel, attempt, "render_failed", f"{type(exc).__name__}: {exc}")
    try:
        data = render_bytes(proj, fmt, style=style)
    except Exception as exc:  # noqa: BLE001
        return _failed_entry(target, rel, attempt, "render_failed", f"{type(exc).__name__}: {exc}")
    out = root / Path(*PurePosixPath(rel).parts)
    try:
        if os.path.lexists(out):
            return _failed_entry(
                target, rel, attempt, "output_path_blocked",
                f"输出路径已存在（未覆盖已有文件/目录）：{rel}",
            )
        out.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(out, data)
    except OSError as exc:
        return _failed_entry(target, rel, attempt, "output_write_failed", f"输出写入失败：{type(exc).__name__}: {exc}")
    return {
        "target_id": target["id"],
        "form": target["form"],
        "format": target["format"],
        "path": rel,
        "status": "done",
        "bytes": len(data),
        "sha256": sha256_hex(data),
        "output_digest": digest(proj),
        "attempt": attempt,
    }


def _record_source_path(source_path: Path | str, root: Path) -> str:
    sp = Path(source_path).expanduser().resolve()
    try:
        return sp.relative_to(root.resolve()).as_posix()
    except ValueError:
        return sp.as_posix()


def _seal(doc: dict, field: str) -> dict:
    doc[field] = digest(doc)
    return doc


def _run_result(m: dict, mpath: Path, root: Path, *, changed: bool, idempotent: bool) -> dict:
    doc = {
        "schema": RUN_RESULT_SCHEMA,
        "action": "run",
        "manifest_path": _display_path(mpath, root),
        "idempotent": idempotent,
        "changed": changed,
        "status": m["status"],
        "counts": copy.deepcopy(m["counts"]),
        "manifest_digest": m["manifest_digest"],
        "manifest": m,
    }
    return _seal(doc, "run_digest")


def run(root: Path | str | None, source_path: Path | str, targets_path: Path | str, *, order_id: str | None = None,
        at: str | None = None, style: Any = None) -> dict:
    rootp = Path(root).expanduser().resolve() if root else default_root()
    at_s = _norm_at(at)
    raw, src = load_source(source_path)
    req = load_request(targets_path)
    od = order_id if order_id is not None else req.get("order_id")
    if od is not None and (not isinstance(od, str) or not ORDER_ID_RE.fullmatch(od)):
        _err("NF-MFX-001", f"order_id 非法（^[A-Za-z0-9][A-Za-z0-9_.:-]{{0,63}}$）：{od!r}")
    targets = [{"id": t["id"], "form": t["form"], "format": t["format"]} for t in req["targets"]]
    ids = [t["id"] for t in targets]
    if len(set(ids)) != len(ids):
        _err("NF-MFX-001", "targets 中 id 重复（每个目标产物路径必须唯一）")
    if not targets or len(targets) > MAX_TARGETS:
        _err("NF-MFX-001", f"targets 数量必须在 1..{MAX_TARGETS}")
    style_rec = None
    if style is not None:
        try:
            style_rec = _docx_style_record(style)
        except ValueError as exc:
            _err("NF-MFX-001", f"style 非法：{exc}")
    style_ref = _style_identity_ref(style_rec)
    src_digest = sha256_hex(raw)
    export_id = expected_export_id(src["id"], src_digest, od, targets, style_ref)
    manifests_dir = rootp / STORE_DIR / "manifests"
    mpath = manifests_dir / f"{export_id}.json"

    if os.path.lexists(mpath):
        insp = inspect_export(mpath, rootp)
        if insp["tamper"]:
            _err("NF-MFX-003", "已有导出清单完整性校验失败：" + insp["tamper"][0]["message"])
        if insp["stale"]:
            _err("NF-MFX-006", "已有导出清单 stale：" + insp["stale"][0]["message"])
        m = insp["manifest"]
        doc = _run_result(m, mpath, rootp, changed=False, idempotent=True)
        if m["status"] != "complete":
            raise AppError(
                "NF-MFX-005",
                message=f"已有导出为 {m['status']}（done={m['counts']['done']} failed={m['counts']['failed']}），未重跑；请用 retry --failed-only --confirm 只重试失败项",
                result=doc,
            )
        return doc

    entries: list[dict] = []
    for t in targets:
        entries.append(_export_one(rootp, export_id, src, t, 1,
                                   style=(style_rec["tokens"] if style_rec is not None else None)))
    done = sum(1 for e in entries if e["status"] == "done")
    failed = len(entries) - done
    counts = {"targets": len(entries), "done": done, "failed": failed}
    status = _status_for(done, failed)
    history_entry = {
        "attempt": 1, "action": "run", "at": at_s, "status": status,
        "targets": len(targets), "done": done, "failed": failed,
    }
    m: dict[str, Any] = {"schema": MANIFEST_SCHEMA, "id": export_id}
    if od is not None:
        m["order_id"] = od
    if style_rec is not None:
        m["style"] = style_rec
    m["source"] = {"id": src["id"], "digest": src_digest, "path": _record_source_path(source_path, rootp)}
    m["targets"] = targets
    m["manifest"] = entries
    m["counts"] = counts
    m["status"] = status
    m["attempt"] = 1
    m["history"] = [history_entry]
    m["manifest_digest"] = _manifest_digest(m)
    _atomic_write(mpath, canonical_bytes(m) + b"\n")
    doc = _run_result(m, mpath, rootp, changed=True, idempotent=False)
    if status != "complete":
        raise AppError(
            "NF-MFX-005",
            message=f"导出未完全成功：status={status}（done={done} failed={failed}，详见 result.manifest 失败条目 error）",
            result=doc,
        )
    return doc


# --------------------------------------------------------------------------- manifest inspection
def _semantic_issues(m: dict, mpath: Path, rootp: Path) -> list[dict]:
    out: list[dict] = []

    def add(code: str, message: str, path: str | None = None):
        item = {"code": code, "message": message[:MAX_TEXT]}
        if path is not None:
            item["path"] = path
        out.append(item)

    exp_id = expected_export_id(m["source"]["id"], m["source"]["digest"], m.get("order_id"), m["targets"],
                                _style_identity_ref(m.get("style")))
    if m["id"] != exp_id:
        add("manifest_id_mismatch", f"id={m['id']} 与源摘要+targets 派生的确定 id {exp_id} 不符")
    exp_mpath = (rootp / STORE_DIR / "manifests" / f"{m['id']}.json").resolve()
    if mpath.resolve() != exp_mpath:
        add("manifest_path_mismatch", f"清单不在受控路径 multiform-exports/manifests/{m['id']}.json")
    targets = m["targets"]
    entries = m["manifest"]
    ids = [t["id"] for t in targets]
    if len(set(ids)) != len(ids):
        add("targets_duplicate_id", "targets 中 id 重复")
    if len(entries) != len(targets):
        add("manifest_entries_mismatch", f"manifest 条目数 {len(entries)} != targets 数 {len(targets)}")
    for i, (e, t) in enumerate(zip(entries, targets)):
        if (e["target_id"], e["form"], e["format"]) != (t["id"], t["form"], t["format"]):
            add("manifest_entry_mismatch",
                f"manifest[{i}] 的 target_id/form/format 与 targets[{i}] 不一致", f"/manifest/{i}")
        exp_rel = _expected_rel_path(m["id"], t)
        if e["path"] != exp_rel:
            add("entry_path_mismatch", f"manifest[{i}].path 应为 {exp_rel!r}，实际 {e['path']!r}", f"/manifest/{i}/path")
    done = sum(1 for e in entries if e["status"] == "done")
    failed = sum(1 for e in entries if e["status"] == "failed")
    want_counts = {"targets": len(targets), "done": done, "failed": failed}
    if m["counts"] != want_counts:
        add("counts_mismatch", f"counts 应为 {want_counts}，实际 {m['counts']}")
    want_status = _status_for(done, failed)
    if m["status"] != want_status:
        add("status_mismatch", f"status 应为 {want_status}（done={done} failed={failed}），实际 {m['status']}")
    hist = m["history"]
    att = m["attempt"]
    if len(hist) != att:
        add("history_attempt_mismatch", f"history 长度 {len(hist)} != attempt {att}")
    for i, h in enumerate(hist):
        if h["attempt"] != i + 1:
            add("history_attempt_mismatch", f"history[{i}].attempt 应为 {i + 1}", f"/history/{i}/attempt")
        want_action = "run" if i == 0 else "retry_failed"
        if h["action"] != want_action:
            add("history_action_mismatch", f"history[{i}].action 应为 {want_action}", f"/history/{i}/action")
        if h["targets"] != len(targets):
            add("history_counts_mismatch", f"history[{i}].targets 应为 {len(targets)}", f"/history/{i}/targets")
        if h["done"] + h["failed"] != h["targets"]:
            add("history_counts_mismatch", f"history[{i}] done+failed != targets", f"/history/{i}")
        h_status = _status_for(h["done"], h["failed"])
        if h["status"] != h_status:
            add("history_status_mismatch", f"history[{i}].status 应为 {h_status}", f"/history/{i}/status")
    if hist:
        last = hist[-1]
        if last["status"] != m["status"] or last["done"] != done or last["failed"] != failed:
            add("history_latest_mismatch", "history 最后一条的 status/done/failed 与清单顶层不一致")
    for i, e in enumerate(entries):
        a = e["attempt"]
        if not isinstance(a, int) or a < 1 or a > att:
            add("entry_attempt_invalid", f"manifest[{i}].attempt={a} 超出 1..{att}", f"/manifest/{i}/attempt")
            continue
        h = hist[a - 1]
        if e["status"] == "done" and h["done"] == 0:
            add("entry_attempt_invalid", f"manifest[{i}] 标 done 但 attempt {a} 那一轮 done=0", f"/manifest/{i}/attempt")
        if e["status"] == "failed" and h["failed"] == 0:
            add("entry_attempt_invalid", f"manifest[{i}] 标 failed 但 attempt {a} 那一轮 failed=0", f"/manifest/{i}/attempt")
    return out


def _add_issue(lst: list[dict], code: str, message: str, path: str | None = None) -> None:
    item: dict[str, Any] = {"code": code, "message": message[:MAX_TEXT]}
    if path is not None:
        item["path"] = path
    lst.append(item)


def _resolve_source_for_inspect(m: dict, rootp: Path, tamper: list[dict], stale: list[dict]):
    raw_path = m["source"]["path"]
    p = Path(raw_path)
    if p.is_absolute() or WIN_ABS_RE.match(raw_path):
        sp = p
    else:
        pp = PurePosixPath(raw_path)
        if ".." in pp.parts or "\\" in raw_path or raw_path.startswith("/"):
            _add_issue(tamper, "source_path_invalid", f"source.path 不允许越界：{raw_path!r}")
            return None
        sp = rootp / Path(*pp.parts)
    if not sp.exists() or not sp.is_file():
        _add_issue(stale, "source_missing", f"源文档不存在：{raw_path}")
        return None
    try:
        raw = sp.read_bytes()
    except OSError as exc:
        _add_issue(stale, "source_missing", f"源文档不可读：{raw_path}: {exc}")
        return None
    if sha256_hex(raw) != m["source"]["digest"]:
        _add_issue(stale, "source_changed",
                   f"源文档字节已变：manifest digest {m['source']['digest']} != 当前 {sha256_hex(raw)}")
        return None
    try:
        return _parse_source_obj(raw)
    except ValueError as exc:
        _add_issue(tamper, "source_invalid", f"源摘要与清单一致但内容不再自洽：{exc}")
        return None


def _inspect_artifacts(m: dict, rootp: Path, tamper: list[dict], stale: list[dict]) -> tuple[int, Any]:
    checked = 0
    src = _resolve_source_for_inspect(m, rootp, tamper, stale)
    for i, e in enumerate(m["manifest"]):
        rel = e["path"]
        pp = PurePosixPath(rel)
        if (pp.is_absolute() or ".." in pp.parts or "\\" in rel or WIN_ABS_RE.match(rel)
                or not rel.startswith(f"{STORE_DIR}/{m['id']}/")):
            _add_issue(tamper, "output_path_escape", f"manifest[{i}].path 越出受控导出目录：{rel!r}", f"/manifest/{i}/path")
            continue
        out = rootp / Path(*pp.parts)
        try:
            out.resolve().relative_to(rootp.resolve())
        except ValueError:
            _add_issue(tamper, "output_path_escape", f"manifest[{i}].path 解析后越出 root：{rel!r}", f"/manifest/{i}/path")
            continue
        cur = rootp
        symlink = False
        for part in pp.parts:
            cur = cur / part
            if os.path.lexists(cur) and cur.is_symlink():
                symlink = True
                break
        if symlink:
            _add_issue(tamper, "output_symlink", f"输出路径包含符号链接：{rel}", f"/manifest/{i}/path")
            continue
        if e["status"] == "done":
            checked += 1
            if not out.is_file():
                _add_issue(tamper, "output_missing", f"清单标 done 但输出文件缺失：{rel}", rel)
                continue
            try:
                data = out.read_bytes()
            except OSError as exc:
                _add_issue(tamper, "output_unreadable", f"输出不可读：{rel}: {exc}", rel)
                continue
            actual_sha = sha256_hex(data)
            if len(data) != e["bytes"] or actual_sha != e["sha256"]:
                _add_issue(tamper, "output_tampered",
                           f"输出字节与清单不符：bytes {e['bytes']}→{len(data)}，sha256 {e['sha256']}→{actual_sha}", rel)
            if src is not None:
                try:
                    proj = project(src, e["form"])
                    style_tokens = m["style"]["tokens"] if isinstance(m.get("style"), dict) else None
                    fresh = render_bytes(proj, e["format"], style=style_tokens)
                except Exception as exc:  # noqa: BLE001
                    _add_issue(tamper, "output_render_mismatch", f"按当前源重渲染失败：{type(exc).__name__}: {exc}", rel)
                else:
                    if digest(proj) != e["output_digest"]:
                        _add_issue(tamper, "output_digest_mismatch",
                                   f"output_digest 与源重投射不符：清单 {e['output_digest']} != 重算 {digest(proj)}", rel)
                    if sha256_hex(fresh) != e["sha256"]:
                        _add_issue(tamper, "output_render_mismatch",
                                   "清单 sha256 与源重渲染字节不符（渲染结果不确定或被改）", rel)
        else:
            err = e.get("error") or {}
            code = err.get("code")
            if code == "unsupported_format" and e["format"] in SUPPORTED_FORMATS:
                _add_issue(tamper, "entry_error_mismatch", f"清单称 unsupported_format 但格式 {e['format']} 受支持", f"/manifest/{i}")
            if code == "missing_form_content" and src is not None:
                try:
                    project(src, e["form"])
                except MissingFormContent:
                    pass
                except Exception:  # noqa: BLE001
                    pass
                else:
                    _add_issue(tamper, "entry_error_mismatch", f"清单称 missing_form_content 但当前源可投射 {e['form']}", f"/manifest/{i}")
    return checked, src


def inspect_export(manifest_path: Path | str, root: Path | str) -> dict:
    """只读核验：返回 {manifest, tamper[], stale[], checked, source}；缺失清单→NF-MFX-002。"""
    rootp = Path(root).expanduser().resolve()
    mpath = Path(manifest_path).expanduser().resolve()
    if not mpath.is_file():
        _err("NF-MFX-002", f"导出清单不存在：{mpath}")
    raw = mpath.read_bytes()
    tamper: list[dict] = []
    stale: list[dict] = []
    checked = 0
    try:
        obj = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _add_issue(tamper, "manifest_unreadable", f"清单 JSON 不可解析：{exc}")
        return {"manifest": None, "manifest_path": mpath, "raw": raw, "tamper": tamper, "stale": stale,
                "checked": 0, "source": None}
    if not isinstance(obj, dict):
        _add_issue(tamper, "manifest_schema_invalid", "清单顶层必须是对象")
        return {"manifest": None, "manifest_path": mpath, "raw": raw, "tamper": tamper, "stale": stale,
                "checked": 0, "source": None}
    errs = _schema_errors(MANIFEST_FILE, obj)
    if errs:
        _add_issue(tamper, "manifest_schema_invalid", f"清单不符合 {MANIFEST_SCHEMA}：{errs[0]['path']} {errs[0]['message']}")
        return {"manifest": obj, "manifest_path": mpath, "raw": raw, "tamper": tamper, "stale": stale,
                "checked": 0, "source": None}
    m = obj
    if m["manifest_digest"] != _manifest_digest(m):
        _add_issue(tamper, "manifest_digest_mismatch",
                   f"manifest_digest 不复算：清单 {m['manifest_digest']} != 重算 {_manifest_digest(m)}")
    for issue in _semantic_issues(m, mpath, rootp):
        tamper.append(issue)
    checked, src = _inspect_artifacts(m, rootp, tamper, stale)
    return {"manifest": m, "manifest_path": mpath, "raw": raw, "tamper": tamper, "stale": stale,
            "checked": checked, "source": src}


# --------------------------------------------------------------------------- retry
def _retry_result(m: dict, mpath: Path, root: Path, *, changed: bool, already: bool, retried: list[str]) -> dict:
    doc = {
        "schema": RETRY_RESULT_SCHEMA,
        "action": "retry_failed",
        "manifest_path": _display_path(mpath, root),
        "changed": changed,
        "already": already,
        "retried": retried,
        "status": m["status"],
        "counts": copy.deepcopy(m["counts"]),
        "manifest_digest": m["manifest_digest"],
        "manifest": m,
    }
    return _seal(doc, "retry_digest")


def retry(manifest_ref: str, root: Path | str | None = None, *, failed_only: bool = False, confirm: bool = False,
          at: str | None = None) -> dict:
    if not confirm:
        _err("NF-MFX-004", "retry 是写命令：必须显式 --confirm；零写")
    if not failed_only:
        _err("NF-MFX-004", "retry 只允许 --failed-only（不接受重跑全部/覆盖成功项）；零写")
    at_s = _norm_at(at)
    rootp, mpath = locate_manifest(root, manifest_ref)
    insp = inspect_export(mpath, rootp)
    if insp["tamper"]:
        _err("NF-MFX-003", "retry 拒绝：清单或产物被篡改/损坏：" + insp["tamper"][0]["message"])
    if insp["stale"]:
        _err("NF-MFX-006", "retry 拒绝：源已变化，清单 stale（零写；请重新 run 新导出）：" + insp["stale"][0]["message"])
    m = insp["manifest"]
    src = insp["source"]
    failed_idx = [i for i, e in enumerate(m["manifest"]) if e["status"] == "failed"]
    if not failed_idx:
        return _retry_result(m, mpath, rootp, changed=False, already=True, retried=[])
    new_attempt = m["attempt"] + 1
    new_entries = copy.deepcopy(m["manifest"])
    retried: list[str] = []
    for i in failed_idx:
        e = new_entries[i]
        target = {"id": e["target_id"], "form": e["form"], "format": e["format"]}
        retried.append(e["target_id"])
        new_entries[i] = _export_one(rootp, m["id"], src, target, new_attempt,
                                     style=(m["style"]["tokens"] if isinstance(m.get("style"), dict) else None))
    done = sum(1 for e in new_entries if e["status"] == "done")
    failed = len(new_entries) - done
    counts = {"targets": len(new_entries), "done": done, "failed": failed}
    status = _status_for(done, failed)
    new_m = copy.deepcopy(m)
    new_m["manifest"] = new_entries
    new_m["counts"] = counts
    new_m["status"] = status
    new_m["attempt"] = new_attempt
    new_m["history"] = list(m["history"]) + [{
        "attempt": new_attempt, "action": "retry_failed", "at": at_s, "status": status,
        "targets": len(new_entries), "done": done, "failed": failed,
    }]
    new_m["manifest_digest"] = _manifest_digest(new_m)
    _atomic_write(mpath, canonical_bytes(new_m) + b"\n")
    doc = _retry_result(new_m, mpath, rootp, changed=True, already=False, retried=retried)
    if status != "complete":
        raise AppError(
            "NF-MFX-005",
            message=f"retry 后仍未完全成功：status={status}（done={done} failed={failed}，retried={','.join(retried)}）",
            result=doc,
        )
    return doc


# --------------------------------------------------------------------------- show / list / verify
def _issue_list(*lists: list[dict]) -> list[dict]:
    out = []
    for lst in lists:
        out.extend(lst)
    return out


def show(manifest_ref: str, root: Path | str | None = None) -> dict:
    rootp, mpath = locate_manifest(root, manifest_ref)
    insp = inspect_export(mpath, rootp)
    if insp["tamper"]:
        _err("NF-MFX-003", "show 拒绝：清单或产物被篡改/损坏：" + insp["tamper"][0]["message"],
             result=None)
    m = insp["manifest"]
    stale = insp["stale"]
    doc = {
        "schema": SHOW_SCHEMA,
        "manifest_path": _display_path(mpath, rootp),
        "state": "stale" if stale else "current",
        "status": m["status"],
        "counts": copy.deepcopy(m["counts"]),
        "manifest": m,
        "issues": list(stale),
    }
    _seal(doc, "show_digest")
    if stale:
        raise AppError("NF-MFX-006", message="show：清单 stale（源已变化）：" + stale[0]["message"], result=doc)
    return doc


def list_exports(root: Path | str | None = None) -> dict:
    rootp = Path(root).expanduser().resolve() if root else default_root()
    mdir = rootp / STORE_DIR / "manifests"
    files = sorted(mdir.glob("*.json")) if mdir.is_dir() else []
    exports: list[dict] = []
    invalid: list[dict] = []
    for f in files:
        display = _display_path(f, rootp)
        try:
            insp = inspect_export(f, rootp)
        except AppError as exc:
            invalid.append({"path": display, "code": exc.code, "message": exc.message or ""})
            continue
        tamper = insp["tamper"]
        if tamper:
            invalid.append({"path": display, "code": "NF-MFX-003", "message": tamper[0]["message"]})
            continue
        m = insp["manifest"]
        exports.append({
            "id": m["id"],
            "manifest_path": display,
            "source_id": m["source"]["id"],
            "status": m["status"],
            "counts": copy.deepcopy(m["counts"]),
            "attempt": m["attempt"],
            "manifest_digest": m["manifest_digest"],
            "stale": bool(insp["stale"]),
        })
    counts = {
        "exports": len(exports),
        "complete": sum(1 for e in exports if e["status"] == "complete"),
        "partial": sum(1 for e in exports if e["status"] == "partial"),
        "failed": sum(1 for e in exports if e["status"] == "failed"),
        "stale": sum(1 for e in exports if e["stale"]),
        "invalid": len(invalid),
    }
    doc = {
        "schema": LIST_SCHEMA,
        "exports": exports,
        "invalid": invalid,
        "counts": counts,
    }
    return _seal(doc, "list_digest")


def _verify_item(mpath: Path, rootp: Path) -> tuple[dict, dict]:
    display = _display_path(mpath, rootp)
    try:
        insp = inspect_export(mpath, rootp)
    except AppError as exc:
        issue = {"code": "manifest_missing" if exc.code == "NF-MFX-002" else "manifest_unreadable",
                 "message": exc.message or ""}
        item = {"manifest_path": display, "id": None, "status": None, "valid": False, "stale": False, "issues": [issue]}
        return item, {"tamper": True, "stale": False, "targets": 0, "done": 0, "failed": 0, "checked": 0}
    tamper = insp["tamper"]
    stale = insp["stale"]
    issues = _issue_list(tamper, stale)
    m = insp["manifest"]
    mid = m.get("id") if isinstance(m, dict) and isinstance(m.get("id"), str) else None
    st = m.get("status") if isinstance(m, dict) and m.get("status") in ("complete", "partial", "failed") else None
    valid = not tamper and not stale
    item = {"manifest_path": display, "id": mid, "status": st, "valid": valid, "stale": bool(stale), "issues": issues}
    target_n = done_n = failed_n = 0
    if isinstance(m, dict) and isinstance(m.get("counts"), dict):
        target_n = int(m["counts"].get("targets", 0) or 0)
        done_n = int(m["counts"].get("done", 0) or 0)
        failed_n = int(m["counts"].get("failed", 0) or 0)
    info = {"tamper": bool(tamper), "stale": bool(stale), "targets": target_n, "done": done_n,
            "failed": failed_n, "checked": int(insp.get("checked", 0) or 0)}
    return item, info


def verify(manifest_ref: str | None = None, root: Path | str | None = None) -> dict:
    if manifest_ref is not None:
        rootp, mpath = locate_manifest(root, manifest_ref)
        paths = [mpath]
        scope = {"kind": "manifest", "target": _display_path(mpath, rootp)}
    else:
        rootp = Path(root).expanduser().resolve() if root else default_root()
        mdir = rootp / STORE_DIR / "manifests"
        paths = sorted(mdir.glob("*.json")) if mdir.is_dir() else []
        scope = {"kind": "root", "target": None}
    items: list[dict] = []
    tamper_n = stale_n = valid_n = 0
    targets_n = done_n = failed_n = checked_n = 0
    all_issues: list[dict] = []
    for p in paths:
        item, info = _verify_item(p, rootp)
        items.append(item)
        tamper_n += 1 if info["tamper"] else 0
        stale_n += 1 if info["stale"] else 0
        valid_n += 1 if item["valid"] else 0
        targets_n += info["targets"]
        done_n += info["done"]
        failed_n += info["failed"]
        checked_n += info["checked"]
        all_issues.extend(item["issues"])
    counts = {
        "manifests": len(items),
        "valid": valid_n,
        "invalid": tamper_n,
        "stale": stale_n,
        "targets": targets_n,
        "done": done_n,
        "failed": failed_n,
        "checked_outputs": checked_n,
    }
    verified = tamper_n == 0 and stale_n == 0
    report = {
        "schema": VERIFY_SCHEMA,
        "verified": verified,
        "scope": scope,
        "counts": counts,
        "checks": list(VERIFY_CHECKS),
        "items": items,
        "issues": all_issues,
    }
    _seal(report, "verify_digest")
    if not verified:
        if tamper_n > 0:
            raise AppError("NF-MFX-003", message="verify 失败：清单或产物被篡改/损坏（详见 result.items/result.issues）", result=report)
        raise AppError("NF-MFX-006", message="verify 失败：清单 stale（源已变化，详见 result.items/result.issues）", result=report)
    return report
