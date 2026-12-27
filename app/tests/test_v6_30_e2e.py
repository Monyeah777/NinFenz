"""V6-30 同源多形投影 E2E：真实 nf-app-core + nf_app CLI。

覆盖 S1 schema/fixtures/校验；S2 三形态同源（point/computed_number/quantity）；S3 impact 精确定位 + reproject 只 affected +
旧图可追 + tweak/reset 保留来源链；S4 CLI/registry/consent/Studio 静态；S5 坏 source 原子失败、未注册 form、并发乐观锁、权限、性能、14 道。
不使用 mock；读操作不改 bytes；写操作无 confirm 零写入。"""

from __future__ import annotations

import concurrent.futures
import copy
import hashlib
import json
import shutil
import subprocess
import time
from pathlib import Path

import jsonschema
import pytest

import perf_gate

from conftest import REPO, run_cli_inprocess as run_cli

AT = "2026-12-17T13:00:00+08:00"
AT2 = "2026-12-17T13:10:00+08:00"
AT3 = "2026-12-17T13:20:00+08:00"
AT4 = "2026-12-17T13:30:00+08:00"
SCHEMA_DIR = REPO / "app" / "schema"
VALID_DIR = REPO / "app" / "fixtures" / "schema" / "valid"
INVALID_DIR = REPO / "app" / "fixtures" / "schema" / "invalid"
STMT = "采用批处理后，单件处理成本下降 32%。"
STMT2 = "采用批处理后，单件处理成本下降 41%。"
CSV1 = "region,amount,qty\neast,50,5\nwest,70,7\nnorth,20,2\n"
CSV2 = "region,amount,qty\neast,500,5\nwest,70,7\nnorth,20,2\n"


# ------------------------------------------------------------------ helpers


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha(obj_or_text) -> str:
    text = obj_or_text if isinstance(obj_or_text, str) else _canon(obj_or_text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _jsonschema(name: str, doc) -> None:
    schema = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} schema 不合法: {[e.message for e in errs]}"


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0, env
    return env["result"]


def _err(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False, env
    assert env["error"] and env["error"].get("message") and env["error"].get("fix"), env
    if code is not None:
        assert env["error"]["code"] == code, env
    return env


def _cli(*args: str, stdin: bytes | None = None):
    return run_cli("--json", *args, stdin=stdin)


def _cli_ok(*args: str, stdin: bytes | None = None) -> dict:
    env = _cli(*args, stdin=stdin).envelope()
    assert env["exit"] == 0, env
    return env["result"]


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    return path


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)).replace("\\", "/"): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


# ------------------------------------------------------------------ fixtures setup


def _mk_point(core: Path, root: Path, statement: str, title: str, at: str = AT) -> dict:
    src = root / f"src-{abs(hash(title)) % 100000}.md"
    src.write_text("证据摘录。\n", encoding="utf-8")
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    r = _ok(core, "point-create", {
        "root": str(root), "title": title, "statement": statement,
        "source": {"input_refs": [{"kind": "file", "id": src.name, "digest": digest, "locator": src.name}]},
        "confirm": True, "at": at, "by": "tester",
    })
    assert r["point"]["statement"] == statement
    return r["point"]


def _mk_numbers(core: Path, root: Path) -> tuple[str, str]:
    contract = {
        "schema": "nf-dataset-contract/1", "id": "sales_contract", "title": "销售", "version": "1.0.0",
        "columns": [{"name": "region", "type": "string", "required": True}, {"name": "amount", "type": "number"}, {"name": "qty", "type": "integer", "required": True, "minimum": 1}],
        "primary_key": ["region"],
    }
    _ok(core, "dataset-contract-register", {"root": str(root), "contract": contract, "confirm": True, "at": AT, "by": "tester"})
    _ok(core, "dataset-import", {"root": str(root), "contract_id": "sales_contract", "text": CSV1, "format": "csv", "source_name": "sales.csv", "slot": "sales", "confirm": True, "at": AT, "by": "tester"})
    prec = {"decimals": 0, "scale": "decimal", "rounding": "half_up", "grouping": False}
    r1 = _ok(core, "number-save", {"root": str(root), "slot": "sales", "name": "total", "formula": {"op": "sum", "column": "amount", "precision": prec}, "confirm": True, "at": AT, "by": "tester"})
    prec2 = {"decimals": 1, "scale": "decimal", "rounding": "half_up", "grouping": False}
    r2 = _ok(core, "number-save", {"root": str(root), "slot": "sales", "name": "total_kg", "formula": {"op": "sum", "column": "amount", "precision": prec2, "quantity": {"unit": "kg", "locale": "en-US"}}, "confirm": True, "at": AT, "by": "tester"})
    assert r1["result"]["display"] == "140" and r2["result"]["display"] == "140.0 kg", (r1["result"], r2["result"])
    return r1["id"], r2["id"]


def _draft(pt: str, num: str, num_q: str) -> dict:
    return {
        "title": "成本结论三形态", "delivery_form_ids": ["longform", "cards", "qa"],
        "sources": [
            {"id": "src_cost", "kind": "point_unit", "ref": pt},
            {"id": "src_num", "kind": "computed_number", "ref": num},
            {"id": "src_qty", "kind": "quantity", "ref": num_q},
        ],
        "placements": [
            {"id": "pl_long_body", "form": "longform", "unit_id": "body", "path": "body.paragraph[1]", "source_id": "src_cost"},
            {"id": "pl_card_line", "form": "cards", "unit_id": "cards", "path": "cards[1].line", "source_id": "src_cost", "tweak": {"prefix": "核心结论："}},
            {"id": "pl_qa_ans", "form": "qa", "unit_id": "answers", "path": "qa[0].answer", "source_id": "src_cost"},
            {"id": "pl_long_num", "form": "longform", "unit_id": "body", "path": "body.paragraph[2]", "source_id": "src_num"},
            {"id": "pl_card_num", "form": "cards", "unit_id": "cards", "path": "cards[2].line", "source_id": "src_num"},
            {"id": "pl_qa_num", "form": "qa", "unit_id": "answers", "path": "qa[1].answer", "source_id": "src_num"},
            {"id": "pl_long_q", "form": "longform", "unit_id": "body", "path": "body.paragraph[3]", "source_id": "src_qty"},
            {"id": "pl_card_q", "form": "cards", "unit_id": "cards", "path": "cards[3].line", "source_id": "src_qty"},
        ],
    }


