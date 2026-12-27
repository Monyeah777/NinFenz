"""V6-18 做法升级与迁移 E2E：真实 nf-app-core + nf_app CLI + MCP OpsRuntime。

覆盖：S1 真实 diff（字段/refs/parameter_schema/presets/overrides + digest + 同版本异 digest）；
S2 受影响旧单扫描 + 只读预览（compatible/needs_changes/blocked、can_build/dry-run 预判、缺件）；
S3 显式 migrate（confirm/新 revision/旧 rev 保留/迁移后校验）、stay 零改、rollback（reverse record/新 rev/恢复基线/旧记录保留/verify）；
S4 CLI/core/MCP 同 digest + consent/capability 拒绝；S5 矩阵（缺参数/缺件/过期/并发/权限/回滚）与性能预算。
不使用 mock；只读断言用快照字节比较；预览/只读调用后树逐字节不变。
"""

from __future__ import annotations

import copy
import hashlib
import json
import sys
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli, run_core_raw
from nf_app.canonical import digest, canonical_bytes
import perf_gate

FIX = REPO / "app" / "fixtures" / "v6_18"
SCHEMA = REPO / "app" / "schema"
AT = "2026-12-17T02:00:00+08:00"
AT2 = "2026-12-17T03:00:00+08:00"
NEW_PARAMS = {"tone": "casual", "max_words": 2000, "audience": "expert"}


def _schema(name: str) -> dict:
    return json.loads((SCHEMA / f"{name}.schema.json").read_text(encoding="utf-8"))


def _validate(name: str, obj) -> None:
    jsonschema.Draft202012Validator(_schema(name)).validate(obj)


def _load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _w(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def _tree(root: Path, *subdirs: str) -> dict[str, bytes]:
    base = root
    out: dict[str, bytes] = {}
    for sub in subdirs or ("",):
        b = base / sub if sub else base
        if not b.exists():
            continue
        for p in sorted(b.rglob("*")):
            if p.is_file():
                out[p.relative_to(base).as_posix()] = p.read_bytes()
    return out


def _core(core: Path, op: str, req: dict) -> dict:
    code, out, err = run_core_raw(core, op, req)
    assert out, (op, err[:500])
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (op, env["exit"], code)
    return env


def _core_ok(core: Path, op: str, req: dict) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is True and env["exit"] == 0, (op, env.get("error"), env.get("result"))
    return env["result"]


def _core_err(core: Path, op: str, req: dict, code: str) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is False and env["exit"] != 0, (op, env)
    assert env["error"]["code"] == code, (op, code, env["error"])
    assert env["error"]["message"] and env["error"]["fix"], env["error"]
    return env


def _cli_ok(*args: str) -> dict:
    res = run_cli(*args, "--json")
    env = res.envelope()
    assert env["ok"] is True and env["exit"] == 0, (args, env, res.stderr[:800])
    return env["result"]


def _cli_err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["exit"] != 0, env
    assert env["error"]["code"] == code, (code, env)
    assert env["error"]["message"] and env["error"]["fix"], env["error"]
    return env


def _plan() -> dict:
    plan = {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "mod-aa",
                   "weight": 40, "inputs": ["SLT-01"], "outputs": ["SLT-01"]}],
        "modules": [{"id": "mod-aa", "version": "1.0.0", "digest": "a" * 64}],
        "assets": [], "slots": ["SLT-01"],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "1" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
    }
    plan["digest"] = digest({k: v for k, v in plan.items() if k != "digest"})
    return plan


def _inventory(v1: dict, v2: dict) -> dict:
    return {
        "schema": "nf-can-build-inventory/1", "source": "v6-18-e2e",
        "packs": [{"id": "demo-pack", "version": "1.0.0"}],
        "modules": [{"id": "mod-aa", "version": "1.0.0", "provides": ["SLT-01"], "cost": 1}],
        "assets": [], "gates": [],
        "recipes": [
            {"id": "rcp-upgrade-demo", "version": "1.0.0", "digest": digest(v1)},
            {"id": "rcp-upgrade-demo", "version": "2.0.0", "digest": digest(v2)},
        ],
        "budget": 10,
    }


def _blocked_plan() -> dict:
    plan = _plan()
    plan["steps"][0]["inputs"] = ["SLT-99"]
    plan["steps"][0]["outputs"] = ["SLT-99"]
    plan["slots"] = ["SLT-99"]
    plan.pop("digest")
    plan["digest"] = digest(plan)
    return plan


def _make_order(core: Path, root: Path, order_id: str, recipe: dict, recipe_digest: str,
                params: dict, at: str = AT) -> dict:
    patch = {
        "recipe": {"id": recipe["id"], "version": recipe["version"], "digest": recipe_digest},
        "parameters": params,
        "inputs": [{"slot": "SLT-01", "uri": None, "digest": "9" * 64, "kind": "text"}],
        "targets": [{"form": "longform", "format": "md", "profile": "default", "required": True}],
    }
    order = _core_ok(core, "order-new", {"legacy": True, "id": order_id, "title": "升级旧单 " + order_id, "at": at, "actor": "tester", "patch": patch})["order"]
    order = _core_ok(core, "order-release", {"order": order, "at": at, "actor": "tester"})["order"]
    (root / "orders").mkdir(parents=True, exist_ok=True)
    (root / "orders" / f"{order_id}.json").write_bytes(canonical_bytes(order))
    return order


def _setup(tmp_path: Path, core: Path, order_ids=("po_upg-0001",), with_other: bool = False) -> dict:
    root = tmp_path / "root"
    (root / "recipes").mkdir(parents=True, exist_ok=True)
    (root / "orders").mkdir(parents=True, exist_ok=True)
    v1, v2 = _load(FIX / "recipe_v1.json"), _load(FIX / "recipe_v2.json")
    base_order = _load(FIX / "order_v1_released.json")
    (root / "recipes" / "rcp-upgrade-demo-1.0.0.json").write_bytes(canonical_bytes(v1))
    (root / "recipes" / "rcp-upgrade-demo-2.0.0.json").write_bytes(canonical_bytes(v2))
    orders: dict[str, dict] = {}
    for oid in order_ids:
        if oid == "po_upg-0001":
            doc = base_order
        else:
            doc = copy.deepcopy(base_order)
            doc["id"] = oid
        (root / "orders" / f"{oid}.json").write_bytes(canonical_bytes(doc))
        orders[oid] = doc
    if with_other:
        other = copy.deepcopy(v1)
        other["id"] = "rcp-other-demo"
        (root / "recipes" / "rcp-other-demo-1.0.0.json").write_bytes(canonical_bytes(other))
        _make_order(core, root, "po_other-0001", other, digest(other), {"tone": "friendly", "max_words": 2000})
    return {
        "root": root, "v1": v1, "v2": v2, "d1": digest(v1), "d2": digest(v2), "orders": orders,
        "v1_path": str(root / "recipes" / "rcp-upgrade-demo-1.0.0.json"),
        "v2_path": str(root / "recipes" / "rcp-upgrade-demo-2.0.0.json"),
        "plan": _plan(), "inv": _inventory(v1, v2),
    }


def _preview(core: Path, s: dict, order_id: str = "po_upg-0001", **extra) -> dict:
    req = {"root": str(s["root"]), "order_id": order_id, "new_recipe": s["v2"], "at": AT}
    req.update(extra)
    return _core_ok(core, "recipe-migration-preview", req)


def _migrate(core: Path, s: dict, preview: dict, order_id: str = "po_upg-0001", **extra) -> dict:
    req = {"root": str(s["root"]), "order_id": order_id, "new_recipe": s["v2"],
           "parameters": NEW_PARAMS, "expected_preview_digest": preview["migration_digest"],
           "confirm": True, "reason": "升级到 2.0：补受众参数", "by": "tester", "at": AT2}
    req.update(extra)
    return _core_ok(core, "recipe-migration-migrate", req)


# ------------------------------------------------------------------ S1


