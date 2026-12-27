"""V6-24 数据陈旧标记 E2E：真实 nf-app-core + nf_app CLI。

覆盖 S1 报告模型/摘要可复算；S2 数据变化 → node/document/table/card/paragraph 逐项 stale/path/旧稿可看；
预检与 can-build 计入并阻断；S3 一键重算只动 stale（fresh 节点字节不变）、旧值/旧 trace/旧 report 保留、
失败整次回滚无半写、ignore 记录但仍 stale、重复幂等、数据回退、多输出/跨类；S4 CLI==core 同 report_digest/
consent/只读；S5 性能、未知、安全与错误矩阵。不使用 mock；只读断言用树快照逐字节比较。
"""

from __future__ import annotations

import copy
import hashlib
import json
import time
from pathlib import Path

import pytest

import perf_gate

from conftest import REPO, run_cli_inprocess as run_cli, run_core_raw

SCHEMA = REPO / "app" / "schema"
AT = "2026-12-17T02:00:00+08:00"
AT2 = "2026-12-17T03:00:00+08:00"
AT3 = "2026-12-17T04:00:00+08:00"


# ------------------------------------------------------------------ helpers


def _schema(name: str) -> dict:
    return json.loads((SCHEMA / (name + ".schema.json")).read_text(encoding="utf-8"))


