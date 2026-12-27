"""V7-41 真实 .docx 导出（OOXML zip MVP）e2e（9 道）。

T01 真实 OOXML 六部件 zipfile+ElementTree 严格解析、关系/样式/编号闭合、long/card/qa 标题与段落文本顺序、ZIP 元数据固定无时间戳、确定性；
T02 XML 转义/emoji/中文/w:br/w:tab/非法控制字符；
T03 真实 bullet/numbered 列表块；
T04 CLI run docx manifest bytes/sha/output_digest/manifest_digest、verify/show/list、幂等、跨 root 确定；
T05 docx + odt/rtf 诚实 partial/unsupported_format（pdf/epub 已真实支持）；
T06 篡改与重封清单重渲染字节不符→fail-closed；T07 retry failed-only 成功项不动 + stale；
T08 fixtures/docs/help/hygiene；T09 生成 docx 可被 V7-83 style-pack apply 读取。
"""
from __future__ import annotations

import copy
import io
import json
import os
import shutil
import sys
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import multiform_export as mfx  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "multiform_export"
SCHEMA_ROOT = SCHEMA_DIR / "multiform_export"
SOURCE = FX / "source.json"
TARGETS_DOCX = FX / "targets_docx.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-41_ONE_SHOT_MULTIFORM_EXPORT_TOP_BENCHMARK.md"
STYLE_PACK = REPO / "app" / "fixtures" / "style_pack" / "packs" / "sty_formal_paper.json"
EXAMPLES = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
AT = "2026-12-19T12:00:00Z"
AT2 = "2026-12-19T12:10:00Z"
AT3 = "2026-12-19T12:20:00Z"

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"

DOCX_NAMES = [
    "[Content_Types].xml",
    "_rels/.rels",
    "word/document.xml",
    "word/_rels/document.xml.rels",
    "word/styles.xml",
    "word/numbering.xml",
    "word/header1.xml",
    "word/footer1.xml",
]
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


def _targets_docx() -> list[dict]:
    return _load_json(TARGETS_DOCX)["targets"]


def _copy_source(root: Path) -> Path:
    (root / "sources").mkdir(parents=True, exist_ok=True)
    dst = root / "sources" / "src_launch.json"
    shutil.copyfile(SOURCE, dst)
    return dst


def _mpath(root: Path, eid: str) -> Path:
    return root / "multiform-exports" / "manifests" / (eid + ".json")


def _run(root: Path, targets: Path = TARGETS_DOCX, source: Path | None = None, at: str = AT):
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


def _paragraph_text(p) -> str:
    """按文档顺序收集 w:t / w:br / w:tab（不依赖 Word）。"""
    parts: list[str] = []
    for node in p.iter():
        if node.tag == W + "t":
            parts.append(node.text or "")
        elif node.tag == W + "br":
            parts.append("\n")
        elif node.tag == W + "tab":
            parts.append("\t")
    return "".join(parts)


def _parse_docx(data: bytes) -> dict:
    """zipfile + ElementTree 严格解析：zip 完整、条目安全、固定元数据、UTF-8 XML。"""
    assert data[:4] == b"PK\x03\x04", data[:16]
    assert zipfile.is_zipfile(io.BytesIO(data))
    zf = zipfile.ZipFile(io.BytesIO(data))
    with zf:
        assert zf.testzip() is None
        names = zf.namelist()
        assert len(names) == len(set(names))
        for name in names:
            assert not name.startswith("/") and "\\" not in name and ".." not in name.split("/")
            info = zf.getinfo(name)
            assert info.date_time == (1980, 1, 1, 0, 0, 0), (name, info.date_time)
            assert info.extra == b"" and info.comment == b""
            assert info.create_system == 0
        parts = {name: zf.read(name) for name in names}
    xmls = {}
    for name, raw in parts.items():
        assert not raw.startswith(b"\xef\xbb\xbf"), name
        assert b"\r" not in raw, name
        raw.decode("utf-8")  # 严格 UTF-8
        xmls[name] = ET.fromstring(raw)  # 严格 XML 解析
    return {"names": names, "parts": parts, "xml": xmls}


def _docx_rows(doc: dict) -> list[tuple[str, str, str | None]]:
    root = doc["xml"]["word/document.xml"]
    assert root.tag == W + "document"
    body = root.find(W + "body")
    assert body is not None
    rows: list[tuple[str, str, str | None]] = []
    for p in body.findall(W + "p"):
        ppr = p.find(W + "pPr")
        assert ppr is not None
        style = ppr.find(W + "pStyle")
        assert style is not None
        num_id = None
        num = ppr.find(W + "numPr")
        if num is not None:
            n = num.find(W + "numId")
            num_id = n.get(W + "val") if n is not None else None
        rows.append((style.get(W + "val"), _paragraph_text(p), num_id))
    return rows