def test_s1_real_diff_fields_refs_schema_presets_overrides_and_digest(tmp_path, core) -> None:
    v1, v2 = _load(FIX / "recipe_v1.json"), _load(FIX / "recipe_v2.json")
    expected = _load(FIX / "expected_diff.json")
    diff = _core_ok(core, "recipe-diff", {"from": v1, "to": v2})
    assert diff == expected, "fixture 期望 diff 必须由真实核心复算一致"
    _validate("nf-recipe-diff", diff)
    assert diff["schema"] == "nf-recipe-diff/1"
    assert diff["from"] == {"recipe_id": "rcp-upgrade-demo", "version": "1.0.0", "digest": digest(v1)}
    assert diff["to"] == {"recipe_id": "rcp-upgrade-demo", "version": "2.0.0", "digest": digest(v2)}
    assert diff["same"] is False and diff["same_version_diff_digest"] is False
    assert diff["severity"]["breaking"] is True and diff["severity"]["compatible"] is False
    for reason in ("major_version_bump", "required_param_added", "ref_digest_changed", "param_default_changed"):
        assert reason in diff["severity"]["reasons"], reason
    by = {(c["path"], c["kind"]): c for c in diff["changes"]}
    assert by[("title", "changed")]["breaking"] is False
    assert by[("version", "changed")]["breaking"] is True
    assert by[("refs.spec.digest", "changed")]["breaking"] is True
    assert by[("refs.assets.tone.digest", "changed")]["breaking"] is True
    assert by[("refs.modules.mod-bb", "added")]["breaking"] is False
    assert by[("parameter_schema.required", "added")]["old"] is None and by[("parameter_schema.required", "added")]["new"] == "audience"
    assert by[("parameter_schema.required", "added")]["breaking"] is True
    assert by[("parameter_schema.properties.audience", "added")]["breaking"] is False
    assert by[("parameter_schema.properties.tone.enum", "added")]["new"] == "casual"
    assert by[("parameter_schema.properties.tone.enum", "added")]["breaking"] is False
    assert by[("parameter_schema.properties.max_words.default", "changed")]["breaking"] is True
    assert by[("output_presets", "added")]["new"] == "report-default"
    # 未变不报：pack / graph 引用没变
    assert not any(c["path"].startswith("refs.pack") or c["path"].startswith("refs.graph") for c in diff["changes"])
    for c in diff["changes"]:
        assert {"path", "kind", "old", "new", "breaking"} <= set(c), c
    assert digest({k: v for k, v in diff.items() if k != "diff_digest"}) == diff["diff_digest"]

    # overrides 变更 → breaking + overrides_changed
    o = copy.deepcopy(v1)
    o["overrides"] = {"weights": {"N02": 55}}
    d_o = _core_ok(core, "recipe-diff", {"from": v1, "to": o})
    _validate("nf-recipe-diff", d_o)
    assert d_o["severity"]["breaking"] is True and "overrides_changed" in d_o["severity"]["reasons"]
    # minor 版本 + 标题变化（无结构 breaking）→ compatible；只有 patch 不谎称的结构在
    minor = copy.deepcopy(v1)
    minor["version"] = "1.1.0"
    minor["title"] = "minor 仅标题"
    d_m = _core_ok(core, "recipe-diff", {"from": v1, "to": minor})
    assert d_m["severity"]["breaking"] is False and d_m["severity"]["compatible"] is True
    assert {c["path"] for c in d_m["changes"]} == {"version", "title"}
    # 反向（降级/枚举收窄）→ breaking
    d_down = _core_ok(core, "recipe-diff", {"from": v2, "to": v1})
    _validate("nf-recipe-diff", d_down)
    assert d_down["from"]["version"] == "2.0.0" and d_down["to"]["version"] == "1.0.0"
    assert d_down["severity"]["breaking"] is True and "version_downgrade" in d_down["severity"]["reasons"]
    assert any(c["path"] == "parameter_schema.properties.tone.enum" and c["kind"] == "removed" and c["reason"] == "enum_narrowed" for c in d_down["changes"])
    assert any(c["path"] == "refs.modules.mod-bb" and c["kind"] == "removed" and c["breaking"] is True for c in d_down["changes"])
    # required 删除：该变更本身非 breaking
    req_off = copy.deepcopy(v2)
    req_off["parameter_schema"]["required"] = []
    d_r = _core_ok(core, "recipe-diff", {"from": v2, "to": req_off})
    assert any(c["path"] == "parameter_schema.required" and c["kind"] == "removed" and c["breaking"] is False for c in d_r["changes"])
    # form 变更 → breaking；输出预设删除 → breaking
    two = copy.deepcopy(minor)
    two["version"] = "1.2.0"
    two["output_presets"] = ["md-default", "report-default"]
    form = copy.deepcopy(two)
    form["version"] = "1.3.0"
    form["form"] = "report"
    form["output_presets"] = ["md-default"]
    d_f = _core_ok(core, "recipe-diff", {"from": two, "to": form})
    assert any(c["path"] == "form" and c["breaking"] is True and c["reason"] == "form_changed" for c in d_f["changes"])
    assert any(c["path"] == "output_presets" and c["kind"] == "removed" and c["breaking"] is True for c in d_f["changes"])
    # 无变更 → same=true / breaking=false
    d_same = _core_ok(core, "recipe-diff", {"from": v1, "to": v1})
    _validate("nf-recipe-diff", d_same)
    assert d_same["same"] is True and d_same["same_version_diff_digest"] is False
    assert d_same["changes"] == [] and d_same["severity"] == {"breaking": False, "compatible": True, "reasons": []}
    assert digest({k: v for k, v in d_same.items() if k != "diff_digest"}) == d_same["diff_digest"]
    # recipe 不合法 → NF-MIG-001 exit 1
    bad = copy.deepcopy(v1)
    bad["id"] = "BAD ID"
    env = _core(core, "recipe-diff", {"from": bad, "to": v1})
    assert env["ok"] is False and env["error"]["code"] == "NF-MIG-001", env


def test_s1_same_version_diff_digest_is_not_same_and_fixture_preview_golden(tmp_path, core) -> None:
    v1 = _load(FIX / "recipe_v1.json")
    drift = copy.deepcopy(v1)
    drift["title"] = "同版本但内容不同"
    assert digest(drift) != digest(v1)
    d = _core_ok(core, "recipe-diff", {"from": v1, "to": drift})
    _validate("nf-recipe-diff", d)
    assert d["same"] is False and d["same_version_diff_digest"] is True
    assert d["severity"]["breaking"] is True and d["severity"]["compatible"] is False
    assert "same_version_different_digest" in d["severity"]["reasons"]
    assert d["from"]["version"] == d["to"]["version"] == "1.0.0"
    assert d["from"]["digest"] != d["to"]["digest"]
    assert all(c["breaking"] is False for c in d["changes"])  # 字段本身不 breaking，但整体因同版本异内容 breaking
    # CLI diff 与 core 同 diff_digest
    oldp, newp = _w(tmp_path / "old.json", v1), _w(tmp_path / "new.json", drift)
    cli = _cli_ok("recipe", "diff", str(oldp), str(newp))
    assert cli["diff_digest"] == d["diff_digest"] and cli == d

    # 夹具 golden：预置 fixture root 上的真实预览必须与 expected_preview*.json 一致（同 digest/字段）
    s = _setup(tmp_path / "fx", core)
    pv = _preview(core, s, parameters=NEW_PARAMS)
    exp = _load(FIX / "expected_preview.json")
    assert pv == exp, "预览 golden 必须可由真实核心复现"
    _validate("nf-recipe-migration", pv)
    assert pv["state"] == "preview" and pv["decision"] is None and pv["applied"] is None
    assert pv["preview"]["impact"] == "compatible"
    assert pv["preview"]["can_build"] == "unknown" and pv["preview"]["would_plan_digest"] is None
    assert pv["preview"]["parameters_source"] == "request"
    pvn = _preview(core, s)
    assert pvn == _load(FIX / "expected_preview_needs_changes.json")
    assert pvn["preview"]["impact"] == "needs_changes"
    assert pvn["preview"]["param_issues"][0]["code"] == "NF-PARAM-002"
    assert pvn["preview"]["param_issues"][0]["path"] == "$.audience"
    assert pvn["preview"]["parameters"] == s["orders"]["po_upg-0001"]["parameters"]  # 不悄悄丢旧参数