def _validate(name: str, obj) -> None:
    import jsonschema

    jsonschema.Draft202012Validator(_schema(name)).validate(obj)


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha(obj_or_text) -> str:
    text = obj_or_text if isinstance(obj_or_text, str) else _canon(obj_or_text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _report_digest(report: dict) -> str:
    body = {k: v for k, v in report.items() if k not in ("id", "generated_at", "report_digest", "acks")}
    return _sha(body)


def _core(core: Path, op: str, req: dict) -> dict:
    code, out, err = run_core_raw(core, op, req)
    assert out, (op, err[:500])
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (op, env["exit"], code)
    return env


def _core_ok(core: Path, op: str, req: dict) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is True and env["exit"] == 0, (op, env.get("error"), str(env.get("result"))[:800])
    return env["result"]


def _core_err(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is False and env["exit"] != 0, (op, env)
    assert env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env["error"]
    if code:
        assert env["error"]["code"] == code, (op, code, env["error"])
    return env


def _cli_ok(*args: str) -> dict:
    res = run_cli(*args, "--json")
    env = res.envelope()
    assert env["ok"] is True and env["exit"] == 0, (args, env, res.stderr[:800])
    return env["result"]


def _cli(core: Path, op: str, req: dict, code: str) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is False and env["error"]["code"] == code, (op, code, env.get("error"))
    return env


def _tree(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def P(decimals: int = 2, scale: str = "decimal", rounding: str = "half_up", grouping: bool = False) -> dict:
    return {"decimals": decimals, "scale": scale, "rounding": rounding, "grouping": grouping}


def agg(op: str, column: str | None = "amount", where: dict | None = None) -> dict:
    a: dict = {"op": op}
    if column is not None:
        a["column"] = column
    if where:
        a["where"] = where
    return a


def F_sum(where=None, **kw) -> dict:
    f = agg("sum", "amount", where)
    f["precision"] = P(**kw)
    return f


def F_ratio(num: dict, den: dict, **kw) -> dict:
    return {"op": "ratio", "numerator": num, "denominator": den, "precision": P(**kw)}


def _eval(core: Path, root: Path, formula: dict, name: str = "n", slot: str = "sales", dataset_id: str | None = None) -> dict:
    req = {"root": str(root), "formula": formula, "name": name}
    if dataset_id:
        req["dataset_id"] = dataset_id
    else:
        req["slot"] = slot
    return _core_ok(core, "number-eval", req)


def _save(core: Path, root: Path, formula: dict, name: str, slot: str = "sales", **kw) -> dict:
    req = {"root": str(root), "formula": formula, "name": name, "slot": slot,
           "confirm": True, "at": AT, "by": "tester"}
    req.update(kw)
    r = _core_ok(core, "number-save", req)
    _validate("nf-computed-number-operation", r)
    return r


# ------------------------------------------------------------------ fixtures

COLUMNS = [
    {"name": "region", "type": "string", "required": True},
    {"name": "month", "type": "date", "required": True},
    {"name": "amount", "type": "number"},
    {"name": "qty", "type": "integer", "required": True, "minimum": 1},
    {"name": "note", "type": "string"},
]

MAIN_CSV = (
    "region,month,amount,qty,note\n"
    "east,2024-03-01,50,5,a\n"
    "east,2025-03-01,70,7,b\n"
    "east,2025-04-01,20,2,c\n"
    "east,2026-03-01,105,10,d\n"
    "east,2026-04-01,15,1,h\n"
    "west,2025-07-01,,3,e\n"
    "west,2026-03-01,60,6,f\n"
    "north,2026-05-01,0,1,g\n"
    "north,2025-05-01,0,2,i\n"
)

MAIN_V2_CSV = main_v2 = MAIN_CSV.replace("east,2024-03-01,50,5,a", "east,2024-03-01,500,5,a")


def _contract(cid: str = "sales_contract", columns=None, pk=None) -> dict:
    c = {
        "schema": "nf-dataset-contract/1", "id": cid, "title": "销售明细", "version": "1.0.0",
        "columns": copy.deepcopy(COLUMNS if columns is None else columns),
    }
    if pk is None:
        c["primary_key"] = ["region", "month"]
    elif pk:
        c["primary_key"] = pk
    return c


def _register(core: Path, root: Path, c: dict | None = None) -> dict:
    return _core_ok(core, "dataset-contract-register",
                    {"root": str(root), "contract": c or _contract(), "confirm": True, "at": AT, "by": "tester"})


def _import(core: Path, root: Path, text: str = MAIN_CSV, contract_id: str = "sales_contract",
            slot: str = "sales", source_name: str = "sales.csv", at: str = AT) -> dict:
    return _core_ok(core, "dataset-import",
                    {"root": str(root), "contract_id": contract_id, "text": text, "format": "csv",
                     "source_name": source_name, "slot": slot, "confirm": True, "at": at, "by": "tester"})


BINDINGS = [
    {"schema": "nf-dataset-binding/1", "id": "sales_text", "slot": "sales",
     "target": {"kind": "text", "ref": "body:paragraph.1"},
     "scope": {"columns": ["region", "amount"], "rows": {"mode": "range", "start": 0, "end": 1}},
     "template": "{region} 销售额 {amount}"},
    {"schema": "nf-dataset-binding/1", "id": "sales_table", "slot": "sales",
     "target": {"kind": "table", "ref": "table:1"},
     "scope": {"columns": ["region", "amount", "month"], "rows": {"mode": "range", "start": 0, "end": 2}}},
    {"schema": "nf-dataset-binding/1", "id": "sales_chart", "slot": "sales",
     "target": {"kind": "chart", "ref": "chart:1"},
     "scope": {"columns": ["region", "amount"], "rows": {"mode": "all"}},
     "roles": {"x": "region", "y": ["amount"], "series": "region"}},
]


def _setup_main(core: Path, tmp_path: Path, bindings: bool = True) -> tuple[Path, dict]:
    root = tmp_path / "root"
    root.mkdir()
    _register(core, root)
    imp1 = _import(core, root)
    if bindings:
        for b in BINDINGS:
            _core_ok(core, "dataset-binding-save", {"root": str(root), "binding": b, "confirm": True, "at": AT, "by": "tester"})
    return root, imp1


def _render_manifest(core: Path, root: Path, node_ids: list[str], title: str = "报告") -> tuple[Path, dict]:
    out = root / "rendered" / "report"
    if len(node_ids) == 1:
        md = "华东合计：{{num:" + node_ids[0] + "}} 元\n"
    else:
        md = "华东合计：{{num:" + node_ids[0] + "}} 元\n占比：{{num:" + node_ids[1] + "}}\n"
    rd = _core_ok(core, "number-render", {"root": str(root), "out_dir": str(out), "markdown": md,
                                          "title": title, "confirm": True, "manifest": True})
    assert rd["ast_digest"] and (out / "manifest.json").is_file()
    return out, rd


def _save_output(core: Path, root: Path, at: str = AT) -> dict:
    return _core_ok(core, "dataset-output-save", {"root": str(root), "slot": "sales", "confirm": True, "at": at, "by": "tester"})


def _swap(core: Path, root: Path, dataset_id: str, at: str = AT2) -> dict:
    return _core_ok(core, "dataset-swap", {"root": str(root), "slot": "sales", "dataset_id": dataset_id,
                                          "confirm": True, "at": at, "by": "tester"})


def _full_setup(core: Path, tmp_path: Path) -> dict:
    """fresh baseline：2 个 computed node + 3 bindings + dataset output + number-render manifest。"""
    root, imp1 = _setup_main(core, tmp_path)
    east_sum = F_sum(where={"region": "east"})
    east_share = F_ratio(agg("sum", "amount", {"region": "east"}), agg("sum", "amount"), decimals=1, scale="percent")
    sv1 = _save(core, root, east_sum, "east_sum")
    sv2 = _save(core, root, east_share, "east_share")
    out, rd = _render_manifest(core, root, [sv1["id"], sv2["id"]])
    _save_output(core, root)
    return {
        "root": root, "imp1": imp1, "sum": sv1, "share": sv2, "out": out, "render": rd,
        "node_ids": [sv1["id"], sv2["id"]],
        "entries_before": None,
    }


def _swap_to_v2(core: Path, ctx: dict) -> dict:
    root = ctx["root"]
    imp2 = _import(core, root, text=MAIN_V2_CSV, source_name="sales_v2.csv", at=AT2)
    sw = _swap(core, root, imp2["id"], at=AT2)
    ctx["imp2"] = imp2
    ctx["swap"] = sw
    return imp2


def _check(core: Path, root: Path, **kw) -> dict:
    req = {"root": str(root)}
    req.update(kw)
    rep = _core_ok(core, "stale-check", req)
    _validate("nf-data-stale", rep)
    assert rep["report_digest"] == _report_digest(rep), "report_digest 必须可复算"
    assert rep["id"] == "dst_" + rep["report_digest"][:16]
    sm = rep["summary"]
    assert sm["stale"] == len(rep["stale_items"]) and sm["unknown"] == len(rep["unknown_items"])
    assert sm["stale"] + sm["fresh"] + sm["unknown"] == len(rep["items"])
    assert sm["stale_outputs"] == sum(1 for i in rep["stale_items"] if i["kind"] == "document")
    return rep


# ------------------------------------------------------------------ S1 baseline / model


def test_s1_fresh_baseline_report_schema_digest_and_item_counts(core, tmp_path) -> None:
    ctx = _full_setup(core, tmp_path)
    root = ctx["root"]
    rep = _check(core, root)
    assert rep["state"] == "fresh" and rep["summary"] == {"stale": 0, "fresh": 11, "unknown": 0, "stale_outputs": 0}
    assert rep["datasets"] and all(d["state"] == "fresh" and d["recorded_digest"] == d["current_digest"] for d in rep["datasets"])
    assert rep["preflight"] == {"counted": True, "blocking": False, "can_deliver": True}
    kinds = sorted(i["kind"] for i in rep["items"])
    assert kinds == sorted(["computed_number"] * 6 + ["document"] * 2 + ["paragraph", "table", "card"])
    for it in rep["items"]:
        assert it["path"] and it["reason"] and it["id"] and it["source"]
        assert it["stale"] is (it["state"] == "stale")
        if it["state"] == "fresh":
            assert it["recorded_digest"] == it["current_digest"]
    node_items = [i for i in rep["items"] if i["source_kind"] == "node"]
    assert len(node_items) == 2 and all(i["kind"] == "computed_number" and i["node_id"] == i["id"] for i in node_items)
    assert all(i["recorded_digest"] == i["value_digest"] for i in node_items)
    doc_items = [i for i in rep["items"] if i["kind"] == "document"]
    assert {d["source_kind"] for d in doc_items} == {"dataset_output", "number_render"}
    assert all(d["recorded_output_digest"] for d in doc_items)
    # 旧值/显示串可在报告里读到（旧稿可看）
    assert {i["recorded_display"] for i in node_items} == {"260.00", "81.3%"}

    # 报告确定性：同 recorded/current 状态同 digest；generated_at 不进 digest
    rep_b = _check(core, root)
    assert rep_b["report_digest"] == rep["report_digest"] and rep_b["id"] == rep["id"]

    # preflight：fresh 才 can_deliver；exit 0 且 schema valid
    pf = _core_ok(core, "stale-preflight", {"root": str(root)})
    _validate("nf-data-stale-preflight", pf)
    assert pf["ok"] is True and pf["can_deliver"] is True and pf["blockers"] == [] and pf["report_digest"] == rep["report_digest"]
    assert pf["state"] == "fresh"

    # stale-show 空列表；不存在的报告 found=false；非法 id → NF-STALE-001
    listed = _core_ok(core, "stale-show", {"root": str(root)})
    assert listed["count"] == 0 and listed["reports"] == []
    miss = _core_ok(core, "stale-show", {"root": str(root), "id": "dst_0000000000000000"})
    assert miss["found"] is False
    _cli(core, "stale-show", {"root": str(root), "id": "BAD"}, "NF-STALE-001")


def test_s1_initial_dataset_states_fresh_and_datasets_entries(core, tmp_path) -> None:
    # 仅节点无输出：fresh；datasets 条目 slot/recorded/current 相同
    root, imp1 = _setup_main(core, tmp_path, bindings=False)
    sv = _save(core, root, F_sum(where={"region": "east"}), "east_sum")
    rep = _check(core, root)
    assert rep["state"] == "fresh" and rep["summary"]["fresh"] == 1
    assert rep["datasets"] == [{"slot": "sales", "recorded_digest": imp1["dataset_digest"],
                                "current_digest": imp1["dataset_digest"], "state": "fresh"}]
    assert rep["items"][0]["recorded_dataset_digest"] == imp1["dataset_digest"]
    assert rep["items"][0]["node_id"] == sv["id"]


# ------------------------------------------------------------------ S2 data change / paths / old draft


def test_s2_swap_marks_numbers_tables_cards_docs_stale_with_paths_and_old_values(core, tmp_path) -> None:
    ctx = _full_setup(core, tmp_path)
    root = ctx["root"]
    fresh = _check(core, root)
    fresh_digest = fresh["report_digest"]
    fresh_node_bytes = {nid: (root / "computed-numbers" / f"{nid}.json").read_bytes() for nid in ctx["node_ids"]}

    imp2 = _swap_to_v2(core, ctx)
    # swap apply 自动重算槽位节点（V6-23）：节点 fresh；旧输出/渲染文档仍记录旧 digest → stale
    rep = _check(core, root)
    assert rep["state"] == "mixed"
    assert rep["summary"] == {"stale": 9, "fresh": 2, "unknown": 0, "stale_outputs": 2}
    assert rep["report_digest"] != fresh_digest
    assert rep["preflight"] == {"counted": True, "blocking": True, "can_deliver": False}

    fresh_items = [i for i in rep["items"] if i["state"] == "fresh"]
    assert len(fresh_items) == 2 and all(i["source_kind"] == "node" for i in fresh_items)
    for it in rep["stale_items"]:
        assert it["stale"] is True and it["recorded_digest"] and it["current_digest"]
        assert it["recorded_dataset_digest"] and it["current_dataset_digest"]
        assert it["recorded_dataset_digest"] != it["current_dataset_digest"]
        assert it["reason"] in ("dataset_digest_changed", "value_digest_changed", "computed_digest_changed")
        assert it["path"]
    # 路径覆盖：表格/卡片/段落 + 文档 + computed 条目
    by_path = {(i["kind"], i["path"]): i for i in rep["stale_items"]}
    assert ("table", "table:1") in by_path and by_path[("table", "table:1")]["document_id"]
    assert ("card", "chart:1") in by_path
    assert ("paragraph", "body:paragraph.1") in by_path
    table = by_path[("table", "table:1")]
    assert table["state"] == "stale" and table["recorded_digest"] != table["current_digest"]
    # 旧稿仍可看：stale computed 条目带旧 value/display 与旧 dataset digest
    stale_nodes = [i for i in rep["stale_items"] if i["kind"] == "computed_number"]
    assert len(stale_nodes) == 4
    assert all(i["recorded_value"] and i["recorded_display"] and i["recorded_digest"] for i in stale_nodes)
    old_sum = [i for i in stale_nodes if i["node_id"] == ctx["sum"]["id"]][0]
    assert old_sum["recorded_value"] == "260" and old_sum["recorded_display"] == "260.00"
    assert old_sum["recorded_digest"] != old_sum["current_digest"]
    assert old_sum["recorded_dataset_digest"] == ctx["imp1"]["dataset_digest"]
    assert old_sum["current_dataset_digest"] == imp2["dataset_digest"]
    # fresh 节点字节没变（swap 自动重算的新值 bytes；这里再确认报告只读）
    before = _tree(root)
    _check(core, root)
    assert _tree(root) == before

    # 旧 output 记录仍可读（带旧 dataset digest / 旧值），当前 head 指向它
    old_out = next(i for i in rep["items"] if i["kind"] == "document" and i["source_kind"] == "dataset_output")
    assert old_out["state"] == "stale" and old_out["recorded_output_digest"] == old_out["id"]
    shown = _core_ok(core, "dataset-output-show", {"root": str(root), "output_digest": old_out["id"]})
    assert shown["found"] is True
    assert shown["output"]["dataset"]["dataset_digest"] == ctx["imp1"]["dataset_digest"]
    # 旧稿可见：旧值 260 仍在旧 output 的 computed 里
    assert any(c["value"] == "260" for c in shown["output"]["computed"])


def test_s2_preflight_blocks_and_can_build_counts_stale_then_passes_after_recompute(core, tmp_path) -> None:
    ctx = _full_setup(core, tmp_path)
    root = ctx["root"]
    _swap_to_v2(core, ctx)
    stale = _check(core, root)

    pf = _core_ok(core, "stale-preflight", {"root": str(root)})
    _validate("nf-data-stale-preflight", pf)
    assert pf["ok"] is False and pf["can_deliver"] is False
    assert pf["state"] == "mixed" and pf["summary"]["stale"] == 9
    assert len(pf["blockers"]) == 9
    assert {b["code"] for b in pf["blockers"]} == {"data_stale"}
    assert all(b["path"] and b["fix"] and b["message"] for b in pf["blockers"])
    assert pf["report_digest"] == stale["report_digest"]

    # can-build：用 V6-22 场景的 order/plan/inventory（kind=dataset 输入 + datasets[]）
    imp2 = ctx["imp2"]
    shown = _core_ok(core, "dataset-show", {"root": str(root), "id": imp2["id"]})["dataset"]
    patch = {
        "inputs": [{"slot": "SLT-01", "uri": "nf://dataset/" + imp2["id"], "digest": imp2["dataset_digest"], "kind": "dataset"}],
        "recipe": {"id": "rcp", "version": "1.0.0", "digest": "b" * 64},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "g-1", "mode": "block"}],
    }
    order = _core_ok(core, "order-new", {"legacy": True, "id": "po_stale-0001", "title": "陈旧预检单", "at": AT, "patch": patch})["order"]
    plan = {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                   "module": "m", "weight": 40, "inputs": ["SLT-01"], "outputs": ["out"], "inputs_digest": "a" * 64}],
        "modules": [{"id": "m", "version": "1.0.0"}], "assets": [{"key": "a-1"}], "slots": ["SLT-01"],
        "output": {"form": "md", "path": "result.md"}, "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42}, "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
        "digest": "3f" * 32,
    }
    inv = {"schema": "nf-can-build-inventory/1", "source": "acceptance", "packs": [],
           "modules": [{"id": "m", "version": "1.0.0", "provides": ["SLT-01"], "cost": 1}],
           "assets": [{"key": "a-1"}], "gates": [{"id": "g-1"}],
           "recipes": [{"id": "rcp", "version": "1.0.0", "digest": "b" * 64}], "budget": 5}
    base_req = {"order": order, "plan": plan, "inventory": inv, "datasets": [shown]}
    cb0 = _core_ok(core, "order-can-build", dict(base_req))
    _validate("nf-can-build", cb0)
    assert cb0["verdict"] == "can_build", cb0["reasons"]
    assert "stale" not in cb0
    cb_stale = _core_ok(core, "order-can-build", dict(base_req, stale=stale))
    _validate("nf-can-build", cb_stale)
    assert cb_stale["verdict"] == "cannot_build"
    assert cb_stale["can_build_digest"] != cb0["can_build_digest"]
    assert cb_stale["stale"]["counted"] is True and cb_stale["stale"]["blocking"] is True
    assert cb_stale["stale"]["can_deliver"] is False and cb_stale["stale"]["report_digest"] == stale["report_digest"]
    sb = [b for b in cb_stale["blockers"] if b["kind"] == "stale"]
    assert len(sb) == 1 and sb[0]["reason_code"] == "data_stale" and "$.stale" in sb[0]["path"]
    assert any(r["kind"] == "stale" and r["status"] == "unmet" for r in cb_stale["requirements"])
    assert "req:stale:data" in cb_stale["unsat_core"]
    # 非法 stale 报告 → NF-STALE-009
    _cli(core, "order-can-build", dict(base_req, stale={"schema": "nf-data-stale/1"}), "NF-STALE-009")

    # ignore 记录后仍阻断（ack 不解除交付）
    ign = _core_ok(core, "stale-ignore", {"root": str(root), "confirm": True, "by": "tester", "note": "暂不重算", "at": AT3})
    cb_ign = _core_ok(core, "order-can-build", dict(base_req, stale=ign["report"]))
    assert cb_ign["verdict"] == "cannot_build" and cb_ign["stale"]["blocking"] is True

    # 一键重算后：preflight 通过、can-build 恢复 can_build
    op = _core_ok(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"})
    _validate("nf-data-stale-operation", op)
    assert op["ok"] is True and op["report_after_digest"] != op["report_before_digest"]
    pf2 = _core_ok(core, "stale-preflight", {"root": str(root)})
    assert pf2["can_deliver"] is True and pf2["blockers"] == []
    cb_after = _core_ok(core, "order-can-build", dict(base_req, stale=op["report"]))
    assert cb_after["verdict"] == "can_build", cb_after["reasons"]
    assert cb_after["stale"]["blocking"] is False and cb_after["stale"]["can_deliver"] is True
    assert cb_after["stale"]["summary"]["stale"] == 0 and cb_after["stale"]["summary"]["fresh"] == 11


# ------------------------------------------------------------------ S3 recompute / retention


def test_s3_recompute_only_stale_outputs_fresh_node_bytes_unchanged_and_old_kept(core, tmp_path) -> None:
    ctx = _full_setup(core, tmp_path)
    root = ctx["root"]
    imp2 = _swap_to_v2(core, ctx)
    stale = _check(core, root)
    before_bytes = {nid: (root / "computed-numbers" / f"{nid}.json").read_bytes() for nid in ctx["node_ids"]}
    old_out_digest = next(i["id"] for i in stale["items"] if i["kind"] == "document" and i["source_kind"] == "dataset_output")
    old_manifest_bytes = (ctx["out"] / "manifest.json").read_bytes()
    old_md_bytes = (ctx["out"] / "result.md").read_bytes()
    old_ast = ctx["render"]["ast_digest"]
    old_traces = sorted(p.name for p in (root / "computed-number-traces").glob("*.json"))
    old_report_digest = stale["report_digest"]

    op = _core_ok(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"})
    _validate("nf-data-stale-operation", op)
    assert op["schema"] == "nf-data-stale-operation/1" and op["action"] == "recompute"
    assert op["ok"] is True and op["already"] is False and op["already_fresh"] is False
    assert op["report_before_digest"] == old_report_digest
    assert op["report_after_digest"] == op["report"]["report_digest"]
    # 只重算输出文档（dataset output + number-render），不重算 fresh 的 computed node
    assert sorted(c["kind"] for c in op["changed"]) == ["document", "document"]
    assert all(c["id"] != nid for c in op["changed"] for nid in ctx["node_ids"])
    # fresh 节点字节不变
    for nid in ctx["node_ids"]:
        assert (root / "computed-numbers" / f"{nid}.json").read_bytes() == before_bytes[nid], "fresh 节点字节必须不变"
    # 节点仍是新数据集值（swap 时自动重算），报告 fresh
    rep = _check(core, root)
    assert rep["state"] == "fresh" and rep["summary"]["stale"] == 0 and rep["preflight"]["can_deliver"] is True
    assert {nid: (root / "computed-numbers" / f"{nid}.json").read_bytes() for nid in ctx["node_ids"]} == before_bytes

    # 旧/新 output 记录都保留（同 slot 两个 output_digest）
    out_dir = root / "dataset-outputs"
    assert (out_dir / f"{old_out_digest}.json").is_file()
    new_out_digest = op["changed"][0]["id"]
    assert new_out_digest != old_out_digest and (out_dir / f"{new_out_digest}.json").is_file()
    shown_old = _core_ok(core, "dataset-output-show", {"root": str(root), "output_digest": old_out_digest})
    assert shown_old["found"] and any(c["value"] == "260" for c in shown_old["output"]["computed"])
    shown_new = _core_ok(core, "dataset-output-show", {"root": str(root), "output_digest": new_out_digest})
    assert shown_new["found"] and any(c["value"] == "710" for c in shown_new["output"]["computed"])

    # number-render：旧 manifest/三格式复制到 history 保留；新 manifest/result.* 是 current 且新值
    hist = ctx["out"] / "history" / old_ast[:16]
    assert (hist / "manifest.json").is_file() and (hist / "result.md").read_bytes() == old_md_bytes
    assert json.loads((hist / "manifest.json").read_text(encoding="utf-8"))["ast_digest"] == old_ast
    new_manifest = json.loads((ctx["out"] / "manifest.json").read_text(encoding="utf-8"))
    assert new_manifest["ast_digest"] != old_ast
    assert "710.00" in (ctx["out"] / "result.md").read_text(encoding="utf-8")
    assert "260.00" not in (ctx["out"] / "result.md").read_text(encoding="utf-8")
    assert new_manifest["markdown"] == json.loads(old_manifest_bytes)["markdown"]

    # 旧 trace 保留；旧/新 report 保存可回看
    assert sorted(p.name for p in (root / "computed-number-traces").glob("*.json")) == old_traces
    reports = _core_ok(core, "stale-show", {"root": str(root)})
    assert reports["count"] == 2
    ids = {r["report_digest"] for r in reports["reports"]}
    assert old_report_digest in ids and op["report_after_digest"] in ids
    old_id = "dst_" + old_report_digest[:16]
    old_rep = _core_ok(core, "stale-show", {"root": str(root), "id": old_id})
    assert old_rep["found"] is True and old_rep["report"]["report_digest"] == old_report_digest
    assert old_rep["report"]["state"] == "mixed" and len(old_rep["report"]["stale_items"]) == 9
    assert op["path"] == "data-stale/recomputes/" + op["id"] + ".json"
    assert (root / op["path"]).is_file()
    # 重算记录可复算 report 摘要
    recorded_op = json.loads((root / op["path"]).read_text(encoding="utf-8"))
    assert recorded_op["changed"] == op["changed"] and recorded_op["report"]["report_digest"] == op["report_after_digest"]

    # 幂等：再重算 already_fresh=true、零写入、同 report_digest
    before = _tree(root)
    op2 = _core_ok(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"})
    assert op2["already"] is True and op2["already_fresh"] is True and op2["changed"] == []
    assert op2["report_before_digest"] == op2["report_after_digest"] == op["report_after_digest"]
    assert _tree(root) == before, "无 stale 时 recompute 必须零写入"
    assert imp2["dataset_digest"] == ctx["swap"]["dataset_digest"]


def test_s3_node_level_stale_recomputed_only_and_old_history_trace_kept(core, tmp_path) -> None:
    ctx = _full_setup(core, tmp_path)
    root = ctx["root"]
    imp2 = _swap_to_v2(core, ctx)
    op = _core_ok(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"})
    assert op["report"]["state"] == "fresh"

    # 用旧数据集（imp1）显式保存一个新的独立节点（未被任何输出引用）：节点记录旧 digest → 立即 stale
    east_sum = F_sum(where={"region": "east"})
    sv = _save(core, root, east_sum, "east_sum_legacy", dataset_id=ctx["imp1"]["id"], at=AT3)
    node_id = sv["id"]
    assert sv["dataset_digest"] == ctx["imp1"]["dataset_digest"]
    share_before = (root / "computed-numbers" / f"{ctx['share']['id']}.json").read_bytes()
    trace_before = sorted(p.name for p in (root / "computed-number-traces").glob("*.json"))

    stale = _check(core, root)
    assert stale["state"] == "mixed" and stale["summary"]["stale"] == 1
    it = stale["stale_items"][0]
    assert it["kind"] == "computed_number" and it["source_kind"] == "node" and it["node_id"] == node_id
    assert it["reason"] == "dataset_digest_changed"
    assert it["recorded_dataset_digest"] == ctx["imp1"]["dataset_digest"]
    assert it["current_dataset_digest"] == imp2["dataset_digest"]
    # 只读报告已给当前数据集下的预期新摘要（current_digest）与旧值
    assert it["recorded_value"] == "260" and it["current_digest"] and it["current_digest"] != it["recorded_digest"]
    assert it["recorded_display"] == "260.00"

    opn = _core_ok(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"})
    _validate("nf-data-stale-operation", opn)
    assert opn["ok"] is True and [c["kind"] for c in opn["changed"]] == ["computed_number"]
    ch = opn["changed"][0]
    assert ch["id"] == node_id and ch["before"]["value_digest"] == it["recorded_digest"]
    assert ch["after"]["value_digest"] == it["current_digest"] and ch["after"]["dataset_digest"] == imp2["dataset_digest"]
    # fresh 节点字节不变；被重算节点更新且 history 保留旧值/trace 文件都在
    assert (root / "computed-numbers" / f"{ctx['share']['id']}.json").read_bytes() == share_before
    node_after = json.loads((root / "computed-numbers" / f"{node_id}.json").read_text(encoding="utf-8"))
    _validate("nf-computed-number", node_after)
    assert node_after["dataset_digest"] == imp2["dataset_digest"]
    assert node_after["result"] == {"value": "710", "display": "710.00"}
    assert len(node_after["history"]) >= 2 and any(h["display"] == "260.00" and h["dataset_digest"] == ctx["imp1"]["dataset_digest"] for h in node_after["history"])
    assert set(trace_before) <= {p.name for p in (root / "computed-number-traces").glob("*.json")}
    assert node_after["result"]["display"] != "260.00"
    rep = _check(core, root)
    assert rep["state"] == "fresh" and rep["summary"]["stale"] == 0


def test_s3_failure_keeps_stale_no_half_write_and_reports_code_path_fix(core, tmp_path) -> None:
    # v1 有 2025 与 2026；v2 只有 2026 → yoy 在 v2 缺上期（NF-CALC-007）。
    root, imp1 = _setup_main(core, tmp_path, bindings=False)
    imp2 = _import(core, root, text=(
        "region,month,amount,qty,note\n"
        "east,2026-03-01,105,10,d\n"
        "east,2026-04-01,15,1,h\n"
        "west,2026-03-01,60,6,f\n"
    ), source_name="sales_v3.csv", at=AT2)
    _swap(core, root, imp2["id"])
    # 槽位已 v2：先用旧数据集（v1）保存一个会成功的 sum 与一个在 v2 会失败的 yoy → 都 stale
    sum_sv = _save(core, root, F_sum(where={"region": "east"}), "east_sum", dataset_id=imp1["id"], at=AT3)
    yoy = {"op": "yoy", "metric": agg("sum", "amount"), "time_column": "month", "grain": "year", "offset": 1,
           "precision": P(decimals=1, scale="percent")}
    yoy_sv = _save(core, root, yoy, "yoy_year", dataset_id=imp1["id"], at=AT3)
    stale = _check(core, root)
    assert stale["state"] == "stale" and stale["summary"]["stale"] == 2
    assert {i["node_id"] for i in stale["stale_items"]} == {sum_sv["id"], yoy_sv["id"]}
    before = _tree(root)

    env = _core_err(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"}, "NF-CALC-007")
    op = env["result"]
    _validate("nf-data-stale-operation", op)
    assert op["ok"] is False and op["already"] is False and op["path"] is None
    assert op["changed"] == []
    assert op["failed"] and any(f["code"] == "NF-CALC-007" and f["id"] == yoy_sv["id"] and f["fix"] and f["path"] for f in op["failed"])
    assert op["issues"] and op["issues"][0]["severity"] == "error"
    assert op["report"]["state"] == "stale" and op["report"]["summary"]["stale"] == 2
    assert op["report_before_digest"] == op["report_after_digest"] == stale["report_digest"]
    assert _tree(root) == before, "失败必须整次回滚：可成功的 sum 也不得半写、旧值/旧报告/输出全不变"
    # 保持 stale；节点未变
    still = _check(core, root)
    assert still["state"] == "stale" and still["summary"]["stale"] == 2 and still["report_digest"] == stale["report_digest"]
    node_disk = json.loads((root / "computed-numbers" / f"{sum_sv['id']}.json").read_text(encoding="utf-8"))
    assert node_disk["dataset_digest"] == imp1["dataset_digest"] and node_disk["result"]["display"] == "260.00"
    assert not (root / "data-stale" / "reports").exists() or not list((root / "data-stale" / "reports").glob("*.json"))
    assert not (root / "data-stale" / "recomputes").exists() or not list((root / "data-stale" / "recomputes").glob("*.json"))


def test_s3_legacy_manifest_without_markdown_fails_without_rewriting(core, tmp_path) -> None:
    ctx = _full_setup(core, tmp_path)
    root = ctx["root"]
    mf = ctx["out"] / "manifest.json"
    m = json.loads(mf.read_text(encoding="utf-8"))
    m.pop("markdown", None)
    mf.write_text(json.dumps(m, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _swap_to_v2(core, ctx)
    stale = _check(core, root)
    assert any(i["kind"] == "document" and i["source_kind"] == "number_render" for i in stale["stale_items"])
    before = _tree(root)
    env = _core_err(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"}, "NF-STALE-010")
    op = env["result"]
    assert op["ok"] is False and any(f["code"] == "NF-STALE-010" for f in op["failed"])
    assert _tree(root) == before
    assert _check(core, root)["report_digest"] == stale["report_digest"]


# ------------------------------------------------------------------ S3 ignore / idempotent / rollback


def test_s3_ignore_records_ack_stays_stale_and_requires_confirm_by(core, tmp_path) -> None:
    ctx = _full_setup(core, tmp_path)
    root = ctx["root"]
    _swap_to_v2(core, ctx)
    stale = _check(core, root)
    before = _tree(root)

    env = _core_err(core, "stale-ignore", {"root": str(root), "by": "tester"}, "NF-STALE-003")
    assert env["exit"] == 2
    env = _core_err(core, "stale-ignore", {"root": str(root), "confirm": True, "note": "x"}, "NF-STALE-007")
    assert env["exit"] == 2
    assert env["exit"] == 2
    assert _tree(root) == before
    # CLI 缺 --by 是 argparse 用法错误（非 0）
    res = run_cli("stale", "ignore", "--root", str(root), "--confirm", "--json")
    assert res.returncode != 0

    op = _core_ok(core, "stale-ignore", {"root": str(root), "confirm": True, "by": "tester", "note": "暂不重算", "at": AT3})
    _validate("nf-data-stale-operation", op)
    assert op["ok"] is True and op["action"] == "ignore" and op["already"] is False
    assert op["path"] == "data-stale/ignores.json"
    assert len(op["acks"]) == 1 and op["acks"][0]["by"] == "tester" and op["acks"][0]["report_digest"] == stale["report_digest"]
    assert op["report"]["state"] == "mixed" and op["report"]["summary"]["stale"] == 9
    assert op["report"]["preflight"]["can_deliver"] is False
    assert len(op["report"]["acks"]) == 1
    assert op["report_before_digest"] == op["report_after_digest"] == stale["report_digest"]
    # 报告 digest 不变、仍 stale、预检仍阻断
    rep = _check(core, root)
    assert rep["report_digest"] == stale["report_digest"] and rep["state"] == "mixed"
    assert len(rep["acks"]) == 1 and rep["preflight"]["can_deliver"] is False
    pf = _core_ok(core, "stale-preflight", {"root": str(root)})
    assert pf["can_deliver"] is False and pf["report_digest"] == stale["report_digest"]

    # 重复 ignore：already=true、零写入、不重复 ack
    after_first = _tree(root)
    op2 = _core_ok(core, "stale-ignore", {"root": str(root), "confirm": True, "by": "tester", "note": "暂不重算", "at": AT3})
    assert op2["already"] is True and len(op2["acks"]) == 1
    assert _tree(root) == after_first
    assert len(json.loads((root / "data-stale" / "ignores.json").read_text(encoding="utf-8"))) == 1

    # 真正重算后 fresh → acks 为空（新 report_digest 不带旧 ack）
    op3 = _core_ok(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"})
    assert op3["ok"] is True and op3["report"]["state"] == "fresh" and op3["report"]["acks"] == []
    assert op3["report"]["preflight"]["can_deliver"] is True


def test_s3_idempotent_after_fresh_and_data_rollback_returns_same_report_digest(core, tmp_path) -> None:
    ctx = _full_setup(core, tmp_path)
    root = ctx["root"]
    fresh = _check(core, root)
    # fresh 时 recompute no-op，不写
    before = _tree(root)
    op = _core_ok(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"})
    assert op["already"] is True and op["already_fresh"] is True and op["changed"] == []
    assert op["report"]["report_digest"] == fresh["report_digest"]
    assert _tree(root) == before

    # 数据回退：v1 → v2（stale）→ v1（slot swap 又自动重算节点）→ 旧 output/旧 manifest 记录重新与当前一致 → fresh 且同 report_digest
    imp2 = _swap_to_v2(core, ctx)
    stale = _check(core, root)
    assert stale["state"] == "mixed" and stale["summary"]["stale"] == 9
    _swap(core, root, ctx["imp1"]["id"], at=AT3)
    back = _check(core, root)
    assert back["state"] == "fresh" and back["summary"]["stale"] == 0
    assert back["report_digest"] == fresh["report_digest"], "数据回退到旧 digest 且 output 记录匹配 → 同状态同 digest"
    # 值回到旧值（同工同输入同结果），旧 output 记录与 manifest 都重新匹配
    node = json.loads((root / "computed-numbers" / f"{ctx['sum']['id']}.json").read_text(encoding="utf-8"))
    assert node["result"] == {"value": "260", "display": "260.00"}
    assert node["dataset_digest"] == ctx["imp1"]["dataset_digest"]
    assert pf_ok(core, root)


def pf_ok(core: Path, root: Path) -> bool:
    pf = _core_ok(core, "stale-preflight", {"root": str(root)})
    assert pf["can_deliver"] is True
    return True


# ------------------------------------------------------------------ S3 multi dataset / multi output


def test_s3_multi_slot_multi_output_only_affected_dataset_marked(core, tmp_path) -> None:
    root, imp_a = _setup_main(core, tmp_path, bindings=False)
    cols_b = [{"name": "k", "type": "string", "required": True}, {"name": "v", "type": "integer", "required": True}]
    _register(core, root, _contract("b_contract", cols_b, []))
    imp_b = _import(core, root, text="k,v\na,1\nb,2\n", contract_id="b_contract", slot="other", source_name="b.csv")
    sv_a = _save(core, root, F_sum(where={"region": "east"}), "east_sum")
    f_b = {"op": "sum", "column": "v", "precision": P(decimals=0)}
    sv_b = _save(core, root, f_b, "b_sum", slot="other")
    # 两个 render 文档（同 dataset A 的两个输出目录）
    out1, rd1 = _render_manifest(core, root, [sv_a["id"]], title="报告一")
    out2 = root / "rendered" / "report2"
    md2 = "另一个报告：{{num:" + sv_a["id"] + "}}"
    rd2 = _core_ok(core, "number-render", {"root": str(root), "out_dir": str(out2), "markdown": md2, "title": "报告二", "confirm": True, "manifest": True})
    _save_output(core, root)
    fresh = _check(core, root)
    assert fresh["state"] == "fresh"

    imp_a2 = _import(core, root, text=MAIN_V2_CSV, source_name="sales_v2.csv", at=AT2)
    _swap(core, root, imp_a2["id"])
    stale = _check(core, root)
    # slot other 的节点仍 fresh；slot sales 节点 fresh（swap 自动重算）；只有其输出 stale
    node_items = {i["id"]: i for i in stale["items"] if i["source_kind"] == "node"}
    assert node_items[sv_b["id"]]["state"] == "fresh" and node_items[sv_a["id"]]["state"] == "fresh"
    stale_docs = [i for i in stale["stale_items"] if i["kind"] == "document"]
    assert len(stale_docs) == 3  # dataset output + 两个 number-render 文档
    assert all(i["id"] not in (sv_a["id"], sv_b["id"]) for i in stale_docs)
    assert stale["state"] == "mixed"
    b_before = (root / "computed-numbers" / f"{sv_b['id']}.json").read_bytes()
    op = _core_ok(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"})
    assert op["ok"] is True
    assert all(c["kind"] == "document" for c in op["changed"]) and len(op["changed"]) == 3
    assert (root / "computed-numbers" / f"{sv_b['id']}.json").read_bytes() == b_before
    assert (root / "computed-numbers" / f"{sv_a['id']}.json").is_file()
    rep = _check(core, root)
    assert rep["state"] == "fresh" and rep["summary"]["stale"] == 0
    # 两个输出目录的新 manifest 都反映新值；旧 ast 快照保留
    for out, rd in ((out1, rd1), (out2, rd2)):
        m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        assert m["ast_digest"] != rd["ast_digest"]
        assert (out / "history" / rd["ast_digest"][:16] / "manifest.json").is_file()
    assert "710.00" in (out1 / "result.md").read_text(encoding="utf-8")
    assert "710.00" in (out2 / "result.md").read_text(encoding="utf-8")


# ------------------------------------------------------------------ S4 CLI / read-only / consent


def test_s4_cli_equals_core_report_digest_read_only_consent_and_recompute(core, tmp_path) -> None:
    ctx = _full_setup(core, tmp_path)
    root = ctx["root"]
    _swap_to_v2(core, ctx)
    before = _tree(root)
    cli_rep = _cli_ok("stale", "check", "--root", str(root))
    _validate("nf-data-stale", cli_rep)
    assert _tree(root) == before, "stale check 只读，树逐字节不变"
    core_rep = _check(core, root)
    for k in ("report_digest", "id", "state", "summary", "datasets", "items", "stale_items", "preflight", "acks"):
        assert cli_rep[k] == core_rep[k], k
    cli_pf = _cli_ok("stale", "preflight", "--root", str(root))
    _validate("nf-data-stale-preflight", cli_pf)
    assert cli_pf["can_deliver"] is False and cli_pf["report_digest"] == core_rep["report_digest"]
    assert _tree(root) == before

    # recompute 缺 --confirm → CLI 退出 2、NF-STALE-003、零写入
    res = run_cli("stale", "recompute", "--root", str(root), "--json")
    assert res.returncode == 2
    env = res.json()
    assert env["ok"] is False and env["error"]["code"] == "NF-STALE-003"
    assert _tree(root) == before

    # CLI --confirm 重算 == core 同一 before/after digest/状态（与核心直接调用相同；时间/操作 id 除外）
    op_cli = _cli_ok("stale", "recompute", "--root", str(root), "--confirm", "--at", AT3, "--by", "tester")
    _validate("nf-data-stale-operation", op_cli)
    after_cli = _cli_ok("stale", "check", "--root", str(root))
    assert after_cli["state"] == "fresh" and after_cli["report_digest"] == op_cli["report_after_digest"]
    assert after_cli["preflight"]["can_deliver"] is True
    assert op_cli["report_before_digest"] == core_rep["report_digest"]
    assert op_cli["report"]["report_digest"] == after_cli["report_digest"]
    # show 列表/按 id 取回同 digest
    listed = _cli_ok("stale", "show", "--root", str(root))
    assert listed["count"] == 2 and {r["report_digest"] for r in listed["reports"]} == {core_rep["report_digest"], after_cli["report_digest"]}
    old_id = "dst_" + core_rep["report_digest"][:16]
    got = _cli_ok("stale", "show", old_id, "--root", str(root))
    assert got["found"] is True and got["report"]["report_digest"] == core_rep["report_digest"]

    # 只读 op 缺 root 的报错与非法 outputs 参数
    _cli(core, "stale-check", {"root": str(root), "outputs": "not-array"}, "NF-STALE-001")


def test_s4_mcp_capability_registry_consent_and_same_report(core, tmp_path) -> None:
    import sys

    src = str(REPO / "desktop" / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from core import mcp_ingress as ing  # noqa: PLC0415
    from core import mcp_ops  # noqa: PLC0415

    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = {e["name"]: e for e in reg["entries"]}
    for name in ("stale-check", "stale-preflight", "stale-show"):
        e = entries[name]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True
        assert e["input_schema"]["additionalProperties"] is False
        assert e["input_schema"].get("x-schema-source") == "core-handler"
    for name in ("stale-recompute", "stale-ignore"):
        e = entries[name]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
        assert e["annotations"]["readOnlyHint"] is False
        assert e["examples"] and any("output" in ex for ex in e["examples"])
        assert e["input_schema"]["additionalProperties"] is False
    assert entries["stale-recompute"]["input_schema"]["required"] == ["root", "confirm"]
    assert set(entries["stale-ignore"]["input_schema"]["required"]) == {"root", "confirm", "by"}

    # MCP capability runtime：读 op 免 consent；写 op 缺 consent 拒绝（同 registry 生成工具）
    if not hasattr(mcp_ops, "OpsRuntime"):
        pytest.skip("desktop mcp_ops runtime 不可导入")
    ctx = _full_setup(core, tmp_path)
    root = ctx["root"]
    _swap_to_v2(core, ctx)
    old_home = __import__("os").environ.get("NFSTUDIO_HOME")
    __import__("os").environ["NFSTUDIO_HOME"] = str(root)
    old_core = __import__("os").environ.get("NF_APP_CORE")
    __import__("os").environ["NF_APP_CORE"] = str(core)
    try:
        policy = {"require_consent_for_effects": True}
        gate = ing.Ingress(policy, side_effects=dict(mcp_ops.SIDE_EFFECTS))
        rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)

        def call(name: str, args: dict, meta: dict | None = None) -> dict:
            p = {"name": name, "arguments": args}
            if meta:
                p["_meta"] = meta
            return rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": p})

        resp = call("stale-check", {"root": str(root)})
        assert "error" not in resp, resp
        mcp_rep = resp["result"]["structuredContent"]
        _validate("nf-data-stale", mcp_rep)
        core_rep = _check(core, root)
        assert mcp_rep["report_digest"] == core_rep["report_digest"] and mcp_rep["state"] == core_rep["state"]
        # 写 op 缺 consent → 拒绝且零写入；缺 capability grant 同样拒绝
        before = _tree(root)
        bad = call("stale-recompute", {"root": str(root), "confirm": True})
        assert "error" in bad, bad
        assert _tree(root) == before
        assert any(e["name"] == "stale-recompute" for e in mcp_ops._capability_tools())
    finally:
        if old_home is None:
            __import__("os").environ.pop("NFSTUDIO_HOME", None)
        else:
            __import__("os").environ["NFSTUDIO_HOME"] = old_home
        if old_core is None:
            __import__("os").environ.pop("NF_APP_CORE", None)
        else:
            __import__("os").environ["NF_APP_CORE"] = old_core


def test_s5_lite_reader_equivalence_external_direct_writes_and_fallback(core, tmp_path, monkeypatch) -> None:
    """lite 摘要读取必须与完整 serde_json 解析语义一致；外部直写/篡改/转义键/坏文件都要即时生效（无持久缓存假 fresh）。"""
    ctx = _full_setup(core, tmp_path)
    root = ctx["root"]
    _swap_to_v2(core, ctx)  # mixed：节点 fresh、旧输出 stale
    monkeypatch.delenv("NF_STALE_LITE", raising=False)
    lite = _check(core, root)
    monkeypatch.setenv("NF_STALE_LITE", "0")
    full = _check(core, root)
    assert lite["report_digest"] == full["report_digest"]
    assert lite["items"] == full["items"] and lite["stale_items"] == full["stale_items"]
    monkeypatch.delenv("NF_STALE_LITE", raising=False)

    # 外部直写：改 fresh 节点文件里的 dataset_digest/dataset_id 为旧数据集（不通过 core 写）→ 立即 stale，不假 fresh
    nid = ctx["sum"]["id"]
    p = root / "computed-numbers" / f"{nid}.json"
    node = json.loads(p.read_text(encoding="utf-8"))
    node["dataset_digest"] = ctx["imp1"]["dataset_digest"]
    node["dataset_id"] = ctx["imp1"]["id"]
    # 外部直写同时用非规范排版（缩进 + 键重排）→ lite/完整解析都必须读到同一语义
    node = {k: node[k] for k in reversed(list(node.keys()))}
    p.write_text(json.dumps(node, ensure_ascii=False, indent=1), encoding="utf-8")
    rep_lite = _check(core, root)
    monkeypatch.setenv("NF_STALE_LITE", "0")
    rep_full = _check(core, root)
    monkeypatch.delenv("NF_STALE_LITE", raising=False)
    assert rep_lite["report_digest"] == rep_full["report_digest"]
    it = next(i for i in rep_lite["stale_items"] if i["kind"] == "computed_number" and i["source_kind"] == "node" and i["node_id"] == nid)
    assert it["recorded_dataset_digest"] == ctx["imp1"]["dataset_digest"]
    assert it["current_dataset_digest"] == ctx["imp2"]["dataset_digest"]
    assert it["current_digest"]
    # 外部篡改 value_digest → 也即时反映（报告按文件当前摘要比较）
    node["value_digest"] = "9" * 64
    p.write_text(json.dumps(node, ensure_ascii=False), encoding="utf-8")
    rep_t = _check(core, root)
    it2 = next(i for i in rep_t["stale_items"] if i["kind"] == "computed_number" and i["source_kind"] == "node" and i["node_id"] == nid)
    assert it2["value_digest"] == "9" * 64 and it2["current_digest"] != it2["recorded_digest"]
    # 重算需完整节点（formula/history）→ 从盘上重读并修复为 fresh
    op = _core_ok(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"})
    assert op["ok"] is True
    after = _check(core, root)
    assert after["summary"]["stale"] == 0 and after["state"] == "fresh"

    # 转义键（na\u006de）强制回退完整解析；转义字符串（name/display 含 \u 与引号）在两模式同值
    name = "east_escaped_\u00a5_\"q\""
    nid2 = "num_" + _sha({"schema": "nf-computed-number-id/1", "slot": "sales", "name": name, "formula": F_sum(where={"region": "east"})})[:16]
    base = json.loads((root / "computed-numbers" / f"{ctx['share']['id']}.json").read_text(encoding="utf-8"))
    base["id"] = nid2
    base["name"] = name
    base["dataset_digest"] = ctx["imp1"]["dataset_digest"]
    base["dataset_id"] = ctx["imp1"]["id"]
    text = json.dumps(base, ensure_ascii=True)
    text = text.replace('"name"', '"na\\u006de"', 1)  # 键用 unicode 转义 → lite 回退完整解析
    (root / "computed-numbers" / f"{nid2}.json").write_text(text, encoding="utf-8")
    lite2 = _check(core, root)
    monkeypatch.setenv("NF_STALE_LITE", "0")
    full2 = _check(core, root)
    monkeypatch.delenv("NF_STALE_LITE", raising=False)
    assert lite2["report_digest"] == full2["report_digest"]
    esc = next(i for i in lite2["items"] if i["kind"] == "computed_number" and i["source_kind"] == "node" and i["id"] == nid2)
    assert esc["name"] == name and esc["state"] == "stale"

    # 坏/未知文件：两模式同样跳过（不炸、不假 fresh）
    (root / "computed-numbers" / "num_0000000000000000.json").write_text('{"schema":"nf-computed-number/1","id":', encoding="utf-8")
    (root / "computed-numbers" / "bad_shape.json").write_text('[1,2,3]', encoding="utf-8")
    lite3 = _check(core, root)
    monkeypatch.setenv("NF_STALE_LITE", "0")
    full3 = _check(core, root)
    monkeypatch.delenv("NF_STALE_LITE", raising=False)
    assert lite3["report_digest"] == full3["report_digest"] and lite3["summary"] == full3["summary"]


# ------------------------------------------------------------------ S5 unknown / security / performance


def test_s5_unknown_dependency_blocks_and_recompute_fails_closed(core, tmp_path) -> None:
    ctx = _full_setup(core, tmp_path)
    root = ctx["root"]
    slot_p = root / "dataset-slots" / "sales.json"
    slot_p.unlink()  # 槽位缺失 → 所有依赖无法确认（unknown 不等于 fresh）
    rep = _check(core, root)
    assert rep["state"] == "unknown" and rep["summary"]["fresh"] == 0 and rep["summary"]["unknown"] == 11
    assert len(rep["unknown_items"]) == 11
    assert all(i["reason"] == "dataset_unresolved" and i["stale"] is False for i in rep["unknown_items"])
    assert rep["preflight"] == {"counted": True, "blocking": True, "can_deliver": False}
    pf = _core_ok(core, "stale-preflight", {"root": str(root)})
    assert pf["can_deliver"] is False and {b["code"] for b in pf["blockers"]} == {"data_stale_unknown"}
    before = _tree(root)
    op = _core_ok(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"})
    _validate("nf-data-stale-operation", op)
    assert op["ok"] is True and op["already"] is True and op["already_fresh"] is False
    assert op["changed"] == [] and op["report"]["state"] == "unknown"
    assert op["report"]["preflight"]["can_deliver"] is False
    assert _tree(root) == before, "unknown 下 recompute 无可重算项，必须零写入且保持 unknown/blocked"
    assert _check(core, root)["report_digest"] == rep["report_digest"]


def test_s5_security_tamper_and_error_matrix(core, tmp_path) -> None:
    ctx = _full_setup(core, tmp_path)
    root = ctx["root"]
    # outputs 越出数据根 / 不存在 / 非数组
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "manifest.json").write_text("{}", encoding="utf-8")
    _cli(core, "stale-check", {"root": str(root), "outputs": [str(outside)]}, "NF-STALE-008")
    _cli(core, "stale-check", {"root": str(root), "outputs": [str(root / "rendered" / "nope" / "manifest.json")]}, "NF-STALE-014")
    _cli(core, "stale-check", {"root": str(root), "outputs": "x"}, "NF-STALE-001")
    _cli(core, "stale-check", {"root": str(root / "no-such-root")}, "NF-STALE-011")
    # root 内 manifest 显式传（同 head）→ 同 digest
    rep0 = _check(core, root)
    rep1 = _check(core, root, outputs=["rendered/report/manifest.json"])
    assert rep1["report_digest"] == rep0["report_digest"]
    rep_dir = _check(core, root, outputs=["rendered/report"])
    assert rep_dir["report_digest"] == rep0["report_digest"]

    # confirm / expect 校验
    before = _tree(root)
    _cli(core, "stale-recompute", {"root": str(root)}, "NF-STALE-003")
    _cli(core, "stale-recompute", {"root": str(root), "confirm": True, "expect_report_digest": "0" * 64}, "NF-STALE-005")
    assert _tree(root) == before
    # ignore 的 happy path（fresh 也可记录；still fresh? ack 不改 state）
    ign = _core_ok(core, "stale-ignore", {"root": str(root), "confirm": True, "by": "tester", "note": "n", "at": AT3})
    assert ign["ok"] is True and ign["report"]["state"] == "fresh"

    # 报告被改 → stale-show 复算不符 NF-STALE-005
    _swap_to_v2(core, ctx)
    op = _core_ok(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"})
    before_report_digest = op["report_before_digest"]
    rid = "dst_" + before_report_digest[:16]
    rp = root / "data-stale" / "reports" / f"{rid}.json"
    doc = json.loads(rp.read_text(encoding="utf-8"))
    doc["summary"]["stale"] = 0
    rp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    env = _core_err(core, "stale-show", {"root": str(root), "id": rid}, "NF-STALE-005")
    assert env["error"]["code"] == "NF-STALE-005"

    # 新报告（after）仍然可读且 digest 自洽
    after = _core_ok(core, "stale-show", {"root": str(root), "id": "dst_" + op["report_after_digest"][:16]})
    assert after["found"] is True and after["report"]["report_digest"] == op["report_after_digest"]


def test_s5_perf_1000_items_and_100_stale_recompute(core, tmp_path) -> None:
    root, imp1 = _setup_main(core, tmp_path, bindings=False)
    east_sum = F_sum(where={"region": "east"})
    sv = _save(core, root, east_sum, "east_sum")
    template = json.loads((root / "computed-numbers" / f"{sv['id']}.json").read_text(encoding="utf-8"))
    imp2 = _import(core, root, text=MAIN_V2_CSV, source_name="sales_v2.csv", at=AT2)
    _swap(core, root, imp2["id"])
    # 合成 1000 个 fresh 节点（同 schema，dataset_digest=当前 v2）测 stale 检测 p95
    import copy as _copy
    nodes_dir = root / "computed-numbers"
    base_id = sv["id"]
    for i in range(1000):
        n = _copy.deepcopy(template)
        name = f"n{i:04d}"
        nid = "num_" + _sha({"schema": "nf-computed-number-id/1", "slot": "sales", "name": name, "formula": east_sum})[:16]
        n["id"] = nid
        n["name"] = name
        n["dataset_id"] = imp2["id"]
        n["dataset_digest"] = imp2["dataset_digest"]
        n["rows_digest"] = imp2["rows_digest"]
        n["computed_digest"] = "c" * 64
        n["value_digest"] = "d" * 64
        n["history"] = []
        (nodes_dir / f"{nid}.json").write_text(json.dumps(n, ensure_ascii=False), encoding="utf-8")
    check_last = {}

    def _check_round():
        inner = []
        for _ in range(5):
            t0 = time.perf_counter()
            out = _core_ok(core, "stale-check", {"root": str(root)})
            inner.append(time.perf_counter() - t0)
            check_last["rep"] = out
        return inner

    perf_results = perf_gate.measure(_check_round, [
        {"id": "v6_24.stale_check.max", "budget_ms": 200.0, "metric": "max"},
    ], unit="s")
    rep = check_last["rep"]
    assert len(rep["items"]) == 1001
    assert rep["summary"]["stale"] == 0 and rep["summary"]["fresh"] == 1001

    # 100 个 stale 节点一键重算 ≤ 2s：把这 1000 个里前 100 个改回 v1 dataset_digest（模拟未重算旧节点）
    # 模板原节点（v2 fresh）不在 stale 集合里；节点 formula 相同且 name 唯一 → 用 Python 计算 id 同上。
    old_nodes = []
    for i in range(100):
        name = f"n{i:04d}"
        nid = "num_" + _sha({"schema": "nf-computed-number-id/1", "slot": "sales", "name": name, "formula": east_sum})[:16]
        p = nodes_dir / f"{nid}.json"
        n = json.loads(p.read_text(encoding="utf-8"))
        n["dataset_id"] = imp1["id"]
        n["dataset_digest"] = imp1["dataset_digest"]
        n["rows_digest"] = imp1["rows_digest"]
        p.write_text(json.dumps(n, ensure_ascii=False), encoding="utf-8")
        old_nodes.append(nid)
    recomputed = {}

    def _recompute_round():
        t0 = time.perf_counter()
        out = _core_ok(core, "stale-recompute", {"root": str(root), "confirm": True, "at": AT3, "by": "tester"})
        elapsed_inner = time.perf_counter() - t0
        recomputed["op"] = out
        return [elapsed_inner]

    perf_results += perf_gate.measure(_recompute_round, [
        {"id": "v6_24.stale_recompute.sum", "budget_ms": 2000.0, "metric": "sum"},
    ], unit="s", max_rounds=1)
    op = recomputed["op"]
    assert op["ok"] is True and len(op["changed"]) == 100
    assert {c["id"] for c in op["changed"]} == set(old_nodes)
    after = _check(core, root)
    assert after["summary"]["stale"] == 0 and after["summary"]["fresh"] == 1001
    for res in perf_results:
        print(f"PERF V6-24: {res.check_id} {res.metric}={res.measured_ms:.3f}ms budget={res.budget_ms:.0f}ms baseline={res.baseline_ms}ms ratio={res.ratio}")
    perf_gate.enforce(perf_results)