def _expected_rows(proj: dict) -> list[tuple[str, str]]:
    """独立于 docx_blocks 实现，从既有投影字段推导期望的标题/段落顺序。"""
    form = proj["form"]
    rows: list[tuple[str, str]] = [("Title", proj["title"])]
    if form == "long":
        if proj.get("summary"):
            rows.append(("Subtitle", proj["summary"]))
        for sec in proj["sections"]:
            rows.append(("Heading1", sec["heading"]))
            rows.extend(("Normal", para) for para in sec["paragraphs"])
    elif form == "card":
        for card in proj["cards"]:
            rows.append(("Heading1", card["front"]))
            rows.append(("Normal", card["back"]))
    elif form == "qa":
        for i, item in enumerate(proj["items"], 1):
            rows.append(("Heading1", f"Q{i}. {item['question']}"))
            rows.append(("Normal", item["answer"]))
    else:  # pragma: no cover
        raise AssertionError(form)
    return rows


def _numbering_map(doc: dict) -> dict[str, tuple[str, str]]:
    root = doc["xml"]["word/numbering.xml"]
    assert root.tag == W + "numbering"
    abstracts = {}
    for an in root.findall(W + "abstractNum"):
        lvl = an.find(W + "lvl")
        assert lvl is not None
        abstracts[an.get(W + "abstractNumId")] = (
            lvl.find(W + "numFmt").get(W + "val"), lvl.find(W + "lvlText").get(W + "val"))
    nums = {}
    for num in root.findall(W + "num"):
        ref = num.find(W + "abstractNumId")
        nums[num.get(W + "numId")] = abstracts[ref.get(W + "val")]
    return nums


def _rels(doc: dict, part: str) -> list[tuple[str, str, str]]:
    root = doc["xml"][part]
    assert root.tag == REL + "Relationships"
    rows = [(r.get("Id"), r.get("Type"), r.get("Target")) for r in root.findall(REL + "Relationship")]
    assert len({r[0] for r in rows}) == len(rows)
    return rows


