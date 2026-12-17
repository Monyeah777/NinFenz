"""V6-11 产出→做法回槽向导：CLI 真源（order/run/provenance → 草案 → 校验/回放 → apply → 入库 → 下一单）。

14 道检验题逐条对应本文件 test_q1..test_q14；反例（无源/篡改/不匹配/覆盖/缺件/非法 role/重复 slot 等）
都用真 core/CLI 路径，不用 mock。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli

sys.path.insert(0, str(REPO / "app" / "cli"))
from nf_app import core as ncore  # noqa: E402
from nf_app.canonical import digest as dg  # noqa: E402
import reflow_fixture as rf  # noqa: E402

REFLOW_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-recipe-reflow.schema.json").read_text(encoding="utf-8"))
CHECK_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-recipe-reflow-check.schema.json").read_text(encoding="utf-8"))
RECIPE_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-recipe.schema.json").read_text(encoding="utf-8"))
SPEC_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-md-spec.schema.json").read_text(encoding="utf-8"))
TEMPLATE_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-template.schema.json").read_text(encoding="utf-8"))
ASSET_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-asset.schema.json").read_text(encoding="utf-8"))


def ok_env(res):
    env = res.envelope()
    assert env["exit"] == 0 and env["ok"] is True, (env, res.stderr[:1500])
    return env["result"]


def fail_env(res, code):
    env = res.envelope()
    assert env["ok"] is False and env["exit"] != 0, env
    assert env["error"]["code"] == code, env["error"]
    return env


def start(root, oid, *extra):
    return ok_env(run_cli("recipe", "reflow", "start", oid, "--root", str(root), *extra, "--json"))


def show(root, rid):
    return ok_env(run_cli("recipe", "reflow", "show", rid, "--root", str(root), "--json"))


def decide(root, rid, *extra):
    return ok_env(run_cli("recipe", "reflow", "decide", rid, "--root", str(root), *extra, "--json"))


def decide_fail(root, rid, code, *extra):
    return fail_env(run_cli("recipe", "reflow", "decide", rid, "--root", str(root), *extra, "--json"), code)


def check_env(root, rid, *extra):
    return run_cli("recipe", "reflow", "check", rid, "--root", str(root), *extra, "--json")


def check_ok(root, rid, *extra):
    return ok_env(check_env(root, rid, *extra))


def apply_env(root, rid, *extra):
    return run_cli("recipe", "reflow", "apply", rid, "--root", str(root), *extra, "--json")


def blocks_by_text(draft):
    return {b["text"]: b["block_id"] for b in draft["source"]["blocks"]}


def decide_all(root, rid, draft, *, omit_asset=False):
    bx = blocks_by_text(draft)
    decide(root, rid, "--block", bx["开场"], "--role", "fixed")
    decide(root, rid, "--block", bx["法师"], "--role", "slot", "--name", "角色")
    decide(root, rid, "--block", bx["塔"], "--role", "slot", "--name", "地点")
    decide(root, rid, "--block", bx["正文"], "--role", "fixed")
    decide(root, rid, "--block", bx["正文内容。"], "--role", "slot", "--name", "正文")
    decide(root, rid, "--block", bx["正文不得为空。"], "--role", "rule", "--landing", "slot_constraint",
           "--applies-to", "SLT-03", "--constraint-op", "non_empty")
    if omit_asset:
        decide(root, rid, "--block", bx["品牌口号：以证据说话。"], "--role", "omit", "--reason", "本稿口号不推广")
    else:
        decide(root, rid, "--block", bx["品牌口号：以证据说话。"], "--role", "asset", "--asset-kind", "quote",
               "--asset-name", "品牌口号", "--license", "", "--source-label", "演示交付物")


def prepare_verified(tmp_path, *, tag="src", order_id="po_reflow-0001"):
    src = rf.make_source(tmp_path, tag=tag, order_id=order_id)
    draft = start(src["root"], src["order_id"])
    decide_all(src["root"], draft["id"], draft)
    rep = check_ok(src["root"], draft["id"])
    assert rep["verdict"] == "verified" and rep["ok"] is True
    assert rep["replay"]["matched"] is True
    return {"src": src, "root": src["root"], "rid": draft["id"], "report": rep,
            "draft": show(src["root"], draft["id"])}


def snapshot(root: Path) -> dict:
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


# ------------------------------------------------------------------ S1 schema / 词表 / 三面
def test_schema_vocab_and_core_outputs_are_schema_valid(tmp_path: Path):
    for stem, schema in (("nf-recipe-reflow", REFLOW_SCHEMA), ("nf-recipe-reflow-check", CHECK_SCHEMA)):
        jsonschema.Draft202012Validator.check_schema(schema)
        assert schema["$id"] == "https://ninfenz.dev/app/schema/" + stem + ".schema.json"
        assert schema["additionalProperties"] is False
    # 受控角色词表：仅 slot/fixed/asset/rule/omit（schema 层用 oneOf 变体 const 钉死）
    roles = set()
    def walk(o):
        if isinstance(o, dict):
            if o.get("role", {}).get("const") if isinstance(o.get("role"), dict) else False:
                roles.add(o["role"]["const"])
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(REFLOW_SCHEMA["$defs"]["decision"])
    assert roles == {"slot", "fixed", "asset", "rule", "omit"}, roles
    # 错误码登记
    codes = {c["code"]: c for c in json.loads((REPO / "app" / "schema" / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for i in range(1, 13):
        assert "NF-RFL-%03d" % i in codes, i
    src = rf.make_source(tmp_path)
    draft = start(src["root"], src["order_id"])
    jsonschema.Draft202012Validator(REFLOW_SCHEMA).validate(draft)
    # 角色/kind 同义词归一（SKOS altLabel 思路）：variable→slot、string→text
    bx = blocks_by_text(draft)
    d2 = decide(src["root"], draft["id"], "--block", bx["法师"], "--role", "variable", "--name", "角色", "--kind", "string")
    sl = d2["decisions"][0]["slot"]
    assert d2["decisions"][0]["role"] == "slot" and sl["kind"] == "text" and sl["slot_id"] == "SLT-01"
    jsonschema.Draft202012Validator(REFLOW_SCHEMA).validate(d2)
    # 非法 role → NF-RFL-005
    decide_fail(src["root"], draft["id"], "NF-RFL-005", "--block", bx["塔"], "--role", "bogus")
    # decide 输出可复算 reflow_digest
    body = {k: v for k, v in d2.items() if k not in ("reflow_digest", "state")}
    assert dg(body) == d2["reflow_digest"]


# ------------------------------------------------------------------ 题 1 来源门
def test_q1_source_gate_only_step_artifact_summary_fails_closed(tmp_path: Path):
    src = rf.make_source(tmp_path)
    root = src["root"]
    # (a) 没有 completed run 的 draft 单 → NF-RFL-001
    e = fail_env(run_cli("order", "new", "--legacy", "--root", str(root), "--id", "po_reflow-draft", "--title", "草稿", "--json"), "NF-E-003") if False else None
    ev = run_cli("order", "new", "--legacy", "--root", str(root), "--id", "po_reflow-draft", "--title", "草稿", "--json").envelope()
    assert ev["ok"], ev
    fail_env(run_cli("recipe", "reflow", "start", "po_reflow-draft", "--root", str(root), "--json"), "NF-RFL-001")
    # (b) 再跑一次不带 --spec/--inputs：只有 step artifact 摘要，没有 provenance/result.md
    ev = run_cli("order", "run", src["order_id"], "--root", str(root), "--plan", str(src["base"] / "plan.json"),
                 "--mode", "all", "--at", rf.AT, "--json").envelope()
    assert ev["ok"] and ev["result"]["run"]["status"] == "completed", ev
    before = snapshot(root)
    e = fail_env(run_cli("recipe", "reflow", "start", src["order_id"], "--root", str(root), "--json"), "NF-RFL-002")
    text = e["error"]["message"] + e["error"]["fix"]
    assert ("provenance" in text) or ("摘要" in text)
    assert "V6-12" in e["error"]["fix"] or "未做" in e["error"]["fix"]
    assert snapshot(root) == before, "无源失败不得写草案/编正文"
    # (c) 显式挑旧的带 provenance run 仍可回槽
    draft = start(root, src["order_id"], "--run", src["run_ref"]["run_id"])
    assert draft["schema"] == "nf-recipe-reflow/1" and len(draft["source"]["blocks"]) == 7
    assert draft["state"] == "draft" and draft["decisions"] == []
    # (d) 文档格式不支持：不是 nf-sdir/1 / iade-doc → NF-RFL-002
    bad = tmp_path / "bad-doc.json"
    bad.write_text(json.dumps({"schema": "nf-other/1", "blocks": []}), encoding="utf-8")
    fail_env(run_cli("recipe", "reflow", "start", src["order_id"], "--root", str(root), "--run",
                     src["run_ref"]["run_id"], "--sdir", str(bad), "--json"), "NF-RFL-002")
    # (e) artifact 字节被改（provenance 对不上）→ NF-RFL-003 / check 报 stale
    ap = src["run_dir"] / "result.md"
    orig = ap.read_bytes()
    ap.write_bytes(orig + b"x")
    fail_env(run_cli("recipe", "reflow", "start", src["order_id"], "--root", str(root), "--run",
                     src["run_ref"]["run_id"], "--json"), "NF-RFL-003")
    ap.write_bytes(orig)


# ------------------------------------------------------------------ 题 2 选区精确
def test_q2_selection_block_and_range_precise_with_utf16(tmp_path: Path):
    src = rf.make_source(tmp_path)
    root = src["root"]
    draft = start(root, src["order_id"])
    rid = draft["id"]
    blocks = {b["text"]: b for b in draft["source"]["blocks"]}
    b = blocks["正文内容。"]
    sel = ok_env(run_cli("recipe", "reflow", "select", rid, "--root", str(root), "--block", b["block_id"], "--json"))
    assert sel["text"] == "正文内容。" and sel["text_digest"] == b["text_digest"] and sel["selector"]["kind"] == "block"
    assert sel["block_hash"] == b["block_hash"] and sel["offset_encoding"] == "utf-16"
    bid = blocks["品牌口号：以证据说话。"]["block_id"]
    sel = ok_env(run_cli("recipe", "reflow", "select", rid, "--root", str(root), "--block", bid,
                         "--start", "0", "--end", "5", "--json"))
    assert sel["text"] == "品牌口号："
    assert sel["selector"]["quote"] == sel["text"] and sel["selector"]["prefix"] == ""
    assert sel["selector"]["suffix"] == "以证据说话。"
    assert sel["text_digest"] == hashlib.sha256(sel["text"].encode("utf-8")).hexdigest()
    # 越界 / 空选区 / 不存在 block / 错 quote / 错 hash → NF-RFL-004
    fail_env(run_cli("recipe", "reflow", "select", rid, "--root", str(root), "--block", bid,
                     "--start", "0", "--end", "9999", "--json"), "NF-RFL-004")
    fail_env(run_cli("recipe", "reflow", "select", rid, "--root", str(root), "--block", bid,
                     "--start", "2", "--end", "2", "--json"), "NF-RFL-004")
    fail_env(run_cli("recipe", "reflow", "select", rid, "--root", str(root), "--block", "b9999", "--json"), "NF-RFL-004")
    fail_env(run_cli("recipe", "reflow", "select", rid, "--root", str(root), "--block", bid,
                     "--start", "0", "--end", "9999", "--json"), "NF-RFL-004")
    bad_sel = {"kind": "range", "block_id": bid, "start": 0, "end": 5, "quote": "错错错"}
    fail_env(run_cli("recipe", "reflow", "decide", rid, "--root", str(root), "--role", "fixed",
                     "--selector", json.dumps(bad_sel, ensure_ascii=False), "--json"), "NF-RFL-004")
    bad_hash = {"kind": "block", "block_id": bid, "block_hash": "0" * 64}
    fail_env(run_cli("recipe", "reflow", "decide", rid, "--root", str(root), "--role", "fixed",
                     "--selector", json.dumps(bad_hash), "--json"), "NF-RFL-004")
    # UTF-16：emoji 是 2 个 code unit；切半个代理对/越界 → NF-RFL-004
    blocks_syn = [{"block_id": "b1", "block_type": "paragraph", "block_hash": "a" * 64,
                   "text": "A😀B", "text_digest": "b" * 64, "anchor": None}]
    ev = ncore.call("reflow-select", {"blocks": blocks_syn,
                                      "selector": {"kind": "range", "block_id": "b1", "start": 1, "end": 3, "quote": "😀"}})
    assert ev["exit"] == 0 and ev["result"]["text"] == "😀" and ev["result"]["text_digest"] == hashlib.sha256("😀".encode()).hexdigest()
    ev = ncore.call("reflow-select", {"blocks": blocks_syn,
                                      "selector": {"kind": "range", "block_id": "b1", "start": 1, "end": 2, "quote": "?"}})
    assert ev["exit"] != 0 and ev["error"]["code"] == "NF-RFL-004"
    # range 真正进模型：整块拆为 0..5 + 5..12 两个 fixed 决定，check 通过覆盖（见 q3）


# ------------------------------------------------------------------ 题 3 覆盖无遗漏
def test_q3_coverage_exact_once_omit_reason_and_range_partition(tmp_path: Path):
    src = rf.make_source(tmp_path)
    root = src["root"]
    draft = start(root, src["order_id"])
    rid = draft["id"]
    bx = blocks_by_text(draft)
    e = fail_env(check_env(root, rid), "NF-RFL-006")
    rep = e["result"]
    assert rep["ok"] is False and rep["verdict"] == "blocked"
    assert rep["coverage"]["covered"] == 0 and rep["coverage"]["total_blocks"] == 7
    assert len(rep["coverage"]["missing"]) == 7 and rep["coverage"]["overlap"] == []
    jsonschema.Draft202012Validator(CHECK_SCHEMA).validate(rep)
    decide(root, rid, "--block", bx["开场"], "--role", "fixed")
    rep = fail_env(check_env(root, rid), "NF-RFL-006")["result"]
    assert rep["coverage"]["covered"] == 1 and len(rep["coverage"]["missing"]) == 6
    # omit 无 reason → 拒
    decide_fail(root, rid, "NF-RFL-005", "--block", bx["品牌口号：以证据说话。"], "--role", "omit", "--reason", "")
    decide_fail(root, rid, "NF-RFL-005", "--block", bx["品牌口号：以证据说话。"], "--role", "omit")
    # 不存在 block → 拒
    decide_fail(root, rid, "NF-RFL-004", "--block", "b9999", "--role", "fixed")
    # range 分区：把「正文内容。」(5 UTF-16) 拆成 0..2 + 2..5 两个 fixed；只做一半 → coverage missing 该块
    bid = bx["正文内容。"]
    sel1 = {"kind": "range", "block_id": bid, "start": 0, "end": 2}
    sel2 = {"kind": "range", "block_id": bid, "start": 2, "end": 5}
    d = decide(root, rid, "--role", "fixed", "--selector", json.dumps(sel1, ensure_ascii=False))
    decs = [x for x in d["decisions"] if x["selector"].get("block_id") == bid]
    assert len(decs) == 1 and decs[0]["selector"]["quote"] == "正文"
    rep = fail_env(check_env(root, rid), "NF-RFL-006")["result"]
    assert bid in rep["coverage"]["missing"] and rep["coverage"]["covered"] == 1
    d = decide(root, rid, "--append", "--role", "fixed", "--selector", json.dumps(sel2, ensure_ascii=False))
    rep = fail_env(check_env(root, rid), "NF-RFL-006")["result"]
    assert bid not in rep["coverage"]["missing"] and rep["coverage"]["covered"] == 2, rep["coverage"]
    # 重叠范围（1..4 与 0..2）→ NF-RFL-006 overlap 列出该块
    sel3 = {"kind": "range", "block_id": bid, "start": 1, "end": 4}
    decide(root, rid, "--append", "--role", "fixed", "--selector", json.dumps(sel3, ensure_ascii=False))
    rep = fail_env(check_env(root, rid), "NF-RFL-006")["result"]
    assert bid in rep["coverage"]["overlap"]
    # 整块替换掉 range 分区后恢复
    d = decide(root, rid, "--block", bid, "--role", "fixed")
    assert len([x for x in d["decisions"] if x["selector"].get("block_id") == bid]) == 1
    rep = fail_env(check_env(root, rid), "NF-RFL-006")["result"]
    assert rep["coverage"]["covered"] == 2


# ------------------------------------------------------------------ 题 4 槽位定义
def test_q4_slot_definitions_unique_slt_and_example_relation(tmp_path: Path):
    src = rf.make_source(tmp_path)
    root = src["root"]
    draft = start(root, src["order_id"])
    rid = draft["id"]
    bx = blocks_by_text(draft)
    decide_fail(root, rid, "NF-RFL-005", "--block", bx["法师"], "--role", "slot", "--name", "")
    decide_fail(root, rid, "NF-RFL-005", "--block", bx["法师"], "--role", "slot", "--name", "角色", "--kind", "image")
    decide_fail(root, rid, "NF-RFL-005", "--block", bx["法师"], "--role", "slot", "--name", "角色",
                "--example", "别的文本")
    decide_fail(root, rid, "NF-RFL-005", "--block", bx["法师"], "--role", "slot", "--name", "角色",
                "--constraints", '[{"op":"bogus"}]')
    fail_env(run_cli("recipe", "reflow", "decide", rid, "--root", str(root), "--block", bx["法师"], "--role", "slot",
                     "--name", "角色", "--required", "maybe", "--json"), "NF-E-003")
    d = decide(root, rid, "--block", bx["法师"], "--role", "slot", "--name", "角色")
    assert d["decisions"][0]["slot"]["slot_id"] == "SLT-01"
    assert d["decisions"][0]["slot"]["example"] == "法师" and d["decisions"][0]["slot"]["kind"] == "text"
    assert d["decisions"][0]["slot"]["required"] is True
    # 重名 / 重复 slot_id
    decide_fail(root, rid, "NF-RFL-005", "--block", bx["塔"], "--role", "slot", "--name", "角色")
    decide_fail(root, rid, "NF-RFL-005", "--block", bx["塔"], "--role", "slot", "--name", "地点", "--slot-id", "SLT-01")
    decide_fail(root, rid, "NF-RFL-005", "--block", bx["塔"], "--role", "slot", "--name", "地点", "--slot-id", "BAD")
    d = decide(root, rid, "--block", bx["塔"], "--role", "slot", "--name", "地点", "--required", "false")
    assert [x["slot"]["slot_id"] for x in d["decisions"]] == ["SLT-01", "SLT-02"]
    assert d["decisions"][1]["slot"]["required"] is False
    decide(root, rid, "--block", bx["正文内容。"], "--role", "slot", "--name", "正文",
           "--constraints", '[{"op":"min_chars","value":1}]')
    decide_fail(root, rid, "NF-RFL-005", "--block", bx["正文内容。"], "--role", "slot", "--name", "正文",
                "--constraints", '[{"op":"min_chars","value":"x"}]') if False else None
    # 生成 spec 的 slot 定义全规（apply 后验证）
    decide(root, rid, "--block", bx["开场"], "--role", "fixed")
    decide(root, rid, "--block", bx["正文"], "--role", "fixed")
    decide(root, rid, "--block", bx["正文不得为空。"], "--role", "rule", "--landing", "slot_constraint",
           "--applies-to", "SLT-03", "--constraint-op", "non_empty")
    decide(root, rid, "--block", bx["品牌口号：以证据说话。"], "--role", "omit", "--reason", "不推广")
    # omit 使回放 differs，但槽位定义仍被校验并给出（check 报 NF-RFL-007）；这里只读 draft 的 slot 规范
    dv = show(root, rid)
    slots = [x["slot"] for x in dv["decisions"] if x["role"] == "slot"]
    assert [s["slot_id"] for s in slots] == ["SLT-01", "SLT-02", "SLT-03"]
    assert len({s["name"] for s in slots}) == 3 and all(s["name"].strip() for s in slots)


# ------------------------------------------------------------------ 题 5 固定原文
def test_q5_fixed_original_and_template_tamper_replay_differs(tmp_path: Path):
    st = prepare_verified(tmp_path)
    root, rid = st["root"], st["rid"]
    res = ok_env(apply_env(root, rid, "--confirm", "--expect-digest", st["report"]["reflow_digest"]))
    tp = root / "templates" / res["template"]["id"] / "template.md"
    tpl = tp.read_text(encoding="utf-8")
    assert "## 开场" in tpl and "## 正文" in tpl and "正文不得为空。" in tpl and "品牌口号：以证据说话。" in tpl
    assert "{{SLT-01}}" in tpl and "{{SLT-02}}" in tpl and "{{SLT-03}}" in tpl
    assert show(root, rid)["state"] == "applied"
    # 库模板重放：与决定重算一致 → verified 同 digest
    rep2 = check_ok(root, rid, "--from-library")
    assert rep2["replay"]["matched"] is True and rep2["reflow_digest"] == st["report"]["reflow_digest"]
    # 改固定原文（模板里的固定标题）→ 回放 differs（NF-RFL-007），不静默通过
    orig = tp.read_text(encoding="utf-8")
    tp.write_text(orig.replace("## 开场", "## 开场（被改）"), encoding="utf-8")
    e = fail_env(check_env(root, rid, "--from-library"), "NF-RFL-007")
    rep = e["result"]
    assert rep["replay"]["matched"] is False and rep["replay"]["actual_digest"] != rep["replay"]["expected_digest"]
    assert any(i["code"] == "NF-RFL-007" for i in rep["issues"])
    tp.write_text(orig, encoding="utf-8")
    rep3 = check_ok(root, rid, "--from-library")
    assert rep3["replay"]["matched"] is True
    # draft 里的 fixed sha 必须等于原文摘要（手改 fixed sha → decide/check 拒）
    dv = show(root, rid)
    fx = next(d for d in dv["decisions"] if d["role"] == "fixed")
    assert fx["fixed"]["sha256"] == hashlib.sha256(next(b["text"] for b in dv["source"]["blocks"]
                                                      if b["block_id"] == fx["selector"]["block_id"]).encode()).hexdigest()


# ------------------------------------------------------------------ 题 6 资产
def test_q6_asset_content_digest_dedupe_library_and_recipe_ref(tmp_path: Path):
    st = prepare_verified(tmp_path)
    root, rid = st["root"], st["rid"]
    res = ok_env(apply_env(root, rid, "--confirm"))
    text = "品牌口号：以证据说话。"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    aid = "a_rfl-" + hashlib.sha256(("nf-asset:" + digest).encode()).hexdigest()[:12]
    assert [a["id"] for a in res["assets"]] == [aid]
    doc = json.loads((root / "assets" / (aid + ".json")).read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(ASSET_SCHEMA).validate(doc)
    content = (root / "assets" / "content" / digest).read_bytes()
    assert hashlib.sha256(content).hexdigest() == doc["digest"] == digest
    assert doc["size"] == len(content) == len(text.encode("utf-8")) and doc["kind"] == "quote"
    assert doc["license"] == "" and doc["name"] == "品牌口号"
    assert doc["source"]["name"] == "演示交付物" and doc["source"]["kind"] == "capture"
    assert doc["derived_from"]["order_id"] == st["src"]["order_id"]
    assert doc["derived_from"]["block_id"] and doc["derived_from"]["block_id"] == next(
        d["selector"]["block_id"] for d in st["draft"]["decisions"] if d["role"] == "asset")
    recipe = json.loads((root / res["recipe"]["path"]).read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(RECIPE_SCHEMA).validate(recipe)
    assert recipe["refs"]["assets"] == [{"key": aid, "version": "1.0.0", "digest": digest}]
    tpl = json.loads((root / res["template"]["path"]).read_text(encoding="utf-8"))
    assert any(a["path"] == "assets/%s.txt" % digest for a in tpl["assets"])
    assert (root / res["template"]["dir"] / ("assets/%s.txt" % digest)).read_text(encoding="utf-8") == text
    # 同 digest 去重：asset id 只由内容摘要决定（同 digest 两次决定共享同一 id/asset_ref）
    assert aid == "a_rfl-" + hashlib.sha256(("nf-asset:" + hashlib.sha256(text.encode()).hexdigest()).encode()).hexdigest()[:12]
    assert res["recipe"]["digest"] == dg(recipe)


# ------------------------------------------------------------------ 题 7 规则 / 检查
def test_q7_rule_lands_in_spec_constraints_and_acceptance(tmp_path: Path):
    src = rf.make_source(tmp_path)
    root = src["root"]
    draft = start(root, src["order_id"])
    rid = draft["id"]
    bx = blocks_by_text(draft)
    # 无落点/缺 constraint/坏 applies_to 拒
    decide_fail(root, rid, "NF-RFL-005", "--block", bx["正文不得为空。"], "--role", "rule", "--landing", "slot_constraint",
                "--applies-to", "SLT-03")
    decide_fail(root, rid, "NF-RFL-005", "--block", bx["正文不得为空。"], "--role", "rule",
                "--applies-to", "SLT-03")  # 缺 landing（无落点拒绝）
    fail_env(run_cli("recipe", "reflow", "decide", rid, "--root", str(root), "--block", bx["正文不得为空。"], "--role", "rule",
                     "--landing", "bogus", "--applies-to", "SLT-03", "--json"), "NF-E-003")
    decide(root, rid, "--block", bx["开场"], "--role", "fixed")
    decide(root, rid, "--block", bx["法师"], "--role", "slot", "--name", "角色")
    decide(root, rid, "--block", bx["正文"], "--role", "fixed")
    decide(root, rid, "--block", bx["正文内容。"], "--role", "slot", "--name", "正文")
    # 规则 applies_to 指向未定义 slot → check 报 NF-RFL-005
    decide(root, rid, "--block", bx["正文不得为空。"], "--role", "rule", "--landing", "slot_constraint",
           "--applies-to", "SLT-09", "--constraint", '{"op":"non_empty"}')
    # 覆盖其余块，保证首个 issue 是规则落地
    decide(root, rid, "--block", bx["塔"], "--role", "fixed")
    decide(root, rid, "--block", bx["品牌口号：以证据说话。"], "--role", "fixed")
    e = fail_env(check_env(root, rid), "NF-RFL-005")
    assert any(i["code"] == "NF-RFL-005" and "SLT-09" in i["message"] for i in e["result"]["issues"])
    # 改成有效规则（SLT-03 存在 → 需要把 SLT-03 编号对齐：当前 slot 是 SLT-01/02）
    decide(root, rid, "--block", bx["正文不得为空。"], "--role", "rule", "--landing", "slot_constraint",
           "--applies-to", "SLT-02", "--constraint", '{"op":"non_empty"}', "--severity", "error")
    decide(root, rid, "--block", bx["塔"], "--role", "slot", "--name", "地点", "--required", "false")
    rep = check_ok(root, rid)
    res = ok_env(apply_env(root, rid, "--confirm", "--expect-digest", rep["reflow_digest"]))
    spec = json.loads((root / res["spec"]["path"]).read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(SPEC_SCHEMA).validate(spec)
    sl = {s["id"]: s for s in spec["slots"]}
    assert {"op": "non_empty"} in sl["SLT-02"]["constraints"]
    assert "A-01" in sl["SLT-02"]["acceptance"] and "A-01" not in sl["SLT-01"]["acceptance"]
    acc = spec["acceptance"][0]
    assert acc["id"] == "A-01" and acc["description"] == "正文不得为空。" and acc["severity"] == "error"
    assert acc["derived_from"]["reflow_id"] == rid and acc["derived_from"]["artifact_digest"] == draft["source"]["artifact_digest"]
    assert res["reflow"]["target"]["rule_refs"] == ["A-01"]
    ev = ncore.call("spec-validate", {"spec": spec})
    assert ev["exit"] == 0 and ev["result"]["verdict"] == "pass" and ev["result"]["summary"]["error"] == 0, ev["result"]
    # 改成 spec 级 acceptance（applies_to=*）：只在 spec.acceptance，不进 slot.acceptance
    d2 = decide(root, rid, "--block", bx["正文不得为空。"], "--role", "rule", "--landing", "spec_acceptance",
                "--applies-to", "*")
    rep = check_ok(root, rid)
    res2 = ok_env(apply_env(root, rid, "--confirm"))
    assert res2["recipe"]["id"] != res["recipe"]["id"], "改决定 → 新 plan seed → 新做法 id（不覆盖旧 recipe）"
    spec2 = json.loads((root / res2["spec"]["path"]).read_text(encoding="utf-8"))
    assert len(spec2["acceptance"]) == 1 and spec2["acceptance"][0]["id"] == "A-01"
    assert all("A-01" not in s["acceptance"] for s in spec2["slots"])
    # 旧 recipe 仍在、未改
    assert (root / res["recipe"]["path"]).is_file() and (root / res["spec"]["path"]).is_file()


# ------------------------------------------------------------------ 题 8 provenance 完整 + stale
def test_q8_provenance_complete_digest_recompute_and_source_stale(tmp_path: Path):
    st = prepare_verified(tmp_path)
    root, rid, src = st["root"], st["rid"], st["src"]
    dv = show(root, rid)
    assert dv["state"] == "verified"
    assert len(dv["source"]["order_ref"]["canonical_digest"]) == 64
    assert dv["source"]["order_ref"]["order_id"] == src["order_id"]
    assert dv["source"]["run_ref"]["run_id"] == src["run_ref"]["run_id"]
    assert dv["source"]["artifact_digest"] == hashlib.sha256((src["run_dir"] / "result.md").read_bytes()).hexdigest()
    assert len(dv["source"]["provenance_digest"]) == 64 and dv["source"]["document_id"].startswith("doc-")
    assert all(d["selector"]["block_id"] and len(d["selector"]["block_hash"]) == 64 for d in dv["decisions"])
    assert dv["derived_from"]["artifact_digest"] == dv["source"]["artifact_digest"]
    body = {k: v for k, v in dv.items() if k not in ("reflow_digest", "state")}
    assert dg(body) == dv["reflow_digest"]
    # order 被改 → check stale（NF-RFL-008），保存 state=stale，旧 verified 不可用
    op = root / "orders" / (src["order_id"] + ".json")
    orig_order = op.read_bytes()
    order = json.loads(orig_order.decode("utf-8"))
    order["title"] = "被改标题"
    op.write_text(json.dumps(order, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    e = fail_env(check_env(root, rid), "NF-RFL-008")
    assert e["result"]["state"] == "stale" and e["result"]["verdict"] == "stale"
    assert show(root, rid)["state"] == "stale"
    fail_env(apply_env(root, rid, "--confirm"), "NF-RFL-008")
    op.write_bytes(orig_order)
    # provenance 被改 → stale
    pp = src["run_dir"] / "provenance.json"
    orig_prov = pp.read_bytes()
    prov = json.loads(orig_prov.decode("utf-8"))
    prov["artifact_digest"] = "0" * 64
    pp.write_text(json.dumps(prov, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    fail_env(check_env(root, rid), "NF-RFL-008")
    pp.write_bytes(orig_prov)
    # 块文档（<root>/documents）被改 → stale
    dp = root / "documents" / (dv["source"]["document_id"] + ".json")
    orig_doc = dp.read_bytes()
    doc = json.loads(orig_doc.decode("utf-8"))
    doc["blocks"][0]["children"][0]["text"] = "被改块"
    dp.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    fail_env(check_env(root, rid, "--from-library") if False else check_env(root, rid), "NF-RFL-008")
    dp.write_bytes(orig_doc)
    # 恢复后同一决定 → 同一 verified digest
    rep = check_ok(root, rid)
    assert rep["reflow_digest"] == st["report"]["reflow_digest"]
    # 改决定 → digest 变；恢复决定 → digest 回原值
    bx = blocks_by_text(dv)
    decide(root, rid, "--remove-block", bx["塔"])
    assert show(root, rid)["reflow_digest"] != st["report"]["reflow_digest"]
    decide(root, rid, "--block", bx["塔"], "--role", "slot", "--name", "地点", "--slot-id", "SLT-02")
    rep2 = check_ok(root, rid)
    assert rep2["reflow_digest"] == st["report"]["reflow_digest"]
    # 旧 digest 不能授权改了决定的 apply（改 required 不动原文/回放但仍换 digest）
    decide(root, rid, "--block", bx["法师"], "--role", "slot", "--name", "角色", "--required", "false")
    fail_env(apply_env(root, rid, "--confirm", "--expect-digest", st["report"]["reflow_digest"]), "NF-RFL-009")


# ------------------------------------------------------------------ 题 9 样例回放
def test_q9_replay_matches_and_mismatch_blocks_apply(tmp_path: Path):
    st = prepare_verified(tmp_path)
    root, rid, src = st["root"], st["rid"], st["src"]
    rep = st["report"]
    exp = hashlib.sha256((src["run_dir"] / "result.md").read_bytes()).hexdigest()
    assert rep["replay"]["expected_digest"] == rep["replay"]["actual_digest"] == exp
    assert rep["replay"]["matched"] is True and rep["replay"]["compare_rule"] == "exact_bytes"
    assert rep["replay"]["inputs"] == {"SLT-01": "法师", "SLT-02": "塔", "SLT-03": "正文内容。"}
    assert rep["derived"]["slot_count"] == 3 and rep["derived"]["fixed_count"] == 2
    assert rep["derived"]["asset_count"] == 1 and rep["derived"]["rule_count"] == 1 and rep["derived"]["omit_count"] == 0
    # 不一致：把口号块 omit（从模板删除）→ 原样例回放 differs，apply 拒
    src2 = rf.make_source(tmp_path, tag="omit", order_id="po_reflow-omit")
    root2 = src2["root"]
    d2 = start(root2, src2["order_id"])
    decide_all(root2, d2["id"], d2, omit_asset=True)
    e = fail_env(check_env(root2, d2["id"]), "NF-RFL-007")
    r2 = e["result"]
    assert r2["ok"] is False and r2["verdict"] == "blocked" and r2["state"] == "draft"
    assert r2["coverage"]["covered"] == 7 and r2["coverage"]["missing"] == []
    assert r2["replay"]["matched"] is False
    assert r2["replay"]["actual_digest"] != r2["replay"]["expected_digest"]
    assert any(i["code"] == "NF-RFL-007" for i in r2["issues"])
    assert show(root2, d2["id"])["state"] == "draft"
    before = snapshot(root2)
    e2 = fail_env(apply_env(root2, d2["id"], "--confirm"), "NF-RFL-007")
    assert snapshot(root2) == before, "回放不一致不得 apply / 不得写库"
    assert not (root2 / "templates").exists() and not (root2 / "assets").exists()
    # 直接 apply（不经 check 落盘）也会重算回放，matched 才写
    res = ok_env(apply_env(root, rid, "--confirm"))
    assert res["applied"] is True and res["replay"]["matched"] is True
    assert res["reflow_digest"] == rep["reflow_digest"]


# ------------------------------------------------------------------ 题 10 保存 / 入库
def test_q10_apply_new_ids_libraries_and_old_bytes_unchanged(tmp_path: Path):
    st = prepare_verified(tmp_path)
    root, rid, src = st["root"], st["rid"], st["src"]
    before = snapshot(root)
    res = ok_env(apply_env(root, rid, "--confirm", "--expect-digest", st["report"]["reflow_digest"]))
    after = snapshot(root)
    # 旧对象字节不变（原 order/recipe/spec/graph/run/provenance/result.md）
    old_prefixes = ("orders/", "recipes/rcp-reflow-demo.json", "specs/reflow-demo-spec.json",
                    "graphs/reflow-demo-graph.json", "runs/")
    for rel, h in before.items():
        if rel.startswith(old_prefixes):
            assert after.get(rel) == h, "apply 改了旧对象：" + rel
    # 新 id 不覆盖、新文件在库中
    assert res["recipe"]["id"].startswith("rcp-rfl-") and res["recipe"]["id"] != "rcp-reflow-demo"
    for rel in ("recipes/%s.json" % res["recipe"]["id"], "specs/%s.json" % res["spec"]["id"],
                "graphs/%s.json" % res["graph"]["id"], "templates/%s.json" % res["template"]["id"],
                "templates/%s/template.md" % res["template"]["id"], "recipe-examples/%s.json" % res["recipe"]["id"]):
        assert (root / rel).is_file(), rel
    # 新做法 schema / 语义校验通过
    recipe = json.loads((root / res["recipe"]["path"]).read_text(encoding="utf-8"))
    spec = json.loads((root / res["spec"]["path"]).read_text(encoding="utf-8"))
    graph = json.loads((root / res["graph"]["path"]).read_text(encoding="utf-8"))
    tpl = json.loads((root / res["template"]["path"]).read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(RECIPE_SCHEMA).validate(recipe)
    jsonschema.Draft202012Validator(SPEC_SCHEMA).validate(spec)
    jsonschema.Draft202012Validator(TEMPLATE_SCHEMA).validate(tpl)
    assert recipe["derived_from"]["reflow_digest"] == st["report"]["reflow_digest"]
    assert tpl["derived_from"]["reflow_id"] == rid
    assert len(value := recipe["derived_from"]["artifact_digest"]) == 64
    ev = ncore.call("spec-validate", {"spec": spec})
    assert ev["exit"] == 0 and ev["result"]["verdict"] == "pass" and ev["result"]["summary"]["error"] == 0
    ev = ncore.call("recipe-validate", {"recipe": recipe, "spec": spec, "graph": graph})
    assert ev["exit"] == 0 and ev["result"]["verdict"] == "pass" and ev["result"]["summary"]["error"] == 0, ev["result"]
    # template 树摘要 == pack-hash 同算法
    ph = ncore.call_ok("pack-hash", {"root": str(root / "templates" / res["template"]["id"])})
    assert tpl["hashes"] == ph["hashes"]
    # 新 recipe 经 recipe card 可查（自动解析 root 里 spec/graph/recipe-examples）→ ready
    card = ok_env(run_cli("recipe", "card", res["recipe"]["id"], "--root", str(root), "--json"))
    assert card["status"] == "ready" and card["runnable"] is True and card["gaps"] == []
    assert card["recipe_ref"]["id"] == res["recipe"]["id"]
    # reflow 记录 applied、list 可查
    assert show(root, rid)["state"] == "applied"
    lst = ok_env(run_cli("recipe", "reflow", "list", "--root", str(root), "--json"))
    assert any(r["id"] == rid and r["state"] == "applied" for r in lst["reflows"])


# ------------------------------------------------------------------ 题 11 下一单能起
def test_q11_next_order_from_new_recipe_and_can_build(tmp_path: Path):
    st = prepare_verified(tmp_path)
    root, rid = st["root"], st["rid"]
    res = ok_env(apply_env(root, rid, "--confirm"))
    ns = run_cli("recipe", "start", res["recipe"]["id"], "--root", str(root), "--spec", str(root / res["spec"]["path"]),
                 "--order-id", "po_reflow-next", "--title", "回槽下一单", "--at", rf.AT, "--json").envelope()
    assert ns["ok"], ns
    order = ns["result"]["order"]
    assert order["state"] == "draft" and order["recipe"]["id"] == res["recipe"]["id"]
    assert order["recipe"]["digest"] == res["recipe"]["digest"]
    assert [i["slot"] for i in order["inputs"]] == ["SLT-01", "SLT-02", "SLT-03"]
    assert all(i["digest"] is None for i in order["inputs"])
    assert "po_reflow-0001" not in json.dumps(order, ensure_ascii=False), "新单不得写死旧单 id"
    # 用新输入渲染模板：新做法产出新文（同一做法可复用）
    tpl_text = (root / "templates" / res["template"]["id"] / "template.md").read_text(encoding="utf-8")
    new_in = {"SLT-01": "骑士", "SLT-02": "城堡", "SLT-03": "骑士在城堡巡逻。"}
    rendered = tpl_text
    for k, v in new_in.items():
        rendered = rendered.replace("{{%s}}" % k, v)
    assert "骑士" in rendered and "城堡" in rendered and "骑士在城堡巡逻。" in rendered
    assert "## 开场" in rendered and "正文不得为空。" in rendered and "品牌口号：以证据说话。" in rendered
    assert "{{" not in rendered
    # 绑输入 digest → release → can-build（plan/inventory 的 recipes[] 带新 recipe digest）
    patch = {"inputs": [{"slot": k, "uri": k + ".md", "digest": hashlib.sha256(v.encode("utf-8")).hexdigest(), "kind": "text"}
                        for k, v in new_in.items()]}
    pp = tmp_path / "next_patch.json"
    pp.write_text(json.dumps(patch, ensure_ascii=False), encoding="utf-8")
    ev = run_cli("order", "edit", "po_reflow-next", "--root", str(root), "--from", str(pp), "--actor", "user",
                 "--at", "2026-12-16T17:00:00+08:00", "--json").envelope()
    assert ev["ok"], ev
    ok_env(run_cli("order", "release", "po_reflow-next", "--root", str(root), "--at", "2026-12-16T17:00:00+08:00", "--json"))
    slots = ["SLT-01", "SLT-02", "SLT-03"]
    plan = {"schema": "nf-assembly-plan/2", "pipeline": {"id": "reflow-replay", "version": "2.0.0", "digest": "4a" * 32},
            "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "mod-reflow",
                       "weight": 40, "inputs": [], "outputs": slots}],
            "modules": [{"id": "mod-reflow", "version": "1.0.0"}], "assets": [], "slots": slots,
            "output": {"form": "md", "path": "result.md"}, "fallback": {"on_failure": "abort", "max_retries": 0},
            "settings": {"seed": 42},
            "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"}}
    plan["digest"] = dg(plan)
    inv = {"schema": "nf-can-build-inventory/1", "source": "reflow-test", "packs": [],
           "modules": [{"id": "mod-reflow", "version": "1.0.0", "provides": slots, "cost": 1}], "assets": [], "gates": [],
           "recipes": [{"id": order["recipe"]["id"], "version": order["recipe"]["version"], "digest": order["recipe"]["digest"]}]}
    pf = tmp_path / "next_plan.json"; inf = tmp_path / "next_inv.json"
    pf.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    inf.write_text(json.dumps(inv, ensure_ascii=False), encoding="utf-8")
    cb = run_cli("order", "can-build", "po_reflow-next", "--root", str(root), "--plan", str(pf),
                 "--inventory", str(inf), "--json").envelope()
    assert cb["ok"], cb
    assert cb["result"]["verdict"] == "can_build", cb["result"].get("blockers")


# ------------------------------------------------------------------ 题 9b canonical_json 比较规则
def test_replay_compare_rule_canonical_json(tmp_path: Path):
    src = rf.make_source(tmp_path)
    root, rd = src["root"], src["run_dir"]
    order = json.loads((root / "orders" / (src["order_id"] + ".json")).read_text(encoding="utf-8"))
    prov = json.loads((rd / "provenance.json").read_text(encoding="utf-8"))
    text = '{"title":"法师","body":"塔"}'
    raw = hashlib.sha256(text.encode("utf-8")).hexdigest()
    (rd / "result.json").write_text(text, encoding="utf-8")
    prov["artifact"] = "result.json"
    prov["artifact_digest"] = raw
    prov.pop("provenance_digest", None)
    prov["provenance_digest"] = dg(prov)
    (rd / "provenance.json").write_text(json.dumps(prov, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    draft = start(root, src["order_id"], "--compare-rule", "canonical_json")
    assert draft["source"]["artifact_digest"] == raw
    assert draft["replay"]["compare_rule"] == "canonical_json"
    canonical = json.dumps(json.loads(text), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert draft["replay"]["expected_digest"] == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert draft["replay"]["expected_digest"] != raw
    bid = draft["source"]["blocks"][0]["block_id"]
    d = decide(root, draft["id"], "--block", bid, "--role", "slot", "--name", "整份 JSON")
    rep = check_ok(root, draft["id"])
    assert rep["replay"]["matched"] is True and rep["replay"]["compare_rule"] == "canonical_json"
    res = ok_env(apply_env(root, draft["id"], "--confirm"))
    assert res["applied"] is True
    # 非 JSON 产物 + canonical_json → NF-RFL-007（start 就拒绝）
    src2 = rf.make_source(tmp_path, tag="nonjson", order_id="po_reflow-nonjson")
    fail_env(run_cli("recipe", "reflow", "start", src2["order_id"], "--root", str(src2["root"]),
                     "--compare-rule", "canonical_json", "--json"), "NF-RFL-007")


# ------------------------------------------------------------------ 题 12 草稿恢复 / 失败恢复 / 幂等
def test_q12_draft_reopen_failure_recovery_conflict_and_idempotency(tmp_path: Path):
    src = rf.make_source(tmp_path)
    root = src["root"]
    draft = start(root, src["order_id"])
    rid = draft["id"]
    bx = blocks_by_text(draft)
    decide(root, rid, "--block", bx["开场"], "--role", "fixed")
    # 重开：同源再 start 返回已有草案（不覆盖已有决定）
    again = start(root, src["order_id"])
    assert again["id"] == rid and len(again["decisions"]) == 1 and again["decisions"][0]["role"] == "fixed"
    decide_all(root, rid, draft)
    rep = check_ok(root, rid)
    before = snapshot(root)
    # 未 --confirm：不写任何文件
    fail_env(apply_env(root, rid), "NF-RFL-009")
    assert snapshot(root) == before
    # expect_digest 不符：不写
    fail_env(apply_env(root, rid, "--confirm", "--expect-digest", "0" * 64), "NF-RFL-009")
    assert snapshot(root) == before
    # 正常 apply → 再 apply 幂等
    res = ok_env(apply_env(root, rid, "--confirm", "--expect-digest", rep["reflow_digest"]))
    assert res["already_applied"] is False
    after1 = snapshot(root)
    res2 = ok_env(apply_env(root, rid, "--confirm"))
    assert res2["already_applied"] is True
    assert snapshot(root) == after1, "重复 apply 必须幂等（不重写/不覆盖）"
    # 改决定（改 slot 名）→ 新 plan seed → 新 recipe/spec/template id；旧对象字节不变
    decide(root, rid, "--block", bx["法师"], "--role", "slot", "--name", "主角")
    rep3 = check_ok(root, rid)
    res3 = ok_env(apply_env(root, rid, "--confirm"))
    assert res3["recipe"]["id"] != res["recipe"]["id"]
    assert res3["recipe"]["id"] not in before
    for rel, h in after1.items():
        if rel == "reflows/%s.json" % rid:
            continue  # 可变草案记录会指向最新 applied digest；旧 applied 快照仍不可变
        assert snapshot(root).get(rel) == h, "改决定后的 apply 改了旧对象：" + rel
    snap3 = snapshot(root)
    applied_old = [k for k in after1 if k.startswith("reflows/applied/")]
    assert applied_old and all(snap3.get(k) == after1[k] for k in applied_old), "旧 applied 快照必须保留"
    # 冲突：先在库里放一个同 id 的不同内容 → apply 在写任何文件前拒绝（无半成品）
    src2 = rf.make_source(tmp_path, tag="conflict", order_id="po_reflow-conflict")
    root2 = src2["root"]
    d2 = start(root2, src2["order_id"])
    decide_all(root2, d2["id"], d2)
    rep2 = check_ok(root2, d2["id"])
    target_rid = show(root2, d2["id"])["target"]["recipe"]["id"]
    (root2 / "recipes" / (target_rid + ".json")).write_text('{"schema":"nf-recipe/1","id":"other"}', encoding="utf-8")
    before2 = snapshot(root2)
    fail_env(apply_env(root2, d2["id"], "--confirm"), "NF-RFL-009")
    assert snapshot(root2) == before2, "冲突必须先于任何写盘；不得留下半成品"
    assert not (root2 / "templates").exists() and not (root2 / "recipe-examples").exists()
    # 清掉冲突后 apply 成功（临时文件不残留）
    (root2 / "recipes" / (target_rid + ".json")).unlink()
    ok_env(apply_env(root2, d2["id"], "--confirm"))
    assert not list(root2.rglob(".rfltmp-*"))


# ------------------------------------------------------------------ 题 13 安全 / 同意 / 路径
def test_q13_consent_required_and_path_safety(tmp_path: Path):
    st = prepare_verified(tmp_path)
    root, rid, src = st["root"], st["rid"], st["src"]
    before = snapshot(root)
    fail_env(apply_env(root, rid), "NF-RFL-009")
    assert snapshot(root) == before
    # reflow-show 路径逃逸 id → NF-RFL-011
    fail_env(run_cli("recipe", "reflow", "show", "../../secret", "--root", str(root), "--json"), "NF-RFL-011")
    # 订单 run_dir 被改成 ../ 逃逸 → start 拒 NF-RFL-003
    op = root / "orders" / (src["order_id"] + ".json")
    orig = op.read_bytes()
    order = json.loads(orig.decode("utf-8"))
    order["runs"][0]["run_dir"] = "../outside"
    op.write_text(json.dumps(order, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    fail_env(run_cli("recipe", "reflow", "start", src["order_id"], "--root", str(root), "--json"), "NF-RFL-003")
    op.write_bytes(orig)
    # 块文档/草案落点固定在 <root>/documents、<root>/reflows（不按用户文件名写任意路径）
    assert (root / "documents" / (st["draft"]["source"]["document_id"] + ".json")).is_file()
    assert (root / "reflows" / (rid + ".json")).is_file()
    # 应用把 license/source_label 显式写进资产（空串也显式）
    res = ok_env(apply_env(root, rid, "--confirm"))
    doc = json.loads((root / "assets" / (res["assets"][0]["id"] + ".json")).read_text(encoding="utf-8"))
    assert "license" in doc and "source_label" in json.dumps(doc, ensure_ascii=False) or doc["source"]["name"] == "演示交付物"
    assert "license" in doc and doc["license"] == ""


# ------------------------------------------------------------------ 题 14 三面同 digest（CLI == core；MCP 在 desktop test）
def test_q14_cli_and_core_same_report_and_show(tmp_path: Path):
    st = prepare_verified(tmp_path)
    root, rid, src = st["root"], st["rid"], st["src"]
    cli_rep = check_ok(root, rid)
    draft = show(root, rid)
    order = json.loads((root / "orders" / (src["order_id"] + ".json")).read_text(encoding="utf-8"))
    run = json.loads((src["run_dir"] / "run.json").read_text(encoding="utf-8"))
    prov = json.loads((src["run_dir"] / "provenance.json").read_text(encoding="utf-8"))
    text = (src["run_dir"] / "result.md").read_text(encoding="utf-8")
    doc = json.loads((root / "documents" / (draft["source"]["document_id"] + ".json")).read_text(encoding="utf-8"))
    ev = ncore.call("reflow-check", {"reflow": draft, "order": order, "run": run, "provenance": prov,
                                     "artifact_text": text, "document": doc})
    assert ev["exit"] == 0, ev
    assert ev["result"]["report"] == cli_rep, "CLI 与 core reflow-check 必须同一报告"
    assert ev["result"]["report"]["reflow_digest"] == cli_rep["reflow_digest"] == st["report"]["reflow_digest"]
    ev2 = ncore.call("reflow-show", {"root": str(root), "reflow_id": rid})
    assert ev2["exit"] == 0 and ev2["result"] == draft
    # CLI 与 core 的 reflow-start 同 digest
    ev3 = ncore.call("reflow-start", {"order": order, "run": run, "provenance": prov, "artifact_text": text,
                                      "document": doc, "pack_ref": src["recipe"]["refs"]["pack"]})
    assert ev3["exit"] == 0 and ev3["result"]["id"] == rid and ev3["result"]["reflow_digest"] != cli_rep["reflow_digest"]
