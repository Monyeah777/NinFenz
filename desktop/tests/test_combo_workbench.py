"""V6-14 组合工作台 S1–S5：选择模型/投影/持久化/物化/建单/三面同 digest/性能/失败矩阵。

真实引擎：所有合法性、层栈、闭包、资产借阅走 core.pack_combo.combine（nf-combo/1 证书）与
core.pack_combo.materialize；本测试不重写五条不变量。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

import jsonschema
import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "desktop" / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "desktop" / "src"))

from core import combo_workbench as cw  # noqa: E402
from core import pack_combo as pc  # noqa: E402

SCHEMA_DIR = REPO / "app" / "schema"
HEX64 = "^[0-9a-f]{64}$"


def _schema(name: str):
    return jsonschema.Draft202012Validator(
        json.loads((SCHEMA_DIR / (name + ".schema.json")).read_text(encoding="utf-8")))


def _ok_schema(name: str, doc) -> None:
    _schema(name).validate(doc)


def _tree(root: Path) -> dict:
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _write_pack(root, name, mid, *, inputs=(), publish=(), subscribe=(),
                references=None, contract=True):
    d = Path(root, "community", name)
    (d / "modules").mkdir(parents=True, exist_ok=True)
    refs = ""
    if references:
        refs = "    references:\n"
        for r in references:
            refs += "      - source_package: %s\n        module_id: %s\n        source_schema_version: \"2\"\n        asset_readonly: true\n" % (
                r["source_package"], r["module_id"])
    (d / "protocol.yaml").write_text(
        "protocol:\n  package:\n    id: %s\n    pipeline: P90\n    module_id_range:\n"
        "      - \"%s\"\n%s    mount_layers:\n      P40 行为决策: {default: [%s], available: []}\n"
        % (name, mid, refs, mid), encoding="utf-8")
    if contract:
        stem = mid.split(":")[-1]
        (d / "modules" / (stem + "_x.md")).write_text(
            "```yaml\nmachine_contract:\n  id: %s\n  layer: P40\n  inputs: [%s]\n"
            "  outputs: [x]\n  events:\n    publish: [%s]\n    subscribe: [%s]\n```\n"
            % (mid, ", ".join(inputs), ", ".join(publish), ", ".join(subscribe)), encoding="utf-8")


def _make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _write_pack(repo, "包甲", "包甲:M01", publish=["ev_a"])
    _write_pack(repo, "包乙", "包乙:M01", subscribe=["ev_a"])
    for rel in ("02_联动注册表.md", "verify.sh"):
        dst = repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, dst)
    reg = repo / "desktop" / "src" / "core" / "registry.json"
    reg.parent.mkdir(parents=True, exist_ok=True)
    reg.write_text(json.dumps({"protocols": []}), encoding="utf-8")
    return repo


def _compat_accept(data, repo, wid, *, at="2026-12-16T00:00:30Z", actor="tester"):
    """V6-15：生成并保存相容性报告，并对全部 soft finding 显式 ack（物化/建单的 fresh 报告门）。"""
    from core import combo_compat as cc
    rep = cc.save_report(data, repo, wid, at=at, actor=actor, confirm=True)
    for f in rep["findings"]:
        if f["severity"] == "soft":
            rep = cc.ack_finding(data, repo, rep["id"], f["id"], by=actor, at=at, confirm=True)
    assert rep["state"] == "ok", (rep["state"], rep["summary"])
    return rep


# ------------------------------------------------------------------ S1: selection + projection
def test_selection_digest_normalizes_and_is_name_time_independent():
    a = {"packs": [" 包乙 ", "包甲", "包甲", ""], "modules": [" 包甲:M01 ", "包甲:M01"], "assets": []}
    b = {"packs": ["包甲", "包乙"], "modules": ["包甲:M01"], "assets": []}
    c = {"packs": ["包甲"], "modules": ["包甲:M01"], "assets": []}
    na = cw.normalize_selection(a)
    assert na == {"packs": ["包乙", "包甲"], "modules": ["包甲:M01"], "assets": []}
    assert cw.selection_digest(a) == cw.selection_digest(b)
    assert cw.selection_digest(b) == cw.selection_digest({"packs": list(reversed(b["packs"])), "modules": list(b["modules"]), "assets": []})
    assert cw.selection_digest(b) != cw.selection_digest(c)
    assert len(cw.selection_digest(b)) == 64
    # 同选择不同 name/时间 -> 同 selection_digest；投影 digest 只取决于引擎证书
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.normalize_selection({"packs": [], "modules": [], "assets": [], "extra": []})
    assert ei.value.code == "NF-CWB-011"


def test_projection_comes_from_real_combine_certificate_union_dedupe_usage_gaps():
    sel = {"packs": ["大语言模型域包", "视觉模型域包"], "modules": ["大语言模型:M01"],
           "assets": ["量化金融域包:QUANT_METRICS"]}
    p = cw.project(REPO, sel)
    _ok_schema("nf-combo-workbench-solve", {
        "schema": "nf-combo-workbench-solve/1", "workbench_id": None, "workbench_name": "",
        "revision": None, "selection": p["selection"], "selection_digest": p["selection_digest"],
        "result": p["result"], "derived_from": p["derived_from"],
        "legal": p["result"]["legal"], "state": "solved" if p["result"]["legal"] else "blocked",
        "solved_at": "2026-12-16T00:00:00Z"})
    cert = pc.combine(str(REPO), packs=p["selection"]["packs"], extra_modules=p["selection"]["modules"],
                      extra_assets=p["selection"]["assets"])
    r = p["result"]
    assert r["certificate"] == cert, "工作台必须保存真实引擎证书，不得伪造"
    assert r["combo_digest"] == cw.canonical_digest(cert) and len(r["combo_digest"]) == 64
    assert r["engine_certificate_digest"] == cert["digest"] and len(cert["digest"]) == 32
    assert r["legal"] is True and r["engine_legal"] is True and r["gaps"] == []
    assert p["selection_digest"] == cw.selection_digest(p["selection"])
    assert p["derived_from"]["certificate_digest"] == r["combo_digest"]
    # union 与真实证书逐项一致；资产来自源包 profile + 显式选择（含借阅归属）
    assert r["union"]["modules"] == cert["modules"]
    assert r["union"]["counts"]["modules"] == cert["module_count"] == len(cert["modules"])
    assert r["layer_stacks"] == cert["layer_stacks"]
    specs = {a["spec"]: a for a in r["union"]["assets"]}
    assert r["union"]["counts"]["assets"] == len(specs) == len(r["union"]["assets"])
    assert "量化金融域包:QUANT_METRICS" in specs
    assert specs["量化金融域包:QUANT_METRICS"]["mode"] == "asset_readonly"
    assert specs["量化金融域包:QUANT_METRICS"]["origin"] == "explicit"
    assert all(a["mode"] == "asset_readonly" for a in r["union"]["assets"])
    for mid in r["union"]["modules"]:
        src = r["module_sources"][mid]
        assert src["pack"] and src["origin"] in ("pack", "explicit", "borrowed")
        assert (mid in p["selection"]["modules"]) or src["origin"] != "explicit"
    # dedupe：显式点选的 大语言模型:M01 已在所选包内 -> 只计一份；raw=unique+duplicate_excess+unknown
    dd = r["dedupe"]
    assert dd["unique_modules"] == len(cert["modules"])
    assert dd["unknown_module_mentions"] == 0
    dup_ids = {d["id"]: d for d in dd["duplicates"]}
    assert "大语言模型:M01" in dup_ids and dup_ids["大语言模型:M01"]["count"] == 2
    assert "selection" in dup_ids["大语言模型:M01"]["sources"]
    assert dd["raw_module_mentions"] == dd["unique_modules"] + sum(d["count"] - 1 for d in dd["duplicates"]) + dd["unknown_module_mentions"]
    assert dd["raw_assets"] == dd["unique_assets"] + sum(d["count"] - 1 for d in dd["duplicate_assets"]) + dd["unresolved_asset_mentions"]
    assert dd["unresolved_asset_mentions"] == 0
    # usage：口径可加总；借入条目每条都有 why
    u = r["usage"]
    assert u["modules"] == len(r["union"]["modules"]) and u["assets"] == len(r["union"]["assets"])
    assert sum(u["by_pack"].values()) == u["modules"]
    assert sum(u["by_layer"].values()) == u["modules"]
    assert sum(u["by_origin"].values()) == u["modules"]
    assert sum(u["assets_by_pack"].values()) == u["assets"]
    assert u["borrowed"]["modules"] == len(cert["modules_borrowed"]) == dd["borrowed_modules"]
    assert len(u["modules_borrowed"]) == len(cert["modules_borrowed"])
    assert all(item.get("why") for item in u["modules_borrowed"])
    assert u["references"] == sum(len((pc.profiles(str(REPO)).get(pk) or {}).get("references") or []) for pk in p["selection"]["packs"])
    assert all(set(("module", "from", "by", "mode", "why")) <= set(item) for item in u["modules_borrowed"])
    # 层栈：以证书为准
    assert [(row["layer"], row["modules"]) for row in r["layer_stacks"]] == [(row["layer"], row["modules"]) for row in cert["layer_stacks"]]


def test_component_only_selection_borrows_with_why_and_is_legal():
    p = cw.project(REPO, {"modules": ["大语言模型:M01"]})
    r = p["result"]
    cert = r["certificate"]
    assert r["legal"] is True and cert["legal"] is True
    assert r["union"]["modules"] == cert["modules"]
    assert len(cert["modules"]) >= 1
    assert cert["modules_borrowed"] or len(cert["modules"]) == 1
    if cert["modules_borrowed"]:
        u = r["usage"]
        assert u["borrowed"]["modules"] == len(cert["modules_borrowed"])
        assert all(b.get("why") and b.get("mode") in ("closure_pull", "module_borrow") for b in u["modules_borrowed"])
        assert r["usage"]["by_origin"]["borrowed"] == len(cert["modules_borrowed"])
        assert any(r["module_sources"][b["module"]]["origin"] == "borrowed" for b in cert["modules_borrowed"])
    # 组件级资产借阅
    pa = cw.project(REPO, {"assets": ["量化金融域包:QUANT_METRICS"]})
    assert pa["result"]["legal"] is True
    assert pa["result"]["certificate"]["assets_borrowed"] == [
        {"key": "QUANT_METRICS", "from": "量化金融域包", "for_module": "", "mode": "asset_readonly"}]
    assert pa["result"]["union"]["assets"][0]["spec"] == "量化金融域包:QUANT_METRICS"


def test_wrong_prefix_unknown_module_is_not_silently_resolved_by_suffix_fallback():
    # 引擎的 contracts 含裸号键：若把错误前缀的模块 id 直接传给 combine，会按后缀静默落到别包同号模块。
    p = cw.project(REPO, {"packs": ["大语言模型域包"], "modules": ["大语言模型域包:M01"]})
    r = p["result"]
    kinds = {g["kind"] for g in r["gaps"]}
    assert "unknown_module" in kinds
    assert r["legal"] is False
    assert r["certificate"]["extra_modules"] == [], "未知模块不得传给引擎"
    assert r["union"]["modules"] == ["大语言模型:M01", "大语言模型:M02"]
    assert all(g.get("fix") for g in r["gaps"])


def test_gaps_enumerate_all_kinds_with_actionable_fields(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _write_pack(repo, "包甲", "包甲:M01", inputs=["缺的模块"], publish=["ev_used"])
    _write_pack(repo, "包乙", "包乙:M01", subscribe=["ev_never"])
    _write_pack(repo, "包丙", "包丙:M03", contract=False)
    _write_pack(repo, "包丁", "包丁:M01", references=[{"source_package": "不存在源", "module_id": "不存在:M1"}])
    _write_pack(repo, "包戊", "共享:M01")
    _write_pack(repo, "包己", "共享:M01", publish=["ev_other"])  # V6-15：同 id 但定义不同才是 module_source_conflict
    sel = {"packs": ["包甲", "包乙", "包丙", "包丁", "包戊", "包己", "不存在的包"],
           "modules": ["M01", "不存在:M99"], "assets": ["不存在:KEY"]}
    r = cw.project(repo, sel)["result"]
    kinds = {g["kind"] for g in r["gaps"]}
    expected = {"unknown_pack", "unknown_module", "module_ambiguous", "module_source_conflict",
                "module_missing_contract", "dependency_dangling", "event_unbridged",
                "event_unpublished", "reference_unresolved", "asset_unresolved"}
    assert expected <= kinds, (expected - kinds, r["gaps"])
    for g in r["gaps"]:
        assert set(g) == {"kind", "target", "detail", "fix"}, g
        assert g["target"] and g["detail"] and g["fix"]
    assert r["legal"] is False and r["engine_legal"] is False
    assert r["unknown_packs"] == ["不存在的包"]
    # unknown/ambiguous 不计入唯一数，且 raw = unique + dup excess + unknown mentions
    dd = r["dedupe"]
    assert dd["unknown_module_mentions"] == 2  # 裸号 M01 歧义 + 不存在:M99
    assert dd["raw_module_mentions"] == dd["unique_modules"] + sum(d["count"] - 1 for d in dd["duplicates"]) + dd["unknown_module_mentions"]
    # 非法工作台 blocked；不能物化/建单
    doc = cw.new_workbench(tmp_path / "data", repo, "坏组合", sel, at="2026-12-16T00:00:00Z", confirm=True, nonce="bad")
    assert doc["state"] == "blocked" and doc["result"]["legal"] is False
    for fn in (lambda: cw.preview_materialize(tmp_path / "data", repo, doc["id"]),
               lambda: cw.create_order(tmp_path / "data", repo, doc["id"], order_id="po_bad-0001", confirm=True)):
        with pytest.raises(cw.WorkbenchError) as ei2:
            fn()
        assert ei2.value.code == "NF-CWB-004"
        assert ei2.value.result and ei2.value.result.get("gaps")


# ------------------------------------------------------------------ S2: persistence/revisions
def test_persist_new_show_list_rename_edit_old_revision_and_conflict(tmp_path):
    root = tmp_path / "data"
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.new_workbench(root, REPO, "x", {"packs": ["大语言模型域包"]}, confirm=False)
    assert ei.value.code == "NF-CWB-006" and not (root / "combos" / "workbenches").exists()
    d1 = cw.new_workbench(root, REPO, "检索 + 数据管线",
                          {"packs": ["视觉模型域包", "大语言模型域包", "视觉模型域包"]},
                          at="2026-12-16T00:00:00Z", confirm=True, nonce="t1")
    _ok_schema("nf-combo-workbench", d1)
    assert d1["id"].startswith("cwb_") and len(d1["id"]) == 20
    assert d1["revision"] == 1 and d1["state"] == "solved"
    assert "parent_revision" not in d1 and d1["materialized"] is None and d1["order_ref"] is None
    assert d1["selection"]["packs"] == ["大语言模型域包", "视觉模型域包"]
    # 重开 = 读文件，不重新求解写盘
    opened = cw.show_workbench(root, REPO, d1["id"])
    _ok_schema("nf-combo-workbench", opened)
    assert opened["freshness"]["fresh"] is True and opened["state"] == "solved"
    assert opened["selection_digest"] == d1["selection_digest"]
    # list
    lst = cw.list_workbenches(root)
    _ok_schema("nf-combo-workbench-list", lst)
    assert lst["count"] == 1 and lst["workbenches"][0]["id"] == d1["id"] and lst["invalid"] == []
    # rename：新 revision，不改 selection/combo digest
    d2 = cw.save_workbench(root, REPO, d1["id"], 1, name="改名不改 digest", confirm=True, at="2026-12-16T00:01:00Z")
    _ok_schema("nf-combo-workbench", d2)
    assert d2["revision"] == 2 and d2["parent_revision"] == 1 and d2["name"] == "改名不改 digest"
    assert d2["id"] == d1["id"]
    assert d2["selection_digest"] == d1["selection_digest"]
    assert d2["result"]["combo_digest"] == d1["result"]["combo_digest"]
    assert d2["prev_digest"] == cw.canonical_digest(d1)
    assert d2["history"][-1]["action"] == "renamed" and len(d2["history"]) == 2
    # 旧 revision 可读（快照），当前冲突拒绝且不改文件
    old = cw.show_workbench(root, REPO, d1["id"], revision=1)
    _ok_schema("nf-combo-workbench", old)
    assert old["revision"] == 1 and old["name"] == "检索 + 数据管线"
    assert old["result"]["combo_digest"] == d1["result"]["combo_digest"]
    before = (root / "combos" / "workbenches" / (d1["id"] + ".json")).read_bytes()
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.save_workbench(root, REPO, d1["id"], 1, name="丢更新", confirm=True)
    assert ei.value.code == "NF-CWB-002"
    assert (root / "combos" / "workbenches" / (d1["id"] + ".json")).read_bytes() == before
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.save_workbench(root, REPO, d1["id"], None, name="无 expected", confirm=True)
    assert ei.value.code == "NF-CWB-002"
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.save_workbench(root, REPO, d1["id"], 2, name="没确认", confirm=False)
    assert ei.value.code == "NF-CWB-006"
    # 再编辑：改选择 -> 新 revision，selection/combo digest 变；旧 revision 仍可读
    cat = cw.catalog(REPO)
    vis_mod = next(m["id"] for m in cat["modules"] if m["pack"] == "视觉模型域包")
    d3 = cw.save_workbench(root, REPO, d1["id"], 2, add={"modules": [vis_mod]}, confirm=True, at="2026-12-16T00:02:00Z")
    _ok_schema("nf-combo-workbench", d3)
    assert d3["revision"] == 3 and d3["parent_revision"] == 2
    assert d3["selection"]["modules"] == [vis_mod]
    assert d3["selection_digest"] != d2["selection_digest"]
    assert d3["result"]["dedupe"]["raw_module_mentions"] > d3["result"]["dedupe"]["unique_modules"]
    old2 = cw.show_workbench(root, REPO, d1["id"], revision=2)
    assert old2["revision"] == 2 and old2["name"] == "改名不改 digest" and old2["selection"]["modules"] == []
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.show_workbench(root, REPO, d1["id"], revision=99)
    assert ei.value.code == "NF-CWB-010"
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.show_workbench(root, REPO, "cwb_0000000000000000")
    assert ei.value.code == "NF-CWB-003"
    # 新 id 不同 name 可重用；name 不是身份
    other = cw.new_workbench(root, REPO, "检索 + 数据管线", {"packs": ["视觉模型域包"]},
                             at="2026-12-16T00:03:00Z", confirm=True, nonce="t2")
    assert other["id"] != d1["id"]
    assert cw.list_workbenches(root)["count"] == 2


def test_read_only_operations_do_not_write(tmp_path):
    repo = _make_repo(tmp_path)
    data = tmp_path / "data"
    base = cw.new_workbench(data, repo, "只读基线", {"packs": ["包甲", "包乙"]},
                            at="2026-12-16T00:00:00Z", confirm=True, nonce="ro")
    before_repo = _tree(repo)
    before_data = _tree(data)
    cw.catalog(repo)
    cw.solve(repo, selection={"packs": ["包甲", "包乙"]})
    cw.show_workbench(data, repo, base["id"])
    cw.list_workbenches(data)
    p = cw.preview_materialize(data, repo, base["id"])
    assert p["dry_run"] is True and p["package"] and len(p["paths"]) == p["files"]
    assert _tree(repo) == before_repo, "只读求解/预览不得改源包仓库字节"
    assert _tree(data) == before_data, "只读求解/预览不得写工作台/数据根"
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.show_workbench(data, repo, base["id"], revision=1)  # rev1 是当前 revision，没有旧快照
    assert ei.value.code == "NF-CWB-010"


def test_source_change_marks_stale_and_requires_resave(tmp_path):
    repo = _make_repo(tmp_path)
    data = tmp_path / "data"
    doc = cw.new_workbench(data, repo, "源变测试", {"packs": ["包甲", "包乙"]},
                           at="2026-12-16T00:00:00Z", confirm=True, nonce="st")
    assert doc["state"] == "solved" and doc["result"]["legal"] is True
    assert cw.show_workbench(data, repo, doc["id"])["freshness"]["fresh"] is True
    # 改源包模块契约（语义面）：新增发布事件 -> 证书内容变
    mod = repo / "community" / "包甲" / "modules" / "M01_x.md"
    mod.write_text(mod.read_text(encoding="utf-8").replace("publish: [ev_a]", "publish: [ev_a, ev_new]"), encoding="utf-8")
    before = (data / "combos" / "workbenches" / (doc["id"] + ".json")).read_bytes()
    shown = cw.show_workbench(data, repo, doc["id"])
    assert shown["state"] == "stale" and shown["freshness"]["fresh"] is False
    assert shown["freshness"]["reason"] == "source_changed"
    assert shown["freshness"]["stored_combo_digest"] != shown["freshness"]["current_combo_digest"]
    assert (data / "combos" / "workbenches" / (doc["id"] + ".json")).read_bytes() == before, "show 不改写旧状态"
    for fn in (lambda: cw.preview_materialize(data, repo, doc["id"]),
               lambda: cw.create_order(data, repo, doc["id"], order_id="po_stale-0001", confirm=True)):
        with pytest.raises(cw.WorkbenchError) as ei:
            fn()
        assert ei.value.code == "NF-CWB-005"
    assert shown["result"]["combo_digest"] == doc["result"]["combo_digest"], "show 不改写旧 result，只标 stale"
    # 重新求解并保存新 revision 后恢复 fresh
    fresh = cw.solve(repo, wb_id=doc["id"], root=data)
    assert fresh["selection_digest"] == doc["selection_digest"]
    saved = cw.save_workbench(data, repo, doc["id"], doc["revision"], confirm=True, at="2026-12-16T00:05:00Z")
    assert saved["revision"] == doc["revision"] + 1
    assert saved["state"] == "solved" and saved["result"]["combo_digest"] != doc["result"]["combo_digest"]
    assert cw.show_workbench(data, repo, doc["id"])["freshness"]["fresh"] is True
    oldrev = cw.show_workbench(data, repo, doc["id"], revision=doc["revision"])
    assert oldrev["result"]["combo_digest"] == doc["result"]["combo_digest"]
    assert oldrev["state"] == "stale"


# ------------------------------------------------------------------ S3: materialize / order / can-build / dry-run
def test_materialize_preview_readonly_write_real_package_and_registration(tmp_path):
    repo = _make_repo(tmp_path)
    data = tmp_path / "data"
    doc = cw.new_workbench(data, repo, "合成组合", {"packs": ["包甲", "包乙"]},
                           at="2026-12-16T00:00:00Z", confirm=True, nonce="m1")
    _compat_accept(data, repo, doc["id"])
    src_before = {k: v for k, v in _tree(repo).items() if k.startswith("community/包甲/") or k.startswith("community/包乙/")}
    before = _tree(repo)
    pre = cw.preview_materialize(data, repo, doc["id"])
    assert pre["dry_run"] is True and pre["will_write"] == pre["files"] == len(pre["paths"])
    assert pre["package"] and pre["path"] == "community/" + pre["package"]
    assert pre["pipeline"].startswith("P")
    assert _tree(repo) == before, "dry-run 预览不得写/删任何仓库文件"
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.materialize_workbench(data, repo, doc["id"], confirm=False)
    assert ei.value.code == "NF-CWB-006"
    assert _tree(repo) == before
    res = cw.materialize_workbench(data, repo, doc["id"], package_name="组合包-测试甲",
                                   at="2026-12-16T00:01:00Z", confirm=True)
    assert res["dry_run"] is False and res["written"] == res["files"]
    pkg = repo / "community" / "组合包-测试甲"
    assert pkg.is_dir() and (pkg / "protocol.yaml").is_file() and (pkg / "outputs" / "COMBO_CERT.json").is_file()
    proto = (pkg / "protocol.yaml").read_text(encoding="utf-8")
    assert "module_id_range: []" in proto and "asset_readonly: true" in proto
    cert = json.loads((pkg / "outputs" / "COMBO_CERT.json").read_text(encoding="utf-8"))
    assert cert["digest"] == doc["result"]["certificate"]["digest"] and cert["legal"] is True
    assert cert["modules"] == doc["result"]["certificate"]["modules"]
    issues, st = pc.verify_certificate(str(repo), cert)
    assert issues == [] and st["legal"] is True
    # 登记三件套 + 新组合包 digest 可复算 + 旧源包字节不变
    wb = res["workbench"]
    _ok_schema("nf-combo-workbench", wb)
    assert wb["revision"] == doc["revision"] + 1 and wb["state"] == "materialized"
    mat = wb["materialized"]
    assert mat["package"] == "组合包-测试甲" and mat["path"] == "community/组合包-测试甲"
    assert mat["selection_digest"] == doc["selection_digest"]
    assert mat["combo_digest"] == doc["result"]["combo_digest"] == mat["certificate_digest"]
    assert mat["registered"]["section02"] is True and mat["registered"]["domain_list"] is True
    assert mat["registered"]["protocols"] != ""
    assert "组合包-测试甲" in (repo / "verify.sh").read_text(encoding="utf-8")
    assert "组合包-测试甲" in (repo / "02_联动注册表.md").read_text(encoding="utf-8")
    assert "组合包-测试甲" in (repo / "desktop" / "src" / "core" / "registry.json").read_text(encoding="utf-8")
    files = [(repo / rel) for rel in res["paths"]]
    assert all(f.is_file() for f in files)
    want = cw.canonical_digest([{"path": rel, "sha256": hashlib.sha256((repo / rel).read_bytes()).hexdigest()} for rel in res["paths"]])
    assert mat["digest"] == want == res["package_digest"]
    assert {k: v for k, v in _tree(repo).items() if k.startswith("community/包甲/") or k.startswith("community/包乙/")} == src_before
    # 重开可读且再次 show fresh；rename 保持 materialized 状态/引用
    reopened = cw.show_workbench(data, repo, wb["id"])
    assert reopened["state"] == "materialized" and reopened["materialized"]["package"] == "组合包-测试甲"
    renamed = cw.save_workbench(data, repo, wb["id"], wb["revision"], name="物化后改名", confirm=True)
    assert renamed["state"] == "materialized" and renamed["materialized"]["package"] == "组合包-测试甲"
    # 不覆盖已有包：别的工作台取同名 -> NF-CWB-007，仓库不变
    other = cw.new_workbench(data, repo, "另一个", {"packs": ["包甲"]}, at="2026-12-16T00:02:00Z", confirm=True, nonce="m2")
    _compat_accept(data, repo, other["id"])
    snap = _tree(repo)
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.materialize_workbench(data, repo, other["id"], package_name="组合包-测试甲", confirm=True)
    assert ei.value.code == "NF-CWB-007" and _tree(repo) == snap
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.preview_materialize(data, repo, other["id"], package_name="坏 名字!")
    assert ei.value.code == "NF-CWB-007"


def test_materialize_failure_rolls_back_without_half_products(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    data = tmp_path / "data"
    doc = cw.new_workbench(data, repo, "回滚组合", {"packs": ["包甲", "包乙"]},
                           at="2026-12-16T00:00:00Z", confirm=True, nonce="rb")
    _compat_accept(data, repo, doc["id"])
    snap_repo = _tree(repo)
    snap_data = _tree(data)
    def boom(*a, **k):
        raise RuntimeError("injected register failure")
    monkeypatch.setattr(pc, "combo_register", boom)
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.materialize_workbench(data, repo, doc["id"], package_name="组合包-回滚", confirm=True)
    assert ei.value.code == "NF-CWB-008" and ei.value.result.get("rolled_back") is True
    assert not (repo / "community" / "组合包-回滚").exists(), "失败不得留下半成品目录"
    assert _tree(repo) == snap_repo, "登记文件/注册表/verify.sh 必须回滚到原字节"
    assert _tree(data) == snap_data, "失败不改工作台 revision"
    # 去掉注入后可重试成功（失败不是不可恢复）
    monkeypatch.undo()
    ok = cw.materialize_workbench(data, repo, doc["id"], package_name="组合包-回滚", confirm=True)
    assert ok["written"] == ok["files"] and (repo / "community" / "组合包-回滚").is_dir()


def test_materialize_component_only_selection_uses_extras(tmp_path):
    repo = _make_repo(tmp_path)
    data = tmp_path / "data"
    doc = cw.new_workbench(data, repo, "组件级组合", {"modules": ["包乙:M01"]},
                           at="2026-12-16T00:00:00Z", confirm=True, nonce="c1")
    # 包乙:M01 订阅 ev_a -> 闭包借入 包甲:M01（publisher）
    assert doc["state"] == "solved" and doc["result"]["usage"]["borrowed"]["modules"] >= 1
    _compat_accept(data, repo, doc["id"])
    pre = cw.preview_materialize(data, repo, doc["id"])
    assert pre["package"].startswith("组合包-") and pre["modules"] == 2
    res = cw.materialize_workbench(data, repo, doc["id"], package_name="组合包-组件级", confirm=True)
    proto = (repo / "community" / "组合包-组件级" / "protocol.yaml").read_text(encoding="utf-8")
    assert "包甲:M01" in proto and "包乙:M01" in proto
    cert = json.loads((repo / "community" / "组合包-组件级" / "outputs" / "COMBO_CERT.json").read_text(encoding="utf-8"))
    assert cert["packs"] == [] and cert["extra_modules"] == ["包乙:M01"]
    assert cert["digest"] == doc["result"]["certificate"]["digest"]


def _run_nf_app(*args):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO / "app" / "cli") + os.pathsep + env.get("PYTHONPATH", "")
    env.setdefault("PYTHONUTF8", "1")
    proc = subprocess.run([sys.executable, "-m", "nf_app", *args], cwd=str(REPO), env=env,
                          capture_output=True, text=True, timeout=300, encoding="utf-8", errors="replace")
    out = (proc.stdout or "").strip()
    try:
        envl = json.loads(out.splitlines()[-1]) if out else {}
    except ValueError:
        envl = {}
    return proc.returncode, envl, proc.stderr or ""


def _plan_and_inv():
    plan = {"schema": "nf-assembly-plan/2", "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
            "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                       "module": "mod-outline", "weight": 40, "inputs": ["SLT-01"], "outputs": ["outline"],
                       "inputs_digest": "a" * 64}],
            "modules": [{"id": "mod-outline", "version": "1.0.0"}], "assets": [], "slots": ["SLT-01"],
            "output": {"form": "md", "path": "result.md"},
            "fallback": {"on_failure": "abort", "max_retries": 0}, "settings": {"seed": 42},
            "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
            "digest": "3f" * 32}
    inv = {"schema": "nf-can-build-inventory/1", "source": "workbench-test", "packs": [],
           "modules": [{"id": "mod-outline", "version": "1.0.0", "provides": ["SLT-01"], "cost": 1}],
           "assets": [], "gates": [], "recipes": [{"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64}]}
    return plan, inv


def test_create_order_has_provenance_and_enters_can_build_and_dry_run(tmp_path):
    repo = _make_repo(tmp_path)
    data = tmp_path / "data"
    doc = cw.new_workbench(data, repo, "合成组合", {"packs": ["包甲", "包乙"]},
                           at="2026-12-16T00:00:00Z", confirm=True, nonce="o1")
    _compat_accept(data, repo, doc["id"])
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.create_order(data, repo, doc["id"], order_id="po_x-0001", confirm=False)
    assert ei.value.code == "NF-CWB-006" and not (data / "orders").exists()
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.create_order(data, repo, doc["id"], order_id="po_x-0001", confirm=True, patch={"combo_workbench": {}})
    assert ei.value.code == "NF-CWB-011"
    patch = {"inputs": [{"slot": "SLT-01", "uri": "a.md", "digest": "1" * 64, "kind": "file"}],
             "recipe": {"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64},
             "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}]}
    res = cw.create_order(data, repo, doc["id"], order_id="po_cwb-0001", patch=patch,
                          at="2026-12-16T00:01:00Z", confirm=True)
    order = res["order"]
    assert order["state"] == "draft" and order["runs"] == [] and order["revision"] == 1
    assert res["released"] is False and res["ran"] is False
    meta = order["combo_workbench"]
    assert meta["workbench_id"] == doc["id"] and meta["workbench_revision"] == 1
    assert meta["selection_digest"] == doc["selection_digest"]
    assert meta["combo_digest"] == doc["result"]["combo_digest"] == meta["certificate_digest"]
    assert meta["source_packs"] == sorted(["包甲", "包乙"]) and meta["extra_modules"] == [] and meta["extra_assets"] == []
    assert res["order_ref"]["order_id"] == "po_cwb-0001" and res["order_ref"]["revision"] == 1
    assert res["order_ref"]["address"] == "nf://order/po_cwb-0001@1"
    assert res["links"]["order"] == "nf://order/po_cwb-0001@1"
    # V6-07 链接真实可解析：nf://order/<id>@<rev> -> state=resolved, object.kind=order
    rc, envl, err = _run_nf_app("address", "resolve", "nf://order/po_cwb-0001@1", "--root", str(data), "--json")
    assert rc == 0 and envl.get("ok") is True, (envl, err)
    assert envl["result"]["state"] == "resolved" and envl["result"]["object"]["kind"] == "order"
    wb = res["workbench"]
    _ok_schema("nf-combo-workbench", wb)
    assert wb["revision"] == doc["revision"] + 1 and wb["state"] == "ordered"
    assert wb["order_ref"]["order_id"] == "po_cwb-0001"
    assert (data / "orders" / "po_cwb-0001.json").is_file()
    # 回看来源：order 指回工作台；工作台 order_ref 指回订单
    order_file = json.loads((data / "orders" / "po_cwb-0001.json").read_text(encoding="utf-8"))
    assert order_file["combo_workbench"]["workbench_id"] == doc["id"]
    # 既有 nf_app order show / can-build / dry-run 同一 order（V6-05 / V6-02）
    rc, envl, err = _run_nf_app("order", "show", "po_cwb-0001", "--root", str(data), "--json")
    assert rc == 0 and envl.get("ok") is True, (envl, err)
    assert envl["result"]["order"]["combo_workbench"]["combo_digest"] == doc["result"]["combo_digest"]
    plan, inv = _plan_and_inv()
    (tmp_path / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "inv.json").write_text(json.dumps(inv, ensure_ascii=False), encoding="utf-8")
    rc, envl, err = _run_nf_app("order", "can-build", "po_cwb-0001", "--root", str(data),
                                "--plan", str(tmp_path / "plan.json"), "--inventory", str(tmp_path / "inv.json"), "--json")
    assert rc == 0 and envl.get("ok") is True, (envl, err)
    cb = envl["result"]
    _ok_schema("nf-can-build", cb)
    assert cb["verdict"] == "can_build", cb.get("issues")
    assert cb["order_ref"]["order_id"] == "po_cwb-0001" and cb["order_ref"]["revision"] == 1
    rc, envl, err = _run_nf_app("order", "dry-run", "po_cwb-0001", "--root", str(data),
                                "--plan", str(tmp_path / "plan.json"), "--json")
    assert rc == 0 and envl.get("ok") is True, (envl, err)
    dry = envl["result"]
    _ok_schema("nf-dry-run", dry)
    assert dry["schema"] == "nf-dry-run/1" and dry["order_ref"]["order_id"] == "po_cwb-0001"
    # 缺件被拦：只建单不给 inputs/recipe/targets 的 draft -> can-build 不能 can_build
    doc2 = cw.new_workbench(data, repo, "缺件", {"packs": ["包甲"]}, at="2026-12-16T00:02:00Z", confirm=True, nonce="o2")
    _compat_accept(data, repo, doc2["id"])
    res2 = cw.create_order(data, repo, doc2["id"], order_id="po_cwb-0002", confirm=True)
    rc, envl, err = _run_nf_app("order", "can-build", "po_cwb-0002", "--root", str(data),
                                "--plan", str(tmp_path / "plan.json"), "--inventory", str(tmp_path / "inv.json"), "--json")
    assert rc == 0 and envl.get("ok") is True, (envl, err)
    assert envl["result"]["verdict"] in ("cannot_build", "unknown")
    assert envl["result"].get("blockers") or envl["result"].get("unknown"), "缺件必须显式列 blockers/unknown"
    # 合并 worker 失败时回滚订单文件：monkeypatch _commit_revision 抛错
    _compat_accept(data, repo, doc2["id"], at="2026-12-16T00:00:31Z")  # doc2 已因成功建单到 r2：需 r2 的 fresh 报告
    snap_orders = _tree(data / "orders")
    def boom(*a, **k):
        raise RuntimeError("injected workbench commit failure")
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(cw, "_commit_revision", boom)
    try:
        with pytest.raises(RuntimeError):
            cw.create_order(data, repo, doc2["id"], order_id="po_cwb-0003", confirm=True)
    finally:
        monkeypatch.undo()
    assert not (data / "orders" / "po_cwb-0003.json").exists()
    assert _tree(data / "orders") == snap_orders


# ------------------------------------------------------------------ S4: MCP / registry / consent
def test_mcp_registry_consent_same_digest(tmp_path, monkeypatch):
    sys.path.insert(0, str(REPO / "desktop" / "tests"))
    from core import mcp_ingress as ing
    from core import mcp_ops
    policy = {"require_consent_for_effects": True}
    gate = ing.Ingress(policy, side_effects=dict(mcp_ops.SIDE_EFFECTS))
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)
    def call(name, args, meta=None):
        params = {"name": name, "arguments": args}
        if meta:
            params["_meta"] = meta
        return rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
    tools = {t["name"]: t for t in rt.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})["result"]["tools"]}
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    reg_by = {e["name"]: e for e in reg["entries"]}
    manifest = {o["name"]: o for o in json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))["ops"]}
    read_names = ["combo-workbench-catalog", "combo-workbench-list", "combo-workbench-show",
                  "combo-workbench-solve", "combo-workbench-materialize-preview",
                  "combo-workbench-compat", "combo-workbench-compat-list", "combo-workbench-compat-show"]
    write_names = ["combo-workbench-save", "combo-workbench-materialize", "combo-workbench-create-order",
                   "combo-workbench-compat-save", "combo-workbench-compat-ack"]
    for name in read_names + write_names:
        assert name in tools and name in reg_by and name in manifest, name
        assert reg_by[name]["surfaces"]["mcp"]["tool"] == name
        if name in read_names:
            assert reg_by[name]["side_effect"] == "none" and manifest[name]["side_effect"] == "none"
            assert reg_by[name]["consent_required"] is False and tools[name]["annotations"]["readOnlyHint"] is True
        else:
            assert reg_by[name]["side_effect"] == "fs_write" and manifest[name]["side_effect"] == "fs_write"
            assert reg_by[name]["capability"] == "edit" and reg_by[name]["consent_required"] is True
            assert tools[name]["annotations"]["readOnlyHint"] is False
    assert set(cw.PY_OPS) == set(read_names + write_names)
    assert tools["combo-workbench-list"]["inputSchema"] == reg_by["combo-workbench-list"]["input_schema"]
    # 只读 catalog：MCP == Python 核心 == 同一结果
    got = call("combo-workbench-catalog", {"query": "视觉"})
    assert "result" in got, got
    assert got["result"]["structuredContent"] == cw.run_op("combo-workbench-catalog", {"query": "视觉"})
    # solve same digest as CLI/core
    sel_args = {"packs": ["大语言模型域包", "视觉模型域包"], "modules": [], "assets": []}
    ms = call("combo-workbench-solve", sel_args)["result"]["structuredContent"]
    assert cw.solve(REPO, selection=sel_args)["selection_digest"] == ms["selection_digest"]
    assert ms["result"]["combo_digest"] == cw.project(REPO, sel_args)["result"]["combo_digest"]
    # 写：无 consent 被 ingress 拒；有 consent 无 grant -> NF-AUTH-001；有 grant -> 成功；同一 digest
    data = tmp_path / "data"
    save_args = {"root": str(data), "name": "MCP 工作台", "packs": ["大语言模型域包"],
                 "modules": [], "assets": [], "confirm": True, "at": "2026-12-16T00:00:00Z", "nonce": "mcp1"}
    denied = call("combo-workbench-save", save_args)
    assert denied["error"]["code"] == -32602 and "consent" in denied["error"]["message"]
    assert not data.exists()
    monkeypatch.delenv("NF_CAPABILITY_GRANT", raising=False)
    no_grant = call("combo-workbench-save", save_args, meta={"consent": True})
    assert no_grant["error"]["code"] == -32602 and "NF-AUTH-001" in no_grant["error"]["message"]
    grant = tmp_path / "grant.json"
    grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                 "actor": {"kind": "human", "id": "tester"},
                                 "granted": ["edit"], "denied": []}), encoding="utf-8")
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(grant))
    ok = call("combo-workbench-save", save_args, meta={"consent": True})
    assert "result" in ok, ok
    doc = ok["result"]["structuredContent"]
    _ok_schema("nf-combo-workbench", doc)
    assert doc["state"] == "solved"
    cli_doc = cw.show_workbench(data, REPO, doc["id"])
    assert cli_doc["selection_digest"] == doc["selection_digest"]
    assert cli_doc["result"]["combo_digest"] == doc["result"]["combo_digest"]
    # nf_op 只放行只读 op；只读 workbench op 经 nf_op 同结果
    nop = call("nf_op", {"op": "combo-workbench-show", "payload": {"root": str(data), "workbench_id": doc["id"]}})
    assert nop["result"]["structuredContent"]["ok"] is True
    assert nop["result"]["structuredContent"]["result"]["selection_digest"] == doc["selection_digest"]
    write_via_nf_op = call("nf_op", {"op": "combo-workbench-save", "payload": save_args})
    assert write_via_nf_op["error"]["code"] == -32602 and "side_effect" in write_via_nf_op["error"]["message"]
    # V6-15：MCP 读 compat（只读，经 nf_op 也可）→ 写 compat-save/compat-ack 需 consent+grant → 建单门吃 fresh 报告
    cgen = call("combo-workbench-compat", {"root": str(data), "repo": str(REPO), "workbench_id": doc["id"]})
    assert "result" in cgen, cgen
    crev = cgen["result"]["structuredContent"]
    assert crev["schema"] == "nf-combo-compat/1" and crev["state"] == "warn" and crev["summary"]["hard"] == 0
    assert crev["summary"]["soft"] >= 1
    ncompat = call("nf_op", {"op": "combo-workbench-compat", "payload": {"root": str(data), "repo": str(REPO), "workbench_id": doc["id"]}})
    assert ncompat["result"]["structuredContent"]["ok"] is True
    assert ncompat["result"]["structuredContent"]["result"]["report_digest"] == crev["report_digest"]
    denied_save = call("combo-workbench-compat-save", {"root": str(data), "workbench_id": doc["id"], "confirm": True})
    assert denied_save["error"]["code"] == -32602 and "consent" in denied_save["error"]["message"]
    cs = call("combo-workbench-compat-save", {"root": str(data), "repo": str(REPO), "workbench_id": doc["id"],
                                               "confirm": True, "at": "2026-12-16T00:00:40Z"}, meta={"consent": True})
    assert "result" in cs, cs
    csaved = cs["result"]["structuredContent"]
    assert csaved["id"] == crev["id"] and csaved["report_digest"] == crev["report_digest"]
    # 未 ack 时建单被 NF-CC-005 拒（不建单）
    order_args = {"root": str(data), "workbench_id": doc["id"], "order_id": "po_mcp-0001",
                  "confirm": True, "at": "2026-12-16T00:01:00Z"}
    blocked = call("combo-workbench-create-order", order_args, meta={"consent": True})
    assert blocked["error"]["code"] == -32602 and "NF-CC-005" in blocked["error"]["message"], blocked
    assert not (data / "orders" / "po_mcp-0001.json").exists()
    for f in csaved["findings"]:
        if f["severity"] == "soft":
            ar = call("combo-workbench-compat-ack", {"root": str(data), "repo": str(REPO), "report_id": csaved["id"],
                                                      "finding_id": f["id"], "by": "mcp-tester", "confirm": True,
                                                      "at": "2026-12-16T00:00:50Z"}, meta={"consent": True})
            assert "result" in ar, ar
    cshow = call("combo-workbench-compat-show", {"root": str(data), "repo": str(REPO), "report_id": csaved["id"]})
    assert cshow["result"]["structuredContent"]["state"] == "ok"
    # MCP 建单（同 consent/grant）与 CLI 同 digest；report_id 走同一门并进入 order.combo_workbench.compat
    order_args = {**order_args, "report_id": csaved["id"]}
    mo = call("combo-workbench-create-order", order_args, meta={"consent": True})
    assert "result" in mo, mo
    body = mo["result"]["structuredContent"]
    assert body["order"]["state"] == "draft"
    assert body["combo_workbench"]["combo_digest"] == doc["result"]["combo_digest"]
    assert body["combo_workbench"]["compat"]["report_digest"] == csaved["report_digest"]
    assert body["combo_workbench"]["compat"]["acks"]
    assert body["links"]["order"] == "nf://order/po_mcp-0001@1"
    assert cw.show_workbench(data, REPO, doc["id"])["state"] == "ordered"


# ------------------------------------------------------------------ S5: CLI + performance
def _run_nf_cli(*args):
    env = os.environ.copy(); env["PYTHONUTF8"] = "1"
    proc = subprocess.run([sys.executable, "scripts/nf.py", *args], cwd=str(REPO), env=env,
                          capture_output=True, text=True, timeout=300, encoding="utf-8", errors="replace")
    out = (proc.stdout or "").strip()
    try:
        js = json.loads(out) if out else None
    except ValueError:
        js = None
    return proc.returncode, js, proc.stderr or ""


def test_cli_workbench_end_to_end_json(tmp_path):
    repo = _make_repo(tmp_path)
    data = str(tmp_path / "data")
    rc, js, err = _run_nf_cli("combine", "workbench", "catalog", "--query", "包甲", "--repo", str(repo), "--json")
    assert rc == 0 and js["schema"] == "nf-combo-workbench-catalog/1" and js["counts"]["packs"] == 1, (js, err)
    rc, js, err = _run_nf_cli("combine", "workbench", "new", "--name", "CLI 工作台", "--packs", "包甲,包乙",
                              "--repo", str(repo), "--root", data, "--confirm", "--at", "2026-12-16T00:00:00Z",
                              "--nonce", "cli1", "--json")
    assert rc == 0 and js["schema"] == "nf-combo-workbench/1" and js["state"] == "solved", (js, err)
    wid = js["id"]
    # V6-15 CLI：compat-save → soft ack → compat-check（fresh 且 ok 才 exit 0）
    rc, csave, err = _run_nf_cli("combine", "workbench", "compat-save", wid, "--repo", str(repo), "--root", data,
                                 "--confirm", "--at", "2026-12-16T00:00:10Z", "--json")
    assert rc == 0 and csave["schema"] == "nf-combo-compat/1" and csave["state"] == "warn", (csave, err)
    assert csave["summary"]["hard"] == 0 and csave["summary"]["soft"] >= 2
    assert csave["summary"]["can_materialize"] is False
    rc, chk, err = _run_nf_cli("combine", "workbench", "compat-check", csave["id"], "--repo", str(repo), "--root", data, "--json")
    assert rc == 1 and chk["state"] == "warn" and chk["fresh"] is True, (chk, err)
    for f in csave["findings"]:
        if f["severity"] == "soft":
            rc, acked, err = _run_nf_cli("combine", "workbench", "compat-ack", csave["id"], "--finding", f["id"],
                                         "--by", "cli-tester", "--confirm", "--at", "2026-12-16T00:00:11Z",
                                         "--repo", str(repo), "--root", data, "--json")
            assert rc == 0, (acked, err)
    assert acked["state"] == "ok" and acked["summary"]["can_materialize"] is True
    rc, chk, err = _run_nf_cli("combine", "workbench", "compat-check", csave["id"], "--repo", str(repo), "--root", data, "--json")
    assert rc == 0 and chk["state"] == "ok", (chk, err)
    rc, clist, err = _run_nf_cli("combine", "workbench", "compat-list", "--repo", str(repo), "--root", data, "--json")
    assert rc == 0 and clist["schema"] == "nf-combo-compat-list/1" and clist["count"] == 1, (clist, err)
    rc, shown, err = _run_nf_cli("combine", "workbench", "show", wid, "--repo", str(repo), "--root", data, "--json")
    assert rc == 0 and shown["revision"] == 1 and shown["freshness"]["fresh"] is True, (shown, err)
    assert shown["selection_digest"] == js["selection_digest"] and shown["result"]["combo_digest"] == js["result"]["combo_digest"]
    # expected_revision 冲突：JSON 错误体 + exit 1（不改文件）
    rc, bad, err = _run_nf_cli("combine", "workbench", "edit", wid, "--expected-revision", "9", "--name", "x",
                               "--repo", str(repo), "--root", data, "--confirm", "--json")
    assert rc == 1 and bad["ok"] is False and bad["error"]["code"] == "NF-CWB-002" and bad["exit"] == 1, (bad, err)
    rc, bad2, err = _run_nf_cli("combine", "workbench", "new", "--name", "x", "--packs", "包甲",
                                "--repo", str(repo), "--root", data, "--json")
    assert rc == 2 and bad2["ok"] is False and bad2["error"]["code"] == "NF-CWB-006", (bad2, err)
    rc, solved, err = _run_nf_cli("combine", "workbench", "solve", "--packs", "包甲", "--modules", "不存在:M99",
                                  "--repo", str(repo), "--json")
    assert rc == 0 and solved["schema"] == "nf-combo-workbench-solve/1" and solved["legal"] is False, (solved, err)
    assert any(g["kind"] == "unknown_module" for g in solved["result"]["gaps"])
    rc, pre, err = _run_nf_cli("combine", "workbench", "materialize", wid, "--repo", str(repo), "--root", data, "--json")
    assert rc == 0 and pre["schema"] == "nf-combo-workbench-materialize/1" and pre["dry_run"] is True, (pre, err)
    assert not (repo / "community" / pre["package"]).exists()
    rc, res, err = _run_nf_cli("combine", "workbench", "materialize", wid, "--write", "--confirm",
                               "--package-name", "组合包-CLI测试", "--repo", str(repo), "--root", data,
                               "--report", csave["id"], "--json")
    assert rc == 0 and res["dry_run"] is False and (repo / "community" / "组合包-CLI测试").is_dir(), (res, err)
    assert res["compat"]["report_digest"] == csave["report_digest"] and res["compat"]["acks"]
    assert res["materialized"]["compat"]["report_id"] == csave["id"]
    # 物化产出新 revision（r2）：旧报告 stale；create-order 需要 r2 的新 fresh 报告
    rc, csave2, err = _run_nf_cli("combine", "workbench", "compat-save", wid, "--repo", str(repo), "--root", data,
                                  "--confirm", "--at", "2026-12-16T00:00:20Z", "--json")
    assert rc == 0 and csave2["workbench_ref"]["workbench_revision"] == 2 and csave2["id"] != csave["id"], (csave2, err)
    rc, stalechk, err = _run_nf_cli("combine", "workbench", "compat-check", csave["id"], "--repo", str(repo), "--root", data, "--json")
    assert rc == 1 and stalechk["state"] == "stale" and stalechk["fresh"] is False, (stalechk, err)
    for f in csave2["findings"]:
        if f["severity"] == "soft":
            rc, acked2, err = _run_nf_cli("combine", "workbench", "compat-ack", csave2["id"], "--finding", f["id"],
                                          "--by", "cli-tester", "--confirm", "--at", "2026-12-16T00:00:21Z",
                                          "--repo", str(repo), "--root", data, "--json")
            assert rc == 0, (acked2, err)
    rc, order, err = _run_nf_cli("combine", "workbench", "create-order", wid, "--order-id", "po_cli-0001",
                                 "--repo", str(repo), "--root", data, "--confirm", "--json")
    assert rc == 0 and order["schema"] == "nf-combo-workbench-order/1", (order, err)
    assert order["order"]["state"] == "draft" and order["links"]["order"] == "nf://order/po_cli-0001@1"
    assert order["combo_workbench"]["compat"]["report_digest"] == csave2["report_digest"]
    assert (Path(data) / "orders" / "po_cli-0001.json").is_file()
    rc, lst, err = _run_nf_cli("combine", "workbench", "list", "--root", data, "--json")
    assert rc == 0 and lst["schema"] == "nf-combo-workbench-list/1" and lst["count"] == 1, (lst, err)
    # edit/save: expected_revision 正确 -> 新 revision；旧 revision 可读
    rc, saved, err = _run_nf_cli("combine", "workbench", "edit", wid, "--expected-revision", "3",
                                 "--name", "CLI 改名", "--repo", str(repo), "--root", data, "--confirm", "--json")
    assert rc == 0 and saved["revision"] == 4 and saved["selection_digest"] == js["selection_digest"], (saved, err)
    rc, old, err = _run_nf_cli("combine", "workbench", "show", wid, "--revision", "3", "--repo", str(repo), "--root", data, "--json")
    assert rc == 0 and old["revision"] == 3 and old["name"] != "CLI 改名", (old, err)


def test_performance_budget_warm(tmp_path):
    # 候选目录 + 本地过滤（反馈 ≤ 50ms/次）；求解 p95 ≤ 300ms；保存/重开 ≤100ms；物化预览 ≤1s
    cat = cw.catalog(REPO)
    packs = [p["name"] for p in cat["packs"]]
    query = "视觉"
    times = []
    for _ in range(50):
        t0 = time.perf_counter()
        _ = [p for p in cat["packs"] if query in p["name"].lower()]
        _ = [m for m in cat["modules"] if query in m["id"].lower() or query in m["pack"].lower()]
        _ = [a for a in cat["assets"] if query in a["spec"].lower()]
        times.append((time.perf_counter() - t0) * 1000)
    filter_p95 = sorted(times)[int(0.95 * len(times)) - 1]
    assert filter_p95 <= 50, filter_p95
    # 预热引擎画像/契约缓存；再用互不相同的选择集测 p95（每次都真算证书）
    cw.solve(REPO, selection={"packs": packs[:2]})
    times = []
    seen = set()
    for i in range(2, 62, 2):
        sel = {"packs": sorted([packs[i % len(packs)], packs[(i + 1) % len(packs)]])}
        key = tuple(sel["packs"])
        if key in seen:
            continue
        seen.add(key)
        t0 = time.perf_counter()
        out = cw.solve(REPO, selection=sel)
        times.append((time.perf_counter() - t0) * 1000)
        assert out["result"]["certificate"]["schema"] == "nf-combo/1"
    solve_p95 = sorted(times)[int(0.95 * len(times)) - 1]
    assert solve_p95 <= 300, (solve_p95, len(times))
    root = tmp_path / "data"
    doc = cw.new_workbench(root, REPO, "性能", {"packs": packs[:2]}, at="2026-12-16T00:00:00Z", confirm=True, nonce="pf")
    save_times = []
    for i in range(10):
        t0 = time.perf_counter()
        doc = cw.save_workbench(root, REPO, doc["id"], doc["revision"], name="性能%d" % i, confirm=True)
        save_times.append((time.perf_counter() - t0) * 1000)
    show_times = []
    for _ in range(10):
        t0 = time.perf_counter()
        cw.show_workbench(root, REPO, doc["id"])
        show_times.append((time.perf_counter() - t0) * 1000)
    prev_times = []
    for _ in range(5):
        t0 = time.perf_counter()
        cw.preview_materialize(root, REPO, doc["id"])
        prev_times.append((time.perf_counter() - t0) * 1000)
    save_p95 = sorted(save_times)[int(0.95 * len(save_times)) - 1]
    show_p95 = sorted(show_times)[int(0.95 * len(show_times)) - 1]
    prev_p95 = sorted(prev_times)[int(0.95 * len(prev_times)) - 1]
    print("PERF filter_p95_ms=%.3f solve_p95_ms=%.3f save_p95_ms=%.3f show_p95_ms=%.3f preview_p95_ms=%.3f n_solve=%d" % (
        filter_p95, solve_p95, save_p95, show_p95, prev_p95, len(times)))
    assert save_p95 <= 100 and show_p95 <= 100 and prev_p95 <= 1000, (save_p95, show_p95, prev_p95)