# --------------------------------------------------------------------------- T01
def test_t01_docx_renderer_ooxml_parts_styles_and_text_order():
    assert tuple(mfx.SUPPORTED_FORMATS) == ("md", "json", "html", "docx", "pdf", "epub")
    src = _load_json(SOURCE)
    for form in ("long", "card", "qa"):
        proj = mfx.project(src, form)
        data = mfx.render_bytes(proj, "docx")
        assert mfx.render_bytes(copy.deepcopy(proj), "docx") == data
        doc = _parse_docx(data)
        assert doc["names"] == DOCX_NAMES
        assert len(data) > 1500 and data.count(b"word/document.xml") >= 2  # 真实 zip 内容，不是空壳

        ct = doc["xml"]["[Content_Types].xml"]
        assert ct.tag == CT + "Types"
        defaults = {d.get("Extension"): d.get("ContentType") for d in ct.findall(CT + "Default")}
        assert defaults["rels"] == "application/vnd.openxmlformats-package.relationships+xml"
        assert defaults["xml"] == "application/xml"
        overrides = {o.get("PartName"): o.get("ContentType") for o in ct.findall(CT + "Override")}
        assert overrides["/word/document.xml"].endswith("wordprocessingml.document.main+xml")
        assert overrides["/word/styles.xml"].endswith("wordprocessingml.styles+xml")
        assert overrides["/word/numbering.xml"].endswith("wordprocessingml.numbering+xml")
        assert overrides["/word/header1.xml"].endswith("wordprocessingml.header+xml")
        assert overrides["/word/footer1.xml"].endswith("wordprocessingml.footer+xml")
        assert set(overrides) == {"/word/document.xml", "/word/styles.xml", "/word/numbering.xml",
                                  "/word/header1.xml", "/word/footer1.xml"}

        root_rels = _rels(doc, "_rels/.rels")
        assert root_rels == [("rId1", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
                              "word/document.xml")]
        doc_rels = _rels(doc, "word/_rels/document.xml.rels")
        targets = {r[1]: r[2] for r in doc_rels}
        assert targets["http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"] == "styles.xml"
        assert targets["http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering"] == "numbering.xml"
        assert targets["http://schemas.openxmlformats.org/officeDocument/2006/relationships/header"] == "header1.xml"
        assert targets["http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer"] == "footer1.xml"
        for _, _, target in doc_rels:
            assert "word/" + target in doc["names"]

        styles = doc["xml"]["word/styles.xml"]
        assert styles.tag == W + "styles"
        style_map = {s.get(W + "styleId"): s for s in styles.findall(W + "style")}
        for sid in ("Normal", "Title", "Subtitle", "Heading1", "Heading2", "Heading3", "ListParagraph",
                    "Header", "Footer", "TableGrid"):
            assert sid in style_map, sid
            assert style_map[sid].find(W + "name") is not None
        assert style_map["Normal"].get(W + "default") == "1"
        assert style_map["Heading1"].find(W + "pPr/" + W + "outlineLvl").get(W + "val") == "0"
        assert style_map["Heading2"].find(W + "pPr/" + W + "outlineLvl").get(W + "val") == "1"
        assert style_map["Heading3"].find(W + "pPr/" + W + "outlineLvl").get(W + "val") == "2"
        fonts = styles.find(W + "docDefaults/" + W + "rPrDefault/" + W + "rPr/" + W + "rFonts")
        assert fonts is not None and fonts.get(W + "eastAsia") == "Microsoft YaHei"

        nums = _numbering_map(doc)
        assert nums == {"1": ("bullet", "•"), "2": ("decimal", "%1.")}

        d = doc["xml"]["word/document.xml"]
        body = d.find(W + "body")
        assert body is not None
        rows = _docx_rows(doc)
        expected = _expected_rows(proj)
        assert [(s, t) for s, t, _ in rows] == expected
        assert all(n is None for _, _, n in rows)
        for p in body.findall(W + "p"):
            assert len(p.findall(W + "r")) == 1
            assert p.find(W + "pPr/" + W + "pStyle").get(W + "val") in style_map
        sect = body.find(W + "sectPr")
        assert sect is not None and sect.find(W + "pgSz") is not None and sect.find(W + "pgMar") is not None
        r_id = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        h_ref = sect.find(W + "headerReference")
        f_ref = sect.find(W + "footerReference")
        assert h_ref is not None and h_ref.get(W + "type") == "default" and h_ref.get(r_id) == "rId3"
        assert f_ref is not None and f_ref.get(W + "type") == "default" and f_ref.get(r_id) == "rId4"
        hdr = doc["xml"]["word/header1.xml"]
        assert hdr.tag == W + "hdr" and "".join(t.text or "" for t in hdr.iter(W + "t")) == proj["title"]
        assert hdr.find(W + "p/" + W + "pPr/" + W + "pStyle").get(W + "val") == "Header"
        ftr = doc["xml"]["word/footer1.xml"]
        assert ftr.tag == W + "ftr"
        assert [x.get(W + "instr") for x in ftr.iter(W + "fldSimple")] == [" PAGE ", " NUMPAGES "]
        ftext = "".join(t.text or "" for t in ftr.iter(W + "t"))
        assert "第" in ftext and "页" in ftext
        assert ftr.find(W + "p/" + W + "pPr/" + W + "pStyle").get(W + "val") == "Footer"
        assert body.find(W + "tbl") is None

        # 无时间戳/rsid/核心属性；zip 元数据固定(在 _parse_docx 已断言)
        assert "docProps/core.xml" not in doc["names"] and "docProps/app.xml" not in doc["names"]
        for raw in doc["parts"].values():
            assert b"w:rsid" not in raw and b"dcterms:" not in raw


# --------------------------------------------------------------------------- T02
def test_t02_docx_xml_escaping_unicode_newline_tab_control_chars():
    special = "A&B <tag> \"quoted\" 'apos' 中文 😀 ]]>"
    proj = {
        "form": "long",
        "id": "src_escape",
        "title": special,
        "summary": "summary < & > ]]>",
        "sections": [
            {"id": "u_one", "heading": "H <1> & \"two\"", "paragraphs": ["line1\nline2\tcol", "ctrl\x00\x08end"]},
            {"id": "u_two", "heading": "第二 & <节>", "paragraphs": ["plain"]},
        ],
    }
    data = mfx.render_bytes(proj, "docx")
    doc = _parse_docx(data)
    rows = _docx_rows(doc)
    assert [(s, t) for s, t, _ in rows] == [
        ("Title", special),
        ("Subtitle", "summary < & > ]]>"),
        ("Heading1", "H <1> & \"two\""),
        ("Normal", "line1\nline2\tcol"),
        ("Normal", "ctrl\ufffd\ufffdend"),
        ("Heading1", "第二 & <节>"),
        ("Normal", "plain"),
    ]
    raw = doc["parts"]["word/document.xml"]
    for bad in (b"A&B", b"<tag>", b"]]>", b"\x00", b"\x08"):
        assert bad not in raw, bad
    assert b"&amp;" in raw and b"&lt;tag&gt;" in raw and b"&gt;" in raw
    assert "😀".encode("utf-8") in raw and "中文".encode("utf-8") in raw
    assert b"<w:br/>" in raw and b"<w:tab/>" in raw
    assert mfx.render_bytes(copy.deepcopy(proj), "docx") == data


