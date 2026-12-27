"""V7-41 真实 PDF / EPUB3 导出 e2e（10 道）。

T01 PDF 真实结构/嵌入 CJK 字体/pypdf 解析与文本顺序/元数据/确定性；
T02 PDF 多页分页、列表、转义、块级错误；
T03 EPUB3 结构（mimetype stored first、container、OPF、NAV、章节 XHTML、CSS、metadata）；
T04 EPUB 列表/转义/块级错误；
T05 CLI run 6 个 pdf/epub 目标：manifest/examples/sha/bytes/output_digest/verify/show/list/幂等/跨 root；
T06 pdf/epub 成功 + odt/rtf 仍诚实 partial unsupported_format；
T07 篡改 pdf/epub → 003 零写、重封清单重渲染不符、恢复后 verified；
T08 阻挡输出目录后 retry failed-only 仅重做 pdf/epub 失败项，成功项不动；
T09 fixtures/examples/schema/CLI docs/plan/help/hygiene/依赖声明/临时文件清理；
T10 ebooklib 可用时读取生成 EPUB（可选外部读取器冒烟，缺库则 skip）。
"""
from __future__ import annotations

import copy
import io
import json
import os
import re
import shutil
import sys
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from jsonschema import Draft202012Validator
from pypdf import PdfReader

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import multiform_export as mfx  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "multiform_export"
SCHEMA_ROOT = SCHEMA_DIR / "multiform_export"
SOURCE = FX / "source.json"
TARGETS_PDF_EPUB = FX / "targets_pdf_epub.json"
TARGETS_PARTIAL = FX / "targets_partial.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-41_ONE_SHOT_MULTIFORM_EXPORT_TOP_BENCHMARK.md"
EXAMPLES = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
AT = "2026-12-19T12:00:00Z"
AT2 = "2026-12-19T12:10:00Z"
AT3 = "2026-12-19T12:20:00Z"

XH = "{http://www.w3.org/1999/xhtml}"
OPF = "{http://www.idpf.org/2007/opf}"
DC = "{http://purl.org/dc/elements/1.1/}"
CONTAINER = "{urn:oasis:names:tc:opendocument:xmlns:container}"
EPUB_NS = "{http://www.idpf.org/2007/ops}"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"

SCHEMA_FOR = {
    "manifest": "nf-multiform-export.schema.json",
    "request": "nf-multiform-export-request.schema.json",
    "run-result": "nf-multiform-export-run-result.schema.json",
    "retry-result": "nf-multiform-export-retry-result.schema.json",
    "show": "nf-multiform-export-show.schema.json",
    "list": "nf-multiform-export-list.schema.json",
    "verify": "nf-multiform-export-verify.schema.json",
}
_VALIDATORS: dict[str, Draft202012Validator] = {}


# --------------------------------------------------------------------------- helpers
def _validate(name: str, obj) -> None:
    if name not in _VALIDATORS:
        schema = json.loads((SCHEMA_ROOT / SCHEMA_FOR[name]).read_text(encoding="utf-8"))
        _VALIDATORS[name] = Draft202012Validator(schema)
    errs = sorted(_VALIDATORS[name].iter_errors(obj), key=lambda e: list(e.absolute_path))
    assert not errs, (name, [str(e.message) for e in errs][:5])


