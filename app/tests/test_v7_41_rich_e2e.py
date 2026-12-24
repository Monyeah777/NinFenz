"""V7-41 富 DOCX / PDF / EPUB 增强 e2e（task-193，9 道）。

T01 DOCX 图片块（PNG/JPEG media + rels + drawing + alt/caption）；
T02 DOCX 超链接关系 + 批注 comments/commentsExtended/commentsIds；
T03 DOCX 富表格 colspan/rowspan + page_break/section_break；
T04 V7-83 style tokens 直接作用于 DOCX styles.xml/sectPr（内容/digest 不变）；
T05 CLI --style 全链路（manifest.style / export id / verify / 重试 / 篡改）；
T06 PDF 书签 outline + 超链接 + 图片 + 元数据 + 可选加密；
T07 EPUB 图片 media + manifest + figure + 超链接；
T08 边界：非法 image/comment/hyperlink/table/style 输入显式 ValueError；
T09 schema/docs/plan/help/hygiene。
"""
from __future__ import annotations

import base64
import copy
import io
import json
import shutil
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from jsonschema import Draft202012Validator
from lxml import etree as LET
from pypdf import PdfReader

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import multiform_export as mfx  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402

FX = REPO / "app" / "fixtures" / "multiform_export"
SCHEMA_ROOT = SCHEMA_DIR / "multiform_export"
SOURCE = FX / "source.json"
TARGETS_DOCX = FX / "targets_docx.json"
STYLE_PACK = REPO / "app" / "fixtures" / "style_pack" / "packs" / "sty_formal_paper.json"
STYLE_PACK_MODERN = REPO / "app" / "fixtures" / "style_pack" / "packs" / "sty_modern_brief.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-41_ONE_SHOT_MULTIFORM_EXPORT_TOP_BENCHMARK.md"
EXAMPLES = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
AT = "2026-12-19T12:00:00Z"
AT2 = "2026-12-19T12:10:00Z"

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"
W15 = "{http://schemas.microsoft.com/office/word/2012/wordml}"
W16 = "{http://schemas.microsoft.com/office/word/2016/wordml/cid}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
XH = "{http://www.w3.org/1999/xhtml}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"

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


def _tokens(path: Path = STYLE_PACK) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))["tokens"]


def _pack(path: Path = STYLE_PACK) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _png() -> bytes:
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")


def _jpeg() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (2, 2), (12, 34, 56)).save(buf, "JPEG", quality=80)
    return buf.getvalue()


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
    xml = {}
    for n, raw in parts.items():
        if n.endswith((".xml", ".rels")):
            assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw, n
            raw.decode("utf-8")
            # 同时用 stdlib ElementTree 与 lxml 严格解析
            ET.fromstring(raw)
            xml[n] = LET.fromstring(raw)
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


def _write_source(root: Path) -> Path:
    (root / "sources").mkdir(parents=True, exist_ok=True)
    dst = root / "sources" / "src_launch.json"
    shutil.copyfile(SOURCE, dst)
    return dst


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return path


def _mpath(root: Path, eid: str) -> Path:
    return root / "multiform-exports" / "manifests" / (eid + ".json")


def _run(root: Path, targets: Path = TARGETS_DOCX, source: Path | None = None, at: str = AT, extra=()):
    src = Path(source) if source else root / "sources" / "src_launch.json"
    r = run_cli("--json", "multiform-export", "run", "--root", str(root), "--source", str(src),
                "--targets", str(targets), "--at", at, *extra)
    return r, r.json()


def _verify(root: Path, manifest=None):
    args = ["--json", "multiform-export", "verify"]
    if manifest is not None:
        args.append(str(manifest))
    args += ["--root", str(root)]
    r = run_cli(*args)
    return r, r.json()


def _retry(root: Path, manifest, at: str = AT2):
    r = run_cli("--json", "multiform-export", "retry", str(manifest), "--root", str(root),
                "--failed-only", "--confirm", "--at", at)
    return r, r.json()


def _flat_outline(items):
    out = []
    for it in items:
        if isinstance(it, list):
            out.extend(_flat_outline(it))
        else:
            out.append(it)
    return out