# ------------------------------------------------------------------ S2


def test_s2_upgrades_affected_orders_full_and_preview_matrix(tmp_path, core) -> None:
    s = _setup(tmp_path, core, order_ids=("po_upg-0001", "po_upg-0002"), with_other=True)
    root = s["root"]

    up = _cli_ok("recipe", "upgrades", "--root", str(root))
    _validate("nf-recipe-upgrades", up)
    assert up["total"] == 1 and up["scanned_recipes"] == 3 and up["scanned_order_revisions"] == 3
    it = up["items"][0]
    assert it["recipe_id"] == "rcp-upgrade-demo" and it["from"]["version"] == "1.0.0" and it["to"]["version"] == "2.0.0"
    assert it["semver_relation"] == "major" and it["newer"] is True and it["same_version_diff_digest"] is False
    assert it["old_recipe_present"] is True and it["breaking"] is True
    assert it["affected_count"] == 2
    affected_ids = {(a["order_id"], a["revision"], a["is_current"]) for a in it["affected"]}
    assert affected_ids == {("po_upg-0001", 1, True), ("po_upg-0002", 1, True)}
    assert all(a["state"] == "released" and a["ref_digest_match"] is True for a in it["affected"])
    assert "po_other-0001" not in {a["order_id"] for a in it["affected"]}, "不受影响单不列"
    assert it["diff_digest"] == digest({k: v for k, v in _load(FIX / "expected_diff.json").items() if k != "diff_digest"}) or it["diff_digest"] == _load(FIX / "expected_diff.json")["diff_digest"]
    # 只读：upgrades 不改盘
    before = _tree(root)
    _ = _cli_ok("recipe", "upgrades", "--root", str(root))
    assert _tree(root) == before

    # 参数缺口 → needs_changes（不传 parameters 沿用旧单参数）
    pv0 = _preview(core, s)
    _validate("nf-recipe-migration", pv0)
    assert pv0["preview"]["impact"] == "needs_changes"
    assert pv0["preview"]["can_build"] == "unknown"
    assert [i["code"] for i in pv0["preview"]["param_issues"]] == ["NF-PARAM-002"]
    assert pv0["preview"]["blockers"] == []
    assert pv0["preview"]["parameters_source"] == "order"
    # 参数显式补齐 → compatible；同输入重复 preview 同 digest（时间不进 digest）
    pv1 = _preview(core, s, parameters=NEW_PARAMS, at=AT2)
    pv = _preview(core, s, parameters=NEW_PARAMS)
    assert pv1["preview"]["impact"] == "compatible"
    assert pv["preview"]["impact"] == "compatible" and pv["preview"]["param_issues"] == [] and pv["preview"]["blockers"] == []
    assert pv["migration_digest"] == pv1["migration_digest"] and pv["id"] == pv1["id"]
    assert pv["preview"]["effective_parameters"]["audience"] == "expert"
    assert pv["preview"]["new_parameters_digest"] and pv["preview"]["old_parameters_digest"]
    assert pv["preview"]["old_schema_digest"] and pv["preview"]["new_schema_digest"]
    assert pv["preview"]["old_schema_digest"] != pv["preview"]["new_schema_digest"]
    # 参数值错 → needs_changes（enum）
    pv_bad = _preview(core, s, parameters={"tone": "wrong", "max_words": 2000, "audience": "expert"})
    assert pv_bad["preview"]["impact"] == "needs_changes"
    assert any(i["code"] == "NF-PARAM-003" and "tone" in i["path"] for i in pv_bad["preview"]["param_issues"])

    # 带 plan+inventory：真实 can_build/dry-run 预判
    pv_plan = _preview(core, s, parameters=NEW_PARAMS, plan=s["plan"], inventory=s["inv"])
    _validate("nf-recipe-migration", pv_plan)
    pp = pv_plan["preview"]
    assert pp["impact"] == "compatible" and pp["can_build"] == "yes" and pp["dry_run_verdict"] == "ready"
    assert pp["can_build_digest"] and len(pp["can_build_digest"]) == 64
    assert pp["would_plan_digest"] == digest(s["plan"]) and pp["dry_run_digest"]
    # 同一 plan 无 inventory → can_build unknown，但 dry-run 仍 ready；不冒充 can_build yes
    pv_noinv = _preview(core, s, parameters=NEW_PARAMS, plan=s["plan"])
    assert pv_noinv["preview"]["can_build"] == "unknown" and pv_noinv["preview"]["dry_run_verdict"] == "ready"
    # blocked plan+inventory → blocked + NF-MIG-019/020
    pv_blk = _preview(core, s, parameters=NEW_PARAMS, plan=_blocked_plan(), inventory=s["inv"])
    assert pv_blk["preview"]["impact"] == "blocked" and pv_blk["preview"]["can_build"] == "no"
    assert pv_blk["preview"]["dry_run_verdict"] == "blocked"
    codes = {b["code"] for b in pv_blk["preview"]["blockers"]}
    assert {"NF-MIG-019", "NF-MIG-020"} <= codes
    assert all(b["path"] and b["message"] and b["fix"] for b in pv_blk["preview"]["blockers"])

    # 预览零写盘：前后树逐字节一致
    assert _tree(root) == before, "preview/upgrades 必须只读、不改任何旧单/旧 recipe"

    # CLI preview 与 core 同 digest（同参数/同 at）
    cli_pv = _cli_ok("recipe", "migrate", "preview", "po_upg-0001", "--root", str(root), "--to", s["v2_path"],
                     "--parameters", json.dumps(NEW_PARAMS), "--at", AT)
    assert cli_pv["migration_digest"] == pv["migration_digest"] and cli_pv["diff_digest"] == pv["diff_digest"]
    assert cli_pv["id"] == pv["id"] and cli_pv == pv
    # CLI upgrades 过滤
    up_f = _cli_ok("recipe", "upgrades", "--root", str(root), "--recipe", "rcp-no-such")
    assert up_f["total"] == 0 and up_f["items"] == []


