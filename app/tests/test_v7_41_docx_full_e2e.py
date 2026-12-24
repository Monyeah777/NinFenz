"""V7-41 DOCX 完整度 e2e（task-202，5 道）。

T01 真实嵌入 TrueType（fontTable.xml/fonts/font1.odttf GUID XOR 混淆/embedRegular/rels/ContentTypes/
    settings embedTrueTypeFonts/styles font 映射；解混淆回原 TTF；style tokens 下字体映射）；
T02 批注线程回复/已解决（commentsExtended paraIdParent/done + commentsIds 耦合）；
T03 修订跟踪 w:ins/w:del（作者/日期/文字范围 + settings trackRevisions）；
T04 内部书签/内部超链接 anchor；
T05 文档/schema/help/hygiene + 旧 fixtures 字节不变。
"""
from __future__ import annotations

import copy
import io
import json
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from jsonschema import Draft202012Validator
from lxml import etree as LET

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import multiform_export as mfx  # noqa: E402
from nf_app.canonical import digest, sha256_hex  # noqa: E402

FX = REPO / "app" / "fixtures" / "multiform_export"
SCHEMA_ROOT = SCHEMA_DIR / "multiform_export"
SOURCE = FX / "source.json"
STYLE_PACK = REPO / "app" / "fixtures" / "style_pack" / "packs" / "sty_formal_paper.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-41_ONE_SHOT_MULTIFORM_EXPORT_TOP_BENCHMARK.md"
EXAMPLES = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
FONT_CANDIDATES = [Path(r"C:\Windows\Fonts\simhei.ttf"), Path(r"C:\Windows\Fonts\msyh.ttc"),
                   Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")]
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"
W15 = "{http://schemas.microsoft.com/office/word/2012/wordml}"
W16 = "{http://schemas.microsoft.com/office/word/2016/wordml/cid}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
SCHEMA_FOR = {
    "manifest": "nf-multiform-export.schema.json",
    "request": "nf-multiform-export-request.schema.json",
    "run-result": "nf-multiform-export-run-result.schema.json",
    "verify": "nf-multiform-export-verify.schema.json",
}


def _tokens() -> dict:
    return json.loads(STYLE_PACK.read_text(encoding="utf-8"))["tokens"]


def _font_path() -> Path:
    for p in FONT_CANDIDATES:
        if p.is_file() and p.read_bytes()[:4] in (b"\x00\x01\x00\x00", b"true"):
            return p
    pytest.skip("no usable TrueType .ttf font on this host")


def _docx(data: bytes) -> dict:
    zf = zipfile.ZipFile(io.BytesIO(data))
    with zf:
        assert zf.testzip() is None
        names = zf.namelist()
        infos = {i.filename: i for i in zf.infolist()}
        parts = {n: zf.read(n) for n in names}
    assert len(names) == len(set(names))
    for info in infos.values():
        assert info.date_time == (1980, 1, 1, 0, 0, 0)
        assert info.create_system == 0
    xml = {}
    for n, raw in parts.items():
        if n.endswith((".xml", ".rels")):
            assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw, n
            raw.decode("utf-8")
            xml[n] = LET.fromstring(raw)
            ET.fromstring(raw)
    return {"names": names, "parts": parts, "xml": xml}


def _rels(doc: dict, part: str = "word/_rels/document.xml.rels") -> dict[str, dict]:
    out = {}
    root = doc["xml"][part]
    assert root.tag == REL + "Relationships"
    for r in root.findall(REL + "Relationship"):
        rid = r.get("Id")
        assert rid not in out
        out[rid] = {"type": r.get("Type"), "target": r.get("Target"), "mode": r.get("TargetMode")}
    return out


def _deobfuscate(obf: bytes, guid: str) -> bytes:
    key = bytes.fromhex(guid.strip("{}").replace("-", ""))[::-1]
    out = bytearray(obf)
    for i in range(32):
        out[i] ^= key[i % 16]
    return bytes(out)


# --------------------------------------------------------------------------- T01
def test_t01_embed_truetype_font_fonttable_odttf_and_style_mapping():
    font = _font_path()
    orig = font.read_bytes()
    blocks = [
        {"kind": "title", "text": "嵌入字体验证"},
        {"kind": "heading", "level": 1, "text": "第一章"},
        {"kind": "paragraph", "text": "中文正文必须映射到嵌入字体。"},
    ]
    data = mfx.render_docx_blocks(blocks, embed_font=str(font))
    assert data == mfx.render_docx_blocks(copy.deepcopy(blocks), embed_font=str(font))
    doc = _docx(data)
    for n in ("word/settings.xml", "word/fontTable.xml", "word/_rels/fontTable.xml.rels", "word/fonts/font1.odttf"):
        assert n in doc["names"], n
    assert doc["parts"]["word/fonts/font1.odttf"] != orig
    assert doc["parts"]["word/fonts/font1.odttf"][:32] != orig[:32]

    ft = doc["xml"]["word/fontTable.xml"]
    assert ft.tag == W + "fonts"
    font_el = ft.find(W + "font")
    assert font_el is not None
    name = font_el.get(W + "name")
    assert name in ("SimHei", font.stem, "DejaVuSans")
    er = font_el.find(W + "embedRegular")
    assert er is not None
    guid = er.get(W + "fontKey")
    assert guid and guid.startswith("{") and guid.endswith("}") and len(guid) == 38
    assert guid.count("-") == 4
    rid = er.get(R + "id")
    assert rid == "rId1"
    assert _deobfuscate(doc["parts"]["word/fonts/font1.odttf"], guid) == orig
    assert _deobfuscate(doc["parts"]["word/fonts/font1.odttf"], guid)[:4] == b"\x00\x01\x00\x00"

    frels = _rels(doc, "word/_rels/fontTable.xml.rels")
    assert frels[rid]["type"] == "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"
    assert frels[rid]["target"] == "fonts/font1.odttf"
    drels = _rels(doc)
    by_type = {v["type"]: v["target"] for v in drels.values()}
    assert by_type["http://schemas.openxmlformats.org/officeDocument/2006/relationships/fontTable"] == "fontTable.xml"
    assert by_type["http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings"] == "settings.xml"

    ct = doc["xml"]["[Content_Types].xml"]
    defaults = {d.get("Extension"): d.get("ContentType") for d in ct.findall(CT + "Default")}
    assert "odttf" in defaults and "obfuscatedFont" in defaults["odttf"]
    overrides = {o.get("PartName"): o.get("ContentType") for o in ct.findall(CT + "Override")}
    assert overrides["/word/fontTable.xml"].endswith("wordprocessingml.fontTable+xml")
    assert overrides["/word/settings.xml"].endswith("wordprocessingml.settings+xml")

    settings = doc["parts"]["word/settings.xml"].decode("utf-8")
    assert "<w:embedTrueTypeFonts/>" in settings
    styles = doc["parts"]["word/styles.xml"].decode("utf-8")
    assert f'w:ascii="{name}"' in styles and f'w:eastAsia="{name}"' in styles and f'w:hAnsi="{name}"' in styles
    assert 'w:ascii="Calibri"' not in styles and 'w:eastAsia="Microsoft YaHei"' not in styles

    # 块形式与参数形式一致（embed_font 块放最前）
    via_block = mfx.render_docx_blocks([{"kind": "embed_font", "path": str(font)}] + blocks)
    assert via_block == data
    # 也可以传 dict / data_hex
    via_dict = mfx.render_docx_blocks(blocks, embed_font={"data": orig, "name": "SimHei" if name == "SimHei" else "NFEmbeddedFont"})
    assert "word/fonts/font1.odttf" in _docx(via_dict)["names"]

    # style tokens 下字体名映射到嵌入字体，颜色/字号仍来自 tokens，正文不变
    styled = mfx.render_docx_blocks(blocks, style=_tokens(), embed_font=str(font))
    sdoc = _docx(styled)
    sstyles = sdoc["parts"]["word/styles.xml"].decode("utf-8")
    assert f'w:eastAsia="{name}"' in sstyles and "Noto Serif SC" not in sstyles
    assert "0b5d4b" in sstyles and "111111" in sstyles
    def texts(d):
        return ["".join(t.text or "" for t in p.iter(W + "t"))
                for p in d["xml"]["word/document.xml"].find(W + "body").findall(W + "p")]
    assert texts(sdoc) == texts(doc)
    assert sha256_hex(mfx.render_bytes(mfx.project(json.loads(SOURCE.read_text(encoding="utf-8")), "long"), "docx")) \
        == EXAMPLES["docx"]["outputs"][0]["sha256"]


# --------------------------------------------------------------------------- T02
def test_t02_comment_thread_replies_resolved_and_comments_ids():
    blocks = [
        {"kind": "title", "text": "批注线程"},
        {"kind": "comment", "anchor": "根批注文字", "text": "根批注", "author": "甲", "initials": "A", "resolved": True},
        {"kind": "comment", "reply_to": 0, "text": "第一层回复", "author": "乙", "initials": "B"},
        {"kind": "comment_reply", "parent": 1, "text": "第二层回复", "author": "丙", "initials": "C", "resolved": False},
        {"kind": "comment", "parent_id": 0, "anchor": "根批注文字", "text": "同根另一回复"},
        {"kind": "paragraph", "text": "结束"},
    ]
    data = mfx.render_docx_blocks(blocks)
    assert data == mfx.render_docx_blocks(copy.deepcopy(blocks))
    doc = _docx(data)
    croot = doc["xml"]["word/comments.xml"]
    cs = croot.findall(W + "comment")
    assert [c.get(W + "id") for c in cs] == ["0", "1", "2", "3"]
    assert [c.get(W + "author") for c in cs] == ["甲", "乙", "丙", "NF multiform-export"]
    assert [c.get(W + "initials") for c in cs] == ["A", "B", "C", "NF"]
    texts = ["".join(t.text or "" for t in c.iter(W + "t")) for c in cs]
    assert texts == ["根批注", "第一层回复", "第二层回复", "同根另一回复"]
    para_ids = [p.get(W14 + "paraId") for c in cs for p in c.findall(W + "p")]
    assert para_ids == ["00000001", "00000002", "00000003", "00000004"]

    ext = doc["xml"]["word/commentsExtended.xml"]
    ex = ext.findall(W15 + "commentEx")
    assert [e.get(W15 + "paraId") for e in ex] == para_ids
    assert [e.get(W15 + "paraIdParent") for e in ex] == [None, "00000001", "00000002", "00000001"]
    assert [e.get(W15 + "done") for e in ex] == ["1", "0", "0", "0"]

    ids = doc["xml"]["word/commentsIds.xml"]
    ci = ids.findall(W16 + "commentId")
    assert [e.get(W16 + "paraId") for e in ci] == para_ids
    assert [e.get(W16 + "durableId") for e in ci] == ["00000001", "00000002", "00000003", "00000004"]

    droot = doc["xml"]["word/document.xml"]
    assert [x.get(W + "id") for x in droot.iter(W + "commentRangeStart")] == ["0", "1", "2", "3"]
    assert [x.get(W + "id") for x in droot.iter(W + "commentRangeEnd")] == ["0", "1", "2", "3"]
    assert [x.get(W + "id") for x in droot.iter(W + "commentReference")] == ["0", "1", "2", "3"]
    # 回复无 anchor 时为零长度范围：只有 commentRangeStart/End 无 anchor 文字
    reply_paras = ["".join(t.text or "" for t in p.iter(W + "t"))
                   for p in droot.find(W + "body").findall(W + "p")]
    assert reply_paras == ["批注线程", "根批注文字", "", "", "根批注文字", "结束"]

    for bad in (
        [{"kind": "comment", "text": "缺 anchor"}],
        [{"kind": "comment", "anchor": "a", "text": "x", "reply_to": 0}],
        [{"kind": "comment_reply", "text": "x"}],
        [{"kind": "comment", "anchor": "a", "text": "x", "resolved": "yes"}],
    ):
        with pytest.raises(ValueError):
            mfx.render_docx_blocks(bad)


# --------------------------------------------------------------------------- T03
def test_t03_track_changes_insert_delete_author_date_and_text():
    author = "审阅者 <A&B>"
    blocks = [
        {"kind": "title", "text": "修订跟踪"},
        {"kind": "paragraph", "text": "普通段落"},
        {"kind": "insert", "text": "新增文字 & <x>", "author": author, "date": "2026-12-21T10:00:00Z"},
        {"kind": "delete", "text": "删除文字\n第二行", "author": "乙", "date": "2026-12-21T10:01:00Z"},
        {"kind": "revision", "op": "ins", "text": "通用 revision ins"},
        {"kind": "tracked_delete", "text": "别名删除"},
        {"kind": "paragraph", "text": "结束"},
    ]
    data = mfx.render_docx_blocks(blocks)
    assert data == mfx.render_docx_blocks(copy.deepcopy(blocks))
    doc = _docx(data)
    root = doc["xml"]["word/document.xml"]
    ins = root.findall(".//" + W + "ins")
    dels = root.findall(".//" + W + "del")
    assert len(ins) == 2 and len(dels) == 2
    assert sorted(e.get(W + "id") for e in ins + dels) == ["1", "2", "3", "4"]
    assert all(e.get(W + "author") for e in ins + dels)
    assert ins[0].get(W + "author") == author and ins[0].get(W + "date") == "2026-12-21T10:00:00Z"
    assert ins[1].get(W + "author") == "NF multiform-export" and ins[1].get(W + "date") == "1980-01-01T00:00:00Z"
    assert ins[0].find(W + "r/" + W + "t").text == "新增文字 & <x>"
    assert "".join(t.text or "" for t in ins[0].iter(W + "t")) == "新增文字 & <x>"
    del_texts = [t.text or "" for r in dels[0].iter(W + "r") for t in r.findall(W + "delText")]
    # 删除块用 w:delText（不是 w:t），换行用 w:br
    assert "删除文字" in "".join(del_texts) and "第二行" in "".join(del_texts)
    assert dels[0].findall(".//" + W + "t") == []
    assert len(list(dels[0].iter(W + "br"))) == 1
    assert dels[0].get(W + "author") == "乙" and dels[0].get(W + "date") == "2026-12-21T10:01:00Z"
    assert "".join(t.text or "" for t in dels[1].iter(W + "delText")) == "别名删除"
    # 正文段落里没有把删除文字当作 w:t 混入
    texts = ["".join(t.text or "" for t in p.iter(W + "t")) for p in root.find(W + "body").findall(W + "p")]
    assert "普通段落" in texts and "结束" in texts
    assert "新增文字 & <x>" in texts
    assert "删除文字第二行" not in texts
    settings = doc["parts"]["word/settings.xml"].decode("utf-8")
    assert "<w:trackRevisions/>" in settings and "<w:embedTrueTypeFonts/>" not in settings
    drels = _rels(doc)
    assert any(v["type"].endswith("/settings") for v in drels.values())
    # 无修订/无字体时既有 DOCX 字节不变（无 settings 部件）
    plain = mfx.render_docx_blocks([{"kind": "title", "text": "T"}, {"kind": "paragraph", "text": "P"}])
    assert "word/settings.xml" not in _docx(plain)["names"]

    for bad in (
        [{"kind": "revision", "op": "move", "text": "x"}],
        [{"kind": "insert", "text": ""}],
        [{"kind": "insert", "text": "x", "author": "  "}],
        [{"kind": "insert", "text": "x", "date": "not-a-date"}],
    ):
        with pytest.raises(ValueError):
            mfx.render_docx_blocks(bad)


# --------------------------------------------------------------------------- T04
def test_t04_internal_bookmark_and_anchor_hyperlink():
    blocks = [
        {"kind": "title", "text": "内部书签"},
        {"kind": "bookmark", "name": "sec_intro", "text": "锚点文字"},
        {"kind": "hyperlink", "text": "跳到锚点", "anchor": "sec_intro"},
        {"kind": "paragraph", "text": "结束"},
    ]
    data = mfx.render_docx_blocks(blocks)
    assert data == mfx.render_docx_blocks(copy.deepcopy(blocks))
    doc = _docx(data)
    root = doc["xml"]["word/document.xml"]
    bs = root.findall(".//" + W + "bookmarkStart")
    be = root.findall(".//" + W + "bookmarkEnd")
    assert len(bs) == 1 and bs[0].get(W + "name") == "sec_intro" and bs[0].get(W + "id") == "1"
    assert len(be) == 1 and be[0].get(W + "id") == "1"
    hl = root.findall(".//" + W + "hyperlink")
    assert len(hl) == 1 and hl[0].get(W + "anchor") == "sec_intro"
    assert hl[0].get(R + "id") is None
    assert "".join(t.text or "" for t in hl[0].iter(W + "t")) == "跳到锚点"
    assert not any(v["type"].endswith("/hyperlink") for v in _rels(doc).values())
    for bad in (
        [{"kind": "bookmark", "name": "1bad", "text": "x"}],
        [{"kind": "bookmark", "name": "ok", "text": "x"}, {"kind": "bookmark", "name": "ok", "text": "y"}],
        [{"kind": "hyperlink", "text": "x", "anchor": "missing"}],
        [{"kind": "hyperlink", "text": "x", "url": "https://example.invalid", "anchor": "ok"}],
        [{"kind": "bookmark", "name": "ok", "text": ""}],
    ):
        with pytest.raises(ValueError):
            mfx.render_docx_blocks(bad)


# --------------------------------------------------------------------------- T05
def test_t05_full_schema_docs_plan_hygiene_and_old_bytes_stable():
    schema = json.loads((SCHEMA_ROOT / "nf-multiform-export.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 8
    ex = EXAMPLES["docx"]
    src = json.loads(SOURCE.read_text(encoding="utf-8"))
    for form, o in zip(("long", "card", "qa"), ex["outputs"]):
        data = mfx.render_bytes(mfx.project(src, form), "docx")
        assert sha256_hex(data) == o["sha256"] and len(data) == o["bytes"]
        assert digest(mfx.project(src, form)) == o["output_digest"]
    assert "word/settings.xml" not in _docx(mfx.render_bytes(mfx.project(src, "long"), "docx"))["names"]
    assert "word/fontTable.xml" not in _docx(mfx.render_bytes(mfx.project(src, "long"), "docx"))["names"]

    doc = CLI_DOC.read_text(encoding="utf-8")
    assert doc.count("## 103.") == 1
    s103 = doc.split("## 103.", 1)[1].split("## 104.", 1)[0]
    for word in ["fontTable.xml", "odttf", "fontKey", "embedRegular", "embedTrueTypeFonts",
                 "w:fontKey", "obfuscatedFont", "paraIdParent", "reply_to", "comment_reply", "resolved",
                 "done=\"1\"", "w:ins", "w:del", "w:delText", "trackRevisions", "embed_font",
                 "bookmarkStart", "w:anchor", "test_v7_41_docx_full_e2e", "作者", "修订"]:
        assert word in s103, word
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "### 10.4" in plan
    p104 = plan.split("### 10.4", 1)[1]
    for word in ["fontTable.xml", "odttf", "embedRegular", "embedTrueTypeFonts", "paraIdParent",
                 "w:ins", "w:del", "delText", "bookmarkStart", "embed_font", "test_v7_41_docx_full_e2e"]:
        assert word in p104, word

    files = [Path(__file__), REPO / "app" / "cli" / "nf_app" / "multiform_export.py", CLI_DOC, PLAN_DOC,
             FX / "examples.json", SCHEMA_ROOT / "nf-multiform-export.schema.json"]
    for f in files:
        raw = f.read_bytes()
        assert raw and not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw, f
        raw.decode("utf-8")
        if f.suffix == ".json":
            json.loads(raw.decode("utf-8"))
    assert not [p.name for p in FX.iterdir() if p.suffix in (".docx", ".pdf", ".epub", ".png", ".jpeg", ".ttf", ".zip") or ".tmp-" in p.name]
    # 未知块仍显式 ValueError
    for kind in ("footnote", "endnote", "unknown_xyz"):
        with pytest.raises(ValueError):
            mfx.render_docx_blocks([{"kind": kind, "text": "x"}])
    # CLI help 保持可用
    h = run_cli("multiform-export", "run", "--help")
    assert h.returncode == 0 and "--style" in h.stdout
    h2 = run_cli("multiform-export", "--help")
    assert h2.returncode == 0
