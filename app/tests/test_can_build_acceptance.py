"""V6-05 S5：14 道验收题的机检补充（要求类别正反 / 候选不当已装 / schema 拒坏 pointer / core 例）。"""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli

AT = "2026-12-15T16:00:00+08:00"
D1 = "1" * 64
SCHEMA = json.loads((REPO / "app" / "schema" / "nf-can-build.schema.json").read_text(encoding="utf-8"))


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _patch(**over) -> dict:
    p = {
        "inputs": [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}],
        "recipe": {"id": "rcp", "version": "1.0.0", "digest": "b" * 64},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "g-1", "mode": "block"}],
    }
    p.update(over)
    return p


def _plan(**over) -> dict:
    p = {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                   "module": "m", "weight": 40, "inputs": ["SLT-01"], "outputs": ["out"],
                   "inputs_digest": "a" * 64}],
        "modules": [{"id": "m", "version": "1.0.0"}],
        "assets": [{"key": "a-1"}],
        "slots": ["SLT-01"],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
        "digest": "3f" * 32,
    }
    p.update(over)
    return p


def _inv(**over) -> dict:
    p = {
        "schema": "nf-can-build-inventory/1",
        "source": "acceptance",
        "packs": [],
        "modules": [{"id": "m", "version": "1.0.0", "provides": ["SLT-01"], "cost": 1}],
        "assets": [{"key": "a-1"}],
        "gates": [{"id": "g-1"}],
        "recipes": [{"id": "rcp", "version": "1.0.0", "digest": "b" * 64}],
        "budget": 5,
    }
    p.update(over)
    return p


def _order(core: Path, patch: dict, oid: str) -> dict:
    env = _call(core, "order-new", {"legacy": True, "id": oid, "title": "验收单", "at": AT, "patch": patch})
    assert env["exit"] == 0, env
    return env["result"]["order"]


def _cb(core: Path, order: dict, plan: dict, inv: dict) -> dict:
    env = _call(core, "order-can-build", {"order": order, "plan": plan, "inventory": inv})
    assert env["exit"] == 0, env
    out = env["result"]
    assert jsonschema.Draft202012Validator(SCHEMA).is_valid(out), "must pass nf-can-build schema"
    return out


def test_q9_requirements_cover_eight_kinds_positive_and_negative(core):
    order = _order(core, _patch(), "po_acc-0001")
    base = _cb(core, order, _plan(), _inv())
    assert base["verdict"] == "can_build"
    kinds = {r["kind"] for r in base["requirements"]}
    assert kinds == {"slot", "input", "module", "asset", "gate", "recipe", "target", "budget"}, kinds
    assert all(r["status"] == "met" for r in base["requirements"])

    # 每一类都造一次反面：出现对应 unmet requirement（+ blocker），verdict 翻成 cannot_build
    cases = {
        "slot": (_patch(), _plan(), _inv(modules=[{"id": "m", "version": "1.0.0", "provides": [], "cost": 1}]), "req:slot:SLT-01"),
        "input": (_patch(inputs=[{"slot": "SLT-01", "uri": "a.md", "digest": None, "kind": "file"}]), _plan(), _inv(), "req:input:SLT-01"),
        "module": (_patch(), _plan(modules=[{"id": "m", "version": "2.0.0"}]), _inv(), "req:module:m@2.0.0"),
        "asset": (_patch(), _plan(assets=[{"key": "a-2"}]), _inv(), "req:asset:a-2"),
        "gate": (_patch(gates=[{"id": "g-2", "mode": "block"}]), _plan(), _inv(), "req:gate:g-2"),
        "recipe": (_patch(), _plan(), _inv(recipes=[]), "req:recipe"),
        "target": (_patch(targets=[]), _plan(), _inv(), "req:target:required"),
        "budget": (_patch(), _plan(), _inv(budget=0), "req:budget"),
    }
    for kind, (patch, plan, inv, want_id) in cases.items():
        # input/target/gate 负例不需要 release；order-new 的 patch 允许 draft 字段
        oid = "po_acc-" + kind.replace("_", "-")
        o = _order(core, patch, oid)
        out = _cb(core, o, plan, inv)
        assert out["verdict"] == "cannot_build", (kind, out["verdict"], out["reasons"])
        assert out["witness"] is None
        hits = [r for r in out["requirements"] if r["id"] == want_id]
        assert hits, (kind, want_id, [r["id"] for r in out["requirements"]])
        assert hits[0]["status"] == "unmet", (kind, hits[0])
        assert any(want_id in b["requirements"] for b in out["blockers"]), (kind, out["blockers"])