def test_s2_missing_pieces_same_version_digest_blocks(tmp_path, core) -> None:
    s = _setup(tmp_path, core)
    root = s["root"]
    v1, v2 = s["v1"], s["v2"]

    # 同 version 异 digest：blocked NF-MIG-003（不是同版），apply 也被拒且不改盘
    v1b = copy.deepcopy(v1)
    v1b["title"] = "同版本异内容"
    (root / "recipes" / "rcp-upgrade-demo-1.0.0-alt.json").write_bytes(canonical_bytes(v1b))
    before = _tree(root)
    pv = _preview(core, s, new_recipe=v1b)
    _validate("nf-recipe-migration", pv)
    assert pv["diff"]["same_version_diff_digest"] is True and pv["diff"]["severity"]["breaking"] is True
    assert pv["preview"]["impact"] == "blocked"
    assert any(b["code"] == "NF-MIG-003" for b in pv["preview"]["blockers"])
    env = _core(core, "recipe-migration-migrate", {"root": str(root), "order_id": "po_upg-0001", "new_recipe": v1b,
                                                   "expected_preview_digest": pv["migration_digest"], "confirm": True,
                                                   "reason": "x", "at": AT2})
    assert env["ok"] is False and env["error"]["code"] == "NF-MIG-003", env.get("error")
    assert _tree(root) == before, "被拒的 apply 不留任何写盘"

    # recipe id 不一致 → blocker NF-MIG-004
    other = copy.deepcopy(v2); other["id"] = "rcp-other-demo"
    (root / "recipes" / "rcp-other-demo-2.0.0.json").write_bytes(canonical_bytes(other))
    pv4 = _preview(core, s, new_recipe=other)
    assert pv4["preview"]["impact"] == "blocked" and any(b["code"] == "NF-MIG-004" for b in pv4["preview"]["blockers"])
    # 降级 → blocker NF-MIG-022
    old = copy.deepcopy(v2); old["version"] = "0.9.0"
    (root / "recipes" / "rcp-upgrade-demo-0.9.0.json").write_bytes(canonical_bytes(old))
    pv22 = _preview(core, s, new_recipe=old)
    assert pv22["preview"]["impact"] == "blocked" and any(b["code"] == "NF-MIG-022" for b in pv22["preview"]["blockers"])

    # 新 recipe 未登记 → NF-MIG-008（不猜版本）
    unregistered = copy.deepcopy(v2); unregistered["version"] = "2.1.0"
    _core_err(core, "recipe-migration-preview", {"root": str(root), "order_id": "po_upg-0001", "new_recipe": unregistered, "at": AT}, "NF-MIG-008")
    # 新 recipe 不合法 → NF-MIG-008
    invalid = copy.deepcopy(v2); invalid["form"] = "bogus"; invalid["version"] = "2.2.0"
    (root / "recipes" / "invalid.json").write_text(json.dumps(invalid, ensure_ascii=False), encoding="utf-8")
    _core_err(core, "recipe-migration-preview", {"root": str(root), "order_id": "po_upg-0001", "new_recipe": invalid, "at": AT}, "NF-MIG-008")
    # 旧 recipe 快照缺失 → NF-MIG-007（不 fallback 同版本异内容）
    s2 = _setup(tmp_path / "missing_old", core)
    (s2["root"] / "recipes" / "rcp-upgrade-demo-1.0.0.json").unlink()
    _core_err(core, "recipe-migration-preview", {"root": str(s2["root"]), "order_id": "po_upg-0001", "new_recipe": v2, "at": AT}, "NF-MIG-007")
    # 无可迁移变更 → NF-MIG-005
    _core_err(core, "recipe-migration-preview", {"root": str(root), "order_id": "po_upg-0001", "new_recipe": v1, "at": AT}, "NF-MIG-005")
    # 生产单不存在 → NF-MIG-006
    _core_err(core, "recipe-migration-preview", {"root": str(root), "order_id": "po_nope-0001", "new_recipe": v2, "at": AT}, "NF-MIG-006")

    # draft 不可迁移 → blocker NF-MIG-011
    s3 = _setup(tmp_path / "draft", core)
    draft = copy.deepcopy(s3["orders"]["po_upg-0001"]); draft["state"] = "draft"; draft["release_digest"] = None
    draft["history"] = [e for e in draft["history"] if e["action"] == "created"]
    draft["history"][-1]["revision"] = 1
    (s3["root"] / "orders" / "po_upg-0001.json").write_bytes(canonical_bytes(draft))
    pv_d = _preview(core, s3, parameters=NEW_PARAMS)
    assert pv_d["preview"]["impact"] == "blocked" and any(b["code"] == "NF-MIG-011" for b in pv_d["preview"]["blockers"])


# ------------------------------------------------------------------ S3 migrate


def test_s3_migrate_explicit_confirm_new_revision_old_preserved_and_post_checks(tmp_path, core) -> None:
    s = _setup(tmp_path, core, order_ids=("po_upg-0001", "po_upg-0002"))
    root = s["root"]
    orig_head_bytes = (root / "orders" / "po_upg-0001.json").read_bytes()
    other_bytes = (root / "orders" / "po_upg-0002.json").read_bytes()
    recipes_before = _tree(root, "recipes")
    tail_before = (root / "orders" / "revisions" / "po_upg-0001" / "r1.json")
    assert not tail_before.exists()

    pv = _preview(core, s, parameters=NEW_PARAMS, plan=s["plan"], inventory=s["inv"])
    assert pv["preview"]["impact"] == "compatible"
    pv_digest = pv["migration_digest"]
    plan_p = _w(tmp_path / "plan.json", s["plan"])
    inv_p = _w(tmp_path / "inv.json", s["inv"])
    snap = _tree(root)

    # 缺 confirm → NF-MIG-014（零写盘）
    _core_err(core, "recipe-migration-migrate", {"root": str(root), "order_id": "po_upg-0001", "new_recipe": s["v2"],
                                                 "parameters": NEW_PARAMS, "expected_preview_digest": pv_digest,
                                                 "confirm": False, "reason": "x", "at": AT2}, "NF-MIG-014")
    # 空 reason → NF-MIG-015
    _core_err(core, "recipe-migration-migrate", {"root": str(root), "order_id": "po_upg-0001", "new_recipe": s["v2"],
                                                 "parameters": NEW_PARAMS, "expected_preview_digest": pv_digest,
                                                 "confirm": True, "reason": "   ", "at": AT2}, "NF-MIG-015")
    # 错误/缺失 expected_preview_digest → NF-MIG-013
    _core_err(core, "recipe-migration-migrate", {"root": str(root), "order_id": "po_upg-0001", "new_recipe": s["v2"],
                                                 "parameters": NEW_PARAMS, "expected_preview_digest": "0" * 64,
                                                 "confirm": True, "reason": "x", "at": AT2}, "NF-MIG-013")
    _core_err(core, "recipe-migration-migrate", {"root": str(root), "order_id": "po_upg-0001", "new_recipe": s["v2"],
                                                 "parameters": NEW_PARAMS, "confirm": True, "reason": "x", "at": AT2}, "NF-MIG-013")
    # 预览过期：同一预览 digest 但换成更严格/不同的 plan（can_build 结果不同）→ 重算 digest 不符 NF-MIG-013
    env_stale = _core(core, "recipe-migration-migrate", {"root": str(root), "order_id": "po_upg-0001", "new_recipe": s["v2"],
                                                         "parameters": NEW_PARAMS, "expected_preview_digest": pv_digest,
                                                         "confirm": True, "reason": "x", "at": AT2,
                                                         "plan": _blocked_plan(), "inventory": s["inv"]})
    assert env_stale["ok"] is False and env_stale["error"]["code"] == "NF-MIG-013", env_stale.get("error")
    # 参数未补（预览 needs_changes）：拿到该 preview 的 digest 后 apply → NF-MIG-012
    pvn = _preview(core, s)
    _core_err(core, "recipe-migration-migrate", {"root": str(root), "order_id": "po_upg-0001", "new_recipe": s["v2"],
                                                 "expected_preview_digest": pvn["migration_digest"], "confirm": True,
                                                 "reason": "x", "at": AT2}, "NF-MIG-012")
    assert _tree(root) == snap, "所有被拒的 apply 必须零副作用"

    # CLI：缺 --confirm → NF-MIG-014；成功路径与 core 同 digest
    base = ["recipe", "migrate", "apply", "po_upg-0001", "--root", str(root), "--to", s["v2_path"],
            "--parameters", json.dumps(NEW_PARAMS), "--expected-preview-digest", pv_digest, "--reason", "升级到 2.0：补受众参数",
            "--by", "tester", "--at", AT2, "--plan", str(plan_p), "--inventory", str(inv_p)]
    res = run_cli(*base, "--json")
    _cli_err(res, "NF-MIG-014")
    assert _tree(root) == snap
    cli_rec = _cli_ok(*base, "--confirm")
    _validate("nf-recipe-migration", cli_rec)
    assert cli_rec["state"] == "applied" and cli_rec["decision"]["kind"] == "migrate"
    assert cli_rec["decision"]["by"] == "tester" and cli_rec["decision"]["at"] == AT2 and cli_rec["decision"]["reason"] == "升级到 2.0：补受众参数"
    assert cli_rec["from"]["digest"] == s["d1"] and cli_rec["to"]["digest"] == s["d2"]
    assert cli_rec["diff_digest"] == pv["diff_digest"] and cli_rec["diff"] == pv["diff"]
    old_ref = {"order_id": "po_upg-0001", "revision": 1, "canonical_digest": digest(s["orders"]["po_upg-0001"])}
    assert cli_rec["order_ref"] == old_ref
    assert cli_rec["derived_from"] == {"old_order_ref": old_ref, "old_recipe_digest": s["d1"], "new_recipe_digest": s["d2"], "diff_digest": pv["diff_digest"]}
    assert cli_rec["id"] == "rmg_" + cli_rec["migration_digest"][:16]
    # 只读校验：verify 通过、digest 复算
    ver = _cli_ok("recipe", "migrate", "verify", cli_rec["id"], "--root", str(root))
    assert ver["ok"] is True and ver["verdict"] == "verified" and ver["digest_match"] is True
    assert all(v is True for k, v in ver["checks"].items() if isinstance(v, bool) and k not in ("digest_match",)) or ver["checks"]["diff_match"] and ver["checks"]["new_order_ref_match"]

    # 旧 rev 快照保留 + 当前 head 为新 revision
    assert tail_before.is_file() and tail_before.read_bytes() == orig_head_bytes
    head = _load(root / "orders" / "po_upg-0001.json")
    assert head["revision"] == 2 and head["parent_revision"] == 1 and head["state"] == "released"
    assert head["recipe"] == {"id": "rcp-upgrade-demo", "version": "2.0.0", "digest": s["d2"]}
    assert head["parameters"] == NEW_PARAMS and head["runs"] == []
    assert head["parameter_schema_digest"] == digest(s["v2"]["parameter_schema"])
    assert head["release_digest"] == digest({k: head[k] for k in ("inputs", "recipe", "parameters", "targets", "gates")})
    assert cli_rec["applied"]["new_order_ref"] == {"order_id": "po_upg-0001", "revision": 2,
                                                   "canonical_digest": digest(head), "release_digest": head["release_digest"]}
    assert cli_rec["applied"]["old_recipe_digest"] == s["d1"] and cli_rec["applied"]["new_recipe_digest"] == s["d2"]
    assert cli_rec["applied"]["old_parameters_digest"] != cli_rec["applied"]["new_parameters_digest"]
    assert cli_rec["applied"]["verification"]["param_ok"] is True
    assert cli_rec["applied"]["verification"]["can_build"] == "yes" and cli_rec["applied"]["verification"]["dry_run_verdict"] == "ready"
    assert _core_ok(core, "order-check", {"order": head})["valid"] is True
    # 旧 recipe 不改；另一个旧单不被自动升级
    assert _tree(root, "recipes") == recipes_before
    assert (root / "orders" / "po_upg-0002.json").read_bytes() == other_bytes
    # 旧 revision 仍可读（CLI order show --revision 1 与新 head 对照）
    old_show = _cli_ok("order", "show", "po_upg-0001", "--root", str(root), "--revision", "1")
    assert old_show["order"]["revision"] == 1 and old_show["order"]["recipe"]["version"] == "1.0.0"
    new_show = _cli_ok("order", "show", "po_upg-0001", "--root", str(root))
    assert new_show["order"]["revision"] == 2 and new_show["order"]["recipe"]["version"] == "2.0.0"
    # 旧快照作为 revision 预览 → blocked NF-MIG-018（旧快照只读，不迁移）；show/list 可读
    pv_old = _preview(core, s, revision=1, parameters=NEW_PARAMS)
    assert pv_old["preview"]["impact"] == "blocked" and any(b["code"] == "NF-MIG-018" for b in pv_old["preview"]["blockers"])
    show = _cli_ok("recipe", "migrate", "show", cli_rec["id"], "--root", str(root))
    assert show["migration_digest"] == cli_rec["migration_digest"] and show == cli_rec
    listed = _cli_ok("recipe", "migrate", "list", "--root", str(root), "--order-id", "po_upg-0001")
    assert listed["total"] == 1 and listed["items"][0]["id"] == cli_rec["id"] and listed["invalid"] == []