# --------------------------------------------------------------------------- T03
def test_t03_docx_lists_real_numbering_and_block_errors():
    blocks = [
        {"kind": "title", "text": "List Doc"},
        {"kind": "heading", "level": 2, "text": "Bullets"},
        {"kind": "list", "ordered": False, "items": ["alpha & beta", "中文项"]},
        {"kind": "heading", "level": 3, "text": "Steps"},
        {"kind": "list", "ordered": True, "items": ["one", "two"]},
        {"kind": "table", "header": ["列A", "列B"], "rows": [["a1", "b1"], ["a2", "b2 & <x>"]]},
        {"kind": "paragraph", "text": "done"},
    ]
    data = mfx.render_docx_blocks(blocks)
    assert mfx.render_docx_blocks(copy.deepcopy(blocks)) == data
    doc = _parse_docx(data)
    assert doc["names"] == DOCX_NAMES
    rows = _docx_rows(doc)
    assert rows == [
        ("Title", "List Doc", None),
        ("Heading2", "Bullets", None),
        ("ListParagraph", "alpha & beta", "1"),
        ("ListParagraph", "中文项", "1"),
        ("Heading3", "Steps", None),
        ("ListParagraph", "one", "2"),
        ("ListParagraph", "two", "2"),
        ("Normal", "done", None),
    ]
    nums = _numbering_map(doc)
    assert nums == {"1": ("bullet", "•"), "2": ("decimal", "%1.")}
    for _, _, num_id in rows:
        if num_id is not None:
            assert num_id in nums
    for p in doc["xml"]["word/document.xml"].find(W + "body").findall(W + "p"):
        num = p.find(W + "pPr/" + W + "numPr")
        if num is not None:
            assert num.find(W + "ilvl").get(W + "val") == "0"
            assert p.find(W + "pPr/" + W + "pStyle").get(W + "val") == "ListParagraph"

    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "heading", "level": 4, "text": "x"}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "list", "ordered": True, "items": []}])
    tbl = doc["xml"]["word/document.xml"].find(W + "body/" + W + "tbl")
    assert tbl is not None
    trs = tbl.findall(W + "tr")
    assert len(trs) == 3
    assert trs[0].find(W + "trPr/" + W + "tblHeader") is not None
    assert trs[1].find(W + "trPr/" + W + "tblHeader") is None
    assert ["".join(t.text or "" for t in tc.iter(W + "t")) for tc in tbl.iter(W + "tc")] == [
        "列A", "列B", "a1", "b1", "a2", "b2 & <x>"]
    assert tbl.find(W + "tblPr/" + W + "tblStyle").get(W + "val") == "TableGrid"
    assert "TableGrid" in {s.get(W + "styleId") for s in doc["xml"]["word/styles.xml"].findall(W + "style")}

    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "nope", "text": "x"}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "table", "header": [], "rows": []}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "table", "header": ["a"], "rows": "bad"}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "image", "text": "x"}])
    with pytest.raises(ValueError):
        mfx.render_docx_blocks([{"kind": "comment", "text": "x"}])