def test_q8_candidates_are_never_treated_as_installed(core):
    order = _order(core, _patch(), "po_acc-0002")
    # 已装 modules 无 SLT-01 提供者；candidates 里有一个"可装"的模块 → 仍然 cannot_build，fix 指向它
    inv = _inv(modules=[{"id": "m", "version": "1.0.0", "provides": [], "cost": 1}],
               candidates={"modules": [{"id": "m-alt", "version": "1.0.0", "provides": ["SLT-01"], "cost": 1}]})
    out = _cb(core, order, _plan(), inv)
    assert out["verdict"] == "cannot_build"
    assert out["witness"] is None
    assert any(f["action"] == "install_module" and f["target"] == "m-alt@1.0.0"
               for b in out["blockers"] for f in b["fix_options"]), out["blockers"]
    assert all(r["status"] != "met" for r in out["requirements"] if r["id"] == "req:slot:SLT-01")


def test_q12_bad_pointer_is_rejected_and_valid_pointer_is_rechecked(core):
    order = _order(core, _patch(), "po_acc-0003")
    out = _cb(core, order, _plan(), _inv())
    bad = copy.deepcopy(out)
    bad["requirements"][0]["path"] = "slots[0]"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(SCHEMA).validate(bad)
    # 每条 requirement/blocker 的 pointer 在合成根 {order, plan, inventory} 上可解析
    root = {"order": order, "plan": _plan(), "inventory": _inv()}

    def resolve(path: str):
        cur = root
        rest = path[1:]
        i = 0
        while i < len(rest):
            if rest[i] == ".":
                i += 1
                j = i
                while j < len(rest) and rest[j] not in ".[":
                    j += 1
                cur = cur[rest[i:j]]
                i = j
            elif rest[i] == "[":
                j = rest.index("]", i)
                cur = cur[int(rest[i + 1:j])]
                i = j + 1
            else:
                raise AssertionError("bad pointer " + path)
        return cur

    for r in out["requirements"]:
        resolve(r["path"])
    for b in out["blockers"]:
        resolve(b["path"])


def test_q10_unsat_core_irreducible_and_unknown_has_no_core(core):
    order = _order(core, _patch(inputs=[{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}],
                                gates=[]), "po_acc-0004")
    plan = _plan(slots=["SLT-01", "SLT-02"], modules=[{"id": "mA", "version": "1.0.0"}], assets=[])
    inv = _inv(modules=[
        {"id": "mA", "version": "1.0.0", "provides": ["SLT-01"], "conflicts": ["mB"], "cost": 1},
        {"id": "mB", "version": "1.0.0", "provides": ["SLT-02"], "conflicts": ["mA"], "cost": 1},
    ], assets=[], gates=[], budget=5)
    out = _cb(core, order, plan, inv)
    assert out["verdict"] == "cannot_build"
    assert out["search"]["exhausted"] is True
    core_ids = out["unsat_core"]
    assert core_ids and set(core_ids) <= {r["id"] for r in out["requirements"]}
    # 移除 core 中任一条件 → 可满足
    for drop in core_ids:
        dropped = [c for c in core_ids if c != drop]
        slots = [c.split("req:slot:", 1)[1] for c in dropped if c.startswith("req:slot:")]
        p2 = copy.deepcopy(plan)
        p2["slots"] = slots
        if not slots:
            p2["slots"] = []
        if not slots:
            continue  # 空槽计划不是合法 plan 语义；core 最小性由 Rust 单测覆盖
        out2 = _cb(core, order, p2, inv)
        assert out2["verdict"] == "can_build", (drop, out2["verdict"], out2["reasons"])

    # 触顶：没有 unsat_core，verdict=unknown
    env = _call(core, "order-can-build", {"order": order, "plan": plan, "inventory": inv, "max_nodes": 1})
    assert env["exit"] == 0
    unk = env["result"]
    assert unk["verdict"] == "unknown" and unk["search"]["hit_limit"] is True
    assert unk["unsat_core"] == [] and unk["witness"] is None