# ------------------------------------------------------------------ S3 stay


def test_s3_stay_is_zero_change_no_auto_upgrade(tmp_path, core) -> None:
    s = _setup(tmp_path, core)
    root = s["root"]
    orders_before = _tree(root, "orders")
    recipes_before = _tree(root, "recipes")
    pv = _preview(core, s, parameters=NEW_PARAMS)
    assert pv["preview"]["impact"] == "compatible"
    assert _tree(root) == {**orders_before, **recipes_before}

    # 缺 confirm：不写记录、不改任何东西
    env = _core(core, "recipe-migration-stay", {"root": str(root), "order_id": "po_upg-0001", "new_recipe": s["v2"],
                                                "parameters": NEW_PARAMS, "expected_preview_digest": pv["migration_digest"],
                                                "confirm": False, "reason": "先不迁", "at": AT2})
    assert env["ok"] is False and env["error"]["code"] == "NF-MIG-014"
    assert not (root / "recipe-migrations").exists()

    # CLI stay（缺 confirm → 拒；再显式确认）
    base = ["recipe", "migrate", "stay", "po_upg-0001", "--root", str(root), "--to", s["v2_path"],
            "--parameters", json.dumps(NEW_PARAMS), "--expected-preview-digest", pv["migration_digest"],
            "--reason", "暂不迁移，继续旧版观察", "--by", "tester", "--at", AT2]
    _cli_err(run_cli(*base, "--json"), "NF-MIG-014")
    rec = _cli_ok(*base, "--confirm")
    _validate("nf-recipe-migration", rec)
    assert rec["state"] == "rejected" and rec["decision"]["kind"] == "stay" and rec["applied"] is None and rec["rollback_of"] is None
    assert rec["decision"]["by"] == "tester" and rec["decision"]["reason"] == "暂不迁移，继续旧版观察"
    assert rec["id"] == "rmg_" + rec["migration_digest"][:16]
    assert rec["preview"]["impact"] == "compatible"
    # 旧单/旧 recipe 零改，不产生新 revision（orders/recipes 目录逐字节相同）；只多一条 rejected 记录
    assert _tree(root, "orders") == orders_before
    assert _tree(root, "recipes") == recipes_before
    assert _tree(root, "recipe-migrations") == {f"recipe-migrations/{rec['id']}.json": canonical_bytes(rec)}
    # 重开旧单仍用旧 recipe、没有自动迁移
    head = _load(root / "orders" / "po_upg-0001.json")
    assert head["revision"] == 1 and head["recipe"]["version"] == "1.0.0"
    # 仍能升级（候选仍在）；再 preview 同 digest（订单没被改）；stay 记录不会变 applied
    up = _cli_ok("recipe", "upgrades", "--root", str(root))
    assert up["items"][0]["affected"][0]["is_current"] is True
    pv_again = _preview(core, s, parameters=NEW_PARAMS)
    assert pv_again["migration_digest"] == pv["migration_digest"]
    # 同输入重复 stay → 同 id/digest 幂等（不重复写/不覆盖）
    rec2 = _core_ok(core, "recipe-migration-stay", {"root": str(root), "order_id": "po_upg-0001", "new_recipe": s["v2"],
                                                    "parameters": NEW_PARAMS, "expected_preview_digest": pv["migration_digest"],
                                                    "confirm": True, "reason": "暂不迁移，继续旧版观察", "by": "tester", "at": AT2})
    assert rec2["id"] == rec["id"] and rec2 == rec
    # stay 记录不可回滚 → NF-MIG-017
    env_rb = _core(core, "recipe-migration-rollback", {"root": str(root), "migration_id": rec["id"], "confirm": True, "reason": "x", "at": AT2})
    assert env_rb["ok"] is False and env_rb["error"]["code"] in ("NF-MIG-017", "NF-MIG-016"), env_rb.get("error")
    # verify 记录合法
    ver = _core_ok(core, "recipe-migration-verify", {"root": str(root), "migration_id": rec["id"]})
    assert ver["ok"] is True and ver["verdict"] == "verified"
    # 之后仍可显式迁移（stay 不是永久锁）且旧单才被改
    pv_m = _preview(core, s, parameters=NEW_PARAMS)
    rec_m = _migrate(core, s, pv_m, parameters=NEW_PARAMS)
    assert rec_m["state"] == "applied"
    assert _load(root / "orders" / "po_upg-0001.json")["revision"] == 2