# --------------------------------------------------------------------------- T01
def test_t01_docx_images_png_jpeg_media_rels_drawing():
    png, jpg = _png(), _jpeg()
    assert png.startswith(b"\x89PNG\r\n\x1a\n") and jpg.startswith(b"\xff\xd8")
    blocks = [
        {"kind": "title", "text": "图片验证"},
        {"kind": "heading", "level": 1, "text": "图片"},
        {"kind": "image", "data_hex": png.hex(), "alt": "一像素 PNG", "caption": "图注一", "width_in": 1, "height_in": 1},
        {"kind": "image", "data_b64": base64.b64encode(jpg).decode("ascii"), "alt": "两像素 JPEG", "width_in": 0.5, "height_in": 0.5},
        {"kind": "paragraph", "text": "图后段落"},
    ]
    data = mfx.render_docx_blocks(blocks)
    assert data == mfx.render_docx_blocks(copy.deepcopy(blocks))
    doc = _docx(data)
    assert "word/media/image1.png" in doc["names"] and "word/media/image2.jpeg" in doc["names"]
    assert doc["parts"]["word/media/image1.png"] == png
    assert doc["parts"]["word/media/image2.jpeg"] == jpg
    rels = _rels(doc)
    imgs = [r for r in rels.values() if r["type"] == "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"]
    assert sorted(r["target"] for r in imgs) == ["media/image1.png", "media/image2.jpeg"]
    root = doc["xml"]["word/document.xml"]
    drawings = root.findall(".//" + W + "drawing")
    assert len(drawings) == 2
    blips = root.findall(".//" + A + "blip")
    embeds = [b.get(R + "embed") for b in blips]
    assert embeds and all(e in rels and rels[e]["target"].startswith("media/") for e in embeds)
    docprs = root.findall(".//" + WP + "docPr")
    assert [d.get("descr") for d in docprs] == ["一像素 PNG", "两像素 JPEG"]
    extents = root.findall(".//" + WP + "extent")
    assert extents[0].get("cx") == str(914400) and extents[0].get("cy") == str(914400)
    assert extents[1].get("cx") == str(457200)
    texts = ["".join(t.text or "" for t in p.iter(W + "t")) for p in root.find(W + "body").findall(W + "p")]
    assert "图注一" in texts and "图后段落" in texts
    ct = doc["xml"]["[Content_Types].xml"]
    defaults = {d.get("Extension"): d.get("ContentType") for d in ct.findall(CT + "Default")}
    assert defaults["png"] == "image/png" and defaults["jpeg"] == "image/jpeg"


# --------------------------------------------------------------------------- T02
def test_t02_docx_hyperlinks_and_comments_parts():
    blocks = [
        {"kind": "title", "text": "批注与链接"},
        {"kind": "paragraph", "text": "正文"},
        {"kind": "hyperlink", "text": "示例链接", "url": "https://example.invalid/a?b=1&c=2"},
        {"kind": "comment", "anchor": "被批注的甲", "text": "第一条批注", "author": "审查者A", "initials": "RA"},
        {"kind": "comment", "anchor": "被批注的乙", "text": "第二条批注 <&>"},
    ]
    data = mfx.render_docx_blocks(blocks)
    assert data == mfx.render_docx_blocks(copy.deepcopy(blocks))
    doc = _docx(data)
    for n in ("word/comments.xml", "word/commentsExtended.xml", "word/commentsIds.xml"):
        assert n in doc["names"], n
    rels = _rels(doc)
    by_type = {r["type"]: r for r in rels.values()}
    hl = [r for r in rels.values() if r["type"] == "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"]
    assert len(hl) == 1 and hl[0]["mode"] == "External"
    assert hl[0]["target"] == "https://example.invalid/a?b=1&c=2"
    assert by_type["http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"]["target"] == "comments.xml"
    assert by_type["http://schemas.microsoft.com/office/2011/relationships/commentsExtended"]["target"] == "commentsExtended.xml"
    assert by_type["http://schemas.microsoft.com/office/2016/09/relationships/commentsIds"]["target"] == "commentsIds.xml"
    ct = doc["xml"]["[Content_Types].xml"]
    overrides = {o.get("PartName"): o.get("ContentType") for o in ct.findall(CT + "Override")}
    assert overrides["/word/comments.xml"].endswith("wordprocessingml.comments+xml")
    assert overrides["/word/commentsExtended.xml"].endswith("commentsExtended+xml")
    assert overrides["/word/commentsIds.xml"].endswith("commentsIds+xml")
    root = doc["xml"]["word/document.xml"]
    hls = root.findall(".//" + W + "hyperlink")
    assert len(hls) == 1
    rid = hls[0].get(R + "id")
    assert rels[rid]["target"] == "https://example.invalid/a?b=1&c=2"
    assert "".join(t.text or "" for t in hls[0].iter(W + "t")) == "示例链接"
    assert [x.get(W + "id") for x in root.iter(W + "commentRangeStart")] == ["0", "1"]
    assert [x.get(W + "id") for x in root.iter(W + "commentRangeEnd")] == ["0", "1"]
    assert [x.get(W + "id") for x in root.iter(W + "commentReference")] == ["0", "1"]
    comments = doc["xml"]["word/comments.xml"]
    cs = comments.findall(W + "comment")
    assert [c.get(W + "id") for c in cs] == ["0", "1"]
    assert [c.get(W + "author") for c in cs] == ["审查者A", "NF multiform-export"]
    assert [c.get(W + "date") for c in cs] == ["1980-01-01T00:00:00Z"] * 2
    assert "第一条批注" in "".join(t.text or "" for t in cs[0].iter(W + "t"))
    assert "第二条批注 <&>" in "".join(t.text or "" for t in cs[1].iter(W + "t"))
    para_ids = [p.get(W14 + "paraId") for c in cs for p in c.findall(W + "p")]
    assert para_ids == ["00000001", "00000002"]
    ext = doc["xml"]["word/commentsExtended.xml"]
    assert [e.get(W15 + "paraId") for e in ext.findall(W15 + "commentEx")] == para_ids
    assert all(e.get(W15 + "done") == "0" for e in ext.findall(W15 + "commentEx"))
    ids = doc["xml"]["word/commentsIds.xml"]
    assert [e.get(W16 + "paraId") for e in ids.findall(W16 + "commentId")] == para_ids
    assert [e.get(W16 + "durableId") for e in ids.findall(W16 + "commentId")] == para_ids


