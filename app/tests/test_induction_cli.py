"""V6-12 样例→做法反推向导：CLI 真源（样张 → 归一 AST → 候选 → 改弃 → check 同形 → apply 入库）。

14 道检验题逐条对应 test_q1..test_q14；反例（空/坏/异构/重复样例、篡改、不匹配、覆盖、缺件、
重名、未确认、路径逃逸等）都走真 core/CLI 路径，不用 mock。Studio UI 另见 test_q14 的静态契约
（WinUI UI smoke/读屏未跑如实登记在方案 §10）。
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import jsonschema

from conftest import REPO, run_cli

sys.path.insert(0, str(REPO / "app" / "cli"))
from nf_app import core as ncore  # noqa: E402
from nf_app.canonical import digest as dg  # noqa: E402

INDUCTION_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-recipe-induction.schema.json").read_text(encoding="utf-8"))
CHECK_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-recipe-induction-check.schema.json").read_text(encoding="utf-8"))
RECIPE_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-recipe.schema.json").read_text(encoding="utf-8"))
SPEC_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-md-spec.schema.json").read_text(encoding="utf-8"))
TEMPLATE_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-template.schema.json").read_text(encoding="utf-8"))
GRAPH_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-pipeline-graph-v2.schema.json").read_text(encoding="utf-8"))

A_TEXT = "# 周报\n\n## 概述\n核心术语：北极星指标（NSM）已上线。\n\n## 风险\n- 风险一\n- 风险二\n"
B_TEXT = "# 周报\n\n## 概述\n核心术语：北极星指标（NSM）待复盘。\n\n## 风险\n- 风险三\n- 风险四\n"
A_PARA = "核心术语：北极星指标（NSM）已上线。"
B_PARA = "核心术语：北极星指标（NSM）待复盘。"


def ok_env(res):
    env = res.envelope()
    assert env["exit"] == 0 and env["ok"] is True, (env, res.stderr[:1500])
    return env["result"]


def fail_env(res, code=None):
    env = res.envelope()
    assert env["ok"] is False and env["exit"] != 0, env
    if code is not None:
        assert env["error"]["code"] == code, env["error"]
    return env


def write_pair(base: Path, a: str = A_TEXT, b: str = B_TEXT):
    base.mkdir(parents=True, exist_ok=True)
    pa, pb = base / "a.md", base / "b.md"
    pa.write_bytes(a.encode("utf-8"))
    pb.write_bytes(b.encode("utf-8"))
    return pa, pb


def start(root, *paths, title=None):
    args = ["recipe", "induce", "start", *[str(p) for p in paths], "--root", str(root)]
    if title:
        args += ["--title", title]
    return ok_env(run_cli(*args, "--json"))


def show(root, rid):
    return ok_env(run_cli("recipe", "induce", "show", rid, "--root", str(root), "--json"))


def accept(root, rid, *cids):
    return ok_env(run_cli("recipe", "induce", "accept", rid, *cids, "--root", str(root), "--json"))


def reject(root, rid, *cids):
    return ok_env(run_cli("recipe", "induce", "reject", rid, *cids, "--root", str(root), "--json"))


def edit(root, rid, cid, *extra):
    return ok_env(run_cli("recipe", "induce", "edit", rid, cid, "--root", str(root), *extra, "--json"))


def edit_fail(root, rid, cid, code, *extra):
    return fail_env(run_cli("recipe", "induce", "edit", rid, cid, "--root", str(root), *extra, "--json"), code)


def check_env(root, rid, *extra):
    return run_cli("recipe", "induce", "check", rid, "--root", str(root), *extra, "--json")


def check_ok(root, rid, *extra):
    return ok_env(check_env(root, rid, *extra))


def apply_env(root, rid, *extra):
    return run_cli("recipe", "induce", "apply", rid, "--root", str(root), *extra, "--json")


def apply_ok(root, rid, *extra):
    return ok_env(apply_env(root, rid, "--confirm", *extra))


def accept_kinds(root, rid, draft, kinds=("structure", "slot"), skip=()):
    cids = [c["cid"] for c in draft["candidates"] if c["kind"] in kinds and c["cid"] not in skip]
    if cids:
        return accept(root, rid, *cids)
    return draft


def prepare_verified(tmp_path: Path, tag: str = "p", *, accept_extra=(), reject_cids=(), edit_args=()):
    sam = tmp_path / tag / "samples"
    pa, pb = write_pair(sam)
    root = tmp_path / tag / "root"
    d = start(root, pa, pb)
    rid = d["id"]
    d = accept_kinds(root, rid, d)
    for cid in accept_extra:
        d = accept(root, rid, cid)
    if reject_cids:
        d = reject(root, rid, *reject_cids)
    rep = check_ok(root, rid)
    assert rep["ok"] is True and rep["verdict"] == "verified"
    return {"root": root, "rid": rid, "report": rep, "draft": show(root, rid), "pa": pa, "pb": pb, "sample_base": sam}


def snapshot(root: Path) -> dict:
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def read_json_file(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


# ============================================================ schema 与词表
def test_schema_vocab_and_core_outputs_are_schema_valid(tmp_path: Path):
    for name, schema in (("nf-recipe-induction", INDUCTION_SCHEMA), ("nf-recipe-induction-check", CHECK_SCHEMA)):
        jsonschema.Draft202012Validator.check_schema(schema)
        assert schema["$id"] == "https://ninfenz.dev/app/schema/" + name + ".schema.json"
        assert schema["additionalProperties"] is False
    cand = INDUCTION_SCHEMA["$defs"]["candidate"]
    assert set(cand["properties"]["kind"]["enum"]) == {"structure", "slot", "constraint", "term"}
    assert set(cand["properties"]["status"]["enum"]) == {"proposed", "accepted", "edited", "rejected"}
    codes = {c["code"]: c for c in json.loads((REPO / "app" / "schema" / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for i in range(1, 13):
        assert "NF-IND-%03d" % i in codes, i
        assert codes["NF-IND-%03d" % i]["fix"].strip()
    pa, pb = write_pair(tmp_path / "samples")
    root = tmp_path / "root"
    d = start(root, pa, pb)
    jsonschema.Draft202012Validator(INDUCTION_SCHEMA).validate(d)
    kinds = {c["kind"] for c in d["candidates"]}
    assert kinds == {"structure", "slot", "constraint", "term"}
    assert all(c["status"] == "proposed" for c in d["candidates"])
    body = {k: v for k, v in d.items() if k not in ("induction_digest", "state")}
    assert dg(body) == d["induction_digest"]
    d1 = start(tmp_path / "root1", pa)
    jsonschema.Draft202012Validator(INDUCTION_SCHEMA).validate(d1)
    assert d1["samples"][0]["sid"] == "S1"


# ============================================================ 题 1 归一/输入校验
def test_q1_normalize_and_input_gate(tmp_path: Path):
    sam = tmp_path / "sam"
    sam.mkdir()
    pa = sam / "a.md"
    pa.write_bytes(A_TEXT.encode("utf-8"))
    root = tmp_path / "root"
    d = start(root, pa)
    assert d["samples"][0]["format"] == "markdown"
    s = d["samples"][0]
    assert s["sid"] == "S1" and s["name"] == "a.md"
    assert s["source_digest"] == hashlib.sha256(A_TEXT.encode("utf-8")).hexdigest()
    assert s["ast_digest"] == dg(s["ast"])
    assert s["block_count"] == len(s["ast"]) == 5
    assert [b["t"] for b in s["ast"]] == ["Header", "Header", "Para", "Header", "BulletList"]
    assert s["ast"][0]["level"] == 1 and s["ast"][0]["text"] == "周报"
    assert s["ast"][1]["level"] == 2 and s["ast"][1]["text"] == "概述"
    assert s["ast"][2]["text"] == A_PARA
    assert s["ast"][4]["items"] == [{"text": "风险一"}, {"text": "风险二"}]

    sdir = ncore.call_ok("sdir-import", {"markdown": A_TEXT, "created_at": "2026-12-16T00:00:00Z",
                                         "source": {"name": "a.md", "mime": "text/markdown"}})
    pj = sam / "a.json"
    pj.write_bytes(json.dumps(sdir, ensure_ascii=False).encode("utf-8"))
    d2 = start(root, pa, pj)
    assert [x["format"] for x in d2["samples"]] == ["markdown", "sdir"]
    assert d2["shape_check"]["expected_shape"] == d["shape_check"]["expected_shape"]
    assert d2["samples"][1]["source_digest"] == hashlib.sha256(pj.read_bytes()).hexdigest()

    n_before = len(list((root / "inductions").glob("*.json")))
    pc = sam / "c.md"
    pc.write_bytes("# 只有一节\n\n一段就完。\n".encode("utf-8"))
    fail_env(run_cli("recipe", "induce", "start", str(pa), str(pc), "--root", str(root), "--json"), "NF-IND-004")
    pe = sam / "empty.md"
    pe.write_bytes(b"  \n\n")
    fail_env(run_cli("recipe", "induce", "start", str(pe), "--root", str(root), "--json"), "NF-IND-002")
    pb = sam / "bad.json"
    pb.write_bytes(b"{not json")
    fail_env(run_cli("recipe", "induce", "start", str(pb), "--root", str(root), "--json"), "NF-IND-003")
    pj2 = sam / "mdbutjson.json"
    pj2.write_bytes(b"# not sdir\n")
    fail_env(run_cli("recipe", "induce", "start", str(pj2), "--root", str(root), "--json"), "NF-IND-003")
    fail_env(run_cli("recipe", "induce", "start", str(sam / "nope.md"), "--root", str(root), "--json"), "NF-IND-002")
    pbin = sam / "bin.md"
    pbin.write_bytes(b"\xff\xfe\x00bad")
    fail_env(run_cli("recipe", "induce", "start", str(pbin), "--root", str(root), "--json"), "NF-IND-002")
    fail_env(run_cli("recipe", "induce", "start", str(pa), str(pa), "--root", str(root), "--json"), "NF-IND-004")
    ev = ncore.call("induction-start", {"samples": [{"name": "x.md", "format": "markdown", "text": A_TEXT, "source_digest": "0" * 64}]})
    assert ev["ok"] is False and ev["error"]["code"] == "NF-IND-003", ev
    ev = ncore.call("induction-start", {"samples": []})
    assert ev["ok"] is False and ev["error"]["code"] == "NF-IND-001", ev
    # 失败不落盘：草案数不变
    assert len(list((root / "inductions").glob("*.json"))) == n_before


# ============================================================ 题 2 单份与多份
def test_q2_single_vs_multi_support_no_consensus_for_one(tmp_path: Path):
    sam = tmp_path / "sam"
    sam.mkdir()
    pa, pb = sam / "a.md", sam / "b.md"
    pa.write_bytes(A_TEXT.encode("utf-8"))
    pb.write_bytes(B_TEXT.encode("utf-8"))
    root = tmp_path / "root"
    d1 = start(root, pa)
    assert len(d1["samples"]) == 1
    for c in d1["candidates"]:
        assert c["support"] == 1 and c["coverage"] == "1/1", c
        assert c["evidence"] and all(e["sid"] == "S1" for e in c["evidence"])
    d1 = accept_kinds(root, d1["id"], d1)
    rep = check_ok(root, d1["id"])
    assert rep["summary"]["samples"] == 1 and rep["summary"]["consensus"] is False
    assert "单份样例" in run_cli("recipe", "induce", "show", d1["id"], "--root", str(root)).stdout

    pp = sam / "plain.md"
    pp.write_bytes("普通的一段话没有任何缩写。\n".encode("utf-8"))
    d_plain = start(tmp_path / "root_plain", pp)
    assert not [c for c in d_plain["candidates"] if c["kind"] == "term"]

    root3 = tmp_path / "root3"
    d3 = start(root3, pa, pb)
    for c in d3["candidates"]:
        assert c["support"] == 2 and c["coverage"] == "2/2"
        assert len({e["sid"] for e in c["evidence"]}) == 2
    d3 = accept_kinds(root3, d3["id"], d3)
    rep3 = check_ok(root3, d3["id"])
    assert rep3["summary"]["samples"] == 2 and rep3["summary"]["consensus"] is True


# ============================================================ 题 3 结构候选
def test_q3_structure_candidates_from_ast_not_pages(tmp_path: Path):
    pa, pb = write_pair(tmp_path / "samples")
    root = tmp_path / "root"
    d = start(root, pa, pb)
    structs = [c for c in d["candidates"] if c["kind"] == "structure"]
    assert [c["cid"] for c in structs] == ["c-struct-01", "c-struct-02", "c-struct-03", "c-struct-04", "c-struct-05"]
    assert [c["proposal"]["node"] for c in structs] == ["Header", "Header", "Para", "Header", "BulletList"]
    for i, c in enumerate(structs):
        assert c["proposal"]["at"] == i
        assert c["support"] == 2 and c["coverage"] == "2/2"
        assert sorted(e["sid"] for e in c["evidence"]) == ["S1", "S2"]
        assert all(e["path"] == f"blocks/{i}" for e in c["evidence"])
        blob = json.dumps(c["proposal"], ensure_ascii=False)
        assert "page" not in blob and "bbox" not in blob and "line" not in blob
    assert structs[0]["proposal"] == {"node": "Header", "at": 0, "level": 1, "label": "周报"}
    assert structs[1]["proposal"]["label"] == "概述" and structs[1]["proposal"]["level"] == 2
    assert structs[3]["proposal"]["label"] == "风险"
    assert structs[4]["proposal"]["item_count"] == 2

    rid = d["id"]
    d = accept_kinds(root, rid, d, skip=("c-struct-05",))
    env = check_env(root, rid).envelope()
    assert env["ok"] is False and env["error"]["code"] == "NF-IND-007", env
    rep = env["result"]
    assert rep["verdict"] == "blocked" and rep["state"] == "draft" and rep["ok"] is False
    assert rep["shape_check"]["same_shape"] is False
    assert any(i["code"] == "NF-IND-007" and "blocks/4" in i["message"] for i in rep["issues"])
    fail_env(apply_env(root, rid, "--confirm"), "NF-IND-007")
    d = accept(root, rid, "c-struct-05")
    rep = check_ok(root, rid)
    assert rep["verdict"] == "verified"

    d = edit(root, rid, "c-struct-02", "--level", "3")
    c2 = next(c for c in d["candidates"] if c["cid"] == "c-struct-02")
    assert c2["status"] == "edited" and c2["original_proposal"]["level"] == 2 and c2["proposal"]["level"] == 3
    assert {"path": "level", "from": 2, "to": 3} in c2["diff"]
    env = check_env(root, rid).envelope()
    assert env["ok"] is False and env["error"]["code"] == "NF-IND-007", env
    assert env["result"]["shape_check"]["same_shape"] is False
    d = edit(root, rid, "c-struct-02", "--level", "2")
    assert check_ok(root, rid)["verdict"] == "verified"


# ============================================================ 题 4 槽位候选
def test_q4_slot_candidates_and_name_rules(tmp_path: Path):
    pa, pb = write_pair(tmp_path / "samples")
    root = tmp_path / "root"
    d = start(root, pa, pb)
    rid = d["id"]
    slots = [c for c in d["candidates"] if c["kind"] == "slot"]
    assert [c["proposal"]["slot_id"] for c in slots] == ["SLT-01", "SLT-02"]
    s1, s2 = slots[0]["proposal"], slots[1]["proposal"]
    assert s1["kind"] == "text" and s2["kind"] == "list"
    assert s1["required"] is True and s2["required"] is True
    assert s1["name"] == "概述正文" and s2["name"] == "风险列表"
    assert s1["examples"] == [A_PARA, B_PARA]
    assert s2["examples"] == ["- 风险一\n- 风险二", "- 风险三\n- 风险四"]
    assert s1["at"] == 2 and s2["at"] == 4
    for c in slots:
        assert {e["path"] for e in c["evidence"]} == {f"blocks/{c['proposal']['at']}"}

    edit_fail(root, rid, "c-slot-01", "NF-IND-005", "--name", "   ")
    edit_fail(root, rid, "c-slot-01", "NF-IND-005", "--name", "风险列表")
    edit_fail(root, rid, "c-slot-01", "NF-IND-005", "--slot-id", "SLT-02")
    edit_fail(root, rid, "c-slot-01", "NF-IND-005", "--kind", "bogus")
    edit_fail(root, rid, "c-nope-99", "NF-IND-005", "--name", "x")
    assert next(c for c in show(root, rid)["candidates"] if c["cid"] == "c-slot-01")["status"] == "proposed"

    before_other = json.dumps(next(c for c in d["candidates"] if c["cid"] == "c-slot-02")["proposal"], sort_keys=True)
    d = edit(root, rid, "c-slot-01", "--name", "概要正文", "--required", "false")
    c = next(x for x in d["candidates"] if x["cid"] == "c-slot-01")
    assert c["status"] == "edited" and c["original_proposal"]["name"] == "概述正文"
    assert {"path": "name", "from": "概述正文", "to": "概要正文"} in c["diff"]
    assert {"path": "required", "from": True, "to": False} in c["diff"]
    assert json.dumps(next(x for x in d["candidates"] if x["cid"] == "c-slot-02")["proposal"], sort_keys=True) == before_other

    d = accept_kinds(root, rid, d)
    rep = check_ok(root, rid)
    assert rep["verdict"] == "verified"
    res = apply_ok(root, rid)
    spec = read_json_file(root / "specs" / f"{res['spec']['id']}.json")
    sl = next(x for x in spec["slots"] if x["id"] == "SLT-01")
    assert sl["name"] == "概要正文" and sl["required"] is False and sl["kind"] == "text"
    assert sl["examples"] == [A_PARA, B_PARA]
    sl2 = next(x for x in spec["slots"] if x["id"] == "SLT-02")
    assert sl2["kind"] == "list" and sl2["name"] == "风险列表"


# ============================================================ 题 5 约束候选
def test_q5_constraints_are_candidates_not_auto_required(tmp_path: Path):
    pa, pb = write_pair(tmp_path / "samples")
    root = tmp_path / "root"
    d = start(root, pa, pb)
    cons = [c for c in d["candidates"] if c["kind"] == "constraint"]
    assert cons and all(c["status"] == "proposed" for c in cons)
    by = {(c["proposal"]["on"], c["proposal"]["op"]): c for c in cons}
    assert ("SLT-01", "non_empty") in by and ("SLT-01", "max_chars") in by
    assert ("SLT-01", "pattern") in by
    assert by[("SLT-01", "max_chars")]["proposal"]["value"] == len(A_PARA) == len(B_PARA)
    assert by[("SLT-01", "max_chars")]["proposal"]["why"].strip()
    assert by[("SLT-02", "max_chars")]["proposal"]["value"] == len("- 风险一\n- 风险二")
    for c in cons:
        assert c["evidence"] and c["support"] >= 1
        assert c["coverage"] == f"{c['support']}/2"

    rid = d["id"]
    d = accept_kinds(root, rid, d)
    assert check_ok(root, rid)["verdict"] == "verified"
    res = apply_ok(root, rid)
    spec = read_json_file(root / "specs" / f"{res['spec']['id']}.json")
    assert all(sl["constraints"] == [] for sl in spec["slots"])
    assert "vocabulary" not in spec
    assert all(sl["budget"]["max_chars"] >= len(A_PARA) for sl in spec["slots"])

    root2 = tmp_path / "root2"
    d2 = start(root2, pa, pb)
    rid2 = d2["id"]
    d2 = accept_kinds(root2, rid2, d2)
    d2 = accept(root2, rid2, "c-const-02", "c-term-01")
    d2 = reject(root2, rid2, "c-const-01")
    d2 = edit(root2, rid2, "c-const-02", "--value", "30")
    assert next(c for c in d2["candidates"] if c["cid"] == "c-const-02")["proposal"]["value"] == 30
    rep2 = check_ok(root2, rid2)
    assert rep2["verdict"] == "verified"
    res2 = apply_ok(root2, rid2)
    spec2 = read_json_file(root2 / "specs" / f"{res2['spec']['id']}.json")
    sl1 = next(x for x in spec2["slots"] if x["id"] == "SLT-01")
    assert sl1["constraints"] == [{"op": "max_chars", "value": 30}]
    sl2 = next(x for x in spec2["slots"] if x["id"] == "SLT-02")
    assert sl2["constraints"] == []
    assert spec2["vocabulary"][0]["label"] == "北极星指标"
    assert "pattern" not in json.dumps(spec2["slots"][0]["constraints"])
    draft2 = show(root2, rid2)
    assert any(c["cid"] == "c-const-01" and c["status"] == "rejected" for c in draft2["candidates"])


# ============================================================ 题 6 术语候选
def test_q6_term_candidates_evidence_and_vocab_not_fact(tmp_path: Path):
    pa, pb = write_pair(tmp_path / "samples")
    root = tmp_path / "root"
    d = start(root, pa, pb)
    terms = [c for c in d["candidates"] if c["kind"] == "term"]
    assert len(terms) == 1
    t = terms[0]
    p = t["proposal"]
    assert p["label"] == "北极星指标" and p["variants"] == ["NSM"] and p["count"] == 4
    assert t["support"] == 2 and t["coverage"] == "2/2"
    assert {e["sid"] for e in t["evidence"]} == {"S1", "S2"}
    assert all(e["path"] == "blocks/2" and e["quote"] for e in t["evidence"])
    assert "definition" not in json.dumps(p).lower()
    for c in d["candidates"]:
        if c["kind"] == "constraint":
            # 观察到的样例值只能留在「候选」里（proposed），不得自动成约束/事实
            assert c["status"] == "proposed" and c["proposal"].get("why")

    rid = d["id"]
    d = accept_kinds(root, rid, d)
    d = accept(root, rid, "c-term-01")
    rep = check_ok(root, rid)
    assert rep["verdict"] == "verified"
    res = apply_ok(root, rid)
    spec = read_json_file(root / "specs" / f"{res['spec']['id']}.json")
    assert spec["vocabulary"] == [{"label": "北极星指标", "variants": ["NSM"], "count": 4, "term_cid": "c-term-01"}]
    assert all(sl["constraints"] == [] for sl in spec["slots"])
    assert all("NSM" not in json.dumps(sl.get("constraints", [])) for sl in spec["slots"])
    root3 = tmp_path / "root3"
    d3 = start(root3, pa, pb)
    d3 = accept_kinds(root3, d3["id"], d3)
    d3 = reject(root3, d3["id"], "c-term-01")
    assert check_ok(root3, d3["id"])["verdict"] == "verified"
    res3 = apply_ok(root3, d3["id"])
    spec3 = read_json_file(root3 / "specs" / f"{res3['spec']['id']}.json")
    assert "vocabulary" not in spec3


# ============================================================ 题 7 可改可弃/重开
def test_q7_edit_reject_reopen_diff_and_no_cross_damage(tmp_path: Path):
    pa, pb = write_pair(tmp_path / "samples")
    root = tmp_path / "root"
    d = start(root, pa, pb)
    rid = d["id"]
    before = {c["cid"]: json.dumps(c["proposal"], sort_keys=True) for c in d["candidates"]}
    p = root / "inductions" / f"{rid}.json"
    assert p.is_file()
    d = accept(root, rid, "c-struct-01", "c-slot-02")
    d = reject(root, rid, "c-slot-01")
    d = edit(root, rid, "c-slot-02", "--name", "风险清单")
    after = {c["cid"]: json.dumps(c["proposal"], sort_keys=True) for c in d["candidates"]}
    for cid in before:
        if cid not in ("c-slot-02",):
            assert after[cid] == before[cid], cid
    reopened = start(root, pa, pb)
    assert reopened["id"] == rid and reopened["induction_digest"] == d["induction_digest"]
    st = {c["cid"]: c["status"] for c in reopened["candidates"]}
    assert st["c-struct-01"] == "accepted" and st["c-slot-01"] == "rejected" and st["c-slot-02"] == "edited"
    shown = show(root, rid)
    assert shown == reopened
    cs2 = next(c for c in shown["candidates"] if c["cid"] == "c-slot-02")
    assert cs2["original_proposal"]["name"] == "风险列表" and cs2["diff"]
    cs1 = next(c for c in shown["candidates"] if c["cid"] == "c-slot-01")
    assert cs1["status"] == "rejected" and cs1["proposal"]["name"] == "概述正文"
    d = accept(root, rid, "c-slot-01")
    assert next(c for c in d["candidates"] if c["cid"] == "c-slot-01")["status"] == "accepted"
    d = accept_kinds(root, rid, d)
    rep = check_ok(root, rid)
    assert rep["verdict"] == "verified"
    res = apply_ok(root, rid)
    spec = read_json_file(root / "specs" / f"{res['spec']['id']}.json")
    assert next(x for x in spec["slots"] if x["id"] == "SLT-02")["name"] == "风险清单"


# ============================================================ 题 8 样例不作事实
def test_q8_sample_text_only_in_examples_and_new_text_not_copied(tmp_path: Path):
    prep = prepare_verified(tmp_path / "p1")
    root, rid = prep["root"], prep["rid"]
    res = apply_ok(root, rid)
    tdir = root / "templates" / res["template"]["id"]
    tpl = (tdir / "template.md").read_text(encoding="utf-8")
    assert "{{SLT-01}}" in tpl and "{{SLT-02}}" in tpl
    for body in ("核心术语", "北极星指标", "已上线", "风险一", "风险二", "风险三", "风险四"):
        assert body not in tpl, body
    assert "# 周报" in tpl and "## 概述" in tpl and "## 风险" in tpl
    spec = read_json_file(root / "specs" / f"{res['spec']['id']}.json")
    assert all(sl["constraints"] == [] for sl in spec["slots"])
    assert "vocabulary" not in spec
    exs = [e for sl in spec["slots"] for e in sl["examples"]]
    assert A_PARA in exs and B_PARA in exs and "- 风险一\n- 风险二" in exs

    c_text = A_TEXT.replace(A_PARA, "另一段完全不同的正文，讲交付节奏。")
    d_text = B_TEXT.replace(B_PARA, "再一次改写正文，强调复盘与行动。")
    pa, pb = write_pair(tmp_path / "p2" / "samples", c_text, d_text)
    root_new = tmp_path / "p2" / "root"
    d_new = start(root_new, pa, pb)
    assert d_new["shape_check"]["expected_shape"] == prep["draft"]["shape_check"]["expected_shape"]
    slot_new = next(c for c in d_new["candidates"] if c["cid"] == "c-slot-01")
    assert slot_new["proposal"]["examples"] == ["另一段完全不同的正文，讲交付节奏。", "再一次改写正文，强调复盘与行动。"]
    assert "核心术语" not in json.dumps(d_new["candidates"], ensure_ascii=False)
    assert "北极星指标" not in json.dumps(d_new["candidates"], ensure_ascii=False)
    d_new = accept_kinds(root_new, d_new["id"], d_new)
    rep_new = check_ok(root_new, d_new["id"])
    assert rep_new["verdict"] == "verified"
    res_new = apply_ok(root_new, d_new["id"])
    assert res_new["template"]["id"] != res["template"]["id"] and res_new["recipe"]["id"] != res["recipe"]["id"]
    tpl_new = (root_new / "templates" / res_new["template"]["id"] / "template.md").read_text(encoding="utf-8")
    assert tpl_new == tpl
    spec_new = read_json_file(root_new / "specs" / f"{res_new['spec']['id']}.json")
    assert "另一段完全不同的正文，讲交付节奏。" in [e for sl in spec_new["slots"] for e in sl["examples"]]
    assert "北极星指标" not in json.dumps(spec_new, ensure_ascii=False)


# ============================================================ 题 9 空输入同形
def test_q9_empty_input_shape_check_same_shape_not_same_text(tmp_path: Path):
    prep = prepare_verified(tmp_path / "p")
    rep = prep["report"]
    sc = rep["shape_check"]
    assert sc["checked"] is True and sc["same_shape"] is True and sc["same_text"] is False
    assert sc["generated_shape"] == sc["expected_shape"]
    assert sc["shape_rule"] == "nf-shape/1"
    assert len(sc["skeleton_ast"]) == 5
    assert [b["t"] for b in sc["skeleton_ast"]] == ["Header", "Header", "Para", "Header", "BulletList"]
    assert "〔待填 SLT-01〕" in sc["skeleton_markdown"] and "〔待填 SLT-02〕" in sc["skeleton_markdown"]
    assert sc["skeleton_markdown"].count("- 〔待填 SLT-02〕") == 2
    assert set(sc["placeholder_inputs"]) == {"SLT-01", "SLT-02"}
    assert [ic["sid"] for ic in sc["instance_checks"]] == ["S1", "S2"]
    assert all(ic["same_shape"] for ic in sc["instance_checks"])
    assert len(sc["sample_shapes"]) == 2 and all(x["shape_digest"] == sc["expected_shape"] for x in sc["sample_shapes"])
    assert "北极星指标" not in sc["skeleton_markdown"] and "风险一" not in sc["skeleton_markdown"]
    c_text = A_TEXT.replace(A_PARA, "完全不同的另一段正文。")
    d_text = B_TEXT.replace(B_PARA, "又一次完全不同的正文。")
    pa, pb = write_pair(tmp_path / "p2" / "samples", c_text, d_text)
    d2 = start(tmp_path / "p2" / "root", pa, pb)
    assert d2["shape_check"]["expected_shape"] == sc["expected_shape"]
    e_text = A_TEXT.replace("- 风险二\n", "")
    pe = tmp_path / "p2" / "samples" / "e.md"
    pe.write_bytes(e_text.encode("utf-8"))
    assert start(tmp_path / "p3" / "root", pe)["shape_check"]["expected_shape"] != sc["expected_shape"]


# ============================================================ 题 10 已确认保存/库可查
def test_q10_apply_new_ids_schema_valid_usable_and_old_unchanged(tmp_path: Path):
    prep = prepare_verified(tmp_path / "p")
    root, rid = prep["root"], prep["rid"]
    old = {
        "recipes/rcp-old.json": b'{"schema":"nf-recipe/1","id":"rcp-old","version":"1.0.0"}',
        "specs/old-spec.json": b'{"schema":"nf-md-spec/1","id":"old-spec"}',
        "templates/old-tpl.json": b'{"schema":"nf-template/1","manifest":{"id":"old-tpl","version":"1.0.0","title":"old"}}',
    }
    for rel, b in old.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b)
    before = snapshot(root)
    env = fail_env(apply_env(root, rid), "NF-IND-009")
    assert env["exit"] == 3 and env["result"] is None
    assert snapshot(root) == before
    res = apply_ok(root, rid)
    assert res["applied"] is True and res["already_applied"] is False
    for key in ("recipe", "spec", "graph", "template"):
        assert (root / res[key]["path"]).is_file(), key
    rec = read_json_file(root / res["recipe"]["path"])
    spec = read_json_file(root / res["spec"]["path"])
    tpl = read_json_file(root / res["template"]["path"])
    graph = read_json_file(root / res["graph"]["path"])
    jsonschema.Draft202012Validator(RECIPE_SCHEMA).validate(rec)
    jsonschema.Draft202012Validator(SPEC_SCHEMA).validate(spec)
    jsonschema.Draft202012Validator(TEMPLATE_SCHEMA).validate(tpl)
    jsonschema.Draft202012Validator(GRAPH_SCHEMA).validate(graph)
    assert rec["id"].startswith("rcp-ind-") and spec["id"].startswith("ind-spec-") and tpl["manifest"]["id"].startswith("tpl-ind-")
    assert rec["refs"]["spec"]["digest"] == dg(spec) and rec["refs"]["graph"]["digest"] == dg(graph)
    assert res["recipe"]["digest"] == dg(rec) and res["spec"]["digest"] == dg(spec)
    assert spec["schema"] == "nf-md-spec/1" and len(spec["sections"]) == 3 and len(spec["slots"]) == 2
    assert spec["derived_from"]["kind"] == "sample-induction"
    tdir = root / "templates" / res["template"]["id"]
    tm = (tdir / "template.md").read_text(encoding="utf-8")
    assert "{{SLT-01}}" in tm and "{{SLT-02}}" in tm
    files = [p for p in tdir.rglob("*") if p.is_file()]
    assert tpl["hashes"]["count"] == len(files) == res["template"]["count"]
    for name in ("spec.json", "pipeline.json", "protocol.json", "provenance.json", "shape-check.json"):
        assert (tdir / name).is_file(), name
    for rel, b in old.items():
        assert (root / rel).read_bytes() == b, rel
    assert prep["pa"].read_bytes() == A_TEXT.encode("utf-8") and prep["pb"].read_bytes() == B_TEXT.encode("utf-8")
    card = ok_env(run_cli("recipe", "card", res["recipe"]["id"], "--root", str(root), "--json"))
    assert card["recipe_ref"]["id"] == res["recipe"]["id"]
    assert [i["slot"] for i in card["inputs"]] == ["SLT-01", "SLT-02"]
    assert card["status"] == "blocked"
    assert any(g["code"] == "NF-CARD-005" for g in card["gaps"])
    started = ok_env(run_cli("recipe", "start", res["recipe"]["id"], "--root", str(root),
                            "--spec", str(root / res["spec"]["path"]), "--order-id", "po_induce-0001",
                            "--at", "2026-12-16T22:00:00+08:00", "--json"))
    order = started["order"]
    assert order["state"] == "draft"
    assert [i["slot"] for i in order["inputs"]] == ["SLT-01", "SLT-02"]
    assert all(i["digest"] is None for i in order["inputs"])
    after_first = snapshot(root)
    res2 = apply_ok(root, rid)
    assert res2["already_applied"] is True and res2["induction_digest"] == res["induction_digest"]
    assert snapshot(root) == after_first


# ============================================================ 题 11 来源标注
def test_q11_derived_from_samples_and_accepted_evidence(tmp_path: Path):
    prep = prepare_verified(tmp_path / "p", accept_extra=("c-term-01",), reject_cids=("c-const-01", "c-const-03"))
    root, rid = prep["root"], prep["rid"]
    res = apply_ok(root, rid)
    rec = read_json_file(root / res["recipe"]["path"])
    spec = read_json_file(root / res["spec"]["path"])
    tpl = read_json_file(root / res["template"]["path"])
    draft = show(root, rid)
    assert rec["derived_from"] == spec["derived_from"] == tpl["derived_from"]
    df = rec["derived_from"]
    assert df["kind"] == "sample-induction" and df["induction_id"] == rid
    assert [s["sid"] for s in df["samples"]] == ["S1", "S2"]
    for s, sm in zip(df["samples"], draft["samples"]):
        assert s["source_digest"] == sm["source_digest"] and s["ast_digest"] == sm["ast_digest"]
        assert s["name"] == sm["name"] and s["format"] == sm["format"]
    cids = [c["cid"] for c in df["candidates"]]
    assert "c-const-01" not in cids and "c-const-03" not in cids and "c-term-01" in cids
    assert all(c["status"] in ("accepted", "edited") for c in df["candidates"])
    assert all(c["evidence"] for c in df["candidates"])
    for c in df["candidates"]:
        for e in c["evidence"]:
            assert e["path"].startswith("blocks/")
            assert int(e["path"].split("/")[1]) < {s["sid"]: s for s in draft["samples"]}[e["sid"]]["block_count"]
    st = {c["cid"]: c["status"] for c in draft["candidates"]}
    assert st["c-const-01"] == "rejected" and st["c-const-03"] == "rejected" and st["c-const-04"] == "proposed"
    sl1 = next(x for x in spec["slots"] if x["id"] == "SLT-01")
    assert all(c["op"] != "non_empty" for c in sl1["constraints"])
    assert all(c["op"] != "pattern" for c in spec["slots"][0]["constraints"])
    assert "vocabulary" in spec
    sel = []
    for c in draft["candidates"]:
        if c["status"] in ("accepted", "edited"):
            sel.append({"cid": c["cid"], "kind": c["kind"], "status": c["status"], "proposal": c["proposal"],
                        "evidence": c["evidence"], "support": c["support"], "coverage": c["coverage"]})
    sig = [{"sid": s["sid"], "source_digest": s["source_digest"], "ast_digest": s["ast_digest"]} for s in draft["samples"]]
    assert df["selection_digest"] == dg({"schema": "nf-recipe-induction-plan/1", "samples": sig, "selection": sel})


# ============================================================ 题 12 同形与真实模板
def test_q12_template_same_shape_with_new_inputs_and_library_tamper(tmp_path: Path):
    prep = prepare_verified(tmp_path / "p")
    root, rid = prep["root"], prep["rid"]
    fail_env(check_env(root, rid, "--from-library"), "NF-IND-011")
    res = apply_ok(root, rid)
    tdir = root / "templates" / res["template"]["id"]
    tpl = (tdir / "template.md").read_text(encoding="utf-8")
    rep_lib = check_ok(root, rid, "--from-library")
    assert rep_lib["verdict"] == "verified" and rep_lib["shape_check"]["same_shape"] is True
    new_inputs = {"SLT-01": "全新的内容讲交付节奏。", "SLT-02": "- 新风险甲\n- 新风险乙"}
    rendered = tpl
    for k, v in new_inputs.items():
        rendered = rendered.replace("{{" + k + "}}", v)
    assert "全新" in rendered and "北极星指标" not in rendered
    pn = tmp_path / "new_input.md"
    pn.write_bytes(rendered.encode("utf-8"))
    d_new = start(tmp_path / "newroot", pn)
    assert d_new["shape_check"]["expected_shape"] == prep["draft"]["shape_check"]["expected_shape"]
    assert d_new["samples"][0]["ast"][2]["text"] == "全新的内容讲交付节奏。"
    assert d_new["samples"][0]["ast"][4]["items"][0]["text"] == "新风险甲"
    (tdir / "template.md").write_text(tpl + "\n## 额外节\n", encoding="utf-8")
    env = check_env(root, rid, "--from-library").envelope()
    assert env["ok"] is False and env["error"]["code"] == "NF-IND-007", env
    assert env["result"]["shape_check"]["same_shape"] is False
    assert env["result"]["verdict"] == "blocked"


# ============================================================ 题 13 安全/同意/幂等
def test_q13_consent_idempotency_tamper_conflict_path_safety(tmp_path: Path):
    prep = prepare_verified(tmp_path / "p")
    root, rid = prep["root"], prep["rid"]
    before = snapshot(root)
    env = fail_env(apply_env(root, rid), "NF-IND-009")
    assert env["exit"] == 3 and snapshot(root) == before
    draft = show(root, rid)
    ev = ncore.call("induction-apply", {"root": str(root), "draft": draft, "confirm": False})
    assert ev["ok"] is False and ev["error"]["code"] == "NF-IND-009", ev
    ev = ncore.call("induction-apply", {"root": str(root), "draft": draft, "confirm": True, "expect_digest": "0" * 64})
    assert ev["ok"] is False and ev["error"]["code"] == "NF-IND-009", ev
    fail_env(apply_env(root, rid, "--confirm", "--expect-digest", "0" * 64), "NF-IND-009")

    p = root / "inductions" / f"{rid}.json"
    good = p.read_bytes()
    tam = json.loads(good.decode("utf-8"))
    tam["candidates"][0]["status"] = "rejected"
    p.write_text(json.dumps(tam, ensure_ascii=False), encoding="utf-8")
    env = check_env(root, rid).envelope()
    assert env["ok"] is False and env["error"]["code"] == "NF-IND-008", env
    assert env["result"]["verdict"] == "stale" and env["result"]["state"] == "stale"
    after = read_json_file(p)
    assert after["state"] == "stale"
    body = {k: v for k, v in after.items() if k not in ("induction_digest", "state")}
    assert dg(body) != after["induction_digest"]
    fail_env(apply_env(root, rid, "--confirm"), "NF-IND-008")
    fail_env(run_cli("recipe", "induce", "accept", rid, "c-struct-01", "--root", str(root), "--json"), "NF-IND-008")
    p.write_bytes(good)

    rep = check_ok(root, rid)
    tgt_ids = rep["derived"]["target"]
    conflict = root / "recipes" / f"{tgt_ids['recipe_id']}.json"
    conflict.parent.mkdir(parents=True, exist_ok=True)
    conflict.write_bytes(b'{"old":"different"}')
    snap_before = snapshot(root)
    fail_env(apply_env(root, rid, "--confirm"), "NF-IND-009")
    assert snapshot(root) == snap_before and conflict.read_bytes() == b'{"old":"different"}'
    conflict.unlink()
    res = apply_ok(root, rid)
    assert res["applied"] is True and res["already_applied"] is False
    fail_env(run_cli("recipe", "induce", "show", "../evil", "--root", str(root), "--json"), "NF-IND-011")
    fail_env(run_cli("recipe", "induce", "show", "rind_0000000000000000", "--root", str(root), "--json"), "NF-IND-011")
    fail_env(run_cli("recipe", "induce", "apply", "rind_0000000000000000", "--confirm", "--root", str(root), "--json"), "NF-IND-011")
    snap = snapshot(root)
    res2 = apply_ok(root, rid)
    assert res2["already_applied"] is True and snapshot(root) == snap


def test_q13_no_script_execution_and_placeholders_not_recursive(tmp_path: Path):
    evil = "正文含 $(touch hacked.txt) 与 {{SLT-99}} 以及 code，只是文本。"
    a = A_TEXT.replace(A_PARA, evil)
    b = B_TEXT.replace(B_PARA, evil + "另一种写法。")
    pa, pb = write_pair(tmp_path / "samples", a, b)
    root = tmp_path / "root"
    d = start(root, pa, pb)
    d = accept_kinds(root, d["id"], d)
    rep = check_ok(root, d["id"])
    assert rep["verdict"] == "verified"
    res = apply_ok(root, d["id"])
    tdir = root / "templates" / res["template"]["id"]
    tpl = (tdir / "template.md").read_text(encoding="utf-8")
    assert "touch" not in tpl and "{{SLT-99}}" not in tpl
    assert "{{SLT-01}}" in tpl
    assert not list(tmp_path.rglob("hacked.txt"))
    assert not (root / "hacked.txt").exists()


# ============================================================ 题 14 向导/无障碍（静态契约 + 未跑如实）
def test_q14_wizard_static_a11y_contract_and_service_ops():
    page = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "InductionPage.xaml").read_text(encoding="utf-8")
    code = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "InductionPage.xaml.cs").read_text(encoding="utf-8")
    svc = (REPO / "app" / "windows" / "src" / "NFStudio.App.Core" / "InductionService.cs").read_text(encoding="utf-8")
    app = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "AppServices.cs").read_text(encoding="utf-8")
    recipe_page = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "RecipePage.xaml").read_text(encoding="utf-8")
    recipe_code = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "RecipePage.xaml.cs").read_text(encoding="utf-8")
    for kw in ("选样张", "候选", "证据", "接受", "修改", "丢弃", "同形", "同文", "确认", "保存"):
        assert kw in page, kw
    for name in ("StartSamplesButton", "AcceptButton", "RejectButton", "EditButton", "CheckButton", "ApplyButton", "ConfirmApplyCheck", "CandidatesList", "EvidenceText", "ShapePreviewText", "IssuesList"):
        assert f'x:Name="{name}"' in page, name
    assert page.count("AutomationProperties.Name=") >= 10
    assert "Err(" in code and "StatusText" in code
    for op in ("induction-start", "induction-show", "induction-decide", "induction-check", "induction-apply"):
        assert op in svc, op
    assert "InductionService" in app and "Inductions" in app
    assert "OnInduce" in recipe_page and "InductionPage" in recipe_code
    benchmark = (REPO / ".nf-logs" / "plans" / "2026-12-15_V6-12_SAMPLE_TO_RECIPE_TOP_BENCHMARK.md").read_text(encoding="utf-8")
    assert "未跑" in benchmark