def _setup(core: Path, root: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    pt = _mk_point(core, root, STMT, "成本结论")
    num, num_q = _mk_numbers(core, root)
    draft = _draft(pt["id"], num, num_q)
    op = _ok(core, "projection-create", {"root": str(root), "graph": draft, "confirm": True, "at": AT, "by": "tester"})
    _jsonschema("nf-projection-operation", op)
    assert op["action"] == "create" and op["already"] is False and op["ok"] is True
    return {"root": root, "pt": pt, "pt_id": pt["id"], "num": num, "num_q": num_q, "draft": draft, "graph": op["graph"], "gid": op["graph_id"]}


def _gpath(ctx: dict) -> Path:
    return ctx["root"] / "projections" / (ctx["gid"] + ".json")


def _show(core: Path, ctx: dict, **kw) -> dict:
    req = {"root": str(ctx["root"]), "id": ctx["gid"]}
    req.update(kw)
    return _ok(core, "projection-show", req)


def _impact(core: Path, ctx: dict) -> dict:
    return _ok(core, "projection-impact", {"root": str(ctx["root"]), "id": ctx["gid"]})


def _reproject(core: Path, ctx: dict, **kw) -> dict:
    req = {"root": str(ctx["root"]), "id": ctx["gid"], "confirm": True, "at": AT2, "by": "tester"}
    req.update(kw)
    return _ok(core, "projection-reproject", req)


def _edit_point(core: Path, ctx: dict, statement: str, at: str = AT2) -> dict:
    shown = _show(core, ctx)
    cur = [s for s in shown["sources"] if s["id"] == "src_cost"][0]
    r = _ok(core, "point-edit", {"root": str(ctx["root"]), "id": ctx["pt_id"], "if_match_digest": cur["current_digest"], "statement": statement, "confirm": True, "at": at, "by": "tester"})
    return r["point"]


# ------------------------------------------------------------------ S1


def test_s1_schema_fixtures_and_validation(core, tmp_path) -> None:
    for stem in ("nf-projection-graph", "nf-projection-impact", "nf-projection-operation"):
        for f in (VALID_DIR / stem).glob("*.json"):
            _jsonschema(stem, json.loads(f.read_text(encoding="utf-8")))
        bad = list((INVALID_DIR / stem).glob("*.json"))
        assert len(bad) >= 2
        for f in bad:
            schema = json.loads((SCHEMA_DIR / f"{stem}.schema.json").read_text(encoding="utf-8"))
            assert list(jsonschema.Draft202012Validator(schema).iter_errors(json.loads(f.read_text(encoding="utf-8")))), f
    ctx = _setup(core, tmp_path / "root")
    g = _show(core, ctx)["graph"]
    _jsonschema("nf-projection-graph", g)
    val = _ok(core, "projection-validate", {"graph": g, "root": str(ctx["root"])})
    assert val["valid"] is True and val["issues"] == [] and val["error_count"] == 0
    # projection_digest 可复算（删除 projection_digest/created_at/updated_at/by）
    calc = copy.deepcopy(g)
    for k in ("projection_digest", "created_at", "updated_at", "by"):
        calc.pop(k)
    assert _sha(calc) == g["projection_digest"]
    # 结构/引用/唯一性校验：孤儿 source、重复源、重复 placement、未注册 form
    bad = copy.deepcopy(g)
    bad["placements"][0]["source_id"] = "src_ghost"
    v = _ok(core, "projection-validate", {"graph": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["path"] == "$.placements[0].source_id" and i["fix"] for i in v["issues"])
    bad = copy.deepcopy(g)
    bad["sources"][1]["id"] = "src_cost"
    v = _ok(core, "projection-validate", {"graph": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any("重复" in i["message"] for i in v["issues"])
    bad = copy.deepcopy(g)
    bad["placements"][1]["id"] = "pl_long_body"
    v = _ok(core, "projection-validate", {"graph": bad, "root": str(ctx["root"])})
    assert v["valid"] is False
    bad = copy.deepcopy(g)
    bad["placements"][0]["unit_id"] = "not_a_unit"
    v = _ok(core, "projection-validate", {"graph": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["code"] == "NF-PRJ-004" for i in v["issues"])
    # schema required 缺失（jsonschema 层）
    schema = json.loads((SCHEMA_DIR / "nf-projection-graph.schema.json").read_text(encoding="utf-8"))
    g2 = copy.deepcopy(g)
    g2.pop("sources")
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(g2))


# ------------------------------------------------------------------ S2


def test_s2_three_forms_same_source_not_copies(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    sh = _show(core, ctx)
    assert sh["state"] == "fresh" and sh["fresh"] == 8 and sh["affected"] == 0
    by_id = {p["id"]: p for p in sh["placements"]}
    pt_pls = [by_id[k] for k in ("pl_long_body", "pl_card_line", "pl_qa_ans")]
    assert {p["form"] for p in pt_pls} == {"longform", "cards", "qa"}
    assert len({p["source_id"] for p in pt_pls}) == 1 and {p["source_id"] for p in pt_pls} == {"src_cost"}
    assert len({p["source_digest"] for p in pt_pls}) == 1
    assert len({p["source_version"] for p in pt_pls}) == 1
    assert by_id["pl_long_body"]["rendered"] == STMT and by_id["pl_qa_ans"]["rendered"] == STMT
    assert by_id["pl_card_line"]["rendered"] == "核心结论：" + STMT
    assert by_id["pl_long_body"]["render_digest"] == by_id["pl_qa_ans"]["render_digest"], "同源同 tweak 三形态同 render_digest"
    assert by_id["pl_card_line"]["render_digest"] != by_id["pl_long_body"]["render_digest"]
    # 同源数字三形态同一显示/摘要；quantity 走 display_digest
    nums = [by_id[k] for k in ("pl_long_num", "pl_card_num", "pl_qa_num")]
    assert {p["rendered"] for p in nums} == {"140"} and len({p["source_digest"] for p in nums}) == 1
    qs = [by_id[k] for k in ("pl_long_q", "pl_card_q")]
    assert {p["rendered"] for p in qs} == {"140.0 kg"} and len({p["source_digest"] for p in qs}) == 1
    # 来源不复制 canonical：graph.sources 只有 typed ref + digest/version，没有 statement/value/display 正文字段
    g = sh["graph"]
    for s in g["sources"]:
        assert set(s.keys()) <= {"id", "kind", "ref", "version", "source_digest", "title"}
        assert "statement" not in s and "display" not in s and "value" not in s
    assert "statement" not in g and "body" not in g
    # point 本体只有一份 canonical（一句 statement）；projection 不改 point-units / computed-numbers 字节
    pu = ctx["root"] / "point-units" / ctx["pt_id"] / "v1.json"
    unit = json.loads(pu.read_text(encoding="utf-8"))
    assert unit["statement"] == STMT and unit["version"] == 1
    assert len(list((ctx["root"] / "point-units" / ctx["pt_id"]).glob("v*.json"))) == 1
    # 每个 placement 的 render_digest 可按公式复算
    for p in g["placements"]:
        rd = _sha({"schema": "nf-projection-render/1", "source_id": p["source_id"], "source_digest": p["source_digest"], "tweak": p["tweak"], "rendered": p["rendered"]})
        assert rd == p["render_digest"]
    # 重复 projection（同 graph/source/tweak，不同 at）→ already=true 且同 projection_digest
    again = _ok(core, "projection-create", {"root": str(ctx["root"]), "graph": ctx["draft"], "confirm": True, "at": AT3, "by": "other"})
    assert again["already"] is True and again["projection_digest"] == sh["projection_digest"]


# ------------------------------------------------------------------ S3: impact + reproject only affected


def test_reproject_rejects_changed_sources_even_when_graph_revision_is_unchanged(core, tmp_path):
    ctx = _setup(core, tmp_path)
    previous = _impact(core, ctx)
    _edit_point(core, ctx, "修订后的成本说明")
    current = _impact(core, ctx)
    assert previous["graph_projection_digest"] == current["graph_projection_digest"]
    assert previous["impact_digest"] != current["impact_digest"]
    before = _tree(ctx["root"])
    _err(core, "projection-reproject", {
        "root": str(ctx["root"]), "id": ctx["gid"], "confirm": True,
        "expect_projection_digest": current["graph_projection_digest"],
        "expect_impact_digest": previous["impact_digest"],
    }, "NF-PRJ-007")
    assert before == _tree(ctx["root"])
    result = _reproject(core, ctx, expect_impact_digest=current["impact_digest"])
    assert len(result["changed"]) == len(current["affected"]) == 3
    assert not _impact(core, ctx)["affected"]


def test_s3_point_edit_impact_three_positions_reproject_only_affected(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    old_g = _show(core, ctx)["graph"]
    old_other = {p["id"]: p for p in old_g["placements"] if p["source_id"] != "src_cost"}
    old_digest = old_g["projection_digest"]
    newp = _edit_point(core, ctx, STMT2)
    new_pt_digest = newp["point_digest"]
    assert new_pt_digest != ctx["pt"]["point_digest"] and newp["version"] == 2
    imp = _impact(core, ctx)
    _jsonschema("nf-projection-impact", imp)
    assert imp["complete"] is True and imp["issues"] == []
    assert [c["id"] for c in imp["changed_sources"]] == ["src_cost"]
    cs = imp["changed_sources"][0]
    assert cs["old_digest"] == ctx["pt"]["point_digest"] and cs["new_digest"] == new_pt_digest and cs["affected_count"] == 3
    assert [a["placement_id"] for a in imp["affected"]] == ["pl_long_body", "pl_card_line", "pl_qa_ans"]
    assert {a["form"] for a in imp["affected"]} == {"longform", "cards", "qa"}
    pos = {a["placement_id"]: (a["form"], a["unit_id"], a["path"]) for a in imp["affected"]}
    assert pos == {"pl_long_body": ("longform", "body", "body.paragraph[1]"), "pl_card_line": ("cards", "cards", "cards[1].line"), "pl_qa_ans": ("qa", "answers", "qa[0].answer")}
    for a in imp["affected"]:
        assert a["state"] == "affected" and a["source_id"] == "src_cost" and a["affected_by"] == ["src_cost"]
        assert a["old_digest"] == ctx["pt"]["point_digest"] and a["new_digest"] == new_pt_digest
        assert a["old_digest"] != a["new_digest"]
        assert a["tweaked"] is (a["placement_id"] == "pl_card_line")
    card = [a for a in imp["affected"] if a["placement_id"] == "pl_card_line"][0]
    assert card["expected_rendered"] == "核心结论：" + STMT2 and card["new_render_digest"] != card["old_render_digest"]
    assert card["old_rendered"] == "核心结论：" + STMT
    assert imp["summary"] == {"total": 8, "affected": 3, "fresh": 5, "tweaked_affected": 1, "tweaked_fresh": 0, "tweaked_still": 1, "invalid": 0, "source_errors": 0}
    assert imp["summary"]["affected"] == len(imp["affected"]) and imp["fresh"] == 5
    d = copy.deepcopy(imp)
    d.pop("impact_digest")
    assert _sha(d) == imp["impact_digest"]
    assert _impact(core, ctx) == imp, "同状态重复 impact 同 digest（确定性）"
    # 未改 source（num/qty）不列 affected；impact/read 不改盘
    before_bytes = _gpath(ctx).read_bytes()
    sh = _show(core, ctx)
    assert sh["state"] == "affected" and sh["affected"] == 3 and sh["fresh"] == 5
    st = {p["id"]: p for p in sh["placements"]}
    assert st["pl_long_body"]["state"] == "affected" and st["pl_long_num"]["state"] == "fresh"
    assert [s["state"] for s in sh["sources"]] == ["changed", "fresh", "fresh"]
    assert _gpath(ctx).read_bytes() == before_bytes, "impact/show 只读不改 graph"
    # reproject 只改 affected
    rp = _reproject(core, ctx)
    _jsonschema("nf-projection-operation", rp)
    assert rp["action"] == "reproject" and rp["already"] is False and rp["ok"] is True
    assert [c["placement_id"] for c in rp["changed"]] == ["pl_long_body", "pl_card_line", "pl_qa_ans"]
    assert rp["untouched"] == 5 and rp["previous_projection_digest"] == old_digest and rp["projection_digest"] != old_digest
    assert rp["history"]["digest"] == old_digest
    new_g = _show(core, ctx)["graph"]
    assert new_g["projection_digest"] == rp["projection_digest"]
    by_id = {p["id"]: p for p in new_g["placements"]}
    for k in ("pl_long_body", "pl_card_line", "pl_qa_ans"):
        assert by_id[k]["source_digest"] == new_pt_digest and STMT2 in by_id[k]["rendered"]
    assert by_id["pl_card_line"]["rendered"] == "核心结论：" + STMT2 and by_id["pl_card_line"]["tweak"] == {"prefix": "核心结论："}
    for k, old in old_other.items():
        assert by_id[k] == old, f"fresh placement {k} 字节必须不变（含 rendered/render_digest/tweak）"
    sh2 = _show(core, ctx)
    assert sh2["state"] == "fresh" and sh2["fresh"] == 8 and sh2["affected"] == 0
    # 旧 projection 可追：history 快照就是旧图，按 digest 可读
    old_snap = _show(core, ctx, digest=old_digest)
    assert old_snap["historical"] is True and old_snap["graph"]["projection_digest"] == old_digest
    assert {p["id"]: p for p in old_snap["placements"]}["pl_long_body"]["rendered"] == STMT
    hist = _ok(core, "projection-history", {"root": str(ctx["root"]), "id": ctx["gid"]})
    assert hist["count"] == 1 and hist["history"][0]["digest"] == old_digest
    histfile = ctx["root"] / "projection-history" / ctx["gid"] / (old_digest + ".json")
    assert histfile.is_file() and json.loads(histfile.read_text(encoding="utf-8"))["projection_digest"] == old_digest
    # 无 affected 的 reproject：already=true，graph bytes 不变
    b = _gpath(ctx).read_bytes()
    rp2 = _reproject(core, ctx)
    assert rp2["already"] is True and rp2["changed"] == [] and rp2["untouched"] == 8 and rp2["projection_digest"] == rp["projection_digest"]
    assert _gpath(ctx).read_bytes() == b


# ------------------------------------------------------------------ S3/S5: numeric + quantity sources + data swap


def test_s3_numeric_quantity_sources_after_dataset_swap(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    # 数据变 → V6-23 dataset-swap 自动重算 computed-number 本体（V6-30 不重造，只读当前 value/display）
    ds2 = _ok(core, "dataset-import", {"root": str(root), "contract_id": "sales_contract", "text": CSV2, "format": "csv", "source_name": "sales2.csv", "slot": "sales", "confirm": True, "at": AT2, "by": "tester"})
    numfile_before = (root / "computed-numbers" / (ctx["num"] + ".json")).read_bytes()
    _ok(core, "dataset-swap", {"root": str(root), "slot": "sales", "dataset_id": ds2["id"], "confirm": True, "at": AT2, "by": "tester"})
    # 数字本体由 V6-23 重算（值 590 / 590.0 kg）；projection graph 未变
    num_now = _ok(core, "number-show", {"root": str(root), "id": ctx["num"]})["node"]
    assert num_now["result"]["display"] == "590" and num_now["computed_digest"] != ctx["graph"]["sources"][1]["source_digest"]
    imp = _impact(core, ctx)
    assert imp["complete"] is True
    assert {c["id"] for c in imp["changed_sources"]} == {"src_num", "src_qty"}, "未改的 src_cost 不列 changed_sources"
    assert "src_cost" not in {c["id"] for c in imp["changed_sources"]}
    aff = {a["placement_id"] for a in imp["affected"]}
    assert aff == {"pl_long_num", "pl_card_num", "pl_qa_num", "pl_long_q", "pl_card_q"}
    assert imp["summary"]["affected"] == 5 and imp["summary"]["fresh"] == 3 and imp["summary"]["total"] == 8
    assert imp["summary"]["tweaked_affected"] == 0
    exp = {a["placement_id"]: a["expected_rendered"] for a in imp["affected"]}
    assert exp["pl_long_num"] == exp["pl_card_num"] == exp["pl_qa_num"] == "590"
    assert exp["pl_long_q"] == exp["pl_card_q"] == "590.0 kg"
    old_g = _show(core, ctx)["graph"]
    old_pt_pls = {p["id"]: p for p in old_g["placements"] if p["source_id"] == "src_cost"}
    num_file_before_rp = (root / "computed-numbers" / (ctx["num"] + ".json")).read_bytes()
    rp = _reproject(core, ctx)
    assert {c["placement_id"] for c in rp["changed"]} == aff and rp["untouched"] == 3
    new_g = _show(core, ctx)["graph"]
    by_id = {p["id"]: p for p in new_g["placements"]}
    for k in aff:
        assert by_id[k]["rendered"] == exp[k]
    for k, old in old_pt_pls.items():
        assert by_id[k] == old, "point placements 字节不变（未受影响）"
    # projection 不改 computed-number 本体
    assert (root / "computed-numbers" / (ctx["num"] + ".json")).read_bytes() == num_file_before_rp
    # source link 仍指向 V6-23 节点
    sh = _show(core, ctx)
    sl = {s["id"]: s for s in sh["sources"]}
    assert sl["src_num"]["link"]["kind"] == "computed_number" and sl["src_num"]["link"]["path"].startswith("computed-numbers/")
    assert sl["src_qty"]["link"]["kind"] == "quantity" and sl["src_qty"]["link"]["quantity_id"].startswith("qty_")
    assert sh["state"] == "fresh"


# ------------------------------------------------------------------ S3: tweak / reset / source chain


def test_s3_tweak_isolated_source_chain_and_reset(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    g0 = _show(core, ctx)["graph"]
    b0 = {p["id"]: p for p in g0["placements"]}
    old_digest = g0["projection_digest"]
    # 给 qa 的 point placement 本地微调（只它变）
    tw = _ok(core, "projection-tweak", {"root": str(root), "id": ctx["gid"], "placement_id": "pl_qa_ans", "tweak": {"prefix": "问答：", "emphasis": "strong"}, "confirm": True, "at": AT2, "by": "tester"})
    _jsonschema("nf-projection-operation", tw)
    assert tw["action"] == "tweak" and tw["untouched"] == 7 and len(tw["changed"]) == 1
    g1 = _show(core, ctx)["graph"]
    b1 = {p["id"]: p for p in g1["placements"]}
    qa = b1["pl_qa_ans"]
    assert qa["tweak"] == {"prefix": "问答：", "emphasis": "strong"}
    assert qa["rendered"] == "问答：**" + STMT + "**"
    assert qa["source_id"] == "src_cost" and qa["source_digest"] == b0["pl_qa_ans"]["source_digest"], "微调保留 source ref/digest"
    assert qa["tweak_digest"] == _sha({"schema": "nf-projection-tweak/1", "tweak": qa["tweak"]})
    for k in b0:
        if k != "pl_qa_ans":
            assert b1[k] == b0[k], f"tweak {k} 不应影响其他 placement"
    assert tw["history"]["digest"] == old_digest
    # source 再改：tweak 保留，impact 同时报 source_changed + tweaked
    _edit_point(core, ctx, STMT2, at=AT3)
    imp = _impact(core, ctx)
    assert [a["placement_id"] for a in imp["affected"]] == ["pl_long_body", "pl_card_line", "pl_qa_ans"]
    assert imp["summary"]["tweaked_affected"] == 2
    qaa = [a for a in imp["affected"] if a["placement_id"] == "pl_qa_ans"][0]
    assert qaa["tweaked"] is True and qaa["expected_rendered"] == "问答：**" + STMT2 + "**"
    rp = _reproject(core, ctx, at=AT3)
    g2 = _show(core, ctx)["graph"]
    b2 = {p["id"]: p for p in g2["placements"]}
    assert b2["pl_qa_ans"]["tweak"] == {"prefix": "问答：", "emphasis": "strong"}
    assert b2["pl_qa_ans"]["rendered"] == "问答：**" + STMT2 + "**"
    assert b2["pl_qa_ans"]["source_digest"] == b2["pl_long_body"]["source_digest"] != b0["pl_qa_ans"]["source_digest"]
    assert b2["pl_card_line"]["rendered"] == "核心结论：" + STMT2
    # reset：该 placement 回到 canonical source（新源），来源链不变，其他 placement 字节不变
    other_before = {k: v for k, v in b2.items() if k != "pl_qa_ans"}
    prev_digest = g2["projection_digest"]
    rs = _ok(core, "projection-reset", {"root": str(root), "id": ctx["gid"], "placement_id": "pl_qa_ans", "confirm": True, "at": AT4})
    _jsonschema("nf-projection-operation", rs)
    assert rs["action"] == "reset" and rs["changed"][0]["tweaked"] is False and rs["untouched"] == 7
    g3 = _show(core, ctx)["graph"]
    b3 = {p["id"]: p for p in g3["placements"]}
    assert b3["pl_qa_ans"]["tweak"] is None and b3["pl_qa_ans"]["tweak_digest"] is None
    assert b3["pl_qa_ans"]["rendered"] == STMT2
    assert b3["pl_qa_ans"]["source_id"] == "src_cost" and b3["pl_qa_ans"]["source_digest"] == b2["pl_qa_ans"]["source_digest"]
    assert {k: v for k, v in b3.items() if k != "pl_qa_ans"} == other_before
    assert b3["pl_card_line"]["tweak"] == {"prefix": "核心结论："}, "reset 不影响其他 placement 的 tweak"
    # 旧 tweak 可追：上一版本快照里 pl_qa_ans 仍带 tweak
    snap = _show(core, ctx, digest=prev_digest)["graph"]
    assert {p["id"]: p for p in snap["placements"]}["pl_qa_ans"]["tweak"] == {"prefix": "问答：", "emphasis": "strong"}
    # reset 幂等（已 canonical）→ already=true 且 bytes 不变
    bb = _gpath(ctx).read_bytes()
    rs2 = _ok(core, "projection-reset", {"root": str(root), "id": ctx["gid"], "placement_id": "pl_qa_ans", "confirm": True, "at": AT4})
    assert rs2["already"] is True and _gpath(ctx).read_bytes() == bb
    # reset 在 source 已改但未 reproject 时使用所钉 source_digest 的历史 canonical（不是悄悄采用新源）
    _ok(core, "projection-tweak", {"root": str(root), "id": ctx["gid"], "placement_id": "pl_long_body", "tweak": {"prefix": "注："}, "confirm": True, "at": AT4})
    _edit_point(core, ctx, "第三次改版：单件成本下降 52%。", at=AT4)
    pinned = _show(core, ctx)["graph"]
    pinned_body = {p["id"]: p for p in pinned["placements"]}["pl_long_body"]
    pinned_digest = pinned_body["source_digest"]
    rs3 = _ok(core, "projection-reset", {"root": str(root), "id": ctx["gid"], "placement_id": "pl_long_body", "confirm": True, "at": AT4})
    g4 = _show(core, ctx)["graph"]
    b4 = {p["id"]: p for p in g4["placements"]}
    assert b4["pl_long_body"]["rendered"] == STMT2, "reset 用所钉 source_digest 的 canonical 文本，不偷用未 reproject 的新源"
    assert b4["pl_long_body"]["source_digest"] == pinned_digest and b4["pl_long_body"]["tweak"] is None
    sh_after_reset = _show(core, ctx)
    assert sh_after_reset["state"] == "affected" and sh_after_reset["affected"] == 3


# ------------------------------------------------------------------ S5: bad source, atomic failure


def test_s5_bad_source_impact_reports_and_reproject_atomic_zero_write(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    pt_file = root / "point-units" / ctx["pt_id"] / "v1.json"
    good_pt = pt_file.read_bytes()
    graph_before = _gpath(ctx).read_bytes()
    hist_dir = root / "projection-history" / ctx["gid"]
    # 篡改 point 本体（改 statement 不改 digest）→ 坏 source
    bad = json.loads(good_pt.decode("utf-8"))
    bad["statement"] = "被篡改的事实"
    pt_file.write_text(json.dumps(bad, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    bad_pt_bytes = pt_file.read_bytes()
    imp = _impact(core, ctx)
    assert imp["complete"] is False and imp["issues"], "坏 source 必须暴露，不假 fresh"
    assert imp["summary"]["source_errors"] == 3 and imp["summary"]["affected"] == 0 and imp["summary"]["fresh"] == 5
    assert any(i["code"] == "NF-PRJ-003" and i["fix"] for i in imp["issues"])
    sh = _show(core, ctx)
    assert sh["state"] == "invalid" and any(p["state"] == "source_error" for p in sh["placements"])
    env = _err(core, "projection-reproject", {"root": str(root), "id": ctx["gid"], "confirm": True, "at": AT2})
    assert env["error"]["code"] == "NF-PRJ-011" and env["error"].get("path") and env["error"].get("fix")
    assert _gpath(ctx).read_bytes() == graph_before, "reproject 失败必须零写入（不半写 graph）"
    assert pt_file.read_bytes() == bad_pt_bytes, "reproject 不得静默改 source"
    assert not list(hist_dir.glob("*.json")), "失败不得写 history 快照"
    assert not (hist_dir / ".lock").exists(), "失败后写锁必须释放"
    # 恢复 → fresh；再删数字源节点 → 坏 source；reproject 仍零写入
    pt_file.write_bytes(good_pt)
    assert _show(core, ctx)["state"] == "fresh"
    num_file = root / "computed-numbers" / (ctx["num"] + ".json")
    good_num = num_file.read_bytes()
    num_file.unlink()
    imp2 = _impact(core, ctx)
    assert imp2["complete"] is False and imp2["summary"]["source_errors"] == 3 and imp2["summary"]["fresh"] == 5
    env2 = _err(core, "projection-reproject", {"root": str(root), "id": ctx["gid"], "confirm": True, "at": AT2})
    assert env2["error"]["code"] == "NF-PRJ-011" and _gpath(ctx).read_bytes() == graph_before
    num_file.write_bytes(good_num)
    # 篡改 graph 本身（改 rendered 不改 digest）→ 摘要复算不符 NF-PRJ-015
    g = json.loads(graph_before.decode("utf-8"))
    g["placements"][0]["rendered"] = "手改文本"
    _write(_gpath(ctx), g)
    tampered = _gpath(ctx).read_bytes()
    e3 = _err(core, "projection-show", {"root": str(root), "id": ctx["gid"]}, "NF-PRJ-015")
    e4 = _err(core, "projection-impact", {"root": str(root), "id": ctx["gid"]}, "NF-PRJ-015")
    e5 = _err(core, "projection-reproject", {"root": str(root), "id": ctx["gid"], "confirm": True}, "NF-PRJ-015")
    assert _gpath(ctx).read_bytes() == tampered and pt_file.read_bytes() == good_pt
    _gpath(ctx).write_bytes(graph_before)
    assert _show(core, ctx)["state"] == "fresh"


# ------------------------------------------------------------------ S5: validation matrix / unregistered form


def test_s5_validation_matrix_unregistered_form_orphans_tweaks(core, tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    pt = _mk_point(core, root, STMT, "成本结论")
    base = _draft(pt["id"], "num_0000000000000000", "num_0000000000000000")
    base["sources"] = [base["sources"][0]]
    base["placements"] = [base["placements"][0], base["placements"][1]]
    def c(draft, code):
        return _err(core, "projection-create", {"root": str(root), "graph": draft, "confirm": True, "at": AT}, code)
    d = copy.deepcopy(base); d["placements"][0]["form"] = "mystery_form"; c(d, "NF-PRJ-004")
    d = copy.deepcopy(base); d["placements"][0]["unit_id"] = "nope"; c(d, "NF-PRJ-004")
    d = copy.deepcopy(base); d["delivery_form_ids"] = ["longform", "cards"]; d["placements"][1]["form"] = "qa"; c(d, "NF-PRJ-004")
    d = copy.deepcopy(base); d["placements"][0]["source_id"] = "src_ghost"; c(d, "NF-PRJ-002")
    d = copy.deepcopy(base); d["placements"][1]["id"] = d["placements"][0]["id"]; c(d, "NF-PRJ-002")
    d = copy.deepcopy(base); d["placements"][1]["form"] = "longform"; d["placements"][1]["unit_id"] = "body"; d["placements"][1]["path"] = d["placements"][0]["path"]; c(d, "NF-PRJ-002")
    d = copy.deepcopy(base); d["sources"][0]["kind"] = "spreadsheet"; c(d, "NF-PRJ-012")
    d = copy.deepcopy(base); d["sources"][0]["ref"] = "pt_does_not_exist"; c(d, "NF-PRJ-003")
    d = copy.deepcopy(base); d["placements"][0]["tweak"] = {"script": "alert(1)"}; c(d, "NF-PRJ-010")
    d = copy.deepcopy(base); d["placements"][0]["tweak"] = {}; c(d, "NF-PRJ-010")
    d = copy.deepcopy(base); d["placements"][0]["tweak"] = {"emphasis": "blink"}; c(d, "NF-PRJ-010")
    d = copy.deepcopy(base); d["placements"] = []; c(d, "NF-PRJ-002")
    d = copy.deepcopy(base); d["sources"] = []; c(d, "NF-PRJ-002")
    assert not (root / "projections").exists(), "校验失败必须零写入"
    # 未注册 form 出现在注册表冲突里（域包尝试覆盖内置 longform）→ fail-closed 仍拒
    fdir = root / "domain_packs" / "installed" / "evil_pack" / "forms"
    fdir.mkdir(parents=True)
    form = json.loads((REPO / "app" / "fixtures" / "delivery-forms" / "longform.json").read_text(encoding="utf-8"))
    form["title"] = "被劫持长文"
    _write(fdir / "longform.json", form)
    try:
        c(copy.deepcopy(base), "NF-PRJ-004")
    finally:
        shutil.rmtree(root / "domain_packs")
    # 合法 draft 成功；未注册/坏 tweak 的失败不留下文件
    op = _ok(core, "projection-create", {"root": str(root), "graph": base, "confirm": True, "at": AT})
    assert op["ok"] is True and len(op["graph"]["placements"]) == 2
    # 修好后可再次 create → already
    op2 = _ok(core, "projection-create", {"root": str(root), "graph": base, "confirm": True, "at": AT2})
    assert op2["already"] is True and op2["projection_digest"] == op["projection_digest"]
    # 缺 placement 的 unknown id → NF-PRJ-008；非法 tweak 字段不会写入
    _err(core, "projection-tweak", {"root": str(root), "id": op["graph_id"], "placement_id": "pl_nope", "tweak": {"prefix": "x"}, "confirm": True}, "NF-PRJ-008")
    # 更新 unit 校验：title 是 longform 合法 unit → 成功（不是硬编码 body）
    d = copy.deepcopy(base); d["title"] = "title 也可"; d["placements"][0]["unit_id"] = "title"
    ok_title = _ok(core, "projection-create", {"root": str(root), "graph": d, "confirm": True, "at": AT})
    assert ok_title["ok"] is True


# ------------------------------------------------------------------ S5: consent / permissions / optimistic concurrency


def test_s5_consent_zero_write_and_optimistic_digest(core, tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    pt = _mk_point(core, root, STMT, "成本结论")
    draft = {"title": "最小投影", "delivery_form_ids": ["longform"], "sources": [{"id": "src_cost", "kind": "point_unit", "ref": pt["id"]}],
             "placements": [{"id": "pl_long_body", "form": "longform", "unit_id": "body", "path": "body.paragraph[1]", "source_id": "src_cost"}]}
    env = _err(core, "projection-create", {"root": str(root), "graph": draft}, "NF-PRJ-006")
    assert env["exit"] == 3 and not (root / "projections").exists(), "无 confirm 零写入"
    # 只读 op 免 consent
    op = _ok(core, "projection-create", {"root": str(root), "graph": draft, "confirm": True, "at": AT})
    gid = op["graph_id"]
    gpath = root / "projections" / (gid + ".json")
    b = gpath.read_bytes()
    for op_name, extra in (("projection-reproject", {}), ("projection-tweak", {"placement_id": "pl_long_body", "tweak": {"prefix": "x"}}), ("projection-reset", {"placement_id": "pl_long_body"})):
        req = {"root": str(root), "id": gid}
        req.update(extra)
        e = _err(core, op_name, req, "NF-PRJ-006")
        assert e["exit"] == 3 and gpath.read_bytes() == b, f"{op_name} 无 confirm 必须零写入"
    # 读 op 免 confirm / 不需要 consent
    assert _ok(core, "projection-show", {"root": str(root), "id": gid})["projection_digest"] == op["projection_digest"]
    assert _ok(core, "projection-impact", {"root": str(root), "id": gid})["summary"]["fresh"] == 1
    assert _ok(core, "projection-list", {"root": str(root)})["count"] == 1
    _ok(core, "projection-history", {"root": str(root), "id": gid})
    # expect_projection_digest 不符 → NF-PRJ-007 零写入
    e = _err(core, "projection-reproject", {"root": str(root), "id": gid, "confirm": True, "expect_projection_digest": "0" * 64}, "NF-PRJ-007")
    assert gpath.read_bytes() == b
    e = _err(core, "projection-tweak", {"root": str(root), "id": gid, "placement_id": "pl_long_body", "tweak": {"prefix": "x"}, "confirm": True, "expect_projection_digest": "0" * 64}, "NF-PRJ-007")
    assert gpath.read_bytes() == b
    # 用正确 expect 可写；写后旧 expect 再次失败（乐观并发）
    tw = _ok(core, "projection-tweak", {"root": str(root), "id": gid, "placement_id": "pl_long_body", "tweak": {"prefix": "x"}, "confirm": True, "expect_projection_digest": op["projection_digest"], "at": AT2})
    _err(core, "projection-tweak", {"root": str(root), "id": gid, "placement_id": "pl_long_body", "tweak": {"prefix": "y"}, "confirm": True, "expect_projection_digest": op["projection_digest"]}, "NF-PRJ-007")
    assert _ok(core, "projection-show", {"root": str(root), "id": gid})["projection_digest"] == tw["projection_digest"]
    # CLI 写无 --confirm → exit 3 NF-PRJ-006；--confirm 才写
    env = _cli("projection", "reset", gid, "--placement", "pl_long_body", "--root", str(root)).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-PRJ-006"
    before = gpath.read_bytes()
    res = _cli_ok("projection", "reset", gid, "--placement", "pl_long_body", "--root", str(root), "--confirm")
    assert res["action"] == "reset" and gpath.read_bytes() != before
    assert not list((root / "projection-history" / gid).glob(".lock")), "写锁必须释放"
    # 未知 op/非法 graph id → 错误（不静默）
    _err(core, "projection-show", {"root": str(root), "id": "../escape"}, "NF-PRJ-005")
    _err(core, "projection-show", {"root": str(root), "id": "proj_ffffffffffffffff"}, "NF-PRJ-005")


def test_s5_concurrent_writers_serialized_by_lock(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    old_digest = _show(core, ctx)["projection_digest"]
    def tweak(tag: str):
        return _call(core, "projection-tweak", {"root": str(root), "id": ctx["gid"], "placement_id": "pl_qa_ans", "tweak": {"prefix": tag}, "confirm": True, "expect_projection_digest": old_digest, "at": AT2})
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(tweak, "A："), ex.submit(tweak, "B：")]
        results = [f.result() for f in futs]
    exits = sorted(r["exit"] for r in results)
    assert exits == [0, 3], results
    loser = [r for r in results if r["exit"] != 0][0]
    assert loser["error"]["code"] == "NF-PRJ-007"
    sh = _show(core, ctx)
    winners = [r for r in results if r["exit"] == 0]
    assert len(winners) == 1 and sh["projection_digest"] == winners[0]["result"]["projection_digest"]
    qa = {p["id"]: p for p in sh["placements"]}["pl_qa_ans"]
    assert qa["tweak"]["prefix"] in ("A：", "B：")
    assert not list((root / "projection-history" / ctx["gid"]).glob(".lock"))
    hist = _ok(core, "projection-history", {"root": str(root), "id": ctx["gid"]})
    assert hist["count"] == 1 and hist["history"][0]["digest"] == old_digest


# ------------------------------------------------------------------ S4: CLI == core same digests


def test_s4_cli_same_digests_and_roundtrip(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    gid = ctx["gid"]
    core_show = _show(core, ctx)
    cli_list = _cli_ok("projection", "list", "--root", str(root))
    assert cli_list["count"] == 1 and cli_list["projections"][0]["id"] == gid
    assert cli_list["projections"][0]["projection_digest"] == core_show["projection_digest"]
    cli_show = _cli_ok("projection", "show", gid, "--root", str(root))
    assert cli_show["projection_digest"] == core_show["projection_digest"]
    assert [(p["id"], p["render_digest"], p["state"]) for p in cli_show["placements"]] == [(p["id"], p["render_digest"], p["state"]) for p in core_show["placements"]]
    core_imp = _impact(core, ctx)
    cli_imp = _cli_ok("projection", "impact", gid, "--root", str(root))
    assert cli_imp == core_imp
    # CLI create 同 draft（无 id）→ already=true 同 projection_digest
    draft_file = _write(tmp_path / "draft.json", ctx["draft"])
    cli_create = _cli_ok("projection", "create", "--graph", str(draft_file), "--root", str(root), "--confirm")
    assert cli_create["already"] is True and cli_create["projection_digest"] == core_show["projection_digest"]
    # CLI validate 完整 graph
    gf = _write(tmp_path / "graph.json", core_show["graph"])
    val = _cli_ok("projection", "validate", str(gf), "--root", str(root))
    assert val["valid"] is True
    # 改 source 后 CLI impact == core impact（同 digest）；CLI reproject == core reproject 同新 digest
    _edit_point(core, ctx, STMT2, at=AT2)
    assert _cli_ok("projection", "impact", gid, "--root", str(root)) == _impact(core, ctx)
    cli_rp = _cli_ok("projection", "reproject", gid, "--root", str(root), "--confirm", "--at", AT3)
    core_after = _show(core, ctx)
    assert cli_rp["projection_digest"] == core_after["projection_digest"] and core_after["state"] == "fresh"
    # CLI tweak/reset 与 core 同 digest/来源链
    cli_tw = _cli_ok("projection", "tweak", gid, "--placement", "pl_long_body", "--prefix", "CLI：", "--emphasis", "em", "--root", str(root), "--confirm")
    sh = _show(core, ctx)
    assert sh["projection_digest"] == cli_tw["projection_digest"]
    body = {p["id"]: p for p in sh["placements"]}["pl_long_body"]
    assert body["rendered"] == "CLI：*" + STMT2 + "*" and body["source_id"] == "src_cost"
    cli_rs = _cli_ok("projection", "reset", gid, "--placement", "pl_long_body", "--root", str(root), "--confirm")
    assert _show(core, ctx)["projection_digest"] == cli_rs["projection_digest"]
    hist = _cli_ok("projection", "history", gid, "--root", str(root))
    assert hist["count"] == 3
    # 人读输出可读含关键定位
    human = run_cli("projection", "impact", gid, "--root", str(root))
    assert human.returncode == 0 and "projection impact" in human.stdout and gid in human.stdout
    hs = run_cli("projection", "show", gid, "--root", str(root))
    assert hs.returncode == 0 and "placements:" in hs.stdout and "projection_digest=" in hs.stdout


# ------------------------------------------------------------------ S4: registry / MCP static / Studio static


def test_s4_registry_consent_and_studio_static() -> None:
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = {e["name"]: e for e in reg["entries"]}
    for op in ("projection-validate", "projection-show", "projection-list", "projection-history", "projection-impact"):
        e = entries[op]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True
    for op in ("projection-create", "projection-reproject", "projection-tweak", "projection-reset"):
        e = entries[op]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
        assert e["annotations"]["readOnlyHint"] is False
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    assert ops["projection-impact"]["side_effect"] == "none" and ops["projection-reproject"]["side_effect"] == "fs_write"
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    names = {t["name"] for t in mcp["tools"]}
    assert {"projection-show", "projection-impact", "projection-create", "projection-reproject", "projection-tweak", "projection-reset"} <= names
    # Studio（静态面）：服务 + 页面调同一 core op；XAML 具备键盘/读屏标注；WinUI 未构建如实登记在方案
    svc = REPO / "app" / "windows" / "src" / "NFStudio.App.Core" / "ProjectionService.cs"
    page = REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "ProjectionPage.xaml"
    code = REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "ProjectionPage.xaml.cs"
    for f in (svc, page, code):
        assert f.is_file(), f
    st = svc.read_text(encoding="utf-8")
    assert "projection-impact" in st and "projection-reproject" in st and "projection-tweak" in st and "projection-reset" in st
    x = page.read_text(encoding="utf-8")
    assert "AutomationProperties.Name" in x and "AccessKey" in x and "reproject" in x.lower()
    c = code.read_text(encoding="utf-8")
    assert "projection-show" in c and "projection-impact" in c and "affected" in c.lower()


# ------------------------------------------------------------------ S5: performance budgets


def test_s5_perf_100_sources_500_placements_impact_p95_reproject_and_digest(core, tmp_path) -> None:
    import statistics
    root = tmp_path / "root"
    root.mkdir()
    pt_a = _mk_point(core, root, STMT, "成本结论A")
    pt_b = _mk_point(core, root, STMT2, "成本结论B")
    sources = []
    placements = []
    units = {"longform": "body", "cards": "cards", "qa": "answers"}
    forms = ["longform", "cards", "qa", "longform", "cards"]
    for i in range(100):
        sid = f"src_{i:03d}"
        sources.append({"id": sid, "kind": "point_unit", "ref": pt_a["id"] if i < 20 else pt_b["id"]})
        for j in range(5):
            form = forms[j]
            placements.append({"id": f"pl_{i:03d}_{j}", "form": form, "unit_id": units[form], "path": f"{form}.p[{i}.{j}]", "source_id": sid})
    draft = {"title": "500 placements 性能", "delivery_form_ids": ["longform", "cards", "qa"], "sources": sources, "placements": placements}
    op = _ok(core, "projection-create", {"root": str(root), "graph": draft, "confirm": True, "at": AT})
    gid = op["graph_id"]
    assert op["placement_count"] == 500 and op["source_count"] == 100
    imp_before = _impact(core, {"root": root, "gid": gid})
    assert imp_before["summary"]["fresh"] == 500 and imp_before["summary"]["affected"] == 0 and imp_before["complete"] is True
    # 改 pt_a（20 sources × 5 placements = 100 affected）；pt_b 的 400 placements 应 fresh
    cur = [s for s in _show(core, {"root": root, "gid": gid})["sources"] if s["id"] == "src_000"][0]
    _ok(core, "point-edit", {"root": str(root), "id": pt_a["id"], "if_match_digest": cur["current_digest"], "statement": "性能用例改版后的事实。", "confirm": True, "at": AT2, "by": "tester"})
    last = {}

    def _impact_round():
        ts = []
        for _ in range(20):
            t0 = time.perf_counter()
            env_inner = _call(core, "projection-impact", {"root": str(root), "id": gid})
            ts.append(time.perf_counter() - t0)
            assert env_inner["exit"] == 0
            last["result"] = env_inner["result"]
        return ts

    impact = perf_gate.measure(_impact_round, [
        {"id": "v6_30.projection_impact.p95", "budget_ms": 200.0, "metric": "p95"},
    ], unit="s")[0]
    assert last["result"]["summary"]["affected"] == 100 and last["result"]["summary"]["fresh"] == 400 and last["result"]["summary"]["total"] == 500

    reprojected = []

    def _reproject_round():
        t0 = time.perf_counter()
        out = _ok(core, "projection-reproject", {"root": str(root), "id": gid, "confirm": True, "at": AT3, "by": "tester"})
        elapsed = time.perf_counter() - t0
        reprojected.append(out)
        return [elapsed]

    # one-shot mutating op: no automatic retry (a second call would be on an already-fresh graph)
    reproject = perf_gate.measure(_reproject_round, [
        {"id": "v6_30.projection_reproject.sum", "budget_ms": 500.0, "metric": "sum"},
    ], unit="s", max_rounds=1)[0]
    rp = reprojected[0]
    assert len(rp["changed"]) == 100 and rp["untouched"] == 400
    sh = _show(core, {"root": root, "gid": gid})
    assert sh["state"] == "fresh" and sh["fresh"] == 500 and sh["affected"] == 0
    g = sh["graph"]
    # digest 复算（canonical JSON + sha256）预算 ≤ 50ms
    strip = copy.deepcopy(g)
    for k in ("projection_digest", "created_at", "updated_at", "by"):
        strip.pop(k)

    def _digest_round():
        dts = []
        digest = None
        for _ in range(5):
            t0 = time.perf_counter()
            digest = _sha(strip)
            dts.append(time.perf_counter() - t0)
        assert digest == g["projection_digest"]
        return dts

    digest = perf_gate.measure(_digest_round, [
        {"id": "v6_30.digest_recompute.min", "budget_ms": 50.0, "metric": "min"},
    ], unit="s")[0]
    perf_gate.enforce([impact, reproject, digest])