# --------------------------------------------------------------------------- T03
def test_t03_docx_rich_table_colspan_rowspan_and_breaks():
    blocks = [
        {"kind": "title", "text": "富表格/分页"},
        {"kind": "table", "header": ["列A", "列B", "列C"],
         "rows": [[{"text": "跨两列", "colspan": 2}, "c1"],
                  [{"text": "跨两行", "rowspan": 2}, "b2", "c2"], ["b3", "c3"]]},
        {"kind": "page_break"},
        {"kind": "section_break", "orientation": "landscape"},
        {"kind": "paragraph", "text": "横页段落"},
    ]
    data = mfx.render_docx_blocks(blocks)
    assert data == mfx.render_docx_blocks(copy.deepcopy(blocks))
    doc = _docx(data)
    root = doc["xml"]["word/document.xml"]
    tbl = root.find(".//" + W + "tbl")
    assert tbl is not None
    grid = tbl.find(W + "tblGrid")
    assert len(grid.findall(W + "gridCol")) == 3
    trs = tbl.findall(W + "tr")
    assert len(trs) == 4
    assert trs[0].find(W + "trPr/" + W + "tblHeader") is not None
    cells = tbl.findall(".//" + W + "tc")
    spans = [c.find(W + "tcPr/" + W + "gridSpan") for c in cells]
    gs = [s.get(W + "val") for s in spans if s is not None]
    assert gs == ["2"]
    vmerges = [c.find(W + "tcPr/" + W + "vMerge") for c in cells]
    assert any(v is not None and v.get(W + "val") == "restart" for v in vmerges)
    assert any(v is not None and v.get(W + "val") is None for v in vmerges)
    texts = ["".join(t.text or "" for t in c.iter(W + "t")) for c in cells]
    assert "跨两列" in texts and "跨两行" in texts and "b3" in texts and "c3" in texts
    sects = root.findall(".//" + W + "sectPr")
    assert len(sects) == 2  # 段落内 section_break sectPr + body 末尾 sectPr
    land = [s for s in sects if s.find(W + "pgSz").get(W + "orient") == "landscape"]
    assert len(land) == 1 and land[0].find(W + "type").get(W + "val") == "nextPage"
    assert root.find(".//" + W + "br").get(W + "type") == "page"
    paras = ["".join(t.text or "" for t in p.iter(W + "t")) for p in root.find(W + "body").findall(W + "p")]
    assert "横页段落" in paras
    styles = doc["xml"]["word/styles.xml"]
    assert "TableGrid" in {s.get(W + "styleId") for s in styles.findall(W + "style")}