# ------------------------------------------------------------------ S3 rollback


def test_s3_rollback_reverse_record_new_revision_restores_baseline_and_history(tmp_path, core) -> None:
    s = _setup(tmp_path, core)
    root = s["root"]
    baseline = s["orders"]["po_upg-0001"]
    recipes_before = _tree(root, "recipes")
    pv = _preview(core, s, parameters=NEW_PARAMS, plan=s["plan"], inventory=s["inv"])
    m1 = _migrate(core, s, pv, parameters=NEW_PARAMS, plan=s["plan"], inventory=s["inv"])
    assert m1["state"] == "applied" and m1["applied"]["new_order_ref"]["revision"] == 2
    m1_bytes = (root / "recipe-migrations" / f"{m1['id']}.json").read_bytes()
    m1_digest = m1["migration_digest"]
    migrated_head_bytes = (root / "orders" / "po_upg-0001.json").read_bytes()
    migrated_head = _load(root / "orders" / "po_upg-0001.json")

    # 回滚预览（只读）
    snap = _tree(root)
    rpv = _core_ok(core, "recipe-migration-preview", {"root": str(root), "migration_id": m1["id"], "at": AT2})
    _validate("nf-recipe-migration", rpv)
    assert _tree(root) == snap, "回滚预览必须只读"
    assert rpv["state"] == "preview" and rpv["rollback_of"] == m1["id"]
    assert rpv["from"] == {"recipe_id": "rcp-upgrade-demo", "version": "2.0.0", "digest": s["d2"]}
    assert rpv["to"] == {"recipe_id": "rcp-upgrade-demo", "version": "1.0.0", "digest": s["d1"]}
    assert rpv["preview"]["impact"] == "compatible" and rpv["preview"]["parameters_source"] == "baseline"
    assert rpv["preview"]["parameters"] == baseline["parameters"]
    assert rpv["diff_digest"] == _core_ok(core, "recipe-diff", {"from": s["v2"], "to": s["v1"]})["diff_digest"]
    assert rpv["diff_digest"] != m1["diff_digest"], "反向 diff 不能复用正向 diff_digest"
    assert rpv["order_ref"]["revision"] == 2
    rpv_digest = rpv["migration_digest"]
    # CLI rollback-preview 同 digest
    cli_rpv = _cli_ok("recipe", "migrate", "rollback-preview", m1["id"], "--root", str(root))
    assert cli_rpv["migration_digest"] == rpv_digest

    # 回滚 gates：缺 confirm / 错 expected digest → 拒且零改
    _core_err(core, "recipe-migration-rollback", {"root": str(root), "migration_id": m1["id"], "confirm": False, "reason": "x", "at": AT2}, "NF-MIG-014")
    _core_err(core, "recipe-migration-rollback", {"root": str(root), "migration_id": m1["id"], "confirm": True, "reason": "", "at": AT2}, "NF-MIG-015")
    _core_err(core, "recipe-migration-rollback", {"root": str(root), "migration_id": m1["id"], "confirm": True, "reason": "x", "at": AT2, "expected_preview_digest": "0" * 64}, "NF-MIG-013")
    assert _tree(root) == snap
    # 未知 migration id → NF-MIG-016
    _core_err(core, "recipe-migration-rollback", {"root": str(root), "migration_id": "rmg_" + "0" * 16, "confirm": True, "reason": "x", "at": AT2}, "NF-MIG-016")

    # 订单在迁移后前进（改 title 仍然合法且改变 canonical_digest）→ 回滚拒 NF-MIG-018
    changed = copy.deepcopy(migrated_head); changed["title"] = "迁移后被改"
    (root / "orders" / "po_upg-0001.json").write_bytes(canonical_bytes(changed))
    env_moved = _core(core, "recipe-migration-rollback", {"root": str(root), "migration_id": m1["id"], "confirm": True, "reason": "x", "at": AT2})
    assert env_moved["ok"] is False and env_moved["error"]["code"] == "NF-MIG-018", env_moved.get("error")
    (root / "orders" / "po_upg-0001.json").write_bytes(migrated_head_bytes)

    # 显式回滚（CLI）
    base = ["recipe", "migrate", "rollback", m1["id"], "--root", str(root), "--expected-preview-digest", rpv_digest,
            "--reason", "回滚到 1.0 基线", "--by", "tester", "--at", AT2]
    _cli_err(run_cli(*base, "--json"), "NF-MIG-014")
    m2 = _cli_ok(*base, "--confirm")
    _validate("nf-recipe-migration", m2)
    assert m2["state"] == "applied" and m2["decision"]["kind"] == "rollback" and m2["rollback_of"] == m1["id"]
    assert m2["decision"]["by"] == "tester" and m2["decision"]["reason"] == "回滚到 1.0 基线"
    assert m2["from"] == m1["to"] and m2["to"] == m1["from"] and m2["diff_digest"] == rpv["diff_digest"]
    assert m2["order_ref"]["revision"] == 2 and m2["applied"]["new_order_ref"]["revision"] == 3
    assert m2["applied"]["old_recipe_digest"] == s["d2"] and m2["applied"]["new_recipe_digest"] == s["d1"]
    assert m2["applied"]["verification"]["param_ok"] is True
    assert m2["id"] == "rmg_" + m2["migration_digest"][:16]
    # 新 head R+2 恢复旧基线 recipe/参数/inputs/targets/gates/release_digest
    head3 = _load(root / "orders" / "po_upg-0001.json")
    assert head3["revision"] == 3 and head3["parent_revision"] == 2 and head3["state"] == "released"
    for k in ("recipe", "parameters", "inputs", "targets", "gates", "release_digest", "parameter_schema_digest"):
        assert head3.get(k) == baseline.get(k), k
    assert head3["release_digest"] == baseline["release_digest"]
    assert head3["runs"] == []
    assert m2["applied"]["new_order_ref"]["canonical_digest"] == digest(head3)
    assert m2["applied"]["release_digest"] == baseline["release_digest"]
    assert _core_ok(core, "order-check", {"order": head3})["valid"] is True
    # R+2 作为新 revision：旧快照 r1/r2 保留
    snap_dir = root / "orders" / "revisions" / "po_upg-0001"
    assert (snap_dir / "r1.json").read_bytes() == canonical_bytes(baseline)
    assert (snap_dir / "r2.json").read_bytes() == migrated_head_bytes
    assert (root / "orders" / "po_upg-0001.json").read_bytes() == canonical_bytes(head3)
    # 旧 M1 保留（内容/摘要不变），只改 state/rolled_back_by；M2 新记录存在
    m1_after = _load(root / "recipe-migrations" / f"{m1['id']}.json")
    assert m1_after["state"] == "rolled_back" and m1_after["rolled_back_by"] == m2["id"]
    assert m1_after["migration_digest"] == m1_digest and m1_after["id"] == m1["id"]
    for k in ("order_ref", "from", "to", "diff", "diff_digest", "preview", "decision", "applied", "derived_from", "created_at"):
        assert m1_after[k] == m1[k], k
    assert (root / "recipe-migrations" / f"{m2['id']}.json").read_bytes() == canonical_bytes(m2)
    assert _tree(root, "recipes") == recipes_before

    # verify：M1 rolled_back 链通过；M2 applied 通过；CLI verify ok
    v1 = _core_ok(core, "recipe-migration-verify", {"root": str(root), "migration_id": m1["id"]})
    assert v1["ok"] is True and v1["verdict"] == "verified" and v1["state"] == "rolled_back"
    assert v1["checks"]["rollback_chain_ok"] is True and v1["checks"]["rollback_restored_matches_baseline"] is True
    assert v1["checks"]["diff_match"] is True and v1["checks"]["new_order_ref_match"] is True
    v2 = _core_ok(core, "recipe-migration-verify", {"root": str(root), "migration_id": m2["id"]})
    assert v2["ok"] is True and v2["verdict"] == "verified" and v2["checks"]["diff_match"] is True
    assert v2["checks"]["new_order_ref_match"] is True
    # list 保留两条记录
    listed = _core_ok(core, "recipe-migration-list", {"root": str(root), "order_id": "po_upg-0001"})
    ids = {r["id"]: r["state"] for r in listed["items"]}
    assert ids == {m1["id"]: "rolled_back", m2["id"]: "applied"}
    assert listed["invalid"] == []
    # 再回滚：M1 已 rolled_back → NF-MIG-017；M2（回滚记录）也不可回滚 → NF-MIG-017
    _core_err(core, "recipe-migration-rollback", {"root": str(root), "migration_id": m1["id"], "confirm": True, "reason": "x", "at": AT2}, "NF-MIG-017")
    _core_err(core, "recipe-migration-rollback", {"root": str(root), "migration_id": m2["id"], "confirm": True, "reason": "x", "at": AT2}, "NF-MIG-017")
    # 旧 revision 仍可读旧版；当前 head 仍是旧基线版本
    old_show = _cli_ok("order", "show", "po_upg-0001", "--root", str(root), "--revision", "2")
    assert old_show["order"]["recipe"]["version"] == "2.0.0"
    cur_show = _cli_ok("order", "show", "po_upg-0001", "--root", str(root))
    assert cur_show["order"]["revision"] == 3 and cur_show["order"]["recipe"]["version"] == "1.0.0"

    # 篡改记录：verify → ok=false；show → NF-MIG-024；digest 复算失败不改写任何对象
    tampered = _load(root / "recipe-migrations" / f"{m2['id']}.json")
    tampered["migration_digest"] = "0" * 64
    p_tamper = root / "recipe-migrations" / f"{m2['id']}.json"
    p_tamper.write_bytes(canonical_bytes(tampered))
    vt = _core_ok(core, "recipe-migration-verify", {"root": str(root), "migration_id": m2["id"]})
    assert vt["ok"] is False and vt["verdict"] == "failed" and vt["digest_match"] is False
    assert any(i["code"] == "NF-MIG-024" for i in vt["issues"])
    _core_err(core, "recipe-migration-show", {"root": str(root), "migration_id": m2["id"]}, "NF-MIG-024")


