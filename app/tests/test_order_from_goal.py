"""V6-06 从目标倒推：CLI from-goal → proposal-edit → from-proposal 全链与过期/确认闸。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli

AT = "2026-12-16T12:00:00+08:00"
SCHEMA = json.loads((REPO / "app" / "schema" / "nf-order-proposal.schema.json").read_text(encoding="utf-8"))

SAMPLE = "# 产品概览\n\nX 产品是一款……\n\n# 功能清单\n\n- 功能 A\n- 功能 B\n"


def _spec() -> dict:
    return {
        "schema": "nf-md-spec/1", "id": "goal-demo", "title": "产品 X 标准说明书", "domain": "demo",
        "version": "1.0.0", "heading_level": 1,
        "sections": [
            {"id": "SEC-01", "title": "产品概览", "order": 1, "required": True, "slots": ["SLT-01"]},
            {"id": "SEC-02", "title": "功能清单", "order": 2, "required": True, "slots": ["SLT-02"]},
        ],
        "slots": [
            {"id": "SLT-01", "name": "产品摘要", "section": "SEC-01", "kind": "text", "required": True,
             "constraints": [{"op": "min_chars", "value": 1}], "examples": ["X 是一款…"],
             "acceptance": ["A-01"], "budget": {"max_chars": 200}},
            {"id": "SLT-02", "name": "功能列表", "section": "SEC-02", "kind": "list", "required": False,
             "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 600}},
        ],
        "constraints": [], "acceptance": [{"id": "A-01", "description": "每章至少一段", "severity": "error"}],
        "references": [],
    }


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(obj, str):
        path.write_text(obj, encoding="utf-8")
    else:
        path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return path


def _snapshot(home: Path) -> dict:
    out = {}
    if not home.exists():
        return out
    for p in sorted(home.rglob("*")):
        rel = p.relative_to(home).as_posix()
        out[rel] = "d" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _from_goal(home: Path, tmp: Path, *extra: str, sample_path: Path | None = None,
               spec_path: Path | None = None):
    sp = _write(tmp / "sample.md", SAMPLE) if sample_path is None else sample_path
    st = _write(tmp / "spec.json", _spec()) if spec_path is None else spec_path
    args = ["order", "from-goal", "--root", str(home), "--sample", str(sp), "--spec", str(st), "--json", *extra]
    return run_cli(*args)


def _proposal(home: Path, tmp: Path, out: Path | None = None) -> dict:
    out = out or (tmp / "proposal.json")
    env = _from_goal(home, tmp, "--out", str(out)).envelope()
    assert env["ok"] and env["exit"] == 0, env
    p = env["result"]
    jsonschema.Draft202012Validator(SCHEMA).validate(p)
    assert out.is_file() and json.loads(out.read_text(encoding="utf-8")) == p
    return p


def _confirm(home: Path, tmp: Path, proposal: Path, out: Path) -> dict:
    env = run_cli("order", "proposal-edit", str(proposal), "--root", str(home),
                  "--confirm-all", "--out", str(out), "--json").envelope()
    assert env["ok"], env
    return env["result"]


def test_from_goal_is_read_only_deterministic_and_lists_what_to_prepare(tmp_path: Path):
    home = tmp_path / "home"
    before = _snapshot(home)
    a = _from_goal(home, tmp_path)
    b = _from_goal(home, tmp_path)
    env_a = a.envelope()
    env_b = b.envelope()
    assert env_a["ok"] and env_a["exit"] == 0, env_a
    assert env_a["result"] == env_b["result"], "同 sample+spec 两次必须相同"
    assert _snapshot(home) == before, "from-goal 只读：不写 store"
    p = env_a["result"]
    jsonschema.Draft202012Validator(SCHEMA).validate(p)
    assert p["schema"] == "nf-order-proposal/1"
    assert p["proposal_digest"] and len(p["proposal_digest"]) == 64
    assert all(r["status"] == "proposed" for r in p["requirements"])
    assert all(r["evidence"] for r in p["requirements"])
    ins = p["inputs_needed"]
    assert len(ins) == 2 and all(i["digest"] is None for i in ins)
    assert any(i["required"] for i in ins)
    # 人读先给「要准备什么」
    human = run_cli("order", "from-goal", "--root", str(home),
                    "--sample", str(tmp_path / "sample.md"), "--spec", str(tmp_path / "spec.json")).stdout
    assert "要准备什么" in human
    assert "未确认" in human and "不能建单" in human


def test_proposal_edit_confirm_and_from_proposal_creates_draft(tmp_path: Path):
    home = tmp_path / "home"
    p = _proposal(home, tmp_path)
    pfile = tmp_path / "proposal.json"
    # 未确认不能建单 → NF-GOAL-005
    env = run_cli("order", "from-proposal", str(pfile), "--root", str(home),
                  "--id", "po_goal-0001", "--at", AT, "--json").envelope()
    assert env["exit"] == 1 and env["error"]["code"] == "NF-GOAL-005", env

    # 逐条 accept/reject（也改一条 statement）
    edits = [
        {"op": "accept", "id": p["requirements"][0]["id"]},
        {"op": "reject", "id": p["requirements"][1]["id"]},
        {"op": "set_requirement", "id": p["requirements"][2]["id"], "statement": "改过的陈述"},
    ]
    ef = _write(tmp_path / "edits.json", edits)
    edited = run_cli("order", "proposal-edit", str(pfile), "--root", str(home),
                     "--edits", str(ef), "--out", str(tmp_path / "edit1.json"), "--json").envelope()
    assert edited["ok"], edited
    p1 = edited["result"]
    assert p1["proposal_digest"] != p["proposal_digest"]
    assert p1["requirements"][0]["status"] == "confirmed"
    assert p1["requirements"][1]["status"] == "rejected"
    assert p1["requirements"][2]["statement"] == "改过的陈述"
    # 还有未确认 → 仍 NF-GOAL-005
    e2 = run_cli("order", "from-proposal", str(tmp_path / "edit1.json"), "--root", str(home),
                 "--id", "po_goal-0001", "--at", AT, "--json").envelope()
    assert e2["exit"] == 1 and e2["error"]["code"] == "NF-GOAL-005"

    p2 = _confirm(home, tmp_path, tmp_path / "edit1.json", tmp_path / "confirmed.json")
    assert p2["requirements"][1]["status"] == "rejected"
    assert p2["requirements"][0]["status"] == "confirmed"

    # 一键建单 → 合法 draft 落盘
    built = run_cli("order", "from-proposal", str(tmp_path / "confirmed.json"), "--root", str(home),
                    "--id", "po_goal-0001", "--at", AT, "--json").envelope()
    assert built["ok"] and built["exit"] == 0, built
    order = built["result"]["order"]
    assert order["schema"] == "nf-production-order/1"
    assert order["state"] == "draft"
    assert order["id"] == "po_goal-0001"
    assert order["runs"] == []
    assert order["release_digest"] is None
    assert order["recipe"] is None
    assert all(i["uri"] is None and i["digest"] is None for i in order["inputs"])
    assert order["targets"][0]["form"] == "longform"
    assert any(h["action"] == "from_proposal" for h in order["history"])
    assert (home / "orders" / "po_goal-0001.json").is_file()
    assert not (home / "runs").exists()
    # 已入 store：order show 可读
    shown = run_cli("order", "show", "po_goal-0001", "--root", str(home), "--json").envelope()
    assert shown["ok"] and shown["result"]["order"]["state"] == "draft"
    assert shown["result"]["order"]["intent"] == "产品 X 标准说明书"
    # 再建同 id → NF-ORD-009
    again = run_cli("order", "from-proposal", str(tmp_path / "confirmed.json"), "--root", str(home),
                    "--id", "po_goal-0001", "--at", AT, "--json").envelope()
    assert again["exit"] == 3 and again["error"]["code"] == "NF-ORD-009"


def test_stale_proposal_after_sample_change_is_refused(tmp_path: Path):
    home = tmp_path / "home"
    p = _proposal(home, tmp_path)
    _confirm(home, tmp_path, tmp_path / "proposal.json", tmp_path / "confirmed.json")
    sp = tmp_path / "sample.md"
    sp.write_text("# 产品概览\n\n改了的内容\n\n# 功能清单\n\n- 功能 A\n- 功能 B\n", encoding="utf-8")
    env = run_cli("order", "from-proposal", str(tmp_path / "confirmed.json"), "--root", str(home),
                  "--id", "po_goal-0002", "--sample", str(sp), "--at", AT, "--json").envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-GOAL-004", env
    assert not (home / "orders").exists() or not list((home / "orders").glob("*.json"))


def test_candidate_paths_select_recipe_and_conflict_gap_blocks_until_resolved(tmp_path: Path):
    home = tmp_path / "home"
    cands = _write(tmp_path / "cands.json", [
        {"kind": "recipe", "id": "rcp-long", "version": "1.2.0", "digest": "c" * 64,
         "form": "longform", "format": "md"},
        {"kind": "recipe", "id": "rcp-cards", "version": "1.0.0", "digest": "d" * 64,
         "form": "cards", "format": "md"},
    ])
    env = _from_goal(home, tmp_path, "--candidates", str(cands), "--out", str(tmp_path / "p.json")).envelope()
    assert env["ok"], env
    p = env["result"]
    paths = p["candidate_paths"]
    assert len(paths) == 2
    assert {c["fit"] for c in paths} == {"high", "low"}
    sel = run_cli("order", "proposal-edit", str(tmp_path / "p.json"), "--root", str(home),
                  "--confirm-all", "--select-path", "0", "--out", str(tmp_path / "sel.json"), "--json").envelope()
    assert sel["ok"], sel
    assert sel["result"]["candidate_paths"][0]["selected"] is True
    built = run_cli("order", "from-proposal", str(tmp_path / "sel.json"), "--root", str(home),
                    "--id", "po_goal-recipe-1", "--at", AT, "--json").envelope()
    assert built["ok"], built
    assert built["result"]["order"]["recipe"]["id"] == "rcp-long"

    # 冲突样张 → conflict gap；confirm 后 from-proposal 被 NF-GOAL-007 拦住
    sample2 = _write(tmp_path / "conflict.md", "# 标题完全不对\n\n……\n\n# 功能清单\n\n……\n")
    env2 = _from_goal(home, tmp_path, "--sample", str(sample2), "--out", str(tmp_path / "pc.json")).envelope()
    assert env2["ok"], env2
    pc = env2["result"]
    assert any(g["kind"] == "conflict" for g in pc["gaps"])
    conf = _confirm(home, tmp_path, tmp_path / "pc.json", tmp_path / "pcc.json")
    e = run_cli("order", "from-proposal", str(tmp_path / "pcc.json"), "--root", str(home),
                "--id", "po_goal-conflict", "--at", AT, "--json").envelope()
    assert e["exit"] == 1 and e["error"]["code"] == "NF-GOAL-007", e
    # 用户确认已解决 → remove_gap → 可以建单
    gid = next(g["id"] for g in conf["gaps"] if g["kind"] == "conflict")
    ef = _write(tmp_path / "resolve.json", [{"op": "remove_gap", "id": gid}])
    fixed = run_cli("order", "proposal-edit", str(tmp_path / "pcc.json"), "--root", str(home),
                    "--edits", str(ef), "--out", str(tmp_path / "pcc2.json"), "--json").envelope()
    assert fixed["ok"], fixed
    e2 = run_cli("order", "from-proposal", str(tmp_path / "pcc2.json"), "--root", str(home),
                 "--id", "po_goal-conflict", "--at", AT, "--json").envelope()
    assert e2["ok"], e2


def test_from_goal_error_codes_for_missing_source_and_bad_spec(tmp_path: Path):
    home = tmp_path / "home"
    e = run_cli("order", "from-goal", "--root", str(home), "--json").envelope()
    assert e["exit"] == 1 and e["error"]["code"] == "NF-GOAL-002", e
    bad = _spec()
    bad["sections"] = []
    bf = _write(tmp_path / "bad.json", bad)
    e2 = run_cli("order", "from-goal", "--root", str(home), "--spec", str(bf), "--json").envelope()
    assert e2["exit"] == 1 and e2["error"]["code"] == "NF-GOAL-001", e2


def _preflight_plan() -> dict:
    return {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                   "module": "mod-outline", "weight": 40, "inputs": ["SLT-01"],
                   "outputs": ["outline"], "inputs_digest": "a" * 64}],
        "modules": [{"id": "mod-outline", "version": "1.0.0"}],
        "assets": [], "slots": ["SLT-01"],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
        "digest": "3f" * 32,
    }


def _preflight_inv() -> dict:
    return {
        "schema": "nf-can-build-inventory/1", "source": "test-from-goal", "packs": [],
        "modules": [{"id": "mod-outline", "version": "1.0.0", "provides": ["SLT-01"], "cost": 1}],
        "assets": [], "gates": [], "recipes": [],
    }


def test_from_proposal_optional_preflight_wires_can_build_and_dry_run(tmp_path: Path):
    home = tmp_path / "home"
    _proposal(home, tmp_path)
    _confirm(home, tmp_path, tmp_path / "proposal.json", tmp_path / "confirmed.json")
    pf = _write(tmp_path / "plan.json", _preflight_plan())
    invf = _write(tmp_path / "inv.json", _preflight_inv())
    env = run_cli("order", "from-proposal", str(tmp_path / "confirmed.json"), "--root", str(home),
                  "--id", "po_goal-preflight", "--at", AT, "--plan", str(pf),
                  "--inventory", str(invf), "--json").envelope()
    assert env["ok"], env
    pre = env["result"]["preflight"]
    assert pre["can_build"]["schema"] == "nf-can-build/1"
    assert pre["dry_run"]["schema"] == "nf-dry-run/1"
    assert pre["can_build"]["verdict"] in ("cannot_build", "unknown")
    assert pre["dry_run"]["verdict"] == "blocked"
