"""V7-83 补全：真实 DOCX 样式渲染（render-docx，nf-style-pack-render-docx/1）e2e（6 道）。

R01 真实 OOXML zip 七部件/固定元数据/styles 逐 token 映射/sectPr 页边距/正文回读摘要一致/确定性与源只读；
R02 两个样式包同源同正文得到不同 styles 值/不同字节，content_digest 相同；
R03 CLI --json/human/help、schema closed、docs §145/plan §10.2、fixtures pins；
R04 篡改/过期/冲突/不覆盖/坏输入全部 fail-closed 零写，apply 仍兼容；
R05 V7-41 multiform-export 生成的真实 docx（Title/Subtitle/明 heading/列表）及转义/emoji 文本可渲染不丢字；
R06 性能阈值、hygiene、旧 14 道测试清单仍在。
"""
from __future__ import annotations

import ast
import copy
import io
import os
import shutil
import sys
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import multiform_export as mfx  # noqa: E402
from nf_app import style_pack as sp  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "style_pack"
RFX = FIXTURES / "style_pack_render"
SCHEMA_ROOT = SCHEMA_DIR / "style_pack"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-83_STYLE_PACK_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "style_pack.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "style_pack_cmd.py"
OLD_TEST = Path(__file__).with_name("test_v7_83_e2e.py")
TEST_FILE = Path(__file__).resolve()
NL = bytes([10])
BOM = bytes([0xEF, 0xBB, 0xBF])
FORMAL = "sty_formal_paper"
MODERN = "sty_modern_brief"
AT = "2026-12-20T04:00:00Z"
AT2 = "2026-12-20T04:10:00Z"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
CP = "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}"
DC = "{http://purl.org/dc/elements/1.1/}"
DCT = "{http://purl.org/dc/terms/}"
SCHEMA_FILE = "nf-style-pack-render-docx.schema.json"
EXPECTED_TESTS = [
    "test_r01_real_docx_render_styles_content_and_determinism",
    "test_r02_two_packs_same_content_different_styles_and_bytes",
    "test_r03_cli_schema_docs_fixtures_help",
    "test_r04_errors_tamper_stale_conflict_no_overwrite_zero_write",
    "test_r05_multiform_generated_docx_and_edge_text_render_without_loss",
    "test_r06_performance_hygiene_and_regression_inventory",
]
SCHEMA_FILES = [
    "nf-style-pack.schema.json",
    "nf-style-pack-doc.schema.json",
    "nf-style-pack-doc-state.schema.json",
    "nf-style-pack-show.schema.json",
    "nf-style-pack-preview.schema.json",
    "nf-style-pack-render-docx.schema.json",
    "nf-style-pack-apply.schema.json",
    "nf-style-pack-diff.schema.json",
    "nf-style-pack-export.schema.json",
    "nf-style-pack-import.schema.json",
    "nf-style-pack-verify.schema.json",
    "nf-style-pack-list.schema.json",
]
VALIDATORS: dict = {}


# ---------------------------------------------------------------- helpers
def _validator():
    v = VALIDATORS.get("render")
    if v is None:
        v = Draft202012Validator(loads_strict((SCHEMA_ROOT / SCHEMA_FILE).read_bytes()))
        VALIDATORS["render"] = v
    return v