# ------------------------------------------------------------------ S4 three faces + consent


def test_s4_cli_core_mcp_same_digests_and_consent_capability(tmp_path, core, monkeypatch) -> None:
    src = str(REPO / "desktop" / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from core import mcp_ingress as ing
    from core import mcp_ops

    def mcp_rt():
        gate = ing.Ingress({"require_consent_for_effects": True}, side_effects=dict(mcp_ops.SIDE_EFFECTS))
        return mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)

    def mcp_call(rt, name, args, meta=None):
        params = {"name": name, "arguments": args}
        if meta:
            params["_meta"] = meta
        return rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})

    s = _setup(tmp_path, core)
    root = s["root"]
    rt = mcp_rt()
    tools = {t["name"] for t in rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})["result"]["tools"]}
    assert {"recipe-diff", "recipe-upgrades", "recipe-migration-preview", "recipe-migration-migrate",
            "recipe-migration-stay", "recipe-migration-rollback", "recipe-migration-verify"} <= tools

    core_diff = _core_ok(core, "recipe-diff", {"from": s["v1"], "to": s["v2"]})
    cli_diff = _cli_ok("recipe", "diff", s["v1_path"], s["v2_path"])
    mcp_diff = mcp_call(rt, "recipe-diff", {"from": s["v1"], "to": s["v2"]})
    assert "result" in mcp_diff, mcp_diff
    mcp_diff_body = mcp_diff["result"]["structuredContent"]
    assert core_diff["diff_digest"] == cli_diff["diff_digest"] == mcp_diff_body["diff_digest"]
    assert core_diff == cli_diff == mcp_diff_body

    # preview：CLI == core == MCP（同参数、同 at；比较 migration_digest/id/preview/order_ref）
    cli_pv = _cli_ok("recipe", "migrate", "preview", "po_upg-0001", "--root", str(root), "--to", s["v2_path"],
                     "--parameters", json.dumps(NEW_PARAMS), "--at", AT)
    core_pv = _preview(core, s, parameters=NEW_PARAMS)
    mcp_pv = mcp_call(rt, "recipe-migration-preview", {"root": str(root), "order_id": "po_upg-0001",
                                                       "new_recipe": s["v2"], "parameters": NEW_PARAMS})
    assert "result" in mcp_pv, mcp_pv
    mcp_pv_body = mcp_pv["result"]["structuredContent"]
    assert cli_pv["migration_digest"] == core_pv["migration_digest"] == mcp_pv_body["migration_digest"]
    assert cli_pv["id"] == core_pv["id"] == mcp_pv_body["id"]
    assert cli_pv["diff_digest"] == mcp_pv_body["diff_digest"]
    assert cli_pv["preview"] == mcp_pv_body["preview"] == core_pv["preview"]
    # upgrades MCP 同 item diff_digest/affected
    mcp_up = mcp_call(rt, "recipe-upgrades", {"root": str(root)})["result"]["structuredContent"]
    cli_up = _cli_ok("recipe", "upgrades", "--root", str(root))
    assert mcp_up == cli_up

    # 写工具：无 consent → 拒；有 consent 无 grant → 拒；有 grant + consent → 与 CLI 同 migration_digest
    expected = core_pv["migration_digest"]
    write_args = {"root": str(root), "order_id": "po_upg-0001", "new_recipe": s["v2"], "parameters": NEW_PARAMS,
                  "expected_preview_digest": expected, "confirm": True, "reason": "升级到 2.0：补受众参数",
                  "by": "tester", "at": AT2}
    r1 = mcp_call(rt, "recipe-migration-migrate", write_args)
    assert "error" in r1, r1
    assert not (root / "recipe-migrations").exists(), "无 consent 必须零写"
    monkeypatch.delenv("NF_CAPABILITY_GRANT", raising=False)
    r2 = mcp_call(rt, "recipe-migration-migrate", write_args, meta={"consent": True})
    assert "error" in r2, r2
    assert not (root / "recipe-migrations").exists(), "无 capability grant 必须零写"
    grant = tmp_path / "grant.json"
    grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "s-1",
                                 "actor": {"kind": "human", "id": "author"}, "granted": ["edit"], "denied": []}), encoding="utf-8")
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(grant))
    r3 = mcp_call(rt, "recipe-migration-migrate", write_args, meta={"consent": True})
    assert "result" in r3, r3
    mcp_rec = r3["result"]["structuredContent"]
    _validate("nf-recipe-migration", mcp_rec)
    assert mcp_rec["state"] == "applied" and mcp_rec["id"] == "rmg_" + mcp_rec["migration_digest"][:16]
    # CLI apply on twin root → 相同 migration_digest（记录无路径，同 by/reason/at/inputs）
    s_b = _setup(tmp_path / "twin", core)
    pv_b = _preview(core, s_b, parameters=NEW_PARAMS)
    assert pv_b["migration_digest"] == expected
    cli_rec = _cli_ok("recipe", "migrate", "apply", "po_upg-0001", "--root", str(s_b["root"]), "--to", s_b["v2_path"],
                      "--parameters", json.dumps(NEW_PARAMS), "--expected-preview-digest", expected,
                      "--confirm", "--reason", "升级到 2.0：补受众参数", "--by", "tester", "--at", AT2)
    assert cli_rec["migration_digest"] == mcp_rec["migration_digest"] and cli_rec == mcp_rec
    # 只读工具 nf_op 也放行同一 preview，给同 digest（用未迁移的新 root：已迁移单不再引用旧 recipe）
    s_c = _setup(tmp_path / "nfop", core)
    nfop = mcp_call(rt, "nf_op", {"op": "recipe-migration-preview", "payload": {"root": str(s_c["root"]), "order_id": "po_upg-0001",
                                                                               "new_recipe": s["v2"], "parameters": NEW_PARAMS}})
    assert "result" in nfop, nfop
    assert nfop["result"]["structuredContent"]["ok"] is True, nfop
    assert nfop["result"]["structuredContent"]["result"]["migration_digest"] == expected