# --------------------------------------------------------------------------- T04
def test_t04_style_tokens_applied_to_docx_styles_and_margins_content_unchanged():
    proj = mfx.project(json.loads(SOURCE.read_text(encoding="utf-8")), "long")
    plain = mfx.render_bytes(proj, "docx")
    tok = _tokens()
    styled = mfx.render_bytes(proj, "docx", style=tok)
    assert styled == mfx.render_bytes(proj, "docx", style=copy.deepcopy(tok))
    assert styled != plain
    # 也接受完整 style pack（取 tokens）与不同样式
    styled_pack = mfx.render_bytes(proj, "docx", style=_pack())
    assert styled_pack == styled
    modern = mfx.render_bytes(proj, "docx", style=_tokens(STYLE_PACK_MODERN))
    assert modern != styled

    plain_doc = _docx(plain)
    sdoc = _docx(styled)
    sd = sdoc["xml"]["word/document.xml"]
    # 正文文本顺序完全不变
    def texts(d):
        return ["".join(t.text or "" for t in p.iter(W + "t")) for p in d["xml"]["word/document.xml"].find(W + "body").findall(W + "p")]
    # 注意 styled docx 的 section_break 段落也会是 p；本投影无 section_break，段落文本序列应相同
    assert texts(sdoc) == texts(plain_doc)
    styles_raw = sdoc["parts"]["word/styles.xml"].decode("utf-8")
    for needle in ["Noto Serif SC", "0b5d4b", "111111", 'w:line="384"', 'w:after="160"',
                   'w:val="56"', 'w:val="40"', 'w:val="30"', 'w:val="68"']:
        assert needle in styles_raw, needle
    # sectPr 页边距来自 tokens.margins_pt（80/72/… pt → twips）
    sect = sd.find(W + "body/" + W + "sectPr")
    mar = sect.find(W + "pgMar")
    assert mar.get(W + "top") == "1600" and mar.get(W + "left") == "1440"
    assert mar.get(W + "bottom") == "1600" and mar.get(W + "right") == "1440"
    # 默认（无 style）字节保持不变（旧 fixtures 兼容）
    assert sha256_hex(plain) == EXAMPLES["docx"]["outputs"][0]["sha256"]
    # 内容 digest 不因样式变化
    assert digest(proj) == EXAMPLES["docx"]["outputs"][0]["output_digest"]
    # 两次不同样式内容文本相同
    mdoc = _docx(modern)
    assert texts(mdoc) == texts(sdoc)
    styles_modern = mdoc["parts"]["word/styles.xml"].decode("utf-8")
    assert "Noto Sans SC" in styles_modern and "d97706" in styles_modern
    assert mdoc["parts"]["word/styles.xml"] != sdoc["parts"]["word/styles.xml"]


