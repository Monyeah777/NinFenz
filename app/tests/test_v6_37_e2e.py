"""V6-37 形态专用预览 S1–S5 验收（14 道 + 三形态 + 真实 export parity + 回源 + HTML 安全 + CLI/权限/Studio 静态 + 性能）。

运行：python -m pytest app/tests/test_v6_37_e2e.py -q
只读核心：conftest core fixture 已复制到临时目录（ENV-01）。不 mock 导出/来源；真实调用 Rust core op。
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
FP = REPO / "app" / "fixtures" / "form-previews"
OPS_READ = ["preview-build", "preview-show", "preview-verify", "preview-source"]
ARTIFACTS = {
    "longform": FP / "graph_longform.json",
    "cards": FP / "deck_cards.json",
    "qa": FP / "qaset_qa.json",
}
PREVIEWS = {
    "longform": FP / "preview_longform.json",
    "cards": FP / "preview_cards.json",
    "qa": FP / "preview_qa.json",
}


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _resign(kind: str, doc: dict) -> dict:
    d = copy.deepcopy(doc)
    field = {"cards": "deck_digest", "qa": "set_digest", "longform": "projection_digest"}[kind]
    body = {k: v for k, v in d.items() if k not in (field, "created_at", "updated_at", "by")}
    d[field] = _digest(body)
    return d


def _seed_sources_for_deck(root: Path, deck: dict) -> None:
    """为 card_deck 的 source_refs 写最小可读源文件（digest 与记录一致）→ 预览/回源/verify 可得 fresh/valid。"""
    for c in deck["cards"]:
        for r in c.get("source_refs", []):
            rel = r["path"].split("#")[0]
            fp = root / rel
            fp.parent.mkdir(parents=True, exist_ok=True)
            if r["kind"] == "point_unit":
                fp.write_text(json.dumps({"point_digest": r["digest"], "statement": c.get("body") or c.get("title") or "来源", "version": r.get("version") or 1, "title": r.get("title") or ""}), encoding="utf-8")
            elif r["kind"] == "projection_graph":
                fp.write_text(json.dumps({"projection_digest": r["digest"], "title": c.get("title") or "来源图"}), encoding="utf-8")


def _load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    schema = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合法: {[e.message for e in errs]}"


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=240, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0, env
    return env["result"]


def _fail(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env.get("error"), env
    assert env["error"]["code"] and env["error"]["message"] and env["error"]["fix"]
    return env["error"]


def _cli_ok(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] == 0, env
    return env["result"]


def _cli_err(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] != 0 and env["error"]["code"] and env["error"]["fix"], env
    return env["error"]


def _build(core: Path, form: str, *, fmt: str = "md", cap: int | None = None, artifact: dict | None = None) -> dict:
    req = {"artifact": artifact if artifact is not None else _load(ARTIFACTS[form]), "form_id": form, "format": fmt}
    if cap is not None:
        req["page_capacity"] = cap
    return _ok(core, "preview-build", req)


# ------------------------------------------------------------------ Q1 schema / fixtures / digest

def test_q1_schema_fixtures_and_digests(core):
    for form, path in PREVIEWS.items():
        p = _load(path)
        _js("nf-form-preview", p)
        assert p["schema"] == "nf-form-preview/1" and p["form_id"] == form
        assert p["artifact"]["kind"] == {"longform": "projection_graph", "cards": "card_deck", "qa": "qa_set"}[form]
        assert p["view"]["kind"] == {"longform": "blocks", "cards": "pages", "qa": "list"}[form]
        body = copy.deepcopy(p)
        body.pop("preview_digest")
        assert _digest(body) == p["preview_digest"]
        idb = copy.deepcopy(body)
        idb.pop("id")
        assert p["id"] == "prv_" + _digest(idb)[:16]
        assert hashlib.sha256(p["preview_html"].encode("utf-8")).hexdigest() == p["preview_html_digest"]
        assert p["export_parity"]["aligned"] is True
    # fixtures/valid 与 invalid schema 夹具
    assert _load(REPO / "app/fixtures/schema/valid/nf-form-preview/minimal.json")["schema"] == "nf-form-preview/1"
    for stem in ("nf-form-preview", "nf-form-preview-verify", "nf-form-preview-source"):
        assert len(list((REPO / "app/fixtures/schema/invalid" / stem).glob("*.json"))) >= 2
    # 核心 build 输出可复算
    p = _build(core, "longform")
    _js("nf-form-preview", p)
    body = copy.deepcopy(p); body.pop("preview_digest")
    assert _digest(body) == p["preview_digest"] and p["id"] == "prv_" + _digest({k: v for k, v in body.items() if k != "id"})[:16]


# ------------------------------------------------------------------ Q2 longform blocks

def test_q2_longform_blocks_in_form_order(core):
    graph = _load(ARTIFACTS["longform"])
    p = _build(core, "longform")
    assert p["view"]["kind"] == "blocks" and p["pages"] == [] and p["view"]["item_count"] == len(p["items"])
    assert p["items"][0]["id"] == "blk_title" and p["items"][0]["role"] == "title" and p["items"][0]["text"] == graph["title"]
    pls = [x for x in graph["placements"] if x["form"] == "longform"]
    got = [it for it in p["items"] if it["id"] != "blk_title"]
    assert len(got) == len(pls)
    assert {it["text"] for it in got} == {x["rendered"] for x in pls}
    order = ["title", "lead", "body", "sources"]
    idx = [order.index(it["unit_id"]) for it in got]
    assert idx == sorted(idx), "blocks 必须按 V6-29 form order 的 unit 顺序"
    assert {it["path"] for it in got} == {x["path"] for x in pls}
    # 只取 longform placements：不把 cards/qa placement 混进长文
    assert all(it["role"] in ("lead", "heading", "paragraph", "source") for it in got)


# ------------------------------------------------------------------ Q3 cards pages

def test_q3_cards_pagination_sorted_once_capacity(core):
    deck = _load(ARTIFACTS["cards"])
    p = _build(core, "cards", cap=3)
    assert p["view"]["kind"] == "pages" and p["view"]["page_capacity"] == 3
    assert p["view"]["item_count"] == len(deck["cards"]) == len(p["items"])
    ids = [c["id"] for c in sorted(deck["cards"], key=lambda c: (c["ordinal"], c["id"]))]
    assert [it["id"] for it in p["items"]] == ids
    flat = []
    for i, pg in enumerate(p["pages"]):
        assert pg["page_index"] == i and pg["page_number"] == i + 1 and pg["page_count"] == len(p["pages"])
        assert pg["item_count"] == len(pg["items"]) and 1 <= len(pg["items"]) <= 3
        assert all(it["page_index"] == i for it in pg["items"])
        flat.extend(it["id"] for it in pg["items"])
    assert flat == ids and len(flat) == len(set(flat)), "每张卡恰好出现一次"
    assert p["view"]["page_count"] == len(p["pages"]) == (len(ids) + 2) // 3
    # 边界：容量 1 每页一卡；容量 50 一页
    p1 = _build(core, "cards", cap=1)
    assert p1["view"]["page_count"] == len(ids) and all(pg["item_count"] == 1 for pg in p1["pages"])
    p50 = _build(core, "cards", cap=50)
    assert p50["view"]["page_count"] == 1 and p50["view"]["item_count"] == len(ids)
    for bad in (0, 51, -1):
        e = _fail(core, "preview-build", {"artifact": deck, "form_id": "cards", "page_capacity": bad})
        assert e["code"] == "NF-PRV-010"


# ------------------------------------------------------------------ Q4 qa list

def test_q4_qa_list_status_resolved_deleted(core):
    qs = _load(ARTIFACTS["qa"])
    p = _build(core, "qa")
    assert p["view"]["kind"] == "list" and p["pages"] == []
    assert [it["id"] for it in p["items"]] == [it["id"] for it in sorted(qs["items"], key=lambda x: (x["ordinal"], x["id"]))]
    for it in p["items"]:
        assert it["role"] == "qa" and it["question"] and it["answer"]
        assert it["resolved"] is (it["status"] == "confirmed")
        assert it["included"] is (it["status"] != "deleted")
        assert it["source_refs"] and it["source_links"]
    # 制造 confirmed + deleted 两项（重签 set_digest）
    q2 = copy.deepcopy(qs)
    q2["items"][0]["status"] = "confirmed"
    q2["items"][1]["status"] = "deleted"
    q2["items"][1]["question"] = "不应进入导出的已删除问题"
    q2 = _resign("qa", q2)
    p2 = _build(core, "qa", artifact=q2)
    assert p2["export_parity"]["aligned"] is True
    st = {it["id"]: (it["status"], it["resolved"], it["included"]) for it in p2["items"]}
    assert st[q2["items"][0]["id"]] == ("confirmed", True, True)
    assert st[q2["items"][1]["id"]] == ("deleted", False, False)
    assert "已删除（不进导出）" in p2["preview_html"]  # 删除项保留 tombstone 并在预览中文字标记
    assert p2["export_parity"]["aligned"] is True
    # resolved 统计：只有 confirmed 为 true
    assert sum(1 for it in p2["items"] if it["resolved"]) == 1


# ------------------------------------------------------------------ Q5 anchors / source

def test_q5_source_anchor_map_and_backlink(core, tmp_path):
    for form in ("longform", "cards", "qa"):
        p = _build(core, form)
        top = {l["anchor"]: l for l in p["source_links"]}
        assert len(top) == len(p["source_links"]), "anchor 必须唯一"
        assert all(a.startswith("src_") and len(a) == 8 for a in top)
        for it in p["items"]:
            assert it["source_refs"] and it["source_links"]
            for l in it["source_links"]:
                assert l["anchor"] in top and l["href"] == f"#source-{l['anchor']}"
                assert l["path"] and len(l["digest"]) == 64
        assert all(l["items"] for l in top.values())
        html = p["preview_html"]
        for l in p["source_links"]:
            assert f'id="source-{l["anchor"]}"' in html
            if l["citation"] is not None:
                assert f'href="#source-{l["anchor"]}"' in html
        # CLI source：无 root 仍可解析到 path/digest（unverified，不假装 fresh）
        f = tmp_path / f"{form}.json"
        f.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
        it = p["items"][1]
        s = _cli_ok("preview", "source", str(f), "--item", it["id"])
        _js("nf-form-preview-source", s)
        assert s["item"]["id"] == it["id"] and s["links"] and s["resolved"] is True
        assert all(l["state"] == "unverified" for l in s["links"])
        # 给 root：构造真实源文件 → fresh；删掉一个 → missing（不造假链接）
        root = tmp_path / f"root-{form}"
        for l in s["links"]:
            fp = root / l["path"].split("#")[0]
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(json.dumps({"point_digest": l["digest"], "statement": "真实来源文本", "version": l.get("version") or 1, "title": "来源"}), encoding="utf-8")
        s2 = _ok(core, "preview-source", {"preview": p, "root": str(root), "anchor": s["anchor"]})
        assert all(l["state"] == "fresh" for l in s2["links"]) and s2["resolved"] is True
        gone = s2["links"][0]["path"].split("#")[0]
        (root / gone).unlink()
        s3 = _ok(core, "preview-source", {"preview": p, "root": str(root), "anchor": s["anchor"]})
        assert any(l["state"] == "missing" for l in s3["links"]) and s3["resolved"] is False
        assert any(i["code"] == "NF-PRV-023" and i["severity"] == "error" for i in s3["issues"])
        # 未知 item/anchor → NF-PRV-024
        assert _fail(core, "preview-source", {"preview": p, "item_id": "nope"})["code"] == "NF-PRV-024"
        assert _fail(core, "preview-source", {"preview": p, "anchor": "src_9999"})["code"] == "NF-PRV-024"


# ------------------------------------------------------------------ Q6 real export parity

def test_q6_real_export_parity_all_forms_and_formats(core):
    for form in ("longform", "cards", "qa"):
        for fmt in ("md", "html", "json"):
            p = _build(core, form, fmt=fmt)
            ep = p["export_parity"]
            assert ep["format"] == fmt and ep["aligned"] is True, (form, fmt, ep)
            assert ep["preview_text_digest"] == ep["expected_text_digest"]
            assert ep["export_digest"] == ep["export_file"]["sha256"]
            assert len(ep["export_manifest_digest"]) == 64 and ep["export_file"]["bytes"] > 0
            assert p["issues"] == [], (form, fmt, p["issues"])
            assert ep["mismatch"] is None
        # 预览可见 canonical 文本与真实导出正文对齐（digest 可由 items 重算）
    # 不支持的 docx parity 如实拒绝（既有 docx 后端 markdown 解析与 SDIR html 有差异，不伪装 aligned）
    e = _fail(core, "preview-build", {"artifact": _load(ARTIFACTS["cards"]), "form_id": "cards", "format": "docx"})
    assert e["code"] == "NF-PRV-008"
    # 真实 V6-34 sample export 仍通过（同一 ops::export::export 路径，证明未动既有导出）
    for sid in ("sample_longform_cost_brief", "sample_cards_cost_cards", "sample_qa_cost_faq"):
        v = _ok(core, "form-sample-verify", {"id": sid})
        assert v["passed"] is True and v["export"]["passed"] is True, (sid, v["issues"])


# ------------------------------------------------------------------ Q7 parity fail / tamper detection

def test_q7_tamper_detected_not_aligned(core):
    p = _load(PREVIEWS["cards"])
    t = copy.deepcopy(p)
    t["items"][1]["text"] = t["items"][1]["text"].replace("32%", "52%")
    v = _ok(core, "preview-verify", {"preview": t})
    assert v["valid"] is False and v["preview_digest_matches"] is False
    assert v["export_parity"]["aligned"] is False and v["export_parity"]["digests_match"] is False
    assert any(i["code"] == "NF-PRV-021" for i in v["issues"])
    # 即使只改 export_parity.aligned 文本/摘要，也过不了
    t2 = copy.deepcopy(p); t2["export_parity"]["aligned"] = True; t2["export_parity"]["expected_text_digest"] = "0" * 64
    v2 = _ok(core, "preview-verify", {"preview": t2})
    assert v2["valid"] is False and v2["export_parity"]["aligned"] is False
    # 改 preview_html → html digest mismatch
    t3 = copy.deepcopy(p); t3["preview_html"] = t3["preview_html"].replace("</body>", "<!-- x --></body>")
    v3 = _ok(core, "preview-verify", {"preview": t3})
    assert v3["valid"] is False and v3["preview_html_digest_matches"] is False
    # 提供 artifact 时重建对比 current_matches，仍不能通过
    v4 = _ok(core, "preview-verify", {"preview": t, "artifact": _load(ARTIFACTS["cards"])})
    assert v4["valid"] is False


# ------------------------------------------------------------------ Q8 stale / new digest / determinism

def test_q8_preview_stale_and_deterministic(core, tmp_path):
    deck = _load(ARTIFACTS["cards"])
    root = tmp_path / "root"
    (root / "card-decks").mkdir(parents=True)
    (root / "card-decks" / f"{deck['id']}.json").write_text(json.dumps(deck, ensure_ascii=False), encoding="utf-8")
    _seed_sources_for_deck(root, deck)
    a = _ok(core, "preview-show", {"root": str(root), "artifact": {"kind": "card_deck", "id": deck["id"]}, "format": "md"})
    b = _ok(core, "preview-show", {"root": str(root), "artifact": {"kind": "card_deck", "id": deck["id"]}, "format": "md"})
    assert a["preview_digest"] == b["preview_digest"] and a["id"] == b["id"], "同输入同 digest"
    assert a["artifact"]["path"] == f"card-decks/{deck['id']}.json"
    # artifact 前进：改标题并重签 deck_digest（保留时间/by）
    d2 = copy.deepcopy(deck)
    d2["cards"][1]["title"] = "改版后的标题"
    d2 = _resign("cards", d2)
    (root / "card-decks" / f"{deck['id']}.json").write_text(json.dumps(d2, ensure_ascii=False), encoding="utf-8")
    v = _ok(core, "preview-verify", {"preview": a, "root": str(root)})
    assert v["valid"] is False and v["stale"] is True and v["freshness_checked"] is True
    assert v["current_preview_digest"] != a["preview_digest"] and v["current_matches"] is False
    assert any(i["code"] == "NF-PRV-022" for i in v["issues"])
    # 新 artifact 生成新 preview（digest 不同），旧 preview 保留仍可读但不算当前
    newp = _ok(core, "preview-show", {"root": str(root), "artifact": {"kind": "card_deck", "id": deck["id"]}, "format": "md"})
    assert newp["preview_digest"] != a["preview_digest"]
    v2 = _ok(core, "preview-verify", {"preview": newp, "root": str(root)})
    assert v2["valid"] is True and v2["stale"] is False


# ------------------------------------------------------------------ Q9 empty / boundaries

def test_q9_empty_and_boundaries(core):
    deck = _load(ARTIFACTS["cards"])
    empty = copy.deepcopy(deck); empty["cards"] = []
    empty = _resign("cards", empty)
    p = _build(core, "cards", artifact=empty)
    assert p["view"]["empty"] is True and p["items"] == [] and p["pages"] == [] and p["view"]["item_count"] == 0
    ep = p["export_parity"]
    assert ep["aligned"] is True and ep["empty"] is True and ep["format"] == "md"
    assert ep["preview_text_digest"] == ep["expected_text_digest"] == hashlib.sha256(b"").hexdigest()
    assert any(i["code"] == "empty_view" and i["severity"] == "warning" for i in p["issues"])
    _js("nf-form-preview", p)
    v = _ok(core, "preview-verify", {"preview": p})
    assert v["valid"] is True, v["issues"]


# ------------------------------------------------------------------ Q10 HTML safety

def test_q10_html_safety_escape_no_script(core):
    graph = _load(ARTIFACTS["longform"])
    g = copy.deepcopy(graph)
    evil = '<script>alert(1)</script> & "double" \'single\' <img src=x onerror=alert(1)> javascript:alert(1)'
    g["title"] = "标题 " + evil
    g["placements"][0]["rendered"] = evil
    g = _resign("longform", g)
    p = _build(core, "longform", fmt="html", artifact=g)
    h = p["preview_html"]
    assert "<script" not in h.lower() and "<img" not in h.lower()  # 恶意文本被转义为文本，不形成标签
    assert "javascript:" in h and "javascript:alert(1)" in h  # 仍是可读文本（在转义后的文本里），不是 href
    assert "onerror=alert(1)" in h and "&lt;img" in h
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in h and "&amp;" in h and "&quot;double&quot;" in h and "&#39;single&#39;" in h
    assert "<img" not in h.lower()
    assert p["export_parity"]["aligned"] is True, p["export_parity"].get("mismatch")
    a = p["items"][0]["text"]
    assert "<script>alert(1)</script>" in a, "恶意源文本保持为文本，不改写"
    # all hrefs are generated safe anchors only
    import re
    hrefs = re.findall(r'href="([^"]*)"', h)
    assert hrefs and all(x.startswith("#source-src_") or x.startswith("#item-") or x.startswith("#page-") for x in hrefs), hrefs[:5]
    assert 'lang="zh-CN"' in h and "<title>" in h


# ------------------------------------------------------------------ Q11 error boundaries

def test_q11_bad_artifact_and_errors(core, tmp_path):
    cards = _load(ARTIFACTS["cards"])
    qa = _load(ARTIFACTS["qa"])
    assert _fail(core, "preview-build", {"artifact": cards, "form_id": "longform"})["code"] == "NF-PRV-003"
    assert _fail(core, "preview-build", {"artifact": qa, "form_id": "ghost"})["code"] == "NF-PRV-002"
    b = copy.deepcopy(cards); b["deck_digest"] = "f" * 64
    assert _fail(core, "preview-build", {"artifact": b})["code"] == "NF-PRV-004"
    b = copy.deepcopy(cards); b["cards"][1]["title"] = "tampered"
    assert _fail(core, "preview-build", {"artifact": b})["code"] == "NF-PRV-004"
    assert _fail(core, "preview-build", {"artifact": {"schema": "nf-card-deck/1", "id": "x", "title": "x", "cards": [{"bad": 1}], "deck_digest": "a" * 64}})["code"] == "NF-PRV-004"
    bad = copy.deepcopy(cards); bad["cards"][0]["role"] = "bogus"; bad = _resign("cards", bad)
    assert _fail(core, "preview-build", {"artifact": bad})["code"] == "NF-PRV-005"
    assert _fail(core, "preview-build", {"artifact": {"schema": "nf-weird/1"}})["code"] == "NF-PRV-003"
    assert _fail(core, "preview-build", {})["code"] == "NF-PRV-001"
    root = tmp_path / "r"; root.mkdir()
    assert _fail(core, "preview-show", {"root": str(root), "artifact": {"kind": "card_deck", "id": "deck_0000000000000000"}})["code"] == "NF-PRV-006"
    assert _fail(core, "preview-show", {"root": str(root), "artifact": {"kind": "card_deck", "id": "../escape"}})["code"] == "NF-PRV-006"
    p = _build(core, "cards")
    v = _ok(core, "preview-verify", {"preview": {"schema": "nf-form-preview/1"}})
    assert v["valid"] is False and any(i["code"] == "NF-PRV-020" for i in v["issues"])
    assert _fail(core, "preview-source", {"preview": p})["code"] == "NF-PRV-024"


# ------------------------------------------------------------------ Q12 determinism / performance

def test_q12_determinism_and_perf_1000(core):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    qa = _load(ARTIFACTS["qa"])
    tmpl = qa["items"][0]
    big = copy.deepcopy(qa)
    items = []
    for i in range(1000):
        it = copy.deepcopy(tmpl)
        it["id"] = f"qa_{i:016x}"
        it["ordinal"] = i
        it["question"] = f"第 {i} 个问题：成本为什么下降？"
        it["answer"] = f"第 {i} 个答案：批处理与自动录入让成本下降 32%。"
        it["item_digest"] = f"{i:064x}"
        items.append(it)
    big["items"] = items
    big = _resign("qa", big)
    # 确定性
    a = _build(core, "qa", artifact=big)
    b = _build(core, "qa", artifact=big)
    assert a["preview_digest"] == b["preview_digest"] and a["id"] == b["id"]
    assert len(a["items"]) == 1000 and a["export_parity"]["aligned"] is True
    # 预热后 5 次取 p95（预算 4000ms；实测写入 §10）
    times = []
    for _ in range(6):
        t0 = time.perf_counter(); r = _build(core, "qa", artifact=big); times.append((time.perf_counter() - t0) * 1000)
        assert r["preview_digest"] == a["preview_digest"]
    ys = sorted(times); p95 = ys[int(0.95 * (len(ys) - 1))]
    perf_results.append(perf_gate.check_samples("v6_37_e2e.p95.p95", budget_ms=4000.0, metric="p95", samples_ms=[(p95)], environment=_perf_env))
    perf_gate.enforce(perf_results)


# ------------------------------------------------------------------ Q13 permissions / three surfaces

def test_q13_readonly_permissions_and_three_surfaces(core, tmp_path):
    reg = json.loads((REPO / "app/capability-registry.json").read_text(encoding="utf-8"))
    ents = {e["name"]: e for e in reg["entries"]}
    mcp = json.loads((REPO / "app/mcp-capability-tools.json").read_text(encoding="utf-8"))
    mtools = {t["name"]: t for t in (mcp.get("tools") or mcp.get("entries") or [])}
    tools_doc = json.loads((REPO / "app/nf-tools.json").read_text(encoding="utf-8"))
    opt = {o["name"]: o for o in tools_doc["ops"]}
    for name in OPS_READ:
        e = ents[name]
        assert e["annotations"]["readOnlyHint"] is True and e["consent_required"] is False
        assert e["side_effect"] == "none" and e["capability"] is None
        assert name in mtools and opt[name]["side_effect"] == "none"
    # 没有 preview 写 op
    assert not any(n.startswith("preview-") and n not in OPS_READ for n in ents)
    # CLI = core 同 preview_digest
    core_p = _build(core, "cards")
    cli_p = _cli_ok("preview", "build", str(ARTIFACTS["cards"]))
    assert cli_p["preview_digest"] == core_p["preview_digest"] and cli_p["id"] == core_p["id"]
    # 只读：root 字节在 show/verify/source 前后完全一致（export parity 只在系统临时目录）
    root = tmp_path / "ro-root"
    (root / "card-decks").mkdir(parents=True)
    deck = _load(ARTIFACTS["cards"])
    (root / "card-decks" / f"{deck['id']}.json").write_text(json.dumps(deck, ensure_ascii=False), encoding="utf-8")
    # 为预览来源建真实可读源文件（digest 与 deck source_refs 一致）→ show/verify 可得 fresh/valid
    _seed_sources_for_deck(root, deck)
    def snap():
        return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    before = snap()
    shown = _cli_ok("preview", "show", "--root", str(root), "--deck", deck["id"])
    assert shown["view"]["kind"] == "pages" and shown["artifact"]["path"] == f"card-decks/{deck['id']}.json"
    pf = tmp_path / "shown.json"; pf.write_text(json.dumps(shown, ensure_ascii=False), encoding="utf-8")
    v = _cli_ok("preview", "verify", str(pf), "--root", str(root))
    assert v["valid"] is True and v["stale"] is False
    s = _cli_ok("preview", "source", str(pf), "--anchor", shown["source_links"][1]["anchor"], "--root", str(root))
    assert s["resolved"] is True
    assert snap() == before, "只读 op 不得改 root 字节"
    # docx/未知 form CLI 错误码带 fix
    assert _cli_err("preview", "build", str(ARTIFACTS["cards"]), "--format", "docx")["code"] in ("NF-PRV-008", "NF-E-003")
    assert _cli_err("preview", "build", str(ARTIFACTS["cards"]), "--form", "ghost")["code"] == "NF-PRV-002"


# ------------------------------------------------------------------ Q14 accessibility / Studio static

def test_q14_accessibility_and_studio_static(core):
    lg = _build(core, "longform")
    ca = _build(core, "cards")
    qa = _build(core, "qa")
    for p in (lg, ca, qa):
        h = p["preview_html"]
        assert h.startswith("<!DOCTYPE html>") and 'lang="zh-CN"' in h and "<title>" in h
        assert 'id="preview-content"' in h and 'id="sources"' in h and 'aria-labelledby="sources-heading"' in h
        assert "<script" not in h.lower() and "javascript:" not in h.lower()
        assert "<h1" in h and "<h2" in h  # longform title h1; cards/qa headings
        assert "<p" in h
        assert 'class="src-link"' in h and 'href="#source-src_' in h
    assert 'class="card card-point"' in ca["preview_html"] and 'id="page-nav"' in ca["preview_html"]
    assert 'aria-label="第 1 页，共 2 页"' in ca["preview_html"] and 'data-page-index="0"' in ca["preview_html"]
    assert 'class="qa-list"' in qa["preview_html"] and "状态：" in qa["preview_html"] and 'data-resolved="false"' in qa["preview_html"]
    assert "待确认" in qa["preview_html"]
    # Studio 静态面
    app = REPO / "app/windows/src/NFStudio.App"
    core_dir = REPO / "app/windows/src/NFStudio.App.Core"
    svc = (core_dir / "FormPreviewService.cs").read_text(encoding="utf-8")
    xaml = (app / "Pages/FormPreviewPage.xaml").read_text(encoding="utf-8")
    cs = (app / "Pages/FormPreviewPage.xaml.cs").read_text(encoding="utf-8")
    for op in OPS_READ:
        assert op in svc, op
    for token in ("形态专用预览", "长文", "卡片", "分页", "问答", "回源"):
        assert token in xaml or token in cs, token
    for token in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey", "KeyDown", "TabIndex", "Foreground"):
        assert token in xaml or token in cs, token
    for token in ("LongformPanel", "CardsPanel", "QaPanel", "PageNavPanel", "SourceList", "Preview", "aligned", "mismatch"):
        assert token in xaml or token in cs, token
    assert "blocks" in cs and "pages" in cs and "list" in cs  # 按 view.kind 分支，不把卡片/问答当长文
    svc_app = (app / "AppServices.cs").read_text(encoding="utf-8")
    main = (app / "MainWindow.xaml").read_text(encoding="utf-8")
    main_cs = (app / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert "FormPreviewService" in svc_app and "FormPreviews" in svc_app
    assert "FormPreviewPage" in main_cs and "OnFormPreview" in main_cs
    assert "形态专用预览" in main and "OnFormPreview" in main
    # 本机 WinUI 构建/UI smoke/读屏实测未跑（§10 如实登记）；此测试仅静态面
    assert "未跑" in xaml or "未跑" in cs