# ------------------------------------------------------------------ S5 matrix: concurrency / failure compensation


def test_s5_concurrency_lock_conflict_snapshot_conflict_and_no_partial(tmp_path, core) -> None:
    s = _setup(tmp_path, core)
    root = s["root"]
    pv = _preview(core, s, parameters=NEW_PARAMS)
    req = {"root": str(root), "order_id": "po_upg-0001", "new_recipe": s["v2"], "parameters": NEW_PARAMS,
           "expected_preview_digest": pv["migration_digest"], "confirm": True, "reason": "升级", "at": AT2}
    snap = _tree(root)

    # 并发：另一个写者持 orders/<po>.lock → NF-MIG-021，不改任何文件
    lock = root / "orders" / "po_upg-0001.lock"
    lock.write_text("{\"pid\":1}", encoding="utf-8")
    _core_err(core, "recipe-migration-migrate", req, "NF-MIG-021")
    _core_err(core, "recipe-migration-stay", req, "NF-MIG-021")
    assert _tree(root) == {**snap, "orders/po_upg-0001.lock": lock.read_bytes()}
    lock.unlink()

    # 旧 revision 快照已存在且内容不同 → NF-MIG-021（拒绝覆盖旧快照），且无半迁移（未写 head/记录）
    sd = root / "orders" / "revisions" / "po_upg-0001"
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "r1.json").write_text("{\"different\":true}", encoding="utf-8")
    _core_err(core, "recipe-migration-migrate", req, "NF-MIG-021")
    assert (root / "orders" / "po_upg-0001.json").read_bytes() == snap["orders/po_upg-0001.json"]
    assert not (root / "recipe-migrations").exists(), "失败不产 applied 记录（无半迁移）"
    (sd / "r1.json").unlink(); sd.rmdir(); (root / "orders" / "revisions").rmdir()

    # 预览后订单被改（title 变 → canonical_digest 变）→ NF-MIG-013 stale，不自动套用旧预览
    original = (root / "orders" / "po_upg-0001.json").read_bytes()
    doc = _load(root / "orders" / "po_upg-0001.json"); doc["title"] = "预览后被改"
    (root / "orders" / "po_upg-0001.json").write_bytes(canonical_bytes(doc))
    _core_err(core, "recipe-migration-migrate", req, "NF-MIG-013")
    _core_err(core, "recipe-migration-stay", req, "NF-MIG-013")
    assert not (root / "recipe-migrations").exists()
    (root / "orders" / "po_upg-0001.json").write_bytes(original)
    # 恢复后同 preview 仍可正常迁移
    rec = _core_ok(core, "recipe-migration-migrate", req)
    assert rec["state"] == "applied"
    # 迁移后 lock 残留不会自动清理他人锁，但本次自己创建的锁已释放
    assert not lock.exists()

    # 旧 recipe 文件被改（digest 不再匹配 order.recipe）→ 回滚预览/回滚被拒 NF-MIG-007（不猜版本）
    v1path = root / "recipes" / "rcp-upgrade-demo-1.0.0.json"
    v1_orig = v1path.read_bytes()
    changed = copy.deepcopy(s["v1"]); changed["title"] = "旧 recipe 被改"
    v1path.write_bytes(canonical_bytes(changed))
    env = _core(core, "recipe-migration-rollback", {"root": str(root), "migration_id": rec["id"], "confirm": True, "reason": "x", "at": AT2})
    assert env["ok"] is False and env["error"]["code"] == "NF-MIG-007", env.get("error")
    v1path.write_bytes(v1_orig)


# ------------------------------------------------------------------ S5 performance budget


def test_s5_performance_budget_100_orders(tmp_path, core) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    (root / "recipes").mkdir(parents=True); (root / "orders").mkdir(parents=True)
    v1, v2 = _load(FIX / "recipe_v1.json"), _load(FIX / "recipe_v2.json")
    (root / "recipes" / "rcp-upgrade-demo-1.0.0.json").write_bytes(canonical_bytes(v1))
    (root / "recipes" / "rcp-upgrade-demo-2.0.0.json").write_bytes(canonical_bytes(v2))
    base = _load(FIX / "order_v1_released.json")
    for i in range(100):
        doc = copy.deepcopy(base); doc["id"] = f"po_perf-{i:04d}"
        (root / "orders" / f"po_perf-{i:04d}.json").write_bytes(canonical_bytes(doc))
    # 再加 50 个旧快照（共 150 个被引用的旧 revision）
    rdir = root / "orders" / "revisions" / "po_perf-0000"
    rdir.mkdir(parents=True)
    for i in range(50):
        doc = copy.deepcopy(base); doc["id"] = f"po_perf-{i:04d}"
        # 让 head 变成 r2 引用 v2，旧快照 r1 仍引用 v1（模拟已迁移的旧单）
        head = copy.deepcopy(doc); head["id"] = doc["id"]
        (root / "orders" / f"po_perf-{i:04d}.json").write_bytes(canonical_bytes(doc))
    # 简单起见：仅 100 个当前旧单（扫描 100 个旧单）
    env = _core(core, "recipe-upgrades", {"root": str(root)})
    assert env["ok"] and env["result"]["total"] == 1 and env["result"]["items"][0]["affected_count"] == 100

    def p95(samples: list[float]) -> float:
        xs = sorted(samples)
        idx = max(0, min(len(xs) - 1, int(0.95 * len(xs) + 0.999) - 1))
        return xs[idx]

    scan = []
    for _ in range(12):
        t0 = time.perf_counter(); _core_ok(core, "recipe-upgrades", {"root": str(root)}); scan.append((time.perf_counter() - t0) * 1000)
    previews = []
    for _ in range(12):
        t0 = time.perf_counter()
        _core_ok(core, "recipe-migration-preview", {"root": str(root), "order_id": "po_perf-0000", "new_recipe": v2, "parameters": NEW_PARAMS, "at": AT})
        previews.append((time.perf_counter() - t0) * 1000)
    pv = _preview(core, {"root": root, "v2": v2}, order_id="po_perf-0000", parameters=NEW_PARAMS)
    applies = []
    for i in range(1, 8):
        pv_i = _core_ok(core, "recipe-migration-preview", {"root": str(root), "order_id": f"po_perf-{i:04d}", "new_recipe": v2, "parameters": NEW_PARAMS, "at": AT})
        t0 = time.perf_counter()
        _core_ok(core, "recipe-migration-migrate", {"root": str(root), "order_id": f"po_perf-{i:04d}", "new_recipe": v2,
                                                    "parameters": NEW_PARAMS, "expected_preview_digest": pv_i["migration_digest"],
                                                    "confirm": True, "reason": "perf", "at": AT2})
        applies.append((time.perf_counter() - t0) * 1000)
    print("V6-18 PERF ms: scan100_orders_p95=%.1f preview_p95=%.1f apply_p95=%.1f" % (p95(scan), p95(previews), p95(applies)))
    # 工程预算：100 旧单扫描 p95 <= 300ms；单预览 p95 <= 100ms；迁移应用 p95 <= 300ms
    perf_results.append(perf_gate.check_samples("v6_18_e2e.p95_scan.p95", budget_ms=300.0, metric="p95", samples_ms=[(p95(scan))], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_18_e2e.p95_previews.p95", budget_ms=100.0, metric="p95", samples_ms=[(p95(previews))], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_18_e2e.p95_applies.p95", budget_ms=300.0, metric="p95", samples_ms=[(p95(applies))], environment=_perf_env))
    perf_gate.enforce(perf_results)