# --------------------------------------------------------------------------- T05
def test_t05_cli_style_flow_manifest_verify_retry_and_tamper(tmp_path):
    root = tmp_path / "root"
    src = _write_source(root)
    (root / "style-packs").mkdir(parents=True)
    shutil.copyfile(STYLE_PACK, root / "style-packs" / STYLE_PACK.name)
    r, env = _run(root, TARGETS_DOCX, src, AT, ("--style", "sty_formal_paper"))
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert env["ok"] is True
    res = env["result"]
    _validate("run-result", res)
    m = res["manifest"]
    _validate("manifest", m)
    sty = m["style"]
    assert sty["id"] == "sty_formal_paper" and sty["version"] == "1.0.0"
    assert sty["pack_digest"] == _pack()["pack_digest"]
    assert sty["tokens"] == _tokens()
    style_ref = {"id": sty["id"], "version": sty["version"], "pack_digest": sty["pack_digest"]}
    src_raw = SOURCE.read_bytes()
    exp_id = mfx.expected_export_id("src_launch", sha256_hex(src_raw), None, m["targets"], style_ref)
    assert m["id"] == exp_id and m["id"] != EXAMPLES["docx"]["export_id"]
    assert m["manifest_digest"] == digest({k: v for k, v in m.items() if k != "manifest_digest"})
    for e, exp in zip(m["manifest"], EXAMPLES["docx"]["outputs"]):
        assert e["status"] == "done" and e["output_digest"] == exp["output_digest"]
        data = (root / e["path"]).read_bytes()
        assert len(data) == e["bytes"] and sha256_hex(data) == e["sha256"]
        assert e["sha256"] != exp["sha256"] and e["bytes"] != exp["bytes"]
        doc = _docx(data)
        assert "Noto Serif SC" in doc["parts"]["word/styles.xml"].decode("utf-8")
        assert doc["xml"]["word/document.xml"].find(W + "body/" + W + "sectPr/" + W + "pgMar").get(W + "top") == "1600"
    vr, venv = _verify(root, m["id"])
    assert vr.returncode == 0 and venv["ok"] is True and venv["result"]["verified"] is True
    # 再次 run --style 幂等
    r2, env2 = _run(root, TARGETS_DOCX, src, AT, ("--style", "sty_formal_paper"))
    assert r2.returncode == 0 and env2["result"]["idempotent"] is True and env2["result"]["changed"] is False
    # 无 style 的运行是另一个 id（旧默认导出仍兼容）
    r3, env3 = _run(root, TARGETS_DOCX, src, AT)
    assert r3.returncode == 0 and env3["result"]["manifest"]["id"] == EXAMPLES["docx"]["export_id"]
    assert env3["result"]["manifest_digest"] == EXAMPLES["docx"]["manifest_digest"]
    # 篡改 manifest.style.tokens 并重封 → verify 应报 output_render_mismatch
    mp = _mpath(root, m["id"])
    raw_m = mp.read_bytes()
    tam = copy.deepcopy(m)
    tam["style"]["tokens"]["font_family"] = "Microsoft YaHei"
    tam["style"]["tokens"]["colors"]["heading"] = "#FF0000"
    tam["manifest_digest"] = digest({k: v for k, v in tam.items() if k != "manifest_digest"})
    mp.write_bytes(canonical_bytes(tam) + b"\n")
    vr, ve = _verify(root, m["id"])
    assert vr.returncode == 3 and ve["error"]["code"] == "NF-MFX-003"
    codes = {i["code"] for it in ve["result"]["items"] for i in it["issues"]}
    assert "output_render_mismatch" in codes
    mp.write_bytes(raw_m)
    vr, ve = _verify(root, m["id"])
    assert vr.returncode == 0 and ve["result"]["verified"] is True
    # 缺样式包 → NF-MFX-001 exit1 零写
    root5 = tmp_path / "empty2"
    src5 = _write_source(root5)
    r5, env5 = _run(root5, TARGETS_DOCX, src5, AT, ("--style", "sty_missing"))
    assert r5.returncode == 1 and env5["error"]["code"] == "NF-MFX-001"
    assert not (root5 / "multiform-exports").exists()
    # 阻挡 card docx → partial → 移除阻挡 retry failed-only（保持 style）→ complete
    root6 = tmp_path / "retry_style"
    src6 = _write_source(root6)
    (root6 / "style-packs").mkdir(parents=True)
    shutil.copyfile(STYLE_PACK, root6 / "style-packs" / STYLE_PACK.name)
    eid6 = mfx.expected_export_id("src_launch", sha256_hex(SOURCE.read_bytes()), None, _load_targets(), style_ref)
    blocked = root6 / "multiform-exports" / eid6 / "card-t_card_docx.docx"
    blocked.mkdir(parents=True)
    r6, env6 = _run(root6, TARGETS_DOCX, src6, AT, ("--style", "sty_formal_paper"))
    assert r6.returncode == 1 and env6["error"]["code"] == "NF-MFX-005"
    m6 = env6["result"]["manifest"]
    assert m6["style"]["id"] == "sty_formal_paper" and m6["counts"] == {"targets": 3, "done": 2, "failed": 1}
    blocked.rmdir()
    rr, re = _retry(root6, eid6, AT2)
    assert rr.returncode == 0 and re["ok"] is True and re["result"]["status"] == "complete"
    done = {e["target_id"]: e for e in re["result"]["manifest"]["manifest"]}
    assert done["t_card_docx"]["status"] == "done" and done["t_card_docx"]["attempt"] == 2
    assert "Noto Serif SC" in _docx((root6 / done["t_card_docx"]["path"]).read_bytes())["parts"]["word/styles.xml"].decode("utf-8")
    vr, venv = _verify(root6, eid6)
    assert vr.returncode == 0 and venv["result"]["verified"] is True
    # --style-root 显式指定 store
    root7 = tmp_path / "style_root_explicit"
    src7 = _write_source(root7)
    sroot = tmp_path / "packs_store"
    (sroot / "style-packs").mkdir(parents=True)
    shutil.copyfile(STYLE_PACK, sroot / "style-packs" / STYLE_PACK.name)
    r7, env7 = _run(root7, TARGETS_DOCX, src7, AT, ("--style", "sty_formal_paper", "--style-root", str(sroot)))
    assert r7.returncode == 0 and env7["result"]["manifest"]["style"]["id"] == "sty_formal_paper"