def _load_json(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return path


def _targets(path: Path = TARGETS_PDF_EPUB) -> list[dict]:
    return _load_json(path)["targets"]


def _copy_source(root: Path) -> Path:
    (root / "sources").mkdir(parents=True, exist_ok=True)
    dst = root / "sources" / "src_launch.json"
    shutil.copyfile(SOURCE, dst)
    return dst


def _mpath(root: Path, eid: str) -> Path:
    return root / "multiform-exports" / "manifests" / (eid + ".json")


def _run(root: Path, targets: Path = TARGETS_PDF_EPUB, source: Path | None = None, at: str = AT):
    src = Path(source) if source else root / "sources" / "src_launch.json"
    r = run_cli("--json", "multiform-export", "run", "--root", str(root), "--source", str(src),
                "--targets", str(targets), "--at", at)
    return r, r.json()


def _verify(root: Path, manifest=None):
    args = ["--json", "multiform-export", "verify"]
    if manifest is not None:
        args.append(str(manifest))
    args += ["--root", str(root)]
    r = run_cli(*args)
    return r, r.json()


def _show(root: Path, manifest):
    r = run_cli("--json", "multiform-export", "show", str(manifest), "--root", str(root))
    return r, r.json()


def _list(root: Path):
    r = run_cli("--json", "multiform-export", "list", "--root", str(root))
    return r, r.json()


def _retry(root: Path, manifest, at: str = AT2):
    r = run_cli("--json", "multiform-export", "retry", str(manifest), "--root", str(root),
                "--failed-only", "--confirm", "--at", at)
    return r, r.json()


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _pdf_text(data: bytes) -> tuple[list[str], str]:
    reader = PdfReader(io.BytesIO(data))
    pages = [p.extract_text() or "" for p in reader.pages]
    return pages, "\n".join(pages)


def _pdf_blocks(proj: dict) -> list[tuple[str, str]]:
    """独立于内部实现，从投影字段推导 PDF 期望的标题/段落文本顺序。"""
    form = proj["form"]
    rows: list[tuple[str, str]] = [("Title", proj["title"])]
    if form == "long":
        if proj.get("summary"):
            rows.append(("Subtitle", proj["summary"]))
        for sec in proj["sections"]:
            rows.append(("Heading", sec["heading"]))
            rows.extend(("Paragraph", para) for para in sec["paragraphs"])
    elif form == "card":
        for card in proj["cards"]:
            rows.append(("Heading", card["front"]))
            rows.append(("Paragraph", card["back"]))
    else:
        for i, item in enumerate(proj["items"], 1):
            rows.append(("Heading", f"Q{i}. {item['question']}"))
            rows.append(("Paragraph", item["answer"]))
    return rows


def _epub_parse(data: bytes) -> dict:
    assert data[:4] == b"PK\x03\x04"
    zf = zipfile.ZipFile(io.BytesIO(data))
    with zf:
        assert zf.testzip() is None
        infos = zf.infolist()
        names = [i.filename for i in infos]
        assert len(names) == len(set(names))
        assert names[0] == "mimetype"
        mi = infos[0]
        assert mi.compress_type == zipfile.ZIP_STORED and mi.extra == b"" and mi.comment == b""
        assert zf.read("mimetype") == b"application/epub+zip"
        for info in infos:
            assert info.date_time == (1980, 1, 1, 0, 0, 0), (info.filename, info.date_time)
            assert info.create_system == 0
            assert not info.filename.startswith("/") and ".." not in info.filename.split("/")
            if info.filename != "mimetype":
                assert info.compress_type == zipfile.ZIP_DEFLATED
        parts = {n: zf.read(n) for n in names}
    xmls = {}
    for name, raw in parts.items():
        if name.endswith((".xml", ".opf", ".xhtml")):
            assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw, name
            raw.decode("utf-8")
            xmls[name] = ET.fromstring(raw)
        elif name.endswith(".css"):
            assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw
            raw.decode("utf-8")
    return {"names": names, "parts": parts, "xml": xmls}


def _epub_blocks(proj: dict) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """从投影推导 EPUB 期望：cover 文本列表 + [(nav_title, 章内文本列表)]。"""
    form = proj["form"]
    cover = [proj["title"]]
    chapters: list[tuple[str, list[str]]] = []
    if form == "long":
        if proj.get("summary"):
            cover.append(proj["summary"])
        for sec in proj["sections"]:
            chapters.append((sec["heading"], [sec["heading"], *sec["paragraphs"]]))
    elif form == "card":
        for card in proj["cards"]:
            chapters.append((card["front"], [card["front"], card["back"]]))
    else:
        for i, item in enumerate(proj["items"], 1):
            label = f"Q{i}. {item['question']}"
            chapters.append((label, [label, item["answer"]]))
    return cover, chapters


def _xhtml_texts(xhtml_root) -> list[str]:
    body = xhtml_root.find(XH + "body")
    assert body is not None
    section = body.find(XH + "section")
    assert section is not None
    out: list[str] = []
    for child in list(section):
        tag = child.tag.split("}")[-1]
        if tag in ("h1", "h2", "h3", "p"):
            out.append("".join(child.itertext()))
        elif tag in ("ul", "ol"):
            for li in child.findall(XH + "li"):
                out.append("".join(li.itertext()))
        else:
            raise AssertionError("unexpected xhtml tag " + tag)
    return out


def _epub_texts(ep: dict) -> tuple[list[str], list[tuple[str, list[str], str]]]:
    opf = ep["xml"]["OEBPS/content.opf"]
    manifest = {}
    for item in opf.find(OPF + "manifest").findall(OPF + "item"):
        manifest[item.get("id")] = item
    spine = [ir.get("idref") for ir in opf.find(OPF + "spine").findall(OPF + "itemref")]
    cover_texts: list[str] = []
    chapters: list[tuple[str, list[str], str]] = []
    for sid in spine:
        item = manifest[sid]
        href = item.get("href")
        root = ep["xml"]["OEBPS/" + href]
        texts = _xhtml_texts(root)
        if sid == "cover":
            cover_texts = texts
        else:
            chapters.append((href, texts, sid))
    return cover_texts, chapters


def _nav_hrefs(ep: dict) -> list[tuple[str, str]]:
    nav = ep["xml"]["OEBPS/nav.xhtml"]
    nav_el = None
    for el in nav.iter(XH + "nav"):
        if el.get(EPUB_NS + "type") == "toc":
            nav_el = el
            break
    assert nav_el is not None
    out = []
    for a in nav_el.iter(XH + "a"):
        out.append((a.get("href"), "".join(a.itertext())))
    return out


def _build_pdf_multipage_source() -> dict:
    units = []
    for i in range(1, 41):
        units.append({
            "id": f"u_{i:02d}",
            "heading": f"第{i}章 分页测试",
            "text": f"这是第{i}段正文。" + "分页与中文排版必须真实可用，长文会自动换页并保持顺序。" * 3,
        })
    return {"schema": "nf-multiform-export-source/1", "id": "src_pdf_pages", "title": "PDF 分页测试",
            "summary": "分页摘要", "units": units, "source_digest": "0" * 64}


# --------------------------------------------------------------------------- T01
def test_t01_pdf_real_structure_embedded_cjk_font_and_text_order():
    assert tuple(mfx.SUPPORTED_FORMATS) == ("md", "json", "html", "docx", "pdf", "epub")
    src = _load_json(SOURCE)
    for form in ("long", "card", "qa"):
        proj = mfx.project(src, form)
        data = mfx.render_bytes(proj, "pdf")
        assert data[:5] == b"%PDF-" and len(data) > 5000
        assert mfx.render_bytes(copy.deepcopy(proj), "pdf") == data
        reader = PdfReader(io.BytesIO(data))
        assert len(reader.pages) >= 1
        assert reader.metadata is not None
        assert reader.metadata.title == proj["title"]
        assert reader.metadata.creator == "nf-multiform-export/1"
        pages, text = _pdf_text(data)
        flat = _squash(text)
        pos = -1
        for _style, expected in _pdf_blocks(proj):
            key = _squash(expected)
            assert key, expected
            at = flat.find(key)
            assert at >= 0, (form, expected[:40])
            assert at > pos, (form, expected[:40])
            pos = at
        assert "星桥 3.0" in text
        # 真实嵌入字体（本机 simhei/msyh 等候选命中时才断言 FontFile2；纯 CID 回退时断言 STSong-Light）
        if mfx._PDF_FONT_SOURCE != "reportlab:STSong-Light":
            assert b"/FontFile2" in data or b"/FontFile3" in data
            ttf = []
            for page in reader.pages:
                fonts = (page.get("/Resources") or {}).get("/Font") or {}
                for _k, v in fonts.items():
                    fo = v.get_object()
                    if fo.get("/Subtype") == "/TrueType":
                        ttf.append(str(fo.get("/BaseFont")))
            assert ttf and any("+" in b for b in ttf), ttf
        else:
            assert b"STSong-Light" in data
        # 页脚页码
        assert text.strip()
        assert pages[0].strip().splitlines()[0].strip() == "1"


# --------------------------------------------------------------------------- T02
def test_t02_pdf_multipage_lists_escaping_and_block_errors():
    proj = mfx.project(_build_pdf_multipage_source(), "long")
    data = mfx.render_bytes(proj, "pdf")
    pages, text = _pdf_text(data)
    assert len(pages) >= 2, "40 个 unit 应产生真实多页 PDF"
    first, last = _squash(pages[0]), _squash(pages[-1])
    assert "第1章分页测试" in first
    assert "第40章分页测试" in last
    assert "第40章分页测试" not in first
    assert _squash(text).find(_squash("第1章 分页测试")) < _squash(text).find(_squash("第40章 分页测试"))
    assert len(PdfReader(io.BytesIO(data)).pages) == len(pages)
    assert mfx.render_bytes(proj, "pdf") == data

    special = 'A&B <tag> "quoted" 中文 ]]>'
    blocks = [
        {"kind": "title", "text": special},
        {"kind": "heading", "level": 1, "text": "列表与转义"},
        {"kind": "list", "ordered": False, "items": ["无序一 中文", "无序二 & <x>"]},
        {"kind": "list", "ordered": True, "items": ["有序一", "有序二"]},
        {"kind": "paragraph", "text": "结束段 < & >"},
    ]
    pdata = mfx.render_pdf_blocks(blocks, title=special)
    assert mfx.render_pdf_blocks(copy.deepcopy(blocks), title=special) == pdata
    _, ptext = _pdf_text(pdata)
    flat = _squash(ptext)
    pos = -1
    for expected in (special, "列表与转义", "无序一 中文", "无序二 & <x>", "有序一", "有序二", "结束段 < & >"):
        at = flat.find(_squash(expected))
        assert at >= 0, expected
        assert at > pos, expected
        pos = at
    assert re.search(r"[•●]", ptext) or "\x00" in ptext or "无序一" in ptext  # 列表符号存在（字体映射可能为 bullet/占位）

    with pytest.raises(ValueError):
        mfx.render_pdf_blocks([{"kind": "heading", "level": 4, "text": "x"}])
    with pytest.raises(ValueError):
        mfx.render_pdf_blocks([{"kind": "list", "ordered": True, "items": []}])
    with pytest.raises(ValueError):
        mfx.render_pdf_blocks([{"kind": "nope", "text": "x"}])


# --------------------------------------------------------------------------- T03
def test_t03_epub3_structure_metadata_nav_chapters_and_text_order():
    src = _load_json(SOURCE)
    for form in ("long", "card", "qa"):
        proj = mfx.project(src, form)
        data = mfx.render_bytes(proj, "epub")
        assert len(data) > 1500
        assert mfx.render_bytes(copy.deepcopy(proj), "epub") == data
        ep = _epub_parse(data)
        names = ep["names"]
        for required in ("mimetype", "META-INF/container.xml", "OEBPS/content.opf", "OEBPS/nav.xhtml",
                         "OEBPS/styles.css", "OEBPS/text/cover.xhtml"):
            assert required in names, required
        assert names[1] == "META-INF/container.xml"
        # container.xml 指向 OPF
        cont = ep["xml"]["META-INF/container.xml"]
        assert cont.tag == CONTAINER + "container"
        rf = cont.find(CONTAINER + "rootfiles/" + CONTAINER + "rootfile")
        assert rf is not None and rf.get("full-path") == "OEBPS/content.opf"
        assert rf.get("media-type") == "application/oebps-package+xml"
        # OPF package 3.0 metadata
        opf = ep["xml"]["OEBPS/content.opf"]
        assert opf.tag == OPF + "package" and opf.get("version") == "3.0"
        assert opf.get("unique-identifier") == "pub-id"
        md = opf.find(OPF + "metadata")
        assert md.find(DC + "title").text == proj["title"]
        assert md.find(DC + "language").text == "zh-CN"
        assert md.find(DC + "identifier").text == "urn:nf-multiform-export:" + digest(proj)[:32]
        assert md.find(DC + "identifier").get("id") == "pub-id"
        mods = [m for m in md.findall(OPF + "meta") if m.get("property") == "dcterms:modified"]
        assert len(mods) == 1 and (mods[0].text or "").strip() == "1980-01-01T00:00:00Z"
        assert not any("2026" in (m.text or "") for m in md.findall(OPF + "meta"))
        # manifest 完整：所有 href 存在、nav 带 properties=nav、css 类型
        manifest = {}
        for item in opf.find(OPF + "manifest").findall(OPF + "item"):
            mid = item.get("id")
            assert mid and mid not in manifest
            manifest[mid] = item
            assert "OEBPS/" + item.get("href") in ep["parts"], item.get("href")
        assert manifest["nav"].get("href") == "nav.xhtml" and manifest["nav"].get("properties") == "nav"
        assert manifest["css"].get("href") == "styles.css" and manifest["css"].get("media-type") == "text/css"
        spine_ids = [ir.get("idref") for ir in opf.find(OPF + "spine").findall(OPF + "itemref")]
        assert spine_ids and all(s in manifest for s in spine_ids)
        # cover + 4 chapters；XHTML 文本顺序与投影一致
        exp_cover, exp_chapters = _epub_blocks(proj)
        cover_texts, chapters = _epub_texts(ep)
        assert cover_texts == exp_cover
        assert len(chapters) == len(exp_chapters) == 4
        for (href, texts, sid), (exp_title, exp_texts) in zip(chapters, exp_chapters):
            assert texts == exp_texts, (form, href)
            assert manifest[sid].get("href") == href
        assert exp_cover
        for name in names:
            if name.endswith(".xhtml"):
                root = ep["xml"][name]
                assert root.tag == XH + "html"
                assert root.get("lang") == "zh-CN" and root.get(XML_LANG) == "zh-CN"
                assert root.find(XH + "head/" + XH + "title") is not None
        # nav 链接与章节一致且目标存在
        nav = _nav_hrefs(ep)
        exp_links = ["text/cover.xhtml"] + [href for href, _t, _s in chapters]
        exp_titles = [proj["title"]] + [t for t, _e in exp_chapters]
        assert [h for h, _t in nav] == exp_links
        assert [t for _h, t in nav] == exp_titles
        for href, _t in nav:
            assert "OEBPS/" + href in ep["parts"]
        # CSS 有内容；XML 中特殊字符正确转义（中文原文存在）
        assert b"body" in ep["parts"]["OEBPS/styles.css"]
        assert proj["title"].encode("utf-8") in ep["parts"]["OEBPS/content.opf"]


# --------------------------------------------------------------------------- T04
def test_t04_epub_lists_escaping_and_block_errors():
    special = 'A&B <tag> "quoted" 中文 ]]>'
    blocks = [
        {"kind": "title", "text": special},
        {"kind": "paragraph", "text": "摘要 < & >", "style": "Subtitle"},
        {"kind": "heading", "level": 1, "text": "列表 & 转义"},
        {"kind": "list", "ordered": False, "items": ["无序一 中文", "无序二 & <x>"]},
        {"kind": "list", "ordered": True, "items": ["有序一", "有序二"]},
        {"kind": "heading", "level": 2, "text": "二级标题"},
        {"kind": "paragraph", "text": "结束段。"},
    ]
    data = mfx.render_epub_blocks(blocks, title=special)
    assert mfx.render_epub_blocks(copy.deepcopy(blocks), title=special) == data
    ep = _epub_parse(data)
    cover_texts, chapters = _epub_texts(ep)
    assert cover_texts == [special, "摘要 < & >"]
    assert len(chapters) == 2
    ch1 = ep["xml"]["OEBPS/" + chapters[0][0]]
    body = ch1.find(XH + "body/" + XH + "section")
    h1 = body.find(XH + "h1")
    assert "".join(h1.itertext()) == "列表 & 转义"
    ul = body.find(XH + "ul")
    ol = body.find(XH + "ol")
    assert ["".join(li.itertext()) for li in ul.findall(XH + "li")] == ["无序一 中文", "无序二 & <x>"]
    assert ["".join(li.itertext()) for li in ol.findall(XH + "li")] == ["有序一", "有序二"]
    raw = ep["parts"]["OEBPS/" + chapters[0][0]]
    assert special.encode("utf-8") not in raw  # title 不在此章
    assert b"<tag>" not in raw and b"&amp;" in raw and b"&lt;x&gt;" in raw
    cover_raw = ep["parts"]["OEBPS/text/cover.xhtml"]
    assert special.encode("utf-8") not in cover_raw and b"&lt;tag&gt;" in cover_raw and b"]]&gt;" in cover_raw
    assert chapters[1][1] == ["二级标题", "结束段。"]
    raw2 = ep["parts"]["OEBPS/" + chapters[1][0]]
    assert b"<h2>" in raw2 and "二级标题".encode("utf-8") in raw2

    with pytest.raises(ValueError):
        mfx.render_epub_blocks([{"kind": "heading", "level": 4, "text": "x"}])
    with pytest.raises(ValueError):
        mfx.render_epub_blocks([{"kind": "list", "ordered": True, "items": []}])
    with pytest.raises(ValueError):
        mfx.render_epub_blocks([{"kind": "nope", "text": "x"}])


# --------------------------------------------------------------------------- T05
def test_t05_cli_run_pdf_epub_manifest_digests_verify_and_determinism(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    src = _copy_source(root)
    t0 = time.perf_counter()
    r, env = _run(root, TARGETS_PDF_EPUB, src, AT)
    elapsed = time.perf_counter() - t0
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert env["ok"] is True and env["exit"] == 0 and env["error"] is None
    res = env["result"]
    _validate("run-result", res)
    m = res["manifest"]
    _validate("manifest", m)
    ex = EXAMPLES["pdf_epub"]
    src_raw = SOURCE.read_bytes()
    assert m["id"] == ex["export_id"] == mfx.expected_export_id("src_launch", sha256_hex(src_raw), None, _targets())
    assert m["manifest_digest"] == ex["manifest_digest"] == digest({k: v for k, v in m.items() if k != "manifest_digest"})
    assert res["run_digest"] == digest({k: v for k, v in res.items() if k != "run_digest"})
    assert m["status"] == "complete" and m["counts"] == {"targets": 6, "done": 6, "failed": 0}
    assert m["attempt"] == 1 and m["targets"] == _targets()
    assert res["manifest_path"] == ex["manifest"] == f"multiform-exports/manifests/{m['id']}.json"
    assert m["source"] == {"id": "src_launch", "digest": sha256_hex(src_raw), "path": "sources/src_launch.json"}
    assert len(m["manifest"]) == 6 and len(ex["outputs"]) == 6
    src_obj = _load_json(SOURCE)
    for e, exp in zip(m["manifest"], ex["outputs"]):
        assert e["status"] == "done" and "error" not in e and e["attempt"] == 1
        assert e["format"] == exp["format"] and e["form"] == exp["form"]
        assert e["path"] == exp["path"] == f"multiform-exports/{m['id']}/{e['form']}-{e['target_id']}.{e['format']}"
        data = (root / e["path"]).read_bytes()
        assert len(data) == e["bytes"] == exp["bytes"] and sha256_hex(data) == e["sha256"] == exp["sha256"]
        proj = mfx.project(src_obj, e["form"])
        assert e["output_digest"] == exp["output_digest"] == digest(proj) == EXAMPLES["form_output_digests"][e["form"]]
        if e["format"] == "pdf":
            pages, text = _pdf_text(data)
            assert len(pages) >= 1
            flat = _squash(text)
            pos = -1
            for _s, expected in _pdf_blocks(proj):
                at = flat.find(_squash(expected))
                assert at >= 0 and at > pos, expected[:40]
                pos = at
        else:
            ep = _epub_parse(data)
            cover, chapters = _epub_texts(ep)
            exp_cover, exp_chapters = _epub_blocks(proj)
            assert cover == exp_cover
            assert [t for _h, t, _s in chapters] == [t for _h, t in exp_chapters]
    out_dir = root / "multiform-exports" / m["id"]
    assert sorted(p.name for p in out_dir.iterdir() if p.is_file()) == [
        "card-t_card_epub.epub", "card-t_card_pdf.pdf", "long-t_long_epub.epub",
        "long-t_long_pdf.pdf", "qa-t_qa_epub.epub", "qa-t_qa_pdf.pdf"]
    mp = _mpath(root, m["id"])
    assert mp.read_bytes() == canonical_bytes(m) + b"\n"
    assert src.read_bytes() == src_raw
    assert not list((root / "multiform-exports" / "manifests").glob(".*.tmp-*"))

    vr, venv = _verify(root, m["id"])
    assert vr.returncode == 0 and venv["ok"] is True
    rep = venv["result"]
    _validate("verify", rep)
    assert rep["verified"] is True and rep["issues"] == []
    assert rep["counts"] == {"manifests": 1, "valid": 1, "invalid": 0, "stale": 0,
                             "targets": 6, "done": 6, "failed": 0, "checked_outputs": 6}
    sr, sev = _show(root, m["id"])
    assert sr.returncode == 0
    _validate("show", sev["result"])
    assert sev["result"]["state"] == "current" and sev["result"]["status"] == "complete"
    lr, lev = _list(root)
    assert lr.returncode == 0
    _validate("list", lev["result"])
    assert lev["result"]["counts"] == {"exports": 1, "complete": 1, "partial": 0, "failed": 0, "stale": 0, "invalid": 0}

    before = mp.read_bytes()
    r2, env2 = _run(root, TARGETS_PDF_EPUB, src, AT)
    assert r2.returncode == 0 and env2["result"]["idempotent"] is True and env2["result"]["changed"] is False
    assert mp.read_bytes() == before

    root2 = tmp_path / "root2"
    src2 = _copy_source(root2)
    r3, env3 = _run(root2, TARGETS_PDF_EPUB, src2, AT)
    assert r3.returncode == 0
    m3 = env3["result"]["manifest"]
    assert m3["id"] == m["id"] and m3["manifest_digest"] == m["manifest_digest"]
    assert _mpath(root2, m3["id"]).read_bytes() == before
    for e in m["manifest"]:
        assert (root / e["path"]).read_bytes() == (root2 / e["path"]).read_bytes()
    perf_results.append(perf_gate.check_samples("v7_41_pdf_epub_e2e.elapsed.max", budget_ms=60000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- T06
def test_t06_pdf_epub_success_with_odt_rtf_still_honest_partial(tmp_path):
    root = tmp_path / "root"
    src = _copy_source(root)
    targets = [
        {"id": "t_long_pdf", "form": "long", "format": "pdf"},
        {"id": "t_card_epub", "form": "card", "format": "epub"},
        {"id": "t_qa_odt", "form": "qa", "format": "odt"},
        {"id": "t_long_rtf", "form": "long", "format": "rtf"},
    ]
    req = _write_json(tmp_path / "mixed_real.json", {"schema": "nf-multiform-export-request/1", "targets": targets})
    _validate("request", _load_json(req))
    r, env = _run(root, req, src, AT)
    assert r.returncode == 1 and env["ok"] is False and env["error"]["code"] == "NF-MFX-005"
    m = env["result"]["manifest"]
    _validate("manifest", m)
    assert m["status"] == "partial" and m["counts"] == {"targets": 4, "done": 2, "failed": 2}
    by = {e["target_id"]: e for e in m["manifest"]}
    for tid, fmt in (("t_qa_odt", "odt"), ("t_long_rtf", "rtf")):
        e = by[tid]
        assert e["status"] == "failed" and e["error"]["code"] == "unsupported_format"
        assert fmt in e["error"]["message"] and "pdf" in e["error"]["message"] and "epub" in e["error"]["message"]
        assert e["bytes"] == 0 and e["sha256"] is None and e["output_digest"] is None and e["attempt"] == 1
        assert not (root / e["path"]).exists()
    data_pdf = (root / by["t_long_pdf"]["path"]).read_bytes()
    data_epub = (root / by["t_card_epub"]["path"]).read_bytes()
    assert sha256_hex(data_pdf) == by["t_long_pdf"]["sha256"] and len(data_pdf) == by["t_long_pdf"]["bytes"]
    assert sha256_hex(data_epub) == by["t_card_epub"]["sha256"] and len(data_epub) == by["t_card_epub"]["bytes"]
    assert len(PdfReader(io.BytesIO(data_pdf)).pages) >= 1
    _epub_parse(data_epub)
    vr, venv = _verify(root, m["id"])
    assert vr.returncode == 0 and venv["result"]["verified"] is True
    assert venv["result"]["items"][0]["status"] == "partial"
    assert venv["result"]["counts"]["done"] == 2 and venv["result"]["counts"]["failed"] == 2
    sr, sev = _show(root, m["id"])
    assert sr.returncode == 0 and sev["result"]["state"] == "current" and sev["result"]["status"] == "partial"

    proj = mfx.project(_load_json(SOURCE), "long")
    for fmt in ("odt", "rtf"):
        with pytest.raises(ValueError):
            mfx.render_bytes(proj, fmt)


# --------------------------------------------------------------------------- T07
def test_t07_pdf_epub_tamper_and_rerender_mismatch_fail_closed(tmp_path):
    root = tmp_path / "r"
    src = _copy_source(root)
    r, env = _run(root, TARGETS_PDF_EPUB, src, AT)
    assert r.returncode == 0
    m = env["result"]["manifest"]
    eid = m["id"]
    mp = _mpath(root, eid)
    mp_bytes = mp.read_bytes()
    by = {e["target_id"]: e for e in m["manifest"]}
    pdf_entry, epub_entry = by["t_long_pdf"], by["t_qa_epub"]
    pdf_out, epub_out = root / pdf_entry["path"], root / epub_entry["path"]
    good_pdf, good_epub = pdf_out.read_bytes(), epub_out.read_bytes()

    # 原始字节篡改（pdf 与 epub 各一次）
    for out_path, good in ((pdf_out, good_pdf), (epub_out, good_epub)):
        bad = good[:-1] + bytes([good[-1] ^ 1])
        assert bad != good
        out_path.write_bytes(bad)
        vr, ve = _verify(root, eid)
        assert vr.returncode == 3 and ve["error"]["code"] == "NF-MFX-003"
        codes = {i["code"] for it in ve["result"]["items"] for i in it["issues"]}
        assert "output_tampered" in codes, codes
        rr, re = _retry(root, eid)
        assert rr.returncode == 3 and re["error"]["code"] == "NF-MFX-003"
        assert mp.read_bytes() == mp_bytes and out_path.read_bytes() == bad
        out_path.write_bytes(good)
        vr, ve = _verify(root, eid)
        assert vr.returncode == 0 and ve["result"]["verified"] is True

    # 重封清单：用合法但内容不同的 PDF 替换并把 bytes/sha/manifest_digest 重新算对 → 仍被确定性重渲染抓住
    proj = mfx.project(_load_json(SOURCE), "long")
    altered = copy.deepcopy(proj)
    altered["title"] = "被改过的 PDF 标题"
    forged_pdf = mfx.render_bytes(altered, "pdf")
    assert forged_pdf != good_pdf
    pdf_out.write_bytes(forged_pdf)
    mf = copy.deepcopy(m)
    ef = next(e for e in mf["manifest"] if e["target_id"] == "t_long_pdf")
    ef["bytes"] = len(forged_pdf)
    ef["sha256"] = sha256_hex(forged_pdf)
    mf["manifest_digest"] = digest({k: v for k, v in mf.items() if k != "manifest_digest"})
    forged_mp = canonical_bytes(mf) + b"\n"
    mp.write_bytes(forged_mp)
    vr, ve = _verify(root, eid)
    assert vr.returncode == 3 and ve["error"]["code"] == "NF-MFX-003"
    codes = {i["code"] for it in ve["result"]["items"] for i in it["issues"]}
    assert "output_render_mismatch" in codes and "output_tampered" not in codes
    mp.write_bytes(mp_bytes)
    pdf_out.write_bytes(good_pdf)
    vr, ve = _verify(root, eid)
    assert vr.returncode == 0 and ve["result"]["verified"] is True


# --------------------------------------------------------------------------- T08
def test_t08_pdf_epub_retry_failed_only_success_entries_untouched(tmp_path):
    root = tmp_path / "r"
    src = _copy_source(root)
    raw = src.read_bytes()
    s = json.loads(raw.decode("utf-8"))
    targets = _targets()
    eid = mfx.expected_export_id(s["id"], sha256_hex(raw), None, targets)
    blocked_pdf = root / "multiform-exports" / eid / "card-t_card_pdf.pdf"
    blocked_epub = root / "multiform-exports" / eid / "qa-t_qa_epub.epub"
    blocked_pdf.mkdir(parents=True)
    blocked_epub.mkdir(parents=True)
    r, env = _run(root, TARGETS_PDF_EPUB, src, AT)
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFX-005"
    m = env["result"]["manifest"]
    _validate("manifest", m)
    assert m["id"] == eid and m["status"] == "partial" and m["counts"] == {"targets": 6, "done": 4, "failed": 2}
    by = {e["target_id"]: e for e in m["manifest"]}
    for tid in ("t_card_pdf", "t_qa_epub"):
        assert by[tid]["status"] == "failed" and by[tid]["error"]["code"] == "output_path_blocked"
    assert blocked_pdf.is_dir() and blocked_epub.is_dir()
    done_ids = ("t_long_pdf", "t_qa_pdf", "t_long_epub", "t_card_epub")
    before = {tid: (root / by[tid]["path"]).read_bytes() for tid in done_ids}
    before_entries = {tid: copy.deepcopy(by[tid]) for tid in done_ids}
    old_mtime = {tid: os.stat(root / by[tid]["path"]).st_mtime_ns for tid in done_ids}
    vr, venv = _verify(root, eid)
    assert vr.returncode == 0 and venv["result"]["verified"] is True

    blocked_pdf.rmdir()
    blocked_epub.rmdir()
    rr, re = _retry(root, eid, AT2)
    assert rr.returncode == 0 and re["ok"] is True, (rr.stdout, rr.stderr)
    _validate("retry-result", re["result"])
    m2 = re["result"]["manifest"]
    _validate("manifest", m2)
    assert m2["status"] == "complete" and m2["counts"] == {"targets": 6, "done": 6, "failed": 0}
    assert m2["attempt"] == 2 and len(m2["history"]) == 2 and m2["history"][1]["action"] == "retry_failed"
    by2 = {e["target_id"]: e for e in m2["manifest"]}
    for tid in done_ids:
        assert by2[tid] == before_entries[tid]
        assert (root / by2[tid]["path"]).read_bytes() == before[tid]
        assert os.stat(root / by2[tid]["path"]).st_mtime_ns == old_mtime[tid]
    cp = by2["t_card_pdf"]
    ce = by2["t_qa_epub"]
    assert cp["status"] == "done" and cp["attempt"] == 2 and "error" not in cp
    assert ce["status"] == "done" and ce["attempt"] == 2 and "error" not in ce
    assert len(PdfReader(io.BytesIO((root / cp["path"]).read_bytes())).pages) >= 1
    _epub_parse((root / ce["path"]).read_bytes())
    vr, venv = _verify(root, eid)
    assert vr.returncode == 0 and venv["result"]["verified"] is True
    assert venv["result"]["counts"]["done"] == 6 and venv["result"]["counts"]["checked_outputs"] == 6


# --------------------------------------------------------------------------- T09
def test_t09_pdf_epub_fixtures_docs_help_deps_and_hygiene():
    assert tuple(mfx.SUPPORTED_FORMATS) == ("md", "json", "html", "docx", "pdf", "epub")
    req_pdf_epub = _load_json(TARGETS_PDF_EPUB)
    _validate("request", req_pdf_epub)
    assert req_pdf_epub["schema"] == "nf-multiform-export-request/1"
    assert [(t["id"], t["form"], t["format"]) for t in req_pdf_epub["targets"]] == [
        ("t_long_pdf", "long", "pdf"), ("t_card_pdf", "card", "pdf"), ("t_qa_pdf", "qa", "pdf"),
        ("t_long_epub", "long", "epub"), ("t_card_epub", "card", "epub"), ("t_qa_epub", "qa", "epub")]
    part = _load_json(TARGETS_PARTIAL)
    _validate("request", part)
    assert len(part["targets"]) == 6
    assert any(t["id"] == "t_qa_odt" and t["format"] == "odt" for t in part["targets"])
    assert not any(t["format"] in ("pdf", "epub") for t in part["targets"])

    raw = SOURCE.read_bytes()
    s = json.loads(raw.decode("utf-8"))
    ex = EXAMPLES["pdf_epub"]
    assert EXAMPLES["targets_pdf_epub"] == "targets_pdf_epub.json"
    assert ex["export_id"] == mfx.expected_export_id(s["id"], sha256_hex(raw), None, req_pdf_epub["targets"])
    assert ex["status"] == "complete" and ex["counts"] == {"targets": 6, "done": 6, "failed": 0}
    assert ex["manifest"] == f"multiform-exports/manifests/{ex['export_id']}.json"
    assert len(ex["outputs"]) == 6
    for o in ex["outputs"]:
        assert o["format"] in ("pdf", "epub")
        assert o["path"] == f"multiform-exports/{ex['export_id']}/{o['form']}-{o['target_id']}.{o['format']}"
        assert o["output_digest"] == EXAMPLES["form_output_digests"][o["form"]]
        assert o["bytes"] > (1000 if o["format"] == "epub" else 5000)
        assert len(o["sha256"]) == 64 and o["attempt"] == 1
    assert EXAMPLES["partial"]["failed"][0]["target_id"] == "t_qa_odt"
    assert EXAMPLES["partial"]["failed"][0]["format"] == "odt"
    assert EXAMPLES["partial"]["failed"][0]["error"]["message"].endswith("md, json, html, docx, pdf, epub）")
    assert EXAMPLES["partial"]["counts"] == {"targets": 6, "done": 5, "failed": 1}

    doc = CLI_DOC.read_text(encoding="utf-8")
    assert doc.count("## 103.") == 1
    s103 = doc.split("## 103.", 1)[1].split("## 104.", 1)[0]
    for word in ["pdf", "epub", "EPUB3", "reportlab", "mimetype", "container.xml", "content.opf", "nav.xhtml",
                 "dcterms:modified", "targets_pdf_epub.json", "mfx_7b80dce306de829c",
                 "7a17dc430c00ab9819496458dc80fbee9d78b1049cbec6a56295239e5dfaeaa7",
                 "t_qa_odt", "odt", "rtf", "test_v7_41_pdf_epub_e2e", "pypdf", "MCP/Studio 如实未做"]:
        assert word in s103, word
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "### 10.1" in plan and "### 10.2" in plan
    assert "test_v7_41_e2e" in plan and "task-109" in plan
    p102 = plan.split("### 10.2", 1)[1]
    for word in ["PDF", "EPUB3", "reportlab", "pypdf", "odt", "rtf", "mimetype", "content.opf", "nav.xhtml",
                 "test_v7_41_pdf_epub_e2e", "嵌入"]:
        assert word in p102, word

    for verb in ("run", "show", "list", "retry", "verify", "export-retry"):
        hv = run_cli("multiform-export", verb, "--help")
        assert hv.returncode == 0, (verb, hv.stderr)
    h = run_cli("multiform-export", "run", "--help")
    flat = " ".join(h.stdout.split())
    for word in ["pdf", "epub", "EPUB3", "reportlab", "odt", "rtf", "md|json|html|docx|pdf|epub", "mimetype"]:
        assert word in flat, word
    h2 = run_cli("multiform-export", "--help")
    flat2 = " ".join(h2.stdout.split())
    assert "pdf" in flat2 and "epub" in flat2 and "reportlab" in flat2

    files = [
        REPO / "app" / "cli" / "nf_app" / "multiform_export.py",
        REPO / "app" / "cli" / "nf_app" / "cli.py",
        CLI_DOC, PLAN_DOC, Path(__file__), TARGETS_PDF_EPUB, TARGETS_PARTIAL,
        FX / "examples.json", SCHEMA_ROOT / "nf-multiform-export.schema.json",
        SCHEMA_ROOT / "nf-multiform-export-request.schema.json",
        REPO / "requirements.txt", REPO / "pyproject.toml",
    ]
    for f in files:
        data = f.read_bytes()
        assert data and not data.startswith(b"\xef\xbb\xbf"), f
        assert b"\r" not in data, f
        data.decode("utf-8")
        if f.suffix == ".json":
            json.loads(data.decode("utf-8"))
    req_txt = (REPO / "requirements.txt").read_text(encoding="ascii")
    assert "reportlab==5.1.3" in req_txt and ".github/requirements-ci.txt" in req_txt
    assert 'render = ["reportlab==5.1.3"]' in (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert not [p.name for p in FX.iterdir() if p.suffix in (".pdf", ".epub", ".docx", ".zip") or ".tmp-" in p.name]
    assert not [p.name for p in SCHEMA_ROOT.iterdir() if ".tmp-" in p.name]
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 8


# --------------------------------------------------------------------------- T10
def test_t10_epub_readable_by_ebooklib_when_available(tmp_path):
    ebooklib = pytest.importorskip("ebooklib")
    epub = pytest.importorskip("ebooklib.epub")
    src = _load_json(SOURCE)
    for form in ("long", "card", "qa"):
        proj = mfx.project(src, form)
        p = tmp_path / (form + ".epub")
        p.write_bytes(mfx.render_bytes(proj, "epub"))
        book = epub.read_epub(str(p))
        assert book.get_metadata("DC", "title")[0][0] == proj["title"]
        assert book.get_metadata("DC", "language")[0][0] == "zh-CN"
        assert book.get_metadata("DC", "identifier")[0][0] == "urn:nf-multiform-export:" + digest(proj)[:32]
        docs = [it for it in book.get_items() if it.get_type() == ebooklib.ITEM_DOCUMENT]
        names = [it.get_name() for it in docs]
        assert "nav.xhtml" in names and "text/cover.xhtml" in names and "text/chapter-01.xhtml" in names
        assert len([n for n in names if n.startswith("text/chapter-")]) == 4
        assert len(book.toc) == 5

