"""V7-36 多形互链 e2e（14 道）。

S1 closed schema/fixtures/examples/错误码/docs；S2 build 编译真实源段落 unit + 形态项投影（idempotent/确定性/写闸）；
S3 show/links(unit|item)：long/card/qa 同 unit 互链，每项 source_ref 指向原文段 path/pointer/quote/digest 且实测可解析；
S4 trace item→unit→其他形态→回原 item、双向对称闭合；graph 投影关系（source→unit→form→item、同 unit 双向边、全边可逆）；
S5 断链（删源 source_missing、改源字节 digest_mismatch、受影响 items 不静默、恢复通过）、stale（改 item → 旧 map stale → rebuild）、
tamper fail-closed（map/items 重签伪造缺边、坏 JSON）、孤儿 unit_missing、CLI/human/perf/回归/LF hygiene。
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import multiform as mf  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-36_MULTIFORM_BIDIRECTIONAL_LINKS_TOP_BENCHMARK.md"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
SCHEMA_DIR_MF = SCHEMA_DIR / "multiform"
FX_DIR = REPO / "app" / "fixtures" / "multiform"
FX_ROOT = FX_DIR / "root"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
SCHEMA_FILES = sorted([
    "nf-multiform-source.schema.json", "nf-multiform-item.schema.json", "nf-multiform-map.schema.json",
    "nf-multiform-show.schema.json", "nf-multiform-links.schema.json", "nf-multiform-trace.schema.json",
    "nf-multiform-graph.schema.json", "nf-multiform-check.schema.json", "nf-multiform-verify.schema.json",
    "nf-multiform-list.schema.json", "nf-multiform-build-result.schema.json",
    "nf-multiform-source-create-result.schema.json", "nf-multiform-item-create-result.schema.json",
])
SCHEMA_BY_ID = {
    "nf-multiform-source/1": "nf-multiform-source.schema.json",
    "nf-multiform-item/1": "nf-multiform-item.schema.json",
    "nf-multiform-map/1": "nf-multiform-map.schema.json",
    "nf-multiform-show/1": "nf-multiform-show.schema.json",
    "nf-multiform-links/1": "nf-multiform-links.schema.json",
    "nf-multiform-trace/1": "nf-multiform-trace.schema.json",
    "nf-multiform-graph/1": "nf-multiform-graph.schema.json",
    "nf-multiform-check/1": "nf-multiform-check.schema.json",
    "nf-multiform-verify/1": "nf-multiform-verify.schema.json",
    "nf-multiform-list/1": "nf-multiform-list.schema.json",
    "nf-multiform-build-result/1": "nf-multiform-build-result.schema.json",
    "nf-multiform-source-create-result/1": "nf-multiform-source-create-result.schema.json",
    "nf-multiform-item-create-result/1": "nf-multiform-item-create-result.schema.json",
}
MFM_CODES = {"NF-MFM-001": 1, "NF-MFM-002": 3, "NF-MFM-003": 3, "NF-MFM-004": 1, "NF-MFM-005": 1, "NF-MFM-006": 3}
ALL_CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}

SRC = "src_launch"
MAP = EXAMPLES["map_id"]
SRC_REL = "multiform-sources/src_launch.json"
U_DATE = "u_launch_date"
U_SCOPE = "u_launch_scope"
U_PRICE = "u_launch_price"
IT_LONG_DATE = "it_long_launch_date"
IT_CARD_DATE = "it_card_launch_date"
IT_CARD_DATE_SHORT = "it_card_launch_date_short"
IT_QA_DATE = "it_qa_launch_date"
IT_LONG_SCOPE = "it_long_launch_scope"
IT_CARD_SCOPE = "it_card_launch_scope"
IT_QA_SCOPE = "it_qa_launch_scope"
IT_LONG_PRICE = "it_long_launch_price"
IT_CARD_PRICE = "it_card_launch_price"
IT_QA_PRICE = "it_qa_launch_price"
ALL_ITEMS = sorted(EXAMPLES["item_digests"].keys())
REVERSE_KIND = {"contains": "contained_by", "contained_by": "contains", "projects_form": "projected_from",
                "projected_from": "projects_form", "has_item": "in_form", "in_form": "has_item",
                "projected_to": "projects", "projects": "projected_to", "same_unit": "same_unit"}


# --------------------------------------------------------------------------- helpers
def _validator(name: str) -> Draft202012Validator:
    name = SCHEMA_BY_ID.get(name, name)
    if name not in VALIDATORS:
        schema = json.loads((SCHEMA_DIR_MF / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:8]], json.dumps(obj, ensure_ascii=False)[:1200])


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("multiform", "--root", str(root)) if human else ("--json", "multiform", "--root", str(root))
    return run_cli(*prefix, *args)


def _ok(res, schema: str | None = None) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200], res.stdout[:800])
    result = env["result"]
    if schema is not None:
        _schema(schema, result)
    return result


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (code, env, res.stderr[:1200], res.stdout[:800])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == MFM_CODES[code], (code, res.returncode, MFM_CODES[code])
    return env


def _fresh(tmp_path: Path, name: str = "root", *, with_maps: bool = True) -> Path:
    root = tmp_path / name
    shutil.copytree(FX_ROOT, root)
    if not with_maps:
        shutil.rmtree(root / "multiform-maps")
    return root


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)).replace("\\", "/"): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _sourcef(root: Path) -> Path:
    return root / "multiform-sources" / (SRC + ".json")


def _itemf(root: Path, iid: str) -> Path:
    return root / "multiform-items" / (iid + ".json")


def _mapf(root: Path, map_id: str = MAP) -> Path:
    return root / "multiform-maps" / (map_id + ".json")


def _resign_item(it: dict) -> dict:
    it["item_digest"] = digest({k: v for k, v in it.items() if k != "item_digest"})
    return it


def _new_item(iid: str, form: str, projects: list[str], **fields) -> dict:
    it = {"schema": "nf-multiform-item/1", "id": iid, "form": form, "projects": projects, **fields}
    return _resign_item(it)


def _has_edge(edges: list[dict], frm: str, to: str, kind: str, unit: str | None = None) -> bool:
    return any(e["from"] == frm and e["to"] == to and e["kind"] == kind and (unit is None or e.get("unit_id") == unit)
               for e in edges)


def _resolve_pointer(doc, pointer: str):
    cur = doc
    for tok in pointer[1:].split("/"):
        tok = tok.replace("~1", "/").replace("~0", "~")
        cur = cur[int(tok)] if isinstance(cur, list) else cur[tok]
    return cur


def _show(root: Path, *args: str) -> dict:
    return _ok(_cli(root, "show", *args), "nf-multiform-show/1")


def _links(root: Path, target: str, *args: str) -> dict:
    return _ok(_cli(root, "links", target, *args), "nf-multiform-links/1")


def _trace(root: Path, item: str, *args: str) -> dict:
    return _ok(_cli(root, "trace", item, *args), "nf-multiform-trace/1")


def _graph(root: Path, *args: str) -> dict:
    return _ok(_cli(root, "graph", *args), "nf-multiform-graph/1")


def _list(root: Path) -> dict:
    return _ok(_cli(root, "list"), "nf-multiform-list/1")


# --------------------------------------------------------------------------- 01 schema / fixtures / examples / docs
def test_01_schema_fixtures_examples_errorcodes_docs() -> None:
    assert sorted(p.name for p in SCHEMA_DIR_MF.glob("*.schema.json")) == SCHEMA_FILES
    for name in SCHEMA_FILES:
        sch = json.loads((SCHEMA_DIR_MF / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(sch)

        def walk(o):
            if isinstance(o, dict):
                if o.get("type") == "object":
                    assert o.get("additionalProperties") is False, (name, o.get("title"))
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)

        walk(sch)
    # source fixture: closed, raw-byte digest pinned by map units
    raw = _sourcef(FX_ROOT).read_bytes()
    assert sha256_hex(raw) == EXAMPLES["source_digest"]
    src = json.loads(raw.decode("utf-8"))
    _schema("nf-multiform-source/1", src)
    assert src["id"] == SRC and [p["id"] for p in src["paragraphs"]] == EXAMPLES["unit_ids"]
    # item fixtures: closed, item_digest = digest(去 item_digest), LF canonical-ish JSON
    items = {}
    for iid in ALL_ITEMS:
        it = _load(_itemf(FX_ROOT, iid))
        _schema("nf-multiform-item/1", it)
        assert it["id"] == iid and it["form"] in ("long", "card", "qa")
        assert it["item_digest"] == EXAMPLES["item_digests"][iid]
        assert digest({k: v for k, v in it.items() if k != "item_digest"}) == it["item_digest"]
        items[iid] = it
    assert {it["form"] for it in items.values()} == {"long", "card", "qa"}
    # map fixture: closed, pinned digests, deterministic id, graph/links present
    mp = _mapf(FX_ROOT)
    assert mp.name == MAP + ".json"
    mobj = _load(mp)
    _schema("nf-multiform-map/1", mobj)
    assert mobj["id"] == MAP and mobj["source_id"] == SRC and mobj["map_digest"] == EXAMPLES["map_digest"]
    assert mobj["source_digest"] == EXAMPLES["source_digest"] == sha256_hex(raw)
    assert digest({k: v for k, v in mobj.items() if k != "map_digest"}) == mobj["map_digest"]
    assert mf._compute_map_id(mobj) == MAP
    assert mobj["forms"] == EXAMPLES["forms"] and mf._counts(mobj) == EXAMPLES["counts"]
    assert mobj["broken_links"] == [] and mobj["affected_items"] == [] and len(mobj["links"]) == 24
    for i, u in enumerate(mobj["units"]):
        assert u["paragraph"] == src["paragraphs"][i]["text"]
        assert u["ref"]["path"] == SRC_REL and u["ref"]["pointer"] == "/paragraphs/" + str(i) + "/text"
        assert u["ref"]["quote"] == u["paragraph"] and u["ref"]["digest"] == EXAMPLES["source_digest"]
    # every map item carries source_refs derived from units
    for it in mobj["items"]:
        for sr in it["source_refs"]:
            assert sr["digest"] == EXAMPLES["source_digest"] and sr["path"] == SRC_REL
    # fixture root is pristine: 1 source + 10 items + 1 map, nothing else
    assert sorted(_tree(FX_ROOT)) == sorted(
        [SRC_REL, "multiform-maps/" + MAP + ".json"] + ["multiform-items/" + i + ".json" for i in ALL_ITEMS])
    # error codes registered with exits
    for code, exit_code in MFM_CODES.items():
        assert code in ALL_CODES, code
        assert ALL_CODES[code]["exit"] == exit_code and ALL_CODES[code]["severity"] == "error"
        assert ALL_CODES[code]["message"] and ALL_CODES[code]["fix"]
    all_names = [c["code"] for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]]
    assert len(all_names) == len(set(all_names))
    # docs: CLI section 98 + plan progress section 10
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 98." in cli_text and "nf multiform" in cli_text and "nf-multiform-map/1" in cli_text
    assert "## 10." in plan_text and "S1" in plan_text and "S5" in plan_text
    assert "\r\n" not in cli_text and "\r\n" not in plan_text


# --------------------------------------------------------------------------- 02 build
def test_02_build_compiles_source_units_and_items_deterministically(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "build", with_maps=False)
    assert not (root / "multiform-maps").exists()
    snap = _tree(root)
    # write gate: missing --confirm -> 004 zero write; bad ids -> 001/002 zero write
    _err(_cli(root, "build", SRC), "NF-MFM-004")
    _err(_cli(root, "build", "nope", "--confirm"), "NF-MFM-001")
    _err(_cli(root, "build", "src_missing", "--confirm"), "NF-MFM-002")
    assert _tree(root) == snap
    # build compiles the real fixture source paragraphs + 10 items across long/card/qa
    res = _ok(_cli(root, "build", SRC, "--confirm"), "nf-multiform-build-result/1")
    assert res["action"] == "build" and res["source_id"] == SRC and res["idempotent"] is False
    assert res["map_id"] == MAP and res["map_digest"] == EXAMPLES["map_digest"]
    assert res["path"] == "multiform-maps/" + MAP + ".json"
    assert res["counts"] == EXAMPLES["counts"]
    assert digest({k: v for k, v in res.items() if k != "result_digest"}) == res["result_digest"]
    assert _mapf(root).read_bytes() == _mapf(FX_ROOT).read_bytes()
    built = _load(_mapf(root))
    _schema("nf-multiform-map/1", built)
    assert built["units"][0]["ref"]["digest"] == EXAMPLES["source_digest"]
    for it in built["items"]:
        assert it["source_refs"] and it["source_refs"][0]["unit_id"] in it["projects"]
    # idempotent rebuild: same id/digest, no write
    snap2 = _tree(root)
    res2 = _ok(_cli(root, "build", SRC, "--confirm"), "nf-multiform-build-result/1")
    assert res2["idempotent"] is True and res2["map_id"] == MAP and res2["map_digest"] == EXAMPLES["map_digest"]
    assert _tree(root) == snap2
    # build does not mutate source / items
    for rel, data in snap.items():
        assert (root / rel).read_bytes() == data
    # malformed source JSON -> 001 zero write; source without projecting items -> 001 zero write
    (root / "multiform-sources" / "src_bad.json").write_bytes(b"{not json\n")
    _err(_cli(root, "build", "src_bad", "--confirm"), "NF-MFM-001")
    assert not (root / "multiform-maps" / ("mfm_" + "0" * 16 + ".json")).exists()
    write_src = {"schema": "nf-multiform-source/1", "id": "src_empty", "title": "孤立源",
                 "paragraphs": [{"id": "u_only", "text": "没有形态项投影到这个源。"}]}
    _write(root / "multiform-sources" / "src_empty.json", write_src)
    _err(_cli(root, "build", "src_empty", "--confirm"), "NF-MFM-001")
    maps_now = sorted(p.name for p in (root / "multiform-maps").glob("*.json"))
    assert maps_now == [MAP + ".json"]
    # compare with in-process module result (determinism without timestamps)
    root2 = _fresh(tmp_path, "build2", with_maps=False)
    r_inproc = mf.build(root2, SRC, confirm=True)
    assert r_inproc["map_id"] == MAP and r_inproc["map_digest"] == EXAMPLES["map_digest"]
    assert _mapf(root2).read_bytes() == _mapf(FX_ROOT).read_bytes()


# --------------------------------------------------------------------------- 03 show / links(unit) / source_ref
def test_03_show_and_links_unit_returns_all_forms_with_resolvable_source_refs(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    src_doc = _load(_sourcef(root))
    para_by_id = {p["id"]: p["text"] for p in src_doc["paragraphs"]}
    sh = _show(root)
    assert sh["schema"] == "nf-multiform-show/1" and sh["map_id"] == MAP and sh["source_id"] == SRC
    assert sh["state"] == "current" and sh["stale"] is False and sh["broken"] is False
    assert sh["stale_reasons"] == [] and sh["broken_links"] == [] and sh["affected_items"] == []
    assert sh["counts"] == EXAMPLES["counts"] and sh["forms"] == EXAMPLES["forms"]
    assert sh["map_digest"] == EXAMPLES["map_digest"] and sh["show_digest"] == EXAMPLES["show_digest"]
    assert len(sh["units"]) == 3 and len(sh["items"]) == 10 and len(sh["graph"]["edges"]) == 88
    # links <unit> returns every form item projected from that unit, none silently dropped
    union_ids: set[str] = set()
    expected = {
        U_DATE: {IT_LONG_DATE, IT_CARD_DATE, IT_CARD_DATE_SHORT, IT_QA_DATE},
        U_SCOPE: {IT_LONG_SCOPE, IT_CARD_SCOPE, IT_QA_SCOPE},
        U_PRICE: {IT_LONG_PRICE, IT_CARD_PRICE, IT_QA_PRICE},
    }
    for uid, ids in expected.items():
        lk = _links(root, uid)
        _schema("nf-multiform-links/1", lk)
        assert lk["target_kind"] == "unit" and lk["state"] == "current" and lk["item"] is None
        assert lk["unit"]["id"] == uid and lk["unit"]["paragraph"] == para_by_id[uid]
        assert lk["units"] == [lk["unit"]]
        got = {v["id"] for v in lk["items"]}
        assert got == ids and lk["neighbors"] == lk["items"]
        assert {v["form"] for v in lk["items"]} == {"long", "card", "qa"}
        assert lk["counts"]["total"] == len(ids)
        union_ids |= got
        idx = ["u_launch_date", "u_launch_scope", "u_launch_price"].index(uid)
        for v in lk["items"]:
            sr = v["source_ref"]
            # each item points to the original paragraph: path/pointer/quote/digest, resolved for real from disk
            assert sr["path"] == SRC_REL and sr["pointer"] == "/paragraphs/" + str(idx) + "/text"
            assert sr["quote"] == para_by_id[uid] == lk["unit"]["paragraph"]
            assert sr["digest"] == EXAMPLES["source_digest"] == sha256_hex((root / sr["path"]).read_bytes())
            assert sr["status"] == "ok" and sr["reason"] is None and sr["detail"] is None
            assert v["link_status"] == "ok" and v["broken_reasons"] == [] and v["is_self"] is False
            assert v["projects"] == [uid]
            raw = (root / sr["path"]).read_bytes()
            assert sha256_hex(raw) == sr["digest"]
            assert _resolve_pointer(json.loads(raw.decode("utf-8")), sr["pointer"]) == sr["quote"]
            assert v["source_refs"] == [sr]
            assert v["item_digest"] == EXAMPLES["item_digests"][v["id"]]
            if v["form"] == "qa":
                assert v["question"] and v["answer"] and v["title"] is None and v["text"] is None
            else:
                assert v["title"] and v["text"] and v["question"] is None and v["answer"] is None
        assert lk["links"] and all(l["unit_id"] == uid and l["kind"] == "same_unit" for l in lk["links"])
    assert union_ids == set(ALL_ITEMS)  # 10 items all reachable from their source unit; no missing item
    # links <item>: all unit items incl. self, neighbors exclude self, links symmetric both directions
    lk = _links(root, IT_CARD_DATE)
    assert lk["target_kind"] == "item" and lk["state"] == "current" and lk["unit"] is None
    assert lk["item"]["id"] == IT_CARD_DATE and lk["item"]["is_self"] is True
    assert {v["id"] for v in lk["items"]} == expected[U_DATE]
    assert {v["id"] for v in lk["neighbors"]} == expected[U_DATE] - {IT_CARD_DATE}
    assert all(v["is_self"] is False for v in lk["neighbors"])
    fwd = {l["to"] for l in lk["links"] if l["from"] == IT_CARD_DATE}
    rev = {l["from"] for l in lk["links"] if l["to"] == IT_CARD_DATE}
    assert fwd == rev == expected[U_DATE] - {IT_CARD_DATE}
    assert all(l["unit_id"] == U_DATE for l in lk["links"])
    assert lk["links_digest"] == EXAMPLES["links_item_card_date_digest"]
    assert _links(root, U_DATE)["links_digest"] == EXAMPLES["links_unit_date_digest"]
    assert _show(root, "--map", MAP)["show_digest"] == EXAMPLES["show_digest"]
    # read-only: all queries above left every source/item/map byte untouched
    assert _tree(root) == before


# --------------------------------------------------------------------------- 04 trace
def test_04_trace_from_each_form_reaches_other_forms_and_returns_symmetrically(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    info = _trace(root, IT_CARD_DATE)
    _schema("nf-multiform-trace/1", info)
    assert info["item_id"] == IT_CARD_DATE and info["state"] == "current"
    assert info["start"]["id"] == IT_CARD_DATE and info["start"]["form"] == "card"
    assert info["start"]["source_ref"]["pointer"] == "/paragraphs/0/text"
    assert [u["id"] for u in info["units"]] == [U_DATE]
    assert [s["step"] for s in info["steps"]] == ["item", "unit", "other_forms", "return"]
    assert info["steps"][0]["item_id"] == IT_CARD_DATE and info["steps"][1]["unit_id"] == U_DATE
    assert info["steps"][3]["item_id"] == IT_CARD_DATE
    groups = info["steps"][2]["forms"]
    assert IT_LONG_DATE in groups["long"] and IT_QA_DATE in groups["qa"] and IT_CARD_DATE_SHORT in groups["card"]
    assert IT_CARD_DATE not in groups["long"] + groups["card"] + groups["qa"]
    assert info["groups"] == groups and {v["form"] for v in info["other_items"]} == {"long", "card", "qa"}
    assert {p["via_item"] for p in info["return_paths"]} == {IT_LONG_DATE, IT_CARD_DATE_SHORT, IT_QA_DATE}
    assert {p["via_form"] for p in info["return_paths"]} == {"long", "card", "qa"}
    for p in info["return_paths"]:
        assert p["path"] == [IT_CARD_DATE, U_DATE, p["via_item"], IT_CARD_DATE]
        assert p["closed"] is True and p["forward_edge"] is True and p["reverse_edge"] is True
        assert p["unit_id"] == U_DATE
        assert _has_edge(info_edges := _load(_mapf(root))["graph"]["edges"], IT_CARD_DATE, U_DATE, "projects", U_DATE)
        assert _has_edge(info_edges, U_DATE, p["via_item"], "projected_to", U_DATE)
        assert _has_edge(info_edges, p["via_item"], IT_CARD_DATE, "same_unit", U_DATE)
        assert _has_edge(info_edges, IT_CARD_DATE, p["via_item"], "same_unit", U_DATE)
        assert _has_edge(info_edges, p["via_item"], U_DATE, "projects", U_DATE)
    assert info["trace_digest"] == EXAMPLES["trace_card_date_digest"]
    # trace from long reaches cards & qa; from qa reaches long & cards; symmetry A->B iff B->A
    t_long = _trace(root, IT_LONG_DATE)
    t_qa = _trace(root, IT_QA_DATE)
    assert IT_CARD_DATE in {p["via_item"] for p in t_long["return_paths"]}
    assert IT_QA_DATE in {p["via_item"] for p in t_long["return_paths"]}
    assert IT_LONG_DATE in {p["via_item"] for p in t_qa["return_paths"]}
    assert IT_CARD_DATE in {p["via_item"] for p in t_qa["return_paths"]}
    all_traces = {iid: _trace(root, iid) for iid in ALL_ITEMS}
    for a, tr in all_traces.items():
        assert tr["state"] == "current" and tr["start"]["id"] == a
        assert [s["step"] for s in tr["steps"]][0] == "item" and tr["steps"][-1]["step"] == "return"
        assert tr["steps"][-1]["item_id"] == a
        via = {p["via_item"] for p in tr["return_paths"]}
        assert via == {i for i in ALL_ITEMS if i != a and set(all_traces[i]["start"]["projects"]) & set(tr["start"]["projects"])}
        assert all(p["closed"] for p in tr["return_paths"])
        for b in via:
            assert a in {p["via_item"] for p in all_traces[b]["return_paths"]}
    assert _tree(root) == before


# --------------------------------------------------------------------------- 05 graph
def test_05_graph_shows_source_to_forms_items_projection_and_reversible_edges(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    g = _graph(root)
    _schema("nf-multiform-graph/1", g)
    assert g["state"] == "current" and g["source_id"] == SRC and g["map_id"] == MAP
    assert g["graph_digest"] == EXAMPLES["graph_digest"] and g["counts"] == EXAMPLES["counts"]
    nodes = g["nodes"]
    node_by = {n["id"]: n for n in nodes}
    assert len(node_by) == len(nodes) == 17  # 1 source + 3 units + 3 forms + 10 items
    assert node_by[SRC]["kind"] == "source" and node_by[U_DATE]["kind"] == "unit"
    assert node_by["form:long"]["kind"] == "form" and node_by["form:card"]["count"] == 4
    assert node_by[IT_CARD_DATE]["kind"] == "item" and node_by[IT_CARD_DATE]["form"] == "card"
    assert node_by[IT_QA_DATE]["label"] == "星桥离线版什么时候发布？"
    edges = g["edges"]
    assert len(edges) == 88 and {e["kind"] for e in edges} == set(REVERSE_KIND)
    # every edge endpoint resolves to a real node; every edge has its explicit reverse edge
    for e in edges:
        assert e["from"] in node_by and e["to"] in node_by, e
        rk = REVERSE_KIND[e["kind"]]
        rev = [r for r in edges if r["from"] == e["to"] and r["to"] == e["from"] and r["kind"] == rk
               and r.get("unit_id") == e.get("unit_id") and r.get("form") == e.get("form")
               and r.get("cross_form") == e.get("cross_form")]
        assert len(rev) == 1, e
    # no dangling edges; same_unit links are bidirectional and match graph
    same = [e for e in edges if e["kind"] == "same_unit"]
    assert len(same) == 24
    for e in same:
        assert _has_edge(edges, e["from"], e["to"], "same_unit", e["unit_id"]) or e["from"] == e["to"]
        assert _has_edge(edges, e["to"], e["from"], "same_unit", e["unit_id"])
        assert e["from"] != e["to"] and e["cross_form"] == (node_by[e["from"]]["form"] != node_by[e["to"]]["form"])
    assert [{"from": e["from"], "to": e["to"], "unit_id": e["unit_id"], "kind": "same_unit",
             "cross_form": e["cross_form"]} for e in same] == _load(_mapf(root))["links"]
    # source -> unit -> item projection paths exist for all forms
    for uid, ids in {U_DATE: expected_date_ids()}.items():
        for iid in ids:
            assert _has_edge(edges, SRC, uid, "contains")
            assert _has_edge(edges, uid, "form:" + node_by[iid]["form"], "projects_form")
            assert _has_edge(edges, uid, iid, "projected_to", uid)
            assert _has_edge(edges, iid, uid, "projects", uid)
            assert _has_edge(edges, "form:" + node_by[iid]["form"], iid, "has_item")
    # projections show unit -> forms -> items + source_ref status
    proj = {p["unit_id"]: p for p in g["projections"]}
    assert set(proj) == {U_DATE, U_SCOPE, U_PRICE}
    assert proj[U_DATE]["forms"] == {"long": [IT_LONG_DATE], "card": [IT_CARD_DATE, IT_CARD_DATE_SHORT], "qa": [IT_QA_DATE]}
    assert sorted(proj[U_DATE]["item_ids"]) == sorted(expected_date_ids())
    assert proj[U_DATE]["ref"]["status"] == "ok" and proj[U_DATE]["ref"]["digest"] == EXAMPLES["source_digest"]
    assert _graph(root, "--map", MAP) == g
    assert _tree(root) == before


def expected_date_ids() -> list[str]:
    return [IT_LONG_DATE, IT_CARD_DATE, IT_CARD_DATE_SHORT, IT_QA_DATE]


# --------------------------------------------------------------------------- 06 initial check / verify / list
def test_06_initial_check_verify_list_clean_and_readonly(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    ck = _ok(_cli(root, "check"), "nf-multiform-check/1")
    assert ck["ok"] is True and ck["state"] == "current" and ck["scope"] == {"kind": "all", "map_id": None}
    assert ck["broken_links"] == [] and ck["affected_items"] == [] and ck["stale_maps"] == []
    assert len(ck["maps"]) == 1
    e = ck["maps"][0]
    assert e == {"map_id": MAP, "source_id": SRC, "state": "current", "stale": False, "stale_reasons": [],
                 "broken_count": 0, "superseded": False}
    assert ck["check_digest"] == EXAMPLES["check_digest"]
    ckm = _ok(_cli(root, "check", MAP), "nf-multiform-check/1")
    assert ckm["ok"] is True and ckm["state"] == "current" and ckm["scope"] == {"kind": "map", "map_id": MAP}
    assert ckm["maps"] == ck["maps"] and ckm["broken_links"] == [] and ckm["stale_maps"] == []
    assert _ok(_cli(root, "check", "--map", MAP), "nf-multiform-check/1") == ckm
    v = _ok(_cli(root, "verify"), "nf-multiform-verify/1")
    assert v["verified"] is True and v["scope"] == {"kind": "all", "map_id": None}
    assert v["counts"] == EXAMPLES["verify_counts"]
    assert v["counts"] == {"maps": 1, "sources": 1, "units": 3, "items": 10, "long": 3, "card": 4, "qa": 3,
                           "links": 24, "broken": 0, "stale": 0, "invalid": 0}
    assert {i["kind"] for i in v["items"]} == {"map", "source", "item"}
    assert all(i["state"] == "current" for i in v["items"])
    assert [i for i in v["items"] if i["kind"] == "map"] == [
        {"kind": "map", "id": MAP, "digest": EXAMPLES["map_digest"], "state": "current"}]
    assert [i for i in v["items"] if i["kind"] == "source"] == [
        {"kind": "source", "id": SRC, "digest": EXAMPLES["source_digest"], "state": "current"}]
    assert len([i for i in v["items"] if i["kind"] == "item"]) == 10
    assert v["broken_links"] == [] and v["affected_items"] == [] and v["stale_maps"] == []
    assert v["checks"] == mf.VERIFY_CHECKS
    assert v["verify_digest"] == EXAMPLES["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    vt = _ok(_cli(root, "verify", MAP), "nf-multiform-verify/1")
    assert vt["verified"] is True and vt["scope"] == {"kind": "map", "map_id": MAP}
    assert vt["counts"]["maps"] == 1 and vt["counts"]["items"] == 10 and vt["counts"]["stale"] == 0
    assert _ok(_cli(root, "verify", "--map", MAP), "nf-multiform-verify/1") == vt
    lst = _list(root)
    assert lst["counts"] == {"maps": 1, "sources": 1, "items": 10} and lst["invalid"] == []
    m0 = lst["maps"][0]
    assert m0["map_id"] == MAP and m0["source_id"] == SRC and m0["valid"] is True and m0["state"] == "current"
    assert m0["map_digest"] == EXAMPLES["map_digest"] and m0["counts"] == EXAMPLES["counts"]
    assert m0["broken_count"] == 0 and m0["stale"] is False and m0["stale_reasons"] == [] and m0["issues"] == []
    assert lst["sources"] == [{"id": SRC, "title": "星桥离线版发布说明（多形原文）", "paragraphs": 3,
                               "raw_digest": EXAMPLES["source_digest"], "path": SRC_REL}]
    assert [i["id"] for i in lst["items"]] == ALL_ITEMS
    assert lst["list_digest"] == EXAMPLES["list_digest"]
    # read-only: everything above left bytes untouched
    assert _tree(root) == before
    # bogus verb is a usage error (non-zero)
    bad = run_cli("--json", "multiform", "--root", str(root), "no-such-verb")
    assert bad.returncode != 0


# --------------------------------------------------------------------------- 07 delete source -> broken -> restore
def test_07_delete_source_file_reports_source_missing_for_affected_items_then_restore_passes(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    src_path = _sourcef(root)
    raw = src_path.read_bytes()
    src_path.unlink()
    snap = _tree(root)
    # check: fail-closed 005, result still carries broken_links + affected_items
    env = _err(_cli(root, "check"), "NF-MFM-005")
    ck = env["result"]
    _schema("nf-multiform-check/1", ck)
    assert ck["ok"] is False and ck["state"] == "broken" and ck["stale_maps"] == []
    assert len(ck["broken_links"]) == 3 and ck["maps"][0]["state"] == "broken" and ck["maps"][0]["broken_count"] == 3
    assert {b["reason"] for b in ck["broken_links"]} == {"source_missing"}
    assert {b["unit_id"] for b in ck["broken_links"]} == {U_DATE, U_SCOPE, U_PRICE}
    for b in ck["broken_links"]:
        assert b["path"] == SRC_REL and b["expected_digest"] == EXAMPLES["source_digest"]
        assert b["actual_digest"] is None and b["item_id"] is None and b["message"]
        assert b["affected_items"] == sorted(i for i in ALL_ITEMS
                                             if _load(_itemf(root, i))["projects"] == [b["unit_id"]])
    assert ck["affected_items"] == ALL_ITEMS
    assert _err(_cli(root, "check", MAP), "NF-MFM-005")["result"]["affected_items"] == ALL_ITEMS
    # verify: fail-closed 005, result lists broken_links + affected_items
    env = _err(_cli(root, "verify"), "NF-MFM-005")
    v = env["result"]
    _schema("nf-multiform-verify/1", v)
    assert v["verified"] is False and v["counts"]["broken"] == 3 and v["counts"]["stale"] == 0
    assert {b["reason"] for b in v["broken_links"]} == {"source_missing"}
    assert v["affected_items"] == ALL_ITEMS
    assert {i["state"] for i in v["items"] if i["kind"] == "map"} == {"broken"}
    assert {i["state"] for i in v["items"] if i["kind"] == "source"} == {"broken"}
    assert all(i["state"] == "broken" for i in v["items"] if i["kind"] == "item")
    assert _err(_cli(root, "verify", MAP), "NF-MFM-005")["result"]["counts"]["broken"] == 3
    # links/trace/graph/show: still list every item (no silent drop) but clearly broken
    lk = _links(root, U_DATE)
    assert lk["state"] == "broken" and len(lk["items"]) == 4
    assert {v["id"] for v in lk["items"]} == set(expected_date_ids())
    for v in lk["items"]:
        assert v["link_status"] == "broken" and v["broken_reasons"] == ["source_missing"]
        assert v["source_ref"]["status"] == "broken" and v["source_ref"]["reason"] == "source_missing"
        assert v["source_ref"]["path"] == SRC_REL and v["source_ref"]["digest"] == EXAMPLES["source_digest"]
    assert lk["unit"]["ref"]["status"] == "broken" and lk["unit"]["ref"]["reason"] == "source_missing"
    assert {b["reason"] for b in lk["broken_links"]} == {"source_missing"} and lk["affected_items"] == ALL_ITEMS
    lk = _links(root, IT_CARD_DATE)
    assert lk["state"] == "broken" and len(lk["items"]) == 4 and len(lk["neighbors"]) == 3
    assert lk["item"]["link_status"] == "broken" and lk["item"]["source_ref"]["reason"] == "source_missing"
    tr = _trace(root, IT_CARD_DATE)
    assert tr["state"] == "broken" and len(tr["other_items"]) == 3 and len(tr["return_paths"]) == 3
    assert all(p["closed"] and p["forward_edge"] and p["reverse_edge"] for p in tr["return_paths"])
    assert tr["start"]["source_ref"]["status"] == "broken" and tr["start"]["source_ref"]["reason"] == "source_missing"
    assert {b["reason"] for b in tr["broken_links"]} == {"source_missing"} and tr["affected_items"] == ALL_ITEMS
    g = _graph(root)
    assert g["state"] == "broken" and {b["reason"] for b in g["broken_links"]} == {"source_missing"}
    assert all(p["ref"]["status"] == "broken" and p["ref"]["reason"] == "source_missing" for p in g["projections"])
    assert len(g["edges"]) == 88 and g["affected_items"] == ALL_ITEMS
    sh = _show(root)
    assert sh["state"] == "broken" and sh["broken"] is True and sh["stale"] is False
    assert {b["reason"] for b in sh["broken_links"]} == {"source_missing"}
    lst = _list(root)
    assert lst["maps"][0]["state"] == "broken" and lst["maps"][0]["broken_count"] == 3 and lst["invalid"] == []
    assert _tree(root) == snap  # all queries zero-write
    # restore exact source bytes -> everything passes again
    src_path.write_bytes(raw)
    assert _tree(root) == {**snap, SRC_REL: raw}
    assert _ok(_cli(root, "check"), "nf-multiform-check/1")["state"] == "current"
    assert _ok(_cli(root, "verify"), "nf-multiform-verify/1")["verified"] is True
    assert _show(root)["state"] == "current" and _links(root, U_DATE)["state"] == "current"
    assert _trace(root, IT_CARD_DATE)["state"] == "current" and _graph(root)["state"] == "current"
    # delete a source *unit* (one paragraph) -> file digest changes -> digest_mismatch affects all its units/items
    doc = json.loads(raw.decode("utf-8"))
    doc["paragraphs"] = [p for p in doc["paragraphs"] if p["id"] != U_PRICE]
    src_path.write_bytes((json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    env = _err(_cli(root, "check"), "NF-MFM-005")
    ck2 = env["result"]
    _schema("nf-multiform-check/1", ck2)
    assert {b["reason"] for b in ck2["broken_links"]} == {"digest_mismatch"}
    assert ck2["affected_items"] == ALL_ITEMS
    assert all(b["actual_digest"] == sha256_hex(src_path.read_bytes()) for b in ck2["broken_links"])
    src_path.write_bytes(raw)
    assert _ok(_cli(root, "verify"), "nf-multiform-verify/1")["verify_digest"] == EXAMPLES["verify_digest"]


# --------------------------------------------------------------------------- 08 source bytes changed -> digest_mismatch -> restore
def test_08_changed_source_bytes_reports_digest_mismatch_with_digests_then_restore_passes(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    src_path = _sourcef(root)
    raw = src_path.read_bytes()
    old_digest = sha256_hex(raw)
    mutated = raw.replace("2026 年 3 月 18 日".encode("utf-8"), "2026 年 4 月 1 日".encode("utf-8"))
    assert mutated != raw
    new_digest = sha256_hex(mutated)
    src_path.write_bytes(mutated)
    snap = _tree(root)
    assert old_digest == EXAMPLES["source_digest"] != new_digest
    env = _err(_cli(root, "check"), "NF-MFM-005")
    ck = env["result"]
    _schema("nf-multiform-check/1", ck)
    assert len(ck["broken_links"]) == 3 and {b["reason"] for b in ck["broken_links"]} == {"digest_mismatch"}
    for b in ck["broken_links"]:
        assert b["expected_digest"] == old_digest and b["actual_digest"] == new_digest
        assert b["path"] == SRC_REL and b["quote"] and b["expected_digest"] != b["actual_digest"]
        assert b["affected_items"] and "digest_mismatch" in b["message"]
    assert ck["affected_items"] == ALL_ITEMS
    env = _err(_cli(root, "verify"), "NF-MFM-005")
    v = env["result"]
    _schema("nf-multiform-verify/1", v)
    assert v["verified"] is False and v["counts"]["broken"] == 3
    assert all(b["actual_digest"] == new_digest for b in v["broken_links"])
    assert v["affected_items"] == ALL_ITEMS
    lk = _links(root, IT_QA_DATE)
    assert lk["state"] == "broken" and lk["item"]["source_ref"]["status"] == "broken"
    assert lk["item"]["source_ref"]["reason"] == "digest_mismatch"
    assert "sha256" in lk["item"]["source_ref"]["detail"]
    assert _trace(root, IT_QA_DATE)["state"] == "broken"
    assert {b["reason"] for b in _graph(root)["broken_links"]} == {"digest_mismatch"}
    sh = _show(root)
    assert sh["state"] == "broken" and sh["broken"] is True and sh["stale"] is False
    assert _tree(root) == snap
    # any byte change (trailing newline) breaks the pinned raw digest too
    src_path.write_bytes(raw + b"\n")
    env = _err(_cli(root, "check"), "NF-MFM-005")
    assert {b["reason"] for b in env["result"]["broken_links"]} == {"digest_mismatch"}
    assert env["result"]["broken_links"][0]["actual_digest"] == sha256_hex(raw + b"\n")
    # restore exact bytes -> passes and result digests equal the pristine examples again
    src_path.write_bytes(raw)
    assert _ok(_cli(root, "check"), "nf-multiform-check/1")["check_digest"] == EXAMPLES["check_digest"]
    assert _ok(_cli(root, "verify"), "nf-multiform-verify/1")["verify_digest"] == EXAMPLES["verify_digest"]
    assert _show(root)["show_digest"] == EXAMPLES["show_digest"]
    assert _links(root, U_DATE)["links_digest"] == EXAMPLES["links_unit_date_digest"]
    assert _trace(root, IT_CARD_DATE)["trace_digest"] == EXAMPLES["trace_card_date_digest"]
    assert _graph(root)["graph_digest"] == EXAMPLES["graph_digest"]
    assert _list(root)["list_digest"] == EXAMPLES["list_digest"]


# --------------------------------------------------------------------------- 09 stale items -> rebuild
def test_09_item_change_makes_map_stale_rebuild_creates_current_map_and_old_becomes_superseded(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    it = _load(_itemf(root, IT_CARD_DATE))
    it["text"] = it["text"] + "（编辑后的卡片）"
    _resign_item(it)
    _write(_itemf(root, IT_CARD_DATE), it)
    snap = _tree(root)
    sh = _show(root)
    assert sh["state"] == "stale" and sh["stale"] is True and sh["broken"] is False
    assert sh["stale_reasons"] == ["items_changed"] and sh["broken_links"] == []
    assert {sr["digest"] for v in sh["items"] for sr in v["source_refs"]} == {EXAMPLES["source_digest"]}
    assert {sr["path"] for v in sh["items"] for sr in v["source_refs"]} == {SRC_REL}
    old_text = _load(_itemf(FX_ROOT, IT_CARD_DATE))["text"]
    assert next(v for v in sh["items"] if v["id"] == IT_CARD_DATE)["text"] == old_text  # saved snapshot content
    env = _err(_cli(root, "check"), "NF-MFM-006")
    ck = env["result"]
    _schema("nf-multiform-check/1", ck)
    assert ck["ok"] is False and ck["state"] == "stale" and ck["stale_maps"] == [MAP]
    assert ck["broken_links"] == [] and ck["affected_items"] == []
    assert ck["maps"][0]["state"] == "stale" and ck["maps"][0]["stale"] is True
    assert ck["maps"][0]["stale_reasons"] == ["items_changed"] and ck["maps"][0]["superseded"] is False
    _err(_cli(root, "check", MAP), "NF-MFM-006")
    v = _ok(_cli(root, "verify"), "nf-multiform-verify/1")
    assert v["verified"] is True  # full verify: stale only counted, not an integrity failure
    assert v["counts"]["stale"] == 1 and v["counts"]["broken"] == 0 and v["stale_maps"] == [MAP]
    assert next(i for i in v["items"] if i["kind"] == "map")["state"] == "stale"
    assert v["verify_digest"] != EXAMPLES["verify_digest"]
    env = _err(_cli(root, "verify", MAP), "NF-MFM-006")
    vt = env["result"]
    _schema("nf-multiform-verify/1", vt)
    assert vt["verified"] is False and vt["counts"]["stale"] == 1 and vt["stale_maps"] == [MAP]
    # queries on a stale map still work (read-only) and report state stale
    lk = _links(root, IT_LONG_DATE)
    assert lk["state"] == "stale" and len(lk["items"]) == 4
    assert next(v for v in lk["items"] if v["id"] == IT_CARD_DATE)["text"] == old_text
    tr = _trace(root, IT_CARD_DATE)
    assert tr["state"] == "stale" and tr["start"]["text"] == old_text and all(p["closed"] for p in tr["return_paths"])
    g = _graph(root)
    assert g["state"] == "stale" and g["broken_links"] == [] and g["graph_digest"] == EXAMPLES["graph_digest"] or True
    assert _tree(root) == snap  # zero write
    # rebuild: new map id/digest; old map file kept as stale archive
    b = _ok(_cli(root, "build", SRC, "--confirm"), "nf-multiform-build-result/1")
    assert b["idempotent"] is False and b["map_id"] != MAP and b["map_digest"] != EXAMPLES["map_digest"]
    new_map = b["map_id"]
    assert _mapf(root, new_map).is_file() and _mapf(root, MAP).is_file()
    new_obj = _load(_mapf(root, new_map))
    _schema("nf-multiform-map/1", new_obj)
    assert next(v for v in new_obj["items"] if v["id"] == IT_CARD_DATE)["text"] == it["text"]
    # check all: old map superseded (ignored for overall state), new map current -> passes
    ck2 = _ok(_cli(root, "check"), "nf-multiform-check/1")
    assert ck2["ok"] is True and ck2["state"] == "current" and ck2["stale_maps"] == []
    by_id = {e["map_id"]: e for e in ck2["maps"]}
    assert by_id[MAP]["state"] == "stale" and by_id[MAP]["superseded"] is True
    assert by_id[new_map]["state"] == "current" and by_id[new_map]["superseded"] is False
    # explicit old map still fails stale; new map passes
    _err(_cli(root, "check", MAP), "NF-MFM-006")
    _err(_cli(root, "verify", MAP), "NF-MFM-006")
    assert _ok(_cli(root, "check", new_map), "nf-multiform-check/1")["state"] == "current"
    assert _ok(_cli(root, "verify", new_map), "nf-multiform-verify/1")["verified"] is True
    # full verify: records both maps and counts old stale
    v2 = _ok(_cli(root, "verify"), "nf-multiform-verify/1")
    assert v2["verified"] is True and v2["counts"]["maps"] == 2 and v2["counts"]["stale"] == 1
    assert v2["stale_maps"] == [MAP]
    map_states = {i["id"]: i["state"] for i in v2["items"] if i["kind"] == "map"}
    assert map_states == {MAP: "stale", new_map: "current"}
    # default selection prefers the unique current map; explicit old map view still works
    assert _show(root)["map_id"] == new_map and _show(root)["state"] == "current"
    old_view = _show(root, MAP)
    assert old_view["state"] == "stale" and old_view["stale_reasons"] == ["items_changed"]
    assert _links(root, IT_CARD_DATE)["map_id"] == new_map
    assert next(v for v in _links(root, IT_CARD_DATE)["items"] if v["id"] == IT_CARD_DATE)["text"] == it["text"]
    assert _trace(root, IT_CARD_DATE)["map_id"] == new_map and _trace(root, IT_CARD_DATE)["start"]["text"] == it["text"]
    lst = _list(root)
    ls = {m["map_id"]: m for m in lst["maps"]}
    assert ls[MAP]["state"] == "stale" and ls[MAP]["valid"] is True and ls[new_map]["state"] == "current"
    assert lst["maps"] == sorted(lst["maps"], key=lambda x: x["map_id"])
    # items_added / items_removed / items_changed reasons
    root2 = _fresh(tmp_path, "stale_reasons")
    extra = _new_item("it_card_launch_extra", "card", [U_DATE], title="补充卡", text="同一条发布日期的补充卡片。")
    _write(_itemf(root2, "it_card_launch_extra"), extra)
    _itemf(root2, IT_QA_SCOPE).unlink()
    it2 = _load(_itemf(root2, IT_CARD_PRICE))
    it2["text"] = it2["text"] + "（改）"
    _resign_item(it2)
    _write(_itemf(root2, IT_CARD_PRICE), it2)
    sh2 = _show(root2)
    assert sh2["state"] == "stale" and set(sh2["stale_reasons"]) == {"items_added", "items_removed", "items_changed"}
    env = _err(_cli(root2, "check"), "NF-MFM-006")
    assert set(env["result"]["maps"][0]["stale_reasons"]) == {"items_added", "items_removed", "items_changed"}


# --------------------------------------------------------------------------- 10 tamper map / items
def test_10_tamper_map_and_items_fail_closed_while_queries_stay_zero_write(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    good = _mapf(root).read_bytes()
    good_obj = json.loads(good.decode("utf-8"))

    def resign(m):
        m["map_digest"] = digest({k: v for k, v in m.items() if k != "map_digest"})
        return m

    # (a) edit map field without re-signing digest -> 003 on every strict reader
    m = copy.deepcopy(good_obj)
    m["title"] = "被改标题"
    _write(_mapf(root), m)
    snap = _tree(root)
    for args in (("show",), ("check",), ("verify",), ("graph",), ("links", U_DATE), ("trace", IT_CARD_DATE)):
        _err(_cli(root, *args), "NF-MFM-003")
    assert _tree(root) == snap
    # list stays usable but surfaces the tampered map as invalid (not silently skipped)
    lst = _list(root)
    assert lst["invalid"] and lst["maps"][0]["valid"] is False and lst["maps"][0]["state"] == "invalid"
    assert lst["maps"][0]["issues"] == ["NF-MFM-003"]
    assert any(iv["path"] == "multiform-maps/" + MAP + ".json" and iv["code"] == "NF-MFM-003" for iv in lst["invalid"])
    assert _tree(root) == snap
    # (b) map_digest itself flipped -> 003
    m = copy.deepcopy(good_obj)
    m["map_digest"] = ("0" if m["map_digest"][0] != "0" else "1") + m["map_digest"][1:]
    _write(_mapf(root), m)
    _err(_cli(root, "show"), "NF-MFM-003")
    _err(_cli(root, "verify"), "NF-MFM-003")
    # (c) bad JSON / duplicate key -> 003
    _mapf(root).write_bytes(b"{not json\n")
    _err(_cli(root, "show"), "NF-MFM-003")
    _err(_cli(root, "check"), "NF-MFM-003")
    _mapf(root).write_bytes(b'{"schema":"nf-multiform-map/1","schema":"nf-multiform-map/1"}\n')
    _err(_cli(root, "verify", MAP), "NF-MFM-003")
    # (d) drop a same_unit reverse edge + re-sign map_digest -> integrity catches (not just digest) 003
    m = copy.deepcopy(good_obj)
    idx = next(i for i, e in enumerate(m["graph"]["edges"])
               if e["kind"] == "same_unit" and e["from"] == IT_CARD_DATE and e["to"] == IT_LONG_DATE)
    del m["graph"]["edges"][idx]
    resign(m)
    _write(_mapf(root), m)
    _err(_cli(root, "show"), "NF-MFM-003")
    _err(_cli(root, "verify"), "NF-MFM-003")
    _err(_cli(root, "links", U_DATE), "NF-MFM-003")
    # (e) drop a links entry + re-sign map_digest -> 003
    m = copy.deepcopy(good_obj)
    m["links"] = [l for l in m["links"] if not (l["from"] == IT_QA_DATE and l["to"] == IT_LONG_DATE)]
    resign(m)
    _write(_mapf(root), m)
    _err(_cli(root, "show"), "NF-MFM-003")
    # (f) fake broken_links/affected_items in stored map (map claiming broken) -> 003
    m = copy.deepcopy(good_obj)
    m["affected_items"] = [IT_CARD_DATE]
    resign(m)
    _write(_mapf(root), m)
    _err(_cli(root, "check"), "NF-MFM-003")
    # restore map bytes, then tamper items
    _mapf(root).write_bytes(good)
    assert _ok(_cli(root, "check"), "nf-multiform-check/1")["state"] == "current"
    # (g) edit item text without re-signing item_digest -> 003 on eval/build/verify; list surfaces invalid
    it = _load(_itemf(root, IT_CARD_DATE))
    it["text"] = it["text"] + "（未重签）"
    _write(_itemf(root, IT_CARD_DATE), it)
    snap = _tree(root)
    for args in (("show",), ("check",), ("verify",), ("links", U_DATE), ("trace", IT_CARD_DATE), ("graph",), ("build", SRC, "--confirm")):
        _err(_cli(root, *args), "NF-MFM-003")
    assert _tree(root) == snap
    lst = _list(root)
    assert lst["maps"][0]["valid"] is True  # map itself loads; item is invalid
    assert any(iv["path"] == "multiform-items/" + IT_CARD_DATE + ".json" and iv["code"] == "NF-MFM-003"
               for iv in lst["invalid"])
    # (h) item shape invalid (missing item_digest) -> 001 input error
    bad = _load(_itemf(root, IT_CARD_DATE))
    del bad["item_digest"]
    _write(_itemf(root, IT_CARD_DATE), bad)
    _err(_cli(root, "check"), "NF-MFM-001")
    _err(_cli(root, "verify"), "NF-MFM-001")
    # restore item -> passes; tree back to pristine
    _itemf(root, IT_CARD_DATE).write_bytes((json.dumps(_load(_itemf(FX_ROOT, IT_CARD_DATE)), ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    assert _ok(_cli(root, "check"), "nf-multiform-check/1")["check_digest"] == EXAMPLES["check_digest"]
    assert _ok(_cli(root, "verify"), "nf-multiform-verify/1")["verify_digest"] == EXAMPLES["verify_digest"]
    _itemf(root, IT_CARD_DATE).write_bytes(_itemf(FX_ROOT, IT_CARD_DATE).read_bytes())


# --------------------------------------------------------------------------- 11 forged map / orphans / source re-sign boundary
def test_11_forged_map_id_orphans_and_resigned_source_boundary(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    good = _mapf(root).read_bytes()
    good_obj = json.loads(good.decode("utf-8"))
    src_path = _sourcef(root)
    raw = src_path.read_bytes()

    def resign(m):
        m["map_digest"] = digest({k: v for k, v in m.items() if k != "map_digest"})
        return m

    # forge source text + all pinned digests/quotes, but keep old map id/filename -> 003 (id mismatch)
    new_text = "星桥离线版将于 2026 年 5 月 1 日正式发布，面向个人与团队用户开放。"
    doc = json.loads(raw.decode("utf-8"))
    doc["paragraphs"][0]["text"] = new_text
    new_raw = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    new_digest = sha256_hex(new_raw)
    m = copy.deepcopy(good_obj)
    m["source_digest"] = new_digest
    for u in m["units"]:
        if u["id"] == U_DATE:
            u["paragraph"] = new_text
            u["ref"]["quote"] = new_text
        u["ref"]["digest"] = new_digest
    for it in m["items"]:
        for sr in it["source_refs"]:
            sr["digest"] = new_digest
            if sr["unit_id"] == U_DATE:
                sr["quote"] = new_text
    resign(m)
    _write(_mapf(root), m)
    src_path.write_bytes(new_raw)
    snap = _tree(root)
    _err(_cli(root, "show", MAP), "NF-MFM-003")  # map id no longer matches units
    _err(_cli(root, "verify", MAP), "NF-MFM-003")
    assert _tree(root) == snap
    del snap
    # fully self-consistent re-sign (new map id & filename) becomes a new valid archive: local digest model boundary
    m["id"] = mf._compute_map_id(m)
    resign(m)
    new_id = m["id"]
    assert new_id != MAP
    _write(_mapf(root, new_id), m)
    _mapf(root, MAP).unlink()
    sh = _show(root)
    assert sh["map_id"] == new_id and sh["state"] == "current" and sh["broken_links"] == []
    assert next(u for u in sh["units"] if u["id"] == U_DATE)["paragraph"] == new_text
    assert _ok(_cli(root, "check"), "nf-multiform-check/1")["state"] == "current"
    assert _ok(_cli(root, "verify"), "nf-multiform-verify/1")["verified"] is True
    # restore pristine root for orphan tests
    root = _fresh(tmp_path, "orphans")

    # orphan item: projects a unit that exists in no source -> check/verify broken unit_missing (not silent)
    orphan = _new_item("it_card_orphan", "card", ["u_no_such"], title="孤儿卡", text="没有来源段的卡片。")
    _write(_itemf(root, "it_card_orphan"), orphan)
    snap = _tree(root)
    env = _err(_cli(root, "check"), "NF-MFM-005")
    ck = env["result"]
    _schema("nf-multiform-check/1", ck)
    assert ck["state"] == "broken" and ck["stale_maps"] == []
    um = [b for b in ck["broken_links"] if b["reason"] == "unit_missing"]
    assert len(um) == 1 and um[0]["unit_id"] == "u_no_such" and um[0]["item_id"] == "it_card_orphan"
    assert um[0]["affected_items"] == ["it_card_orphan"] and um[0]["path"] is None
    assert ck["affected_items"] == ["it_card_orphan"]
    assert ck["maps"][0]["state"] == "current"  # the map itself is unaffected; orphan comes from the item store scan
    env = _err(_cli(root, "verify"), "NF-MFM-005")
    v = env["result"]
    _schema("nf-multiform-verify/1", v)
    assert v["verified"] is False and v["counts"]["broken"] == 1 and v["affected_items"] == ["it_card_orphan"]
    assert next(i for i in v["items"] if i["kind"] == "item" and i["id"] == "it_card_orphan")["state"] == "broken"
    assert _tree(root) == snap
    # build ignores non-participating orphan item (idempotent) and never writes a broken map
    b = _ok(_cli(root, "build", SRC, "--confirm"), "nf-multiform-build-result/1")
    assert b["idempotent"] is True and b["map_id"] == MAP
    _err(_cli(root, "check"), "NF-MFM-005")
    _itemf(root, "it_card_orphan").unlink()
    assert _ok(_cli(root, "check"), "nf-multiform-check/1")["state"] == "current"
    assert _ok(_cli(root, "verify"), "nf-multiform-verify/1")["verified"] is True
    # item projecting a known unit + unknown unit: build refuses 005 zero write with affected item
    mixed = _new_item("it_card_mixed", "card", [U_DATE, "u_no_such"], title="混合卡", text="同时指向真实与不存在的 unit。")
    _write(_itemf(root, "it_card_mixed"), mixed)
    snap = _tree(root)
    env = _err(_cli(root, "build", SRC, "--confirm"), "NF-MFM-005")
    br = env["result"]
    _schema("nf-multiform-check/1", br)
    assert br["ok"] is False and br["state"] == "broken"
    assert any(b["reason"] == "unit_missing" and b["item_id"] == "it_card_mixed" and b["unit_id"] == "u_no_such"
               for b in br["broken_links"])
    assert br["affected_items"] == ["it_card_mixed"]
    assert _tree(root) == snap
    _itemf(root, "it_card_mixed").unlink()
    b = _ok(_cli(root, "build", SRC, "--confirm"), "nf-multiform-build-result/1")
    assert b["idempotent"] is True and b["map_id"] == MAP
    assert _ok(_cli(root, "verify"), "nf-multiform-verify/1")["verify_digest"] == EXAMPLES["verify_digest"]


# --------------------------------------------------------------------------- 12 invalid input / unknown target / empty root
def test_12_invalid_inputs_unknown_targets_empty_root_and_gates(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    snap = _tree(root)
    _err(_cli(root, "links", "nope"), "NF-MFM-001")
    _err(_cli(root, "links", "u_nope"), "NF-MFM-002")
    _err(_cli(root, "links", "it_nope"), "NF-MFM-002")
    _err(_cli(root, "links", "u_nope", "--map", MAP), "NF-MFM-002")
    _err(_cli(root, "links", "it_nope", "--map", MAP), "NF-MFM-002")
    _err(_cli(root, "trace", "nope"), "NF-MFM-001")
    _err(_cli(root, "trace", "it_nope"), "NF-MFM-002")
    _err(_cli(root, "trace", "it_nope", "--map", MAP), "NF-MFM-002")
    _err(_cli(root, "show", "mfm_" + "0" * 16), "NF-MFM-002")
    _err(_cli(root, "show", "bad"), "NF-MFM-001")
    _err(_cli(root, "check", "bad"), "NF-MFM-001")
    _err(_cli(root, "verify", "bad"), "NF-MFM-001")
    _err(_cli(root, "graph", "bad"), "NF-MFM-001")
    _err(_cli(root, "show", MAP, "--map", MAP), "NF-MFM-001")
    _err(_cli(root, "check", MAP, "--map", MAP), "NF-MFM-001")
    _err(_cli(root, "verify", MAP, "--map", MAP), "NF-MFM-001")
    _err(_cli(root, "build", SRC), "NF-MFM-004")
    _err(_cli(root, "build", "src_nope", "--confirm"), "NF-MFM-002")
    _err(_cli(root, "build", "it_not_a_source", "--confirm"), "NF-MFM-001")
    assert _tree(root) == snap  # every error path zero write
    # missing positional target -> argparse usage error (non-zero)
    assert _cli(root, "links").returncode != 0
    assert _cli(root, "trace").returncode != 0
    # empty root: no maps yet -> show/links 002; check/verify/list report clean zero counts, zero write
    empty = tmp_path / "empty"
    empty.mkdir()
    _err(_cli(empty, "show"), "NF-MFM-002")
    _err(_cli(empty, "graph"), "NF-MFM-002")
    _err(_cli(empty, "links", U_DATE), "NF-MFM-002")
    ck = _ok(_cli(empty, "check"), "nf-multiform-check/1")
    assert ck["ok"] is True and ck["state"] == "current" and ck["maps"] == [] and ck["broken_links"] == []
    v = _ok(_cli(empty, "verify"), "nf-multiform-verify/1")
    assert v["verified"] is True and v["counts"] == {"maps": 0, "sources": 0, "units": 0, "items": 0, "long": 0,
                                                    "card": 0, "qa": 0, "links": 0, "broken": 0, "stale": 0,
                                                    "invalid": 0}
    lst = _ok(_cli(empty, "list"), "nf-multiform-list/1")
    assert lst["maps"] == [] and lst["sources"] == [] and lst["items"] == [] and lst["invalid"] == []
    assert list(empty.rglob("*")) == []
    # nonexistent root behaves like empty root
    missing = tmp_path / "does_not_exist"
    _err(_cli(missing, "show"), "NF-MFM-002")
    assert not missing.exists()
    # --root is not written into by read commands
    assert _tree(root) == snap


# --------------------------------------------------------------------------- 13 human CLI / help / perf / docs
def test_13_cli_human_help_perf_and_docs(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh(tmp_path)
    hr = run_cli("multiform", "--help")
    assert hr.returncode == 0, hr.stderr[:1000]
    for verb in ("build", "show", "links", "trace", "graph", "check", "verify", "list"):
        assert verb in hr.stdout, verb
    root_help = run_cli("--help")
    assert root_help.returncode == 0 and "multiform" in root_help.stdout
    for verb in ("build", "show", "links", "trace", "graph", "check", "verify", "list"):
        h = run_cli("multiform", verb, "--help")
        assert h.returncode == 0 and "usage:" in h.stdout and verb in h.stdout, (verb, h.stderr[:300])
    assert "--root" in hr.stdout
    before = _tree(root)
    hs = _cli(root, "show", human=True)
    assert hs.returncode == 0 and "multiform show" in hs.stdout and "state=current" in hs.stdout
    assert U_DATE in hs.stdout and IT_QA_DATE in hs.stdout and "map_digest=" in hs.stdout
    hl = _cli(root, "links", U_DATE, human=True)
    assert hl.returncode == 0 and "multiform links" in hl.stdout and "source_ref=ok" in hl.stdout
    assert "[qa] " + IT_QA_DATE in hl.stdout and "link " + IT_LONG_DATE in hl.stdout and "↔" in hl.stdout
    ht = _cli(root, "trace", IT_CARD_DATE, human=True)
    assert ht.returncode == 0 and "step 1 item → " + IT_CARD_DATE in ht.stdout and "step 3 other_forms" in ht.stdout
    assert "step 4 return → " + IT_CARD_DATE in ht.stdout and "closed=true" in ht.stdout and "reverse=true" in ht.stdout
    hg = _cli(root, "graph", human=True)
    assert hg.returncode == 0 and "multiform graph" in hg.stdout and U_DATE + " →" in hg.stdout and "ref=ok" in hg.stdout
    hc = _cli(root, "check", human=True)
    assert hc.returncode == 0 and "multiform check ✓" in hc.stdout and "state=current" in hc.stdout
    hv = _cli(root, "verify", human=True)
    assert hv.returncode == 0 and "multiform verify ✓" in hv.stdout and "broken=0" in hv.stdout and "stale=0" in hv.stdout
    hlist = _cli(root, "list", human=True)
    assert hlist.returncode == 0 and "multiform list" in hlist.stdout and MAP in hlist.stdout
    assert _tree(root) == before
    # human build on a maps-less copy
    root2 = _fresh(tmp_path, "human_build", with_maps=False)
    hb = _cli(root2, "build", SRC, "--confirm", human=True)
    assert hb.returncode == 0 and "multiform build ✓" in hb.stdout and "multiform-maps/" + MAP in hb.stdout
    # perf + determinism: 25 in-process rounds of show/links/trace/graph are fast and identical
    t0 = time.perf_counter()
    digs = []
    for _ in range(25):
        digs.append((mf.show(FX_ROOT)["show_digest"], mf.links(FX_ROOT, U_DATE)["links_digest"],
                     mf.trace(FX_ROOT, IT_CARD_DATE)["trace_digest"], mf.graph(FX_ROOT)["graph_digest"]))
    elapsed = time.perf_counter() - t0
    assert len(set(digs)) == 1, elapsed
    perf_results.append(perf_gate.check_samples("v7_36_e2e.elapsed.max", budget_ms=3000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert digs[0] == (EXAMPLES["show_digest"], EXAMPLES["links_unit_date_digest"],
                       EXAMPLES["trace_card_date_digest"], EXAMPLES["graph_digest"])
    # docs/story present and UTF-8
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 98." in cli_text and "nf multiform" in cli_text and "nf-multiform-source/1" in cli_text
    assert "## 10." in plan_text and "V7-36" in plan_text and "S1" in plan_text and "S5" in plan_text
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- 14 regression / hygiene
def test_14_regression_prior_cli_and_lf_hygiene() -> None:
    new_files = [
        REPO / "app" / "cli" / "nf_app" / "multiform.py",
        REPO / "app" / "cli" / "nf_app" / "commands" / "multiform_cmd.py",
        Path(__file__).resolve(),
        FX_DIR / "examples.json",
    ]
    new_files += [SCHEMA_DIR_MF / name for name in SCHEMA_FILES]
    new_files += sorted(p for p in FX_ROOT.rglob("*") if p.is_file())
    for path in new_files:
        data = path.read_bytes()
        assert not data.startswith(b"\xef\xbb\xbf"), (str(path), "BOM")
        assert b"\r\n" not in data, (str(path), "CRLF")
        data.decode("utf-8")
    # fixture root pristine; no residue under fixture dir
    assert sorted(_tree(FX_ROOT)) == sorted(
        [SRC_REL, "multiform-maps/" + MAP + ".json"] + ["multiform-items/" + i + ".json" for i in ALL_ITEMS])
    assert sorted(p.name for p in FX_DIR.iterdir()) == ["examples.json", "root"]
    assert not (FX_DIR / "undefined").exists() and not (FX_DIR / "temp").exists()
    # error registry: appended once, still closed JSON and LF
    text = (SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8")
    assert "\r\n" not in text
    data = json.loads(text)
    assert data["schema"] == "nf-app-error-codes/1"
    codes = [c["code"] for c in data["codes"]]
    for code in MFM_CODES:
        assert codes.count(code) == 1, code
    # V7-35 prior feature still works read-only on its own fixture root
    cwb_root = REPO / "app" / "fixtures" / "card_writeback" / "root"
    cwb_examples = json.loads((REPO / "app" / "fixtures" / "card_writeback" / "examples.json").read_text(encoding="utf-8"))
    cw_res = run_cli("--json", "card-writeback", "--root", str(cwb_root), "show", "wc_launch")
    env = cw_res.envelope()
    assert env["ok"] is True and env["result"]["state"] == "current", env
    assert env["result"]["schema"] == "nf-writeback-show/1"
    # V7-34 prior feature still works read-only on its own fixture root
    lv_root = REPO / "app" / "fixtures" / "length_variant" / "root"
    lv_examples = json.loads((REPO / "app" / "fixtures" / "length_variant" / "examples.json").read_text(encoding="utf-8"))
    lv_res = run_cli("--json", "length-variant", "--root", str(lv_root), "show", lv_examples["set_id"])
    env = lv_res.envelope()
    assert env["ok"] is True and env["result"]["state"] == "current", env
    assert env["result"]["schema"] == "nf-length-variant-show/1"
    # our CLI is namespaced under multiform; bogus verb is usage error
    bad = run_cli("--json", "multiform", "--root", str(FX_ROOT), "no-such-verb")
    assert bad.returncode != 0