def _load_targets():
    return json.loads(TARGETS_DOCX.read_text(encoding="utf-8"))["targets"]


# --------------------------------------------------------------------------- T06
def test_t06_pdf_outline_links_images_metadata_and_optional_encryption():
    blocks = [
        {"kind": "title", "text": "PDF 富验证"},
        {"kind": "heading", "level": 1, "text": "第一章 书签"},
        {"kind": "paragraph", "text": "正文段落"},
        {"kind": "hyperlink", "text": "外部链接", "url": "https://example.invalid/path?a=1&b=2"},
        {"kind": "image", "data_hex": _png().hex(), "alt": "像素图", "caption": "图注", "width_in": 1, "height_in": 1},
        {"kind": "heading", "level": 2, "text": "子标题"},
        {"kind": "list", "ordered": False, "items": ["条目甲", "条目乙"]},
    ]
    data = mfx.render_pdf_blocks(blocks)
    assert data == mfx.render_pdf_blocks(copy.deepcopy(blocks))
    reader = PdfReader(io.BytesIO(data))
    assert reader.metadata.title == "PDF 富验证" and reader.metadata.creator == "nf-multiform-export/1"
    outline = [o.title for o in _flat_outline(reader.outline)]
    assert outline == ["PDF 富验证", "第一章 书签", "子标题"]
    annots = []
    for page in reader.pages:
        for a in page.get("/Annots") or []:
            ao = a.get_object()
            annots.append((str(ao.get("/Subtype")), str((ao.get("/A") or {}).get("/URI"))))
    assert ("/Link", "https://example.invalid/path?a=1&b=2") in annots
    text = "\n".join(p.extract_text() or "" for p in reader.pages)
    assert "第一章 书签" in text and "外部链接" in text and "条目甲" in text and "图注" in text
    assert len([im for im in reader.pages[0].images]) >= 1
    # 默认投影 PDF 也有书签（title + 章节标题）
    long_pdf = mfx.render_bytes(mfx.project(json.loads(SOURCE.read_text(encoding="utf-8")), "long"), "pdf")
    lr = PdfReader(io.BytesIO(long_pdf))
    titles = [o.title for o in _flat_outline(lr.outline)]
    assert titles[0] == "星桥 3.0 发布说明（多形导出来源）" and len(titles) == 5
    assert titles[1] == "发布日期与升级"
    # 可选加密：确定性 + pypdf 需密码解密
    enc1 = mfx.render_pdf_blocks(blocks, user_password="secret", owner_password="owner-secret")
    enc2 = mfx.render_pdf_blocks(blocks, user_password="secret", owner_password="owner-secret")
    assert enc1 == enc2 and enc1 != data
    er = PdfReader(io.BytesIO(enc1))
    assert er.is_encrypted is True
    wrong = PdfReader(io.BytesIO(enc1))
    assert wrong.decrypt("wrong") == 0
    assert wrong.decrypt("secret") != 0
    assert "第一章 书签" in (wrong.pages[0].extract_text() or "")
    owner = PdfReader(io.BytesIO(enc1))
    assert owner.decrypt("owner-secret") != 0
    assert "第一章 书签" in (owner.pages[0].extract_text() or "")
    # render_bytes 的 pdf_password 参数
    proj = mfx.project(json.loads(SOURCE.read_text(encoding="utf-8")), "qa")
    epdf = mfx.render_bytes(proj, "pdf", pdf_password="pw")
    er2 = PdfReader(io.BytesIO(epdf))
    assert er2.is_encrypted is True and er2.decrypt("pw") != 0