# --------------------------------------------------------------------------- T04
def test_t04_docx_cli_manifest_digests_verify_and_determinism(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    src = _copy_source(root)
    t0 = time.perf_counter()
    r, env = _run(root, TARGETS_DOCX, src, AT)
    elapsed = time.perf_counter() - t0
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert env["ok"] is True and env["exit"] == 0 and env["error"] is None
    res = env["result"]
    _validate("run-result", res)
    m = res["manifest"]
    _validate("manifest", m)
    ex = EXAMPLES["docx"]
    assert res["action"] == "run" and res["changed"] is True and res["idempotent"] is False
    assert res["manifest_path"] == ex["manifest"]
    assert m["id"] == ex["export_id"] == mfx.expected_export_id("src_launch", sha256_hex(SOURCE.read_bytes()), None, _targets_docx())
    assert m["manifest_digest"] == ex["manifest_digest"] == digest({k: v for k, v in m.items() if k != "manifest_digest"})
    assert res["run_digest"] == digest({k: v for k, v in res.items() if k != "run_digest"})
    assert m["status"] == "complete" and m["counts"] == {"targets": 3, "done": 3, "failed": 0}
    assert m["attempt"] == 1 and m["targets"] == _targets_docx()
    assert m["history"] == [{"attempt": 1, "action": "run", "at": AT, "status": "complete", "targets": 3, "done": 3, "failed": 0}]
    assert m["source"] == {"id": "src_launch", "digest": sha256_hex(SOURCE.read_bytes()), "path": "sources/src_launch.json"}

    src_obj = _load_json(SOURCE)
    assert len(m["manifest"]) == 3 and len(ex["outputs"]) == 3
    for e, exp in zip(m["manifest"], ex["outputs"]):
        assert e["status"] == "done" and "error" not in e and e["attempt"] == 1 and e["format"] == "docx"
        assert e["path"] == exp["path"] == f"multiform-exports/{m['id']}/{e['form']}-{e['target_id']}.docx"
        data = (root / e["path"]).read_bytes()
        assert len(data) == e["bytes"] == exp["bytes"] and sha256_hex(data) == e["sha256"] == exp["sha256"]
        proj = mfx.project(src_obj, e["form"])
        assert e["output_digest"] == exp["output_digest"] == digest(proj) == EXAMPLES["form_output_digests"][e["form"]]
        rows = _docx_rows(_parse_docx(data))
        assert [(s, t) for s, t, _ in rows] == _expected_rows(proj)
        assert data[:4] == b"PK\x03\x04"
    out_dir = root / "multiform-exports" / m["id"]
    assert sorted(p.name for p in out_dir.iterdir() if p.is_file()) == [
        "card-t_card_docx.docx", "long-t_long_docx.docx", "qa-t_qa_docx.docx"]
    assert not list((root / "multiform-exports" / "manifests").glob(".*.tmp-*"))
    mp = _mpath(root, m["id"])
    assert mp.read_bytes() == canonical_bytes(m) + b"\n"
    assert src.read_bytes() == SOURCE.read_bytes()

    vr, venv = _verify(root, m["id"])
    assert vr.returncode == 0 and venv["ok"] is True
    rep = venv["result"]
    _validate("verify", rep)
    assert rep["verified"] is True and rep["issues"] == []
    assert rep["counts"] == {"manifests": 1, "valid": 1, "invalid": 0, "stale": 0,
                             "targets": 3, "done": 3, "failed": 0, "checked_outputs": 3}
    sr, sev = _show(root, m["id"])
    assert sr.returncode == 0
    _validate("show", sev["result"])
    assert sev["result"]["state"] == "current" and sev["result"]["status"] == "complete"
    lr, lev = _list(root)
    assert lr.returncode == 0
    _validate("list", lev["result"])
    assert lev["result"]["counts"] == {"exports": 1, "complete": 1, "partial": 0, "failed": 0, "stale": 0, "invalid": 0}

    # 重复 run 幂等、不重写
    before_bytes = mp.read_bytes()
    r2, env2 = _run(root, TARGETS_DOCX, src, AT)
    assert r2.returncode == 0 and env2["result"]["idempotent"] is True and env2["result"]["changed"] is False
    assert mp.read_bytes() == before_bytes

    # 跨 root 确定性：同 id 同 manifest 同 docx 字节
    root2 = tmp_path / "root2"
    src2 = _copy_source(root2)
    r3, env3 = _run(root2, TARGETS_DOCX, src2, AT)
    assert r3.returncode == 0
    m3 = env3["result"]["manifest"]
    assert m3["id"] == m["id"] and m3["manifest_digest"] == m["manifest_digest"]
    assert _mpath(root2, m3["id"]).read_bytes() == before_bytes
    for e in m["manifest"]:
        assert (root / e["path"]).read_bytes() == (root2 / e["path"]).read_bytes()
    perf_results.append(perf_gate.check_samples("v7_41_docx_e2e.elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- T05
def test_t05_docx_partial_odt_rtf_remain_honest_unsupported(tmp_path):
    root = tmp_path / "root"
    src = _copy_source(root)
    targets = [
        {"id": "t_long_docx", "form": "long", "format": "docx"},
        {"id": "t_card_odt", "form": "card", "format": "odt"},
        {"id": "t_qa_rtf", "form": "qa", "format": "rtf"},
        {"id": "t_qa_docx", "form": "qa", "format": "docx"},
    ]
    req = _write_json(tmp_path / "mixed_docx.json", {"schema": "nf-multiform-export-request/1", "targets": targets})
    _validate("request", _load_json(req))
    r, env = _run(root, req, src, AT)
    assert r.returncode == 1 and env["ok"] is False and env["error"]["code"] == "NF-MFX-005"
    m = env["result"]["manifest"]
    _validate("manifest", m)
    assert m["status"] == "partial" and m["counts"] == {"targets": 4, "done": 2, "failed": 2}
    by = {e["target_id"]: e for e in m["manifest"]}
    for tid, fmt in (("t_card_odt", "odt"), ("t_qa_rtf", "rtf")):
        e = by[tid]
        assert e["status"] == "failed" and e["error"]["code"] == "unsupported_format"
        assert fmt in e["error"]["message"] and "docx" in e["error"]["message"] and "md" in e["error"]["message"]
        assert e["bytes"] == 0 and e["sha256"] is None and e["output_digest"] is None and e["attempt"] == 1
        assert not (root / e["path"]).exists()
    for tid in ("t_long_docx", "t_qa_docx"):
        e = by[tid]
        assert e["status"] == "done"
        data = (root / e["path"]).read_bytes()
        assert sha256_hex(data) == e["sha256"] and len(data) == e["bytes"]
        _parse_docx(data)  # 真实 zip，非空壳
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
    assert tuple(mfx.SUPPORTED_FORMATS) == ("md", "json", "html", "docx", "pdf", "epub")


# --------------------------------------------------------------------------- T06
def test_t06_docx_tamper_and_rerender_mismatch_fail_closed(tmp_path):
    root = tmp_path / "r"
    src = _copy_source(root)
    r, env = _run(root, TARGETS_DOCX, src, AT)
    assert r.returncode == 0
    m = env["result"]["manifest"]
    eid = m["id"]
    mp = _mpath(root, eid)
    mp_bytes = mp.read_bytes()
    entry = next(e for e in m["manifest"] if e["target_id"] == "t_long_docx")
    out = root / entry["path"]
    good = out.read_bytes()

    # 1) 改 docx 字节 → output_tampered；retry 零写
    bad = good[:-1] + bytes([good[-1] ^ 1])
    assert bad != good
    out.write_bytes(bad)
    vr, ve = _verify(root, eid)
    assert vr.returncode == 3 and ve["error"]["code"] == "NF-MFX-003"
    codes = {i["code"] for it in ve["result"]["items"] for i in it["issues"]}
    assert "output_tampered" in codes
    rr, re = _retry(root, eid)
    assert rr.returncode == 3 and re["error"]["code"] == "NF-MFX-003"
    assert mp.read_bytes() == mp_bytes and out.read_bytes() == bad
    sr, se = _show(root, eid)
    assert sr.returncode == 3 and se["error"]["code"] == "NF-MFX-003"
    out.write_bytes(good)
    vr, ve = _verify(root, eid)
    assert vr.returncode == 0 and ve["result"]["verified"] is True

    # 2) 换成一个合法的、内容不同的 docx，并把清单 bytes/sha/output_digest 重新封好
    proj = mfx.project(_load_json(SOURCE), "long")
    altered = copy.deepcopy(proj)
    altered["title"] = "被改过的标题"
    forged = mfx.render_bytes(altered, "docx")
    assert forged != good
    _parse_docx(forged)
    out.write_bytes(forged)
    mf = copy.deepcopy(m)
    ef = next(e for e in mf["manifest"] if e["target_id"] == "t_long_docx")
    ef["bytes"] = len(forged)
    ef["sha256"] = sha256_hex(forged)
    mf["manifest_digest"] = digest({k: v for k, v in mf.items() if k != "manifest_digest"})
    forged_mp = canonical_bytes(mf) + b"\n"
    mp.write_bytes(forged_mp)
    vr, ve = _verify(root, eid)
    assert vr.returncode == 3 and ve["error"]["code"] == "NF-MFX-003"
    codes = {i["code"] for it in ve["result"]["items"] for i in it["issues"]}
    assert "output_render_mismatch" in codes
    assert "output_tampered" not in codes  # bytes/sha 与重封清单一致，仍被确定性重渲染摘要抓住
    rr, re = _retry(root, eid)
    assert rr.returncode == 3 and re["error"]["code"] == "NF-MFX-003"
    assert mp.read_bytes() == forged_mp

    mp.write_bytes(mp_bytes)
    out.write_bytes(good)
    vr, ve = _verify(root, eid)
    assert vr.returncode == 0 and ve["result"]["verified"] is True


# --------------------------------------------------------------------------- T07
def test_t07_docx_retry_failed_only_and_stale_source(tmp_path):
    root = tmp_path / "r"
    src = _copy_source(root)
    targets = _targets_docx()
    raw = src.read_bytes()
    s = json.loads(raw.decode("utf-8"))
    eid = mfx.expected_export_id(s["id"], sha256_hex(raw), None, targets)
    blocked = root / "multiform-exports" / eid / "card-t_card_docx.docx"
    blocked.mkdir(parents=True)
    r, env = _run(root, TARGETS_DOCX, src, AT)
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFX-005"
    m = env["result"]["manifest"]
    _validate("manifest", m)
    assert m["id"] == eid and m["status"] == "partial" and m["counts"] == {"targets": 3, "done": 2, "failed": 1}
    by = {e["target_id"]: e for e in m["manifest"]}
    assert by["t_card_docx"]["status"] == "failed" and by["t_card_docx"]["error"]["code"] == "output_path_blocked"
    assert blocked.is_dir() and not (root / by["t_card_docx"]["path"]).is_file()
    vr, venv = _verify(root, eid)
    assert vr.returncode == 0 and venv["result"]["verified"] is True
    assert venv["result"]["items"][0]["status"] == "partial"

    done_ids = ("t_long_docx", "t_qa_docx")
    before = {tid: (root / by[tid]["path"]).read_bytes() for tid in done_ids}
    before_entries = {tid: copy.deepcopy(by[tid]) for tid in done_ids}
    old_mtime = {tid: os.stat(root / by[tid]["path"]).st_mtime_ns for tid in done_ids}

    blocked.rmdir()
    rr, re = _retry(root, eid, AT2)
    assert rr.returncode == 0 and re["ok"] is True, (rr.stdout, rr.stderr)
    _validate("retry-result", re["result"])
    m2 = re["result"]["manifest"]
    _validate("manifest", m2)
    assert m2["status"] == "complete" and m2["counts"] == {"targets": 3, "done": 3, "failed": 0}
    assert m2["attempt"] == 2 and len(m2["history"]) == 2
    assert m2["history"][1]["action"] == "retry_failed" and m2["history"][1]["at"] == AT2
    by2 = {e["target_id"]: e for e in m2["manifest"]}
    for tid in done_ids:
        assert by2[tid] == before_entries[tid]
        assert (root / by2[tid]["path"]).read_bytes() == before[tid]
        assert os.stat(root / by2[tid]["path"]).st_mtime_ns == old_mtime[tid]
    ce = by2["t_card_docx"]
    assert ce["status"] == "done" and ce["attempt"] == 2 and "error" not in ce
    cdata = (root / ce["path"]).read_bytes()
    assert len(cdata) == ce["bytes"] and sha256_hex(cdata) == ce["sha256"]
    assert [(s2, t2) for s2, t2, _ in _docx_rows(_parse_docx(cdata))] == _expected_rows(mfx.project(_load_json(SOURCE), "card"))
    vr, venv = _verify(root, eid)
    assert vr.returncode == 0 and venv["result"]["verified"] is True
    assert venv["result"]["counts"]["done"] == 3 and venv["result"]["counts"]["checked_outputs"] == 3

    # 源变 → stale 006，verify/show/retry 零写；恢复源后通过
    mp = _mpath(root, eid)
    mp_before = mp.read_bytes()
    orig_src = src.read_bytes()
    src.write_bytes(orig_src + b"\n")
    vr, ve = _verify(root, eid)
    assert vr.returncode == 3 and ve["error"]["code"] == "NF-MFX-006"
    assert "source_changed" in {i["code"] for i in ve["result"]["issues"]}
    rr, re = _retry(root, eid, AT3)
    assert rr.returncode == 3 and re["error"]["code"] == "NF-MFX-006"
    assert mp.read_bytes() == mp_before and (root / ce["path"]).read_bytes() == cdata
    sr, se = _show(root, eid)
    assert sr.returncode == 3 and se["error"]["code"] == "NF-MFX-006" and se["result"]["state"] == "stale"
    src.write_bytes(orig_src)
    vr, venv = _verify(root, eid)
    assert vr.returncode == 0 and venv["result"]["verified"] is True


# --------------------------------------------------------------------------- T08
def test_t08_docx_fixtures_docs_help_and_hygiene():
    assert tuple(mfx.SUPPORTED_FORMATS) == ("md", "json", "html", "docx", "pdf", "epub")
    req = _load_json(TARGETS_DOCX)
    _validate("request", req)
    assert req["schema"] == "nf-multiform-export-request/1"
    assert [(t["id"], t["form"], t["format"]) for t in req["targets"]] == [
        ("t_long_docx", "long", "docx"), ("t_card_docx", "card", "docx"), ("t_qa_docx", "qa", "docx")]
    raw = SOURCE.read_bytes()
    s = json.loads(raw.decode("utf-8"))
    ex = EXAMPLES["docx"]
    assert EXAMPLES["targets_docx"] == "targets_docx.json"
    assert ex["export_id"] == mfx.expected_export_id(s["id"], sha256_hex(raw), None, req["targets"])
    assert ex["status"] == "complete" and ex["counts"] == {"targets": 3, "done": 3, "failed": 0}
    assert ex["manifest"] == f"multiform-exports/manifests/{ex['export_id']}.json"
    assert len(ex["outputs"]) == 3 and {o["format"] for o in ex["outputs"]} == {"docx"}
    for o in ex["outputs"]:
        assert o["path"] == f"multiform-exports/{ex['export_id']}/{o['form']}-{o['target_id']}.docx"
        assert o["output_digest"] == EXAMPLES["form_output_digests"][o["form"]]
        assert o["bytes"] > 1500 and len(o["sha256"]) == 64 and o["attempt"] == 1
    assert EXAMPLES["partial"]["failed"][0]["error"]["message"].endswith("md, json, html, docx, pdf, epub）")

    doc = CLI_DOC.read_text(encoding="utf-8")
    assert doc.count("## 103.") == 1
    s103 = doc.split("## 103.", 1)[1].split("## 104.", 1)[0]
    for word in ["nf multiform-export", "nf-multiform-export/1", "NF-MFX-005", "NF-MFX-006",
                 "MCP/Studio 如实未做", "docx", "[Content_Types].xml", "_rels/.rels", "word/document.xml",
                 "word/styles.xml", "word/numbering.xml", "targets_docx.json", "mfx_b7beeb6e740b649a",
                 "83868201c6ba380914bd41655ff3c5d8a69f5cd7256dc08f6cbee35b4c82f78a", "嵌入字体",
                 "复杂分页", "真实 PDF", "EPUB3", "test_v7_41_docx_e2e"]:
        assert word in s103, word
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "### 10.1" in plan and "test_v7_41_e2e" in plan and "task-109" in plan
    p101 = plan.split("### 10.1", 1)[1].split("### 10.2", 1)[0]
    for word in ["真实 .docx", "zipfile", "[Content_Types].xml", "word/document.xml", "word/styles.xml",
                 "word/numbering.xml", "嵌入字体", "复杂分页", "pdf", "epub", "docx_blocks", "test_v7_41_docx_e2e"]:
        assert word in p101, word

    h = run_cli("multiform-export", "run", "--help")
    assert h.returncode == 0
    flat = " ".join(h.stdout.split())
    for word in ["docx", "OOXML", "Content_Types", "numbering", "styles.xml", "unsupported_format", "md|json|html|docx|pdf|epub"]:
        assert word in flat, word
    h2 = run_cli("multiform-export", "--help")
    assert h2.returncode == 0 and "docx" in " ".join(h2.stdout.split())
    for verb in ("run", "show", "list", "retry", "verify", "export-retry"):
        hv = run_cli("multiform-export", verb, "--help")
        assert hv.returncode == 0, (verb, hv.stderr)

    files = [
        REPO / "app" / "cli" / "nf_app" / "multiform_export.py",
        REPO / "app" / "cli" / "nf_app" / "commands" / "multiform_export_cmd.py",
        REPO / "app" / "cli" / "nf_app" / "cli.py",
        CLI_DOC, PLAN_DOC, Path(__file__), TARGETS_DOCX, FX / "examples.json",
        SCHEMA_ROOT / "nf-multiform-export.schema.json",
        SCHEMA_ROOT / "nf-multiform-export-request.schema.json",
    ]
    for f in files:
        data = f.read_bytes()
        assert data and not data.startswith(b"\xef\xbb\xbf"), f
        assert b"\r" not in data, f
        data.decode("utf-8")
        if f.suffix == ".json":
            json.loads(data.decode("utf-8"))
    assert not [p.name for p in FX.iterdir() if ".tmp-" in p.name or p.suffix in (".docx", ".zip")]
    assert not [p.name for p in SCHEMA_ROOT.iterdir() if ".tmp-" in p.name]
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 8


# --------------------------------------------------------------------------- T09
def test_t09_docx_consumable_by_v7_83_style_pack_apply(tmp_path):
    root = tmp_path / "root"
    src = _copy_source(root)
    r, env = _run(root, TARGETS_DOCX, src, AT)
    assert r.returncode == 0, (r.stdout, r.stderr)
    m = env["result"]["manifest"]
    docx_rel = next(e["path"] for e in m["manifest"] if e["target_id"] == "t_long_docx")
    docx_path = root / docx_rel
    docx_before = docx_path.read_bytes()
    sroot = tmp_path / "style_root"
    (sroot / "style-packs").mkdir(parents=True)
    shutil.copyfile(STYLE_PACK, sroot / "style-packs" / STYLE_PACK.name)
    ar = run_cli("--json", "style-pack", "apply", "--doc", str(docx_path), "--style", "sty_formal_paper",
                 "--root", str(sroot), "--at", "2026-12-20T03:00:00Z", "--by", "human:alice")
    aenv = ar.json()
    assert ar.returncode == 0 and aenv["ok"] is True, (ar.stdout, ar.stderr)
    res = aenv["result"]
    assert res["doc_format"] == "docx" and res["content_preserved"] is True and res["source_modified"] is False
    expected = _expected_rows(mfx.project(_load_json(SOURCE), "long"))
    texts = [row["text"] for row in res["docx_projection"]["paragraphs"]]
    assert texts == [t for _, t in expected]
    assert res["blocks_count"] == len(expected) and res["headings_count"] == 4
    assert docx_path.read_bytes() == docx_before
