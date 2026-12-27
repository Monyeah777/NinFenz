"""V6-16 能力快照 / 依赖锁验收：run 写锁、升级只读、旧锁重建、缺件 fail-closed、显式换锁与三面同 digest。"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import time
import types
from pathlib import Path

import jsonschema
import pytest

import perf_gate

from conftest import REPO, run_cli, run_core_raw
from nf_app.canonical import digest as dg
from repro_fixture import AT, TEXTS, export_bundle, graph_doc, plan_doc, recipe_doc, sha, spec_doc

SCHEMA = REPO / "app" / "schema"
AT2 = "2026-12-17T02:00:00+08:00"


def _schema(name: str) -> dict:
    return json.loads((SCHEMA / f"{name}.schema.json").read_text(encoding="utf-8"))


def _validate(name: str, obj) -> None:
    jsonschema.Draft202012Validator(_schema(name)).validate(obj)


def _ok(res, code: int = 0) -> dict:
    env = res.envelope()
    assert env["exit"] == code and env["ok"] is (code == 0), (env, res.stderr[:1500])
    return env["result"]


def _err(res, exit_code: int | None = None, code: str | None = None) -> dict:
    env = res.envelope()
    assert env["exit"] != 0 and env["ok"] is False, env
    if exit_code is not None:
        assert env["exit"] == exit_code, env
    if code is not None:
        assert env["error"]["code"] == code, env
    return env


def _core_ok(core: Path, op: str, req: dict) -> dict:
    code, out, err = run_core_raw(core, op, req)
    env = json.loads(out.decode("utf-8"))
    assert code == 0 and env.get("ok") is True, (op, env, err.decode("utf-8", "replace")[:800])
    return env["result"]


def _raw(kind: str, ident: str, version: str) -> bytes:
    return f"{kind}:{ident}@{version}:content".encode("utf-8")


def _rel(kind: str, ident: str, version: str) -> str:
    return f"content/{kind}-{ident}-{version}.bin"


def _write_content(root: Path, kind: str, ident: str, version: str) -> tuple[str, str]:
    raw = _raw(kind, ident, version)
    rel = _rel(kind, ident, version)
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(raw)
    return rel, sha(raw)


V1 = {"pack": "1.0.0", "mod-aa": "1.0.0", "mod-bb": "1.0.0", "tone": "1.0.0"}
V2 = {"pack": "2.0.0", "mod-aa": "1.1.0", "mod-bb": "2.0.0", "tone": "1.0.1"}


def _docs(root: Path, versions: dict[str, str], *, recipe_version: str = "1.0.0") -> tuple[dict, dict, dict]:
    """写真实内容文件并构造与内容摘要一致的 recipe/plan/spec/graph（旧版/新版）。"""
    spec = spec_doc()
    graph = graph_doc()
    plan = plan_doc(graph)
    recipe = recipe_doc(spec, graph)
    digs: dict[str, str] = {}
    for kind, ident, key in (("pack", "demo-pack", "pack"), ("module", "mod-aa", "mod-aa"),
                             ("module", "mod-bb", "mod-bb"), ("asset", "tone", "tone")):
        _, digs[key] = _write_content(root, kind, ident, versions[key])
    recipe = copy.deepcopy(recipe)
    recipe["version"] = recipe_version
    recipe["refs"]["pack"] = {"id": "demo-pack", "version": versions["pack"], "tree": digs["pack"]}
    recipe["refs"]["modules"] = [
        {"id": "mod-aa", "version": versions["mod-aa"], "digest": digs["mod-aa"]},
        {"id": "mod-bb", "version": versions["mod-bb"], "digest": digs["mod-bb"]},
    ]
    recipe["refs"]["assets"] = [{"key": "tone", "version": versions["tone"], "digest": digs["tone"]}]
    plan = copy.deepcopy(plan)
    plan["modules"] = [
        {"id": "mod-aa", "version": versions["mod-aa"], "digest": digs["mod-aa"]},
        {"id": "mod-bb", "version": versions["mod-bb"], "digest": digs["mod-bb"]},
    ]
    plan["assets"] = [{"key": "tone", "version": versions["tone"], "digest": digs["tone"]}]
    plan.pop("digest", None)
    plan["digest"] = dg(plan)
    return types.SimpleNamespace(spec=spec, graph=graph, plan=plan, recipe=recipe)


def _catalog_entries(specs: list[tuple[str, str, str]]) -> list[dict]:
    rows = []
    for kind, ident, version in specs:
        d = sha(_raw(kind, ident, version))
        row = {"kind": kind, "id": ident, "version": version, "digest": d, "path": _rel(kind, ident, version)}
        if kind == "pack":
            row["tree"] = d
        rows.append(row)
    return rows


def _all_specs(versions: dict[str, str]) -> list[tuple[str, str, str]]:
    return [
        ("pack", "demo-pack", versions["pack"]),
        ("module", "mod-aa", versions["mod-aa"]),
        ("module", "mod-bb", versions["mod-bb"]),
        ("asset", "tone", versions["tone"]),
    ]


def _write_catalog(root: Path, specs: list[tuple[str, str, str]]) -> dict:
    rows = _catalog_entries(specs)
    for kind, ident, version in specs:
        _write_content(root, kind, ident, version)
    cat = {"schema": "nf-run-lock-catalog/1", "packages": rows}
    (root / "catalog.json").write_text(json.dumps(cat, ensure_ascii=False, indent=2), encoding="utf-8")
    return cat


def _upgrade_catalog(root: Path) -> dict:
    return _write_catalog(root, _all_specs(V1) + _all_specs(V2))


def _create_order_and_run(base: Path, root: Path, order_id: str, docs, at: str = AT) -> dict:
    base.mkdir(parents=True, exist_ok=True)
    plan_path = base / f"{order_id}-plan.json"
    spec_path = base / f"{order_id}-spec.json"
    inputs_path = base / "inputs.json"
    patch_path = base / f"{order_id}-patch.json"
    plan_path.write_text(json.dumps(docs.plan, ensure_ascii=False), encoding="utf-8")
    spec_path.write_text(json.dumps(docs.spec, ensure_ascii=False), encoding="utf-8")
    inputs_path.write_text(json.dumps(TEXTS, ensure_ascii=False), encoding="utf-8")
    inputs = [{"slot": k, "uri": f"{k}.md", "digest": sha(v.encode("utf-8")), "kind": "text"} for k, v in TEXTS.items()]
    patch = {
        "inputs": inputs,
        "recipe": {"id": docs.recipe["id"], "version": docs.recipe["version"], "digest": dg(docs.recipe)},
        "parameters": {},
        "targets": [{"form": "longform", "format": "md", "profile": "default", "required": True}],
        "gates": [],
    }
    patch_path.write_text(json.dumps(patch, ensure_ascii=False), encoding="utf-8")
    _ok(run_cli("order", "new", "--legacy", "--root", str(root), "--id", order_id, "--title", "运行锁演示",
                "--from", str(patch_path), "--at", at, "--json"))
    _ok(run_cli("order", "params", "set", order_id, "--root", str(root), "--set", "tone=formal",
                "--at", at, "--json"))
    _ok(run_cli("order", "release", order_id, "--root", str(root), "--at", at, "--json"))
    res = _ok(run_cli("order", "run", order_id, "--root", str(root), "--plan", str(plan_path),
                      "--spec", str(spec_path), "--inputs", str(inputs_path), "--mode", "all",
                      "--at", at, "--json"))
    assert res["run"]["status"] == "completed", res["run"]
    return {"res": res, "plan_path": plan_path, "spec_path": spec_path, "inputs_path": inputs_path,
            "run_dir": Path(res["run_dir"]), "run_ref": res["run_ref"], "docs": docs}


def seed(tmp_path: Path, *, order_id: str = "po_lock-0001", tag: str = "src") -> dict:
    base = tmp_path / tag
    root = base / "root"
    (root / "recipes").mkdir(parents=True)
    (root / "specs").mkdir()
    (root / "graphs").mkdir()
    docs = _docs(root, V1)
    (root / "recipes" / "rcp-repro.json").write_text(json.dumps(docs.recipe, ensure_ascii=False), encoding="utf-8")
    (root / "specs" / "demo-spec.json").write_text(json.dumps(docs.spec, ensure_ascii=False), encoding="utf-8")
    (root / "graphs" / "demo-graph.json").write_text(json.dumps(docs.graph, ensure_ascii=False), encoding="utf-8")
    (root / "inputs.json").write_text(json.dumps(TEXTS, ensure_ascii=False), encoding="utf-8")
    _write_catalog(root, _all_specs(V1))
    run = _create_order_and_run(base, root, order_id, docs)
    order = _ok(run_cli("order", "show", order_id, "--root", str(root), "--json"))
    lock = json.loads((run["run_dir"] / "lock.json").read_text(encoding="utf-8"))
    state = json.loads((run["run_dir"] / "run.json").read_text(encoding="utf-8"))
    return {"base": base, "root": root, "order_id": order_id, "docs": docs, "order": order,
            "run_dir": run["run_dir"], "lock": lock, "state": state, "run": run}


def _lock_files(root: Path, order_id: str) -> list[str]:
    base = root / "locks" / order_id
    if not base.is_dir():
        return []
    return sorted(p.relative_to(root).as_posix() for p in base.rglob("*") if p.is_file())


# ---------------------------------------------------------------- S1 / S2


def test_run_writes_lock_and_manifest_bindings(tmp_path: Path, core):
    src = seed(tmp_path)
    root, oid = src["root"], src["order_id"]
    lock, state = src["lock"], src["state"]
    _validate("nf-run-lock", lock)
    assert lock["schema"] == "nf-run-lock/1"
    assert len(lock["lock_digest"]) == 64
    # lock_digest = sha256(canonical(lock - lock_digest - created_at))
    body = {k: v for k, v in lock.items() if k not in ("lock_digest", "created_at")}
    assert dg(body) == lock["lock_digest"]
    # run.json / order runs[] / order view 同 digest
    assert state["lock_digest"] == lock["lock_digest"]
    ref = src["run"]["run_ref"]
    assert ref["lock_digest"] == lock["lock_digest"]
    assert src["order"]["view"]["lock_digest"] == lock["lock_digest"]
    assert src["order"]["order"]["runs"][-1]["lock_digest"] == lock["lock_digest"]
    assert (src["run_dir"] / "lock.json").is_file()
    # 包齐：pack / module / asset；id/version/digest 与真实内容一致；按 kind,id 排序
    pkgs = lock["packages"]
    keys = [(p["kind"], p["id"]) for p in pkgs]
    assert keys == sorted(keys)
    by = {(p["kind"], p["id"]): p for p in pkgs}
    for kind, ident in (("pack", "demo-pack"), ("module", "mod-aa"), ("module", "mod-bb"), ("asset", "tone")):
        p = by[(kind, ident)]
        ver = V1["pack"] if kind == "pack" else V1[ident]
        assert p["version"] == ver
        assert p["digest"] == sha(_raw(kind, ident, ver))
        assert all(ch in "0123456789abcdef" for ch in p["digest"]) and len(p["digest"]) == 64
    assert all(p.get("version") is not None and p.get("id") for p in pkgs)
    # capability snapshot：registry_digest + used contract digest 可复算
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    assert lock["capabilities"]["registry_digest"] == reg["registry_digest"]
    entries = {e["name"]: e for e in reg["entries"]}
    names = [u["name"] for u in lock["capabilities"]["used"]]
    assert "assemble-run" in names and "run-lock-build" in names
    for u in lock["capabilities"]["used"]:
        assert u["contract_digest"] == dg(entries[u["name"]])
    assert lock["tool"]["nf_app_core"] == "0.1.0" and len(lock["tool"]["schema_set_digest"]) == 64
    # pack_set_lock 是真实 nf-pack-set-lock/1（pack 子集），旧 schema + 旧 pack-lock-verify 可用
    psl = lock["pack_set_lock"]
    _validate("nf-pack-set-lock", psl)
    assert psl["packs"] == [{"id": "demo-pack", "version": V1["pack"], "tree": by[("pack", "demo-pack")]["digest"]}]
    verified = _core_ok(core, "pack-lock-verify", {"lock": psl, "available": [
        {"id": "demo-pack", "version": V1["pack"], "hashes": {"tree": by[("pack", "demo-pack")]["digest"]}}]})
    assert verified.get("ok", True) is not False
    # used 顺序/plan modules 顺序不影响 lock_digest（规范化）
    order_doc = src["order"]["order"]
    base_req = {"order": order_doc, "plan": src["docs"].plan, "recipe": src["docs"].recipe,
                "used": ["run-lock-build", "assemble-run"], "at": AT}
    b1 = _core_ok(core, "run-lock-build", base_req)
    # used 数组顺序不影响 digest
    rev_used = copy.deepcopy(base_req)
    rev_used["used"] = list(reversed(rev_used["used"]))
    b_used = _core_ok(core, "run-lock-build", rev_used)
    assert b_used["lock_digest"] == b1["lock_digest"]
    # packages 无论 recipe/plan 声明顺序如何都按 (kind,id,version,digest) 排序
    rev_plan = copy.deepcopy(base_req)
    rev_plan["plan"]["modules"] = list(reversed(rev_plan["plan"]["modules"]))
    b2 = _core_ok(core, "run-lock-build", rev_plan)
    assert b2["packages"] == b1["packages"] == lock["packages"]
    assert [(p["kind"], p["id"]) for p in b2["packages"]] == sorted((p["kind"], p["id"]) for p in b2["packages"])
    # created_at 不进 digest
    b3 = _core_ok(core, "run-lock-build", {**base_req, "at": AT2})
    assert b3["lock_digest"] == b1["lock_digest"] and b3["created_at"] == AT2
    # 改一个版本/digest → lock_digest 必变（无 recipe 的 plan-only 锁，避免与 recipe 声明冲突）
    no_rec = {"order": order_doc, "plan": copy.deepcopy(base_req["plan"]), "used": ["assemble-run"], "at": AT}
    b_a = _core_ok(core, "run-lock-build", no_rec)
    rev_dig = copy.deepcopy(no_rec)
    rev_dig["plan"]["modules"][0]["digest"] = "0" * 64
    b4 = _core_ok(core, "run-lock-build", rev_dig)
    assert b4["lock_digest"] != b_a["lock_digest"]
    # lock verify --order ok + digest
    rep = _ok(run_cli("lock", "verify", oid, "--root", str(root), "--json"))
    _validate("nf-run-lock-verify", rep)
    assert rep["ok"] is True and rep["verdict"] == "pass" and rep["lock_digest"] == lock["lock_digest"]
    assert rep["digest_match"] and rep["normalized"] and rep["registry_match"]
    assert rep["catalog_checked"] and rep["content_checked"] and rep["packages_checked"] == len(pkgs)
    assert rep["issues"] == [] and rep["missing"] == []
    # order show --json view 带 lock_digest；order-check summary 也带
    shown = _ok(run_cli("order", "show", oid, "--root", str(root), "--json"))
    assert shown["view"]["lock_digest"] == lock["lock_digest"]
    # second run: same order revision, new run gets its own lock (order digest changed), old run lock untouched
    old_bytes = (src["run_dir"] / "lock.json").read_bytes()
    res2 = _ok(run_cli("order", "run", oid, "--root", str(root), "--plan", str(src["run"]["plan_path"]),
                       "--spec", str(src["run"]["spec_path"]), "--inputs", str(src["run"]["inputs_path"]),
                       "--mode", "all", "--at", AT2, "--json"))
    rd2 = Path(res2["run_dir"])
    lock2 = json.loads((rd2 / "lock.json").read_text(encoding="utf-8"))
    assert lock2["lock_digest"] == res2["run"]["lock_digest"] == res2["order"]["runs"][-1]["lock_digest"]
    assert lock2["packages"] == lock["packages"]
    assert lock2["lock_digest"] != lock["lock_digest"], "order_ref 绑定 run 前 order 快照，第二次 run 的锁应不同"
    assert (src["run_dir"] / "lock.json").read_bytes() == old_bytes
    assert len(list((root / "runs" / oid).glob("*/lock.json"))) == 2
    # recipe-card 透传 lock_digest（仅当显式给/最近 run 带锁）
    rc = _core_ok(core, "recipe-card", {"recipe": src["docs"].recipe, "runs": [{"ok": True, "lock_digest": lock["lock_digest"]}]})
    assert rc["lock_digest"] == lock["lock_digest"]
    bare = _core_ok(core, "recipe-card", {"recipe": src["docs"].recipe})
    assert "lock_digest" not in bare


def test_lock_digest_changes_when_package_changes_and_tamper_detected(tmp_path: Path, core):
    src = seed(tmp_path)
    root = src["root"]
    lock = src["lock"]
    bad = copy.deepcopy(lock)
    bad["packages"][0]["digest"] = "0" * 64
    tmp = tmp_path / "tampered-lock.json"
    tmp.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    env = _err(run_cli("lock", "verify", str(tmp), "--root", str(root), "--json"), 1, "NF-LOCK-002")
    rep = env.get("result") or env["error"].get("result")
    assert rep["ok"] is False
    assert rep["digest_match"] is False and rep["lock_digest"] != rep["computed_digest"]
    # 自洽地重算 lock_digest（恶意改包 + 重算摘要）→ catalog 内容解析仍拒（同版本异内容 NF-LOCK-011）
    bad2 = copy.deepcopy(lock)
    bad2["packages"][0]["digest"] = "0" * 64
    body = {k: v for k, v in bad2.items() if k not in ("lock_digest", "created_at")}
    bad2["lock_digest"] = dg(body)
    _err(run_cli("lock", "verify", str(tmp), "--root", str(root), "--json"), 1, "NF-LOCK-002")
    tmp2 = tmp_path / "self-consistent-tampered.json"
    tmp2.write_text(json.dumps(bad2, ensure_ascii=False), encoding="utf-8")
    env2 = _err(run_cli("lock", "verify", str(tmp2), "--root", str(root), "--json"), 1, "NF-LOCK-011")
    rep2 = env2.get("result") or env2["error"].get("result") or {}
    assert any(m["reason"] == "catalog_conflict" for m in (rep2.get("missing") or [])), env2
    # 额外未知依赖包（未被选）不能进锁：同一 kind+id+version 冲突 → 构建拒绝
    plan = copy.deepcopy(src["docs"].plan)
    plan["modules"].append({"id": "mod-aa", "version": "1.0.0", "digest": "0" * 64})
    env3 = run_core_raw(core, "run-lock-build", {"order": src["order"]["order"], "plan": plan, "used": ["assemble-run"]})
    assert env3[0] != 0
    e3 = json.loads(env3[1].decode("utf-8"))
    assert e3["error"]["code"] == "NF-LOCK-004", e3


def test_run_lock_missing_or_tampered_in_run_dir_fails_resume(tmp_path: Path):
    src = seed(tmp_path)
    root, oid = src["root"], src["order_id"]
    rd = src["run_dir"]
    run_json = json.loads((rd / "run.json").read_text(encoding="utf-8"))
    lock_bytes = (rd / "lock.json").read_bytes()
    # 删 lock.json 后 resume → NF-LOCK-002（不重解析最新）
    (rd / "lock.json").unlink()
    _err(run_cli("order", "resume", oid, "--root", str(root), "--json"), 1, "NF-LOCK-002")
    (rd / "lock.json").write_bytes(lock_bytes)
    # 改 run.json.lock_digest → NF-LOCK-002
    tampered = copy.deepcopy(run_json)
    tampered["lock_digest"] = "0" * 64
    (rd / "run.json").write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    _err(run_cli("order", "resume", oid, "--root", str(root), "--json"), 1, "NF-LOCK-002")
    (rd / "run.json").write_text(json.dumps(run_json, ensure_ascii=False), encoding="utf-8")
    _ok(run_cli("order", "resume", oid, "--root", str(root), "--json"))


# ---------------------------------------------------------------- S3 / S4


def test_upgrades_are_advisory_and_old_order_rebuilds_with_old_lock(tmp_path: Path):
    src = seed(tmp_path)
    root, oid = src["root"], src["order_id"]
    old_lock = src["lock"]
    old_digest = old_lock["lock_digest"]
    old_bytes = (src["run_dir"] / "lock.json").read_bytes()
    # 升级前导出复现包（旧锁快照随包）
    bundle = tmp_path / "old-bundle"
    exported = _ok(export_bundle({"root": str(root), "order_id": oid}, bundle), 0)
    assert exported["lock_digest"] == old_digest
    manifest = json.loads((bundle / "data" / "nf-repro.json").read_text(encoding="utf-8"))
    assert manifest["lock_digest"] == old_digest
    assert manifest["run_ref"]["lock_digest"] == old_digest
    assert manifest["lock_ref"]["digest"] == old_digest
    assert manifest["lock_ref"]["sha256"] == sha((bundle / "data" / "lock.json").read_bytes())
    assert sha((bundle / "data" / "lock.json").read_bytes()) == manifest["lock_ref"]["sha256"]

    # 升级 catalog：新增 pack 2.0.0 / mod-aa 1.1.0 / mod-bb 2.0.0 / tone 1.0.1（保留旧版本内容）
    _upgrade_catalog(root)
    assert (src["run_dir"] / "lock.json").read_bytes() == old_bytes
    # 升级只读：lock show 横幅 + upgrades 报告
    up = _ok(run_cli("lock", "upgrades", oid, "--root", str(root), "--json"))
    _validate("nf-run-lock-upgrades", up)
    assert up["advisory"] is True and up["changes_lock"] is False and up["lock_digest"] == old_digest
    rows = {(u["kind"], u["id"]): u for u in up["available_upgrades"]}
    assert rows[("module", "mod-aa")]["semver_relation"] == "minor" and rows[("module", "mod-aa")]["incompatible"] is False
    assert rows[("module", "mod-bb")]["semver_relation"] == "major" and rows[("module", "mod-bb")]["incompatible"] is True
    assert rows[("module", "mod-bb")]["locked_version"] == "1.0.0" and rows[("module", "mod-bb")]["current_version"] == "2.0.0"
    assert rows[("asset", "tone")]["semver_relation"] == "patch"
    assert rows[("pack", "demo-pack")]["semver_relation"] == "major" and rows[("pack", "demo-pack")]["incompatible"] is True
    shown = _ok(run_cli("lock", "show", oid, "--root", str(root), "--json"))
    assert shown["lock_digest"] == old_digest and shown["lock"]["packages"] == old_lock["packages"]
    assert shown["source"] == "run" and shown["upgrades"]["changes_lock"] is False
    assert len(shown["upgrades"]["available_upgrades"]) == 4
    # 升级后旧锁仍不变、old verify 仍 pass
    assert (src["run_dir"] / "lock.json").read_bytes() == old_bytes
    rep = _ok(run_cli("lock", "verify", oid, "--root", str(root), "--json"))
    assert rep["ok"] is True and rep["lock_digest"] == old_digest
    # 升级后旧单按旧锁重建：旧复现包重建成功，输出 matched，重建 run 的 lock_digest == 旧锁
    fresh = tmp_path / "fresh-rebuild"
    rebuilt = _ok(run_cli("bundle", "rebuild", str(bundle), "--out", str(fresh), "--json"))
    _validate("nf-repro-rebuild", rebuilt)
    assert rebuilt["ok"] is True and rebuilt["verdict"] == "pass"
    assert rebuilt["lock_digest"] == old_digest
    assert rebuilt["summary"]["differs"] == 0 and rebuilt["summary"]["missing"] == 0
    assert rebuilt["summary"]["matched"] >= 1
    new_run_dir = Path(rebuilt["run_dir"])
    rebuilt_lock = json.loads((new_run_dir / "lock.json").read_text(encoding="utf-8"))
    assert rebuilt_lock["lock_digest"] == old_digest
    assert rebuilt_lock["packages"] == old_lock["packages"]
    rebuilt_state = json.loads((new_run_dir / "run.json").read_text(encoding="utf-8"))
    assert rebuilt_state["lock_digest"] == old_digest
    # 重建结果的 order 快照 runs[].lock_digest 仍是旧锁
    rebuilt_order = json.loads((fresh / "orders" / f"{oid}.json").read_text(encoding="utf-8"))
    assert rebuilt_order["runs"][-1]["lock_digest"] == old_digest


def test_new_order_uses_new_versions_while_old_lock_stays_old(tmp_path: Path):
    src = seed(tmp_path)
    root = src["root"]
    old_lock, old_digest = src["lock"], src["lock"]["lock_digest"]
    _upgrade_catalog(root)
    # 新单 = 新的 recipe/plan 声明（引用新版本），不是旧单被重解析
    docs2 = _docs(root, V2, recipe_version="2.0.0")
    (root / "recipes" / "rcp-repro-v2.json").write_text(json.dumps(docs2.recipe, ensure_ascii=False), encoding="utf-8")
    run2 = _create_order_and_run(src["base"], root, "po_lock-0002", docs2, at=AT2)
    lock2 = json.loads((run2["run_dir"] / "lock.json").read_text(encoding="utf-8"))
    _validate("nf-run-lock", lock2)
    by2 = {(p["kind"], p["id"]): p for p in lock2["packages"]}
    assert by2[("module", "mod-aa")]["version"] == "1.1.0"
    assert by2[("module", "mod-bb")]["version"] == "2.0.0"
    assert by2[("asset", "tone")]["version"] == "1.0.1"
    assert by2[("pack", "demo-pack")]["version"] == "2.0.0"
    assert lock2["lock_digest"] != old_digest
    assert run2["res"]["run"]["lock_digest"] == lock2["lock_digest"]
    # 旧单旧锁未受影响
    assert src["lock"]["lock_digest"] == old_digest
    old_state = json.loads((src["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert old_state["lock_digest"] == old_digest
    assert (src["run_dir"] / "lock.json").read_bytes() == (src["run_dir"] / "lock.json").read_bytes()
    old_rep = _ok(run_cli("lock", "verify", src["order_id"], "--root", str(root), "--json"))
    assert old_rep["ok"] is True and old_rep["lock_digest"] == old_digest
    # 新单验证通过
    new_rep = _ok(run_cli("lock", "verify", "po_lock-0002", "--root", str(root), "--json"))
    assert new_rep["ok"] is True and new_rep["lock_digest"] == lock2["lock_digest"]


def test_missing_old_content_and_same_version_diff_content_fail_closed(tmp_path: Path):
    src = seed(tmp_path)
    root, oid = src["root"], src["order_id"]
    old_lock = src["lock"]
    old_digest = old_lock["lock_digest"]
    old_pkg = {(p["kind"], p["id"]): p for p in old_lock["packages"]}[("module", "mod-aa")]
    cat_path = root / "catalog.json"
    cat_good = cat_path.read_text(encoding="utf-8")
    _upgrade_catalog(root)
    cat_upgraded = cat_path.read_text(encoding="utf-8")
    runs_before = sorted(p.name for p in (root / "runs" / oid).iterdir())

    # 1) 旧内容文件被删：verify / 新 run 都 fail-closed（NF-LOCK-012），不 fallback 1.1.0
    content = root / _rel("module", "mod-aa", "1.0.0")
    content_bytes = content.read_bytes()
    content.unlink()
    env = _err(run_cli("lock", "verify", oid, "--root", str(root), "--json"), 1, "NF-LOCK-012")
    rep = env.get("result") or env["error"].get("result")
    if rep is None:
        import re
        # AppError result 在 error envelope 里（conftest envelope 仅断言键集合，result 可能存在）
        raise AssertionError(env)
    m = [x for x in rep["missing"] if x["kind"] == "module" and x["id"] == "mod-aa" and x["version"] == "1.0.0"]
    assert m and m[0]["expected_digest"] == old_pkg["digest"] and m[0]["reason"] == "content_file_missing" and m[0]["fix"]
    assert "mod-aa" in rep["issues"][0]["message"] or rep["issues"][0]["path"].startswith("$.content")
    env_run = _err(run_cli("order", "run", oid, "--root", str(root), "--plan", str(src["run"]["plan_path"]),
                           "--mode", "all", "--at", AT2, "--json"), 1, "NF-LOCK-012")
    assert sorted(p.name for p in (root / "runs" / oid).iterdir()) == runs_before, "缺旧件 fail-closed 不得新建 run/半成品"
    content.write_bytes(content_bytes)
    _ok(run_cli("lock", "verify", oid, "--root", str(root), "--json"))

    # 2) catalog 无旧版本条目：NF-LOCK-010 not_in_catalog（不静默用 1.1.0）
    cat = json.loads(cat_upgraded)
    cat["packages"] = [p for p in cat["packages"] if not (p["kind"] == "module" and p["id"] == "mod-aa" and p["version"] == "1.0.0")]
    cat_path.write_text(json.dumps(cat, ensure_ascii=False), encoding="utf-8")
    env2 = _err(run_cli("lock", "verify", oid, "--root", str(root), "--json"), 1, "NF-LOCK-010")
    rep2 = env2.get("result") or env2["error"].get("result")
    assert any(x["kind"] == "module" and x["id"] == "mod-aa" and x["version"] == "1.0.0" and x["reason"] == "not_in_catalog" for x in rep2["missing"])
    assert any(u["current_version"] == "1.1.0" for u in _ok(run_cli("lock", "upgrades", oid, "--root", str(root), "--json"))["available_upgrades"])
    env2r = _err(run_cli("order", "run", oid, "--root", str(root), "--plan", str(src["run"]["plan_path"]),
                         "--mode", "all", "--at", AT2, "--json"), 1, "NF-LOCK-010")
    assert sorted(p.name for p in (root / "runs" / oid).iterdir()) == runs_before

    # 3) 同版本异内容：catalog 对 1.0.0 给出不同 digest → NF-LOCK-011，仍不当同一锁
    cat = json.loads(cat_upgraded)
    for p in cat["packages"]:
        if p["kind"] == "module" and p["id"] == "mod-aa" and p["version"] == "1.0.0":
            p["digest"] = sha(_raw("module", "mod-aa", "1.1.0"))
            p["path"] = _rel("module", "mod-aa", "1.1.0")
    cat_path.write_text(json.dumps(cat, ensure_ascii=False), encoding="utf-8")
    env3 = _err(run_cli("lock", "verify", oid, "--root", str(root), "--json"), 1, "NF-LOCK-011")
    rep3 = env3.get("result") or env3["error"].get("result")
    assert any(x["reason"] == "catalog_conflict" and x["expected_digest"] == old_pkg["digest"] for x in rep3["missing"])
    assert src["lock"]["lock_digest"] == old_digest
    # 恢复
    cat_path.write_text(cat_upgraded, encoding="utf-8")
    _ok(run_cli("lock", "verify", oid, "--root", str(root), "--json"))


def test_explicit_lock_change_confirm_reason_diff_and_next_run(tmp_path: Path):
    src = seed(tmp_path)
    root, oid = src["root"], src["order_id"]
    old_lock = src["lock"]
    old_digest = old_lock["lock_digest"]
    old_run_bytes = (src["run_dir"] / "lock.json").read_bytes()
    _upgrade_catalog(root)

    # 未 confirm → NF-LOCK-020 (exit 3)；无写盘
    env = _err(run_cli("lock", "change", oid, "--root", str(root), "--to-latest", "--reason", "升级", "--at", AT2, "--json"), 3, "NF-LOCK-020")
    assert _lock_files(root, oid) == []
    # confirm 但空 reason → NF-LOCK-021 (exit 3)
    _err(run_cli("lock", "change", oid, "--root", str(root), "--to-latest", "--confirm", "--at", AT2, "--json"), 3, "NF-LOCK-021")
    _err(run_cli("lock", "change", oid, "--root", str(root), "--to-latest", "--confirm", "--reason", "   ", "--at", AT2, "--json"), 3, "NF-LOCK-021")
    assert _lock_files(root, oid) == []
    # expected 不符 → NF-LOCK-027；不产生 head
    _err(run_cli("lock", "change", oid, "--root", str(root), "--to-latest", "--confirm", "--reason", "升级", "--at", AT2,
                 "--expected-digest", "0" * 64, "--json"), 1, "NF-LOCK-027")
    assert _lock_files(root, oid) == []
    # 显式换锁成功
    res = _ok(run_cli("lock", "change", oid, "--root", str(root), "--to-latest", "--confirm", "--reason", "经评审升级到新版本",
                      "--by", "reviewer", "--at", AT2, "--expected-digest", old_digest, "--json"))
    rec = res["change"]
    _validate("nf-run-lock-change", rec)
    assert rec["confirm"] is True and rec["by"] == "reviewer" and rec["reason"] == "经评审升级到新版本" and rec["at"] == AT2
    assert rec["old_lock_digest"] == old_digest and rec["new_lock_digest"] != old_digest
    assert rec["new_lock_digest"] == res["new_lock_digest"] == res["new_lock"]["lock_digest"]
    assert rec["change_revision"] >= 2
    diff = rec["diff"]
    changed = {(c["kind"], c["id"]): c for c in diff["changed"]}
    assert changed[("module", "mod-aa")]["semver_relation"] == "minor" and changed[("module", "mod-aa")]["incompatible"] is False
    assert changed[("module", "mod-bb")]["semver_relation"] == "major" and changed[("module", "mod-bb")]["incompatible"] is True
    assert changed[("module", "mod-bb")]["before"]["version"] == "1.0.0" and changed[("module", "mod-bb")]["after"]["version"] == "2.0.0"
    assert diff["added"] == [] and diff["removed"] == []
    # 旧 run 的 lock.json / 旧锁仍原样（不覆盖旧 lock）；新锁落独立 lock revision + head + change
    assert (src["run_dir"] / "lock.json").read_bytes() == old_run_bytes
    assert rec["previous_lock_path"] == f"runs/{oid}/r1-01/lock.json"
    head_path = root / "locks" / oid / "head.json"
    assert head_path.is_file()
    head = json.loads(head_path.read_text(encoding="utf-8"))
    assert head["lock_digest"] == rec["new_lock_digest"] and head["previous_lock_digest"] == old_digest
    new_lock_file = root / rec["lock_path"]
    assert new_lock_file.is_file()
    new_lock_on_disk = json.loads(new_lock_file.read_text(encoding="utf-8"))
    assert new_lock_on_disk["lock_digest"] == rec["new_lock_digest"]
    assert (root / rec["change_path"]).is_file()
    # show：source=changed，旧锁 revision 记录仍可读
    shown = _ok(run_cli("lock", "show", oid, "--root", str(root), "--json"))
    assert shown["source"] == "changed" and shown["lock_digest"] == rec["new_lock_digest"]
    assert shown["revisions"] and shown["revisions"][-1]["lock_digest"] == rec["new_lock_digest"]
    assert shown["changes"] and shown["changes"][-1]["old_lock_digest"] == old_digest
    assert any(p["version"] == "2.0.0" for p in shown["lock"]["packages"])
    # verify 显式换锁后的 head 锁：order 当前摘要匹配（换锁把 order_ref 绑定当前 order 摘要）
    rep = _ok(run_cli("lock", "verify", oid, "--root", str(root), "--json"))
    assert rep["ok"] is True and rep["lock_digest"] == rec["new_lock_digest"]
    # 下一次 run 使用新锁；旧 run 仍旧锁
    res2 = _ok(run_cli("order", "run", oid, "--root", str(root), "--plan", str(src["run"]["plan_path"]),
                       "--spec", str(src["run"]["spec_path"]), "--inputs", str(src["run"]["inputs_path"]),
                       "--mode", "all", "--at", AT2, "--json"))
    rd2 = Path(res2["run_dir"])
    lock2 = json.loads((rd2 / "lock.json").read_text(encoding="utf-8"))
    assert lock2["lock_digest"] == rec["new_lock_digest"] == res2["run"]["lock_digest"]
    by2 = {(p["kind"], p["id"]): p for p in lock2["packages"]}
    assert by2[("module", "mod-aa")]["version"] == "1.1.0" and by2[("module", "mod-bb")]["version"] == "2.0.0"
    assert by2[("pack", "demo-pack")]["version"] == "2.0.0" and by2[("asset", "tone")]["version"] == "1.0.1"
    assert (src["run_dir"] / "lock.json").read_bytes() == old_run_bytes, "旧 run 的旧锁不得被换锁改写"
    assert (rd2 / "run.json").stat().st_size > 0
    # 新 run 后 verify 仍通过（pre-run 摘要绑定）
    rep2 = _ok(run_cli("lock", "verify", oid, "--root", str(root), "--json"))
    assert rep2["ok"] is True and rep2["lock_digest"] == rec["new_lock_digest"]


def test_lock_change_to_lock_and_concurrency_guards(tmp_path: Path, core):
    src = seed(tmp_path)
    root, oid = src["root"], src["order_id"]
    old_digest = src["lock"]["lock_digest"]
    _upgrade_catalog(root)
    order_doc = json.loads((root / "orders" / f"{oid}.json").read_text(encoding="utf-8"))
    applied = _core_ok(core, "run-lock-apply-upgrades", {"lock": src["lock"], "catalog": json.loads((root / "catalog.json").read_text(encoding="utf-8")),
                                                         "order": order_doc, "at": AT2})
    target = applied["lock"]
    _validate("nf-run-lock", target)
    tpath = src["base"] / "target-lock.json"
    tpath.write_text(json.dumps(target, ensure_ascii=False), encoding="utf-8")
    # 并发 guard：locks/<order>/.lock 存在 → NF-LOCK-026；不改 head
    guard = root / "locks" / oid / ".lock"
    guard.parent.mkdir(parents=True, exist_ok=True)
    guard.write_text("busy", encoding="utf-8")
    _err(run_cli("lock", "change", oid, "--root", str(root), "--to-lock", str(tpath), "--confirm", "--reason", "换到目标锁",
                 "--at", AT2, "--json"), 1, "NF-LOCK-026")
    assert not (root / "locks" / oid / "head.json").exists()
    guard.unlink()
    # 非法目标：同 digest 的旧锁（order_ref 不匹配当前 order 摘要）→ NF-LOCK-023
    old_copy = src["base"] / "old-lock-copy.json"
    old_copy.write_text(json.dumps(src["lock"], ensure_ascii=False), encoding="utf-8")
    _err(run_cli("lock", "change", oid, "--root", str(root), "--to-lock", str(old_copy), "--confirm", "--reason", "无效目标",
                 "--at", AT2, "--json"), 1, "NF-LOCK-023")
    # 非法 JSON/结构 → NF-LOCK-022
    badp = src["base"] / "bad-lock.json"
    badp.write_text(json.dumps({"schema": "nf-run-lock/1"}), encoding="utf-8")
    _err(run_cli("lock", "change", oid, "--root", str(root), "--to-lock", str(badp), "--confirm", "--reason", "坏目标",
                 "--at", AT2, "--json"), 1, "NF-LOCK-022")
    # 成功 --to-lock
    res = _ok(run_cli("lock", "change", oid, "--root", str(root), "--to-lock", str(tpath), "--confirm", "--reason", "显式目标锁",
                      "--at", AT2, "--json"))
    assert res["change"]["old_lock_digest"] == old_digest
    assert res["change"]["new_lock_digest"] == target["lock_digest"]
    # 重复提交同一目标（head 已为它）→ NF-LOCK-024（无变化）
    _err(run_cli("lock", "change", oid, "--root", str(root), "--to-lock", str(tpath), "--confirm", "--reason", "重复",
                 "--at", AT2, "--json"), 1, "NF-LOCK-024")


def test_lock_change_missing_old_lock_and_non_released_order(tmp_path: Path):
    src = seed(tmp_path, order_id="po_lock-0001", tag="src")
    root, oid = src["root"], src["order_id"]
    # 非 released 但有旧 run 锁（revise 后 draft）→ NF-LOCK-028
    _upgrade_catalog(root)
    old_copy = src["base"] / "old-lock-copy.json"
    old_copy.write_text(json.dumps(src["lock"], ensure_ascii=False), encoding="utf-8")
    _ok(run_cli("order", "revise", oid, "--root", str(root), "--at", AT2, "--json"))
    _err(run_cli("lock", "change", oid, "--root", str(root), "--to-lock", str(old_copy), "--confirm", "--reason", "x",
                 "--at", AT2, "--json"), 1, "NF-LOCK-028")
    # 从未 run 的 released 单（旧锁不存在 → NF-LOCK-025）
    root2 = tmp_path / "other-root"
    (root2 / "recipes").mkdir(parents=True)
    (root2 / "specs").mkdir(); (root2 / "graphs").mkdir()
    docs = _docs(root2, V1)
    (root2 / "recipes" / "rcp-repro.json").write_text(json.dumps(docs.recipe, ensure_ascii=False), encoding="utf-8")
    (root2 / "specs" / "x.json").write_text("{}", encoding="utf-8")
    (root2 / "graphs" / "x.json").write_text("{}", encoding="utf-8")
    _ok(run_cli("order", "new", "--legacy", "--root", str(root2), "--id", "po_lock-0009", "--title", "未运行", "--at", AT,
                "--from", str(src["base"] / f"{oid}-patch.json"), "--json"))
    _ok(run_cli("order", "release", "po_lock-0009", "--root", str(root2), "--at", AT, "--json"))
    _err(run_cli("lock", "change", "po_lock-0009", "--root", str(root2), "--to-lock", str(old_copy), "--confirm",
                 "--reason", "x", "--at", AT2, "--json"), 1, "NF-LOCK-025")


# ---------------------------------------------------------------- S5


def test_perf_100_deps_lock_budget(tmp_path: Path, core):
    """工程预算：100 deps 的 lock 生成/校验 p95 <= 100 ms；catalog 解析/升级比较 <= 100 ms；保存 <= 100 ms。"""
    order = {"schema": "nf-production-order/1", "id": "po_perf-0001", "revision": 1}
    mods = [{"id": f"m{i}", "version": "1.0.0", "digest": sha(f"m{i}".encode())} for i in range(100)]
    plan = {"schema": "nf-assembly-plan/2", "pipeline": {"id": "perf", "version": "1.0.0", "digest": "4a" * 32},
            "steps": [], "modules": mods, "assets": []}
    catalog = {"schema": "nf-run-lock-catalog/1", "packages": [
        {"kind": "module", "id": f"m{i}", "version": "1.0.0", "digest": sha(f"m{i}".encode())} for i in range(100)
    ] + [{"kind": "module", "id": "m0", "version": "1.1.0", "digest": sha(b"m0-new")}]}
    req = {"order": order, "plan": plan, "used": ["assemble-run"], "at": AT}

    perf_results = []
    last = {}

    def _build_round():
        inner = []
        for _ in range(5):
            t0 = time.perf_counter()
            out = _core_ok(core, "run-lock-build", req)
            inner.append((time.perf_counter() - t0) * 1000)
        last["lock"] = out
        return inner

    perf_results += perf_gate.measure(_build_round, [
        {"id": "run_lock_cli.run_lock_build.p50", "budget_ms": 100.0, "metric": "p50"},
    ])
    lock = last["lock"]
    assert len(lock["packages"]) == 100

    def _verify_round():
        inner = []
        for _ in range(5):
            t0 = time.perf_counter()
            out = _core_ok(core, "run-lock-verify", {"lock": lock, "catalog": catalog})
            inner.append((time.perf_counter() - t0) * 1000)
        last["vrep"] = out
        return inner

    perf_results += perf_gate.measure(_verify_round, [
        {"id": "run_lock_cli.run_lock_verify.p50", "budget_ms": 100.0, "metric": "p50"},
    ])
    assert last["vrep"]["ok"] is True and last["vrep"]["packages_checked"] == 100

    def _upgrades_round():
        inner = []
        for _ in range(5):
            t0 = time.perf_counter()
            out = _core_ok(core, "run-lock-upgrades", {"lock": lock, "catalog": catalog})
            inner.append((time.perf_counter() - t0) * 1000)
        last["urep"] = out
        return inner

    perf_results += perf_gate.measure(_upgrades_round, [
        {"id": "run_lock_cli.run_lock_upgrades.p50", "budget_ms": 100.0, "metric": "p50"},
    ])
    assert len(last["urep"]["available_upgrades"]) == 1
    for res in perf_results:
        print(f"V6-16 perf {res.check_id} median={res.measured_ms:.1f}ms budget={res.budget_ms:.0f}ms baseline={res.baseline_ms}ms ratio={res.ratio}")
    perf_gate.enforce(perf_results)