# --------------------------------------------------------------------------- T07
def test_t07_epub_images_media_manifest_figures_and_hyperlinks():
    blocks = [
        {"kind": "title", "text": "EPUB 富验证"},
        {"kind": "paragraph", "text": "摘要"},
        {"kind": "heading", "level": 1, "text": "图片章"},
        {"kind": "image", "data_hex": _png().hex(), "alt": "像素图", "caption": "图注"},
        {"kind": "image", "data_hex": _jpeg().hex(), "alt": "JPEG 图"},
        {"kind": "hyperlink", "text": "外部链接", "url": "https://example.invalid/path?a=1&b=2"},
        {"kind": "paragraph", "text": "章末"},
    ]
    data = mfx.render_epub_blocks(blocks)
    assert data == mfx.render_epub_blocks(copy.deepcopy(blocks))
    zf = zipfile.ZipFile(io.BytesIO(data))
    with zf:
        assert zf.testzip() is None
        names = zf.namelist()
        assert names[0] == "mimetype" and zf.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        assert zf.read("mimetype") == b"application/epub+zip"
        assert "OEBPS/images/image1.png" in names and "OEBPS/images/image2.jpeg" in names
        parts = {n: zf.read(n) for n in names}
    assert parts["OEBPS/images/image1.png"] == _png()
    for n, raw in parts.items():
        if n.endswith((".xml", ".opf", ".xhtml")):
            LET.fromstring(raw)
            ET.fromstring(raw)
    opf = LET.fromstring(parts["OEBPS/content.opf"])
    OPF_NS = "{http://www.idpf.org/2007/opf}"
    manifest = {it.get("id"): it for it in opf.find(OPF_NS + "manifest").findall(OPF_NS + "item")}
    imgs = {k: v for k, v in manifest.items() if k.startswith("image-")}
    assert set(imgs) == {"image-01", "image-02"}
    assert imgs["image-01"].get("href") == "images/image1.png" and imgs["image-01"].get("media-type") == "image/png"
    assert imgs["image-02"].get("media-type") == "image/jpeg"
    opf_text = parts["OEBPS/content.opf"].decode("utf-8")
    assert "images/image1.png" in opf_text and "images/image2.jpeg" in opf_text
    xhtml = parts["OEBPS/text/chapter-01.xhtml"].decode("utf-8")
    assert 'src="../images/image1.png"' in xhtml and 'alt="像素图"' in xhtml
    assert "<figcaption>图注</figcaption>" in xhtml
    assert 'src="../images/image2.jpeg"' in xhtml and 'alt="JPEG 图"' in xhtml
    assert 'href="https://example.invalid/path?a=1&amp;b=2"' in xhtml
    css = parts["OEBPS/styles.css"].decode("utf-8")
    assert "figure.image" in css
    # 无图片时 CSS 与既有 EPUB fixtures 一致（已由旧测试覆盖字节；这里确认 image CSS 不泄漏）
    plain = mfx.render_epub_blocks([{"kind": "title", "text": "T"}, {"kind": "paragraph", "text": "P"}])
    zp = zipfile.ZipFile(io.BytesIO(plain))
    assert "figure.image" not in zp.read("OEBPS/styles.css").decode("utf-8")
    assert not any(n.startswith("OEBPS/images/") for n in zp.namelist())


# --------------------------------------------------------------------------- T08
def test_t08_unsupported_and_invalid_rich_blocks_are_explicit_value_errors():
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "image", "data_hex": "00"}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "image", "data_hex": "zz"}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "image", "data_hex": _png().hex(), "width_in": -1}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "image", "data_hex": _png().hex(), "media_type": "image/jpeg"}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "hyperlink", "text": "x", "url": "not-a-uri"}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "comment", "anchor": "", "text": "x"}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "table", "header": ["a", "b"], "rows": [[{"text": "x", "rowspan": 2, "colspan": 2}]]}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "table", "header": ["a"], "rows": [[{"text": "x", "colspan": 0}]]}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "section_break", "orientation": "diagonal"}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "section_break", "break": "sideways"}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "title", "text": "x"}], style={"font_family": "A"})
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "title", "text": "x"}], style=dict(_tokens(), colors={"text": "bad"}))
    with pytest.raises(ValueError):
        mfx.render_pdf_blocks([{"kind": "hyperlink", "text": "x", "url": "not-a-uri"}])
    with pytest.raises(ValueError):
        mfx.render_pdf_blocks([{"kind": "image", "data_hex": "00"}])
    with pytest.raises(ValueError):
        mfx.render_pdf_blocks([{"kind": "title", "text": "x"}], user_password="")
    with pytest.raises(ValueError):
        mfx.render_pdf_blocks([{"kind": "title", "text": "x"}], owner_password="owner")
    with pytest.raises(ValueError):
        mfx.render_epub_blocks([{"kind": "title", "text": "x"}, {"kind": "image", "data_hex": "00"}])
    with pytest.raises(ValueError):
        mfx.render_epub_blocks([{"kind": "title", "text": "x"}, {"kind": "hyperlink", "text": "x", "url": "bad"}])
    # 不认识的块仍显式 ValueError
    for fn in (mfx.render_docx_blocks, mfx.render_pdf_blocks, mfx.render_epub_blocks):
        with pytest.raises(ValueError):
            fn([{"kind": "unknown_block", "text": "x"}])