def _validate(obj) -> None:
    errs = sorted(_validator().iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, "; ".join(str(e.message) + " at /" + "/".join(str(p) for p in e.path) for e in errs[:5])


def _invalid(obj) -> None:
    assert not _validator().is_valid(obj), "schema 不应接受: %s" % str(obj)[:240]


def _examples() -> dict:
    return loads_strict((RFX / "examples.json").read_bytes())


def _pack(name: str) -> dict:
    return loads_strict((FX / "packs" / (name + ".json")).read_bytes())


def _pack_bytes(p: dict) -> bytes:
    return canonical_bytes(p) + NL


def _seed(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(FX / "packs", root / "style-packs")
    return root


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def _expect(fn, code: str, msg: str = "") -> AppError:
    try:
        fn()
    except AppError as exc:
        assert exc.code == code, (exc.code, exc.message, msg)
        assert exc.message and exc.fix, (code, msg)
        return exc
    raise AssertionError("期望 %s 但未抛错: %s" % (code, msg))


def _build_source_zip() -> bytes:
    ex = _examples()["zip_build"]
    assert ex["parts"] == ["word/document.xml", "word/numbering.xml"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for part, fname in zip(ex["parts"], ("source_rich.document.xml", "source_rich.numbering.xml")):
            zi = zipfile.ZipInfo(part, date_time=tuple(ex["zip_date_time"]))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, (RFX / fname).read_bytes())
    return buf.getvalue()


def _render(root: Path, style: str, src: Path, out: Path, **kw) -> dict:
    kw.setdefault("at", AT)
    kw.setdefault("by", "alice")
    return sp.render_docx(root, style, src, out, **kw)


def _parse_docx_strict(data: bytes) -> dict:
    assert data[:4] == b"PK\x03\x04", data[:16]
    assert zipfile.is_zipfile(io.BytesIO(data))
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert zf.testzip() is None
        names = zf.namelist()
        assert names == list(sp.DOCX_PARTS), names
        assert len(names) == len(set(names))
        for name in names:
            info = zf.getinfo(name)
            assert info.date_time == (1980, 1, 1, 0, 0, 0), (name, info.date_time)
            assert info.extra == b"" and info.comment == b"", name
            assert info.create_system == 0 and info.compress_type == zipfile.ZIP_DEFLATED, name
            assert not name.startswith("/") and "\\" not in name and ".." not in name.split("/"), name
        parts = {name: zf.read(name) for name in names}
    xml = {}
    for name, raw in parts.items():
        assert not raw.startswith(BOM), name
        assert b"\r" not in raw, name
        raw.decode("utf-8")
        xml[name] = ET.fromstring(raw)
    return {"names": names, "parts": parts, "xml": xml}


def _paragraph_rows(doc: dict) -> list:
    root = doc["xml"]["word/document.xml"]
    assert root.tag == W + "document"
    body = root.find(W + "body")
    assert body is not None
    rows = []
    for p in body.findall(W + "p"):
        ppr = p.find(W + "pPr")
        assert ppr is not None
        ps = ppr.find(W + "pStyle")
        assert ps is not None
        num = ppr.find(W + "numPr")
        nid = None
        if num is not None:
            n = num.find(W + "numId")
            assert n is not None
            nid = int(n.get(W + "val"))
        text = "".join(t.text or "" for t in p.iter(W + "t"))
        rows.append((ps.get(W + "val"), text, nid))
    return rows


def _para_texts(doc: dict) -> list:
    return [row[1] for row in _paragraph_rows(doc)]


def _style_el(styles, style_id: str):
    for st in styles.findall(W + "style"):
        if st.get(W + "styleId") == style_id:
            return st
    raise AssertionError("缺少 style %s" % style_id)


def _style_ppr(styles, style_id: str):
    ppr = _style_el(styles, style_id).find(W + "pPr")
    assert ppr is not None, style_id
    return ppr


def _style_rpr(styles, style_id: str):
    rpr = _style_el(styles, style_id).find(W + "rPr")
    assert rpr is not None, style_id
    return rpr


def _child(el, name: str):
    c = el.find(W + name)
    assert c is not None, name
    return c


def _sz(rpr) -> int:
    return int(_child(rpr, "sz").get(W + "val"))


def _color(rpr) -> str:
    return _child(rpr, "color").get(W + "val")


def _fonts(rpr) -> tuple:
    f = _child(rpr, "rFonts")
    return (f.get(W + "ascii"), f.get(W + "hAnsi"), f.get(W + "eastAsia"), f.get(W + "cs"))


def _spacing(ppr) -> dict:
    return {k.split("}")[-1]: v for k, v in _child(ppr, "spacing").attrib.items()}


def _sect_margins(doc: dict) -> dict:
    body = doc["xml"]["word/document.xml"].find(W + "body")
    sect = body.find(W + "sectPr")
    assert sect is not None
    mar = sect.find(W + "pgMar")
    assert mar is not None
    return {k: int(mar.get(W + k)) for k in ("top", "right", "bottom", "left", "header", "footer", "gutter")}


def _fingerprint(doc: dict) -> dict:
    styles = doc["xml"]["word/styles.xml"]
    out = {}
    for sid in ("Normal", "Title", "Subtitle", "Heading1", "Heading2", "Heading3", "ListParagraph", "Footer"):
        ppr = _style_ppr(styles, sid)
        rpr = _style_rpr(styles, sid)
        out[sid] = {
            "fonts": _fonts(rpr), "sz": _sz(rpr), "color": _color(rpr),
            "spacing": _spacing(ppr), "rule": ppr.find(W + "pBdr") is not None,
        }
    out["margins"] = _sect_margins(doc)
    root = doc["xml"]["word/document.xml"]
    bg = root.find(W + "background")
    out["background"] = None if bg is None else bg.get(W + "color")
    out["pgSz"] = (root.find(W + "body").find(W + "sectPr").find(W + "pgSz").get(W + "w"),
                   root.find(W + "body").find(W + "sectPr").find(W + "pgSz").get(W + "h"))
    return out


def _verify_styles_and_core(doc: dict, pack: dict, expected_core_title: str = "星桥 3.0 发布说明") -> None:
    t = pack["tokens"]
    col = t["colors"]
    cov = t["cover"]
    styles = doc["xml"]["word/styles.xml"]
    assert styles.tag == W + "styles"
    dd = styles.find(W + "docDefaults")
    assert dd is not None
    rprd = dd.find(W + "rPrDefault").find(W + "rPr")
    pprd = dd.find(W + "pPrDefault").find(W + "pPr")
    font = t["font_family"]
    line = (t["line_height"] * 240 + 50) // 100
    after = str(t["paragraph_spacing_pt"] * 20)
    for rpr in (rprd, _style_rpr(styles, "Normal")):
        assert _fonts(rpr) == (font, font, font, font)
        assert _color(rpr) == col["text"][1:]
        assert _sz(rpr) == t["font_size_pt"] * 2
    for ppr in (pprd, _style_ppr(styles, "Normal")):
        space = _spacing(ppr)
        assert space["before"] == "0" and space["after"] == after, space
        assert space["line"] == str(line) and space["lineRule"] == "auto", space
        assert _child(ppr, "shd").get(W + "fill") == col["background"][1:]
    assert _child(rprd, "lang").get(W + "val") == "en-US"
    assert _child(rprd, "lang").get(W + "eastAsia") == "zh-CN"
    assert _style_el(styles, "Normal").get(W + "default") == "1"

    for sid in ("Heading1", "Heading2", "Heading3"):
        lv = int(sid[-1]) - 1
        ppr, rpr = _style_ppr(styles, sid), _style_rpr(styles, sid)
        assert _sz(rpr) == t["heading_sizes_pt"][lv] * 2, sid
        assert _color(rpr) == col["heading"][1:], sid
        assert _fonts(rpr)[0] == font, sid
        assert _spacing(ppr)["after"] == after and _spacing(ppr)["line"] == str(line), sid
        assert _child(ppr, "outlineLvl").get(W + "val") == str(lv), sid
        assert ppr.find(W + "keepNext") is not None, sid
        assert rpr.find(W + "b") is not None, sid

    title_ppr, title_rpr = _style_ppr(styles, "Title"), _style_rpr(styles, "Title")
    assert _sz(title_rpr) == cov["title_size_pt"] * 2
    assert _color(title_rpr) == col["heading"][1:]
    assert _spacing(title_ppr)["after"] == after and _spacing(title_ppr)["line"] == str(line)
    pdr = title_ppr.find(W + "pBdr")
    if cov["rule"]:
        assert pdr is not None
        assert pdr.find(W + "bottom").get(W + "color") == col["accent"][1:]
    else:
        assert pdr is None

    sub_rpr = _style_rpr(styles, "Subtitle")
    assert _sz(sub_rpr) == cov["subtitle_size_pt"] * 2 and _color(sub_rpr) == col["accent"][1:]
    footer_rpr = _style_rpr(styles, "Footer")
    assert _sz(footer_rpr) == cov["footer_size_pt"] * 2 and _color(footer_rpr) == col["text"][1:]
    assert _fonts(footer_rpr)[0] == font
    assert _style_ppr(styles, "Footer").find(W + "spacing") is not None
    assert _style_rpr(styles, "ListParagraph").find(W + "color") is not None
    for sid in ("Subtitle", "Heading1", "Heading2", "Heading3", "ListParagraph"):
        assert _spacing(_style_ppr(styles, sid))["after"] == after, sid
        assert _spacing(_style_ppr(styles, sid))["line"] == str(line), sid

    root = doc["xml"]["word/document.xml"]
    bg = root.find(W + "background")
    assert bg is not None and bg.get(W + "color") == col["background"][1:]
    body = root.find(W + "body")
    sect = body.find(W + "sectPr")
    assert sect is not None
    pgsz = sect.find(W + "pgSz")
    assert pgsz.get(W + "w") == "11906" and pgsz.get(W + "h") == "16838"
    margins = t["margins_pt"]
    mar = _sect_margins(doc)
    for side in ("top", "right", "bottom", "left"):
        assert mar[side] == margins[side] * 20, side
    assert mar["header"] == 720 and mar["footer"] == 720 and mar["gutter"] == 0

    # relationships / content types 闭合
    rroot = doc["xml"]["_rels/.rels"]
    targets = {rel.get("Id"): rel.get("Target") for rel in rroot}
    assert targets["rId1"] == "word/document.xml" and targets["rId2"] == "docProps/core.xml"
    drels = {rel.get("Id"): rel.get("Target") for rel in doc["xml"]["word/_rels/document.xml.rels"]}
    assert drels == {"rId1": "styles.xml", "rId2": "numbering.xml"}
    for rel in drels.values():
        assert "word/" + rel in doc["names"]
    for part in ("word/document.xml", "word/styles.xml", "word/numbering.xml", "docProps/core.xml"):
        assert any(o.get("PartName") == "/" + part for o in doc["xml"]["[Content_Types].xml"].findall(CT + "Override")), part
    # 关系命名空间正确
    assert rroot.tag == R + "Relationships"
    assert doc["xml"]["word/_rels/document.xml.rels"].tag == R + "Relationships"

    # 固定文档元数据：来自 pack.created_at，不是当前时间
    core = doc["xml"]["docProps/core.xml"]
    assert core.tag == CP + "coreProperties"
    assert core.find(DC + "title").text == expected_core_title
    assert core.find(DC + "creator").text == "nf-style-pack/1"
    assert core.find(CP + "lastModifiedBy").text == "nf-style-pack/1"
    assert core.find(DCT + "created").text == pack["created_at"]
    assert core.find(DCT + "modified").text == pack["created_at"]
    subject = core.find(DC + "subject").text
    assert pack["id"] + "@" + pack["version"] in subject
    assert pack["pack_digest"] in core.find(CP + "keywords").text


# ---------------------------------------------------------------- R01
def test_r01_real_docx_render_styles_content_and_determinism(tmp_path: Path) -> None:
    ex = _examples()
    src = tmp_path / "source_rich.docx"
    src.write_bytes(_build_source_zip())
    assert len(src.read_bytes()) == ex["zip_build"]["bytes"]
    assert sha256_hex(src.read_bytes()) == ex["zip_build"]["sha256"]
    root = _seed(tmp_path)
    ap = sp.apply(root, src, FORMAL, at=AT, by="alice")
    assert ap["doc_format"] == "docx" and ap["content_preserved"] is True
    for key in ("content_digest", "title", "words", "chars", "blocks_count", "headings_count"):
        assert ap[key] == ex["content"][key], key
    assert ap["blocks_count"] == 12 and ap["headings_count"] == 3
    assert ex["content"]["blocks"] == sp._parse_docx(src.read_bytes())
    tree_before = _tree(root)
    src_before = src.read_bytes()
    out1 = tmp_path / "rendered" / "formal.docx"
    r1 = _render(root, FORMAL, src, out1)
    _validate(r1)
    pack = _pack(FORMAL)
    assert r1["schema"] == "nf-style-pack-render-docx/1" and r1["action"] == "render-docx"
    assert r1["style_ref"] == {"id": FORMAL, "version": pack["version"], "pack_digest": pack["pack_digest"]}
    assert r1["tokens"] == pack["tokens"]
    assert r1["doc_source"] == src.resolve().as_posix()
    assert r1["source_sha256"] == sha256_hex(src_before) and r1["source_bytes"] == len(src_before)
    assert r1["source_modified"] is False and r1["content_preserved"] is True
    assert r1["content_digest"] == ap["content_digest"] == ex["content"]["content_digest"]
    assert (r1["words"], r1["chars"], r1["blocks_count"], r1["headings_count"]) == (
        ap["words"], ap["chars"], ap["blocks_count"], ap["headings_count"])
    data = out1.read_bytes()
    assert r1["out"] == out1.resolve().as_posix() and out1.stat().st_size == r1["bytes"] == len(data)
    assert r1["sha256"] == sha256_hex(data) == ex["render"]["styles"][FORMAL]["sha256"]
    assert r1["docx_parts"] == list(sp.DOCX_PARTS)
    assert r1["zip_timestamp"] == "1980-01-01T00:00:00Z"
    assert r1["rendered_at"] == AT and r1["rendered_by"] == "human:alice"
    assert r1["result_digest"] == digest({k: v for k, v in r1.items() if k != "result_digest"})
    # 源与 store 只读（apply 的 state 没被 render 改动；render 不写任何 state）
    assert src.read_bytes() == src_before
    assert _tree(root) == tree_before
    assert not (root / "style-pack-store").exists()

    doc = _parse_docx_strict(data)
    rows = _paragraph_rows(doc)
    expected_styles = ["Title", "Subtitle", "Heading1", "Normal", "Heading2", "ListParagraph",
                       "ListParagraph", "Heading3", "ListParagraph", "ListParagraph", "Normal", "Normal"]
    expected_nums = [None, None, None, None, None, 1, 1, None, 2, 2, None, None]
    assert [r[0] for r in rows] == expected_styles
    assert [r[2] for r in rows] == expected_nums
    expected_texts = [b["text"] for b in ex["content"]["blocks"]]
    assert [r[1] for r in rows] == expected_texts
    assert "发布检查：A & B < C" in expected_texts and "异常时一键回退且不丢内容" in expected_texts
    # 回读口径与源一致（不丢 Title/Subtitle/表格内文本/列表文本）
    round_blocks = sp._parse_docx(data)
    assert round_blocks == ex["content"]["blocks"]
    assert sp._content_from_blocks(round_blocks)["content_digest"] == r1["content_digest"]
    _verify_styles_and_core(doc, pack)

    # 确定性：换 out / 换时间/署名 / 换 root 仍逐字节相同；源字节仍不变
    out2 = tmp_path / "other" / "again.docx"
    r2 = _render(root, FORMAL, src, out2, at=AT2, by="bob")
    assert out2.read_bytes() == data and r2["sha256"] == r1["sha256"]
    assert r2["rendered_at"] == AT2 and r2["rendered_by"] == "human:bob"
    assert r2["out"] != r1["out"] and r2["result_digest"] != r1["result_digest"]
    root2 = _seed(tmp_path, "root2")
    out3 = tmp_path / "third.docx"
    r3 = _render(root2, FORMAL, src, out3)
    assert out3.read_bytes() == data and r3["sha256"] == r1["sha256"]
    assert src.read_bytes() == src_before


# ---------------------------------------------------------------- R02
def test_r02_two_packs_same_content_different_styles_and_bytes(tmp_path: Path) -> None:
    src = tmp_path / "source_rich.docx"
    src.write_bytes(_build_source_zip())
    root = _seed(tmp_path)
    out_f = tmp_path / "formal.docx"
    out_m = tmp_path / "modern.docx"
    rf = _render(root, FORMAL, src, out_f)
    rm = _render(root, MODERN, src, out_m)
    _validate(rf)
    _validate(rm)
    assert rf["content_digest"] == rm["content_digest"] == _examples()["content"]["content_digest"]
    assert (rf["words"], rf["chars"], rf["blocks_count"], rf["headings_count"]) == (
        rm["words"], rm["chars"], rm["blocks_count"], rm["headings_count"])
    assert rf["style_ref"] != rm["style_ref"] and rf["tokens"] != rm["tokens"]
    df, dm = out_f.read_bytes(), out_m.read_bytes()
    assert df != dm and rf["sha256"] != rm["sha256"]
    docf, docm = _parse_docx_strict(df), _parse_docx_strict(dm)
    assert _para_texts(docf) == _para_texts(docm) == [b["text"] for b in _examples()["content"]["blocks"]]
    assert sp._parse_docx(df) == sp._parse_docx(dm)
    assert sp._content_from_blocks(sp._parse_docx(df))["content_digest"] == rf["content_digest"]
    assert sp._content_from_blocks(sp._parse_docx(dm))["content_digest"] == rm["content_digest"]
    _verify_styles_and_core(docf, _pack(FORMAL))
    _verify_styles_and_core(docm, _pack(MODERN))

    fp_f, fp_m = _fingerprint(docf), _fingerprint(docm)
    assert fp_f != fp_m
    assert fp_f["Normal"]["fonts"][0] == "Noto Serif SC" and fp_m["Normal"]["fonts"][0] == "Noto Sans SC"
    assert fp_f["Normal"]["sz"] == 22 and fp_m["Normal"]["sz"] == 20
    assert [fp_f["Heading%d" % i]["sz"] for i in (1, 2, 3)] == [56, 40, 30]
    assert [fp_m["Heading%d" % i]["sz"] for i in (1, 2, 3)] == [48, 34, 26]
    assert fp_f["Normal"]["color"] == "111111" and fp_m["Normal"]["color"] == "1f2933"
    assert fp_f["Heading1"]["color"] == "111111" and fp_m["Heading1"]["color"] == "0b5d4b"
    assert fp_f["Subtitle"]["color"] == "0b5d4b" and fp_m["Subtitle"]["color"] == "d97706"
    assert fp_f["Normal"]["spacing"]["line"] == "384" and fp_m["Normal"]["spacing"]["line"] == "360"
    assert fp_f["Normal"]["spacing"]["after"] == "160" and fp_m["Normal"]["spacing"]["after"] == "100"
    assert fp_f["margins"]["top"] == 1600 and fp_m["margins"]["top"] == 1280
    assert fp_f["margins"]["left"] == 1440 and fp_m["margins"]["left"] == 1280
    assert fp_f["Title"]["rule"] is True and fp_m["Title"]["rule"] is False
    assert fp_f["Title"]["sz"] == 68 and fp_m["Title"]["sz"] == 60
    assert fp_f["Subtitle"]["sz"] == 36 and fp_m["Subtitle"]["sz"] == 30
    assert fp_f["Footer"]["sz"] == 18 and fp_m["Footer"]["sz"] == 16

    # 反向顺序在全新 root 渲染仍字节相同（不依赖顺序/root）
    root2 = _seed(tmp_path, "root2")
    out_m2 = tmp_path / "modern2.docx"
    out_f2 = tmp_path / "formal2.docx"
    _render(root2, MODERN, src, out_m2)
    _render(root2, FORMAL, src, out_f2)
    assert out_m2.read_bytes() == dm and out_f2.read_bytes() == df


# ---------------------------------------------------------------- R03
def test_r03_cli_schema_docs_fixtures_help(tmp_path: Path) -> None:
    files = sorted(p.name for p in SCHEMA_ROOT.glob("*.json"))
    assert files == sorted(SCHEMA_FILES), files
    assert len(files) == 12
    for name in SCHEMA_FILES:
        raw = (SCHEMA_ROOT / name).read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), name
        obj = loads_strict(raw)
        assert obj.get("$schema") == "https://json-schema.org/draft/2020-12/schema", name
        Draft202012Validator.check_schema(obj)

        def _closed(node):
            if isinstance(node, dict):
                if node.get("type") == "object" and "properties" in node:
                    assert "additionalProperties" in node, name
                for v in node.values():
                    _closed(v)
            elif isinstance(node, list):
                for v in node:
                    _closed(v)

        _closed(obj)
    schema_obj = loads_strict((SCHEMA_ROOT / SCHEMA_FILE).read_bytes())
    assert schema_obj["additionalProperties"] is False
    assert schema_obj["properties"]["schema"]["const"] == "nf-style-pack-render-docx/1"
    _invalid({"schema": "nf-style-pack-render-docx/1"})
    good = {
        "schema": "nf-style-pack-render-docx/1", "action": "render-docx",
        "style_ref": {"id": FORMAL, "version": "1.0.0", "pack_digest": "0" * 64},
        "tokens": _pack(FORMAL)["tokens"], "doc_source": "docs/a.docx", "source_sha256": "0" * 64,
        "source_bytes": 1, "source_modified": False, "content_digest": "0" * 64, "content_preserved": True,
        "title": "", "words": 0, "chars": 0, "blocks_count": 1, "headings_count": 0,
        "out": "x.docx", "bytes": 1, "sha256": "0" * 64, "docx_parts": list(sp.DOCX_PARTS),
        "zip_timestamp": "1980-01-01T00:00:00Z", "rendered_at": AT, "rendered_by": "human:alice",
        "result_digest": "0" * 64,
    }
    assert _validator().is_valid(good)
    bad = copy.deepcopy(good)
    bad["extra"] = 1
    _invalid(bad)
    for key in ("out", "style_ref", "tokens", "sha256", "content_preserved"):
        bad = copy.deepcopy(good)
        bad.pop(key)
        _invalid(bad)
    bad = copy.deepcopy(good)
    bad["docx_parts"] = list(reversed(sp.DOCX_PARTS))
    _invalid(bad)

    # fixtures：严格 LF/BOM + pins 与真实渲染一致
    assert sorted(p.name for p in RFX.iterdir()) == ["examples.json", "source_rich.document.xml", "source_rich.numbering.xml"]
    for p in sorted(RFX.rglob("*")):
        if p.is_file():
            raw = p.read_bytes()
            assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), p.name
            raw.decode("utf-8")
            if p.suffix == ".json":
                loads_strict(raw)
    ex = _examples()
    assert ex["schema"] == "nf-style-pack-render-examples/1"
    pins = {p.name: {"bytes": p.stat().st_size, "sha256": sha256_hex(p.read_bytes())}
            for p in (RFX / "source_rich.document.xml", RFX / "source_rich.numbering.xml")}
    assert ex["pins"] == pins
    assert sorted(ex["pins"]) == ["source_rich.document.xml", "source_rich.numbering.xml"]
    src_bytes = _build_source_zip()
    assert len(src_bytes) == ex["zip_build"]["bytes"] and sha256_hex(src_bytes) == ex["zip_build"]["sha256"]
    src = tmp_path / "source_rich.docx"
    src.write_bytes(src_bytes)
    root = _seed(tmp_path)
    for style in (FORMAL, MODERN):
        out = tmp_path / ("fixture-" + style + ".docx")
        r = _render(root, style, src, out, at=ex["render"]["rendered_at"], by="alice")
        assert r["rendered_by"] == ex["render"]["rendered_by"] == "human:alice"
        pin = ex["render"]["styles"][style]
        assert r["bytes"] == pin["bytes"] == len(out.read_bytes()), style
        assert r["sha256"] == pin["sha256"] == sha256_hex(out.read_bytes()), style
    for style in (FORMAL, MODERN):
        assert ex["render"]["styles"][style]["bytes"] > 3000
    assert ex["render"]["styles"][FORMAL]["sha256"] != ex["render"]["styles"][MODERN]["sha256"]

    # docs §145 / plan §10.2
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert doc.count("## 145.") == 1
    s145 = doc.split("## 145.", 1)[1].split("## 146.", 1)[0]
    for word in ("render-docx STYLE --doc DOC.docx --out FILE", "nf-style-pack-render-docx/1", "12 份 closed schema",
                 "NF-SPK-004", "NF-SPK-005", "word/styles.xml", "sectPr", "pgMar", "lineRule",
                 "test_v7_83_docx_render_e2e", "app/fixtures/style_pack_render", "10.2", "不生成 PDF"):
        assert word in s145, word
    assert "list|show|preview|apply|diff|export|import|verify|render-docx" in s145
    assert "不生成真实 Word/PDF 二进制排版" not in s145
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "### 10.2" in plan and "render-docx" in plan and "test_v7_83_docx_render_e2e" in plan
    assert "NF-SPK-004" in plan and "source_rich.document.xml" in plan

    # CLI help / parser / JSON / human
    parser = nf_cli.build_parser()
    sub = next(a for a in parser._actions if isinstance(a, __import__("argparse")._SubParsersAction))
    stp = sub.choices["style-pack"]
    stsub = next(a for a in stp._actions if isinstance(a, __import__("argparse")._SubParsersAction))
    assert "render-docx" in stsub.choices and len(stsub.choices) == 9
    h = run_cli("style-pack", "render-docx", "--help")
    assert h.returncode == 0
    for word in ("--doc", "--out", "--at", "--by", "--expect-digest", "render-docx", "OOXML"):
        assert word in h.stdout, word
    hp = run_cli("style-pack", "--help")
    assert hp.returncode == 0 and "render-docx" in hp.stdout
    out_cli = tmp_path / "cli-out.docx"
    proc = run_cli("--json", "style-pack", "render-docx", FORMAL, "--doc", str(src), "--out", str(out_cli),
                   "--root", str(root), "--at", AT, "--by", "human:alice")
    env = proc.envelope()
    assert env["ok"] is True and env["exit"] == 0 and env["error"] is None
    res = env["result"]
    _validate(res)
    assert res["rendered_at"] == AT and res["rendered_by"] == "human:alice"
    assert res["out"] == out_cli.resolve().as_posix()
    assert res["sha256"] == ex["render"]["styles"][FORMAL]["sha256"]
    assert out_cli.read_bytes()[:4] == b"PK\x03\x04"
    assert _parse_docx_strict(out_cli.read_bytes())["names"] == list(sp.DOCX_PARTS)
    out_h = tmp_path / "cli-human.docx"
    hp2 = run_cli("style-pack", "render-docx", MODERN, "--doc", str(src), "--out", str(out_h),
                  "--root", str(root), "--at", AT2, "--by", "bob")
    assert hp2.returncode == 0, (hp2.stdout, hp2.stderr)
    for word in ("style-pack render-docx:", "preserved=true", "source_modified=false", "word/styles.xml",
                 "rendered_at=" + AT2, "rendered_by=human:bob", "result_digest:", "sha256="):
        assert word in hp2.stdout, word
    assert _parse_docx_strict(out_h.read_bytes())["names"] == list(sp.DOCX_PARTS)

    names = [n.name for n in ast.parse(TEST_FILE.read_bytes()).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert names == EXPECTED_TESTS and len(names) == 6


# ---------------------------------------------------------------- R04
def test_r04_errors_tamper_stale_conflict_no_overwrite_zero_write(tmp_path: Path) -> None:
    root = _seed(tmp_path)
    src = tmp_path / "source.docx"
    src.write_bytes(_build_source_zip())
    src_before = src.read_bytes()
    out = tmp_path / "outdir" / "result.docx"
    tree_before = _tree(root)

    # 缺样式 / 坏 style id / 缺源 / 非 docx / 坏参数：零写（父目录都不建）
    _expect(lambda: _render(root, "sty_ghost", src, out), "NF-SPK-002", "missing style")
    _expect(lambda: _render(root, "Bad Id", src, out), "NF-SPK-001", "bad style")
    _expect(lambda: _render(root, FORMAL, tmp_path / "nope.docx", out), "NF-SPK-002", "missing doc")
    _expect(lambda: _render(root, FORMAL, tmp_path, out), "NF-SPK-001", "dir doc")
    for at in ("2026-12-20 04:00:00", "yesterday", "2026-12-20T04:00:00+08:00"):
        _expect(lambda at=at: _render(root, FORMAL, src, out, at=at), "NF-SPK-001", "bad at")
    for by in ("ai:bot", "human:", "bob smith", "gpt-4"):
        _expect(lambda by=by: _render(root, FORMAL, src, out, by=by), "NF-SPK-001", "bad by")
    _expect(lambda: _render(root, FORMAL, src, out, expect_digest="xyz"), "NF-SPK-001", "bad expect hex")
    _expect(lambda: _render(root, FORMAL, src, out, expect_digest="0" * 64), "NF-SPK-004", "stale expect")
    assert not out.parent.exists() and not out.exists()
    assert _tree(root) == tree_before and src.read_bytes() == src_before

    # 坏源矩阵：001 零写
    bad = tmp_path / "bad"
    bad.mkdir()
    cases = {
        "empty.docx": b"",
        "notzip.docx": b"not a zip",
        "nodoc.docx": None,
        "badxml.docx": None,
        "emptybody.docx": None,
        "note.md": b"# title\n\nbody\n",
    }
    with zipfile.ZipFile(bad / "nodoc.docx", "w") as zf:
        zf.writestr("other.txt", b"x")
    with zipfile.ZipFile(bad / "badxml.docx", "w") as zf:
        zf.writestr("word/document.xml", b"<w:document><broken")
    with zipfile.ZipFile(bad / "emptybody.docx", "w") as zf:
        zf.writestr("word/document.xml", b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body></w:body></w:document>')
    for name, data in cases.items():
        p = bad / name
        if data is not None:
            p.write_bytes(data)
        _expect(lambda p=p: _render(root, FORMAL, p, tmp_path / ("bad-out-" + p.name)), "NF-SPK-001", name)
        assert not (tmp_path / ("bad-out-" + p.name)).exists()
    # 无 word/document.xml 的 zip 与空 zip
    with zipfile.ZipFile(bad / "emptyzip.docx", "w") as zf:
        pass  # empty archive
    _expect(lambda: _render(root, FORMAL, bad / "emptyzip.docx", tmp_path / "bad-out-emptyzip.docx"), "NF-SPK-001")

    # 正常渲染一次，然后覆盖/冲突/参数失败零写
    r1 = _render(root, FORMAL, src, out, expect_digest=_pack(FORMAL)["pack_digest"])
    _validate(r1)
    data = out.read_bytes()
    assert r1["sha256"] == sha256_hex(data)
    _expect(lambda: _render(root, FORMAL, src, out), "NF-SPK-005", "no overwrite same")
    assert out.read_bytes() == data
    _expect(lambda: _render(root, MODERN, src, out), "NF-SPK-005", "no overwrite other style")
    assert out.read_bytes() == data
    _expect(lambda: _render(root, FORMAL, src, out, expect_digest="0" * 64), "NF-SPK-004", "stale before conflict")
    assert out.read_bytes() == data
    _expect(lambda: _render(root, FORMAL, src, tmp_path / "outdir"), "NF-SPK-001", "out is dir")
    _expect(lambda: _render(root, FORMAL, src, src), "NF-SPK-005", "out is source")
    assert src.read_bytes() == src_before
    blocker = tmp_path / "blocker"
    blocker.write_bytes(b"x")
    _expect(lambda: _render(root, FORMAL, src, blocker / "x.docx"), "NF-SPK-001", "parent is file")
    assert blocker.read_bytes() == b"x" and not (blocker / "x.docx").exists()
    assert sorted(p.name for p in out.parent.iterdir()) == ["result.docx"]

    # 符号链接（若平台允许）：悬空链接也不能被覆盖写穿
    link = tmp_path / "dangling.docx"
    symlink_ok = False
    try:
        os.symlink(str(tmp_path / "target-not-there.docx"), str(link))
        symlink_ok = True
    except (OSError, NotImplementedError):
        symlink_ok = False
    if symlink_ok:
        _expect(lambda: _render(root, FORMAL, src, link), "NF-SPK-005", "dangling symlink")
        assert link.is_symlink() and not (tmp_path / "target-not-there.docx").exists()

    # 篡改样式包（tokens 改了但未重签）→ 003；已有 out 不被覆盖、源不被改、零写
    pformal = root / "style-packs" / (FORMAL + ".json")
    original_pack = pformal.read_bytes()
    tampered = _pack(FORMAL)
    tampered["tokens"]["font_size_pt"] = 12
    pformal.write_bytes(_pack_bytes(tampered))
    tree_tamper = _tree(root)
    exc = _expect(lambda: _render(root, FORMAL, src, out, expect_digest=_pack(FORMAL)["pack_digest"]), "NF-SPK-003", "tampered pack")
    assert "invalid" in exc.message or "无效" in exc.message or "篡改" in exc.message
    assert out.read_bytes() == data and src.read_bytes() == src_before
    assert _tree(root) == tree_tamper
    _expect(lambda: _render(root, FORMAL, src, tmp_path / "tampered-new.docx"), "NF-SPK-003", "tampered pack no out")
    assert not (tmp_path / "tampered-new.docx").exists()
    # 非 canonical（追加空格）同样 003
    pformal.write_bytes(original_pack + b" ")
    _expect(lambda: _render(root, FORMAL, src, tmp_path / "noncanon.docx"), "NF-SPK-003", "noncanonical")
    assert not (tmp_path / "noncanon.docx").exists()
    pformal.write_bytes(original_pack)

    # render 从未写 store/state，apply 仍兼容并写状态；之后 verify current
    assert not (root / "style-pack-state").exists()
    ap = sp.apply(root, src, FORMAL, at=AT, by="alice")
    assert ap["doc_format"] == "docx" and ap["content_preserved"] is True
    assert ap["content_digest"] == r1["content_digest"]
    v = sp.verify(root)
    assert v["state"] == "current" and v["counts"]["valid_docs"] == 1
    assert src.read_bytes() == src_before
    # 失败/成功全程 out 仍只有原字节
    assert out.read_bytes() == data


# ---------------------------------------------------------------- R05
def test_r05_multiform_generated_docx_and_edge_text_render_without_loss(tmp_path: Path) -> None:
    blocks = [
        {"kind": "title", "text": "V7-41 生成源 · 标题"},
        {"kind": "paragraph", "text": "副标题：多形导出文档", "style": "Subtitle"},
        {"kind": "heading", "level": 1, "text": "第一章 & <转义> \"引号\" '撇号'"},
        {"kind": "paragraph", "text": "正文包含 emoji 🚀 与中文标点：，。！？"},
        {"kind": "heading", "level": 2, "text": "第二章 列表"},
        {"kind": "list", "ordered": False, "items": ["要点 A & B", "要点 <C>"]},
        {"kind": "heading", "level": 3, "text": "第三章 有序"},
        {"kind": "list", "ordered": True, "items": ["第一步：准备", "第二步：发布"]},
        {"kind": "paragraph", "text": "最后一段。"},
    ]
    mf_bytes = mfx.render_docx_blocks(blocks)
    src = tmp_path / "v741_generated.docx"
    src.write_bytes(mf_bytes)
    src_before = src.read_bytes()
    root = _seed(tmp_path)
    ap = sp.apply(root, src, FORMAL, at=AT, by="alice")
    # mfx 生成的 Title/Subtitle 仍进入内容（旧口径把非 Heading 视为 paragraph），文本不丢
    expected_texts = []
    for b in blocks:
        if b["kind"] == "list":
            expected_texts.extend(b["items"])
        else:
            expected_texts.append(b["text"])
    assert ap["blocks_count"] == len(expected_texts)
    assert ap["headings_count"] == 3
    assert [b["text"] for b in ap["docx_projection"]["paragraphs"]] == expected_texts
    out = tmp_path / "v741_styled.docx"
    r = _render(root, MODERN, src, out)
    _validate(r)
    assert r["content_digest"] == ap["content_digest"] and r["source_modified"] is False
    assert src.read_bytes() == src_before
    doc = _parse_docx_strict(out.read_bytes())
    rows = _paragraph_rows(doc)
    assert [x[1] for x in rows] == expected_texts
    assert rows[0][0] == "Title" and rows[1][0] == "Subtitle"
    assert rows[2][0] == "Heading1" and rows[4][0] == "Heading2" and rows[7][0] == "Heading3"
    # mfx 的 bullet 列表 numId=1 / ordered numId=2 → 保持 bullet/ordered 分类
    assert [rows[i][0] for i in (5, 6, 8, 9)] == ["ListParagraph"] * 4
    assert [rows[i][2] for i in (5, 6, 8, 9)] == [1, 1, 2, 2]
    assert rows[10][0] == "Normal" and rows[10][1] == "最后一段。"
    # 回读内容口径一致且特殊字符逐字保留
    assert sp._parse_docx(out.read_bytes()) == sp._parse_docx(src.read_bytes())
    all_text = "".join(x[1] for x in rows)
    for needle in ("& <转义>", "🚀", "要点 A & B", "要点 <C>", "第一步：准备"):
        assert needle in all_text, needle
    _verify_styles_and_core(doc, _pack(MODERN), "V7-41 生成源 · 标题")

    # 源 docx 字节再验证未被改动；再渲染同样式到另一个 root 字节相同
    root2 = _seed(tmp_path, "root2")
    out2 = tmp_path / "v741_styled_2.docx"
    r2 = _render(root2, MODERN, src, out2)
    assert out2.read_bytes() == out.read_bytes() and r2["sha256"] == r["sha256"]
    assert src.read_bytes() == src_before


# ---------------------------------------------------------------- R06
def test_r06_performance_hygiene_and_regression_inventory(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    ex = _examples()
    src = tmp_path / "source_rich.docx"
    src.write_bytes(_build_source_zip())
    root = _seed(tmp_path)
    t0 = time.perf_counter()
    for i in range(12):
        style = FORMAL if i % 2 == 0 else MODERN
        out = tmp_path / ("perf-%02d.docx" % i)
        r = _render(root, style, src, out, at=AT, by="alice")
        assert r["sha256"] == ex["render"]["styles"][style]["sha256"]
        assert r["content_digest"] == ex["content"]["content_digest"]
        assert out.read_bytes()[:2] == b"PK"
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_83_docx_render_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert len(list(tmp_path.glob("perf-*.docx"))) == 12
    assert not list(tmp_path.glob(".nf-style-pack-*")), "不应残留临时文件"

    # 旧 14 道测试仍在（只同步了 schema/子命令清单，不改数量）
    old_tree = ast.parse(OLD_TEST.read_bytes())
    old_names = [n.name for n in old_tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(old_names) == 14 and old_names[0] == "test_t01_schemas_errorcodes_cli_docs_pure_python_exactly_14"
    assert 'SCHEMA_FILES' in OLD_TEST.read_text(encoding="utf-8")
    # 旧测试已包含新 schema 与 render-docx 子命令
    old_src = OLD_TEST.read_text(encoding="utf-8")
    assert "nf-style-pack-render-docx.schema.json" in old_src
    assert '"render-docx"' in old_src
    new_names = [n.name for n in ast.parse(TEST_FILE.read_bytes()).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert new_names == EXPECTED_TESTS and len(new_names) == 6

    # 文本卫生：新写/修改文本均 UTF-8 无 BOM + LF，JSON 严格可解析
    text_files = [MODULE, CMD_MODULE, TEST_FILE, OLD_TEST, CLI_DOC, PLAN_DOC,
                  REPO / "app" / "schema" / "style_pack" / SCHEMA_FILE]
    text_files += sorted(SCHEMA_ROOT.glob("*.json"))
    text_files += sorted(p for p in RFX.rglob("*") if p.is_file())
    for p in text_files:
        data = p.read_bytes()
        assert not data.startswith(BOM), p
        assert b"\r" not in data, p
        data.decode("utf-8")
        if p.suffix in (".py", ".md", ".json", ".xml"):
            assert data.endswith(NL), p
    for p in sorted(SCHEMA_ROOT.glob("*.json")) + sorted(RFX.glob("*.json")):
        loads_strict(p.read_bytes())
    # 新夹具目录无临时/字节垃圾；旧夹具目录未被 render 改动
    assert not [p.name for p in RFX.rglob("*") if ".tmp-" in p.name or p.suffix == ".docx"]
    assert not [p.name for p in SCHEMA_ROOT.iterdir() if ".tmp-" in p.name]
    old_fx_names = sorted(p.relative_to(FX).as_posix() for p in FX.rglob("*") if p.is_file())
    assert old_fx_names == ["docs/doc_release_notes.document.xml", "docs/doc_release_notes.html",
                            "docs/doc_release_notes.md", "examples.json", "packs/sty_formal_paper.json",
                            "packs/sty_modern_brief.json"]
    assert "V7-83" in PLAN_DOC.read_text(encoding="utf-8")
    print("render-docx perf 12 renders: %.3fs" % elapsed)
    perf_gate.enforce(perf_results)
