"""V6-32 长文→问答 E2E：真实 nf-app-core + nf_app CLI。

覆盖 S1 schema/fixtures/校验；S2 从 V6-30 source graph 的 point_unit sources 生成候选 Q/A（每条 A 带 source block refs + quote；初始 candidate；V6-29 qa form-check）；
S3 双向 qa-source-map（item→source、source→items/计数/零/missing）、confirmed 门槛（无来源/坏来源/缺 confirm 行为不得 confirmed，显示降级）、
qa-edit（保源/history/needs_review）、qa-delete（tombstone）、source 改→outdated→reproject（保 edits、旧 set 快照、confirmed 降 needs_review）；
S4 CLI/registry/consent/Studio 静态；S5 坏 rule/无源/重复/空/上限/坏 source 零写入/并发/性能/14 道。
不使用 mock；读操作不改 bytes；写操作无 confirm 零写入。"""

from __future__ import annotations

import concurrent.futures
import copy
import hashlib
import json
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import jsonschema
import pytest

import perf_gate

from conftest import REPO, run_cli_inprocess as run_cli

AT = "2026-12-18T10:00:00+08:00"
AT2 = "2026-12-18T10:10:00+08:00"
AT3 = "2026-12-18T10:20:00+08:00"
AT4 = "2026-12-18T10:30:00+08:00"
AT5 = "2026-12-18T10:40:00+08:00"
SCHEMA_DIR = REPO / "app" / "schema"
VALID_DIR = REPO / "app" / "fixtures" / "schema" / "valid"
INVALID_DIR = REPO / "app" / "fixtures" / "schema" / "invalid"
BUILTIN_RULE_ID = "qa_one_per_point"
CSV1 = "region,amount,qty\neast,50,5\nwest,70,7\nnorth,20,2\n"
BASE_POINTS = [
    ("成本下降", "采用批处理后，单件处理成本下降 32%。"),
    ("质量提升", "返工率从 8% 降到 2%。"),
    ("交付更快", "交付周期缩短到 3 天。"),
]
STMT2_NEW = "返工率从 8% 降到 1%。"
VARIANT_Q = "关于「{title}」，原文给出的关键事实是什么？"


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
    if not root.exists():
        return {}
    return {str(p.relative_to(root)).replace("\\", "/"): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _rule(rule_id: str = "qa_two_per_point", title: str = "一点两问（多候选）", one_per_source: bool = False,
          variants: list[str] | None = None, max_items: int = 100, version: str = "1.0.0",
          template: str = "关于「{title}」，要点是什么？") -> dict:
    r = {
        "schema": "nf-qa-rule/1", "id": rule_id, "title": title, "version": version, "target_form": "qa",
        "source_kind": "point_unit", "one_per_source": one_per_source,
        "question": {"template": template, "from": "point.title"},
        "answer": {"from": "point.statement"}, "status": "candidate", "max_items": max_items,
    }
    if variants is not None:
        r["question"]["variants"] = variants
    r["rule_digest"] = _sha(r)
    return r


def _item_digest(item: dict) -> dict:
    d = copy.deepcopy(item)
    d.pop("item_digest", None)
    item["item_digest"] = _sha(d)
    return item


def _resign_set(s: dict) -> dict:
    """重签 items[].item_digest 与 set_digest（绕过摘要检查，专测语义/schema 后面的门）。"""
    for it in s.get("items", []):
        if isinstance(it, dict):
            _item_digest(it)
    d = copy.deepcopy(s)
    for k in ("set_digest", "created_at", "updated_at", "by"):
        d.pop(k, None)
    s["set_digest"] = _sha(d)
    return s


def _mk_point(core: Path, root: Path, title: str, statement: str, at: str = AT) -> dict:
    name = "evidence-%s.md" % (abs(hash(title)) % 100000)
    src = root / name
    if not src.exists():
        src.write_text("证据摘录。\n", encoding="utf-8")
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    r = _ok(core, "point-create", {
        "root": str(root), "title": title, "statement": statement,
        "source": {"input_refs": [{"kind": "file", "id": name, "digest": digest, "locator": name}]},
        "confirm": True, "at": at, "by": "tester",
    })
    assert r["point"]["statement"] == statement
    return r["point"]


def _mk_graph(core: Path, root: Path, points: list[dict], title: str = "成本结论问答",
              placement_order: list[int] | None = None, extra_sources: list[dict] | None = None,
              at: str = AT, forms: tuple[str, ...] = ("longform",)) -> dict:
    sources = [{"id": "src_%d" % i, "kind": "point_unit", "ref": p["id"]} for i, p in enumerate(points)]
    sources.extend(extra_sources or [])
    order = placement_order if placement_order is not None else list(range(len(points)))
    placements = []
    for j, i in enumerate(order):
        for form in forms:
            unit = "body"
            path = "body.paragraph[%d]" % j
            placements.append({"id": "pl_%d_%s" % (i, form), "form": form, "unit_id": unit, "path": path, "source_id": "src_%d" % i})
    for extra in extra_sources or []:
        placements.append({"id": "pl_%s" % extra["id"], "form": "longform", "unit_id": "body", "path": "body.extra.%s" % extra["id"], "source_id": extra["id"]})
    op = _ok(core, "projection-create", {"root": str(root), "graph": {"title": title, "delivery_form_ids": list(forms), "sources": sources, "placements": placements}, "confirm": True, "at": at, "by": "tester"})
    return op


def _mk_number(core: Path, root: Path) -> str:
    contract = {
        "schema": "nf-dataset-contract/1", "id": "sales_contract", "title": "销售", "version": "1.0.0",
        "columns": [{"name": "region", "type": "string", "required": True}, {"name": "amount", "type": "number"}, {"name": "qty", "type": "integer", "required": True, "minimum": 1}],
        "primary_key": ["region"],
    }
    _ok(core, "dataset-contract-register", {"root": str(root), "contract": contract, "confirm": True, "at": AT, "by": "tester"})
    _ok(core, "dataset-import", {"root": str(root), "contract_id": "sales_contract", "text": CSV1, "format": "csv", "source_name": "sales.csv", "slot": "sales", "confirm": True, "at": AT, "by": "tester"})
    prec = {"decimals": 0, "scale": "decimal", "rounding": "half_up", "grouping": False}
    r1 = _ok(core, "number-save", {"root": str(root), "slot": "sales", "name": "total", "formula": {"op": "sum", "column": "amount", "precision": prec}, "confirm": True, "at": AT, "by": "tester"})
    assert r1["result"]["display"] == "140"
    return r1["id"]


def _setup(core: Path, root: Path, title: str = "成本结论问答", rule_id: str | None = None, rule: dict | None = None) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    pts = [_mk_point(core, root, t, s) for t, s in BASE_POINTS]
    g = _mk_graph(core, root, pts, title=title)
    gid = g["graph_id"]
    if rule is not None:
        _ok(core, "qa-rule-save", {"root": str(root), "rule": rule, "confirm": True, "at": AT, "by": "tester"})
    req = {"root": str(root), "graph_id": gid, "confirm": True, "at": AT, "by": "tester"}
    if rule_id:
        req["rule_id"] = rule_id
    op = _ok(core, "qa-generate", req)
    _jsonschema("nf-qa-operation", op)
    assert op["action"] == "generate" and op["already"] is False and op["ok"] is True
    return {"root": root, "pts": pts, "gid": gid, "graph": g["graph"], "op": op, "set": op["set"], "sid": op["set_id"],
            "digest": op["set_digest"], "title": title}


def _show(core: Path, ctx: dict, **kw) -> dict:
    req = {"root": str(ctx["root"]), "id": ctx["sid"]}
    req.update(kw)
    return _ok(core, "qa-show", req)


def _map(core: Path, ctx: dict, **kw) -> dict:
    req = {"root": str(ctx["root"]), "id": ctx["sid"]}
    req.update(kw)
    return _ok(core, "qa-source-map", req)


def _set_file(ctx: dict) -> Path:
    return ctx["root"] / "qa-sets" / (ctx["sid"] + ".json")


def _confirm(core: Path, ctx: dict, item_id: str, at: str = AT2, **kw) -> dict:
    req = {"root": str(ctx["root"]), "id": ctx["sid"], "item_id": item_id, "confirm": True, "at": at, "by": "tester"}
    req.update(kw)
    return _ok(core, "qa-confirm", req)


def _edit(core: Path, ctx: dict, item_id: str, at: str = AT2, **kw) -> dict:
    req = {"root": str(ctx["root"]), "id": ctx["sid"], "item_id": item_id, "confirm": True, "at": at, "by": "tester"}
    req.update(kw)
    return _ok(core, "qa-edit", req)


def _delete(core: Path, ctx: dict, item_id: str, at: str = AT2, **kw) -> dict:
    req = {"root": str(ctx["root"]), "id": ctx["sid"], "item_id": item_id, "confirm": True, "at": at, "by": "tester"}
    req.update(kw)
    return _ok(core, "qa-delete", req)


def _reproject(core: Path, ctx: dict, at: str = AT3, **kw) -> dict:
    req = {"root": str(ctx["root"]), "id": ctx["sid"], "confirm": True, "at": at, "by": "tester"}
    req.update(kw)
    return _ok(core, "qa-reproject", req)


# ------------------------------------------------------------------ S1


def test_s1_schema_fixtures_and_validation(core, tmp_path) -> None:
    for stem in ("nf-qa-rule", "nf-qa-set", "nf-qa-source-map", "nf-qa-operation"):
        valid = list((VALID_DIR / stem).glob("*.json"))
        assert valid, stem
        for f in valid:
            _jsonschema(stem, json.loads(f.read_text(encoding="utf-8")))
        bad = list((INVALID_DIR / stem).glob("*.json"))
        assert len(bad) >= 2, stem
        schema = json.loads((SCHEMA_DIR / f"{stem}.schema.json").read_text(encoding="utf-8"))
        for f in bad:
            assert list(jsonschema.Draft202012Validator(schema).iter_errors(json.loads(f.read_text(encoding="utf-8")))), f
    ctx = _setup(core, tmp_path / "root")
    shown = _show(core, ctx)
    s = shown["set"]
    _jsonschema("nf-qa-set", s)
    val = _ok(core, "qa-validate", {"set": s, "root": str(ctx["root"])})
    assert val["valid"] is True and val["issues"] == [] and val["error_count"] == 0
    assert val["item_count"] == 3 and val["status_counts"] == {"candidate": 3, "needs_review": 0, "confirmed": 0, "deleted": 0}
    # set_digest 可复算（去掉 set_digest/created_at/updated_at/by）
    calc = copy.deepcopy(s)
    for k in ("set_digest", "created_at", "updated_at", "by"):
        calc.pop(k)
    assert _sha(calc) == s["set_digest"] and s["set_digest"] == ctx["digest"]
    # item_digest 逐条可复算
    for it in s["items"]:
        c = copy.deepcopy(it); c.pop("item_digest")
        assert _sha(c) == it["item_digest"]
    # rule schema + digest + validate
    rule = _ok(core, "qa-rule-show", {"id": BUILTIN_RULE_ID, "root": str(ctx["root"])})["rule"]
    _jsonschema("nf-qa-rule", rule)
    rc = copy.deepcopy(rule); rc.pop("rule_digest")
    assert _sha(rc) == rule["rule_digest"] and rule["target_form"] == "qa" and rule["status"] == "candidate"
    rv = _ok(core, "qa-rule-validate", {"rule": rule, "root": str(ctx["root"])})
    assert rv["valid"] is True and rv["rule_digest"] == rule["rule_digest"]
    # 非法 rule：缺模板 / target_form 非 qa / 一源多候选缺 variants / variants 与 template 重复 / digest 被改 → path+fix
    bad = copy.deepcopy(rule); bad["target_form"] = "cards"
    v = _ok(core, "qa-rule-validate", {"rule": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["path"] == "$.target_form" and i["fix"] for i in v["issues"])
    bad = copy.deepcopy(rule); bad.pop("question")
    v = _ok(core, "qa-rule-validate", {"rule": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["path"].startswith("$.question") and i["fix"] for i in v["issues"])
    bad = _rule("qa_bad_multi", "坏多候选", one_per_source=False, variants=None)
    v = _ok(core, "qa-rule-validate", {"rule": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["code"] == "NF-QA-004" and i["path"] == "$.question.variants" and i["fix"] for i in v["issues"])
    bad = _rule("qa_bad_multi2", "坏多候选2", one_per_source=False, variants=["关于「{title}」，要点是什么？"])
    v = _ok(core, "qa-rule-validate", {"rule": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["code"] == "NF-QA-004" and i["path"] == "$.question.variants" for i in v["issues"])
    bad = copy.deepcopy(rule); bad["version"] = "9.9.9"
    v = _ok(core, "qa-rule-validate", {"rule": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["code"] == "NF-QA-015" and i["path"] == "$.rule_digest" for i in v["issues"])
    bad = copy.deepcopy(rule); bad["status"] = "confirmed"
    v = _ok(core, "qa-rule-validate", {"rule": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["path"] == "$.status" for i in v["issues"])
    # qa-set 语义负例（重签摘要绕开 digest 检查，专测语义门）：无来源 / 坏 digest / 坏 path / 无 confirm history 的 confirmed /
    # ordinal 乱 / derived_from 不一致 / source_version_digest 被改 / 重复 item id
    def _val(d):
        return _ok(core, "qa-validate", {"set": d, "root": str(ctx["root"])})

    d = copy.deepcopy(s); d["items"][0]["source_refs"] = []
    v = _val(_resign_set(d))
    assert v["valid"] is False and any(i["path"] == "$.items[0].source_refs" and i["fix"] for i in v["issues"])
    d = copy.deepcopy(s); d["items"][0]["source_refs"][0]["digest"] = "0" * 64
    v = _val(_resign_set(d))
    assert v["valid"] is False and any(i["code"] == "NF-QA-003" and i["path"].startswith("$.items[0].source_refs[0]") for i in v["issues"])
    d = copy.deepcopy(s); d["items"][0]["source_refs"][0]["path"] = "point-units/nope/v1.json"
    v = _val(_resign_set(d))
    assert v["valid"] is False and any(i["code"] == "NF-QA-003" and "path" in i["message"] for i in v["issues"])
    d = copy.deepcopy(s); d["items"][0]["status"] = "confirmed"
    v = _val(_resign_set(d))
    assert v["valid"] is False and any(i["path"] == "$.items[0].history" and "confirm" in i["message"] for i in v["issues"])
    d = copy.deepcopy(s); d["items"][1]["ordinal"] = 9
    v = _val(_resign_set(d))
    assert v["valid"] is False and any(i["path"] == "$.items[1].ordinal" for i in v["issues"])
    d = copy.deepcopy(s); d["items"][0]["derived_from"]["rule_id"] = "other_rule"
    v = _val(_resign_set(d))
    assert v["valid"] is False and any(i["path"] == "$.items[0].derived_from" for i in v["issues"])
    d = copy.deepcopy(s); d["source_version_digest"] = "0" * 64
    v = _val(_resign_set(d))
    assert v["valid"] is False and any(i["path"] == "$.source_version_digest" for i in v["issues"])
    d = copy.deepcopy(s); d["items"][1]["id"] = d["items"][0]["id"]
    v = _val(_resign_set(d))
    assert v["valid"] is False and any(i["code"] == "NF-QA-008" and "重复 item id" in i["message"] for i in v["issues"])
    # schema required（jsonschema 层）：缺 items / 空 source_refs / status 非 enum
    schema = json.loads((SCHEMA_DIR / "nf-qa-set.schema.json").read_text(encoding="utf-8"))
    d = copy.deepcopy(s); d.pop("items")
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(d))
    d = copy.deepcopy(s); d["items"][0]["source_refs"] = []
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(d))
    d = copy.deepcopy(s); d["items"][0]["status"] = "accepted"
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(d))
    # form_check 被改（重签 set_digest 后 qa-validate 以 V6-29 qa 形态重算发现）
    d = copy.deepcopy(s); d["form_check"]["check_digest"] = "0" * 64
    v = _val(_resign_set(d))
    assert v["valid"] is False and any(i["code"] == "NF-QA-015" and i["path"] == "$.form_check.check_digest" for i in v["issues"])
    d = copy.deepcopy(s); d["form_check"]["passed"] = False
    v = _val(_resign_set(d))
    assert v["valid"] is False and any(i["code"] == "NF-QA-004" and i["path"].startswith("$.form_check") for i in v["issues"])

# ------------------------------------------------------------------ S2


def test_s2_generate_source_refs_initial_candidate_and_qa_form(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    before_pts = _tree(root / "point-units")
    before_graphs = _tree(root / "projections")
    sh = _show(core, ctx)
    assert sh["state"] == "fresh" and sh["ready"] is True and sh["item_count"] == 3
    s = sh["set"]
    assert s["title"] == "成本结论问答" and s["rule_id"] == BUILTIN_RULE_ID
    assert [it["ordinal"] for it in s["items"]] == [0, 1, 2]
    assert all(it["status"] == "candidate" for it in s["items"])
    assert all(row["status"] == "candidate" and row["effective_status"] == "candidate" and row["state"] == "fresh" for row in sh["items"])
    for i, (it, pt) in enumerate(zip(s["items"], ctx["pts"])):
        assert re.fullmatch(r"qa_[0-9a-f]{16}", it["id"]), it["id"]
        assert re.fullmatch(r"qaset_[0-9a-f]{16}", ctx["sid"]), ctx["sid"]
        assert it["question"] == "关于「%s」，要点是什么？" % pt["title"]
        assert it["answer"] == pt["statement"] and it["answer"]
        assert len(it["source_refs"]) == 1, "每条 A 必须带来源块（且一源一答恰 1 条）"
        r = it["source_refs"][0]
        assert r["source_id"] == "src_%d" % i and r["kind"] == "point_unit"
        assert r["ref"] == pt["id"] and r["point_id"] == pt["id"] and r["title"] == pt["title"]
        assert r["version"] == pt["version"] == 1 and r["digest"] == pt["point_digest"]
        assert r["path"] == "point-units/%s/v1.json" % pt["id"] and r["locator"] == "statement"
        assert r["quote"] == pt["statement"], "source_ref 必须带可读 source 文本（quote）"
        p = root / r["path"]
        assert p.is_file(), "source_ref.path 必须能跳回原 point 块文件"
        assert json.loads(p.read_text(encoding="utf-8"))["statement"] == r["quote"]
        df = it["derived_from"]
        assert df == {"rule_id": BUILTIN_RULE_ID, "rule_version": "1.0.0", "rule_digest": s["rule_digest"],
                      "source_id": "src_%d" % i, "source_kind": "point_unit", "template_index": 0, "path": r["path"]}
        assert it["edits"] == [] and it["history"] == []
    # source_version_digest 可复算
    svd = _sha({"schema": "nf-qa-source-version/1", "graph_id": ctx["gid"], "graph_digest": ctx["graph"]["projection_digest"],
                "sources": [{"source_id": "src_%d" % i, "ref": p["id"], "version": p["version"], "digest": p["point_digest"]} for i, p in enumerate(ctx["pts"])]})
    assert svd == s["source_version_digest"]
    # V6-29 qa form-check：真实报告嵌入；passed=true 且 ready=true
    fc = s["form_check"]
    _jsonschema("nf-delivery-form-check", fc)
    assert fc["form_id"] == "qa" and fc["passed"] is True and fc["issues"] == [] and s["ready"] is True
    assert fc["check_digest"] == _sha({k: v for k, v in fc.items() if k != "check_digest"})
    # 同 rule+graph 重复 generate（不同 at/by）→ already=true 同 set id/digest；source/graph 字节不变
    again = _ok(core, "qa-generate", {"root": str(root), "graph_id": ctx["gid"], "confirm": True, "at": AT4, "by": "other"})
    assert again["already"] is True and again["set_id"] == ctx["sid"] and again["set_digest"] == ctx["digest"]
    assert _tree(root / "point-units") == before_pts, "qa generate 不得改 point 本体"
    assert _tree(root / "projections") == before_graphs, "qa generate 不得改 V6-30 来源图"
    # 顺序稳定：placements 首次出现顺序 [2,0,1] 优先于 sources 顺序
    root2 = tmp_path / "root2"; root2.mkdir()
    pts2 = [_mk_point(core, root2, t + "B", s) for t, s in BASE_POINTS]
    g2 = _mk_graph(core, root2, pts2, title="顺序问答", placement_order=[2, 0, 1])
    op2 = _ok(core, "qa-generate", {"root": str(root2), "graph_id": g2["graph_id"], "confirm": True, "at": AT, "by": "tester"})
    refs = [it["source_refs"][0]["ref"] for it in op2["set"]["items"]]
    assert refs == [pts2[2]["id"], pts2[0]["id"], pts2[1]["id"]]
    # 一源多候选：one_per_source=false + variants → 每 source 按 template[0], template[1] 出 2 条，共 6 条；id 唯一；问题不同
    root3 = tmp_path / "root3"; root3.mkdir()
    multi_rule = _rule("qa_two_per_point", "一点两问", one_per_source=False, variants=[VARIANT_Q], max_items=100)
    ctx3 = _setup(core, root3, title="多候选问答", rule_id="qa_two_per_point", rule=multi_rule)
    s3 = ctx3["set"]
    assert len(s3["items"]) == 6
    assert [it["ordinal"] for it in s3["items"]] == [0, 1, 2, 3, 4, 5]
    assert [it["source_refs"][0]["source_id"] for it in s3["items"]] == ["src_0", "src_0", "src_1", "src_1", "src_2", "src_2"]
    assert [it["derived_from"]["template_index"] for it in s3["items"]] == [0, 1, 0, 1, 0, 1]
    assert len({it["id"] for it in s3["items"]}) == 6
    titles = ["成本下降", "质量提升", "交付更快"]
    for i, it in enumerate(s3["items"]):
        exp = ("关于「%s」，要点是什么？" if i % 2 == 0 else "关于「%s」，原文给出的关键事实是什么？") % titles[i // 2]
        assert it["question"] == exp, (i, it["question"], exp)
    assert s3["items"][1]["answer"] == ctx3["pts"][0]["statement"]
    assert all(it["source_refs"][0]["digest"] == ctx3["pts"][i // 2]["point_digest"] for i, it in enumerate(s3["items"]))
    assert s3["ready"] is True and s3["form_check"]["passed"] is True
    # 超 max_items：自定义 rule max_items=2 + 3 个 point → NF-QA-007，不生成 set
    root4 = tmp_path / "root4"; root4.mkdir()
    _mk_point(core, root4, "A", "甲。"); _mk_point(core, root4, "B", "乙。"); _mk_point(core, root4, "C", "丙。")
    pts4 = [_ok(core, "point-list", {"root": str(root4)})["points"][i]["id"] for i in range(3)]
    g4 = _mk_graph(core, root4, [{"id": p} for p in pts4], title="上限问答")
    _ok(core, "qa-rule-save", {"root": str(root4), "rule": _rule("qa_max2", "上限 2", one_per_source=True, max_items=2), "confirm": True, "at": AT, "by": "tester"})
    env = _err(core, "qa-generate", {"root": str(root4), "graph_id": g4["graph_id"], "rule_id": "qa_max2", "confirm": True}, "NF-QA-007")
    assert not (root4 / "qa-sets").exists(), "超上限失败不得留下 set"


# ------------------------------------------------------------------ S3: gates / map / edit / delete / history


def test_s3_confirm_gate_edit_delete_map_and_history(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    sid = ctx["sid"]
    s0 = _show(core, ctx)["set"]
    i0, i1, i2 = [it["id"] for it in s0["items"]]
    # 双向 qa-source-map（fresh）：source→items 计数/路径与 item→source 对齐；零项/缺失明确
    m = _map(core, ctx)
    _jsonschema("nf-qa-source-map", m)
    assert m["state"] == "fresh" and m["item_count"] == 3 and m["source_count"] == 3 and m["link_count"] == 3
    assert m["missing"] == [] and m["issues"] == [] and m["qa_set_id"] == sid and m["qa_set_digest"] == s0["set_digest"]
    assert [b["source_id"] for b in m["by_source"]] == ["src_0", "src_1", "src_2"]
    for i, row in enumerate(m["by_source"]):
        assert row["kind"] == "point_unit" and row["ref"] == ctx["pts"][i]["id"] and row["title"] == ctx["pts"][i]["title"]
        assert row["recorded_digest"] == row["current_digest"] == ctx["pts"][i]["point_digest"]
        assert row["recorded_version"] == row["current_version"] == 1
        assert row["state"] == "valid" and row["count"] == 1 == len(row["items"])
        mi = row["items"][0]
        assert mi["qa_id"] == s0["items"][i]["id"] and mi["question"] == s0["items"][i]["question"]
        assert mi["status"] == "candidate" and mi["effective_status"] == "candidate"
        assert mi["path"] == "qa-sets/%s.json#items[%d]" % (sid, i) and mi["item_path"] == "items[%d]" % i
        assert row["path"] == s0["items"][i]["source_refs"][0]["path"] and row["locator"] == "statement"
    md = copy.deepcopy(m); md.pop("map_digest")
    assert _sha(md) == m["map_digest"]
    assert _map(core, ctx) == m, "qa-source-map 必须确定性"
    # item→source（show 的 source_refs.path）与 source→item（map）互相可达
    sh0 = _show(core, ctx)
    for row in sh0["items"]:
        ref = row["source_refs"][0]
        assert (root / ref["path"]).is_file()
        assert any(mi["qa_id"] == row["qa_id"] for b in m["by_source"] if b["source_id"] == ref["source_id"] for mi in b["items"])
    # 确认门槛：显式 qa-confirm（来源有效）→ confirmed + history
    cf = _confirm(core, ctx, i0, note="审阅通过")
    _jsonschema("nf-qa-operation", cf)
    assert cf["action"] == "confirm" and cf["already"] is False and cf["ok"] is True
    assert cf["previous_set_digest"] == s0["set_digest"] and cf["set_digest"] != s0["set_digest"]
    assert len(cf["changed"]) == 1 and cf["untouched"] == 2 and cf["unchanged_count"] == 2
    after = cf["item"]
    assert after["status"] == "confirmed" and after["id"] == i0
    assert after["history"][-1] == {"action": "confirm", "at": AT2, "by": "tester", "from_status": "candidate", "to_status": "confirmed", "note": "审阅通过"}
    assert after["source_refs"] == s0["items"][0]["source_refs"]
    acopy = copy.deepcopy(after); acopy.pop("item_digest")
    assert _sha(acopy) == after["item_digest"]
    assert cf["history"]["digest"] == s0["set_digest"] and cf["history"]["path"] == "qa-set-history/%s/%s.json" % (sid, s0["set_digest"])
    sh = _show(core, ctx)
    assert sh["state"] == "fresh" and sh["set_digest"] == cf["set_digest"] and sh["effective_status_counts"]["confirmed"] == 1
    assert sh["items"][0]["status"] == "confirmed" and sh["items"][0]["effective_status"] == "confirmed"
    # 重复 confirm 幂等不写盘
    b = _set_file(ctx).read_bytes()
    same = _confirm(core, ctx, i0, at=AT3)
    assert same["already"] is True and same["changed"] == [] and _set_file(ctx).read_bytes() == b
    # expect_set_digest 不符 → NF-QA-009 零写入
    _err(core, "qa-confirm", {"root": str(root), "id": sid, "item_id": i1, "confirm": True, "expect_set_digest": s0["set_digest"]}, "NF-QA-009")
    assert _set_file(ctx).read_bytes() == b
    # qa-edit：改 question/answer → needs_review；保留 source_refs/derived_from；追加 edits/history；同 id
    ed = _edit(core, ctx, i0, answer="采用批处理后，单件处理成本下降 32%（人工改写）。", question="成本下降的幅度是多少？", note="人工改写")
    _jsonschema("nf-qa-operation", ed)
    assert ed["action"] == "edit" and len(ed["changed"]) == 1 and ed["untouched"] == 2
    before = ed["changed"][0]["before"]
    assert before["status"] == "confirmed" and before["answer"] == s0["items"][0]["answer"]
    after = ed["item"]
    assert after["id"] == i0 and after["status"] == "needs_review"
    assert after["question"] == "成本下降的幅度是多少？" and after["answer"] == "采用批处理后，单件处理成本下降 32%（人工改写）。"
    assert after["source_refs"] == s0["items"][0]["source_refs"] and after["derived_from"] == s0["items"][0]["derived_from"], "edit 必须保留来源链"
    assert len(after["edits"]) == 1
    assert after["edits"][0]["before_question"] == s0["items"][0]["question"] and after["edits"][0]["after_question"] == after["question"]
    assert after["edits"][0]["before_answer"] == s0["items"][0]["answer"] and after["edits"][0]["after_answer"] == after["answer"]
    assert after["history"][-1]["action"] == "edit" and after["history"][-1]["from_status"] == "confirmed" and after["history"][-1]["to_status"] == "needs_review"
    assert ed["history"]["digest"] == cf["set_digest"]
    sh1 = _show(core, ctx)
    assert sh1["state"] == "fresh" and sh1["items"][0]["status"] == "needs_review" and sh1["items"][0]["effective_status"] == "needs_review"
    assert sh1["effective_status_counts"]["confirmed"] == 0
    # 重确认（来源仍有效）→ confirmed；edit 无变化 → already 不写盘
    re_cf = _confirm(core, ctx, i0, at=AT3)
    assert re_cf["item"]["status"] == "confirmed" and len(re_cf["item"]["history"]) == 3
    b2 = _set_file(ctx).read_bytes()
    same_ed = _edit(core, ctx, i0, answer=re_cf["item"]["answer"], at=AT4)
    assert same_ed["already"] is True and same_ed["changed"] == [] and _set_file(ctx).read_bytes() == b2
    assert _ok(core, "qa-history", {"root": str(root), "id": sid})["count"] == 3
    # 只改 question，answer 保持；edits 追加
    e2 = _edit(core, ctx, i0, question="成本降了多少？", at=AT4)
    assert e2["item"]["answer"] == re_cf["item"]["answer"] and e2["item"]["status"] == "needs_review" and len(e2["item"]["edits"]) == 2
    # qa-delete → tombstone（不消失；保留来源/文本/历史；其它 QA 字节不变）；重复 delete 幂等
    pre_del = _show(core, ctx)["set"]
    dl = _delete(core, ctx, i1, note="重复，删")
    _jsonschema("nf-qa-operation", dl)
    assert dl["action"] == "delete" and len(dl["changed"]) == 1 and dl["untouched"] == 2
    assert dl["item"]["status"] == "deleted"
    assert len(dl["set"]["items"]) == 3 and dl["set"]["items"][1]["id"] == i1, "tombstone 不能从 items[] 消失"
    assert dl["item"]["source_refs"] == pre_del["items"][1]["source_refs"] and dl["item"]["question"] == pre_del["items"][1]["question"]
    assert dl["item"]["history"][-1]["action"] == "delete" and dl["item"]["history"][-1]["to_status"] == "deleted"
    before_by = {x["id"]: x for x in pre_del["items"]}
    after_by = {x["id"]: x for x in dl["set"]["items"]}
    assert after_by[i0] == before_by[i0] and after_by[i2] == before_by[i2], "delete 不得影响其它 QA"
    b3 = _set_file(ctx).read_bytes()
    dd = _delete(core, ctx, i1, at=AT5)
    assert dd["already"] is True and _set_file(ctx).read_bytes() == b3
    # deleted tombstone 不能 confirm/edit（不静默复活）
    _err(core, "qa-confirm", {"root": str(root), "id": sid, "item_id": i1, "confirm": True}, "NF-QA-018")
    _err(core, "qa-edit", {"root": str(root), "id": sid, "item_id": i1, "answer": "复活", "confirm": True}, "NF-QA-018")
    assert _set_file(ctx).read_bytes() == b3
    # map 仍见 deleted（source→items 计数含 tombstone；不得漏）
    m2 = _map(core, ctx)
    row = m2["by_source"][1]
    assert row["count"] == 1 and row["items"][0]["qa_id"] == i1 and row["items"][0]["status"] == "deleted" and row["items"][0]["effective_status"] == "deleted"
    assert m2["qa_set_digest"] == dl["set_digest"] and m2["state"] == "fresh"
    # history + 旧快照可追（show --digest 读 qa-set-history）
    hist = _ok(core, "qa-history", {"root": str(root), "id": sid})
    assert hist["count"] == 5, hist
    assert s0["set_digest"] in [h["digest"] for h in hist["history"]]
    snap = _show(core, ctx, digest=s0["set_digest"])
    assert snap["historical"] is True and snap["state"] == "fresh"
    assert snap["set"]["items"][0]["status"] == "candidate" and snap["set"]["items"][0]["edits"] == []
    assert snap["set"]["items"][1]["status"] == "candidate" and snap["set"]["items"][2]["status"] == "candidate"


# ------------------------------------------------------------------ S3: source change → outdated → reproject


def test_s3_source_change_outdated_reproject_keeps_edits_and_history(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    sid = ctx["sid"]
    s0 = _show(core, ctx)["set"]
    i0, i1, i2 = [it["id"] for it in s0["items"]]
    _confirm(core, ctx, i1)
    _edit(core, ctx, i0, answer="人工改写答案：成本下降 32%。")
    _delete(core, ctx, i2)
    s_pre = _show(core, ctx)
    assert s_pre["state"] == "fresh"
    old_digest = s_pre["set_digest"]
    # 改 point 1 → v2：旧 QA 必须显示 outdated（读操作不改盘/不写 history）
    p1_old = ctx["pts"][1]
    pe = _ok(core, "point-edit", {"root": str(root), "id": p1_old["id"], "if_match_digest": p1_old["point_digest"], "statement": STMT2_NEW, "confirm": True, "at": AT2, "by": "tester"})
    assert pe["point"]["version"] == 2 and pe["point"]["point_digest"] != p1_old["point_digest"]
    before_bytes = _set_file(ctx).read_bytes()
    before_hist = _tree(root / "qa-set-history")
    sh = _show(core, ctx)
    assert sh["state"] == "outdated" and sh["issues"] == []
    assert sh["pending_summary"]["changed"] == 1 and sh["pending_summary"]["added"] == 0 and sh["pending_summary"]["removed"] == 0 and sh["pending_summary"]["unchanged"] == 2
    states = {x["qa_id"]: x for x in sh["items"]}
    assert states[i1]["state"] == "outdated" and states[i1]["status"] == "confirmed" and states[i1]["effective_status"] == "needs_review"
    assert states[i0]["state"] == "fresh" and states[i0]["status"] == "needs_review" and states[i0]["effective_status"] == "needs_review"
    assert states[i2]["state"] == "deleted" and states[i2]["effective_status"] == "deleted"
    assert sh["effective_status_counts"]["confirmed"] == 0, "outdated 的 confirmed 不得再显示为已确认"
    assert _set_file(ctx).read_bytes() == before_bytes and _tree(root / "qa-set-history") == before_hist, "qa-show 只读不改盘"
    m = _map(core, ctx)
    assert m["state"] == "outdated"
    b1 = next(b for b in m["by_source"] if b["source_id"] == "src_1")
    assert b1["state"] == "outdated" and b1["recorded_digest"] == p1_old["point_digest"] and b1["current_digest"] == pe["point"]["point_digest"]
    assert b1["recorded_version"] == 1 and b1["current_version"] == 2
    assert b1["items"][0]["effective_status"] == "needs_review" and b1["items"][0]["status"] == "confirmed"
    assert next(b for b in m["by_source"] if b["source_id"] == "src_0")["state"] == "valid"
    # reproject：只更新 changed（item1），保留 edits（item0），deleted 仍 tombstone；旧 set 入 history
    rp = _reproject(core, ctx, at=AT3)
    _jsonschema("nf-qa-operation", rp)
    assert rp["action"] == "reproject" and rp["already"] is False and rp["rule_changed"] is False
    assert rp["previous_set_digest"] == old_digest and rp["untouched"] == 2 and len(rp["changed"]) == 1
    assert [c["qa_id"] for c in rp["changed"]] == [i1] and rp["added"] == [] and rp["removed"] == []
    ch = rp["changed"][0]
    assert ch["before"]["answer"] == p1_old["statement"] and ch["after"]["answer"] == STMT2_NEW
    assert ch["before_digest"] == ch["before"]["item_digest"] and ch["after_digest"] == ch["after"]["item_digest"]
    assert ch["path"] == "items[1]" and ch["source_refs"][0]["version"] == 2
    ai1 = ch["after"]
    assert ai1["status"] == "needs_review" and ai1["source_refs"][0]["digest"] == pe["point"]["point_digest"]
    assert ai1["history"][-1]["action"] == "reproject" and ai1["history"][-1]["from_status"] == "confirmed" and ai1["history"][-1]["to_status"] == "needs_review"
    assert rp["history"]["digest"] == old_digest and rp["set_digest"] == rp["set"]["set_digest"]
    s_now = _show(core, ctx)
    assert s_now["state"] == "fresh"
    now = {x["id"]: x for x in s_now["set"]["items"]}
    assert now[i0]["answer"] == "人工改写答案：成本下降 32%。" and now[i0]["status"] == "needs_review" and len(now[i0]["edits"]) == 1
    assert now[i0]["source_refs"][0]["version"] == 1, "未改版的 source 引用保持 v1 字节不变"
    assert now[i2]["status"] == "deleted" and now[i2]["source_refs"][0]["version"] == 1
    # 旧快照可追：旧 set 里 item1 仍是 confirmed + 旧答案
    old = _show(core, ctx, digest=old_digest)
    assert old["historical"] is True and old["set_digest"] == old_digest
    olditems = {x["id"]: x for x in old["set"]["items"]}
    assert olditems[i1]["status"] == "confirmed" and olditems[i1]["answer"] == p1_old["statement"]
    assert olditems[i0]["answer"] == "人工改写答案：成本下降 32%。"
    # 旧 confirmed 被降 needs_review 后，用当前有效 v2 来源重新确认 → confirmed；新答案
    cf = _confirm(core, ctx, i1, at=AT4)
    assert cf["item"]["status"] == "confirmed" and cf["item"]["answer"] == STMT2_NEW
    # 人工改写答案 + 有效来源也可确认；再 edit → needs_review
    cf0 = _confirm(core, ctx, i0, at=AT4)
    assert cf0["item"]["status"] == "confirmed" and cf0["item"]["answer"] == "人工改写答案：成本下降 32%。"
    ed = _edit(core, ctx, i0, at=AT5, answer="再次改写：32%。")
    assert ed["item"]["status"] == "needs_review" and len(ed["item"]["edits"]) == 2
    # 无变化 reproject → already，不写盘、不新增 history
    b = _set_file(ctx).read_bytes()
    hc = _ok(core, "qa-history", {"root": str(root), "id": sid})["count"]
    rp2 = _reproject(core, ctx, at=AT5)
    assert rp2["already"] is True and rp2["changed"] == [] and rp2["untouched"] == 3
    assert rp2["set_digest"] == _show(core, ctx)["set_digest"] == ed["set_digest"]
    assert _set_file(ctx).read_bytes() == b and _ok(core, "qa-history", {"root": str(root), "id": sid})["count"] == hc
    # 换 rule（一源两问）reproject：rule_changed=true；existing item 按 template_index 保留 edits/deleted/needs_review，新增第二问 candidate
    rule2 = _rule("qa_two_per_point", "一点两问", one_per_source=False, variants=[VARIANT_Q], version="2.0.0")
    _ok(core, "qa-rule-save", {"root": str(root), "rule": rule2, "confirm": True, "at": AT5, "by": "tester"})
    rp3 = _reproject(core, ctx, at=AT5, rule_id="qa_two_per_point")
    assert rp3["rule_changed"] is True and rp3["set"]["rule_id"] == "qa_two_per_point" and rp3["set"]["rule_digest"] == rule2["rule_digest"]
    assert len(rp3["set"]["items"]) == 6 and len(rp3["added"]) == 3 and len(rp3["changed"]) == 3 and rp3["removed"] == [] and rp3["untouched"] == 0
    by_id = {x["id"]: x for x in rp3["set"]["items"]}
    assert by_id[i0]["answer"] == "再次改写：32%。" and by_id[i0]["status"] == "needs_review" and len(by_id[i0]["edits"]) == 2, "换 rule 保留人工编辑"
    assert by_id[i1]["status"] == "needs_review" and by_id[i2]["status"] == "deleted"
    added_items = [a["item"] for a in rp3["added"]]
    assert all("原文给出的关键事实是什么" in it["question"] and it["status"] == "candidate" for it in added_items)
    assert all(it["derived_from"]["template_index"] == 1 and it["source_refs"][0]["quote"] for it in added_items)
    assert _show(core, ctx)["state"] == "fresh" and _show(core, ctx)["rule_changed"] is False
    # 新 rule 下把已确认的旧 item 重新确认，随后「改 rule」不适用，跳过
    _confirm(core, ctx, i1, at=AT5)

# ------------------------------------------------------------------ S4: CLI same digests / human readable


def test_s4_cli_same_digests_and_human_output(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    sid = ctx["sid"]
    core_show = _show(core, ctx)
    # rule list/show/validate via CLI
    rl = _cli_ok("qa", "rule-list")
    assert any(r["id"] == BUILTIN_RULE_ID and r["builtin"] is True for r in rl["rules"])
    rs = _cli_ok("qa", "rule-show", BUILTIN_RULE_ID, "--root", str(root))
    assert rs["rule"]["target_form"] == "qa" and rs["rule"]["question"]["template"] and rs["valid"] is True
    rf = _write(tmp_path / "rule.json", _rule("qa_cli_multi", "CLI 多候选", one_per_source=False, variants=[VARIANT_Q], max_items=40))
    rv = _cli_ok("qa", "rule-validate", str(rf), "--root", str(root))
    assert rv["valid"] is True and rv["rule_digest"] == json.loads(rf.read_text(encoding="utf-8"))["rule_digest"]
    # CLI generate 同 graph → already=true 同 digest
    cg = _cli_ok("qa", "generate", "--graph-id", ctx["gid"], "--root", str(root), "--confirm")
    assert cg["already"] is True and cg["set_digest"] == ctx["digest"]
    # CLI list/show/source-map 与 core 同 digest
    cl = _cli_ok("qa", "list", "--root", str(root))
    assert cl["count"] == 1 and cl["sets"][0]["id"] == sid and cl["sets"][0]["set_digest"] == core_show["set_digest"]
    cs = _cli_ok("qa", "show", sid, "--root", str(root))
    assert cs["set_digest"] == core_show["set_digest"]
    assert [(i["qa_id"], i["status"], i["state"], i["effective_status"], i["source_refs"]) for i in cs["items"]] == \
           [(i["qa_id"], i["status"], i["state"], i["effective_status"], i["source_refs"]) for i in core_show["items"]]
    cm = _cli_ok("qa", "source-map", sid, "--root", str(root))
    assert cm == _map(core, ctx)
    _jsonschema("nf-qa-source-map", cm)
    # CLI validate inline set
    sf = _write(tmp_path / "set.json", core_show["set"])
    cv = _cli_ok("qa", "validate", str(sf), "--root", str(root))
    assert cv["valid"] is True and cv["error_count"] == 0
    # CLI confirm/edit/delete 与 core 同 set_digest
    i0, i1, i2 = [it["id"] for it in core_show["set"]["items"]]
    c1 = _cli_ok("qa", "confirm", sid, "--item", i0, "--note", "CLI 确认", "--root", str(root), "--confirm", "--at", AT2)
    assert c1["item"]["status"] == "confirmed" and _show(core, ctx)["set_digest"] == c1["set_digest"]
    e1 = _cli_ok("qa", "edit", sid, "--item", i0, "--answer", "CLI 改写答案。", "--note", "CLI", "--root", str(root), "--confirm", "--at", AT2)
    assert e1["item"]["status"] == "needs_review" and e1["item"]["source_refs"] == core_show["set"]["items"][0]["source_refs"]
    assert _show(core, ctx)["set_digest"] == e1["set_digest"]
    d1 = _cli_ok("qa", "delete", sid, "--item", i1, "--root", str(root), "--confirm", "--at", AT3)
    assert d1["item"]["status"] == "deleted" and _show(core, ctx)["set_digest"] == d1["set_digest"]
    # CLI rule-save 自定义 + 多候选 generate（6 条）
    srf = _cli_ok("qa", "rule-save", str(rf), "--root", str(root), "--confirm")
    assert srf["rule_id"] == "qa_cli_multi" and srf["already"] is False
    assert _cli_ok("qa", "rule-save", str(rf), "--root", str(root), "--confirm")["already"] is True
    mg = _cli_ok("qa", "generate", "--graph-id", ctx["gid"], "--rule-id", "qa_cli_multi", "--root", str(root), "--confirm")
    assert len(mg["set"]["items"]) == 6 and mg["set"]["ready"] is True
    # 改 point → CLI show outdated；CLI reproject（换多候选 rule）== core 同 digest
    _ok(core, "point-edit", {"root": str(root), "id": ctx["pts"][1]["id"], "if_match_digest": ctx["pts"][1]["point_digest"], "statement": STMT2_NEW, "confirm": True, "at": AT2, "by": "tester"})
    out = _cli_ok("qa", "show", sid, "--root", str(root))
    assert out["state"] == "outdated" and out["pending_summary"]["changed"] >= 1
    old = d1["set_digest"]
    rp = _cli_ok("qa", "reproject", sid, "--rule-id", "qa_cli_multi", "--root", str(root), "--confirm", "--at", AT4)
    core_after = _show(core, ctx)
    assert rp["set_digest"] == core_after["set_digest"] and core_after["state"] == "fresh"
    assert rp["rule_changed"] is True and rp["set"]["rule_id"] == "qa_cli_multi"
    # CLI history + show --digest 读旧快照
    hist = _cli_ok("qa", "history", sid, "--root", str(root))
    assert old in [h["digest"] for h in hist["history"]] and ctx["digest"] in [h["digest"] for h in hist["history"]]
    snap = _cli_ok("qa", "show", sid, "--digest", ctx["digest"], "--root", str(root))
    assert snap["historical"] is True and snap["set"]["items"][0]["status"] == "candidate"
    # CLI 写无 --confirm → exit 3 NF-QA-009 零写入
    b = _set_file(ctx).read_bytes()
    for args in (("confirm", sid, "--item", i2), ("edit", sid, "--item", i0, "--answer", "x"),
                 ("delete", sid, "--item", i2), ("reproject", sid)):
        env = _cli("qa", *args, "--root", str(root)).envelope()
        assert env["exit"] == 3 and env["error"]["code"] == "NF-QA-009", (args, env)
    env = _cli("qa", "generate", "--graph-id", ctx["gid"], "--root", str(root)).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-QA-009"
    assert _set_file(ctx).read_bytes() == b
    # CLI human 输出可读：Q/A/src→来源/来源路径/locator；map 的 source→items；不只颜色
    human = run_cli("qa", "show", sid, "--root", str(root))
    assert human.returncode == 0 and "Q:" in human.stdout and "A:" in human.stdout
    assert "src → source_id=src_0" in human.stdout and "locator=statement" in human.stdout and "point-units/" in human.stdout
    assert "set_digest=" in human.stdout and "source-map" in human.stdout
    hm = run_cli("qa", "source-map", sid, "--root", str(root))
    assert hm.returncode == 0 and "source src_0 →" in hm.stdout and "→ qa_" in hm.stdout and "map_digest=" in hm.stdout
    hlist = run_cli("qa", "list", "--root", str(root))
    assert hlist.returncode == 0 and sid in hlist.stdout and "state=" in hlist.stdout
    # 当前没有 confirmed item：人类可读输出不得出现「已确认」字样（坏/过期 confirmed 也不得显示）
    assert "已确认" not in human.stdout, "无 confirmed item 时 human show 不应出现已确认"


# ------------------------------------------------------------------ S4: registry / consent / Studio static


def test_s4_registry_consent_and_studio_static() -> None:
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = {e["name"]: e for e in reg["entries"]}
    read_ops = ("qa-rule-list", "qa-rule-show", "qa-rule-validate", "qa-validate", "qa-show", "qa-list", "qa-history", "qa-source-map")
    write_ops = ("qa-rule-save", "qa-generate", "qa-confirm", "qa-edit", "qa-delete", "qa-reproject")
    for op in read_ops:
        e = entries[op]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False, op
        assert e["annotations"]["readOnlyHint"] is True, op
    for op in write_ops:
        e = entries[op]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True, op
        assert e["annotations"]["readOnlyHint"] is False, op
        assert any("output" in ex for ex in e["examples"]), op + " 写能力需实跑示例"
        assert e["examples"][0]["input"].get("confirm") is True, op
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    for op in read_ops:
        assert ops[op]["side_effect"] == "none", op
    for op in write_ops:
        assert ops[op]["side_effect"] == "fs_write", op
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    names = {t["name"] for t in mcp["tools"]}
    assert set(read_ops) | set(write_ops) <= names
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    for op in write_ops:
        assert caps[op] == "edit", op
    # 实跑捕获 golden：6 个写 op 都有 output 且已归一化路径
    golden = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    for op in write_ops:
        rows = golden["examples"].get(op)
        assert rows and "output" in rows[0], op
        assert rows[0]["input"]["root"] == "$TMP/root", op
    blob = json.dumps({k: golden["examples"][k] for k in write_ops}, ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData", "mon_7"):
        assert leaked not in blob, leaked
    # Studio（静态面）：服务 + 页面调同一 core op；XAML 键盘/读屏；WinUI 构建/UI smoke 未跑（见方案 §10）
    svc = REPO / "app" / "windows" / "src" / "NFStudio.App.Core" / "QaService.cs"
    page = REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "QaPage.xaml"
    code = REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "QaPage.xaml.cs"
    for f in (svc, page, code):
        assert f.is_file(), f
    st = svc.read_text(encoding="utf-8")
    for op in ("qa-show", "qa-source-map", "qa-generate", "qa-confirm", "qa-edit", "qa-delete", "qa-reproject", "qa-rule-list"):
        assert op in st, op
    x = page.read_text(encoding="utf-8")
    assert "AutomationProperties.Name" in x and "AccessKey" in x and "AutomationProperties.LiveSetting" in x
    for needle in ("source-map", "confirm", "delete", "reproject", "source_refs", "effective_status", "已确认", "tombstone"):
        assert needle in x, needle
    c = code.read_text(encoding="utf-8")
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(
        REPO / "app" / "windows" / "src" / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot().findall("data")}
    ux_ref = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')
    copy = "\n".join(zh.get(k, "") for k in ux_ref.findall(c))
    for needle in ("Confirm(", "Edit(", "Delete(", "Reproject(", "SourceMap(", "[OUTDATED]", "[DELETED]", "[INVALID]",
                   "[MISSING SOURCE]", "[CONFIRMED→降级", "effective_status", "source_refs", "locator"):
        assert needle in c or needle in copy, needle
    assert "AppServices.Qa" in c
    app_services = "\n".join((REPO / "app" / "windows" / "src" / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "QaService" in app_services and "_next.Qa = new QaService(_client, home);" in app_services
    mw = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    mwc = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert 'x:Name="QaNav"' in mw and "QaPage" in mwc
    assert "QaNav" in mwc or "OnQa" in mwc

# ------------------------------------------------------------------ S5: validation matrix


def test_s5_matrix_rule_duplicates_empty_limits_and_confirm(core, tmp_path) -> None:
    root = tmp_path / "root"; root.mkdir()
    pts = [_mk_point(core, root, t, s) for t, s in BASE_POINTS]
    g = _mk_graph(core, root, pts); gid = g["graph_id"]
    b_pts = _tree(root / "point-units")
    # 无 confirm → NF-QA-009 且零写入（无 qa-rules/qa-sets/qa-set-history）
    env = _err(core, "qa-generate", {"root": str(root), "graph_id": gid}, "NF-QA-009")
    assert env["exit"] == 3 and not (root / "qa-sets").exists() and not (root / "qa-set-history").exists()
    _err(core, "qa-rule-save", {"root": str(root), "rule": _rule()}, "NF-QA-009")
    assert not (root / "qa-rules").exists()
    # 无 point 源（只有 computed_number）→ NF-QA-006
    num = _mk_number(core, root)
    gn = _ok(core, "projection-create", {"root": str(root), "graph": {"title": "只有数字", "delivery_form_ids": ["longform"],
          "sources": [{"id": "src_num", "kind": "computed_number", "ref": num}],
          "placements": [{"id": "pl_num", "form": "longform", "unit_id": "body", "path": "body.p[0]", "source_id": "src_num"}]}, "confirm": True, "at": AT, "by": "tester"})
    _err(core, "qa-generate", {"root": str(root), "graph_id": gn["graph_id"], "confirm": True}, "NF-QA-006")
    assert not (root / "qa-sets").exists()
    # 有 point + 数值源（混合）：只从 point 生成；数值源在 map 里明确 count=0 / excluded_kind
    gm = _mk_graph(core, root, pts[:2], title="混合源", extra_sources=[{"id": "src_num", "kind": "computed_number", "ref": num}])
    opm = _ok(core, "qa-generate", {"root": str(root), "graph_id": gm["graph_id"], "confirm": True, "at": AT, "by": "tester"})
    sm = opm["set"]
    assert len(sm["items"]) == 2 and all(it["source_refs"][0]["kind"] == "point_unit" for it in sm["items"])
    mm = _ok(core, "qa-source-map", {"root": str(root), "id": opm["set_id"]})
    _jsonschema("nf-qa-source-map", mm)
    numrow = next(b for b in mm["by_source"] if b["source_id"] == "src_num")
    assert numrow["count"] == 0 and numrow["items"] == [] and numrow["state"] == "excluded_kind", "零项 source 必须明确列出（count=0）"
    assert mm["source_count"] == 3 and mm["link_count"] == 2 and mm["state"] == "fresh"
    # 重复 point（两个 source 指同一 point）→ NF-QA-008
    gdup = _ok(core, "projection-create", {"root": str(root), "graph": {"title": "重复点", "delivery_form_ids": ["longform"],
          "sources": [{"id": "src_a", "kind": "point_unit", "ref": pts[0]["id"]}, {"id": "src_b", "kind": "point_unit", "ref": pts[0]["id"]}],
          "placements": [{"id": "pl_a", "form": "longform", "unit_id": "body", "path": "body.p[0]", "source_id": "src_a"},
                         {"id": "pl_b", "form": "longform", "unit_id": "body", "path": "body.p[1]", "source_id": "src_b"}]}, "confirm": True, "at": AT, "by": "tester"})
    _err(core, "qa-generate", {"root": str(root), "graph_id": gdup["graph_id"], "confirm": True}, "NF-QA-008")
    # 超 max_items：自定义 rule max_items=2 + 3 个 point → NF-QA-007
    r2 = _rule("qa_max2", "上限 2", one_per_source=True, max_items=2)
    _ok(core, "qa-rule-save", {"root": str(root), "rule": r2, "confirm": True, "at": AT, "by": "tester"})
    _err(core, "qa-generate", {"root": str(root), "graph_id": gid, "rule_id": "qa_max2", "confirm": True}, "NF-QA-007")
    # 坏 rule：schema / 内置不可覆盖 / 同 id 异内容 / 不存在 / 坏 graph
    bad_rule = _rule("bad_rule_x", "坏", one_per_source=True); bad_rule.pop("question")
    _err(core, "qa-rule-save", {"root": str(root), "rule": bad_rule, "confirm": True}, "NF-QA-002")
    builtin = _ok(core, "qa-rule-show", {"id": BUILTIN_RULE_ID, "root": str(root)})["rule"]
    _err(core, "qa-rule-save", {"root": str(root), "rule": builtin, "confirm": True}, "NF-QA-013")
    alt = _rule("qa_max2", "换了标题", one_per_source=True, max_items=2)
    _err(core, "qa-rule-save", {"root": str(root), "rule": alt, "confirm": True}, "NF-QA-009")
    _err(core, "qa-generate", {"root": str(root), "graph_id": gid, "rule_id": "no_such_rule", "confirm": True}, "NF-QA-013")
    _err(core, "qa-generate", {"root": str(root), "graph_id": "proj_ffffffffffffffff", "confirm": True}, "NF-QA-003")
    _err(core, "qa-generate", {"root": str(root), "graph_id": "../escape", "confirm": True}, "NF-QA-003")
    # 合法 generate
    op = _ok(core, "qa-generate", {"root": str(root), "graph_id": gid, "confirm": True, "at": AT, "by": "tester"})
    sid = op["set_id"]; digest = op["set_digest"]; sp = root / "qa-sets" / (sid + ".json")
    set_before = sp.read_bytes()
    _jsonschema("nf-qa-operation", op)
    i0, i1, i2 = [it["id"] for it in op["set"]["items"]]
    # 所有写 op 无 confirm → NF-QA-009 零写入
    for name, extra in (("qa-confirm", {"item_id": i0}), ("qa-edit", {"item_id": i0, "answer": "x"}),
                        ("qa-delete", {"item_id": i0}), ("qa-reproject", {})):
        req = {"root": str(root), "id": sid}; req.update(extra)
        e = _err(core, name, req, "NF-QA-009")
        assert e["exit"] == 3 and sp.read_bytes() == set_before, name + " 无 confirm 零写入"
    # 非法 item_id → NF-QA-012（三类写 op）
    _err(core, "qa-confirm", {"root": str(root), "id": sid, "item_id": "qa_0000000000000000", "confirm": True}, "NF-QA-012")
    _err(core, "qa-edit", {"root": str(root), "id": sid, "item_id": "qa_0000000000000000", "answer": "x", "confirm": True}, "NF-QA-012")
    _err(core, "qa-delete", {"root": str(root), "id": sid, "item_id": "qa_0000000000000000", "confirm": True}, "NF-QA-012")
    # 非法/不存在 set / 历史 digest
    _err(core, "qa-show", {"root": str(root), "id": "../escape"}, "NF-QA-005")
    _err(core, "qa-show", {"root": str(root), "id": "qaset_ffffffffffffffff"}, "NF-QA-005")
    _err(core, "qa-show", {"root": str(root), "id": sid, "digest": "zz"}, "NF-QA-014")
    _err(core, "qa-show", {"root": str(root), "id": sid, "digest": "0" * 64}, "NF-QA-014")
    _err(core, "qa-source-map", {"root": str(root), "id": "qaset_ffffffffffffffff"}, "NF-QA-005")
    # expect_set_digest 不符 → NF-QA-009 零写入（confirm/edit/delete/reproject）
    _err(core, "qa-confirm", {"root": str(root), "id": sid, "item_id": i0, "confirm": True, "expect_set_digest": "0" * 64}, "NF-QA-009")
    _err(core, "qa-edit", {"root": str(root), "id": sid, "item_id": i0, "answer": "x", "confirm": True, "expect_set_digest": "0" * 64}, "NF-QA-009")
    _err(core, "qa-delete", {"root": str(root), "id": sid, "item_id": i0, "confirm": True, "expect_set_digest": "0" * 64}, "NF-QA-009")
    _err(core, "qa-reproject", {"root": str(root), "id": sid, "confirm": True, "expect_set_digest": "0" * 64}, "NF-QA-009")
    assert sp.read_bytes() == set_before
    # edit 非法矩阵：空/纯空白/超长/只有 note/类型错 → NF-QA-010 零写入
    for bad in ({"question": ""}, {"question": "   "}, {"answer": ""}, {"answer": "  "}, {"question": "x" * 501},
                {"answer": "x" * 8001}, {"note": "只有 note"}, {"question": 123}, {"answer": ["a"]}):
        req = {"root": str(root), "id": sid, "item_id": i0, "confirm": True}; req.update(bad)
        _err(core, "qa-edit", req, "NF-QA-010")
    assert sp.read_bytes() == set_before
    # 乐观并发：正确 expect 可写；旧 expect 再失败
    cf = _ok(core, "qa-confirm", {"root": str(root), "id": sid, "item_id": i0, "confirm": True, "expect_set_digest": digest, "at": AT2})
    _err(core, "qa-edit", {"root": str(root), "id": sid, "item_id": i0, "answer": "y", "confirm": True, "expect_set_digest": digest}, "NF-QA-009")
    assert _show(core, {"root": root, "sid": sid})["set_digest"] == cf["set_digest"]
    # 篡改 set 文件（改 answer 不改 digest）→ qa-show/qa-reproject 报 NF-QA-015 且字节不动
    tampered = json.loads(set_before.decode("utf-8")); tampered["items"][2]["answer"] = "手改文本"
    _write(sp, tampered); tb = sp.read_bytes()
    _err(core, "qa-show", {"root": str(root), "id": sid}, "NF-QA-015")
    _err(core, "qa-reproject", {"root": str(root), "id": sid, "confirm": True}, "NF-QA-015")
    assert sp.read_bytes() == tb
    _write(sp, cf["set"])
    assert _show(core, {"root": root, "sid": sid})["state"] == "fresh"
    # 写 QA 不改 point 本体（来源/原文是唯一真相）
    assert _tree(root / "point-units") == b_pts, "写 qa set 不改 point 本体"


# ------------------------------------------------------------------ S5: bad source atomic zero write / frozen source


def test_s5_bad_source_reproject_atomic_zero_write(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    sid = ctx["sid"]
    pid = ctx["pts"][1]["id"]
    pt_file = root / "point-units" / pid / "v1.json"
    good_pt = pt_file.read_bytes()
    set_before = _set_file(ctx).read_bytes()
    hist_dir = root / "qa-set-history" / sid
    # 篡改 point 本体（改 statement 不改 digest）→ 坏 source
    bad = json.loads(good_pt.decode("utf-8")); bad["statement"] = "被篡改的事实"
    _write(pt_file, bad)
    bad_pt_bytes = pt_file.read_bytes()
    sh = _show(core, ctx)
    assert sh["state"] == "invalid" and any(i["code"] == "NF-QA-003" and i["fix"] for i in sh["issues"]), "坏 source 不许假 fresh"
    assert any(i["path"].startswith("$.items[1].source_refs[0]") for i in sh["issues"])
    assert sh["effective_status_counts"]["confirmed"] == 0
    env = _err(core, "qa-reproject", {"root": str(root), "id": sid, "confirm": True, "at": AT2}, "NF-QA-011")
    assert env["error"].get("path") and env["error"].get("fix")
    assert _set_file(ctx).read_bytes() == set_before, "reproject 失败零写入"
    assert pt_file.read_bytes() == bad_pt_bytes, "reproject 不得静默改 source"
    assert not (hist_dir.exists() and list(hist_dir.glob("*.json"))), "失败不写 history 快照"
    assert not (hist_dir / ".lock").exists(), "失败后写锁释放"
    # 坏来源未修复期间：confirm 被拒（不能 confirmed）；generate 新 set 也 NF-QA-003 且零新 set
    _err(core, "qa-confirm", {"root": str(root), "id": sid, "item_id": ctx["set"]["items"][0]["id"], "confirm": True}, "NF-QA-018")
    before_sets = sorted(p.name for p in (root / "qa-sets").glob("*.json"))
    _err(core, "qa-generate", {"root": str(root), "graph_id": ctx["gid"], "confirm": True}, "NF-QA-003")
    assert sorted(p.name for p in (root / "qa-sets").glob("*.json")) == before_sets
    # 恢复 → fresh；删 point 版本文件 → 坏 source，reproject 仍零写入；恢复
    pt_file.write_bytes(good_pt)
    assert _show(core, ctx)["state"] == "fresh"
    pt_file.unlink()
    sh2 = _show(core, ctx)
    assert sh2["state"] == "invalid" and any(i["code"] == "NF-QA-003" for i in sh2["issues"])
    _err(core, "qa-reproject", {"root": str(root), "id": sid, "confirm": True}, "NF-QA-011")
    assert _set_file(ctx).read_bytes() == set_before
    pt_file.write_bytes(good_pt)
    assert _show(core, ctx)["state"] == "fresh"
    # 自定义 rule 文件被改而不改 digest → show invalid（NF-QA-015），reproject NF-QA-011 零写入
    r = _rule("qa_two_per_point", "自定义", one_per_source=False, variants=[VARIANT_Q], max_items=8)
    _ok(core, "qa-rule-save", {"root": str(root), "rule": r, "confirm": True, "at": AT, "by": "tester"})
    op2 = _ok(core, "qa-generate", {"root": str(root), "graph_id": ctx["gid"], "rule_id": "qa_two_per_point", "confirm": True, "at": AT, "by": "tester"})
    rf = root / "qa-rules" / "qa_two_per_point.json"
    good_rule = rf.read_bytes()
    rbad = json.loads(good_rule.decode("utf-8")); rbad["title"] = "被手改的标题"
    _write(rf, rbad)
    sh3 = _ok(core, "qa-show", {"root": str(root), "id": op2["set_id"]})
    assert sh3["state"] == "invalid" and any(i["code"] == "NF-QA-015" for i in sh3["issues"])
    d2 = root / "qa-sets" / (op2["set_id"] + ".json")
    b2 = d2.read_bytes()
    _err(core, "qa-reproject", {"root": str(root), "id": op2["set_id"], "confirm": True}, "NF-QA-011")
    assert d2.read_bytes() == b2
    rf.write_bytes(good_rule)
    assert _show(core, {"root": root, "sid": op2["set_id"]})["state"] == "fresh"


def test_s5_tampered_form_check_and_domain_conflict(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    # 表单报告 check_digest 被改（重签 set_digest 绕过摘要）→ qa-validate 以 V6-29 qa 形态重算发现
    d = copy.deepcopy(ctx["set"]); d["form_check"]["check_digest"] = "0" * 64
    v = _ok(core, "qa-validate", {"set": _resign_set(d), "root": str(root)})
    assert v["valid"] is False and any(i["code"] == "NF-QA-015" and i["path"] == "$.form_check.check_digest" for i in v["issues"])
    # form_check.passed=false 且 ready=true → 不得标 ready
    d = copy.deepcopy(ctx["set"]); d["form_check"]["passed"] = False
    v = _ok(core, "qa-validate", {"set": _resign_set(d), "root": str(root)})
    assert v["valid"] is False and any(i["code"] == "NF-QA-004" and "form" in i["path"] for i in v["issues"])
    # 域包试图覆盖内置 qa 形态 → 冲突 → qa-generate NF-QA-004（fail-closed，不生成）；已有 set 不得 fresh
    fdir = root / "domain_packs" / "installed" / "evil_pack" / "forms"
    fdir.mkdir(parents=True)
    form = json.loads((REPO / "app" / "fixtures" / "delivery-forms" / "qa.json").read_text(encoding="utf-8"))
    form["title"] = "被劫持问答"
    _write(fdir / "qa.json", form)
    try:
        _err(core, "qa-generate", {"root": str(root), "graph_id": ctx["gid"], "confirm": True}, "NF-QA-004")
        sh = _show(core, ctx)
        assert sh["state"] == "invalid", "qa 形态冲突时旧 set 不得报 fresh"
        assert any(i["code"] in ("NF-QA-004", "NF-QA-015") for i in sh["issues"])
    finally:
        shutil.rmtree(root / "domain_packs")
    assert _show(core, ctx)["state"] == "fresh"


# ------------------------------------------------------------------ S5: concurrent writers serialized by lock


def test_s5_concurrent_writers_serialized_by_lock(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    sid = ctx["sid"]
    i0 = ctx["set"]["items"][0]["id"]
    old_digest = _show(core, ctx)["set_digest"]

    def confirm(tag: str):
        return _call(core, "qa-confirm", {"root": str(root), "id": sid, "item_id": i0, "confirm": True, "expect_set_digest": old_digest, "at": AT2, "by": tag, "note": tag})

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(confirm, "A"), ex.submit(confirm, "B")]
        results = [f.result() for f in futs]
    exits = sorted(r["exit"] for r in results)
    assert exits == [0, 3], results
    loser = [r for r in results if r["exit"] != 0][0]
    assert loser["error"]["code"] == "NF-QA-009"
    winners = [r for r in results if r["exit"] == 0]
    sh = _show(core, ctx)
    assert len(winners) == 1 and sh["set_digest"] == winners[0]["result"]["set_digest"]
    it = sh["set"]["items"][0]
    assert it["status"] == "confirmed" and it["history"][-1]["by"] in ("A", "B")
    assert not list((root / "qa-set-history" / sid).glob(".lock"))
    assert _ok(core, "qa-history", {"root": str(root), "id": sid})["count"] == 1
    # 串行化：两条并发 edit（不同 item，无 expect）都成功，最终 set 同时含两条编辑
    i1 = sh["set"]["items"][1]["id"]; i2 = sh["set"]["items"][2]["id"]

    def edit(item: str, tag: str):
        return _call(core, "qa-edit", {"root": str(root), "id": sid, "item_id": item, "answer": "并发改写 " + tag, "confirm": True, "at": AT3, "by": tag})

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(edit, i1, "C"), ex.submit(edit, i2, "D")]
        results = [f.result() for f in futs]
    assert sorted(r["exit"] for r in results) == [0, 0], results
    final = _show(core, ctx)["set"]
    by = {x["id"]: x for x in final["items"]}
    assert by[i1]["answer"] == "并发改写 C" and by[i2]["answer"] == "并发改写 D"
    assert by[i1]["status"] == "needs_review" and by[i2]["status"] == "needs_review"
    assert not list((root / "qa-set-history" / sid).glob(".lock"))


# ------------------------------------------------------------------ S5: perf budgets


def test_s5_perf_100_points_and_1000_item_map(core, tmp_path) -> None:
    root = tmp_path / "root"; root.mkdir()
    src = root / "src.md"; src.write_text("性能用例证据。\n", encoding="utf-8")
    dg = hashlib.sha256(src.read_bytes()).hexdigest()
    pts = []
    for i in range(200):
        r = _ok(core, "point-create", {"root": str(root), "title": "P%03d" % i, "statement": "第 %03d 条可投影要点，用于性能预算。" % i,
                                        "source": {"input_refs": [{"kind": "file", "id": "src.md", "digest": dg, "locator": "src.md"}]},
                                        "confirm": True, "at": AT, "by": "tester"})
        pts.append(r["point"]["id"])
    # 100 source → 100 candidates（默认 rule qa_one_per_point，max_items=100）
    draft100 = {"title": "100 条问答性能", "delivery_form_ids": ["longform", "qa"],
                "sources": [{"id": "src_%03d" % i, "kind": "point_unit", "ref": pid} for i, pid in enumerate(pts[:100])],
                "placements": [{"id": "pl_%03d" % i, "form": "longform", "unit_id": "body", "path": "body.paragraph[%d]" % i, "source_id": "src_%03d" % i} for i in range(100)]}
    g100 = _ok(core, "projection-create", {"root": str(root), "graph": draft100, "confirm": True, "at": AT, "by": "tester"})
    op100 = _ok(core, "qa-generate", {"root": str(root), "graph_id": g100["graph_id"], "confirm": True, "at": AT, "by": "tester"})
    assert len(op100["set"]["items"]) == 100 and op100["set"]["ready"] is True
    def _generate_round():
        inner = []
        for _ in range(20):
            t0 = time.perf_counter()
            env = _call(core, "qa-generate", {"root": str(root), "graph_id": g100["graph_id"], "confirm": True, "at": AT, "by": "tester"})
            inner.append(time.perf_counter() - t0)
            assert env["exit"] == 0 and env["result"]["already"] is True and env["result"]["set_digest"] == op100["set_digest"]
        return inner

    generate = perf_gate.measure(_generate_round, [
        {"id": "v6_32.qa_generate.p95", "budget_ms": 120.0, "metric": "p95"},
    ], unit="s")[0]
    # 200 source × 5 模板 = 1000 items（max_items=1000）
    rule = {"schema": "nf-qa-rule/1", "id": "qa_perf5", "title": "性能 5 模板", "version": "1.0.0", "target_form": "qa", "source_kind": "point_unit",
            "one_per_source": False, "question": {"template": "问A「{title}」？", "from": "point.title", "variants": ["问B「{title}」？", "问C「{title}」？", "问D「{title}」？", "问E「{title}」？"]},
            "answer": {"from": "point.statement"}, "status": "candidate", "max_items": 1000}
    rule["rule_digest"] = _sha(rule)
    _ok(core, "qa-rule-save", {"root": str(root), "rule": rule, "confirm": True, "at": AT, "by": "tester"})
    draft1000 = {"title": "1000 条问答性能", "delivery_form_ids": ["longform", "qa"],
                 "sources": [{"id": "src_%03d" % i, "kind": "point_unit", "ref": pid} for i, pid in enumerate(pts)],
                 "placements": [{"id": "pl_%03d" % i, "form": "longform", "unit_id": "body", "path": "body.paragraph[%d]" % i, "source_id": "src_%03d" % i} for i in range(200)]}
    g1000 = _ok(core, "projection-create", {"root": str(root), "graph": draft1000, "confirm": True, "at": AT, "by": "tester"})
    op1000 = _ok(core, "qa-generate", {"root": str(root), "graph_id": g1000["graph_id"], "rule_id": "qa_perf5", "confirm": True, "at": AT, "by": "tester"})
    assert len(op1000["set"]["items"]) == 1000 and op1000["set"]["ready"] is True
    sid = op1000["set_id"]
    def _map_round():
        inner = []
        for _ in range(10):
            t0 = time.perf_counter()
            env = _call(core, "qa-source-map", {"root": str(root), "id": sid})
            inner.append(time.perf_counter() - t0)
            assert env["exit"] == 0 and env["result"]["item_count"] == 1000 and env["result"]["link_count"] == 1000 and env["result"]["source_count"] == 200
        return inner

    source_map = perf_gate.measure(_map_round, [
        {"id": "v6_32.qa_source_map.p95", "budget_ms": 1500.0, "metric": "p95"},
    ], unit="s")[0]
    # digest 复算 ≤50ms（Python canonical：set_digest 去掉 set_digest/created_at/updated_at/by）
    strip = copy.deepcopy(op1000["set"])
    for k in ("set_digest", "created_at", "updated_at", "by"):
        strip.pop(k)
    def _digest_round():
        inner = []
        digest = None
        for _ in range(5):
            t0 = time.perf_counter(); digest = _sha(strip); inner.append(time.perf_counter() - t0)
        assert digest == op1000["set_digest"]
        return inner

    digest = perf_gate.measure(_digest_round, [
        {"id": "v6_32.digest_recompute.min", "budget_ms": 50.0, "metric": "min"},
    ], unit="s")[0]
    # 改 1 个 point → outdated；reproject 只改该 source 的 5 条（source-major：每 source 5 模板），其余 995 unchanged
    pe = _ok(core, "point-edit", {"root": str(root), "id": pts[5], "if_match_digest": op1000["set"]["items"][25]["source_refs"][0]["digest"], "statement": "性能用例改版后的事实。", "confirm": True, "at": AT2, "by": "tester"})
    sh = _ok(core, "qa-show", {"root": str(root), "id": sid})
    assert sh["state"] == "outdated" and sh["pending_summary"]["changed"] == 5 and sh["pending_summary"]["unchanged"] == 995
    rp = _ok(core, "qa-reproject", {"root": str(root), "id": sid, "confirm": True, "at": AT3, "by": "tester"})
    assert len(rp["changed"]) == 5 and rp["untouched"] == 995 and rp["added"] == [] and rp["removed"] == []
    assert all(c["after"]["source_refs"][0]["digest"] == pe["point"]["point_digest"] for c in rp["changed"])
    assert _ok(core, "qa-show", {"root": str(root), "id": sid})["state"] == "fresh"
    perf_gate.enforce([generate, source_map, digest])