# --------------------------------------------------------------------------- T09
def test_t09_rich_fixtures_schema_docs_help_hygiene():
    schema = json.loads((SCHEMA_ROOT / "nf-multiform-export.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    assert "style" in schema["properties"] and "style" in schema["$defs"] and "styleTokens" in schema["$defs"]
    style_def = schema["$defs"]["style"]
    assert style_def["additionalProperties"] is False
    assert set(style_def["required"]) == {"id", "version", "pack_digest", "tokens"}
    assert schema["$defs"]["styleTokens"]["additionalProperties"] is False

    ex = EXAMPLES["pdf_epub"]
    assert ex["export_id"] == "mfx_7b80dce306de829c"
    assert ex["manifest_digest"] == "7a17dc430c00ab9819496458dc80fbee9d78b1049cbec6a56295239e5dfaeaa7"
    pdfs = {o["target_id"]: o for o in ex["outputs"] if o["format"] == "pdf"}
    assert pdfs["t_long_pdf"]["bytes"] == 27882
    assert pdfs["t_long_pdf"]["sha256"] == "4ba8c66bbde82fb3afd796decb6896572c8ea285561d84f734b086573ce7d8ee"
    assert pdfs["t_card_pdf"]["sha256"] == "9d916027a6c77e6604d7b575aab749d5d1dec195fea5e7c6c110dcc874a698d2"
    assert pdfs["t_qa_pdf"]["sha256"] == "48146908e2aa587bcd0742116a8643757cc7d5935466fa9a3902a8de1a110165"

    doc = CLI_DOC.read_text(encoding="utf-8")
    assert doc.count("## 103.") == 1
    s103 = doc.split("## 103.", 1)[1].split("## 104.", 1)[0]
    for word in ["image", "data_hex", "drawing", "media/image", "comments.xml", "commentsExtended.xml",
                 "commentsIds.xml", "commentRangeStart", "commentReference", "hyperlink", "TargetMode",
                 "gridSpan", "vMerge", "rowspan", "colspan", "page_break", "section_break", "landscape",
                 "--style", "--style-root", "manifest.style", "styleTokens", "styleTokens", "embed", "嵌入字体",
                 "outline", "bookmark", "超链接", "pdf_password", "StandardEncryption", "EPUB 图片",
                 "images/image1.png", "test_v7_41_rich_e2e"]:
        assert word in s103, word
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "### 10.1" in plan and "### 10.2" in plan and "### 10.3" in plan
    p103 = plan.split("### 10.3", 1)[1]
    for word in ["image", "comments.xml", "commentsIds.xml", "hyperlink", "gridSpan", "vMerge",
                 "--style", "outline", "pdf_password", "StandardEncryption", "test_v7_41_rich_e2e", "嵌入字体"]:
        assert word in p103, word

    h = run_cli("multiform-export", "run", "--help")
    assert h.returncode == 0
    flat = " ".join(h.stdout.split())
    for word in ["--style", "--style-root", "STYLE", "V7-83"]:
        assert word in flat, word
    h2 = run_cli("multiform-export", "--help")
    assert h2.returncode == 0
    flat2 = " ".join(h2.stdout.split())
    for word in ["image", "comments", "hyperlink", "outline", "style"]:
        assert word in flat2, word

    files = [Path(__file__), REPO / "app" / "cli" / "nf_app" / "multiform_export.py",
             REPO / "app" / "cli" / "nf_app" / "cli.py",
             REPO / "app" / "cli" / "nf_app" / "commands" / "multiform_export_cmd.py",
             CLI_DOC, PLAN_DOC, FX / "examples.json", FX / "targets_docx.json",
             SCHEMA_ROOT / "nf-multiform-export.schema.json"]
    for f in files:
        raw = f.read_bytes()
        assert raw and not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw, f
        raw.decode("utf-8")
        if f.suffix == ".json":
            json.loads(raw.decode("utf-8"))
    assert not [p.name for p in FX.iterdir() if p.suffix in (".docx", ".pdf", ".epub", ".png", ".jpeg", ".zip") or ".tmp-" in p.name]
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 8
