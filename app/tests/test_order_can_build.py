"""V6-05 可满足性预检：CLI order can-build 的只读/三 verdict / 过期闸 / 同源 digest。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli

AT = "2026-12-15T16:00:00+08:00"
D1 = "1" * 64
D2 = "2" * 64
SCHEMA = json.loads((REPO / "app" / "schema" / "nf-can-build.schema.json").read_text(encoding="utf-8"))
INV_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-can-build-inventory.schema.json").read_text(encoding="utf-8"))


def _plan(slots: list[str], *, assets: list[dict] | None = None, weight: int = 40) -> dict:
    return {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": [
            {"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
             "module": "mod-outline", "weight": weight, "inputs": ["SLT-01"],
             "outputs": ["outline"], "inputs_digest": "a" * 64},
        ],
        "modules": [{"id": "mod-outline", "version": "1.0.0"}],
        "assets": assets or [],
        "slots": slots,
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
        "digest": "3f" * 32,
    }


def _inv(slots: list[str] | None = None, *, budget: int | None = None,
         extra_modules: list[dict] | None = None, assets: list[dict] | None = None,
         gates: list[dict] | None = None, candidates: dict | None = None) -> dict:
    slots = slots if slots is not None else ["SLT-01"]
    mods = [{"id": "mod-outline", "version": "1.0.0", "provides": slots, "cost": 1}]
    if extra_modules:
        mods.extend(extra_modules)
    inv = {
        "schema": "nf-can-build-inventory/1",
        "source": "test-cli",
        "packs": [],
        "modules": mods,
        "assets": assets or [],
        "gates": gates or [],
        "recipes": [{"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64}],
    }
    if budget is not None:
        inv["budget"] = budget
    if candidates:
        inv["candidates"] = candidates
    return inv


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return path


def _create(home: Path, tmp_path: Path, inputs: list[dict], *,
            order_id: str = "po_can-0001", released: bool = True,
            gates: list[dict] | None = None) -> None:
    patch = {"inputs": inputs}
    if released:
        patch["recipe"] = {"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64}
        patch["targets"] = [{"form": "longform", "format": "docx", "profile": "default", "required": True}]
    if gates is not None:
        patch["gates"] = gates
    p = _write(tmp_path / "patch.json", patch)
    env = run_cli("order", "new", "--legacy", "--root", str(home), "--id", order_id, "--title", "预检单",
                  "--from", str(p), "--at", AT, "--json").envelope()
    assert env["ok"], env
    if released:
        env = run_cli("order", "release", order_id, "--root", str(home), "--at", AT, "--json").envelope()
        assert env["ok"], env


def _snapshot(home: Path) -> dict:
    out = {}
    if not home.exists():
        return out
    for p in sorted(home.rglob("*")):
        rel = p.relative_to(home).as_posix()
        if p.is_file():
            st = p.stat()
            out[rel] = (st.st_size, st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
        else:
            out[rel + "/"] = "dir"
    return out


def _run_cb(home: Path, tmp_path: Path, plan: dict, inv: dict | None, *extra: str,
            name: str = "plan"):
    pf = _write(tmp_path / f"{name}.json", plan)
    args = ["order", "can-build", "po_can-0001", "--root", str(home), "--plan", str(pf)]
    if inv is not None:
        inf = _write(tmp_path / "inv.json", inv)
        args += ["--inventory", str(inf)]
    return run_cli(*args, *extra)


def _payload(home: Path, tmp_path: Path, plan: dict, inv: dict | None, *extra: str):
    r = _run_cb(home, tmp_path, plan, inv, "--json", *extra)
    env = r.envelope()
    assert env["ok"] and env["exit"] == 0, env
    jsonschema.Draft202012Validator(SCHEMA).validate(env["result"])
    return env["result"]


def test_can_build_cli_is_read_only_deterministic_and_schema_valid(tmp_path: Path):
    home = tmp_path / "home"
    _create(home, tmp_path, [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}])
    plan = _plan(["SLT-01"])
    inv = _inv(["SLT-01"], budget=5)
    jsonschema.Draft202012Validator(INV_SCHEMA).validate(inv)
    before = _snapshot(home)
    order_before = (home / "orders" / "po_can-0001.json").read_bytes()
    a = _payload(home, tmp_path, plan, inv)
    b = _payload(home, tmp_path, plan, inv)
    after = _snapshot(home)
    assert a == b, "同 order+plan+inventory 两次预检必须逐字段一致"
    assert before == after, "预检必须零写盘（文件集合/大小/mtime/摘要全同）"
    assert order_before == (home / "orders" / "po_can-0001.json").read_bytes()
    assert not (home / "runs").exists(), "预检不得建 run_dir"
    assert not any(p.name.endswith(".lock") for p in home.rglob("*")), "预检不得拿锁"
    assert a["schema"] == "nf-can-build/1"
    assert a["verdict"] == "can_build"
    assert a["witness"]["selection"] == ["mod-outline@1.0.0"]
    assert a["witness"]["fills"] == {"SLT-01": "mod-outline@1.0.0"}
    assert a["witness"]["cost"] == 1
    assert all(r["status"] == "met" for r in a["requirements"])
    assert len(a["can_build_digest"]) == 64
    # 变化即新 digest
    changed = _inv(["SLT-01"], budget=7)
    c = _payload(home, tmp_path, plan, changed)
    assert c["verdict"] == "can_build"
    assert c["can_build_digest"] != a["can_build_digest"]
    assert c["inventory_digest"] != a["inventory_digest"]
    # 语言环境无关：换 locale 环境变量结果不变
    import os
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    lp = _write(tmp_path / "plan_locale.json", plan)
    li = _write(tmp_path / "inv_locale.json", inv)
    r = run_cli("order", "can-build", "po_can-0001", "--root", str(home),
                "--plan", str(lp), "--inventory", str(li),
                "--json", env=env).envelope()
    assert r["ok"] and r["result"] == a


def test_can_build_lists_blockers_and_fix_options_exit_zero(tmp_path: Path):
    home = tmp_path / "home"
    _create(home, tmp_path,
            [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}], gates=[{"id": "gate-x", "mode": "block"}])
    plan = _plan(["SLT-01", "SLT-02", "SLT-03", "SLT-04"], assets=[{"key": "asset-x"}])
    inv = _inv(["SLT-01"], candidates={
        "modules": [{"id": "mod-c", "version": "1.0.0", "provides": ["SLT-03"], "cost": 1},
                    {"id": "mod-d", "version": "1.0.0", "provides": ["SLT-04"], "cost": 1}],
        "assets": [{"key": "asset-x"}],
        "gates": [{"id": "gate-x"}],
    })
    env = _run_cb(home, tmp_path, plan, inv, "--json").envelope()
    assert env["ok"] and env["exit"] == 0, "cannot_build 是答案不是错误"
    res = env["result"]
    assert res["verdict"] == "cannot_build"
    assert res["witness"] is None
    blockers = res["blockers"]
    kinds = [b["kind"] for b in blockers]
    assert kinds.count("missing_module") == 3, kinds
    assert "missing_gate" in kinds and "missing_asset" in kinds
    assert len(blockers) >= 5, "缺件一次列全"
    for b in blockers:
        assert b["path"].startswith("$.")
        assert b["reason"] and b["reason_code"] and b["message"]
        assert b["fix_options"] or b.get("fix_note"), f"每条 blocker 至少 1 个修法（或明确 fix_note）: {b}"
        for f in b["fix_options"]:
            assert f["action"] and f["target"] and f["why"]
    assert res["unsat_core"] and res["reasons"]
    # 人读也先给 verdict + 每条阻断的缺什么/怎么补
    human = _run_cb(home, tmp_path, plan, inv).stdout
    assert "cannot_build" in human
    assert "missing_gate" in human and "修:" in human


def test_can_build_unknown_from_hit_limit_and_missing_inventory(tmp_path: Path):
    home = tmp_path / "home"
    _create(home, tmp_path, [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}])
    plan = _plan(["SLT-01", "SLT-02"])
    inv = _inv(["SLT-01", "SLT-02"])
    env = _run_cb(home, tmp_path, plan, inv, "--json", "--max-nodes", "1").envelope()
    assert env["ok"] and env["exit"] == 0
    res = env["result"]
    assert res["verdict"] == "unknown", "节点触顶必须是 unknown，不是 cannot_build"
    assert res["search"]["hit_limit"] is True and res["search"]["limit"] == 1
    assert res["witness"] is None
    assert not res["unsat_core"], "未穷尽不得给 unsat_core"
    assert res["gaps"]
    # 不给 inventory（也没有默认 inventory.json）→ unknown，不能靠候选清单猜已装
    env2 = _run_cb(home, tmp_path, plan, None, "--json").envelope()
    assert env2["ok"] and env2["exit"] == 0
    assert env2["result"]["verdict"] == "unknown"
    assert env2["result"]["witness"] is None
    # 非法 inventory → NF-CAN-001；非法 plan → NF-CAN-002
    bad_inv = _inv(["SLT-01", "SLT-02"])
    bad_inv["modules"][0]["cost"] = "cheap"
    e3 = _run_cb(home, tmp_path, plan, bad_inv, "--json").envelope()
    assert e3["exit"] == 1 and e3["error"]["code"] == "NF-CAN-001"
    bad_plan = _plan(["SLT-01"])
    bad_plan["slots"] = ["bad-slot-id"]
    pf = _write(tmp_path / "badplan.json", bad_plan)
    e4 = run_cli("order", "can-build", "po_can-0001", "--root", str(home), "--plan", str(pf), "--json").envelope()
    assert e4["exit"] == 1 and e4["error"]["code"] == "NF-CAN-002"


def test_can_build_digest_gates_dry_run_and_run_and_require(tmp_path: Path):
    home = tmp_path / "home"
    _create(home, tmp_path, [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}])
    plan = _plan(["SLT-01"])
    inv = _inv(["SLT-01"])
    cb = _payload(home, tmp_path, plan, inv)
    digest = cb["can_build_digest"]
    invp = tmp_path / "inv.json"
    planp = tmp_path / "plan.json"

    # dry-run 携带当前 can_build_digest → 通过
    ok = run_cli("order", "dry-run", "po_can-0001", "--root", str(home), "--plan", str(planp),
                 "--inventory", str(invp), "--from-can-build", digest, "--json").envelope()
    assert ok["ok"] and ok["exit"] == 0, ok
    # 改 inventory → 旧 digest 过期 → NF-CAN-004
    inv2 = _inv(["SLT-01"], budget=9)
    inf2 = _write(tmp_path / "inv2.json", inv2)
    stale = run_cli("order", "dry-run", "po_can-0001", "--root", str(home), "--plan", str(planp),
                    "--inventory", str(inf2), "--from-can-build", digest, "--json").envelope()
    assert stale["exit"] == 3 and stale["error"]["code"] == "NF-CAN-004", stale
    # 改 plan → 旧 digest 过期 → NF-CAN-004
    plan2 = _plan(["SLT-01"], weight=41)
    pf2 = _write(tmp_path / "plan2.json", plan2)
    stale2 = run_cli("order", "dry-run", "po_can-0001", "--root", str(home), "--plan", str(pf2),
                     "--inventory", str(invp), "--from-can-build", digest, "--json").envelope()
    assert stale2["exit"] == 3 and stale2["error"]["code"] == "NF-CAN-004", stale2

    # run 携带当前 can_build_digest → 成功，run.json 记录同一 digest
    run_env = run_cli("order", "run", "po_can-0001", "--root", str(home), "--plan", str(planp),
                      "--inventory", str(invp), "--from-can-build", digest, "--at", AT, "--json").envelope()
    assert run_env["ok"] and run_env["exit"] == 0, run_env
    run_dir = Path(run_env["result"]["run_dir"])
    state = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    assert state["can_build_digest"] == digest
    # 该 run 入单后 order 变了（runs[]/canonical_digest）→ 旧 can_build_digest 也过期
    stale_order = run_cli("order", "dry-run", "po_can-0001", "--root", str(home), "--plan", str(planp),
                          "--inventory", str(invp), "--from-can-build", digest, "--json").envelope()
    assert stale_order["exit"] == 3 and stale_order["error"]["code"] == "NF-CAN-004", stale_order

    # run 携带旧 digest → NF-CAN-004（不建新 run）；另建 home2 避免已登记 run 干扰
    home2 = tmp_path / "home2"
    _create(home2, tmp_path, [{"slot": "SLT-01", "uri": "b.md", "digest": D2, "kind": "file"}],
            order_id="po_can-0002")
    stale_run = run_cli("order", "run", "po_can-0002", "--root", str(home2), "--plan", str(planp),
                        "--inventory", str(invp), "--from-can-build", "0" * 64, "--json").envelope()
    assert stale_run["exit"] == 3 and stale_run["error"]["code"] == "NF-CAN-004", stale_run
    assert not (home2 / "runs").exists()

    # --require-can-build：预检不过（缺模块）→ NF-CAN-006 拒绝开跑
    inv_missing = _inv(["SLT-02"])
    infm = _write(tmp_path / "inv_missing.json", inv_missing)
    req_fail = run_cli("order", "run", "po_can-0002", "--root", str(home2), "--plan", str(planp),
                       "--inventory", str(infm), "--require-can-build", "--json").envelope()
    assert req_fail["exit"] == 1 and req_fail["error"]["code"] == "NF-CAN-006", req_fail
    assert not (home2 / "runs").exists(), "被预检拒绝不得建 run"
    # --require-can-build 通过则写 can_build_digest
    req_ok = run_cli("order", "run", "po_can-0002", "--root", str(home2), "--plan", str(planp),
                     "--inventory", str(invp), "--require-can-build", "--at", AT, "--json").envelope()
    assert req_ok["ok"], req_ok
    st2 = json.loads((Path(req_ok["result"]["run_dir"]) / "run.json").read_text(encoding="utf-8"))
    assert len(st2["can_build_digest"]) == 64

    # 携带一个「digest 对但 verdict 非 can_build」的预检 → NF-CAN-005
    # 直接在 home2 上算 cannot_build 的 digest
    bad_env = run_cli("order", "can-build", "po_can-0002", "--root", str(home2), "--plan", str(planp),
                      "--inventory", str(infm), "--json").envelope()
    bad_digest = bad_env["result"]["can_build_digest"]
    assert bad_env["result"]["verdict"] == "cannot_build"
    refused = run_cli("order", "dry-run", "po_can-0002", "--root", str(home2), "--plan", str(planp),
                      "--inventory", str(infm), "--from-can-build", bad_digest, "--json").envelope()
    assert refused["exit"] == 1 and refused["error"]["code"] == "NF-CAN-005", refused
